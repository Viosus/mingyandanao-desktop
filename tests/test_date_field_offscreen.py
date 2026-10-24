"""点选日期的输入框与检索栏的业务员下拉（2026-10-12 用户「筛选里面的业务员一栏做成下拉选中式，日期都变成日历选择格式」）。

锁：① `DateField` 只读、点开月历、点一天写成 YYYY-MM-DD 并发 `date_chosen`、清除发空串、程序 setText 不发；
月历按中文写、周末不标红（红是出错的颜色）；文字里没有图形字符。② 资源页检索栏：业务员是下拉（库里任务单上出现过的
业务员）、选了就筛**订单文件夹**（原先只筛文件，选了一单都不少）；两个日期是 DateField，点了一天就重列；
清除 / 点名一单时下拉放回「全部业务员」。③ 新建订单那扇（原「新建合同号」）与眼睛新建文件夹小窗的日期也是 DateField。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QDate, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from tests.probes_pages import date_popup  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _field(**kw):
    from ui.widgets.date_field import DateField

    w = DateField("起始日期", **kw)
    w.resize(200, 32)
    w.show()
    QApplication.processEvents()
    return w


def test_the_field_is_read_only_and_starts_empty_with_its_name() -> None:
    w = _field()
    try:
        assert w.isReadOnly() and w.text() == ""
        assert w.placeholderText() == "起始日期" and w.accessibleName() == "起始日期"
        assert not w.date().isValid()
    finally:
        w.close()


def test_clicking_opens_a_calendar_and_picking_a_day_fills_the_box() -> None:
    w = _field()
    got: list = []
    w.date_chosen.connect(got.append)
    try:
        QTest.mouseClick(w, Qt.MouseButton.LeftButton)
        pop = date_popup(w)
        assert pop is not None and pop.isVisible()
        assert pop.calendar.selectedDate() == QDate.currentDate()
        pop.calendar.clicked.emit(QDate(2026, 10, 1))
        assert w.text() == "2026-10-01" and got == ["2026-10-01"]
        assert not pop.isVisible()
        # 再开：月历停在框里那一天
        w.open_popup()
        assert pop.calendar.selectedDate() == QDate(2026, 10, 1)
        pop.today_btn.click()
        assert w.text() == QDate.currentDate().toString("yyyy-MM-dd")
    finally:
        w.close()


def test_clear_says_empty_once_and_set_text_says_nothing() -> None:
    w = _field(text="2026-09-01")
    got: list = []
    w.date_chosen.connect(got.append)
    try:
        assert w.text() == "2026-09-01" and got == []
        w.setText("2026-09-02")
        assert got == [], "程序写的不发"
        w.open_popup()
        date_popup(w).clear_btn.click()
        assert w.text() == "" and got == [""]
        w.clear_date()
        assert got == [""], "本来就空着不再发"
        w.setText("2026-09-03")
        QTest.keyClick(w, Qt.Key.Key_Delete)
        assert w.text() == "" and got == ["", ""]
    finally:
        w.close()


def test_the_calendar_speaks_chinese_and_weekends_are_not_red() -> None:
    from ui.widgets.line_icons import token_color

    w = _field()
    try:
        w.open_popup()
        cal = date_popup(w).calendar
        assert cal.locale().name() == "zh_CN"
        sat = cal.weekdayTextFormat(Qt.DayOfWeek.Saturday).foreground().color()
        assert sat == token_color("text.primary")
    finally:
        w.close()


def test_no_pictograph_text_in_the_widget() -> None:
    from tests.test_plain_text_ui import _pictograph_in

    w = _field()
    try:
        w.open_popup()
        texts = [w.placeholderText(), date_popup(w).today_btn.text(), date_popup(w).clear_btn.text()]
        texts += [a.text() for a in w.actions()]
        assert not any(_pictograph_in(t) for t in texts), texts
    finally:
        w.close()


# ---------------------------------------------------------------- 资源页检索栏

def _page(monkeypatch, tmp_path):
    from bll.store import db as db_mod

    db_path = str(tmp_path / "filters.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    c = real(db_path)
    ids = {}
    for key, no, project in (("A", "JX-A", "歇甲庄"), ("B", "JX-B", "项目二"), ("C", "JX-C", "")):
        ids[key] = c.execute("INSERT INTO orders(order_no, customer, project_name, order_date)"
                             " VALUES(?,?,?,?)", (no, "甲客户", project, "2026-10-01")).lastrowid
    for oid, task_no, salesman, project in ((ids["A"], "T1", "张三", "歇甲庄"), (ids["B"], "T2", "李四", "另一个项目"),
                                            (ids["B"], "T3", " 张三 ", "")):
        c.execute("INSERT INTO task_sheets(order_id, task_no, customer, salesman, project_name) VALUES(?,?,?,?,?)",
                  (oid, task_no, "甲客户", salesman, project))
    c.commit()
    c.close()
    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    page._exec_dialogs = False        # noqa: SLF001
    page._confirm_dialogs = False     # noqa: SLF001
    page.refresh()
    QApplication.processEvents()
    return page, ids


def _listed(page) -> set:
    return {r["order_no"] for r in page._order_rows}          # noqa: SLF001


def test_salesman_is_a_dropdown_of_the_salesmen_in_the_database(monkeypatch, tmp_path) -> None:
    from PySide6.QtWidgets import QComboBox

    page, _ids = _page(monkeypatch, tmp_path)
    try:
        box = page._f_salesman                                     # noqa: SLF001
        assert isinstance(box, QComboBox)
        assert [box.itemText(i) for i in range(box.count())] == ["全部业务员", "张三", "李四"]
        assert _listed(page) == {"JX-A", "JX-B", "JX-C"}
        box.setCurrentIndex(box.findData("李四"))                   # 选了就重列
        assert _listed(page) == {"JX-B"}
        box.setCurrentIndex(box.findData("张三"))
        assert _listed(page) == {"JX-A", "JX-B"}                   # B 另有一张张三的任务单
        page._clear_filters()                                      # noqa: SLF001
        assert box.currentIndex() == 0 and _listed(page) == {"JX-A", "JX-B", "JX-C"}
    finally:
        page.close()


def test_project_also_narrows_the_folders_and_there_is_no_task_number_box(monkeypatch, tmp_path) -> None:
    """项目名称筛订单文件夹（订单自己那一格或任务单上的都算）。「任务单号」那一格 2026-10-23 随只用订单号删了
    ——任务单号是单据上印的字，不再是检索的一格。"""
    page, _ids = _page(monkeypatch, tmp_path)
    try:
        assert not hasattr(page, "_f_task_no")
        assert "task_no" not in page._current_filters()           # noqa: SLF001
        page._f_project.setText("项目")                             # noqa: SLF001 - 订单自己那一格或任务单上的都算
        page.refresh()
        assert _listed(page) == {"JX-B"}
    finally:
        page.close()


def test_the_date_boxes_are_calendars_and_picking_relists(monkeypatch, tmp_path) -> None:
    from ui.widgets.date_field import DateField

    page, _ids = _page(monkeypatch, tmp_path)
    try:
        start = page._f_date_from                                  # noqa: SLF001
        assert isinstance(start, DateField) and isinstance(page._f_date_to, DateField)  # noqa: SLF001
        start.pick(QDate(2026, 10, 2))
        assert page._current_filters()["date_from"] == "2026-10-02"  # noqa: SLF001
        assert _listed(page) == set(), "选了一天就重列"
        start.clear_date()
        assert _listed(page) == {"JX-A", "JX-B", "JX-C"}
    finally:
        page.close()


def test_naming_a_customer_resets_the_salesman_dropdown(monkeypatch, tmp_path) -> None:
    page, _ids = _page(monkeypatch, tmp_path)
    try:
        box = page._f_salesman                                     # noqa: SLF001
        box.setCurrentIndex(box.findData("李四"))
        page.apply_params({"customer": "甲客户"})
        assert box.currentIndex() == 0
    finally:
        page.close()


def test_the_collapsed_bar_hides_an_unpicked_salesman_and_shows_a_picked_one(monkeypatch, tmp_path) -> None:
    page, _ids = _page(monkeypatch, tmp_path)
    try:
        box = page._f_salesman                                     # noqa: SLF001
        page._filters_collapsed = True                             # noqa: SLF001
        page._apply_filter_collapse()                              # noqa: SLF001
        assert box.isHidden()
        box.setCurrentIndex(box.findData("张三"))
        page._apply_filter_collapse()                              # noqa: SLF001
        assert not box.isHidden()
    finally:
        page.close()


def test_the_new_folder_panel_uses_calendar_dates() -> None:
    from activity.eye_new_folder import NewFolderPanel
    from ui.widgets.date_field import DateField

    panel = NewFolderPanel()
    try:
        assert isinstance(panel._order_date, DateField)           # noqa: SLF001
        assert isinstance(panel._delivery, DateField)             # noqa: SLF001
    finally:
        panel.deleteLater()
