"""加工 Excel 时「按列算」「算一格」的那点四则运算（2026-12-16）。

为什么程序自己算、不让模型把结果填进来：铁律 1「数由程序算、由程序核」——「单价都加一成」「金额 = 面积 × 单价」
交给模型逐格写数，几百行里错一格没人看得出来。模型只交一条式子（`D*1.1`、`ROUND(E*F, 2)`），程序逐行代进去算。

式子怎么写（与 Excel 公式同一套写法，只认这几样）：
- 数：`12`、`1.5`；百分号 `10%` = 0.1；
- 一格：`D5`、`$D$5`；**按列算时**光写列字母 `D` = 这一行的 D 格；
- 四则与括号：`+ - * /`、`( )`；全角的 `×` `÷` `（` `）` `，` 也认；
- 函数：`SUM` `MIN` `MAX` `AVERAGE`（参数可以是一块 `D2:D50`，空格与不是数的格跳过，同 Excel）、
  `ROUND(x, n)` `ROUNDUP(x, n)` `ROUNDDOWN(x, n)`（逢五进一同 Excel：离零远的那边）、`ABS(x)`。

**算不出就是算不出**（铁律 3）：直接点到的格是空的、不是数、除以 0——这一格不写，回 `CalcError` 说清是哪一格，
调用方把这一行记成「算不出」，绝不拿 0 顶。数一律 `Decimal`，不让 0.1 + 0.2 写成 0.30000000000000004。
数字的读法只经 `bll/numfmt.parse_num`（「1,300」「１３００」都认）。
"""

from __future__ import annotations

import re
from decimal import ROUND_DOWN, ROUND_HALF_UP, ROUND_UP, Decimal, InvalidOperation
from typing import Callable

from bll.numfmt import parse_num

#: 全角写法折成半角
_FOLD = str.maketrans({"×": "*", "÷": "/", "（": "(", "）": ")", "，": ",", "＋": "+", "－": "-", "＊": "*",
                       "／": "/", "％": "%", "：": ":", "　": " "})

_TOKEN = re.compile(r"\s*(?:(?P<num>\d+(?:\.\d+)?|\.\d+)|(?P<name>\$?[A-Za-z]+\$?\d*)|(?P<op>[-+*/(),:%]))")

#: 认得的函数
FUNCS = ("SUM", "MIN", "MAX", "AVERAGE", "ROUND", "ROUNDUP", "ROUNDDOWN", "ABS")
#: 参数可以是一块格子的那几个
_AGGREGATES = ("SUM", "MIN", "MAX", "AVERAGE")

_CELL = re.compile(r"^\$?([A-Z]{1,3})\$?(\d+)$")
_COL = re.compile(r"^\$?([A-Z]{1,3})$")


class CalcError(Exception):
    """算不出 / 式子写错：`str(exc)` 是给人看的那一句。"""


def col_index(letters: str) -> int:
    """列字母 → 第几列（A = 1）。"""
    n = 0
    for ch in letters.upper():
        n = n * 26 + (ord(ch) - ord("A") + 1)
    return n


def col_letters(index: int) -> str:
    out = ""
    while index > 0:
        index, rem = divmod(index - 1, 26)
        out = chr(ord("A") + rem) + out
    return out


def _tokens(text: str) -> list[tuple[str, str]]:
    s = str(text or "").translate(_FOLD).strip()
    if s.startswith("="):
        s = s[1:]
    out: list[tuple[str, str]] = []
    pos = 0
    while pos < len(s):
        if s[pos:].strip() == "":
            break
        m = _TOKEN.match(s, pos)
        if m is None or m.end() == pos:
            raise CalcError(f"式子「{text}」里「{s[pos:pos + 6].strip()}」认不出。")
        kind = m.lastgroup
        out.append((kind, m.group(kind).upper() if kind == "name" else m.group(kind)))
        pos = m.end()
    if not out:
        raise CalcError("式子是空的。")
    return out


class Expr:
    """一条解析好的式子。`eval(get, row)` 算一次；`formula(row)` 写成 Excel 公式。"""

    def __init__(self, text: str, *, row_mode: bool) -> None:
        self.text = str(text or "")
        self.row_mode = row_mode
        self._toks = _tokens(self.text)
        self._pos = 0
        self._tree = self._expr()
        if self._pos != len(self._toks):
            raise CalcError(f"式子「{self.text}」后半截「{''.join(t for _k, t in self._toks[self._pos:])}」多出来了。")

    # ---- 解析 ----

    def _peek(self) -> tuple[str, str] | None:
        return self._toks[self._pos] if self._pos < len(self._toks) else None

    def _take(self, want: str = "") -> tuple[str, str]:
        tok = self._peek()
        if tok is None or (want and tok[1] != want):
            raise CalcError(f"式子「{self.text}」没写完整。")
        self._pos += 1
        return tok

    def _expr(self):
        node = self._term()
        while (tok := self._peek()) is not None and tok[1] in ("+", "-"):
            self._take()
            node = ("bin", tok[1], node, self._term())
        return node

    def _term(self):
        node = self._unary()
        while (tok := self._peek()) is not None and tok[1] in ("*", "/"):
            self._take()
            node = ("bin", tok[1], node, self._unary())
        return node

    def _unary(self):
        tok = self._peek()
        if tok is not None and tok[1] in ("-", "+"):
            self._take()
            inner = self._unary()
            return ("neg", inner) if tok[1] == "-" else inner
        node = self._atom()
        while (tok := self._peek()) is not None and tok[1] == "%":
            self._take()
            node = ("pct", node)
        return node

    def _atom(self):
        kind, val = self._take()
        if kind == "num":
            return ("num", Decimal(val))
        if val == "(":
            node = self._expr()
            self._take(")")
            return node
        if kind != "name":
            raise CalcError(f"式子「{self.text}」里「{val}」放错了地方。")
        nxt = self._peek()
        if nxt is not None and nxt[1] == "(":
            if val not in FUNCS:
                raise CalcError(f"式子「{self.text}」里的「{val}」不认得（只认 {'、'.join(FUNCS)}）。")
            self._take("(")
            args = [self._arg(val)]
            while (tok := self._peek()) is not None and tok[1] == ",":
                self._take()
                args.append(self._arg(val))
            self._take(")")
            return ("fn", val, args)
        return self._ref(val)

    def _arg(self, fn: str):
        start = self._pos
        tok = self._peek()
        if tok is not None and tok[0] == "name" and self._pos + 1 < len(self._toks) and self._toks[self._pos + 1][1] == ":":
            if fn not in _AGGREGATES:
                raise CalcError(f"{fn} 里不能放一块格子。")
            a = self._ref(self._take()[1])
            self._take(":")
            b = self._ref(self._take()[1])
            return ("range", a, b)
        self._pos = start
        return self._expr()

    def _ref(self, name: str):
        m = _CELL.match(name)
        if m:
            return ("cell", col_index(m.group(1)), int(m.group(2)), name)
        m = _COL.match(name)
        if m:
            if not self.row_mode:
                raise CalcError(f"式子「{self.text}」里的「{name}」只写了列，要写成 {name}5 这样带行号的格。")
            return ("col", col_index(m.group(1)), name)
        raise CalcError(f"式子「{self.text}」里「{name}」认不出。")

    # ---- 算 ----

    def eval(self, get: Callable[[int, int], object], row: int = 0) -> Decimal:
        return self._eval(self._tree, get, row)

    def _value(self, get, col: int, r: int, *, strict: bool) -> Decimal | None:
        raw = get(r, col)
        num = parse_num(raw) if not isinstance(raw, Decimal) else raw
        if num is None:
            if strict:
                where = f"{col_letters(col)}{r}"
                raise CalcError(f"{where} 是空的" if raw in (None, "") else f"{where} 不是数（「{raw}」）")
            return None
        try:
            return num if isinstance(num, Decimal) else Decimal(repr(num))
        except InvalidOperation:
            return None

    def _eval(self, node, get, row: int) -> Decimal:
        kind = node[0]
        if kind == "num":
            return node[1]
        if kind == "cell":
            return self._value(get, node[1], node[2], strict=True)
        if kind == "col":
            return self._value(get, node[1], row, strict=True)
        if kind == "neg":
            return -self._eval(node[1], get, row)
        if kind == "pct":
            return self._eval(node[1], get, row) / Decimal(100)
        if kind == "bin":
            a, b = self._eval(node[2], get, row), self._eval(node[3], get, row)
            op = node[1]
            if op == "+":
                return a + b
            if op == "-":
                return a - b
            if op == "*":
                return a * b
            if b == 0:
                raise CalcError("除以 0")
            return a / b
        if kind == "fn":
            return self._fn(node[1], node[2], get, row)
        raise CalcError("式子认不出。")

    def _fn(self, name: str, args: list, get, row: int) -> Decimal:
        if name in _AGGREGATES:
            nums: list[Decimal] = []
            for a in args:
                if a[0] == "range":
                    c1, r1 = self._corner(a[1], row)
                    c2, r2 = self._corner(a[2], row)
                    for r in range(min(r1, r2), max(r1, r2) + 1):
                        for c in range(min(c1, c2), max(c1, c2) + 1):
                            v = self._value(get, c, r, strict=False)
                            if v is not None:
                                nums.append(v)
                else:
                    nums.append(self._eval(a, get, row))
            if name == "SUM":
                return sum(nums, Decimal(0))
            if not nums:
                raise CalcError(f"{name} 里没有一格是数")
            if name == "MIN":
                return min(nums)
            if name == "MAX":
                return max(nums)
            return sum(nums, Decimal(0)) / Decimal(len(nums))
        if name == "ABS":
            if len(args) != 1:
                raise CalcError("ABS 只要一个数")
            return abs(self._eval(args[0], get, row))
        # ROUND / ROUNDUP / ROUNDDOWN
        if len(args) not in (1, 2):
            raise CalcError(f"{name} 要两个数：哪个数、留几位小数")
        x = self._eval(args[0], get, row)
        digits = int(self._eval(args[1], get, row)) if len(args) == 2 else 0
        mode = {"ROUND": ROUND_HALF_UP, "ROUNDUP": ROUND_UP, "ROUNDDOWN": ROUND_DOWN}[name]
        return round_to(x, digits, mode)

    def _corner(self, ref, row: int) -> tuple[int, int]:
        if ref[0] == "cell":
            return ref[1], ref[2]
        return ref[1], row

    # ---- 写成 Excel 公式 ----

    def formula(self, row: int = 0) -> str:
        """写回成 Excel 公式（`=D5*E5`）：按列算时光写的列字母补上这一行的行号。"""
        out = []
        toks = self._toks
        for i, (kind, val) in enumerate(toks):
            is_call = i + 1 < len(toks) and toks[i + 1][1] == "("      # 函数名（SUM 也是三个字母，_COL 匹配得上）
            if kind == "name" and self.row_mode and not is_call and _COL.match(val):
                out.append(f"{val}{row}")
            else:
                out.append(val)
        return "=" + "".join(out)


def round_to(x: Decimal, digits: int, mode=ROUND_HALF_UP) -> Decimal:
    """留几位小数（负数 = 到十位、百位）。"""
    q = Decimal(1).scaleb(-digits)
    try:
        return x.quantize(q, rounding=mode)
    except InvalidOperation:
        return x


def plain(value: Decimal):
    """算出来的数写进格子时的样子：整数写成 int、带小数的写成 float（去掉多余的尾零）。"""
    if value == value.to_integral_value():
        try:
            return int(value)
        except (OverflowError, ValueError):
            return float(value)
    return float(value.normalize())
