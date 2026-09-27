"""会后待办：从明言大脑服务器每家客户的复盘里收未完成的待办卡片（2026-09-27 第二轮 S5 #5）。

只读、不落库、不落盘。跑在 `BrainTask` 的线程里（`activity/todo_feed.py` 起），这里不碰 Qt。

怎么收
------
服务器没有「我的全部待办」这一个接口，只有客户视角的回看 `GET /api/customers/{cid}/recap`
（`Recap.todos_open` = 这家客户名下还没勾掉的待办卡）。所以是：先翻客户列表（按
`client.list_customers` 的分页一页页取，最多 `max_customers` 家——一家就是一次请求，
30 家就是 30 次，不封顶首页一进就把网打满），再逐家取回看。

看了几家要如实说（返回的第二项，界面原样摆）：
- 取全了：「会后待办：看了全部 N 个客户」；
- 被 `max_customers` 截了：「会后待办：看了 N 个客户（服务器一共 M 个）」；
  服务器没给总数时说「看了前 N 个客户（服务器没说一共几个）」——不拿看过的家数冒充总数。

条目
----
`TodoItem(kind="meeting", key="meeting:<场次 id>:<卡片 id>")`，标题过 `present.plain()`
（服务器的自由文本会带 emoji 与 Markdown，同客户页与会话记录页的口径），`detail` 是客户名
（有「时间要求」原话的接在后面），`done` 照卡片的 `resolved`，`when` 取那场的开始时间
（回看里的待办卡带 `meeting_started_at`），点它去「会话记录」页的那一场。
卡片没有 id 或没有场次 id 的没法成键、也没法勾，跳过并记一行 stderr。

失败一律是 `bll.brain.errors.BrainError`（client 抛的原样往上），这里**不吞**——
映射成给人看的话是 feed 的事。`cancel()` 在两次请求之间看一眼，真停了抛 `cancelled`。
"""
from __future__ import annotations

import sys
from typing import Callable, List, Optional, Tuple

from bll.brain.errors import CANCELLED_MSG, BrainError
from bll.brain.present import plain
from bll.brain.settings import MEETINGS_LIMIT_MAX
from bll.todos.model import KIND_MEETING, TodoItem

#: 客户列表一页最多要几家（服务器的上限，与 settings 那边同一个值）
_PAGE_MAX = MEETINGS_LIMIT_MAX

NO_CUSTOMERS_NOTE = "会后待办：服务器上一个客户都没有"
NO_TITLE = "（服务器没给标题）"


def _log(msg: str) -> None:
    print(f"[todos.meeting] {msg}", file=sys.stderr, flush=True)


def _check_cancel(cancel: Optional[Callable[[], bool]]) -> None:
    if cancel is not None and cancel():
        raise BrainError("cancelled", CANCELLED_MSG)


def _customer_name(c) -> str:
    # 服务器上的客户名也可能带着模型输出的记号（铁律 5）：与标题一样过一遍 plain
    raw = str(getattr(c, "name", None) or getattr(c, "short_name", None) or "")
    return plain(raw) or "未提供客户名"


def _list_customers(client, max_customers: int, cancel) -> Tuple[list, Optional[int]]:
    """翻客户列表到 `max_customers` 家为止。返回 (客户, 服务器给的总数或 None)。"""
    wanted = max(1, int(max_customers))
    customers: list = []
    seen: set = set()
    total: Optional[int] = None
    while len(customers) < wanted:
        _check_cancel(cancel)
        ask = min(wanted - len(customers), _PAGE_MAX)
        page = client.list_customers(limit=ask, offset=len(customers))
        # 服务器不理会 limit 多给了也只收这么多——`max_customers` 是硬上限，不然「看了全部 N 个」是假话
        items = list(getattr(page, "items", None) or [])[:ask]
        if getattr(page, "total", None) is not None:
            total = int(page.total)
        added = 0
        for c in items:
            cid = getattr(c, "id", None)
            if cid is None or cid in seen:
                continue
            seen.add(cid)
            customers.append(c)
            added += 1
        if not items or not added:
            break                                   # 最后一页，或服务器没理会 offset（别空转）
        if total is not None and len(customers) >= total:
            break                                   # 服务器说的总数到了
        # 没给总数时不按「这一页没取满」判最后一页——服务器每页封顶比 ask 小时会漏掉后面的
        # 并说成「看了全部」；多翻一页拿到空页再停，至多多一次请求
    return customers, total


def _note(seen: int, total: Optional[int], wanted: int) -> str:
    if seen == 0 and (total is None or total == 0):
        return NO_CUSTOMERS_NOTE
    if total is not None:
        if total > seen:
            return f"会后待办：看了 {seen} 个客户（服务器一共 {total} 个）"
        return f"会后待办：看了全部 {seen} 个客户"
    if seen >= wanted:
        return f"会后待办：看了前 {seen} 个客户（服务器没说一共几个）"
    return f"会后待办：看了全部 {seen} 个客户"


def card_to_item(card, customer_name: str) -> Optional[TodoItem]:
    """一张待办卡 → 条目；没法成键的返回 None。"""
    mid = getattr(card, "meeting_id", None)
    card_id = getattr(card, "id", None)
    if mid is None or card_id is None:
        return None
    title = plain(getattr(card, "title", None)) or plain(getattr(card, "body", None)) or NO_TITLE
    payload = getattr(card, "payload", None)
    due = plain(payload.get("due_text")) if isinstance(payload, dict) else ""
    detail = customer_name if not due else f"{customer_name}　时间要求：{due}"
    when = str(getattr(card, "meeting_started_at", None) or getattr(card, "ts", None) or "")
    return TodoItem(
        kind=KIND_MEETING,
        key=f"meeting:{int(mid)}:{int(card_id)}",
        title=title,
        detail=detail,
        done=bool(getattr(card, "resolved", False)),
        target=("meetings", {"meeting_id": int(mid)}),
        when=when,
    )


def collect_open_todos(client, *, max_customers: int,
                       cancel: Optional[Callable[[], bool]] = None,
                       progress: Optional[Callable[[int, int], None]] = None,
                       ) -> Tuple[List[TodoItem], str]:
    """收会后待办。返回 (条目, 看了几家那句话)。BrainError 原样往上抛。"""
    wanted = max(1, int(max_customers))
    customers, total = _list_customers(client, wanted, cancel)
    out: List[TodoItem] = []
    n = len(customers)
    for i, c in enumerate(customers):
        _check_cancel(cancel)
        name = _customer_name(c)
        recap = client.customer_recap(c.id)
        for card in getattr(recap, "todos_open", None) or []:
            item = card_to_item(card, name)
            if item is None:
                _log(f"客户「{name}」名下一张待办卡没有场次 id 或卡片 id，跳过")
                continue
            out.append(item)
        if progress is not None:
            progress(i + 1, n)
    return out, _note(n, total, wanted)
