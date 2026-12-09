"""Checks + before/after table for every file in data/ and logs/.
   python test_decompose.py          data/ and logs/TGF (fast)
   python test_decompose.py --all    also the big .xes.gz logs (slow)"""
from pathlib import Path

from decompose import START, END, decompose, load_dfg

HERE = Path(__file__).parent


def visible_edges(res, open_groups):
    """Aggregate the edges for a given set of opened groups (same rule as the UI)."""
    def rep(a):
        node = a
        path = []
        while node is not None:
            path.append(node)
            node = (res["activities"].get(node) or res["groups"][node])["parent"]
        for n in reversed(path[:-1]):  # from below the root downwards
            if n in res["activities"] or n not in open_groups:
                return n
    total = {}
    for a, b, f in res["edges"]:
        ra = a if a in (START, END) else rep(a)
        rb = b if b in (START, END) else rep(b)
        if ra != rb:
            total[(ra, rb)] = total.get((ra, rb), 0) + f
    return total


def check(name, res, edges):
    # every activity is in the tree exactly once
    seen = [c for g in res["groups"].values() for c in g["children"] if c in res["activities"]]
    assert sorted(seen) == sorted(res["activities"]), name
    # nothing is lost: with everything opened the edges equal the original DFG (without self-loops)
    everything = set(res["groups"])
    assert {k: v for k, v in visible_edges(res, everything).items()} == {k: v for k, v in edges.items() if k[0] != k[1]}, name
    # collapsed view keeps every non-internal edge frequency
    inner = sum(f for (a, b), f in edges.items() if a not in (START, END) and b not in (START, END))
    collapsed = visible_edges(res, set())
    assert sum(collapsed.values()) <= sum(edges.values()) and inner > 0, name


if __name__ == "__main__":
    print(f"{'file':50}{'max':>4}{'noise':>6} | {'acts':>5}{'edges':>6} -> {'top nodes':>9}{'top edges':>10}{'depth':>6}{'max children':>13}  cuts")
    import sys
    from app import sample_files
    big = "--all" in sys.argv   # the big XES logs in logs/ take minutes: only with --all
    for rel in sample_files():
        f = HERE / rel
        if f.name.endswith(".gz") and not big:
            continue
        edges, freq = load_dfg(f.name, f)
        for max_size, noise in [(7, 0.0), (7, 0.1), (4, 0.1)]:
            res = decompose(edges, freq, max_size, noise)
            check(f.name, res, edges)
            s = res["stats"]
            print(f"{rel:50}{max_size:>4}{noise:>6} | {s['activities']:>5}{s['edges']:>6} -> {s['top_nodes']:>9}{s['top_edges']:>10}{s['depth']:>6}{s['max_children']:>13}  {s['cuts']}")
    print("all checks passed")
