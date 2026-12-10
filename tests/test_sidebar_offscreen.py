"""左侧边栏（ui/widgets/sidebar.py，2026-09-24 照抄得到大脑的侧栏）。

原先顶部阶段条那一批测试的意图搬到这里：
- 阶段状态**只读**地挂在导航项上：卡住的那一步红角标；点一下只是去那一页，不改状态；
- 头像块三种状态：单机（改版起也显示，不再藏）/ 已登录 / 未登录（说清看不到单价、为什么）；
- 2026-09-28 铁律 12「界面上不写提示」：角标不配悬停说明（原先「悬停说为什么卡住」）；导航项只在图标轨上
  悬停说名字；搜索框悬停就是「搜索」；两个右键菜单不开悬停、灰着的菜单项不说为什么；头像块的悬停只放
  身份的数据（为什么没登录的原因），不接「到设置页…」这类下一步；
- 双开窗口的入口（导航项右键）与退出（头像菜单最后一条）；
- 收成图标轨；
- 所有文字纯中文、没有图形字符（铁律 5）。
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

from bll.workflow.stages import StageState  # noqa: E402
from tests.test_plain_text_ui import _pictograph_in  # noqa: E402
from ui.widgets.sidebar import STAGE_TO_NAV, Sidebar  # noqa: E402
from tests import probes_shell as ps  # noqa: E402

_app = QApplication.instance() or QApplication([])

# 2026-10-26「报价」挪进「文件与知识」那一组，排在核对后面
_ALL = ["home", "orders", "chat", "format", "check", "pricing", "kb", "customers", "meetings", "settings"]


def _states(**overrides):
    base = {
        "intake": StageState("intake", "接单", state="done", detail="已导入 3 份"),
        "format": StageState("format", "格式", state="done"),
        "check": StageState("check", "核对", state="blocked", badge="8 个错误",
                            detail="料单与合同有 8 处对不上"),
        "quote": StageState("quote", "报价", state="pending", detail="等核对通过"),
        "deliver": StageState("deliver", "交付", state="pending"),
    }
    base.update(overrides)
    return list(base.values())


def test_only_the_pages_passed_in_get_an_item() -> None:
    bar = Sidebar(pages=["home", "orders", "chat", "settings"])
    assert set(bar.buttons) == {"home", "orders", "chat", "settings"}
    full = Sidebar(pages=_ALL)
    assert list(full.buttons) == _ALL
    assert [full.buttons[k].label for k in _ALL] == [
        "首页", "资源", "明言AI", "整理", "核对", "报价", "知识库", "客户", "会话记录", "设置"]


def test_every_stage_lands_on_a_nav_item() -> None:
    assert set(STAGE_TO_NAV.values()) <= set(_ALL)


def test_a_blocked_stage_shows_its_badge_and_why() -> None:
    """卡住那一项挂红角标（字是算出来的数据）；**为什么卡住不进悬停**（铁律 12，名字留着没改：
    「why」从悬停挪走了，看角标上的数就知道卡在哪）。"""
    bar = Sidebar(pages=_ALL)
    bar.set_states(_states())
    check = bar.buttons["check"]
    assert check.badge_text() == "8 个错误" and ps.badge_tone(check) == "blocked"
    assert "对不上" not in check.toolTip() and check._badge.toolTip() == ""      # noqa: SLF001
    assert check.toolTip() in ("", check.label), check.toolTip()
    assert bar.buttons["orders"].badge_text() == "", "资源那一项没卡住，不挂红"
    assert "等核对通过" not in bar.buttons["orders"].toolTip(), "阶段说明不进悬停"
    bar.set_collapsed(False)
    assert check.toolTip() == "", "展开时字就在键上，不另配悬停"


def test_clicking_only_navigates_and_never_changes_states() -> None:
    bar = Sidebar(pages=_ALL)
    states = _states()
    bar.set_states(states)
    got = []
    bar.nav_requested.connect(got.append)
    bar.buttons["check"].click()
    assert got == ["check"]
    assert states[2].state == "blocked", "界面上的点击绝不写阶段状态"
    assert not bar.buttons["check"].isChecked(), "高亮由壳层切过去之后再设，点了没切成不许亮"


def test_set_current_maps_folded_and_transient_pages() -> None:
    bar = Sidebar(pages=_ALL)
    bar.set_current("deliver")
    assert bar.current() == "orders" and bar.buttons["orders"].isChecked()
    bar.set_current("pricing")
    assert bar.current() == "pricing", "报价 2026-10-21 起是侧栏上自己的一项"
    bar.set_current("check")
    bar.set_current("excel")
    assert bar.current() == "check", "过路页不改高亮"
    assert sum(b.isChecked() for b in bar.buttons.values()) == 1


def _has_colour(img, want, *, tol: int = 24) -> bool:
    from PySide6.QtGui import QColor

    w = QColor(want)
    for y in range(img.height()):
        for x in range(img.width()):
            c = QColor(img.pixel(x, y))
            if (abs(c.red() - w.red()) <= tol and abs(c.green() - w.green()) <= tol
                    and abs(c.blue() - w.blue()) <= tol):
                return True
    return False


def test_the_checked_item_paints_its_icon_in_the_accent_colour() -> None:
    """2026-10-12（人性化改动第 7 条的那一半「侧栏选中项字用主色」）：选中那一项的图标与名字用 `accent.primary`、
    别的项仍是正文色；颜色画时现取，配对 accent.primary / bg.navActive 在 test_theme_tokens 里。"""
    from bll.widgets.theme import tokens

    bar = Sidebar(pages=_ALL)
    bar.resize(bar.width(), 800)
    bar.show()
    _app.processEvents()
    bar.set_collapsed(True)
    bar.set_current("check")
    _app.processEvents()
    accent = tokens()["accent.primary"]
    checked = bar.buttons["check"]
    other = bar.buttons["home"]
    icon_of = lambda b: b.grab(b.icon_rect()).toImage()          # noqa: E731
    assert _has_colour(icon_of(checked), accent), "选中项的图标该是主色"
    assert not _has_colour(icon_of(other), accent), "没选中的项图标不该是主色"
    bar.set_collapsed(False)
    _app.processEvents()
    assert _has_colour(icon_of(checked), accent), "展开态选中项的图标也是主色"
    bar.close()


def test_rail_mode_hides_words_and_shows_only_blocked_dots() -> None:
    bar = Sidebar(pages=_ALL)
    bar.set_states(_states(format=StageState("format", "格式", state="active", badge="2/3")))
    bar.set_collapsed(True)
    assert ps.is_rail(bar)
    # 图标轨上字藏起来了，悬停说名字——**只是名字**（铁律 12，原先还拼着卡住的原因）
    assert bar.buttons["check"].text() == "" and bar.buttons["check"].toolTip() == "核对"
    assert not bar.buttons["check"]._badge.isHidden(), "卡住的那一项在图标轨上也要亮红点"   # noqa: SLF001
    assert bar.buttons["format"]._badge.isHidden(), "正在做的那一步不在图标轨上点红点（那是误报）"  # noqa: SLF001
    bar.set_collapsed(False)
    assert bar.buttons["check"].text() == "核对"


def test_identity_three_states(monkeypatch) -> None:
    import bll.auth.service as svc

    bar = Sidebar(pages=_ALL)
    monkeypatch.setattr(svc, "load_auth_config", lambda: {"enabled": False})
    bar.refresh_identity()
    assert ps.account_text(bar) == "本机" and ps.account_detail(bar) == "单机模式"

    monkeypatch.setattr(svc, "load_auth_config", lambda: {"enabled": True})
    monkeypatch.setattr(svc, "current_identity", lambda conf=None: svc.Identity(
        username="张三", membership="pro", via="cloud", server_id="jxqc"))
    bar.refresh_identity()
    assert ps.account_text(bar) == "张三" and "jxqc" in ps.account_detail(bar)

    monkeypatch.setattr(svc, "current_identity", lambda conf=None: svc.Identity(
        username="", membership="basic", via="cache", why_not="登录已过期，请重新登录。"))
    bar.refresh_identity()
    assert ps.account_text(bar) == "未登录" and "单价" in ps.account_detail(bar)
    assert "登录已过期" in bar._account.toolTip()                                   # noqa: SLF001


def test_menus_offer_separate_windows_and_exit_last() -> None:
    bar = Sidebar(pages=_ALL)
    nav = [a.text() for a in bar._build_nav_menu("orders").actions()]               # noqa: SLF001
    assert any("单独的窗口" in t for t in nav)
    chat_menu = bar._build_nav_menu("chat")                                           # noqa: SLF001
    window_action = next(a for a in chat_menu.actions() if "单独的窗口" in a.text())
    # 明言AI 不单独开窗：灰着，**不说为什么**（铁律 12）；菜单不开悬停（QAction.toolTip() 没设时回的是
    # 它自己的字，所以判的是「悬停开没开」与「没另设一句」）
    assert not window_action.isEnabled()
    assert not chat_menu.toolTipsVisible()
    assert window_action.toolTip() in ("", window_action.text().replace("&", ""))
    account = [a.text() for a in bar._build_account_menu().actions() if a.text()]   # noqa: SLF001
    assert account[-1] == "退出" and "关于" in account


def test_folded_pages_can_be_opened_from_their_owner_menu() -> None:
    """交付 / 词典 / 关于在侧栏上没有自己的项：右键它们的归属项要点得到（「更多」退休之后
    它们原本只剩 Ctrl+K 与 AI 两条路）。窗口里没有的页不摆。报价 2026-10-21 起有自己的一项，不再摆在资源的右键里。"""
    bar = Sidebar(pages=_ALL + ["deliver", "dict", "about"])
    got = []
    bar.nav_requested.connect(got.append)
    orders = {a.text(): a for a in bar._build_nav_menu("orders").actions()}      # noqa: SLF001
    assert "打开「交付」" in orders and "打开「报价」" not in orders
    orders["打开「交付」"].trigger()
    kb = [a.text() for a in bar._build_nav_menu("kb").actions()]                 # noqa: SLF001
    # 2026-10-08 常用功能删了，知识库就是 dict 页：同名的那一条不再重复摆
    assert kb.count("打开「知识库」") == 1, kb
    assert got == ["deliver"]
    bare = Sidebar(pages=[k for k in _ALL if k != "pricing"])
    assert not [a for a in bare._build_nav_menu("orders").actions()              # noqa: SLF001
                if "交付" in a.text()], "窗口里没有的页不摆"


def test_all_sidebar_text_is_plain() -> None:
    bar = Sidebar(pages=_ALL)
    bar.set_states(_states())
    texts = [bar._wordmark.text(), bar._search.toolTip(), ps.account_text(bar),  # noqa: SLF001
             ps.account_detail(bar)]
    assert bar._search.toolTip() == bar._search.accessibleName() == "搜索", "搜索框悬停只是名字"  # noqa: SLF001
    for btn in bar.buttons.values():
        texts += [btn.label, btn.toolTip(), btn.badge_text()]
    for menu in (bar._build_nav_menu("orders"), bar._build_account_menu()):   # noqa: SLF001
        texts += [a.text() for a in menu.actions()] + [a.toolTip() for a in menu.actions()]
    offenders = [t for t in texts if t and _pictograph_in(t)]
    assert not offenders, offenders
