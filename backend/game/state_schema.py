"""权威状态模型 + 变动单(delta)校验钳制。后端是唯一账本。"""
from __future__ import annotations

from copy import deepcopy
from typing import Any

# 关键 NPC 好感度预置键
DEFAULT_AFFECTION_CHARS = [
    "唐三", "小舞", "戴沐白", "朱竹清", "奥斯卡", "宁荣荣",
    "弗兰德", "玉小刚", "比比东", "千仞雪", "胡列娜",
]

# 魂环年限上限（第一环→第九环）
RING_YEAR_CAPS = [423, 764, 1760, 5000, 12000, 20000, 50000, 80000, 100000]

TALENT_TIERS = {"凡人档": (1, 3), "普通魂师档": (4, 6), "天才档": (7, 9), "怪物档": (9, 10)}
ORIGIN_GOLD = {"平民": (5, 10), "小家族": (100, 300), "宗门子弟": (500, 800), "孤儿": (2, 5)}


def default_state(archive: dict[str, Any]) -> dict[str, Any]:
    """根据创建档案卡生成初始权威状态。"""
    ch = archive.get("character", {})
    innate = int(ch.get("innate_soul_power", 5))
    origin = ch.get("origin", "平民")
    lo, hi = ORIGIN_GOLD.get(origin, (5, 10))
    gold = int(ch.get("initial_gold", hi))
    return {
        "character": {
            "name": ch.get("name", "无名"), "gender": ch.get("gender", "?"),
            "age": int(ch.get("age", 12)), "wuhun": ch.get("wuhun", "蓝银草"),
            "wuhun_type": ch.get("wuhun_type", "器武魂"),
            "innate_soul_power": innate, "soul_level": innate,
            "talent_tier": ch.get("talent_tier", "普通魂师档"),
            "origin": origin, "background": ch.get("background", ""),
            "family": ch.get("family", ""), "secret": ch.get("secret", ""),
            "traits": ch.get("traits", ""), "personality": ch.get("personality", []),
            "desire_to_grow": int(ch.get("desire_to_grow", 5)),
            "development_direction": ch.get("development_direction", "强攻系"),
        },
        "soul_rings": [],
        "location": {"place": archive.get("start_location", "诺丁城"), "season": "春", "date": "第1年1月"},
        "resources": {"gold": gold, "silver": 0, "copper": 0},
        "affection": {c: 0 for c in DEFAULT_AFFECTION_CHARS},
        "affection_last_seen": {c: 0 for c in DEFAULT_AFFECTION_CHARS},
        "faction": {"武魂殿": 0, "七宝琉璃宗": 0, "史莱克学院": 0, "天斗皇室": 0, "星罗皇室": 0, "中立自由人": 0},
        "inventory": list(ch.get("special_items", [])),
        "notes": [],
        "meta": {
            "turn": 0, "month": 0, "rewind_left": 3, "achievements": [],
            "direction": archive.get("direction", "自由/综合向"),
            "timeline_binding": archive.get("timeline_binding", "半绑定"),
            "session_id": archive.get("session_id", ""),
            "created_at": archive.get("created_at", ""),
        },
    }


def _clamp_int(value, floor=None, ceil=None) -> int:
    try:
        v = int(value)
    except (TypeError, ValueError):
        v = 0
    if floor is not None and v < floor:
        v = floor
    if ceil is not None and v > ceil:
        v = ceil
    return v


def validate_delta(delta: dict, state: dict) -> dict:
    """校验并钳制变动单，返回清洗后的 delta（不直接改 state）。"""
    out = deepcopy(delta)
    res = state["resources"]
    out["gold"] = _clamp_int(delta.get("gold"), floor=-res["gold"])
    out["silver"] = _clamp_int(delta.get("silver"), floor=-res["silver"])
    out["copper"] = _clamp_int(delta.get("copper"), floor=-res["copper"])

    cur = state["character"]["soul_level"]
    if "soul_level" in delta and delta["soul_level"] is not None:
        target = _clamp_int(delta["soul_level"])
        d = max(-2, min(2, target - cur))
        out["soul_level"] = max(state["character"]["innate_soul_power"], cur + d)
    else:
        out.pop("soul_level", None)

    aff = state["affection"]
    out["affection"] = {}
    for name, inc in (delta.get("affection") or {}).items():
        if name in aff:
            out["affection"][name] = max(-100, min(100, aff[name] + _clamp_int(inc)))

    rings = state["soul_rings"]
    if delta.get("soul_ring_add"):
        slot = len(rings) + 1
        if slot <= 9:
            add = dict(delta["soul_ring_add"])
            add["slot"] = slot
            add["years"] = _clamp_int(add.get("years"), floor=0, ceil=RING_YEAR_CAPS[slot - 1])
            add["beast"] = str(add.get("beast", "魂兽"))
            add["skill"] = str(add.get("skill", "未知魂技"))
            add["attribute"] = str(add.get("attribute", "无"))
            out["soul_ring_add"] = add
        else:
            out.pop("soul_ring_add", None)
    else:
        out.pop("soul_ring_add", None)

    out["inventory_add"] = [str(x) for x in delta.get("inventory_add", []) if x]
    out["inventory_remove"] = [str(x) for x in delta.get("inventory_remove", []) if x]
    out["notes_add"] = [str(x) for x in delta.get("notes_add", []) if x]
    out["location"] = str(delta.get("location", state["location"]["place"]))
    out["date"] = str(delta.get("date", state["location"]["date"]))
    out["month_delta"] = _clamp_int(delta.get("month_delta"), floor=0, ceil=24)
    return out
