# PAOPlatform 
Platform for AI Orchestration

# Description

During introduce AI models in Enterprise, company doesnt have a central layer betweene appliacations and LLMs.

Directly invoking commercial endpoints (such as Vertex AI Gemini Pro) from individual microservices leads to four critical architectural issues: uncontrolled cost escalation (sending simple or repetitive requests to the most expensive models), the risk of sensitive data leakage (PII, trade secrets, authorization keys), vulnerability to prompt injection attacks, and a lack of cost transparency (the absence of a chargeback/showback mechanism for individual departments).

This project helps address this issue by introducing a central hub for GCP, serving as an entry gateway for all AI/ML traffic within the organization. The solution does not duplicate existing native Google tools—for instance, instead of building a custom security scanner, it incorporates the native Google Cloud Model Armor API as a step in the pipeline—but rather provides a layer of "financial intelligence" currently missing from GCP (utilizing Semantic Caching in Firestore and Smart Routing to cost-free ONNX models running on GKE/CPU), alongside comprehensive telemetry powered by Pub/Sub and BigQuery.
