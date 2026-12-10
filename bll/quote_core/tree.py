"""搭计算明细用的小工具：参数叶子、输入叶子、计算节点，以及本单改动怎么盖上去。

一份报价每次都从头搭（输入 + 公司数据 + 本单改动 → 整棵树），不在旧树上就地改：
改了数量、换了配置会让价目表换一行，就地重算会漏掉这种变化。搭一次是毫秒级的事。

纯标准库。
"""

from __future__ import annotations

from decimal import Decimal
from typing import Callable

from .model import Node, Source
from .num import D, ZERO, q, text

#: op → 符号
_OP_SIGN = {"mul": " × ", "div": " ÷ "}


def unit_text(value: Decimal | None, unit: str, places: int | None, *, group: bool | None = None) -> str:
    """数 + 单位。千分位只给钱（单位以「元」开头），毫米、片数不加。"""
    if group is None:
        group = unit.startswith("元")
    s = text(value, places, group=group)
    if value is None:
        return s
    return f"{s} {unit}".rstrip() if unit else s


class Builder:
    """攒节点。`overrides` 是本单改动：参数 key → 新值。"""

    def __init__(self, overrides: dict | None = None):
        self.nodes: dict[str, Node] = {}
        self.over: dict[str, Decimal] = {}
        for k, v in (overrides or {}).items():
            d = D(v)
            if d is not None:
                self.over[str(k)] = d
        self.used: set[str] = set()

    # ---------------------------------------------------------------- 叶子

    def param(self, key: str, name: str, value, unit: str = "", *, source: Source | None = None,
              vis: str = "sales", edit: str = "", layer: str = "company", places: int | None = None,
              floor=None, missing: str = "", note: str = "") -> Node:
        """参数叶子。同一个 key 已经有了就直接用（同一条加价规则的单价挂在好几行下面，是同一个数）。"""
        if key in self.nodes:
            return self.nodes[key]
        v = D(value)
        node = Node(key=key, name=name, kind="param", op="value", value=v, unit=unit, places=places,
                    source=source, vis=vis, edit=edit, layer=layer, default=v, floor=D(floor),
                    missing="" if v is not None else (missing or f"{name}：未提供"), note=note)
        self._apply_override(node)
        node.formula = source.label if source else ""
        node.shown = unit_text(node.value, unit, places)
        self.nodes[key] = node
        return node

    def input(self, key: str, name: str, value, unit: str = "", *, status: str = "",
              source: Source | None = None, vis: str = "customer", places: int | None = None,
              edit: str = "sales", missing: str = "") -> Node:
        """输入叶子：一片玻璃的事实。本单可以改（改了状态就是「人填」）。"""
        if key in self.nodes:
            return self.nodes[key]
        v = D(value)
        node = Node(key=key, name=name, kind="input", op="value", value=v, unit=unit, places=places,
                    source=source, vis=vis, edit=edit, layer="", default=v, status=status or ("缺" if v is None else ""),
                    missing="" if v is not None else (missing or f"{name}：未提供"))
        if key in self.over:
            self.used.add(key)
            node.value = self.over[key]
            node.flags.append("overridden")
            node.status = "人填"
            node.layer = "quote"
            node.missing = ""
        node.formula = source.label if source else ""
        node.shown = unit_text(node.value, unit, places)
        self.nodes[key] = node
        return node

    def effective(self, key: str, value):
        """一个输入在本单改动之后是多少（搭树之前要用它去匹配价目表）。"""
        return self.over[key] if key in self.over else D(value)

    def _apply_override(self, node: Node) -> None:
        if node.key in self.over:
            self.used.add(node.key)
            node.value = self.over[node.key]
            node.flags.append("overridden")
            node.layer = "quote"
            node.missing = ""

    # ---------------------------------------------------------------- 计算

    def calc(self, key: str, name: str, args: list[str], *, op: str = "sum", unit: str = "",
             places: int | None = None, quantize: bool = False, vis: str = "customer",
             formula: str | None = None, fn: Callable[[list[Decimal]], Decimal | None] | None = None,
             missing_from: list[str] | None = None, missing: str = "", edit: str = "",
             overridable: bool = False, source: Source | None = None, note: str = "") -> Node:
        """计算节点。`args` 里 sum 的项以「-」开头表示减。`fn` 给特殊算法（取大、按上下限）。

        任一子节点算不出，本节点就算不出，缺什么照抄那个子节点的（`missing_from` 指定先看谁，
        同老引擎「先说缺数量、再说缺尺寸、再说没价」的顺序）。
        `overridable`：本单能直接改这个数（单价由成本模型算出来、销售照样能改本单价），
        改了之后子节点照样留着给内部核算看，值用改过的。
        """
        signs, kids = [], []
        for a in args:
            neg = a.startswith("-")
            k = a[1:] if neg else a
            if k not in self.nodes:
                raise KeyError(f"计算明细里没有「{k}」")
            signs.append(-1 if neg else 1)
            kids.append(self.nodes[k])
        node = Node(key=key, name=name, kind="calc", op=op, args=list(args), unit=unit, places=places,
                    quantize=quantize, vis=vis, edit=edit, source=source, note=note)

        absent = [c for c in kids if c.value is None]
        if absent:
            first = None
            for k in (missing_from or []):
                hit = self.nodes.get(k)
                if hit is not None and hit.value is None:
                    first = hit
                    break
            first = first or absent[0]
            node.missing = missing or first.missing or f"{first.name}：未提供"
        else:
            vals = [c.value for c in kids]
            try:
                if fn is not None:
                    value = fn(vals)
                elif op == "sum":
                    value = sum((s * v for s, v in zip(signs, vals)), ZERO)
                elif op == "mul":
                    value = Decimal(1)
                    for v in vals:
                        value *= v
                elif op == "div":
                    value = vals[0]
                    for v in vals[1:]:
                        if v == 0:
                            raise ZeroDivisionError
                        value /= v
                elif op == "max":
                    value = max(vals)
                else:
                    raise ValueError(op)
            except ZeroDivisionError:
                value = None
                node.missing = missing or f"{name}：除数是 0，算不出"
            node.value = value
            if value is not None and quantize and places is not None:
                node.value = q(value, places)
        node.default = node.value

        if overridable and key in self.over:
            self.used.add(key)
            node.default = node.value
            node.value = self.over[key]
            node.flags.append("overridden")
            node.layer = "quote"
            node.missing = ""

        node.formula = formula if formula is not None else self._formula(op, kids, signs)
        node.shown = self._shown(op, kids, signs, node)
        self.nodes[key] = node
        return node

    @staticmethod
    def _formula(op: str, kids: list[Node], signs: list[int]) -> str:
        if op == "sum":
            out = ""
            for i, (c, s) in enumerate(zip(kids, signs)):
                if i == 0:
                    out = ("-" if s < 0 else "") + c.name
                else:
                    out += (" - " if s < 0 else " + ") + c.name
            return out
        if op in _OP_SIGN:
            return _OP_SIGN[op].join(c.name for c in kids)
        if op == "max":
            return "max(" + ", ".join(c.name for c in kids) + ")"
        return ""

    @staticmethod
    def _shown(op: str, kids: list[Node], signs: list[int], node: Node) -> str:
        """代入数字的式子。子项太多（几十行相加）就不摊开，只写结果。"""
        result = unit_text(node.value, node.unit, node.places)
        if "overridden" in node.flags:
            return f"本单改为 {result}（算出来是 {unit_text(node.default, node.unit, node.places)}）"
        if node.value is None or not kids or len(kids) > 6 or op not in ("sum", "mul", "div", "max"):
            return result
        if len(kids) == 1 and op in ("sum", "max"):
            return result
        parts = [unit_text(c.display(), c.unit, c.places) for c in kids]
        if op == "sum":
            body = parts[0] if signs[0] > 0 else "-" + parts[0]
            for p, s in zip(parts[1:], signs[1:]):
                body += (" - " if s < 0 else " + ") + p
        elif op == "max":
            body = "max(" + ", ".join(parts) + ")"
        else:
            body = _OP_SIGN[op].join(parts)
        return f"{body} = {result}"

    # ---------------------------------------------------------------- 收尾

    def residuals(self) -> None:
        """加和节点：子项显示值相加与本节点显示值差的那几分记成尾差（照员工 Excel 合计时常见）。"""
        for node in self.nodes.values():
            if node.op != "sum" or node.value is None or node.places is None or not node.args:
                continue
            total = node.display()
            acc = ZERO
            ok = True
            for a in node.args:
                neg = a.startswith("-")
                c = self.nodes[a[1:] if neg else a]
                d = c.display()
                if d is None:
                    ok = False
                    break
                acc += -d if neg else d
            if ok and total is not None:
                diff = q(total - acc, node.places)
                node.residual = diff if diff != 0 else None
