"""核对页的 AI 核对（离屏）。2026-09-16 用户拍板「ai 先看文件、理解语义，遇到数字内容分配给
模块去做」；2026-09-27 用户拍板「所有核对功能只要能有 ai 参与就默认用 ai 而非模块，模块只是
辅助 ai」——「AI 核对」那颗键没了，拖进框那一拍先问模型可不可用（`bll/ai/availability`），
可用就起 AI 那种线程，不可用退回模块并在提示条第一句说为什么。

锁的：没有那颗键了、框空着时如实说；模型可用 → 拖入排 1500ms 那一拍、`run_box_check` 起
`_AiCheckWorker`；不可用 → `_BoxCheckWorker`、提示条第一句带原因；两种线程只有一个槽位，
AI 跑着时再来一次就说「还在跑」并记下要补一次（页面上原先那个 `run_ai_check()` 入口只剩用例在调，
2026-10-04 删）；AI 跑着时框里又变了 → 请它停、作废那一趟；
AI 的结果走按框核对同一条显示路但抬头 / 总结 / 提示条说明这是 AI 核对；AI 没成时第一句就说，
没出结果时也要发 box_check_shown(False)。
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
    assert page._ai_worker is None and page._box_worker is None   # noqa: SLF001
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
    assert "AI 先看" in said, said
    assert isinstance(page._box_worker, ca._AiCheckWorker)        # noqa: SLF001
    assert page._ai_worker is page._box_worker                     # noqa: SLF001
    assert page.is_box_check_running()
    assert "AI 正在看" in page._hint.text()                        # noqa: SLF001
    page._clear_box_worker()                                       # noqa: SLF001
    assert page._box_worker is None and page._ai_worker is None    # noqa: SLF001


def test_run_box_check_falls_back_to_modules_and_says_why_first(monkeypatch, tmp_path) -> None:
    from activity import check_activity as ca
    from schemas.order import CheckReport

    why = "文本模型 API key 未配置"
    page = _page(monkeypatch, tmp_path)
    _no_threads(monkeypatch)
    _model(monkeypatch, False, why)
    _drop(page, tmp_path)
    said = page.run_box_check()
    assert why in said, said
    worker = page._box_worker                                      # noqa: SLF001
    assert isinstance(worker, ca._BoxCheckWorker)                  # noqa: SLF001
    assert page._ai_worker is None                                 # noqa: SLF001
    assert worker.no_ai_why == why
    # 线程跑完把结果交回来：提示条**第一句**就说这一次没用 AI 与为什么，后面接原来那句
    page._on_box_checked([_box()], CheckReport(), "")             # noqa: SLF001
    hint = page._hint.text()                                       # noqa: SLF001
    assert hint.startswith(f"这一次没用 AI（{why}），按模块核对。"), hint
    assert "这一次用的是" in hint, "后面接的是这一次读了哪几份（数据）"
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
    assert page._report_heading != "核对报告 · AI 核对", "过期那一趟摆上去了"   # noqa: SLF001

    # 收尾：线程结束 → 兑现「再对一遍」（自动模式下走防抖那一拍）
    page._clear_box_worker()                                       # noqa: SLF001
    assert page._box_rerun_pending is False                        # noqa: SLF001
    assert page._debounce.isActive()                               # noqa: SLF001
    page._debounce.stop()                                          # noqa: SLF001


# ---------------------------------------------------------------- 结果怎么摆

def test_ai_result_is_shown_with_its_own_heading_and_notes(monkeypatch, tmp_path) -> None:
    from bll.check.ai_review import AI_PREFIX, AiCheckResult
    from schemas.order import CheckFinding, CheckReport

    page = _page(monkeypatch, tmp_path)
    box = _box()
    report = CheckReport(
        findings=[CheckFinding(rule_id="ai-semantic", severity="warning",
                               message=AI_PREFIX + "两边磨边写法不是一回事",
                               where="核对框 1 / a.csv / 加工要求")],
        checked_rules=["ai-semantic"], passed=True, summary="")
    res = AiCheckResult(boxes=[box], report=report, views=[], understanding={"files": []},
                        notes=["文件 1「a.csv」表「Sheet1」：AI 认成逐片明细，模块照这个映射读出 2 行"],
                        model="qwen-test", ok=True)
    shown: list[bool] = []
    page.box_check_shown.connect(shown.append)
    page._on_ai_checked([box], res, "")                        # noqa: SLF001
    assert shown == [True]
    assert page._report_heading == "核对报告 · AI 核对"        # noqa: SLF001
    # AI 说的话有**自己那一块**（2026-09-17 用户「没有一个地方专门贴 ai 的输出」）：
    # 在此之前它是塞进总结区的，和模块算的混在同一段灰字里分不出谁说的；
    # 而总结区同日按用户要求整块砍掉了，不另开一块 AI 就一个字都没地方去。
    assert page._ai_scroll.isVisible() or not page.isVisible()  # noqa: SLF001
    assert page._ai_title.text().startswith("AI 核对（模型 qwen-test）")   # noqa: SLF001
    assert "数字全部由模块算" in page._ai_title.text()          # noqa: SLF001
    assert "读出 2 行" in page._ai_text.text()                  # noqa: SLF001
    # 2026-09-20 起这张表装的是**报告**（一条发现占好几行），不再是一行一条发现
    assert any(page._finding_at(r) == 0                         # noqa: SLF001
               for r in range(page._table.rowCount())), "那一条 AI 发现要在报告里"
    # 「AI 的意见需人工核实、数字由模块算」由 AI 那块的标题说（上面钉着「数字全部由模块算」），
    # 提示条不再抄一遍（2026-09-28 铁律 12）；只留「不写进数据库」这个事实
    assert page._hint.text() == "结果不写进数据库。", page._hint.text()   # noqa: SLF001
    assert page._summary.text() == "AI 核对 · 1 个框"           # noqa: SLF001


def test_failed_ai_step_is_said_plainly(monkeypatch, tmp_path) -> None:
    """AI 那一步没成（模型没配 / mock / 超时）：模块那份报告照出，提示条**第一句**就说。"""
    from bll.check.ai_review import AiCheckResult
    from schemas.order import CheckReport

    page = _page(monkeypatch, tmp_path)
    box = _box()
    res = AiCheckResult(boxes=[box], report=CheckReport(), ok=False,
                        error="模型是演示（mock）模式，AI 这一步没有真的看文件。")
    page._on_ai_checked([box], res, "")                        # noqa: SLF001
    assert page._hint.text().startswith("AI 这一步没成")         # noqa: SLF001
    assert "mock" in page._hint.text(), "原因要说出来"           # noqa: SLF001
    assert "按模块核对" in page._hint.text()                     # noqa: SLF001
    assert "下面的" not in page._hint.text()                     # noqa: SLF001
    assert page._ai_title.text().startswith("AI 这一步没成")     # noqa: SLF001


def test_no_result_at_all_tells_the_dock_it_did_not_show(monkeypatch, tmp_path) -> None:
    """线程连结果都没交回来（读文件炸了）：提示条说原因，**并发 box_check_shown(False)**
    ——眼睛那个小浮层等的是这个信号，不发它就一直停在「正在核对」。"""
    page = _page(monkeypatch, tmp_path)
    shown: list[bool] = []
    page.box_check_shown.connect(shown.append)
    page._on_ai_checked(None, None, "AI 核对时出错了。")           # noqa: SLF001
    assert shown == [False]
    assert page._hint.text().startswith("AI 核对时出错了")       # noqa: SLF001


def test_worker_failure_sentences_carry_no_next_step() -> None:
    """三种线程出错时交回来的那句只说结果（2026-09-28 铁律 12：不接「请重试 / 联系管理员」）。"""
    import inspect

    from activity import check_activity as ca

    for cls in (ca._RunCheckWorker, ca._BoxCheckWorker, ca._AiCheckWorker):   # noqa: SLF001
        src = inspect.getsource(cls.run)
        assert "出错了" in src, cls
        for tail in ("请重试", "联系管理员", "稍后"):
            assert tail not in src, (cls, tail)
