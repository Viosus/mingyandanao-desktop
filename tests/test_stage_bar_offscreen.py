"""阶段条与阶段底栏（离屏）。

锁三件事：
1. 阶段条只**画**状态，点它不会改状态（完成与否恒由库里的数据算）；
2. 卡住时后面几步一眼看得出是灰的，且底栏用红字说卡在哪；
3. 纯文字——角标里不许出现 emoji 或图形记号（铁律 5）。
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

from bll.store import db as db_mod  # noqa: E402
from bll.workflow.stages import STAGE_ORDER, stage_states  # noqa: E402
from ui.widgets.stage_bar import MORE_ITEMS, StageBar  # noqa: E402
from ui.widgets.stage_footer import StageFooter  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _states(tmp_path, *, errors: int = 0):
    conn = db_mod.connect(str(tmp_path / "t.db"))
    conn.execute("INSERT INTO orders(contract_no, customer) VALUES('HT1','冠鲁')")
    conn.execute("INSERT INTO contracts(order_id, contract_no) VALUES(1,'HT1')")
    conn.execute("INSERT INTO material_lists(order_id, project_name) VALUES(1,'歇甲庄')")
    cur = conn.execute(
        "INSERT INTO check_runs(order_id, passed, summary, checked_rules_json)"
        " VALUES(1, ?, '结论', '[]')", (0 if errors else 1,))
    rid = int(cur.lastrowid)
    for i in range(errors):
        conn.execute(
            "INSERT INTO check_findings(check_run_id, severity, rule_id, message)"
            " VALUES(?, 'error', 'r', '对不上')", (rid,))
    conn.commit()
    out = stage_states(conn)
    conn.close()
    return out


# ---------------------------------------------------------------- 阶段条

def test_bar_shows_five_stages_in_order(tmp_path) -> None:
    bar = StageBar()
    bar.set_states(_states(tmp_path))
    assert list(bar._buttons) == list(STAGE_ORDER)  # noqa: SLF001


def test_bar_paints_states(tmp_path) -> None:
    bar = StageBar()
    bar.set_states(_states(tmp_path, errors=8))

    btn = bar._buttons  # noqa: SLF001
    assert btn["intake"].property("state") == "done"
    assert btn["check"].property("state") == "blocked"
    assert btn["check"]._badge.text() == "8 个错误"   # noqa: SLF001
    # 卡住之后的步骤一律灰着
    for key in ("quote", "deliver"):
        assert btn[key].property("state") == "pending", key


#: emoji 与图形记号所在的 Unicode 区段（铁律 5 禁用）。
#: 全角空格 U+3000、中文标点这些排版字符不在其列，是正常文案的一部分。
_PICTOGRAPH_RANGES = (
    (0x1F300, 0x1FAFF),   # emoji 与各类象形符号
    (0x2190, 0x21FF),     # 箭头
    (0x2600, 0x27BF),     # 杂项符号、装饰符号（含 ✓ ✗ ★）
    (0x2B00, 0x2BFF),     # 杂项符号与箭头
    (0xFE0F, 0xFE0F),     # emoji 变体选择符
)


def _has_pictograph(text: str) -> str:
    for ch in text:
        code = ord(ch)
        if any(lo <= code <= hi for lo, hi in _PICTOGRAPH_RANGES):
            return ch
    return ""


def test_badges_are_plain_text(tmp_path) -> None:
    """铁律 5：纯文字，不许出现 emoji 或图形记号。"""
    bar = StageBar()
    for states in (_states(tmp_path), _states(tmp_path / "b", errors=3)):
        bar.set_states(states)
        for b in bar._buttons.values():          # noqa: SLF001
            text = b._title.text() + b._badge.text() + (b.toolTip() or "")  # noqa: SLF001
            bad = _has_pictograph(text)
            assert not bad, f"{text!r} 里有图形记号 {bad!r}"


def test_clicking_a_stage_only_navigates(tmp_path) -> None:
    """点标签只是跳过去看——绝不改阶段状态。"""
    bar = StageBar()
    states = _states(tmp_path, errors=2)
    bar.set_states(states)
    before = [(s.key, s.state) for s in states]

    got: list[str] = []
    bar.stage_clicked.connect(got.append)
    bar._buttons["check"].click()      # noqa: SLF001

    assert got == ["check"]            # 跳到核对页
    assert [(s.key, s.state) for s in states] == before   # 状态一个字没动
    assert bar._buttons["check"].property("state") == "blocked"  # noqa: SLF001


def test_active_page_highlight_is_separate_from_stage_state(tmp_path) -> None:
    """「正在看哪页」与「当前该做哪步」是两回事：可以在看一个已完成的阶段。"""
    bar = StageBar()
    bar.set_states(_states(tmp_path))
    bar.set_active_page("orders")
    assert bar._buttons["intake"].isChecked()             # noqa: SLF001
    assert bar._buttons["intake"].property("state") == "done"  # noqa: SLF001


def test_more_menu_holds_aux_modules_with_exit_last() -> None:
    """辅助模块收进「更多」，退出排最末（原先夹在设置与关于之间）。"""
    keys = [k for k, _ in MORE_ITEMS]
    assert keys[-1] == "exit"
    for expected in ("dict", "kb", "settings", "about"):
        assert expected in keys
    # 五个阶段不该同时又出现在「更多」里
    assert "check" not in keys and "dwg" not in keys


# ---------------------------------------------------------------- 阶段底栏

def test_footer_points_at_next_step(tmp_path) -> None:
    footer = StageFooter()
    footer.set_states(_states(tmp_path))
    assert not footer._next.isHidden()          # noqa: SLF001
    assert footer._next.text()                  # noqa: SLF001 - 有具体的下一步

    got: list[tuple] = []
    footer.navigate.connect(lambda p, q: got.append((p, q)))
    footer._next.click()                        # noqa: SLF001
    assert got and got[0][0]                    # 跳到了某一页


def test_footer_turns_red_when_blocked(tmp_path) -> None:
    footer = StageFooter()
    footer.set_states(_states(tmp_path, errors=8))
    assert footer._text.property("tone") == "blocked"   # noqa: SLF001
    assert "错误" in footer._text.text()                # noqa: SLF001


def test_footer_question_mentions_current_stage(tmp_path) -> None:
    """「问 AI」问的是当前这步的实际情况，不是一句泛泛的「怎么办」。"""
    footer = StageFooter()
    footer.set_states(_states(tmp_path, errors=8))
    asked: list[str] = []
    footer.ask_ai.connect(asked.append)
    footer._ask.click()                         # noqa: SLF001
    assert asked and "核对" in asked[0] and "错误" in asked[0]


def test_footer_hides_next_when_nothing_to_do(tmp_path) -> None:
    """全走完了就别再指「下一步」。"""
    conn = db_mod.connect(str(tmp_path / "done.db"))
    conn.execute("INSERT INTO orders(contract_no, customer) VALUES('HT1','冠鲁')")
    conn.execute("INSERT INTO contracts(order_id, contract_no) VALUES(1,'HT1')")
    conn.execute("INSERT INTO material_lists(order_id, project_name) VALUES(1,'歇甲庄')")
    conn.execute(
        "INSERT INTO material_lines(material_list_id, glass_no, drawing_no)"
        " VALUES(1, '1-1', '')")
    conn.execute(
        "INSERT INTO check_runs(order_id, passed, summary, checked_rules_json)"
        " VALUES(1, 1, '通过', '[]')")
    conn.execute("INSERT INTO quotes(order_id, version) VALUES(1, 1)")
    conn.execute(
        "INSERT INTO files(order_id, kind, doc_kind, src_path)"
        " VALUES(1, 'export_xlsx', 'export', 'D:/out/x.xlsx')")
    conn.commit()
    states = stage_states(conn)
    conn.close()

    footer = StageFooter()
    footer.set_states(states)
    assert footer._next.isHidden()              # noqa: SLF001
    # 2026-09-08 用户第 2 条：底栏不再挂「N/5 步已完成 · 当前：…」那句，只在卡住时说话。
    # 全走完了自然什么都不说——「下一步」按钮已经藏了，这一条仍然验得住「没事就别指路」。
    assert footer._text.text() == ""             # noqa: SLF001


# ---------------------------------------------------------------- 回归：两个真 bug

def test_stage_page_identity_is_never_overwritten(tmp_path) -> None:
    """`StageState.page` 是阶段的身份，任何分支都不许改它。

    2026-08-28 踩过：当年的图纸阶段在缺料单明细时把 `page` 改成 "orders" 去指导入口，
    结果站在那页时整条阶段条一个都不亮——用户看不出自己在第几步，而这正是
    阶段条存在的全部理由。引导落点改用 `next_page`。图纸阶段 2026-09-05 裁掉，规则不变。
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

    for st in states:
        assert st.page == STAGE_PAGES[st.key], f"{st.key} 的 page 被改成了 {st.page}"
        if st.next_page:
            assert st.next_page != st.page or st.next_params == st.params

    # 站在报价页时阶段条必须亮「报价」
    bar = StageBar()
    bar.set_states(states)
    bar.set_active_page("pricing")
    assert bar._buttons["quote"].isChecked()         # noqa: SLF001


def test_shared_page_prefers_current_stage(tmp_path) -> None:
    """一页只属一个阶段时按各自的页点亮；共用消歧机制保留给未来的共用者。

    历史：接单与交付曾共用订单页，本测试当年锁的是「共用时认当前该做的那一步」。
    2026-08-30 交付有了自己的页（v0.4 第 5 条分家），共用场景消失——
    现在锁的是分家后的直接映射：orders 只亮接单、deliver 亮交付。
    `set_active_page` 里的消歧逻辑保留（哪天再出现共用页仍然要对）。
    """
    conn = db_mod.connect(str(tmp_path / "t.db"))
    conn.execute("INSERT INTO orders(contract_no, customer) VALUES('HT1','冠鲁')")
    conn.execute("INSERT INTO contracts(order_id, contract_no) VALUES(1,'HT1')")
    conn.execute("INSERT INTO material_lists(order_id, project_name) VALUES(1,'歇甲庄')")
    conn.execute(
        "INSERT INTO material_lines(material_list_id, glass_no, drawing_no)"
        " VALUES(1, '1-1', '')")
    conn.execute(
        "INSERT INTO check_runs(order_id, passed, summary, checked_rules_json)"
        " VALUES(1, 1, '通过', '[]')")
    conn.commit()
    # 再补一版报价，让当前阶段推进到交付（交付与接单共用订单页）
    conn.execute("INSERT INTO quotes(order_id, version) VALUES(1, 1)")
    conn.commit()
    states = stage_states(conn)
    conn.close()

    bar = StageBar()
    bar.set_states(states)
    bar.set_active_page("orders")
    checked = [k for k, b in bar._buttons.items() if b.isChecked()]  # noqa: SLF001
    assert checked == ["intake"], checked
    bar.set_active_page("deliver")
    checked = [k for k, b in bar._buttons.items() if b.isChecked()]  # noqa: SLF001
    assert checked == ["deliver"], checked
