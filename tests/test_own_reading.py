"""自家导出的单据自带读法（`bll/formats/own_reading`，2026-12-16 用户选「导出时自带读法」）。

钉住：合同（带 / 不带明细）、订单、对账单、外协单照随包模板各出一份，读回来**一问不问模型**，逐片、附加计费、合计、定金余款、
抬头字段与出单那份数据一致；改一格玻璃的数照读；插了行、改了合计那一行、删掉属性、版本认不得 —— 都照旧问模型；
公式格补值（`xlsx_cache.fill_cached_values`）之后属性还在；属性里不含客户名、价。
"""

from __future__ import annotations

import json
import zipfile

import pytest

pytest.importorskip("openpyxl")
pytestmark = pytest.mark.usefixtures("jx_company")

_CUSTOMER = "天津保建节能玻璃有限公司"
_PROJECT = "滨海新区二期幕墙"


def _items() -> list[dict]:
    return [
        {"product_config": "8mm超白钢化", "glass_no": "C1", "height_mm": 2000, "width_mm": 1000, "qty": 2,
         "area_m2": 4.0, "unit_price": 150, "amount": 600.0},
        {"product_config": "8mm超白钢化", "glass_no": "C2", "height_mm": 1500, "width_mm": 1200, "qty": 1,
         "area_m2": 1.8, "unit_price": 150, "amount": 270.0},
        {"product_config": "10mm白玻钢化", "glass_no": "D1", "height_mm": 2400, "width_mm": 1500, "qty": 3,
         "area_m2": 10.8, "unit_price": 120, "amount": 1296.0},
    ]


def _data(**over) -> dict:
    data = {
        "customer": _CUSTOMER, "contract_no": "JX20261216001", "project_name": _PROJECT,
        "order_date": "2026-12-10", "delivery_date": "2026-12-20",
        "items": _items(),
        "contract_extras": [{"name": "打孔", "qty": 3, "unit": "个", "unit_price": 30, "amount": 90.0},
                            {"name": "运费", "qty": 1, "unit": "项", "amount": 500.0}],
        "total_qty": 6, "total_area": 16.6, "total_amount": 2756.0, "deposit": 1000.0,
        "requirements": "精磨四边。\n成品质量符合国标。",
    }
    data.update(over)
    return data


def _values(**over) -> dict:
    values = {"delivery_mode": "甲方自提", "customer": _CUSTOMER}
    values.update(over)
    return values


class _Spy:
    """问模型的替身：记下被问了几次，答「什么都没认出」。"""

    def __init__(self):
        self.calls = 0

    def __call__(self, prompt: str) -> dict:
        self.calls += 1
        return {"tables": [], "items": []}


def _read(path, **kw):
    from bll.formats import column_map

    spy = _Spy()
    got = column_map.read_material(path, ask=spy, ask_rows=spy, **kw)
    return got, spy


def _prop(path) -> str:
    from bll.formats.own_reading import _prop as prop

    return prop(path)


def _lines(got) -> list[tuple]:
    return [(ln.glass_no, ln.height_mm, ln.width_mm, ln.qty, ln.unit_price, ln.amount)
            for s in got.ml.sheets for ln in s.lines]


_WANT_LINES = [("C1", 2000, 1000, 2, 150, 600), ("C2", 1500, 1200, 1, 150, 270), ("D1", 2400, 1500, 3, 120, 1296)]


def test_a_flat_contract_reads_back_without_asking_the_model(tmp_path):
    from bll import exports_contract_xls as cx
    from bll.parsers.xls_contract import parse_contract
    from bll.rules.contract_diff import read_contract

    path, _missing, _note = cx.render_contract_flat_sheet(_data(), _values(), out_path=tmp_path / "合同.xlsx")
    got, spy = _read(path, tiers=True)
    assert spy.calls == 0 and got.own and got.ok, (got.why, got.problem)
    assert got.doc == "合同"
    assert _lines(got) == _WANT_LINES
    sr = got.reads[0]
    assert (sr.total_qty, sr.total_area_m2, sr.total_amount) == (6, 16.6, 2756)
    assert sr.deposit == 1000 and sr.balance_due == 1756
    fees = {f.name: (f.qty, f.unit, f.unit_price, f.amount) for f in sr.fees}
    assert fees == {"打孔": (3, "个", 30, 90), "运费": (None, "", None, 500)}
    f = sr.fields
    assert f["customer"] == _CUSTOMER and f["project_name"] == _PROJECT
    assert f["supplier"] == "锦绣前程玻璃有限责任公司"
    assert "2026" in f["order_date"] and "2026" in f["delivery_date"]
    assert "精磨四边" in f["requirements"] and "备注" in f["terms"]

    contract = parse_contract(str(path))
    assert contract.pickup_method == "自提" and contract.supplier and contract.project_name == _PROJECT
    doc = read_contract(str(path))
    assert doc.ok and len(doc.pieces) == 3 and doc.head["customer"] == _CUSTOMER


def test_a_contract_with_its_detail_sheet_reads_both_sheets_without_asking(tmp_path):
    from bll import exports_contract_xls as cx

    path, _missing, _note = cx.render_contract_with_detail_sheet(_data(), _values(), out_path=tmp_path / "合同明细.xlsx")
    got, spy = _read(path)
    assert spy.calls == 0 and got.own and got.ok, (got.why, got.problem)
    assert _lines(got) == _WANT_LINES
    tiers, spy2 = _read(path, tiers=True)
    assert spy2.calls == 0 and tiers.own
    tier_rows = [t for sr in tiers.reads for t in sr.tiers]
    assert [(t[0], t[3]) for t in tier_rows] == [("8mm超白钢化", 150), ("10mm白玻钢化", 120)]


def test_an_order_reads_back_without_asking(tmp_path):
    from bll import exports_order_xls

    path, _missing, _note = exports_order_xls.render_order_sheet(_data(), _values(), out_path=tmp_path / "订单.xlsx")
    got, spy = _read(path)
    assert spy.calls == 0 and got.own and got.ok, (got.why, got.problem)
    assert got.doc == "订单" and _lines(got) == _WANT_LINES
    sr = got.reads[0]
    assert sr.total_amount == 2756 and sr.deposit == 1000 and sr.balance_due == 1756
    assert sr.fields["customer"] == _CUSTOMER and sr.fields["project_name"] == _PROJECT


def test_a_statement_reads_its_deposit_and_balance_out_of_the_closing_sentence(tmp_path):
    from bll import exports_statement_xls

    data = _data(items=[{**it, "area_m2": None, "amount": None} for it in _items()],
                 contract_extras=[{"name": "运费", "amount": 500}], deposit=1000)
    path, _missing, _note = exports_statement_xls.render_statement_sheet(data, {}, out_path=tmp_path / "对账单.xlsx")
    got, spy = _read(path)
    assert spy.calls == 0 and got.own and got.ok, (got.why, got.problem)
    assert got.doc == "对账单" and [ln[:4] for ln in _lines(got)] == [w[:4] for w in _WANT_LINES]
    sr = got.reads[0]
    # 合计行是公式、没存算好的值（对账单原本就这样）：合计认结语里那一句
    assert sr.deposit == 1000 and sr.balance_due is not None and sr.total_amount is not None
    assert abs(sr.total_amount - sr.deposit - sr.balance_due) < 0.01
    assert sr.fields["customer"] == _CUSTOMER and sr.fields["supplier"]


def test_an_outsource_sheet_reads_back_without_asking(tmp_path):
    from bll import exports_outsource_xls

    data = {"items": [{k: it[k] for k in ("product_config", "glass_no", "height_mm", "width_mm", "qty", "unit_price")}
                      for it in _items()],
            "extras": [{"name": "磨边", "price": "5元/米", "amount": 40}]}
    values = {"outsourcer": "某某加工厂", "order_date": "2026-12-10", "delivery_date": "2026-12-15",
              "requirements": "四边精磨"}
    path, _missing, _note = exports_outsource_xls.render_outsource_sheet(data, values, out_path=tmp_path / "外协单.xlsx")
    got, spy = _read(path)
    assert spy.calls == 0 and got.own and got.ok, (got.why, got.problem)
    assert [ln[:5] for ln in _lines(got)] == [w[:5] for w in _WANT_LINES]
    assert [ln.product_config for s in got.ml.sheets for ln in s.lines] == ["8mm超白钢化", "8mm超白钢化", "10mm白玻钢化"]
    assert got.reads[0].total_qty == 6


def test_the_property_survives_the_cached_values_and_carries_no_content(tmp_path):
    from bll import exports_contract_xls as cx

    path, _missing, _note = cx.render_contract_flat_sheet(_data(), _values(), out_path=tmp_path / "合同.xlsx")
    with zipfile.ZipFile(path) as z:
        sheet = next(n for n in z.namelist() if n.startswith("xl/worksheets/sheet"))
        assert b"<f>" in z.read(sheet) and b"<v>" in z.read(sheet), "公式格补了值"
    raw = _prop(path)
    data = json.loads(raw)
    assert data["v"] == 1 and data["doc"] == "合同"
    for secret in (_CUSTOMER, _PROJECT, "锦绣前程", "2756", "1756", "精磨"):
        assert secret not in raw, secret


def _tampered(path, tmp_path, change) -> object:
    from openpyxl import load_workbook

    wb = load_workbook(str(path))
    change(wb.active)
    out = tmp_path / f"改过_{path.name}"
    wb.save(str(out))
    return out


def _row_of(ws, text: str) -> int:
    return next(c.row for line in ws.iter_rows() for c in line if isinstance(c.value, str) and c.value.startswith(text))


def test_a_changed_piece_still_reads_by_the_stamp(tmp_path):
    from bll import exports_order_xls

    path, _m, _n = exports_order_xls.render_order_sheet(_data(), _values(), out_path=tmp_path / "订单.xlsx")

    def wider(ws):
        r = next(c.row for line in ws.iter_rows() for c in line if c.value == "C2")
        ws.cell(row=r, column=4).value = 1300

    got, spy = _read(_tampered(path, tmp_path, wider))
    assert spy.calls == 0 and got.own
    assert [ln.width_mm for s in got.ml.sheets for ln in s.lines] == [1000, 1300, 1500]


@pytest.mark.parametrize("change", [
    pytest.param(lambda ws: setattr(ws.cell(row=_row_of(ws, "合"), column=1), "value", "合计（含运费）"), id="total-label"),
    pytest.param(lambda ws: setattr(ws.cell(row=ws.max_row + 1, column=1), "value", "附注：另加两片"), id="added-row"),
    pytest.param(lambda ws: setattr(ws.cell(row=2, column=1), "value", "客户名称：别家"), id="head-field"),
], )
def test_a_changed_row_falls_back_to_asking_the_model(tmp_path, change):
    from bll import exports_order_xls

    path, _m, _n = exports_order_xls.render_order_sheet(_data(), _values(), out_path=tmp_path / "订单.xlsx")
    got, spy = _read(_tampered(path, tmp_path, change))
    assert spy.calls > 0 and not got.own


def test_no_property_or_an_unknown_version_asks_the_model(tmp_path):
    from bll import exports_order_xls
    from bll.formats.own_reading import PROP

    path, _m, _n = exports_order_xls.render_order_sheet(_data(), _values(), out_path=tmp_path / "订单.xlsx")

    def drop(ws):
        del ws.parent.custom_doc_props[PROP]

    got, spy = _read(_tampered(path, tmp_path, drop))
    assert spy.calls > 0 and not got.own

    def bump(ws):
        from openpyxl.packaging.custom import StringProperty

        props = ws.parent.custom_doc_props
        data = json.loads(props[PROP].value)
        del props[PROP]
        props.append(StringProperty(name=PROP, value=json.dumps({**data, "v": 99})))

    got, spy = _read(_tampered(path, tmp_path, bump))
    assert spy.calls > 0 and not got.own


# ---------------------------------------------------------------- Word 大合同（2026-12-16 第四笔 B3，用户选「大合同也自带读法」）

def _big(tmp_path, monkeypatch, jx_company, mode: str = "乙方送货"):
    import copy

    from bll import company
    from bll import exports_big_contract as big

    prof = copy.deepcopy(jx_company)
    prof["word_court"] = "某某市某县人民法院"
    monkeypatch.setattr(company, "load_company_config", lambda: copy.deepcopy(prof))
    data = _data(contract_extras=[], total_amount=2166.0)
    out, _m, _n = big.render_big_contract(data, {"customer": _CUSTOMER, "delivery_mode": mode, "price_terms": "一口价",
                                                 "requirements": data["requirements"]}, out_path=tmp_path / "大合同.docx")
    return out


def test_our_word_big_contract_reads_back_without_asking(tmp_path, monkeypatch, jx_company):
    """尺寸「2000*1000」一格先高后宽照读法读（原先按大合同表头那两个词写死，没定「照书写先后」规则的厂读不出）；
    需方、提货方式、合计、加工要求都照读法；属性里不放客户名。"""
    from bll.formats import column_map
    from bll.rules.contract_diff import read_contract

    out = _big(tmp_path, monkeypatch, jx_company)
    assert _prop(out) and _CUSTOMER not in _prop(out) and _PROJECT not in _prop(out)
    spy = _Spy()
    monkeypatch.setattr(column_map, "ask_model", spy)
    doc = read_contract(str(out))
    assert spy.calls == 0, doc.notes
    assert [(p.product, p.height, p.width, p.qty, p.unit_price) for p in doc.pieces] == [
        ("8mm超白钢化", 2000, 1000, 2, 150), ("8mm超白钢化", 1500, 1200, 1, 150), ("10mm白玻钢化", 2400, 1500, 3, 120)]
    assert doc.head["customer"] == _CUSTOMER and doc.head["pickup_method"] == "送货"
    assert doc.totals["合计金额"] == 2166
    assert any("精磨四边" in x for x in doc.requirements)
    assert not doc.guessed


def test_a_changed_word_big_contract_asks_the_model(tmp_path, monkeypatch, jx_company):
    """表头改过（员工改了一格）：读法核不上，照旧问模型。"""
    from docx import Document

    from bll.formats import column_map
    from bll.rules.contract_diff import read_contract

    out = _big(tmp_path, monkeypatch, jx_company, mode="甲方自提")
    d = Document(str(out))
    cell = next(c for row in d.tables[0].rows for c in row.cells if c.text.strip() == "产品结构配置")
    cell.paragraphs[0].runs[0].text = "产品配置"
    for run in cell.paragraphs[0].runs[1:]:
        run.text = ""
    d.save(str(out))
    spy = _Spy()
    monkeypatch.setattr(column_map, "ask_model", spy)
    read_contract(str(out))
    assert spy.calls > 0
