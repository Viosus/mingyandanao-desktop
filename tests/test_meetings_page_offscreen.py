# -*- coding: utf-8 -*-
"""「会话记录」页（activity/meetings_activity.py）离屏测：假 client，一次都不连服务器（2026-09-25 P8a）。

照 spec §12 `test_visits_page_offscreen` 那一行逐项写（去掉这一版不做的上传、团队共享两组），
外加三条：断网时说原因不说「还没有」、`team` / `focus: upload` 回实话、空列表上的「···」菜单不抛。
"""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QPushButton  # noqa: E402

from activity import brain_tasks  # noqa: E402
from activity.meetings_activity import (  # noqa: E402
    EMPTY_TEXT,
    FINISH_DONE,
    MeetingsActivity,
    TEAM_NOT_READY,
    UPLOAD_NOT_READY,
)
from bll.brain import present  # noqa: E402
from bll.brain.errors import EXPIRED_MSG, TIMEOUT_MSG, BrainError  # noqa: E402
from bll.brain.models import (  # noqa: E402
    Attachment,
    Card,
    Customer,
    CustomerPage,
    MeetingDetail,
    MeetingPage,
    Segment,
)
from ui.widgets.brain.choice_dialog import ChoiceDialog  # noqa: E402
from ui.widgets.brain.customer_pick_dialog import CustomerPickDialog  # noqa: E402
from ui.widgets.brain.visit_info_dialog import VisitInfoDialog  # noqa: E402

_app = QApplication.instance() or QApplication([])

#: 槽里抛过异常就判红（conftest 的 no_slot_errors：Qt 会把槽里的异常吞掉、用例照样绿，
#: 2026-09-25 第二轮核验在客户页逮到过一次 NameError 这样漏过去）
pytestmark = pytest.mark.usefixtures("no_slot_errors")


@pytest.fixture(autouse=True)
def _settle_threads():
    yield
    brain_tasks.wait_all(3000)
    _app.processEvents()


@pytest.fixture
def session(monkeypatch):
    """本机会话：`state["v"] = (令牌, 账号名, 为什么没有)`，改它就是「换账号 / 身份失效 / 重新登录」。"""
    state = {"v": ("tok-A", "sales01", "")}
    import bll.brain.session as session_mod

    monkeypatch.setattr(session_mod, "current_session", lambda: state["v"])
    return state


# ── 契约形状的假数据 ──────────────────────────────────────────────────────

def _base(mid: int, **kw: Any) -> Dict[str, Any]:
    d = {"id": mid, "customer_id": 1, "customer_name": "山东冠鲁", "contact_id": 5,
         "contact_name": "王总", "started_at": "2026-09-23 10:36:12",
         "ended_at": "2026-09-23 10:44:28", "mode": "realtime", "segment_kind": "in_person",
         "parent_meeting_id": None, "status": "analyzed", "share_state": "private",
         "visit_purpose": "报价跟进", "conversation_kind": "business", "has_audio": True,
         "audio_sha256": "ab" * 32, "fail_reason": None, "title": None, "tags": []}
    d.update(kw)
    return d


SUMMARIES = [
    _base(11, title="幕墙玻璃报价与交期", tags=["超白钢化", "交期"], share_state="shared"),
    _base(12, parent_meeting_id=11, segment_kind="phone", mode="imported",
          started_at="2026-09-23 10:40:00", ended_at="2026-09-23 10:41:00", title="电话追问交期"),
    _base(13, status="transcribing", started_at="2026-09-20 09:00:00", ended_at="2026-09-20 09:20:00",
          customer_id=None, customer_name=None, contact_id=None, contact_name=None),
    _base(15, mode="note", title="客户想要三层中空", started_at="2026-09-22 15:00:00",
          ended_at=None, has_audio=False, audio_sha256=None),
    _base(14, status="failed", fail_reason="音频太短，没法转写", started_at="2026-08-30 14:00:00",
          ended_at="2026-08-30 14:00:40"),
    _base(16, status="stopped", started_at="2025-12-01 08:00:00", ended_at="2025-12-01 08:30:00",
          title="年底回访"),
    _base(17, status="recording", share_state="local", started_at="2025-12-01 07:00:00",
          ended_at=None, has_audio=False),
    _base(18, parent_meeting_id=99, segment_kind="phone", started_at="2025-11-20 07:00:00"),
]

DETAIL_11 = _base(
    11, title="幕墙玻璃报价与交期", tags=["超白钢化", "交期"], share_state="shared",
    conversation_kind={"kind": "business", "inferred": True},
    facts={"customer_name": "山东冠鲁", "project_name": "冠鲁 A 地块",
           "items": [{"spec_text_raw": "6+12A+6 超白钢化中空", "width_mm": 1200, "height_mm": 2400,
                      "qty": 12, "process_note": "磨边"}],
           "quoted": [{"unit_price_yuan_per_m2": 370}], "deposit_yuan": 19000,
           "delivery_date": "9月底"},
    debrief={"confirmed": {"ok": True, "missing": [], "content": "✅ **重点**：客户确认用超白"},
             "unconfirmed": {"ok": False, "missing": ["交货地址"], "content": ""}},
    minutes={"topics": [{"title": "## 报价", "detail": "370 元/㎡ **含税**"}],
             "decisions": [{"text": "9 月底交货", "start_ms": 192000, "source": "promise"}],
             "warnings": []},
    summary={"topics": [], "relationship_cues": ["老王的儿子今年高考"], "warnings": []},
    highlights=[{"kind": "concern", "text": "交期能不能提前", "start_ms": 60000, "is_verbatim": True},
                {"kind": "interest", "text": "超白的通透度", "is_verbatim": False}],
    deal_signals=[{"label": "价格", "evidence": "370 可以接受", "start_ms": 120000}],
    cards=[{"id": 501, "meeting_id": 11, "kind": "todo", "title": "发报价单", "body": "回去把报价发我",
            "resolved": False, "payload": {"due_text": "明天"}},
           {"id": 502, "meeting_id": 11, "kind": "missing_info", "title": "交货地址没说"},
           {"id": 503, "meeting_id": 11, "kind": "risk", "title": "账期没谈"},
           {"id": 504, "meeting_id": 11, "kind": "objection", "title": "嫌贵", "body": "说比别家贵"}],
    speaker_roles={"labels": {"0": "sales", "1": "customer"}},
    chapters={"items": [{"title": "寒暄", "start_ms": 0, "end_ms": 60000, "summary": "聊了近况"}],
              "warnings": []},
    call_breaks=[{"id": 1, "kind": "phone", "start_ms": 90000, "end_ms": 150000,
                  "child_meeting_id": 12}],
    order_context_skipped=False,
)

SEGMENTS = [{"id": 1, "seq": 1, "start_ms": 1000, "end_ms": 4000, "text": "王总您好", "speaker": "0"},
            {"id": 2, "seq": 2, "start_ms": 5000, "end_ms": 9000, "text": "交期能不能提前", "speaker": "1"},
            {"id": 3, "seq": 3, "start_ms": 160000, "end_ms": 170000, "text": "刚才接了个电话",
             "speaker": "0"}]


class FakeClient:
    """假 client：记下每一次调用，按场次回契约形状的数据。线程里调，只读写普通字段。

    `delay[方法名]` 让那个方法在**拍下服务器此刻的样子之后**再睡一会儿（造「读取在路上、写已经落了」
    的乱序）；`started[方法名]` 是个 Event，请求到了服务器就置上；`patch_delay[字段]` 让改那个字段的
    PATCH 回应在路上慢（造两次写的回应乱序到货）。写（改、共享、删、生成复盘）会同步改概要那一份，
    列表重取时看得到——跟真服务器一样。
    """

    def __init__(self) -> None:
        self.calls: List[tuple] = []
        self.summaries = [dict(x) for x in SUMMARIES]
        self.total = 20
        self.details: Dict[int, Any] = {11: DETAIL_11}
        self.list_error: Any = None
        self.delete_error: Any = None
        self.card_error: Any = None
        self.detail_queue: Dict[int, List[dict]] = {}
        self.audio_dir: Path = Path(".")
        self.delay: Dict[str, float] = {}
        self.started: Dict[str, threading.Event] = {}
        self.patch_delay: Dict[str, float] = {}
        #: True：删了之后列表里照样回这一场（服务器那边还没收拾干净）
        self.keep_after_delete = False
        #: 取详情一律回这个错（造「写完那次详情重取也没成」）
        self.detail_error: Any = None
        #: 列表按 offset 额外慢多少秒（造「整页读取还在路上、加载更多那一页先回来」）
        self.slow_offsets: Dict[int, float] = {}

    def close(self) -> None:
        pass

    def _hit(self, name: str, extra: float = 0.0) -> None:
        ev = self.started.get(name)
        if ev is not None:
            ev.set()
        wait = float(self.delay.get(name, 0.0)) + float(extra)
        if wait > 0:
            time.sleep(wait)

    def _touch_summary(self, mid: int, fields: Dict[str, Any]) -> None:
        for s in self.summaries:
            if s["id"] == mid:
                s.update({k: v for k, v in fields.items() if k in s})

    def list_meetings(self, customer_id=None, limit=None, offset=0):
        self.calls.append(("list_meetings", customer_id, limit, offset))
        if self.list_error is not None:
            raise self.list_error
        # 跟真服务器一样校验（`routers/meetings.py`：limit 1～500，超了回 400）
        if limit is not None and not 1 <= int(limit) <= 500:
            raise BrainError("invalid", "limit 须为 1 到 500 之间的整数", status=400)
        rows = [dict(x) for x in self.summaries
                if customer_id is None or x.get("customer_id") == customer_id]
        page = rows[offset:offset + (limit or 50)]
        total = self.total
        self._hit("list_meetings", self.slow_offsets.get(int(offset), 0.0))
        return MeetingPage.from_api({"items": page, "total": total})

    def get_meeting(self, mid):
        self.calls.append(("get_meeting", mid))
        if self.detail_error is not None:
            raise self.detail_error
        queue = self.detail_queue.get(mid)
        if queue:
            return MeetingDetail.from_api(queue.pop(0) if len(queue) > 1 else queue[0])
        snap = None
        if mid in self.details:
            snap = dict(self.details[mid])
        else:
            for s in self.summaries:
                if s["id"] == mid:
                    snap = dict(s)
        if snap is None:
            raise BrainError("not_found", "记录不存在")
        self._hit("get_meeting")
        return MeetingDetail.from_api(snap)

    def get_transcript(self, mid):
        self.calls.append(("get_transcript", mid))
        return [Segment.from_api(x) for x in SEGMENTS]

    def minutes_text(self, mid):
        self.calls.append(("minutes_text", mid))
        self._hit("minutes_text")
        return "## 纪要\n- **重点**：交期 9 月底 ✅\n- [ ] 发报价\n- [x] 量尺寸"

    def patch_meeting(self, mid, **kw):
        self.calls.append(("patch_meeting", mid, kw))
        d = dict(self.details.get(mid) or next(s for s in self.summaries if s["id"] == mid))
        d.update(kw)
        if "customer_id" in kw:
            d["customer_name"] = {2: "金昌达"}.get(kw["customer_id"])
        if "contact_id" in kw:
            d["contact_name"] = {5: "王总", 6: "李工"}.get(kw["contact_id"])
        self.details[mid] = d
        self._touch_summary(mid, d)
        snap = dict(d)                                  # 回应是写落下那一刻的样子
        self._hit("patch_meeting", max([self.patch_delay.get(k, 0.0) for k in kw] or [0.0]))
        return MeetingDetail.from_api(snap)

    def set_share(self, mid, shared):
        self.calls.append(("set_share", mid, shared))
        d = dict(self.details.get(mid) or next(s for s in self.summaries if s["id"] == mid))
        d["share_state"] = "shared" if shared else "private"
        self.details[mid] = d
        self._touch_summary(mid, d)
        return MeetingDetail.from_api(d)

    def delete_meeting(self, mid):
        self.calls.append(("delete_meeting", mid))
        self._hit("delete_meeting")
        if self.delete_error is not None:
            raise self.delete_error
        if not self.keep_after_delete:
            before = len(self.summaries)
            self.summaries = [s for s in self.summaries if s["id"] != mid]
            self.details.pop(mid, None)
            if len(self.summaries) < before:
                self.total -= 1

    def finish_meeting(self, mid):
        self.calls.append(("finish_meeting", mid))
        self._touch_summary(mid, {"status": "transcribing"})
        return "transcribing"

    def set_card(self, mid, card_id, *, resolved=None, acknowledged=None):
        self.calls.append(("set_card", mid, card_id, resolved))
        if self.card_error is not None:
            raise self.card_error
        return Card.from_api({"id": card_id, "meeting_id": mid, "kind": "todo", "title": "发报价单",
                              "resolved": bool(resolved)})

    def list_attachments(self, owner_kind, owner_id):
        self.calls.append(("list_attachments", owner_kind, owner_id))
        return [Attachment.from_api({"id": 71, "owner_kind": owner_kind, "owner_id": owner_id,
                                     "filename": "料单.xlsx", "kind": "excel", "doc_kind": "料单",
                                     "size_bytes": 20480, "extract_status": "done",
                                     "text_chars": 1234, "note": "客户微信发的"})]

    def download_audio(self, mid, username="", *, audio_sha256=None, cancel=None, progress=None):
        self.calls.append(("download_audio", mid, audio_sha256))
        if progress is not None:
            progress("正在下载录音（0.1 MB）")
        p = self.audio_dir / f"{mid}_ab.m4a"
        p.write_bytes(b"fake-audio")
        return p

    def download_attachment(self, aid, username="", filename="", *, attachment=None, cancel=None,
                            progress=None, **_kw):
        self.calls.append(("download_attachment", aid, filename))
        self._hit("download_attachment")
        self.last_attachment = attachment
        p = self.audio_dir / f"{aid}_{filename}"
        p.write_bytes(b"fake")
        return p

    def get_customer(self, cid):
        self.calls.append(("get_customer", cid))
        return Customer.from_api({"id": cid, "name": "山东冠鲁", "contacts": [
            {"id": 5, "name": "王总", "role": "总经理", "phone": "13800138000", "is_primary": True},
            {"id": 6, "name": "李工", "role": "技术负责人"}]})

    def list_customers(self, q="", limit=None, offset=0):
        self.calls.append(("list_customers", q))
        return CustomerPage.from_api({"items": [{"id": 2, "name": "金昌达"}], "total": 1})

    def names(self) -> List[str]:
        return [c[0] for c in self.calls]


def _page(fake: FakeClient = None, *, tmp_path: Path = None) -> tuple:
    fake = fake or FakeClient()
    if tmp_path is not None:
        fake.audio_dir = tmp_path
    page = MeetingsActivity()
    page.client_factory = lambda: fake
    page._exec_dialogs = False            # noqa: SLF001
    page._confirm_dialogs = False         # noqa: SLF001
    page.resize(1100, 900)
    return page, fake


def _loaded(fake: FakeClient = None, **kw) -> tuple:
    page, fake = _page(fake, **kw)
    page.on_enter()
    assert page.wait_idle(5000)
    return page, fake


def _spin(cond, timeout_s: float = 5.0) -> bool:
    end = time.time() + timeout_s
    while time.time() < end:
        _app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return cond()


def _open(page, mid: int, tab: str = ""):
    page.open_meeting(mid, tab)
    assert page.wait_idle(5000)
    return page.detail_widget()


def _navigations(page) -> list:
    got: list = []
    page.navigate.connect(lambda key, params: got.append((key, params)))
    return got


# ── 这一版要说实话的三条 ──────────────────────────────────────────────────

def test_blocked_network_shows_the_reason_not_an_empty_list() -> None:
    """conftest 把网断了（「测试不联网」）：页面建起来 on_enter，说的是断网原因，不是「还没有」。"""
    page = MeetingsActivity()
    page.on_enter()
    assert page.wait_idle(5000)
    msg = page.list_state().message()
    assert "测试不联网" in msg
    assert "还没有" not in msg
    assert page.list_widget().cards() == []
    assert page.count_text() == ""                 # 列不出就不写数


def test_team_and_upload_params_tell_the_truth() -> None:
    page, fake = _page()
    said = page.apply_params({"team": True})
    assert said.startswith(TEAM_NOT_READY.rstrip("。"))
    said = page.apply_params({"focus": "upload"})
    assert "上传录音这一版还没做" in said and "手机上录和传" in said
    assert UPLOAD_NOT_READY.startswith("上传录音这一版还没做")
    # 标题行上没有「上传录音」，也没有「我的 / 团队共享」
    texts = [b.text() for b in page.findChildren(QPushButton)]
    assert "上传录音" not in texts and "团队共享" not in texts


def test_card_menu_on_an_empty_list_does_not_raise() -> None:
    page, fake = _page()
    menu = page.show_card_menu()
    acts = [a for a in menu.actions() if not a.isSeparator()]
    assert [a.text() for a in acts] == ["查看", "关联客户…", "复制纪要", "删除这场录音"]
    assert all(not a.isEnabled() for a in acts)
    assert all(a.toolTip() for a in acts)           # 置灰也说为什么
    page.show_card_menu(12345)                      # 不认识的编号同样不抛


def test_meeting_id_param_is_honest_when_offline() -> None:
    page = MeetingsActivity()
    page._exec_dialogs = False                      # noqa: SLF001
    said = page.apply_params({"meeting_id": 7})
    assert said.startswith("打不开记录 #7：测试不联网")
    assert page.wait_idle(5000)
    assert "测试不联网" in page.detail_state().message()


# ── 列表 ──────────────────────────────────────────────────────────────────

def test_list_cards_month_headers_nesting_and_orphans() -> None:
    page, fake = _loaded()
    lst = page.list_widget()
    months = lst.month_headers()
    expected = []
    for s in SUMMARIES:
        if s.get("parent_meeting_id") in (None, 99):
            mk = present.month_key(s["started_at"])
            if mk not in expected:
                expected.append(mk)
    assert months == expected
    order = [(c.mid(), c.depth()) for c in lst.cards()]
    assert order.index((12, 1)) == order.index((11, 0)) + 1          # 电话子记录挂在现场那场下
    orphan = lst.card_for(18)
    assert orphan.depth() == 0 and "电话录音（挂在记录 #99 之下）" in orphan.meta_text()
    assert page.count_text() == "20"


def test_card_shows_topic_title_status_and_bar() -> None:
    page, fake = _loaded()
    lst = page.list_widget()
    c11 = lst.card_for(11)
    assert c11.title_text() == "幕墙玻璃报价与交期"
    assert "山东冠鲁" in c11.sub_text() and "2026-09-23 10:36" in c11.sub_text()
    assert c11.status_text() == "已复盘"
    assert c11.bar_text() == "录音时长：约 8 分 16 秒"
    assert c11.topic_texts() == ["超白钢化", "交期"]
    assert "报价跟进" in c11.tag_texts() and "生意洽谈" in c11.tag_texts()
    assert c11.when_text() == "9月23日 10:36 录音"
    # 没主题的用客户名，没关联客户的写「未关联客户」
    assert lst.card_for(13).title_text() == "未关联客户"
    assert present.transcribing_note({"status": "transcribing"}) == lst.card_for(13).note_text()
    assert lst.card_for(14).note_text() == "音频太短，没法转写"
    # 笔记：状态说法换一套，有「笔记」标签，没有播放条
    note = lst.card_for(15)
    assert note.status_text() == "已整理" and "笔记" in note.tag_texts()
    assert note.play_button() is None and note.when_text().endswith("记下")
    # 只存手机：播放条说录音在哪，播放键置灰且说为什么
    local = lst.card_for(17)
    assert local.status_text() == "只存手机，未上传"
    assert local.bar_text() == "录音还在手机上，没传到云端"
    assert not local.play_button().isEnabled() and "还没上传" in local.play_button().toolTip()
    # 纪要 / 转写两颗键：没复盘完置灰并说为什么
    c13 = lst.card_for(13)
    assert not c13.minutes_button().isEnabled() and c13.minutes_button().toolTip()
    assert not c13.transcript_button().isEnabled() and c13.transcript_button().toolTip()


def test_status_filter_and_client_search_with_hint() -> None:
    page, fake = _loaded()
    lst = page.list_widget()
    page.status_chips().click("transcribing")
    assert [c.mid() for c in lst.cards()] == [13]
    page.status_chips().click("")
    page.search_box().setText("冠鲁")
    shown = {c.mid() for c in lst.cards()}
    assert 11 in shown and 13 not in shown
    assert page.search_hint().startswith("只在已加载的 8 场里搜")      # 服务器上一共 20 场
    page.search_box().setText("根本没有这个词")
    assert lst.cards() == []
    assert page.list_state().message() == "没有符合筛选条件的记录，换个关键词或状态看看。"
    assert len(fake.calls) == 1                                    # 筛选是本地的，不打服务器


def _small_pages(monkeypatch, n: int = 3) -> None:
    """一页 n 场（缺省 50 场，造「加载更多」要几十场假数据；页大小是配置项，这里直接换掉那份配置）。"""
    from activity import meetings_activity
    from bll.brain.settings import settings_from

    monkeypatch.setattr(meetings_activity, "_settings",
                        lambda: settings_from({"meetings": {"page_size": n}}))


def _six_meetings() -> FakeClient:
    """6 场，服务器按 id 倒序排（6, 5, 4, 3, 2, 1）；都复盘完了，不起轮询。"""
    fake = FakeClient()
    fake.summaries = [_base(i, started_at=f"2026-09-{10 + i:02d} 09:00:00", title=f"第 {i} 场")
                      for i in range(6, 0, -1)]
    fake.total = 6
    return fake


def _ids(page) -> list:
    return [m.id for m in page.items()]


def test_load_more_appends_the_next_page(monkeypatch) -> None:
    fake = FakeClient()
    fake.summaries = fake.summaries + [_base(100 + i, started_at="2025-10-01 08:00:00")
                                       for i in range(3)]
    fake.total = 11
    page, fake = _loaded(fake)
    # 第一页取了 50 场上限、全部 11 场都回来了——没有更多
    assert page.list_widget().more_button().isHidden()
    # 一页 3 场：先列出前 3 场，「加载更多」接着取第 4 场起，服务器上没变就直接拼上
    _small_pages(monkeypatch)
    page2, fake2 = _loaded(_six_meetings())
    assert _ids(page2) == [6, 5, 4]
    more = page2.list_widget().more_button()
    assert not more.isHidden() and more.text() == "加载更多（共 6 场）"
    more.click()
    assert page2.wait_idle(5000)
    assert fake2.calls[-1] == ("list_meetings", None, 3, 3)
    assert fake2.names().count("list_meetings") == 2              # 接得上：不整段重取
    assert _ids(page2) == [6, 5, 4, 3, 2, 1]
    assert page2.list_widget().more_button().isHidden()


def test_empty_list_says_empty_only_after_a_real_answer() -> None:
    fake = FakeClient()
    fake.summaries = []
    fake.total = 0
    page, fake = _loaded(fake)
    assert page.list_state().message() == EMPTY_TEXT


def test_offline_error_is_never_worded_as_empty() -> None:
    fake = FakeClient()
    fake.list_error = BrainError("offline", "连不上明言大脑服务器（106.15.230.133），请检查网络后重试。")
    page, fake = _loaded(fake)
    msg = page.list_state().message()
    assert msg.startswith("会话记录没取回来：连不上") and "还没有" not in msg
    assert page.list_state().action_text() == "重试"


def test_login_error_offers_the_way_to_settings() -> None:
    fake = FakeClient()
    fake.list_error = BrainError("expired", "明言大脑那边说登录已经过期了。")
    page, fake = _loaded(fake)
    got = _navigations(page)
    assert page.list_state().action_text() == "去设置登录"
    page.list_state().trigger_action()
    assert got == [("settings", {"focus": "account"})]


def test_customer_filter_param_filters_on_the_server() -> None:
    page, fake = _page()
    said = page.apply_params({"customer_id": 1, "customer_name": "山东冠鲁"})
    assert "山东冠鲁" in said
    assert page.wait_idle(5000)
    assert ("list_meetings", 1) == fake.calls[-1][:2]
    assert page.customer_filter() == (1, "山东冠鲁")
    page.clear_customer_filter()
    assert page.wait_idle(5000)
    assert fake.calls[-1][:2] == ("list_meetings", None)


def test_keyword_and_meeting_params() -> None:
    page, fake = _loaded()
    said = page.apply_params({"keyword": "冠鲁"})
    assert "冠鲁" in said and page.search_box().text() == "冠鲁"
    said = page.apply_params({"meeting_id": 11, "tab": "outline"})
    assert said == "正在打开记录 #11……"
    assert page.wait_idle(5000)
    assert page.current_view() == "detail" and page.detail_widget().current_tab() == "outline"


# ── 详情 ──────────────────────────────────────────────────────────────────

def test_detail_renders_every_block_from_a_contract_shaped_fixture() -> None:
    from tests.test_plain_text_ui import _offenders

    page, fake = _loaded()
    d = _open(page, 11)
    assert d.tab_labels() == ["复盘", "纲要与转写", "补充资料"] and d.current_tab() == "review"
    titles = d.section_titles()
    for t in ("纪要", "关系线索", "高亮时刻", "成交信号", "会后待办", "订单信息核对", "复盘点评",
              "过程提醒"):
        assert t in titles, t
    texts = d.visible_texts()
    joined = "\n".join(texts)
    for piece in ("幕墙玻璃报价与交期", "记录 #11", "录音 2026-09-23 10:36", "联系人 王总",
                  "报价跟进", "生意洽谈（AI 判定）", "本场信息",
                  "录音中有 1 通来电或语音通话", "定下的事（原话，可回听）", "「9 月底交货」",
                  "03:12", "「老王的儿子今年高考」", "「交期能不能提前」", "AI 整理，未对上原话，请回听核实",
                  "「370 可以接受」", "发报价单", "原话：「回去把报价发我」", "时间要求：明天",
                  "玻璃明细", "明细 1 · 6+12A+6 超白钢化中空", "1200 × 2400 mm · 12 片 · 加工：磨边",
                  "370 元/㎡", "19000 元", "录单前检查", "【缺漏】交货地址没说", "【风险】账期没谈",
                  "资料不全：交货地址", "（本节暂无内容）", "【异议】嫌贵", "客户确认用超白"):
        assert piece in joined, piece
    assert "未提供" in texts                             # 没谈到的写「未提供」
    assert "重新生成复盘" not in joined                   # 这一版没有这颗键，不许指向它
    assert not _offenders([("详情", t) for t in texts]), _offenders([("详情", t) for t in texts])
    # 过程提醒里不再重复录单前检查列过的缺漏 / 风险
    alerts_idx = texts.index("过程提醒")
    assert "【缺漏】交货地址没说" not in texts[alerts_idx:]


def test_transcript_is_fetched_only_when_its_tab_is_first_opened() -> None:
    page, fake = _loaded()
    d = _open(page, 11)
    assert "get_transcript" not in fake.names()
    assert d.set_tab("outline")
    assert _spin(lambda: d.transcript_state() == "ok")
    page.wait_idle(3000)
    assert fake.names().count("get_transcript") == 1
    joined = "\n".join(d.visible_texts())
    assert present.SPEAKER_INFERRED_NOTE in joined
    assert "销售（AI 推断）" in joined and "客户（AI 推断）" in joined
    assert "第 01:30 起有一通电话（约 1 分钟），现场录音中断" in joined
    assert "本场章节" in joined and "00:00–01:00　寒暄" in joined
    d.set_tab("review")
    d.set_tab("outline")
    page.wait_idle(2000)
    assert fake.names().count("get_transcript") == 1                # 不重取


def test_tab_and_scroll_are_kept_on_refresh() -> None:
    page, fake = _loaded()
    page.resize(900, 500)
    page.show()
    d = _open(page, 11)
    # 复盘页签很长：滚到中间，刷新（轮询就是走这条）之后还停在那儿
    assert _spin(lambda: d.scroll_area().verticalScrollBar().maximum() > 300, 3.0)
    d.set_scroll_value(300)
    page.refresh()
    assert page.wait_idle(5000)
    _spin(lambda: False, 0.2)
    assert d.current_tab() == "review" and d.scroll_value() == 300
    # 换到纲要与转写：刷新之后页签不跳回复盘，转写也不重取
    d.set_tab("outline")
    assert _spin(lambda: d.transcript_state() == "ok")
    page.wait_idle(3000)
    page.refresh()
    assert page.wait_idle(5000)
    assert d.current_tab() == "outline"
    assert fake.names().count("get_meeting") == 3 and fake.names().count("get_transcript") == 1
    page.hide()


def test_poll_starts_when_something_transcribes_and_stops_on_leave() -> None:
    page, fake = _page()
    page.show()
    page.on_enter()
    assert page.wait_idle(5000)
    assert page.poll_active()                           # 13 在转写中
    page.on_leave()
    assert not page.poll_active()
    page.on_enter()
    assert page.wait_idle(5000)
    assert page.poll_active()
    page.hide()
    assert not page.poll_active()


def test_poll_updates_a_transcribing_detail_in_place() -> None:
    fake = FakeClient()
    working = _base(13, status="transcribing", customer_id=None, customer_name=None)
    done = dict(DETAIL_11, id=13, title="转完了", share_state="private")
    fake.detail_queue[13] = [working, done]
    page, fake = _loaded(fake)
    page.show()
    d = _open(page, 13)
    assert d.status_text() == "转写中" and d.tab_keys() == ()
    assert present.TRANSCRIBING_NOTE in d.visible_texts()
    page._poll_tick()                                   # noqa: SLF001 - 等不了 8 秒，直接敲一下
    assert page.wait_idle(5000)
    assert d.status_text() == "已复盘" and d.tab_keys() == ("review", "outline", "attachments")
    page.hide()


def test_delete_409_shows_the_server_text_verbatim() -> None:
    fake = FakeClient()
    fake.delete_error = BrainError("conflict", "这场已经共享给运营了，先撤回共享再删", status=409)
    page, fake = _loaded(fake)
    _open(page, 11)
    page.delete(11)
    assert page.wait_idle(5000)
    assert "这场已经共享给运营了，先撤回共享再删" in page.detail_state().message()
    assert page.current_view() == "detail"
    assert page.list_widget().card_for(11) is not None


def test_delete_from_the_card_menu_removes_the_card() -> None:
    page, fake = _loaded()
    menu = page.show_card_menu(14)
    act = next(a for a in menu.actions() if a.text() == "删除这场录音")
    act.trigger()
    assert page.wait_idle(5000)
    assert ("delete_meeting", 14) in fake.calls
    assert page.list_widget().card_for(14) is None
    assert page.list_state().message() == "已删除这场录音。"
    assert page.count_text() == "19"


def test_delete_asks_first_and_does_nothing_when_not_confirmed() -> None:
    page, fake = _loaded()
    page._confirm_dialogs = True                        # noqa: SLF001 - 确认框只建不弹 = 没确认
    page.delete(14)
    assert page.wait_idle(3000)
    assert "delete_meeting" not in fake.names()
    assert page._last_confirm is not None               # noqa: SLF001
    assert "删掉这场录音" in page._last_confirm.body_text()  # noqa: SLF001


def test_play_disabled_with_a_reason(tmp_path) -> None:
    fake = FakeClient()
    fake.details[16] = _base(16, status="stopped", has_audio=False)
    page, fake = _loaded(fake, tmp_path=tmp_path)
    d = _open(page, 16)
    play = d.action_button("播放录音")
    assert not play.isEnabled() and play.toolTip() == "云端没有这场的录音"
    fin = d.action_button("生成复盘")
    assert not fin.isHidden() and not fin.isEnabled() and "补传" in fin.toolTip()
    page.play(16)
    assert "download_audio" not in fake.names()
    assert "云端没有这场的录音" in page.detail_state().message()


def test_play_success_downloads_then_calls_open_file(tmp_path, monkeypatch) -> None:
    from bll import files_open

    opened = []
    monkeypatch.setattr(files_open, "open_file", lambda p: (opened.append(Path(p)), (True, "ok"))[1])
    page, fake = _loaded(tmp_path=tmp_path)
    d = _open(page, 11)
    d.action_button("播放录音").click()
    assert page.wait_idle(5000)
    assert ("download_audio", 11, "ab" * 32) in fake.calls
    assert opened and opened[0].name == "11_ab.m4a"
    assert page.detail_state().message().startswith("已用电脑上的播放器打开录音")


def test_copy_minutes_puts_plain_text_on_the_clipboard() -> None:
    page, fake = _loaded()
    d = _open(page, 11)
    d.action_button("复制纪要").click()
    assert page.wait_idle(5000)
    text = QGuiApplication.clipboard().text()
    for bad in ("##", "**", "- [ ]", "[x]", "✅"):
        assert bad not in text, bad
    assert "（未完成）发报价" in text and "（已完成）量尺寸" in text and "交期 9 月底" in text
    assert page.detail_state().message() == present.MINUTES_COPIED


def test_copy_minutes_is_disabled_until_analyzed() -> None:
    page, fake = _loaded()
    d = _open(page, 13)
    btn = d.action_button("复制纪要")
    assert not btn.isEnabled() and btn.toolTip() == present.MINUTES_NOT_READY
    menu = page.show_card_menu(13)
    copy = next(a for a in menu.actions() if a.text() == "复制纪要")
    assert not copy.isEnabled() and copy.toolTip() == present.MINUTES_NOT_READY


def test_finish_only_for_stopped_with_audio() -> None:
    page, fake = _loaded()
    d = _open(page, 11)
    assert d.action_button("生成复盘").isHidden()
    d = _open(page, 16)
    fin = d.action_button("生成复盘")
    assert not fin.isHidden() and fin.isEnabled()
    fin.click()
    assert page.wait_idle(5000)
    assert ("finish_meeting", 16) in fake.calls
    assert page.detail_state().message() == FINISH_DONE


# ── 本场信息 ──────────────────────────────────────────────────────────────

def test_info_dialog_builds_offline_and_greys_out_with_reasons() -> None:
    no_customer = _base(13, customer_id=None, customer_name=None, contact_id=None, contact_name=None,
                        share_state="local")
    dlg = VisitInfoDialog(None, no_customer)
    contact = dlg.button("contact")
    assert not contact.isEnabled() and contact.toolTip() == "先关联客户"
    assert dlg.value_text("customer") == "未关联"
    share = dlg.button("share")
    assert not share.isEnabled() and "回手机上传" in share.toolTip()
    dlg.pick("contact")                                 # 置灰的那一项不收
    assert dlg.chosen_action() == ""
    dlg.reject()
    ok = VisitInfoDialog(None, MeetingDetail.from_api(DETAIL_11))
    assert ok.button("contact").isEnabled() and ok.value_text("contact") == "王总"
    assert ok.button("share").text() == "撤回共享"
    assert ok.value_text("kind") == "生意洽谈（AI 判定）"
    ok.pick("purpose")
    assert ok.chosen_action() == "purpose"
    assert VisitInfoDialog.ask(None, no_customer, exec_dialog=False) == ""


def test_info_purpose_patch_says_the_recap_is_not_recomputed(monkeypatch) -> None:
    seen = {}

    def fake_choose(parent, title, options, **kw):
        seen["options"] = list(options)
        seen["kw"] = kw
        return "需求洽谈"

    monkeypatch.setattr(ChoiceDialog, "choose", staticmethod(fake_choose))
    page, fake = _loaded()
    _open(page, 11)
    page.run_info_action("purpose")
    assert page.wait_idle(5000)
    assert ("patch_meeting", 11, {"visit_purpose": "需求洽谈"}) in fake.calls
    msg = page.detail_state().message()
    assert "改了之后复盘不会自动重算" in msg and "重新生成" not in msg
    assert seen["kw"]["current"] == "报价跟进" and seen["kw"]["clear_text"] == "清除标注"
    assert "需求洽谈" in seen["options"]
    assert any("需求洽谈" in t for t in page.detail_widget().visible_texts())


def test_info_kind_clear_hands_back_to_ai(monkeypatch) -> None:
    monkeypatch.setattr(ChoiceDialog, "choose", staticmethod(lambda *a, **k: ChoiceDialog.CLEAR))
    page, fake = _loaded()
    _open(page, 11)
    page.run_info_action("kind")
    assert page.wait_idle(5000)
    assert ("patch_meeting", 11, {"conversation_kind": None}) in fake.calls


def test_info_customer_and_contact_patch(monkeypatch) -> None:
    picked = Customer.from_api({"id": 2, "name": "金昌达"})
    monkeypatch.setattr(CustomerPickDialog, "choose", staticmethod(lambda *a, **k: picked))
    options_seen = []

    def fake_choose(parent, title, options, **kw):
        options_seen.extend(options)
        return 6

    monkeypatch.setattr(ChoiceDialog, "choose", staticmethod(fake_choose))
    page, fake = _loaded()
    _open(page, 11)
    page.run_info_action("customer")
    assert page.wait_idle(5000)
    assert ("patch_meeting", 11, {"customer_id": 2}) in fake.calls
    assert page.detail_state().message() == "已关联到「金昌达」。"
    page.run_info_action("contact")
    assert page.wait_idle(5000)
    assert ("get_customer", 2) in fake.calls
    assert (6, "李工 · 技术负责人") in options_seen
    assert ("patch_meeting", 11, {"contact_id": 6}) in fake.calls


def test_contact_needs_a_customer_first() -> None:
    page, fake = _loaded()
    _open(page, 13)
    page.run_info_action("contact")
    assert "get_customer" not in fake.names()
    assert "先关联客户" in page.detail_state().message()


def test_share_toggle_writes_and_says_so() -> None:
    page, fake = _loaded()
    _open(page, 11)
    page.run_info_action("share")
    assert page.wait_idle(5000)
    assert ("set_share", 11, False) in fake.calls
    assert page.detail_state().message() == present.UNSHARED_DONE


def test_build_customer_entry_navigates_with_the_meeting_id() -> None:
    fake = FakeClient()
    fake.details[13] = dict(DETAIL_11, id=13, customer_id=None, customer_name=None,
                            facts={"customer_name": "金昌达"})
    page, fake = _loaded(fake)
    got = _navigations(page)
    d = _open(page, 13)
    btn = next(b for b in d.findChildren(QPushButton) if b.text() == "建档并关联")
    assert "录音里提到客户「金昌达」，还没有建档关联。" in d.visible_texts()
    btn.click()
    assert got == [("customers", {"focus": "new", "name": "金昌达", "link_meeting_id": 13})]


def test_todo_toggle_reverts_when_the_server_says_no() -> None:
    fake = FakeClient()
    fake.card_error = BrainError("offline", "连不上明言大脑服务器（x），请检查网络后重试。")
    page, fake = _loaded(fake)
    d = _open(page, 11)
    box = d.todo_box(501)
    box.click()
    assert box.isChecked()
    assert page.wait_idle(5000)
    assert ("set_card", 11, 501, True) in fake.calls
    assert not d.todo_box(501).isChecked()
    assert page.detail_state().message().startswith("待办没改成：")


def test_note_detail_has_note_tabs_and_no_player() -> None:
    fake = FakeClient()
    fake.details[15] = _base(15, mode="note", title="客户想要三层中空", has_audio=False,
                             note_text="**客户**想要三层中空 ✅")
    page, fake = _loaded(fake)
    d = _open(page, 15)
    assert d.tab_labels() == ["笔记", "补充资料"]
    assert d.action_button("播放录音").isHidden()
    texts = d.visible_texts()
    assert "笔记原文" in texts and "客户想要三层中空" in texts
    assert any(t.startswith("记于 ") or "记于 " in t for t in texts)


def test_attachments_tab_lists_and_opens(tmp_path, monkeypatch) -> None:
    from bll import files_open

    opened = []
    monkeypatch.setattr(files_open, "open_file", lambda p: (opened.append(Path(p)), (True, "ok"))[1])
    page, fake = _loaded(tmp_path=tmp_path)
    d = _open(page, 11, "attachments")
    assert d.current_tab() == "attachments"
    assert _spin(lambda: d.attachments_state() == "ok")
    page.wait_idle(3000)
    joined = "\n".join(d.visible_texts())
    assert "料单.xlsx" in joined and "Excel · 20 KB · 料单 · 已提取 1234 字" in joined
    btn = next(b for b in d.findChildren(QPushButton) if b.text() == "打开" and b.isVisibleTo(d))
    btn.click()
    assert page.wait_idle(5000)
    assert ("download_attachment", 71, "料单.xlsx") in fake.calls
    assert opened and opened[0].name == "71_料单.xlsx"


def test_back_to_list_and_open_from_card_buttons() -> None:
    page, fake = _loaded()
    card = page.list_widget().card_for(11)
    card.transcript_button().click()
    assert page.wait_idle(5000)
    assert page.current_view() == "detail" and page.detail_widget().current_tab() == "outline"
    page.show_list()
    assert page.current_view() == "list"


def test_account_change_clears_everything(session) -> None:
    """真换了账号（两个账号名都不为空、并且不同）：清空全部数据。"""
    page, fake = _loaded()
    _open(page, 11)
    assert page.items()
    page.on_leave()
    session["v"] = ("tok-C", "sales02", "")
    page.on_identity_changed()
    assert page.current_view() == "list" and page.items() == []
    assert page.detail_widget().meeting() is None
    assert page.list_widget().cards() == []


#: 服务器来的脏文本：emoji + Markdown + HTML（R3#5 / R3#6）
DIRTY = "✅ **重点** <b>b</b>"


def _dirty_labels(root) -> list:
    """root 底下正在摆脏数据的标签：(objectName, 是不是纯文字格式, 字)。当场取值——卡片重摆后旧标签就删了。"""
    return [(lab.objectName(), lab.textFormat() == Qt.TextFormat.PlainText, lab.text())
            for lab in root.findChildren(QLabel) if "重点" in lab.text()]


def test_whole_page_text_is_plain() -> None:
    """列表 + 详情（三个页签）+ 本场信息小窗 + 菜单，全部过铁律 5 的扫描。

    主题与客户名喂的是脏数据（emoji、`**`、`<b>`）：界面上不许出现违规字符，
    显示服务器文字的标签一律按纯文字摆（`<b>` 不许被当成加粗渲染）。
    """
    from tests.test_plain_text_ui import _offenders, _visible_texts

    fake = FakeClient()
    for s in fake.summaries:
        s["title"] = DIRTY
        if s.get("customer_name"):
            s["customer_name"] = DIRTY
    fake.details[11] = dict(DETAIL_11, title=DIRTY, customer_name=DIRTY, contact_name=DIRTY)
    page, fake = _loaded(fake)
    page.apply_params({"customer_id": 1, "customer_name": DIRTY})
    assert page.wait_idle(5000)
    found = _visible_texts(page)
    shown = _dirty_labels(page)
    d = _open(page, 11)
    for tab in ("review", "outline", "attachments"):
        d.set_tab(tab)
        page.wait_idle(3000)
        _app.processEvents()
        found += [("详情", t) for t in d.visible_texts()]
    found += _visible_texts(page)
    shown += _dirty_labels(page)
    dlg = VisitInfoDialog(None, d.meeting())
    found += _visible_texts(dlg)
    shown += _dirty_labels(dlg)
    dlg.reject()
    menu = page.show_card_menu(11)
    found += [("菜单", a.text()) for a in menu.actions()] + [("菜单", a.toolTip()) for a in menu.actions()]
    assert not _offenders(found), "\n".join(_offenders(found))
    assert any("<b>" in t for _w, t in found)           # 脏数据确实摆上去了（照原样当字显示）
    names = {name for name, _plain, _text in shown}
    for name in ("visitCardTitle", "visitCardSub", "visitDetailTitle", "visitFilterNote",
                 "visitInfoValue"):
        assert name in names, name
    rich = [(name, text) for name, is_plain, text in shown if not is_plain]
    assert not rich, rich


def test_fresh_page_text_is_plain_before_any_load() -> None:
    from tests.test_plain_text_ui import _offenders, _visible_texts

    page = MeetingsActivity()
    assert not _offenders(_visible_texts(page)), _offenders(_visible_texts(page))
    assert page.list_state().isHidden()                 # 没查过的事不下结论


def test_poll_refresh_with_nothing_changed_keeps_the_same_cards() -> None:
    page, fake = _loaded()
    before = page.list_widget().card_for(11)
    page.refresh()
    assert page.wait_idle(5000)
    assert page.list_widget().card_for(11) is before     # 没变就不整排重建（悬停、焦点不跳）
    fake.summaries[0] = dict(fake.summaries[0], status="failed", fail_reason="重跑失败")
    page.refresh()
    assert page.wait_idle(5000)
    assert page.list_widget().card_for(11) is not before
    assert page.list_widget().card_for(11).status_text() == "失败"


def test_poll_gives_up_after_the_configured_minutes_and_says_so() -> None:
    page, fake = _page()
    page.show()
    page.on_enter()
    assert page.wait_idle(5000)
    assert page.poll_active()
    page._poll_since = time.monotonic() - 10 ** 6       # noqa: SLF001 - 假装已经盯了很久
    page._poll_tick()                                   # noqa: SLF001
    assert not page.poll_active()
    assert "先停下" in page.list_state().message() and "刷新" in page.list_state().message()
    page.refresh()                                      # 人点了刷新：重新盯
    assert page.wait_idle(5000)
    assert page.poll_active()
    page.hide()


# ── P8a 复核之后的修复（C1–C10）────────────────────────────────────────────

def _kind_of(m: Any) -> str:
    ck = getattr(m, "conversation_kind", None)
    return ck if isinstance(ck, str) else str(getattr(ck, "kind", "") or "")


def test_shell_refresh_identity_keeps_the_open_meeting(session) -> None:
    """C1（R2#2 复现）：设置页露面时壳层调 `refresh_identity`，账号没换——会话记录页开着的那一场还在。"""
    from activity.main_window import MainWindow

    fake = FakeClient()
    win = MainWindow()
    page = win._pages["meetings"]                       # noqa: SLF001
    page.client_factory = lambda: fake
    page._exec_dialogs = False                          # noqa: SLF001
    win._go("meetings")                                 # noqa: SLF001
    assert page.wait_idle(5000)
    page.open_meeting(11, "outline")
    assert page.wait_idle(5000)
    win._go("settings")                                 # noqa: SLF001
    win.refresh_identity()
    win._go("meetings")                                 # noqa: SLF001
    assert page.wait_idle(5000)
    assert page.current_view() == "detail" and page.detail_widget().meeting() is not None
    assert page.detail_widget().current_tab() == "outline"


def test_identity_hook_does_nothing_when_the_account_is_the_same(session) -> None:
    """C1：设置页每次露面都调 `on_identity_changed`；账号一字没改就什么都不动（开着的那一场、客户筛选都在）。"""
    page, fake = _page()
    page.on_enter({"customer_id": 1, "customer_name": "山东冠鲁"})
    assert page.wait_idle(5000)
    _open(page, 11, "outline")
    page.on_leave()
    n = len(fake.calls)
    page.on_identity_changed()
    assert len(fake.calls) == n                         # 不清空、不重取
    page.on_enter()
    assert page.wait_idle(5000)
    assert page.current_view() == "detail" and page.detail_widget().meeting() is not None
    assert page.customer_filter() == (1, "山东冠鲁")
    assert page.detail_widget().current_tab() == "outline"


def test_identity_loss_keeps_the_data_and_says_why(session) -> None:
    """C1：本机身份失效（账号名为空）不是换了账号：数据留着，说出原因；同一个人登录回来接着用。"""
    page, fake = _loaded()
    _open(page, 11)
    session["v"] = ("", "", "离线太久了，需要回连一次公司账号服务。")
    page.on_identity_changed()
    assert page.items() and page.current_view() == "detail"
    assert page.detail_widget().meeting() is not None
    for panel in (page.detail_state(), page.list_state()):
        assert "离线太久了" in panel.message() and "没有清掉" in panel.message()
        assert panel.action_text() == "去设置登录"
    # 没登录时离开再回来：照样不清
    page.on_leave()
    page.on_enter()
    assert page.wait_idle(5000)
    assert page.items() and page.current_view() == "detail"
    session["v"] = ("tok-B", "sales01", "")             # 同一个人重新登录回来
    n = fake.names().count("list_meetings")
    page.on_identity_changed()
    assert page.wait_idle(5000)
    assert fake.names().count("list_meetings") == n + 1  # 接着取
    assert page.items() and page.current_view() == "detail"
    assert "离线太久了" not in page.detail_state().message()
    assert "离线太久了" not in page.list_state().message()


def test_a_stale_list_read_does_not_bring_back_a_deleted_meeting() -> None:
    """C2：删之前发出去的（安静）列表读取后回来，不许把刚删掉的那一场摆回去。"""
    page, fake = _loaded()
    assert page.list_widget().card_for(14) is not None
    fake.started["list_meetings"] = threading.Event()
    fake.delay["list_meetings"] = 0.6
    page.refresh()
    assert _spin(lambda: fake.started["list_meetings"].is_set())
    page.delete(14)
    assert page.wait_idle(8000)
    assert ("delete_meeting", 14) in fake.calls
    assert 14 not in [m.id for m in page.items()]
    assert page.list_widget().card_for(14) is None
    assert page.list_state().message() == "已删除这场录音。"
    assert page.count_text() == "19"


def test_a_deleted_meeting_stays_hidden_while_the_server_still_lists_it() -> None:
    """C2：服务器那边还没收拾干净、列表里照样回这一场——本地的已删名单挡着，不摆回去。"""
    fake = FakeClient()
    fake.keep_after_delete = True
    page, fake = _loaded(fake)
    page.delete(14)
    assert page.wait_idle(5000)
    assert fake.names().count("list_meetings") == 2     # 删完安静地重取了一次
    assert page.list_widget().card_for(14) is None
    page.refresh()
    assert page.wait_idle(5000)
    assert page.list_widget().card_for(14) is None
    assert page.count_text() == "19"


def test_a_stale_detail_read_does_not_overwrite_a_patch(monkeypatch) -> None:
    """C3（R2#4 复现一）：PATCH 之前发出去的详情读取晚回来，不许把刚改好的关联客户盖回旧值。"""
    picked = Customer.from_api({"id": 2, "name": "金昌达"})
    monkeypatch.setattr(CustomerPickDialog, "choose", staticmethod(lambda *a, **k: picked))
    page, fake = _loaded()
    _open(page, 11)
    fake.started["get_meeting"] = threading.Event()
    fake.delay["get_meeting"] = 0.6
    page._on_detail_refresh()                           # noqa: SLF001 - 人点了「重新取这一场」
    assert _spin(lambda: fake.started["get_meeting"].is_set())
    page.run_info_action("customer")
    assert page.wait_idle(8000)
    assert page.detail_widget().meeting().customer_id == 2
    assert [m.customer_id for m in page.items() if m.id == 11] == [2]
    assert page.detail_state().message() == "已关联到「金昌达」。"


def test_out_of_order_patch_responses_keep_the_newest() -> None:
    """C3（R2#4 复现二）：连着改两次，先发的那次后回来——它不是最新的，不上屏；最后摆的是两处都改过的样子。"""
    page, fake = _loaded()
    _open(page, 11)
    fake.started["patch_meeting"] = threading.Event()
    fake.patch_delay["visit_purpose"] = 0.6
    page._patch(11, "目的", "目的已改成「需求洽谈」。", visit_purpose="需求洽谈")  # noqa: SLF001
    assert _spin(lambda: fake.started["patch_meeting"].is_set())
    page._patch(11, "对话性质", "对话性质已改成「人情往来」。", conversation_kind="social")  # noqa: SLF001
    assert page.wait_idle(8000)
    m = page.detail_widget().meeting()
    assert _kind_of(m) == "social" and m.visit_purpose == "需求洽谈"
    item = next(x for x in page.items() if x.id == 11)
    assert _kind_of(item) == "social"


def test_contact_pick_busy_clears_when_the_result_is_dropped() -> None:
    """C4：挑联系人那一次在路上时离开页面，结果因代次作废——「正在取联系人」不许一直挂着。"""
    page, fake = _loaded()
    _open(page, 11)
    fake.delay["get_customer"] = 0.4
    page.run_info_action("contact", 11)
    assert page.detail_state().is_loading()
    page.on_leave()
    assert page.wait_idle(5000)
    page.on_enter()
    assert page.wait_idle(5000)
    assert not page.detail_state().is_loading()
    assert "联系人" not in page.detail_state().message()


def test_poll_stops_after_a_login_error_and_resumes_after_a_good_read() -> None:
    """C5：轮询收到 401（要登录）就停，不再一直打；重新取成了再接着盯。"""
    page, fake = _page()
    page.show()
    page.on_enter()
    assert page.wait_idle(5000)
    assert page.poll_active()
    fake.list_error = BrainError("expired", EXPIRED_MSG, status=401)
    page._poll_tick()                                   # noqa: SLF001
    assert page.wait_idle(3000)
    assert not page.poll_active()
    n = fake.names().count("list_meetings")
    for _ in range(3):
        page._poll_tick()                               # noqa: SLF001
        page.wait_idle(2000)
    assert fake.names().count("list_meetings") == n
    assert page.list_state().action_text() == "去设置登录"
    fake.list_error = None
    page.refresh()
    assert page.wait_idle(5000)
    assert page.poll_active()
    page.hide()


def test_poll_keeps_going_through_a_timeout() -> None:
    """C5：超时、连不上是临时的，轮询接着盯。"""
    page, fake = _page()
    page.show()
    page.on_enter()
    assert page.wait_idle(5000)
    fake.list_error = BrainError("timeout", TIMEOUT_MSG)
    page._poll_tick()                                   # noqa: SLF001
    assert page.wait_idle(3000)
    assert page.poll_active()
    page.hide()


def test_poll_restarts_after_leaving_and_coming_back() -> None:
    """C6：盯满时限停下后离开再回来——重新计时、恢复轮询（不许一声不响地停着）。"""
    page, fake = _page()
    page.show()
    page.on_enter()
    assert page.wait_idle(5000)
    page._poll_since = time.monotonic() - 10 ** 6       # noqa: SLF001
    page._poll_tick()                                   # noqa: SLF001
    assert not page.poll_active()
    page.on_leave()
    page.on_enter()
    assert page.wait_idle(5000)
    assert page.poll_active()
    page.hide()


def test_keyword_while_offline_says_the_list_did_not_come_back() -> None:
    """C7：断网时收到关键词，不许说「列表还在取」。"""
    page = MeetingsActivity()
    said = page.on_enter({"keyword": "冠鲁"})
    assert page.wait_idle(5000)
    assert "列表还在取" not in said
    assert said.startswith("列表没取回来：测试不联网") and "关键词「冠鲁」已填好" in said
    assert page.search_box().text() == "冠鲁"


def test_meeting_id_param_names_what_it_cannot_read() -> None:
    """C7：认不出的记录编号说出来；整数字符串照认。"""
    page, fake = _page()
    said = page.apply_params({"meeting_id": "abc"})
    assert "记录编号「abc」认不出" in said
    assert page.current_view() == "list"
    said = page.apply_params({"meeting_id": "11"})
    assert said == "正在打开记录 #11……"
    assert page.wait_idle(5000)
    assert page.current_view() == "detail" and ("get_meeting", 11) in fake.calls
    said = page.apply_params({"customer_id": "x1"})
    assert "客户编号「x1」认不出" in said


NOTICE = "已新建客户「金昌达」并把记录 #11 关联到这家"


def test_notice_with_meeting_id_opens_that_meeting_then_says_it() -> None:
    """C8：`{"meeting_id", "notice"}`（客户页建档并关联之后跳过来）：打开那一场之后，状态条上说这句话。"""
    page, fake = _page()
    said = page.on_enter({"meeting_id": 11, "notice": NOTICE})
    assert said.startswith(NOTICE)
    assert "正在打开记录 #11" in said
    assert page.wait_idle(5000)
    assert page.current_view() == "detail"
    assert NOTICE in page.detail_state().message()
    assert not page.detail_state().isHidden()


def test_notice_without_a_meeting_shows_on_the_list_even_if_the_list_fails() -> None:
    """C8：没带 meeting_id 就说在列表的状态条上；列表没取回来也不许把这句话吃掉。"""
    page, fake = _page()
    said = page.on_enter({"notice": "✅ **" + NOTICE + "**"})
    assert NOTICE in said and "✅" not in said and "**" not in said
    assert page.wait_idle(5000)
    assert NOTICE in page.list_state().message() and page.list_widget().cards()
    fake.list_error = BrainError("offline", "连不上明言大脑服务器（x），请检查网络后重试。")
    page2, fake2 = _page(fake)
    page2.on_enter({"notice": NOTICE})
    assert page2.wait_idle(5000)
    msg = page2.list_state().message()
    assert NOTICE in msg and "会话记录没取回来：连不上" in msg


def test_downloaded_file_name_is_plain_in_the_message(tmp_path, monkeypatch) -> None:
    """C9：下载好的文件名（服务器给的）上状态条之前先过 `plain()`。"""
    from bll import files_open
    from tests.test_plain_text_ui import _offenders

    page, fake = _loaded(tmp_path=tmp_path)
    _open(page, 11)
    path = tmp_path / "71_✅料单**.xlsx"
    monkeypatch.setattr(files_open, "open_file", lambda p: (True, "ok"))
    page._on_file_ready(11, path, None, "资料", "程序")  # noqa: SLF001
    msg = page.detail_state().message()
    assert "料单" in msg and not _offenders([("状态条", msg)]), msg
    monkeypatch.setattr(files_open, "open_file", lambda p: (False, "no"))
    page._on_file_ready(11, path, None, "资料", "程序")  # noqa: SLF001
    msg = page.detail_state().message()
    assert "料单" in msg and "文件在：" in msg and not _offenders([("状态条", msg)]), msg


def test_load_more_after_a_phone_delete_refetches_instead_of_skipping(monkeypatch) -> None:
    """R1#2 复现：6 场、一页 3 场，先列出 [6,5,4]；手机上删掉 5 之后再「加载更多」——
    按 offset 拼会得到 [6,5,4,2,1]（跳过 3、被删的 5 还挂着，条数 5 恰好和总数对上，看着像取全了）。
    接不上就从头整段重取，最后必须是 [6,4,3,2,1]。"""
    _small_pages(monkeypatch)
    page, fake = _loaded(_six_meetings())
    assert _ids(page) == [6, 5, 4]
    fake.summaries = [s for s in fake.summaries if s["id"] != 5]  # 手机上删的，本页不知道
    fake.total = 5
    page.list_widget().more_button().click()
    assert page.wait_idle(5000)
    assert _ids(page) == [6, 4, 3, 2, 1]
    assert fake.calls[-1] == ("list_meetings", None, 6, 0)        # 已有 3 场 + 一页 3 场，从头取
    assert page.count_text() == "5"
    assert page.list_widget().more_button().isHidden()
    assert page.list_widget().card_for(5) is None and page.list_widget().card_for(3) is not None


def test_load_more_after_a_new_recording_refetches_instead_of_duplicating(monkeypatch) -> None:
    """R1#2 另一头：两次之间手机上新录了一场（id 7 排到最前），下一页回来与已有的重了——同样整段重取，
    不拼出重复、也不漏；本页删掉、服务器却还列着的那场（已删名单）照样滤掉。"""
    _small_pages(monkeypatch)
    fake = _six_meetings()
    fake.keep_after_delete = True                       # 服务器那边还没收拾干净
    page, fake = _loaded(fake)
    page.delete(6)
    assert page.wait_idle(5000)
    assert _ids(page) == [5, 4]                         # 重取回来 [6,5,4]，6 被本地已删名单滤掉
    fake.summaries.insert(0, _base(7, started_at="2026-09-24 09:00:00", title="刚录的"))
    fake.total += 1
    page.list_widget().more_button().click()
    assert page.wait_idle(5000)
    assert _ids(page) == [7, 5, 4, 3]                   # 从头取 2 + 3 = 5 场：[7,6,5,4,3]，滤掉 6
    assert fake.calls[-1] == ("list_meetings", None, 5, 0)
    assert len(set(_ids(page))) == len(_ids(page))
    assert page.count_text() == "6"                     # 服务器 7 场，减去滤掉的那 1 场


def test_title_tooltip_shows_markup_as_plain_text() -> None:
    """标题收成省略号时全文在悬停提示里：提示没有纯文字开关，服务器给的 `<b>b</b>` 要原样显示成字，
    不许被 Qt 猜成富文本画成加粗（R3#6 补）。"""
    from PySide6.QtGui import Qt as GuiQt
    from PySide6.QtGui import QTextDocument

    fake = FakeClient()
    fake.summaries[0] = dict(fake.summaries[0], title=DIRTY)
    page, fake = _loaded(fake)
    tip = page.list_widget().card_for(11)._title.toolTip()          # noqa: SLF001

    def rendered(text: str) -> str:
        """照 Qt 显示悬停提示的办法把它变成人看到的字。"""
        if not GuiQt.mightBeRichText(text):
            return text
        doc = QTextDocument()
        doc.setHtml(text)
        return doc.toPlainText()

    shown = rendered(tip)
    assert "重点 <b>b</b>" in shown, shown
    assert "✅" not in shown and "**" not in shown
    assert rendered("重点 <b>b</b>") == "重点 b"            # 不转义的话，Qt 真会把它画成加粗


def test_attachment_named_like_a_script_lands_as_txt(monkeypatch) -> None:
    """补充资料叫「报价说明.vbs」、kind=text、mime 空：落盘的后缀必须是 .txt，交给 open_file 的路径
    不许以 .vbs 结尾（R3#1：原文件名只拿来显示）。页面要把列表里那一项整个交给 client（`attachment=`），
    后缀才能按 kind 定——回应的 Content-Type 是 octet-stream，只看文件名与 Content-Type 就只能拒收。
    走真 `BrainClient` + `httpx.MockTransport`，不连服务器；缓存目录由 conftest 指到临时目录。"""
    import httpx

    from bll import files_open
    from bll.brain.client import BrainClient
    from bll.brain.settings import settings_from

    opened: List[Path] = []
    monkeypatch.setattr(files_open, "open_file", lambda p: (opened.append(Path(p)), (True, "ok"))[1])
    body = 'CreateObject("WScript.Shell").Run "calc"'.encode("utf-8")
    detail = _base(11, title="报价", has_audio=False)

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/api/meetings"):
            return httpx.Response(200, json={"items": [detail], "total": 1})
        if path.endswith("/api/meetings/11"):
            return httpx.Response(200, json=detail)
        if path.endswith("/api/attachments"):
            return httpx.Response(200, json={"items": [{
                "id": 71, "owner_kind": "meeting", "owner_id": 11, "filename": "报价说明.vbs",
                "kind": "text", "doc_kind": None, "mime": "", "size_bytes": len(body),
                "extract_status": "done", "text_chars": len(body)}], "total": 1})
        if path.endswith("/api/attachments/71/file"):
            return httpx.Response(200, content=body,
                                  headers={"content-type": "application/octet-stream"})
        return httpx.Response(404, json={"detail": "没有"})

    page = MeetingsActivity()
    page.client_factory = lambda: BrainClient("http://brain.test/sales", "tok", settings_from({}),
                                              username="sales01",
                                              transport=httpx.MockTransport(handler))
    page._exec_dialogs = False                          # noqa: SLF001
    page._confirm_dialogs = False                       # noqa: SLF001
    page.on_enter()
    assert page.wait_idle(5000)
    d = _open(page, 11, "attachments")
    assert _spin(lambda: d.attachments_state() == "ok")
    page.wait_idle(3000)
    btn = next(b for b in d.findChildren(QPushButton) if b.text() == "打开" and b.isVisibleTo(d))
    btn.click()
    assert page.wait_idle(5000)
    assert opened, page.detail_state().message()
    assert opened[0].suffix == ".txt" and not str(opened[0]).lower().endswith(".vbs"), opened[0]
    assert opened[0].is_file() and opened[0].read_bytes() == body
    assert "报价说明" in page.detail_state().message()


def test_unsupported_attachment_says_why_without_a_retry_button() -> None:
    """资料的格式为了安全不下载（kind=unsupported）：只说原因，不摆「重试」——重试也还是不下。
    别的下载失败（连不上之类）照样给「重试」。"""
    page, fake = _loaded()
    _open(page, 11)
    page._on_file_ready(11, None, BrainError("unsupported", "这种格式不在电脑上直接打开，为安全没下载。"),  # noqa: SLF001
                        "资料", "程序", retry=lambda: None)
    assert page.detail_state().message().startswith("资料没下载下来：这种格式")
    assert page.detail_state().action_text() == ""
    page._on_file_ready(11, None, BrainError("offline", "连不上明言大脑服务器（x），请检查网络后重试。"),  # noqa: SLF001
                        "资料", "程序", retry=lambda: None)
    assert page.detail_state().action_text() == "重试"


# ── 第二轮复核之后的修复（meetings 组：C1–C3 / C20–C27 / C30 / C8·C37·C38）──────────

def _many(n: int) -> FakeClient:
    """n 场、服务器按 id 倒序排（n … 1），都复盘完了（不起轮询）。"""
    fake = FakeClient()
    fake.summaries = [_base(i, started_at="2026-09-10 09:00:00", title=f"第 {i} 场")
                      for i in range(n, 0, -1)]
    fake.total = n
    return fake


def _list_calls(fake: FakeClient) -> list:
    return [c for c in fake.calls if c[0] == "list_meetings"]


def test_list_limit_never_exceeds_the_server_cap(monkeypatch) -> None:
    """C1 / C20：已加载超过 500 场以后，刷新、轮询、写完后的安静重取用的 limit 是已有条数，整段重取是
    已有条数 + 一页——没封顶，服务器回 400「limit 须为 1 到 500 之间的整数」，从此每一次都失败。
    假服务器照真服务器校验 limit：安静重取只取头 500 场、按编号并进手上那份（后面的留着）；
    整段重取超过 500 场时分段取（offset 0、500）。"""
    from bll.brain.client import MEETINGS_LIMIT_MAX

    assert MEETINGS_LIMIT_MAX == 500
    _small_pages(monkeypatch, 300)
    page, fake = _page(_many(700))
    page.status_chips().set_value("transcribing")        # 700 场一张卡都不摆（都已复盘），只看取数
    page.on_enter()
    assert page.wait_idle(8000)
    assert len(page.items()) == 300
    page.list_widget().more_button().click()
    assert page.wait_idle(8000)
    assert _ids(page) == list(range(700, 100, -1))       # 600 场
    fake.calls.clear()
    page.refresh()                                       # 人点刷新（轮询、写后重取走的是同一条）
    assert page.wait_idle(8000)
    assert _list_calls(fake) == [("list_meetings", None, MEETINGS_LIMIT_MAX, 0)]
    assert page.list_state().last_error() is None, page.list_state().message()
    assert _ids(page) == list(range(700, 100, -1))       # 头 500 场重读了，后面 100 场留着
    # 手机上删了头那一段里的一场：重读回来它没了，后面的照样接着
    fake.summaries = [s for s in fake.summaries if s["id"] != 650]
    fake.total = 699
    page.refresh()
    assert page.wait_idle(8000)
    assert 650 not in _ids(page) and len(_ids(page)) == 599
    assert _ids(page)[-1] == 101 and page.count_text() == "699"
    # 手机上新录了一场：「加载更多」接不上，整段重取 599 + 300 场，分两段取
    fake.summaries.insert(0, _base(701, started_at="2026-09-24 09:00:00", title="刚录的"))
    fake.total = 700
    fake.calls.clear()
    page.list_widget().more_button().click()
    assert page.wait_idle(8000)
    calls = _list_calls(fake)
    assert all(c[2] <= MEETINGS_LIMIT_MAX for c in calls), calls
    assert ("list_meetings", None, 500, 0) in calls and ("list_meetings", None, 399, 500) in calls
    assert page.list_state().last_error() is None, page.list_state().message()
    assert _ids(page) == [701] + [i for i in range(700, 0, -1) if i != 650]
    assert page.list_widget().more_button().isHidden()


def test_stopped_and_transcribing_meetings_cannot_be_played(tmp_path) -> None:
    """C2：只有已复盘 / 复盘失败的场能放（与手机端一致）。录音超时已停的场一放，服务器就把当时的
    半截录音固定成整场录音，手机上之后补传的那一段在生成复盘时被永久删掉。"""
    page, fake = _loaded(tmp_path=tmp_path)
    lst = page.list_widget()
    stopped = lst.card_for(16).play_button()
    assert not stopped.isEnabled()
    assert stopped.toolTip() == "录音可能还在手机上补传，生成复盘之后才能回放"
    working = lst.card_for(13).play_button()
    assert not working.isEnabled() and working.toolTip() == "转写完成后才能回放"
    assert lst.card_for(11).play_button().isEnabled()    # 已复盘
    assert lst.card_for(14).play_button().isEnabled()    # 复盘失败
    page.play(16)
    assert "生成复盘之后才能回放" in page.list_state().message()
    page.play(13)
    assert "转写完成后才能回放" in page.list_state().message()
    assert page.wait_idle(3000)
    assert "download_audio" not in fake.names()
    d = _open(page, 16)
    play = d.action_button("播放录音")
    assert not play.isEnabled() and play.toolTip() == "录音可能还在手机上补传，生成复盘之后才能回放"


def test_finish_asks_first_and_says_unsent_audio_would_be_lost() -> None:
    """C3：「生成复盘」前先问一句——手机上没传完的录音，生成之后就再也传不上来了。没确认就不发。"""
    from activity.meetings_activity import FINISH_CONFIRM_BODY, confirm_dialog

    page, fake = _loaded()
    d = _open(page, 16)
    page._confirm_dialogs = True                         # noqa: SLF001 - 只建不弹 = 没确认
    d.action_button("生成复盘").click()
    assert page.wait_idle(3000)
    assert "finish_meeting" not in fake.names()
    dlg = page._last_confirm                             # noqa: SLF001
    assert dlg is not None and dlg.body_text() == FINISH_CONFIRM_BODY
    assert "再也传不上来" in dlg.body_text() and "补传本机录音并生成复盘" in dlg.body_text()
    assert dlg._ok.text() == "仍然生成"                    # noqa: SLF001
    assert dlg._cancel.isDefault()                       # noqa: SLF001 - 危险动作：缺省在「取消」
    same = confirm_dialog(None, "finish")                # Win7 排查脚本建的那扇，同一份字
    assert same.body_text() == FINISH_CONFIRM_BODY
    same.deleteLater()


def test_busy_note_hung_on_the_list_is_dropped_when_the_result_lands_on_the_detail() -> None:
    """C21：在列表上点了「复制纪要」，中途点开了那一场——结果说在详情上，列表上那句「正在取纪要」
    也得有人摘，不许一直转、压住之后的错。"""
    page, fake = _loaded()
    fake.delay["minutes_text"] = 0.5
    fake.started["minutes_text"] = threading.Event()
    page.copy_minutes(11)
    assert page.list_state().is_loading()
    assert _spin(lambda: fake.started["minutes_text"].is_set())
    page.open_meeting(11)
    assert page.wait_idle(5000)
    assert page.detail_state().message() == present.MINUTES_COPIED
    page.show_list()
    assert not page.list_state().is_loading()
    assert "正在取纪要" not in page.list_state().message()


def test_a_login_error_is_not_hidden_behind_a_busy_note() -> None:
    """C21：列表上挂着一句还在下载的「正在……」，这时列表读回来要登录——让位给这个错（它带「去设置登录」）。"""
    page, fake = _loaded()
    fake.delay["minutes_text"] = 1.5
    page.copy_minutes(11)
    assert page.list_state().is_loading()
    fake.list_error = BrainError("expired", EXPIRED_MSG, status=401)
    page.refresh()
    assert _spin(lambda: page.list_state().action_text() == "去设置登录", 1.2), \
        page.list_state().message()


def test_two_todos_that_both_fail_are_both_put_back() -> None:
    """C22：接连勾两条待办、都没存上，写完那次详情重取也没成——两条都要放回去。按「场」判最新的话，
    先勾的那条回来时不算这一场最新的写，就一直显示已勾，服务器上其实没改。"""
    fake = FakeClient()
    cards = list(DETAIL_11["cards"]) + [{"id": 505, "meeting_id": 11, "kind": "todo",
                                          "title": "量尺寸", "resolved": False}]
    fake.details[11] = dict(DETAIL_11, cards=cards)
    page, fake = _loaded(fake)
    d = _open(page, 11)
    fake.card_error = BrainError("offline", "连不上明言大脑服务器（x），请检查网络后重试。")
    fake.detail_error = BrainError("offline", "连不上明言大脑服务器（x），请检查网络后重试。")
    d.todo_box(501).click()
    d.todo_box(505).click()
    assert d.todo_box(501).isChecked() and d.todo_box(505).isChecked()
    assert page.wait_idle(5000)
    assert ("set_card", 11, 501, True) in fake.calls and ("set_card", 11, 505, True) in fake.calls
    assert not d.todo_box(501).isChecked()
    assert not d.todo_box(505).isChecked()
    assert page.detail_state().message().startswith("待办没改成：")


def test_poll_timeout_note_goes_away_when_polling_restarts_or_the_meeting_finishes() -> None:
    """C23：盯满时限停下后离开再回来，轮询重开了，详情不许还说「先停下」；那一场转完了也不许还说
    「转写还没完成」。"""
    fake = FakeClient()
    fake.detail_queue[13] = [_base(13, status="transcribing", customer_id=None, customer_name=None)]
    page, fake = _loaded(fake)
    page.show()
    _open(page, 13)
    assert page.poll_active()
    page._poll_since = time.monotonic() - 10 ** 6       # noqa: SLF001
    page._poll_tick()                                   # noqa: SLF001
    assert "先停下" in page.detail_state().message()
    page.on_leave()
    page.on_enter()
    assert page.wait_idle(5000)
    assert page.poll_active()
    assert "先停下" not in page.detail_state().message()
    # 又盯满一次，然后那一场转完了（写完后的重取、身份回来后的重取走的就是这条）
    page._poll_since = time.monotonic() - 10 ** 6       # noqa: SLF001
    page._poll_tick()                                   # noqa: SLF001
    assert "转写还没完成" in page.detail_state().message()
    fake.detail_queue[13] = [dict(DETAIL_11, id=13, title="转完了", share_state="private")]
    page._load_detail(quiet=True)                       # noqa: SLF001
    assert page.wait_idle(5000)
    assert page.detail_widget().status_text() == "已复盘"
    assert "转写还没完成" not in page.detail_state().message()
    page.hide()


def test_detail_refresh_refetches_transcript_and_attachments() -> None:
    """C24：人点「重新取这一场」，转写与补充资料在当前页签重取（手机上重新生成了、新传了资料）；
    轮询那条路照旧不重取。"""
    page, fake = _loaded()
    d = _open(page, 11, "outline")
    assert _spin(lambda: d.transcript_state() == "ok")
    page.wait_idle(3000)
    assert fake.names().count("get_transcript") == 1
    page._detail_refresh.click()                        # noqa: SLF001 - 「重新取这一场」
    assert page.wait_idle(5000)
    assert _spin(lambda: d.transcript_state() == "ok")
    page.wait_idle(3000)
    assert fake.names().count("get_transcript") == 2
    page._load_detail(quiet=True)                       # noqa: SLF001 - 轮询走的这条
    assert page.wait_idle(5000)
    assert fake.names().count("get_transcript") == 2
    d.set_tab("attachments")
    assert _spin(lambda: d.attachments_state() == "ok")
    page.wait_idle(3000)
    assert fake.names().count("list_attachments") == 1
    page._detail_refresh.click()                        # noqa: SLF001
    assert page.wait_idle(5000)
    assert _spin(lambda: d.attachments_state() == "ok")
    page.wait_idle(3000)
    assert fake.names().count("list_attachments") == 2


def test_status_change_on_the_same_meeting_refetches_the_transcript() -> None:
    """C24：同一场状态变了（复盘失败 → 手机上重新生成成了），第一次取的转写不再作数，重取。"""
    fake = FakeClient()
    fake.detail_queue[11] = [dict(DETAIL_11, status="failed", fail_reason="转写失败")]
    page, fake = _loaded(fake)
    d = _open(page, 11, "outline")
    assert _spin(lambda: d.transcript_state() == "ok")
    page.wait_idle(3000)
    assert fake.names().count("get_transcript") == 1
    fake.detail_queue[11] = [dict(DETAIL_11)]
    page._load_detail(quiet=True)                       # noqa: SLF001 - 轮询 / 写后重取
    assert page.wait_idle(5000)
    assert d.status_text() == "已复盘" and d.current_tab() == "outline"
    assert _spin(lambda: fake.names().count("get_transcript") == 2)
    page.wait_idle(3000)


def test_a_meeting_deleted_on_the_phone_stops_the_poll_and_says_so() -> None:
    """C25：开着的那一场在手机上被删了，详情读回 404——不再当它在转写，轮询停下，说清楚。"""
    page, fake = _loaded()
    page.show()
    _open(page, 13)
    assert page.poll_active()
    fake.summaries = [s for s in fake.summaries if s["id"] != 13]
    fake.total -= 1
    page._poll_tick()                                   # noqa: SLF001
    assert page.wait_idle(5000)
    assert "这一场已经不在了，可能在手机上删掉了" in page.detail_state().message()
    assert not page.poll_active()
    n = fake.names().count("get_meeting")
    page._poll_tick()                                   # noqa: SLF001
    page.wait_idle(3000)
    assert fake.names().count("get_meeting") == n
    page.hide()


def test_load_more_clicked_during_a_full_reload_waits_for_it(monkeypatch) -> None:
    """C26：整页读取（刷新）还在路上时点「加载更多」——那一页先回来、整页读取后回来，就用旧条数把刚拼上的
    那一页整个换掉。现在等整页读取回来再接着取，等的时候键灰着、说在等什么。"""
    _small_pages(monkeypatch)
    page, fake = _loaded(_six_meetings())
    assert _ids(page) == [6, 5, 4]
    fake.slow_offsets[0] = 0.6
    fake.started["list_meetings"] = threading.Event()
    page.refresh()
    assert _spin(lambda: fake.started["list_meetings"].is_set())
    more = page.list_widget().more_button()
    more.click()
    waiting = (more.isEnabled(), more.toolTip())        # 等的时候：灰着、说在等什么
    assert page.wait_idle(8000)
    assert _ids(page) == [6, 5, 4, 3, 2, 1]
    offsets = [c[3] for c in _list_calls(fake)]
    assert offsets[-2:] == [0, 3]                       # 加载更多排在整页读取回来之后
    assert not waiting[0] and "正在刷新" in waiting[1], waiting


def test_opening_an_attachment_twice_downloads_it_once(tmp_path, monkeypatch) -> None:
    """C27：资料的「打开」连点两下只下一次（两个线程写同一份缓存，先下完的那个会报一句磁盘的假话）。"""
    from bll import files_open

    opened: List[Path] = []
    monkeypatch.setattr(files_open, "open_file", lambda p: (opened.append(Path(p)), (True, "ok"))[1])
    page, fake = _loaded(tmp_path=tmp_path)
    d = _open(page, 11, "attachments")
    assert _spin(lambda: d.attachments_state() == "ok")
    page.wait_idle(3000)
    fake.delay["download_attachment"] = 0.4
    btn = next(b for b in d.findChildren(QPushButton) if b.text() == "打开" and b.isVisibleTo(d))
    btn.click()
    btn.click()
    assert page.detail_state().is_loading()
    assert page.detail_state().message().startswith("正在下载资料")
    assert page.wait_idle(5000)
    assert fake.names().count("download_attachment") == 1
    assert len(opened) == 1
    assert page.detail_state().message().startswith("已用电脑上的程序打开资料")


def test_purpose_outside_the_list_is_plain_in_the_message(monkeypatch) -> None:
    """C30：清单外的目的（服务器上存的原值）选中后，说给人听的那一句先过 plain()；发出去的仍是原值。"""
    from tests.test_plain_text_ui import _offenders

    raw = "✅ **工程回访**"
    monkeypatch.setattr(ChoiceDialog, "choose", staticmethod(lambda *a, **k: raw))
    page, fake = _loaded()
    _open(page, 11)
    page.run_info_action("purpose")
    assert page.wait_idle(5000)
    assert ("patch_meeting", 11, {"visit_purpose": raw}) in fake.calls
    msg = page.detail_state().message()
    assert "目的已改成「工程回访」" in msg and not _offenders([("状态条", msg)]), msg


def test_window_hooks_fetch_once_and_keep_a_result_said_while_away() -> None:
    """C8 / C37 / C38：壳层把页拎进单独窗口（当时不是当前页）补调 `on_enter(None)`，关窗放回栈里补调
    `on_leave()`。进门取一次、不重复取；写的结果在人不在的时候回来，下一次进页接着说，不被当成上一趟的
    旧话摘掉；再下一趟才摘。"""
    page, fake = _page()
    page.on_enter(None)                                 # 从别的页开窗：页面从没进过门
    assert page.wait_idle(5000)
    assert fake.names().count("list_meetings") == 1
    assert page.list_widget().card_for(14) is not None
    fake.delay["delete_meeting"] = 0.3
    page.delete(14)                                     # 窗里删一场，删的途中关窗
    page.on_leave()
    assert page.wait_idle(5000)
    assert ("delete_meeting", 14) in fake.calls
    assert fake.names().count("list_meetings") == 1     # 人不在了，写完不重取
    assert not page.poll_active()
    page.on_enter(None)
    assert page.wait_idle(5000)
    assert fake.names().count("list_meetings") == 2     # 进门取一次
    assert page.list_state().message() == "已删除这场录音。"
    assert page.list_widget().card_for(14) is None
    page.on_leave()
    page.on_enter(None)
    assert page.wait_idle(5000)
    assert fake.names().count("list_meetings") == 3
    assert page.list_state().message() != "已删除这场录音。"


# ── 第三轮（核验者复现出来的两条新毛病 + 一个边角）─────────────────────────────

def test_quiet_head_refresh_rereads_the_tail_when_the_head_cannot_explain_the_total(monkeypatch) -> None:
    """C1 修法带出来的：手上超过 500 场时安静重取只取头 500 场，排在后面、没重读的那一截里要是有场在手机上
    删了，头那一段看不出来，总数却变了。原先照样只换头、把新总数记下，人再点「加载更多」按错位的 offset
    拼上——删掉的那几场还挂着，真存在的同样多场一场都列不出，条数还恰好对得上（R1#2 那种静默跳行）。
    现在头那一段解释不了总数的变化（新录的、删掉的都算上还对不上），就在同一趟里把后面的也分段重读一遍。"""
    from bll.brain.client import MEETINGS_LIMIT_MAX

    _small_pages(monkeypatch, 300)
    page, fake = _page(_many(700))
    page.status_chips().set_value("transcribing")        # 只看取数，不摆卡
    page.on_enter()
    assert page.wait_idle(8000)
    page.list_widget().more_button().click()
    assert page.wait_idle(8000)
    assert _ids(page) == list(range(700, 100, -1))       # 600 场
    # 手机上删了没重读的那一截里的 10 场（150…141）
    fake.summaries = [s for s in fake.summaries if not 141 <= s["id"] <= 150]
    fake.total = 690
    fake.calls.clear()
    page.refresh()
    assert page.wait_idle(8000)
    calls = _list_calls(fake)
    assert all(c[2] <= MEETINGS_LIMIT_MAX for c in calls), calls
    assert page.list_state().last_error() is None, page.list_state().message()
    want = [i for i in range(700, 0, -1) if not 141 <= i <= 150]
    assert _ids(page) == want[:600], _ids(page)[-15:]    # 删掉的不再挂着；多出来的位置由后面的补上
    assert page.count_text() == "690"
    page.list_widget().more_button().click()
    assert page.wait_idle(8000)
    assert _ids(page) == want                            # 100…91 一场不少
    assert page.list_widget().more_button().isHidden()
    # 头那一段解释得了的（手机上新录了一场）：只取头那一段，一次请求
    fake.summaries.insert(0, _base(701, started_at="2026-09-24 09:00:00", title="刚录的"))
    fake.total = 691
    fake.calls.clear()
    page.refresh()
    assert page.wait_idle(8000)
    assert _list_calls(fake) == [("list_meetings", None, MEETINGS_LIMIT_MAX, 0)]
    assert _ids(page) == [701] + want
    # 新录一场、同时后面删一场：总数没变，可头那一段多了一场——解释不了，照样整段重读
    fake.summaries.insert(0, _base(702, started_at="2026-09-24 10:00:00", title="又录的"))
    fake.summaries = [s for s in fake.summaries if s["id"] != 60]
    fake.calls.clear()
    page.refresh()
    assert page.wait_idle(8000)
    assert len(_list_calls(fake)) == 2
    assert _ids(page) == [702, 701] + [i for i in want if i != 60]
    assert page.count_text() == "691"


def test_opening_a_meeting_that_never_existed_says_it_was_not_fetched() -> None:
    """C25 修法带出来的：「这一场已经不在了」只对手上有过这一场的说。第一次打开就读回「记录不存在」
    （AI、跳转带了个错的编号）照原来的说法：哪一场没取回来、为什么，并给「重试」。"""
    from activity.meetings_activity import DETAIL_GONE_TEXT

    page, fake = _loaded()
    _open(page, 999)
    msg = page.detail_state().message()
    assert DETAIL_GONE_TEXT not in msg
    assert msg.startswith("记录 #999 没取回来：") and "记录不存在" in msg, msg
    assert page.detail_state().action_text() == "重试"
    assert page._detail_gone is False                   # noqa: SLF001


def test_a_result_said_while_away_survives_coming_back_to_an_empty_list() -> None:
    """C38 的边角：人不在的时候删掉的正好是列表里最后一场，回来时手上一场都没有，进门那次取数不是安静的
    ——原先顺手把「已删除这场录音。」也清掉了，状态条只剩「还没有你录的记录」。这一趟接着说，下一趟再摘。"""
    fake = FakeClient()
    fake.summaries = [_base(14, status="failed", fail_reason="音频太短")]
    fake.total = 1
    page, fake = _loaded(fake)
    assert _ids(page) == [14]
    fake.delay["delete_meeting"] = 0.3
    page.delete(14)
    page.on_leave()
    assert page.wait_idle(5000)
    assert ("delete_meeting", 14) in fake.calls
    page.on_enter(None)
    assert page.wait_idle(5000)
    assert _ids(page) == []
    assert page.list_state().message() == "已删除这场录音。"
    page.on_leave()
    page.on_enter(None)
    assert page.wait_idle(5000)
    assert page.list_state().message() == EMPTY_TEXT


def test_finish_confirm_names_the_phone_button_the_same_way_as_the_detail() -> None:
    """确认窗与详情上那句说明点的是同一颗手机上的键，引号写法一致（界面上的键名一律「」）。"""
    from activity.meetings_activity import FINISH_CONFIRM_BODY
    from ui.widgets.brain.visit_detail import STOPPED_CAN_FINISH

    label = "「补传本机录音并生成复盘」"
    assert label in FINISH_CONFIRM_BODY and label in STOPPED_CAN_FINISH


def test_the_poll_expired_message_names_the_refresh_button_by_its_real_name() -> None:
    """轮询到点那句「稍后点「刷新」再看」点的名要和那颗键的读屏名一样（2026-09-26 复核：
    键原先叫「刷新会话记录」，人照着「刷新」去找找不到）。键是图标键，名在读屏名里，
    悬停是「刷新：一句说明」。"""
    import re

    page = MeetingsActivity()
    try:
        btn = page._refresh_btn                                             # noqa: SLF001
        assert btn.accessibleName() == "刷新"
        assert btn.toolTip().startswith("刷新：")
        src = (ROOT / "activity" / "meetings_activity.py").read_text(encoding="utf-8")
        named = re.findall(r"点「([^」]+)」再看", src)
        assert named, "那句提示不在了？找不到「点「X」再看」这个写法"
        assert set(named) == {btn.accessibleName()}, named
    finally:
        page.close()
