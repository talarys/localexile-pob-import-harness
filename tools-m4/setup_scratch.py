"""Builds the scratch repo root for the importer harness (never touches LocalExile/data or user characters).

  python -I tools/setup_scratch.py [--root scratch] [--accounts 4]

Copies (SQLite backup, so WAL comes along) client.db and world.db from the parity worktree's test data, and its
characters.base.db as the empty characters.db; auth.db from the parity worktree plus extra accounts parity2..N (an
account holds at most 24 characters). The password file is never read.
"""
import argparse, shutil, sqlite3, uuid
from pathlib import Path
import os as _os_root
POE_ROOT = Path(_os_root.environ.get("POE_ROOT") or Path(__file__).resolve().parents[2])  # folder holding LocalExile/, Waypoint/, corpus-public/

SRC = POE_ROOT / "LocalExile" / ".claude" / "worktrees" / "parity" / "data"
HERE = Path(__file__).resolve().parent.parent

def backup(src, dst):
    with sqlite3.connect(f"file:{src.as_posix()}?mode=ro", uri=True) as s, sqlite3.connect(dst) as d:
        s.backup(d)
    d.close()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(HERE / "scratch"))
    ap.add_argument("--accounts", type=int, default=4)
    a = ap.parse_args()
    root = Path(a.root); data = root / "data"
    if data.exists():
        shutil.rmtree(data)
    data.mkdir(parents=True)
    for name in ("client.db", "world.db", "auth.db"):
        backup(SRC / name, data / name)
    backup(SRC / "characters.base.db", data / "characters.db")
    with sqlite3.connect(data / "auth.db") as c:
        base = c.execute("SELECT id, name, account FROM accounts WHERE name='parity' COLLATE NOCASE").fetchone()
        assert base, "parity account missing in source auth.db"
        for i in range(2, a.accounts + 1):
            c.execute("INSERT INTO accounts (id,name,account) VALUES (?,?,?)", (str(uuid.uuid4()), f"parity{i}", base[2]))
    c.close()
    with sqlite3.connect(data / "characters.db") as c:
        n = c.execute("SELECT count(*) FROM account_characters").fetchone()[0]
    print(f"scratch root {root}: client/world/auth/characters copied; characters in base db: {n}")

if __name__ == "__main__":
    main()
