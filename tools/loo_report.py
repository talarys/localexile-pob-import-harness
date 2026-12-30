"""Leave-one-out contributions: for each removed piece, what it adds in PoB vs on the server (full minus without it).
  python -I tools/loo_report.py --tag m2 [--min 3]"""
import argparse, json
from pathlib import Path
HERE = Path(__file__).resolve().parent.parent
ap = argparse.ArgumentParser(); ap.add_argument("--tag", default="m2"); ap.add_argument("--min", type=float, default=3); a = ap.parse_args()
d = json.loads((HERE / "results" / a.tag / "bisect-loo.json").read_text(encoding="utf-8"))
for bid, vs in d.items():
    full = vs["full"].get("stats")
    if not full: print(bid, "no full"); continue
    print(f"== {bid}  full: " + "; ".join(f"{k} {p}/{s}" for k, (p, s) in full.items() if p is not None and s is not None and abs(p - s) > max(0.5, 0.01 * abs(p))))
    for v, row in vs.items():
        if v == "full": continue
        st = row.get("stats")
        if not st: print("  ", v, "NO DATA", row.get("gateway_error")); continue
        out = []
        for k, (p, s) in st.items():
            fp, fs = full[k]
            if None in (p, s, fp, fs): continue
            dp, ds = fp - p, fs - s
            if abs(dp - ds) > max(a.min, 0.02 * max(abs(dp), abs(ds))):
                out.append(f"{k} pob+{dp:g} srv+{ds:g}")
        if out: print(f"   {v:22s} " + "; ".join(out))
