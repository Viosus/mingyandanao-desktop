"""核对页的 AI 核对（离屏）。2026-09-16 用户拍板「ai 先看文件、理解语义，遇到数字内容分配给
模块去做」；2026-09-27 用户拍板「所有核对功能只要能有 ai 参与就默认用 ai 而非模块，模块只是
辅助 ai」——「AI 核对」那颗键没了，拖进框那一拍先问模型可不可用（`bll/ai/availability`），
可用就起 AI 那种线程，不可用退回模块并在提示条第一句说为什么。

锁的：没有那颗键了、框空着时如实说；模型可用 → 拖入排 1500ms 那一拍、`run_box_check` 起
`_AiCheckWorker`；不可用 → `_BoxCheckWorker`、提示条第一句带原因；两种线程只有一个槽位，
AI 跑着时再来一次就说「还在跑」并记下要补一次（页面上原先那个 `run_ai_check()` 入口只剩用例在调，
2026-10-04 删）；AI 跑着时框里又变了 → 请它停、作废那一趟；
AI 的结果走按框核对同一条显示路；没出结果时也要发 box_check_shown(False)。

2026-10-15 用户：「不要出现任何关于ai的工作状况的提醒文字」「检查所有页面上的提醒文字，全删」（铁律 12
延伸）——走不走 AI 照旧由模型可不可用定（判据没动），但界面上一个字都不再说：`run_box_check` 回「已开始核对。」、
两种线程同一句进度、没有「AI 核对」那一块、抬头 / 右上角不写「AI 核对」、提示条不说「这一次没用 AI」
「AI 这一步没成」「结果不写进数据库」。下面几条改成钉「不再出现」。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402
from tests import probes_pages as pp  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _page(monkeypatch, tmp_path):
    from bll.store import db as db_mod

    db_path = str(tmp_path / "check_ai.db")
    conn = db_mod.connect(db_path)
    conn.close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))

    from activity.check_activity import CheckActivity

    page = CheckActivity()
    page._exec_dialogs = False        # noqa: SLF001
    return page


def _box():
    from bll.check.from_files import Box, BoxFile

    return Box(label="核对框 1", files=[BoxFile(path="a.csv", fmt="csv", doc_kind="table",
                                                read=True, note="普通表格")])


def _drop(page, tmp_path, name: str = "料单.csv", box: int = 0) -> None:
    f = tmp_path / name
    f.write_text("编号,宽,高\nBL-1,100,200\n", encoding="utf-8-sig")
    page._boxes[box].add_paths([str(f)])                        # noqa: SLF001


def _no_threads(monkeypatch):
    """两种工作线程都只建不跑——这里测的是页面挑了哪一种、说了什么，不是线程里的活。"""
    from activity import check_activity as ca

    monkeypatch.setattr(ca._AiCheckWorker, "start", lambda self: None)     # noqa: SLF001
    monkeypatch.setattr(ca._BoxCheckWorker, "start", lambda self: None)    # noqa: SLF001


def _model(monkeypatch, ok: bool, why: str = "") -> None:
    from bll.ai import availability

    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (ok, why))


# ---------------------------------------------------------------- 键没了、入口还在

def test_the_ai_button_is_gone_and_empty_boxes_say_so(monkeypatch, tmp_path) -> None:
    page = _page(monkeypatch, tmp_path)
    assert not hasattr(page, "_ai_btn"), "「AI 核对」不再是一颗键——模型可用时它是缺省"
    _model(monkeypatch, True)
    said = page.run_box_check()
    assert "空的" in said
    assert pp.ai_worker(page) is None and page._box_worker is None   # noqa: SLF001
    assert "「AI 核对」" not in said, "指去一颗已经不存在的键"


# ---------------------------------------------------------------- 拖进框：模型可用就走 AI

def test_a_drop_schedules_the_long_debounce_when_the_model_is_available(monkeypatch, tmp_path) -> None:
    from activity import check_activity as ca

    page = _page(monkeypatch, tmp_path)
    monkeypatch.setattr(page, "run_box_check", lambda: "")
    _model(monkeypatch, True)
    _drop(page, tmp_path)
    assert page._debounce.isActive()                              # noqa: SLF001
    assert page._debounce.interval() == ca._AI_DEBOUNCE_MS == 1500  # noqa: SLF001


def test_run_box_check_starts_an_ai_worker_when_the_model_is_available(monkeypatch, tmp_path) -> None:
    from activity import check_activity as ca

    page = _page(monkeypatch, tmp_path)
    _no_threads(monkeypatch)
    _model(monkeypatch, True)
    _drop(page, tmp_path)
    said = page.run_box_check()
    assert said == "已开始核对。", said
    assert isinstance(page._box_worker, ca._AiCheckWorker)        # noqa: SLF001
    assert pp.ai_worker(page) is page._box_worker                     # noqa: SLF001
    assert page.is_box_check_running()
    # 进度两种线程同一句中性的话，AI 不当主语
    assert page._hint.text() == "正在读这些文件并逐项比对……", page._hint.text()   # noqa: SLF001
    page._clear_box_worker()                                       # noqa: SLF001
    assert page._box_worker is None and pp.ai_worker(page) is None    # noqa: SLF001


def test_run_box_check_falls_back_to_modules_without_saying_so(monkeypatch, tmp_path) -> None:
    """模型用不上 → 起模块那种线程（判据没动），但界面上不说「这一次没用 AI（…）」（2026-10-15）。"""
    from activity import check_activity as ca
    from schemas.order import CheckReport

    why = "文本模型 API key 未配置"
    page = _page(monkeypatch, tmp_path)
    _no_threads(monkeypatch)
    _model(monkeypatch, False, why)
    _drop(page, tmp_path)
    said = page.run_box_check()
    assert said == "已开始核对。" and why not in said, said
    worker = page._box_worker                                      # noqa: SLF001
    assert isinstance(worker, ca._BoxCheckWorker)                  # noqa: SLF001
    assert pp.ai_worker(page) is None                                 # noqa: SLF001
    assert not hasattr(worker, "no_ai_why")
    assert page._hint.text() == "正在读这些文件并逐项比对……"     # noqa: SLF001
    page._on_box_checked([_box()], CheckReport(), "")             # noqa: SLF001
    hint = page._hint.text()                                       # noqa: SLF001
    assert hint.startswith("这一次用的是"), "只说这一次读了哪几份（数据）"
    for gone in ("没用 AI", "按模块核对", why, "不写进数据库"):
        assert gone not in hint, (gone, hint)
    # 2026-09-28 铁律 12：不再接「按框比对是即时的，不写进数据库（要留档请用…）」那句说明与下一步
    assert "按框比对是即时的" not in hint and "导入文件到这一单" not in hint, hint
    assert "订单云文件夹" not in hint, "指去一颗已经不存在的键"
    page._clear_box_worker()                                       # noqa: SLF001


def test_the_ai_worker_shares_the_single_slot(monkeypatch, tmp_path) -> None:
    """AI 那种线程落在与模块那种**同一个**槽位上：它跑着时再来一次，就说「还在跑」并记下要补一次，
    不另起第二条线程。"""
    from activity import check_activity as ca

    page = _page(monkeypatch, tmp_path)
    _no_threads(monkeypatch)
    _model(monkeypatch, True)
    _drop(page, tmp_path)
    page._debounce.stop()                                          # noqa: SLF001
    page.run_box_check()
    worker = page._box_worker                                      # noqa: SLF001
    assert isinstance(worker, ca._AiCheckWorker)
    assert page.is_box_check_running()
    again = page.run_box_check()
    assert "还在跑" in again
    assert page._box_worker is worker                              # noqa: SLF001
    assert page._box_rerun_pending is True                         # noqa: SLF001
    page._box_rerun_pending = False                                # noqa: SLF001
    page._clear_box_worker()                                       # noqa: SLF001


def test_a_drop_while_ai_runs_asks_it_to_stop_and_voids_that_run(monkeypatch, tmp_path) -> None:
    """AI 正看着的时候框里又变了：请那条线程停（模型那头流式收到下一片就断）、记下要补一次；
    它交回来的那一趟**作废并说一句**，不摆过期的结果、也不静默丢掉。"""
    from bll.check.ai_review import AiCheckResult
    from schemas.order import CheckReport

    page = _page(monkeypatch, tmp_path)
    _no_threads(monkeypatch)
    _model(monkeypatch, True)
    _drop(page, tmp_path)
    page._debounce.stop()                                          # noqa: SLF001
    page.run_box_check()
    worker = page._box_worker                                      # noqa: SLF001
    assert page._box_worker_stale is False                         # noqa: SLF001
    # 线程没真起（start 打了桩），Qt 对没在跑的线程 requestInterruption 是空操作、
    # isInterruptionRequested 恒 False——所以记「请没请它停」，不看那面旗
    asked: list[int] = []
    monkeypatch.setattr(worker, "requestInterruption", lambda: asked.append(1))

    _drop(page, tmp_path, name="任务单.csv", box=1)               # 第二个框里放进一份
    assert page._box_rerun_pending is True                         # noqa: SLF001
    assert asked == [1], "AI 看的已经不是框里现在这几份，该请它停"
    assert page._box_worker_stale is True                          # noqa: SLF001
    assert not page._debounce.isActive(), "补跑由 _clear_box_worker 兑现，不另排一拍"  # noqa: SLF001

    shown: list[bool] = []
    page.box_check_shown.connect(shown.append)
    res = AiCheckResult(boxes=[_box()], report=CheckReport(), ok=True)
    page._on_ai_checked([_box()], res, "")                         # noqa: SLF001
    assert shown == [False]
    assert "作废" in page._hint.text() and "再对一遍" in page._hint.text()   # noqa: SLF001
    assert page._report_heading == "", "过期那一趟摆上去了"   # noqa: SLF001

    # 收尾：线程结束 → 兑现「再对一遍」（自动模式下走防抖那一拍）
    page._clear_box_worker()                                       # noqa: SLF001
    assert page._box_rerun_pending is False                        # noqa: SLF001
    assert page._debounce.isActive()                               # noqa: SLF001
    page._debounce.stop()                                          # noqa: SLF001


# ---------------------------------------------------------------- 结果怎么摆

def test_ai_result_is_shown_like_any_box_check(monkeypatch, tmp_path) -> None:
    """AI 那种线程的结果走按框核对同一条显示路：报告里有 AI 那条发现（正文不带署名），
    抬头、右上角、提示条一个字都不说 AI（2026-10-15；「AI 核对」那一块整个撤了）。"""
    from bll.check.ai_review import AiCheckResult
    from schemas.order import CheckFinding, CheckReport

    page = _page(monkeypatch, tmp_path)
    box = _box()
    report = CheckReport(
        findings=[CheckFinding(rule_id="ai-semantic", severity="warning",
                               message="两边磨边写法不是一回事",
                               where="核对框 1 / a.csv / 加工要求")],
        checked_rules=["ai-semantic"], passed=True, summary="")
    res = AiCheckResult(boxes=[box], report=report, views=[], understanding={"files": []},
                        notes=["文件 1「a.csv」表「Sheet1」：AI 认成逐片明细，模块照这个映射读出 2 行"],
                        model="qwen-test", ok=True)
    shown: list[bool] = []
    page.box_check_shown.connect(shown.append)
    page._on_ai_checked([box], res, "")                        # noqa: SLF001
    assert shown == [True]
    assert page._report_heading == "核对报告 · 按框核对"        # noqa: SLF001
    for gone in ("_ai_panel", "_ai_title", "_ai_text", "_ai_scroll"):
        assert not hasattr(page, gone), gone
    # 2026-09-20 起这张表装的是**报告**（一条发现占好几行），不再是一行一条发现
    assert any(page._finding_at(r) == 0                         # noqa: SLF001
               for r in range(page._table.rowCount())), "那一条 AI 发现要在报告里"
    shown_text = "\n".join(page._table.item(r, 0).text() for r in range(page._table.rowCount())
                           if page._table.item(r, 0) is not None)
    assert "两边磨边写法不是一回事" in shown_text
    for gone in ("AI 核对", "qwen-test", "AI 认成", "需人工核实", "看出来的"):
        assert gone not in shown_text, gone
        assert gone not in page._hint.text(), gone             # noqa: SLF001
        assert gone not in page._summary.text(), gone          # noqa: SLF001
    assert page._summary.text() == "按框核对 · 1 个框"           # noqa: SLF001
    assert page._hint.text().startswith("这一次用的是"), page._hint.text()   # noqa: SLF001


def test_rules_are_shown_while_the_agent_still_runs(monkeypatch, tmp_path) -> None:
    """2026-12-14 用户「可以先摆常规检查结果」：核对员开查前先交的那一份当场摆上，圈照转、进度照换；
    查完整份换上。不是现在这一趟的、作废了的不摆。"""
    from activity import check_activity as ca
    from bll.check import orchestrate as orc
    from schemas.order import CheckFinding, CheckReport

    _no_threads(monkeypatch)
    _model(monkeypatch, True)
    page = _page(monkeypatch, tmp_path)
    _drop(page, tmp_path)
    page.run_box_check()
    worker = page._box_worker                                       # noqa: SLF001
    assert isinstance(worker, ca._AiCheckWorker)                    # noqa: SLF001
    box = _box()
    early = CheckReport(findings=[CheckFinding(rule_id="r1", severity="warning", message="规则先报的一条",
                                               where="核对框 1 / a.csv")],
                        checked_rules=["r1"], passed=True, summary="")
    shown: list[bool] = []
    page.box_check_shown.connect(shown.append)
    worker.partial.emit(orc.BoxRun(boxes=[box], report=early))

    def text() -> str:
        return "\n".join(page._table.item(r, 0).text() for r in range(page._table.rowCount())   # noqa: SLF001
                         if page._table.item(r, 0) is not None)                                    # noqa: SLF001

    assert "规则先报的一条" in text() and shown == [True]
    assert page._busy.is_busy(), "圈照转"                           # noqa: SLF001
    worker.progressed.emit("正在细查第 2 步：定下一步查哪儿。已用 1 分 10 秒，预计还要约 2 分钟。")
    assert page._hint.text().startswith("正在细查第 2 步")          # noqa: SLF001

    late = CheckReport(findings=early.findings + [CheckFinding(rule_id="ai-semantic", severity="info",
                                                              message="核对员补的一条")],
                       checked_rules=["r1", "ai-semantic"], passed=True, summary="")
    from types import SimpleNamespace

    page._on_ai_checked([box], SimpleNamespace(report=late), "")    # noqa: SLF001
    assert "规则先报的一条" in text() and "核对员补的一条" in text()

    # 作废了的那一趟先交的不摆
    page._table.setRowCount(0)                                      # noqa: SLF001
    page._box_worker_stale = True                                   # noqa: SLF001
    worker.partial.emit(orc.BoxRun(boxes=[box], report=early))
    assert "规则先报的一条" not in text()


def test_failed_ai_step_is_not_said(monkeypatch, tmp_path) -> None:
    """AI 那一步没成（模型没配 / mock / 超时）而模块那份报告照出：这一趟有结果，界面上不说 AI 没成（2026-10-15）。"""
    from bll.check.ai_review import AiCheckResult
    from schemas.order import CheckReport

    page = _page(monkeypatch, tmp_path)
    box = _box()
    res = AiCheckResult(boxes=[box], report=CheckReport(), ok=False,
                        error="模型是演示（mock）模式，没有真的看文件。")
    shown: list[bool] = []
    page.box_check_shown.connect(shown.append)
    page._on_ai_checked([box], res, "")                        # noqa: SLF001
    assert shown == [True]
    hint = page._hint.text()                                   # noqa: SLF001
    for gone in ("AI 这一步没成", "mock", "按模块核对"):
        assert gone not in hint, (gone, hint)


def test_no_result_at_all_tells_the_dock_it_did_not_show(monkeypatch, tmp_path) -> None:
    """线程连结果都没交回来（读文件炸了）：提示条说原因，**并发 box_check_shown(False)**
    ——眼睛那个小浮层等的是这个信号，不发它就一直停在「正在核对」。"""
    page = _page(monkeypatch, tmp_path)
    shown: list[bool] = []
    page.box_check_shown.connect(shown.append)
    page._on_ai_checked(None, None, "核对时出错了。")           # noqa: SLF001
    assert shown == [False]
    assert page._hint.text() == "核对时出错了。"               # noqa: SLF001
    page._on_ai_checked(None, None, "")                        # noqa: SLF001
    assert page._hint.text() == "按框核对没有出结果。", "没给原因时的兜底不说 AI"   # noqa: SLF001


def test_worker_failure_sentences_carry_no_next_step() -> None:
    """三种线程出错时交回来的那句只说结果（2026-09-28 铁律 12：不接「请重试 / 联系管理员」）。

    2026-10-26 起那几句与活一起挪进 `bll/check/orchestrate`（网页版核对同一份），线程的 run 只转调它。"""
    import inspect

    from activity import check_activity as ca
    from bll.check import orchestrate as orc

    for cls, fn in ((ca._RunCheckWorker, orc.run_check_now),               # noqa: SLF001
                    (ca._BoxCheckWorker, orc.run_boxes), (ca._AiCheckWorker, orc.run_boxes)):  # noqa: SLF001
        assert fn.__name__ in inspect.getsource(cls.run), cls
    for said in (orc.READ_FAILED, orc.CHECK_FAILED, orc.RUN_FAILED):
        assert "出错了" in said, said
    for src in (inspect.getsource(orc.run_boxes), inspect.getsource(orc.run_check_now),
                orc.READ_FAILED, orc.CHECK_FAILED, orc.RUN_FAILED):
        for tail in ("请重试", "联系管理员", "稍后"):
            assert tail not in src, tail
