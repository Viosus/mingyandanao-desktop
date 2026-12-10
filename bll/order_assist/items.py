"""订单助手卡上摆哪几项、每项有哪几个选项（2026-12-09）。

判据都借 `bll/inbox/view.py` 与 `checklist`（`row_problem` / `counts_as_missing` / `choose_plan` / `option_name`），
这里只按「谁来补」分组、把每一项能点的几个值摆出来：

- 要向客户要的：算缺、而且是「重要」的项（同卡片状态片标红那一档）；世上没有的玻璃另摆在这一组的末尾（只看、不点）；
- 要你定的：有冲突的（几份资料各自的说法）、可推断还没确认的（推断出来的那个值）——只数有效必答的，同 `Tally.to_confirm`；
- 可以补的：算缺、不重要的项；
- 要核一下的：工艺审核外协 / 要确认、与内控 / 国标不同——只是几行数据，不挡「齐了」。

每项的选项（`Choice`）：有冲突的是几份资料各自的说法（带出处）；可推断的是推断的那个值；单选题再加清单上的选项；
这家客户以前几单定过的值（`history`）另起几个，标出是哪一单。哪一个是「推荐」由 `advise` 交、程序核过才标。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from bll.order_assist import text as T

#: 一项最多摆几个选项（键排一行装不下就折行；再多就是清单本身太长，人用「填写…」）
MAX_CHOICES = 8
#: 「要核一下的」那一组最多几行
MAX_CHECKS = 6


@dataclass
class Choice:
    value: str                 # 点了写进去的值（单选题是选项原文）
    label: str                 # 键上的字
    source: str = ""           # 出处（数据）：某份资料 / 「上一单 JX…」/ 清单
    quote: str = ""            # 原句（悬停里摆）
    kind: str = "option"       # said（资料里的说法）/ inferred（推断）/ history（以前几单）/ option（清单选项）
    recommended: bool = False
    why: str = ""              # 推荐的理由（AI 说的话 = 数据）


@dataclass
class Item:
    key: str
    label: str
    status: str
    group: str
    value: str = ""            # 现值（没有写「未提供」，铁律 3）
    important: bool = False
    kind: str = "text"         # text / choice / file
    options: tuple = ()
    choices: list = field(default_factory=list)
    excusable: bool = False
    note: str = ""             # 没收齐缺什么、为什么待定（数据）
    material: list = field(default_factory=list)   # 交给模型的这一项的证据行（数据，`advise` 用）

    @property
    def recommended(self) -> Choice | None:
        return next((c for c in self.choices if c.recommended), None)


def norm(value) -> str:
    """比两个值是不是同一个：NFKC、去空白、不分大小写。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(value or ""))).casefold()


def _group_of(row) -> str:
    if row.status == "conflict":
        return T.GROUP_DECIDE
    if row.status == "inferred":
        return T.GROUP_DECIDE if row.effective_required else ""
    if row.counts_as_missing:
        return T.GROUP_ASK if row.spec.important else T.GROUP_FILL
    return ""


def _evidence_lines(row) -> list[str]:
    """这一项的证据（给模型看的材料，也是程序核推荐时认的来源）：出处、值、原句、推断依据。"""
    out = []
    for e in row.evidences:
        if getattr(e, "blank", False):
            continue
        bit = f"{e.source or '资料'}：{e.value}"
        if e.rule:
            bit += f"（依据：{e.rule}）"
        elif e.quote and e.quote != e.value:
            bit += f"（原句：{e.quote}）"
        out.append(bit)
    return out


def _said_choices(row) -> list[Choice]:
    """有冲突的：几份资料各自的说法（同一个说法只摆一次，出处并在一起）。"""
    from bll.inbox.checklist import INFERRED

    seen: dict[str, Choice] = {}
    for e in row.evidences:
        value = str(e.value or "").strip()
        if not value or getattr(e, "blank", False):
            continue
        k = norm(e.norm or value)
        src = str(e.source or "")
        if e.kind == INFERRED and e.rule:
            src = f"按{e.rule}"
        got = seen.get(k)
        if got is None:
            seen[k] = Choice(value=value, label=value, source=src, quote=str(e.quote or ""), kind="said")
        elif src and src not in got.source:
            got.source = f"{got.source}；{src}" if got.source else src
    return list(seen.values())


def _option_choices(row) -> list[Choice]:
    from bll.inbox import view

    return [Choice(value=o, label=view.option_name(o), source="", kind="option") for o in row.spec.options]


def _merge(choices: list[Choice], more: list[Choice]) -> list[Choice]:
    """往后接几个选项，值相同的不重摆（单选题的说法与清单选项常是同一个）。"""
    have = {norm(c.value) for c in choices}
    for c in more:
        k = norm(c.value)
        if k and k not in have:
            choices.append(c)
            have.add(k)
    return choices


def item_of(row, *, history: dict | None = None) -> Item | None:
    """一行审单详情 → 卡上的一项；不该摆在卡上的回 None。"""
    from bll.inbox import view

    group = _group_of(row)
    if not group:
        return None
    spec = row.spec
    choices: list[Choice] = []
    if row.status == "conflict":
        choices = _said_choices(row)
    elif row.status == "inferred" and str(row.value or "").strip():
        first = next((e for e in row.evidences if not getattr(e, "blank", False)), None)
        src = f"按{first.rule}" if (first is not None and first.rule) else (first.source if first is not None else "")
        choices = [Choice(value=str(row.value), label=str(row.value), source=src,
                          quote=str(getattr(first, "quote", "") or ""), kind="inferred")]
    if spec.kind == "choice" and spec.options:
        choices = _merge(choices, _option_choices(row))
    for value, where in (history or {}).get(spec.key, ())[:3]:
        choices = _merge(choices, [Choice(value=value, label=value, source=where, kind="history")])
    return Item(key=spec.key, label=spec.label, status=row.status, group=group,
                value=view.row_value(row), important=bool(spec.important), kind=spec.kind,
                options=tuple(spec.options), choices=choices[:MAX_CHOICES],
                excusable=bool(getattr(row, "excusable", False)), note=str(row.note or ""),
                material=_evidence_lines(row))


def collect(res, *, history: dict | None = None) -> list[Item]:
    """一份结论里要摆在卡上的那几项（按 要向客户要的 / 要你定的 / 可以补的 排，组内照清单先后）。"""
    if res is None:
        return []
    got = [it for it in (item_of(r, history=history) for r in res.items) if it is not None]
    order = {g: i for i, g in enumerate(T.GROUPS)}
    return sorted(got, key=lambda it: order.get(it.group, 9))


#: 交给模型的「这一单资料里的原句」最多几句、一共几个字（2026-12-09 真跑：缺的项自己没有证据，
#: 组10 那一单 12 项只推荐出 1 项——表尾「含税含运费到北京」这种话只挂在别的项上，模型看不到）
SENTENCES_MAX = 40
SENTENCES_CHARS = 3000
#: 这几项的证据是逐行的明细，句子又多又长，不放进原句那一段（尺寸、产品明细在卡上本来就不用推荐）
_ROW_KEYS = ("sizes", "product_detail")


def doc_sentences(res) -> list[str]:
    """这一单资料里读到的原句：每一项证据里抄下来的原文片段、读文件时抄下的加工要求原句，去重、限量，
    每句前面写出处。缺的项没有自己的证据，模型只能照这几句推荐；程序核推荐的值与原句也认这几句（`advise._corpus`）。"""
    if res is None:
        return []
    out: list[str] = []
    seen: set[str] = set()
    total = 0

    def add(text, where: str) -> bool:
        nonlocal total
        t = " ".join(str(text or "").split())
        if len(t) < 4:
            return True
        k = norm(t)
        if k in seen:
            return True
        line = f"{where}：{t}" if where else t
        if len(out) >= SENTENCES_MAX or total + len(line) > SENTENCES_CHARS:
            return False
        seen.add(k)
        out.append(line)
        total += len(line)
        return True

    for row in getattr(res, "items", None) or []:
        if getattr(getattr(row, "spec", None), "key", "") in _ROW_KEYS:
            continue
        for e in getattr(row, "evidences", None) or []:
            if getattr(e, "blank", False) or getattr(e, "rule", ""):
                continue                    # 程序照规则推出来的不是资料里的话
            if not add(getattr(e, "quote", "") or "", str(getattr(e, "source", "") or "")):
                return out
    for line in getattr(res, "requirements", None) or []:
        if not add(line, "加工要求原句"):
            break
    return out


def glass_lines(res) -> list[str]:
    """世上没有的玻璃（只看、不点）：一种一行「配置：哪几层」。"""
    found = list(getattr(res, "nonexistent", None) or ())
    return [f"{f.config}：{f.layer_text}" for f in found]


def check_lines(res) -> list[str]:
    """「要核一下的」那几行（数据，口径同 `InboxResult.headline`）：工艺审核外协 / 要确认几片、与内控 / 国标不同几处。"""
    if res is None:
        return []
    from bll.inbox.capability import CONFIRM, OUTSOURCE

    out: list[str] = []
    rv, cap = res.review, res.capability
    rows = list(getattr(rv, "rows", None) or ())
    if rows:
        for code, word in ((OUTSOURCE, "外协"), (CONFIRM, "要确认")):
            n = sum(1 for r in rows if r.status == code)
            if n:
                out.append(f"工艺审核：{word} {n} 片")
    elif cap is not None:
        for code, word in ((OUTSOURCE, "外协"), (CONFIRM, "要确认")):
            n = sum(1 for g in (getattr(cap, "groups", None) or ()) if g.status == code)
            if n:
                out.append(f"工厂判断：{word} {n} 种")
    n = sum(1 for d in (res.internal or ()) if getattr(d, "different", False))
    if n:
        out.append(f"与内控标准不同 {n} 处")
    n = sum(1 for d in (res.standards or ()) if getattr(d, "different", False))
    if n:
        out.append(f"与国标不同 {n} 处")
    return out[:MAX_CHECKS]


def plan_choice(res, key: str, value: str) -> dict | None:
    """人点了卡上某一项的某个值之后怎么写（同审单详情「值」那一格的下拉，`view.choose_plan`）：

    - {"do": "confirm", "value": …}：可推断、点的正好是推断的那个值；
    - {"do": "fill", "value": …}：直接记下；
    - {"do": "dialog", …}：要写具体的、或后面跟着要问几项（`view.choose_plan` 交回的那一份，弹审单详情同一扇小窗）。
    不在这一份结论里回 None。"""
    from bll.inbox import view

    row = next((r for r in (res.items if res is not None else []) if r.spec.key == key), None)
    if row is None:
        return None
    value = str(value or "").strip()
    if not value:
        return None
    if row.status == "inferred" and norm(value) == norm(row.value):
        return {"do": "confirm", "value": row.value}
    if row.spec.kind == "choice" and row.spec.options:
        option = next((o for o in row.spec.options if norm(o) == norm(value) or norm(view.option_name(o)) == norm(value)),
                      None)
        if option is not None:
            return view.choose_plan(res, key, option)
    return {"do": "fill", "value": value}
