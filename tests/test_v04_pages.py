"""v0.4 的形态与新页：启动形态（第 3 条）、交付页分家（第 5 条）、
图纸查看器与提取（第 6 条）、Excel 页与工具（第 7 条）、半自动流水线（第 4 条）。

第 3 条「一进应用是全屏的会话界面」2026-09-24 被用户明说取代（照抄得到大脑改版，CLAUDE.md
「外壳换成得到大脑那样」第 1 点）：**启动在首页、AI 栏收着**。那一段现在锁新的启动形态，以及
「去任何一页的那一瞬工作区要露出来」这条没变的意图（工作区收着的形态从「对话独占」变成了
侧栏点「明言AI」占满工作区）。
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

from bll.store import db, stores  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def win():
    from activity.main_window import MainWindow

    w = MainWindow()
    w.resize(1440, 900)
    w.show()
    _app.processEvents()
    yield w
    w.close()


# ---------------------------------------------------------------- 第 3 条 启动形态

def test_startup_is_home_with_the_chat_closed(win) -> None:
    """启动 = 首页、AI 栏收着、工作区开着；阶段状态照常能看。

    原先是「对话独占、工作区宽 0、阶段条保留」。阶段条退休后阶段角标挂在侧栏导航项上
    （只读，tests/test_sidebar_offscreen.py 锁角标本身），所以这里只看侧栏在、
    阶段落到的那几项都摆着。
    """
    from ui.widgets.sidebar import STAGE_TO_NAV

    assert win.current_page_key() == "home"
    assert win.is_workspace_open() and not win.is_chat_open()
    assert win.work_width() > 0 and win.chat_width() == 0, (
        f"启动时 AI 栏没收:{[win.work_width(), win.chat_width()]}")
    assert win._sidebar.isVisibleTo(win)              # noqa: SLF001
    for stage, key in STAGE_TO_NAV.items():
        btn = win._sidebar.buttons.get(key)           # noqa: SLF001
        assert btn is not None and btn.isVisibleTo(win), f"阶段「{stage}」的角标没处挂"


def test_going_anywhere_expands_the_workspace(win) -> None:
    """点侧栏 / AI 跳转的瞬间工作区自动展开——不然页面切了什么都看不见。

    工作区收着的形态 2026-09-24 起是「明言AI 占满工作区」，就从那里出发。
    """
    win._go("chat")                                   # noqa: SLF001
    _app.processEvents()
    assert not win.is_workspace_open()
    said = win._go("check")                           # noqa: SLF001
    _app.processEvents()
    assert win.is_workspace_open()
    assert win.work_width() >= 560
    assert win._stack.currentWidget() is win._pages["check"]  # noqa: SLF001
    assert "核对" in said


def test_ai_jump_expands_the_workspace(win) -> None:
    """AI 的 ui_action 链路（经 _on_ui_action、navigate、_go 这一串）同样生效。

    从明言AI 页出发（人正跟 AI 说着话）：工作区露出来，对话留在右边不被收掉。
    """
    win._go("chat")                                   # noqa: SLF001
    _app.processEvents()
    said_box = []
    win._chat._resume_with = said_box.append          # noqa: SLF001 - 只验展开，不跑模型
    win._chat._on_ui_action({"action": "open_page", "name": "open_page",  # noqa: SLF001
                             "arguments": {"page": "orders"}})
    _app.processEvents()
    assert win.is_workspace_open()
    assert win.current_page_key() == "orders"
    assert win.chat_mode() == "panel", "AI 开页面把对话收掉了"
    assert said_box and "订单" in said_box[0]


def test_collapse_chat_from_the_ai_page_shows_workspace(win) -> None:
    """对话占满工作区时点收起：工作区露出来，不许留一整屏空白。

    原先是「对话独占态点收起对话」；那个形态现在是侧栏点「明言AI」。
    收的路有两条：开关（`toggle_chat`）与面板头 / 眼睛那边走的 `hide_ai_panel`，都要露出工作区。
    """
    win._go("chat")                                   # noqa: SLF001
    _app.processEvents()
    assert win.toggle_chat() is False
    _app.processEvents()
    assert win.work_width() > 0 and win.chat_width() == 0, (
        f"收完对话是空白屏:{[win.work_width(), win.chat_width()]}")

    win._go("chat")                                   # noqa: SLF001
    win.hide_ai_panel()
    _app.processEvents()
    assert win.is_workspace_open() and not win.is_chat_open()
    assert win.work_width() > 0


# ---------------------------------------------------------------- 第 5 条 交付分家

def test_deliver_stage_lands_on_its_own_page(win) -> None:
    from bll.workflow.stages import STAGE_PAGES

    assert STAGE_PAGES["deliver"] == "deliver"
    win._go("deliver")                                # noqa: SLF001
    assert win._stack.currentWidget() is win._pages["deliver"]  # noqa: SLF001


def test_orders_page_no_longer_exports_deliverables(win) -> None:
    """接单页不管**交付物**的导出——那是交付页的职责（用户原话：不该是同一个）。

    2026-09-04 口径修正：用户要求接单页必须有「导入资料」与「导出订单」。
    「导出订单」出的是台账（清单本身，doc_kind='ledger'），不是提料分单 / 带价料单 /
    生产任务单 / 合同文书这些交付物；交付物的四条出口仍只在交付页。
    """
    from PySide6.QtWidgets import QPushButton

    page = win._pages["orders"]                       # noqa: SLF001
    # 2026-09-26 文字键换图标键：「导入资料」是图标键，字在读屏名里
    texts = [b.text() or b.accessibleName() for b in page.findChildren(QPushButton)]
    for deliverable in ("提料分单", "带价料单", "生产任务单", "合同文书"):
        assert not any(deliverable in t for t in texts), f"接单页出现交付物导出:{texts}"
    # 2026-09-20 用户：「导出订单」「导出合同」并成「导出订单/合同」（点它跳格式页挑本单文件）
    assert "导出订单/合同" in texts and "导入资料" in texts


def test_deliver_page_has_the_four_exits(win) -> None:
    from PySide6.QtWidgets import QPushButton

    page = win._pages["deliver"]                      # noqa: SLF001
    texts = [b.text() for b in page.findChildren(QPushButton)]
    for want in ("导出提料分单", "导出生产任务单", "生成合同文书"):
        assert any(want in t for t in texts), f"交付页少了「{want}」:{texts}"
    assert any(t.startswith("导出带价料单") for t in texts)
    # 「打开导出目录」2026-09-15 删（本机目录入口；导出产物已登记上云，从历史表双击打开）
    assert not any("打开导出目录" in t for t in texts)
    assert not hasattr(page, "_open_export_dir")


def test_deliver_history_lists_registered_exports(tmp_path, monkeypatch) -> None:
    import bll.store.db as db_mod
    from activity.deliver_activity import DeliverActivity

    db_path = str(tmp_path / "erpf.db")
    conn = db.connect(db_path)
    out = tmp_path / "提料分单_x.xlsx"
    out.write_bytes(b"x")
    stores.register_export(conn, out)
    conn.commit()
    conn.close()
    real_connect = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real_connect(db_path))

    page = DeliverActivity()
    page.refresh()
    assert page._table.rowCount() == 1                # noqa: SLF001
    assert "提料分单_x.xlsx" in page._table.item(0, 2).text()  # noqa: SLF001
    assert "1 条" in page.apply_params({})


# ---------------------------------------------------------------- 第 6 条 查看器与提取

def test_viewer_zoom_clamps() -> None:
    from PySide6.QtGui import QColor, QPixmap

    from ui.widgets.image_viewer import ImageViewer

    v = ImageViewer()
    v.resize(400, 300)
    pix = QPixmap(800, 600)
    pix.fill(QColor("white"))
    v.set_pixmap(pix)
    view = v.view()
    for _ in range(40):
        view.zoom_by(2.0)
    assert view.zoom() <= 8.0
    for _ in range(80):
        view.zoom_by(0.5)
    assert view.zoom() >= 0.1
    view.reset_actual()
    assert view.zoom() == 1.0


def test_viewer_ignores_empty_pixmap() -> None:
    from PySide6.QtGui import QPixmap

    from ui.widgets.image_viewer import ImageViewer

    v = ImageViewer()
    v.set_pixmap(QPixmap())
    assert not v.has_image()
    v.view().zoom_by(2.0)      # 空图上缩放不炸即可
    v.show_fullscreen()        # 空图不弹全屏


def test_drawing_page_is_gone(win) -> None:
    """「图纸」页 2026-09-05 裁掉：壳层没有这一页，阶段条也没有这一步。"""
    from bll.workflow.stages import STAGE_ORDER

    assert "dwg" not in win._pages                    # noqa: SLF001
    assert "dwg" not in STAGE_ORDER


def test_digest_is_honest_about_truncation() -> None:
    from bll.dwg.text_digest import _MAX_TEXTS, digest_texts

    class T:
        def __init__(self, t):
            self.text = t

    class Doc:
        texts = [T(f"条目{i}") for i in range(_MAX_TEXTS + 200)]
        drawing_nos = []

    digest, note = digest_texts(Doc(), cfg={"mock": True})
    assert digest, "mock 模式该返回演示样例"
    assert f"{_MAX_TEXTS + 200} 条" in note and f"前 {_MAX_TEXTS} 条" in note


def test_digest_empty_drawing_says_so() -> None:
    from bll.dwg.text_digest import digest_texts

    class Doc:
        texts = []
        drawing_nos = []

    digest, note = digest_texts(Doc(), cfg={"mock": True})
    assert digest == "" and "没有读出任何文字" in note


# ---------------------------------------------------------------- 第 7 条 Excel

def test_excel_page_registered(win) -> None:
    from activity.ui_actions import KNOWN_PAGES

    assert "excel" in KNOWN_PAGES
    win._go("excel")                                  # noqa: SLF001
    assert win._stack.currentWidget() is win._pages["excel"]  # noqa: SLF001


def _make_xlsx(tmp_path) -> Path:
    from openpyxl import Workbook

    f = tmp_path / "样表.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "料单"
    ws["A1"] = "编号"
    ws["B1"] = 1200
    wb.save(str(f))
    return f


def test_excel_page_edit_and_save_backs_up(win, tmp_path) -> None:
    from openpyxl import load_workbook

    page = win._pages["excel"]                        # noqa: SLF001
    f = _make_xlsx(tmp_path)
    page.open_path(str(f))
    assert page._editable                             # noqa: SLF001
    # 改 B1
    page._table.item(0, 1).setText("1300")            # noqa: SLF001
    assert page._dirty, "编辑没进脏表"                 # noqa: SLF001
    page._save()                                      # noqa: SLF001
    assert not page._dirty                            # noqa: SLF001
    baks = list(tmp_path.glob("*.bak.xlsx"))
    assert len(baks) == 1, "保存没有备份原件"
    assert load_workbook(str(baks[0]))["料单"]["B1"].value == 1200
    assert load_workbook(str(f))["料单"]["B1"].value == "1300"


def test_excel_xls_is_readonly_with_reason(win) -> None:
    page = win._pages["excel"]                        # noqa: SLF001
    sample = ROOT / "samples" / "26.8.13山东冠鲁歇甲城料单带单价.xls"
    if not sample.is_file():
        pytest.skip("样例 xls 不在本机")
    page.open_path(str(sample))
    assert not page._editable                         # noqa: SLF001
    # 2026-09-28 铁律 12：只说「只能看」，「另存为 .xlsx 再打开」那句下一步删了
    assert "只能看" in page._hint.text() and "另存为" not in page._hint.text()  # noqa: SLF001


def test_excel_tools_are_graded() -> None:
    from bll.ai.tools import TOOLS

    assert TOOLS["excel_read"].readonly is True
    assert TOOLS["excel_set_cells"].readonly is False, "改表不过确认卡就是绕开铁律 2"


def test_excel_set_cells_tool_end_to_end(tmp_path, monkeypatch) -> None:
    from openpyxl import load_workbook

    from bll.ai.tools import TOOLS
    from bll.store import blobs

    f = _make_xlsx(tmp_path)
    conn = db.connect(str(tmp_path / "erpf.db"))
    # 工具只认 file_id（2026-09-15「所有链接本地盘的接口全都弃用」）：登记成一条还没上云的
    # files 行，取件走 materialize 第 1 步拿到本机那份。回传那一截在 test_ai_file_tools 里锁，
    # 这里只看「改表 + 备份」端到端，把回传打桩掉免得去碰 OSS。
    fid = conn.execute("INSERT INTO files(sha256, src_path, doc_kind) VALUES(?,?,?)",
                       ("x", str(f), "material_list")).lastrowid
    monkeypatch.setattr(blobs, "resync_if_changed", lambda *a, **k: (False, ""))
    try:
        said = TOOLS["excel_set_cells"].handler(conn, {
            "file_id": fid, "sheet": "料单",
            "cells": [{"cell": "B1", "value": 999}]})
    finally:
        conn.close()
    assert "已改 1 格" in said and "备份" in said
    assert load_workbook(str(f))["料单"]["B1"].value == 999
    assert list(tmp_path.glob("*.bak.xlsx")), "工具改表没备份"


def test_excel_xlsm_is_refused(tmp_path) -> None:
    from bll.excel.session import inspect_book

    f = tmp_path / "带宏.xlsm"
    f.write_bytes(b"PK\x03\x04")
    info, said = inspect_book(f)
    assert info is None and "宏" in said


# ---------------------------------------------------------------- 第 4 条 流水线

def _seed_order(conn, *, with_error: bool = False):
    from schemas.order import Contract, MaterialLine, MaterialList, MaterialSheet

    conn.execute("INSERT INTO orders(contract_no, customer) VALUES('HT-1','冠鲁')")
    oid = conn.execute("SELECT id FROM orders").fetchone()[0]
    stores.save_contract(conn, Contract(contract_no="HT-1"), order_id=oid)
    line = MaterialLine(seq=1, glass_no="A-1", product_config="8超白",
                        width_mm=1200, height_mm=2400, qty=1,
                        piece_area_m2=(9.99 if with_error else 2.88),
                        total_area_m2=(9.99 if with_error else 2.88),
                        unit_price=100.0)
    stores.save_material_list(conn, MaterialList(has_price=True, sheets=[
        MaterialSheet(sheet_name="s", lines=[line])]), order_id=oid, file_id=1)
    conn.commit()
    return oid


def test_pipeline_stops_on_check_errors(tmp_path) -> None:
    from bll.workflow.pipeline import after_import

    conn = db.connect(str(tmp_path / "erpf.db"))
    try:
        oid = _seed_order(conn, with_error=True)      # 面积算不平 → error
        out = after_import(conn, oid)
    finally:
        conn.close()
    assert any("已自动核对" in s for s in out.steps)
    assert any("流水线停在这里" in s for s in out.steps), out.steps
    assert out.suggestion == "", "有错误还建议起草合同"
    assert not any("报价试算" in s for s in out.steps), "有错误不该往报价走"


def test_pipeline_reaches_contract_suggestion_when_clean(tmp_path) -> None:
    from bll.pricing.engine import seed_book_from_contract
    from bll.workflow.pipeline import after_import

    conn = db.connect(str(tmp_path / "erpf.db"))
    try:
        oid = _seed_order(conn)
        # 有价目表才算得出（seed_book_from_contract 需要合同价档，这里手工建）
        conn.execute("INSERT INTO price_books(name, enabled) VALUES('默认', 1)")
        book = conn.execute("SELECT id FROM price_books").fetchone()[0]
        conn.execute(
            "INSERT INTO price_items(price_book_id, product_config, unit_price)"
            " VALUES(?, '8超白', 100)", (book,))
        conn.commit()
        out = after_import(conn, oid)
    finally:
        conn.close()
    assert any("报价试算完成" in s for s in out.steps), out.steps
    assert out.suggestion == "open_contract_form"
    assert "预填" in out.suggestion_label


def test_pipeline_does_not_guess_prices(tmp_path) -> None:
    """算不出的行如实报、不给合计、不建议起草合同（铁律 3）。"""
    from bll.workflow.pipeline import after_import

    conn = db.connect(str(tmp_path / "erpf.db"))
    try:
        oid = _seed_order(conn)                        # 没建价目表 → 算不出
        out = after_import(conn, oid)
    finally:
        conn.close()
    assert any("算不出" in s for s in out.steps), out.steps
    assert out.suggestion == ""


def test_pipeline_never_raises(tmp_path) -> None:
    """空库也好、半截数据也好，流水线只报告不炸。"""
    from bll.workflow.pipeline import after_import

    conn = db.connect(str(tmp_path / "erpf.db"))
    try:
        out = after_import(conn)
    finally:
        conn.close()
    assert out.steps and any("核对" in s for s in out.steps)
