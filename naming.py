"""Optional: give subprocesses readable names with an LLM deployed in Azure OpenAI.

Configuration (environment variables - never put the key into the code or the repository):
    OPENAI_API_KEY            key of your Azure OpenAI / Azure AI resource
    AZURE_OPENAI_ENDPOINT     e.g. https://<your-resource>.cognitiveservices.azure.com/
    AZURE_OPENAI_DEPLOYMENT   name of the model deployment to use
    AZURE_OPENAI_API_VERSION  optional, default 2025-04-01-preview

The LLM only names groups that the algorithm already found - it never decides the grouping.
If something is missing or a call fails, the heuristic labels from decompose.py are kept.
"""
import json
import os

BATCH = 40  # subprocesses per request
_client = None


def get_client():
    """Azure OpenAI client, or None if the configuration is incomplete."""
    global _client
    api_key = os.environ.get("OPENAI_API_KEY")
    endpoint = os.environ.get("AZURE_OPENAI_ENDPOINT")
    if not (api_key and endpoint and os.environ.get("AZURE_OPENAI_DEPLOYMENT")):
        return None
    if _client is None:
        from openai import AzureOpenAI
        _client = AzureOpenAI(
            api_version=os.environ.get("AZURE_OPENAI_API_VERSION", "2025-04-01-preview"),
            azure_endpoint=endpoint,
            api_key=api_key,
        )
    return _client


def llm_names(result):
    """Replace the labels in `result["groups"]` by LLM-written names (in place)."""
    client = get_client()
    if client is None:
        result["llm_error"] = ("Azure OpenAI is not configured: set OPENAI_API_KEY, AZURE_OPENAI_ENDPOINT and "
                               "AZURE_OPENAI_DEPLOYMENT before starting the server")
        return result
    todo = {g: v["members"][:15] for g, v in result["groups"].items() if g != result["root"]}
    try:
        keys = list(todo)
        for i in range(0, len(keys), BATCH):
            batch = {k: todo[k] for k in keys[i:i + BATCH]}
            prompt = (
                "Each key below is a subprocess of a business process; the value lists its activities. "
                "Give every subprocess a short name (2-4 words) that describes what its activities do together. "
                'Answer with one JSON object {"<key>": "<name>", ...} and nothing else.\n' + json.dumps(batch))
            reply = client.chat.completions.create(
                model=os.environ["AZURE_OPENAI_DEPLOYMENT"],
                messages=[{"role": "user", "content": prompt}],
            ).choices[0].message.content
            names = json.loads(reply[reply.index("{"):reply.rindex("}") + 1])
            for g, name in names.items():
                if g in result["groups"] and isinstance(name, str) and name.strip():
                    result["groups"][g]["label"] = name.strip()[:40]
    except Exception as e:  # keep the heuristic labels
        result["llm_error"] = f"LLM naming failed: {e}"
    return result
