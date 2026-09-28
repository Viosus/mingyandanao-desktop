"""知识库页第四个页签「公司知识」（2026-09-26 公司知识层的维护面）。

锁：页签与页头第五段都在、AI 的 `focus_dict pages` 能带到这里；随程序发的页列出来、能关掉、删不了；
自己加的页先是待确认、确认后才进装配、快照跟着刷；导出导入往返；连不上公司库时原因写在提示条上、
随程序发的页照常列着。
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
    return next(i for i, p in enumerate(page._p_rows) if pred(p))     # noqa: SLF001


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
    rows = page._p_rows                                                          # noqa: SLF001
    assert rows and all(p.source == "shipped" for p in rows)
    i = _row_of(page, lambda p: p.source == "shipped" and p.status == "confirmed")
    slug, title = rows[i].slug, rows[i].title
    assert rows[i].id in _assemble(rows[i].feature).included
    # 删不了
    page._p_table.selectRow(i)                                                   # noqa: SLF001
    page._delete_pages()                                                         # noqa: SLF001
    assert "删不了" in page._p_hint.text()                                        # noqa: SLF001
    # 能关掉：库里多一行同 slug 的「已关掉」页盖住它，装配不再带
    page.refresh_pages()
    page._p_table.selectRow(_row_of(page, lambda p: p.slug == slug))             # noqa: SLF001
    page._hide_pages()                                                           # noqa: SLF001
    assert "已关掉" in page._p_hint.text() and title in page._p_hint.text()     # noqa: SLF001
    page.refresh_pages()
    masked = [p for p in page._p_rows if p.slug == slug]                         # noqa: SLF001
    assert len(masked) == 1 and masked[0].source == "db" and masked[0].status == "hidden"
    assert not any(pid.endswith("/" + slug) for pid in _assemble(rows[i].feature).included)


def test_a_new_page_is_pending_until_confirmed_and_then_reaches_assembly(page) -> None:
    from bll.knowledge import snapshot

    page._new_page()                                                             # noqa: SLF001
    page._p_title.setText("冠鲁的编号习惯")                                       # noqa: SLF001
    page._p_body.setPlainText("冠鲁的料单同一个编号常分两批下，编号相同尺寸不同不算写重。")  # noqa: SLF001
    page._pick(page._p_feature, "check")                                         # noqa: SLF001
    page._p_terms.setText("冠鲁、山东冠鲁")                                       # noqa: SLF001
    page._save_page()                                                            # noqa: SLF001
    hint = page._p_hint.text()                                                   # noqa: SLF001
    assert "待确认" in hint and "编号" in hint
    got = _assemble("check", text_probe="冠鲁那一单")
    assert not any("冠鲁的编号习惯" in p.title for p in got.pages)
    # 表里有它、状态待确认、命中词存进去了
    i = _row_of(page, lambda p: p.title == "冠鲁的编号习惯")
    row = page._p_rows[i]                                                        # noqa: SLF001
    assert row.status == "pending" and row.match_terms == ("冠鲁", "山东冠鲁") and row.feature == "check"
    page._p_table.selectRow(i)                                                   # noqa: SLF001
    page._confirm_pages()                                                        # noqa: SLF001
    assert "已确认" in page._p_hint.text()                                        # noqa: SLF001
    got = _assemble("check", text_probe="冠鲁那一单")
    assert any(p.title == "冠鲁的编号习惯" for p in got.pages)
    assert _assemble("check", text_probe="别家的单").included == [] or not any(
        p.title == "冠鲁的编号习惯" for p in _assemble("check", text_probe="别家的单").pages)
    # 快照跟着刷了（转格式那条路读的就是它）
    pages, taken = snapshot.read()
    assert taken and any(p.title == "冠鲁的编号习惯" for p in pages)
    # 选中它再改一遍 → 退回待确认
    page._p_table.selectRow(_row_of(page, lambda p: p.title == "冠鲁的编号习惯"))  # noqa: SLF001
    assert "正在改" in page._p_editing.text()                                    # noqa: SLF001
    page._p_body.setPlainText("改过的正文。")                                    # noqa: SLF001
    page._save_page()                                                            # noqa: SLF001
    assert "待确认" in page._p_hint.text()                                        # noqa: SLF001


def test_export_and_import_round_trip(page, tmp_path) -> None:
    page.refresh_pages()
    page._export_pages()                                                         # noqa: SLF001
    text = page._last_export_text                                                # noqa: SLF001
    assert text.startswith("<!-- erpf-knowledge") and "## " in text
    f = tmp_path / "别人给的.erpfkb.md"
    f.write_text(text, encoding="utf-8")
    said = page.import_pages_from(str(f))
    assert "存进" in said and "待确认" in said and "来历" in said
    assert any(p.source == "db" and p.status == "pending" for p in page._p_rows)   # noqa: SLF001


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
    row = page._p_rows[i]                                                        # noqa: SLF001
    assert row.source == "local" and row.id == "local:本厂客户/stamp-names"
    table = page._p_table                                                        # noqa: SLF001
    cells = [table.item(i, c).text() for c in range(table.columnCount()) if table.item(i, c)]
    assert SOURCE_ZH["local"] == "本机文件" and "本机文件" in cells and "随程序发" not in cells
    table.selectRow(i)
    page._p_body.setPlainText("改过的正文。")                                    # noqa: SLF001
    assert page._page_from_editor().slug == "stamp-names"                         # noqa: SLF001
    page._save_page()                                                            # noqa: SLF001
    page.refresh_pages()
    same = [p for p in page._p_rows if p.slug == "stamp-names"]                  # noqa: SLF001
    assert [p.source for p in same] == ["db"], "库里那一行盖住本机文件那页，不多出一条"


def test_db_gate_reason_reaches_the_hint_and_shipped_pages_still_list(page, monkeypatch) -> None:
    from bll.store import db
    from bll.store.dbapi import DbUnavailable

    reason = "这台机器还没登录过公司账号。公司数据库要登录之后才能连。"

    def refuse(*_a, **_k):
        raise DbUnavailable(reason)

    monkeypatch.setattr(db, "connect", refuse)
    page.refresh_pages()
    assert reason in page._p_hint.text()                                         # noqa: SLF001
    assert page._p_rows and all(p.source == "shipped" for p in page._p_rows)     # noqa: SLF001
    page._save_page()                                                            # noqa: SLF001
    assert reason in page._p_hint.text()                                         # noqa: SLF001
    said = page.apply_params({"focus": "pages"})
    assert "打不开数据库" in said and "随程序发的页照常列着" in said
