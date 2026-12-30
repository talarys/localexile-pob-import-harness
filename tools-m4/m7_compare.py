"""m7: aggregate results/<tag>/b*/ and compare layer 2 (--expect) with m6. python -I tools-m4/m7_compare.py m7/r1"""
import json, glob, sys, collections
H = __import__("pathlib").Path(__file__).resolve().parent.parent
def load(pat, key=None):
    out = {}
    for f in glob.glob(str(H / pat)):
        d = json.load(open(f, encoding="utf-8")); out.update(d["builds"] if key else d)
    return out
tag = sys.argv[1]
old = load("results/m6/b*/layer2_fair.json", 1); new = load(f"results/{tag}/b*/layer2_fair.json", 1)
def untagged(B): return [r for r in B["rows"] if r["status"] == "mismatch" and "tag" not in r]
def ok(B): return B["ran"] and not untagged(B)
po = {b for b, B in old.items() if ok(B)}; pn = {b for b, B in new.items() if ok(B)}
print("m6 pass", len(po), "now pass", len(pn), "of", len(new))
print("regressions (pass in m6, fail now):", len(po - pn)); print("new passes:", len(pn - po))
for b in sorted(po - pn):
    print(" ", b[:12], [(r["key"], r["pob"], r["server"], (old[b]["rows"] and next((x.get("tag") for x in old[b]["rows"] if x["key"] == r["key"]), None)) or "") for r in untagged(new[b])])
for b in sorted(pn - po): print("  new pass", b[:12])
