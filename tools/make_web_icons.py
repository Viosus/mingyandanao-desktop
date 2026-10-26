"""从 `ui/widgets/line_icons.py` 生成网页版的线条图标（2026-10-26 网页版第 0 期）。

电脑版的图标是 QPainter 按 24×24 格子上的几笔画的（`_ICONS`），网页版用同一份数据转成 SVG，名字一个不改——
两端是同一套图标。图标是界面元素不是文字，铁律 5 管的是文字（同电脑版 `arrow_marks` 的判例）。
不 import 那个模块（它顶上 import PySide6），用 `ast.literal_eval` 读出 `_ICONS` / `_ALIASES` 两张字面量表。

几种笔画怎么转（与 `line_icons.paint_icon` / `arrow_marks._chevron_path` 同一套算法）：
- P / F：路径原样（只有绝对坐标的 M L H V C Q Z，SVG 直接认），F 填充；
- C / D：圆（D 实心）；R / RF：圆角矩形（RF 实心）；
- A：Qt 的弧（0 度在三点钟、正角逆时针、y 向下画面上看也是逆时针）→ SVG `A`，正扫角 sweep-flag=0；
- G：齿轮外廓，每格四个点（齿根 0 / 齿顶 0.18、0.58 / 齿根 0.76），与 `_gear_path` 逐点相同；
- V：折线箭头，框 = 四周留 0.28 / 0.224 的边，与 `paint_icon` 里 V 那一支相同。
线宽：电脑版是边长的 0.083 倍 → 24 格里 1.992。

产物 `web/client/src/icons/lineIcons.ts`（`tests/test_web_theme.py` 钉着与源数据一致）。
用法：`.venv\\Scripts\\python.exe tools\\make_web_icons.py [--check]`
"""

from __future__ import annotations

import argparse
import ast
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "ui" / "widgets" / "line_icons.py"
OUT = ROOT / "web" / "client" / "src" / "icons" / "lineIcons.ts"
GRID = 24.0
STROKE = round(GRID * 0.083, 3)
HEADER = "由 tools/make_web_icons.py 从 ui/widgets/line_icons.py 生成，别手改；加图标改那边再重跑"


def _literal(name: str):
    tree = ast.parse(SRC.read_text(encoding="utf-8"))
    for node in tree.body:
        targets = []
        if isinstance(node, ast.Assign):
            targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
            value = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            targets = [node.target.id]
            value = node.value
        if name in targets:
            return ast.literal_eval(value)
    raise KeyError(f"{SRC.name} 里没有 {name}")


def _n(x: float) -> str:
    text = f"{x:.3f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def _arc(x: float, y: float, w: float, h: float, start: float, sweep: float) -> str:
    cx, cy, rx, ry = x + w / 2, y + h / 2, w / 2, h / 2

    def point(deg: float) -> tuple[float, float]:
        rad = math.radians(deg)
        return cx + rx * math.cos(rad), cy - ry * math.sin(rad)

    sx, sy = point(start)
    ex, ey = point(start + sweep)
    large = 1 if abs(sweep) > 180 else 0
    sweep_flag = 0 if sweep > 0 else 1
    return f"M{_n(sx)} {_n(sy)} A{_n(rx)} {_n(ry)} 0 {large} {sweep_flag} {_n(ex)} {_n(ey)}"


def _gear(cx: float, cy: float, ro: float, ri: float, n: int) -> str:
    n = max(3, int(n))
    step = 2 * math.pi / n
    pts = []
    for k in range(n):
        a0 = k * step
        for frac, r in ((0.0, ri), (0.18, ro), (0.58, ro), (0.76, ri)):
            a = a0 + frac * step
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    head, *rest = pts
    return f"M{_n(head[0])} {_n(head[1])} " + " ".join(f"L{_n(x)} {_n(y)}" for x, y in rest) + " Z"


def _chevron(direction: str) -> str:
    inset = GRID * 0.28
    bx, by, bw, bh = inset, inset * 0.8, GRID - inset * 2, GRID - inset * 1.6
    cx, cy, hw, hh = bx + bw / 2, by + bh / 2, bw / 2, bh / 2
    if direction in ("left", "right"):
        tip = -hw if direction == "left" else hw
        pts = ((cx - tip, cy - hh), (cx + tip, cy), (cx - tip, cy + hh))
    else:
        tip = -hh if direction == "up" else hh
        pts = ((cx - hw, cy - tip), (cx, cy + tip), (cx + hw, cy - tip))
    (x0, y0), (x1, y1), (x2, y2) = pts
    return f"M{_n(x0)} {_n(y0)} L{_n(x1)} {_n(y1)} L{_n(x2)} {_n(y2)}"


_FILL = 'fill="currentColor" stroke="none"'


def part_svg(part) -> str:
    kind = part[0]
    if kind == "P":
        return f'<path d="{part[1]}"/>'
    if kind == "F":
        return f'<path d="{part[1]}" {_FILL}/>'
    if kind in ("C", "D"):
        extra = f" {_FILL}" if kind == "D" else ""
        return f'<circle cx="{_n(part[1])}" cy="{_n(part[2])}" r="{_n(part[3])}"{extra}/>'
    if kind in ("R", "RF"):
        extra = f" {_FILL}" if kind == "RF" else ""
        x, y, w, h, r = part[1:6]
        return (f'<rect x="{_n(x)}" y="{_n(y)}" width="{_n(w)}" height="{_n(h)}" '
                f'rx="{_n(r)}"{extra}/>')
    if kind == "A":
        return f'<path d="{_arc(*part[1:7])}"/>'
    if kind == "G":
        return f'<path d="{_gear(*part[1:6])}"/>'
    if kind == "V":
        return f'<path d="{_chevron(part[1])}"/>'
    raise ValueError(f"认不得的笔画：{kind}")


def render() -> str:
    icons = _literal("_ICONS")
    aliases = _literal("_ALIASES")
    body = {name: "".join(part_svg(p) for p in parts) for name, parts in sorted(icons.items())}
    return "\n".join([
        f"// {HEADER}",
        "",
        f"export const STROKE = {STROKE};",
        "",
        f"export const ICONS: Record<string, string> = {json.dumps(body, ensure_ascii=False, indent=2)};",
        "",
        f"export const ALIASES: Record<string, string> = {json.dumps(dict(sorted(aliases.items())), indent=2)};",
        "",
    ])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="只比对，不写")
    args = ap.parse_args(argv)
    text = render()
    old = OUT.read_text(encoding="utf-8") if OUT.is_file() else None
    if old == text:
        return 0
    if args.check:
        print(f"{OUT.relative_to(ROOT)} 与 line_icons.py 对不上")
        return 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_bytes(text.encode("utf-8"))
    print(f"写了 {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
