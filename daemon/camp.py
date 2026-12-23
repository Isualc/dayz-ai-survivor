"""Ground camp descriptions in this NPC's latest local sensor readings."""

import math
import re


_TENTS = {
    "packed": "verpackt am Boden, nicht aufgebaut, kein Depot",
    "closed": "aufgebaut, alle Eingänge geschlossen",
    "open": "aufgebaut, mindestens ein Eingang offen",
    "shelter": "aufgebauter Unterstand ohne Tür",
}


def _tent(e):
    # Older bridges reported even a packed LargeTent as an ordinary item.
    return e.get("kind") == "tent" or (e.get("kind") == "item" and
            re.match(r"^(large|medium|car|party)tent(?:_|$)", e.get("classname") or "", re.I))


def description(e):
    if _tent(e):
        state = e.get("tent_state")
        status = _TENTS.get(state, "Aufbau und Eingang unbekannt")
        if state == "packed":
            return status
        if (state in ("open", "shelter") and e.get("cargo_checked")
                and isinstance(e.get("cargo"), int) and e["cargo"] >= 0):
            return f"{status}, Stauraum geprüft ({e['cargo']} Gegenstände)"
        return status + ", Inhalt ungeprüft"
    if e.get("kind") == "fire_burning":
        return "Feuer brennt"
    if e.get("kind") == "fire":
        return "Feuerstelle, brennt nicht"
    return ""


def _live(state):
    npc = (state or {}).get("npc") or {}
    return bool(npc.get("alive") and not npc.get("unconscious"))


def _near(e, point, radius):
    if point is None:
        return True
    try:
        return math.hypot(e["x"] - point[0], e["z"] - point[1]) <= radius
    except (TypeError, KeyError):
        return False


def report(state, point=None):
    """The search is capped. Missing readings never prove an absence."""
    if not _live(state):
        return "Keine aktuelle Beobachtung von Zelt oder Feuer."
    rows = [e for e in state.get("nearby", []) if _near(e, point, 30) and description(e)]
    rows.sort(key=lambda e: e.get("distance", 9999))
    tents = [e for e in rows if _tent(e)]
    fires = [e for e in rows if e.get("kind") == "fire_burning"]
    cold = [e for e in rows if e.get("kind") == "fire"]

    def show(e):
        return f"{e.get('classname', '')} ({e.get('distance', 0):.0f} m) {description(e)}"

    loc = "Treffpunkt" if point else "Umgebung"
    parts = [show(e) for e in tents[:2]] or ["Kein Zelt bestätigt"]
    parts.extend(show(e) for e in cold[:1])
    parts.append(show(fires[0]) if fires else "Kein brennendes Feuer bestätigt")
    return f"{loc} laut aktuellem Sensor – " + ". ".join(parts) + "."


def wake_hint(state, point, message):
    """Only add a reminder near camp, around objects or for relevant events."""
    if not _live(state):
        return ""
    npc = state["npc"]
    if point and _near({"x": npc.get("pos_x"), "z": npc.get("pos_z")}, point, 55):
        return report(state, point)
    if any(description(e) for e in state.get("nearby", [])) or re.search(
            r"zelt|lagerfeuer|feuerstelle|campfire|\btent\b", message, re.I):
        return report(state)
    return ""


# Restrict only explicit, present-tense statements. Leave questions, plans,
# past experiences and requests to set up camp alone.
_CLAIMS = {
    "open": r"\b(?:zelt(?:eingang)?|tent)\s+(?:(?:ist|steht|is)\s+)?(?:noch |schon )?(?:geöffnet|offen|open)\b"
            r"|\b(?:offene[snm]?|geöffnete[snm]?|open)\s+(?:zelt|tent)\b",
    "closed": r"\b(?:zelt(?:eingang)?|tent)\s+(?:ist|is)\s+(?:geschlossen|zu|closed)\b",
    "pitched": r"\b(?:zelt|lager) (?:steht\b|ist (?:schon )?aufgebaut)|\b(?:im|ins) zelt\b"
               r"|\b(?:aufgebautes zelt|tent is (?:up|pitched)|steht (?:ein|das) zelt)\b",
    "empty": r"\b(?:zelt|tent)\s+(?:ist|is)\s+(?:noch |ganz |schon |komplett )?(?:leer|empty)\b",
    "burning": r"\b(?:lager)?feuer (?:brennt|lodert|wärmt)|\b(?:am|ans|ums) (?:lager)?feuer\b"
               r"|\b(?:sehe|seht|haben|gibt|brennt|ist)\s+(?:(?:es|hier|dort|da|ein|das|noch) )*(?:lager)?feuer\b"
               r"|\b(?:brennende[snm]? (?:lager)?feuer|lagerfeuer (?:ist )?(?:an|entzündet|angezündet))\b"
               r"|\b(?:camp)?fire is (?:lit|burning)\b",
}
_CLAIMS = {key: re.compile(value, re.I) for key, value in _CLAIMS.items()}


def claims(text):
    result = set()
    for sentence in re.findall(r"[^.!?\n]+[.!?]?", text.lower()):
        if sentence.endswith("?") or re.search(
                r"\b(?:wenn|falls|würde|könnte|werde|später|gestern|damals|"
                r"vielleicht|hoffentlich|sobald|if|yesterday)\b", sentence):
            continue
        for clause in sentence.split(","):
            if not re.search(r"\b(?:kein\w*|nicht|ob|soll|not|no|will)\b", clause):
                result.update(key for key, rx in _CLAIMS.items() if rx.search(clause))
    return result


def check(state, requested, point=None):
    if not requested:
        return ""
    supported = set()
    for e in (state.get("nearby", []) if _live(state) else []):
        if not _near(e, point, 30):
            continue
        if e.get("kind") == "fire_burning":
            supported.add("burning")
        if e.get("kind") == "tent" and e.get("tent_state") in ("open", "closed"):
            supported.update(("pitched", e["tent_state"]))
            if e["tent_state"] == "open" and e.get("cargo_checked") and e.get("cargo") == 0:
                supported.add("empty")
    if requested <= supported:
        return ""
    return ("Nicht gesendet. Diese Lageraussage ist unbestätigt. "
            + report(state, point) + " Bitte nur den bestätigten Zustand melden.")
