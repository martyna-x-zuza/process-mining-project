"""Optional: give subprocesses readable names with an LLM deployed in Azure OpenAI.

Configuration (environment variables - never put the key into the code or the repository):
    OPENAI_API_KEY            key of your Azure OpenAI / Azure AI resource
    AZURE_OPENAI_ENDPOINT     e.g. https://<your-resource>.cognitiveservices.azure.com/
    AZURE_OPENAI_DEPLOYMENT   name of the model deployment to use
    AZURE_OPENAI_API_VERSION  optional, default 2025-04-01-preview

The LLM only names groups and edges that the algorithm already found - it never decides the grouping.
If something is missing or a call fails, the heuristic labels from decompose.py are kept.
"""
import json
import os

BATCH = 40  # subprocesses (or edges) per request
MAX_EDGES = 200  # label only the strongest edges between sibling nodes; the rest show just their frequency
SEP = "\u001f"  # separates the two node ids in an edge key (must match static/index.html)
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


def _ask(client, task, batch):
    """One request: `task` says what to write, `batch` is {id: description}; returns {id: text}."""
    prompt = (task + ' Answer with one JSON object {"<key>": "<text>", ...} and nothing else.\n' + json.dumps(batch))
    reply = client.chat.completions.create(
        model=os.environ["AZURE_OPENAI_DEPLOYMENT"], messages=[{"role": "user", "content": prompt}],
    ).choices[0].message.content
    return json.loads(reply[reply.index("{"):reply.rindex("}") + 1])


def sibling_edges(result):
    """Edges of the hierarchy as they appear on screen: {(a, b): frequency} where a and b are siblings.

    An activity edge u -> v is drawn between the two ancestors of u and v that are children of the same group,
    so its frequency is added to that pair (the same rule as `siblingKey` in static/index.html).
    """
    acts, groups, root = result["activities"], result["groups"], result["root"]

    def path(a):
        p = [a]
        while acts.get(a, groups.get(a))["parent"] not in (None, root):
            a = acts.get(a, groups.get(a))["parent"]
            p.insert(0, a)
        return p

    paths, pairs = {}, {}
    for u, v, f in result["edges"]:
        if u not in acts or v not in acts or u == v:
            continue
        pu, pv = paths.setdefault(u, path(u)), paths.setdefault(v, path(v))
        i = 0
        while pu[i] == pv[i]:
            i += 1
        pairs[(pu[i], pv[i])] = pairs.get((pu[i], pv[i]), 0) + f
    return pairs


def llm_edge_labels(result, client=None):
    """Put `result["edge_labels"] = {"<a><SEP><b>": "short label"}` for the strongest edges (in place)."""
    client = client or get_client()
    if client is None:
        return result
    groups, acts = result["groups"], result["activities"]
    pairs = sorted(sibling_edges(result).items(), key=lambda kv: -kv[1])[:MAX_EDGES]
    out_total = {}
    for (a, b), f in sibling_edges(result).items():
        out_total[a] = out_total.get(a, 0) + f

    def describe(n):
        return {"name": groups[n]["label"], "activities": groups[n]["members"][:6]} if n in groups else {"activity": n}

    result["edge_labels"] = {}
    try:
        for i in range(0, len(pairs), BATCH):
            chunk = pairs[i:i + BATCH]
            batch = {f"e{i + j}": {"from": describe(a), "to": describe(b), "cases": f,
                                   "share_of_leaving_from": round(f / out_total[a], 2)}
                     for j, ((a, b), f) in enumerate(chunk)}
            names = _ask(client, "Each key below is a transition between two steps of a business process, with its "
                                 "frequency. Write a short label (1-4 words, lower case) for the transition that tells "
                                 "what happens or why it is taken, e.g. 'approved', 'rework', 'customer cancels', "
                                 "'then'. Do not repeat the names of the steps.", batch)
            for j, ((a, b), f) in enumerate(chunk):
                t = names.get(f"e{i + j}")
                if isinstance(t, str) and t.strip():
                    result["edge_labels"][a + SEP + b] = t.strip()[:30]
    except Exception as e:  # frequencies are still shown
        result["llm_error"] = f"LLM edge labels failed: {e}"
    return result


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
            names = _ask(client, "Each key below is a subprocess of a business process; the value lists its "
                                 "activities. Give every subprocess a short name (2-4 words) that describes what "
                                 "its activities do together.", batch)
            for g, name in names.items():
                if g in result["groups"] and isinstance(name, str) and name.strip():
                    result["groups"][g]["label"] = name.strip()[:40]
    except Exception as e:  # keep the heuristic labels
        result["llm_error"] = f"LLM naming failed: {e}"
    return result
