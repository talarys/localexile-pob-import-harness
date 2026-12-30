"""r4 independent sanity checks (reads the XML and the scratch DB directly; shares nothing with layer1.py):
  (i) Energy Blade builds: the saved main-hand weapon is a blank base carrying the exported sockets (colours, links);
  (ii) N random builds: the saved gem list (names, level, quality, order per item) equals the XML's active skill set;
  (iii) N random builds: the saved passive set (plain, ascendancy, cluster count, masteries) equals the XML's active spec.
  python -I tools-m4/sanity_independent.py --tag m14 [--n 5] [--seed 20261230]  (batches results/<tag>/b*, scratch/<tag>-b*)"""
import argparse, glob, json, random, re, sqlite3, sys
import xml.etree.ElementTree as ET
from pathlib import Path
H = Path(__file__).resolve().parent.parent
ap = argparse.ArgumentParser(); ap.add_argument("--tag", required=True); ap.add_argument("--n", type=int, default=5); ap.add_argument("--seed", type=int, default=20261230)
a = ap.parse_args()
SLOT_INV = {"Body Armour": 1, "Weapon 1": 2, "Weapon 2": 3, "Helmet": 4, "Amulet": 5, "Ring 1": 6, "Ring 2": 7, "Gloves": 8, "Boots": 9, "Belt": 10,
            "Weapon 1 Swap": 14, "Weapon 2 Swap": 15}
COL = {"R": 1, "G": 2, "B": 3, "W": 4, "A": 5, "D": 6}
builds = []
for d in sorted(glob.glob(str(H / "results" / a.tag / "b*"))):
    b = Path(d).name
    for r in json.load(open(d + "/import.json", encoding="utf-8")):
        builds.append((b, r))
dbs = {}
def dbs_of(b):
    if b not in dbs:
        root = H / "scratch" / f"{a.tag}-{b}" / "data"
        k = sqlite3.connect(f"file:{(root / 'client.db').as_posix()}?mode=ro", uri=True)
        c = sqlite3.connect(f"file:{(root / 'characters.db').as_posix()}?mode=ro", uri=True)
        base = {r[0] & 0xFFFFFFFF: r[1] for r in k.execute("SELECT HASH32, Name FROM BaseItemTypes") if r[0] is not None}
        lvl = {}
        for t, l, e in k.execute("SELECT ItemExperienceType, ItemCurrentLevel, Experience FROM ItemExperiencePerLevel"):
            lvl.setdefault(t, {})[e] = l
        gtype = {}
        for bk, t in k.execute("SELECT BaseItemTypesKey, ItemExperienceType FROM SkillGems"):
            gtype[bk] = t
        names = {r[0]: r[1] for r in k.execute("SELECT _row, Name FROM BaseItemTypes")}
        dbs[b] = (c, base, lvl, gtype, names, k)
    return dbs[b]
def gemlevel(b, type_hash, exp):
    c, base, lvl, gtype, names, k = dbs_of(b)
    row = k.execute("SELECT _row FROM BaseItemTypes WHERE HASH32=? OR HASH32=?", (type_hash, type_hash - (1 << 32) if type_hash >= 1 << 31 else type_hash)).fetchone()
    t = gtype.get(row[0]) if row else None
    if exp == -1:  # the server's convention (ItemCatalog Level()): -1 is one above the gem's maximum level
        return max(lvl.get(t, {0: 0}).values()) + 1
    return lvl.get(t, {}).get(exp)
def gnorm(s): return re.sub(r"[^a-z0-9]", "", re.sub(r" support$", "", s.lower().strip()))
def saved_id(b, r):
    c = dbs_of(b)[0]
    row = c.execute("SELECT id, passives, cluster_passives, descendancy_nodes FROM character_saves WHERE name=? COLLATE NOCASE AND deleted_utc IS NULL", (r["name"],)).fetchone()
    return row
def active_items(root):
    items = {i.get("id"): i for i in root.find("Items").findall("Item")}
    sets = root.find("Items").findall("ItemSet")
    sel = root.find("Items").get("activeItemSet", "1")
    s = next((x for x in sets if x.get("id") == sel), sets[0])
    return items, {sl.get("name"): sl.get("itemId") for sl in s.findall("Slot")}
out = []
# (i) Energy Blade
eb = []
for b, r in builds:
    t = open(r["xml"], encoding="utf-8").read()
    if re.search(r"^\s*Energy Blade", t, re.M):
        eb.append((b, r))
ok = 0; probs = []
for b, r in eb:
    root = ET.fromstring(open(r["xml"], encoding="utf-8").read())
    items, slots = active_items(root)
    c, base, *_ = dbs_of(b)
    sid = saved_id(b, r)[0]
    for sl in ("Weapon 1", "Weapon 2"):
        it = items.get(slots.get(sl, "0"))
        if it is None or not re.search(r"^\s*Energy Blade", it.text, re.M):
            continue
        txt = [l.strip() for l in it.text.splitlines() if l.strip() and not l.strip().startswith("<")]
        sk = next((l.split(":", 1)[1].strip() for l in txt if l.startswith("Sockets:")), "")
        groups = [g for g in sk.split() if g]
        cols = [COL[ch] for g in groups for ch in g if ch in COL]
        links = [len(re.findall("[A-Z]", g)) for g in groups]
        rows = c.execute("SELECT type, sockets, links, rarity, has_mods, name FROM items WHERE character=? AND role='placed' AND inventory=?", (sid, SLOT_INV[sl])).fetchall()
        if not rows:
            probs.append((r["xml"][-16:], sl, "no saved weapon")); continue
        t0, s0, l0, rar, hm, nm = rows[0]
        good = json.loads(s0) == cols and (json.loads(l0 or "[]") == links or not json.loads(l0 or "[]") and links == [1] * len(links))
        if good: ok += 1
        else: probs.append((Path(r["xml"]).stem, sl, base.get(t0 & 0xFFFFFFFF), s0, l0, "xml", cols, links))
print(f"(i) Energy Blade builds {len(eb)}: weapons with the exported sockets {ok}; problems {probs[:6]}")
rng = random.Random(a.seed)
pick = rng.sample(builds, a.n)
# (ii) gems
for b, r in pick:
    root = ET.fromstring(open(r["xml"], encoding="utf-8").read())
    c, base, *_ = dbs_of(b)
    row = saved_id(b, r); sid = row[0]
    sk = root.find("Skills"); ss = next((x for x in sk.findall("SkillSet") if x.get("id") == sk.get("activeSkillSet", "1")), sk.find("SkillSet")) if sk.findall("SkillSet") else sk
    want = {}
    nogroup = 0
    for g in ss.findall("Skill"):
        slot = g.get("slot")
        gems = [(gnorm(x.get("nameSpec") or x.get("skillId")), int(x.get("level", "1")), int(x.get("quality", "0")), x.get("enabled") != "false") for x in g.findall("Gem")]
        if slot in SLOT_INV: want.setdefault(SLOT_INV[slot], []).extend(gems)
        else: nogroup += len(gems)
    have = {}
    for inv, tp, q, exp in c.execute("SELECT inventory, type, quality, gem_experience FROM items WHERE character=? AND role='socketed' ORDER BY parent, ord", (sid,)):
        have.setdefault(inv, []).append((gnorm(base.get(tp & 0xFFFFFFFF, "?")), gemlevel(b, tp & 0xFFFFFFFF, exp), q))
    diffs = []
    for inv in sorted(set(want) | set(have)):
        w = [(n, l, q) for n, l, q, e in want.get(inv, [])]
        h = have.get(inv, [])
        # a transfigured gem is saved as its base gem (+ variant): compare on the saved name being a prefix of the exported one
        ok = len(w) == len(h) and all(hn == wn or wn.startswith(hn) for (wn, wl, wq), (hn, hl, hq) in zip(w, h)) and all(wl == hl and wq == hq for (wn, wl, wq), (hn, hl, hq) in zip(w, h))
        if not ok: diffs.append((inv, w, h))
    print(f"(ii) {Path(r['xml']).stem}: slots {len(set(want)|set(have))}, gems exported in slots {sum(map(len, want.values()))}, saved {sum(map(len, have.values()))}, groups without an item slot {nogroup}, differing slots {len(diffs)}")
    for d in diffs[:3]: print("     ", d)
# (iii) passives
for b, r in pick:
    root = ET.fromstring(open(r["xml"], encoding="utf-8").read())
    c = dbs_of(b)[0]
    row = saved_id(b, r); sid = row[0]
    tree = root.find("Tree"); spec = tree.findall("Spec")[int(tree.get("activeSpec", "1")) - 1]
    xn = {int(x) for x in (spec.get("nodes") or "").split(",") if x}
    plain = {n for n in xn if n < 65536}
    clus = {n for n in xn if n >= 65536 and (n & 0xF) < 12}
    xm = {int(m.group(1)): int(m.group(2)) for m in re.finditer(r"\{(\d+),(\d+)\}", spec.get("masteryEffects") or "")}
    sp = set(json.loads(row[1] or "[]")); sd = set(json.loads(row[3] or "[]"))
    asc = c.execute("SELECT nodes FROM character_ascendancies WHERE save=?", (sid,)).fetchone()
    sa = set(json.loads(asc[0] or "[]")) if asc else set()
    sm = dict(c.execute("SELECT node, effect FROM character_masteries WHERE save=?", (sid,)).fetchall())
    saved = sp | sd | sa
    k = dbs_of(b)[5]
    skip = {r_[0] for r_ in k.execute("SELECT PassiveSkillGraphId FROM PassiveSkills WHERE IsAscendancyStartingNode=1 OR (IsExpansion=1 AND Name LIKE '%Jewel Socket%') "
                                       "OR Name IN ('SIX','Seven','TEMPLAR','MARAUDER','RANGER','WITCH','DUELIST','SHADOW','SCION')")}
    exp_sockets = {r_[0] for r_ in k.execute("SELECT PassiveSkillGraphId FROM PassiveSkills WHERE IsExpansion=1 AND Name LIKE '%Jewel Socket%'")}
    missing, extra = sorted(plain - saved - skip), sorted(saved - plain)
    nsock = len(plain & exp_sockets)
    mm = {n: (xm.get(n), sm.get(n)) for n in set(xm) | set(sm) if xm.get(n) != sm.get(n)}
    cl = json.loads(row[2] or "[]")
    print(f"(iii) {Path(r['xml']).stem}: XML plain nodes {len(plain)} saved {len(saved)} missing {missing[:6]} extra {extra[:6]}; masteries xml {len(xm)} saved {len(sm)} differing {dict(list(mm.items())[:4])}; cluster nodes xml {len(clus)} + {nsock} cluster-jewel sockets, saved {len(cl)}; skipped (starts, in-cluster sockets) {len((plain - saved) & skip)}")
