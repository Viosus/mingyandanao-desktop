# -*- coding: utf-8 -*-
"""每次调模型花了多少 token：`llm_client` 的用量回调、沙箱真跑那一卷回执（`tools/measure_doc_fill.UsageTape`）、
比对组跑法的汇总（`tools/run_compare_groups.py`）。2026-11-15 用户问「百炼的欠费都是在哪里花的 token？」之后加的。

全程不打网：`_call_once` / `httpx.Client` 换成假的。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.ai import llm_client as c  # noqa: E402
from tools import measure_doc_fill as mdf  # noqa: E402
from tools import run_compare_groups as rcg  # noqa: E402

CFG = {"text": {"base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "qwen3.8-max", "api_key": "k"},
       "vision": {"base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "qwen3.8-flash", "api_key": "k"},
       "request": {"server_error_retries": 1, "server_error_wait_s": 0}}
ARREARS = '{"error":{"message":"Access denied, please make sure your account is in good standing.","code":"Arrearage"}}'


@pytest.fixture
def heard():
    events: list[dict] = []
    c.add_usage_listener(events.append)
    yield events
    c.remove_usage_listener(events.append)


def test_a_real_call_tells_the_listener_what_the_platform_reported(monkeypatch, heard):
    usage = {"prompt_tokens": 1200, "completion_tokens": 300,
             "prompt_tokens_details": {"cached_tokens": 512}}
    monkeypatch.setattr(c, "_call_once", lambda *a: c.ChatResult(content="好", finish_reason="stop", usage=dict(usage)))
    out = c.chat([{"role": "user", "content": "x"}], cfg=CFG, model="kimi-k3")
    assert out.content == "好"
    assert len(heard) == 1
    ev = heard[0]
    assert ev["kind"] == "chat" and ev["model"] == "kimi-k3" and ev["vision"] is False
    assert ev["usage"] == usage and ev["finish"] == "stop" and ev["status"] == 0 and ev["code"] == ""


def test_a_refused_call_is_told_too_with_the_platform_error_code(monkeypatch, heard):
    def refuse(*a):
        raise c.LlmError("账户欠费", status=400, upstream=ARREARS)

    monkeypatch.setattr(c, "_call_once", refuse)
    with pytest.raises(c.LlmError):
        c.chat([{"role": "user", "content": "x"}], cfg=CFG, use_vision=True)
    assert [(e["finish"], e["status"], e["code"], e["vision"], e["model"]) for e in heard] == [
        ("error", 400, "arrearage", True, "qwen3.8-flash")]


def test_every_request_is_told_including_the_automatic_retry(monkeypatch, heard):
    calls = []

    def flaky(*a):
        calls.append(1)
        if len(calls) == 1:
            raise c.LlmError("模型服务暂时故障", status=500, upstream="{}")
        return c.ChatResult(content="好", finish_reason="stop", usage={"prompt_tokens": 9, "completion_tokens": 1})

    monkeypatch.setattr(c, "_call_once", flaky)
    c.chat([{"role": "user", "content": "x"}], cfg=CFG)
    assert [e["finish"] for e in heard] == ["error", "stop"]


def test_without_a_listener_or_in_mock_mode_nothing_is_told(monkeypatch):
    events: list[dict] = []
    monkeypatch.setattr(c, "_call_once", lambda *a: c.ChatResult(content="好", finish_reason="stop"))
    c.chat([{"role": "user", "content": "x"}], cfg=CFG)      # 没接回调：照常
    c.add_usage_listener(events.append)
    try:
        c.chat([{"role": "user", "content": "x"}], cfg={"mock": True})
    finally:
        c.remove_usage_listener(events.append)
    assert events == []


def test_a_listener_that_breaks_does_not_break_the_call(monkeypatch):
    def broken(event):
        raise RuntimeError("记账坏了")

    monkeypatch.setattr(c, "_call_once", lambda *a: c.ChatResult(content="好", finish_reason="stop"))
    c.add_usage_listener(broken)
    try:
        assert c.chat([{"role": "user", "content": "x"}], cfg=CFG).content == "好"
    finally:
        c.remove_usage_listener(broken)


def test_embeddings_are_told_too(monkeypatch, heard):
    def handler(request):
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.1, 0.2]}],
                                         "usage": {"prompt_tokens": 7, "total_tokens": 7}})

    real = httpx.Client
    monkeypatch.setattr(c.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    assert c.embed(["一段字"], cfg=CFG, model="text-embedding-v4") == [[0.1, 0.2]]
    assert [(e["kind"], e["model"], e["usage"].get("prompt_tokens")) for e in heard] == [("embed", "text-embedding-v4", 7)]


# ---------------------------------------------------------------- 沙箱那一卷回执

def _event(model="qwen3.8-max", vision=False, usage=None, finish="stop", **kw):
    return {"kind": "chat", "model": model, "vision": vision, "seconds": 1.5, "usage": usage or {},
            "finish": finish, "status": kw.get("status", 0), "code": kw.get("code", "")}


def test_a_call_row_carries_tokens_and_the_estimated_price():
    row = mdf.call_row(_event(usage={"prompt_tokens": 1_000_000, "completion_tokens": 100_000,
                                     "completion_tokens_details": {"reasoning_tokens": 40},
                                     "prompt_tokens_details": {"cached_tokens": 3}}))
    assert row["输入token"] == 1_000_000 and row["输出token"] == 100_000
    assert row["思考token"] == 40 and row["命中缓存token"] == 3
    assert row["估算元"] == pytest.approx(12 + 3.6)            # qwen3.8-max 12 / 36 元每百万
    assert row["种类"] == "文字" and "提示词" not in json.dumps(row, ensure_ascii=False)


def test_unknown_usage_is_said_not_counted_as_zero_and_unknown_models_get_no_price():
    assert mdf.call_row(_event(usage={}))["用量"] == "平台没报"
    row = mdf.call_row(_event(model="某个新模型", usage={"prompt_tokens": 10, "completion_tokens": 1}))
    assert "估算元" not in row
    refused = mdf.call_row(_event(finish="error", status=400, code="arrearage"))
    assert refused["状态码"] == 400 and refused["错误码"] == "arrearage"


def test_the_tape_writes_one_line_per_call_and_tallies_by_model(tmp_path):
    tape = mdf.UsageTape(tmp_path / mdf.CALL_LOG_NAME)
    tape(_event(usage={"prompt_tokens": 100_000, "completion_tokens": 10_000}))
    mark = tape.mark()
    tape(_event(model="kimi-k3", vision=True, usage={"prompt_tokens": 50_000, "completion_tokens": 20_000}))
    tape(_event(model="kimi-k3", usage={}))
    tape(_event(model="qwen3.8-flash", finish="error", status=400, code="arrearage"))
    lines = (tmp_path / mdf.CALL_LOG_NAME).read_text(encoding="utf-8-sig").splitlines()
    assert len(lines) == 4 and json.loads(lines[1])["种类"] == "看图"

    t = mdf.tally(tape.since(mark))
    kimi = t["按模型"]["kimi-k3"]
    assert (kimi["调用"], kimi["看图"], kimi["输入token"], kimi["输出token"], kimi["没报用量"]) == (2, 1, 50_000, 20_000, 1)
    assert kimi["估算元"] == pytest.approx(1.0 + 2.0)
    assert t["按模型"]["qwen3.8-flash"]["没成"] == 1 and t["按模型"]["qwen3.8-flash"]["没报用量"] == 0
    assert "qwen3.8-max" not in t["按模型"]            # mark 之前那一次不算进这一份
    assert t["合计"]["调用"] == 3 and t["合计"]["估算元"] == pytest.approx(3.0)
    text = "\n".join(mdf.tally_lines(t))
    assert "kimi-k3：2 次（看图 1）" in text and "1 次平台没报用量" in text and "约 3.0 元" in text


# ---------------------------------------------------------------- 比对组跑法

def test_groups_are_picked_by_key_or_name_and_unknown_ones_stop(tmp_path):
    f = tmp_path / "清单.json"
    f.write_text(json.dumps({"groups": {"g1": {"name": "组1"}, "g7": {"name": "组7"}}}, ensure_ascii=False),
                 encoding="utf-8")
    groups = rcg.load_groups(f)
    assert rcg.pick_groups(groups, "") == ["g1", "g7"]
    assert rcg.pick_groups(groups, "组7，g1") == ["g7", "g1"]
    with pytest.raises(SystemExit):
        rcg.pick_groups(groups, "组99")


def test_the_list_next_to_the_customer_files_names_only_files_that_are_there():
    if not rcg.GROUP_FILE.is_file():
        pytest.skip("这台机器上没有比对组（docs/比对组 gitignore）")
    for key, spec in rcg.load_groups().items():
        for rel in list(spec.get("inputs") or []) + list(spec.get("human") or []):
            assert (rcg.GROUP_DIR / rel).is_file(), (key, rel)


def test_compare_plans_lists_what_is_new_and_what_got_fixed():
    now = {"plans": [{"diff": ["a", "c"]}, {"diff": None}]}
    before = {"plans": [{"diff": ["a", "b"]}]}
    rows = rcg.compare_plans(now, before)
    assert rows[0] == {"n": 0, "差异": 2, "上一次": 2, "新冒出来": ["c"], "修好": ["b"]}
    assert rows[1] == {"n": 1, "差异": None, "上一次": None}
    assert rcg.compare_plans(now, None)[0] == {"n": 0, "差异": 2}


def test_a_product_that_never_came_out_is_not_reported_as_everything_fixed():
    # 2026-11-15 冒烟真撞上：模型被拒、一份产物都没出，拿不存在的文件去对照得 0 条差异，汇总说上一次 6 条全「修好」
    now = {"plans": [{"没出来": "这份文件里没读出文字。"}, {"对照说明": ["「x.xlsx」读不出来"]}]}
    before = {"plans": [{"diff": ["a", "b"]}, {"diff": ["c"]}]}
    rows = rcg.compare_plans(now, before)
    assert rows[0] == {"n": 0, "差异": None, "没出来": "这份文件里没读出文字。", "上一次": 2}
    assert rows[1] == {"n": 1, "差异": None, "对照说明": ["「x.xlsx」读不出来"], "上一次": 1}
    assert not any(r.get("修好") for r in rows)


def test_parsex_is_told_by_pages_on_the_same_tape(heard):
    from bll.formats import parsex

    got = parsex.ParseText(ok=True, text="字", pages=3)
    parsex._done(got, 0.0, "图片.pdf", "")
    assert [(e["kind"], e["model"], e["usage"]) for e in heard] == [("parsex", "parsex", {"pages": 3})]
    row = mdf.call_row(heard[0])
    assert row["种类"] == "文档解析" and row["页数"] == 3 and "用量" not in row
    t = mdf.tally([row, row])
    assert t["按模型"]["parsex"]["页数"] == 6 and t["按模型"]["parsex"]["没报用量"] == 0
    assert "2 次，6 页，没单价、不估钱" in "\n".join(mdf.tally_lines(t))
    assert rcg.merge_tallies([t, t])["按模型"]["parsex"]["页数"] == 12


def test_why_calls_failed_is_counted_by_platform_error_code():
    rows = [mdf.call_row(_event(model="qwen3.8-flash", finish="error", status=403, code="accessdeniedunpurchased")),
            mdf.call_row(_event(model="qwen3.8-flash", finish="error", status=400, code="arrearage")),
            mdf.call_row(_event(model="qwen3.8-flash", finish="error", status=400, code="arrearage")),
            mdf.call_row(_event(model="qwen3.8-flash", finish="error"))]
    t = mdf.tally(rows)
    assert t["按模型"]["qwen3.8-flash"]["没成原因"] == {"accessdeniedunpurchased": 1, "arrearage": 2, "连不上": 1}
    assert "没成 4 次（arrearage 2、" in "\n".join(mdf.tally_lines(t))
    merged = rcg.merge_tallies([t, t])
    assert merged["按模型"]["qwen3.8-flash"]["没成原因"]["arrearage"] == 4


def test_merging_group_tallies_adds_up_by_model():
    a = mdf.tally([mdf.call_row(_event(usage={"prompt_tokens": 100_000, "completion_tokens": 0}))])
    b = mdf.tally([mdf.call_row(_event(usage={"prompt_tokens": 100_000, "completion_tokens": 0})),
                   mdf.call_row(_event(model="某个新模型", usage={"prompt_tokens": 5, "completion_tokens": 5}))])
    m = rcg.merge_tallies([a, b])
    assert m["按模型"]["qwen3.8-max"]["调用"] == 2 and m["按模型"]["qwen3.8-max"]["估算元"] == pytest.approx(2.4)
    assert m["按模型"]["某个新模型"]["估算元"] is None
    assert m["合计"]["调用"] == 3 and m["合计"]["有模型没单价"] is True and m["合计"]["估算元"] == pytest.approx(2.4)
