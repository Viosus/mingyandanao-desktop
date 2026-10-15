"""转格式填单据之后的 AI 复查：查 → 改 → 再查（`bll/formats/rule_review.py`，2026-09-30）。

用户原话：「怎么查验 qwen 是否漏读？用户怎么知道？」「既然能查出 qwen 漏了什么规则，
为什么不查出之后直接让他补上呢？」「复查默认按照你推荐的来」（合同 / 订单 / 对账单默认开）。

锁的几件事：
① 复查说没守住，**证据要在结果或原件里逐字找得到**才照它改（铁律 1：AI 的结论要有程序能核的依据）；
② 改只落在被点名的键上；合计 / 定金 / 余款永远不取模型改的值；逐片明细只改文字格，行数变了一格不取；
③ 改完再查一遍，还没守住的留给确认窗；没跑成要在提示第一句说出来；
④ 出单据时说出这次按哪几条规则填的。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.formats import rule_review  # noqa: E402
from bll.knowledge.model import Page  # noqa: E402

_SOURCE = ("需方：河北金昌达玻璃制品有限公司\n订货时间：2026.08.17\n"
           "加工要求：\n客户提供已切磨打孔好的原片和胶片；破损自负\n钢化：打客户自带标；\n")
_RULES = [Page(slug="fmt-a", title="加工要求一条不许少", body="原件上的加工口径一条都不许少。", kind="rule"),
          Page(slug="fmt-b", title="日期怎么写", body="日期写成「2026 年 08月 17日」。", kind="rule")]
_OBJ = {"customer": "河北金昌达玻璃制品有限公司", "order_date": "2026 年 08月 17日",
        "requirements": "1、钢化：打客户自带标；", "total_amount": "100.00",
        "items": [{"product_config": "19超白钢", "glass_no": "C1", "height_mm": "1000",
                   "width_mm": "500", "qty": "1", "area_m2": "0.5", "unit_price": "200", "amount": "100"}]}


def _check(rule: str, verdict: str, field: str = "", evidence: str = "", why: str = "") -> dict:
    return {"rule": rule, "verdict": verdict, "field": field, "evidence": evidence, "why": why}


def _review_reply(*checks) -> str:
    return json.dumps({"checks": list(checks)}, ensure_ascii=False)


class _Script:
    """按顺序回话的假模型；记下每一次的消息与参数。"""

    def __init__(self, *replies: str) -> None:
        self.replies = list(replies)
        self.calls: list[dict] = []

    def __call__(self, messages, **kw):
        from bll.ai.llm_client import ChatResult

        self.calls.append({"messages": messages, **kw})
        reply = self.replies.pop(0) if self.replies else "{}"
        cb = kw.get("stream_cb")
        if cb is not None:
            cb(reply)
        return ChatResult(content=reply, finish_reason="stop")


# ---------------------------------------------------------------- ① 证据要找得到

def test_a_breach_counts_as_grounded_only_when_its_evidence_is_really_there() -> None:
    obj = {"checks": [
        _check("R1", "没守住", "requirements", "客户提供已切磨打孔好的原片和胶片", "漏了第一条"),
        _check("R2", "没守住", "order_date", "2026/08/17", "写法不对"),      # 原件和结果里都没有这串
        _check("R9", "没守住", "customer", "x", "编号是编的"),                 # 规则编号对不上：整条丢
        _check("R2", "守住")]}
    found, answered = rule_review.parse_review(obj, _RULES, haystacks=(json.dumps(_OBJ, ensure_ascii=False),
                                                                       _SOURCE))
    assert answered == 2
    assert [b.rule for b in found] == ["加工要求一条不许少", "日期怎么写"]
    assert found[0].grounded is True
    assert found[1].grounded is False


def test_evidence_matching_ignores_width_and_spaces() -> None:
    obj = {"checks": [_check("R1", "没守住", "requirements", "客户提供已切磨打孔好的原片和胶片 ; 破损自负")]}
    found, _n = rule_review.parse_review(obj, _RULES, haystacks=(_SOURCE,))
    assert found and found[0].grounded


# ---------------------------------------------------------------- ② 只改被点名的键

def test_the_fix_is_merged_only_into_the_named_keys() -> None:
    fixed = dict(_OBJ, requirements="客户提供已切磨打孔好的原片和胶片；破损自负\n1、钢化：打客户自带标；",
                 customer="改了不该改的", total_amount="999")
    breach = rule_review.Breach(rule="加工要求一条不许少", field="requirements", evidence="破损自负")
    merged, changed, refused = rule_review.merge_fix(_OBJ, fixed, [breach], source_text=_SOURCE)
    assert changed == ["requirements（补回原件里的 1 句）"] and refused == []
    assert merged["requirements"].startswith("客户提供")
    assert merged["customer"] == _OBJ["customer"]
    assert merged["total_amount"] == "100.00"


def test_money_cells_are_never_taken_even_when_named() -> None:
    fixed = dict(_OBJ, total_amount="999")
    breach = rule_review.Breach(rule="x", field="total_amount", evidence="100.00")
    merged, changed, _refused = rule_review.merge_fix(_OBJ, fixed, [breach], source_text=_SOURCE)
    assert changed == [] and merged["total_amount"] == "100.00"


def test_rewriting_what_the_source_says_is_refused() -> None:
    """2026-09-30 第二遍真跑：复查把「国产1.52SGP」的「国产」当成供应商品牌，填表的模型照做删掉了。
    复查的引文是逐字找得到的——所以闸门不能看引文，要看改出来的结果。"""
    src = "加工要求：\n钢化：打客户自带标；\n夹层：使用客户提供胶片国产1.52SGP；\n"
    old = {"requirements": "1、钢化：打客户自带标；\n2、夹层：使用客户提供胶片国产1.52SGP；"}
    new = {"requirements": "1、钢化：打客户自带标；\n2、夹层：使用客户提供胶片1.52SGP；"}
    breach = rule_review.Breach(rule="供应商品牌不进合同", field="requirements", evidence="国产1.52SGP")
    merged, changed, refused = rule_review.merge_fix(old, new, [breach], source_text=src)
    assert changed == [] and merged == old
    assert refused == ["requirements：改法会删掉或改写原件里有的内容"]


def test_reordering_lines_and_dropping_invented_ones_are_accepted() -> None:
    src = "磨边：精磨四边\n双银膜系为XDTN0080\n"
    ok, why = rule_review.accept_change("双银膜系为XDTN0080\n1、磨边：精磨四边", "1、磨边：精磨四边\n双银膜系为XDTN0080", src)
    assert ok and why == "调了顺序"
    ok, why = rule_review.accept_change("1、磨边：精磨四边\n项目名称：编的", "1、磨边：精磨四边", src)
    assert ok and why == "删掉原件里没有的 1 句"


def test_numbered_items_keep_their_order() -> None:
    """同日冠鲁那份真跑：让它挪一句说明，它把五道工序的先后也重排了。"""
    src = "磨边：精磨四边\n彩釉：满版\n钢化：打CCC\n双银膜系为XDTN0080\n"
    old = "双银膜系为XDTN0080\n1、磨边：精磨四边\n2、彩釉：满版\n3、钢化：打CCC"
    ok, _why = rule_review.accept_change(old, "1、磨边：精磨四边\n2、彩釉：满版\n3、钢化：打CCC\n双银膜系为XDTN0080", src)
    assert ok
    ok, why = rule_review.accept_change(old, "1、磨边：精磨四边\n2、钢化：打CCC\n3、彩釉：满版\n双银膜系为XDTN0080", src)
    assert (ok, why) == (False, "改法打乱了原有编号条目的先后")


def test_single_values_must_come_from_the_source_or_be_cleared() -> None:
    assert rule_review.accept_change("青岛沐鑫家居", None, _SOURCE) == (True, "清空了")
    assert rule_review.accept_change("青岛沐鑫家居", "河北金昌达玻璃制品有限公司", _SOURCE)[0]
    assert not rule_review.accept_change("甲", "编出来的公司", _SOURCE)[0]
    # 扫描件直发时手里没有原文：除了清空，一处都核不了，就一处都不收
    assert rule_review.accept_change("甲", "河北金昌达玻璃制品有限公司", "") == (False, "没有原文可以对照")


def test_item_numbers_never_change_and_text_cells_need_the_source() -> None:
    rows = [dict(_OBJ["items"][0], product_config="19mm超白钢化", glass_no="C1", qty="5", amount="500")]
    fixed = dict(_OBJ, items=rows)
    breach = rule_review.Breach(rule="配置写全称", field="items[0].product_config", evidence="19超白钢")
    merged, changed, refused = rule_review.merge_fix(_OBJ, fixed, [breach], source_text=_SOURCE)
    assert changed == []
    assert refused == ["items[0].product_config：改成的值在原件里找不到"]
    assert merged["items"][0]["qty"] == "1" and merged["items"][0]["amount"] == "100"
    src = _SOURCE + "产品名称：19mm超白钢化\n"
    merged, changed, _refused = rule_review.merge_fix(_OBJ, fixed, [breach], source_text=src)
    assert changed == ["items[0].product_config（改成了原件里写的）"]
    assert merged["items"][0]["product_config"] == "19mm超白钢化" and merged["items"][0]["qty"] == "1"


def test_rows_are_not_merged_when_the_row_count_changed() -> None:
    fixed = dict(_OBJ, items=_OBJ["items"] * 2)
    breach = rule_review.Breach(rule="配置写全称", field="items", evidence="19超白钢")
    merged, changed, refused = rule_review.merge_fix(_OBJ, fixed, [breach], source_text=_SOURCE)
    assert changed == [] and len(merged["items"]) == 1
    assert refused == ["items：改完行数变了，按位置对不上"]


def test_rows_read_by_the_program_are_never_touched() -> None:
    rows = [dict(_OBJ["items"][0], product_config="19mm超白钢化")]
    breach = rule_review.Breach(rule="配置写全称", field="items[0].product_config", evidence="19超白钢")
    merged, changed, _refused = rule_review.merge_fix(_OBJ, dict(_OBJ, items=rows), [breach],
                                                      source_text=_SOURCE + "19mm超白钢化", rows_by_program=True)
    assert changed == [] and merged["items"][0]["product_config"] == "19超白钢"


def test_keys_that_never_reach_the_document_are_not_reviewed_or_changed() -> None:
    """2026-09-30 真跑：复查挑了 note / texts / supplier，三处都不上单据。"""
    script = _Script(_review_reply(_check("R1", "守住"), _check("R2", "守住")))
    obj = dict(_OBJ, note="模型说明：供方是锦绣前程", texts=[{"title": "备注", "body": "印好的条款"}],
               supplier="锦绣前程")
    rule_review.run(obj, _RULES, kind_zh="加工承揽合同", source_text=_SOURCE, chat_fn=script,
                    cfg={"review": {}})
    sent = script.calls[0]["messages"][0]["content"]
    assert "模型说明" not in sent and "印好的条款" not in sent and '"supplier"' not in sent
    breach = rule_review.Breach(rule="x", field="texts", evidence="印好的条款")
    _merged, changed, _refused = rule_review.merge_fix(obj, dict(obj, texts=[]), [breach], source_text=_SOURCE)
    assert changed == []


# ---------------------------------------------------------------- ③ 查 → 改 → 再查

def _run(script, **kw):
    fill = [{"role": "user", "content": "填表的提示词\n" + _SOURCE}]
    return rule_review.run(dict(_OBJ), _RULES, kind_zh="加工承揽合同", source_text=_SOURCE,
                           fill_messages=fill, fill_model="qwen3.8-flash", chat_fn=script,
                           cfg={"review": kw.pop("review", {})}, **kw)


def test_review_fix_recheck_happy_path() -> None:
    fixed = dict(_OBJ, requirements="客户提供已切磨打孔好的原片和胶片；破损自负\n1、钢化：打客户自带标；")
    script = _Script(
        _review_reply(_check("R1", "没守住", "requirements", "客户提供已切磨打孔好的原片和胶片；破损自负",
                             "原件第一条没写进去"), _check("R2", "守住")),
        json.dumps(fixed, ensure_ascii=False),
        _review_reply(_check("R1", "守住"), _check("R2", "守住")))
    obj, res = _run(script)
    assert res.ran and res.rechecked
    assert len(res.changed) == 1 and res.changed[0].startswith("requirements（补回原件里的 1 句）")
    assert res.left == []
    assert obj["requirements"].startswith("客户提供")
    assert len(script.calls) == 3
    # 改的那一次接着填表那一轮问：原提示词 + 它交回的 JSON + 复查点名的几处
    fix_msgs = script.calls[1]["messages"]
    assert [m["role"] for m in fix_msgs] == ["user", "assistant", "user"]
    assert "原件第一条没写进去" in fix_msgs[-1]["content"]
    assert script.calls[1]["model"] == "qwen3.8-flash"
    said = "；".join(res.flags)
    assert "查出 1 处没守住" in said and "改完再查一遍，规则都守住了" in said


def test_what_is_still_broken_after_the_fix_is_left_for_a_person() -> None:
    bad = _review_reply(_check("R1", "没守住", "requirements", "破损自负", "漏了第一条"))
    # 模型改了，但只是把原有那句挪了挪（收下），再查仍说没守住
    moved = dict(_OBJ, requirements="钢化：打客户自带标；")
    script = _Script(bad, json.dumps(moved, ensure_ascii=False), bad)
    _obj, res = _run(script)
    assert res.rechecked and len(res.left) == 1
    assert rule_review.open_items(res) and "漏了第一条" in rule_review.open_items(res)[0]
    assert any("需人工核实" in f for f in res.flags)


def test_a_refused_fix_is_said_and_left_for_a_person() -> None:
    bad = _review_reply(_check("R1", "没守住", "requirements", "破损自负", "漏了第一条"))
    script = _Script(bad, json.dumps(dict(_OBJ, requirements="编出来的一句"), ensure_ascii=False))
    obj, res = _run(script)
    assert obj["requirements"] == _OBJ["requirements"]
    assert len(script.calls) == 2 and not res.rechecked
    assert res.refused == ["requirements：改成的值在原件里找不到"]
    said = "；".join(res.flags)
    assert "程序没收" in said and "需人工核实" in said


def test_a_clean_result_is_said_to_be_clean_and_nothing_is_fixed() -> None:
    script = _Script(_review_reply(_check("R1", "守住"), _check("R2", "不适用")))
    obj, res = _run(script)
    assert len(script.calls) == 1 and obj == _OBJ
    assert res.flags and "没查出没守住的" in res.flags[0]


def test_a_failed_review_says_so_first_and_changes_nothing() -> None:
    script = _Script("这不是 JSON")
    obj, res = _run(script)
    assert not res.ran and obj == _OBJ
    assert res.flags[0].startswith("AI 复查这一次没跑成")


def test_fix_off_only_reports() -> None:
    script = _Script(_review_reply(_check("R1", "没守住", "requirements", "破损自负", "漏了第一条")))
    _obj, res = _run(script, review={"fix": False})
    assert len(script.calls) == 1 and res.changed == [] and len(res.left) == 1


def test_a_scanned_pdf_is_shown_to_the_reviewer_too() -> None:
    """2026-09-30 真跑踩到的：没把扫描件交给复查，max 把干净的结果冤枉成「需方是编的」。"""
    script = _Script(_review_reply(_check("R1", "守住"), _check("R2", "守住")))
    rule_review.run(dict(_OBJ), _RULES, kind_zh="加工承揽合同", source_text="",
                    pdf=("scan.pdf", b"%PDF-1.4 fake"), chat_fn=script, cfg={"review": {}})
    sent = script.calls[0]["messages"][0]["content"]
    assert isinstance(sent, list) and any(part.get("type") == "file" for part in sent)


@pytest.mark.rule_review
def test_review_is_on_for_documents_that_get_signed() -> None:
    assert rule_review.enabled_for("contract", {})
    assert rule_review.enabled_for("statement_plain", {})
    assert not rule_review.enabled_for("detail", {})
    assert not rule_review.enabled_for("contract", {"review": {"layouts": []}})


# ---------------------------------------------------------------- 接进填单据那条路

@pytest.mark.rule_review
def test_fill_doc_form_runs_the_review_and_takes_the_fix(monkeypatch) -> None:
    import bll.ai.llm_client as client
    from bll.formats.ai_form import fill_doc_form
    from bll.formats.content import Content

    src = ("合同号：20260818051-1\n需方：河北金昌达玻璃制品有限公司\n订货时间：2026 年 08月 17日\n"
           "加工要求：\n客户提供已切磨打孔好的原片和胶片；破损自负\n钢化：打客户自带标；\n")
    first = {"customer": "河北金昌达玻璃制品有限公司", "contract_no": "20260818051-1",
             "order_date": "2026 年 08月 17日", "requirements": "1、钢化：打客户自带标；", "items": []}
    fixed = dict(first, requirements="客户提供已切磨打孔好的原片和胶片；破损自负\n1、钢化：打客户自带标；")
    script = _Script(json.dumps(first, ensure_ascii=False),
                     _review_reply(_check("R1", "没守住", "requirements",
                                          "客户提供已切磨打孔好的原片和胶片；破损自负", "漏了第一条")),
                     json.dumps(fixed, ensure_ascii=False),
                     _review_reply(_check("R1", "守住")))
    monkeypatch.setattr(client, "chat", script)
    said: list[str] = []
    form = fill_doc_form(Content(path="a.pdf", kind="pdf_text", fmt="pdf_text", text=src, ok=True),
                         "contract", say=said.append)
    assert form.rule_titles, "这次按哪几条规则填的要记下来"
    assert form.review is not None and form.review.changed[0].startswith("requirements")
    assert "客户提供已切磨打孔好的原片和胶片" in form.data["requirements"]
    assert any("复查" in s for s in said)
    # 复查用的模型是 llm.yaml 的强模型（model 空串），改用的是填表那个模型
    assert script.calls[1]["model"] == ""


def test_the_rendered_note_says_which_rules_were_used() -> None:
    from bll.formats.any_export import DocPlan, render_plan
    from bll.formats.ai_form import FormResult

    form = FormResult(ok=True, data={"items": [], "customer": "甲"}, values={"customer": "甲"})
    plan = DocPlan(layout_key="statement", title="对账单", form=form, ok=True,
                   rule_titles=["日期怎么写", "加工要求一条不许少"])
    import tempfile

    out = Path(tempfile.mkdtemp()) / "对账单.xlsx"
    path, said = render_plan(plan, out_path=out)
    assert path
    assert "这次按 2 条规则填的：【日期怎么写】、【加工要求一条不许少】" in said


def test_the_confirm_window_lists_what_the_review_left() -> None:
    from PySide6.QtWidgets import QApplication

    from ui.widgets.missing_info_dialog import MissingInfoDialog

    _app = QApplication.instance() or QApplication([])

    dlg = MissingInfoDialog("加工承揽合同", [], ["别的提示"], review=["【加工要求一条不许少】漏了第一条"])
    from PySide6.QtWidgets import QLabel

    texts = [w.text() for w in dlg.findChildren(QLabel)]
    assert any("AI 复查还有 1 处说没守住规则" in t for t in texts)
    assert any("漏了第一条" in t for t in texts)
    assert dlg.windowTitle() == "出之前看一眼"


def test_the_reviewer_is_told_a_missing_key_means_the_form_has_no_such_cell() -> None:
    """对账单上没有订货 / 交货时间（2026-10-14 真跑：复查照「各种单据」的日期规则要它补上，白多两次调用）。"""
    from bll.formats.rule_review import build_review_prompt

    text = build_review_prompt("对账单", [], source_text="原件", obj={"customer": "甲"})
    assert "JSON 里没有的键就是这张单据上没有那一格" in text
