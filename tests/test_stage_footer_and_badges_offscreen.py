"""阶段底栏与侧栏上的阶段角标（离屏）。

原名 `test_stage_bar_offscreen.py`。2026-09-24 明言大脑电脑版改版：顶部那条线性阶段条
（`ui/widgets/stage_bar.py`，接单 › 格式 › 核对 › 报价 › 交付 + 返回 + 更多）退休并删除，
阶段状态改成**只读地**挂在侧栏导航项的角标上（`ui/widgets/sidebar.py` 的 `STAGE_TO_NAV`：
报价与交付都挂在「资源」上）。阶段条当年锁的几件事原样搬过来：

1. 阶段状态只**画**、不写：点导航项只是跳过去看，完成与否恒由库里的数据算；
2. 卡住时：卡住那一项挂红角标、悬停说为什么，后面几步不冒角标（灰着）；底栏用红字说卡在哪；
3. 「正在看哪页」（高亮）与「当前该做哪步」（角标）是两回事。

分工（别写重）：侧栏控件本身的行为——拿手写的 `StageState` 喂进去看角标与悬停、点了不改状态、
图标轨上只有卡住才点红点、头像三态、两个菜单、纯文字——锁在 `tests/test_sidebar_offscreen.py`；
这里喂的是**真库算出来的**状态（`bll.workflow.stages.stage_states`），锁的是「从库里算出来，到角标 / 底栏」
这一整条，以及真壳层里点一下之后库里什么都没变。
原第 3 件事「纯文字」搬到 `tests/test_plain_text_ui.py::test_shell_text_is_plain`
（真壳层 + 真库算出来的卡住状态，侧栏角标与悬停、底栏、头像菜单一起扫）。
原「更多菜单里辅助模块齐全、退出排最末」那条随「更多」菜单一起退休：退出在头像菜单最后一条
（`test_sidebar_offscreen.py::test_menus_offer_separate_windows_and_exit_last`），词典 / 关于
各归知识库 / 设置（`tests/test_nav_map.py::test_folded_pages_light_their_owner`）。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from bll.store import db as db_mod  # noqa: E402
from bll.workflow.stages import STAGE_ORDER, stage_states  # noqa: E402
from ui.widgets.sidebar import STAGE_TO_NAV, Sidebar  # noqa: E402
from ui.widgets.stage_footer import StageFooter  # noqa: E402

_app = QApplication.instance() or QApplication([])

#: 底栏的父控件。2026-09-24 起 `StageFooter.set_states` 自己决定显隐（`setVisible`），
#: 没有父控件的话一 `setVisible(True)` 就弹成一扇顶层窗口；挂在一个从不 show 的空控件下，
#: 判「出来没有」一律看 `isHidden()`（同壳层口径：没 show 的窗口里 `isVisible()` 恒为假）。
_HOLDER = QWidget()


def _footer() -> StageFooter:
    return StageFooter(_HOLDER)


def _fill(conn, *, errors: int = 0) -> None:
    """一单：订单 + 合同 + 料单齐了（接单做完），外加一次核对留档（有 `errors` 个错误就卡住）。"""
    conn.execute("INSERT INTO orders(contract_no, customer) VALUES('HT1','冠鲁')")
    conn.execute("INSERT INTO contracts(order_id, contract_no) VALUES(1,'HT1')")
    conn.execute("INSERT INTO material_lists(order_id, project_name) VALUES(1,'歇甲庄')")
    cur = conn.execute(
        "INSERT INTO check_runs(order_id, passed, summary, checked_rules_json)"
        " VALUES(1, ?, '结论', '[]')", (0 if errors else 1,))
    rid = int(cur.lastrowid)
    for _ in range(errors):
        conn.execute(
            "INSERT INTO check_findings(check_run_id, severity, rule_id, message)"
            " VALUES(?, 'error', 'r', '对不上')", (rid,))
    conn.commit()


def _states(tmp_path, *, errors: int = 0):
    conn = db_mod.connect(str(tmp_path / "t.db"))
    _fill(conn, errors=errors)
    out = stage_states(conn)
    conn.close()
    return out


def _add_through_quote(conn) -> None:
    """在 `_fill` 之上补料单明细与一版报价：接单、核对、报价都做完，轮到交付。"""
    conn.execute(
        "INSERT INTO material_lines(material_list_id, glass_no, drawing_no)"
        " VALUES(1, '1-1', '')")
    conn.execute("INSERT INTO quotes(order_id, version) VALUES(1, 1)")
    conn.commit()


def _all_done_states(tmp_path):
    """五步全走完（格式这步本单用不上）。"""
    conn = db_mod.connect(str(tmp_path / "done.db"))
    _fill(conn)
    _add_through_quote(conn)
    conn.execute(
        "INSERT INTO files(order_id, kind, doc_kind, src_path)"
        " VALUES(1, 'export_xlsx', 'export', 'D:/out/x.xlsx')")
    conn.commit()
    out = stage_states(conn)
    conn.close()
    return out


def _snapshot(conn) -> list[tuple[str, str, str]]:
    return [(s.key, s.state, s.badge) for s in stage_states(conn)]


# ---------------------------------------------------------------- 侧栏上的阶段角标

def test_a_blocked_stage_turns_its_item_red_and_greys_the_rest(tmp_path) -> None:
    """卡在核对：「核对」那一项挂红角标、悬停说为什么；卡住之后的报价、交付一律灰着。

    原阶段条那条（`test_bar_paints_states`）锁的是「卡住之后的步骤一眼看得出是灰的」。
    侧栏上报价与交付都挂在「资源」上，灰着 = **不冒角标、不染红**——它们在库里算出来就是
    pending，界面上不许把它们说成「正在做」或「卡住了」。
    """
    states = _states(tmp_path, errors=8)
    by_key = {s.key: s for s in states}
    assert by_key["intake"].state == "done"
    assert by_key["check"].state == "blocked"
    for key in ("quote", "deliver"):
        assert by_key[key].state == "pending", key

    bar = Sidebar()
    bar.set_states(states)
    check = bar.buttons["check"]
    assert check.badge_text() == "8 个错误" and check.badge_tone() == "blocked"
    assert "8 个错误" in check.toolTip(), "悬停要说得出为什么卡住"

    orders = bar.buttons["orders"]
    assert orders.badge_text() == "", "报价、交付还没轮到，接单已经做完——资源那一项不该有角标"
    assert orders.badge_tone() != "blocked"
    red = [k for k, b in bar.buttons.items() if b.badge_text() and b.badge_tone() == "blocked"]
    assert red == ["check"], f"只有卡住的那一步是红的：{red}"


def test_a_shared_item_speaks_for_the_step_that_needs_doing(tmp_path) -> None:
    """一项挂着几个阶段时，角标说的是**该做的那一步**，不是已经做完的。

    历史：接单与交付曾共用订单页，原阶段条那条（`test_shared_page_prefers_current_stage`）
    锁的是「共用时认当前该做的那一步」。2026-09-24 起「资源」一项同时挂着接单、报价、交付
    三个阶段，共用场景又回来了，这条意图正好落在它上面。
    """
    # 甲：接单还缺料单——资源那一项说「缺料单」（正在做的那一步的角标，不染红）
    conn = db_mod.connect(str(tmp_path / "a.db"))
    conn.execute("INSERT INTO orders(contract_no, customer) VALUES('HT1','冠鲁')")
    conn.execute("INSERT INTO contracts(order_id, contract_no) VALUES(1,'HT1')")
    conn.commit()
    states = stage_states(conn)
    conn.close()

    bar = Sidebar()
    # 2026-09-27 起侧栏缺省是 72px 的图标轨，轨上只画卡住的红点、不摆「缺料单」这种正常角标
    # （`test_sidebar_offscreen.py::test_rail_mode_hides_words_and_shows_only_blocked_dots` 锁的规矩）：
    # 先在轨上验一次「不摆」，再展开看角标（这条锁的是「角标说的是该做的那一步」，与轨不轨无关）
    assert bar.is_rail(), "缺省该是图标轨"
    bar.set_states(states)
    orders = bar.buttons["orders"]
    assert orders._badge.isHidden(), "图标轨上只画卡住的红点，「缺料单」这种正常角标不摆"  # noqa: SLF001
    assert orders.badge_text() == "" and orders.badge_tone() == "normal"
    bar.set_collapsed(False)
    assert orders.badge_text() == "缺料单" and orders.badge_tone() == "normal"

    # 乙：接单、核对、报价都做完了，轮到交付——做完的「1 单」「1 版」不许占着角标，
    # 悬停里要说得出交付这一步还差什么
    conn = db_mod.connect(str(tmp_path / "b.db"))
    _fill(conn)
    _add_through_quote(conn)
    states = stage_states(conn)
    conn.close()
    assert {s.key: s.state for s in states}["deliver"] == "active"

    bar.set_states(states)
    assert orders.badge_text() == "", f"做完的阶段占着角标：{orders.badge_text()!r}"
    assert "还没导出过" in orders.toolTip(), orders.toolTip()


def test_active_page_highlight_is_separate_from_stage_state(tmp_path) -> None:
    """「正在看哪页」与「当前该做哪步」是两回事：可以在看一个已完成的阶段，卡住的红角标照挂。"""
    bar = Sidebar()
    bar.set_states(_states(tmp_path, errors=8))

    bar.set_current("orders")                     # 去看已经做完的接单
    assert bar.buttons["orders"].isChecked()
    assert bar.buttons["orders"].badge_text() == ""
    check = bar.buttons["check"]
    assert not check.isChecked()
    assert check.badge_text() == "8 个错误" and check.badge_tone() == "blocked", \
        "高亮挪走了，卡住的角标不许跟着消失"

    bar.set_current("check")                      # 站在卡住的那一步上：亮着，角标也不因此变
    assert check.isChecked()
    assert check.badge_text() == "8 个错误" and check.badge_tone() == "blocked"


def test_clicking_a_stage_item_in_the_shell_only_navigates() -> None:
    """真壳层里点「核对」：页面切过去、高亮跟过去，**库里的阶段一个字没动**。

    `_refresh_stages()` 每次都重新从库里算（壳层文件头「阶段状态只读」那条），所以这里比的是
    点之前与点之后从库里算出来的结果——界面上任何点击都不写阶段状态。库是 conftest 隔离出来的
    临时库（`db.connect()` 的缺省路径），建窗口之前先把「卡在核对」的一单写进去。
    """
    from activity.main_window import MainWindow

    conn = db_mod.connect()
    _fill(conn, errors=2)
    before = _snapshot(conn)
    conn.close()

    win = MainWindow()
    try:
        # 2026-09-25 起建窗口不算阶段（不连库），第一次由 main.py 在首页进门之后发起；这里自己发起一次，
        # 把真库的状态接到侧栏与底栏上
        win._refresh_stages()                                      # noqa: SLF001
        check = win._sidebar.buttons["check"]                      # noqa: SLF001
        assert check.badge_text() == "2 个错误" and check.badge_tone() == "blocked"
        footer = win._stage_footer                                 # noqa: SLF001
        assert not footer.isHidden(), "卡住了，底栏要出来说一句"
        assert "错误" in footer._text.text()                        # noqa: SLF001

        check.click()
        assert win.current_page_key() == "check"
        assert win._sidebar.current() == "check" and check.isChecked()  # noqa: SLF001
        assert check.badge_text() == "2 个错误" and check.badge_tone() == "blocked"

        conn = db_mod.connect()
        try:
            assert _snapshot(conn) == before, "点了一下导航项，库里的阶段状态变了"
        finally:
            conn.close()
    finally:
        win.close()


# ---------------------------------------------------------------- 阶段底栏

def test_footer_points_at_next_step(tmp_path) -> None:
    footer = _footer()
    assert footer.isHidden(), "还没算过阶段就不说话"
    footer.set_states(_states(tmp_path))
    assert not footer.isHidden(), "有下一步可指，底栏要出来"
    assert not footer._next.isHidden()          # noqa: SLF001
    assert footer._next.text()                  # noqa: SLF001 - 有具体的下一步

    got: list[tuple] = []
    footer.navigate.connect(lambda p, q: got.append((p, q)))
    footer._next.click()                        # noqa: SLF001
    assert got and got[0][0]                    # 跳到了某一页


def test_footer_turns_red_when_blocked(tmp_path) -> None:
    footer = _footer()
    footer.set_states(_states(tmp_path, errors=8))
    assert not footer.isHidden(), "卡住的时候不说话，人会以为是自己的操作没生效"
    assert footer._text.property("tone") == "blocked"   # noqa: SLF001
    assert "错误" in footer._text.text()                # noqa: SLF001


def test_footer_question_mentions_current_stage(tmp_path) -> None:
    """「问 AI」问的是当前这步的实际情况，不是一句泛泛的「怎么办」。"""
    footer = _footer()
    footer.set_states(_states(tmp_path, errors=8))
    asked: list[str] = []
    footer.ask_ai.connect(asked.append)
    footer._ask.click()                         # noqa: SLF001
    assert asked and "核对" in asked[0] and "错误" in asked[0]


def test_footer_hides_itself_when_nothing_to_do(tmp_path) -> None:
    """全走完了就别再指「下一步」——2026-09-24 起整条底栏一并收起。

    得到式外壳的内容区底下不该常挂一条只剩「问 AI」的色带（那颗键平时的活儿由内容区顶上的
    明言AI 开关接了）；卡住时与有下一步可指时照旧出来，见上面两条。
    """
    footer = _footer()
    footer.set_states(_all_done_states(tmp_path))
    assert footer._next.isHidden()              # noqa: SLF001
    # 2026-09-08 用户第 2 条：底栏不再挂「N/5 步已完成 · 当前：…」那句，只在卡住时说话。
    # 全走完了自然什么都不说——「下一步」按钮已经藏了，这一条仍然验得住「没事就别指路」。
    assert footer._text.text() == ""             # noqa: SLF001
    assert footer.isHidden(), "没卡住、也没有下一步可指，整条底栏要收起来"


def test_footer_comes_back_when_a_stage_gets_blocked(tmp_path) -> None:
    """收起来之后不是从此不见：库里又卡住了，下一次 set_states 它得重新出来。"""
    footer = _footer()
    footer.set_states(_all_done_states(tmp_path))
    assert footer.isHidden()

    footer.set_states(_states(tmp_path, errors=3))
    assert not footer.isHidden()
    assert footer._text.property("tone") == "blocked"   # noqa: SLF001


# ---------------------------------------------------------------- 回归：两个真 bug

def test_stage_page_identity_is_never_overwritten(tmp_path) -> None:
    """`StageState.page` 是阶段的身份，任何分支都不许改它。

    2026-08-28 踩过：当年的图纸阶段在缺料单明细时把 `page` 改成 "orders" 去指导入口，
    结果站在那页时整条阶段条一个都不亮——用户看不出自己在第几步，而这正是
    阶段条存在的全部理由。引导落点改用 `next_page`。图纸阶段 2026-09-05 裁掉，规则不变。

    2026-09-24 阶段条退休后，「站在报价页时必须亮报价」换成侧栏上的说法：站在某一阶段的
    页面上时，侧栏亮着的那一项**正是挂着这一阶段角标的那一项**——否则人看着红角标点过去，
    高亮却落在别处（报价页、交付页都收进了「资源」，靠 `nav_map.FOLDED_OWNER` 对上）。
    """
    from bll.workflow.stages import STAGE_PAGES

    conn = db_mod.connect(str(tmp_path / "t.db"))
    conn.execute("INSERT INTO orders(contract_no, customer) VALUES('HT1','冠鲁')")
    conn.execute("INSERT INTO contracts(order_id, contract_no) VALUES(1,'HT1')")
    conn.execute("INSERT INTO material_lists(order_id, project_name) VALUES(1,'歇甲庄')")
    conn.execute(
        "INSERT INTO check_runs(order_id, passed, summary, checked_rules_json)"
        " VALUES(1, 1, '通过', '[]')")
    conn.commit()
    states = stage_states(conn)          # 料单明细为空：各阶段走缺数据分支
    conn.close()

    # 阶段顺序就是业务顺序（原「阶段条按顺序画五段」）：底栏「下一步」按它推
    assert [s.key for s in states] == list(STAGE_ORDER)
    for st in states:
        assert st.page == STAGE_PAGES[st.key], f"{st.key} 的 page 被改成了 {st.page}"
        if st.next_page:
            assert st.next_page != st.page or st.next_params == st.params

    bar = Sidebar()
    bar.set_states(states)
    for st in states:
        bar.set_current(st.page)
        assert bar.current() == STAGE_TO_NAV[st.key], \
            f"站在「{st.title}」的页面（{st.page}）上，亮的却是 {bar.current()!r}"
    # 站在报价页时侧栏必须亮挂着报价的那一项
    bar.set_current("pricing")
    assert bar.buttons[STAGE_TO_NAV["quote"]].isChecked()
