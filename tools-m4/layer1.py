"""Layer 1: structural diff, PoB build XML (read here with a plain XML parser, not the importer's) vs the character
read back from the scratch save DB (plain SQL).  Output: per build a list of
{category, what, pob, saved, in_warnings}.  A silent loss (in_warnings false) is the worst class.

  python -I tools/layer1.py --tag m1
"""
import argparse, json, re, sqlite3, xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
import os as _os
SCR = Path(_os.environ.get("M4_SCRATCH", str(HERE / "scratch")))
CLASSES = ["Scion", "Marauder", "Ranger", "Witch", "Duelist", "Templar", "Shadow"]
AURA_SKILLS = {"Determination", "Grace", "Haste", "Hatred", "Anger", "Wrath", "Clarity", "Vitality", "Precision"}
TIMELESS = {"Lethal Pride", "Brutal Restraint", "Elegant Hubris", "Glorious Vanity", "Militant Faith", "Heroic Tragedy"}
MARKERS = {"corrupted", "mirrored", "synthesised item", "fractured item", "split", "unidentified", "veiled"}


import unicodedata
def norm(s):
    s = "".join(ch for ch in unicodedata.normalize("NFKD", s or "") if not unicodedata.combining(ch)).lower()
    s = {"warden": "raider"}.get(s, s)  # m4: the client's internal ascendancy name Raider is shown as Warden
    s = s.replace(" support", "")
    return re.sub(r"[^a-z0-9]", "", s)


class Db:
    def __init__(self, root):
        self.c = sqlite3.connect(f"file:{(root / 'data' / 'characters.db').as_posix()}?mode=ro", uri=True)
        self.k = sqlite3.connect(f"file:{(root / 'data' / 'client.db').as_posix()}?mode=ro", uri=True)
        self.base = {}
        self._stats = {}
        self._names = {}
        for row in self.k.execute("SELECT HASH32, Name FROM BaseItemTypes"):
            if row[0] is not None:
                self.base[row[0] & 0xFFFFFFFF] = row[1]
        self.node = {}  # graph id -> (ascendancy?, name)
        self.expansion = set()  # cluster-jewel sockets: the importer keeps them in the cluster list, not in passives
        self.start = set()  # ascendancy starting nodes: the game gives them, they are not saved
        for gid, name, asc, st in self.k.execute("SELECT PassiveSkillGraphId, Name, AscendancyKey, IsAscendancyStartingNode FROM PassiveSkills"):
            pass
        for gid, name, asc, st, ex in self.k.execute("SELECT PassiveSkillGraphId, Name, AscendancyKey, IsAscendancyStartingNode, IsExpansion FROM PassiveSkills"):
            if ex and name and "Jewel Socket" in name:
                self.expansion.add(gid)
            self.node[gid] = (asc is not None, name)
            if st or (name in ("SIX", "Seven") or (name or "").upper() in [c.upper() for c in CLASSES] and (name or "").isupper()):
                self.start.add(gid)

    def stat_count(self, mod_id):
        if mod_id not in self._stats:
            row = self.k.execute("SELECT " + "+".join(f"(StatsKey{i} IS NOT NULL)" for i in range(1, 9)) + " FROM Mods WHERE Id=?", (mod_id,)).fetchone()
            self._stats[mod_id] = max(1, row[0] if row else 1)
        return self._stats[mod_id]

    def stat_names(self, mod_id):
        """The stat ids of a modifier in the order of its saved values (cached)."""
        if mod_id not in self._names:
            row = self.k.execute("SELECT " + ",".join(f"StatsKey{i}" for i in range(1, 9)) + " FROM Mods WHERE Id=?", (mod_id,)).fetchone()
            keys = [k for k in (row or ()) if k is not None]
            self._names[mod_id] = [(self.k.execute("SELECT Id FROM Stats WHERE _row=?", (k,)).fetchone() or ("?",))[0] for k in keys]
        return self._names[mod_id]

    def name_of(self, t):
        return self.base.get(t & 0xFFFFFFFF, f"?type{t}")


def parse_item(text):
    lines = [l.strip() for l in text.strip().splitlines() if l.strip() and not l.strip().startswith("<")]
    rarity = (lines[0].split(":", 1)[1].strip() if lines and lines[0].startswith("Rarity:") else "NORMAL").upper()
    body = lines[1:]
    name = body[0] if body else ""
    base = body[1] if rarity in ("RARE", "UNIQUE", "RELIC") and len(body) > 1 else name
    if rarity == "RELIC":
        rarity = "UNIQUE"  # foil unique
    base = re.sub(r"\s*\(.*\)$", "", base)  # "Two-Toned Boots (Armour/Energy Shield)" is saved as "Two-Toned Boots"
    info = {"rarity": rarity, "name": name, "base": base, "quality": 0, "sockets": 0, "mods": 0, "corrupted": False}
    imp = None
    for i, l in enumerate(body):
        m = re.match(r"Implicits:\s*(\d+)", l)
        if m:
            imp = (i, int(m.group(1)))
            break
    for l in body:
        if l.startswith("Quality:") or l.startswith("CatalystQuality:"):
            info["quality"] += int(re.sub(r"\D", "", l) or 0)
        if l.startswith("Sockets:"):
            info["sockets"] = len(re.findall(r"[RGBWAD]", l.split(":", 1)[1]))
        if l.lower() == "corrupted":
            info["corrupted"] = True
    if imp:
        mods = [l for l in body[imp[0] + 1:] if l.lower() not in MARKERS and not l.lower().startswith("foil unique")]
        info["mods"] = len(mods)
        info["implicits"] = imp[1]
        # r3: every number the exported modifier lines show (the {tags} PoB puts in front are not numbers of the line)
        nums = Counter()
        for l in mods:
            for n in re.findall(r"\d+(?:\.\d+)?", re.sub(r"\{[^}]*\}", "", l)):
                nums[float(n)] += 1
        info["nums"] = nums
        # r4: the two things that scale a saved roll into the exported line: the catalyst's quality (the server applies it when it
        # reads the item) and the "N% increased Explicit Modifier magnitudes" line (Subsume the Source)
        info["catq"] = sum(int(re.sub(r"\D", "", l) or 0) for l in body if l.startswith("CatalystQuality:"))
        info["magn"] = sum(int(m.group(1)) for l in mods for m in [re.match(r"(\d+)% increased Explicit Modifier magnitudes", re.sub(r"\{[^}]*\}", "", l))] if m)
    return info


def read_pob(path):
    root = ET.parse(path).getroot()
    b = root.find("Build")
    tree = root.find("Tree")
    specs = tree.findall("Spec")
    spec = specs[int(tree.get("activeSpec", "1")) - 1]
    nodes = [int(x) for x in (spec.get("nodes") or "").split(",") if x]
    mast = {int(a): int(b2) for a, b2 in re.findall(r"\{(\d+),(\d+)\}", spec.get("masteryEffects") or "")}
    items = {}
    for it in root.find("Items").findall("Item"):
        items[int(it.get("id"))] = parse_item(it.text or "")
    iset_all = root.find("Items").findall("ItemSet")
    iset = iset_all[int(root.find("Items").get("activeItemSet", "1")) - 1] if iset_all else None
    equipped = {}
    if iset is not None:
        for s in iset.findall("Slot"):
            if int(s.get("itemId", "0")) > 0:
                equipped[s.get("name")] = int(s.get("itemId"))
    for s in spec.findall("Sockets/Socket"):
        if int(s.get("itemId", "0")) > 0:
            equipped["Jewel " + s.get("nodeId")] = int(s.get("itemId"))
    ss = root.find("Skills")
    sets = ss.findall("SkillSet") or [ss]
    aset = sets[int(ss.get("activeSkillSet", "1")) - 1] if len(sets) >= int(ss.get("activeSkillSet", "1")) else sets[0]
    gems = []
    aura_gems = []  # the enabled aura gems the server restores as active auras (the parity suite's list)
    for sk in aset.findall("Skill"):
        if sk.get("source"):
            continue  # item-granted skill (the item itself grants it; the importer drops the warning on purpose)
        if sk.get("enabled") == "true":
            aura_gems += [{"skillId": g.get("skillId")} for g in sk.findall("Gem")
                          if g.get("enabled") == "true" and g.get("skillId") in AURA_SKILLS]
        for g in sk.findall("Gem"):
            gems.append({"name": g.get("nameSpec") or g.get("skillId"), "level": int(g.get("level", "1")),
                         "quality": int(g.get("quality", "0")), "slot": sk.get("slot"), "enabled": g.get("enabled") == "true"})
    stats = {p.get("stat"): float(p.get("value")) for p in b.findall("PlayerStat") if p.get("value") not in (None, "")}
    return {"className": b.get("className"), "ascendClassName": b.get("ascendClassName"), "level": int(b.get("level", "1")),
            "pantheonMajor": b.get("pantheonMajorGod"), "pantheonMinor": b.get("pantheonMinorGod"), "bandit": b.get("bandit"),
            "treeVersion": spec.get("treeVersion"), "nodes": nodes, "mastery": mast, "items": items, "equipped": equipped,
            "gems": gems, "aura_gems": aura_gems, "stats": stats, "overrides": len(spec.findall("Overrides/Override"))}


def saved_state(db, name):
    c = db.c
    ch = c.execute("SELECT id, class, level FROM account_characters WHERE name=? COLLATE NOCASE", (name,)).fetchone()
    if not ch:
        return None
    cs = c.execute("SELECT id, passives, cluster_passives, pantheon_major, pantheon_minor, descendancy_nodes FROM character_saves "
                   "WHERE name=? COLLATE NOCASE AND deleted_utc IS NULL", (name,)).fetchone()
    if not cs:
        return {"cls": CLASSES[ch[1]], "level": ch[2], "nosave": True}
    sid = cs[0]
    asc = c.execute("SELECT ascendancy, nodes FROM character_ascendancies WHERE save=?", (sid,)).fetchone()
    placed, socketed, loose = [], [], []
    for r in c.execute("SELECT id, inventory, role, parent, type, quality, rarity, sockets, corrupted, ord FROM items "
                       "WHERE character=?", (sid,)):
        d = {"id": r[0], "inv": r[1], "role": r[2], "parent": r[3], "name": db.name_of(r[4]), "quality": r[5],
             "rarity": r[6], "sockets": json.loads(r[7] or "[]"), "corrupted": bool(r[8])}
        if r[2] == "placed":
            d["mods"] = c.execute("SELECT count(*) FROM item_mods WHERE item=?", (r[0],)).fetchone()[0]
            # m7: a client modifier can carry several stat lines (Sublime Vision's one row has three), so the lines a saved item shows
            # are the stat count of each saved modifier, not the row count
            mrows = c.execute("SELECT mod, stat_values FROM item_mods WHERE item=?", (r[0],)).fetchall()
            d["lines"] = sum(db.stat_count(m[0]) for m in mrows)
            d["statvals"] = [(m[0], json.loads(m[1] or "[]")) for m in mrows]
            placed.append(d)
        elif r[2] == "socketed":
            socketed.append(d)
    return {"cls": CLASSES[ch[1]], "level": ch[2], "passives": set(json.loads(cs[1] or "[]")),
            "cluster": json.loads(cs[2] or "[]"), "pantheon": (cs[3], cs[4]),
            "asc": asc[0] if asc else None, "ascnodes": (set(json.loads(asc[1] or "[]")) if asc else set()) | set(json.loads(cs[5] or "[]")),
            "mast": dict(c.execute("SELECT node, effect FROM character_masteries WHERE save=?", (sid,)).fetchall()),
            "placed": placed, "socketed": socketed}


SCALES = (1, 100, 60, 1000, 10, 0.01, 1 / 60)


def _explained(vals, avail, scales):
    """r4: can the saved values be split into groups, each group's sum one exported line of the item (scaled by a unit
    conversion f and the catalyst / explicit-magnitude factor g), every line used once?  (A line shown for a split roll, a
    catalyst-boosted roll, a hybrid sharing a line with a plain affix.)  scales: (f, g) pairs."""
    if not vals:
        return True
    if len(vals) > 10:
        return True  # too many to split: the repeated-value rule alone decides
    first, rest = vals[0], vals[1:]
    for mask in range(1 << len(rest)):
        grp = [first] + [v for i, v in enumerate(rest) if mask >> i & 1]
        left = [v for i, v in enumerate(rest) if not mask >> i & 1]
        tot = abs(sum(grp))
        for f, g in scales:
            r = 0.5 * len(grp) * g if g != 1 else 0  # each saved roll is rounded before the factor
            for n in [n for n, c in avail.items() if c > 0]:
                if abs(tot * g * f - n) <= 0.011 + r * f or abs(tot * g / f - n) <= 0.011 + r / f:
                    avail[n] -= 1
                    ok = _explained(left, avail, scales)
                    avail[n] += 1
                    if ok:
                        return True
    return False


def stat_total_check(it, saved, db):
    """r3: the item's total of a stat against the exported lines. A stat saved by two or more modifiers (a plain affix and a
    hybrid) must be explained by the exported numbers: either the sum is a number of a line, or no value is saved more often than the
    exported lines show it (a crafted and a natural line show separately).  A double count (211% saved as 211 and 211 beside
    one exported 211% line) is a value saved twice with one line.  Output: list of (stat, values, sum).
    r4: a repeated value is still explained when the saved values split into groups that each add up to one exported line (the
    line of a split roll, the item's catalyst quality or its explicit-magnitude line scaling it); a stat whose modifiers all carry
    1 (a counter or a flag: Grand Spectrum, Primordial Chain) or 0 is not a roll."""
    nums = Counter(it.get("nums") or {})
    if not nums:
        return []
    mult = [1.0]
    for pct in (it.get("catq") or 0, it.get("magn") or 0):
        if pct:
            mult += [(1 + pct / 100) * m for m in mult]
    per = {}
    for mod_id, vals in saved.get("statvals", []):
        for name, v in zip(db.stat_names(mod_id), vals):
            per.setdefault(name, []).append(v)
    out = []
    for name, vals in per.items():
        if len(vals) < 2 or name == "?" or name.startswith(("local_unique_hungry_loop", "local_has_X")):
            continue
        if all(v == 0 for v in vals) or all(abs(v) == 1 for v in vals):
            continue
        tot = sum(vals)
        if any(abs(abs(tot) * f - n) < 0.011 or abs(abs(tot) / f - n) < 0.011 for n in nums for f in SCALES):
            continue
        # the double-count signature: one value saved more often than the exported lines show it
        def shown(v):
            return sum(c for n, c in nums.items() if any(abs(abs(v) * f - n) < 0.011 or abs(abs(v) / f - n) < 0.011 for f in SCALES))
        if any(k >= 2 and shown(v) < k for v, k in Counter(vals).items()):
            if _explained(vals, Counter(nums), [(f, m) for f in SCALES for m in mult]):
                continue
            out.append((name, vals, tot))
    return out


def mentioned(warnings, *tokens):
    low = [w.lower() for w in warnings]
    return any(t and t.lower() in w for t in tokens for w in low)


def diff_build(pob, sv, warnings, db):
    out = []

    def add(cat, what, p, s, in_w=None, tokens=()):
        out.append({"category": cat, "what": what, "pob": p, "saved": s,
                    "in_warnings": mentioned(warnings, *tokens) if in_w is None else in_w})

    if sv is None or sv.get("nosave"):
        add("character", "character not saved", pob["className"], None, False)
        return out
    if pob["className"] != sv["cls"]:
        add("class", "class", pob["className"], sv["cls"], False)
    if pob["level"] != sv["level"]:
        add("level", "level", pob["level"], sv["level"], False)
    if norm(pob["ascendClassName"]) != norm(sv["asc"]) and (pob["ascendClassName"] not in (None, "None") or sv["asc"]):
        add("ascendancy", "ascendancy", pob["ascendClassName"], sv["asc"], False)
    for god, p, s in (("major", pob["pantheonMajor"], sv["pantheon"][0]), ("minor", pob["pantheonMinor"], sv["pantheon"][1])):
        if (p or "None") != "None" and norm(p) != norm(s):
            add("pantheon", f"pantheon {god}", p, s, False, ("pantheon", p))
    # passives: ascendancy nodes by the client table, clusters by id range, the rest plain
    cluster = [n for n in pob["nodes"] if n >= 65536] + [n for n in pob["nodes"] if n in db.expansion]
    plain, ascn = [], []
    for n in pob["nodes"]:
        if n >= 65536 or n in db.expansion:
            continue
        (ascn if db.node.get(n, (False, None))[0] else plain).append(n)
    saved_all = sv["passives"] | sv["ascnodes"]
    for n in plain:
        if n not in sv["passives"] and n not in sv["ascnodes"] and n not in db.start:
            add("passive", f"node {n} {db.node.get(n, (0, '?'))[1]}", "allocated", "missing", None, (str(n), db.node.get(n, (0, "\0"))[1]))
    for n in ascn:
        if n not in sv["ascnodes"] and n not in db.start:
            add("ascendancy-node", f"node {n} {db.node.get(n, (0, '?'))[1]}", "allocated", "missing", None, (str(n), db.node.get(n, (0, "\0"))[1], "ascendancy"))
    pset = set(pob["nodes"])
    for n in sv["passives"] | sv["ascnodes"]:
        if n not in pset:
            add("passive-extra", f"node {n} {db.node.get(n, (0, '?'))[1]}", "not allocated", "saved", None, (str(n),))
    if len(cluster) != len(sv["cluster"]):
        add("cluster-count", "cluster-jewel node count (PoB nodes >= 65536 vs saved cluster list)", len(cluster), len(sv["cluster"]), None, ("cluster",))
    for n, e in pob["mastery"].items():
        if n in pset and n not in sv["mast"]:
            add("mastery", f"mastery node {n} {db.node.get(n, (0, '?'))[1]}", e, None, None, (str(n), "mastery"))
        elif n in pset and sv["mast"][n] != e:
            add("mastery", f"mastery node {n} effect", e, sv["mast"][n], None, (str(n), "mastery"))
    # items: best-scoring saved item of the same base (jewels share bases, so score rarity, corruption, mod count)
    avail = list(sv["placed"])
    swell = [g for g in sv["socketed"]]  # abyss jewels sit in sockets
    missing_hosts = set()
    for slot, iid in sorted(pob["equipped"].items(), key=lambda kv: "Abyssal" in kv[0]):
        it = pob["items"].get(iid)
        if not it:
            continue
        if "Abyssal" in slot and slot.split(" Abyssal")[0] in missing_hosts:
            continue  # its host item is the thing reported missing
        pool = swell if "Abyssal" in slot else avail
        cands = [x for x in pool if norm(x["name"]) == norm(it["base"])] or \
                [x for x in pool if norm(x["name"]) and re.search(r"\b" + re.escape(x["name"].lower()) + r"\b", it["name"].lower())]  # m7: whole words ("Silver Flask" is not in "Quicksilver Flask")
        toks = (it["name"], it["base"], slot)
        if not cands:
            add("item", f"{slot}: {it['name']} ({it['base']})", "equipped", "missing", None, toks)
            missing_hosts.add(slot)
            continue
        def score(x):
            return ((it["rarity"][0] == "NMRU"[x["rarity"]]) * 4 + (it["corrupted"] == x["corrupted"]) * 2
                    + (it["quality"] == x["quality"]) * 1 + (it["sockets"] == len(x["sockets"])) * 1.5  # m7: same socket count (two Thicket Bows)
                    - abs(it["mods"] - x.get("lines", x.get("mods", it["mods"]))) * 0.5)  # m7: compare with the stat lines, and weigh them (jewels share bases)
        s = max(cands, key=score)
        pool.remove(s)
        for name, vals, tot in stat_total_check(it, s, db):
            add("item-stat-total", f"{slot}: {it['name']} ({it['base']}) {name}", f"line numbers {sorted(it['nums'])[:12]}",
                f"saved {vals} total {tot}", False)
        if it["rarity"][0] != "NMRU"[s["rarity"]]:
            add("item-rarity", f"{slot}: {it['base']}", it["rarity"], "NMRU"[s["rarity"]], None, toks)
        if it["quality"] != s["quality"]:
            add("item-quality", f"{slot}: {it['base']}", it["quality"], s["quality"], None, toks)
        if it["corrupted"] != s["corrupted"]:
            add("item-corrupted", f"{slot}: {it['base']}", it["corrupted"], s["corrupted"], None, toks)
        if it["sockets"] != len(s["sockets"]) and "Flask" not in slot and "Jewel" not in slot:
            add("item-sockets", f"{slot}: {it['base']}", it["sockets"], len(s["sockets"]), None, toks)
        if "mods" not in s or it["name"] == "Impossible Escape":  # m4: wrapped keystone-radius line counted as 2 + marker lines
            pass
        elif it["mods"] > 0 and s["mods"] == 0:
            add("item-mods", f"{slot}: {it['name']} all mods lost", it["mods"], 0, None, toks)
        elif "Flask" in slot or it["base"].endswith("Jewel") and it["rarity"] == "UNIQUE" and it["name"] in TIMELESS:
            pass  # line counts do not map to mods (flask effect lines, timeless-jewel seed lines)
        elif it["mods"] > 0 and s.get("lines", s["mods"]) * 2 < it["mods"]:
            add("item-mods", f"{slot}: {it['name']} fewer than half the mod lines", it["mods"], s["mods"], None, toks)
        elif it["mods"] > s["mods"] and it["mods"] != s["mods"] and s["mods"] * 1 < it["mods"] - 3:
            add("item-mods-possible", f"{slot}: {it['name']} mod count (hybrid mods merge lines)", it["mods"], s["mods"], None, toks)
    # gems
    savedq = {}
    for g in sv["socketed"]:
        savedq.setdefault(norm(g["name"]), []).append(g["quality"])
    pobq = {}
    for g in pob["gems"]:
        if g["name"] in ("EnemyExplode",):  # PoB-internal pseudo gem, not a gem
            continue
        k = norm(g["name"])
        if not savedq.get(k) and " of " in g["name"] and savedq.get(norm(g["name"].rsplit(" of ", 1)[0])):
            k = norm(g["name"].rsplit(" of ", 1)[0])  # transfigured gem: saved as the base gem plus a variant
        pobq.setdefault(k, []).append(g)
    # m7: pair equal qualities first, then the nearest: a greedy pass in PoB's order paired a Q0 gem with the saved Q20 one
    # while the saved Q0 one went to another gem of the same name
    for k, gl in pobq.items():
        qs = savedq.get(k, [])
        left = []
        for g in gl:
            if g["quality"] in qs:
                qs.remove(g["quality"])
            else:
                left.append(g)
        for g in left:
            if not qs:
                add("gem", f"{g['name']} L{g['level']} Q{g['quality']} in {g['slot']}" + ("" if g["enabled"] else " (disabled)"),
                    "present", "missing", None, (g["name"], "skill group", str(g["slot"])))
                continue
            q = min(qs, key=lambda x: abs(x - g["quality"]))
            qs.remove(q)
            add("gem-quality", g["name"], g["quality"], q, None, (g["name"],))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="m1")
    a = ap.parse_args()
    res = HERE / "results" / a.tag
    imp = json.loads((res / "import.json").read_text(encoding="utf-8"))
    db = Db(SCR)
    out = {}
    for r in imp:
        bid = Path(r["xml"]).stem
        pob = read_pob(r["xml"])
        if not r.get("applied") or not r["applied"]["Ok"]:
            out[bid] = {"name": r["name"], "imported": False, "reason": (r["errors"] or [r.get("exception")])[:3], "diffs": []}
            continue
        sv = saved_state(db, r["name"])
        out[bid] = {"name": r["name"], "imported": True, "treeVersion": pob["treeVersion"], "diffs": diff_build(pob, sv, r["warnings"], db)}
    (res / "layer1.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    c = Counter(); silent = Counter()
    for b in out.values():
        for d in b["diffs"]:
            c[d["category"]] += 1
            if not d["in_warnings"]:
                silent[d["category"]] += 1
    print("builds", len(out), "imported", sum(b["imported"] for b in out.values()))
    for k, v in c.most_common():
        print(f"  {k:20s} {v:4d} (silent {silent[k]})")

if __name__ == "__main__":
    main()
