"""Native command wheel / squad HUD layout preview with illustrative data.

Uses the arena preview parser and Pillow renderer. Native strings come from
the two Enforce scripts. This is not a screenshot or a DayZ runtime test.

    python tools/preview_radial_layout.py --lang de --nearest --item Canteen --hover 5
    python tools/preview_radial_layout.py --lang en --size 800x600 --no-aim
    python tools/preview_radial_layout.py --lang de --size 1280x720 --squad 10 --left
"""

from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
from preview_arena_layout import (Renderer, Widget, absolute_rects, dimensions, parse_layout, set_text,
                                  source_number, source_strings, template_diagnostics)

REPO = Path(__file__).resolve().parents[1]
LAYOUT = REPO / "mod/IsuVoice/GUI/isu_radial_menu.layout"
SCRIPT = REPO / "mod/IsuVoice/scripts/5_Mission/IsuVoice/IsuRadialMenu.c"
HUD = SCRIPT.with_name("IsuSquadHud.c")
HUD_LAYOUT = LAYOUT.with_name("isu_squad_hud.layout")


def method_pairs(source: str, method: str) -> list[tuple[str, str]]:
    match = re.search(r"(?:protected|static) string " + method + r"\([^)]*\)\s*\{(.*?)\n\t\}", source, re.S)
    if not match:
        raise ValueError(f"Native text method {method} not found")
    return re.findall(r'IsuUiText\.Choose\("([^"\\]*)", "([^"\\]*)"\)', match[1])


def fit(renderer: Renderer, label: Widget, value: str, suffix: str = "") -> None:
    """Approximate IsuCommandText.Fit using the current preview font."""
    font = renderer.font(label.number("exact text size"))
    left, _, right, _ = renderer.pixel_rect(label)
    text = value + suffix
    while value and font.getbbox(text)[2] > right - left:
        value = value[:-1]
        text = value + "..." + suffix
    label.set("text", text)


def color(node: Widget, rgb: tuple[int, int, int]) -> None:
    node.set("color", *(value / 255 for value in rgb), 1)


def radial(root: Widget, source: str, args: argparse.Namespace) -> Renderer:
    lang = int(args.lang == "de")
    for name, english, german in re.findall(r'SetLabel\("([^"\\]*)", "([^"\\]*)", "([^"\\]*)"\)', source):
        set_text(root, name, (english, german)[lang])
    labels = method_pairs(source, "ActionLabel")
    notes = method_pairs(source, "ActionNote")
    for index in range(6):
        pair_index = index if index < 5 else (5 if args.item else 6)
        set_text(root, f"ActLabel{index}", labels[pair_index][lang])
        if index != 5 or not args.no_aim:
            set_text(root, f"ActNote{index}", notes[pair_index][lang])
    if args.no_aim:
        set_text(root, "KeyText5", "-")
        color(root.find("KeyText5"), (255, 202, 110))
        color(root.find("ActBg5"), (24, 33, 38))
        color(root.find("ActLabel5"), (149, 166, 173))
        color(root.find("ActNote5"), (255, 202, 110))
    if args.hover >= 0 and not (args.no_aim and args.hover == 5):
        danger = args.hover == 4
        color(root.find(f"ActBg{args.hover}"), (114, 44, 44) if danger else (21, 86, 79))
        color(root.find(f"ActLabel{args.hover}"), (255, 255, 255))
        color(root.find(f"ActNote{args.hover}"), (222, 239, 240))
        head = root.find(f"BtnAct{args.hover}")
        selector = root.find("Selector")
        if danger:
            color(selector, (255, 158, 145))
        selector.set("position", *head.pair("position"))
        selector.set("size", 3, head.pair("size")[1])
        selector.set("visible", 1)
    pairs = dict(re.findall(r'IsuUiText\.Choose\("([^"\\]*)", "([^"\\]*)"\)', source))

    def translated(english: str) -> str:
        return pairs[english] if lang else english

    nearest = args.nearest or args.no_aim
    target = translated("Nearest survivor") if nearest else args.target
    if args.item:
        detail = translated("Item: ") + args.item
    elif args.no_aim:
        detail = translated("Selected when you send")
    elif nearest:
        detail = translated("Marked point: ") + "24 m"
    else:
        detail = "87% HP   /   " + method_pairs(HUD.read_text(encoding="utf-8-sig"), "ActionText")[2][lang]
    renderer = Renderer(root, args.size)
    fit(renderer, root.find("RadialCenter"), target)
    fit(renderer, root.find("RadialTargetDetail"), detail)
    return renderer


def squad(template: Widget, source: str, args: argparse.Namespace) -> Renderer:
    lang = int(args.lang == "de")
    arena = SCRIPT.with_name("IsuArenaMenu.c").read_text(encoding="utf-8-sig")
    names = source_strings(arena, "s_DefaultNames", [])
    channels = [list(map(float, re.search(r"s_Col" + ch + r"\s*=\s*\{([^}]+)\}", arena)[1].split(","))) for ch in "RGB"]
    actions = method_pairs(source, "ActionText")
    width, height = template.pair("size")
    pitch = source_number(source, "PITCH", 68.0)
    margin = source_number(source, "EDGE_MARGIN", 16.0)
    total = height + (args.squad - 1) * pitch
    container = Widget("FrameWidgetClass", "SquadPreview")
    container.set("size", width, total)
    for index in range(args.squad):
        row = copy.deepcopy(template)
        row.set("position", 0, index * pitch)
        container.children.append(row)
    renderer = Renderer(container, args.size)
    if args.left:
        renderer.origin = (margin, min(180.0, args.size[1] - margin - total * renderer.scale))
    else:
        renderer.origin = (args.size[0] - margin - width * renderer.scale, margin)
    for i, row in enumerate(container.children):
        name = "MaximilianWolkenwanderer" if i == 2 else names[i]
        suffix = (" (far)", " (fern)")[lang] if i in (2, 6, 9) else ""
        fit(renderer, row.find("SqName"), name, suffix)
        row.find("SqChip").set("color", *(ch[i] for ch in channels), 1)
        set_text(row, "SqDist", ("24 m", "6 m", "9999 m", "42 m", "51 m", "4 m", "14 km", "73 m", "19 m", "6 km")[i])
        set_text(row, "SqAct", actions[(i + 1) % 5][lang])
        hp = (100, 54, 18, 68, 89, 72, 81, 32, 63, 91)[i]
        tint = (97, 228, 195) if hp > 60 else (255, 202, 110) if hp > 30 else (255, 139, 128)
        set_text(row, "SqHp", f"{hp}%")
        color(row.find("SqHp"), tint)
        color(row.find("SqHpFill"), tint)
        row.find("SqHpFill").set("size", hp / 100, 1)
        intent = [("Looking for water near the farm.", "Ich suche Wasser beim Bauernhof."),
                  ("Keeping up with the group.", "Ich bleibe bei der Gruppe."),
                  ("Heading for the nearest shelter.", "Ich suche Schutz im nächsten Haus."),
                  ("Waiting here for the others.", "Ich warte hier auf die anderen."),
                  ("Keeping my distance.", "Ich halte Abstand.")][i % 5][lang]
        set_text(row, "SqIntent", intent)
    # The renderer caches absolute positions at construction, before the
    # sample HP values above resize the relative fill widgets.
    renderer.rects = absolute_rects(container)
    return renderer


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size", type=dimensions, default=(1920, 1080))
    parser.add_argument("--lang", choices=("de", "en"), default="de")
    parser.add_argument("--hover", type=int, choices=range(-1, 6), default=-1)
    parser.add_argument("--target", default="Viktor", help="Illustrative target name; never translated")
    parser.add_argument("--nearest", action="store_true")
    aim = parser.add_mutually_exclusive_group()
    aim.add_argument("--item", default="", help="Illustrative aimed item class, e.g. Canteen")
    aim.add_argument("--no-aim", action="store_true", help="No point or item under the cursor")
    parser.add_argument("--squad", type=int, choices=range(1, 11), help="Preview squad HUD instead of wheel")
    parser.add_argument("--left", action="store_true", help="Place squad HUD on the left")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    layout, script = (HUD_LAYOUT, HUD) if args.squad else (LAYOUT, SCRIPT)
    root = parse_layout(layout)
    source = script.read_text(encoding="utf-8-sig")
    diagnostics = template_diagnostics(root, layout.name)
    if any(item["kind"] == "duplicate_id" for item in diagnostics):
        raise ValueError("Duplicate IDs in command UI template")
    renderer = squad(root, source, args) if args.squad else radial(root, source, args)
    result = renderer.render()
    view = f"squad-{args.squad}" if args.squad else "radial"
    output = args.output or REPO / "build/menu-preview" / f"{view}-{args.lang}-{args.size[0]}x{args.size[1]}.png"
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    result.save(output)
    report = {"purpose": "Native UI-layout preview; not a DayZ screenshot or runtime validation",
              "layout": str(layout), "script": str(script), "viewport": list(args.size),
              "base_size": list(renderer.root.pair("size")), "preview_scale": renderer.scale,
              "language": args.lang, "hovered_action": args.hover,
              "sample_target": root.find("RadialCenter").value("text") if not args.squad else None,
              "sample_item": args.item, "squad_count": args.squad, "origin": renderer.origin,
              "diagnostics": diagnostics + renderer.text_warnings}
    output.with_suffix(".json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"png": str(output), "diagnostic_count": len(report["diagnostics"]),
                      "scale": renderer.scale}, indent=2))


if __name__ == "__main__":
    main()
