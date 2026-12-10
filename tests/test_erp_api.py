"""ERP 直连（2026-11-17，`bll/erp_api`）：登录、清单与匹配、录单、回读核对、接着录同一张、写回订单号。

全程在假 ERP（`tests/erp_fake.py`，`httpx.MockTransport`）上跑，零联网。真 ERP 上 2026-11-18 用一位营运的账号建过一张测试单、
核对完删掉（代码地图 31 号第二节），假 ERP 的形状照那一次。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from tests import erp_drafts  # noqa: E402
from bll import erp_entry  # noqa: E402
from bll.erp_api import account, catalog, match, order_push, session as erp_session  # noqa: E402
from bll.erp_api.session import ErpError, ErpSession  # noqa: E402
from bll.store import db, order_ops  # noqa: E402
from tests.erp_fake import FakeErp, PRODUCTS, URL  # noqa: E402

PROF = {"erp": {"url": URL, "order_prefix": "JX", "requirements_join": "&",
                "order_defaults": {"SoType": "001", "SoTypeName": "普通订单", "SoType2": "内销", "OursNo": "01",
                                   "PackType": "不需包装", "MinMJ": 0.5},
                "delivery_fh": {"乙方送货": "送货", "甲方自提": "自提"}}}

DRAFT = {
    "customer": "嘉林建设集团有限公司", "customer_no": "", "project_name": "尊御府", "salesman": "翟某",
    "order_date": "2026 年 11月 18日", "delivery_date": "2026-11-25", "delivery_mode": "乙方送货",
    "requirements": ["磨边：精磨四边；", "中空：折弯铝条，黑色结构胶，充氩气；"],
    "items": [
        {"glass_no": "南主-7", "product_config": "12mm超白双银LOW-E钢化+12Ar(结)+12mm超白钢化",
         "width_mm": "2120", "height_mm": "2570", "qty": "1", "unit_price": "470"},
        {"glass_no": "南主-8", "product_config": "６ｍｍ白玻", "width_mm": "300", "height_mm": "400", "qty": 2,
         "unit_price": "15"},
    ],
    "total_amount": "2575.75",
}


def _session(fake: FakeErp, password: str = "pw") -> ErpSession:
    return ErpSession(URL, "2026017", password, transport=fake.transport())


# ---------------------------------------------------------------- 会话

def test_login_follows_the_browser_form_and_never_the_client_signature():
    fake = FakeErp()
    with _session(fake) as s:
        s.login()
    assert fake.logins == 1                                  # 假 ERP 只认 isclient=0 的表单登录


def test_a_wrong_password_says_what_the_erp_said():
    with pytest.raises(ErpError) as err, _session(FakeErp(), password="bad") as s:
        s.login()
    assert err.value.code == "login" and "密码错误" in err.value.said
    assert "bad" not in err.value.said                       # 口令不进结果


def test_an_expired_session_logs_in_again_once():
    fake = FakeErp()
    with _session(fake) as s:
        s.login()
        fake.expire_once_at = "/BaseItemKind/List"
        assert catalog.products(s, refresh=True)
    assert fake.logins == 2


def test_no_network_unless_a_transport_is_given(monkeypatch):
    monkeypatch.setattr(erp_session, "_BLOCKED", "测试不联网。")
    with pytest.raises(ErpError) as err:
        ErpSession(URL, "u", "p")
    assert err.value.code == "blocked"


def test_only_https_carries_a_password():
    with pytest.raises(ErpError) as err:
        ErpSession("http://erp.example.com/", "u", "p", transport=FakeErp().transport())
    assert err.value.said == erp_session.NOT_HTTPS


# ---------------------------------------------------------------- 字段表

def test_model_fields_follow_the_erp_front_end():
    from tests.erp_fake import MODEL_JS

    fields = order_push.model_fields(MODEL_JS)
    assert fields["DJID"] == 0 and fields["ExRate"] == 0.0 and fields["Country"] == "中国" and fields["Placed"] == "F"
    assert fields["JHDate"] == ""                            # 函数写的缺省不照抄
    assert "IsSize" not in fields                            # calculate 字段 Ext 5 不写回去
    assert order_push.model_fields("garbage") == {}


# ---------------------------------------------------------------- 匹配

def test_products_match_only_when_exactly_one_normalised_name_is_equal():
    hit = match.match_product("12mm超白双银L0W-E钢化+12Ar(结)+12mm超白钢化", PRODUCTS)
    assert hit["item"]["ItemID"] == 2001 and hit["how"] == "exact"
    assert match.match_product("６ｍｍ白玻", PRODUCTS)["item"]["ItemID"] == 186       # 全角
    miss = match.match_product("12mm超白钢化+12Ar(结)+12mm超白钢化", PRODUCTS)
    assert miss["item"] is None and miss["candidates"][0]["ItemID"] == 2001         # 没对上只摆候选


def test_customers_match_by_number_full_name_or_short_name():
    assert match.match_customer("随便", "00300", catalog_customers())["how"] == "number"
    assert match.match_customer("嘉林", "", catalog_customers())["item"]["CTNo"] == "01169"
    near = match.match_customer("耀达玻璃", "", catalog_customers())
    assert near["item"] is None and [c["CTNo"] for c in near["candidates"]] == ["00300"]   # 只摆候选，不替人认
    none = match.match_customer("青岛某某", "", catalog_customers())
    assert none["item"] is None and none["candidates"] == []


def catalog_customers():
    from tests.erp_fake import CUSTOMERS

    return CUSTOMERS


# ---------------------------------------------------------------- 计划

def test_plan_matches_everything_and_lists_what_blocks():
    fake = FakeErp()
    with _session(fake) as s:
        plan = order_push.make_plan(s, DRAFT, prof=PROF)
    assert plan.problems() == []
    assert plan.customer["CTNo"] == "01169" and plan.project["ProjectCode"] == "002620"
    assert [ln["item"]["ItemID"] for ln in plan.lines] == [2001, 186]
    assert plan.order_date == "2026-11-18" and plan.delivery_date == "2026-11-25"

    bad = dict(DRAFT, delivery_date="", items=[dict(DRAFT["items"][0], product_config="不存在的玻璃", width_mm="")])
    with _session(FakeErp()) as s:
        blocked = order_push.make_plan(s, bad, prof={"erp": {"url": URL}})
    said = "；".join(blocked.problems())
    assert "erp.order_defaults" in said and "没有交货日期" in said and "不存在的玻璃" in said and "没写宽" in said


def test_a_choice_made_once_is_remembered_company_wide():
    conn = db.connect(":memory:")
    fake = FakeErp()
    draft = dict(DRAFT, items=[dict(DRAFT["items"][0], product_config="12mm双银中空（客户写法）")])
    with _session(fake) as s:
        plan = order_push.make_plan(s, draft, prof=PROF, conn=conn)
        assert plan.lines[0]["item"] is None
        order_push.choose_product(plan, 0, PRODUCTS[1], conn=conn)
        again = order_push.make_plan(s, draft, prof=PROF, conn=conn)
    assert again.lines[0]["item"]["ItemID"] == 2001


def test_the_pack_line_is_split_into_packaging_and_delivery():
    assert order_push.pack_parts(["磨边：精磨四边；", "双面贴膜+珍珠棉+木箱包装，送至济南。"]) ==         ("双面贴膜+珍珠棉+木箱包装", "送至济南")
    assert order_push.pack_parts(["包装：铁架、裸片"]) == ("铁架+裸片", "")
    assert order_push.pack_parts(["裸片，自提。", "此单价含税。"]) == ("裸片", "自提")
    assert order_push.pack_parts(["中空：折弯铝条，黑色结构胶；", "膜系：双面贴膜那一面在室内"]) == ("", "")


DERIVE_PROF = {"erp": dict(PROF["erp"], delivery_fh={"乙方送货": "送货", "甲方自提": "自提", "送至": "送货"},
                           pack_types={"裸片": "不需包装", "木箱包装": "标准木箱"},
                           by_category={"散户": {"Needinv": 0}})}


def test_header_takes_category_packing_delivery_and_salesman_from_the_right_places():
    draft = dict(DRAFT, salesman="", delivery_mode="",
                 requirements=["磨边：精磨四边；", "木箱包装，送至济南市历下区。"])
    fake = FakeErp()
    with _session(fake) as s:
        plan = order_push.make_plan(s, draft, prof=DERIVE_PROF)
        assert plan.problems() == []
        assert (plan.salesman, plan.salesman_from) == ("翟某", "ERP 客户档案")
        order_push.execute(s, plan)
    head = fake.headers_posted[0]
    assert head["StatisticsType"] == "幕墙公司" and head["BizOpName"] == "翟某"     # 业务员不是录单的人
    assert head["PackType"] == "标准木箱" and head["FHType"] == "送货" and head["DlyAddr"] == "济南市历下区"


def test_unknown_delivery_stays_blank_and_category_overrides_apply():
    draft = dict(DRAFT, customer="样品", project_name="", salesman="邱某", delivery_mode="",
                 requirements=["裸片。"])
    fake = FakeErp()
    with _session(fake) as s:
        plan = order_push.make_plan(s, draft, prof=DERIVE_PROF)
        assert plan.problems() == []
        order_push.execute(s, plan)
    head = fake.headers_posted[0]
    assert head["FHType"] == "" and head["PackType"] == "不需包装"        # 原件没说怎么提货：不替人选「自提」
    assert head["StatisticsType"] == "散户" and head["Needinv"] == 0 and head["BizOpName"] == "邱某"


def test_contract_customers_missing_salesman_and_unknown_packing_block_the_push():
    draft = dict(DRAFT, customer="天津盛某建筑工程有限公司", project_name="", requirements=["铁架+珍珠棉，自提。"])
    with _session(FakeErp()) as s:
        said = "；".join(order_push.make_plan(s, draft, prof=DERIVE_PROF).problems())
    # 合同户没有已有的销售合同：缺省「新建一张」，核定提成点、返利没人填、本厂资料没配新合同那几格就不录（2026-11-18）
    assert "销售合同" in said and "核定提成点" in said and "包装「铁架+珍珠棉」" in said
    other = {"erp": dict(DERIVE_PROF["erp"], pack_type_other="特殊包装（见任务单）")}
    with _session(FakeErp()) as s:
        plan = order_push.make_plan(s, dict(draft, customer="样品", salesman=""), prof=other)
    said = "；".join(plan.problems())
    assert plan.pack_type == "特殊包装（见任务单）" and "包装" not in said and "没写业务员" in said


# ---------------------------------------------------------------- 录单

def test_execute_creates_header_and_lines_the_way_the_erp_front_end_does():
    fake = FakeErp()
    states = []
    with _session(fake) as s:
        plan = order_push.make_plan(s, DRAFT, prof=PROF)
        result = order_push.execute(s, plan, on_state=states.append)
    head = fake.headers_posted[0]
    assert head["DJNo"] == result["djno"] and head["DJID"] == result["djid"] and head["Placed"] == "F"
    assert head["CTNo"] == "01169" and head["ProjectCode"] == "002620" and head["JHDate"] == "2026-11-25"
    assert head["SoType"] == "001" and head["OursNo"] == "01" and head["FHType"] == "送货"
    assert head["QltyMem"] == "磨边：精磨四边；&中空：折弯铝条，黑色结构胶，充氩气；"
    assert head["Country"] == "中国" and "Needinv" in head            # 模型缺省 + 表单上有的格
    rows = {r["FLine"]: r for r in fake.lines[result["djno"]]}
    assert rows["1"]["Length"] == 2120 and rows["1"]["Width"] == 2570          # Length 是宽、Width 是高
    assert rows["1"]["ItemID"] == 2001 and rows["1"]["Item"] == "南主-7" and rows["1"]["Price"] == 470
    assert rows["2"]["Num"] == 2 and rows["2"]["ZJSMJ"] == 1.0                 # 面积 ERP 算（不足 0.5 按 0.5）
    assert states[0]["step"] == "header" and states[0]["djno"] == result["djno"]   # 号先记账再建表头
    assert fake.paths().index("/CodeFormat/ExistCode") < fake.paths().index("/SellOrder/Edit")


def test_an_order_number_already_taken_stops_before_anything_is_written():
    fake = FakeErp()
    fake.existing_code = True
    with _session(fake) as s, pytest.raises(ErpError) as err:
        order_push.execute(s, order_push.make_plan(s, DRAFT, prof=PROF))
    assert err.value.code == "refused" and not fake.headers_posted


def test_a_plan_with_problems_writes_nothing():
    fake = FakeErp()
    with _session(fake) as s:
        plan = order_push.make_plan(s, dict(DRAFT, delivery_date=""), prof=PROF)
        with pytest.raises(ErpError) as err:
            order_push.execute(s, plan)
    assert err.value.code == "plan" and "/CodeFormat/MaxCode" not in fake.paths()


def test_a_mismatch_on_read_back_is_reported_and_the_order_kept_for_next_time():
    fake = FakeErp()
    fake.wrong_length_on_line = 2
    states = []
    with _session(fake) as s, pytest.raises(ErpError) as err:
        order_push.execute(s, order_push.make_plan(s, DRAFT, prof=PROF), on_state=states.append)
    assert err.value.code == "verify" and "第 2 行宽" in err.value.said
    assert states[-1]["step"] == "lines"                              # 单号记着，下次接着录


def test_resuming_reuses_the_same_order_and_redoes_its_lines():
    fake = FakeErp()
    fake.wrong_length_on_line = 2
    states = []
    with _session(fake) as s:
        plan = order_push.make_plan(s, DRAFT, prof=PROF)
        with pytest.raises(ErpError):
            order_push.execute(s, plan, on_state=states.append)
        fake.wrong_length_on_line = None
        again = order_push.execute(s, plan, state=states[-1])
    assert again["djno"] == states[-1]["djno"] and again["header_kept"] == []     # 加工要求没改过：表头没什么好说的
    assert fake.paths().count("/CodeFormat/MaxCode") == 1 and len(fake.headers_posted) == 1
    assert len(fake.lines[again["djno"]]) == 2                        # 旧明细删掉、整份重录，不叠成 4 行


def test_a_remembered_number_missing_in_erp_gets_a_new_one():
    fake = FakeErp()
    with _session(fake) as s:
        got = order_push.execute(s, order_push.make_plan(s, DRAFT, prof=PROF), state={"djno": "JX261118999"})
    assert got["djno"] != "JX261118999" and len(fake.headers_posted) == 1


def test_an_approved_order_is_left_alone():
    fake = FakeErp()
    with _session(fake) as s:
        plan = order_push.make_plan(s, DRAFT, prof=PROF)
        first = order_push.execute(s, plan)
        fake.orders[first["djno"]]["Placed"] = "T"
        with pytest.raises(ErpError) as err:
            order_push.execute(s, plan, state={"djno": first["djno"], "djid": first["djid"]})
    assert err.value.code == "refused" and "审核过" in err.value.said


# ---------------------------------------------------------------- 写回这一单

def test_push_for_order_records_progress_and_writes_the_number_back():
    conn = db.connect(":memory:")
    oid, _ = order_ops.create_order(conn, customer="嘉林建设集团有限公司", project_name="尊御府")
    erp_entry.save(conn, oid, erp_drafts.draft_from_form(DRAFT, layout_key="contract"))
    fake = FakeErp()
    with _session(fake) as s:
        plan = order_push.make_plan(s, erp_entry.load(conn, oid), prof=PROF)
        result, said = order_push.push_for_order(conn, oid, s, plan)
    assert order_ops.order_no_of(conn, oid) == result["djno"]
    entry = erp_entry.load(conn, oid)
    assert entry["status"] == "done" and entry["erp_state"]["step"] == "verified" and entry["erp"]["djno"] == result["djno"]
    assert said.startswith(f"已录进 ERP：{result['djno']}，2 行。") and "已写回这一单" in said
    assert "ERP 算的金额" not in said                                 # 470×5.4484 + 15×(0.5×2) = 2575.75，和合同一样


def test_push_says_both_amounts_when_erp_and_contract_differ():
    conn = db.connect(":memory:")
    oid, _ = order_ops.create_order(conn, customer="嘉林建设集团有限公司", project_name="尊御府")
    erp_entry.save(conn, oid, erp_drafts.draft_from_form(dict(DRAFT, total_amount="9999"), layout_key="contract"))
    with _session(FakeErp()) as s:
        plan = order_push.make_plan(s, erp_entry.load(conn, oid), prof=PROF)
        _result, said = order_push.push_for_order(conn, oid, s, plan)
    assert "合同上 9999 元" in said and "ERP 算的金额" in said


# ---------------------------------------------------------------- 账号

@pytest.mark.skipif(os.name != "nt", reason="DPAPI 只在 Windows 上")
def test_the_erp_password_is_kept_encrypted_and_bound_to_the_erp_host():
    account.save("erp.example.com", "2026017", "秘密口令", account="张三")
    raw = account._path("张三").read_text(encoding="utf-8")
    assert "秘密口令" not in raw and "2026017" in raw
    assert account.saved("erp.example.com", account="张三") == "2026017"
    assert account.credentials("erp.example.com", account="张三") == ("2026017", "秘密口令")
    assert account.credentials("other.example.com", account="张三") == ("", "")    # 换了 ERP 主机不认
    assert account.saved("erp.example.com", account="李四") == ""                    # 各人各一份
    assert account.forget(account="张三") and not account.forget(account="张三")


@pytest.mark.skipif(os.name != "nt", reason="DPAPI 只在 Windows 上")
def test_open_session_uses_the_saved_account_for_this_erp():
    with pytest.raises(ErpError) as err:
        erp_session.open_session(account="王五", prof=PROF, transport=FakeErp().transport())
    assert err.value.said == "这台电脑上还没有填 ERP 账号。"
    account.save("erp.example.com", "2026017", "pw", account="王五")
    fake = FakeErp()
    with erp_session.open_session(account="王五", prof=PROF, transport=fake.transport()) as s:
        assert catalog.customer_by_no(s, "00031")["CTName"] == "样品"
    assert fake.logins == 1


def test_a_customer_number_missing_from_the_cached_list_is_looked_up():
    fake = FakeErp()
    with _session(fake) as s:
        catalog.customers(s, refresh=True)                       # 缓存里有三家
        fake.customers.append({"CTNo": "09999", "CTName": "新客户", "CTFName": "新客户", "Placed": "T"})
        plan = order_push.make_plan(s, dict(DRAFT, customer="新客户", customer_no="09999"), prof=PROF)
    assert plan.customer["CTNo"] == "09999"


def test_the_company_profile_erp_section_is_checked_when_handed_down():
    from bll.auth.company_provision import validate_company_yaml

    ok, why = validate_company_yaml('name: "某厂"\nerp:\n  url: "https://erp.example.com/"\n  order_defaults:\n    SoType: "001"\n')
    assert ok is not None and why == ""
    bad, why = validate_company_yaml('name: "某厂"\nerp:\n  order_defaults:\n    SoType: [1, 2]\n')
    assert bad is None and "order_defaults" in why
    bad, why = validate_company_yaml('name: "某厂"\nerp:\n  catalog_hours: 0\n')
    assert bad is None and "catalog_hours" in why


def test_settings_fall_back_to_code_defaults_when_a_key_is_missing_or_wrong():
    from bll.erp_api.settings import order_settings

    got = order_settings({"erp": {"url": URL, "menu_code": True, "order_defaults": {"SoType": "002", "bad": [1]}}})
    assert got["menu_code"] == "2502" and got["order_defaults"] == {"SoType": "002"} and got["requirements_join"] == "&"
    assert order_settings({})["order_defaults"] == {}


# ---------------------------------------------------------------- 等多久（2026-11-23 用户报「erp没有回音（超时）」）

def _timing_out(fake: FakeErp, path: str, exc=None):
    """到 `path` 那一步就超时的会话（别的照假 ERP 走）；回 (会话, 撞上几次的记录)。"""
    import httpx

    seen: list = []

    def handler(request):
        if request.url.path == path:
            seen.append(path)
            raise (exc or httpx.ReadTimeout)("slow", request=request)
        return fake.handle(request)

    return ErpSession(URL, "2026017", "pw", transport=httpx.MockTransport(handler)), seen


def test_requests_wait_as_long_as_the_erp_page_and_the_company_profile_can_change_it(monkeypatch):
    """原先每一次请求只等 30 秒；ERP 自己的网页等 300 秒（它的 app.js 改的 Ext.Ajax 缺省），明细多的单子录明细、审核
    几十秒到几分钟——我们先放了手。现在照它等，本厂资料 `erp.timeout_s` 能改（30～1800，出了范围用缺省）。"""
    from bll.auth.company_provision import validate_company_yaml
    from bll.erp_api.settings import order_settings

    fake = FakeErp()
    with _session(fake) as s:
        assert s.timeout_s == erp_session.READ_TIMEOUT_S == 300.0
        wait = s._timeout()                                              # noqa: SLF001
        assert wait.read == 300.0 and wait.connect == erp_session.CONNECT_TIMEOUT_S     # 连不上照旧十几秒就说
    assert order_settings({"erp": {"url": URL}})["timeout_s"] == 300.0
    assert order_settings({"erp": {"url": URL, "timeout_s": 600}})["timeout_s"] == 600.0
    for bad in (5, 99999, "600", True, None):
        assert order_settings({"erp": {"url": URL, "timeout_s": bad}})["timeout_s"] == 300.0, bad
    monkeypatch.setattr(account, "credentials", lambda host, account=None: ("2026017", "pw"))
    with erp_session.open_session(transport=fake.transport(), prof={"erp": {"url": URL, "timeout_s": 600}}) as s:
        assert s.timeout_s == 600.0
    ok, why = validate_company_yaml('name: "某厂"\nerp:\n  timeout_s: 600\n')
    assert ok is not None and why == ""
    bad, why = validate_company_yaml('name: "某厂"\nerp:\n  timeout_s: 5\n')
    assert bad is None and "timeout_s" in why


def test_a_timeout_names_the_step_keeps_the_number_and_is_not_sent_twice():
    fake = FakeErp()
    states: list = []
    s, seen = _timing_out(fake, "/SellOrder/RapidInput")
    with s, pytest.raises(ErpError) as err:
        order_push.execute(s, order_push.make_plan(s, DRAFT, prof=PROF), on_state=states.append)
    assert err.value.code == "timeout" and err.value.said == "录明细时 ERP 没有回音（等了 0 秒）。"
    assert "pw" not in err.value.said
    assert seen == ["/SellOrder/RapidInput"]                  # 写请求超时不重发：ERP 那边可能还在做
    assert states[-1]["step"] == "lines" and states[-1]["djno"].startswith("JX")      # 单号记着，再录接着这一张
    assert erp_session.step_of("/BillOperate/BillPass") == "审核" and erp_session.step_of("/Nowhere/X") == ""
    assert erp_session.step_of("/SellOrder/SaleSoTurnAdd") == "挂销售合同"            # 认最长的那一截
    assert erp_session.timeout_said("/Nowhere/X", 299.6) == "ERP 没有回音（等了 300 秒）。"


def test_not_reaching_the_erp_is_said_as_unreachable_not_as_a_timeout():
    import httpx

    s, _seen = _timing_out(FakeErp(), "/", httpx.ConnectTimeout)
    with s, pytest.raises(ErpError) as err:
        s.login()
    assert err.value.code == "network" and err.value.said == erp_session.UNREACHABLE


def test_waiting_shortens_the_wait_only_inside_the_block():
    """窗里人点了一下、界面线程上等着的那几次读少等一些；出了那一段照旧，比本来还久的不认。"""
    fake = FakeErp()
    with _session(fake) as s:
        asked: list = []
        real = s._client.request                                         # noqa: SLF001

        def request(method, path, **kw):
            asked.append(kw["timeout"].read)
            return real(method, path, **kw)

        s._client.request = request                                      # noqa: SLF001
        with s.waiting(erp_session.UI_WAIT_S):
            catalog.customers(s, refresh=True)
        assert asked and set(asked) == {60.0}
        asked.clear()
        with s.waiting(900):
            assert s.timeout_s == 300.0
        catalog.customers(s, refresh=True)
        assert asked and set(asked) == {300.0}


# ---------------------------------------------------------------- 加工要求在窗里改（2026-11-23）

def test_requirements_edited_in_the_window_go_into_the_erp_header_and_rederive_the_packing():
    """营运在 ERP「编辑加工要求」里补的那些，直接在窗里补：一行一条（`&` 也当换行），连着订单一起录进表头那一格；
    包装方式跟着改过的几行重推；「还原」回到合同上那几行。"""
    fake = FakeErp()
    with _session(fake) as s:
        plan = order_push.make_plan(s, DRAFT, prof=DERIVE_PROF)
        assert plan.pack_text == "" and not order_push.set_requirements(plan, DRAFT["requirements"])     # 没变
        typed = "切割：信义原片\n磨边：精磨四边；\n\n  中空：折弯铝条，黑色结构胶，充氩气；&标签：贴室内面 \r\n裸片，自提。"
        assert order_push.set_requirements(plan, typed)
        assert plan.draft["requirements"] == ["切割：信义原片", "磨边：精磨四边；", "中空：折弯铝条，黑色结构胶，充氩气；",
                                              "标签：贴室内面", "裸片，自提。"]
        assert plan.draft["requirements_source"] == DRAFT["requirements"] == order_push.requirements_source(plan)
        assert (plan.pack_text, plan.pack_type) == ("裸片", "不需包装") and plan.problems() == []
        order_push.execute(s, plan)
        head = fake.headers_posted[0]
        assert head["QltyMem"] == ("切割：信义原片&磨边：精磨四边；&中空：折弯铝条，黑色结构胶，充氩气；"
                                   "&标签：贴室内面&裸片，自提。")
        assert order_push.set_requirements(plan, DRAFT["requirements"])                                  # 还原
        # 合同上原来那几行一直记着（2026-12-02 起：下次再开窗认合同换没换、「还原」回到程序排好的那一份都靠它）
        assert plan.draft["requirements_source"] == DRAFT["requirements"] and plan.pack_text == ""
        assert not plan.req_manual


def test_a_resumed_order_says_when_its_erp_header_keeps_the_earlier_requirements():
    """接着录上一次那一张时表头不重交（改已有订单的表头没在真 ERP 上验过）：两次之间改过加工要求，结果里照实说。"""
    conn = db.connect(":memory:")
    oid, _ = order_ops.create_order(conn, customer="嘉林建设集团有限公司", project_name="尊御府")
    erp_entry.save(conn, oid, erp_drafts.draft_from_form(DRAFT, layout_key="contract"))
    fake = FakeErp()
    fake.wrong_length_on_line = 2
    with _session(fake) as s:
        plan = order_push.make_plan(s, erp_entry.load(conn, oid), prof=PROF)
        with pytest.raises(ErpError):
            order_push.push_for_order(conn, oid, s, plan)
        fake.wrong_length_on_line = None
        order_push.set_requirements(plan, DRAFT["requirements"] + ["注意：轻拿轻放"])
        result, said = order_push.push_for_order(conn, oid, s, plan)
    assert len(fake.headers_posted) == 1 and "轻拿轻放" not in fake.orders[result["djno"]]["QltyMem"]
    assert result["header_kept"] == ["加工要求"]
    assert f"{result['djno']} 的表头是上一次建的，这次改的加工要求没有写进 ERP。" in said


def test_requirements_edited_last_time_are_carried_only_while_the_contract_is_the_same():
    saved = {"requirements": ["磨边：精磨四边；", "包装：铁架"], "requirements_source": ["磨边：精磨四边；"]}
    draft = {"requirements": ["磨边：精磨四边；"], "customer": "某客户"}
    got = order_push.carry_requirements(draft, saved)
    assert got["requirements"] == ["磨边：精磨四边；", "包装：铁架"] and got["requirements_source"] == ["磨边：精磨四边；"]
    assert draft == {"requirements": ["磨边：精磨四边；"], "customer": "某客户"}        # 传进来的不改
    changed = {"requirements": ["磨边：粗磨；"]}                                       # 合同换过：不带
    assert order_push.carry_requirements(changed, saved) is changed
    assert order_push.carry_requirements(draft, {}) is draft and order_push.carry_requirements(draft, None) is draft
