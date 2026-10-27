# -*- coding: utf-8 -*-
"""客户自带的加工标准对国标：哪几条不同于国标（2026-10-25，`bll/inbox/standards.py`）。

用户原话：「现在好多客户会自带加工标准，但是我们厂里遵循的是国标，我希望我们将客户的加工标准放到AI收件箱后，他可以给我们
标出哪些标准是不同于国标的，这样我们在下单时可以将不同点重点标注。」

锁的：按字面认哪份是标准（标成「客户加工标准」的一定是）；摘出来的条款原句要逐字在文件里；检索不到条文的记「没找到对应条文」、
不问模型；比对结论只认五个词、国标原句要逐字在给它的条文里、说法里的数要在两边原句里；一份文件只比一次、存下来；
页签 / 结论句 / 临时信息 / AI 工具摆的都是存着的那一份；行业通识里没有国标说一句（2026-10-26 起只认打了行业通识标签的）；一时没成不存。全程假模型、临时库、临时文件。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bll.ai import availability, llm_client  # noqa: E402
from bll.ai.llm_client import ChatResult, LlmError  # noqa: E402
from bll.inbox import evidence, handoff, service, standards  # noqa: E402
from bll.inbox.config import inbox_settings  # noqa: E402
from bll.knowledge.model import Page  # noqa: E402
from tests.inbox_builders import add_order, new_db  # noqa: E402

DOC = ("北京江河幕墙 玻璃技术要求\n1 范围\n本技术要求适用于本项目全部玻璃。\n"
       "2 尺寸偏差：玻璃边长允许偏差 ±1.0mm，对角线差不得大于 2.0mm。\n"
       "3 钢化玻璃弯曲度不得超过 0.2%，表面应力不小于 95MPa。\n"
       "4 中空玻璃露点应不高于 -45℃，气泡、划伤等外观缺陷不得有。\n"
       "5 边部加工：精磨四边，崩边不得大于 0.5mm，爆边不允许。\n"
       "6 检验按每批抽样 5%，合格判定按本要求。\n"
       "7 包装：木箱包装，防雨膜。\n" + "8 其他说明。" * 40)
PAGES = [
    Page(slug="gb15763", title="GB 15763.2-2005 钢化玻璃", id="db:1", kind="reference", status="confirmed", owner="",
         doc_kind="行业通识",
         body="### 5 要求 > 5.5 弯曲度\n钢化玻璃的弯曲度，弓形时应不超过 0.3%，波形时应不超过 0.2%。\n"
              "### 5 要求 > 5.4 尺寸偏差\n边长允许偏差 ±2.0mm（长边不大于 1000mm），对角线差不大于 3.0mm。\n"
              "### 5 要求 > 5.7 表面应力\n钢化玻璃的表面应力不应小于 90MPa。\n"),
    Page(slug="gb11944", title="GB/T 11944-2025 中空玻璃", id="db:2", kind="reference", status="confirmed", owner="",
         doc_kind="行业通识",
         body="### 6 技术要求 > 6.3 露点\n中空玻璃的露点应不高于 -40℃。\n"),
]
CLAUSES = {"clauses": [
    {"topic": "尺寸偏差", "quote": "玻璃边长允许偏差 ±1.0mm，对角线差不得大于 2.0mm"},
    {"topic": "钢化弯曲度", "quote": "钢化玻璃弯曲度不得超过 0.2%"},
    {"topic": "表面应力", "quote": "表面应力不小于 95MPa"},
    {"topic": "中空露点", "quote": "中空玻璃露点应不高于 -45℃"},
    {"topic": "包装", "quote": "木箱包装，防雨膜"},
    {"topic": "编的", "quote": "这一句原文里没有"},
]}


class _Fake:
    def __init__(self, error=None):
        self.prompts: list[str] = []
        self.error = error

    def __call__(self, messages, **kw):
        text = messages[-1]["content"]
        self.prompts.append(text)
        if self.error is not None:
            raise self.error
        if "【客户的加工标准】" in text:
            return ChatResult(content=json.dumps(CLAUSES, ensure_ascii=False), finish_reason="stop")
        groups = [int(l[3:-3]) for l in text.split("\n") if l.startswith("【第 ") and l.endswith(" 组】")]
        answer = []
        for i in groups:
            if i == 1:
                answer.append({"i": i, "verdict": "严于国标", "why": "客户 ±1.0mm 比国标 ±2.0mm 紧",
                               "gb_quote": "边长允许偏差 ±2.0mm（长边不大于 1000mm），对角线差不大于 3.0mm"})
            elif i == 2:
                answer.append({"i": i, "verdict": "严于国标", "gb_quote": "波形时应不超过 0.2%", "why": "国标弓形 0.3%，客户 0.2%"})
            elif i == 3:
                answer.append({"i": i, "verdict": "严于国标", "gb_quote": "这句国标里没有", "why": "95 比 90 高"})
            elif i == 4:
                answer.append({"i": i, "verdict": "严于国标", "gb_quote": "中空玻璃的露点应不高于 -40℃",
                               "why": "客户 -45℃ 比国标 -40℃ 严，另外 123 是编的"})
            else:
                answer.append({"i": i, "verdict": "国标没写", "gb_quote": "", "why": "没讲包装"})
        return ChatResult(content=json.dumps({"pairs": answer}, ensure_ascii=False), finish_reason="stop")


def _install(monkeypatch, error=None):
    fake = _Fake(error)
    monkeypatch.setattr(llm_client, "chat", fake)
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    return fake


def _order(tmp_path, *, text=DOC, doc_kind="", kind="text", name="江河玻璃技术要求.txt"):
    conn = new_db(tmp_path)
    oid = add_order(conn, customer="北京江河幕墙股份有限公司", project="某项目", order_date="2026-10-20")
    doc = tmp_path / name
    doc.write_text(text, encoding="utf-8")
    conn.execute("INSERT INTO files(order_id, sha256, src_path, kind, doc_kind) VALUES(?,?,?,?,?)",
                 (oid, ("%064x" % abs(hash(name)))[:64].rjust(64, "0"), str(doc), kind, doc_kind))
    conn.commit()
    return conn, oid


def _scan(conn, oid, pages=PAGES):
    settings = inbox_settings()
    data = evidence.load(conn, oid)
    rep = standards.scan_order(conn, data, settings, pages)
    return rep, service.evaluate(conn, oid, plant={})


# ---------------------------------------------------------------- 认与闸门

def test_defaults_match_the_template_and_sniff_knows_a_standard() -> None:
    assert inbox_settings()["standards"] == standards.DEFAULTS
    assert standards.looks_like_standard(DOC)
    assert not standards.looks_like_standard("1、精磨四边\n2、钢化打3C\n3、铁架裸片，自提")      # 下单资料不是
    assert not standards.looks_like_standard("技术要求：按国标。" * 3)                          # 太短、条款词不够


def test_gate_drops_quotes_not_in_the_file_and_caps_the_count() -> None:
    kept, dropped = standards.gate_clauses(CLAUSES, DOC, inbox_settings())
    assert [c["topic"] for c in kept] == ["尺寸偏差", "钢化弯曲度", "表面应力", "中空露点", "包装"]
    assert kept[0]["i"] == 1 and any("编的" in d for d in dropped)
    small = {"standards": dict(standards.DEFAULTS, max_clauses=2)}
    kept2, _d = standards.gate_clauses(CLAUSES, DOC, small)
    assert len(kept2) == 2


def test_gate_pairs_checks_verdict_gb_quote_and_numbers() -> None:
    group = [({"i": 1, "topic": "露点", "quote": "中空玻璃露点应不高于 -45℃"},
              [{"cite": "GB/T 11944-2025 中空玻璃 第 6.3 条", "text": "中空玻璃的露点应不高于 -40℃。"}]),
             ({"i": 2, "topic": "应力", "quote": "表面应力不小于 95MPa"},
              [{"cite": "GB 15763.2-2005 钢化玻璃 第 5.7 条", "text": "钢化玻璃的表面应力不应小于 90MPa。"}])]
    raw = {"pairs": [
        {"i": 1, "verdict": "严于国标", "gb_quote": "中空玻璃的露点应不高于 -40℃", "why": "客户 -45℃ 严于 -40℃，另外 123"},
        {"i": 2, "verdict": "严于国标", "gb_quote": "这句没有", "why": "x"},
        {"i": 3, "verdict": "一致", "gb_quote": "", "why": ""},
        {"i": 1, "verdict": "随便", "gb_quote": "", "why": ""},
    ]}
    kept, dropped = standards.gate_pairs(raw, group)
    assert len(kept) == 1 and kept[0]["i"] == 1 and kept[0]["cite"].startswith("GB/T 11944")
    assert kept[0]["why"] == ""                       # 说法里的 123 两边原句都没有：只留结论
    assert any("应力" in d for d in dropped) and any("第 3 组" in d for d in dropped)


# ---------------------------------------------------------------- 跑一单

def test_scan_compares_once_stores_and_shows_everywhere(tmp_path, monkeypatch) -> None:
    fake = _install(monkeypatch)
    conn, oid = _order(tmp_path)
    rep, res = _scan(conn, oid)
    assert rep.read == 1 and rep.stored_where and not rep.retry
    assert len(fake.prompts) == 2                     # 一次摘、一次比（5 条一组）
    diffs = {d.topic: d for d in res.standards}
    assert diffs["尺寸偏差"].verdict == "严于国标" and diffs["尺寸偏差"].cite.startswith("GB 15763.2")
    assert diffs["中空露点"].gb_quote == "中空玻璃的露点应不高于 -40℃"
    assert diffs["包装"].verdict == standards.NOT_FOUND and not diffs["包装"].cite      # 检索不到：程序定的，没问模型
    assert "表面应力" not in diffs                                                     # 国标原句核不上：丢
    assert "客户标准与国标不同 3 处" in res.summary()
    block = handoff.notes_block(res)
    assert "客户标准与国标不同：" in block and "尺寸偏差（严于国标）" in block and "GB/T 11944" in block
    assert "包装" not in block                                                       # 没找到条文的不带
    # 第二轮：存着了，一次模型都不叫
    n = len(fake.prompts)
    rep2, _res2 = _scan(conn, oid)
    assert rep2.read == 0 and len(fake.prompts) == n


def test_not_a_standard_is_remembered_without_a_model(tmp_path, monkeypatch) -> None:
    fake = _install(monkeypatch)
    conn, oid = _order(tmp_path, text="1、精磨四边\n2、钢化打3C\n3、铁架裸片，自提", name="下单资料.txt")
    rep, res = _scan(conn, oid)
    assert rep.read == 0 and not fake.prompts and not res.standards
    data = evidence.load(conn, oid)
    got = standards.stored_many(conn, data.files)
    assert list(got.values())[0] == {"ok": True, "standard": False, "spec_version": 1, "model": got and list(got.values())[0]["model"]}
    # 人标成「客户加工标准」就一定比
    conn.execute("UPDATE files SET doc_kind = ?, sha256 = ?", (standards.CUSTOMER_STANDARD_KIND, "b" * 64))
    conn.commit()
    rep, _res = _scan(conn, oid)
    assert rep.read == 1 and len(fake.prompts) >= 1


def test_without_reference_pages_it_says_so(tmp_path, monkeypatch) -> None:
    fake = _install(monkeypatch)
    conn, oid = _order(tmp_path)
    rep, res = _scan(conn, oid, pages=[Page(slug="plant", title="设备", body="x", id="db:9", kind="doc")])
    assert rep.read == 1 and len(fake.prompts) == 1       # 只摘、没比
    assert not res.standards and any("行业通识里没有国标" in n for n in res.notes)


def test_transient_failure_is_not_stored(tmp_path, monkeypatch) -> None:
    fake = _install(monkeypatch, error=LlmError("连不上模型服务", retryable=True))
    conn, oid = _order(tmp_path)
    rep, res = _scan(conn, oid)
    assert rep.retry and not rep.stored_where and not res.standards
    data = evidence.load(conn, oid)
    assert not standards.stored_many(conn, data.files)
    assert fake.prompts


def test_candidates_skip_drawings_and_images_unless_marked(tmp_path) -> None:
    conn = new_db(tmp_path)
    oid = add_order(conn)
    for n, (kind, doc_kind, name) in enumerate((("dwg", "", "a.dwg"), ("image", "", "b.jpg"), ("pdf_scan", "", "c.pdf"),
                                                 ("pdf_scan", standards.CUSTOMER_STANDARD_KIND, "d.pdf"),
                                                 ("pdf_text", "", "e.pdf"))):
        conn.execute("INSERT INTO files(order_id, sha256, src_path, kind, doc_kind) VALUES(?,?,?,?,?)",
                     (oid, str(n) * 64, f"C:\\x\\{name}", kind, doc_kind))
    conn.commit()
    data = evidence.load(conn, oid)
    names = sorted(Path(f["src_path"]).name for f in standards.candidates(data, inbox_settings()))
    assert names == ["d.pdf", "e.pdf"]


def test_inbox_status_tool_lists_the_differences(tmp_path, monkeypatch) -> None:
    _install(monkeypatch)
    conn, oid = _order(tmp_path)
    _scan(conn, oid)
    from bll.ai import biz_tools

    got = json.loads(biz_tools.inbox_status(conn, {"order_no": "JX260814051"}))
    rows = got["客户标准与国标"]
    assert any(r["项"] == "尺寸偏差" and r["结论"] == "严于国标" and "GB 15763.2" in r["国标"] for r in rows)


def test_doc_kind_is_a_real_choice() -> None:
    from bll.store import customer_overview as co

    assert co.doc_kind_zh(standards.CUSTOMER_STANDARD_KIND) == "客户加工标准"
    assert standards.CUSTOMER_STANDARD_KIND in co.EDITABLE_DOC_KINDS


# ---------------------------------------------------------------- 页签

def test_panel_shows_the_group_with_one_row_per_clause(tmp_path, monkeypatch) -> None:
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from ui.widgets.inbox_panel import InboxPanel

    _install(monkeypatch)
    conn, oid = _order(tmp_path)
    _rep, res = _scan(conn, oid)
    panel = InboxPanel()
    panel.show_result(res)
    tree = panel.tree()
    titles = [tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())]
    group = next(tree.topLevelItem(i) for i, t in enumerate(titles) if t.startswith("客户标准与国标不同（"))
    assert group.text(0) == "客户标准与国标不同（3）" and titles.index(group.text(0)) <= 2
    rows = [group.child(i) for i in range(group.childCount())]
    names = [r.text(0) for r in rows]
    assert "尺寸偏差（严于国标）" in names
    row = rows[names.index("尺寸偏差（严于国标）")]
    assert row.text(1).startswith("玻璃边长允许偏差") and row.text(2).startswith("GB 15763.2")
    assert "比国标" in row.toolTip(0)                                   # 差在哪在悬停里
    sub = [r for r in rows if r.text(0).startswith("国标里没找到对应条文（")]
    assert sub and sub[0].child(0).text(0).startswith("包装") and not sub[0].isExpanded()
