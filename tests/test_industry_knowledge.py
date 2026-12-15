# -*- coding: utf-8 -*-
"""知识库「行业通识」（2026-10-26 用户：「要给国标的文档打标签，要和公司内容分开管理，这属于行业通识」，
同日拍板「各厂库里单独一类」）。

锁：
① 标签打在「单据」那一格（`model.INDUSTRY_DOC_KIND`），类型照旧是参考资料——老客户端照旧把它当参考资料用、
   也照旧靠「单据」那一格跳过整页带；新版本按 `is_industry` 分开列、分开管；
② 认标准编号：国标、行业标准、团体标准、国外标准都认，文件名里的「GB-T」「GBT」也认，企业标准 Q/ 与厂里自己的资料不认；
③ 行业通识只能是公司共享，适用 / 版式 / 阶段 / 客户 / 命中词 / 级别归成缺省；
④ 「公司知识」「行业通识」两个页签各列各的（电脑版面板与网页版路由同一份 `listing`）；
⑤ `store.set_industry` 只挪公司共享的参考资料、状态不变；
⑥ 拖进来的国标存成行业通识、不写要点；拖进「行业通识」页签的一律是行业通识；
⑦ 收件箱「客户标准对国标」只在行业通识里找；只在全部参考资料里找过的老记录当作没比过，「不是标准」的老记录照旧算数。
模型一律打桩（conftest 把真配置钉成 mock），库是临时 SQLite。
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

from bll.auth import caps  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.knowledge import listing, store  # noqa: E402
from bll.knowledge.model import (INDUSTRY_DOC_KIND, REFERENCE_DOC_KIND, Page, auto_industry, is_industry,  # noqa: E402
                                 kind_zh, looks_like_standard, normalize, tag_industry, untag_industry,
                                 validate_keys)
from tests.every_row import every_row

GB_BODY = ("GB/T 99999-2025 钢化玻璃；2025-10-31 发布，2026-08-01 实施。\n"
           "### 6 要求 > 6.5 弯曲度\n钢化玻璃的弯曲度，弓形时应不超过 0.3%，波形时应不超过 0.2%。\n"
           "### 6 要求 > 6.7 表面应力\n钢化玻璃的表面应力不应小于 90MPa。\n")


def _gb(**kw) -> Page:
    base = dict(slug="gb-t-99999", title="GB/T 99999-2025 钢化玻璃", body=GB_BODY, kind="reference",
                doc_kind=INDUSTRY_DOC_KIND, status="confirmed", owner="")
    base.update(kw)
    return Page(**base)


def _ours(**kw) -> Page:
    base = dict(slug="tempering", title="钢化工艺作业指导书（本厂）", body="钢化炉温度 680℃，弯曲度不超过 0.1%。",
                kind="reference", doc_kind=REFERENCE_DOC_KIND, status="confirmed", owner="")
    base.update(kw)
    return Page(**base)


@pytest.fixture
def conn(tmp_path):
    from bll.store import db

    c = db.connect(tmp_path / "industry.db")
    yield c
    c.close()


@pytest.fixture
def as_user(monkeypatch):
    def use(*granted, username="czzs"):
        ident = Identity(username, "pro", "cloud", "jxqc", caps=tuple(granted))
        monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: username)
    return use


# ---------------------------------------------------------------- ① ② ③ 标签与判据

@every_row("title", ["GB/T 15763.2-2025 建筑用安全玻璃 第2部分：钢化玻璃", "GB 46030-2025 安全技术要求",
                                   "GB-T 11944-2025 中空玻璃", "GBT15763.3-2025", "ＧＢ／Ｔ 11944", "JC/T 2071-2011",
                                   "JGJ 113-2015 建筑玻璃应用技术规程", "T/CBMF 12-2016", "ASTM C1048-18",
                                   "EN 12150-1", "ISO 12543-2"])
def test_standard_numbers_are_recognised(title) -> None:
    assert looks_like_standard(title)


@every_row("title", ["钢化工艺作业指导书（锦绣前程）", "Q/JXQC 001-2024 企业标准", "信义报价单",
                                   "JXQC性能参数报告2021最新版", "深加工质量控制点(1)(1)", ""])
def test_company_documents_are_not_standards(title) -> None:
    assert not looks_like_standard(title)


def test_the_tag_lives_in_the_doc_kind_cell_and_the_kind_stays_reference() -> None:
    page = Page(slug="x", title="GB/T 11944-2025 中空玻璃", body="正文", kind="reference", doc_kind=REFERENCE_DOC_KIND,
                feature="chat", stage="check", customer="冠鲁", match_terms=("中空",), priority=3)
    tag_industry(page)
    assert page.kind == "reference" and page.doc_kind == INDUSTRY_DOC_KIND and is_industry(page)
    assert (page.feature, page.layout, page.stage, page.customer, page.match_terms, page.priority) == \
        ("any", "any", "global", "", (), 2)
    assert kind_zh(page) == "行业通识"
    untag_industry(page)
    assert not is_industry(page) and page.doc_kind == REFERENCE_DOC_KIND and kind_zh(page) == "参考资料"
    # 老客户端（1.8.0 及以前）判「单据」是「这一次认出的单据种类里有它才带」：这一格永远不空，整页带不进提示词
    assert INDUSTRY_DOC_KIND and INDUSTRY_DOC_KIND != REFERENCE_DOC_KIND


def test_auto_industry_only_touches_shared_reference_pages_with_a_standard_title() -> None:
    assert is_industry(auto_industry(_ours(title="GB/T 11944-2025 中空玻璃")))
    assert not is_industry(auto_industry(_ours()))
    assert not is_industry(auto_industry(_ours(title="GB/T 11944-2025 中空玻璃", owner="czzs")))
    assert auto_industry(Page(slug="d", title="GB/T 11944 读书笔记", body="x", kind="doc")).kind == "doc"


def test_industry_pages_are_company_shared_and_normalized() -> None:
    page = _gb(feature="format", layout="contract", stage="check", customer="冠鲁", owner="czzs")
    normalize(page)
    assert (page.feature, page.layout, page.stage, page.customer) == ("any", "any", "global", "")
    assert page.owner == "czzs", "归属不悄悄改成公司共享（越权），由 validate_keys 说出来"
    assert any("行业通识" in b and "公司共享" in b for b in validate_keys(page))
    assert not validate_keys(normalize(_gb()))


def test_old_clients_still_skip_the_page_when_assembling() -> None:
    """新版按类型跳过参考资料；0.11.0 那种不认类型的老版靠「单据」那一格跳过——两条路都得成立。"""
    from bll.knowledge.assemble import Context, _keys_ok

    page = _gb()
    assert not _keys_ok(page, Context(feature="chat", owner=""), "")
    page.kind = "doc"                       # 假装老版本把它当普通知识页
    assert not _keys_ok(page, Context(feature="chat", owner=""), ""), "单据那一格挡住整页带"


# ---------------------------------------------------------------- ④ 两个页签各列各的

def test_listing_splits_company_knowledge_and_industry() -> None:
    gb, ours, doc = _gb(), _ours(), Page(slug="d", title="冠鲁的习惯", body="x", kind="profile")
    assert listing.belongs(gb, False, industry=True) and not listing.belongs(gb, False)
    assert listing.belongs(ours, False) and not listing.belongs(ours, False, industry=True)
    assert listing.belongs(doc, False) and not listing.belongs(doc, False, industry=True)
    rule = Page(slug="r", title="规则", body="x", kind="rule")
    assert listing.belongs(rule, True) and not listing.belongs(rule, False, industry=True)
    cols = listing.columns(False, industry=True)
    # 2026-11-08 起「标题」前插一列「标签」（知识库文件夹与标签，`bll/knowledge/classify.py`）：行业通识 6 列
    assert cols == ["编号", "状态", "来源", "提议人", "标签", "标题"]
    gb.db_id = 10
    from bll.knowledge.model import SOURCE_ZH, STATUS_ZH

    assert listing.row_values(gb, False, industry=True) == ["10", STATUS_ZH["confirmed"], SOURCE_ZH[gb.source], "",
                                                             "", gb.title]
    assert listing.row_values(gb, False, industry=True, tags=("中空", "国标"))[cols.index("标签")] == "中空、国标"
    assert len(listing.row_values(gb, False, industry=True)) == len(cols)
    assert listing.row_values(ours, False)[listing.columns(False).index("类型")] == "参考资料"
    assert listing.empty_fact("", "", industry=True) == "没有行业通识的资料。"


def test_a_standard_converted_to_word_is_cut_by_clause_and_tagged(tmp_path) -> None:
    """厂里给的 GB/T 15763.2-2025 是 PDF 转出来的 Word：条号带空格（「5. 1」「6. 8.2. 1」）、封面标准号后面同一行接着
    「代替 …」、名称是「第 2 部分 :钢化玻璃」。原先走 Word 那条路只按标题样式切，99 条只切出 26 节、标题是文件名。"""
    import docx

    from bll.knowledge import doc_import

    doc = docx.Document()
    for line in ("中 华 人 民 共 和 国 国 家 标 准", "GB/T 99999.2—2025代替 GB 99999.2—2005", "建筑用安全玻璃",
                 "第 2 部分 :钢化玻璃", "Part2: Tempered glass", "2025-10-31发布        2026-08-01实施",
                 "前    言", "本文件代替 GB 99999. 2—2005。", "1   范围", "本文件规定了钢化玻璃的要求。",
                 "2   规范性引用文件", "下列文件中的内容构成本文件必不可少的条款。", "3   术语和定义", "本文件没有需要界定的术语。",
                 "4   分类", "按形状分为平型和弯型。", "5   要求", "5. 1   尺寸及偏差", "边长偏差应符合表 1 的规定 。",
                 "5.2   边部加工", "边部加工由供需双方商定 。", "5. 3   圆孔", "孔径不应小于玻璃公称厚度 。",
                 "5.4   外观质量", "不允许有爆边 。", "5.5   平整度", "弓形弯曲度不应超过 0. 3% 。",
                 "5. 12   表面应力", "表面应力不应小于 80 MPa。", "6   试验方法", "6. 8.2. 1   试验样品支架应符合附录 E 的规定 。"):
        doc.add_paragraph(line)
    path = tmp_path / "20260824150703_7710.docx"
    doc.save(str(path))
    got = doc_import.from_file(path)
    page = got.page
    assert got.ok and is_industry(page), got.note
    assert page.title == "GB/T 99999.2-2025 建筑用安全玻璃 第2部分：钢化玻璃"
    assert page.body.splitlines()[0].endswith("2025-10-31 发布，2026-08-01 实施；代替 GB 99999.2-2005。")
    assert "### 5 要求 > 5.12 表面应力" in page.body and "弓形弯曲度不应超过 0.3% 。" in page.body
    assert got.clauses >= 10
    # 不是国标的 Word 照旧按标题样式切、不打标签
    plain = docx.Document()
    plain.add_heading("钢化炉操作", level=1)
    plain.add_paragraph("温度 680℃。")
    other = tmp_path / "本厂钢化.docx"
    plain.save(str(other))
    assert not is_industry(doc_import.from_file(other).page)


# ---------------------------------------------------------------- ⑤ 挪来挪去

def test_set_industry_moves_shared_reference_pages_and_keeps_their_status(conn, as_user) -> None:
    as_user("kb.edit", "kb.review")
    ids = {}
    for key, page in (("gb", _ours(slug="gb", title="GB/T 11944-2025 中空玻璃")), ("ours", _ours()),
                      ("doc", Page(slug="doc", title="制度", body="x", kind="doc", status="confirmed")),
                      ("mine", _ours(slug="mine", title="我的笔记", owner="czzs"))):
        ok, said = store.add_page(conn, page, updated_by="张三（czzs）")
        assert ok, said
        ids[key] = page.db_id
    said = store.set_industry(conn, [ids["gb"], ids["doc"], ids["mine"]], True, updated_by="张三（czzs）")
    assert said.startswith("放进行业通识 1 页。") and "不是参考资料" in said and "个人页" in said
    got = {p.db_id: p for p in store.list_pages(conn, owner=None)[0]}
    assert is_industry(got[ids["gb"]]) and got[ids["gb"]].status == "confirmed", "只挪标签，状态不变"
    assert not is_industry(got[ids["ours"]]) and not is_industry(got[ids["mine"]])
    assert store.set_industry(conn, [ids["gb"]], False, updated_by="张三（czzs）") == "放回公司知识 1 页。"
    back = {p.db_id: p for p in store.list_pages(conn, owner=None)[0]}[ids["gb"]]
    assert not is_industry(back) and back.doc_kind == REFERENCE_DOC_KIND


def test_set_industry_needs_the_maintain_right(conn, as_user) -> None:
    as_user("kb.edit", "kb.review")
    page = _ours(slug="gb", title="GB/T 11944-2025 中空玻璃")
    assert store.add_page(conn, page)[0]
    as_user()                                   # 没有「维护知识库」
    said = store.set_industry(conn, [page.db_id], True)
    assert said.endswith("没有改。")
    assert not is_industry({p.db_id: p for p in store.list_pages(conn, owner=None)[0]}[page.db_id])


# ---------------------------------------------------------------- ⑥ 拖进来的

class _Result:
    def __init__(self, content: str) -> None:
        self.content, self.stopped, self.truncated = content, False, False


def _chat():
    calls: list[str] = []

    def fn(messages, **_kw):
        calls.append(messages[0]["content"])
        return _Result(json.dumps({"summary": "要点。", "points": ["弯曲度不超过 0.3%"]}, ensure_ascii=False))
    fn.calls = calls
    return fn


def test_a_dropped_standard_becomes_industry_without_a_summary(conn, tmp_path, as_user) -> None:
    from bll.knowledge import doc_digest as D

    as_user("kb.edit", "kb.review")
    src = tmp_path / "GB-T 99999-2025 钢化玻璃.txt"
    src.write_text("钢化玻璃的弯曲度，弓形时应不超过 0.3%。\n表面应力不应小于 90MPa。\n", encoding="utf-8")
    chat = _chat()
    out = D.import_item(conn, D.Item(name=src.name, path=str(src)), chat_fn=chat)
    assert out.ok and out.saved == 1 and not chat.calls, out.said
    page = {p.db_id: p for p in store.list_pages(conn, owner=None)[0]}[out.page_ids[0]]
    assert is_industry(page) and page.owner == "" and "行业通识" in out.said
    again = D.import_item(conn, D.Item(name=src.name, path=str(src)), chat_fn=chat)
    assert again.ok and again.saved == 0 and "导入过了" in again.said and not chat.calls


def test_dropping_on_the_industry_tab_tags_anything(conn, tmp_path, as_user) -> None:
    from bll.knowledge import doc_digest as D

    as_user("kb.edit", "kb.review")
    src = tmp_path / "玻璃行业术语.txt"
    src.write_text("中空玻璃：两片或多片玻璃以有效支撑均匀隔开并周边粘接密封。\n", encoding="utf-8")
    chat = _chat()
    out = D.import_item(conn, D.Item(name=src.name, path=str(src)), chat_fn=chat, industry=True)
    assert out.ok and out.saved == 1 and not chat.calls, out.said
    assert is_industry({p.db_id: p for p in store.list_pages(conn, owner=None)[0]}[out.page_ids[0]])
    # 拖进公司知识的普通资料照旧：全文 + 要点两页
    src2 = tmp_path / "本厂钢化要求.txt"
    src2.write_text("钢化玻璃的弯曲度，弓形时应不超过 0.3%。\n", encoding="utf-8")
    out2 = D.import_item(conn, D.Item(name=src2.name, path=str(src2)), chat_fn=chat)
    assert out2.saved == 2 and chat.calls
    assert not any(is_industry(p) for p in store.list_pages(conn, owner=None)[0] if p.db_id in out2.page_ids)


# ---------------------------------------------------------------- ⑦ 收件箱只拿行业通识比

def test_customer_standards_are_compared_with_industry_pages_only() -> None:
    from bll.inbox import standards

    gb, ours = _gb(), _ours()
    pending = _gb(slug="p", status="pending")
    personal = _gb(slug="m", owner="czzs")
    assert standards.reference_pages([gb, ours, pending, personal]) == [gb]
    hits = standards.lookup({"topic": "弯曲度", "quote": "弯曲度不超过 0.1%"}, standards.reference_pages([gb, ours]),
                            None)
    assert hits and all("GB/T 99999" in h["cite"] for h in hits), "本厂作业指导书不许当成国标条文"


def test_old_comparisons_against_every_reference_page_are_redone_but_not_a_standard_stays() -> None:
    from bll.inbox import standards

    assert standards.fresh({"ok": True, "standard": False})
    assert not standards.fresh({"ok": True, "standard": True, "pairs": [{"i": 1}]})
    assert standards.fresh({"ok": True, "standard": True, "pairs": [], "refs": standards.REFS})
    assert not standards.fresh(None)
    f = {"id": 7, "sha256": "a" * 64}
    old = {"ok": True, "standard": True, "pairs": [{"i": 1, "verdict": "严于国标"}]}
    assert standards.records_in({standards.record_key(f): old}, type("D", (), {"files": [f]})()) == []


# ---------------------------------------------------------------- 知识库页上那个页签

@pytest.fixture
def page(monkeypatch, tmp_path):
    from PySide6.QtWidgets import QApplication

    from activity.dict_activity import DictActivity
    from bll.store import db

    QApplication.instance() or QApplication([])
    monkeypatch.setattr(db, "default_db_path", lambda: tmp_path / "erpf.db")
    p = DictActivity()
    p._exec_dialogs = False            # noqa: SLF001
    p._confirm_dialogs = False         # noqa: SLF001
    return p


def test_the_industry_tab_lists_only_industry_and_moves_pages_back_and_forth(page, as_user) -> None:
    from bll.store import db

    as_user("kb.edit", "kb.review")
    conn = db.connect()
    try:
        for p in (_gb(), _ours()):
            assert store.add_page(conn, p, updated_by="张三（czzs）")[0]
    finally:
        conn.close()
    said = page.apply_params({"focus": "industry"})
    assert "行业通识" in said and page._header.current() == "industry"            # noqa: SLF001
    titles = [p.title for p in page._industry.rows]                                # noqa: SLF001
    assert titles == ["GB/T 99999-2025 钢化玻璃"]
    heads = [page._industry.table.horizontalHeaderItem(c).text()                   # noqa: SLF001
             for c in range(page._industry.table.columnCount())]                   # noqa: SLF001
    assert heads == ["编号", "状态", "来源", "提议人", "标签", "标题"]
    assert page._industry.feature_filter.isHidden()                                # noqa: SLF001
    page.apply_params({"focus": "pages"})
    shown = [p.title for p in page._pages.rows]                                    # noqa: SLF001
    assert "钢化工艺作业指导书（本厂）" in shown and "GB/T 99999-2025 钢化玻璃" not in shown
    ours = next(p for p in page._pages.rows if p.title.startswith("钢化工艺"))     # noqa: SLF001
    moved = page._pages.move_section([ours.db_id])                                 # noqa: SLF001
    assert moved.startswith("放进行业通识 1 页。"), moved
    assert all(not p.title.startswith("钢化工艺") for p in page._pages.rows)       # noqa: SLF001
    page.apply_params({"focus": "industry"})
    assert {p.title for p in page._industry.rows} == {"GB/T 99999-2025 钢化玻璃", "钢化工艺作业指导书（本厂）"}  # noqa: SLF001
    back = page._industry.move_section([ours.db_id])                               # noqa: SLF001
    assert back.startswith("放回公司知识 1 页。"), back


def test_a_page_written_in_the_industry_tab_is_saved_as_industry(page, as_user) -> None:
    as_user("kb.edit", "kb.review")
    panel = page._industry                                                          # noqa: SLF001
    page.apply_params({"focus": "industry"})
    panel.new_page()
    panel.title.setText("JC/T 2071-2011 建筑用钢化玻璃")
    panel.body.setPlainText("条款正文。")
    got = panel.page_from_editor()
    assert is_industry(got) and got.owner == "" and got.feature == "any"


def test_unknown_focus_names_five_columns(page) -> None:
    assert "六栏" in page.apply_params({"focus": "nope"})


# ---------------------------------------------------------------- 网页版同一份

def test_the_web_route_lists_the_industry_tab_like_the_desktop() -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from bll import context
    from bll.auth import service
    from bll.store import db
    from web.server import testing

    app, _fake = testing.make_app()
    conn = db.connect()
    ident = service.Identity(username="czzs", membership="pro", via="cloud", server_id=testing.COMPANY,
                             caps=("kb.edit", "kb.review"))
    with context.bind(context.RequestContext(identity=ident, session_token="t", gls1="g")):
        for p in (_gb(), _ours()):
            ok, said = store.add_page(conn, p, updated_by="张三（czzs）")
            assert ok, said
    conn.close()
    client = TestClient(app, base_url="https://testserver")
    resp = testing.login(client, "czzs", "pw")
    assert resp.status_code == 200, resp.text
    with client:
        industry = client.get("/api/knowledge/pages", params={"tab": "industry"}).json()
        pages = client.get("/api/knowledge/pages", params={"tab": "pages"}).json()
    assert industry["columns"] == listing.columns(False, industry=True) and industry["features"] == []
    assert [r["title"] for r in industry["rows"]] == ["GB/T 99999-2025 钢化玻璃"]
    assert dict(industry["rows"][0]["facts"])["类型"] == "行业通识"
    assert "GB/T 99999-2025 钢化玻璃" not in [r["title"] for r in pages["rows"]]
    assert "钢化工艺作业指导书（本厂）" in [r["title"] for r in pages["rows"]]
