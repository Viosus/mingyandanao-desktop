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
from tests.probes_pages import inbox_option_shown, refresh_pages, refresh_skills  # noqa: E402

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
    # 2026-10-08 话术库撤了：公司知识挪到第三个页签、页头第四段
    assert page._TAB_INDEX["pages"] == 2 and page._TAB_ZH["pages"] == "公司知识"   # noqa: SLF001
    assert page._tabs.tabText(2) == "公司知识"                                      # noqa: SLF001
    # 同日下午常用功能删了：页头少了第一段，公司知识是第三段
    assert page._header.tabs.labels()[2] == "公司知识"                            # noqa: SLF001
    said = page.apply_params({"focus": "pages", "keyword": "编号"})
    assert "公司知识" in said and "编号" in said
    assert page._tabs.currentIndex() == 2 and page._header.current() == "pages"    # noqa: SLF001
    assert "六栏" in page.apply_params({"focus": "nope"})       # 2026-10-26 加了行业通识、2026-12-11 加了原件


def test_shipped_pages_are_listed_and_can_be_hidden_but_not_deleted(page) -> None:
    refresh_pages(page)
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
    refresh_pages(page)
    page._pages.table.selectRow(_row_of(page, lambda p: p.slug == slug))             # noqa: SLF001
    page._pages.hide_selected()                                                           # noqa: SLF001
    assert "已关掉" in page._pages.hint.text() and title in page._pages.hint.text()     # noqa: SLF001
    refresh_pages(page)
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
    refresh_pages(page)
    page._pages.export_pages()                                                         # noqa: SLF001
    text = page._pages.last_export_text                                                # noqa: SLF001
    assert text.startswith("<!-- erpf-knowledge") and "## " in text
    f = tmp_path / "别人给的.erpfkb.md"
    f.write_text(text, encoding="utf-8")
    said = page._pages.import_from(str(f))
    assert "存进" in said and "待确认" in said and "来历" not in said
    assert any(p.source == "db" and p.status == "pending" for p in page._pages.rows)   # noqa: SLF001


def test_a_page_from_this_machines_data_disk_says_so_and_keeps_its_slug_when_edited(page) -> None:
    """数据盘 config 下的知识文件只在这一台机器上（2026-09-28 用户：软件不只给一家厂用）：
    页签上的来源写「本机文件」、不写「随程序发」；改一页、保存时**沿用它的 slug**——
    库里那一行确认之后才盖得住它，表里不会多出一条。

    2026-10-04 改：库里那一行**待确认时不盖**——它还没生效，本机文件那一页一直在生效，藏掉它审核的人就看不到
    自己要确认的这一条会顶掉谁（#8 待确认期间随包原条被藏掉那一条）。确认之后才只剩库里那一行。"""
    from bll import config
    from bll.knowledge.model import SOURCE_ZH

    path = config.user_config_dir() / "prompt_knowledge_本厂客户.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("## stamp-names 某客户：红章上的字样与全称\n- 适用：转格式\n- 类型：客户档案\n"
                    "章上认出某个简称的，需方写全称。\n", encoding="utf-8")
    refresh_pages(page)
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
    refresh_pages(page)
    same = [p for p in page._pages.rows if p.slug == "stamp-names"]                  # noqa: SLF001
    assert [(p.source, p.status) for p in same] == [("local", "confirmed"), ("db", "pending")], \
        "待确认的不盖本机文件那页：那一页还在生效，两条都摆出来"
    page._pages.table.selectRow(next(i for i, p in enumerate(page._pages.rows)     # noqa: SLF001
                                     if p.slug == "stamp-names" and p.source == "db"))
    page._pages.confirm_selected()                                                   # noqa: SLF001
    same = [p for p in page._pages.rows if p.slug == "stamp-names"]                  # noqa: SLF001
    assert [p.source for p in same] == ["db"], "确认之后库里那一行盖住本机文件那页，不多出一条"


def test_db_gate_reason_reaches_the_hint_and_shipped_pages_still_list(page, monkeypatch) -> None:
    from bll.store import db
    from bll.store.dbapi import DbUnavailable

    reason = "这台机器还没登录过公司账号。公司数据库要登录之后才能连。"

    def refuse(*_a, **_k):
        raise DbUnavailable(reason)

    monkeypatch.setattr(db, "connect", refuse)
    refresh_pages(page)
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
    refresh_pages(page)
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
    refresh_pages(page)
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
    refresh_pages(page)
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
    refresh_pages(page)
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
    from bll.knowledge.listing import NO_PAGES as _NO_PAGES
    from bll.knowledge import sources, store
    from bll.knowledge.model import Page
    from bll.store import db

    monkeypatch.setattr(sources, "load_shipped", lambda: ([], []))
    refresh_pages(page)
    assert page._pages.rows == [] and page._pages.hint.text() == _NO_PAGES              # noqa: SLF001
    conn = db.connect()
    try:
        ok, said = store.add_page(conn, Page(slug="bianhao", title="编号习惯",
                                             body="同一个编号分两批下，尺寸不同不算写重。"),
                                  updated_by="测试")
    finally:
        conn.close()
    assert ok, said
    refresh_pages(page)
    assert len(page._pages.rows) == 1 and page._pages.hint.text() == ""                 # noqa: SLF001

    page._pages.keyword.setText("绝对找不到的词xyz")                                  # noqa: SLF001
    refresh_pages(page)
    assert page._pages.rows == []                                                    # noqa: SLF001
    assert page._pages.hint.text() == "没有匹配「绝对找不到的词xyz」的页。"            # noqa: SLF001
    page._pages.status.setCurrentIndex(page._pages.status.findData("hidden"))            # noqa: SLF001
    assert page._pages.hint.text() == "没有匹配「绝对找不到的词xyz」、已关掉的页。"    # noqa: SLF001
    page._pages.keyword.setText("")                                                  # noqa: SLF001
    refresh_pages(page)
    assert page._pages.rows == [] and page._pages.hint.text() == "没有已关掉的页。"       # noqa: SLF001
    page._pages.status.setCurrentIndex(0)             # 回到「全部状态」（信号里就刷新）  # noqa: SLF001
    assert len(page._pages.rows) == 1 and page._pages.hint.text() == ""                 # noqa: SLF001

    # 那一行上是动作的结果：刷新没什么要说时不碰它
    page._pages.hint.setText("已确认 1 页。")                                          # noqa: SLF001
    refresh_pages(page)
    assert page._pages.hint.text() == "已确认 1 页。"                                  # noqa: SLF001


def test_a_db_failure_on_the_pages_tab_is_taken_back_once_the_db_opens(page, monkeypatch) -> None:
    reason = "这台机器还没登录过公司账号。"
    state = _flaky_db(monkeypatch, reason)
    state["down"] = True
    refresh_pages(page)
    assert reason in page._pages.hint.text()                                         # noqa: SLF001
    state["down"] = False
    refresh_pages(page)
    assert page._pages.rows and page._pages.hint.text() == ""                            # noqa: SLF001


def test_the_empty_rules_fact_goes_away_once_a_rule_exists_and_a_keyword_miss_says_so(
        page, monkeypatch) -> None:
    """「AI 规矩」页签（2026-09-30 起和公司知识同一个编辑器，只列规则）同一个毛病：「没有 AI 规则」
    只写不收；带着关键词没检索到时要照筛选条件说。开库失败那句在库好了之后也收回来。"""
    from bll.knowledge.listing import NO_RULES as _NO_RULES
    from bll.knowledge import sources
    from bll.knowledge.model import Page
    from bll.rules import store                          # 2026-10-09 起规则在规则中心
    from bll.store import db

    monkeypatch.setattr(sources, "load_shipped", lambda: ([], []))
    refresh_skills(page)
    assert page._rules.rows == [] and page._rules.hint.text() == _NO_RULES           # noqa: SLF001
    conn = db.connect()
    try:
        ok, said = store.add_page(conn, Page(slug="bianhao-first", title="编号先对再算价",
                                             body="核对时编号对上了再比价格。", kind="rule"),
                                  updated_by="测试")
    finally:
        conn.close()
    assert ok, said
    refresh_skills(page)
    assert len(page._rules.rows) == 1 and page._rules.hint.text() == ""              # noqa: SLF001
    refresh_pages(page)
    assert page._pages.rows == [], "规则不列在「公司知识」页签里"                     # noqa: SLF001

    page._rules.keyword.setText("绝对找不到的词xyz")                                  # noqa: SLF001
    refresh_skills(page)
    assert page._rules.rows == []                                                    # noqa: SLF001
    assert page._rules.hint.text() == "没有匹配「绝对找不到的词xyz」的条。"            # noqa: SLF001
    page._rules.keyword.setText("")                                                  # noqa: SLF001
    refresh_skills(page)
    assert len(page._rules.rows) == 1 and page._rules.hint.text() == ""              # noqa: SLF001

    reason = "这台机器还没登录过公司账号。"
    state = _flaky_db(monkeypatch, reason)
    state["down"] = True
    refresh_skills(page)
    assert reason in page._rules.hint.text()                                         # noqa: SLF001
    state["down"] = False
    refresh_skills(page)
    assert len(page._rules.rows) == 1 and page._rules.hint.text() == ""              # noqa: SLF001

    page._rules.hint.setText("已确认 1 条。")                                          # noqa: SLF001
    refresh_skills(page)
    assert page._rules.hint.text() == "已确认 1 条。"                                  # noqa: SLF001


# ---------------------------------------------------------------- 2026-10-04 确认与二选一的结构性修补
#
# 用户拍板（四条都按推荐）：多选「确认选中」跳过冲突列里有字的、AI 还在查这一批时一条都不确认、只选一条照确认；
# 二选一留下的那条还和别的有冲突时不确认它；程序查出的「同一条的两个版本」进冲突列（零模型，谁打开都看得见）、
# 按钮名带编号；「驳回选中」按「审核确认」置灰；已确认的随包改法关掉时缺省退回随程序发的，右键另给连带关。

_SHIPPED_SLUG = "fmt-product-config-full-name"
_SHIPPED_TITLE = "玻璃配置写全称，不照抄简写"


def _as(monkeypatch, *granted) -> None:
    """把这个人的维护权限钉成 `granted`（归属仍按单机算：页都是公司共享的）。"""
    from bll.auth import caps
    from bll.auth.service import Identity

    ident = Identity("czlq", "basic", "cloud", "jxqc", caps=tuple(granted))
    monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)


def _add_rules(*titles) -> dict:
    """往临时库的规则中心里交几条待确认的规则（2026-10-09），返回 {标题: 规则编号}。"""
    from bll.knowledge.model import Page
    from bll.rules import store
    from bll.store import db

    conn = db.connect()
    ids = {}
    try:
        for title in titles:
            p = Page(slug="", title=title, body=f"{title}：正文。", feature="format", layout="forms",
                     kind="rule", status="pending")
            ok, said = store.add_page(conn, p, updated_by="测试")
            assert ok, said
            ids[title] = p.db_id
    finally:
        conn.close()
    return ids


def _edit_shipped(body: str = "改过的写法。", *, confirm: bool = False) -> int:
    """公司库里给随程序发的那一条（`_SHIPPED_SLUG`）留着的一份改法，回规则编号。2026-10-12 起随程序发的是程序规则、
    交不出新的改法（写入口拒收），这里直接写两张表，模拟那之前交上来的（锦绣前程库里张浩雨那三条就是这种）。
    `confirm` = 已生效，否则只有等审的那一版。"""
    from bll.store import db
    from tests.rules_fixtures import insert_rule

    conn = db.connect()
    try:
        return insert_rule(conn, body, status="confirmed" if confirm else "pending", feature="format",
                           layout="forms", title=_SHIPPED_TITLE, slug=_SHIPPED_SLUG, who="张浩雨（czzhy）")
    finally:
        conn.close()


def _fake_ai(monkeypatch, pairs) -> None:
    """AI 体检换成假的：当场跑、报 `pairs`（规则编号）里那几对矛盾。"""
    from activity import knowledge_pages_panel as panel_mod
    from bll.rules import audit

    monkeypatch.setattr(panel_mod.PagesPanel, "_conflict_threads", False)

    def fake_run(live, pending, **_kw):
        ref = {p.db_id: p.id for p in live + pending}
        return audit.Audit(ok=True, checked=len(live) + len(pending), findings=[
            audit.Finding(ref[a], ref[b], "矛盾", "两条说法相反") for a, b in pairs if a in ref and b in ref])

    monkeypatch.setattr(audit, "run", fake_run)


def _select(panel, ids) -> None:
    from PySide6.QtCore import QItemSelectionModel

    panel.table.clearSelection()
    model = panel.table.selectionModel()
    flags = QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
    for i, p in enumerate(panel.rows):
        if p.db_id in ids:
            model.select(panel.table.model().index(i, 0), flags)


def _statuses(panel) -> dict:
    return {p.title: p.status for p in panel.rows if p.db_id is not None}


def test_confirming_many_skips_the_ones_with_conflicts_but_one_alone_goes_through(page, monkeypatch) -> None:
    ids = _add_rules("规则甲", "规则乙", "规则丙")
    _fake_ai(monkeypatch, [(ids["规则甲"], ids["规则乙"])])
    refresh_skills(page)
    panel = page._rules                                                              # noqa: SLF001
    _select(panel, set(ids.values()))
    panel.confirm_selected()
    assert _statuses(panel) == {"规则甲": "pending", "规则乙": "pending", "规则丙": "confirmed"}
    hint = panel.hint.text()
    assert "已确认 1 条" in hint and "2 条有冲突没确认：" in hint, hint
    assert "「规则甲」" in hint and "「规则乙」" in hint and "「规则丙」" not in hint, hint
    # 只选一条照确认：AI 误报的出口
    _select(panel, {ids["规则甲"]})
    panel.confirm_selected()
    assert _statuses(panel)["规则甲"] == "confirmed"


class _ForeverWorker:
    """一直在跑的查冲突线程（结果永远不回来）。"""

    def __init__(self, pending, existing, key, parent=None) -> None:
        from PySide6.QtCore import QObject, Signal

        class _Sig(QObject):
            done = Signal(object, str)
            finished = Signal()

        self._sig = _Sig()
        self.done, self.finished = self._sig.done, self._sig.finished
        self._key = key

    def start(self) -> None:
        pass

    def isRunning(self) -> bool:  # noqa: N802 - 照 QThread 的名字
        return True

    def requestInterruption(self) -> None:  # noqa: N802
        pass

    def wait(self, *_a) -> bool:
        return True

    def deleteLater(self) -> None:  # noqa: N802
        pass


def test_nothing_is_confirmed_in_bulk_while_the_ai_is_still_checking(page, monkeypatch) -> None:
    from activity import knowledge_pages_panel as panel_mod
    from bll.rules import audit

    ids = _add_rules("规则甲", "规则乙")
    monkeypatch.setattr(panel_mod, "_AuditWorker", _ForeverWorker)
    monkeypatch.setattr(audit, "run", lambda *_a, **_k: pytest.fail("在线程里查，界面线程不该当场查"))
    refresh_skills(page)
    panel = page._rules                                                              # noqa: SLF001
    assert panel.workers_running()
    _select(panel, set(ids.values()))
    panel.confirm_selected()
    assert panel.hint.text() == "还在查冲突，没确认。"     # 2026-10-15 起不拿 AI 当主语
    assert set(_statuses(panel).values()) == {"pending"}


def test_picking_one_that_still_conflicts_with_a_third_rejects_the_other_only(page, monkeypatch) -> None:
    ids = _add_rules("规则甲", "规则乙", "规则丁")
    _fake_ai(monkeypatch, [(ids["规则甲"], ids["规则乙"]), (ids["规则甲"], ids["规则丁"])])
    refresh_skills(page)
    panel = page._rules                                                              # noqa: SLF001
    panel.table.selectRow(next(i for i, p in enumerate(panel.rows) if p.title == "规则甲"))
    assert not panel.conflict_box.isHidden()
    assert panel.keep_a_btn.text() == f"留「规则甲」#{ids['规则甲']}"
    assert panel.keep_b_btn.text() == f"留「规则乙」#{ids['规则乙']}"
    panel.keep_a_btn.click()
    got = _statuses(panel)
    assert "规则乙" not in got and got["规则甲"] == "pending" and got["规则丁"] == "pending"
    assert "「规则乙」驳回了" in panel.hint.text(), panel.hint.text()
    assert "「规则甲」还和「规则丁」有冲突，没确认。" in panel.hint.text(), panel.hint.text()


def test_program_rules_are_not_listed_and_take_no_new_edits(page, monkeypatch) -> None:
    """2026-10-12 用户：「如果有默认的部分，全部都变成硬规则，不予显示」。随程序发的那几条不摆在「AI 规矩」页签上、
    交不出改法；公司库里之前交过的改法（库里的一行）照旧摆、照旧代替程序里那一条（同日拍板「照旧代替默认那条」）。"""
    from activity import knowledge_pages_panel as panel_mod
    from bll.knowledge.assemble import Context, assemble
    from bll.knowledge.model import Page
    from bll.knowledge.sources import load_pages
    from bll.rules import store
    from bll.store import db

    monkeypatch.setattr(panel_mod.PagesPanel, "_conflict_threads", False)
    _as(monkeypatch, "kb.review", "rules.edit")
    refresh_skills(page)
    panel = page._rules                                                              # noqa: SLF001
    assert not any(p.source == "shipped" for p in panel.rows), "程序规则不摆"
    conn = db.connect()
    try:
        ok, said = store.add_file_edit(conn, Page(slug=_SHIPPED_SLUG, title=_SHIPPED_TITLE, body="改", kind="rule",
                                                  feature="format", layout="forms", source="shipped"))
        assert not ok and said == f"「{_SHIPPED_TITLE}」是程序规则，没存。", said
        assert conn.execute("SELECT COUNT(*) FROM rules").fetchone()[0] == 0
    finally:
        conn.close()

    rid = _edit_shipped("张浩雨改过的写法。", confirm=True)
    refresh_skills(page)
    same = [(p.source, p.status, p.body) for p in panel.rows if p.slug == _SHIPPED_SLUG]
    assert same == [("db", "confirmed", "张浩雨改过的写法。")], "之前交过的改法照旧摆（库里的一行）"
    conn = db.connect()
    try:
        pages, _status = load_pages(conn, owner="")
    finally:
        conn.close()
    got = assemble(Context(feature="format", layout="contract"), pages=pages)
    bodies = [p.body for p in got.rule_pages if p.slug == _SHIPPED_SLUG]
    assert bodies == ["张浩雨改过的写法。"], "照旧代替程序里那一条，同一件事不说两遍"
    assert f"rule:{rid}" in got.rules


def test_closing_an_old_edit_of_a_program_rule_brings_the_program_rule_back(page, monkeypatch) -> None:
    """关掉公司库里那一份改法：那一行摆成「已关掉」（重新打开还能代替回去），程序里那一条照常生效。
    右键不再有「退回随程序发的 / 连随程序发的一起关」——程序规则关不掉。"""
    from PySide6.QtWidgets import QMenu

    from activity import knowledge_pages_panel as panel_mod
    from bll.knowledge.assemble import Context, assemble
    from bll.knowledge.sources import load_pages
    from bll.store import db

    monkeypatch.setattr(panel_mod.PagesPanel, "_conflict_threads", False)
    first = _edit_shipped(confirm=True)
    _as(monkeypatch, "rules.edit")
    refresh_skills(page)
    panel = page._rules                                                              # noqa: SLF001
    i = next(i for i, p in enumerate(panel.rows) if p.db_id == first)
    panel.table.selectRow(i)
    menu = QMenu()
    try:
        panel._menu_extra(menu, [panel.row_dict(i)])                                 # noqa: SLF001
        assert [a.text() for a in menu.actions() if a.text()] == []
    finally:
        menu.deleteLater()
    panel.hide_selected()
    said = panel.hint.text()
    assert "已关掉 1 条" in said and f"「{_SHIPPED_TITLE}」改用程序里的通用写法。" in said, said
    assert [(p.db_id, p.status) for p in panel.rows if p.slug == _SHIPPED_SLUG] == [(first, "hidden")], \
        "关掉的改法摆成「已关掉」那一行"

    def carried_bodies():
        conn = db.connect()
        try:
            pages, _status = load_pages(conn, owner="")
        finally:
            conn.close()
        got = assemble(Context(feature="format", layout="contract"), pages=pages)
        return [(p.source, p.body) for p in got.rule_pages if p.slug == _SHIPPED_SLUG]

    assert [src for src, _b in carried_bodies()] == ["shipped"], "程序规则回到原位、照常发给模型"
    _as(monkeypatch, "kb.review", "rules.edit")
    refresh_skills(page)
    panel.table.selectRow(next(i for i, p in enumerate(panel.rows) if p.db_id == first))
    panel.confirm_selected()                                          # 确认一条关着的 = 重新打开
    assert carried_bodies() == [("db", "改过的写法。")], "重新打开之后又代替回去"


def test_the_reject_button_follows_the_review_cap(page, monkeypatch) -> None:
    from activity import knowledge_pages_panel as panel_mod

    monkeypatch.setattr(panel_mod.PagesPanel, "_conflict_threads", False)
    ids = _add_rules("规则甲")
    _as(monkeypatch, "kb.review")                                    # 有审核、没有「维护 AI 规则」
    refresh_skills(page)
    panel = page._rules                                                              # noqa: SLF001
    assert panel.reject_btn.isEnabled() and panel.confirm_btn.isEnabled()
    assert not panel.hide_btn.isEnabled() and not panel.delete_btn.isEnabled()
    assert page._pages.reject_btn is None, "驳回只在「AI 规矩」页签"                 # noqa: SLF001
    _select(panel, {ids["规则甲"]})
    panel.reject_selected()
    assert "驳回了 1 条提议：「规则甲」" in panel.hint.text()
    assert "规则甲" not in _statuses(panel)
    _as(monkeypatch)
    refresh_skills(page)
    assert not panel.reject_btn.isEnabled()


# ---------------------------------------------------------------- 2026-10-04 收件规则进「AI 规矩」页签（实现计划第 9 步）
#
# 一条收件规则就是规则库里 kind=rule、适用 = 收件核对的一行，程序照它判 AI收件箱里「这一项算不算缺」，不发给 AI。
# 这一页只管摆：「全部功能」里多一项「收件核对」（严格相等，只在「AI 规矩」页签）；表格「客户」写正文里的、「级别」空着；
# 编辑区正文下面一行「程序读到的」；新增时适用选收件核对摆六行骨架、锁住用不上的几格；按公司下发的开关关着时
# 「适用」里没有这一项（拍板第 4 条）；收件规则之间程序查出的冲突进冲突列；`page_from_editor` 带上原行的单据 / 来历 / 标题路径。

@pytest.fixture
def inbox_switch(monkeypatch):
    """按公司下发的收件规则开关（本厂资料 company.yaml 的 `inbox.rules_enabled`）：夹具先关着，`inbox_switch(True)` 打开（代码层 1.0 起缺省开）。"""
    from bll import company
    from bll.inbox import policy

    policy.reset_cache()

    def use(on: bool) -> None:
        monkeypatch.setattr(company, "load_company_config", lambda: {"inbox": {"rules_enabled": on}})

    use(False)
    yield use
    policy.reset_cache()


def _sealant(action: str = "excuse", **kw):
    from bll.inbox import policy

    return policy.InboxRule(item="sealant", action=action, conds=(("process", ("中空",)),),
                            reason="本厂中空一律黑色结构胶", **kw)


def _insert_inbox(rule=None, *, status: str = "confirmed", feature: str = "inbox") -> int:
    """直接写库（同收件箱那几份测试）：公司共享的收件规则，2026-10-09 起写进规则中心（`tests/rules_fixtures`）；
    `feature="any"` 造被老版强转过的那种。回规则编号。"""
    from bll.inbox import policy
    from bll.store import db
    from tests.rules_fixtures import insert_rule

    rule = rule or _sealant()
    conn = db.connect()
    try:
        return insert_rule(conn, policy.format_body(rule), status=status, feature=feature,
                           title=policy.title_for(rule), slug=f"inbox-{rule.item}-{rule.action}-{status}-{feature}",
                           who="张浩雨（czzhy）")
    finally:
        conn.close()


def _cells(panel, page_id: int) -> dict:
    heads = [panel.table.horizontalHeaderItem(k).text() for k in range(panel.table.columnCount())]
    i = next(i for i, p in enumerate(panel.rows) if p.db_id == page_id)
    return {h: (panel.table.item(i, k).text() if panel.table.item(i, k) else "") for k, h in enumerate(heads)}


def _db_ids(panel) -> set:
    return {p.db_id for p in panel.rows if p.db_id is not None}


def test_the_inbox_filter_lists_only_inbox_rules_including_forced_ones(page, inbox_switch) -> None:
    from activity.knowledge_pages_panel import _pick
    from bll.inbox import policy

    real = _insert_inbox()
    forced = _insert_inbox(policy.InboxRule(item="rebate", action="excuse", customers=("某某门窗",),
                                            reason="返利另谈"), feature="any")
    normal = _add_rules("规则甲")["规则甲"]
    panel = page._rules                                                              # noqa: SLF001
    assert panel.feature_filter.findData("inbox") >= 0, "「AI 规矩」页签能按收件核对筛"
    assert page._pages.feature_filter.findData("inbox") == -1                        # noqa: SLF001
    assert page._pages.feature.findData("inbox") == -1, "公司知识页签两个下拉都没有收件核对"   # noqa: SLF001
    _pick(panel.feature_filter, "inbox")
    assert _db_ids(panel) == {real, forced}, "被老版强转成「都适用」的也认正文首行，列在这里"
    assert not any(p.db_id is None for p in panel.rows), "随程序发的规则没有一条是收件规则"
    # 「客户」那一列 2026-10-08 起规则这边不摆了（客户写在收件规则正文里，正文下面那一行「程序读到的」照写）
    got = _cells(panel, real)
    assert (got["适用"], got["级别"]) == ("收件核对", "") and "客户" not in got
    got = _cells(panel, forced)
    assert (got["适用"], got["级别"]) == ("都适用", "")
    _pick(panel.feature_filter, "format")
    assert normal in _db_ids(panel) and not ({real, forced} & _db_ids(panel)), "别的功能下不列收件规则"
    _pick(panel.feature_filter, "")
    assert {real, forced, normal} <= _db_ids(panel)


def test_selecting_an_inbox_rule_shows_what_the_program_reads(page, inbox_switch) -> None:
    from bll.inbox import policy

    inbox_switch(True)
    real = _insert_inbox()
    forced = _insert_inbox(_sealant(customers=("某某门窗",)), feature="any")
    refresh_skills(page)
    panel = page._rules                                                              # noqa: SLF001
    panel.table.selectRow(next(i for i, p in enumerate(panel.rows) if p.db_id == real))
    assert not panel.readout.isHidden()
    # 2026-10-18 起那一行是大白话（`bll/inbox/plain.explain`），六行句式只在编辑区里
    assert panel.readout.text() == "程序读到的：加工是中空的单子，「封胶」没收到不算缺。"
    assert panel.feature.currentData() == "inbox" and panel.terms.text() == "", "命中词那个记号不摆出来"
    assert not any(w.isEnabled() for w in (panel.layout_combo, panel.stage, panel.customer, panel.terms,
                                           panel.owner, panel.priority))
    # 改坏了：点名第几行、哪一格
    panel.body.setPlainText(f"{policy.HEADER}\n项：封胶\n处理：不要\n客户：所有客户\n条件：无\n理由：x")
    panel._sync_readout()                                                            # noqa: SLF001
    assert panel.readout.text().startswith("程序读不出：第 3 行「处理」写的是「不要」"), panel.readout.text()
    # 被老版编辑器强转成「都适用」的：读得出，但存不进去并说为什么
    panel.table.selectRow(next(i for i, p in enumerate(panel.rows) if p.db_id == forced))
    assert panel.feature.currentData() == "any"
    lines = panel.readout.text().splitlines()
    assert lines[0] == "程序读到的：某某门窗的单子，加工是中空时，「封胶」没收到不算缺。"
    assert lines[1].startswith("存不进去：正文是收件规则，「适用」却是「都适用」"), lines
    # 开关关上之后：选着收件规则时「适用」里照样摆得出「收件核对」（不然这一格显示不出它真正的值）
    inbox_switch(False)
    refresh_skills(page)
    assert not inbox_option_shown(panel)
    panel.table.selectRow(next(i for i, p in enumerate(panel.rows) if p.db_id == real))
    assert inbox_option_shown(panel) and panel.feature.currentData() == "inbox"
    panel.new_page()
    assert not inbox_option_shown(panel), "换成新的一条：那一项收回去"


def test_a_new_inbox_rule_gets_the_skeleton_and_the_option_follows_the_switch(page, inbox_switch) -> None:
    from activity.knowledge_pages_panel import _pick
    from bll.inbox import policy
    from bll.store import db

    panel = page._rules                                                              # noqa: SLF001
    refresh_skills(page)
    assert not inbox_option_shown(panel), "开关关着：「适用」里没有收件核对"
    inbox_switch(True)
    refresh_skills(page)
    assert inbox_option_shown(panel)
    assert page._pages.feature.findData("inbox") == -1                               # noqa: SLF001
    panel.new_page()
    _pick(panel.feature, "inbox")
    assert panel.body.toPlainText() == policy.skeleton()
    assert not any(w.isEnabled() for w in (panel.layout_combo, panel.stage, panel.customer, panel.terms,
                                           panel.owner, panel.priority))
    assert panel.readout.text().startswith("程序读不出：")
    # 骨架没动过就换走：正文清掉、几格放开
    _pick(panel.feature, "format")
    assert panel.body.toPlainText() == "" and panel.layout_combo.isEnabled() and panel.readout.isHidden()
    _pick(panel.feature, "inbox")
    panel.body.setPlainText(policy.skeleton().replace("项：", "项：封胶").replace("处理：", "处理：不算缺")
                            .replace("条件：无", "条件：加工是中空").replace("理由：", "理由：本厂习惯"))
    panel._sync_readout()                                                            # noqa: SLF001
    assert panel.readout.text() == "程序读到的：加工是中空的单子，「封胶」没收到不算缺。"
    panel.save()
    assert panel.hint.text().startswith("已记下") and "待确认" in panel.hint.text(), panel.hint.text()
    assert "确认之前不会" not in panel.hint.text()                 # 2026-10-15 起不接这句说明
    conn = db.connect()
    try:
        row = conn.execute("SELECT r.slug, v.title, v.feature, v.enforce, r.status, v.layout, v.stage, r.owner"
                           " FROM rules r JOIN rule_versions v ON v.id = r.pending_version_id").fetchone()
    finally:
        conn.close()
    assert tuple(row) == ("inbox-sealant", "收件：封胶不算缺（加工是中空）", "inbox", "inbox", "pending",
                          "any", "global", ""), tuple(row)


def test_editing_keeps_doc_kind_source_ref_and_heading_path(page) -> None:
    """原先 `page_from_editor` 把这三格一律清空：参考资料页改一次，「参考资料」那个记号就没了（0.11.0 老版靠它跳过
    整页）；迁移来的规则改一次标题，来历就没了。"""
    from bll.knowledge import store
    from bll.knowledge.model import Page
    from bll.rules import store as rules_store
    from bll.store import db

    conn = db.connect()
    try:
        ok, said = store.add_page(conn, Page(slug="gb-11944", title="中空玻璃国标", body="### 5 要求\n正文。",
                                             kind="reference", doc_kind="参考资料", source_ref="GB/T 11944-2025",
                                             heading_path="5 要求"), updated_by="测试")
        assert ok, said
        ok, said = rules_store.add_page(conn, Page(slug="moved", title="加工要求按此顺序", body="正文。",
                                                   kind="rule", feature="format",
                                                   source_ref="从张浩雨这台电脑上的转换规则迁来"),
                                        updated_by="测试")
        assert ok, said
    finally:
        conn.close()
    refresh_pages(page)
    panel = page._pages                                                              # noqa: SLF001
    panel.table.selectRow(next(i for i, p in enumerate(panel.rows) if p.slug == "gb-11944"))
    panel.body.setPlainText("### 5 要求\n改过的正文。")
    got = panel.page_from_editor()
    assert (got.doc_kind, got.source_ref, got.heading_path) == ("参考资料", "GB/T 11944-2025", "5 要求")
    panel.save()
    refresh_skills(page)
    rules = page._rules                                                              # noqa: SLF001
    rules.table.selectRow(next(i for i, p in enumerate(rules.rows) if p.slug == "moved"))
    rules.title.setText("加工要求按这个顺序排")
    rules.save()
    conn = db.connect()
    try:
        ref = conn.execute("SELECT doc_kind, source_ref FROM knowledge_pages WHERE slug = 'gb-11944'").fetchone()
        moved = conn.execute("SELECT v.title, v.source_ref FROM rules r JOIN rule_versions v"
                             " ON v.id = r.pending_version_id WHERE r.slug = 'moved'").fetchone()
    finally:
        conn.close()
    assert tuple(ref) == ("参考资料", "GB/T 11944-2025")
    assert tuple(moved) == ("加工要求按这个顺序排", "从张浩雨这台电脑上的转换规则迁来")


def test_inbox_rules_that_disagree_show_up_as_a_program_conflict(page, inbox_switch) -> None:
    inbox_switch(True)
    old = _insert_inbox()
    new = _insert_inbox(_sealant("require"), status="pending")
    refresh_skills(page)
    panel = page._rules                                                              # noqa: SLF001
    # 2026-10-15 起不标「（程序查出）」「程序查出来的：」（同 AI 那一种不再标「AI 看出来的」，铁律 12 延伸）
    assert _cells(panel, new)["冲突"] == f"矛盾：「收件：封胶不算缺（加工是中空）」#{old}"
    assert panel.conflict_note.text() == "1 处收件规则重复或说法相反。"
    panel.table.selectRow(next(i for i, p in enumerate(panel.rows) if p.db_id == new))
    # 2026-11-19 起为什么打架那一段不摆（用户「这些灰色提示文字其实可以完全不显示」）：框里只剩二选一那几颗键
    assert panel.conflict_text.text() == "" and panel._conflict_scroll.isHidden()   # noqa: SLF001
    assert "收件：封胶" in panel.keep_b_btn.text()
    assert panel.keep_a_btn.text().endswith(f"#{new}") and panel.keep_b_btn.text().endswith(f"#{old}")
    # 只选它一条点「确认选中」：store 那道闸拦下（同档说法相反的不确认）
    panel.confirm_selected()
    assert "说法相反，没确认" in panel.hint.text(), panel.hint.text()
    assert {p.db_id: p.status for p in panel.rows if p.db_id is not None}[new] == "pending"


def test_apply_params_for_the_inbox_says_so_and_selects_the_rule(page, inbox_switch) -> None:
    inbox_switch(True)
    rid = _insert_inbox()
    said = page.apply_params({"focus": "skills", "feature": "inbox", "select": rid})
    assert said == f"已打开知识库的「AI 规矩」，收件核对用的共 1 条，选中了「收件：封胶不算缺（加工是中空）」（编号 {rid}）。"
    assert [p.db_id for p in page._rules.selected()] == [rid]                       # noqa: SLF001
    said = page.apply_params({"focus": "skills", "feature": "inbox", "select": rid + 100})
    assert said.endswith(f"，编号 {rid + 100} 不在这个列表里。")
    assert "转格式用的" in page.apply_params({"focus": "skills", "feature": "format"})
    assert "用的" not in page.apply_params({"focus": "skills", "feature": "any"}), "筛不了的不说「X 用的」"


#: 旧的转换规则文件长这样（2026-10-05 用例用）：两节 common / contract，一行标签都没有
_OLD_RULES_BODY = ("## common 每种单据都适用\n一、需方写全称。\n二、日期写成「2026 年 09月 18日」。\n\n"
                   "## contract 加工承揽合同\n一、合同号照抄原件。\n")


@pytest.mark.parametrize("name, text", [
    ("张浩雨.erpfrules.md", '<!-- erpf-rules {"from": "张浩雨"} -->\n' + _OLD_RULES_BODY),
    ("prompt_doc_format.md.20260923-before-repair.bak", _OLD_RULES_BODY),
    ("改了名的规矩.md", _OLD_RULES_BODY),
])
def test_an_old_rule_file_is_refused_in_both_tabs_and_nothing_is_stored(page, tmp_path, name, text) -> None:
    """旧规则迁移与导入预检（D14）2026-10-05 删了之后：旧的转换规则文件从「所有文件」里硬挑进来，两个页签都只说
    一句事实、一条都不存。没有这一道时「AI 规矩」页签说「到『公司知识』页签导入」（那边同样不该收，假话），
    「公司知识」页签把 common / contract 两节收成两页待确认的「制度文档」——复核实跑出来的。"""
    from bll.knowledge.pagefile import OLD_RULES_SAID
    from bll.store import db

    f = tmp_path / name
    f.write_text(text, encoding="utf-8")
    for panel in (page._rules, page._pages):                                          # noqa: SLF001
        said = panel.import_from(str(f))
        assert said == OLD_RULES_SAID, said
        assert panel.hint.text() == OLD_RULES_SAID
        assert "公司知识" not in said and "AI 规矩" not in said, "不把人指到另一个页签去"
    conn = db.connect()
    try:
        rows = conn.execute("SELECT slug FROM knowledge_pages").fetchall()
    finally:
        conn.close()
    assert rows == [], "一条都不存"


def test_old_rule_files_are_recognised_and_knowledge_files_are_not() -> None:
    """判据只认看得见的形状（2026-10-05）：本程序导出的知识文件（带来历行、每页带标签）与手写的知识页都不算旧规则。"""
    from bll.knowledge.model import Page
    from bll.knowledge.pagefile import export_text, is_old_rules_file

    assert is_old_rules_file("a.ERPFRULES.md", "")
    assert is_old_rules_file("prompt_doc_format.md", "")
    assert is_old_rules_file("随便.txt", "﻿<!-- erpf-rules -->\n## common\n一、x\n")
    assert is_old_rules_file("规矩.md", _OLD_RULES_BODY.replace("\n", "\r\n"))
    # GBK 存的那份（面板按 UTF-8 读、坏字替换）照样认得：名字与节名都是 ASCII（2026-10-05 复核）
    assert is_old_rules_file("规矩.md", _OLD_RULES_BODY.encode("gbk").decode("utf-8-sig", errors="replace"))
    # 已知认不出的一种，有意不放宽（pagefile 文件头）：改了名又手加过一节自己起名的；放宽会误拒手写知识文件
    assert not is_old_rules_file("规矩.md", _OLD_RULES_BODY + "\n## my-own 自己加的\n正文。\n")
    assert not is_old_rules_file("手写.md", "## contract 合同怎么写\n照抄。\n## gb-11944 中空玻璃国标\n正文。\n")
    exported = export_text([Page(slug="contract", title="合同怎么写", body="照抄。", feature="format")])
    assert not is_old_rules_file("别人给的.erpfkb.md", exported)
    assert not is_old_rules_file("手写.md", "## contract 合同\n- 适用：转格式\n照抄。\n"), "带标签的是知识页"
    assert not is_old_rules_file("手写.md", "## gb-11944 中空玻璃国标\n正文。\n")
    assert not is_old_rules_file("手写.md", "没有节的一段话。\n")
    assert not is_old_rules_file(None, None)
