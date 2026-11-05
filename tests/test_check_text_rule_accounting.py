"""`box-text-diff` 只在真跑过的时候才报进 checked_rules（2026-09-23 放行前审第二条 blocker）。

病是这样的：`box-text-diff` 加进了 `cross_box.RULE_IDS`，而**它不在 `compare_boxes` 里跑**
——它在 `compare_documents` 里（`from_files.run_box_check` 另外调一次）。
可 `compare_boxes` 的 `checked` 是照「名册里有、YAML 里开着」算的，于是一条它从没执行过的
规则被它报成了「跑过」。

真文件实跑到的两种样子（samples 里冠鲁那两份）：
- 框里一份纯文本都没有（= 厂里最常见的「合同 + 料单」）→ 报告印
  「另有 1 条规则跑完没报问题：两框文本逐行对账」，**确凿的假话**；
- 框 1 有文本、框 2 没有 → 同一份报告里一行说「跑完没报问题」、另一行说
  「逐行对账这一项没得比」，**自己跟自己打架**。

**这正是 CLAUDE.md 2026-09-17 那条从另一头漏回来**（「`checked` 照 YAML 里开着的算，
与跑没跑无关……只回报这一趟真正评过的规则 id」）：当时按「只有一个框有内容」那条早退路
修的，没动规则清单这一头。

为什么 `tests/test_arrows_and_text_check.py` 那条断言（它写的是对的）没拦住：
那边框里**只有 txt**，`has_domain` 为假 → `compare_boxes` 整个不被调用 → 走不到出错的
那半边。**有料单 / 合同在场才触发**，而那才是厂里的常态——所以这份用例一律带着料单跑。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.check.cross_box import RULE_IDS, _PAIR_RULE_IDS, compare_boxes  # noqa: E402
from bll.check.from_files import Box, BoxFile, TextDoc, run_box_check  # noqa: E402
from bll.check.report_text import build  # noqa: E402
from schemas.order import MaterialLine, MaterialList, MaterialSheet  # noqa: E402


def _ml(rows, *, src: str = "料单.xls") -> MaterialList:
    """rows: [(编号, 宽, 高, 数量)]"""
    lines = [MaterialLine(seq=i + 1, glass_no=no, width_mm=w, height_mm=h, qty=q,
                          piece_area_m2=w * h / 1e6, total_area_m2=w * h / 1e6 * q)
             for i, (no, w, h, q) in enumerate(rows)]
    return MaterialList(source_file=src, project_name="歇甲城", has_price=False,
                        sheets=[MaterialSheet(sheet_name="1-玻璃单",
                                              project_name="歇甲城", lines=lines)])


def _glass_boxes():
    """两个框都放料单、**一份纯文本都不放**——厂里最常见的那种组合。

    **`files` 必须给**（写这份用例时当场踩到）：`compare_boxes` 第一句是
    `filled = [b for b in boxes if b.files]`，不给就整个走「没得比」的早退路、
    `checked` 恒空——用例于是**带着 bug 也是绿的**，反证一跑就露馅。
    造的框要像真从 `read_box` 出来的那样。
    """
    a = Box(label="核对框 1", material_lists=[_ml([("BL-1", 1000, 2000, 2)])],
            files=[BoxFile(path="料单.xls", fmt="xls", doc_kind="material_list", read=True)])
    b = Box(label="核对框 2",
            material_lists=[_ml([("BL-1", 1000, 2000, 3)], src="料单-回传.xls")],
            files=[BoxFile(path="料单-回传.xls", fmt="xls", doc_kind="material_list",
                           read=True)])
    return a, b


def test_a_rule_that_did_not_run_is_not_reported_as_checked():
    """没有纯文本时，`box-text-diff` 不许出现在 checked_rules 里。"""
    a, b = _glass_boxes()
    assert not a.documents and not b.documents

    report = run_box_check([a, b])

    assert "box-text-diff" not in report.checked_rules


def test_the_report_does_not_claim_the_text_rule_passed():
    """报告里那句「另有 N 条规则跑完没报问题」不许把它算进去——那是假话。"""
    a, b = _glass_boxes()
    report = run_box_check([a, b])

    said = build(report.findings, checked_rules=report.checked_rules,
                 tallies=report.tallies)

    assert not [ln for ln in said.splitlines()
                if "逐行对账" in ln and "跑完没报问题" in ln]


def test_one_sided_text_does_not_produce_two_contradicting_lines():
    """框 1 有文本、框 2 没有：不许一行说「跑完没报问题」、另一行说「没得比」。"""
    a, b = _glass_boxes()
    a.documents.append(TextDoc(name="聊天记录.txt", path="聊天记录.txt",
                               text="张三：改精磨四边\n"))

    report = run_box_check([a, b])
    said = build(report.findings, checked_rules=report.checked_rules,
                 tallies=report.tallies)

    assert "box-text-diff" not in report.checked_rules
    assert not [ln for ln in said.splitlines()
                if "逐行对账" in ln and "跑完没报问题" in ln]
    # 该说的那句还在（2026-11-04 起收成「没核」那一行里的一个短语，原话在那一行的悬停里）
    assert "只有一边有文字文件" in said
    ok = [ln for ln in said.splitlines() if "对上了" in ln or "没报问题" in ln]
    assert not [ln for ln in ok if "文字" in ln], ok


def test_it_is_reported_exactly_once_when_it_really_ran():
    """两边都有文本时**真跑了**：报一次，不是两次（原先 compare_boxes 会再假报一次）。"""
    a, b = _glass_boxes()
    a.documents.append(TextDoc(name="甲.txt", path="甲.txt", text="第一行\n第二行\n"))
    b.documents.append(TextDoc(name="乙.txt", path="乙.txt", text="第一行\n第三行\n"))

    report = run_box_check([a, b])

    assert report.checked_rules.count("box-text-diff") == 1
    # 计数照旧收得到（`from_files` 那个循环仍然遍历全份 RULE_IDS）
    assert [t for t in report.tallies if t.rule_id == "box-text-diff"]


def test_compare_boxes_only_reports_the_rules_it_itself_runs():
    """判据落在这一处：`compare_boxes` 回的 checked 只能是它自己跑的那几条。"""
    a, b = _glass_boxes()

    _findings, checked = compare_boxes([a, b], {"rules": {}})

    assert set(checked) <= set(_PAIR_RULE_IDS)
    assert "box-text-diff" not in _PAIR_RULE_IDS


def test_the_full_registry_still_lists_every_rule():
    """`RULE_IDS` 仍要是全份——中文名名册、出厂 YAML 声明、`from_files` 收 tally 都靠它。
    把 box-text-diff 从它里面删掉「顺手修好」这个 bug，会同时打断那三处。"""
    assert "box-text-diff" in RULE_IDS
    assert set(_PAIR_RULE_IDS) < set(RULE_IDS)


# ---------------------------------------------------------------- 举例要印原文

def test_examples_quote_the_original_line_not_the_normalised_one():
    """报告里「例如：…」印的必须是**原文那一行**（2026-09-23 放行前审第三条）。

    归一（NFKC）是拿来比的，不是拿来展示的：㎡ 会变成 m2、全角冒号括号变半角。
    真实差异「合计面积：1283.86㎡（A地块）」印成「合计面积:1283.86m2(A地块)」之后，
    **人拿这句话去原件里搜是搜不到的**——而报告的第一用途就是照着去原件里找那一行。
    """
    a, b = _glass_boxes()
    a.documents.append(TextDoc(name="甲.txt", path="甲.txt",
                               text="合计面积：1283.86㎡（A地块）\n"))
    b.documents.append(TextDoc(name="乙.txt", path="乙.txt", text="别的内容\n"))

    report = run_box_check([a, b])
    said = "\n".join(f.message for f in report.findings if f.rule_id == "box-text-diff")

    assert "1283.86㎡" in said and "（A地块）" in said
    assert "m2" not in said and "(A地块)" not in said
