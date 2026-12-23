"""Map-specific consumables from the four DayZ mission loot tables."""

import unittest
from unittest.mock import patch

import survival
import tactics


NASDARA_DRINKS = ("Ayran", "Lassi_Mango", "Lassi_Masala", "Lassi_Mint",
                  "SmallGlassBottle_Afza", "SmallGlassBottle_Jallab",
                  "SodaCan_Takola", "SodaCan_ZumZam")


def inventory(cn, kind="food", **fields):
    return {"classname": cn, "kind": kind, "quantity": 100, "health": 100,
            "food_safe": int(kind == "food"), "liquid_safe": int(kind == "drink"),
            "frozen": 0, **fields}


def ground(cn, kind="food", **fields):
    item = inventory(cn, kind, **fields)
    return dict(item, kind="item", item_kind=kind, distance=1, x=100, z=101)


def next_action(carried=(), nearby=(), **vitals):
    state = {"npc": {"energy": 4800, "water": 4000, "stomach_volume": 0,
                     "pos_x": 100, "pos_z": 100, **vitals},
             "inventory": list(carried), "nearby": list(nearby)}
    with patch.object(tactics, "load_drops", return_value=[]):
        return survival.choose_action(state, survival._new_memory(), 100, allow_explore=False)


class MapFoodTests(unittest.TestCase):
    def test_map_food_is_picked_up_and_eaten_when_hungry(self):
        for cn in ("Achar", "Figs", "SpicyCrackers", "SaltyMix", "SaltySticks",
                   "ZagorkyPeanuts", "ZagorkyChocolate", "HalvaCan_Opened", "SarmaCan_Opened",
                   "CrabCan_Opened", "SardinesCan_Opened", "Apple", "PleurotusMushroom"):
            with self.subTest(cn=cn):
                self.assertEqual(tactics.score_ground_item(ground(cn), []), 65)
                plan = next_action(nearby=[ground(cn)], energy=150)
                self.assertEqual((plan["goal"], plan["params"]["text"]), ("food_supply", cn))
                plan = next_action([inventory(cn)], energy=150)
                self.assertEqual((plan["action"], plan["params"]["text"]), ("eat", cn))

    def test_packaged_drinks_respond_to_thirst(self):
        for cn in NASDARA_DRINKS:
            with self.subTest(cn=cn):
                self.assertTrue(tactics.is_packaged_drink(cn))
                self.assertFalse(survival.safe_food(inventory(cn)))
                self.assertEqual(tactics.score_ground_item(ground(cn, "drink"), []), 65)
                plan = next_action(nearby=[ground(cn, "drink")], water=120)
                self.assertEqual((plan["goal"], plan["params"]["text"]), ("water_supply", cn))
                plan = next_action([inventory(cn, "drink")], water=120)
                self.assertEqual((plan["action"], plan["params"]["text"]), ("drink", cn))

    def test_ayran_bottle_requires_positive_water_check(self):
        self.assertFalse(tactics.is_packaged_drink("AyranBottle"))
        for cn in ("AyranBottle", "Canteen", "WaterBottle"):
            with self.subTest(cn=cn):
                self.assertFalse(survival.safe_drink({"classname": cn, "kind": "drink", "quantity": 100}))
                self.assertFalse(survival.safe_drink(inventory(cn, "drink", liquid_safe=0)))
                self.assertTrue(survival.safe_drink(inventory(cn, "drink", liquid_safe=1)))
        plan = next_action([inventory("AyranBottle", "drink", liquid_safe=0),
                            inventory("Ayran", "drink")], water=120)
        self.assertEqual(plan["params"]["text"], "Ayran")

    def test_nasdara_cans_require_an_opener_even_at_zero_quantity(self):
        for cn in ("SarmaCan", "HalvaCan"):
            with self.subTest(cn=cn):
                can = inventory(cn, quantity=0, is_sealed=1)
                self.assertFalse(survival.safe_food(can))
                self.assertTrue(survival.safe_food(can, can_open=True))
                plan = next_action([can, inventory("CanOpener", "other")], energy=120)
                self.assertEqual((plan["action"], plan["params"]["text"]), ("eat", cn))
                self.assertFalse(survival.safe_food(inventory(cn + "_Opened", quantity=0)))

    def test_unsafe_food_and_drinks_are_skipped(self):
        for cn, kind, unsafe in (
                ("Achar", "food", {"food_safe": 0}),
                ("Figs", "food", {"food_stage": 6}),
                ("HalvaCan_Opened", "food", {"food_safe": 0}),
                ("SarmaCan", "food", {"frozen": 1}),
                ("SpicyCrackers", "food", {"health": 0}),
                ("AyranBottle", "drink", {"liquid_safe": 0}),
                ("Ayran", "drink", {"quantity": 0}),
                ("SmallGlassBottle_Afza", "drink", {"frozen": 1}),
                ("Lassi_Mint", "drink", {"liquid_safe": 0})):
            with self.subTest(cn=cn):
                entry = ground(cn, kind, **unsafe)
                self.assertEqual(tactics.score_ground_item(entry, []), 0)
                self.assertEqual(survival._ground_supply(entry, True), "skip")

    def test_cooked_catch_and_sardine_cans_are_distinct(self):
        for cn in ("RoundGoby", "Shrimp", "Bitterlings", "Sardines", "CarpFilletMeat"):
            with self.subTest(cn=cn):
                self.assertTrue(tactics._has_raw_food({"inventory": [inventory(cn, food_stage=1)]}))
                self.assertFalse(survival.safe_food(inventory(cn, food_stage=1)))
                self.assertTrue(survival.safe_food(inventory(cn, food_stage=2)))
                self.assertEqual(tactics.score_ground_item(ground(cn, food_stage=1), []), 0)
                self.assertEqual(tactics.score_ground_item(ground(cn, food_stage=2), []), 65)
        for cn in ("Carp", "Mackerel", "SardinesCan", "SardinesCan_Opened"):
            self.assertFalse(tactics.is_cookable_food(cn))

    def test_strict_food_classes_do_not_admit_seeds_or_unknown_mushrooms(self):
        for cn in ("FigsSeed", "AcharJar", "Plant_Pumpkin", "TomatoSeeds", "AmanitaMushroom",
                   "PsilocybeMushroom", "UnknownFoodCan_Opened", "HumanSteakMeat"):
            with self.subTest(cn=cn):
                self.assertFalse(survival.safe_food(inventory(cn, food_stage=2), can_open=True))
        self.assertFalse(survival.safe_food({"classname": "BoletusMushroom", "quantity": 40}))


if __name__ == "__main__":
    unittest.main()
