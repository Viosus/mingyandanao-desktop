"""核对页上的核对要求（2026-11-04）：「核对要求」那一格、核对框里每份文件那一格「核对项」、报告只摆要求里的。

用户原话：「现在核对不能要求只核对几个项，需要能手动提要求，提要求的方法最好包括打字、进入文件选中需要核查的项目」
「核对的结果呈现过于复杂，语言太过机械，需要做简单化处理，强调核对出来的错误即可」。

真按一遍：两份 CSV 放进两个框、模块线程真跑（conftest 把模型钉成用不上，走模块那一种）、等它跑完、看报告。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from PySide6.QtWidgets import QApplication, QLineEdit, QPushButton  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def page(tmp_path, monkeypatch):
    from bll.store import db as db_mod

    db_path = str(tmp_path / "c.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    from activity.check_activity import CheckActivity

    pg = CheckActivity()
    pg._exec_dialogs = False                                    # noqa: SLF001
    pg.context_provider = lambda: {"order_id": None}
    yield pg
    pg.stop_workers()


def _csvs(tmp_path):
    a = tmp_path / "甲.csv"
    b = tmp_path / "乙.csv"
    a.write_text("玻璃编号,宽,高,数量\nBL-1,1000,2000,2\nBL-2,1500,2000,1\nBL-3,1200,2000,1\n", encoding="utf-8-sig")
    b.write_text("玻璃编号,宽,高,数量\nBL-1,1000,2000,2\nBL-2,1510,2000,1\nBL-3,1200,2000,4\n", encoding="utf-8-sig")
    return str(a), str(b)


def _wait(page) -> None:
    """等那一趟按框核对跑完、结果送回界面线程（去抖那一拍也跳过去）。"""
    if page._debounce.isActive():                                # noqa: SLF001
        page._debounce.stop()                                    # noqa: SLF001
        page.run_box_check()
    for _ in range(400):
        w = page._box_worker                                     # noqa: SLF001
        if w is None:
            break
        w.wait(50)
        QApplication.processEvents()
    for _ in range(5):
        QApplication.processEvents()
    assert page._box_worker is None, "核对线程没收尾"            # noqa: SLF001


def _report(page) -> str:
    t = page._table                                              # noqa: SLF001
    return "\n".join(t.item(r, 0).text() for r in range(t.rowCount()) if t.item(r, 0))


def _filled(page, tmp_path):
    a, b = _csvs(tmp_path)
    page._boxes[0].add_paths([a])                                # noqa: SLF001
    page._boxes[1].add_paths([b])                                # noqa: SLF001
    _wait(page)
    return a, b


# ---------------------------------------------------------------- 那一格

def test_the_focus_box_has_only_its_name_and_the_bucket_keys_are_gone(page) -> None:
    edit = page.findChild(QLineEdit, "checkFocus")
    assert edit is not None and edit is page._focus_edit         # noqa: SLF001
    assert edit.placeholderText() == "核对要求" and edit.accessibleName() == "核对要求"
    assert edit.toolTip() in ("", "核对要求"), "不挂说明（铁律 12）"
    names = {b.text() for b in page.findChildren(QPushButton)}
    assert not names & {"要处理的", "没核成的", "全部"}, names


def test_without_a_focus_the_report_puts_the_problems_first(page, tmp_path) -> None:
    _filled(page, tmp_path)
    text = _report(page)
    assert "发现 2 处问题：" in text, text
    assert "BL-2" in text and "BL-3" in text
    assert "[必改]" not in text and "应为：" not in text, "不再摆机械的标记与对照表"


def test_typing_a_focus_rechecks_and_shows_only_what_was_asked(page, tmp_path) -> None:
    _filled(page, tmp_path)
    page._focus_edit.setText("BL-2")                              # noqa: SLF001
    page._focus_edit.returnPressed.emit()                         # noqa: SLF001
    assert page._debounce.isActive() or page._box_worker is not None, "回车就按它重核"   # noqa: SLF001
    _wait(page)
    text = _report(page)
    assert "这一次只核编号 BL-2。" in text, text
    assert "另有 1 处问题不在这次要求里，没摆出来。" in text
    assert "发现 1 处问题：" in text and "BL-3" not in text.split("发现 1 处问题：", 1)[1]

    # 同一句再回车一次不重核
    page._focus_edit.returnPressed.emit()                         # noqa: SLF001
    assert not page._debounce.isActive() and page._box_worker is None   # noqa: SLF001

    # 清空（点那枚叉）= 照全部核
    page._focus_edit.clear()                                      # noqa: SLF001
    _wait(page)
    assert "发现 2 处问题：" in _report(page)


def test_a_focus_typed_before_any_file_is_kept_for_the_first_check(page, tmp_path) -> None:
    page._focus_edit.setText("只核数量")                           # noqa: SLF001
    page._focus_edit.editingFinished.emit()                       # noqa: SLF001
    assert page._box_worker is None and not page._debounce.isActive(), "框空着不跑"   # noqa: SLF001
    _filled(page, tmp_path)
    text = _report(page)
    assert "这一次只核数量。" in text, text
    assert "的数量两边不一样" in text and "的宽两边不一样" not in text


# ---------------------------------------------------------------- 核对项

def test_each_read_file_gets_a_pick_button_that_narrows_the_check(page, tmp_path) -> None:
    a, b = _filled(page, tmp_path)
    box = page._boxes[1]                                          # noqa: SLF001
    btns = [x for x in box.picker_buttons(b) if x.objectName() == "checkDropItems"]
    assert btns and btns[0].text() == "核对项：全部"

    dlg = box.items_dialog(b)
    assert dlg is not None
    assert dlg._table.rowCount() == 3                             # noqa: SLF001
    dlg.set_all(False)
    dlg.set_row_checked("BL-3", True)
    pick = dlg.pick()
    assert pick["items"] == ["BL-3"]
    dlg.deleteLater()

    box.set_item_pick(b, pick)
    assert box.item_picks() == {b: {"items": ["BL-3"], "aspects": [], "columns": []}}
    assert [x.text() for x in box.picker_buttons(b) if x.objectName() == "checkDropItems"] \
        == ["核对项：1 个编号（共 3 个）"]
    _wait(page)
    text = _report(page)
    assert "这一次只核编号 BL-3。" in text, text
    assert "发现 1 处问题：" in text and "BL-2" not in text.split("发现 1 处问题：", 1)[1]


def test_picking_columns_of_a_plain_table(page, tmp_path) -> None:
    _a, b = _filled(page, tmp_path)
    box = page._boxes[1]                                          # noqa: SLF001
    dlg = box.items_dialog(b)
    cols = [k for k, _w in dlg._checks]                           # noqa: SLF001
    assert "宽" in cols and "数量" in cols, cols
    for key, w in dlg._checks:                                    # noqa: SLF001
        w.setChecked(key == "宽")
    pick = dlg.pick()
    dlg.deleteLater()
    assert pick == {"items": [], "aspects": [], "columns": ["宽"]}
    box.set_item_pick(b, pick)
    _wait(page)
    text = _report(page)
    assert "这一次只核《宽》。" in text, text
    assert "的宽两边不一样" in text and "的数量两边不一样" not in text


def test_removing_a_file_forgets_its_picks(page, tmp_path) -> None:
    _a, b = _filled(page, tmp_path)
    box = page._boxes[1]                                          # noqa: SLF001
    box.set_item_pick(b, {"items": ["BL-3"]})
    _wait(page)
    box.remove_path(b)
    assert box.item_picks() == {}


def test_format_page_boxes_have_no_pick_button(tmp_path) -> None:
    """「核对项」只在核对页的框上（整理页那几个框不认核对要求）。"""
    from ui.widgets.check_drop_box import CheckDropBox

    a, _b = _csvs(tmp_path)
    box = CheckDropBox("要转的文件")
    box.add_paths([a])
    assert box.catalog_file(a) is None and box.items_dialog(a) is None
