"""m4: aggregate results/m4/b*/ into results/m4/full-summary.json (numbers) ; the markdown is written by hand from it."""
import json, glob, re, collections
from pathlib import Path
H = Path(__file__).resolve().parent.parent; R = H / "results/m4"
meta = {}
for l in (R / "all.tsv").read_text(encoding="utf-8").splitlines():
    p = l.split("\t"); meta[p[1]] = {"cls": p[2], "asc": p[3], "level": p[4], "skill": p[5], "snap": p[7]}
imp, l1, l2 = {}, {}, {}
for d in sorted(R.glob("b*")):
    for r in json.loads((d / "import.json").read_text(encoding="utf-8")): imp[Path(r["xml"]).stem] = r
    l1.update(json.loads((d / "layer1.json").read_text(encoding="utf-8")))
    f = d / "layer2_fair.json"
    if f.exists(): l2.update(json.loads(f.read_text(encoding="utf-8"))["builds"])
def kind(w):
    for k, rx in [("reconstructed-from-totals", r"reconstructed \S+ and"), ("kept-value-beyond-native-roll", r"kept a value beyond"),
                  ("skipped-modifier-unsupported", r"^Skipped modifier on"), ("item-aura-not-restorable", r"granted by an item\)"),
                  ("autoexertion-not-restored", r"Autoexertion"), ("energy-blade-sword-skipped", r"Skipped the sword behind"),
                  ("unique-not-completed-from-world-db", r"could not be completed from world.db"), ("catalyst-not-named", r"names no catalyst"),
                  ("rare-name-no-words-match", r"no native Words.dat"), ("defence-totals-not-matched", r"defence totals could not be matched"),
                  ("item-skipped", r"^Skipped item in"), ("jewel-base-ambiguous", r"^Jewel .*native base is ambiguous")]:
        if re.search(rx, w): return k
    return "other"
def norm(w): return re.sub(r"\d+(\.\d+)?", "N", w)[:150]
out = {}
out["builds"] = len(imp); out["exceptions"] = [r["name"] for r in imp.values() if r["exception"]]
out["preview_errors"] = collections.Counter(e[:120] for r in imp.values() for e in r["errors"])
out["applied_ok"] = sum(1 for r in imp.values() if r["applied"] and r["applied"]["Ok"])
wk = collections.Counter(); wkb = collections.defaultdict(set); wn = collections.Counter(); wnb = collections.defaultdict(set)
for b, r in imp.items():
    for w in r["warnings"]:
        wk[kind(w)] += 1; wkb[kind(w)].add(b); wn[norm(w)] += 1; wnb[norm(w)].add(b)
out["warn_total"] = sum(wk.values()); out["warn_builds"] = sum(1 for r in imp.values() if r["warnings"])
out["warn_kinds"] = [(k, v, len(wkb[k])) for k, v in wk.most_common()]
out["warn_top"] = [(k, v, len(wnb[k])) for k, v in wn.most_common(10)]
cat = collections.defaultdict(list)
for b, B in l1.items():
    for x in B["diffs"]: cat[x["category"]].append((b, x))
out["l1"] = {k: {"diffs": len(v), "builds": len({b for b, _ in v}), "silent": sum(not x["in_warnings"] for _, x in v),
                 "silent_builds": len({b for b, x in v if not x["in_warnings"]}), "ex": sorted({b for b, _ in v})[:3]} for k, v in cat.items()}
out["l1_builds_any"] = sum(1 for B in l1.values() if B["diffs"]); out["l1_builds_silent"] = sum(1 for B in l1.values() if any(not x["in_warnings"] for x in B["diffs"]))
ran = {b: B for b, B in l2.items() if B["ran"]}
def passed(B): return not [r for r in B["rows"] if r["status"] == "mismatch" and "tag" not in r]
out["l2_ran"] = len(ran); out["l2_pass"] = sum(passed(B) for B in ran.values()); out["l2_notran"] = [b for b, B in l2.items() if not B["ran"]]
for key, fn in (("by_class", lambda b: meta[b]["cls"]), ("by_asc", lambda b: meta[b]["asc"]), ("by_snap", lambda b: meta[b]["snap"])):
    t = collections.Counter(); p = collections.Counter()
    for b, B in ran.items(): t[fn(b)] += 1; p[fn(b)] += passed(B)
    out["l2_" + key] = {k: (p[k], t[k]) for k in sorted(t)}
st = collections.defaultdict(list); tg = collections.Counter(); tgb = collections.defaultdict(set)
for b, B in ran.items():
    for r in B["rows"]:
        if r["status"] == "mismatch":
            if "tag" in r: tg[r["tag"]] += 1; tgb[r["tag"]].add(b)
            else: st[(r["key"], "server-higher" if r["server"] > r["pob"] else "server-lower")].append((b, r["pob"], r["server"]))
out["l2_untagged"] = sorted(((k[0], k[1], len(v), len({b for b, _, _ in v}), v[0]) for k, v in st.items()), key=lambda x: -x[3])
out["l2_tags"] = [(k, v, len(tgb[k])) for k, v in tg.most_common()]
fb = collections.Counter(); 
for b, B in ran.items():
    for r in B["rows"]:
        if r["status"] == "mismatch" and "tag" not in r: fb[b] += 1
out["l2_fail_stat_count_hist"] = dict(collections.Counter(min(v, 6) for v in fb.values()))
(R / "full-summary.json").write_text(json.dumps(out, indent=1, default=list), encoding="utf-8")
print(json.dumps(out, indent=1, default=list)[:6000])
