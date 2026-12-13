"""已制合同什么格式、什么模板都读（2026-12-12）。

用户：「已制合同的读取读不了 word 文档，我怀疑压缩包等等也不能读。以及确认一下是否任何模板的合同都能读取，而不是只能读几种。」
读法：`bll/rules/contract_diff.read_contract`（零模型：Excel、Word、RTF、网页表格改名的假 Excel、CSV、有文字层的 PDF、压缩包；
别家的模板按表头认，`_pieces_from_any_table` 借 `bll/quote/grid_items.read_table`）；录进 ERP 那一层
`bll/erp_api/from_contract.read_final`（图片、只贴着图的 Word 走扫描件那条路；压缩包里几份读得出交给人挑）。
样本都是用例里现造的，不用客户的真文件。
"""

from __future__ import annotations

import copy
import io
import zipfile
from pathlib import Path

import pytest

#: Word 大合同的几行（高 宽 块数 单价），同 `test_big_contract._ROWS` 的前四行
_BIG_ROWS = [(1600, 9000, 13, 230), (1605, 5720, 8, 175), (1511, 3570, 4, 175), (1635, 9000, 7, 230)]


# ---------------------------------------------------------------- 造样本

def _xlsx(path: Path, sheets: dict) -> Path:
    from openpyxl import Workbook

    wb = Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for row in rows:
            ws.append(list(row))
    wb.save(str(path))
    return path


def _docx(path: Path, paragraphs: list[str], table: list[list[str]] | None = None, *,
          after: list[str] = (), picture: bytes | None = None) -> Path:
    import docx

    d = docx.Document()
    for text in paragraphs:
        d.add_paragraph(text)
    if table:
        t = d.add_table(rows=len(table), cols=len(table[0]))
        for r, row in enumerate(table):
            for c, text in enumerate(row):
                t.cell(r, c).text = str(text)
    for text in after:
        d.add_paragraph(text)
    if picture is not None:
        d.add_picture(io.BytesIO(picture))
    d.save(str(path))
    return path


def _png(w: int = 900, h: int = 600) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (w, h), "white").save(buf, "PNG")
    return buf.getvalue()


def _rtf(lines: list[str]) -> bytes:
    def esc(text: str) -> str:
        out = []
        for ch in text:
            if ch == "\t":
                out.append("\\tab ")
            elif ord(ch) > 127:
                n = ord(ch)
                out.append(f"\\u{n if n < 32768 else n - 65536}?")
            else:
                out.append(ch)
        return "".join(out)

    body = "\\par\n".join(esc(line) for line in lines)
    return ("{\\rtf1\\ansi\\ansicpg936\\deff0{\\fonttbl{\\f0 SimSun;}}\\uc1\n" + body + "\\par\n}").encode("ascii")


#: 一份别家模板的合同：「购货单位」、「玻璃名称」、规格写在一格里（表头写明宽×高）、块数、单价、金额
_OTHER_TEMPLATE = [
    ["华北某某玻璃加工合同"],
    ["购货单位：华北幕墙工程有限公司", "", "签订日期：2026-12-01"],
    ["序号", "玻璃名称", "规格(宽×高)", "块数", "面积(㎡)", "单价(元/㎡)", "金额(元)"],
    [1, "6mm超白钢化", "1200×800", 2, 1.92, 150, 288],
    [2, "8mm超白钢化", "1500×1000", 3, 4.5, 180, 810],
    ["合计", "", "", 5, 6.42, "", 1098],
]


def _other_template_rows():
    return [list(r) for r in _OTHER_TEMPLATE]


@pytest.fixture
def big_profile(monkeypatch, jx_company):
    """大合同要本厂资料（落款、法院）：锦绣前程那份。"""
    from bll import company

    prof = copy.deepcopy(jx_company)
    prof["word_court"] = "某某市某县人民法院"
    monkeypatch.setattr(company, "load_company_config", lambda: copy.deepcopy(prof))
    return prof


def _big_contract(tmp_path: Path, mode: str = "乙方送货") -> tuple[Path, float]:
    from bll import exports_big_contract as big
    from bll.formats import price_fill

    items = [{"product_config": "19mm超白钢化", "glass_no": "", "height_mm": h, "width_mm": w, "qty": q,
              "area_m2": None, "unit_price": p, "amount": None} for h, w, q, p in _BIG_ROWS]
    price_fill.fill_items(items, [], min_area=0.5)
    total = round(sum(it[price_fill.EXACT_AMOUNT] for it in items), 2)
    data = {"customer": "鹏某建设集团有限公司", "contract_no": "JX261030001", "project_name": "某某4S店",
            "order_date": "2026 年 10月 30日", "items": items, "contract_extras": [], "total_amount": total,
            "deposit": 90000.0, "requirements": "精磨四边\n尺寸为9000mm的可小7mm"}
    values = {"customer": data["customer"], "delivery_mode": mode, "requirements": data["requirements"],
              "price_terms": "一口价"}
    out, _missing, _note = big.render_big_contract(data, values, out_path=tmp_path / "大合同.docx")
    return Path(out), total


# ---------------------------------------------------------------- Word

def test_our_own_word_big_contract_reads_back_what_was_written(tmp_path, big_profile) -> None:
    """自己出的 Word 大合同自己读得回来：产品尺寸那一格「高*宽」照写它的那一份摆、数量是块数、单价金额都在。"""
    from bll.erp_api.from_contract import read_final
    from bll.rules.contract_diff import read_contract

    path, total = _big_contract(tmp_path)
    doc = read_contract(path)
    assert doc.ok and len(doc.pieces) == len(_BIG_ROWS), doc.notes
    for piece, (h, w, q, p) in zip(doc.pieces, _BIG_ROWS):
        assert (piece.height, piece.width, piece.qty, piece.unit_price) == (h, w, q, p)
        assert piece.product == "19mm超白钢化" and piece.amount is not None
    assert doc.head["customer"] == "鹏某建设集团有限公司"
    assert doc.head["pickup_method"] == "送货", "「√方式2乙方负责送货」"
    assert doc.totals["合计金额"] == pytest.approx(total)
    assert not doc.guessed, "我们自己的模板宽高先后是定的，不用人核"
    got = read_final(path, "大合同.docx")
    assert got.draft is not None and got.why == "" and not got.draft.get("guessed")
    assert got.draft["delivery_mode"] == "送货"


def test_self_pickup_on_the_word_big_contract(tmp_path, big_profile) -> None:
    from bll.rules.contract_diff import read_contract

    path, _total = _big_contract(tmp_path, mode="甲方自提")
    assert read_contract(path).head["pickup_method"] == "自提"


def test_a_word_contract_in_another_template_reads(tmp_path) -> None:
    """别家的 Word 模板：「甲方（定作方）：」、签订日期、表头「编号 | 宽(mm) | 高(mm) | 数量(块) | 单价 | 金额」。"""
    from bll.erp_api.from_contract import draft_from_file

    path = _docx(tmp_path / "别家合同.docx",
                 ["玻璃定作合同", "甲方（定作方）：华北幕墙工程有限公司", "签订日期：2026-12-01",
                  "一、产品配置、规格、数量、价款"],
                 [["编号", "产品名称", "宽(mm)", "高(mm)", "数量(块)", "单价(元/㎡)", "金额(元)"],
                  ["C-1", "6mm超白钢化", "1200", "800", "2", "150", "288"],
                  ["C-2", "8mm超白钢化", "1500", "1000", "3", "180", "810"]],
                 after=["二、交货方式"])
    draft, why = draft_from_file(path, "别家合同.docx")
    assert why == "" and draft is not None
    assert draft["customer"] == "华北幕墙工程有限公司" and draft["order_date"] == "2026-12-01"
    first = draft["items"][0]
    assert (first["glass_no"], first["width_mm"], first["height_mm"], first["qty"], first["unit_price"]) == \
        ("C-1", "1200", "800", "2", "150")
    assert [i["product_config"] for i in draft["items"]] == ["6mm超白钢化", "8mm超白钢化"], \
        "表上面那一句「一、产品配置…」不是表头"


def test_merged_word_cells_are_written_once(tmp_path) -> None:
    """Word 合并格（python-docx 给每一格同一个元素）摆成格子只写一次：「合计」那一句不重复七遍。"""
    import docx

    from bll.parsers import any_grid

    d = docx.Document()
    t = d.add_table(rows=2, cols=3)
    t.cell(0, 0).text = "编号"
    t.cell(0, 1).text = "宽"
    t.cell(0, 2).text = "高"
    merged = t.cell(1, 0).merge(t.cell(1, 2))
    merged.text = "合计：RMB 100 元"
    path = tmp_path / "合并.docx"
    d.save(str(path))
    sheets, why = any_grid.grids_of(path)
    assert why == "" and sheets[0][1][-1] == ["合计：RMB 100 元", "", ""]


def test_a_word_file_with_only_a_picture_reads_the_picture(tmp_path, monkeypatch) -> None:
    """截图贴进 Word、一张表都没有：图摆进一份 PDF 走扫描件那条路（视觉模型认字），读出来的要人核。"""
    from bll.erp_api import from_contract
    from bll.rules.contract_diff import read_contract

    contract = _xlsx(tmp_path / "认出来的.xlsx", {"合同": _other_template_rows()})
    seen: list[str] = []

    def fake_scan(path, shown, **k):
        seen.append(Path(path).read_bytes()[:5].decode("latin-1"))
        return read_contract(contract, shown), "", True, None

    monkeypatch.setattr(from_contract, "_scan_as_doc", fake_scan)
    path = _docx(tmp_path / "截图.docx", ["回传合同"], picture=_png())
    draft, why = from_contract.draft_from_file(path, "截图.docx")
    assert seen == ["%PDF-"], "图摆成一份 PDF 交给扫描件那条路"
    assert why == "" and draft is not None and draft.get("scanned") is True


# ---------------------------------------------------------------- 别家的 Excel 模板

def test_another_excel_template_reads_with_labelled_size(tmp_path) -> None:
    from bll.erp_api.from_contract import draft_from_file

    path = _xlsx(tmp_path / "别家.xlsx", {"Sheet1": _other_template_rows()})
    draft, why = draft_from_file(path, "别家.xlsx")
    assert why == "" and draft is not None and not draft.get("guessed")
    assert draft["customer"] == "华北幕墙工程有限公司"
    assert [(i["width_mm"], i["height_mm"], i["qty"], i["unit_price"], i["amount"]) for i in draft["items"]] == \
        [("1200", "800", "2", "150", "288"), ("1500", "1000", "3", "180", "810")]
    assert draft["total_amount"] == "1098", "合计那一行不算一片，合计照它"


def _unlabelled(tmp_path: Path) -> Path:
    rows = [["需方：华北幕墙工程有限公司"],
            ["编号", "配置", "尺寸(mm)", "数量", "单价", "金额"],
            ["A1", "6mm白玻", "1200*800", 2, 100, 192]]
    return _xlsx(tmp_path / "没写宽高.xlsx", {"Sheet1": rows})


def test_an_unlabelled_size_follows_the_factory_rule(tmp_path, monkeypatch) -> None:
    """表头没写哪个是宽：照本厂「没标宽高的尺寸照书写先后」那条规则（前高后宽），不用人核。"""
    from bll.erp_api.from_contract import draft_from_file
    from bll.quote import size_order

    monkeypatch.setattr(size_order, "written_first", lambda: "height")
    draft, why = draft_from_file(_unlabelled(tmp_path), "没写宽高.xlsx")
    assert why == "" and (draft["items"][0]["height_mm"], draft["items"][0]["width_mm"]) == ("1200", "800")
    assert not draft.get("guessed")


def test_an_unlabelled_size_without_a_rule_is_guessed_and_reviewed(tmp_path, monkeypatch) -> None:
    """本厂也没定规则：照前宽后高摆，记成程序替人定的，录之前先弹「核对明细」。"""
    from bll.erp_api import scan_review
    from bll.erp_api.from_contract import draft_from_file
    from bll.quote import size_order

    monkeypatch.setattr(size_order, "written_first", lambda: "")
    draft, why = draft_from_file(_unlabelled(tmp_path), "没写宽高.xlsx")
    assert why == "" and (draft["items"][0]["width_mm"], draft["items"][0]["height_mm"]) == ("1200", "800")
    assert draft.get("guessed") and scan_review.needs_review(draft)


def test_a_square_metre_count_column_is_settled_by_the_amounts(tmp_path) -> None:
    """表头写「数量(M2)」：金额对得上「宽×高×它×单价」的是块数；对得上「它×单价」的是面积（块数空着、不编）。"""
    from bll.rules.contract_diff import read_contract

    head = ["序号", "产品结构配置", "产品尺寸", "数量(M2)", "单价", "总价"]
    pieces = _xlsx(tmp_path / "块数.xlsx", {"S": [["定作方：某某公司"], head,
                                                  [1, "19mm超白钢化", "1000*2000", 3, 100, 600]]})
    areas = _xlsx(tmp_path / "面积.xlsx", {"S": [["定作方：某某公司"], head,
                                                 [1, "19mm超白钢化", "1000*2000", 6, 100, 600]]})
    got = read_contract(pieces).pieces[0]
    assert got.qty == 3
    got = read_contract(areas).pieces[0]
    assert got.qty is None and got.area == 6
    # 中间夹一行没写名目的合计（不算一片）：后面那几片照样各取自己那一行
    gapped = _xlsx(tmp_path / "夹着合计.xlsx", {"S": [["定作方：某某公司"], head,
                                                      [1, "19mm超白钢化", "1000*2000", 3, 100, 600],
                                                      ["", "", "", 3, "", 600],
                                                      [2, "19mm超白钢化", "1000*1000", 5, 100, 500]]})
    assert [p.qty for p in read_contract(gapped).pieces] == [3, 5]


def test_the_customer_on_the_detail_sheet_is_found(tmp_path) -> None:
    """合同那张需方空着、明细那张写着「客户名称：」（比对组组5 那种）：每张都找。"""
    from bll.rules.contract_diff import read_contract

    contract = [["需方："], ["编号", "高度H（mm）", "宽度W（mm）", "数 量/片", "面积/㎡", "单价 元/㎡", "金  额/元"],
                ["A-1", 1000, 2000, 1, 2, 100, 200]]
    detail = [["客户名称：烟台某某玻璃有限公司"]]
    doc = read_contract(_xlsx(tmp_path / "合同+明细.xlsx", {"合同": contract, "明细": detail}))
    assert doc.head["customer"] == "烟台某某玻璃有限公司"


def test_our_own_company_is_never_the_customer(tmp_path, jx_company) -> None:
    from bll.rules.contract_diff import read_contract

    rows = [[f"甲方：{jx_company['name']}（盖章）"], ["订货单位：某某门窗有限公司（以下简称“乙方”）"],
            ["编号", "配置", "宽", "高", "数量", "单价", "金额"], ["A1", "6mm白玻", 1000, 2000, 1, 100, 200]]
    assert read_contract(_xlsx(tmp_path / "x.xlsx", {"S": rows})).head["customer"] == "某某门窗有限公司"


# ---------------------------------------------------------------- 别的表格格式

def test_web_table_csv_and_rtf_contracts_read(tmp_path) -> None:
    from bll.rules.contract_diff import read_contract

    html = "<html><body><table>" + "".join(
        "<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in _other_template_rows()) + "</table></body></html>"
    fake_xls = tmp_path / "网页表格.xls"
    fake_xls.write_text(html, encoding="utf-8")
    csv = tmp_path / "合同.csv"
    csv.write_text("\n".join(",".join(str(c) for c in row) for row in _other_template_rows()), encoding="utf-8-sig")
    rtf = tmp_path / "合同.rtf"
    rtf.write_bytes(_rtf(["\t".join(str(c) for c in row) for row in _other_template_rows()]))
    for path in (fake_xls, csv, rtf):
        doc = read_contract(path)
        assert doc.ok and len(doc.pieces) == 2, (path.name, doc.notes)
        assert doc.head["customer"] == "华北幕墙工程有限公司", path.name
        assert (doc.pieces[1].width, doc.pieces[1].height, doc.pieces[1].qty) == (1500, 1000, 3), path.name


def test_cad_drawings_and_unknown_files_say_what_they_are(tmp_path) -> None:
    from bll.erp_api.from_contract import draft_from_file

    dxf = tmp_path / "图纸.dxf"
    dxf.write_text("0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\nEOF\n", encoding="ascii")
    junk = tmp_path / "x.bin"
    junk.write_bytes(bytes(range(256)) * 4)
    _draft, why = draft_from_file(dxf, "图纸.dxf")
    assert "是 CAD 图纸，不是合同" in why and "意外" not in why
    _draft, why = draft_from_file(junk, "x.bin")
    assert why.startswith("「x.bin」读不出来") and "意外" not in why


def test_a_plain_text_file_is_not_a_contract(tmp_path) -> None:
    """改成 .xlsx 后缀的一段字：读不出合同上的东西就不当读成了（每日合同分析靠 `ok` 决定记不记「读不出」）。"""
    from bll.rules.contract_diff import read_contract

    bad = tmp_path / "读不出的.xlsx"
    bad.write_bytes(b"not an excel file")
    doc = read_contract(bad)
    assert not doc.ok and "没读出合同的内容" in doc.notes[0]


def test_the_converted_workbook_is_removed(tmp_path, monkeypatch) -> None:
    import tempfile

    from bll.rules.contract_diff import read_contract

    scratch = tmp_path / "tmp"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    path = _docx(tmp_path / "w.docx", ["需方：某某公司"], [["编号", "宽", "高", "数量"], ["A1", "1000", "2000", "1"]])
    assert read_contract(path).pieces
    assert not list(scratch.iterdir())


# ---------------------------------------------------------------- 图片

def test_a_photo_goes_through_the_scan_route_and_is_reviewed(tmp_path, monkeypatch) -> None:
    from bll.erp_api import from_contract, scan_review
    from bll.rules.contract_diff import read_contract

    contract = _xlsx(tmp_path / "认出来的.xlsx", {"合同": _other_template_rows()})
    pages: list[int] = []

    def fake_scan(path, shown, **k):
        import pypdfium2 as pdfium

        from bll import pdfium_guard

        with pdfium_guard.held():
            doc = pdfium.PdfDocument(str(path))
            pages.append(len(doc))
            doc.close()
        return read_contract(contract, shown), "", True, None

    monkeypatch.setattr(from_contract, "_scan_as_doc", fake_scan)
    photo = tmp_path / "回传合同.jpg"
    from PIL import Image

    Image.new("RGB", (1200, 900), "white").save(str(photo), "JPEG")
    got = from_contract.read_final(photo, "回传合同.jpg")
    assert pages == [1] and got.draft is not None and scan_review.needs_review(got.draft)
    broken = tmp_path / "坏图.png"
    broken.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 40)
    _draft, why = from_contract.draft_from_file(broken, "坏图.png")
    assert why.startswith("「坏图.png」") and "没有录进 ERP" in why


# ---------------------------------------------------------------- 压缩包

def _zip(path: Path, members: dict) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        for name, member in members.items():
            z.write(str(member), name) if isinstance(member, Path) else z.writestr(name, member)
    return path


def test_an_archive_with_one_contract_reads_it(tmp_path) -> None:
    from bll.erp_api.from_contract import read_final
    from bll.rules.contract_diff import read_contract

    contract = _xlsx(tmp_path / "合同.xlsx", {"Sheet1": _other_template_rows()})
    dxf = "0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\nEOF\n"
    pack = _zip(tmp_path / "资料.zip", {"合同.xlsx": contract, "图纸.dxf": dxf, "说明.txt": "加工要求：精磨四边"})
    got = read_final(pack, "资料.zip")
    assert got.why == "" and got.draft is not None and not got.choices
    assert got.draft["source_file"] == "资料.zip／合同.xlsx" and len(got.draft["items"]) == 2
    assert len(read_contract(pack, "资料.zip").pieces) == 2, "零模型那一层也认压缩包"


def test_an_archive_with_two_contracts_lets_the_person_choose(tmp_path) -> None:
    from bll.erp_api.from_contract import draft_from_file, read_final

    one = _xlsx(tmp_path / "一.xlsx", {"S": _other_template_rows()})
    rows = _other_template_rows()
    rows[3][2] = "1300×700"
    two = _xlsx(tmp_path / "二.xlsx", {"S": rows})
    pack = _zip(tmp_path / "两份.zip", {"一.xlsx": one, "二.xlsx": two})
    got = read_final(pack, "两份.zip")
    assert got.draft is None and [label for label, _d in got.choices] == ["两份.zip／一.xlsx", "两份.zip／二.xlsx"]
    assert "没有替你挑" in got.why
    assert draft_from_file(pack, "两份.zip")[0] is None
    same = _zip(tmp_path / "同一份.zip", {"合同.xlsx": one, "副本.xlsx": one})
    got = read_final(same, "同一份.zip")
    assert got.draft is not None and not got.choices, "同一份内容两个文件只算一份"


def test_an_archive_of_many_photos_does_not_spend_model_calls(tmp_path, monkeypatch) -> None:
    from bll.erp_api import from_contract

    calls: list[str] = []
    monkeypatch.setattr(from_contract, "_scan_as_doc", lambda *a, **k: calls.append("x") or (None, "", True, None))
    pack = _zip(tmp_path / "照片.zip", {"1.png": _png(), "2.png": _png(), "3.png": _png()})
    got = from_contract.read_final(pack, "照片.zip")
    assert calls == [] and got.draft is None and "3 份图片或扫描件，没有认" in got.why


# ---------------------------------------------------------------- 扫描件、照片排成格子之后表头认丢了（2026-12-12 真跑实见）

def test_an_unlabelled_quantity_and_a_price_header_one_row_up_are_found_by_the_sums(tmp_path) -> None:
    """「数量（块）」两行的表头认丢了、「单价」写在高一行：数量 = 面积 ÷（宽 × 高）、单价 = 金额 ÷ 面积，算得通的那一个才填，
    记成按算式认的，录之前人逐行核对。"""
    from bll.erp_api import scan_review
    from bll.erp_api.from_contract import draft_from_file
    from bll.rules.contract_diff import GUESSED_BY_SUM

    rows = [["需方：华北幕墙工程有限公司"], ["", "", "", "", "", "", "单价", ""],
            ["编号", "配置", "宽", "高", "", "平方米", "", "金额"],
            ["A1", "6mm白玻", 1000, 2000, 2, 4, 150, 600]]
    draft, why = draft_from_file(_xlsx(tmp_path / "表头丢了.xlsx", {"S": rows}), "表头丢了.xlsx")
    assert why == "" and draft is not None
    item = draft["items"][0]
    assert (item["qty"], item["unit_price"]) == ("2", "150")
    assert GUESSED_BY_SUM in draft["guessed"] and scan_review.needs_review(draft)


def test_two_ways_to_make_the_sums_work_fill_nothing(tmp_path) -> None:
    """一行里两组数都算得通（150 × 4 = 600、100 × 4 = 400）：哪个都不填，不替人挑。"""
    from bll.rules.contract_diff import read_contract

    rows = [["需方：华北幕墙工程有限公司"], ["编号", "配置", "宽", "高", "数量", "平方米", "", "", "", ""],
            ["A1", "6mm白玻", 1000, 2000, 2, 4, 150, 600, 100, 400]]
    got = read_contract(_xlsx(tmp_path / "两组.xlsx", {"S": rows})).pieces[0]
    assert (got.unit_price, got.amount) == (None, None)


def test_arc_length_is_the_width_and_lost_area_price_amount_come_back_by_the_sums(tmp_path) -> None:
    """别家弯玻璃合同：「弧长」是宽（弯玻璃的宽 = 外面那一面的弧长）；面积、单价、金额的表头认丢了，照算式认回来。
    按最低计费面积收的那一行（940 × 298 算出 0.28、单据上写 0.30）算不通，空着不编。"""
    from bll.quote.grid_items import role_of
    from bll.rules.contract_diff import read_contract

    assert role_of("弧长") == "width"
    rows = [["需方：华北幕墙工程有限公司"], ["产品名称", "外半径", "弧长", "高", "数量", "", "", ""],
            ["12超白弯钢化", 400, 298, 5844, 1, 1.74, 3120, 5433.52],
            ["12超白弯钢化", 400, 298, 940, 1, 0.30, 3120, 936]]
    pieces = read_contract(_xlsx(tmp_path / "弧长.xlsx", {"S": rows})).pieces
    assert [(p.width, p.height, p.qty, p.area, p.unit_price, p.amount) for p in pieces] == \
        [(298, 5844, 1, 1.74, 3120, 5433.52), (298, 940, 1, None, None, None)]


def test_a_product_name_cut_by_a_line_break_is_not_recorded() -> None:
    """产品名称写在跨好几行的大格子里、折成几截：开头接着上一行、括号没配上的一律不录（录进 ERP 就是一个不存在的产品）。"""
    from types import SimpleNamespace

    from bll.erp_api.from_contract import content_problems

    def piece(name: str):
        return SimpleNamespace(product=name, width=1000, height=2000, qty=1)

    doc = SimpleNamespace(head={"customer": "华北幕墙工程有限公司"},
                          pieces=[piece("明)+12超白弯钢化+2.28SGP(透"), piece("+12AR银铝（结构胶）+12超白弯钢"),
                                  piece("12超白弯钢化+2.28SGP(透"), piece("12mm超白钢化(半钢)")])
    assert content_problems(doc) == ["第 1、2、3 行产品名称没读全"]


def test_our_own_name_half_covered_by_a_stamp_is_still_ours(jx_company) -> None:
    from bll.rules.contract_diff import _party

    name = jx_company["name"]
    assert _party("华北幕墙工程有限公司") == "华北幕墙工程有限公司" and _party(name) == ""
    assert _party(name[:-3]) == "", "章盖住了后半截，前面一长截照样认得出是本厂"


def test_thin_strokes_are_enlarged_before_reading_and_scans_are_left_alone() -> None:
    """截图的笔画只有一像素宽：放大两倍再认（不放大，去噪把「1」整个抹掉）。扫描件笔画粗，原样交回；放大后太大的也不放。"""
    import numpy as np

    from bll.formats.pdf_excel_scan import THIN_ENLARGE, enlarge_thin

    def page(stroke: int):
        img = np.full((300, 400, 3), 255, np.uint8)
        for x in range(20, 380, 12):                     # 一排排竖笔画，像「1」
            img[40:60, x:x + stroke] = 0
            img[120:140, x:x + stroke] = 0
        return img

    thin, ppt = enlarge_thin(page(1), 2.0, 2400)
    assert thin.shape[:2] == (300 * THIN_ENLARGE, 400 * THIN_ENLARGE) and ppt == 2.0 * THIN_ENLARGE
    thick, ppt = enlarge_thin(page(3), 2.0, 2400)
    assert thick.shape[:2] == (300, 400) and ppt == 2.0
    big, ppt = enlarge_thin(page(1), 2.0, 300)
    assert big.shape[:2] == (300, 400) and ppt == 2.0


def test_a_table_that_does_not_start_in_column_a_still_reads_its_product_and_total_rows(tmp_path) -> None:
    """照片排出来的表左边多出几列页边（「编号」那一列落在 D 列）：「产品名称：」分组行、「合 计」那一行照样认。"""
    from bll.rules.contract_diff import read_contract

    pad = ["", "", ""]
    rows = [pad + ["需方：天津某某玻璃有限公司"],
            pad + ["编号", "高度H（mm）", "宽度W（mm）", "数 量/片", "面积/㎡", "单价 元/㎡", "金  额/元"],
            pad + ["产品名称：19mm超白钢化"],
            pad + ["", 1620, 6810, 7, 77.2254, 180, 13900.57],
            pad + ["", 300, 3820, 4, 4.584, 180, 825.12],
            pad + ["合\u3000计", "", "", 11, 81.8094, "", 14725.69]]
    doc = read_contract(_xlsx(tmp_path / "页边.xlsx", {"S": rows}))
    assert [p.product for p in doc.pieces] == ["19mm超白钢化", "19mm超白钢化"]
    assert doc.totals["合计金额"] == 14725.69 and doc.totals["合计数量"] == 11


def test_stray_item_numbers_are_not_requirements() -> None:
    """竖着排的条号被单独认成一行（「8 7 6 5 4 3 2 1」），后半句只剩「、钢化：…」：数字那一行不要，落单的顿号去掉。"""
    from bll.rules.contract_diff import _requirements

    lines, _numbered = _requirements("加工要求：\n8 7 6 5 4 3 2 1\n、钢化：打CCC标+代码；\n9\n10、此单价含税。")
    assert lines == ["钢化：打CCC标+代码；", "10、此单价含税。"]
