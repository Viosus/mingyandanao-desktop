"""全应用查「点了没反应」的键（2026-11-26 用户：「系统性搜查如"删除选中的行"等点了没有任何反应的按键」）扫出来的四处。

整个应用离屏建真主窗口、每页每颗键点一遍（约 700 颗键、140 项菜单），零个槽异常；下面这四处是点了一个字都没有的：
- 明言AI 第一次进门时库连不上：服务留着、一个对话都没开，之后进门、交话都只看「服务在不在」，库恢复了「发送」照样一声不吭；
- 「问 AI」（表格 / 卡片右键、Excel 页那颗键）：对话框里有字或正在回答时只把光标挪过去——第一次「问 AI」之后再右键别的行
  「问 AI」毫无反应；
- 表单「载入上次」：捏着开卡那一刻读到的草稿，存过一次再点它载回来的是开卡时那份（没有就什么都不变）；
- 报价页还没有报价时「全部确认」「让价」「整单项」：同一排「存成报价文件」说「还没有报价。」，这三颗一个字不说。
"""

from __future__ import annotations

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.store import db as db_mod  # noqa: E402

_app = QApplication.instance() or QApplication([])

pytestmark = pytest.mark.usefixtures("no_slot_errors")


def _wait_worker(page, timeout_s: float = 15.0) -> None:
    t0 = time.monotonic()
    while page._worker is not None:                                            # noqa: SLF001
        _app.processEvents()
        if time.monotonic() - t0 > timeout_s:
            raise TimeoutError("对话线程超时未结束")
        time.sleep(0.01)
    _app.processEvents()


# ---------------------------------------------------------------- 明言AI「发送」

def test_send_works_once_the_database_is_back_after_a_failed_first_open(tmp_path, monkeypatch):
    from activity import chat_activity
    from bll.ai.chat_service import ChatService
    from bll.store.dbapi import DbUnavailable

    db_path = str(tmp_path / "chat.db")
    db_mod.connect(db_path).close()
    made = {"n": 0}

    def service(**_kw):
        svc = ChatService(db_path=db_path, cfg={"mock": True})
        made["n"] += 1
        if made["n"] == 1:                                    # 第一次进门：读对话列表那一下连不上库
            def down(*_a, **_k):
                raise DbUnavailable("连不上公司数据库")
            svc.sessions_with_history = down
        return svc

    monkeypatch.setattr(chat_activity, "ChatService", service)
    page = chat_activity.ChatActivity()
    page._init_service()                                                       # noqa: SLF001
    assert page._service is None and "打不开数据库" in page._hint.text()       # noqa: SLF001
    page._input.setPlainText("你好")                                           # noqa: SLF001
    page._send()                                                               # noqa: SLF001 - 库已经好了
    _wait_worker(page)
    assert page._session_id is not None                                        # noqa: SLF001
    assert page._input.toPlainText() == ""                                     # noqa: SLF001 - 发出去了
    assert [t["role"] for t in page._service.load_history(page._session_id)] == ["user", "assistant"]  # noqa: SLF001


# ---------------------------------------------------------------- 「问 AI」

def _chat(tmp_path):
    from activity.chat_activity import ChatActivity
    from bll.ai.chat_service import ChatService

    db_path = str(tmp_path / "ask.db")
    db_mod.connect(db_path).close()
    page = ChatActivity()
    svc = ChatService(db_path=db_path, cfg={"mock": True})
    page._service = svc                                                        # noqa: SLF001
    page._session_id = svc.create_session()                                    # noqa: SLF001
    page._session_titled = True                                                # noqa: SLF001
    return page


def test_a_second_ask_ai_replaces_the_question_it_filled_before(tmp_path):
    page = _chat(tmp_path)
    assert page.prefill_input("这一行的单价为什么是 120？") == ""
    assert page.prefill_input("这一份文件是什么单据？") == ""
    assert page._input.toPlainText() == "这一份文件是什么单据？"              # noqa: SLF001


def test_ask_ai_keeps_what_the_person_typed_and_says_why(tmp_path):
    page = _chat(tmp_path)
    page.prefill_input("这一行的单价为什么是 120？")
    page._input.setPlainText("我自己写的半句")                                 # noqa: SLF001
    said = page.prefill_input("这一份文件是什么单据？")
    assert said == "对话框里还有你没发的半句，这一句没填进去。"
    assert page._input.toPlainText() == "我自己写的半句"                        # noqa: SLF001
    assert page._hint.text() == said                                           # noqa: SLF001


def test_ask_ai_from_a_table_says_in_the_footer_why_nothing_was_filled(monkeypatch):
    from activity.main_window import MainWindow

    win = MainWindow()
    try:
        win.resize(1440, 900)
        win.show()
        _app.processEvents()
        monkeypatch.setattr(win._chat, "prefill_input",                          # noqa: SLF001
                            lambda _q: "对话框里还有你没发的半句，这一句没填进去。")
        win._ask_ai("这一行是什么？")                                           # noqa: SLF001
        assert "半句" in win._footer._alarm_text.text()                         # noqa: SLF001
    finally:
        win.hide()
        win.deleteLater()


# ---------------------------------------------------------------- 表单「载入上次」

@pytest.fixture
def form_db(monkeypatch, tmp_path):
    path = str(tmp_path / "form.db")
    conn = db_mod.connect(path)
    conn.execute("INSERT INTO orders(order_no, customer, project_name, order_date, delivery_date)"
                 " VALUES('JX260813001','山东冠鲁','歇甲庄村','2026-08-13','2026-09-20')")
    conn.commit()
    conn.close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(path))
    return path


def test_load_last_brings_back_what_was_just_saved(form_db):
    from activity.chat_activity import ChatActivity

    page = ChatActivity()
    page.open_form("contract", order_id=1)
    card = page._form_cards["contract"]                                         # noqa: SLF001
    card.set_values({"deposit_wan": "19000"})
    card.saved.emit(card.values())                                              # 「保存草稿」
    card.set_values({"deposit_wan": "改了一半"})
    card.load_draft_requested.emit()                                            # 「载入上次」
    assert card.values()["deposit_wan"] == "19000"


def test_saving_a_draft_says_why_when_the_database_is_down(form_db, monkeypatch):
    from activity.chat_activity import ChatActivity
    from bll.store.dbapi import DbUnavailable

    page = ChatActivity()
    page.open_form("contract", order_id=1)
    card = page._form_cards["contract"]                                         # noqa: SLF001

    def down(*_a, **_k):
        raise DbUnavailable("连不上公司数据库")

    monkeypatch.setattr(db_mod, "connect", down)
    card.saved.emit(card.values())
    assert not card._problem.isHidden() and card._problem.text()                # noqa: SLF001


# ---------------------------------------------------------------- 报价页

def test_quote_buttons_say_there_is_no_quote_yet():
    from activity.pricing_activity import PricingActivity

    page = PricingActivity()
    page._exec_dialogs = False                                                  # noqa: SLF001
    wb = page._workbench                                                        # noqa: SLF001
    assert wb.doc is None
    said: list = []
    wb.said.connect(said.append)
    for btn in (wb._all_ok, wb._discount_btn, wb._whole_btn):                   # noqa: SLF001
        said.clear()
        btn.click()
        assert said == ["还没有报价。"], btn.text()
