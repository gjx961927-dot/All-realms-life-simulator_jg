"""提示词组装：规则书 + 当前状态 + 历史 + 玩家行动。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import worlds

RULES_PATH = Path(__file__).resolve().parent.parent / "prompts" / "system_prompt.txt"
_SYSTEM = RULES_PATH.read_text(encoding="utf-8")
_DOULUO = worlds.get_world("douluo")  # 无 world 时的默认规则书来源


def system_prompt(world: dict | None = None) -> str:
    """规则书全文：有世界取世界 rulebook，否则魂兽大陆默认。"""
    if isinstance(world, dict) and world.get("rulebook"):
        return world["rulebook"]
    return _SYSTEM


def _world_or_douluo(world: dict | None) -> dict:
    return world if isinstance(world, dict) else _DOULUO


def _label_map(world: dict) -> dict:
    """creation_schema 字段 key → 中文 label，供通用摘要美化显示。"""
    labels: dict[str, str] = {}
    for step in world.get("creation_schema", {}).get("steps", []):
        for f in step.get("fields", []):
            if f.get("key"):
                labels[f["key"]] = f.get("label") or f["key"]
    return labels


def _generic_summary(state: dict, world: dict) -> str:
    c = state["character"]
    labels = _label_map(world)
    lines = []
    for k, v in c.items():
        if isinstance(v, list):
            v = "、".join(v)
        if v in (None, "", [], ()):
            continue
        label = labels.get(k, k)
        lines.append(f"{label}：{v}")
    lines.append(f"所在地：{state['location']['place']} | 时间：{state['location']['date']}（{state['location']['season']}）")
    res = state["resources"]
    if res:
        lines.append("资源：" + "，".join(f"{k}{v}" for k, v in res.items() if v != 0))
    st = state.get("stats", {})
    if st:
        lines.append("属性：" + "，".join(f"{k}{v}" for k, v in st.items() if v != 0))
    aff = "，".join(f"{k}{v}" for k, v in sorted(
        state["affection"].items(), key=lambda x: -x[1]) if v)
    if aff:
        lines.append(f"好感度：{aff}")
    if state["faction"]:
        f = "，".join(f"{k}{v}" for k, v in state["faction"].items() if v)
        if f:
            lines.append(f"势力声望：{f}")
    lines.append(f"道具：{state['inventory']}")
    if state["notes"]:
        lines.append(f"笔记：{state['notes']}")
    npc_txt = _npcs_summary(state)
    if npc_txt:
        lines.append(npc_txt)
    return "\n".join(lines)


_REALM_NAMES = {1: "吐纳", 2: "交感", 3: "天人", 4: "化羽", 5: "地君", 6: "天君", 7: "无上"}

# 太上浮黎：炼气→合道 七境
_TAISHANG_REALMS = {1: "炼气", 2: "筑基", 3: "金丹", 4: "元婴", 5: "化神", 6: "炼虚", 7: "合道"}


def _taishangfuli_summary(state: dict) -> str:
    c = state["character"]
    realm = int(c.get("realm", 1))
    realm_name = _TAISHANG_REALMS.get(realm) or f"未知（{realm}）"
    stats = state.get("stats", {})
    aff = "，".join(f"{k}{v}" for k, v in sorted(
        state["affection"].items(), key=lambda x: -x[1]) if v)
    return (
        f"姓名：{c['name']} | 性别：{c['gender']} | 年龄：{c['age']} | 身份：{c.get('identity', '?')}\n"
        f"境界：{realm_name}（{realm}/7）| 灵根：{c.get('root') or '?'} | 修炼方向：{c.get('direction') or '?'}\n"
        f"灵力：{stats.get('灵力', 0)} | 神识：{stats.get('神识', 0)} | 体魄：{stats.get('体魄', 0)}\n"
        f"特质：{'、'.join(c.get('traits') or []) or '无'} | 出身：{c.get('origin') or '无'} | 秘密：{c.get('secret') or '无'}\n"
        f"所在地：{state['location']['place']} | 时间：{state['location']['date']}（{state['location']['season']}）\n"
        f"灵石：{state['resources'].get('灵石', 0)}\n"
        f"势力声望：{state['faction']}\n"
        f"好感度：{aff or '无'}\n"
        f"道具：{state['inventory']}\n"
        f"笔记：{state['notes']}\n"
        f"游玩方向：{state['meta']['direction']} | 时间线绑定：{state['meta']['timeline_binding']}"
        + _npcs_summary(state)
    )


def _wanwusheng_summary(state: dict) -> str:
    c = state["character"]
    realm = int(c.get("realm", 1))
    realm_name = _REALM_NAMES.get(realm, realm)
    stats = state.get("stats", {})
    aff = "，".join(f"{k}{v}" for k, v in sorted(
        state["affection"].items(), key=lambda x: -x[1]) if v)
    return (
        f"姓名：{c['name']} | 性别：{c['gender']} | 年龄：{c['age']} | 复苏前职业：{c.get('identity', '?')}\n"
        f"境界：{realm_name}（{realm}/7）| 灵力：{stats.get('灵力', 0)} | 神识：{stats.get('神识', 0)} | 体魄：{stats.get('体魄', 0)}\n"
        f"特质：{'、'.join(c.get('traits') or []) or '无'} | 秘密：{c.get('secret') or '无'}\n"
        f"所在地：{state['location']['place']} | 时间：{state['location']['date']}（{state['location']['season']}）\n"
        f"财富：{state['resources'].get('元', 0)} 元\n"
        f"势力声望：{state['faction']}\n"
        f"好感度：{aff or '无'}\n"
        f"道具：{state['inventory']}\n"
        f"笔记：{state['notes']}\n"
        f"游玩方向：{state['meta']['direction']} | 时间线绑定：{state['meta']['timeline_binding']}"
        + _npcs_summary(state)
    )


def _gebi_summary(state: dict) -> str:
    c = state["character"]
    aff = "，".join(f"{k}{v}" for k, v in sorted(
        state["affection"].items(), key=lambda x: -x[1]) if v)
    stats = state.get("stats", {})
    return (
        f"姓名：{c['name']} | 性别：{c['gender']} | 年龄：{c['age']} | 职业：{c.get('job', '?')}\n"
        f"感情现状：{c.get('status') or '无'} | 心动值：{c.get('heart', 0)}/100\n"
        f"特质：{'、'.join(c.get('traits') or []) or '无'} | 执念：{c.get('secret') or '无'}\n"
        f"所在地：{state['location']['place']} | 时间：{state['location']['date']}（{state['location']['season']}）\n"
        f"存款：{state['resources'].get('元', 0)} 元 | 灵感：{stats.get('灵感', 0)} | 精力：{stats.get('精力', 0)} | 心情：{stats.get('心情', 0)}\n"
        f"好感度：{aff or '无'}\n"
        f"道具：{state['inventory']}\n"
        f"笔记：{state['notes']}\n"
        f"游玩方向：{state['meta']['direction']} | 时间线绑定：{state['meta']['timeline_binding']}"
        + _npcs_summary(state)
    )


def _douluo_summary(state: dict) -> str:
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
        + _npcs_summary(state)
    )


def _npcs_summary(state: dict) -> str:
    """NPC 角色档案摘要（完整结构化信息），供 AI 感知。"""
    npcs = state.get("npcs", {})
    if not npcs:
        return ""
    lines = ["", "【已知 NPC 角色档案】"]
    for name, prof in sorted(npcs.items()):
        age = prof.get("age", "")
        gender = prof.get("gender", "")
        bg = prof.get("background", prof.get("description", ""))  # 兼容旧 description 字段
        basic = f"{gender} {age}岁" if gender or age else ""
        if bg:
            basic = f"{basic} · {bg}" if basic else bg
        lines.append(f"- {name}：{basic}" if basic else f"- {name}")
        if prof.get("personality"):
            lines.append(f"  性格：{'、'.join(prof['personality'])}")
        if prof.get("strength"):
            lines.append(f"  实力：{prof['strength']}")
        if prof.get("affection"):
            lines.append(f"  好感：{prof['affection']}")
        if prof.get("preferences"):
            lines.append(f"  喜好：{prof['preferences']}")
        if prof.get("customNotes"):
            lines.append(f"  ⚠️ 玩家备注（最高优先级）：{prof['customNotes']}")
        if prof.get("first_met"):
            lines.append(f"  初遇：{prof['first_met']}")
    return "\n".join(lines)


def state_summary(state: dict, world: dict | None = None) -> str:
    """按世界类型渲染状态摘要：魂兽大陆走专属格式，其余走通用模板。"""
    world = _world_or_douluo(world)
    s = world.get("summary")
    if s == "douluo":
        return _douluo_summary(state)
    if s == "wanwusheng":
        return _wanwusheng_summary(state)
    if s == "gebi":
        return _gebi_summary(state)
    if s == "taishangfuli":
        return _taishangfuli_summary(state)
    return _generic_summary(state, world)


def _history_messages(history: list[str], limit: int = 60,
                      token_budget: int = 20000) -> list[dict]:
    """历史消息：按条数与估算 token 双重上限裁剪，防止高档位长叙述把上下文撑爆。

    DeepSeek chat 上下文 64K：规则书 + 状态 ≈ 3K，当前叙述 + 选项 ≈ 3-4K，
    剩余给历史。按"1 中文字 ≈ 1.3 token"估算，从最新往旧累计到 budget 即停，
    保留的条目仍是旧→新的时间顺序。
    """
    msgs = []
    for line in history[-limit:]:
        try:
            entry = json.loads(line)
            if entry.get("role") in ("user", "assistant"):
                msgs.append({"role": entry["role"], "content": entry["content"]})
        except json.JSONDecodeError:
            continue
    # 从最新往旧裁剪
    msgs.reverse()
    kept, used = [], 0
    for m in msgs:
        est = max(1, int(len(m.get("content", "")) * 1.3))
        if used + est > token_budget:
            break
        kept.append(m)
        used += est
    kept.reverse()
    return kept


def _append_length_hint(text: str, chars: int | None) -> str:
    """自由度字数要求：显式给出 ±15% 区间（max_tokens 只是硬上限，指令才引导长度）。

    规则书把每轮叙述固定为 150-250 字，会压制高档位——故本指令显式声明
    覆盖规则书的字数限制，并以本要求为准。实测：模型自然篇幅约 1500 字，
    仅靠"宁多勿少"会让中档位鼓包、高档位飘忽，故对高档位改用结构性指令
    （至少 5 段展开）——具体结构比抽象字数更可控。
    """
    if chars:
        lo = max(int(chars * 0.85), 120)
        hi = int(chars * 1.15)
        text += (f"\n【字数要求】本回合叙述应约为 {chars} 字，字数须在 {lo}～{hi} 字之间，"
                 f"尽量靠近 {chars} 字。\n"
                 f"（本字数要求优先，覆盖规则书中的 150-250 字固定叙述限制，以本要求为准。）")
        if chars >= 1500:
            text += (f"\n请将叙述分成至少 5 个自然段逐段展开（环境→人物→行动→对白→心理→收束），"
                     f"写足 {lo} 字再收尾，宁可偏长不要偏短。")
    return text


def build_narrative_messages(state: dict, history: list[str], player_action: str,
                             chars: int | None = None, world: dict | None = None) -> list[dict]:
    world = _world_or_douluo(world)
    msgs = [{"role": "system", "content": system_prompt(world)}]
    msgs.append({"role": "system", "content": "【当前状态】\n" + state_summary(state, world)})
    msgs.extend(_history_messages(history))
    user = (
        f"【你的行动】\n{player_action}\n\n"
        "请按叙述规则续写世界。正文必须是一段连贯的叙述文字（场景、人物、行动、对白），"
        "至少 120 字；严禁把'叙述'、'……'等占位词或纯粹的选项清单当作正文——"
        "本轮的 3-4 个行动选项由结算引擎在本回合稍后单独生成，你只需把正文写足写好。"
    )
    msgs.append({"role": "user", "content": _append_length_hint(user, chars)})
    return msgs


def build_opening_messages(state: dict, archive: dict, chars: int | None = None,
                           world: dict | None = None) -> list[dict]:
    world = _world_or_douluo(world)
    msgs = [{"role": "system", "content": system_prompt(world)}]
    msgs.append({"role": "system", "content": "【新角色状态】\n" + state_summary(state, world)})
    if world.get("summary") == "douluo":
        user = (
            f"新玩家已创建角色，档案卡：{json.dumps(archive, ensure_ascii=False)}。\n"
            "请写出这场魂兽大陆之行的开场白：交代当前地点、季节、出场人物或氛围，"
            "让玩家感受到自己是谁、身在何处，结尾给出 3-4 个行动选项。"
            "正文必须是一段连贯的叙述文字，严禁把'叙述'、'……'等占位词或纯粹的选项清单"
            "当作正文——本轮的 3-4 个行动选项由结算引擎在本回合稍后单独生成，你只需写足正文。"
            "若玩家选择的是原创/穿越/重生身份，请在叙述中自然体现。\n"
            "请以【地点·场景·季节·时段】开头。"
        )
    else:
        user = (
            f"新玩家已创建角色，档案卡：{json.dumps(archive, ensure_ascii=False)}。\n"
            f"请写出这场{world.get('name', '未知世界')}之行的开场白：交代当前地点、季节、"
            "出场人物或氛围，让玩家感受到自己是谁、身在何处。正文必须是一段连贯的叙述文字，"
            "至少 120 字；严禁把'叙述'、'……'等占位词或纯粹的选项清单当作正文——"
            "本轮的 3-4 个行动选项由结算引擎在本回合稍后单独生成，你只需把正文写足写好。\n"
            "请以【地点·场景·季节·时段】开头。"
        )
    msgs.append({"role": "user", "content": _append_length_hint(user, chars)})
    return msgs


def build_settle_messages(state: dict, history: list[str], narrative: str,
                          world: dict | None = None) -> list[dict]:
    world = _world_or_douluo(world)
    msgs = [{"role": "system", "content": system_prompt(world)}]
    msgs.append({"role": "system", "content": "【当前状态】\n" + state_summary(state, world)})
    msgs.extend(_history_messages(history))
    # 按世界实际字段构造一个嵌套 state_delta 示例：退化规则书没有输出契约时，模型会
    # 把资源/属性/好感名平铺到顶层（如 {"灵石": -10}），validate_delta 无法识别、状态静默丢失。
    st = world.get("state_template", {}) or {}
    res_n = list((st.get("resources") or {}).keys())
    stat_n = list((st.get("stats") or {}).keys())
    aff_n = list(st.get("affection_chars") or []) or list((state.get("affection") or {}).keys())
    ex = [f'"resources": {{"{res_n[0]}": -10}}'] if res_n else []
    if stat_n:
        ex.append(f'"stats": {{"{stat_n[0]}": 1}}')
    if aff_n:
        ex.append(f'"affection": {{"{aff_n[0]}": 5}}')
    ex_str = ", ".join(ex) + (", " if ex else "") + '"location": "新地点", "date": "第X年X月"'

    msgs.append({"role": "user", "content":
        f"刚才的叙述如下：\n{narrative}\n\n"
        "请作为结算引擎输出本轮 JSON 结算（options + state_delta + notes + event）。"
        "选项要求：\n"
        "- options 必须给出 3-4 个不同的行动选项，label 用 A/B/C/D，text 为完整的中文行动描述（带情绪/代价暗示）。\n"
        "- options 字段必不可少且优先于任何规则书中的输出格式规定——本指令为准，规则书若与之一致则照做，若冲突则按本指令输出。\n"
        "- 系统推荐：结合世界大纲/正典与玩家当前行为路径，判定其中最符合剧情走向的一个选项，"
        "给该选项加 \"recommended\": true（有且仅有一个）。\n"
        f"- state_delta 必须用嵌套结构，例如 {{ {ex_str} }}。资源/属性/好感名只能出现在对应嵌套键里，"
        "严禁平铺到顶层（如 {\"灵石\": -10} 是错误格式）。state_delta 必须与叙述一致，"
        "例如叙述中花了钱、提升了等级、改了地点、加了好感，都要如实反映。"})
    return msgs
