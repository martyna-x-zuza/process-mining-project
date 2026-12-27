# Automatic decomposition of process models

Breaks a large Directly-Follows Graph (from an XES/CSV event log) or a BPMN model into a hierarchy
of subprocesses and shows it in a web app where subprocesses can be opened and closed.

## Run

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python make_sample_logs.py          # creates demo data in data/ (once)
.venv/bin/uvicorn app:app --port 8000
```

Open http://localhost:8000 (the page loads Cytoscape.js from a CDN, so it needs internet).

Check + before/after numbers for all files in `data/` and `logs/`:

```bash
.venv/bin/python test_decompose.py          # data/ and logs/TGF, a few seconds
.venv/bin/python test_decompose.py --all    # also the big logs/*.xes.gz (slow)
```

## Event logs (not in this repository)

The big real-life logs in `logs/` (BPIC 2011-2020, Sepsis, Road Traffic Fines, Hospital Billing, as `.xes.gz`
and `.tgf`) are **not** part of the repository: some files are larger than GitHub allows and every dataset has
its own licence (most are published under CC BY, which requires attribution; check the page of each dataset).
Download them from [4TU.ResearchData](https://data.4tu.nl) or the
[IEEE Task Force on Process Mining](https://www.tf-pm.org/resources/logs) and put them into a `logs/` folder
next to `app.py`; the app and `test_decompose.py` pick them up automatically. The logs we used were supplied
with the course materials: if you are a member of the course or the team, put the whole supplied `logs/`
folder in the repository root. Without `logs/` everything still
works with the small demo files in `data/`.

## Using the app

- Pick a sample or upload your own file. Supported: `.xes`, `.csv`, `.bpmn` and `.tgf` (a ready-made DFG with
  frequencies, as in `logs/TGF`), each also as `.gz`. Everything in `data/` and `logs/` (and sub-folders) is listed.
  Big logs are streamed and parsed once, then cached while the server runs (e.g. BPIC 2018 takes a few minutes the first time).
  CSV needs a case column and an activity column (names like `case_id`, `activity`, `timestamp` are detected,
  otherwise the first two columns are used).
- **Click a dark box** to open the subprocess, **click the outline** of an open one to close it again.
  *Expand all* / *Collapse all* switch the whole model.
- **Max children** = how many boxes one level may contain. **Noise filter** ignores rare edges when
  looking for subprocesses (all edges are still drawn).
- **Layout** is automatic: the ELK layered layout (left to right or top to bottom) places nested subprocesses
  as containers and routes edges around them; *dagre* is a simpler, faster alternative. *start/end* hides the
  virtual start and end nodes, which often pull the whole picture apart. *Edge detail* hides the weakest edges of
  the current view (the strongest in- and out-edge of every node always stays, so nothing gets disconnected).
- **LLM names + edge labels** lets an LLM name the subprocesses and label the 200 strongest edges between
  sibling nodes (e.g. "approved", "rework"); other edges show only their frequency. Hover an edge to read its
  label in a big view. The LLM only writes text, the grouping is always done by the algorithm. Without it,
  a group is named after its two most frequent activities and edges show just their frequency.

### Optional: LLM names and edge labels with Azure OpenAI

Copy `.env.example` to `.env` (same folder as `app.py`) and fill in the values:

```bash
cp .env.example .env
```

```
OPENAI_API_KEY=<key of your Azure OpenAI resource>
AZURE_OPENAI_ENDPOINT=https://<your-resource>.cognitiveservices.azure.com/
AZURE_OPENAI_DEPLOYMENT=<name of your model deployment>
```

`.env` is in `.gitignore`, so the key is not published. Variables already set in the shell take precedence.
Restart the server after changing the file.

Then tick *LLM names + edge labels (Azure)*. Names and labels are requested in batches of 40; if the configuration is
incomplete or a call fails, the heuristic names stay and the message is shown in the toolbar.

## Method (`decompose.py`)

1. Log / BPMN / TGF -> DFG with frequencies (virtual start and end nodes).
2. The set of activities is split recursively by the first cut that works:
   1. **exclusive choice** - weakly connected components (from the Inductive Miner),
   2. **sequence** - strongly connected components, merged if they cannot reach each other, then ordered
      (from the Inductive Miner),
   3. **SESE fragments** - single-entry single-exit regions (from the Refined Process Structure Tree). Useful when
      loops make the graph one big cycle, so the two cuts above fail. The largest non-overlapping fragments become
      subprocesses, the remaining activities stay single. Fragments are found with dominator / post-dominator trees
      (the RPST paper uses triconnected components; the result is the same kind of nested single-entry
      single-exit regions, but we do not implement its full canonical decomposition and its linear-time algorithm).
      Skipped if there are more than 2500 candidate fragments (very long chains).
   4. **fallback** - Louvain community detection on the edge frequencies (idea of clustering related,
      less important nodes from Fuzzy Mining). Used when the graph has no clean cut, which is typical for real logs.
3. The cuts are tried in this order and the first *balanced* one wins (largest part <= 80 % of the activities).
   A cut that only peels off a few leftover activities is used only if no cut is balanced. Without this rule real
   logs turn into very deep, lopsided hierarchies.
4. If a cut gives more than *max children* parts, consecutive parts (sequence) or the smallest parts are merged.
5. Nothing is deleted: a collapsed subprocess shows the summed frequency of all edges that enter / leave it.

BPMN files are only converted to a DFG (gateways are contracted, sub-process contents are ignored), so BPMN is
decomposed in the same way as logs. `data/claims.bpmn` has a rework loop and shows the SESE step in action.

## Files

| file | purpose |
|---|---|
| `decompose.py` | loading, cuts, hierarchy, statistics |
| `naming.py` | optional LLM naming with Azure OpenAI |
| `app.py`, `static/index.html` | backend (FastAPI) and UI (Cytoscape.js) |
| `make_sample_logs.py`, `data/` | synthetic demo logs and two BPMN examples (`claims.bpmn` is hand-written, not generated) |
| `test_decompose.py` | sanity checks (every activity once in the tree, no edge lost) and before/after table |

## Licence

The code is released under the MIT licence (see `LICENSE`). The papers we build on are cited in the report and
are not included; the event logs keep the licences of their original publishers.
