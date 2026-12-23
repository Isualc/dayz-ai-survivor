"""Agree on a living squad member as a rendezvous without another model call."""

import math
import time

import bridge
import foraging


def _squad(own_id, state, now):
    """Only use the opt-in orchestrator's current, same-world roster."""
    world = (state.get("world") or {}).get("map_id")
    if not world:
        return []
    agents, _ = bridge.squad_members(own_id, state, now)
    return [a for a in agents if a.get("online") and a.get("alive")
            and a.get("spawned") and a.get("id") and a.get("name")
            and foraging.valid_destination(state, a.get("x"), a.get("z"))]


def meeting_point(own_id, state, *, local=False, now=None):
    """Prefer a compact group over an isolated member. Everyone sees the
    same ordering, so two separated clusters won't run past one another.
    Explicit regroup can also use named allies visible in the local scan.
    """
    npc = (state or {}).get("npc") or {}
    if not npc.get("alive") or npc.get("br_mode") or npc.get("unconscious"):
        return None
    rows = _squad(own_id, state, time.time() if now is None else now)
    if local and not any(a["id"] != own_id for a in rows):
        rows = [dict(id=e["name"], name=e["name"], x=e["x"], z=e["z"])
                for e in state.get("nearby", []) if e.get("kind") == "ai"
                and e.get("name") and e.get("name") != npc.get("name")
                and foraging.valid_destination(state, e.get("x"), e.get("z"))]
    rows = [a for a in rows if not any(a.get(k) for k in (
        "fighting", "in_vehicle", "unconscious", "threat", "combat_near"))]
    if not rows:
        return None

    def rank(a):
        neighbours = sum(math.hypot(float(a["x"])-float(b["x"]), float(a["z"])-float(b["z"])) <= 80
                         for b in rows)
        return (-neighbours, not a.get("following"), str(a["id"]))

    candidates = [a for a in rows if a["id"] != own_id] if local else rows
    if not candidates:
        return None
    chosen = min(candidates, key=rank)
    if chosen["id"] == own_id:
        return None
    if not local and rank(chosen)[0] == -1 and not chosen.get("following"):
        return None  # a lone scout is not a group
    dx = float(chosen["x"]) - npc["pos_x"]
    dz = float(chosen["z"]) - npc["pos_z"]
    return {"name": chosen["name"], "distance": math.hypot(dx, dz),
            "direction": bridge._compass(dx, dz), "dx": dx, "dz": dz}


def return_leg(own_id, state, now):
    """One bounded step after a co-op supply trip. Resolve the next one afresh."""
    npc = state["npc"]
    if (str((state.get("command") or {}).get("id", "")).startswith("player_")
            or any(npc.get(k) for k in ("following", "in_vehicle", "bleeding", "fighting"))):
        return None
    group = meeting_point(own_id, state, now=now)
    if not group or group["distance"] <= 45:
        return None
    length = min(120, group["distance"] - 20)
    scale = length / group["distance"]
    x, z = foraging.bound_target(state, npc["pos_x"] + group["dx"] * scale,
                                 npc["pos_z"] + group["dz"] * scale)
    return x, z, group["name"]
