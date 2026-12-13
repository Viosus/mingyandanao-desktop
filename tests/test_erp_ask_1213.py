"""录进 ERP：程序整理成 ERP 的格式，整理不了的在订单助手卡上一项一题问（2026-12-13 用户：「所有的信息都要整理成可以直接进入erp的
格式……有很多不清楚不明白的地方直接通过ai窗口问用户就行了」）。

bll 那一半：`order_push` 新认的几样（包装 / 运输方式照 ERP 下拉认、交货日期写天数）、`bll/order_assist/erp_ask.py` 排题与答、
`flow.questions` 把读完 ERP 那几题排最前面。假 ERP（`tests/erp_fake.py`），零联网。
"""

from __future__ import annotations

import copy
import time

import pytest

from bll.erp_api import order_push, product_name
from bll.erp_api.session import ErpSession
from bll.order_assist import erp_ask, flow
from bll.order_assist import text as T
from tests.erp_fake import FakeErp, URL

PROF = {"erp": {"url": URL, "order_prefix": "JX", "requirements_join": "&",
                "order_defaults": {"SoType": "001", "SoTypeName": "普通订单", "SoType2": "内销", "OursNo": "01",
                                   "MinMJ": 0.5}}}
DRAFT = {
    "status": "pending", "layout": "contract", "customer": "嘉林建设集团有限公司", "customer_no": "",
    "project_name": "尊御府", "salesman": "翟某", "order_date": "2026-11-18", "delivery_date": "2026-11-25",
    "delivery_mode": "甲方自提", "requirements": ["磨边：精磨四边；"],
    "items": [{"glass_no": "A-1", "product_config": "6mm白玻", "width_mm": "1000", "height_mm": "2000", "qty": "2",
               "unit_price": "120"}],
}


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(product_name, "program_rules", lambda: [])
    erp_ask.drop_all()
    yield
    erp_ask.drop_all()


def _ask(fake: FakeErp | None = None, **more) -> erp_ask.ErpAsk:
    fake = fake or FakeErp()
    draft = copy.deepcopy(dict(DRAFT, **more))
    session = ErpSession(URL, "2026017", "pw", transport=fake.transport())
    plan = order_push.make_plan(session, draft, prof=PROF)
    return erp_ask.ErpAsk(order_id=7, draft=draft, session=session, plan=plan)


def _kinds(ask) -> list[str]:
    return [erp_ask.parse_qid(q.qid)[0] for q in erp_ask.questions(ask)]


def _q(ask, kind: str):
    return next(q for q in erp_ask.questions(ask) if erp_ask.parse_qid(q.qid)[0] == kind)


# ---------------------------------------------------------------- 程序整理得了的不问

def test_a_clean_order_only_asks_whether_to_push_with_a_summary():
    ask = _ask()
    assert _kinds(ask) == ["go"]
    q = erp_ask.questions(ask)[0]
    assert q.title == T.Q_ERP_GO
    assert q.head == "客户：嘉林建设集团有限公司；项目：尊御府；明细 1 行 2 片；审到生效"
    assert [o.label for o in q.options] == [T.ERP_GO, T.ERP_WINDOW]
    assert erp_ask.apply(ask, q.qid, "go:").action == "go"


def test_packaging_and_transport_are_read_against_erps_own_lists():
    ask = _ask(requirements=["磨边：精磨四边；", "标准木箱包装，自提。"])
    assert ask.plan.pack_type == "标准木箱"         # 「标准木箱包装」与 ERP 下拉里的「标准木箱」互相包含、恰好一项
    assert ask.plan.fh_type == "自提"               # 本厂资料没配对照表：照 ERP 运输方式那一份认
    assert order_push.pick_option("垫珍珠棉", ["不需包装", "垫珍珠棉"]) == "垫珍珠棉"
    assert order_push.pick_option("贴膜", ["双面贴膜", "单面贴膜"]) == ""      # 沾边的不止一项：不猜
    assert order_push.pick_option("", ["送货"]) == ""


def test_a_delivery_written_in_days_counts_from_the_order_date():
    ask = _ask(delivery_date="工期20天")
    assert ask.plan.delivery_date == "2026-12-08"
    assert order_push._delivery("7～10天", "2026-11-18") == ""                 # noqa: SLF001 - 两个数：不猜
    assert order_push._delivery("2026.12.1", "2026-11-18") == "2026-12-01"   # noqa: SLF001


# ---------------------------------------------------------------- 问

def test_an_unknown_customer_is_asked_first_and_typed_names_must_be_in_erp():
    ask = _ask(customer="某某不认识的公司")
    assert _kinds(ask)[0] == "customer" and _kinds(ask)[-1] == "blocked"
    q = _q(ask, "customer")
    assert q.other and q.options[-1].label.startswith("新建客户")
    got = erp_ask.apply(ask, q.qid, flow.OTHER, "谁也不是")
    assert not got.changed and got.said == "ERP 里没有「谁也不是」。"
    got = erp_ask.apply(ask, q.qid, flow.OTHER, "嘉林")          # 简称照 ERP 客户档案认
    assert got.changed and ask.plan.customer["CTNo"] == "01169"
    assert "customer" not in _kinds(ask)


def test_a_new_customer_asks_its_erp_fields_and_fills_the_salesman_too():
    ask = _ask(customer="某某不认识的公司", salesman="不在ERP里的人")
    q = _q(ask, "customer")
    assert erp_ask.apply(ask, q.qid, "new:").changed
    assert ask.plan.new_customer is not None and ask.plan.new_customer.name == "某某不认识的公司"
    kinds = _kinds(ask)
    assert {"fcat", "province", "region", "new_salesman"} <= set(kinds)
    fcat = _q(ask, "fcat")
    assert erp_ask.apply(ask, fcat.qid, fcat.options[0].key).changed and ask.plan.new_customer.fcat
    sales = _q(ask, "new_salesman")
    assert erp_ask.apply(ask, sales.qid, "v:邱某").changed
    assert ask.plan.new_customer.salesman == "邱某" and ask.plan.salesman == "邱某"   # 这一单写的那一位不在 ERP 里：一并换上
    assert "salesman" not in _kinds(ask)


def test_a_salesman_not_in_erp_is_asked_with_the_close_one_recommended():
    ask = _ask(salesman="翟某某")
    q = _q(ask, "salesman")
    assert [o.label for o in q.options if o.recommended] == ["翟某"]
    assert erp_ask.apply(ask, q.qid, "v:翟某").changed and ask.plan.salesman == "翟某"
    assert "salesman" not in _kinds(ask)


def test_an_unmatched_product_takes_a_typed_erp_name():
    ask = _ask(items=[dict(DRAFT["items"][0], product_config="神秘玻璃X")])
    q = _q(ask, "product")
    assert q.title == "第 1 行「神秘玻璃X」在 ERP 里是哪个产品？"
    assert not erp_ask.apply(ask, q.qid, flow.OTHER, "没有这个").changed
    assert erp_ask.apply(ask, q.qid, flow.OTHER, "8mm超白钢化").changed
    assert ask.plan.lines[0]["item"]["ItemName"] == "8mm超白钢化"


def test_prices_dates_and_packaging_are_typed_or_picked():
    ask = _ask(items=[dict(DRAFT["items"][0], unit_price="")], delivery_date="",
               requirements=["磨边：精磨四边；", "铁架+裸片，自提。"])
    assert {"price", "delivery", "pack"} <= set(_kinds(ask))
    price = _q(ask, "price")
    got = erp_ask.apply(ask, price.qid, flow.OTHER, "abc")
    assert not got.changed and got.said == "单价要是大于 0 的数"
    assert erp_ask.apply(ask, price.qid, flow.OTHER, "120").changed and ask.plan.lines[0]["price"] == 120
    when = _q(ask, "delivery")
    assert not erp_ask.apply(ask, when.qid, flow.OTHER, "过几天").changed
    assert erp_ask.apply(ask, when.qid, flow.OTHER, "10天").changed and ask.plan.delivery_date == "2026-11-28"
    pack = _q(ask, "pack")
    assert pack.head == "合同上写的：铁架+裸片"
    assert erp_ask.apply(ask, pack.qid, "new:").changed
    assert ask.plan.pack_type == ask.plan.new_entries["pack"] == "铁架+裸片"
    assert _kinds(ask) == ["go"]


def test_answers_go_through_flow_and_record_a_line():
    ask = _ask(salesman="翟某某")
    q = _q(ask, "salesman")
    plan = flow.answer_plan(q, "v:翟某")
    assert plan == {"do": flow.DO_ERP_ANSWER, "key": "v:翟某", "shown": "翟某"}
    assert flow.answer_line(q, plan) == "业务员：翟某"
    other = flow.answer_plan(q, flow.OTHER, "  翟  某 ")
    assert other["do"] == flow.DO_ERP_ANSWER and other["text"] == "翟 某"


# ---------------------------------------------------------------- 排进卡里、记着的那一份

def test_flow_puts_the_erp_questions_first_and_drops_the_old_push_question():
    from bll.order_assist.card import Card
    from bll.order_assist import stage as st

    card = Card(order_id=7, stage=st.READY_ERP, actions=("erp",))
    assert [q.title for q in flow.questions(card)] == [T.Q_ERP]
    erp_ask.mark_reading(7, True)
    assert [q.title for q in flow.questions(card)] == [T.ERP_READING]
    ask = _ask(salesman="翟某某")
    erp_ask.hold(ask)
    titles = [q.title for q in flow.questions(card)]
    assert titles[0] == T.Q_ERP_SALESMAN and titles[-1] == T.Q_ERP_BLOCKED and T.Q_ERP not in titles
    done = Card(order_id=7, stage=st.DONE)
    assert flow.questions(done)[0].title == T.Q_ERP_SALESMAN          # 录过的单又点了「录进 ERP」：照样问


def test_a_held_ask_goes_stale_and_closes_its_session(monkeypatch):
    ask = _ask()
    erp_ask.hold(ask)
    assert erp_ask.active(7) is ask
    closed = []
    monkeypatch.setattr(ask.session, "close", lambda: closed.append(1))
    ask.touched = time.monotonic() - erp_ask.STALE_MINUTES * 60 - 1
    assert erp_ask.active(7) is None and closed == [1]
    fresh = _ask()
    erp_ask.hold(fresh)
    erp_ask.drop(7, close=False)
    assert erp_ask.active(7) is None


def test_a_sentence_on_the_contract_picks_one_erp_option_without_adding_anything():
    """包装、运输照 ERP 自己那两份下拉认：一模一样的、恰好一项互相包含的、几项都写着时把别的都包住的那一项；
    「A+B」那种要两样都写了才算（只写「珍珠棉」不替人添一个木箱），分不出回空串交给卡上问。"""
    packs = ["铁架+裸片", "木箱", "珍珠棉+木箱", "裸片"]
    assert order_push.pick_option("铁架裸片，自提。", packs) == "铁架+裸片"
    assert order_push.pick_option("木箱包装", packs) == "木箱"
    assert order_push.pick_option("珍珠棉+木箱包装，送货", packs) == "珍珠棉+木箱"
    assert order_push.pick_option("裸片，自提", packs) == "裸片"
    assert order_push.pick_option("珍珠棉", packs) == ""
    assert order_push.pick_option("木箱裸片", packs) == ""
    assert order_push.pick_option("", packs) == ""
    assert order_push.pick_option("甲方自提", ["自提", "送货", "代办运输"]) == "自提"
