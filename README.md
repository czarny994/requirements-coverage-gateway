# PAOPlatform
Predictive Intelligence &amp; Autonomous Operations Platform

## Requirements Coverage Event Gateway

The Cloud Run service is a thin webhook ingress. It validates requirements
update events, publishes them to Pub/Sub, and leaves repository analysis and
test generation to the worker. See the [gateway README](AIGateway/README.md)
for the endpoint contract and deployment configuration.

Build the container from the repository root:

```sh
docker build -t requirements-coverage-gateway .
```
