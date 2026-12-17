# -*- coding: utf-8 -*-
"""2026-10-19 比对组组5（客户报价单 xlsx + 聊天截图 → 加工承揽合同）照员工合同改出来的那几处程序口径，与用户的十四条拍板
（1A 2A 3A 4A 5A 6 7A 8 9B 10 11A 12B 13A 14A）。全是合成样本，真实客户单据不进 git。

写死在程序里的：
1. 报价单的表头「位置」当编号、「配置」一行一个、「半径」列、「平方数」、两列价只收「合同单价」（`piece_table`）。
2. 同一张表里连着几行的配置只差一个逐行加一的数字，是表格拖出来的，按第一行统一（13A，`sheet_facts.unify_autofill`）。
3. 半径列有数的那几片是弯玻璃：半径写进编号下一行、配置可以写「弯」、单独一种产品（4A，`sheet_facts`）。
4. 模型抄回的单价乘面积对不上金额、原文里另一列价对得上：单价换成那一列（5A，`form_check`）。
5. 「4万」读成 40000（6，`ai_convert.cn_money` / `num_in_text`）。
6. 原件写着「工期 N 天」：交货时间 = 订货时间往后 N 天（7A，`ai_form._delivery_from_lead`）。
7. 填表那一次只带「填什么」的规则，「怎么写」的规则挪到写法整理那一步、程序逐句核（14A，`wording_pass`）。
8. 程序规则「原件写了也问」（`even_if_present`）、本厂给随程序发的写法交改法（`replace_shipped`，1A）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

openpyxl = pytest.importorskip("openpyxl")


# ---------------------------------------------------------------- 1. 报价单的表头

def _quote_book(path: Path) -> Path:
    """客户报价单的样子（数字是编的）：「位置」当编号、配置一行一个、客户价格与合同单价两列并排、最后一列半径。"""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["某某项目 玻璃报价单"])
    ws.append(["位置", "配置", "高度", "宽度", "数量", "平方数/㎡", "客户价格", "合同单价", "金额", "半径"])
    ws.append(["GS-03/MQ4-04", "6超白钢+12A+6超白钢", 2400, 1200, 2, 5.76, 300, 280, 1612.8, None])
    ws.append(["GS-05", "8超白半钢+1.52PVB+8超白半钢", 2000, 1000, 1, 2, 500, 450, 900, 1500])
    wb.save(path)
    return path


def test_a_quote_sheet_reads_position_as_glass_no_and_takes_the_contract_price(tmp_path) -> None:
    from tests.probes_column_map import read as parse_material_list

    ml = parse_material_list(str(_quote_book(tmp_path / "报价单.xlsx")))
    lines = [line for sheet in ml.sheets for line in sheet.lines]
    assert [x.glass_no for x in lines] == ["GS-03/MQ4-04", "GS-05"], [vars(x) for x in lines]
    assert lines[0].product_config == "6超白钢+12A+6超白钢"
    assert lines[1].product_config == "8超白半钢+1.52PVB+8超白半钢"
    assert (lines[0].unit_price, lines[1].unit_price) == (280.0, 450.0), "单价取「合同单价」那一列，不取客户价格"
    assert (lines[0].amount, lines[1].amount) == (1612.8, 900.0)
    assert lines[0].radius_mm is None and lines[1].radius_mm == 1500.0


def test_the_curved_piece_gets_its_radius_under_the_glass_no_and_its_own_product(tmp_path) -> None:
    from bll.formats import sheet_facts
    from bll.formats.content import read_content

    content = read_content(str(_quote_book(tmp_path / "报价单.xlsx")))
    facts = sheet_facts.collect(content)
    assert facts.has_rows and len(facts.rows) == 2
    assert facts.rows[0]["glass_no"] == "GS-03/MQ4-04" and not facts.rows[0].get("curved")
    assert facts.rows[1]["glass_no"] == "GS-05\nR1500" and facts.rows[1]["curved"] is True
    assert facts.configs == ["6超白钢+12A+6超白钢", "8超白半钢+1.52PVB+8超白半钢" + sheet_facts.CURVED_MARK]
    assert not any("公式" in n for n in facts.notes), facts.notes      # 报价单没有单件面积列，不算「没算出来」


# ---------------------------------------------------------------- 2. 拖出来的配置

def test_autofilled_configs_are_unified_to_the_first_row() -> None:
    from bll.formats.sheet_facts import unify_autofill

    rows = [{"product_config": f"6超白钢+{n}A+6超白钢"} for n in range(8, 26)]
    said = unify_autofill(rows)
    assert all(r["product_config"] == "6超白钢+8A+6超白钢" for r in rows)
    assert len(said) == 1 and "8 到 25" in said[0] and "第 1 行" in said[0]
    # 两行的分不清是拖的还是两种；隔 2 的不是拖的；真不一样的不动
    two = [{"product_config": "6超白钢+8A+6超白钢"}, {"product_config": "6超白钢+9A+6超白钢"}]
    assert unify_autofill(two) == [] and two[1]["product_config"] == "6超白钢+9A+6超白钢"
    by_two = [{"product_config": f"{n}超白钢"} for n in (6, 8, 10)]
    assert unify_autofill(by_two) == [] and by_two[2]["product_config"] == "10超白钢"
    mixed = [{"product_config": "6超白钢+12A+6超白钢"}, {"product_config": "6超白钢+12Ar+6超白钢"},
             {"product_config": "6超白钢+12A+8超白钢"}]
    assert unify_autofill(mixed) == []


# ---------------------------------------------------------------- 3. 配置名那道闸放开的几样

def test_the_config_guard_allows_bend_only_for_curved_rows() -> None:
    from bll.formats import sheet_facts

    src, dst = "8超白半钢+1.52PVB+8超白半钢", "8mm超白弯半钢化+1.52PVB+8mm超白弯半钢化"
    rows = [{"product_config": src, "curved": True}]
    n, rejected = sheet_facts.apply_config_names(
        rows, [{"原文": src + sheet_facts.CURVED_MARK, "写成": dst}], cfg={})
    assert n == 1 and rows[0]["product_config"] == dst and not rejected
    flat = [{"product_config": src}]
    n, rejected = sheet_facts.apply_config_names(flat, [{"原文": src, "写成": dst}], cfg={})
    # 平板那一种不收「弯」：2026-12-17 起只去掉「弯」、别的照收（用户组5「两处都改」②，原先整条不采用、印程序写好的那一份——
    # 这一条两样印出来一样），说一句去掉了「弯」
    assert n == 1 and flat[0]["product_config"] == "8mm超白半钢化+1.52PVB+8mm超白半钢化" and rejected and "弯" in rejected[0]


def test_the_film_code_may_leave_the_config_when_the_original_has_it() -> None:
    from bll.formats import sheet_facts

    src, dst = "6超白QDE11-58双银Low-E钢+12A+6超白钢", "6mm超白双银Low-E钢化+12A+6mm超白钢化"
    rows = [{"product_config": src}]
    n, _ = sheet_facts.apply_config_names(rows, [{"原文": src, "写成": dst}], cfg={},
                                          context="膜系 QDE11-58，膜面在室外看第二面")
    assert n == 1 and rows[0]["product_config"] == dst
    # 2026-11-14 用户拍板写死：膜系号一律不写进产品名称（程序拿掉，`sheet_facts._strip_name_extras`），原件的说明里有没有
    # 这个号都一样——它照旧在原件的配置那一格里，加工要求「膜系」那一行从那儿抄
    rows = [{"product_config": src}]
    n, rejected = sheet_facts.apply_config_names(rows, [{"原文": src, "写成": dst}], cfg={}, context="别的话")
    assert n == 1 and rows[0]["product_config"] == dst and not rejected


def test_super_energy_film_is_no_silver_lowe_when_the_quote_says_so() -> None:
    from bll.formats import sheet_facts

    src, dst = "6超白超级节能膜钢+12A+6超白钢", "6mm超白无银Low-e钢化+12A+6mm超白钢化"
    rows = [{"product_config": src}]
    n, _ = sheet_facts.apply_config_names(rows, [{"原文": src, "写成": dst}], cfg={},
                                          context="备注：超级节能膜为无银Low-e")
    assert n == 1 and rows[0]["product_config"] == dst
    rows = [{"product_config": src}]
    n, rejected = sheet_facts.apply_config_names(rows, [{"原文": src, "写成": dst}], cfg={}, context="")
    assert n == 0 and rejected


# ---------------------------------------------------------------- 4. 两列价取对得上金额的那一列

def test_a_unit_price_from_the_other_column_is_swapped_for_the_one_that_matches_the_amount() -> None:
    from bll.formats.form_check import verify

    source = ("位置 配置 高度 宽度 数量 平方数 客户价格 合同单价 金额\n"
              "GS-03 6超白钢+12A+6超白钢 2400 1200 2 5.76 300 280 1612.8\n")
    obj = {"items": [{"product_config": "6超白钢+12A+6超白钢", "glass_no": "GS-03", "height_mm": "2400",
                      "width_mm": "1200", "qty": "2", "area_m2": "5.76", "unit_price": "300", "amount": "1612.8"}]}
    rep = verify(obj, source, layout_key="contract", template="", cfg={}, rows_by_program=False, row_reference=None)
    assert obj["items"][0]["unit_price"] == "280", rep.flags
    assert obj["items"][0]["amount"] == "1612.8"
    assert any("合同单价" in f for f in rep.flags)


# ---------------------------------------------------------------- 5. 「4万」是数

def test_chinese_money_units_are_numbers() -> None:
    from bll.formats.ai_convert import cn_money, num_in_text

    assert cn_money("4万") == 40000 and cn_money("1.5万") == 15000 and cn_money("3千") == 3000
    assert cn_money("40000") == 40000 and cn_money("四万") is None
    assert num_in_text("40000", "定金4万，余款发货前付清")
    assert not num_in_text("40000", "定金4千")


def test_a_deposit_written_only_in_the_chat_is_taken_and_said() -> None:
    from bll.formats.ai_form import _deposit_in_source, _money_in_plain

    got, said = _deposit_in_source("客户：定金4万，其余发货前付清。工期30天。")
    assert got == 40000 and "4万" in said and "40000" in said
    assert _deposit_in_source("预付定金 0.00 应结算货款 93395.15") == (None, "")
    assert _deposit_in_source("定金4万；另一份写定金5万") == (None, "")       # 两个数不替人挑
    obj = {"deposit": "4万", "balance": None, "total_amount": "1.2万"}
    _money_in_plain(obj)
    assert obj["deposit"] == "40000" and obj["total_amount"] == "12000" and obj["balance"] is None


# ---------------------------------------------------------------- 6. 工期

def test_lead_days_in_the_original_give_the_delivery_date() -> None:
    from bll.formats.ai_form import _delivery_from_lead

    when, said = _delivery_from_lead("2026 年 10月 19日", "聊天：工期30天，定金4万")
    assert when == "2026 年 11月 18日" and "30 天" in said
    assert _delivery_from_lead("2026 年 10月 19日", "工期25-30天") == ("", "")      # 范围不猜
    assert _delivery_from_lead("2026 年 10月 19日", "工期30天；另一份写交期45天") == ("", "")
    assert _delivery_from_lead("", "工期30天") == ("", "")                            # 订货时间读不出就不凑
    assert _delivery_from_lead("2026 年 10月 19日", "交货日期：2026-11-01") == ("", "")


# ---------------------------------------------------------------- 7. 写法整理那一步

def _page(slug: str, title: str, body: str = "正文", **over):
    from bll.knowledge.model import Page

    kw = dict(feature="format", layout="forms", kind="rule", priority=2, status="confirmed", source="shipped",
              id=f"shipped:t/{slug}")
    kw.update(over)
    return Page(slug=slug, title=title, body=body, **kw)


_GRIND_FILL = ("rule:27", "when_missing", {"name": "磨边", "detect": ["磨"], "mode": "fill", "value": "精磨四边",
                                         "bare": True})


def test_rules_split_by_title_into_fill_and_wording() -> None:
    from bll.formats.wording_pass import split_rules

    pages = [_page("a", "需方和项目名称怎么认"), _page("b", "玻璃配置（product_config）写全称，不照抄简写"),
             _page("c", "加工要求规则按此顺序"), _page("d", "加工要求最右边那一栏怎么填"), _page("e", "编号照「位置」列原样抄")]
    fill, configs, reqs = split_rules(pages)
    assert [p.slug for p in fill] == ["a", "d", "e"]
    assert [p.slug for p in configs] == ["b"] and [p.slug for p in reqs] == ["c"]


class _Asks:
    """按顺序回答的假 `_ask`，记下每一次的提示词。"""

    def __init__(self, *replies: dict) -> None:
        self.replies = list(replies)
        self.prompts: list[str] = []

    def __call__(self, prompt, *, cfg=None, progress=None, pdf=None, should_stop=None):
        self.prompts.append(prompt)
        return (self.replies.pop(0) if self.replies else {}), ""


_SOURCE = ("报价单\n位置 配置 高度 宽度 数量 平方数 客户价格 合同单价 金额 半径\n"
           "GS-01 6超白钢+12A+6超白钢 2400 1200 2 5.76 300 280 1612.8\n"
           "GS-05 8超白半钢+1.52PVB+8超白半钢 2000 1000 1 2 500 450 900 1500\n"
           "聊天记录：膜系QDE11-58，膜面在室外看第二面。粗磨四边，正弯。中空黑色铝条，胶深8mm。定金1千，工期30天。\n")


def _model_obj() -> dict:
    return {"items": [{"product_config": "6超白钢+12A+6超白钢", "glass_no": "GS-01"},
                      {"product_config": "8超白半钢+1.52PVB+8超白半钢", "glass_no": "GS-05\nR1500"}],
            "requirements": "项目名称：某项目\n膜系QDE11-58，膜面在室外看第二面\n粗磨四边\n钢化：正弯\n中空：黑色铝条，胶深8mm"}


def test_the_wording_pass_rewrites_configs_and_vets_every_requirement_line(monkeypatch) -> None:
    from bll.formats import ai_form, wording_pass
    from bll.formats.sheet_facts import CURVED_MARK

    asks = _Asks(
        {"configs": [{"原文": "6超白钢+12A+6超白钢", "写成": "6mm超白钢化+12A+6mm超白钢化"},
                     {"原文": "8超白半钢+1.52PVB+8超白半钢" + CURVED_MARK,
                      "写成": "8mm超白弯半钢化+1.52PVB+8mm超白弯半钢化"}]},
        {"requirements": ["项目名称：某项目", "膜系QDE11-58，膜面在室外看第二面；", "粗磨四边。",
                          "钢化：正弯，打CCC标；", "中空：黑铝，胶深8mm，胶深12mm；", "此单价含运费120元。"]})
    monkeypatch.setattr(ai_form, "_ask", asks)
    obj = _model_obj()
    pages = [_page("a", "需方和项目名称怎么认"), _page("b", "玻璃配置写全称"), _page("c", "加工要求规则按此顺序")]
    res = wording_pass.run(obj, source_text=_SOURCE, rule_pages=pages, facts=None, program_rules=[_GRIND_FILL],
                           layout_key="contract", cfg={})
    assert res.ran and res.calls == 2 and not res.error
    # 配置：平板的照改，弯的那一种按编号下面的 R 行认出来、许写「弯」。聊天写了「胶深8mm」= 用结构胶合片，
    # 中空层由程序补「(结)」（2026-11-01 比对组组10：胶深说的就是结构胶，规则「玻璃配置写全称」本来就这么写）
    assert obj["items"][0]["product_config"] == "6mm超白钢化+12A(结)+6mm超白钢化"
    assert obj["items"][1]["product_config"] == "8mm超白弯半钢化+1.52PVB+8mm超白弯半钢化"
    assert res.config_changed == 2
    lines = obj["requirements"].splitlines()
    assert "项目名称：某项目" not in lines                               # 程序自己贴
    assert "膜系QDE11-58，膜面在室外看第二面；" in lines                   # 膜系号、面都在原件里
    assert "精磨四边。" in lines and "粗磨四边。" not in lines              # 矩形默认精磨四边（用户拍板 10）
    assert "钢化：正弯；" in lines                                        # 正弯原件有；CCC 原件没有，那一截拿掉
    assert "中空：黑铝，胶深8mm；" in lines                                # 胶深 8 原件有、12 没有
    assert not any("120" in x for x in lines)                            # 原件没有的数整行拿掉
    assert res.requirements_changed and not res.asks
    assert any("CCC" in d for d in res.dropped) and any("120" in d for d in res.dropped)
    # 两次问的规则只给那一组；原件整份给（2026-12-17 起不再按关键词挑行，报价单那几行也在）
    assert "玻璃配置写全称" in asks.prompts[0] and "加工要求规则按此顺序" not in asks.prompts[0]
    assert "加工要求规则按此顺序" in asks.prompts[1] and "需方和项目名称怎么认" not in asks.prompts[1]
    assert CURVED_MARK in asks.prompts[0]
    assert "报价单" in asks.prompts[1] and "胶深8mm" in asks.prompts[1]


def test_an_odd_shape_in_the_original_turns_the_grinding_line_into_a_question(monkeypatch) -> None:
    from bll.formats import ai_form, wording_pass

    asks = _Asks({"requirements": ["精磨直边，异形边粗磨。", "钢化：正弯；"]})
    monkeypatch.setattr(ai_form, "_ask", asks)
    obj = {"items": [], "requirements": "异形边粗磨，直边精磨\n正弯"}
    res = wording_pass.run(obj, source_text="聊天：有两块异形玻璃，异形边粗磨，直边精磨，正弯。",
                           rule_pages=[_page("c", "加工要求规则按此顺序")], facts=None,
                           program_rules=[_GRIND_FILL], layout_key="contract", cfg={})
    assert res.ran and [a.name for a in res.asks] == ["磨边"]
    assert res.asks[0].prefill == "精磨直边，异形边粗磨" and res.asks[0].bare
    assert "磨" not in obj["requirements"] and "钢化：正弯；" in obj["requirements"]


def test_a_failed_wording_call_leaves_the_form_untouched(monkeypatch) -> None:
    from bll.formats import ai_form, wording_pass

    def broken(prompt, **_kw):
        return {}, "连不上模型服务"

    monkeypatch.setattr(ai_form, "_ask", broken)
    obj = _model_obj()
    before = json.dumps(obj, ensure_ascii=False)
    res = wording_pass.run(obj, source_text=_SOURCE, rule_pages=[_page("b", "玻璃配置写全称"),
                                                                   _page("c", "加工要求规则按此顺序")],
                           facts=None, program_rules=[], layout_key="contract", cfg={})
    assert not res.ran and "连不上模型服务" in res.error
    assert json.dumps(obj, ensure_ascii=False) == before


@pytest.mark.wording_pass
def test_the_pass_is_only_for_layouts_with_a_requirements_column() -> None:
    from bll.formats import wording_pass

    assert wording_pass.enabled_for("contract", {}) and wording_pass.enabled_for("order", {})
    assert not wording_pass.enabled_for("statement", {}) and not wording_pass.enabled_for("detail", {})
    assert not wording_pass.enabled_for("contract", {"wording": {"enabled": False}})
    conf = wording_pass.settings({"wording": {"replace_review": False}})
    assert conf["replace_review"] is False and conf["enabled"] is True


class _Script:
    """按顺序回话的假模型（`llm_client.chat`）；记下每一次的消息。"""

    def __init__(self, *replies: dict) -> None:
        self.replies = [json.dumps(r, ensure_ascii=False) for r in replies]
        self.calls: list[dict] = []

    def __call__(self, messages, **kw):
        from bll.ai.llm_client import ChatResult

        self.calls.append({"messages": messages, **kw})
        reply = self.replies.pop(0) if self.replies else "{}"
        cb = kw.get("stream_cb")
        if cb is not None:
            cb(reply)
        return ChatResult(content=reply, finish_reason="stop")


def _prompt_of(call: dict) -> str:
    return "\n".join(str(m.get("content")) for m in call["messages"] if isinstance(m.get("content"), str))


@pytest.mark.wording_pass
def test_fill_doc_form_fills_first_then_tidies_the_wording(monkeypatch) -> None:
    import bll.ai.llm_client as client
    from bll.formats import ai_form
    from bll.formats.content import Content
    from bll.formats.sheet_facts import CURVED_MARK
    from bll.knowledge import sources

    program = _page("p-grind", "磨边", body="", extra={"enforce": "program", "type_code": "when_missing",
                                                      "params": dict(_GRIND_FILL[2])})
    pages = [_page("a", "需方和项目名称怎么认", body="需方是下单那一家。"),
             _page("b", "玻璃配置写全称", body="厚度后面补 mm，钢写钢化。"),
             _page("c", "加工要求规则按此顺序", body="加工要求一样一行，不编号。"), program]
    monkeypatch.setattr(sources, "load_shipped", lambda: (pages, []))
    fill = {"customer": "某客户", "contract_no": None, "project_name": None, "order_date": "2026 年 10月 19日",
            "delivery_date": None, "delivery_mode": None, "customer_address": None, "customer_rep": None,
            "customer_tel": None, "customer_bank": None, "customer_bank_account": None, "customer_tax_no": None,
            "requirements": _model_obj()["requirements"],
            "items": [{"product_config": "6超白钢+12A+6超白钢", "glass_no": "GS-01", "height_mm": "2400",
                       "width_mm": "1200", "qty": "2", "area_m2": "5.76", "unit_price": "280", "amount": "1612.8"},
                      {"product_config": "8超白半钢+1.52PVB+8超白半钢", "glass_no": "GS-05\nR1500", "height_mm": "2000",
                       "width_mm": "1000", "qty": "1", "area_m2": "2", "unit_price": "450", "amount": "900"}],
            "extras": [], "total_qty": None, "total_area": None, "total_amount": None, "deposit": None,
            "balance": None, "texts": [], "note": ""}
    script = _Script(
        fill,
        {"configs": [{"原文": "6超白钢+12A+6超白钢", "写成": "6mm超白钢化+12A+6mm超白钢化"},
                     {"原文": "8超白半钢+1.52PVB+8超白半钢" + CURVED_MARK,
                      "写成": "8mm超白弯半钢化+1.52PVB+8mm超白弯半钢化"}]},
        {"requirements": ["项目名称：某项目", "膜系QDE11-58，膜面在室外看第二面；", "粗磨四边。", "钢化：正弯；",
                          "中空：黑铝，胶深8mm；"]})
    monkeypatch.setattr(client, "chat", script)
    source = "需方：某客户\n订货时间：2026 年 10月 19日\n" + _SOURCE
    form = ai_form.fill_doc_form(Content(path="报价.pdf", kind="pdf_text", fmt="pdf_text", text=source, ok=True),
                                 "contract")
    assert form.ok, form.note
    assert len(script.calls) == 3, "填表、配置、加工要求各一次；复查那一轮不再跑"
    first, second, third = (_prompt_of(c) for c in script.calls)
    assert "需方和项目名称怎么认" in first and "玻璃配置写全称" not in first and "加工要求规则按此顺序" not in first
    assert "玻璃配置写全称" in second and "加工要求规则按此顺序" in third
    assert form.wording is not None and form.wording.ran
    assert form.rule_titles == ["需方和项目名称怎么认", "玻璃配置写全称", "加工要求规则按此顺序"]
    assert form.data["items"][0]["product_config"] == "6mm超白钢化+12A(结)+6mm超白钢化"      # 胶深8mm = 用结构胶（组10）
    assert form.data["items"][1]["product_config"] == "8mm超白弯半钢化+1.52PVB+8mm超白弯半钢化"
    req = form.data["requirements"]
    assert "精磨四边。" in req and "粗磨" not in req and "项目名称" not in req and "膜系QDE11-58" in req
    assert req.count("磨") == 1, req                                     # 程序规则不再补第二行磨边
    assert form.data["delivery_date"] == "2026 年 11月 18日"            # 工期 30 天
    assert form.data["deposit"] == 1000 and any("定金1千" in f for f in form.flags)
    assert any("工期 30 天" in f for f in form.flags)


@pytest.mark.wording_pass
def test_with_no_wording_rules_the_fill_prompt_is_unchanged(monkeypatch) -> None:
    import bll.ai.llm_client as client
    from bll.formats import ai_form
    from bll.formats.content import Content
    from bll.knowledge import sources

    pages = [_page("a", "需方和项目名称怎么认", body="需方是下单那一家。")]
    monkeypatch.setattr(sources, "load_shipped", lambda: (pages, []))
    fill = {"customer": "某客户", "order_date": "2026 年 10月 19日", "requirements": "粗磨四边", "items": []}
    script = _Script(fill)
    monkeypatch.setattr(client, "chat", script)
    form = ai_form.fill_doc_form(Content(path="a.pdf", kind="pdf_text", fmt="pdf_text",
                                         text="需方：某客户\n订货时间：2026 年 10月 19日\n粗磨四边\n", ok=True),
                                 "contract")
    assert form.ok and len(script.calls) == 1 and form.wording is None
    assert "需方和项目名称怎么认" in _prompt_of(script.calls[0])


def test_the_items_field_does_not_ask_for_configs_when_the_pass_takes_them() -> None:
    from bll.formats import sheet_facts
    from bll.formats.ai_form import _program_items_field

    facts = sheet_facts.SheetFacts()
    facts.rows = [{"product_config": "6超白钢", "curved": True}]
    facts.configs = ["6超白钢" + sheet_facts.CURVED_MARK]
    asked = _program_items_field(facts)
    assert '"configs"' in asked and sheet_facts.CURVED_MARK in asked and "弯玻璃" in asked
    silent = _program_items_field(facts, ask_configs=False)
    assert '"configs"' not in silent and '"items": []' in silent


# ---------------------------------------------------------------- 8. 程序规则与规则中心

def test_a_program_rule_may_ask_even_when_the_original_wrote_the_process() -> None:
    from bll.rules import program

    params = {"name": "磨边", "detect": ["磨"], "mode": "ask_prefilled", "value": "精磨直边，异形边粗磨",
              "when": "mentions", "about": ["异形", "缺口", "弧形"], "bare": True, "even_if_present": True}
    assert program.validate("when_missing", params) == []
    assert program.validate("when_missing", dict(params, mode="fill")), "补一行的那种原件写了就不该再补"
    applied = program.apply([("rule:40", "when_missing", params)], "精磨四边。\n钢化：正弯；",
                            "两块异形玻璃，异形边粗磨", [], "contract")
    assert [a.name for a in applied.asks] == ["磨边"] and applied.asks[0].prefill == "精磨直边，异形边粗磨"
    quiet = program.apply([("rule:40", "when_missing", params)], "精磨四边。", "矩形玻璃", [], "contract")
    assert not quiet.asks
    assert "原件写了也问" in program.summary("when_missing", params)


def test_the_company_may_replace_a_shipped_wording_rule_only_when_it_says_so(tmp_path) -> None:
    from bll.knowledge import sources
    from bll.rules import store
    from bll.store import db
    from tests.rules_fixtures import rule_rows

    shipped = next(p for p in sources.load_shipped()[0] if p.slug == "fmt-requirements-order")
    conn = db.connect(tmp_path / "rules.db")
    mine = _page("fmt-requirements-order", "加工要求规则按此顺序", body="加工要求一样一行，不编号。", source="db",
                 id="", owner="")
    ok, said, _ref = store.propose(conn, mine, base=shipped, updated_by="t")
    assert not ok and "程序规则" in said, said
    ok, said, ref = store.propose(conn, mine, base=shipped, updated_by="t", replace_shipped=True)
    assert ok, said
    assert any(r[1] == "fmt-requirements-order" for r in rule_rows(conn))
    live, _ = store.confirm_now(conn, ref, updated_by="t")
    assert live


# ---------------------------------------------------------------- 9. 组5 真跑之后补的（2026-10-19 晚）

def test_pickup_words_the_original_never_said_are_dropped(monkeypatch) -> None:
    """底单写「含运费到货价格」，模型写成「裸片，自提。」——「自提」原件里没有依据，那一截拿掉；送至的地点也要在原件里。"""
    from bll.formats import ai_form, wording_pass

    asks = _Asks({"requirements": ["裸片，自提。", "珍珠棉+木箱，送至杭州。", "铁架，送至烟台市某区某某路8号。"]})
    monkeypatch.setattr(ai_form, "_ask", asks)
    obj = {"items": [], "requirements": "含税含运费到货价格\n送至烟台市某区某某路8号"}
    res = wording_pass.run(obj, source_text="以上报价为含税含运费到货价格。送至烟台市某区某某路8号。",
                           rule_pages=[_page("c", "加工要求规则按此顺序")], facts=None, program_rules=[],
                           layout_key="contract", cfg={})
    # 2026-10-19 晚（组6）起包装那几行由程序合成一行：包装只认原件提到的（这里一样没提 → 裸片），
    # 提货取第一条核得上的说法（「自提」「送至杭州」原件里都没有，烟台那个地址有）
    assert obj["requirements"].splitlines() == ["裸片，送至烟台市某区某某路8号。"]
    assert any("合成" in d and "自提" in d and "杭州" in d for d in res.dropped)
    kept = _Asks({"requirements": ["裸片，自提。"]})
    monkeypatch.setattr(ai_form, "_ask", kept)
    obj = {"items": [], "requirements": "裸片，自提"}
    wording_pass.run(obj, source_text="出厂价，裸片自提。", rule_pages=[_page("c", "加工要求规则按此顺序")],
                     facts=None, program_rules=[], layout_key="contract", cfg={})
    assert obj["requirements"] == "裸片，自提。"


def test_the_pass_never_attaches_the_whole_pdf(monkeypatch) -> None:
    """扫描件整份直发那条路原文是空的：这一步不挂 PDF（挂上一次十几分钟），只告诉模型它看不到原件。"""
    from bll.formats import ai_form, wording_pass

    seen: list[dict] = []

    def ask(prompt, *, cfg=None, progress=None, pdf=None, should_stop=None):
        seen.append({"prompt": prompt, "pdf": pdf})
        return {"requirements": ["精磨四边。", "钢化：正弯；"]}, ""

    monkeypatch.setattr(ai_form, "_ask", ask)
    obj = {"items": [], "requirements": "精磨四边\n正弯"}
    wording_pass.run(obj, source_text="", pdf=("a.pdf", b"%PDF-1.4"), rule_pages=[_page("c", "加工要求规则按此顺序")],
                     facts=None, program_rules=[], layout_key="contract", cfg={})
    assert seen and all(call["pdf"] is None for call in seen)
    assert "看不到原件" in seen[0]["prompt"]


def test_freight_the_original_states_is_pasted_even_if_the_model_forgot(jx_company) -> None:
    from bll.formats.ai_form import _apply_wording, _source_says_freight

    assert _source_says_freight("以上报价为含税含运费到货价格") and _source_says_freight("含税含运送至天津")
    assert not _source_says_freight("含税出厂价，不含运费") and not _source_says_freight("")
    out = _apply_wording("裸片，送至烟台。", "", source="以上报价为含税含运费到货价格。")
    assert "此单价含税含运费。" in out.splitlines()
    out = _apply_wording("裸片，自提。", "", source="含税出厂价")
    assert "此单价含税。" in out.splitlines() and "含运费" not in out
