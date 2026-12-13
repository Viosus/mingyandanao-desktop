# -*- coding: utf-8 -*-
"""录进 ERP 读完 ERP 之后交给订单助手一项一题问、最后一题直接录（2026-12-13 用户：「有很多不清楚不明白的地方直接通过ai窗口问用户
就行了」；拍板：问完了卡上最后一题直接录、资源页那颗键也走这里）。离屏：真资源页 + 真明言AI 页 + 订单助手控制器（同
`test_order_flow_offscreen` 那一套），假 ERP，**真鼠标点**。"""

from __future__ import annotations

import copy
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from bll.erp_api import order_push, product_name  # noqa: E402
from bll.erp_api.session import ErpSession  # noqa: E402
from bll.order_assist import erp_ask  # noqa: E402
from bll.order_assist import text as T  # noqa: E402
from tests.erp_fake import FakeErp, URL  # noqa: E402
from tests.inbox_builders import add_file  # noqa: E402
from tests.test_order_flow_offscreen import _click, _make_rig, _open, _qcard, _shown, _teardown  # noqa: E402

pytestmark = pytest.mark.usefixtures("no_slot_errors")

PROF = {"erp": {"url": URL, "order_prefix": "JX", "requirements_join": "&",
                "order_defaults": {"SoType": "001", "SoTypeName": "普通订单", "SoType2": "内销", "OursNo": "01",
                                   "MinMJ": 0.5}}}
DRAFT = {
    "status": "pending", "layout": "contract", "customer": "某某不认识的公司", "customer_no": "",
    "project_name": "尊御府", "salesman": "翟某", "order_date": "2026-11-18", "delivery_date": "",
    "delivery_mode": "甲方自提", "requirements": ["磨边：精磨四边；"], "source_file": "已制合同.xlsx",
    "items": [{"glass_no": "A-1", "product_config": "6mm白玻", "width_mm": "1000", "height_mm": "2000", "qty": "2",
               "unit_price": "120"}],
}


@pytest.fixture
def rig(monkeypatch, tmp_path):
    monkeypatch.setattr(product_name, "program_rules", lambda: [])
    erp_ask.drop_all()
    r = _make_rig(monkeypatch, tmp_path, conflict=False)
    from bll.store import db

    conn = db.connect()
    r.fid = add_file(conn, r.oid, "已制合同.xlsx", doc_kind="contract_final")
    conn.close()
    _open(r)
    yield r
    _teardown(r)
    erp_ask.drop_all()


def _hand_over(r, fake: FakeErp, **more):
    session = ErpSession(URL, "2026017", "pw", transport=fake.transport())
    draft = copy.deepcopy(dict(DRAFT, **more))
    plan = order_push.make_plan(session, draft, prof=PROF)
    pusher = r.orders.erp_flow()
    # 读完 ERP 那一下（这一单本来就有订单号：「录成新单？」在读 ERP 之前已经问过、点了，同入口那一问）
    pusher._open(r.oid, draft, session, plan, final_id=r.fid, numbered_ok=True)     # noqa: SLF001
    return pusher


def _answer_other(r, text: str) -> None:
    qc = _qcard(r)
    _click(_shown(qc, "questionOther"))
    edit = qc.findChild(type(qc._other_edit), "questionOtherEdit")      # noqa: SLF001
    edit.setFocus()
    QTest.keyClicks(edit, text) if text.isascii() else edit.setPlainText(text)
    _click(_shown(qc, "questionOtherOk"))


def _option(r, label: str) -> QPushButton:
    qc = _qcard(r)
    btn = next((b for b in qc.findChildren(QPushButton, "assistChoice")
                if b.isVisible() and b.text().split("（")[0] == label), None)
    assert btn is not None, f"卡上该有「{label}」"
    return btn


def test_reading_erp_hands_over_to_the_assistant_and_the_last_question_pushes(rig):
    fake = FakeErp()
    pusher = _hand_over(rig, fake)
    assert pusher.last_dialog is None and pusher.last_ask is not None       # 不弹窗：交给订单助手
    assert rig.shell.mode == "panel" and rig.chat.flow_order() == rig.oid
    assert _qcard(rig).question().title == T.Q_ERP_CUSTOMER                  # 读完 ERP 那几题排最前面
    _answer_other(rig, "嘉林")                                                # 简称照 ERP 客户档案认
    assert _qcard(rig).question().title == T.Q_ERP_DELIVERY
    _answer_other(rig, "7天")
    q = _qcard(rig).question()
    assert q.title == T.Q_ERP_GO and q.head.startswith("客户：嘉林建设集团有限公司；项目：尊御府")
    _click(_option(rig, T.ERP_GO))
    assert len(fake.headers_posted) == 1                                    # 点了就录（后台在测试里当场跑完）
    assert erp_ask.active(rig.oid) is None
    from bll.store import order_ops, db

    conn = db.connect()
    try:
        assert order_ops.order_numbers(conn, rig.oid)                       # 录完写回订单号
    finally:
        conn.close()
    from ui.widgets.question_card import FlowAnswerLine

    lines = [w.text() for w in rig.chat.findChildren(FlowAnswerLine, "flowAnswer")]
    assert "订单助手：客户：嘉林" in lines and "订单助手：交货日期：7天" in lines        # 点过的记进对话（不问模型）


def test_without_the_assistant_the_window_opens_as_before(rig, monkeypatch):
    from bll.order_assist import settings

    monkeypatch.setattr(settings, "usable", lambda: False)
    pusher = _hand_over(rig, FakeErp())
    assert pusher.last_dialog is not None and erp_ask.active(rig.oid) is None


def test_open_window_from_the_card_keeps_what_was_answered(rig):
    pusher = _hand_over(rig, FakeErp())
    _answer_other(rig, "嘉林")
    _answer_other(rig, "7天")
    _click(_option(rig, T.ERP_WINDOW))
    dlg = pusher.last_dialog
    assert dlg is not None and dlg.plan().customer["CTNo"] == "01169" and dlg.plan().delivery_date == "2026-11-25"
    assert erp_ask.active(rig.oid) is None
    QApplication.processEvents()
