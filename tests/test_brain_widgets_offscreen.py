# -*- coding: utf-8 -*-
"""两页共用的小控件（ui/widgets/brain/）：真建出来、扫纯文字、ChoiceChips 保住未知值、
StatePanel 要登录时只说原因、两扇小窗的选择与真 exec（2026-09-25 P8a）。

2026-09-28 铁律 12（界面上不写提示）：「去设置登录」那颗键、灰键的「为什么」悬停、指向「重新生成复盘」
与「在手机上……」的那几句、团队共享详情里那条「放不了录音」的说明都删了。这里改钉：灰着的键悬停只剩名字
（只有图标的）或什么都没有；状态说明只说事实；按住 / 正在跑时那三处接一句进度。

2026-09-27 第二轮 S7（P8b）补：状态条转圈时的「停止」、列表里「上传中」的卡、详情的「重新生成复盘」
（哪几种场摆、跑着时灰着、指路的话只在有那颗键时说）、导入的场停在「录音中」时的说法与「生成复盘」、
团队共享的只读列表与总结（按 meeting_id 打开、时长恒「未提供」、脏字纯文字、没有菜单与禁用的键）。
同日复核修复补：导入的场云端没录音时不替它认定「上传中途断了」（#8）、上传中抬头两颗链接灰着（#38）、
同一场接连摆两次滚动位置放得回去（#39）、团队总结的标题 / 副行 / 说明右键不弹英文菜单（#37）。
第二轮修复补：灰着的抬头链接按本页样式表真画出来是灰的（#116 / #90）、「复盘内容缺失」那条只在
「重新生成复盘」摆着能点时才说「可以重新生成一次」（#127）。"""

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
from ui.widgets.brain.state_panel import RETRY_ACTION, StatePanel  # noqa: E402
from ui.widgets.brain.status_chip import StatusChip  # noqa: E402
from tests.probes_brain import (  # noqa: E402
    action_button,
    button_for,
    extra_value,
    head_link,
    header_text,
    minutes_button,
    play_button,
    scroll_area,
    scroll_value,
    section_texts,
    set_scroll_value,
    status_notes,
    transcript_button,
    trigger_action,
)
from tests import probes_brain as pb  # noqa: E402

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


#: 用例里建的列表 / 详情留到收尾：它们摆完会排一个 0 毫秒的定时器把滚动位置放回去，
#: 控件先被回收、定时器后到，就是一条「C++ 对象已删」的槽异常（no_slot_errors 判红）
_KEPT: list = []


def _keep(w):
    _KEPT.append(w)
    return w


@pytest.fixture(autouse=True)
def _settle_threads():
    yield
    brain_tasks.wait_all(3000)
    _app.processEvents()
    _KEPT.clear()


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
                          note="文件：示例录音.mp3", clear_text="清除标注")
    pick = CustomerPickDialog(host, static_results=_customers(), allow_clear=True, current_id=1)
    found = []
    for w in (panel, chips, chip, choice, pick):
        found += _visible_texts(w)
        if w.windowTitle():
            found.append(("窗口标题", w.windowTitle()))
    # 列表里的条目不是控件文字，_visible_texts 扫不到，单独取
    found += [("列表项", t) for t in choice.labels() + pb.row_texts(pick)]
    for b in chips.findChildren(type(button_for(chips, "门窗厂"))):
        found.append(("选项悬停", b.toolTip()))
        assert b.toolTip() == "", b.text()               # 清单外那颗原先挂一句说明（铁律 12 删）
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


def test_state_panel_login_error_says_the_reason_without_a_button() -> None:
    """要登录时只说原因、不摆键（2026-09-28 铁律 12：原先那颗「去设置登录」只为指路，删了），也不重试。"""
    p = StatePanel()
    asked = []
    p.show_error(BrainError("no_session", "还没登录公司账号。"), retry=lambda: asked.append("retry"),
                 prefix="客户列表没取回来：")
    assert p.action_text() == ""
    assert p.message() == "客户列表没取回来：还没登录公司账号。"
    trigger_action(p)
    assert asked == []                                           # 要登录时不重试
    assert p.last_error().kind == "no_session"
    assert not hasattr(p, "login_requested")


def test_state_panel_retry_and_no_button_cases() -> None:
    p = StatePanel()
    tried = []
    p.show_error(BrainError("offline", "连不上明言大脑服务器（106.15.230.133），请检查网络后重试。"),
                 retry=lambda: tried.append(1))
    assert p.action_text() == RETRY_ACTION
    trigger_action(p)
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
    assert c.value() == "幕墙公司" and extra_value(c) == "幕墙公司"
    assert c.options() == ["工程公司", "门窗厂", "其他", "幕墙公司"]
    assert button_for(c, "幕墙公司").property("toggleActive") is True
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
    assert extra_value(c) == "stopped" and c.value() == "stopped"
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
    assert dlg.labels()[-1] == "关系维护（当前）" and dlg._clear_btn is not None  # noqa: SLF001
    dlg.pick("报价跟进")
    assert dlg.chosen() == "报价跟进"
    dlg2 = ChoiceDialog(None, "拜访目的", ["初次拜访"])
    assert dlg2._clear_btn is None                                   # noqa: SLF001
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
                              current="business", clear_text="清除")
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
    rows = pb.row_texts(dlg)
    assert len(rows) == 2 and rows[0].startswith("山东冠鲁") and rows[0].endswith("（当前）")
    assert "主联系人 王总" in rows[0]
    pb.search_box(dlg).setText("138001")
    dlg._search_now()                                                # noqa: SLF001
    assert len(pb.row_texts(dlg)) == 1                                  # 按联系人电话也搜得到
    pb.search_box(dlg).setText("没有这家")
    dlg._search_now()                                                # noqa: SLF001
    assert pb.row_texts(dlg) == []
    assert dlg.state_panel().message() == "没有找到和「没有这家」匹配的客户。"
    assert not dlg._ok.isEnabled() and dlg._ok.toolTip() == ""       # noqa: SLF001 灰着不说为什么
    pb.search_box(dlg).setText("")
    dlg._search_now()                                                # noqa: SLF001
    dlg._list.setCurrentRow(1)                                    # noqa: SLF001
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
    assert _spin(lambda: len(pb.row_texts(dlg)) == 2)
    assert fake.calls == [("", 50)]
    assert dlg.state_panel().isHidden()
    pb.search_box(dlg).setText("冠鲁")
    dlg._search_now()                                                # noqa: SLF001
    assert _spin(lambda: len(fake.calls) == 2)
    assert fake.calls[-1][0] == "冠鲁"
    dlg.reject()


def test_customer_pick_debounces_typing() -> None:
    fake = _FakeClient(page=CustomerPage(items=[], total=0))
    dlg = CustomerPickDialog(None, client_factory=lambda: fake)
    assert _spin(lambda: len(fake.calls) == 1)
    for text in ("冠", "冠鲁", "冠鲁玻"):
        pb.search_box(dlg).setText(text)
        dlg._on_text(text)                                           # noqa: SLF001
    assert len(fake.calls) == 1                                      # 还在防抖，一次都没发
    assert _spin(lambda: len(fake.calls) == 2, timeout_s=3)
    assert fake.calls[-1][0] == "冠鲁玻"
    assert _spin(lambda: "没有找到和「冠鲁玻」" in dlg.state_panel().message())
    dlg.reject()


def test_customer_pick_login_error_says_the_reason_and_offers_no_jump() -> None:
    """登录过期：只说原因，不摆「去设置登录」、不关窗（2026-09-28 铁律 12）。"""
    fake = _FakeClient(err=BrainError("expired", "明言大脑那边说登录已经过期了。"))
    dlg = CustomerPickDialog(None, client_factory=lambda: fake)
    assert _spin(lambda: dlg.state_panel().message().startswith("客户没取回来："))
    assert "登录已经过期" in dlg.state_panel().message()
    assert dlg.state_panel().action_text() == ""
    assert not hasattr(dlg, "login_requested")
    trigger_action(dlg.state_panel())                               # 没有键：什么都不做
    assert dlg.chosen() is None and int(dlg.result()) == 0
    dlg.reject()


def test_customer_pick_default_factory_is_blocked_in_tests_and_says_so() -> None:
    dlg = CustomerPickDialog(None)
    assert _spin(lambda: "测试不联网" in dlg.state_panel().message())
    assert pb.row_texts(dlg) == [] and "还没有" not in dlg.state_panel().message()
    dlg.reject()


def test_customer_pick_ignores_results_after_close() -> None:
    fake = _FakeClient(page=CustomerPage(items=_customers(), total=2))
    dlg = CustomerPickDialog(None, client_factory=lambda: fake)
    dlg.reject()                                                     # 结果还在路上就关了
    brain_tasks.wait_all(3000)
    _spin(lambda: False, 0.2)
    assert pb.row_texts(dlg) == []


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
    assert header_text(v) == "你录的记录里还没有这家已复盘的。"
    assert v.rows() == [] and section_texts(v, "todos_open") == []
    shown = v.all_texts() + [header_text(v)]
    for empty in present.RECAP_EMPTY.values():
        assert empty not in shown, empty
    # 管理员原先多补半句「服务器只给你看你自己录的……」（说明，2026-09-28 铁律 12 删）：
    # 「你录的」三个字已经说清范围，对谁都是同一句，`set_admin` 随之没了
    assert not hasattr(v, "set_admin")
    v.set_recap(_recap(meetings_scanned=3, promises=[{"text": "下周送样", "meeting_id": 7}]))
    assert header_text(v) == "按最近 3 场已复盘的记录整理"          # 扫到了：照常五段；只说数据
    assert "请核对" not in header_text(v) and "扫一眼" not in header_text(v)
    assert section_texts(v, "promises")[0].startswith("下周送样")
    assert section_texts(v, "todos_open") == [present.RECAP_EMPTY["todos_open"]]
    # 「上次没谈定的」下面那行副标（手机端原文「上次记到的未确认疑点，可能已谈定」）不摆
    assert not any("可能已谈定" in t for t in v.all_texts())
    v.show_loading()
    assert header_text(v) == ""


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
    assert chips.value() == DIRTY and extra_value(chips) == DIRTY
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
    rows = pb.row_texts(pick)
    assert rows == ["山东冠鲁 <b>重点</b>　冠鲁　主联系人 王总"]
    assert not _offenders([("列表项", t) for t in rows + chips.labels() + dlg.labels()])
    pick.reject()


def test_an_ampersand_in_a_chip_or_dialog_button_is_shown_not_eaten_as_a_mnemonic() -> None:
    """复核 C31：QPushButton 把 `&` 当助记符——服务器上存的「工程&门窗」显示成「工程门窗」、
    「门」字带下划线、平白多一个 Alt+门 快捷键。交给按钮的字要转成 `&&`，value() 仍是原值。"""
    from PySide6.QtGui import QKeySequence

    chips = ChoiceChips(options=["工程公司", ("A&B", "甲&乙")], current="工程&门窗")
    for value, shown in (("工程&门窗", "工程&门窗"), ("A&B", "甲&乙")):
        btn = button_for(chips, value)
        assert btn is not None and btn.text() == shown.replace("&", "&&"), btn.text()
        assert btn.shortcut().isEmpty(), btn.shortcut().toString()          # 没有凭空多出的快捷键
        assert QKeySequence.mnemonic(btn.text()).isEmpty()
    assert chips.labels() == ["工程公司", "甲&乙", "工程&门窗"]                # 给人看的字照原样
    assert chips.value() == "工程&门窗" and extra_value(chips) == "工程&门窗"
    chips.click("A&B")
    assert chips.value() == "A&B"                                             # 存回去的是原值
    chips.set_value("幕墙&门窗")                                               # 程序里设的清单外值同样
    assert button_for(chips, "幕墙&门窗").shortcut().isEmpty() and chips.labels()[-1] == "幕墙&门窗"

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


# ── 2026-09-27 第二轮 S7（P8b）：上传中的「停止」、上传中的卡、重新生成复盘、团队共享 ─────────

def _meeting(mid: int, **kw):
    """契约形状的一场（同会话记录页用例里的 `_base`）。"""
    d = {"id": mid, "customer_id": 1, "customer_name": "山东冠鲁", "contact_id": 5,
         "contact_name": "王总", "started_at": "2026-09-23 10:36:12",
         "ended_at": "2026-09-23 10:44:28", "mode": "realtime", "segment_kind": "in_person",
         "parent_meeting_id": None, "status": "analyzed", "share_state": "private",
         "visit_purpose": "报价跟进", "conversation_kind": "business", "has_audio": True,
         "fail_reason": None, "title": None, "tags": []}
    d.update(kw)
    return d


def _detail_view(**kw):
    from bll.brain.models import MeetingDetail
    from ui.widgets.brain.visit_detail import VisitDetail

    d = _keep(VisitDetail())
    d.set_meeting(MeetingDetail.from_api(_meeting(kw.pop("mid", 20), **kw)))
    return d


def test_state_panel_loading_can_carry_a_stop_button() -> None:
    """上传录音那一条：转圈的同时摆一颗「停止」；两样都给才摆，只给一样当没给。"""
    p = StatePanel()
    hit = []
    p.show_loading("正在上传", action_text="停止", on_action=lambda: hit.append(1))
    assert p.is_loading() and p.action_text() == "停止" and p.message() == "正在上传"
    trigger_action(p)
    assert hit == [1]
    p.show_loading("正在上传录音（1 MB / 2 MB）", action_text="停止")            # 没给回调
    assert p.is_loading() and p.action_text() == ""
    p.show_loading("正在上传录音", on_action=lambda: hit.append(2))              # 没给字
    assert p.action_text() == ""
    trigger_action(p)
    assert hit == [1]
    p.show_loading("正在上传录音", action_text="停止", on_action=lambda: hit.append(3))
    p.show_loading()                                                           # 缺省：不摆键
    assert p.action_text() == "" and p.message() == "正在从明言大脑取数据……"
    p.show_loading("正在上传录音", action_text="停止", on_action=lambda: hit.append(4))
    p.clear()
    assert p.isHidden() and p.action_text() == "" and not p.is_loading()
    trigger_action(p)
    assert hit == [1]


def test_visit_list_marks_the_uploading_record_and_greys_its_keys() -> None:
    from bll.brain import present
    from bll.brain.models import MeetingSummary
    from ui.widgets.brain import visit_list as vl

    items = [MeetingSummary.from_api(_meeting(12, mode="imported", status="recording",
                                              has_audio=False, ended_at=None,
                                              started_at="2026-09-24 09:00:00")),
             MeetingSummary.from_api(_meeting(11))]
    lst = _keep(vl.VisitList())
    lst.set_items(items, uploading={12})
    card = pb.card_for(lst, 12)
    assert card.is_uploading() and card.status_text() == vl.UPLOADING_LABEL == "上传中"
    assert card.note_text() == vl.UPLOADING_LINE
    for b in (pb.more_button(card), play_button(card), minutes_button(card), transcript_button(card)):
        # 灰着不说为什么（铁律 12）：只有图标的两颗悬停就是名字，两颗文字键没有悬停
        assert not b.isEnabled() and b.toolTip() in ("", b.accessibleName()), (b, b.toolTip())
        assert "上传" not in b.toolTip()
    asked = []
    card.menu_requested.connect(asked.append)
    card._on_more()                                      # noqa: SLF001 - 键盘菜单键走的那条路
    assert asked == []
    other = pb.card_for(lst, 11)
    assert not other.is_uploading() and other.status_text() == "已复盘"
    assert pb.more_button(other).isEnabled()

    lst.set_items(items, uploading={12})                 # 什么都没变：不重建
    assert pb.card_for(lst, 12) is card
    lst.set_items(items, uploading=())                   # 传完了：同一份数据也要重建，卡片换回来
    back = pb.card_for(lst, 12)
    assert back is not card and not back.is_uploading()
    assert back.status_text() == present.status_label("recording", "private", "imported")
    assert pb.more_button(back).isEnabled() and back.note_text() != vl.UPLOADING_LINE


def test_transcribing_card_says_progress_only() -> None:
    """转写中那一场卡片上那一行只说进度（手机端原文后半句「完成后自动更新」是说明，铁律 12）。"""
    from bll.brain.models import MeetingSummary
    from ui.widgets.brain import visit_list as vl

    lst = _keep(vl.VisitList())
    lst.set_items([MeetingSummary.from_api(_meeting(13, status="transcribing")),
                   MeetingSummary.from_api(_meeting(14, status="transcribing", mode="note",
                                                    has_audio=False))])
    assert pb.card_for(lst, 13).note_text() == vl.TRANSCRIBING_LINE
    assert pb.card_for(lst, 14).note_text() == vl.NOTE_TRANSCRIBING_LINE
    assert all("自动更新" not in pb.card_for(lst, m).note_text() for m in (13, 14))


@pytest.mark.parametrize("status", ["analyzed", "failed"])
def test_rerun_button_shows_for_analyzed_and_failed_and_greys_while_busy(status: str) -> None:
    from ui.widgets.brain.visit_detail import RERUN_LABEL

    d = _detail_view(status=status, fail_reason="音频太短，没法转写")
    b = action_button(d, RERUN_LABEL)
    assert RERUN_LABEL == "重新生成复盘" and b is not None
    assert not b.isHidden() and b.isEnabled() and b.toolTip() == ""    # 文字键：不挂说明
    got = []
    d.rerun_requested.connect(lambda: got.append(1))
    b.click()
    assert got == [1]
    d.set_rerun_busy(True)
    assert d.is_rerun_busy() and not b.isEnabled() and b.toolTip() == ""   # 灰着不说为什么
    d.set_meeting(d.meeting())                           # 轮询刷新同一场：仍在跑，仍然灰着
    assert not b.isEnabled()
    from bll.brain.models import MeetingDetail

    d.set_meeting(MeetingDetail.from_api(_meeting(21)))   # 换到别的场：那一场能点
    assert not d.is_rerun_busy() and b.isEnabled()
    d.set_rerun_busy(False)                              # 跑完了（不带编号 = 全部放开）
    d.set_meeting(MeetingDetail.from_api(_meeting(20, status=status)))
    assert b.isEnabled() and b.toolTip() == ""


def test_detail_keeps_the_data_origin_and_drops_the_advice() -> None:
    """复盘详情里几处取自 `present` 的字带着提示（2026-09-28 铁律 12）：名字括号里的用法「原话，可回听」、
    数据来历后面的「请回听核实」「仅供参考」。控件只摆名字与数据那一半，`present` 原文不动。
    2026-10-15 界面上不说 AI 怎么干的活：高亮时刻下面那行「AI 整理，未对上原话」整行不摆了（`note_line` 删了），
    转写中的进度不拿 AI 当主语。"""
    from bll.brain import meeting_view, present
    from ui.widgets.brain import visit_detail as vd
    from ui.widgets.brain import visit_list as vl

    assert not hasattr(vd, "note_line") and not hasattr(vd, "SPEAKER_INFERRED_TEXT")
    for text in (vd.TRANSCRIBING_TEXT, vd.NOTE_TRANSCRIBING_TEXT, vl.TRANSCRIBING_LINE, vl.NOTE_TRANSCRIBING_LINE):
        assert "AI" not in text, text
    assert vd.section_missing_line(present.DEBRIEF_MISSING_UNSPECIFIED) == meeting_view.DEBRIEF_SECTION_INCOMPLETE
    assert vd.section_missing_line("资料不全：交货地址") == "资料不全：交货地址"
    assert vd.ORDER_CHECK_SKIPPED_TEXT.startswith(present.ORDER_CHECK_TITLE)
    assert "仅供参考" not in vd.ORDER_CHECK_SKIPPED_TEXT + meeting_view.DEBRIEF_SECTION_INCOMPLETE
    assert vd.DECISIONS_TITLE == "定下的事"


@pytest.mark.parametrize("kw", [
    {"status": "stopped"},
    {"status": "transcribing"},
    {"status": "recording", "has_audio": False, "ended_at": None},
    {"status": "recording", "mode": "imported", "ended_at": None},
    {"status": "analyzed", "mode": "note", "has_audio": False},
    {"status": "failed", "mode": "note", "has_audio": False},
    {"status": "analyzed", "share_state": "local"},
    {"status": "failed", "share_state": "local"},
], ids=["stopped", "transcribing", "recording", "imported-recording", "note", "note-failed",
        "local", "local-failed"])
def test_rerun_button_is_hidden_where_it_cannot_run(kw) -> None:
    d = _detail_view(**kw)
    b = action_button(d, "重新生成复盘")
    assert b is not None and b.isHidden()
    joined = "\n".join(pb.visible_texts(d))
    assert "重新生成复盘" not in joined                    # 没有那颗键，就不许有话指向它


def _points_somewhere(texts) -> bool:
    """这些字里有没有指路的话（2026-09-28 铁律 12 删掉的那几种：指向「重新生成复盘」、叫人去手机上操作）。"""
    return any(("「重新生成复盘」" in t or "可以重新生成" in t or "手机上点" in t or "手机上操作" in t
                or "点上面" in t or "请在手机" in t) for t in texts)


def test_failed_record_says_the_reason_and_points_nowhere() -> None:
    """复盘失败：只说失败与原因；原先接「要重来，点上面的「重新生成复盘」」（铁律 12 删）。"""
    from tests.test_plain_text_ui import _offenders

    d = _detail_view(status="failed", fail_reason="音频太短，没法转写")
    texts = pb.visible_texts(d)
    assert "复盘生成失败" in texts and "音频太短，没法转写" in texts
    assert not _points_somewhere(texts)
    assert not _offenders([("详情", t) for t in texts])


def test_failed_note_and_local_record_do_not_point_at_the_phone() -> None:
    """笔记、只存手机的场复盘失败：原先指去手机上「重新生成」（铁律 12 删）；服务器没给原因时只说没说明原因。"""
    from ui.widgets.brain.visit_detail import FAILED_NO_REASON_TEXT

    note = _detail_view(status="failed", mode="note", has_audio=False)
    texts = pb.visible_texts(note)
    assert "笔记整理失败" in texts and FAILED_NO_REASON_TEXT in texts
    assert not _points_somewhere(texts) and not any("请稍后" in t for t in texts)
    local = _detail_view(status="failed", share_state="local")
    texts = pb.visible_texts(local)
    assert "复盘生成失败" in texts and not _points_somewhere(texts)


def test_analyzed_without_minutes_says_so_and_points_nowhere() -> None:
    from ui.widgets.brain.visit_detail import DEBRIEF_MISSING_HEAD, MINUTES_MISSING_TEXT

    d = _detail_view(status="analyzed")                  # 没有 minutes，也没有 debrief
    texts = pb.visible_texts(d)
    assert MINUTES_MISSING_TEXT in texts and DEBRIEF_MISSING_HEAD in texts
    # 手机端原文那两句的指路尾巴（「点下方「重新生成复盘」即可」「可以重新生成一次。」）不上屏
    assert not _points_somewhere(texts)
    assert not action_button(d, "重新生成复盘").isHidden()
    local = _detail_view(status="analyzed", share_state="local")
    texts = pb.visible_texts(local)
    assert MINUTES_MISSING_TEXT in texts and DEBRIEF_MISSING_HEAD in texts
    assert not _points_somewhere(texts)


def test_missing_debrief_adds_only_a_progress_line_while_the_key_is_grey() -> None:
    """复核 #127 / #206 那条的新口径：「复盘内容缺失」只说事实；正在跑、按住的那几分钟里接一句进度
    （不指向那颗灰键，也不说「过几分钟刷新」）；放开就只剩事实。没有那颗键的场同样只说事实。"""
    from tests.test_plain_text_ui import _offenders
    from ui.widgets.brain.visit_detail import (
        DEBRIEF_MISSING_HEAD,
        RERUN_BUSY_LINE,
        RERUN_HELD_LINE,
    )

    local = _detail_view(status="analyzed", share_state="local")             # 没有 debrief
    texts = pb.visible_texts(local)
    assert action_button(local, "重新生成复盘").isHidden()
    assert DEBRIEF_MISSING_HEAD in texts and not _points_somewhere(texts)

    d = _detail_view(status="analyzed")                                       # 键摆着能点：只说事实
    assert DEBRIEF_MISSING_HEAD in pb.visible_texts(d)
    d.set_rerun_busy(True, 20)                                                # 正在跑：键灰着（复核 #206）
    texts = pb.visible_texts(d)
    assert not action_button(d, "重新生成复盘").isEnabled()
    assert DEBRIEF_MISSING_HEAD + RERUN_BUSY_LINE in texts
    d.set_rerun_held(True, 20)                                                # 按住：键灰着
    texts = pb.visible_texts(d)
    assert not action_button(d, "重新生成复盘").isEnabled()
    assert DEBRIEF_MISSING_HEAD + RERUN_HELD_LINE in texts
    assert not _points_somewhere(texts) and not any("刷新" in t for t in texts)
    assert not _offenders([("详情", t) for t in texts])
    d.set_meeting(d.meeting())                                                # 轮询刷新同一场：照样按住
    assert DEBRIEF_MISSING_HEAD + RERUN_HELD_LINE in pb.visible_texts(d)
    d.set_rerun_held(False, 20)
    d.set_rerun_busy(False, 20)                                               # 放开：只剩事实
    assert DEBRIEF_MISSING_HEAD in pb.visible_texts(d)
    assert not any(RERUN_HELD_LINE in t or RERUN_BUSY_LINE in t for t in pb.visible_texts(d))


@pytest.mark.parametrize("status", ["failed", "analyzed"])
def test_held_rerun_greys_the_key_and_says_it_may_still_be_running(status: str) -> None:
    """复核 #2 的 (3)：页面「不确定成没成」按住那几分钟，键灰着（不说为什么，铁律 12）；失败那一块 /
    纪要没生成那句接一句「可能还在跑」（事实，防同一场跑两轮）；放开之后回去。按住优先于 busy。"""
    from bll.brain.models import MeetingDetail
    from tests.test_plain_text_ui import _offenders
    from ui.widgets.brain.visit_detail import RERUN_BUSY_LINE, RERUN_HELD_LINE

    d = _detail_view(status=status, fail_reason="音频太短，没法转写")
    b = action_button(d, "重新生成复盘")
    assert b.isEnabled() and not any(RERUN_HELD_LINE in t or RERUN_BUSY_LINE in t
                                     for t in pb.visible_texts(d))
    d.set_rerun_busy(True, 20)                           # 页面按住时两个都举着
    d.set_rerun_held(True, 20)
    texts = pb.visible_texts(d)
    assert d.is_rerun_held() and not b.isEnabled() and b.toolTip() == ""
    assert any(RERUN_HELD_LINE in t for t in texts) and not any(RERUN_BUSY_LINE in t for t in texts)
    assert not _points_somewhere(texts)
    assert not _offenders([("详情", t) for t in texts])
    d.set_meeting(d.meeting())                           # 轮询刷新同一场：照样按住
    assert not b.isEnabled() and any(RERUN_HELD_LINE in t for t in pb.visible_texts(d))
    d.set_meeting(MeetingDetail.from_api(_meeting(21, status=status)))   # 别的场不受影响
    assert not d.is_rerun_held() and b.isEnabled()
    assert not any(RERUN_HELD_LINE in t for t in pb.visible_texts(d))
    d.set_meeting(MeetingDetail.from_api(_meeting(20, status=status, fail_reason="音频太短，没法转写")))
    d.set_rerun_held(False, 20)                          # 放开：键仍被 busy 灰着，改说「正在生成」
    assert not d.is_rerun_held() and not b.isEnabled()
    texts = pb.visible_texts(d)
    assert any(RERUN_BUSY_LINE in t for t in texts) and not any(RERUN_HELD_LINE in t for t in texts)
    d.set_rerun_busy(False, 20)
    assert b.isEnabled()
    assert not any(RERUN_HELD_LINE in t or RERUN_BUSY_LINE in t for t in pb.visible_texts(d))
    d.set_rerun_held(True, 20)
    d.set_rerun_held(False)                              # 不带编号 = 全部放开（换账号）
    assert b.isEnabled() and not any(RERUN_HELD_LINE in t for t in pb.visible_texts(d))


@pytest.mark.parametrize("status", ["failed", "analyzed"])
def test_running_rerun_adds_a_progress_line_and_points_nowhere(status: str) -> None:
    """复核 #211 / #206：页面跑重新生成的那一两分钟里（只有 busy、没按住）键灰着，失败那一块、
    纪要没生成那句、复盘内容缺失那条接一句「正在重新生成复盘。」；别的场不受影响；跑完那句撤掉；页签不跳。"""
    from bll.brain.models import MeetingDetail
    from tests.test_plain_text_ui import _offenders
    from ui.widgets.brain.visit_detail import (
        DEBRIEF_MISSING_HEAD,
        MINUTES_MISSING_TEXT,
        RERUN_BUSY_LINE,
        RERUN_LABEL,
    )

    d = _detail_view(status=status, fail_reason="音频太短，没法转写")      # 已复盘的：没有纪要、没有复盘
    b = action_button(d, RERUN_LABEL)
    tab = d.current_tab()
    assert b.isEnabled() and not any(RERUN_BUSY_LINE in t for t in pb.visible_texts(d))

    d.set_rerun_busy(True, 20)
    texts = pb.visible_texts(d)
    assert d.is_rerun_busy() and not b.isEnabled() and b.toolTip() == ""
    assert any(RERUN_BUSY_LINE in t for t in texts) and not _points_somewhere(texts)
    if status == "analyzed":
        assert MINUTES_MISSING_TEXT + RERUN_BUSY_LINE in texts
        assert DEBRIEF_MISSING_HEAD + RERUN_BUSY_LINE in texts
    assert d.current_tab() == tab
    assert not _offenders([("详情", t) for t in texts])
    d.set_meeting(d.meeting())                           # 轮询刷新同一场：仍在跑
    assert any(RERUN_BUSY_LINE in t for t in pb.visible_texts(d)) and not b.isEnabled()
    d.set_meeting(MeetingDetail.from_api(_meeting(21, status=status)))   # 别的场：键按得动，没那句
    assert b.isEnabled() and not any(RERUN_BUSY_LINE in t for t in pb.visible_texts(d))
    d.set_meeting(MeetingDetail.from_api(_meeting(20, status=status, fail_reason="音频太短，没法转写")))
    assert any(RERUN_BUSY_LINE in t for t in pb.visible_texts(d))
    d.set_rerun_busy(False, 21)                          # 放开的是别的场：这一场照旧
    assert any(RERUN_BUSY_LINE in t for t in pb.visible_texts(d))
    d.set_rerun_busy(False, 20)                          # 跑完：那句撤掉，页签不动
    texts = pb.visible_texts(d)
    assert b.isEnabled() and not any(RERUN_BUSY_LINE in t for t in texts) and d.current_tab() == tab
    d.set_rerun_busy(True, 20)
    d.set_rerun_busy(False)                              # 不带编号 = 全部放开（换账号）
    assert not any(RERUN_BUSY_LINE in t for t in pb.visible_texts(d))


def test_stopping_upload_card_no_longer_promises_to_submit() -> None:
    """复核 #210：按了「停止」、那一趟还没收完的几秒里，卡片原先照旧写「传完会自动提交生成复盘」、
    四颗灰键说「传完才能操作」，而同一屏的状态条正说「正在停止上传」。`stopping=` 里的场换停止的说法，
    不在 `uploading` 里也照上传中摆；什么都不传时行为不变。"""
    from bll.brain.models import MeetingSummary
    from tests.test_plain_text_ui import _offenders
    from ui.widgets.brain import visit_list as vl

    items = [MeetingSummary.from_api(_meeting(12, mode="imported", status="recording",
                                              has_audio=False, ended_at=None,
                                              started_at="2026-09-24 09:00:00")),
             MeetingSummary.from_api(_meeting(11))]
    lst = _keep(vl.VisitList())
    lst.set_items(items, uploading={12})
    card = pb.card_for(lst, 12)
    assert not card.is_stopping() and card.note_text() == vl.UPLOADING_LINE      # 缺省照旧
    lst.set_items(items, uploading={12}, stopping={12})
    stop = pb.card_for(lst, 12)
    assert stop is not card                              # 换了说法：同一份数据也要重建
    assert stop.is_uploading() and stop.is_stopping() and stop.status_text() == vl.UPLOADING_LABEL
    assert stop.note_text() == vl.STOPPING_LINE
    assert "传完" not in stop.note_text() and "删掉" in stop.note_text()
    for b in (pb.more_button(stop), play_button(stop), minutes_button(stop), transcript_button(stop)):
        # 灰着不说为什么（铁律 12）：悬停只剩名字（只有图标的两颗）或什么都没有
        assert not b.isEnabled() and b.toolTip() in ("", b.accessibleName()), (b, b.toolTip())
        assert "传完" not in b.toolTip()
    assert not _offenders([("卡片", stop.note_text())])
    asked = []
    stop.menu_requested.connect(asked.append)
    stop._on_more()                                      # noqa: SLF001 - 键盘菜单键走的那条路
    assert asked == []
    assert not pb.card_for(lst, 11).is_uploading() and not pb.card_for(lst, 11).is_stopping()
    lst.set_items(items, uploading=(), stopping={12})    # 页面先把它挪出了上传名单：照样按停止摆
    only = pb.card_for(lst, 12)
    assert only.is_uploading() and only.is_stopping() and only.note_text() == vl.STOPPING_LINE
    lst.set_items(items, uploading=(), stopping=())      # 收完了：卡片换回服务器的说法
    back = pb.card_for(lst, 12)
    assert not back.is_uploading() and not back.is_stopping()
    assert pb.more_button(back).isEnabled() and back.note_text() not in (vl.UPLOADING_LINE, vl.STOPPING_LINE)


def _name_or_nothing(b) -> bool:
    """灰着的键悬停只许是名字（只有图标的）或什么都没有（铁律 12）。"""
    return b.toolTip() in ("", b.accessibleName())


def test_stopping_upload_detail_no_longer_promises_to_submit() -> None:
    """复核 #210 的详情那一半：说明条换成停止的说法；动作行三颗灰键与抬头两颗灰链接灰着、不说为什么。"""
    from tests.test_plain_text_ui import _offenders
    from ui.widgets.brain import visit_list as vl
    from ui.widgets.brain.visit_detail import INFO_LABEL, LINK_CUSTOMER

    d = _detail_view(mid=90, status="recording", mode="imported", has_audio=False, ended_at=None,
                     customer_id=None)
    d.set_uploading({90})
    assert d.is_uploading() and not d.is_stopping()
    assert any(t.startswith(vl.UPLOADING_LINE) for t in pb.visible_texts(d))      # 缺省照旧
    d.set_uploading({90}, stopping={90})
    assert d.is_uploading() and d.is_stopping() and d.status_text() == vl.UPLOADING_LABEL
    texts = pb.visible_texts(d)
    assert any(t.startswith(vl.STOPPING_LINE) for t in texts)
    assert not any("传完会自动提交" in t for t in texts)
    for label in ("生成复盘", "删除这场录音", "播放录音"):
        b = action_button(d, label)
        assert not b.isEnabled() and _name_or_nothing(b), (label, b.toolTip())
    for text in (LINK_CUSTOMER, INFO_LABEL):
        b = head_link(d, text)
        assert b is not None and not b.isEnabled() and b.toolTip() == "", text
    assert not _offenders([("详情", t) for t in texts])
    d.set_uploading((), stopping={90})                   # 只在停止名单里：照样按停止摆
    assert d.is_uploading() and d.is_stopping()
    assert any(t.startswith(vl.STOPPING_LINE) for t in pb.visible_texts(d))
    d.set_uploading(())                                  # 收完了
    assert not d.is_uploading() and not d.is_stopping() and d.status_text() == "录音中"
    delete = action_button(d, "删除这场录音")
    assert delete.isEnabled() and delete.toolTip() == ""
    assert head_link(d, INFO_LABEL).toolTip() == ""


def test_imported_record_stuck_in_recording_can_finish_here() -> None:
    """导入的场停在「录音中」：摆「生成复盘」（云端收到录音才可点）；说明条只说事实——停在录音中、
    云端收没收到录音（2026-09-28 铁律 12：原先还说「点上面的「生成复盘」就行」、手机上怎么办）。"""
    from bll.brain import present
    from ui.widgets.brain.visit_detail import (
        HAS_AUDIO_TEXT,
        IMPORTED_STUCK_TEXT,
        NO_AUDIO_TEXT,
        RECORDING_STUCK_TEXT,
    )

    d = _detail_view(status="recording", mode="imported", has_audio=True, ended_at=None)
    fin = action_button(d, "生成复盘")
    assert not fin.isHidden() and fin.isEnabled() and fin.toolTip() == ""
    texts = pb.visible_texts(d)
    assert IMPORTED_STUCK_TEXT + HAS_AUDIO_TEXT in texts and RECORDING_STUCK_TEXT not in texts
    assert not any("手机" in t for t in texts)          # 导入的场没有「手机上的块」

    none = _detail_view(status="recording", mode="imported", has_audio=False, ended_at=None)
    fin = action_button(none, "生成复盘")
    assert not fin.isHidden() and not fin.isEnabled() and fin.toolTip() == ""   # 灰着不说为什么
    assert IMPORTED_STUCK_TEXT + NO_AUDIO_TEXT in pb.visible_texts(none)

    real = _detail_view(status="recording", has_audio=False, ended_at=None)   # 现场实时录音：照旧
    assert action_button(real, "生成复盘").isHidden()
    assert RECORDING_STUCK_TEXT in pb.visible_texts(real)

    stopped = _detail_view(status="stopped", mode="imported", has_audio=True)
    fin = action_button(stopped, "生成复盘")
    assert fin.isEnabled() and fin.toolTip() == ""
    joined = "\n".join(pb.visible_texts(stopped))
    assert present.STOPPED_NOTE + HAS_AUDIO_TEXT in joined and "手机" not in joined
    realstop = _detail_view(status="stopped", has_audio=False)
    fin = action_button(realstop, "生成复盘")
    assert not fin.isEnabled() and fin.toolTip() == ""
    assert present.STOPPED_NOTE + NO_AUDIO_TEXT in pb.visible_texts(realstop)


def test_detail_of_the_uploading_record_says_it_is_uploading() -> None:
    from ui.widgets.brain import visit_list as vl
    from ui.widgets.brain.visit_detail import IMPORTED_STUCK_TEXT, NO_AUDIO_TEXT

    stuck = IMPORTED_STUCK_TEXT + NO_AUDIO_TEXT
    d = _detail_view(mid=90, status="recording", mode="imported", has_audio=False, ended_at=None)
    d.set_uploading({90})
    assert d.is_uploading() and d.status_text() == vl.UPLOADING_LABEL
    texts = pb.visible_texts(d)
    assert any(t.startswith(vl.UPLOADING_LINE) for t in texts)
    assert stuck not in texts                            # 正从这台电脑传：说「上传中」，不说「云端还没收到」
    for label in ("生成复盘", "删除这场录音", "播放录音"):
        b = action_button(d, label)
        assert not b.isEnabled() and _name_or_nothing(b), (label, b.toolTip())
    d.set_uploading({91})                                # 名单里没有这一场了：换回服务器的说法
    assert not d.is_uploading() and d.status_text() == "录音中"
    assert stuck in pb.visible_texts(d)
    delete = action_button(d, "删除这场录音")
    assert delete.isEnabled() and delete.toolTip() == ""


@pytest.mark.parametrize("kw", [
    {"status": "recording", "segment_kind": "phone", "parent_meeting_id": 70},
    {"status": "recording"},
    {"status": "stopped", "segment_kind": "phone", "parent_meeting_id": 70},
    {"status": "stopped"},
], ids=["phone-call-recording", "phone-import-recording", "phone-call-stopped", "phone-import-stopped"])
def test_imported_record_without_audio_does_not_claim_the_upload_broke(kw) -> None:
    """复核 #8：手机上导入的文件与通话录音也是 mode=imported，由手机在后台传。还在传、等网络重试时
    电脑上看到的就是「导入的、云端没录音、不在本机上传名单里」——说「上传中途断了、删掉重传」会叫人
    删掉一条手机马上要传完的记录，而那份文件在手机上，不在这台电脑上。
    2026-09-28 铁律 12：那一条只说「云端还没有这场的录音」（事实），原先两条路各说一句怎么办，删掉；
    「生成复盘」灰着不说为什么。"""
    from ui.widgets.brain.visit_detail import NO_AUDIO_TEXT

    d = _detail_view(mid=71, mode="imported", has_audio=False, ended_at=None, customer_id=None, **kw)
    assert not d.is_uploading()
    notes = status_notes(d)
    assert notes, "没有状态说明"
    joined = "\n".join(t for t, _tone in notes)
    assert "断了" not in joined                          # 不替这一场认定原因
    assert NO_AUDIO_TEXT in joined
    assert "重试上传" not in joined and "重新上传" not in joined        # 不指路
    if kw["status"] == "recording":
        assert notes[0][1] == "info"                     # 多半只是还在传：不用警示色
    fin = action_button(d, "生成复盘")
    assert not fin.isHidden() and not fin.isEnabled()
    assert fin.toolTip() == ""                           # 灰着不说为什么


def test_uploading_record_greys_the_head_links_too() -> None:
    """复核 #38：正在从这台电脑上传的那一场，抬头的「关联客户」「本场信息」原先亮着、点了才说
    「还在上传」，与灰着的删除 / 播放对不上。上传时灰着（2026-09-28 铁律 12 起不说为什么），
    传完（离开名单）就放开。"""
    from ui.widgets.brain.visit_detail import INFO_LABEL, LINK_CUSTOMER

    d = _detail_view(mid=90, status="recording", mode="imported", has_audio=False, ended_at=None,
                     customer_id=None)
    link, info = head_link(d, LINK_CUSTOMER), head_link(d, INFO_LABEL)
    assert link is not None and info is not None
    assert link.isEnabled() and info.isEnabled() and info.toolTip() == ""          # 还没开始传
    d.set_uploading({90})
    link, info = head_link(d, LINK_CUSTOMER), head_link(d, INFO_LABEL)
    for b in (link, info):
        assert not b.isEnabled() and b.toolTip() == "", b.text()
    hit = []
    d.link_customer.connect(lambda: hit.append("link"))
    d.info_requested.connect(lambda: hit.append("info"))
    link.click()
    info.click()
    assert hit == []                                     # 灰着的键点了不发信号
    d.set_uploading(())                                  # 传完了
    link, info = head_link(d, LINK_CUSTOMER), head_link(d, INFO_LABEL)
    assert link.isEnabled() and info.isEnabled() and info.toolTip() == ""
    link.click()
    info.click()
    assert hit == ["link", "info"]


def _ink(btn) -> tuple:
    """一颗链接样的键真画出来的字色：抓图，去掉底色（左上角那一点），数最多的那种不透明颜色。"""
    img = btn.grab().toImage()
    bg = img.pixel(0, 0)
    counts: dict = {}
    for y in range(img.height()):
        for x in range(img.width()):
            px = img.pixel(x, y)
            if px == bg or (px >> 24) & 0xFF < 250:
                continue
            counts[px] = counts.get(px, 0) + 1
    assert counts, f"{btn.text()} 画出来一个字都没有"
    top = max(counts, key=counts.get)
    return ((top >> 16) & 0xFF, (top >> 8) & 0xFF, top & 0xFF)


def _pal_ink(btn) -> tuple:
    """同一颗键按样式表该用的字色，不靠字体：样式表写进调色板的那一组（能点看 Active、灰着看 Disabled）。
    `:disabled { color: … }` 写的正是 Disabled 那一组，删掉那条规则这一组就变回强调色，所以它照样钉得住。"""
    from PySide6.QtGui import QPalette

    group = QPalette.ColorGroup.Active if btn.isEnabled() else QPalette.ColorGroup.Disabled
    c = btn.palette().color(group, QPalette.ColorRole.ButtonText)
    return (c.red(), c.green(), c.blue())


def _platform_draws_text() -> bool:
    """这个平台画不画得出字：往一张透明图上写两个字，看有没有一个像素变了。
    离屏平台两个绑定上都一个字体都没有（`QFontDatabase.families()` 为空）：Qt6 照样画出缺字方块（颜色就是字色，
    抓图比得出来），Qt5 什么都不画——所以按「画没画出来」判，不按字体数判。"""
    from PySide6.QtGui import QColor, QImage, QPainter

    img = QImage(40, 20, QImage.Format.Format_ARGB32)
    img.fill(QColor(0, 0, 0, 0))
    painter = QPainter(img)
    painter.setPen(QColor(255, 0, 0))
    painter.drawText(2, 15, "字a")
    painter.end()
    return any((img.pixel(x, y) >> 24) & 0xFF for y in range(img.height()) for x in range(img.width()))


def _inks(btn) -> list:
    """这颗键的字色：调色板那一份恒有；平台画得出字时再加真画出来的那一份（2026-09-27 S7 二次复核整合）。
    PySide2 的离屏平台一个字都画不出来，只看抓图的话这条在 Win7 那套环境上恒红——而样式表是同一份，
    该钉的东西两边一样。画得出字的平台上抓图那一份照旧必须有（`_ink` 抓不到字就红），不许悄悄退成只看调色板。"""
    out = [_pal_ink(btn)]
    if _platform_draws_text():
        out.append(_ink(btn))
    return out


def _near(rgb: tuple, token: str) -> bool:
    from PySide6.QtGui import QColor

    from bll.widgets.theme import T

    c = QColor(T.token(token))
    return abs(rgb[0] - c.red()) + abs(rgb[1] - c.green()) + abs(rgb[2] - c.blue()) <= 30


def test_greyed_head_links_are_drawn_grey_by_the_page_style() -> None:
    """复核 #116 / #90：上传中抬头的「关联客户」「本场信息」灰着（#38），但 meetings.qss 只给
    #visitBarLink / #visitInfoAction 写过 :disabled，#visitLink 灰着照样画成强调色——看着能点、点了
    什么都不发生，只有悬停才看得到为什么。按本页样式表真画出来比字色：能点的是强调色，灰着的是淡灰。"""
    from PySide6.QtWidgets import QVBoxLayout

    from bll.brain.models import MeetingDetail
    from ui.styles.loader import load_page_stylesheet, mark_page_key
    from ui.widgets.brain.visit_detail import INFO_LABEL, LINK_CUSTOMER, VisitDetail

    host = _keep(QWidget())
    mark_page_key(host, "meetings")
    host.setStyleSheet(load_page_stylesheet("meetings"))     # 只挂本页那份，不动全局样式表
    lay = QVBoxLayout(host)
    d = VisitDetail()
    lay.addWidget(d)
    d.set_meeting(MeetingDetail.from_api(_meeting(90, status="recording", mode="imported",
                                                  has_audio=False, ended_at=None, customer_id=None)))
    host.resize(760, 640)
    host.show()
    _app.processEvents()
    for label in (INFO_LABEL, LINK_CUSTOMER):                # 还没开始传：强调色
        b = head_link(d, label)
        assert b.isEnabled(), label
        assert all(_near(ink, "accent.primary") for ink in _inks(b)), (label, _inks(b))
    d.set_uploading({90})
    _app.processEvents()
    for label in (INFO_LABEL, LINK_CUSTOMER):                # 上传中：灰着，画出来也是灰的
        b = head_link(d, label)
        inks = _inks(b)
        assert not b.isEnabled(), label
        assert all(_near(ink, "text.faint") and not _near(ink, "accent.primary") for ink in inks), (label, inks)
    d.set_uploading(())                                      # 传完：颜色回来
    _app.processEvents()
    assert all(_near(ink, "accent.primary") for ink in _inks(head_link(d, INFO_LABEL)))
    host.hide()


def _long_meeting(mid: int = 30, **kw):
    """一场很长的已复盘记录（复盘页签要能滚到 300 往下）。"""
    topics = [{"title": f"议题 {i}", "detail": "客户问了交期、价格与包装，约好下周再对一次明细。" * 3}
              for i in range(24)]
    return _meeting(mid, minutes={"topics": topics, "decisions": [], "warnings": []}, **kw)


def _relayout() -> None:
    """只把排着的重排（LayoutRequest）当场做掉，别的事件先不动：造「重排排在子控件显出来之前」那种次序
    （页面上改目的时就是这个次序；靠 processEvents 碰运气，几轮里只有一两种排得出来）。"""
    from PySide6.QtCore import QCoreApplication, QEvent

    for _ in range(3):                                   # 重排一层层往上传，一轮做不完
        QCoreApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)


@pytest.mark.parametrize("seq", ["no-relayout", "relayout-between", "relayout-after",
                                 "relayout-first-only", "shorter-first"])
def test_back_to_back_set_meeting_keeps_the_scroll(seq: str) -> None:
    """复核 #39：改目的 / 性质时页面先换上写回来的那一场、再重取一遍，同一场接连摆两次。
    原先摆完之后的那一轮重排里，新摆的子控件还没显出来（Qt 排队显），正文塌成空、滚动条上限落到 0、
    位置被夹到 0，等子控件显出来已经回不去了；第二次摆又去读那个被夹过的位置。
    shorter-first：第一次摆的那份短（上限真的不到 300），第二次摆全的，要回到第一次之前那个位置。"""
    from bll.brain.models import MeetingDetail
    from ui.widgets.brain.visit_detail import VisitDetail

    d = _keep(VisitDetail())
    d.resize(900, 500)
    d.show()
    d.set_meeting(MeetingDetail.from_api(_long_meeting()))
    bar = scroll_area(d).verticalScrollBar()
    assert _spin(lambda: bar.maximum() > 600, 3.0)
    set_scroll_value(d, 300)
    _spin(lambda: False, 0.05)
    assert scroll_value(d) == 300
    full = MeetingDetail.from_api(_long_meeting(visit_purpose="样品确认"))
    first = MeetingDetail.from_api(_meeting(30, visit_purpose="样品确认")) if seq == "shorter-first" else full
    d.set_meeting(first)
    if seq in ("relayout-between", "relayout-first-only", "shorter-first"):
        _relayout()
    d.set_meeting(MeetingDetail.from_api(_long_meeting(visit_purpose="样品确认")))
    if seq in ("relayout-between", "relayout-after", "shorter-first"):
        _relayout()
    _spin(lambda: False, 0.3)
    assert d.current_tab() == "review" and bar.maximum() > 600
    assert scroll_value(d) == 300
    # 换到别的一场：照旧从顶上摆
    d.set_meeting(MeetingDetail.from_api(_long_meeting(31)))
    _spin(lambda: False, 0.2)
    assert scroll_value(d) == 0
    d.hide()


# ── 团队共享 ──────────────────────────────────────────────────────────────

DIRTY_SUMMARY = "# 记录 #7\n> 免责\n## 纪要\n- [x] 回电"


def _archive(mid: int = 7, **kw):
    d = {"meeting_id": mid, "started_at": "2026-09-23 10:36:12", "customer_id": 1,
         "customer_name": "山东冠鲁", "salesperson_username": "sales01", "duration_text": "3 小时 5 分",
         "has_audio": True, "summary_chars": 40, "order_ids": [3], "shared_at": "2026-09-24 08:00:00",
         "title": "幕墙玻璃报价", "tags": ["超白钢化"]}
    d.update(kw)
    return d


def test_archive_list_groups_by_month_and_opens_by_meeting_id() -> None:
    from datetime import datetime

    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from bll.brain.models import ArchivePage
    from ui.widgets.brain.archive_view import ArchiveList

    page = ArchivePage.from_api({"items": [
        _archive(7),
        _archive(8, started_at="2026-09-02 09:00:00", title=None, tags=[]),
        _archive(9, started_at="2026-08-30 14:00:00", title=None, customer_name=None, customer_id=None),
    ], "total": 5})
    lst = _keep(ArchiveList())
    lst.set_items(page.items, today=datetime(2026, 9, 27))
    assert pb.month_headers(lst) == ["9月", "8月"]
    assert [c.mid() for c in lst.cards()] == [7, 8, 9] and lst._cards[0].item().meeting_id == 7  # noqa: SLF001
    c7, c8, c9 = pb.card_for(lst, 7), pb.card_for(lst, 8), pb.card_for(lst, 9)
    assert pb.title_text(c7) == "幕墙玻璃报价" and (c7._customer.texts() or [""])[0] == "山东冠鲁"  # noqa: SLF001
    assert pb.tag_texts(c7) == ["超白钢化"] and c7.when_text() == "9月23日 10:36 录音"
    assert pb.title_text(c8) == "山东冠鲁" and (c8._customer.texts() or [""])[0] == ""  # 标题已是客户名，不重复  # noqa: SLF001
    assert pb.title_text(c9) == "记录 #9"
    for c in (c7, c8, c9):                               # 时长恒「未提供」，服务器那个起止差不显示
        assert "时长未提供" in pb.sub_text(c) and "3 小时" not in pb.sub_text(c)
    assert pb.sub_text(c7) == "销售 sales01 · 时长未提供 · 共享于 2026-09-24 08:00"

    opened = []
    lst.open_requested.connect(opened.append)
    c7.resize(300, 120)
    QTest.mouseClick(c7, Qt.MouseButton.LeftButton)
    QTest.keyClick(c8, Qt.Key.Key_Return)
    assert opened == [7, 8]

    more = []
    lst.more_requested.connect(lambda: more.append(1))
    assert pb.more_button(lst).isHidden()
    lst.set_more("加载更多（共 5 场）", visible=True)
    assert not pb.more_button(lst).isHidden() and pb.more_button(lst).text() == "加载更多（共 5 场）"
    pb.more_button(lst).click()
    assert more == [1]
    lst.set_more("正在取……", visible=True, enabled=False)
    assert not pb.more_button(lst).isEnabled() and pb.more_button(lst).toolTip() == ""   # 灰着不说为什么
    lst.set_more(visible=False)
    assert pb.more_button(lst).isHidden()

    same = pb.card_for(lst, 7)
    lst.set_items(page.items, today=datetime(2026, 9, 27))      # 一样的东西：不重建
    assert pb.card_for(lst, 7) is same
    lst.set_items(page.items[:1], today=datetime(2026, 9, 27))
    assert [c.mid() for c in lst.cards()] == [7] and pb.month_headers(lst) == ["9月"]


def test_archive_views_are_plain_read_only_and_have_no_forbidden_keys() -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QAbstractButton, QLabel, QMenu

    from bll.brain.models import ArchiveDetail, ArchivePage
    from tests.test_plain_text_ui import _offenders, _visible_texts
    from ui.widgets.brain.archive_view import ArchiveDetailView, ArchiveList

    dirty = _archive(7, title="✅ **重点** <b>b</b>", tags=[DIRTY, "**交期**"], customer_name=DIRTY,
                     salesperson_username="**张三** ✅", has_audio=False)
    lst = _keep(ArchiveList())
    lst.set_items(ArchivePage.from_api({"items": [dirty], "total": 1}).items)
    view = _keep(ArchiveDetailView())
    view.set_detail(ArchiveDetail.from_api({"item": dirty, "summary_text": DIRTY_SUMMARY,
                                            "audio_url": None}))
    found = _visible_texts(lst) + _visible_texts(view) + [("总结", view.summary_text())]
    assert not _offenders(found), "\n".join(_offenders(found))
    assert "（已完成）" in view.summary_text() and "##" not in view.summary_text()
    assert "回电" in view.summary_text() and "免责" in view.summary_text()
    # 原先恒摆一条「别人共享的录音在电脑版放不了……」（说明，2026-09-28 铁律 12 删）：没有那颗键就是答案
    assert not any("放不了" in t for t in pb.visible_texts(view))
    assert view.summary_text() in pb.visible_texts(view)
    for w in (lst, view):
        assert w.findChildren(QMenu) == []
        for b in w.findChildren(QAbstractButton):
            said = b.text() + " " + b.accessibleName() + " " + b.toolTip()
            for bad in ("播放", "删除", "共享", "重新生成", "本场信息"):
                assert bad not in said, (bad, said)
        for lab in w.findChildren(QLabel):
            assert lab.textFormat() == Qt.TextFormat.PlainText, lab.objectName()
    box = view._summary                                           # noqa: SLF001
    assert box.isReadOnly() and box.contextMenuPolicy() == Qt.ContextMenuPolicy.NoContextMenu
    assert pb.sub_text(view).startswith("山东冠鲁 <b>重点</b>")       # 有主题：客户名挪到副行
    assert "销售 张三 · 时长未提供" in pb.sub_text(view) and "记录 #7" in pb.sub_text(view)


def test_archive_detail_copy_button_and_both_response_shapes() -> None:
    from bll.brain.models import ArchiveDetail
    from ui.widgets.brain.archive_view import (
        ARCHIVE_SUMMARY_EMPTY,
        COPY_SUMMARY_LABEL,
        ArchiveDetailView,
    )

    view = _keep(ArchiveDetailView())
    assert pb.visible_texts(view) == [] and view.detail() is None        # 还没摆：什么都不说
    copied = []
    view.copy_requested.connect(lambda: copied.append(1))
    view.set_detail(ArchiveDetail.from_api({"meeting": _archive(7, title=None),   # 契约里写的那个名字
                                            "summary_text": "纪要正文"}))
    assert pb.title_text(view) == "山东冠鲁" and "记录 #7" in pb.sub_text(view)
    assert "录音 2026-09-23 10:36" in pb.sub_text(view)
    btn = view._btn_copy                                          # noqa: SLF001
    # 只有图标：悬停与读屏名都是名字本身（铁律 12）
    assert btn.accessibleName() == COPY_SUMMARY_LABEL and btn.toolTip() == COPY_SUMMARY_LABEL
    assert btn.isEnabled()
    btn.click()
    assert copied == [1]
    view.set_detail(ArchiveDetail.from_api({"item": _archive(8), "summary_text": ""}))
    assert view.summary_text() == ARCHIVE_SUMMARY_EMPTY
    assert not btn.isEnabled() and btn.toolTip() == COPY_SUMMARY_LABEL       # 灰着不说为什么，只剩名字
    view.set_detail(None)
    assert view.detail() is None and pb.visible_texts(view) == []


def test_archive_detail_labels_pop_no_english_menu_but_still_copy() -> None:
    """复核 #37：团队视图约定没有菜单，而能选中的标题、副行右键会弹 Qt 自带的英文
    「Copy / Select All」（仓库里没装翻译）。真的点一下右键（走窗口，同人点的一样），一个弹出层都不许有；
    选中复制照旧能用。（原先还有一条说明条，2026-09-28 铁律 12 删了。）"""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QLabel

    from bll.brain.models import ArchiveDetail
    from ui.widgets.brain.archive_view import ArchiveDetailView

    view = _keep(ArchiveDetailView())
    view.resize(700, 500)
    view.set_detail(ArchiveDetail.from_api({"item": _archive(7), "summary_text": "纪要正文"}))
    view.show()
    _spin(lambda: view.windowHandle() is not None and view.windowHandle().isExposed(), 2.0)
    _app.processEvents()
    labels = [w for w in view.findChildren(QLabel)
              if w.objectName() in ("visitDetailTitle", "visitDetailSub", "visitBarText")]
    texts = [w.text() for w in labels]
    assert "幕墙玻璃报价" in texts and len(labels) == 2
    assert not any(w.objectName() == "visitBarText" for w in labels)
    try:
        for lab in labels:
            assert lab.contextMenuPolicy() == Qt.ContextMenuPolicy.NoContextMenu, lab.objectName()
            lab.setSelection(0, 2)                       # 还能选（不可选的标签上 setSelection 不生效）
            assert lab.hasSelectedText(), lab.objectName()
            at = lab.mapTo(view, QPoint(min(lab.width() // 2, 20), lab.height() // 2))
            QTest.mouseClick(view.windowHandle(), Qt.MouseButton.RightButton,
                             Qt.KeyboardModifier.NoModifier, at)
            _app.processEvents()
            assert QApplication.activePopupWidget() is None, lab.objectName()
    finally:
        popup = QApplication.activePopupWidget()
        if popup is not None:
            popup.close()
    title = labels[texts.index("幕墙玻璃报价")]
    title.setSelection(0, len("幕墙玻璃报价"))
    assert title.selectedText() == "幕墙玻璃报价"
    QGuiApplication.clipboard().clear()
    title.setFocus()
    QTest.keyClick(title, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    # 离屏平台上带 Ctrl 的按键之后全局修饰键停在 Ctrl 上（CLAUDE.md），补一次不带修饰键的松开：
    # 不补的话同一个 xdist 进程里后面的选行用例都成了「Ctrl+点」（2026-11-08 查出它让知识库那几份用例偶发红）
    QTest.keyRelease(title, Qt.Key.Key_Control, Qt.KeyboardModifier.NoModifier)
    assert QGuiApplication.clipboard().text() == "幕墙玻璃报价"
    view.hide()
