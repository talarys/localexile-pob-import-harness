"""Milestone 2 bisection: variants of corpus builds (pieces removed), each imported by Waypoint's importer into a scratch
root of its own (scratch-m2), measured by the server (`character-stats`, area 1_1_2) and by headless PoB (PobHeadless,
evryBuild-app 3.29) on the very same variant XML. Every variant is neutral: no gems (no auras, no reservation, no gem
stats) and an empty PoB config (no charges, flasks, buffs, conditions), so both sides start from the same assumptions.

  python -I tools/bisect.py --tag m2 --set coarse            # all slice builds: full-nogems, tree-only, no-jewels
  python -I tools/bisect.py --tag m2 --set loo --builds a,b  # leave-one-item-out on the named builds
Writes results/<tag>/variants/<build>/<variant>.xml, .../pob/<build>.<variant>.json, results/<tag>/bisect-<set>.json.
"""
import argparse, concurrent.futures as cf, json, math, os, subprocess, sys, xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
ROOT = HERE.parent
CORPUS = ROOT / "corpus-public" / "poe1"
PAR = ROOT / "LocalExile" / ".claude" / "worktrees" / "parity"
GATEWAY = PAR / "src" / "GameServer.Gateway" / "bin" / "Debug" / "net10.0" / "GameServer.Gateway.exe"
# the parity worktree's PobHeadless.exe is older than its LuaHost.cs (no EB_Inflate: every timeless jewel build fails in
# PoB's Init); tools/PobHeadless is a copy of that source built here
POBEXE = HERE / "tools" / "PobHeadless" / "bin" / "Release" / "net10.0" / "PobHeadless.exe"
POBDIR = ROOT / "evryBuild-app"
HARNESS = HERE / "src" / "bin" / "Release" / "net10.0" / "harness.exe"
SCRATCH = HERE / "scratch" / "m2"
KEYS = ["Str", "Dex", "Int", "Life", "Mana", "EnergyShield", "FireResist", "ColdResist", "LightningResist", "ChaosResist",
        "Armour", "Evasion", "BlockChance", "SpellBlockChance", "SpellSuppressionChance", "LifeRegenRecovery",
        "ManaRegenRecovery"]
sys.path.insert(0, str(PAR / "tests" / "parity"))
import compare  # noqa: E402
MAPPING = json.loads((PAR / "tests" / "parity" / "mapping.json").read_text(encoding="utf-8"))


def neutral(root):
    """No gems, empty config (the ConfigSet stays: dump.lua injects the enemy into it)."""
    for ss in root.iter("SkillSet"):
        for s in list(ss):
            ss.remove(s)
    for cs in root.iter("ConfigSet"):
        for c in list(cs):
            # bandit and pantheon are character choices (PoB keeps them in the config; the importer reads Build's)
            if c.tag == "Input" and c.get("name") in ("bandit", "pantheonMajorGod", "pantheonMinorGod"):
                continue
            cs.remove(c)
        # the server applies Kitava's penalty only from quest flags, which the importer does not write (cause C1, measured
        # apart): PoB's default is Act 10 (-60), so the neutral variant takes it out to see what else differs
        ET.SubElement(cs, "Input", {"name": "resistancePenalty", "number": "0"})
        # the offline server character stands at full pools (Revenge of the Hunted etc. count there); PoB's default is not
        for cond in ("conditionFullLife", "conditionFullMana", "conditionFullEnergyShield"):
            ET.SubElement(cs, "Input", {"name": cond, "boolean": "true"})
    # flasks: PoB applies every flask whose slot is active="true" (the corpus has them all on); the saved character has
    # none running, so the neutral variant turns them off (cause: PoB assumption, measured apart)
    for sl in root.iter("Slot"):
        if sl.get("name", "").startswith("Flask"):
            sl.set("active", "false")
    b = root.find("Build")
    for ps in b.findall("PlayerStat"):
        b.remove(ps)
    return root


def active(root):
    items = root.find("Items")
    sets = items.findall("ItemSet")
    sel = items.get("activeItemSet")
    iset = next((s for s in sets if s.get("id") == sel), sets[0] if sets else items)
    tree = root.find("Tree")
    specs = tree.findall("Spec")
    spec = specs[int(tree.get("activeSpec", "1")) - 1]
    return iset, spec


def slot_items(root):
    iset, spec = active(root)
    out = [(s.get("name"), s.get("itemId")) for s in iset.findall("Slot") if s.get("itemId", "0") != "0"
           and "Swap" not in s.get("name") and "Abyssal" not in s.get("name")]
    sockets = spec.find("Sockets")
    jew = [("Jewel " + s.get("nodeId"), s.get("itemId")) for s in (sockets.findall("Socket") if sockets is not None else [])
           if s.get("itemId", "0") != "0"]
    return out, jew


def item_text(root, iid):
    for it in root.find("Items").findall("Item"):
        if it.get("id") == iid:
            return "".join(it.itertext()).strip()
    return ""


def drop_slot(root, name):
    iset, spec = active(root)
    for s in iset.findall("Slot"):
        if s.get("name") == name or s.get("name", "").startswith(name + " Abyssal"):
            s.set("itemId", "0")


KEEP = ("Impossible Escape", "Thread of Hope", "Intuitive Leap", "Unnatural Instinct", "Inspired Learning")


def drop_jewel(root, node, keep_connectors=True):
    """Removes a tree jewel; a cluster jewel also takes its expansion nodes (graph ids >= 65536) off the tree. Jewels that
    allow unconnected allocation stay unless asked (without them the server rejects the tree)."""
    iset, spec = active(root)
    if keep_connectors:
        for s in spec.find("Sockets").findall("Socket"):
            if s.get("nodeId") == node and any(k in item_text(root, s.get("itemId")) for k in KEEP):
                return
    sockets = spec.find("Sockets")
    iid = None
    for s in sockets.findall("Socket"):
        if s.get("nodeId") == node:
            iid = s.get("itemId"); s.set("itemId", "0")
    if iid and "Cluster Jewel" in item_text(root, iid):
        drop_cluster_nodes(root)


def drop_cluster_nodes(root):
    """All cluster nodes go (sub-sockets included), simplest consistent cut; used only when a cluster jewel is removed."""
    iset, spec = active(root)
    nodes = [n for n in spec.get("nodes", "").split(",") if n and int(n) < 65536]
    spec.set("nodes", ",".join(nodes))
    sockets = spec.find("Sockets")
    for s in sockets.findall("Socket"):
        if int(s.get("nodeId")) >= 65536:
            s.set("itemId", "0")


def is_cluster(root, iid):
    return "Cluster Jewel" in item_text(root, iid)


def variants_for(xml, kind):
    base = ET.parse(xml).getroot()
    neutral(base)
    slots, jewels = slot_items(base)
    out = {}
    def mk(name, f):
        r = ET.fromstring(ET.tostring(base)); f(r); out[name] = r
    if kind == "coarse":
        mk("full", lambda r: None)
        def tree_only(r):
            for n, _ in slots: drop_slot(r, n)
            for n, _ in jewels: drop_jewel(r, n.split()[1])
            drop_cluster_nodes(r)
        mk("tree", tree_only)
        def nojewels(r):
            for n, _ in jewels: drop_jewel(r, n.split()[1])
            drop_cluster_nodes(r)
        mk("nojewels", nojewels)
    elif kind == "loo":
        mk("full", lambda r: None)
        for n, iid in slots:
            mk("no_" + n.replace(" ", ""), lambda r, n=n: drop_slot(r, n))
        for n, iid in jewels:
            if int(n.split()[1]) >= 65536: continue
            mk("no_" + n.replace(" ", ""), lambda r, n=n: drop_jewel(r, n.split()[1]))
    return out


def char_name(i):
    a = "abcdefghijklmnopqrstuvwxyz"
    return "Mx" + a[i // 676 % 26] + a[i // 26 % 26] + a[i % 26]


def pob_calc(xml, out):
    if out.exists() and out.stat().st_mtime > xml.stat().st_mtime:
        return json.loads(out.read_text(encoding="utf-8"))
    p = subprocess.run([str(POBEXE), "--pob", str(POBDIR), "--build", str(xml), "--out", str(out),
                        "--scripts", str(HERE / "tools" / "pob"), "--support", str(PAR / "tests" / "parity" / "pob" / "support")],
                       capture_output=True, text=True, timeout=600)
    if p.returncode != 0 or not out.exists():
        return {"error": (p.stderr or p.stdout)[-400:]}
    return json.loads(out.read_text(encoding="utf-8"))


def server_value(key, dump):
    rows = compare.compare_build({key: 0}, dump, MAPPING)
    return rows[0]["server"] if rows else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="m2")
    ap.add_argument("--set", default="coarse")
    ap.add_argument("--builds", default="")
    a = ap.parse_args()
    res = HERE / "results" / a.tag; (res / "pob").mkdir(parents=True, exist_ok=True)
    rows = [l.split("\t") for l in (HERE / "slice-m1.txt").read_text(encoding="utf-8").splitlines() if l and not l.startswith("#")]
    want = set(filter(None, a.builds.split(",")))
    jobs = []  # (build, variant, xml path)
    for r in rows:
        bid = r[1]
        if want and bid not in want: continue
        vd = res / "variants" / bid; vd.mkdir(parents=True, exist_ok=True)
        for vname, vroot in variants_for(CORPUS / r[0], a.set).items():
            p = vd / f"{vname}.xml"
            p.write_bytes(ET.tostring(vroot, encoding="utf-8", xml_declaration=True))
            jobs.append((bid, vname, p))
    print(len(jobs), "variants", flush=True)
    # import: own scratch root, one account per 20 characters
    nacct = -(-len(jobs) // 20) + 1
    subprocess.run([sys.executable, "-I", str(HERE / "tools" / "setup_scratch.py"), "--root", str(SCRATCH), "--accounts", str(nacct)], check=True)
    lines, names = [], {}
    for i, (bid, v, p) in enumerate(jobs):
        n = char_name(i); names[(bid, v)] = n
        lines.append(f"{p}\t{n}\tparity{2 + i // 20}")
    (res / f"batch-{a.set}.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    subprocess.run([str(HARNESS), "batch", "--root", str(SCRATCH), "--list", str(res / f"batch-{a.set}.tsv"),
                    "--out", str(res / f"import-{a.set}.json")], check=True, capture_output=True)
    imp = {r["name"]: r for r in json.loads((res / f"import-{a.set}.json").read_text(encoding="utf-8"))}
    ok = [n for n, r in imp.items() if r.get("applied") and r["applied"]["Ok"]]
    env = {**os.environ, "Game_CHARACTERS_DB": str(SCRATCH / "data" / "characters.db"), "Game_AUTH_DB": str(SCRATCH / "data" / "auth.db")}
    dumps, gw_errors = {}, {}
    for i in range(0, len(ok), 14):
        grp = ok[i:i + 14]
        p = subprocess.run([str(GATEWAY), "character-stats", "--area", "1_1_2", *grp], cwd=PAR, env=env, capture_output=True, text=True, timeout=1800)
        for line in p.stdout.splitlines():
            if line.startswith("{"):
                d = json.loads(line); dumps[d["character"]] = d
        if p.returncode:  # one bad character aborts the call: redo the rest one by one
            for n in grp:
                if n in dumps: continue
                q = subprocess.run([str(GATEWAY), "character-stats", "--area", "1_1_2", n], cwd=PAR, env=env, capture_output=True, text=True, timeout=600)
                for line in q.stdout.splitlines():
                    if line.startswith("{"):
                        d = json.loads(line); dumps[d["character"]] = d
                if q.returncode:
                    err = [l for l in q.stderr.splitlines() if "xception" in l]
                    gw_errors[n] = (err or q.stderr.splitlines()[-1:] or [""])[0][:300]
    with cf.ThreadPoolExecutor(6) as ex:
        pobs = dict(zip([(b, v) for b, v, _ in jobs], ex.map(lambda j: pob_calc(j[2], res / "pob" / f"{j[0]}.{j[1]}.json"), jobs)))
    out = {}
    for bid, v, p in jobs:
        n = names[(bid, v)]; d = dumps.get(n); pb = pobs[(bid, v)]
        row = {"name": n, "warnings": imp.get(n, {}).get("warnings", []), "applied": bool(d), "gateway_error": gw_errors.get(n), "pob_error": pb.get("error")}
        if d and "phase1" in pb:
            row["stats"] = {k: [pb["phase1"].get(k), server_value(k, d)] for k in KEYS}
            row["server_raw"] = {s["name"]: s["value"] for s in d["stats"]}
            row["level"] = d.get("level")
        out.setdefault(bid, {})[v] = row
    (res / f"bisect-{a.set}.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    for bid, vs in out.items():
        for v, row in vs.items():
            if "stats" not in row: print(bid, v, "NO DATA", row.get("gateway_error"), (row.get("pob_error") or "")[:200]); continue
            bad = [f"{k}:{pv}/{sv}" for k, (pv, sv) in row["stats"].items()
                   if pv is not None and sv is not None and not math.isclose(pv, sv, rel_tol=0.01, abs_tol=0.5)]
            print(bid, v, "; ".join(bad) or "match")


if __name__ == "__main__":
    main()
