# AIGate

AIGate is a FastAPI service that routes inference requests through a response
cache, prompt inspection, and one of two model tiers. It can run locally with
in-process development substitutes or connect to Google Cloud services.

## Features

- **Response cache:** Firestore in cloud mode; process-local memory in local
  mode. Entries expire after the configured cache TTL.
- **Prompt inspection:** Google Cloud Model Armor in cloud mode. Local mode
  blocks prompts containing `ignore all previous instructions` (case
  insensitive).
- **Tiered inference:** Classification and summarization use the Tier-1
  HTTP service. Generation uses the configured Gemini model through Vertex AI,
  with a Tier-1 fallback for quota exhaustion, deadline, or HTTP timeout errors.
- **Telemetry:** Events are published to Pub/Sub in cloud mode and logged in
  local mode. They are scheduled as FastAPI background tasks.
- **Health endpoint:** A lightweight process health check at `/health`.

## Requirements

- Python 3.11 or newer
- [uv](https://docs.astral.sh/uv/) for the recommended local setup
- Docker, if running the container

Cloud mode additionally requires Google Cloud Application Default Credentials,
the relevant Google Cloud APIs and resources, and a reachable Tier-1
service.

## Run locally

From this directory:

```bash
uv sync
CLASSIFIER_URL=http://localhost:5000/predict \
  uv run fastapi run main.py --host 127.0.0.1 --port 8080
```

By default, `GCP_PROJECT_ID` is `local-dev`. In this mode, the application
does not create Google Cloud clients: it uses the local in-memory cache, a
simple local prompt-injection check, and placeholder responses for both model
tiers. By default the classifier endpoint is also mocked in `local-dev` mode,
though `CLASSIFIER_URL` must still be provided at startup. To send real
classification requests to a local container (e.g., on port `5001`) while
keeping the rest of the local-dev substitutes, set `USE_MOCK_CLASSIFIER=false`:

```bash
CLASSIFIER_URL=http://localhost:5001/predict \
USE_MOCK_CLASSIFIER=false \
  uv run fastapi run main.py --host 127.0.0.1 --port 8080
```

The interactive API documentation is available at
<http://127.0.0.1:8080/docs>; the OpenAPI schema is at
<http://127.0.0.1:8080/openapi.json>.

## Configuration

Settings can be provided through environment variables or a `.env` file in the
working directory. Environment variables take precedence. Unrecognized
settings are ignored.

| Environment variable | Default | Description |
| --- | --- | --- |
| `GCP_PROJECT_ID` | `local-dev` | Google Cloud project ID. Any value other than `local-dev` enables cloud clients. |
| `GCP_LOCATION` | `us-central1` | Region used by Vertex AI and Model Armor. |
| `CLASSIFIER_URL` | Required at startup | Tier-1 classifier endpoint. |
| `USE_MOCK_CLASSIFIER` | `None` (auto) | Overrides Tier-1 classifier mocking. When unset, mocks only when `GCP_PROJECT_ID=local-dev`. Set to `false` to call `CLASSIFIER_URL` in local-dev mode. |
| `GEMINI_MODEL_NAME` | `gemini-2.5-flash` | Gemini model name used through Vertex AI for generation. |
| `MODEL_ARMOR_TEMPLATE_ID` | `aigate-default-template` | Model Armor template ID in the configured project and location. |
| `PUBSUB_TOPIC_ID` | `aigate-telemetry-events` | Pub/Sub topic ID for telemetry events. |
| `FIRESTORE_COLLECTION` | `prompt_cache` | Firestore collection used for response caching. |
| `CACHE_TTL_SECONDS` | `86400` | Cache entry lifetime in seconds. |

For example, a cloud-mode `.env` file could contain the following, replacing the
placeholder with the classifier's internal LoadBalancer IP:

```dotenv
GCP_PROJECT_ID=my-gcp-project
GCP_LOCATION=us-central1
CLASSIFIER_URL=http://<internal-load-balancer-ip>:5000/predict
GEMINI_MODEL_NAME=gemini-2.5-flash
MODEL_ARMOR_TEMPLATE_ID=aigate-default-template
PUBSUB_TOPIC_ID=aigate-telemetry-events
FIRESTORE_COLLECTION=prompt_cache
CACHE_TTL_SECONDS=86400
```

Authenticate using Application Default Credentials (for local development,
`gcloud auth application-default login`; in deployment, use the runtime's
service account). Do not put service-account private keys in the repository or
commit them in `.env`.

For Cloud Run deployments, the classifier URL is read from the Kubernetes
deployment's Terraform output and passed to the container at startup.

Cloud mode expects the configured Model Armor template, Firestore database,
Pub/Sub topic, and Vertex AI access to be available. The Tier-1 endpoint must
accept a `POST` JSON body with `prompt` and `task_type` fields and return a
JSON object containing `response_text`.

## API

### `GET /health`

Returns `{"status":"healthy"}` when the application process is running. This
endpoint does not check the availability of its upstream services.

### `POST /v1/infer`

Required header:

- `X-Team-Id`: non-empty team identifier

Request body:

```json
{
  "prompt": "Summarize the main idea.",
  "task_type": "summarization"
}
```

`prompt` must be non-empty. `task_type` must be `classification`,
`summarization`, or `generation`.

Example:

```bash
curl -i http://127.0.0.1:8080/v1/infer \
  -H 'Content-Type: application/json' \
  -H 'X-Team-Id: team-demo' \
  -d '{"prompt":"Summarize the main idea.","task_type":"summarization"}'
```

Successful response:

```json
{
  "request_id": "4e68b0c1-8f66-4a2f-97bd-71bc2d1f4d0b",
  "response_text": "Example response text",
  "model_tier": "TIER1_ONNX",
  "cache_hit": false,
  "latency_ms": 42
}
```

`model_tier` is `CACHE`, `TIER1_ONNX`, or `TIER2_gemini`. The
`X-AIGate-Cache` response header is `HIT` or `MISS`. Invalid requests receive a
FastAPI validation response; prompts blocked by Model Armor receive HTTP 403,
and handled HTTP errors from inference upstreams receive HTTP 502.

## Request flow

1. The gateway normalizes the task type and prompt to look for a cached
   response.
2. On a cache miss, it inspects the prompt using Model Armor (or the local
   development rule).
3. Classification and summarization go to Tier-1 ONNX. Generation goes to the
   Gemini model through Vertex AI, falling back to Tier-1 for the handled
   quota, deadline, and timeout errors.
4. The response is cached and telemetry publication is scheduled in the
   background.

The cache key is based on the task type and normalized prompt; it does not
include the team ID. In cloud mode, the team ID is stored with the cache entry
and included in telemetry. The telemetry cost and savings values are estimates
calculated by the application, not measured billing data.

## Run in Docker

Build and run the image from this directory:

```bash
docker build -t aigate .
docker run --rm -p 8080:8080 --env-file .env aigate
```

The container listens on port `8080`. Add cloud configuration and credentials
through your deployment platform when running in cloud mode; avoid baking
credentials into the image.