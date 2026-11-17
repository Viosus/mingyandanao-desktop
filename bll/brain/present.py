# -*- coding: utf-8 -*-
"""「客户」「会话记录」两页上的字：纯函数与常量，一处写、两页用（2026-09-25 P8a）。

与手机端逐字对照
----------------
文案从手机端原样抄来（`D:\\明之言明言大脑（销售用app）\\mobile_app\\lib\\` 下的
`widgets/customer_recap.dart`、`pages/customer_edit.dart`、`pages/meetings.dart`、
`pages/meeting_detail.dart`、`pages/meeting_intel_views.dart`、`widgets/meeting_topic.dart`），
手机端 v1.14.1 起「拜访」改叫「记录」（契约 v0.12.1，只改给人看的字），这里跟着改。
2026-09-25 复核后再对齐一轮（R1#10）：资料提取状态（`attachment_tile.dart`：排队与提取中都叫
「提取中」、提取了 0 字只说「已提取」、认不得的说「状态未知」）、资料大小按 1000 进位、
复盘缺料那一行（`meeting_detail.dart`：「资料不全：…」/「这一节资料不全，内容仅供参考。」）。

**有意和手机端不一样的地方**（都是电脑版上照抄就成了假话，或者违反电脑版的铁律）：
- 存放状态 `local`：手机端写「只在这台手机上」——电脑版不是那台手机，改成「只在录音的手机上，还没上传」；
- 缺值：手机端写「缺项待补」、资料大小没值时干脆不写，电脑版铁律 3 统一写「未提供」；
- 纪要：手机端「复制纪要」复制 Markdown 原文，电脑版过 `plain()` 复制纯文字（好贴进微信）；
- 提取失败：手机端徽章只写「提取失败」、原因另起一行，电脑版写在同一句里「提取失败：原因」；
- 认不出的码：手机端有几处把服务器的英文码原样摆出来（如历史记录里的 `stopped`），
  电脑版一律说人话（「未知状态」「文件」「其他」……），**不显示原码**（CLAUDE.md「共库」那条通则）；
- 录音时长：手机端列表不写时长；电脑版只在现场实时录音、而且已经结束录音的场次写「约 N 分 M 秒」，
  其余（导入的、只存手机的、超时被停的）一律「未提供」——那几种拿起止时间一减得到的不是录音时长。

**只剩测试在读的原句 2026-10-05 删了**（卡顿与瘦身第五波收尾，24 样：`transcribing_note`、`recap_header`、
`recap_none_scanned_text` 连同 `RECAP_NONE_SCANNED_ADMIN`、`call_breaks_note`、`OPEN_QUESTIONS_NOTE`、
`DEBRIEF_MISSING_NOTE`、`SHARED_DONE` 与纪要 / 复盘状态说明那一串常量）：2026-09-28 铁律 12 之后两页都改摆
自己那几句只说事实的短句（`visit_detail` / `visit_list` / `recap_view` / `meetings_activity` 里的 `*_TEXT` /
`*_LINE`），这些带说明、带下一步的原句再没有页面读。那几处短句的注释里记着手机端原文多出来的那半句；
要逐字对照手机端，去上面那几份 dart 源码看，不在这里留没人用的副本。

服务器回来的自由文本（AI 写的纪要、复盘、摘要、原话摘录，以及客户名、联系人、目的这些人填的字）
上界面前**一律过 `plain()`**：模型输出会带 emoji 与 Markdown，界面纯文字铁律
（`tests/test_plain_text_ui.py`）容不下；人填的字也可能从别处粘来带着这些记号。

这些函数既收模型对象（`bll.brain.models`）也收原始 dict——两种都认，测试与页面各取所便。
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from bll.ai.sanitize import sanitize_reply

#: 缺值一律这么写（铁律 3：不编数、不留白冒充没问题）
UNKNOWN = "未提供"


def _get(obj: Any, key: str, default: Any = None) -> Any:
    """dict 与数据类通吃地取一个值。"""
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _text(v: Any) -> str:
    if v is None or isinstance(v, bool):
        return ""
    return str(v).strip()


def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v)


def number_text(v: Any) -> str:
    """一个数 → 界面上的字：不丢有效位、不出科学计数法、小数去掉末尾多余的 0。

    **别退回 `f"{n:g}"`**（2026-09-25 复核 R1#5）：`%g` 只留 6 位有效数字，
    603384.45 会印成「603384」、1234567.5 印成「1.23457e+06」——金额与尺寸差一分都是假话。
    整数值（含 19000.0 这种）写成整数；其余按 6 位小数写出再去尾零（钱与毫米用不到更细）。
    不是数、布尔、NaN、无穷大 → 空串（调用方据此写「未提供」，不编一个数）。
    """
    n = _num(v)
    if n is None or not math.isfinite(n):
        return ""
    if n == int(n):
        return str(int(n))
    out = ("%.6f" % n).rstrip("0").rstrip(".")
    return "0" if out in ("", "-0") else out


# ── 纯文字闸门 ─────────────────────────────────────────────────────────────

#: sanitize_reply 没覆盖、但界面护栏禁的那几段（麻将 / 扑克 / 带框字母、制表符、箭头、变体选择符）
_EXTRA_PICTO_RE = re.compile("[\U0001F000-\U0001F2FF\u2500-\u259F\u2190-\u21FF\u2B00-\u2BFF\uFE0F]")
_DONE_BOX_RE = re.compile(r"\[[xX]\]\s*")
_OPEN_BOX_RE = re.compile(r"\[ \]\s*")
_LEFT_HASH_RE = re.compile(r"^[ \t]*#{2,}[ \t]*", re.MULTILINE)
#: 行首的引用记号 `> `（可叠几层 `> > `）。只认**后面跟空白或就是行尾**的 `>`：
#: 「>500㎡」这种写法里的 `>` 是正文（大于号），剥了就改了意思。
#: **`> ` 后面紧跟一个数的也不剥**（2026-09-25 C7 核验复现）：销售笔记里的「> 500㎡ 以上的单要走审批」
#: 是「大于 500」，剥成「500㎡ 以上…」意思就反了；而服务器纪要里 `> ` 只用在那句免责声明上（后面是字）。
#: 说不准是记号还是大于号的，照 sanitize「只剥确定是格式的记号」的口径留着（同 D3）。
#: 叠了几层时只留贴着数字的那一层。「> 1. 先发样」「> 2、再报价」里的数是有序列表的序号
#: （数字 + `、`，或数字 + `.`/`)` + 空白），那是引用记号，照剥。
#: 行尾认 `\r`（CRLF 下只有一个 `>` 的空引用行），`\r` 本身不剥。
_QUOTE_NUM_AHEAD = (r"[ \t]*(?![0-9０-９]+(?:、|[.．)）](?:[ \t]|\r?$)))"
                    r"[¥￥$＄+\-−]?[.．]?[0-9０-９]")
_QUOTE_RE = re.compile(
    r"^[ \t]{0,3}(?:>(?:[ \t]+|(?=\r?$))(?!" + _QUOTE_NUM_AHEAD + r"))+", re.MULTILINE)


def plain(text: Any) -> str:
    """服务器的自由文本 → 能上界面的纯文字。

    先剥行首的引用记号 `> `（复核 C7：服务器纪要第三行固定是「> 本纪要由系统按录音自动整理…」，
    「复制纪要」号称纯文字却把它原样带进了微信），再走对话页那道闸 `bll.ai.sanitize.sanitize_reply`
    （剥 emoji、标题井号、粗斜体、代码、表格线，把行首 `- ` 换成「· 」），再把待办勾选框 `[x]` / `[ ]`
    换成「（已完成）」「（未完成）」，最后收掉那道闸管不到的零星记号（落单的 `**`、行首没带空格的 `##`、
    护栏禁的几段图形字符）。引用记号先剥：「> - 条目」「> ## 标题」剥完才轮得到列表与标题那几道；
    `> ` 后面紧跟一个数的不剥（「> 500㎡ 以上」是大于号，见 `_QUOTE_RE` 的注释）。
    **只剥记号，文字与数字一个字不动；节与节之间的空行留着**（标题剥掉之后各节不贴在一起）。
    """
    if text is None:
        return ""
    out = _QUOTE_RE.sub("", str(text))
    out = sanitize_reply(out)
    out = _DONE_BOX_RE.sub("（已完成）", out)
    out = _OPEN_BOX_RE.sub("（未完成）", out)
    out = _LEFT_HASH_RE.sub("", out)
    out = out.replace("**", "").replace("```", "")
    out = _EXTRA_PICTO_RE.sub("", out)
    return out.strip()


def _pt(v: Any) -> str:
    """一格服务器文本 → 纯文字（非字符串、布尔当没有）。客户名、联系人、目的这类人填的字用它。"""
    text = _text(v)
    return plain(text) if text else ""


# ── 时间 ──────────────────────────────────────────────────────────────────

_TS_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d")


def parse_ts(value: Any) -> Optional[datetime]:
    """服务器时间戳（北京时间 `YYYY-MM-DD HH:MM:SS`，也认 ISO 的 `T`）→ datetime；认不出返回 None。"""
    text = _text(value)
    if not text:
        return None
    text = text.replace("T", " ")[:19]
    for fmt in _TS_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def clock(ms: Any) -> str:
    """毫秒 → mm:ss（超过一小时分钟位照常往上加，不另起小时位；手机端 `mmss` 同口径）。
    没有值返回空串（调用方据此不显示时间，不编一个 00:00）。"""
    n = _num(ms)
    if n is None:
        return ""
    total = max(0, int(n)) // 1000
    return f"{total // 60:02d}:{total % 60:02d}"


def duration_text(start: Any, end: Any) -> str:
    """录音时长「N 分 M 秒」（不足一分钟写「M 秒」）。任一端没有、认不出、倒过来 → 「未提供」。
    **绝不拿「现在」当结束时间**——还在录的场次没有时长可说。"""
    a, b = parse_ts(start), parse_ts(end)
    if a is None or b is None or b < a:
        return UNKNOWN
    secs = int((b - a).total_seconds())
    minutes, seconds = divmod(secs, 60)
    return f"{minutes} 分 {seconds} 秒" if minutes else f"{seconds} 秒"


#: 现场实时录音的 mode 码（服务器 `routers/meetings.py` 的 `_MODES`：realtime / imported / local / note）
REALTIME_MODE = "realtime"
#: 结束了录音、按正常路子收尾的状态（recording 还在录没有终点，stopped 是超时被清扫程序停掉的）
_ENDED_STATUSES = ("transcribing", "analyzed", "failed")


def recording_length_text(m: Any) -> str:
    """列表播放条上的录音时长「约 N 分 M 秒」；说不准的一律「未提供」（2026-09-25 复核 R1#1）。

    服务器的 `started_at` 是**建这一场**的时刻，`ended_at` 是点结束、或被超时清扫程序停掉的时刻，
    两个一减只在一种情况下约等于录音时长：**现场实时录音（mode=realtime）而且已经正常结束**
    ——建场就开录、点结束就停。其余都是编出来的数：
    - 导入的录音（imported）：建场时刻是导入的时刻，和录音本身多长无关；
    - 只存手机的（local）：录音在手机上，服务器上的起止不是录音的起止；
    - 笔记（note）：没有录音；
    - 还在录（recording）：没有终点；超时被停（stopped）：终点是清扫程序跑到它的时刻。
    带「约」字：实时录音从建场到真正开录、从点结束到服务器落时间戳都有几秒出入。
    **已知说不准的一种**：超时被停、后来又点了「生成复盘」的实时录音，服务器把 `ended_at` 改成了
    点生成的时刻，状态也变回 transcribing / analyzed，概要里没有任何一格能认出它来。
    """
    if _text(_get(m, "mode")) != REALTIME_MODE:
        return UNKNOWN
    if _text(_get(m, "status")) not in _ENDED_STATUSES:
        return UNKNOWN
    text = duration_text(_get(m, "started_at"), _get(m, "ended_at"))
    return UNKNOWN if text == UNKNOWN else f"约 {text}"


def month_key(started_at: Any, *, today: Optional[datetime] = None) -> str:
    """列表分组的月份头：今年的写「9月」，往年的写「2025年12月」；认不出写「时间未提供」。"""
    t = parse_ts(started_at)
    if t is None:
        return "时间未提供"
    if today is None:
        from bll.clock import now

        today = now()
    return f"{t.month}月" if t.year == today.year else f"{t.year}年{t.month}月"


def when_label(started_at: Any) -> str:
    """卡片右下角的时间「9月23日 10:36」；认不出就原样截到分钟，空的写「未提供」。"""
    t = parse_ts(started_at)
    if t is None:
        text = _pt(started_at)
        return text[:16] if text else UNKNOWN
    return f"{t.month}月{t.day}日 {t.hour:02d}:{t.minute:02d}"


def minute_label(started_at: Any) -> str:
    """精确到分钟的原样时间「2026-09-23 10:36」（手机端 `meetingWhenLabel`）。"""
    text = _pt(started_at)
    return text[:16] if len(text) >= 16 else text


# ── 状态 ──────────────────────────────────────────────────────────────────

STATUS_LABELS = {
    "recording": "录音中",
    # 契约 v0.9.5：录音超时被自动停止。不是故障——音频还在，点「生成复盘」就能跑
    "stopped": "录音超时已停",
    "transcribing": "转写中",
    "analyzed": "已复盘",
    "failed": "失败",
}

#: 笔记（mode=note）的状态说法：没有录音，就没有「录音中 / 转写中」
NOTE_STATUS_LABELS = {
    "transcribing": "整理中",
    "analyzed": "已整理",
    "failed": "整理失败",
    "recording": "未整理",
    "stopped": "未整理",
}

#: 「只存手机」的场（share_state=local）徽章上的字：它录完了，只是没传
LOCAL_ONLY_LABEL = "只存手机，未上传"

#: 状态筛选（手机端 kStatusFilters；stopped 只在「全部」里，同手机端）
STATUS_FILTERS: Tuple[Tuple[str, str], ...] = (
    ("", "全部"), ("recording", "录音中"), ("transcribing", "转写中"),
    ("analyzed", "已复盘"), ("failed", "失败"),
)


#: 状态码认不出（服务器新加了一种、或者写坏了）时徽章上的字
UNKNOWN_STATUS = "未知状态"


def status_label(status: Any, share_state: Any = None, mode: Any = None) -> str:
    """状态徽章上的字。`share_state == "local"` 一律写「只存手机，未上传」；笔记换一套说法；
    空的、认不得的一律写「未知状态」——**不显示原码**（2026-09-25 复核 R3#7：英文码不是人话，
    CLAUDE.md「共库」那条通则压过 spec 里的「原样显示」）。"""
    if _text(share_state) == "local":
        return LOCAL_ONLY_LABEL
    s = _text(status)
    if _text(mode) == "note" and s in NOTE_STATUS_LABELS:
        return NOTE_STATUS_LABELS[s]
    return STATUS_LABELS.get(s, UNKNOWN_STATUS)


def status_tone(status: Any, share_state: Any = None) -> str:
    """徽章的语气（给 QSS 的 `tone` 属性，不是颜色）：accent / warn / neutral / error / done。

    录音中占强调色（销售第一眼要找「这场还在录」）；转写中是中性（只是在排队，不是出事）；
    超时已停与只存手机是提醒（warn，不是报错）；失败是 error；已复盘是 done。
    """
    if _text(share_state) == "local":
        return "warn"
    return {"recording": "accent", "stopped": "warn", "transcribing": "neutral",
            "analyzed": "done", "failed": "error"}.get(_text(status), "neutral")


# ── 对话性质 ───────────────────────────────────────────────────────────────

KIND_LABELS = {"business": "生意洽谈", "social": "人情往来", "mixed": "生意+人情"}
KIND_UNDECIDED = "性质未判定"
AI_JUDGED_SUFFIX = "（AI 判定）"
# 选性质那扇窗的两句说明（KIND_PICK_NOTE / KIND_PICK_NOTE_INFERRED）与带括号说明的清除键
# （KIND_CLEAR_TEXT）2026-09-28 删了（铁律 12）：会话记录页的小窗只剩问题，清除键叫「清除」
# （activity/meetings_activity.KIND_CLEAR_LABEL）。


def _kind_parts(obj: Any) -> Tuple[Optional[str], bool]:
    """(kind, inferred)：认 ConversationKind、dict、字符串、None 四种形态。"""
    if obj is None:
        return None, False
    if isinstance(obj, str):
        return (obj.strip() or None), False
    kind = _text(_get(obj, "kind")) or None
    return kind, _get(obj, "inferred") is True


def kind_label(kind: Any) -> str:
    """business / social / mixed → 中文；没判定或认不得 → 「性质未判定」（不编）。"""
    k, _inferred = _kind_parts(kind)
    return KIND_LABELS.get(k or "", KIND_UNDECIDED)


def kind_text(obj: Any) -> str:
    """带出处的性质：AI 判的后缀「（AI 判定）」。2026-10-15 起只给明言AI 的工具读给模型
    （`bll/ai/brain_tools.py`）；界面上不说 AI 怎么干的活，页面摆 `kind_label`。"""
    k, inferred = _kind_parts(obj)
    return kind_label(k) + (AI_JUDGED_SUFFIX if inferred and k else "")


# ── 客户 ──────────────────────────────────────────────────────────────────

def last_contact_label(value: Any) -> str:
    """「最近联系 2026-09-23」/「从未联系」——只说事实，不自己算「N 天未联系」。"""
    text = _pt(value)
    if not text:
        return "从未联系"
    return f"最近联系 {text[:10]}"


def customer_name_for(m: Any, names: Optional[Dict[int, str]] = None) -> str:
    """一场挂在哪家客户名下：服务器现联的名字 → 本地 id→名称表 → 「客户 #id」→「未关联客户」。
    名字已过 `plain()`（客户名是人填的，可能从别处粘来带着记号，R3#5）。"""
    served = _pt(_get(m, "customer_name"))
    if served:
        return served
    cid = _get(m, "customer_id")
    if not isinstance(cid, int) or isinstance(cid, bool):
        return "未关联客户"
    name = _pt((names or {}).get(cid))
    return name or f"客户 #{cid}"


def customer_card_lines(c: Any) -> List[str]:
    """客户卡片上标题下面那几行：「简称 · 类型」「主联系人 X 电话 / 联系人 N 人 / 暂无联系人」。
    每一格都已过 `plain()`。"""
    head = " · ".join(x for x in (_pt(_get(c, "short_name")), _pt(_get(c, "company_type"))) if x)
    contacts = list(_get(c, "contacts") or [])
    primary = next((x for x in contacts if _get(x, "is_primary") is True), None)
    if primary is not None:
        who = _pt(_get(primary, "name")) or UNKNOWN
        phone = _pt(_get(primary, "phone"))
        people = f"主联系人 {who}" + (f" {phone}" if phone else "")
    elif contacts:
        people = f"联系人 {len(contacts)} 人"
    else:
        people = "暂无联系人"
    return [line for line in (head, people) if line]


# ── 会话记录列表 ────────────────────────────────────────────────────────────

PHONE_RECORDING = "电话录音"
PHONE_RECORDING_NOTE = "这是一通电话录音（导入的通话录音文件）"
IMPORTED_TAG = "导入录音"
NOTE_TAG = "笔记"


def display_title(m: Any, customer_name: str) -> str:
    """卡片大标题：本场主题；还没有主题就用客户名顶（那是电脑版自己顶的，不是服务器编的）。"""
    return _pt(_get(m, "title")) or plain(customer_name)


def title_sub(m: Any, customer_name: str) -> str:
    """标题旁那行淡字：有主题时是「客户 · 时间」，没主题时标题已经是客户名，只剩时间。"""
    when = minute_label(_get(m, "started_at"))
    if not _pt(_get(m, "title")):
        return when
    return " · ".join(x for x in (plain(customer_name), when) if x)


def meta_line(m: Any, orphan_of: Optional[int] = None) -> str:
    """「电话录音（挂在记录 #P 之下）· 和 X 谈」，缺什么略什么。"""
    parts = []
    if _text(_get(m, "segment_kind")) == "phone":
        parts.append(PHONE_RECORDING if orphan_of is None
                     else f"{PHONE_RECORDING}（挂在记录 #{orphan_of} 之下）")
    contact = _pt(_get(m, "contact_name"))
    if contact:
        parts.append(f"和 {contact} 谈")
    return " · ".join(parts)


def tags(m: Any) -> List[str]:
    """卡片底下那排小标签：目的、对话性质、导入录音（电话录音不重复标）、笔记。"""
    out = []
    purpose = _pt(_get(m, "visit_purpose"))
    if purpose:
        out.append(purpose)
    k, _inferred = _kind_parts(_get(m, "conversation_kind"))
    if k:
        out.append(kind_label(k))
    mode = _text(_get(m, "mode"))
    if mode == "imported" and _text(_get(m, "segment_kind")) != "phone":
        out.append(IMPORTED_TAG)
    if mode == "note":
        out.append(NOTE_TAG)
    return out


def topic_tags(m: Any) -> List[str]:
    """本场主题标签（服务器的显示键，手改优先于 AI），已过 `plain()`。"""
    out = []
    for t in _get(m, "tags") or []:
        text = _pt(t) if isinstance(t, str) else ""
        if text:
            out.append(text)
    return out


def open_label(m: Any) -> str:
    """卡片右下角那颗：已复盘写「查看解析」，其余写「查看」。"""
    return "查看解析" if _text(_get(m, "status")) == "analyzed" else "查看"


def group_children(items: Sequence[Any]) -> List[Tuple[Any, int, Optional[int]]]:
    """按父子归组：电话子会议缩进挂在现场那场之下 → [(那一场, 缩进层级 0/1, 父场不在本页时的父 id)]。

    父场不在本页（翻页 / 被删 / 被筛掉）的子会议按顶层显示，第三项是它的父 id，
    `meta_line(m, orphan_of=…)` 据此注明「挂在记录 #P 之下」。只有一层（服务器不许再往下挂）。
    """
    ids = set()
    children: Dict[int, List[Any]] = {}
    for m in items:
        mid = _get(m, "id")
        if isinstance(mid, int):
            ids.add(mid)
        parent = _get(m, "parent_meeting_id")
        if isinstance(parent, int):
            children.setdefault(parent, []).append(m)
    out: List[Tuple[Any, int, Optional[int]]] = []
    for m in items:
        parent = _get(m, "parent_meeting_id")
        if isinstance(parent, int) and parent in ids:
            continue
        out.append((m, 0, parent if isinstance(parent, int) else None))
        mid = _get(m, "id")
        for child in children.get(mid, []) if isinstance(mid, int) else []:
            out.append((child, 1, None))
    return out


def match_text(m: Any, names: Optional[Dict[int, str]] = None) -> str:
    """关键词筛的那一串：主题 / 标签 / 客户 / 联系人 / 目的 / 时间（`matches` 与网页版会话记录页共用这一份）。"""
    return " ".join([
        _text(_get(m, "title")), _pt(_get(m, "title")), *topic_tags(m),
        customer_name_for(m, names), _text(_get(m, "contact_name")),
        _text(_get(m, "visit_purpose")), _text(_get(m, "started_at")),
    ])


def matches(m: Any, query: str = "", status: str = "",
            names: Optional[Dict[int, str]] = None) -> bool:
    """客户端过滤：状态（空 = 全部）+ 关键词（主题 / 标签 / 客户 / 联系人 / 目的 / 时间里包含）。"""
    if status and _text(_get(m, "status")) != status:
        return False
    q = _text(query)
    if not q:
        return True
    return q in match_text(m, names)


def timeline_label(m: Any) -> str:
    """客户详情「历史记录」里的一行：日期时刻 · 目的 · 对话性质 · 和谁谈，缺什么略什么（已过 plain）。"""
    at = _pt(_get(m, "started_at"))
    k, _inferred = _kind_parts(_get(m, "conversation_kind"))
    contact = _pt(_get(m, "contact_name"))
    parts = [at[:16] if at else "", _pt(_get(m, "visit_purpose")),
             kind_label(k) if k else "", f"和 {contact} 谈" if contact else ""]
    return " · ".join(p for p in parts if p)


def timeline_status(m: Any) -> str:
    """历史记录那一行下面的状态小字：已复盘不写（那是常态），其余写状态。"""
    status = _text(_get(m, "status"))
    if status == "analyzed" and _text(_get(m, "share_state")) != "local":
        return ""
    return status_label(status, _get(m, "share_state"), _get(m, "mode"))


# ── 客户回看「上次这家」 ─────────────────────────────────────────────────────

RECAP_TITLE = "上次这家"
RECAP_TITLES = {
    "concerns": "上次他关心的",
    "promises": "我承诺的",
    "open_questions": "上次没谈定的",
    "cues": "关系线索",
    "todos_open": "未完成待办",
}
RECAP_EMPTY = {
    "concerns": "上次没记到他特别在意或疑虑的事。",
    "promises": "上次没记到你承诺过什么。",
    "open_questions": "上次没记到没谈定的事。",
    "cues": "还没有从录音里识别到关系线索。",
    "todos_open": "这几场的待办都完成了。",
}
#: 不是逐字原话时追的那一行
NOT_VERBATIM_NOTE = "AI 整理，未对上原话"
#: 电话场的小标
PHONE_TAG = "电话"
#: 展示顺序
RECAP_ORDER = ("concerns", "promises", "open_questions", "cues", "todos_open")

RECAP_KIND_LABELS = {"concern": "疑虑", "interest": "在意", "promise": "承诺",
                     "question": "未决", "cue": "线索"}
#: 类别码认不出时的字（不显示原码）
OTHER_KIND = "其他"

#: 「上次这家」一场都没扫到时整块只说这一句（2026-09-25 复核 R1#9）：扫了 0 场还说「待办都完成了」
#: 「没记到承诺」是假话——根本没有可看的记录，谈不上完成不完成
RECAP_NONE_SCANNED = "你录的记录里还没有这家已复盘的。"


def recap_scanned(recap_or_count: Any) -> Optional[int]:
    """服务器这次扫了几场（`meetings_scanned`）；没给、给的不是整数 → None。"""
    n = recap_or_count
    if not isinstance(n, int) or isinstance(n, bool):
        n = _get(recap_or_count, "meetings_scanned")
    return n if isinstance(n, int) and not isinstance(n, bool) else None


def recap_kind_label(kind: Any) -> str:
    """回看条目的类别：疑虑 / 在意 / 承诺 / 未决 / 线索；认不出写「其他」，空的写空串。"""
    k = _text(kind)
    if not k:
        return ""
    return RECAP_KIND_LABELS.get(k, OTHER_KIND)


def recap_item_meta(item: Any) -> str:
    """一条回看的元信息行「在意 · 2026-09-23 · 电话 · 03:12」，缺什么略什么。

    类别只在「上次他关心的」那段（concern / interest 两种）才标；mm:ss **只在逐字原话且有时间点时**
    才出现——没对上原话的条目不许标「可回听」。
    """
    kind = _text(_get(item, "kind"))
    at = _pt(_get(item, "started_at"))
    parts = []
    if kind in ("concern", "interest"):
        parts.append(recap_kind_label(kind))
    if at:
        parts.append(at[:10])
    if _text(_get(item, "segment_kind")) == "phone":
        parts.append(PHONE_TAG)
    if _get(item, "is_verbatim") is True and _num(_get(item, "start_ms")) is not None:
        parts.append(clock(_get(item, "start_ms")))
    return " · ".join(parts)


def recap_todo_meta(card: Any) -> str:
    """回看里一条未完成待办下面的日期。"""
    at = _pt(_get(card, "meeting_started_at"))
    return at[:10] if at else ""


# ── 会话详情 ───────────────────────────────────────────────────────────────

#: 复盘七节：契约键 → 中文标题（顺序即展示顺序，恒七节）
DEBRIEF_SECTIONS: Tuple[Tuple[str, str], ...] = (
    ("confirmed", "已确认需求"),
    ("unconfirmed", "未确认疑点"),
    ("missed", "遗漏沟通点"),
    ("script_review", "话术点评"),
    ("risk_review", "风险把控"),
    ("suggestions", "改进建议"),
    ("study_points", "补充学习"),
)
DEBRIEF_GROUP_TITLE = "复盘点评"
MINUTES_TITLE = "纪要"
MINUTES_EMPTY = "这场没整理出纪要内容"
HIGHLIGHTS_TITLE = "高亮时刻"
HIGHLIGHT_NOT_VERBATIM_NOTE = "AI 整理，未对上原话，请回听核实"
SIGNALS_TITLE = "成交信号"
ORDER_CHECK_TITLE = "订单信息核对"
TRANSCRIPT_EMPTY = "没有可显示的转写内容。"
DEBRIEF_MISSING_TITLE = "复盘内容缺失"
STOPPED_NOTE = "录音超时已自动停止，没有提交生成复盘。"


@dataclass
class DebriefSection:
    key: str
    title: str
    #: ok 不是 true（含整节缺失）一律按缺料处理，绝不把「没给 ok」当成「这一节没问题」
    ok: bool
    missing: List[str]
    #: 已过 plain()
    content: str

    @property
    def missing_text(self) -> str:
        """缺料那一行（手机端 `meeting_detail.dart` 原文）：「资料不全：…」，服务器没说缺什么时
        「这一节资料不全，内容仅供参考。」；ok 时空串。"""
        if self.ok:
            return ""
        if self.missing:
            return DEBRIEF_MISSING_PREFIX + "；".join(self.missing)
        return DEBRIEF_MISSING_UNSPECIFIED


#: 复盘一节缺料时那一行（手机端原文）
DEBRIEF_MISSING_PREFIX = "资料不全："
DEBRIEF_MISSING_UNSPECIFIED = "这一节资料不全，内容仅供参考。"


def debrief_sections(debrief: Any) -> List[DebriefSection]:
    """复盘七节，恒七节、顺序固定；缺的节按缺料给出。"""
    d = debrief if isinstance(debrief, dict) else {}
    out = []
    for key, title in DEBRIEF_SECTIONS:
        sec = d.get(key) if isinstance(d.get(key), dict) else {}
        missing = [plain(x) for x in (sec.get("missing") or []) if _text(x)] \
            if isinstance(sec.get("missing"), list) else []
        out.append(DebriefSection(key=key, title=title, ok=sec.get("ok") is True,
                                  missing=[m for m in missing if m],
                                  content=plain(sec.get("content"))))
    return out


@dataclass
class NoteRow:
    """一条「标签 + 原话 + 时间 + 小字」：高亮时刻、成交信号、定下的事共用。"""

    tag: str
    text: str
    #: mm:ss；没有时间点（或没对上原话）为空串
    clock: str
    start_ms: Optional[int]
    #: 追在下面的那行小字（如「AI 整理，未对上原话，请回听核实」）；没有为空串。
    #: 2026-10-15 起界面不摆它，只有明言AI 的工具读给模型
    note: str = ""


HIGHLIGHT_KIND_LABELS = {"concern": "疑虑", "interest": "在意", "question": "未决"}
DECISION_SOURCE_LABELS = {"signal": "成交", "todo": "待办", "promise": "承诺"}


def _code_label(table: Dict[str, str], code: str) -> str:
    """码 → 中文：空的写空串（不标），认不出的写「其他」——**不显示原码**。"""
    if not code:
        return ""
    return table.get(code, OTHER_KIND)


def _ms(v: Any) -> Optional[int]:
    n = _num(v)
    return int(n) if n is not None else None


def highlight_rows(highlights: Iterable[Any]) -> List[NoteRow]:
    """高亮时刻：逐字原话且有时间点才给 mm:ss；没对上原话的追一行免责。"""
    out = []
    for h in highlights or []:
        text = plain(_get(h, "text"))
        if not text:
            continue
        verbatim = _get(h, "is_verbatim") is True
        ms = _ms(_get(h, "start_ms")) if verbatim else None
        kind = _text(_get(h, "kind"))
        out.append(NoteRow(tag=_code_label(HIGHLIGHT_KIND_LABELS, kind), text=text,
                           clock=clock(ms) if ms is not None else "", start_ms=ms,
                           note="" if verbatim else HIGHLIGHT_NOT_VERBATIM_NOTE))
    return out


def signal_rows(signals: Iterable[Any]) -> List[NoteRow]:
    """成交信号：「标签：原话」+ 可回听的时间。"""
    out = []
    for s in signals or []:
        evidence = plain(_get(s, "evidence"))
        label = plain(_get(s, "label"))
        if not evidence and not label:
            continue
        ms = _ms(_get(s, "start_ms"))
        out.append(NoteRow(tag=label, text=evidence, clock=clock(ms) if ms is not None else "",
                           start_ms=ms))
    return out


def decision_rows(minutes: Any) -> List[NoteRow]:
    """纪要里「定下的事」：来源（成交 / 待办 / 承诺）+ 原话 + 时间。"""
    decisions = _get(minutes, "decisions") if minutes is not None else None
    out = []
    for d in decisions or []:
        text = plain(_get(d, "text"))
        if not text:
            continue
        ms = _ms(_get(d, "start_ms"))
        src = _text(_get(d, "source"))
        out.append(NoteRow(tag=_code_label(DECISION_SOURCE_LABELS, src), text=text,
                           clock=clock(ms) if ms is not None else "", start_ms=ms))
    return out


def minutes_topics(minutes: Any) -> List[Tuple[str, str]]:
    """纪要议题 [(标题, 详情)]，都已过 plain()。"""
    out = []
    for t in (_get(minutes, "topics") if minutes is not None else None) or []:
        title = plain(_get(t, "title"))
        if title:
            out.append((title, plain(_get(t, "detail"))))
    return out


# ── 纪要 v0.30（手机销售仓契约「v0.30 纪要改版」：摘要 / 议题要点带归属 / 来访客户 / 问答回顾 / 待跟进 / 我方承诺）──
# 段名与字逐字照手机服务端 `server/meeting_share.summary_text`（minutes.md 同源），电脑版、网页版、手机三处说法一样。

OVERVIEW_TITLE = "摘要"
FOLLOWUP_TITLE = "待跟进"          # 详情页那一节的名字（v0.30 原「会后待办」；待办页等别处照旧叫会后待办）
PROMISES_TITLE = "我方承诺"
QA_TITLE = "问答回顾"
VISITORS_TITLE = "来访客户"
QA_EMPTY = "这场没整理出问答"
TOPIC_OUTCOME_ZH = {"agreed": "已定", "open": "未定", "disputed": "有分歧"}
#: 待跟进「谁来办」（todo payload.owner）
TODO_OWNER_ZH = {"me": "我", "plant": "厂里", "customer": "客户"}


def overview_text(minutes: Any) -> str:
    """摘要：两三句话说清这场和谁、为什么、结果、下一步；老纪要没有这一键 → 空串。"""
    return plain(_get(minutes, "overview")) if minutes is not None else ""


def speaker_names(m: Any) -> Dict[str, str]:
    """说话人 key → 显示的称呼（`speakers[].display`）；没分离说话人 → {}。"""
    out: Dict[str, str] = {}
    for s in _get(m, "speakers") or []:
        key, name = _text(_get(s, "key")), plain(_get(s, "display"))
        if key and name:
            out[key] = name
    return out


def _by(names: Dict[str, str], key: Any) -> str:
    """要点的归属括注（v0.30：发言人不再打头）。"""
    name = names.get(_text(key)) if key is not None else None
    return f"（{name}）" if name else ""


def minutes_outline(m: Any) -> List[Tuple[str, str, List[str]]]:
    """纪要议题（v0.17 起带要点与结论）：[(标题（结论）, 详情, [要点（谁说的）…])]，都已过 plain()。"""
    minutes = _get(m, "minutes")
    names = speaker_names(m)
    out = []
    for t in (_get(minutes, "topics") if minutes is not None else None) or []:
        title = plain(_get(t, "title"))
        if not title:
            continue
        outcome = TOPIC_OUTCOME_ZH.get(_text(_get(t, "outcome")))
        points = []
        for p in _get(t, "points") or []:
            text = plain(_get(p, "text"))
            if text:
                points.append(text + _by(names, _get(p, "speaker")))
        out.append((title + (f"（{outcome}）" if outcome else ""), plain(_get(t, "detail")), points))
    return out


def promise_rows(minutes: Any) -> List[NoteRow]:
    """我方承诺：定下的事里来源是 promise 的原话 + 时间（todo 来源的在待跟进里、signal 在成交信号里，不重复摆）。"""
    out = []
    for d in (_get(minutes, "decisions") if minutes is not None else None) or []:
        text = plain(_get(d, "text"))
        if not text or _text(_get(d, "source")) != "promise":
            continue
        ms = _ms(_get(d, "start_ms"))
        out.append(NoteRow(tag="", text=text, clock=clock(ms) if ms is not None else "", start_ms=ms))
    return out


def visitor_lines(minutes: Any) -> List[str]:
    """来访客户（展会模式）：「[mm:ss] 姓名 · 单位 · 联系方式：需求；下一步：…」。"""
    out = []
    for v in (_get(minutes, "visitors") if minutes is not None else None) or []:
        needs = plain(_get(v, "needs"))
        if not needs:
            continue
        who = " · ".join(x for x in (plain(_get(v, k)) for k in ("name", "company", "contact")) if x)
        follow = plain(_get(v, "follow_up"))
        ms = _ms(_get(v, "start_ms"))
        stamp = f"[{clock(ms)}] " if ms is not None else ""
        out.append(f"{stamp}{who + '：' if who else ''}{needs}{'；下一步：' + follow if follow else ''}")
    return out


def qa_shown(m: Any) -> bool:
    """问答回顾那一节摆不摆：问答模式，或本场问过明言（`assistant_qa` 非空，服务端只给本人）。"""
    return _text(_get(m, "rec_mode")) == "qa" or bool(_get(m, "assistant_qa"))


def qa_pairs(m: Any) -> List[Tuple[str, str]]:
    """问答回顾：[(问那一行, 答那一行)]——对话里的问答（minutes.qa）在前，问明言的（assistant_qa）在后。"""
    minutes = _get(m, "minutes")
    names = speaker_names(m)
    out = []
    for q in (_get(minutes, "qa") if minutes is not None else None) or []:
        text = plain(_get(q, "q"))
        if not text:
            continue
        ms = _ms(_get(q, "start_ms"))
        stamp = f"[{clock(ms)}] " if ms is not None else ""
        ans = plain(_get(q, "a"))
        out.append((f"{stamp}问{_by(names, _get(q, 'asker'))}：{text}",
                    f"答{_by(names, _get(q, 'answerer'))}：{ans}" if ans else "当场没答上"))
    for q in _get(m, "assistant_qa") or []:
        text = plain(_get(q, "q"))
        if not text:
            continue
        ms = _ms(_get(q, "start_ms"))
        stamp = f"[{clock(ms)}] " if ms is not None else ""
        ans = plain(_get(q, "a"))
        out.append((f"{stamp}问明言：{text}", f"明言：{ans}" if ans else "还没执行"))   # 铁律 12：只说事实，不接下一步
    return out


def warnings_of(block: Any) -> List[str]:
    """纪要 / 章节 / 要点里的 warnings，如实摆出来（已过 plain()）。"""
    return [w for w in (plain(x) for x in (_get(block, "warnings") if block is not None else None)
                        or []) if w]


def _yuan(v: Any) -> str:
    """金额 / 毫米 / 片数的字（口径见 `number_text`）；没有值是空串。"""
    return number_text(v)


def facts_groups(facts: Any, *, customer_name: str = "",
                 contact_name: str = "") -> List[Tuple[str, List[Tuple[str, str]]]]:
    """「订单信息核对」里的两组键值：客户信息、商务条款。缺的一律写「未提供」。

    客户名称优先用这场关联的客户档案名（传进来），没有才用 AI 从录音里识别的；
    报价只写第一条的单价，多条注明共几条（手机端同口径）。
    """
    f = facts if isinstance(facts, dict) else {}

    def val(key: str) -> str:
        return plain(f.get(key)) or UNKNOWN

    quoted = [q for q in (f.get("quoted") or []) if isinstance(q, dict)] \
        if isinstance(f.get("quoted"), list) else []
    if not quoted:
        price = UNKNOWN
    else:
        first = _yuan(quoted[0].get("unit_price_yuan_per_m2"))
        price = (f"{first} 元/㎡" + (f"（共 {len(quoted)} 条）" if len(quoted) > 1 else "")) \
            if first else "谈到了报价，单价未说清"
    deposit = _yuan(f.get("deposit_yuan"))
    return [
        ("客户信息", [
            ("客户名称", _text(customer_name) or val("customer_name")),
            ("联系人", _text(contact_name) or UNKNOWN),
            ("项目", val("project_name")),
            ("用途", val("use_case")),
            ("采购时间", val("purchase_timing_text")),
            ("预算", val("budget_text")),
        ]),
        ("商务条款", [
            ("交货时间", val("delivery_date")),
            ("交货地址", val("delivery_address")),
            ("包装方式", val("packaging")),
            ("定金", f"{deposit} 元" if deposit else UNKNOWN),
            ("付款方式", val("payment_terms")),
            ("报价", price),
        ]),
    ]


def facts_item_rows(facts: Any) -> List[Tuple[str, str]]:
    """玻璃明细 [(「明细 1 · 配置原话」, 「宽 × 高 mm · N 片 · 加工：…」)]，缺的写「未提供」。"""
    f = facts if isinstance(facts, dict) else {}
    items = [x for x in (f.get("items") or []) if isinstance(x, dict)] \
        if isinstance(f.get("items"), list) else []
    out = []
    for i, it in enumerate(items, 1):
        spec = plain(it.get("spec_text_raw")) or "（配置未说明）"
        w, h, q = _yuan(it.get("width_mm")), _yuan(it.get("height_mm")), _yuan(it.get("qty"))
        size = f"{w or UNKNOWN} × {h or UNKNOWN} mm · {q or UNKNOWN} 片"
        note = plain(it.get("process_note"))
        out.append((f"明细 {i} · {spec}", size + (f" · 加工：{note}" if note else "")))
    return out


FACTS_ITEMS_EMPTY = "这场对话里没有谈到具体的玻璃配置与尺寸。"


# ── 转写 ──────────────────────────────────────────────────────────────────

def speaker_label(speaker: Any, speaker_roles: Any = None) -> str:
    """说话人：角色表里查得到写「销售 / 客户」，查不到写「说话人N」。
    2026-10-15 用户：界面上不说 AI 怎么干的活——原先后面接的「（AI 推断）」删了。"""
    spk = _text(speaker)
    labels = _get(speaker_roles, "labels") if speaker_roles is not None else None
    role = _text((labels or {}).get(spk)) if isinstance(labels, dict) else ""
    if role == "sales":
        return "销售"
    if role == "customer":
        return "客户"
    if spk.isdigit() and spk.isascii():
        return f"说话人{int(spk) + 1}"
    # 服务商给的说话人标签认不出（不是数字编号）：不把原码摆出来
    return SPEAKER_UNNUMBERED if spk else "说话人"


#: 说话人标签不是数字编号时（认不出）的字
SPEAKER_UNNUMBERED = "说话人（未编号）"


def call_break_label(b: Any) -> str:
    """来电边界那一行（口径与服务端 `call_breaks.render_text`、手机端 `callBreakLabel` 一致）。"""
    kind = {"phone": "电话", "voip": "语音通话"}.get(_text(_get(b, "kind")), "来电或语音通话")
    start = _ms(_get(b, "start_ms")) or 0
    end = _ms(_get(b, "end_ms"))
    if end is None:
        dur = "时长未知"
    else:
        secs = max(0, end - start) // 1000
        dur = "不到一分钟" if secs < 60 else f"约 {(secs + 59) // 60} 分钟"
    who = _pt(_get(b, "contact_name"))
    note = plain(_get(b, "note"))
    return (f"第 {clock(start)} 起有一通{kind}（{dur}），现场录音中断"
            + (f"，对方是 {who}" if who else "") + (f"，备注：{note}" if note else ""))


@dataclass
class TranscriptLine:
    #: "segment"（一句）或 "break"（来电边界）
    kind: str
    clock: str
    start_ms: Optional[int]
    #: 说话人（没有说话人信息时为空串）
    speaker: str
    text: str
    #: 来电边界挂着的那通电话子会议（点了去看它）；没有为 None
    child_meeting_id: Optional[int] = None


def transcript_lines(segments: Iterable[Any], speaker_roles: Any = None,
                     call_breaks: Iterable[Any] = ()) -> List[TranscriptLine]:
    """转写全文：每句 mm:ss + 说话人 + 正文；来电边界按 start_ms 插成一行。

    没时间戳的句子不参与和边界比较位置。
    """
    segs = list(segments or [])
    any_speaker = any(_text(_get(s, "speaker")) for s in segs)
    breaks = sorted(call_breaks or [], key=lambda b: _ms(_get(b, "start_ms")) or 0)
    out: List[TranscriptLine] = []
    bi = 0

    def add_break(b: Any) -> None:
        ms = _ms(_get(b, "start_ms"))
        child = _get(b, "child_meeting_id")
        out.append(TranscriptLine(kind="break", clock=clock(ms) if ms is not None else "",
                                  start_ms=ms, speaker="", text=call_break_label(b),
                                  child_meeting_id=child if isinstance(child, int) else None))

    for s in segs:
        ms = _ms(_get(s, "start_ms"))
        while bi < len(breaks) and ms is not None and (_ms(_get(breaks[bi], "start_ms")) or 0) <= ms:
            add_break(breaks[bi])
            bi += 1
        spk = _text(_get(s, "speaker"))
        out.append(TranscriptLine(
            kind="segment", clock=clock(ms) if ms is not None else "", start_ms=ms,
            speaker=speaker_label(spk, speaker_roles) if (any_speaker and spk) else "",
            text=plain(_get(s, "text"))))
    while bi < len(breaks):
        add_break(breaks[bi])
        bi += 1
    return out


def chapter_range(ch: Any) -> str:
    """章节区间「03:10–07:45」；没有起点返回空串（不猜时间）。"""
    start = _ms(_get(ch, "start_ms"))
    if start is None:
        return ""
    end = _ms(_get(ch, "end_ms"))
    return clock(start) + (f"–{clock(end)}" if end is not None else "")


# ── 存放与共享 ─────────────────────────────────────────────────────────────

SHARE_STATE_LABELS = {
    # 手机端写「只在这台手机上」——电脑版不是那台手机，照抄就是假话
    "local": "只在录音的手机上，还没上传",
    "private": "已上传，只有你看得见",
    "shared": "已共享给运营",
}
UNSHARED_DONE = "已撤回共享，这场又只有你看得见了"


def share_state_label(state: Any) -> str:
    return SHARE_STATE_LABELS.get(_text(state), "未知")


def share_action_label(state: Any) -> str:
    """那一行的按钮字：private → 共享给运营，shared → 撤回共享；local 没得点（返回空串）。
    键灰不灰、别的路上点到时说的原因由 `visit_info_dialog.share_block_reason` 判；灰着的键不挂悬停
    说为什么（2026-09-28 铁律 12）。"""
    return {"private": "共享给运营", "shared": "撤回共享"}.get(_text(state), "")


# ── 补充资料 ───────────────────────────────────────────────────────────────

ATTACHMENT_KIND_LABELS = {"image": "图片", "pdf": "PDF", "excel": "Excel", "word": "Word",
                          "text": "文字", "audio": "录音"}
#: 资料类型认不出时（手机端 `attachmentKindLabel` 同口径，不猜）
ATTACHMENT_KIND_OTHER = "文件"
#: 提取状态认不出时（手机端 `attachmentStatusLabel` 原文）
EXTRACT_STATUS_UNKNOWN = "状态未知"


def _round_half_up(x: float) -> int:
    """四舍五入到整数（同手机端 Dart 的 `round()`；Python 的 round 是银行家舍入，12.5 会给 12）。"""
    return int(math.floor(x + 0.5))


def size_text(n: Any) -> str:
    """字节数 → 「512 B」「12 KB」「3.4 MB」（手机端 `formatBytes`：**按 1000 进位**，MB 一位小数去尾零）；
    没有值写「未提供」（手机端写空，电脑版铁律 3）。下载进度（`download_progress_text`）也走这一个，
    两处的数不许再各算各的（复核 C6）。"""
    b = _num(n)
    if b is None or not math.isfinite(b) or b < 0:
        return UNKNOWN
    if b < 1000:
        return f"{_round_half_up(b)} B"
    if b < 1_000_000:
        return f"{_round_half_up(b / 1000)} KB"
    mb = "%.1f" % (b / 1_000_000)
    return (mb[:-2] if mb.endswith(".0") else mb) + " MB"


def extract_status_label(att: Any) -> str:
    """补充资料的提取状态（手机端 `attachmentStatusLabel`）：排队与提取中都叫「提取中」、
    「已提取 N 字」（0 字只说「已提取」）、「提取失败：原因」、认不得的「状态未知」。"""
    status = _text(_get(att, "extract_status"))
    if status in ("pending", "running"):
        return "提取中"
    if status == "done":
        n = _get(att, "text_chars")
        ok = isinstance(n, int) and not isinstance(n, bool) and n > 0
        return f"已提取 {n} 字" if ok else "已提取"
    if status == "failed":
        why = plain(_get(att, "extract_warning"))
        return "提取失败：" + (why or "服务器没说原因")
    return EXTRACT_STATUS_UNKNOWN


def attachment_kind_label(kind: Any) -> str:
    """资料类型：图片 / PDF / Excel / Word / 文字 / 录音；认不出或没给写「文件」（不显示原码）。"""
    return ATTACHMENT_KIND_LABELS.get(_text(kind), ATTACHMENT_KIND_OTHER)


# ── 卡片 ──────────────────────────────────────────────────────────────────

CARD_KIND_LABELS = {"risk": "风险", "missing_info": "缺漏", "answer": "答疑",
                    "objection": "异议", "quote": "报价", "todo": "待办"}


def card_kind_label(kind: Any) -> str:
    return CARD_KIND_LABELS.get(_text(kind), "提醒")


def todo_details(card: Any) -> List[str]:
    """一条待办下面的几行小字：原话、手动加的、时间要求、谁来办。"""
    out = []
    body = plain(_get(card, "body"))
    if body:
        out.append(f"原话：「{body}」")
    if _text(_get(card, "rule_id")) == "manual":
        out.append("手动加的")
    payload = _get(card, "payload") or {}
    due = plain(payload.get("due_text")) if isinstance(payload, dict) else ""
    owner = todo_owner_text(payload)
    if due:
        out.append(f"时间要求：{due}")
    if owner:
        out.append(f"谁来办：{owner}")
    return out


def todo_owner_text(payload: Any) -> str:
    """待跟进的「谁来办」：v0.30 归类（我 / 厂里 / 客户）+ 原话称呼括注；老卡只有原话就照原话（照手机服务端 `owner_text`）。"""
    p = payload if isinstance(payload, dict) else {}
    zh = TODO_OWNER_ZH.get(_text(p.get("owner")))
    said = plain(p.get("owner_text"))
    if zh and said and said not in (zh, "我"):
        return f"{zh}（{said}）"
    return zh or said


# ── 下载进度 ───────────────────────────────────────────────────────────────

def download_progress_text(done_bytes: int, total_bytes: Optional[int] = None,
                           what: str = "录音") -> str:
    """「正在下载录音（3.2 MB）」/「正在下载资料（1.2 MB / 3.4 MB）」。

    **大小一律走 `size_text`**（2026-09-25 复核 C6）：原先这里按 1024 进位、资料那一行按 1000，
    同一份文件在同一页上写着两个数（行上「3.4 MB」，点开后「0.0 / 3.2 MB」）。两处共用一个换算，
    总大小那一截与资料那一行逐字相同。
    """
    done = max(0, int(done_bytes or 0))
    if total_bytes and total_bytes > 0:
        return f"正在下载{what}（{size_text(done)} / {size_text(total_bytes)}）"
    return f"正在下载{what}（{size_text(done)}）"


def upload_progress_text(done_bytes: int, total_bytes: Optional[int] = None) -> str:
    """「正在上传录音（3.2 MB / 48 MB）」；不知道总大小时只写已传的（2026-09-27 S7）。

    同下载那句，大小一律走 `size_text`（1000 进位）：预检拦下超限文件时说的「上限 200 MB」
    与这里的「/ 48 MB」是同一种算法，数对得上。
    """
    done = max(0, int(done_bytes or 0))
    if total_bytes and total_bytes > 0:
        return f"正在上传录音（{size_text(done)} / {size_text(total_bytes)}）"
    return f"正在上传录音（{size_text(done)}）"


# ── 团队共享（服务器叫 archive；只有运营管理账号能看，2026-09-27 第二轮 S7） ──────────

def archive_title(item: Any) -> str:
    """团队共享卡片的大标题：本场主题优先（与会话记录卡片同一个口径），没有就用客户名，
    再没有写「记录 #N」（N 是服务器给的编号，不编）。已过 `plain()`。"""
    mid = _get(item, "meeting_id")
    if not isinstance(mid, int) or isinstance(mid, bool):
        mid = _get(item, "id")
    title = _pt(_get(item, "title")) or _pt(_get(item, "customer_name"))
    if title:
        return title
    if isinstance(mid, int) and not isinstance(mid, bool):
        return f"记录 #{mid}"
    return f"记录（编号{UNKNOWN}）"


def archive_sub_line(item: Any) -> str:
    """团队共享卡片 / 详情抬头的那行淡字：「销售 张三 · 时长未提供 · 共享于 2026-09-23 10:36」。

    **时长恒写「未提供」，不读服务器给的 `duration_text`**（与 `recording_length_text` 同一条规矩）：
    那是服务器拿起止时间一减算出来的，对导入的录音是上传花的时间、对超时被停的场是清扫程序跑到它的
    时刻，而 archive 概要里没有 mode / status 可以分辨哪一场的数是真的——宁可说没有，也不摆一个
    看着很像录音时长的假数（铁律 3）。
    """
    who = _pt(_get(item, "salesperson_username")) or UNKNOWN
    when = minute_label(_get(item, "shared_at")) or UNKNOWN
    return f"销售 {who} · 时长{UNKNOWN} · 共享于 {when}"


def archive_matches(item: Any, query: str = "") -> bool:
    """团队共享的客户端过滤：关键词在主题 / 标签 / 客户 / 销售 / 时间（录音与共享时刻）里包含。"""
    q = _text(query)
    if not q:
        return True
    hay = " ".join([
        _text(_get(item, "title")), _pt(_get(item, "title")), *topic_tags(item),
        _text(_get(item, "customer_name")), _pt(_get(item, "customer_name")),
        _text(_get(item, "salesperson_username")),
        _text(_get(item, "started_at")), _text(_get(item, "shared_at")),
    ])
    return q in hay
