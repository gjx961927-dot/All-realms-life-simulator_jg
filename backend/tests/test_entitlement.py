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


def test_activation_returns_subscription_token(client):
    """激活成功后返回订阅凭证，且续费沿用同一凭证；查询接口不返回凭证（防泄露）。"""
    d = client.post("/api/activate", json={"code": "codeA", "client_id": "dev"}).json()
    tok = d["subscription_token"]
    assert tok and len(tok) == 32

    # 凭证只在激活/恢复响应里下发，查询接口不返回（避免 client_id 泄露即被盗凭证）
    ent = client.post("/api/entitlement", json={"client_id": "dev"}).json()
    assert "subscription_token" not in ent

    # 续费（再输一个码）沿用同一凭证，不换
    d2 = client.post("/api/activate", json={"code": "codeB", "client_id": "dev"}).json()
    assert d2["subscription_token"] == tok


def test_restore_on_new_device(client):
    """换设备：在新设备输入订阅凭证即恢复订阅（拿到同一到期日）。"""
    d1 = client.post("/api/activate", json={"code": "codeA", "client_id": "dev1"}).json()
    tok = d1["subscription_token"]

    r = client.post("/api/restore", json={"token": tok, "client_id": "dev2"})
    assert r.status_code == 200
    assert r.json()["paid_until"] == d1["paid_until"]
    assert r.json()["subscription_token"] == tok

    ent2 = client.post("/api/entitlement", json={"client_id": "dev2"}).json()
    assert ent2["paid"] is True
    assert ent2["paid_until"] == d1["paid_until"]
    # 旧设备不受影响
    ent1 = client.post("/api/entitlement", json={"client_id": "dev1"}).json()
    assert ent1["paid"] is True


def test_restore_picks_up_latest_renewal(client, monkeypatch):
    """任一设备续费后，恢复凭证的另一个设备应拿到最新到期日（凭证是权威）。"""
    monkeypatch.setattr(main, "ACTIVATION_DAYS", 10)
    d1 = client.post("/api/activate", json={"code": "codeA", "client_id": "dev1"}).json()
    tok = d1["subscription_token"]
    client.post("/api/restore", json={"token": tok, "client_id": "dev2"})

    # dev1 续费 +10 天
    d1b = client.post("/api/activate", json={"code": "codeB", "client_id": "dev1"}).json()
    assert d1b["paid_until"] != d1["paid_until"]

    # dev2 再恢复 → 应拿到续费后的最新到期日（而非恢复时的旧值）
    r = client.post("/api/restore", json={"token": tok, "client_id": "dev2"})
    assert r.status_code == 200
    assert r.json()["paid_until"] == d1b["paid_until"]


def test_restore_invalid_and_expired_token(client, monkeypatch):
    r = client.post("/api/restore", json={"token": "BADTOKEN" * 4, "client_id": "dev2"})
    assert r.status_code == 400
    assert "无效" in r.json()["detail"]

    # 过期凭证：激活后把到期日拨到昨天再恢复
    monkeypatch.setattr(main, "ACTIVATION_DAYS", -1)
    d = client.post("/api/activate", json={"code": "codeA", "client_id": "dev1"}).json()
    r2 = client.post("/api/restore", json={"token": d["subscription_token"], "client_id": "dev2"})
    assert r2.status_code == 400
    assert "过期" in r2.json()["detail"]


def test_restore_normalizes_token_input(client):
    """输入大小写、带连字符/空格的凭证也能识别（前端复制的是分组显示格式）。"""
    d = client.post("/api/activate", json={"code": "codeA", "client_id": "dev1"}).json()
    tok = d["subscription_token"]
    messy = f"{tok[:4]}-{tok[4:8]} {tok[8:12].lower()}-{tok[12:]}"
    r = client.post("/api/restore", json={"token": messy, "client_id": "dev2"})
    assert r.status_code == 200


def test_restore_resets_trial_on_new_device(client, monkeypatch):
    """新设备之前已用过试玩，恢复订阅后试玩清零（不再计）。"""
    monkeypatch.setattr(main, "FREE_TRIAL_TURNS", 1)
    _new_game(client, sid="trial1", cid="dev2")  # dev2 消耗 1 次试玩
    ent = client.post("/api/entitlement", json={"client_id": "dev2"}).json()
    assert ent["trial_used"] == 1

    d = client.post("/api/activate", json={"code": "codeA", "client_id": "dev1"}).json()
    r = client.post("/api/restore", json={"token": d["subscription_token"], "client_id": "dev2"})
    assert r.status_code == 200
    ent2 = client.post("/api/entitlement", json={"client_id": "dev2"}).json()
    assert ent2["paid"] is True
    assert ent2["trial_used"] == 0


def test_restore_does_not_downgrade_paid_device(client, monkeypatch):
    """已订阅设备误输一个更短期的凭证：保留本设备现有（更长）订阅，不降级。"""
    monkeypatch.setattr(main, "ACTIVATION_DAYS", 30)
    d1 = client.post("/api/activate", json={"code": "codeA", "client_id": "dev1"}).json()  # +30 天
    monkeypatch.setattr(main, "ACTIVATION_DAYS", 1)
    d2 = client.post("/api/activate", json={"code": "codeB", "client_id": "dev2"}).json()  # +1 天

    r = client.post("/api/restore", json={"token": d2["subscription_token"], "client_id": "dev1"})
    assert r.status_code == 200
    assert r.json()["paid_until"] == d1["paid_until"]                      # 不降级到短凭证
    assert r.json()["subscription_token"] == d1["subscription_token"]      # 保留原凭证

    ent = client.post("/api/entitlement", json={"client_id": "dev1"}).json()
    assert ent["paid_until"] == d1["paid_until"]


def test_restore_upgrades_to_longer_token(client, monkeypatch):
    """已订阅设备换绑一个更长期的凭证：按更长到期日升级绑定。"""
    monkeypatch.setattr(main, "ACTIVATION_DAYS", 30)
    d1 = client.post("/api/activate", json={"code": "codeA", "client_id": "dev1"}).json()
    monkeypatch.setattr(main, "ACTIVATION_DAYS", 60)
    d2 = client.post("/api/activate", json={"code": "codeB", "client_id": "dev2"}).json()

    r = client.post("/api/restore", json={"token": d2["subscription_token"], "client_id": "dev1"})
    assert r.status_code == 200
    assert r.json()["paid_until"] == d2["paid_until"]
    assert r.json()["subscription_token"] == d2["subscription_token"]


def test_restore_token_with_embedded_whitespace(client):
    """凭证复制换行 / 含 Tab 也能恢复（宽容清洗所有非十六进制字符）。"""
    d = client.post("/api/activate", json={"code": "codeA", "client_id": "dev1"}).json()
    tok = d["subscription_token"]
    for messy in (tok[:8] + "\n" + tok[8:], tok[:8] + "\t" + tok[8:], tok.lower()):
        r = client.post("/api/restore", json={"token": messy, "client_id": "dev2"})
        assert r.status_code == 200, messy


def test_legacy_paid_record_migrates_on_first_activate(client, monkeypatch):
    """旧版登记表（只有 paid_until、无凭证）兼容：直接可玩，首次续费补发凭证迁入 _tokens。"""
    future = (datetime.now() + timedelta(days=20)).isoformat()
    sm.ACTIVATIONS_PATH.write_text(
        json.dumps({"dev1": {"paid_until": future}}), encoding="utf-8")

    ent = client.post("/api/entitlement", json={"client_id": "dev1"}).json()
    assert ent["paid"] is True
    assert ent["paid_until"] == future
    # 旧版用户可直接开新局
    r = client.post("/api/new-game", json={
        "archive": {"character": {"name": "旧", "innate_soul_power": 5, "origin": "平民"}},
        "session_id": "leg", "client_id": "dev1",
    })
    assert r.status_code == 200
    # 续费时补发凭证并迁入 _tokens（后续可跨设备恢复）
    monkeypatch.setattr(main, "ACTIVATION_DAYS", 10)
    d = client.post("/api/activate", json={"code": "codeA", "client_id": "dev1"}).json()
    assert d["subscription_token"]
    assert client.post("/api/restore", json={"token": d["subscription_token"], "client_id": "dev2"}).status_code == 200


def test_token_survives_restart_and_restore(client):
    """凭证权威表（_tokens）落盘，模拟重启后换设备仍可凭它恢复。"""
    d = client.post("/api/activate", json={"code": "codeA", "client_id": "dev1"}).json()
    tok = d["subscription_token"]
    main._SESSIONS.clear()  # 模拟服务重启（登记表在磁盘上）
    r = client.post("/api/restore", json={"token": tok, "client_id": "dev2"})
    assert r.status_code == 200
    assert r.json()["paid_until"] == d["paid_until"]


def test_reserved_key_tokens_client_id(client):
    """以内部保留键 _tokens 当 client_id：拒绝，不覆盖凭证权威表。"""
    d = client.post("/api/activate", json={"code": "codeA", "client_id": "dev"}).json()
    tok = d["subscription_token"]
    r = client.post("/api/activate", json={"code": "codeB", "client_id": "_tokens"})
    assert r.status_code == 400
    r2 = client.post("/api/restore", json={"token": tok, "client_id": "_tokens"})
    assert r2.status_code == 400
    # 凭证权威表未被破坏：dev2 仍能凭凭证恢复
    assert client.post("/api/restore", json={"token": tok, "client_id": "dev2"}).status_code == 200


def test_malformed_tokens_does_not_500(client):
    """activations.json 里 _tokens 结构异常（如数组）时不 500，按未激活处理。"""
    sm.ACTIVATIONS_PATH.write_text(
        json.dumps({"dev": {"paid_until": "x", "subscription_token": "T"}, "_tokens": ["bad"]}),
        encoding="utf-8")
    ent = client.post("/api/entitlement", json={"client_id": "dev"}).json()
    assert ent["paid"] is False
    # 门禁走试玩额度而非 500
    r = client.post("/api/new-game", json={
        "archive": {"character": {"name": "X", "innate_soul_power": 5, "origin": "平民"}},
        "session_id": "m1", "client_id": "dev",
    })
    assert r.status_code == 200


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
