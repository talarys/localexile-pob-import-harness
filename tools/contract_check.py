"""Contract check: the importer's copies of LocalExile server rules against the LocalExile checkout.
  python -I tools/contract_check.py [--localexile <dir>] [--waypoint <dir>]
Compares PobAuras.Families, the Hexes list, IsBlasphemySupport and the Energy Blade stand-in rule (BlankStandIn) with
AuraCatalog.BuffRows, CurseCatalog, Reservations.IsBlasphemySupport and ItemCatalog.TransformedStandIn / ItemDrops.Droppable.
Parses the C# sources with regexes. Prints every difference; exit 1 when there is one, 2 when a source could not be parsed."""
import argparse, re, sys
from pathlib import Path
import os as _os_root
POE_ROOT = Path(_os_root.environ.get("POE_ROOT") or Path(__file__).resolve().parents[2])  # folder holding LocalExile/, Waypoint/, corpus-public/

ap = argparse.ArgumentParser()
ap.add_argument("--localexile", default=str(POE_ROOT / "LocalExile"))
ap.add_argument("--waypoint", default=str(POE_ROOT / "Waypoint/.claude/worktrees/importer-main"))
a = ap.parse_args()
LE, WP = Path(a.localexile), Path(a.waypoint)
STANCES = {"BloodStance", "SandStance", "BloodAndSand", "FleshAndStone"}
diffs, fatal = [], []

def read(p):
    try: return p.read_text(encoding="utf-8-sig")
    except OSError as e: fatal.append(f"cannot read {p}: {e}"); return ""

def block(src, start_re, what):
    """Text from the first match of start_re to the matching closing brace/paren pair that follows."""
    m = re.search(start_re, src)
    if not m: fatal.append(f"{what}: not found"); return ""
    i = src.index("{", m.end() - 1) if src[m.end() - 1] != "{" else m.end() - 1
    depth, j = 0, i
    while j < len(src):
        depth += (src[j] == "{") - (src[j] == "}")
        if depth == 0: return src[i:j + 1]
        j += 1
    fatal.append(f"{what}: unbalanced"); return ""

def strings(text): return set(re.findall(r'"([^"]+)"', text))
def compare(what, server, copy):
    if server != copy:
        diffs.append(f"{what}: only on the server {sorted(server - copy)}; only in the importer {sorted(copy - server)}")

aura = read(LE / "src/GameServer.Gateway/Combat/AuraCatalog.cs")
curses = read(LE / "src/GameServer.Gateway/Combat/MonsterCurses.cs")
resv = read(LE / "Modules/Core/Game/Combat/Resources/Reservations.cs")
drops = read(LE / "src/GameServer.Gateway/Item/ItemDrops.cs")
items = read(LE / "src/GameServer.Gateway/Item/ItemCatalog.cs")
cats = read(WP / "src/Launcher.Core/Pob/PobCatalogs.cs")

# 1. aura families
rows = block(aura, r"Dictionary<string, ushort> BuffRows = new\(\)\s*\{", "AuraCatalog.BuffRows")
buff_keys = set(re.findall(r'\["(\w+)"\]\s*=', rows))
families = strings(block(cats, r"static readonly HashSet<string> Families = new\(StringComparer\.Ordinal\)\s*\{", "PobAuras.Families"))
compare("aura families (AuraCatalog.BuffRows minus the stance sources vs PobAuras.Families)", buff_keys - STANCES, families)

# 2. hexes: the non-mark curses without a Family (the Royale copies), among the aura families
cur = block(curses, r"IReadOnlyDictionary<string, Definition> All = new Dictionary<string, Definition>\s*\{", "CurseCatalog.All")
hexes = set()
for key, args in re.findall(r'\["(\w+)"\]\s*=\s*new\(([^)]*)\)', cur):
    parts = [p.strip() for p in args.split(",")]
    if "true" in parts or any(p.startswith("Family") for p in parts) or (len(parts) > 2 and parts[2].startswith('"')): continue
    hexes.add(key)
compare("hexes (CurseCatalog non-mark curses that are aura families vs PobAuras.Hexes)", hexes & buff_keys,
        strings(block(cats, r"static readonly HashSet<string> Hexes = new\(StringComparer\.Ordinal\)\s*\{", "PobAuras.Hexes")))

# 3. Blasphemy supports
m1 = re.search(r"IsBlasphemySupport\(string effect\)\s*=>\s*effect is([^;]+);", resv)
m2 = re.search(r"IsBlasphemySupport\(string\? effectId\)\s*=>\s*effectId is([^;]+);", cats)
if not (m1 and m2): fatal.append("IsBlasphemySupport: not found on one side")
else: compare("Blasphemy supports (Reservations.IsBlasphemySupport vs PobAuras.IsBlasphemySupport)", strings(m1.group(1)), strings(m2.group(1)))

# 4. Energy Blade stand-in: ItemCatalog.TransformedStandIn + ItemDrops.Droppable vs PobCatalogs.BlankStandIn
nd_s = strings(re.search(r"NotDropped = \[([^\]]*)\]", drops).group(1)) if re.search(r"NotDropped = \[([^\]]*)\]", drops) else set()
nd_c = strings(re.search(r"NeverDropped = \[([^\]]*)\]", cats).group(1)) if re.search(r"NeverDropped = \[([^\]]*)\]", cats) else set()
if not nd_s or not nd_c: fatal.append("NotDropped / NeverDropped list not found")
compare("never-dropped id fragments (ItemDrops.NotDropped vs PobCatalogs.NeverDropped)", nd_s, nd_c)
drop = re.search(r"public static bool Droppable\(ItemCatalog\.BaseType type\) =>(.*?);\s*\n\s*sealed record Pools", drops, re.S)
stand = re.search(r"public BaseType\? BlankStandIn\(.*?\n    \}\n", cats, re.S)
tsi = re.search(r"public BaseType\? TransformedStandIn\(BaseType type\) =>(.*?);", items, re.S)
if not (drop and stand and tsi): fatal.append("Droppable / BlankStandIn / TransformedStandIn: not found")
else:
    tags = lambda t: set(re.findall(r'Tags\.Contains\("(\w+)"\)', t))
    compare("tags of the drop rule (ItemDrops.Droppable vs BlankStandIn)", tags(drop.group(1)), tags(stand.group(0)))
    for what, pat in (("DropLevel >= 1", r"DropLevel\s*>=\s*1"), ("a name is required", r"Name\.Length\s*>\s*0|IsNullOrEmpty\(type\.Name\)"),
                      ("the atlas_base_type exception for 'Atlas'", r'n == "Atlas"'), ("the retired_items rule", r"retired|IsRetired")):
        s_has, c_has = bool(re.search(pat, drop.group(1))), bool(re.search(pat, stand.group(0)))
        if s_has != c_has: diffs.append(f"drop rule {what}: server {s_has}, importer {c_has}")
    # the stand-in choice: same class, fits the cells, lowest drop level, then row
    srv = tsi.group(1)
    for what, pat in (("same class", r"\.Class\s*==\s*(?:type|blade)\.Class"), ("width bound", r"\.Width\s*<=\s*(?:type|blade)\.Width"),
                      ("height bound", r"\.Height\s*<=\s*(?:type|blade)\.Height"),
                      ("order by drop level then row", r"OrderBy\(\w+ => \w+\.DropLevel\)\.ThenBy\(\w+ => \w+\.Row\)\.FirstOrDefault\(\)")):
        s_has, c_has = bool(re.search(pat, srv)), bool(re.search(pat, stand.group(0)))
        if not (s_has and c_has): diffs.append(f"stand-in rule {what}: server {s_has}, importer {c_has}")
    # server-only carve-out: DroppableNotForSaleBases (flasks, basic jewels) must hold no weapon id, or the importer must copy it
    lst = re.search(r"DroppableNotForSaleBases\s*=[^{]*\{(.*?)\};", drops, re.S)
    if "DroppableNotForSaleBases" in drop.group(1) and lst:
        ids = re.findall(r'"([^"]+)"', lst.group(1))
        other = [i for i in ids if "/Weapons/" in i]
        if other: diffs.append(f"server DroppableNotForSaleBases holds weapon ids the importer does not copy: {other[:5]}")
        else: print(f"note: ItemDrops.DroppableNotForSaleBases holds {len(ids)} flask/jewel ids, no weapon; irrelevant to a sword stand-in")

for f in fatal: print("PARSE ERROR:", f)
for d in diffs: print("DIFFERENCE:", d)
if not fatal and not diffs: print("contract check: OK (aura families, hexes, Blasphemy supports, stand-in rule match the LocalExile checkout)")
sys.exit(2 if fatal else 1 if diffs else 0)
