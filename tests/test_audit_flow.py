"""`bll/inbox/audit_flow.py`：「AI审单」三步工作流程每一步怎么算、那一句怎么说（2026-11-24，零 Qt）。"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.inbox import audit_flow  # noqa: E402
from bll.inbox.checklist import Tally  # noqa: E402
from bll.widgets import audit_text as at  # noqa: E402


def _finding(severity: str, rule_id: str = "box-piece-diff"):
    return SimpleNamespace(severity=severity, rule_id=rule_id)


def test_only_error_and_warning_findings_count_as_a_mismatch():
    report = SimpleNamespace(findings=[_finding("warning"), _finding("info", "box-nothing-to-compare"),
                                       _finding("info", "ai-semantic"), _finding("error")])
    assert len(audit_flow.problem_findings(report, cfg={})) == 2, "AI 的 info（说的是一个意思）不算对不上"
    assert audit_flow.check_result(SimpleNamespace(report=report), 2, cfg={}) == ("problem", "发现 2 处对不上")
    assert audit_flow.blocks("problem") and not audit_flow.blocks("done")


def test_check_results_for_clean_single_and_failed_runs():
    clean = SimpleNamespace(report=SimpleNamespace(findings=[_finding("info", "box-nothing-to-compare")]))
    assert audit_flow.check_result(clean, 2, cfg={}) == ("done", at.CHECK_CLEAN)
    assert audit_flow.check_result(clean, 1, cfg={}) == ("done", at.CHECK_SINGLE)
    failed = SimpleNamespace(report=None, error="读文件时出错了。")
    assert audit_flow.check_result(failed, 2, cfg={}) == ("done", "没核成：读文件时出错了")


def test_items_result_names_what_is_missing():
    res = SimpleNamespace(tally=Tally(missing=3, important_missing=1, conflict=1, to_confirm=2))
    assert audit_flow.items_result(res) == ("problem", "缺 3 项（重要 1）、有冲突 1 项、待确认 2 项")
    assert audit_flow.items_result(SimpleNamespace(tally=Tally(to_confirm=1))) == ("done", "待确认 1 项")
    assert audit_flow.items_result(SimpleNamespace(tally=Tally(optional_missing=2))) == ("done", "齐了，可不填的缺 2 项")
    assert audit_flow.items_result(SimpleNamespace(tally=Tally())) == ("done", at.ALL_THERE)
    assert audit_flow.items_result(None) == ("todo", "")


def test_review_result_names_outsourcing_and_differences():
    from bll.inbox.capability import CONFIRM, OUTSOURCE

    rows = [SimpleNamespace(status=OUTSOURCE), SimpleNamespace(status=OUTSOURCE), SimpleNamespace(status=CONFIRM),
            SimpleNamespace(status="ok")]
    res = SimpleNamespace(nonexistent=[], review=SimpleNamespace(rows=rows, summary=""), capability=None,
                          internal=[SimpleNamespace(different=True)], standards=[])
    assert audit_flow.review_result(res) == ("problem", "外协 2 片、要确认 1 片、与内控标准不同 1 处")
    fine = SimpleNamespace(nonexistent=[], review=SimpleNamespace(rows=[SimpleNamespace(status="ok")], summary=""),
                           capability=None, internal=[], standards=[])
    assert audit_flow.review_result(fine) == ("done", at.REVIEW_FINE)
    # 2026-12-02：每片都判断不了（设备参数没填全）原先也说「都能做」——照实说几片判断不了
    unknown = SimpleNamespace(nonexistent=[], capability=None, internal=[], standards=[],
                              review=SimpleNamespace(rows=[SimpleNamespace(status="unknown")] * 3,
                                                     summary="3 片判断不了"))
    assert audit_flow.review_result(unknown) == ("done", "3 片判断不了")
    empty = SimpleNamespace(nonexistent=[], review=SimpleNamespace(rows=[], summary="没有逐片尺寸"), capability=None,
                            internal=[], standards=[])
    assert audit_flow.review_result(empty) == ("done", "没有逐片尺寸")
