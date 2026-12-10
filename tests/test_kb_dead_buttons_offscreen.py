"""知识库各页签点了没有任何反应的键（2026-11-26 用户：「系统性搜查如"删除选中的行"等点了没有任何反应的按键，
此类问题记得ai规则和公司知识库也有。」）。

当天逐颗点出来、修掉的：
- 「AI 规矩」「公司知识」「行业通识」三个页签的「删除选中」一行没选时一个字不写（同一排的确认 / 驳回 / 关掉都写
  「没有选中规则。」「没有选中页。」，只有它直接 return）；
- 「归一词典」的「确认选中」「删除选中」一行没选时一个字不写；
- 「公司知识」「行业通识」的「加标签…」「改名」（标签下拉右键）那一扇里什么都没写就点了确定，一个字不说
  （同一处「新建文件夹」写「文件夹名是空的。」）；
- 页头「引导录入」「AI 维护」被这一页自己拒了（用不了那一种对话、没有壳层）时，原因只当返回值交出去，页头那颗键把
  返回值丢了，人看到的是点了没反应。

另有一条扫：三个页签一行都没选时，列表那一排每颗亮着的键点下去都要写一句结果、槽里不许抛（`no_slot_errors`）。
库是临时 SQLite，模型 mock（conftest），确认框不弹。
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

pytestmark = pytest.mark.usefixtures("no_slot_errors")


@pytest.fixture
def page(monkeypatch, tmp_path):
    from activity.dict_activity import DictActivity
    from activity.knowledge_classify_pane import KnowledgeClassifyPane
    from activity.knowledge_pages_panel import PagesPanel
    from bll.store import db

    real_connect = db.connect
    path = tmp_path / "kb_dead_buttons.db"
    monkeypatch.setattr(db, "connect", lambda *_a, **_k: real_connect(path))
    monkeypatch.setattr(PagesPanel, "_conflict_threads", False)
    monkeypatch.setattr(PagesPanel, "_judge_threads", False)
    monkeypatch.setattr(PagesPanel, "_import_threads", False)
    monkeypatch.setattr(KnowledgeClassifyPane, "_sort_threads", False)
    p = DictActivity()
    p._exec_dialogs = False            # noqa: SLF001
    p._confirm_dialogs = False         # noqa: SLF001
    p.resize(1200, 800)
    p.show()
    _app.processEvents()
    yield p
    for panel in (p._rules, p._pages, p._industry):          # noqa: SLF001
        panel.editor_window.close()
    p.hide()


def _seed() -> None:
    from bll.knowledge import store
    from bll.knowledge.model import Page
    from bll.store import db
    from tests.rules_fixtures import insert_rule

    conn = db.connect()
    try:
        insert_rule(conn, "合同上需方写全称。", status="pending", feature="format", title="需方写全称", slug="dead-r1")
        store.add_page(conn, Page(slug="dead-p1", title="冠鲁习惯", body="冠鲁的编号分两批下。", kind="case"),
                       updated_by="t")
        store.add_page(conn, Page(slug="dead-i1", title="GB 15763.2 钢化玻璃", body="5.1 尺寸偏差。", kind="reference",
                                  feature="chat", doc_kind="行业通识"), updated_by="t")
        conn.commit()
    finally:
        conn.close()


PANELS = (("skills", "_rules", "没有选中规则。"), ("pages", "_pages", "没有选中页。"),
          ("industry", "_industry", "没有选中页。"))


@pytest.mark.parametrize("key,attr,said", PANELS)
def test_delete_selected_with_nothing_picked_says_so(page, key, attr, said) -> None:
    _seed()
    page.apply_params({"focus": key})
    panel = getattr(page, attr)
    assert panel.rows, "列表里有行（不是空表才谈得上「没选」）"
    panel.table.clearSelection()
    panel.hint.setText("")
    assert panel.delete_btn.isEnabled()
    panel.delete_btn.click()
    assert panel.hint.text() == said, "原先这里一个字都不写：点了「删除选中」没有任何反应"
    assert panel.rows, "什么都没删"


@pytest.mark.parametrize("key,attr,said", PANELS)
def test_every_lit_list_button_says_something_when_nothing_is_picked(page, key, attr, said) -> None:
    """一行都没选时，列表那一排每颗亮着、露着的键点下去都要写一句结果（以后再加一颗、忘了写结果，这一条就红）。"""
    _seed()
    page.apply_params({"focus": key})
    panel = getattr(page, attr)
    names = []
    for btn in panel.acts_box.findChildren(type(panel.delete_btn)):
        if btn.isHidden() or not btn.isEnabled():
            continue
        panel.table.clearSelection()
        panel.hint.setText("")
        btn.click()
        _app.processEvents()
        names.append(btn.text())
        assert panel.hint.text().strip(), f"「{btn.text()}」点了一个字都没写"
    assert {"确认选中", "关掉选中", "删除选中", "导出给别人"} <= set(names)


def _own_rows(table) -> int:
    """表里本厂的那几行（有编号的；2026-12-05 起随程序发的词条也摆在同一张表里、排在后面、没有编号）。"""
    return sum(1 for r in range(table.rowCount()) if table.item(r, 0) and table.item(r, 0).text().strip())


def test_normalize_confirm_and_delete_with_nothing_picked_say_so(page) -> None:
    from bll.widgets.knowledge_text import NORMALIZE_NOTHING_PICKED

    page.apply_params({"focus": "normalize"})
    page._d_variant.setText("精磨")                       # noqa: SLF001
    page._d_standard.setText("精磨边")                    # noqa: SLF001
    page._add_dict_entry()                                # noqa: SLF001
    assert _own_rows(page._d_table) == 1                  # noqa: SLF001
    for btn in (page._d_confirm_btn, page._d_delete_btn):  # noqa: SLF001
        page._d_table.clearSelection()                    # noqa: SLF001
        page._d_hint.setText("")                          # noqa: SLF001
        assert btn.isEnabled()
        btn.click()
        assert page._d_hint.text() == NORMALIZE_NOTHING_PICKED == "没有选中映射。"   # noqa: SLF001
    assert _own_rows(page._d_table) == 1, "什么都没删"     # noqa: SLF001
    # 选中了照旧做事（本厂的排在最前面）
    page._d_table.selectRow(0)                            # noqa: SLF001
    page._d_delete_btn.click()                            # noqa: SLF001
    assert "删除" in page._d_hint.text() and _own_rows(page._d_table) == 0   # noqa: SLF001
    # 选中的只有随程序发的词条：不删、说一句
    from bll.widgets.knowledge_text import NORMALIZE_SHIPPED_PICKED

    shipped = page._d_table.rowCount()                    # noqa: SLF001
    assert shipped > 0
    for btn in (page._d_confirm_btn, page._d_delete_btn):  # noqa: SLF001
        page._d_table.clearSelection()                    # noqa: SLF001
        page._d_table.selectRow(0)                        # noqa: SLF001
        page._d_hint.setText("")                          # noqa: SLF001
        btn.click()
        assert page._d_hint.text() == NORMALIZE_SHIPPED_PICKED   # noqa: SLF001
    assert page._d_table.rowCount() == shipped            # noqa: SLF001


def test_empty_tag_name_says_so_and_cancel_stays_quiet(page, monkeypatch) -> None:
    from activity import knowledge_classify_pane as kcp
    from bll.knowledge import classify

    _seed()
    page.apply_params({"focus": "pages"})
    panel = page._pages                                   # noqa: SLF001
    pane = panel.classify_pane
    assert pane.available()
    i = next(i for i, p in enumerate(panel.rows) if p.title == "冠鲁习惯")
    panel.table.selectRow(i)
    # 「加标签…」：什么都没写就点了确定 → 说一句；点了取消 → 不说
    monkeypatch.setattr(kcp, "_ask_item", lambda *a, **k: "  ")
    panel.hint.setText("")
    assert pane.add_tag(panel.selected()) == classify.EMPTY_TAG_SAID
    assert panel.hint.text() == "标签名是空的。"
    monkeypatch.setattr(kcp, "_ask_item", lambda *a, **k: None)
    panel.hint.setText("")
    assert pane.add_tag(panel.selected()) == "" and panel.hint.text() == ""
    # 标签下拉右键「改名」：新名字是空的 → 说一句（同 bll `classify.rename_tag` 那一句）
    monkeypatch.setattr(kcp, "_ask_item", lambda *a, **k: "钢化")
    pane.add_tag(panel.selected())
    monkeypatch.setattr(kcp, "_ask_text", lambda *a, **k: "")
    panel.hint.setText("")
    assert pane.rename_tag("钢化") == classify.EMPTY_NEW_TAG_SAID == "新的标签名是空的。"
    assert panel.hint.text() == "新的标签名是空的。"
    monkeypatch.setattr(kcp, "_ask_text", lambda *a, **k: None)
    panel.hint.setText("")
    assert pane.rename_tag("钢化") == "" and panel.hint.text() == ""


def test_header_buttons_refused_by_this_page_show_why(page, monkeypatch) -> None:
    """页头那两颗键丢掉返回值（`knowledge_header`）：这一页自己拒的原因要写在眼前这一段的结果那一行。"""
    from bll.ai import work_modes

    page.apply_params({"focus": "pages"})
    monkeypatch.setattr(work_modes, "kb_guide_refusal", lambda: "这个岗位用不了「知识库」。")
    monkeypatch.setattr(work_modes, "kb_maintain_refusal", lambda: "这个岗位用不了「知识库」。")
    page._pages.hint.setText("")                          # noqa: SLF001
    page._header.guide_btn.click()                        # noqa: SLF001
    assert page._pages.hint.text() == "这个岗位用不了「知识库」。"   # noqa: SLF001
    page._pages.hint.setText("")                          # noqa: SLF001
    page._header.maintain_btn.click()                     # noqa: SLF001
    assert page._pages.hint.text() == "这个岗位用不了「知识库」。"   # noqa: SLF001
    # 不拒、但单独建的这一页没有壳层：照实说没开始（原先只当返回值交出去）
    monkeypatch.setattr(work_modes, "kb_maintain_refusal", lambda: "")
    page.apply_params({"focus": "normalize"})
    page._d_hint.setText("")                              # noqa: SLF001
    page._header.maintain_btn.click()                     # noqa: SLF001
    assert page._d_hint.text() == "这里打不开明言AI，没开始知识库维护。"   # noqa: SLF001
    # 有壳层时由壳层说（它写在底栏上），这一页不另写
    page.maintain_starter = lambda: "壳层的那一句。"
    page._d_hint.setText("")                              # noqa: SLF001
    assert page.start_maintain() == "壳层的那一句。"
    assert page._d_hint.text() == ""                      # noqa: SLF001
