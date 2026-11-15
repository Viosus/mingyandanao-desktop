"""核对页可读性改造（2026-09-14 用户「现在的核对功能晦涩难懂」）。

改造前实跑取证（同一屏上同时出现）：

    右上角  按框核对 · 2 个框 · 通过
    总结    总结：6 处提醒，最集中的几类——
    表格    说明 | 周长算得平不平 | （空） | 任务单未提供，无法核对周长公式 | （空） | 未提供
    阶段条  还没跑过核对。   [跑一次核对]      ← 而页面上早就没有这个按钮

四类结构性毛病：结论互相打架、没核成的噪音淹掉真问题、话看不全、到不了现场。
本文件逐条锁住修完之后的样子。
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

from PySide6.QtWidgets import QApplication  # noqa: E402
from tests import probes_pages as pp  # noqa: E402


@pytest.fixture
def page(tmp_path, monkeypatch):
    from bll.store import db as db_mod

    db_path = str(tmp_path / "c.db")
    monkeypatch.setattr(db_mod, "default_db_path", lambda: Path(db_path))
    from activity.check_activity import CheckActivity

    _app = QApplication.instance() or QApplication([])
    return CheckActivity()


def _rows(n_err=0, n_warn=0, n_info=0):
    out = []
    for i in range(n_err):
        out.append({"severity": "error", "rule_id": "area-formula",
                    "message": f"单件面积与宽×高不符 {i}", "where_text": r"料单「D:\a\b.xls」/1-玻璃单/玻璃编号 A-12",
                    "expected": "8.079㎡", "actual": "8.579㎡"})
    for i in range(n_warn):
        out.append({"severity": "warning", "rule_id": "flow-remark-consistency",
                    "message": f"料单要求现场复尺 {i}", "where_text": r"料单「D:\a\b.xls」/1-玻璃单/表尾备注"})
    for i in range(n_info):
        out.append({"severity": "info", "rule_id": "perimeter-formula",
                    "message": "任务单未提供，无法核对周长公式", "where_text": "",
                    "expected": "", "actual": "未提供"})
    return out


def _visible(page) -> int:
    """看得见**几条发现**。

    2026-09-20 报告取代发现表之后，一条发现占好几行（编号那行 + 说明 + 应为/实际），
    而抬头、小标题这些行恒可见——数行数已经不等于数发现了，
    所以经 `_finding_at` 换算回发现下标再去重。
    """
    seen = set()
    for r in range(page._table.rowCount()):
        if page._table.isRowHidden(r):
            continue
        idx = page._finding_at(r)
        if idx >= 0:
            seen.add(idx)
    return len(seen)


def _row_of(page, idx: int) -> int:
    """第 idx 条发现在报告里的第一行（选中 / 双击要用行号）。"""
    for r in range(page._table.rowCount()):
        if page._finding_at(r) == idx:
            return r
    raise AssertionError(f"报告里找不到第 {idx} 条发现")


def _report(page) -> str:
    """报告整段文字（逐行拼起来）。"""
    return "\n".join((page._table.item(r, 0).text() if page._table.item(r, 0) else "")
                      for r in range(page._table.rowCount()))


# ------------------------------------------------- 页面上不再有第二处结论

def test_the_page_carries_no_summary_block_at_all(page) -> None:
    """总结区 2026-09-17 按用户要求整块砍掉（原话「总结的功能也没有砍掉」）。

    这是 09-16「把结论的这一栏直接删掉不要了」那句的完整范围——那一轮只删了
    「结论：…」那一行，整块还在。它摆的三样都没有丢：**条数**在分区按钮上，
    **对上了什么 / 最集中的几类**在「复制核对报告」那三节里。
    """
    page._show_findings(_rows(n_err=2, n_warn=1, n_info=9))
    assert not hasattr(page, "_digest")
    # 条数仍然看得见，而且是数出来的：2026-11-04 分区键撤了，条数在报告的开场与「没核」那一行里
    text = _report(page)
    assert "发现 3 处问题：" in text
    assert "没核：没有生产任务单（9 项）。" in text
    assert not hasattr(page, "_todo_btn") and not hasattr(page, "_blocked_btn"), "分区键 2026-11-04 撤了"
    # 右上角照旧只说「谁跑的」，不给第二个结论
    assert "通过" not in page._summary.text() and "未通过" not in page._summary.text()


def test_all_not_checked_never_reads_as_all_clear(page) -> None:
    """全是「没核成」时说成「没问题」是最要紧的一条（铁律 3）。

    这条保证原先靠总结区那句「不等于全对」。总结区砍掉之后落在两处，
    **都必须在**：① 分区按钮上「要处理的（0）／没核成的（9）」两个数摆着；
    ② 核对报告第一节如实说没有哪条规则是跑完又没报问题的，第三节逐条列没核成的。
    """
    page._show_findings(_rows(n_info=9))

    from bll.check.report_text import build

    text = build(page._rows, checked_rules=["perimeter-formula"], tallies=[])
    # 2026-11-04 换形状之后这件事由**开场那一句**扛：一样都没核成时不说「没发现问题」，
    # 说「这一次什么都没核成。」——要守的是「不许读成一切正常」，不是哪一句话本身。
    assert "这一次什么都没核成。" in text and "没发现问题" not in text
    assert "没核：没有生产任务单（9 项）。" in text, "九条一条都没藏：项数写在那一行里"
    assert "都对" not in text and "对上了" not in text


def test_empty_says_different_things_in_different_situations(page) -> None:
    """「看已忽略」里一条都没有 ≠ 核对没问题——不许两种处境共用一句话。

    这句话原先住在总结区的 `_empty_digest_text` 里，砍掉之后挪到了提示条。
    """
    page._show_findings([])
    assert "没有发现问题" in page._hint.text()
    page._show_dismissed = True
    page._show_findings([])
    assert "忽略" in page._hint.text() and "没有发现问题" not in page._hint.text()


# ---------------------------------------------------------------- 分区

def test_not_checked_is_folded_into_one_line_but_counted_in_plain_sight(page) -> None:
    """9 条没核成的不各占一行，收成「没核」那一行——但项数明写着、每一条的原话在那一行的悬停里（铁律 3 不许藏没）。

    2026-11-04 起报告整份摆（分区键撤了），问题在最前面；「没核」那一行恒在、不随分区藏。"""
    page._show_findings(_rows(n_err=2, n_warn=1, n_info=9))
    assert _visible(page) == 3, "三条问题逐条摆出来"
    text = _report(page)
    assert "没核：没有生产任务单（9 项）。" in text
    r = next(i for i in range(page._table.rowCount()) if "没核：" in page._table.item(i, 0).text())
    assert not page._table.isRowHidden(r)
    assert "任务单未提供，无法核对周长公式" in page._table.item(r, 0).toolTip(), "原话在悬停里"
    pp.set_bucket(page, "cannot_check")
    assert not page._table.isRowHidden(r), "合成的那一行不跟着分区藏"


def test_clear_filter_resets_the_bucket_too(page) -> None:
    """「看全部」必须同时清掉级别筛选**和**分区——只清一半就是界面说假话。"""
    page._show_findings(_rows(n_err=3, n_warn=5, n_info=4))
    pp.set_bucket(page, "todo")
    page.apply_params({"severity": "error"})
    assert _visible(page) == 3
    page._clear_filter()
    # 8 条要处理的逐条列出；没核成那 4 条收成「没核」那一行（不挂某一条，恒可见）
    assert _visible(page) == 8, "恢复后要处理的 8 条都要回来"
    assert page._bucket == "all"
    assert "没核：没有生产任务单（4 项）。" in _report(page), "没核成的 4 条一个都没藏，只是收成一行"


# ---------------------------------------------------------------- 位置与详情

def test_the_page_shows_a_report_not_a_findings_table(page) -> None:
    """2026-09-20 用户：「核对完只给用户看报告，现在的错误表可以弃用。」

    五列的发现表没了，换成一列的报告；出处仍然要摆出来，而且**不许带绝对路径**
    （原先那一列以 60 字符的绝对路径打头，2026-09-14 收掉的）。
    """
    page._show_findings(_rows(n_err=1))
    assert page._table.columnCount() == 1
    head = page._table.horizontalHeaderItem(0).text()
    # 2026-09-28 铁律 12：表头只写名字，括号里的用法（「双击一条，跳到……」）删了
    assert head == "核对报告", head

    text = _report(page)
    assert "发现 1 处问题：" in text
    assert "b.xls" in text and "1-玻璃单 · 玻璃编号 A-12" in text
    assert "\\" not in text, "报告里不许出现绝对路径"
    at = _row_of(page, 0)
    assert r"D:\a\b.xls" in page._table.item(at, 0).toolTip(), "全貌要在 tooltip 里"


def test_every_finding_line_has_a_tooltip(page) -> None:
    """窄窗下长说明仍可能看不全——带编号的那几行都要能看到全文。

    那是报告内容本身（数据）。打头那一行 2026-09-28 起只写规则的名字，不再写
    「这条规则查的是什么」的说明（铁律 12；那张说明表 2026-10-04 删了）。"""
    from bll.check.rules import rule_title

    page._show_findings(_rows(n_err=1))
    at = _row_of(page, 0)
    tip = page._table.item(at, 0).toolTip()
    assert tip, "带编号的那一行没有 tooltip"
    assert tip.splitlines()[0] == rule_title("area-formula"), tip


def test_rule_tooltip_drops_the_english_id(page) -> None:
    """受众是运营，「（规则 area-formula）」那半收进 UserRole 就够。"""
    from PySide6.QtCore import Qt

    page._show_findings(_rows(n_err=1))
    item = page._table.item(_row_of(page, 0), 0)
    assert item.data(Qt.ItemDataRole.UserRole) == "area-formula"
    assert "area-formula" not in item.toolTip()
    assert item.toolTip(), "但 tooltip 不能空（test_table_menu 也在看这条）"


def test_a_finding_without_a_source_gets_no_guess_in_its_tooltip(page) -> None:
    """出处与文件都空时，tooltip 不接「这一条没有记下出处（多半是…）」那句解释
    ——那是猜测不是数据（2026-09-28 铁律 12），「在哪儿」那行已经如实说了没有。"""
    page._show_findings(_rows(n_info=1))
    r = next(i for i in range(page._table.rowCount()) if "没核：" in page._table.item(i, 0).text())
    tip = page._table.item(r, 0).toolTip()
    assert tip, "tooltip 仍然不能空：那一条的原话在里面"
    assert "多半是" not in tip and "没有记下出处" not in tip, tip


def test_selecting_a_finding_leaves_the_hint_alone_and_the_rest_is_in_the_tooltip(page) -> None:
    """2026-09-25 P10：详情条删了；应该是 / 实际是 / 在哪儿三行在这一行的 tooltip 里
    ——一样都不许丢（铁律 3）。

    2026-09-28 铁律 12：选中一条**什么都不往提示条上写**。原先接一句「双击这一行，我把这份表
    打开……」/「这一条没有记下是哪份文件，只能自己去……翻」，是用法说明，删了。"""
    page._show_findings(_rows(n_err=1))
    page._hint.setText("")
    at = _row_of(page, 0)
    page._table.selectRow(at)
    assert page._hint.text() == "", page._hint.text()
    # 怎么回事那句在报告里（编号那行下面的说明行）
    assert "单件面积与宽×高不符 0" in _report(page)
    tip = page._table.item(at, 0).toolTip()
    assert "应该是：8.079㎡" in tip and "实际是：8.579㎡" in tip
    assert "在哪儿：" in tip and "b.xls" in tip
    assert not hasattr(page, "_locate_hint") and not hasattr(page, "_on_row_selected")


def test_selecting_rows_never_touches_the_run_result_sentence(page) -> None:
    """跑完一次核对，提示条上写着这一次的结果（这一次用的是、词表没装上那句）。
    选中带编号的一条、选回抬头、清掉选中——那句话一个字都不动（S1 复核那条的意图：
    结果那句话不许被盖掉；2026-09-28 起选中一行本来就不写字）。"""
    from types import SimpleNamespace

    from bll.check.from_files import Box, BoxFile
    from schemas.order import CheckFinding, CheckReport

    a = Box(label="核对框 1", files=[BoxFile(path="料单.xls", name="料单.xls",
                                             read=True, note="料单，1 张分表共 2 行。")])
    b = Box(label="核对框 2", files=[BoxFile(path="任务单.pdf", name="任务单.pdf",
                                             read=True, note="生产任务单 1 张。")])
    report = CheckReport(
        findings=[CheckFinding(rule_id="box-piece-diff", severity="error",
                               message="玻璃编号「BL-101」两边数量对不上",
                               expected="核对框 1：2", actual="核对框 2：5",
                               where="核对框 1 × 核对框 2")],
        checked_rules=["box-piece-diff"], passed=False,
        summary="核对 1 条规则，发现 1 处错误。")
    vocab = "词表没装上：没登录时词典打不开，文字只按字面比。"
    page._box_worker = SimpleNamespace(vocab_note=vocab, row_note="")
    page._on_box_checked([a, b], report, "")
    run_line = page._hint.text()
    assert "这一次用的是" in run_line and vocab in run_line
    assert "不写进数据库" not in run_line, "「结果不写进数据库。」2026-10-15 按提醒删了"

    at = _row_of(page, 0)
    page._table.selectRow(at)
    assert page._hint.text() == run_line
    page._table.selectRow(0)                                  # 第 0 行是抬头
    assert page._hint.text() == run_line
    page._table.clearSelection()
    assert page._hint.text() == run_line


def test_the_persistent_detail_pane_is_gone(page) -> None:
    """用户 2026-09-25：「备注式的叙述完全没必要出现，直接把这个栏砍掉」。
    没选中时常驻的那句「选中上面任意一条，这里会把整段说明摆出来」不许再出现在任何标签上。"""
    from PySide6.QtWidgets import QLabel, QSplitter

    assert not hasattr(page, "_detail")
    assert page.findChildren(QSplitter) == []
    texts = [w.text() for w in page.findChildren(QLabel)]
    assert not any("整段说明摆出来" in t for t in texts), texts
    # 眼睛的小浮层借的「报告」现在就是那张表
    assert page.compact_parts()["report"] is page._table


def test_selecting_a_heading_row_leaves_the_result_line_alone(page) -> None:
    """抬头、小标题那几行没有发现——选中它们时提示条**一个字不动**：
    那里写着的是这一次核对的结果，不许被一句空话盖掉（「干完了不吱声」的反面）。"""
    page._show_findings(_rows(n_err=1))
    page._hint.setText("这一次用的是：核对框 1 · 料单 1 份")
    page._table.selectRow(0)                                  # 第 0 行是抬头
    assert page._hint.text() == "这一次用的是：核对框 1 · 料单 1 份"


def test_double_clicking_a_heading_says_so_instead_of_doing_nothing(page) -> None:
    """报告里抬头、小标题、「对上了」那几行没有出处——**双击要说一句**，
    别让人以为坏了（铁律 6：点了没反应是最糟的表现）。"""
    page._show_findings(_rows(n_err=1))
    said = page._locate_row(page._table.item(0, 0))     # 第 0 行是抬头
    assert "抬头" in said or "小结" in said
    # 2026-09-28 铁律 12：只说结果，后面那句「双击带编号的那几条」是下一步，删了
    assert "双击" not in said, said
    assert page._hint.text() == said


# ---------------------------------------------------------------- 没得比 ≠ 对不上

def test_nothing_to_compare_no_longer_wears_the_mismatch_name() -> None:
    """「…逐片比对这一项没得比」不该顶着「两框逐片对账」这个名字。"""
    from bll.check.cross_box import NOCOMPARE_ID, RULE_IDS
    from bll.check.rules import rule_title

    assert rule_title(NOCOMPARE_ID) == "两框没得比"
    assert NOCOMPARE_ID not in RULE_IDS, \
        "它不是一条可开关的规则，是结果标签；进了 RULE_IDS 就得在出厂 YAML 里配它"


def test_stage_bar_no_longer_points_at_a_button_that_is_gone(tmp_path) -> None:
    """阶段条说「跑一次核对」，而核对页 2026-09-11 起就没有这个按钮了。"""
    from bll.store import db as db_mod
    from bll.workflow.stages import stage_states

    conn = db_mod.connect(str(tmp_path / "s.db"))
    try:
        st = next(s for s in stage_states(conn) if s.key == "check")
    finally:
        conn.close()
    assert st.state == "pending"
    assert "跑一次核对" not in st.detail
    assert "不写进数据库" in st.detail, "要说清按框比的那次为什么不算数"
