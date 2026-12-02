"""半屏（与明言AI 五五分）宽度下资源页按钮不许被裁（2026-09-07 用户反馈 3：图纸与合同界面按钮文字被遮挡）。

2026-09-24 改版（资源页）：按钮换了地方——「导入资料 / 新建合同号 / 更多」在顶栏，「导出订单/合同 / 报价」
在文件夹那一行，「客户资料 / 换合同号 / 填单据号 / 删除合同号」在文件夹的「订单概况」页签
（2026-10-23 只用订单号：顶栏那颗叫「新建订单」，概况里是「客户资料 / 填（改）订单号 / 删除订单」，「填单据号」删了）；
用户点名「右半边开着明言AI 时一行两三张卡片」，所以还要锁住这个宽度下网格摆 2–3 列。

2026-12-02：页面套上**应用的真样式表**再量（claude-af 在 Win7 那套上查出来的）。原先不套，量的是离屏平台的缺省字体
（Qt5 Helvetica 12pt、Qt6 Sans Serif 9pt），Qt6 上一直绿、Qt5 上红，而真样式表下两边都超宽——用例没量到真东西。
套上之后「导出订单/合同」那颗键的样子（大一号的字、22px 内边距）也在量的里面。
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402
from tests import probes_shell as ps  # noqa: E402

_app = QApplication.instance() or QApplication([])

HALF_WIDTH = 640


def _use_temp_db(monkeypatch, tmp_path):
    from bll.store import db as db_mod

    db_path = str(tmp_path / "half.db")
    db_mod.connect(db_path).close()
    real_connect = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real_connect(db_path))
    conn = real_connect(db_path)
    for i in range(8):
        conn.execute("INSERT INTO orders(order_no, customer, project_name, order_date)"
                     " VALUES(?,?,?,?)", (f"JX-{i}", "冠鲁", f"歇甲庄{i}期", f"2026-09-{10 + i:02d}"))
    conn.execute("INSERT INTO orders(order_no, customer, project_name, order_date) VALUES(?,?,?,?)",
                 ("JX-LONG", "冠鲁", "歇甲庄村安置房二期（A地块）幕墙玻璃及室内隔断玻璃供货与安装工程", "2026-08-01"))
    conn.commit()
    conn.close()


def _settle():
    for _ in range(3):
        QApplication.processEvents()


def _page(monkeypatch, tmp_path):
    _use_temp_db(monkeypatch, tmp_path)
    from activity.orders_activity import OrdersActivity

    from ui.styles.loader import load_app_stylesheet

    page = OrdersActivity()
    page._exec_dialogs = False  # noqa: SLF001
    page.setStyleSheet(load_app_stylesheet())
    page.resize(HALF_WIDTH, 900)
    page.show()
    page.refresh()
    _settle()
    return page


def _not_clipped(buttons) -> None:
    for b in buttons:
        assert b.isVisible(), b.text() or b.toolTip()
        assert b.width() >= b.sizeHint().width() - 2, \
            f"「{b.text()}」被压窄：{b.width()} < {b.sizeHint().width()}"


def test_files_tab_buttons_not_clipped_at_half_width(monkeypatch, tmp_path):
    page = _page(monkeypatch, tmp_path)
    try:
        page.enter_folder(page._order_rows[0]["id"])  # noqa: SLF001
        _settle()
        assert page.current_section() == "files"
        _not_clipped(page._files_buttons)  # noqa: SLF001
        assert page.width() <= HALF_WIDTH + 1, f"页面被自己的最小宽度撑到了 {page.width()}"
    finally:
        page.close()


def test_header_folder_and_summary_buttons_not_clipped_at_half_width(monkeypatch, tmp_path):
    page = _page(monkeypatch, tmp_path)
    try:
        _not_clipped((page._import_btn, page._new_order_btn, page._more_btn))  # noqa: SLF001
        page.enter_folder(page._order_rows[0]["id"])  # noqa: SLF001
        _settle()
        # 2026-10-26「信息收集完全」换成两头半圆的大描边键、「导出订单/合同」换成主色大键：半屏下也不许被裁
        _not_clipped((page._import_btn, page._new_order_btn, page._more_btn,  # noqa: SLF001
                      page._complete_btn, page._export_btn, page._quote_btn))  # noqa: SLF001
        page.show_section("summary")
        _settle()
        _not_clipped((page._customer_btn, page._rename_order_btn,  # noqa: SLF001
                      page._del_order_btn))  # noqa: SLF001
        assert not hasattr(page, "_doc_no_btn")
        assert page.width() <= HALF_WIDTH + 1, f"页面被自己的最小宽度撑到了 {page.width()}"
    finally:
        page.close()


def test_a_long_project_name_in_the_breadcrumb_is_elided_not_pushing_buttons(monkeypatch, tmp_path):
    """面包屑末端的项目名很长时收成省略号（全文在悬停里），不许把顶栏按钮挤窄。"""
    page = _page(monkeypatch, tmp_path)
    try:
        long_row = next(o for o in page._order_rows if o["order_no"] == "JX-LONG")  # noqa: SLF001
        page.enter_folder(long_row["id"])
        _settle()
        title = page._crumb_title                                    # noqa: SLF001
        assert title.full_text().startswith("歇甲庄村安置房二期")
        assert title.toolTip() == title.full_text()
        assert title.text() != title.full_text() and title.text().endswith("…")
        _not_clipped((page._import_btn, page._new_order_btn, page._more_btn))  # noqa: SLF001
        assert page.width() <= HALF_WIDTH + 1
    finally:
        page.close()


def test_grid_shows_two_or_three_columns_at_half_width(monkeypatch, tmp_path):
    """用户：「右半边开着明言AI 时一行两三个」。"""
    page = _page(monkeypatch, tmp_path)
    try:
        page.set_view_mode("cards", remember=False)
        _settle()
        grid = page._order_grid  # noqa: SLF001
        ps.relayout(grid)
        _settle()
        assert 2 <= grid.columns() <= 3, grid.columns()
        right = grid.viewport().width()
        for key in ps.card_keys(grid):
            rect = grid.card_rect(key)
            if rect.isValid():
                assert rect.right() < right, "有卡片越过了视区右边（被切掉半张）"
    finally:
        page.close()
