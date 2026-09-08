# -*- coding: utf-8 -*-
"""手画图自动描线：把手绘草图照片抽成 DXF 直线段（best-effort，人在 CAD 里改）。

拍板演变
--------
- 2026-08-28：「手绘线条自动矢量化成 CAD 图做不到，不向用户承诺」→ 只做原图打底 DXF（raster_underlay）。
- 2026-09-08 用户：「当然不用百分百准确」，并选了效果优先路线（引入 opencv-python-headless）。
  产物定位是**参考稿**不是成品：DXF 分层，自动描线一层、原图底图一层，人在 CAD 里对着底图删改、定比例。
  这一条不推翻 8-28 的判断（准确矢量化仍做不到），只是把"不承诺准确"落成"给一个能改的起点"。

流水线（全部阈值在 config/dwg.yaml 的 sketch 段，铁律 4；缺省见 _DEFAULTS）
----------------------------------------------------------------------------
照片 → 灰度 → 高斯去噪 → 自适应二值化（手机照片光照不均，全局阈值会糊）→ 闭运算补断笔
→ 概率霍夫直线直接跑在笔画掩膜上（不走 Canny：Canny 会把一道笔画抽成两条平行边）
→ 合并近共线、相接的段 → 正交吸附（玻璃草图基本横平竖直）→ 丢碎段
→ 写 DXF：图层「自动描线」放 LINE；图层「原图底图」放原照片 IMAGE 参照（同 raster_underlay 的机制）。

三条不猜（铁律 3）
------------------
- **比例不猜**：草图没有比例尺，DXF 里 1 像素 = 1 单位，人在 CAD 里按一段已知尺寸缩放。
- **手写数字不在这里读**：那是视觉模型的事且恒需人工核对，本模块只管线条。
- **圆弧/曲线不做**：第一版只抽直线段，弧线会被拆成折线或漏掉——文案里说清楚。

中文路径（铁律 7）：cv2.imread 读不了中文路径，用 np.fromfile + cv2.imdecode。
零 Qt（铁律 9）。OpenCV 没装时如实说，不崩。
"""

from __future__ import annotations

import math
import shutil
from dataclasses import dataclass
from pathlib import Path

#: 图层名（DXF 里人看到的）
LAYER_LINES = "自动描线"
LAYER_UNDERLAY = "原图底图"

_DEFAULTS: dict = {
    "max_side_px": 2000, "blur_ksize": 5, "adaptive_block": 35, "adaptive_c": 10,
    "close_ksize": 3, "close_iter": 1,
    "hough_threshold": 40, "hough_min_len_px": 40, "hough_max_gap_px": 10,
    "merge_angle_deg": 6.0, "merge_dist_px": 10.0, "merge_gap_px": 15.0,
    "ortho_snap_deg": 8.0, "min_len_px": 30.0, "with_underlay": True,
}


def load_params(overrides: dict | None = None) -> dict:
    """缺省 ← config/dwg.yaml 的 sketch 段 ← 调用方 overrides。数值坏了用缺省，不让一格配置拖垮功能。"""
    params = dict(_DEFAULTS)
    try:
        from bll.config import load_dwg_config

        cfg = (load_dwg_config() or {}).get("sketch")
    except Exception:  # noqa: BLE001 - 配置读不了就用缺省
        cfg = None
    for src in ((cfg if isinstance(cfg, dict) else {}), (overrides or {})):
        for k, v in src.items():
            if k not in _DEFAULTS:
                continue
            if isinstance(_DEFAULTS[k], bool):
                params[k] = bool(v)
                continue
            try:
                params[k] = type(_DEFAULTS[k])(v)
            except (TypeError, ValueError):
                pass
    return params


@dataclass
class Segment:
    x1: float
    y1: float
    x2: float
    y2: float

    @property
    def length(self) -> float:
        return math.hypot(self.x2 - self.x1, self.y2 - self.y1)

    @property
    def angle_deg(self) -> float:
        """0~180，方向无关。"""
        a = math.degrees(math.atan2(self.y2 - self.y1, self.x2 - self.x1))
        return a + 180.0 if a < 0 else a


# ---------------------------------------------------------------- 读图与抽线

def _require_cv2():
    try:
        import cv2  # noqa: F401
        import numpy  # noqa: F401
    except ImportError as exc:
        raise RuntimeError("这台机器没装 OpenCV（opencv-python-headless），自动描线用不了；"
                           "可以先用「原图转描图底 DXF」。") from exc


def read_gray(path: str | Path):
    """读成灰度。中文路径走 np.fromfile + imdecode（铁律 7）。读不出返回 None。"""
    _require_cv2()
    import cv2
    import numpy as np

    try:
        data = np.fromfile(str(path), dtype=np.uint8)
    except OSError:
        return None
    if data.size == 0:
        return None
    img = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
    return img


def ink_mask(gray, p: dict):
    """灰度 → 笔画掩膜（笔画=255）。自适应阈值 + 闭运算补断笔。"""
    import cv2

    g = gray
    k = int(p["blur_ksize"])
    if k and k > 1:
        k = k if k % 2 == 1 else k + 1
        g = cv2.GaussianBlur(g, (k, k), 0)
    block = int(p["adaptive_block"])
    block = max(3, block if block % 2 == 1 else block + 1)
    mask = cv2.adaptiveThreshold(g, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                 cv2.THRESH_BINARY_INV, block, float(p["adaptive_c"]))
    ck = int(p["close_ksize"])
    if ck and ck > 1:
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (ck, ck))
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel, iterations=max(1, int(p["close_iter"])))
    return mask


def hough_segments(mask, p: dict) -> list[Segment]:
    import cv2
    import numpy as np

    lines = cv2.HoughLinesP(mask, rho=1, theta=np.pi / 360, threshold=int(p["hough_threshold"]),
                            minLineLength=float(p["hough_min_len_px"]),
                            maxLineGap=float(p["hough_max_gap_px"]))
    if lines is None:
        return []
    # OpenCV 4 返回 (N,1,4)、5.0 起返回 (N,4)（2026-09-08 实测踩到）：统一摊平成 (N,4)
    return [Segment(float(x1), float(y1), float(x2), float(y2))
            for (x1, y1, x2, y2) in lines.reshape(-1, 4)]


# ---------------------------------------------------------------- 合并与吸附（纯几何，零依赖，可单测）

def _angle_diff(a: float, b: float) -> float:
    d = abs(a - b) % 180.0
    return min(d, 180.0 - d)


def _project(seg: Segment, x: float, y: float) -> float:
    """点在 seg 方向上的投影坐标（以 seg 起点为 0，单位像素）。"""
    dx, dy = seg.x2 - seg.x1, seg.y2 - seg.y1
    L = seg.length or 1.0
    return ((x - seg.x1) * dx + (y - seg.y1) * dy) / L


def _perp_dist(seg: Segment, x: float, y: float) -> float:
    dx, dy = seg.x2 - seg.x1, seg.y2 - seg.y1
    L = seg.length or 1.0
    return abs((x - seg.x1) * dy - (y - seg.y1) * dx) / L


def _try_merge(a: Segment, b: Segment, p: dict) -> Segment | None:
    """a、b 近共线且相接/重叠 → 合成一段（取投影极值）；否则 None。"""
    if _angle_diff(a.angle_deg, b.angle_deg) > float(p["merge_angle_deg"]):
        return None
    base = a if a.length >= b.length else b
    other = b if base is a else a
    if max(_perp_dist(base, other.x1, other.y1), _perp_dist(base, other.x2, other.y2)) > float(p["merge_dist_px"]):
        return None
    t = sorted([0.0, base.length, _project(base, other.x1, other.y1), _project(base, other.x2, other.y2)])
    # 投影区间：base 占 [0, L]，other 占 [t_other_min, t_other_max]；间隙超过 merge_gap 就不接
    o_lo, o_hi = sorted([_project(base, other.x1, other.y1), _project(base, other.x2, other.y2)])
    gap = max(0.0, o_lo - base.length, 0.0 - o_hi)
    if gap > float(p["merge_gap_px"]):
        return None
    lo, hi = t[0], t[-1]
    dx, dy = base.x2 - base.x1, base.y2 - base.y1
    L = base.length or 1.0
    ux, uy = dx / L, dy / L
    return Segment(base.x1 + ux * lo, base.y1 + uy * lo, base.x1 + ux * hi, base.y1 + uy * hi)


def merge_segments(segs: list[Segment], p: dict) -> list[Segment]:
    """反复两两合并直到不再变化。O(n²) 一轮，几百条段够快。"""
    cur = list(segs)
    changed = True
    while changed and len(cur) > 1:
        changed = False
        out: list[Segment] = []
        used = [False] * len(cur)
        for i in range(len(cur)):
            if used[i]:
                continue
            acc = cur[i]
            for j in range(i + 1, len(cur)):
                if used[j]:
                    continue
                m = _try_merge(acc, cur[j], p)
                if m is not None:
                    acc = m
                    used[j] = True
                    changed = True
            out.append(acc)
        cur = out
    return cur


def snap_orthogonal(segs: list[Segment], p: dict) -> tuple[list[Segment], int]:
    """与水平/垂直夹角在容差内的段拉直。返回 (段, 吸附了几条)。"""
    tol = float(p["ortho_snap_deg"])
    if tol <= 0:
        return list(segs), 0
    out: list[Segment] = []
    n = 0
    for s in segs:
        a = s.angle_deg
        if _angle_diff(a, 0.0) <= tol:            # 水平
            y = (s.y1 + s.y2) / 2.0
            out.append(Segment(s.x1, y, s.x2, y))
            n += 1
        elif _angle_diff(a, 90.0) <= tol:         # 垂直
            x = (s.x1 + s.x2) / 2.0
            out.append(Segment(x, s.y1, x, s.y2))
            n += 1
        else:
            out.append(s)
    return out, n


def vectorize(gray, p: dict) -> tuple[list[Segment], dict]:
    """灰度图 → 段列表（原图像素坐标，左上为原点、y 向下）+ 统计。"""
    import cv2

    h, w = gray.shape[:2]
    scale = 1.0
    max_side = int(p["max_side_px"])
    work = gray
    if max_side and max(h, w) > max_side:
        scale = max_side / float(max(h, w))
        work = cv2.resize(gray, (max(1, int(w * scale)), max(1, int(h * scale))), interpolation=cv2.INTER_AREA)
    mask = ink_mask(work, p)
    raw = hough_segments(mask, p)
    merged = merge_segments(raw, p)
    snapped, n_snap = snap_orthogonal(merged, p)
    kept = [s for s in snapped if s.length >= float(p["min_len_px"])]
    if scale != 1.0:
        inv = 1.0 / scale
        kept = [Segment(s.x1 * inv, s.y1 * inv, s.x2 * inv, s.y2 * inv) for s in kept]
    stats = {"image_px": (w, h), "worked_px": (work.shape[1], work.shape[0]), "scale": scale,
             "raw_segments": len(raw), "merged_segments": len(merged), "orthogonal": n_snap,
             "segments": len(kept)}
    return kept, stats


# ---------------------------------------------------------------- 写 DXF

def _new_doc(version: str):
    """config/dwg.yaml 的 dxf_version 用的是 ODA 的写法（ACAD2018，给 CAD 通道转 DWG 用），
    ezdxf.new 只认 R2018 / AC1032——直接传会 DXFVersionError（2026-09-08 测试踩到）。
    这里把 ACADxxxx 换成 Rxxxx；ezdxf 仍不认就回落 R2010（raster_underlay 已验证能开）。"""
    import ezdxf
    from ezdxf.lldxf.const import DXFVersionError

    v = str(version or "").strip().upper()
    if v.startswith("ACAD"):
        v = "R" + v[4:]
    try:
        return ezdxf.new(v, setup=True)
    except (DXFVersionError, ValueError):
        return ezdxf.new("R2010", setup=True)


def write_dxf(segs: list[Segment], image_px: tuple[int, int], out_path: str | Path, *,
              image_path: str | Path | None = None, dxf_version: str = "ACAD2018") -> Path:
    """段 → DXF。像素坐标翻成 CAD 坐标（y 向上）；可选把原图铺成底图层。"""
    import ezdxf

    w, h = image_px
    out = Path(str(out_path))
    out.parent.mkdir(parents=True, exist_ok=True)
    doc = _new_doc(dxf_version)
    doc.layers.add(LAYER_LINES, color=1)          # 红：一眼看出是自动稿
    msp = doc.modelspace()
    for s in segs:
        msp.add_line((s.x1, h - s.y1), (s.x2, h - s.y2), dxfattribs={"layer": LAYER_LINES})

    if image_path is not None:
        src = Path(str(image_path))
        if src.is_file():
            doc.layers.add(LAYER_UNDERLAY, color=8)   # 灰：底图
            img_copy = out.with_name(out.stem + src.suffix)
            if img_copy.resolve() != src.resolve():
                shutil.copy2(src, img_copy)
            # 与 raster_underlay 同一机制：DXF 存的是图片引用，图片必须跟 DXF 放一起
            image_def = doc.add_image_def(filename=img_copy.name, size_in_pixel=(w, h))
            msp.add_image(image_def=image_def, insert=(0, 0), size_in_units=(w, h),
                          rotation=0, dxfattribs={"layer": LAYER_UNDERLAY})
    doc.saveas(str(out))
    return out


def sketch_to_dxf(image_path: str | Path, out_path: str | Path, *,
                  params: dict | None = None, dxf_version: str = "ACAD2018"
                  ) -> tuple[str, str, dict]:
    """手画图 → DXF 参考稿。返回 (DXF 路径, 中文说明, 统计)；失败路径为空串、说明是人话。"""
    src = Path(str(image_path))
    if not src.is_file():
        return "", f"找不到原图:{src}", {}
    try:
        gray = read_gray(src)
    except RuntimeError as exc:
        return "", str(exc), {}
    if gray is None:
        return "", f"读不出这张图（不是图片或已损坏）:{src.name}", {}

    p = load_params(params)
    segs, stats = vectorize(gray, p)
    if not segs:
        return "", (f"{src.name} 里没抽出可用的直线段（可能笔画太淡、太细或图太糊）。"
                    "可以调 config/dwg.yaml 的 sketch 阈值再试，或先用「原图转描图底 DXF」人工描。"), stats

    out = write_dxf(segs, stats["image_px"], out_path,
                    image_path=src if p["with_underlay"] else None, dxf_version=dxf_version)
    said = (f"已把 {src.name} 自动描成 {stats['segments']} 条直线段写进 {out.name}"
            f"（图层「{LAYER_LINES}」；其中 {stats['orthogonal']} 条已拉成横平竖直"
            f"{'，另附「' + LAYER_UNDERLAY + '」层' if p['with_underlay'] else ''}）。"
            "这是参考稿：1 像素 = 1 个图形单位、没定比例，请在 CAD 里按一段已知尺寸缩放，"
            "对着底图删改错线；圆弧曲线没有自动抽。")
    return str(out), said, stats
