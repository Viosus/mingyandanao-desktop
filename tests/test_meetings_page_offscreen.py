# -*- coding: utf-8 -*-
"""「会话记录」页（activity/meetings_activity.py）离屏测：假 client，一次都不连服务器（2026-09-25 P8a）。

照 spec §12 `test_visits_page_offscreen` 那一行逐项写，外加：断网时说原因不说「还没有」、
空列表上的「···」菜单不抛。

2026-09-27 第二轮 S7（P8b）补上当时没做的三组，逐条对着设计稿的验收项：
- 上传录音：建场 → 上传 seq 0 → 提交、预检零请求、「停止」与收拾空记录、同一时间一段、
  上传中的那一场动作一律拒、传成了不把人拽回来；
- 重新生成复盘：闸在客户端（状态 / 存放 / 笔记）、确认框、失败场先看转写、200 + failed 是失败、
  超时说「不确定」并重读、409 原话；
- 团队共享：只给管理员摆、非管理员零请求、分页、403 原话无重试、只读纯文字、跟着客户筛、换账号清空。
假 client 的上传能用 `upload_gate`（一个 Event）卡住：卡着时每 10 毫秒看一次 `cancel()`，造「正在传」。

2026-09-27 S7 复核之后（文件末尾一段）：修过的每一条都先在修之前的代码上红过；只补用例的那几条
（进度刷新留「停止」、写在保存时不重新生成、连点只发一次、只存手机的场、团队 403 无重试、管理员判据本身、
上传结果不拽人、不预挂客户筛选、停掉的空记录不摆回去）逐条拿源码变异核过能逮住。假 client 多了三样：
`gated_progress`（卡着时也报进度）、`upload_ignores_cancel`（请求体已经发完那一刻）、团队共享列表的
limit 跟服务器一样超过 200 回 400。

2026-09-27 S7 二次复核之后（文件最末一段）：行为上的修正每条都先拿修之前的页面代码跑过、是红的
（按住从发出去那一刻记状态、请求没出去不算不确定、按住按账号记、退出要问、停止之后换那句话、登出时的上传、
团队共享不缩水……）；只补钉子的四条（列表 / 详情各自放开按住、换账号时晚到的建场与查转写）拿源码变异核过能逮住。

2026-09-27 S7 三次复核之后（文件最末一段）：留下的话盖不住没取回来、登录回来只留结果、正在重新生成时改目的、
重新生成只作废开着的那一场、「加载更多」重试成了摘掉旧错、先登出再换账号带走上一个账号的结果、停止之后卡片与详情换说法、
筛着上传先不筛、`focus: upload` 不在 apply_params 里弹窗、结果说在人眼前那一处——每条都拿「只撤掉那一处修正」的源码变异
跑过、是红的；下限那条（#201）换成配置收得下的值，页面那一道下限删了会红。

2026-09-27 S7 四次复核之后（文件最末一段）：录音其实在服务器上时不说「没传成」、重新生成的结果在登录失效期间回来、
登出那一刻正说着的结果不被顶掉、手上有记录时登录回来摘掉「上传不了」、播放录音写出缓存文件夹——五条都先在修之前的
代码上跑过、是红的。

2026-09-27 S7 五次复核之后（文件最末一段）：登录着的时候没成的那一句（上传 kept / deleted、重新生成 409，列表与详情上）
也记成结果——人不在的时候说的，随后登出、登录回来、换账号、人不在时登录也没了，都不被身份失效那句顶掉；它按错误摆的
「去设置登录」登录着的时候照样在，同一个人登录回来才摘。把记法换回四格（源码变异）时没成的 17 格全红、成了的照绿；
登录回来那一路换回只认身份失效那句时，摘键那条红。

2026-09-28 铁律 12（界面上不写提示）之后改钉的几处：「去设置登录」那颗键没了——上面几段说「连「去设置登录」」
的用例现在看 `_login_error_shown`（摆着的错是要登录的那种、且没有键）；灰着的键悬停只剩名字（图标键）或
什么都没有；确认框只剩问题 + 不可逆那半句；结果与状态说明只说事实，不接「点「X」」「过几分钟刷新」「在手机上……」。
**闸一道没动**：按住（同一场不跑两轮）、上传中拒动作、同一时间一段、停止之后作废，钉它们的断言一条没放松。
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
from activity import meetings_activity as ma  # noqa: E402
from activity.meetings_activity import (  # noqa: E402
    FINISH_DONE,
    NO_MEETINGS_TEXT,
    MeetingsActivity,
)
from bll.brain import audio_sniff, meeting_flow, present  # noqa: E402
from bll.brain import upload as brain_upload  # noqa: E402
from bll.brain.errors import CANCELLED_MSG, EXPIRED_MSG, TIMEOUT_MSG, BrainError  # noqa: E402
from bll.brain import errors as brain_errors  # noqa: E402
from bll.brain.models import (  # noqa: E402
    ArchiveDetail,
    ArchivePage,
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
from tests.probes_brain import (  # noqa: E402
    action_button,
    attachments_state,
    bar_text,
    current_scope,
    customer_filter,
    detail_widget,
    head_link,
    list_widget,
    minutes_button,
    play_button,
    poll_active,
    scroll_area,
    scroll_value,
    set_scroll_value,
    status_chips,
    team_detail_widget,
    team_items,
    team_list_widget,
    team_state,
    todo_box,
    transcript_button,
    transcript_state,
    trigger_action,
    upload_button,
    uploading_ids,
    view_tabs,
)
from tests import probes_shell as ps  # noqa: E402
from tests import probes_brain as pb  # noqa: E402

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
        # ---- 2026-09-27 S7：上传录音 / 重新生成复盘 / 团队共享 ----
        #: 取详情、删除时带的等待秒数（上传失败收拾空记录只等 10 秒）：(方法, 编号, timeout)
        self.timeouts: List[tuple] = []
        #: 新建出来的那一场的编号
        self.next_id = 90
        self.create_error: Any = None
        #: 上传一律抛这个错；`upload_arrived` 为真时先把 has_audio 置上再抛（录音其实到了）
        self.upload_error: Any = None
        self.upload_arrived = False
        #: 置了就卡住上传，直到 set()；卡着时每 10 毫秒看一次 cancel()，为真就抛 cancelled
        self.upload_gate: Any = None
        #: 卡着的时候也照真上传那样报进度（每 10 毫秒一次；空 = 不报，缺省）：钉「进度一刷新，停止键不能没」
        self.gated_progress = ""
        #: True：卡着的时候不看 cancel()（造「请求体已经发完、只差服务器回话」那一刻按了停 / 退出）
        self.upload_ignores_cancel = False
        self.finish_error: Any = None
        self.rerun_error: Any = None
        self.rerun_result: Any = None
        #: 各场的转写（没给的回 SEGMENTS）
        self.transcripts: Dict[int, list] = {}
        self.archive_items: List[dict] = []
        #: 团队共享的总数（None = 按条目数算）
        self.archive_total: Any = None
        self.archive_error: Any = None
        self.archive_details: Dict[int, dict] = {}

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

    def get_meeting(self, mid, timeout=None):
        self.calls.append(("get_meeting", mid))
        self.timeouts.append(("get_meeting", mid, timeout))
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
        self._hit("get_transcript")
        return [Segment.from_api(x) for x in self.transcripts.get(mid, SEGMENTS)]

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

    def delete_meeting(self, mid, timeout=None):
        self.calls.append(("delete_meeting", mid))
        self.timeouts.append(("delete_meeting", mid, timeout))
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
        if self.finish_error is not None:
            raise self.finish_error
        self._touch_summary(mid, {"status": "transcribing"})
        return "transcribing"

    # ---- 上传录音 / 重新生成复盘（2026-09-27 S7）----

    def create_meeting(self, **kw):
        self.calls.append(("create_meeting", {k: v for k, v in kw.items() if v is not None}))
        if self.create_error is not None:
            raise self.create_error
        mid = self.next_id
        self.next_id += 1
        row = _base(mid, mode=kw.get("mode"), segment_kind=kw.get("segment_kind"), status="recording",
                    share_state="private", has_audio=False, audio_sha256=None,
                    started_at="2026-09-27 09:00:00", ended_at=None, customer_id=None,
                    customer_name=None, contact_id=None, contact_name=None, visit_purpose=None,
                    conversation_kind=None, title=None)
        self.summaries.insert(0, row)
        self.total += 1
        return MeetingDetail.from_api(dict(row))

    def upload_audio(self, mid, path, *, chunk_seq=0, cancel=None, progress=None):
        self.calls.append(("upload_audio", mid, path, chunk_seq))
        self._hit("upload_audio")
        gate = self.upload_gate
        if gate is not None:
            while not gate.is_set():
                if not self.upload_ignores_cancel and cancel is not None and cancel():
                    raise BrainError("cancelled", CANCELLED_MSG)
                if self.gated_progress and progress is not None:
                    progress(self.gated_progress)
                time.sleep(0.01)
        if self.upload_error is not None:
            if self.upload_arrived:
                self._touch_summary(mid, {"has_audio": True})
            raise self.upload_error
        self._touch_summary(mid, {"has_audio": True})
        if progress is not None:
            progress("正在上传录音（1 MB / 2 MB）")
        return {"ok": True, "received_chunks": 1, "share_state": "private"}

    def rerun_debrief(self, mid, use_attachments=True):
        self.calls.append(("rerun_debrief", mid, use_attachments))
        self._hit("rerun_debrief")
        if self.rerun_error is not None:
            raise self.rerun_error
        if self.rerun_result is not None:
            d = dict(self.rerun_result)
        else:
            d = dict(self.details.get(mid) or next(s for s in self.summaries if s["id"] == mid))
            d.update(status="analyzed", fail_reason=None)
        self.details[mid] = d
        self._touch_summary(mid, d)
        return MeetingDetail.from_api(dict(d))

    # ---- 团队共享（archive）----

    def list_archive(self, customer_id=None, date_from=None, date_to=None, limit=None, offset=0):
        self.calls.append(("list_archive", {"customer_id": customer_id, "limit": limit,
                                            "offset": offset}))
        if self.archive_error is not None:
            raise self.archive_error
        # 跟真服务器一样校验（`routers/archive.py` 的 `_LIMIT_MAX`：一次最多 200 场，超了回 400）
        if limit is not None and not 1 <= int(limit) <= 200:
            raise BrainError("invalid", "limit 须为 1 到 200 之间的整数", status=400)
        rows = [dict(x) for x in self.archive_items
                if customer_id is None or x.get("customer_id") == customer_id]
        page = rows[offset:offset + (limit or 50)]
        total = len(rows) if self.archive_total is None else self.archive_total
        self._hit("list_archive")
        return ArchivePage.from_api({"items": page, "total": total})

    def get_archive(self, mid):
        self.calls.append(("get_archive", mid))
        if self.archive_error is not None:
            raise self.archive_error
        d = self.archive_details.get(mid)
        if d is None:
            raise BrainError("not_found", "这场共享记录不存在", status=404)
        return ArchiveDetail.from_api(dict(d))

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
    assert pb.wait_idle(page, 5000)
    return page, fake


def _spin(cond, timeout_s: float = 5.0) -> bool:
    end = time.time() + timeout_s
    while time.time() < end:
        _app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return cond()


def _login_error_shown(panel) -> bool:
    """状态条上摆着的是「要登录」那种错：只说原因、不摆键（2026-09-28 铁律 12 起没有「去设置登录」了——
    原先这些用例拿「键上写着去设置登录」当记号，现在看摆着的错是不是要登录的那种、且没有键）。"""
    err = panel.last_error()
    return panel.action_text() == "" and bool(getattr(err, "needs_login", False))


def _open(page, mid: int, tab: str = ""):
    page.open_meeting(mid, tab)
    assert pb.wait_idle(page, 5000)
    return detail_widget(page)


def _navigations(page) -> list:
    got: list = []
    page.navigate.connect(lambda key, params: got.append((key, params)))
    return got


# ── 这一版要说实话的三条 ──────────────────────────────────────────────────

def test_blocked_network_shows_the_reason_not_an_empty_list() -> None:
    """conftest 把网断了（「测试不联网」）：页面建起来 on_enter，说的是断网原因，不是「还没有」。"""
    page = MeetingsActivity()
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    msg = pb.list_state(page).message()
    assert "测试不联网" in msg
    assert "还没有" not in msg
    assert list_widget(page).cards() == []
    assert page.count_text() == ""                 # 列不出就不写数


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
    assert pb.wait_idle(page, 5000)
    assert "测试不联网" in pb.detail_state(page).message()


# ── 列表 ──────────────────────────────────────────────────────────────────

def test_list_cards_month_headers_nesting_and_orphans() -> None:
    page, fake = _loaded()
    lst = list_widget(page)
    months = pb.month_headers(lst)
    expected = []
    for s in SUMMARIES:
        if s.get("parent_meeting_id") in (None, 99):
            mk = present.month_key(s["started_at"])
            if mk not in expected:
                expected.append(mk)
    assert months == expected
    order = [(c.mid(), c.depth()) for c in lst.cards()]
    assert order.index((12, 1)) == order.index((11, 0)) + 1          # 电话子记录挂在现场那场下
    orphan = pb.card_for(lst, 18)
    assert orphan.depth() == 0 and "电话录音（挂在记录 #99 之下）" in orphan._meta.text()  # noqa: SLF001
    assert page.count_text() == "20"


def test_card_shows_topic_title_status_and_bar() -> None:
    page, fake = _loaded()
    lst = list_widget(page)
    c11 = pb.card_for(lst, 11)
    assert pb.title_text(c11) == "幕墙玻璃报价与交期"
    assert "山东冠鲁" in pb.sub_text(c11) and "2026-09-23 10:36" in pb.sub_text(c11)
    assert c11.status_text() == "已复盘"
    assert bar_text(c11) == "录音时长：约 8 分 16 秒"
    assert c11._topics.texts() == ["超白钢化", "交期"]                # noqa: SLF001
    assert "报价跟进" in pb.tag_texts(c11) and "生意洽谈" in pb.tag_texts(c11)
    assert c11.when_text() == "9月23日 10:36 录音"
    # 没主题的用客户名，没关联客户的写「未关联客户」
    assert pb.title_text(pb.card_for(lst, 13)) == "未关联客户"
    # 转写中那一行只说进度（手机端原文后半句「完成后自动更新」是说明，铁律 12）
    from ui.widgets.brain.visit_list import TRANSCRIBING_LINE
    assert pb.card_for(lst, 13).note_text() == TRANSCRIBING_LINE
    assert pb.card_for(lst, 14).note_text() == "音频太短，没法转写"
    # 笔记：状态说法换一套，有「笔记」标签，没有播放条
    note = pb.card_for(lst, 15)
    assert note.status_text() == "已整理" and "笔记" in pb.tag_texts(note)
    assert play_button(note) is None and note.when_text().endswith("记下")
    # 只存手机：播放条说录音在哪（数据）；播放键灰着，悬停只剩名字（2026-09-28 铁律 12：灰着不说为什么）
    local = pb.card_for(lst, 17)
    assert local.status_text() == "只存手机，未上传"
    assert bar_text(local) == "录音还在手机上，没传到云端"
    assert not play_button(local).isEnabled() and play_button(local).toolTip() == "播放录音"
    # 纪要 / 转写两颗键：没复盘完灰着，不挂悬停
    c13 = pb.card_for(lst, 13)
    assert not minutes_button(c13).isEnabled() and minutes_button(c13).toolTip() == ""
    assert not transcript_button(c13).isEnabled() and transcript_button(c13).toolTip() == ""


def test_status_filter_and_client_search() -> None:
    page, fake = _loaded()
    lst = list_widget(page)
    status_chips(page).click("transcribing")
    assert [c.mid() for c in lst.cards()] == [13]
    status_chips(page).click("")
    pb.search_box(page).setText("冠鲁")
    shown = {c.mid() for c in lst.cards()}
    assert 11 in shown and 13 not in shown
    # 原先这里挂一行「只在已加载的 8 场里搜；更早的先点「加载更多」」（说明，2026-09-28 铁律 12 删）
    assert page._hint.isHidden() or page._hint.text() == ""     # noqa: SLF001
    pb.search_box(page).setText("根本没有这个词")
    assert lst.cards() == []
    assert pb.list_state(page).message() == "没有符合筛选条件的记录。"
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
    assert pb.more_button(list_widget(page)).isHidden()
    # 一页 3 场：先列出前 3 场，「加载更多」接着取第 4 场起，服务器上没变就直接拼上
    _small_pages(monkeypatch)
    page2, fake2 = _loaded(_six_meetings())
    assert _ids(page2) == [6, 5, 4]
    more = pb.more_button(list_widget(page2))
    assert not more.isHidden() and more.text() == "加载更多（共 6 场）"
    more.click()
    assert pb.wait_idle(page2, 5000)
    assert fake2.calls[-1] == ("list_meetings", None, 3, 3)
    assert fake2.names().count("list_meetings") == 2              # 接得上：不整段重取
    assert _ids(page2) == [6, 5, 4, 3, 2, 1]
    assert pb.more_button(list_widget(page2)).isHidden()


def test_empty_list_says_empty_only_after_a_real_answer() -> None:
    fake = FakeClient()
    fake.summaries = []
    fake.total = 0
    page, fake = _loaded(fake)
    assert pb.list_state(page).message() == NO_MEETINGS_TEXT


def test_offline_error_is_never_worded_as_empty() -> None:
    fake = FakeClient()
    fake.list_error = BrainError("offline", "连不上明言大脑服务器（106.15.230.133），请检查网络后重试。")
    page, fake = _loaded(fake)
    msg = pb.list_state(page).message()
    assert msg.startswith("会话记录没取回来：连不上") and "还没有" not in msg
    assert pb.list_state(page).action_text() == "重试"


def test_login_error_says_why_without_a_jump() -> None:
    """登录过期：只说原因，不摆「去设置登录」（2026-09-28 铁律 12：只为指路的跳转键删了），也不重试。"""
    fake = FakeClient()
    fake.list_error = BrainError("expired", "明言大脑那边说登录已经过期了。")
    page, fake = _loaded(fake)
    got = _navigations(page)
    assert pb.list_state(page).message().endswith("明言大脑那边说登录已经过期了。")
    assert pb.list_state(page).action_text() == ""
    trigger_action(pb.list_state(page))
    assert got == []


def test_customer_filter_param_filters_on_the_server() -> None:
    page, fake = _page()
    said = page.apply_params({"customer_id": 1, "customer_name": "山东冠鲁"})
    assert "山东冠鲁" in said
    assert pb.wait_idle(page, 5000)
    assert ("list_meetings", 1) == fake.calls[-1][:2]
    assert customer_filter(page) == (1, "山东冠鲁")
    page.clear_customer_filter()
    assert pb.wait_idle(page, 5000)
    assert fake.calls[-1][:2] == ("list_meetings", None)


def test_keyword_and_meeting_params() -> None:
    page, fake = _loaded()
    said = page.apply_params({"keyword": "冠鲁"})
    assert "冠鲁" in said and pb.search_box(page).text() == "冠鲁"
    said = page.apply_params({"meeting_id": 11, "tab": "outline"})
    assert said == "正在打开记录 #11……"
    assert pb.wait_idle(page, 5000)
    assert pb.current_view(page) == "detail" and detail_widget(page).current_tab() == "outline"


# ── 详情 ──────────────────────────────────────────────────────────────────

def test_detail_renders_every_block_from_a_contract_shaped_fixture() -> None:
    from tests.test_plain_text_ui import _offenders
    from ui.widgets.brain.visit_detail import TAB_LABELS

    page, fake = _loaded()
    d = _open(page, 11)
    assert [TAB_LABELS[k] for k in d._tab_keys] == ["复盘", "纲要与转写", "补充资料"]  # noqa: SLF001
    assert d.current_tab() == "review"
    titles = d.section_titles()
    # 2026-11-16 跟手机 v0.30：「会后待办」那一节在详情里叫「待跟进」，承诺单列「我方承诺」（不再挂在纪要的「定下的事」里）
    for t in ("纪要", "关系线索", "高亮时刻", "成交信号", "待跟进", "我方承诺", "订单信息核对", "复盘点评",
              "过程提醒"):
        assert t in titles, t
    assert titles.index("待跟进") < titles.index("我方承诺") < titles.index("高亮时刻") < titles.index("关系线索")
    texts = pb.visible_texts(d)
    joined = "\n".join(texts)
    for piece in ("幕墙玻璃报价与交期", "记录 #11", "录音 2026-09-23 10:36", "联系人 王总",
                  "报价跟进", "生意洽谈", "本场信息",
                  "录音中有 1 通来电或语音通话", "「9 月底交货」",
                  "03:12", "「老王的儿子今年高考」", "「交期能不能提前」",
                  "「370 可以接受」", "发报价单", "原话：「回去把报价发我」", "时间要求：明天",
                  "玻璃明细", "明细 1 · 6+12A+6 超白钢化中空", "1200 × 2400 mm · 12 片 · 加工：磨边",
                  "370 元/㎡", "19000 元", "录单前检查", "【缺漏】交货地址没说", "【风险】账期没谈",
                  "资料不全：交货地址", "（本节暂无内容）", "【异议】嫌贵", "客户确认用超白"):
        assert piece in joined, piece
    assert "未提供" in texts                             # 没谈到的写「未提供」
    assert "重新生成复盘" in joined                       # 2026-09-27 S7：已复盘的场摆这颗键
    # 2026-09-28 铁律 12：名字不带括号里的用法、数据的来历不接下一步（「可回听」「请回听核实」「仅供参考」）
    for gone in ("可回听", "请回听核实", "仅供参考", "位置见转写全文"):
        assert gone not in joined, gone
    # 2026-10-15 界面上不说 AI 怎么干的活：「（AI 判定）」「AI 整理，未对上原话」不摆了
    for gone in ("（AI 判定）", "AI 整理", "未对上原话"):
        assert gone not in joined, gone
    assert not _offenders([("详情", t) for t in texts]), _offenders([("详情", t) for t in texts])
    # 过程提醒里不再重复录单前检查列过的缺漏 / 风险
    alerts_idx = texts.index("过程提醒")
    assert "【缺漏】交货地址没说" not in texts[alerts_idx:]


def test_transcript_is_fetched_only_when_its_tab_is_first_opened() -> None:
    page, fake = _loaded()
    d = _open(page, 11)
    assert "get_transcript" not in fake.names()
    assert d.set_tab("outline")
    assert _spin(lambda: transcript_state(d) == "ok")
    pb.wait_idle(page, 3000)
    assert fake.names().count("get_transcript") == 1
    joined = "\n".join(pb.visible_texts(d))
    # 2026-10-15 界面上不说 AI 怎么干的活：「说话人角色由 AI 推断」那一行与说话人后面的「（AI 推断）」都不摆了
    assert "AI" not in joined
    assert "销售" in joined and "客户" in joined
    assert "第 01:30 起有一通电话（约 1 分钟），现场录音中断" in joined
    assert "本场章节" in joined and "00:00–01:00　寒暄" in joined
    d.set_tab("review")
    d.set_tab("outline")
    pb.wait_idle(page, 2000)
    assert fake.names().count("get_transcript") == 1                # 不重取


def test_tab_and_scroll_are_kept_on_refresh() -> None:
    page, fake = _loaded()
    page.resize(900, 500)
    page.show()
    d = _open(page, 11)
    # 复盘页签很长：滚到中间，刷新（轮询就是走这条）之后还停在那儿
    assert _spin(lambda: scroll_area(d).verticalScrollBar().maximum() > 300, 3.0)
    set_scroll_value(d, 300)
    page.refresh()
    assert pb.wait_idle(page, 5000)
    _spin(lambda: False, 0.2)
    assert d.current_tab() == "review" and scroll_value(d) == 300
    # 换到纲要与转写：刷新之后页签不跳回复盘，转写也不重取
    d.set_tab("outline")
    assert _spin(lambda: transcript_state(d) == "ok")
    pb.wait_idle(page, 3000)
    page.refresh()
    assert pb.wait_idle(page, 5000)
    assert d.current_tab() == "outline"
    assert fake.names().count("get_meeting") == 3 and fake.names().count("get_transcript") == 1
    page.hide()


def test_poll_starts_when_something_transcribes_and_stops_on_leave() -> None:
    page, fake = _page()
    page.show()
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    assert poll_active(page)                           # 13 在转写中
    page.on_leave()
    assert not poll_active(page)
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    assert poll_active(page)
    page.hide()
    assert not poll_active(page)


def test_poll_updates_a_transcribing_detail_in_place() -> None:
    fake = FakeClient()
    working = _base(13, status="transcribing", customer_id=None, customer_name=None)
    done = dict(DETAIL_11, id=13, title="转完了", share_state="private")
    fake.detail_queue[13] = [working, done]
    page, fake = _loaded(fake)
    page.show()
    d = _open(page, 13)
    assert d.status_text() == "转写中" and d._tab_keys == ()          # noqa: SLF001
    from ui.widgets.brain.visit_detail import TRANSCRIBING_TEXT
    assert TRANSCRIBING_TEXT in pb.visible_texts(d)          # 进度（不接「本页会自动刷新」那种说明）
    page._poll_tick()                                   # noqa: SLF001 - 等不了 8 秒，直接敲一下
    assert pb.wait_idle(page, 5000)
    assert d.status_text() == "已复盘" and d._tab_keys == ("review", "outline", "attachments")  # noqa: SLF001
    page.hide()


def test_delete_409_shows_the_server_text_verbatim() -> None:
    fake = FakeClient()
    fake.delete_error = BrainError("conflict", "这场已经共享给运营了，先撤回共享再删", status=409)
    page, fake = _loaded(fake)
    _open(page, 11)
    page.delete(11)
    assert pb.wait_idle(page, 5000)
    assert "这场已经共享给运营了，先撤回共享再删" in pb.detail_state(page).message()
    assert pb.current_view(page) == "detail"
    assert pb.card_for(list_widget(page), 11) is not None


def test_delete_from_the_card_menu_removes_the_card() -> None:
    page, fake = _loaded()
    menu = page.show_card_menu(14)
    act = next(a for a in menu.actions() if a.text() == "删除这场录音")
    act.trigger()
    assert pb.wait_idle(page, 5000)
    assert ("delete_meeting", 14) in fake.calls
    assert pb.card_for(list_widget(page), 14) is None
    assert pb.list_state(page).message() == "已删除这场录音。"
    assert page.count_text() == "19"


def test_delete_asks_first_and_does_nothing_when_not_confirmed() -> None:
    page, fake = _loaded()
    page._confirm_dialogs = True                        # noqa: SLF001 - 确认框只建不弹 = 没确认
    page.delete(14)
    assert pb.wait_idle(page, 3000)
    assert "delete_meeting" not in fake.names()
    assert page._last_confirm is not None               # noqa: SLF001
    assert "删掉这场录音" in ps.body_text(page._last_confirm)  # noqa: SLF001


def test_play_disabled_and_a_forced_play_says_why(tmp_path) -> None:
    """播放键灰着、悬停只剩名字（2026-09-28 铁律 12：灰着不说为什么）；「生成复盘」灰着不挂悬停；
    硬点（键盘 / AI 那条路）不下载，把原因当结果说在状态条上。"""
    fake = FakeClient()
    fake.details[16] = _base(16, status="stopped", has_audio=False)
    page, fake = _loaded(fake, tmp_path=tmp_path)
    d = _open(page, 16)
    play = action_button(d, "播放录音")
    assert not play.isEnabled() and play.toolTip() == "播放录音"
    fin = action_button(d, "生成复盘")
    assert not fin.isHidden() and not fin.isEnabled() and fin.toolTip() == ""
    page.play(16)
    assert "download_audio" not in fake.names()
    assert "云端没有这场的录音" in pb.detail_state(page).message()


def test_play_success_downloads_then_calls_open_file(tmp_path, monkeypatch) -> None:
    from bll import files_open

    opened = []
    monkeypatch.setattr(files_open, "open_file", lambda p: (opened.append(Path(p)), (True, "ok"))[1])
    page, fake = _loaded(tmp_path=tmp_path)
    d = _open(page, 11)
    action_button(d, "播放录音").click()
    assert pb.wait_idle(page, 5000)
    assert ("download_audio", 11, "ab" * 32) in fake.calls
    assert opened and opened[0].name == "11_ab.m4a"
    assert pb.detail_state(page).message().startswith("已用电脑上的播放器打开录音")


def test_copy_minutes_puts_plain_text_on_the_clipboard() -> None:
    page, fake = _loaded()
    d = _open(page, 11)
    action_button(d, "复制纪要").click()
    assert pb.wait_idle(page, 5000)
    text = QGuiApplication.clipboard().text()
    for bad in ("##", "**", "- [ ]", "[x]", "✅"):
        assert bad not in text, bad
    assert "（未完成）发报价" in text and "（已完成）量尺寸" in text and "交期 9 月底" in text
    assert pb.detail_state(page).message() == ma.MINUTES_COPIED_TEXT == "纪要已复制。"


def test_copy_minutes_is_disabled_until_analyzed() -> None:
    """没复盘完：复制键与菜单那一项都灰着，不说为什么（铁律 12）；硬调只说结果与原因。"""
    page, fake = _loaded()
    d = _open(page, 13)
    btn = action_button(d, "复制纪要")
    assert not btn.isEnabled() and btn.toolTip() == "复制纪要"          # 图标键：悬停就是名字
    menu = page.show_card_menu(13)
    copy = next(a for a in menu.actions() if a.text() == "复制纪要")
    assert not copy.isEnabled() and copy.toolTip() == "复制纪要"
    page.copy_minutes(13)
    assert pb.detail_state(page).message() == ma.MINUTES_NOT_READY_TEXT


def test_finish_only_for_stopped_with_audio() -> None:
    page, fake = _loaded()
    d = _open(page, 11)
    assert action_button(d, "生成复盘").isHidden()
    d = _open(page, 16)
    fin = action_button(d, "生成复盘")
    assert not fin.isHidden() and fin.isEnabled()
    fin.click()
    assert pb.wait_idle(page, 5000)
    assert ("finish_meeting", 16) in fake.calls
    assert pb.detail_state(page).message() == FINISH_DONE


# ── 本场信息 ──────────────────────────────────────────────────────────────

def test_info_dialog_builds_offline_and_greys_out() -> None:
    """「本场信息」不联网就建得出来；没挂客户时联系人那一行、只存手机时共享那一行灰着——
    灰着不说为什么（2026-09-28 铁律 12，原先悬停写「先关联客户」「回手机上传」）。"""
    no_customer = _base(13, customer_id=None, customer_name=None, contact_id=None, contact_name=None,
                        share_state="local")
    dlg = VisitInfoDialog(None, no_customer)
    contact = dlg.button("contact")
    assert not contact.isEnabled() and contact.toolTip() == ""
    assert dlg._values.get("customer", "") == "未关联"                # noqa: SLF001
    share = dlg.button("share")
    assert not share.isEnabled() and share.toolTip() == ""
    assert "删除这场录音" in [b.text() for b in dlg.findChildren(QPushButton)]
    assert not [w for w in dlg.findChildren(QLabel) if "真删" in w.text()]   # 删除键下那行说明删了
    dlg.pick("contact")                                 # 置灰的那一项不收
    assert dlg.chosen_action() == ""
    dlg.reject()
    ok = VisitInfoDialog(None, MeetingDetail.from_api(DETAIL_11))
    assert ok.button("contact").isEnabled() and ok._values.get("contact", "") == "王总"  # noqa: SLF001
    assert ok.button("share").text() == "撤回共享"
    assert ok._values.get("kind", "") == "生意洽谈"                  # noqa: SLF001 - 2026-10-15 不接「（AI 判定）」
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
    assert pb.wait_idle(page, 5000)
    assert ("patch_meeting", 11, {"visit_purpose": "需求洽谈"}) in fake.calls
    msg = pb.detail_state(page).message()
    # 只说结果（2026-09-28 铁律 12：原先接「要按新的来就点「重新生成复盘」」；2026-10-15 起
    # 「复盘没有跟着重算」那条尾巴也删了）
    assert msg == "目的已改成「需求洽谈」。"
    assert "「重新生成复盘」" not in msg
    assert seen["kw"]["current"] == "报价跟进" and seen["kw"]["clear_text"] == "清除标注"
    assert "需求洽谈" in seen["options"]
    assert any("需求洽谈" in t for t in pb.visible_texts(detail_widget(page)))


def test_info_kind_clear_hands_back_to_ai(monkeypatch) -> None:
    seen = {}

    def fake_choose(parent, title, options, **kw):
        seen["kw"] = kw
        return ChoiceDialog.CLEAR

    monkeypatch.setattr(ChoiceDialog, "choose", staticmethod(fake_choose))
    page, fake = _loaded()
    _open(page, 11)
    page.run_info_action("kind")
    assert pb.wait_idle(page, 5000)
    assert ("patch_meeting", 11, {"conversation_kind": None}) in fake.calls
    # 键上只是名字（铁律 12：原先是「清除（交回 AI 判定）」，括号里那半句是说明）；
    # 点完之后那句结果只说清除了（2026-10-15：不说 AI 怎么干的活）
    assert seen["kw"]["clear_text"] == ma.KIND_CLEAR_LABEL == "清除"
    assert pb.detail_state(page).message() == "对话性质已清除。"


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
    assert pb.wait_idle(page, 5000)
    assert ("patch_meeting", 11, {"customer_id": 2}) in fake.calls
    assert pb.detail_state(page).message() == "已关联到「金昌达」。"
    page.run_info_action("contact")
    assert pb.wait_idle(page, 5000)
    assert ("get_customer", 2) in fake.calls
    assert (6, "李工 · 技术负责人") in options_seen
    assert ("patch_meeting", 11, {"contact_id": 6}) in fake.calls


def test_contact_needs_a_customer_first() -> None:
    page, fake = _loaded()
    _open(page, 13)
    page.run_info_action("contact")
    assert "get_customer" not in fake.names()
    assert pb.detail_state(page).message() == "没有关联客户，指定不了联系人。"   # 结果 + 原因


def test_share_toggle_writes_and_says_so() -> None:
    page, fake = _loaded()
    _open(page, 11)
    page.run_info_action("share")
    assert pb.wait_idle(page, 5000)
    assert ("set_share", 11, False) in fake.calls
    assert pb.detail_state(page).message() == present.UNSHARED_DONE


def test_build_customer_entry_navigates_with_the_meeting_id() -> None:
    fake = FakeClient()
    fake.details[13] = dict(DETAIL_11, id=13, customer_id=None, customer_name=None,
                            facts={"customer_name": "金昌达"})
    page, fake = _loaded(fake)
    got = _navigations(page)
    d = _open(page, 13)
    btn = next(b for b in d.findChildren(QPushButton) if b.text() == "建档并关联")
    assert "录音里提到客户「金昌达」，还没有建档关联。" in pb.visible_texts(d)
    btn.click()
    assert got == [("customers", {"focus": "new", "name": "金昌达", "link_meeting_id": 13})]


def test_todo_toggle_reverts_when_the_server_says_no() -> None:
    fake = FakeClient()
    fake.card_error = BrainError("offline", "连不上明言大脑服务器（x），请检查网络后重试。")
    page, fake = _loaded(fake)
    d = _open(page, 11)
    box = todo_box(d, 501)
    box.click()
    assert box.isChecked()
    assert pb.wait_idle(page, 5000)
    assert ("set_card", 11, 501, True) in fake.calls
    assert not todo_box(d, 501).isChecked()
    assert pb.detail_state(page).message().startswith("待办没改成：")


def test_note_detail_has_note_tabs_and_no_player() -> None:
    fake = FakeClient()
    fake.details[15] = _base(15, mode="note", title="客户想要三层中空", has_audio=False,
                             note_text="**客户**想要三层中空 ✅")
    page, fake = _loaded(fake)
    d = _open(page, 15)
    from ui.widgets.brain.visit_detail import TAB_LABELS
    assert [TAB_LABELS[k] for k in d._tab_keys] == ["笔记", "补充资料"]  # noqa: SLF001
    assert action_button(d, "播放录音").isHidden()
    texts = pb.visible_texts(d)
    assert "笔记原文" in texts and "客户想要三层中空" in texts
    assert any(t.startswith("记于 ") or "记于 " in t for t in texts)


def test_attachments_tab_lists_and_opens(tmp_path, monkeypatch) -> None:
    from bll import files_open

    opened = []
    monkeypatch.setattr(files_open, "open_file", lambda p: (opened.append(Path(p)), (True, "ok"))[1])
    page, fake = _loaded(tmp_path=tmp_path)
    d = _open(page, 11, "attachments")
    assert d.current_tab() == "attachments"
    assert _spin(lambda: attachments_state(d) == "ok")
    pb.wait_idle(page, 3000)
    joined = "\n".join(pb.visible_texts(d))
    assert "料单.xlsx" in joined and "Excel · 20 KB · 料单 · 已提取 1234 字" in joined
    btn = next(b for b in d.findChildren(QPushButton) if b.text() == "打开" and b.isVisibleTo(d))
    btn.click()
    assert pb.wait_idle(page, 5000)
    assert ("download_attachment", 71, "料单.xlsx") in fake.calls
    assert opened and opened[0].name == "71_料单.xlsx"


def test_back_to_list_and_open_from_card_buttons() -> None:
    page, fake = _loaded()
    card = pb.card_for(list_widget(page), 11)
    transcript_button(card).click()
    assert pb.wait_idle(page, 5000)
    assert pb.current_view(page) == "detail" and detail_widget(page).current_tab() == "outline"
    page.show_list()
    assert pb.current_view(page) == "list"


def test_account_change_clears_everything(session) -> None:
    """真换了账号（两个账号名都不为空、并且不同）：清空全部数据。"""
    page, fake = _loaded()
    _open(page, 11)
    assert page.items()
    page.on_leave()
    session["v"] = ("tok-C", "sales02", "")
    page.on_identity_changed()
    assert pb.current_view(page) == "list" and page.items() == []
    assert detail_widget(page).meeting() is None
    assert list_widget(page).cards() == []


#: 服务器来的脏文本：emoji + Markdown + HTML（R3#5 / R3#6）
DIRTY = "✅ **重点** <b>b</b>"


def _dirty_labels(root) -> list:
    """root 底下正在摆脏数据的标签：(objectName, 是不是纯文字格式, 字)。当场取值——卡片重摆后旧标签就删了。"""
    return [(lab.objectName(), lab.textFormat() == Qt.TextFormat.PlainText, lab.text())
            for lab in root.findChildren(QLabel) if "重点" in lab.text()]


def test_whole_page_text_is_plain(monkeypatch) -> None:
    """列表 + 详情（三个页签）+ 本场信息小窗 + 菜单，外加团队共享的列表与一场的总结
    （2026-09-27 S7），全部过铁律 5 的扫描。

    主题与客户名喂的是脏数据（emoji、`**`、`<b>`）：界面上不许出现违规字符，
    显示服务器文字的标签一律按纯文字摆（`<b>` 不许被当成加粗渲染）。
    团队共享的总结正文在 QPlainTextEdit 里，`_visible_texts` 不读它的正文，单独加一段扫。
    """
    from tests.test_plain_text_ui import _offenders, _visible_texts

    monkeypatch.setattr(MeetingsActivity, "_detect_admin", lambda self: True)
    fake = FakeClient()
    for s in fake.summaries:
        s["title"] = DIRTY
        if s.get("customer_name"):
            s["customer_name"] = DIRTY
    fake.details[11] = dict(DETAIL_11, title=DIRTY, customer_name=DIRTY, contact_name=DIRTY)
    fake.archive_items = [_archive(7, title=DIRTY, customer_name=DIRTY, tags=[DIRTY, "交期"],
                                   salesperson_username=DIRTY)]
    fake.archive_details[7] = {"item": fake.archive_items[0], "summary_text": DIRTY_SUMMARY,
                               "audio_url": "/api/meetings/7/audio"}
    page, fake = _loaded(fake)
    page.apply_params({"customer_id": 1, "customer_name": DIRTY})
    assert pb.wait_idle(page, 5000)
    found = _visible_texts(page)
    shown = _dirty_labels(page)
    d = _open(page, 11)
    for tab in ("review", "outline", "attachments"):
        d.set_tab(tab)
        pb.wait_idle(page, 3000)
        _app.processEvents()
        found += [("详情", t) for t in pb.visible_texts(d)]
    found += _visible_texts(page)
    shown += _dirty_labels(page)
    dlg = VisitInfoDialog(None, d.meeting())
    found += _visible_texts(dlg)
    shown += _dirty_labels(dlg)
    dlg.reject()
    menu = page.show_card_menu(11)
    found += [("菜单", a.text()) for a in menu.actions()] + [("菜单", a.toolTip()) for a in menu.actions()]
    # 团队共享：列表（客户筛选跟着过去）与一场的总结
    page.show_list()
    page.show_view("team")
    assert pb.wait_idle(page, 5000)
    assert pb.card_for(team_list_widget(page), 7) is not None
    found += _visible_texts(page)
    shown += _dirty_labels(page)
    page.open_archive(7)
    assert pb.wait_idle(page, 5000)
    view = team_detail_widget(page)
    assert view.detail() is not None
    found += _visible_texts(page) + [("总结", view.summary_text())]
    shown += _dirty_labels(page)
    assert not _offenders(found), "\n".join(_offenders(found))
    assert any("<b>" in t for _w, t in found)           # 脏数据确实摆上去了（照原样当字显示）
    names = {name for name, _plain, _text in shown}
    for name in ("visitCardTitle", "visitCardSub", "visitDetailTitle", "visitFilterNote",
                 "visitInfoValue", "archiveCardTitle"):
        assert name in names, name
    rich = [(name, text) for name, is_plain, text in shown if not is_plain]
    assert not rich, rich


def test_fresh_page_text_is_plain_before_any_load() -> None:
    from tests.test_plain_text_ui import _offenders, _visible_texts

    page = MeetingsActivity()
    assert not _offenders(_visible_texts(page)), _offenders(_visible_texts(page))
    assert pb.list_state(page).isHidden()                 # 没查过的事不下结论


def test_poll_refresh_with_nothing_changed_keeps_the_same_cards() -> None:
    page, fake = _loaded()
    before = pb.card_for(list_widget(page), 11)
    page.refresh()
    assert pb.wait_idle(page, 5000)
    assert pb.card_for(list_widget(page), 11) is before     # 没变就不整排重建（悬停、焦点不跳）
    fake.summaries[0] = dict(fake.summaries[0], status="failed", fail_reason="重跑失败")
    page.refresh()
    assert pb.wait_idle(page, 5000)
    assert pb.card_for(list_widget(page), 11) is not before
    assert pb.card_for(list_widget(page), 11).status_text() == "失败"


def test_poll_gives_up_after_the_configured_minutes_and_says_so() -> None:
    page, fake = _page()
    page.show()
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    assert poll_active(page)
    page._poll_since = time.monotonic() - 10 ** 6       # noqa: SLF001 - 假装已经盯了很久
    page._poll_tick()                                   # noqa: SLF001
    assert not poll_active(page)
    assert "先停下" in pb.list_state(page).message() and "刷新" in pb.list_state(page).message()
    page.refresh()                                      # 人点了刷新：重新盯
    assert pb.wait_idle(page, 5000)
    assert poll_active(page)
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
    assert pb.wait_idle(page, 5000)
    page.open_meeting(11, "outline")
    assert pb.wait_idle(page, 5000)
    win._go("settings")                                 # noqa: SLF001
    win.refresh_identity()
    win._go("meetings")                                 # noqa: SLF001
    assert pb.wait_idle(page, 5000)
    assert pb.current_view(page) == "detail" and detail_widget(page).meeting() is not None
    assert detail_widget(page).current_tab() == "outline"


def test_identity_hook_does_nothing_when_the_account_is_the_same(session) -> None:
    """C1：设置页每次露面都调 `on_identity_changed`；账号一字没改就什么都不动（开着的那一场、客户筛选都在）。"""
    page, fake = _page()
    page.on_enter({"customer_id": 1, "customer_name": "山东冠鲁"})
    assert pb.wait_idle(page, 5000)
    _open(page, 11, "outline")
    page.on_leave()
    n = len(fake.calls)
    page.on_identity_changed()
    assert len(fake.calls) == n                         # 不清空、不重取
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    assert pb.current_view(page) == "detail" and detail_widget(page).meeting() is not None
    assert customer_filter(page) == (1, "山东冠鲁")
    assert detail_widget(page).current_tab() == "outline"


def test_identity_loss_keeps_the_data_and_says_why(session) -> None:
    """C1：本机身份失效（账号名为空）不是换了账号：数据留着，说出原因；同一个人登录回来接着用。"""
    page, fake = _loaded()
    _open(page, 11)
    session["v"] = ("", "", "离线太久了，需要回连一次公司账号服务。")
    page.on_identity_changed()
    assert page.items() and pb.current_view(page) == "detail"
    assert detail_widget(page).meeting() is not None
    for panel in (pb.detail_state(page), pb.list_state(page)):
        assert "离线太久了" in panel.message() and "没有清掉" in panel.message()
        assert _login_error_shown(panel)
    # 没登录时离开再回来：照样不清
    page.on_leave()
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    assert page.items() and pb.current_view(page) == "detail"
    session["v"] = ("tok-B", "sales01", "")             # 同一个人重新登录回来
    n = fake.names().count("list_meetings")
    page.on_identity_changed()
    assert pb.wait_idle(page, 5000)
    assert fake.names().count("list_meetings") == n + 1  # 接着取
    assert page.items() and pb.current_view(page) == "detail"
    assert "离线太久了" not in pb.detail_state(page).message()
    assert "离线太久了" not in pb.list_state(page).message()


def test_a_stale_list_read_does_not_bring_back_a_deleted_meeting() -> None:
    """C2：删之前发出去的（安静）列表读取后回来，不许把刚删掉的那一场摆回去。"""
    page, fake = _loaded()
    assert pb.card_for(list_widget(page), 14) is not None
    fake.started["list_meetings"] = threading.Event()
    fake.delay["list_meetings"] = 0.6
    page.refresh()
    assert _spin(lambda: fake.started["list_meetings"].is_set())
    page.delete(14)
    assert pb.wait_idle(page, 8000)
    assert ("delete_meeting", 14) in fake.calls
    assert 14 not in [m.id for m in page.items()]
    assert pb.card_for(list_widget(page), 14) is None
    assert pb.list_state(page).message() == "已删除这场录音。"
    assert page.count_text() == "19"


def test_a_deleted_meeting_stays_hidden_while_the_server_still_lists_it() -> None:
    """C2：服务器那边还没收拾干净、列表里照样回这一场——本地的已删名单挡着，不摆回去。"""
    fake = FakeClient()
    fake.keep_after_delete = True
    page, fake = _loaded(fake)
    page.delete(14)
    assert pb.wait_idle(page, 5000)
    assert fake.names().count("list_meetings") == 2     # 删完安静地重取了一次
    assert pb.card_for(list_widget(page), 14) is None
    page.refresh()
    assert pb.wait_idle(page, 5000)
    assert pb.card_for(list_widget(page), 14) is None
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
    assert pb.wait_idle(page, 8000)
    assert detail_widget(page).meeting().customer_id == 2
    assert [m.customer_id for m in page.items() if m.id == 11] == [2]
    assert pb.detail_state(page).message() == "已关联到「金昌达」。"


def test_out_of_order_patch_responses_keep_the_newest() -> None:
    """C3（R2#4 复现二）：连着改两次，先发的那次后回来——它不是最新的，不上屏；最后摆的是两处都改过的样子。"""
    page, fake = _loaded()
    _open(page, 11)
    fake.started["patch_meeting"] = threading.Event()
    fake.patch_delay["visit_purpose"] = 0.6
    page._patch(11, "目的", "目的已改成「需求洽谈」。", visit_purpose="需求洽谈")  # noqa: SLF001
    assert _spin(lambda: fake.started["patch_meeting"].is_set())
    page._patch(11, "对话性质", "对话性质已改成「人情往来」。", conversation_kind="social")  # noqa: SLF001
    assert pb.wait_idle(page, 8000)
    m = detail_widget(page).meeting()
    assert _kind_of(m) == "social" and m.visit_purpose == "需求洽谈"
    item = next(x for x in page.items() if x.id == 11)
    assert _kind_of(item) == "social"


def test_contact_pick_busy_clears_when_the_result_is_dropped() -> None:
    """C4：挑联系人那一次在路上时离开页面，结果因代次作废——「正在取联系人」不许一直挂着。"""
    page, fake = _loaded()
    _open(page, 11)
    fake.delay["get_customer"] = 0.4
    page.run_info_action("contact", 11)
    assert pb.detail_state(page).is_loading()
    page.on_leave()
    assert pb.wait_idle(page, 5000)
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    assert not pb.detail_state(page).is_loading()
    assert "联系人" not in pb.detail_state(page).message()


def test_poll_stops_after_a_login_error_and_resumes_after_a_good_read() -> None:
    """C5：轮询收到 401（要登录）就停，不再一直打；重新取成了再接着盯。"""
    page, fake = _page()
    page.show()
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    assert poll_active(page)
    fake.list_error = BrainError("expired", EXPIRED_MSG, status=401)
    page._poll_tick()                                   # noqa: SLF001
    assert pb.wait_idle(page, 3000)
    assert not poll_active(page)
    n = fake.names().count("list_meetings")
    for _ in range(3):
        page._poll_tick()                               # noqa: SLF001
        pb.wait_idle(page, 2000)
    assert fake.names().count("list_meetings") == n
    assert _login_error_shown(pb.list_state(page))
    fake.list_error = None
    page.refresh()
    assert pb.wait_idle(page, 5000)
    assert poll_active(page)
    page.hide()


def test_poll_keeps_going_through_a_timeout() -> None:
    """C5：超时、连不上是临时的，轮询接着盯。"""
    page, fake = _page()
    page.show()
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    fake.list_error = BrainError("timeout", TIMEOUT_MSG)
    page._poll_tick()                                   # noqa: SLF001
    assert pb.wait_idle(page, 3000)
    assert poll_active(page)
    page.hide()


def test_poll_restarts_after_leaving_and_coming_back() -> None:
    """C6：盯满时限停下后离开再回来——重新计时、恢复轮询（不许一声不响地停着）。"""
    page, fake = _page()
    page.show()
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    page._poll_since = time.monotonic() - 10 ** 6       # noqa: SLF001
    page._poll_tick()                                   # noqa: SLF001
    assert not poll_active(page)
    page.on_leave()
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    assert poll_active(page)
    page.hide()


def test_keyword_while_offline_says_the_list_did_not_come_back() -> None:
    """C7：断网时收到关键词，不许说「列表还在取」。"""
    page = MeetingsActivity()
    said = page.on_enter({"keyword": "冠鲁"})
    assert pb.wait_idle(page, 5000)
    assert "列表还在取" not in said
    assert said.startswith("列表没取回来：测试不联网") and "关键词「冠鲁」已填好" in said
    assert pb.search_box(page).text() == "冠鲁"


def test_meeting_id_param_names_what_it_cannot_read() -> None:
    """C7：认不出的记录编号说出来；整数字符串照认。"""
    page, fake = _page()
    said = page.apply_params({"meeting_id": "abc"})
    assert "记录编号「abc」认不出" in said
    assert pb.current_view(page) == "list"
    said = page.apply_params({"meeting_id": "11"})
    assert said == "正在打开记录 #11……"
    assert pb.wait_idle(page, 5000)
    assert pb.current_view(page) == "detail" and ("get_meeting", 11) in fake.calls
    said = page.apply_params({"customer_id": "x1"})
    assert "客户编号「x1」认不出" in said


NOTICE = "已新建客户「金昌达」并把记录 #11 关联到这家"


def test_notice_with_meeting_id_opens_that_meeting_then_says_it() -> None:
    """C8：`{"meeting_id", "notice"}`（客户页建档并关联之后跳过来）：打开那一场之后，状态条上说这句话。"""
    page, fake = _page()
    said = page.on_enter({"meeting_id": 11, "notice": NOTICE})
    assert said.startswith(NOTICE)
    assert "正在打开记录 #11" in said
    assert pb.wait_idle(page, 5000)
    assert pb.current_view(page) == "detail"
    assert NOTICE in pb.detail_state(page).message()
    assert not pb.detail_state(page).isHidden()


def test_notice_without_a_meeting_shows_on_the_list_even_if_the_list_fails() -> None:
    """C8：没带 meeting_id 就说在列表的状态条上；列表没取回来也不许把这句话吃掉。"""
    page, fake = _page()
    said = page.on_enter({"notice": "✅ **" + NOTICE + "**"})
    assert NOTICE in said and "✅" not in said and "**" not in said
    assert pb.wait_idle(page, 5000)
    assert NOTICE in pb.list_state(page).message() and list_widget(page).cards()
    fake.list_error = BrainError("offline", "连不上明言大脑服务器（x），请检查网络后重试。")
    page2, fake2 = _page(fake)
    page2.on_enter({"notice": NOTICE})
    assert pb.wait_idle(page2, 5000)
    msg = pb.list_state(page2).message()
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
    msg = pb.detail_state(page).message()
    assert "料单" in msg and not _offenders([("状态条", msg)]), msg
    monkeypatch.setattr(files_open, "open_file", lambda p: (False, "no"))
    page._on_file_ready(11, path, None, "资料", "程序")  # noqa: SLF001
    msg = pb.detail_state(page).message()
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
    pb.more_button(list_widget(page)).click()
    assert pb.wait_idle(page, 5000)
    assert _ids(page) == [6, 4, 3, 2, 1]
    assert fake.calls[-1] == ("list_meetings", None, 6, 0)        # 已有 3 场 + 一页 3 场，从头取
    assert page.count_text() == "5"
    assert pb.more_button(list_widget(page)).isHidden()
    assert pb.card_for(list_widget(page), 5) is None and pb.card_for(list_widget(page), 3) is not None


def test_load_more_after_a_new_recording_refetches_instead_of_duplicating(monkeypatch) -> None:
    """R1#2 另一头：两次之间手机上新录了一场（id 7 排到最前），下一页回来与已有的重了——同样整段重取，
    不拼出重复、也不漏；本页删掉、服务器却还列着的那场（已删名单）照样滤掉。"""
    _small_pages(monkeypatch)
    fake = _six_meetings()
    fake.keep_after_delete = True                       # 服务器那边还没收拾干净
    page, fake = _loaded(fake)
    page.delete(6)
    assert pb.wait_idle(page, 5000)
    assert _ids(page) == [5, 4]                         # 重取回来 [6,5,4]，6 被本地已删名单滤掉
    fake.summaries.insert(0, _base(7, started_at="2026-09-24 09:00:00", title="刚录的"))
    fake.total += 1
    pb.more_button(list_widget(page)).click()
    assert pb.wait_idle(page, 5000)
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
    tip = pb.card_for(list_widget(page), 11)._title.toolTip()          # noqa: SLF001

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
    assert pb.wait_idle(page, 5000)
    d = _open(page, 11, "attachments")
    assert _spin(lambda: attachments_state(d) == "ok")
    pb.wait_idle(page, 3000)
    btn = next(b for b in d.findChildren(QPushButton) if b.text() == "打开" and b.isVisibleTo(d))
    btn.click()
    assert pb.wait_idle(page, 5000)
    assert opened, pb.detail_state(page).message()
    assert opened[0].suffix == ".txt" and not str(opened[0]).lower().endswith(".vbs"), opened[0]
    assert opened[0].is_file() and opened[0].read_bytes() == body
    assert "报价说明" in pb.detail_state(page).message()


def test_unsupported_attachment_says_why_without_a_retry_button() -> None:
    """资料的格式为了安全不下载（kind=unsupported）：只说原因，不摆「重试」——重试也还是不下。
    别的下载失败（连不上之类）照样给「重试」。"""
    page, fake = _loaded()
    _open(page, 11)
    page._on_file_ready(11, None, BrainError("unsupported", "这种格式不在电脑上直接打开，为安全没下载。"),  # noqa: SLF001
                        "资料", "程序", retry=lambda: None)
    assert pb.detail_state(page).message().startswith("资料没下载下来：这种格式")
    assert pb.detail_state(page).action_text() == ""
    page._on_file_ready(11, None, BrainError("offline", "连不上明言大脑服务器（x），请检查网络后重试。"),  # noqa: SLF001
                        "资料", "程序", retry=lambda: None)
    assert pb.detail_state(page).action_text() == "重试"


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
    status_chips(page).set_value("transcribing")        # 700 场一张卡都不摆（都已复盘），只看取数
    page.on_enter()
    assert pb.wait_idle(page, 8000)
    assert len(page.items()) == 300
    pb.more_button(list_widget(page)).click()
    assert pb.wait_idle(page, 8000)
    assert _ids(page) == list(range(700, 100, -1))       # 600 场
    fake.calls.clear()
    page.refresh()                                       # 人点刷新（轮询、写后重取走的是同一条）
    assert pb.wait_idle(page, 8000)
    assert _list_calls(fake) == [("list_meetings", None, MEETINGS_LIMIT_MAX, 0)]
    assert pb.list_state(page).last_error() is None, pb.list_state(page).message()
    assert _ids(page) == list(range(700, 100, -1))       # 头 500 场重读了，后面 100 场留着
    # 手机上删了头那一段里的一场：重读回来它没了，后面的照样接着
    fake.summaries = [s for s in fake.summaries if s["id"] != 650]
    fake.total = 699
    page.refresh()
    assert pb.wait_idle(page, 8000)
    assert 650 not in _ids(page) and len(_ids(page)) == 599
    assert _ids(page)[-1] == 101 and page.count_text() == "699"
    # 手机上新录了一场：「加载更多」接不上，整段重取 599 + 300 场，分两段取
    fake.summaries.insert(0, _base(701, started_at="2026-09-24 09:00:00", title="刚录的"))
    fake.total = 700
    fake.calls.clear()
    pb.more_button(list_widget(page)).click()
    assert pb.wait_idle(page, 8000)
    calls = _list_calls(fake)
    assert all(c[2] <= MEETINGS_LIMIT_MAX for c in calls), calls
    assert ("list_meetings", None, 500, 0) in calls and ("list_meetings", None, 399, 500) in calls
    assert pb.list_state(page).last_error() is None, pb.list_state(page).message()
    assert _ids(page) == [701] + [i for i in range(700, 0, -1) if i != 650]
    assert pb.more_button(list_widget(page)).isHidden()


def test_stopped_and_transcribing_meetings_cannot_be_played(tmp_path) -> None:
    """C2：只有已复盘 / 复盘失败的场能放（与手机端一致）。录音超时已停的场一放，服务器就把当时的
    半截录音固定成整场录音，手机上之后补传的那一段在生成复盘时被永久删掉。
    2026-09-28 铁律 12：键灰着、悬停只剩名字；硬点（键盘 / AI）时把原因当结果说，不接「……之后才能回放」。"""
    from bll.brain.meeting_view import PLAY_BLOCKED_STOPPED, PLAY_BLOCKED_TRANSCRIBING

    page, fake = _loaded(tmp_path=tmp_path)
    lst = list_widget(page)
    stopped = play_button(pb.card_for(lst, 16))
    assert not stopped.isEnabled()
    assert stopped.toolTip() == "播放录音"
    working = play_button(pb.card_for(lst, 13))
    assert not working.isEnabled() and working.toolTip() == "播放录音"
    assert play_button(pb.card_for(lst, 11)).isEnabled()    # 已复盘
    assert play_button(pb.card_for(lst, 14)).isEnabled()    # 复盘失败
    page.play(16)
    assert PLAY_BLOCKED_STOPPED in pb.list_state(page).message()
    page.play(13)
    assert PLAY_BLOCKED_TRANSCRIBING in pb.list_state(page).message()
    assert pb.wait_idle(page, 3000)
    assert "download_audio" not in fake.names()
    d = _open(page, 16)
    play = action_button(d, "播放录音")
    assert not play.isEnabled() and play.toolTip() == "播放录音"


def test_finish_asks_first_and_says_unsent_audio_would_be_lost() -> None:
    """C3：「生成复盘」前先问一句——手机上没传完的录音，生成之后就再也传不上来了。没确认就不发。
    2026-10-15 起确认框只留问题（不可逆那半句删了），闸照旧。"""
    from activity.meetings_activity import FINISH_CONFIRM_BODY, confirm_dialog

    page, fake = _loaded()
    d = _open(page, 16)
    page._confirm_dialogs = True                         # noqa: SLF001 - 只建不弹 = 没确认
    action_button(d, "生成复盘").click()
    assert pb.wait_idle(page, 3000)
    assert "finish_meeting" not in fake.names()
    dlg = page._last_confirm                             # noqa: SLF001
    assert dlg is not None and ps.body_text(dlg) == FINISH_CONFIRM_BODY
    assert "再也传不上来" not in ps.body_text(dlg) and "补传本机录音并生成复盘" not in ps.body_text(dlg)
    assert dlg._ok.text() == "仍然生成"                    # noqa: SLF001
    assert dlg._cancel.isDefault()                       # noqa: SLF001 - 危险动作：缺省在「取消」
    same = confirm_dialog(None, "finish")                # Win7 排查脚本建的那扇，同一份字
    assert ps.body_text(same) == FINISH_CONFIRM_BODY
    same.deleteLater()


def test_busy_note_hung_on_the_list_is_dropped_when_the_result_lands_on_the_detail() -> None:
    """C21：在列表上点了「复制纪要」，中途点开了那一场——结果说在详情上，列表上那句「正在取纪要」
    也得有人摘，不许一直转、压住之后的错。"""
    page, fake = _loaded()
    fake.delay["minutes_text"] = 0.5
    fake.started["minutes_text"] = threading.Event()
    page.copy_minutes(11)
    assert pb.list_state(page).is_loading()
    assert _spin(lambda: fake.started["minutes_text"].is_set())
    page.open_meeting(11)
    assert pb.wait_idle(page, 5000)
    assert pb.detail_state(page).message() == ma.MINUTES_COPIED_TEXT == "纪要已复制。"
    page.show_list()
    assert not pb.list_state(page).is_loading()
    assert "正在取纪要" not in pb.list_state(page).message()


def test_a_login_error_is_not_hidden_behind_a_busy_note() -> None:
    """C21：列表上挂着一句还在下载的「正在……」，这时列表读回来要登录——让位给这个错（它带「去设置登录」）。"""
    page, fake = _loaded()
    fake.delay["minutes_text"] = 1.5
    page.copy_minutes(11)
    assert pb.list_state(page).is_loading()
    fake.list_error = BrainError("expired", EXPIRED_MSG, status=401)
    page.refresh()
    assert _spin(lambda: _login_error_shown(pb.list_state(page)), 1.2), \
        pb.list_state(page).message()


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
    todo_box(d, 501).click()
    todo_box(d, 505).click()
    assert todo_box(d, 501).isChecked() and todo_box(d, 505).isChecked()
    assert pb.wait_idle(page, 5000)
    assert ("set_card", 11, 501, True) in fake.calls and ("set_card", 11, 505, True) in fake.calls
    assert not todo_box(d, 501).isChecked()
    assert not todo_box(d, 505).isChecked()
    assert pb.detail_state(page).message().startswith("待办没改成：")


def test_poll_timeout_note_goes_away_when_polling_restarts_or_the_meeting_finishes() -> None:
    """C23：盯满时限停下后离开再回来，轮询重开了，详情不许还说「先停下」；那一场转完了也不许还说
    「转写还没完成」。"""
    fake = FakeClient()
    fake.detail_queue[13] = [_base(13, status="transcribing", customer_id=None, customer_name=None)]
    page, fake = _loaded(fake)
    page.show()
    _open(page, 13)
    assert poll_active(page)
    page._poll_since = time.monotonic() - 10 ** 6       # noqa: SLF001
    page._poll_tick()                                   # noqa: SLF001
    assert "先停下" in pb.detail_state(page).message()
    page.on_leave()
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    assert poll_active(page)
    assert "先停下" not in pb.detail_state(page).message()
    # 又盯满一次，然后那一场转完了（写完后的重取、身份回来后的重取走的就是这条）
    page._poll_since = time.monotonic() - 10 ** 6       # noqa: SLF001
    page._poll_tick()                                   # noqa: SLF001
    assert "转写还没完成" in pb.detail_state(page).message()
    fake.detail_queue[13] = [dict(DETAIL_11, id=13, title="转完了", share_state="private")]
    page._load_detail(quiet=True)                       # noqa: SLF001
    assert pb.wait_idle(page, 5000)
    assert detail_widget(page).status_text() == "已复盘"
    assert "转写还没完成" not in pb.detail_state(page).message()
    page.hide()


def test_detail_refresh_refetches_transcript_and_attachments() -> None:
    """C24：人点「重新取这一场」，转写与补充资料在当前页签重取（手机上重新生成了、新传了资料）；
    轮询那条路照旧不重取。"""
    page, fake = _loaded()
    d = _open(page, 11, "outline")
    assert _spin(lambda: transcript_state(d) == "ok")
    pb.wait_idle(page, 3000)
    assert fake.names().count("get_transcript") == 1
    page._detail_refresh.click()                        # noqa: SLF001 - 「重新取这一场」
    assert pb.wait_idle(page, 5000)
    assert _spin(lambda: transcript_state(d) == "ok")
    pb.wait_idle(page, 3000)
    assert fake.names().count("get_transcript") == 2
    page._load_detail(quiet=True)                       # noqa: SLF001 - 轮询走的这条
    assert pb.wait_idle(page, 5000)
    assert fake.names().count("get_transcript") == 2
    d.set_tab("attachments")
    assert _spin(lambda: attachments_state(d) == "ok")
    pb.wait_idle(page, 3000)
    assert fake.names().count("list_attachments") == 1
    page._detail_refresh.click()                        # noqa: SLF001
    assert pb.wait_idle(page, 5000)
    assert _spin(lambda: attachments_state(d) == "ok")
    pb.wait_idle(page, 3000)
    assert fake.names().count("list_attachments") == 2


def test_status_change_on_the_same_meeting_refetches_the_transcript() -> None:
    """C24：同一场状态变了（复盘失败 → 手机上重新生成成了），第一次取的转写不再作数，重取。"""
    fake = FakeClient()
    fake.detail_queue[11] = [dict(DETAIL_11, status="failed", fail_reason="转写失败")]
    page, fake = _loaded(fake)
    d = _open(page, 11, "outline")
    assert _spin(lambda: transcript_state(d) == "ok")
    pb.wait_idle(page, 3000)
    assert fake.names().count("get_transcript") == 1
    fake.detail_queue[11] = [dict(DETAIL_11)]
    page._load_detail(quiet=True)                       # noqa: SLF001 - 轮询 / 写后重取
    assert pb.wait_idle(page, 5000)
    assert d.status_text() == "已复盘" and d.current_tab() == "outline"
    assert _spin(lambda: fake.names().count("get_transcript") == 2)
    pb.wait_idle(page, 3000)


def test_a_meeting_deleted_on_the_phone_stops_the_poll_and_says_so() -> None:
    """C25：开着的那一场在手机上被删了，详情读回 404——不再当它在转写，轮询停下，说清楚。"""
    page, fake = _loaded()
    page.show()
    _open(page, 13)
    assert poll_active(page)
    fake.summaries = [s for s in fake.summaries if s["id"] != 13]
    fake.total -= 1
    page._poll_tick()                                   # noqa: SLF001
    assert pb.wait_idle(page, 5000)
    assert ma.DETAIL_GONE_TEXT in pb.detail_state(page).message()
    assert "可能在手机上删掉了" not in pb.detail_state(page).message()       # 2026-10-15 猜的原因删了
    assert not poll_active(page)
    n = fake.names().count("get_meeting")
    page._poll_tick()                                   # noqa: SLF001
    pb.wait_idle(page, 3000)
    assert fake.names().count("get_meeting") == n
    page.hide()


def test_load_more_clicked_during_a_full_reload_waits_for_it(monkeypatch) -> None:
    """C26：整页读取（刷新）还在路上时点「加载更多」——那一页先回来、整页读取后回来，就用旧条数把刚拼上的
    那一页整个换掉。现在等整页读取回来再接着取，等的时候键灰着、键上写「正在加载……」（进度）；
    2026-09-28 铁律 12 起不再挂悬停说在等什么。"""
    _small_pages(monkeypatch)
    page, fake = _loaded(_six_meetings())
    assert _ids(page) == [6, 5, 4]
    fake.slow_offsets[0] = 0.6
    fake.started["list_meetings"] = threading.Event()
    page.refresh()
    assert _spin(lambda: fake.started["list_meetings"].is_set())
    more = pb.more_button(list_widget(page))
    more.click()
    waiting = (more.isEnabled(), more.toolTip(), more.text())   # 等的时候：灰着，键上的字是进度
    assert pb.wait_idle(page, 8000)
    assert _ids(page) == [6, 5, 4, 3, 2, 1]
    offsets = [c[3] for c in _list_calls(fake)]
    assert offsets[-2:] == [0, 3]                       # 加载更多排在整页读取回来之后
    assert not waiting[0] and waiting[1] == "" and waiting[2] == "正在加载……", waiting


def test_opening_an_attachment_twice_downloads_it_once(tmp_path, monkeypatch) -> None:
    """C27：资料的「打开」连点两下只下一次（两个线程写同一份缓存，先下完的那个会报一句磁盘的假话）。"""
    from bll import files_open

    opened: List[Path] = []
    monkeypatch.setattr(files_open, "open_file", lambda p: (opened.append(Path(p)), (True, "ok"))[1])
    page, fake = _loaded(tmp_path=tmp_path)
    d = _open(page, 11, "attachments")
    assert _spin(lambda: attachments_state(d) == "ok")
    pb.wait_idle(page, 3000)
    fake.delay["download_attachment"] = 0.4
    btn = next(b for b in d.findChildren(QPushButton) if b.text() == "打开" and b.isVisibleTo(d))
    btn.click()
    btn.click()
    assert pb.detail_state(page).is_loading()
    assert pb.detail_state(page).message().startswith("正在下载资料")
    assert pb.wait_idle(page, 5000)
    assert fake.names().count("download_attachment") == 1
    assert len(opened) == 1
    assert pb.detail_state(page).message().startswith("已用电脑上的程序打开资料")


def test_purpose_outside_the_list_is_plain_in_the_message(monkeypatch) -> None:
    """C30：清单外的目的（服务器上存的原值）选中后，说给人听的那一句先过 plain()；发出去的仍是原值。"""
    from tests.test_plain_text_ui import _offenders

    raw = "✅ **工程回访**"
    monkeypatch.setattr(ChoiceDialog, "choose", staticmethod(lambda *a, **k: raw))
    page, fake = _loaded()
    _open(page, 11)
    page.run_info_action("purpose")
    assert pb.wait_idle(page, 5000)
    assert ("patch_meeting", 11, {"visit_purpose": raw}) in fake.calls
    msg = pb.detail_state(page).message()
    assert "目的已改成「工程回访」" in msg and not _offenders([("状态条", msg)]), msg


def test_window_hooks_fetch_once_and_keep_a_result_said_while_away() -> None:
    """C8 / C37 / C38：壳层把页拎进单独窗口（当时不是当前页）补调 `on_enter(None)`，关窗放回栈里补调
    `on_leave()`。进门取一次、不重复取；写的结果在人不在的时候回来，下一次进页接着说，不被当成上一趟的
    旧话摘掉；再下一趟才摘。"""
    page, fake = _page()
    page.on_enter(None)                                 # 从别的页开窗：页面从没进过门
    assert pb.wait_idle(page, 5000)
    assert fake.names().count("list_meetings") == 1
    assert pb.card_for(list_widget(page), 14) is not None
    fake.delay["delete_meeting"] = 0.3
    page.delete(14)                                     # 窗里删一场，删的途中关窗
    page.on_leave()
    assert pb.wait_idle(page, 5000)
    assert ("delete_meeting", 14) in fake.calls
    assert fake.names().count("list_meetings") == 1     # 人不在了，写完不重取
    assert not poll_active(page)
    page.on_enter(None)
    assert pb.wait_idle(page, 5000)
    assert fake.names().count("list_meetings") == 2     # 进门取一次
    assert pb.list_state(page).message() == "已删除这场录音。"
    assert pb.card_for(list_widget(page), 14) is None
    page.on_leave()
    page.on_enter(None)
    assert pb.wait_idle(page, 5000)
    assert fake.names().count("list_meetings") == 3
    assert pb.list_state(page).message() != "已删除这场录音。"


# ── 第三轮（核验者复现出来的两条新毛病 + 一个边角）─────────────────────────────

def test_quiet_head_refresh_rereads_the_tail_when_the_head_cannot_explain_the_total(monkeypatch) -> None:
    """C1 修法带出来的：手上超过 500 场时安静重取只取头 500 场，排在后面、没重读的那一截里要是有场在手机上
    删了，头那一段看不出来，总数却变了。原先照样只换头、把新总数记下，人再点「加载更多」按错位的 offset
    拼上——删掉的那几场还挂着，真存在的同样多场一场都列不出，条数还恰好对得上（R1#2 那种静默跳行）。
    现在头那一段解释不了总数的变化（新录的、删掉的都算上还对不上），就在同一趟里把后面的也分段重读一遍。"""
    from bll.brain.client import MEETINGS_LIMIT_MAX

    _small_pages(monkeypatch, 300)
    page, fake = _page(_many(700))
    status_chips(page).set_value("transcribing")        # 只看取数，不摆卡
    page.on_enter()
    assert pb.wait_idle(page, 8000)
    pb.more_button(list_widget(page)).click()
    assert pb.wait_idle(page, 8000)
    assert _ids(page) == list(range(700, 100, -1))       # 600 场
    # 手机上删了没重读的那一截里的 10 场（150…141）
    fake.summaries = [s for s in fake.summaries if not 141 <= s["id"] <= 150]
    fake.total = 690
    fake.calls.clear()
    page.refresh()
    assert pb.wait_idle(page, 8000)
    calls = _list_calls(fake)
    assert all(c[2] <= MEETINGS_LIMIT_MAX for c in calls), calls
    assert pb.list_state(page).last_error() is None, pb.list_state(page).message()
    want = [i for i in range(700, 0, -1) if not 141 <= i <= 150]
    assert _ids(page) == want[:600], _ids(page)[-15:]    # 删掉的不再挂着；多出来的位置由后面的补上
    assert page.count_text() == "690"
    pb.more_button(list_widget(page)).click()
    assert pb.wait_idle(page, 8000)
    assert _ids(page) == want                            # 100…91 一场不少
    assert pb.more_button(list_widget(page)).isHidden()
    # 头那一段解释得了的（手机上新录了一场）：只取头那一段，一次请求
    fake.summaries.insert(0, _base(701, started_at="2026-09-24 09:00:00", title="刚录的"))
    fake.total = 691
    fake.calls.clear()
    page.refresh()
    assert pb.wait_idle(page, 8000)
    assert _list_calls(fake) == [("list_meetings", None, MEETINGS_LIMIT_MAX, 0)]
    assert _ids(page) == [701] + want
    # 新录一场、同时后面删一场：总数没变，可头那一段多了一场——解释不了，照样整段重读
    fake.summaries.insert(0, _base(702, started_at="2026-09-24 10:00:00", title="又录的"))
    fake.summaries = [s for s in fake.summaries if s["id"] != 60]
    fake.calls.clear()
    page.refresh()
    assert pb.wait_idle(page, 8000)
    assert len(_list_calls(fake)) == 2
    assert _ids(page) == [702, 701] + [i for i in want if i != 60]
    assert page.count_text() == "691"


def test_opening_a_meeting_that_never_existed_says_it_was_not_fetched() -> None:
    """C25 修法带出来的：「这一场已经不在了」只对手上有过这一场的说。第一次打开就读回「记录不存在」
    （AI、跳转带了个错的编号）照原来的说法：哪一场没取回来、为什么，并给「重试」。"""
    from activity.meetings_activity import DETAIL_GONE_TEXT

    page, fake = _loaded()
    _open(page, 999)
    msg = pb.detail_state(page).message()
    assert DETAIL_GONE_TEXT not in msg
    assert msg.startswith("记录 #999 没取回来：") and "记录不存在" in msg, msg
    assert pb.detail_state(page).action_text() == "重试"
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
    assert pb.wait_idle(page, 5000)
    assert ("delete_meeting", 14) in fake.calls
    page.on_enter(None)
    assert pb.wait_idle(page, 5000)
    assert _ids(page) == []
    assert pb.list_state(page).message() == "已删除这场录音。"
    page.on_leave()
    page.on_enter(None)
    assert pb.wait_idle(page, 5000)
    assert pb.list_state(page).message() == NO_MEETINGS_TEXT


def test_finish_confirm_is_only_the_question() -> None:
    """「生成复盘」确认框只剩问题（2026-09-28 铁律 12 删了指路；2026-10-15 用户「检查所有页面上的提醒文字，全删」
    之后不可逆那半句也删了）。三扇确认框都一样。"""
    from activity.meetings_activity import FINISH_CONFIRM_BODY

    assert FINISH_CONFIRM_BODY == ma.FINISH_CONFIRM_TITLE == "现在就生成复盘？"
    assert "再也传不上来" not in FINISH_CONFIRM_BODY
    assert "「" not in FINISH_CONFIRM_BODY and "先在手机上" not in FINISH_CONFIRM_BODY
    assert ma.DELETE_CONFIRM_BODY == "删掉这场录音？"
    assert ma.RERUN_CONFIRM_BODY == ma.RERUN_CONFIRM_TITLE == "重新生成复盘？"
    for body in (ma.DELETE_CONFIRM_BODY, ma.RERUN_CONFIRM_BODY):
        assert "找不回来" not in body and "重建" not in body and "AI" not in body


def test_the_refresh_key_is_named_by_its_name_and_the_poll_message_points_nowhere() -> None:
    """刷新键只有图标：悬停与读屏名都是「刷新」（铁律 12：不接「：一句说明」）；轮询到点那句只说停下了，
    不再说「稍后点「刷新」再看」（2026-09-26 那条「点的名要对得上」随之没有对象了）。"""
    import re

    page = MeetingsActivity()
    try:
        btn = page._refresh_btn                                             # noqa: SLF001
        assert btn.accessibleName() == "刷新" and btn.toolTip() == "刷新"
        src = (ROOT / "activity" / "meetings_activity.py").read_text(encoding="utf-8")
        assert not re.findall(r"点「([^」]+)」再看", src)
    finally:
        page.close()


# ── 2026-09-27 第二轮 S7（P8b）：上传录音 / 重新生成复盘 / 团队共享 ─────────────────────

from ui.widgets.brain.visit_detail import (  # noqa: E402
    HAS_AUDIO_TEXT,
    IMPORTED_STUCK_TEXT,
    RERUN_HELD_LINE,
)
from ui.widgets.brain.visit_list import UPLOADING_LINE  # noqa: E402

#: 团队共享总结的原文：服务器拼的 Markdown，再掺上 emoji 与 HTML（R3#5 / R3#6 那种脏数据）
DIRTY_SUMMARY = "# 记录 #7\n> 免责：AI 整理，仅供参考\n## 纪要\n- [x] 回电 ✅\n- [ ] **发报价** <b>b</b>"


def _archive(mid: int, **kw: Any) -> Dict[str, Any]:
    """团队共享列表的一项（`meeting_share.archive_item` 的形状：键是 meeting_id，不是 id）。"""
    d = {"meeting_id": mid, "started_at": "2026-09-20 10:00:00", "customer_id": 1,
         "customer_name": "山东冠鲁", "salesperson_username": "sales02", "duration_text": "3 小时",
         "has_audio": True, "summary_chars": 320, "order_ids": [],
         "shared_at": "2026-09-21 09:30:00", "title": f"共享的第 {mid} 场", "tags": ["交期"]}
    d.update(kw)
    return d


def _wav(tmp_path: Path, name: str = "录音.wav") -> str:
    """一段文件头像 wav 的「录音」（服务器只看前 16 个字节）。"""
    p = tmp_path / name
    p.write_bytes(b"RIFF" + b"\x24\x00\x00\x00" + b"WAVEfmt " + b"\x00" * 64)
    return str(p)


def _pick_kind(monkeypatch, kind: str = "phone") -> list:
    """选录音类型那扇窗替人选 `kind`，并记下它是怎么被弹的（标题、选项、说明）。"""
    seen: list = []

    def fake_choose(parent, title, options, **kw):
        seen.append((title, list(options), kw))
        return kind

    monkeypatch.setattr(ChoiceDialog, "choose", staticmethod(fake_choose))
    return seen


def _admin(monkeypatch, value: bool = True) -> dict:
    """是不是运营管理账号：`state["admin"]` 改了之后，下一次重判就按新的算。"""
    state = {"admin": value}
    monkeypatch.setattr(MeetingsActivity, "_detect_admin", lambda self: state["admin"])
    return state


def _upload_steps(fake: FakeClient) -> list:
    return [c for c in fake.calls if c[0] in ("create_meeting", "upload_audio", "finish_meeting")]


# ---- 上传录音 ----

def test_upload_flow_creates_uploads_finishes_and_opens_the_new_record(tmp_path, monkeypatch) -> None:
    seen = _pick_kind(monkeypatch, "phone")
    page, fake = _loaded()
    page.show()
    path = _wav(tmp_path)
    assert page.start_upload(path) == ma.UPLOAD_STARTED
    assert pb.wait_idle(page, 8000)
    assert _upload_steps(fake) == [("create_meeting", {"mode": "imported", "segment_kind": "phone"}),
                                   ("upload_audio", 90, path, 0), ("finish_meeting", 90)]
    assert "delete_meeting" not in fake.names()
    assert pb.list_state(page).message() == ma.UPLOAD_DONE
    assert pb.current_view(page) == "detail" and page._detail_mid == 90        # noqa: SLF001
    # 打开之后在那一场上接着说（三次复核 #17：列表那一句这时藏在后面）
    assert pb.detail_state(page).message() == ma.UPLOAD_DONE
    assert poll_active(page)                           # 新的那一场在转写中：盯着
    assert uploading_ids(page) == set() and not page.upload_running()
    assert upload_button(page).toolTip() == ma.UPLOAD_LABEL
    # 选类型那扇窗：与 Win7 排查脚本建的是同一份字
    title, options, kw = seen[0]
    assert title == ma.UPLOAD_KIND_TITLE and options == list(ma.UPLOAD_KIND_OPTIONS)
    assert kw["prompt"] == ma.UPLOAD_KIND_PROMPT and kw["note"] == "文件：录音.wav"
    dlg = ma.upload_kind_dialog(None, path)
    assert dlg.values() == ["in_person", "phone"] and dlg.labels() == ["当面谈话", "电话录音"]
    dlg.deleteLater()
    page.hide()


def test_upload_param_when_offline_says_why() -> None:
    """conftest 断了网：`focus: upload` 说原因，不弹窗、不起任务。"""
    page = MeetingsActivity()
    page._exec_dialogs = False                          # noqa: SLF001
    said = page.apply_params({"focus": "upload"})
    assert said.startswith(ma.UPLOAD_CANT_PREFIX + "测试不联网")
    assert pb.list_state(page).message().startswith(ma.UPLOAD_CANT_PREFIX + "测试不联网")
    assert not page.upload_running() and not page._tasks  # noqa: SLF001


def test_upload_precheck_refuses_bad_files_with_zero_requests(tmp_path, monkeypatch) -> None:
    from bll.brain.settings import settings_from

    seen = _pick_kind(monkeypatch)
    page, fake = _page()
    text = tmp_path / "说明.mp3"                          # 后缀像录音，文件头是文字
    text.write_text("这不是录音，是一段文字。", encoding="utf-8")
    said = page.start_upload(str(text))
    assert said == ma.UPLOAD_CANT_PREFIX + audio_sniff.UNKNOWN_FORMAT_MSG
    assert pb.list_state(page).message() == said
    empty = tmp_path / "空.wav"
    empty.write_bytes(b"")
    assert page.start_upload(str(empty)) == ma.UPLOAD_CANT_PREFIX + brain_upload.FILE_EMPTY_MSG
    gone = str(tmp_path / "不存在.wav")
    assert page.start_upload(gone) == ma.UPLOAD_CANT_PREFIX + brain_upload.FILE_MISSING_MSG
    monkeypatch.setattr(ma, "_settings", lambda: settings_from({"upload": {"max_bytes": 20}}))
    big = page.start_upload(_wav(tmp_path))
    assert big.startswith(ma.UPLOAD_CANT_PREFIX + "这个录音文件有") and "超过单次上传上限" in big
    # 没给文件、又不弹窗（测试）：照实说没选
    assert ma.UPLOAD_NO_FILE in page.apply_params({"focus": "upload"})
    assert fake.calls == [] and seen == []              # 一次请求都没发、类型窗都没弹
    assert not page.upload_running()


def test_upload_shows_a_stop_button_and_cancel_cleans_up(tmp_path, monkeypatch) -> None:
    _pick_kind(monkeypatch, "in_person")
    fake = FakeClient()
    fake.upload_gate = threading.Event()
    # 真上传每过一块就报一次进度：「停止」还挂在屏幕上的那段时间里就得有进度进来（S7 复核 34：
    # 原先的假上传只在闸门打开之后才报进度，进度把「停止」刷掉的回归照样全绿）
    fake.gated_progress = "正在上传录音（1 MB / 99 MB）"
    page, fake = _loaded(fake)
    page.start_upload(_wav(tmp_path))
    assert _spin(lambda: 90 in uploading_ids(page))
    assert page.upload_running()
    st = pb.list_state(page)
    assert st.is_loading() and st.action_text() == ma.UPLOAD_STOP_ACTION == "停止"
    assert _spin(lambda: st.message() == fake.gated_progress)
    assert st.is_loading() and st.action_text() == ma.UPLOAD_STOP_ACTION   # 进度换了字，键还在
    trigger_action(st)
    assert st.message() == ma.UPLOAD_STOPPING and st.action_text() == ""
    assert pb.wait_idle(page, 8000)
    assert ("delete_meeting", 90) in fake.calls
    assert ("delete_meeting", 90, brain_upload.CLEANUP_TIMEOUT_S) in fake.timeouts
    assert "finish_meeting" not in fake.names() and ("get_meeting", 90) not in fake.calls
    msg = st.message()
    assert msg.startswith(ma.UPLOAD_STOPPED_PREFIX) and brain_upload.CLEANED_DELETED in msg
    assert st.action_text() == ""
    assert pb.card_for(list_widget(page), 90) is None      # 删掉的那场不摆回去
    assert not page.upload_running() and uploading_ids(page) == set()


def test_upload_failure_message_names_the_cleanup(tmp_path, monkeypatch) -> None:
    _pick_kind(monkeypatch)
    too_big = "这段录音超过单次上传上限 200 MB，请把录音切成更小的片段分次上传"
    fake = FakeClient()
    fake.upload_error = BrainError("invalid", too_big, status=400)
    page, fake = _loaded(fake)
    page.start_upload(_wav(tmp_path))
    assert pb.wait_idle(page, 8000)
    msg = pb.list_state(page).message()
    assert msg.startswith(meeting_flow.UPLOAD_FAILED_PREFIX + too_big), msg
    assert brain_upload.CLEANED_DELETED in msg
    assert pb.list_state(page).action_text() == ""        # 不给重试：重传要重新选文件
    assert ("get_meeting", 90) in fake.calls and ("delete_meeting", 90) in fake.calls
    assert ("get_meeting", 90, brain_upload.CLEANUP_TIMEOUT_S) in fake.timeouts
    assert "finish_meeting" not in fake.names()
    assert pb.card_for(list_widget(page), 90) is None
    # 上传报了超时，可服务器其实收下了录音（重读 has_audio 为真）：不删，改为直接提交生成复盘
    fake2 = FakeClient()
    fake2.upload_error = BrainError("timeout", TIMEOUT_MSG)
    fake2.upload_arrived = True
    page2, fake2 = _loaded(fake2)
    page2.start_upload(_wav(tmp_path, "b.wav"))
    assert pb.wait_idle(page2, 8000)
    assert "delete_meeting" not in fake2.names() and ("finish_meeting", 90) in fake2.calls
    msg2 = pb.list_state(page2).message()
    assert brain_upload.KEPT_AUDIO_ARRIVED.format(mid=90) in msg2 and ma.UPLOAD_DONE in msg2
    assert pb.card_for(list_widget(page2), 90) is not None


def test_upload_result_does_not_pull_the_user_back(tmp_path, monkeypatch) -> None:
    _pick_kind(monkeypatch)
    fake = FakeClient()
    fake.upload_gate = threading.Event()
    page, fake = _loaded(fake)
    page.start_upload(_wav(tmp_path))
    assert _spin(lambda: 90 in uploading_ids(page))
    page.open_meeting(11)                               # 上传途中人点开了别的一场
    assert _spin(lambda: detail_widget(page).meeting() is not None)
    fake.upload_gate.set()
    assert pb.wait_idle(page, 8000)
    assert pb.current_view(page) == "detail" and page._detail_mid == 11        # noqa: SLF001
    note = page._list_note                              # noqa: SLF001 - 结果说在列表上，回去就看得到
    assert note[0] == "message" and note[1] == ma.UPLOAD_DONE


def test_uploading_record_is_marked_and_refuses_actions(tmp_path, monkeypatch) -> None:
    _pick_kind(monkeypatch)
    fake = FakeClient()
    fake.upload_gate = threading.Event()
    page, fake = _loaded(fake)
    page.start_upload(_wav(tmp_path))
    assert _spin(lambda: pb.card_for(list_widget(page), 90) is not None)   # 建好就安静地重取、摆出来
    card = pb.card_for(list_widget(page), 90)
    assert card.status_text() == "上传中" and card.is_uploading()
    menu = page.show_card_menu(90)
    acts = [a for a in menu.actions() if not a.isSeparator()]
    # 灰着不说为什么（铁律 12）：菜单不开悬停，每一项的悬停只是它的名字
    assert len(acts) == 4 and all(not a.isEnabled() and a.text().startswith(a.toolTip()) for a in acts)
    assert not menu.toolTipsVisible()
    page.delete(90)                                       # 拒的时候那一句（结果的原因）= 卡片上那一行
    assert UPLOADING_LINE in pb.list_state(page).message()
    for act in (page.play, page.finish, page.rerun):
        act(90)
        assert UPLOADING_LINE in pb.list_state(page).message()
    page.run_info_action("share", 90)
    assert UPLOADING_LINE in pb.list_state(page).message()
    for name in ("delete_meeting", "download_audio", "finish_meeting", "rerun_debrief", "set_share"):
        assert name not in fake.names(), name
    # 点进去看：详情上也标「上传中」，生成 / 删除灰着（服务器上它这会儿确实还没录音）
    page.open_meeting(90)
    assert _spin(lambda: detail_widget(page).meeting() is not None)
    d = detail_widget(page)
    assert d.is_uploading() and not action_button(d, "删除这场录音").isEnabled()
    # 抬头那两颗也灰着（复核 #38：点了页面只会回「还在上传」，别让它看着能点；铁律 12 起不说为什么）
    links = [head_link(d, "关联客户"), head_link(d, "本场信息")]
    assert all(b is not None for b in links)
    assert all(not b.isEnabled() and b.toolTip() == "" for b in links)
    fake.upload_gate.set()
    assert pb.wait_idle(page, 8000)
    assert not d.is_uploading() and uploading_ids(page) == set()
    assert d.meeting().status == "transcribing"           # 传完重读了开着的这一场
    info = head_link(d, "本场信息")                         # 传完页面放开名单，抬头当场放开
    assert info is not None and info.isEnabled() and info.toolTip() == ""
    link = head_link(d, "关联客户")
    assert link is None or link.isEnabled()


def test_a_second_upload_while_one_runs_is_refused(tmp_path, monkeypatch) -> None:
    seen = _pick_kind(monkeypatch)
    fake = FakeClient()
    fake.upload_gate = threading.Event()
    page, fake = _loaded(fake)
    assert page.start_upload(_wav(tmp_path)) == ma.UPLOAD_STARTED
    assert _spin(lambda: 90 in uploading_ids(page))
    assert upload_button(page).isEnabled() and upload_button(page).toolTip() == ma.UPLOAD_LABEL
    # 别的动作结果盖掉了「正在上传」那一句（连「停止」）；再点「上传录音」把它挂回来，不开第二段
    page._list_say("已删除这场录音。")                   # noqa: SLF001
    assert pb.list_state(page).action_text() == ""
    assert page.start_upload(_wav(tmp_path, "b.wav")) == ma.UPLOAD_ONE_AT_A_TIME
    assert pb.list_state(page).is_loading() and pb.list_state(page).action_text() == "停止"
    assert fake.names().count("create_meeting") == 1 and len(seen) == 1
    fake.upload_gate.set()
    assert pb.wait_idle(page, 8000)
    assert not page.upload_running() and upload_button(page).toolTip() == ma.UPLOAD_LABEL


def test_quit_notes_say_what_happens_to_an_upload_and_a_rerun(tmp_path, monkeypatch) -> None:
    """退出确认框：上传与重新生成复盘各说一句在做什么（都由任务自带 `quit_note`，壳层照拼）。
    2026-10-15 用户：界面上不留提醒——「会中断、删空记录、最多等十几秒」「会等它做完（最多约 3 分钟）」
    那半句都删了；中断与等不等照旧由 `brain_tasks.wait_all` 管。"""
    _pick_kind(monkeypatch)
    fake = FakeClient()
    fake.upload_gate = threading.Event()
    page, fake = _loaded(fake)
    page.start_upload(_wav(tmp_path))
    assert _spin(lambda: 90 in uploading_ids(page))
    note = brain_tasks.busy_quit_note()
    assert note == ma.UPLOAD_QUIT_TEXT == "正在上传录音，还没传完。"
    for piece in ("中断", "删掉", "最多等十几秒", "作废"):
        assert piece not in note, piece
    fake.upload_gate.set()
    assert pb.wait_idle(page, 8000)
    assert brain_tasks.busy_quit_note() == ""
    fake.started["rerun_debrief"] = threading.Event()
    fake.delay["rerun_debrief"] = 0.5
    _open(page, 11)
    page.rerun(11)
    assert _spin(lambda: fake.started["rerun_debrief"].is_set())
    assert brain_tasks.busy_quit_note() == ma.rerun_quit_note() == "正在重新生成复盘，还没做完。"
    assert "等它做完" not in ma.rerun_quit_note() and "看不到结果" not in ma.rerun_quit_note()
    assert pb.wait_idle(page, 8000)


# ---- 导入的场断在「录音中」 ----

def test_imported_record_stuck_in_recording_can_finish_here() -> None:
    fake = FakeClient()
    fake.summaries += [
        _base(19, mode="imported", status="recording", has_audio=True, started_at="2025-11-01 08:00:00",
              ended_at=None, title="传完没提交的"),
        _base(20, mode="imported", status="recording", has_audio=False, started_at="2025-11-01 07:00:00",
              ended_at=None, title="传到一半断了的")]
    page, fake = _loaded(fake)
    d = _open(page, 19)
    fin = action_button(d, "生成复盘")
    assert not fin.isHidden() and fin.isEnabled()
    assert IMPORTED_STUCK_TEXT + HAS_AUDIO_TEXT in pb.visible_texts(d)     # 只说事实，不接「点上面的…」
    page._confirm_dialogs = True                        # noqa: SLF001 - 有确认框就会拦下；导入的场不该问
    fin.click()
    assert pb.wait_idle(page, 5000)
    assert ("finish_meeting", 19) in fake.calls
    assert page._last_confirm is None                   # noqa: SLF001
    assert pb.detail_state(page).message() == FINISH_DONE
    d = _open(page, 20)
    fin = action_button(d, "生成复盘")
    assert not fin.isHidden() and not fin.isEnabled() and fin.toolTip() == ""   # 灰着不说为什么
    page.finish(20)                                      # 硬点：说结果与原因，不指路（铁律 12）
    assert pb.detail_state(page).message() == meeting_flow.FINISH_NO_AUDIO_TEXT
    assert ("finish_meeting", 20) not in fake.calls


# ---- 重新生成复盘 ----

def test_rerun_is_gated_by_status_and_storage() -> None:
    page, fake = _loaded()
    for mid, want in ((16, meeting_flow.RERUN_BLOCKED), (13, meeting_flow.RERUN_BLOCKED), (17, meeting_flow.RERUN_BLOCKED),
                      (15, meeting_flow.RERUN_NOTE_NOT_READY)):
        page.rerun(mid)
        assert pb.list_state(page).message() == want, mid
    assert pb.wait_idle(page, 3000)
    assert "rerun_debrief" not in fake.names() and "get_transcript" not in fake.names()
    d = _open(page, 16)                                 # 录音超时已停：服务器不拦，客户端不摆这颗键
    assert action_button(d, "重新生成复盘").isHidden()


def test_rerun_confirms_then_updates_in_place() -> None:
    fake = FakeClient()
    fake.rerun_result = dict(DETAIL_11, title="重新生成后的主题")
    page, fake = _loaded(fake)
    page.resize(900, 500)
    page.show()
    d = _open(page, 11)
    assert _spin(lambda: scroll_area(d).verticalScrollBar().maximum() > 300, 3.0)
    set_scroll_value(d, 300)
    btn = action_button(d, "重新生成复盘")
    assert not btn.isHidden() and btn.isEnabled() and btn.toolTip() == ""
    n = fake.names().count("list_meetings")
    btn.click()
    assert d.is_rerun_busy() and not btn.isEnabled()     # 跑着的一两分钟里灰着，别连点
    assert pb.detail_state(page).is_loading() and pb.detail_state(page).message() == ma.RERUN_BUSY
    assert pb.wait_idle(page, 8000)
    _spin(lambda: False, 0.2)
    assert ("rerun_debrief", 11, True) in fake.calls
    assert d.meeting().title == "重新生成后的主题"
    assert d.current_tab() == "review" and scroll_value(d) == 300   # 同一场原地换上
    assert pb.detail_state(page).message() == ma.RERUN_DONE
    assert fake.names().count("list_meetings") > n
    assert not d.is_rerun_busy() and btn.isEnabled()
    # 换到「纲要与转写」再重新生成一次：页签不跳回复盘
    d.set_tab("outline")
    assert _spin(lambda: transcript_state(d) == "ok")
    pb.wait_idle(page, 3000)
    fake.rerun_result = dict(DETAIL_11, title="又生成了一次")
    btn.click()
    assert pb.wait_idle(page, 8000)
    assert d.current_tab() == "outline" and d.meeting().title == "又生成了一次"
    page.hide()


def test_rerun_confirm_dialog_is_a_confirm_dialog_with_cancel_focus() -> None:
    page, fake = _loaded()
    _open(page, 11)
    page._confirm_dialogs = True                        # noqa: SLF001 - 只建不弹 = 没确认
    page.rerun(11)
    assert pb.wait_idle(page, 3000)
    assert "rerun_debrief" not in fake.names()
    dlg = page._last_confirm                            # noqa: SLF001
    body = ps.body_text(dlg)
    # 2026-09-28 铁律 12：原先那段说明（多久、跑几次模型、哪些待办保留）删了；2026-10-15 起会重写 / 会重建
    # 那半句也删了，确认框只剩问题（闸照旧：没确认就不发）
    assert body == ma.RERUN_CONFIRM_BODY == ma.RERUN_CONFIRM_TITLE
    for piece in ("整个重写", "待办会重建", "AI"):
        assert piece not in body, piece
    assert dlg._ok.text() == ma.RERUN_CONFIRM_OK         # noqa: SLF001
    assert dlg._cancel.isDefault()                       # noqa: SLF001 - 缺省焦点在「取消」
    same = ma.confirm_dialog(None, "rerun")              # Win7 排查脚本建的那扇，同一份字
    assert ps.body_text(same) == ma.RERUN_CONFIRM_BODY
    same.deleteLater()
    assert not detail_widget(page).is_rerun_busy()


def test_rerun_on_a_failed_record_checks_the_transcript_first() -> None:
    fake = FakeClient()
    fake.transcripts[14] = []                           # 转写那一步就失败了：服务器上一段都没有
    page, fake = _loaded(fake)
    d = _open(page, 14)
    page.rerun(14)
    assert pb.wait_idle(page, 5000)
    assert ("get_transcript", 14) in fake.calls
    assert "rerun_debrief" not in fake.names()
    assert pb.detail_state(page).message() == ma.RERUN_NO_TRANSCRIPT
    # 三次复核 #213 那半截（「先下下来复制走、再删掉重传」）是下一步，2026-09-28 铁律 12 删了。这里只说结果 + 原因
    msg = ma.RERUN_NO_TRANSCRIPT
    assert msg.startswith("没有重新生成：")
    assert "转写那一步就失败了" in msg and "播放录音" not in msg and "再删" not in msg and "帮不上" not in msg
    play = action_button(d, "播放录音")
    assert play is not None and not play.isHidden() and play.isEnabled()
    fake.transcripts[14] = SEGMENTS
    page.rerun(14)
    assert pb.wait_idle(page, 5000)
    assert ("rerun_debrief", 14, True) in fake.calls
    assert pb.detail_state(page).message() == ma.RERUN_DONE


def test_rerun_200_with_status_failed_is_a_failure() -> None:
    reason = "复盘生成失败，请稍后重试或联系管理员"
    fake = FakeClient()
    fake.rerun_result = dict(DETAIL_11, status="failed", fail_reason=reason)
    page, fake = _loaded(fake)
    d = _open(page, 11)
    page.rerun(11)
    assert pb.wait_idle(page, 8000)
    assert pb.detail_state(page).message() == ma.RERUN_FAILED_PREFIX + reason
    assert d.status_text() == "失败"
    texts = pb.visible_texts(d)
    # 失败原因照说；不再接「要重来，点上面的「重新生成复盘」」（铁律 12）
    assert any(reason in t for t in texts) and not any("「重新生成复盘」" in t for t in texts)


def test_rerun_timeout_says_unsure_and_rereads() -> None:
    # 网关 504 同理（复核 25 / 26 的 (b)）：nginx 先切断，服务器照样跑完提交——不是失败，是不确定。
    # 断连只算请求可能已经到了服务器的那种（连接被重置这类，`maybe_sent`）；连都没连上的另有一条（复核 #122）
    for err in (BrainError("timeout", TIMEOUT_MSG),
                BrainError("offline", "连不上明言大脑服务器（x），请检查网络后重试。", maybe_sent=True),
                BrainError("server", brain_errors.server_msg(504), status=504)):
        fake = FakeClient()
        fake.rerun_error = err
        page, fake = _loaded(fake)
        _open(page, 11)
        page.rerun(11)
        assert pb.wait_idle(page, 8000)
        msg = pb.detail_state(page).message()
        assert msg == ma.RERUN_UNSURE and "失败" not in msg
        assert pb.detail_state(page).action_text() == ""   # 不给盲重试
        names = fake.names()
        after = names[names.index("rerun_debrief") + 1:]
        assert "get_meeting" in after and "list_meetings" in after   # 列表与这一场都重读


def test_rerun_409_shows_the_server_detail() -> None:
    fake = FakeClient()
    fake.rerun_error = BrainError("conflict", "正在转写分析中，请稍候刷新", status=409)
    page, fake = _loaded(fake)
    _open(page, 11)
    page.rerun(11)
    assert pb.wait_idle(page, 5000)
    assert pb.detail_state(page).message() == ma.RERUN_FAILED_PREFIX + "正在转写分析中，请稍候刷新"
    assert pb.detail_state(page).action_text() == ""


# ---- 团队共享 ----

def test_team_param_for_a_non_admin_is_honest_and_makes_no_request(monkeypatch) -> None:
    _admin(monkeypatch, False)
    page, fake = _page()
    said = page.apply_params({"team": True})
    assert said == ma.TEAM_NOT_ADMIN
    assert pb.wait_idle(page, 3000)
    assert fake.calls == []
    assert current_scope(page) == "mine" and view_tabs(page).isHidden()


def test_team_toggle_only_for_admin(monkeypatch) -> None:
    _admin(monkeypatch, False)
    page, fake = _loaded()
    assert view_tabs(page).isHidden()
    page.show_view("team")                              # 不是管理员：切不过去、不发请求
    assert current_scope(page) == "mine" and "list_archive" not in fake.names()
    _admin(monkeypatch, True)
    fake2 = FakeClient()
    fake2.archive_items = [_archive(7)]
    page2, fake2 = _loaded(fake2)
    tabs = view_tabs(page2)
    assert not tabs.isHidden() and tabs.labels() == ["我的", "团队共享"] and tabs.current() == "mine"
    tabs.buttons["team"].click()
    assert pb.wait_idle(page2, 5000)
    assert current_scope(page2) == "team" and tabs.current() == "team"
    assert "list_archive" in fake2.names()
    assert status_chips(page2).isHidden()              # 共享记录没有状态可筛
    assert pb.search_box(page2).placeholderText() == ma.SEARCH_PLACEHOLDER == "搜索"
    assert [c.mid() for c in team_list_widget(page2).cards()] == [7]
    assert not poll_active(page2)
    tabs.buttons["mine"].click()
    assert pb.wait_idle(page2, 5000)
    assert current_scope(page2) == "mine" and not status_chips(page2).isHidden()


def test_team_view_lists_archive_cards_with_paging(monkeypatch) -> None:
    _admin(monkeypatch)
    _small_pages(monkeypatch, 3)
    fake = FakeClient()
    fake.archive_items = [_archive(70 + i, started_at=f"2026-09-{20 - i:02d} 10:00:00") for i in range(5)]
    page, fake = _loaded(fake)
    page.show_view("team")
    assert pb.wait_idle(page, 5000)
    lst = team_list_widget(page)
    assert [c.mid() for c in lst.cards()] == [70, 71, 72]
    assert page.count_text() == "5"
    more = pb.more_button(lst)
    assert not more.isHidden() and more.text() == "加载更多（共 5 场）"
    more.click()
    assert pb.wait_idle(page, 5000)
    arch = [c for c in fake.calls if c[0] == "list_archive"]
    assert arch[-1] == ("list_archive", {"customer_id": None, "limit": 3, "offset": 3})
    assert [c.mid() for c in lst.cards()] == [70, 71, 72, 73, 74]
    assert more.isHidden()
    card = pb.card_for(lst, 70)
    assert pb.title_text(card) == "共享的第 70 场"            # 主题优先
    assert "时长未提供" in pb.sub_text(card) and "3 小时" not in pb.sub_text(card)
    # 搜索框在团队共享那一边按主题 / 客户 / 销售筛
    pb.search_box(page).setText("第 73")
    assert [c.mid() for c in lst.cards()] == [73]
    pb.search_box(page).setText("")
    # 点一张卡打开那一场；壳层的「返回」回团队共享
    fake.archive_details[71] = {"item": fake.archive_items[1], "summary_text": "## 纪要\n- 交期 9 月底",
                                "audio_url": None}
    pb.card_for(lst, 71).open_requested.emit(71)
    assert pb.wait_idle(page, 5000)
    assert pb.current_view(page) == "team_detail" and page.can_handle_back()
    assert team_detail_widget(page).detail() is not None
    assert page.handle_back()
    assert pb.current_view(page) == "list" and current_scope(page) == "team"
    assert not page.can_handle_back()


def test_team_403_is_verbatim_and_has_no_retry(monkeypatch) -> None:
    _admin(monkeypatch)
    fake = FakeClient()
    fake.archive_error = BrainError("forbidden", "该功能仅运营管理账号可用", status=403)
    page, fake = _loaded(fake)
    page.show_view("team")
    assert pb.wait_idle(page, 5000)
    st = team_state(page)
    assert st.message() == ma.TEAM_FAILED + "该功能仅运营管理账号可用"
    assert st.action_text() == ""                       # 重试也是 403
    assert "还没有" not in st.message() and team_list_widget(page).cards() == []


def test_team_detail_is_plain_and_read_only(monkeypatch) -> None:
    from PySide6.QtWidgets import QMenu

    from tests.test_plain_text_ui import _offenders, _visible_texts

    _admin(monkeypatch)
    fake = FakeClient()
    fake.archive_items = [_archive(7, title=DIRTY)]
    fake.archive_details[7] = {"item": fake.archive_items[0], "summary_text": DIRTY_SUMMARY,
                               "audio_url": "/api/meetings/7/audio"}
    page, fake = _loaded(fake)
    page.show_view("team")
    assert pb.wait_idle(page, 5000)
    page.open_archive(7)
    assert pb.wait_idle(page, 5000)
    view = team_detail_widget(page)
    found = _visible_texts(view) + [("总结", view.summary_text())]
    assert not _offenders(found), "\n".join(_offenders(found))
    summary = view.summary_text()
    assert "（已完成）回电" in summary and "##" not in summary and "**" not in summary
    assert "时长未提供" in pb.sub_text(view) and "3 小时" not in pb.sub_text(view)
    assert not any("放不了" in t for t in pb.visible_texts(view))    # 那条说明删了（没有那颗键就是答案）
    assert view.findChildren(QMenu) == [] and team_list_widget(page).findChildren(QMenu) == []
    for b in view.findChildren(QPushButton):
        for word in ("播放", "删除", "共享", "重新生成", "本场信息"):
            assert word not in b.text() and word not in b.accessibleName(), (word, b.text())
    view._btn_copy.click()                                       # noqa: SLF001
    assert QGuiApplication.clipboard().text() == present.plain(DIRTY_SUMMARY) == summary
    assert page._team_detail_state.message() == ma.TEAM_COPIED     # noqa: SLF001
    assert "get_meeting" not in fake.names() and "download_audio" not in fake.names()


def test_team_param_with_customer_filters_the_archive(monkeypatch) -> None:
    _admin(monkeypatch)
    fake = FakeClient()
    fake.archive_items = [_archive(7), _archive(8, customer_id=2, customer_name="金昌达")]
    page, fake = _page(fake)
    said = page.on_enter({"team": True, "customer_id": 1, "customer_name": "山东冠鲁"})
    assert pb.wait_idle(page, 5000)
    assert "山东冠鲁" in said and "团队共享" in said
    arch = [c for c in fake.calls if c[0] == "list_archive"]
    assert arch and all(c[1]["customer_id"] == 1 for c in arch)
    assert "list_meetings" not in fake.names()          # 只取眼前这一边
    assert current_scope(page) == "team" and customer_filter(page) == (1, "山东冠鲁")
    assert [c.mid() for c in team_list_widget(page).cards()] == [7]
    page.clear_customer_filter()
    assert pb.wait_idle(page, 5000)
    assert fake.calls[-1] == ("list_archive", {"customer_id": None, "limit": 50, "offset": 0})
    assert "list_meetings" not in fake.names()
    page.show_view("mine")                              # 切回「我的」才取「我的」
    assert pb.wait_idle(page, 5000)
    assert ("list_meetings", None, 50, 0) in fake.calls


def test_team_data_is_cleared_when_the_account_switches(session, monkeypatch) -> None:
    state = _admin(monkeypatch)
    fake = FakeClient()
    fake.archive_items = [_archive(7)]
    fake.archive_details[7] = {"item": fake.archive_items[0], "summary_text": "## 纪要", "audio_url": None}
    page, fake = _loaded(fake)
    page.show_view("team")
    assert pb.wait_idle(page, 5000)
    page.open_archive(7)
    assert pb.wait_idle(page, 5000)
    assert team_items(page) and pb.current_view(page) == "team_detail"
    page.on_leave()
    state["admin"] = False                              # 换成一个不是管理员的账号
    session["v"] = ("tok-C", "sales02", "")
    page.on_identity_changed()
    assert team_items(page) == [] and current_scope(page) == "mine"
    assert pb.current_view(page) == "list" and team_detail_widget(page).detail() is None
    assert team_list_widget(page).cards() == [] and view_tabs(page).isHidden()
    state["admin"] = True                               # 再换成另一个管理员：那一排摆回来，从「我的」起
    session["v"] = ("tok-D", "ops01", "")
    page.on_identity_changed()
    assert not view_tabs(page).isHidden() and current_scope(page) == "mine"


# ── S7 复核之后（2026-09-27）：每条都在旧代码上红过 ──────────────────────────────────

def _to_b(page, session, *, ids=(13,)) -> FakeClient:
    """换成账号 B（sales02）：B 的服务器上只有 `ids` 那几场，别人录的一律 404「记录不存在」。"""
    fake_b = FakeClient()
    fake_b.summaries = [s for s in fake_b.summaries if s["id"] in ids]
    fake_b.details = {}
    page.client_factory = lambda: fake_b
    session["v"] = ("tok-B", "sales02", "")
    page.on_identity_changed()
    return fake_b


def test_upload_task_asks_on_quit_until_stop_is_pressed(tmp_path, monkeypatch) -> None:
    """复核 1：上传那一趟举着 `interrupts_on_quit`（标题栏 × / Alt+F4 也得先问，退出会毁掉它）；
    按了「停止」就放下——它已经在作废了，退出时再问一遍只是把同一件事说第二遍。"""
    _pick_kind(monkeypatch)
    fake = FakeClient()
    fake.upload_gate = threading.Event()
    page, fake = _loaded(fake)
    page.start_upload(_wav(tmp_path))
    assert _spin(lambda: 90 in uploading_ids(page))
    task = page._upload_task                            # noqa: SLF001
    assert task.interrupts_on_quit is True
    assert task in brain_tasks.interrupting_tasks()
    assert task in brain_tasks.asking_tasks()           # 壳层 × 按的是它（它含前者那几个）
    trigger_action(pb.list_state(page))                  # 停止
    assert task.interrupts_on_quit is False
    assert task not in brain_tasks.interrupting_tasks()
    assert task not in brain_tasks.asking_tasks()
    assert pb.wait_idle(page, 8000)
    assert brain_tasks.interrupting_tasks() == []


def test_stop_after_the_body_was_sent_still_voids_the_upload(tmp_path, monkeypatch) -> None:
    """复核 6 / 7 / 31 / 32 的页面这一侧：请求体已经发完、只差服务器回话的那一刻按了「停止」，
    上传那一趟照样作废（不提交生成复盘、删掉空记录），页面照「已停止上传」说、那张卡不摆回去。"""
    _pick_kind(monkeypatch)
    fake = FakeClient()
    fake.upload_gate = threading.Event()
    fake.upload_ignores_cancel = True                   # 最后一块已经发出去了：假上传不再看中断
    page, fake = _loaded(fake)
    page.start_upload(_wav(tmp_path))
    assert _spin(lambda: 90 in uploading_ids(page))
    trigger_action(pb.list_state(page))
    fake.upload_gate.set()
    assert pb.wait_idle(page, 8000)
    assert "finish_meeting" not in fake.names()
    assert ("delete_meeting", 90) in fake.calls
    msg = pb.list_state(page).message()
    # 收拾结果那一句归 `bll/brain/upload.py`（这时录音已经整份到了，它另有说法：那一场不是空的），
    # 页面原样接在后面
    assert msg == ma.UPLOAD_STOPPED_PREFIX + brain_upload.CLEANED_DELETED_SENT
    assert "空的" not in msg
    assert pb.card_for(list_widget(page), 90) is None and pb.current_view(page) == "list"


def test_rerun_timeout_holds_the_key_and_refuses_a_blind_retry(monkeypatch) -> None:
    """复核 2：超时之后服务器可能还在跑、读回来的还是旧状态——那颗键按住（灰着、说为什么），
    再点不发、只说一句；到点才放开，放开之后照常发。"""
    hold = {"s": 600.0}
    monkeypatch.setattr(ma, "_rerun_hold_s", lambda: hold["s"])
    fake = FakeClient()
    fake.rerun_error = BrainError("timeout", TIMEOUT_MSG)
    page, fake = _loaded(fake)
    d = _open(page, 11)
    page.rerun(11)
    assert pb.wait_idle(page, 8000)
    msg = pb.detail_state(page).message()
    assert msg == ma.RERUN_UNSURE and "以状态为准" not in msg and "失败" not in msg
    btn = action_button(d, "重新生成复盘")
    # 灰着说的是「上一次没回话、可能还在跑」，不是「正在重新生成」（那一趟客户端已经不等了）
    assert not btn.isHidden() and not btn.isEnabled() and btn.toolTip() == ""
    assert d.status_text() == "已复盘"                    # 状态说明不了什么：跑完之前照旧
    page.rerun(11)                                       # 键盘 / AI 那条路也不放
    assert pb.detail_state(page).message() == ma.RERUN_MAYBE_RUNNING
    assert pb.wait_idle(page, 3000)
    assert fake.names().count("rerun_debrief") == 1
    page.show_list()                                     # 离开这一场再回来：照样按住
    d = _open(page, 11)
    assert not action_button(d, "重新生成复盘").isEnabled()
    assert action_button(d, "重新生成复盘").toolTip() == ""
    page.rerun(11)
    assert pb.detail_state(page).message() == ma.RERUN_MAYBE_RUNNING
    # 到点了：放开，再点就真发
    fake.rerun_error = None
    hold["s"] = 0.0
    page.rerun(11)
    assert pb.wait_idle(page, 8000)
    assert fake.names().count("rerun_debrief") == 2
    assert pb.detail_state(page).message() == ma.RERUN_DONE
    assert action_button(d, "重新生成复盘").isEnabled()


def test_rerun_hold_lets_go_by_itself_when_the_window_ends(monkeypatch) -> None:
    monkeypatch.setattr(ma, "_rerun_hold_s", lambda: 1.5)
    fake = FakeClient()
    # 请求发出去之后连接被重置（`maybe_sent`）：服务器可能收到了，才按住（复核 #122）
    fake.rerun_error = BrainError("offline", "连不上明言大脑服务器（x），请检查网络后重试。", maybe_sent=True)
    page, fake = _loaded(fake)
    d = _open(page, 11)
    page.rerun(11)
    assert pb.wait_idle(page, 8000)
    btn = action_button(d, "重新生成复盘")
    assert not btn.isEnabled()
    assert _spin(lambda: btn.isEnabled(), 6.0)          # 计时器到点自己放开，不用人点
    assert btn.toolTip() == ""


def test_rerun_hold_on_a_failed_record_skips_the_check_and_ends_when_the_status_changes(monkeypatch) -> None:
    """复核 2 的第二种：失败的那一场超时之后，状态照旧写着失败——再点也不发（连查转写都不查）；
    失败那一块的最后一行不再指着那颗灰着的键，改说「可能还在跑、过几分钟刷新」；读回来的状态变了
    （服务器那一轮跑完了），当场放开。"""
    monkeypatch.setattr(ma, "_rerun_hold_s", lambda: 600.0)
    fake = FakeClient()
    fake.rerun_error = BrainError("timeout", TIMEOUT_MSG)
    page, fake = _loaded(fake)
    d = _open(page, 14)
    page.rerun(14)
    assert pb.wait_idle(page, 8000)
    assert fake.names().count("rerun_debrief") == 1 and d.status_text() == "失败"
    assert not action_button(d, "重新生成复盘").isEnabled()
    texts = pb.visible_texts(d)
    assert any(RERUN_HELD_LINE in t for t in texts) and not any("「重新生成复盘」" in t for t in texts)
    n = fake.names().count("get_transcript")
    page.rerun(14)
    assert pb.detail_state(page).message() == ma.RERUN_MAYBE_RUNNING
    assert pb.wait_idle(page, 3000)
    assert fake.names().count("get_transcript") == n and fake.names().count("rerun_debrief") == 1
    # 服务器那一轮跑完、提交了：失败变成已复盘
    fake.details[14] = dict(next(s for s in fake.summaries if s["id"] == 14),
                            status="analyzed", fail_reason=None)
    fake._touch_summary(14, {"status": "analyzed", "fail_reason": None})   # noqa: SLF001
    page.refresh()
    assert pb.wait_idle(page, 5000)
    assert d.status_text() == "已复盘" and action_button(d, "重新生成复盘").isEnabled()
    assert action_button(d, "重新生成复盘").toolTip() == ""
    assert not any(RERUN_HELD_LINE in t for t in pb.visible_texts(d))


def test_leaving_while_the_transcript_is_checked_says_the_rerun_did_not_go_ahead() -> None:
    """复核 19：失败的场点了重新生成、还在看有没有转写时人回了列表：不替他弹确认框，也不能一声不吭。"""
    fake = FakeClient()
    page, fake = _loaded(fake)
    _open(page, 14)
    fake.started["get_transcript"] = threading.Event()
    fake.delay["get_transcript"] = 0.5
    page.rerun(14)
    assert _spin(lambda: fake.started["get_transcript"].is_set())
    page.show_list()
    assert pb.wait_idle(page, 5000)
    assert pb.list_state(page).message() == ma.RERUN_LEFT
    assert "rerun_debrief" not in fake.names()
    # 离开了页面：这句留到下一趟进页再说
    fake.started["get_transcript"] = threading.Event()
    _open(page, 14)
    page.rerun(14)
    assert _spin(lambda: fake.started["get_transcript"].is_set())
    page.on_leave()
    assert pb.wait_idle(page, 5000)
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    assert "rerun_debrief" not in fake.names()
    assert pb.current_view(page) == "detail" and pb.detail_state(page).message() == ma.RERUN_LEFT


def test_account_switch_mid_upload_reports_to_the_previous_account(session, tmp_path, monkeypatch) -> None:
    """复核 14 / 15 / 22：A 传到一半在设置页换成 B。那一趟照样用 A 的令牌传完、结果照样说（写不丢），
    但记在 A 头上：B 的列表上不标「上传中」、不把「停止」交给 B、不打开那一场（B 读它是 404）。"""
    seen = _pick_kind(monkeypatch)
    fake = FakeClient()
    fake.upload_gate = threading.Event()
    page, fake = _loaded(fake)
    page.start_upload(_wav(tmp_path))
    assert _spin(lambda: 90 in uploading_ids(page))
    page.on_leave()                                      # 去设置页
    fake_b = _to_b(page, session)
    page.on_enter()                                      # B 回到会话记录
    assert _spin(lambda: pb.card_for(list_widget(page), 13) is not None)
    st = pb.list_state(page)
    who = ma.OTHER_ACCOUNT_PREFIX.format(user="sales01")
    assert st.message() == who + ma.UPLOAD_OTHER_STILL and st.action_text() == ""
    assert uploading_ids(page) == set()
    assert upload_button(page).toolTip() == ma.UPLOAD_LABEL
    said = page.start_upload(_wav(tmp_path, "b.wav"))   # B 点「上传录音」：不交出「停止」、不开第二段
    assert said == who + ma.UPLOAD_OTHER_RUNNING and st.action_text() == ""
    assert len(seen) == 1 and "create_meeting" not in fake_b.names()
    fake.upload_gate.set()
    assert pb.wait_idle(page, 8000)
    assert ("finish_meeting", 90) in fake.calls           # A 那一趟照样传完、提交
    assert pb.current_view(page) == "list"
    assert ("get_meeting", 90) not in fake_b.calls
    assert st.message() == who + ma.UPLOAD_OTHER_DONE and st.message() != ma.UPLOAD_DONE
    assert pb.card_for(list_widget(page), 90) is None
    assert not page.upload_running() and upload_button(page).toolTip() == ma.UPLOAD_LABEL


def test_account_switch_back_to_the_uploader_gives_the_stop_key_back(session, tmp_path, monkeypatch) -> None:
    _pick_kind(monkeypatch)
    fake = FakeClient()
    fake.upload_gate = threading.Event()
    page, fake = _loaded(fake)
    page.start_upload(_wav(tmp_path))
    assert _spin(lambda: 90 in uploading_ids(page))
    page.on_leave()
    _to_b(page, session)
    page.client_factory = lambda: fake
    session["v"] = ("tok-A2", "sales01", "")             # 又换回开这一趟的那个人
    page.on_identity_changed()
    page.on_enter()
    st = pb.list_state(page)
    assert _spin(lambda: st.action_text() == ma.UPLOAD_STOP_ACTION)
    assert st.is_loading() and uploading_ids(page) == {90}
    assert upload_button(page).toolTip() == ma.UPLOAD_LABEL
    trigger_action(st)
    assert pb.wait_idle(page, 8000)
    assert st.message().startswith(ma.UPLOAD_STOPPED_PREFIX)


def test_account_switch_mid_rerun_reports_to_the_previous_account(session) -> None:
    """复核 14 第 5 条：重新生成跑到一半换了账号，「复盘已重新生成」说的是上一个账号那一场。"""
    fake = FakeClient()
    fake.started["rerun_debrief"] = threading.Event()
    fake.delay["rerun_debrief"] = 0.6
    page, fake = _loaded(fake)
    _open(page, 11)
    page.rerun(11)
    assert _spin(lambda: fake.started["rerun_debrief"].is_set())
    page.on_leave()
    fake_b = _to_b(page, session)
    page.on_enter()
    assert pb.wait_idle(page, 8000)
    assert pb.list_state(page).message() == "上一个账号（sales01）的记录 #11：" + ma.RERUN_DONE
    assert pb.current_view(page) == "list"
    assert ("get_meeting", 11) not in fake_b.calls


def test_opening_my_record_from_the_team_side_goes_back_to_mine(monkeypatch) -> None:
    """复核 16：停在团队共享时从客户页历史记录跳过来打开自己的一场——先回「我的」：
    转写中的那一场照样轮询，「返回」回「我的」列表。"""
    _admin(monkeypatch)
    fake = FakeClient()
    fake.archive_items = [_archive(7)]
    page, fake = _loaded(fake)
    page.show()
    page.show_view("team")
    assert pb.wait_idle(page, 5000)
    page.on_leave()
    page.on_enter({"meeting_id": 13})
    assert pb.wait_idle(page, 5000)
    assert pb.current_view(page) == "detail" and current_scope(page) == "mine"
    assert detail_widget(page).status_text() == "转写中"
    assert poll_active(page)
    assert page.handle_back()
    assert pb.current_view(page) == "list" and current_scope(page) == "mine"
    assert view_tabs(page).current() == "mine" and pb.card_for(list_widget(page), 11) is not None
    page.hide()


def test_refresh_and_filter_changes_keep_the_upload_stop_key(tmp_path, monkeypatch) -> None:
    """复核 17(c) / 21：列表空着时刷新、换客户筛选、清掉筛选，「正在上传」连「停止」都得留着。"""
    _pick_kind(monkeypatch)
    fake = FakeClient()
    fake.upload_gate = threading.Event()
    page, fake = _page(fake)
    page.on_enter({"customer_id": 42, "customer_name": "没有记录的客户"})
    assert pb.wait_idle(page, 5000)
    st = pb.list_state(page)
    assert st.message() == "「没有记录的客户」名下还没有你录的记录。"
    page.start_upload(_wav(tmp_path))
    assert _spin(lambda: 90 in uploading_ids(page))
    # 筛着开始上传：先不筛了（三次复核 #214），接下来人自己再筛、再清
    assert customer_filter(page) is None
    for step in (page.refresh, lambda: page.set_customer_filter(1, "山东冠鲁"),
                 page.clear_customer_filter):
        n = fake.names().count("list_meetings")
        step()
        assert st.is_loading() and st.action_text() == ma.UPLOAD_STOP_ACTION
        assert _spin(lambda: fake.names().count("list_meetings") > n)
        _spin(lambda: False, 0.2)
        assert st.is_loading() and st.action_text() == ma.UPLOAD_STOP_ACTION
    trigger_action(st)
    assert pb.wait_idle(page, 8000)
    assert st.message().startswith(ma.UPLOAD_STOPPED_PREFIX)


def test_upload_param_does_not_switch_to_team_or_open_a_record_first(monkeypatch) -> None:
    """复核 20：`focus: upload` 与 `meeting_id` / `team` 一起给：不先打开 / 不先切过去（上传马上又切回「我的」），
    照实说没打开 / 没切；客户筛选照样落在「我的」上。"""
    _admin(monkeypatch, False)
    page, fake = _page()
    said = page.apply_params({"meeting_id": 11, "focus": "upload"})
    assert ma.UPLOAD_SKIPS_OPEN.format(mid=11) in said and "正在打开记录" not in said
    assert ma.UPLOAD_NO_FILE in said
    assert pb.wait_idle(page, 3000)
    assert ("get_meeting", 11) not in fake.calls and pb.current_view(page) == "list"
    # 不是管理员、带着客户编号要看团队共享：照实说、不切，改列他自己录的这家的记录（文档写的就是这样）
    page_a, fake_a = _page()
    said = page_a.apply_params({"team": True, "customer_id": 3})
    assert said.startswith(ma.TEAM_NOT_ADMIN) and "正在列「客户 #3」名下的记录" in said
    assert pb.wait_idle(page_a, 3000)
    assert "list_archive" not in fake_a.names() and ("list_meetings", 3, 50, 0) in fake_a.calls
    _admin(monkeypatch, True)
    page2, fake2 = _page()
    said = page2.apply_params({"team": True, "focus": "upload"})
    assert ma.UPLOAD_SKIPS_TEAM in said and "团队共享的记录" not in said
    assert pb.wait_idle(page2, 3000)
    assert "list_archive" not in fake2.names() and current_scope(page2) == "mine"
    page3, fake3 = _page()
    said = page3.apply_params({"team": True, "customer_id": 3, "customer_name": "米兰之窗",
                               "focus": "upload"})
    assert ma.UPLOAD_SKIPS_TEAM in said and "团队共享记录" not in said
    assert "正在列「米兰之窗」名下的记录" in said
    assert pb.wait_idle(page3, 3000)
    assert "list_archive" not in fake3.names() and ("list_meetings", 3, 50, 0) in fake3.calls
    assert current_scope(page3) == "mine" and customer_filter(page3) == (3, "米兰之窗")


def test_changing_purpose_says_the_recap_was_not_redone_and_points_nowhere(monkeypatch) -> None:
    """复核 23：改了目的 / 性质之后那句话不许指向一颗不存在的键。2026-09-28 铁律 12 起一律不指路；
    2026-10-15 起「复盘没有跟着重算」那条尾巴也删了：只说改成了什么，那颗键摆不摆都一样。"""
    def fake_choose(parent, title, options, **kw):
        return "需求洽谈" if title == "目的" else "business"

    monkeypatch.setattr(ChoiceDialog, "choose", staticmethod(fake_choose))
    fake = FakeClient()
    fake.summaries.append(_base(21, share_state="local", started_at="2025-10-01 08:00:00"))
    page, fake = _loaded(fake)
    _open(page, 15)                                      # 已整理好的笔记
    for action in ("purpose", "kind"):
        page.run_info_action(action)
        assert pb.wait_idle(page, 5000)
        msg = pb.detail_state(page).message()
        assert "重新生成" not in msg and "没有跟着" not in msg, msg
    _open(page, 21)                                      # 已复盘、可只存在手机上
    page.run_info_action("purpose")
    assert pb.wait_idle(page, 5000)
    msg = pb.detail_state(page).message()
    assert "重新生成复盘" not in msg and msg == "目的已改成「需求洽谈」。", msg
    _open(page, 11)                                      # 那颗键摆着：同一句，不指向它
    page.run_info_action("kind")
    assert pb.wait_idle(page, 5000)
    msg = pb.detail_state(page).message()
    assert msg.endswith("。") and "没有跟着" not in msg and "「重新生成复盘」" not in msg, msg
    assert "改了之后复盘不会自动重算" not in msg


def test_team_filter_backfills_the_customer_name_from_the_archive(monkeypatch) -> None:
    """复核 12 的会话记录这一侧：只带编号跳过来（别的入口），名字从共享记录里补上，不写「客户 #3」。"""
    _admin(monkeypatch)
    fake = FakeClient()
    fake.archive_items = [_archive(7, customer_id=3, customer_name="米兰之窗")]
    page, fake = _page(fake)
    page.on_enter({"team": True, "customer_id": 3})
    assert pb.wait_idle(page, 5000)
    assert customer_filter(page) == (3, "米兰之窗")
    note = page.findChild(QLabel, "visitFilterNote")
    assert note.text() == "只看「米兰之窗」" and not note.isHidden()


def test_team_resync_after_a_drift_keeps_more_than_200_records(monkeypatch) -> None:
    """复核 13：团队共享已经加载到 250 场，翻页撞上有人刚共享——从头整段重取不许被服务器一次 200 场的上限
    悄悄缩回 200 场；分段取，每一次都不超过 200。"""
    _admin(monkeypatch)
    fake = FakeClient()
    fake.archive_items = [_archive(1000 + i) for i in range(300)]
    page, fake = _loaded(fake)
    page.show_view("team")
    assert pb.wait_idle(page, 5000)
    lst = team_list_widget(page)
    for _ in range(4):
        pb.more_button(lst).click()
        assert pb.wait_idle(page, 5000)
    assert len(team_items(page)) == 250
    fake.archive_items.insert(0, _archive(2000))         # 有人刚共享了一场：下一页错了位
    pb.more_button(lst).click()
    assert pb.wait_idle(page, 8000)
    ids = [it.meeting_id for it in team_items(page)]
    assert len(ids) >= 250 and len(set(ids)) == len(ids) and ids[0] == 2000
    arch = [c for c in fake.calls if c[0] == "list_archive"]
    assert all(c[1]["limit"] <= 200 for c in arch)
    assert team_state(page).message() == ""


def test_upload_done_while_on_the_team_list_stays_there(tmp_path, monkeypatch) -> None:
    """复核 35：管理员传着录音切到团队共享，传成了不把他拽进那一场。"""
    _admin(monkeypatch)
    _pick_kind(monkeypatch)
    fake = FakeClient()
    fake.upload_gate = threading.Event()
    fake.archive_items = [_archive(7)]
    page, fake = _loaded(fake)
    page.start_upload(_wav(tmp_path))
    assert _spin(lambda: 90 in uploading_ids(page))
    page.show_view("team")
    assert _spin(lambda: pb.card_for(team_list_widget(page), 7) is not None)
    fake.upload_gate.set()
    assert pb.wait_idle(page, 8000)
    assert current_scope(page) == "team" and pb.current_view(page) == "list"
    assert ("get_meeting", 90) not in fake.calls


def test_upload_done_after_leaving_the_page_does_not_open_the_record(tmp_path, monkeypatch) -> None:
    _pick_kind(monkeypatch)
    fake = FakeClient()
    fake.upload_gate = threading.Event()
    page, fake = _loaded(fake)
    page.start_upload(_wav(tmp_path))
    assert _spin(lambda: 90 in uploading_ids(page))
    page.on_leave()
    fake.upload_gate.set()
    assert pb.wait_idle(page, 8000)
    assert pb.current_view(page) == "list" and ("get_meeting", 90) not in fake.calls


def test_upload_does_not_carry_the_customer_filter(tmp_path, monkeypatch) -> None:
    """不预挂当前的客户筛选：上传的是哪家的录音由人事后关联，不替他猜。"""
    _pick_kind(monkeypatch)
    page, fake = _loaded()
    page.apply_params({"customer_id": 1, "customer_name": "山东冠鲁"})
    assert pb.wait_idle(page, 5000)
    page.start_upload(_wav(tmp_path))
    assert pb.wait_idle(page, 8000)
    creates = [c for c in fake.calls if c[0] == "create_meeting"]
    assert creates and all("customer_id" not in c[1] for c in creates)


def test_stopped_upload_card_is_gone_before_the_slow_reload_returns(tmp_path, monkeypatch) -> None:
    """收拾掉的空记录进已删名单：「已停止上传」那一刻卡片就没了，不等慢回来的列表读取。"""
    _pick_kind(monkeypatch)
    fake = FakeClient()
    fake.upload_gate = threading.Event()
    page, fake = _loaded(fake)
    page.start_upload(_wav(tmp_path))
    assert _spin(lambda: pb.card_for(list_widget(page), 90) is not None)
    fake.delay["list_meetings"] = 1.5
    trigger_action(pb.list_state(page))
    assert _spin(lambda: pb.list_state(page).message().startswith(ma.UPLOAD_STOPPED_PREFIX), 8.0)
    assert pb.card_for(list_widget(page), 90) is None
    assert pb.wait_idle(page, 8000)
    assert pb.card_for(list_widget(page), 90) is None


def test_rerun_waits_while_a_change_is_still_saving() -> None:
    """复核 36(a)：这一场有改动还在保存，重新生成先不发。"""
    fake = FakeClient()
    page, fake = _loaded(fake)
    _open(page, 11)
    fake.started["patch_meeting"] = threading.Event()
    fake.patch_delay["visit_purpose"] = 0.6
    page._patch(11, "目的", "目的已改成「需求洽谈」。", visit_purpose="需求洽谈")   # noqa: SLF001
    assert _spin(lambda: fake.started["patch_meeting"].is_set())
    page.rerun(11)
    assert pb.detail_state(page).message() == ma.RERUN_WAIT_SAVE
    assert pb.wait_idle(page, 5000)
    assert "rerun_debrief" not in fake.names()


def test_rerun_clicked_twice_sends_once() -> None:
    """复核 36(b)：跑着的时候再点只把「正在重新生成」挪到眼前，不发第二次（两轮模型调用）。"""
    fake = FakeClient()
    fake.started["rerun_debrief"] = threading.Event()
    fake.delay["rerun_debrief"] = 0.6
    page, fake = _loaded(fake)
    _open(page, 11)
    page.rerun(11)
    assert _spin(lambda: fake.started["rerun_debrief"].is_set())
    page.rerun(11)
    assert pb.detail_state(page).message() == ma.RERUN_BUSY
    assert pb.wait_idle(page, 8000)
    assert fake.names().count("rerun_debrief") == 1


def test_rerun_refuses_a_record_that_is_only_on_the_phone() -> None:
    """复核 36(c)：已复盘、但录音只存在手机上（第 17 场是录音中，按状态就先拦了，照不到这一条）。"""
    fake = FakeClient()
    fake.summaries.append(_base(21, share_state="local", started_at="2025-10-01 08:00:00"))
    page, fake = _loaded(fake)
    page.rerun(21)
    assert pb.list_state(page).message() == meeting_flow.RERUN_BLOCKED
    assert pb.wait_idle(page, 3000)
    assert "rerun_debrief" not in fake.names() and "get_transcript" not in fake.names()


def test_team_403_on_load_more_and_on_a_record_has_no_retry(monkeypatch) -> None:
    """复核 36(d) / (e)：「加载更多」与团队那一场遇到 403，原话照说、不给「重试」（重试也是 403）。"""
    _admin(monkeypatch)
    _small_pages(monkeypatch, 3)
    fake = FakeClient()
    fake.archive_items = [_archive(70 + i) for i in range(5)]
    page, fake = _loaded(fake)
    page.show_view("team")
    assert pb.wait_idle(page, 5000)
    fake.archive_error = BrainError("forbidden", "该功能仅运营管理账号可用", status=403)
    pb.more_button(team_list_widget(page)).click()
    assert pb.wait_idle(page, 5000)
    st = team_state(page)
    assert st.message() == ma.TEAM_MORE_FAILED + "该功能仅运营管理账号可用" and st.action_text() == ""
    page.open_archive(70)
    assert pb.wait_idle(page, 5000)
    dst = page._team_detail_state                                # noqa: SLF001
    assert dst.message() == ma.TEAM_DETAIL_FAILED + "该功能仅运营管理账号可用"
    assert dst.action_text() == ""


def test_detect_admin_needs_a_cloud_admin_identity(monkeypatch) -> None:
    """复核 36(f)：别的用例都替 `_detect_admin` 打了桩，判据本身在这里跑一遍。"""
    import bll.auth.service as auth_service
    from bll.auth.service import Identity

    page, _fake = _page()
    for via, membership, want in (("standalone", "admin", False), ("cloud", "basic", False),
                                  ("cloud", "admin", True), ("cache", "admin", False)):
        ident = Identity(username="ops01", membership=membership, via=via)
        monkeypatch.setattr(auth_service, "current_identity", lambda *a, _i=ident, **k: _i)
        assert page._detect_admin() is want, (via, membership)   # noqa: SLF001


def test_changing_the_purpose_keeps_the_detail_scroll(monkeypatch) -> None:
    """复核 39 的页面这一侧：改目的之后写回来原地换上、紧接着又重取一遍详情，两次挨着重摆，
    滚动条不许被夹回顶上（修在 VisitDetail 里）。"""
    monkeypatch.setattr(ChoiceDialog, "choose", staticmethod(lambda *a, **k: "需求洽谈"))
    page, fake = _loaded()
    page.resize(900, 500)
    page.show()
    d = _open(page, 11)
    assert _spin(lambda: scroll_area(d).verticalScrollBar().maximum() > 300, 3.0)
    set_scroll_value(d, 300)
    page.run_info_action("purpose")
    assert pb.wait_idle(page, 5000)
    _spin(lambda: False, 0.2)
    assert ("patch_meeting", 11, {"visit_purpose": "需求洽谈"}) in fake.calls
    assert scroll_value(d) == 300
    page.hide()


# ── S7 二次复核之后（2026-09-27）：每条都在旧代码上红过 ──────────────────────────────

def test_stop_swaps_the_quit_note_and_the_upload_key_tooltip(tmp_path, monkeypatch) -> None:
    """复核 #107 / #129：按了「停止」、那一趟还在收尾（删那场记录）时，菜单「退出」那一问说的是它正在停、
    正在清理，不再说「还没传完、退出会中断」；那颗键的悬停不再说「可以停止」，再点一下也只说正在停。"""
    _pick_kind(monkeypatch)
    fake = FakeClient()
    fake.upload_gate = threading.Event()
    fake.upload_ignores_cancel = True                   # 请求体已经发完：要等服务器回话才收得了尾
    page, fake = _loaded(fake)
    try:
        page.start_upload(_wav(tmp_path))
        assert _spin(lambda: 90 in uploading_ids(page))
        assert brain_tasks.busy_quit_note() == ma.UPLOAD_QUIT_TEXT
        assert upload_button(page).toolTip() == ma.UPLOAD_LABEL
        st = pb.list_state(page)
        trigger_action(st)                             # 停止
        note = brain_tasks.busy_quit_note()
        assert note == ma.UPLOAD_STOPPING_QUIT_TEXT == "正在停止上传录音。"
        assert "还没传完" not in note and "最多等十几秒" not in note
        tip = upload_button(page).toolTip()
        assert tip == ma.UPLOAD_LABEL                      # 悬停只剩名字（铁律 12），不说「可以停止」
        assert page.start_upload() == ma.UPLOAD_WAIT_STOPPING
        assert st.message() == ma.UPLOAD_STOPPING and st.action_text() == ""
    finally:
        fake.upload_gate.set()                          # 假上传不看中断：断言没过也得放它走，不然整套卡死
    assert pb.wait_idle(page, 8000)
    assert brain_tasks.busy_quit_note() == "" and upload_button(page).toolTip() == ma.UPLOAD_LABEL


def test_rerun_hold_holds_when_the_record_was_off_screen_at_timeout(monkeypatch) -> None:
    """复核 #108 / #121：这一场不在「我的」列表里（筛的是别家），重新生成跑着时人回了列表，超时回来那一刻它既不在
    详情也不在列表里。按住记的是发出去那一刻的状态：再打开它读回来还是已复盘，照样按住，不发第二次。"""
    monkeypatch.setattr(ma, "_rerun_hold_s", lambda: 600.0)
    fake = FakeClient()
    fake.rerun_error = BrainError("timeout", TIMEOUT_MSG)
    fake.started["rerun_debrief"] = threading.Event()
    fake.delay["rerun_debrief"] = 0.6
    page, fake = _loaded(fake)
    page.set_customer_filter(2, "金昌达")                # 11 不在这家名下
    assert pb.wait_idle(page, 5000)
    assert pb.card_for(list_widget(page), 11) is None
    _open(page, 11)                                      # 从客户页历史记录那一行点进来
    page.rerun(11)
    assert _spin(lambda: fake.started["rerun_debrief"].is_set())
    page.show_list()
    assert pb.wait_idle(page, 8000)
    assert pb.list_state(page).message() == ma.RERUN_UNSURE
    d = _open(page, 11)
    btn = action_button(d, "重新生成复盘")
    assert not btn.isEnabled() and btn.toolTip() == ""
    page.rerun(11)
    assert pb.detail_state(page).message() == ma.RERUN_MAYBE_RUNNING
    assert pb.wait_idle(page, 3000)
    assert fake.names().count("rerun_debrief") == 1


def test_a_rerun_that_never_reached_the_server_is_a_plain_failure() -> None:
    """复核 #122：连不上、连接超时（`maybe_sent` 为假：服务器肯定什么都没收到）不说「可能还在跑」、不按住；
    什么都没跑，再点一次照发。"""
    offline = brain_errors.offline_msg("106.15.230.133")
    fake = FakeClient()
    fake.rerun_error = BrainError("offline", offline, maybe_sent=False)
    page, fake = _loaded(fake)
    d = _open(page, 11)
    page.rerun(11)
    assert pb.wait_idle(page, 8000)
    msg = pb.detail_state(page).message()
    assert msg == ma.RERUN_FAILED_PREFIX + offline and "可能还在跑" not in msg
    btn = action_button(d, "重新生成复盘")
    assert btn.isEnabled() and btn.toolTip() == ""
    fake.rerun_error = BrainError("timeout", TIMEOUT_MSG, maybe_sent=False)   # 连接超时
    page.rerun(11)
    assert pb.wait_idle(page, 8000)
    assert fake.names().count("rerun_debrief") == 2
    assert pb.detail_state(page).message() == ma.RERUN_FAILED_PREFIX + TIMEOUT_MSG
    assert btn.isEnabled() and btn.toolTip() == ""


def test_a_running_rerun_asks_on_quit() -> None:
    """复核 #124：重新生成跑着的时候那个任务举着 `asks_on_quit`（标题栏 × 也要问：窗口一藏、隐藏的进程等它跑完
    才退，人马上再开一个就没有按住）；跑完就不举了。"""
    fake = FakeClient()
    fake.started["rerun_debrief"] = threading.Event()
    fake.delay["rerun_debrief"] = 0.6
    page, fake = _loaded(fake)
    _open(page, 11)
    page.rerun(11)
    assert _spin(lambda: fake.started["rerun_debrief"].is_set())
    tasks = [t for t in brain_tasks.live_tasks() if t.label == "正在重新生成复盘"]
    assert len(tasks) == 1 and tasks[0].asks_on_quit is True
    assert tasks[0] in brain_tasks.asking_tasks()       # 壳层那一侧（标题栏 ×）按它问
    assert brain_tasks.busy_quit_note() == ma.rerun_quit_note()
    assert pb.wait_idle(page, 8000)
    assert not [t for t in brain_tasks.live_tasks() if t.asks_on_quit]
    assert not brain_tasks.asking_tasks()


def test_switching_account_while_the_page_stays_open_keeps_the_still_uploading_line(
        session, tmp_path, monkeypatch) -> None:
    """复核 #109：页面一直露着（单独窗口里）时在设置页换了账号：按新账号重取列表，不摘「上一个账号的录音还在上传」。"""
    _pick_kind(monkeypatch)
    fake = FakeClient()
    fake.upload_gate = threading.Event()
    page, fake = _loaded(fake)
    page.start_upload(_wav(tmp_path))
    assert _spin(lambda: 90 in uploading_ids(page))
    _to_b(page, session)                                # 没有 on_leave：页面一直露着
    st = pb.list_state(page)
    who = ma.OTHER_ACCOUNT_PREFIX.format(user="sales01")
    assert st.message() == who + ma.UPLOAD_OTHER_STILL
    assert _spin(lambda: pb.card_for(list_widget(page), 13) is not None)
    assert st.message() == who + ma.UPLOAD_OTHER_STILL
    fake.upload_gate.set()
    assert pb.wait_idle(page, 8000)
    assert st.message() == who + ma.UPLOAD_OTHER_DONE


def test_previous_accounts_failures_get_no_login_key(session, tmp_path, monkeypatch) -> None:
    """复核 #110：上一个账号那一趟回来一个 401（它自己的令牌过期了）：新账号只看到一句 warn，不摆「去设置登录」
    ——他登录了也救不回那一个账号的这一趟。上传与重新生成都是。"""
    _pick_kind(monkeypatch)
    fake = FakeClient()
    fake.upload_gate = threading.Event()
    fake.upload_error = BrainError("expired", EXPIRED_MSG, status=401)
    page, fake = _loaded(fake)
    page.start_upload(_wav(tmp_path))
    assert _spin(lambda: 90 in uploading_ids(page))
    page.on_leave()
    _to_b(page, session)
    page.on_enter()
    fake.upload_gate.set()
    assert pb.wait_idle(page, 8000)
    st = pb.list_state(page)
    who = ma.OTHER_ACCOUNT_PREFIX.format(user="sales01")
    assert st.message().startswith(who + "的" + meeting_flow.UPLOAD_FAILED_PREFIX + EXPIRED_MSG), st.message()
    assert st.action_text() == ""
    # 重新生成：A 发出去之后换成 B，A 那边回来 401
    fake2 = FakeClient()
    fake2.rerun_error = BrainError("expired", EXPIRED_MSG, status=401)
    fake2.started["rerun_debrief"] = threading.Event()
    fake2.delay["rerun_debrief"] = 0.6
    session["v"] = ("tok-A", "sales01", "")
    page2, fake2 = _loaded(fake2)
    _open(page2, 11)
    page2.rerun(11)
    assert _spin(lambda: fake2.started["rerun_debrief"].is_set())
    page2.on_leave()
    _to_b(page2, session)
    page2.on_enter()
    assert pb.wait_idle(page2, 8000)
    st2 = pb.list_state(page2)
    assert st2.message() == who + "的记录 #11：" + ma.RERUN_FAILED_PREFIX + EXPIRED_MSG
    assert st2.action_text() == ""


def test_rerun_hold_is_kept_per_account(session, monkeypatch) -> None:
    """复核 #111 / #123：A 按住的那一场，换成 B 再换回 A 还按住（说过「先停几分钟」）；B 的服务器上碰巧也有一场
    同编号的（别家公司的服务器），那是 B 自己的，不按住。"""
    monkeypatch.setattr(ma, "_rerun_hold_s", lambda: 600.0)
    fake = FakeClient()
    fake.rerun_error = BrainError("timeout", TIMEOUT_MSG)
    page, fake = _loaded(fake)
    _open(page, 11)
    page.rerun(11)
    assert pb.wait_idle(page, 8000)
    page.on_leave()
    fake_b = _to_b(page, session, ids=(11, 13))
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    d = _open(page, 11)
    btn = action_button(d, "重新生成复盘")
    assert btn.isEnabled() and btn.toolTip() == ""
    page.rerun(11)
    assert pb.wait_idle(page, 8000)
    assert fake_b.names().count("rerun_debrief") == 1
    page.on_leave()
    page.client_factory = lambda: fake
    session["v"] = ("tok-A2", "sales01", "")             # 换回 A
    page.on_identity_changed()
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    d = _open(page, 11)
    btn = action_button(d, "重新生成复盘")
    assert not btn.isEnabled() and btn.toolTip() == ""
    page.rerun(11)
    assert pb.detail_state(page).message() == ma.RERUN_MAYBE_RUNNING
    assert pb.wait_idle(page, 3000)
    assert fake.names().count("rerun_debrief") == 1


def test_an_unsure_rerun_that_lands_under_another_account_still_holds_for_it(session, monkeypatch) -> None:
    """复核 #111 / #123：A 的重新生成跑到一半换成 B，超时回来：B 那边的话不许许诺一颗 B 没有的键；A 换回来时那颗键
    按住着（那句话说了「换回那个账号之后先别急着再点」，得兑现）。"""
    monkeypatch.setattr(ma, "_rerun_hold_s", lambda: 600.0)
    fake = FakeClient()
    fake.rerun_error = BrainError("timeout", TIMEOUT_MSG)
    fake.started["rerun_debrief"] = threading.Event()
    fake.delay["rerun_debrief"] = 0.6
    page, fake = _loaded(fake)
    _open(page, 11)
    page.rerun(11)
    assert _spin(lambda: fake.started["rerun_debrief"].is_set())
    page.on_leave()
    _to_b(page, session)
    page.on_enter()
    assert pb.wait_idle(page, 8000)
    msg = pb.list_state(page).message()
    assert msg == ma.OTHER_ACCOUNT_PREFIX.format(user="sales01") + "的记录 #11：" + ma.RERUN_OTHER_UNSURE
    assert "这一场的「重新生成复盘」" not in msg
    page.on_leave()
    page.client_factory = lambda: fake
    session["v"] = ("tok-A2", "sales01", "")
    page.on_identity_changed()
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    d = _open(page, 11)
    assert not action_button(d, "重新生成复盘").isEnabled()
    page.rerun(11)
    assert pb.detail_state(page).message() == ma.RERUN_MAYBE_RUNNING
    assert pb.wait_idle(page, 3000)
    assert fake.names().count("rerun_debrief") == 1


def test_admin_team_param_with_a_meeting_id_opens_mine_without_listing_the_team(monkeypatch) -> None:
    """复核 #112：管理员带着 `{"team": True, "meeting_id": N}` 进页：打开的是「我的」那一场，不先切团队共享
    （原先说「正在列团队共享的记录」、发一次共享列表，接着又被打开那一场切回「我的」）；带着客户编号、人本来就停在
    团队共享上时，筛选落在「我的」上，同样不白取共享列表。"""
    _admin(monkeypatch)
    fake = FakeClient()
    fake.archive_items = [_archive(7)]
    page, fake = _page(fake)
    said = page.on_enter({"team": True, "meeting_id": 11})
    assert pb.wait_idle(page, 5000)
    assert ma.TEAM_SKIPS_FOR_OPEN.format(mid=11) in said and "团队共享的记录……" not in said
    assert "list_archive" not in fake.names()
    assert current_scope(page) == "mine" and pb.current_view(page) == "detail"
    page.show_view("team")
    assert pb.wait_idle(page, 5000)
    n = fake.names().count("list_archive")
    said = page.apply_params({"team": True, "customer_id": 1, "customer_name": "山东冠鲁",
                              "meeting_id": 11})
    assert pb.wait_idle(page, 5000)
    assert ma.TEAM_SKIPS_FOR_OPEN.format(mid=11) in said and "团队共享记录" not in said
    assert fake.names().count("list_archive") == n
    assert ("list_meetings", 1, 50, 0) in fake.calls
    assert current_scope(page) == "mine" and pb.current_view(page) == "detail"
    assert customer_filter(page) == (1, "山东冠鲁")


def test_a_failed_list_read_during_an_upload_is_said_next_to_the_stop_key(tmp_path, monkeypatch) -> None:
    """复核 #113：「正在上传」那一句护着不摘（「停止」只挂在它上面），这时换了筛选、列表没取回来：原因接在它后面说，
    不许整趟上传期间一个字都看不见（筛过的空列表像是「没有记录」）。"""
    _pick_kind(monkeypatch)
    fake = FakeClient()
    fake.upload_gate = threading.Event()
    page, fake = _loaded(fake)
    page.start_upload(_wav(tmp_path))
    assert _spin(lambda: 90 in uploading_ids(page))
    boom = brain_errors.server_msg(500)
    fake.list_error = BrainError("server", boom, status=500)
    page.set_customer_filter(1, "山东冠鲁")
    st = pb.list_state(page)
    assert _spin(lambda: ma.LIST_FAILED + boom in st.message()), st.message()
    assert st.is_loading() and st.action_text() == ma.UPLOAD_STOP_ACTION
    fake.list_error = None
    page.refresh()
    assert _spin(lambda: pb.card_for(list_widget(page), 11) is not None)
    assert ma.LIST_FAILED not in st.message() and st.action_text() == ma.UPLOAD_STOP_ACTION
    fake.upload_gate.set()
    assert pb.wait_idle(page, 8000)


def test_rerun_hold_on_a_failed_record_lets_go_on_a_list_only_read(monkeypatch) -> None:
    """复核 #115（钉住变异 M4）：人在列表上、只重取了列表，读回来那一场的状态变了（服务器那一轮跑完了）也要放开。"""
    monkeypatch.setattr(ma, "_rerun_hold_s", lambda: 600.0)
    fake = FakeClient()
    fake.rerun_error = BrainError("timeout", TIMEOUT_MSG)
    fake.started["rerun_debrief"] = threading.Event()
    fake.delay["rerun_debrief"] = 0.4
    page, fake = _loaded(fake)
    _open(page, 14)
    page.rerun(14)
    assert _spin(lambda: fake.started["rerun_debrief"].is_set())
    page.show_list()
    assert pb.wait_idle(page, 8000)
    page.rerun(14)
    assert pb.list_state(page).message() == ma.RERUN_MAYBE_RUNNING
    fake._touch_summary(14, {"status": "analyzed", "fail_reason": None})   # noqa: SLF001
    n_detail = fake.names().count("get_meeting")
    page.refresh()
    assert pb.wait_idle(page, 5000)
    assert fake.names().count("get_meeting") == n_detail            # 只取了列表
    fake.rerun_error = None
    page.rerun(14)
    assert pb.wait_idle(page, 8000)
    assert fake.names().count("rerun_debrief") == 2
    assert pb.list_state(page).message() == ma.RERUN_DONE


def test_rerun_hold_lets_go_on_a_detail_only_read(monkeypatch) -> None:
    """复核 #115（钉住变异 M4b）：开着那一场、只重取了这一场（「重新取这一场」），读回来的状态变了也要放开。"""
    monkeypatch.setattr(ma, "_rerun_hold_s", lambda: 600.0)
    fake = FakeClient()
    fake.rerun_error = BrainError("timeout", TIMEOUT_MSG)
    page, fake = _loaded(fake)
    d = _open(page, 14)
    page.rerun(14)
    assert pb.wait_idle(page, 8000)
    assert not action_button(d, "重新生成复盘").isEnabled()
    fake.details[14] = dict(next(s for s in fake.summaries if s["id"] == 14),
                            status="analyzed", fail_reason=None)
    n_list = fake.names().count("list_meetings")
    page._on_detail_refresh()                            # noqa: SLF001 - 详情上那颗「重新取这一场」
    assert pb.wait_idle(page, 5000)
    assert fake.names().count("list_meetings") == n_list
    btn = action_button(d, "重新生成复盘")
    assert d.status_text() == "已复盘" and btn.isEnabled() and btn.toolTip() == ""


def test_a_record_created_after_the_account_switched_is_not_marked_on_the_new_list(
        session, tmp_path, monkeypatch) -> None:
    """复核 #115（钉住变异 M5）：换账号的时候那一场还没建好，建好的信号晚到：不在新账号的列表上标「上传中」、不重取。"""
    _pick_kind(monkeypatch)
    fake = FakeClient()
    fake.upload_gate = threading.Event()
    real_create = fake.create_meeting
    started, release = threading.Event(), threading.Event()

    def slow_create(**kw):
        started.set()
        release.wait(5)
        return real_create(**kw)

    fake.create_meeting = slow_create
    page, fake = _loaded(fake)
    page.start_upload(_wav(tmp_path))
    assert _spin(started.is_set)
    page.on_leave()
    fake_b = _to_b(page, session)
    page.on_enter()
    assert _spin(lambda: pb.card_for(list_widget(page), 13) is not None)
    n = fake_b.names().count("list_meetings")
    release.set()
    assert _spin(lambda: any(c[0] == "upload_audio" for c in fake.calls))
    _spin(lambda: False, 0.3)
    assert uploading_ids(page) == set() and pb.card_for(list_widget(page), 90) is None
    assert fake_b.names().count("list_meetings") == n
    fake.upload_gate.set()
    assert pb.wait_idle(page, 8000)
    assert ("get_meeting", 90) not in fake_b.calls


def test_switching_account_during_the_transcript_check_drops_it_quietly(session) -> None:
    """复核 #115（钉住变异 M15）：失败的场点了重新生成、还在看有没有转写时换了账号：那次读取跟别的读取一样作废，
    不在新账号的列表上说「没有接着重新生成」（那一场新账号看不到），两边都不发重新生成。"""
    fake = FakeClient()
    page, fake = _loaded(fake)
    _open(page, 14)
    fake.started["get_transcript"] = threading.Event()
    fake.delay["get_transcript"] = 0.5
    page.rerun(14)
    assert _spin(lambda: fake.started["get_transcript"].is_set())
    page.on_leave()
    fake_b = _to_b(page, session)
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    assert "重新生成" not in pb.list_state(page).message()
    assert "rerun_debrief" not in fake.names() and "rerun_debrief" not in fake_b.names()


def test_finish_blocked_says_the_outcome_without_saying_broke_off() -> None:
    """复核 #119：能生成复盘的导入场是「传完了、还停在录音中」，不是「中途断了」。2026-09-28 铁律 12 起
    点到不能生成的场只说结果（不再把能生成的几种条件念一遍），闸（`finish` 的判据）一道没动。"""
    page, fake = _loaded()
    page.finish(11)                                      # 已复盘：这里生成不了
    msg = pb.list_state(page).message()
    assert msg == meeting_flow.FINISH_BLOCKED == "这一场现在生成不了复盘。"
    assert "中途断" not in msg
    assert pb.wait_idle(page, 3000)
    assert "finish_meeting" not in fake.names()


def test_team_list_keeps_what_was_loaded_on_switch_refresh_and_reentry(monkeypatch) -> None:
    """复核 #125：团队共享加载了三页，切到「我的」再切回来、点刷新、离开再回来，都按手上已有的条数重取，
    不缩回第一页（同「我的」那边）。"""
    _admin(monkeypatch)
    _small_pages(monkeypatch, 3)
    fake = FakeClient()
    fake.archive_items = [_archive(70 + i, started_at=f"2026-09-{25 - i:02d} 10:00:00") for i in range(9)]
    page, fake = _loaded(fake)
    page.show_view("team")
    assert pb.wait_idle(page, 5000)
    lst = team_list_widget(page)
    for _ in range(2):
        pb.more_button(lst).click()
        assert pb.wait_idle(page, 5000)
    assert len(team_items(page)) == 9
    steps = (lambda: (page.show_view("mine"), pb.wait_idle(page, 5000), page.show_view("team")),
             page.refresh,
             lambda: (page.on_leave(), page.on_enter()))
    for step in steps:
        step()
        assert pb.wait_idle(page, 5000)
        assert len(team_items(page)) == 9 and len(lst.cards()) == 9
        last = [c[1] for c in fake.calls if c[0] == "list_archive"][-1]
        assert last["limit"] == 9 and last["offset"] == 0


def test_logging_out_mid_upload_keeps_the_stop_key_reachable(session, tmp_path, monkeypatch) -> None:
    """复核 #126：传着的时候在设置页登出：那一趟拿的是旧令牌，照样在传。同一个人登录回来，状态条空着就把进度连
    「停止」挂回去；再登出一次，点「上传录音」也把它挂回来（先看是不是正在传，再看有没有登录）。"""
    _pick_kind(monkeypatch)
    fake = FakeClient()
    fake.upload_gate = threading.Event()
    page, fake = _page(fake)
    monkeypatch.setattr(MeetingsActivity, "_offline_reason",
                        lambda self: "" if session["v"][0] else session["v"][2])
    page.on_enter()
    assert pb.wait_idle(page, 3000)
    page.start_upload(_wav(tmp_path))
    assert _spin(lambda: 90 in uploading_ids(page))
    st = pb.list_state(page)
    out = ("", "", "这台机器还没登录公司账号。")
    session["v"] = out
    page.on_identity_changed()
    assert _login_error_shown(st)
    session["v"] = ("tok-A", "sales01", "")             # 同一个人登录回来
    page.on_identity_changed()
    assert st.is_loading() and st.action_text() == ma.UPLOAD_STOP_ACTION
    session["v"] = out                                   # 再登出一次
    page.on_identity_changed()
    assert _login_error_shown(st)
    assert page.start_upload() == ma.UPLOAD_ONE_AT_A_TIME
    assert st.is_loading() and st.action_text() == ma.UPLOAD_STOP_ACTION
    assert page.upload_running()
    trigger_action(st)
    fake.upload_gate.set()
    assert pb.wait_idle(page, 8000)
    assert st.message().startswith(ma.UPLOAD_STOPPED_PREFIX)


def test_an_upload_that_finishes_while_logged_out_keeps_the_login_line(session, tmp_path, monkeypatch) -> None:
    """复核 #126：登出之后那一趟传完了：身份失效那句连「去设置登录」留着、结果接在前面说；不说「本页会自动刷新」
    （轮询停着），不打开那一场（读它也是「没登录」，人会被拽进一句「记录 #90 没取回来」）。登录回来那半句划掉、
    结果留着。"""
    _pick_kind(monkeypatch)
    fake = FakeClient()
    fake.upload_gate = threading.Event()
    page, fake = _page(fake)
    monkeypatch.setattr(MeetingsActivity, "_offline_reason",
                        lambda self: "" if session["v"][0] else session["v"][2])
    page.on_enter()
    assert pb.wait_idle(page, 3000)
    page.start_upload(_wav(tmp_path))
    assert _spin(lambda: 90 in uploading_ids(page))
    session["v"] = ("", "", "这台机器还没登录公司账号。")
    page.on_identity_changed()
    fake.upload_gate.set()
    assert pb.wait_idle(page, 8000)
    assert ("finish_meeting", 90) in fake.calls
    st = pb.list_state(page)
    msg = st.message()
    assert msg.startswith(ma.UPLOAD_DONE_LOGGED_OUT + ma.IDENTITY_LOST_PREFIX), msg
    assert "本页会自动刷新" not in msg and _login_error_shown(st)
    assert pb.current_view(page) == "list" and ("get_meeting", 90) not in fake.calls
    session["v"] = ("tok-A", "sales01", "")
    page.on_identity_changed()
    assert pb.wait_idle(page, 5000)
    assert st.message() == ma.UPLOAD_DONE_LOGGED_OUT and st.action_text() == ""


def test_changing_purpose_while_a_rerun_is_held_does_not_point_at_the_grey_key(monkeypatch) -> None:
    """复核 #127 的页面这一侧：按住的那几分钟里改了目的，那句话不许说「点「重新生成复盘」」（那颗键灰着）。"""
    monkeypatch.setattr(ma, "_rerun_hold_s", lambda: 600.0)
    monkeypatch.setattr(ChoiceDialog, "choose", staticmethod(lambda *a, **k: "需求洽谈"))
    fake = FakeClient()
    fake.rerun_error = BrainError("timeout", TIMEOUT_MSG)
    page, fake = _loaded(fake)
    _open(page, 11)
    page.rerun(11)
    assert pb.wait_idle(page, 8000)
    page.run_info_action("purpose")
    assert pb.wait_idle(page, 5000)
    msg = pb.detail_state(page).message()
    assert msg == "目的已改成「需求洽谈」。" and "改了之后复盘不会自动重算" not in msg, msg
    assert "「重新生成复盘」" not in msg and "刷新" not in msg     # 不指路（铁律 12）


def test_the_rerun_hold_has_a_floor_when_the_timeout_is_set_short(monkeypatch) -> None:
    """复核 #128：按住从发出去那一刻算，至少 `RERUN_HOLD_MIN_S`（高过 nginx 的 300 秒）——`timeout.rerun_s` 被调短时
    按住不跟着缩到几十秒（一次正常的重新生成就要一两分钟）；调长了按两倍给。"""
    from bll.brain.settings import settings_from

    assert ma.RERUN_HOLD_MIN_S >= 300
    # 两道下限分开钉（三次复核 #201）：配置那一道把 120 以下的退回缺省 180；页面这一道在配置收得下的范围里
    # （120～180，两倍还不到 360）照样兜住——原先拿 1 / 30 / 60 试，被配置那一道先挡成 180，页面这一道删了也照样绿
    assert settings_from({"timeout": {"rerun_s": 30}}).rerun_s == 180.0
    for rerun_s in (120, 150, 179.9):
        assert settings_from({"timeout": {"rerun_s": rerun_s}}).rerun_s == rerun_s
        monkeypatch.setattr(ma, "_settings", lambda _v=rerun_s: settings_from({"timeout": {"rerun_s": _v}}))
        assert ma._rerun_hold_s() == ma.RERUN_HOLD_MIN_S, rerun_s   # noqa: SLF001
    monkeypatch.setattr(ma, "_settings", lambda: settings_from({"timeout": {"rerun_s": 280}}))
    assert ma._rerun_hold_s() == 560.0                              # noqa: SLF001


def test_a_hold_with_an_unknown_status_only_ends_on_the_clock(monkeypatch) -> None:
    """复核 #108 的另一半：发的时候不知道这一场的状态（空串）——读回来什么都算「不一样」，拿它比就是读一次就放开；
    这种只等到点。"""
    monkeypatch.setattr(ma, "_rerun_hold_s", lambda: 600.0)
    page, fake = _loaded()
    page._hold_rerun(11, page._user, time.monotonic(), "")        # noqa: SLF001
    d = _open(page, 11)                                            # 读回来已复盘
    assert not action_button(d, "重新生成复盘").isEnabled()
    page.rerun(11)
    assert pb.detail_state(page).message() == ma.RERUN_MAYBE_RUNNING
    assert pb.wait_idle(page, 3000)
    assert "rerun_debrief" not in fake.names()


def test_the_logged_out_upload_result_survives_logging_back_in_on_an_empty_list(
        session, tmp_path, monkeypatch) -> None:
    """复核 #126 的边角：列表是空的（筛的这家还没有记录），登录回来那次取数不安静——登录失效期间回来的上传结果
    也不许被这一取顺手摘掉。"""
    _pick_kind(monkeypatch)
    fake = FakeClient()
    fake.upload_gate = threading.Event()
    page, fake = _page(fake)
    monkeypatch.setattr(MeetingsActivity, "_offline_reason",
                        lambda self: "" if session["v"][0] else session["v"][2])
    page.on_enter({"customer_id": 42, "customer_name": "没有记录的客户"})
    assert pb.wait_idle(page, 3000)
    assert page.items() == []
    page.start_upload(_wav(tmp_path))
    assert _spin(lambda: 90 in uploading_ids(page))
    # 开始上传时先不筛了（三次复核 #214）；人再筛回这家（它名下一场都没有），列表又是空的
    page.set_customer_filter(42, "没有记录的客户")
    assert _spin(lambda: page._loaded_once)                         # noqa: SLF001
    assert page.items() == []
    session["v"] = ("", "", "这台机器还没登录公司账号。")
    page.on_identity_changed()
    fake.upload_gate.set()
    assert pb.wait_idle(page, 8000)
    st = pb.list_state(page)
    assert st.message().startswith(ma.UPLOAD_DONE_LOGGED_OUT + ma.IDENTITY_LOST_BARE), st.message()
    session["v"] = ("tok-A", "sales01", "")
    page.on_identity_changed()
    assert pb.wait_idle(page, 5000)
    assert st.message() == ma.UPLOAD_DONE_LOGGED_OUT


# ── S7 三次复核之后（2026-09-27）：行为上的修正每条都先拿修之前的页面代码跑过、是红的 ──────────────────────

from ui.widgets.brain.visit_list import STOPPING_LINE  # noqa: E402


def test_a_kept_line_does_not_hide_the_new_accounts_failed_list_read(session, tmp_path, monkeypatch) -> None:
    """复核 #204 (a)：页面一直露着时换了账号，新账号的列表 500 了：「上一个账号的录音还在上传」那一句留着，
    没取回来的原因连「重试」接在后面说——原先只剩那一句，空列表像是「没有记录」，也没有「重试」。"""
    _pick_kind(monkeypatch)
    fake = FakeClient()
    fake.upload_gate = threading.Event()
    page, fake = _loaded(fake)
    page.start_upload(_wav(tmp_path))
    assert _spin(lambda: 90 in uploading_ids(page))
    boom = brain_errors.server_msg(500)
    fake_b = FakeClient()
    fake_b.summaries = [s for s in fake_b.summaries if s["id"] == 13]
    fake_b.list_error = BrainError("server", boom, status=500)
    page.client_factory = lambda: fake_b
    session["v"] = ("tok-B", "sales02", "")
    page.on_identity_changed()                          # 没有 on_leave：页面一直露着
    st = pb.list_state(page)
    who = ma.OTHER_ACCOUNT_PREFIX.format(user="sales01")
    assert _spin(lambda: ma.LIST_FAILED + boom in st.message()), st.message()
    assert st.message().startswith(who + ma.UPLOAD_OTHER_STILL) and st.action_text() == "重试"
    fake_b.list_error = None
    trigger_action(st)
    assert _spin(lambda: pb.card_for(list_widget(page), 13) is not None)
    assert ma.LIST_FAILED not in st.message()
    fake.upload_gate.set()
    assert pb.wait_idle(page, 8000)
    assert st.message() == who + ma.UPLOAD_OTHER_DONE


def test_a_refusal_said_while_logged_out_does_not_outlive_logging_back_in(session, monkeypatch) -> None:
    """复核 #204 (b)：登出时点「上传录音」回的「上传不了：还没登录」，同一个人登录回来、列表空着（这次取数不安静）
    时不许留下来——那时它已经是假话了。只留上传 / 重新生成的结果（那条另有用例）。"""
    page, fake = _page()
    monkeypatch.setattr(MeetingsActivity, "_offline_reason",
                        lambda self: "" if session["v"][0] else session["v"][2])
    page.on_enter({"customer_id": 42, "customer_name": "没有记录的客户"})
    assert pb.wait_idle(page, 3000)
    session["v"] = ("", "", "这台机器还没登录公司账号。")
    page.on_identity_changed()
    assert page.start_upload("C:/nope.wav").startswith(ma.UPLOAD_CANT_PREFIX)
    session["v"] = ("tok-A", "sales01", "")
    page.on_identity_changed()
    assert pb.wait_idle(page, 3000)
    assert pb.list_state(page).message() == "「没有记录的客户」名下还没有你录的记录。"


def test_changing_purpose_while_a_rerun_runs_does_not_point_at_the_grey_key(monkeypatch) -> None:
    """复核 #205：重新生成正在跑（那颗键灰着说「正在生成」）时改了目的，那句话不许说「点「重新生成复盘」」。"""
    monkeypatch.setattr(ChoiceDialog, "choose", staticmethod(lambda *a, **k: "需求洽谈"))
    fake = FakeClient()
    gate = threading.Event()
    real = fake.rerun_debrief

    def slow(mid, use_attachments=True):
        gate.wait(5)
        return real(mid, use_attachments)

    fake.rerun_debrief = slow
    page, fake = _loaded(fake)
    d = _open(page, 11)
    try:
        page.rerun(11)
        assert not action_button(d, "重新生成复盘").isEnabled()
        page.run_info_action("purpose")
        assert _spin(lambda: "目的已改成" in pb.detail_state(page).message())
        msg = pb.detail_state(page).message()
        assert "没有跟着重算" not in msg, msg
        assert "改了之后复盘不会自动重算" not in msg and "「重新生成复盘」" not in msg
    finally:
        gate.set()
    assert pb.wait_idle(page, 8000)


def test_a_finished_rerun_does_not_blank_another_record_being_opened() -> None:
    """复核 #207：重新生成跑着时人回了列表、又开了另一场，那一场的读取还在路上时重新生成回来了：只作废跑的那一场的
    详情读取——原先一律作废，另一场读回来被当成过期丢掉，详情一片空白、一个字都不说。"""
    fake = FakeClient()
    fake.started["rerun_debrief"] = threading.Event()
    fake.delay["rerun_debrief"] = 0.6
    page, fake = _loaded(fake)
    _open(page, 11)
    page.rerun(11)
    assert _spin(lambda: fake.started["rerun_debrief"].is_set())
    page.show_list()
    fake.delay["get_meeting"] = 1.5
    page.open_meeting(16)
    assert pb.wait_idle(page, 8000)
    d = detail_widget(page)
    assert pb.current_view(page) == "detail" and d.meeting() is not None and d.mid() == 16
    assert page._list_note[1] == ma.RERUN_DONE          # noqa: SLF001 - 结果记在列表上，回去就看得到


def test_a_load_more_retry_that_works_drops_the_old_error(monkeypatch) -> None:
    """复核 #208：「加载更多」没取回来、点「重试」取成了，那句「更早的……没取回来」连「重试」要摘掉——原先一直挂着，
    再点「重试」就是悄悄又取一页。「我的」与团队共享两边都是。"""
    _admin(monkeypatch)
    _small_pages(monkeypatch)
    fake = _six_meetings()
    fake.archive_items = [_archive(70 + i, started_at=f"2026-09-{25 - i:02d} 10:00:00") for i in range(6)]
    page, fake = _loaded(fake)
    st = pb.list_state(page)
    fake.list_error = BrainError("offline", "连不上明言大脑服务器。")
    pb.more_button(list_widget(page)).click()
    assert pb.wait_idle(page, 5000)
    assert st.message().startswith(ma.MORE_FAILED) and st.action_text() == "重试"
    fake.list_error = None
    trigger_action(st)
    assert pb.wait_idle(page, 5000)
    assert _ids(page) == [6, 5, 4, 3, 2, 1]
    assert ma.MORE_FAILED not in st.message() and st.action_text() == ""
    page.show_view("team")
    assert pb.wait_idle(page, 5000)
    ts = team_state(page)
    fake.archive_error = BrainError("offline", "连不上明言大脑服务器。")
    pb.more_button(team_list_widget(page)).click()
    assert pb.wait_idle(page, 5000)
    assert ts.message().startswith(ma.TEAM_MORE_FAILED) and ts.action_text() == "重试"
    fake.archive_error = None
    trigger_action(ts)
    assert pb.wait_idle(page, 5000)
    assert len(team_items(page)) == 6
    assert ma.TEAM_MORE_FAILED not in ts.message() and ts.action_text() == ""


def test_logging_out_then_in_as_someone_else_keeps_the_previous_accounts_result(
        session, tmp_path, monkeypatch) -> None:
    """复核 #209：先登出、再登另一个账号：登录失效期间回来的上传 / 重新生成结果是上一个账号的，换账号时原先一并清掉、
    一个字不说。现在记在「上一个账号（名字）的记录 #N」头上接着说（不摆键）；登出时说的别的话（不是结果）不带过去。"""
    _pick_kind(monkeypatch)
    who = ma.OTHER_ACCOUNT_PREFIX.format(user="sales01")
    out = ("", "", "这台机器还没登录公司账号。")
    fake = FakeClient()
    fake.upload_gate = threading.Event()
    page, fake = _page(fake)
    monkeypatch.setattr(MeetingsActivity, "_offline_reason",
                        lambda self: "" if session["v"][0] else session["v"][2])
    page.on_enter()
    assert pb.wait_idle(page, 3000)
    page.start_upload(_wav(tmp_path))
    assert _spin(lambda: 90 in uploading_ids(page))
    session["v"] = out
    page.on_identity_changed()
    fake.upload_gate.set()
    assert pb.wait_idle(page, 8000)
    assert pb.list_state(page).message().startswith(ma.UPLOAD_DONE_LOGGED_OUT)
    fake_b = _to_b(page, session)
    assert pb.wait_idle(page, 5000)
    st = pb.list_state(page)
    assert st.message() == who + "的记录 #90：" + ma.UPLOAD_DONE_LOGGED_OUT and st.action_text() == ""
    assert ("get_meeting", 90) not in fake_b.calls and pb.card_for(list_widget(page), 13) is not None
    # 重新生成：开着 #11 跑着的时候登出，跑完了（结果说在详情上）；列表上说过一句挡下来的话（不是结果）；再登 B
    fake2 = FakeClient()
    fake2.started["rerun_debrief"] = threading.Event()
    fake2.delay["rerun_debrief"] = 0.6
    session["v"] = ("tok-A", "sales01", "")
    page2, fake2 = _loaded(fake2)
    _open(page2, 11)
    page2.rerun(11)
    assert _spin(lambda: fake2.started["rerun_debrief"].is_set())
    session["v"] = out
    page2.on_identity_changed()
    assert pb.wait_idle(page2, 8000)
    # 登录失效期间回来的：身份失效那句连「去设置登录」接在后面（四次复核 F3，同上传）
    assert pb.detail_state(page2).message().startswith(ma.RERUN_DONE + ma.IDENTITY_LOST_PREFIX)
    assert _login_error_shown(pb.detail_state(page2))
    page2.rerun(16)                                     # 录音超时已停的场：挡下来，说在列表上
    assert pb.list_state(page2).message() == meeting_flow.RERUN_BLOCKED
    _to_b(page2, session)
    assert pb.wait_idle(page2, 5000)
    assert pb.list_state(page2).message() == who + "的记录 #11：" + ma.RERUN_DONE
    assert pb.list_state(page2).action_text() == ""


def test_a_carried_result_is_not_lost_behind_the_returning_uploaders_stop_key(
        session, tmp_path, monkeypatch) -> None:
    """复核 #209 的边角：换回来的正是还在上传的那个人（「正在上传」连「停止」顶不得），上一个账号登录失效期间回来的
    结果先并排说，这一趟收尾时接在上传结果前面——不能只放在跳过来带的那句话的位置上（离开页面就摘）。"""
    _pick_kind(monkeypatch)
    fake = FakeClient()
    fake.upload_gate = threading.Event()
    page, fake = _loaded(fake)
    page.start_upload(_wav(tmp_path))                  # sales01 开的这一趟
    assert _spin(lambda: 90 in uploading_ids(page))
    fake_b = _to_b(page, session, ids=(11, 13))         # 换成 sales02
    assert _spin(lambda: pb.card_for(list_widget(page), 11) is not None)
    fake_b.started["rerun_debrief"] = threading.Event()
    fake_b.delay["rerun_debrief"] = 0.6
    page.open_meeting(11)
    assert _spin(lambda: detail_widget(page).meeting() is not None)
    page.rerun(11)
    assert _spin(lambda: fake_b.started["rerun_debrief"].is_set())
    session["v"] = ("", "", "这台机器还没登录公司账号。")
    page.on_identity_changed()                          # sales02 登出，重新生成在登录失效期间回来
    # 接在身份失效那句前面、「去设置登录」留着（四次复核 F3，同上传）
    assert _spin(lambda: pb.detail_state(page).message().startswith(ma.RERUN_DONE + ma.IDENTITY_LOST_PREFIX))
    page.client_factory = lambda: fake
    session["v"] = ("tok-A2", "sales01", "")            # 登回开那一趟的 sales01
    page.on_identity_changed()
    carried = ma.OTHER_ACCOUNT_PREFIX.format(user="sales02") + "的记录 #11：" + ma.RERUN_DONE
    st = pb.list_state(page)
    assert st.message().startswith(carried) and st.action_text() == ma.UPLOAD_STOP_ACTION
    page.on_leave()
    page.on_enter()                                     # 去了趟别处再回来：并排的那一句按规矩摘了
    fake.upload_gate.set()
    assert pb.wait_idle(page, 8000)
    assert page._list_note[1] == carried + ma.UPLOAD_DONE          # noqa: SLF001 - 收尾时接在结果前面


def test_after_stop_the_card_and_detail_say_the_record_is_being_deleted(tmp_path, monkeypatch) -> None:
    """复核 #210：按了「停止」、那一趟还在收尾时，卡片与详情不许还说「传完会自动提交生成复盘」（状态条正说「正在停止」）；
    拒动作那句、「···」菜单的悬停也换成「会被删掉」。"""
    _pick_kind(monkeypatch)
    fake = FakeClient()
    fake.upload_gate = threading.Event()
    fake.upload_ignores_cancel = True                   # 请求体已经发完：要等服务器回话才收得了尾
    page, fake = _loaded(fake)
    try:
        page.start_upload(_wav(tmp_path))
        assert _spin(lambda: pb.card_for(list_widget(page), 90) is not None)
        page.open_meeting(90)
        d = detail_widget(page)
        assert _spin(lambda: d.meeting() is not None)
        assert d.is_uploading() and any(UPLOADING_LINE in t for t in pb.visible_texts(d))
        page.cancel_upload()
        texts = pb.visible_texts(d)
        assert d.is_stopping() and any(STOPPING_LINE in t for t in texts)
        assert not any(UPLOADING_LINE in t for t in texts)
        page.delete(90)
        assert pb.detail_state(page).message() == STOPPING_LINE + "。"        # 拒的原因 = 卡片上那一行
        card = pb.card_for(list_widget(page), 90)
        assert card is not None and card.is_stopping() and card.note_text() == STOPPING_LINE
        menu = page.show_card_menu(90)
        acts = [a for a in menu.actions() if not a.isSeparator()]
        assert acts and all(not a.isEnabled() and a.text().startswith(a.toolTip()) for a in acts)
        assert "delete_meeting" not in fake.names()
    finally:
        fake.upload_gate.set()                          # 假上传不看中断：断言没过也得放它走
    assert pb.wait_idle(page, 8000)
    assert uploading_ids(page) == set() and pb.card_for(list_widget(page), 90) is None


def test_uploading_under_a_filter_drops_the_filter_so_the_card_shows(tmp_path, monkeypatch) -> None:
    """复核 #214：只看「山东冠鲁」、状态筛「已复盘」时开始上传：新传的那一场没挂客户、还在录音中，筛着就看不见「上传中」
    那张卡（传完的自动刷新也盯不到它）。先不筛了、照实说一句（说在「正在上传」那一句前面，「停止」照样在）；
    客户仍然不预挂。"""
    _pick_kind(monkeypatch)
    fake = FakeClient()
    fake.upload_gate = threading.Event()
    page, fake = _loaded(fake)
    page.set_customer_filter(1, "山东冠鲁")
    status_chips(page).set_value("analyzed", emit=True)
    assert pb.wait_idle(page, 5000)
    said = page.start_upload(_wav(tmp_path))
    cleared = ma.UPLOAD_CLEARED_FILTER.format(what="只看「山东冠鲁」、状态「已复盘」")
    assert said == ma.UPLOAD_STARTED + "。" + cleared
    assert customer_filter(page) is None and (status_chips(page).value() or "") == ""
    assert _spin(lambda: pb.card_for(list_widget(page), 90) is not None)
    assert pb.card_for(list_widget(page), 90).status_text() == "上传中"
    st = pb.list_state(page)
    assert st.message().startswith(cleared) and st.is_loading()
    assert st.action_text() == ma.UPLOAD_STOP_ACTION
    fake.upload_gate.set()
    assert pb.wait_idle(page, 8000)
    creates = [c for c in fake.calls if c[0] == "create_meeting"]
    assert creates and all("customer_id" not in c[1] for c in creates)


def test_upload_param_queues_the_file_picker_instead_of_opening_it_in_apply_params(monkeypatch) -> None:
    """复核 #215：`focus: upload` 不在 apply_params 里当场弹选文件窗（那时还在壳层切页那一串调用里，当场 exec 会把导航
    卡在半路、调用方拿不到返回值）：排到事件循环下一轮再弹，当场回「正在打开选录音文件的窗口」。"""
    opened: list = []

    class _Picker:
        @staticmethod
        def getOpenFileName(*a, **k):                   # noqa: N802 - 照 Qt 的名字
            opened.append(a)
            return "", ""

    monkeypatch.setattr(ma, "QFileDialog", _Picker)
    seen = _pick_kind(monkeypatch)
    page, fake = _page()
    page._exec_dialogs = True                           # noqa: SLF001 - 真弹那条路（选文件窗换成了假的）
    said = page.apply_params({"focus": "upload"})
    assert said == ma.UPLOAD_PICKER_QUEUED + "。"
    assert opened == []                                 # apply_params 里一扇窗都没弹
    assert _spin(lambda: len(opened) == 1)
    _spin(lambda: False, 0.1)
    assert len(opened) == 1 and seen == []              # 没选文件：类型窗不弹、不传
    assert not page.upload_running() and fake.calls == []


def test_upload_and_rerun_results_are_said_where_the_user_is_looking(tmp_path, monkeypatch) -> None:
    """第一轮复核 #17 (a)/(b)：结果照旧记在「我的」列表上（回去就看得到），可人开着的正是上传的那一场、或者停在团队共享
    时，原先只说在藏着的列表上，眼前一个字都没有。现在那一处也说一句：上传的结果、重新生成的结果都是。"""
    _admin(monkeypatch)
    _pick_kind(monkeypatch)
    fake = FakeClient()
    fake.upload_gate = threading.Event()
    fake.archive_items = [_archive(7)]
    page, fake = _loaded(fake)
    # (a) 开着正在上传的那一场
    page.start_upload(_wav(tmp_path))
    assert _spin(lambda: pb.card_for(list_widget(page), 90) is not None)
    page.open_meeting(90)
    assert _spin(lambda: detail_widget(page).meeting() is not None)
    fake.upload_gate.set()
    assert pb.wait_idle(page, 8000)
    assert pb.current_view(page) == "detail" and pb.detail_state(page).message() == ma.UPLOAD_DONE
    assert page._list_note[1] == ma.UPLOAD_DONE          # noqa: SLF001 - 列表上也留着
    # (b) 传着的时候切到团队共享
    page.show_list()
    fake.upload_gate = threading.Event()
    page.start_upload(_wav(tmp_path, "b.wav"))
    assert _spin(lambda: 91 in uploading_ids(page))
    page.show_view("team")
    assert _spin(lambda: pb.card_for(team_list_widget(page), 7) is not None)
    fake.upload_gate.set()
    assert pb.wait_idle(page, 8000)
    assert current_scope(page) == "team" and team_state(page).message() == ma.UPLOAD_DONE
    assert page._list_note[1] == ma.UPLOAD_DONE          # noqa: SLF001
    # (b) 重新生成跑着的时候切到团队共享
    page.show_view("mine")
    assert pb.wait_idle(page, 5000)
    fake.started["rerun_debrief"] = threading.Event()
    fake.delay["rerun_debrief"] = 0.6
    _open(page, 11)
    page.rerun(11)
    assert _spin(lambda: fake.started["rerun_debrief"].is_set())
    page.show_view("team")
    assert pb.wait_idle(page, 8000)
    assert current_scope(page) == "team" and team_state(page).message() == ma.RERUN_DONE
    assert page._list_note[1] == ma.RERUN_DONE           # noqa: SLF001


# ── S7 四次复核之后（2026-09-27）：五条都先在修之前的页面代码上跑过、是红的 ──────────────────────────────────

_OUT = ("", "", "这台机器还没登录公司账号。")


def _logs_out_on(page, monkeypatch, session) -> None:
    """让页面按 `session` 判有没有登录（注入了 client 工厂时 `_offline_reason` 本来一律说有）。"""
    monkeypatch.setattr(MeetingsActivity, "_offline_reason",
                        lambda self: "" if session["v"][0] else session["v"][2])


def test_an_upload_whose_audio_reached_the_server_is_not_called_a_failed_upload(
        session, tmp_path, monkeypatch) -> None:
    """四次复核 fresh-eyes：录音已经传到服务器、只是提交生成复盘那一下没成（cleanup=kept），原先照样说「录音没传成：……请稍后
    重试」——人照着把文件再传一遍，服务器上就是两场同样的录音、转写与复盘各跑两遍。现在按那场的下落挑开头、通用的重试那半句
    摘掉，唯一的出路是收拾结果那句（打开记录 #N 点「生成复盘」）；提交那一下超时（可能已经到了）说不准；重读不出、到没到说不准
    的也不说「没传成」。登录失效时、换了账号时同一个挑法。"""
    _pick_kind(monkeypatch)
    bad_gateway = BrainError("server", brain_errors.server_msg(502), status=502)
    # 提交那一下服务器出错：录音在服务器上、没提交
    fake = FakeClient()
    fake.finish_error = bad_gateway
    page, fake = _loaded(fake)
    page.start_upload(_wav(tmp_path))
    assert pb.wait_idle(page, 8000)
    msg = pb.list_state(page).message()
    assert msg.startswith(meeting_flow.UPLOAD_KEPT_PREFIX), msg
    assert msg.endswith(brain_upload.FINISH_FAILED_TAIL.format(mid=90))
    assert "没传成" not in msg and "请稍后重试" not in msg
    assert "delete_meeting" not in fake.names()
    # 提交那一下超时：可能已经提交了，不说没成，先刷新看状态
    fake2 = FakeClient()
    fake2.finish_error = BrainError("timeout", TIMEOUT_MSG)
    page2, fake2 = _loaded(fake2)
    page2.start_upload(_wav(tmp_path, "b.wav"))
    assert pb.wait_idle(page2, 8000)
    msg2 = pb.list_state(page2).message()
    assert msg2.startswith(meeting_flow.UPLOAD_KEPT_UNSURE_PREFIX), msg2
    assert msg2.endswith(brain_upload.FINISH_UNSURE_TAIL.format(mid=90))
    assert "没传成" not in msg2 and "请稍后重试" not in msg2
    # 上传断了、重读那一场也没成：到没到说不准，没删
    fake3 = FakeClient()
    fake3.upload_error = BrainError("offline", brain_errors.offline_msg("h"), maybe_sent=True)
    fake3.detail_error = BrainError("timeout", TIMEOUT_MSG)
    page3, fake3 = _loaded(fake3)
    page3.start_upload(_wav(tmp_path, "c.wav"))
    assert pb.wait_idle(page3, 8000)
    msg3 = pb.list_state(page3).message()
    assert msg3.startswith(meeting_flow.UPLOAD_UNSURE_PREFIX), msg3
    assert msg3.endswith(brain_upload.UNSURE_TAIL.format(mid=90))
    assert "没传成" not in msg3 and "重试" not in msg3 and "delete_meeting" not in fake3.names()
    # 换了账号时：「上一个账号（名字）的」接同一个开头
    fake4 = FakeClient()
    fake4.upload_gate = threading.Event()
    fake4.finish_error = bad_gateway
    page4, fake4 = _loaded(fake4)
    page4.start_upload(_wav(tmp_path, "d.wav"))
    assert _spin(lambda: 90 in uploading_ids(page4))
    _to_b(page4, session)
    fake4.upload_gate.set()
    assert pb.wait_idle(page4, 8000)
    msg4 = pb.list_state(page4).message()
    who = ma.OTHER_ACCOUNT_PREFIX.format(user="sales01")
    assert msg4.startswith(who + "的" + meeting_flow.UPLOAD_KEPT_PREFIX), msg4
    assert "没传成" not in msg4 and "请稍后重试" not in msg4
    # 登录失效时回来的：同一个开头，身份失效那句连「去设置登录」接在后面
    session["v"] = ("tok-A", "sales01", "")
    fake5 = FakeClient()
    fake5.upload_gate = threading.Event()
    fake5.finish_error = bad_gateway
    page5, fake5 = _page(fake5)
    _logs_out_on(page5, monkeypatch, session)
    page5.on_enter()
    assert pb.wait_idle(page5, 3000)
    page5.start_upload(_wav(tmp_path, "e.wav"))
    assert _spin(lambda: 90 in uploading_ids(page5))
    session["v"] = _OUT
    page5.on_identity_changed()
    fake5.upload_gate.set()
    assert pb.wait_idle(page5, 8000)
    st5 = pb.list_state(page5)
    assert st5.message().startswith(meeting_flow.UPLOAD_KEPT_PREFIX), st5.message()
    assert ma.IDENTITY_LOST_PREFIX in st5.message() and "没传成" not in st5.message()
    assert _login_error_shown(st5)


def test_rerun_results_that_land_while_logged_out_keep_the_login_line(session, monkeypatch) -> None:
    """四次复核 F3（#126 的重新生成这一侧）：重新生成跑着的时候登出了，回来的结果原先整句顶掉身份失效那句（连「去设置登录」）
    ——机器明明还没登录、轮询停着，状态条只剩一句「复盘已重新生成」；没成的（409 / 500 / 连不上）记成不带记号的错，再登另一个
    账号时一个字不说（#209 摘不到）。现在同上传一样接在身份失效那句前面，登录回来留着、换账号带过去。"""
    who = ma.OTHER_ACCOUNT_PREFIX.format(user="sales01")
    # 成了，人已经回了列表
    fake = FakeClient()
    fake.started["rerun_debrief"] = threading.Event()
    fake.delay["rerun_debrief"] = 0.6
    page, fake = _loaded(fake)
    _open(page, 11)
    page.rerun(11)
    assert _spin(lambda: fake.started["rerun_debrief"].is_set())
    page.show_list()
    session["v"] = _OUT
    page.on_identity_changed()
    assert pb.wait_idle(page, 8000)
    st = pb.list_state(page)
    assert st.message().startswith(ma.RERUN_DONE + ma.IDENTITY_LOST_PREFIX), st.message()
    assert _login_error_shown(st)
    session["v"] = ("tok-A", "sales01", "")             # 同一个人登录回来：那半句划掉、结果留着
    page.on_identity_changed()
    assert pb.wait_idle(page, 5000)
    assert st.message() == ma.RERUN_DONE
    # 没成（409），开着那一场：说在详情上、接在身份失效那句前面；再登 B 时记在上一个账号头上带过去
    fake2 = FakeClient()
    fake2.started["rerun_debrief"] = threading.Event()
    fake2.delay["rerun_debrief"] = 0.6
    fake2.rerun_error = BrainError("conflict", "这场正在被别人重新生成", status=409)
    page2, fake2 = _loaded(fake2)
    _open(page2, 11)
    page2.rerun(11)
    assert _spin(lambda: fake2.started["rerun_debrief"].is_set())
    session["v"] = _OUT
    page2.on_identity_changed()
    assert pb.wait_idle(page2, 8000)
    failed = ma.RERUN_FAILED_PREFIX + "这场正在被别人重新生成"
    ds = pb.detail_state(page2)
    assert ds.message().startswith(failed) and ma.IDENTITY_LOST_PREFIX in ds.message(), ds.message()
    assert _login_error_shown(ds)
    _to_b(page2, session)
    assert pb.wait_idle(page2, 5000)
    assert pb.list_state(page2).message() == who + "的记录 #11：" + failed + "。"


def test_a_result_said_while_away_survives_logging_out(session, tmp_path, monkeypatch) -> None:
    """四次复核 F3：人去了设置页，上传在那儿传完了（人不在的时候说的结果，C38）；他接着点了「退出登录」——身份失效那句原先
    整句顶掉这句结果，同一个人登录回来、或者换成别的账号之后都找不回来（文件头说「人不在的时候说的话，下一趟接着说」）。
    现在接在身份失效那句前面：同一个人登录回来进页照样看得到；换成别的账号时记在上一个账号头上说。"""
    _pick_kind(monkeypatch)
    who = ma.OTHER_ACCOUNT_PREFIX.format(user="sales01")
    for switch in (False, True):
        session["v"] = ("tok-A", "sales01", "")
        fake = FakeClient()
        fake.upload_gate = threading.Event()
        page, fake = _page(fake)
        _logs_out_on(page, monkeypatch, session)
        page.on_enter()
        assert pb.wait_idle(page, 3000)
        page.start_upload(_wav(tmp_path))
        assert _spin(lambda: 90 in uploading_ids(page))
        page.on_leave()                                 # 去了设置页，上传在那儿传完
        fake.upload_gate.set()
        assert pb.wait_idle(page, 8000)
        session["v"] = _OUT                             # 在设置页点了「退出登录」
        page.on_identity_changed()
        if switch:
            _to_b(page, session)
        else:
            session["v"] = ("tok-A", "sales01", "")
            page.on_identity_changed()
        page.on_enter()
        assert pb.wait_idle(page, 5000)
        want = who + "的记录 #90：" + ma.UPLOAD_DONE if switch else ma.UPLOAD_DONE
        assert pb.list_state(page).message() == want, (switch, pb.list_state(page).message())


def test_a_logged_out_refusal_goes_away_on_logging_back_in_with_records_on_the_list(
        session, monkeypatch) -> None:
    """四次复核 F3（#204 (b) 手上有记录的那一种）：页面露着、列表上有记录时登出，点「上传录音」回「上传不了录音：还没登录」；
    同一个人登录回来，原先这句一直挂着（那次取数是安静的、不清状态条），直到人点「刷新」——登录都回来了还说没登录。"""
    page, fake = _page()
    _logs_out_on(page, monkeypatch, session)
    page.on_enter()
    assert pb.wait_idle(page, 3000)
    assert page.items()
    session["v"] = _OUT
    page.on_identity_changed()
    assert page.start_upload("C:/nope.wav").startswith(ma.UPLOAD_CANT_PREFIX)
    assert pb.list_state(page).message().startswith(ma.UPLOAD_CANT_PREFIX)
    session["v"] = ("tok-A", "sales01", "")
    page.on_identity_changed()
    assert pb.wait_idle(page, 3000)
    assert ma.UPLOAD_CANT_PREFIX not in pb.list_state(page).message(), pb.list_state(page).message()


def test_playing_a_recording_says_only_that_it_opened(tmp_path, monkeypatch) -> None:
    """四次复核 F3 原先在播放成了那一句后面写出缓存文件夹与「会被自动清理」；2026-09-28 铁律 12 删了「复制到别处存好」
    那半句下一步，2026-10-15 用户「检查所有页面上的提醒文字，全删」之后缓存文件夹那一句提醒也删了——只说打开了哪一份。"""
    from bll import files_open

    monkeypatch.setattr(files_open, "open_file", lambda p: (True, "ok"))
    page, fake = _loaded(tmp_path=tmp_path)
    d = _open(page, 14)                                 # 失败的场：转写就没成，要删了重传
    action_button(d, "播放录音").click()
    assert pb.wait_idle(page, 5000)
    msg = pb.detail_state(page).message()
    assert msg.startswith("已用电脑上的播放器打开录音"), msg
    assert "会被自动清理" not in msg and "本机缓存里" not in msg
    assert "复制到别处" not in msg and "复制到别处" not in ma.RERUN_NO_TRANSCRIPT


# ── S7 五次复核之后（2026-09-27）：登录着的时候没成的那一句也是结果 ──────────────────────────────────────────────
# 修之前在旧代码上跑过：没成的那几格（上传 kept / deleted、重新生成 409，登出后回来 / 换账号，人不在时登录也没了）是红的；
# 成了的与「不确定」的那几格本来就绿，一并放进来，钉住同一条路上两种结果说法一致。


def _upload_errors(case: str) -> Dict[str, Any]:
    """上传这一趟怎么收尾：ok 成了；kept 录音到了、提交生成复盘那一下 502（不删）；deleted 传录音那一下 500（删掉空记录）。"""
    if case == "kept":
        return {"finish_error": BrainError("server", brain_errors.server_msg(502), status=502)}
    if case == "deleted":
        return {"upload_error": BrainError("server", brain_errors.server_msg(500), status=500)}
    return {}


def _rerun_error(case: str) -> Any:
    """重新生成怎么收尾：done 成了；e409 服务器说正在被别人重新生成；unsure 超时、说不准。"""
    if case == "e409":
        return BrainError("conflict", "这场正在被别人重新生成", status=409)
    if case == "unsure":
        return BrainError("timeout", TIMEOUT_MSG)
    return None


def _like_the_real_machine(page, fake, session, monkeypatch) -> None:
    """同真机：本机没登录时一取数就是「没登录」（只打 `_logs_out_on` 的话，登出之后取数照样成）。"""
    def factory():
        if not session["v"][0]:
            raise BrainError("no_session", session["v"][2])
        return fake

    page.client_factory = factory
    _logs_out_on(page, monkeypatch, session)


def _log_back_in(page, session, then: str) -> None:
    """登出之后：同一个人登录回来（back），或者登另一个账号（switch，B 的服务器上只有 #13）。"""
    if then == "switch":
        _to_b(page, session)
        return
    session["v"] = ("tok-A", "sales01", "")
    page.on_identity_changed()


def _carried_line(mid: int, said: str) -> str:
    """换成 B 之后，A 的这句结果在 B 的列表上怎么说（`_results_to_carry`）；「不确定」那句换成不许诺键的说法。"""
    who = ma.OTHER_ACCOUNT_PREFIX.format(user="sales01")
    text = ma.RERUN_OTHER_UNSURE if said == ma.RERUN_UNSURE else said
    line = who + f"的记录 #{mid}：" + text
    return line if line.endswith("。") else line + "。"


def _upload_away(case: str, where: str, session, tmp_path, monkeypatch) -> tuple:
    """人去了设置页，上传在那儿收尾（`where == "detail"`：走之前开着正在上传的那一场）。返回 (页, 收尾时说的那句)。"""
    _pick_kind(monkeypatch)
    fake = FakeClient()
    for k, v in _upload_errors(case).items():
        setattr(fake, k, v)
    fake.upload_gate = threading.Event()
    page, fake = _page(fake)
    _like_the_real_machine(page, fake, session, monkeypatch)
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    page.start_upload(_wav(tmp_path))
    assert _spin(lambda: pb.card_for(list_widget(page), 90) is not None)
    if where == "detail":
        page.open_meeting(90)
        assert _spin(lambda: detail_widget(page).meeting() is not None)
    page.on_leave()
    fake.upload_gate.set()
    assert pb.wait_idle(page, 8000)
    said = pb.list_state(page).message()
    lead = {"ok": ma.UPLOAD_DONE, "kept": meeting_flow.UPLOAD_KEPT_PREFIX, "deleted": meeting_flow.UPLOAD_FAILED_PREFIX}[case]
    assert said.startswith(lead), said
    if where == "detail" and case != "deleted":         # 删掉了的那场回列表；留着的那场详情上也说一句
        assert pb.current_view(page) == "detail" and pb.detail_state(page).message() == said
    return page, said


def _rerun_away(case: str, where: str, session, monkeypatch) -> tuple:
    """人开着 #11 点了「重新生成复盘」（`where == "list"`：随后回了列表），跑着的时候去了设置页。返回 (页, 收尾时说的那句)。"""
    fake = FakeClient()
    fake.rerun_error = _rerun_error(case)
    fake.started["rerun_debrief"] = threading.Event()
    fake.delay["rerun_debrief"] = 0.4
    page, fake = _page(fake)
    _like_the_real_machine(page, fake, session, monkeypatch)
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    _open(page, 11)
    page.rerun(11)
    assert _spin(lambda: fake.started["rerun_debrief"].is_set())
    if where == "list":
        page.show_list()
    page.on_leave()
    assert pb.wait_idle(page, 8000)
    st = pb.detail_state(page) if where == "detail" else pb.list_state(page)
    said = st.message()
    want = {"done": ma.RERUN_DONE, "e409": ma.RERUN_FAILED_PREFIX + "这场正在被别人重新生成",
            "unsure": ma.RERUN_UNSURE}[case]
    assert said == want, said
    return page, said


@pytest.mark.parametrize("then", ["back", "switch"])
@pytest.mark.parametrize("where", ["list", "detail"])
@pytest.mark.parametrize("case", ["ok", "kept", "deleted"])
def test_an_upload_result_said_while_away_survives_logging_out(case, where, then, session, tmp_path,
                                                                monkeypatch) -> None:
    """五次复核：上传在人不在的时候没成（提交生成复盘那一下 502、录音留在服务器上；或者传录音那一下 500、空记录删了），
    那一句原先记成四格的错、认不出是结果——人接着点了「退出登录」，身份失效那句整句顶掉它：同一个人登录回来一个字没有，
    换成别的账号也不带过去，而「打开记录 #90 点「生成复盘」再试」是服务器上那场没提交的录音唯一的交代。现在同成了的那句一样：
    登出时接在身份失效那句前面（连「去设置登录」），登录回来留着，换账号时记在上一个账号头上说（说在详情上的那一句不重复说）。"""
    page, said = _upload_away(case, where, session, tmp_path, monkeypatch)
    session["v"] = _OUT                                 # 在设置页点了「退出登录」
    page.on_identity_changed()
    out = pb.list_state(page)
    assert out.message().startswith(said) and ma.IDENTITY_LOST_PREFIX in out.message(), out.message()
    assert _login_error_shown(out)
    if pb.current_view(page) == "detail":
        assert pb.detail_state(page).message().startswith(said)
        assert _login_error_shown(pb.detail_state(page))
    _log_back_in(page, session, then)
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    if then == "switch":
        assert pb.list_state(page).message() == _carried_line(90, said), pb.list_state(page).message()
        assert pb.list_state(page).action_text() == ""
        return
    assert pb.list_state(page).message() == said, pb.list_state(page).message()
    if pb.current_view(page) == "detail":
        assert pb.detail_state(page).message() == said, pb.detail_state(page).message()


@pytest.mark.parametrize("then", ["back", "switch"])
@pytest.mark.parametrize("where", ["list", "detail"])
@pytest.mark.parametrize("case", ["done", "e409", "unsure"])
def test_a_rerun_result_said_while_away_survives_logging_out(case, where, then, session, monkeypatch) -> None:
    """五次复核：重新生成在人不在的时候没成（409），那一句原先是 `_panel_fail` 记的四格错，登出时被身份失效那句顶掉——
    列表上、开着那一场的详情上都是。现在记成结果：登出时接在身份失效那句前面，登录回来留在原处，换账号时带过去。"""
    page, said = _rerun_away(case, where, session, monkeypatch)
    st = pb.detail_state(page) if where == "detail" else pb.list_state(page)
    session["v"] = _OUT
    page.on_identity_changed()
    assert st.message().startswith(said) and ma.IDENTITY_LOST_PREFIX in st.message(), st.message()
    assert _login_error_shown(st)
    _log_back_in(page, session, then)
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    if then == "switch":
        assert pb.list_state(page).message() == _carried_line(11, said), pb.list_state(page).message()
        return
    assert pb.current_view(page) == where
    assert st.message() == said, st.message()


@pytest.mark.parametrize("what", ["upload-ok", "upload-kept", "upload-deleted", "rerun-e409-list",
                                  "rerun-e409-detail"])
def test_a_result_said_while_away_is_shown_when_coming_back_logged_out(what, session, tmp_path,
                                                                       monkeypatch) -> None:
    """五次复核（最糟的那一种）：人不在的时候结果回来了，本机登录也没了（没经过设置页的钩子），人一回来 `on_enter` 就走
    身份失效那一路——没成的那一句原先一眼都没露过就被顶掉。现在回来看得到它接在身份失效那句前面（连「去设置登录」），
    登录回来那半句划掉、它留着。"""
    kind, case = what.split("-")[0], what.split("-")[1]
    if kind == "upload":
        page, said = _upload_away(case, "list", session, tmp_path, monkeypatch)
        st = pb.list_state(page)
    else:
        where = what.split("-")[2]
        page, said = _rerun_away(case, where, session, monkeypatch)
        st = pb.detail_state(page) if where == "detail" else pb.list_state(page)
    session["v"] = _OUT                                 # 人不在的时候本机登录没了
    page.on_enter()                                     # 人回来了
    assert pb.wait_idle(page, 5000)
    assert st.message().startswith(said) and ma.IDENTITY_LOST_PREFIX in st.message(), st.message()
    assert _login_error_shown(st)
    session["v"] = ("tok-A", "sales01", "")
    page.on_identity_changed()
    assert pb.wait_idle(page, 5000)
    assert st.message() == said, st.message()


def test_a_failure_keeps_its_login_key_until_the_same_person_logs_back_in(session, tmp_path,
                                                                          monkeypatch) -> None:
    """五次复核：记成结果不许丢了它按错误摆的那颗键——登录过期（401）没成的那一句照样连「去设置登录」（列表上、开着的那一场
    详情上、重新生成的那一句都是）。同一个人登录回来（令牌换了）那颗键已经是假话，摘掉、话留着；列表空着时那次取数不安静，
    原先连话一起清掉（错不在 `keep_note` 留的那两种里）。"""
    _pick_kind(monkeypatch)
    expired = BrainError("expired", EXPIRED_MSG, status=401)
    # 上传：提交那一下 401，录音留在服务器上；人开着那一场
    fake = FakeClient()
    fake.finish_error = expired
    fake.upload_gate = threading.Event()
    page, fake = _page(fake)
    _like_the_real_machine(page, fake, session, monkeypatch)
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    page.start_upload(_wav(tmp_path))
    assert _spin(lambda: pb.card_for(list_widget(page), 90) is not None)
    page.open_meeting(90)
    assert _spin(lambda: detail_widget(page).meeting() is not None)
    fake.upload_gate.set()
    assert pb.wait_idle(page, 8000)
    said = pb.list_state(page).message()
    assert said.startswith(meeting_flow.UPLOAD_KEPT_PREFIX), said
    assert _login_error_shown(pb.list_state(page))
    assert pb.detail_state(page).message() == said and _login_error_shown(pb.detail_state(page))
    session["v"] = ("tok-A2", "sales01", "")            # 同一个人在设置页重新登录了
    page.on_identity_changed()
    assert pb.wait_idle(page, 5000)
    for st in (pb.list_state(page), pb.detail_state(page)):
        assert st.message() == said and st.action_text() == "", (st.message(), st.action_text())
    # 重新生成：401，开着那一场
    fake2 = FakeClient()
    fake2.rerun_error = expired
    page2, fake2 = _page(fake2)
    _like_the_real_machine(page2, fake2, session, monkeypatch)
    page2.on_enter()
    assert pb.wait_idle(page2, 5000)
    _open(page2, 11)
    page2.rerun(11)
    assert pb.wait_idle(page2, 8000)
    ds = pb.detail_state(page2)
    failed = ds.message()
    assert failed.startswith(ma.RERUN_FAILED_PREFIX) and _login_error_shown(ds), failed
    session["v"] = ("tok-A3", "sales01", "")
    page2.on_identity_changed()
    assert pb.wait_idle(page2, 5000)
    assert ds.message() == failed and ds.action_text() == ""
    # 列表空着：传录音那一下 500、空记录删了，列表又是空的；同一个人重新登录，那次取数不安静
    fake3 = FakeClient()
    fake3.summaries = []
    fake3.total = 0
    fake3.upload_error = BrainError("server", brain_errors.server_msg(500), status=500)
    page3, fake3 = _page(fake3)
    _like_the_real_machine(page3, fake3, session, monkeypatch)
    page3.on_enter()
    assert pb.wait_idle(page3, 5000)
    page3.start_upload(_wav(tmp_path, "b.wav"))
    assert pb.wait_idle(page3, 8000)
    said3 = pb.list_state(page3).message()
    assert said3.startswith(meeting_flow.UPLOAD_FAILED_PREFIX) and not page3.items(), said3
    session["v"] = ("tok-A4", "sales01", "")
    page3.on_identity_changed()
    assert pb.wait_idle(page3, 5000)
    assert pb.list_state(page3).message() == said3, pb.list_state(page3).message()


# ── S7 六次复核（2026-09-27）：五次复核那一改自己引进来的两处 ─────────────────────────────────────────────────


@pytest.mark.parametrize("case", ["ok", "kept", "deleted"])
def test_a_result_is_kept_when_a_token_change_is_first_noticed_on_entry(case, session, tmp_path, monkeypatch) -> None:
    """同一个人在别处（另一份程序、设置页没走这一页的钩子）换了令牌，这一页进页那一下才发现（`on_enter` 先记进页、
    再判身份）：人不在的时候说的那句结果被记成「此刻进着页说的」，紧接着的「上一趟的旧话摘掉」当场摘了——
    人一眼没看到（六次复核 A；修之前 kept / deleted 那两格是空的）。现在跨过账号变化带过来的结果记成人不在时说的。"""
    page, said = _upload_away(case, "list", session, tmp_path, monkeypatch)
    session["v"] = ("tok-A2", "sales01", "")              # 同一个人，令牌换了；这一页的钩子没被叫到
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    assert pb.list_state(page).message() == said, pb.list_state(page).message()


@pytest.mark.parametrize("case", ["kept", "deleted"])
def test_a_result_survives_a_refused_list_read_after_logging_back_in(case, session, tmp_path, monkeypatch) -> None:
    """人不在的时候没成的那一句，同一个人在设置页重新登录过（它被记成带标签的结果），回来一刷新列表被 401 挡回来：
    原先 `_halt_on_fatal` 把结果整句摘掉、只剩「刷新没成功」——「打开记录 #90 点「生成复盘」再试」没了（六次复核 B）。
    现在两句接在一起：结果在前，错连「去设置登录」在后。"""
    page, said = _upload_away(case, "list", session, tmp_path, monkeypatch)
    session["v"] = ("tok-A2", "sales01", "")
    page.on_identity_changed()                             # 设置页重新登录（没先登出）
    fake = page.client_factory()
    fake.list_error = BrainError("expired", EXPIRED_MSG, status=401)
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    st = pb.list_state(page)
    assert st.message().startswith(said), st.message()
    assert EXPIRED_MSG in st.message(), st.message()
    assert _login_error_shown(st)


# ── S7 七次复核（2026-09-27）：六次那一改把错并进结果、之后读成了还一直挂着「刷新没成功」 ─────────────────


@pytest.mark.parametrize("err", [
    BrainError("forbidden", "没有权限看这些记录。", status=403),
    BrainError("expired", EXPIRED_MSG, status=401),
])
def test_a_refused_read_does_not_stick_to_the_result_after_the_next_good_read(err, session, tmp_path, monkeypatch) -> None:
    """结果留着、错跟着读走：被挡回来那一趟两句都说；下一趟读成了，只剩结果，「刷新没成功」不再挂着。"""
    page, said = _upload_away("kept", "list", session, tmp_path, monkeypatch)
    session["v"] = ("tok-A2", "sales01", "")
    page.on_identity_changed()
    fake = page.client_factory()
    fake.list_error = err
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    assert pb.list_state(page).message().startswith(said)
    assert err.message in pb.list_state(page).message()
    fake.list_error = None                                  # 权限回来了 / 令牌好了：再读一次
    page.refresh()
    assert pb.wait_idle(page, 5000)
    msg = pb.list_state(page).message()
    assert msg == said, msg
    assert ma.STALE_FAILED not in msg and pb.list_state(page).action_text() == ""


def test_a_later_login_error_after_a_refused_read_shows_the_login_key(session, tmp_path, monkeypatch) -> None:
    """先被 403 挡回来、后一趟是 401：要看到的是「去设置登录」，不是上一次的「没有权限」连「重试」（C21）。"""
    page, said = _upload_away("kept", "list", session, tmp_path, monkeypatch)
    session["v"] = ("tok-A2", "sales01", "")
    page.on_identity_changed()
    fake = page.client_factory()
    fake.list_error = BrainError("forbidden", "没有权限看这些记录。", status=403)
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    fake.list_error = BrainError("expired", EXPIRED_MSG, status=401)
    page.refresh()
    assert pb.wait_idle(page, 5000)
    st = pb.list_state(page)
    assert st.message().startswith(said) and EXPIRED_MSG in st.message(), st.message()
    assert "没有权限" not in st.message()
    assert _login_error_shown(st)


def test_a_refused_detail_read_shows_the_result_and_the_login_key(session, tmp_path, monkeypatch) -> None:
    """详情那边同理：开着没提交成的那一场、再读被 401 挡回来，结果在前、「去设置登录」在后；读成了只剩结果。"""
    page, said = _upload_away("kept", "detail", session, tmp_path, monkeypatch)
    session["v"] = ("tok-A2", "sales01", "")
    page.on_identity_changed()
    fake = page.client_factory()
    fake.detail_error = BrainError("expired", EXPIRED_MSG, status=401)
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    st = pb.detail_state(page)
    assert st.message().startswith(said) and EXPIRED_MSG in st.message(), st.message()
    assert _login_error_shown(st)
    fake.detail_error = None
    page._on_detail_refresh()                              # noqa: SLF001
    assert pb.wait_idle(page, 5000)
    assert pb.detail_state(page).message() == said, pb.detail_state(page).message()


def test_the_other_accounts_upload_line_survives_a_switch_noticed_on_entry(session, tmp_path, monkeypatch) -> None:
    """上传途中换了账号、而且是进页那一下才发现的：「上一个账号的录音还在上传」那句不许被紧接着的摘旧话摘掉。"""
    _pick_kind(monkeypatch)
    fake = FakeClient()
    fake.upload_gate = threading.Event()
    page, fake = _page(fake)
    _like_the_real_machine(page, fake, session, monkeypatch)
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    page.start_upload(_wav(tmp_path))
    assert _spin(lambda: page.upload_running())
    page.on_leave()
    session["v"] = ("tok-B", "sales02", "")               # 换成 B，这一页的钩子没被叫到
    page.on_enter()
    assert ma.UPLOAD_OTHER_STILL in pb.list_state(page).message(), pb.list_state(page).message()
    fake.upload_gate.set()
    assert pb.wait_idle(page, 8000)
