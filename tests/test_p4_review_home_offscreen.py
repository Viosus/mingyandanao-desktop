"""P4 改版对抗式复核（2026-09-24）「首页」那一组的修复锁。

每条用例都对应复核清单里的一个编号，去掉修法就会红：
- #1  整理页收到首页交过来的一批图纸并且要开跑时，框里只剩这一批，并说清拿出去了几份；
- #2 / #7  首页「导出合同」按订单 id 交接（不按合同号），没有合同号的单也交得出去；
  资源页认 `order_id`：被检索栏筛掉就清掉再列、点名的那一单压过人手点中的那一行、
  id 不存在就说清并且不导出（绝不落到别的单上、也不弹建号框）；
- #3 / #15（首页这一侧）「展开」没交接成功时，话与附件都留着，原因写在下面；
- #4  挑单小窗里回车 = 就用高亮的那一单（原先点的是「取消」）；
- #5 / #24 / #36  知识库页认 `focus=new`（清编辑区，保存是新增不是覆盖）、`keyword`、`entry_id`；
- #6  ui.yaml 的首页两个数字写坏了，首页照样建得起来（夹到范围里 / 退回缺省）；
- #9  「你还可以」的卡回车也按；
- #10 / #31 / #41  ui.example.yaml 的 home / search / sidebar 三段与代码缺省逐项相等；
- #21 资源页点名客户或合同号时，别的定位条件清掉（上一回留下的框不许把要看的那一行筛没）；
- #8 / #37  kb_add 的回话与工具说明不再指向退休的索引栏。

库一律是 conftest 重定向出来的临时库（`_isolate_real_database`），不碰生产数据。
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

from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402
from tests.probes_pages import wait_workers  # noqa: E402

_app = QApplication.instance() or QApplication([])

_PAGES = ("chat", "home", "orders", "format", "check", "kb", "settings")


# ---------------------------------------------------------------- 公共

def _seed_orders() -> dict:
    """临时库里两单：米兰之窗 JX-A-001、冠鲁 JX-B-002。返回 {合同号: id}。"""
    from bll.store import db

    conn = db.connect()
    try:
        for no, customer, project in (("JX-A-001", "米兰之窗", "甲项目"),
                                      ("JX-B-002", "山东冠鲁玻璃", "乙项目")):
            conn.execute("INSERT INTO orders(contract_no, customer, project_name) VALUES(?,?,?)",
                         (no, customer, project))
        conn.commit()
        return {str(r["contract_no"]): int(r["id"])
                for r in conn.execute("SELECT id, contract_no FROM orders")}
    finally:
        conn.close()


def _orders_page(monkeypatch):
    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    page._exec_dialogs = False                                         # noqa: SLF001
    page._confirm_dialogs = False                                      # noqa: SLF001
    exported: list = []
    # 只看「出给了哪一单」，不真的去开表单 / 转报价页
    monkeypatch.setattr(page, "_export_doc",
                        lambda form_key, oid=None: exported.append(
                            (form_key, page.current_order_id() if oid is None else oid))
                        or f"出{form_key}")
    page.refresh()
    return page, exported


def _listed_ids(page) -> set:
    return {int(o["id"]) for o in page._order_rows if o.get("id") is not None}  # noqa: SLF001


@pytest.fixture
def home():
    from activity.home_activity import HomeActivity

    page = HomeActivity()
    page._exec_dialogs = False                                         # noqa: SLF001
    page._prompt._exec_dialogs = False                                 # noqa: SLF001
    page.available_pages = _PAGES
    page.rebuild_actions()
    return page


# ---------------------------------------------------------------- #1 整理页：交过来的那一批就是框里的全部

def test_handed_over_drawings_replace_what_the_box_held(monkeypatch, tmp_path) -> None:
    from activity.format_activity import FormatActivity

    page = FormatActivity()
    page._exec_dialogs = False                                         # noqa: SLF001
    ran = []
    monkeypatch.setattr(page, "_on_confirm", lambda: ran.append(1))
    monkeypatch.setattr(page, "_convert_blocked", lambda target: "")
    old = tmp_path / "上一回放的合同.txt"
    old.write_text("合同号 HT-1\n", encoding="utf-8")
    page.open_path(str(old))
    assert page._src_box.paths() == [str(old)]                         # noqa: SLF001

    dxf = tmp_path / "编号图.dxf"
    dxf.write_text("0\nEOF\n", encoding="utf-8")
    said = page.apply_params({"paths": [str(dxf)], "target": "xlsx", "option": "", "run": True})
    _app.processEvents()
    try:
        assert page._src_box.paths() == [str(dxf)], "框里还留着上一回的文件，开跑的就不是图纸清单"  # noqa: SLF001
        assert page._source_paths == [str(dxf)]                        # noqa: SLF001
        assert page._source_path == str(dxf)                           # noqa: SLF001
        assert page._table_data is None                                # noqa: SLF001
        assert "原先的 1 份" in said, "拿出去了几份要说出来，不许悄悄换掉"
        assert ran == [1]
    finally:
        wait_workers(page)


def test_handing_over_the_file_already_in_the_box_is_not_counted_as_taken_out(
        monkeypatch, tmp_path) -> None:
    """文件对话框给正斜杠、框里存反斜杠：交过来的正是框里那份时，不许说「原先的 1 份已拿出去」。"""
    from activity.format_activity import FormatActivity

    page = FormatActivity()
    page._exec_dialogs = False                                         # noqa: SLF001
    monkeypatch.setattr(page, "_on_confirm", lambda: None)
    monkeypatch.setattr(page, "_convert_blocked", lambda target: "")
    dxf = tmp_path / "编号图.dxf"
    dxf.write_text("0\nEOF\n", encoding="utf-8")
    page.open_path(str(dxf))
    said = page.apply_params({"paths": [str(dxf).replace("\\", "/")], "target": "xlsx",
                              "option": "", "run": True})
    _app.processEvents()
    try:
        assert "拿出去" not in said, said
    finally:
        wait_workers(page)


def test_handing_over_without_run_keeps_adding_to_the_box(tmp_path) -> None:
    """不开跑的交接（拖进来、AI 放文件）照旧是「往框里加」——只有要直接开跑那一条才换掉。"""
    from activity.format_activity import FormatActivity

    page = FormatActivity()
    page._exec_dialogs = False                                         # noqa: SLF001
    a = tmp_path / "a.txt"
    b = tmp_path / "b.txt"
    a.write_text("甲\n", encoding="utf-8")
    b.write_text("乙\n", encoding="utf-8")
    page.open_path(str(a))
    said = page.apply_params({"paths": [str(b)]})
    assert page._src_box.paths() == [str(a), str(b)]                   # noqa: SLF001
    assert "拿出去" not in said


# ---------------------------------------------------------------- #2 / #7 按订单 id 交接

def test_export_contract_hands_off_the_current_order_by_id(home) -> None:
    calls = []
    home.context_provider = lambda: {"order_id": 7, "order_no": "HT-1"}
    home.navigate_handler = lambda page, params: calls.append((page, params)) or "已打开"
    home.run_quick_action("export_contract")
    assert calls == [("orders", {"order_id": 7, "focus": "export", "doc": "contract"})]


def test_an_unnumbered_order_picked_in_the_dialog_is_not_called_unpicked(home, monkeypatch) -> None:
    """挑中一张没有合同号的单：原先返回空串，首页说「没有选订单」——那是假话。"""
    from bll.store import db
    from ui.widgets import order_picker_dialog as picker_mod

    conn = db.connect()
    try:
        conn.execute("INSERT INTO orders(contract_no, customer, project_name)"
                     " VALUES('', '甲', '无号项目')")
        conn.commit()
        oid = int(conn.execute("SELECT id FROM orders").fetchone()["id"])
    finally:
        conn.close()

    def pick_first(dlg):
        dlg._chosen = dlg._orders[0]                                   # noqa: SLF001
        return 1

    monkeypatch.setattr(picker_mod.OrderPickerDialog, "exec", pick_first)
    home._exec_dialogs = True                                          # noqa: SLF001
    calls = []
    home.navigate_handler = lambda page, params: calls.append((page, params)) or "已交给资源页"
    said = home.run_quick_action("export_contract")
    assert "没有选订单" not in said
    assert calls == [("orders", {"order_id": oid, "focus": "export", "doc": "contract"})]


def test_orders_page_locks_the_order_by_id_even_when_filtered_away(monkeypatch) -> None:
    ids = _seed_orders()
    page, exported = _orders_page(monkeypatch)
    page._f_customer.setText("米兰之窗")                                # noqa: SLF001 - 上一回留下的筛选
    page.refresh()
    assert ids["JX-B-002"] not in _listed_ids(page)

    said = page.apply_params({"order_id": ids["JX-B-002"], "focus": "export", "doc": "contract"})
    assert exported == [("contract", ids["JX-B-002"])], "出给的必须是点名的那一单"
    assert page._f_order_no.text() == "", "按 id 锁定不往合同号框里写字"   # noqa: SLF001
    assert ids["JX-B-002"] in _listed_ids(page)
    assert "筛掉了" in said and "JX-B-002" in said


def test_the_named_order_beats_the_row_the_user_highlighted(monkeypatch) -> None:
    """表里点亮了 A（2026-09-28 起那只是样子）、首页点名 B 出合同：出给 B，并且进的是 B 的文件夹。"""
    ids = _seed_orders()
    page, exported = _orders_page(monkeypatch)
    row_a = next(i for i, o in enumerate(page._order_rows)             # noqa: SLF001
                 if int(o["id"]) == ids["JX-A-001"])
    page._orders_table.selectRow(row_a)                                # noqa: SLF001
    assert page.current_order_id() is None
    page.apply_params({"order_id": ids["JX-B-002"], "focus": "export", "doc": "contract"})
    assert exported == [("contract", ids["JX-B-002"])]
    assert page.folder_key() == ids["JX-B-002"]


def test_a_vanished_order_id_is_said_and_nothing_is_exported(monkeypatch) -> None:
    ids = _seed_orders()
    page, exported = _orders_page(monkeypatch)
    # 合同号框里正锁着 A：id 找不到时绝不能退回去出 A（原先整条 order_id 被忽略，出的就是 A）
    page._f_order_no.setText("JX-A-001")                               # noqa: SLF001
    page._f_task_no.setText("人留着的条件")                              # noqa: SLF001
    page.refresh()
    said = page.apply_params({"order_id": 99999, "focus": "export", "doc": "contract"})
    assert exported == [], "点名的那一单不在了，不许出到别的单上，也不许弹建号框"
    assert "找不到这一单" in said and "合同没有导出" in said
    assert page._f_order_no.text() == "JX-A-001", "一单不存在，不为它把人的检索条件换掉"  # noqa: SLF001
    assert page._f_task_no.text() == "人留着的条件"                      # noqa: SLF001
    assert page.folder_key() is None, "不存在的那一单没有文件夹可进"


def test_order_id_when_the_database_is_down_says_why(monkeypatch) -> None:
    page, exported = _orders_page(monkeypatch)
    from bll.store import db

    def boom(*a, **k):
        raise OSError("还没登录公司账号")

    monkeypatch.setattr(db, "connect", boom)
    said = page.apply_params({"order_id": 3, "focus": "export", "doc": "contract"})
    assert "还没登录公司账号" in said and "找不到" not in said, "列不出 ≠ 没有"
    assert exported == []


# ---------------------------------------------------------------- #21 点名客户 / 合同号时清掉别的定位条件

def test_naming_an_order_clears_the_customer_left_by_an_earlier_jump(monkeypatch) -> None:
    ids = _seed_orders()
    page, _ = _orders_page(monkeypatch)
    page.apply_params({"customer": "米兰之窗"})
    assert ids["JX-B-002"] not in _listed_ids(page)
    said = page.apply_params({"order_no": "JX-B-002"})
    assert page._f_customer.text() == "", "点名了合同号就不再按上一回的客户筛"  # noqa: SLF001
    assert ids["JX-B-002"] in _listed_ids(page)
    assert page.current_order_id() == ids["JX-B-002"]
    assert "已锁定合同号「JX-B-002」" in said


def test_naming_a_customer_clears_the_other_locating_boxes(monkeypatch) -> None:
    ids = _seed_orders()
    page, _ = _orders_page(monkeypatch)
    page._f_order_no.setText("JX-B")                                   # noqa: SLF001 - 半截号，按包含筛
    for w in (page._f_task_no, page._f_project, page._f_salesman):    # noqa: SLF001
        w.setText("旧条件")
    page._f_date_from.setText("2020-01-01")                            # noqa: SLF001
    page._f_date_to.setText("2020-01-02")                              # noqa: SLF001
    page.refresh()
    said = page.apply_params({"customer": "米兰之窗"})
    for w in (page._f_order_no, page._f_task_no, page._f_project,     # noqa: SLF001
              page._f_salesman, page._f_date_from, page._f_date_to):   # noqa: SLF001
        assert w.text() == "", "上一回留下的框会把要看的那一行筛没"
    assert page._f_customer.text() == "米兰之窗"                          # noqa: SLF001
    assert ids["JX-A-001"] in _listed_ids(page)
    assert "已锁定客户" in said


# ---------------------------------------------------------------- #3 / #15 「展开」没交接成就不清框

def test_expand_refused_keeps_text_and_attachments(home) -> None:
    home.ai_expander = lambda text, paths: "对话框里还有你没发的半句，先发出去或清掉再展开。"
    home._prompt.set_text("帮我看看这份合同")                             # noqa: SLF001
    home._prompt.add_paths(["D:/x/合同.pdf"])                            # noqa: SLF001
    home._prompt._on_expand()                                          # noqa: SLF001
    assert home._prompt.text() == "帮我看看这份合同"                      # noqa: SLF001
    assert home._prompt.paths() == ["D:/x/合同.pdf"]                    # noqa: SLF001
    assert "没发的半句" in home._note.text() and not home._note.isHidden()  # noqa: SLF001


@pytest.mark.parametrize("returned", ["", None])
def test_expand_that_went_through_clears_the_box(home, returned) -> None:
    home.ai_expander = lambda text, paths: returned
    home._prompt.set_text("接着写")                                      # noqa: SLF001
    home._prompt.add_paths(["D:/x/料单.xls"])                            # noqa: SLF001
    home._prompt._on_expand()                                          # noqa: SLF001
    assert home._prompt.text() == "" and home._prompt.paths() == []    # noqa: SLF001


def test_refused_send_with_attachments_keeps_both(home) -> None:
    home.ai_submitter = lambda text, paths: "明言AI 正在回答上一个问题，等它答完再发。"
    home._prompt.set_text("读一下")                                      # noqa: SLF001
    home._prompt.add_paths(["D:/x/合同.pdf"])                            # noqa: SLF001
    home._prompt._on_send()                                            # noqa: SLF001
    assert home._prompt.text() == "读一下" and home._prompt.paths() == ["D:/x/合同.pdf"]  # noqa: SLF001


# ---------------------------------------------------------------- #4 挑单小窗：回车 = 就用高亮的那一单

def _picker():
    from ui.widgets.order_picker_dialog import OrderPickerDialog

    orders = [{"id": 1, "contract_no": "JX-A1", "project_name": "甲", "customer": "米兰之窗"},
              {"id": 2, "contract_no": "JX-B2", "project_name": "乙", "customer": "冠鲁"}]
    dlg = OrderPickerDialog(orders, None, confirm_text="导出合同")
    dlg.show()
    _app.processEvents()
    return dlg


def test_enter_in_the_search_box_picks_the_highlighted_order() -> None:
    dlg = _picker()
    try:
        dlg._search.setText("B2")                                      # noqa: SLF001
        QTest.keyClick(dlg._search, Qt.Key.Key_Return)                 # noqa: SLF001
        assert dlg.result() == QDialog.DialogCode.Accepted, "回车点下去的是「取消」"
        assert (dlg.chosen() or {}).get("id") == 2
    finally:
        dlg.close()


def test_enter_in_the_list_picks_the_highlighted_order() -> None:
    dlg = _picker()
    try:
        dlg._list.setCurrentRow(1)                                     # noqa: SLF001
        QTest.keyClick(dlg._list, Qt.Key.Key_Return)                   # noqa: SLF001
        assert dlg.result() == QDialog.DialogCode.Accepted
        assert (dlg.chosen() or {}).get("id") == 2
    finally:
        dlg.close()


def test_enter_with_nothing_highlighted_does_nothing() -> None:
    dlg = _picker()
    try:
        dlg._search.setText("对不上的字")                                  # noqa: SLF001
        QTest.keyClick(dlg._search, Qt.Key.Key_Return)                 # noqa: SLF001
        assert dlg.isVisible() and dlg.chosen() is None, "没有高亮的单，回车不该关窗"
    finally:
        dlg.close()


# ---------------------------------------------------------------- #5 / #24 / #36 知识库页的参数

def _seed_kb() -> list[int]:
    from bll.store import db

    conn = db.connect()
    try:
        conn.execute("INSERT INTO kb_entries(kind, title, body, action_json)"
                     " VALUES('note', '老条目', '别被覆盖', '')")
        conn.execute("INSERT INTO kb_entries(kind, title, body, action_json)"
                     " VALUES('note', '中空玻璃', '充氩气要写进加工要求', '')")
        conn.commit()
        return [int(r["id"]) for r in conn.execute("SELECT id FROM kb_entries ORDER BY id")]
    finally:
        conn.close()


def _kb_page():
    from activity.kb_activity import KbActivity

    page = KbActivity()
    page.refresh()
    return page


def _kb_rows() -> list[tuple]:
    from bll.store import db

    conn = db.connect()
    try:
        return [(int(r["id"]), r["title"], r["body"])
                for r in conn.execute("SELECT id, title, body FROM kb_entries ORDER BY id")]
    finally:
        conn.close()


def test_add_kb_opens_a_blank_editor_so_saving_inserts(home) -> None:
    first, _second = _seed_kb()
    page = _kb_page()
    i = next(k for k, r in enumerate(page._rows) if int(r["id"]) == first)  # noqa: SLF001
    page._load_row(i)                                                  # noqa: SLF001 - 人点过条目 1
    assert page._editing_id == first                                   # noqa: SLF001

    said = page.on_enter({"focus": "new"})
    assert page._editing_id is None, "还在编辑条目 1，保存就把它覆盖了"   # noqa: SLF001
    assert page._title.text() == "" and page._body.toPlainText() == ""  # noqa: SLF001
    # 回给 AI 的那句要说出编辑区是空的（措辞归知识库页，2026-09-28 起是「编辑区已清空」）
    assert "清空" in said or "新建" in said
    page._title.setText("新条目")                                        # noqa: SLF001
    page._body.setPlainText("新正文")                                    # noqa: SLF001
    page._save()                                                       # noqa: SLF001
    rows = _kb_rows()
    assert (first, "老条目", "别被覆盖") in rows, "老条目被覆盖了"
    assert len(rows) == 3


def test_add_kb_can_prefill_the_new_entry() -> None:
    _seed_kb()
    page = _kb_page()
    said = page.apply_params({"focus": "new", "kind": "action", "title": "月底对账",
                              "body": "把本月的任务单和料单对一遍"})
    assert page._editing_id is None                                    # noqa: SLF001
    assert page._kind.currentData() == "action"                        # noqa: SLF001
    assert page._title.text() == "月底对账"                               # noqa: SLF001
    assert "已经填好" in said


def test_kb_keyword_and_entry_id_locate_the_entry() -> None:
    _first, second = _seed_kb()
    page = _kb_page()
    said = page.on_enter({"keyword": "充氩气", "entry_id": second})
    assert page._search.text() == "充氩气"                                # noqa: SLF001
    assert [int(r["id"]) for r in page._rows] == [second]              # noqa: SLF001
    assert page._editing_id == second, "Ctrl+K 点中的那一条没装进编辑区"  # noqa: SLF001
    assert page._title.text() == "中空玻璃"                               # noqa: SLF001
    assert "已选中条目" in said


def test_kb_entry_id_alone_clears_a_stale_search() -> None:
    first, _second = _seed_kb()
    page = _kb_page()
    page._search.setText("充氩气")                                        # noqa: SLF001 - 上一回留下的
    page.refresh()
    page.apply_params({"entry_id": first})
    assert page._search.text() == ""                                   # noqa: SLF001
    assert page._editing_id == first                                   # noqa: SLF001


def test_kb_missing_entry_is_said(monkeypatch) -> None:
    _seed_kb()
    page = _kb_page()
    said = page.apply_params({"entry_id": 99999})
    assert "没有编号 99999" in said

    from bll.store import db

    def boom(*a, **k):
        raise OSError("还没登录公司账号")

    monkeypatch.setattr(db, "connect", boom)
    said = page.apply_params({"entry_id": 1})
    assert "列不出条目" in said and "还没登录公司账号" in said and "没有编号" not in said


def test_kb_without_known_params_falls_back_to_the_base_sentence() -> None:
    page = _kb_page()
    assert page.apply_params({"focus": "别的"}) == f"已打开「{page.page_title}」页"


# ---------------------------------------------------------------- #6 首页数字项写坏了也建得起来

@pytest.mark.parametrize("width, lines, want_width, want_lines", [
    ("1120px", "六", 1120, 6),
    (10 ** 12, 10 ** 12, 4000, 20),
    (-5, -5, 600, 2),
    (float("inf"), float("nan"), 1120, 6),
    (True, [3], 1120, 6),
    ("900", 4, 900, 4),
])
def test_malformed_home_numbers_never_break_the_page(monkeypatch, width, lines,
                                                     want_width, want_lines) -> None:
    from activity import home_actions
    from activity.home_activity import HomeActivity
    from bll import config as cfg

    monkeypatch.setattr(cfg, "load_ui_config", lambda: {
        "home": {"column_max_width": width, "prompt_max_lines": lines}})
    assert home_actions.home_int("column_max_width") == want_width
    assert home_actions.home_int("prompt_max_lines") == want_lines
    page = HomeActivity()                                              # 原先这一步就抛，程序起不来
    assert page._prompt._max_lines == want_lines                       # noqa: SLF001


# ---------------------------------------------------------------- #9 卡片回车也按

def test_quick_action_card_activates_on_return_and_enter() -> None:
    from ui.widgets.quick_action_card import QuickActionCard

    card = QuickActionCard("k", "导出合同", "contract")
    hits = []
    card.clicked.connect(lambda *_: hits.append(1))
    QTest.keyClick(card, Qt.Key.Key_Return)
    QTest.keyClick(card, Qt.Key.Key_Enter, Qt.KeyboardModifier.KeypadModifier)
    assert hits == [1, 1]
    repeat = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier,
                       "", True)
    QApplication.sendEvent(card, repeat)
    assert hits == [1, 1], "按住不放的自动重复不算"
    QTest.keyClick(card, Qt.Key.Key_Space)
    assert hits == [1, 1, 1], "空格照旧"


# ---------------------------------------------------------------- #10 / #31 / #41 模板与代码缺省同值

def test_ui_template_sections_equal_the_code_defaults() -> None:
    from activity.home_actions import HOME_DEFAULT
    from activity.main_window import SIDEBAR_DEFAULT
    from bll.config import load_ui_template
    from ui.widgets.quick_switcher import SEARCH_DEFAULT

    template = load_ui_template()
    assert template.get("home") == HOME_DEFAULT
    assert template.get("search") == SEARCH_DEFAULT
    assert template.get("sidebar") == SIDEBAR_DEFAULT
    assert template.get("ui_version") == 2, "版本行不许动"
    assert template.get("eye", {}).get("panel"), "原有的段一格都不许丢（eye.tips 2026-09-25 随「眼睛不说话」删了）"


# ---------------------------------------------------------------- #8 / #37 kb_add 不再指向索引栏

def test_kb_add_points_at_the_switcher_not_the_retired_index() -> None:
    from bll.ai.tools import TOOLS
    from bll.store import db

    spec = TOOLS["kb_add"]
    assert "索引栏" not in spec.description and "Ctrl+K" in spec.description
    conn = db.connect()
    try:
        said = spec.handler(conn, {"kind": "action", "title": "看报价", "body": "打开报价页",
                                   "page": "pricing"})
    finally:
        conn.close()
    assert "已绑定到「pricing」页" in said
    assert "索引栏" not in said and "Ctrl+K" in said and "常用功能" in said
