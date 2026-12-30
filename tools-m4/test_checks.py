"""Tests of the harness's own checks (python -I -m unittest discover -s tools-m4 -p "test_*.py"): the layer 2 weapon check's pairing
of equal bases and its named relabel (the stat accounting has its own tests, test_accounting.py). Synthetic data only."""
import sqlite3, sys, unittest
from collections import Counter
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import layer1, weapon_check


class FakeDb:
    def __init__(self, names, base=None):
        self.n = names
        self.k = sqlite3.connect(":memory:")
        self.k.executescript("CREATE TABLE BaseItemTypes(_row INTEGER, Name TEXT);"
                             "CREATE TABLE WeaponTypes(BaseItemTypesKey INTEGER, Critical INT, Speed INT, DamageMin INT, DamageMax INT);")
        for i, (name, crit, speed, lo, hi) in enumerate(base or []):
            self.k.execute("INSERT INTO BaseItemTypes VALUES(?,?)", (i, name))
            self.k.execute("INSERT INTO WeaponTypes VALUES(?,?,?,?,?)", (i, crit, speed, lo, hi))

    def stat_names(self, mod_id):
        return self.n[mod_id]


class WeaponPairing(unittest.TestCase):
    BASE = [("Void Fangs", 700, 625, 22, 41)]

    def item(self, i, vals):
        return {"id": i, "name": "Void Fangs", "quality": 0, "statvals": [(f"m{i}{k}", v) for k, v in enumerate(vals)]}

    def test_two_weapons_of_one_base_are_paired_by_their_numbers(self):
        # main: +11% attack speed (1.78); off: none (1.6). The off hand must not be compared with the main hand's item.
        names = {"m10": ["local_attack_speed_+%"], "m20": ["local_minimum_added_chaos_damage"]}
        db = FakeDb(names, self.BASE)
        sv = {"placed": [self.item(2, [[1]]), self.item(1, [[11]])]}
        sv["placed"][0]["statvals"] = [("m20", [5])]
        sv["placed"][1]["statvals"] = [("m10", [11])]
        w = lambda r: {"base": "Void Fangs", "name": "x", "physMin": 22, "physMax": 41, "attackRate": r, "critChance": 7}
        rows = weapon_check.weapon_rows({"main": w(1.78), "off": w(1.6)}, sv, db)
        self.assertEqual([r for r in rows if r["status"] == "mismatch"], [])
        self.assertEqual({r["key"] for r in rows if r["status"] == "match"} >= {"main:AttackRate", "off:AttackRate"}, True)

    def test_a_real_difference_still_shows(self):
        names = {"m10": ["local_attack_speed_+%"]}
        db = FakeDb(names, self.BASE)
        sv = {"placed": [{"id": 1, "name": "Void Fangs", "quality": 0, "statvals": [("m10", [11])]}]}
        w = {"base": "Void Fangs", "name": "x", "physMin": 22, "physMax": 41, "attackRate": 1.6, "critChance": 7}
        rows = weapon_check.weapon_rows({"main": w}, sv, db)
        self.assertEqual([r["key"] for r in rows if r["status"] == "mismatch"], ["main:AttackRate"])

    def test_only_the_named_items_attack_rate_is_relabelled(self):
        names = {"m1": ["local_physical_damage_+%"], "m2": ["local_physical_damage_+%"]}
        db = FakeDb(names, [("Void Axe", 500, 870, 104, 174)])
        sv = {"placed": [{"id": 1, "name": "Void Axe", "quality": 0, "statvals": [("m1", [211]), ("m2", [211])]}]}
        w = {"base": "Void Axe", "name": "Replica Dreamfeather", "physMin": 323, "physMax": 541, "attackRate": 1.9, "critChance": 5}
        rows = {r["key"]: r["status"] for r in weapon_check.weapon_rows({"main": w}, sv, db)}
        self.assertEqual(rows["main:AttackRate"], "pob-wording")
        self.assertEqual(rows["main:PhysMax"], "mismatch")  # the doubled 211% is not hidden by the relabel
        w["name"] = "Replica Dreamfeather, Eternal Sword"  # PoB's record: name, base
        rows = {r["key"]: r["status"] for r in weapon_check.weapon_rows({"main": w}, sv, db)}
        self.assertEqual(rows["main:AttackRate"], "pob-wording")
        w["name"] = "Some Other Axe"
        rows = {r["key"]: r["status"] for r in weapon_check.weapon_rows({"main": w}, sv, db)}
        self.assertEqual(rows["main:AttackRate"], "mismatch")




class StandIn(unittest.TestCase):
    def test_a_stand_in_item_is_relabelled_only_with_the_importers_warning(self):
        db = FakeDb({}, [("Eye Gouger", 600, 1500, 10, 20)])
        sv = {"placed": [{"id": 1, "name": "Eye Gouger", "quality": 0, "statvals": []}]}
        w = {"base": "Eye Gouger", "name": "The Covetous Dark, Eye Gouger", "physMin": 184, "physMax": 328, "attackRate": 1.53, "critChance": 6}
        warn = ["Skipped item in Weapon 1: unique name 'The Covetous Dark' cannot be identified in this client. The item itself is NOT imported: "
                "a blank Eye Gouger with the exported sockets stands in so its gems stay (Grace)."]
        self.assertIn("stand-in", {r["status"] for r in weapon_check.weapon_rows({"main": w}, sv, db, warn)})
        self.assertNotIn("stand-in", {r["status"] for r in weapon_check.weapon_rows({"main": w}, sv, db)})


if __name__ == "__main__":
    unittest.main()
