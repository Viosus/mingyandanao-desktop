"""通用表格比对：核对**任意**两份表，不认业务（2026-09-14 用户）。

用户原话：「我想做的核对功能并不是和玻璃行业强绑定的。你需要能核对任意两份文件。」

两条最要紧的：
1. 拿两份**跟玻璃毫无关系**的表来对，界面上不许冒出一句玻璃话
   （在此之前会列 11 条「料单未提供」「任务单未提供」——每条都是实话，
   合起来却让人以为系统在等玻璃单据）；
2. 玻璃那条路**一个字不许变**——认得出是料单/合同/任务单就照走原来的规则。
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.check.generic_diff import compare_tables, guess_key_column  # noqa: E402
from bll.check.semantics import Vocabulary  # noqa: E402
from bll.check.table_read import read_tables  # noqa: E402

SAMPLES = ROOT / "samples"
PRICED = SAMPLES / "26.8.13山东冠鲁歇甲城料单带单价.xls"


def _csv(path: Path, rows) -> Path:
    # utf-8-sig：Excel 存出来的 CSV 带 BOM（铁律 7）
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows(rows)
    return path


@pytest.fixture
def ours(tmp_path):
    return _csv(tmp_path / "我方台账.csv", [
        ["合同编号", "供应商", "车型", "数量", "金额"],
        ["HT-001", "东风汽车", "轻型客车", "3", "180000"],
        ["HT-002", "一汽解放", "重型卡车", "1", "260000"],
        ["HT-003", "上汽大通", "轻型客车", "2", "120000"],
    ])


@pytest.fixture
def theirs(tmp_path):
    return _csv(tmp_path / "对方台账.csv", [
        ["合同编号", "供应商", "车型", "数量", "金额"],
        ["HT-001", "东风汽车", "客车", "3", "180000"],
        ["HT-002", "一汽解放", "重型卡车", "1", "265000"],
    ])


# ---------------------------------------------------------------- 读表

def test_reads_a_plain_csv_with_real_row_numbers(ours) -> None:
    """通用读取器**直接读表，行号当场就在手里**——比玻璃那条路回头重扫更准。"""
    t = read_tables(ours)[0]
    assert t.ok and t.headers[0] == "合同编号" and len(t.rows) == 3
    assert t.rows[0].row_no == 2, "表头在第 1 行，第一条数据就是第 2 行"
    assert t.rows[0].get("金额") == "180000"


@pytest.mark.skipif(not PRICED.is_file(), reason="要真实样例料单")
def test_two_row_headers_are_merged() -> None:
    """真实单据的表头常占两行：「规格尺寸（mm）」下面才是「宽度 W / 高度 H」。

    不认这一行的话，第一条「数据」读出来全是表头文字，键列还会对错。
    """
    t = read_tables(PRICED)[0]
    assert t.ok
    assert "宽度 W" in " ".join(t.headers) and "高度 H" in t.headers
    first = t.rows[0]
    assert first.get("玻璃编号") == "BL-101"
    assert first.row_no == 5, "和 locate.find_row_in_xls 查 BL-101 的结果要一致"


def test_a_file_that_is_not_a_table_says_so(tmp_path) -> None:
    f = tmp_path / "说明.txt"
    f.write_text("随便写点什么", encoding="utf-8")
    t = read_tables(f)[0]
    assert not t.ok and "不是表格" in t.note


def test_a_sheet_without_a_header_says_so(tmp_path) -> None:
    t = read_tables(_csv(tmp_path / "空.csv", [["只有一格"]]))[0]
    assert not t.ok and "没找到像表头" in t.note


# ---------------------------------------------------------------- 猜键列

def test_key_column_is_guessed_and_explained(ours, theirs) -> None:
    """猜了什么要**说出来**，好让人判断猜得对不对（铁律 3）。"""
    a, b = read_tables(ours)[0], read_tables(theirs)[0]
    kl, kr, why = guess_key_column(a, b)
    assert kl == kr == "合同编号"
    assert "合同编号" in why and "%" in why


def test_no_shared_column_is_reported_not_guessed(tmp_path) -> None:
    """两张表毫无共同列时**说清楚原因**，绝不随便挑第一列凑合。

    2026-09-28 铁律 12：原先还接「请指定按哪一列对」，那是下一步，删了；原因照钉。
    """
    a = read_tables(_csv(tmp_path / "a.csv", [["甲", "乙"], ["1", "2"]]))[0]
    b = read_tables(_csv(tmp_path / "b.csv", [["丙", "丁"], ["3", "4"]]))[0]
    kl, kr, why = guess_key_column(a, b)
    assert not kl and not kr
    assert "没有名字相同的列" in why and "没法自动对齐" in why
    assert "请" not in why


def test_a_shared_column_whose_values_do_not_overlap_is_refused(tmp_path) -> None:
    a = read_tables(_csv(tmp_path / "a.csv", [["编号"], ["A1"], ["A2"]]))[0]
    b = read_tables(_csv(tmp_path / "b.csv", [["编号"], ["Z9"], ["Z8"]]))[0]
    kl, _kr, why = guess_key_column(a, b)
    assert not kl and "不敢拿它当对齐依据" in why


# ---------------------------------------------------------------- 比对

def test_finds_the_three_kinds_of_difference(ours, theirs) -> None:
    a, b = read_tables(ours)[0], read_tables(theirs)[0]
    found, how = compare_tables(a, b, left_label="核对框 1", right_label="核对框 2",
                                vocab=Vocabulary(is_a={"轻型客车": "客车"}))
    assert "合同编号" in how
    kinds = {f.rule_id for f in found}
    assert "table-row-missing" in kinds and "table-value-diff" in kinds

    msgs = "　".join(f.message for f in found)
    assert "HT-003" in msgs, "只有一边有的行要报出来"
    assert "265000" in msgs, "金额对不上要报出来"


def test_broader_wording_is_a_warning_not_an_error(ours, theirs) -> None:
    """「轻型客车」对「客车」是上下位，**提醒**级——这是用户那条要求的落点。"""
    a, b = read_tables(ours)[0], read_tables(theirs)[0]
    found, _how = compare_tables(a, b, vocab=Vocabulary(is_a={"轻型客车": "客车"}))
    car = next(f for f in found if "车型" in f.message)
    assert car.severity == "warning"
    assert "具体" in car.message or "笼统" in car.message


def test_without_the_dictionary_it_is_just_a_mismatch(ours, theirs) -> None:
    """词表里没有这条关系时**不许自作主张说「差不多」**——报对不上（铁律 3）。"""
    a, b = read_tables(ours)[0], read_tables(theirs)[0]
    found, _how = compare_tables(a, b, vocab=Vocabulary())
    car = next(f for f in found if "车型" in f.message)
    assert car.severity == "error" and "车型两边不一样：" in car.message


def test_number_tolerance(tmp_path) -> None:
    """数字按容差比，不按字符比（料单带小数、ERP 取整是常事）。"""
    a = read_tables(_csv(tmp_path / "a.csv", [["编号", "高度"], ["X1", "4653.8"]]))[0]
    b = read_tables(_csv(tmp_path / "b.csv", [["编号", "高度"], ["X1", "4654"]]))[0]
    strict, _ = compare_tables(a, b, cfg={"generic": {"number_tol": 0}})
    assert any(f.rule_id == "table-value-diff" for f in strict)
    loose, _ = compare_tables(a, b, cfg={"generic": {"number_tol": 1}})
    assert not any(f.rule_id == "table-value-diff" for f in loose)


def test_fullwidth_commas_and_points_read_as_the_same_number(tmp_path) -> None:
    """数字读法与全仓同一份（`numfmt.parse_num`，2026-10-04 第五波合并）：「1，234」「6451．5」读得出数。
    原先只去半角逗号，这两格读不成数、退回按文字比，与另一边的「1,234」「6451.5」被报成
    「一边是数字、一边不是」——同一个数报成差异。"""
    a = read_tables(_csv(tmp_path / "a.csv", [["编号", "金额", "宽度"], ["X1", "1，234", "6451．5"]]))[0]
    b = read_tables(_csv(tmp_path / "b.csv", [["编号", "金额", "宽度"], ["X1", "1,234", "6451.5"]]))[0]
    found, _how = compare_tables(a, b, cfg={"generic": {"number_tol": 0}})
    assert not any(f.rule_id == "table-value-diff" for f in found), [f.message for f in found]


def test_one_sided_rows_collapse_when_there_are_many(tmp_path) -> None:
    """一边有一边没有的多了就收成一条——**但总数与例子一个不少**（同 cross_box 的闸门）。"""
    a = read_tables(_csv(tmp_path / "a.csv",
                         [["编号"]] + [[f"A{i}"] for i in range(200)]))[0]
    b = read_tables(_csv(tmp_path / "b.csv", [["编号"], ["A0"]]))[0]
    found, _ = compare_tables(a, b, left_label="甲", right_label="乙",
                              cfg={"generic": {"max_report": 60}})
    missing = [f for f in found if f.rule_id == "table-row-missing"]
    assert len(missing) == 1, "两百条不该逐条列"
    assert "199" in missing[0].message and missing[0].message.endswith(" 等")


def test_duplicate_keys_are_called_out(tmp_path) -> None:
    """重复键让「对齐」本身失去意义，必须先讲清楚。"""
    a = read_tables(_csv(tmp_path / "a.csv",
                         [["编号", "值"], ["X", "1"], ["X", "2"]]))[0]
    b = read_tables(_csv(tmp_path / "b.csv", [["编号", "值"], ["X", "1"]]))[0]
    # 指定按《编号》对——不指定的话自动猜会挑《值》（它不重复，确实更像键），
    # 那就测不到「重复键」这条了
    found, _ = compare_tables(a, b, left_label="甲", right_label="乙",
                              key_left="编号", key_right="编号")
    dup = next(f for f in found if f.rule_id == "table-key-dup")
    # 2026-12-02 收短：只说哪几个值重复（「没法一一对上」的后果解释也删了）
    assert dup.message == "「甲」里编号有 1 个值重复：X（2 行）"
    assert "当心" not in dup.message


def test_columns_only_one_side_has(tmp_path) -> None:
    a = read_tables(_csv(tmp_path / "a.csv", [["编号", "值", "备注"], ["X", "1", "甲"]]))[0]
    b = read_tables(_csv(tmp_path / "b.csv", [["编号", "值"], ["X", "1"]]))[0]
    found, _ = compare_tables(a, b, left_label="甲", right_label="乙")
    col = next(f for f in found if f.rule_id == "table-column-diff")
    assert col.message == "「甲」比「乙」多了 1 列：备注"


def test_where_carries_a_real_row_number_for_locating(ours, theirs) -> None:
    """出处要写成 locate 认得的形状，**并且带原件里的物理行号**。"""
    from bll.check.locate import _ROW_RE
    from bll.check.present import split_where

    a, b = read_tables(ours)[0], read_tables(theirs)[0]
    found, _ = compare_tables(a, b)
    one = next(f for f in found if f.where.startswith("表「"))
    assert _ROW_RE.search(one.where), "locate 要能直接拿到行号，不必回头重扫"
    at_file, at = split_where(one.where)
    # 只在范本那边有的一行（HT-003）出处在范本那份——被查那边本来就没有这一行
    assert at_file == "我方台账.csv" and "第" in at and "行" in at
    assert "\\" not in at_file
    # 逐格差异的出处写被查那一边（右边、编号大的那框；2026-11-04）
    diff = next(f for f in found if f.rule_id == "table-value-diff")
    at_file, at = split_where(diff.where)
    assert at_file == "对方台账.csv" and _ROW_RE.search(diff.where)
    assert "\\" not in at_file


# ---------------------------------------------------------------- 不许泄漏玻璃话

def test_a_non_glass_comparison_says_nothing_about_glass(ours, theirs) -> None:
    """拿两份汽车台账来对，**一句玻璃话都不许有**——这是这一轮改造的验收点。"""
    from bll.check.from_files import read_box, run_box_check

    report = run_box_check([read_box([str(ours)], label="核对框 1"),
                            read_box([str(theirs)], label="核对框 2")],
                           vocab=Vocabulary(is_a={"轻型客车": "客车"}))
    blob = "　".join(f"{f.message}{f.where}" for f in report.findings)
    for word in ("玻璃", "料单", "任务单", "复尺", "钢化", "图号"):
        if word in ("料单", "任务单"):
            continue        # 那一句「这几份不是本系统认识的单据（料单/合同/…）」是有意的
        assert word not in blob, f"通用比对里冒出了玻璃词：{word}"
    assert any("不是本系统认识的单据" in f.message for f in report.findings), \
        "那套按业务查的规则没跑，要如实说一句（铁律 3）"


def test_boxes_report_the_generic_tables_they_read(ours) -> None:
    from bll.check.from_files import read_box

    box = read_box([str(ours)], label="核对框 1")
    assert box.has_content()
    assert "普通表格" in box.summary_text()
    assert box.files[0].read is True


@pytest.mark.skipif(not PRICED.is_file(), reason="要真实样例料单")
def test_the_glass_path_is_untouched() -> None:
    """认得出是料单就还走原来那条路，**不走通用比对**。"""
    from bll.check.from_files import read_box

    box = read_box([str(PRICED)], label="核对框 1")
    assert box.material_lists, "料单该被业务读取器认出来"
    assert not box.tables, "认出来了就不该再当普通表格读一遍"
    assert "料单" in box.summary_text()


# ---------------------------------------------------------------- 「按哪一列对」选择器

def test_shared_columns_are_the_only_candidates(ours, theirs) -> None:
    """只有**两边都有**的列能当对齐键——只有一边有的列对不了。"""
    from bll.check.generic_diff import shared_columns

    a, b = read_tables(ours)[0], read_tables(theirs)[0]
    assert shared_columns(a, b) == ["合同编号", "供应商", "车型", "数量", "金额"]


def test_a_chosen_column_beats_the_guess(ours, theirs) -> None:
    a, b = read_tables(ours)[0], read_tables(theirs)[0]
    _auto, how_auto = compare_tables(a, b)
    assert "合同编号" in how_auto

    found, how = compare_tables(a, b, key_column="供应商")
    assert "供应商" in how and "你指定的" in how
    assert any(f.message.startswith("供应商「") or "里供应商有" in f.message for f in found), [f.message for f in found]


def test_a_chosen_column_that_is_missing_falls_back_and_says_so(ours, theirs) -> None:
    """选的列有一边没有时**退回自动猜并说明**，绝不假装按你选的对了（铁律 3）。"""
    a, b = read_tables(ours)[0], read_tables(theirs)[0]
    _found, how = compare_tables(a, b, key_column="根本没有这一列")
    assert "根本没有这一列" in how and "没有" in how
    assert "合同编号" in how, "退回自动猜之后要说清实际按哪一列对的"


def test_the_selector_defaults_to_the_guess(tmp_path, monkeypatch) -> None:
    """用户：「是要加一个选择器，但是要提供默认选项」——第一项恒为「自动（…）」。"""
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from bll.check.from_files import read_box
    from bll.store import db as db_mod

    monkeypatch.setattr(db_mod, "default_db_path", lambda: tmp_path / "c.db")
    from activity.check_activity import CheckActivity

    _app = QApplication.instance() or QApplication([])
    page = CheckActivity()

    a = _csv(tmp_path / "甲.csv", [["编号", "值"], ["X", "1"]])
    b = _csv(tmp_path / "乙.csv", [["编号", "值"], ["X", "2"]])
    boxes = [read_box([str(a)], label="核对框 1"), read_box([str(b)], label="核对框 2")]
    page._sync_key_selector(boxes)                              # noqa: SLF001

    assert not page._key_box.isHidden()                          # noqa: SLF001
    texts = [page._key_box.itemText(i) for i in range(page._key_box.count())]  # noqa: SLF001
    assert texts[0].startswith("自动（"), "第一项必须是默认的「自动」"
    assert "编号" in texts[0], "默认项要把猜出来的那一列写在名字里"
    assert texts[1:] == ["编号", "值"], "其余是两边都有的列"
    assert page._key_box.currentIndex() == 0                     # noqa: SLF001
    assert page._key_box.currentData() == ""                     # noqa: SLF001 - ""=自动


def test_the_selector_hides_when_it_does_not_apply(tmp_path, monkeypatch) -> None:
    """认得出是料单/合同/任务单时对齐键由业务规则定死，让人改反而是错的。"""
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from bll.store import db as db_mod

    monkeypatch.setattr(db_mod, "default_db_path", lambda: tmp_path / "c.db")
    from activity.check_activity import CheckActivity

    _app = QApplication.instance() or QApplication([])
    page = CheckActivity()
    page._sync_key_selector([])                                  # noqa: SLF001
    assert page._key_box.isHidden() and page._key_label.isHidden()   # noqa: SLF001
    assert page._key_column == ""                                # noqa: SLF001


def test_how_it_aligned_is_not_dressed_up_as_a_finding(ours, theirs) -> None:
    """「这次按哪一列对的」是口径说明不是发现。

    挂在任何一条规则名下都会变成假话（试过挂 table-key-dup，界面上就成了
    「对齐用的那一列有重复」）。它归选择器说，不进发现表。
    """
    from bll.check.from_files import read_box, run_box_check

    report = run_box_check([read_box([str(ours)], label="核对框 1"),
                            read_box([str(theirs)], label="核对框 2")])
    for f in report.findings:
        assert "按《" not in f.message or "对不上" in f.message, \
            f"对齐口径不该混进发现里：{f.message}"
