# -*- coding: utf-8 -*-
"""「会话记录」页上的字与「能不能点」的判据（2026-10-26 网页版第 1 期从 `ui/widgets/brain/` 那几个控件挪出来）。

电脑版的列表卡片（`visit_list.py`）、详情（`visit_detail.py`）、本场信息小窗（`visit_info_dialog.py`）、客户页的
「上次这家」（`recap_view.py`）与历史记录（`customer_editor.HistoryView`）、挑客户的小窗（`customer_pick_dialog.py`）、
团队共享（`archive_view.py`）上的字，与网页版会话记录页 / 客户页（`web/server/routers/brain_pages.py`）共用这一份：
**改一句两边一起变**；那几份控件里同名的常量与函数都从这里转引。口径（为什么这么判）照旧写在各控件的文件头，这里不抄第二份。

后半截是网页版用的「把一场摆成什么样」（`card` / `detail` / `transcript` / `attachment_row` / `history` / `recap` /
`info_rows` / `archive_card` / `archive_detail`）：交给浏览器的是已经写好的字（全过 `present.plain`）与几样开关，
浏览器只摆不判。电脑版的控件照旧自己摆（Qt 那一套），用的是同一批常量与判据。

纯 bll：零 Qt。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from bll.brain import present
from bll.brain.upload_state import STOPPING_LINE, UPLOADING_LINE

# ── 列表卡片（visit_list.py） ─────────────────────────────────────────────

#: 播放条右边两颗文字键
MINUTES_LINK = "纪要"
TRANSCRIPT_LINK = "转写"
#: 播放键（只有图标）的名字：悬停与读屏名都是它
PLAY_LABEL = "播放录音"
#: 只存手机的场，播放条上那句（数据：录音在哪）
LOCAL_BAR_TEXT = "录音还在手机上，没传到云端"
#: 「···」（只有图标）的名字
MORE_LABEL = "更多操作"
#: 放不了录音的原因（页面在别的路上点到时当结果说；不接「……之后才能回放」那种下一步，铁律 12）
PLAY_BLOCKED_STOPPED = "录音可能还在手机上补传，放不了"
PLAY_BLOCKED_TRANSCRIBING = "还在转写，放不了"
PLAY_BLOCKED_OTHER = "录音还没整理完，放不了"
#: 正在从这台电脑上传的那一场：徽章上的字
UPLOADING_LABEL = "上传中"
#: 转写中那一场卡片上那一行（进度）
TRANSCRIBING_LINE = "语音转写中"
NOTE_TRANSCRIBING_LINE = "正在整理这条笔记"


def _get(m: Any, key: str, default: Any = None) -> Any:
    if m is None:
        return default
    if isinstance(m, dict):
        return m.get(key, default)
    return getattr(m, key, default)


def _s(v: Any) -> str:
    return str(v).strip() if isinstance(v, str) else ""


def _id(v: Any) -> Optional[int]:
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def is_note(m: Any) -> bool:
    return _s(_get(m, "mode")) == "note"


def play_block_reason(m: Any) -> str:
    """这一场为什么放不了录音；放得了返回空串。列表的播放键与详情的「播放录音」共用这一份判据。

    **只有已复盘（analyzed）与复盘失败（failed）的场能放**，与手机端一致。2026-09-25 第二轮复核 C2：录音超时已停
    （stopped）的场一放，服务器就把当时已有的块拼成整场录音并记下来，手机上之后补传的那一段永久丢了。别放开。
    """
    if is_note(m):
        return "笔记没有录音"
    if _s(_get(m, "share_state")) == "local":
        return "这场录音只在录音的手机上，还没上传，电脑上放不了"
    status = _s(_get(m, "status"))
    if status == "recording":
        return "录音还在进行，放不了"
    if _get(m, "has_audio") is not True:
        return "云端没有这场的录音"
    if status == "stopped":
        return PLAY_BLOCKED_STOPPED
    if status == "transcribing":
        return PLAY_BLOCKED_TRANSCRIBING
    if status not in ("analyzed", "failed"):
        return PLAY_BLOCKED_OTHER
    return ""


def minutes_ready(m: Any) -> bool:
    """「纪要」点得了没有（只有已复盘的场有纪要）。灰着不说为什么（铁律 12）。"""
    return _s(_get(m, "status")) == "analyzed"


def transcript_ready(m: Any) -> bool:
    """「转写」点得了没有（已复盘或复盘失败的场才有转写页签）。"""
    return _s(_get(m, "status")) in ("analyzed", "failed")


def duration_bar_text(m: Any) -> str:
    """播放条上的字：只存手机的场说清录音在哪；其余「录音时长：…」（判据在 `present.recording_length_text`）。"""
    if _s(_get(m, "share_state")) == "local":
        return LOCAL_BAR_TEXT
    return "录音时长：" + present.recording_length_text(m)


def when_text(m: Any) -> str:
    """右下角那行时间：「9月23日 10:36 录音」；笔记写「记下」。"""
    return f"{present.when_label(_get(m, 'started_at'))} {'记下' if is_note(m) else '录音'}"


# ── 详情（visit_detail.py） ───────────────────────────────────────────────

COPY_LABEL = "复制纪要"
#: 手机销售仓 v0.30：对客纪要（服务端确定性拼、只带客户能确认的）与汇报 PPT（没生成过先生成）
CLIENT_MINUTES_LABEL = "复制对客纪要"
PPT_LABEL = "汇报 PPT"
CLIENT_MINUTES_COPIED_TEXT = "对客纪要已复制，可以直接发给客户。"
PPT_BUSY = "正在准备汇报 PPT……"
FINISH_LABEL = "生成复盘"
DELETE_LABEL = "删除这场录音"
INFO_LABEL = "本场信息"
#: 「重新生成复盘」那颗键（2026-09-27 S7）
RERUN_LABEL = "重新生成复盘"
#: 按住那几分钟与正在跑的那一两分钟：失败那一块 / 纪要没生成那句 / 复盘内容缺失那条的最后一行（事实，铁律 12）
RERUN_HELD_LINE = "上一次重新生成服务器没回话，可能还在跑。"
RERUN_BUSY_LINE = "正在重新生成复盘。"
#: 纪要没生成（已复盘、服务器没给纪要）
MINUTES_MISSING_TEXT = "这场还没生成纪要。"
#: 「复盘内容缺失」那条（手机端原文末尾还接「可以重新生成一次。」那句下一步，不照抄，铁律 12）
DEBRIEF_MISSING_HEAD = "这条记录标记为已复盘，但服务器没有返回复盘内容，纪要与复盘点评都展示不了。"
#: 复盘失败、服务器没给原因（手机端原文接「请稍后重试」，这里只说事实；页面也用这一句）
FAILED_NO_REASON_TEXT = "服务器没有说明原因。"
#: 状态说明条（事实；2026-09-28 铁律 12 起不接下一步）
UPLOADING_BAR = UPLOADING_LINE + "。"
LOCAL_ONLY_TEXT = "这场录音只存在手机上，还没上传。"
TRANSCRIBING_TEXT = "正在转写并生成复盘。"
NOTE_TRANSCRIBING_TEXT = "正在整理这条笔记。"
NOTE_DRAFT_TEXT = "这条笔记还没整理。"
RECORDING_STUCK_TEXT = "这条记录还停在录音中，没有提交生成复盘。"
IMPORTED_STUCK_TEXT = "这条导入的录音还停在「录音中」，没有提交生成复盘。"
#: 云端收没收到录音（接在「停在录音中」「超时已停」后面）
HAS_AUDIO_TEXT = "云端有这场的录音。"
NO_AUDIO_TEXT = "云端还没有这场的录音。"
#: 纪要里「定下的事」那一小节的名字（铁律 12：名字不带括号里的用法）
DECISIONS_TITLE = "定下的事"
#: 服务器跳过订单核对（本场没谈明细）时那一节的名字：只留事实
ORDER_CHECK_SKIPPED_TEXT = present.ORDER_CHECK_TITLE + "（本场未谈明细）"
#: 复盘一节缺料、服务器没说缺什么时那一行（`present.DEBRIEF_MISSING_UNSPECIFIED` 后半句「内容仅供参考」不上屏）
DEBRIEF_SECTION_INCOMPLETE = "这一节资料不全。"
NOTE_TODOS_TITLE = "待办"
ALERTS_TITLE = "过程提醒"
PRECHECK_TITLE = "录单前检查"
ITEMS_TITLE = "玻璃明细"
CHAPTERS_TITLE = "本场章节"
TRANSCRIPT_TITLE = "转写全文"
NOTE_TEXT_TITLE = "笔记原文"
ATTACHMENTS_TITLE = "补充资料"
ATTACHMENTS_EMPTY = "这场没有补充资料。"
SUMMARY_EMPTY = "本场未生成要点"
CHILD_CALL_LINK = "查看这通电话的复盘"
BACK_TO_PARENT = "回到现场那场"
LINK_CUSTOMER = "关联客户"
#: 这一场还没挂客户时抬头上那一行（事实），旁边那颗「关联客户」是动作
UNLINKED_TEXT = "未关联客户"
BUILD_CUSTOMER = "建档并关联"
EXPAND, COLLAPSE = "展开", "收起"
OPEN_ATTACHMENT = "打开"
TRANSCRIPT_LOADING = "正在取转写……"
TRANSCRIPT_FAILED = "转写没取回来："
ATTACHMENTS_LOADING = "正在取补充资料……"
ATTACHMENTS_FAILED = "补充资料没取回来："

#: 页签（键 → 字）
TAB_LABELS = {"review": "复盘", "outline": "纲要与转写", "attachments": "补充资料", "note": "笔记"}
_MEETING_TABS = ("review", "outline", "attachments")
_NOTE_TABS = ("note", "attachments")
#: apply_params 里 tab 的各种写法 → 页签键
TAB_ALIASES = {
    "review": "review", "复盘": "review", "minutes": "review", "纪要": "review",
    "outline": "outline", "纲要与转写": "outline", "transcript": "outline", "转写": "outline",
    "纲要": "outline",
    "attachments": "attachments", "补充资料": "attachments", "files": "attachments",
    "note": "note", "笔记": "note",
}


def section_missing_line(text: str) -> str:
    """复盘一节缺料那一行：「资料不全：…」原样；服务器没说缺什么时换成 `DEBRIEF_SECTION_INCOMPLETE`。"""
    return DEBRIEF_SECTION_INCOMPLETE if text == present.DEBRIEF_MISSING_UNSPECIFIED else text


def kind_code(v: Any) -> str:
    """对话性质的码（business / social / mixed）；概要里是字符串、全量里是对象，两种都认。"""
    if isinstance(v, str):
        return v.strip()
    return _s(_get(v, "kind"))


def is_imported(m: Any) -> bool:
    """从电脑 / 手机文件导入的录音（整份一次传上来，没有「手机上还没传完的块」）。"""
    return _s(_get(m, "mode")) == "imported"


def can_rerun(m: Any) -> bool:
    """这一场摆不摆「重新生成复盘」：已复盘或复盘失败、不是笔记、录音已在云端（不是只存手机）。"""
    if m is None or is_note(m) or _s(_get(m, "share_state")) == "local":
        return False
    return _s(_get(m, "status")) in ("analyzed", "failed")


def can_finish(m: Any) -> bool:
    """摆不摆「生成复盘」：超时被停的场；导入的场停在「录音中」也给（整份一次传上来，没有手机上的块）。"""
    if m is None or is_note(m) or _s(_get(m, "share_state")) == "local":
        return False
    status = _s(_get(m, "status"))
    return status == "stopped" or (status == "recording" and is_imported(m))


def tab_keys_for(m: Any) -> Tuple[str, ...]:
    """这一场有哪几个页签：已复盘 / 复盘失败才分页签；笔记是「笔记 / 补充资料」。"""
    if m is None or _s(_get(m, "status")) not in ("analyzed", "failed"):
        return ()
    return _NOTE_TABS if is_note(m) else _MEETING_TABS


def normalize_tab(tab: Any, m: Any = None) -> str:
    """把 apply_params 里给的 tab 认成页签键；笔记上的「复盘」当「笔记」。认不出返回空串。"""
    key = TAB_ALIASES.get(_s(tab) if isinstance(tab, str) else "", "")
    if m is not None and is_note(m):
        if key in ("review", "outline"):
            key = "note"
    elif key == "note":
        key = "review"
    return key


def call_breaks_text(n: int) -> str:
    """详情页头上那句（有来电打断时）：只说事实。"""
    return f"录音中有 {n} 通来电或语音通话，通话内容没有录下。"


# ── 本场信息（visit_info_dialog.py） ───────────────────────────────────────

INFO_TITLE = "本场信息"
INFO_DELETE_TEXT = "删除这场录音"
ACTION_CUSTOMER = "customer"
ACTION_CONTACT = "contact"
ACTION_PURPOSE = "purpose"
ACTION_KIND = "kind"
ACTION_SHARE = "share"
ACTION_DELETE = "delete"
ACTIONS = (ACTION_CUSTOMER, ACTION_CONTACT, ACTION_PURPOSE, ACTION_KIND, ACTION_SHARE, ACTION_DELETE)


def share_block_reason(state: Any) -> str:
    """共享键为什么点不了；点得了返回空串。只当结果的原因说，不接下一步（铁律 12）。"""
    st = _s(state)
    if st == "local":
        return "这场录音只在录音的手机上，还没上传，共享不了"
    if not present.share_action_label(st):
        return "服务器没说这场存放在哪，改不了共享"
    return ""


def info_rows(m: Any) -> List[Tuple[str, str, str, str, bool]]:
    """本场信息那几行：(动作, 名字, 现在的值, 键上的字, 灰不灰)。最后一行是「存放」（共享）。"""
    has_customer = isinstance(_get(m, "customer_id"), int)
    customer = present.plain(present.customer_name_for(m)) if has_customer else "未关联"
    contact_name = present.plain(_get(m, "contact_name"))
    cid = _get(m, "contact_id")
    contact = contact_name or (f"#{cid}" if isinstance(cid, int) else "未指定")
    purpose = present.plain(_get(m, "visit_purpose")) or "未标注"
    kind = present.kind_label(_get(m, "conversation_kind"))
    share_state = _get(m, "share_state")
    return [
        (ACTION_CUSTOMER, "客户", customer, "更换" if has_customer else "关联", False),
        (ACTION_CONTACT, "联系人", contact, "指定" if contact == "未指定" else "更换", not has_customer),
        (ACTION_PURPOSE, "目的", purpose, "标注" if purpose == "未标注" else "修改", False),
        (ACTION_KIND, "对话性质", kind, "修改", False),
        (ACTION_SHARE, "存放", present.share_state_label(share_state),
         present.share_action_label(share_state) or "共享给运营", bool(share_block_reason(share_state))),
    ]


# ── 客户页的「上次这家」（recap_view.py）与历史记录（customer_editor.HistoryView） ─────────────

RECAP_LOADING = "正在从明言大脑整理「上次这家」……"
RECAP_FAILED = "上次这家没取回来："
#: 历史记录的空态：只说事实（服务器只给看自己录的，销售与管理员都一样，所以一句就够）
HISTORY_NONE_TEXT = "你录的记录里没有挂在这家名下的"
HISTORY_LOADING = "正在从明言大脑取这家的历史记录……"
HISTORY_FAILED = "历史记录没取回来："


def recap_header(recap: Any) -> str:
    """开头那一句（数据）：扫到几场就说「按最近 N 场已复盘的记录整理」；扫到 0 场是那句实话。"""
    n = present.recap_scanned(recap)
    if n == 0:
        return present.RECAP_NONE_SCANNED
    if n is not None and n > 0:
        return f"按最近 {n} 场已复盘的记录整理"
    return "按最近几场已复盘的记录整理"


def history_more_text(shown: int, total: Optional[int]) -> str:
    """历史记录只摆了最近几场时末尾那一句。"""
    if isinstance(total, int) and total > shown:
        return f"最近 {shown} 场，共 {total} 场"
    return ""


# ── 挑客户的小窗（customer_pick_dialog.py） ──────────────────────────────────

PICK_LOADING = "正在从明言大脑找客户……"
PICK_NO_CUSTOMERS = "没有你名下的客户。"
PICK_FAILED = "客户没取回来："


def pick_no_match(q: str) -> str:
    return f"没有找到和「{q}」匹配的客户。"


def pick_row_text(c: Any) -> str:
    """一行：客户名 + 卡片上那几行。全部过 `plain()`（客户名是人填的，可能带 emoji / Markdown，R3#5）。"""
    name = present.plain(getattr(c, "name", None)) or "未命名客户"
    lines = present.customer_card_lines(c)
    return name + (f"　{'　'.join(lines)}" if lines else "")


# ── 团队共享（archive_view.py） ────────────────────────────────────────────

COPY_SUMMARY_LABEL = "复制总结"
#: 服务器给的总结是空的：正文框里写这一句（数据）
ARCHIVE_SUMMARY_EMPTY = "这场共享记录没有总结正文。"
#: 卡片右下角那颗「看」的字
OPEN_SUMMARY = "查看总结"


def archive_mid(item: Any) -> Optional[int]:
    """一场共享记录的编号：`meeting_id`（服务器的键），没有再看 `id`（别名）；布尔不算。"""
    for key in ("meeting_id", "id"):
        v = _get(item, key)
        if isinstance(v, int) and not isinstance(v, bool):
            return v
    return None


def archive_customer_line(item: Any) -> str:
    """挂在哪家客户名下（已过 `plain()`）。标题已经是客户名（没主题）就不再重复。"""
    customer = present.customer_name_for(item)
    return "" if customer == present.archive_title(item) else customer


# ══ 网页版：把一场 / 一家摆成什么样（字已写好，浏览器只摆） ═══════════════════


def _chip(m: Any, uploading: bool) -> Dict[str, str]:
    if uploading:
        return {"text": UPLOADING_LABEL, "tone": "accent"}
    return {"text": present.status_label(_get(m, "status"), _get(m, "share_state"), _get(m, "mode")),
            "tone": present.status_tone(_get(m, "status"), _get(m, "share_state"))}


def card(m: Any, *, uploading: bool = False, stopping: bool = False) -> Dict[str, Any]:
    """列表上的一张卡（照电脑版 `VisitCard`）。孤儿（父场不在眼前这一批里）那一行说法另给一份（`meta_orphan`），
    浏览器筛完之后按 `present.group_children` 的口径挑；`hay` 是关键词筛的那一串（`present.match_text`）。"""
    uploading = bool(uploading) or bool(stopping)
    name = present.customer_name_for(m)
    note = is_note(m)
    status = _s(_get(m, "status"))
    working = ""
    fail = ""
    if uploading:
        working = STOPPING_LINE if stopping else UPLOADING_LINE
    elif status == "transcribing" and _s(_get(m, "share_state")) != "local":
        working = NOTE_TRANSCRIBING_LINE if note else TRANSCRIBING_LINE
    elif status == "failed":
        fail = present.plain(_get(m, "fail_reason"))
    parent = _id(_get(m, "parent_meeting_id"))
    return {
        "id": _id(_get(m, "id")),
        "parent_id": parent,
        "month": present.month_key(_get(m, "started_at")),
        "status": status,
        "hay": present.match_text(m),
        "title": present.plain(present.display_title(m, name)),
        "sub": present.plain(present.title_sub(m, name)),
        "chip": _chip(m, uploading),
        "note": note,
        "uploading": uploading,
        "bar": None if note else {
            "text": duration_bar_text(m),
            "play": not uploading and not play_block_reason(m),
            "minutes": not uploading and minutes_ready(m),
            "transcript": not uploading and transcript_ready(m),
        },
        "meta": present.plain(present.meta_line(m)),
        "meta_orphan": present.plain(present.meta_line(m, orphan_of=parent)) if parent is not None else "",
        "working": working,
        "fail": fail,
        "topics": [present.plain(t) for t in present.topic_tags(m)],
        "tags": [present.plain(t) for t in present.tags(m)],
        "when": when_text(m),
        "open": present.open_label(m),
        "menu": not uploading,
    }


def rerun_line(m: Any, state: str) -> str:
    """失败那一块 / 纪要没生成那句 / 复盘内容缺失那条末尾的一句进度（`state`：held / busy / 空串）。"""
    if not can_rerun(m):
        return ""
    if state == "held":
        return RERUN_HELD_LINE
    if state == "busy":
        return RERUN_BUSY_LINE
    return ""


def _t(kind: str, text: str, **extra: Any) -> Dict[str, Any]:
    out = {"t": kind, "text": text}
    out.update(extra)
    return out


def _row(r: Any) -> Dict[str, Any]:
    return {"t": "row", "tag": r.tag, "clock": r.clock, "text": f"「{r.text}」" if r.text else r.text}


def _warns(items: List[Dict[str, Any]], warnings: Sequence[str]) -> None:
    if warnings:
        items.append({"t": "warnbar", "lines": list(warnings)})


def _card_bar(c: Any) -> Dict[str, Any]:
    kind = _s(_get(c, "kind"))
    return {"t": "cardbar", "tone": "error" if kind == "risk" else "warn",
            "title": f"【{present.card_kind_label(kind)}】{present.plain(_get(c, 'title'))}",
            "body": present.plain(_get(c, "body"))}


def _failed_block(m: Any, line: str) -> Dict[str, Any]:
    lines = [_t("text", present.plain(_get(m, "fail_reason")) or FAILED_NO_REASON_TEXT)]
    if line:
        lines.append(_t("muted", line))
    return {"type": "bar", "tone": "error", "title": "笔记整理失败" if is_note(m) else "复盘生成失败",
            "items": lines}


def _section(title: str, items: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {"type": "section", "title": title, "items": items}


def _minutes_block(m: Any, line: str) -> Optional[Dict[str, Any]]:
    minutes = _get(m, "minutes")
    items: List[Dict[str, Any]] = []
    if minutes is None:
        if _s(_get(m, "status")) != "analyzed":
            return None
        items.append(_t("muted", MINUTES_MISSING_TEXT + line))
        return _section(present.MINUTES_TITLE, items)
    warnings = present.warnings_of(minutes)
    topics = present.minutes_outline(m)
    _warns(items, warnings)
    if not topics and not warnings:
        items.append(_t("muted", present.MINUTES_EMPTY))
    # v0.30（手机销售仓契约）：议题 + 要点，发言人是要点末尾的归属括注；「定下的事」不再挂在纪要里——
    # 承诺单列「我方承诺」、待办在「待跟进」、成交信号在「成交信号」，同手机 App 与 minutes.md
    for title, detail, points in topics:
        items.append(_t("topic", title))
        if detail:
            items.append(_t("body", detail))
        items.extend(_t("body", f"· {p}") for p in points)
    return _section(present.MINUTES_TITLE, items)


def _overview_block(m: Any) -> Optional[Dict[str, Any]]:
    """摘要（v0.30）：纪要页第一块；老纪要没有就不摆。"""
    text = present.overview_text(_get(m, "minutes"))
    return _section(present.OVERVIEW_TITLE, [_t("body", text)]) if text else None


def _visitors_block(m: Any) -> Optional[Dict[str, Any]]:
    lines = present.visitor_lines(_get(m, "minutes"))
    return _section(present.VISITORS_TITLE, [_t("body", line) for line in lines]) if lines else None


def _qa_block(m: Any) -> Optional[Dict[str, Any]]:
    """问答回顾（v0.30）：问答模式或本场问过明言才摆。"""
    if not present.qa_shown(m):
        return None
    pairs = present.qa_pairs(m)
    if not pairs:
        return _section(present.QA_TITLE, [_t("muted", present.QA_EMPTY)])
    items: List[Dict[str, Any]] = []
    for q, a in pairs:
        items.append(_t("body", q))
        items.append(_t("muted", a))
    return _section(present.QA_TITLE, items)


def _promises_block(m: Any) -> Optional[Dict[str, Any]]:
    return _rows_block(present.PROMISES_TITLE, present.promise_rows(_get(m, "minutes")))


def _summary_block(m: Any) -> Optional[Dict[str, Any]]:
    s = _get(m, "summary")
    social = kind_code(_get(m, "conversation_kind")) == "social"
    if s is None and not social:
        return None
    hide_topics = _get(m, "minutes") is not None
    title = "关系线索" if hide_topics else "本场要点"
    items: List[Dict[str, Any]] = []
    if s is None:
        items.append(_t("muted", SUMMARY_EMPTY))
        return _section(title, items)
    warnings = present.warnings_of(s)
    topics = [] if hide_topics else present.minutes_topics(s)
    raw_cues = s.get("relationship_cues") if isinstance(s, dict) else None
    cues = [c for c in (present.plain(x) for x in (raw_cues or []) if isinstance(x, str)) if c]
    _warns(items, warnings)
    if not topics and not cues and not warnings:
        items.append(_t("muted", "本场没有提炼出关系线索" if hide_topics else "本场没有提炼出要点"))
    for t, detail in topics:
        items.append(_t("topic", t))
        if detail:
            items.append(_t("body", detail))
    if cues:
        items.append(_t("note" if hide_topics else "sub", "原话摘录" if hide_topics else "关系线索（原话摘录）"))
        items.extend(_t("body", f"「{c}」") for c in cues)
    return _section(title, items)


def _rows_block(title: str, rows: Sequence[Any]) -> Optional[Dict[str, Any]]:
    if not rows:
        return None
    return _section(title, [_row(r) for r in rows])


def _todos_block(m: Any) -> Optional[Dict[str, Any]]:
    todos = [c for c in (_get(m, "cards") or []) if _get(c, "kind") == "todo"]
    if not todos:
        return None
    items = []
    for c in todos:
        items.append({"t": "todo", "id": _id(_get(c, "id")),
                      "text": present.plain(_get(c, "title")) or "（这条待办没有标题）",
                      "done": _get(c, "resolved") is True,
                      "details": list(present.todo_details(c))})
    return _section(NOTE_TODOS_TITLE if is_note(m) else present.FOLLOWUP_TITLE, items)


def _order_block(m: Any) -> Dict[str, Any]:
    skipped = _get(m, "order_context_skipped") is True
    facts = _get(m, "facts")
    groups = present.facts_groups(facts, customer_name=present.plain(_get(m, "customer_name")),
                                  contact_name=present.plain(_get(m, "contact_name")))
    items: List[Dict[str, Any]] = []
    for i, (gtitle, kvs) in enumerate(groups):
        items.append(_t("sub", gtitle))
        items.append({"t": "kv", "rows": [[k, v, v == present.UNKNOWN] for k, v in kvs]})
        if i == 0:
            items.append(_t("sub", ITEMS_TITLE))
            rows = present.facts_item_rows(facts)
            if not rows:
                items.append(_t("muted", present.FACTS_ITEMS_EMPTY))
            for head_text, detail in rows:
                items.append(_t("body", head_text))
                items.append(_t("muted", detail))
    flags = [c for c in (_get(m, "cards") or []) if _get(c, "kind") in ("missing_info", "risk")]
    if flags:
        items.append(_t("sub", PRECHECK_TITLE))
        items.extend(_card_bar(c) for c in flags)
    return {"type": "fold", "key": "order",
            "title": ORDER_CHECK_SKIPPED_TEXT if skipped else present.ORDER_CHECK_TITLE,
            "open": not skipped, "items": items, "expand": EXPAND, "collapse": COLLAPSE}


def _alerts_block(m: Any) -> Dict[str, Any]:
    """过程提醒：订单核对那一块展开时，缺漏与风险两种挪进那一块里、这里不摆（照电脑版 `_alerts_block`）。"""
    def build(order_open: bool) -> Optional[Dict[str, Any]]:
        cards = []
        for c in _get(m, "cards") or []:
            kind = _s(_get(c, "kind"))
            if kind == "todo" or (order_open and kind in ("missing_info", "risk")):
                continue
            cards.append(_card_bar(c))
        return _section(ALERTS_TITLE, cards) if cards else None

    return {"type": "alerts", "when_open": build(True), "when_closed": build(False)}


def _debrief_blocks(m: Any, line: str) -> List[Dict[str, Any]]:
    debrief = _get(m, "debrief")
    if debrief is None:
        return [{"type": "bar", "tone": "warn", "title": present.DEBRIEF_MISSING_TITLE,
                 "items": [_t("text", DEBRIEF_MISSING_HEAD + line)]}]
    items: List[Dict[str, Any]] = []
    for sec in present.debrief_sections(debrief):
        items.append(_t("sub", sec.title))
        if not sec.ok:
            items.append({"t": "warnbar", "lines": [section_missing_line(sec.missing_text)]})
        items.append(_t("body" if sec.content else "muted", sec.content or "（本节暂无内容）"))
    return [_section(present.DEBRIEF_GROUP_TITLE, items)]


def _note_text_block(m: Any) -> Dict[str, Any]:
    raw = present.plain(_get(m, "note_text"))
    return _section(NOTE_TEXT_TITLE, [_t("body" if raw else "muted", raw or "（空）")])


def _chapters_block(m: Any) -> Optional[Dict[str, Any]]:
    ch = _get(m, "chapters")
    if not isinstance(ch, dict):
        return None
    items_raw = [x for x in (ch.get("items") or []) if isinstance(x, dict)] \
        if isinstance(ch.get("items"), list) else []
    warnings = present.warnings_of(ch)
    if not items_raw and not warnings:
        return None
    items: List[Dict[str, Any]] = []
    _warns(items, warnings)
    for it in items_raw:
        rng = present.chapter_range(it)
        title = present.plain(it.get("title"))
        items.append(_t("topic", (f"{rng}　" if rng else "") + (title or "（这一章没有标题）")))
        summary = present.plain(it.get("summary"))
        if summary:
            items.append(_t("body", summary))
    return _section(CHAPTERS_TITLE, items)


def _content(m: Any, tab: str, line: str) -> List[Dict[str, Any]]:
    failed = _s(_get(m, "status")) == "failed"
    blocks: List[Optional[Dict[str, Any]]] = []
    if tab == "review":
        if failed:
            blocks = [_failed_block(m, line)]
        else:
            # v0.30 顺序（同手机 App 纪要页与 minutes.md）：摘要 → 纪要 → 来访客户 → 问答回顾 → 待跟进 → 我方承诺
            # → 高亮时刻 → 关系线索 → 成交信号 → 订单核对 → 复盘
            blocks = [_overview_block(m), _minutes_block(m, line), _visitors_block(m), _qa_block(m),
                      _todos_block(m), _promises_block(m),
                      _rows_block(present.HIGHLIGHTS_TITLE, present.highlight_rows(_get(m, "highlights") or [])),
                      _summary_block(m),
                      _rows_block(present.SIGNALS_TITLE, present.signal_rows(_get(m, "deal_signals") or [])),
                      _order_block(m), *_debrief_blocks(m, line), _alerts_block(m)]
    elif tab == "note":
        if failed:
            blocks = [_failed_block(m, line), _note_text_block(m)]
        else:
            blocks = [_note_text_block(m),
                      _rows_block(present.HIGHLIGHTS_TITLE, present.highlight_rows(_get(m, "highlights") or [])),
                      _rows_block(present.SIGNALS_TITLE, present.signal_rows(_get(m, "deal_signals") or [])),
                      _todos_block(m), _order_block(m), _alerts_block(m)]
    elif tab == "outline":
        blocks = [_failed_block(m, line)] if failed else [_chapters_block(m)]
        blocks.append({"type": "transcript", "title": TRANSCRIPT_TITLE})
    elif tab == "attachments":
        blocks = [{"type": "attachments", "title": ATTACHMENTS_TITLE}]
    return [b for b in blocks if b is not None]


def _notes(m: Any, uploading: bool, stopping: bool) -> List[Dict[str, Any]]:
    status = _s(_get(m, "status"))
    note = is_note(m)
    audio = HAS_AUDIO_TEXT if _get(m, "has_audio") is True else NO_AUDIO_TEXT
    lines: List[Tuple[str, str]] = []
    if uploading:
        lines.append((STOPPING_LINE + "。" if stopping else UPLOADING_BAR, "info"))
    elif _s(_get(m, "share_state")) == "local":
        lines.append((LOCAL_ONLY_TEXT, "info"))
    elif status == "transcribing":
        lines.append((NOTE_TRANSCRIBING_TEXT if note else TRANSCRIBING_TEXT, "info"))
    elif status in ("recording", "stopped") and note:
        lines.append((NOTE_DRAFT_TEXT, "info"))
    elif status == "recording" and is_imported(m):
        lines.append((IMPORTED_STUCK_TEXT + audio, "info"))
    elif status == "recording":
        lines.append((RECORDING_STUCK_TEXT, "info"))
    elif status == "stopped":
        lines.append((present.STOPPED_NOTE + audio, "warn"))
    raw = present.plain(_get(m, "note_text")) if note and status in ("recording", "stopped") else ""
    return [{"text": text, "tone": tone, "raw": raw} for text, tone in lines]


def detail(m: Any, *, rerun_state: str = "", uploading: bool = False,
           stopping: bool = False) -> Dict[str, Any]:
    """一场的详情（照电脑版 `VisitDetail`）：抬头、状态说明条、动作行开关、页签与每个页签的内容块、本场信息那几行。
    `rerun_state`：held（不确定成没成、按住的那几分钟）/ busy（这个人正在重新生成这一场）/ 空串。"""
    uploading = bool(uploading) or bool(stopping)
    mid = _id(_get(m, "id"))
    note = is_note(m)
    served = present.plain(_get(m, "customer_name"))
    topic = present.plain(_get(m, "title"))
    started = present.minute_label(_get(m, "started_at"))
    sub = []
    if topic:
        sub.append(present.customer_name_for(m))
    if served or topic:
        sub.append(f"记录 #{mid}")
    if started:
        sub.append(("记于 " if note else "录音 ") + started)
    parent_id = _id(_get(m, "parent_meeting_id"))
    breaks = list(_get(m, "call_breaks") or [])
    lead = ""
    tone = "note"
    if parent_id is not None:
        lead = f"这是一通电话的录音，挂在记录 #{parent_id} 之下"
    elif _s(_get(m, "segment_kind")) == "phone":
        lead = present.PHONE_RECORDING_NOTE
    elif breaks:
        lead, tone = call_breaks_text(len(breaks)), "warn"
    contact = _s(_get(m, "contact_name"))
    purpose = _s(_get(m, "visit_purpose"))
    summary = " · ".join([f"联系人 {contact}" if contact else "未指定联系人", purpose or "未标注目的",
                          present.kind_label(_get(m, "conversation_kind"))])
    facts = _get(m, "facts")
    facts_name = present.plain(facts.get("customer_name")) if isinstance(facts, dict) else ""
    build = None
    if _s(_get(m, "status")) == "analyzed" and _get(m, "customer_id") is None and facts_name:
        build = {"text": f"录音里提到客户「{facts_name}」，还没有建档关联。", "name": facts_name}
    has_audio = _get(m, "has_audio") is True
    show_finish = can_finish(m)
    held_or_busy = rerun_state in ("held", "busy")
    line = rerun_line(m, rerun_state)
    tabs = tab_keys_for(m)
    return {
        "id": mid,
        "title": topic or served or f"记录 #{mid}",
        "chip": _chip(m, uploading),
        "sub": present.plain("　".join(sub)),
        "topics": [present.plain(t) for t in present.topic_tags(m)],
        "lead": lead, "lead_tone": tone, "parent_id": parent_id,
        "unlinked": _get(m, "customer_id") is None,
        "unlinked_text": UNLINKED_TEXT if _get(m, "customer_id") is None else "",
        "customer_id": _id(_get(m, "customer_id")),
        "summary": present.plain(summary),
        "build": build,
        "notes": _notes(m, uploading, bool(stopping)),
        "note": note,
        "status": _s(_get(m, "status")),
        "uploading": uploading,
        "actions": {
            "play": {"show": not note, "enabled": not uploading and not play_block_reason(m)},
            "copy": {"enabled": _s(_get(m, "status")) == "analyzed"},
            "client_minutes": {"show": not note, "enabled": _s(_get(m, "status")) == "analyzed" and not uploading},
            "ppt": {"show": not note, "enabled": _s(_get(m, "status")) == "analyzed" and not uploading},
            "finish": {"show": show_finish, "enabled": show_finish and has_audio and not uploading},
            "rerun": {"show": can_rerun(m), "enabled": can_rerun(m) and not held_or_busy and not uploading},
            "delete": {"enabled": not uploading},
            "info": {"enabled": not uploading},
        },
        "tabs": [{"key": k, "name": TAB_LABELS[k]} for k in tabs],
        "content": {k: _content(m, k, line) for k in tabs},
        "info": [{"action": a, "label": lab, "value": v, "button": b, "blocked": bl}
                 for a, lab, v, b, bl in info_rows(m)],
        "kind_code": kind_code(_get(m, "conversation_kind")),
        "purpose": purpose,
        "contact_id": _id(_get(m, "contact_id")),
        "share_state": _s(_get(m, "share_state")),
    }


def transcript(segments: Sequence[Any], m: Any) -> List[Dict[str, Any]]:
    """转写全文那几行：一句一行（时间 + 说话人 + 原话），来电边界单独一条（挂着那通电话就带它的编号）。"""
    out = []
    for line in present.transcript_lines(segments, _get(m, "speaker_roles"), _get(m, "call_breaks") or []):
        if line.kind == "break":
            out.append({"kind": "break", "text": line.text, "child_id": line.child_meeting_id})
        else:
            out.append({"kind": "line", "head": "　".join(x for x in (line.clock, line.speaker) if x),
                        "text": line.text})
    return out


def attachment_row(att: Any) -> Dict[str, Any]:
    """补充资料的一行：文件名、类型 · 大小 · 单据 · 抽取状态、备注。"""
    aid = _id(_get(att, "id"))
    name = present.plain(_get(att, "filename"))
    meta = [present.attachment_kind_label(_get(att, "kind")), present.size_text(_get(att, "size_bytes"))]
    doc_kind = present.plain(_get(att, "doc_kind"))
    if doc_kind:
        meta.append(doc_kind)
    meta.append(present.extract_status_label(att))
    note = present.plain(_get(att, "note"))
    return {"id": aid, "name": name or (f"资料 #{aid}" if aid is not None else "（没有文件名）"),
            "meta": " · ".join(meta), "note": f"备注：{note}" if note else ""}


def history(items: Sequence[Any], total: Optional[int]) -> Dict[str, Any]:
    """客户页「历史记录」：一场一行（主题、时间 · 目的 · 性质 · 和谁谈、状态小字）。"""
    rows = []
    for m in items:
        title = present.plain(getattr(m, "title", None) or "")
        rows.append({
            "id": _id(getattr(m, "id", None)),
            "title": title if title and getattr(m, "title_source", None) != "minutes" else "",
            "line": present.plain(present.timeline_label(m)) or "时间未提供",
            "status": present.plain(present.timeline_status(m)),
            "tone": present.status_tone(getattr(m, "status", None), getattr(m, "share_state", None)),
        })
    return {"rows": rows, "empty": HISTORY_NONE_TEXT if not rows else "",
            "more": history_more_text(len(rows), total)}


def recap(r: Any) -> Dict[str, Any]:
    """客户页「上次这家」：开头一句 + 五段（扫到 0 场时一段都不摆）。"""
    out: Dict[str, Any] = {"title": present.RECAP_TITLE, "header": recap_header(r), "sections": []}
    if present.recap_scanned(r) == 0:
        return out
    for key in present.RECAP_ORDER:
        rows = []
        for item in list(getattr(r, key, None) or []):
            if key == "todos_open":
                text = present.plain(getattr(item, "title", None)) or present.UNKNOWN
                meta = present.recap_todo_meta(item)
            else:
                text = present.plain(getattr(item, "text", None))
                if not text:
                    continue
                meta = present.recap_item_meta(item)
            rows.append({"text": text, "meta": meta, "meeting_id": _id(getattr(item, "meeting_id", None))})
        out["sections"].append({"key": key, "title": present.RECAP_TITLES.get(key, key), "rows": rows,
                                "empty": "" if rows else present.RECAP_EMPTY.get(key, "")})
    return out


def archive_card(item: Any) -> Dict[str, Any]:
    """团队共享的一张卡（只读：没有菜单、播放、删除；时长一律不摆，见 S7 规矩 ④）。"""
    return {"id": archive_mid(item), "title": present.archive_title(item), "sub": present.archive_sub_line(item),
            "topics": list(present.topic_tags(item)), "customer": archive_customer_line(item),
            "when": f"{present.when_label(_get(item, 'started_at'))} 录音", "open": OPEN_SUMMARY,
            "hay": " ".join([present.archive_title(item), present.archive_sub_line(item),
                             archive_customer_line(item), *present.topic_tags(item)])}


def archive_detail(d: Any) -> Dict[str, Any]:
    """团队共享的一场：标题、淡字行、主题、总结正文（空的写那一句、复制键灰着）。"""
    item = _get(d, "item")
    mid = archive_mid(item)
    sub = []
    customer = archive_customer_line(item)
    if customer:
        sub.append(customer)
    sub.append(present.archive_sub_line(item))
    if mid is not None:
        sub.append(f"记录 #{mid}")
    started = present.minute_label(_get(item, "started_at"))
    sub.append(f"录音 {started}" if started else f"录音时间{present.UNKNOWN}")
    text = present.plain(_get(d, "summary_text"))
    return {"id": mid, "title": present.archive_title(item), "sub": "　".join(sub),
            "topics": list(present.topic_tags(item)), "summary": text or ARCHIVE_SUMMARY_EMPTY,
            "can_copy": bool(text)}
