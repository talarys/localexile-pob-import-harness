"""Derive known_wording.json from a layer-1 run: the places where PoB's text and the client's stat descriptions say the same thing in
different words, or the client's description table lacks a stat.  An entry is only written when the evidence is unambiguous: in one
item exactly one exported line and exactly one saved modifier line carry the same numbers and neither is explained otherwise.
The file is plain data kept in the repository; each entry names the item and build it was read from, and accounting.py uses it on
every run, so a wrong entry shows as a mismatch elsewhere.

  python -I tools-m4/learn_wording.py results/m15t/b*/layer1.json
"""
import glob, json, re, sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent


def nums_of(line):
    body = re.sub(r"\{[^}]*\}", "", line)
    return tuple(sorted(abs(float(x)) for x in re.findall(r"\d+(?:\.\d+)?", body)))


def similar(a, b):
    """Only a rewording is learned: nearly the same words.  Lines that name a gem ("supported by level #") are never learned: two
    different names there are two different gems, a difference to look at."""
    if "supported by level" in a or "supported by level" in b:
        return False
    ta, tb = set(a.split()), set(b.split())
    common = len(ta & tb)
    return common >= 0.8 * min(len(ta), len(tb)) and len(ta ^ tb) <= 5


def main(paths):
    items = defaultdict(lambda: {"lost": [], "unexplained": []})
    for p in paths:
        for bid, b in json.load(open(p, encoding="utf-8")).items():
            for d in b["diffs"]:
                if d["category"] in ("acct-lost", "acct-unexplained"):
                    items[(bid, d["what"])][d["category"][5:]].append(d["detail"])
    wording, stat, evidence = {}, {}, []
    for (bid, what), g in items.items():
        lost, unex = g["lost"], g["unexplained"]
        for u in unex:
            key = u["template"]
            n = tuple(sorted(abs(x) for x in u["numbers"]))
            cl = [l for l in lost if nums_of(l["line"]) == n]
            cu = [x for x in unex if tuple(sorted(abs(v) for v in x["numbers"])) == n]
            if len(cl) != 1 or len(cu) != 1 or not n and (len(lost) != 1 or len(unex) != 1):
                continue
            a = cl[0]["template"]
            if key.startswith("?stat:"):
                s = key[6:]
                if stat.get(s, a) != a:
                    stat[s] = None  # two readings: leave it flagged
                else:
                    stat[s] = a
                    evidence.append({"stat": s, "template": a, "build": bid, "item": what})
            elif a != key and similar(a, key):
                if wording.get(a, key) != key:
                    wording[a] = None
                else:
                    wording[a] = key
                    evidence.append({"exported": a, "client": key, "build": bid, "item": what})
    out = {"wording": {k: v for k, v in wording.items() if v}, "stat": {k: v for k, v in stat.items() if v}, "evidence": evidence}
    (HERE / "known_wording.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print(len(out["wording"]), "wording,", len(out["stat"]), "stat entries from", len(evidence), "observations")


if __name__ == "__main__":
    main([p for a in sys.argv[1:] for p in glob.glob(a)])
