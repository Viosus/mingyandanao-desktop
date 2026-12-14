"""核对员（bll/check/agent.py，2026-12-14 起试）：不联网，模型是假的、照剧本回工具调用。

锁住：
- 它收到的是核对要求原话、有哪几份文件（哪几份能看图）、程序已经写进报告的、初看写的意见、文件里读出来的字；
- 四样工具按它的调用真做：look 裁那一块交看图模型（带图）、read 读没给全的行、find 找字、calc 算数；
- 它交的结论过数字闸门：工具回的话里有的数放行，编的、算式重算对不上的整条丢；指得出位置的带上 area；
- 到了轮数上限不硬断，不给工具再问一次；只说话不交 JSON 的再要一次；
- 接在 run_ai_check 里：它成了初看的 notes 不进报告、它的结论进；它没成退回 notes。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.ai.llm_client import ChatResult, LlmError, ToolCall   # noqa: E402
from bll.check import agent as ag                               # noqa: E402
from bll.check import ai_review as ar                           # noqa: E402
from bll.check.from_files import Box, BoxFile                   # noqa: E402
from schemas.order import CheckFinding                          # noqa: E402

LLM = {"text": {"model": "fake-model"}}


def _boxes(tmp_path: Path):
    from PIL import Image

    img = tmp_path / "图.png"
    Image.new("RGB", (800, 600), (255, 255, 255)).save(img)
    rows = [["编号", "宽", "高"]] + [[f"X-{i}", str(1000 + i), "2000"] for i in range(1, 151)]
    return [Box(label="核对框 1", files=[BoxFile(path=str(img), fmt="image", doc_kind="text", read=True,
                                                text="技术要求 352")]),
            Box(label="核对框 2", files=[BoxFile(path=str(tmp_path / "单.txt"), fmt="txt", doc_kind="text", read=True,
                                                text="料单正文", grids=[("表1", rows)])])]


def _call(i: int, name: str, args: dict) -> ToolCall:
    return ToolCall(call_id=f"c{i}", name=name, arguments=json.dumps(args, ensure_ascii=False))


class Script:
    """假模型：看图那一次（use_vision）回固定的话；其余照剧本一轮一轮回。"""

    def __init__(self, *turns, look: str = "图上标着 377，标在两条竖线之间") -> None:
        self.turns = list(turns)
        self.look_reply = look
        self.calls: list = []
        self.looks: list = []

    def __call__(self, messages, **kw):
        if kw.get("use_vision"):
            self.looks.append(messages)
            return ChatResult(content=self.look_reply, finish_reason="stop")
        self.calls.append((json.loads(json.dumps(messages, ensure_ascii=False, default=str)), kw.get("tools")))
        turn = self.turns.pop(0) if self.turns else {"findings": []}
        if isinstance(turn, Exception):
            raise turn
        if isinstance(turn, list):
            return ChatResult(tool_calls=turn, finish_reason="tool_calls")
        if isinstance(turn, str):
            return ChatResult(content=turn, finish_reason="stop")
        return ChatResult(content=json.dumps(turn, ensure_ascii=False), finish_reason="stop")


def test_the_agent_uses_its_tools_and_only_what_it_saw_gets_through(tmp_path) -> None:
    boxes = _boxes(tmp_path)
    views = ar.render_boxes(boxes, {})
    reported = [CheckFinding(rule_id="box-picture-diff", severity="warning", message="程序报的那一条：352 改成了 377")]
    script = Script(
        [_call(1, "look", {"items": [{"file": 1, "box": [0.5, 0.25, 1.0, 0.75]}], "question": "这里标的是多少"}),
         _call(2, "read", {"file": 2, "sheet": "表1", "start": 140, "count": 3}),
         _call(3, "find", {"text": "X-145"}),
         _call(4, "calc", {"exprs": ["754 / 2"]})],
        {"findings": [
            {"text": "改过的那个尺寸标的是 377，标在两条竖线之间", "file": 1, "page": 1, "box": [0.5, 0.25, 1.0, 0.75]},
            {"text": "表1 第 140 行是 X-139，宽 1139", "file": 2},
            {"text": "多出 999 片"},
            {"text": "可能是一半：377", "calc": ["754 / 2 = 370"]},
            {"text": "可能是一半：377", "calc": ["754 / 2 = 377"], "important": True},
        ]})
    got = ag.investigate(boxes, views, {"notes": ["初看写的一条"]}, reported, cfg={}, llm_cfg=LLM,
                         focus_text="只看尺寸", chat_fn=script)
    assert got.ok, got.error
    first, tools = script.calls[0]
    told = first[1]["content"]
    assert "核对要求：只看尺寸" in told and "程序报的那一条" in told and "初看写的一条" in told
    assert "文件 1　核对框 1 /「图.png」　图片，可以 look" in told
    assert [t["function"]["name"] for t in tools] == ["look", "read", "find", "calc"]

    # 四样工具都真做了，回的话按 tool_call_id 接在后面
    second = script.calls[1][0]
    outs = {m["tool_call_id"]: m["content"] for m in second if m.get("role") == "tool"}
    assert outs["c1"] == "图上标着 377，标在两条竖线之间"
    assert "r140: X-139\t1139\t2000" in outs["c2"] and "一共 151 行" in outs["c2"]
    assert "r146: X-145" in outs["c3"]
    assert outs["c4"] == "754 / 2 = 377"
    look = script.looks[0]
    parts = look[1]["content"]
    assert look[0]["content"] == ag._LOOK_SYSTEM
    assert parts[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert "「图.png」[0.50, 0.25, 1.00, 0.75] 那一块" in parts[0]["text"]

    msgs = [f.message for f in got.findings]
    assert msgs == ["改过的那个尺寸标的是 377，标在两条竖线之间", "表1 第 140 行是 X-139，宽 1139", "可能是一半：377"]
    first_f = got.findings[0]
    assert first_f.area == [0, 400.0, 150.0, 400.0, 300.0] and first_f.where == "核对框 1 / 图.png"
    assert got.findings[1].area == [] and got.findings[1].source_file.endswith("单.txt")
    assert [f.severity for f in got.findings] == ["info", "info", "warning"]
    assert all(f.rule_id == ar.RULE_AI_SEMANTIC for f in got.findings)
    assert any("1 条意见里写了它没看到过" in n for n in got.notes)
    assert any("1 条意见里的算式重算对不上" in n for n in got.notes)
    assert got.looks == 1 and got.rounds == 2 and len(got.trace) == 4


def test_the_agent_wraps_up_at_the_round_cap_and_asks_once_for_json(tmp_path) -> None:
    boxes = _boxes(tmp_path)
    views = ar.render_boxes(boxes, {})
    calc = [_call(1, "calc", {"exprs": ["1 + 1"]})]
    script = Script(calc, calc, {"findings": [{"text": "图上写着 352"}]})
    got = ag.investigate(boxes, views, {}, [], cfg={"ai_review": {"agent_max_rounds": 2}}, llm_cfg=LLM,
                         chat_fn=script)
    assert got.ok and [f.message for f in got.findings] == ["图上写着 352"]
    last, tools = script.calls[-1]
    assert tools is None and "查到这里为止" in last[-1]["content"]

    script = Script("我看完了，没什么问题。", {"findings": []})
    got = ag.investigate(boxes, views, {}, [], cfg={}, llm_cfg=LLM, chat_fn=script)
    assert got.ok and got.findings == []
    last, tools = script.calls[-1]
    assert tools is None and last[-1]["content"] == "只输出那个 JSON 对象，不要别的字。"

    script = Script("还是不交", "还是不交")
    got = ag.investigate(boxes, views, {}, [], cfg={}, llm_cfg=LLM, chat_fn=script)
    assert not got.ok and got.error


def test_the_time_cap_cuts_a_long_think_and_asks_for_the_conclusion(tmp_path, monkeypatch) -> None:
    """秒数上限在一次调用里面也算（2026-12-14 真跑：开着思考的一轮想了六分钟，300 秒的上限跑成 423 秒）：
    到点了掐掉这一轮，不给工具、不开思考再问一次。"""
    boxes = _boxes(tmp_path)
    views = ar.render_boxes(boxes, {})
    clock = {"t": 0.0}
    monkeypatch.setattr(ag, "_now", lambda: clock["t"])
    seen: list = []

    def chat(messages, **kw):
        seen.append(kw)
        if kw.get("tools"):
            clock["t"] = 500.0                      # 想了很久
            assert kw["should_stop"]() is True
            return ChatResult(content="想到一半", finish_reason="stopped")
        assert kw["should_stop"]() is False, "收尾那一次不再掐"
        return ChatResult(content=json.dumps({"findings": [{"text": "图上写着 352"}]}, ensure_ascii=False))

    got = ag.investigate(boxes, views, {}, [], cfg={"ai_review": {"agent_max_seconds": 300}}, llm_cfg=LLM,
                         chat_fn=chat)
    assert got.ok and [f.message for f in got.findings] == ["图上写着 352"]
    assert seen[0]["thinking"] is True and seen[1]["thinking"] is False and seen[1]["tools"] is None


def test_look_says_why_it_cannot_and_stops_at_its_cap(tmp_path) -> None:
    boxes = _boxes(tmp_path)
    views = ar.render_boxes(boxes, {})
    script = Script()
    run = ag._Run(ag._sources(boxes, views), cfg={}, llm_cfg=LLM, model="", chat_fn=script, should_stop=None,
                  p=dict(ar._params({}), agent_max_looks=1))
    assert "不是图" in run.look({"items": [{"file": 2}], "question": "写的什么"})
    assert "只有 1 页" in run.look({"items": [{"file": 1, "page": 3}], "question": "写的什么"})
    assert "没有文件 9" in run.look({"items": [{"file": 9}], "question": "写的什么"})
    assert run.look({"items": [{"file": 1}], "question": "写的什么"}).startswith("图上标着")
    assert "用完了" in run.look({"items": [{"file": 1}], "question": "再看一次"})
    assert run.calc({"exprs": ["(1200 - 2 × 50) ÷ 4", "abc"]}) == "(1200 - 2 × 50) ÷ 4 = 275\nabc：算不出"
    assert "没有叫「表9」的表" in run.read({"file": 2, "sheet": "表9"})
    assert "L1: 料单正文" in run.read({"file": 2, "start": 1}) or "r1:" in run.read({"file": 2, "start": 1})


def _understand(notes) -> dict:
    return {"files": [{"file": 1, "doc_kind": "other", "why": "", "tables": []},
                      {"file": 2, "doc_kind": "other", "why": "", "tables": []}],
            "pairs": [], "tasks": [], "notes": notes}


def test_run_ai_check_takes_the_agent_and_falls_back_to_first_notes(tmp_path) -> None:
    first = Script(_understand(["初看写的一条"]))
    agent = Script({"findings": [{"text": "核对员写的一条"}]})
    res = ar.run_ai_check(_boxes(tmp_path), rules_cfg={}, llm_cfg=LLM, chat_fn=first, agent_chat_fn=agent,
                          focus_text="核一下尺寸")
    msgs = [f.message for f in res.report.findings]
    assert "核对员写的一条" in msgs and "初看写的一条" not in msgs
    assert "核对要求：核一下尺寸" in agent.calls[0][0][1]["content"]

    first = Script(_understand(["初看写的一条"]))
    res = ar.run_ai_check(_boxes(tmp_path), rules_cfg={}, llm_cfg=LLM, chat_fn=first,
                          agent_chat_fn=Script(LlmError("连不上")))
    assert "初看写的一条" in [f.message for f in res.report.findings]

    first = Script(_understand(["初看写的一条"]))
    agent = Script({"findings": [{"text": "核对员写的一条"}]})
    res = ar.run_ai_check(_boxes(tmp_path), rules_cfg={"ai_review": {"agent": False}}, llm_cfg=LLM,
                          chat_fn=first, agent_chat_fn=agent)
    assert "初看写的一条" in [f.message for f in res.report.findings] and not agent.calls


def test_rules_and_first_look_are_handed_out_before_the_agent_runs(tmp_path) -> None:
    """2026-12-14 用户「可以先摆常规检查结果」：核对员开查之前先交一份——有规则与初看的结果、没有核对员的；
    规则名单里没有「AI 语义」（没查完，不许在报告里算成没报问题）。最后那份才有核对员那几条。"""
    first = Script(_understand(["初看写的一条"]))
    agent = Script({"findings": [{"text": "核对员写的一条"}]})
    early: list = []

    def handed(report) -> None:
        early.append(report)
        assert not agent.calls, "先交的那一份要在核对员开查之前"

    res = ar.run_ai_check(_boxes(tmp_path), rules_cfg={}, llm_cfg=LLM, chat_fn=first, agent_chat_fn=agent,
                          on_partial=handed)
    assert len(early) == 1
    msgs = [f.message for f in early[0].findings]
    assert "核对员写的一条" not in msgs and "初看写的一条" not in msgs
    assert ar.RULE_AI_SEMANTIC not in early[0].checked_rules
    assert set(early[0].checked_rules) <= set(res.report.checked_rules)
    assert ar.RULE_AI_SEMANTIC in res.report.checked_rules
    assert "核对员写的一条" in [f.message for f in res.report.findings]

    # 交出去那一下出了错不拦核对；核对员关着时不先交（后面没有要等几分钟的）
    def broken(_report) -> None:
        raise RuntimeError("界面那头坏了")

    res = ar.run_ai_check(_boxes(tmp_path), rules_cfg={}, llm_cfg=LLM, chat_fn=Script(_understand(["初看"])),
                          agent_chat_fn=Script({"findings": [{"text": "核对员写的一条"}]}), on_partial=broken)
    assert "核对员写的一条" in [f.message for f in res.report.findings]
    early.clear()
    ar.run_ai_check(_boxes(tmp_path), rules_cfg={"ai_review": {"agent": False}}, llm_cfg=LLM,
                    chat_fn=Script(_understand(["初看"])), on_partial=early.append)
    assert early == []


def test_run_boxes_hands_out_the_first_report_and_keeps_it_if_the_agent_breaks(tmp_path, monkeypatch) -> None:
    """run_boxes 把先交的那一份按核对要求筛过交出去；之后这一趟出了错，回的是那一份，不说「没成」。"""
    from bll.check import orchestrate
    from schemas.order import CheckReport

    a = tmp_path / "a.csv"
    b = tmp_path / "b.csv"
    for p in (a, b):
        p.write_text("编号,宽,高\nBL-1,100,200\n", encoding="utf-8-sig")
    early = CheckReport(findings=[CheckFinding(rule_id="r1", severity="warning", message="规则那一条")],
                        checked_rules=["r1"], passed=True, summary="")

    def fake(boxes, *, on_partial=None, **_kw):
        on_partial(early)
        raise RuntimeError("核对员那一步炸了")

    monkeypatch.setattr(ar, "run_ai_check", fake)
    got_early: list = []
    got = orchestrate.run_boxes([("核对框 1", [str(a)]), ("核对框 2", [str(b)])], use_ai=True,
                                partial=got_early.append)
    assert len(got_early) == 1 and got_early[0].report is not None
    assert got is got_early[0] and not got.error
    assert [f.message for f in got.report.findings] == ["规则那一条"]


def test_the_agent_settings_have_code_defaults_equal_to_the_template() -> None:
    import yaml

    tpl = yaml.safe_load((ROOT / "config" / "check_rules.example.yaml").read_text(encoding="utf-8"))["ai_review"]
    for key in ("agent", "agent_max_rounds", "agent_max_looks", "agent_max_seconds", "agent_thinking"):
        assert ar._DEFAULTS[key] == tpl[key], key
