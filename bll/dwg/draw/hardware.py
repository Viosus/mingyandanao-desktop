"""五金开口的参数族：门夹、地锁、蝴蝶夹、卡槽各由哪几个尺寸定、形状怎么画（2026-12-02，手画图转绘）。

**族在代码里，尺寸在各家的绘图标准里**（`standard["hardware"] = {预设名: {"family": 族, "params": {参数: 毫米}}}`）：
开口的形状是五金件定的，哪家都一样画；用哪个牌子的夹子、切多深多宽是一家厂自己的事，不写进程序。
一张图上某个开口和预设不一样的那几个数写在 `Hardware.over`。

形状都在**局部坐标**里造（`geometry.Frame` 搬到世界里）：
- 角上的（门夹、地锁、角上的方口）：原点是那个角，`p` 沿着开口顺着的那条边、`q` 沿另一条边，都背离角点；
  路径从 `q` 边上的点走到 `p` 边上的点。
- 边上的（蝴蝶夹、方口、弧形口）：`t` 沿边、`d` 朝片内；路径从 `(0, 0)` 走到 `(宽, 0)`。

纯函数、只用标准库。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from bll.dwg.draw.geometry import Seg, arc, line


@dataclass(frozen=True)
class Family:
    key: str
    zh: str
    where: str                 # corner 开在角上 / edge 开在边上
    params: tuple              # ((参数名, 中文名), …)
    cuts: bool = True          # 改不改轮廓（卡槽只是画在片内的一块，不改）


FAMILIES: dict[str, Family] = {
    "door_clamp": Family("door_clamp", "门夹", "corner", (
        ("depth", "切进去多深"), ("flat", "平段长"), ("radius", "过渡弧半径"),
        ("hole_dia", "孔径"), ("hole_side", "孔离侧边"), ("hole_edge", "孔离切口那条边"))),
    "floor_lock": Family("floor_lock", "地锁", "corner", (
        ("w", "宽"), ("h", "高"), ("inner_r", "内角半径"))),
    "butterfly": Family("butterfly", "蝴蝶夹", "edge", (
        ("opening", "开口高"), ("depth", "圆心离边"), ("pitch", "两圆心距"),
        ("lobe_r", "圆头半径"), ("fillet_r", "过渡半径"))),
    "slot": Family("slot", "卡槽", "edge", (("w", "长"), ("depth", "深")), cuts=False),
}

#: 允许是 0 的参数（内角可以不倒圆）
_MAY_BE_ZERO = {"inner_r", "fillet_r"}


def presets_problem(presets) -> str:
    """标准里「五金预设」那一格的问题（人话）；没问题回空串。"""
    if not isinstance(presets, dict):
        return "五金预设要是一张按名字查参数的表"
    if len(presets) > 60:
        return "五金预设最多 60 个"
    for name, row in presets.items():
        if not isinstance(name, str) or not name.strip() or len(name) > 20 or "\n" in name:
            return "五金预设的名字要是一行字，最多 20 个字"
        if not isinstance(row, dict) or row.get("family") not in FAMILIES:
            return f"五金预设「{name}」要选一种：" + "、".join(f.zh for f in FAMILIES.values())
        fam = FAMILIES[row["family"]]
        params = row.get("params")
        if not isinstance(params, dict):
            return f"五金预设「{name}」的尺寸没填"
        why = params_problem(fam, params)
        if why:
            return f"五金预设「{name}」：{why}"
    return ""


def params_problem(fam: Family, params: dict) -> str:
    """一组尺寸的问题（人话）；没问题回空串。"""
    for key, zh in fam.params:
        v = params.get(key)
        if not isinstance(v, (int, float)) or isinstance(v, bool) or v != v:
            return f"{zh}没填"
        if v < 0 or (v == 0 and key not in _MAY_BE_ZERO) or v > 5000:
            return f"{zh}要是大于 0 的数"
    p = {k: float(params[k]) for k, _zh in fam.params}
    if fam.key == "door_clamp" and p["depth"] > p["radius"]:
        return "切进去的深度不能比过渡弧半径还大"
    if fam.key == "floor_lock" and p["inner_r"] > min(p["w"], p["h"]):
        return "内角半径不能比宽、高还大"
    if fam.key == "butterfly":
        r, big = p["fillet_r"], p["lobe_r"]
        if abs(p["opening"] / 2 - p["pitch"] / 2 + r) >= big + r or p["pitch"] / 2 <= math.sqrt((big + r) ** 2 - r * r):
            return "这几个尺寸拼不成蝴蝶夹的形状"
        if p["depth"] <= math.sqrt(max((big + r) ** 2 - (p["opening"] / 2 - p["pitch"] / 2 + r) ** 2, 0.0)):
            return "圆心离边太近，拼不成蝴蝶夹的形状"
    return ""


def merged_params(row: dict, over: dict | None) -> dict:
    """预设的尺寸 ← 这一张图自己改的那几个（`over` 的值是数或 None）。"""
    out = {k: float(v) for k, v in (row.get("params") or {}).items() if isinstance(v, (int, float))}
    for k, v in (over or {}).items():
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out[k] = float(v)
    return out


# ---------------------------------------------------------------- 角上的

def clamp_total(p: dict) -> float:
    """门夹沿边一共占多长（平段 + 过渡弧在边上的投影）。"""
    r, depth = p["radius"], p["depth"]
    return p["flat"] + math.sqrt(max(r * r - (r - depth) ** 2, 0.0))


def corner_notch_path(w: float, d: float, inner_r: float = 0.0) -> list[Seg]:
    """角上的方口（地锁也是它）：沿 `p` 宽 `w`、沿 `q` 深 `d`，阴角倒 `inner_r`。从 (0, d) 走到 (w, 0)。"""
    r = max(0.0, min(inner_r, w, d))
    if r <= 1e-9:
        return [line((0.0, d), (w, d)), line((w, d), (w, 0.0))]
    return [line((0.0, d), (w - r, d)), arc((w - r, d), (w, d - r), (w - r, d - r), ccw=False),
            line((w, d - r), (w, 0.0))]


def corner_path(family: str, p: dict) -> tuple[list[Seg], float, float]:
    """角上的开口：局部路径（从 `q` 边上的点到 `p` 边上的点）、沿 `p` 占多长、沿 `q` 占多长。"""
    if family == "door_clamp":
        total = clamp_total(p)
        path = [line((0.0, p["depth"]), (p["flat"], p["depth"])),
                arc((p["flat"], p["depth"]), (total, 0.0), (p["flat"], p["depth"] - p["radius"]), ccw=False)]
        if p["flat"] <= 1e-9:
            path = path[1:]
        return path, total, p["depth"]
    if family == "floor_lock":
        return corner_notch_path(p["w"], p["h"], p.get("inner_r", 0.0)), p["w"], p["h"]
    raise ValueError(family)


def corner_holes(family: str, p: dict) -> list[tuple[float, float, float]]:
    """角上的五金自带的孔：[(沿 p, 沿 q, 直径)]。"""
    if family == "door_clamp":
        return [(p["hole_side"], p["hole_edge"], p["hole_dia"])]
    return []


# ---------------------------------------------------------------- 边上的

def edge_notch_path(w: float, d: float, inner_r: float = 0.0) -> list[Seg]:
    """边上的方口：宽 `w`、深 `d`，两个阴角倒 `inner_r`。从 (0, 0) 走到 (w, 0)。"""
    r = max(0.0, min(inner_r, w / 2.0, d))
    if r <= 1e-9:
        return [line((0.0, 0.0), (0.0, d)), line((0.0, d), (w, d)), line((w, d), (w, 0.0))]
    return [line((0.0, 0.0), (0.0, d - r)), arc((0.0, d - r), (r, d), (r, d - r), ccw=False),
            line((r, d), (w - r, d)), arc((w - r, d), (w, d - r), (w - r, d - r), ccw=False),
            line((w, d - r), (w, 0.0))]


def arc_notch_radius(w: float, d: float) -> float:
    """弧形口：弦长 `w`、深 `d` 的那段弧的半径。"""
    return (w * w / 4.0 + d * d) / (2.0 * d)


def arc_notch_path(w: float, d: float) -> list[Seg]:
    """边上的弧形口（弦长 `w`、深 `d`）。从 (0, 0) 走到 (w, 0)。"""
    r = arc_notch_radius(w, d)
    return [arc((0.0, 0.0), (w, 0.0), (w / 2.0, d - r), ccw=False)]


def butterfly_path(p: dict) -> list[Seg]:
    """蝴蝶夹：两条平行的切线进去、各接一个圆头，两个圆头之间一段直的颈。从 (0, 0) 走到 (开口高, 0)。"""
    h, depth, pitch, big, r = p["opening"], p["depth"], p["pitch"], p["lobe_r"], p["fillet_r"]
    lobe = (h / 2.0 - pitch / 2.0, depth)                     # 靠起点那一头的圆心
    dx = lobe[0] + r                                          # 口边那个过渡圆心在 t = -r
    x1 = depth - math.sqrt((big + r) ** 2 - dx * dx)          # 切线走到多深开始拐
    t2 = lobe[0] + math.sqrt((big + r) ** 2 - r * r)          # 颈从哪儿开始

    def toward(c, q, rad):
        n = math.hypot(q[0] - c[0], q[1] - c[1])
        return (c[0] + (q[0] - c[0]) * rad / n, c[1] + (q[1] - c[1]) * rad / n)

    c1, c2 = (-r, x1), (t2, depth + r)
    half: list[Seg] = [line((0.0, 0.0), (0.0, x1))]
    if r > 1e-9:
        t1p, t2p = toward(c1, lobe, r), toward(lobe, c2, big)
        half += [arc((0.0, x1), t1p, c1, ccw=True), arc(t1p, t2p, lobe, ccw=False),
                 arc(t2p, (t2, depth), c2, ccw=True)]
    else:
        half += [arc((0.0, x1), (t2, depth), lobe, ccw=False)]
    mirror = [Seg((h - s.b[0], s.b[1]), (h - s.a[0], s.a[1]),
                  (h - s.center[0], s.center[1]) if s.center is not None else None, s.ccw)
              for s in reversed(half)]
    return half + [line((t2, depth), (h - t2, depth))] + mirror


def edge_path(family: str, p: dict) -> tuple[list[Seg], float]:
    """边上的五金：局部路径（从 (0,0) 到 (宽,0)）、沿边占多长。卡槽不改轮廓，路径是空的。"""
    if family == "butterfly":
        return butterfly_path(p), p["opening"]
    if family == "slot":
        return [], p["w"]
    raise ValueError(family)
