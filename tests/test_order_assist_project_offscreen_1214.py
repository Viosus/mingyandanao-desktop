# -*- coding: utf-8 -*-
"""订单助手：挂在项目里的一批（离屏，2026-12-14，真资源页 + 真明言AI 页 + 假壳层，真鼠标点）。

用户 2026-12-14：「按照A改，助手需要能帮助用户在项目的时间线里新加子项目并且进行文件加工。」锁的事：
- 进一个挂在项目里的批次文件夹：卡上阶段条是五格（核这一批…对账），第一题「这一批核过了吗？」，没有三十一项清单那几题；
- 「核过了」：记进这个对话的状态，换下一题；
- 补单「收不收钱」点「不收」：后台照 `project_tools.apply_batch` 写进那一批的记录、对话里多一行「订单助手：收不收钱：不收」、
  那一题不再出；
- 加工图那一题点「对内绘图」交给资源页「自动制图」那一条（对内 / 对外照点的那一颗）；
- 「新建批次」交给资源页时间线那张「+」那一条。
库是临时 SQLite；后台活当场跑完（conftest 的 `SYNC`）；零联网、零模型。"""

from __future__ import annotations

import copy
import os
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
import yaml  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from activity import inbox_board  # noqa: E402
from bll.order_assist import flow, project_flow as pf, settings  # noqa: E402
from bll.order_assist import text as TX  # noqa: E402
from tests.inbox_builders import add_file  # noqa: E402
from tests.test_order_flow_offscreen import _Shell, _click, _option_button, _qcard  # noqa: E402
from tests.test_project_folder import LEDGER_YAML, ROW_12, _package, _project_raw  # noqa: E402

_app = QApplication.instance() or QApplication([])

pytestmark = pytest.mark.usefixtures("no_slot_errors")


@pytest.fixture
def rig(monkeypatch, tmp_path):
    from bll.ai.chat_service import ChatService
    from bll.pricing import price_adjust
    from bll.projects import store, timeline
    from bll.sources import importer
    from bll.store import db as db_mod

    db_path = str(tmp_path / "project_flow.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(p or db_path))
    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path / "archive")
    monkeypatch.setattr(importer, "_upload_to_cloud", lambda *a, **k: "")
    monkeypatch.setattr(timeline, "can_add", lambda ident=None: True)
    monkeypatch.setattr("bll.auth.service.can_see_price", lambda *a, **k: True)
    monkeypatch.setattr("bll.dwg.draw.company.ready", lambda which="in": True)
    conn = real(db_path)
    cfg = yaml.safe_load(LEDGER_YAML.read_text(encoding="utf-8"))
    price_adjust.save_ledger(conn, "wl", copy.deepcopy(cfg.get("wl_adjust", cfg)))
    store.save_project(conn, "zq", _project_raw(), title="某某未来城")
    oid = _package(conn, tmp_path, "ZQWL-BLT321 补片20251219", [("ZQWL-BLT321", [ROW_12], {})])
    state, old = store.batch_of(conn, oid)
    state.category = "补单"
    store.save_batch(conn, state, old=old)
    fid = add_file(conn, oid, "BL02加工图.dwg", doc_kind="drawing", kind="dwg")
    conn.close()
    monkeypatch.setattr(inbox_board, "AUTO", True)
    monkeypatch.setattr(settings, "AUTO", True)
    monkeypatch.setattr(settings, "_seen_path", lambda: tmp_path / "seen.json")
    from activity.chat_activity import ChatActivity
    from activity.order_assist_controller import OrderAssistController
    from activity.orders_activity import OrdersActivity

    orders = OrdersActivity()
    orders._exec_dialogs = False          # noqa: SLF001 - 离屏不 exec
    orders._confirm_dialogs = False       # noqa: SLF001
    chat = ChatActivity()
    chat._exec_dialogs = False            # noqa: SLF001
    svc = ChatService(db_path=db_path, cfg={"mock": True})
    chat._service = svc                   # noqa: SLF001 - 离屏注入临时库服务
    chat._session_id = svc.create_session()      # noqa: SLF001
    chat._session_titled = True           # noqa: SLF001
    shell = _Shell(orders, chat)
    ctl = OrderAssistController(shell)
    monkeypatch.setattr(ctl, "_window_in_front", lambda: True)
    chat.resize(520, 900)
    chat.show()
    QTest.qWaitForWindowExposed(chat)
    r = SimpleNamespace(orders=orders, chat=chat, shell=shell, ctl=ctl, oid=oid, fid=fid, svc=svc)
    yield r
    ctl._stop_worker()                    # noqa: SLF001
    orders.inbox_board.shutdown()
    chat.hide()
    for w in (orders, chat, shell):
        w.deleteLater()
    QApplication.processEvents()


def _open(r) -> None:
    r.orders.refresh()
    r.orders.enter_folder(r.oid)
    for _i in range(3):
        QApplication.processEvents()


def _skip_to(r, step: str):
    for _i in range(20):
        q = _qcard(r).question()
        if q.step == step:
            return q
        _click(_qcard(r).findChild(QPushButton, "questionSkip"))
    raise AssertionError(f"一直跳不到「{step}」那一步")


def _last_line(r) -> str:
    hist = r.svc.load_history(r.chat._session_id)            # noqa: SLF001
    return flow.split_lines(hist[-1]["content"])[-1] if hist else ""


def test_a_project_batch_gets_the_five_step_card(rig):
    _open(rig)
    card = rig.chat.order_card.card()
    assert card is not None and card.project == "zq" and card.steps == TX.PROJECT_STEPS
    from ui.widgets.order_assist_card import _StepBar

    shown = [b for b in rig.chat.order_card.findChildren(_StepBar) if b.isVisible()]
    assert shown and shown[0].names() == TX.PROJECT_STEPS
    assert rig.chat.flow_order() == rig.oid, "有事要办（补单收不收钱、加工图）：换到这一单的订单助手对话"
    q = _qcard(rig).question()
    assert q.step == pf.STEP_CHECK and q.title == TX.Q_P_CHECK
    assert not any(x.step in (flow.STEP_GAPS, flow.STEP_DECIDE) for x in rig.ctl._questions)    # noqa: SLF001
    assert rig.ctl.env()["project"]["project"] == "zq"


def test_checked_then_charge_is_written_and_recorded(rig):
    from bll.projects import store
    from bll.store import db

    _open(rig)
    _click(_option_button(_qcard(rig), TX.P_CHECKED))
    assert _last_line(rig) == f"{flow.LINE_HEAD}核这一批：{TX.P_CHECKED}"
    q = _qcard(rig).question()
    assert q.item_key == "charge", q.title
    _click(_option_button(_qcard(rig), TX.P_CHARGE_NO))
    for _i in range(3):
        QApplication.processEvents()
    conn = db.connect()
    try:
        assert store.batch_of(conn, rig.oid)[0].charge == "不收"
    finally:
        conn.close()
    assert _last_line(rig) == f"{flow.LINE_HEAD}收不收钱：不收"
    assert not any(x.item_key == "charge" for x in rig.ctl._questions)      # noqa: SLF001


def test_drawing_and_new_batch_go_through_the_page(rig, monkeypatch):
    calls = []
    monkeypatch.setattr(rig.orders._redraw, "start",                         # noqa: SLF001
                        lambda row, which="in": calls.append((int(row["id"]), which)) or "正在取回这份图")
    _open(rig)
    q = _skip_to(rig, pf.STEP_FILES)
    assert q.title == TX.Q_P_DRAW.format(name="BL02加工图.dwg")
    assert [o.label for o in q.options] == [TX.P_DRAW_IN, TX.P_DRAW_OUT]
    _click(_option_button(_qcard(rig), TX.P_DRAW_OUT))
    assert calls == [(rig.fid, "out")]
    assert _last_line(rig) == f"{flow.LINE_HEAD}{TX.P_DRAW_OUT}「BL02加工图.dwg」（正在取回这份图）"
    asked = []
    monkeypatch.setattr(rig.orders, "add_project_batch", lambda key: asked.append(key) or "没有新建批次。")
    _skip_to(rig, pf.STEP_NEW)
    _click(_option_button(_qcard(rig), TX.P_NEW))
    assert asked == ["zq"]
