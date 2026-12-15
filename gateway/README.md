# Requirements Coverage Event Gateway

The Cloud Run service is the authenticated, lightweight ingress for requirement
changes. GitHub Actions sends an event; this service validates it, publishes it
to Pub/Sub, and acknowledges the request. Repository cloning, analysis,
inference, test generation, and pull request creation belong to the GKE worker,
not this service.

## Webhook endpoint

`POST /v1/events/requirements-updated`

Cloud Run IAM protects the endpoint. The caller needs `roles/run.invoker`.
The request body must contain:

```json
{
  "event_type": "requirements_push",
  "code_repo": "owner/code-repo",
  "tests_repo": "owner/tests-repo",
  "requirements_repo": "owner/requirements-repo",
  "commit_sha": "commit-sha",
  "before_sha": "previous-commit-sha",
  "branch": "main",
  "author": "github-user"
}
```

The GitHub Actions workflow reads `CODE_REPO` and `TESTS_REPO` from repository
or organization Actions Variables. It sets `requirements_repo` from
`github.repository`. The gateway requires and publishes these three canonical
repository fields without legacy aliases.

The service returns `202 Accepted` only after Pub/Sub confirms the publish.
Invalid requests return `422`; unavailable or failed Pub/Sub publishing returns
`503`, so the webhook can be retried.

## Pub/Sub and Cloud Run configuration

The default topic is `requirements-coverage-jobs`. Set `PUBSUB_TOPIC_ID` to use
a different topic. The project ID is resolved in this order:

1. `GCP_PROJECT_ID`
2. `GOOGLE_CLOUD_PROJECT`
3. Application Default Credentials

Create the topic before deploying and grant the Cloud Run runtime service
account `roles/pubsub.publisher` on it. The GitHub Actions identity separately
needs permission to invoke the Cloud Run service.

Build the image from the repository root:

```sh
docker build -t requirements-coverage-gateway .
```

Run the focused gateway tests from the repository root:

```sh
python -m pytest AIGateway/tests -q
```
