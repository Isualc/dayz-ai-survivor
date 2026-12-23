"""Offline geometry and input contracts for the command wheel and squad HUD.

Run with python tools/check_command_ui.py. No game, RPCs or live roster data.
"""

import re
import unittest

from check_ui_contract import (ARENA, RESOLUTIONS, SOURCE, arithmetic, array_values,
                               calls, function, layout, rect)

WHEEL = ARENA.with_name("IsuRadialMenu.c").read_text(encoding="utf-8-sig")
HUD = ARENA.with_name("IsuSquadHud.c").read_text(encoding="utf-8-sig")


class CommandUI(unittest.TestCase):
    def test_hotkeys_match_visible_actions_and_respect_no_aim(self):
        wheel = layout("isu_radial_menu.layout")
        actions = array_values(WHEEL, "s_Actions")
        for index in range(len(actions)):
            key = wheel.find(f"BtnAct{index}").find(f"KeyText{index}")
            self.assertEqual(key.props["text"], [str(index + 1)])
            self.assertTrue(key.flag("ignorepointer"))
        handler = function(WHEEL, "OnKeyDown")
        self.assertIn(f"key <= KeyCode.KC_{len(actions)}", handler)
        self.assertIn("DoAction(key - KeyCode.KC_1)", handler)
        self.assertIn("KeyCode.KC_ESCAPE", handler)
        self.assertIn("button != MouseState.LEFT", function(WHEEL, "OnClick"))
        self.assertIn("m_Act5.Enable(HasDestination())", function(WHEEL, "RefreshLabels"))
        action = function(WHEEL, "DoAction")
        self.assertIn('action == "gotoaim" && !HasDestination()', action)
        self.assertNotIn("pb.GetPosition()", action.split('else if (action == "gotoaim")')[1])
        self.assertEqual(action.count("IsuNpcCommand.SendTargeted("), 1)

    def test_squad_template_fits_with_relative_hp(self):
        row = layout("isu_squad_hud.layout")
        names = re.findall(r'FindAnyWidget\("(\w+)"\)', function(HUD, "Create"))
        self.assertGreaterEqual(len(names), 7)
        for name in names:
            self.assertTrue(row.find(name).flag("ignorepointer"))
        last = 0
        for label in ("SqName", "SqDist", "SqAct", "SqHp"):
            x, _, width, _ = rect(row.find(label), row.pair("size"))
            self.assertGreaterEqual(x, last)
            last = x + width
        self.assertLessEqual(last, row.pair("size")[0])
        fill = row.find("SqHpBg").find("SqHpFill")
        self.assertFalse(fill.flag("hexactsize"))
        fraction = next(calls(function(HUD, "DrawRow"), "SetSize"))[1][0]
        for hp in (0, 1, 25, 99, 100):
            self.assertAlmostEqual(arithmetic(fraction, {"hp": hp}), hp / 100)

    def test_all_squad_rows_fit_on_either_side(self):
        constants = {name: float(value) for name, value in re.findall(
            r"const float (\w+) = ([0-9.]+);", HUD)}
        template = layout("isu_squad_hud.layout")
        self.assertEqual(template.pair("size"), (constants["PANEL_W"], constants["ROW_H"]))
        self.assertIn("IsuArenaMenu.s_AgentIds.Count()", function(HUD, "Collect"))
        body = function(HUD, "Update")
        position = next(calls(body, "Fit"))[1]
        assignments = re.findall(r"\b(total|factor|px|py) = ([^;]+);", body)
        self.assertEqual(len(assignments), 6)
        for width, height in ((800, 600), *RESOLUTIONS):
            for count in range(1, len(array_values(SOURCE, "s_AgentIds")) + 1):
                for right in (False, True):
                    env = dict(constants, scrW=width, scrH=height, count=count)
                    for key, expression in assignments[:6 if right else 4]:
                        env[key] = arithmetic(expression, env)
                    last_bottom = 0
                    for i in range(count):
                        x, y, w, h, scale = (arithmetic(arg, dict(env, i=i)) for arg in position)
                        self.assertGreaterEqual(x, 0)
                        self.assertGreaterEqual(y, last_bottom)
                        self.assertLessEqual(x + w * scale, width)
                        last_bottom = y + h * scale
                    self.assertLessEqual(last_bottom, height)


if __name__ == "__main__":
    unittest.main(verbosity=2)
