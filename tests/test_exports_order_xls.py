"""「导出订单」= 《锦绣前程玻璃有限责任公司订单》（bll/exports_order_xls.py，2026-09-14）。

用户拍板「**导出订单和导出合同是两回事，应该有两个键**」——在这之前「导出订单」出的其实是
合同，名字和产物对不上。这一份锁的是**订单**那一种单据：

- 模板 = 原版 `docs/订单.xls` 只换要填的格为占位符；**原版预印的那个制单人姓名不许留**；
- 表体列位与合同**不一样**（多一个「序号」列、尺寸是两行表头、面积那列叫「平方米」），
  所以列位一律按表头文字认（公共件 bll/exports_piece_sheet）；
- 表尾「合计金额 / 预付订金 / 应付余额」的数字写在标签**右边那一格**，算不出就空着不写 0；
- 「加工要求」栏 = 项目名称 + 加工要求原文 + 下单信息表里答了的项；
- 看价权限门控；生成后登记为交付物；
- 与合同是**两条路**：表单不同、模板不同、产物文件名不同。
"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll import exports, exports_contract, exports_order_xls  # noqa: E402
from bll import exports_piece_sheet as sheet  # noqa: E402
from bll.store import db, order_ops  # noqa: E402

openpyxl = pytest.importorskip("openpyxl")
xlrd = pytest.importorskip("xlrd")

#: 这些用例是照锦绣前程的单据写的：本厂资料一律用那一份（2026-09-28 起抬头的厂名按公司下发）
pytestmark = pytest.mark.usefixtures("jx_company")

TEMPLATE = ROOT / "templates" / "订单.xlsx"
ORIGINAL = ROOT / "docs" / "订单.xls"

_LINES = [
    ("6+1.52PVB+6钢化夹胶", 3130, 1415, 2, 8.8579, 210.0),
    ("6+1.52PVB+6钢化夹胶", 2980, 1415, 4, 16.8668, 210.0),
    ("8+12A+8中空钢化", 2400, 1500, 6, 21.6, 165.0),
    ("19mm超白钢化", 3000, 1500, 2, 9.0, 460.0),
]
_TOTAL_QTY = 14
_TOTAL_AREA = 56.3247
_TOTAL_AMOUNT = 13106.19

_VALUES = {
    "customer": "山东冠鲁建设有限公司", "project_name": "一期幕墙",
    "order_date": "2026-09-05", "delivery_date": "2026-09-30", "deposit_wan": "5000",
    "salesman": "李明", "preparer": "王小二",
    "edge": "精磨", "temper": "全钢", "packaging": "标准木箱", "requirements": "此单价含税。",
}


def _seed(conn, lines=_LINES):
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


@pytest.fixture
def out_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(exports, "export_root", lambda: tmp_path / "exports")
    return tmp_path / "exports"


# ---------------------------------------------------------------- 模板

def test_template_is_the_order_not_the_contract():
    assert TEMPLATE.is_file(), "templates/订单.xlsx 要进 git（tools/make_xls_templates.py 生成）"
    ws = _sheet(TEMPLATE)
    text = _texts(ws)
    # 抬头是「<厂名>订单」，厂名按公司下发（2026-09-28）——模板上一个字都不留原版那家厂的名字
    assert "{{company_name}}订单" in text and "锦绣" not in text
    # 订单**没有**合同那一套：不是要双方盖章的合同
    assert "加工承揽合同" not in text
    assert "请核对规格" not in text and "供方：" not in text
    for key in ("customer", "order_date", "delivery_date", "salesman", "preparer", "requirements"):
        assert "{{" + key + "}}" in text, key
    # 原版预印的样例值一个都不许留
    assert "张浩雨" not in text, "原版模板上那个制单人姓名留在模板里了"
    assert "2026 年 月 日" not in text
    total = _row_of(ws, "合计")
    assert [ws.cell(row=total, column=c).value for c in (5, 6, 8)] == [None, None, None]
    sum_row = _row_of(ws, "合计金额")
    assert [ws.cell(row=sum_row, column=c).value for c in (3, 6, 9)] == [None, None, None]


def test_template_trims_the_junk_columns_of_the_original():
    """原版 `订单.xls` 的 ncols 是 251（后面全是空格子，只是被谁选中过）。

    照 ncols 搬过去，模板就成了 251 列宽、print_area 拉到 IQ89，打出来是一堆空白页。
    """
    ws = _sheet(TEMPLATE)
    assert ws.max_column == 10 and ws.max_row == 19
    assert ws.print_area in ("'订单'!$A$1:$J$19", "$A$1:$J$19")


def test_template_keeps_the_original_clauses():
    if not ORIGINAL.is_file():
        pytest.skip("docs/订单.xls 不进 git（真实空白单据）")
    text = _texts(_sheet(TEMPLATE))
    src = xlrd.open_workbook(str(ORIGINAL)).sheet_by_index(0)
    note = str(src.cell_value(15, 0))
    assert note.strip() and note.strip() in text, "订单上那句质量说明要一字不动"


# ---------------------------------------------------------------- 列位按表头文字认

def test_layout_finds_the_order_columns_including_seq():
    layout = sheet.locate(_sheet(TEMPLATE), what="订单")
    assert layout.cols["seq"] == 1 and layout.cols["glass_no"] == 2
    assert layout.cols["height"] == 3 and layout.cols["width"] == 4
    assert layout.cols["qty"] == 5 and layout.cols["area"] == 6
    assert layout.cols["unit_price"] == 7 and layout.cols["amount"] == 8
    assert layout.block_col == 9                        # 备注 / 加工要求那一栏
    assert layout.group_row == 5


# ---------------------------------------------------------------- 渲染

def test_render_fills_the_order_in_place(out_dir):
    conn = db.connect(":memory:")
    oid = _seed(conn)
    path, missing, note = exports_order_xls.render_order_xlsx(conn, oid, _VALUES)
    assert path.is_file() and path.parent == out_dir
    from bll import clock
  # 缺省产物名：日期 + 客户 + 项目 + 单据（2026-11-05 规则「输出文件命名规则」写进程序）
    assert path.name.startswith(clock.today_str().replace("-", "") + "山东冠鲁建设有限公司") and path.name.endswith("订单.xlsx")
    assert missing == [], missing
    ws = _sheet(path)
    text = _texts(ws)
    assert "{{" not in text and "未提供" not in text and "None" not in text
    assert "客户名称：山东冠鲁建设有限公司" in text
    assert "订货日期：2026 年 09 月 05 日" in text
    assert "交货日期：2026 年 09 月 30 日" in text
    assert "业务经理：李明" in text and "制单人：王小二" in text
    assert "张浩雨" not in text
    # 表体：三种配置三行分组行，四行明细；序号 1..4 连着排（分组行不占号）
    assert text.count("产品名称：") == 3
    layout = sheet.locate(ws, what="订单")
    seqs = [ws.cell(row=r, column=1).value for r in range(layout.group_row, layout.total_row)]
    assert [s for s in seqs if isinstance(s, int)] == [1, 2, 3, 4]
    total = _row_of(ws, "合计")
    assert ws.cell(row=total, column=5).value == _TOTAL_QTY
    assert round(ws.cell(row=total, column=6).value, 4) == _TOTAL_AREA
    assert round(ws.cell(row=total, column=8).value, 2) == _TOTAL_AMOUNT
    # 合计金额 / 预付订金 / 应付余额：数字在标签右边那一格
    sum_row = _row_of(ws, "合计金额")
    assert round(ws.cell(row=sum_row, column=3).value, 2) == _TOTAL_AMOUNT
    assert ws.cell(row=sum_row, column=6).value == 5000.0
    assert round(ws.cell(row=sum_row, column=9).value, 2) == round(_TOTAL_AMOUNT - 5000, 2)
    # 加工要求栏
    block = ws.cell(row=layout.group_row, column=9).value
    assert "项目名称：一期幕墙" in block and "此单价含税。" in block
    assert "磨边：精磨" in block and "包装：标准木箱" in block
    assert "胶片类型" not in block
    assert "已按模板「订单.xlsx」生成" in note and "3 个产品 / 4 行明细" in note
    row = conn.execute("SELECT doc_kind, order_id FROM files WHERE src_path = ?",
                       (str(path),)).fetchone()
    assert row["doc_kind"] == "export" and row["order_id"] == oid
    conn.close()


def test_render_leaves_blanks_instead_of_zeros_and_reports_them(out_dir):
    conn = db.connect(":memory:")
    oid = _seed(conn)
    conn.execute("UPDATE material_lines SET unit_price = NULL, amount = NULL WHERE seq = 2")
    conn.commit()
    path, missing, _note = exports_order_xls.render_order_xlsx(conn, oid, {})
    ws = _sheet(path)
    text = _texts(ws)
    assert "{{" not in text and "None" not in text and "张浩雨" not in text
    total = _row_of(ws, "合计")
    assert ws.cell(row=total, column=8).value is None
    sum_row = _row_of(ws, "合计金额")
    assert [ws.cell(row=sum_row, column=c).value for c in (3, 6, 9)] == [None, None, None]
    joined = "；".join(missing)
    assert "1 行的金额" in joined and "合计金额" in joined
    assert "预付订金" in joined and "应付余额" in joined
    assert "订单上空着的" in joined
    conn.close()


def test_preparer_falls_back_but_never_keeps_someone_elses_name(out_dir, monkeypatch):
    conn = db.connect(":memory:")
    oid = _seed(conn)
    monkeypatch.setattr("bll.exports_order.load_company_config",
                        lambda: {"default_agent": "张三"})
    path, _missing, _note = exports_order_xls.render_order_xlsx(
        conn, oid, dict(_VALUES, preparer=""))
    text = _texts(_sheet(path))
    assert "制单人：张三" in text and "张浩雨" not in text
    conn.close()


def test_preparer_is_never_a_login_id_or_the_word_for_this_machine(out_dir, monkeypatch):
    """单机模式下登录名是「本机」，公司账号是 czzhy 这种：都不是人名，不印（2026-10-14 真跑查出「制单人：本机」）。"""
    from bll.auth import service

    conn = db.connect(":memory:")
    oid = _seed(conn)
    monkeypatch.setattr("bll.exports_order.load_company_config", lambda: {})
    monkeypatch.setattr(service, "display_name", lambda cfg=None: "")
    path, _missing, _note = exports_order_xls.render_order_xlsx(conn, oid, dict(_VALUES, preparer=""))
    text = _texts(_sheet(path))
    assert "本机" not in text and "制单人：张浩雨" not in text
    monkeypatch.setattr(service, "display_name", lambda cfg=None: "李群")
    path, _missing, _note = exports_order_xls.render_order_xlsx(conn, oid, dict(_VALUES, preparer=""))
    assert "制单人：李群" in _texts(_sheet(path))
    conn.close()


def test_generated_order_can_be_read_back_by_our_own_parser(out_dir):
    """自己出的订单自己还能读回来——`bll/parsers/piece_table` 本来就认这张表。"""
    from bll.parsers.piece_table import find_piece_table

    conn = db.connect(":memory:")
    oid = _seed(conn)
    path, _missing, _note = exports_order_xls.render_order_xlsx(conn, oid, _VALUES)
    conn.close()

    table = find_piece_table(xlrd.open_workbook(str(path)).sheet_by_index(0))
    assert table is not None, "自己出的订单，自己的解析器认不出来"
    assert len(table.rows) == len(_LINES)
    assert [r.product_config for r in table.rows] == [line[0] for line in _LINES]
    assert [r.height_mm for r in table.rows] == [float(line[1]) for line in _LINES]
    assert [r.qty for r in table.rows] == [line[3] for line in _LINES]
    assert table.total_qty == _TOTAL_QTY


def test_price_permission_gates_the_export(monkeypatch, out_dir):
    conn = db.connect(":memory:")
    oid = _seed(conn)
    monkeypatch.setattr(exports_order_xls, "require_price_permission",
                        lambda: (_ for _ in ()).throw(PermissionError("当前账号没有查看价格的权限")))
    with pytest.raises(PermissionError):
        exports_order_xls.render_order_xlsx(conn, oid, _VALUES)
    conn.close()


def test_order_shares_the_one_price_gate_with_the_contracts():
    assert exports_order_xls.require_price_permission is exports_contract.require_price_permission


def test_no_detail_at_all_is_refused_in_chinese(out_dir):
    conn = db.connect(":memory:")
    oid = _seed(conn, lines=[])
    with pytest.raises(ValueError) as exc:
        exports_order_xls.render_order_xlsx(conn, oid, _VALUES)
    assert "既没有料单明细" in str(exc.value)
    conn.close()


# ---------------------------------------------------------------- 订单与合同是两条路

def test_the_order_form_exists_and_is_not_the_contract_form():
    from bll.config import load_forms_config

    cfg = load_forms_config() or {}
    assert "order" in cfg and "contract" in cfg, "config/forms.yaml 里订单与合同各一张表单"
    order_keys = {f["key"] for g in cfg["order"]["groups"] for f in g["fields"]}
    contract_keys = {f["key"] for g in cfg["contract"]["groups"] for f in g["fields"]}
    # 合同才有的项一个都不该出现在订单表单里
    for key in ("doc_format", "contract_no", "delivery_mode", "deposit_days", "payment_terms",
                "order_signer", "acceptor", "customer_rep", "customer_bank"):
        assert key in contract_keys and key not in order_keys, key
    # 订单才有的项
    assert {"salesman", "preparer"} <= order_keys
    # 下单信息那一组两张表共用同一份定义（YAML 锚点），别各写各的
    assert {"edge", "temper", "packaging", "requirements"} <= (order_keys & contract_keys)


def test_form_flow_routes_the_order_form_to_the_order_renderer(monkeypatch, tmp_path, out_dir):
    from activity.form_flow import FormFlowMixin

    class _Host:
        _render_order = FormFlowMixin._render_order

    class _Spec:
        key = "order"

        def __init__(self, order_id):
            self.order_id = order_id

    path_db = tmp_path / "flow.db"
    monkeypatch.setattr(db, "default_db_path", lambda: path_db)
    conn = db.connect()
    oid = _seed(conn)
    conn.close()

    paths, note = _Host()._render_order(_Spec(oid), _VALUES)
    assert [p.suffix for p in paths] == [".xlsx"]
    assert paths[0].name.endswith("订单.xlsx")
    assert "订单.xlsx" in note


def test_a_long_product_name_gets_a_taller_row_on_the_order(out_dir):
    """订单那张也一样：产品名称整行合并 + 自动换行，合并格不会自己撑高。

    用户 2026-09-17 点名「不管是出合同还是出订单」都有这个毛病，所以两张表各锁一条。
    """
    import openpyxl

    long_name = ("19mm超白钢化均质+1.52SGP（透明）+19mm超白钢化均质+1.52SGP（透明）"
                 "+19mm超白钢化均质，边部精磨，打3C标")
    conn = db.connect(":memory:")
    oid = _seed(conn, lines=[("10mm超白钢化", 500, 400, 1, 0.2, 100.0),
                             (long_name, 600, 500, 1, 0.3, 200.0)])
    path, _missing, _note = exports_order_xls.render_order_xlsx(conn, oid, _VALUES)
    conn.close()

    ws = openpyxl.load_workbook(path).active
    short_h = long_h = None
    for row in ws.iter_rows():
        for cell in row:
            said = str(cell.value or "")
            if not said.startswith("产品名称"):
                continue
            if long_name in said:
                long_h = ws.row_dimensions[cell.row].height
            else:
                short_h = ws.row_dimensions[cell.row].height
    assert short_h and long_h, "两个分组行都该在"
    assert long_h > short_h * 1.4, f"长名字那一行没撑开（{long_h} vs {short_h}）"


def test_the_title_is_whichever_factory_is_using_it(out_dir, monkeypatch):
    """抬头「<厂名>订单」按本厂资料填（2026-09-28）：锦绣前程那份填出来与原先一字不差，
    换一家厂就是它自己的名字；没有本厂资料就只写「订单」并说清缺了厂名。"""
    from bll import company

    conn = db.connect(":memory:")
    oid = _seed(conn)
    path, _missing, _note = exports_order_xls.render_order_xlsx(
        conn, oid, _VALUES, out_path=out_dir / "jx.xlsx")
    assert _sheet(path)["A1"].value == "锦绣前程玻璃有限责任公司订单"

    monkeypatch.setattr(company, "load_company_config", lambda: {"name": "某某玻璃科技有限公司"})
    path, _missing, _note = exports_order_xls.render_order_xlsx(
        conn, oid, _VALUES, out_path=out_dir / "other.xlsx")
    assert _sheet(path)["A1"].value == "某某玻璃科技有限公司订单"

    monkeypatch.setattr(company, "load_company_config", lambda: {})
    path, missing, _note = exports_order_xls.render_order_xlsx(
        conn, oid, _VALUES, out_path=out_dir / "none.xlsx")
    assert _sheet(path)["A1"].value == "订单"
    assert any("本厂资料里没有厂名" in m for m in missing), missing
    conn.close()
