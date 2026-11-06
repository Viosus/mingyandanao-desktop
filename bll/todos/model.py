"""待办条目的形状、到点判据与合成顺序（2026-09-27 S5 #5；2026-10-12 改）。纯数据，零 Qt、零 IO。

`TodoItem.kind` 只有两个值（`KIND_*`），界面上的种类标签由 `KIND_ZH` 翻——翻不出的种类照原码显示成
「其他」而不是 KeyError（同「读共库的码要兜得住没见过的值」那条）。
`key` 是这一条的唯一键，两源各自的前缀：`meeting:<场次 id>:<卡片 id>`、`manual:<uuid>`。
`target` 是点它要去哪：`("meetings", {"meeting_id": 12})` 这种 `(页面 key, 参数)`，None = 点了只勾。

**2026-10-12 拿掉「单子卡在哪一步」**（用户：「待办事项里会对各个功能里面已经完成过的项目进行重复提醒，其实完全
没必要，甚至完全没必要提醒任何功能里面的待办事项」）：那几条由阶段状态按全库算（废件永远是废件、核对只看最后一次
落库的那一回），做完了也一直挂着、又勾不掉。`KIND_STAGE` / `blocked` 连同 `stage_todos.py` 一起删了，侧栏的阶段角标
不动。会后待办（明言大脑复盘里 AI 提的）用户拍板留着。

**提醒时间**（同日用户：「在侧边栏里面专门有一个地方可以管理待办事项，让应用可以在不同的时间显示这些事项」）：
手写的那几条可以带 `remind_at`（`YYYY-MM-DD HH:MM`，北京时间，`bll.clock`）。没带的一直「到点了」；带了的到那一刻
之前只在侧栏「待办」页的「以后」里，到点才出现在首页待办栏，壳层到点弹一个小提醒（`notified` 记弹过没有）。
判据只此一处：`is_due`。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple

KIND_MEETING = "meeting"
KIND_MANUAL = "manual"

KIND_ZH: Dict[str, str] = {KIND_MEETING: "会后", KIND_MANUAL: "手写"}

#: 提醒时间的写法（存进 todos.json 的就是这个样子）
REMIND_FORMAT = "%Y-%m-%d %H:%M"
_REMIND_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")


def kind_zh(kind: str) -> str:
    """种类标签；没见过的值说「其他」，不抛。"""
    return KIND_ZH.get(str(kind or ""), "其他")


def tag_of(item: "TodoItem") -> str:
    """这一条在界面上的种类标签（手写 / 会后）。"""
    return kind_zh(item.kind)


def remind_text(value) -> str:
    """提醒时间 → 存进文件的那一串（`YYYY-MM-DD HH:MM`）；空的回空串；认不出抛中文 ValueError。
    收 datetime，也收字符串（秒那一截去掉）。"""
    if value is None or value == "":
        return ""
    if isinstance(value, datetime):
        return value.strftime(REMIND_FORMAT)
    text = str(value).strip()
    if not text:
        return ""
    if len(text) == 19 and text[16] == ":":
        text = text[:16]                      # 带秒的
    if not _REMIND_RE.match(text):
        raise ValueError(f"提醒时间「{value}」不是「年-月-日 时:分」的样子。")
    try:
        datetime.strptime(text, REMIND_FORMAT)
    except ValueError as exc:
        raise ValueError(f"提醒时间「{value}」不是一个真日子。") from exc
    return text


def remind_dt(item: "TodoItem") -> Optional[datetime]:
    """这一条的提醒时间（datetime）；没带或写坏了是 None。"""
    try:
        text = remind_text(item.remind_at)
    except ValueError:
        return None
    return datetime.strptime(text, REMIND_FORMAT) if text else None


@dataclass
class TodoItem:
    kind: str
    key: str
    title: str
    detail: str = ""
    done: bool = False
    target: Optional[Tuple[str, dict]] = None
    #: 手写的：`bll.clock.now_str()`；排序「新在前」用
    created_at: str = ""
    #: 会后待办：服务器给的时间（原样字符串，排序用；缺就是空串排最后）
    when: str = ""
    #: 手写的：提醒时间（`YYYY-MM-DD HH:MM`，空 = 不提醒、一直显示）
    remind_at: str = ""
    #: 手写的：到点那一下提醒弹过没有（改了提醒时间就清掉）
    notified: bool = False
    #: 能不能改内容、删（2026-11-05 三端互通）：None = 照种类（本机手写的能）；服务器上的看是不是手加的（AI 提的只能勾）
    editable: Optional[bool] = None
    #: 存在明言大脑服务器上（键 `meeting:<场次>:<卡>`），不是本机文件里的
    remote: bool = False

    def can_toggle(self) -> bool:
        """会后与手写都能勾。"""
        return self.kind in (KIND_MEETING, KIND_MANUAL)

    def can_edit(self) -> bool:
        """能改内容、能删：本机手写的、服务器上手加的（个人待办、记录上手加的）；AI 提的不能。"""
        return bool(self.editable) if self.editable is not None else self.kind == KIND_MANUAL

    def can_remind(self) -> bool:
        """能设提醒：本机手写的、服务器上的每一条（手机上也能给 AI 提的设提醒）。"""
        return self.remote or self.kind == KIND_MANUAL


def is_due(item: TodoItem, now: datetime) -> bool:
    """到点了没有：没带提醒时间的一直算到点了；带了的到那一刻才算（写坏的当没带）。"""
    when = remind_dt(item)
    return when is None or when <= now


def due_open(items: List[TodoItem], now: datetime) -> List[TodoItem]:
    """首页待办栏摆的：到点了、没做完的（顺序不动）。"""
    return [t for t in items if not t.done and is_due(t, now)]


#: 服务器上的待办过了点多久就不再弹（2026-11-05 三端互通）：手机自己到点响过了；这台电脑关着时过了的、
#: 换一台新电脑头一回取到的那一批老提醒，一开机全弹出来比不弹糟。本机手写的照旧（程序关着时过了点的，下次启动就弹）。
REMOTE_STALE_MINUTES = 30


def _wants_remind(t: TodoItem) -> bool:
    return t.can_remind() and not t.done and not t.notified


def due_unnotified(items: List[TodoItem], now: datetime) -> List[TodoItem]:
    """该弹提醒的：能设提醒的、带了提醒时间、到点了、没做完、还没弹过；服务器上的只弹过点不到 `REMOTE_STALE_MINUTES` 的。"""
    stale = now - timedelta(minutes=REMOTE_STALE_MINUTES)
    out = []
    for t in items:
        when = remind_dt(t)
        if when is None or not _wants_remind(t) or when > now:
            continue
        if t.remote and when < stale:
            continue
        out.append(t)
    return out


def next_remind(items: List[TodoItem], now: datetime) -> Optional[datetime]:
    """下一个还没到的提醒时间（没做完、没弹过的那几条里最早的那个）；没有回 None。"""
    later = [remind_dt(t) for t in items if _wants_remind(t)]
    later = [w for w in later if w is not None and w > now]
    return min(later) if later else None


def snoozed(now: datetime, minutes: int) -> str:
    """「稍后再提醒」：从现在往后 `minutes` 分钟（至少 1 分钟）。"""
    return (now + timedelta(minutes=max(1, int(minutes)))).strftime(REMIND_FORMAT)


def aggregate(manual: List[TodoItem], meeting: List[TodoItem]) -> List[TodoItem]:
    """两源合成一张清单：手写（新在前）→ 会后（按时间，没时间的排最后）。
    每一源内部不改条目，只排序；同一 key 出现两次留第一次。"""
    manual_sorted = sorted(manual, key=lambda t: t.created_at or "", reverse=True)
    meeting_sorted = sorted(meeting, key=lambda t: (t.when == "", t.when, t.title))
    out: List[TodoItem] = []
    seen = set()
    for t in manual_sorted + meeting_sorted:
        if t.key in seen:
            continue
        seen.add(t.key)
        out.append(t)
    return out


def open_count(items: List[TodoItem]) -> int:
    """还没做完的条数（角标用）。"""
    return sum(1 for t in items if not t.done)


#: 「待办」页的四组（树上那一行写「名字（几条）」）。2026-10-26 从 `activity/todos_activity.py` 挪来：网页版的待办页
#: 也照这一份分组（服务端在 Linux 上没有 Qt，import 不了那个页面），电脑版那边照旧以同名引用。
GROUPS = (("due", "到点了"), ("later", "以后"), ("meeting", "会后"), ("done", "做完的"))


def group_of(item: TodoItem, now: datetime) -> str:
    """这一条落在哪一组（判据在 `is_due`，这里只分组）。"""
    if item.done:
        return "done"
    if item.kind == KIND_MEETING:
        return "meeting"
    return "due" if is_due(item, now) else "later"
