"""待办条目的形状与合成顺序（2026-09-27 S5 #5）。纯数据，零 Qt、零 IO。

`TodoItem.kind` 只有三个值（`KIND_*`），界面上的种类标签由 `KIND_ZH` 翻——翻不出的种类照原码显示成
「其他」而不是 KeyError（同「读共库的码要兜得住没见过的值」那条）。
`key` 是这一条的唯一键，三源各自的前缀：`stage:<阶段 key>`、`meeting:<场次 id>:<卡片 id>`、`manual:<uuid>`。
`target` 是点它要去哪：`("orders", {"order_id": 12})` 这种 `(页面 key, 参数)`，None = 点了只勾。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

KIND_STAGE = "stage"
KIND_MEETING = "meeting"
KIND_MANUAL = "manual"

KIND_ZH: Dict[str, str] = {KIND_STAGE: "卡住", KIND_MEETING: "会后", KIND_MANUAL: "手写"}


def kind_zh(kind: str) -> str:
    """种类标签；没见过的值说「其他」，不抛。"""
    return KIND_ZH.get(str(kind or ""), "其他")


def tag_of(item: "TodoItem") -> str:
    """这一条在界面上的种类标签：单子那种**只有卡住了才叫「卡住」**，进行中带角标的叫「进行中」
    ——复核实跑看到「接单：缺合同、料单」（active）也挂着黄色「卡住」，侧栏上它明明是进行中。"""
    if item.kind == KIND_STAGE and not item.blocked:
        return "进行中"
    return kind_zh(item.kind)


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
    #: 单子卡住了（blocked）：排最前
    blocked: bool = False

    def can_toggle(self) -> bool:
        """卡住那种没有「做完」一说（做完的判据是阶段状态自己变），只有会后与手写能勾。"""
        return self.kind in (KIND_MEETING, KIND_MANUAL)


def aggregate(stage: List[TodoItem], manual: List[TodoItem], meeting: List[TodoItem]) -> List[TodoItem]:
    """三源合成一张清单：卡住的 → 进行中带角标的 → 手写（新在前）→ 会后（按时间，没时间的排最后）。
    每一源内部不改条目，只排序；同一 key 出现两次留第一次。"""
    blocked = [t for t in stage if t.blocked]
    active = [t for t in stage if not t.blocked]
    manual_sorted = sorted(manual, key=lambda t: t.created_at or "", reverse=True)
    meeting_sorted = sorted(meeting, key=lambda t: (t.when == "", t.when, t.title))
    out: List[TodoItem] = []
    seen = set()
    for t in blocked + active + manual_sorted + meeting_sorted:
        if t.key in seen:
            continue
        seen.add(t.key)
        out.append(t)
    return out


def open_count(items: List[TodoItem]) -> int:
    """还没做完的条数（角标用）。"""
    return sum(1 for t in items if not t.done)
