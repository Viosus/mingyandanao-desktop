# -*- coding: utf-8 -*-
"""本厂资料（`bll/company.py`，2026-09-28）。

由来：用户「这个软件不只是给锦绣前程用的，注意写死的内容的边界，不能影响到别的公司使用」，
随后拍板「现在就做」——模板上印着的厂名 / 地址 / 电话 / 收款户头 / 诉讼法院、合同末尾的固定话术、
中空玻璃默认交期、对账单的最低计费面积，从程序里挪出来，按公司下发。

锁：
- 下发的那份不合规整份拒收（没有厂名、账号不加引号、话术形状不对、别家的公司标识）；
- 缺的格子空着并说清怎么取回来，**绝不拿别家的顶上**；诉讼法院缺了写对哪家都成立的那句；
- 本厂那几格不问模型、给模型看的空白原版上写成「（本厂）」；
- 话术：真填过的本厂资料 > formats.yaml 的老位置 > 空；随包那份空白模板不许盖掉老位置；
- 已经登录过的机器第一次用到时去服务器补取**一次**，取不到的原因跟着单据说出来。

零联网：取件那条路注入 httpx.MockTransport。
"""

from __future__ import annotations

import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll import company  # noqa: E402
from bll.auth.company_provision import company_matches, validate_company_yaml  # noqa: E402
from tests.every_row import every_row

_BASE = "http://106.15.230.133"
_OK = ('server_id: "jxqc"\nname: "某某玻璃科技有限公司"\naddress: "某省某市"\nphone: "010-1234567"\n'
       'bank_name: "某某银行"\nbank_account: "6222 0000 1111"\nbank_code: "102100000001"\n'
       'contract_wording:\n  price_note: "此单价含税"\n  tail: ["款到发货"]\n  insulated_lead_days: 10\n'
       'statement:\n  min_area_m2: 0.3\n')


# ---------------------------------------------------------------- 下发时的校验

def test_a_good_profile_passes_and_the_company_must_match():
    parsed, why = validate_company_yaml(_OK)
    assert parsed is not None, why
    assert company_matches(parsed, "jxqc") == (True, "")
    ok, why = company_matches(parsed, "另一家")
    assert not ok and "另一家" in why and "jxqc" in why
    # 资料没写公司标识 / 这台机器判不出公司：不比（老资料、单机那份都没有这一格）
    assert company_matches({"name": "x"}, "jxqc")[0] and company_matches(parsed, "")[0]


@every_row("text, word", [
    ("- 不是清单\n", "清单"),
    ("name: \"\"\n", "厂名"),
    ("name: \"TODO(plant) 公司全称\"\n", "厂名"),
    ("name: \"x\"\nbank_account: 100640161460\n", "引号"),
    ("name: \"x\"\nphone: 01234567\n", "引号"),       # YAML 当成八进制数：开头的 0 与位数全变了
    ("name: \"x\"\nbank_name: [a, b]\n", "文字"),
    ("name: \"x\"\ncontract_wording: 此单价含税\n", "contract_wording"),
    ("name: \"x\"\ncontract_wording:\n  tail: 款到发货\n", "tail"),
    ("name: \"x\"\ncontract_wording:\n  insulated_lead_days: 400\n", "insulated_lead_days"),
    ("name: \"x\"\ncontract_wording:\n  insulated_lead_days: true\n", "insulated_lead_days"),
    ("name: \"x\"\nstatement:\n  min_area_m2: 20\n", "min_area_m2"),
    ("name: [\n", "格式"),
])
def test_a_bad_profile_is_refused_with_a_reason(text, word):
    parsed, why = validate_company_yaml(text)
    assert parsed is None and word in why, why


# ---------------------------------------------------------------- 取值与填模板

def test_todo_counts_as_missing_and_the_word_account_falls_back():
    prof = {"name": "TODO(plant) 公司全称", "bank_name": "甲银行", "bank_account": "111"}
    assert company.value_of("name", prof) == ""
    assert company.value_of("word_bank_name", prof) == "甲银行"
    assert company.value_of("word_bank_account", {**prof, "word_bank_account": "222"}) == "222"


def test_filling_a_sheet_replaces_only_company_cells_and_reports_gaps():
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"] = "{{company_name}}加工承揽合同"
    ws["A2"] = "开户行：{{company_bank_name}}　账号：{{company_bank_account}}"
    ws["A3"] = "可向{{company_court}}起诉；需方：{{customer}}"
    ws["A4"] = "税号：{{company_tax_id}}"                # 表外的字段也认：取 company.yaml 的 tax_id
    filled = company.fill_workbook(wb, prof={"name": "某某玻璃科技有限公司", "bank_name": "甲银行",
                                             "tax_id": "91XXXX"})
    assert ws["A1"].value == "某某玻璃科技有限公司加工承揽合同"
    assert ws["A2"].value == "开户行：甲银行　账号："
    assert ws["A3"].value == "可向供方所在地人民法院起诉；需方：{{customer}}"   # 别的占位符原样留着
    assert ws["A4"].value == "税号：91XXXX"
    assert filled.missing == ["账号"] and filled.court_default
    said = filled.note()
    assert "本厂资料里没有账号" in said and "供方所在地人民法院" in said
    # 2026-09-28 铁律 12：只说缺了什么（结果与原因），不再接「到设置页…点「刷新配置」取回」
    assert "刷新配置" not in said and "设置页" not in said
    assert company.Filled().note() == "", "什么都不缺就一个字都不说"


def test_company_cells_are_not_asked_of_the_model_and_show_as_ours():
    from bll.formats import excel_layouts

    layout = excel_layouts.load_layout("contract")
    keys = {b.key for b in excel_layouts.template_blanks(layout)}
    assert keys and not any(k.startswith("company_") for k in keys)
    picture = excel_layouts.template_picture(layout)
    assert "（本厂）加工承揽合同" in picture
    assert "{{company_" not in picture and "锦绣" not in picture


# ---------------------------------------------------------------- 话术与最低计费面积

def test_wording_comes_from_a_real_profile_then_the_old_formats_place(monkeypatch):
    monkeypatch.setattr(company, "load_company_config", lambda: {
        "name": "某某玻璃科技有限公司", "contract_wording": {"price_note": "此单价含税"}})
    got = company.contract_wording({"price_note": "老位置的话", "tail": ["老位置的尾巴"]})
    assert got == {"price_note": "此单价含税", "tail": ["老位置的尾巴"]}

    # 随程序发的那份空白模板（没有厂名）不算数：老位置原样生效
    monkeypatch.setattr(company, "load_company_config", lambda: {
        "name": "TODO(plant)", "contract_wording": {"price_note": "", "tail": []}})
    got = company.contract_wording({"price_note": "老位置的话", "tail": ["老位置的尾巴"]})
    assert got == {"price_note": "老位置的话", "tail": ["老位置的尾巴"]}
    assert company.contract_wording(None) == {}


def test_the_minimum_statement_area_is_zero_unless_a_real_profile_sets_it():
    assert company.statement_min_area({}) == 0.0
    assert company.statement_min_area({"name": "x", "statement": {"min_area_m2": 0.5}}) == 0.5
    assert company.statement_min_area({"name": "TODO", "statement": {"min_area_m2": 0.5}}) == 0.0
    assert company.statement_min_area({"name": "x", "statement": {"min_area_m2": "半平米"}}) == 0.0
    assert company.statement_min_area({"name": "x", "statement": {"min_area_m2": 99}}) == 0.0


# ---------------------------------------------------------------- 第一次用到时去服务器补取

@pytest.fixture
def logged_in(monkeypatch, tmp_path):
    """一台正用公司账号登录着的机器（公司 jxqc），数据盘 config 指到临时目录。"""
    import bll.config as config
    from bll.auth import service

    monkeypatch.setattr(config, "user_config_dir", lambda: tmp_path / "config")
    monkeypatch.setattr(service, "current_identity",
                        lambda cfg=None: service.Identity(username="张三", membership="pro",
                                                          via="cloud", server_id="jxqc"))
    monkeypatch.setattr(service, "load_auth_config", lambda: {"base_url": _BASE, "timeout_s": 5})
    monkeypatch.setattr(service, "read_credential", lambda cfg=None: {"session_token": "s" * 40})
    return tmp_path / "config"


def _server(body: str | None, status: int = 200):
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.headers.get("X-Token") != "s" * 40:
            return httpx.Response(401)
        if body is None:
            return httpx.Response(404)
        return httpx.Response(status, text=body)

    return httpx.MockTransport(handler), calls


def test_fetching_the_profile_installs_it(logged_in):
    from bll.auth.provision import fetch_company_profile

    transport, calls = _server(_OK)
    assert fetch_company_profile(transport=transport) == (True, "")
    assert calls == ["/erpf-private/company.yaml"]
    assert (logged_in / "company.yaml").read_text(encoding="utf-8") == _OK


@pytest.mark.parametrize("body, status, word", [
    (None, 404, "还没有放本厂资料"),
    (_OK, 403, "登录已经过期"),
    (_OK.replace("jxqc", "另一家"), 200, "拒收"),
    ('name: "x"\nbank_account: 6222000011112222\n', 200, "引号"),
])
def test_a_failed_fetch_lands_nothing_and_says_why(logged_in, body, status, word):
    from bll.auth.provision import fetch_company_profile

    transport, _calls = _server(body, status)
    ok, said = fetch_company_profile(transport=transport)
    assert not ok and word in said, said
    assert not (logged_in / "company.yaml").exists()


def test_a_machine_that_is_not_logged_in_does_not_even_ask(monkeypatch):
    from bll.auth import service
    from bll.auth.provision import fetch_company_profile

    monkeypatch.setattr(service, "current_identity",
                        lambda cfg=None: service.Identity(username="", membership="basic", via="cache"))
    ok, said = fetch_company_profile(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    assert not ok and "没在用公司账号登录" in said


def test_ensure_profile_asks_the_server_once_and_carries_the_reason(monkeypatch, tmp_path):
    """已经登录过、升级上来还没有本厂资料的机器：第一次用到时去取；一个进程只试一次，
    取不到的原因跟着每一张单据说出来。"""
    from bll.auth import provision

    calls: list[int] = []

    def fake_fetch():
        calls.append(1)
        return False, "公司服务器上还没有放本厂资料，请联系管理员。"

    monkeypatch.setattr(company, "FETCH_ENABLED", True)
    monkeypatch.setattr(company, "load_company_config", lambda: {})
    monkeypatch.setattr(provision, "fetch_company_profile", fake_fetch)
    company.reset_fetch_state()
    try:
        assert company.ensure_profile() == {}
        assert company.ensure_profile() == {}
        assert calls == [1], "一个进程只试一次"
        filled = company.Filled(missing=["厂名"])
        assert "公司服务器上还没有放本厂资料" in filled.note()
    finally:
        company.reset_fetch_state()


def test_ensure_profile_does_not_ask_when_the_profile_is_already_here(monkeypatch):
    from bll.auth import provision

    monkeypatch.setattr(company, "FETCH_ENABLED", True)
    monkeypatch.setattr(company, "load_company_config", lambda: {"name": "某某玻璃科技有限公司"})
    monkeypatch.setattr(provision, "fetch_company_profile",
                        lambda: pytest.fail("本机已经有本厂资料，不该去服务器取"))
    company.reset_fetch_state()
    try:
        assert company.ensure_profile()["name"] == "某某玻璃科技有限公司"
    finally:
        company.reset_fetch_state()
