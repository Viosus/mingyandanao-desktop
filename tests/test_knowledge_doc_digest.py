# -*- coding: utf-8 -*-
"""拖进「公司知识」的文件：读全文、AI 写要点、存两页（`bll/knowledge/doc_digest.py`，2026-10-13）。

锁（用户拍板「要点一页 + 全文检索」「照现在的权限」）：
- 两页的键：要点是制度文档 / 都适用 / 全阶段 / 应带；全文是参考资料（永不整页进提示词，只按问题检索）；
- 要点里原文没有的数，那一条丢掉；一条都没剩就不存要点、照存全文并说「要点没写成」；超长从后往前去掉
  （2026-10-15 起丢了几条、去掉几条不报数，没写成的原因不上屏，铁律 12 延伸）；
- 模型没配（演示模式）照样存全文；
- 「照现在的权限」：有「审核确认」的人导入就生效，没有的是待确认；字是视觉模型认的两页一律待确认；
- 同一份文件（按内容）导过就不再导，只缺一页时只补那一页——要点在就不再问模型；
- 停下来正在整理的那一份一页都不存、后面不碰；库那边出错就停、不读不问模型；读不出两页都不存；
- 要点那一页按标签带进提示词、全文那一页不带。
模型一律打桩（conftest 把真配置钉成 mock），库是临时 SQLite。
"""

from __future__ import annotations

import json

import pytest

from bll.auth import caps
from bll.auth.service import Identity
from bll.knowledge import doc_digest as D
from bll.knowledge import store

SOURCE = ("钢化玻璃加工要求\n"
          "1、钢化炉最大加工尺寸 3600×22000mm，最小 300×400mm。\n"
          "2、中空玻璃间隔条用 12A 铝条，充氩气。\n"
          "3、超白玻璃单价 380 元/㎡，交货期 12 天。\n")


class _Result:
    def __init__(self, content: str, *, stopped: bool = False, truncated: bool = False) -> None:
        self.content, self.stopped, self.truncated = content, stopped, truncated


def _chat(reply, **flags):
    """假模型：回 `reply`（dict 转 JSON），记下每次收到的提示词。"""
    calls: list[str] = []

    def fn(messages, **_kw):
        calls.append(messages[0]["content"])
        return _Result(reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False), **flags)

    fn.calls = calls
    return fn


GOOD = {"summary": "钢化与中空玻璃的加工要求。",
        "points": ["钢化炉最大加工尺寸 3600×22000mm，最小 300×400mm", "中空玻璃间隔条用 12A 铝条，充氩气",
                   "超白玻璃单价 380 元/㎡，交货期 12 天"]}


@pytest.fixture
def conn(tmp_path):
    from bll.store import db

    c = db.connect(tmp_path / "digest.db")
    yield c
    c.close()


@pytest.fixture
def as_user(monkeypatch):
    def use(*granted, username="sales"):
        ident = Identity(username, "basic", "cloud", "jxqc", caps=tuple(granted))
        monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: username)
    return use


def _txt(tmp_path, name="钢化工艺.txt", text=SOURCE):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def _pages(conn):
    got, why = store.list_pages(conn, owner=None)
    assert not why
    return sorted(got, key=lambda p: p.db_id)


def test_a_text_file_becomes_a_summary_page_and_a_reference_page(conn, tmp_path, as_user) -> None:
    as_user("kb.review")
    chat = _chat(GOOD)
    out = D.import_item(conn, D.Item(name="钢化工艺.txt", path=str(_txt(tmp_path))), updated_by="张三（sales）",
                        chat_fn=chat)
    assert out.ok and len(out.page_ids) == 2, out.said
    full, summary = _pages(conn)
    assert (full.kind, full.doc_kind, full.title) == ("reference", "参考资料", "钢化工艺")
    assert full.body == SOURCE.strip()
    assert (summary.kind, summary.feature, summary.layout, summary.stage, summary.priority) == \
        ("doc", "any", "any", "global", 2)
    assert summary.title == "钢化工艺（要点）"
    assert summary.body.startswith(D.head_line("钢化工艺"))
    # 2026-10-15 起开头只写「《X》要点：」（原先「AI 按《X》整理的要点……细节以原文为准」，铁律 12 延伸）
    assert summary.body.startswith("《钢化工艺》要点：") and "AI" not in summary.body.splitlines()[0]
    assert "- 中空玻璃间隔条用 12A 铝条，充氩气" in summary.body
    assert {full.status, summary.status} == {"confirmed"}
    assert full.owner == summary.owner == ""                  # 公司共享
    assert full.source_ref == summary.source_ref and full.source_ref.startswith(D.REF_HEAD + "钢化工艺.txt")
    assert summary.updated_by == "张三（sales）"
    assert "已生效" in out.said and "编号" in out.said
    assert SOURCE.strip() in chat.calls[0]                    # 原文交给了模型


def test_without_review_rights_both_pages_wait_for_confirmation(conn, tmp_path, as_user) -> None:
    as_user()                                                 # 人人可交（提议），没有「审核确认」
    out = D.import_item(conn, D.Item(name="a.txt", path=str(_txt(tmp_path, "a.txt"))), chat_fn=_chat(GOOD))
    assert out.ok
    assert {p.status for p in _pages(conn)} == {"pending"}
    assert "没有「审核确认」权限" in out.said and "都是待确认" in out.said
    assert "发给 AI" not in out.said                          # 2026-10-15 起不说「确认之前不会发给 AI」


def test_pages_read_by_the_vision_model_always_wait_for_confirmation(conn, tmp_path, as_user, monkeypatch) -> None:
    """图片 / 扫描件的字是模型认的：有审核权限也存成待确认（口径 ①）。"""
    as_user("kb.review")
    monkeypatch.setattr(D, "read_full", lambda *a, **k: D.Full(title="样图", body=SOURCE, ok=True, by_model=True))
    out = D.import_item(conn, D.Item(name="样图.png", path=str(_txt(tmp_path, "样图.png"))), chat_fn=_chat(GOOD))
    assert out.ok
    assert {p.status for p in _pages(conn)} == {"pending"}    # 判据不动：模型认的字一律待确认
    assert "都是待确认" in out.said and "视觉模型" not in out.said   # 2026-10-15 起不说「字是视觉模型认的」


def test_a_picture_is_not_read_in_demo_mode(conn, tmp_path, as_user) -> None:
    """字在图上要让模型认；演示模式回的是一句演示样例——不认、不存，原因照说（把演示样例当全文存进公司知识比不存糟）。"""
    from PIL import Image

    as_user("kb.review")
    pic = tmp_path / "流程图.png"
    Image.new("RGB", (64, 32), "white").save(pic)
    chat = _chat(GOOD)
    out = D.import_item(conn, D.Item(name="流程图.png", path=str(pic)), chat_fn=chat)
    assert not out.ok and _pages(conn) == [] and not chat.calls
    assert "字在图上" in out.said and "演示模式" in out.said


def test_a_point_with_a_number_not_in_the_source_is_dropped(conn, tmp_path, as_user) -> None:
    as_user("kb.review")
    reply = dict(GOOD, points=GOOD["points"] + ["钢化炉最大加工宽度 4200mm"])
    out = D.import_item(conn, D.Item(name="b.txt", path=str(_txt(tmp_path, "b.txt"))), chat_fn=_chat(reply))
    summary = next(p for p in _pages(conn) if p.kind == "doc")
    assert "4200" not in summary.body                         # 闸门照旧
    assert "原文里找不到的数字" not in out.said                # 2026-10-15 起丢了几条不报数（讲 AI 怎么写的）


def test_a_decimal_split_by_a_space_in_the_source_still_counts(conn, tmp_path, as_user) -> None:
    """原件写「< 2. 5m」（Word 排版断开的小数）、模型写「2.5」：是同一个数，不许当编的丢掉；
    概述前面抄来的「一句话：」去掉（2026-10-14 真跑两处）。"""
    as_user("kb.review")
    src = tmp_path / "c.txt"
    src.write_text("磨边工艺作业指导书\n进料速度 < 2. 5m/min，磨轮转速 2800 转。\n", encoding="utf-8")
    reply = {"summary": "一句话：磨边怎么做", "points": ["进料速度不超过 2.5m/min", "磨轮转速 2800 转"]}
    out = D.import_item(conn, D.Item(name="c.txt", path=str(src)), chat_fn=_chat(reply))
    summary = next(p for p in _pages(conn) if p.kind == "doc")
    assert "2.5m/min" in summary.body, out.said
    assert "一句话：" not in summary.body and "磨边怎么做" in summary.body


def test_when_no_point_survives_only_the_full_text_is_kept(conn, tmp_path, as_user) -> None:
    as_user("kb.review")
    reply = {"summary": "加工要求。", "points": ["钢化炉最大 9999mm", "单价 777 元"]}
    out = D.import_item(conn, D.Item(name="c.txt", path=str(_txt(tmp_path, "c.txt"))), chat_fn=_chat(reply))
    kinds = [p.kind for p in _pages(conn)]
    assert kinds == ["reference"]
    assert out.ok and "要点没写成" in out.said and "原文里找不到的数字" not in out.said


def test_demo_mode_keeps_the_full_text_and_says_there_is_no_summary(conn, tmp_path, as_user) -> None:
    """conftest 把模型钉成演示模式：不问模型、只存全文、说一句「要点没写成」。"""
    as_user("kb.review")
    out = D.import_item(conn, D.Item(name="d.txt", path=str(_txt(tmp_path, "d.txt"))))
    assert [p.kind for p in _pages(conn)] == ["reference"]
    assert "要点没写成" in out.said and "演示模式" not in out.said   # 2026-10-15 起没写成只说这一句，原因留在 note


def test_a_long_summary_is_trimmed_from_the_end(conn, tmp_path, as_user) -> None:
    as_user("kb.review")
    points = [f"{c}：钢化炉最大加工尺寸 3600×22000mm，最小 300×400mm，超白玻璃单价 380 元/㎡，交货期 12 天"
              for c in "甲乙丙丁戊己庚辛壬癸"]
    out = D.import_item(conn, D.Item(name="e.txt", path=str(_txt(tmp_path, "e.txt"))),
                        chat_fn=_chat({"summary": "", "points": points}), cfg={"digest": {"summary_chars": 400}})
    summary = next(p for p in _pages(conn) if p.kind == "doc")
    assert len(summary.body) <= 400 and summary.body.splitlines()[1].startswith("- 甲：")
    assert "癸：" not in summary.body                   # 从最后一条往前去掉
    assert "要点超过" not in out.said                          # 2026-10-15 起去掉几条不报数


def test_the_same_file_is_not_imported_twice_and_the_model_is_not_asked_again(conn, tmp_path, as_user) -> None:
    as_user("kb.review")
    src = _txt(tmp_path, "f.txt")
    first = _chat(GOOD)
    D.import_item(conn, D.Item(name="f.txt", path=str(src)), chat_fn=first)
    again = _chat(GOOD)
    # 换个名字、换个地方放，内容一样就是同一份
    copy = tmp_path / "sub" / "f-副本.txt"
    copy.parent.mkdir()
    copy.write_bytes(src.read_bytes())
    out = D.import_item(conn, D.Item(name="f.txt", path=str(copy)), chat_fn=again)
    assert len(_pages(conn)) == 2 and not again.calls
    assert "导入过了" in out.said


def test_only_the_missing_page_is_added_back(conn, tmp_path, as_user) -> None:
    """要点那一页被删了：再拖一次只补要点；全文那一页被删了：只补全文、不再问模型。"""
    as_user("kb.review", "kb.edit")
    src = _txt(tmp_path, "g.txt")
    D.import_item(conn, D.Item(name="g.txt", path=str(src)), chat_fn=_chat(GOOD))
    full, summary = _pages(conn)
    store.delete_pages(conn, [summary.db_id])
    chat = _chat(GOOD)
    out = D.import_item(conn, D.Item(name="g.txt", path=str(src)), chat_fn=chat)
    assert len(chat.calls) == 1 and [p.kind for p in _pages(conn)] == ["reference", "doc"]
    assert f"参考资料早就在（编号 {full.db_id}）" in out.said
    store.delete_pages(conn, [full.db_id])
    chat2 = _chat(GOOD)
    out2 = D.import_item(conn, D.Item(name="g.txt", path=str(src)), chat_fn=chat2)
    assert not chat2.calls and sorted(p.kind for p in _pages(conn)) == ["doc", "reference"]
    assert "要点早就在" in out2.said


def test_stopping_saves_nothing_for_that_file_and_skips_the_rest(conn, tmp_path, as_user) -> None:
    as_user("kb.review")
    items = [D.Item(name=n, path=str(_txt(tmp_path, n))) for n in ("h1.txt", "h2.txt", "h3.txt")]
    asked: list[str] = []

    def chat(messages, **kw):
        asked.append("x")
        return _Result(json.dumps(GOOD, ensure_ascii=False), stopped=True)   # 模型那头停在半截

    outs = D.import_all(conn, items, chat_fn=chat)
    assert _pages(conn) == [] and len(asked) == 1
    assert outs[0].stopped and "停下了，没有存" in outs[0].said
    assert outs[-1].said == "后面 2 份没有整理。"


def test_a_missing_table_stops_the_batch_before_any_model_call(conn, tmp_path, as_user) -> None:
    as_user("kb.review")
    conn.execute("DROP TABLE knowledge_pages")
    conn.commit()
    chat = _chat(GOOD)
    items = [D.Item(name=n, path=str(_txt(tmp_path, n))) for n in ("i1.txt", "i2.txt")]
    outs = D.import_all(conn, items, chat_fn=chat)
    assert not chat.calls
    assert outs[0].db_failed and "erpf_knowledge_pages" in outs[0].said
    assert outs[-1].said == "后面 1 份没有整理。"


def test_an_unreadable_file_saves_nothing(conn, tmp_path, as_user) -> None:
    as_user("kb.review")
    bad = tmp_path / "x.bin"
    bad.write_bytes(b"\x00\x01\x02\x03" * 200)
    chat = _chat(GOOD)
    out = D.import_item(conn, D.Item(name="x.bin", path=str(bad)), chat_fn=chat)
    assert not out.ok and _pages(conn) == [] and not chat.calls
    assert out.said.startswith("「x.bin」没导入：")


def test_a_folder_and_a_missing_file_are_named_plainly(conn, tmp_path, as_user) -> None:
    as_user("kb.review")
    assert "文件夹" in D.import_item(conn, D.Item(name="sub", path=str(tmp_path))).said
    assert "找不到这份文件" in D.import_item(conn, D.Item(name="no.txt", path=str(tmp_path / "no.txt"))).said


def test_library_files_are_fetched_by_their_id(conn, tmp_path, as_user, monkeypatch) -> None:
    """资源页拖过来的库里的文件：按编号取回（`blobs.materialize`），标题用库里登记的名字（本机那份叫哈希名）。
    2026-11-08 起两页挂的是**这一份另登记的知识库原件**（`files.doc_kind = 'kb_original'`），不再挂业务那一行——
    业务那一行会被资源页删掉、会被 Excel 回传换键；业务那一行一个字不动。"""
    as_user("kb.review")
    cached = _txt(tmp_path, "0f3a9c.bin")
    conn.execute("INSERT INTO files(id, sha256, src_path, kind, doc_kind, parse_status) VALUES(37, ?, ?, ?, ?, ?)",
                 ("ab" * 32, "D:/资料/报价说明.txt", "doc", "other", "registered"))
    conn.commit()
    before = dict(conn.execute("SELECT * FROM files WHERE id = 37").fetchone())
    seen: list[dict] = []

    def materialize(_conn, row, **_kw):
        seen.append(dict(row))
        return str(cached), ""

    monkeypatch.setattr("bll.store.blobs.materialize", materialize)
    out = D.import_item(conn, D.Item(name="报价说明.txt", file_id=37), chat_fn=_chat(GOOD))
    assert seen == [{"id": 37, "name": "报价说明.txt"}]
    titles = {p.title for p in _pages(conn)}
    assert titles == {"报价说明", "报价说明（要点）"}
    kb = out.original_id
    assert out.ok and kb is not None and kb != 37
    assert {p.file_id for p in _pages(conn)} == {kb}
    row = conn.execute("SELECT doc_kind, kind, order_id FROM files WHERE id = ?", (kb,)).fetchone()
    assert (row["doc_kind"], row["kind"], row["order_id"]) == ("kb_original", "kb_original", None)
    assert dict(conn.execute("SELECT * FROM files WHERE id = 37").fetchone()) == before


def test_a_word_file_keeps_its_headings_in_the_full_text(conn, tmp_path, as_user) -> None:
    import docx

    as_user("kb.review")
    doc = docx.Document()
    doc.add_paragraph("一、钢化要求")
    doc.add_paragraph("钢化炉最大加工尺寸 3600×22000mm，最小 300×400mm。")
    doc.add_paragraph("二、中空要求")
    doc.add_paragraph("中空玻璃间隔条用 12A 铝条，充氩气。")
    path = tmp_path / "工艺.docx"
    doc.save(str(path))
    out = D.import_item(conn, D.Item(name="工艺.docx", path=str(path)), chat_fn=_chat(GOOD))
    full = next(p for p in _pages(conn) if p.kind == "reference")
    assert "### 一、钢化要求" in full.body and "### 二、中空要求" in full.body
    assert out.ok


def test_the_summary_is_carried_into_prompts_and_the_full_text_is_not(conn, tmp_path, as_user) -> None:
    as_user("kb.review")
    D.import_item(conn, D.Item(name="j.txt", path=str(_txt(tmp_path, "j.txt"))), chat_fn=_chat(GOOD))
    from bll.knowledge.assemble import Context, assemble

    got = assemble(Context(feature="chat", owner=""), conn=conn)
    summary = next(p for p in _pages(conn) if p.kind == "doc")
    full = next(p for p in _pages(conn) if p.kind == "reference")
    assert summary.id in got.included and full.id not in got.included


def test_settings_come_from_knowledge_yaml_with_code_defaults() -> None:
    assert D.settings({}) == D.DEFAULTS
    got = D.settings({"digest": {"summary_chars": 50, "source_chars": "abc", "max_points": 8}})
    assert got["summary_chars"] == 300 and got["source_chars"] == D.DEFAULTS["source_chars"]
    assert got["max_points"] == 8


def test_the_template_section_matches_the_code_defaults() -> None:
    from pathlib import Path

    import yaml

    tpl = yaml.safe_load((Path(__file__).resolve().parents[1] / "config" / "knowledge.example.yaml")
                         .read_text(encoding="utf-8"))
    assert tpl["digest"] == D.DEFAULTS
