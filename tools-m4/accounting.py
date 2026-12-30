"""Exact accounting of an item's modifier lines (r5, replaces the loose stat-total rules of layer1 and the weapon relabel).

For every item: each exported modifier line of the PoB XML (plain text parsing) is matched against what the saved item's
modifiers (rows of the characters DB) render to through the CLIENT's own stat descriptions (client.db `stat_descriptions`).
Both sides are reduced to (line template, numbers); per template the saved numbers must add up to the exported numbers,
within the display rounding of the exported line.  Three kinds of finding, nothing is dismissed by a generic rule:
  lost        an exported line whose template nothing saved renders to
  unexplained a saved modifier that renders to a template no exported line has
  mismatch    template on both sides, numbers differ (a double count, a wrong roll)
Independent of the importer: no resolver code is used, only the client's data.

  python -I tools-m4/accounting.py --tag m15/b00        (after layer1; reads import.json, writes accounting.json)
"""
import json, re
from collections import Counter, defaultdict
from pathlib import Path

# --------------------------------------------------------------------------- the client's stat descriptions

_NOARG = {"canonical_line"}
_SKIP_ARG = {"reminderstring"}


def _handler(name, v):
    """The value a stat description handler shows; None for a handler this check does not know."""
    if name in ("negate",): return -v
    if name == "negate_and_double": return -2 * v
    if name == "double": return 2 * v
    if name.startswith("divide_by_one_hundred_and_negate"): return -v / 100
    m = re.match(r"divide_by_(one_hundred|one_thousand|ten|two|three|four|five|six|twelve|fifteen|twenty)(?:_then_double)?", name)
    if m:
        d = {"one_hundred": 100, "one_thousand": 1000, "ten": 10, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
             "twelve": 12, "fifteen": 15, "twenty": 20}[m.group(1)]
        return v / d * (2 if "then_double" in name else 1)
    if name.startswith("per_minute_to_per_second"): return v / 60
    if name.startswith("milliseconds_to_seconds"): return v / 1000
    if name == "deciseconds_to_seconds": return v / 10
    if name == "locations_to_metres": return v / 10
    if name == "times_twenty": return v * 20
    if name == "times_one_point_five": return v * 1.5
    if name == "30%_of_value": return v * 0.3
    if name == "60%_of_value": return v * 0.6
    if name == "plus_two_hundred": return v + 200
    if name == "multiplicative_damage_modifier": return v + 100
    if name == "old_leech_percent": return v / 5
    if name == "old_leech_permyriad": return v / 100
    if name == "permyriad_per_minute_to_%_per_second": return v / 6000
    if name in ("canonical_stat", "passive_hash", "affliction_reward_type", "display_indexable_support", "display_indexable_skill",
                "display_indexable_non_active_support", "tree_expansion_jewel_passive", "mod_value_to_item_class",
                "weapon_tree_unique_base_type_name"):
        return v  # a name or an index, not a number the line sums
    return None


# Stats the client's description table has no text for and the game shows no line for (named, each with the reason).
SILENT_STATS = {
    "dummy_stat_display_nothing": "a placeholder stat the game never displays",
    "local_jewel_effect_base_radius": "a timeless jewel's radius: it shows in the jewel's header, not as a line",
    "grant_focus_skill": "grants the Focus skill; the game shows no line for the stat itself",
    "local_skills_granted_by_item_are_supported_by_level_x_unique_trigger_support": "the level of the trigger support an item's skill gets; no line",
    "local_unique_tabula_rasa_no_requirement_or_energy_shield": "Tabula Rasa's own effect (no requirements, no energy shield); PoB shows no line",
    "essence_buff_elemental_damage_taken_+%": "an Essence modifier's effect stat; its display stat (essence_display_...) shows the line",
    "local_unique_hungry_loop_has_consumed_gem": "The Hungry Loop's consumed-gem state; the export has no line for it (the importer saves the supports)",
    "local_unique_hungry_loop_number_of_gems_to_consume": "The Hungry Loop's consume capacity; no exported line",
    "local_level_requirement_+": "the item's level requirement: a header field (Requires Level), not a line",
}
# A mod's effect stat the game shows no line for because a display stat of the same mod carries the line (the display stat names the
# effect in words, the effect stat is what the game applies): effect stat -> the display stat that hides it.
HIDDEN_BY = {
    "base_chaos_damage_resistance_%": "local_display_nearby_enemy_chaos_damage_resistance_%",
    "elemental_damage_taken_+%": "local_display_nearby_enemy_elemental_damage_taken_+%",
}
# A stat that shows no line of its own but prefixes the lines of its modifier (PoB writes the prefix into the line).
PREFIX_STATS = {
    "local_influence_mod_requires_unique_monster_presence": "while a unique enemy is in your presence, ",
    "local_influence_mod_requires_celestial_boss_presence": "while a pinnacle atlas boss is in your presence, ",
}
# Tincture stats: the client's description table lacks the tincture file; the texts are the game's (read from the exported lines).
# stat: (increased text, reduced text or None); the numbers are plain.
EXTRA_DESCRIPTIONS = {
    "local_tincture_toxicity_rate_+%": ("{0}% increased Mana Burn rate", "{0}% reduced Mana Burn rate"),
    "elemental_damage_+%_with_tinctured_weapons": ("{0}% increased Elemental Damage with Melee Weapons", "{0}% reduced Elemental Damage with Melee Weapons"),
    "penetrate_elemental_resistances_%_with_tinctured_weapons": ("Melee Weapon Damage Penetrates {0}% Elemental Resistances", None),
    "local_tincture_mod_effect_+%": ("{0}% increased effect", "{0}% reduced effect"),
    "chance_to_bleed_on_hit_%_with_tinctured_weapons": ("{0}% chance to cause Bleeding with Melee Weapons", None),
    "bleeding_damage_+%_with_tinctured_weapons": ("{0}% increased Damage with Bleeding from Melee Weapons", "{0}% reduced Damage with Bleeding from Melee Weapons"),
    "damage_over_time_multiplier_+_with_tinctured_weapons": ("{0:+d}% to Damage over Time Multiplier with Melee Weapon Attacks", None),
    "critical_strike_chance_+%_with_tinctured_weapons": ("{0}% increased Critical Strike Chance with Melee Weapons", None),
    "attack_speed_+%_with_tinctured_weapons": ("{0}% increased Melee Weapon Attack Speed", None),
    "tinctured_weapon_damage_+%_vs_enemies_that_are_on_low_life": ("{0}% increased Melee Weapon Damage against Enemies that are on Low Life", None),
    "elemental_ailment_duration_+%_with_tinctured_weapons": ("{0}% increased Duration of Elemental Ailments from Melee Weapon Attacks", None),
    "chance_to_poison_on_hit_%_with_tinctured_weapons": ("{0}% chance to Poison with Melee Weapons", None),
    "poison_damage_+%_with_tinctured_weapons": ("{0}% increased Damage with Poison from Melee Weapons", None),
    "local_tincture_cooldown_recovery_+%": ("{0}% increased Cooldown Recovery Rate", "{0}% reduced Cooldown Recovery Rate"),
}


# PoB's wording of a line against the client's, named one by one (an alias is only for the same effect under another name).
WORDING = {}


_KNOWN = Path(__file__).resolve().parent / "known_wording.json"
if _KNOWN.exists() and not __import__("os").environ.get("ACCT_NO_KNOWN"):  # learned by learn_wording.py (unambiguous pairs only, each with its evidence)
    _k = json.loads(_KNOWN.read_text(encoding="utf-8"))
    WORDING.update(_k.get("wording", {}))
    KNOWN_STATS = dict(_k.get("stat", {}))
else:
    KNOWN_STATS = {}


class Descriptions:
    def __init__(self, k):
        self.by_stat = defaultdict(list)  # stat id -> blocks
        self.unknown_handlers = Counter()
        self.gems = {}
        for table, col in (("IndexableSkillGems", "Name1"), ("IndexableSupportGems", "Name")):
            self.gems[table] = {i: n for i, n in k.execute(f"SELECT [Index], {col} FROM {table}")}
        self.silent = set(SILENT_STATS) | set(PREFIX_STATS)  # stats the client marks no_description (and the named ones): they show no line
        self.passive = {gid: name for gid, name in k.execute("SELECT PassiveSkillGraphId, Name FROM PassiveSkills") if gid is not None}
        for (text,) in k.execute("SELECT block FROM stat_descriptions"):
            if text.startswith("no_description"):
                self.silent.update(text.split()[1:])
                continue
            b = self._parse(text)
            if b:
                for n in b["names"]:
                    self.by_stat[n].append(b)
        for stat, tmpl in KNOWN_STATS.items():
            if stat not in self.by_stat:
                i = iter(range(20))
                self.by_stat[stat].append({"names": [stat], "entries": [(["#"], re.sub(r"#", lambda m: "{%d}" % next(i), tmpl), [])]})
        for stat, (inc, red) in EXTRA_DESCRIPTIONS.items():
            entries = [(["1|#"], inc, [])] + ([(["#|-1"], red, [("negate", 0)])] if red else [])
            self.by_stat[stat].append({"names": [stat], "entries": entries if red else [(["#"], inc, [])]})

    @staticmethod
    def _parse(text):
        lines = [l for l in text.replace("\r", "").split("\n") if l.strip()]
        if not lines or lines[0].strip() != "description":
            return None
        head = lines[1].split()
        n = int(head[0]); names = head[1:1 + n]
        entries = []
        for l in lines[3:]:
            if '"' not in l:
                continue
            pre, rest = l.strip().split('"', 1)
            body, tail = rest.rsplit('"', 1)
            conds = pre.split()
            if len(conds) != n:
                continue
            handlers, toks, i = [], tail.split(), 0
            while i < len(toks):
                t = toks[i]
                if t in _NOARG: i += 1
                elif t in _SKIP_ARG: i += 2
                elif i + 1 < len(toks) and toks[i + 1].isdigit(): handlers.append((t, int(toks[i + 1]) - 1)); i += 2
                else: i += 1
            entries.append((conds, body, handlers))
        return {"names": names, "entries": entries}

    @staticmethod
    def _cond(c, v):
        if c == "#": return True
        if c.startswith("!"): return v != int(c[1:])
        if "|" in c:
            lo, hi = c.split("|")
            return (lo == "#" or v >= int(lo)) and (hi == "#" or v <= int(hi))
        return v == int(c)

    def render(self, names, values):
        """[(template, numbers tuple)] for one saved modifier; a stat no description knows renders as ('?stat:<id>', (value,))."""
        keep = [(n, v) for n, v in zip(names, values) if HIDDEN_BY.get(n) not in names and n not in SILENT_STATS]  # named: no exported line
        names, values = zip(*keep) if keep else ((), ())
        vals = {}
        for n, v in zip(names, values):
            vals[n] = vals.get(n, 0) + v
        out, left = [], dict(vals)
        for n in names:
            if n not in left:
                continue
            blocks = [b for b in self.by_stat.get(n, ()) if all(x in vals for x in b["names"]) or True]
            # prefer the block that takes the most of this modifier's stats
            blocks.sort(key=lambda b: -sum(x in left for x in b["names"]))
            if not blocks:
                v = left.pop(n)
                if n not in self.silent and v != 0:
                    out.append((f"?stat:{n}", (v,)))
                continue
            b = blocks[0]
            vs = [left.get(x, 0) for x in b["names"]]
            for x in b["names"]:
                left.pop(x, None)
            if all(v == 0 for v in vs):
                continue  # a zero roll shows no line
            for conds, body, handlers in b["entries"]:
                if all(self._cond(c, v) for c, v in zip(conds, vs)):
                    nv = list(vs)
                    named = {}
                    for h, idx in handlers:
                        if h == "passive_hash":
                            named[idx] = (self.passive.get(int(nv[idx])) or f"passive {int(nv[idx])}").lower()
                            continue
                        if h in ("display_indexable_skill", "display_indexable_support", "display_indexable_non_active_support"):
                            tbl = self.gems["IndexableSkillGems" if h == "display_indexable_skill" else "IndexableSupportGems"]
                            named[idx] = (tbl.get(int(nv[idx])) or f"gem {int(nv[idx])}").lower()
                            continue
                        r = _handler(h, nv[idx])
                        if r is None:
                            self.unknown_handlers[h] += 1
                        else:
                            nv[idx] = r
                    for piece in body.split("\\n"):
                        nums, parts = [], []
                        auto = 0
                        for m in re.finditer(r"\{(\d*)[^}]*\}|(\d+(?:\.\d+)?)|([^{\d]+|\d)", piece):
                            if m.group(1) is not None:
                                if m.group(1) == "":
                                    i, auto = auto, auto + 1
                                else:
                                    i = int(m.group(1))
                                if i in named: parts.append(named[i])
                                else: nums.append(nv[i]); parts.append("#")
                            elif m.group(2) is not None:
                                nums.append(float(m.group(2))); parts.append("#")
                            else:
                                parts.append(m.group(3))
                        out.append((norm_template("".join(parts)), tuple(nums)))
                    break
            else:
                out.append((f"?nocond:{'|'.join(b['names'])}", tuple(vs)))
        pre = "".join(PREFIX_STATS[n] for n in names if n in PREFIX_STATS)
        return [(pre + k, nums) for k, nums in out] if pre else out


# --------------------------------------------------------------------------- exported lines

_NUM = r"(?:(?<=^)|(?<=[\s(]))[+-]?\d+(?:\.\d+)?|\d+(?:\.\d+)?"


def norm_template(t):
    t = re.sub(r"\[([^\]|]*\|)?([^\]]*)\]", r"\2", t)   # the client's [Link|Text] markup
    t = re.sub(r"\s*\([^()\d]*\)", "", t)
    t = re.sub(r"^(socketed gems are supported by level # .*?)( support)$", r"\1", t.lower().strip())  # PoB writes "... Support"  # reminder text in brackets (no number in it)
    t = t.replace("+#", "#").replace("-#", "#")
    return re.sub(r"\s+", " ", t).strip().lower()


def exported_lines(text, ranges=None):
    """[(template, numbers, decimals, raw)] for the modifier lines of one PoB item text (lines after 'Implicits: N').
    ranges: {line index (1-based over those lines): range 0..1} for a unique's '(a-b)' lines."""
    lines = [l.strip() for l in text.strip().splitlines() if l.strip()]
    sel = 1
    for l in lines:
        m = re.match(r"Selected Variant:\s*(\d+)", l)
        if m: sel = int(m.group(1))
    start = next((i for i, l in enumerate(lines) if re.match(r"Implicits:\s*\d+", l)), None)
    if start is None:
        return []
    out = []
    for idx, raw in enumerate(lines[start + 1:], 1):
        tags = re.findall(r"\{([^}]*)\}", raw)
        body = re.sub(r"\{[^}]*\}", "", raw).strip()
        skip = False
        for t in tags:
            m = re.match(r"variant:([\d,]+)", t)
            if m and str(sel) not in m.group(1).split(","):
                skip = True
        if skip or not body or body.lower() in ("corrupted", "mirrored", "split", "fractured item", "synthesised item", "unidentified") \
                or body.endswith(" Item") and not any(c.isdigit() for c in body) or body.startswith("Foil Unique"):
            continue
        r = (ranges or {}).get(idx)
        dec = []
        def sub_range(m):
            a, b = float(m.group(1)), float(m.group(2))
            v = a + (b - a) * (r if r is not None else 0.5)
            return str(round(v, 2) if "." in m.group(1) + m.group(2) else round(v))
        if r is not None or re.search(r"\(\d+(?:\.\d+)?-\d+(?:\.\d+)?\)", body):
            body2 = re.sub(r"\((\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)\)", sub_range, body)
            ranged = True
        else:
            body2, ranged = body, False
        nums = []
        def sub_num(m):
            s = m.group(0); nums.append(float(s)); dec.append(len(s.split(".")[1]) if "." in s else 0); return "#"
        key = norm_template(re.sub(_NUM, sub_num, body2))
        out.append((key, tuple(nums), tuple(dec), raw, ranged))
    return out


# --------------------------------------------------------------------------- the accounting itself

def account(exported, saved, eps=1e-9):
    """exported: [(template, numbers, decimals, raw, ranged)]; saved: [(template, numbers, mod id, (gmin, gmax))].
    (gmin, gmax) is the factor range the saved roll may carry on its way to the exported line: (1, 1) unless the item has a catalyst
    quality or "increased ... Modifier magnitudes" lines that reach this kind of modifier (scaled rolls are rounded by the server:
    one unit of slack per scaled modifier).  Per template the saved numbers must add up to the exported ones within the display
    rounding.  Returns {'lost': [...], 'unexplained': [...], 'mismatch': [...]}."""
    E, S = defaultdict(list), defaultdict(list)
    for key, nums, dec, raw, ranged in exported:
        E[key].append((nums, dec, raw, ranged))
    for key, nums, mod, g in saved:
        S[key].append((nums, mod, g))
    res = {"lost": [], "unexplained": [], "mismatch": []}
    for key, lines in E.items():
        if key not in S:
            res["lost"].extend({"line": ln[2], "template": key} for ln in lines)
            continue
        width = {len(n) for n, *_ in lines} | {len(n) for n, _, _ in S[key]}
        if len(width) != 1:
            res["mismatch"].append({"template": key, "exported": [ln[2] for ln in lines], "saved": [m for _, m, _ in S[key]],
                                    "why": "number count differs"})
            continue
        good = True
        for j in range(width.pop()):
            e = sum(n[j] for n, *_ in lines)
            ulp = max(10 ** -d[j] for _, d, *_ in lines) * (2 if any(r for *_, r in lines) else 1)
            lo = hi = 0.0
            tol = 0.5 * ulp
            for n, _, (g0, g1) in S[key]:
                v = n[j]
                a, b = v * g0, v * g1
                lo += min(a, b); hi += max(a, b)
                tol += 1.0 if g1 != g0 or g1 != 1 else 0.0  # a scaled roll is rounded by the server: one unit each
            if not (lo - tol - eps <= e <= hi + tol + eps):
                good = False
                break
        if not good:
            res["mismatch"].append({"template": key, "exported": [ln[2] for ln in lines],
                                    "saved": [(m, [round(x, 3) for x in n], g) for n, m, g in S[key]]})
    for key, items in S.items():
        if key not in E:
            res["unexplained"].extend({"mod": m, "template": key, "numbers": [round(x, 3) for x in n]} for n, m, _ in items)
    return res


def factor_range(gen, catq, magn, sec=5):
    """(gmin, gmax) a saved roll of a modifier of generation type gen (1 prefix, 2 suffix) in section sec (4 implicit, 5 explicit,
    6 enchant) may carry.  magn: [(kind, signed percent)] from the item's "... Modifier magnitudes" lines; kinds reach the sections
    Implicit -> 4, Enchantment -> 6, Explicit/Unveiled -> 5, Prefix/Suffix -> 5 with that generation type (a tag on a crafted line is
    not modelled: it may or may not reach this modifier, so the range spans both).  catq: the catalyst quality, same."""
    kinds = {4: ("Implicit",), 6: ("Enchantment",)}.get(sec, ("Explicit", "Unveiled") + (("Prefix",) if gen == 1 else ("Suffix",) if gen == 2 else ()))
    up = sum(p for k, p in magn if k in kinds and p > 0) + (catq or 0)
    down = sum(p for k, p in magn if k in kinds and p < 0)
    return (1 + down / 100, 1 + up / 100)


_MODS = {}


def mod_row(k, mod_id, cols):
    """The first Mods row with this Id (what `SELECT cols FROM Mods WHERE Id=? ` returns first), None if none. Mods has no index on
    Id, so every SELECT was a full table scan (about 2 ms): the whole table is read once per connection instead."""
    idx = _MODS.get(id(k))
    if idx is None:
        idx = _MODS[id(k)] = {}
        names = [d[1] for d in k.execute("PRAGMA table_info(Mods)")]
        for row in k.execute("SELECT * FROM Mods"):
            idx.setdefault(row[names.index("Id")], dict(zip(names, row)))
    r = idx.get(mod_id)
    return None if r is None else tuple(r[c] for c in cols)


class ItemAccounting:
    def __init__(self, client_db, world_db=None):
        self.k = client_db
        self.w = world_db
        self._server = {}
        self.desc = Descriptions(client_db)
        self._stats = {}

    def stat_names(self, mod_id):
        if mod_id not in self._stats:
            row = mod_row(self.k, mod_id, [f"StatsKey{i}" for i in range(1, 9)])
            keys = [x for x in (row or ()) if x is not None]
            self._stats[mod_id] = [(self.k.execute("SELECT Id FROM Stats WHERE _row=?", (x,)).fetchone() or ("?",))[0] for x in keys]
        return self._stats[mod_id]

    def render_saved(self, statvals, catq=0, magn=(), tq=None, secs=None):
        out = []
        # a tincture's modifiers carry its own "increased effect" and its quality
        effect = sum(v for m, vs in statvals for n, v in zip(self.stat_names(m), vs) if n == "local_tincture_mod_effect_+%")
        for n_mod, (mod_id, vals) in enumerate(statvals):
            names = self.stat_names(mod_id)
            g = factor_range(self.gen_type(mod_id), catq, magn, secs[n_mod] if secs else 5)
            if tq is not None and names != ["local_tincture_mod_effect_+%"]:
                g = (1.0, max(g[1], (1 + effect / 100) * (1 + tq / 100)))
            if not names:
                out.append((f"?mod:{mod_id}", tuple(vals), mod_id, g))
                continue
            lines = self.desc.render(names, vals)
            if mod_id.startswith("StarterPassiveTreeJewelUnique"):
                # Pure Talent: the client shows a header line per class and the class's line; PoB writes "<Class>: <line>"
                cls, res = None, []
                for key, nums in lines:
                    m = re.match(r"while your passive skill tree connects to the (\w+)'s starting location, you gain:", key)
                    if m:
                        cls = m.group(1)
                    else:
                        res.append(((cls + ": " if cls else "") + key, nums))
                lines = res
            for key, nums in lines:
                out.append((key, nums, mod_id, g))
        return out

    def gen_type(self, mod_id):
        row = mod_row(self.k, mod_id, ["GenerationType"])
        return row[0] if row else 0

    # Cluster jewels: "Adds N Passive Skills" and "Added Small Passive Skills grant: ..." are the jewel's enchantment, saved as its one
    # JewelExpansionPassiveNodes modifier (an index, no text) and realized as cluster passives (layer 1 compares the node lists).
    # They are consumed only against that modifier, once; a notable ("1 Added Passive Skill is X") or a socket line is an ordinary
    # modifier line and is accounted like any other.
    _CLUSTER = re.compile(r"^adds # passive skills$|^added small passive skills grant:")

    def cluster(self, exported, saved):
        pn = [x for x in saved if x[2].startswith("JewelExpansionPassiveNodes")]
        keep, lost = [], []
        for e in exported:
            if self._CLUSTER.match(e[0]):
                if not pn:
                    lost.append({"line": e[3], "template": e[0]})
            else:
                keep.append(e)
        return keep, [x for x in saved if x not in pn], {"lost": lost, "mismatch": []}

    def server_view(self, name):
        """(templates, mod ids) of the server's own definition of the unique `name` (world.db: fixed, variant, roll-option, foulborn,
        vestigial modifiers and a unique jewel's), rendered through the client's descriptions at both ends of every stat's range."""
        if name not in self._server:
            ids = set()
            if self.w is not None:
                for sql in ("SELECT mod FROM unique_item_mods WHERE name=?", "SELECT mod FROM unique_jewel_mods WHERE name=?",
                            "SELECT mod FROM unique_item_variant_mods WHERE name=?", "SELECT mod FROM unique_item_roll_options WHERE name=?",
                            "SELECT foulborn_mod FROM unique_item_foulborn_mods WHERE name=?", "SELECT original_mod FROM unique_item_foulborn_mods WHERE name=?",
                            "SELECT mod FROM unique_item_vestigial_mods WHERE name=?"):
                    ids.update(r[0] for r in self.w.execute(sql, (name,)) if r[0])
            templates = set()
            for mod in ids:
                names = self.stat_names(mod)
                row = mod_row(self.k, mod, [c for i in range(1, 9) for c in (f"Stat{i}Min", f"Stat{i}Max")])
                if not names or not row:
                    continue
                for pick in (0, 1):
                    vals = [(row[2 * i + pick] or 0) for i in range(len(names))]
                    templates.update(k for k, _ in self.desc.render(names, vals))
                    templates.update(k for k, _ in self.desc.render(names, [-v for v in vals]))
            self._server[name] = (templates, ids, bool(ids))
        return self._server[name]

    def item(self, text, ranges, statvals, catq=0, magn=(), tq=None, secs=None, unique=None):
        exported, saved = exported_lines(text, ranges), self.render_saved(statvals, catq, magn, tq, secs)
        if any(x[2].startswith("StarterPassiveTreeJewelUnique") for x in saved):  # Pure Talent's one header line
            exported = [e for e in exported if not e[0].startswith("while your passive skill tree connects to a class")]
        exported = [(WORDING.get(e[0], e[0]),) + tuple(e[1:]) for e in exported]
        extra = {"lost": [], "mismatch": []}
        if any(self._CLUSTER.match(e[0]) for e in exported) or any(x[2].startswith('JewelExpansionPassiveNodes') for x in saved):
            exported, saved, extra = self.cluster(exported, saved)
        r = account(exported, saved)
        for k in extra:
            r[k] = extra[k] + r[k]
        if unique and self.w is not None:
            # A documented server gap, found from the server's own definition of the unique (world.db): an exported line no modifier
            # of that definition renders to (PoB's text and the server's unique differ), or a saved modifier the definition has that
            # the export does not show.  Lines/modifiers outside the definition stay what they were (lost / unexplained).
            templates, ids, known = self.server_view(unique)
            if known:
                r["gap-lost"] = [x for x in r["lost"] if WORDING.get(x["template"], x["template"]) not in templates]
                r["lost"] = [x for x in r["lost"] if x not in r["gap-lost"]]
                r["gap-unexplained"] = [x for x in r["unexplained"] if x["mod"] in ids]
                r["unexplained"] = [x for x in r["unexplained"] if x not in r["gap-unexplained"]]
        return r
