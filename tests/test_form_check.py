"""填签章单据之前那道闸门，与提示词寻址收口（2026-09-23 用户「规则太多，qwen3.8 忘记规则」）。

查下来最要紧的不是「记不住」，是**这条路上一道确定性校验都没有**：`check_numbers` 的调用方
在 ai_convert / custom_form / drawing_brief 都有，唯独 `ai_form` 零命中，而唯一的算术闸门
`_totals` 比的是「逐行之和 vs 模型给的合计」——两边出自同一次生成，自洽的编造必然放行。

这份用例钉住的：
- **复现的那一笔**：6451×1782×2 片，模型回面积 11.4957 / 金额 8047（真值 22.9914 / 16093.98），
  必须变成两格空着 + 中文说明，**不是悄悄改成正确值**；
- 正确的那一份一格都不许被清（误清比不查还糟）；
- 原文没有、但算得平的面积照样放行（真实下单资料常常只给宽高数量）；
- 占位话「未提供」「无」不许当成填过了（两个 `_s` 收成一份词表）；
- 没有原文（整份 PDF 直发）就一格都不查，**并且说出来**；
- 提示词里序号唯一且连号、每节有横幅、原文之后重述的那几条与前面同源；
- 输出被平台截断说成截断，不说成「模型没按格式回答」；
- 规则窗的提醒只报真问题（第一版在真文件上精度 40%，误报会让人学会忽略）。
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from bll.formats import ai_form, form_check  # noqa: E402
from bll.formats.excel_layouts import load_layout  # noqa: E402
from tests.every_row import every_row

#: 真值来自 samples 里青岛沐鑫那一单
SRC = ("产品名称：5+24A+5\n"
       "编号 C001  宽 6451  高 1782  数量 2  单价 700\n"
       "需方：青岛沐鑫家居\n加工要求：精磨四边\n")


def _row(**kw) -> dict:
    row = {"glass_no": "C001", "width_mm": "6451", "height_mm": "1782",
           "qty": "2", "unit_price": "700"}
    row.update(kw)
    return row


# ---------------------------------------------------------------- 那道闸门

def test_the_reproduced_fabrication_is_caught_and_the_cells_are_left_empty() -> None:
    """自洽但错一半的面积与金额：清空 + 说清差多少，**不是替人改成对的**。"""
    obj = {"items": [_row(area_m2="11.4957", amount="8047.00")]}
    rep = form_check.verify(obj, SRC, layout_key="contract")

    assert rep.checked and rep.cleared == 2
    assert obj["items"][0]["area_m2"] is None and obj["items"][0]["amount"] is None
    said = " ".join(rep.flags)
    assert "22.991" in said and "16093" in said, said
    # **绝不把算出来的值写回去**：程序填一个数与模型编一个数，人眼里一样看不出来
    assert obj["items"][0]["area_m2"] != 22.991364


def test_a_correct_answer_is_left_alone() -> None:
    obj = {"items": [_row(area_m2="22.9914", amount="16093.98")]}
    rep = form_check.verify(obj, SRC, layout_key="contract")
    assert rep.cleared == 0 and rep.compared > 0
    assert obj["items"][0]["area_m2"] == "22.9914"


def test_an_area_that_is_computed_not_copied_still_passes() -> None:
    """真实下单资料常常只给宽高数量，面积本来就该由模型算——**算得平就放行**。
    一律要求「在原文里逐字出现」会把对的值误清。"""
    src = "编号 C001 宽 6451 高 1782 数量 2\n"      # 原文里没有面积，也没有单价
    obj = {"items": [{"glass_no": "C001", "width_mm": "6451", "height_mm": "1782",
                      "qty": "2", "area_m2": "22.991364"}]}
    rep = form_check.verify(obj, src, layout_key="contract")
    assert rep.cleared == 0, rep.flags


def test_the_statement_minimum_charge_area_is_accepted(jx_company) -> None:
    """对账单口径：不足 0.5 ㎡ 按 0.5 计（那家厂真实的计费公式，2026-09-28 起在本厂资料里配，
    这里用锦绣前程那份）。两种算法都收。"""
    src = "编号 X1 宽 300 高 400 数量 4\n"
    raw = 300 * 400 * 4 / 1_000_000            # 0.48
    obj = {"items": [{"glass_no": "X1", "width_mm": "300", "height_mm": "400",
                      "qty": "4", "area_m2": "2.0"}]}          # 0.5 × 4
    assert form_check.verify(obj, src, layout_key="statement").cleared == 0
    obj2 = {"items": [{"glass_no": "X1", "width_mm": "300", "height_mm": "400",
                       "qty": "4", "area_m2": str(raw)}]}
    assert form_check.verify(obj2, src, layout_key="statement").cleared == 0


def test_without_a_minimum_charge_only_the_real_area_passes(monkeypatch) -> None:
    """本厂资料没配最低计费面积的厂：只收实际面积。按别家的 0.5 口径凑出来的数照样清掉
    ——那不是这家的算法，放行就等于替它认了一个多算的面积。"""
    from bll import company

    monkeypatch.setattr(company, "load_company_config", lambda: {"name": "某某玻璃科技有限公司"})
    src = "编号 X1 宽 300 高 400 数量 4\n"
    obj = {"items": [{"glass_no": "X1", "width_mm": "300", "height_mm": "400",
                      "qty": "4", "area_m2": "2.0"}]}          # 0.5 × 4：这家不这么算
    assert form_check.verify(obj, src, layout_key="statement").cleared == 1


def test_a_width_that_is_not_in_the_source_is_cleared_but_the_row_survives() -> None:
    """推不出来的那几格必须在原文里。**只清那一格，不丢整行**。"""
    obj = {"items": [_row(width_mm="9999")]}
    rep = form_check.verify(obj, SRC, layout_key="contract")
    assert rep.cleared == 1
    assert obj["items"][0]["width_mm"] is None
    assert obj["items"][0]["glass_no"] == "C001", "整行不许丢"
    assert obj["items"][0]["height_mm"] == "1782"


def test_the_contract_number_is_not_the_models_business_any_more() -> None:
    """2026-10-23 只用订单号：合同号不问模型、这道闸也不再查它（原先要它在原文里逐字出现）；
    模型就算交回一个，`_build` 也不用——「合同号」那一格由程序填这一单的订单号。"""
    obj = {"contract_no": "20260918051-2"}
    rep = form_check.verify(obj, SRC, layout_key="contract")
    assert rep.cleared == 0 and obj["contract_no"] == "20260918051-2"
    assert "合同号" not in " ".join(rep.flags)
    out = ai_form.FormResult()
    ai_form._build(out, {"contract_no": "20260918051-2", "items": []}, "contract", [])  # noqa: SLF001
    assert out.data["contract_no"] == out.values["contract_no"] == ""
    out = ai_form.FormResult()
    ai_form._build(out, {"contract_no": "20260918051-2", "items": []}, "contract", [],  # noqa: SLF001
                   order_no="JX260918001")
    assert out.data["contract_no"] == out.values["contract_no"] == "JX260918001"


def test_a_pickup_tick_with_no_word_in_the_source_is_not_believed() -> None:
    """2026-09-22 那条「原文来自图纸就不采信」推广成通则：原文一个提货词都没提过就不采信。
    正式合同上印错运输责任比空着严重得多。"""
    obj = {"delivery_mode": "自提"}
    assert form_check.verify(obj, SRC, layout_key="contract").cleared == 1
    assert obj["delivery_mode"] is None
    obj2 = {"delivery_mode": "自提"}
    assert form_check.verify(obj2, SRC + "包装：裸片，自提\n", layout_key="contract").cleared == 0


def test_text_printed_on_the_blank_form_is_not_taken_as_this_order() -> None:
    """判据是「在空白模板里、而且不在原文里」**两个条件都要**——只判前者会把
    「需方恰好和表上印的某几个字相同」误清。"""
    obj = {"customer": "锦绣前程玻璃有限责任公司"}
    rep = form_check.verify(obj, SRC, layout_key="contract",
                            template="供方：锦绣前程玻璃有限责任公司　地址：…")
    assert obj["customer"] is None and rep.cleared == 1
    # 原文里也有就不清（那是这一单真写着的）
    obj2 = {"customer": "锦绣前程玻璃有限责任公司"}
    assert form_check.verify(obj2, SRC + "需方：锦绣前程玻璃有限责任公司\n",
                             layout_key="contract",
                             template="供方：锦绣前程玻璃有限责任公司").cleared == 0


def test_with_no_source_only_the_arithmetic_runs_and_it_says_which() -> None:
    """整份 PDF 直发那条路 content.text 是空的。

    **2026-09-23 复核之后改过**：第一版在这里整趟早退、一格不查，而那正是最要命的一条路
    （samples 三份真 PDF 有两份走它）。现在算术那两条照跑，回原文查那几条跳过，
    **并且要说清哪些查了哪些没查**——不许再笼统说「每一格都没法核对」。
    """
    obj = {"items": [_row(area_m2="11.4957")], "contract_no": "编的号"}
    rep = form_check.verify(obj, "", layout_key="contract")
    assert rep.checked
    assert obj["items"][0]["area_m2"] is None, "算得出来的那一格照查"
    assert obj["contract_no"] == "编的号", "查不了的那几格一个都不许清"
    said = " ".join(rep.flags)
    assert "没有可回查的原文" in said and "没法回原文核对" in said


def test_the_flags_never_talk_about_the_model() -> None:
    """2026-10-15 用户：不讲 AI 怎么干的活——「原文是模型从图上抄下来的」那一句与 `from_model_text`
    参数删了，行数提醒也不再说「模型交回」。查的东西一格不少（闸门不松）。"""
    obj = {"items": [_row(area_m2="22.9914")]}
    rep = form_check.verify(obj, SRC, layout_key="contract")
    assert not any("模型" in f or "抄下来" in f for f in rep.flags), rep.flags
    src = "\n".join(f"BL-{i:03d} 1000 2000 2 2.0 300 600" for i in range(1, 21))
    rep = form_check.verify({"items": [{"glass_no": "BL-001", "width_mm": "1000", "height_mm": "2000",
                                        "qty": "2", "unit_price": "300"}]}, src, layout_key="contract")
    assert rep.flags and not any("模型" in f for f in rep.flags), rep.flags
    rep = form_check.verify({"items": [_row(area_m2="11.4957")]}, "", layout_key="contract")
    assert rep.cleared == 1 and not any("模型" in f for f in rep.flags), rep.flags


def test_the_row_count_only_reports_and_never_changes_anything() -> None:
    """漏抄是逐格回查结构性够不着的一半（留档：75 行料单读回 73 行）。只报一句。

    2026-09-28 起**粗数不报数**：它按「一行里有几个数字」数，日期、账号、备注行也会被数进去
    （真跑：金昌达真 3 行数成 13 行）。只提醒去数一遍，不说原件有几行。"""
    src = "\n".join(f"BL-{i:03d} 1000 2000 2 2.0 300 600" for i in range(1, 21))
    obj = {"items": [{"glass_no": "BL-001", "width_mm": "1000", "height_mm": "2000",
                      "qty": "2", "unit_price": "300"}]}
    rep = form_check.verify(obj, src, layout_key="contract")
    said = " ".join(rep.flags)
    # 2026-10-11 铁律 12：只说「可能比这多」「没有改动任何一格」，不接「请对着原件数一遍」
    assert "交回 1 行" in said and "可能比这多" in said and "没有改动任何一格" in said, said
    assert "请对着" not in said and "数一遍" not in said, said
    assert "20 行" not in said, "粗数出来的原件行数不许报给人看"
    assert len(obj["items"]) == 1, "一格都不许动"


def test_a_program_counted_reference_is_reported_with_numbers() -> None:
    """厂里合同 PDF 的表体由程序数出了行数：拿它比，报具体数（2026-09-28）。"""
    obj = {"items": [{"glass_no": "", "width_mm": "2415", "height_mm": "7920", "qty": "1"}]}
    rep = form_check.verify(obj, SRC, layout_key="contract", row_reference=3)
    said = " ".join(rep.flags)
    assert "逐片明细有 3 行" in said and "只交回 1 行" in said and "少了 2 行" in said, said
    # 模型交回的不比参照少：一句都不说（多出来的可能来自别的文件，这里判不了）
    rep = form_check.verify({"items": [{}, {}, {}]}, SRC, layout_key="contract", row_reference=3)
    assert not any("逐片明细" in f for f in rep.flags), rep.flags


def test_rows_read_by_the_program_get_no_row_count_note() -> None:
    """逐片由程序直接从 Excel 读（不看模型的）：行数提醒不报。"""
    src = "\n".join(f"BL-{i:03d} 1000 2000 2 2.0 300 600" for i in range(1, 21))
    rep = form_check.verify({"items": []}, src, layout_key="contract", rows_by_program=True)
    assert not any("逐片明细" in f for f in rep.flags), rep.flags


def test_the_rough_count_does_not_double_count_the_same_line() -> None:
    """文字版 PDF 的一行明细在原文里出现两遍（纯文字一遍、版面划表一遍，只差空白）：只算一次。"""
    one = "7920 2415 1 19.1268 610.00 11667.35"
    src = one + "\n" + one.replace(" ", "\t") + "\n\t" + one.replace(" ", "\t") + "\t"
    assert form_check.source_row_count(src) == 1


def test_the_switch_turns_it_off_and_says_so() -> None:
    obj = {"items": [_row(area_m2="11.4957")]}
    rep = form_check.verify(obj, SRC, layout_key="contract",
                            cfg={"verify": {"enabled": False}})
    assert not rep.checked and rep.cleared == 0
    assert "关掉了" in " ".join(rep.flags)
    assert obj["items"][0]["area_m2"] == "11.4957"


def test_params_fall_back_to_code_defaults() -> None:
    """升级机器上 formats.yaml 没有 verify 段：按代码缺省开着，不许静默变成关。"""
    assert form_check.load_params({}) == form_check.DEFAULTS
    got = form_check.load_params({"verify": {"tol": "0.05", "row_margin": "9"}})
    assert got["enabled"] is True and got["tol"] == 0.05 and got["row_margin"] == 9


# ---------------------------------------------------------------- 占位话

def test_placeholders_never_reach_the_contract() -> None:
    """实跑过的活违例：「需方：未提供」原样印上合同，而缺漏确认窗判它「填过了」。"""
    out = ai_form.FormResult()
    ai_form._build(out, {"customer": "未提供", "contract_no": "无",             # noqa: SLF001
                         "project_name": "／", "items": []}, "contract", [])
    assert out.values["customer"] == "" and out.values["contract_no"] == ""
    assert out.data["project_name"] == ""


def test_both_modules_share_one_placeholder_list() -> None:
    from bll.formats import ai_convert

    assert ai_form.is_placeholder is ai_convert.is_placeholder
    for word in ("无", "未提供", "N/A", "未填写"):
        assert ai_convert.is_placeholder(word)
    assert not ai_convert.is_placeholder("无框")       # 整格逐字比，不是包含


# ---------------------------------------------------------------- 提示词寻址

@every_row("kw", [{}, {"files": 3}, {"drawing": True},
                                {"files": 3, "drawing": True}, {"files": 3, "mixed": True}])
def test_rule_numbers_are_unique_and_sequential(kw) -> None:
    """2026-09-23 实测：多份那组与图纸那组都从「7.」起编，两份图纸一起转时同时在场，
    于是同一份提示词里真的有两条「7.」——「第 7 条」这个引用手段就此失效。"""
    rules = _rules("contract", drawing=kw.get("drawing", False))
    head, _ = ai_form._prompt("加工承揽合同", load_layout("contract"),      # noqa: SLF001
                              rules=rules, **kw)
    nums = [int(m.group(1)) for m in re.finditer(r"^(\d{1,2})\. ", head, re.M)]
    assert nums == list(range(1, len(nums) + 1)), nums


def _rules(layout: str, *, drawing: bool = False) -> str:
    """规则库里挑中的规则段（2026-09-30 起转换规则是一条条的 AI 规则，不再按节接）。"""
    from bll.knowledge.assemble import Context, assemble

    return assemble(Context(feature="format", layout=layout, drawing=drawing)).rules_text


def test_rules_are_one_block_named_by_title() -> None:
    """原先每节一行横幅（两串各自从「一、」起的序号会焊在一起）；现在规则是一整段，
    每条「规则N【标题】」，互相指按标题认。"""
    from bll.knowledge.assemble import RULES_HEAD_HARD

    rules = _rules("contract", drawing=True)
    assert rules.count(RULES_HEAD_HARD) == 1, "随包的是程序规则（2026-10-12），抬头说清本厂的规则压过通用写法"
    assert "规则1【" in rules and "【加工图不读尺寸】" in rules and "【合同抬头：表上印好的不抄" in rules
    assert "第四条" not in rules and "common" not in rules, "随包规则里不许再按旧序号 / 节名互指"


def test_the_money_rules_say_who_wins_when_the_knowledge_base_disagrees() -> None:
    """厂里的人在规则窗里写过「如果信息充分，先计算好价格再填表」，与第 5 条正面打架，
    而原先的前言只裁决了第 1 条——模型照哪条做都算守规矩。"""
    rules = _rules("contract")
    head, _ = ai_form._prompt("加工承揽合同", load_layout("contract"), rules=rules)  # noqa: SLF001
    assert "下面这些规矩推不翻" in head and "第 5 条" in head


def test_the_tail_restates_the_hard_rules_from_the_same_source() -> None:
    tail = ai_form.restate_tail()
    assert tail and len(tail) < 400
    for i in ai_form._TAIL_RULES:                                       # noqa: SLF001
        assert ai_form._BASE_RULES[i] in tail                           # noqa: SLF001
    # **有意不含「逐字照抄」**：那条正是规则窗里的写法规矩要覆盖的
    assert ai_form._BASE_RULES[0] not in tail                           # noqa: SLF001
    assert ai_form.restate_tail({"prompt": {"restate_after_text": False}}) == ""
    assert ai_form.restate_tail({}), "老配置没有这一格时按开"


# ---------------------------------------------------------------- 截断

def test_truncation_is_called_truncation_not_a_format_error() -> None:
    """被平台按长度截断 ≠ 模型没按格式回答。重试不可能好转（同一份原件在同一处断），
    而那句「请再试一次」读起来正像「模型又忘了规矩」。"""
    from bll.ai.llm_client import ChatResult

    cut = ChatResult(content='{"items": [{"glass_no": "BL-1"', finish_reason="length")
    assert cut.truncated and not cut.stopped
    assert "截断" in cut.truncated_note
    assert ChatResult(content="{}", finish_reason="stop").truncated_note == ""
    assert ChatResult(finish_reason="stopped").stopped


def test_every_consumer_uses_the_shared_judgement() -> None:
    """判据只此一处：四个消费方不许各写一遍 `== "length"`。"""
    for name in ("bll/formats/ai_form.py", "bll/formats/ai_convert.py",
                 "bll/parsers/scan_material.py"):
        src = (ROOT / name).read_text(encoding="utf-8")
        assert 'finish_reason == "length"' not in src, name
        assert "result.truncated" in src, name


# ---------------------------------------------------------------- 保存规则时的提醒

def test_saving_a_rule_no_longer_carries_reminders() -> None:
    """2026-10-15 用户「检查所有页面上的提醒文字，全删」：规则 / 知识页保存那一刻的提醒（`bll/knowledge/lint.py`，
    「第 X 条指不明」「合计由程序算」这几句）整个删了，保存结果后面什么都不接。"""
    import importlib.util

    assert importlib.util.find_spec("bll.knowledge.lint") is None


# ---------------------------------------------------------------- 回原文查的两个方向

def test_a_trailing_zero_in_the_source_does_not_clear_a_correct_value() -> None:
    """**这是复核当场抓出来的真错**：第一版只处理「模型多写了尾零」，漏了反过来的
    「原文里带尾零」——真实表格与文本抽取常给 `22.99140`，而模型规规矩矩回 `22.9914`，
    第一版判「原文里找不到」，下游就把一个**正确的面积**清空了。
    误清是这道闸门最怕的失败：人看到的是一份莫名其妙缺格的合同，还会以为是模型又忘了。
    """
    from bll.formats.ai_convert import num_in_text

    assert num_in_text("22.9914", "面积 22.99140")     # 原文带尾零
    assert num_in_text("22.99140", "面积 22.9914")     # 模型带尾零
    assert num_in_text("1000", "宽 1000.00 高")
    assert num_in_text("1000.00", "宽 1000 高")
    # 整格走一遍：不许因为原文那个尾零就把面积清掉
    obj = {"items": [{"glass_no": "C001", "width_mm": "6451", "height_mm": "1782",
                      "qty": "2", "area_m2": "22.9914"}]}
    rep = form_check.verify(obj, "编号 C001 宽 6451 高 1782 数量 2 面积 22.99140\n",
                            layout_key="contract")
    assert rep.cleared == 0, rep.flags
    assert obj["items"][0]["area_m2"] == "22.9914"


def test_the_loose_end_of_the_judgement_is_still_held() -> None:
    """放松尾零不许把底线一起放掉：短数仍然不许匹配长数的前几位。"""
    from bll.formats.ai_convert import num_in_text

    assert not num_in_text("100", "宽 1000 高 2000")
    assert not num_in_text("11.4957", "面积 22.9914")
    assert not num_in_text("6451", "值 64510")


# ---------------------------------------------------------------- 复核抓出来的三条

def test_the_direct_send_path_still_runs_the_arithmetic() -> None:
    """**复核抓出来最严重的一条**：整份扫描 PDF 直发时 `content.text` 是空的，
    第一版在这里整趟早退、一格不查——而 samples 里三份真 PDF 有**两份**走这条路，
    其中一份正是本模块举的那个例子的出处。最要命的路上反而一道闸门都没有。

    面积 = 高 × 宽 × 数量、金额 = 面积 × 单价，这两条一个字的原文都不需要，照跑。
    """
    bad = {"items": [_row(area_m2="11.4957", amount="8047.00")]}
    rep = form_check.verify(bad, "", layout_key="contract")
    assert rep.checked and rep.cleared == 2
    assert bad["items"][0]["area_m2"] is None and bad["items"][0]["amount"] is None
    assert "按每一行的宽高数量算过一遍" in " ".join(rep.flags)


def test_the_direct_send_path_never_clears_what_it_cannot_check() -> None:
    """没有原文时，**推不出来的那几格整条跳过**——`num_in_text` 对空原文必然返回 False，
    跑下去是把正确的宽高数量单价、合同号、提货方式全清掉（纯误清）。"""
    good = {"items": [_row(area_m2="22.9914", amount="16093.98")],
            "delivery_mode": "自提", "contract_no": "20260918051-1", "customer": "青岛沐鑫"}
    rep = form_check.verify(good, "", layout_key="contract")
    assert rep.cleared == 0, rep.flags
    row = good["items"][0]
    assert row["width_mm"] == "6451" and row["height_mm"] == "1782"
    assert row["qty"] == "2" and row["unit_price"] == "700"
    assert good["delivery_mode"] == "自提" and good["contract_no"] == "20260918051-1"
    # 说辞要改口：不许再说「每一格都没法核对」（改完之后那是反向的假话）
    said = " ".join(rep.flags)
    assert "没法回原文核对" in said and "每一格都没法逐格核对" not in said


def test_check_numbers_is_a_union_not_a_replacement() -> None:
    """`custom_form` 拿 `check_numbers` 当闸门，查不到就**整格丢掉**。
    裸子串只认「原文里带尾零」一个方向，模型把 700 规范成 700.00 必判找不到。
    **并集是单调放松**：旧版放行的一个都不会变成拦下；而直接换成 `num_in_text`
    会把日期分量（「9」对原文「2026.09.16」）判成找不到，月日整格被丢。
    """
    from bll.formats.ai_convert import check_numbers

    for num, src in [("700.00", "单价 700 元"), ("610.0", "单价 610.00 元"),
                     ("9", "订货时间 2026.09.16"), ("16", "订货时间 2026.09.16"),
                     ("1000", "宽 1,000"), ("22.9914", "面积 22.99140")]:
        assert check_numbers([[num]], src) == [], (num, src)
    # 编造的仍然拦得住
    assert check_numbers([["8047"]], "面积 22.9914 单价 700") != []


def test_the_custom_form_path_drops_placeholders_too(tmp_path, monkeypatch) -> None:
    """第三个往文书里写字的出口此前**一道占位话判据都没有**：`check_numbers` 只查数字，
    「未提供」里没有数字，于是原样写进人放进来的那张空白表，而 flags 一个字不说。
    同一份输入在合同那条路被 `ai_form._s` 剥成空。
    """
    from openpyxl import Workbook

    from bll.formats.content import Content
    from bll.formats.custom_form import fill_blank_form, read_blank_form

    wb = Workbook()
    ws = wb.active
    ws["A2"] = "客户名称："
    ws["A3"] = "合同号："
    ws["C2"] = "/"                      # 模板上原本印着的那种占位符号
    path = tmp_path / "送货单空白.xlsx"
    wb.save(path)

    blank = read_blank_form(path)
    # **`_text` 一个字没动**：模板上印着的 `/`（C2）仍在 printed 里，
    # 「不覆盖原有文字」那道闸门还在。在 `_text` 里剥占位话会把这一格弄丢，闸门当场失效。
    assert (2, 3) in blank.printed, blank.printed

    # 模型那一次调用换成固定答案（custom_form 与 ai_form 共用 ai_form._ask）
    monkeypatch.setattr(ai_form, "_ask", lambda prompt, **kw: (
        {"cells": [{"ref": "B2", "value": "未提供"}, {"ref": "B3", "value": "无"}]}, ""))
    content = Content(path="x.txt", kind="text", fmt="txt", text="客户名称：青岛沐鑫", ok=True)
    got = fill_blank_form(content, blank)
    refs = [ref for ref, _v in got.cells]
    assert refs == [], f"占位话不许写进表里：{got.cells}"
    assert any("占位话" in f and "按没填处理" in f for f in got.flags), got.flags


def test_the_custom_form_never_takes_the_paper_contract_number(tmp_path, monkeypatch) -> None:
    """2026-10-23 只用订单号：人放进来的空白表上印着「合同号：」时，模型填进那一格的（纸面合同上的号）不用；
    调用方说了是给哪一单填的，就由程序填那一单的订单号。"""
    from openpyxl import Workbook

    from bll.formats.content import Content
    from bll.formats.custom_form import fill_blank_form, read_blank_form

    wb = Workbook()
    ws = wb.active
    ws["A1"] = "送货单"
    ws["C1"] = "第 1 页"                # 表有三列宽：B 那一格在表里
    ws["A2"] = "客户名称："
    ws["A3"] = "合同号："
    path = tmp_path / "送货单空白.xlsx"
    wb.save(path)
    blank = read_blank_form(path)
    monkeypatch.setattr(ai_form, "_ask", lambda prompt, **kw: (
        {"cells": [{"ref": "B2", "value": "青岛沐鑫"}, {"ref": "B3", "value": "20260918051-1"}]}, ""))
    content = Content(path="x.txt", kind="text", fmt="txt", text="客户名称：青岛沐鑫\n合同号：20260918051-1",
                      ok=True)
    got = fill_blank_form(content, blank)
    assert got.cells == [("B2", "青岛沐鑫")], got.cells
    got = fill_blank_form(content, blank, order_no="JX260918001")
    assert dict(got.cells) == {"B2": "青岛沐鑫", "B3": "JX260918001"}, got.cells


def test_a_comma_between_two_numbers_is_not_always_a_thousands_separator() -> None:
    """2026-11-17 真跑：临时信息「高 2400，380 元一平方」，逗号一律当千分位去掉之后成了「2400380」，单价 380 被判成
    原文里没有、清掉了。逗号两种读法都认：千分位照旧找得到，隔开两个数的也找得到；原文里压根没有的数照旧找不到。"""
    from bll.formats.ai_convert import num_in_text

    src = "YX-05 是弯钢化玻璃，高 2400，380 元一平方；另一行合计 1,782.50 元，面积１，２３４.5"
    for n in ("2400", "380", "1782.50", "1782.5", "1234.5"):
        assert num_in_text(n, src), n
    for n in ("400", "38", "999", "240"):                         # 原文里压根没有的数照旧找不到
        assert not num_in_text(n, src), n
    # 只多认、不少认：老读法（逗号全当千分位）认得出的照旧认；「1,782」照分隔读出来的那一截也认
    assert num_in_text("2400380", src) and num_in_text("782", src)
