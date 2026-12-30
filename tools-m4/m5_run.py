"""m5: import + layer 1 + layer 2 --expect for a list of builds (rows in the results/m4/all.tsv format), new importer head.
  python -I tools-m4/m5_run.py --rows results/m5/slice.tsv --tag m5/slice
  python -I tools-m4/m5_run.py --sample 150 --seed 20261230 --tag m5/sample      (draws the rows from results/m4/all.tsv)"""
import argparse, os, random, subprocess, sys, time
from pathlib import Path
HERE = Path(__file__).resolve().parent.parent
HARNESS = HERE / "src" / "bin" / "Release" / "net10.0" / "harness.exe"
PER = 20
def name(i): return "Hx" + chr(97 + i // 26) + chr(97 + i % 26)
ap = argparse.ArgumentParser(); ap.add_argument("--rows"); ap.add_argument("--sample", type=int); ap.add_argument("--seed", type=int, default=1)
ap.add_argument("--tag", required=True); ap.add_argument("--skip-l2", action="store_true"); a = ap.parse_args()
res = HERE / "results" / a.tag; res.mkdir(parents=True, exist_ok=True)
# The importer's copies of server rules against the LocalExile checkout: a difference is a warning line, not a stop.
_cc = subprocess.run([sys.executable, "-I", str(HERE / "tools/contract_check.py")], capture_output=True, text=True)
(res / "contract.log").write_text(_cc.stdout + _cc.stderr, encoding="utf-8")
print("WARNING contract check differs from the LocalExile checkout (see contract.log):\n" + _cc.stdout if _cc.returncode else "contract check OK", flush=True)
if a.sample:
    allr = [l for l in (HERE / "results/m4/all.tsv").read_text(encoding="utf-8").splitlines() if l]
    rows = random.Random(a.seed).sample(allr, a.sample)
else:
    rows = [l for l in Path(a.rows).read_text(encoding="utf-8").splitlines() if l]
rows = [l.split("\t") for l in rows]
(res / "rows.tsv").write_text("\n".join("\t".join(r) for r in rows) + "\n", encoding="utf-8")
T0 = time.time(); _t = [T0]
def lap(what):
    now = time.time(); print(f"TIMING {what} {now - _t[0]:.1f}s", flush=True); _t[0] = now
scr = HERE / "scratch" / a.tag.replace("/", "-")
subprocess.run([sys.executable, "-I", str(HERE / "tools-m4/setup_scratch.py"), "--root", str(scr), "--accounts", str(1 + -(-len(rows) // PER))], check=True, capture_output=True)
lap("scratch-setup")
(res / "batch.tsv").write_text("\n".join(f"{r[0]}\t{name(i)}\tparity{2 + i // PER}" for i, r in enumerate(rows)) + "\n", encoding="utf-8")
p = subprocess.run([str(HARNESS), "batch", "--root", str(scr), "--list", str(res / "batch.tsv"), "--out", str(res / "import.json")], capture_output=True, text=True)
(res / "import.log").write_text(p.stderr, encoding="utf-8")
lap("importer")
env = {**os.environ, "M4_SCRATCH": str(scr)}
p2 = subprocess.run([sys.executable, "-I", str(HERE / "tools-m4/layer1.py"), "--tag", a.tag], env=env, capture_output=True, text=True)
(res / "layer1.log").write_text(p2.stdout + p2.stderr, encoding="utf-8")
lap("layer1")
print("import", p.returncode, "layer1", p2.returncode, flush=True)
if not a.skip_l2:
    p3 = subprocess.run([sys.executable, "-I", str(HERE / "tools-m4/layer2.py"), "--tag", a.tag, "--expect"], env=env, capture_output=True, text=True)
    (res / "layer2.log").write_text(p3.stdout + p3.stderr, encoding="utf-8")
    lap("layer2")
    print("layer2", p3.returncode, flush=True)
    # r4: the weapon check as its own step (PoB's weapon numbers against the saved items), numbers from this run
    p4 = subprocess.run([sys.executable, "-I", str(HERE / "tools-m4/weapon_step.py"), "--tag", a.tag], env=env, capture_output=True, text=True)
    (res / "weapon.step.log").write_text(p4.stdout + p4.stderr, encoding="utf-8")
    lap("weapon")
    print("weapon", p4.returncode, p4.stdout.strip(), flush=True)
