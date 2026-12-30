"""Caching drop-in for PobHeadless.exe (same arguments, same --out file, same stdout/stderr/exit code).

Usage (as the harness calls it):  pobcached.cmd --pob D --build X.xml --out O --scripts D --support D   (env EB_* as for PobHeadless)
Own options (first argument only):  --no-cache <args...>   run the real exe, do not read or write the cache
                                    cache-clear            delete every cached entry
                                    cache-stats            entry count and size
Env: POBCACHE=off (same as --no-cache), POBEXE_REAL=<path of the real PobHeadless.exe>.

Key = SHA-256 of: CACHE_VERSION, the build XML bytes, the real exe + its dll (size, mtime), every file of --scripts and
--support (path, size, mtime), the --pob tree (path, size, mtime; Builds/ and Settings.xml excluded and Data/TimelessJewelData size-only: PoB rewrites them),
all EB_* env vars, and the remaining arguments (--out and the paths excluded). Only exit-code-0 runs that produced
the --out file are stored (a failure or timeout is always re-run). Writes are temp file + atomic rename.
"""
import hashlib, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path

CACHE_VERSION = "1"  # bump to invalidate everything
HERE = Path(__file__).resolve().parent.parent
CACHE = HERE / "cache" / "pob"
DEFAULT_EXE = HERE.parent / "LocalExile" / ".claude" / "worktrees" / "parity" / "tests" / "parity" / "PobHeadless" / "bin" / "Release" / "net10.0" / "PobHeadless.exe"
PATH_OPTS = {"pob", "build", "out", "scripts", "support"}


def tree_fp(h, root, skip=()):
    root = Path(root)
    if root.is_file():
        st = root.stat(); h.update(f"{root.name}|{st.st_size}|{st.st_mtime_ns}\n".encode()); return
    for dp, dns, fns in os.walk(root):
        dns[:] = sorted(d for d in dns if not (Path(dp) == root and d in skip))
        for fn in sorted(fns):
            if Path(dp) == root and fn in skip: continue
            p = Path(dp) / fn
            st = p.stat()
            rel = p.relative_to(root).as_posix()
            # PoB rewrites Data/TimelessJewelData/*.bin on every run (same size): size only there
            mt = 0 if rel.startswith("Data/TimelessJewelData/") else st.st_mtime_ns
            h.update(f"{rel}|{st.st_size}|{mt}\n".encode())


def parse(args):
    opts, extra = {}, []
    for i in range(0, len(args), 2):
        if args[i].startswith("--") and args[i][2:] in PATH_OPTS and i + 1 < len(args):
            opts[args[i][2:]] = args[i + 1]
        else:
            extra += args[i:i + 2]
    return opts, extra


def key_of(exe, opts, extra):
    h = hashlib.sha256(); parts = {}
    def mark(name):  # per-section digest, stored in the entry's metadata to debug unexpected misses
        parts[name] = h.copy().hexdigest()[:10]
    h.update(f"v{CACHE_VERSION}\n".encode())
    h.update(Path(opts["build"]).read_bytes()); mark("xml"); h.update(b"\n--exe\n")
    exe = Path(exe)
    for f in sorted(exe.parent.glob("PobHeadless.*")):
        if f.suffix in (".exe", ".dll", ".json"):
            st = f.stat(); h.update(f"{f.name}|{st.st_size}|{st.st_mtime_ns}\n".encode())
    mark("exe")
    for k in ("scripts", "support"):
        h.update(f"\n--{k}\n".encode()); tree_fp(h, opts[k]); mark(k)
    h.update(b"\n--pob\n"); tree_fp(h, opts["pob"], skip=("Builds", "Settings.xml")); mark("pob")
    h.update(b"\n--env\n")
    for k in sorted(os.environ):
        if k.startswith("EB_"): h.update(f"{k}={os.environ[k]}\n".encode())
    h.update(b"\n--args\n"); h.update("\0".join(extra).encode())
    mark("env+args")
    return h.hexdigest(), parts


def atomic_write(path, data):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".tmp")
    with os.fdopen(fd, "wb") as f: f.write(data)
    os.replace(tmp, path)


def main():
    argv = sys.argv[1:]
    if argv and argv[0] == "cache-clear":
        n = 0
        for f in CACHE.glob("*"):
            f.unlink(missing_ok=True); n += 1
        print(f"cleared {n} files from {CACHE}"); return 0
    if argv and argv[0] == "cache-stats":
        fs = list(CACHE.glob("*.json"))
        print(f"{len(fs)} entries, {sum(f.stat().st_size for f in CACHE.glob('*')) / 1e6:.1f} MB in {CACHE}"); return 0
    nocache = os.environ.get("POBCACHE", "").lower() == "off"
    if argv and argv[0] == "--no-cache":
        nocache, argv = True, argv[1:]
    exe = os.environ.get("POBEXE_REAL", str(DEFAULT_EXE))
    opts, extra = parse(argv)
    need = {"pob", "build", "out", "scripts", "support"}
    if nocache or not need <= opts.keys():  # unknown call shape: just pass through
        return subprocess.call([exe, *argv])
    CACHE.mkdir(parents=True, exist_ok=True)
    key, parts = key_of(exe, opts, extra)
    meta_p, out_p = CACHE / f"{key}.json", CACHE / f"{key}.out"
    if meta_p.exists() and out_p.exists():
        m = json.loads(meta_p.read_text(encoding="utf-8"))
        out = Path(opts["out"]); out.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=out.parent, prefix=out.name + ".tmp"); os.close(fd)
        shutil.copyfile(out_p, tmp); os.replace(tmp, out)
        sys.stdout.write(m["stdout"]); sys.stderr.write(m["stderr"])
        return m["rc"]
    out = Path(opts["out"])
    out.unlink(missing_ok=True)
    p = subprocess.run([exe, *argv], capture_output=True, text=True)
    sys.stdout.write(p.stdout); sys.stderr.write(p.stderr)
    if p.returncode == 0 and out.exists():
        atomic_write(out_p, out.read_bytes())
        atomic_write(meta_p, json.dumps({"rc": 0, "stdout": p.stdout, "stderr": p.stderr, "args": extra, "parts": parts, "build": opts["build"]}).encode())
    return p.returncode


if __name__ == "__main__":
    sys.exit(main())
