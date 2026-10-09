"""表格右键菜单（第 7 条）、核对链接文件（第 4 条）、规则中文名（第 9 条）、
用 CAD 打开（第 12 条）、导出目录可选（第 15 条）。

第 7 条原话：「需要在每一个功能界面做到右键某信息可以有选项打开其所属的文件，
右键还需要包括从列表中删除、全选、移动、问 ai 选项」。

两条不能破的口径：
- **查不到文件就置灰**，不给一个点了没反应的菜单项（铁律 3）。2026-09-28 铁律 12 起灰着的菜单项
  不在悬停里说为什么；归一词典、话术库这类条目本来就不属于任何文件，数据层
  （`links.resolve_file` 的 `why_not`）仍要说清是「没有」不是「找不到」。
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
from tests import probes_shell as ps  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def win():
    from activity.main_window import MainWindow

    from PySide6.QtCore import QCoreApplication, QEvent

    w = MainWindow()
    w.resize(1440, 900)
    w.show()
    _app.processEvents()
    yield w
    # 用完关掉（那一步会等它的工作线程停）并当场删干净，别留给 Python 的循环 GC：GC 在后面别的
    # 用例里半路收它时，析构一张表会调到一个 __dict__ 已被清空的 RowMenu（2026-09-28 复核实测红过）。
    # 光 processEvents 不处理 DeferredDelete，要显式送一遍
    try:
        w.close()
        w.deleteLater()
    except RuntimeError:
        pass            # 已经被 Qt 收掉了
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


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
    for kind in ("normalize_dict", "price_item"):      # kb_entry 2026-10-08 随常用功能删了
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


def test_check_finding_counts_the_files_the_order_folder_lists(conn) -> None:
    """「这一单共有 N 份文件」照资源页这一单的文件夹数（`customer_overview.order_file_rows`，
    2026-10-04 第五波合并）：几单共用的任务单 PDF 自己没挂单号（只经任务单挂到这一单），原先只数
    files.order_id 数不进来；本系统导出的文书原先反倒数进去了。"""
    conn.execute("INSERT INTO orders(contract_no, customer) VALUES('HT-1','冠鲁')")
    oid = conn.execute("SELECT id FROM orders").fetchone()[0]
    pdf = conn.execute("INSERT INTO files(src_path, sha256, kind, doc_kind) VALUES(?,?,?,?)",
                       ("D:/单据/ReportServer.pdf", "t" * 8, "task_sheet_pdf", "task_sheet")).lastrowid
    conn.execute("INSERT INTO task_sheets(task_no, order_id, file_id) VALUES('JX001', ?, ?)", (oid, pdf))
    for i in range(2):
        conn.execute("INSERT INTO files(order_id, src_path, sha256, kind, doc_kind) VALUES(?,?,?,?,?)",
                     (oid, f"D:/导出/合同{i}.xlsx", f"e{i}" * 4, "export_xlsx", "export"))
    run = conn.execute("INSERT INTO check_runs(order_id) VALUES(?)", (oid,)).lastrowid
    fid = conn.execute("INSERT INTO check_findings(check_run_id, severity, rule_id)"
                       " VALUES(?,'error','task-vs-material')", (run,)).lastrowid
    conn.commit()

    ref = links.resolve_file(conn, "check_finding", {"id": fid})
    assert not ref.ok
    assert "共有 1 份文件" in ref.why_not, ref.why_not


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


# ---------------------------------------------------------------- 第 12 条 CAD

def test_open_in_cad_refuses_non_cad_files(tmp_path) -> None:
    from bll.files_open import open_in_cad

    f = tmp_path / "料单.xls"
    f.write_text("x", encoding="utf-8")
    ok, said = open_in_cad(f)
    assert not ok and "不是 CAD 图纸" in said

    ok, said = open_in_cad(tmp_path / "不存在.dwg")
    assert not ok and "已经不在了" in said


# ---------------------------------------------------------------- 导出目录不可配（2026-09-15）

def test_export_root_is_fixed_under_data_root(tmp_path, monkeypatch) -> None:
    """第 15 条「导出目录可在设置里选」2026-09-15 撤：用户「指向本地目录的配置全不留」。
    `paths.yaml` 里写了 export_root 也不认，导出恒落 <data_root>/exports（登记进 files 并上云）。"""
    from bll.exports import export_root

    monkeypatch.setattr("bll.config._data_root", lambda: tmp_path / "data")  # 数据盘只认这一处（2026-10-04）
    monkeypatch.setattr("bll.config.load_paths_config", lambda: {"export_root": str(tmp_path / "别处")})
    assert export_root() == tmp_path / "data" / "exports"
    assert not (tmp_path / "别处").exists()


def test_settings_page_has_no_export_dir_control(win) -> None:
    page = win._pages["settings"]                 # noqa: SLF001
    for name in ("_export_dir", "_pick_export_dir", "_save_export_dir"):
        assert not hasattr(page, name), f"设置页又长出了导出目录控件 {name}"


# ---------------------------------------------------------------- 卡片也用同一份菜单（2026-09-24）
#
# 资源页与首页的文件夹、文件改成得到那样的卡片（ui/widgets/card_grid.py），「详细信息」那张表照旧在。
# 卡片右键、卡片上的「···」、表格右键必须是**同一份菜单**：各写一份，迟早一边多一项、一边少一项，
# 人换个视图就找不到那个功能了。差别只许有两处叫法（「复制整行」在卡片上叫「复制全部信息」、
# 「复制「…」」复制的是指针下面那一项）。这几条不建 MainWindow、不建资源页。

from datetime import datetime as _dt  # noqa: E402

from PySide6.QtCore import QPoint, Qt, QTimer  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QAbstractItemView, QTableWidgetItem, QWidget  # noqa: E402

from bll.widgets import card_text as _ct  # noqa: E402
from ui.widgets.card_grid import CardGridView  # noqa: E402
from ui.widgets.table_menu import install_card_menu  # noqa: E402


@pytest.fixture(autouse=True)
def _release_stale_input():
    """每条用例之后把 QTest 留下的「还按着」放掉（2026-09-24 实测）。

    QTest 模拟 Shift+F10、Ctrl+C 时，松开修饰键那一下的事件里仍带着修饰键，Qt 就把全局的
    `keyboardModifiers()` 记成 Shift / Ctrl 一直按着；双击之后 `mouseButtons()` 也记成左键按着。
    同一进程里后面别的文件 `table.selectRow(...)` 会按「Shift 还按着」去扩选，选中的就不是那一行
    （test_check_readable_offscreen、test_orders_workbench_offscreen 排在这里之后跑就红）。
    对一个临时窗口松一次 Shift、松一次左键（都不带修饰键），两样都回到「没按」。
    """
    yield
    probe = QWidget()
    probe.resize(10, 10)
    probe.show()
    QTest.keyRelease(probe, Qt.Key.Key_Shift)
    QTest.mouseRelease(probe, Qt.MouseButton.LeftButton)
    probe.close()
    probe.deleteLater()

_TODAY = _dt(2026, 9, 24)
_COPY_ROW = ("复制整行", "复制全部信息")


def _orders_for_menu() -> list:
    return [
        {"id": 1, "contract_no": "LS260900001", "doc_no": "S26001", "customer": "山东冠鲁玻璃",
         "project_name": "歇甲庄", "status": "draft", "source": "erpf", "order_date": "2026-09-16"},
        {"id": 2, "contract_no": "LS260900002", "doc_no": "", "customer": "金昌达",
         "project_name": "", "status": "quoted", "source": "lkd", "order_date": "2026-09-10"},
    ]


def _files_for_menu() -> list:
    return [
        {"id": 1, "file_name": "合同.pdf", "doc_kind": "contract", "doc_kind_zh": "合同",
         "preview_zh": "应用内预览", "size_text": "1 KB", "order_label": "", "created_at": "2026-09-16"},
        {"id": 2, "file_name": "料单.xls", "doc_kind": "material_list", "doc_kind_zh": "料单",
         "preview_zh": "Excel 编辑页", "size_text": "2 KB", "order_label": "", "created_at": "2026-09-15"},
    ]


def _settle(view) -> None:
    for _ in range(4):
        _app.processEvents()
    ps.relayout(view)
    for _ in range(4):
        _app.processEvents()


def _pair(kind: str, calls: list, *, with_extra: bool = True):
    """同一批数据：一张表 + 一张卡片网格，装上同样的回调。返回 (表, 表菜单, 网格, 卡片菜单, 行)。"""
    if kind == "order":
        rows = _ct.sort_orders(_orders_for_menu())
        values = [_ct.order_values(o) for o in rows]
        cards = _ct.folder_cards(rows, today=_TODAY)
    else:
        rows = sorted(_files_for_menu(), key=lambda f: f["created_at"], reverse=True)
        values = [_ct.file_values(f) for f in rows]
        cards = _ct.file_cards(rows, today=_TODAY)
    table = QTableWidget(len(rows), len(values[0]))
    for r, cells in enumerate(values):
        for c, v in enumerate(cells):
            table.setItem(r, c, QTableWidgetItem(v))
    grid = CardGridView(kind="folder" if kind == "order" else "file")
    grid.resize(640, 500)
    grid.show()
    grid.set_items(cards)
    _settle(grid)

    def extra(menu, picked):
        if with_extra:
            menu.addAction("按库里这一单出合同…", lambda: calls.append(("extra", picked)))

    common = dict(label="订单" if kind == "order" else "文件",
                  on_delete=lambda picked: calls.append(("delete", picked)) or "删了",
                  on_open=lambda target: calls.append(("open", target)) or "开了",
                  on_result=lambda said: calls.append(("said", said)), extra=extra)
    tmenu = install_row_menu(table, kind=kind,
                             row_getter=lambda i: rows[i] if 0 <= i < len(rows) else None, **common)
    cmenu = install_card_menu(grid, kind=kind, **common)
    return table, tmenu, grid, cmenu, rows


def _shape(menu) -> list:
    out = []
    for act in menu.actions():
        if act.isSeparator():
            out.append("----")
        else:
            out.append((act.text(), act.isEnabled(), act.toolTip()))
    return out


def _without_copy_labels(shape: list) -> list:
    return [x for x in shape
            if not (isinstance(x, tuple) and (x[0].startswith("复制「") or x[0] == "复制这一格"
                                              or x[0].startswith(_COPY_ROW)))]


def _table_pos(table, r: int) -> QPoint:
    return table.visualItemRect(table.item(r, 0)).center()


@pytest.mark.parametrize("kind", ["order", "file"])
def test_card_and_row_menus_offer_the_same_items(kind: str) -> None:
    calls: list = []
    table, tmenu, grid, cmenu, rows = _pair(kind, calls)
    key = rows[0]["id"]
    tshape = _shape(tmenu.build_menu(_table_pos(table, 0)))
    cshape = _shape(cmenu.build_menu(grid.card_rect(key).center()))
    assert _without_copy_labels(tshape) == _without_copy_labels(cshape)
    texts = [x[0] for x in cshape if isinstance(x, tuple)]
    assert texts[0] == ("打开" if kind == "order" else "预览") and cshape[1] == "----"
    assert "复制全部信息" in texts and "复制整行" in [x[0] for x in tshape if isinstance(x, tuple)]
    if kind == "order":
        assert "按库里这一单出合同…" in texts
    else:
        assert "打开所属文件" in texts, "文件卡片与文件表一样有「打开所属文件」"

    # 多选：叫法跟着张数 / 行数走，其余照旧一样
    table.selectAll()
    grid.selectAll()
    tshape = _shape(tmenu.build_menu(_table_pos(table, 0)))
    cshape = _shape(cmenu.build_menu(grid.card_rect(key).center()))
    assert _without_copy_labels(tshape) == _without_copy_labels(cshape)
    assert "复制全部信息（2 张）" in [x[0] for x in cshape if isinstance(x, tuple)]
    assert "复制整行（2 行）" in [x[0] for x in tshape if isinstance(x, tuple)]


def test_card_menu_open_item_hands_over_the_card() -> None:
    calls: list = []
    _table, tmenu, grid, cmenu, rows = _pair("order", calls)
    menu = cmenu.build_menu(grid.card_rect(rows[1]["id"]).center())
    first = menu.actions()[0]
    assert first.text() == "打开" and first.isEnabled()
    first.trigger()
    kind, target = calls[0]
    assert kind == "open" and target.key == rows[1]["id"] and target.kind == "folder"
    assert ("said", "开了") in calls

    # 表格那边交的是行缓存
    calls.clear()
    tmenu.build_menu(_table_pos(_table, 0)).actions()[0].trigger()
    assert calls[0] == ("open", rows[0])


def test_a_month_header_is_not_a_card_for_the_menu() -> None:
    """月份组头不是一单：右键点在组头上与点在空白处一样（「打开」说先选一张、没有可复制的格），
    全选之后「选中的行」只有那几单的原始行，一个空位都不混进来（删、移动、问 AI 拿的就是它）。"""
    calls: list = []
    grid = CardGridView(kind="folder")
    grid.resize(640, 500)
    grid.show()
    rows = _ct.sort_orders(_orders_for_menu())
    grid.set_items(_ct.folder_cards(rows, today=_TODAY))
    _settle(grid)
    menu_obj = install_card_menu(grid, kind="order", label="订单",
                                 on_open=lambda target: calls.append(target) or "")
    model = grid.card_model()
    assert not model.item(0).is_card, "前提：第一行是月份组头"
    menu = menu_obj.build_menu(grid.visualRect(model.index(0, 0)).center())
    acts = {a.text(): a for a in menu.actions() if not a.isSeparator()}
    assert not acts["打开"].isEnabled() and "先选中" not in acts["打开"].toolTip()
    assert not acts["复制这一格"].isEnabled()
    assert grid.selected_rows() == [], "点组头不替人选中什么"
    assert not grid.currentIndex().isValid(), "也不把当前项挪到组头上（当前项就是当前单）"

    grid.selectAll()
    assert menu_obj.selected_rows() == rows


def _copied_by_table(tmenu, table, r: int) -> str:
    """表格第 r 行右键「复制整行」复制出去的那一段——走真菜单（`RowMenu.row_text` 那个只给用例用的
    转调 2026-10-04 删了）。"""
    QApplication.clipboard().setText("")
    menu = tmenu.build_menu(_table_pos(table, r))
    next(a for a in menu.actions() if a.text() == "复制整行").trigger()
    return QApplication.clipboard().text()


def test_card_copy_all_is_the_table_row_and_ctrl_c_copies_it() -> None:
    calls: list = []
    table, tmenu, grid, cmenu, rows = _pair("order", calls)
    first, second = _copied_by_table(tmenu, table, 0), _copied_by_table(tmenu, table, 1)
    assert first and second and first != second
    menu = cmenu.build_menu(grid.card_rect(rows[0]["id"]).center())
    next(a for a in menu.actions() if a.text() == "复制全部信息").trigger()
    assert QApplication.clipboard().text() == first
    assert "已复制全部信息" in calls[-1][1]

    grid.selectAll()
    QApplication.clipboard().setText("")
    QTest.keyClick(grid, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    assert QApplication.clipboard().text() == f"{first}\n{second}"


def test_card_copy_cell_is_the_item_under_the_pointer() -> None:
    calls: list = []
    _table, _tmenu, grid, cmenu, rows = _pair("order", calls)
    rect = grid.card_rect(rows[0]["id"])
    item = grid.card_model().item(grid.card_model().row_of_key(rows[0]["id"]))
    geo = grid.itemDelegate()._geometry(item, rect)          # noqa: SLF001
    menu = cmenu.build_menu(geo.titles[0][0].center())
    assert menu.actions()[2].text() == "复制「歇甲庄」"
    menu = cmenu.build_menu(rect.center() + QPoint(0, rect.height() // 2 - 4))
    assert menu.actions()[2].text() == "复制「LS260900001」", "别处缺省复制合同号"


def test_open_item_greys_out_when_it_cannot_open() -> None:
    """指在空白处弹菜单（菜单键）时：没选中、选了好几张，「打开」都灰着——不给一个点了没反应的
    菜单项（铁律 3）；灰着不说为什么（2026-09-28 铁律 12，原先悬停里那两句「先选一张」「只能打开一张」删了）。"""
    calls: list = []
    _table, _tmenu, grid, cmenu, _rows = _pair("order", calls)
    blank = QPoint(grid.viewport().width() - 3, grid.viewport().height() - 3)
    assert ps.item_at(grid, blank) is None
    first = cmenu.build_menu(blank).actions()[0]
    assert first.text() == "打开" and not first.isEnabled() and "先选中" not in first.toolTip()
    grid.selectAll()
    first = cmenu.build_menu(blank).actions()[0]
    assert not first.isEnabled() and "只能打开一张" not in first.toolTip()


def test_every_card_grid_has_a_row_menu(win) -> None:
    """同「每张表都有右键菜单」：页面上**每一张**卡片网格都要装上菜单、能多选——
    漏一张，那张上的「···」按下去就什么都不出（改版后资源页、首页都会摆卡片网格）。"""
    missing = []
    for key, page in win._pages.items():          # noqa: SLF001
        for grid in page.findChildren(CardGridView):
            if not any(isinstance(c, RowMenu) for c in grid.children()):
                missing.append(f"{key}/{grid.objectName() or '未命名网格'}")
            elif grid.selectionMode() != QAbstractItemView.SelectionMode.ExtendedSelection:
                missing.append(f"{key}/{grid.objectName()}（不能多选）")
    assert not missing, f"这些卡片网格没有右键菜单：{missing}"


def test_install_card_menu_makes_the_grid_multi_select() -> None:
    grid = CardGridView(kind="folder")
    grid.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    menu = install_card_menu(grid, kind="order")
    assert grid.selectionMode() == QAbstractItemView.SelectionMode.ExtendedSelection
    assert menu.parent() is grid and any(isinstance(c, RowMenu) for c in grid.children())
    assert grid.contextMenuPolicy() == Qt.ContextMenuPolicy.CustomContextMenu


def _capture_popup(into: list) -> None:
    def grab():
        popup = QApplication.activePopupWidget()
        into.append(None if popup is None else _shape(popup))
        if popup is not None:
            popup.close()
    QTimer.singleShot(0, grab)


def test_more_button_menu_equals_the_right_click_menu() -> None:
    """「···」、右键、菜单键弹的是同一份菜单（真 exec，定时器读完就关）。"""
    calls: list = []
    _table, _tmenu, grid, _cmenu, rows = _pair("order", calls)
    key = rows[0]["id"]
    rect = grid.card_rect(key)
    shown: list = []

    _capture_popup(shown)
    grid.customContextMenuRequested.emit(rect.center())          # 右键
    more = grid.itemDelegate().more_rect(rect)
    _capture_popup(shown)
    QTest.mousePress(grid.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     more.center())                               # 按「···」
    QTest.mouseRelease(grid.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                       more.center())
    _capture_popup(shown)
    QTest.keyClick(grid, Qt.Key.Key_F10, Qt.KeyboardModifier.ShiftModifier)   # Shift+F10
    _app.processEvents()

    assert len(shown) == 3 and all(s is not None for s in shown), shown
    assert _without_copy_labels(shown[0]) == _without_copy_labels(shown[1]) \
        == _without_copy_labels(shown[2])
    assert shown[0][0][0] == "打开"


# ---------------------------------------------------------------- 「这一单」是哪一单（2026-09-24 P6 复核）
# 多选了 C、B，在 B 上右键：「打开」「复制」打在 B 上，页面自己加的「这一单」那几项（extra）原先却拿
# 选中的第一行（C）——同一份菜单里两种「这一单」。菜单对象上的 `anchor_row` 告诉 extra 是哪一行；
# extra 的签名不变（两个参数），不读它的调用方照旧。

def test_the_menu_tells_extra_which_row_it_is_about() -> None:
    from PySide6.QtCore import QItemSelectionModel

    calls: list = []
    table, tmenu, grid, cmenu, rows = _pair("order", calls)
    table.selectAll()
    menu = tmenu.build_menu(_table_pos(table, 1))
    assert menu.anchor_row is rows[1], "点在第二行上，「这一单」就是第二行"
    assert "复制整行（2 行）" in [a.text() for a in menu.actions()], "批量项照旧打在选中的几行上"
    next(a for a in menu.actions() if a.text() == "按库里这一单出合同…").trigger()
    assert calls[-1] == ("extra", rows), "extra 的两个参数不变"

    grid.selectAll()
    menu = cmenu.build_menu(grid.card_rect(rows[1]["id"]).center())
    assert menu.anchor_row["id"] == rows[1]["id"]

    # 没指着哪一行（菜单键）：键盘停着的那一行，它得在选中里；说不清就是 None
    table.setCurrentCell(0, 0, QItemSelectionModel.SelectionFlag.NoUpdate)
    assert tmenu.build_menu(QPoint(-10, -10)).anchor_row is rows[0]
    table.clearSelection()
    table.selectRow(1)
    table.setCurrentCell(0, 0, QItemSelectionModel.SelectionFlag.NoUpdate)
    assert tmenu.build_menu(QPoint(-10, -10)).anchor_row is rows[1], "只选中一行时就是它"


def test_a_menu_built_for_given_rows_ignores_and_keeps_the_selection() -> None:
    """`build_menu(pos, only=[n])`：只讲这几行（面包屑上的「···」只讲开着的那个文件夹），
    不看、也不改选中。"""
    calls: list = []
    _table, _tmenu, grid, cmenu, rows = _pair("order", calls)
    grid.selectAll()
    n = grid.card_model().row_of_key(rows[1]["id"])
    menu = cmenu.build_menu(QPoint(-10, -10), only=[n])
    texts = [a.text() for a in menu.actions() if not a.isSeparator()]
    assert "复制全部信息" in texts and "从列表中删除" in texts, texts
    assert menu.anchor_row["id"] == rows[1]["id"]
    opener = menu.actions()[0]
    assert opener.text() == "打开" and opener.isEnabled()
    opener.trigger()
    assert calls[0][0] == "open" and calls[0][1].key == rows[1]["id"]
    assert len(grid.selected_rows()) == 2, "选中原样留着"
