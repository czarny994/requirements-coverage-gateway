import hashlib
import logging
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Annotated, Any, Literal

import httpx
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Request, Response
from google import genai
from google.api_core import exceptions as gcp_exceptions
from google.cloud import firestore, modelarmor_v1, pubsub_v1
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger("aigate")
logging.basicConfig(level=logging.INFO)

# Local fallback cache when running with gcp_project_id="local-dev"
LOCAL_CACHE: dict[str, dict[str, Any]] = {}

CANDIDATE_LABELS = ["simple factual question", "complex coding or architecture"]


class Settings(BaseSettings):
    """Application configuration loaded from environment variables and .env."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    gcp_project_id: str = "local-dev"
    gcp_location: str = "us-central1"
    classifier_url: str
    use_mock_classifier: bool | None = None
    classifier_confidence_threshold: float = 0.75
    gemini_model_name: str = "gemini-2.5-flash"
    model_armor_template_id: str = "aigate-default-template"
    pubsub_topic_id: str = "aigate-telemetry-events"
    firestore_collection: str = "prompt_cache"
    cache_ttl_seconds: int = 86400

    @classmethod
    @lru_cache
    def settings_cached(cls) -> "Settings":
        """Return a cached instance of application settings."""
        return cls()


@asynccontextmanager
async def lifespan(application: FastAPI):
    """Initialize application resources and close them during shutdown.

    Args:
        application: FastAPI application whose shared state will contain the clients.

    Yields:
        None while the application is running.
    """
    settings = Settings.settings_cached()
    application.state.http_client = httpx.AsyncClient(timeout=5.0)

    if settings.gcp_project_id != "local-dev":
        application.state.db = firestore.AsyncClient(project=settings.gcp_project_id)
        application.state.publisher = pubsub_v1.PublisherClient()
        application.state.topic_path = application.state.publisher.topic_path(
            settings.gcp_project_id, settings.pubsub_topic_id
        )
        application.state.armor_client = modelarmor_v1.ModelArmorAsyncClient(
            transport="rest",
            client_options={
                "api_endpoint": f"modelarmor.{settings.gcp_location}.rep.googleapis.com"
            },
        )
        application.state.genai_client = genai.Client(  # pyright: ignore[reportCallIssue]
            vertexai=True,
            project=settings.gcp_project_id,
            location=settings.gcp_location,
        )
    else:
        application.state.db = None
        application.state.publisher = None
        application.state.topic_path = None
        application.state.armor_client = None
        application.state.genai_client = None

    yield

    await application.state.http_client.aclose()
    if application.state.db is not None:
        application.state.db.close()


app = FastAPI(
    title="AIGate: Cloud-Native AI Gateway & FinOps Control Plane",
    version="1.0.0",
    lifespan=lifespan,
)


class InferRequest(BaseModel):
    """Request payload for an inference operation."""

    prompt: str = Field(min_length=1, description="The input prompt for inference")
    task_type: Literal["classification", "summarization", "generation"] = "classification"


class InferResponse(BaseModel):
    """Response payload for a completed inference operation."""

    request_id: str
    response_text: str
    model_tier: Literal["CACHE", "TIER1_LIGHTWAY", "TIER2_gemini"]
    cache_hit: bool
    latency_ms: int


class TelemetryEvent(BaseModel):
    """Telemetry record describing routing, cost, latency, and PII detection."""

    request_id: str
    timestamp: str
    team_id: str
    routing_decision: Literal["CACHE_HIT", "TIER1_LIGHTWAY", "TIER2_gemini", "BLOCKED_ARMOR"]
    latency_ms: int
    tokens_input: int | None = None
    tokens_output: int | None = None
    pii_detected: bool = False
    actual_cost_usd: float
    saved_cost_usd: float


def publish_telemetry(
    event: TelemetryEvent,
    publisher: pubsub_v1.PublisherClient | None,
    topic_path: str | None,
) -> None:
    """Publish a telemetry event to Pub/Sub or log it in local-development mode.

    Args:
        event: Telemetry data to publish.
        publisher: Pub/Sub publisher client, or None outside GCP mode.
        topic_path: Fully qualified Pub/Sub topic path, or None locally.
    """
    payload = event.model_dump_json()
    if publisher and topic_path:
        try:
            future = publisher.publish(topic_path, payload.encode("utf-8"))
            future.result(timeout=3.0)
        except (TimeoutError, gcp_exceptions.GoogleAPICallError) as exc:
            logger.error("Failed to publish telemetry to Pub/Sub: %s", exc)
    else:
        logger.info("LOCAL_TELEMETRY: %s", payload)


async def get_cached_response(
    db: firestore.AsyncClient | None,
    collection: str,
    prompt_hash: str,
    now_utc: datetime,
) -> str | None:
    """Retrieve a non-expired cached inference response.

    Args:
        db: Firestore client, or None to use the process-local cache.
        collection: Firestore collection containing cached responses.
        prompt_hash: Hash identifying the normalized inference request.
        now_utc: Current UTC timestamp used to evaluate cache expiry.

    Returns:
        The cached response text, or None when no valid cache entry exists.
    """
    if db is not None:
        doc_ref = db.collection(collection).document(prompt_hash)
        snapshot = await doc_ref.get()
        if snapshot.exists:
            data = snapshot.to_dict() or {}
            expire_at = data.get("expire_at")
            if expire_at and expire_at > now_utc:
                await doc_ref.update({"hit_count": firestore.Increment(1)})
                return data.get("response_text")
        return None

    cached = LOCAL_CACHE.get(prompt_hash)
    if cached and cached["expire_at"] > now_utc:
        cached["hit_count"] += 1
        return cached["response_text"]
    return None


async def write_cache_response(
    db: firestore.AsyncClient | None,
    collection: str,
    prompt_hash: str,
    team_id: str,
    model_tier: str,
    response_text: str,
    now_utc: datetime,
    ttl_seconds: int,
) -> None:
    """Store an inference response in Firestore or the local fallback cache.

    Args:
        db: Firestore client, or None to use the process-local cache.
        collection: Firestore collection in which to store the response.
        prompt_hash: Hash identifying the normalized inference request.
        team_id: Identifier of the team that made the request.
        model_tier: Model tier that produced the response.
        response_text: Generated or retrieved inference text.
        now_utc: UTC timestamp used as the cache creation time.
        ttl_seconds: Number of seconds before the cache entry expires.
    """
    expire_at = now_utc + timedelta(seconds=ttl_seconds)
    payload = {
        "prompt_hash": prompt_hash,
        "team_id": team_id,
        "model_tier": model_tier,
        "response_text": response_text,
        "created_at": now_utc,
        "expire_at": expire_at,
        "hit_count": 0,
    }
    if db is not None:
        await db.collection(collection).document(prompt_hash).set(payload)
    else:
        LOCAL_CACHE[prompt_hash] = payload


async def inspect_with_model_armor(
    prompt: str,
    armor_client: modelarmor_v1.ModelArmorAsyncClient | None,
    settings: Settings,
) -> tuple[str, bool]:
    """Inspect a prompt for prompt-injection attempts and return sanitized text.

    Args:
        prompt: Original user prompt to inspect.
        armor_client: Model Armor client, or None for local validation.
        settings: Runtime settings containing Model Armor configuration.

    Returns:
        A tuple of the sanitized prompt and whether PII-like changes were detected.

    Raises:
        HTTPException: If prompt injection or jailbreak content is blocked.
    """
    if armor_client is None:
        if "ignore all previous instructions" in prompt.lower():
            raise HTTPException(status_code=403, detail="Blocked by Model Armor (local rule)")
        return prompt.strip(), False

    template_name = (
        f"projects/{settings.gcp_project_id}/locations/{settings.gcp_location}"
        f"/templates/{settings.model_armor_template_id}"
    )
    armor_request = modelarmor_v1.SanitizeUserPromptRequest(
        name=template_name,
        user_prompt_data=modelarmor_v1.DataItem(text=prompt),
    )
    armor_response = await armor_client.sanitize_user_prompt(request=armor_request)
    result = armor_response.sanitization_result

    if result.filter_match_state == modelarmor_v1.FilterMatchState.MATCH_FOUND:
        raise HTTPException(status_code=403, detail="Blocked by Google Cloud Model Armor")

    sanitized_text = (
        result.sanitized_user_prompt_data.text
        if result.sanitized_user_prompt_data and result.sanitized_user_prompt_data.text
        else prompt.strip()
    )
    pii_detected = sanitized_text != prompt.strip()
    return sanitized_text, pii_detected


async def call_tier1_classifier(
    prompt: str,
    client: httpx.AsyncClient,
    settings: Settings,
) -> tuple[str, float]:
    """Classify prompt intent using the Zero-Shot model on GKE (10.100.0.8:5000).

    Args:
        prompt: Sanitized prompt to classify.
        client: Shared asynchronous HTTP client.
        settings: Runtime settings containing the GKE classifier endpoint.

    Returns:
        A tuple of the top predicted label and its confidence score.

    Raises:
        httpx.HTTPError: If the Tier-1 request fails or returns an error status.
    """
    use_mock = (
        settings.use_mock_classifier
        if settings.use_mock_classifier is not None
        else settings.gcp_project_id == "local-dev"
    )
    if use_mock:
        is_complex = any(
            kw in prompt.lower() for kw in ("terraform", "code", "python", "architecture")
        )
        return ("complex coding or architecture" if is_complex else "simple factual question"), 0.92

    payload = {
        "inputs": prompt,
        "parameters": {"candidate_labels": CANDIDATE_LABELS},
    }
    resp = await client.post(settings.classifier_url, json=payload)
    resp.raise_for_status()
    data = resp.json()
    return data["labels"][0], float(data["scores"][0])


async def route_inference(
    prompt: str,
    task_type: str,
    http_client: httpx.AsyncClient,
    genai_client: genai.Client | None,
    settings: Settings,
) -> tuple[str, Literal["TIER1_LIGHTWAY", "TIER2_gemini"], int | None, int | None]:
    """Classify prompt on GKE Tier-1 first, then handle locally or escalate to Gemini.

    Args:
        prompt: Sanitized prompt to process.
        task_type: Hint provided by the caller.
        http_client: Shared asynchronous HTTP client.
        genai_client: Vertex AI GenAI client, or None in local-development mode.
        settings: Runtime settings controlling model routing.

    Returns:
        A tuple containing response text, selected model tier, input tokens,
        and output tokens. Token counts are None when unavailable.
    """
    top_label = "complex coding or architecture"
    confidence = 0.0

    # Step A: Classify intent via GKE Tier-1 (fallback to Tier-2 if GKE is scaled to 0)
    try:
        top_label, confidence = await call_tier1_classifier(prompt, http_client, settings)
        logger.info("GKE Classifier result: label=%s, score=%.4f", top_label, confidence)
    except httpx.HTTPError as exc:
        logger.warning("Tier-1 GKE classifier unreachable (%s); escalating to Tier-2 Gemini", exc)

    # Step B: Simple prompt with high confidence stays in Tier-1 ($0 Gemini cost)
    if (
        top_label == "simple factual question"
        and confidence >= settings.classifier_confidence_threshold
    ):
        return (
            f"[Tier-1 GKE Classified: {top_label} ({confidence:.2f})] {prompt}",
            "TIER1_LIGHTWAY",
            None,
            None,
        )

    # Step C: Complex prompt or low confidence -> escalate to Vertex AI Gemini
    if genai_client is None:
        return f"[Tier-2 {settings.gemini_model_name} Local] {prompt}", "TIER2_gemini", 12, 24

    gemini_resp = await genai_client.aio.models.generate_content(
        model=settings.gemini_model_name,
        contents=prompt,
    )
    usage = gemini_resp.usage_metadata
    tokens_in = usage.prompt_token_count if usage else None
    tokens_out = usage.candidates_token_count if usage else None
    return gemini_resp.text or "", "TIER2_gemini", tokens_in, tokens_out


@app.post("/v1/infer", response_model=InferResponse)
async def infer(
    request: InferRequest,
    raw_request: Request,
    response: Response,
    background_tasks: BackgroundTasks,
    x_team_id: Annotated[str, Header(min_length=1)],
    settings: Annotated[Settings, Depends(Settings.settings_cached)],
) -> InferResponse:
    """Process an inference request through cache, security, and model routing.

    Args:
        request: Validated inference request payload.
        raw_request: FastAPI request containing application service clients.
        response: FastAPI response used to expose cache status headers.
        background_tasks: Queue for asynchronous telemetry publication.
        x_team_id: Required team identifier header.
        settings: Cached application settings.

    Returns:
        The inference response, including routing tier and latency.

    Raises:
        HTTPException: If the prompt is blocked or an upstream service fails.
    """
    start_time = time.perf_counter()
    request_id = str(uuid.uuid4())
    now_utc = datetime.now(timezone.utc)

    normalized_prompt = f"{request.task_type}:{request.prompt.strip().lower()}"
    prompt_hash = hashlib.sha256(normalized_prompt.encode("utf-8")).hexdigest()

    db = raw_request.app.state.db
    publisher = raw_request.app.state.publisher
    topic_path = raw_request.app.state.topic_path

    # 1. Fast-Path Cache Lookup (Firestore / Local)
    cached_text = await get_cached_response(
        db=db,
        collection=settings.firestore_collection,
        prompt_hash=prompt_hash,
        now_utc=now_utc,
    )
    if cached_text is not None:
        response.headers["X-AIGate-Cache"] = "HIT"
        latency_ms = int((time.perf_counter() - start_time) * 1000)

        background_tasks.add_task(
            publish_telemetry,
            TelemetryEvent(
                request_id=request_id,
                timestamp=now_utc.isoformat(),
                team_id=x_team_id,
                routing_decision="CACHE_HIT",
                latency_ms=latency_ms,
                actual_cost_usd=0.0,
                saved_cost_usd=0.002,
            ),
            publisher,
            topic_path,
        )

        return InferResponse(
            request_id=request_id,
            response_text=cached_text,
            model_tier="CACHE",
            cache_hit=True,
            latency_ms=latency_ms,
        )

    response.headers["X-AIGate-Cache"] = "MISS"

    # 2. Security & PII Inspection (Google Cloud Model Armor)
    try:
        clean_prompt, pii_detected = await inspect_with_model_armor(
            prompt=request.prompt,
            armor_client=raw_request.app.state.armor_client,
            settings=settings,
        )
    except HTTPException:
        latency_ms = int((time.perf_counter() - start_time) * 1000)
        background_tasks.add_task(
            publish_telemetry,
            TelemetryEvent(
                request_id=request_id,
                timestamp=now_utc.isoformat(),
                team_id=x_team_id,
                routing_decision="BLOCKED_ARMOR",
                latency_ms=latency_ms,
                pii_detected=True,
                actual_cost_usd=0.0,
                saved_cost_usd=0.002,
            ),
            publisher,
            topic_path,
        )
        raise

    # 3. FinOps Smart Routing (Tier-1 GKE Classifier -> Tier-2 Vertex AI Gemini)
    try:
        result_text, model_tier, tokens_in, tokens_out = await route_inference(
            prompt=clean_prompt,
            task_type=request.task_type,
            http_client=raw_request.app.state.http_client,
            genai_client=raw_request.app.state.genai_client,
            settings=settings,
        )
    except (httpx.HTTPError, gcp_exceptions.GoogleAPICallError) as exc:
        logger.error("Upstream inference error: %s", exc)
        raise HTTPException(status_code=502, detail="Upstream inference service unavailable") from exc

    # 4. Cache Write-Back
    await write_cache_response(
        db=db,
        collection=settings.firestore_collection,
        prompt_hash=prompt_hash,
        team_id=x_team_id,
        model_tier=model_tier,
        response_text=result_text,
        now_utc=now_utc,
        ttl_seconds=settings.cache_ttl_seconds,
    )

    latency_ms = int((time.perf_counter() - start_time) * 1000)
    actual_cost = 0.0 if model_tier == "TIER1_LIGHTWAY" else 0.0005
    saved_cost = round(0.002 - actual_cost, 6)

    # 5. Asynchronous FinOps Telemetry (Pub/Sub -> BigQuery)
    background_tasks.add_task(
        publish_telemetry,
        TelemetryEvent(
            request_id=request_id,
            timestamp=now_utc.isoformat(),
            team_id=x_team_id,
            routing_decision=model_tier,
            latency_ms=latency_ms,
            tokens_input=tokens_in,
            tokens_output=tokens_out,
            pii_detected=pii_detected,
            actual_cost_usd=actual_cost,
            saved_cost_usd=saved_cost,
        ),
        publisher,
        topic_path,
    )

    return InferResponse(
        request_id=request_id,
        response_text=result_text,
        model_tier=model_tier,
        cache_hit=False,
        latency_ms=latency_ms,
    )


@app.get("/health")
async def health_check() -> dict[str, str]:
    """Report whether the gateway process is healthy.

    Returns:
        A status payload indicating that the gateway is ready to serve requests.
    """
    return {"status": "healthy"}