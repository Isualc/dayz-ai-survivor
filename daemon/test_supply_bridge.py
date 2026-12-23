"""Offline contracts for supply handoff and empty packaging in the DayZ bridge.

These inspect Enforce source and its local vanilla API. They never start a world
or use the live file bridge. Engine inventory moves need an in-game check.
"""
import ast
from pathlib import Path
import re
import unittest

if __package__:
    from .test_sessionfix_1024_w4 import BRIDGE_C, PROTOCOL_C, VANILLA, methods
else:
    from test_sessionfix_1024_w4 import BRIDGE_C, PROTOCOL_C, VANILLA, methods


class SupplyBridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = BRIDGE_C.read_text(encoding="utf-8")
        cls.protocol = PROTOCOL_C.read_text(encoding="utf-8")
        cls.body = {name: body for name, _, body in methods(cls.source, keep_strings=True)}

    def test_protocol_and_idle_slot_guard(self):
        for field in ("string expected_id", "bool needs_food", "bool needs_drink",
                      "bool shareable", "int cargo_free", "int cargo_total"):
            self.assertIn(field + ";", self.protocol)
        dispatch = self.body["Dispatch"]
        guard = dispatch[:dispatch.index("m_CmdId = cmd.id;")]
        self.assertIn('cmd.expected_id != "" && (cmd.expected_id != m_CmdId || m_CmdStatus == "running")', guard)
        for field in ("Id = cmd.id", "Action = cmd.action", 'Status = "failed"', 'Detail = "Auftrag geaendert"'):
            self.assertIn("m_SideCmd" + field, guard)
        self.assertIn('m_CmdStatus == "running" && cmd.action == "share_supply"', guard)
        self.assertRegex(dispatch, r'case "share_supply":\s+CmdShareSupply\(cmd\);')
        self.assertNotIn("share_supply", self.body["IsSideAction"])

    def test_only_exact_disposables_and_opened_cans(self):
        known = set()
        for name in ("s_SingleUseSupplies", "s_CookedSupplies"):
            entries = re.search(name + r"\s*=\s*\{([^}]+)\}", self.source)[1]
            known.update(re.findall(r'"([^"]+)"', entries))
        tactics = ast.parse(Path(__file__).with_name("tactics.py").read_text(encoding="utf-8"))
        cans = next(ast.literal_eval(s.value) for s in tactics.body if isinstance(s, ast.Assign)
                    and getattr(s.targets[0], "id", None) == "CANNED_FOOD")
        self.assertTrue({c + "_Opened" for c in cans} <= known)
        protected = {"WaterBottle", "AyranBottle", "FilteringBottle", "Pot", "Canteen",
                     "SmallGlassBottle_Afza", "UnknownFoodCan_Opened", "SodaCan_Empty",
                     "CanisterGasoline", "Zagorky_Mod", "VitaminBottle"}
        self.assertFalse(known & (cans | protected))
        self.assertTrue({"Ayran", "Lassi_Mint", "SodaCan_Fronta", "Zagorky", "Apple", "Rice"} <= known)
        self.assertNotRegex(self.body["IsSingleUseSupply"], r"Contains|IndexOf|Substring")

    def test_completed_consumption_reapplies_vanilla_disposal_only_at_zero(self):
        consume = self.body["CmdConsume"]
        self.assertRegex(consume, r"if \(m_Npc\.Consume\([^;]+\)\)\s*\{\s*FinishConsumedSupply\(best\)")
        finish = self.body["FinishConsumedSupply"]
        for check in ("used.GetQuantity() != 0", "used.GetQuantityMin() != 0", "!used.HasQuantity()",
                      "used.GetHierarchyRootPlayer() != m_Npc", "used.IsLiquidContainer()",
                      "Bottle_Base.Cast(used)", "IsSealedCan(used)", "IsSingleUseSupply(used.GetType())",
                      'ConfigGetBool("varQuantityDestroyOnMin")', "CountContents(used) == 0"):
            self.assertLess(finish.index(check), finish.index("used.SetQuantity(0);"))
        self.assertNotRegex(finish, r"ObjectDelete|\.Delete\(|SetQuantity\(0,")
        self.assertIn("item.IsSetForDeletion()", self.body["CollectInventory"])

    def test_restore_does_not_create_spent_wrappers_on_ground_or_in_cargo(self):
        give = self.body["CmdGiveItem"]
        skip = give[:give.index("CreateInInventory(")]
        for token in ("savedSupply.classname == cmd.text", "savedSupply.quantity == 0",
                      "!savedSupply.is_sealed", "IsSingleUseSupply(cmd.text)",
                      'varQuantityDestroyOnMin") == 1', 'm_CmdStatus = "done"'):
            self.assertIn(token, skip)
        self.assertIn("SetQuantity(saved.quantity, false)", self.body["RestoreProvision"])

    def test_registered_conscious_coop_allies_only(self):
        gate = self.body["IsSupplyAlly"]
        for actor in ("other", "m_Npc"):
            self.assertIn(f"IsuAgentRegistry.IsAgent({actor})", gate)
            self.assertIn(f"IsuAgentRegistry.IsBrMode({actor})", gate)
            self.assertIn(f"!{actor}.IsAlive()", gate)
            self.assertIn(f"{actor}.IsUnconscious()", gate)
        self.assertIn("other == m_Npc", gate)
        self.assertIn("vector.Distance(m_Npc.GetPosition(), other.GetPosition()) > 12.0", gate)
        self.assertIn("ownFaction.IsFriendly(otherFaction) && otherFaction.IsFriendly(ownFaction)", gate)
        self.assertIn("IsuAgentRegistry.FindByName(cmd.target)", self.body["CmdShareSupply"])

    def test_need_is_rechecked_before_every_transfer(self):
        nearby = self.body["CollectNearby"]
        self.assertLess(nearby.index("info.distance <= 12.0 && IsSupplyAlly(otherAi)"),
                        nearby.index("SupplyNeeds(otherAi, info.needs_food, info.needs_drink)"))
        needs = self.body["SupplyNeeds"]
        for check in ("GetStatEnergy().Get() < 2500", "GetStatWater().Get() < 2200",
                      "waterStock >= 500", "edible.GetQuantity() >= 50", "IsReadySupply(edible)"):
            self.assertIn(check, needs)
        share = self.body["CmdShareSupply"]
        self.assertLess(share.index("IsSupplyAlly(recipient)"), share.index("SupplyNeeds(recipient,"))
        self.assertLess(share.index("SupplyNeeds(recipient,"), share.index("FindFreeLocationFor("))
        self.assertIn("(liquid && !needsDrink) || (!liquid && !needsFood)", share)

    def test_donation_uses_exact_class_and_only_safe_loose_portions(self):
        ready = self.body["IsReadySupply"]
        for check in ("IsSealedCan", "IsMedicalItem", "CanBeConsumed", "IsSafeFood",
                      "IsSafeDrink", "FoodStageType.BAKED", "FoodStageType.BOILED", "FoodStageType.DRIED"):
            self.assertIn(check, ready)
        cargo = self.body["IsShareableCargo"]
        for check in ("IsReadySupply(edible)", "edible.GetQuantity() < 50", "InventoryLocationType.CARGO",
                      "spareBottle && IsSupplyBottle", "CountContents(edible) == 0"):
            self.assertIn(check, cargo)
        self.assertIn("info.shareable = IsShareableCargo(", self.body["CollectInventory"])
        share = self.body["CmdShareSupply"]
        for check in ('cmd.item != "food"', 'cmd.item != "drink"', "edible.GetType() != cmd.text",
                      "IsDrinkItem(edible) != liquid", "IsShareableCargo(edible, spareBottle)",
                      "keep = 150", "keep = 500", "stock - chosen.GetQuantity() < keep"):
            self.assertIn(check, share)

    def test_transfer_uses_one_direct_cargo_move_no_drop_or_walk(self):
        share = self.body["CmdShareSupply"]
        self.assertIn("FindFreeLocationFor(chosen, FindInventoryLocationType.CARGO, destination)", share)
        self.assertEqual(share.count("recipient.eAI_TakeItemToLocation(chosen, destination)"), 1)
        self.assertNotRegex(share, r"StartWalk|Drop|CreateObject|CreateInInventory|Delete\(|SetQuantity")
        self.assertLess(share.index("chosen.GetHierarchyRootPlayer() != recipient"), share.index('m_CmdStatus = "done"'))

    def test_following_a_living_ally_survives_faction_refresh(self):
        body = self.body["EnforceFaction"]
        self.assertIn("mateLeader != m_Npc && mateLeader.IsAlive()", body)
        self.assertLess(body.index("IsuAgentRegistry.IsAgent(mateLeader)"), body.index("m_Following = false"))

    def test_out_of_range_ally_cannot_resolve_to_unrelated_player(self):
        body = self.body["CmdFollow"]
        self.assertLess(body.index("IsuAgentRegistry.FindByName(cmd.text)"), body.index("PlayerBase soleHuman"))

    def test_direct_worn_rasters_only(self):
        self.assertIn("info.worn && info.cargo_size > 0", self.body["CollectInventory"])
        stats = self.body["AddWornCargo"]
        for check in ("cargo.GetWidth() * cargo.GetHeight()", "cargo.GetItemCount()",
                      "cargo.GetItemSize(index, width, height)", "used = width * height",
                      "used = cargoItem.Expansion_GetItemSize()", "freeSlots -= used",
                      "npc.cargo_total += capacity", "npc.cargo_free += freeSlots"):
            self.assertIn(check, stats)

    def test_refill_caps_added_volume_not_resulting_volume(self):
        fill = self.body["CmdFillContainer"]
        self.assertIn("CanRefillWater(candidateBottle)", fill)
        self.assertIn("float fillTo = bottle.GetQuantityMax()", fill)
        self.assertRegex(fill, r"if \(cmd.count > 0\)\s+fillTo = Math.Min\(fillTo, before \+ cmd.count\)")
        self.assertNotIn("Math.Round", fill)
        self.assertIn("bottle.SetQuantity(fillTo, false)", fill)
        self.assertIn("float added = bottle.GetQuantity() - before", fill)

    @unittest.skipUnless(VANILLA.is_dir(), "local DayZ reference unavailable")
    def test_vanilla_consumption_and_grid_signatures(self):
        edible = (VANILLA / "4_world/entities/itembase/edible_base.c").read_text(encoding="utf-8")
        self.assertIn("AddQuantity(-amount, false, false)", edible)
        action = VANILLA / "4_world/classes/useractionscomponent/actions/continuous/actionconsume.c"
        self.assertIn("item.SetQuantity(0)", action.read_text(encoding="utf-8"))
        cargo = (VANILLA / "3_game/systems/inventory/cargo.c").read_text(encoding="utf-8")
        self.assertRegex(cargo, r"bool GetItemSize\s*\(int index, out int w, out int h\)")


if __name__ == "__main__":
    unittest.main()
