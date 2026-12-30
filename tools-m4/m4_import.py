"""m4: split results/m4/all.tsv into batches; per batch own scratch root (scratch-m4/bNN), import + layer 1.
  python -I tools-m4/m4_import.py --batch 3     (or --all-batches N parallel)"""
import argparse, os, subprocess, sys, concurrent.futures as cf
from pathlib import Path
HERE = Path(__file__).resolve().parent.parent
HARNESS = HERE / "src" / "bin" / "Release" / "net10.0" / "harness.exe"
SIZE, PER = 80, 20
def name(i): return "Hx" + chr(97 + i // 26) + chr(97 + i % 26)
def rows():
    return [l.split("\t") for l in (HERE / "results/m4/all.tsv").read_text(encoding="utf-8").splitlines() if l]
def nb(): return -(-len(rows()) // SIZE)
def run(b):
    tag = f"m4/b{b:02d}"; res = HERE / "results" / tag; res.mkdir(parents=True, exist_ok=True)
    scr = HERE / "scratch" / "m4" / f"b{b:02d}"
    part = rows()[b * SIZE:(b + 1) * SIZE]
    subprocess.run([sys.executable, "-I", str(HERE / "tools-m4/setup_scratch.py"), "--root", str(scr), "--accounts", str(1 + -(-len(part) // PER))], check=True, capture_output=True)
    (res / "batch.tsv").write_text("\n".join(f"{r[0]}\t{name(i)}\tparity{2 + i // PER}" for i, r in enumerate(part)) + "\n", encoding="utf-8")
    p = subprocess.run([str(HARNESS), "batch", "--root", str(scr), "--list", str(res / "batch.tsv"), "--out", str(res / "import.json")], capture_output=True, text=True)
    (res / "import.log").write_text(p.stderr, encoding="utf-8")
    env = {**os.environ, "M4_SCRATCH": str(scr)}
    p2 = subprocess.run([sys.executable, "-I", str(HERE / "tools-m4/layer1.py"), "--tag", tag], env=env, capture_output=True, text=True)
    (res / "layer1.log").write_text(p2.stdout + p2.stderr, encoding="utf-8")
    return b, p.returncode, p2.returncode
if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--batch", type=int); ap.add_argument("--par", type=int, default=0)
    a = ap.parse_args()
    if a.batch is not None: print(run(a.batch))
    else:
        with cf.ThreadPoolExecutor(a.par) as ex:
            for r in ex.map(run, range(nb())): print(r, flush=True)
