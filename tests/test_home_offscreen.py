"""首页（activity/home_activity.py，2026-09-24 照抄得到大脑电脑版的主页）。

锁：
- 会话框「有什么可以帮到你的吗？」：Enter 发、Shift+Enter 换行；发出去（空串）框才清；
  没发出去（非空串）话留在框里、原因写在下面；没注入交接口时退回「只填不发」；
- 「你还可以」：四张（目标页没落地的不显示），最多五张，顺序按配置，重复的 key 当场抛；
- 两张接上的卡（2026-10-07 起）：都是先挑云文件夹（可以不选、可以取消），再直接进整理页，
  缺省「转 Excel」+ 加工承揽合同 / 玻璃尺寸统计（立面图）；挑了一单就按 id 交过去、整理页把它名下的文件端出来；
- 首页建起来零副作用（不查库）。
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

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from activity.home_actions import MAX_SLOTS, QuickAction, registry  # noqa: E402
from activity.home_activity import HomeActivity  # noqa: E402
from ui.widgets.prompt_box import PLACEHOLDER  # noqa: E402

_app = QApplication.instance() or QApplication([])

_PAGES = ("chat", "home", "orders", "format", "check", "kb", "settings")


@pytest.fixture
def home():
    page = HomeActivity()
    page._exec_dialogs = False                         # noqa: SLF001
    page._prompt._exec_dialogs = False                 # noqa: SLF001
    page.available_pages = _PAGES
    page.rebuild_actions()
    return page


def _enter(widget, shift=False) -> None:
    mods = Qt.KeyboardModifier.ShiftModifier if shift else Qt.KeyboardModifier.NoModifier
    QTest.keyClick(widget, Qt.Key.Key_Return, mods)
    if shift:
        # 离屏平台上带 Shift 的按键事件之后，Qt 记着的全局修饰键会**停在 Shift 上**
        # （sendEvent 与 QTest.keyClick 两种发法实测都一样），后面所有用例里的
        # `table.selectRow()` 就都成了「Shift+点」、一行都选不中——全套跑时资源 / 知识库 /
        # 词典 / 报价 8 条选行用例因此连带红过。补一次不带修饰键的 Shift 松开，把它清掉。
        QTest.keyRelease(widget, Qt.Key.Key_Shift, Qt.KeyboardModifier.NoModifier)


def test_the_prompt_asks_what_the_user_asked_for(home) -> None:
    assert PLACEHOLDER == "有什么可以帮到你的吗？"
    assert home._prompt._input.placeholderText() == PLACEHOLDER      # noqa: SLF001


def test_enter_sends_and_a_sent_box_clears(home) -> None:
    got = []
    home.ai_submitter = lambda text, paths: got.append((text, paths)) or ""
    home._prompt.set_text("最近一次核对发现了什么？")                    # noqa: SLF001
    _enter(home._prompt._input)                                       # noqa: SLF001
    assert got == [("最近一次核对发现了什么？", [])]
    assert home._prompt.text() == "", "发出去了框要清"                    # noqa: SLF001


def test_shift_enter_is_a_newline_and_empty_does_not_send(home) -> None:
    got = []
    home.ai_submitter = lambda text, paths: got.append(text) or ""
    _enter(home._prompt._input)                                       # noqa: SLF001
    assert got == [], "空框不发"
    home._prompt.set_text("第一行")                                     # noqa: SLF001
    assert not home._prompt._send_btn.isEnabled() is False            # noqa: SLF001 - 有字就亮
    _enter(home._prompt._input, shift=True)                           # noqa: SLF001
    assert got == []


def test_a_refused_send_keeps_the_text_and_says_why(home) -> None:
    home.ai_submitter = lambda text, paths: "明言AI 正在回答上一个问题"
    home._prompt.set_text("再问一句")                                   # noqa: SLF001
    home._prompt._on_send()                                           # noqa: SLF001
    assert home._prompt.text() == "再问一句"                            # noqa: SLF001
    assert "正在回答" in home._note.text() and not home._note.isHidden()  # noqa: SLF001


def test_without_a_submitter_it_only_prefills(home) -> None:
    asked = []
    home.ask_ai.connect(asked.append)
    home._prompt.set_text("问一句")                                     # noqa: SLF001
    home._prompt._on_send()                                           # noqa: SLF001
    assert asked == ["问一句"]


def test_files_dropped_on_home_are_attached_not_imported(home) -> None:
    home.on_files_dropped(["D:/x/料单.xls"])
    assert home._prompt.paths() == ["D:/x/料单.xls"]                   # noqa: SLF001
    assert home._prompt._send_btn.isEnabled(), "只有附件也能发"          # noqa: SLF001


def test_quick_actions_are_the_four_the_user_named(home) -> None:
    full = [a.title for a in registry(_PAGES + ("customers",))]
    # 2026-10-08：第四张「添加知识库」换成「新建订单文件夹」
    assert full == ["导出合同", "图纸信息提取", "添加客户信息", "新建订单文件夹"]
    # 客户页还没落地：「添加客户信息」不显示（不摆一张点了没反应的卡）
    assert [c.key for c in home._qa_row.cards] == ["export_contract", "drawing_extract",  # noqa: SLF001
                                                    "new_order_folder"]


def test_new_order_folder_goes_to_resources_and_an_old_config_still_shows_it(home) -> None:
    calls = []
    home.navigate_handler = lambda page, params: calls.append((page, params)) or ""
    home.run_quick_action("new_order_folder")
    assert calls == [("orders", {"focus": "new_folder"})]
    # 老机器 ui.yaml 里冻着 add_kb：认不得、跳过，新卡补在后面（落在原来那一格）
    got = registry(_PAGES + ("customers",),
                   order=["export_contract", "drawing_extract", "add_customer", "add_kb"])
    assert [a.key for a in got] == ["export_contract", "drawing_extract", "add_customer", "new_order_folder"]


def test_the_registry_takes_more_than_five_and_still_has_a_cap() -> None:
    """2026-10-26 起一排放不下就左右滑，「最多五张」那道上限放开；`MAX_SLOTS` 只剩一道护栏。"""
    fifth = QuickAction("daily", "今天的核对小结", "check", "check")
    sixth = QuickAction("more", "多一张", "check", "check")
    got = registry(_PAGES + ("customers",), extra=(fifth, sixth), hidden=[],
                   order=["export_contract", "drawing_extract", "add_customer", "new_order_folder",
                          "daily", "more"])
    assert [a.key for a in got][-2:] == ["daily", "more"] and len(got) == 6, "五张以上照摆"
    many = tuple(QuickAction(f"x{i}", f"第{i}张", "check", "check") for i in range(MAX_SLOTS + 3))
    assert len(registry(_PAGES + ("customers",), extra=many, hidden=[])) == MAX_SLOTS >= 10
    with pytest.raises(ValueError):
        registry(_PAGES, extra=(QuickAction("new_order_folder", "重复", "book", "orders"),))


def test_a_card_the_frozen_config_never_heard_of_still_shows() -> None:
    """用户的 ui.yaml 冻在第一次存设置那天：以后加的卡没写进他那份 quick_actions，也要摆出来。"""
    fifth = QuickAction("daily", "今天的核对小结", "check", "check")
    got = registry(_PAGES + ("customers",), extra=(fifth,),
                   order=["export_contract", "drawing_extract", "add_customer", "new_order_folder"])
    assert [a.key for a in got][-1] == "daily"
    got = registry(_PAGES, order=["new_order_folder", "export_contract"])
    assert [a.key for a in got] == ["new_order_folder", "export_contract", "drawing_extract"], "顺序仍听配置的"


def test_export_contract_with_a_current_order_goes_straight_to_the_organize_page(home) -> None:
    """2026-10-07：不进资源页，直接进整理页、缺省加工承揽合同；单**按 id** 交接（2026-09-24 复核 #2 / #7）。
    离屏不弹窗时有当前单就当挑了它。"""
    calls = []
    home.context_provider = lambda: {"order_id": 7, "order_no": "HT-1"}
    home.navigate_handler = lambda page, params: calls.append((page, params)) or "已打开"
    said = home.run_quick_action("export_contract")
    assert calls == [("format", {"target": "xlsx", "option": "contract", "order_id": 7,
                                 "focus": "pick_order_file"})]
    assert said == "已打开"
    # 跳了页：那一句是目标页给 AI 的话，不写到首页那一行上（2026-09-28 铁律 12）
    assert home._note.isHidden() and home._note.text() == ""          # noqa: SLF001


def test_export_contract_without_an_order_goes_to_the_organize_page_anyway(home, monkeypatch) -> None:
    """「也可以不选文件夹直接去界面里」：没挑单也进整理页，只是不带单、不端挑文件的窗。"""
    from bll.store import db, order_ops

    class _Conn:
        def close(self):
            pass

    monkeypatch.setattr(db, "connect", lambda *a, **k: _Conn())
    monkeypatch.setattr(order_ops, "orders_for_selector", lambda conn, names: [])
    calls = []
    home.navigate_handler = lambda page, params: calls.append((page, params)) or ""
    home.run_quick_action("export_contract")
    assert calls == [("format", {"target": "xlsx", "option": "contract"})]


def test_export_contract_when_orders_cannot_be_listed_says_the_real_reason(home, monkeypatch) -> None:
    from bll.store import db

    def boom(*a, **k):
        raise OSError("还没登录公司账号")

    monkeypatch.setattr(db, "connect", boom)
    said = home.run_quick_action("export_contract")
    assert "列不出订单" in said and "还没登录公司账号" in said, "列不出不等于没有"


def _picker(monkeypatch, *, choose=None, skip=False, cancel=False):
    """把挑云文件夹那扇窗换成当场返回：挑第 `choose` 行 / 点「不选文件夹」/ 取消。记下它收到了什么。"""
    from bll.store import db, order_ops
    from ui.widgets import order_picker_dialog as picker_mod

    class _Conn:
        def close(self):
            pass

    orders = [{"id": 3, "contract_no": "HT-3", "project_name": "甲"},
              {"id": 7, "contract_no": "HT-7", "project_name": "乙"}]
    monkeypatch.setattr(db, "connect", lambda *a, **k: _Conn())
    monkeypatch.setattr(order_ops, "orders_for_selector", lambda conn, names: orders)
    seen: dict = {}

    def fake_exec(dlg):
        seen["title"] = dlg.windowTitle()
        seen["highlighted"] = dlg._list.currentItem().data(picker_mod._ROLE_ORDER)["id"]  # noqa: SLF001
        seen["skip_btn"] = dlg._skip is not None and dlg._skip.text()                 # noqa: SLF001
        if cancel:
            return 0
        if skip:
            dlg._skip.click()                                                           # noqa: SLF001
            return 1
        dlg._list.setCurrentRow(choose)                                                 # noqa: SLF001
        dlg._accept()                                                                   # noqa: SLF001
        return 1

    monkeypatch.setattr(picker_mod.OrderPickerDialog, "exec", fake_exec)
    return seen


def test_export_contract_picks_a_cloud_folder_first(home, monkeypatch) -> None:
    seen = _picker(monkeypatch, choose=0)
    home._exec_dialogs = True                                                    # noqa: SLF001
    home.context_provider = lambda: {"order_id": 7}
    calls = []
    home.navigate_handler = lambda page, params: calls.append((page, params)) or ""
    home.run_quick_action("export_contract")
    assert seen["skip_btn"] == "不选文件夹" and "选云文件夹" in seen["title"]
    assert seen["highlighted"] == 7, "资源页正开着的那一单先高亮着"
    assert calls == [("format", {"target": "xlsx", "option": "contract", "order_id": 3,
                                 "focus": "pick_order_file"})]


def test_skipping_the_folder_still_goes_to_the_organize_page(home, monkeypatch) -> None:
    _picker(monkeypatch, skip=True)
    home._exec_dialogs = True                                                    # noqa: SLF001
    calls = []
    home.navigate_handler = lambda page, params: calls.append((page, params)) or ""
    home.run_quick_action("drawing_extract")
    assert calls == [("format", {"target": "xlsx", "option": "glass_takeoff"})]


def test_cancelling_the_folder_goes_nowhere(home, monkeypatch) -> None:
    _picker(monkeypatch, cancel=True)
    home._exec_dialogs = True                                                    # noqa: SLF001
    calls = []
    home.navigate_handler = lambda page, params: calls.append((page, params)) or ""
    said = home.run_quick_action("drawing_extract")
    assert calls == [] and said == "没有选文件夹，图纸信息提取没有做。"
    # 没跳成：那是首页自己的结果，照写在下面
    assert home._note.text() == said and not home._note.isHidden()               # noqa: SLF001


def test_drawing_extract_picks_a_folder_and_defaults_to_the_glass_takeoff(home, monkeypatch) -> None:
    _picker(monkeypatch, choose=1)
    home._exec_dialogs = True                                                    # noqa: SLF001
    calls = []
    home.navigate_handler = lambda page, params: calls.append((page, params)) or ""
    home.run_quick_action("drawing_extract")
    assert calls == [("format", {"target": "xlsx", "option": "glass_takeoff", "order_id": 7,
                                 "focus": "pick_order_file"})]



def test_building_home_touches_no_database(monkeypatch) -> None:
    from bll.store import db

    def boom(*a, **k):
        raise AssertionError("首页建起来就连库了")

    monkeypatch.setattr(db, "connect", boom)
    HomeActivity()


def test_home_text_is_plain(home) -> None:
    from tests.test_plain_text_ui import _pictograph_in

    texts = [home._prompt._input.placeholderText()]                  # noqa: SLF001
    for card in home._qa_row.cards:                                   # noqa: SLF001
        texts += [card.text(), card.toolTip()]
    assert not [t for t in texts if _pictograph_in(t)]


def test_quick_action_cards_carry_only_their_names(home) -> None:
    """「你还可以」的卡上只有名字（2026-09-28 铁律 12）：照抄得到的那一行灰字副标题、
    悬停里那句说明都删了——读屏名就是名字，悬停空着。"""
    cards = home._qa_row.cards                                        # noqa: SLF001
    assert cards
    for card in cards:
        assert card.accessibleName() == card.text() and card.text()
        assert card.toolTip() == ""
        assert not hasattr(card, "subtitle")


# ---------------------------------------------------------------- 整理页的 run 参数

def test_format_run_goes_through_the_page_own_confirm(monkeypatch, tmp_path) -> None:
    from activity.format_activity import FormatActivity

    page = FormatActivity()
    page._exec_dialogs = False                                        # noqa: SLF001
    ran = []
    monkeypatch.setattr(page, "_on_confirm", lambda: ran.append(1))
    monkeypatch.setattr(page, "_convert_blocked", lambda target: "")
    dwg = tmp_path / "A.dxf"
    dwg.write_text("0\nEOF\n", encoding="utf-8")
    said = page.apply_params({"paths": [str(dwg)], "target": "xlsx", "option": "", "run": True})
    _app.processEvents()
    assert page._current_target() == "xlsx"                           # noqa: SLF001
    assert ran == [1], "开跑走的是这一页自己的「确认」"
    assert "开始转" in said


def test_format_run_refuses_when_a_gate_says_no(monkeypatch) -> None:
    from activity.format_activity import FormatActivity

    page = FormatActivity()
    ran = []
    monkeypatch.setattr(page, "_on_confirm", lambda: ran.append(1))
    said = page.apply_params({"target": "xlsx", "run": True})
    _app.processEvents()
    assert ran == [], "拦下了就不开跑"
    assert "没有开始转" in said and "框里还没有文件" in said


def test_format_unknown_target_is_reported() -> None:
    from activity.format_activity import FormatActivity

    page = FormatActivity()
    assert "不认识" in page.apply_params({"target": "mp4"})


def test_entering_home_alone_touches_no_database(home, monkeypatch) -> None:
    """2026-09-24 第六步：进首页会列订单文件夹——但那是资源页那一份在列；单独建的首页没接上它，
    进门什么库都不碰，回话也不替没列过的东西报数。"""
    from bll.store import db

    def boom(*a, **k):
        raise AssertionError("单独建的首页进门就连库了")

    monkeypatch.setattr(db, "connect", boom)
    assert home.on_enter({"prefill": "问一句"}) == "已打开首页。话已经填在输入框里。"
    assert home.on_enter() == ""
