""""订阅门禁（爱发电兑换码）端到端测试：激活 / 顺延续费 / 免费试玩上限 / 过期 / 码复用。

TestClient + monkeypatch 把两次 LLM 调用替换为固定返回，不触网、不耗额度。
激活码只来自临时目录的 activation_codes.txt（环境变量 ACTIVATION_CODES 在本套测试中置空）。
"""
import json
import sys
from datetime import datetime, timedelta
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
    monkeypatch.setenv("ACTIVATION_CODES", "")  # 码只来自文件，避免读到真实环境变量
    (tmp_path / "activation_codes.txt").write_text("codeA\ncodeB\n", encoding="utf-8")
    main._SESSIONS.clear()
    monkeypatch.setattr(main, "_stream_narrative", _fake_stream)
    monkeypatch.setattr(main, "_call_settle", _fake_settle)
    return TestClient(main.app)


def _delta_of(resp_text):
    for block in resp_text.split("\n\n"):
        if block.startswith("event: delta"):
            for line in block.splitlines():
                if line.startswith("data:"):
                    return json.loads(line[5:].strip())
    return None


def _new_game(c, sid="e1", cid="dev"):
    resp = c.post("/api/new-game", json={
        "archive": {"character": {"name": "门禁", "innate_soul_power": 5, "origin": "平民"}},
        "session_id": sid, "client_id": cid,
    })
    assert resp.status_code == 200, resp.text
    return _delta_of(resp.text)


def _act(c, sid, cid="dev"):
    resp = c.post("/api/act", json={"session_id": sid, "action": "行动", "client_id": cid})
    assert resp.status_code == 200, resp.text
    return _delta_of(resp.text)


def test_activate_sets_paid_until(client):
    d = client.post("/api/activate", json={"code": "codeA", "client_id": "dev"}).json()
    assert d["paid"] is True
    end = datetime.fromisoformat(d["paid_until"])
    assert timedelta(days=30 - 1) <= end - datetime.now() <= timedelta(days=30 + 1)

    ent = client.post("/api/entitlement", json={"client_id": "dev"}).json()
    assert ent["paid"] is True
    assert ent["paid_until"] == d["paid_until"]
    assert ent["trial_limit"] == 5


def test_activate_invalid_code_400(client):
    r = client.post("/api/activate", json={"code": "not-a-code", "client_id": "dev"})
    assert r.status_code == 400
    assert "无效" in r.json()["detail"]


def test_activate_reused_code_400(client):
    client.post("/api/activate", json={"code": "codeA", "client_id": "dev"})
    # 同一个码给第二个设备用 → 拒绝
    r = client.post("/api/activate", json={"code": "codeA", "client_id": "dev2"})
    assert r.status_code == 400
    assert "已被使用" in r.json()["detail"]
    # 原设备状态不受影响
    ent = client.post("/api/entitlement", json={"client_id": "dev"}).json()
    assert ent["paid"] is True


def test_activate_stacks_days_on_renewal(client, monkeypatch):
    monkeypatch.setattr(main, "ACTIVATION_DAYS", 10)
    d1 = client.post("/api/activate", json={"code": "codeA", "client_id": "dev"}).json()
    d2 = client.post("/api/activate", json={"code": "codeB", "client_id": "dev"}).json()
    delta = datetime.fromisoformat(d2["paid_until"]) - datetime.fromisoformat(d1["paid_until"])
    assert timedelta(days=10 - 1) <= delta <= timedelta(days=10 + 1)


def test_free_trial_counts_turns_and_gates(client, monkeypatch):
    monkeypatch.setattr(main, "FREE_TRIAL_TURNS", 2)
    _new_game(client)      # 试玩 1/2
    _act(client, "e1")     # 试玩 2/2 → 已用尽
    # 第三个回合被门禁拦截
    r = client.post("/api/act", json={"session_id": "e1", "action": "再来", "client_id": "dev"})
    assert r.status_code == 403
    assert "免费试玩" in r.json()["detail"]

    # 激活后立即可继续
    client.post("/api/activate", json={"code": "codeA", "client_id": "dev"})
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
    client.post("/api/activate", json={"code": "codeA", "client_id": "dev"})
    r2 = client.post("/api/new-game", json={
        "archive": {"character": {"name": "X", "innate_soul_power": 5, "origin": "平民"}},
        "session_id": "z1", "client_id": "dev",
    })
    assert r2.status_code == 200


def test_paid_user_exempt_from_trial(client, monkeypatch):
    monkeypatch.setattr(main, "FREE_TRIAL_TURNS", 1)
    client.post("/api/activate", json={"code": "codeA", "client_id": "dev"})
    _new_game(client)
    _act(client, "e1")   # 超过试玩上限仍放行（已激活）
    _act(client, "e1")
    assert client.post("/api/entitlement", json={"client_id": "dev"}).json()["paid"] is True


def test_expired_subscription_treated_as_unpaid(client, monkeypatch):
    monkeypatch.setattr(main, "ACTIVATION_DAYS", -1)  # paid_until 在昨天 → 已过期
    client.post("/api/activate", json={"code": "codeA", "client_id": "dev"})
    ent = client.post("/api/entitlement", json={"client_id": "dev"}).json()
    assert ent["paid"] is False  # 过期即视为未订阅

    # 过期后走试玩额度：new-game 仍允许（还有试玩）
    r = client.post("/api/new-game", json={
        "archive": {"character": {"name": "X", "innate_soul_power": 5, "origin": "平民"}},
        "session_id": "x1", "client_id": "dev",
    })
    assert r.status_code == 200


def test_concurrent_redeem_same_code_only_once(client):
    """并发兑换同一码：登记表锁保证只有一个设备激活成功（防码被重复出售）。"""
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=2) as ex:
        futs = [ex.submit(client.post, "/api/activate",
                          json={"code": "codeA", "client_id": f"dev{i}"}) for i in range(2)]
        codes = sorted(f.result().status_code for f in futs)
    assert codes == [200, 400]


def test_activation_persists_across_restart(client):
    """激活状态落盘 activations.json，服务重启（清内存）后仍有效。"""
    client.post("/api/activate", json={"code": "codeA", "client_id": "dev"})
    main._SESSIONS.clear()
    ent = client.post("/api/entitlement", json={"client_id": "dev"}).json()
    assert ent["paid"] is True


def test_codes_load_from_file_and_env(monkeypatch, tmp_path):
    monkeypatch.setattr(sm, "ACTIVATIONS_PATH", tmp_path / "activations.json")
    (tmp_path / "activation_codes.txt").write_text("fileCode1\n# 注释行\nfileCode2\n", encoding="utf-8")
    monkeypatch.setenv("ACTIVATION_CODES", "envCode1,envCode2")
    codes = main._load_activation_codes()
    assert {"fileCode1", "fileCode2", "envCode1", "envCode2"} <= codes
    assert "# 注释行" not in codes


def test_reserved_client_id_no_corruption(client):
    """以内部保留键（_used_codes）当 client_id：不 500、不覆盖已用码、不写登记表。"""
    client.post("/api/activate", json={"code": "codeA", "client_id": "dev"})

    r = client.post("/api/entitlement", json={"client_id": "_used_codes"})
    assert r.status_code == 200  # 读保留键不 500
    r2 = client.post("/api/activate", json={"code": "codeA", "client_id": "dev2"})
    assert r2.status_code == 400 and "已被使用" in r2.json()["detail"]  # 已用码仍被拒绝

    # 以保留键开新局：放行但不写登记表（不覆盖 used_codes）
    _new_game(client, sid="rc1", cid="_used_codes")
    r3 = client.post("/api/activate", json={"code": "codeB", "client_id": "dev3"})
    assert r3.status_code == 200  # codeB 未被"使用"到保留键上，仍可兑换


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
