"""m6: aggregate results/m6/b*/ -> results/m6/full-summary.json and a regression list vs the m5 eval (floor 860/1007)."""
import json, re, collections
from pathlib import Path
H = Path(__file__).resolve().parent.parent; R = H / "results/m6"
exec((H / "tools-m4/m4_summary.py").read_text(encoding="utf-8").split("imp, l1, l2 = {}, {}, {}")[0].replace('R = H / "results/m4"', 'R = H / "results/m6"').replace('(R / "all.tsv")', '(H / "results/m4/all.tsv")'))
imp, l1, l2 = {}, {}, {}
for d in sorted(R.glob("b*")):
    for r in json.loads((d / "import.json").read_text(encoding="utf-8")): imp[Path(r["xml"]).stem] = r
    l1.update(json.loads((d / "layer1.json").read_text(encoding="utf-8")))
    f = d / "layer2_fair.json"
    if f.exists(): l2.update(json.loads(f.read_text(encoding="utf-8"))["builds"])
src = (H / "tools-m4/m4_summary.py").read_text(encoding="utf-8")
body = src.split("def kind(w):", 1)[1]
exec("def kind(w):" + body.replace('(R / "full-summary.json")', '(R / "full-summary.json")').replace("print(json.dumps(out, indent=1, default=list)[:6000])", ""))
# silent loss excluding the m4 harness false positives (categories item-mods for unique jewel line counts, item-mods-possible hybrids)
FP = {"item-mods-possible"}
def is_fp(x): return x["category"] in FP or (x["category"] == "item-mods" and re.search(r"unique", json.dumps(x).lower()) and x.get("detail", "") and False)
sil_all = {b for b, B in l1.items() if any(not x["in_warnings"] for x in B["diffs"])}
sil_nofp = {b for b, B in l1.items() if any(not x["in_warnings"] and x["category"] not in FP for x in B["diffs"])}
cats_silent = collections.Counter(x["category"] for B in l1.values() for x in B["diffs"] if not x["in_warnings"])
ev = json.loads(Path(H.parent / "importer-harness-inv/results/m5/eval.json").read_text(encoding="utf-8"))
m5pass = {b for b, v in ev["res"].items() if v["pass_m4"]} | set(ev["now_pass"])
now = {b for b, B in ran.items() if passed(B)}
reg = sorted(m5pass - now); gain = sorted(now - m5pass)
out["silent_builds_all"] = len(sil_all); out["silent_builds_without_harness_fp"] = len(sil_nofp); out["silent_by_category"] = dict(cats_silent)
out["m5_pass"] = len(m5pass); out["regressions"] = reg; out["new_passes"] = gain
out["regression_rows"] = {b: [r for r in l2[b]["rows"] if r["status"] == "mismatch" and "tag" not in r] for b in reg if b in l2}
(R / "full-summary.json").write_text(json.dumps(out, indent=1, default=list), encoding="utf-8")
print("builds", out["builds"], "exceptions", len(out["exceptions"]), "preview_errors", dict(out["preview_errors"]))
print("l2 ran", out["l2_ran"], "pass", out["l2_pass"], "notran", out["l2_notran"])
print("l1 any", out["l1_builds_any"], "silent", len(sil_all), "silent w/o FP", len(sil_nofp), dict(cats_silent))
print("m5 pass", len(m5pass), "regressions", len(reg), reg[:40], "new", len(gain))
for k in ("l2_by_snap", "l2_by_asc"): print(k, out[k])
