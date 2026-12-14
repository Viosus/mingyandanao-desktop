"""核对进度（bll/check/progress.py，2026-12-14）：用户「如果是长时间任务要告诉用户核对实时进度和预估时间，
起码透明化流程让用户知道工作是否在进行」。

锁住：
- 那一句是「正在<这一步>。已用 X，预计还要约 Y（，最多 Z 分钟）。」：读文件说第几份、核对员说第几步与这一步看哪份的哪一块；
- 预计：读文件按这一趟量到的每份多久；核对员按时间估（典型用时，比典型久了就当还要再用这么久），不按步数——
  同日烟台那组真跑按步数估，预计来回跳、还在「不到 1 分钟」上停了一分多钟；「最多」只在核对员那一段有（那个秒数上限是真掐的）；
- 每秒报一次（在后台线程里），收尾之后一句都不再报；
- run_boxes 接上：读文件、按规则核都报；核对员每一步都报；
- 核对页：现在这一趟的进度上提示条，换下来的、被请停的那一趟不摆。
"""

from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bll.check import progress as prog  # noqa: E402


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def _tracker(**kw):
    clock = Clock()
    prog._AGENT_SECS.clear()
    lines: list = []
    t = prog.Tracker(lines.append, tick_s=0, now=clock, **kw)
    return t, clock, lines


def test_reading_says_which_file_and_how_long_is_left() -> None:
    t, clock, lines = _tracker(ai=True, agent=True, agent_cap_s=300)
    t.files(2)
    t.file("原版.jpg")
    assert lines[-1] == "正在读第 1 / 2 份「原版.jpg」。已用 0 秒，预计还要约 3 分钟，最多 7 分钟。"
    clock.t = 20.0
    t.file("改版.jpg")                       # 第一份读了 20 秒：剩下那份按 20 秒估
    assert lines[-1].startswith("正在读第 2 / 2 份「改版.jpg」。已用 20 秒，")
    clock.t = 85.0
    t.step("understand", prog.STEP_UNDERSTAND)
    assert lines[-1].startswith("正在认这几份文件。已用 1 分 25 秒，预计还要约 3 分钟，最多 7 分钟")


def test_the_agent_part_is_timed_and_its_cap_is_the_most() -> None:
    t, clock, lines = _tracker(ai=True, agent=True, agent_cap_s=300)
    clock.t = 60.0
    t.agent_round(1, prog.AGENT_FIRST)
    assert lines[-1].startswith("正在细查第 1 步：通读这几份文件和程序报的问题。已用 1 分 0 秒，")
    clock.t = 90.0
    t.agent_tool(1, "放大看「改版.jpg」下方那一块")
    assert lines[-1].startswith("正在细查第 1 步：放大看「改版.jpg」下方那一块。已用 1 分 30 秒")
    clock.t = 100.0
    t.agent_round(2, prog.AGENT_NEXT)                # 细查用了 40 秒：典型 150 秒，还要 110 秒
    est, most = t.remaining()
    assert est == prog._AGENT_S - 40 and most == 300 - 40 + prog._WRAP_S
    assert "预计还要约 2 分钟，最多 5 分钟" in lines[-1]
    clock.t = 260.0                                  # 细查用了 200 秒，比典型久：当还要再用这么久，但不过上限
    est, most = t.remaining()
    assert est == most == 300 - 200 + prog._WRAP_S
    clock.t = 360.0
    t.step("wrap", prog.STEP_WRAP)
    assert lines[-1].startswith("正在写结论。已用 6 分 0 秒，预计还要不到 1 分钟")
    t.close()
    assert list(prog._AGENT_SECS) == [300.0], "跑完的这一趟记下来，往后按它估"
    t, clock, lines = _tracker(ai=True, agent=True, agent_cap_s=300)
    prog._AGENT_SECS.extend([90.0, 100.0, 110.0])
    t.agent_round(1, prog.AGENT_FIRST)
    assert t.remaining()[0] == 100.0, "按这个程序开着时跑完的几趟的中位数估"


def test_a_long_agent_run_neither_jumps_at_each_step_nor_sits_on_under_a_minute() -> None:
    """同日烟台那组真跑的时间线：细查 24 秒起，第 2 / 3 / 4 步在 101 / 105 / 228 秒，324 秒到点收尾。
    起先按「每一步平均多久 × 还剩几步」估：预计在「约 4 分钟」「不到 1 分钟」之间来回跳，
    还在「不到 1 分钟」上停了一分多钟（其实还剩三分钟）。"""
    t, clock, lines = _tracker(ai=True, agent=True, agent_cap_s=300)
    steps = {24: 1, 101: 2, 105: 3, 228: 4}
    for sec in range(24, 324):
        clock.t = float(sec)
        if sec in steps:
            before = t.remaining()[0] if sec > 24 else None
            t.agent_round(steps[sec], prog.AGENT_NEXT)
            assert before is None or t.remaining()[0] == before, f"{sec} 秒：换一步，预计跟着跳了"
        est, most = t.remaining()
        assert est <= most
        if most >= 60:
            assert "不到 1 分钟" not in t.line() and est >= 60, f"{sec} 秒：离上限还远就说了「不到 1 分钟」"
    t.close(finished=False)


def test_drawing_cad_is_estimated_by_pages_and_counts_the_next_file() -> None:
    """同日 T6 加工图（59 张小图）真跑的时间线：第 9 秒开始画，第 2 页在 28 秒、第 7 页在 38 秒，一份画了 124 秒。
    起先这一段按典型值估，画两分钟那一路都说「不到 1 分钟」。第 1 页要把整张图录一遍，最慢，不拿它算每页多久。"""
    t, clock, lines = _tracker(ai=False)
    clock.t = 9.0
    t.cad_file("原版.dxf", 1, 2)
    t.cad_page("原版.dxf", "正在读图……")
    t.cad_page("原版.dxf", "正在排版：第 1 / 59 页……")
    assert lines[-1].startswith("正在把「原版.dxf」画成图，第 1 / 59 页。")
    clock.t = 28.0
    t.cad_page("原版.dxf", "正在排版：第 2 / 59 页……")
    clock.t = 38.0
    t.cad_page("原版.dxf", "正在排版：第 7 / 59 页……")
    est, most = t.remaining()
    # 这一份：第 2 页起每页 2 秒，还剩 53 页；后面那一份当跟这一份一样（已画 29 秒 + 还要 106 秒）；
    # 画完还要叠起来比，当两边都是 59 页（那一趟真跑第 38 秒时实际还剩 350 秒）
    assert most is None and est == 2.0 * 53 + (29 + 2.0 * 53) + prog._pictures_s([59, 59], False) + prog._RULES_S
    assert "预计还要约 6 分钟" in lines[-1], lines[-1]
    clock.t = 133.0
    t.cad_file("改版.dxf", 2, 2)
    assert t._cad_secs == [124.0]
    assert lines[-1].startswith("正在把「改版.dxf」画成图。")
    assert t.remaining()[0] >= 20, "下一份还没排页：按典型值估，不说没事了"
    # 画完了叠起来比：两边各 59 页，两两试配对 + 一对一对逐处比（同日真跑 123 秒）
    clock.t = 265.0
    t.pictures([59, 59])
    t.step("pictures", prog.STEP_PICTURES)
    est, _most = t.remaining()
    assert 110 <= est <= 160, est
    assert "预计还要约 2 分钟" in lines[-1], lines[-1]


def test_without_the_agent_there_is_no_most_and_a_stopped_run_is_not_learned_from() -> None:
    t, clock, lines = _tracker(ai=False)
    t.files(1)
    t.file("料单.csv")
    t.step("rules", prog.STEP_RULES)
    assert lines[-1] == "正在按规则核。已用 0 秒，预计还要不到 1 分钟。"
    t, clock, lines = _tracker(ai=True, agent=True, agent_cap_s=300)
    t.agent_round(1, prog.AGENT_FIRST)
    clock.t = 30.0
    t.close(finished=False)
    assert not prog._AGENT_SECS


def test_it_ticks_every_second_and_stops_when_closed() -> None:
    lines: list = []
    got_two = threading.Event()

    def sink(line: str) -> None:
        lines.append(line)
        if len(lines) >= 2:
            got_two.set()

    t = prog.Tracker(sink, tick_s=0.05)
    assert got_two.wait(5), "没有每隔一会儿报一次"
    t.close()
    n = len(lines)
    threading.Event().wait(0.2)
    assert len(lines) == n, "收尾之后还在报"


def test_what_each_agent_step_is_said_as() -> None:
    names = {1: "原版.jpg", 2: "改版.jpg", 3: "报价单.xlsx"}

    def said(name, args):
        return prog.tool_said(name, args, names.get, lambda b: tuple(b) if b else None)

    assert said("look", {"items": [{"file": 2, "box": [0.3, 0.7, 0.7, 0.95]}]}) == "放大看「改版.jpg」下方那一块"
    assert said("look", {"items": [{"file": 2}, {"file": 1}]}) == "并排看「改版.jpg」和「原版.jpg」整页"
    assert said("read", {"file": 3, "sheet": "图纸", "start": 28, "count": 20}) == "翻看「报价单.xlsx」表「图纸」第 28～47 行"
    assert said("find", {"text": "BLJG-201"}) == "在几份文件里找「BLJG-201」"
    assert said("find", {"text": "杭州", "file": 3}) == "在「报价单.xlsx」里找「杭州」"
    assert said("calc", {"exprs": ["754 / 2"]}) == "算数"
    assert prog.where_on_page((0.0, 0.0, 0.3, 0.3)) == "左上角" and prog.where_on_page((0, 0, 1, 0.9)) == "大半页"
    # 好几页的（CAD 一张小图一页）要说看的是第几页，不然人分不清在看哪张图
    pages = {1: 4, 2: 4, 3: 0}.get

    def said_pages(name, args):
        return prog.tool_said(name, args, names.get, lambda b: tuple(b) if b else None, pages)

    assert said_pages("look", {"items": [{"file": 2, "page": 3, "box": [0.6, 0.0, 1.0, 1.0]}]}) == "放大看「改版.jpg」第 3 页右侧那一块"
    assert said_pages("look", {"items": [{"file": 1}]}) == "放大看「原版.jpg」第 1 页"
    assert said("look", {"items": [{"file": 1}]}) == "放大看「原版.jpg」整页"


def test_run_boxes_reports_reading_and_rules_and_nothing_after_it_returns(tmp_path) -> None:
    from bll.check import orchestrate

    a = tmp_path / "a.csv"
    b = tmp_path / "b.csv"
    for p in (a, b):
        p.write_text("编号,宽,高\nBL-1,100,200\n", encoding="utf-8-sig")
    lines: list = []
    got = orchestrate.run_boxes([("核对框 1", [str(a)]), ("核对框 2", [str(b)])], use_ai=False,
                                progress=lines.append)
    assert got.report is not None
    assert any(x.startswith("正在读第 1 / 2 份「a.csv」") for x in lines), lines
    assert any(x.startswith("正在读第 2 / 2 份「b.csv」") for x in lines), lines
    assert any(x.startswith("正在按规则核") for x in lines), lines
    n = len(lines)
    threading.Event().wait(1.3)
    assert len(lines) == n, "run_boxes 返回之后还在报"


def test_the_agent_reports_each_step(tmp_path) -> None:
    from bll.ai.llm_client import ChatResult, ToolCall
    from bll.check import agent as ag
    from bll.check import ai_review as ar
    from tests.test_check_agent import LLM, _boxes

    boxes = _boxes(tmp_path)
    views = ar.render_boxes(boxes, {})
    turns = [[ToolCall(call_id="c1", name="look",
                       arguments=json.dumps({"items": [{"file": 1, "box": [0.7, 0.4, 1.0, 0.6]}], "question": "写的什么"})),
              # 烟台那组真跑：look 一份不是图的（Excel），当场被拒——进度别说「放大看」
              ToolCall(call_id="c2", name="look", arguments=json.dumps({"items": [{"file": 2}], "question": "写的什么"}))],
             ChatResult(content=json.dumps({"findings": []}))]

    def chat(messages, **kw):
        if kw.get("use_vision"):
            return ChatResult(content="看到 352")
        turn = turns.pop(0)
        return ChatResult(tool_calls=turn) if isinstance(turn, list) else turn

    t, _clock, lines = _tracker(ai=True, agent=True, agent_cap_s=300)
    got = ag.investigate(boxes, views, {}, [], cfg={}, llm_cfg=LLM, chat_fn=chat, tracker=t)
    assert got.ok
    said = [x.split("。")[0] for x in lines]
    assert said == ["正在细查第 1 步：通读这几份文件和程序报的问题", "正在细查第 1 步：放大看「图.png」右侧那一块",
                    "正在细查第 2 步：定下一步查哪儿"], said


def test_the_page_shows_only_the_current_runs_progress(monkeypatch, tmp_path) -> None:
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from activity import check_activity as ca
    from tests.test_check_ai_offscreen import _drop, _model, _no_threads, _page

    page = _page(monkeypatch, tmp_path)
    _no_threads(monkeypatch)
    _model(monkeypatch, True)
    _drop(page, tmp_path)
    page.run_box_check()
    worker = page._box_worker                                       # noqa: SLF001
    assert isinstance(worker, ca._AiCheckWorker)                    # noqa: SLF001
    worker.progressed.emit("正在读第 1 / 1 份「料单.csv」。已用 2 秒，预计还要约 3 分钟，最多 6 分钟。")
    assert page._hint.text().startswith("正在读第 1 / 1 份")         # noqa: SLF001
    page._box_worker_stale = True                                   # noqa: SLF001
    worker.progressed.emit("正在按规则核。已用 9 秒。")
    assert page._hint.text().startswith("正在读第 1 / 1 份"), "被请停的那一趟不摆"
    page._box_worker_stale = False                                  # noqa: SLF001
    page._clear_box_worker()                                        # noqa: SLF001
    page._hint.setText("结果那一句")                                 # noqa: SLF001
    worker.progressed.emit("正在按规则核。已用 9 秒。")
    assert page._hint.text() == "结果那一句", "换下来的那一趟不摆，不盖结果"
