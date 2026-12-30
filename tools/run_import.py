"""Layer 0: scratch root + one-process batch import of the slice. Writes results/<tag>/{batch.tsv,import.json,characters.json}."""
import argparse, subprocess, sys, shutil
from pathlib import Path
import os as _os_root
POE_ROOT = Path(_os_root.environ.get("POE_ROOT") or Path(__file__).resolve().parents[2])  # folder holding LocalExile/, Waypoint/, corpus-public/
HERE = Path(__file__).resolve().parent.parent
CORPUS = POE_ROOT / "corpus-public" / "poe1"
HARNESS = HERE / "src" / "bin" / "Release" / "net10.0" / "harness.exe"

def char_name(i):  # Hxaa, Hxab ...: letters only, 4 chars
    return "Hx" + chr(97 + i // 26) + chr(97 + i % 26)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--slice", default=str(HERE / "slice-m1.txt"))
    ap.add_argument("--tag", default="m1")
    ap.add_argument("--per-account", type=int, default=15)
    a = ap.parse_args()
    out = HERE / "results" / a.tag; out.mkdir(parents=True, exist_ok=True)
    rows = [l.split("\t") for l in Path(a.slice).read_text(encoding="utf-8").splitlines() if l and not l.startswith("#")]
    naccts = -(-len(rows) // a.per_account)
    subprocess.run([sys.executable, "-I", str(HERE / "tools" / "setup_scratch.py"), "--accounts", str(max(naccts + 1, 2))], check=True)
    lines = []
    for i, r in enumerate(rows):
        acct = "parity" if i // a.per_account == 0 and False else f"parity{2 + i // a.per_account}"
        lines.append(f"{CORPUS / r[0]}\t{char_name(i)}\t{acct}")
    (out / "batch.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    subprocess.run([str(HARNESS), "batch", "--root", str(HERE / "scratch"), "--list", str(out / "batch.tsv"),
                    "--out", str(out / "import.json")], check=True)

if __name__ == "__main__":
    main()
