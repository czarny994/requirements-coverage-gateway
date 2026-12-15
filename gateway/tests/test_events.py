import json
from unittest import TestCase
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from AIGateway.main import app


class RequirementsEventTests(TestCase):
    def setUp(self) -> None:
        self.publisher = Mock(spec=["publish", "transport"])
        self.publisher.transport = Mock()
        self.publisher.publish.return_value.result.return_value = "pubsub-message-id"
        self.pubsub_patch = patch(
            "AIGateway.main.create_pubsub_client",
            return_value=(self.publisher, "projects/test/topics/requirements-coverage-jobs"),
        )
        self.pubsub_patch.start()
        self.addCleanup(self.pubsub_patch.stop)
        self.client_context = TestClient(app)
        self.client = self.client_context.__enter__()
        self.addCleanup(self.client_context.__exit__, None, None, None)

    def test_accepts_workflow_payload_and_publishes_canonical_repo_field(self) -> None:
        payload = {
            "event_type": "requirements_push",
            "code_repo": "owner/code-repo",
            "tests_repo": "owner/tests-repo",
            "requirements_repo": "owner/requirements-repo",
            "commit_sha": "abc123",
            "before_sha": "def456",
            "branch": "main",
            "author": "github-user",
        }

        response = self.client.post("/v1/events/requirements-updated", json=payload)

        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json(), {
            "status": "accepted",
            "message_id": "pubsub-message-id",
        })
        self.publisher.publish.assert_called_once()
        published_payload = json.loads(self.publisher.publish.call_args.args[1])
        self.assertEqual(published_payload["code_repo"], "owner/code-repo")
        self.assertEqual(published_payload["tests_repo"], "owner/tests-repo")
        self.assertEqual(published_payload["requirements_repo"], "owner/requirements-repo")

    def test_rejects_invalid_payload_without_publishing(self) -> None:
        response = self.client.post(
            "/v1/events/requirements-updated",
            json={"event_type": "requirements_push"},
        )

        self.assertEqual(response.status_code, 422)
        self.publisher.publish.assert_not_called()

    def test_returns_service_unavailable_when_pubsub_publish_fails(self) -> None:
        self.publisher.publish.return_value.result.side_effect = TimeoutError
        response = self.client.post(
            "/v1/events/requirements-updated",
            json={
                "event_type": "requirements_push",
                "code_repo": "owner/code-repo",
                "tests_repo": "owner/tests-repo",
                "requirements_repo": "owner/requirements-repo",
                "commit_sha": "abc123",
                "before_sha": "def456",
                "branch": "main",
                "author": "github-user",
            },
        )

        self.assertEqual(response.status_code, 503)
