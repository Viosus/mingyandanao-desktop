"""核对报告 · 简单版，以及它逼出来的那几处修补（2026-09-15 用户拍板）。

用户给了一份手写核对范本（山东冠鲁那一单，`samples/` 里 26 打头的那两份 Excel，
正是他报「核对两个 excel 竟然有 9 处没核对上，需要考虑直接走 ai 核对了」的那两份），
要求出一份**比范本更简洁**的报告。

实跑取证的结论是：**那 9 处不是规则不够，是呈现把干成的活埋了**。
那一跑里 `contract-vs-material` 把范本第（一）节整节都对出来了——8 个价档逐档对上、
料单 75 行 0 行跳过、合计 622384.45 元与合同写的一致——而界面上一个字都没说，
只列了 9 条「任务单未提供」。所以这里锁的第一件事就是：**那些数必须说出来**。

用真文件锁（`samples/` 不在本机时跳过）：范本里的数字与这里的断言是同一批。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.check.engine import CheckContext, run_checks  # noqa: E402
from bll.check.from_files import read_box, run_box_check  # noqa: E402
from bll.check.report_text import build  # noqa: E402
from bll.check.rules import _fmt  # noqa: E402
from schemas.order import (  # noqa: E402
    CheckFinding,
    CheckTally,
    MaterialLine,
    MaterialList,
    MaterialSheet,
)

SAMPLES = ROOT / "samples"
MATERIAL = SAMPLES / "26.8.13山东冠鲁歇甲城料单带单价.xls"
CONTRACT = SAMPLES / "26.8.13山东冠鲁昌平区北七家镇歇甲庄村(A地块.xls"
real_files = pytest.mark.skipif(not (MATERIAL.is_file() and CONTRACT.is_file()),
                                reason="samples/ 不在本机")


def _real_report():
    b1 = read_box([str(CONTRACT)], label="核对框 1")
    b2 = read_box([str(MATERIAL)], label="核对框 2")
    return run_box_check([b1, b2])


# ─────────────────────────── 范本第（一）节：对得上的 ───────────────────────────

@real_files
def test_the_real_pair_reports_what_actually_reconciled() -> None:
    """8 个价档逐档对上——这句话必须能说出口，而不是零条发现默默带过。"""
    rep = _real_report()
    t = {x.rule_id: x for x in rep.tallies}
    assert t["contract-vs-material"].compared == 8, "合同 8 个价档，一档都不能漏"
    assert t["contract-vs-material"].unit == "个价档"
    assert "75/75 行" in t["contract-vs-material"].note, "料单 75 行一行没跳过，要说出来"
    assert "622384.45" in t["contract-vs-material"].note, \
        "合同合计要原样印出来（范本给的就是这个数）"
    assert t["area-formula"].compared == 75
    assert t["area-formula"].skipped == 0


@real_files
def test_report_puts_the_problems_first_and_still_says_what_reconciled() -> None:
    """2026-11-04 换形状（用户「强调核对出来的错误即可」）：先摆问题，「对上了」收成一行——但那一行还得在、数还得对。"""
    rep = _real_report()
    text = build(rep.findings, checked_rules=rep.checked_rules, tallies=rep.tallies)
    assert "一、要核实的" not in text and "二、其他可关注的" not in text
    assert "发现 2 处问题：" in text
    assert text.index("发现 2 处问题") < text.index("对上了"), "问题排在最前面"
    ok = next(ln for ln in text.splitlines() if "对上了：" in ln)
    assert "合同价档 8 个" in ok and "面积 75 行" in ok, ok
    assert "编号不重复" not in ok, "报过问题的那条规则不许出现在「对上了」里"


# ────────────────────── 范本第（二）节：料单里同一个编号写了两遍 ──────────────────

@real_files
def test_the_duplicate_glass_numbers_the_sample_report_found() -> None:
    """BL-503 / BL-504 在「1-玻璃单」与「4-南立面玻璃」各写了一遍。

    范本给的数：8 片 / 85.94㎡ / 31798.41 元。**在此之前十条规则一条都查不出来**
    ——面积逐行算得平，价档也逐档对得上（两边都含着那份重复），
    于是核对页报「没有要处理的」，而合同里已经多算了三万块钱的玻璃。
    """
    rep = _real_report()
    dups = [f for f in rep.findings if f.rule_id == "material-dup"]
    assert {f.where.split("玻璃编号 ")[-1] for f in dups} == {"BL-503", "BL-504"}
    assert all(f.severity == "warning" for f in dups), \
        "只到提醒级：真实厂里有「同一个编号分两批下」的排法，规则不替人决定删哪一行"
    both = " ".join(f.message for f in dups)
    assert "1-玻璃单" in both
    assert "4-南立面玻璃" in both, "要点名重在哪两张分表"
    assert "21.17㎡" in both
    assert "64.77㎡" in both, "合起来 85.94㎡ = 范本给的数"
    assert "尺寸、数量、单价都一样" in both, "尺寸数量单价一模一样这件事本身就是判断依据"


# ────────────────────── 范本第（三）节：按米按个计费的那几行核不了 ─────────────────

@real_files
def test_extra_charge_rows_are_declared_uncheckable() -> None:
    """粘附框 156.55 米、切边 4 个：料单按片记，核不了——必须说，别闷着（铁律 3）。"""
    rep = _real_report()
    said = [f for f in rep.findings if f.message.startswith("附加计费行核不了")]
    assert len(said) == 1, "几行收成一条说，不按行刷屏"
    assert "粘附框共计156.55米" in said[0].message
    assert "切边共计4个" in said[0].message


# ─────────────────────── 第一节绝不许把「没比过」说成「对上了」 ────────────────────

def test_a_rule_without_a_tally_is_never_claimed_as_all_correct() -> None:
    """没给计数的规则只能说「跑完没报问题」。

    这是这一整套东西存在的理由：发现列表里只有「对不上的」，所以
    「比了 75 行行行都对」与「那几列压根没值、一项都没比」长得一模一样。
    替它吹成「都对」就是编数——同 data_root 那条「全程没有一句话说过这不是云库」。
    """
    text = build([], checked_rules=["area-formula"], tallies=[])
    assert "没报问题的：面积" in text
    assert "对上了" not in text and "都对" not in text


def test_a_rule_that_compared_nothing_is_not_listed_as_reconciled() -> None:
    """自报「一项都没比」的规则，第一节里一个字都不提它。"""
    text = build([], checked_rules=["box-piece-diff"],
                 tallies=[CheckTally(rule_id="box-piece-diff", compared=0,
                                     unit="个玻璃编号")])
    assert "逐片" not in text and "对上了" not in text
    assert "没发现问题。" in text


def test_a_rule_can_be_partly_reconciled_and_partly_not() -> None:
    """一条规则可以一半对得上、一半对不上——范本正是把同一件事拆在两节里说的。

    2026-09-15 实跑照出来的：原先按「这条规则报过东西就整条不提」写，
    结果这一单最实打实的一条对账（8 个价档逐档对上）从报告里整条消失了。
    """
    bad = CheckFinding(rule_id="contract-vs-material", severity="error",
                       message="价档 370 元/㎡ 面积对不上", where="合同 X")
    text = build([bad], checked_rules=["contract-vs-material"],
                 tallies=[CheckTally(rule_id="contract-vs-material", compared=8,
                                     unit="个价档")])
    assert "发现 1 处问题：" in text and "价档 370 元/㎡ 面积对不上" in text
    assert "合同价档" not in text, "有一处对不上就不许写进「对上了」"
    assert "见上" not in text, "铁律 12：说数就停，不指路"


def test_skipped_items_are_not_swallowed() -> None:
    """缺值跳过的那几项是**没比**，不是「比过且没问题」。"""
    from bll.check.report_text import build_lines

    lines = build_lines([], checked_rules=["area-formula"],
                        tallies=[CheckTally(rule_id="area-formula", compared=70, skipped=5, unit="行")])
    ok = next(ln for ln in lines if "对上了" in ln.text)
    assert "面积 70 行" in ok.text
    assert "另有 5 行缺值没比" in ok.tip, "缺值没比的那几项照实在悬停里"


# ──────────────────────────── 「没核成」按原因归拢 ────────────────────────────

def test_same_reason_findings_collapse_into_one_line() -> None:
    """7 条「任务单未提供，无法核对 X」收成一行——这正是用户看到的那 9 处的大头。

    归拢靠的是**原文第一个逗号之前那一截逐字相同**，不是我们判断它们是一回事。
    """
    rows = [CheckFinding(rule_id=rid, severity="info",
                         message=f"任务单未提供，无法核对{what}")
            for rid, what in (("perimeter-formula", "周长公式"),
                              ("packaging-consistency", "包装方式"),
                              ("drawing-ref", "图号引用"))]
    from bll.check.report_text import build_lines

    lines = build_lines(rows, checked_rules=[r.rule_id for r in rows])
    text = "\n".join(ln.text for ln in lines)
    assert "没核：没有生产任务单（3 项）。" in text
    assert text.count("任务单") == 1, "原因只印一遍，不是三遍"
    tip = next(ln.tip for ln in lines if "没核：" in ln.text)
    for what in ("周长公式", "包装方式", "图号引用"):
        assert f"任务单未提供，无法核对{what}" in tip, "每一条的原话都在悬停里，一条不藏"


def test_a_lone_uncheckable_keeps_its_own_words() -> None:
    """只有一条的那一类原样端出来，不套「这 1 条没跑」的壳子。"""
    rows = [CheckFinding(rule_id="drawing-crossref", severity="info",
                         message="没有图纸参与本次核对，图号对不上号这半边查不了")]
    from bll.check.report_text import build_lines

    lines = build_lines(rows, checked_rules=["drawing-crossref"])
    line = next(ln for ln in lines if "没核：" in ln.text)
    assert line.text.endswith("没核：没有图纸。")
    assert "没有图纸参与本次核对，图号对不上号这半边查不了" in line.tip


def test_report_does_not_truncate_by_default() -> None:
    """报告是拿去发给人的，读者没有「点开看全文」那一步——半句话比啰嗦严重得多。"""
    long_msg = "价档 370 元/㎡ 面积对不上，" + "合同写的与料单加出来的差了一截。" * 12
    text = build([CheckFinding(rule_id="contract-vs-material", severity="error", message=long_msg)],
                 checked_rules=["contract-vs-material"])
    assert long_msg in text
    assert "…" not in text


# ──────────────────────── 顺手修掉的两处（都由报告照出来）────────────────────────

@real_files
def test_full_width_brackets_are_not_a_different_project() -> None:
    """项目名只差全角/半角括号，不该报「请先确认这两份单子是不是同一单」。

    真事：这一跑里它是**唯一一条「要处理的」**，而它是假的。
    一份报告里唯一那条待办是误报，比没有报告还糟。
    """
    rep = _real_report()
    heads = [f for f in rep.findings if f.rule_id == "box-head-diff"]
    assert heads == [], f"不该有抬头差异：{[f.message for f in heads]}"


def test_money_is_never_printed_in_scientific_notation() -> None:
    """`_fmt` 原先是 `%g`（6 位有效数字）：122 万的合计会印成「1.23457e+06 元」，
    而 622384.45 与 622384.00 印出来一模一样——「对不上」那句话会摆出两个相同的数。"""
    assert _fmt(1234567.89) == "1234567.89"
    assert _fmt(622384.45) == "622384.45"
    assert _fmt(19000.0) == "19000"
    assert _fmt(4653.8) == "4653.8"
    assert _fmt(None) == "未提供"
    assert "e+" not in _fmt(98765432.1)


# ──────────────────────────── 计数不许自己长出来 ────────────────────────────

def _one_line_material() -> MaterialList:
    line = MaterialLine(glass_no="BL-1", width_mm=1000.0, height_mm=2000.0,
                        qty=2, piece_area_m2=2.0, total_area_m2=4.0)
    return MaterialList(source_file="料单.xls",
                        sheets=[MaterialSheet(sheet_name="1-玻璃单", lines=[line])])


def test_tally_is_reset_between_runs() -> None:
    """同一个 ctx 跑两遍，计数不能累加成两倍（那会让报告说「比了 150 行」）。"""
    ctx = CheckContext(material_lists=[_one_line_material()])
    first = {t.rule_id: t.compared for t in run_checks(ctx).tallies}
    second = {t.rule_id: t.compared for t in run_checks(ctx).tallies}
    assert first == second
    assert first["area-formula"] == 1


# ---------------------------------------------- 新形状（2026-09-20 用户给的范本）

def _one(rule_id="contract-vs-material", severity="error", message="价档 370 元/㎡ 面积对不上",
         where="合同 X", expected="", actual=""):
    from schemas.order import CheckFinding

    return CheckFinding(rule_id=rule_id, severity=severity, message=message,
                        where=where, expected=expected, actual=actual)


def test_the_report_is_two_sections_and_never_claims_a_confirmation() -> None:
    """用户 2026-09-20 拍板：核对页**只出两节**。

    范本里还有一节「必改项（你已确认）」，那一节装的是用户在对话里给的指令
    （「粗磨边改为精磨边」）。核对页没有对话、没有那句指令，**硬填一个
    「你已确认」是假话**——这条盯着它别长回来。
    """
    from bll.check.report_text import build

    text = build([_one()], checked_rules=["contract-vs-material"], tallies=[])
    assert "发现 1 处问题：" in text
    assert "三、" not in text, "核对页不该出第三节"
    assert "你已确认" not in text and "必改项" not in text


def test_the_chat_check_tool_describes_the_report_it_really_builds() -> None:
    """对话那条核对工具（`file_tools.check_files`）的说明照报告真有的那两节写（P9 文档审计查出）。

    原先写「三节报告（对得上的 / 要处理的 / 没核成的）」——那是 2026-09-15 的形状，
    2026-09-20 换成两节之后这句没跟着改。改代码的人读说明就会照着三节去找。
    """
    from bll.ai.file_tools import check_files

    doc = check_files.__doc__ or ""
    assert "三节" not in doc and "对得上的" not in doc and "两节" not in doc, doc
    assert "发现 N 处问题" in doc and "其余" in doc, doc


def test_every_item_line_remembers_which_finding_it_came_from() -> None:
    """**报告要能点回出错的地方**（用户同日第 2 条）——一段纯文本点不了，
    所以每一行记着自己对应 `findings` 里第几条。"""
    from bll.check.report_text import build_lines

    rows = [_one(message="第一条"), _one(message="第二条", severity="warning")]
    lines = build_lines(rows, checked_rules=["contract-vs-material"], tallies=[])
    hits = {ln.finding for ln in lines if ln.finding >= 0}
    assert hits == {0, 1}, "两条发现都要有行指得回去"
    # 抬头、时间、小标题这些不对应任何一条，点了没有意义
    for ln in lines:
        if ln.kind in ("title", "meta", "head"):
            assert ln.finding == -1


def test_soft_items_over_the_limit_are_counted_not_silently_dropped() -> None:
    """第二节的软提醒超过 `max_todo` 时要说「另有 N 条」（2026-09-25 P9）：原先只切片、一个字不提，
    模板写着「一条都不会悄悄消失」。软提醒只在厂里把 info 归进「要处理的」时才出现，照那样配。"""
    from bll.check.report_text import build

    # cannot_check 给空清单会回落缺省（info 进「没核成」），所以填一个用不到的级别
    cfg = {"presentation": {"triage": {"todo": ["error", "warning", "info"],
                                       "cannot_check": ["skipped"]},
                            "report": {"max_todo": 2}}}
    rows = [_one(message=f"可关注第{i}条", severity="info") for i in range(1, 4)]
    text = build(rows, checked_rules=["contract-vs-material"], tallies=[], cfg=cfg)
    assert "可关注第1条" in text and "可关注第2条" in text and "可关注第3条" not in text
    assert "另有 1 条要留意的没逐条列出来" in text


def test_expected_and_actual_live_in_the_tooltip_not_as_extra_lines() -> None:
    """2026-11-04 起报告不再另起「应为 / 实际」两行（发现那一句里本来就写着两边各是什么，第二遍是机械的复述）。
    **两格的原值一个字不丢**：在那一行的悬停里（`orchestrate.finding_tip`），也一个字不编。"""
    from bll.check import orchestrate
    from bll.check.report_text import build, build_lines

    f = _one(expected="1.52SGP", actual="1.9SGP")
    text = build([f], checked_rules=["contract-vs-material"], tallies=[])
    assert "应为：" not in text and "实际：" not in text
    tip = orchestrate.finding_tip(f.model_dump())
    assert "应该是：1.52SGP" in tip and "实际是：1.9SGP" in tip

    lines = build_lines([_one()], checked_rules=["contract-vs-material"], tallies=[])
    assert not [ln for ln in lines if ln.kind == "table"], "不再有对照那几行"


def test_the_report_carries_no_emoji_or_pictographs() -> None:
    """范本用的是 ⚠️ ✓ → ～，那几个撞铁律 5；而且 `sanitize.py` 会剥、
    `test_plain_text_ui` 会扫——照抄出来走对话那条路会被剥成半残。
    当天用户拍板守铁律 5，这条钉着别退回去。"""
    from bll.check.report_text import build

    text = build([_one(expected="甲", actual="乙")],
                 checked_rules=["contract-vs-material"], tallies=[])
    for bad in ("⚠", "✓", "→", "～", "✗", "●", "▲"):
        assert bad not in text, f"报告里出现了 {bad}"


def test_the_closing_does_not_promise_what_the_system_cannot_do() -> None:
    """范本末尾问「要不要我直接按这套改动生成新版合同」。**那个能力现在没有**
    ——按核对发现改出一版合同系统做不到，写出来就是空头支票。
    结尾那句「上面第 N 条要你来定。」2026-10-15 也删了（不留提醒）：报告停在第二节最后一条。"""
    from bll.check.report_text import build, build_lines

    text = build([_one()], checked_rules=["contract-vs-material"], tallies=[])
    assert "要你来定" not in text
    assert "生成新版" not in text and "改出新版" not in text
    assert not [ln for ln in build_lines([_one()], checked_rules=["contract-vs-material"], tallies=[])
                if ln.kind == "tail"]


def test_what_the_ai_noticed_is_shown_in_full_not_collapsed_as_not_run() -> None:
    """AI 的意见是 info，原先照级别进「没核成」、被收成一行「AI 看出来的——这 N 条没跑」，原话一个字不摆
    （2026-10-14 真 qwen：「两份不是同一笔业务」就埋在那一行里）。现在落「其他可关注的」、整句摆出来。"""
    from bll.check.present import bucket_of, count_buckets

    rows = [CheckFinding(rule_id="ai-semantic", severity="info",
                         message="AI 看出来的，需人工核实：两份不是同一笔业务，客户与项目都不一样"),
            CheckFinding(rule_id="ai-mapping", severity="info",
                         message="AI 看出来的，需人工核实：这张表是逐片明细"),
            CheckFinding(rule_id="drawing-crossref", severity="info",
                         message="没有图纸参与本次核对，图号对不上号这半边查不了")]
    text = build(rows, checked_rules=["ai-semantic", "drawing-crossref"])
    soft = [ln for ln in text.splitlines() if "要留意：" in ln]
    assert any("两份不是同一笔业务，客户与项目都不一样" in ln for ln in soft)
    assert any("这张表是逐片明细" in ln for ln in soft)
    assert "没跑" not in text
    assert bucket_of("info", rule_id="ai-semantic") == "todo" and bucket_of("info") == "cannot_check"
    assert count_buckets([{"severity": "info", "rule_id": "ai-semantic"}, {"severity": "info"}])["cannot_check"] == 1


def test_the_opening_counts_rules_that_really_matched_and_kinds_not_lines() -> None:
    """「对上了」不数报过问题的规则；「没核」按原因归拢（2026-10-14 真跑查出 18 条说成 18 类）。"""
    tallies = [CheckTally(rule_id="contract-vs-material", compared=8, unit="个价档"),
               CheckTally(rule_id="area-formula", compared=75, unit="行")]
    rows = [CheckFinding(rule_id="area-formula", severity="error", message="第 3 行单件面积与宽×高不符"),
            *[CheckFinding(rule_id=rid, severity="info", message=f"任务单未提供，无法核对{rid}")
              for rid in ("perimeter-formula", "packaging-consistency", "drawing-ref")]]
    text = build(rows, checked_rules=["contract-vs-material", "area-formula", "perimeter-formula",
                                      "packaging-consistency", "drawing-ref"], tallies=tallies)
    assert "发现 1 处问题：" in text
    ok = next(ln for ln in text.splitlines() if "对上了" in ln)
    assert "合同价档 8 个" in ok and "面积" not in ok, ok
    assert "没核：没有生产任务单（3 项）。" in text, text


def test_multi_line_quotes_stay_on_one_line_and_pairs_are_not_repeated() -> None:
    """AI 摘的原文带换行时后几行顶格、缩进乱；AI 比对的两边原话已经在那一句里，不再在应为 / 实际下面印一遍（2026-10-14）。"""
    f = CheckFinding(rule_id="ai-semantic", severity="warning",
                     message="AI 看出来的，需人工核实：加工要求不是一回事——「精磨四边\n钢化」对「粗磨四边」",
                     expected="精磨四边\n钢化", actual="粗磨四边")
    lines = build([f]).splitlines()
    body = [ln for ln in lines if "精磨四边" in ln]
    assert len(body) == 1 and "精磨四边 / 钢化" in body[0], body
