"""格式页 2026-09-08 重做的离屏闭环（用户三条：料单也要 AI 识别 / 格式页操作逻辑 / 读图看得到图）。

- 顶部常显当前单，两个页签「料单转换 / 读图纠错」；
- 「从本单文件里选」只列当前单名下、这一页签认得的文件；
- 读图：图画进视图、本图图层表能点亮 / 显示关闭层 / 填含义进词典，摘要写出读到了什么；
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

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tests.test_dxf_geometry import make_dxf  # noqa: E402
from tests.test_orders_workbench_offscreen import _minimal_pdf  # noqa: E402

_app = QApplication.instance() or QApplication([])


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
    page.refresh()
    return page, db_path


def _order(db_path: str) -> int:
    from bll.store import db as db_mod

    conn = db_mod.connect(db_path)
    cur = conn.execute("INSERT INTO orders(contract_no, doc_no, customer, project_name)"
                       " VALUES('JX-9','S2609001','冠鲁','歇甲庄')")
    oid = int(cur.lastrowid)
    conn.commit()
    conn.close()
    return oid


def _ctx(oid: int) -> dict:
    return {"order_id": oid, "order_no": "JX-9", "doc_no": "S2609001",
            "customer": "冠鲁", "project": "歇甲庄"}


# ---------------------------------------------------------------- 结构与当前单

def test_two_tabs_and_context_line(monkeypatch, tmp_path) -> None:
    page, db_path = _page(monkeypatch, tmp_path)
    assert [page._tabs.tabText(i) for i in range(page._tabs.count())] == ["料单转换", "读图纠错"]  # noqa: SLF001
    assert "没有锁定" in page._ctx_label.text()  # noqa: SLF001

    oid = _order(db_path)
    page.context_provider = lambda: _ctx(oid)
    page.refresh()
    text = page._ctx_label.text()  # noqa: SLF001
    assert "冠鲁" in text and "JX-9" in text and "S2609001" in text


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
    # 「读图纠错」那边仍然只列图纸（那一页本来就只吃 DWG / DXF）
    rows, why = page._order_files("drawing")           # noqa: SLF001
    assert why == "" and [r["name"] for r in rows] == ["加工图.dxf"]


def _order_other(db_path: str) -> int:
    from bll.store import db as db_mod

    conn = db_mod.connect(db_path)
    cur = conn.execute("INSERT INTO orders(contract_no, customer) VALUES('JX-8','别家')")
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


# ---------------------------------------------------------------- 读图纠错

def test_drawing_is_shown_layers_listed_and_teachable(monkeypatch, tmp_path) -> None:
    from bll.readhints.library import list_hints
    from bll.store import db as db_mod

    page, db_path = _page(monkeypatch, tmp_path)
    dxf = make_dxf(tmp_path / "加工图.dxf")
    page.load_drawing(str(dxf))
    page.wait_workers()

    assert page._view.has_drawing()                                     # noqa: SLF001 - 看得到图
    names = [page._layer_rows[i]["pattern"] for i in range(len(page._layer_rows))]  # noqa: SLF001
    assert set(names) >= {"GLASS", "AUX", "OFF", "0"}
    assert "BLJG-201" in page._digest.text() and "没有 AI 参与" in page._digest.text()  # noqa: SLF001
    assert "待确认" in page._layer_note.text()                          # noqa: SLF001 - survey 记成 pending

    # 点一层 = 图上只亮这一层
    row = names.index("GLASS")
    page._layer_table.selectRow(row)                                     # noqa: SLF001
    assert page._view.highlighted() == {"GLASS"}                         # noqa: SLF001
    assert page._view.layer_opacity("AUX") < 0.2                         # noqa: SLF001
    page._show_all_layers()                                              # noqa: SLF001
    assert not page._view.highlighted()                                  # noqa: SLF001

    # 关闭层默认不画，勾上能看
    off_row = names.index("OFF")
    assert page._layer_table.item(off_row, 0).checkState() == Qt.CheckState.Unchecked  # noqa: SLF001
    page._layer_table.item(off_row, 0).setCheckState(Qt.CheckState.Checked)            # noqa: SLF001
    assert page._view.is_layer_visible("OFF")                            # noqa: SLF001

    # 在本图图层表里填含义 → 进词典
    page._layer_table.item(row, 3).setText("玻璃轮廓")                    # noqa: SLF001
    conn = db_mod.connect(db_path)
    try:
        hit = [h for h in list_hints(conn) if h["pattern"] == "GLASS"]
    finally:
        conn.close()
    assert hit and hit[0]["meaning"] == "玻璃轮廓"
    assert page._layer_rows[names.index("GLASS")]["meaning"] == "玻璃轮廓"  # noqa: SLF001


def test_readhints_focus_still_works(monkeypatch, tmp_path) -> None:
    page, _db = _page(monkeypatch, tmp_path)
    assert "读图纠错" in page.apply_params({"focus": "readhints"})
    assert page._tabs.currentIndex() == 1  # noqa: SLF001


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


def test_save_to_order_refuses_without_current_order(monkeypatch, tmp_path) -> None:
    page, _db = _page(monkeypatch, tmp_path)
    page._table_data = _scan_table("x.jpg")  # noqa: SLF001
    said = page._save_to_order()             # noqa: SLF001
    assert "还没有锁定合同号" in said and "不会替你编" in said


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
    assert "已存为合同号「JX-9」的料单" in said and "1 行" in said and "1 行没勾选" in said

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


# ---------------------------------------------------------------- 识别输入

def test_read_image_bytes_accepts_pdf_and_rejects_others(tmp_path) -> None:
    from bll.parsers.scan_material import read_image_bytes

    xlsx = tmp_path / "料单.xlsx"
    xlsx.write_bytes(b"PK\x03\x04 fake")
    _data, err = read_image_bytes(xlsx)
    assert "不是图片或扫描件" in err
    pdf = tmp_path / "扫描料单.pdf"
    _minimal_pdf(pdf)
    data, err = read_image_bytes(pdf)
    assert not err and data[:8] == b"\x89PNG\r\n\x1a\n"


# ------------------------------- 接单页「导出订单/合同」跳过来就把挑文件端出来（2026-09-20）

def test_arriving_from_the_intake_page_opens_the_order_file_picker(monkeypatch, tmp_path) -> None:
    """用户 2026-09-20：「点击就会跳转到格式页并且自动打开『从这一单的文件里选』功能」。

    离屏这里 `_exec_dialogs=False`，所以不真 exec——验的是落对页签、说对话、
    **并且真的排了那个弹窗**（排没排用一个假的 `_choose_order_file` 记下来）。
    """
    page, db_path = _page(monkeypatch, tmp_path)
    page._exec_dialogs = False                              # noqa: SLF001
    page._tabs.setCurrentIndex(1)                           # 先待在「读图纠错」上，看它切不切回来
    oid = _order_other(db_path)
    page.context_provider = lambda: _ctx(oid)

    called: list[str] = []
    monkeypatch.setattr(page, "_choose_order_file", lambda which: called.append(which))
    said = page.apply_params({"focus": "pick_order_file"})

    assert page._tabs.currentIndex() == 0                   # noqa: SLF001 - 回「料单转换」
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
    assert "合同号" in said and "资源页" in said
    assert "正在列" not in said
