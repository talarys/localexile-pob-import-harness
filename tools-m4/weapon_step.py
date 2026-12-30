"""Layer 2 weapon check as its own step of a run (m5_run.py calls it after layer 2): PoB's weapon numbers (the PoB side is
cached in results/<tag>/pob2/*.weapon.json, made if missing from results/<tag>/pobxml/*.xml) against the saved items of the
run's scratch DB. Writes results/<tag>/weapon.json and weapon.log, prints one summary line.
  python -I tools-m4/weapon_step.py --tag m14/b00      (env M4_SCRATCH = the run's scratch root)"""
import argparse, json, os, sys
from collections import Counter
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import layer1, layer2_fair, weapon_check

ap = argparse.ArgumentParser(); ap.add_argument("--tag", required=True); a = ap.parse_args()
HERE = Path(__file__).resolve().parent.parent
res = HERE / "results" / a.tag
db = layer1.Db(layer2_fair.SCR)
sup = layer2_fair.PAR / "tests" / "parity" / "pob" / "support"
imp = json.loads((res / "import.json").read_text(encoding="utf-8"))
(res / "pob2").mkdir(exist_ok=True)
out, c, bad = {}, Counter(), []
for r in imp:
    bid = Path(r["xml"]).stem
    xml = res / "pobxml" / f"{bid}.xml"
    if not xml.exists():
        c["no-neutral-xml"] += 1
        continue
    w = weapon_check.pob_weapons(xml, res / "pob2" / f"{bid}.weapon.json", layer2_fair.POBEXE, layer2_fair.POBDIR, sup)
    if "error" in w:
        c["pob-error"] += 1
        out[bid] = {"error": w["error"]}
        continue
    rows = weapon_check.weapon_rows(w, layer1.saved_state(db, r["name"]), db, r["warnings"])
    out[bid] = rows
    c["builds"] += 1
    st = Counter(x["status"] for x in rows)
    c["builds-with-compared-rows"] += bool(st["match"] or st["mismatch"] or st["pob-wording"] or st["stand-in"])
    for k, v in st.items():
        c["rows-" + k] += v
    m = [x for x in rows if x["status"] == "mismatch"]
    if m:
        c["builds-with-mismatch"] += 1
        bad.append(bid + " " + "; ".join(f'{x["key"]} {x["item"]} pob {x["pob"]} saved {x["saved"]}' for x in m))
(res / "weapon.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
line = "WEAPON " + ", ".join(f"{k} {v}" for k, v in sorted(c.items()))
(res / "weapon.log").write_text(line + "\n" + "\n".join(bad) + "\n", encoding="utf-8")
print(line, flush=True)
sys.exit(1 if bad or c["pob-error"] else 0)
