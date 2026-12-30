"""Picks the milestone-1 slice from corpus-public/poe1 (3_29 trees only) -> slice-m1.txt.
Per source snapshot: one build per ascendancy (round robin), preferring usable builds, level >= 90, full gear, and a
different main skill each time; minion builds are taken when the ascendancy has one in a later pass."""
import json, random, re, sys
from pathlib import Path
import os as _os_root
POE_ROOT = Path(_os_root.environ.get("POE_ROOT") or Path(__file__).resolve().parents[2])  # folder holding LocalExile/, Waypoint/, corpus-public/
CORPUS = POE_ROOT / "corpus-public" / "poe1"
OUT = Path(__file__).resolve().parent.parent / "slice-m1.txt"
SOURCES = [("allflame/2026-09-27", 20), ("covens/day-1", 20)]
rnd = random.Random(329)
lines = []
for src, want in SOURCES:
    idx = json.loads((CORPUS / src / "index.json").read_text(encoding="utf-8"))
    pool = []
    for b in idx["builds"]:
        if b.get("flags") or b.get("duplicateOf") or b.get("nearDuplicateOf"): continue
        if b.get("gear") != "full" or b["level"] < 90 or (b["stats"].get("Life") or 0) <= 1 and not (b["stats"].get("EnergyShield") or 0) > 1000: continue
        x = CORPUS / src / "builds" / f"{b['id']}.xml"
        if not x.exists(): continue
        head = x.read_text(encoding="utf-8")
        if 'treeVersion="3_29' not in head: continue
        pool.append(b)
    by = {}
    for b in pool: by.setdefault(b["ascendancy"] or b["className"], []).append(b)
    for v in by.values(): rnd.shuffle(v)
    picked, skills = [], set()
    while len(picked) < want and any(by.values()):
        for asc in sorted(by):
            if len(picked) >= want: break
            cand = by[asc]
            if not cand: continue
            cand.sort(key=lambda b: (b["mainSkill"] in skills, ))
            b = cand.pop(0); skills.add(b["mainSkill"]); picked.append(b)
    for b in picked:
        lines.append(f"{src}/builds/{b['id']}.xml\t{b['id']}\t{b['className']}\t{b['ascendancy']}\t{b['level']}\t{b['mainSkill']}\t{'minion' if b['minion'] else ''}")
OUT.write_text("# path (rel to corpus-public/poe1)\tid\tclass\tascendancy\tlevel\tmainSkill\tkind\n" + "\n".join(lines) + "\n", encoding="utf-8")
print(len(lines), "builds ->", OUT)
