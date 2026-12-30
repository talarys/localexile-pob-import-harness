"""Which saved aura the server restores: one aura at a time on a copy of the m1 scratch DB (milestone 2 diagnosis).
  python -I tools/aura_single.py Hxac:Vulnerability,HeraldOfPurity ..."""
import json, os, sqlite3, subprocess, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent.parent
PAR = HERE.parent / "LocalExile" / ".claude" / "worktrees" / "parity"
GATEWAY = PAR / "src" / "GameServer.Gateway" / "bin" / "Debug" / "net10.0" / "GameServer.Gateway.exe"
db = HERE / "scratch" / "characters.single.db"
env = {**os.environ, "Game_CHARACTERS_DB": str(db), "Game_AUTH_DB": str(HERE / "scratch" / "data" / "auth.db")}
for arg in sys.argv[1:]:
    name, auras = arg.split(":")
    for a in [None] + auras.split(","):
        with sqlite3.connect(f"file:{(HERE / 'scratch' / 'data' / 'characters.db').as_posix()}?mode=ro", uri=True) as s, sqlite3.connect(db) as d:
            s.backup(d)
            d.execute("UPDATE character_saves SET active_auras=? WHERE name=? AND deleted_utc IS NULL", (json.dumps([a] if a else []), name))
        d.close()
        p = subprocess.run([str(GATEWAY), "character-stats", "--area", "1_1_2", name], cwd=PAR, env=env, capture_output=True, text=True, timeout=600)
        x = next(json.loads(l) for l in p.stdout.splitlines() if l.startswith("{"))
        print(name, a, x["derived"])
