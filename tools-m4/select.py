"""m4: select all poe1 corpus builds whose active spec tree version is 3_29*; write results/m4/all.tsv + unsupported.json."""
import json, glob, collections, xml.etree.ElementTree as ET
from pathlib import Path
import os as _os_root
POE_ROOT = Path(_os_root.environ.get("POE_ROOT") or Path(__file__).resolve().parents[2])  # folder holding LocalExile/, Waypoint/, corpus-public/
C = POE_ROOT / "corpus-public" / "poe1"; OUT = Path(__file__).resolve().parent.parent / "results" / "m4"
sel, uns = [], collections.Counter(); unsl = collections.defaultdict(list); snapc = collections.Counter()
for idx in sorted(C.glob("*/*/index.json")):
    snap = idx.parent.relative_to(C).as_posix()
    d = json.loads(idx.read_text(encoding="utf-8"))
    for b in d["builds"]:
        x = idx.parent / "builds" / f"{b['id']}.xml"
        root = ET.parse(x).getroot(); t = root.find("Tree"); sp = t.findall("Spec")[int(t.get("activeSpec", "1")) - 1]
        v = sp.get("treeVersion") or ""
        snapc[(snap, v)] += 1
        if v.startswith("3_29") or v.startswith("3.29"):
            sel.append((str(x), b["id"], b["className"], b["ascendancy"] or b["className"], b["level"], b["mainSkill"], "minion" if b["minion"] else "", snap))
        else:
            uns[v] += 1; unsl[v].append(b["id"])
sel.sort(key=lambda r: r[1])
(OUT / "all.tsv").write_text("\n".join("\t".join(map(str, r)) for r in sel) + "\n", encoding="utf-8")
(OUT / "unsupported.json").write_text(json.dumps({"byVersion": uns, "bySnapshot": {f"{k[0]}|{k[1]}": v for k, v in snapc.items()}}, indent=1))
print(len(sel), dict(uns), dict(snapc))
