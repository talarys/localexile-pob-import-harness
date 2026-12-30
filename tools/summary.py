"""Builds results/<tag>/summary.md and gaps.json from import.json, layer1.json, layer2.json, layer2_auras.json."""
import argparse, json, re
from collections import Counter, defaultdict
from pathlib import Path
import sys
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / "tools"))
import layer1  # noqa

ap = argparse.ArgumentParser(); ap.add_argument("--tag", default="m1"); a = ap.parse_args()
res = HERE / "results" / a.tag
imp = {Path(r["xml"]).stem: r for r in json.loads((res / "import.json").read_text(encoding="utf-8"))}
l1 = json.loads((res / "layer1.json").read_text(encoding="utf-8"))
l2 = json.loads((res / "layer2.json").read_text(encoding="utf-8"))["builds"]
l2a = json.loads((res / "layer2_auras.json").read_text(encoding="utf-8"))["builds"]
l2s = json.loads((res / "layer2_state.json").read_text(encoding="utf-8"))["builds"]
slice_rows = {l.split("\t")[1]: l.split("\t") for l in (HERE / "slice-m1.txt").read_text(encoding="utf-8").splitlines() if l and not l.startswith("#")}
SKIP_WORDS = ("skipped", "unsupported", "could not be completed", "no native")  # expected-skip style warnings

def norm_what(d):
    w = d["what"]
    w = re.sub(r"node \d+ ", "node ", w)
    w = re.sub(r" L\d+ Q\d+ in .*", "", w)
    w = re.sub(r"^(Jewel \d+|Flask \d|[A-Za-z ]+\d?|Belt Abyssal Socket \d|Boots Abyssal Socket \d)(: )", "", w)
    return w

gaps = defaultdict(lambda: {"builds": set(), "silent": 0, "n": 0, "example": None, "warning": None})
for bid, b in l1.items():
    for d in b["diffs"]:
        cat = d["category"]
        key = (cat, norm_what(d) if cat in ("passive", "ascendancy-node", "gem", "item", "mastery", "passive-extra") else "(see examples)")
        if cat in ("item-mods",):
            key = (cat, re.sub(r".*: ", "", d["what"]).split(" fewer")[0].split(" all mods")[0])
        g = gaps[key]; g["builds"].add(bid); g["n"] += 1; g["silent"] += (not d["in_warnings"])
        if g["example"] is None: g["example"] = (bid, d["what"], d["pob"], d["saved"])
        if d["in_warnings"] and g["warning"] is None:
            toks = [t for t in re.split(r"[:()]", d["what"]) if len(t) > 3]
            for w in imp[bid]["warnings"]:
                if any(t.strip().lower() in w.lower() for t in toks): g["warning"] = w[:200]; break
# aggregate by category for the headline, and per-name list
cat_count = Counter(); cat_builds = defaultdict(set); cat_silent = Counter()
for (cat, _), g in gaps.items():
    cat_count[cat] += g["n"]; cat_builds[cat] |= g["builds"]; cat_silent[cat] += g["silent"]

# layer pass/fail
def l1_status(b):
    if not b["imported"]: return "FAIL(import)"
    if any(not d["in_warnings"] for d in b["diffs"]): return "FAIL"
    return "warned" if b["diffs"] else "pass"
def l2_status(b):
    if not b["ran"]: return "FAIL(run)"
    bad = [r for r in b["rows"] if r["status"] != "match" and r["key"] not in ("ManaUnreserved", "LifeUnreserved")]
    return "pass" if not bad else f"FAIL({len(bad)})"

def req_unmet(bid, dump_rows):
    pob = layer1.read_pob(imp[bid]["xml"]); s = pob["stats"]
    srv = {r["key"]: r["server"] for r in dump_rows}
    out = []
    for req, key in (("ReqStr", "Str"), ("ReqDex", "Dex"), ("ReqInt", "Int")):
        if s.get(req, 0) > (srv.get(key) or 0) + 0.5: out.append(f"{key} {s[req]:.0f}>{srv.get(key) or 0:.0f}")
    return out

lines = ["# Importer harness, milestone 1 results", "",
         f"Slice: {len(imp)} PoE1 builds from corpus-public (treeVersion 3_29: allflame/2026-09-27 and covens/day-1), all 19 ascendancies each. "
         "Importer: Waypoint upstream/main (Preview + CreateAndApply into a scratch DB). Stats: server `character-stats` in area 1_1_2.", ""]
n = len(imp)
imported = sum(b["imported"] for b in l1.values())
s1 = Counter(l1_status(b) for b in l1.values())
s2 = Counter(l2_status(b) for b in l2.values()); s2a = Counter(l2_status(b) for b in l2a.values()); s2s = Counter(l2_status(b) for b in l2s.values())
def passfail(c): return f"{c['pass']} pass, {sum(v for k, v in c.items() if k.startswith('FAIL'))} fail"
lines += ["## Pass rates", "",
          f"- Import (preview + apply succeeded): {imported}/{n}",
          f"- Layer 1 (structure): {s1.get('pass',0)} clean, {s1.get('warned',0)} only warned diffs, {s1.get('FAIL',0)} with at least one silent loss, of {n}",
          f"- Layer 2 (server stats vs PoB, 1%), as imported (importer saves no active auras): {passfail(s2)}",
          f"- Layer 2 with the suite's active-aura step applied to a copy: {passfail(s2a)}",
          f"- Layer 2 with auras and the combat state PoB's own Config assumed (charges, flasks, onslaught) applied to a copy: {passfail(s2s)}",
          "  (a build passes when every mapped stat except Life/ManaUnreserved is within 1%; Life/ManaUnreserved depend on reservation, see below)", ""]
tot = sum(cat_count.values()); sil = sum(cat_silent.values())
lines += [f"- Layer 1 diffs: {tot} total, {sil} silent ({100*sil/max(tot,1):.0f}%), {tot-sil} covered by an importer warning.", ""]
builds_silent = sum(1 for b in l1.values() if any(not d['in_warnings'] for d in b['diffs']))
lines += [f"- Silent-loss rate: {builds_silent}/{n} builds have at least one silent difference; per diff {100*sil/max(tot,1):.0f}%.",
          f"- Expected-skip rate: all {n} slice builds are tree 3_29; no build was skipped for version. Diffs covered by a warning (expected skips): {tot-sil}/{tot}.", ""]
lines += ["## Per build", "", "| build | class / ascendancy / main skill | L1 | L1 diffs (silent) | L2 as imported | L2 +auras | L2 +auras+state | unmet requirements |", "|---|---|---|---|---|---|---|---|"]
for bid in l1:
    r = slice_rows.get(bid, ["", bid, "", "", "", ""])
    d = l1[bid]["diffs"]
    lines.append(f"| {bid} | {r[2]} / {r[3]} / {r[5]} | {l1_status(l1[bid])} | {len(d)} ({sum(not x['in_warnings'] for x in d)}) | {l2_status(l2[bid])} | {l2_status(l2a[bid])} | {l2_status(l2s[bid])} | {', '.join(req_unmet(bid, l2a[bid]['rows'])) or '-'} |")
lines += ["", "## Gap list, ranked by builds affected (layer 1)", "",
          "| # | category | what | builds | diffs | silent | example build | importer warning |", "|---|---|---|---|---|---|---|---|---|"]
ranked = sorted(gaps.items(), key=lambda kv: (-len(kv[1]["builds"]), -kv[1]["n"]))
for i, ((cat, what), g) in enumerate(ranked[:40], 1):
    ex = g["example"]
    lines.append(f"| {i} | {cat} | {what} | {len(g['builds'])} | {g['n']} | {g['silent']} | {ex[0]} ({ex[1][:60]}) | {g['warning'] or '(none)'} |")
lines += ["", "Category totals: " + "; ".join(f"{c}: {cat_count[c]} diffs in {len(cat_builds[c])} builds ({cat_silent[c]} silent)" for c, _ in cat_count.most_common()), ""]

# stat mismatch classes
lines += ["## Stat mismatches (layer 2, auras and state applied)", "", "| stat | compared | mismatches | median pob | median server | note |", "|---|---|---|---|---|---|"]
by = defaultdict(list)
for b in l2s.values():
    for r in b["rows"]: by[r["key"]].append(r)
import statistics
for k, rows in by.items():
    bad = [r for r in rows if r["status"] != "match"]
    if not bad: lines.append(f"| {k} | {len(rows)} | 0 | | | |"); continue
    lines.append(f"| {k} | {len(rows)} | {len(bad)} | {statistics.median(r['pob'] for r in bad):.1f} | {statistics.median(r['server'] for r in bad):.1f} | |")
req_builds = [bid for bid in l2s if req_unmet(bid, l2s[bid]["rows"])]
mm_builds = [bid for bid in l2s if l2_status(l2s[bid]).startswith("FAIL")]
chaos60 = [bid for bid in l2s if any(r["key"] == "ChaosResist" and r["status"] == "mismatch" and abs(r["server"] - r["pob"] - 60) < 1.5 for r in l2s[bid]["rows"])]
lines += ["", f"- ChaosResist off by exactly +60 (server higher; PoB applies the campaign resistance penalty, the server character has none): {len(chaos60)} builds.", f"- Builds with stat mismatches: {len(mm_builds)}; of those with unmet attribute requirements (the game disables such items/gems, the suite skips these builds): {len([b for b in mm_builds if b in req_builds])}.",
          f"- Mismatching builds with a silent layer-1 loss: {len([b for b in mm_builds if any(not d['in_warnings'] for d in l1[b]['diffs'])])}; without any layer-1 diff: {len([b for b in mm_builds if not l1[b]['diffs']])}.", ""]
(res / "summary.md").write_text("\n".join(lines) + "\n" + (HERE / "tools" / "triage.md").read_text(encoding="utf-8"), encoding="utf-8")
(res / "gaps.json").write_text(json.dumps([{"category": c, "what": w, "builds": sorted(g["builds"]), "n": g["n"], "silent": g["silent"], "example": g["example"], "warning": g["warning"]} for (c, w), g in ranked], indent=1), encoding="utf-8")
print("\n".join(lines[:30]))
