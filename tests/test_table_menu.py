"""表格右键菜单（第 7 条）、核对链接文件（第 4 条）、规则中文名（第 9 条）、
用 CAD 打开（第 12 条）、导出目录可选（第 15 条）。

第 7 条原话：「需要在每一个功能界面做到右键某信息可以有选项打开其所属的文件，
右键还需要包括从列表中删除、全选、移动、问 ai 选项」。

两条不能破的口径：
- **查不到文件就置灰 + tooltip 写原因**，不给一个点了没反应的菜单项（铁律 3）。
  归一词典、话术库这类条目本来就不属于任何文件，要说清是「没有」不是「找不到」。
- **删除必须确认**，且只删库里的记录，不动磁盘上的原始文件。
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

from PySide6.QtWidgets import QApplication, QTableWidget  # noqa: E402

from bll.store import db, links, stores  # noqa: E402
from schemas.order import MaterialLine, MaterialList, MaterialSheet, TaskSheet  # noqa: E402
from ui.widgets.table_menu import RowMenu, install_row_menu  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def win():
    from activity.main_window import MainWindow

    w = MainWindow()
    w.resize(1440, 900)
    w.show()
    _app.processEvents()
    return w


# ---------------------------------------------------------------- 覆盖面

def test_every_table_has_a_row_menu(win) -> None:
    """九张表**每一张**都要有右键菜单——漏一张用户就会撞上一个死角。"""
    missing = []
    for key, page in win._pages.items():          # noqa: SLF001
        for table in page.findChildren(QTableWidget):
            if not any(isinstance(c, RowMenu) for c in table.children()):
                missing.append(f"{key}/{table.objectName() or '未命名表'}")
    assert not missing, f"这些表没有右键菜单：{missing}"


def test_tables_allow_multi_select(win) -> None:
    """「全选」和「移动」是一套批量操作，表必须支持多选整行。"""
    for page in win._pages.values():              # noqa: SLF001
        for table in page.findChildren(QTableWidget):
            if any(isinstance(c, RowMenu) for c in table.children()):
                assert table.selectionBehavior() == QTableWidget.SelectionBehavior.SelectRows
                assert table.selectionMode() == QTableWidget.SelectionMode.ExtendedSelection


def test_pages_forward_ask_ai_to_the_shell(win) -> None:
    """「问 AI」要真的能到对话输入框——页面 emit，壳层接。"""
    page = win._pages["orders"]                   # noqa: SLF001
    page.ask_ai.emit("这批任务单有什么问题？")
    _app.processEvents()
    assert "这批任务单有什么问题？" in win._chat._input.toPlainText()  # noqa: SLF001


# ---------------------------------------------------------------- 置灰与说清

@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "erpf.db"))
    yield c
    c.close()


def test_entries_without_a_file_say_why(conn) -> None:
    """归一词典、话术库这些条目**本来就不属于任何文件**，要说清是「没有」。"""
    for kind in ("normalize_dict", "kb_entry", "remark_template", "read_hint"):
        ref = links.resolve_file(conn, kind, {"id": 1})
        assert not ref.ok
        # 说的是「没有」而不是「找不到」——两种措辞都算
        assert ref.why_not and ("不属于" in ref.why_not or "不指向" in ref.why_not),             f"{kind} 的原因没说清：{ref.why_not}"


def test_row_without_primary_key_is_reported(conn) -> None:
    """行缓存里既没带主键、也没带实路径，就明说，不静默当成「这条没有文件」。

    2026-09-14 改了措辞：原先这句是「这一行没有带出主键，没法回查数据库」，
    把内部术语直接甩给用户（铁律 6），而且对**按框核对的发现**根本是句错话
    ——那些行没有主键，但带着 `source_file` 实路径，本来就不用查库。
    现在断言的是「说清了这一条没有文件可开」这个意图，不再钉死某个词。
    """
    ref = links.resolve_file(conn, "task_sheet", {})
    assert not ref.ok
    assert ref.why_not and "文件" in ref.why_not, f"原因没说清：{ref.why_not}"
    assert "主键" not in ref.why_not and "数据库" not in ref.why_not, \
        f"内部术语不该出现在给用户看的话里：{ref.why_not}"


def test_row_without_id_but_with_a_real_path_can_still_be_opened(conn, tmp_path) -> None:
    """按框核对的发现没有库主键，但带着实路径——必须能打开（2026-09-14）。

    在此之前这种行的「打开所属文件」恒置灰，而路径就在行里，根本不用查库。
    """
    f = tmp_path / "料单.xls"
    f.write_bytes(b"\xd0\xcf\x11\xe0")
    ref = links.resolve_file(conn, "check_finding", {"source_file": str(f)})
    assert ref.ok, ref.why_not
    assert ref.file_id is None and ref.src_path == str(f)

    # 路径指向的文件已经不在了 → 仍然不 ok，但要说人话
    gone = links.resolve_file(conn, "check_finding", {"source_file": str(tmp_path / "没了.xls")})
    assert not gone.ok and "文件" in gone.why_not


def test_task_sheet_resolves_to_its_file(conn) -> None:
    """任务单 → 它来自哪份文件。"""
    conn.execute("INSERT INTO files(src_path, sha256, kind) VALUES(?,?,?)",
                 ("D:/单据/ReportServer.pdf", "a" * 8, "task_sheet_pdf"))
    fid = conn.execute("SELECT id FROM files").fetchone()[0]
    stores.save_task_sheet(conn, TaskSheet(task_no="JX001"), file_id=fid)
    conn.commit()
    tid = conn.execute("SELECT id FROM task_sheets").fetchone()[0]

    ref = links.resolve_file(conn, "task_sheet", {"id": tid})
    assert ref.ok and ref.src_path.endswith("ReportServer.pdf")


def test_check_finding_without_file_id_degrades_honestly(conn) -> None:
    """老的核对发现没记具体是哪一份文件——要**说清楚**，不假装打开了对的那份。"""
    conn.execute("INSERT INTO orders(contract_no, customer) VALUES('HT-1','冠鲁')")
    oid = conn.execute("SELECT id FROM orders").fetchone()[0]
    for i in range(3):
        conn.execute("INSERT INTO files(order_id, src_path, sha256, kind)"
                     " VALUES(?,?,?,?)", (oid, f"D:/x/{i}.xls", f"{i}" * 8, "x"))
    conn.execute("INSERT INTO check_runs(order_id) VALUES(?)", (oid,))
    rid = conn.execute("SELECT id FROM check_runs").fetchone()[0]
    conn.execute("INSERT INTO check_findings(check_run_id, severity, rule_id)"
                 " VALUES(?,'error','area-formula')", (rid,))
    conn.commit()
    fid = conn.execute("SELECT id FROM check_findings").fetchone()[0]

    ref = links.resolve_file(conn, "check_finding", {"id": fid})
    assert not ref.ok
    assert "没记录具体是哪一份" in ref.why_not and "3 份文件" in ref.why_not


# ---------------------------------------------------------------- 移动（批量）

def test_move_task_sheets_to_an_order(conn) -> None:
    """365 张任务单要人工归属，所以「移动」是批量的。"""
    conn.execute("INSERT INTO orders(contract_no, customer) VALUES('HT-1','冠鲁')")
    oid = conn.execute("SELECT id FROM orders").fetchone()[0]
    for i in range(3):
        stores.save_task_sheet(conn, TaskSheet(task_no=f"JX{i}"))
    conn.commit()
    ids = [r[0] for r in conn.execute("SELECT id FROM task_sheets")]

    said = links.move_task_sheets(conn, ids, oid)
    assert "3 张" in said and "冠鲁" in said
    n = conn.execute("SELECT COUNT(*) FROM task_sheets WHERE order_id = ?",
                     (oid,)).fetchone()[0]
    assert n == 3

    # 取消归属也要能做
    said = links.move_task_sheets(conn, ids, None)
    assert "未归属" in said


def test_move_to_a_missing_order_is_refused(conn) -> None:
    assert "没有编号为" in links.move_task_sheets(conn, [1], 999)


def test_move_nothing_says_so(conn) -> None:
    assert "没有选中" in links.move_task_sheets(conn, [], 1)


# ---------------------------------------------------------------- 菜单本身

def test_menu_selection_uses_the_row_cache() -> None:
    """菜单读的是页面给的行缓存，不是表格里的显示文字。"""
    table = QTableWidget(3, 1)
    rows = [{"id": 10, "task_no": "A"}, {"id": 11, "task_no": "B"},
            {"id": 12, "task_no": "C"}]
    menu = install_row_menu(table, kind="task_sheet",
                            row_getter=lambda i: rows[i] if 0 <= i < 3 else None)
    table.selectRow(1)
    assert menu.selected_rows() == [rows[1]]
    table.selectAll()
    assert menu.selected_rows() == rows


def test_copy_cell_and_rows() -> None:
    """2026-09-08 用户：「单号要能复制……所有订单里的信息都要能复制，包括日期」。
    一行选中时 Ctrl+C 复制当前格；多行时整行按制表符拼；空格如实说没内容。"""
    from PySide6.QtWidgets import QApplication, QTableWidget, QTableWidgetItem

    from ui.widgets.table_menu import install_row_menu

    _app = QApplication.instance() or QApplication([])
    table = QTableWidget(2, 3)
    for r, values in enumerate((("JX-1", "S26001", "2026-09-01"), ("JX-2", "", "2026-09-02"))):
        for c, v in enumerate(values):
            table.setItem(r, c, QTableWidgetItem(v))
    said = []
    rows = [{"contract_no": "JX-1"}, {"contract_no": "JX-2"}]
    menu = install_row_menu(table, kind="order", label="订单",
                            row_getter=lambda i: rows[i] if 0 <= i < 2 else None,
                            on_result=said.append)
    table.selectRow(0)
    table.setCurrentCell(0, 2)
    menu.copy_selection()
    assert QApplication.clipboard().text() == "2026-09-01" and "已复制" in said[-1]

    table.selectAll()
    menu.copy_selection()
    assert QApplication.clipboard().text() == "JX-1\tS26001\t2026-09-01\nJX-2\t\t2026-09-02"

    menu.copy_text("")
    assert "空的" in said[-1]


def test_default_question_uses_only_real_fields() -> None:
    """兜底问句只用行里真有的字段，一个字都不猜（铁律 3）。"""
    from ui.widgets.table_menu import _default_question

    q = _default_question("任务单", [{"task_no": "JX260813001.1"}])
    assert "JX260813001.1" in q
    q2 = _default_question("记录", [{"id": 3}])
    assert "1 条记录" in q2 and "None" not in q2


def test_menu_items_are_plain_chinese() -> None:
    """菜单文案纯中文、无图形记号（铁律 5）。"""
    src = (ROOT / "ui" / "widgets" / "table_menu.py").read_text(encoding="utf-8")
    for marker in ("▶", "◀", "→", "★", "✓", "✗"):
        assert marker not in src, f"菜单里出现了图形记号 {marker}"
    for item in ("打开所属文件", "全选", "从列表中删除", "问 AI", "复制这一格", "复制整行"):
        assert item in src, f"少了菜单项「{item}」"
    # 2026-09-07 第 9 条加的「打开所在订单文件夹」2026-09-15 删：它按 files.archive_path 在本机找目录，
    # 用户「所有链接本地盘的接口全都弃用」。留档在 bll/files_open.py 文件头。
    assert "打开所在订单文件夹" not in src, "本机目录那一项又长回来了"
    assert "reveal_in_explorer" not in src and "open_order_folder" not in src


# ---------------------------------------------------------------- 第 9 条中文名

def test_every_rule_has_a_chinese_name() -> None:
    from bll.check.rules import RULES, RULE_TITLES

    assert not set(RULES) - set(RULE_TITLES), "有规则没给中文名"


def test_unknown_rule_id_is_returned_as_is() -> None:
    """认不出的规则**原样返回**，绝不编一个好听的名字（铁律 3）。"""
    from bll.check.rules import rule_title

    assert rule_title("brand-new-rule") == "brand-new-rule"


def test_config_can_override_the_title() -> None:
    from bll.check.rules import rule_title

    assert rule_title("area-formula", config={"area-formula": {"title": "面积复算"}}) \
        == "面积复算"
    # 配置里没写 title 时仍用内置中文名，不倒回英文 id
    assert rule_title("area-formula", config={"area-formula": {}}) == "面积算得平不平"


def test_check_page_shows_chinese_and_keeps_the_id(win) -> None:
    """界面给人看中文，原 id 留在 UserRole 里供筛选与追溯。"""
    from PySide6.QtCore import Qt

    page = win._pages["check"]                    # noqa: SLF001
    page.refresh()
    _app.processEvents()
    if not page._table.rowCount():                # noqa: SLF001
        pytest.skip("这台机器的库里还没有核对记录")
    item = page._table.item(0, 1)                 # noqa: SLF001
    rid = item.data(Qt.ItemDataRole.UserRole)
    assert rid and not any(c.isascii() and c.isalpha() for c in item.text()), \
        f"规则列还是英文：{item.text()}"
    assert item.toolTip(), "规则没有一句话说明"


# ---------------------------------------------------------------- 第 12 条 CAD

def test_open_in_cad_refuses_non_cad_files(tmp_path) -> None:
    from bll.files_open import open_in_cad

    f = tmp_path / "料单.xls"
    f.write_text("x", encoding="utf-8")
    ok, said = open_in_cad(f)
    assert not ok and "不是 CAD 图纸" in said

    ok, said = open_in_cad(tmp_path / "不存在.dwg")
    assert not ok and "已经不在了" in said


# ---------------------------------------------------------------- 第 15 条导出目录

def test_export_dir_can_be_changed_and_reset(tmp_path, monkeypatch) -> None:
    import bll.config as cfg_mod
    from bll.config import update_paths_config
    from bll.exports import export_root

    monkeypatch.setattr(cfg_mod, "user_config_dir", lambda: tmp_path / "cfg")
    target = tmp_path / "我的导出"
    update_paths_config(export_root=str(target))
    assert export_root() == target and target.is_dir()

    update_paths_config(export_root="")
    assert export_root() != target, "留空没有回到默认目录"


def test_unwritable_dir_is_reported_before_saving(tmp_path, monkeypatch) -> None:
    """选到断了的网络盘要**当场**说清楚，不能等用户点导出才失败。"""
    import bll.config as cfg_mod
    from bll.config import update_paths_config
    from bll.exports import export_root_writable

    monkeypatch.setattr(cfg_mod, "user_config_dir", lambda: tmp_path / "cfg")
    update_paths_config(export_root="Z:/断了的网络盘/导出")
    ok, said = export_root_writable()
    assert not ok and ("建不出来" in said or "写不进去" in said)


def test_settings_page_has_the_export_dir_control(win) -> None:
    page = win._pages["settings"]                 # noqa: SLF001
    assert hasattr(page, "_export_dir"), "设置页没有导出目录这一项"
    assert callable(page._pick_export_dir)        # noqa: SLF001


def test_share_drive_warning() -> None:
    from activity.settings_activity import _looks_like_share

    assert _looks_like_share(r"\\\\NAS\\客户资料\\导出")
    assert _looks_like_share("D:/客户共享/导出")
    assert not _looks_like_share("D:/明之言ERPF系统_data/exports")
