"""《斗罗大陆人生模拟器》后端 — FastAPI 入口。"""
from __future__ import annotations

import json
import os
import shutil
import uuid
from datetime import datetime

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from openai import OpenAI
from pydantic import BaseModel

from game import save_manager as sm
from game.game_engine import apply_delta
from game.prompt_builder import (
    build_narrative_messages, build_opening_messages, build_settle_messages,
)
from game.state_schema import default_state

load_dotenv()

app = FastAPI(title="斗罗大陆人生模拟器 API", version="0.1.0")
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_credentials=True,
    allow_methods=["*"], allow_headers=["*"],
)

_key = os.getenv("DEEPSEEK_API_KEY")
if not _key:
    raise RuntimeError("未设置 DEEPSEEK_API_KEY，请在 backend/.env 配置")
_client = OpenAI(api_key=_key, base_url="https://api.deepseek.com")
MODEL = "deepseek-chat"

# 会话内存缓存：session_id -> {"state","history","archive","last_options"}
_SESSIONS: dict[str, dict] = {}


class NewGameRequest(BaseModel):
    archive: dict
    session_id: str | None = None


class ActRequest(BaseModel):
    session_id: str
    action: str


class SessionRequest(BaseModel):
    session_id: str


class LoadRequest(BaseModel):
    savepoint_id: str


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _text_chunks(text: str, size: int = 140) -> list[str]:
    return [text[i:i + size] for i in range(0, len(text), size)] or [""]


def _call_narrative(messages: list[dict]) -> str:
    """叙述调用：从 DeepSeek 流式取完整叙述文本（内部收集后统一分块下发）。"""
    resp = _client.chat.completions.create(
        model=MODEL, messages=messages, temperature=0.85, stream=True,
    )
    parts = []
    for chunk in resp:
        if chunk.choices and chunk.choices[0].delta and chunk.choices[0].delta.content:
            parts.append(chunk.choices[0].delta.content)
    return "".join(parts)


def _call_settle(messages: list[dict]) -> dict:
    """结算调用：要求 JSON 输出，失败重试一次。"""
    for attempt in range(2):
        try:
            resp = _client.chat.completions.create(
                model=MODEL, messages=messages, temperature=0.3,
                response_format={"type": "json_object"},
            )
            text = resp.choices[0].message.content or "{}"
            return json.loads(text)
        except Exception:
            if attempt == 0:
                continue
            return {}
    return {}


def _load_session(session_id: str) -> dict:
    if session_id in _SESSIONS:
        return _SESSIONS[session_id]
    # 冷启动：从磁盘恢复
    try:
        state, history = sm.load_state(session_id)
        sess = {"state": state, "history": history, "archive": {}, "last_options": []}
        _SESSIONS[session_id] = sess
        return sess
    except Exception:
        raise HTTPException(404, "会话不存在，请检查存档列表")


def _run_turn(session_id: str, player_action: str, opening: bool = False):
    """生成叙述 + 结算，应用状态，返回 SSE 生成器。"""
    sess = _load_session(session_id)
    state, history = sess["state"], sess["history"]

    if opening:
        msgs = build_opening_messages(state, sess["archive"])
    else:
        history.append(json.dumps({"role": "user", "content": player_action}, ensure_ascii=False))
        msgs = build_narrative_messages(state, history, player_action)

    narrative = _call_narrative(msgs)
    settle_msgs = build_settle_messages(state, history, narrative)
    settle = _call_settle(settle_msgs)

    options = settle.get("options") or [{"label": "A", "text": "继续前行"}]
    apply_delta(state, settle.get("state_delta") or {})

    history.append(json.dumps({"role": "assistant", "content": narrative}, ensure_ascii=False))
    # 持久化最后选项，供"继续游戏"恢复
    state["meta"]["last_options"] = options
    sess["last_options"] = options
    sess["history"] = history
    sess["state"] = state

    # 每 10 回合自动存档
    if state["meta"]["turn"] % 10 == 0:
        sm.create_savepoint(session_id, state, history)

    def gen():
        for chunk in _text_chunks(narrative):
            yield _sse("text", {"content": chunk})
        yield _sse("delta", {
            "state": state,
            "options": options,
            "notes": settle.get("notes", []),
            "event": settle.get("event", ""),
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
    session_id = req.session_id or uuid.uuid4().hex[:12]
    archive = req.archive
    archive["session_id"] = session_id
    archive["created_at"] = datetime.now().isoformat()
    state = default_state(archive)
    sm.save_state(session_id, state, [])
    _SESSIONS[session_id] = {"state": state, "history": [], "archive": archive, "last_options": []}
    gen = _run_turn(session_id, "", opening=True)
    return StreamingResponse(gen, media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/act")
def act(req: ActRequest):
    _load_session(req.session_id)  # 触发 404 检查
    gen = _run_turn(req.session_id, req.action)
    return StreamingResponse(gen, media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/resume")
def resume(req: SessionRequest):
    """继续游戏：返回最新状态、上轮叙述与选项（不调 AI）。"""
    sess = _load_session(req.session_id)
    state = sess["state"]
    # 上一条 assistant 叙述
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
            "last_narrative": last_narrative, "last_options": options}


@app.post("/api/save")
def save(req: SessionRequest):
    sess = _load_session(req.session_id)
    state, history = sess["state"], sess["history"]
    sp = sm.create_savepoint(req.session_id, state, history)
    sm.save_state(req.session_id, state, history)
    return {"savepoint": sp}


@app.post("/api/load")
def load(req: LoadRequest):
    data = sm.load_savepoint(req.savepoint_id)
    sid = req.savepoint_id.split("-")[0]
    _SESSIONS[sid] = {"state": data["state"], "history": data["history"], "archive": {}, "last_options": []}
    return {"session_id": sid, "state": data["state"]}


@app.post("/api/delete")
def delete(req: SessionRequest):
    d = sm.session_dir(req.session_id)
    if d.exists():
        shutil.rmtree(d)
    _SESSIONS.pop(req.session_id, None)
    return {"ok": True}
