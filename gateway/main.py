import logging
import os
from contextlib import asynccontextmanager
from typing import AsyncGenerator, Literal

import google.auth
from fastapi import FastAPI, HTTPException, Request, status
from google.api_core.exceptions import GoogleAPICallError
from google.auth.exceptions import DefaultCredentialsError
from google.cloud import pubsub_v1
from pydantic import BaseModel, Field

logger = logging.getLogger("requirements-coverage-gateway")
logging.basicConfig(level=logging.INFO)


def create_pubsub_client() -> tuple[pubsub_v1.PublisherClient | None, str | None]:
    try:
        credentials, discovered_project_id = google.auth.default()
    except DefaultCredentialsError as exc:
        logger.warning(
            "Pub/Sub is unavailable because Application Default Credentials "
            "were not found: %s",
            exc,
        )
        return None, None

    project_id = (
        os.getenv("GCP_PROJECT_ID")
        or os.getenv("GOOGLE_CLOUD_PROJECT")
        or discovered_project_id
    )
    if not project_id:
        logger.warning("Pub/Sub is unavailable because no GCP project ID was found")
        return None, None

    publisher = pubsub_v1.PublisherClient(credentials=credentials)
    topic_path = publisher.topic_path(
        project_id,
        os.getenv("PUBSUB_TOPIC_ID", "requirements-coverage-jobs"),
    )
    return publisher, topic_path


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncGenerator[None, None]:
    publisher, topic_path = create_pubsub_client()
    application.state.publisher = publisher
    application.state.topic_path = topic_path

    try:
        yield
    finally:
        if publisher is not None:
            publisher.transport.close()


app = FastAPI(
    title="Requirements Coverage Event Gateway",
    version="2.0.0",
    lifespan=lifespan,
)


class RequirementsUpdatedEvent(BaseModel):
    event_type: Literal["requirements_push"]
    code_repo: str = Field(min_length=1)
    tests_repo: str = Field(min_length=1)
    requirements_repo: str = Field(min_length=1)
    commit_sha: str = Field(min_length=1)
    before_sha: str = Field(min_length=1)
    branch: str = Field(min_length=1)
    author: str = Field(min_length=1)


class EventAccepted(BaseModel):
    status: Literal["accepted"]
    message_id: str


@app.post(
    "/v1/events/requirements-updated",
    response_model=EventAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
def requirements_updated(
    event: RequirementsUpdatedEvent,
    request: Request,
) -> EventAccepted:
    publisher: pubsub_v1.PublisherClient | None = getattr(
        request.app.state,
        "publisher",
        None,
    )
    topic_path: str | None = getattr(request.app.state, "topic_path", None)
    if publisher is None or topic_path is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Requirements event queue is not configured",
        )

    try:
        message_id = publisher.publish(
            topic_path,
            event.model_dump_json().encode("utf-8"),
        ).result(timeout=10)
    except (GoogleAPICallError, TimeoutError) as exc:
        logger.exception("Failed to publish requirements event to Pub/Sub")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not enqueue requirements event",
        ) from exc

    return EventAccepted(status="accepted", message_id=message_id)


@app.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "healthy", "service": "requirements-coverage-gateway"}
