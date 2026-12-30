"""m5: before (m4 run, importer 8d0a7eb) vs after (this run) for the builds of results/m5/<set>."""
import json, glob, re, sys, collections
from pathlib import Path
H = Path(__file__).resolve().parent.parent / "results"
def l1(files):
    out = {}
    for f in files:
        d = json.load(open(f, encoding="utf-8"))
        for k, b in d.items(): out[k] = b
    return out
def l2(files):
    out = {}
    for f in files:
        for line in open(f, encoding="utf-8", errors="replace"):
            m = re.match(r"(PASS|FAIL) (\w+) ?(.*)", line.strip())
            if m: out[m.group(2)] = (m.group(1), m.group(3))
    return out
def warns(files):
    out = {}
    for f in files:
        for b in json.load(open(f, encoding="utf-8")):
            out[Path(b["xml"]).stem] = (b.get("warnings", []), b.get("errors", []), b.get("previewSuccess"))
    return out
def stats(tag):
    ids = [l.split("\t")[1] for l in open(H / tag / "rows.tsv", encoding="utf-8") if l.strip()]
    before = (l1(glob.glob(str(H / "m4/b*/layer1.json"))), l2(glob.glob(str(H / "m4/b*/layer2.log"))), warns(glob.glob(str(H / "m4/b*/import.json"))))
    after = (l1([H / tag / "layer1.json"]), l2([H / tag / "layer2.log"]), warns([H / tag / "import.json"]))
    res = {}
    for name, (a, b, c) in (("before", before), ("after", after)):
        diffbuilds = [i for i in ids if i in a and a[i].get("diffs")]
        silent = [i for i in ids if i in a and any(not d["in_warnings"] for d in a[i].get("diffs", []))]
        cats = collections.Counter(d["category"] for i in ids if i in a for d in a[i].get("diffs", []))
        passed = [i for i in ids if b.get(i, ("", ""))[0] == "PASS"]
        nw = sum(len(c[i][0]) for i in ids if i in c)
        errs = [i for i in ids if i in c and c[i][1]]
        skipped = sum(1 for i in ids if i in c for w in c[i][0] if w.startswith("Skipped item") or w.startswith("Jewel '"))
        res[name] = dict(n=len(ids), diffbuilds=len(diffbuilds), silentbuilds=len(silent), l2pass=len(passed), warnings=nw,
                         skipped_items=skipped, preview_errors=errs, cats=dict(cats), failing=sorted(set(ids) - set(passed)))
    return res
for tag in sys.argv[1:]:
    r = stats(tag)
    print("##", tag)
    for k in ("before", "after"):
        x = r[k]; print(k, {a: b for a, b in x.items() if a not in ("cats", "failing")})
        print("   layer1 categories:", x["cats"])
    print("   l2 newly passing:", sorted(set(r["before"]["failing"]) - set(r["after"]["failing"])))
    print("   l2 newly failing:", sorted(set(r["after"]["failing"]) - set(r["before"]["failing"])))
