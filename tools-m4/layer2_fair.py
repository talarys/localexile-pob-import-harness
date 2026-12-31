"""Layer 2, like for like (the default of layer2.py). The server's offline `character-stats` of each imported character
(Gateway, parity worktree, scratch DB, as imported) against headless Path of Building run on the same corpus XML with the
assumptions the server cannot share taken out:
  - flasks off (the corpus has every flask slot active="true"; the saved character has none running),
  - full life, mana and ES (the offline server character stands at full pools),
  - charges / buffs the PoB config assumed are applied on the server side (parity suite `state`, without flasks),
  - life regeneration from the server's total_life_recovery_per_minute_from_regeneration / 60 (the suite's mapping rebuilds
    it from three stats and misses the rest),
  - the rest of the corpus's PoB config (rage, Fortification, Adrenaline, "been hit recently", enemy conditions) is dropped,
    only bandit, pantheon, charges and Onslaught stay (--keep-config keeps it all),
  - Kitava's penalty is NOT removed: a difference of exactly 60 on a resistance is tagged `kitava-60`.
Mismatches that match a class in known-differences.json (pob-config, kitava-60, server-rule) are tagged and, with --expect,
left out of the failure count (they stay listed). Everything else is a finding.

  python -I tools/layer2.py --tag m2fair [--expect] [--keep-flasks]
"""
import time, argparse, concurrent.futures as cf, json, math, os, re, subprocess, sys, xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
import os as _os
SCR = Path(_os.environ.get("M4_SCRATCH", str(HERE / "scratch")))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import layer1, layer2, weapon_check  # noqa: E402

PAR, GATEWAY, compare, MAPPING = layer2.PAR, layer2.GATEWAY, layer2.compare, dict(layer2.MAPPING)
POBDIR = HERE.parent / "evryBuild-app"
# the parity worktree's own PobHeadless (rebuilt: `dotnet build tests/parity/PobHeadless -c Release` in the worktree)
POBEXE = HERE / "tools" / "pobcached.cmd"  # caching shim (tools/pobcached.py); --no-cache / POBCACHE=off bypass
KNOWN = json.loads((HERE / "tools" / "known-differences.json").read_text(encoding="utf-8"))
# the suite's regeneration transform misses sources (Fire Mastery "per 1% uncapped fire resistance"): use the server's total
MAPPING["LifeRegenRecovery"] = {"stat": "total_life_recovery_per_minute_from_regeneration", "transform": "per_minute_to_second"}
KEYS = [k for k in MAPPING if not k.startswith("_")]
RESISTS = ("FireResist", "ColdResist", "LightningResist", "ChaosResist")


# the config inputs the offline server shares or applies as state (bandit, pantheon are character choices; charges and
# Onslaught go to the server as parity-suite state); the rest of the corpus config (rage 100, Fortification, "been hit
# recently", Adrenaline, Lifetap, enemy conditions...) are PoB-only assumptions
# m19: that includes every 'recently' input an offline saved character cannot have (conditionCritRecently,
# BeenHitRecently, BeenHitByAttackRecently, BlockedRecently, KilledRecently, UsedWarcryRecently, Used*FlaskRecently,
# MinionsDiedRecently, GainedPowerChargeRecently, CausedBleedingRecently, ...; also conditionCastSpellRecently and
# conditionAttackedRecently): they are all removed here, so PoB runs with them off. One thing stays: PoB itself
# implies 'Cast a Spell Recently' / 'Attacked Recently' from a spell / attack main skill (CalcPerform.lua:244-250);
# no input switches that off, so those differences are tagged in known-differences.json instead.
SHARED_INPUTS = {"bandit", "pantheonMajorGod", "pantheonMinorGod", "useFrenzyCharges", "usePowerCharges", "useEnduranceCharges",
                 "buffOnslaught", "resistancePenalty"}


def neutral_pob(src, dst, keep_flasks=False, keep_config=False, penalty0=False):
    """Corpus XML -> the XML PoB is run on: everything as in the corpus except the flask slots off and full pools."""
    root = ET.parse(src).getroot()
    if not keep_flasks:
        for sl in root.iter("Slot"):
            if sl.get("name", "").startswith("Flask"):
                sl.set("active", "false")
    for cs in root.iter("ConfigSet"):
        for c in list(cs):
            if not keep_config and c.tag == "CustomModifierBlock":
                c.text = ""  # the server has no such source (R2)
            elif not keep_config and c.tag == "Input" and c.get("name") not in SHARED_INPUTS:
                cs.remove(c)
            elif c.tag == "Input" and c.get("name") in ("conditionFullLife", "conditionFullMana", "conditionFullEnergyShield"):
                cs.remove(c)
        for cond in ("conditionFullLife", "conditionFullMana", "conditionFullEnergyShield", "conditionHaveEnergyShield"):  # m5: PoB does not infer HaveEnergyShield
            ET.SubElement(cs, "Input", {"name": cond, "boolean": "true"})
        if penalty0:
            for c in list(cs):
                if c.tag == "Input" and c.get("name") == "resistancePenalty":
                    cs.remove(c)
            ET.SubElement(cs, "Input", {"name": "resistancePenalty", "number": "0"})
    dst.write_bytes(ET.tostring(root, encoding="utf-8", xml_declaration=True))


def pob_calc(xml, out):
    if out.exists() and out.stat().st_mtime > xml.stat().st_mtime:
        return json.loads(out.read_text(encoding="utf-8"))
    p = subprocess.run([str(POBEXE), "--pob", str(POBDIR), "--build", str(xml), "--out", str(out), "--scripts",
                        str(HERE / "tools" / "pob"), "--support", str(PAR / "tests" / "parity" / "pob" / "support")],
                       capture_output=True, text=True, timeout=600)
    if p.returncode != 0 or not out.exists():
        return {"error": (p.stderr or p.stdout)[-300:]}
    return json.loads(out.read_text(encoding="utf-8"))


# Vaal gem -> its base aura, from PoB's Gems.lua `secondaryGrantedEffectId` (evryBuild/src/Data/Gems.lua), only the auras
VAAL_BASE = {"VaalHaste": "Haste", "VaalDiscipline": "Discipline", "VaalGrace": "Grace", "VaalClarity": "Clarity",
             "VaalArcticArmour": "ArcticArmour", "VaalImpurityOfFire": "PurityOfFire", "VaalImpurityOfIce": "PurityOfIce",
             "VaalImpurityOfLightning": "PurityOfLightning"}


def enabled_gem_ids(xml):
    """What the importer would save as active_auras (R4 rule): every enabled gem of an enabled skill group that is not
    item-granted; a Vaal gem gives its base aura only when the build's gem entry has enableGlobal2="true" (PoB's
    CalcSetup grantedEffectList[2]); the server drops what it does not support."""
    root = ET.parse(xml).getroot()
    ss = root.find("Skills"); sets = ss.findall("SkillSet") or [ss]
    aset = sets[min(int(ss.get("activeSkillSet", "1")), len(sets)) - 1]
    ids = []
    for sk in aset.findall("Skill"):
        if sk.get("source") or sk.get("enabled") != "true":
            continue
        for g in sk.findall("Gem"):
            i = g.get("skillId") or ""
            if g.get("enabled") == "true" and i:
                if i.startswith("Vaal"):
                    i = VAAL_BASE.get(i) if g.get("enableGlobal2") == "true" else None
                    if i is None:
                        continue
                if i not in ids:
                    ids.append(i)
    return ids


def mageblood_silver(xml):
    """R6: a Mageblood with a Silver Flask in the build; offline the server builds no Onslaught for it."""
    _, text, _ = facts(xml)
    return "Mageblood" in text and "Silver Flask" in text


def server_state(xml, keep_flasks):
    s = layer2.derive_state(xml)
    if not keep_flasks:
        s.pop("flasks", None)
    if mageblood_silver(xml) and "onslaught" not in s.get("buffs", []):
        s["buffs"] = [*s.get("buffs", []), "onslaught"]
    return s


def masteries(xml):
    """m5: the chosen mastery effect ids of the active spec."""
    root = ET.parse(xml).getroot()
    tree = root.find("Tree"); spec = tree.findall("Spec")[int(tree.get("activeSpec", "1")) - 1]
    return {int(e) for e in re.findall(r"\{\d+,(\d+)\}", spec.get("masteryEffects") or "")}


def facts(xml):
    """(allocated node ids, all item text, the enabled gems of enabled groups as dicts)."""
    root = ET.parse(xml).getroot()
    tree = root.find("Tree"); specs = tree.findall("Spec")
    spec = specs[int(tree.get("activeSpec", "1")) - 1]
    nodes = {int(x) for x in (spec.get("nodes") or "").split(",") if x}
    text = "\n".join("".join(i.itertext()) for i in root.find("Items").findall("Item"))
    ss = root.find("Skills"); sets = ss.findall("SkillSet") or [ss]
    aset = sets[min(int(ss.get("activeSkillSet", "1")), len(sets)) - 1]
    gems = []
    for sk in aset.findall("Skill"):
        if sk.get("enabled") != "true":
            continue
        for g in sk.findall("Gem"):
            if g.get("enabled") == "true":
                gems.append({"name": g.get("nameSpec") or "", "id": g.get("skillId") or "", "source": bool(sk.get("source")),
                             "global2": g.get("enableGlobal2") == "true"})
    return nodes, text, gems


def within(key, a, b):
    """The comparison tolerance: max(1%, 1 point); the movement speed multiplier (1 = 100%) 0.01."""
    return math.isclose(a, b, rel_tol=0.01, abs_tol=0.01 if key == "MovementSpeedMod" else 1.0)


def _sum(rows, name, kind):
    return sum(float(r[2]) for r in rows if r[0] == name and r[1] == kind)


def expected_dex_rounding(ctx):
    """Evasion the server's Dex rounding adds over PoB, or None. The server gives ceil(dex/5) % increased Evasion (CharacterStats.cs:466,
    (dex + 4) / 5), PoB floor(dex/5): one extra point of increase when dex is not a multiple of 5. One point of increase is worth
    evasion / (100 + total increased Evasion, ArmourAndEvasion, Defences) (PoB's modDB INC sum, which holds its own Dex part)."""
    dex = ctx["pob"].get("Dex")
    ev = ctx["pob"].get("Evasion")
    if dex is None or ev is None: return None
    if int(dex) % 5 == 0: return 0.0
    rows = ctx["pob_mods"](["Evasion", "ArmourAndEvasion", "Defences"])
    inc = sum(float(r[2]) for r in rows if r[1] == "INC")
    return ev / (100 + inc)


def expected_es_scaling(ctx):
    """ES the server adds over PoB for 'gain X% of maximum Life/Mana as extra maximum Energy Shield', or None. PoB: pool base * X% *
    (1 + (pool inc + ES inc + Defences inc)); the server scales the final pool by the ES increases: pool base * X% * (1 + pool inc) *
    (1 + ES inc + Defences inc). The difference is pool base * X% * pool inc * (ES inc + Defences inc) (every term from PoB's modDB;
    exact to the point in 62 of the 66 m6 rows)."""
    rows = ctx["pob_mods"](["Life", "Mana", "EnergyShield", "Defences", "LifeGainAsEnergyShield", "LifeConvertToEnergyShield", "ManaGainAsEnergyShield"])
    es_inc = _sum(rows, "EnergyShield", "INC") + _sum(rows, "Defences", "INC")
    total, seen = 0.0, False
    for pool, gains in (("Life", ("LifeGainAsEnergyShield", "LifeConvertToEnergyShield")), ("Mana", ("ManaGainAsEnergyShield",))):
        x = sum(_sum(rows, g, "BASE") for g in gains)
        if x <= 0: continue
        seen = True
        total += _sum(rows, pool, "BASE") * x / 100 * _sum(rows, pool, "INC") * es_inc / 10000
    return total if seen else None


def pob_es_gain_total(ctx):
    """PoB's own ES from 'gain X% of maximum Life/Mana as extra ES': the pool's final value (PoB's output) * X% * (1 + ES inc + Defences
    inc), or None when the build has no such source. The server (upstream 387270f25a, 41a3d339ab) scales the base pool by the pool and ES
    increases added together, so it is lower; the gap cannot exceed PoB's whole gain."""
    rows = ctx["pob_mods"](["EnergyShield", "Defences", "LifeGainAsEnergyShield", "LifeConvertToEnergyShield", "ManaGainAsEnergyShield"])
    es_inc = (_sum(rows, "EnergyShield", "INC") + _sum(rows, "Defences", "INC")) / 100
    total, seen = 0.0, False
    for pool, gains in (("Life", ("LifeGainAsEnergyShield", "LifeConvertToEnergyShield")), ("Mana", ("ManaGainAsEnergyShield",))):
        x = sum(_sum(rows, g, "BASE") for g in gains)
        if x <= 0 or ctx["pob"].get(pool) is None: continue
        seen = True
        total += ctx["pob"][pool] * x / 100 * (1 + es_inc)
    return total if seen else None


def entry_matches(e, ctx, row):
    """Every detector the entry names must hold: builds (id prefixes, confirmed by a removal experiment), nodes (any allocated), item_regex (any item text), gems (a regex on the name
    or id of an enabled gem; gem_from_item: only item-granted ones, gem_aura: only aura families, gem_global2: only with
    enableGlobal2), pob_lt (PoB's value of a stat below a number), direction (pob-higher / server-higher)."""
    hit = False
    if "builds" in e:  # confirmed per build by an experiment (the variant that removes the cause makes the stats match)
        if not any(ctx["bid"].startswith(b) for b in e["builds"]): return False
        hit = True
    if "nodes" in e:
        if not any(n in ctx["nodes"] for n in e["nodes"]): return False
        hit = True
    if "item_regex" in e:
        if not any(re.search(r, ctx["text"]) for r in e["item_regex"]): return False
        hit = True
    if "gems" in e:
        rx = re.compile("|".join(e["gems"]))
        fam = set(KNOWN.get("aura_families", []))
        ok = [g for g in ctx["gems"] if (rx.search(g["name"]) or rx.search(g["id"]))
              and (not e.get("gem_from_item") or g["source"]) and (not e.get("gem_aura") or g["id"] in fam)
              and (not e.get("gem_global2") or g["global2"])]
        if not ok: return False
        hit = True
    if "mastery_effects" in e:  # m5
        if not ctx["masteries"] & set(e["mastery_effects"]): return False
        hit = True
    if "pob_source" in e:  # m5: regex on the PoB modDB source lines (pob-sources dump of LifeGainAsEnergyShield etc.)
        if not any(re.search(r, ctx["pob_sources"]()) for r in e["pob_source"]): return False
        hit = True
    if "abs_diff_le" in e:  # m5
        if abs(row["server"] - row["pob"]) > e["abs_diff_le"]: return False
        hit = True
    if e.get("evasion_dex_rounding"):  # m7: the difference is what the server's rounded-up Dex evasion gives (see expected_dex_rounding)
        exp = expected_dex_rounding(ctx)
        if exp is None or abs((row["server"] - row["pob"]) - exp) > 1.0 + 0.05 * exp: return False
        hit = True
    if e.get("es_scaling"):  # m7: the difference is the life/mana-as-ES scaling difference (see expected_es_scaling)
        exp = expected_es_scaling(ctx)
        if exp is None or abs((row["server"] - row["pob"]) - exp) > max(3.0, 0.1 * exp): return False
        hit = True
    if e.get("es_gain_bound"):  # the server's lower ES is at most PoB's whole life/mana-as-ES gain (see pob_es_gain_total)
        tot = pob_es_gain_total(ctx)
        if tot is None or not (0 < tot and 0 < row["pob"] - row["server"] <= tot + 3.0): return False
        hit = True
    if "pob_lt_any" in e:  # m7: any one of the listed PoB stats below its limit
        if not any(ctx["pob"].get(s) is not None and ctx["pob"][s] < lim for s, lim in e["pob_lt_any"].items()): return False
        hit = True
    for stat, limit in e.get("pob_lt", {}).items():
        if not (ctx["pob"].get(stat) is not None and ctx["pob"][stat] < limit): return False
        hit = True
    d = row["server"] - row["pob"]
    if e.get("direction") == "pob-higher" and d >= 0: return False
    if e.get("direction") == "server-higher" and d <= 0: return False
    return hit


def classify(key, row, ctx):
    """The tag of a mismatching row, or None. A tag excuses only the stats its entry names. Order: pob-config, kitava-60,
    kitava-scaled, then the data-driven classes."""
    for e in KNOWN["pob-config"]:
        if key in e["stats"] and entry_matches(e, ctx, row):
            return "pob-config:" + e["id"], e["reason"]
    k = KNOWN["kitava-60"]
    d = row["server"] - row["pob"]
    # PoB's figure is capped after the penalty: raw 105 gives 45 in PoB and 75 on the server, a difference below 60
    if key in k["stats"] and 0 < d <= k["diff"] + 0.5 and (math.isclose(d, k["diff"], abs_tol=0.5) or row["server"] >= k["cap"]):
        return "kitava-60", k["reason"]
    k = KNOWN["kitava-scaled"]
    if key in k["stats"]:
        p0 = ctx["pen0"]()  # PoB with the penalty 0: the server matches it where the penalty is scaled by "less/reduced"
        if p0 and p0.get(key) is not None and within(key, p0[key], row["server"]):
            return "kitava-scaled", k["reason"]
    for cls in ("pob-skill-buffs", "server-requirements", "pob-requirements", "reservation-server", "server-rule", "harness"):
        for e in KNOWN.get(cls, []):
            if key in e["stats"] and entry_matches(e, ctx, row):
                return cls + ":" + e["id"], e["reason"]
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="m1")
    ap.add_argument("--expect", action="store_true", help="pass/fail per build: every stat within max(1%%, 1 point) except the tagged classes")
    ap.add_argument("--auras", action="store_true", help="diagnostic: also save every enabled aura gem as active_auras on a copy of the DB (what the importer fix would give)")
    ap.add_argument("--keep-config", action="store_true", help="keep the corpus's whole PoB config (rage, Fortification, enemy conditions...)")
    ap.add_argument("--keep-flasks", action="store_true", help="PoB with the corpus's flasks on, flasks state on the server")
    a = ap.parse_args()
    res = HERE / "results" / a.tag
    _t0 = [time.time()]
    def lap(w):
        n = time.time(); print(f"  TIMING l2 {w} {n - _t0[0]:.1f}s", file=sys.stderr, flush=True); _t0[0] = n
    imp = json.loads((res / "import.json").read_text(encoding="utf-8"))
    names = [r["name"] for r in imp if r.get("applied") and r["applied"]["Ok"]]
    px = res / "pobxml"; po = res / "pob2"; px.mkdir(exist_ok=True); po.mkdir(exist_ok=True)
    jobs = []
    for r in imp:
        bid = Path(r["xml"]).stem
        neutral_pob(r["xml"], px / f"{bid}.xml", a.keep_flasks, a.keep_config)
        jobs.append((bid, px / f"{bid}.xml", po / f"{bid}.json"))
    with cf.ThreadPoolExecutor(6) as ex:
        pobs = {b: p for (b, _, _), p in zip(jobs, ex.map(lambda j: pob_calc(j[1], j[2]), jobs))}
    lap("pob_calc")
    sup = PAR / "tests" / "parity" / "pob" / "support"
    with cf.ThreadPoolExecutor(6) as ex:  # r3: the weapon check's PoB side
        wpobs = dict(zip([b for b, _, _ in jobs], ex.map(
            lambda j: weapon_check.pob_weapons(j[1], po / f"{j[0]}.weapon.json", POBEXE, POBDIR, sup), jobs)))
    lap("weapon-pob")
    states = {r["name"]: server_state(r["xml"], a.keep_flasks) for r in imp}
    states = {k: v for k, v in states.items() if v}
    chars_db = SCR / "data" / "characters.db"
    if a.auras:
        import sqlite3
        chars_db = SCR / "characters.auras.db"
        with sqlite3.connect(f"file:{(SCR / 'data' / 'characters.db').as_posix()}?mode=ro", uri=True) as src, sqlite3.connect(chars_db) as dst:
            src.backup(dst)
            for r in imp:
                auras = enabled_gem_ids(r["xml"])
                dst.execute("UPDATE character_saves SET active_auras=? WHERE name=? AND deleted_utc IS NULL", (json.dumps(auras), r["name"]))
    dumps, errs = layer2.run_state(names, states, chars_db)
    lap("gateway")
    wdb = layer1.Db(SCR)
    out, tagcount = {}, Counter()
    for r in imp:
        bid = Path(r["xml"]).stem
        dump, pb = dumps.get(r["name"]), pobs[bid]
        if dump is None or "phase1" not in pb:
            out[bid] = {"name": r["name"], "ran": False, "error": pb.get("error"), "rows": []}
            continue
        nodes, text, gems = facts(r["xml"])
        nums = {k: pb["phase1"].get(k) for k in KEYS}
        pen0_cache = []

        def pen0(bid=bid, r=r, pen0_cache=pen0_cache):
            if not pen0_cache:
                x0 = px / f"{bid}.pen0.xml"
                neutral_pob(r["xml"], x0, a.keep_flasks, a.keep_config, penalty0=True)
                res0 = pob_calc(x0, po / f"{bid}.pen0.json")
                pen0_cache.append(res0.get("phase1"))
            return pen0_cache[0]
        def pob_sources(bid=bid, cache=[]):  # m5: PoB modDB sources of the ES conversions (tools/pob-sources)
            if not cache:
                o = po / f"{bid}.conv.tsv"
                env = {**os.environ, "EB_MODS": "LifeGainAsEnergyShield,LifeConvertToEnergyShield,ManaGainAsEnergyShield"}
                subprocess.run([str(POBEXE), "--pob", str(POBDIR), "--build", str(px / f"{bid}.xml"), "--out", str(o), "--scripts",
                                str(HERE / "tools" / "pob-sources"), "--support", str(PAR / "tests" / "parity" / "pob" / "support")],
                               capture_output=True, text=True, timeout=600, env=env)
                cache.append(o.read_text(encoding="utf-8") if o.exists() else "")
            return cache[0]
        def pob_mods(names, bid=bid, cache={}):  # m7: PoB modDB rows [stat, kind, value, source, name] of the named stats
            key = ",".join(names)
            if key not in cache:
                o = po / f"{bid}.{__import__("zlib").crc32(key.encode())}.mods.tsv"
                env = {**os.environ, "EB_MODS": key}
                subprocess.run([str(POBEXE), "--pob", str(POBDIR), "--build", str(px / f"{bid}.xml"), "--out", str(o), "--scripts",
                                str(HERE / "tools" / "pob-sources"), "--support", str(PAR / "tests" / "parity" / "pob" / "support")],
                               capture_output=True, text=True, timeout=600, env=env)
                cache[key] = [l.split("\t") for l in o.read_text(encoding="utf-8").splitlines()] if o.exists() else []
            return cache[key]
        ctx = {"pob_mods": pob_mods, "bid": bid, "nodes": nodes, "text": text, "gems": gems, "pob": pb["phase1"], "pen0": pen0,
               "masteries": masteries(r["xml"]), "pob_sources": pob_sources}
        rows = []
        for row in compare.compare_build(nums, dump, MAPPING):
            if row["key"] == "LifeRegenRecovery" and row["status"] == "missing":  # no regeneration stat at all: zero
                row.update(status="match" if row["pob"] < 0.1 else "mismatch", server=0.0, diff=-row["pob"])
            if row["status"] in ("match", "mismatch"):
                row["status"] = "match" if within(row["key"], row["pob"], row["server"]) else "mismatch"
            if row["status"] == "mismatch":
                t = classify(row["key"], row, ctx)
                if t:
                    row["tag"], row["tag_reason"] = t
                    tagcount[t[0]] += 1
            rows.append(row)
        btags = ["mageblood-onslaught: server given Onslaught (R6, offline builds no Mageblood buffs)"] if mageblood_silver(r["xml"]) else []
        wrows = []
        if "phase1" in pb:  # r3: the weapon check (weapon_check.py); reported apart, not part of the pass count
            wpob = wpobs[bid]
            if "error" not in wpob:
                wrows = weapon_check.weapon_rows(wpob, layer1.saved_state(wdb, r["name"]), wdb)
        out[bid] = {"name": r["name"], "ran": True, "rows": rows, "tags": btags, "weapon": wrows}
    lap("compare+classify")
    (res / ("layer2_fair_auras.json" if a.auras else "layer2_fair.json")).write_text(json.dumps({"builds": out, "errors": errs}, indent=1), encoding="utf-8")
    ran = [b for b in out.values() if b["ran"]]
    fail = Counter(); tagged = Counter(); miss = Counter(); passed = 0
    for b in ran:
        bad = [r for r in b["rows"] if r["status"] == "mismatch" and "tag" not in r]
        b["pass"] = not bad
        passed += b["pass"]
        for r in b["rows"]:
            if r["status"] == "mismatch":
                (tagged if "tag" in r else fail)[r["key"]] += 1
            elif r["status"] == "missing":
                miss[r["key"]] += 1
    wbad = {bid: [r for r in b.get("weapon", []) if r["status"] == "mismatch"] for bid, b in out.items() if b["ran"]}
    wbad = {k: v for k, v in wbad.items() if v}
    print("WEAPON: builds with a weapon mismatch", len(wbad), "of", len(ran), "(not part of the pass count)")
    for bid, v in wbad.items():
        print("  weapon", bid, "; ".join(f'{r["key"]} {r["item"]} pob {r["pob"]} saved {r["saved"]}' for r in v))
    print("ran", len(ran), "of", len(out), "errors", errs)
    print("untagged mismatches per stat:", dict(fail.most_common()))
    print("tagged:", dict(tagcount), " missing:", dict(miss))
    if a.expect:
        print(f"EXPECT: {passed}/{len(ran)} builds pass")
        for bid, b in out.items():
            bad = [f'{r["key"]} {r["pob"]:g}/{r["server"]:g}' for r in b["rows"] if r["status"] == "mismatch" and "tag" not in r]
            print(("PASS " if b.get("pass") else "FAIL ") + bid, "; ".join(bad))
        sys.exit(0 if passed == len(ran) else 1)


if __name__ == "__main__":
    main()
