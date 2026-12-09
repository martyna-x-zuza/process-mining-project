"""Decomposition of a Directly-Follows Graph (DFG) into a hierarchy of subprocesses.

Pipeline
  1. load a log (XES / CSV) or a BPMN model and turn it into a DFG with frequencies
  2. recursively split the set of activities:
       a) exclusive-choice cut   - weakly connected components      (Inductive Miner)
       b) sequence cut           - ordered strongly connected parts (Inductive Miner)
       c) SESE fragments         - single-entry single-exit regions (Refined Process Structure Tree)
       d) fallback               - Louvain community detection      (Fuzzy-Mining-like clustering)
  3. enforce a maximum number of children per subprocess
  4. name every subprocess (heuristic; optional LLM in naming.py)

Nothing is deleted: the hierarchy only groups activities, all edges stay in the graph.
"""
import csv
import gzip
import io
from pathlib import Path
import xml.etree.ElementTree as ET
from collections import Counter

import networkx as nx

START, END = "__start__", "__end__"


# ----------------------------------------------------------------------------- loading
def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _traces_from_xes(f):
    """Generator over the traces of an XES file (streams, so huge logs are fine)."""
    cur = None
    for ev, el in ET.iterparse(f, events=("start", "end")):
        t = _local(el.tag)
        if ev == "start" and t == "trace":
            cur = []
        elif ev == "end" and t == "event" and cur is not None:
            for c in el:
                if _local(c.tag) == "string" and c.get("key") == "concept:name":
                    cur.append(c.get("value"))
                    break
            el.clear()
        elif ev == "end" and t == "trace":
            if cur:
                yield cur
            cur = None
            el.clear()


def _traces_from_csv(f):
    text = f.read().decode("utf-8-sig", errors="replace")
    delim = ";" if text.split("\n", 1)[0].count(";") > text.split("\n", 1)[0].count(",") else ","
    rows = list(csv.DictReader(io.StringIO(text), delimiter=delim))
    if not rows:
        return []
    cols = list(rows[0].keys())
    low = {c.lower().strip(): c for c in cols}

    def pick(cands, default):
        for c in cands:
            if c in low:
                return low[c]
        return default

    case = pick(["case:concept:name", "case_id", "case id", "caseid", "case"], cols[0])
    act = pick(["concept:name", "activity", "event", "task"], cols[1] if len(cols) > 1 else cols[0])
    ts = pick(["time:timestamp", "timestamp", "time", "start_time", "complete_timestamp"], None)
    if ts:  # ISO timestamps sort correctly as strings; sort is stable, so file order breaks ties
        rows.sort(key=lambda r: r[ts])
    by_case = {}
    for r in rows:
        by_case.setdefault(r[case], []).append(r[act])
    return list(by_case.values())


def _dfg_from_traces(traces):
    edges, freq = Counter(), Counter()
    for t in traces:
        freq.update(t)
        edges[(START, t[0])] += 1
        edges[(t[-1], END)] += 1
        for a, b in zip(t, t[1:]):
            edges[(a, b)] += 1
    return edges, freq


_TASKS = {"task", "usertask", "servicetask", "manualtask", "scripttask",
          "businessruletask", "sendtask", "receivetask", "callactivity"}


def _dfg_from_bpmn(f):
    """Tasks become activities; gateways and events are contracted away (every flow counts 1)."""
    root = ET.parse(f).getroot()
    parent = {c: p for p in root.iter() for c in p}
    nodes, flows = {}, {}
    for el in root.iter():
        t = _local(el.tag).lower()
        if any(_local(a.tag).lower() == "subprocess" for a in _ancestors(el, parent)):
            continue  # nested content of an embedded sub-process is ignored
        if t == "sequenceflow":
            flows.setdefault(el.get("sourceRef"), []).append(el.get("targetRef"))
        elif el.get("id"):
            nodes[el.get("id")] = (t, el.get("name") or el.get("id"))

    def next_acts(nid, seen):
        for tgt in flows.get(nid, []):
            if tgt in seen or tgt not in nodes:
                continue
            seen.add(tgt)
            kind, name = nodes[tgt]
            if kind in _TASKS or kind == "subprocess":
                yield name
            elif kind == "endevent":
                yield END
            else:
                yield from next_acts(tgt, seen)

    edges, freq = Counter(), Counter()
    for nid, (kind, name) in nodes.items():
        if kind == "startevent":
            for a in next_acts(nid, {nid}):
                edges[(START, a)] += 1
        elif kind in _TASKS or kind == "subprocess":
            freq[name] += 1
            for a in next_acts(nid, {nid}):
                edges[(name, a)] += 1
    return edges, freq


def _ancestors(el, parent):
    while el in parent:
        el = parent[el]
        yield el


def _dfg_from_tgf(f):
    """TGF = a ready-made DFG: lines `id label`, a line `#`, then lines `source target frequency`.
    The labels `|>` and `[]` are the start and end of the process."""
    labels, edges, in_edges = {}, Counter(), False
    for line in f.read().decode("utf-8", errors="replace").splitlines():
        line = line.strip()
        if line == "#":
            in_edges = True
        elif not line:
            continue
        elif not in_edges:
            nid, _, label = line.partition(" ")
            labels[nid] = START if label == "|>" else END if label == "[]" else label
        else:
            a, b, w = line.split()[:3]
            edges[(labels[a], labels[b])] += float(w)
    inflow, outflow = Counter(), Counter()
    for (a, b), w in edges.items():
        inflow[b] += w
        outflow[a] += w
    # TGF has no event counts: an activity happens about as often as it is entered / left
    freq = Counter({a: max(inflow[a], outflow[a]) for a in set(inflow) | set(outflow) if a not in (START, END)})
    return edges, freq


def load_dfg(filename, source):
    """-> (edges Counter[(a, b)], activity frequency Counter). START/END are virtual nodes.

    filename - decides the format: .xes, .csv, .bpmn, .tgf, each optionally with .gz
    source   - the bytes of the file or a pathlib.Path
    """
    name = filename.lower()
    gz = name.endswith(".gz")
    ext = name[:-3].rsplit(".", 1)[-1] if gz else name.rsplit(".", 1)[-1]
    f = open(source, "rb") if isinstance(source, Path) else io.BytesIO(source)
    if gz:
        f = gzip.GzipFile(fileobj=f)
    with f:
        if ext == "xes":
            return _dfg_from_traces(_traces_from_xes(f))
        if ext == "csv":
            return _dfg_from_traces(_traces_from_csv(f))
        if ext in ("bpmn", "xml"):
            return _dfg_from_bpmn(f)
        if ext == "tgf":
            return _dfg_from_tgf(f)
    raise ValueError("Unsupported file type: use .xes, .csv, .bpmn or .tgf (optionally .gz)")


# ----------------------------------------------------------------------------- cuts
def _choice_cut(dg):
    parts = [set(c) for c in nx.weakly_connected_components(dg)]
    return parts if len(parts) > 1 else None


def _sequence_cut(dg):
    """Condense SCCs, merge SCCs that cannot reach each other, return the parts in order."""
    cond = nx.condensation(dg)
    reach = {n: nx.descendants(cond, n) for n in cond}
    uf = {n: n for n in cond}

    def find(x):
        while uf[x] != x:
            uf[x] = uf[uf[x]]
            x = uf[x]
        return x

    nodes = list(cond)
    for i, a in enumerate(nodes):
        for b in nodes[i + 1:]:
            if b not in reach[a] and a not in reach[b]:
                uf[find(a)] = find(b)
    sets = {}
    for n in cond:
        sets.setdefault(find(n), set()).update(cond.nodes[n]["members"])
    if len(sets) < 2:
        return None
    owner = {a: k for k, s in sets.items() for a in s}
    meta = nx.DiGraph()
    meta.add_nodes_from(sets)
    meta.add_edges_from((owner[u], owner[v]) for u, v in dg.edges if owner[u] != owner[v])
    if not nx.is_directed_acyclic_graph(meta):
        return None
    return [sets[k] for k in nx.topological_sort(meta)]


def _sese_fragments(edges, act_freq, noise, max_candidates=2500):
    """Canonical single-entry single-exit (SESE) fragments, in the spirit of the RPST.

    A fragment is a set of activities R with an entry activity u and an exit activity v such that
    R = {x : u dominates x and v post-dominates x}, every edge coming from outside R ends in u and
    every edge leaving R starts in v. As in the RPST, only canonical fragments are kept: those that
    do not overlap with any other fragment, so the result is a nested (tree-like) family.
    (The original RPST uses triconnected components for a linear-time computation; with dominators
    the same idea is easy to write down and fast enough for process models.)
    """
    strongest = {}
    for (a, b), f in edges.items():
        strongest[a] = max(strongest.get(a, 0), f)
    g = nx.DiGraph()
    g.add_nodes_from([START, END, *act_freq])
    for (a, b), f in edges.items():
        if a != b and (a in act_freq or a == START) and (b in act_freq or b == END) and f >= noise * strongest[a]:
            g.add_edge(a, b)
    idom = nx.immediate_dominators(g, START)
    ipdom = nx.immediate_dominators(g.reverse(copy=False), END)
    idom.setdefault(START, START)  # (newer networkx versions leave the root out)
    ipdom.setdefault(END, END)

    def subtree_sets(tree):  # node -> set of activities below it in the (post)dominator tree
        depth = {}

        def dep(n):
            if n not in depth:
                depth[n] = 0 if tree[n] == n else 1 + dep(tree[n])
            return depth[n]

        sub = {n: ({n} if n in act_freq else set()) for n in tree}
        for n in sorted(tree, key=dep, reverse=True):
            if tree[n] != n:
                sub[tree[n]] |= sub[n]
        return sub

    dom, pdom = subtree_sets(idom), subtree_sets(ipdom)
    found = set()
    for u in act_freq:
        if u not in idom or u not in ipdom:
            continue
        v = u
        while v is not None:
            if v in act_freq:
                region = dom[u] & pdom[v]
                if len(region) >= 2 and u in region and v in region and \
                        all(p in region or x == u for x in region for p in g.predecessors(x)) and \
                        all(s in region or x == v for x in region for s in g.successors(x)):
                    found.add(frozenset(region))
            nxt = ipdom.get(v)
            v = None if nxt == v else nxt
        if len(found) > max_candidates:
            return []  # too many (long chains): skip this step, the other cuts still work
    # like in the RPST a fragment is its set of edges (neighbouring fragments may share a boundary activity)
    eidx = {e: i for i, e in enumerate(e for e in g.edges if START not in e and END not in e)}
    masks = [(sum(1 << eidx[(x, y)] for x, y in g.subgraph(f).edges), f) for f in found]
    canonical = []
    for m, f in masks:
        if not any((m & m2) and (m & m2) != m and (m & m2) != m2 for m2, _ in masks):
            canonical.append(set(f))
    return canonical


def _rpst_cut(nodes, fragments):
    """Largest SESE fragments inside `nodes` become subprocesses; the other activities stay single."""
    inside = sorted((f for f in fragments if f < nodes), key=len, reverse=True)
    picked = []
    for f in inside:
        if all(f.isdisjoint(p) for p in picked):
            picked.append(f)
    if not picked:
        return None
    rest = nodes - set().union(*picked)
    parts = picked + [{a} for a in sorted(rest)]
    return parts if len(parts) > 1 else None


def _community_cut(ug):
    for res in (1.0, 2.0, 4.0):
        parts = nx.community.louvain_communities(ug, weight="weight", seed=1, resolution=res)
        if len(parts) > 1:
            return [set(p) for p in parts]
    return None


# ----------------------------------------------------------------------------- hierarchy
def decompose(edges, act_freq, max_size=7, noise=0.0):
    """Build the hierarchy. Returns a JSON-ready dict (see README for the format).

    max_size - preferred maximum number of children of a subprocess
    noise    - ignore edges rarer than noise * (strongest outgoing edge of the source) when
               looking for cuts (the edges are still shown in the result)
    """
    max_size = max(2, int(max_size))
    acts = sorted(act_freq)
    full = nx.DiGraph()
    full.add_nodes_from(acts)
    for (a, b), f in edges.items():
        if a in act_freq and b in act_freq and a != b:
            full.add_edge(a, b, weight=f)
    strongest = {a: max((d["weight"] for _, _, d in full.out_edges(a, data=True)), default=0) for a in acts}
    cutg = nx.DiGraph()
    cutg.add_nodes_from(acts)
    cutg.add_edges_from((u, v) for u, v, d in full.edges(data=True) if d["weight"] >= noise * strongest[u])

    fragments = _sese_fragments(edges, act_freq, noise)

    def split(nodes):
        """Try the cuts in order and take the first balanced one (largest part <= 80 % of the nodes).
        A cut that only peels off a few leftover activities makes the hierarchy deep and lopsided, so
        it is used only if no cut is balanced (then the least lopsided one wins)."""
        dg = cutg.subgraph(nodes)
        tries = [lambda: _choice_cut(dg), lambda: _sequence_cut(dg), lambda: _rpst_cut(set(nodes), fragments),
                 lambda: _community_cut(_undirected(nodes))]
        names = ["choice", "sequence", "sese", "community"]
        best = (None, None)
        for name, attempt in zip(names, tries):
            parts = attempt()
            if not parts:
                continue
            if max(map(len, parts)) <= 0.8 * len(nodes):
                return name, parts
            if best[1] is None or max(map(len, parts)) < max(map(len, best[1])):
                best = (name, parts)
        return best

    def _undirected(nodes):
        ug = nx.Graph()
        ug.add_nodes_from(nodes)
        for u, v, d in full.subgraph(nodes).edges(data=True):
            w = d["weight"] + (ug[u][v]["weight"] if ug.has_edge(u, v) else 0)
            ug.add_edge(u, v, weight=w)
        return ug

    def limit(kind, parts):
        """Reduce the number of parts to max_size."""
        if len(parts) <= max_size:
            return parts
        if kind == "sequence":  # keep the order: cut the list into max_size consecutive chunks
            n = len(parts)
            bounds = [round(i * n / max_size) for i in range(max_size + 1)]
            return [set().union(*parts[bounds[i]:bounds[i + 1]]) for i in range(max_size)]
        parts = sorted(parts, key=len)  # otherwise merge the smallest parts into one
        k = len(parts) - max_size + 1
        return [set().union(*parts[:k])] + parts[k:]

    groups = {}  # id -> {"children": [ids], "members": [activities]}
    counter = [0]

    def build(nodes):
        counter[0] += 1
        gid = f"g{counter[0]}"
        groups[gid] = {"members": sorted(nodes), "children": []}
        if len(nodes) <= max_size:
            groups[gid]["children"] = sorted(nodes)
            return gid
        kind, parts = split(nodes)
        if not parts:  # cannot split further: oversized flat group
            groups[gid]["children"] = sorted(nodes)
            groups[gid]["cut"] = "none"
            return gid
        groups[gid]["cut"] = kind
        groups[gid]["children"] = [build(p) if len(p) > 1 else next(iter(p)) for p in limit(kind, parts)]
        return gid

    root = build(set(acts)) if acts else "g0"
    if not acts:
        groups[root] = {"members": [], "children": []}
    parent = {c: g for g, v in groups.items() for c in v["children"]}
    for g, v in groups.items():
        top = sorted(v["members"], key=lambda a: -act_freq[a])[:2]
        extra = len(v["members"]) - len(top)
        v["label"] = ", ".join(top) + (f" +{extra}" if extra else "")
        v["size"] = len(v["members"])
        v["parent"] = parent.get(g)
    return {
        "root": root,
        "groups": groups,
        "activities": {a: {"freq": act_freq[a], "parent": parent[a]} for a in acts},
        "edges": [[a, b, f] for (a, b), f in sorted(edges.items())],
        "stats": stats(edges, act_freq, groups, root, parent),
    }


def stats(edges, act_freq, groups, root, parent):
    """Numbers for the before/after comparison."""
    def depth(n):
        return 1 + max((depth(c) for c in groups[n]["children"] if c in groups), default=0)

    def top_of(a):  # child of the root that contains activity a
        while parent[a] != root:
            a = parent[a]
        return a

    top_edges = {(top_of(a), top_of(b)) for (a, b) in edges
                 if a in act_freq and b in act_freq and top_of(a) != top_of(b)}
    return {
        "activities": len(act_freq),
        "edges": sum(1 for a, b in edges if a in act_freq and b in act_freq),
        "top_nodes": len(groups[root]["children"]),
        "top_edges": len(top_edges),
        "depth": depth(root),
        "max_children": max(len(g["children"]) for g in groups.values()),
        "groups": len(groups) - 1,
        "cuts": dict(Counter(g.get("cut") for g in groups.values() if g.get("cut"))),
    }
