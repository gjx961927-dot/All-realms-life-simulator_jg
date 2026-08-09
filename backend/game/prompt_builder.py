"""提示词组装：规则书 + 当前状态 + 历史 + 玩家行动。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

RULES_PATH = Path(__file__).resolve().parent.parent / "prompts" / "system_prompt.txt"
_SYSTEM = RULES_PATH.read_text(encoding="utf-8")


def system_prompt() -> str:
    return _SYSTEM


def state_summary(state: dict) -> str:
    c = state["character"]
    rings = "；".join(
        f"第{r['slot']}环·{r['years']}年·{r['beast']}" for r in state["soul_rings"]
    ) or "无魂环"
    aff = "，".join(f"{k}{v}" for k, v in sorted(
        state["affection"].items(), key=lambda x: -x[1]) if v)
    res = state["resources"]
    return (
        f"姓名：{c['name']} | 性别：{c['gender']} | 年龄：{c['age']} | 魂力：{c['soul_level']}级\n"
        f"武魂：{c['wuhun']}（{c['wuhun_type']}）| 先天魂力：{c['innate_soul_power']}\n"
        f"天赋档：{c['talent_tier']} | 出身：{c['origin']} | 秘密：{c['secret'] or '无'}\n"
        f"所在地：{state['location']['place']} | 时间：{state['location']['date']}（{state['location']['season']}）\n"
        f"魂环配置：{rings}\n"
        f"财富：{res['gold']}金 {res['silver']}银 {res['copper']}铜\n"
        f"势力声望：{state['faction']}\n"
        f"好感度：{aff or '无'}\n"
        f"道具：{state['inventory']}\n"
        f"笔记：{state['notes']}\n"
        f"游玩方向：{state['meta']['direction']} | 时间线绑定：{state['meta']['timeline_binding']}"
    )


def _history_messages(history: list[str], limit: int = 60) -> list[dict]:
    msgs = []
    for line in history[-limit:]:
        try:
            entry = json.loads(line)
            if entry.get("role") in ("user", "assistant"):
                msgs.append({"role": entry["role"], "content": entry["content"]})
        except json.JSONDecodeError:
            continue
    return msgs


def build_narrative_messages(state: dict, history: list[str], player_action: str) -> list[dict]:
    msgs = [{"role": "system", "content": _SYSTEM}]
    msgs.append({"role": "system", "content": "【当前状态】\n" + state_summary(state)})
    msgs.extend(_history_messages(history))
    msgs.append({"role": "user", "content": f"【你的行动】\n{player_action}\n\n（请按叙述规则续写世界，结尾给出选项）"})
    return msgs


def build_opening_messages(state: dict, archive: dict) -> list[dict]:
    msgs = [{"role": "system", "content": _SYSTEM}]
    msgs.append({"role": "system", "content": "【新角色状态】\n" + state_summary(state)})
    msgs.append({"role": "user", "content":
        f"新玩家已创建角色，档案卡：{json.dumps(archive, ensure_ascii=False)}。\n"
        "请写出这场斗罗大陆之行的开场白：交代当前地点、季节、出场人物或氛围，"
        "让玩家感受到自己是谁、身在何处，结尾给出 3-4 个行动选项。"
        "若玩家选择的是原创/穿越/重生身份，请在叙述中自然体现。\n"
        "请以【地点·场景·季节·时段】开头。"})
    return msgs


def build_settle_messages(state: dict, history: list[str], narrative: str) -> list[dict]:
    msgs = [{"role": "system", "content": _SYSTEM}]
    msgs.append({"role": "system", "content": "【当前状态】\n" + state_summary(state)})
    msgs.extend(_history_messages(history))
    msgs.append({"role": "user", "content":
        f"刚才的叙述如下：\n{narrative}\n\n"
        "请作为结算引擎输出本轮 JSON 结算（选项 + state_delta + notes + event）。"
        "state_delta 必须与叙述一致，例如叙述中花了钱、提升了等级、改了地点、加了好感，都要如实反映。"})
    return msgs
