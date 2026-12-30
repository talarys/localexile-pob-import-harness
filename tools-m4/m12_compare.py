"""m12: pass counts, warnings and skipped-modifier list for results/<tag>/b*, compared with results/<base>/b*.
  python -I tools-m4/m12_compare.py m11 m12"""
import json, glob, sys, collections, re
from pathlib import Path
H = Path(__file__).resolve().parent.parent
def load(tag):
    l2, imp = {}, {}
    for d in sorted(glob.glob(str(H / f"results/{tag}/b*"))):
        l2.update(json.load(open(d + "/layer2_fair.json", encoding="utf-8"))["builds"])
        for r in json.load(open(d + "/import.json", encoding="utf-8")): imp[Path(r["xml"]).stem] = r
    return l2, imp
def passed(B): return B["ran"] and not [r for r in B["rows"] if r["status"] == "mismatch" and "tag" not in r]
a2, ai = load(sys.argv[1]); b2, bi = load(sys.argv[2])
print("builds", len(ai), len(bi))
pa = {k for k, v in a2.items() if passed(v)}; pb = {k for k, v in b2.items() if passed(v)}
print("pass", sys.argv[1], len(pa), sys.argv[2], len(pb), "regressions", sorted(pa - pb), "new", sorted(pb - pa))
print("exceptions", sum(1 for r in bi.values() if r["exception"]), "preview fail", sum(1 for r in bi.values() if not r["previewSuccess"]))
def skipped(imp):
    c = collections.Counter(); builds = collections.defaultdict(set)
    for k, r in imp.items():
        for w in r["warnings"]:
            if w.startswith("Skipped modifier"): c[w] += 1; builds[w].add(k)
    return c, builds
ca, _ = skipped(ai); cb, bb = skipped(bi)
print("skipped-modifier warnings", sum(ca.values()), "->", sum(cb.values()), "distinct", len(ca), "->", len(cb))
for w, n in cb.most_common(): print(n, len(bb[w]), w[:200])
