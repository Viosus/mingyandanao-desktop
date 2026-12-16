"""输入格式扩展（第 9 条「格式是最多的」那一层）+ 图纸参与核对。

2026-08-30 实测理出来的现状（与直觉相反的部分）：
- **.xlsx 本来就读得了**——xlrd 1.2.0 支持 xlsx，「.xlsx 会炸」是错的前提。
  真缺口有三个，全在边上：
  1. `detect_format` 的扩展名白名单：.xlsm 与「内容是 xlsx 的假 .xls」
     被判成 unknown，能读的文件白白只登记档案；
  2. **公式格没有缓存值时数字静默读成 None**，导入却报「已入库」——
     失真被藏起来了；
  3. 网页伪装的假 .xls（很多 ERP 的「导出 Excel」是 HTML 改名）需要一句
     人话告诉用户怎么办，而不是把内部标识甩出来。
- docx 是配置与代码打架：auto_parse.docx=true、按文件名判成料单，
  却没有任何分支处理，最后吐「已登记档案（没有解析内容）」这句没头没尾的话。
- 图纸完全不参与核对：drawing-ref 对的是任务单与料单两份**文字单据**，
  从不碰图纸文件。新规则 drawing-crossref 才真正打开图纸。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.drawings import AnyDrawing  # noqa: E402
from bll.parsers.registry import detect_format  # noqa: E402
from tests.probes_column_map import read as parse_material_list  # noqa: E402
from tests.probes_column_map import read as read_customer  # noqa: E402 - 客户料单经 column_map（2026-12-15）

openpyxl = pytest.importorskip("openpyxl")


def _make_material_xlsx(path: Path, *, formula: bool = False) -> Path:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "1-玻璃单"
    ws.append(["采购订单(玻璃)"])
    ws.append(["项目名称：测试工程"])
    ws.append(["序号", "玻璃编号", "玻璃配置", "宽度W", "高度H", "数量",
               "单件面积", "总面积", "单价"])
    ws.append(["", "", "", "宽度 W", "高度 H", "", "", "", ""])
    if formula:
        ws.append([1, "A-01", "8超白", 1000, 2000, 2, "=D5*E5/1000000", "=G5*F5", 128])
    else:
        ws.append([1, "A-01", "8超白", 1000, 2000, 2, 2.0, 4.0, 128])
    wb.save(path)
    return path


@pytest.fixture
def tmp(tmp_path):
    return tmp_path


# ---------------------------------------------------------------- 格式识别

def test_xlsm_is_recognised(tmp) -> None:
    """带宏的表按 xlsx 解析（只读单元格值，宏不执行）。"""
    p = _make_material_xlsx(tmp / "带宏.xlsm")
    assert detect_format(p) == "xlsx"


def test_fake_xls_with_zip_content_is_recognised(tmp) -> None:
    """内容其实是 xlsx 的假 .xls——解析器读得了，别判成 unknown。"""
    p = _make_material_xlsx(tmp / "假xls.xls")
    assert detect_format(p) == "xlsx"
    ml = read_customer(p, fmt="xlsx")          # 调用方交按内容判出来的格式（同导入）
    assert sum(len(s.lines) for s in ml.sheets) == 1


def test_html_fake_xls_gets_its_own_tag(tmp) -> None:
    """网页伪装的假 Excel：单独的标识，导入链路才能说出「内容其实是网页表格」这句人话。"""
    p = tmp / "网页.xls"
    p.write_text("<html><table><tr><td>1</td></tr></table></html>", encoding="utf-8")
    assert detect_format(p) == "xls_html"


def test_html_fake_message_is_human(tmp) -> None:
    """xls_html 的导入回执必须说人话，不许把内部标识甩到界面上（铁律 6）。"""
    from bll.sources.importer import import_file
    from bll.store import db

    p = tmp / "导出.xls"
    p.write_text("<html><table><tr><td>x</td></tr></table></html>", encoding="utf-8")
    conn = db.connect(str(tmp / "erpf.db"))
    try:
        res = import_file(conn, p)
    finally:
        conn.close()
    # 2026-09-28 铁律 12：只说原因（其实是网页表格、只登记了档案），不接「另存为 .xlsx 再导」
    assert "网页表格" in res.message and "xls_html" not in res.message and "另存为" not in res.message


def test_real_ole2_xls_still_detected() -> None:
    """老 BIFF 格式的判定不许被改坏（真样例回归）。"""
    sample = ROOT / "samples" / "26.8.13山东冠鲁歇甲城料单带单价.xls"
    if not sample.is_file():
        pytest.skip("样例文件不在这台机器上")
    assert detect_format(sample) == "xls"


# ---------------------------------------------------------------- 公式格失真

def test_uncached_formula_produces_a_warning(tmp) -> None:
    """公式格没缓存值 → 数字读成空。**必须提醒**，不许报「已入库」了事。"""
    p = _make_material_xlsx(tmp / "公式.xlsx", formula=True)
    ml = read_customer(p)
    ln = ml.sheets[0].lines[0]
    assert ln.piece_area_m2 is None, "前提变了：公式格居然读出值了？"
    assert ml.warnings, "数字静默丢了却一声不吭"
    # 2026-11-09 复核 sheets-11（铁律 12）：只说原因，句尾不再教人「用 Excel 或 WPS 打开…重新保存…再导一遍」
    assert ml.warnings[0] == "这份表里有 2 个公式格没有算好的值，读出来是空的（1 行的宽/高/面积因此缺失）。"
    assert "重新保存" not in ml.warnings[0] and "再导" not in ml.warnings[0]


def test_cached_values_produce_no_warning(tmp) -> None:
    """数字齐的文件不吓人。"""
    p = _make_material_xlsx(tmp / "正常.xlsx")
    ml = read_customer(p)
    assert ml.sheets[0].lines[0].piece_area_m2 == 2.0
    assert not ml.warnings


def test_rows_whose_sizes_are_all_uncached_formulas_still_warn(tmp) -> None:
    """2026-11-09 复核 sheets-8：客户料单里宽、高、面积全是没缓存值的公式（宽高引别的表）——这几行宽高面积全空，
    那条提醒照样要说（第一版按「宽高面积都空」把它们当成「表上没写尺寸的玻璃」排除，提醒整个没了）。
    2026-12-15 起客户料单经 `column_map`：宽、高整列是空的读不成料单，没读成的原因照实说是它（`Reading.told`，导入那句
    「只登记档案」、整理页料单表那一句都带着）。核对框那一读（with_unsized=True）2026-12-16 第四笔 B1 起照收编号与数量
    （宽高整列空着的表也收，组9 没填尺寸的合同截图），那条提醒照样在 `warnings` 里说。"""
    from bll.formats import column_map
    from tests.probes_column_map import answer
    from openpyxl import Workbook

    p = tmp / "全公式.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "1-玻璃单"
    src = wb.create_sheet("洞口")
    src.append([1020, 2020])
    src.append([1220, 2420])
    ws.append(["采购订单(玻璃)"])
    ws.append(["项目名称：测试工程"])
    ws.append(["序号", "玻璃编号", "玻璃配置", "宽度W", "高度H", "数量", "单件面积", "总面积", "单价"])
    ws.append(["", "", "", "宽度 W", "高度 H", "", "", "", ""])
    ws.append([1, "A-01", "8超白", "=洞口!A1-20", "=洞口!B1-20", 2, "=D5*E5/1000000", "=G5*F5", 128])
    ws.append([2, "A-02", "8超白", "=洞口!A2-20", "=洞口!B2-20", 1, "=D6*E6/1000000", "=G6*F6", 128])
    wb.save(p)
    want = "这份表里有 8 个公式格没有算好的值，读出来是空的。"
    assert column_map.read_material(p, ask=answer).told == want
    box = column_map.read_material(p, ask=answer, with_unsized=True)
    assert [(ln.glass_no, ln.width_mm, ln.qty) for s in box.ml.sheets for ln in s.lines] == [("A-01", None, 2), ("A-02", None, 1)]
    assert any(w.startswith(want.rstrip("。")) for w in box.ml.warnings), box.ml.warnings


def test_formulas_that_have_their_values_are_not_called_uncached(tmp) -> None:
    """公式格都有算好的值、宽那一格写着「1555+1955」（梯形上下两边，组4 玻璃幕墙）：宽没读成数是原件写法，不是公式没值。
    原先数的是全部公式格（有值的也数），这份表冒过「25 个公式格没有算好的值」那句假话（2026-12-15 真跑对照查出）。"""
    from openpyxl import Workbook

    from bll.xlsx_cache import fill_cached_values

    p = tmp / "幕墙.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.append(["序号", "玻璃编码", "规格配置", "成品宽度(mm)", "成品高度(mm)", "数量（片）", "面积（㎡）"])
    ws.append([1, "B-01", "超白玻璃", 2984, 2489, 1, "=D2*E2*F2/1000/1000"])
    ws.append([2, "B-03", "超白玻璃", "1555+1955", 2489, 1, "=(1555+1955)/2*E3/1000000"])
    wb.save(p)
    assert fill_cached_values(p, {"Sheet1": {"G2": 7.427176, "G3": 4.368195}}) == 2
    for kw in ({}, {"with_unsized": True}):
        ml = parse_material_list(str(p), **kw)
        assert not any("公式格" in w for w in ml.warnings), (kw, ml.warnings)


def test_size_less_rows_read_for_the_check_are_not_called_uncached_formulas(tmp) -> None:
    """核对框那一读收进来的没写宽高的行（武清员工尺寸表合计下面那几片 S 弧）表上本来就空着，不是公式没缓存值：
    工作簿里别处有公式格（合计那一格是 =SUM），也不冒那句提醒；合计下面那几行也不拿去跟合计对账。"""
    from openpyxl import Workbook

    p = tmp / "尺寸表.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "1104"
    ws.append(["配置", "编号", "弯钢半径", "宽（弧长）", "高", "数量", "面积"])
    ws.append(["8弯钢化+1.52Pvb+8弯钢化", "栏杆-01", "R4161", 1456, 1315, 1, 1.91464])
    ws.append([None, "栏杆-02", "R4353", 1456, 1315, 1, 1.91464])
    ws.append(["合计", None, None, None, None, "=SUM(F2:F3)", 3.82928])
    ws.append(["8弯钢化+1.52Pvb+8弯钢化S弧", "栏杆-05", None, None, None, 1, None])
    ws.merge_cells("A2:A3")
    wb.save(p)
    ml = parse_material_list(str(p), with_unsized=True)
    assert [ln.glass_no for s in ml.sheets for ln in s.lines] == ["栏杆-01", "栏杆-02", "栏杆-05"]
    assert ml.warnings == []


def test_format_page_note_does_not_double_the_full_stop(tmp, monkeypatch) -> None:
    """整理页读 Excel 那一句（`sheet_scan.read_sheet_table`）把解析提醒拼进去：提醒自己已经以「。」收尾，
    原先再用「。」接下一句，就成了「…缺失）。。自检…」（2026-11-09）。没读出逐片明细那一句同样拼提醒，一并去掉。"""
    from bll.parsers import sheet_scan
    from schemas.order import MaterialList

    from bll.formats import column_map

    p = _make_material_xlsx(tmp / "公式.xlsx", formula=True)
    note = sheet_scan.read_sheet_table(str(p)).note
    assert "。。" not in note, note
    assert "解析提示：这份表里有 2 个公式格没有算好的值，读出来是空的（1 行的宽/高/面积因此缺失）。自检" in note, note

    def no_rows(path, **_kw):
        return column_map.Reading(ml=MaterialList(source_file=str(path), warnings=["第一条提醒。", "第二条提醒。"]))

    monkeypatch.setattr(column_map, "read_material", no_rows)
    note = sheet_scan.read_sheet_table(str(p)).note
    assert note == "这份 Excel 里没读出逐片明细。解析时的提示：第一条提醒；第二条提醒。", note


def test_real_sample_has_no_false_warning() -> None:
    sample = ROOT / "samples" / "26.8.13山东冠鲁歇甲城料单带单价.xls"
    if not sample.is_file():
        pytest.skip("样例文件不在这台机器上")
    assert not read_customer(sample).warnings


def test_import_surfaces_the_warning(tmp) -> None:
    """导入回执要把数字读成空这件事带给用户——失真不许藏（铁律 3）。2026-10-15 起前面不再挂「注意：」标签。"""
    from bll.sources.importer import import_file
    from bll.store import db

    p = _make_material_xlsx(tmp / "公式料单.xlsx", formula=True)
    conn = db.connect(str(tmp / "erpf.db"))
    try:
        res = import_file(conn, p)
    finally:
        conn.close()
    assert res.parsed and "公式" in res.message and "注意：" not in res.message


# ---------------------------------------------------------------- docx 死胡同

def test_docx_import_explains_the_boundary(tmp) -> None:
    """docx 料单：读出文字就登记，但**明说表格结构认不出、明细没入库**（2026-09-28 铁律 12：
    不再接「请让对方给 Excel 版」那句下一步）。"""
    pytest.importorskip("docx")
    from docx import Document

    from bll.sources.importer import import_file
    from bll.store import db

    doc = Document()
    doc.add_paragraph("玻璃料单")
    doc.add_paragraph("A-01 1000x2000 共2块")
    p = tmp / "料单.docx"
    doc.save(str(p))

    conn = db.connect(str(tmp / "erpf.db"))
    try:
        res = import_file(conn, p)
    finally:
        conn.close()
    assert "表格结构" in res.message and "明细没有入库" in res.message, f"docx 没说清边界：{res.message}"
    assert res.message != f"{p.name}：已登记档案（没有解析内容）。"


# ---------------------------------------------------------------- 图纸参与核对

def _ctx(**kw):
    from bll.check.engine import CheckContext
    from schemas.order import MaterialLine, MaterialList, MaterialSheet

    ml = MaterialList(has_price=True, sheets=[MaterialSheet(sheet_name="s", lines=[
        MaterialLine(seq=1, glass_no="A-1", drawing_no="BLJG-001",
                     frame_drawing_no="FKJG-002", width_mm=1000, height_mm=2000,
                     qty=1)])])
    return CheckContext(material_lists=[ml], **kw)


def _run_rule(ctx):
    from bll.check.rules import check_drawing_crossref

    return check_drawing_crossref(ctx, {"severity": "warning"})


def test_no_drawings_is_an_info_not_silence() -> None:
    """没图纸时如实说「这半边查不了」，不是零发现装没事。"""
    findings = _run_rule(_ctx())
    assert len(findings) == 1 and findings[0].severity == "info"
    assert "没有图纸" in findings[0].message


def test_both_directions_are_checked() -> None:
    """双向：料单点名的号图里要有；图里的号料单里也要有。"""
    d = AnyDrawing(path="D:/图/加工图.dxf", fmt="dxf", readable=True,
                   drawing_nos=["BLJG-001", "BLJG-999"])
    findings = _run_rule(_ctx(drawings=[d]))
    msgs = [f.message for f in findings]
    # FKJG-002 料单点名了但图里没有；BLJG-999 图里有但料单没有
    assert any(m == "图号「FKJG-002」料单里有，图纸里没有" for m in msgs), msgs
    assert any("BLJG-999" in m and "料单里未找到" in f.actual
               for m, f in zip(msgs, findings))
    assert not any("BLJG-001" in m for m in msgs), "两边都有的号不该报"


def test_unreadable_drawing_is_reported_not_guessed() -> None:
    """读不出内容的图纸（手绘照片）如实说没参与，绝不猜图里有什么（铁律 3）。"""
    d = AnyDrawing(path="D:/图/手绘.png", fmt="image", readable=False,
                   note="手绘图只能看，读不出文字")
    findings = _run_rule(_ctx(drawings=[d]))
    assert any("没参与" in f.message and f.severity == "info" for f in findings)


def test_rule_is_registered_with_chinese_name() -> None:
    from bll.check.rules import RULE_TITLES, RULES

    assert "drawing-crossref" in RULES
    assert RULE_TITLES["drawing-crossref"] == "图纸对图号"
    # 旧规则的名字不许和新规则撞（原先还锁着规则说明表里 drawing-ref 那句「不碰图纸」，
    # 那张说明表 2026-10-04 删了）
    assert RULE_TITLES["drawing-ref"] != RULE_TITLES["drawing-crossref"]


def test_from_db_loads_drawings_with_archive_fallback(tmp) -> None:
    """从库里取图纸：判据与阶段条一致（四条 OR），原件没了回退归档副本。"""
    from bll.check.from_db import load_drawings
    from bll.store import db

    conn = db.connect(str(tmp / "erpf.db"))
    try:
        # 原件路径失效、归档副本存在
        archive = _make_material_xlsx(tmp / "档.dxf")   # 内容无所谓，存在即可
        conn.execute(
            "INSERT INTO files(src_path, archive_path, sha256, kind)"
            " VALUES(?,?,?,?)",
            ("D:/不存在了/图.dxf", str(archive), "d" * 8, "drawing_dxf"))
        # 一条导出件：kind='export'，不许被当成图纸
        conn.execute("INSERT INTO files(src_path, sha256, kind, doc_kind)"
                     " VALUES(?,?,?,?)",
                     (str(archive), "e" * 8, "export", "export"))
        conn.commit()
        drawings, unreadable = load_drawings(conn, None)
    finally:
        conn.close()
    assert len(drawings) == 1, "归档回退没生效，或导出件被当成了图纸"
