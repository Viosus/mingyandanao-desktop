"""「AI审单」审几个文件的三步工作流程（2026-11-24 用户：「把ai审单界面做成用户可以看到过程的工作流程，先用核对功能确认文件之间
信息对称，然后提取信息找出缺少的项，最后工艺审核」；拍板「只改电脑版审几个文件」「核对出对不上的停在第一步等人」）。

锁：
- 对得上的几份：核对文件 → 找缺项 → 工艺审核依次走完，跑完停在工艺审核；第 2 步只摆清单那几组、第 3 步只摆工艺那几组；
- 对不上的：停在第 1 步标红，读那一轮不起、模型一次都不问；点「接着审」才往下；
- 一份文件也跑第 1 步（框里那几条规则照查），说「只有一份文件，没得比」；
- 第 1 步没核成照样往下走，原因写在那一步上；
- 框里换了文件三步复位，上一趟交回来的结论不收；「从头再审」从第 1 步重来；
- 那一排卡片上的字只有名字与结果（铁律 12）；共享的 `bll/inbox/board.py` 默认行为不变（只是电脑版子类多报一声）。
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

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from activity.audit_activity import AuditActivity  # noqa: E402
from tests.probes_pages import audit_current_step, audit_step_state  # noqa: E402
from bll.ai import availability, llm_client  # noqa: E402
from bll.ai.llm_client import ChatResult  # noqa: E402
from bll.widgets import audit_text as at  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def model(monkeypatch):
    calls: list = []

    def fake(messages, **kw):
        calls.append(messages[-1]["content"])
        return ChatResult(content=json.dumps({"items": [{"key": "salesman", "value": "张三", "quote": "业务员：张三"}]},
                                             ensure_ascii=False), finish_reason="stop")

    monkeypatch.setattr(llm_client, "chat", fake)
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    return calls


@pytest.fixture
def page():
    p = AuditActivity()
    p._exec_dialogs = False                                       # noqa: SLF001
    yield p
    p.shutdown()
    p.deleteLater()


def _write(tmp_path, name: str, text: str) -> str:
    f = tmp_path / name
    f.write_text(text, encoding="utf-8")
    return str(f)


def test_matching_files_walk_all_three_steps(page, model, tmp_path):
    a = _write(tmp_path, "聊天甲.txt", "业务员：张三\n交期 9 月 30 日\n")
    b = _write(tmp_path, "聊天乙.txt", "业务员：张三\n交期 9 月 30 日\n")
    page.on_files_dropped([a, b])
    assert audit_step_state(page, "check") == ("done", at.CHECK_CLEAN)
    assert audit_step_state(page, "items")[0] in ("done", "problem") and audit_step_state(page, "items")[1]
    assert audit_step_state(page, "review")[0] in ("done", "problem") and audit_step_state(page, "review")[1]
    assert audit_current_step(page) == "review" and page._panel.sections() == "review"   # noqa: SLF001
    assert len(model) >= 1, "第 2 步读了文件"
    assert page._panel.row_for("salesman") is None                # noqa: SLF001 - 第 3 步只摆工艺那几组
    page._on_step_picked("items")                                 # noqa: SLF001
    assert page._panel.sections() == "items" and page._panel.row_for("salesman") is not None   # noqa: SLF001
    page._on_step_picked("check")                                 # noqa: SLF001
    assert page._step_stack.currentIndex() == 0                   # noqa: SLF001
    texts = [page._check_list.item(i).text() for i in range(page._check_list.count())]   # noqa: SLF001
    assert texts and texts[0].startswith("核对报告")


def test_mismatching_files_stop_at_step_one_until_continued(page, model, tmp_path):
    a = _write(tmp_path, "聊天甲.txt", "业务员：张三\n交期 9 月 30 日\n")
    b = _write(tmp_path, "聊天乙.txt", "业务员：张三\n交期 10 月 8 日\n")
    page.on_files_dropped([a, b])
    status, said = audit_step_state(page, "check")
    assert status == "problem" and said.startswith("发现 ") and said.endswith("处对不上")
    assert audit_step_state(page, "items") == ("todo", "") and audit_step_state(page, "review") == ("todo", "")
    assert model == [], "停在第 1 步：读那一轮不起、一次都不问模型"
    assert page._board.result() is None and audit_current_step(page) == "check"   # noqa: SLF001
    assert page._continue_btn.isVisibleTo(page) or not page._continue_btn.isHidden()   # noqa: SLF001
    from ui.widgets.line_icons import token_color

    red = token_color("state.error").name()
    reds = [page._check_list.item(i) for i in range(page._check_list.count())   # noqa: SLF001
            if page._check_list.item(i).foreground().color().name() == red]
    assert reds, "对不上的那几条标红"
    page.continue_audit()
    assert page._continue_btn.isHidden()                          # noqa: SLF001
    assert audit_step_state(page, "check")[0] == "problem", "第 1 步的结论不改，照旧标红"
    assert audit_step_state(page, "items")[0] in ("done", "problem") and len(model) >= 1
    assert audit_current_step(page) == "review"


def test_a_single_file_still_runs_step_one(page, model, tmp_path):
    page.on_files_dropped([_write(tmp_path, "下单资料.txt", "业务员：张三\n")])
    assert audit_step_state(page, "check") == ("done", at.CHECK_SINGLE)
    assert audit_step_state(page, "review")[0] in ("done", "problem")


def test_a_check_that_could_not_run_does_not_stop_the_flow(page, model, tmp_path, monkeypatch):
    from bll.check import orchestrate

    monkeypatch.setattr(orchestrate, "run_boxes",
                        lambda jobs, **kw: orchestrate.BoxRun(error=orchestrate.READ_FAILED))
    page.on_files_dropped([_write(tmp_path, "下单资料.txt", "业务员：张三\n")])
    status, said = audit_step_state(page, "check")
    assert status == "done" and said == at.check_failed(orchestrate.READ_FAILED)
    assert audit_step_state(page, "review")[0] in ("done", "problem"), "没核成照样往下走"


def test_changing_the_files_resets_the_steps_and_restart_runs_again(page, model, tmp_path):
    a = _write(tmp_path, "聊天甲.txt", "业务员：张三\n交期 9 月 30 日\n")
    b = _write(tmp_path, "聊天乙.txt", "业务员：张三\n交期 10 月 8 日\n")
    page.on_files_dropped([a, b])
    assert audit_step_state(page, "check")[0] == "problem"
    gen = page._flow_gen                                          # noqa: SLF001
    page._on_check_done(gen - 1, object(), 2)                     # noqa: SLF001 - 上一趟晚到的不收
    assert audit_step_state(page, "check")[0] == "problem"
    page._box.remove_path(b)                                      # noqa: SLF001
    assert page._flow_gen > gen                                   # noqa: SLF001
    assert audit_step_state(page, "check") == ("done", at.CHECK_SINGLE)
    assert audit_step_state(page, "items")[0] in ("done", "problem")
    page.restart_flow()
    assert audit_step_state(page, "check") == ("done", at.CHECK_SINGLE)
    page.clear_files()
    assert all(audit_step_state(page, k) == ("todo", "") for k, _n in at.STEPS)


def test_the_step_cards_show_names_and_results_only():
    """卡片上只有名字（核对文件 / 找缺项 / 工艺审核）与一句结果（数据）；状态那一枚是画的（铁律 5、12）。"""
    from ui.widgets.step_row import WorkflowSteps

    steps = WorkflowSteps(at.STEPS)
    try:
        assert [steps.card(k).step.label.text() for k, _n in at.STEPS] == ["核对文件", "找缺项", "工艺审核"]
        steps.set_state("check", "problem", at.check_problems(3))
        assert steps.state("check") == "problem" and steps.said("check") == "发现 3 处对不上"
        assert steps.card("check").step.mark.how == "problem"
        got = []
        steps.picked.connect(got.append)
        steps.card("items").clicked.emit()
        assert got == ["items"] and steps.current() == "items"
    finally:
        steps.deleteLater()


def test_the_shared_board_is_unchanged_and_only_the_desktop_worker_reports_phases():
    """共享的 `bll/inbox/board.Pass` 没有 phase 这一说（网页版、手机照用）；电脑版的 `LooseWorker` 覆盖三个钩子报一声。"""
    from activity.audit_board import LooseWorker
    from bll.inbox import board

    assert not hasattr(board.Pass, "phase")
    for name in ("_standards", "_standards_scan", "_capability"):
        assert name in LooseWorker.__dict__, name
