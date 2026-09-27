"""单子卡在哪一步 → 待办条目（2026-09-27 第二轮 S5 #5）。纯函数，零 IO、零 Qt。

输入是 `bll.workflow.stages.stage_states(...)` 算出来的那一列 `StageState`（阶段状态恒由那边从库里算，
这里只翻译、不查库、不改判）。两种状态进清单：
- `blocked`（卡住了，要人处理完才准往下）→ `blocked=True`，`aggregate` 会把它排在最前；
- `active` **且带角标**（「8 个错误」「46/48 已关联」这种有事可做的一句）→ 普通条目。
  `active` 没角标的是「轮到这一步了、但没有具体的事」，摆进待办只会是一句「接单」——不列。
其余（done / pending / skipped）不是待办。

点它去哪：`StageState.hint_target`（「下一步」按钮真正的落点，含参数）——引导的落点常常不是本阶段
的页面（缺料单时要去接单页导入），所以不拿 `page`。它在 `StageState` 上是个属性；这里 callable 也认，
免得那边哪天改成方法这里就静默拿到一个函数对象当落点。
"""
from __future__ import annotations

from typing import Iterable, List

from bll.todos.model import KIND_STAGE, TodoItem


def _target_of(st) -> tuple:
    target = getattr(st, "hint_target", None)
    if callable(target):
        target = target()
    if not isinstance(target, tuple) or len(target) != 2:
        page = str(getattr(st, "page", "") or "")
        return (page, dict(getattr(st, "params", None) or {}))
    page, params = target
    return (str(page or ""), dict(params or {}))


def from_stage_states(states: Iterable) -> List[TodoItem]:
    """卡住的在前、进行中带角标的在后，各自保持阶段顺序；其余状态不进清单。"""
    blocked: List[TodoItem] = []
    active: List[TodoItem] = []
    for st in states or ():
        state = str(getattr(st, "state", "") or "")
        badge = str(getattr(st, "badge", "") or "").strip()
        if state == "blocked":
            is_blocked = True
        elif state == "active" and badge:
            is_blocked = False
        else:
            continue
        title = str(getattr(st, "title", "") or "").strip() or str(getattr(st, "key", "") or "")
        page, params = _target_of(st)
        item = TodoItem(
            kind=KIND_STAGE,
            key=f"stage:{getattr(st, 'key', '')}",
            title=f"{title}：{badge}" if badge else title,
            detail=str(getattr(st, "detail", "") or ""),
            target=(page, params) if page else None,
            blocked=is_blocked,
        )
        (blocked if is_blocked else active).append(item)
    return blocked + active
