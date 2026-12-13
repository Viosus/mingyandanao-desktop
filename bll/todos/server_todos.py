"""待办三端互通：电脑版、网页版、手机同一张清单，存在明言大脑服务器上（2026-11-05）。纯 bll，零 Qt。

用户 2026-11-05：「网页版和客户端和手机版的待办事项/提醒没有互通」。查下来三端存在三个地方：电脑版手写的在那台电脑的
`todos.json`、网页版在网页服务器上每人一份文件、手机的挂在服务器的记录上；电脑版与网页版的会后待办还是逐家客户翻回看取的
（最多 30 家，没关联客户的——手机语音「提醒我…」记的备忘——一条都取不到），手机上设的提醒时间也不读。用户拍板「服务器加个人待办」
（手机服务端契约 v0.26 同版另一组：`POST /api/todos`、`GET /api/todos` 每条带 `personal`、`PATCH …/cards/{cid}` 收 `title`）。

这里做的
--------
- `fetch`：一次 `GET /api/todos`（未完成的翻到底 + 做完的最近 `done_limit` 条）取本人全部待办——记录上的（AI 提的、手机上手加的）
  与个人待办；每条的键 `meeting:<场次>:<卡>`（同原先的会后待办，勾选那条路不变）；
- `add` / `update` / `set_done` / `remove`：写回服务器，回来的卡就是新的那一条（服务器为准）；
- `push_local`：这台电脑 / 这个人原来存在本机的手写待办，搬到服务器上成个人待办（**只发请求、不碰本机文件**——
  调用方在主线程上按 `Pushed.moved` 的键从文件里删，人这时在界面上加的那一条不会被冲掉；做完的也搬并勾上、
  弹过提醒的记进 `notified`）。服务器还是老版本（没有 `POST /api/todos`，回 404 / 405）就一条不动；
  标题超过服务器字数上限的留在本机并说出来（不截字——改了人写的字比留着糟）；连不上就停、剩下的下次再搬。
  **本机那份文件从此就是「没传上去的」**：在线时加不上（连不上、服务器还不认）的也落在这儿，下一次连上自动搬上去。

条目
----
- 个人待办（`personal`）：`kind=manual`（排在「到点了 / 以后」里，同原先的手写待办），能改内容、能删、能设提醒，点了不跳页；
- 记录上的：`kind=meeting`（「会后」那一组），点了去「会话记录」那一场；手加的（`rule_id=manual`）能改能删，AI 提的只能勾、设提醒；
- `notified`（这台电脑上弹过没有）不在服务器上，`bll/todos/notified.py` 记着；手机自己排自己的闹钟。

错误一律 `BrainError` 原样往上抛（给人看的话是调用方的事）；`unsupported(err)` 判「服务器还不认个人待办」。
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from bll.brain.errors import CANCELLED_MSG, BrainError
from bll.brain.present import plain
from bll.todos import local_store, model
from bll.todos.model import KIND_MANUAL, KIND_MEETING, TodoItem

#: 一页最多取几条（服务器 `GET /api/todos` 的上限）
PAGE_MAX = 200
#: 未完成的最多翻几页（防服务器不理会 offset 时空转）
_MAX_PAGES = 50
NO_TITLE = "（服务器没给标题）"
#: 服务器还不认个人待办（老版本手机服务端没有 `POST /api/todos`）
UNSUPPORTED_STATUSES = (404, 405)
TITLE_NOT_SAVED = "明言大脑服务器还不认改待办内容，内容没改成。"


def _log(msg: str) -> None:
    print(f"[todos.server] {msg}", file=sys.stderr, flush=True)


def _check_cancel(cancel: Optional[Callable[[], bool]]) -> None:
    if cancel is not None and cancel():
        raise BrainError("cancelled", CANCELLED_MSG)


def unsupported(err: BaseException) -> bool:
    """这次失败是不是「服务器还不认个人待办」（只对 `POST /api/todos` 有意义）。"""
    return isinstance(err, BrainError) and err.status in UNSUPPORTED_STATUSES


def parse_key(key: str) -> Optional[Tuple[int, int]]:
    """`meeting:<场次>:<卡>` → (场次, 卡)；认不出返回 None。"""
    parts = str(key or "").split(":")
    if len(parts) != 3 or parts[0] != KIND_MEETING:
        return None
    try:
        return int(parts[1]), int(parts[2])
    except ValueError:
        return None


def is_remote_key(key: str) -> bool:
    return parse_key(key) is not None


def card_to_item(card, notified: Optional[Dict[str, str]] = None) -> Optional[TodoItem]:
    """一张待办卡 → 条目；没有卡 id / 场次 id 的没法成键，返回 None。"""
    mid = getattr(card, "meeting_id", None)
    cid = getattr(card, "id", None)
    if mid is None or cid is None:
        return None
    key = f"{KIND_MEETING}:{int(mid)}:{int(cid)}"
    title = plain(getattr(card, "title", None)) or plain(getattr(card, "body", None)) or NO_TITLE
    try:
        remind = model.remind_text(getattr(card, "remind_at", None) or "")
    except ValueError:
        remind = ""
    manual = getattr(card, "rule_id", None) == "manual"
    personal = getattr(card, "personal", None) is True
    done = bool(getattr(card, "resolved", False))
    seen = (notified or {}).get(key)
    item = TodoItem(kind=KIND_MANUAL if personal else KIND_MEETING, key=key, title=title, done=done,
                    remind_at=remind, notified=bool(remind) and seen == remind,
                    editable=manual, remote=True)
    if personal:
        item.created_at = str(getattr(card, "ts", None) or "")
        return item
    customer = plain(getattr(card, "customer_name", None)) or "未关联客户"
    payload = getattr(card, "payload", None)
    due = plain(payload.get("due_text")) if isinstance(payload, dict) else ""
    item.detail = customer if not due else f"{customer}　时间要求：{due}"
    item.target = ("meetings", {"meeting_id": int(mid)})
    item.when = str(getattr(card, "meeting_started_at", None) or getattr(card, "ts", None) or "")
    return item


def _items(cards, notified) -> List[TodoItem]:
    out = []
    for c in cards:
        it = card_to_item(c, notified)
        if it is None:
            _log("一张待办卡没有场次 id 或卡片 id，跳过")
            continue
        out.append(it)
    return out


def fetch(client, *, done_limit: int = 50, notified: Optional[Dict[str, str]] = None,
          cancel: Optional[Callable[[], bool]] = None) -> List[TodoItem]:
    """本人全部待办：未完成的翻到底，做完的取最近 `done_limit` 条。BrainError 原样往上抛。"""
    open_cards: list = []
    seen = set()
    for _ in range(_MAX_PAGES):
        _check_cancel(cancel)
        page, total = client.list_todos(resolved=False, limit=PAGE_MAX, offset=len(open_cards))
        added = 0
        for c in page:
            if getattr(c, "id", None) in seen:
                continue
            seen.add(getattr(c, "id", None))
            open_cards.append(c)
            added += 1
        if not page or not added:
            break
        if total is not None and len(open_cards) >= total:
            break                                         # 没给总数就翻到空页为止（服务器每页封顶多少不知道）
    done_cards: list = []
    want = max(0, min(PAGE_MAX, int(done_limit)))
    if want:
        _check_cancel(cancel)
        page, _total = client.list_todos(resolved=True, limit=want, offset=0)
        done_cards = [c for c in page if getattr(c, "id", None) not in seen][:want]
    return _items(open_cards, notified) + _items(done_cards, notified)


def add(client, title: str, remind_at: str = "") -> TodoItem:
    """加一条个人待办。空白标题、认不出的提醒时间 → ValueError（中文，不发请求）；服务器的错照抛。"""
    item = local_store.new_item(title, remind_at)            # 只拿它做校验与规整，不落盘
    card = client.add_todo(item.title, item.remind_at or None)
    out = card_to_item(card)
    if out is None:
        raise BrainError("bad_response", "加待办回的形状不对：没有卡片编号")
    if card.personal is not True:                            # 老服务器不会走到这儿（POST 就 405），保险起见
        out.kind, out.target, out.detail = KIND_MANUAL, None, ""
    # 自己手写的这一条：能改能删（2026-12-12 用户第 7 条「写了新的也不能修改」：服务器回的卡要是没带 rule_id，
    # 原先照「AI 提的」算、内容改不了）
    out.editable = True
    return out


def update(client, item: TodoItem, *, title: Optional[str] = None, remind_at=None) -> TodoItem:
    """改内容 / 提醒时间（给了哪个改哪个；`remind_at=""` 清掉提醒）。返回服务器回的那一条。"""
    parsed = parse_key(item.key)
    if parsed is None:
        raise BrainError("invalid", "这条待办不在服务器上。")
    kwargs = {}
    new_title = None
    if title is not None:
        new_title = " ".join(str(title).split())
        if not new_title:
            raise ValueError(local_store.EMPTY_TITLE_MSG)
        kwargs["title"] = new_title
    if remind_at is not None:
        kwargs["remind_at"] = model.remind_text(remind_at) or None
    card = client.set_card(parsed[0], parsed[1], **kwargs)
    out = card_to_item(card) or item
    _keep_shape(out, item)
    if new_title is not None and plain(card.title) != new_title:
        raise BrainError("server", TITLE_NOT_SAVED)        # 老服务器不认 title、照样回 200
    return out


def set_done(client, item: TodoItem, done: bool) -> TodoItem:
    parsed = parse_key(item.key)
    if parsed is None:
        raise BrainError("invalid", "这条待办不在服务器上。")
    card = client.set_card(parsed[0], parsed[1], resolved=bool(done))
    out = card_to_item(card) or item
    _keep_shape(out, item)
    return out


def remove(client, item: TodoItem) -> None:
    parsed = parse_key(item.key)
    if parsed is None:
        raise BrainError("invalid", "这条待办不在服务器上。")
    client.delete_card(parsed[0], parsed[1])


def _keep_shape(out: TodoItem, before: TodoItem) -> None:
    """`PATCH` 回的卡不带 `personal` / 客户：种类、详情、跳哪儿照原来那一条。能不能改内容也照原来那一条
    （一张卡是不是手加的不会变；回的卡没带 `rule_id` 时，原先改一下就变成「AI 提的」、内容再也改不了）。"""
    out.kind, out.detail, out.target, out.when = before.kind, before.detail, before.target, before.when
    if before.editable is not None:
        out.editable = before.editable
    out.created_at = before.created_at or out.created_at
    out.notified = out.notified or (before.notified and before.remind_at == out.remind_at)


@dataclass
class Pushed:
    """`push_local` 的结果。**它不碰本机文件**：调用方（在主线程上）按 `moved` 的键把那几条从文件里删掉。"""

    #: 本机文件里那一条的键 → 服务器上新的那一条
    moved: Dict[str, TodoItem] = field(default_factory=dict)
    #: 服务器还不认个人待办：一条都没动
    unsupported: bool = False
    #: 留在本机的那几条为什么没搬（一句话一条）
    kept: List[str] = field(default_factory=list)
    #: 弹过提醒的那几条（服务器上的新键 → 提醒时间），调用方记进 `notified`
    notified: Dict[str, str] = field(default_factory=dict)

    def said(self) -> str:
        """给人看的那一句；什么都没发生回空串。"""
        parts = []
        if self.moved:
            parts.append(f"原来存在这里的 {len(self.moved)} 条待办已经传到明言大脑服务器上")
        parts.extend(self.kept)
        return "；".join(parts)


def push_local(client, items: List[TodoItem], *, cancel: Optional[Callable[[], bool]] = None) -> Pushed:
    """把本机文件里的手写待办（`items`，调用方读好的那一份）搬到服务器上成个人待办。见文件头。

    只在第一条就连不上时把 BrainError 往上抛；之后的停下、剩下的留着。做完的搬上去再勾上；弹过提醒的记进 `notified`。
    """
    result = Pushed()
    too_long = 0
    left = 0
    stopped: Optional[BrainError] = None
    for t in items:
        if stopped is not None:
            left += 1
            continue
        try:
            _check_cancel(cancel)
            card = client.add_todo(t.title, t.remind_at or None)
            new = card_to_item(card)
            if new is None:
                raise BrainError("bad_response", "加待办回的形状不对：没有卡片编号")
            new.kind, new.target, new.detail = KIND_MANUAL, None, ""
            new.created_at = new.created_at or t.created_at
            if t.done:
                parsed = parse_key(new.key)
                try:
                    client.set_card(parsed[0], parsed[1], resolved=True)
                    new.done = True
                except BrainError as exc:                     # 加上了、没勾上：照样算搬了（服务器上那条没勾，人看得见）
                    _log(f"搬上去的那条没勾上：{exc.message}")
            if t.notified and t.remind_at:
                new.notified = True
                result.notified[new.key] = t.remind_at
            result.moved[t.key] = new
        except BrainError as exc:
            if unsupported(exc) and not result.moved:
                result.unsupported = True
                return result                                # 一条都没动
            if exc.kind == "invalid" and exc.status == 400:
                too_long += 1                                # 服务器不收这一条（多半是字太多）：留在本机
                continue
            if not result.moved and not too_long and exc.kind != "cancelled":
                raise
            stopped = exc
            left += 1
    if too_long:
        result.kept.append(f"{too_long} 条明言大脑服务器没收下（多半是字太多），还留在这台电脑上")
    if stopped is not None and stopped.kind != "cancelled":
        result.kept.append(f"还有 {left} 条没传上去：{stopped.message}")
    return result
