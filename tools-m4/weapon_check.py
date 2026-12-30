"""r3 weapon check (layer 2): the equipped weapon's local physical damage, attack rate and critical strike chance in PoB
(tools/pob-weapon, PoB's weaponData1/2, built from the item's rolled modifiers and quality) against what the saved item's
own modifiers give: the base type's numbers (client.db WeaponTypes) with the saved modifiers' local stats applied.

The server's `character-stats` reports a main hand physical range (main_hand_minimum/maximum_physical_damage), but it is
the whole hit's base with the global increases in it (4514-8450 against PoB's item 489-832 for a Void Axe), and the critical
strike chance includes the global increases too; only the attack duration (main_hand_base_weapon_attack_duration_ms) is the
item's own. So the comparison is PoB's item value against the saved item's rolled mods, with a neutral PoB value: a saved
modifier counted twice (211% saved as 422%) shows as a physical damage far above PoB's.
  rows: {key, pob, saved, status}; status match / mismatch / skipped (a stat the check does not model)."""
import json, re, subprocess
from pathlib import Path
import layer1

HERE = Path(__file__).resolve().parent.parent
SKIP = ("heist_enchantment", "implicit_stat_magnitude", "local_weapon_crit_chance_is", "local_weapon_no_physical_damage", "per_3_levels", "physical_damage_+%_per_250_evasion",
        "per_socketed", "per_8%_quality", "per_4%_quality", "_vs_ignited_enemies", "local_unique_jewel", "local_attack_speed_+%_per",
        "ring_attack_speed_+%_final")


def base_numbers(db, base):
    r = db.k.execute("SELECT w.Critical, w.Speed, w.DamageMin, w.DamageMax FROM WeaponTypes w JOIN BaseItemTypes b ON b._row=w.BaseItemTypesKey "
                     "WHERE b.Name=? LIMIT 1", (base,)).fetchone()
    return r


# The three items whose server definitions (world.db unique_item_mods) use the global attack_speed_+% mod where PoB reads the
# wording "increased Attack Speed" on a weapon as the weapon's own: the saved item equals the server's, PoB's local rate differs.
# Only their AttackRate row is relabelled, nothing else of them and no other item.
POB_WORDING_ITEMS = {
    "Replica Dreamfeather": "IncreasedAttackSpeedUniqueGlovesDemigods1-style global attack speed in the server's definition",
    "The Golden Charlatan": "global attack speed in the server's definition",
    "The Saviour": "global attack speed in the server's definition",
}


def expected(db, base, item):
    """(physMin, physMax, attackRate, crit) the saved item should have in PoB, or None when the check does not model a stat."""
    b = base_numbers(db, base)
    if not b:
        return None
    crit, speed, dmin, dmax = b
    s = {}
    for mod_id, vals in item.get("statvals", []):
        for n, v in zip(db.stat_names(mod_id), vals):
            if any(k in n for k in SKIP):
                return None
            s[n] = s.get(n, 0) + v
    quality = 0 if s.get("local_quality_does_not_increase_physical_damage") else item["quality"]
    inc = s.get("local_physical_damage_+%", 0)  # PoB: the increases add up, the quality multiplies
    pmin = round((dmin + s.get("local_minimum_added_physical_damage", 0)) * (1 + inc / 100) * (1 + quality / 100))
    pmax = round((dmax + s.get("local_maximum_added_physical_damage", 0)) * (1 + inc / 100) * (1 + quality / 100))
    rate = round(1000 / speed * (1 + s.get("local_attack_speed_+%", 0) / 100), 2)
    c = round((crit + s.get("local_critical_strike_chance", 0)) * (1 + s.get("local_critical_strike_chance_+%", 0) / 100) / 100, 2)
    return pmin, pmax, rate, c


def pob_weapons(xml, out, pobexe, pobdir, support):
    if not (out.exists() and out.stat().st_mtime > xml.stat().st_mtime):
        p = subprocess.run([str(pobexe), "--pob", str(pobdir), "--build", str(xml), "--out", str(out), "--scripts",
                            str(HERE / "tools" / "pob-weapon"), "--support", str(support)], capture_output=True, text=True, timeout=600)
        if p.returncode != 0 or not out.exists():
            return {"error": (p.stderr or p.stdout)[-300:]}
    return json.loads(out.read_text(encoding="utf-8"))


def _title(w):
    """The item's own name: PoB's weapon record names it 'Replica Dreamfeather, Eternal Sword' (name, base)."""
    return (w.get("name") or "").split(",")[0].strip()


def _stand_ins(warnings):
    """Items the importer itself reported as not imported, with a blank stand-in base in their place (its warning "Skipped item in
    <slot>: ... The item itself is NOT imported: a blank <base> ..."; the unique's name is in the warning's reason)."""
    return {m.group(1) for w in warnings if "NOT imported" in w for m in [re.search(r"unique name '(.+?)' cannot be identified", w)] if m}


def close(a, b, rel=0.01, ab=1.0):
    return abs(a - b) <= max(ab, rel * max(abs(a), abs(b)))


def _err(w, e):
    """How far a saved item's numbers are from PoB's weapon: the sum of the relative differences of the four stats."""
    return sum(abs(p - q) / max(1.0, abs(p)) for p, q in zip((w["physMin"], w["physMax"], w["attackRate"], w["critChance"]), e))


def weapon_rows(pob, sv, db, warnings=()):
    """r4: a main hand and an off hand of one base (two Void Fangs, two Demon's Horns) are paired with the saved items as a
    pair, the assignment (each saved item once) with the smallest total difference: pairing each slot alone could compare the
    off hand with the main hand's item (its attack speed) and report a difference that is not there."""
    rows, slots = [], []
    for slot in ("main", "off"):
        w = pob.get(slot)
        if not w or not w.get("base"):
            continue
        cands = [x for x in (sv or {}).get("placed", []) if layer1.norm(x["name"]) == layer1.norm(w["base"])]
        if not cands and w["base"].startswith("Energy Blade"):
            continue  # granted by the item, never a saved weapon
        if not cands:
            rows.append({"key": f"{slot}:item", "pob": w["base"], "saved": None, "status": "skipped", "item": w.get("name")})  # layer 1 reports a missing item
            continue
        exp = [(x, expected(db, w["base"], x)) for x in cands]
        if any(e is None for _, e in exp):
            rows.append({"key": f"{slot}:all", "pob": w.get("name"), "saved": None, "status": "skipped"})
            continue
        slots.append((slot, w, exp))
    best = None
    def walk(i, used, pick, total):
        nonlocal best
        if i == len(slots):
            if best is None or total < best[0]:
                best = (total, list(pick))
            return
        _, w, exp = slots[i]
        fresh = [(x, e) for x, e in exp if x["id"] not in used] or exp  # reuse only when the slot has no other saved item
        for x, e in fresh:
            walk(i + 1, used | {x["id"]}, pick + [(x, e)], total + _err(w, e))
    walk(0, frozenset(), [], 0.0)
    for (slot, w, _), (x, e) in zip(slots, best[1] if best else []):
        for key, p, sv_, rel, ab in (("PhysMin", w["physMin"], e[0], 0.01, 1.0), ("PhysMax", w["physMax"], e[1], 0.01, 1.0),
                                     ("AttackRate", w["attackRate"], e[2], 0.005, 0.011), ("CritChance", w["critChance"], e[3], 0.005, 0.011)):
            rows.append({"key": f"{slot}:{key}", "pob": p, "saved": sv_, "item": w.get("name"),
                         "status": "match" if close(p, sv_, rel, ab) else (
                             "pob-wording" if key == "AttackRate" and _title(w) in POB_WORDING_ITEMS
                             else "stand-in" if _title(w) in _stand_ins(warnings) else "mismatch")})
    return rows
