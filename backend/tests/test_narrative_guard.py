"""叙述防护测试：退化输出（占位词/过短）自愈重试 + 提示词防占位词 + 建世界提示词正文优先。

背景：自建世界游玩偶发"只有选项、没有正文"——退化 rulebook 使叙述阶段偶发输出
"叙述。"占位词且自愈循环。修复为三层防护：
  1. 提示词明确禁止占位词/纯选项清单当正文；
  2. _run_turn 叙述低于 NARRATIVE_MIN_CHARS 时带纠偏指令重试一次（有界，不无限重试）；
  3. 建世界 BUILD_PROMPT 要求生成的规则书"正文优先"。

所有 LLM 调用均替换为固定生成器，不触网、不耗额度。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

import main
from game import save_manager as sm
from game import worlds
from game.prompt_builder import build_narrative_messages, build_opening_messages
from game.state_schema import default_state
from game.world_builder import BUILD_PROMPT

_PROSE = ("晨光穿过青云宗大殿的窗棂，落在一个白发老者的肩头。他看着林晚，缓缓开口："
          "\"你终于来了。天澜秘境的钥匙，在你身上吧。\"林晚握紧怀中的半块玉牌，点了点头。")

_ARCHIVE = {"character": {"name": "林晚", "gender": "男", "age": 18, "identity": "青云宗弟子"}}


def _fake_settle(messages, api_key=None):
    return {
        "options": [
            {"label": "A", "text": "测试A", "recommended": True},
            {"label": "B", "text": "测试B"},
        ],
        "state_delta": {"gold": 10},
        "notes": ["一条测试笔记"],
        "event": "测试事件",
    }


@pytest.fixture()
def M(monkeypatch, tmp_path):
    """隔离真实数据：临时数据目录 + 固定结算替换；叙述按用例各自替换。"""
    monkeypatch.setattr(sm, "SAVES_DIR", tmp_path)
    monkeypatch.setattr(sm, "ACTIVATIONS_PATH", tmp_path / "activations.json")
    main._SESSIONS.clear()
    return main


def _new_session(M, sid="s1"):
    world = worlds.get_world("douluo")
    state = default_state(_ARCHIVE, world)
    M._SESSIONS[sid] = M._new_session(state, [], _ARCHIVE)
    return state


def _run_turn_sse(M, sid="s1", action="去藏经阁查玉牌线索", opening=False):
    """驱动 _run_turn，收集全部 SSE 事件，返回 (narrative, options, error)。"""
    gen = M._run_turn(sid, action, opening=opening, api_key="sk-test",
                      freedom=3, client_id="test")
    texts, delta, error = [], None, None
    for ev in gen:
        evt = ev.split("\n", 1)[0].replace("event: ", "")
        if "\ndata: " in ev:
            data = json.loads(ev.split("\ndata: ", 1)[1])
        else:
            data = {}
        if evt == "text":
            texts.append(data.get("content", ""))
        elif evt == "delta":
            delta = data
        elif evt == "error":
            error = data
    return "".join(texts), (delta or {}).get("options", []), error


# ── 自愈重试链路 ─────────────────────────────────────
def test_placeholder_narrative_triggers_retry_and_keeps_prose(M, monkeypatch):
    """叙述退化（'叙述。'）→ 触发一次纠偏重试；玩家看到正文，历史与回合记录只落账正文。"""
    calls = {"n": 0}

    def fake_stream(messages, api_key=None, flush=48, max_tokens=None):
        calls["n"] += 1
        if calls["n"] == 1:
            yield "叙述。"
        else:
            yield _PROSE

    monkeypatch.setattr(M, "_stream_narrative", fake_stream)
    monkeypatch.setattr(M, "_call_settle", _fake_settle)
    _new_session(M)

    narrative, options, error = _run_turn_sse(M, opening=True)

    assert calls["n"] == 2                      # 退化触发了一次重试
    assert error is None
    assert _PROSE in narrative                  # 玩家最终收到完整正文
    sess = M._SESSIONS["s1"]
    last = json.loads(sess["history"][-1])
    assert last["role"] == "assistant"
    assert last["content"] == _PROSE            # 占位词"叙述。"已剔除，不入历史
    assert sess["turns"][-1]["narrative"] == _PROSE
    assert options                             # 结算选项照常产出


def test_normal_narrative_does_not_retry(M, monkeypatch):
    """正常正文不触发重试：一次调用搞定，不浪费额度。"""
    calls = {"n": 0}

    def fake_stream(messages, api_key=None, flush=48, max_tokens=None):
        calls["n"] += 1
        yield _PROSE

    monkeypatch.setattr(M, "_stream_narrative", fake_stream)
    monkeypatch.setattr(M, "_call_settle", _fake_settle)
    _new_session(M)

    narrative, options, error = _run_turn_sse(M, opening=True)

    assert calls["n"] == 1
    assert error is None
    assert len(narrative.strip()) >= M.NARRATIVE_MIN_CHARS
    assert options


def test_bounded_retry_when_retry_also_degenerate(M, monkeypatch):
    """重试仍退化时有界循环（上限 2 次）+ 兜底模板叙述填补。"""
    calls = {"n": 0}

    def fake_stream(messages, api_key=None, flush=48, max_tokens=None):
        calls["n"] += 1
        yield "。"

    monkeypatch.setattr(M, "_stream_narrative", fake_stream)
    monkeypatch.setattr(M, "_call_settle", _fake_settle)
    _new_session(M)

    narrative, options, error = _run_turn_sse(M, opening=True)

    assert calls["n"] == 3                      # 初始 + 2 次重试（有界）
    assert error is None
    assert len(narrative.strip()) >= M.NARRATIVE_MIN_CHARS  # 兜底模板填充
    assert options                             # 结算兜底选项仍在


# ── 剥选项块自愈（"纯选项清单"叙述）─────────────────────────
def test_strip_options_block_removes_marker_block():
    """【选项】标记后的整段被剥掉，正文保留。"""
    text = "晨光洒进大殿，你缓步上前。\n【选项】\nA. 去修炼\nB. 去秘境"
    assert main._strip_options_block(text) == "晨光洒进大殿，你缓步上前。"


def test_strip_options_block_removes_trailing_option_lines():
    """无【选项】标记时，结尾连排 ≥2 行选项被剥掉。"""
    text = "你站在山门前。\nA. 进山\nB. 绕路\nC. 问路"
    assert main._strip_options_block(text) == "你站在山门前。"


def test_strip_options_block_keeps_prose_untouched():
    text = "晨光洒进大殿，玄机真人正看着你。"
    assert main._strip_options_block(text) == text


def test_options_only_narrative_triggers_retry(M, monkeypatch):
    """整段是选项清单（>30 字，旧长度自愈不触发）→ 剥完为空 → 纠偏重试，存正文。"""
    opts_only = "A. 去藏经阁查玉牌\nB. 向玄机真人请教\nC. 独自闭关修炼\nD. 下山历练"
    calls = {"n": 0}

    def fake_stream(messages, api_key=None, flush=48, max_tokens=None):
        calls["n"] += 1
        if calls["n"] == 1:
            yield opts_only
        else:
            yield _PROSE

    monkeypatch.setattr(M, "_stream_narrative", fake_stream)
    monkeypatch.setattr(M, "_call_settle", _fake_settle)
    _new_session(M)

    narrative, options, error = _run_turn_sse(M, opening=True)

    assert calls["n"] == 2                      # 剥完为空 → 触发重试
    assert error is None
    sess = M._SESSIONS["s1"]
    assert json.loads(sess["history"][-1])["content"] == _PROSE  # 入库的是正文
    assert sess["turns"][-1]["narrative"] == _PROSE
    assert options


def test_prose_with_options_stored_clean(M, monkeypatch):
    """正文 + 【选项】→ 入库剥掉选项，只留干净正文；正文足长不重试。"""
    prose = "晨光洒进大殿，你缓步上前，向端坐的玄机真人深深行礼。殿内香炉青烟袅袅，他缓缓开口。"
    mixed = f"{prose}\n【选项】\nA. 上前行礼\nB. 环顾四周"
    calls = {"n": 0}

    def fake_stream(messages, api_key=None, flush=48, max_tokens=None):
        calls["n"] += 1
        yield mixed

    monkeypatch.setattr(M, "_stream_narrative", fake_stream)
    monkeypatch.setattr(M, "_call_settle", _fake_settle)
    _new_session(M)

    narrative, options, error = _run_turn_sse(M, opening=True)

    assert calls["n"] == 1                      # 正文足长，不重试
    assert error is None
    assert options
    stored = M._SESSIONS["s1"]["turns"][-1]["narrative"]
    assert stored == prose
    assert "【选项】" not in stored
    assert "上前行礼" not in stored


# ── 提示词防占位词 ─────────────────────────────────────
def test_build_narrative_messages_forbids_placeholder():
    world = worlds.get_world("douluo")
    state = default_state(_ARCHIVE, world)
    msgs = build_narrative_messages(state, [], "去藏经阁", 1000, world)
    user = msgs[-1]["content"]
    assert user.endswith("你只需把正文写足写好。") or "正文写足" in user
    assert "严禁" in user and "占位词" in user
    assert "至少 120 字" in user


def test_build_opening_messages_forbids_placeholder_custom():
    """自定义世界（generic）的开场白同样禁止占位词/纯选项清单。"""
    world = worlds.get_world("douluo")
    world["summary"] = "generic"
    world["name"] = "青云界"
    state = default_state(_ARCHIVE, world)
    msgs = build_opening_messages(state, _ARCHIVE, 1000, world)
    user = msgs[-1]["content"]
    assert "青云界" in user
    assert "严禁" in user and "占位词" in user
    assert "至少 120 字" in user


# ── 建世界提示词正文优先 ─────────────────────────────────────
def test_build_prompt_requires_prose_first_narrative():
    """BUILD_PROMPT 生成的规则书必须要求正文优先，避免再产出退化 rulebook。"""
    assert "150~250" in BUILD_PROMPT
    assert "严禁" in BUILD_PROMPT and "占位词" in BUILD_PROMPT
    assert "叙述与结算分离" in BUILD_PROMPT
