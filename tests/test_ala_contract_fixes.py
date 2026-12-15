"""照 ALA 那一单（2026-10-16 用户「跟着 pdf 和员工出的合同，审核明言大脑出的合同」）修的几处程序口径。

- 合同的订货时间填开单当天：本厂资料 `contract_wording.order_date_today`，代码缺省不开（别的厂照原件的日期）；
  管加工承揽合同（附 / 不附明细）与订单（2026-10-19 比对组组7 起），对账单照旧；
- 认中空：「16A黑色铝条(结)」这种写法里原先那五个词一个都没有，那一单没被认成中空；词表并进来不替换；
- 不附明细的合同（layout_key 是 contract_flat）原先没贴加工要求末尾那段固定话术；
- 编号格写两行（编号下面一行写半径「R3256」）时行高跟着加，不然第二行被裁掉。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from tests.every_row import every_row

ALA_CONFIG = ("(8C半钢弯钢+3.04PVB(透明)+8QDE11-58(T)半钢弯钢)+16A黑色铝条(结)"
              "+(10C半钢弯钢+3.04PVB(透明)+10C半钢弯钢)")


def _obj(order_date="2026.10.12") -> dict:
    return {"customer": "青岛锦绣前程节能玻璃有限公司", "order_date": order_date,
            "items": [{"product_config": "8mm超白弯半钢化", "glass_no": "Z2-FF-OC-GL01-040",
                       "height_mm": 3858, "width_mm": 1815, "qty": 1}],
            "requirements": "钢化：正弯，打客户自带标；"}


@pytest.fixture
def frozen_day(monkeypatch):
    """开单当天钉在北京时间 2026-10-16。"""
    from bll import clock

    monkeypatch.setattr(clock, "now", lambda: datetime(2026, 10, 16, 10, 30,
                                                       tzinfo=timezone(timedelta(hours=8))))


def _wording(monkeypatch, **extra):
    from bll.formats import ai_form

    monkeypatch.setattr(ai_form, "_wording", lambda: {**ai_form._WORDING_DEFAULTS, **extra})


# ---------------------------------------------------------------- 订货时间填开单当天

@pytest.mark.parametrize("layout_key", ["contract", "contract_flat", "order"])
def test_contract_order_date_is_the_issue_day_when_the_factory_says_so(monkeypatch, frozen_day, layout_key):
    from bll.formats import ai_form

    _wording(monkeypatch, order_date_today=True)
    out = ai_form.FormResult()
    ai_form._build(out, _obj(), layout_key, [], needs_pickup=False)          # noqa: SLF001
    assert out.data["order_date"] == "2026 年 10月 16日" == out.values["order_date"]
    assert any("开单当天" in f for f in out.flags), out.flags


def test_order_date_stays_as_the_original_when_the_switch_is_off(monkeypatch, frozen_day):
    from bll.formats import ai_form

    _wording(monkeypatch)                                       # 代码缺省：不开
    out = ai_form.FormResult()
    ai_form._build(out, _obj(), "contract", [], needs_pickup=False)          # noqa: SLF001
    assert out.data["order_date"] == "2026 年 10月 12日"
    assert not any("开单当天" in f for f in out.flags)


@pytest.mark.parametrize("layout_key", ["statement"])
def test_only_the_contract_takes_the_issue_day(monkeypatch, frozen_day, layout_key):
    """对账单不擅自改（它本来就填对账那天）；订单 2026-10-19 起跟合同一样填开单当天（比对组组7）。"""
    from bll.formats import ai_form

    _wording(monkeypatch, order_date_today=True)
    out = ai_form.FormResult()
    ai_form._build(out, _obj(), layout_key, [], needs_pickup=False)          # noqa: SLF001
    assert out.data["order_date"] == "2026 年 10月 12日"


def test_a_quoted_true_is_not_a_switch(monkeypatch, frozen_day):
    """只认 YAML 的 true；下发校验那一道拦着带引号的，这里再兜一道：不是布尔值就当没开。"""
    from bll.formats import ai_form

    _wording(monkeypatch, order_date_today="true")
    out = ai_form.FormResult()
    ai_form._build(out, _obj(), "contract", [], needs_pickup=False)          # noqa: SLF001
    assert out.data["order_date"] == "2026 年 10月 12日"


def test_the_switch_comes_from_the_factory_profile(monkeypatch, jx_company):
    from bll import company
    from bll.formats import ai_form

    prof = {**jx_company, "contract_wording": {**jx_company["contract_wording"], "order_date_today": True}}
    monkeypatch.setattr(company, "load_company_config", lambda: prof)
    assert ai_form._wording()["order_date_today"] is True                     # noqa: SLF001
    assert company.contract_wording(None, fetch=False)["order_date_today"] is True


@every_row("value, ok", [(True, True), (False, True), ('"true"', False), ("1", False)])
def test_the_provisioned_profile_only_takes_a_real_boolean(value, ok):
    from bll.auth.company_provision import validate_company_yaml

    text = ('name: "x"\ncontract_wording:\n  order_date_today: '
            + (str(value).lower() if isinstance(value, bool) else value) + "\n")
    data, why = validate_company_yaml(text)
    assert (data is not None) is ok, why
    if not ok:
        assert "order_date_today" in why


# ---------------------------------------------------------------- 认中空

def test_an_aluminium_spacer_with_structural_sealant_is_insulated(monkeypatch):
    from bll.formats import ai_form

    # 老机器装机那天抄出来的那份配置只有前五个词：并进来，不替换
    _wording(monkeypatch, insulated_marks=["中空", "暖边", "空气层", "Ar", "氩"])
    assert ai_form._is_insulated([{"product_config": ALA_CONFIG}])          # noqa: SLF001
    assert ai_form._is_insulated([{"product_config": "6+12A铝隔条+6"}])     # noqa: SLF001
    assert not ai_form._is_insulated([{"product_config": "10mm超白钢化均质"}])  # noqa: SLF001
    _wording(monkeypatch, insulated_marks=["我家的叫法"])
    assert ai_form._is_insulated([{"product_config": "6我家的叫法6"}])       # noqa: SLF001


# ---------------------------------------------------------------- 不附明细的合同也贴固定话术

@every_row("layout_key", ["contract", "contract_flat"])
def test_both_contract_layouts_get_the_fixed_wording(monkeypatch, layout_key):
    from bll.formats import ai_form

    _wording(monkeypatch, price_note="此单价含税", tail=["发货前付清余款"])
    out = ai_form.FormResult()
    ai_form._build(out, _obj(), layout_key, [], needs_pickup=False)          # noqa: SLF001
    lines = out.data["requirements"].splitlines()
    assert lines[-2:] == ["此单价含税。", "发货前付清余款"], lines


def test_the_statement_layout_still_gets_no_contract_wording(monkeypatch):
    """订单 2026-10-19 起跟合同一样贴（比对组组7，见 `tests/test_compare_group7.py`）；对账单没有加工要求栏，不贴。"""
    from bll.formats import ai_form

    _wording(monkeypatch, price_note="此单价含税", tail=["发货前付清余款"])
    out = ai_form.FormResult()
    ai_form._build(out, _obj(), "statement", [], needs_pickup=False)         # noqa: SLF001
    assert "发货前付清余款" not in out.data["requirements"]


# ---------------------------------------------------------------- 编号写两行

def _pieces(no: str) -> tuple[dict, dict]:
    data = {
        "customer": "青岛锦绣前程节能玻璃有限公司", "contract_no": "",
        "items": [
            {"product_config": "8mm超白弯半钢化", "glass_no": "BL-01",
             "height_mm": 3858, "width_mm": 1815, "qty": 1, "unit_price": 1650,
             "area_m2": 7.0023, "amount": 11553.8},
            {"product_config": "8mm超白弯半钢化", "glass_no": no,
             "height_mm": 3858, "width_mm": 1781, "qty": 1, "unit_price": 1650,
             "area_m2": 6.8711, "amount": 11337.32},
        ],
        "contract_extras": [],
    }
    return data, {"customer": data["customer"], "contract_no": "", "requirements": "精磨四边"}


def _height_of(ws, text: str) -> float:
    for row in ws.iter_rows():
        for cell in row:
            if cell.value == text:
                return float(ws.row_dimensions[cell.row].height or 0)
    raise AssertionError(f"表上没有「{text}」")


def test_a_two_line_glass_no_gets_a_taller_row_on_the_contract(tmp_path):
    import openpyxl

    from bll.exports_contract_xls import render_contract_flat_sheet

    two = "Z2-FF-OC-GL01-037\nR3052"
    data, values = _pieces(two)
    out, _missing, _note = render_contract_flat_sheet(data, values, out_path=tmp_path / "不附.xlsx")
    ws = openpyxl.load_workbook(out)["加工承揽合同"]
    short, tall = _height_of(ws, "BL-01"), _height_of(ws, two)
    assert tall > short, (tall, short)
    assert short == 20.0, "一行装得下的照模板的行高，只加不减"


def test_a_two_line_glass_no_gets_a_taller_row_on_the_detail_sheet(tmp_path):
    import openpyxl

    from bll.exports_contract_xls import render_contract_with_detail_sheet

    two = "Z2-FF-OC-GL01-037\nR3052"
    data, values = _pieces(two)
    out, _missing, _note = render_contract_with_detail_sheet(data, values, out_path=tmp_path / "附.xlsx")
    ws = openpyxl.load_workbook(out)["明细"]
    short, tall = _height_of(ws, "BL-01"), _height_of(ws, two)
    assert tall > short, (tall, short)
    assert short == 20.0
