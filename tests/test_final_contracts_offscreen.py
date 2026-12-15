# -*- coding: utf-8 -*-
"""资源页文件夹里的「已制合同」页签（2026-10-19，离屏）与每日分析的定时器。

锁的：文件夹多一个页签「已制合同」（范围视图里藏着）；「放入已制合同」/ 停在这个页签上拖进来 = 登记档案（不解析）、
单据类型记成 contract_final、挂在这一单上；它不出现在「文件」页签里；收件箱卡片立刻写「完单」；
「文件」页签右键「放进已制合同」与「移出已制合同」只改单据类型；没有当前单时 show_section 如实说；
定时器只在到点时起线程、停了不再起。导入与收件箱那一轮在 `SYNC` 下当场跑完。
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

from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from activity import inbox_board  # noqa: E402
from bll.inbox import service  # noqa: E402
from tests.test_plain_text_ui import _pictograph_in  # noqa: E402
from tests.every_row import every_row

_app = QApplication.instance() or QApplication([])

_REQ = "1、精磨四边\n2、钢化打3C标+代码\n3、铁架裸片运至工地\n4、充氩气"


def _settle(n: int = 3) -> None:
    for _ in range(n):
        QApplication.processEvents()


def _page(monkeypatch, tmp_path):
    from bll.store import db as db_mod
    from tests.inbox_builders import add_contract, add_file, add_material, add_order

    db_path = str(tmp_path / "final.db")
    conn = db_mod.connect(db_path)
    oid = add_order(conn, contract_no="JX-F1", customer="山东冠鲁玻璃", project="歇甲庄")
    cf = add_file(conn, oid, "冠鲁合同.xls", doc_kind="contract")
    add_contract(conn, oid, cf, requirements=_REQ)
    mf = add_file(conn, oid, "冠鲁料单.xls", doc_kind="material_list")
    add_material(conn, oid, mf, [("6超白钢+12A+6超白钢", 1200, 2400)])
    conn.close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    monkeypatch.setattr(inbox_board, "AUTO", True)        # 收件箱那一轮当场跑（SYNC），卡片要换成「完单」
    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    page._exec_dialogs = False        # noqa: SLF001
    page._confirm_dialogs = False     # noqa: SLF001
    page.refresh()
    _settle()
    return page, oid, db_path


def _final_tab_visible(page) -> bool:
    from activity.orders_activity import _FOLDER_TABS

    return page._folder_tabs.isTabVisible(_FOLDER_TABS.index("final"))     # noqa: SLF001


def _kinds(db_path, name: str) -> list[tuple]:
    from bll.store import db as db_mod

    conn = db_mod.connect(db_path)
    try:
        return [tuple(r) for r in conn.execute("SELECT order_id, doc_kind FROM files WHERE src_path LIKE ?",
                                                (f"%{name}",))]
    finally:
        conn.close()


def test_the_folder_has_a_final_contract_tab_that_hides_in_scope_view(monkeypatch, tmp_path) -> None:
    page, oid, _db = _page(monkeypatch, tmp_path)
    try:
        # 已制合同排在审单详情后面（2026-12-07 起后面还有「外协」「返利明细」两个页签）
        titles = page.section_titles()
        assert titles[titles.index("审单详情") + 1:] == ["已制合同", "外协", "返利明细"]
        assert "没有当前单" in page.show_section("final") and "已制合同没打开" in page.show_section("已制合同")
        assert "已打开" in page.enter_folder(oid)
        assert _final_tab_visible(page)
        assert page.show_section("final").endswith("已切到「已制合同」页签") and page.current_section() == "final"
        assert page._final_note.text() == "没有已制合同"                      # noqa: SLF001
        texts = [page._final_note.text()] + [b.text() or b.accessibleName() for b in page._final_buttons]  # noqa: SLF001
        assert "放入已制合同" in texts and "移出已制合同" in texts
        assert not any(_pictograph_in(t) for t in texts)
        page.enter_scope_view()
        assert not _final_tab_visible(page)
    finally:
        page.close()


def test_putting_a_file_in_registers_it_as_final_contract_and_shows_done(monkeypatch, tmp_path) -> None:
    page, oid, db_path = _page(monkeypatch, tmp_path)
    try:
        page.enter_folder(oid)
        _settle()
        before = page.inbox_board.chip(oid)
        assert before[1] in (service.LEVEL_MISSING, service.LEVEL_IMPORTANT), before
        f = tmp_path / "开好的合同.xls"
        f.write_bytes(b"\xd0\xcf\x11\xe0" + b"\x00" * 64)       # 只登记不解析：内容是什么都行
        said = page.import_final_contracts([str(f)])
        assert said.startswith("已放入已制合同 1 份"), said
        _settle()
        assert _kinds(db_path, "开好的合同.xls") == [(oid, "contract_final")]
        assert page.current_section() == "final"
        assert [r["file_name"] for r in page._final_files] == ["开好的合同.xls"]           # noqa: SLF001
        assert page._final_table.rowCount() == 1 and page._final_note.text() == "共 1 份"   # noqa: SLF001
        assert "开好的合同.xls" not in [r["file_name"] for r in page._files], "成品合同不在「文件」页签里"  # noqa: SLF001
        chip = page.inbox_board.chip(oid)
        assert chip[:2] == ("完单", "done"), chip
        res = page.inbox_board.result(oid)
        assert res is not None and res.done and res.summary().startswith("完单")
        # 卡片模型上那张也换成了完单
        item = page._folder_model.item_for_key(oid) if hasattr(page._folder_model, "item_for_key") else None  # noqa: SLF001
        if item is not None:
            assert item.status == "完单" and item.status_level == "done"
    finally:
        page.close()


def test_dropping_on_the_final_tab_puts_files_there_not_into_customer_files(monkeypatch, tmp_path) -> None:
    from activity.orders_activity import _FOLDER_TABS

    page, oid, db_path = _page(monkeypatch, tmp_path)
    try:
        page.enter_folder(oid)
        page._folder_tabs.setCurrentIndex(_FOLDER_TABS.index("final"))      # noqa: SLF001
        f = tmp_path / "拖进来的合同.xlsx"
        f.write_bytes(b"PK\x03\x04" + b"\x00" * 32)
        page.on_files_dropped([str(f)])
        _settle()
        assert _kinds(db_path, "拖进来的合同.xlsx") == [(oid, "contract_final")]
        assert page.current_section() == "final"
        # 停在「文件」页签上拖进来的照旧当客户资料导（不改老行为）
        page._folder_tabs.setCurrentIndex(_FOLDER_TABS.index("files"))      # noqa: SLF001
        g = tmp_path / "客户发来的.txt"
        g.write_text("下单资料", encoding="utf-8")
        page.on_files_dropped([str(g)])
        _settle()
        assert _kinds(db_path, "客户发来的.txt") and _kinds(db_path, "客户发来的.txt")[0][1] != "contract_final"
    finally:
        page.close()


def test_right_click_marks_and_unmarks_a_final_contract(monkeypatch, tmp_path) -> None:
    page, oid, db_path = _page(monkeypatch, tmp_path)
    try:
        page.enter_folder(oid)
        _settle()
        row = next(r for r in page._files if r["file_name"] == "冠鲁合同.xls")     # noqa: SLF001
        said = page.mark_final_contracts([row])
        assert "已制合同" in said, said
        _settle()
        assert _kinds(db_path, "冠鲁合同.xls") == [(oid, "contract_final")]
        assert "冠鲁合同.xls" in [r["file_name"] for r in page._final_files]          # noqa: SLF001
        assert "冠鲁合同.xls" not in [r["file_name"] for r in page._files]            # noqa: SLF001
        assert page.inbox_board.chip(oid)[:2] == ("完单", "done")
        back = next(r for r in page._final_files if r["file_name"] == "冠鲁合同.xls")   # noqa: SLF001
        said = page.unmark_final_contracts([back])
        assert "未分类" in said, said
        _settle()
        assert _kinds(db_path, "冠鲁合同.xls") == [(oid, "unknown")]
        assert page._final_files == [] and page.inbox_board.chip(oid)[1] != "done"   # noqa: SLF001
        # 「改单据类型」的选单里也有它
        from activity.orders_activity import _EDITABLE_DOC_KINDS

        assert "contract_final" in _EDITABLE_DOC_KINDS
    finally:
        page.close()


def test_the_scheduler_starts_a_worker_only_when_due(monkeypatch) -> None:
    from activity import contract_learn_task
    from bll.rules import contract_learn

    started: list = []
    monkeypatch.setattr(contract_learn_task.ContractLearnWorker, "start", lambda self, *a: started.append(self))
    host = QWidget()
    sched = contract_learn_task.ContractLearnScheduler(host)
    monkeypatch.setattr(contract_learn, "quick_due", lambda **kw: False)
    assert sched.tick() is False and started == []
    monkeypatch.setattr(contract_learn, "quick_due", lambda **kw: True)
    assert sched.tick() is True and len(started) == 1
    sched.stop()
    assert sched.tick() is False and len(started) == 1
    # AUTO 关着（测试与自检）：start 什么都不排
    monkeypatch.setattr(contract_learn, "AUTO", False)
    sched2 = contract_learn_task.ContractLearnScheduler(host)
    sched2.start()
    assert not sched2._timer.isActive()        # noqa: SLF001
    host.deleteLater()


@every_row("flag", ["AUTO"])
def test_tests_keep_the_daily_job_off(flag) -> None:
    from bll.rules import contract_learn

    assert getattr(contract_learn, flag) is False, "conftest 会话级兜底：测试全程不起每日分析"
