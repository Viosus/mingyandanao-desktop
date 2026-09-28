"""接单页（2026-09-24 起叫资源页）2026-09-08 三条（离屏）：双击进文件夹、检索栏可折叠、没有号的单也能换号。

用户原话：
1. 「双击订单，并没有自动跳转到对应的图纸与合同界面」（那个页签 2026-09-11 改名叫「文件」）；
2. 「"拖入上传…"、"共44个订单，但…"、"没有锁定客户或单号…"、"2/5步已完成…" 此类提示全部删掉，
   检索栏做成可折叠，折叠到只剩已填写的筛选项」；
3. 「未提供的单号没法正常更换」。

第 3 条的根因锁在这里：`current_order_id()` 原先只认合同号框里的文本，而 `contract_no` 为空的单
（A 列显示「未提供」）根本填不进那个框，于是换号 / 填单据号 / 删除 / 导出全都对它失效。
2026-09-11 用户第 1 条把这一类单从源头去掉了（刷新时自动补 LS 临时号）。2026-09-08 为它加的
「点中的行即当前单」2026-09-28 拿掉了（用户：单击不许有任何后台动作）——补号万一失败，那一单靠
**点进它的文件夹**成为当前单，照样换得了号，不会被锁在系统外面。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])

_NO_COL = 0


def _page(monkeypatch, tmp_path, *, unnumbered: bool = False):
    from bll.store import db as db_mod

    db_path = str(tmp_path / "ui0908.db")
    db_mod.connect(db_path).close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))

    conn = real(db_path)
    conn.execute("INSERT INTO orders(contract_no, customer, project_name) VALUES('JX-1','冠鲁','歇甲庄')")
    # 第二单：unnumbered=True 时模拟「插件/老数据直接写库、没有合同号」那一类（刷新时会被补号）
    conn.execute("INSERT INTO orders(contract_no, customer, project_name) VALUES(?,'别家','项目二')",
                 ("" if unnumbered else "JX-2",))
    conn.commit()
    conn.close()

    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    page._exec_dialogs = False        # noqa: SLF001
    page._confirm_dialogs = False     # noqa: SLF001
    page.refresh()
    return page


def _row_of(page, no: str) -> int:
    t = page._orders_table  # noqa: SLF001
    for r in range(t.rowCount()):
        if t.item(r, _NO_COL).text() == no:
            return r
    raise AssertionError(f"订单表里没有「{no}」")


# ---------------------------------------------------------------- 第 1 条：双击跳转

def test_double_click_jumps_to_files_tab(monkeypatch, tmp_path) -> None:
    """2026-09-24 改版起双击 = 进这一单的文件夹，停在「文件」页签（原来是跳到「文件」页签）。"""
    page = _page(monkeypatch, tmp_path)
    assert page.current_section() == "orders" and page.folder_key() is None
    page._on_order_row_activated(_row_of(page, "JX-1"), 0)   # noqa: SLF001
    oid = page._order_index["JX-1"]                          # noqa: SLF001
    assert page.current_section() == "files" and page.folder_key() == oid
    assert page.current_order_no() == "JX-1"                 # 跳过去的同时锁定了这一单


def test_order_without_a_number_gets_an_ls_one_on_refresh(monkeypatch, tmp_path) -> None:
    """2026-09-11 用户第 1 条：没有合同号的单一刷新就自动补一个 LS 临时号，一号一单。"""
    page = _page(monkeypatch, tmp_path, unnumbered=True)
    nos = [page._orders_table.item(r, _NO_COL).text()           # noqa: SLF001
           for r in range(page._orders_table.rowCount())]       # noqa: SLF001
    assert "未提供" not in nos
    ls = [n for n in nos if n.startswith("LS")]
    assert len(ls) == 1 and len(set(nos)) == len(nos)           # 补了号，且没有两单同号
    assert "自动补上临时号" in page._hint.text()                 # noqa: SLF001 - 号不许自己悄悄冒出来

    # 幂等：再刷一次不会再补、也不会换号
    page.refresh()
    again = [page._orders_table.item(r, _NO_COL).text()         # noqa: SLF001
             for r in range(page._orders_table.rowCount())]     # noqa: SLF001
    assert sorted(again) == sorted(nos)
    assert page._hint.text() == ""                              # noqa: SLF001

    # 补出来的号就是个正常合同号：双击进得去，也认得出当前单
    page._on_order_row_activated(_row_of(page, ls[0]), 0)       # noqa: SLF001
    assert page.current_section() == "files"
    assert page.folder_key() == page._order_index[ls[0]]        # noqa: SLF001
    assert page.current_order_no() == ls[0]


# ---------------------------------------------------------------- 第 2 条：提示删光 + 检索栏折叠

def test_no_standing_hints_on_refresh(monkeypatch, tmp_path) -> None:
    page = _page(monkeypatch, tmp_path)
    assert page._hint.text() == ""            # noqa: SLF001 - 不再念「共 N 个订单…」
    assert page._bar.isHidden()               # noqa: SLF001 - 不再弹「但还没有导入任何单据」
    assert page._ledger_note.text() == ""     # noqa: SLF001 - 不再念「没有锁定客户或单号」
    assert page._orders_note.text() == ""     # noqa: SLF001 - 没筛选就不说话
    assert not hasattr(page, "_drop_hint")    # 「拖入上传：…」那一行已删（功能仍在）


def test_drag_drop_still_works_without_the_banner(monkeypatch, tmp_path) -> None:
    """提示删了，拖入上传本身不能跟着没（用户当初就是因为找不到才要加提示的）。"""
    page = _page(monkeypatch, tmp_path)
    assert page.acceptDrops()
    assert hasattr(page, "dropEvent") and hasattr(page, "eventFilter")


def test_filter_bar_collapses_to_filled_fields_only(monkeypatch, tmp_path) -> None:
    page = _page(monkeypatch, tmp_path)
    page.show()                               # 折叠靠 setVisible，要有顶层窗口才反映得出来
    try:
        # 缺省折叠：一个字都没填 → 八个筛选框全藏起来
        assert page._filters_collapsed         # noqa: SLF001
        assert all(not w.isVisible() for w in page._filter_widgets)  # noqa: SLF001
        assert page._collapse_btn.text() == "展开筛选"          # noqa: SLF001

        # 填了的留下，空的仍然藏着
        page._f_customer.setText("冠鲁")       # noqa: SLF001
        page._apply_filter_collapse()          # noqa: SLF001
        assert page._f_customer.isVisible() and not page._f_project.isVisible()  # noqa: SLF001
        assert "1" in page._collapse_btn.text()                # noqa: SLF001 - 折起来也看得出填了几项

        # 展开 → 全部露出来
        page._toggle_filters()                 # noqa: SLF001
        assert all(w.isVisible() for w in page._filter_widgets)         # noqa: SLF001
        assert page._collapse_btn.text() == "收起筛选"          # noqa: SLF001
    finally:
        page.hide()


def test_filtered_view_still_says_it_is_filtered(monkeypatch, tmp_path) -> None:
    """删提示不能删掉「这张表是筛过的」——空表和「订单丢了」长得一样，这是安全线。"""
    page = _page(monkeypatch, tmp_path)
    page._f_customer.setText("不存在的客户")   # noqa: SLF001
    page.refresh()
    assert page._orders_table.rowCount() == 0  # noqa: SLF001
    assert "筛选" in page._orders_note.text()  # noqa: SLF001


def test_stage_footer_only_speaks_when_blocked() -> None:
    """底栏不再挂「2/5 步已完成 · 当前：…」；卡住时才说一句（不说会被当成没生效）。"""
    from bll.workflow.stages import StageState
    from ui.widgets.stage_footer import StageFooter

    footer = StageFooter()
    ok = [StageState("intake", "接单", state="done"),
          StageState("format", "格式", state="active", detail="还有 2 张没核对。")]
    footer.set_states(ok)
    assert footer._text.text() == ""                       # noqa: SLF001

    blocked = [StageState("intake", "接单", state="done"),
               StageState("check", "核对", state="blocked", detail="有 3 条错误没处理。")]
    footer.set_states(blocked)
    assert "核对" in footer._text.text() and "3 条错误" in footer._text.text()  # noqa: SLF001


# ------------------------------------------------------- 第 3 条：点进去的那一单就能换号

def test_an_order_you_opened_can_be_renamed(monkeypatch, tmp_path) -> None:
    page = _page(monkeypatch, tmp_path)
    # 没有当前单：如实拒绝，并说清为什么没有
    said = page.rename_current_order("LS-NEW")
    assert "没有当前单，合同号没换" in said and "文件夹" in said
    assert "点中" not in said and "再点" not in said and "先选一单" not in said

    page._on_order_row_activated(_row_of(page, "JX-2"), 0)   # noqa: SLF001 - 双击那一行
    assert page.current_order_id() is not None, "点进去的那一单就是当前单"

    said = page.rename_current_order("LS260908001")
    assert "LS260908001" in said
    assert page.current_order_no() == "LS260908001"
    assert _row_of(page, "LS260908001") >= 0                # 表里那一行已经换成新号


def test_an_unnumbered_order_you_opened_can_be_given_a_number(monkeypatch, tmp_path) -> None:
    """没有合同号的单（补号失败那种）填不进合同号框，点进它的文件夹照样能换号。"""
    page = _page(monkeypatch, tmp_path, unnumbered=True)
    oid = next(int(o["id"]) for o in page._order_rows if o["customer"] == "别家")  # noqa: SLF001
    page.enter_folder(oid)
    assert page.current_order_id() == oid
    said = page.rename_current_order("LS260908003")
    assert "LS260908003" in said and page.current_order_no() == "LS260908003"


def test_renaming_from_the_right_click_menu_leaves_the_current_order_alone(monkeypatch, tmp_path) -> None:
    """订单右键「换合同号」按那一行的 id 换（2026-09-28）：不进文件夹、不定当前单、不往检索栏里写字。"""
    page = _page(monkeypatch, tmp_path)
    oid = page._order_index["JX-1"]                          # noqa: SLF001
    said = page.rename_order(oid, "LS260908002")
    assert "LS260908002" in said
    assert page.current_order_id() is None and page.folder_key() is None
    assert page._f_order_no.text() == ""                     # noqa: SLF001
    assert _row_of(page, "LS260908002") >= 0


def test_an_open_order_filtered_away_is_left_and_no_longer_current(monkeypatch, tmp_path) -> None:
    """开着的那一单被检索栏筛掉：退回列表、不再算当前单——看不见的单不许被误改。"""
    page = _page(monkeypatch, tmp_path)
    page.enter_folder(page._order_index["JX-2"])             # noqa: SLF001
    assert page.current_order_id() is not None

    page._f_customer.setText("冠鲁")                          # noqa: SLF001 - 把它筛出视野
    page.refresh()
    assert page.folder_key() is None and page.current_order_id() is None
    assert "没有当前单，合同号没删" in page.delete_current_order()


def test_clear_filters_releases_the_search_box_lock_but_not_the_open_folder(monkeypatch, tmp_path) -> None:
    page = _page(monkeypatch, tmp_path)
    assert page.select_order("JX-2")
    assert page.current_order_id() is not None
    page._clear_filters()                                    # noqa: SLF001
    assert page.current_order_id() is None
    oid = page._order_index["JX-2"]                          # noqa: SLF001
    page.enter_folder(oid)
    page._clear_filters()                                    # noqa: SLF001 - 清的是筛选，不是把人从文件夹里赶出来
    assert page.current_order_id() == oid


def test_select_order_empty_releases_the_current_order(monkeypatch, tmp_path) -> None:
    """「取消当前单」：合同号框清空、开着的文件夹也退出来——之后一个当前单都没有。"""
    page = _page(monkeypatch, tmp_path)
    assert page.select_order("JX-2")
    assert page.current_order_id() is not None
    assert page.select_order("")
    assert page.current_order_id() is None
    page.enter_folder(page._order_index["JX-2"])             # noqa: SLF001
    assert page.select_order("")
    assert page.folder_key() is None and page.current_order_id() is None
