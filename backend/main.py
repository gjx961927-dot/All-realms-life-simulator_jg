"""《万界人生模拟器》后端 — FastAPI 入口。"""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
import uuid
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from openai import OpenAI
from pydantic import BaseModel

from game import save_manager as sm
from game import worlds
from game.game_engine import apply_delta
from game.novel_parser import extract_text, sample_text, validate_upload_size
from game.prompt_builder import (
    build_narrative_messages, build_opening_messages, build_settle_messages,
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
SETTLE_MAX_TOKENS = 600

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

# 订阅门禁（爱发电兑换码）：
ACTIVATION_DAYS = int(os.getenv("ACTIVATION_DAYS", "30"))    # 一个兑换码激活的天数（默认 30 = 1元/月）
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


# ── 订阅门禁（爱发电兑换码）────────────────────────────────
def _codes_path() -> Path:
    """激活码源文件：data/activation_codes.txt（每行一个，# 注释）。real codes 不入库。"""
    return sm.ACTIVATIONS_PATH.parent / "activation_codes.txt"


def _load_activation_codes() -> set[str]:
    """合法激活码 = 环境变量 ACTIVATION_CODES（逗号分隔）+ 码源文件中的每行。"""
    codes: set[str] = set()
    for c in os.getenv("ACTIVATION_CODES", "").split(","):
        c = c.strip()
        if c:
            codes.add(c)
    p = _codes_path()
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            c = line.strip()
            if c and not c.startswith("#"):
                codes.add(c)
    return codes


# 登记表读改写加锁：trial_used 与 used_codes 是读-改-写，锁防止并发请求互相覆盖 / 重复兑换同一码。
# 不锁整个回合流——只锁登记表本身的写操作（毫秒级），不会串行化 LLM 生成。
_GATE_LOCK = threading.Lock()
# 登记表内部键：客户端 client_id 不得占用，防止攻击者以保留键作 client_id 覆盖已用码等内部状态
_RESERVED_KEYS = frozenset({"_used_codes", "_tokens"})


def _norm_cid(cid: str | None) -> str:
    """归一化 client_id：统一去首尾空白，避免同一设备因空白差异产生不同记录键。"""
    return (cid or "").strip()


def _tokens_map(acts: dict) -> dict:
    """取凭证权威表（_tokens）；结构异常（非 dict）时按空表处理，防 500。"""
    t = acts.get("_tokens")
    return t if isinstance(t, dict) else {}


def _client_rec(acts: dict, cid: str) -> dict:
    """取一个客户端的登记记录。内部键 / 非 dict 记录一律按空处理（防 500 与覆盖内部键）。"""
    cid = _norm_cid(cid)
    if cid in _RESERVED_KEYS:
        return {}
    rec = acts.get(cid, {})
    return rec if isinstance(rec, dict) else {}


def _new_token() -> str:
    """生成订阅凭证：32 位大写十六进制。换设备/换浏览器时凭它恢复订阅（跨设备同一到期日）。"""
    return uuid.uuid4().hex.upper()


def _paid_status(rec: dict, acts: dict | None = None) -> tuple[bool, str | None]:
    """返回 (是否在激活期内, paid_until iso)。过期按未激活处理。

    订阅凭证是到期日的唯一权威：客户端绑了凭证时以 _tokens 里的记录为准，
    这样同一凭证在任意设备恢复都拿到最新到期日（任一设备续费，其他设备也同步）。
    """
    cur = rec.get("paid_until")
    tok = rec.get("subscription_token")
    if tok and acts is not None:
        t = _tokens_map(acts).get(tok)
        if isinstance(t, dict) and t.get("paid_until"):
            cur = t["paid_until"]
    if cur and isinstance(cur, str):
        try:
            if datetime.fromisoformat(cur) >= datetime.now():
                return True, cur
        except ValueError:
            pass
    return False, None


def _gate_for(client_id: str | None) -> None:
    """订阅门禁：激活期内放行；否则免费试玩回合用尽则 403。client_id 来自浏览器 localStorage。"""
    acts = sm.load_activations()
    rec = _client_rec(acts, client_id or "")
    if _paid_status(rec, acts)[0]:
        return
    used = int(rec.get("trial_used", 0))
    if used >= FREE_TRIAL_TURNS:
        raise HTTPException(403, "免费试玩已结束。1元/月订阅即可无限游玩——在爱发电订阅页购买后领取激活码，在此输入即可继续。")


def _bump_trial(client_id: str | None) -> None:
    """未激活玩家每完成一个回合记一次免费试玩；激活期内不计数。回合失败时不会调用。"""
    if FREE_TRIAL_TURNS <= 0:
        return
    cid = _norm_cid(client_id)
    if cid in _RESERVED_KEYS:
        return  # 保留键不写登记表，避免覆盖内部状态
    with _GATE_LOCK:
        acts = sm.load_activations()
        rec = _client_rec(acts, cid)
        if _paid_status(rec, acts)[0]:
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


class WorldDeleteRequest(BaseModel):
    world_id: str
    client_id: str | None = None


class ActRequest(BaseModel):
    session_id: str
    action: str
    api_key: str | None = None  # BYOK：同上
    freedom: int = DEFAULT_FREEDOM  # 同上
    client_id: str | None = None  # 浏览器身份：订阅门禁按此判断激活状态


class SessionRequest(BaseModel):
    session_id: str


class ActivateRequest(BaseModel):
    code: str          # 爱发电兑换码
    client_id: str | None = None


class EntitlementRequest(BaseModel):
    client_id: str | None = None


class RestoreRequest(BaseModel):
    token: str            # 订阅凭证（换设备恢复用）
    client_id: str | None = None


class LoadRequest(BaseModel):
    savepoint_id: str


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
    """结算调用：要求 JSON 输出，失败重试一次。"""
    client = _client_for(api_key)
    for attempt in range(2):
        try:
            resp = client.chat.completions.create(
                model=MODEL, messages=messages, temperature=0.3,
                max_tokens=SETTLE_MAX_TOKENS,
                response_format={"type": "json_object"},
            )
            text = resp.choices[0].message.content or "{}"
            return json.loads(text)
        except Exception:
            if attempt == 0:
                continue
            return {}
    return {}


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
              client_id: str | None = None):
    """生成叙述 + 结算，应用状态，返回 SSE 生成器。

    叙述改为边生成边下发（真流式）：旧实现把叙述+结算两次 LLM 调用都放在
    返回生成器之前，玩家要干等整段生成完才看到第一个字——这是"生成慢"
    的主要感知来源。现在首个 token 一到就推给前端。
    freedom 自由度档位决定每回合叙述的目标字数与 max_tokens。
    """
    sess = _load_session(session_id)
    state, base_history = sess["state"], list(sess["history"])
    tier = _freedom_tier(freedom)
    # 世界从会话状态恢复（旧存档无 world_id → 回落魂兽大陆）
    world = worlds.get_world(state.get("meta", {}).get("world_id", "douluo")) \
        or worlds.get_world("douluo")

    if opening:
        msgs = build_opening_messages(state, sess["archive"], tier["chars"], world)
        turn_history = base_history
    else:
        user_msg = json.dumps({"role": "user", "content": player_action}, ensure_ascii=False)
        turn_history = base_history + [user_msg]
        msgs = build_narrative_messages(state, turn_history, player_action, tier["chars"], world)

    def gen():
        try:
            # ① 叙述：边生成边转发，玩家 2 秒内看到第一个字
            parts = []
            for piece in _stream_narrative(msgs, api_key, max_tokens=tier["max_tokens"]):
                parts.append(piece)
                yield _sse("text", {"content": piece})
            narrative = "".join(parts)
            # ② 结算：需完整叙述后才能算状态增量（失败自愈为 {}，不影响本回合结束）
            settle_msgs = build_settle_messages(state, turn_history, narrative, world)
            settle = _call_settle(settle_msgs, api_key)
        except Exception as e:
            # 失败时不写 history，避免玩家重试时重复追加同一行动。
            # StreamingResponse 在生成器迭代前已回 200 头，无法再改状态码——此处若 raise
            # HTTPException，Starlette 会静默吞掉异常，前端只见截断的流。故下发 event: error，
            # 前端 postSse 捕获后抛出并展示友好提示。已生成的叙述保留显示但不落账。
            yield _sse("error", {"message": _friendly_err(e)})
            return

        options = _normalize_options(settle.get("options"))

        # "后悔"快照：在 apply_delta 落账前保存上一回合的完整状态、历史与选项。
        # 开场回合没有"上一回合"，不可撤销，故跳过。
        if not opening:
            sess["undo_stack"].append({
                "state": deepcopy(state),
                "history": list(base_history),
                "options": list(sess["last_options"]),
            })
            sess["undo_stack"] = sess["undo_stack"][-UNDO_LIMIT:]

        apply_delta(state, settle.get("state_delta") or {}, world)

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
            "notes": settle.get("notes", []),
            "event": settle.get("event", ""),
            "choice": None if opening else player_action,
        })
        sm.save_turns(session_id, sess["turns"], sess["undo_stack"])
        # 每回合同步落盘 state.json/history.jsonl，冷启动恢复时才不会拿到旧状态、
        # 旧历史去配新回合记录（否则 /api/resume 显示的回合与后续生成的账本不一致）。
        sm.save_state(session_id, state, new_history)
        # 订阅门禁：未激活玩家完成一个回合记一次免费试玩（激活期内自动跳过）。
        # 试玩计次尽力而为：登记表写失败不应拖垮本回合，故吞掉异常。
        try:
            _bump_trial(client_id)
        except Exception:
            pass

        # 每 10 回合自动存档（带上回合记录）
        if state["meta"]["turn"] % 10 == 0:
            sm.create_savepoint(session_id, state, new_history, sess["turns"])

        yield _sse("delta", {
            "state": state,
            "options": options,
            "notes": settle.get("notes", []),
            "event": settle.get("event", ""),
            "can_undo": bool(sess["undo_stack"]),
        })
        yield "event: done\ndata: {}\n\n"

    return gen()


@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/saves")
def list_saves():
    return {"saves": sm.list_sessions()}


@app.post("/api/new-game")
def new_game(req: NewGameRequest):
    _gate_for(req.client_id)  # 订阅门禁：未激活且试玩用尽 → 403
    world = _resolve_world(req.world_id, req.client_id)
    session_id = req.session_id or uuid.uuid4().hex[:12]
    archive = req.archive
    archive["session_id"] = session_id
    archive["created_at"] = datetime.now().isoformat()
    state = default_state(archive, world)
    sm.save_state(session_id, state, [])
    sm.save_turns(session_id, [], [])
    _SESSIONS[session_id] = _new_session(state, [], archive)
    gen = _run_turn(session_id, "", opening=True, api_key=req.api_key, freedom=req.freedom,
                    client_id=req.client_id)
    return StreamingResponse(gen, media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/act")
def act(req: ActRequest):
    _gate_for(req.client_id)  # 订阅门禁：未激活且试玩用尽 → 403
    _load_session(req.session_id)  # 触发 404 检查
    gen = _run_turn(req.session_id, req.action, api_key=req.api_key, freedom=req.freedom,
                    client_id=req.client_id)
    return StreamingResponse(gen, media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/activate")
def activate(req: ActivateRequest):
    """用爱发电兑换码激活：加 ACTIVATION_DAYS 天（续费顺延），码单次有效。"""
    cid = (req.client_id or "").strip()
    code = req.code.strip()
    if not cid:
        raise HTTPException(400, "缺少设备标识，请刷新页面后重试")
    if cid in _RESERVED_KEYS:
        raise HTTPException(400, "无效的设备标识")
    if not code:
        raise HTTPException(400, "请输入激活码")
    with _GATE_LOCK:  # 锁住"校验→标记已用→落账"，防止两个并发请求重复兑换同一码
        acts = sm.load_activations()
        used_raw = acts.get("_used_codes", [])
        used = set(used_raw) if isinstance(used_raw, list) else set()
        if code not in _load_activation_codes():
            raise HTTPException(400, "激活码无效。请在爱发电订阅页购买 1元/月 订阅后领取激活码。")
        if code in used:
            raise HTTPException(400, "该激活码已被使用。请核对后重试，或联系站长补发。")
        used.add(code)
        acts["_used_codes"] = sorted(used)
        # 顺延：仍在激活期内则叠加天数，否则从今天起算
        base = datetime.now()
        paid, cur = _paid_status(_client_rec(acts, cid), acts)
        if paid and cur:
            try:
                base = datetime.fromisoformat(cur)
            except ValueError:
                pass
        paid_until = (base + timedelta(days=ACTIVATION_DAYS)).isoformat()
        rec = _client_rec(acts, cid)
        tok = rec.get("subscription_token")
        if not tok:
            tok = _new_token()  # 首个激活码生成订阅凭证，续费沿用同一凭证
            rec["subscription_token"] = tok
        # 凭证记录 = 到期日唯一权威，跨设备共享；设备记录镜像同一到期日
        if not isinstance(acts.get("_tokens"), dict):
            acts["_tokens"] = {}
        acts["_tokens"][tok] = {"paid_until": paid_until}
        rec["paid_until"] = paid_until
        rec.pop("trial_used", None)  # 已订阅不再计试玩
        acts[cid] = rec
        sm.save_activations(acts)
    return {"paid": True, "paid_until": paid_until, "activation_days": ACTIVATION_DAYS,
            "subscription_token": rec.get("subscription_token")}


@app.post("/api/restore")
def restore(req: RestoreRequest):
    """换设备恢复订阅：输入订阅凭证，把其到期日绑定到当前设备。

    凭证记录（_tokens）是到期日的唯一权威，因此"换设备"始终拿到该凭证最新
    的到期日（任一设备续费，其余设备恢复时同步）。旧设备保留原订阅不受影响。
    若本设备已绑一个仍在期且到期日不短于所输凭证的订阅，则保留本设备现有
    绑定——避免把已购的更长订阅"降级"成更短的凭证，导致剩余时长被卡死。
    """
    cid = _norm_cid(req.client_id)
    tok = "".join(ch for ch in (req.token or "").upper() if ch in "0123456789ABCDEF")
    if not cid or cid in _RESERVED_KEYS:
        raise HTTPException(400, "无效的设备标识")
    if not tok:
        raise HTTPException(400, "请输入订阅凭证")
    with _GATE_LOCK:
        acts = sm.load_activations()
        t = _tokens_map(acts).get(tok)
        if not isinstance(t, dict) or not t.get("paid_until"):
            raise HTTPException(400, "订阅凭证无效。请核对后重试，或联系站长补发。")
        paid_until = t["paid_until"]
        try:
            expired = datetime.fromisoformat(paid_until) < datetime.now()
        except (ValueError, TypeError):
            expired = True
        if expired:
            raise HTTPException(400, "该订阅凭证已过期，请重新订阅。")
        rec = _client_rec(acts, cid)
        # 防降级：本设备已绑有效凭证且到期日不早于所输凭证 → 保留现有绑定
        if rec.get("subscription_token"):
            cur_paid, cur_until = _paid_status(rec, acts)
            if cur_paid and cur_until and cur_until >= paid_until:
                rec.pop("trial_used", None)
                acts[cid] = rec
                sm.save_activations(acts)
                return {"paid": True, "paid_until": cur_until,
                        "subscription_token": rec["subscription_token"]}
        rec["paid_until"] = paid_until
        rec["subscription_token"] = tok
        rec.pop("trial_used", None)  # 恢复订阅后不再计试玩
        acts[cid] = rec
        sm.save_activations(acts)
    return {"paid": True, "paid_until": paid_until, "subscription_token": tok}


@app.post("/api/entitlement")
def entitlement(req: EntitlementRequest):
    """查询当前订阅/试玩状态（Home 页展示 + 激活弹窗用）。

    不返回订阅凭证：凭证是换设备恢复的"信任物"，只有激活/恢复接口在其响应中
    给出（前端保存到本机），避免任何人只要知道 client_id 就能从查询接口盗走凭证。
    """
    acts = sm.load_activations()
    rec = _client_rec(acts, _norm_cid(req.client_id))
    paid, cur = _paid_status(rec, acts)
    return {
        "paid": paid,
        "paid_until": cur,
        "trial_used": int(rec.get("trial_used", 0)),
        "trial_limit": FREE_TRIAL_TURNS,
        "activation_days": ACTIVATION_DAYS,
    }


@app.post("/api/resume")
def resume(req: SessionRequest):
    """继续游戏：返回最新状态、回合记录与当前选项（不调 AI）。"""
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
    sess = _load_session(req.session_id)
    state, history = sess["state"], sess["history"]
    sp = sm.create_savepoint(req.session_id, state, history, sess["turns"])
    sm.save_state(req.session_id, state, history)
    return {"savepoint": sp}


@app.post("/api/load")
def load(req: LoadRequest):
    data = sm.load_savepoint(req.savepoint_id)
    sid = req.savepoint_id.split("-")[0]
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
    d = sm.session_dir(req.session_id)
    if d.exists():
        shutil.rmtree(d)
    _SESSIONS.pop(req.session_id, None)
    return {"ok": True}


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
    # 分块读取并提前拦截超大文件，避免整块读进内存（上限 10MB）
    _MAX_UPLOAD = 10 * 1024 * 1024
    raw = b""
    while True:
        chunk = await file.read(1024 * 256)
        if not chunk:
            break
        raw += chunk
        if len(raw) > _MAX_UPLOAD:
            raise HTTPException(400, "文件超过 10MB，请截取部分章节后再上传")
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
