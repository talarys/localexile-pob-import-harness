import sys, json, os, glob
from pathlib import Path
H=Path(r"S:/PrivateServers/Path of Exile/importer-harness")
sys.path.insert(0,str(H/"tools-m4"))
os.environ["M4_SCRATCH"] = str(H / "scratch/m13-b00")  # any batch: Db() reads per batch below
import layer1, weapon_check
import layer2_fair as L
sup=L.PAR/"tests"/"parity"/"pob"/"support"
tot=0; bad=0
for d in sorted(glob.glob(str(H/"results/m13/b*"))):
    db=layer1.Db(H/"scratch"/("m13-"+Path(d).name))
    for r in json.load(open(d+"/import.json")):
        bid=Path(r["xml"]).stem
        w=json.load(open(Path(d)/"pob2"/f"{bid}.weapon.json"))
        rows=weapon_check.weapon_rows(w, layer1.saved_state(db,r["name"]), db)
        tot+=1
        m=[x for x in rows if x["status"]=="mismatch"]
        if m:
            bad+=1; print(bid,"; ".join(f'{x["key"]} {x["item"]} {x["pob"]}/{x["saved"]}' for x in m))
print(tot,bad)
