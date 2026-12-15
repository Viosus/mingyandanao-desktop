"""对账单（2026-09-17 用户：「还需要一个转化成对账单的功能，就像转化成合同或者订单一样」）。

原版四份在 `samples/对账单.xlsx`，列位只有两种；用户拍板**按列位分两个选项**、
**照搬原版那条最小计费面积的公式**。这份用例盯的是这几件容易悄悄错掉的事：

- 最低计费面积是钱的口径，算错了整单的钱就错；
- 缺尺寸 / 缺单价的行**绝不能按 0 算**（空格子在 Excel 里就是 0，照写公式会给出
  一个看着很像真的假面积）；
- 结语那句话里全是钱，**一个字都不问模型**；没有定金就不印「已付定金 0 元」；
- 模板里不许留着原版那几单的真实客户名与金额。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from tests.every_row import every_row

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("openpyxl")

#: 这些用例是照原版那家厂（锦绣前程）的对账单写的：本厂资料一律用那一份——最低计费面积 0.5 ㎡
#: 2026-09-28 起不再写死在代码里，按公司下发（bll/company.py 与 conftest 的 `jx_company`）
pytestmark = pytest.mark.usefixtures("jx_company")


def _data(**over) -> dict:
    """一份「从文件里读出来的」对账单数据：一片小玻璃（不足 0.5 ㎡）+ 两片大的 + 运费。"""
    data = {
        "customer": "天津保建节能玻璃有限公司",
        "supplier": "锦绣前程玻璃有限责任公司",
        "contract_no": "JX20260917001",
        "items": [
            {"product_config": "8mm超白", "glass_no": "W3-4F-X18",
             "height_mm": 400, "width_mm": 300, "qty": 2, "unit_price": 80},
            {"product_config": "10mm超白钢化", "glass_no": "BL-01",
             "height_mm": 2640, "width_mm": 2970, "qty": 1, "unit_price": 90},
        ],
        "contract_extras": [{"name": "运费", "amount": 60000}],
        "deposit": 20000,
    }
    data.update(over)
    return data


def _cells(path: Path) -> dict:
    from openpyxl import load_workbook

    wb = load_workbook(str(path))
    try:
        ws = wb.active
        return {ws.cell(r, c).coordinate: ws.cell(r, c).value
                for r in range(1, ws.max_row + 1) for c in range(1, ws.max_column + 1)
                if ws.cell(r, c).value not in (None, "")}
    finally:
        wb.close()


# ---------------------------------------------------------------- 钱的口径

def test_a_small_piece_is_billed_at_the_minimum_area() -> None:
    """**不足 0.5 ㎡ 的按 0.5 ㎡ 计**——原版四份里三份的公式就是这么写的，
    用户 2026-09-17 拍板照搬。这一格错了，整单的钱就错。"""
    from bll.exports_statement_xls import piece_area

    assert piece_area(400, 300, 2) == 1.0        # 实算 0.24 ㎡/片 → 按 0.5 × 2 片
    assert piece_area(2640, 2970, 1) == pytest.approx(7.8408, abs=1e-4)
    assert piece_area(1000, 1000, 3) == pytest.approx(3.0)


def test_the_minimum_area_is_the_factorys_own_rule(monkeypatch, tmp_path) -> None:
    """最低计费面积是**那家厂自己的计费规矩**（2026-09-28 用户：软件不只给一家厂用）：
    没配就按 高 × 宽 × 数量；别家配 0.3 就按 0.3——公式与合计都跟着它走，说明里也照实说。"""
    from bll import company, exports
    from bll.exports_statement_xls import piece_area, render_statement_sheet

    monkeypatch.setattr(exports, "export_root", lambda: tmp_path)
    monkeypatch.setattr(company, "load_company_config", lambda: {"name": "某某玻璃科技有限公司"})
    assert piece_area(400, 300, 2) == pytest.approx(0.24)       # 没配：按实际
    path, _missing, note = render_statement_sheet(_data(), {}, out_path=tmp_path / "plain.xlsx")
    cells = _cells(path)
    formulas = [v for v in cells.values() if isinstance(v, str) and v.startswith("=") and "1000000" in v]
    assert formulas and not any("IF(" in f for f in formulas)
    assert "本厂资料没配最低计费面积" in note
    assert any("某某玻璃科技有限公司" in str(v) for v in cells.values())   # 供方就是本厂
    assert not any("锦绣前程" in str(v) for v in cells.values()), "原件上读出来的供方不该盖过本厂资料"

    monkeypatch.setattr(company, "load_company_config",
                        lambda: {"name": "某某玻璃科技有限公司", "statement": {"min_area_m2": 0.3}})
    assert piece_area(400, 300, 2) == pytest.approx(0.6)        # 0.12 ㎡/片 → 按 0.3 × 2
    path, _missing, note = render_statement_sheet(_data(), {}, out_path=tmp_path / "min03.xlsx")
    formulas = [v for v in _cells(path).values() if isinstance(v, str) and "IF(" in v]
    assert formulas and all("<0.3," in f and "0.3*" in f for f in formulas)
    assert "不足 0.3 ㎡ 的按 0.3 ㎡ 计" in note


def test_a_row_missing_a_size_gives_no_area_at_all() -> None:
    """缺一样就不给数——**绝不当 0**。Excel 里空格子参与乘法就是 0，
    照原样写公式会算出「0.5 × 数量」这么一个看着很像真的假面积（铁律 3）。"""
    from bll.exports_statement_xls import piece_area

    assert piece_area(400, None, 2) is None
    assert piece_area(None, 300, 2) is None
    assert piece_area(400, 300, None) is None
    assert piece_area("四百", 300, 2) is None


def test_totals_go_blank_when_any_row_is_short() -> None:
    """有一行缺东西，合计一个都不给（同明细小计那条：「有一行缺就整列留空」）。"""
    from bll import exports_piece_sheet as sheet
    from bll.exports_statement_xls import statement_totals

    ok = statement_totals(sheet.build_body_rows(_data()))
    assert ok["complete"] and ok["amount"] == pytest.approx(1.0 * 80 + 7.8408 * 90 + 60000, abs=0.01)

    data = _data()
    data["items"][1].pop("unit_price")
    short = statement_totals(sheet.build_body_rows(data))
    assert short["complete"] is False
    assert short["amount"] is None and short["area"] is None and short["qty"] is None


def test_the_closing_sentence_never_invents_a_deposit() -> None:
    """结语那句话按「有没有定金」拼。**没有定金就不印「已付定金 0 元」**，
    合计算不出就整句不印（那一行空着，绝不编一句）。"""
    from bll.exports_statement_xls import summary_text

    assert summary_text(986911.72, 200000, 786911.72) == (
        "本次对账单玻璃款共计986911.72元。已付定金200000元，还需支付货款786911.72元。")
    assert summary_text(17377.21, None, None) == "本次对账单玻璃款共计17377.21元。"
    assert summary_text(None, 200000, None) == ""


def test_a_zero_deposit_means_no_deposit_was_paid(tmp_path) -> None:
    """**0 不是「有一笔 0 元的定金」，是「没交过定金」**。

    2026-09-17 真 qwen 跑金昌达那份合同看到的：原文预付定金写着 0.00，结语于是印出
    「已付定金0元，还需支付货款93395.15元」——四份原版里没有定金的那两份是整句不提的。
    """
    from bll.exports_statement_xls import render_statement_sheet

    out, missing, _note = render_statement_sheet(_data(deposit=0), {},
                                                 out_path=tmp_path / "零定金.xlsx")
    said = "".join(str(v) for v in _cells(out).values())
    assert "已付定金" not in said
    assert "本次对账单玻璃款共计" in said
    assert any("已付定金写的是 0" in m for m in missing), missing
    # 别再补一句「原文没写」——两句话摆在一起自相矛盾（真跑看到的）
    assert not any("原文没写" in m for m in missing), missing


def test_money_reads_like_the_real_statements() -> None:
    """钱写成人看的样子：整数不拖小数，带角分的留两位（原版就是 200000 与 17377.21）。"""
    from bll.exports_statement_xls import yuan

    assert yuan(200000) == "200000"
    assert yuan(17377.21) == "17377.21"
    assert yuan(8059.3) == "8059.30"
    assert yuan(None) == ""


# ---------------------------------------------------------------- 出得来、长得对

@every_row("key,func,ncols", [
    ("statement", "render_statement_sheet", 8),
    ("statement_plain", "render_statement_plain_sheet", 7),
])
def test_both_layouts_render_with_the_original_formulas(tmp_path, key, func, ncols) -> None:
    """两种版式都出得来，而且表体里写的是**原版那条公式**不是算好的数。"""
    import bll.exports_statement_xls as mod

    out, missing, note = getattr(mod, func)(_data(), {}, out_path=tmp_path / f"{key}.xlsx")
    assert out.is_file(), note
    cells = _cells(out)
    formulas = [v for v in cells.values() if isinstance(v, str) and v.startswith("=IF(")]
    assert len(formulas) == 2, f"两行明细应当各有一条面积公式，实际 {formulas}"
    assert "<0.5" in formulas[0] and "0.5*" in formulas[0]
    assert any(isinstance(v, str) and v.startswith("=SUM(") for v in cells.values()), \
        "合计行要用 SUM，和原版一样"
    assert any(isinstance(v, str) and v.startswith("本次对账单玻璃款共计") for v in cells.values())
    assert "已付定金20000元" in "".join(str(v) for v in cells.values())
    assert not missing, missing


def test_the_column_headings_are_the_real_ones(tmp_path) -> None:
    """表头逐字取自原版——走样的表头出来的单据就和厂里真开的对不上。"""
    from bll.formats.excel_layouts import load_layout

    assert load_layout("statement").columns == [
        "序号", "编号", "高度H（mm）", "宽度W（mm）", "数量（片）", "面积(㎡)",
        "单价（元/㎡）", "金额（元）"]
    assert load_layout("statement_plain").columns == [
        "编号", "高度H（mm）", "宽度W（mm）", "数量/片", "面积/㎡", "单价元/㎡", "金额/元"]


def test_no_phantom_remark_column_is_fed_to_the_model() -> None:
    """对账单**没有备注栏**（金额就是最后一列）。

    `locate` 把不存在的那一栏记成 `ncols + 1`，只判真假就会去读一个表外的格子、
    读出空串再退回兜底名，凭空多出一列叫「remark」的**英文**列喂给模型，
    模型于是真的去给对账单逐行填备注（2026-09-17 实跑看到过）。
    """
    from bll.formats.excel_layouts import load_layout

    for key in ("statement", "statement_plain"):
        lay = load_layout(key)
        assert lay.ok and "remark" not in lay.roles, f"{key} 多出了一列 remark"
        assert len(lay.columns) == len(lay.roles)


def test_a_row_without_a_price_leaves_the_money_cell_empty(tmp_path) -> None:
    """缺单价的那一行：面积照算（尺寸是真的），**金额那格空着**，并如实报一句。"""
    data = _data()
    data["items"][1].pop("unit_price")
    from bll.exports_statement_xls import render_statement_sheet

    out, missing, _note = render_statement_sheet(data, {}, out_path=tmp_path / "缺价.xlsx")
    cells = _cells(out)
    assert any("缺尺寸或缺单价" in m for m in missing), missing
    assert any("合计与结语" in m for m in missing), missing
    assert not any(isinstance(v, str) and v.startswith("=SUM(") for v in cells.values()), \
        "有行没价的时候合计不许给——SUM 会把缺的那行当没有，悄悄少算一笔"
    assert not any(isinstance(v, str) and v.startswith("本次对账单") for v in cells.values())


def test_it_says_so_when_its_own_total_differs_from_the_paper(tmp_path) -> None:
    """按最低计费面积算出来的合计**本来就会**和原文写的不一样。

    差额是预期内的，但不说一句，人就会以为哪边抄错了——所以如实说，并写清两个数。
    """
    from bll.exports_statement_xls import render_statement_sheet

    out, missing, _note = render_statement_sheet(_data(total_amount=1.0), {},
                                                 out_path=tmp_path / "对不上.xlsx")
    assert out.is_file()
    assert any("合计与原文写的不一样" in m for m in missing), missing


# ---------------------------------------------------------------- 模板本身

def test_the_templates_carry_none_of_the_original_customers_money(tmp_path) -> None:
    """原版每一格都带着上一单的真实数据（客户名、对账日期、单价、合计、已付定金 200000）。

    留着任何一格，出来的对账单上印的就是别人家的钱（同 2026-09-14 合同模板那条）。
    """
    from bll.exports_contract import find_template

    dirty = ("天津保建", "成都海兴", "成都千业", "北京江河", "2025.12.23",
             "17377", "986911", "200000", "8059", "376920")
    for name in ("对账单.xlsx", "对账单（不带序号）.xlsx"):
        path = find_template(name)
        assert path is not None, f"模板不在：{name}"
        said = "".join(str(v) for v in _cells(path).values())
        for word in dirty:
            assert word not in said, f"{name} 里还留着原版的「{word}」"


def test_the_summary_line_is_never_asked_of_the_model() -> None:
    """结语那一句里全是钱——**一个字都不能问模型**（铁律 2），由模块拼。"""
    from bll.formats.excel_layouts import load_layout, template_blanks

    keys = {b.key for b in template_blanks(load_layout("statement"))}
    assert "summary" not in keys
    assert {"customer", "supplier", "statement_date"} <= keys


def test_statements_do_not_get_the_pickup_warning() -> None:
    """对账单上根本没有提货方式那两个打勾的格子。

    照合同那样无条件报一句「两个框都空着——签之前手工勾一个」，
    就是对着一份没有那两个框的单据说瞎话（铁律 6）。
    """
    from bll.formats.excel_layouts import load_layout, template_has

    assert template_has(load_layout("contract"), "pickup_ship") is True
    for key in ("statement", "statement_plain"):
        assert template_has(load_layout(key), "pickup_ship") is False


# ---------------------------------------------------------------- 接线

def test_the_guard_for_the_other_three_templates_still_bites() -> None:
    """`block=False` 只给对账单开。合同 / 订单 / 明细**真要有地方放加工要求**，
    那一栏没了要当场说，不能默默印一份没有加工要求的合同。"""
    from openpyxl import Workbook

    from bll.exports_piece_sheet import locate

    wb = Workbook()
    ws = wb.active
    for c, text in enumerate(["编号", "高度", "宽度", "数量", "面积", "单价", "金额"], start=1):
        ws.cell(row=1, column=c).value = text
    ws.cell(row=2, column=1).value = "产品名称："
    ws.cell(row=4, column=1).value = "合计"
    with pytest.raises(ValueError, match="放不下加工要求"):
        locate(ws, what="合同")
    got = locate(ws, what="对账单", block=False)
    assert got.block_col == got.ncols + 1
    assert got.table_last_col == got.ncols


def test_a_stale_config_still_gets_the_new_layouts() -> None:
    """厂里机器上的 `config/formats.yaml` 是装机那天铺的，覆盖安装原样保留。

    照「配置里有就整份按配置」写下去，新加的对账单在那些机器上一条都不会出现，
    **而且一句话都不说**——和缺省严重度、`model.thinking` 是同一个坑的第三次。
    """
    import bll.formats.excel_layouts as mod

    old = {"excel_layouts": [{"key": "order", "title": "订单", "template": "订单.xlsx"}]}
    real = mod._declared                                    # noqa: SLF001
    import bll.config as cfg

    keep = cfg.load_formats_config
    cfg.load_formats_config = lambda: old
    try:
        keys = [d["key"] for d in real()]
    finally:
        cfg.load_formats_config = keep
    assert keys[0] == "order", "配置里写了的仍然排在前面、名字听它的"
    assert "statement" in keys and "statement_plain" in keys


def test_the_format_page_offers_the_statement_only_for_excel() -> None:
    """对账单的模板本身就是 Excel，只出得了 Excel。

    在「转 PDF / 转 Word」下面摆出来是骗人；判据**只此一份**
    （`any_export.DOC_LAYOUTS`），三处各写一份的下场是加一种单据时修了一处、
    另外两处还错着。
    """
    from bll.formats.any_export import DOC_LAYOUTS

    assert {"contract", "order", "statement", "statement_plain"} <= set(DOC_LAYOUTS)
    assert "detail" not in DOC_LAYOUTS, "订货明细没有独立文书，走通用摆表那条"
