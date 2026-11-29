# PAOPlatform
Predictive Intelligence &amp; Autonomous Operations Platform

## Building the AI Gateway

The repository root contains the Dockerfile used by Cloud Build. Build from the
repository root so the `AIGateway` application files are available in the
Docker build context:

```sh
docker build -t aigateway .
```
