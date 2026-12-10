# -*- coding: utf-8 -*-
"""订单文件夹「不公开」在电脑版界面上（2026-12-08，`bll/store/order_private.py`）。

锁：
- 「新建订单」那一扇：登录了公司账号才摆「不公开」勾选框，勾上建出来的就是不公开的；单机不摆、`values()` 恒 false；
- 资源页文件夹那一行：建的人看得到「改成不公开」，点了改成、卡片页脚与那一行写「不公开」、键换成「改成公开」；
  点「改成公开」改回；别人建的单那一颗不摆；
- 同事列不出别人不公开的文件夹，按编号点名进不去、照实说「建的人没有公开」。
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

from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.auth import limits  # noqa: E402
from bll.auth.service import Identity  # noqa: E402

_app = QApplication.instance() or QApplication([])

OWNER = Identity("czzhy", "pro", "cloud", "jxqc", caps=())
MATE = Identity("czlq", "pro", "cloud", "jxqc", caps=())
SOLO = Identity("", "admin", "standalone", "")


def _use(monkeypatch, ident):
    from bll.auth import caps

    monkeypatch.setattr(limits, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
    monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
    monkeypatch.setattr("bll.store.changelog.actor_name", lambda: f"{ident.username or '本机'}@机器")


def _db(monkeypatch, tmp_path):
    from bll.store import db as db_mod

    db_path = str(tmp_path / "private_ui.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    c = real(db_path)
    ids = {}
    for key, actor in (("mine", "czzhy@机器"), ("mate", "czlq@机器")):
        oid = c.execute("INSERT INTO orders(order_no, customer, project_name, order_date) VALUES(?,?,?,?)",
                        (f"JX26120800{len(ids) + 1}", "甲客户", f"项目{key}", "2026-12-08")).lastrowid
        ids[key] = oid
        c.execute("INSERT INTO change_log(actor, action, entity_kind, entity_id, order_id) VALUES(?,?,?,?,?)",
                  (actor, "create_order", "order", oid, oid))
    c.commit()
    c.close()
    return ids, db_path


def _page():
    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    page._exec_dialogs = False        # noqa: SLF001
    page._confirm_dialogs = False     # noqa: SLF001
    page.resize(1200, 800)
    page.show()
    page.refresh()
    for _ in range(3):
        QApplication.processEvents()
    return page


def test_the_new_order_dialog_offers_private_only_when_logged_in(monkeypatch):
    from ui.widgets.new_order_dialog import NewOrderDialog

    _use(monkeypatch, OWNER)
    dlg = NewOrderDialog(None, customers=["甲客户"], customer="甲客户")
    box = dlg.findChild(type(dlg._private), "newOrderPrivate")          # noqa: SLF001
    assert box is not None and not box.isHidden() and box.text() == "不公开"
    assert dlg.values()["private"] is False
    box.setChecked(True)
    assert dlg.values()["private"] is True
    dlg.deleteLater()
    _use(monkeypatch, SOLO)
    dlg = NewOrderDialog(None, customers=[], customer="甲客户")
    assert dlg._private.isHidden() and dlg.values()["private"] is False   # noqa: SLF001
    dlg.deleteLater()


def test_the_creator_toggles_privacy_from_the_folder_row(monkeypatch, tmp_path):
    from bll.store import db as db_mod, order_private

    ids, db_path = _db(monkeypatch, tmp_path)
    _use(monkeypatch, OWNER)
    page = _page()
    try:
        page.enter_folder(ids["mine"])
        for _ in range(3):
            QApplication.processEvents()
        btn = page._private_btn                                          # noqa: SLF001
        assert not btn.isHidden() and btn.text() == "改成不公开"
        said = page.toggle_private()
        assert said == order_private.CHANGED_PRIVATE_SAID
        c = db_mod.connect(db_path)
        try:
            assert order_private.owner_of(c, ids["mine"]) == "czzhy"
        finally:
            c.close()
        for _ in range(3):
            QApplication.processEvents()
        assert btn.text() == "改成公开" and not btn.isHidden()
        assert "不公开" in page._folder_meta.text()                       # noqa: SLF001
        row = next(r for r in page._order_rows if r["id"] == ids["mine"])  # noqa: SLF001
        from bll.widgets import card_text

        assert card_text.folder_footer(row).endswith(" · 不公开")
        # 别人建的那一单：这一颗不摆
        page.enter_folder(ids["mate"])
        for _ in range(3):
            QApplication.processEvents()
        assert btn.isHidden()
        page.enter_folder(ids["mine"])
        for _ in range(3):
            QApplication.processEvents()
        assert page.toggle_private() == order_private.CHANGED_PUBLIC_SAID
    finally:
        page.close()


def test_a_colleague_never_sees_someone_elses_private_folder(monkeypatch, tmp_path):
    from bll.store import db as db_mod, order_private

    ids, db_path = _db(monkeypatch, tmp_path)
    _use(monkeypatch, OWNER)
    c = db_mod.connect(db_path)
    try:
        order_private.set_private(c, ids["mine"], True, "czzhy")
    finally:
        c.close()
    _use(monkeypatch, MATE)
    page = _page()
    try:
        listed = {r["id"] for r in page._order_rows}                     # noqa: SLF001
        assert ids["mine"] not in listed and ids["mate"] in listed
        said = page.apply_params({"order_id": ids["mine"]}) or ""
        assert "建的人没有公开" in (said + page._hint.text())             # noqa: SLF001
    finally:
        page.close()
