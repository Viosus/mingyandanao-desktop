"""三种看法：客户版 / 销售版 / 内部核算——谁看得到计算明细里的哪几样，判据只在这一处。

电脑上的报价页、销售服务端交给手机的 JSON、导出的文件都调 `view_of`，裁字段不靠界面藏
（2026-10-21 方案第五节；成本模型的元/吨、取材率、利润系数只有内部核算看得到——原先报价页下拉、
AI 工具、trace_json 三处都把它们摆给了销售）。

- customer：名字、值、单位、算不出的原因；不给公式、来源、底价、本单改之前的值。
- sales：再加公式、代入的式子、来源说明、底价、谁能改；internal 节点整个不出。
- internal：全部。

一个节点下面有看不见的子节点时，它的「代入的式子」只留结果——不然子节点的数会顺着式子漏出去。

纯标准库。
"""

from __future__ import annotations

from .model import VIS_ORDER, Ledger, Node
from .num import text

VIEWS = ("customer", "sales", "internal")
VIEW_ZH = {"customer": "客户版", "sales": "销售版", "internal": "内部核算"}

#: 账号等级 → 最多能看哪一种（2026-10-21 拍板第 2、4 件：成本层只给管理员；basic 销售也能报价，看销售版）
ROLE_MAX_VIEW = {"basic": "sales", "pro": "sales", "admin": "internal"}


def visible(node: Node, view: str) -> bool:
    return VIS_ORDER.index(node.vis or "customer") <= VIS_ORDER.index(view)


def max_view(role: str) -> str:
    """账号等级最多能看哪种。认不出的等级按最少的给（客户版）。"""
    return ROLE_MAX_VIEW.get(str(role or ""), "customer")


def clamp_view(view: str, role: str) -> str:
    """要的看法超过账号能看的，就降到能看的那一种。"""
    top = max_view(role)
    want = view if view in VIEWS else top
    return want if VIEWS.index(want) <= VIEWS.index(top) else top


def can_edit(node: Node, role: str) -> bool:
    """这个人能不能在本单改这一格。"""
    if not node.edit:
        return False
    if node.edit == "admin":
        return role == "admin"
    return role in ("basic", "pro", "admin")


def _node_dict(ledger: Ledger, node: Node, view: str, role: str, seen: set) -> dict:
    kids = []
    hidden = False
    for a in node.args:
        k = a[1:] if a.startswith("-") else a
        child = ledger.nodes.get(k)
        if child is None:
            continue
        if not visible(child, view):
            hidden = True
            continue
        kids.append(_node_dict(ledger, child, view, role, seen))
    out = {
        "key": node.key, "name": node.name, "kind": node.kind, "unit": node.unit,
        "value": None if node.value is None else str(node.display()),
        "text": text(node.display(), node.places, group=True) if node.value is not None else "",
        "missing": node.missing if node.value is None else "",
        "status": node.status,
        "children": kids,
    }
    if view in ("sales", "internal"):
        out["formula"] = node.formula if not (hidden and node.kind != "calc") else ""
        out["shown"] = node.shown if not hidden else (f"{out['text']} {node.unit}".strip() if node.value is not None else "")
        if hidden and node.source is not None:
            out["formula"] = node.source.label
        out["source"] = node.source.label if node.source else ""
        out["layer"] = node.layer
        out["editable"] = can_edit(node, role)
        # 原值与底价按「去掉无意义的尾零」写（价目表里存的是浮点，128.0 写成 128）
        out["default"] = None if node.default is None else text(node.default)
        out["floor"] = None if node.floor is None else text(node.floor)
        out["overridden"] = "overridden" in node.flags
        out["flags"] = list(node.flags)
        out["note"] = node.note
        out["residual"] = None if node.residual is None else str(node.residual)
    if view == "internal" and node.source is not None:
        out["ref"] = node.source.ref
    return out


def view_of(ledger: Ledger, view: str, *, role: str = "admin") -> dict:
    """按看法裁好的整棵树（嵌套 dict，可直接交给手机 / 存导出）。`role` 决定 `editable`。"""
    view = view if view in VIEWS else "customer"
    root = ledger.nodes.get(ledger.root)
    tree = _node_dict(ledger, root, view, role, set()) if root is not None else {}
    total = ledger.total
    out = {
        "view": view, "view_zh": VIEW_ZH[view], "policy": ledger.policy,
        "total": None if total is None else str(total),
        "total_text": text(total, 2, group=True) if total is not None else "",
        "tree": tree,
    }
    if view != "customer":
        out["warnings"] = list(ledger.warnings)
    return out


def leak_free(ledger: Ledger, view: str) -> bool:
    """自查：这一种看法交出去的东西里，有没有看不见的节点的值（测试与服务端出货前都调）。"""
    shown = repr(view_of(ledger, view))
    for node in ledger.nodes.values():
        if visible(node, view) or node.value is None:
            continue
        if node.kind == "param" and node.source is not None and node.source.kind in ("cost_cell", "coefficient"):
            token = text(node.value)
            if len(token) >= 3 and token in shown:
                return False
    return True
