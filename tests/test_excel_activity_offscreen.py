"""Excel 编辑页对「网页伪装的假 xls」的处理（activity/excel_activity，2026-09-07）。

用户「xls 转 xlsx / 无法识别 xls」:ERP 导出的 HTML 表格改名 .xls,inspect_book 打不开,
但页面应当认出来、给出「转成 xlsx」按钮,点了转成真 xlsx 再打开。

2026-10-12 人性化改动第 5 条（在应用里能改）那几件也锁在这里：回传后路径跟上 (a)、切表取消不写错表 (b)、
数字按数字写 (c)、转成 xlsx 登记成库里新的一份 (d)、粘贴、资源页拖来的卡片、问 AI 发文件编号、公式格的缓存值。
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

_HTML_XLS = ('<html><head><meta http-equiv="Content-Type" content="text/html; charset=utf-8">'
             '</head><body><table><tr><td>玻璃编号</td><td>数量</td></tr>'
             '<tr><td>甲-01</td><td>5</td></tr></table></body></html>')


def _page():
    from activity.excel_activity import ExcelActivity

    page = ExcelActivity()
    page._exec_dialogs = False        # noqa: SLF001
    return page


def test_opening_html_fake_xls_offers_conversion(tmp_path):
    page = _page()
    f = tmp_path / "ERP导出.xls"
    f.write_text(_HTML_XLS, encoding="utf-8")
    page.open_path(str(f))
    # 离屏无可见祖先,用 isHidden() 判显隐（isVisible() 恒 False）
    assert not page._convert_btn.isHidden()                 # noqa: SLF001 - 给出转换按钮
    assert page._path == str(f)                             # noqa: SLF001 - 记住路径,按钮才转得了
    assert "网页表格" in page._hint.text()                   # noqa: SLF001


def test_converting_html_fake_xls_opens_a_real_xlsx(tmp_path, monkeypatch):
    from bll import exports as exports_mod

    monkeypatch.setattr(exports_mod, "export_root", lambda: tmp_path)
    page = _page()
    f = tmp_path / "ERP导出.xls"
    f.write_text(_HTML_XLS, encoding="utf-8")
    page.open_path(str(f))
    said = page._convert_to_xlsx()                          # noqa: SLF001
    assert "网页表格" in said
    assert page._path.endswith(".xlsx") and page._editable  # noqa: SLF001 - 现在改的是真 xlsx
    assert page._table.item(0, 0).text() == "玻璃编号"       # noqa: SLF001 - 内容进了表格


def test_unsaved_edits_are_not_dropped_without_asking(tmp_path):
    """有未保存的改动时换文件要先问（ConfirmDialog，2026-09-28 换掉 QMessageBox）；
    没人点「不保存，继续」就不换走——改动还在、路径还是原来那份。正文只剩问题 + 不可逆那半句。"""
    from openpyxl import Workbook

    from ui.widgets.confirm_dialog import ConfirmDialog

    page = _page()
    a, b = tmp_path / "甲.xlsx", tmp_path / "乙.xlsx"
    for f in (a, b):
        wb = Workbook(); wb.active["A1"] = "编号"; wb.save(str(f))
    page.open_path(str(a))
    before = page._path                                       # noqa: SLF001
    page._dirty = {(1, 1): "改过"}                           # noqa: SLF001
    page.open_path(str(b))
    dlg = page._last_confirm                                  # noqa: SLF001
    assert isinstance(dlg, ConfirmDialog)
    assert ps.body_text(dlg) == "不保存这 1 处改动就换走？"       # 2026-10-15 只留问题
    assert page._path == before and page._dirty               # noqa: SLF001 - 没人确认就不丢


def test_real_xlsx_opens_normally_without_convert_button(tmp_path):
    from openpyxl import Workbook

    page = _page()
    f = tmp_path / "正常.xlsx"
    wb = Workbook(); wb.active["A1"] = "编号"; wb.save(str(f))
    page.open_path(str(f))
    assert page._convert_btn.isHidden()                     # noqa: SLF001 - 真 xlsx 不需要转换按钮
    assert page._editable                                   # noqa: SLF001


# ---------------------------------------------------------------- 2026-10-12 人性化改动第 5 条：在应用里能改

def _two_sheet_book(path: Path) -> Path:
    from openpyxl import Workbook

    wb = Workbook()
    a = wb.active
    a.title = "甲"
    a["A1"] = "编号"
    a["B1"] = 1200
    b = wb.create_sheet("乙")
    b["A1"] = "乙表"
    wb.save(str(path))
    return path


def test_a_cancelled_sheet_switch_puts_the_combo_back_and_saves_into_the_old_sheet(tmp_path):
    """(b) 切表取消之后下拉要放回老表，`_save` 只写老表——原先改动会写进新选中的那张。"""
    from openpyxl import load_workbook

    page = _page()
    f = _two_sheet_book(tmp_path / "两表.xlsx")
    page.open_path(str(f))
    page._table.item(0, 1).setText("1300")                    # noqa: SLF001
    page._sheet_box.setCurrentIndex(1)                        # noqa: SLF001 - 人切到「乙」
    assert page._last_confirm is not None                     # noqa: SLF001 - 问了
    assert page._sheet_box.currentText() == "甲" and page._sheet == "甲"   # noqa: SLF001 - 取消：下拉放回
    assert page._table.item(0, 1).text() == "1300"            # noqa: SLF001 - 改动还在
    page._save()                                              # noqa: SLF001
    wb = load_workbook(str(f))
    assert wb["甲"]["B1"].value == 1300 and wb["乙"]["B1"].value is None


def test_numbers_are_written_as_numbers_but_codes_formulas_and_blanks_stay_what_they_are(tmp_path):
    """(c) "1300" → 1300、"007" → "007"（前导零是编号）、"=A1*2" 仍是公式、空串写空格。"""
    from openpyxl import Workbook, load_workbook

    page = _page()
    f = tmp_path / "值.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "料单"
    for col, v in zip("ABCD", ("a", "b", "c", "d")):
        ws[f"{col}1"] = v
    wb.save(str(f))
    page.open_path(str(f))
    t = page._table                                           # noqa: SLF001
    t.item(0, 0).setText("1300")
    t.item(0, 1).setText("007")
    t.item(0, 2).setText("=A1*2")
    t.item(0, 3).setText("")
    page._save()                                              # noqa: SLF001
    ws = load_workbook(str(f))["料单"]
    assert ws["A1"].value == 1300 and isinstance(ws["A1"].value, int)
    assert ws["B1"].value == "007"
    assert ws["C1"].value == "=A1*2"
    assert ws["D1"].value is None
    assert "已保存 4 处改动" in page._hint.text()               # noqa: SLF001


def test_resync_moves_the_edited_path_along(tmp_path, monkeypatch):
    """(a) 回传成功后缓存文件被搬到新键，`on_moved` 把新路径交回来——第二次保存不再「找不到文件」。"""
    from openpyxl import Workbook

    from bll.store import blobs

    page = _page()
    f = tmp_path / "缓存里的.xlsx"
    wb = Workbook(); wb.active["A1"] = 1; wb.save(str(f))
    page.open_path(str(f), 7)
    moved = tmp_path / "新键.xlsx"
    f.replace(moved)

    def fake_resync(conn, fid, *, local_path="", on_moved=None, **kw):
        assert fid == 7 and local_path == str(f)
        on_moved(str(moved))
        return True, "已把本机改过的 缓存里的.xlsx 回传云端。"

    monkeypatch.setattr(blobs, "resync_if_changed", fake_resync)
    said = page._resync_to_cloud()                            # noqa: SLF001
    assert "回传云端" in said and page._path == str(moved)     # noqa: SLF001


def test_real_resync_calls_on_moved_after_renaming_the_cache(tmp_path, monkeypatch):
    """`blobs.resync_if_changed` 真搬文件那一下之后调 `on_moved(新路径)`（假云端：只记 put）。"""
    import time

    from bll.store import blobs, db, oss

    class _Cfg:
        key_prefix = "erpf/blobs"
        bucket = "b"

    class _Client:
        cfg = _Cfg()

        def object_exists(self, key):
            return False

        def put_object(self, key, data):
            return None

    conn = db.connect(str(tmp_path / "e.db"))
    try:
        old_key = "erpf/blobs/aa/aaaa.xlsx"
        cache = blobs.cache_path_for(_Cfg(), old_key)
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(b"old content")
        fid = conn.execute("INSERT INTO files(sha256, src_path, doc_kind, oss_key, mtime, size_bytes)"
                           " VALUES(?,?,?,?,?,?)", ("aaaa", str(cache), "material_list", old_key,
                                                    time.time() - 100, 11)).lastrowid
        conn.commit()
        cache.write_bytes(b"new content")
        monkeypatch.setattr(oss, "blob_key", lambda prefix, sha, suffix: f"{prefix}/{sha[:2]}/{sha}{suffix}")
        got: list = []
        changed, note = blobs.resync_if_changed(conn, fid, client=_Client(), local_path=str(cache),
                                                on_moved=got.append)
    finally:
        conn.close()
    assert changed, note
    assert got and Path(got[0]).is_file() and Path(got[0]).read_bytes() == b"new content"
    assert got[0] != str(cache) and not cache.exists()


def test_paste_fills_from_the_current_cell_and_truncates_at_the_edge(tmp_path):
    from openpyxl import Workbook

    page = _page()
    f = tmp_path / "粘.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "料单"
    ws["A1"] = "编号"; ws["B1"] = "宽"; ws["C1"] = "高"
    ws["A2"] = "x"; ws["A3"] = "y"
    wb.save(str(f))
    page.open_path(str(f))
    t = page._table                                           # noqa: SLF001
    t.setCurrentCell(1, 1)
    said = page._paste_text("1200\t2400\t多出来的\n1300\t2500\n1400\t2600\n")   # noqa: SLF001
    assert said == "已粘贴 2 行 2 列。"                       # 第三行越界、第三列越界都截掉
    assert t.item(1, 1).text() == "1200" and t.item(1, 2).text() == "2400"
    assert t.item(2, 1).text() == "1300" and t.item(2, 2).text() == "2500"
    assert (2, 2) in page._dirty and (3, 3) in page._dirty    # noqa: SLF001 - 行列从 1 起
    assert page._paste_text("") == "剪贴板里没有文字，没有粘贴。"   # noqa: SLF001


def test_a_library_card_dropped_on_the_page_is_fetched_and_opened(tmp_path, monkeypatch):
    from openpyxl import Workbook

    from bll.store import blobs

    page = _page()
    f = tmp_path / "云端的.xlsx"
    wb = Workbook(); wb.active["A1"] = "编号"; wb.save(str(f))
    seen = []
    monkeypatch.setattr(blobs, "materialize",
                        lambda conn, row, **kw: (seen.append(dict(row)) or str(f), "已从云端取回"))
    said = page.on_library_files_dropped([{"id": 42, "name": "云端的.xlsx"}, {"id": 43, "name": "另一份.xlsx"}])
    assert seen and seen[0]["id"] == 42
    assert page._file_id == 42 and page._path == str(f)       # noqa: SLF001
    assert "已打开 云端的.xlsx" in said and "其余 1 份没有开" in said
    assert "没有打开" in page.on_library_files_dropped([{"name": "没编号"}])


def test_convert_to_xlsx_registers_the_copy_under_the_original_order(tmp_path, monkeypatch):
    """(d) 「转成 xlsx」出的那份登记成库里新的一份（原件那一行的 order_id / 客户跟过去），再按 file_id 打开。"""
    from PySide6.QtWidgets import QPushButton

    from bll import exports as exports_mod
    from bll.sources import importer
    from bll.store import db

    monkeypatch.setattr(exports_mod, "export_root", lambda: tmp_path)
    real_connect = db.connect
    monkeypatch.setattr(db, "connect", lambda *a, **k: real_connect(str(tmp_path / "e.db")))
    conn = real_connect(str(tmp_path / "e.db"))
    try:
        conn.execute("INSERT INTO orders(order_no, customer) VALUES('HT-9','冠鲁')")
        oid = conn.execute("SELECT id FROM orders").fetchone()[0]
        fid = conn.execute("INSERT INTO files(sha256, src_path, doc_kind, order_id, customer) VALUES(?,?,?,?,?)",
                           ("x", str(tmp_path / "ERP导出.xls"), "material_list", oid, "冠鲁")).lastrowid
        conn.commit()
    finally:
        conn.close()
    calls = []

    def fake_import(c, p, **kw):
        calls.append((str(p), kw))
        return importer.ImportResult(True, 99, "已登记档案", cloud_note="还没上云：云存储没配。")

    monkeypatch.setattr(importer, "import_file", fake_import)
    monkeypatch.setattr("bll.files_open.local_path_for", lambda f: (calls[0][0], ""))
    page = _page()
    f = tmp_path / "ERP导出.xls"
    f.write_text(_HTML_XLS, encoding="utf-8")
    page.open_path(str(f), fid)
    said = page._convert_to_xlsx()                            # noqa: SLF001
    assert calls and calls[0][0].endswith(".xlsx")
    assert calls[0][1] == {"parse": False, "order_id": oid, "customer": "冠鲁"}
    assert page._file_id == 99 and page._path.endswith(".xlsx") and page._editable   # noqa: SLF001
    assert "网页表格" in said and "登记成库里新的一份" in said and "还没上云" in said
    assert "转成可编辑副本" not in [b.text() for b in page.findChildren(QPushButton)]


def test_convert_to_xlsx_without_the_database_still_opens_the_copy_and_says_so(tmp_path, monkeypatch):
    from bll import exports as exports_mod
    from bll.store import db

    monkeypatch.setattr(exports_mod, "export_root", lambda: tmp_path)

    def down(*a, **k):
        raise OSError("还没登录公司账号，公司云库连不上")

    monkeypatch.setattr(db, "connect", down)
    page = _page()
    f = tmp_path / "ERP导出.xls"
    f.write_text(_HTML_XLS, encoding="utf-8")
    page.open_path(str(f))
    said = page._convert_to_xlsx()                            # noqa: SLF001
    assert page._path.endswith(".xlsx") and page._editable and page._file_id is None   # noqa: SLF001
    assert "没有登记进库：还没登录公司账号" in said


def test_asking_the_ai_sends_the_file_id_not_a_path(tmp_path):
    from openpyxl import Workbook

    page = _page()
    f = tmp_path / "表.xlsx"
    wb = Workbook(); wb.active["A1"] = 1; wb.save(str(f))
    got = []
    page.ask_ai.connect(got.append)
    page.open_path(str(f), 37)
    page._ask_ai_edit()                                       # noqa: SLF001
    assert got == ["帮我改这份表（文件编号 37，表.xlsx）："]
    assert str(f) not in got[0]


def test_formula_cells_show_the_cached_value_in_a_data_tooltip(tmp_path):
    """公式格悬停给 Excel 存过的缓存值（有才给，没有不编）。"""
    import re
    import shutil
    import zipfile

    from openpyxl import Workbook

    from tests.probes_shell import is_data_item

    page = _page()
    f = tmp_path / "公式.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "料单"
    ws["A1"] = 2
    ws["B1"] = "=A1*3"
    wb.save(str(f))
    page.open_path(str(f))
    item = page._table.item(0, 1)                             # noqa: SLF001
    assert item.text() == "=A1*3"
    assert item.toolTip() == "" and not is_data_item(item), "openpyxl 写的文件没有缓存值，不许编一个"
    # 把缓存值补进去（像 Excel 存过那样）：改 sheet1.xml 的那一格
    out = tmp_path / "有缓存.xlsx"
    with zipfile.ZipFile(str(f)) as src, zipfile.ZipFile(str(out), "w", compression=zipfile.ZIP_DEFLATED) as z:
        for name in src.namelist():
            data = src.read(name)
            if name == "xl/worksheets/sheet1.xml":
                text = data.decode("utf-8")
                text = re.sub(r"<f>A1\*3</f><v>\s*</v>", "<f>A1*3</f><v>6</v>", text)
                text = text.replace("<f>A1*3</f></c>", "<f>A1*3</f><v>6</v></c>")
                data = text.encode("utf-8")
            z.writestr(name, data)
    shutil.copy(out, f)
    page.open_path(str(f))
    item = page._table.item(0, 1)                             # noqa: SLF001
    assert item.toolTip() == "算出来的值：6" and is_data_item(item)
