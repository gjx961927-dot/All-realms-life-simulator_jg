"""《万界人生模拟器》后端 — FastAPI 入口。"""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
import uuid
from copy import deepcopy
from urllib.parse import quote
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from openai import OpenAI
from pydantic import BaseModel

from game import activation_codes
from game import exporter
from game import save_manager as sm
from game import worlds
from game.game_engine import apply_delta
from game.novel_parser import extract_text, sample_text, validate_upload_size
from game.prompt_builder import (
    build_narrative_messages, build_opening_messages, build_settle_messages,
    build_unified_messages, build_unified_opening_messages,
    state_summary,
)
from game.state_schema import default_state
from game.world_builder import _friendly_build_error, build_world as _call_build_world

load_dotenv()

app = FastAPI(title="万界人生模拟器 API", version="0.1.0")
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_credentials=True,
    allow_methods=["*"], allow_headers=["*"],
)

_key = os.getenv("DEEPSEEK_API_KEY")
# 服务端 key 可选：未配置时纯 BYOK（每位玩家填自己的 key）。
_client = OpenAI(api_key=_key, base_url="https://api.deepseek.com") if _key else None
MODEL = "deepseek-chat"
# 输出 token 上限：限长既控成本又控延迟——叙述/结算无限长是"生成慢"的主因之一。
NARRATIVE_MAX_TOKENS = 1200
# 结算 JSON 的 max_tokens。实测真实回合（丰富 state_template）结算输出 650~900 字 ≈ 500~680 token，
# 600 上限贴得太紧——模型稍啰嗦就截断成非法 JSON，_call_settle 双次失败后静默落到单选项兜底
# （玩家表现为"只剩一个选项"）。提高到 1200 给足余量，彻底消除截断这条失败路径。
SETTLE_MAX_TOKENS = 1200

# 自由度档位：每回合目标字数 → 叙述 max_tokens 预算（1 中文字 ≈ 1.3 token，留余量）。
# 档位由前端右上角"自由度"按钮设定，随每次 new-game / act 请求下发。
FREEDOM_TIERS = {
    1: {"chars": 200, "max_tokens": 320},
    2: {"chars": 500, "max_tokens": 800},
    3: {"chars": 1000, "max_tokens": 1600},
    4: {"chars": 1500, "max_tokens": 2400},
    5: {"chars": 2000, "max_tokens": 3200},
}
DEFAULT_FREEDOM = 3

# 订阅门禁（微信收款 · 服务器端码池）：
# 码 = 站长用 generate_code.py 一次性生成的 365 个随机码，存在 data/activation_codes.json。
# 一个码对应一年中的一个日子（MM-DD），从对应日起 30 天内任意一天都可以激活；
# 订阅到期日固定为"对应日 + 30 天"（从码的日期起算，而非从激活日起算）。
# 激活后写本机 paid_until 镜像，供后续不带码读取。
SUB_DAYS = 30   # 激活窗口天数：码从对应日起可激活，至对应日 + SUB_DAYS 天到期
FREE_TRIAL_TURNS = int(os.getenv("FREE_TRIAL_TURNS", "5"))   # 未激活可免费试玩的回合数（0 = 纯付费）


def _freedom_tier(freedom) -> dict:
    """自由度 1-5 钳制到合法档位，非法输入回落默认档。"""
    try:
        f = int(freedom)
    except (TypeError, ValueError):
        f = DEFAULT_FREEDOM
    return FREEDOM_TIERS.get(f, FREEDOM_TIERS[DEFAULT_FREEDOM])


def _client_for(api_key: str | None):
    """BYOK：玩家自带 key 时用玩家 key 调 DeepSeek，否则回落服务端 key。"""
    if api_key and api_key.strip():
        return OpenAI(api_key=api_key.strip(), base_url="https://api.deepseek.com")
    if _client is not None:
        return _client
    raise RuntimeError("NO_SERVER_KEY")


def _friendly_err(e: Exception) -> str:
    """把 DeepSeek 错误映射成对玩家友好的中文提示。"""
    if isinstance(e, RuntimeError) and "NO_SERVER_KEY" in str(e):
        return "站点未配置默认额度。请回到创建角色第一步，填写你自己的 DeepSeek API Key。"
    status = getattr(e, "status_code", None)
    code = getattr(e, "code", None)
    if status == 401 or code == "invalid_api_key":
        return "DeepSeek API Key 无效或已过期。请回到创建页，填写你自己申请的有效 Key（platform.deepseek.com → API Keys）。"
    if status == 429 or code in ("insufficient_quota", "rate_limit_exceeded"):
        return "DeepSeek 额度不足或触发限流。若用的是别人的 Key，请换一个；或稍等片刻再试。"
    return f"DeepSeek 调用失败：{e}"


# ── 订阅门禁（微信收款 · 服务器端码池）────────────────────
# 登记表读改写加锁：trial_used 是读-改-写，锁防止并发请求互相覆盖。
# 不锁整个回合流——只锁登记表本身的写操作（毫秒级），不会串行化 LLM 生成。
_GATE_LOCK = threading.Lock()


def _norm_cid(cid: str | None) -> str:
    """归一化 client_id：统一去首尾空白，避免同一设备因空白差异产生不同记录键。"""
    return (cid or "").strip()


def _client_rec(acts: dict, cid: str) -> dict:
    """取一个客户端的登记记录（无则空）。非 dict 记录按空处理，防 500。"""
    cid = _norm_cid(cid)
    rec = acts.get(cid, {})
    return rec if isinstance(rec, dict) else {}


# 中国时区（UTC+8）。服务器可能跑在 UTC：码的"今天"、订阅到期比较必须以玩家所在的
# 中国时区墙钟为准，否则北京 0:00-8:00 之间会把"今天"错认成前一天（如北京 8/11
# 凌晨仍显示 8/10）。返回 naive（剥掉 tzinfo），与存量 naive iso 字符串可直接比较。
_CN_TZ = timezone(timedelta(hours=8))


def _cn_now() -> datetime:
    """当前中国时区（UTC+8）墙钟时刻，naive。"""
    return datetime.now(_CN_TZ).replace(tzinfo=None)


def _verify_code(code: str) -> tuple[bool, str | None, str | None]:
    """校验码池中的激活码：返回 (是否可用, paid_until iso, 错误提示)。

    码池规则：一个码对应一年中的一个日子（MM-DD），每年循环使用。从对应日起
    SUB_DAYS 天内（含起止日）都可以激活；订阅到期日固定为"对应日 + SUB_DAYS 天"
    23:59:59（从码的日期起算，而非从激活日起算）。例如 8/10 的码在 8/10~9/9
    之间任意一天都可激活，到期始终为 9/9 23:59:59。
    "今天"以中国时区（UTC+8）为准（_cn_now()），每年同一天用同一个码，无需重新生成。
    """
    day = activation_codes.find_day_by_code(code)
    if day is None:
        return False, None, "激活码无效。请核对后重试，或联系站长补发。"
    try:
        mm, dd = int(day[:2]), int(day[3:5])
    except (ValueError, IndexError):
        return False, None, "激活码无效。请核对后重试，或联系站长补发。"
    if not (1 <= mm <= 12 and 1 <= dd <= 31):
        return False, None, "激活码无效。请核对后重试，或联系站长补发。"
    today = _cn_now().date()
    # 构造码对应日期的完整 date（跨年场景：今天 1/5 但码是 12/25 → 取去年 12/25）
    try:
        code_date = date(today.year, mm, dd)
    except ValueError:
        # 非闰年 02-29 无法构造 → 回落去年（去年是闰年则存在，否则拒绝）
        try:
            code_date = date(today.year - 1, mm, dd)
        except ValueError:
            return False, None, "激活码无效。请核对后重试，或联系站长补发。"
    if code_date > today:
        try:
            code_date = date(today.year - 1, mm, dd)
        except ValueError:
            return False, None, "激活码无效。请核对后重试，或联系站长补发。"
    window_end = code_date + timedelta(days=SUB_DAYS)
    if today < code_date or today > window_end:
        # 只提示"码不对"，不透露这个码对应哪一天——避免激活码隐私泄漏。
        return False, None, "激活码错误或已过期，请核对后重试。"
    until = (datetime.combine(window_end, datetime.min.time())
             + timedelta(days=1) - timedelta(seconds=1))
    return True, until.isoformat(), None


def _paid_status(rec: dict, code: str | None = None) -> tuple[bool, str | None]:
    """返回 (是否在激活期内, paid_until iso)。过期按未激活处理。

    两种来源都算有效订阅：
    1. 码池激活（主）：code 在服务器码池中、且在对应日起 30 天窗口内 → 激活成功，
       到期 = 对应日 + SUB_DAYS 天。码随机存服务器，不可伪造；
    2. 登记表 paid_until 镜像：activate 成功时写一份，供之后（含码的对应日窗口已过）
       不带码的请求读取——本机持续有效至到期日。
    """
    if code:
        ok, until, _ = _verify_code(code)
        if ok:
            return True, until
    cur = rec.get("paid_until")
    if cur and isinstance(cur, str):
        try:
            if datetime.fromisoformat(cur) >= _cn_now():
                return True, cur
        except ValueError:
            pass
    return False, None


def _gate_for(client_id: str | None, code: str | None = None) -> None:
    """订阅门禁：持有效激活码或登记在激活期内 → 放行；否则免费试玩回合用尽 → 403。"""
    acts = sm.load_activations()
    rec = _client_rec(acts, _norm_cid(client_id))
    if _paid_status(rec, code)[0]:
        return
    used = int(rec.get("trial_used", 0))
    if used >= FREE_TRIAL_TURNS:
        raise HTTPException(403, "免费试玩已结束。1元/月订阅即可无限游玩——微信扫码支付后联系站长领取激活码，在此输入即可继续。")


def _bump_trial(client_id: str | None, code: str | None = None) -> None:
    """未激活玩家每完成一个回合记一次免费试玩；激活期内不计数。回合失败时不会调用。"""
    if FREE_TRIAL_TURNS <= 0:
        return
    cid = _norm_cid(client_id)
    with _GATE_LOCK:
        acts = sm.load_activations()
        rec = _client_rec(acts, cid)
        if _paid_status(rec, code)[0]:
            return
        rec["trial_used"] = int(rec.get("trial_used", 0)) + 1
        acts[cid] = rec
        sm.save_activations(acts)


# ── 世界系统（世界 = JSON 规格）──────────────────────────────
def _resolve_world(world_id: str | None, client_id: str | None) -> dict:
    """解析世界：缺省回落 douluo；自建世界校验作者（非作者一律 404，不泄露存在）。"""
    wid = (world_id or "").strip() or "douluo"
    w = worlds.get_world(wid)
    if w is None:
        raise HTTPException(404, "世界不存在")
    if w["kind"] == "custom" and w.get("owner") != _norm_cid(client_id):
        raise HTTPException(404, "世界不存在")
    return w


# 建世界限流：单 client 5 次/小时（构建用玩家 Key 计费，但存储/IO 仍是站点资源）
_BUILD_WINDOW = 3600
_BUILD_LIMIT = 5
_build_history: dict[str, list[float]] = {}
_BUILD_LOCK = threading.Lock()


def _check_build_rate(client_id: str) -> None:
    now = time.time()
    with _BUILD_LOCK:
        hist = _build_history.setdefault(client_id, [])
        hist[:] = [t for t in hist if now - t < _BUILD_WINDOW]
        if len(hist) >= _BUILD_LIMIT:
            raise HTTPException(429, "建世界次数已达上限（5 次/小时），请稍后再试。")
        hist.append(now)


# 会话内存缓存：session_id -> {"state","history","archive","last_options","turns","undo_stack"}
_SESSIONS: dict[str, dict] = {}

# 撤销栈上限：最多可连续"后悔" 20 回合，防止无界膨胀
UNDO_LIMIT = 20

# 叙述正文下限：低于此长度视为生成退化（如模型只吐出"叙述。"占位词），触发带纠偏的一次重试。
# 真实正文几乎不会低于该值（各档位字数要求最低 120 字起），故误触发概率极低、成本可忽略。
NARRATIVE_MIN_CHARS = 30


def _new_session(state: dict, history: list, archive: dict,
                 turns: list | None = None, undo_stack: list | None = None) -> dict:
    """构造会话对象。turns=回合记录（回放/续玩用），undo_stack="后悔"快照栈。"""
    return {
        "state": state,
        "history": list(history),
        "archive": archive,
        "last_options": state.get("meta", {}).get("last_options") or [],
        "turns": turns if turns is not None else [],
        "undo_stack": undo_stack if undo_stack is not None else [],
    }


class NewGameRequest(BaseModel):
    archive: dict
    session_id: str | None = None
    world_id: str | None = None  # 世界 id（缺省 = douluo）
    api_key: str | None = None  # BYOK：玩家自带 DeepSeek Key，缺省回落服务端 key
    freedom: int = DEFAULT_FREEDOM  # 自由度档位 1-5，控制每回合叙述字数
    client_id: str | None = None  # 浏览器身份：订阅门禁按此判断激活状态
    code: str | None = None  # 激活码（微信收款领到，本机 localStorage 携带）


class WorldDeleteRequest(BaseModel):
    world_id: str
    client_id: str | None = None


class ActRequest(BaseModel):
    session_id: str
    action: str
    api_key: str | None = None  # BYOK：同上
    freedom: int = DEFAULT_FREEDOM  # 同上
    client_id: str | None = None  # 浏览器身份：订阅门禁按此判断激活状态
    code: str | None = None  # 激活码（同 new-game）


class SessionRequest(BaseModel):
    session_id: str
    client_id: str | None = None


class ActivateRequest(BaseModel):
    code: str          # 激活码（XXXX-XXXX-XXXX）
    client_id: str | None = None


class EntitlementRequest(BaseModel):
    client_id: str | None = None
    code: str | None = None  # 本机保存的激活码，供码池校验


class LoadRequest(BaseModel):
    savepoint_id: str
    client_id: str | None = None


class UpdateNpcsRequest(BaseModel):
    session_id: str
    client_id: str | None = None
    npcs: dict  # {name: {age, gender, background, ...}}


class ExtractNpcProfilesRequest(BaseModel):
    session_id: str
    npc_names: list[str]
    client_id: str | None = None
    api_key: str | None = None  # BYOK: 服务端 key 不可用时玩家自带


class ExportAllRequest(BaseModel):
    client_id: str


class ImportAllRequest(BaseModel):
    client_id: str  # 导入后数据归属的新 client_id


EXTRACT_NPC_PROMPT = (
    "你是一个文字 RPG 的设定提取器。"
    "根据游戏叙述，为以下 NPC 提取结构化情报。\n\n"
    "【重要规则】\n"
    "1. 仅根据上下文提取信息，不要编造。上下文找不到的信息留空字符串。\n"
    "2. personality 是字符串数组（最多 5 个标签，每个 2-4 字）。\n"
    "3. affection 以好感度数值或描述状态表示（如 45、友好、敌视）。\n"
    "4. strength 为该角色在当前世界观下的实力描述（如 魂王、金丹期）。\n"
    "5. background 为一句话概括身份/职业（如 赏金猎人、长安城铁匠）。\n"
    "6. preferences 为喜好/厌恶摘要（如 贪财好色，最恨背叛）。\n"
    "7. 玩家手动填写的备注（customNotes）拥有最高优先级——若已存在则保留不动。\n\n"
    "返回 JSON 格式：{\"profiles\": { \"角色名\": { "
    "\"age\": \"\", \"gender\": \"\", \"background\": \"\", "
    "\"affection\": \"\", \"personality\": [], \"strength\": \"\", "
    "\"preferences\": \"\" } } }"
)


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _stream_narrative(messages: list[dict], api_key: str | None = None, flush: int = 48,
                      max_tokens: int = NARRATIVE_MAX_TOKENS):
    """真流式叙述：边从 DeepSeek 收 token 边 yield 文本块，结束后 yield 余量。

    create() 在本生成器的首次迭代时执行——鉴权/额度错误在这里抛出，由调用方
    （_run_turn.gen）捕获并下发 event: error 事件。max_tokens 随自由度档位变化：
    档位越高，生成越长的叙述。
    """
    client = _client_for(api_key)
    stream = client.chat.completions.create(
        model=MODEL, messages=messages, temperature=0.85,
        max_tokens=max_tokens, stream=True,
    )
    buf = ""
    for chunk in stream:
        if chunk.choices and chunk.choices[0].delta and chunk.choices[0].delta.content:
            buf += chunk.choices[0].delta.content
            if len(buf) >= flush:
                yield buf
                buf = ""
    if buf:
        yield buf


def _call_settle(messages: list[dict], api_key: str | None = None) -> dict:
    """结算 JSON 调用：解析失败或缺少可用 options 时带纠偏指令重试一次，最终兜底 {}。

    修复：旧实现只在"抛异常"时重试——截断成非法 JSON（SETTLE_MAX_TOKENS 不够）或
    返回合法 JSON 但缺 options（规则书契约未要求选项）都会静默落到单选项兜底，
    玩家表现为"只剩一个选项"。现在两类失败都会在重试时明确要求 options 字段。
    """
    client = _client_for(api_key)
    settle = {}
    for attempt in range(2):
        try:
            resp = client.chat.completions.create(
                model=MODEL, messages=messages, temperature=0.3,
                max_tokens=SETTLE_MAX_TOKENS,
                response_format={"type": "json_object"},
            )
            text = resp.choices[0].message.content or "{}"
            parsed = json.loads(text)
            opts = parsed.get("options")
            if isinstance(opts, list) and len(opts) > 0:
                return parsed
            settle = parsed  # 合法 JSON 但缺可用 options → 重试时纠偏
        except Exception:
            settle = {}      # 解析失败（如截断）→ 重试时纠偏
        if attempt == 0:
            nudge = ("\n\n（注意：你的结算 JSON 必须包含 options 数组，列出 3-4 个不同的行动选项，"
                     "每个选项含 label（A/B/C/D）、text、recommended 三字段。上一轮你没有给出可用的 "
                     "options 或输出被截断——请忽略上一轮，重新输出完整的结算 JSON，options 字段不可缺少。）")
            messages = list(messages)
            if messages and messages[-1].get("role") == "user":
                messages[-1] = {**messages[-1],
                                "content": messages[-1].get("content", "") + nudge}
    return settle


def _call_turn(messages: list[dict], api_key: str | None = None,
               max_tokens: int = 2800) -> dict:
    """单次非流式结构化调用：返回 {narrative, options, state_delta, notes, event}。

    旧架构：_stream_narrative（自由文本→strip→重试→兜底）+ _call_settle（JSON）两次调用。
    新架构：一次 response_format=json_object 调用同时产出 narrative + options + state_delta，
    JSON 结构本身保证 narrative 和 options 物理隔离——绝不可能混在一起。

    失败时有界重试（1次纠偏），彻底失败返回 {}，调用方走 fallback。
    """
    client = _client_for(api_key)
    for attempt in range(2):
        try:
            resp = client.chat.completions.create(
                model=MODEL,
                messages=messages,
                temperature=0.7,
                max_tokens=max_tokens,
                response_format={"type": "json_object"},
            )
            text = resp.choices[0].message.content or "{}"
            data = json.loads(text)
            narrative = data.get("narrative", "")
            opts = data.get("options")
            if (isinstance(narrative, str) and len(narrative) >= NARRATIVE_MIN_CHARS
                    and isinstance(opts, list) and len(opts) > 0):
                return data
        except Exception:
            pass
        # 纠偏重试
        if attempt == 0:
            messages = list(messages)
            if messages and messages[-1].get("role") == "user":
                nudge = (
                    "\n\n（你上一次输出的 JSON 不满足要求——narrative 字段缺少有效叙述，"
                    "或 options 数组为空/缺失。请重新输出完整 JSON，确保 narrative 是"
                    "充实的叙述正文，options 包含 3-4 个不同选项。这是最后一次机会。）"
                )
                messages[-1] = {**messages[-1],
                                "content": messages[-1].get("content", "") + nudge}
    return {}


def _strip_options_block(text: str) -> str:
    """去掉叙述末尾的选项块（【选项】标记段 或 结尾连排的选项行），与前端 stripOptionsBlock 一致。

    模型可能按规则书在正文后附选项；正文照常入库，选项由结算 JSON 的 options 提供。
    用于：叙述自愈的判空基准（整段是选项清单时剥完为空 → 触发重试），以及历史/结算的干净正文。
    """
    t = (text or "").replace("\r\n", "\n")
    idx = t.rfind("【选项】")
    if idx >= 0:
        t = t[:idx]
    lines = t.split("\n")
    while lines and not lines[-1].strip():
        lines.pop()
    tail = 0
    for i in range(len(lines) - 1, -1, -1):
        s = lines[i].strip()
        if len(s) >= 2 and s[0] in "ABCDabcd" and s[1] in ".、．":
            tail += 1
        else:
            break
    if tail >= 2:
        lines = lines[:-tail]
    return "\n".join(lines).strip()


def _normalize_options(raw) -> list[dict]:
    """结算选项规范化：保证 label/text/recommended 三字段，且恰有一个系统推荐。

    - AI 没给选项时兜底单个「继续前行」（自定义世界规则书偶发不产出选项）；
    - label 缺失按 ABCD 顺序补；
    - 若 AI 未标注 recommended（或标了多个），取第一个为系统推荐，保证恰一个。
    """
    opts = list(raw or [])
    if not opts:
        return [{"label": "A", "text": "继续前行", "recommended": True}]
    out = []
    for i, o in enumerate(opts):
        if isinstance(o, dict):
            label = str(o.get("label") or ("ABCD"[i % 4] if i < 4 else f"E{i + 1}"))
            text = str(o.get("text") or "继续前行")
            recommended = bool(o.get("recommended"))
        else:
            label = "ABCD"[i % 4]
            text = str(o)
            recommended = False
        out.append({"label": label, "text": text, "recommended": recommended})
    if sum(1 for o in out if o["recommended"]) != 1:
        for j, o in enumerate(out):
            o["recommended"] = (j == 0)
    return out


def _load_session(session_id: str) -> dict:
    if session_id in _SESSIONS:
        return _SESSIONS[session_id]
    # 冷启动：从磁盘恢复
    try:
        state, history = sm.load_state(session_id)
        turns, undo_stack = sm.load_turns(session_id)
        sess = _new_session(state, history, {}, turns=turns, undo_stack=undo_stack)
        _SESSIONS[session_id] = sess
        return sess
    except Exception:
        raise HTTPException(404, "会话不存在，请检查存档列表")


def _run_turn(session_id: str, player_action: str, opening: bool = False,
              api_key: str | None = None, freedom: int = DEFAULT_FREEDOM,
              client_id: str | None = None, code: str | None = None):
    """生成叙述 + 结算（单次结构化 JSON 调用），应用状态，返回 SSE 生成器。

    旧架构：_stream_narrative(自由文本→strip→重试→兜底) + _call_settle(JSON) 两次调用。
    新架构：一次 response_format=json_object 调用同时产出 narrative + options + state_delta，
    JSON 结构本身保证 narrative 和 options 物理隔离——绝不可能混在一起。
    叙述按中文标点边界切分，模拟流式推给前端保持打字机体验。
    """
    sess = _load_session(session_id)
    state, base_history = sess["state"], list(sess["history"])
    tier = _freedom_tier(freedom)
    # 世界从会话状态恢复（旧存档无 world_id → 回落魂兽大陆）
    world = worlds.get_world(state.get("meta", {}).get("world_id", "douluo")) \
        or worlds.get_world("douluo")

    if opening:
        msgs = build_unified_opening_messages(state, sess["archive"], tier["chars"], world)
        turn_history = base_history
    else:
        user_msg = json.dumps({"role": "user", "content": player_action}, ensure_ascii=False)
        turn_history = base_history + [user_msg]
        msgs = build_unified_messages(state, turn_history, player_action, tier["chars"], world)

    unified_max_tokens = tier["max_tokens"] + SETTLE_MAX_TOKENS

    def gen():
        try:
            # ① 单次结构化调用：narrative + options + state_delta 一次产出
            data = _call_turn(msgs, api_key, max_tokens=unified_max_tokens)

            narrative = data.get("narrative", "")
            # Fallback：API 彻底失败（返回 {}）时用模板叙述
            if not narrative or len(str(narrative)) < NARRATIVE_MIN_CHARS:
                place = state.get("location", {}).get("place", "未知地点")
                name = state.get("character", {}).get("name", "你")
                narrative = (
                    f"{name}站在{place}，环顾四周。"
                    f"微风轻拂，带来远处隐约的声响。{name}深吸一口气，等待着下一步的行动。"
                )

            # 模拟流式：按中文标点/换行边界切分推送
            text = str(narrative)
            buf = ""
            for ch in text:
                buf += ch
                if ch in "，。！？；：、\n）》《\"'」" or len(buf) >= 6:
                    yield _sse("text", {"content": buf})
                    buf = ""
            if buf:
                yield _sse("text", {"content": buf})

            # ② 结算数据直接从 JSON 提取
            settle_options = data.get("options", [])
            settle_state_delta = data.get("state_delta") or {}
            settle_notes = data.get("notes") or []
            settle_event = data.get("event") or ""
        except Exception as e:
            # 失败时不写 history，避免玩家重试时重复追加同一行动。
            # StreamingResponse 在生成器迭代前已回 200 头，无法再改状态码——此处若 raise
            # HTTPException，Starlette 会静默吞掉异常，前端只见截断的流。故下发 event: error，
            # 前端 postSse 捕获后抛出并展示友好提示。已生成的叙述保留显示但不落账。
            yield _sse("error", {"message": _friendly_err(e)})
            return

        options = _normalize_options(settle_options)

        try:
            # "后悔"快照：在 apply_delta 落账前保存上一回合的完整状态、历史与选项。
            # 开场回合没有"上一回合"，不可撤销，故跳过。
            if not opening:
                sess["undo_stack"].append({
                    "state": deepcopy(state),
                    "history": list(base_history),
                    "options": list(sess["last_options"]),
                })
                sess["undo_stack"] = sess["undo_stack"][-UNDO_LIMIT:]

            apply_delta(state, settle_state_delta, world)

            # 注意：turn_history 来自闭包，这里只读；写入用新变量，避免遮蔽闭包变量
            new_history = turn_history + [json.dumps({"role": "assistant", "content": narrative}, ensure_ascii=False)]
            # 持久化最后选项，供"继续游戏"恢复
            state["meta"]["last_options"] = options
            sess["last_options"] = options
            sess["history"] = new_history
            sess["state"] = state
            # 回合记录：文字不丢——每次生成完压进 turns，前端回放完整叙述
            sess["turns"].append({
                "narrative": narrative,
                "options": options,
                "notes": settle_notes,
                "event": settle_event,
                "choice": None if opening else player_action,
            })
            sm.save_turns(session_id, sess["turns"], sess["undo_stack"])
            # 每回合同步落盘 state.json/history.jsonl，冷启动恢复时才不会拿到旧状态、
            # 旧历史去配新回合记录（否则 /api/resume 显示的回合与后续生成的账本不一致）。
            sm.save_state(session_id, state, new_history)
        except Exception as e:
            yield _sse("error", {"message": f"回合保存失败：{_friendly_err(e)}"})
            return

        # 订阅门禁：未激活玩家完成一个回合记一次免费试玩（激活期内自动跳过）。
        # 试玩计次尽力而为：登记表写失败不应拖垮本回合，故吞掉异常。
        try:
            _bump_trial(client_id, code)
        except Exception:
            pass

        # 每 10 回合自动存档（带上回合记录）
        if state["meta"]["turn"] % 10 == 0:
            try:
                sm.create_savepoint(session_id, state, new_history, sess["turns"])
            except Exception:
                pass

        yield _sse("delta", {
            "state": state,
            "options": options,
            "notes": settle_notes,
            "event": settle_event,
            "can_undo": bool(sess["undo_stack"]),
        })
        yield "event: done\ndata: {}\n\n"

    return gen()


@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/saves")
def list_saves(client_id: str | None = None):
    return {"saves": sm.list_sessions(client_id=client_id)}


@app.post("/api/new-game")
def new_game(req: NewGameRequest):
    _gate_for(req.client_id, req.code)  # 订阅门禁：未激活且试玩用尽 → 403
    world = _resolve_world(req.world_id, req.client_id)
    session_id = req.session_id or uuid.uuid4().hex[:12]
    archive = req.archive
    archive["session_id"] = session_id
    archive["created_at"] = _cn_now().isoformat()
    archive["client_id"] = req.client_id or ""
    state = default_state(archive, world)
    sm.save_state(session_id, state, [])
    sm.save_turns(session_id, [], [])
    _SESSIONS[session_id] = _new_session(state, [], archive)
    gen = _run_turn(session_id, "", opening=True, api_key=req.api_key, freedom=req.freedom,
                    client_id=req.client_id, code=req.code)
    return StreamingResponse(gen, media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/act")
def act(req: ActRequest):
    _gate_for(req.client_id, req.code)  # 订阅门禁：未激活且试玩用尽 → 403
    _load_session(req.session_id)  # 触发 404 检查
    gen = _run_turn(req.session_id, req.action, api_key=req.api_key, freedom=req.freedom,
                    client_id=req.client_id, code=req.code)
    return StreamingResponse(gen, media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/activate")
def activate(req: ActivateRequest):
    """输入码池激活码 → 查服务器登记的"日子" → 在对应日起 30 天窗口内即解锁。

    规则：一个码对应一年中的一个日子（MM-DD，每年循环），从对应日起 SUB_DAYS 天内
    任意一天都能激活；激活后订阅至对应日 + SUB_DAYS 天到期。不限次尝试：码随机、
    存服务器，无需限流防穷举。
    """
    cid = _norm_cid(req.client_id)
    code = (req.code or "").strip()
    if not cid:
        raise HTTPException(400, "缺少设备标识，请刷新页面后重试")
    if not code:
        raise HTTPException(400, "请输入激活码")
    ok, until, detail = _verify_code(code)
    if not ok:
        raise HTTPException(400, detail or "激活码无效。请核对后重试，或联系站长补发。")
    # 顺延：本机已订阅且原到期日更晚 → 保留更晚者（防重复激活把订阅降到同一起点）
    with _GATE_LOCK:
        acts = sm.load_activations()
        rec = _client_rec(acts, cid)
        paid, cur = _paid_status(rec)
        if paid and cur:
            try:
                if datetime.fromisoformat(cur) > datetime.fromisoformat(until):
                    until = cur
            except (ValueError, TypeError):
                pass
        rec["paid_until"] = until  # 本机镜像：激活后不带码也能继续读到期日
        rec.pop("trial_used", None)  # 已订阅不再计试玩
        acts[cid] = rec
        sm.save_activations(acts)
    return {"paid": True, "paid_until": until, "code": code}


@app.post("/api/entitlement")
def entitlement(req: EntitlementRequest):
    """查询当前订阅/试玩状态（Home 页展示 + 激活弹窗用）。

    前端带上本机保存的激活码（body.code）来做码池校验：码在对应日起 30 天窗口内
    → 订阅至对应日 + SUB_DAYS 天。不带码时读登记表 paid_until 镜像。
    """
    acts = sm.load_activations()
    rec = _client_rec(acts, _norm_cid(req.client_id))
    paid, cur = _paid_status(rec, req.code)
    return {
        "paid": paid,
        "paid_until": cur,
        "trial_used": int(rec.get("trial_used", 0)),
        "trial_limit": FREE_TRIAL_TURNS,
    }


@app.post("/api/resume")
def resume(req: SessionRequest):
    """继续游戏：返回最新状态、回合记录与当前选项（不调 AI）。"""
    try:
        sm.check_owner(req.session_id, req.client_id)
    except PermissionError:
        raise HTTPException(403, "无权操作此存档")
    sess = _load_session(req.session_id)
    state = sess["state"]
    # 上一条 assistant 叙述（兼容旧字段）
    last_narrative = ""
    for line in reversed(sess["history"]):
        try:
            e = json.loads(line)
            if e.get("role") == "assistant":
                last_narrative = e["content"]
                break
        except json.JSONDecodeError:
            continue
    options = state.get("meta", {}).get("last_options") or sess["last_options"] or []
    return {"session_id": req.session_id, "state": state,
            "last_narrative": last_narrative, "last_options": options,
            "turns": sess["turns"], "can_undo": bool(sess["undo_stack"])}


@app.post("/api/undo")
def undo(req: SessionRequest):
    """"后悔"：退回上一回合。弹出快照栈，还原状态/历史/选项，不调 AI。"""
    try:
        sm.check_owner(req.session_id, req.client_id)
    except PermissionError:
        raise HTTPException(403, "无权操作此存档")
    sess = _load_session(req.session_id)
    if not sess["undo_stack"]:
        raise HTTPException(400, "没有可撤销的回合")
    snap = sess["undo_stack"].pop()
    sess["state"] = snap["state"]
    sess["history"] = snap["history"]
    sess["last_options"] = snap["options"]
    sess["state"]["meta"]["last_options"] = snap["options"]
    if sess["turns"]:
        sess["turns"].pop()
    sm.save_state(req.session_id, sess["state"], sess["history"])
    sm.save_turns(req.session_id, sess["turns"], sess["undo_stack"])
    return {"session_id": req.session_id, "state": sess["state"],
            "options": snap["options"], "turns": sess["turns"],
            "can_undo": bool(sess["undo_stack"])}


@app.post("/api/save")
def save(req: SessionRequest):
    try:
        sm.check_owner(req.session_id, req.client_id)
    except PermissionError:
        raise HTTPException(403, "无权操作此存档")
    sess = _load_session(req.session_id)
    state, history = sess["state"], sess["history"]
    sp = sm.create_savepoint(req.session_id, state, history, sess["turns"])
    sm.save_state(req.session_id, state, history)
    return {"savepoint": sp}


@app.post("/api/load")
def load(req: LoadRequest):
    try:
        data = sm.load_savepoint(req.savepoint_id)
    except ValueError:
        raise HTTPException(400, "非法存档点 id")
    sid = req.savepoint_id.split("-")[0]
    try:
        sm.check_owner(sid, req.client_id)
    except PermissionError:
        raise HTTPException(403, "无权操作此存档")
    # 存档点恢复回合记录；撤销栈无法回放，置空（后悔从当前回合重新开始积累）
    _SESSIONS[sid] = _new_session(data["state"], data["history"], {},
                                  turns=data.get("turns", []), undo_stack=[])
    sm.save_turns(sid, _SESSIONS[sid]["turns"], [])
    # 读档必须同步落盘 state.json/history.jsonl，否则重启后冷启动仍读到读档前的旧状态
    sm.save_state(sid, data["state"], data["history"])
    return {"session_id": sid, "state": data["state"],
            "turns": _SESSIONS[sid]["turns"], "can_undo": False}


@app.post("/api/delete")
def delete(req: SessionRequest):
    try:
        sm.check_owner(req.session_id, req.client_id)
    except PermissionError:
        raise HTTPException(403, "无权操作此存档")
    try:
        d = sm.session_dir(req.session_id)
    except ValueError:
        raise HTTPException(400, "非法会话 id")
    if d.exists():
        shutil.rmtree(d)
    _SESSIONS.pop(req.session_id, None)
    return {"ok": True}


@app.post("/api/update-npcs")
def update_npcs(req: UpdateNpcsRequest):
    """手动更新 NPC 角色设定（前端编辑后保存）。"""
    try:
        sm.check_owner(req.session_id, req.client_id)
    except PermissionError:
        raise HTTPException(403, "无权操作此存档")
    try:
        sess = _load_session(req.session_id)
    except HTTPException:
        raise
    state = sess["state"]
    existing = state.setdefault("npcs", {})
    for name, profile in req.npcs.items():
        if not isinstance(profile, dict):
            continue
        ex = existing.get(name, {})
        existing[name] = {
            "age": str(profile.get("age", ex.get("age", ""))),
            "gender": str(profile.get("gender", ex.get("gender", ""))),
            "background": str(profile.get("background", ex.get("background", profile.get("description", "")))),
            "affection": str(profile.get("affection", ex.get("affection", ""))),
            "personality": [str(p) for p in (profile.get("personality") or ex.get("personality") or [])],
            "strength": str(profile.get("strength", ex.get("strength", ""))),
            "preferences": str(profile.get("preferences", ex.get("preferences", ""))),
            "customNotes": str(profile.get("customNotes", ex.get("customNotes", ""))),
            "first_met": str(profile.get("first_met", ex.get("first_met", ""))),
        }
    sm.save_state(req.session_id, state, sess["history"])
    return {"ok": True}


@app.post("/api/extract-npc-profiles")
def extract_npc_profiles(req: ExtractNpcProfilesRequest):
    """AI 提取 NPC 结构化情报：读取游戏上下文 → DeepSeek → 返回结构化档案。"""
    sess = _load_session(req.session_id)
    state = sess["state"]
    world = _resolve_world(state.get("meta", {}).get("world_id") or "douluo", None)
    existing_npcs = state.get("npcs", {})
    # 构建上下文：状态 + 最近 30 条历史
    ctx_lines = [state_summary(state, world), ""]
    for line in sess["history"][-30:]:
        try:
            e = json.loads(line)
            role = e.get("role")
            content = e.get("content", "")
            if role == "user":
                ctx_lines.append(f"玩家行动：{content}")
            elif role == "assistant":
                ctx_lines.append(f"叙述：{content}")
        except json.JSONDecodeError:
            continue
    context = "\n".join(ctx_lines)
    # 为每个 NPC 附带已有数据（避免重复提取）
    npc_hints = []
    for name in req.npc_names:
        ex = existing_npcs.get(name, {})
        if ex.get("customNotes"):
            npc_hints.append(f"  {name}（已有备注：{ex['customNotes']}，请保留此备注）")
    hint_text = "\n".join(npc_hints) if npc_hints else "(无已有数据)"
    msgs = [
        {"role": "system", "content": EXTRACT_NPC_PROMPT},
        {"role": "user", "content": (
            f"**【已有备注（必须保留）】**\n{hint_text}\n\n"
            f"**【需要提取情报的 NPC】**\n{json.dumps(req.npc_names, ensure_ascii=False)}\n\n"
            f"**【游戏上下文】**\n{context}"
        )},
    ]
    # 非流式调用 DeepSeek
    try:
        client = _client_for(req.api_key)
        resp = client.chat.completions.create(
            model=MODEL, messages=msgs, temperature=0.3,
            max_tokens=2000, response_format={"type": "json_object"},
        )
        text = resp.choices[0].message.content or "{}"
        data = json.loads(text)
    except Exception as e:
        raise HTTPException(502, _friendly_err(e))
    raw_profiles = data.get("profiles", {})
    if not isinstance(raw_profiles, dict):
        raise HTTPException(502, "AI 返回格式异常，请重试")
    # 清洗并合并：保留已有 customNotes
    profiles = {}
    for name in req.npc_names:
        raw = raw_profiles.get(name, {})
        if not isinstance(raw, dict):
            raw = {}
        ex = existing_npcs.get(name, {})
        profiles[name] = {
            "age": str(raw.get("age", ex.get("age", ""))),
            "gender": str(raw.get("gender", ex.get("gender", ""))),
            "background": str(raw.get("background", ex.get("background", ""))),
            "affection": str(raw.get("affection", ex.get("affection", ""))),
            "personality": [str(p) for p in raw.get("personality", ex.get("personality", []))],
            "strength": str(raw.get("strength", ex.get("strength", ""))),
            "preferences": str(raw.get("preferences", ex.get("preferences", ""))),
            "customNotes": str(ex.get("customNotes", "")),  # 保留玩家备注
            "first_met": str(raw.get("first_met", ex.get("first_met", ""))),
        }
    # 写回 state
    state.setdefault("npcs", {}).update(profiles)
    sm.save_state(req.session_id, state, sess["history"])
    return {"profiles": profiles}


@app.post("/api/export-all")
def export_all(req: ExportAllRequest):
    """导出自定义世界 + 全部存档为备份 JSON 文件（浏览器下载）。"""
    cid = _norm_cid(req.client_id)
    if not cid:
        raise HTTPException(400, "缺少客户端标识")
    payload: dict = {
        "version": 1,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "worlds": {},
        "saves": {},
    }
    # 自定义世界
    for w in worlds.custom_worlds():
        if w.get("owner") == cid:
            payload["worlds"][w["id"]] = w
    # 存档（完整 state + history + turns + undo）
    sessions = sm.list_sessions(client_id=cid)
    for s in sessions:
        sid = s["session_id"]
        try:
            state, history = sm.load_state(sid)
            turns, undo = sm.load_turns(sid)
            payload["saves"][sid] = {
                "state": state, "history": history,
                "turns": turns, "undo": undo,
            }
        except Exception:
            continue
    body = json.dumps(payload, ensure_ascii=False, indent=2)
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    safe_name = quote(f"万界人生模拟器-备份-{ts}.json")
    return Response(
        content=body, media_type="application/json",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{safe_name}"},
    )


@app.post("/api/import-all")
async def import_all(file: UploadFile = File(...), client_id: str = Form(...)):
    """导入备份 JSON 文件：恢复世界和存档，归属到当前 client_id。"""
    cid = _norm_cid(client_id)
    if not cid:
        raise HTTPException(400, "缺少客户端标识")
    raw = await file.read()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        raise HTTPException(400, "文件格式错误，请上传有效的备份文件")
    if data.get("version") != 1:
        raise HTTPException(400, "备份文件版本不兼容，请使用新版导出的文件")
    worlds_imported = worlds_skipped = 0
    saves_imported = saves_skipped = 0
    # 恢复世界：已存在但 owner 不同 → 更新归属（同玩家换设备）；owner 相同 → 跳过
    existing_worlds = {w["id"]: w for w in worlds.custom_worlds()}
    for wid, wspec in (data.get("worlds") or {}).items():
        exist = existing_worlds.get(wid)
        if exist:
            if exist.get("owner") == cid:
                worlds_skipped += 1   # 已归属当前设备，跳过
            else:
                # 同玩家换设备：更新 owner
                wspec["owner"] = cid
                wspec["kind"] = "custom"
                try:
                    worlds.save_custom_world(wspec)
                    worlds_imported += 1
                except Exception:
                    worlds_skipped += 1
        else:
            wspec["owner"] = cid
            wspec["kind"] = "custom"
            try:
                worlds.save_custom_world(wspec)
                worlds_imported += 1
            except Exception:
                worlds_skipped += 1
    # 恢复存档（session_id 已存在则跳过，不覆盖已有进度）
    for sid, sdata in (data.get("saves") or {}).items():
        if (sm.SAVES_DIR / sid).exists():
            saves_skipped += 1
            continue
        state = sdata.get("state", {})
        history = sdata.get("history", [])
        turns = sdata.get("turns", [])
        undo = sdata.get("undo", [])
        state.setdefault("meta", {})["client_id"] = cid
        try:
            sm.save_state(sid, state, history)
            sm.save_turns(sid, turns, undo)
            saves_imported += 1
        except Exception:
            saves_skipped += 1
    return {
        "worlds_imported": worlds_imported, "worlds_skipped": worlds_skipped,
        "saves_imported": saves_imported, "saves_skipped": saves_skipped,
    }


@app.post("/api/export")
def export(req: SessionRequest):
    """导出剧情：把一段旅程的叙述历史整理成 Markdown 小说（可下载、可分享）。

    纯本地读操作、无 AI 调用，不设订阅门禁——免费试玩期的玩家也能把玩过的剧情导出留念。
    """
    try:
        sm.check_owner(req.session_id, req.client_id)
    except PermissionError:
        raise HTTPException(403, "无权操作此存档")
    sess = _load_session(req.session_id)
    return exporter.build_novel_markdown(sess["state"], sess["turns"])


# ── 世界系统：广场列表 / 上传小说建世界 / 删除自建世界 ────
@app.get("/api/worlds")
def list_worlds(client_id: str | None = None):
    """世界广场：创作者已开发的世界对所有人可见；自建世界仅作者本人可见。"""
    cid = _norm_cid(client_id)
    builtin = [worlds.world_summary(w) for w in worlds.builtin_worlds()]
    mine = [worlds.world_summary(w) for w in worlds.custom_worlds()
            if w.get("owner") == cid]
    return {"builtin": builtin, "mine": mine}


@app.post("/api/worlds/build")
async def build_world(file: UploadFile = File(...), api_key: str | None = Form(None),
                      client_id: str | None = Form(None)):
    """上传小说 → 抽样精读 → 玩家自己的 DeepSeek Key 建世界框架 → 落盘。

    站点零成本（玩家 Key 计费）；不存小说原文；单 client 限流 5 次/小时。
    """
    cid = _norm_cid(client_id)
    if not api_key or not api_key.strip():
        raise HTTPException(400, "请先填写你自己的 DeepSeek API Key，建世界功能需要用它调用 DeepSeek。")
    _check_build_rate(cid or "anon")
    # 分块读取并提前拦截超大文件，避免整块读进内存（上限 30MB）
    _MAX_UPLOAD = 30 * 1024 * 1024
    raw = b""
    while True:
        chunk = await file.read(1024 * 256)
        if not chunk:
            break
        raw += chunk
        if len(raw) > _MAX_UPLOAD:
            raise HTTPException(400, "文件超过 30MB，请截取部分章节后再上传")
    try:
        validate_upload_size(raw)
        text = extract_text(file.filename or "", raw)
        sample = sample_text(text)
    except ValueError as e:
        raise HTTPException(400, str(e))
    try:
        spec = _call_build_world(sample, api_key, cid)
    except Exception as e:
        raise HTTPException(400, _friendly_build_error(e))
    worlds.save_custom_world(spec)
    return worlds.world_summary(spec)


@app.post("/api/worlds/delete")
def delete_world(req: WorldDeleteRequest):
    """删除自建世界（仅作者本人）。创作者已开发的世界不可删。"""
    w = _resolve_world(req.world_id, req.client_id)
    if w["kind"] != "custom":
        raise HTTPException(400, "创作者已开发的世界不能删除")
    worlds.delete_custom_world(req.world_id)
    return {"ok": True}


# ── 生产模式：托管前端构建产物 ────────────────────────────
# dev 时前端由 vite 提供（:5173 + /api 代理）；生产部署（Render）
# 时由后端同源托管 frontend/dist。此 mount 置于所有 API 路由之后，
# 因此 /api/* 优先命中，其余路径（首页与 /assets/*）回落到静态文件。
_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if _DIST.is_dir():
    app.mount("/", StaticFiles(directory=_DIST, html=True), name="frontend")
