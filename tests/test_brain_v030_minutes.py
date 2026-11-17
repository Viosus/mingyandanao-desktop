# -*- coding: utf-8 -*-
"""会话记录跟上手机 v0.30 纪要改版（2026-11-16，明之言对客演示准备：「电脑和手机互通，能看全部录音的纪要」）。

手机销售仓契约「v0.30 纪要改版」：纪要增 overview（摘要）/ qa（问答回顾）/ visitors（来访客户）；议题要点的发言人改成末尾括注；
「会后待办」那一节叫「待跟进」、带谁来办（todo payload.owner：me / plant / customer）；承诺单列「我方承诺」；
展示顺序 摘要 → 纪要 → 来访客户 → 问答回顾 → 待跟进 → 我方承诺 → 高亮时刻 → 关系线索 → 成交信号 → …。
电脑版（Qt）与网页版（meeting_view 的块）各摆一份，字从 `present` 一处出，三处说法一样。
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bll.brain import meeting_view as mv  # noqa: E402
from bll.brain import present as P  # noqa: E402
from bll.brain.models import MeetingDetail  # noqa: E402


def _api(**kw) -> dict:
    d = {"id": 31, "customer_id": None, "customer_name": None, "started_at": "2026-11-16 10:00:00",
         "mode": "realtime", "segment_kind": "in_person", "status": "analyzed", "share_state": "private",
         "conversation_kind": "business", "has_audio": True, "title": "中空玻璃报价", "tags": [],
         "speakers": [{"key": "0-0", "display": "王总", "role": "customer"},
                      {"key": "0-1", "display": "我", "role": "sales"}],
         "rec_mode": "meeting", "assistant_qa": [],
         "minutes": {
             "overview": "和王总谈了 6+12A+6 中空玻璃的报价，客户认可单价，下周送样。",
             "topics": [{"title": "报价", "detail": "单价 370 元/㎡", "outcome": "agreed",
                         "points": [{"text": "客户认可 370 元/㎡", "speaker": "0-0"},
                                    {"text": "含磨边", "speaker": None}]}],
             "decisions": [{"text": "下周一送样", "start_ms": 65000, "source": "promise"},
                           {"text": "回去把报价发我", "start_ms": 30000, "source": "todo"},
                           {"text": "价格可以接受", "start_ms": 20000, "source": "signal"}],
             "qa": [], "visitors": [], "warnings": []},
         "cards": [{"id": 7, "kind": "todo", "title": "发报价单", "body": "回去把报价发我", "resolved": False,
                    "payload": {"due_text": "明天", "owner": "me", "owner_text": "小李"}},
                   {"id": 8, "kind": "todo", "title": "确认交货地址", "body": "", "resolved": False,
                    "payload": {"owner": "customer"}}]}
    d.update(kw)
    return d


def _titles(blocks) -> list:
    return [b.get("title") for b in blocks if b.get("type") == "section"]


def _texts(blocks) -> str:
    out = []
    for b in blocks:
        for it in b.get("items") or []:
            out.append(str(it.get("text") or ""))
            out.extend(str(x) for x in it.get("details") or [])
    return "\n".join(out)


# ---------------------------------------------------------------- present

def test_present_reads_the_v030_minutes() -> None:
    m = MeetingDetail.from_api(_api())
    assert P.overview_text(m.minutes).startswith("和王总谈了")
    assert P.minutes_outline(m) == [("报价（已定）", "单价 370 元/㎡", ["客户认可 370 元/㎡（王总）", "含磨边"])]
    assert [(r.text, r.clock) for r in P.promise_rows(m.minutes)] == [("下周一送样", "01:05")], "只要承诺那一条"
    assert P.todo_owner_text({"owner": "me", "owner_text": "小李"}) == "我（小李）"
    assert P.todo_owner_text({"owner": "plant"}) == "厂里"
    assert P.todo_owner_text({"owner_text": "王总"}) == "王总", "老卡只有原话就照原话"
    assert P.todo_owner_text({"owner": "odd"}) == ""
    assert P.qa_shown(m) is False


def test_qa_and_visitors_show_only_when_they_apply() -> None:
    qa_mode = MeetingDetail.from_api(_api(rec_mode="qa", minutes={
        "overview": None, "topics": [], "decisions": [], "warnings": [],
        "qa": [{"q": "中空能做多大", "a": "最大 2440×5000", "asker": "0-0", "answerer": "0-1", "start_ms": 5000},
               {"q": "要不要充氩", "a": None, "asker": None, "answerer": None, "start_ms": None}],
        "visitors": [{"name": "张经理", "company": "某幕墙公司", "contact": None, "needs": "要超白夹胶",
                      "follow_up": "周五报价", "start_ms": 0}]}))
    assert P.qa_shown(qa_mode)
    assert P.qa_pairs(qa_mode) == [("[00:05] 问（王总）：中空能做多大", "答（我）：最大 2440×5000"),
                                   ("问：要不要充氩", "当场没答上")]
    assert P.visitor_lines(qa_mode.minutes) == ["[00:00] 张经理 · 某幕墙公司：要超白夹胶；下一步：周五报价"]
    asked = MeetingDetail.from_api(_api(assistant_qa=[{"source": "voice_command", "q": "露点要求多少",
                                                       "a": "国标要求低于 -40℃", "start_ms": 12000},
                                                      {"source": "voice_wake", "q": "明天几点见", "a": None}]))
    assert P.qa_shown(asked), "普通模式里问过明言也摆问答回顾"
    assert P.qa_pairs(asked) == [("[00:12] 问明言：露点要求多少", "明言：国标要求低于 -40℃"),
                                 ("问明言：明天几点见", "还没执行")]


# ---------------------------------------------------------------- 网页版（meeting_view 的块）

def test_meeting_view_review_tab_follows_the_v030_order() -> None:
    m = MeetingDetail.from_api(_api())
    blocks = mv.detail(m)["content"]["review"]
    titles = _titles(blocks)
    want = ["摘要", "纪要", "待跟进", "我方承诺"]
    assert [t for t in titles if t in want] == want
    pos = {b.get("title") if b.get("type") == "section" else b.get("key") or b.get("type"): i
           for i, b in enumerate(blocks)}
    assert pos["我方承诺"] < pos["order"], "我方承诺在订单核对之前"
    text = _texts(blocks)
    assert "· 客户认可 370 元/㎡（王总）" in text and "报价（已定）" in text
    assert "谁来办：我（小李）" in text and "谁来办：客户" in text
    assert "「下周一送样」" in text
    assert "定下的事" not in text and "会后待办" not in titles
    assert "问答回顾" not in titles and "来访客户" not in titles


def test_meeting_view_old_minutes_without_v030_keys_still_render() -> None:
    old = _api(speakers=[], rec_mode=None, minutes={"topics": [{"title": "报价", "detail": "370"}],
                                                    "decisions": [], "warnings": []})
    old.pop("assistant_qa")
    blocks = mv.detail(MeetingDetail.from_api(old))["content"]["review"]
    titles = _titles(blocks)
    assert "摘要" not in titles and titles[0] == "纪要"
    assert "报价" in _texts(blocks)


def test_meeting_view_qa_block_and_empty_qa() -> None:
    m = MeetingDetail.from_api(_api(rec_mode="qa", minutes={"overview": None, "topics": [], "decisions": [],
                                                            "qa": [], "visitors": [], "warnings": []}))
    blocks = mv.detail(m)["content"]["review"]
    assert "问答回顾" in _titles(blocks)
    assert P.QA_EMPTY in _texts(blocks)


# ---------------------------------------------------------------- 电脑版（Qt）

def test_qt_detail_renders_the_same_sections() -> None:
    from PySide6.QtWidgets import QApplication

    from tests import probes_brain as pb
    from ui.widgets.brain.visit_detail import VisitDetail

    app = QApplication.instance() or QApplication([])
    d = VisitDetail()
    try:
        d.set_meeting(MeetingDetail.from_api(_api(assistant_qa=[{"q": "露点要求多少", "a": "低于 -40℃"}])))
        titles = d.section_titles()
        want = ["摘要", "纪要", "问答回顾", "待跟进", "我方承诺"]
        assert [t for t in titles if t in want] == want
        joined = "\n".join(pb.visible_texts(d))
        for piece in ("和王总谈了", "· 客户认可 370 元/㎡（王总）", "谁来办：我（小李）", "「下周一送样」",
                      "问明言：露点要求多少", "明言：低于 -40℃"):
            assert piece in joined, piece
        assert "定下的事" not in joined
    finally:
        d.deleteLater()
        app.processEvents()


# ---------------------------------------------------------------- 客户端：对客纪要与汇报 PPT

def _brain_client(handler):
    import httpx

    from bll.brain.client import BrainClient
    from bll.brain.settings import settings_from

    return BrainClient("http://106.15.230.133/sales-mzy", "a" * 48, settings_from({}), username="张三",
                       transport=httpx.MockTransport(handler))


def test_client_minutes_text_and_its_409_said_as_is() -> None:
    import httpx
    import pytest

    from bll.brain.errors import BrainError

    def ok(req):
        assert req.url.path == "/sales-mzy/api/meetings/31/client_minutes.md"
        return httpx.Response(200, text="# 沟通纪要\n\n## 本次沟通\n\n谈了报价。",
                              headers={"content-type": "text/markdown; charset=utf-8"})

    assert "本次沟通" in _brain_client(ok).client_minutes_text(31)

    def not_yet(req):
        return httpx.Response(409, json={"detail": "这条记录还没有对客纪要，先点『重新整理』"})

    with pytest.raises(BrainError) as e:
        _brain_client(not_yet).client_minutes_text(31)
    assert "还没有对客纪要" in str(e.value)


def test_download_ppt_generates_first_when_there_is_none() -> None:
    import httpx

    seen = []

    def handler(req):
        seen.append((req.method, req.url.path))
        if req.url.path.endswith("/ppt") and req.method == "GET":
            return httpx.Response(200, json={"plan": None, "generated_at": None})
        if req.url.path.endswith("/ppt") and req.method == "POST":
            return httpx.Response(200, json={"plan": {"slides": []}, "generated_at": "2026-11-16 12:00:00"})
        if req.url.path.endswith("/minutes.pptx"):
            return httpx.Response(200, content=b"PK\x03\x04pptx-bytes",
                                  headers={"content-type": "application/vnd.openxmlformats-officedocument."
                                                           "presentationml.presentation"})
        return httpx.Response(404, json={"detail": "没有"})

    p = _brain_client(handler).download_ppt(31)
    assert p.name == "31_汇报.pptx" and p.read_bytes().startswith(b"PK")
    assert seen == [("GET", "/sales-mzy/api/meetings/31/ppt"), ("POST", "/sales-mzy/api/meetings/31/ppt"),
                    ("GET", "/sales-mzy/api/meetings/31/minutes.pptx")]
    seen.clear()

    def generated(req):
        seen.append((req.method, req.url.path))
        if req.url.path.endswith("/ppt"):
            return httpx.Response(200, json={"plan": {"slides": [{"kind": "cover"}]}, "generated_at": "x"})
        return handler(req)

    _brain_client(generated).download_ppt(31)
    assert ("POST", "/sales-mzy/api/meetings/31/ppt") not in seen, "生成过的不再花一次模型调用"


def test_qt_detail_has_the_client_minutes_and_ppt_buttons() -> None:
    from PySide6.QtWidgets import QApplication

    from ui.widgets.brain.visit_detail import VisitDetail

    app = QApplication.instance() or QApplication([])
    d = VisitDetail()
    try:
        hits = []
        d.copy_client_minutes_requested.connect(lambda: hits.append("client"))
        d.ppt_requested.connect(lambda: hits.append("ppt"))
        d.set_meeting(MeetingDetail.from_api(_api()))
        assert not d._btn_client.isHidden() and d._btn_client.isEnabled()  # noqa: SLF001
        assert not d._btn_ppt.isHidden() and d._btn_ppt.isEnabled()  # noqa: SLF001
        d._btn_client.click()  # noqa: SLF001
        d._btn_ppt.click()  # noqa: SLF001
        assert hits == ["client", "ppt"]
        d.set_meeting(MeetingDetail.from_api(_api(mode="note")))
        assert d._btn_client.isHidden() and d._btn_ppt.isHidden(), "笔记没有对客纪要与 PPT"  # noqa: SLF001
        d.set_meeting(MeetingDetail.from_api(_api(status="transcribing")))
        assert not d._btn_ppt.isEnabled()  # noqa: SLF001
    finally:
        d.deleteLater()
        app.processEvents()
