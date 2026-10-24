"""页面导航与动作契约测试（离屏）。

背景（2026-08-28）：各页原先**零跳转**——想从核对页去订单页只能靠一句死文案，
用户得自己在侧栏找。而 AI 要能「打开核对页并定位到这 8 条错误」也需要这条通道。

锁四件事：
1. 页面 emit navigate → 壳层真的切页；
2. `_go(key)` 的旧调用不破（main.py 的自检循环依赖它）；
3. 带参数跳转会走到 on_enter/apply_params，并返回中文结果（AI 回灌用）；
4. 提示条的按钮点下去能发出正确的跳转请求。

这一份的窗口都**不 show**（`main.py --selftest` 走的就是这种窗口）：分栏开没开只能判
`is_*()`（看 isHidden），宽度在没 show 的窗口上不可信（2026-09-24 改版那条约定）。
2026-09-24 起对话从左边常驻栏挪到右半边、启动时收着；`_go("chat")` 打开的是占满工作区的
明言AI 页（照抄得到大脑，CLAUDE.md「外壳换成得到大脑那样」第 2 点）。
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


def _window():
    from activity.main_window import MainWindow

    return MainWindow()


# ---------------------------------------------------------------- 基础导航

def test_legacy_go_still_works() -> None:
    """`_go(key)` 不带参数的旧调用必须继续可用（main.py 自检循环靠它）。

    对话不在页面栈里，所以 `_go("chat")` 不切栈——`_pages` 里仍有它（自检要遍历）。
    2026-09-24 起它打开的是**占满工作区的明言AI 页**（原先是「展开左边的对话栏」）；
    新加的首页 "home" 也在 `_pages` 里，同样要走得通。
    """
    win = _window()
    keys = list(win._pages)  # noqa: SLF001
    assert "home" in keys and "chat" in keys
    for key in keys:
        said = win._go(key)  # noqa: SLF001
        assert isinstance(said, str) and said, f"_go({key!r}) 没回话"
        if key == "chat":
            # 窗口没 show：判开没开只看 isHidden（is_chat_page），不看宽度
            assert win.is_chat_page(), "_go('chat') 没把明言AI 页打开"
        else:
            assert win.is_workspace_open(), f"_go({key!r}) 之后工作区还收着"
            assert win._stack.currentWidget() is win._pages[key]  # noqa: SLF001
            assert win.current_page_key() == key


def test_go_returns_chinese_result() -> None:
    """返回中文人话——AI 跳转后这句会作为工具结果回灌给模型。"""
    win = _window()
    msg = win._go("check")  # noqa: SLF001
    assert isinstance(msg, str)
    assert "核对" in msg or "已打开" in msg
    # 未知页面如实说，不静默
    bad = win._go("no_such_page")  # noqa: SLF001
    assert "没有" in bad


def test_page_navigate_signal_switches_page() -> None:
    """页面 emit navigate → 壳层切页（页面之间不互相持有引用）。"""
    win = _window()
    win._go("orders")  # noqa: SLF001
    orders = win._pages["orders"]  # noqa: SLF001

    orders.navigate.emit("check", None)
    _app.processEvents()
    assert win._stack.currentWidget() is win._pages["check"]  # noqa: SLF001


def test_page_go_helper() -> None:
    """PageActivity.go() 是页面内部发起跳转的便捷方法。"""
    win = _window()
    win._go("check")  # noqa: SLF001
    win._pages["check"].go("orders")  # noqa: SLF001
    _app.processEvents()
    assert win._stack.currentWidget() is win._pages["orders"]  # noqa: SLF001


# ---------------------------------------------------------------- 参数与生命周期

def test_params_reach_apply_params() -> None:
    """带参数跳转要走到 apply_params，并把中文结果返回。"""
    from activity._base import PageActivity

    win = _window()
    seen: list[dict] = []

    class Probe(PageActivity):
        page_key = "orders"
        page_title = "订单"

        def apply_params(self, params: dict) -> str:
            seen.append(params)
            return f"已定位到 {params.get('focus')}"

    probe = Probe()
    win._pages["orders"] = probe          # noqa: SLF001
    win._stack.addWidget(probe)           # noqa: SLF001

    msg = win._go("orders", {"focus": "import"})  # noqa: SLF001
    assert seen == [{"focus": "import"}]
    assert msg == "已定位到 import"


def test_enter_leave_lifecycle() -> None:
    from activity._base import PageActivity

    win = _window()
    events: list[str] = []

    class Probe(PageActivity):
        page_key = "kb"
        page_title = "记录库"

        def on_enter(self, params=None) -> None:
            events.append("enter")

        def on_leave(self) -> None:
            events.append("leave")

    probe = Probe()
    win._pages["kb"] = probe       # noqa: SLF001
    win._stack.addWidget(probe)    # noqa: SLF001

    win._go("kb")        # noqa: SLF001 - 进入
    win._go("orders")    # noqa: SLF001 - 离开
    assert events == ["enter", "leave"]


def test_history_and_back() -> None:
    """历史只记页面栈里的页；对话不在栈里，不参与前进后退
    （从明言AI 页返回那一截由 tests/test_shell_layout_offscreen.py 锁）。"""
    win = _window()
    win._go("pricing")  # noqa: SLF001
    win._go("orders")   # noqa: SLF001
    win._go("check")    # noqa: SLF001

    assert win.go_back() is True
    assert win._stack.currentWidget() is win._pages["orders"]  # noqa: SLF001
    assert win.go_back() is True
    assert win._stack.currentWidget() is win._pages["pricing"]  # noqa: SLF001


def test_history_is_bounded() -> None:
    """历史有上限，长时间使用不会无限增长。"""
    win = _window()
    for _ in range(40):
        win._go("chat")     # noqa: SLF001
        win._go("orders")   # noqa: SLF001
    assert len(win._history) <= win._HISTORY_MAX  # noqa: SLF001


def test_stage_changed_signal_reaches_shell() -> None:
    """页面通知阶段变化 → 壳层收到（阶段条落地前先只刷底栏，不该抛异常）。"""
    win = _window()
    win._pages["orders"].notify_stage_changed()  # noqa: SLF001
    _app.processEvents()


# ---------------------------------------------------------------- 提示条

def test_hint_bar_emits_navigate() -> None:
    from ui.widgets.hint_bar import HintBar

    bar = HintBar()
    got: list[tuple] = []
    bar.navigate.connect(lambda page, params: got.append((page, params)))

    assert bar.isHidden()
    bar.show_hint("库里还没有单据。", action="去导入", page="chat",
                  params={"focus": "import"})
    assert not bar.isHidden()
    bar._action.click()  # noqa: SLF001
    assert got == [("chat", {"focus": "import"})]

    bar.clear()
    assert bar.isHidden()


def test_hint_bar_alt_action() -> None:
    """不跳页的动作按钮（如「立即重跑核对」）发 triggered。"""
    from ui.widgets.hint_bar import HintBar

    bar = HintBar()
    fired: list[str] = []
    bar.triggered.connect(fired.append)
    bar.show_hint("还没跑过核对。", alt_action="立即重跑", alt_signal="rerun_check")
    bar._alt.click()  # noqa: SLF001
    assert fired == ["rerun_check"]


def test_pages_show_actionable_hint_when_empty(tmp_path, monkeypatch) -> None:
    """空库时两页都不弹提示条（2026-09-28 铁律 12 起核对页也不弹）。

    2026-09-08 用户第 2 条：**接单页不再有这条提示**——「库里还没有单据，点导入资料…」
    每次刷新都念一遍，而「导入资料」本来就是常驻按钮，劝一遍没有新信息。空表自己会说话。
    核对页那条原先留着（「核对没跑」+ 一颗指路键），2026-09-28 铁律 12 连同指路键一起删了。
    """
    from bll.store import db as db_mod

    db_path = str(tmp_path / "empty.db")
    db_mod.connect(db_path).close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))

    from activity.check_activity import CheckActivity
    from activity.orders_activity import OrdersActivity

    orders = OrdersActivity()
    orders.refresh()
    assert orders._bar.isHidden()              # noqa: SLF001 - 刷新不再弹提示条
    assert orders._hint.text() == ""           # noqa: SLF001

    check = CheckActivity()
    check.refresh()
    # 2026-09-28 铁律 12：空库那条提示条与「去资源页导入」指路键删了，核对页空着就空着
    assert check._bar.isHidden() and check._hint.text() == ""  # noqa: SLF001


# ---------------------------------------------------------------- 明言AI 栏（原「对话常驻」）

def test_chat_panel_collapses_and_reopens() -> None:
    """对话栏可折叠：折起来工作区占满，再展开回来。

    2026-09-24 起启动时 AI 栏收着，所以先展开再收。窗口没 show（自检那种）：
    「真折没了」= 那一格 `isHidden()`，不是宽度 0（没 show 的窗口宽度本来就不可信，
    收起也不许只把宽度拖成 0、留一根孤零零的分隔条）。
    """
    win = _window()
    assert not win.is_chat_open()           # 启动收着

    assert win.toggle_chat() is True
    assert win.is_chat_open() and win.is_workspace_open(), "展开应是右半边，工作区还在"

    assert win.toggle_chat() is False
    assert win._chat_holder.isHidden(), "没真折没"          # noqa: SLF001
    assert win.is_workspace_open() and win.chat_width() == 0

    assert win.toggle_chat() is True
    assert win.is_chat_open()


def test_go_chat_expands_collapsed_panel() -> None:
    """折起来之后 AI 说「我们聊聊」也能把它叫回来（现在叫回来的是明言AI 页）。"""
    win = _window()
    win.toggle_chat()
    win.toggle_chat()
    assert not win.is_chat_open()
    said = win._go("chat")                  # noqa: SLF001
    assert win.is_chat_open() and win.is_chat_page()
    assert "对话" in said


def test_ask_ai_prefills_but_does_not_send() -> None:
    """阶段底栏的「问 AI」只起个头，发不发由用户决定（人在环）。"""
    win = _window()
    win._ask_ai("我现在该做什么？")          # noqa: SLF001
    assert "我现在该做什么？" in win._chat._input.toPlainText()  # noqa: SLF001
    # 没有真的发出去：消息流里没有用户气泡
    assert win._chat._worker is None         # noqa: SLF001


def test_prefill_never_clobbers_user_typing() -> None:
    """用户自己打了一半的字，绝不能被引导文案覆盖掉。"""
    win = _window()
    win._chat._input.setPlainText("我自己打的半句")   # noqa: SLF001
    win._ask_ai("引导文案")                            # noqa: SLF001
    assert win._chat._input.toPlainText() == "我自己打的半句"  # noqa: SLF001


# ---------------------------------------------------------------- AI 操作界面

def test_ai_navigation_switches_page_and_returns_chinese() -> None:
    """AI 的界面动作：翻译 → 切页 → 拿到中文结果。

    ⚠ 这一条**打桩了 `_resume_with`**，所以它只验「翻译与切页」这一段，
    验不了回灌。2026-08-29 的教训：bug 17 就藏在被这个桩替换掉的那段代码里，
    桩让 611 项测试全绿而用户一用就卡死。
    **真正管回灌的是 `tests/test_chat_resume_timing.py`（真 QThread、不打桩）——
    改这条时别顺手把那一份删了。**
    """
    win = _window()
    win._go("orders")  # noqa: SLF001

    said: list[str] = []
    win._chat._resume_with = said.append          # noqa: SLF001 - 截住回灌
    win._chat._on_ui_action({                     # noqa: SLF001
        "action": "open_page", "name": "open_page", "arguments": {"page": "check"}})

    assert win._stack.currentWidget() is win._pages["check"]   # noqa: SLF001
    assert said and "核对" in said[0]


def test_ai_navigation_to_unknown_page_is_reported_not_faked() -> None:
    """页面不存在时如实回灌，且**不许乱跳**（铁律 3）。"""
    win = _window()
    win._go("orders")  # noqa: SLF001
    before = win._stack.currentWidget()  # noqa: SLF001

    said: list[str] = []
    win._chat._resume_with = said.append          # noqa: SLF001
    win._chat._on_ui_action({                     # noqa: SLF001
        "action": "open_page", "name": "open_page", "arguments": {"page": "生产排程"}})

    assert win._stack.currentWidget() is before   # noqa: SLF001 - 一动没动
    assert said and "没有叫" in said[0]


def test_ai_navigation_handler_is_wired_to_shell() -> None:
    """对话面板的 navigate_handler 必须由壳层挂上，否则 AI 拿不到执行结果。"""
    win = _window()
    assert callable(win._chat.navigate_handler)    # noqa: SLF001
    assert win._chat.navigate_handler("kb", {}).startswith("已打开")  # noqa: SLF001
    assert "没有叫" in win._chat.navigate_handler("dwg", {})          # noqa: SLF001 - 图纸页已裁


# ---------------------------------------------------------------- 页面定位

def test_check_page_filters_by_severity(tmp_path, monkeypatch) -> None:
    """AI 说「这 8 条错误」时，核对页要真的筛出错误行，不是只切个页。"""
    from bll.store import db as db_mod

    db_path = str(tmp_path / "c.db")
    conn = db_mod.connect(db_path)
    conn.execute(
        "INSERT INTO check_runs(id, order_id, passed, summary, checked_rules_json)"
        " VALUES(1, NULL, 0, '', '[]')")
    for sev, n in (("error", 3), ("warning", 5)):
        for i in range(n):
            conn.execute(
                "INSERT INTO check_findings(check_run_id, severity, rule_id, message,"
                " where_text, expected, actual) VALUES(1,?,?,?,'','','')",
                (sev, f"{sev}-{i}", "说明"))
    conn.commit()
    conn.close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))

    from activity.check_activity import CheckActivity

    page = CheckActivity()
    said = page.on_enter({"severity": "error"})

    assert "3" in said and "错误" in said

    # 2026-09-20 起这张表装的是**报告**：一条发现占好几行，抬头与小标题那几行
    # 恒可见（藏掉报告就散架）——所以数的是**看得见几条发现**，不是几行。
    def _findings_on_screen() -> int:
        seen = set()
        for r in range(page._table.rowCount()):              # noqa: SLF001
            if page._table.isRowHidden(r):                   # noqa: SLF001
                continue
            idx = page._finding_at(r)                        # noqa: SLF001
            if idx >= 0:
                seen.add(idx)
        return len(seen)

    assert _findings_on_screen() == 3

    # 「看全部」恢复
    page._clear_filter()                                     # noqa: SLF001
    assert _findings_on_screen() == 8


def test_check_page_reports_when_no_such_severity(tmp_path, monkeypatch) -> None:
    """筛不出东西时如实说，不假装定位了（铁律 3）。"""
    from bll.store import db as db_mod

    db_path = str(tmp_path / "c.db")
    conn = db_mod.connect(db_path)
    conn.execute(
        "INSERT INTO check_runs(id, passed, summary, checked_rules_json)"
        " VALUES(1, 1, '', '[]')")
    conn.execute(
        "INSERT INTO check_findings(check_run_id, severity, rule_id, message,"
        " where_text, expected, actual) VALUES(1,'warning','w','看一眼','','','')")
    conn.commit()
    conn.close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))

    from activity.check_activity import CheckActivity

    said = CheckActivity().on_enter({"severity": "error"})
    assert "没有错误级" in said or "没有" in said
    assert "1" in said         # 说清还有 1 条别的


def test_orders_page_locates_row(tmp_path, monkeypatch) -> None:
    from bll.store import db as db_mod

    db_path = str(tmp_path / "o.db")
    conn = db_mod.connect(db_path)
    for task_no, customer in (("JX260801004.1", "山东冠鲁"), ("JX260801005.1", "别家")):
        conn.execute(
            "INSERT INTO task_sheets(task_no, customer, project_name)"
            " VALUES(?,?,'歇甲庄')", (task_no, customer))
    conn.commit()
    conn.close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))

    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    said = page.on_enter({"keyword": "JX260801004.1"})
    # 2026-10-04 D2 起不再选中一张看不见的表里的行：命中几张、归没归单如实说
    # （2026-10-23 只用订单号：任务单号不再当名字摆出来，归了单就进那一单的文件夹、那一句点名订单号）
    assert "含「JX260801004.1」的生产任务单有 1 张" in said and "还没归到任何一单" in said, said
    said = page.on_enter({"keyword": "歇甲庄"})
    assert "含「歇甲庄」的生产任务单有 2 张，按第一张定位" in said, said

    said = page.on_enter({"keyword": "查无此单"})
    assert "没找到" in said and "查无此单" in said


def test_dict_page_switches_tab() -> None:
    """反馈第 5 条：AI 要能把人直接带到对的页签上。"""
    from activity.dict_activity import DictActivity

    page = DictActivity()
    said = page.apply_params({"focus": "skills"})
    assert page._tabs.currentIndex() == 1       # noqa: SLF001
    said = page.apply_params({"focus": "normalize"})
    assert page._tabs.currentIndex() == 0       # noqa: SLF001
    assert "归一词典" in said

    # 话术库 2026-10-08 撤了：老名字落到 AI 规矩，并说一句
    said = page.apply_params({"focus": "remarks"})
    assert page._tabs.currentIndex() == 1 and "话术库已经撤掉" in said   # noqa: SLF001

    said = page.apply_params({"focus": "别的页签"})
    assert "没有" in said
