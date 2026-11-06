"""「导出合同」的 Excel 版式 = 厂里的《加工承揽合同》（bll/exports_contract_xls.py，2026-09-14）。

锁：
- 模板 = 原版 Excel 只换要填的格为占位符：条款（TO 抬头 / 备注 / 供方落款 / 收款账户）一字不动，
  版式（列宽 / 行高 / 合并 / 边框）照搬；**原版里上一单留下的样例值一个都不许留**
  （合同号、打好的 √、预印的 0 与 0.00）；
- 填值落在合同原位；缺值空着且进缺项列表，**绝不出现 0.00 或「未提供」**；
- 预付定金 / 应结算货款写在标签**右边那一格**，不塞进标签文字里；
- 表体按「产品名称：」分组、一行一片；附加计费行的单价是「300元/个」那样的文本，不进单价列的数值；
- 明细多了整表往下长，合并区跟着挪（openpyxl 的 insert_rows 不挪合并区，所以是整表重排）；
- 「加工要求」栏 = 项目名称 + 加工要求原文 + 下单信息表里答了的项，**那一整块不许被清空**；
- 提货方式二选一打勾，认不得的写法两个框都空着并如实报；
- 自己出的这份单据自己还能再读回来（往返用的是 bll/parsers/piece_table 那套真解析器）；
- 看价权限门控；生成后登记为交付物；
- 「导出订单」是**另一种单据**（tests/test_exports_order_xls.py），两个键各走各的。
"""

from __future__ import annotations   # Win7 那套 Python 3.8 认不得 `tuple[dict, dict]` 这种写法

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll import exports, exports_contract, exports_contract_xls  # noqa: E402
from bll import exports_piece_sheet as sheet  # noqa: E402
from bll.store import db, order_ops  # noqa: E402

openpyxl = pytest.importorskip("openpyxl")
xlrd = pytest.importorskip("xlrd")

#: 这些用例是照锦绣前程的单据写的：本厂资料一律用那一份（2026-09-28 起厂名、地址、收款户头
#: 不在模板里，按公司下发——见 bll/company.py 与 conftest 的 `jx_company`）
pytestmark = pytest.mark.usefixtures("jx_company")

TEMPLATE = ROOT / "templates" / "加工承揽合同.xlsx"
#: 原版（真实空白单据，不进 git）。有就比对条款，没有就跳过那几条。
ORIGINALS = (ROOT / "docs" / "合同.xls", ROOT / "docs" / "合同模板02.28.xls")

#: 一单三种配置六片玻璃（配置, 高, 宽, 数量, 总面积, 单价）
_LINES = [
    ("6+1.52PVB+6钢化夹胶", 3130, 1415, 2, 8.8579, 210.0),
    ("6+1.52PVB+6钢化夹胶", 2980, 1415, 4, 16.8668, 210.0),
    ("8+12A+8中空钢化", 2400, 1500, 6, 21.6, 165.0),
    ("8+12A+8中空钢化", 1800, 1200, 3, 6.48, 165.0),
    ("19mm超白钢化", 3000, 1500, 2, 9.0, 460.0),
    ("19mm超白钢化", 2400, 1200, 1, 2.88, 460.0),
]
_TOTAL_QTY = 18
_TOTAL_AREA = 65.6847
_TOTAL_AMOUNT = 15500.19

_VALUES = {
    # 大部分用例锁的是合同那一张，明细那张单独测（test_contract_plus_detail_*）
    "detail_sheet": "不附（合同里直接逐片列）",
    "customer": "山东冠鲁建设有限公司", "project_name": "一期幕墙", "contract_no": "JX260811001",
    "sign_date": "2026-09-05", "delivery_mode": "乙方送货", "delivery_address": "济南市历下区工地",
    "delivery_date": "2026-09-30", "deposit_wan": "5000",
    "customer_rep": "王总", "customer_address": "山东省济南市", "customer_bank": "工商银行济南支行",
    "customer_bank_account": "1602030109001234567", "customer_tax_no": "91370100MA3XXXXX1A",
    "customer_tel": "13800000000",
    "edge": "精磨", "temper": "全钢", "packaging": "标准木箱", "requirements": "此单价含税。",
}


def _seed(conn, lines=_LINES, *, with_contract=True):
    conn.execute("INSERT INTO task_sheets(task_no, customer) VALUES('JX260811001.1','山东冠鲁建设有限公司')")
    oid, _ = order_ops.create_order(conn, customer="山东冠鲁建设有限公司", project_name="一期幕墙",
                                    order_date="2026-09-05", delivery_date="2026-09-30",
                                    order_no="JX260811001")
    fid = conn.execute("INSERT INTO files(sha256, src_path) VALUES('x','a.xls')").lastrowid
    if lines:
        ml = conn.execute("INSERT INTO material_lists(order_id, file_id, has_price) VALUES(?,?,1)",
                          (oid, fid)).lastrowid
        for i, (config, h, w, qty, area, price) in enumerate(lines, start=1):
            conn.execute(
                "INSERT INTO material_lines(material_list_id, seq, glass_no, product_config,"
                " width_mm, height_mm, qty, total_area_m2, unit_price, amount)"
                " VALUES(?,?,?,?,?,?,?,?,?,?)",
                (ml, i, "", config, w, h, qty, area, price, round(area * price, 2)))
    if with_contract:
        conn.execute("INSERT INTO contracts(order_id, requirements_text)"
                     " VALUES(?, '此单价含税。')", (oid,))
    conn.commit()
    return oid


def _sheet(path: Path):
    return openpyxl.load_workbook(str(path)).active


def _texts(ws) -> str:
    return "\n".join(str(c.value) for row in ws.iter_rows() for c in row if c.value is not None)


def _row_of(ws, prefix: str) -> int:
    for r in range(1, ws.max_row + 1):
        if str(ws.cell(row=r, column=1).value or "").replace(" ", "").startswith(prefix):
            return r
    raise AssertionError(f"表里找不到以「{prefix}」开头的行")


def _original():
    for p in ORIGINALS:
        if p.is_file():
            return p
    return None


@pytest.fixture
def out_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(exports, "export_root", lambda: tmp_path / "exports")
    return tmp_path / "exports"


# ---------------------------------------------------------------- 模板

def test_template_keeps_every_clause_and_holds_all_placeholders():
    assert TEMPLATE.is_file(), "templates/加工承揽合同.xlsx 要进 git（tools/make_xls_templates.py 生成）"
    ws = _sheet(TEMPLATE)
    text = _texts(ws)
    for key in ("contract_no", "customer", "order_date", "delivery_date", "pickup_ship",
                "pickup_self", "requirements", "customer_address", "customer_rep",
                "customer_bank", "customer_bank_account", "customer_tel"):
        assert "{{" + key + "}}" in text, key
    # 预印的样例数字与上一单留下的值一个都不许留（铁律 3）
    assert "0.00" not in text
    assert "20260720051" not in text, "原版上一单的合同号留在模板里了"
    assert "（√）" not in text.replace(" ", ""), "原版上打好的提货方式勾留在模板里了"
    total = _row_of(ws, "合计")
    assert [ws.cell(row=total, column=c).value for c in (4, 5, 7)] == [None, None, None]
    pay = _row_of(ws, "付款方式")
    assert str(ws.cell(row=pay, column=2).value or "").strip() in ("预付定金:", "预付定金：")


def test_template_copies_the_original_clauses_and_column_widths(jx_company):
    """条款一字不动——**本厂那几格用锦绣前程那份资料填回去之后**与原版逐行相同
    （2026-09-28 起厂名、地址、电话、收款户头、诉讼法院在模板里是 `{{company_*}}`）。"""
    from bll import company

    src_path = _original()
    if src_path is None:
        pytest.skip("docs/ 下没有原版空白单据（真实单据不进 git）")
    ws = _sheet(TEMPLATE)
    company.fill_sheet(ws, prof=jx_company)
    text = _texts(ws)
    book = xlrd.open_workbook(str(src_path), formatting_info=True)
    src = book.sheet_by_index(0)
    # 「加工要求」那一格（原版预印的样例加工口径）与要填的那些格故意不照搬，其余条款一字不动
    skip = {(6, 7)}
    skip |= {(r, c) for r in range(2, 6) for c in range(8)}
    skip |= {(r, c) for r in range(19, 20) for c in range(8)}
    skip |= {(r, c) for r in range(22, 29) for c in (5, 6, 7)}
    for r in range(src.nrows):
        for c in range(src.ncols):
            if (r, c) in skip:
                continue
            for line in str(src.cell_value(r, c)).splitlines():
                line = line.strip()
                if len(line) > 15:
                    assert line in text, line[:40]
    # 栏尾的收款账户是条款，照搬（只有上面那几行样例加工口径不搬）
    for line in str(src.cell_value(6, 7)).splitlines():
        if any(w in line for w in ("公司名称：", "开户行：", "账  号：", "行  号：")):
            assert line.strip() in text, line
    assert [round(ws.column_dimensions[k].width * 256) for k in "ABCDEFGH"] == \
        [src.colinfo_map[c].width for c in range(8)]


def test_template_page_setup_matches_what_the_plant_prints():
    ws = _sheet(TEMPLATE)
    assert ws.page_setup.orientation == "landscape"
    assert ws.page_setup.fitToWidth == 1 and ws.page_setup.fitToHeight == 1
    assert ws.sheet_properties.pageSetUpPr.fitToPage is True


# ---------------------------------------------------------------- 表体（公共件）

def test_body_rows_group_by_product_and_keep_extras_out_of_the_price_column():
    data = {
        "items": [
            {"product_config": "A", "glass_no": "G1", "height_mm": 100, "width_mm": 200,
             "qty": 2, "area_m2": 0.04, "unit_price": 10, "amount": 0.4},
            {"product_config": "A", "glass_no": "G2", "height_mm": 300, "width_mm": 200,
             "qty": 1, "area_m2": 0.06, "unit_price": 10, "amount": 0.6},
            {"product_config": "B", "glass_no": "G3", "height_mm": 100, "width_mm": 100,
             "qty": 1, "area_m2": 0.01, "unit_price": 20, "amount": 0.2},
        ],
        "contract_extras": [{"name": "粘附框", "qty": 156.55, "unit": "米",
                             "unit_price": 15, "amount": 2348.25}],
    }
    rows = sheet.build_body_rows(data)
    assert [r["kind"] for r in rows] == ["group", "piece", "piece", "group", "piece", "extra"]
    assert rows[0]["config"] == "A" and rows[3]["config"] == "B"
    assert rows[-1]["glass_no"] == "粘附框共计156.55米"
    assert rows[-1]["price_text"] == "15元/米" and rows[-1]["amount"] == 2348.25
    assert "unit_price" not in rows[-1]


def test_body_falls_back_to_contract_price_rows_when_there_is_no_material_list():
    data = {"items": [], "contract_items": [
        {"config": "10mm超白双银", "size_tier": "6米以内具体尺寸见料单",
         "area_m2": 189.3, "unit_price": 370.0, "amount": 70041.0}]}
    rows = sheet.build_body_rows(data)
    assert [r["kind"] for r in rows] == ["group", "piece"]
    # 尺寸档写在「编号」列，高度 / 宽度 / 数量留空（合同原文就是「具体尺寸见料单」）
    assert rows[1]["glass_no"] == "6米以内具体尺寸见料单"
    assert rows[1]["height"] is None and rows[1]["width"] is None and rows[1]["qty"] is None
    assert rows[1]["area"] == 189.3


def test_layout_is_found_by_header_text_not_by_fixed_positions():
    """列位按表头文字认——订单版多一个「序号」列、表头还是两行，写死列号必错。"""
    layout = sheet.locate(_sheet(TEMPLATE), what="加工承揽合同")
    assert layout.cols["glass_no"] == 1 and layout.cols["height"] == 2
    assert layout.cols["width"] == 3 and layout.cols["qty"] == 4
    assert layout.cols["area"] == 5 and layout.cols["unit_price"] == 6
    assert layout.cols["amount"] == 7
    assert "seq" not in layout.cols                      # 加工承揽合同没有序号列
    assert layout.block_col == 8 and layout.group_row == 7


# ---------------------------------------------------------------- 渲染

def test_render_fills_the_contract_in_place(out_dir):
    conn = db.connect(":memory:")
    oid = _seed(conn)
    path, missing, note = exports_contract_xls.render_contract_xlsx(conn, oid, _VALUES)
    assert path.is_file() and path.parent == out_dir
    from bll import clock
  # 缺省产物名：日期 + 客户 + 项目 + 单据（2026-11-05 规则「输出文件命名规则」写进程序）
    assert path.name.startswith(clock.today_str().replace("-", "") + "山东冠鲁建设有限公司") and path.name.endswith("合同.xlsx")
    assert missing == [], missing
    ws = _sheet(path)
    text = _texts(ws)
    assert "{{" not in text and "未提供" not in text and "None" not in text
    assert "合同号：JX260811001" in text
    assert "需方：山东冠鲁建设有限公司" in text
    assert "订货时间：2026 年 09 月 05 日" in text
    assert "交货时间: 2026 年 09 月 30 日" in text
    assert "代办运输 （√）" in text and "自提 （ ）" in text
    # 表体：三种配置各一行分组行，六行明细
    assert text.count("产品名称：") == 3
    total = _row_of(ws, "合计")
    assert ws.cell(row=total, column=4).value == _TOTAL_QTY
    # 合计与应结算货款 2026-10-23 起是公式（照员工的合同，比对组组7），算好的值存在文件里：数按值读
    values = openpyxl.load_workbook(str(path), data_only=True).active
    assert str(ws.cell(row=total, column=7).value).startswith("=SUM(")
    assert round(values.cell(row=total, column=5).value, 4) == _TOTAL_AREA
    assert round(values.cell(row=total, column=7).value, 2) == _TOTAL_AMOUNT
    # 预付定金 / 应结算货款：**数字在标签右边那一格**，不塞进标签文字里
    pay = _row_of(ws, "付款方式")
    assert str(ws.cell(row=pay, column=2).value).rstrip("：:") == "预付定金"
    assert ws.cell(row=pay, column=3).value == 5000.0
    assert round(values.cell(row=pay, column=6).value, 2) == round(_TOTAL_AMOUNT - 5000, 2)
    # 需方落款
    assert "需方：   单  位：山东冠鲁建设有限公司" in text
    assert "代表人：王总" in text
    # 加工要求栏：项目名称 + 原文 + 下单信息；栏尾的收款账户一字不动
    block = ws.cell(row=_row_of(ws, "产品名称"), column=8).value
    assert "项目名称：一期幕墙" in block and "此单价含税。" in block
    assert "磨边：精磨" in block and "钢化：全钢" in block and "包装：标准木箱" in block
    assert "送货至：济南市历下区工地" in block
    assert "胶片类型" not in block                                   # 没答的不出现
    assert "行  号：313143205386" in block
    assert "已按模板「加工承揽合同.xlsx」生成" in note and "3 个产品 / 6 行明细" in note
    row = conn.execute("SELECT doc_kind, order_id FROM files WHERE src_path = ?",
                       (str(path),)).fetchone()
    assert row["doc_kind"] == "export" and row["order_id"] == oid
    conn.close()


def test_render_leaves_blanks_instead_of_zeros_and_reports_them(out_dir):
    conn = db.connect(":memory:")
    oid = _seed(conn)
    conn.execute("UPDATE material_lines SET unit_price = NULL, amount = NULL WHERE seq = 2")
    conn.commit()
    path, missing, _note = exports_contract_xls.render_contract_xlsx(conn, oid, {})
    ws = _sheet(path)
    text = _texts(ws)
    assert "{{" not in text and "0.00" not in text and "None" not in text
    total = _row_of(ws, "合计")
    assert ws.cell(row=total, column=7).value is None      # 有一行没价 → 合计不给，不写 0
    pay = _row_of(ws, "付款方式")
    assert ws.cell(row=pay, column=3).value is None        # 定金不知道 → 空着，不写 0
    joined = "；".join(missing)
    assert "1 行的金额" in joined and "合计金额" in joined
    assert "提货方式" in joined and "两个框都空着" in joined
    assert "预付定金" in joined
    assert "合同上空着的" in joined and "需方地址" in joined
    # 没选交货方式：两个框都空着，不替人猜运输责任（口径同 Word 版）
    assert "代办运输 （ ）" in text and "自提 （ ）" in text
    conn.close()


def test_the_contract_number_box_prints_the_order_number_not_a_typed_one(out_dir):
    """2026-10-23 只用订单号：「合同号」那一格印这一单的订单号；表单里带进来的纸面合同号不采信。
    这一单没有订单号就空着、如实说（叫「订单号」）；文件名 2026-11-05 起是日期 + 客户 + 项目 + 「合同」，不带订单号。"""
    conn = db.connect(":memory:")
    oid = _seed(conn)
    path, _missing, _note = exports_contract_xls.render_contract_xlsx(
        conn, oid, dict(_VALUES, contract_no="20260814051-1"))
    text = _texts(_sheet(path))
    assert "合同号：JX260811001" in text and "20260814051-1" not in text
    conn.execute("UPDATE orders SET order_no = '' WHERE id = ?", (oid,))
    conn.commit()
    path, missing, _note = exports_contract_xls.render_contract_xlsx(conn, oid, _VALUES)
    assert "无订单号" not in path.name and "无合同号" not in path.name and path.stem.split("_")[0].endswith("合同")
    text = _texts(_sheet(path))
    assert "JX260811001" not in text.replace("JX260811001.1", "") and "{{" not in text
    assert any("合同上空着的" in m and "订单号" in m for m in missing), missing
    conn.close()


def test_unknown_pickup_wording_ticks_nothing_and_says_so(out_dir):
    conn = db.connect(":memory:")
    oid = _seed(conn)
    path, missing, _note = exports_contract_xls.render_contract_xlsx(
        conn, oid, dict(_VALUES, delivery_mode="代办运输"))
    text = _texts(_sheet(path))
    assert "代办运输 （ ）" in text and "自提 （ ）" in text
    assert any("代办运输" in m and "没替你打勾" in m for m in missing), missing
    conn.close()


def test_render_grows_the_table_and_keeps_every_merge_in_place(out_dir):
    conn = db.connect(":memory:")
    lines = [(f"配置{i}", 500 + i, 400 + i, 1, 0.25, 100.0) for i in range(30)]
    oid = _seed(conn, lines=lines)
    path, _missing, note = exports_contract_xls.render_contract_xlsx(conn, oid, _VALUES)
    ws = _sheet(path)
    assert _texts(ws).count("产品名称：") == 30
    total = _row_of(ws, "合计")
    assert total == 6 + 60 + 1                        # 表头 6 行 + 30 组 ×（分组行 + 明细行）
    assert ws.cell(row=total, column=4).value == 30
    merged = {str(m) for m in ws.merged_cells.ranges}
    assert f"A{total}:C{total}" in merged             # 「合计」那一格跟着挪
    assert f"H7:H{total + 3}" in merged               # 加工要求整块跟着长
    assert f"A{total + 2}:G{total + 3}" in merged     # 备注两行
    assert f"F{total + 4}:H{total + 4}" in merged     # 需方落款第一行
    assert str(ws.cell(row=total + 4, column=6).value).startswith("需方：")
    assert "30 个产品 / 30 行明细" in note
    conn.close()


def test_tier_and_extra_rows_span_the_empty_size_columns(out_dir):
    """尺寸档行并 A:D、附加计费行并 A:E——真实合同就是这么并的（samples/26.8.13 山东冠鲁）。

    不并的后果不是难看而是**印不全**：那几格 wrap 开着、行高固定，
    「6米以内具体尺寸见料单」只印得出「6米以内具体尺」半句。
    """
    import json

    conn = db.connect(":memory:")
    oid = _seed(conn, lines=[])
    conn.execute(
        "UPDATE contracts SET price_rows_json = ?, extra_rows_json = ?,"
        " total_area_m2 = 233.0, total_amount = 84406.75 WHERE order_id = ?",
        (json.dumps([{"product_config": "10mm超白双银", "size_tier": "6米以内具体尺寸见料单",
                      "area_m2": 189.3, "unit_price": 370.0, "amount": 70041.0}]),
         json.dumps([{"name": "粘附框", "qty": 156.55, "unit": "米",
                      "unit_price": 15, "amount": 2348.25}]), oid))
    conn.commit()
    path, _missing, _note = exports_contract_xls.render_contract_xlsx(conn, oid, _VALUES)
    ws = _sheet(path)
    merged = {str(m) for m in ws.merged_cells.ranges}
    assert "A8:D8" in merged, "尺寸档行要并 A:D"
    assert "A9:E9" in merged, "附加计费行要并 A:E"
    assert ws["A8"].value == "6米以内具体尺寸见料单"
    assert ws["A9"].value == "粘附框共计156.55米"
    assert ws["F9"].value == "15元/米" and ws["G9"].value == 2348.25
    conn.close()


def test_generated_contract_can_be_read_back_by_our_own_parser(out_dir):
    """自己出的单据自己还能读回来——用的就是导入用的那套解析器，不是另写一份。"""
    from bll.parsers.piece_table import find_piece_table

    conn = db.connect(":memory:")
    oid = _seed(conn)
    path, _missing, _note = exports_contract_xls.render_contract_xlsx(conn, oid, _VALUES)
    conn.close()

    table = find_piece_table(xlrd.open_workbook(str(path)).sheet_by_index(0))
    assert table is not None, "自己出的加工承揽合同，自己的解析器认不出来"
    assert len(table.rows) == len(_LINES)
    assert [r.product_config for r in table.rows] == [line[0] for line in _LINES]
    assert [r.height_mm for r in table.rows] == [float(line[1]) for line in _LINES]
    assert [r.width_mm for r in table.rows] == [float(line[2]) for line in _LINES]
    assert [r.qty for r in table.rows] == [line[3] for line in _LINES]
    assert table.total_qty == _TOTAL_QTY
    assert round(table.total_amount, 2) == _TOTAL_AMOUNT


def test_price_permission_gates_the_export(monkeypatch, out_dir):
    conn = db.connect(":memory:")
    oid = _seed(conn)
    monkeypatch.setattr(exports_contract_xls, "require_price_permission",
                        lambda: (_ for _ in ()).throw(PermissionError("当前账号没有查看价格的权限")))
    with pytest.raises(PermissionError):
        exports_contract_xls.render_contract_xlsx(conn, oid, _VALUES)
    assert not list(out_dir.glob("*.xlsx")) if out_dir.is_dir() else True
    conn.close()


def test_no_detail_at_all_is_refused_in_chinese(out_dir):
    conn = db.connect(":memory:")
    oid = _seed(conn, lines=[])
    with pytest.raises(ValueError) as exc:
        exports_contract_xls.render_contract_xlsx(conn, oid, _VALUES)
    assert "既没有料单明细" in str(exc.value)
    conn.close()


def test_requirement_block_reports_missing_when_nothing_was_answered(out_dir):
    conn = db.connect(":memory:")
    oid = _seed(conn, with_contract=False)
    _path, missing, _note = exports_contract_xls.render_contract_xlsx(
        conn, oid, {"delivery_mode": "甲方自提", "project_name": "一期幕墙"})
    # 只填了项目名称：那是「这批活是谁的」，不是加工口径，仍要如实报缺
    assert any("加工要求" in m for m in missing), missing
    conn.close()


# ---------------------------------------------------------------- 合同 + 明细

DETAIL_TEMPLATE = ROOT / "templates" / "明细.xlsx"


def test_detail_template_is_the_second_page_of_the_real_contract_workbook():
    assert DETAIL_TEMPLATE.is_file(), "templates/明细.xlsx 要进 git（tools/make_xls_templates.py 生成）"
    ws = _sheet(DETAIL_TEMPLATE)
    text = _texts(ws)
    assert "订货明细" in text
    for key in ("customer", "order_date", "delivery_date", "requirements"):
        assert "{{" + key + "}}" in text, key
    # 空白原版预印着序号 1..24 和一堆 0，不许跟进模板
    assert "24" not in text
    layout = sheet.locate(ws, what="明细")
    assert layout.cols["seq"] == 1 and layout.cols["amount"] == 8
    assert layout.block_col == 9
    assert layout.subtotal_row, "明细表每个产品末尾有一行小计"


def test_subtotals_come_from_the_very_rows_that_get_printed():
    layout = sheet.locate(_sheet(DETAIL_TEMPLATE), what="明细")
    body = [
        {"kind": "group", "config": "A"},
        {"kind": "piece", "qty": 2, "area": 1.0, "amount": 100.0},
        {"kind": "piece", "qty": 3, "area": 2.5, "amount": 250.0},
        {"kind": "group", "config": "B"},
        {"kind": "piece", "qty": 1, "area": 1.0, "amount": None},   # 缺金额
    ]
    out = sheet.with_subtotals(body, layout)
    kinds = [r["kind"] for r in out]
    assert kinds == ["group", "piece", "piece", "subtotal", "group", "piece", "subtotal"]
    assert out[3] == {"kind": "subtotal", "qty": 5, "area": 3.5, "amount": 350.0}
    # 有一行缺金额 → 这一组的金额小计留空，不半真半假地加（铁律 3）
    assert out[6] == {"kind": "subtotal", "qty": 1, "area": 1.0, "amount": None}


def test_contract_plus_detail_makes_one_workbook_with_two_sheets(out_dir):
    """2026-09-14 用户「合同+明细是比较常见的形式，很多需要把明细的格式也做出来」。"""
    conn = db.connect(":memory:")
    oid = _seed(conn)
    values = dict(_VALUES, detail_sheet="附（合同写汇总、明细挂逐片）")
    path, missing, note = exports_contract_xls.render_contract_xlsx(conn, oid, values)
    assert missing == [], missing
    wb = openpyxl.load_workbook(str(path))
    assert wb.sheetnames == ["加工承揽合同", "明细"], wb.sheetnames

    # 合同那张：按产品写汇总，编号列写「具体尺寸见明细」，**不逐片列**
    con = wb["加工承揽合同"]
    con_text = _texts(con)
    assert con_text.count("产品名称：") == 3
    assert con_text.count(sheet.SEE_DETAIL) == 3
    assert "3130" not in con_text, "合同那张不该逐片列尺寸"
    total = _row_of(con, "合计")
    assert con.cell(row=total, column=4).value == _TOTAL_QTY
    assert round(con.cell(row=total, column=7).value, 2) == _TOTAL_AMOUNT

    # 明细那张：逐片 + 每个产品一行小计 + 合计 + 合计金额/预付定金/应付余额
    det = wb["明细"]
    det_text = _texts(det)
    assert "3130" in det_text and det_text.count("小计") == 3
    assert "客户名称：山东冠鲁建设有限公司" in det_text
    assert "项目名称：一期幕墙" in det_text and "磨边：精磨" in det_text
    d_total = _row_of(det, "合计")
    assert det.cell(row=d_total, column=5).value == _TOTAL_QTY
    assert round(det.cell(row=d_total, column=8).value, 2) == _TOTAL_AMOUNT
    money = sheet.row_of(det, "合计金额", start=d_total + 1)
    assert round(det.cell(row=money, column=3).value, 2) == _TOTAL_AMOUNT
    assert det.cell(row=money, column=6).value == 5000.0
    # 两张表的合计必须一致——它们本来就是同一份取数
    assert det.cell(row=d_total, column=5).value == con.cell(row=total, column=4).value
    assert "一个工作簿两张表" in note and "明细.xlsx" in note
    conn.close()


def test_detail_subtotals_add_up_to_the_total(out_dir):
    conn = db.connect(":memory:")
    oid = _seed(conn)
    path, _missing, _note = exports_contract_xls.render_contract_xlsx(
        conn, oid, dict(_VALUES, detail_sheet="附（合同写汇总、明细挂逐片）"))
    det = openpyxl.load_workbook(str(path))["明细"]
    layout = sheet.locate(det, what="明细")
    subs = [det.cell(row=r, column=8).value
            for r in range(layout.group_row, layout.total_row)
            if str(det.cell(row=r, column=1).value or "").replace(" ", "") == "小计"]
    assert len(subs) == 3
    assert round(sum(subs), 2) == round(det.cell(row=layout.total_row, column=8).value, 2)
    conn.close()


def test_no_detail_sheet_when_there_is_nothing_piecewise_to_hang_on_it(out_dir):
    """只有合同价档（档位粒度）时没有逐片可挂：只出合同一张，别出一张空明细。"""
    import json

    conn = db.connect(":memory:")
    oid = _seed(conn, lines=[])
    conn.execute(
        "UPDATE contracts SET price_rows_json = ?, total_area_m2 = 189.3,"
        " total_amount = 70041.0 WHERE order_id = ?",
        (json.dumps([{"product_config": "10mm超白双银", "size_tier": "6米以内具体尺寸见料单",
                      "area_m2": 189.3, "unit_price": 370.0, "amount": 70041.0}]), oid))
    conn.commit()
    path, _missing, _note = exports_contract_xls.render_contract_xlsx(
        conn, oid, dict(_VALUES, detail_sheet="附（合同写汇总、明细挂逐片）"))
    assert openpyxl.load_workbook(str(path)).sheetnames == ["加工承揽合同"]
    conn.close()


def test_not_attaching_the_detail_lists_every_piece_in_the_contract(out_dir):
    conn = db.connect(":memory:")
    oid = _seed(conn)
    path, _missing, note = exports_contract_xls.render_contract_xlsx(
        conn, oid, dict(_VALUES, detail_sheet="不附（合同里直接逐片列）"))
    wb = openpyxl.load_workbook(str(path))
    assert wb.sheetnames == ["加工承揽合同"]
    text = _texts(wb.active)
    assert "3130" in text and sheet.SEE_DETAIL not in text
    assert "一个工作簿两张表" not in note
    conn.close()


def test_unknown_detail_choice_attaches_rather_than_drops_it(out_dir):
    """认不得的写法一律附——少一张明细，合同上那句「具体尺寸见明细」就指着一张不存在的纸。"""
    assert exports_contract_xls.wants_detail({}) is True
    assert exports_contract_xls.wants_detail({"detail_sheet": "随便写的"}) is True
    assert exports_contract_xls.wants_detail({"detail_sheet": "不附（合同里直接逐片列）"}) is False


# ---------------------------------------------------------------- 两种版式共用同一道闸门

def test_both_formats_share_one_price_gate():
    assert exports_contract_xls.require_price_permission is exports_contract.require_price_permission


# ---------------------------------------------------------------- 合同表单里选哪种版式

class _Host:
    """只为了调 FormFlowMixin 的生成方法的壳（那两个方法不碰 Qt）。"""

    from activity.form_flow import FormFlowMixin as _Mixin

    _render_contract = _Mixin._render_contract
    _render_order = _Mixin._render_order
    _FORMATS = _Mixin._FORMATS


class _Spec:
    def __init__(self, order_id, key="contract"):
        self.order_id = order_id
        self.key = key


@pytest.fixture
def real_db(monkeypatch, tmp_path):
    """让 `db.connect()`（不带路径）落到一个临时库——_render_contract 自己开库。"""
    path = tmp_path / "flow.db"
    monkeypatch.setattr(db, "default_db_path", lambda: path)
    conn = db.connect()
    oid = _seed(conn)
    conn.close()
    return oid


@pytest.mark.parametrize("choice, suffixes", [
    ("两份都出", [".xlsx", ".docx"]),
    ("加工承揽合同（Excel，逐片明细）", [".xlsx"]),
    ("大合同（Word，按配置汇总）", [".docx"]),
    ("", [".xlsx", ".docx"]),                    # 没选 / 认不得：两份都出，少出一份更糟
])
def test_form_choice_decides_which_formats_are_generated(out_dir, real_db, choice, suffixes):
    pytest.importorskip("docx")
    paths, note = _Host()._render_contract(_Spec(real_db), dict(_VALUES, doc_format=choice))
    assert [p.suffix for p in paths] == suffixes
    assert all(p.is_file() for p in paths)
    for kind in suffixes:
        assert ("【加工承揽合同】" if kind == ".xlsx" else "【大合同】") in note


def test_one_format_failing_does_not_take_the_other_down(out_dir, real_db, monkeypatch):
    pytest.importorskip("docx")
    monkeypatch.setattr(exports_contract, "find_template", lambda *a, **k: None)
    paths, note = _Host()._render_contract(_Spec(real_db), dict(_VALUES, doc_format="两份都出"))
    assert [p.suffix for p in paths] == [".xlsx"]
    assert "大合同没出成" in note and "找不到合同模板" in note


def test_a_long_product_name_gets_a_taller_row(out_dir):
    """产品名称那一行是整行合并 + 自动换行，而**合并格在 Excel 里不会自动撑高**。

    2026-09-17 用户报「产品名称过长，框过小，第二行被遮挡」。真实玻璃配置动辄
    60 个字（「19mm超白钢化均质+1.52SGP（透明）+…」），合并宽度约 92 个字符位只装得下一行，
    行高却是从模板那一行原样抄来的固定值——第二行就被裁掉，人看到的是半截产品名。
    合同与明细两张表用的是同一份渲染代码，所以两张都要撑开。
    """
    long_name = ("19mm超白钢化均质+1.52SGP（透明）+19mm超白钢化均质+1.52SGP（透明）"
                 "+19mm超白钢化均质，边部精磨，打3C标")
    conn = db.connect(":memory:")
    oid = _seed(conn, lines=[("10mm超白钢化", 500, 400, 1, 0.2, 100.0),
                             (long_name, 600, 500, 1, 0.3, 200.0)])
    path, _missing, _note = exports_contract_xls.render_contract_xlsx(conn, oid, _VALUES)
    conn.close()

    import openpyxl

    wb = openpyxl.load_workbook(path)
    for name in wb.sheetnames:
        ws = wb[name]
        short_h = long_h = None
        for row in ws.iter_rows():
            for cell in row:
                said = str(cell.value or "")
                if not said.startswith("产品名称："):
                    continue
                height = ws.row_dimensions[cell.row].height
                if long_name in said:
                    long_h = height
                else:
                    short_h = height
        assert short_h and long_h, f"{name}：两个分组行都该在"
        assert long_h > short_h * 1.4, (f"{name}：长名字那一行没撑开（{long_h} vs {short_h}），"
                                        "第二行会被裁掉")


def test_a_short_product_name_keeps_the_template_height(out_dir):
    """短名字一行装得下，就别动模板给的行高——**只加不减**，模板那份高度是排版留的。"""
    import openpyxl

    conn = db.connect(":memory:")
    oid = _seed(conn, lines=[("10mm超白钢化", 500, 400, 1, 0.2, 100.0)])
    path, _missing, _note = exports_contract_xls.render_contract_xlsx(conn, oid, _VALUES)
    conn.close()
    ws = openpyxl.load_workbook(path)["加工承揽合同"]
    tpl = openpyxl.load_workbook(str(TEMPLATE))["加工承揽合同"]
    row = _row_of(ws, "产品名称：")
    assert ws.row_dimensions[row].height == tpl.row_dimensions[7].height


# ---------------------------------------------------------------- 附 / 不附，两个选项

def _two_pieces() -> tuple[dict, dict]:
    """一单两片玻璃，两种版式各渲一次用。"""
    data = {
        "customer": "河北金昌达玻璃制品有限公司", "contract_no": "JX20260920001",
        "items": [
            {"product_config": "12mm超白钢化", "glass_no": "BL-01",
             "height_mm": 4653, "width_mm": 1736, "qty": 2, "unit_price": 570,
             "area_m2": 16.16, "amount": 9211.2},
            {"product_config": "12mm超白钢化", "glass_no": "BL-02",
             "height_mm": 3554, "width_mm": 1614, "qty": 3, "unit_price": 570,
             "area_m2": 17.21, "amount": 9809.7},
        ],
        "contract_extras": [],
    }
    return data, {"customer": data["customer"], "contract_no": data["contract_no"],
                  "requirements": "精磨四边"}


def test_with_detail_puts_the_pieces_on_a_second_sheet(tmp_path) -> None:
    """「附明细表」：合同那张按产品写汇总，逐片挂第二张《订货明细》。"""
    import openpyxl

    from bll.exports_contract_xls import render_contract_with_detail_sheet

    data, values = _two_pieces()
    out, _missing, note = render_contract_with_detail_sheet(
        data, values, out_path=tmp_path / "附.xlsx")
    wb = openpyxl.load_workbook(out)
    assert wb.sheetnames == ["加工承揽合同", "明细"], wb.sheetnames
    said = "".join(str(c.value) for r in wb["加工承揽合同"].iter_rows() for c in r if c.value)
    assert "具体尺寸见明细" in said
    assert "BL-01" not in said, "逐片编号应当在明细那张上，不在合同这张"
    assert "BL-01" in "".join(str(c.value) for r in wb["明细"].iter_rows() for c in r if c.value)
    assert "明细" in note


def test_without_detail_writes_everything_on_the_first_page(tmp_path) -> None:
    """**用户 2026-09-20 点名的那一半**：「不带就等于所有信息写第一页上」。"""
    import openpyxl

    from bll.exports_contract_xls import render_contract_flat_sheet

    data, values = _two_pieces()
    out, _missing, _note = render_contract_flat_sheet(
        data, values, out_path=tmp_path / "不附.xlsx")
    wb = openpyxl.load_workbook(out)
    assert wb.sheetnames == ["加工承揽合同"], "不附就只该有一张表"
    said = "".join(str(c.value) for r in wb["加工承揽合同"].iter_rows() for c in r if c.value)
    assert "BL-01" in said and "BL-02" in said, "逐片编号要直接写在第一页上"
    assert "具体尺寸见明细" not in said, "没有第二张表了，就别再让人去看明细"


def test_the_two_choices_are_both_offered_and_both_are_real_documents() -> None:
    """两条都要摆在格式页那个下拉里，而且都得是「整份文书」那一路。"""
    from bll.formats.any_export import DOC_LAYOUTS, _LAYOUT_ZH   # noqa: PLC2701
    from bll.formats.excel_layouts import available

    keys = {lay.key: lay for lay in available()}
    assert "contract" in keys and "contract_flat" in keys
    assert keys["contract"].ok and keys["contract_flat"].ok
    assert keys["contract"].template == keys["contract_flat"].template, "同一份模板"
    assert {"contract", "contract_flat"} <= set(DOC_LAYOUTS)
    assert "附" in _LAYOUT_ZH["contract"] and "不附" in _LAYOUT_ZH["contract_flat"]


def test_the_order_page_form_still_decides_for_itself(tmp_path) -> None:
    """**接单页那条路一个字没动**：它的 `detail_sheet` 由表单给，
    没给时仍然走「行数少就不附」那条自动判（2026-09-18 的口径）。"""
    from bll.exports_contract_xls import wants_detail

    assert wants_detail({"detail_sheet": "附"}) is True
    assert wants_detail({"detail_sheet": "不附"}) is False
    assert wants_detail({}, rows=1) is False, "没选过、又只有一行：不附"
    assert wants_detail({}, rows=9) is True


def test_every_renderer_named_in_the_table_really_exists() -> None:
    """`_SHEET_RENDERERS` 里写的是**模块名 + 函数名两个字符串**，`export_doc_with_layout`
    到点了才 importlib 取——名字打错了在这之前一个字都不会报，人点下去才炸成
    AttributeError（本仓反复吃过「写好了没人调用 = 这个功能不存在」的亏）。"""
    import importlib

    from bll.formats.any_export import _SHEET_RENDERERS   # noqa: PLC2701

    for key, (mod_name, fn_name) in _SHEET_RENDERERS.items():
        mod = importlib.import_module(mod_name)
        fn = getattr(mod, fn_name, None)
        assert callable(fn), f"版式 {key} 指着 {mod_name}.{fn_name}，取不到"


# ---------------------------------------------------------------- 本厂资料（2026-09-28）
# 用户：「这个软件不只是给锦绣前程用的，注意写死的内容的边界，不能影响到别的公司使用」，
# 随后拍板「现在就做」：模板上的厂名、地址、电话、收款户头、诉讼法院按公司下发。

_OTHER = {"name": "某某玻璃科技有限公司", "address": "某省某市某区某路 1 号", "phone": "010-12345678",
          "bank_name": "某某银行某某支行", "bank_account": "6222 0000 1111 2222",
          "bank_code": "102100000001", "court": "某某市某区人民法院"}


def test_the_template_itself_names_no_factory():
    """模板随安装包发给每一家：上面一个字都不许有原版那家厂的名字与户头，本厂那几格是占位格。"""
    text = _texts(_sheet(TEMPLATE))
    for word in ("锦绣", "沧州", "青县", "0317-5281158", "5380 1201", "313143205386"):
        assert word not in text, word
    for key in ("company_name", "company_address", "company_phone", "company_bank_name",
                "company_bank_account", "company_bank_code", "company_court"):
        assert "{{" + key + "}}" in text, key


def test_another_factory_gets_its_own_name_and_account(out_dir, monkeypatch):
    """换一家厂：合同抬头、落款、收款户头、诉讼法院都是它自己的，锦绣前程一个字都不出现。"""
    from bll import company

    monkeypatch.setattr(company, "load_company_config", lambda: dict(_OTHER))
    conn = db.connect(":memory:")
    oid = _seed(conn)
    path, missing, _note = exports_contract_xls.render_contract_xlsx(conn, oid, _VALUES)
    text = _texts(_sheet(path))
    assert "某某玻璃科技有限公司加工承揽合同" in text
    assert "供方：   单  位：某某玻璃科技有限公司" in text
    assert "地  址：某省某市某区某路 1 号" in text and "电  话：010-12345678" in text
    assert "开户行：某某银行某某支行" in text and "账  号：6222 0000 1111 2222" in text
    assert "可向某某市某区人民法院起诉" in text
    for word in ("锦绣", "沧州", "青县", "0317-5281158"):
        assert word not in text, word
    assert not any("本厂资料" in m for m in missing), missing
    conn.close()


def test_without_a_profile_the_factory_cells_stay_blank_and_say_so(out_dir, monkeypatch):
    """没有本厂资料：厂名、户头那几格空着（**不拿任何一家顶上**），诉讼法院写对哪家都成立的那句，
    并在缺项里说清缺了哪几格（2026-09-28 铁律 12：只说缺了什么，不再接怎么取回来）。"""
    from bll import company

    monkeypatch.setattr(company, "load_company_config", lambda: {})
    conn = db.connect(":memory:")
    oid = _seed(conn)
    path, missing, _note = exports_contract_xls.render_contract_xlsx(conn, oid, _VALUES)
    ws = _sheet(path)
    text = _texts(ws)
    assert ws["A2"].value == "加工承揽合同"
    assert "可向供方所在地人民法院起诉" in text
    assert "{{" not in text
    said = next(m for m in missing if "本厂资料" in m)
    assert "本厂资料里没有" in said and "厂名" in said and "账号" in said
    assert "刷新配置" not in said
    assert "供方所在地人民法院" in said
    conn.close()


def test_a_wrapped_project_name_is_printed_once() -> None:
    """原件格子里折了行的项目名称：结构化那一格并成一行，加工要求里那一行连同折下来的续行一起摘
    （2026-10-14 真跑：续行在加工要求里印了两遍）。"""
    from bll.exports_piece_sheet import build_requirements

    values = {"project_name": "北京某某项目\nA地块幕墙",
              "requirements": "项目名称：北京某某项目\nA地块幕墙\n1、钢化\n2、精磨四边"}
    text, real = build_requirements({}, values)
    assert real
    assert text.splitlines()[:3] == ["项目名称：北京某某项目 A地块幕墙", "1、钢化", "2、精磨四边"], text
    assert text.count("A地块幕墙") == 1
