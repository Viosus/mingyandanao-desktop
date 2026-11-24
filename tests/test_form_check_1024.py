# -*- coding: utf-8 -*-
"""2026-10-24 评估「要不要做填表编排器」之后先干的两件便宜事（用户「先把能干的事情干了」）。

① **需方不是聊天记录里的发言人**（`form_check._check_speaker`）：比对组组3 的微信聊天截图抄成字之后，两遍模型都把
   发言人「肖文」填成需方，员工那份需方空着；公司库规则 34 写了「发言人不是需方」照样填——剩下的印错里这一类是大头。
   判据是程序的：需方那几个字在原文里只在发言人的位置出现过（行首后面紧跟时间或冒号、整行只有名字、前面带「@」），
   别处一次都没有。清了由缺漏确认窗问人，绝不替人填一个。
② **填表提示词「原文在前」的排法开关**（`ai_form.compose_fill_prompt` / `prompt.source_first`）：缺省关，老排法逐字节不变；
   开了指令整段挪到原文之后、`restate_tail` 不再接。真跑 A/B 的数见代码地图 02 末节。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bll.formats import ai_form, form_check  # noqa: E402

#: 比对组组3 那张聊天截图抄成字的样子（名字、时间、引用、@ 都照真图的形状）
_CHAT = ("【第 1 份 / 共 2 份：屏幕截图.png】\n"
         "肖文 2026年10月12日 04:30\n"
         "15超白钢化\n"
         "邱爽~超大超厚板玻璃 2026年10月13日 23:25\n"
         "15超白钢化彩釉370元一平方含税出厂价，低温釉方式做，做合同吧。\n"
         "肖文：西安miumiu客供玻璃尺寸_20260919.pdf\n"
         "肖文 2026年10月14日 03:51\n"
         "@张浩雨-锦绣前程 不好意思，这两块开缺口的，你们不要做了。\n")


# ---------------------------------------------------------------- ① 发言人不是需方

def test_a_chat_speaker_is_not_the_customer() -> None:
    obj = {"customer": "肖文"}
    rep = form_check.verify(obj, _CHAT, layout_key="contract")
    assert obj["customer"] is None and rep.cleared == 1
    assert any("发言人" in f and "肖文" in f for f in rep.flags), rep.flags


def test_someone_called_with_an_at_sign_is_not_the_customer_either() -> None:
    obj = {"customer": "张浩雨-锦绣前程"}
    form_check.verify(obj, _CHAT, layout_key="contract")
    assert obj["customer"] is None
    obj = {"customer": "张浩雨"}
    form_check.verify(obj, _CHAT, layout_key="contract")
    assert obj["customer"] is None


def test_a_name_that_also_appears_as_content_is_kept() -> None:
    """原文里别处写着「需方：肖文」，那就是这一单的内容，不动。"""
    obj = {"customer": "肖文"}
    rep = form_check.verify(obj, _CHAT + "需方：肖文\n", layout_key="contract")
    assert obj["customer"] == "肖文" and rep.cleared == 0


def test_a_nickname_is_cleared_even_when_it_carries_a_trade_word() -> None:
    """2026-11-24 用户拍板「都清掉，确认窗里问」：微信昵称「邱爽~超大超厚板玻璃」带着「玻璃」两个字，原先照「带厂名的昵称
    留给人看」印进过合同的需方（24 遍里 2 遍）。行业字不再算单位名；带「~」这类昵称符号的更不算。"""
    obj = {"customer": "邱爽~超大超厚板玻璃"}
    rep = form_check.verify(obj, _CHAT, layout_key="contract")
    assert obj["customer"] is None and any("发言人" in f for f in rep.flags)
    chat = "某某门窗 2026年10月13日 23:25\n15超白钢化\n"
    obj = {"customer": "某某门窗"}
    form_check.verify(obj, chat, layout_key="contract")
    assert obj["customer"] is None, "只带行业字的显示名也清掉"


def test_a_display_name_that_is_a_company_name_is_left_alone() -> None:
    """企业微信的显示名可能就是公司全称：带「公司」「厂」「店」这类字、又不带昵称符号的不清。"""
    chat = "昆山越翔玻璃有限公司 2026年10月13日 23:25\n15超白钢化\n"
    obj = {"customer": "昆山越翔玻璃有限公司"}
    form_check.verify(obj, chat, layout_key="contract")
    assert obj["customer"] == "昆山越翔玻璃有限公司"
    chat = "老王~玻璃店 23:25\n15超白钢化\n"
    obj = {"customer": "老王~玻璃店"}
    form_check.verify(obj, chat, layout_key="contract")
    assert obj["customer"] is None, "带昵称符号的，哪怕有「店」字也不算单位名"


def test_a_customer_not_in_the_source_is_not_this_gates_business() -> None:
    """红章上的需方原文里本来就没有：这一条不管，留给别的闸与确认窗。"""
    for name in ("昆山越翔玻璃有限公司", "王小明"):
        obj = {"customer": name}
        form_check.verify(obj, _CHAT, layout_key="contract")
        assert obj["customer"] == name


def test_the_time_may_come_before_the_name() -> None:
    src = "04:30 肖文\n15超白钢化\n"
    assert form_check.speaker_only("肖文", src)
    assert not form_check.speaker_only("肖文", "肖文 说这两块不要了\n")


def test_the_speaker_gate_has_a_switch_and_a_word_list() -> None:
    obj = {"customer": "肖文"}
    form_check.verify(obj, _CHAT, layout_key="contract", cfg={"verify": {"speaker_not_customer": False}})
    assert obj["customer"] == "肖文"
    params = form_check.load_params({"verify": {"entity_words": ["文"]}})
    assert not form_check.speaker_only("肖文", _CHAT, params["entity_words"])
    # 配置写坏了退回缺省词表
    params = form_check.load_params({"verify": {"entity_words": "公司"}})
    assert params["entity_words"] == form_check.DEFAULTS["entity_words"]
    # 老的那一格（装机那天抄出去的长词表里有「玻璃」「门窗」）不再读
    params = form_check.load_params({"verify": {"company_words": ["玻璃"]}})
    assert "company_words" not in params and "玻璃" not in params["entity_words"]


# ---------------------------------------------------------------- ② 原文在前

def _chat_stub(monkeypatch) -> dict:
    import bll.ai.llm_client as client
    from bll.ai.llm_client import ChatResult

    payload = json.dumps({
        "customer": "青岛沐鑫家居", "project_name": None, "order_date": None, "delivery_date": None,
        "delivery_mode": None, "requirements": "精磨四边",
        "items": [{"product_config": "5+24A+5", "glass_no": "C001", "width_mm": "6451", "height_mm": "1782",
                   "qty": "2", "unit_price": "700", "area_m2": None, "amount": None}],
        "extras": [], "texts": [],
    }, ensure_ascii=False)
    seen: dict = {}

    def fake_chat(messages, **kw):
        seen.setdefault("messages", messages)
        cb = kw.get("stream_cb")
        if cb is not None:
            cb(payload)
        return ChatResult(content=payload, finish_reason="stop")

    monkeypatch.setattr(client, "chat", fake_chat)
    return seen


def _prompt_of(seen: dict) -> str:
    content = seen["messages"][0]["content"]
    return content if isinstance(content, str) else "".join(
        p.get("text", "") for p in content if isinstance(p, dict))


def _content():
    from bll.formats.content import Content

    text = ("产品名称：5+24A+5\n编号 C001  宽 6451  高 1782  数量 2  单价 700\n"
            "需方：青岛沐鑫家居\n加工要求：精磨四边\n")
    return Content(path="x.pdf", kind="pdf_text", fmt="pdf_text", text=text, ok=True, note="文字版 PDF，共 1 页")


def test_source_first_moves_the_whole_instruction_block_after_the_source(monkeypatch) -> None:
    monkeypatch.setattr(ai_form, "_cfg", lambda: {"prompt": {"source_first": True}})
    seen = _chat_stub(monkeypatch)
    ai_form.fill_doc_form(_content(), "contract")
    prompt = _prompt_of(seen)
    assert prompt.startswith("下面是从一份单据里读出来的全部内容")
    i_open, i_close = prompt.index("【原文开始】"), prompt.index("【原文结束】")
    assert i_open < prompt.index("需方：青岛沐鑫家居") < i_close
    # 空白原版、JSON 骨架、护栏、规则全在原文之后
    assert i_close < prompt.index("空白原版长这样") < prompt.index("只输出一个 JSON 对象") < prompt.index("\n规则：\n")
    assert "再说一遍" not in prompt                                  # 重述那一段不再接
    assert prompt.rstrip().endswith(ai_form._ONLY_JSON)              # noqa: SLF001
    assert prompt.count("【原文开始】") == 1 and prompt.count("【原文结束】") == 1


def test_the_default_order_is_byte_for_byte_the_old_one() -> None:
    head = "下面是从一份单据里读出来的全部内容。请把它填成厂里那份《合同》。\n\n【骨架】\n规则：\n1. x\n\n【原文开始】\n"
    text = "需方：甲\n"
    old = (head + text + "\n【原文结束】"
           + ai_form.restate_tail({"prompt": {"source_first": False}}, must_titles=("甲",), notes=True)
           + ai_form.marks_tail(text))
    got = ai_form.compose_fill_prompt(head, text, cfg={"prompt": {"source_first": False}},
                                      must_titles=("甲",), notes=True)
    assert got == old
    # 没有这一格算关；传的是模型配置（没有 prompt 段）就现读 formats.yaml（测试里是模板，关）
    assert not ai_form.source_first({})
    assert not ai_form.source_first({"text": {"model": "qwen3.8-max"}})
    assert ai_form.source_first({"prompt": {"source_first": True}})


def test_source_first_keeps_the_marks_hint_and_only_once(monkeypatch) -> None:
    head = "下面是…\n\n【骨架】\n\n【原文开始】\n"
    text = "2684（画了三角）\n"
    got = ai_form.compose_fill_prompt(head, text, cfg={"prompt": {"source_first": True}})
    assert got.count("画了") >= 2 and "【原文开始】\n2684（画了三角）\n\n【原文结束】" in got
    assert got.index("【原文结束】") < got.index("【骨架】") < got.index(ai_form._ONLY_JSON)  # noqa: SLF001
