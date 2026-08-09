"""状态应用引擎：把清洗后的 delta 落账，并驱动被动机制。"""
from __future__ import annotations

import re
from typing import Any

from .state_schema import validate_delta


def _guess_season(date: str) -> str:
    m = re.search(r"(\d{1,2})月", date or "")
    if m:
        mo = int(m.group(1))
        if mo in (12, 1, 2):
            return "冬"
        if 3 <= mo <= 5:
            return "春"
        if 6 <= mo <= 8:
            return "夏"
        return "秋"
    return "春"


def apply_delta(state: dict, raw_delta: dict) -> dict:
    """校验 → 落账 → 好感衰减 → 季节 → 回合自增。就地修改 state。"""
    delta = validate_delta(raw_delta, state)

    res = state["resources"]
    res["gold"] += delta.get("gold", 0)
    res["silver"] += delta.get("silver", 0)
    res["copper"] += delta.get("copper", 0)

    if "soul_level" in delta:
        state["character"]["soul_level"] = delta["soul_level"]

    # 先推进月份，再标记本回合见过的人，避免刚见面的角色被误判为长期未见面
    md = delta.get("month_delta", 0)
    if md > 0:
        state["meta"]["month"] += md

    touched = set()
    for name, val in delta.get("affection", {}).items():
        state["affection"][name] = val
        state["affection_last_seen"][name] = state["meta"]["month"]
        touched.add(name)

    if delta.get("soul_ring_add"):
        state["soul_rings"].append(delta["soul_ring_add"])

    for item in delta.get("inventory_add", []):
        if item not in state["inventory"]:
            state["inventory"].append(item)
    for item in delta.get("inventory_remove", []):
        if item in state["inventory"]:
            state["inventory"].remove(item)
    for note in delta.get("notes_add", []):
        if note not in state["notes"]:
            state["notes"].append(note)

    state["location"]["place"] = delta.get("location", state["location"]["place"])
    state["location"]["date"] = delta.get("date", state["location"]["date"])
    state["location"]["season"] = _guess_season(state["location"]["date"])

    # 好感衰减：本月推进后，未在本回合见面的角色按未见面月数衰减
    if md > 0:
        for name in state["affection"]:
            if name in touched:
                continue
            last = state["affection_last_seen"].get(name, 0)
            gap = state["meta"]["month"] - last
            if gap >= 1:
                state["affection"][name] = max(-100, state["affection"][name] - min(gap, 3))
                state["affection_last_seen"][name] = state["meta"]["month"]

    state["meta"]["turn"] += 1
    return state
