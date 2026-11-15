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
from tests import probes_pages as pp  # noqa: E402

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


def _report(page) -> str:
    """报告整段文字（逐行拼起来）。2026-09-20 起这张表装的是报告，不是五列发现表。"""
    return "\n".join((page._table.item(r, 0).text() if page._table.item(r, 0) else "")
                      for r in range(page._table.rowCount()))


def test_a_cross_box_finding_shows_which_file_and_where(shown) -> None:
    """跨框发现的文件名与位置要摆出来，而且**不许带绝对路径**。

    2026-09-20 起这两样不再是两个格子，而是写在报告那一条的抬头括号里。
    要守的事没变：看得出是哪份单据、哪一处，且路径不许露出来。
    """
    page, host, app = shown
    pp.set_bucket(page, "all")
    page._show_findings(_rows_mixed())
    app.processEvents()

    text = _report(page)
    assert "26.8.13山东冠鲁歇甲城料单带单价.xls" in text
    assert "BL-503" in text and "核对框 1" in text
    # 绝对路径不许出现（2026-09-14 那条护栏，这次不能破）
    assert "\\" not in text


def test_a_row_with_no_place_says_why_instead_of_going_blank(shown) -> None:
    """没有出处的那几条要说明白为什么，不留白。

    空白看着像「系统查不出位置」，实际是「这一项根本没查」——两件事在界面上
    必须分得出来（同 data_root 那条「全程没有一句话说过这不是云库」的教训）。
    2026-09-20 起这件事由报告第二节那句「…——这 N 条没跑：…」扛，2026-11-04 起由「其余」里「没核：…」那一行扛。
    """
    page, host, app = shown
    pp.set_bucket(page, "all")
    page._show_findings(_rows_mixed())
    app.processEvents()

    text = _report(page)
    assert "其余" in text
    assert "没核：" in text, text


def test_rows_are_ordered_by_how_much_they_matter(shown) -> None:
    """错误在前、提醒次之、没核成殿后。

    按框那条路的原序是**规则注册表顺序**，一条错误能排在九条「任务单未提供」下面；
    按库那条是 SQL 的 ORDER BY severity。同一张表两副面孔本身就是「紊乱」。
    2026-09-20 起这件事由报告的分节扛；2026-11-04 起问题逐条编号在前（错误排在提醒前面），没核成的收在「其余」里殿后。
    """
    page, host, app = shown
    pp.set_bucket(page, "all")
    page._show_findings(_rows_mixed())
    app.processEvents()

    text = _report(page)
    assert text.index("发现") < text.index("其余") < text.index("没核："), "没核成的殿后"
    rank = {"error": 0, "warning": 1}
    numbered = [page._finding_at(r) for r in range(page._table.rowCount())
                if page._table.item(r, 0) and page._table.item(r, 0).text()[:1].isdigit()]
    sevs = [rank[page._rows[i]["severity"]] for i in numbered if i >= 0]
    assert sevs == sorted(sevs) and 0 in sevs and 1 in sevs, "错误要排在提醒前面"


def test_an_all_not_checked_run_does_not_open_on_an_empty_table(shown) -> None:
    """一跑下来全是「没核成」时，别停在空的分区上。

    缺省分区是「要处理的」，而真实一跑里这一格常常是 0 条——于是人看到一张空表，
    分区按钮还被置灰，看上去就是「一个位置都没列出来」。
    """
    page, host, app = shown
    rows = [r for r in _rows_mixed() if r["severity"] == "info"]
    page._show_findings(rows)
    app.processEvents()

    text = _report(page)
    assert "没核：" in text, "报告里什么都没有"
    assert any(not page._table.isRowHidden(r) for r in range(page._table.rowCount()))


def test_the_user_s_own_bucket_choice_is_not_overridden(shown) -> None:
    """人自己点过分区按钮之后，就不再替他挑。"""
    page, host, app = shown
    pp.set_bucket(page, "cannot_check")
    page._show_findings(_rows_mixed())
    app.processEvents()

    assert page._bucket == "cannot_check"


def test_the_retired_findings_table_widths_are_gone_from_code_and_template() -> None:
    """五列发现表的列宽口径 2026-09-20 起没人读（报告只剩一列铺满）；2026-09-25 P9 删掉。
    钉住的是「旋钮不能转了没反应」：模板里不许再摆那一段，代码里也不许再留没人调用的读取函数。"""
    import activity.check_activity as mod

    assert not hasattr(mod, "_table_w") and not hasattr(mod, "_TABLE_W")
    template = (ROOT / "config" / "check_rules.example.yaml").read_text(encoding="utf-8")
    assert "rule_max_w_px" not in template and "message_min_w_px" not in template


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
    pp.set_bucket(page, "all")
    page._show_findings([row])
    app.processEvents()

    # 2026-09-20 起出处写在报告那一条的抬头括号里（不再是两个格子），要守的没变：
    # 摆出来的是**被查那一侧**，完整的「A 对 B」留在 tooltip 里
    # 2026-11-04 起出处写在那一条问题下面一行（同一条发现的两行）
    at = next(r for r in range(page._table.rowCount()) if page._finding_at(r) == 0)
    line = "\n".join(page._table.item(r, 0).text() for r in range(page._table.rowCount())
                     if page._finding_at(r) == 0)
    assert "ReportServer.pdf" in line, line      # 框 2 那一份，不是框 1 的料单
    assert "核对框 2" in line, line
    assert "核对框 1" not in line, f"报告里只摆被查那一侧：{line}"
    assert "核对框 1" in page._table.item(at, 0).toolTip()
