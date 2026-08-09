"""会话持久化与存档点。状态 + 对白历史 落盘为 JSON。"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
SAVES_DIR = BASE_DIR / "data" / "saves"


def session_dir(session_id: str) -> Path:
    d = SAVES_DIR / session_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def save_state(session_id: str, state: dict, history: list[str]) -> Path:
    d = session_dir(session_id)
    (d / "state.json").write_text(
        json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    (d / "history.jsonl").write_text(
        "\n".join(history) + ("\n" if history else ""), encoding="utf-8")
    return d


def load_state(session_id: str) -> tuple[dict, list[str]]:
    d = session_dir(session_id)
    state = json.loads((d / "state.json").read_text(encoding="utf-8"))
    raw = (d / "history.jsonl").read_text(encoding="utf-8") if (d / "history.jsonl").exists() else ""
    history = [l.strip() for l in raw.splitlines() if l.strip()]
    return state, history


def create_savepoint(session_id: str, state: dict, history: list[str]) -> dict:
    d = session_dir(session_id) / "savepoints"
    d.mkdir(exist_ok=True)
    ts = time.strftime("%Y%m%d-%H%M%S")
    sp_id = f"{session_id}-{ts}"
    (d / f"{sp_id}.json").write_text(
        json.dumps({"state": state, "history": history}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    return {
        "id": sp_id, "time": ts, "turn": state["meta"]["turn"],
        "place": state["location"]["place"], "name": state["character"]["name"],
        "soul_level": state["character"]["soul_level"],
    }


def list_sessions() -> list[dict]:
    out = []
    if SAVES_DIR.exists():
        for d in SAVES_DIR.iterdir():
            p = d / "state.json"
            if d.is_dir() and p.exists():
                st = json.loads(p.read_text(encoding="utf-8"))
                out.append({
                    "session_id": d.name,
                    "name": st["character"]["name"],
                    "soul_level": st["character"]["soul_level"],
                    "turn": st["meta"]["turn"],
                    "place": st["location"]["place"],
                    "date": st["location"]["date"],
                })
    return sorted(out, key=lambda x: x["session_id"], reverse=True)


def load_savepoint(savepoint_id: str) -> dict:
    if SAVES_DIR.exists():
        for d in SAVES_DIR.iterdir():
            p = d / "savepoints" / f"{savepoint_id}.json"
            if p.exists():
                return json.loads(p.read_text(encoding="utf-8"))
    raise FileNotFoundError(f"存档不存在: {savepoint_id}")
