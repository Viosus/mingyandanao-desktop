# -*- coding: utf-8 -*-
"""客户加工要求对本厂内控标准（2026-11-08，`bll/inbox/internal_std.py`）。

用户原话：「（青县）内控质量标准是公司的内控标准，内勤在下单的时候需要AI检测客户加工要求，标注出与内控标准不同处」。
拍板三条：两级都比、每一单的文件 + 客户自带的标准、锦绣前程那一份导进公司库。

锁的：内控标准只认打了标签的、公司共享、已确认的参考资料；客户的要求只从读后记录里拿（质量要求原句、客户标准的条款、
加工要求原句）、去重、有上限；比对结论只认六个词、内控原句要逐字在交给它的内控标准里、另一级那一格核不上只丢那一句、
说法里的数要在原句里、出处由程序找；一份文件存一份、句子与内控标准都没变就不再问模型、同一单别的文件比过的同一句直接用；
内控标准改了重比；一时没成不存；页签 / 结论句 / 临时信息 / AI 工具摆的都是存着的那一份；读文件那一步另抄质量要求原句、
老读法的记录要再读；知识库里打标签、取标签、导入时认标题、不写要点。全程假模型、临时库。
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
from bll.inbox import ai_read, evidence, facts_store, handoff, internal_std, service, view  # noqa: E402
from bll.inbox.config import inbox_settings  # noqa: E402
from bll.knowledge.model import (INTERNAL_DOC_KIND, REFERENCE_DOC_KIND, Page, auto_industry,  # noqa: E402
                                 is_industry, is_internal_standard, kind_zh, looks_like_internal, tag_internal,
                                 untag_internal, validate_keys)
from tests.inbox_builders import add_file, add_order, new_db  # noqa: E402
from tests.every_row import every_row

STD_BODY = ("一、目的:为确保产品质量,特制定相应的质量检验标准。\n"
            "A类适用家装(豪宅)以及外贸、重要类工程项目;B类适用一般工程项目;客户有特殊(质量)要求时按客户要求。\n"
            "### 3.尺寸公差(mm)\n尺寸偏差 | A级 | B级\n"
            "钢化单片: 厚度8-19mm: 边长L≤4m,允许±1.0 | 钢化单片: 厚度8-19mm: 边长L≤4m,允许+2,-3\n"
            "### 10.中空\n外道密封胶 | (刚性间隔条时)胶深≥7mm;高层/超高层建筑胶深≥10mm\n"
            "### 11.包装\n防护 | 木箱内侧角部及箱板上贴黑胶皮,内包塑料膜(防尘、防雨)\n")


def _std(**kw) -> Page:
    base = dict(slug="neikong", title="（青县）内控质量标准", body=STD_BODY, id="db:9", kind="reference",
                doc_kind=INTERNAL_DOC_KIND, status="confirmed", owner="")
    base.update(kw)
    return Page(**base)


PAGES = [_std(), Page(slug="gb", title="GB/T 11944-2025 中空玻璃", body="### 6.3 露点\n露点应不高于 -40℃。", id="db:2",
                      kind="reference", doc_kind="行业通识", status="confirmed", owner="")]
QUALITY = ["尺寸允许偏差±1mm", "中空玻璃胶深不小于12mm", "包装：铁架包装", "精磨四边"]


class _Fake:
    """假模型：按「【第 N 组】客户那一句」认组，照客户那一句给结论。"""

    def __init__(self, error=None):
        self.prompts: list[str] = []
        self.error = error

    def __call__(self, messages, **kw):
        text = messages[-1]["content"]
        self.prompts.append(text)
        if self.error is not None:
            raise self.error
        answer = []
        for line in text.split("\n"):
            if not line.startswith("【第 ") or " 组】" not in line:
                continue
            head, quote = line.split(" 组】", 1)
            i = int(head[3:])
            if "±1mm" in quote:
                answer.append({"i": i, "topic": "尺寸偏差", "verdict": "严于B级",
                               "std_quote": "钢化单片: 厚度8-19mm: 边长L≤4m,允许+2,-3",
                               "std_quote2": "钢化单片: 厚度8-19mm: 边长L≤4m,允许±1.0",
                               "why": "B级允许+2,-3，客户±1，A级±1.0做得到"})
            elif "胶深" in quote:
                answer.append({"i": i, "topic": "中空胶深", "verdict": "严于内控", "std_quote": "(刚性间隔条时)胶深≥7mm",
                               "std_quote2": "这一句内控里没有", "why": "客户 12mm 比内控 7mm 深，另外 999"})
            elif "铁架" in quote:
                answer.append({"i": i, "topic": "包装", "verdict": "不同", "std_quote": "这句内控里也没有", "why": "x"})
            else:
                answer.append({"i": i, "topic": "磨边", "verdict": "内控没写", "std_quote": "", "why": "只说加工方式"})
        return ChatResult(content=json.dumps({"pairs": answer}, ensure_ascii=False), finish_reason="stop")


def _install(monkeypatch, error=None):
    fake = _Fake(error)
    monkeypatch.setattr(llm_client, "chat", fake)
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    return fake


def _put_facts(conn, fid: int, *, quality=(), requirements=()) -> None:
    """给一份文件存一条读后记录（照读文件那一步存下的样子）。"""
    settings = inbox_settings()
    f = dict(conn.execute("SELECT * FROM files WHERE id = ?", (fid,)).fetchone())
    facts = ai_read.FileFacts(ok=True, rev=ai_read.READER_REV, quality=list(quality), requirements=list(requirements))
    facts_store.put(conn, ai_read.fact_key(f), facts.to_dict(), model="fake",
                    spec_version=int(settings.get("spec_version") or 1))


def _order(tmp_path, *, files=(("合同.pdf", QUALITY),)):
    conn = new_db(tmp_path)
    oid = add_order(conn, customer="北京江河幕墙股份有限公司", project="某项目", order_date="2026-10-20")
    fids = []
    for name, quality in files:
        fid = add_file(conn, oid, name, kind="pdf_text")
        _put_facts(conn, fid, quality=quality)
        fids.append(fid)
    conn.commit()
    return conn, oid, fids


def _scan(conn, oid, pages=PAGES, **kw):
    settings = inbox_settings()
    data = evidence.load(conn, oid)
    rep = internal_std.scan_order(conn, data, settings, pages, **kw)
    return rep, service.evaluate(conn, oid, plant={})


# ---------------------------------------------------------------- 设置、内控标准是哪几页

def test_defaults_match_the_template() -> None:
    assert inbox_settings()["internal_std"] == internal_std.DEFAULTS


def test_only_shared_confirmed_internal_standard_pages_are_compared_against() -> None:
    pages = [_std(), _std(slug="a", owner="czzs"), _std(slug="b", status="pending"),
             _std(slug="c", doc_kind=REFERENCE_DOC_KIND), _std(slug="d", doc_kind="行业通识")]
    assert [p.slug for p in internal_std.reference_pages(pages)] == ["neikong"]


def test_cite_is_found_by_the_program_not_the_model() -> None:
    refs = [_std()]
    assert internal_std.cite_of("胶深≥7mm", refs) == "（青县）内控质量标准 · 10.中空"
    assert internal_std.cite_of("客户有特殊(质量)要求时按客户要求", refs) == "（青县）内控质量标准"
    assert internal_std.cite_of("内控里没有这一句", refs) == ""


def test_a_big_standard_is_cut_to_the_retrieved_parts(monkeypatch) -> None:
    refs = [_std()]
    whole = internal_std.excerpts([{"quote": "胶深12mm"}], refs, inbox_settings())
    assert whole == internal_std.standard_text(refs)                      # 小的整份交
    small = {"internal_std": dict(internal_std.DEFAULTS, full_chars=50)}
    part = internal_std.excerpts([{"quote": "中空玻璃胶深不小于12mm", "topic": "胶深"}], refs, small)
    assert part and len(part) < len(whole)


# ---------------------------------------------------------------- 客户的要求从哪来

def test_lines_come_from_quality_clauses_and_requirements_deduped_and_capped() -> None:
    facts = ai_read.FileFacts(ok=True, quality=["尺寸允许偏差±1mm", "尺寸允许偏差 ±1mm"],
                              requirements=["先钢化后镀膜", "尺寸允许偏差±1mm"])
    rec = {"standard": True, "clauses": [{"topic": "露点", "quote": "露点≤-45℃"}]}
    lines = internal_std.lines_of(facts, rec, inbox_settings())
    assert [x["quote"] for x in lines] == ["尺寸允许偏差±1mm", "露点≤-45℃", "先钢化后镀膜"]
    assert lines[1]["topic"] == "露点"
    small = {"internal_std": dict(internal_std.DEFAULTS, max_lines=1)}
    assert len(internal_std.lines_of(facts, rec, small)) == 1
    assert internal_std.lines_of(ai_read.FileFacts(ok=False, quality=["x"]), None, inbox_settings()) == []


# ---------------------------------------------------------------- 闸门

def test_gate_checks_verdict_quotes_and_numbers() -> None:
    refs = [_std()]
    standard = internal_std.standard_text(refs)
    group = [(1, {"quote": "胶深不小于12mm", "topic": ""}), (2, {"quote": "尺寸偏差±1mm", "topic": ""}),
             (3, {"quote": "铁架包装", "topic": ""}), (4, {"quote": "露点≤-45℃", "topic": ""})]
    raw = {"pairs": [
        {"i": 1, "topic": "胶深", "verdict": "严于内控", "std_quote": "(刚性间隔条时)胶深≥7mm",
         "std_quote2": "内控里没有这一句", "why": "12 比 7 深，另外 999"},
        {"i": 2, "verdict": "严于B级", "std_quote": "边长L≤4m,允许+2,-3", "std_quote2": "边长L≤4m,允许±1.0",
         "why": "B级+2,-3，A级±1.0"},
        {"i": 3, "verdict": "不同", "std_quote": "编的一句", "why": ""},
        {"i": 4, "verdict": "更严", "std_quote": "x"},
        {"i": 9, "verdict": "一致", "std_quote": "胶深≥7mm"},
    ]}
    kept, dropped = internal_std.gate_pairs(raw, group, standard, refs)
    by = {k["quote"]: k for k in kept}
    assert set(by) == {"胶深不小于12mm", "尺寸偏差±1mm"}
    assert by["胶深不小于12mm"]["std_quote2"] == "" and by["胶深不小于12mm"]["why"] == ""   # 另一格与说法核不上：只丢它们
    assert by["胶深不小于12mm"]["cite"] == "（青县）内控质量标准 · 10.中空"
    assert by["尺寸偏差±1mm"]["std_quote2"] == "边长L≤4m,允许±1.0" and by["尺寸偏差±1mm"]["why"]
    assert any("找不到" in d for d in dropped) and any("六个词" in d for d in dropped) and any("对不上" in d for d in dropped)


# ---------------------------------------------------------------- 跑一单

def test_scan_compares_once_stores_and_shows_everywhere(tmp_path, monkeypatch) -> None:
    fake = _install(monkeypatch)
    conn, oid, _fids = _order(tmp_path)
    rep, res = _scan(conn, oid)
    assert rep.read == 1 and rep.stored_where and not rep.retry
    assert len(fake.prompts) == 1                       # 四句一批
    assert "【本厂的内控标准】" in fake.prompts[0] and "（青县）内控质量标准" in fake.prompts[0]
    by = {d.topic: d for d in res.internal}
    assert by["尺寸偏差"].verdict == internal_std.STRICTER_THAN_B and by["尺寸偏差"].verdict_zh == "严于B级、A级做得到"
    assert by["尺寸偏差"].cite == "（青县）内控质量标准 · 3.尺寸公差(mm)"
    assert by["中空胶深"].verdict == internal_std.STRICTER and not by["中空胶深"].std_quote2
    assert "包装" not in by                                                     # 内控原句核不上：丢
    assert by["磨边"].unmatched and not by["磨边"].different
    assert [d.verdict for d in res.internal][:2] == [internal_std.STRICTER, internal_std.STRICTER_THAN_B]   # 严的在前
    assert "客户要求与内控标准不同 2 处" in res.summary()
    block = handoff.notes_block(res)
    assert "客户要求与内控标准不同：" in block and "尺寸偏差（严于B级、A级做得到）" in block and "胶深≥7mm" in block
    assert "磨边" not in block                                                   # 内控没写的不带
    # 第二轮：句子与内控标准都没变，一次模型都不叫
    rep2, _res2 = _scan(conn, oid)
    assert rep2.read == 0 and len(fake.prompts) == 1


def test_the_same_sentence_in_another_file_is_not_asked_again(tmp_path, monkeypatch) -> None:
    fake = _install(monkeypatch)
    conn, oid, _fids = _order(tmp_path, files=(("合同.pdf", ["中空玻璃胶深不小于12mm"]),
                                               ("下单资料.docx", ["中空玻璃胶深不小于12mm", "尺寸允许偏差±1mm"])))
    rep, res = _scan(conn, oid)
    assert rep.read == 2
    asked = "\n".join(fake.prompts)
    assert asked.count("中空玻璃胶深不小于12mm") == 1                          # 第二份里那一句直接用第一份的
    assert [d.quote for d in res.internal].count("中空玻璃胶深不小于12mm") == 1  # 页签上也只摆一次


def test_a_changed_standard_is_compared_again(tmp_path, monkeypatch) -> None:
    fake = _install(monkeypatch)
    conn, oid, _fids = _order(tmp_path)
    _scan(conn, oid)
    changed = [_std(body=STD_BODY + "### 12.其他\n客户封样为准。\n")]
    rep, _res = _scan(conn, oid, pages=changed)
    assert rep.read == 1 and len(fake.prompts) == 2


def test_without_an_internal_standard_nothing_is_asked(tmp_path, monkeypatch) -> None:
    fake = _install(monkeypatch)
    conn, oid, _fids = _order(tmp_path)
    rep, res = _scan(conn, oid, pages=PAGES[1:])
    assert rep.read == 0 and not rep.stored_where and not fake.prompts and not res.internal
    assert "内控" not in res.summary()


def test_transient_failure_is_not_stored(tmp_path, monkeypatch) -> None:
    _install(monkeypatch, error=LlmError("连不上模型服务", retryable=True))
    conn, oid, _fids = _order(tmp_path)
    rep, res = _scan(conn, oid)
    assert rep.retry and not rep.stored_where and not res.internal


def test_old_files_are_compared_only_when_asked(tmp_path, monkeypatch) -> None:
    fake = _install(monkeypatch)
    conn, oid, fids = _order(tmp_path)
    conn.execute("UPDATE files SET created_at = '2025-01-01 08:00:00' WHERE id = ?", (fids[0],))
    conn.commit()
    rep, _res = _scan(conn, oid)
    assert rep.read == 0 and not fake.prompts
    rep2, _res2 = _scan(conn, oid, include_old=True)                          # 人点了「让 AI 读一遍」
    assert rep2.read == 1


def test_inbox_status_tool_lists_the_differences(tmp_path, monkeypatch) -> None:
    _install(monkeypatch)
    conn, oid, _fids = _order(tmp_path)
    _scan(conn, oid)
    from bll.ai import biz_tools

    got = json.loads(biz_tools.inbox_status(conn, {"order_no": "JX260814051"}))
    rows = got["客户要求与内控标准"]
    assert any(r["项"] == "尺寸偏差" and r["结论"] == "严于B级、A级做得到" and "3.尺寸公差" in r["内控标准"] for r in rows)


def test_the_fingerprint_ignores_the_settings_section() -> None:
    a = dict(inbox_settings())
    b = dict(a, internal_std=dict(internal_std.DEFAULTS, batch=3))
    assert service.global_tag(a, {}, True) == service.global_tag(b, {}, True)


# ---------------------------------------------------------------- 页签

def test_the_tab_payload_and_panel_show_the_group_above_the_gb_one(tmp_path, monkeypatch) -> None:
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from ui.widgets.inbox_panel import InboxPanel

    _install(monkeypatch)
    conn, oid, _fids = _order(tmp_path)
    _rep, res = _scan(conn, oid)
    payload = view.payload(res)
    group = next(g for g in payload["groups"] if g["title"].startswith(view.INTERNAL_GROUP))
    assert group["title"] == "客户要求与内控标准不同（2）" and group["kind"] == "standards"
    assert group["rows"][0]["cells"][2].startswith("（青县）内控质量标准 · 10.中空")
    assert [(s["title"], s["open"]) for s in group["subs"]] == [("内控标准里没写（1）", True)]   # 客户的特殊要求：展开
    panel = InboxPanel()
    panel.show_result(res)
    tree = panel.tree()
    titles = [tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())]
    assert "客户要求与内控标准不同（2）" in titles
    top = next(tree.topLevelItem(i) for i, t in enumerate(titles) if t.startswith(view.INTERNAL_GROUP))
    names = [top.child(i).text(0) for i in range(top.childCount())]
    assert "尺寸偏差（严于B级、A级做得到）" in names
    row = top.child(names.index("尺寸偏差（严于B级、A级做得到）"))
    assert row.text(1) == "尺寸允许偏差±1mm" and "允许+2,-3" in row.text(2) and "允许±1.0" in row.text(2)
    sub = [top.child(i) for i in range(top.childCount()) if top.child(i).text(0).startswith("内控标准里没写（")]
    assert sub and sub[0].isExpanded() and sub[0].child(0).text(0).startswith("磨边")
    same = view.internal_parts([internal_std.Diff(None, "", "x", "y", internal_std.SAME)])[2]
    assert [(t, opened) for t, _rows, opened in same] == [("与内控标准一致（1）", False)]


# ---------------------------------------------------------------- 读文件那一步

def test_reader_keeps_quality_sentences_that_are_really_in_the_file() -> None:
    src = "质量要求：尺寸允许偏差±1mm；中空玻璃胶深不小于12mm。包装：铁架包装。"
    kept, dropped = ai_read.gate_quality(["尺寸允许偏差±1mm", "胶深不小于15mm", "未提供", "尺寸允许偏差 ±1mm"], src)
    assert kept == ["尺寸允许偏差±1mm"] and any("质量要求原句" in d and "找不到" in d for d in dropped)
    facts = ai_read.FileFacts(ok=True, quality=kept)
    assert ai_read.FileFacts.from_dict(facts.to_dict()).quality == kept


def test_reader_asks_for_quality_and_old_records_are_read_again(monkeypatch) -> None:
    def fake(messages, **kw):
        return ChatResult(content=json.dumps({"items": [], "requirements": [], "quality": ["胶深不小于12mm"]},
                                             ensure_ascii=False), finish_reason="stop")

    monkeypatch.setattr(llm_client, "chat", fake)
    items, reqs, quality, err, _retry = ai_read.ask_parts("胶深不小于12mm", [], inbox_settings())
    assert quality == ["胶深不小于12mm"] and not err and items == [] and reqs == []
    # 「老读法」= 另抄质量要求原句那一版（`_REV_QUALITY`）之前；原先写 READER_REV - 1，2026-11-16 READER_REV 到 8（只管图纸）之后那就是 7 了
    old = {"ok": True, "rev": ai_read._REV_QUALITY - 1, "items": []}  # noqa: SLF001
    assert ai_read.stale(old, {"src_path": "a.txt"}, inbox_settings()) == ai_read.STALE_REV
    assert ai_read.stale(dict(old, rev=ai_read.READER_REV), {"src_path": "a.txt"}, inbox_settings()) == ""


def test_the_reader_prompt_asks_for_quality_without_naming_one_industry() -> None:
    text = (ROOT / "config" / "prompt_inbox.md").read_text(encoding="utf-8")
    head, _mark, _glass = text.partition(ai_read.GLASS_MARK)
    assert '"quality"' in head and "quality" in head and "玻璃" not in head


# ---------------------------------------------------------------- 知识库那一侧

@every_row("title", ["（青县）内控质量标准-20261105(1)", "内控检验规范", "锦绣前程内控标准"])
def test_internal_titles_are_recognised(title) -> None:
    assert looks_like_internal(title)


@every_row("title", ["钢化工艺作业指导书", "GB/T 11944-2025 中空玻璃", "内控流程", "质量标准"])
def test_other_titles_are_not(title) -> None:
    assert not looks_like_internal(title)


def test_the_tag_lives_in_the_doc_kind_cell_and_stays_company_knowledge() -> None:
    page = Page(slug="x", title="内控质量标准", body="正文", kind="reference", doc_kind=REFERENCE_DOC_KIND,
                feature="chat", stage="check", customer="冠鲁", priority=3)
    tag_internal(page)
    assert is_internal_standard(page) and not is_industry(page) and page.kind == "reference"
    assert (page.feature, page.stage, page.customer, page.priority) == ("any", "global", "", 2)
    assert kind_zh(page) == INTERNAL_DOC_KIND
    from bll.knowledge import listing

    assert listing.belongs(page, False) and not listing.belongs(page, False, industry=True)   # 留在公司知识页签
    untag_internal(page)
    assert not is_internal_standard(page) and page.doc_kind == REFERENCE_DOC_KIND
    assert validate_keys(tag_internal(Page(slug="y", title="内控标准", body="x", kind="reference"))) == []
    personal = tag_internal(Page(slug="z", title="内控标准", body="x", kind="reference"))
    personal.owner = "czzs"
    assert any(INTERNAL_DOC_KIND in b for b in validate_keys(personal))


def test_auto_tag_on_import_knows_internal_and_gb_apart() -> None:
    def ref(title, owner=""):
        return Page(slug="s", title=title, body="x", kind="reference", doc_kind=REFERENCE_DOC_KIND, owner=owner)

    assert is_internal_standard(auto_industry(ref("（青县）内控质量标准")))
    assert is_industry(auto_industry(ref("GB/T 11944-2025 中空玻璃")))
    assert not is_internal_standard(auto_industry(ref("内控质量标准", owner="czzs")))


@pytest.fixture
def kconn(tmp_path):
    from bll.store import db

    c = db.connect(tmp_path / "kb.db")
    yield c
    c.close()


@pytest.fixture
def as_user(monkeypatch):
    from bll.auth import caps
    from bll.auth.service import Identity

    def use(*granted, username="czzs"):
        ident = Identity(username, "pro", "cloud", "jxqc", caps=tuple(granted))
        monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: username)
    return use


def test_set_internal_tags_shared_reference_pages_and_keeps_their_status(kconn, as_user) -> None:
    from bll.knowledge import maintain, store

    as_user("kb.edit", "kb.review")
    ref = Page(slug="std", title="质量检验标准", body="x", kind="reference", doc_kind=REFERENCE_DOC_KIND,
               status="confirmed")
    doc = Page(slug="doc", title="制度", body="x", kind="doc", status="confirmed")
    gb = Page(slug="gb", title="GB/T 1", body="x", kind="reference", doc_kind="行业通识", status="confirmed")
    for p in (ref, doc, gb):
        assert store.add_page(kconn, p)[0]
    rows = store.list_pages(kconn, owner=None)[0]
    menu = maintain.internal_menu(rows)
    assert [(on, name) for on, name, _ids in menu] == [(True, maintain.MENU_TO_INTERNAL)]
    said = store.set_internal(kconn, [ref.db_id, doc.db_id, gb.db_id], True, updated_by="张三（czzs）")
    assert said.startswith("设为内控标准 1 页。") and "不是参考资料" in said and "行业通识" in said
    got = {p.db_id: p for p in store.list_pages(kconn, owner=None)[0]}
    assert is_internal_standard(got[ref.db_id]) and got[ref.db_id].status == "confirmed"
    menu = maintain.internal_menu(list(got.values()))
    assert [(on, name) for on, name, _ids in menu] == [(False, maintain.MENU_FROM_INTERNAL)]
    assert store.set_internal(kconn, [ref.db_id], False) == "不再当内控标准 1 页。"
    as_user()                                                                # 没有「维护知识库」
    assert store.set_internal(kconn, [ref.db_id], True).endswith("没有改。")


def test_a_dropped_internal_standard_is_tagged_without_a_summary(kconn, tmp_path, as_user) -> None:
    from bll.knowledge import doc_digest as D
    from bll.knowledge import store

    as_user("kb.edit", "kb.review")
    src = tmp_path / "（青县）内控质量标准-20261105(1).txt"
    src.write_text("尺寸偏差 A级 ±1.0，B级 +2,-3。\n胶深≥7mm。\n", encoding="utf-8")
    calls: list = []

    def chat(messages, **_kw):
        calls.append(messages)
        raise AssertionError("内控标准不写要点")

    out = D.import_item(kconn, D.Item(name=src.name, path=str(src)), chat_fn=chat)
    assert out.ok and out.saved == 1 and not calls, out.said
    page = {p.db_id: p for p in store.list_pages(kconn, owner=None)[0]}[out.page_ids[0]]
    assert is_internal_standard(page) and page.owner == "" and INTERNAL_DOC_KIND in out.said
    again = D.import_item(kconn, D.Item(name=src.name, path=str(src)), chat_fn=chat)
    assert again.ok and again.saved == 0 and "导入过了" in again.said and INTERNAL_DOC_KIND in again.said


def test_the_company_knowledge_tab_offers_the_internal_standard_items(monkeypatch, tmp_path, as_user) -> None:
    """电脑版「公司知识」页签右键：库里的、公司共享的参考资料摆「设为内控标准」，设过的摆「不再当内控标准」，「类型」那一格写内控标准。"""
    from PySide6.QtWidgets import QApplication, QMenu

    from activity.dict_activity import DictActivity
    from bll.knowledge import maintain, store
    from bll.store import db

    QApplication.instance() or QApplication([])
    monkeypatch.setattr(db, "default_db_path", lambda: tmp_path / "erpf.db")
    as_user("kb.edit", "kb.review")
    conn = db.connect()
    try:
        ref = Page(slug="qc", title="质量检验标准（本厂）", body="边长偏差±1.0。", kind="reference",
                   doc_kind=REFERENCE_DOC_KIND, status="confirmed")
        assert store.add_page(conn, ref)[0]
    finally:
        conn.close()
    page = DictActivity()
    page._exec_dialogs = False            # noqa: SLF001
    page._confirm_dialogs = False         # noqa: SLF001
    page.apply_params({"focus": "pages"})
    panel = page._pages                   # noqa: SLF001

    def names() -> list[str]:
        menu = QMenu()
        panel._section_menu(menu, [{"id": ref.db_id}])        # noqa: SLF001
        return [a.text() for a in menu.actions() if a.text()]

    assert maintain.MENU_TO_INTERNAL in names() and maintain.MENU_FROM_INTERNAL not in names()
    said = panel.mark_internal([ref.db_id], True)
    assert said.startswith("设为内控标准 1 页。"), said
    row = next(p for p in panel.rows if p.db_id == ref.db_id)
    assert is_internal_standard(row) and kind_zh(row) == INTERNAL_DOC_KIND
    assert maintain.MENU_FROM_INTERNAL in names() and maintain.MENU_TO_INTERNAL not in names()
    assert panel.mark_internal([ref.db_id], False).startswith("不再当内控标准 1 页。")
