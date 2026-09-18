"""发现表的列宽与位置两列（2026-09-16 用户报的两件事）。

用户原话：「现在核实完出的文本非常紊乱，首先没有指出问题的位置，然后『怎么回事』
一栏总是不拉伸，以至于只能显示前几个字」。

两件事各有各的根因，本文件逐条锁住：

1. **「怎么回事」拉不开** —— `_show_findings` 末尾原先调 `resizeColumnsToContents()`，
   它把**最后一列也一并 resize**，而 `QHeaderView::resizeSection` 内部有
   `qBound(min, size, maximumSectionSize())`，`mark_table` 又把上限全局钉死在 320px，
   于是 min(整句 1651px, 320) = 320，把建表时 `stretchLastSection` 铺好的 1198px
   整个盖掉。实测：调用前 [100,100,100,100,1198]，调用后 [52,151,320,235,320]，
   表格右边空着 520px，127 字的说明只看得见 24 个字。
   修法是**只量前四列**，最后一列一格都不碰（`_fit_columns`）。
   ⚠ 这里最容易改错的一步是「窄窗兜底」写成 `resizeColumnToContents(最后一列)`——
   那就是把正在修的 bug 原样叫回来（实测会把它设成 1555px、总宽 2360 超视区）。

2. **位置没指出来** —— `present._split_one` 只认「料单「/表「/任务单 /合同 /图纸 」
   五种开头，而跨框比对与 AI 核对拼出来的出处前面多一段「核对框 N / 」，
   整条落进兜底分支：「哪份文件」恒空、九十几个字顶满「哪一处」。
   核对页的主路就是框对框，所以这一条影响的是绝大多数发现。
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

from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget  # noqa: E402

#: 真实的一份跨框发现长什么样（`cross_box._piece_diff` 拼的，见 cross_box.py:137/265）
_BOX_WHERE = (r"核对框 1 / 料单「E:\x\26.8.13山东冠鲁歇甲城料单带单价.xls」/1-玻璃单/玻璃编号 BL-503"
              "　对　"
              r"核对框 2 / 任务单 JX2026001/楼层编号 BL-503")

#: 真实的一条 material-dup 说明，127 字——就是它在表里只剩二十来个字
_LONG_MSG = ("玻璃编号「BL-503」（1773.5×5969）在这份料单里出现了 2 次（「1-玻璃单」、"
             "「4-南立面玻璃」），几行的尺寸、数量、单价逐字相同——多出来的这 2 片"
             "合计 21.17㎡、按料单单价算 7833.66 元。请确认是不是同一批玻璃写了两遍。")


@pytest.fixture
def shown(tmp_path, monkeypatch):
    """把核对页放进一个真有宽度的窗口里 show 出来——**离屏也要有几何**。

    不 show 的话 `viewport().width()` 是 0，`_fit_columns` 会早退，
    这条用例就什么都验不到（正是 0.5.9 那次「全绿着发出去、真机一点就崩」的形状）。
    """
    from bll.store import db as db_mod

    monkeypatch.setattr(db_mod, "default_db_path", lambda: Path(str(tmp_path / "c.db")))
    from activity.check_activity import CheckActivity

    app = QApplication.instance() or QApplication([])
    host = QWidget()
    host.resize(1280, 760)
    lay = QVBoxLayout(host)
    lay.setContentsMargins(0, 0, 0, 0)
    page = CheckActivity()
    lay.addWidget(page)
    host.show()
    app.processEvents()
    return page, host, app


def _rows_mixed():
    """两条真问题（有出处、说明很长）+ 三条「没核成」（本来就没有出处）。"""
    return [
        {"severity": "warning", "rule_id": "material-dup",
         "message": _LONG_MSG, "where_text": _BOX_WHERE},
        {"severity": "error", "rule_id": "box-piece-diff",
         "message": _LONG_MSG, "where_text": _BOX_WHERE},
        {"severity": "info", "rule_id": "perimeter-formula",
         "message": "任务单未提供，无法核对周长公式", "where_text": ""},
        {"severity": "info", "rule_id": "drawing-ref",
         "message": "任务单未提供，无法核对图号引用", "where_text": ""},
        {"severity": "info", "rule_id": "qty-reconcile",
         "message": "料单与任务单未同时提供，无法对账片数", "where_text": ""},
    ]


def _widths(page):
    return [page._table.columnWidth(c) for c in range(page._table.columnCount())]


def test_the_message_column_takes_the_leftover_width(shown) -> None:
    """「怎么回事」吃掉前四列用剩的全部宽度，而不是停在 320px。"""
    page, host, app = shown
    page._set_bucket("all")
    page._show_findings(_rows_mixed())
    app.processEvents()

    w = _widths(page)
    assert w[4] > 320, f"最后一列还是被 320 顶着：{w}"
    # 五列加起来铺满视区，不多不少（±4px 是边框与取整）
    assert abs(sum(w) - page._table.viewport().width()) <= 4, w
    assert page._table.horizontalScrollBar().maximum() == 0, f"不该出横向滚动条：{w}"


def test_widening_the_window_widens_the_message_column(shown) -> None:
    """窗口拉宽，最后一列跟着变宽——列宽不是只在填表那一刻算一次。"""
    page, host, app = shown
    page._set_bucket("all")
    page._show_findings(_rows_mixed())
    app.processEvents()
    before = _widths(page)[4]

    host.resize(1920, 760)
    app.processEvents()
    page._fit_columns()          # resizeEvent 是防抖的，这里直接催一次
    app.processEvents()

    assert _widths(page)[4] > before
    assert page._table.horizontalScrollBar().maximum() == 0


def test_the_front_columns_stay_within_their_caps(shown) -> None:
    """前四列各自封顶——把 320 上限解除之后，没有一列能跑飞。"""
    page, host, app = shown
    page._set_bucket("all")
    page._show_findings(_rows_mixed())
    app.processEvents()

    from activity.check_activity import _table_w

    lim = _table_w()
    w = _widths(page)
    assert w[1] <= lim["rule_max_w_px"], w
    assert w[2] <= lim["file_max_w_px"], w
    assert w[3] <= lim["where_max_w_px"], w


def test_a_cross_box_finding_shows_which_file_and_where(shown) -> None:
    """跨框发现要拆得出文件名与位置——原先这两格是「空 + 九十几个字挤一格」。"""
    page, host, app = shown
    page._set_bucket("all")
    page._show_findings(_rows_mixed())
    app.processEvents()

    at_file = page._table.item(0, 2).text()
    at = page._table.item(0, 3).text()
    assert at_file == "26.8.13山东冠鲁歇甲城料单带单价.xls", at_file
    assert "BL-503" in at, at
    assert "核对框 1" in at, at
    # 绝对路径不许出现在表里（2026-09-14 那条护栏，这次不能破）
    assert "\\" not in at_file and "\\" not in at


def test_a_row_with_no_place_says_why_instead_of_going_blank(shown) -> None:
    """没有出处的那几行要说明白为什么没有，不留白格。

    空白格看着像「系统查不出位置」，实际是「这一项根本没查」——两件事在界面上
    必须分得出来（同 data_root 那条「全程没有一句话说过这不是云库」的教训）。
    """
    page, host, app = shown
    page._set_bucket("all")
    page._show_findings(_rows_mixed())
    app.processEvents()

    r = next(r for r in range(page._table.rowCount())
             if page._table.item(r, 0).text() == "没核成")
    assert page._table.item(r, 2).text().strip() == "本次没有"
    assert page._table.item(r, 3).text().strip() == "不指向某一处"
    assert page._table.item(r, 3).toolTip().strip()


def test_rows_are_ordered_by_how_much_they_matter(shown) -> None:
    """错误在前、提醒次之、没核成殿后。

    按框那条路的原序是**规则注册表顺序**，一条错误能排在九条「任务单未提供」下面；
    按库那条是 SQL 的 ORDER BY severity。同一张表两副面孔本身就是「紊乱」。
    """
    page, host, app = shown
    page._set_bucket("all")
    page._show_findings(_rows_mixed())
    app.processEvents()

    got = [page._table.item(r, 0).text() for r in range(page._table.rowCount())]
    assert got == ["错误", "提醒", "没核成", "没核成", "没核成"], got


def test_an_all_not_checked_run_does_not_open_on_an_empty_table(shown) -> None:
    """一跑下来全是「没核成」时，别停在空的「要处理的」分区上。

    缺省分区是「要处理的」，而真实一跑里这一格常常是 0 条——于是人看到一张空表，
    分区按钮还被置灰，看上去就是「一个位置都没列出来」。
    """
    page, host, app = shown
    rows = [r for r in _rows_mixed() if r["severity"] == "info"]
    page._show_findings(rows)
    app.processEvents()

    visible = sum(not page._table.isRowHidden(r) for r in range(page._table.rowCount()))
    assert visible == len(rows), f"自动退到「全部」才对，现在只看得见 {visible} 行"


def test_the_user_s_own_bucket_choice_is_not_overridden(shown) -> None:
    """人自己点过分区按钮之后，就不再替他挑。"""
    page, host, app = shown
    page._set_bucket("cannot_check")
    page._show_findings(_rows_mixed())
    app.processEvents()

    assert page._bucket == "cannot_check"


def test_layout_defaults_survive_a_config_without_the_new_section(monkeypatch) -> None:
    """现场机器的 check_rules.yaml 读不到 `presentation.table` 也要有一份宽度。

    装机那天铺的配置覆盖安装原样保留，新增的段在所有升级上来的机器上一行都读不到
    （0.6.8 那次 material-dup 缺省严重度的教训）。所以代码层必须有同一份缺省。
    """
    import activity.check_activity as mod

    monkeypatch.setattr("bll.config.load_check_rules", lambda: {})
    got = mod._table_w()
    assert set(got) == set(mod._TABLE_W)
    assert all(isinstance(v, int) and v > 0 for v in got.values()), got


def test_squeezing_a_column_takes_only_what_is_needed(shown) -> None:
    """窗口越窄，「怎么回事」只能越窄——**不许反过来**。

    2026-09-16 对抗式复核实测捞出来的：原先挤压是 `setColumnWidth(c, floor)`
    无条件砸到下限，缺 1px 也把「哪份文件」那 180px 整段收走，于是
    窗宽 1366 时最后一列 510px、缩到 1280 反而变成 567px（窄了 86px、宽了 57px），
    而「哪份文件」恒定停在 140px —— 在 140px 上两份真实单据的名字用 ElideMiddle
    画出来**逐字相同**，正是 `_MiddleElide` 写了一整段留档要防的那件事。
    """
    page, host, app = shown
    page._set_bucket("all")
    page._show_findings(_rows_mixed())
    app.processEvents()

    seen = []
    for w in (1600, 1500, 1400, 1300, 1280, 1200, 1100):
        host.resize(w, 760)
        app.processEvents()
        page._fit_columns()
        app.processEvents()
        seen.append((w, _widths(page)))

    for (w1, a), (w2, b) in zip(seen, seen[1:]):
        assert b[4] <= a[4], f"窗口从 {w1} 缩到 {w2}，最后一列却从 {a[4]} 变宽到 {b[4]}"
        assert b[2] <= a[2], f"窗口从 {w1} 缩到 {w2}，「哪份文件」却从 {a[2]} 变宽到 {b[2]}"


def test_a_cross_box_finding_points_at_the_box_being_checked(shown) -> None:
    """跨框发现指向**被查的那一框**（核对框 1 当范本）——只弹一份文件，还看得见哪一行。

    2026-09-16 用户：「点击只会弹出其中一个文件，另一个文件上对应的错误并不知道在哪里，
    可以设计成核对框1为范本，检查核对框2的错误。」
    在此之前 `cross_box._finding` 的签名里压根没有来源参数，跨框发现的 `source_file`
    恒为空串，实测双击**一个文件都打不开**。
    """
    page, host, app = shown
    row = {
        "severity": "error", "rule_id": "box-piece-diff", "message": _LONG_MSG,
        "where_text": _BOX_WHERE,
        "source_file": r"E:\x\ReportServer.pdf",
        "at_where": r"核对框 2 / 任务单 JX2026001/楼层编号 BL-503",
        "at_hint": "",
    }
    page._set_bucket("all")
    page._show_findings([row])
    app.processEvents()

    at_file = page._table.item(0, 2).text()
    at = page._table.item(0, 3).text()
    assert at_file == "ReportServer.pdf", at_file      # 框 2 那一份，不是框 1 的料单
    assert at.startswith("核对框 2"), at
    assert "核对框 1" not in at, f"表里只摆被查那一侧：{at}"
    # 完整的「A 对 B」没有丢——tooltip 拿的是原串
    assert "核对框 1" in page._table.item(0, 3).toolTip()
