"""接单页 2026-09-07 十条改造的离屏闭环：单据号 B 列、四页签、概况、更改记录、改单据类型、
拖入上传、打开所在订单文件夹、本地改动回传云端。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QMimeData, QPoint, QPointF, QUrl, Qt  # noqa: E402
from PySide6.QtGui import QDropEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from tests.probes_pages import select_order  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _use_temp_db(monkeypatch, tmp_path):
    from bll.store import db as db_mod

    db_path = str(tmp_path / "rework.db")
    db_mod.connect(db_path).close()
    real_connect = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real_connect(db_path))
    # 归档目录落到临时盘（三层 客户/项目/单号）
    import bll.sources.importer as imp

    monkeypatch.setattr(imp, "_archive_root", lambda: tmp_path / "archive")
    return db_path


def _page(monkeypatch, tmp_path):
    _use_temp_db(monkeypatch, tmp_path)
    from bll.sources.store import upsert_customer
    from bll.store import db as db_mod

    conn = db_mod.connect(str(tmp_path / "rework.db"))
    upsert_customer(conn, "山东冠鲁玻璃")
    conn.execute("INSERT INTO orders(contract_no, customer, project_name, source, order_date)"
                 " VALUES('LS260907001','山东冠鲁玻璃','歇甲庄','erpf','2026-09-07')")
    conn.commit()
    conn.close()
    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    page._exec_dialogs = False  # noqa: SLF001
    page._confirm_dialogs = False  # noqa: SLF001
    page.refresh()
    return page


def _col(table, header: str) -> int:
    for c in range(table.columnCount()):
        if table.horizontalHeaderItem(c).text() == header:
            return c
    raise AssertionError(header)


def test_doc_no_is_column_b_and_flows_to_summary_and_log(monkeypatch, tmp_path):
    page = _page(monkeypatch, tmp_path)
    t = page._orders_table  # noqa: SLF001
    assert t.horizontalHeaderItem(0).text() == "合同号" and t.horizontalHeaderItem(1).text() == "单据号"
    assert select_order(page, "LS260907001")
    said = page.set_doc_no("s20260907-01")
    assert "S20260907-01" in said
    assert t.item(0, 1).text() == "S20260907-01" and t.item(0, 0).text() == "LS260907001"
    assert "单据号：S20260907-01" in page._summary.text()  # noqa: SLF001
    assert page._log_table.rowCount() >= 1  # noqa: SLF001
    assert "填单据号" in page._log_table.item(0, 2).text()  # noqa: SLF001
    assert "S 打头" in page.set_doc_no("JX1")


def test_four_tabs_summary_and_log_scopes(monkeypatch, tmp_path):
    """四块（2026-09-24 改版后：订单文件夹列表 + 文件夹里三个页签）；没锁定单时概况讲范围，
    「当前范围」视图里强制讲范围。"""
    page = _page(monkeypatch, tmp_path)
    assert page.section_titles() == ["订单文件夹", "文件", "订单概况", "更改记录", "AI收件箱", "已制合同"]
    assert "当前范围的概况" in page._summary_title.text() or "概况" in page._summary_title.text()  # noqa: SLF001
    assert "订单：1 个" in page._summary.text()  # noqa: SLF001
    page.enter_scope_view()
    page.show_section("summary")
    assert page.current_section() == "summary" and page.folder_key() == "scope"
    assert "订单：1 个" in page._summary.text()  # noqa: SLF001
    page.leave_folder()
    select_order(page, "LS260907001")
    assert "当前单「LS260907001」" in page._summary_title.text()  # noqa: SLF001
    assert "下单日期：2026-09-07" in page._summary.text()  # noqa: SLF001
    assert "还没有变动记录" in page._log_note.text() or "变动" in page._log_note.text()  # noqa: SLF001


def test_change_doc_kind_via_page(monkeypatch, tmp_path):
    page = _page(monkeypatch, tmp_path)
    select_order(page, "LS260907001")
    f = tmp_path / "东西.xlsx"
    f.write_bytes(b"PK\x03\x04junk")
    page.import_paths([str(f)])
    rows = list(page._files)  # noqa: SLF001
    assert rows
    said = page._change_doc_kind(rows, kind="drawing")  # noqa: SLF001
    assert "图纸" in said
    kind_col = _col(page._files_table, "单据类型")  # noqa: SLF001
    assert page._files_table.item(0, kind_col).text() == "图纸"  # noqa: SLF001
    assert any("改单据类型" in page._log_table.item(r, 2).text()  # noqa: SLF001
               for r in range(page._log_table.rowCount()))  # noqa: SLF001
    assert "没有指定" in page._change_doc_kind(rows)  # noqa: SLF001 - 离屏不弹框


def test_base_sheet_is_one_of_the_doc_kinds(monkeypatch, tmp_path):
    """2026-09-11 用户第 4 条：「底单」要在「单据类型」的可选项里。"""
    from bll.sources.scanner import classify_doc_kind
    from bll.store.customer_overview import DOC_KIND_ZH
    from activity.orders_activity import _EDITABLE_DOC_KINDS

    assert DOC_KIND_ZH["base_sheet"] == "底单"
    assert "base_sheet" in _EDITABLE_DOC_KINDS
    # 插件 erp-assistant 直接写进共库的那两个类型码也得有中文（铁律 6）：
    # 没有映射时「单据类型」那一列会原样显示英文 customer_source / other
    assert DOC_KIND_ZH["customer_source"] and DOC_KIND_ZH["other"]
    assert not any(k.isascii() and v.isascii() for k, v in DOC_KIND_ZH.items() if v)
    # 文件名里写着「底单」的自动就归这一类（关键词表在 config/sources.yaml，铁律 4）
    assert classify_doc_kind("2026-09-01 冠鲁底单.pdf") == "base_sheet"

    page = _page(monkeypatch, tmp_path)
    select_order(page, "LS260907001")
    f = tmp_path / "某某底单.xlsx"
    f.write_bytes(b"PKjunk")
    page.import_paths([str(f)])
    rows = list(page._files)  # noqa: SLF001
    assert rows
    said = page._change_doc_kind(rows, kind="base_sheet")  # noqa: SLF001
    assert "底单" in said
    kind_col = _col(page._files_table, "单据类型")  # noqa: SLF001
    assert page._files_table.item(0, kind_col).text() == "底单"  # noqa: SLF001


def test_drop_files_imports_them(monkeypatch, tmp_path):
    page = _page(monkeypatch, tmp_path)
    select_order(page, "LS260907001")
    f = tmp_path / "拖进来的图.dxf"
    f.write_text("0\nEOF\n", encoding="utf-8")
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(f))])
    ev = QDropEvent(QPointF(10, 10), Qt.DropAction.CopyAction, mime,
                    Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    page.dropEvent(ev)
    assert page.acceptDrops()
    assert any(r["file_name"] == "拖进来的图.dxf" for r in page._files)  # noqa: SLF001
    # 2026-09-24：拖进来 = 进当前单的文件夹、停在「文件」页签，刚导进来的就在眼前
    assert page.current_section() == "files"
    assert page.folder_key() == page._order_index["LS260907001"]  # noqa: SLF001


def test_local_edit_is_synced_back_on_refresh(monkeypatch, tmp_path):
    """打开过的文件本地改了 → 刷新时回传云端（云端用 MockTransport 假装）。"""
    import bll.store.blobs as blobs
    import bll.store.oss as oss_mod
    import httpx

    store: dict[str, bytes] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        key = request.url.path.lstrip("/")
        if request.method == "PUT":
            store[key] = request.content
            return httpx.Response(200)
        if request.method == "HEAD":
            return httpx.Response(200 if key in store else 404)
        return httpx.Response(404)

    cfg = oss_mod.OssConfig(endpoint="oss-cn-beijing.aliyuncs.com", bucket="b",
                            access_key_id="LTAIx", access_key_secret="s")
    client = oss_mod.OssClient(cfg, transport=httpx.MockTransport(handler))
    monkeypatch.setattr(oss_mod, "load_client", lambda transport=None: client)

    page = _page(monkeypatch, tmp_path)
    select_order(page, "LS260907001")
    f = tmp_path / "料单.xls"
    f.write_bytes(b"v1")
    page.import_paths([str(f)])
    row = page._files[0]  # noqa: SLF001
    fid = int(row["id"])
    assert len(store) == 1                                   # 导入即上云
    # 假装用本地程序打开、并改了**打开的那一份**。
    # 2026-09-12 取件改成云端为真之后，点「打开」交给系统程序的是本机缓存里那份
    # （`cache/blobs/<键>`），不再是归档副本——所以这里要改的也是它。
    # 用 open_file 收到的路径当作「人打开的那份」，不去猜内部是哪条路。
    opened: list[str] = []
    monkeypatch.setattr("bll.files_open.open_file",
                        lambda p: (opened.append(str(p)), (True, "ok"))[1])
    page._open_file_row(row)  # noqa: SLF001
    assert opened, "点了打开却没有把任何路径交给系统程序"
    edited = Path(opened[0])
    edited.write_bytes(b"v2 changed")
    os.utime(edited, (edited.stat().st_atime + 5, edited.stat().st_mtime + 5))
    page.refresh()
    assert len(store) == 2                                   # 新内容上去了
    from bll.store import changelog, db as db_mod

    conn = db_mod.connect()
    try:
        assert any(r["action"] == "sync_cloud" for r in changelog.list_changes(conn))
        new_sha = conn.execute("SELECT sha256 FROM files WHERE id = ?", (fid,)).fetchone()["sha256"]
        assert new_sha == blobs.content_sha256(edited)
    finally:
        conn.close()
    assert "回传" in page._hint.text()  # noqa: SLF001
    # 再刷新：没改动，不再传
    page.refresh()
    assert len(store) == 2
    assert "云端已是最新" in page.sync_files_to_cloud()


def test_doc_no_in_order_box_locks_order_and_opens_whole_folder(monkeypatch, tmp_path):
    """单据号与单号一一对应、对应整个文件夹（用户 2026-09-07）：单号框填单据号即锁定那一单；
    「打开订单文件夹」打开 客户/项目/单号 那一层。"""
    page = _page(monkeypatch, tmp_path)
    select_order(page, "LS260907001")
    page.set_doc_no("S2026-777")
    f = tmp_path / "料单.xls"
    f.write_bytes(b"x")
    page.import_paths([str(f)])                 # 让这一单的归档目录真的建出来
    assert select_order(page, "")                # 清掉
    assert page.current_order_id() is None

    assert select_order(page, "s2026-777")       # 小写 s 也认，且按单据号锁定
    assert page.current_order_no() == "LS260907001"
    assert page._del_order_btn.isEnabled()  # noqa: SLF001
    t = page._orders_table  # noqa: SLF001
    assert t.rowCount() == 1 and t.selectionModel().selectedRows()[0].row() == 0
    assert "S2026-777" in [page._order_completer.model().stringList()][0]  # noqa: SLF001 - 补全器里也有

    # 「打开订单文件夹」（本机归档目录）2026-09-15 删：用户「所有链接本地盘的接口全都弃用」。
    # 替它的是右键「看这一单的文件」→「文件」页签，列的是库里的（含只在云端的）
    assert not hasattr(page, "_open_order_folder_rows")
    assert not hasattr(page, "_open_order_folder_btn")
    from PySide6.QtWidgets import QMenu

    menu = QMenu()
    page._orders_menu_extra(menu, page._order_rows)       # noqa: SLF001
    texts = [a.text() for a in menu.actions()]
    assert "看这一单的文件" in texts and "打开订单文件夹" not in texts


def test_doc_no_lock_shows_summary_keyword_locks_clear_and_unbuilt_folder(monkeypatch, tmp_path):
    """审计补锁：按单据号锁定后概况页签跟随；没归过文件的单点打开文件夹如实说「还没建」；
    关键词命中订单即锁定；清空后 B 列空、概况「未提供」、更改记录多一条。"""
    page = _page(monkeypatch, tmp_path)
    select_order(page, "LS260907001")
    page.set_doc_no("S2026-888")
    select_order(page, "")
    assert select_order(page, "S2026-888")
    assert "当前单「LS260907001」" in page._summary_title.text()  # noqa: SLF001
    assert "单据号：S2026-888" in page._summary.text()  # noqa: SLF001

    select_order(page, "")
    said = page.on_enter({"keyword": "S2026-888"})
    # 关键词命中订单 = 打开它的文件夹（2026-09-28：看得见的跳转，不再悄悄锁定）
    assert "已打开合同号「LS260907001」的文件夹" in said and page.current_order_no() == "LS260907001"

    select_order(page, "LS260907001")
    n_log = page._log_table.rowCount()  # noqa: SLF001
    assert "已清掉" in page.set_doc_no("")
    assert page._orders_table.item(0, 1).text() == ""  # noqa: SLF001
    assert "单据号：未提供" in page._summary.text()  # noqa: SLF001
    assert page._log_table.rowCount() == n_log + 1  # noqa: SLF001
    # 右键「填单据号」入口：离屏不弹框；按那一行的 id 走，不把它锁成当前单（2026-09-28：右键不定当前单）
    select_order(page, "")
    assert "没有指定" in page._doc_no_for_rows(page._order_rows)  # noqa: SLF001
    assert page.current_order_id() is None
