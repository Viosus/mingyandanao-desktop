"""「上下文过长」建议单查缺补漏（2026-10-07）补上的四样：

1. 收件箱长文件分段读（`ai_read.split_chunks` / `read_one`）：原先只交前 12000 字，后半截一个字都不读；
2. 规则就近挂到字段上（`ai_form._with_rule_refs`）：JSON 每一项后面补「另照规则N」；
3. 规则之间说法不一时谁说了算（`assemble.RULES_HEAD`）；
4. 回执记规则版本与复查结果、按规则数账（`convert_log` + `bll/knowledge/rule_stats.py`）。

全部在临时库 / 会话沙箱里跑，模型一律打桩，不联网。
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from bll.ai import availability, llm_client
from bll.ai.llm_client import ChatResult, LlmError
from bll.inbox import ai_read
from bll.inbox.config import inbox_settings
from tests.inbox_builders import add_file, add_order, new_db

# ---------------------------------------------------------------- 1. 收件箱长文件分段读


def test_short_text_is_one_chunk():
    assert ai_read.split_chunks("abc", 100, 4) == ["abc"]


def test_long_text_is_cut_into_overlapping_chunks_up_to_the_cap():
    text = "".join(f"第{i:05d}行\n" for i in range(5000))          # 每行 8 字，共 40000 字
    chunks = ai_read.split_chunks(text, 12000, 4, overlap=400)
    assert len(chunks) == 4 and all(len(c) <= 12000 for c in chunks)
    assert all(c.endswith("\n") for c in chunks[:-1])               # 切在换行处
    for a, b in zip(chunks, chunks[1:]):
        assert b[:200] in a                                          # 相邻两段交叠
    assert ai_read.chunk_end(text, chunks) == len(text)              # 四段读到了底


def test_the_cap_still_leaves_a_tail_and_says_where_it_stopped():
    text = "x" * 50000
    chunks = ai_read.split_chunks(text, 12000, 2, overlap=400)
    assert len(chunks) == 2
    assert ai_read.chunk_end(text, chunks) < len(text)


def _long_order(tmp_path, body: str):
    conn = new_db(tmp_path)
    oid = add_order(conn)
    p = tmp_path / "聊天记录.txt"
    p.write_bytes(body.encode("utf-8"))
    fid = add_file(conn, oid, p.name, kind="txt")
    conn.execute("UPDATE files SET src_path = ? WHERE id = ?", (str(p), fid))
    conn.commit()
    return conn, oid, fid


@pytest.fixture
def model(monkeypatch):
    """假模型：原文里有「业务员：李四」就交那一条，否则交空。记下问了几次、每次多长。"""
    box = {"n": 0, "sizes": [], "fail_on": None}

    def fake(messages, **kw):
        box["n"] += 1
        text = messages[-1]["content"]
        box["sizes"].append(len(text))
        if box["fail_on"] == box["n"]:
            raise LlmError("模型服务这会儿太忙（429），请稍后再试")
        items = [{"key": "salesman", "value": "李四", "quote": "业务员：李四"}] if "业务员：李四" in text else []
        return ChatResult(content=json.dumps({"items": items}, ensure_ascii=False), finish_reason="stop")

    monkeypatch.setattr(llm_client, "chat", fake)
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    return box


def _filler(n: int) -> str:
    return "".join(f"闲聊第{i}句，说的是天气。\n" for i in range(n))


def test_a_line_in_the_back_half_is_read_now(tmp_path, model):
    """原先只交前 12000 字：写在后半截的业务员一个字都读不到。"""
    body = _filler(1400) + "业务员：李四\n" + _filler(200)
    assert body.index("业务员：李四") > 20000
    conn, oid, fid = _long_order(tmp_path, body)
    from bll.inbox import evidence

    data = evidence.load(conn, oid)
    f = next(x for x in data.files if int(x["id"]) == fid)
    specs = [SimpleNamespace(key="salesman", label="业务员姓名", kind="text", options=())]
    got = ai_read.read_one(conn, data, f, specs, inbox_settings())
    assert got.ok and [i["value"] for i in got.items] == ["李四"]
    assert model["n"] >= 2 and max(model["sizes"]) < 14000          # 一段一次、每次都不超过上限多少
    assert "只读了前" not in got.note


def test_overlap_does_not_count_a_line_twice(tmp_path, model):
    """业务员那句正好落在两段交叠处：只记一条。"""
    head = "天" * (12000 - 150)
    body = head + "\n业务员：李四\n" + "云" * 15000
    conn, oid, fid = _long_order(tmp_path, body)
    from bll.inbox import evidence

    data = evidence.load(conn, oid)
    f = next(x for x in data.files if int(x["id"]) == fid)
    specs = [SimpleNamespace(key="salesman", label="业务员姓名", kind="text", options=())]
    got = ai_read.read_one(conn, data, f, specs, inbox_settings())
    assert [i["value"] for i in got.items] == ["李四"]


def test_one_chunk_failing_fails_the_whole_file(tmp_path, model):
    """第二段撞了限流：前一段读成了也不存——存下去这一份就算读过了，后半截再也没人读。"""
    conn, oid, fid = _long_order(tmp_path, "业务员：李四\n" + _filler(2000))
    from bll.inbox import evidence

    model["fail_on"] = 2
    data = evidence.load(conn, oid)
    f = next(x for x in data.files if int(x["id"]) == fid)
    specs = [SimpleNamespace(key="salesman", label="业务员姓名", kind="text", options=())]
    got = ai_read.read_one(conn, data, f, specs, inbox_settings())
    assert not got.ok and got.retry and got.model_busy and not got.items


def test_the_cap_is_a_setting_and_the_note_says_how_far(tmp_path, model):
    body = _filler(3000)
    conn, oid, fid = _long_order(tmp_path, body)
    from bll.inbox import evidence

    data = evidence.load(conn, oid)
    f = next(x for x in data.files if int(x["id"]) == fid)
    specs = [SimpleNamespace(key="salesman", label="业务员姓名", kind="text", options=())]
    got = ai_read.read_one(conn, data, f, specs,
                           inbox_settings({"ai": {"max_chunks_per_file": 1}}))
    assert model["n"] == 1 and "只读了前 12000 字" in got.note


def test_the_chunk_setting_never_triggers_a_full_recompute():
    """这一格只管往后怎么读：有没有、填几，指纹都一样（升级上来不整批重算）。"""
    from bll.inbox.service import global_tag

    base = inbox_settings()
    without = dict(base, ai={k: v for k, v in base["ai"].items() if k != "max_chunks_per_file"})
    other = dict(base, ai=dict(base["ai"], max_chunks_per_file=9))
    assert global_tag(base, {}, True) == global_tag(without, {}, True) == global_tag(other, {}, True)


def test_template_default_matches_code_default():
    from bll.inbox.config import INBOX_DEFAULTS, _layered  # noqa: PLC2701

    assert INBOX_DEFAULTS["ai"]["max_chunks_per_file"] == ai_read.MAX_CHUNKS
    assert inbox_settings()["ai"]["max_chunks_per_file"] == ai_read.MAX_CHUNKS
    assert _layered is not None


# ---------------------------------------------------------------- 2. 规则挂到字段上


def _rule(title: str, body: str, n: int = 0):
    from bll.knowledge.model import Page

    return Page(slug=f"r{n}", title=title, body=body, id=f"db:{n}", kind="rule", feature="format",
                layout="forms")


def test_field_gets_pointer_by_backtick_key_or_title_word():
    from bll.formats import ai_form
    from bll.formats.excel_layouts import load_layout

    rules = [_rule("需方常常只写在红色印章上", "看章上那家", 1),
             _rule("日期写法", "管 `order_date` 这一格", 2),
             _rule("别的事", "与哪一格都无关", 3)]
    plain, _ = ai_form._prompt("加工承揽合同", load_layout("contract"))                     # noqa: SLF001
    head, _ = ai_form._prompt("加工承揽合同", load_layout("contract"), rule_pages=rules)     # noqa: SLF001
    line = next(x for x in head.splitlines() if x.strip().startswith('"customer"'))
    assert line.rstrip(",").endswith('另照规则1"')
    line = next(x for x in head.splitlines() if x.strip().startswith('"order_date"'))
    assert "另照规则2" in line
    assert "规则3" not in head
    assert head.replace("；另照规则1", "").replace("；另照规则2", "") == plain


def test_no_rules_means_byte_identical_prompt():
    from bll.formats import ai_form
    from bll.formats.excel_layouts import load_layout

    a, _ = ai_form._prompt("订单", load_layout("order"))                            # noqa: SLF001
    b, _ = ai_form._prompt("订单", load_layout("order"), rule_pages=())             # noqa: SLF001
    c, _ = ai_form._prompt("订单", load_layout("order"),                            # noqa: SLF001
                           rule_pages=[_rule("别的事", "无关", 1)])
    assert a == b == c and "另照" not in a


def test_shipped_rules_point_at_the_fields_they_govern():
    """随包规则里讲日期、合同号、业务经理制单人的那几条，正文里点了键名，挂得上去。"""
    from pathlib import Path

    from bll.formats import ai_form
    from bll.formats.excel_layouts import load_layout
    from bll.knowledge.assemble import Context, assemble
    from bll.knowledge.pagefile import parse

    pages, _ = parse(Path("config/prompt_knowledge_rules.md").read_text(encoding="utf-8"))
    for layout, keys in (("contract", ("customer", "contract_no", "order_date", "requirements")),
                         ("order", ("salesman", "preparer", "delivery_date"))):
        k = assemble(Context(feature="format", layout=layout, owner=""), pages=pages)
        head, _ = ai_form._prompt("X", load_layout(layout), rule_pages=k.rule_pages)  # noqa: SLF001
        for key in keys:
            line = next(x for x in head.splitlines() if x.strip().startswith(f'"{key}"'))
            assert "另照规则" in line, (layout, key, line)


# ---------------------------------------------------------------- 3. 规则之间谁说了算


def test_rules_head_says_who_wins_between_rules():
    from bll.knowledge.assemble import RULES_HEAD

    assert "（必守）的为准" in RULES_HEAD and "越具体的为准" in RULES_HEAD
    assert RULES_HEAD.index("点名客户") < RULES_HEAD.index("通用")


# ---------------------------------------------------------------- 4. 规则版本与复查账


def test_log_records_versions_and_review_and_stats_count_per_version():
    from bll.formats import convert_log
    from bll.formats.rule_review import Breach, ReviewResult
    from bll.knowledge import rule_stats

    path = convert_log.log_path()
    if path is not None and path.exists():
        path.unlink()
    a1 = _rule("需方写全称", "旧写法", 1)
    b = _rule("日期写法", "写成 2026 年 09月 18日", 2)
    review = ReviewResult(ran=True, rules=2, found=[Breach(rule="需方写全称", field="customer")],
                          left=[Breach(rule="需方写全称", field="customer")])
    for _ in range(2):
        convert_log.record(layout_key="contract", model="m", prompt_chars=1, source_chars=1,
                           reply_chars=1, obj={}, rules=[a1.id, b.id],
                           rule_versions=rule_stats.versions([a1, b]),
                           review=rule_stats.review_ids(review, [a1, b]))
    row = json.loads(path.read_text(encoding="utf-8-sig").splitlines()[-1])
    assert row["规则版本"][a1.id] == rule_stats.version_of(a1)
    assert row["复查"]["第一遍没守住"] == [a1.id] and row["复查"]["改完还剩"] == [a1.id]

    said = rule_stats.said_for(a1)
    assert "这一版带了 2 次" in said and "没守住 2 次" in said and "改完还剩 2 次" in said
    assert "没守住 0 次" in rule_stats.said_for(b)

    # 规则改过一个字：旧账算在「改之前的版本」头上，新的这一版从零数起
    a2 = _rule("需方写全称", "新写法", 1)
    convert_log.record(layout_key="contract", model="m", prompt_chars=1, source_chars=1,
                       reply_chars=1, obj={}, rules=[a2.id],
                       rule_versions=rule_stats.versions([a2]),
                       review=rule_stats.review_ids(ReviewResult(ran=True, rules=1), [a2]))
    said = rule_stats.said_for(a2)
    assert said.startswith("本机转格式：这一版带了 1 次") and "没守住 0 次" in said.split("；")[0]
    assert "改之前的版本带了 2 次" in said


def test_old_log_lines_without_versions_are_counted_apart():
    from bll.formats import convert_log
    from bll.knowledge import rule_stats

    path = convert_log.log_path()
    if path is not None and path.exists():
        path.unlink()
    a = _rule("需方写全称", "写法", 1)
    convert_log.record(layout_key="contract", model="m", prompt_chars=1, source_chars=1,
                       reply_chars=1, obj={}, rules=[a.id])
    assert rule_stats.said_for(a) == "本机转格式：没记版本的老记录带了 1 次"
    assert rule_stats.said_for(_rule("从没带过", "x", 9)) == ""


def test_review_that_did_not_run_is_not_counted_as_checked():
    from bll.formats.rule_review import ReviewResult
    from bll.knowledge import rule_stats

    a = _rule("需方写全称", "写法", 1)
    got = rule_stats.review_ids(ReviewResult(ran=False, rules=1, error="模型没配"), [a])
    assert got == {"跑了": False, "查了几条": 1, "没跑成": "模型没配"}
    assert rule_stats.review_ids(None, [a]) is None
