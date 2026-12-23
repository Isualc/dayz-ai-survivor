"""Generate the native DayZ arena layouts from a shared spacing/type palette.

Run from any directory with Python 3. No third-party dependencies. Widget names
are the public contract with IsuArenaMenu.c; never rename them casually.
"""
from pathlib import Path
import json

GUI = Path(__file__).resolve().parents[1] / "mod/IsuVoice/GUI"
FONT = '"gui/fonts/sdf_MetronBook24"'
BG = "0.047 0.075 0.086 0.985"
FIELD = "0.145 0.205 0.224 1"
LINE = "0.204 0.302 0.314 1"
TEXT = "0.925 0.965 0.961 1"
MUTED = "0.671 0.765 0.784 1"
MINT = "0.380 0.894 0.765 1"
PANEL = "0.082 0.129 0.145 1"
ACTIVE = "0.082 0.263 0.247 1"
TRANSLATIONS = {}
CHOICES = {
    "s_PersonaLabels": (["Hunter", "Farmer", "Medic", "Veteran", "Fighter"],
                         ["Jäger", "Bauer", "Sanitäter", "Veteran", "Kämpfer"]),
    "s_LoadoutLabels": (["Keep", "Scout", "Assault", "Medic", "Sniper", "Hunter", "Farmer", "Military", "Survivor"],
                         ["Behalten", "Späher", "Sturm", "Sanitäter", "Scharfschütze", "Jäger", "Bauer", "Militär", "Überlebender"]),
    "s_MissionLabels": (["No mission", "Mission: Birgit", "Event: Horde"],
                         ["Keine Mission", "Mission: Birgit", "Ereignis: Horde"]),
    "s_LangLabels": (["German", "English", "French", "Spanish", "Italian", "Portuguese", "Dutch", "Polish", "Russian", "Ukrainian", "Turkish", "Swedish", "Czech", "Danish", "Finnish", "Greek", "Romanian", "Hungarian", "Norwegian", "Croatian", "Slovak", "Japanese", "Korean", "Chinese", "Arabic", "Hindi", "Filipino"],
                      ["Deutsch", "Englisch", "Französisch", "Spanisch", "Italienisch", "Portugiesisch", "Niederländisch", "Polnisch", "Russisch", "Ukrainisch", "Türkisch", "Schwedisch", "Tschechisch", "Dänisch", "Finnisch", "Griechisch", "Rumänisch", "Ungarisch", "Norwegisch", "Kroatisch", "Slowakisch", "Japanisch", "Koreanisch", "Chinesisch", "Arabisch", "Hindi", "Filipino"]),
    "s_CodexLabels": (["CLI default", "GPT-6 Luna", "GPT-6.1 Terra", "GPT-6.2 Sol", "GPT-6.3 Astra"],
                         ["CLI-Standard", "GPT-6 Luna", "GPT-6.1 Terra", "GPT-6.2 Sol", "GPT-6.3 Astra"]),
    "s_GeminiCliLabels": (["CLI default", "Flash (auto)", "Pro (auto)", "Flash-Lite (auto)", "3.5 Flash", "3.1 Pro preview", "3 Flash preview", "3.1 Flash-Lite", "2.5 Pro", "2.5 Flash"],
                          ["CLI-Standard", "Flash (auto)", "Pro (auto)", "Flash-Lite (auto)", "3.5 Flash", "3.1 Pro Vorschau", "3 Flash Vorschau", "3.1 Flash-Lite", "2.5 Pro", "2.5 Flash"]),
    "s_AntigravityLabels": (["CLI default", "Gemini 4 Hydrogen / Low", "Gemini 4 Hydrogen / Medium", "Gemini 4 Hydrogen / High", "Gemini 4 Hydrogen / XHigh", "Gemini 4 Neon / Low", "Gemini 4 Neon / Medium", "Gemini 4 Neon / High", "Gemini 4 Neon / XHigh", "Gemini 4 Carbon / Low", "Gemini 4 Carbon / Medium", "Gemini 4 Carbon / High", "Sonnet 5.5 / Low", "Sonnet 5.5 / Medium", "Sonnet 5.5 / High", "Opus 5.5 / Low", "Opus 5.5 / Medium", "Opus 5.5 / High"],
                         ["CLI-Standard", "Gemini 4 Hydrogen / Niedrig", "Gemini 4 Hydrogen / Mittel", "Gemini 4 Hydrogen / Hoch", "Gemini 4 Hydrogen / Sehr hoch", "Gemini 4 Neon / Niedrig", "Gemini 4 Neon / Mittel", "Gemini 4 Neon / Hoch", "Gemini 4 Neon / Sehr hoch", "Gemini 4 Carbon / Niedrig", "Gemini 4 Carbon / Mittel", "Gemini 4 Carbon / Hoch", "Sonnet 5.5 / Niedrig", "Sonnet 5.5 / Mittel", "Sonnet 5.5 / Hoch", "Opus 5.5 / Niedrig", "Opus 5.5 / Mittel", "Opus 5.5 / Hoch"]),
}


def widget(kind, name, rect, props=(), children=()):
    x, y, w, h = rect
    lines = [f"{kind}WidgetClass {name} {{", f" position {x} {y}",
             f" size {w} {h}", " hexactpos 1", " vexactpos 1",
             " hexactsize 1", " vexactsize 1"]
    lines.extend(f" {prop}" for prop in props)
    if children:
        lines.append(" {")
        for child in children:
            lines.extend("  " + line for line in child.splitlines())
        lines.append(" }")
    return "\n".join(lines + ["}"])


def image(name, rect, color=FIELD, pointer=False):
    return widget("Image", name, rect, [f"ignorepointer {0 if pointer else 1}",
                  f"color {color}", "mode blend"])


def text(name, rect, value, size=14, color=TEXT, de=None):
    # The runtime uses userID as the immutable design font size when fitting
    # the exact-pixel layout to the current screen.
    if de is not None:
        TRANSLATIONS[name] = (value, de)
    return widget("Text", name, rect, ["ignorepointer 1", f"userID {size}",
                  f'text "{value}"', f"font {FONT}", '"exact text" 1',
                  f'"exact text size" {size}', '"text valign" center', f"color {color}"])


def button(name, rect, value="", bg=FIELD, color=TEXT, de=None):
    # Sibling background: a child image can paint over the engine button text.
    if de is not None:
        TRANSLATIONS[name] = (value, de)
    return [image(name + "Bg", rect, bg),
            widget("Button", name, rect, ['style Empty', f'text "{value}"',
                   f"font {FONT}", f"color {color}", '"text halign" center',
                   '"text valign" center'])]


def menu():
    nodes = [image("Background", (0, 0, 1760, 900), BG, pointer=True),
             image("HeaderBand", (0, 0, 1760, 96), PANEL),
             image("TopRule", (0, 0, 1760, 3), MINT),
             # Compact field-radio mark built from native widgets.
             *[image(f"Signal{i}", (32 + 8*i, 49 - h//2, 5, h), MINT)
               for i, h in enumerate((12, 28, 48, 23, 36, 16))],
             text("Title", (98, 16, 620, 38), "ISU / SURVIVOR", 32),
             text("Subtitle", (100, 54, 696, 24), "Arena setup", 17, MUTED, de="Arena einrichten"),
             image("StatusPill", (830, 26, 838, 44), BG),
             image("StatusDot", (848, 43, 10, 10), MINT),
             text("StatusText", (874, 26, 780, 44), "Ready", 17, de="Bereit")]
    nodes += button("BtnClose", (1684, 26, 44, 44), "X")
    nodes += [image("HeaderRule", (0, 96, 1760, 1), LINE),
              text("GrpRoster", (32, 113, 250, 32), "01   SURVIVORS", 20, MINT, de="01   GRUPPE"),
              text("RosterNote", (292, 114, 1040, 30),
                   "Switching AI off keeps the current settings.", 16, MUTED,
                   de="Beim Ausschalten der KI bleiben die Einstellungen erhalten."),
              text("RowCountText", (1360, 113, 150, 32), "1 / 10", 17, TEXT)]
    nodes += button("BtnAddNpc", (1516, 109, 212, 40), "+ ADD SURVIVOR", ACTIVE, MINT, de="+ NPC HINZUFÜGEN")
    # The extra 24 px belong to the native scrollbar, outside the row controls.
    # ScrollWidget does not enable its vertical bar merely from overflowing content.
    nodes.append(widget("Scroll", "ArenaScroll", (32, 164, 1720, 264),
                        ["clipchildren 1", "ignorepointer 0", "style blank", '"Scrollbar V" 1'],
                        [widget("Frame", "RowsHost", (0, 0, 1696, 264), ["clipchildren 0", "ignorepointer 1"])]))
    # In a solo roster, use the two vacant rows for setup information.
    # A single parent switches off before creating the next survivor.
    nodes.append(widget("Frame", "SoloGuide", (32, 274, 1696, 132), ["ignorepointer 1"], [
        image("SoloTop", (0, 0, 1696, 1), LINE),
        image("SoloDivider", (846, 24, 1, 84), LINE),
        text("SoloAccessLabel", (12, 22, 810, 22), "MODEL ACCESS", 15, MUTED, de="MODELLZUGANG"),
        text("SoloAccess", (12, 47, 810, 34), "", 21, TEXT),
        text("SoloAccessNote", (12, 84, 810, 24), "", 16, MUTED),
        text("SoloRoutineLabel", (868, 22, 806, 22), "LOCAL SURVIVAL", 15, MUTED, de="LOKALE VERSORGUNG"),
        text("SoloRoutine", (868, 47, 806, 34), "", 21, TEXT),
        text("SoloRoutineNote", (868, 84, 806, 24), "", 16, MUTED)]))
    nodes.append(image("SettingsRule", (32, 446, 1696, 1), LINE))
    sections = [("Round", 32, "02   SESSION", "02   SPIELRUNDE"),
                ("Behavior", 460, "03   BEHAVIOUR", "03   VERHALTEN"),
                ("Controls", 888, "04   CONTROLS", "04   STEUERUNG"),
                ("Audio", 1316, "05   AUDIO & DISPLAY", "05   AUDIO & ANZEIGE")]
    for name, x, title, german in sections:
        nodes.append(text("Grp" + name, (x, 451, 412, 34), title, 18, MINT, de=german))
    fields = [
        (32, "LblMode", "Game mode", "Spielmodus", "BtnMode", "Cooperative"),
        (32, "LblSpawn", "Starting position", "Startposition", "BtnSpawn", "Separate"),
        (32, "LblCamp", "Set camp at your position", "Lager auf eigene Position setzen", "BtnCamp", "4234 / 8512"),
        (32, "LblMission", "Mission", "Mission", "MissionHead", "No mission"),
        (460, "LblIdle", "Routine check interval", "Abstand der Routineprüfungen", "IdleHead", "120 s"),
        (460, "LblTurns", "Decision limit per turn", "Entscheidungen pro Zug", "TurnsHead", "10 decisions"),
        (460, "LblPatrol", "Patrols after server restart", "Patrouillen ab Serverneustart", "BtnPatrol", "OFF"),
        (460, "LblOrch", "Group coordination", "Gruppenkoordination", "BtnOrch", "OFF"),
        (888, "LblTarget", "Send commands to", "Befehle richten an", "BtnTarget", "Targeted NPC"),
        (888, "LblKeyStop", "Hold position", "Anhalten", "KeyStopHead", "Num 5"),
        (888, "LblKeyGoto", "Move to target", "Zum Zielpunkt", "KeyGotoHead", "Num 0"),
        (888, "LblKeyRadial", "Command wheel", "Befehlsrad", "KeyRadialHead", "Num ,"),
        (1316, "LblMic", "Microphone", "Mikrofon", "BtnMic", "ON"),
        (1316, "LblComic", "Speech bubbles", "Sprechblasen", "BtnComic", "ON"),
        (1316, "LblHud", "Squad display (HUD)", "Gruppenanzeige (HUD)", "BtnHud", "RIGHT"),
        (1316, "LblNpcTts", "NPC radio voices", "NPC-Funkstimmen", "BtnNpcTts", "OFF"),
    ]
    for index, (x, label_id, english, german, button_id, value) in enumerate(fields):
        y = 489 + (index % 4) * 62
        nodes.append(text(label_id, (x, y, 412, 21), english, 16, MUTED, de=german))
        nodes += button(button_id, (x, y + 22, 412, 36), value)
    nodes += [text("ModeNote", (32, 740, 412, 23), "Work together and survive as a team.", 15, MUTED,
                   de="Zusammenarbeiten und als Team überleben."),
              text("OrchNote", (460, 740, 412, 23), "When enabled, the group shares reports.", 15, MUTED,
                   de="Bei aktiver Koordination teilt die Gruppe Meldungen."),
              text("ControlsNote", (888, 740, 412, 23), "Click a key to change its assignment.", 15, MUTED,
                   de="Klicke auf eine Taste, um sie neu zuzuweisen."),
              text("NpcTtsNote", (1316, 740, 412, 23), "Only available in developer mode.", 15, MUTED,
                   de="Nur im Entwicklermodus verfügbar."),
              image("FooterBand", (0, 776, 1760, 124), PANEL),
              image("FooterRule", (0, 776, 1760, 1), LINE),
              text("CostLabel", (32, 792, 530, 20), "SESSION COST", 15, MUTED, de="RUNDENKOSTEN"),
              text("CostText", (32, 814, 530, 28), "No cost recorded yet", 18, de="Noch keine Kosten erfasst"),
              image("FooterSplit", (590, 794, 1, 48), LINE),
              text("ActiveLabel", (620, 792, 548, 20), "ACTIVE SURVIVORS", 15, MUTED, de="AKTIVE NPCs"),
              text("ActiveSummary", (620, 814, 570, 28), "", 18, TEXT)]
    nodes += button("BtnStop", (1200, 792, 176, 52), "STOP", "0.255 0.132 0.145 1", "1 0.663 0.608 1", de="STOPP")
    nodes += button("BtnStart", (1392, 792, 336, 52), "START CO-OP", MINT, "0.020 0.098 0.094 1")
    nodes += [text("HintLine1", (32, 858, 1696, 24),
                   "Insert closes the menu     /     Right-click camp to reset it     /     Your settings stay selected during this session.", 15, MUTED,
                   de="Einfg schließt das Menü     /     Rechtsklick auf das Lager setzt es zurück     /     Die Auswahl bleibt in dieser Sitzung erhalten."),
              widget("Frame", "DdPopup", (0, 0, 320, 36), ["visible 0", "priority 200", "clipchildren 0"])]
    return widget("Frame", "IsuArenaRoot", (0, 0, 1760, 900),
                  ["clipchildren 0", "halign center_ref", "valign center_ref"], nodes)


def row():
    nodes = [image("RowCard", (0, 0, 1696, 80), PANEL),
             image("RowAccent", (0, 0, 5, 80), MINT)]
    # Captions and their controls share the exact same subtree and geometry.
    # No detached table header can drift when the engine scales a new row.
    for name, x, width, en, de in [
        ("Active", 12, 52, "AI", "KI"), ("Name", 76, 176, "NAME", "NAME"),
        ("Provider", 268, 188, "PROVIDER", "ANBIETER"), ("Model", 464, 272, "MODEL", "MODELL"),
        ("Role", 744, 160, "ROLE", "ROLLE"), ("Loadout", 912, 192, "LOADOUT", "AUSRÜSTUNG"),
        ("Voice", 1112, 168, "VOICE", "STIMME"), ("Lang", 1288, 164, "LANGUAGE", "SPRACHE"),
        ("Live", 1460, 176, "STATUS", "ZUSTAND")]:
        nodes.append(text("RowLbl" + name, (x, 6, width, 21), en, 15, MUTED, de=de))
    nodes += button("BtnAgent", (12, 32, 52, 36), "ON", ACTIVE, MINT)
    nodes += [image("NameBg", (76, 32, 176, 36)),
              widget("EditBox", "EditName", (80, 32, 168, 36),
                     ['text ""', f"font {FONT}", '"exact text" 1', '"exact text size" 16', f"color {TEXT}"])]
    for name, x, width in [("Provider", 268, 188), ("Model", 464, 272),
                           ("Role", 744, 160), ("Loadout", 912, 192),
                           ("Voice", 1112, 168), ("Lang", 1288, 164)]:
        nodes += button(name + "Head", (x, 32, width, 36))
    nodes.append(text("LiveText", (1460, 32, 176, 36), "Ready", 16, MUTED, de="Bereit"))
    nodes += button("BtnRemove", (1648, 32, 32, 36), "X", FIELD, MUTED)
    return widget("Frame", "IsuArenaRow", (0, 0, 1696, 80), ["clipchildren 0"], nodes)


def write_translations():
    source = ['// Generated by tools/build_arena_layout.py. UTF-8; German glyphs are intentional.',
              'class IsuArenaText', '{', '\tstatic void Apply(Widget root)', '\t{']
    for name, (en, de) in TRANSLATIONS.items():
        args = ', '.join(json.dumps(v, ensure_ascii=False) for v in (name, en, de))
        source.append('\t\tLabel(root, ' + args + ');')
    source += ['\t}', '', '\tstatic void Label(Widget root, string name, string english, string german)',
               '\t{', '\t\tif (!root) return;', '\t\tWidget w = root.FindAnyWidget(name);',
               '\t\tTextWidget label = TextWidget.Cast(w);', '\t\tButtonWidget button = ButtonWidget.Cast(w);',
               '\t\tif (label) label.SetText(IsuUiText.Choose(english, german));',
               '\t\tif (button) button.SetText(IsuUiText.Choose(english, german));', '\t}', '}']
    source.pop()  # class closing brace; append choice translations
    source += ['', '\tstatic void ApplyChoices()', '\t{']
    for name, (english, german) in CHOICES.items():
        assert len(english) == len(german)
        for index, (en, de) in enumerate(zip(english, german)):
            args = ', '.join(json.dumps(v, ensure_ascii=False) for v in (en, de))
            source.append(f'\t\tIsuArenaMenu.{name}.Set({index}, IsuUiText.Choose({args}));')
    source += ['\t}', '}']
    (GUI.parent / 'scripts/5_Mission/IsuVoice/IsuArenaText.c').write_text('\n'.join(source) + '\n', encoding='utf-8')
    (GUI / 'isu_arena_translations.json').write_text(json.dumps(TRANSLATIONS, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def dropdown():
    return widget("Button", "IsuDdItem", (0, 0, 320, 36),
                  ['style Empty', 'text ""', f"font {FONT}"],
                  [image("DdItemBg", (0, 0, 320, 36), FIELD),
                   image("DdSelection", (0, 0, 4, 36), MINT),
                   text("DdItemLabel", (12, 0, 296, 36), "", 16)])


if __name__ == "__main__":
    for name, content in [("isu_arena_menu.layout", menu()),
                          ("isu_arena_row.layout", row()),
                          ("isu_dd_item.layout", dropdown())]:
        path = GUI / name
        path.write_text(content + "\n", encoding="utf-8")
        print(path)

    write_translations()
