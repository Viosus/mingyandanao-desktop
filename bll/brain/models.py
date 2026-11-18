# -*- coding: utf-8 -*-
"""明言大脑服务器回来的数据 → 宽容的数据类（2026-09-25 P8a）。

口径（照手机端「形状不对的元素丢掉，不让页面炸」）：
- 每个类都有 `from_api(d)`：**缺键给 None 或空值、类型不对当没给**，绝不抛；
- **布尔不当整数用**（`True` 在 Python 里是 int 的子类，`is_primary: true` 不能被读成 id 1）；
- **枚举值服务器给什么就留什么**（客户类型、决策角色、拜访目的……不在本地清单里的也原样留着，
  否则存回去时服务器上的值就被清掉了——手机端 `customer_edit.dart` 就有这个毛病）；
- 客户、联系人、拜访都留 `.raw`（原始 dict），页面要看契约里新加的键时不必等这里跟上。

形状以真仓库为准：`D:\\明之言明言大脑（销售用app）\\server\\routers\\customers.py`、`meetings.py`、
`attachments.py`、`customer_recap.py` 与 `shared/contract.md`（服务端 v0.12.1）；
团队共享那三个类（2026-09-27 S7）对的是 `routers/archive.py` 与 `meeting_share.py::archive_item`。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


# ── 取值小工具 ─────────────────────────────────────────────────────────────

def _int(v: Any) -> Optional[int]:
    """整数（布尔不算；整值的浮点数也收）。"""
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float) and v == v and v not in (float("inf"), float("-inf")) \
            and float(v).is_integer():
        return int(v)
    return None


def _str(v: Any) -> Optional[str]:
    """字符串（去首尾空白，空串当没有）。"""
    if isinstance(v, str):
        text = v.strip()
        return text or None
    return None


def _bool(v: Any) -> bool:
    return v is True


def _dict(v: Any) -> Optional[Dict[str, Any]]:
    return dict(v) if isinstance(v, dict) else None


def _dicts(v: Any) -> List[Dict[str, Any]]:
    return [dict(x) for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def _strs(v: Any) -> List[str]:
    return [x.strip() for x in v if isinstance(x, str) and x.strip()] if isinstance(v, list) else []


def _body(d: Any) -> Dict[str, Any]:
    return d if isinstance(d, dict) else {}


# ── 客户 ──────────────────────────────────────────────────────────────────

@dataclass
class Contact:
    id: Optional[int] = None
    name: Optional[str] = None
    #: 职务（自由文本，「张总」「李工」）
    role: Optional[str] = None
    #: 决策角色（枚举，服务器给什么留什么）
    decision_role: Optional[str] = None
    is_primary: bool = False
    phone: Optional[str] = None
    wechat: Optional[str] = None
    note: Optional[str] = None
    raw: Dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_api(cls, d: Any) -> "Contact":
        b = _body(d)
        return cls(id=_int(b.get("id")), name=_str(b.get("name")), role=_str(b.get("role")),
                   decision_role=_str(b.get("decision_role")), is_primary=_bool(b.get("is_primary")),
                   phone=_str(b.get("phone")), wechat=_str(b.get("wechat")),
                   note=_str(b.get("note")), raw=dict(b))


@dataclass
class Customer:
    id: Optional[int] = None
    name: Optional[str] = None
    short_name: Optional[str] = None
    company_type: Optional[str] = None
    enterprise_nature: Optional[str] = None
    staff_size_text: Optional[str] = None
    industry: Optional[str] = None
    source_channel: Optional[str] = None
    tax_no: Optional[str] = None
    #: 开户银行（契约 bank_info.bank）
    bank_name: Optional[str] = None
    #: 银行账号（契约 bank_info.account）
    bank_account: Optional[str] = None
    address: Optional[str] = None
    credit_note: Optional[str] = None
    #: 开票信息三格（契约 v0.31）：发票抬头 / 开票地址 / 开票电话；纳税人识别号沿用 tax_no、开户行账号沿用 bank_info
    invoice_title: Optional[str] = None
    invoice_address: Optional[str] = None
    invoice_phone: Optional[str] = None
    #: 营业执照原件的元数据（契约 v0.31 customer.license：file_name / content_type / size_bytes / uploaded_at / uploaded_by）；
    #: None = 没传过。原件走 `BrainClient.download_license`
    license: Optional[Dict[str, Any]] = None
    owner_username: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    last_contact_at: Optional[str] = None
    contacts: List[Contact] = field(default_factory=list)
    raw: Dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_api(cls, d: Any) -> "Customer":
        b = _body(d)
        bank = _body(b.get("bank_info"))
        contacts = b.get("contacts")
        return cls(
            id=_int(b.get("id")), name=_str(b.get("name")), short_name=_str(b.get("short_name")),
            company_type=_str(b.get("company_type")),
            enterprise_nature=_str(b.get("enterprise_nature")),
            staff_size_text=_str(b.get("staff_size_text")), industry=_str(b.get("industry")),
            source_channel=_str(b.get("source_channel")), tax_no=_str(b.get("tax_no")),
            bank_name=_str(bank.get("bank")), bank_account=_str(bank.get("account")),
            address=_str(b.get("address")), credit_note=_str(b.get("credit_note")),
            invoice_title=_str(b.get("invoice_title")), invoice_address=_str(b.get("invoice_address")),
            invoice_phone=_str(b.get("invoice_phone")),
            license=dict(b["license"]) if isinstance(b.get("license"), dict) else None,
            owner_username=_str(b.get("owner_username")), created_at=_str(b.get("created_at")),
            updated_at=_str(b.get("updated_at")), last_contact_at=_str(b.get("last_contact_at")),
            contacts=[Contact.from_api(c) for c in contacts if isinstance(c, dict)]
            if isinstance(contacts, list) else [],
            raw=dict(b),
        )

    @property
    def primary_contact(self) -> Optional[Contact]:
        """标了主联系人的那一位；没标就是 None（服务端不强制有主联系人，这里也不替人挑）。"""
        for c in self.contacts:
            if c.is_primary:
                return c
        return None


@dataclass
class CustomerPage:
    items: List[Customer] = field(default_factory=list)
    #: 服务器给的总数；没给是 None（不拿本页条数冒充总数）
    total: Optional[int] = None

    @classmethod
    def from_api(cls, d: Any) -> "CustomerPage":
        b = _body(d)
        items = b.get("items")
        return cls(items=[Customer.from_api(x) for x in items if isinstance(x, dict)]
                   if isinstance(items, list) else [], total=_int(b.get("total")))


@dataclass
class PhoneHit:
    """按电话查到的一位联系人（`GET /api/customers/lookup`）。"""

    customer_id: Optional[int] = None
    customer_name: Optional[str] = None
    contact_id: Optional[int] = None
    contact_name: Optional[str] = None
    phone: Optional[str] = None

    @classmethod
    def from_api(cls, d: Any) -> "PhoneHit":
        b = _body(d)
        return cls(customer_id=_int(b.get("customer_id")), customer_name=_str(b.get("customer_name")),
                   contact_id=_int(b.get("contact_id")), contact_name=_str(b.get("contact_name")),
                   phone=_str(b.get("phone")))


# ── 卡片 / 回看 ───────────────────────────────────────────────────────────

@dataclass
class Card:
    """meeting_card（待办、缺漏、风险……）。回看里的未完成待办多带一个 `meeting_started_at`。"""

    id: Optional[int] = None
    meeting_id: Optional[int] = None
    ts: Optional[str] = None
    kind: Optional[str] = None
    rule_id: Optional[str] = None
    title: Optional[str] = None
    body: Optional[str] = None
    payload: Optional[Dict[str, Any]] = None
    acknowledged: bool = False
    resolved: bool = False
    meeting_started_at: Optional[str] = None
    #: 提醒时间（契约 v0.13，`YYYY-MM-DD HH:MM` 北京时间；只有待办有）
    remind_at: Optional[str] = None
    #: `GET /api/todos` 那一条带的客户（v0.5）；别处的卡没有
    customer_id: Optional[int] = None
    customer_name: Optional[str] = None
    #: 个人待办（契约 v0.26 同版另一组：挂在个人待办本上，不属于哪条记录）；None = 服务器没给这一格（老服务器）
    personal: Optional[bool] = None

    @classmethod
    def from_api(cls, d: Any) -> "Card":
        b = _body(d)
        personal = b.get("personal")
        return cls(id=_int(b.get("id")), meeting_id=_int(b.get("meeting_id")), ts=_str(b.get("ts")),
                   kind=_str(b.get("kind")), rule_id=_str(b.get("rule_id")),
                   title=_str(b.get("title")), body=_str(b.get("body")),
                   payload=_dict(b.get("payload")), acknowledged=_bool(b.get("acknowledged")),
                   resolved=_bool(b.get("resolved")),
                   meeting_started_at=_str(b.get("meeting_started_at")),
                   remind_at=_str(b.get("remind_at")),
                   customer_id=_int(b.get("customer_id")), customer_name=_str(b.get("customer_name")),
                   personal=personal if isinstance(personal, bool) else None)


@dataclass
class RecapItem:
    meeting_id: Optional[int] = None
    started_at: Optional[str] = None
    segment_kind: Optional[str] = None
    #: concern / interest / promise / question / cue（服务器给什么留什么）
    kind: Optional[str] = None
    text: Optional[str] = None
    start_ms: Optional[int] = None
    is_verbatim: bool = False

    @classmethod
    def from_api(cls, d: Any) -> "RecapItem":
        b = _body(d)
        return cls(meeting_id=_int(b.get("meeting_id")), started_at=_str(b.get("started_at")),
                   segment_kind=_str(b.get("segment_kind")), kind=_str(b.get("kind")),
                   text=_str(b.get("text")), start_ms=_int(b.get("start_ms")),
                   is_verbatim=_bool(b.get("is_verbatim")))


@dataclass
class RecapTopic:
    meeting_id: Optional[int] = None
    started_at: Optional[str] = None
    title: Optional[str] = None
    detail: Optional[str] = None

    @classmethod
    def from_api(cls, d: Any) -> "RecapTopic":
        b = _body(d)
        return cls(meeting_id=_int(b.get("meeting_id")), started_at=_str(b.get("started_at")),
                   title=_str(b.get("title")), detail=_str(b.get("detail")))


def _recap_items(v: Any) -> List[RecapItem]:
    return [RecapItem.from_api(x) for x in v if isinstance(x, dict) and _str(x.get("text"))] \
        if isinstance(v, list) else []


@dataclass
class Recap:
    """客户视角回看（`GET /api/customers/{cid}/recap`，服务端读时现算、逐条原话核验）。"""

    meetings_scanned: Optional[int] = None
    concerns: List[RecapItem] = field(default_factory=list)
    promises: List[RecapItem] = field(default_factory=list)
    open_questions: List[RecapItem] = field(default_factory=list)
    cues: List[RecapItem] = field(default_factory=list)
    todos_open: List[Card] = field(default_factory=list)
    recent_topics: List[RecapTopic] = field(default_factory=list)

    @classmethod
    def from_api(cls, d: Any) -> "Recap":
        b = _body(d)
        todos = b.get("todos_open")
        topics = b.get("recent_topics")
        return cls(
            meetings_scanned=_int(b.get("meetings_scanned")),
            concerns=_recap_items(b.get("concerns")), promises=_recap_items(b.get("promises")),
            open_questions=_recap_items(b.get("open_questions")), cues=_recap_items(b.get("cues")),
            todos_open=[Card.from_api(x) for x in todos if isinstance(x, dict)]
            if isinstance(todos, list) else [],
            recent_topics=[RecapTopic.from_api(x) for x in topics if isinstance(x, dict)]
            if isinstance(topics, list) else [],
        )


# ── 拜访 / 通话（服务器叫 meeting） ─────────────────────────────────────────

@dataclass
class ConversationKind:
    """对话性质。概要里服务器只给 kind 字符串；全量里是整对象（inferred=true 是 AI 判的）。"""

    kind: Optional[str] = None
    inferred: bool = False
    evidence: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    @classmethod
    def from_api(cls, v: Any) -> Optional["ConversationKind"]:
        if isinstance(v, dict):
            kind = _str(v.get("kind"))
            if kind is None:
                return None
            return cls(kind=kind, inferred=_bool(v.get("inferred")),
                       evidence=_strs(v.get("evidence")), warnings=_strs(v.get("warnings")))
        text = _str(v)
        return cls(kind=text) if text else None


@dataclass
class MeetingSummary:
    """会话记录列表里的一场（契约 meeting 概要）。"""

    id: Optional[int] = None
    customer_id: Optional[int] = None
    #: 服务器现联的客户名（客户已删 / 没挂为 None）
    customer_name: Optional[str] = None
    contact_id: Optional[int] = None
    contact_name: Optional[str] = None
    order_id: Optional[int] = None
    salesperson_username: Optional[str] = None
    started_at: Optional[str] = None
    ended_at: Optional[str] = None
    #: realtime / imported / local / note
    mode: Optional[str] = None
    #: in_person / phone
    segment_kind: Optional[str] = None
    parent_meeting_id: Optional[int] = None
    #: recording / stopped / transcribing / analyzed / failed
    status: Optional[str] = None
    #: local / private / shared
    share_state: Optional[str] = None
    shared_at: Optional[str] = None
    visit_purpose: Optional[str] = None
    conversation_kind: Optional[ConversationKind] = None
    audio_sha256: Optional[str] = None
    has_audio: bool = False
    fail_reason: Optional[str] = None
    #: 本场主题（手改 → AI → 纪要首条 → 笔记第一行；都没有为 None）
    title: Optional[str] = None
    title_source: Optional[str] = None
    tags: List[str] = field(default_factory=list)
    tags_source: Optional[str] = None
    raw: Dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def _fields_from(cls, b: Dict[str, Any]) -> Dict[str, Any]:
        return dict(
            id=_int(b.get("id")), customer_id=_int(b.get("customer_id")),
            customer_name=_str(b.get("customer_name")), contact_id=_int(b.get("contact_id")),
            contact_name=_str(b.get("contact_name")), order_id=_int(b.get("order_id")),
            salesperson_username=_str(b.get("salesperson_username")),
            started_at=_str(b.get("started_at")), ended_at=_str(b.get("ended_at")),
            mode=_str(b.get("mode")), segment_kind=_str(b.get("segment_kind")),
            parent_meeting_id=_int(b.get("parent_meeting_id")), status=_str(b.get("status")),
            share_state=_str(b.get("share_state")), shared_at=_str(b.get("shared_at")),
            visit_purpose=_str(b.get("visit_purpose")),
            conversation_kind=ConversationKind.from_api(b.get("conversation_kind")),
            audio_sha256=_str(b.get("audio_sha256")), has_audio=_bool(b.get("has_audio")),
            fail_reason=_str(b.get("fail_reason")), title=_str(b.get("title")),
            title_source=_str(b.get("title_source")), tags=_strs(b.get("tags")),
            tags_source=_str(b.get("tags_source")), raw=dict(b),
        )

    @classmethod
    def from_api(cls, d: Any) -> "MeetingSummary":
        return cls(**cls._fields_from(_body(d)))

    @property
    def is_phone(self) -> bool:
        return self.segment_kind == "phone"

    @property
    def is_note(self) -> bool:
        return self.mode == "note"


@dataclass
class MeetingPage:
    items: List[MeetingSummary] = field(default_factory=list)
    total: Optional[int] = None

    @classmethod
    def from_api(cls, d: Any) -> "MeetingPage":
        b = _body(d)
        items = b.get("items")
        return cls(items=[MeetingSummary.from_api(x) for x in items if isinstance(x, dict)]
                   if isinstance(items, list) else [], total=_int(b.get("total")))


@dataclass
class CallBreak:
    """录音中被一通来电 / 语音通话打断的边界（不是通话内容——那录不到）。"""

    id: Optional[int] = None
    kind: Optional[str] = None
    start_ms: Optional[int] = None
    end_ms: Optional[int] = None
    contact_name: Optional[str] = None
    note: Optional[str] = None
    child_meeting_id: Optional[int] = None

    @classmethod
    def from_api(cls, d: Any) -> "CallBreak":
        b = _body(d)
        return cls(id=_int(b.get("id")), kind=_str(b.get("kind")), start_ms=_int(b.get("start_ms")),
                   end_ms=_int(b.get("end_ms")), contact_name=_str(b.get("contact_name")),
                   note=_str(b.get("note")), child_meeting_id=_int(b.get("child_meeting_id")))


@dataclass
class MeetingDetail(MeetingSummary):
    """一场的全量（`GET /api/meetings/{mid}`，PATCH / share 也回这个形状）。

    facts / debrief / chapters / summary / minutes 这几块形状深且还在长，留 dict 交给
    `present` 里的整理函数读，不在这里逐层建类（建了也只会落后于服务器）。
    """

    facts: Optional[Dict[str, Any]] = None
    debrief: Optional[Dict[str, Any]] = None
    speaker_roles: Optional[Dict[str, Any]] = None
    chapters: Optional[Dict[str, Any]] = None
    summary: Optional[Dict[str, Any]] = None
    minutes: Optional[Dict[str, Any]] = None
    topic_ai: Optional[Dict[str, Any]] = None
    note_text: Optional[str] = None
    call_breaks: List[CallBreak] = field(default_factory=list)
    deal_signals: List[Dict[str, Any]] = field(default_factory=list)
    highlights: List[Dict[str, Any]] = field(default_factory=list)
    order_context_skipped: bool = False
    cards: List[Card] = field(default_factory=list)
    #: 说话人（手机销售仓契约 v0.17）：[{key, display, role, …}]；纪要要点末尾的归属括注靠它把 key 换成称呼
    speakers: List[Dict[str, Any]] = field(default_factory=list)
    #: 听录模式（v0.30）：meeting / qa / translate / expo；老服务端没这一键为 None（当普通）
    rec_mode: Optional[str] = None
    #: 本场问过明言的（v0.30，服务端只给记录本人）：问答回顾的第二路
    assistant_qa: List[Dict[str, Any]] = field(default_factory=list)

    @classmethod
    def from_api(cls, d: Any) -> "MeetingDetail":
        b = _body(d)
        breaks = b.get("call_breaks")
        cards = b.get("cards")
        note = b.get("note_text")
        return cls(
            **cls._fields_from(b),
            facts=_dict(b.get("facts")), debrief=_dict(b.get("debrief")),
            speaker_roles=_dict(b.get("speaker_roles")), chapters=_dict(b.get("chapters")),
            summary=_dict(b.get("summary")), minutes=_dict(b.get("minutes")),
            topic_ai=_dict(b.get("topic_ai")),
            # 笔记原文保留原样（含首尾空行），只挡非字符串
            note_text=note if isinstance(note, str) and note.strip() else None,
            call_breaks=[CallBreak.from_api(x) for x in breaks if isinstance(x, dict)]
            if isinstance(breaks, list) else [],
            deal_signals=_dicts(b.get("deal_signals")), highlights=_dicts(b.get("highlights")),
            order_context_skipped=_bool(b.get("order_context_skipped")),
            cards=[Card.from_api(x) for x in cards if isinstance(x, dict)]
            if isinstance(cards, list) else [],
            speakers=_dicts(b.get("speakers")), rec_mode=_str(b.get("rec_mode")),
            assistant_qa=_dicts(b.get("assistant_qa")),
        )

    def todos(self) -> List[Card]:
        return [c for c in self.cards if c.kind == "todo"]


@dataclass
class Segment:
    """转写的一句（`GET /api/meetings/{mid}/transcript` 的 segments 一项）。"""

    id: Optional[int] = None
    seq: Optional[int] = None
    start_ms: Optional[int] = None
    end_ms: Optional[int] = None
    text: Optional[str] = None
    #: 服务商给的原始说话人标签（"0"/"1"…），不是角色——角色看 meeting.speaker_roles
    speaker: Optional[str] = None
    #: live / backfill / note
    source: Optional[str] = None

    @classmethod
    def from_api(cls, d: Any) -> "Segment":
        b = _body(d)
        spk = b.get("speaker")
        speaker = str(spk) if isinstance(spk, (str, int)) and not isinstance(spk, bool) \
            and str(spk).strip() else None
        return cls(id=_int(b.get("id")), seq=_int(b.get("seq")), start_ms=_int(b.get("start_ms")),
                   end_ms=_int(b.get("end_ms")), text=_str(b.get("text")), speaker=speaker,
                   source=_str(b.get("source")))


@dataclass
class Attachment:
    """补充资料（`GET /api/attachments?owner_kind=&owner_id=` 的一项，不含正文）。"""

    id: Optional[int] = None
    owner_kind: Optional[str] = None
    owner_id: Optional[int] = None
    filename: Optional[str] = None
    #: image / pdf / excel / word / text / audio
    kind: Optional[str] = None
    #: 资料标签（料单 / 底单 / 图纸……，服务器给什么留什么）
    doc_kind: Optional[str] = None
    mime: Optional[str] = None
    size_bytes: Optional[int] = None
    #: 服务器登记的原件 sha256（下载后核对、缓存命中时核对用；2026-09-25 复核 R1#4）
    sha256: Optional[str] = None
    note: Optional[str] = None
    pair_of: Optional[int] = None
    #: pending / running / done / failed
    extract_status: Optional[str] = None
    extract_warning: Optional[str] = None
    text_chars: Optional[int] = None
    uploaded_by: Optional[str] = None
    created_at: Optional[str] = None

    @classmethod
    def from_api(cls, d: Any) -> "Attachment":
        b = _body(d)
        return cls(id=_int(b.get("id")), owner_kind=_str(b.get("owner_kind")),
                   owner_id=_int(b.get("owner_id")), filename=_str(b.get("filename")),
                   kind=_str(b.get("kind")), doc_kind=_str(b.get("doc_kind")),
                   mime=_str(b.get("mime")), size_bytes=_int(b.get("size_bytes")),
                   sha256=_str(b.get("sha256")),
                   note=_str(b.get("note")), pair_of=_int(b.get("pair_of")),
                   extract_status=_str(b.get("extract_status")),
                   extract_warning=_str(b.get("extract_warning")),
                   text_chars=_int(b.get("text_chars")), uploaded_by=_str(b.get("uploaded_by")),
                   created_at=_str(b.get("created_at")))


@dataclass
class Me:
    """`GET /api/me`：服务器眼里的「我」。等级以本机令牌为准，这里的只作参考与显示。"""

    username: Optional[str] = None
    membership: Optional[str] = None
    display_name: Optional[str] = None
    profile: Dict[str, Any] = field(default_factory=dict)
    limits: Dict[str, Any] = field(default_factory=dict)
    raw: Dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_api(cls, d: Any) -> "Me":
        b = _body(d)
        profile = _body(b.get("profile"))
        return cls(username=_str(b.get("username")), membership=_str(b.get("membership")),
                   display_name=_str(profile.get("display_name")), profile=dict(profile),
                   limits=dict(_body(b.get("limits"))), raw=dict(b))

    @property
    def is_admin(self) -> bool:
        return self.membership == "admin"


# ── 团队共享（服务器叫 archive，只有运营管理账号能看；2026-09-27 第二轮 S7） ──────────
#
# 形状以 `server/meeting_share.py::archive_item` 与 `routers/archive.py` 为准（服务端 v0.12.1），
# 契约里写的 `{meeting, summary_text, audio_url, orders}` 与代码对不上——代码回的是 `item`，
# 服务器自己的测试也按 `item` 断言；这里两种都认，哪天契约那边改过来也不炸。

def _ids(v: Any) -> List[int]:
    """整数清单（布尔不算、别的类型丢掉）。"""
    return [x for x in v if isinstance(x, int) and not isinstance(x, bool)] \
        if isinstance(v, list) else []


@dataclass
class ArchiveItem:
    """团队共享里的一场（`GET /api/archive/meetings` 的一项）。

    **键是 `meeting_id` 不是 `id`**：会话记录那边的列表、归组都按 `id` 认，这里给一个只读别名 `id`，
    `present._get(item, "id")` 这类通用取值照样取得到。
    `duration_text` 是服务器拿起止时间一减算的——导入的录音那是上传花的时间、不是录音多长，
    概要里又没有 mode / status 可以分辨，**界面一律不显示它**（见 `present.archive_sub_line`），
    留在这里只是原样保住服务器给的东西。
    """

    meeting_id: Optional[int] = None
    started_at: Optional[str] = None
    customer_id: Optional[int] = None
    customer_name: Optional[str] = None
    salesperson_username: Optional[str] = None
    duration_text: Optional[str] = None
    #: 服务器这里只看「有没有整场文件」：转写失败的场是 False（与会话记录里的 has_audio 口径不同）
    has_audio: bool = False
    summary_chars: Optional[int] = None
    order_ids: List[int] = field(default_factory=list)
    shared_at: Optional[str] = None
    #: 本场主题与标签（服务器 v0.11 起给，显示键：手改优先于 AI）
    title: Optional[str] = None
    tags: List[str] = field(default_factory=list)
    raw: Dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_api(cls, d: Any) -> "ArchiveItem":
        b = _body(d)
        return cls(meeting_id=_int(b.get("meeting_id")), started_at=_str(b.get("started_at")),
                   customer_id=_int(b.get("customer_id")),
                   customer_name=_str(b.get("customer_name")),
                   salesperson_username=_str(b.get("salesperson_username")),
                   duration_text=_str(b.get("duration_text")), has_audio=_bool(b.get("has_audio")),
                   summary_chars=_int(b.get("summary_chars")), order_ids=_ids(b.get("order_ids")),
                   shared_at=_str(b.get("shared_at")), title=_str(b.get("title")),
                   tags=_strs(b.get("tags")), raw=dict(b))

    @property
    def id(self) -> Optional[int]:
        """`meeting_id` 的别名（通用取值按 `id` 取）。"""
        return self.meeting_id


@dataclass
class ArchivePage:
    items: List[ArchiveItem] = field(default_factory=list)
    #: 服务器给的总数；没给是 None（不拿本页条数冒充总数）
    total: Optional[int] = None

    @classmethod
    def from_api(cls, d: Any) -> "ArchivePage":
        b = _body(d)
        items = b.get("items")
        return cls(items=[ArchiveItem.from_api(x) for x in items if isinstance(x, dict)]
                   if isinstance(items, list) else [], total=_int(b.get("total")))


@dataclass
class ArchiveDetail:
    """一场共享记录的详情（`GET /api/archive/meetings/{mid}` → `{item, summary_text, audio_url}`）。

    `summary_text` 是服务器拼好的 Markdown 总结（`# 记录 #N`、`> 免责`、`## 纪要`、`- [x]`……），
    **这里原样留着**，上界面前页面要过 `present.plain()`。
    `audio_url` 指向会话记录的回放端点，而那个端点只让录音的本人回放（管理员也 404），电脑版不拿它放。
    """

    item: ArchiveItem = field(default_factory=ArchiveItem)
    summary_text: str = ""
    audio_url: Optional[str] = None
    raw: Dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_api(cls, d: Any) -> "ArchiveDetail":
        b = _body(d)
        item = b.get("item")
        if not isinstance(item, dict):
            item = b.get("meeting")          # 契约里写的那个名字
        summary = b.get("summary_text")
        return cls(item=ArchiveItem.from_api(item if isinstance(item, dict) else {}),
                   summary_text=summary if isinstance(summary, str) else "",
                   audio_url=_str(b.get("audio_url")), raw=dict(b))
