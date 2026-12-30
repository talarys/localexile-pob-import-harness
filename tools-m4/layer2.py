"""Layer 2: the server's offline `character-stats` (Gateway, parity/run worktree) for each imported character against the
scratch DB, compared with the <PlayerStat> values PoB stored in the XML. Uses the parity suite's mapping.json and
compare.compare_build (read from the parity worktree). Tolerance 1% (abs 0.1). A mismatch is a finding, not a verdict.

  python -I tools/layer2.py --tag m1 [--expect]     # like for like (tools/layer2_fair.py), the default
  python -I tools/layer2.py --tag m1 --legacy [--auras|--state]   # the m1 behaviour: server vs the stored <PlayerStat>
"""
import argparse, importlib.util, json, math, os, subprocess, sys
from collections import Counter
from pathlib import Path
import os as _os_root
POE_ROOT = Path(_os_root.environ.get("POE_ROOT") or Path(__file__).resolve().parents[2])  # folder holding LocalExile/, Waypoint/, corpus-public/

HERE = Path(__file__).resolve().parent.parent
import os as _os
SCR = Path(_os.environ.get("M4_SCRATCH", str(HERE / "scratch")))
PAR = POE_ROOT / "LocalExile" / ".claude" / "worktrees" / "parity"
GATEWAY = PAR / "src" / "GameServer.Gateway" / "bin" / "Debug" / "net10.0" / "GameServer.Gateway.exe"
sys.path.insert(0, str(Path(__file__).resolve().parent))
import layer1  # noqa: E402

spec = importlib.util.spec_from_file_location("parity_compare", PAR / "tests" / "parity" / "compare.py")
compare = importlib.util.module_from_spec(spec); spec.loader.exec_module(compare)
MAPPING = json.loads((PAR / "tests" / "parity" / "mapping.json").read_text(encoding="utf-8"))
KEYS = [k for k in MAPPING if not k.startswith("_")]


def derive_state(xml):
    """The combat state PoB's own <Config> assumed, in the parity suite's terms: charges (use*Charges), flasks (any flask
    equipped), buffs (onslaught). Nothing else of the config (conditions, enemy settings) has a server counterpart yet."""
    import xml.etree.ElementTree as ET
    root = ET.parse(xml).getroot()
    inp = {i.get("name"): (i.get("boolean") == "true") for i in root.findall("Config/ConfigSet/Input") if i.get("boolean")}
    state = {}
    charges = [c for c, k in (("frenzy", "useFrenzyCharges"), ("power", "usePowerCharges"), ("endurance", "useEnduranceCharges")) if inp.get(k)]
    if charges: state["charges"] = charges
    if any(sl.get("name", "").startswith("Flask") and sl.get("itemId", "0") != "0" for sl in root.iter("Slot")): state["flasks"] = True
    if inp.get("buffOnslaught"): state["buffs"] = ["onslaught"]
    return state


def run_state(names, states, chars_db, area="1_1_2", chunk=14, workers=6):
    """parity-run (character-stats stage only matters; one hit sample) with PARITY_STATE_FILE."""
    sf = SCR / "states.json"
    sf.write_text(json.dumps(states), encoding="utf-8")
    env = {**os.environ, "Game_CHARACTERS_DB": str(chars_db), "Game_AUTH_DB": str(SCR / "data" / "auth.db"), "PARITY_STATE_FILE": str(sf)}
    dumps, errs = {}, []

    def one(grp):
        p = subprocess.run([str(GATEWAY), "parity-run", "--area", area, "--taken-n", "1", *grp], cwd=PAR, env=env,
                           capture_output=True, text=True, timeout=1800)
        return grp, p
    # the chunks are independent Gateway processes (each pays the start-up cost): run them side by side, merged in chunk order
    import concurrent.futures as cf
    with cf.ThreadPoolExecutor(workers) as ex:
        for grp, p in ex.map(one, [names[i:i + chunk] for i in range(0, len(names), chunk)]):
            for line in p.stdout.splitlines():
                if line.startswith("{"):
                    d = json.loads(line)
                    if d.get("stage") == "character-stats": dumps[d["character"]] = d
            if p.returncode != 0:
                errs.append((grp, p.returncode, (p.stderr.strip().splitlines() or [""])[-1]))
    return dumps, errs


def run_gateway(names, area="1_1_2", chunk=14, chars_db=None):
    env = {**os.environ, "Game_CHARACTERS_DB": str(chars_db or SCR / "data" / "characters.db"),
           "Game_AUTH_DB": str(SCR / "data" / "auth.db")}
    dumps, errs = {}, []
    for i in range(0, len(names), chunk):  # a bad name aborts a whole call: chunks limit the damage
        grp = names[i:i + chunk]
        p = subprocess.run([str(GATEWAY), "character-stats", "--area", area, *grp], cwd=PAR, env=env, capture_output=True,
                           text=True, timeout=900)
        for line in p.stdout.splitlines():
            if line.startswith("{"):
                d = json.loads(line); dumps[d["character"]] = d
        if p.returncode != 0:
            errs.append((grp, p.returncode, (p.stderr.strip().splitlines() or [""])[-1]))
    return dumps, errs


def legacy_main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="m1")
    ap.add_argument("--state", action="store_true", help="also set the combat state PoB's Config assumed (charges, flasks, onslaught); implies --auras")
    ap.add_argument("--auras", action="store_true", help="copy the scratch DB, set active_auras like the suite does (the importer saves none), run on the copy")
    a = ap.parse_args()
    res = HERE / "results" / a.tag
    imp = json.loads((res / "import.json").read_text(encoding="utf-8"))
    names = [r["name"] for r in imp if r.get("applied") and r["applied"]["Ok"]]
    chars_db = None
    if a.auras or a.state:
        import sqlite3
        chars_db = SCR / "characters.auras.db"
        with sqlite3.connect(f"file:{(SCR / 'data' / 'characters.db').as_posix()}?mode=ro", uri=True) as src, sqlite3.connect(chars_db) as dst:
            src.backup(dst)
            for r in imp:
                auras = [g["skillId"] for g in layer1.read_pob(r["xml"])["aura_gems"]]
                dst.execute("UPDATE character_saves SET active_auras=? WHERE name=? AND deleted_utc IS NULL", (json.dumps(auras), r["name"]))
    if a.state:
        states = {r["name"]: derive_state(r["xml"]) for r in imp}
        states = {k: v for k, v in states.items() if v}
        dumps, errs = run_state(names, states, chars_db)
    else:
        dumps, errs = run_gateway(names, chars_db=chars_db)
    out = {}
    for r in imp:
        bid = Path(r["xml"]).stem
        pob = layer1.read_pob(r["xml"])
        dump = dumps.get(r["name"])
        if dump is None:
            out[bid] = {"name": r["name"], "ran": False, "rows": []}
            continue
        # this PoB writes Effective* for block, suppression and movement speed (alias, flagged in the report)
        nums = {k: pob["stats"].get(k, pob["stats"].get("Effective" + k)) for k in KEYS
                if k in pob["stats"] or "Effective" + k in pob["stats"]}
        rows = []
        for row in compare.compare_build(nums, dump, MAPPING):
            if row["status"] in ("match", "mismatch"):
                ok = math.isclose(row["pob"], row["server"], rel_tol=0.01, abs_tol=0.1)
                row["status"] = "match" if ok else "mismatch"
            rows.append(row)
        out[bid] = {"name": r["name"], "ran": True, "rows": rows}
    (res / ("layer2_state.json" if a.state else "layer2_auras.json" if a.auras else "layer2.json")).write_text(json.dumps({"builds": out, "errors": errs}, indent=1), encoding="utf-8")
    c = Counter(); bad = Counter()
    for b in out.values():
        for row in b["rows"]:
            c[row["key"]] += 1
            if row["status"] != "match":
                bad[(row["key"], row["status"])] += 1
    print("ran", sum(b["ran"] for b in out.values()), "of", len(out), "errors", errs)
    for k in KEYS:
        if c[k]:
            print(f"  {k:24s} {c[k]:3d} compared, mismatch {bad[(k,'mismatch')]:3d}, missing {bad[(k,'missing')]:3d}")

if __name__ == "__main__":
    if "--legacy" in sys.argv:
        sys.argv.remove("--legacy")
        legacy_main()
    else:
        import layer2_fair
        layer2_fair.main()
