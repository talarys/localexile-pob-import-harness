"""Tests of the harness's own checks (python -I -m unittest discover -s tools-m4 -p "test_*.py"): the layer 1 stat-total check
and the layer 2 weapon check's pairing of equal bases. Synthetic data only."""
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


def total(nums, mods, names, catq=0, magn=0):
    it = {"nums": Counter(nums), "catq": catq, "magn": magn}
    sv = {"statvals": mods}
    return layer1.stat_total_check(it, sv, FakeDb(names))


class StatTotal(unittest.TestCase):
    def test_double_count_is_flagged(self):  # m12 Void Axe: 211% saved as 211 and 211 beside one exported 211% line
        r = total([211, 40, 14], [("a", [211]), ("b", [211])], {"a": ["local_physical_damage_+%"], "b": ["local_physical_damage_+%"]})
        self.assertEqual([x[0] for x in r], ["local_physical_damage_+%"])

    def test_split_line_beside_implicit_is_explained(self):  # Grim Idol: implicit 20, explicit 50 saved as 25 + 25
        n = {"a": ["rarity"], "b": ["rarity"], "c": ["rarity"]}
        self.assertEqual(total([1, 20, 31, 50, 106], [("a", [20]), ("b", [25]), ("c", [25])], n), [])

    def test_hybrid_split_is_explained(self):  # Pain Cry: implicit 8, explicit 32 saved as 8 (hybrid) + 24
        n = {"a": ["spell"], "b": ["spell"], "c": ["spell"]}
        self.assertEqual(total([8, 12, 13, 18, 32], [("a", [8]), ("b", [8]), ("c", [24])], n), [])

    def test_catalyst_scaled_lines(self):  # Lori's Lantern: two lines of 12% shown for two saved 10s, catalyst quality 20
        n = {"a": ["res"], "b": ["res"]}
        self.assertEqual(total([8, 12, 12, 27, 31], [("a", [10]), ("b", [10])], n, catq=20), [])
        self.assertTrue(total([8, 12, 27, 31], [("a", [10]), ("b", [10])], n, catq=20))  # one 12 line only: still a double count

    def test_explicit_magnitude_scaled_lines(self):  # Subsume the Source: 216% increased explicit magnitudes, 4 x 7 shown as 88
        n = {c: ["cast"] for c in "abcd"}
        self.assertEqual(total([88, 216], [(c, [7]) for c in "abcd"], n, magn=216), [])
        self.assertTrue(total([88, 216], [(c, [7]) for c in "abcd"], n))  # without the magnitude line the 7s are unexplained

    def test_markers_and_zero_rolls(self):  # a counter or flag stat is 1 per modifier; a 0 roll adds nothing
        n = {"a": ["count"], "b": ["count"]}
        self.assertEqual(total([10], [("a", [1]), ("b", [1])], n), [])
        n = {"a": ["effect"], "b": ["effect"]}
        self.assertEqual(total([26, 50], [("a", [0]), ("b", [0])], n), [])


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


if __name__ == "__main__":
    unittest.main()
