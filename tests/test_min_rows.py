"""显示栏位（表格、列表、树）与多行文本框起码看得见三行（铁律 13，2026-12-04 用户：「录进erp界面的明细和工序两栏实在太窄，
连一行都没有完整显示……每次做这种显示栏位或者文本框必须有一个大小下限，起码需要能显示三行」）。帮手 `ui/widgets/min_rows.py`。

- 套真样式表量：表格（含格子里放了下拉、行加高了的）与多行框交给帮手之后，最小高度够三行；样式表的 min-height 盖不回去；
- 录进 ERP 那几扇窗（录单窗明细 / 工序 / 附加计费 / 新建销售合同、新建产品的各层、扫描件核对明细的两张表）在小窗口里也是三行；
- 源码扫：`activity/` 与 `ui/` 里建表格、列表、树、多行框的地方，要在同一份文件里交给 `keep_rows` / `keep_lines`（控件类自己在
  `__init__` 里交也算）。2026-12-04 以前的那一批记在 `GRANDFATHERED`，**只许变短**：改好一个就删它那一行（没删这份测试会红）。
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QComboBox,
    QPlainTextEdit,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

VIEWS = ("QTableWidget", "QTableView", "QListWidget", "QListView", "QTreeWidget", "QTreeView",
         "QPlainTextEdit", "QTextEdit", "QTextBrowser")
#: 不按「行」摆的：不在这条规矩里（写明为什么）
EXEMPT_CLASSES = {"CardGridView": "卡片网格按一张张卡片折行摆，不是一行一行的栏位"}
#: 2026-12-04 以前就有、还没交给帮手的（「文件::变量」）。只许变短：改好一个删一行。
GRANDFATHERED = {
    "activity/access_activity.py::self._folder_table",
    "activity/access_activity.py::self._people_table",
    "activity/access_activity.py::self._role_table",
    "activity/access_activity.py::self._role_tree",
    "activity/audit_activity.py::self._check_list",
    "activity/chat_activity.py::self._input",
    "activity/chat_activity.py::self._session_list",
    "activity/check_activity.py::lst",
    "activity/check_activity.py::self._table",
    "activity/deliver_activity.py::self._table",
    "activity/dict_activity.py::self._d_table",
    "activity/doc_templates_panel.py::self._table",
    "activity/drawing_standard_panel.py::edit",
    "activity/drawing_standard_panel.py::self._table",
    "activity/excel_activity.py::self._table",
    "activity/format_activity.py::lst",
    "activity/format_activity.py::self._grid",
    "activity/format_activity.py::self._products",
    "activity/kb_sort_dialog.py::self.table",
    "activity/knowledge_classify_pane.py::self.tree",
    "activity/knowledge_pages_panel.py::self.body",
    "activity/memory_panel.py::self.body",
    "activity/memory_panel.py::self.table",
    "activity/orders_activity.py::self._log_table",
    "activity/orders_activity.py::view",
    "activity/outsource_activity.py::self._file_table",
    "activity/outsource_activity.py::self._folder_table",
    "activity/price_books_panel.py::self._history",
    "activity/price_books_panel.py::self._items_table",
    "activity/price_books_panel.py::self._rules_table",
    "activity/quote_files.py::self._table",
    "activity/quote_workbench.py::self._item_list",
    "activity/quote_workbench.py::self._tree",
    "activity/rule_conflict_window.py::self.body",
    "activity/shop_activity.py::table",
    "activity/todos_activity.py::self._tree",
    "ui/widgets/brain/choice_dialog.py::self._list",
    "ui/widgets/brain/customer_pick_dialog.py::self._list",
    "ui/widgets/brain/customer_sync_dialog.py::t",
    "ui/widgets/brain/invoice_dialogs.py::self._remark",
    "ui/widgets/brain/invoice_dialogs.py::self._table",
    "ui/widgets/chat_form.py::editor",
    "ui/widgets/check_drop_box.py::edit",
    "ui/widgets/check_drop_box.py::self._list",
    "ui/widgets/check_items_dialog.py::self._table",
    "ui/widgets/compare_dialog.py::self.table",
    "ui/widgets/compare_dialog.py::self.text",
    "ui/widgets/convert_queue.py::self._list",
    "ui/widgets/cost_params_dialog.py::self._history",
    "ui/widgets/customer_dialog.py::editor",
    "ui/widgets/doc_preview_view.py::edit",
    "ui/widgets/doc_preview_view.py::self._table",
    "ui/widgets/inbox_excuse_dialog.py::self._text",
    "ui/widgets/inbox_items_dialog.py::self._table",
    "ui/widgets/inbox_items_dialog.py::self.options",
    "ui/widgets/inbox_panel.py::self._tree",
    "ui/widgets/order_picker_dialog.py::self._list",
    "ui/widgets/outsource_confirm_dialog.py::self._remark",
    "ui/widgets/outsource_confirm_dialog.py::tree",
    "ui/widgets/pdf_pages_dialog.py::self._list",
    "ui/widgets/pdf_rotate_dialog.py::self._list",
    "ui/widgets/people_picker_dialog.py::self._list",
    "ui/widgets/price_notice_dialog.py::self._table",
    "ui/widgets/price_notice_dialog.py::self._text",
    "ui/widgets/prompt_box.py::self._input",
    "ui/widgets/quick_actions_dialog.py::self._list",
    "ui/widgets/quick_switcher.py::self._list",
    "ui/widgets/quote_dialogs.py::self._body",
    "ui/widgets/quote_dialogs.py::self._list",
    "ui/widgets/redraw_dialog.py::self._tree",
    "ui/widgets/shop_crew_dialog.py::self._step_list",
    "ui/widgets/shop_crew_dialog.py::self._table",
    "ui/widgets/shop_pin_dialog.py::self._page_list",
    "ui/widgets/shop_pin_dialog.py::self._targets",
    "ui/widgets/template_mark_dialog.py::self._cols",
    "ui/widgets/template_mark_dialog.py::self._grid",
    "ui/widgets/template_mark_dialog.py::self._slots",
    "ui/widgets/work_mode_dialog.py::self._text",
}


def _app():
    return QApplication.instance() or QApplication([])


def _settle(n: int = 6) -> None:
    for _ in range(n):
        QApplication.processEvents()


def _sheet() -> str:
    from ui.styles.loader import load_app_stylesheet

    return load_app_stylesheet()


# ---------------------------------------------------------------- 帮手本身（套真样式表）

def test_a_text_box_minimum_set_in_code_is_overridden_by_the_stylesheet_unless_kept():
    """病根：base.qss 给多行框写了 min-height，套样式时盖掉代码里设的最小高度；交给 `keep_lines` 的盖不掉。"""
    _app()
    from ui.widgets.min_rows import MIN_ROWS, keep_lines, lines_height

    host = QWidget()
    v = QVBoxLayout(host)
    plain, kept = QPlainTextEdit(), QPlainTextEdit()
    plain.setMinimumHeight(150)
    keep_lines(kept)
    v.addWidget(plain)
    v.addWidget(kept)
    host.setStyleSheet(_sheet())
    host.resize(400, 120)
    host.show()
    _settle()
    try:
        assert plain.minimumHeight() < 150                               # 样式表盖掉了（这就是「加工要求」框只剩一行的原因）
        line = kept.fontMetrics().lineSpacing()
        assert kept.minimumHeight() >= MIN_ROWS * line and kept.minimumHeight() == lines_height(kept)
        assert kept.viewport().height() >= MIN_ROWS * line
        host.setStyleSheet(_sheet() + "\n")                              # 换主题 / 字号会重新套样式
        _settle()
        assert kept.viewport().height() >= MIN_ROWS * line
    finally:
        host.deleteLater()


def test_a_table_keeps_three_rows_even_after_cell_widgets_make_rows_taller():
    _app()
    from ui.widgets.cell_widgets import fit_rows, put_cell_widget
    from ui.widgets.min_rows import keep_rows

    host = QWidget()
    v = QVBoxLayout(host)
    table = QTableWidget(5, 2)
    keep_rows(table)
    v.addWidget(table)
    host.setStyleSheet(_sheet())
    host.resize(400, 60)                                                # 窗很矮：表格照样不矮于三行
    host.show()
    _settle()
    try:
        for r in range(5):
            put_cell_widget(table, r, 1, QComboBox())
        fit_rows(table)
        _settle()
        body = table.viewport().height()
        assert body >= 3 * table.rowHeight(0) and table.rowHeight(0) > 30   # 行加高了，最小高度跟着加
    finally:
        host.deleteLater()


def test_fewer_than_three_rows_asked_is_three():
    _app()
    from ui.widgets.min_rows import keep_rows, rows_height

    table = QTableWidget(0, 1)
    keep_rows(table, 1)
    assert table.minimumHeight() == rows_height(table, 3)
    table.deleteLater()


# ---------------------------------------------------------------- 录进 ERP 那几扇窗

def _visible_rows(table) -> float:
    return table.viewport().height() / max(1, table.verticalHeader().defaultSectionSize())


def test_the_push_window_shows_three_rows_of_lines_processes_and_fees_in_a_small_window():
    _app()
    from bll.erp_api import order_push
    from bll.erp_api.session import ErpSession
    from tests import test_erp_processes as tp
    from tests.erp_fake import URL, FakeErp
    from ui.widgets.erp_push_dialog import ErpPushDialog

    fake = FakeErp()
    fake.extra_products = [tp.GLAZED_PRODUCT]
    with ErpSession(URL, "2026017", "pw", transport=fake.transport()) as s:
        draft = dict(tp.DRAFT, requirements=["彩釉：白色满版", "中空：折弯铝条，黑色结构胶，充氩气；"])
        draft["items"] = list(draft["items"]) * 3
        plan = order_push.make_plan(s, draft, prof=tp.PROF)
        dlg = ErpPushDialog(plan, session=s, conn_factory=None)
        dlg.setStyleSheet(_sheet())
        dlg.resize(1000, 560)
        dlg.show()
        _settle(8)
        try:
            for table in (dlg._lines, dlg._procs):                         # noqa: SLF001
                assert table.isVisibleTo(dlg) and _visible_rows(table) >= 3, table.objectName()
            req = dlg._req                                                  # noqa: SLF001
            assert req.viewport().height() >= 6 * req.fontMetrics().lineSpacing()
        finally:
            dlg.deleteLater()


def test_the_new_product_window_and_the_scan_review_tables_keep_three_rows():
    _app()
    from bll.erp_api import order_push
    from bll.erp_api.session import ErpSession
    from tests.erp_fake import URL, FakeErp
    from tests.test_erp_new_layer_1204 import PROF, _draft
    from ui.widgets.erp_new_product_dialog import ErpNewProductDialog
    from ui.widgets.erp_scan_review_dialog import ErpScanReviewDialog

    fake = FakeErp(composites=True)
    with ErpSession(URL, "2026017", "pw", transport=fake.transport()) as s:
        plan = order_push.make_plan(s, _draft("15mm茶色钢化+12A(结)+8mm超白钢化"), prof=PROF)
        order_push.plan_new_product(s, plan, 0)
        dlg = ErpNewProductDialog(plan, 0, session=s)
        dlg.setStyleSheet(_sheet())
        dlg.resize(760, 300)
        dlg.show()
        _settle(8)
        try:
            assert _visible_rows(dlg._layers) >= 3                          # noqa: SLF001
        finally:
            dlg.deleteLater()
    draft = {"customer": "样品", "items": [{"glass_no": "A-1", "product_config": "6mm白玻", "width_mm": "500",
                                         "height_mm": "600", "qty": "1", "unit_price": "100"}],
             "contract_extras": [{"name": "运费", "qty": "1", "unit_price": "50", "amount": "50"}]}
    review = ErpScanReviewDialog(draft)
    review.setStyleSheet(_sheet())
    review.resize(900, 300)
    review.show()
    _settle(8)
    try:
        assert _visible_rows(review._items) >= 3 and _visible_rows(review._extras) >= 3   # noqa: SLF001
    finally:
        review.deleteLater()


# ---------------------------------------------------------------- 源码扫

def _sources() -> list[Path]:
    return [p for d in ("activity", "ui") for p in (ROOT / d).rglob("*.py") if "__pycache__" not in p.parts]


def _subclasses(files) -> dict[str, Path]:
    out: dict = {}
    for p in files:
        text = p.read_text(encoding="utf-8")
        for m in re.finditer(r"^class (\w+)\(([^)]*)\):", text, re.M):
            bases = [b.strip().split(".")[-1] for b in m.group(2).split(",")]
            if any(b in VIEWS for b in bases):
                out[m.group(1)] = p
    return out


def _class_keeps_itself(name: str, path: Path) -> bool:
    text = path.read_text(encoding="utf-8")
    body = re.search(r"^class " + re.escape(name) + r"\(.*?(?=^class |\Z)", text, re.M | re.S)
    return bool(body and re.search(r"keep_(rows|lines)\(\s*self\b", body.group(0)))


def violations() -> set[str]:
    """建了表格 / 列表 / 树 / 多行框、同一份文件里却没交给 `keep_rows` / `keep_lines` 的（「文件::变量」）。"""
    files = _sources()
    subs = _subclasses(files)
    names = VIEWS + tuple(subs)
    pat = re.compile(r"([\w.\[\]]+)\s*=\s*(" + "|".join(map(re.escape, names)) + r")\(")
    out = set()
    for p in files:
        text = p.read_text(encoding="utf-8")
        for m in pat.finditer(text):
            target, cls = m.group(1), m.group(2)
            if cls in EXEMPT_CLASSES:
                continue
            if re.search(r"keep_(rows|lines)\(\s*" + re.escape(target) + r"\b", text):
                continue
            if cls in subs and _class_keeps_itself(cls, subs[cls]):
                continue
            out.add(f"{p.relative_to(ROOT).as_posix()}::{target}")
    return out


def test_every_new_table_list_tree_and_text_box_keeps_three_rows():
    found = violations()
    new = sorted(found - GRANDFATHERED)
    assert not new, ("这几处建了显示栏位 / 多行框，没交给 ui/widgets/min_rows.py 的 keep_rows / keep_lines"
                     "（铁律 13：起码看得见三行）：\n" + "\n".join(new))


def test_the_grandfathered_list_only_shrinks():
    fixed = sorted(GRANDFATHERED - violations())
    assert not fixed, "这几处已经交给帮手了（或者删了），把它们从 GRANDFATHERED 里删掉：\n" + "\n".join(fixed)


def test_the_scan_catches_what_it_should():
    """护栏真逮得住：一份没交给帮手的、一份交了的、一个在 __init__ 里交了自己的子类。"""
    sample = ("self._t = QTableWidget(0, 2)\n"
              "self._e = QPlainTextEdit()\nkeep_lines(self._e)\n")
    pat = re.compile(r"([\w.\[\]]+)\s*=\s*(" + "|".join(VIEWS) + r")\(")
    bad = [m.group(1) for m in pat.finditer(sample)
           if not re.search(r"keep_(rows|lines)\(\s*" + re.escape(m.group(1)) + r"\b", sample)]
    assert bad == ["self._t"]
    assert _class_keeps_itself("_RowsTable", ROOT / "ui/widgets/erp_scan_review_dialog.py")
