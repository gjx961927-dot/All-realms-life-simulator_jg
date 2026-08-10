"""激活码池：随机码 + 服务器端登记（替代旧的 e^x 公开公式）。

一个码对应一个日期，只有该日期当天能激活；激活后从该日期起 _SUB_DAYS 天有效。
码由站长用 generate_code.py 一次性生成（默认 365 个、每天一个），随机、不可伪造，
只存在服务器 data/activation_codes.json —— 不需要任何人去"算"，输入即用。
"""
from __future__ import annotations

import json
import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CODES_PATH = BASE_DIR / "data" / "activation_codes.json"

# 去掉易混淆的 0/O、1/I，只留大写字母 + 数字，方便口述/输入
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def gen_code() -> str:
    """生成一个 12 位随机码，格式 XXXX-XXXX-XXXX。"""
    raw = "".join(secrets.choice(_ALPHABET) for _ in range(12))
    return f"{raw[:4]}-{raw[4:8]}-{raw[8:]}"


def _norm(s: str) -> str:
    """归一化：去连字符/空白、转大写，容错前端五花八门的粘贴格式。"""
    return "".join(s.split()).replace("-", "").upper()


def load_codes() -> dict[str, str]:
    """读 {日期(YYYY-MM-DD): 激活码}。文件缺失/损坏 → 空 dict。"""
    try:
        data = json.loads(CODES_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def save_codes(mapping: dict[str, str]) -> None:
    """原子写码池。保留已有日期、只补新的，避免改掉已发出的码。"""
    CODES_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = CODES_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(mapping, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, CODES_PATH)


def find_date_by_code(code: str) -> str | None:
    """查一个码绑定的日期（YYYY-MM-DD）。码不在池中 → None。大小写/连字符宽容。"""
    c = _norm(code)
    if not c:
        return None
    for d, stored in load_codes().items():
        if _norm(stored) == c:
            return d
    return None
