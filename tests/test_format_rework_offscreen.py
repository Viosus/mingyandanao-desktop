"""格式页 2026-09-08 重做的离屏闭环（用户三条：料单也要 AI 识别 / 格式页操作逻辑 / 读图看得到图）。

- 顶部常显当前单；页面只有一页，没有子页签（2026-09-28 读图纠错整个删掉之后）；
- 「从本单文件里选」列当前单名下的全部文件；
- 料单：核对完「存为本单料单」→ xlsx 落单号文件夹 + material_lines 入库 + 档案挂单 + 变更日志；
  没锁定单号如实拒绝，不编单号；
- 扫描件 PDF 能当识别输入（渲染第一页），不认的后缀说清楚。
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

from PySide6.QtWidgets import QApplication  # noqa: E402


_app = QApplication.instance() or QApplication([])

#: 这一模块造出来的格式页，每条用例跑完当场收掉（见 `_release_pages`）
_MADE: list = []


def _release(*widgets) -> None:
    """用完的页面在 Qt 这边当场删干净：等它名下的工作线程停下，deleteLater，再立刻处理 DeferredDelete。

    **光 `deleteLater()` + `processEvents()` 不够**（2026-09-28 实测）：不在事件循环里时
    processEvents 不处理 DeferredDelete，页面照样活着，最后还是交给 Python 的循环 GC 去收。
    而 GC 哪一刻触发说不准——复核实测它在后面一条用例的 showEvent 里触发，析构格式页那张
    成品表时去调 RowMenu.eventFilter，那时 RowMenu 的 __dict__ 已被 GC 清空，报
    `'RowMenu' object has no attribute '_table'`，红在一条跟这里毫不相干的用例上。
    """
    from PySide6.QtCore import QCoreApplication, QEvent, QThread

    for w in widgets:
        try:
            for t in w.findChildren(QThread):
                t.wait(30000)
            w.deleteLater()
        except RuntimeError:
            pass            # 已经被 Qt 收掉了
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture(autouse=True)
def _release_pages():
    yield
    _release(*_MADE)
    _MADE.clear()


def _use_temp_db(monkeypatch, tmp_path) -> str:
    from bll.store import db as db_mod

    db_path = str(tmp_path / "fmt.db")
    db_mod.connect(db_path).close()
    real_connect = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real_connect(db_path))
    return db_path


def _mkdir(p):
    p.mkdir(parents=True, exist_ok=True)
    return p


def _page(monkeypatch, tmp_path):
    from bll.sources import importer

    db_path = _use_temp_db(monkeypatch, tmp_path)
    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path / "archive")
    # 「存为本单料单」2026-09-15 起写进导出目录（不再落本机备份目录）——指到临时盘，别写进真数据盘
    monkeypatch.setattr("bll.exports.export_root", lambda: _mkdir(tmp_path / "exports"))
    from activity.format_activity import FormatActivity

    page = FormatActivity()
    _MADE.append(page)
    page.refresh()
    return page, db_path


def _order(db_path: str) -> int:
    from bll.store import db as db_mod

    conn = db_mod.connect(db_path)
    cur = conn.execute("INSERT INTO orders(order_no, customer, project_name)"
                       " VALUES('JX-9','冠鲁','歇甲庄')")
    oid = int(cur.lastrowid)
    conn.commit()
    conn.close()
    return oid


def _ctx(oid: int) -> dict:
    return {"order_id": oid, "order_no": "JX-9", "customer": "冠鲁", "project": "歇甲庄"}


# ---------------------------------------------------------------- 结构与当前单

def test_single_page_and_context_line(monkeypatch, tmp_path) -> None:
    """2026-09-28 用户「把读图纠错的整个功能删掉」：没有页签容器了，转换那一页直接摆在页面上。"""
    from PySide6.QtWidgets import QTabWidget

    page, db_path = _page(monkeypatch, tmp_path)
    assert page._convert_page.parent() is page                           # noqa: SLF001
    assert not hasattr(page, "_tabs")
    tabs = [t.tabText(i) for t in page.findChildren(QTabWidget) for i in range(t.count())]
    assert "读图纠错" not in tabs and "料单转换" not in tabs
    assert "没有锁定" in page._ctx_label.text()  # noqa: SLF001

    oid = _order(db_path)
    page.context_provider = lambda: _ctx(oid)
    page.refresh()
    text = page._ctx_label.text()  # noqa: SLF001
    assert "冠鲁" in text and "JX-9" in text and "单据号" not in text   # 单据号弃用（2026-10-23）
    # 这一单还没有订单号：写「订单号未提供」（铁律 3）
    page.context_provider = lambda: dict(_ctx(oid), order_no="")
    page.refresh()
    assert "订单号未提供" in page._ctx_label.text()  # noqa: SLF001


def test_pick_from_order_lists_only_this_orders_fitting_files(monkeypatch, tmp_path) -> None:
    from bll.store import db as db_mod

    page, db_path = _page(monkeypatch, tmp_path)
    oid = _order(db_path)
    other = _order_other(db_path)
    conn = db_mod.connect(db_path)
    for name, order in (("料单拍照.jpg", oid), ("扫描料单.pdf", oid), ("加工图.dxf", oid),
                        ("料单.xlsx", oid), ("别单的图.dxf", other)):
        conn.execute("INSERT INTO files(kind, doc_kind, src_path, sha256, order_id)"
                     " VALUES('x','y',?,?,?)", (f"D:/x/{name}", name[:8].ljust(8, "x"), order))
    conn.commit()
    conn.close()

    # 2026-09-15 起 _order_files 回 (行, 为什么列不出来)：空列表不等于「没有文件」，
    # 没登录连不上库时第二格带原因（tests/test_format_convert_boxes_offscreen.py 锁那一半）
    assert page._order_files("any") == ([], "")       # noqa: SLF001 - 没锁定单号
    page.context_provider = lambda: _ctx(oid)
    # 2026-09-16 起「从这一单的文件里选」**列这一单名下的全部文件**（用户「不要让后缀影响功能」）：
    # 那张列表来自 files 表，真库里绝大多数文件本机没有实体，按后缀筛只会把认得出来的挡在外面；
    # 到底能不能转，由文件落进框、拿得到本体那一刻的 sniff 说了算。
    rows, why = page._order_files("any")               # noqa: SLF001
    assert why == ""
    assert sorted(r["name"] for r in rows) == ["加工图.dxf", "扫描料单.pdf", "料单.xlsx", "料单拍照.jpg"]
    # 'scan' 也列全部（原先只给读图纠错用的 'drawing' 筛子 2026-09-28 随那一页删掉）
    rows, why = page._order_files("scan")              # noqa: SLF001
    assert why == "" and len(rows) == 4


def _order_other(db_path: str) -> int:
    from bll.store import db as db_mod

    conn = db_mod.connect(db_path)
    cur = conn.execute("INSERT INTO orders(order_no, customer) VALUES('JX-8','别家')")
    oid = int(cur.lastrowid)
    conn.commit()
    conn.close()
    return oid


def test_open_path_routes_by_suffix(monkeypatch, tmp_path) -> None:
    """2026-09-16 起 xlsx 走代码解析进识别表（此前这里锁的是「去接单页导入，不用识别」）；
    文件不存在要如实说找不到，不编内容。"""
    page, _db = _page(monkeypatch, tmp_path)
    said = page.open_path(str(tmp_path / "料单.xlsx"))
    assert "找不到" in said and page._hint.text() == said  # noqa: SLF001


# ---------------------------------------------------------------- 料单：存为本单料单

def _scan_table(source: str):
    from bll.parsers.scan_table import ScanCell, ScanRow, ScanTable

    def row(i, selected, issues, **cells):
        return ScanRow(index=i, cells={k: ScanCell(key=k, raw=v) for k, v in cells.items()},
                       issues=issues, selected=selected)

    return ScanTable(source_path=source, rows=[
        row(0, True, [], glass_no="BL-01", product_config="6+12A+6", width_mm="1,200",
            height_mm="800", qty="3", total_area_m2="2.88", remark="手写"),
        row(1, False, ["宽没读出来"], glass_no="BL-02", height_mm="700", qty="1"),
    ])


def test_scan_to_material_list_keeps_blanks_blank() -> None:
    from bll.formats.to_order import scan_to_material_list

    ml, skipped = scan_to_material_list(_scan_table("x.jpg"))
    assert skipped == 1 and len(ml.sheets) == 1
    line = ml.sheets[0].lines[0]
    assert line.width_mm == 1200.0 and line.qty == 3 and line.piece_area_m2 is None
    assert line.glass_no == "BL-01" and line.seq == 1


def test_opening_a_scan_with_a_draft_loads_the_review_table(monkeypatch, tmp_path) -> None:
    """导入时识别过、存了草稿的扫描件：这一页打开它就把草稿摆进逐格核对表（2026-11-21 用户「识别后逐格核对再入库」）。"""
    from PIL import Image

    from bll.formats import scan_draft
    from bll.store import db as db_mod

    page, db_path = _page(monkeypatch, tmp_path)
    table = _scan_table("D:/x/扫描料单.pdf")
    table.note = "料单 2 行（第 1 页），其中 1 行自检有疑问"
    conn = db_mod.connect(db_path)
    try:
        scan_draft.save(conn, 7, table)
    finally:
        conn.close()

    pdf = tmp_path / "扫描料单.pdf"
    Image.new("RGB", (1200, 1600), "white").save(pdf, "PDF")
    said = page.open_path(str(pdf), "扫描料单.pdf", 7)
    got = page._table_data                                     # noqa: SLF001
    assert got is not None and len(got.detail_rows) == 2
    assert got.rows[0].get("glass_no") == "BL-01" and got.rows[1].issues == ["宽没读出来"]
    assert page._reviewed_for == ""                            # noqa: SLF001 - 还没核对过：存之前照旧弹核对窗
    assert "料单 2 行" in said and "其中 1 行自检有疑问" in said


def test_saving_the_reviewed_draft_clears_it(monkeypatch, tmp_path) -> None:
    """核对完「存为本单料单」之后，那份识别草稿清掉（2026-11-21）。"""
    from bll.formats import scan_draft
    from bll.store import db as db_mod

    page, db_path = _page(monkeypatch, tmp_path)
    oid = _order(db_path)
    conn = db_mod.connect(db_path)
    try:
        scan_draft.save(conn, 7, _scan_table("x.jpg"), order_id=oid)
    finally:
        conn.close()

    page.context_provider = lambda: _ctx(oid)
    page._table_data = _scan_table("x.jpg")                    # noqa: SLF001
    page._source_path = "x.jpg"                                # noqa: SLF001
    page._source_file_id = 7                                   # noqa: SLF001
    page._reviewed_for = "x.jpg"                               # noqa: SLF001 - 替人记成核对过（离屏不 exec 核对窗）
    said = page._save_to_order()                               # noqa: SLF001
    assert "已存为订单号「JX-9」的料单" in said and "1 行" in said

    conn = db_mod.connect(db_path)
    try:
        assert scan_draft.load(conn, 7) is None
    finally:
        conn.close()


def test_save_to_order_refuses_without_current_order(monkeypatch, tmp_path) -> None:
    page, _db = _page(monkeypatch, tmp_path)
    page._table_data = _scan_table("x.jpg")  # noqa: SLF001
    said = page._save_to_order()             # noqa: SLF001
    # 没锁定就不存（这里不会替人编一个归属），只说原因与结果（2026-09-28 铁律 12）
    assert "没有当前单" in said and "没有存" in said and "合同号" not in said, said
    assert page._hint.text() == said         # noqa: SLF001


def test_save_to_order_lands_in_order_folder_and_db(monkeypatch, tmp_path) -> None:
    from bll.store import db as db_mod

    page, db_path = _page(monkeypatch, tmp_path)
    oid = _order(db_path)
    photo = tmp_path / "手写料单.jpg"
    photo.write_bytes(b"\xff\xd8\xff\xe0 fake")
    conn = db_mod.connect(db_path)
    conn.execute("INSERT INTO files(kind, doc_kind, src_path, sha256) VALUES('image','handwritten',?,'abcdefgh')",
                 (str(photo),))
    conn.commit()
    conn.close()

    page.context_provider = lambda: _ctx(oid)
    page._table_data = _scan_table(str(photo))  # noqa: SLF001
    page._source_path = str(photo)              # noqa: SLF001
    # P9（2026-09-25）起「存为本单料单」也先过逐格核对窗；这条验的是「核对过之后存得进去」，
    # 所以替人把这一份记成核对过（不记的话这里会真 exec 核对窗、离屏测试卡死）
    page._reviewed_for = str(photo)             # noqa: SLF001
    said = page._save_to_order()                # noqa: SLF001
    assert "已存为订单号「JX-9」的料单" in said and "1 行" in said and "1 行没勾选" in said

    # 2026-09-15 起产物写进导出目录、登记上云，不再落 archive/<客户>/<项目>/<单号>/（本机备份目录去掉）
    written = list((tmp_path / "exports").glob("料单_*_核对后_*.xlsx"))
    assert len(written) == 1
    assert not (tmp_path / "archive").exists()

    conn = db_mod.connect(db_path)
    try:
        lines = [dict(r) for r in conn.execute("SELECT * FROM material_lines")]
        assert len(lines) == 1 and lines[0]["glass_no"] == "BL-01" and lines[0]["width_mm"] == 1200
        f = conn.execute("SELECT doc_kind, order_id, archive_path FROM files WHERE src_path = ?",
                         (str(written[0]),)).fetchone()
        assert f["doc_kind"] == "material_list" and int(f["order_id"]) == oid
        src = conn.execute("SELECT review_status, order_id FROM files WHERE src_path = ?",
                           (str(photo),)).fetchone()
        assert src["review_status"] == "done" and int(src["order_id"]) == oid
        n_log = conn.execute("SELECT COUNT(*) FROM change_log WHERE order_id = ?", (oid,)).fetchone()[0]
        assert n_log >= 1
    finally:
        conn.close()


# ------------------------------- 接单页「导出订单/合同」跳过来就把挑文件端出来（2026-09-20）

def test_arriving_from_the_intake_page_opens_the_order_file_picker(monkeypatch, tmp_path) -> None:
    """用户 2026-09-20：「点击就会跳转到格式页并且自动打开『从这一单的文件里选』功能」。

    离屏这里 `_exec_dialogs=False`，所以不真 exec——验的是说对话、
    **并且真的排了那个弹窗**（排没排用一个假的 `_choose_order_file` 记下来）。
    （2026-09-28 起页面只有一页，「落回料单转换页签」那半条没有了。）
    """
    page, db_path = _page(monkeypatch, tmp_path)
    page._exec_dialogs = False                              # noqa: SLF001
    oid = _order_other(db_path)
    page.context_provider = lambda: _ctx(oid)

    called: list[str] = []
    monkeypatch.setattr(page, "_choose_order_file", lambda which: called.append(which))
    said = page.apply_params({"focus": "pick_order_file"})

    assert "JX-9" in said and "导出 Excel 的格式" in said
    assert called == [], "_exec_dialogs=False 时不该真去弹"

    # 真会弹的那一路：排进事件循环下一轮（不能当场 exec，那会把导航卡在半路）
    page._exec_dialogs = True                               # noqa: SLF001
    page.apply_params({"focus": "pick_order_file"})
    assert called == [], "应当是 singleShot 排队，不是当场调用"
    _app.processEvents()
    assert called == ["any"]


def test_arriving_without_a_locked_order_says_how_to_lock_one(monkeypatch, tmp_path) -> None:
    """没锁定单时**不许假装列过**：说清回资源页（原接单页）怎么锁，且一个弹窗都不排。"""
    page, _db = _page(monkeypatch, tmp_path)
    page._exec_dialogs = True                               # noqa: SLF001
    called: list[str] = []
    monkeypatch.setattr(page, "_choose_order_file", lambda which: called.append(which))

    said = page.apply_params({"focus": "pick_order_file"})
    _app.processEvents()
    assert called == []
    assert "订单号" in said and "资源页" in said and "合同号" not in said
    assert "正在列" not in said
