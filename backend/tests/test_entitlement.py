""""订阅门禁（微信收款 · 无状态激活码）端到端测试。

激活码格式 YYYYMMDD-XXXX：前半到期日期、后半防伪签名（SHA256(日期+SECRET_KEY) 前 4 位大写）。
无状态：不登记已用码、无订阅凭证，同一码任意设备可用。测试用 _code() 按 main 的算法
现算合法码，再验证激活/续费/试玩/过期/限流/多端共享等行为。

TestClient + monkeypatch 把两次 LLM 调用替换为固定返回，不触网、不耗额度。
"""
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from fastapi.testclient import TestClient

import main
from game import save_manager as sm


def _fake_stream(messages, api_key=None, flush=48, max_tokens=None):
    yield "这是一段测试叙述，讲述主角此刻的处境。"


def _fake_settle(messages, api_key=None):
    return {
        "options": [{"label": "A", "text": "测试A"}, {"label": "B", "text": "测试B"}],
        "state_delta": {"gold": 10},
        "notes": ["一条测试笔记"],
        "event": "测试事件",
    }


@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(sm, "SAVES_DIR", tmp_path)
    monkeypatch.setattr(sm, "ACTIVATIONS_PATH", tmp_path / "activations.json")
    monkeypatch.setattr(main, "SECRET_KEY", "test-secret-key")  # 固定密钥，测试可复现
    main._SESSIONS.clear()
    main._activate_history.clear()  # 限流按 IP 记，隔离到每个用例
    monkeypatch.setattr(main, "_stream_narrative", _fake_stream)
    monkeypatch.setattr(main, "_call_settle", _fake_settle)
    return TestClient(main.app)


def _code(days: int) -> str:
    """生成一个到期日 = 今天 + days 天的合法唯一激活码（随机号 + main 里的签名算法）。"""
    d = (date.today() + timedelta(days=days)).strftime("%Y%m%d")
    nonce = "A1B2"  # 固定随机号，测试可复现
    return f"{d}-{nonce}-{main._code_signature(d, nonce)}"


def _expiry_end(days: int) -> str:
    """_code(days) 对应到期日 23:59:59 的 iso（与后端 _verify_code 的算法一致）。"""
    d = date.today() + timedelta(days=days)
    return (datetime.combine(d, datetime.min.time()) + timedelta(days=1) - timedelta(seconds=1)).isoformat()


def _delta_of(resp_text):
    for block in resp_text.split("\n\n"):
        if block.startswith("event: delta"):
            for line in block.splitlines():
                if line.startswith("data:"):
                    return json.loads(line[5:].strip())
    return None


def _new_game(c, sid="e1", cid="dev", code=None):
    body = {
        "archive": {"character": {"name": "门禁", "innate_soul_power": 5, "origin": "平民"}},
        "session_id": sid, "client_id": cid,
    }
    if code:
        body["code"] = code
    resp = c.post("/api/new-game", json=body)
    assert resp.status_code == 200, resp.text
    return _delta_of(resp.text)


def _act(c, sid, cid="dev", code=None):
    body = {"session_id": sid, "action": "行动", "client_id": cid}
    if code:
        body["code"] = code
    resp = c.post("/api/act", json=body)
    assert resp.status_code == 200, resp.text
    return _delta_of(resp.text)


def test_code_helpers():
    """签名/解析/校验算法自洽：确定性、大小写与连字符宽容、非法一律拒绝。"""
    d = (date.today() + timedelta(days=30)).strftime("%Y%m%d")
    nonce = "A1B2"
    sig = main._code_signature(d, nonce)
    assert sig and len(sig) == 4 and sig.isalnum()
    assert main._parse_code(f"{d}-{nonce}-{sig}") == (d, nonce, sig)
    assert main._parse_code(f"{d}{nonce.lower()}{sig.lower()}") == (d, nonce, sig)  # 小写 + 去连字符
    assert main._parse_code("garbage!!!") == ("", "", "")         # 非法 → 空三元组
    assert main._parse_code(f"{d}-{nonce}") == ("", "", "")        # 缺签名 → 非法

    ok, until = main._verify_code(f"{d}-{nonce}-{sig}")
    assert ok is True and until == _expiry_end(30)
    assert main._verify_code(f"{d}-{nonce}-0000")[0] is False     # 签名不符
    assert main._verify_code(_code(-1))[0] is False               # 过期
    assert main._verify_code("20261301-A1B2-AAAA")[0] is False    # 非法日期（13 月）


def test_activate_sets_paid_until(client):
    d = client.post("/api/activate", json={"code": _code(30), "client_id": "dev"}).json()
    assert d["paid"] is True
    assert d["paid_until"] == _expiry_end(30)

    ent = client.post("/api/entitlement", json={"client_id": "dev"}).json()
    assert ent["paid"] is True
    assert ent["paid_until"] == d["paid_until"]
    assert ent["trial_limit"] == 5


def test_activate_normalizes_input(client):
    """小写 / 带连字符与空白的码也能识别（前端复制的格式可能五花八门）。"""
    c = _code(30).lower()
    messy = f"{c[:4]} -{c[4:8]} {c[8:]}\t"
    d = client.post("/api/activate", json={"code": messy, "client_id": "dev"}).json()
    assert d["paid"] is True
    assert d["paid_until"] == _expiry_end(30)


def test_activate_requires_client_id(client):
    r = client.post("/api/activate", json={"code": _code(30)})
    assert r.status_code == 400
    assert "设备标识" in r.json()["detail"]


def test_activate_invalid_code_400(client):
    r = client.post("/api/activate", json={"code": "20260909-A1B2-0000", "client_id": "dev"})
    assert r.status_code == 400
    assert "无效" in r.json()["detail"]


def test_activate_expired_code_400(client):
    r = client.post("/api/activate", json={"code": _code(-1), "client_id": "dev"})
    assert r.status_code == 400
    assert "过期" in r.json()["detail"]


def test_activate_rate_limited(client):
    """单 IP 每窗口超过 5 次尝试 → 429（防暴力穷举签名）。"""
    for _ in range(main._ACTIVATE_LIMIT):
        r = client.post("/api/activate", json={"code": "garbage", "client_id": "devx"})
        assert r.status_code == 400  # 前 5 次都是"无效码"，未触发限流
    r6 = client.post("/api/activate", json={"code": _code(30), "client_id": "newdev"})
    assert r6.status_code == 429
    assert "频繁" in r6.json()["detail"]


def test_free_trial_counts_turns_and_gates(client, monkeypatch):
    monkeypatch.setattr(main, "FREE_TRIAL_TURNS", 2)
    _new_game(client)      # 试玩 1/2
    _act(client, "e1")     # 试玩 2/2 → 已用尽
    r = client.post("/api/act", json={"session_id": "e1", "action": "再来", "client_id": "dev"})
    assert r.status_code == 403
    assert "免费试玩" in r.json()["detail"]

    # 激活后立即可继续
    client.post("/api/activate", json={"code": _code(30), "client_id": "dev"})
    r2 = client.post("/api/act", json={"session_id": "e1", "action": "订阅后行动", "client_id": "dev"})
    assert r2.status_code == 200
    assert _delta_of(r2.text)["state"]["meta"]["turn"] == 3


def test_new_game_blocked_when_no_trial(client, monkeypatch):
    monkeypatch.setattr(main, "FREE_TRIAL_TURNS", 0)
    r = client.post("/api/new-game", json={
        "archive": {"character": {"name": "X", "innate_soul_power": 5, "origin": "平民"}},
        "session_id": "z1", "client_id": "dev",
    })
    assert r.status_code == 403

    # 激活后放行
    client.post("/api/activate", json={"code": _code(30), "client_id": "dev"})
    r2 = client.post("/api/new-game", json={
        "archive": {"character": {"name": "X", "innate_soul_power": 5, "origin": "平民"}},
        "session_id": "z1", "client_id": "dev",
    })
    assert r2.status_code == 200


def test_paid_user_exempt_from_trial(client, monkeypatch):
    monkeypatch.setattr(main, "FREE_TRIAL_TURNS", 1)
    client.post("/api/activate", json={"code": _code(30), "client_id": "dev"})
    _new_game(client)
    _act(client, "e1")   # 超过试玩上限仍放行（已激活）
    _act(client, "e1")
    assert client.post("/api/entitlement", json={"client_id": "dev"}).json()["paid"] is True


def test_code_works_on_any_device(client, monkeypatch):
    """无状态多端：码在哪台设备激活过都不重要，任意设备带着同一码直接可用。"""
    monkeypatch.setattr(main, "FREE_TRIAL_TURNS", 0)
    c = _code(30)
    client.post("/api/activate", json={"code": c, "client_id": "dev1"})
    # dev2 从未激活，但请求带码 → 放行
    _new_game(client, sid="d2", cid="dev2", code=c)
    # dev2 不带码、无试玩 → 403
    r = client.post("/api/new-game", json={
        "archive": {"character": {"name": "Z", "innate_soul_power": 5, "origin": "平民"}},
        "session_id": "d2b", "client_id": "dev2",
    })
    assert r.status_code == 403


def test_code_passed_in_act_body_skips_gate(client, monkeypatch):
    """带码的 act 请求直接放行，且不消耗试玩次数。"""
    monkeypatch.setattr(main, "FREE_TRIAL_TURNS", 1)
    c = _code(30)
    _new_game(client, sid="g1", cid="dev")   # 消耗 1 次试玩 → 已用尽
    r = client.post("/api/act", json={"session_id": "g1", "action": "带码行动", "client_id": "dev", "code": c})
    assert r.status_code == 200
    assert _delta_of(r.text)["state"]["meta"]["turn"] == 2
    ent = client.post("/api/entitlement", json={"client_id": "dev", "code": c}).json()
    assert ent["paid"] is True
    assert ent["trial_used"] == 1  # 已订阅不计试玩


def test_entitlement_verifies_stored_code(client):
    """查询接口带 code 时无状态校验；不带 code 时读登记表镜像（激活后已写盘）。"""
    c = _code(30)
    d = client.post("/api/activate", json={"code": c, "client_id": "dev"}).json()
    ent = client.post("/api/entitlement", json={"client_id": "dev"}).json()
    assert ent["paid"] is True
    assert ent["paid_until"] == d["paid_until"]
    # 未激活的设备带同一码查询 → 同样判定已订阅
    ent2 = client.post("/api/entitlement", json={"client_id": "other", "code": c}).json()
    assert ent2["paid"] is True


def test_renewal_with_new_code(client):
    """续费 = 输入到期日更晚的新码：paid_until 更新到新码到期日。"""
    d1 = client.post("/api/activate", json={"code": _code(10), "client_id": "dev"}).json()
    assert d1["paid_until"] == _expiry_end(10)
    d2 = client.post("/api/activate", json={"code": _code(30), "client_id": "dev"}).json()
    assert d2["paid_until"] == _expiry_end(30)


def test_shorter_code_does_not_downgrade(client):
    """已订阅更长期限后误输更短的新码：保留更长的到期日，不降级。"""
    d1 = client.post("/api/activate", json={"code": _code(30), "client_id": "dev"}).json()
    d2 = client.post("/api/activate", json={"code": _code(5), "client_id": "dev"}).json()
    assert d2["paid_until"] == d1["paid_until"]


def test_legacy_paid_record_still_honored(client):
    """旧版登记表（只有 paid_until）兼容：仍视为已订阅。"""
    future = (datetime.now() + timedelta(days=20)).isoformat()
    sm.ACTIVATIONS_PATH.write_text(json.dumps({"dev1": {"paid_until": future}}), encoding="utf-8")
    ent = client.post("/api/entitlement", json={"client_id": "dev1"}).json()
    assert ent["paid"] is True
    assert ent["paid_until"] == future


def test_malformed_record_does_not_500(client):
    """activations.json 里 paid_until 结构异常时按未激活处理，不 500。"""
    sm.ACTIVATIONS_PATH.write_text(json.dumps({"dev": {"paid_until": "x"}}), encoding="utf-8")
    ent = client.post("/api/entitlement", json={"client_id": "dev"}).json()
    assert ent["paid"] is False
    r = client.post("/api/new-game", json={
        "archive": {"character": {"name": "X", "innate_soul_power": 5, "origin": "平民"}},
        "session_id": "m1", "client_id": "dev",
    })
    assert r.status_code == 200


def test_activation_persists_across_restart(client):
    """激活成功把 paid_until 镜像写盘，服务重启（清内存）后本机仍视为已订阅。"""
    client.post("/api/activate", json={"code": _code(30), "client_id": "dev"})
    main._SESSIONS.clear()
    ent = client.post("/api/entitlement", json={"client_id": "dev"}).json()
    assert ent["paid"] is True


def test_failed_turn_does_not_consume_trial(client, monkeypatch):
    """回合生成失败（error 事件）不记试玩次数。"""
    monkeypatch.setattr(main, "FREE_TRIAL_TURNS", 1)

    def boom(messages, api_key=None, flush=48, max_tokens=None):
        raise RuntimeError("boom")

    monkeypatch.setattr(main, "_stream_narrative", boom)
    r = client.post("/api/new-game", json={
        "archive": {"character": {"name": "X", "innate_soul_power": 5, "origin": "平民"}},
        "session_id": "f1", "client_id": "dev",
    })
    assert r.status_code == 200
    assert "event: error" in r.text
    ent = client.post("/api/entitlement", json={"client_id": "dev"}).json()
    assert ent["trial_used"] == 0  # 失败回合不扣次数
