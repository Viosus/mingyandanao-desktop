# -*- coding: utf-8 -*-
"""按岗位把用不了的功能从界面上拿掉（2026-11-02，判据 `bll/auth/features.py`；门在壳层与各页）。

由来：用户「每一个能使用的功能都需要可以管理，若是有些功能不被允许使用，那么用户的界面上根本就不显示此功能相应的选项
和界面」「每一个功能下面的子功能的使用也要能管理」。缺省的「外协人员」只有资源页（`orders.*`）。

钉：
- 外壳：外协人员登录后侧栏只剩资源、设置（整组藏了小标题跟着藏）；`_go` 到用不了的页只回那一句、不切页；启动页落在资源；
  Ctrl+K 的页面组与库里搜出来的结果不列用不了的页；已开着的页签、单独窗口里用不了的页收掉；标题栏「明言AI」键不摆、AI 栏开不了；
- 首页：提问框跟 `chat`、附件跟 `chat.files`、「你还可以」/ 待办栏 / 订单文件夹各按自己的键；卡只摆目标页用得了的；
- 整理页：第一个框只列能用的目标、「转换规则」「存进本单」两颗、右键「录入 ERP…」各按键；
- 知识库：五段按 `kb.<段>`；设置页：模型 / CAD / 高级 / 价目表四组；明言AI 页：加号、「模式切换」、「常用工具」；
- AI 工具：`tool_schemas` 不给用不了的组与工具、`open_tools` 的 enum 只列能开的组、硬调回那一句、工作模式「总结规则」要 `kb.skills`；
- 没岗位 / 单机 / admin 一切照旧（最要紧——别把现在的用户弄坏）；身份换了门跟着换。
离屏、零联网、库隔离（conftest）；身份钉在 `bll.auth.service.current_identity` 与 `features._identity`。
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

from bll.auth import caps, features, limits  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.widgets import format_text as ft  # noqa: E402

_app = QApplication.instance() or QApplication([])

#: 缺省的外协人员：只有资源页
OUTSOURCE = Identity("w", "pro", "cloud", "jxqc", caps=(), role="外协人员", features=("orders.*",))
#: 云账号、没岗位（老令牌）：全有
NO_ROLE = Identity("s", "pro", "cloud", "jxqc", caps=())
#: 管理员带着一个只有资源页的岗位：照旧全有
ADMIN = Identity("boss", "admin", "cloud", "jxqc", caps=(), role="外协人员", features=("orders.*",))
#: 单机：全有
STANDALONE = Identity("", "admin", "standalone", "")
#: 只给几样子功能的岗位（钉每一页里的门）
PARTIAL = Identity("p", "pro", "cloud", "jxqc", caps=(), role="试岗", features=(
    "home", "home.folders",
    "chat",
    "format", "format.pdf", "format.text",
    "kb", "kb.pages",
    "settings.model",
    "orders.*", "todos",
))


@pytest.fixture
def as_user(monkeypatch):
    def use(ident):
        monkeypatch.setattr("bll.auth.service.current_identity", lambda cfg=None: ident)
        for mod in (features, caps, limits):
            monkeypatch.setattr(mod, "_identity", lambda ident_=None, _i=ident: ident_ if ident_ is not None else _i)
    return use


def _window():
    from activity.main_window import MainWindow

    w = MainWindow()
    w.resize(1440, 900)
    w.show()
    _app.processEvents()
    return w


@pytest.fixture
def win(as_user):
    as_user(NO_ROLE)
    w = _window()
    yield w
    w.close()


def _shown_nav(w) -> set:
    """侧栏上摆着的项；只给管理员 / 有权限的那几项（`ADMIN_KEYS`：权限管理、外协管理）另有门，不算在这里。"""
    from activity.nav_map import ADMIN_KEYS

    return {k for k, b in w._sidebar.buttons.items() if not b.isHidden() and k not in ADMIN_KEYS}   # noqa: SLF001


def _captions(w) -> dict:
    return {cap.text(): not cap.isHidden() for cap, _keys in w._sidebar._section_keys}   # noqa: SLF001


# ---------------------------------------------------------------- 外壳

def test_outsourcer_sees_only_orders_and_settings_on_the_sidebar(win, as_user):
    as_user(OUTSOURCE)
    win.refresh_identity()
    assert _shown_nav(win) == {"orders", "settings"}
    assert _captions(win) == {"文件与知识": False, "客户与拜访": False, "生产": False}, "整组藏了，小标题跟着藏"
    assert win._content_header._chat_btn.isHidden()                                 # noqa: SLF001
    assert win.current_page_key() == "orders" and win._start_page == "orders"      # noqa: SLF001
    assert "home" not in win._open_tabs                                             # noqa: SLF001


def test_go_to_a_hidden_page_only_says_and_stays(win, as_user):
    as_user(OUTSOURCE)
    win.refresh_identity()
    assert win._go("format") == "这个岗位用不了「整理」"                               # noqa: SLF001
    assert win.current_page_key() == "orders"
    assert "format" not in win._open_tabs                                           # noqa: SLF001
    assert win.open_in_window("check") == "这个岗位用不了「核对」"
    assert win.windowed_pages() == []
    # 别名也认（kb 落到知识库那一页、about 落到设置）
    assert win._go("kb") == "这个岗位用不了「知识库」"                                  # noqa: SLF001
    assert win._go("settings").startswith("已打开")                                 # noqa: SLF001
    assert win.open_ai_panel() == "这个岗位用不了「明言AI」" and not win.is_chat_open()
    assert win.toggle_chat() is False and not win.is_chat_open()


def test_the_window_starts_on_orders_for_an_outsourcer(as_user):
    as_user(OUTSOURCE)
    w = _window()
    try:
        assert w._start_page == "orders" and w._open_tabs == ["orders"]            # noqa: SLF001
        assert w.current_page_key() == "orders"
        assert _shown_nav(w) == {"orders", "settings"}
    finally:
        w.close()


def test_open_tabs_and_windows_of_hidden_pages_are_closed_when_the_identity_changes(win, as_user):
    win._go("format")                                                               # noqa: SLF001
    assert win.open_in_window("check").startswith("已把")
    assert win.current_page_key() == "format" and "check" in win.windowed_pages()
    as_user(OUTSOURCE)
    win.refresh_identity()
    assert win.current_page_key() == "orders"
    assert "format" not in win._open_tabs and "check" not in win._open_tabs       # noqa: SLF001
    assert win.windowed_pages() == []
    assert all(k not in ("format", "check") for k, _p in win._history)             # noqa: SLF001


def test_quick_switcher_lists_only_usable_pages(win, as_user, tmp_path):
    as_user(OUTSOURCE)
    keys = [k for k, _t, _a, _w in win._switcher_pages()]                           # noqa: SLF001
    assert "orders" in keys and "settings" in keys
    assert {"deliver", "excel"} <= set(keys), "orders.* 连着交付与 Excel 编辑（别名按 PAGE_ALIASES 认）"
    assert not {"format", "check", "kb", "chat", "customers", "meetings", "pricing", "home", "todos"} & set(keys)
    as_user(Identity("o", "pro", "cloud", "jxqc", caps=(), role="只资源页", features=("orders",)))
    keys = [k for k, _t, _a, _w in win._switcher_pages()]                           # noqa: SLF001
    assert "orders" in keys and not {"deliver", "excel"} & set(keys), "只给了页、没给子功能：交付与 Excel 编辑不列"
    # 库里搜出来的结果：要去的页用不了就不列
    from bll.search.quick import search_local
    from bll.store import db

    conn = db.connect(str(tmp_path / "q.db"))
    try:
        conn.execute("INSERT INTO orders(order_no, customer, project_name) VALUES(?,?,?)", ("JX123", "甲", "项目甲"))
        conn.commit()
        hits, _problems = search_local(conn, "JX123")
        assert [h.page for h in hits] == ["orders"], "外协人员用得了资源页，订单照列"
        as_user(Identity("h", "pro", "cloud", "jxqc", caps=(), role="只首页", features=("home",)))
        hits, _problems = search_local(conn, "JX123")
        assert hits == []
    finally:
        conn.close()


def test_no_role_standalone_and_admin_keep_everything(win, as_user):
    everything = _shown_nav(win)
    assert {"home", "todos", "orders", "chat", "format", "check", "pricing", "kb", "customers", "meetings",
            "settings"} <= everything
    for ident in (STANDALONE, ADMIN, NO_ROLE):
        as_user(ident)
        win.refresh_identity()
        assert _shown_nav(win) == everything, ident
        assert _captions(win) == {"文件与知识": True, "客户与拜访": True, "生产": True}
        assert not win._content_header._chat_btn.isHidden()                        # noqa: SLF001
        assert win._start_page == "home"                                            # noqa: SLF001
    assert win.current_page_key() == "home"


def test_doors_follow_the_identity_back_and_forth(win, as_user):
    as_user(OUTSOURCE)
    win.refresh_identity()
    assert _shown_nav(win) == {"orders", "settings"}
    as_user(NO_ROLE)
    win.refresh_identity()
    assert "format" in _shown_nav(win) and win._start_page == "home"               # noqa: SLF001
    assert win._go("format").startswith("已打开")                                   # noqa: SLF001


def test_the_tour_skips_pages_the_role_cannot_use(win, as_user):
    as_user(OUTSOURCE)
    tour = win._tour_ctl                                                            # noqa: SLF001
    assert tour._page_usable("orders") and not tour._page_usable("format")         # noqa: SLF001
    assert not tour._page_usable("kb"), "别名也认"                                    # noqa: SLF001


# ---------------------------------------------------------------- 首页

def test_home_blocks_follow_their_keys(win, as_user):
    home = win._pages["home"]                                                       # noqa: SLF001
    as_user(PARTIAL)
    win.refresh_identity()
    assert not home._prompt.isHidden(), "chat 用得了：提问框在"                        # noqa: SLF001
    assert home._prompt._attach_btn.isHidden() and not home._prompt.files_allowed()   # noqa: SLF001
    assert home._qa_row.isHidden() and home._qa_manage_btn.isHidden() and home._qa_title.isHidden()   # noqa: SLF001
    assert home._todo_bar.isHidden()                                                # noqa: SLF001
    assert not home._folders_box.isHidden()                                         # noqa: SLF001
    # 卡只摆目标页用得了的（客户页用不了，「添加客户信息」不建）
    assert set(home._qa_cards) == {"export_contract", "drawing_extract", "new_order_folder"}   # noqa: SLF001
    # 放不了文件：拖进来、粘进来都只说一句
    home.on_files_dropped([r"C:\x\料单.xls"])
    assert home._note.text() == "这个岗位用不了「放文件」。" and home._prompt.paths() == []   # noqa: SLF001
    assert home.paste_files([], [r"C:\x\料单.xls"]) == "这个岗位用不了「放文件」。"
    as_user(OUTSOURCE)
    win.refresh_identity()
    assert home._prompt.isHidden() and home._folders_box.isHidden()                 # noqa: SLF001
    assert home.apply_params({"prefill": "你好"}).endswith("这个岗位用不了「明言AI」，话没有填。")
    as_user(NO_ROLE)
    win.refresh_identity()
    assert not home._prompt.isHidden() and not home._prompt._attach_btn.isHidden()  # noqa: SLF001
    assert not home._todo_bar.isHidden() and not home._folders_box.isHidden()       # noqa: SLF001
    assert not home._qa_row.isHidden() and "add_customer" in home._qa_cards        # noqa: SLF001


# ---------------------------------------------------------------- 整理页

def test_format_targets_and_buttons_follow_their_keys(win, as_user):
    fmt = win._pages["format"]                                                      # noqa: SLF001
    as_user(PARTIAL)
    win.refresh_identity()
    combo = fmt._fmt_combo                                                          # noqa: SLF001
    assert [combo.itemData(i) for i in range(combo.count())] == ["pdf", "text"]
    assert fmt._rules_btn.isHidden()                                                # noqa: SLF001
    # 「存进文件夹」照摆，点开没有「存进本单」那一项（2026-11-17 两颗并成一颗，2026-11-23 连中间那颗一起并）
    assert ft.PRODUCTS_INTO_ORDER not in [a.text() for a in fmt.build_folder_menu().actions()]
    fmt._table_data = None                                                          # noqa: SLF001
    fmt._sync_convert_choices()                                                     # noqa: SLF001
    assert fmt._save_order_btn.isHidden()                                           # noqa: SLF001
    menu = QMenu()
    fmt._product_menu_extra(menu, [])                                               # noqa: SLF001
    assert "录入 ERP…" not in [a.text() for a in menu.actions()]
    from bll.formats import planner

    assert [k for k, _t in planner.targets_for()] == ["pdf", "text"]
    # 一条目标都没有：框空着、确认键灰着、不写字
    as_user(Identity("f", "pro", "cloud", "jxqc", caps=(), role="只整理", features=("format",)))
    win.refresh_identity()
    assert combo.count() == 0 and fmt._current_target() == ""                      # noqa: SLF001
    fmt._sync_convert_choices()                                                     # noqa: SLF001
    assert not fmt._confirm_btn.isEnabled()                                         # noqa: SLF001
    as_user(NO_ROLE)
    win.refresh_identity()
    assert combo.count() == len(planner.TARGETS)
    assert not fmt._rules_btn.isHidden() and not fmt._folder_btn.isHidden()    # noqa: SLF001
    assert ft.PRODUCTS_INTO_ORDER in [a.text() for a in fmt.build_folder_menu().actions()]
    menu = QMenu()
    fmt._product_menu_extra(menu, [])                                               # noqa: SLF001
    assert "录入 ERP…" not in [a.text() for a in menu.actions()]    # 2026-12-09 随 ERP 助手插件删了，谁都没有


# ---------------------------------------------------------------- 知识库

def test_knowledge_segments_follow_their_keys(win, as_user):
    page = win._pages["dict"]                                                       # noqa: SLF001
    as_user(PARTIAL)
    win.refresh_identity()
    # 「原件」2026-12-11：公司知识或行业通识至少一段看得见才摆（这个岗位只有 kb.pages）
    assert page._header.tabs.visible_keys() == ["pages", "originals"]                  # noqa: SLF001
    assert page._header.current() == "pages"                                        # noqa: SLF001
    assert page.apply_params({"focus": "skills"}) == "这个岗位用不了「AI 规矩」。"
    assert page._header.current() == "pages"                                        # noqa: SLF001
    as_user(NO_ROLE)
    win.refresh_identity()
    assert page._header.tabs.visible_keys() == ["normalize", "skills", "pages", "industry", "memory",
                                                 "originals"]                        # noqa: SLF001


# ---------------------------------------------------------------- 设置页

def test_settings_groups_follow_their_keys(win, as_user):
    page = win._pages["settings"]                                                   # noqa: SLF001
    as_user(PARTIAL)
    win.refresh_identity()
    shown = {k for k, b in page._nav_buttons.items() if not b.isHidden()}           # noqa: SLF001
    assert shown == {"appearance", "account", "model", "about"}
    assert page.apply_params({"focus": "cad"}) == "这个岗位用不了「CAD 通道」。"
    page.show_section("cad")
    assert page.current_section() == "appearance"
    page.show_section("model")
    assert page.current_section() == "model"
    as_user(Identity("f", "pro", "cloud", "jxqc", caps=(), role="只资源", features=("orders.*",)))
    win.refresh_identity()
    assert page.current_section() == "appearance", "停在用不了的那一组上就换到外观"
    as_user(NO_ROLE)
    win.refresh_identity()
    assert {k for k, b in page._nav_buttons.items() if not b.isHidden()} == {       # noqa: SLF001
        "appearance", "account", "model", "cad", "advanced", "drawing_standard", "doc_templates", "about"}


# ---------------------------------------------------------------- 明言AI 页

def test_chat_page_keys_follow_their_keys(win, as_user):
    chat = win._pages["chat"]                                                       # noqa: SLF001
    as_user(PARTIAL)
    win.refresh_identity()
    assert chat._file_btn.isHidden() and chat._mode_btn.isHidden() and chat._tools_btn.isHidden()   # noqa: SLF001
    assert not chat._input._takes_files                                             # noqa: SLF001
    chat._set_busy(True)                                                            # noqa: SLF001
    chat._set_busy(False)                                                           # noqa: SLF001
    assert chat._mode_btn.isHidden(), "回答完也不摆"                                    # noqa: SLF001
    before = sum(len(v) for v in chat._tray_items.values())                         # noqa: SLF001
    chat.offer_files([r"C:\x\料单.xls"])
    assert sum(len(v) for v in chat._tray_items.values()) == before, "一份都不收"       # noqa: SLF001
    assert chat._tray.isHidden()                                                    # noqa: SLF001
    chat._toggle_tools()                                                            # noqa: SLF001
    assert chat._tools_bar.isHidden()                                               # noqa: SLF001
    chat.show_mode_menu()
    assert chat._hint.text() == "这个岗位用不了「模式切换」。"                              # noqa: SLF001
    as_user(NO_ROLE)
    win.refresh_identity()
    assert not chat._file_btn.isHidden() and not chat._mode_btn.isHidden()         # noqa: SLF001
    assert not chat._tools_btn.isHidden() and chat._input._takes_files              # noqa: SLF001


# ---------------------------------------------------------------- AI 工具

def _names(mode="normal", groups=None) -> set:
    from bll.ai import tools

    return {s["function"]["name"] for s in tools.tool_schemas(mode, groups)}


def _open_tools_enum(groups=None) -> list:
    from bll.ai import tools

    for s in tools.tool_schemas("normal", groups):
        if s["function"]["name"] == "open_tools":
            return list(s["function"]["parameters"]["properties"]["groups"]["items"]["enum"])
    raise AssertionError("open_tools 不在工具表里")


def test_ai_tools_follow_the_role(as_user, tmp_path):
    from bll.ai import tools, work_modes
    from bll.ai.chat_service import TurnState, _denial
    import bll.ai.chat_service as cs
    from bll.store import db

    as_user(NO_ROLE)
    full = _names()
    assert _open_tools_enum() == list(tools.TOOL_GROUPS)
    assert "web_search" in full and "check_files" in full
    assert work_modes.RULE_LEARN in {m.key for m in work_modes.available(None)[0]}

    as_user(OUTSOURCE)
    got = _names()
    assert "check_files" not in got and "convert_file" not in got and "web_search" not in got
    assert "create_order" in got and "get_order" in got and "open_page" in got
    # 「对话管理」「备注排版」两组不归任何功能管（`features.GROUP_FEATURES` 里没登记），照旧能开；
    # 「项目文件夹」跟着资源页的子功能 orders.projects 走（2026-12-13），这个岗位有 orders.*
    assert _open_tools_enum() == ["orders", "chats", "remarks", "project"]
    assert _open_tools_enum(["check", "orders"]) == ["orders", "chats", "remarks", "project"]
    assert "check_files" not in _names("normal", ["check", "orders"])
    assert work_modes.RULE_LEARN not in {m.key for m in work_modes.available(None)[0]}
    state = TurnState(session_id=1, messages=[])
    # 给人看的那一句写工具的中文名、只说原因；英文工具名只在给模型的那半句里（2026-12-06）
    why, advice = _denial(tools.TOOLS["check_files"], state)
    assert why == "这个岗位用不了「核对」，「拿文件互相核对」不能用，没有做。" and "check_files" in advice
    assert _denial(tools.TOOLS["web_search"], state)[0].startswith("这个岗位用不了「联网查」")
    assert _denial(tools.TOOLS["create_order"], state) == ("", "")
    # open_tools：用不了的组不开、说一句
    db.connect(str(tmp_path / "f.db")).close()
    svc = cs.ChatService(db_path=str(tmp_path / "f.db"))
    opened, already, unknown, denied = svc._open_groups(state, ["check", "orders", "nope"])   # noqa: SLF001
    assert (opened, already, unknown, denied) == (["orders"], [], ["nope"], ["check"])
    assert state.open_groups == ["orders"]
    said = cs._describe_opened(state, opened, already, unknown, denied)                   # noqa: SLF001
    assert "这个岗位用不了「核对」" in said and "orders「订单与出单」" in said and "check「核对」" not in said
    # 没岗位：一切照旧
    as_user(NO_ROLE)
    assert _names() == full


def test_tool_feature_of_names_the_feature():
    from bll.ai import tools

    assert tools.feature_of("web_search") == "chat.web"
    assert tools.feature_of("check_files") == "check"
    assert tools.feature_of("get_order") == "" and tools.feature_of("open_tools") == ""
