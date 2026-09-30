"""知识库页第四个页签「公司知识」（2026-09-26 公司知识层的维护面）。

锁：页签与页头第五段都在、AI 的 `focus_dict pages` 能带到这里；随程序发的页列出来、能关掉、删不了；
自己加的页先是待确认、确认后才进装配、快照跟着刷；导出导入往返；连不上公司库时原因写在提示条上、
知识文件里的页照常列着。

2026-09-28 起文件里的页分两档（随程序发 / 本机文件，`bll/knowledge/sources.py`）：两种在应用里都删不了、
只能关掉，页面上「删不了 / 本来就在生效 / 已关掉」这几句要**对两种都成立**，并照实说是哪一种——
本机文件那页不许被说成「随程序发的」。结果只说成没成与原因，不接「用「关掉选中」…」这类下一步（铁律 12）。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def page(monkeypatch, tmp_path):
    from activity.dict_activity import DictActivity
    from bll.store import db

    monkeypatch.setattr(db, "default_db_path", lambda: tmp_path / "erpf.db")
    p = DictActivity()
    p._exec_dialogs = False            # noqa: SLF001
    p._confirm_dialogs = False         # noqa: SLF001
    return p


def _row_of(page, pred) -> int:
    return next(i for i, p in enumerate(page._pages.rows) if pred(p))     # noqa: SLF001


def _assemble(feature: str, **kw):
    from bll.knowledge.assemble import Context, assemble
    from bll.store import db

    conn = db.connect()
    try:
        return assemble(Context(feature=feature, owner="", **kw), conn=conn)
    finally:
        conn.close()


def test_the_tab_exists_and_focus_dict_lands_on_it(page) -> None:
    assert page._TAB_INDEX["pages"] == 3 and page._TAB_ZH["pages"] == "公司知识"   # noqa: SLF001
    assert page._tabs.tabText(3) == "公司知识"                                      # noqa: SLF001
    assert page._header.tabs.labels()[-1] == "公司知识"                            # noqa: SLF001
    said = page.apply_params({"focus": "pages", "keyword": "编号"})
    assert "公司知识" in said and "编号" in said
    assert page._tabs.currentIndex() == 3 and page._header.current() == "pages"    # noqa: SLF001
    assert "四栏" in page.apply_params({"focus": "nope"})


def test_shipped_pages_are_listed_and_can_be_hidden_but_not_deleted(page) -> None:
    page.refresh_pages()
    rows = page._pages.rows                                                          # noqa: SLF001
    assert rows and all(p.source == "shipped" for p in rows)
    i = _row_of(page, lambda p: p.source == "shipped" and p.status == "confirmed")
    slug, title = rows[i].slug, rows[i].title
    assert rows[i].id in _assemble(rows[i].feature).included
    # 删不了
    page._pages.table.selectRow(i)                                                   # noqa: SLF001
    page._pages.delete_selected()                                                         # noqa: SLF001
    assert page._pages.hint.text() == "随程序发的 1 页删不了。"                        # noqa: SLF001
    assert slug in {p.slug for p in page._pages.rows}, "删不了就真没删"               # noqa: SLF001
    # 能关掉：库里多一行同 slug 的「已关掉」页盖住它，装配不再带
    page.refresh_pages()
    page._pages.table.selectRow(_row_of(page, lambda p: p.slug == slug))             # noqa: SLF001
    page._pages.hide_selected()                                                           # noqa: SLF001
    assert "已关掉" in page._pages.hint.text() and title in page._pages.hint.text()     # noqa: SLF001
    page.refresh_pages()
    masked = [p for p in page._pages.rows if p.slug == slug]                         # noqa: SLF001
    assert len(masked) == 1 and masked[0].source == "db" and masked[0].status == "hidden"
    assert not any(pid.endswith("/" + slug) for pid in _assemble(rows[i].feature).included)


def test_a_new_page_is_pending_until_confirmed_and_then_reaches_assembly(page) -> None:
    from bll.knowledge import snapshot

    page._pages.new_page()                                                             # noqa: SLF001
    page._pages.title.setText("冠鲁的编号习惯")                                       # noqa: SLF001
    page._pages.body.setPlainText("冠鲁的料单同一个编号常分两批下，编号相同尺寸不同不算写重。")  # noqa: SLF001
    from activity.knowledge_pages_panel import _pick

    _pick(page._pages.feature, "check")                                              # noqa: SLF001
    page._pages.terms.setText("冠鲁、山东冠鲁")                                       # noqa: SLF001
    page._pages.save()                                                            # noqa: SLF001
    hint = page._pages.hint.text()                                                   # noqa: SLF001
    assert "待确认" in hint and "编号" in hint
    got = _assemble("check", text_probe="冠鲁那一单")
    assert not any("冠鲁的编号习惯" in p.title for p in got.pages)
    # 表里有它、状态待确认、命中词存进去了
    i = _row_of(page, lambda p: p.title == "冠鲁的编号习惯")
    row = page._pages.rows[i]                                                        # noqa: SLF001
    assert row.status == "pending" and row.match_terms == ("冠鲁", "山东冠鲁") and row.feature == "check"
    page._pages.table.selectRow(i)                                                   # noqa: SLF001
    page._pages.confirm_selected()                                                        # noqa: SLF001
    assert "已确认" in page._pages.hint.text()                                        # noqa: SLF001
    got = _assemble("check", text_probe="冠鲁那一单")
    assert any(p.title == "冠鲁的编号习惯" for p in got.pages)
    assert _assemble("check", text_probe="别家的单").included == [] or not any(
        p.title == "冠鲁的编号习惯" for p in _assemble("check", text_probe="别家的单").pages)
    # 快照跟着刷了（转格式那条路读的就是它）
    pages, taken = snapshot.read()
    assert taken and any(p.title == "冠鲁的编号习惯" for p in pages)
    # 选中它再改一遍 → 退回待确认
    page._pages.table.selectRow(_row_of(page, lambda p: p.title == "冠鲁的编号习惯"))  # noqa: SLF001
    assert "正在改" in page._pages.editing.text()                                    # noqa: SLF001
    page._pages.body.setPlainText("改过的正文。")                                    # noqa: SLF001
    page._pages.save()                                                            # noqa: SLF001
    assert "待确认" in page._pages.hint.text()                                        # noqa: SLF001


def test_export_and_import_round_trip(page, tmp_path) -> None:
    page.refresh_pages()
    page._pages.export_pages()                                                         # noqa: SLF001
    text = page._pages.last_export_text                                                # noqa: SLF001
    assert text.startswith("<!-- erpf-knowledge") and "## " in text
    f = tmp_path / "别人给的.erpfkb.md"
    f.write_text(text, encoding="utf-8")
    said = page._pages.import_from(str(f))
    assert "存进" in said and "待确认" in said and "来历" in said
    assert any(p.source == "db" and p.status == "pending" for p in page._pages.rows)   # noqa: SLF001


def test_a_page_from_this_machines_data_disk_says_so_and_keeps_its_slug_when_edited(page) -> None:
    """数据盘 config 下的知识文件只在这一台机器上（2026-09-28 用户：软件不只给一家厂用）：
    页签上的来源写「本机文件」、不写「随程序发」；改一页、保存时**沿用它的 slug**——
    库里那一行才盖得住它，表里不会多出一条。"""
    from bll import config
    from bll.knowledge.model import SOURCE_ZH

    path = config.user_config_dir() / "prompt_knowledge_本厂客户.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("## stamp-names 某客户：红章上的字样与全称\n- 适用：转格式\n- 类型：客户档案\n"
                    "章上认出某个简称的，需方写全称。\n", encoding="utf-8")
    page.refresh_pages()
    i = _row_of(page, lambda p: p.slug == "stamp-names")
    row = page._pages.rows[i]                                                        # noqa: SLF001
    assert row.source == "local" and row.id == "local:本厂客户/stamp-names"
    table = page._pages.table                                                        # noqa: SLF001
    cells = [table.item(i, c).text() for c in range(table.columnCount()) if table.item(i, c)]
    assert SOURCE_ZH["local"] == "本机文件" and "本机文件" in cells and "随程序发" not in cells
    table.selectRow(i)
    page._pages.body.setPlainText("改过的正文。")                                    # noqa: SLF001
    assert page._pages.page_from_editor().slug == "stamp-names"                         # noqa: SLF001
    page._pages.save()                                                            # noqa: SLF001
    page.refresh_pages()
    same = [p for p in page._pages.rows if p.slug == "stamp-names"]                  # noqa: SLF001
    assert [p.source for p in same] == ["db"], "库里那一行盖住本机文件那页，不多出一条"


def test_db_gate_reason_reaches_the_hint_and_shipped_pages_still_list(page, monkeypatch) -> None:
    from bll.store import db
    from bll.store.dbapi import DbUnavailable

    reason = "这台机器还没登录过公司账号。公司数据库要登录之后才能连。"

    def refuse(*_a, **_k):
        raise DbUnavailable(reason)

    monkeypatch.setattr(db, "connect", refuse)
    page.refresh_pages()
    assert reason in page._pages.hint.text()                                         # noqa: SLF001
    assert page._pages.rows and all(p.source == "shipped" for p in page._pages.rows)     # noqa: SLF001
    page._pages.save()                                                            # noqa: SLF001
    assert reason in page._pages.hint.text()                                         # noqa: SLF001
    said = page.apply_params({"focus": "pages"})
    assert "打不开数据库" in said and "知识文件里的页照常列着" in said


def _local_page(page, slug: str = "local-rule") -> int:
    """在数据盘 config 下放一份知识文件，刷新后返回那一页在表里的行号。"""
    from bll import config

    path = config.user_config_dir() / "prompt_knowledge_本厂习惯.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    # 类型写「案例」：2026-09-30 起「规矩」就是 AI 规则，列在「AI 规矩」页签，不在「公司知识」里
    path.write_text(f"## {slug} 本厂的编号习惯\n- 适用：核对\n- 类型：案例\n"
                    "同一个编号分两批下的，尺寸不同不算写重。\n", encoding="utf-8")
    page.refresh_pages()
    return _row_of(page, lambda p: p.slug == slug)


def test_a_local_page_cannot_be_deleted_and_the_page_says_which_kind_it_is(page) -> None:
    """本机文件那页在应用里删不了（2026-09-28）：按钮与右键两条路都如实说「本机文件里的」，
    不说成「随程序发的」，也不接「用「关掉选中」」这类下一步（铁律 12）；那一页还在表里。"""
    i = _local_page(page)
    assert page._pages.rows[i].source == "local"                                     # noqa: SLF001
    page._pages.table.selectRow(i)                                                   # noqa: SLF001
    page._pages.delete_selected()                                                         # noqa: SLF001
    said = page._pages.hint.text()                                                   # noqa: SLF001
    assert said == "本机文件里的 1 页删不了。", said
    # 右键菜单那条路：行 dict 带着 source
    said = page._pages.menu_delete([page._pages.row_dict(i)])                     # noqa: SLF001
    assert said == "本机文件里的 1 页删不了。", said
    page.refresh_pages()
    assert "local-rule" in {p.slug for p in page._pages.rows}                        # noqa: SLF001


def test_a_local_page_is_already_live_and_can_be_switched_off(page) -> None:
    """本机文件那页：「确认」说它本来就在生效（照实说是本机文件里的）；「关掉」照样能关——
    库里多一行同 slug 的「已关掉」页盖住它、装配不再带，来源记着是关掉本机文件里的哪一页。"""
    i = _local_page(page)
    page._pages.table.selectRow(i)                                                   # noqa: SLF001
    page._pages.confirm_selected()                                                        # noqa: SLF001
    said = page._pages.hint.text()                                                   # noqa: SLF001
    assert said == "本机文件里的 1 页本来就在生效。", said
    assert any(p.id == "local:本厂习惯/local-rule" for p in _assemble("check").pages)

    page._pages.table.selectRow(_local_page(page))                                   # noqa: SLF001
    page._pages.hide_selected()                                                           # noqa: SLF001
    said = page._pages.hint.text()                                                   # noqa: SLF001
    assert "已关掉「本厂的编号习惯」" in said and "随程序发" not in said, said
    page.refresh_pages()
    masked = [p for p in page._pages.rows if p.slug == "local-rule"]                 # noqa: SLF001
    assert len(masked) == 1 and masked[0].source == "db" and masked[0].status == "hidden"
    assert masked[0].source_ref.startswith("关掉本机文件里的 local:")
    assert not any(p.slug == "local-rule" for p in _assemble("check").pages)


def test_deleting_a_mix_of_db_and_file_pages_says_which_ones_stayed(page) -> None:
    """一次选了库里的页和文件里的页：库里那页删掉，文件里那几页没删、并照实说是哪几种（不让人以为全删了）。"""
    page._pages.new_page()                                                             # noqa: SLF001
    page._pages.title.setText("临时一页")                                              # noqa: SLF001
    page._pages.body.setPlainText("临时的正文。")                                      # noqa: SLF001
    page._pages.save()                                                            # noqa: SLF001
    _local_page(page)
    rows = [page._pages.row_dict(j) for j, p in enumerate(page._pages.rows)          # noqa: SLF001
            if p.title == "临时一页" or p.slug == "local-rule"]
    assert len(rows) == 2
    said = page._pages.menu_delete(rows)                                         # noqa: SLF001
    assert "已删除 1 页" in said and "另外本机文件里的 1 页删不了。" in said, said
    page.refresh_pages()
    slugs = {p.slug for p in page._pages.rows}                                       # noqa: SLF001
    assert "local-rule" in slugs and not any(p.title == "临时一页" for p in page._pages.rows)


# ---------------------------------------------------------------- 2026-09-28 复核：空着的那句事实不许过期

def _flaky_db(monkeypatch, reason: str) -> dict:
    """把 db.connect 换成能开关的：state["down"] 为真时抛 DbUnavailable(reason)，否则照常连临时库。"""
    from bll.store import db
    from bll.store.dbapi import DbUnavailable

    real = db.connect
    state = {"down": False}

    def connect(*a, **k):
        if state["down"]:
            raise DbUnavailable(reason)
        return real(*a, **k)

    monkeypatch.setattr(db, "connect", connect)
    return state


def test_the_empty_pages_fact_goes_away_once_a_page_exists_and_a_filter_says_what_it_filtered(
        page, monkeypatch) -> None:
    """「没有公司知识页」只在真没有、又没带筛选时说：有了一页就收回；带着关键词 / 状态没列出东西时
    照筛选条件说——筛掉了不等于没有（铁律 3）。那一行上是动作的结果时不碰它。
    原先那句只写不收：加了一页、或把检索框清掉之后，表里明明有行，底下还写着「没有公司知识页」。"""
    from activity.dict_activity import _NO_PAGES
    from bll.knowledge import sources, store
    from bll.knowledge.model import Page
    from bll.store import db

    monkeypatch.setattr(sources, "load_shipped", lambda: ([], []))
    page.refresh_pages()
    assert page._pages.rows == [] and page._pages.hint.text() == _NO_PAGES              # noqa: SLF001
    conn = db.connect()
    try:
        ok, said = store.add_page(conn, Page(slug="bianhao", title="编号习惯",
                                             body="同一个编号分两批下，尺寸不同不算写重。"),
                                  updated_by="测试")
    finally:
        conn.close()
    assert ok, said
    page.refresh_pages()
    assert len(page._pages.rows) == 1 and page._pages.hint.text() == ""                 # noqa: SLF001

    page._pages.keyword.setText("绝对找不到的词xyz")                                  # noqa: SLF001
    page.refresh_pages()
    assert page._pages.rows == []                                                    # noqa: SLF001
    assert page._pages.hint.text() == "没有匹配「绝对找不到的词xyz」的页。"            # noqa: SLF001
    page._pages.status.setCurrentIndex(page._pages.status.findData("hidden"))            # noqa: SLF001
    assert page._pages.hint.text() == "没有匹配「绝对找不到的词xyz」、已关掉的页。"    # noqa: SLF001
    page._pages.keyword.setText("")                                                  # noqa: SLF001
    page.refresh_pages()
    assert page._pages.rows == [] and page._pages.hint.text() == "没有已关掉的页。"       # noqa: SLF001
    page._pages.status.setCurrentIndex(0)             # 回到「全部状态」（信号里就刷新）  # noqa: SLF001
    assert len(page._pages.rows) == 1 and page._pages.hint.text() == ""                 # noqa: SLF001

    # 那一行上是动作的结果：刷新没什么要说时不碰它
    page._pages.hint.setText("已确认 1 页。")                                          # noqa: SLF001
    page.refresh_pages()
    assert page._pages.hint.text() == "已确认 1 页。"                                  # noqa: SLF001


def test_a_db_failure_on_the_pages_tab_is_taken_back_once_the_db_opens(page, monkeypatch) -> None:
    reason = "这台机器还没登录过公司账号。"
    state = _flaky_db(monkeypatch, reason)
    state["down"] = True
    page.refresh_pages()
    assert reason in page._pages.hint.text()                                         # noqa: SLF001
    state["down"] = False
    page.refresh_pages()
    assert page._pages.rows and page._pages.hint.text() == ""                            # noqa: SLF001


def test_the_empty_rules_fact_goes_away_once_a_rule_exists_and_a_keyword_miss_says_so(
        page, monkeypatch) -> None:
    """「AI 规矩」页签（2026-09-30 起和公司知识同一个编辑器，只列规则）同一个毛病：「没有 AI 规则」
    只写不收；带着关键词没检索到时要照筛选条件说。开库失败那句在库好了之后也收回来。"""
    from activity.dict_activity import _NO_RULES
    from bll.knowledge import sources, store
    from bll.knowledge.model import Page
    from bll.store import db

    monkeypatch.setattr(sources, "load_shipped", lambda: ([], []))
    page.refresh_skills()
    assert page._rules.rows == [] and page._rules.hint.text() == _NO_RULES           # noqa: SLF001
    conn = db.connect()
    try:
        ok, said = store.add_page(conn, Page(slug="bianhao-first", title="编号先对再算价",
                                             body="核对时编号对上了再比价格。", kind="rule"),
                                  updated_by="测试")
    finally:
        conn.close()
    assert ok, said
    page.refresh_skills()
    assert len(page._rules.rows) == 1 and page._rules.hint.text() == ""              # noqa: SLF001
    page.refresh_pages()
    assert page._pages.rows == [], "规则不列在「公司知识」页签里"                     # noqa: SLF001

    page._rules.keyword.setText("绝对找不到的词xyz")                                  # noqa: SLF001
    page.refresh_skills()
    assert page._rules.rows == []                                                    # noqa: SLF001
    assert page._rules.hint.text() == "没有匹配「绝对找不到的词xyz」的条。"            # noqa: SLF001
    page._rules.keyword.setText("")                                                  # noqa: SLF001
    page.refresh_skills()
    assert len(page._rules.rows) == 1 and page._rules.hint.text() == ""              # noqa: SLF001

    reason = "这台机器还没登录过公司账号。"
    state = _flaky_db(monkeypatch, reason)
    state["down"] = True
    page.refresh_skills()
    assert reason in page._rules.hint.text()                                         # noqa: SLF001
    state["down"] = False
    page.refresh_skills()
    assert len(page._rules.rows) == 1 and page._rules.hint.text() == ""              # noqa: SLF001

    page._rules.hint.setText("已确认 1 条。")                                          # noqa: SLF001
    page.refresh_skills()
    assert page._rules.hint.text() == "已确认 1 条。"                                  # noqa: SLF001
