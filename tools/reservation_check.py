"""Milestone 2: what the importer would have to save for the server to reserve what PoB reserves.
On a copy of the m1 scratch characters DB, active_auras gets every enabled gem (in an enabled, non-item-granted group) whose
skillId is a GrantedEffects Id of an aura family the server supports (AuraCatalog.BuffRows), and petrified_blood is set
when PoB has Petrified Blood enabled. character-stats then gives the server's LifeUnreserved/ManaUnreserved, compared
with PoB's stored values. Also reports which reservation skills the server would not restore.

  python -I tools/reservation_check.py --tag m1
"""
import argparse, json, os, sqlite3, subprocess, xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
PAR = HERE.parent / "LocalExile" / ".claude" / "worktrees" / "parity"
GATEWAY = PAR / "src" / "GameServer.Gateway" / "bin" / "Debug" / "net10.0" / "GameServer.Gateway.exe"
FAMILIES = set("""PurityOfElements PurityOfFire PurityOfIce PurityOfLightning Clarity Vitality Precision Haste Determination
Grace Discipline Anger Hatred Wrath Zealotry Malevolence Envy Pride TemporalChains ElementalWeakness Flammability Frostbite
Conductivity Enfeeble Vulnerability Punishment Despair FleshAndStone BloodAndSand ArcticArmour TempestShield
ManaInfusedStaff Spellslinger HeraldOfAsh HeraldOfIce HeraldOfThunder HeraldOfPurity HeraldOfAgony HeraldOfTheBreach
SummonSkitterbots TemporalRift AspectOfTheAvian AspectOfTheSpider AspectOfTheCrab""".split())
RESERVING_OTHER = {"PetrifiedBlood", "DefianceBanner", "WarBanner", "DreadBanner", "Blasphemy"}


def wanted(xml):
    r = ET.parse(xml).getroot()
    ss = r.find("Skills"); sets = ss.findall("SkillSet"); a = ss.get("activeSkillSet", "1")
    s = next((x for x in sets if x.get("id") == a), sets[0] if sets else ss)
    auras, other, petrified = [], [], False
    for sk in s.findall("Skill"):
        if sk.get("enabled") != "true":
            continue
        for g in sk.findall("Gem"):
            if g.get("enabled") != "true": continue
            sid = g.get("skillId") or ""
            if sid == "PetrifiedBlood": petrified = True
            if sid in FAMILIES and not sk.get("source") and sid not in auras: auras.append(sid)
            elif sid in FAMILIES or sid in RESERVING_OTHER: other.append(sid + ("(item)" if sk.get("source") else ""))
    return auras, other, petrified


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--tag", default="m1"); a = ap.parse_args()
    res = HERE / "results" / a.tag
    imp = json.loads((res / "import.json").read_text(encoding="utf-8"))
    db = HERE / "scratch" / "characters.reservation.db"
    with sqlite3.connect(f"file:{(HERE / 'scratch' / 'data' / 'characters.db').as_posix()}?mode=ro", uri=True) as s, sqlite3.connect(db) as d:
        s.backup(d)
        info = {}
        for r in imp:
            au, other, pb = wanted(r["xml"])
            info[r["name"]] = (Path(r["xml"]).stem, au, other, pb)
            d.execute("UPDATE character_saves SET active_auras=?, petrified_blood=? WHERE name=? AND deleted_utc IS NULL",
                      (json.dumps(au), 1 if pb else None, r["name"]))
    env = {**os.environ, "Game_CHARACTERS_DB": str(db), "Game_AUTH_DB": str(HERE / "scratch" / "data" / "auth.db")}
    names = [r["name"] for r in imp if r.get("applied") and r["applied"]["Ok"]]
    dumps = {}
    for i in range(0, len(names), 14):
        p = subprocess.run([str(GATEWAY), "character-stats", "--area", "1_1_2", *names[i:i + 14]], cwd=PAR, env=env,
                           capture_output=True, text=True, timeout=900)
        for line in p.stdout.splitlines():
            if line.startswith("{"):
                x = json.loads(line); dumps[x["character"]] = x
    rows = []
    for n, (bid, au, other, pb) in info.items():
        x = [r for r in imp if r["name"] == n][0]
        st = {p.get("stat"): float(p.get("value")) for p in ET.parse(x["xml"]).getroot().find("Build").findall("PlayerStat") if p.get("value")}
        dv = dumps.get(n, {}).get("derived", {})
        rows.append({"build": bid, "auras_saved": au, "not_restorable": other, "petrified": pb,
                     "pob": {k: st.get(k) for k in ("Life", "Mana", "LifeUnreserved", "ManaUnreserved")},
                     "server": {k: dv.get(k) for k in ("LifeUnreserved", "ManaUnreserved")},
                     "server_max": {s["name"]: s["value"] for s in dumps.get(n, {}).get("stats", []) if s["name"] in ("maximum_life", "maximum_mana")}})
    (res / "reservation_check.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
    ok = 0
    for r in rows:
        pm, sm = r["pob"]["ManaUnreserved"], r["server"]["ManaUnreserved"]
        pl, sl = r["pob"]["LifeUnreserved"], r["server"]["LifeUnreserved"]
        good = pm is not None and sm is not None and abs(pm - sm) <= max(5, abs(pm) * 0.02) and (pl is None or sl is None or abs(pl - sl) <= max(5, abs(pl) * 0.02))
        ok += good
        print(f"{r['build']} {'OK ' if good else 'BAD'} mana {pm}/{sm} life {pl}/{sl} saved={len(r['auras_saved'])} {','.join(r['auras_saved'])} other={r['not_restorable']}")
    print("ok", ok, "of", len(rows))


if __name__ == "__main__":
    main()
