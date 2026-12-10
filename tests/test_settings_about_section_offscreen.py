"""关于并进设置：设置页左边最后一组「关于」（2026-09-24 并页，明言大脑电脑版改版 P5）。

锁这几件事：
1. 设置页多了「关于」一组，内容就是 `AboutPanel`（与独立关于页同一个类）；可调的五组一格没动；
2. 这一组只摆事实（版本、CAD 通道、库、文档）——原先「数据口径那几句一直看得见（公司留档惯例）」
   2026-09-28 铁律 12 推翻：口径说明从界面上拿掉，留在 CLAUDE.md 与 llm.example.yaml；
3. 这一组只能看——没有按钮、输入框、下拉；
4. **建页时不读**（扫 ODA 目录、读库统计），切到这一组才读；
5. 「打开关于」的几条路——AI 的 open_page、头像菜单、侧栏右键、Ctrl+K——都落到设置页的「关于」一组，
   而 `_go("about")` 仍摆独立的关于页（自检遍历与旧调用靠它）。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QComboBox,
    QLabel,
    QLineEdit,
    QPushButton,
)
from tests import probes_shell as ps

_app = QApplication.instance() or QApplication([])

#: 原先「数据口径」那一框里的几句（2026-09-28 铁律 12 删了），这里锁它们不再摆出来
_POLICY_BITS = ("2026-08-26", "拍板授权", "dashscope", "DeepSeek", "不入库", "不进安装包",
                "人工逐项核对", "不含单价")
#: 关于那一组照样摆着的事实（「最新版本」2026-10-11 自动更新加的一行数据）
_FACT_BITS = ("版本", "最新版本", "ODA", "数据库", "使用手册")


def _texts(root) -> str:
    return " ".join(w.text() for w in root.findChildren(QLabel) if w.text())


@pytest.fixture
def win():
    from activity.main_window import MainWindow

    w = MainWindow()
    w.resize(1440, 900)
    w.show()
    _app.processEvents()
    yield w
    w.close()


# ---------------------------------------------------------------- 设置页本身

def test_sections_keep_the_five_and_add_about_last() -> None:
    """五组可调的一格没动；2026-12-02 绘图标准那一组（手画图转绘 CAD）摆在五组后面、「关于」照旧最后。
    2026-10-22 搬进来的「价目表」2026-12-04 挪回报价页了（`_PRICE_MOVED`，老的 focus=prices 转过去）。"""
    from activity.settings_activity import (
        _DRAWING_SECTIONS,
        _INFO_SECTIONS,
        _PRICE_MOVED,
        _SECTIONS,
        SettingsActivity,
    )

    assert [k for k, _ in _SECTIONS] == ["appearance", "account", "model", "cad", "advanced"]
    assert _PRICE_MOVED == "prices"
    assert _DRAWING_SECTIONS == (("drawing_standard", "绘图标准"), ("doc_templates", "出单格式"))
    assert _INFO_SECTIONS == (("about", "关于"),)
    page = SettingsActivity()
    assert list(page._nav_buttons) == [                        # noqa: SLF001
        "appearance", "account", "model", "cad", "advanced", "drawing_standard", "doc_templates", "about"]
    assert page._nav_buttons["about"].text() == "关于"           # noqa: SLF001


def test_apply_params_focus_about_shows_about_panel() -> None:
    from activity.about_activity import AboutPanel
    from activity.settings_activity import SettingsActivity

    page = SettingsActivity()
    said = page.apply_params({"focus": "about"})
    assert said == "已打开设置页的「关于」。"
    shown = page._stack.currentWidget()                         # noqa: SLF001
    assert isinstance(shown, AboutPanel)
    assert page.current_section() == "about"
    assert page._nav_buttons["about"].isChecked()               # noqa: SLF001
    assert not page._nav_buttons["appearance"].isChecked()      # noqa: SLF001


def test_about_section_lists_facts_and_no_policy_text() -> None:
    from activity.settings_activity import SettingsActivity

    page = SettingsActivity()
    page.apply_params({"focus": "about"})
    texts = _texts(page._about)                                 # noqa: SLF001
    for bit in _FACT_BITS:
        assert bit in texts, f"设置页的「关于」一组里找不到「{bit}」"
    for bit in _POLICY_BITS:
        assert bit not in texts, f"设置页的「关于」一组里还摆着口径说明「{bit}」"
    assert "数据口径" not in texts


def test_about_section_no_longer_vouches_for_linked_customer_folders() -> None:
    """2026-09-24 改版 P6：「客户资料文件夹：系统只读扫描」说的是 09-15 就删掉的「数据源」一组。
    那一行后来改写成「本机文件夹：不链接…」，2026-09-28 随「数据口径」整框一起删了——两种说法都不许回来。"""
    from activity.settings_activity import SettingsActivity

    page = SettingsActivity()
    page.apply_params({"focus": "about"})
    texts = _texts(page._about)                                 # noqa: SLF001
    assert "客户资料文件夹" not in texts and "只读扫描" not in texts
    assert "本机文件夹" not in texts


def test_about_section_has_nothing_to_adjust() -> None:
    """只能看：这一组里没有按钮、输入框、下拉（能调的都在上面五组）。"""
    from activity.settings_activity import SettingsActivity

    page = SettingsActivity()
    page.apply_params({"focus": "about"})
    panel = page._about                                          # noqa: SLF001
    for cls in (QPushButton, QLineEdit, QComboBox):
        assert not panel.findChildren(cls), f"「关于」一组里出现了 {cls.__name__}"


def test_about_section_lists_the_latest_version_as_a_plain_row() -> None:
    """「最新版本」（2026-10-11 自动更新）只是一行数据：没查过写「未检查」，没有按钮——查在头像菜单「检查更新」。"""
    from activity.settings_activity import SettingsActivity

    page = SettingsActivity()
    page.apply_params({"focus": "about"})
    panel = page._about                                          # noqa: SLF001
    labels = [w.text() for w in panel.findChildren(QLabel)]
    assert "最新版本" in labels
    assert "未检查" in labels, "测试里 ui.yaml 退回模板、从没查过"
    for cls in (QPushButton, QLineEdit, QComboBox):
        assert not panel.findChildren(cls), f"「关于」一组里出现了 {cls.__name__}"


def test_about_section_text_is_plain_after_refresh() -> None:
    """`test_plain_text_ui` 扫设置页时这一组还没读（建页不读），框里只有标题——读完的内容这里补扫。"""
    from activity.settings_activity import SettingsActivity
    from tests.test_plain_text_ui import _offenders, _visible_texts

    page = SettingsActivity()
    page.apply_params({"focus": "about"})
    offenders = _offenders(_visible_texts(page._about))          # noqa: SLF001
    assert not offenders, "\n".join(offenders)


def test_building_settings_does_not_read_the_about_group(monkeypatch) -> None:
    """建页不读；切到别的组不读；切到「关于」读一次；停在「关于」再回到设置页也读（数会变）。"""
    from activity.about_activity import AboutPanel
    from activity.settings_activity import SettingsActivity

    calls: list[int] = []
    monkeypatch.setattr(AboutPanel, "refresh", lambda self: calls.append(1))
    # 设置页自己的 refresh（账号、模型、CAD、高级）与这里要看的无关
    monkeypatch.setattr(SettingsActivity, "refresh", lambda self: None)

    page = SettingsActivity()
    assert calls == [], "建设置页时就去扫 ODA 目录、读库了"
    page.show()
    _app.processEvents()
    page.show_section("model")
    assert calls == [], "停在别的组也去读「关于」"
    page.show_section("about")
    assert calls == [1]
    page.hide()
    page.show()
    _app.processEvents()
    assert calls == [1, 1], "停在「关于」回到设置页，那一组还是上一次读的"
    page.close()


def test_unknown_group_lists_all_six() -> None:
    from activity.settings_activity import SettingsActivity

    page = SettingsActivity()
    said = page.apply_params({"focus": "根本没有这组"})
    assert "没有" in said
    for label in ("外观", "账号", "模型", "CAD 通道", "存储位置", "关于"):
        assert label in said, f"没列出「{label}」"


def test_header_carries_no_explanatory_note() -> None:
    """2026-09-25 P10 用户拍板「备注式的叙述全砍」：页头右边原先那句
    「只列可调项；版本、数据口径、CAD 通道状态等在左边「关于」一组」删掉——
    「关于」本来就在左边那一列里看得见。老的那句指路（「关于」页）照旧不许回来。"""
    from activity.settings_activity import SettingsActivity

    page = SettingsActivity()                  # 留着引用：临时对象一回收，子控件跟着没
    texts = [w.text() for w in page.findChildren(QLabel)]
    assert not any("只列可调项" in t for t in texts), texts
    assert not any("「关于」页" in t for t in texts), "还在指一个侧栏上已经没有的关于页"
    # 同步按钮底下那句常驻说明也砍了（2026-09-25），按钮本身 2026-10-14 随若依弃用一起删了
    assert not any("共库后点这里同步" in t for t in texts), texts
    assert not hasattr(page, "_sync_hint")
    from PySide6.QtWidgets import QPushButton

    assert not [b for b in page.findChildren(QPushButton) if "综合管理系统" in b.text()]
    assert not any("综合管理系统" in t for t in texts), texts
    assert not hasattr(page, "_do_sync_crm") and not hasattr(page, "_sync_btn")
    # 外观 / 模型 / CAD / 高级几组的常驻说明段一并删了
    assert not any("改动即时生效" in t or "模型与 key 在" in t or "ODA File Converter 免费" in t
                   or "数据盘位置在" in t for t in texts), texts


# ---------------------------------------------------------------- 独立的关于页照旧

def test_about_page_still_wraps_one_panel() -> None:
    from activity.about_activity import AboutActivity, AboutPanel

    page = AboutActivity()
    assert page.page_key == "about" and page.page_title == "关于"
    assert len(page.findChildren(AboutPanel)) == 1
    page.refresh()
    for bit in _FACT_BITS:
        assert bit in _texts(page)


# ---------------------------------------------------------------- 打开「关于」的几条路

def test_open_page_about_resolves_to_settings_about() -> None:
    from activity.ui_actions import KNOWN_PAGES, resolve

    assert "about" in KNOWN_PAGES, "about 是 AI 契约里的页面 key，不许删"
    got = resolve("open_page", {"page": "about"})
    assert got == ("settings", {"focus": "about"}, "")
    got[1]["focus"] = "account"                                 # 调用方改自己那份，不许改到表里
    assert resolve("open_page", {"page": "about"}) == ("settings", {"focus": "about"}, "")
    # 别的页不改道
    assert resolve("open_page", {"page": "settings"}) == ("settings", {}, "")
    assert resolve("open_page", {"page": "dict"}) == ("dict", {}, "")


def test_ai_open_page_about_lands_on_settings_about(win) -> None:
    from activity.ui_actions import resolve

    page, params, err = resolve("open_page", {"page": "about"})
    assert not err
    said = win._chat.request_navigate(page, params)              # noqa: SLF001 - 与 _on_ui_action 同一条路
    assert "关于" in said
    settings = win._pages["settings"]                            # noqa: SLF001
    assert win.current_page_key() == "settings"
    assert settings.current_section() == "about"
    assert win._sidebar.current() == "settings"                  # noqa: SLF001


def test_avatar_menu_about_lands_on_settings_about(win) -> None:
    menu = win._sidebar._build_account_menu()                   # noqa: SLF001
    act = next(a for a in menu.actions() if a.text() == "关于")
    act.trigger()
    _app.processEvents()
    assert win.current_page_key() == "settings", "头像菜单「关于」还在打开独立的关于页"
    assert win._pages["settings"].current_section() == "about"   # noqa: SLF001
    assert win._sidebar.current() == "settings"                  # noqa: SLF001


def test_sidebar_right_click_about_lands_on_settings_about(win) -> None:
    """设置那一项的右键里有「打开『关于』」（侧栏发 nav_requested("about")）。"""
    menu = win._sidebar._build_nav_menu("settings")              # noqa: SLF001
    act = next(a for a in menu.actions() if a.text() == "打开「关于」")
    act.trigger()
    _app.processEvents()
    assert win.current_page_key() == "settings"
    assert win._pages["settings"].current_section() == "about"   # noqa: SLF001


def test_quick_switcher_about_lands_on_settings_about(win, monkeypatch) -> None:
    """Ctrl+K 里「关于」那一条（页面组，条目不带参数）也落到设置页的「关于」一组。"""
    import ui.widgets.quick_switcher as qs_mod

    real = qs_mod.QuickSwitcher
    role = qs_mod._ROLE_HIT                                       # noqa: SLF001

    class _Picked(real):
        def __init__(self, parent=None, *, pages=(), run_search=True):
            super().__init__(parent, pages=pages, run_search=False)

        def exec(self):
            ps.set_results(self, [])
            lst = self._list                                      # noqa: SLF001
            rows = [i for i in range(lst.count())
                    if lst.item(i).data(role) is not None
                    and lst.item(i).data(role).title == "关于"
                    and lst.item(i).data(role).group == "页面"]
            assert rows, "快速跳转的页面组里没有「关于」"
            lst.setCurrentRow(rows[0])
            self._accept_current()                                # noqa: SLF001
            return self.result()

    monkeypatch.setattr(qs_mod, "QuickSwitcher", _Picked)
    win._exec_dialogs = True                                      # noqa: SLF001
    said = win.open_switcher()
    assert "关于" in said
    assert win.current_page_key() == "settings"
    assert win._pages["settings"].current_section() == "about"    # noqa: SLF001


def test_human_target_only_reroutes_bare_folded_pages() -> None:
    from activity.main_window import MainWindow

    assert MainWindow._human_target("about") == ("settings", {"focus": "about"})  # noqa: SLF001
    assert MainWindow._human_target("orders") == ("orders", None)                 # noqa: SLF001
    # 带着参数的跳转是调用方定的，原样走
    assert MainWindow._human_target("about", {"x": 1}) == ("about", {"x": 1})     # noqa: SLF001


def test_legacy_go_about_still_shows_the_about_page(win) -> None:
    from activity.about_activity import AboutActivity

    said = win._go("about")                                      # noqa: SLF001
    assert said
    assert isinstance(win._stack.currentWidget(), AboutActivity)  # noqa: SLF001
    assert win.current_page_key() == "about"
    assert win._sidebar.current() == "settings", "关于的高亮归设置"   # noqa: SLF001
