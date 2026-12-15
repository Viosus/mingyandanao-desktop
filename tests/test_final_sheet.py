# -*- coding: utf-8 -*-
"""订货明细「原始表 → 最终表」（2026-10-21，`bll/formats/final_sheet.py`）。

用户原话：「明细功能里面如果在输入的excel文件里面检测到名为“原始表”的sheet，则将明细整理完后放进名为“最终表”的sheet
（新开或用现成的sheet），然后将此文件作为输出，详情见订货明细组1。」

锁住的：
- 认法只在 `detect`（只看表名，不读整份）；名字进配置、代码层同缺省；
- 「最终表」永远不当原文交给模型（里面已经整理好的那一份就是答案）；人在文件框里勾的别的表照读；
- 「最终表」有表头就照它的列、表头那一行一字不动、下面原有的内容清掉再写；没有这张表就新开、列用订货明细版式的；
- 纯数字写成数、前导零的编号照旧是文字、模型给的等号开头的字不当公式；
- 原件一个字节不动，产物是一份新工作簿（xls 先转 xlsx），登记成转换产物；
- 整理页：订货明细 + 带原始表的工作簿走这一条，哪怕手上有读出来的料单表；「转换规则」小窗照订货明细带规则；
- 真样本（比对组，不在仓库里就跳过）：xls 转出来「原始表」还在、「最终表」原来那 79 行清掉、只交原始表的字。
模型全是假的。
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from tests.probes_pages import wait_workers  # noqa: E402
from tests.every_row import every_row

_app = QApplication.instance() or QApplication([])

ROOT = Path(__file__).resolve().parents[1]
_SAMPLE_XLS = ROOT / "docs" / "比对组" / "订货明细组1" / "原始表转最终表真实案例.xls"
_FINAL_ONLY = "只在最终表里的答案ZZ9"
_RAW_ONLY = "原始表里的箱号A77"
_HEAD = ["项目名称", "箱号", "标签", "宽度", "高度", "片数", "要求"]


def _book(path: Path, *, final: bool = True, final_rows: int = 3) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    raw = wb.active
    raw.title = "原始表"
    raw.append(["生产加工单"])
    raw.append(["箱号", "序号", "产品规格", "标签", "片数"])
    raw.append([_RAW_ONLY, "0001", "1713*1163", "BL-W1-C01", 16])
    if final:
        ws = wb.create_sheet("最终表")
        ws.append(_HEAD)
        for c in range(1, len(_HEAD) + 1):
            ws.cell(row=1, column=c).font = Font(bold=True, color="FFFF0000")
        for i in range(final_rows):
            ws.append([_FINAL_ONLY, f"old{i}", "x", 1, 2, 3, "旧的"])
    wb.save(path)
    return path


def _sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@pytest.fixture
def fake_model(monkeypatch):
    from bll.formats import ai_convert

    seen: dict = {"prompts": []}

    def fake(prompt, **_kw):
        seen["prompts"].append(prompt)
        cols = seen.get("cols") or _HEAD
        row = {"项目名称": "某工程", "箱号": "2608110998", "标签": "BL-W1-C01", "宽度": "1713",
               "高度": "1163", "片数": "16", "要求": "=不当公式", "序号": "0001"}
        return {"headers": list(cols), "rows": [[row.get(c, "") for c in cols]]}, ""

    monkeypatch.setattr(ai_convert, "_ask_text", fake)
    return seen


# ---------------------------------------------------------------- 认法

def test_detect_only_looks_at_sheet_names(tmp_path, monkeypatch) -> None:
    from bll.formats import final_sheet

    yes = _book(tmp_path / "有原始表.xlsx")
    plan = final_sheet.detect(yes)
    assert plan is not None and plan.raw == "原始表" and plan.final == "最终表"
    assert final_sheet.detect(_book(tmp_path / "没有最终表.xlsx", final=False)).final == ""
    from openpyxl import Workbook

    wb = Workbook()
    wb.active.title = "Sheet1"
    wb.save(tmp_path / "普通.xlsx")
    assert final_sheet.detect(tmp_path / "普通.xlsx") is None
    assert final_sheet.detect_single([yes, yes]) is None, "几份一起的不走这一条"
    monkeypatch.setattr(final_sheet, "settings", lambda: {"raw_sheet": "底表", "final_sheet": "成表"})
    assert final_sheet.detect(yes) is None, "名字照配置认"


def test_the_names_come_from_config_with_a_code_default() -> None:
    from bll.formats import final_sheet

    assert final_sheet.DEFAULTS == {"raw_sheet": "原始表", "final_sheet": "最终表"}
    text = (ROOT / "config" / "formats.example.yaml").read_text(encoding="utf-8")
    assert "detail_workbook:" in text and "raw_sheet: 原始表" in text and "final_sheet: 最终表" in text


def test_guess_roles_only_for_pricing() -> None:
    from bll.formats.final_sheet import guess_roles

    assert guess_roles(["项目名称", "宽度", "高度", "片数", "单价", "金额", "宽高"]) == \
        ["", "width", "height", "qty", "unit_price", "amount", ""]


# ---------------------------------------------------------------- 出文件

def test_existing_final_sheet_keeps_its_header_and_gets_new_rows(tmp_path, fake_model) -> None:
    from openpyxl import load_workbook

    from bll.formats.any_export import export_content_as

    src = _book(tmp_path / "客户单.xlsx")
    before = _sha(src)
    path, said = export_content_as(str(src), fmt="xlsx", layout_key="detail")
    assert path and Path(path).name.startswith("客户单_最终表_"), said
    assert "写进「最终表」" in said and "1 行" in said
    assert _sha(src) == before, "原件一个字节不动"
    prompt = fake_model["prompts"][0]
    assert _RAW_ONLY in prompt and _FINAL_ONLY not in prompt, "最终表永远不当原文交给模型"
    assert "「项目名称」、「箱号」、「标签」、「宽度」、「高度」、「片数」、「要求」" in prompt
    wb = load_workbook(path)
    assert wb.sheetnames == ["原始表", "最终表", "整理说明"], "有提醒（假模型给的箱号原文里没有）才开说明页"
    notes = [r[0].value for r in wb["整理说明"].iter_rows()]
    assert notes[0].startswith("来源：客户单.xlsx") and any("2608110998" in str(n) for n in notes)
    assert "2608110998" not in said, "提醒不上提示条"
    ws = wb["最终表"]
    assert [c.value for c in ws[1]] == _HEAD and ws.cell(row=1, column=1).font.bold
    assert [c.value for c in ws[2]] == ["某工程", 2608110998, "BL-W1-C01", 1713, 1163, 16, "=不当公式"]
    assert ws.cell(row=2, column=7).data_type == "s", "等号开头的字不当公式"
    assert all(ws.cell(row=r, column=c).value is None for r in (3, 4) for c in range(1, 8)), "旧的几行清掉了"
    assert wb["原始表"].cell(row=3, column=1).value == _RAW_ONLY
    # 版式（2026-10-25）：表头的字与它自己的加粗、红字留着，没有边框的格按模板补上字体 / 边框；数据行按列名取模板样式
    head = ws.cell(row=1, column=1)
    assert head.font.bold and head.font.color.rgb.endswith("FF0000") and head.font.name == "宋体" and _thin_all_round(head)
    for c in range(1, 8):
        body = ws.cell(row=2, column=c)
        assert body.font.name == "宋体" and body.font.size == 10 and _thin_all_round(body) and body.alignment.wrap_text
    assert ws.cell(row=2, column=2).number_format == "0", "箱号那一列照模板「0」"
    assert ws.column_dimensions["G"].width > 40, "「要求」那一列的宽照模板补（这张表没设过列宽）"


#: 随包版式 `templates/最终表.xlsx` 的 13 列（员工那张最终表的列，`tools/make_final_sheet_template.py` 生成）
_DESIGN_HEAD = ["项目名称", "销售订单号", "产品名称", "订单编号：", "箱号", "序号", "标签", "宽度", "高度", "片数",
                "图号", "分组", "要求"]


def _thin_all_round(cell) -> bool:
    return all(getattr(cell.border, side).style == "thin" for side in ("left", "right", "top", "bottom"))


def test_without_a_final_sheet_a_new_one_follows_the_shipped_design(tmp_path, fake_model) -> None:
    """2026-10-25 用户：「读是读出来了，也整理了，但是表的设计完全没有延用。你去看订单明细组1，固定产出文件的设计」——
    新开 / 空着的最终表从此照 `templates/最终表.xlsx`：13 列、宋体 10、细边框、居中换行、列宽行高，不再是 9 列加粗表头。"""
    from openpyxl import load_workbook
    from openpyxl.utils import get_column_letter

    from bll.formats.final_sheet import design, export_detail_workbook

    fake_model["cols"] = _DESIGN_HEAD
    src = _book(tmp_path / "只有原始表.xlsx", final=False)
    path, said = export_detail_workbook(str(src))
    assert path, said
    assert "新开的「最终表」" in said and "13 列" in said
    ws = load_workbook(path)["最终表"]
    assert [c.value for c in ws[1]] == _DESIGN_HEAD
    look = design()
    assert look is not None and look.headers == _DESIGN_HEAD
    for c in range(1, 14):
        head, body = ws.cell(row=1, column=c), ws.cell(row=2, column=c)
        assert head.font.name == "宋体" and head.font.size == 10 and _thin_all_round(head) and head.alignment.wrap_text
        assert body.font.name == "宋体" and body.font.size == 10 and _thin_all_round(body) and body.alignment.wrap_text
        assert ws.column_dimensions[get_column_letter(c)].width == pytest.approx(look.widths[c - 1])
    assert ws.cell(row=1, column=4).font.bold and ws.cell(row=2, column=4).font.bold, "「订单编号：」整列加粗"
    assert not ws.cell(row=1, column=1).font.bold
    row = {_DESIGN_HEAD[i]: ws.cell(row=2, column=i + 1) for i in range(13)}
    assert row["序号"].value == "0001" and row["序号"].number_format == "@", "前导零的编号照旧是文字"
    assert row["箱号"].value == 2608110998 and row["箱号"].number_format == "0"
    assert row["片数"].value == 16 and row["片数"].number_format == "0"
    assert ws.row_dimensions[1].height == pytest.approx(look.head_height)
    assert ws.row_dimensions[2].height == pytest.approx(look.row_height)


def test_without_the_template_a_new_sheet_falls_back_to_the_detail_columns(tmp_path, fake_model, monkeypatch) -> None:
    from openpyxl import load_workbook

    from bll.formats import final_sheet
    from bll.formats.excel_layouts import load_layout

    monkeypatch.setattr(final_sheet, "template_path", lambda: None)
    cols = load_layout("detail").columns
    fake_model["cols"] = cols
    src = _book(tmp_path / "只有原始表.xlsx", final=False)
    path, said = final_sheet.export_detail_workbook(str(src))
    assert path, said
    ws = load_workbook(path)["最终表"]
    assert [c.value for c in ws[1]] == cols and ws.cell(row=1, column=1).font.bold
    assert ws.cell(row=2, column=cols.index("序号") + 1).value == "0001"


def test_the_shipped_design_names_only_generic_columns() -> None:
    """模板里只有列名与样式：没有厂名、单号、客户（随包的东西只写每家厂都适用的）；第二行是空着的样式行。"""
    from openpyxl import load_workbook

    from bll.formats.final_sheet import FINAL_TEMPLATE, design

    p = ROOT / "templates" / FINAL_TEMPLATE
    assert p.is_file()
    ws = load_workbook(p).worksheets[0]
    assert ws.max_row == 2 and [c.value for c in ws[1]] == _DESIGN_HEAD
    assert all(c.value is None for c in ws[2])
    look = design()
    assert look is not None and len(look.body) == 13 and look.widths[2] > look.widths[0], "产品名称那一列比项目名称宽"
    assert look.index_of("订单编号") == 3 and look.index_of("订单编号：") == 3 and look.index_of("单价") == -1


def test_without_a_final_sheet_every_row_must_carry_what_tells_it_apart(tmp_path, fake_model) -> None:
    """2026-10-25 用户把订货明细组1 的最终表清空再转：9 列的订货明细版式里没有箱号，一箱一行的原始表在模型眼里成了
    一行行一模一样的字，qwen3.8-flash（换 max 也一样）在里面打转，百炼把生成中止。版式那段（`excel_layouts.prompt_block`）
    现在写明：几行只靠箱号 / 单号才分得开的，这些号写进最后一列、几行不许一模一样——真跑改前两次都被中止，改后 79 行整整齐齐。"""
    from bll.formats.excel_layouts import load_layout
    from bll.formats.final_sheet import export_detail_workbook

    fake_model["cols"] = load_layout("detail").columns
    src = _book(tmp_path / "只有原始表.xlsx", final=False)
    path, said = export_detail_workbook(str(src))
    assert path, said
    prompt = fake_model["prompts"][-1]
    assert "几行不许写成一模一样" in prompt and "箱号" in prompt


def test_ticked_sheets_are_read_but_the_final_sheet_never(tmp_path, fake_model) -> None:
    from openpyxl import load_workbook

    from bll.formats import sheet_pick
    from bll.formats.any_export import export_content_as

    src = _book(tmp_path / "三张.xlsx")
    wb = load_workbook(src)
    wb.create_sheet("补充").append(["补充表里的字Q5"])
    wb.save(src)
    export_content_as(str(src), fmt="xlsx", layout_key="detail")
    assert "补充表里的字Q5" not in fake_model["prompts"][-1], "没勾过 = 只读原始表"
    with sheet_pick.only({str(src): ["原始表", "最终表"]}):
        export_content_as(str(src), fmt="xlsx", layout_key="detail")
    prompt = fake_model["prompts"][-1]
    assert _RAW_ONLY in prompt and _FINAL_ONLY not in prompt and "补充表里的字Q5" not in prompt
    with sheet_pick.only({str(src): ["最终表"]}):
        path, said = export_content_as(str(src), fmt="xlsx", layout_key="detail")
    assert not path and "没有可读的" in said


def test_the_product_is_registered_as_a_conversion(tmp_path, fake_model) -> None:
    from bll.formats.final_sheet import export_detail_workbook
    from bll.store import db

    conn = db.connect(tmp_path / "reg.db")
    try:
        path, _said = export_detail_workbook(str(_book(tmp_path / "登记.xlsx")), conn=conn)
        row = conn.execute("SELECT doc_kind FROM files WHERE src_path = ?", (path,)).fetchone()
    finally:
        conn.close()
    assert row is not None and row["doc_kind"] == "converted"


def test_pdf_or_word_targets_do_not_take_this_route(tmp_path, fake_model, monkeypatch) -> None:
    from bll.formats import final_sheet
    from bll.formats.any_export import export_content_as

    called: list = []
    monkeypatch.setattr(final_sheet, "export_detail_workbook", lambda *a, **k: called.append(1) or ("", ""))
    export_content_as(str(_book(tmp_path / "p.xlsx")), fmt="pdf", layout_key="detail")
    assert called == []


@pytest.mark.skipif(not _SAMPLE_XLS.is_file(), reason="比对组样本不在仓库里")
def test_the_real_sample_converts_and_only_the_raw_sheet_goes_to_the_model(fake_model) -> None:
    """2026-12-08 起这份南玻生产加工单由程序照最终表的列名直接摆（规则 64 写死，`final_sheet.program_rows`）：
    不交给模型；逐格与员工那张最终表一样（`test_rules_hardcode_1208` 逐格比）。写了临时信息的照旧交给模型。"""
    from openpyxl import load_workbook

    from bll.formats.final_sheet import export_detail_workbook

    fake_model["cols"] = ["项目名称", "销售订单号", "产品名称", "订单编号：", "箱号", "序号", "标签", "宽度", "高度",
                          "片数", "图号", "分组", "要求"]
    before = _sha(_SAMPLE_XLS)
    path, said = export_detail_workbook(str(_SAMPLE_XLS))
    assert path, said
    assert _sha(_SAMPLE_XLS) == before
    assert fake_model["prompts"] == [], "认得出的生产加工单不交给模型"
    wb = load_workbook(path)
    assert wb.sheetnames == ["原始表", "最终表"]
    ws = wb["最终表"]
    assert [c.value for c in ws[1]][:3] == ["项目名称", "销售订单号", "产品名称"]
    assert ws.cell(row=3, column=1).value is None, "项目名称只写在每张加工单的第一行"
    assert ws.cell(row=2, column=13).value == "层一R：2239；弓高：162.6、图号：JG-W1-BL-C01"

    # 写了临时信息：照旧交给模型（临时信息说的改动程序照不了）
    path, said = export_detail_workbook(str(_SAMPLE_XLS), notes="第 3 箱不要了")
    assert path, said
    prompt = fake_model["prompts"][0]
    assert "MB260811162" in prompt and len(prompt) < 60000, "合并格里的重复清掉之后整张原始表放得下"
    assert "层一R：2239；弓高：162.6、图号" not in prompt, "最终表里那一列「要求」的写法没交给模型"
    assert wb["原始表"].max_row >= 200


# ---------------------------------------------------------------- 整理页

@pytest.fixture
def page(monkeypatch, tmp_path):
    from bll.store import db as db_mod

    db_path = str(tmp_path / "final.db")
    db_mod.connect(db_path).close()
    real_connect = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real_connect(db_path))
    from activity.format_activity import FormatActivity

    p = FormatActivity()
    p._exec_dialogs = False        # noqa: SLF001
    p.refresh()
    p.show()
    yield p
    wait_workers(p)
    p.close()
    p.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_the_page_routes_detail_with_a_raw_sheet_to_the_workbook(page, tmp_path, fake_model) -> None:
    from bll.formats.excel_layouts import load_layout

    if not load_layout("detail").ok:
        pytest.skip("订货明细版式模板不在")
    src = _book(tmp_path / "页面.xlsx")
    page.open_path(str(src))
    assert page.choose_target("xlsx", "detail") == ""
    _title, ctx, said = page._rules_scope()                           # noqa: SLF001
    assert ctx is not None and ctx.layout == "detail" and not said
    page._on_confirm()                                                # noqa: SLF001
    wait_workers(page, 30000)
    for _ in range(5):
        _app.processEvents()
    assert "写进「最终表」" in page._hint.text(), page._hint.text()  # noqa: SLF001


# ---------------------------------------------------------------- 复核修的（2026-10-21）

def test_a_clean_run_adds_no_notes_sheet(tmp_path, fake_model, monkeypatch) -> None:
    from openpyxl import load_workbook

    from bll.formats import ai_convert
    from bll.formats.any_export import export_content_as

    def fake(prompt, **_kw):
        fake_model["prompts"].append(prompt)
        row = {"箱号": _RAW_ONLY, "标签": "BL-W1-C01", "片数": "16"}
        return {"headers": list(_HEAD), "rows": [[row.get(c, "") for c in _HEAD]]}, ""

    monkeypatch.setattr(ai_convert, "_ask_text", fake)
    path, said = export_content_as(str(_book(tmp_path / "干净.xlsx")), fmt="xlsx", layout_key="detail")
    assert path, said
    assert load_workbook(path).sheetnames == ["原始表", "最终表"]


def test_the_header_is_found_under_a_title_and_over_a_sub_header(tmp_path) -> None:
    """表头上面有一行标题、「尺寸」横着盖在宽高上面、下面还有带数的旧数据：表头是第 2～3 行、列名取子表头。"""
    from openpyxl import Workbook

    from bll.formats.final_sheet import _final_headers

    wb = Workbook()
    ws = wb.active
    ws.title = "最终表"
    ws["A1"] = "某某工程订货明细"
    ws.merge_cells("A1:D1")
    ws["A2"], ws["B2"], ws["D2"] = "编号", "尺寸", "片数"
    ws.merge_cells("B2:C2")
    ws.merge_cells("A2:A3")
    ws.merge_cells("D2:D3")
    ws["B3"], ws["C3"] = "宽", "高"
    ws.append(["BL-1", 1713, 1163, 16])
    ws.append(["BL-2", 900, 600, 4])
    path = tmp_path / "表头.xlsx"
    wb.save(path)
    last, cols, names = _final_headers(path, "最终表")
    assert (last, cols, names) == (3, [1, 2, 3, 4], ["编号", "宽", "高", "片数"])


def test_merged_cells_under_the_header_are_split_before_writing(tmp_path) -> None:
    from openpyxl import Workbook, load_workbook

    from bll.formats.final_sheet import Plan, _fill_final

    wb = Workbook()
    ws = wb.active
    ws.title = "最终表"
    ws.append(["项目名称", "标签", "片数"])
    ws.append(["旧工程", "A", 1])
    ws.append(["", "B", 2])
    ws.merge_cells("A2:A3")
    src = tmp_path / "合并.xlsx"
    wb.save(src)
    plan = Plan(path=str(src), names=["最终表"], raw="", final="最终表", headers=["项目名称", "标签", "片数"],
                head_row=1, head_cols=[1, 2, 3])
    out = tmp_path / "出.xlsx"
    n = _fill_final(src, out, plan, plan.headers, [["新工程", "X1", "3"], ["新工程", "X2", "4"]])
    assert n == 2
    got = load_workbook(out)["最终表"]
    assert [[c.value for c in r] for r in got.iter_rows(min_row=2, max_row=3)] == [["新工程", "X1", 3], ["新工程", "X2", 4]]
    assert not got.merged_cells.ranges, "表头以下的合并区拆开了，第二行的项目名称写得进去"


@every_row("text, value", [
    ("1,2", "1,2"), ("1,234", 1234), ("1,234.5", 1234.5), ("0001", "0001"), ("3.50", 3.5),
    ("12345678901234567890", "12345678901234567890"), ("-7", -7), ("1713*1163", "1713*1163"),
])
def test_only_clean_numbers_become_numbers(text, value) -> None:
    from bll.formats.final_sheet import _cell_value

    got = _cell_value(text)
    assert got == value and type(got) is type(value)
