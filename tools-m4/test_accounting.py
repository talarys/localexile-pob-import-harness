"""Tests of the exact accounting (accounting.py): synthetic items, no corpus data.  The made-up double counts the old loose rules of
layer1 let through (r4 review) must all fail here, the real Void Axe 422% case too, and clean items must pass."""
import sqlite3, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import accounting as acc


def item(*lines, implicits=0):
    return "Rarity: RARE\nName\nBase\nImplicits: %d\n%s\n" % (implicits, "\n".join(lines))


def saved(*mods):  # (template, numbers, mod id[, (gmin, gmax)])
    return [(m[0], tuple(m[1]), m[2], m[3] if len(m) > 3 else (1.0, 1.0)) for m in mods]


def check(lines, mods, **kw):
    r = acc.account(acc.exported_lines(item(*lines), kw.get("ranges")), saved(*mods))
    return {k: v for k, v in r.items() if v}


class DoubleCountsMustFail(unittest.TestCase):
    def test_plus_one_gem_level_doubled(self):  # the all-1 rule hid it
        r = check(["+1 to Level of all Spell Skill Gems", "80% increased X", "40% increased Y"],
                  [("# to level of all spell skill gems", [1], "a"), ("# to level of all spell skill gems", [1], "b"),
                   ("#% increased x", [80], "c"), ("#% increased y", [40], "d")])
        self.assertIn("mismatch", r)

    def test_twenty_twenty_beside_an_unrelated_forty(self):  # the sum-matches-any-number rule hid it
        r = check(["20% increased Energy Shield", "+40 to Intelligence"],
                  [("#% increased energy shield", [20], "a"), ("#% increased energy shield", [20], "b"), ("# to intelligence", [40], "c")])
        self.assertIn("mismatch", r)

    def test_ten_ten_beside_an_unrelated_scaled_number(self):  # the unit scales hid it
        r = check(["10% increased Foo", "0.2% of Damage Leeched as Life"],
                  [("#% increased foo", [10], "a"), ("#% increased foo", [10], "b"), ("#% of damage leeched as life", [0.2], "c")])
        self.assertIn("mismatch", r)

    def test_twelve_doubled_beside_twelve_of_another_stat(self):  # the grouping used lines of other stats
        r = check(["12% increased Foo", "12% increased Bar"],
                  [("#% increased foo", [12], "a"), ("#% increased foo", [12], "b"), ("#% increased bar", [12], "c")])
        self.assertIn("mismatch", r)

    def test_eleven_values_against_one_line(self):  # more than ten values returned True
        r = check(["5% increased Foo"], [("#% increased foo", [5], "m%d" % i) for i in range(11)])
        self.assertIn("mismatch", r)

    def test_void_axe_422(self):  # 211% increased Physical Damage saved as 211 and 211 (the real m12 case)
        r = check(["211% increased Physical Damage", "+14 to Strength"],
                  [("#% increased physical damage", [211], "m1"), ("#% increased physical damage", [211], "m2"), ("# to strength", [14], "m3")])
        self.assertEqual(len(r["mismatch"]), 1)

    def test_a_catalyst_range_does_not_hide_a_double_count(self):  # 20% catalyst allows x1.2, never x2
        r = acc.account(acc.exported_lines(item("12% increased Foo")), saved(("#% increased foo", [10], "a", (1.0, 1.2)),
                                                                          ("#% increased foo", [10], "b", (1.0, 1.2))))
        self.assertTrue(r["mismatch"])


class LostAndUnexplained(unittest.TestCase):
    def test_an_exported_line_with_nothing_saved_is_lost(self):
        r = check(["+30 to maximum Life", "10% increased Foo"], [("# to maximum life", [30], "a")])
        self.assertEqual([x["template"] for x in r["lost"]], ["#% increased foo"])

    def test_a_saved_mod_no_line_shows_is_unexplained(self):
        r = check(["+30 to maximum Life"], [("# to maximum life", [30], "a"), ("#% increased foo", [10], "b")])
        self.assertEqual([x["mod"] for x in r["unexplained"]], ["b"])


class CleanItemsPass(unittest.TestCase):
    def test_hybrid_sharing_one_line(self):  # 8 from a hybrid and 24 from a plain affix show as one 32 line
        self.assertEqual(check(["32% increased Spell Damage"], [("#% increased spell damage", [8], "h"), ("#% increased spell damage", [24], "p")]), {})

    def test_two_lines_of_one_stat_sum(self):  # a crafted and a natural line
        self.assertEqual(check(["{crafted}+10 to maximum Life", "+20 to maximum Life"],
                               [("# to maximum life", [10], "a"), ("# to maximum life", [20], "b")]), {})

    def test_catalyst_scaled_roll(self):
        r = acc.account(acc.exported_lines(item("12% increased Foo")), saved(("#% increased foo", [10], "a", (1.0, 1.2))))
        self.assertEqual({k: v for k, v in r.items() if v}, {})

    def test_two_number_line(self):
        self.assertEqual(check(["Adds 5 to 9 Fire Damage"], [("adds # to # fire damage", [5, 9], "a")]), {})
        self.assertTrue(check(["Adds 5 to 9 Fire Damage"], [("adds # to # fire damage", [5, 12], "a")]))

    def test_a_unique_range_line_takes_its_range(self):
        r = acc.exported_lines(item("{range:0.5}+(10-20) to Strength"), {1: 0.5})
        self.assertEqual(r[0][1], (15.0,))

    def test_variant_lines_not_selected_are_ignored(self):
        text = "Rarity: UNIQUE\nX\nBase\nSelected Variant: 2\nImplicits: 0\n{variant:1}+5 to Dexterity\n{variant:2}+7 to Strength\n"
        self.assertEqual([l[0] for l in acc.exported_lines(text)], ["# to strength"])


class Descriptions(unittest.TestCase):
    def client(self):
        k = sqlite3.connect(":memory:")
        k.executescript("""CREATE TABLE stat_descriptions (_row INTEGER, block TEXT);
            CREATE TABLE PassiveSkills (PassiveSkillGraphId INT, Name TEXT);
            CREATE TABLE IndexableSkillGems ([Index] INT, Name1 TEXT); CREATE TABLE IndexableSupportGems ([Index] INT, Name TEXT);
            CREATE TABLE Stats (_row INTEGER, Id TEXT);
            CREATE TABLE Mods (Id TEXT, GenerationType INT, StatsKey1 INT, StatsKey2 INT, StatsKey3 INT, StatsKey4 INT, StatsKey5 INT,
                StatsKey6 INT, StatsKey7 INT, StatsKey8 INT);""")
        k.executemany("INSERT INTO stat_descriptions VALUES (?,?)", [
            (0, 'description\r\n\t1 local_physical_damage_+%\r\n\t2\r\n\t\t1|# "{0}% increased Physical Damage"\r\n\t\t#|-1 "{0}% reduced Physical Damage" negate 1\r\n'),
            (1, 'description\r\n\t2 min_fire max_fire\r\n\t1\r\n\t\t# # "Adds {0} to {1} Fire Damage"\r\n'),
            (2, 'description\r\n\t1 regen_per_minute\r\n\t1\r\n\t\t# "Regenerate {0}% of Life per second" per_minute_to_per_second 1\r\n')])
        k.executemany("INSERT INTO Stats VALUES (?,?)", [(0, "local_physical_damage_+%"), (1, "min_fire"), (2, "max_fire"), (3, "regen_per_minute")])
        k.executemany("INSERT INTO Mods (Id, GenerationType, StatsKey1, StatsKey2) VALUES (?,?,?,?)",
                      [("Phys", 1, 0, None), ("Fire", 1, 1, 2), ("Regen", 1, 3, None)])
        return k

    def test_render_and_item(self):
        a = acc.ItemAccounting(self.client())
        self.assertEqual(a.desc.render(["local_physical_damage_+%"], [-15]), [("#% reduced physical damage", (15,))])
        self.assertEqual(a.desc.render(["min_fire", "max_fire"], [5, 9]), [("adds # to # fire damage", (5, 9))])
        self.assertEqual(a.desc.render(["regen_per_minute"], [120]), [("regenerate #% of life per second", (2.0,))])
        text = item("211% increased Physical Damage", "Adds 5 to 9 Fire Damage")
        self.assertEqual({k: v for k, v in a.item(text, {}, [("Phys", [211]), ("Fire", [5, 9])]).items() if v}, {})
        r = a.item(text, {}, [("Phys", [211]), ("Phys", [211]), ("Fire", [5, 9])])
        self.assertEqual(len(r["mismatch"]), 1)  # the Void Axe double count, through the client's descriptions


if __name__ == "__main__":
    unittest.main()
