"""2026-10-16 比对组三组（员工开的合同 vs 明言大脑转出的合同）查出来、写死在程序里的那几处。

用户：「虽然我说是改善ai规矩，但是有些优化应该是要写死的，你看着办。」规则那一半改在锦绣前程公司库里；
这里锁程序那一半（全是合成样本，真实客户单据不进 git）：

1. xls 交给模型的文字里日期格是序号（`46322`）——委外单的「订单交期」模型没法认，交货时间空着；
   显示格式里写死的「单价:」也丢了（`table_read._xls_text`）。
2. 程序读逐片表：「片数」不认、「小计」「总计」当成两片玻璃、「产品名称 | 配置」两格分开时把「产品名称」四个字
   当配置、单价写在小计行读不到（`piece_table`）。
3. 提货方式那道闸门不认「运送至」「出厂价」，模型照规则填的勾被清掉（`form_check.DELIVERY_WORDS`）。
4. 「此单价含税…」一律排在最后；「成品质量符合国标。」这种每份都有的话由模型记不记得（`ai_form._apply_wording`，
   本厂资料 `contract_wording.before_price`）。
5. 程序规则补的那一行是「磨边：精磨四边；」、插在开头；人工合同写「精磨四边。」、按工序先后排（`program.insert_line`）。
6. Excel 料单由程序读逐片时配置名只许补「mm」「化」，规则 8 那几种改写全被拒（`sheet_facts._config_safe`）。
"""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

openpyxl = pytest.importorskip("openpyxl")


# ---------------------------------------------------------------- 1. xls 的日期与显示格式里的字

def _dated_book(path: Path) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["生产单号", 26100989, "订单交期", dt.datetime(2026, 10, 27), "交货地点", "送某地"])
    ws.append(["打单时刻", dt.datetime(2026, 10, 13, 8, 30)])
    ws["D1"].number_format = "yyyy/mm/dd"
    wb.save(path)
    return path


def test_date_cells_reach_the_model_as_dates_not_serial_numbers(tmp_path) -> None:
    from bll.check.table_read import read_grids

    path = _dated_book(tmp_path / "委外单.xlsx")
    for fmt in ("xlsx", "xls"):          # xls 那条走 xlrd（`_xls_text`），xlsx 那条走 openpyxl
        (_name, grid, _r, _c), = read_grids(path, fmt=fmt)
        assert grid[0][3] == "2026/10/27", (fmt, grid[0])
        assert "46322" not in " ".join(grid[0])
        assert grid[1][1] == "2026/10/13 08:30", (fmt, grid[1])
        assert grid[0][1] == "26100989"


def _cell(fmt: str, value=1175.0):
    book = SimpleNamespace(xf_list=[SimpleNamespace(format_key=7)],
                           format_map={7: SimpleNamespace(format_str=fmt)})
    return book, SimpleNamespace(ctype=2, value=value, xf_index=0)


@pytest.mark.parametrize("fmt,label", [
    ("[$单价:-0804]0.00;[$单价:-0804]\\-0.00", "单价:"),
    ('"单价："0.00', "单价："),
    ("[$¥-804]#,##0.00", ""),          # 货币符号不是说明字
    ("General", ""),
    ("0.00", ""),
])
def test_the_label_written_into_a_number_format_is_read(fmt, label) -> None:
    from bll.check.table_read import xls_format_label

    book, cell = _cell(fmt)
    assert xls_format_label(book, cell) == label


def test_a_book_without_formatting_info_has_no_labels() -> None:
    from bll.check.table_read import xls_format_label

    assert xls_format_label(SimpleNamespace(xf_list=[], format_map={}), SimpleNamespace(xf_index=3)) == ""
    assert xls_format_label(None, SimpleNamespace(xf_index=0)) == ""


# ---------------------------------------------------------------- 2. 委外单的逐片表

def _outsourcing_sheet(path: Path) -> Path:
    """新华强那种委外订货单的样子（数字是编的）：表头「片数」、产品名称与配置分两格、小计 / 总计行不跟表头对齐。"""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["委外订货单"])
    ws.append(["委外单位:", "某某玻璃有限公司", "委外单号:", "W0000-0001"])
    ws.append(["分架编号", "序号", "宽度", "高度", "片数", "面积", "半径", "标识", "摘要"])
    ws.append(["工艺规范", "说明=外订"])
    ws.append(["产品名称", "15mm超白(半钢)/3.04PVB/15mm超白(半钢)"])
    ws.append(["1000.001.1", 3, 3000, 2000, 2, 12])
    ws.append(["小计", 2, 12, 1000, 12000, 900, 12900])
    ws.append(["总计", 2, 12, 12000, 900, 12900])
    wb.save(path)
    return path


def test_outsourcing_sheet_reads_one_piece_with_its_quantity_and_config(tmp_path) -> None:
    from bll.parsers.xls_material import parse_material_list

    ml = parse_material_list(str(_outsourcing_sheet(tmp_path / "委外单.xlsx")))
    lines = [line for sheet in ml.sheets for line in sheet.lines]
    assert len(lines) == 1, [vars(x) for x in lines]          # 小计 / 总计不是玻璃
    line = lines[0]
    assert line.glass_no == "1000.001.1"
    assert (line.width_mm, line.height_mm, line.qty) == (3000.0, 2000.0, 2)
    assert line.product_config == "15mm超白(半钢)/3.04PVB/15mm超白(半钢)"


class _FakeSheet:
    """xlrd 的工作表只要这几样：ncols、cell(r, c)、book（带格式信息）。"""

    def __init__(self, cells: list[tuple[int, object, str]]):
        fmts = [f for _ctype, _value, f in cells]
        self.book = SimpleNamespace(
            xf_list=[SimpleNamespace(format_key=i) for i in range(len(fmts))],
            format_map={i: SimpleNamespace(format_str=f) for i, f in enumerate(fmts)})
        self._cells = [SimpleNamespace(ctype=ctype, value=value, xf_index=i)
                       for i, (ctype, value, _f) in enumerate(cells)]
        self.ncols = len(cells)

    def cell(self, _r: int, c: int):
        return self._cells[c]


def _subtotal_sheet() -> _FakeSheet:
    return _FakeSheet([(1, "小计", "General"), (2, 1.0, "#"), (2, 15.737931, "0.00"),
                       (2, 1175.0, "[$单价:-0804]0.00;[$单价:-0804]\\-0.00"),
                       (2, 18492.0689, "[$金额:-0804]0.00;[$金额:-0804]\\-0.00"),
                       (2, 900.0, "[$附费:-0804]0.00;[$附费:-0804]\\-0.00")])


def test_the_unit_price_written_on_the_subtotal_row_goes_to_its_group() -> None:
    from bll.parsers.piece_table import PieceRow, PieceTable, _read_subtotal_row

    one = [PieceRow(product_config="x", glass_no="a", width_mm=7029, height_mm=2239, qty=1)]
    _read_subtotal_row(_subtotal_sheet(), 0, one)
    assert one[0].unit_price == 1175.0
    assert one[0].amount == 18492.0689, "一行的组，小计的金额就是这一行的"
    assert PieceTable(rows=one).has_price, "单价写在小计行也算带价"

    two = [PieceRow(product_config="x", glass_no=g, width_mm=1, height_mm=1, qty=1) for g in ("a", "b")]
    _read_subtotal_row(_subtotal_sheet(), 0, two)
    assert [r.unit_price for r in two] == [1175.0, 1175.0]
    assert [r.amount for r in two] == [None, None], "几行的组，小计金额是合起来的，不分给哪一行"

    priced = [PieceRow(product_config="x", glass_no="a", width_mm=1, height_mm=1, qty=1, unit_price=99.0)]
    _read_subtotal_row(_subtotal_sheet(), 0, priced)
    assert priced[0].unit_price == 99.0, "行上写着的单价不改"


# ---------------------------------------------------------------- 3. 提货方式那道闸门

@pytest.mark.parametrize("source,mode,kept", [
    ("19mm超白钢化，180/平方米，含税含运送至天津", "代办运输", True),
    ("15超白钢化彩釉370元一平方含税出厂价，低温釉方式做", "自提", True),
    ("木箱包装，工厂装柜", "自提", True),
    ("交货地点 够一车送货", "代办运输", True),
    ("19mm超白钢化，精磨边", "代办运输", False),          # 一个提货词都没有：照旧不采信
])
def test_delivery_words_the_rule_teaches_are_accepted_by_the_gate(source, mode, kept) -> None:
    from bll.formats import form_check

    obj = {"delivery_mode": mode}
    rep = form_check.VerifyReport()
    form_check._check_delivery(obj, source, rep)  # noqa: SLF001
    assert (obj["delivery_mode"] == mode) is kept


def test_the_gate_words_and_the_shipped_rule_name_the_same_terms() -> None:
    """闸门认的词与随程序发的必守规则教模型认的词是同一份：规则里写了、闸门不认，模型照规则填的就被清掉。"""
    from bll.formats.form_check import DELIVERY_WORDS

    text = (ROOT / "config" / "prompt_knowledge_rules.md").read_text(encoding="utf-8")
    section = text.split("## fmt-delivery-mode", 1)[1].split("\n## ", 1)[0]
    for word in ("出厂价", "工厂装柜", "运送至", "送至", "送到", "含运费"):
        assert word in section, word
        assert any(w in word for w in DELIVERY_WORDS), word


# ---------------------------------------------------------------- 4. 价格那一句的位置与每份都有的那几句

@pytest.fixture
def wording(monkeypatch):
    from bll.formats import ai_form

    conf = {"price_note": "此单价含税", "before_price": ["成品质量符合国标。"],
            "tail": ["发货前付清余款", "如需代办运输运费另计。"],
            "drop_when_ship": ["如需代办运输运费另计。"]}
    monkeypatch.setattr(ai_form, "_wording", lambda: {**ai_form._WORDING_DEFAULTS, **conf})  # noqa: SLF001
    return ai_form


def test_the_price_line_stays_where_the_model_put_it(wording) -> None:
    text = "项目名称：某项目\n精磨四边。\n钢化：不打任何钢化标；\n此单价含运费。\n裸片，自提。"
    got = wording._apply_wording(text, "甲方自提").splitlines()  # noqa: SLF001
    assert got == ["项目名称：某项目", "精磨四边。", "钢化：不打任何钢化标；", "成品质量符合国标。",
                   "此单价含税含运费。", "裸片，自提。", "发货前付清余款", "如需代办运输运费另计。"]


def test_fixed_lines_are_printed_once_even_when_the_model_wrote_them(wording) -> None:
    text = "精磨四边。\n质量要求：成品质量符合国标\n珍珠棉+木箱，送至某地。"
    got = wording._apply_wording(text, "乙方送货").splitlines()  # noqa: SLF001
    assert got.count("成品质量符合国标。") == 1
    assert not any(line.startswith("质量要求") for line in got)
    assert got[-1] == "发货前付清余款" and "如需代办运输运费另计。" not in got, "代办运输：去掉「运费另计」"
    assert "珍珠棉+木箱，送至某地。" in got
    assert got.index("成品质量符合国标。") == got.index("此单价含税。") - 1


def test_without_a_price_line_from_the_model_it_goes_last_as_before(wording) -> None:
    got = wording._apply_wording("精磨四边。", "").splitlines()  # noqa: SLF001
    assert got == ["精磨四边。", "成品质量符合国标。", "此单价含税。", "发货前付清余款", "如需代办运输运费另计。"]


def test_before_price_is_a_wording_key_and_provisioning_checks_it() -> None:
    from bll import company
    from bll.auth.company_provision import _wording_problem

    assert "before_price" in company.WORDING_KEYS
    assert _wording_problem({"before_price": ["成品质量符合国标。"]}) == ""
    assert "before_price" in _wording_problem({"before_price": "成品质量符合国标。"})


# ---------------------------------------------------------------- 5. 程序规则补的那一行

def test_bare_writes_the_whole_line_and_old_style_stays_the_default() -> None:
    """「整行照写」是另加的参数（`bare`）：1.0.0 及以前的程序不认它、照旧写「磨边：精磨四边；」——不拿写法里的句号当开关，
    不然公司库里改一个写法，没升级的电脑就印出「磨边：精磨四边。；」。"""
    from bll.rules import program

    assert program.line_text("磨边", "精磨四边", bare=True) == "精磨四边。"
    assert program.line_text("磨边", "精磨四边。", bare=True) == "精磨四边。"
    assert program.line_text("钢化", "打CCC标+代码") == "钢化：打CCC标+代码；"
    assert program.line_text("磨边", "精磨四边。") == "磨边：精磨四边；", "句号不再印成「。；」"
    params = {"name": "磨边", "detect": ["磨"], "mode": "fill", "value": "精磨四边", "when": "always", "bare": True}
    assert not program.validate("when_missing", params)
    assert program.validate("when_missing", dict(params, bare="是"))
    title, body = program.render("when_missing", params)
    assert "「精磨四边。」" in body and "磨边：" not in body
    assert program.summary("when_missing", params).endswith("整行照写")
    got = program.apply([("rule:27", "when_missing", params)], "项目名称：某项目", "原文没提", [], "contract")
    assert got.requirements.splitlines() == ["项目名称：某项目", "精磨四边。"]
    asked = program.apply([("rule:28", "when_missing", dict(params, mode="ask_prefilled"))], "", "", [], "contract")
    assert asked.asks[0].bare is True


def test_an_answer_in_the_confirm_window_keeps_the_bare_line() -> None:
    from bll.formats.ai_form import PROGRAM_ASK, apply_answers

    values, data, _said = apply_answers({}, {"requirements": "项目名称：某项目", "program_bare": ["磨边"]},
                                        {PROGRAM_ASK + "磨边": "精磨四边", PROGRAM_ASK + "钢化": "打CCC标+代码"})
    assert data["requirements"].splitlines() == ["项目名称：某项目", "精磨四边。", "钢化：打CCC标+代码；"]


def test_inserted_lines_follow_the_process_order() -> None:
    from bll.rules import program

    req = "项目名称：某项目\n彩釉：低温边部彩釉见图纸；\n成品质量符合国标。"
    req = program.insert_line(req, "磨边", "精磨四边", bare=True)
    req = program.insert_line(req, "钢化", "打CCC标+代码")
    assert req.splitlines() == ["项目名称：某项目", "精磨四边。", "钢化：打CCC标+代码；",
                                "彩釉：低温边部彩釉见图纸；", "成品质量符合国标。"]
    # 没有排在它前面的工序：照旧接在开头那几行后面
    assert program.insert_line("钢化：打客户自带标；", "磨边", "精磨四边", bare=True).splitlines()[0] == "精磨四边。"
    # 编号的照旧接在编号末尾
    assert program.insert_line("1、钢化：正弯；\n2、中空：黑铝；", "磨边", "精磨四边").splitlines()[-1] == "3、磨边：精磨四边；"


# ---------------------------------------------------------------- 6. 程序读的逐片：配置名照规则改写的护栏

CTX = "委外说明：15厘/3.04透明PVB/15厘双超白双半钢"


@pytest.mark.parametrize("src,dst,ok", [
    ("15mm超白(半钢)/3.04PVB/15mm超白(半钢)", "15mm超白半钢化+3.04PVB(透明)+15mm超白半钢化", True),
    ("15mm超白(平钢.贴膜)/3.04PVB/15mm超白(平钢.贴膜)", "15mm超白钢化+3.04PVB(透明)+15mm超白钢化", True),
    ("(8C半钢弯钢+3.04PVB(透明)+8QDE11-58(T)半钢弯钢)+16A黑色铝条(结)",
     # 膜系号不写进产品名称、只给了号没说几银的写「Low-E」（2026-11-14 用户拍板写死，`sheet_facts._strip_name_extras`）
     "8mm超白弯半钢化+3.04PVB(透明)+8mm超白Low-E弯半钢化(T)+16A黑铝(结)", True),
    ("15超白钢+18Ar暖边(结)+15超白钢", "15mm超白钢化+18Ar暖边(结)+15mm超白钢化", True),
    ("15mm超白(半钢)/3.04PVB/15mm超白(半钢)", "15mm超白弯半钢化+3.04PVB(透明)+15mm超白弯半钢化", False),  # 添了弯
    ("15mm超白(半钢)/3.04PVB/15mm超白(半钢)", "15mm超白钢化+3.04PVB(透明)+15mm超白钢化", False),      # 半钢成了全钢
    ("15mm超白(半钢)/3.04PVB/15mm超白(半钢)", "12mm超白半钢化+3.04PVB(透明)+15mm超白半钢化", False),  # 改了厚度
    ("15mm超白(半钢)/3.04PVB/15mm超白(半钢)", "15mm超白半钢化+15mm超白半钢化", False),                # 丢了一层
    ("15mm超白(半钢)/3.04PVB/15mm超白(半钢)", "15mm白玻半钢化+3.04PVB(透明)+15mm超白半钢化", False),  # 超白成了白玻
    ("15mm超白(半钢)/3.04PVB/15mm超白(半钢)", "15mm超白半钢化+3.04SGP(透明)+15mm超白半钢化", False),  # PVB 成了 SGP
    ("12超白双银LOW-E钢化", "12mm超白钢化", False),                                                 # 丢了镀膜
])
def test_config_rewrites_are_kept_only_when_the_glass_stays_the_same(src, dst, ok) -> None:
    from bll.formats import sheet_facts

    rows = [{"product_config": src}]
    n, rejected = sheet_facts.apply_config_names(rows, [{"原文": src, "写成": dst}], cfg={}, context=CTX)
    assert (rows[0]["product_config"] == dst) is ok, rejected
    assert (n == 1) is ok
    if not ok:
        # 2026-10-23 起不采用模型那一份时印的是程序写好的那一份（补 mm 这些），不再照原文一个字不动
        assert rejected and "没采用，照原件写成" in rejected[0]
        want, _added = sheet_facts.source_marks(sheet_facts.canonical_config(src, CTX)[0], CTX)
        assert rows[0]["product_config"] == want


def test_an_invented_colour_is_taken_off_the_rewrite() -> None:
    """凭空添了颜色：2026-10-24 起只去掉那个颜色、别的照收（原先整条改写不采用，印出来的是同一份）。"""
    from bll.formats import sheet_facts

    rows = [{"product_config": "6钢"}]
    n, said = sheet_facts.apply_config_names(rows, [{"原文": "6钢", "写成": "6mm超白钢化"}], cfg={}, context=CTX)
    assert rows[0]["product_config"] == "6mm钢化" and any("原件没写的颜色「超白」去掉了" in x for x in said), said


@pytest.mark.parametrize("src,dst,kept", [
    ("6超白钢", "6mm超白钢化（钢化）", "6mm超白钢化"),                                                    # 括号里添了字：那一截去掉，别的照收
    ("15mm超白(半钢)/3.04PVB/15mm超白(半钢)", "15mm超白半钢化+3.04PVB(灰色)+15mm超白半钢化",
     "15mm超白半钢化+3.04PVB(透明)+15mm超白半钢化"),    # 原件没写「灰色」那一截去掉；委外说明写了「透明PVB」，(透明) 由程序补（2026-10-19 组6）
])
def test_a_paren_the_original_does_not_support_is_dropped_and_the_rest_is_kept(src, dst, kept) -> None:
    """2026-10-19 比对组组5：括号里原件没有的字（「（透明）」）原先整条改写都不收、照原文印——只去掉那一截，别的照收。"""
    from bll.formats import sheet_facts

    rows = [{"product_config": src}]
    n, rejected = sheet_facts.apply_config_names(rows, [{"原文": src, "写成": dst}], cfg={}, context=CTX)
    assert rows[0]["product_config"] == kept and n == 1
    assert rejected and "去掉了" in rejected[0] and "照原文印" not in rejected[0]


# ---------------------------------------------------------------- 7. 第二轮真跑之后补的几道程序闸

def test_the_customer_is_never_the_factory_itself(monkeypatch) -> None:
    """两份委外单一起转，模型把抬头「委外单位：本厂」当成了需方。只认整个名字相同：带本厂字号的兄弟公司不清。"""
    from bll import company
    from bll.formats import form_check

    monkeypatch.setattr(company, "value_of", lambda name, prof=None: "某某玻璃有限责任公司" if name == "name" else "")
    obj = {"customer": "某某玻璃 有限责任公司"}
    rep = form_check.VerifyReport()
    form_check._check_not_self(obj, rep)  # noqa: SLF001
    assert obj["customer"] is None and rep.cleared == 1 and "本厂自己" in rep.flags[0]
    sister = {"customer": "青岛某某玻璃有限责任公司"}
    form_check._check_not_self(sister, form_check.VerifyReport())  # noqa: SLF001
    assert sister["customer"] == "青岛某某玻璃有限责任公司"
    # 整份扫描件直接交给模型（没有原文）也查
    whole = {"customer": "某某玻璃有限责任公司", "items": []}
    form_check.verify(whole, "", layout_key="contract")
    assert whole["customer"] is None


def test_a_line_that_is_just_the_product_name_leaves_the_requirements() -> None:
    from bll.formats.ai_form import _drop_product_lines

    items = [{"product_config": "19mm超白钢化"}]
    got = _drop_product_lines("19mm超白钢化\n精磨四边。\n钢化：19mm超白钢化；\n此单价含税。", items)
    assert got.splitlines() == ["精磨四边。", "此单价含税。"]
    assert _drop_product_lines("精磨四边。", []) == "精磨四边。"
    assert _drop_product_lines("19mm超白钢化；精磨四边。", items) == "精磨四边。", "分号前那一截是产品名称：拿掉那一截"
    assert _drop_product_lines("信义原片；精磨四边。", items) == "信义原片；精磨四边。"


@pytest.mark.parametrize("source,said", [
    ("15超白钢化彩釉370元一平方含税出厂价", "此单价含税。"),          # 出厂价不含运费：模型写的「含运费」不并
    ("19mm超白钢化，180/平方米，含税含运送至天津", "此单价含税含运费。"),
    ("", "此单价含税含运费。"),                                        # 没有原文（整份扫描件）：查不了，照模型写的并
])
def test_what_the_price_includes_must_be_written_in_the_original(wording, source, said) -> None:
    got = wording._apply_wording("精磨四边。\n此单价含运费。\n裸片，自提。", "", source=source)  # noqa: SLF001
    assert said in got.splitlines()


def test_clearing_a_non_project_name_also_drops_its_line_in_the_requirements() -> None:
    from bll.formats.rule_review import Breach, merge_fix

    original = {"project_name": "某品牌", "requirements": "项目名称：某品牌\n精磨四边。\n成品质量符合国标。"}
    fixed = {"project_name": None, "requirements": "精磨四边。\n成品质量符合国标。\n此单价含税。"}   # 改法里还添了原件没有的句子
    breaches = [Breach(rule="需方和项目名称怎么认", field="project_name"),
                Breach(rule="加工要求", field="requirements")]
    out, changed, refused = merge_fix(original, fixed, breaches, source_text="单号（某品牌）精磨长边")
    assert out["project_name"] is None
    assert out["requirements"].splitlines() == ["精磨四边。", "成品质量符合国标。"]
    assert any("项目名称" in c for c in changed) and any(r.startswith("requirements") for r in refused)
    # 项目名称没被清：一行都不动
    kept, _c, _r = merge_fix(original, {"project_name": "某品牌"}, breaches[:1], source_text="某品牌")
    assert kept["requirements"] == original["requirements"]


def test_contract_pdf_rows_with_a_glass_number_and_money_with_a_yuan_sign_are_read() -> None:
    """厂里合同另存的 PDF：编号格写了字的明细行原先一行都读不出（只认整行恰好六个数），「¥7,000.00」读不出。"""
    from bll.parsers import pdf_contract
    from schemas.order import Contract

    def line(top, *texts):
        return [{"text": t, "top": top, "x0": 10.0 + 60 * i} for i, t in enumerate(texts)]

    words = (line(100, "编号", "高度H（mm）", "宽度W（mm）", "数量/片", "面积/㎡", "单价", "金额/元")
             + line(120, "产品名称：15mm超白钢化")
             + line(140, "FX-39", "3334", "2447", "1", "8.1583", "370.00", "3018.57")
             + line(160, "126101000900010", "2239", "7029", "1", "15.7379", "1,175.00", "18,492.07")
             + line(180, "3130", "1415", "2", "8.8579", "165", "1461.55")
             + line(200, "合", "计", "4", "32.7541", "22972.19")
             + line(220, "付款方式", "预付定金:￥7,000.00", "提（送）货前应结算货款：", "￥15,972.19"))
    contract = Contract(source_file="x.pdf")
    rows, _top = pdf_contract._read_body(words, contract)  # noqa: SLF001
    assert [(r.glass_no, r.height_mm, r.width_mm, r.qty, r.unit_price, r.amount) for r in rows] == [
        ("FX-39", 3334.0, 2447.0, 1, 370.0, 3018.57),
        ("126101000900010", 2239.0, 7029.0, 1, 1175.0, 18492.07),
        ("", 3130.0, 1415.0, 2, 165.0, 1461.55)]
    assert rows[0].product_config == "15mm超白钢化"
    assert (contract.deposit, contract.balance_due) == (7000.0, 15972.19)
    assert pdf_contract._to_num("¥7,000.00") == 7000.0 and pdf_contract._to_num("FX-39") is None  # noqa: SLF001


def test_contract_diff_says_plainly_when_a_pdf_is_not_a_readable_contract(tmp_path) -> None:
    from reportlab.pdfgen import canvas

    from bll.rules import contract_diff

    path = tmp_path / "随便一页.pdf"
    c = canvas.Canvas(str(path))
    c.drawString(72, 720, "hello")
    c.save()
    doc = contract_diff.read_contract(path)
    assert not doc.ok and "对照不了" in doc.notes[0] and "意外" not in doc.notes[0]


def test_bullets_do_not_make_a_requirement_line_different() -> None:
    from bll.rules.contract_diff import line_key

    assert line_key("·精磨四边。") == line_key("精磨四边。")


def test_glued_lines_split_and_filler_bits_go() -> None:
    from bll.formats.ai_form import _tidy_requirements

    got = _tidy_requirements("精磨四边。；成品质量符合国标。；裸片，送至某地。\n原片品牌未提供；精磨四边。\n膜系：无\n钢化：打客户自带标；")
    assert got.splitlines() == ["精磨四边。", "成品质量符合国标。", "裸片，送至某地。", "精磨四边。", "钢化：打客户自带标；"]
    kept = "中空：黑铝，黑色结构胶，充氩气；\n此单价含税含自爆。\n某某原片；精磨四边。"
    assert _tidy_requirements(kept) == kept, "正常的行一个字不动"
    assert _tidy_requirements("") == ""
