"""三处看得见的入口（2026-11-19）。

用户原话：「现在依然没法折叠资源界面的预览功能，依然没有一个显目的按钮让使用者把合同录入erp，依然没有在整理界面里面
新建云文件夹然后把所有文件放进去的功能。」

查下来三样都在代码里，只是找不到：合同预览只能点标题前那枚小箭头收；「录进 ERP」只在右键里；新建文件夹藏在挑文件夹那一扇的
第三颗键里。现在：
- 合同预览那一行最右边一颗写着字的「收起预览 / 展开预览」（`doc_preview_view._fold_btn`）；
- 资源页文件夹那一行一颗主色「录进 ERP」（`orders_activity.push_folder_to_erp`）、整理页「转出来的文件」下面一颗
  （`format_activity.push_product_to_erp`）；2026-11-20 起只录这一单「已制合同」里的合同：直连 ERP 的厂整理页那颗不摆，
  资源页那颗只认已制合同；
- 整理页放文件夹那颗键点了先弹三项：存进本单 / 存进已有文件夹 / 新建文件夹（2026-11-23 起是并成一颗的「存进文件夹」，
  `build_folder_menu`；原先中间「放进云文件夹」叫 放进本单 / 放进已有文件夹 / 新建文件夹）。
离屏、临时库、零联网（ERP 那几条只到「交给 erp_flow」为止，读 ERP 那一段在 test_erp_push_ui_offscreen 里）。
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
from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.store import db  # noqa: E402
from bll.widgets import erp_text  # noqa: E402
from bll.widgets import format_text as ft  # noqa: E402
from tests.inbox_builders import add_file, add_material, add_order  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _settle(n: int = 6) -> None:
    for _ in range(n):
        _app.processEvents()


def _txt(path: Path, text: str = "一") -> Path:
    path.write_text(text, encoding="utf-8")
    return path


# ================================================================ 合同预览：收起 / 展开那颗键


@pytest.fixture
def orders_page(monkeypatch, tmp_path):
    from activity import inbox_board

    db_path = str(tmp_path / "entry.db")
    real = db.connect
    monkeypatch.setattr(db, "connect", lambda p=None: real(db_path))
    conn = real(db_path)
    oid = add_order(conn, order_no="", project="歇甲庄")
    fid = add_file(conn, oid, "A料单.xls", doc_kind="material_list")
    add_material(conn, oid, fid, [("6钢+12A+6钢", 1200, 800)])
    conn.close()
    monkeypatch.setattr(inbox_board, "AUTO", False)
    from activity.orders_activity import OrdersActivity

    p = OrdersActivity()
    p._exec_dialogs = False          # noqa: SLF001
    p._confirm_dialogs = False       # noqa: SLF001
    p.oid = oid
    p.resize(1200, 820)
    p.show()
    yield p
    p.inbox_board.shutdown()
    p.contract_drafts.shutdown()
    p.deleteLater()
    _app.processEvents()


def _enter(page) -> None:
    page.refresh()
    page.enter_folder(page.oid)
    _settle()


def test_the_preview_has_a_labelled_fold_button(orders_page) -> None:
    from bll.inbox import doc_preview as dp
    from ui.widgets import fold_bar

    page = orders_page
    _enter(page)
    page._preview_build(force=True)        # noqa: SLF001
    _settle()
    view = page._preview_view              # noqa: SLF001
    btn = view._fold_btn                   # noqa: SLF001
    assert not btn.isHidden() and btn.text() == dp.FOLD_HIDE
    open_files, _ = page._files_split.sizes()   # noqa: SLF001
    btn.click()
    _settle()
    assert view._fold.folded() and view._table.isHidden()                    # noqa: SLF001
    assert btn.text() == dp.FOLD_SHOW and not btn.isHidden(), "收着时那颗键还在、换成「展开预览」"
    assert page._files_split.sizes()[0] > open_files, "文件那一块拿到让出来的高度"   # noqa: SLF001
    assert fold_bar.remembered("orders.preview") is True
    btn.click()
    _settle()
    assert not view._fold.folded() and btn.text() == dp.FOLD_HIDE
    assert fold_bar.remembered("orders.preview") is False
    assert btn.minimumWidth() >= max(btn.sizeHint().width(), 1), "两个名字换来换去键不跳"


# ================================================================ 资源页文件夹那一行「录进 ERP」


def _erp_on(monkeypatch, on: bool = True) -> None:
    import bll.erp_web

    monkeypatch.setattr(bll.erp_web, "configured_url", lambda *a, **k: "https://erp.example.invalid/" if on else "")


def test_the_folder_button_shows_only_with_an_erp_address(orders_page, monkeypatch) -> None:
    page = orders_page
    _erp_on(monkeypatch, False)
    page._apply_features()                 # noqa: SLF001
    assert page._erp_btn.isHidden()        # noqa: SLF001
    _erp_on(monkeypatch, True)
    page._apply_features()                 # noqa: SLF001
    assert not page._erp_btn.isHidden() and page._erp_btn.text() == erp_text.PUSH_TITLE   # noqa: SLF001
    assert page._erp_btn.objectName() == "orderErpBtn"                       # noqa: SLF001 - 同「导出订单/合同」那一身


def test_the_folder_button_says_why_when_nothing_can_be_pushed(orders_page, monkeypatch) -> None:
    page = orders_page
    _erp_on(monkeypatch)
    _enter(page)
    assert page.push_folder_to_erp() == erp_text.NO_FINAL
    assert page._hint.text() == erp_text.NO_FINAL                            # noqa: SLF001


def test_only_final_contracts_count_as_something_to_push(orders_page, monkeypatch) -> None:
    """2026-11-20 用户：「改成已制合同里面放了最终合同以后才能录入erp就行了」——存着的待录入单、审单详情里转好的合同草稿
    都不再算能录的；已制合同里没有就不录。"""
    from bll import erp_entry

    page = orders_page
    _erp_on(monkeypatch)
    conn = db.connect()
    erp_entry.save(conn, page.oid, {"status": "pending", "layout": "contract", "source_file": "转出来的合同.xlsx",
                                    "items": [{"glass_no": "A-1"}]})
    conn.close()
    _enter(page)
    monkeypatch.setattr(page.erp_flow(), "start", lambda *a, **k: pytest.fail("不是已制合同不录"))
    monkeypatch.setattr(page, "_ask_erp_source", lambda labels: pytest.fail("没有能录的，不问"))
    assert page.push_folder_to_erp() == erp_text.NO_FINAL


def test_one_final_contract_is_pushed_straight_away(orders_page, monkeypatch) -> None:
    page = orders_page
    _erp_on(monkeypatch)
    conn = db.connect()
    add_file(conn, page.oid, "员工合同.xlsx", doc_kind="contract_final")
    conn.close()
    _enter(page)
    seen = []
    monkeypatch.setattr(page, "_erp_push_final", lambda rows: seen.append(rows) or "取回来读")
    monkeypatch.setattr(page, "_ask_erp_source", lambda labels: pytest.fail("只有一份不问"))
    assert page.push_folder_to_erp() == "取回来读"
    assert len(seen) == 1 and seen[0][0]["name"] == "员工合同.xlsx"


def test_several_final_contracts_ask_which_one(orders_page, monkeypatch) -> None:
    page = orders_page
    _erp_on(monkeypatch)
    conn = db.connect()
    add_file(conn, page.oid, "第一版合同.xlsx", doc_kind="contract_final")
    add_file(conn, page.oid, "改过的合同.xlsx", doc_kind="contract_final")
    conn.close()
    _enter(page)
    asked = []
    pushed = []
    # 2026-12-14 起挑的那一扇能勾几份、点「各录一张」或「合成一张录」（`ErpFinalsDialog`）；只勾一份同原先挑一份
    monkeypatch.setattr(page, "_ask_erp_sources", lambda labels, checked=(): asked.append(labels) or ([1], "each"))
    monkeypatch.setattr(page, "_erp_push_final", lambda rows: pushed.append(rows) or "取回来读")
    page.push_folder_to_erp()
    assert asked == [[erp_text.final_label("改过的合同.xlsx"), erp_text.final_label("第一版合同.xlsx")]]
    assert pushed and pushed[0][0]["name"] == "第一版合同.xlsx"


def test_cancelling_the_choice_records_nothing(orders_page, monkeypatch) -> None:
    page = orders_page
    _erp_on(monkeypatch)
    conn = db.connect()
    add_file(conn, page.oid, "第一版合同.xlsx", doc_kind="contract_final")
    add_file(conn, page.oid, "改过的合同.xlsx", doc_kind="contract_final")
    conn.close()
    _enter(page)
    monkeypatch.setattr(page.erp_flow(), "start", lambda *a, **k: pytest.fail("取消了不录"))
    monkeypatch.setattr(page, "_erp_push_final", lambda rows: pytest.fail("取消了不录"))
    assert page.push_folder_to_erp() == erp_text.NOT_PICKED                  # 离屏 `_ask_erp_source` 回 None = 取消


def test_a_number_typed_by_hand_no_longer_stops_the_folder_button(orders_page, monkeypatch) -> None:
    """2026-12-12 起一个文件夹几份已制合同各录一次：文件夹上有订单号（人手填的）不再在这一颗键上拦，那一份交给「录进 ERP」
    那一串，在那一串里问「录成新单？」（见下一条）。"""
    from bll.store import order_ops

    page = orders_page
    _erp_on(monkeypatch)
    conn = db.connect()
    add_file(conn, page.oid, "员工合同.xlsx", doc_kind="contract_final")
    order_ops.set_order_no(conn, page.oid, "JX261119001")
    conn.close()
    _enter(page)
    seen = []
    monkeypatch.setattr(page, "_erp_push_final", lambda rows: seen.append(rows) or "取回来读")
    assert page.push_folder_to_erp() == "取回来读"
    assert [r["name"] for r in seen[0]] == ["员工合同.xlsx"]


def test_the_shared_flow_asks_before_making_a_new_order_for_a_folder_with_a_number(monkeypatch, tmp_path) -> None:
    """已制合同右键、文件夹那一行的键、明言AI 都走 `ErpPushFlow.start`：文件夹上有认不出是哪一份已制合同录出来的号
    （人手填的），读 ERP 之前先问「照样把「…」录成一张新单？」（不让人挑完一整窗才知道），取消什么都不录；
    点「录成新单」才读 ERP（2026-12-12，取代原先「有订单号就停」）。"""
    from activity.erp_push_flow import ErpPushFlow
    from bll.erp_api import account
    from bll.erp_api import session as erp_session
    from PySide6.QtWidgets import QLabel

    db_path = str(tmp_path / "flow.db")
    real = db.connect
    monkeypatch.setattr(db, "connect", lambda p=None: real(db_path))
    conn = real(db_path)
    oid = add_order(conn, order_no="JX261119002", project="甲")
    fid = add_file(conn, oid, "员工合同.xlsx", doc_kind="contract_final")
    conn.close()
    _erp_on(monkeypatch)
    monkeypatch.setattr(account, "saved", lambda host, account=None: "2026017")
    monkeypatch.setattr(erp_session, "open_session", lambda **k: pytest.fail("问过之前不该连 ERP"))
    said = []

    class _Page:
        _exec_dialogs = False

        def dialog_parent(self):
            return None

    flow = ErpPushFlow(_Page(), said.append)
    draft = {"items": [{"glass_no": "A"}], "source_file": "员工合同.xlsx"}
    flow.start(oid, draft, final_id=fid)
    assert flow.last_dialog is None
    body = flow.last_numbered.findChild(QLabel, "confirmBody").text()
    assert body == erp_text.numbered_question("JX261119002", "员工合同.xlsx")
    assert flow.last_numbered._ok.text() == erp_text.NUMBERED_OK                          # noqa: SLF001

    def opened(**_k):
        raise erp_session.ErpError("ERP 连不上。")

    monkeypatch.setattr(erp_session, "open_session", opened)
    flow.numbered_go()                                    # 人点了「录成新单」：照样读 ERP（这里 ERP 连不上，说原因）
    assert said[-1] == "没有录进 ERP：ERP 连不上。"
    flow.numbered_go()                                    # 点过的那一问不再走第二遍
    assert len([s for s in said if s.startswith("没有录进")]) == 1


# ================================================================ 整理页：「放进云文件夹」三项、「录进 ERP」那颗键


@pytest.fixture
def format_page(monkeypatch, tmp_path):
    db_path = str(tmp_path / "fmt.db")
    real = db.connect
    monkeypatch.setattr(db, "connect", lambda p=None: real(db_path))
    from activity.format_activity import FormatActivity

    p = FormatActivity()
    p._exec_dialogs = False        # noqa: SLF001
    p.refresh()
    p.show()
    _app.processEvents()
    yield p
    from tests.probes_pages import wait_workers

    wait_workers(p)
    p.close()
    p.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_the_folder_menu_lists_three_ways(format_page, tmp_path) -> None:
    page = format_page
    page.open_paths([str(_txt(tmp_path / "甲.txt"))])
    acts = page.build_folder_menu().actions()
    assert [a.text() for a in acts] == [ft.PRODUCTS_INTO_ORDER, ft.PRODUCTS_INTO_EXISTING, ft.TO_FOLDER_NEW]
    assert not acts[0].isEnabled(), "没有当前单：「存进本单」灰着"
    assert acts[1].isEnabled() and acts[2].isEnabled()
    assert page.show_folder_menu() is not None, "离屏只建不弹"


def test_a_confirmed_only_account_has_no_new_folder_item(format_page, monkeypatch) -> None:
    from bll.auth import limits

    monkeypatch.setattr(limits, "confirmed_only", lambda *a, **k: True)
    assert ft.TO_FOLDER_NEW not in [a.text() for a in format_page.build_folder_menu().actions()]


def test_new_folder_from_the_menu_skips_the_picker(format_page, tmp_path, monkeypatch) -> None:
    page = format_page
    page.open_paths([str(_txt(tmp_path / "甲.txt"))])
    monkeypatch.setattr(page, "_ask_folder", lambda *a: pytest.fail("「新建文件夹」直接填几格，不先挑一单"))
    monkeypatch.setattr(page, "_ask_new_folder", lambda customers: {
        "customer": "菜单新建客户", "order_no": "", "project_name": "五号楼", "order_date": "2026-11-19",
        "delivery_date": ""})
    said = page._on_save_to_folder("new")                     # noqa: SLF001
    assert said.startswith("已新建一单（订单号未提供）。")
    conn = db.connect()
    try:
        oid = int(conn.execute("SELECT id FROM orders WHERE customer = ?", ("菜单新建客户",)).fetchone()["id"])
        assert conn.execute("SELECT COUNT(*) FROM files WHERE order_id = ?", (oid,)).fetchone()[0] == 1
    finally:
        conn.close()
    assert page.order_context()["order_id"] == oid


def test_existing_from_the_menu_only_picks_a_folder(format_page, tmp_path, monkeypatch) -> None:
    """「存进已有文件夹」只挑一单：新建是菜单里另一项，那一扇不摆第三颗键、也不弹新建那几格。"""
    page = format_page
    page.open_paths([str(_txt(tmp_path / "甲.txt"))])
    monkeypatch.setattr(page, "_ask_folder", lambda orders, current: ("cancel", None))
    monkeypatch.setattr(page, "_ask_new_folder", lambda customers: pytest.fail("挑已有的不弹新建那一扇"))
    assert page._on_save_to_folder("existing") == ft.SAVE_CANCELLED   # noqa: SLF001


def test_into_this_order_puts_the_box_into_the_current_order(format_page, tmp_path) -> None:
    from bll.store import order_ops

    page = format_page
    conn = db.connect()
    oid, _ = order_ops.create_order(conn, customer="本单客户", project_name="六号楼")
    conn.close()
    page.context_provider = lambda: {"order_id": oid}
    page.open_paths([str(_txt(tmp_path / "甲.txt")), str(_txt(tmp_path / "乙.txt", "乙"))])
    acts = page.build_folder_menu().actions()
    assert acts[0].isEnabled(), "有当前单：「存进本单」亮着"
    said = page._save_to_current()                            # noqa: SLF001
    assert "已处理 2 份文件" in said
    conn = db.connect()
    try:
        assert conn.execute("SELECT COUNT(*) FROM files WHERE order_id = ?", (oid,)).fetchone()[0] == 2
    finally:
        conn.close()


def test_into_this_order_without_one_says_so(format_page, tmp_path) -> None:
    page = format_page
    page.context_provider = lambda: {}
    page.open_paths([str(_txt(tmp_path / "甲.txt"))])
    assert page._save_to_current() == "没有当前单，没有存进文件夹。"   # noqa: SLF001


def test_the_format_page_has_no_erp_button_any_more(format_page) -> None:
    """整理页「录入 ERP」那颗键（2026-11-19，给 ERP 助手插件存待录入单）随插件弃用 2026-12-09 删了：
    录进 ERP 只在资源页录这一单「已制合同」里的合同。"""
    assert not hasattr(format_page, "_erp_btn") and not hasattr(format_page, "push_product_to_erp")


def test_the_folder_menu_is_in_the_selftest_menu_gate() -> None:
    import inspect

    import main

    assert '"show_folder_menu"' in inspect.getsource(main.selftest_menu_targets)
