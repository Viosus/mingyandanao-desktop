"""手绘/拍照料单的确定性自检（纯 bll，零 LLM）。

用户 2026-08-28 的原话：「可否施加硬约束，写一个检查逻辑的 prompt 或者脚本，
让它自己检查错误」。这套测试就是那些硬约束的规格。

**每一条断言都构造一个「AI 会犯的错」，然后要求自检抓住它**。
最后两条反过来——诚实地记录**它挡不住什么**（把 1200 抄成 1300 这类自洽的错），
免得下一个人以为有了自检就可以不人工核对了。
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.parsers.scan_selfcheck import report_text, selfcheck  # noqa: E402
from bll.parsers.scan_table import ScanCell, ScanRow, ScanTable  # noqa: E402
from bll.store import db as db_mod  # noqa: E402


def _row(index: int, *, total: bool = False, **cells) -> ScanRow:
    row = ScanRow(index=index, is_total=total)
    for key, value in cells.items():
        row.cells[key] = ScanCell(key=key, raw=str(value))
    return row


def _table(*rows) -> ScanTable:
    return ScanTable(source_path="手绘料单.jpg", rows=list(rows))


def _good_row(index=0, **override) -> ScanRow:
    """一行算得平的数据：1000×2000 = 2㎡/片 × 3 片 = 6㎡。"""
    data = {"glass_no": f"BL-{index + 101}", "product_config": "6厚钢化",
            "width_mm": "1000", "height_mm": "2000", "qty": "3",
            "piece_area_m2": "2", "total_area_m2": "6"}
    data.update({k: str(v) for k, v in override.items()})
    return _row(index, **data)


# ---------------------------------------------------------------- 护栏本身

def test_confidence_is_never_high():
    """模型自报的置信度不可信——结构上就不给 high 这个取值。"""
    cell = ScanCell(key="width_mm", raw="1000")
    assert cell.confidence in ("low", "medium")
    assert cell.needs_review is True


def test_clean_rows_still_need_review():
    """**算得平不等于对**。自检过了的行仍然要人逐格核对。"""
    table = selfcheck(_table(_good_row()))
    assert table.problem_rows == []
    row = table.detail_rows[0]
    assert all(c.needs_review for c in row.cells.values())
    assert "逐格对着原图核对" in table.summary_text()
    assert "不能直接入库" in table.summary_text()


def test_problem_rows_are_never_selected():
    """有问题的行默认不勾选——不勾选就不入库。"""
    table = selfcheck(_table(_good_row(0, width_mm="abc")))
    row = table.detail_rows[0]
    assert row.issues
    assert row.selected is False
    row.selected = True
    row.sync_selection()
    assert row.selected is False        # 强行勾也会被打回


# ---------------------------------------------------------------- 格式

def test_non_numeric_size_is_caught():
    table = selfcheck(_table(_good_row(0, width_mm="一千")))
    assert any("不是纯数字" in t for t in table.detail_rows[0].issues)


def test_missing_size_is_caught():
    table = selfcheck(_table(_good_row(0, width_mm="")))
    assert any("没读出来" in t for t in table.detail_rows[0].issues)


def test_non_integer_qty_is_caught():
    for bad in ("2.5", "-3", "0"):
        table = selfcheck(_table(_good_row(0, qty=bad)))
        assert any("正整数" in t or "不是数字" in t
                   for t in table.detail_rows[0].issues), bad


# ---------------------------------------------------------------- 量纲

def test_centimeters_mistaken_for_millimeters():
    """手写单上「120」有时是 cm。给的提示要具体到这个怀疑，不是笼统的「超范围」。"""
    table = selfcheck(_table(_good_row(0, width_mm="12", piece_area_m2="0.024",
                                       total_area_m2="0.072")))
    issues = " ".join(table.detail_rows[0].issues)
    assert "单位可疑" in issues and "cm" in issues


def test_out_of_range_size_is_caught():
    table = selfcheck(_table(_good_row(0, width_mm="9000", piece_area_m2="18",
                                       total_area_m2="54")))
    assert any("超过常见上限" in t for t in table.detail_rows[0].issues)

    table = selfcheck(_table(_good_row(0, width_mm="50", piece_area_m2="0.1",
                                       total_area_m2="0.3")))
    assert any("小于常见下限" in t or "单位可疑" in t
               for t in table.detail_rows[0].issues)


# ---------------------------------------------------------------- 算术

def test_piece_area_mismatch_is_caught():
    """AI 把面积看串行——最常见的错之一。"""
    table = selfcheck(_table(_good_row(0, piece_area_m2="3")))   # 应当是 2
    issues = " ".join(table.detail_rows[0].issues)
    assert "单件面积对不上" in issues and "2.0000" in issues


def test_total_area_mismatch_is_caught():
    table = selfcheck(_table(_good_row(0, total_area_m2="9")))   # 应当是 6
    assert any("总面积对不上" in t for t in table.detail_rows[0].issues)


def test_total_verified_from_size_when_piece_area_absent():
    """图上没写单件面积时，用宽高×数量照样能验总面积。"""
    row = _good_row(0)
    row.cells.pop("piece_area_m2")
    row.cells["total_area_m2"] = ScanCell("total_area_m2", raw="7")
    table = selfcheck(_table(row))
    assert any("总面积对不上" in t for t in table.detail_rows[0].issues)


def test_correct_arithmetic_passes():
    table = selfcheck(_table(_good_row()))
    assert table.detail_rows[0].issues == []


# ---------------------------------------------------------------- 唯一性

def test_duplicate_glass_no_is_caught():
    """AI 抄重了一行——手绘单上编号连着写很容易看串。"""
    a = _good_row(0, glass_no="BL-101")
    b = _good_row(1, glass_no="BL-101")
    table = selfcheck(_table(a, b))
    assert any("重复" in t for t in table.detail_rows[1].issues)


def test_missing_glass_no_is_caught():
    table = selfcheck(_table(_good_row(0, glass_no="")))
    assert any("玻璃编号没读出来" in t for t in table.detail_rows[0].issues)


# ---------------------------------------------------------------- 合计对账

def test_total_row_catches_a_wrong_detail_line():
    """**最有效的一条**：手写单几乎都写总数，抄错单行立刻暴露。"""
    rows = [_good_row(i) for i in range(3)]           # 每行 6㎡，共 18
    # 第 2 行的总面积被抄成 8（且它自身算术也对不上，这里只看合计那条）
    rows[1].cells["total_area_m2"] = ScanCell("total_area_m2", raw="8")
    total = _row(3, total=True, total_area_m2="18", qty="9")

    table = selfcheck(_table(*rows, total))
    assert any("合计面积对不上" in t for t in table.issues)
    joined = " ".join(table.issues)
    assert "20.00" in joined and "18" in joined
    assert "某一行抄错了或漏了一行" in joined


def test_total_row_catches_a_dropped_line():
    """AI 漏抄了一行——合计对不上就露馅。"""
    rows = [_good_row(i) for i in range(2)]           # 只抄到 2 行 = 12㎡
    total = _row(2, total=True, total_area_m2="18")   # 原单是 3 行 18㎡
    table = selfcheck(_table(*rows, total))
    assert any("合计面积对不上" in t for t in table.issues)


def test_total_qty_mismatch_is_caught():
    rows = [_good_row(i) for i in range(3)]           # 9 片
    total = _row(3, total=True, total_area_m2="18", qty="12")
    table = selfcheck(_table(*rows, total))
    assert any("合计数量对不上" in t for t in table.issues)


def test_matching_total_passes():
    rows = [_good_row(i) for i in range(3)]
    total = _row(3, total=True, total_area_m2="18", qty="9")
    table = selfcheck(_table(*rows, total))
    assert table.issues == []


def test_unreadable_detail_blocks_reconciliation_honestly():
    """有行读不出总面积时如实说没法对账，**不拿剩下的凑一个合计**。"""
    rows = [_good_row(i) for i in range(3)]
    rows[1].cells["total_area_m2"] = ScanCell("total_area_m2", raw="")
    total = _row(3, total=True, total_area_m2="18")
    table = selfcheck(_table(*rows, total))
    assert any("没法跟合计对账" in t for t in table.issues)
    assert not any("合计面积对不上" in t for t in table.issues)


# ---------------------------------------------------------------- 枚举与库内

def test_odd_thickness_is_flagged():
    table = selfcheck(_table(_good_row(0, product_config="7厚钢化")))
    assert any("不在常见档位" in t for t in table.detail_rows[0].issues)


def test_unknown_config_is_flagged_against_db(tmp_path):
    """库里查无此名 = 高度可疑（那个编造的公司名就是这么露馅的）。"""
    conn = db_mod.connect(str(tmp_path / "t.db"))
    conn.execute("INSERT INTO material_lists(id, project_name) VALUES(1,'x')")
    conn.execute(
        "INSERT INTO material_lines(material_list_id, glass_no, product_config)"
        " VALUES(1, 'BL-1', '6超白（双银Low-E）+12Ar+6超白（单银Low-E）+12Ar+6钢化双中空玻璃')")
    conn.commit()

    # 库里有的配置（换个写法）→ 不报
    known = _good_row(0, product_config="6mm超白双银Low-E钢化+12Ar（结）+"
                                        "6mm超白Low-E钢化+12Ar（结）+6mm超白钢化")
    table = selfcheck(_table(known), conn=conn)
    assert not any("库里没见过" in t for t in table.detail_rows[0].issues)

    # 库里没有的 → 报可疑，但措辞是「没见过」不是「错了」
    unknown = _good_row(0, product_config="19厚彩虹色魔法玻璃")
    table = selfcheck(_table(unknown), conn=conn)
    issues = " ".join(table.detail_rows[0].issues)
    assert "库里没见过" in issues
    assert "可能是新配置" in issues       # 不武断
    conn.close()


def test_empty_db_skips_the_comparison(tmp_path):
    conn = db_mod.connect(str(tmp_path / "empty.db"))
    table = selfcheck(_table(_good_row()), conn=conn)
    assert not any("库里没见过" in t for t in table.detail_rows[0].issues)
    conn.close()


# ---------------------------------------------------------------- 报告

def test_report_points_at_the_suspicious_rows():
    """产出不是「全部待核」，而是把注意力引到可疑的行上。"""
    rows = [_good_row(i) for i in range(3)]
    rows[2].cells["width_mm"] = ScanCell("width_mm", raw="abc")
    table = selfcheck(_table(*rows))

    text = report_text(table)
    assert "识别出 3 行" in text and "1 行自检没过" in text
    assert "BL-103" in text and "不是纯数字" in text
    assert "None" not in text and "{" not in text


def test_empty_table_says_so():
    table = selfcheck(_table())
    assert "没有从这张图里读出任何料单行" in table.summary_text()


# ---------------------------------------------------------------- 挡不住什么

def test_self_consistent_transcription_error_is_NOT_caught():
    """**诚实记录局限**：把 1200 抄成 1300 且面积也跟着改，自检抓不住。

    这一行算得平、量纲对、编号唯一——所有硬约束都过。只有合计对账能间接暴露它
    （见下一条），以及逐格人工核对。写这条测试是为了防止下一个人以为
    「有自检就可以不人工核对了」。
    """
    # 原单是 1200×2000，AI 抄成 1300×2000 并且面积也一致地算成了 2.6
    table = selfcheck(_table(_good_row(
        0, width_mm="1300", piece_area_m2="2.6", total_area_m2="7.8")))
    assert table.detail_rows[0].issues == [], "这种错自检确实抓不住——这是已知局限"


def test_but_the_total_row_does_catch_it():
    """合计对账是抓上面那种错的唯一自动手段——所以它最关键。"""
    rows = [_good_row(i) for i in range(3)]
    rows[0].cells["width_mm"] = ScanCell("width_mm", raw="1300")
    rows[0].cells["piece_area_m2"] = ScanCell("piece_area_m2", raw="2.6")
    rows[0].cells["total_area_m2"] = ScanCell("total_area_m2", raw="7.8")
    total = _row(3, total=True, total_area_m2="18")   # 原单合计

    table = selfcheck(_table(*rows, total))
    assert any("合计面积对不上" in t for t in table.issues)
