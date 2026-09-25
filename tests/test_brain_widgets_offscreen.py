# -*- coding: utf-8 -*-
"""两页共用的小控件（ui/widgets/brain/）：真建出来、扫纯文字、ChoiceChips 保住未知值、
StatePanel 的「去设置登录」、两扇小窗的选择与真 exec（2026-09-25 P8a）。"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from activity import brain_tasks  # noqa: E402
from bll.brain.errors import BrainError  # noqa: E402
from bll.brain.models import Customer, CustomerPage  # noqa: E402
from ui.widgets.brain.choice_chips import ChoiceChips  # noqa: E402
from ui.widgets.brain.choice_dialog import ChoiceDialog  # noqa: E402
from ui.widgets.brain.customer_pick_dialog import CustomerPickDialog  # noqa: E402
from ui.widgets.brain.state_panel import LOGIN_ACTION, RETRY_ACTION, StatePanel  # noqa: E402
from ui.widgets.brain.status_chip import StatusChip  # noqa: E402

_app = QApplication.instance() or QApplication([])

#: 槽里抛过异常就判红（conftest 的 no_slot_errors：Qt 会把槽里的异常吞掉、用例照样绿，
#: 2026-09-25 第二轮核验在客户页逮到过一次 NameError 这样漏过去）
pytestmark = pytest.mark.usefixtures("no_slot_errors")


def _spin(cond, timeout_s: float = 5.0) -> bool:
    end = time.time() + timeout_s
    while time.time() < end:
        _app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return cond()


@pytest.fixture(autouse=True)
def _settle_threads():
    yield
    brain_tasks.wait_all(3000)
    _app.processEvents()


def _customers():
    return [Customer.from_api({"id": 1, "name": "山东冠鲁", "short_name": "冠鲁", "company_type": "门窗厂",
                               "contacts": [{"id": 5, "name": "王总", "phone": "13800138000",
                                             "is_primary": True}]}),
            Customer.from_api({"id": 2, "name": "金昌达", "contacts": []})]


# ── 纯文字 ────────────────────────────────────────────────────────────────

def test_all_widgets_build_and_their_text_is_plain() -> None:
    from tests.test_plain_text_ui import _offenders, _visible_texts

    host = QWidget()
    panel = StatePanel(host)
    panel.show_error(BrainError("expired", "明言大脑那边说登录已经过期了。"))
    chips = ChoiceChips(host, options=["工程公司", "门窗厂"], current="幕墙公司")
    chip = StatusChip.for_meeting({"status": "recording", "share_state": "local"}, host)
    choice = ChoiceDialog(host, "拜访目的", ["初次拜访", "报价跟进"], current="报价跟进",
                          note="标了目的，复盘就按场合来。", clear_text="清除标注")
    pick = CustomerPickDialog(host, static_results=_customers(), allow_clear=True, current_id=1)
    found = []
    for w in (panel, chips, chip, choice, pick):
        found += _visible_texts(w)
        if w.windowTitle():
            found.append(("窗口标题", w.windowTitle()))
    # 列表里的条目不是控件文字，_visible_texts 扫不到，单独取
    found += [("列表项", t) for t in choice.labels() + pick.row_texts()]
    for b in chips.findChildren(type(chips.button_for("门窗厂"))):
        found.append(("选项悬停", b.toolTip()))
    assert any("登录" in t for _w, t in found) and any("幕墙公司" in t for _w, t in found)
    assert not _offenders(found), "\n".join(_offenders(found))
    choice.reject()
    pick.reject()


# ── StatePanel ────────────────────────────────────────────────────────────

def test_state_panel_loading_message_clear() -> None:
    p = StatePanel()
    assert p.isHidden()
    p.show_loading("正在从明言大脑取客户……")
    assert not p.isHidden() and p.is_loading() and p.action_text() == ""
    p.show_message("明言大脑里还没有你名下的客户。")
    assert not p.is_loading() and p.message().startswith("明言大脑里还没有")
    p.clear()
    assert p.isHidden() and not p.is_loading() and p.message() == ""


def test_state_panel_login_error_emits_login_requested() -> None:
    p = StatePanel()
    asked = []
    p.login_requested.connect(lambda: asked.append(1))
    p.show_error(BrainError("no_session", "还没登录公司账号。"), retry=lambda: asked.append("retry"),
                 prefix="客户列表没取回来：")
    assert p.action_text() == LOGIN_ACTION == "去设置登录"
    assert p.message() == "客户列表没取回来：还没登录公司账号。"
    p.trigger_action()
    assert asked == [1]                                          # 要登录时不重试
    assert p.last_error().kind == "no_session"


def test_state_panel_retry_and_no_button_cases() -> None:
    p = StatePanel()
    tried = []
    p.show_error(BrainError("offline", "连不上明言大脑服务器（106.15.230.133），请检查网络后重试。"),
                 retry=lambda: tried.append(1))
    assert p.action_text() == RETRY_ACTION
    p.trigger_action()
    assert tried == [1]
    for kind in ("blocked", "bad_host", "not_configured"):
        p.show_error(BrainError(kind, "说清原因"), retry=lambda: tried.append(2))
        assert p.action_text() == ""                               # 重试没用的不摆键
    p.show_error(BrainError("timeout", "太久没回应"))                  # 没给 retry：也不摆
    assert p.action_text() == ""
    assert "还没有" not in p.message()                              # 列不出不说成没有


# ── ChoiceChips ───────────────────────────────────────────────────────────

def test_choice_chips_keep_an_unknown_value_and_emit_changes() -> None:
    c = ChoiceChips(options=["工程公司", "门窗厂", "其他"], current="幕墙公司")
    assert c.value() == "幕墙公司" and c.extra_value() == "幕墙公司"
    assert c.options() == ["工程公司", "门窗厂", "其他", "幕墙公司"]
    assert c.button_for("幕墙公司").property("toggleActive") is True
    got = []
    c.changed.connect(got.append)
    c.click("门窗厂")
    assert c.value() == "门窗厂" and got == ["门窗厂"]
    assert "幕墙公司" in c.options()                                 # 那一颗还在，点得回去
    c.click("门窗厂")                                                 # 再点一下 = 清空
    assert c.value() is None and got[-1] is None
    c.click("幕墙公司")
    assert c.value() == "幕墙公司"


def test_choice_chips_not_clearable_and_value_labels() -> None:
    c = ChoiceChips(options=[("", "全部"), ("recording", "录音中")], current="", clearable=False)
    assert c.value() == "" and c.labels() == ["全部", "录音中"]
    c.click("")
    assert c.value() == ""                                           # 不可清空：点亮着的不灭
    c.click("recording")
    assert c.value() == "recording"
    c.set_value("stopped")                                           # 程序设一个清单外的值：也保住
    assert c.extra_value() == "stopped" and c.value() == "stopped"
    kinds = ChoiceChips(options=[("business", "生意洽谈"), ("social", "人情往来")], current=None)
    assert kinds.value() is None and kinds.labels() == ["生意洽谈", "人情往来"]


def test_choice_chips_wrap_when_narrow() -> None:
    c = ChoiceChips(options=["决策者", "影响者", "技术负责人", "采购负责人", "使用者", "其他"])
    wide = c.heightForWidth(2000)
    narrow = c.heightForWidth(160)
    assert narrow > wide > 0


# ── StatusChip ────────────────────────────────────────────────────────────

def test_status_chip_tone_follows_the_meeting() -> None:
    chip = StatusChip.for_meeting({"status": "failed"})
    assert chip.text() == "失败" and chip.tone() == "error"
    chip.set_meeting({"status": "analyzed", "mode": "note"})
    assert chip.text() == "已整理" and chip.tone() == "done"
    chip.set_status("随便", "not-a-tone")
    assert chip.tone() == "neutral"


# ── ChoiceDialog ──────────────────────────────────────────────────────────

def test_choice_dialog_pick_clear_and_current_mark() -> None:
    dlg = ChoiceDialog(None, "拜访目的", ["初次拜访", "报价跟进"], current="关系维护",
                       clear_text="清除标注")
    assert dlg.values() == ["初次拜访", "报价跟进", "关系维护"]      # 清单外的当前值照样列出来
    assert dlg.labels()[-1] == "关系维护（当前）" and dlg.has_clear()
    dlg.pick("报价跟进")
    assert dlg.chosen() == "报价跟进"
    dlg2 = ChoiceDialog(None, "拜访目的", ["初次拜访"])
    assert not dlg2.has_clear()
    dlg2.pick_clear()
    assert dlg2.chosen() is ChoiceDialog.CLEAR
    dlg3 = ChoiceDialog(None, "对话性质", [("business", "生意洽谈")])
    dlg3.reject()
    assert dlg3.chosen() is None
    assert ChoiceDialog.choose(None, "x", ["a"], exec_dialog=False) is None


def test_choice_dialog_really_execs_and_returns_the_value() -> None:
    """真 exec 一次（Win7 那关的教训：只测不 exec 的那条路会漏掉模态上的崩）。"""
    def pick_later():
        w = QApplication.activeModalWidget()
        if isinstance(w, ChoiceDialog):
            w.pick("social")
        else:
            QTimer.singleShot(20, pick_later)

    QTimer.singleShot(20, pick_later)
    got = ChoiceDialog.choose(None, "对话性质", [("business", "生意洽谈"), ("social", "人情往来")],
                              current="business", clear_text="清除（交回 AI 判定）")
    assert got == "social"

    def cancel_later():
        w = QApplication.activeModalWidget()
        if w is not None:
            w.reject()
        else:
            QTimer.singleShot(20, cancel_later)

    QTimer.singleShot(20, cancel_later)
    assert ChoiceDialog.choose(None, "拜访目的", ["初次拜访"]) is None


# ── CustomerPickDialog ────────────────────────────────────────────────────

def test_customer_pick_static_results_filter_and_choose() -> None:
    dlg = CustomerPickDialog(None, static_results=_customers(), current_id=1, allow_clear=True)
    rows = dlg.row_texts()
    assert len(rows) == 2 and rows[0].startswith("山东冠鲁") and rows[0].endswith("（当前）")
    assert "主联系人 王总" in rows[0]
    dlg.search_box().setText("138001")
    dlg._search_now()                                                # noqa: SLF001
    assert len(dlg.row_texts()) == 1                                  # 按联系人电话也搜得到
    dlg.search_box().setText("没有这家")
    dlg._search_now()                                                # noqa: SLF001
    assert dlg.row_texts() == []
    assert dlg.state_panel().message() == "没有找到和「没有这家」匹配的客户，换个关键词试试。"
    assert not dlg._ok.isEnabled() and dlg._ok.toolTip()             # noqa: SLF001 置灰要说为什么
    dlg.search_box().setText("")
    dlg._search_now()                                                # noqa: SLF001
    dlg.select_row(1)
    dlg._accept()                                                    # noqa: SLF001
    assert dlg.chosen().id == 2
    d2 = CustomerPickDialog(None, static_results=_customers(), allow_clear=True)
    d2._pick_clear()                                                 # noqa: SLF001
    assert d2.chosen() is CustomerPickDialog.CLEAR


class _FakeClient:
    def __init__(self, page=None, err=None):
        self.page, self.err, self.calls = page, err, []

    def list_customers(self, q="", limit=None, offset=0):
        self.calls.append((q, limit))
        if self.err is not None:
            raise self.err
        return self.page

    def close(self):
        pass


def test_customer_pick_searches_the_server_through_a_task() -> None:
    fake = _FakeClient(page=CustomerPage(items=_customers(), total=2))
    dlg = CustomerPickDialog(None, client_factory=lambda: fake)
    assert dlg.state_panel().is_loading()                            # 先转圈
    assert _spin(lambda: len(dlg.row_texts()) == 2)
    assert fake.calls == [("", 50)]
    assert dlg.state_panel().isHidden()
    dlg.search_box().setText("冠鲁")
    dlg._search_now()                                                # noqa: SLF001
    assert _spin(lambda: len(fake.calls) == 2)
    assert fake.calls[-1][0] == "冠鲁"
    dlg.reject()


def test_customer_pick_debounces_typing() -> None:
    fake = _FakeClient(page=CustomerPage(items=[], total=0))
    dlg = CustomerPickDialog(None, client_factory=lambda: fake)
    assert _spin(lambda: len(fake.calls) == 1)
    for text in ("冠", "冠鲁", "冠鲁玻"):
        dlg.search_box().setText(text)
        dlg._on_text(text)                                           # noqa: SLF001
    assert len(fake.calls) == 1                                      # 还在防抖，一次都没发
    assert _spin(lambda: len(fake.calls) == 2, timeout_s=3)
    assert fake.calls[-1][0] == "冠鲁玻"
    assert _spin(lambda: "没有找到和「冠鲁玻」" in dlg.state_panel().message())
    dlg.reject()


def test_customer_pick_login_error_offers_settings_and_closes() -> None:
    fake = _FakeClient(err=BrainError("expired", "明言大脑那边说登录已经过期了。"))
    dlg = CustomerPickDialog(None, client_factory=lambda: fake)
    assert _spin(lambda: dlg.state_panel().action_text() == LOGIN_ACTION)
    assert dlg.state_panel().message().startswith("客户没取回来：")
    asked = []
    dlg.login_requested.connect(lambda: asked.append(1))
    dlg.state_panel().trigger_action()
    assert asked == [1] and dlg.chosen() is None and int(dlg.result()) == 0


def test_customer_pick_default_factory_is_blocked_in_tests_and_says_so() -> None:
    dlg = CustomerPickDialog(None)
    assert _spin(lambda: "测试不联网" in dlg.state_panel().message())
    assert dlg.row_texts() == [] and "还没有" not in dlg.state_panel().message()
    dlg.reject()


def test_customer_pick_ignores_results_after_close() -> None:
    fake = _FakeClient(page=CustomerPage(items=_customers(), total=2))
    dlg = CustomerPickDialog(None, client_factory=lambda: fake)
    dlg.reject()                                                     # 结果还在路上就关了
    brain_tasks.wait_all(3000)
    _spin(lambda: False, 0.2)
    assert dlg.row_texts() == []


# ── 2026-09-25 复核后的修复 ─────────────────────────────────────────────────

DIRTY = "✅ **山东冠鲁** <b>重点</b>"


def _recap(**kw):
    from bll.brain.models import Recap

    return Recap.from_api(kw)


def test_recap_that_scanned_nothing_says_one_true_sentence() -> None:
    """R1#9：扫了 0 场，整块只说一句实话；不许出现「待办都完成了」「没记到承诺」。"""
    from bll.brain import present
    from ui.widgets.brain.recap_view import RecapView

    v = RecapView()
    v.set_recap(_recap(meetings_scanned=0))
    assert v.header_text() == "你录的记录里还没有这家已复盘的。"
    assert v.rows() == [] and v.section_texts("todos_open") == []
    shown = v.all_texts() + [v.header_text()]
    for empty in present.RECAP_EMPTY.values():
        assert empty not in shown, empty
    v.set_admin(True)                                            # 管理员：正摆着的这份按新口径重摆
    assert v.is_admin() and "服务器只给你看你自己录的" in v.header_text()
    v.set_recap(_recap(meetings_scanned=0))
    assert "服务器只给你看你自己录的" in v.header_text()
    v.set_recap(_recap(meetings_scanned=3, promises=[{"text": "下周送样", "meeting_id": 7}]))
    assert v.header_text().startswith("按最近 3 场")                # 扫到了：照常五段
    assert v.section_texts("promises")[0].startswith("下周送样")
    assert v.section_texts("todos_open") == [present.RECAP_EMPTY["todos_open"]]
    v.show_loading()
    v.set_admin(False)                                           # 在转圈时只记下来，不摆东西
    assert v.header_text() == "" and not v.is_admin()


def test_an_unknown_status_code_never_reaches_the_screen() -> None:
    """R3#7：服务器给一个认不出的状态码，徽章上说「未知状态」，不摆原码。"""
    chip = StatusChip.for_meeting({"status": "odd"})
    assert chip.text() == "未知状态" and "odd" not in chip.text() and chip.tone() == "neutral"
    chip.set_meeting({"status": "odd", "mode": "note"})
    assert chip.text() == "未知状态"


def test_labels_that_show_server_text_are_plain_text() -> None:
    """R3#6：服务器的字里夹一个 <b>，QLabel 缺省会当富文本渲染。"""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLabel

    from ui.widgets.brain.recap_view import RecapView

    panel = StatePanel()
    panel.show_message(DIRTY)
    assert panel.findChild(QLabel, "brainStateText").textFormat() == Qt.TextFormat.PlainText
    chip = StatusChip(DIRTY)
    assert chip.textFormat() == Qt.TextFormat.PlainText
    v = RecapView()
    v.set_recap(_recap(meetings_scanned=1, concerns=[{"text": DIRTY, "kind": "concern"}],
                       todos_open=[{"title": DIRTY, "meeting_id": 3}]))
    labels = [w for w in v.findChildren(QLabel) if w.text()]
    assert labels and all(w.textFormat() == Qt.TextFormat.PlainText for w in labels), \
        [w.text() for w in labels if w.textFormat() != Qt.TextFormat.PlainText]
    assert any("<b>重点</b>" in w.text() for w in labels)             # 尖括号原样当字显示
    dlg = CustomerPickDialog(None, static_results=[Customer.from_api({"id": 1, "name": DIRTY})])
    for w in dlg.findChildren(QLabel):
        assert w.textFormat() == Qt.TextFormat.PlainText, w.objectName()
    dlg.reject()


def test_dirty_server_values_are_plained_for_display_but_kept_as_values() -> None:
    """R3#5：清单外的值显示过 plain()，value() 仍是服务器上的原值（存回去一个字符都不改）。"""
    from tests.test_plain_text_ui import _offenders

    chips = ChoiceChips(options=["工程公司"], current=DIRTY)
    assert chips.value() == DIRTY and chips.extra_value() == DIRTY
    assert chips.labels()[-1] == "山东冠鲁 <b>重点</b>"
    only_marks = ChoiceChips(options=["工程公司"], current="✅")
    assert only_marks.labels()[-1] == "清单外的值" and only_marks.value() == "✅"
    chips.set_value("**幕墙**")
    assert chips.value() == "**幕墙**" and chips.labels()[-1] == "幕墙"
    dlg = ChoiceDialog(None, "拜访目的", ["初次拜访"], current=DIRTY)
    assert dlg.values()[-1] == DIRTY and dlg.labels()[-1] == "山东冠鲁 <b>重点</b>（当前）"
    dlg.reject()
    pick = CustomerPickDialog(None, static_results=[Customer.from_api({
        "id": 1, "name": DIRTY, "short_name": "**冠鲁**",
        "contacts": [{"name": "✅ 王总", "is_primary": True}]})])
    rows = pick.row_texts()
    assert rows == ["山东冠鲁 <b>重点</b>　冠鲁　主联系人 王总"]
    assert not _offenders([("列表项", t) for t in rows + chips.labels() + dlg.labels()])
    pick.reject()


def test_an_ampersand_in_a_chip_or_dialog_button_is_shown_not_eaten_as_a_mnemonic() -> None:
    """复核 C31：QPushButton 把 `&` 当助记符——服务器上存的「工程&门窗」显示成「工程门窗」、
    「门」字带下划线、平白多一个 Alt+门 快捷键。交给按钮的字要转成 `&&`，value() 仍是原值。"""
    from PySide6.QtGui import QKeySequence

    chips = ChoiceChips(options=["工程公司", ("A&B", "甲&乙")], current="工程&门窗")
    for value, shown in (("工程&门窗", "工程&门窗"), ("A&B", "甲&乙")):
        btn = chips.button_for(value)
        assert btn is not None and btn.text() == shown.replace("&", "&&"), btn.text()
        assert btn.shortcut().isEmpty(), btn.shortcut().toString()          # 没有凭空多出的快捷键
        assert QKeySequence.mnemonic(btn.text()).isEmpty()
    assert chips.labels() == ["工程公司", "甲&乙", "工程&门窗"]                # 给人看的字照原样
    assert chips.value() == "工程&门窗" and chips.extra_value() == "工程&门窗"
    chips.click("A&B")
    assert chips.value() == "A&B"                                             # 存回去的是原值
    chips.set_value("幕墙&门窗")                                               # 程序里设的清单外值同样
    assert chips.button_for("幕墙&门窗").shortcut().isEmpty() and chips.labels()[-1] == "幕墙&门窗"

    dlg = ChoiceDialog(None, "目的", ["初次&拜访"], current="售后&回访", clear_text="清除 & 重来",
                       cancel_text="算了&走")
    from PySide6.QtWidgets import QPushButton

    buttons = {b.text(): b for b in dlg.findChildren(QPushButton)}
    assert set(buttons) == {"清除 && 重来", "算了&&走"}, list(buttons)
    assert all(b.shortcut().isEmpty() for b in buttons.values())
    assert dlg.values() == ["初次&拜访", "售后&回访"]                          # 列表项不认助记符，照原样
    assert dlg.labels() == ["初次&拜访", "售后&回访（当前）"]
    dlg.pick("售后&回访")
    assert dlg.chosen() == "售后&回访"


def test_a_huge_debounce_in_the_config_does_not_stop_the_widgets_from_building(monkeypatch) -> None:
    """R3#4：配一个 2³¹ 的防抖毫秒数，QTimer.setInterval 当场 OverflowError，程序整个起不来。"""
    import bll.config as cfgmod
    from activity.customers_activity import CustomersActivity

    monkeypatch.setattr(cfgmod, "load_brain_config",
                        lambda: {"customers": {"search_debounce_ms": 2 ** 31, "page_size": 2 ** 31},
                                 "meetings": {"poll_interval_s": 2 ** 31}})
    dlg = CustomerPickDialog(None, static_results=_customers())
    assert dlg._debounce.interval() == 400                          # noqa: SLF001 退回缺省
    dlg.reject()
    page = CustomersActivity()
    page.hide()
    page.deleteLater()
