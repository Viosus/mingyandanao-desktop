"""扫描页照原样转 Excel：程序找线、找字的位置，视觉模型只认字（2026-10-13 用户：「现在的照原样排版搞错了，
只是把pdf的表格变成了图片粘贴到了excel上而已，其实是需要视觉模型参与，然后扒出上面的所有文字和排版格式的。」）。

为什么要有这一份
----------------
`pdf_excel` 第一版对扫描页（整页是一张图、没有文字层）只会整页贴图——用户放进去的正是一份 25 页的扫描件，
出来一份 50 MB、一个字都改不了的 Excel。扫描页上没有字可搬，只能「看」。

分工（铁律 1：能算的程序算，模型只做程序做不了的「认字」），每一条都是 2026-10-13 拿那份 25 页真扫描件逼出来的
----------------------------------------------------------------------------------------------------
1. **摆正**（模型，一页一次、四张 640px 小图）：同一页转四个方向，问哪一张是正的。**别改成「问要转多少度」**——
   qwen3.8-flash 对一页躺着的单据答「顺时针 90」，照做是倒的（应是 270）；四选一 5 页 × 2 遍全对、1～4 秒。
   问两次都没问成就整页贴图：方向不知道就硬认，躺着的字切出来是一堆碎块。
2. **扶正**（程序）：长横线倾角的中位数，转回来（那份扫描件歪 1.3～1.6 度；不扶，一条长线头尾差十几像素）。
3. **找线**（程序，OpenCV）：细长结构元素做开运算，横线、竖线各一张掩膜，连通块就是一条线。**只留跟格子连着的**：
   logo 的长横笔画、签名的长竖笔画也会被当成线（「信义玻璃」logo 抓出过四条横线）——不碰反方向的线又不够长的丢掉，
   从字里抠掉的也只有留下的那几条（`grid_mask`），签名、logo 不会被抠碎。
4. **找字的位置**（程序）：按格子线把页切成格子（没有线隔开的相邻小格并成一格——合并单元格），格子里按墨迹
   **递归横竖切**（`units`）：先按行投影分行、行里按列投影分块，块里再切一次——一行字 / 一格字的外接框是精确的。
   上下挨着切不开的一段话按行缝再切（`split_paragraphs`）；浅得跟纸差不多的（灰底里的网点）不算墨迹（`LOW_CONTRAST`）。
   **别退回「让模型交坐标」**：第一版就是那样，模型给的框是粗格子（行距按 15/1000 估，实际 15.9），28 行的密表排到
   最后一行整整偏出一行，「宽」「高」两列的数落进同一列，一格里两行字被并成一行交错（「NMOF:G 1D1W1GB…」）。
5. **认字**（模型）：把一行行字裁下来，左边标红色编号排成一张清单图（`_sheet`，一张 `scan_batch` 行），模型逐行
   照抄、交回 {编号: 字}。同一页逐行认比整页认准（「安徽三麒建设有限公司-卢旺达新机场」整页认成「三颖」「庐」，
   逐行认对），30 行一批约 6 秒。缺了编号的那几行拆小再问一次，还缺就照原样贴成图片；认出来的字跟那一块的形状
   对不上的（`fits_box`：图纸上的圆弧认成「0」）也照原样贴图。
6. **字号、颜色**（程序）：字号按这一行在原件上占的宽（宋体：中文一个字宽、西文半个）与墨迹高度取小的那个
   ——只按高估，「GL01a:8HS+20A+8HS+1.52PVB+8HS」装不进原来那一格、数字成了「#####」；颜色按墨迹颜色取。
   **粗体按墨色判**（`bold_marks`：这一行最黑那三成墨迹 ÷ 周围纸色，不到这一页中位数的一半）——按笔画粗细判、
   交给模型判、只看灰度都试过，都随机几行变粗（理由在那个函数里）。
7. **剩下的墨迹贴成图片**（程序）：印章、签名、logo（比一行字高出三倍的块不送模型认）、竖着写的字（又窄又高）、
   模型写「#」的、紧挨着这些块的 logo 字（`graphic_blocks`）、没认出来的——按原位置裁成小图贴回去（盖住半页以上的不贴）。
   字没认出来不会凭空消失，人看得见缺了哪儿。
8. **格子底色**（程序）：格子里纸的颜色比这一页的纸色深出一截的当底色。
9. 交给 `pdf_excel.layout` 原样排：每一行字是一个现成的段（`PageGrab.lines`），**不再按字重新连段**。

做不到的，说在明处
------------------
- 字是视觉模型认的，**恒要人核**（8-27 视觉实测口径不放宽）：结果那句话与工作簿最后一张「说明」都写着；
  扫描件上没有文字层可对，核不了「这个数是不是原件上那个数」（实测仍会把 XYTJ 认成 XTTJ 这类小字）。
- 字体只写宋体（扫描件看不出字体）；字号是按原件上的宽与高估的。
- 模型没配、演示模式、这一页没认成：照旧整页贴图，原因写进结果。

零 Qt；模型调用只走 `bll.ai.llm_client`（llm.yaml 的 vision 段）；pdfium 每一句在锁里。参数在 `config/formats.yaml`
的 `pdf_excel` 段（`scan_vision` / `scan_max_edge` / `scan_workers` / `scan_batch`），缺省只在 `pdf_excel.DEFAULTS` 一份。
测试 `tests/test_pdf_excel_scan.py`（模型打桩）。
"""

from __future__ import annotations

import io
import re
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from bll.formats.pdf_excel import DEFAULTS, PageGrab, _Char, _Fill, _hex_color, _Pic, _Rule

#: 四个方向（顺时针度数）。下标 + 1 就是问模型时那张小图的编号
TURNS = (0, 90, 180, 270)
#: 判方向用的小图多大（最长边像素）
ORIENT_EDGE = 640
#: 扫描页那几格的缺省：取自 `pdf_excel.DEFAULTS`（只此一份，与 `config/formats.example.yaml` 同值，用例钉着）
SCAN_DEFAULTS: dict = {k: DEFAULTS[k] for k in ("scan_vision", "scan_max_edge", "scan_workers", "scan_batch")}
#: 扶正：超过这个角度不扶（多半不是歪，是认错了线）
MAX_SKEW_DEG = 5.0
#: 清单图上每一行字的高（像素）、最宽多少、左边编号那一栏多宽
SHEET_LINE_H = 36
SHEET_MAX_W = 2200
SHEET_GUTTER = 64
#: 比一行字高出这么多倍的块当图（印章、签名、logo），不送模型认
GRAPHIC_HEIGHT_RATIO = 3.0
#: 粗体：这一行的墨色（最黑那三成墨迹的灰度 ÷ 它周围纸的灰度）不到这一页各行中位数的这么多就算粗体。
#: 中位数本来就低于 `BOLD_MIN_MEDIAN`（黑白二值扫描，墨迹全是纯黑）时分不出粗细，一行都不判粗
BOLD_DARK_RATIO = 0.5
BOLD_MIN_MEDIAN = 0.08
#: 紧挨在图形块上下、横向大半跟它重叠、又比一行字高出这么多倍的块也当图（logo 里的艺术字、logo 下面那行字号，
#: 2026-10-13 实见：「信义玻璃」「三麒装饰」被拆出来当字认了）
GRAPHIC_NEIGHBOR_RATIO = 1.1
#: 又窄又高（高过一行字这么多倍、又比自己宽这么多倍）的块是竖着写的字（图纸上的尺寸「L1」）或图形，照原样贴图，
#: 不送模型——竖着的字切下来交给模型，它认成「1 i L」（2026-10-13 那份扫描件上的加工图实见）
VERTICAL_RATIO = 1.5
#: 一行里两块墨迹空出不到这么多个字高就并成一块（再宽就分开：图纸页上图形与旁边的说明别并成一块，见 `_cut`）
GAP_CHARS = 2.5
#: 比一行字高这么多倍、又够宽的块先试着按行缝切开（一段话的几行字上下挨着，切不开就整段当图贴了，同上实见）
PARAGRAPH_RATIO = 1.8
#: 模型认出来的字配不配得上那一块的形状（`fits_box`）：按字宽算出来的字号是按墨迹高算出来的几倍，出了这个范围就当图贴
FIT_RANGE = (0.3, 2.5)
#: 墨迹最黑那三成的灰度比周围纸色还浅过这个比（`core_dark` 大于它）的，是纸上的花纹（灰底里的网点、扫描的脏点），
#: 不当字认、也不贴图——贴回去就是灰底上一块块颜色不一样的补丁（同上实见）
LOW_CONTRAST = 0.7
_STOPPED = "已停下"
#: 问模型一时没成（连不上、超时、限流）：隔这么几秒再问一次。一页要问十几次，一次限流就丢掉几十行不值
RETRY_WAIT_S = 3.0
_ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")

_ORIENT_PROMPT = """下面按顺序给了同一页扫描单据的 4 张图，编号 1、2、3、4，是同一张图转了不同的角度。
哪一张上面的字是正的（中文从左往右横着读、字头朝上，不是躺着也不是倒着）？
只输出一个 JSON：{"upright": 1}"""

_SHEET_PROMPT = """图里从上到下排着 {n} 行，每行左边的红色数字是编号，右边是从一张扫描单据上裁下来的一小块（多半是一行字）。
请逐行照抄右边那一块上的字，不要抄红色编号。

只输出一个 JSON：{{"t": {{"1": "第1行的字", "2": "第2行的字", ...}}}}，编号一个都不能少。
规则：
1. 逐字照抄：数字、字母、标点、括号、空格一个字符都不改；看不清的照你看到的样子抄，不猜、不补、不编。
2. 那一块是红色印章、手写签名、图案、logo，或者图纸上的线条、圆弧、箭头（不是字），写 "#"。
3. 那一块上没有字，写 ""。"""


# ---------------------------------------------------------------- 参数与可用性

def scan_params(params: dict) -> dict:
    """`pdf_excel.load_params()` 给的那一份里扫描页这几格（没给的照缺省）。"""
    out = dict(SCAN_DEFAULTS)
    for key in SCAN_DEFAULTS:
        if key in params:
            out[key] = params[key]
    return out


def vision_unready() -> str:
    """视觉模型能不能用：能用回空串；不能用回原因（一句人话，不指路——铁律 12）。"""
    try:
        from bll.ai.llm_client import load_llm_config

        cfg = load_llm_config()
    except Exception:                       # noqa: BLE001
        return "读不出模型配置。"
    if cfg.get("mock"):
        return "现在是演示模式，不调视觉模型。"
    seg = cfg.get("vision") or {}
    if not str(seg.get("base_url") or "").strip() or not str(seg.get("model") or "").strip():
        return "视觉模型没有配置。"
    key = str(seg.get("api_key") or "")
    if not key or key.startswith("TODO"):
        return "视觉模型没有配密钥。"
    return ""


def vision_model_name() -> str:
    try:
        from bll.ai.llm_client import load_llm_config

        return str((load_llm_config().get("vision") or {}).get("model") or "")
    except Exception:                       # noqa: BLE001
        return ""


# ---------------------------------------------------------------- 渲图、转向、扶正

def _render(path: Path, index: int, max_edge: int, native: float = 0.0):
    """渲一页（照人看到的方向：pdfium 渲染本来就照页上写着的 /Rotate 转，**别再自己转一遍**——
    2026-10-13 实测写着 /Rotate 90 的页渲出来已经是横的，再传 rotation 就转了两遍）→ (RGB 数组, 每 pt 几像素)。

    `native` 是扫描件那张图本身的清晰度（每 pt 几像素，`pdf_excel` 读页的时候量好的 `PageGrab.scan_ppt`）：
    照它渲，不放大也不糊；最长边不超过 `max_edge`，太糊的（每 pt 不到 1.5 像素）放大到 1.5。"""
    import numpy as np
    import pypdfium2 as pdfium

    from bll import pdfium_guard

    page = doc = None
    try:
        with pdfium_guard.held():
            doc = pdfium.PdfDocument(str(path))
            page = doc[index]
            w, h = page.get_size()
        cap = float(max_edge) / max(float(w), float(h), 1.0)
        scale = min(native, cap) if native > 0 else cap
        scale = max(scale, min(cap, 1.5))
        pil = pdfium_guard.render_pil(page, scale=scale)   # 分步渲染，自己按段拿锁
    finally:
        with pdfium_guard.held():
            pdfium_guard.close_quietly(page, doc)
    return np.array(pil.convert("RGB")), scale


def _turned(rgb, turn: int):
    import cv2

    if turn == 90:
        return cv2.rotate(rgb, cv2.ROTATE_90_CLOCKWISE)
    if turn == 180:
        return cv2.rotate(rgb, cv2.ROTATE_180)
    if turn == 270:
        return cv2.rotate(rgb, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return rgb


def _encode(pil, fmt: str = "PNG", quality: int = 90) -> bytes:
    buf = io.BytesIO()
    if fmt == "JPEG":
        pil.save(buf, format="JPEG", quality=quality)
    else:
        pil.save(buf, format="PNG")
    return buf.getvalue()


def _binary(rgb):
    import cv2

    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    return cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 31, 15)


def _line_masks(bw):
    import cv2

    h, w = bw.shape[:2]
    hk = cv2.getStructuringElement(cv2.MORPH_RECT, (max(20, w // 35), 1))
    vk = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(20, h // 35)))
    return cv2.morphologyEx(bw, cv2.MORPH_OPEN, hk), cv2.morphologyEx(bw, cv2.MORPH_OPEN, vk)


def _skew(hmask) -> float:
    """长横线的倾角（度，中位数）；找不到长线回 0。"""
    import cv2
    import numpy as np

    w = hmask.shape[1]
    found = cv2.HoughLinesP(hmask, 1, np.pi / 1800, threshold=100, minLineLength=max(40, w // 6), maxLineGap=10)
    if found is None:
        return 0.0
    angles = [float(np.degrees(np.arctan2(y2 - y1, x2 - x1))) for x1, y1, x2, y2 in found.reshape(-1, 4)]
    angles = [a for a in angles if abs(a) <= MAX_SKEW_DEG]
    return float(np.median(angles)) if angles else 0.0


def _deskewed(rgb, angle: float):
    import cv2

    h, w = rgb.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(rgb, m, (w, h), flags=cv2.INTER_LINEAR, borderValue=(255, 255, 255))


# ---------------------------------------------------------------- 线

def segments_px(hmask, vmask) -> list:
    """横 / 竖掩膜 → [(横?, 位置, 起, 止, 粗)]（像素）。"""
    import cv2

    h, w = hmask.shape[:2]
    out = []
    for horiz, m in ((True, hmask), (False, vmask)):
        n, _lab, stats, _ = cv2.connectedComponentsWithStats(m, 8)
        for k in range(1, n):
            x, y, ww, hh, _area = (int(v) for v in stats[k])
            if horiz and ww >= w // 35:
                out.append((True, y + hh / 2.0, float(x), float(x + ww), float(hh)))
            elif not horiz and hh >= h // 35:
                out.append((False, x + ww / 2.0, float(y), float(y + hh), float(ww)))
    return out


#: 几条互相碰着的线连成的一片，外接框宽过页宽、或高过页高这么多，才算一张表（不然是大字里的笔画）
GRID_MIN_SPAN = 0.15


def grid_only(segs: list, w: int, h: int) -> list:
    """只留格子线。互相碰着的线连成一片，这一片留下的条件：里面有一条够长的（横线过页宽两成、竖线过页高两成），
    或者不止一条线、外接框够大（`GRID_MIN_SPAN`）。

    **别退回「碰得到一条反方向的线就留」**：大字标题里「T」的一横一竖互相碰着，也被当成了格子线，
    表格平白多出一列一行（2026-10-13 合成样张实测）。"""
    n = len(segs)
    parent = list(range(n))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    slack = 6.0
    for i in range(n):
        hi, pi, ai, bi, _ti = segs[i]
        for j in range(i + 1, n):
            hj, pj, aj, bj, _tj = segs[j]
            if hi != hj and aj - slack <= pi <= bj + slack and ai - slack <= pj <= bi + slack:
                parent[find(j)] = find(i)
    groups: dict = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)
    keep: list = []
    for members in groups.values():
        xs: list = []
        ys: list = []
        long = False
        for i in members:
            horiz, pos, a, b, _th = segs[i]
            long = long or (b - a) >= (0.2 * w if horiz else 0.2 * h)
            if horiz:
                xs += [a, b]
                ys.append(pos)
            else:
                ys += [a, b]
                xs.append(pos)
        big = len(members) >= 2 and ((max(xs) - min(xs)) >= GRID_MIN_SPAN * w
                                     or (max(ys) - min(ys)) >= GRID_MIN_SPAN * h)
        if long or big:
            keep.extend(members)
    return [segs[i] for i in sorted(keep)]


def grid_mask(hmask, vmask, segs: list):
    """`grid_only` 留下的那几条线的像素（从字里抠掉的只有它们）。

    **别改回把横竖掩膜整张抠掉**：签名、logo 里又长又直的那几笔也在掩膜里，抠掉了它们碎成几块
    （2026-10-13 合成签名实测：一笔签名贴成了两张图）。"""
    import cv2
    import numpy as np

    keep = np.zeros_like(hmask)
    for horiz, pos, a, b, th in segs:
        half = th / 2.0 + 2.0
        lo, hi = int(pos - half), int(pos + half) + 1
        if horiz:
            keep[max(0, lo):hi, max(0, int(a) - 1):int(b) + 2] = 255
        else:
            keep[max(0, int(a) - 1):int(b) + 2, max(0, lo):hi] = 255
    return cv2.bitwise_and(cv2.bitwise_or(hmask, vmask), keep)


def _rules_pt(segs: list, px_per_pt: float) -> list:
    """像素线段 → `_Rule`（pt）。线粗按这一页的中位粗细分三档（扫描件的线被二值化撑粗了，绝对值不可信）。"""
    if not segs:
        return []
    thick = sorted(s[4] for s in segs)
    base = max(1.0, thick[len(thick) // 2])
    out = []
    for horiz, pos, a, b, th in segs:
        ratio = th / base
        width = 2.75 if ratio >= 2.6 else (1.75 if ratio >= 1.8 else 0.75)
        out.append(_Rule(horiz=horiz, pos=pos / px_per_pt, a=a / px_per_pt, b=b / px_per_pt,
                         width=width, color=""))
    return out


# ---------------------------------------------------------------- 字的位置

def _cluster(values: list, tol: float) -> list:
    out: list = []
    for v in sorted(values):
        if out and v - out[-1][-1] <= tol:
            out[-1].append(v)
        else:
            out.append([v])
    return [sum(g) / len(g) for g in out]


def _covered_by(segs: list, horiz: bool, pos: float, lo: float, hi: float) -> bool:
    """`pos` 这个位置上有没有一条线盖过 [lo, hi] 的六成。"""
    need = 0.6 * (hi - lo)
    return any(s[0] == horiz and abs(s[1] - pos) <= 6 and min(s[3], hi) - max(s[2], lo) >= need for s in segs)


def regions(segs: list, w: int, h: int):
    """按格子线把页切成格子 → (每个像素属于第几格的标号图, 每格的外接框列表)。

    相邻两个小格之间没有线（合并单元格、表格外面的空白）就并成一格，并完的格可以不是方的——
    所以交的是标号图，不只是框。"""
    import numpy as np

    xs = [0.0] + [x for x in _cluster([s[1] for s in segs if not s[0]], 6) if 4 < x < w - 4] + [float(w)]
    ys = [0.0] + [y for y in _cluster([s[1] for s in segs if s[0]], 6) if 4 < y < h - 4] + [float(h)]
    nr, nc = len(ys) - 1, len(xs) - 1
    parent = list(range(nr * nc))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for r in range(nr):
        for c in range(nc):
            here = r * nc + c
            if c + 1 < nc and not _covered_by(segs, False, xs[c + 1], ys[r], ys[r + 1]):
                parent[find(here + 1)] = find(here)
            if r + 1 < nr and not _covered_by(segs, True, ys[r + 1], xs[c], xs[c + 1]):
                parent[find(here + nc)] = find(here)
    label = np.zeros((h, w), np.int32)
    ids: dict = {}
    boxes: list = []
    for r in range(nr):
        for c in range(nc):
            root = find(r * nc + c)
            gid = ids.get(root)
            if gid is None:
                gid = ids[root] = len(ids) + 1
                boxes.append([w, h, 0, 0])
            ya, yb, xa, xb = int(ys[r]), int(ys[r + 1]), int(xs[c]), int(xs[c + 1])
            label[ya:yb, xa:xb] = gid
            box = boxes[gid - 1]
            box[0], box[1] = min(box[0], xa), min(box[1], ya)
            box[2], box[3] = max(box[2], xb), max(box[3], yb)
    return label, boxes


def _runs(flags) -> list:
    """一串真假 → 连续为真的几段 [(起, 止)]（止是开区间）。"""
    out = []
    start = None
    for i, v in enumerate(flags):
        if v and start is None:
            start = i
        elif not v and start is not None:
            out.append((start, i))
            start = None
    if start is not None:
        out.append((start, len(flags)))
    return out


def _merge_runs(runs: list, gap: int) -> list:
    out: list = []
    for a, b in runs:
        if out and a - out[-1][1] <= gap:
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return out


def _cut(ink, ox: int, oy: int, depth: int, out: list, gap_cap: float = 0.0) -> None:
    """一块墨迹递归横竖切：按行投影分行（笔画缝两像素以内的并回去），行里按列投影分块（空出不到一个行高的并在一起），
    块里再切一次——logo 与它旁边那几行字落在同一个行带里时，第二刀才把那几行分开。

    「一个行高」取这个行带的高，但不超过 `gap_cap`（这一页字高的几倍，`char_height`）：图纸页上一大片图形把行带撑到
    几百像素高，按行带高并，旁边二百像素外的一段说明就跟图并成了一块、整块贴成了图（2026-10-13 那份加工图实见）。"""
    import numpy as np

    rows = _merge_runs(_runs(ink.any(axis=1)), 2)
    for a, b in rows:
        if b - a < 3:
            continue
        band = ink[a:b]
        gap = b - a if gap_cap <= 0 else min(b - a, gap_cap)
        cols = _merge_runs(_runs(band.any(axis=0)), max(4, int(gap)))
        for c0, c1 in cols:
            piece = band[:, c0:c1]
            if int(np.count_nonzero(piece)) < 12:
                continue
            inner = _merge_runs(_runs(piece.any(axis=1)), 2)
            if len(inner) > 1 and depth < 3:
                _cut(piece, ox + c0, oy + a, depth + 1, out, gap_cap)
                continue
            ys = np.where(piece.any(axis=1))[0]
            out.append((ox + c0, oy + a + int(ys[0]), ox + c1, oy + a + int(ys[-1]) + 1))


def char_height(text_mask) -> float:
    """这一页的字大概多高：墨迹连通块（一个个字、字的偏旁笔画）高度的中位数，三像素以下的脏点不算；没有墨迹回 0。"""
    import cv2
    import numpy as np

    n, _lab, stats, _ = cv2.connectedComponentsWithStats((text_mask > 0).astype(np.uint8), 8)
    heights = [int(stats[k][3]) for k in range(1, n) if stats[k][3] >= 4 and stats[k][2] >= 2]
    return float(np.median(heights)) if heights else 0.0


def split_paragraphs(text_mask, found: list, line_h: float) -> list:
    """比一行字高出 `PARAGRAPH_RATIO` 倍、又够宽（过两个行高）的块，按行缝切开：一段话的几行字上下挨着
    （上一行的下伸笔画碰着下一行），按墨迹空行切不开。行缝 = 横向墨迹不到这一块常见一行的一成二的那几行。
    切出来每一行都不高过 1.6 个行高才算切对了，不然照原样（签名、logo 切不出整齐的行）。"""
    out: list = []
    for box in found:
        x0, y0, x1, y1 = box
        if (y1 - y0) > PARAGRAPH_RATIO * line_h and (x1 - x0) >= 2 * line_h:
            pieces = _valley_split(text_mask, box, line_h)
            if pieces:
                out.extend(pieces)
                continue
        out.append(box)
    return out


def _valley_split(text_mask, box: tuple, line_h: float) -> list:
    import numpy as np

    x0, y0, x1, y1 = (int(v) for v in box)
    sub = text_mask[y0:y1, x0:x1] > 0
    prof = sub.sum(axis=1).astype(float)
    if prof.size < 3 or not (prof > 0).any():
        return []
    busy = float(np.percentile(prof[prof > 0], 75))
    cuts = [(a + b) // 2 for a, b in _runs(prof <= 0.12 * busy) if a > 0 and b < prof.size]
    if not cuts:
        return []
    spans = []
    for a, b in zip([0] + cuts, cuts + [prof.size]):
        rows = np.where(sub[a:b].any(axis=1))[0]
        if rows.size:
            spans.append((a + int(rows[0]), a + int(rows[-1]) + 1))
    if len(spans) < 2 or any(b - a > 1.6 * line_h for a, b in spans):
        return []
    out: list = []
    for a, b in spans:
        _cut(sub[a:b], x0, y0 + a, 0, out)
    return out


def units(text_mask, label, boxes, gap_cap: float = 0.0) -> list:
    """每一格里的一行行字 → [(x0, y0, x1, y1)]（像素，精确到墨迹）。`gap_cap` 见 `_cut`（0 = 不封顶）。"""
    out: list = []
    for gid, (xa, ya, xb, yb) in enumerate(boxes, start=1):
        if xb - xa < 2 or yb - ya < 2:
            continue
        sub = (text_mask[ya:yb, xa:xb] > 0) & (label[ya:yb, xa:xb] == gid)
        if sub.any():
            _cut(sub, xa, ya, 0, out, gap_cap)
    return out


# ---------------------------------------------------------------- 模型

def _pause(seconds: float, should_stop) -> bool:
    """等一会儿；等的时候按了停止回 False。"""
    import time

    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if should_stop is not None and should_stop():
            return False
        time.sleep(0.05)
    return True


def _ask(prompt: str, images: list[bytes], max_edge: int, should_stop) -> tuple[dict | None, str]:
    """问一次视觉模型（流式，非流式会被 120 秒盖死——CLAUDE.md 看图调用那条）。回 (JSON, 没成的原因)。
    一时没成的（`LlmError.retryable`）隔 `RETRY_WAIT_S` 秒再问一次；这份东西本身过不去的不再问。"""
    from bll.ai.llm_client import LlmError, attach_images, bytes_image_data_uri, chat, extract_json_object

    try:
        uris = [bytes_image_data_uri(b, max_edge=max_edge, quality=92) for b in images]
    except LlmError as exc:
        return None, str(exc)
    for attempt in range(2):
        try:
            result = chat(attach_images([{"role": "user", "content": prompt}], uris),
                          use_vision=True, json_mode=True, temperature=0.0, stream_cb=lambda _p: None,
                          thinking=False, should_stop=should_stop)
            break
        except LlmError as exc:
            if attempt or not exc.retryable:
                return None, str(exc)
            if not _pause(RETRY_WAIT_S, should_stop):
                return None, _STOPPED
    if result.stopped:
        return None, _STOPPED
    if result.truncated:
        return None, result.truncated_note
    obj = extract_json_object(result.content)
    if not isinstance(obj, dict):
        listed = _json_list(result.content)        # 交成一串（2026-10-13 真跑实见）：按顺序认，行数对得上才用
        if listed is None:
            print(f"[pdf_excel_scan] 模型没按格式回答: {result.content[:200]!r}", file=sys.stderr, flush=True)
            return None, "模型这次没有按格式回答。"
        obj = {"t": listed}
    return obj, ""


def _json_list(text: str) -> list | None:
    import json

    cleaned = text.replace("```json", "").replace("```", "").strip()
    try:
        got = json.loads(cleaned)
    except ValueError:
        return None
    return got if isinstance(got, list) else None


def ask_turn(rgb, should_stop=None) -> tuple[int | None, str]:
    """四个方向各一张小图，问哪一张是正的。回 (顺时针转几度, 没成的原因)。"""
    from PIL import Image

    images = []
    for t in TURNS:
        pil = Image.fromarray(_turned(rgb, t))
        pil.thumbnail((ORIENT_EDGE, ORIENT_EDGE))
        images.append(_encode(pil.convert("RGB"), "JPEG", 85))
    obj, why = _ask(_ORIENT_PROMPT, images, ORIENT_EDGE, should_stop)
    if obj is None:
        return None, why
    try:
        k = int(obj.get("upright"))
    except (TypeError, ValueError):
        return None, "模型没说哪一张是正的。"
    if not 1 <= k <= 4:
        return None, "模型没说哪一张是正的。"
    return TURNS[k - 1], ""


def _sheet(rgb, boxes: list):
    """一行行字裁下来排成一张清单图：左边红色编号（从 1 起），右边那一块，行与行之间一条灰线。"""
    from PIL import Image, ImageDraw, ImageFont

    src = Image.fromarray(rgb)
    crops = []
    for x0, y0, x1, y1 in boxes:
        pad = 3
        c = src.crop((max(0, int(x0) - pad), max(0, int(y0) - pad),
                      min(src.width, int(x1) + pad), min(src.height, int(y1) + pad)))
        s = SHEET_LINE_H / max(1, c.height)
        if c.width * s > SHEET_MAX_W:
            s = SHEET_MAX_W / max(1, c.width)
        crops.append(c.resize((max(1, int(c.width * s)), max(1, int(c.height * s))), Image.LANCZOS))
    try:
        font = ImageFont.truetype("arial.ttf", 22)
    except OSError:
        font = ImageFont.load_default()
    width = SHEET_GUTTER + max(c.width for c in crops) + 10
    height = sum(c.height + 12 for c in crops) + 6
    sheet = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(sheet)
    y = 4
    for k, c in enumerate(crops, start=1):
        draw.text((6, y + max(0, (c.height - 24) // 2)), str(k), fill=(220, 0, 0), font=font)
        sheet.paste(c, (SHEET_GUTTER, y))
        y += c.height + 6
        draw.line([(0, y), (width, y)], fill=(200, 200, 200), width=1)
        y += 6
    return sheet


def _texts_of(obj: dict, n: int) -> dict:
    """模型交回的 {"t": {"1": 字}} → {下标(0 起): 字}；给在顶层也认。认不出的编号不收。
    给成一串（列表）的只在条数正好对得上时认：漏了一行就不知道是哪一行，后面全错位。"""
    got = obj.get("t", obj)
    out: dict = {}
    if isinstance(got, list):
        if len(got) != n:
            return out
        for k, v in enumerate(got):
            if isinstance(v, str):
                out[k] = v
        return out
    if not isinstance(got, dict):
        return out
    for key, v in got.items():
        try:
            k = int(str(key).strip()) - 1
        except ValueError:
            continue
        if 0 <= k < n and isinstance(v, str):
            out[k] = v
    return out


def read_lines(rgb, boxes: list, batch: int, should_stop=None) -> tuple[dict, str]:
    """逐行认字：一张清单图 `batch` 行（按位置从上到下），缺了编号的那几行拆小再问一次。
    回 ({第几块: 字}, 停了 / 一行都没认出时的原因)。"""
    texts: dict = {}
    order = sorted(range(len(boxes)), key=lambda i: (boxes[i][1], boxes[i][0]))
    pending = [order[i:i + batch] for i in range(0, len(order), max(1, batch))]
    retried: set = set()
    last_why = ""
    while pending:
        group = pending.pop(0)
        if not group:
            continue
        if should_stop is not None and should_stop():
            return texts, _STOPPED
        sheet = _sheet(rgb, [boxes[i] for i in group])
        obj, why = _ask(_SHEET_PROMPT.format(n=len(group)), [_encode(sheet)], 2560, should_stop)
        if why == _STOPPED:
            return texts, _STOPPED
        got = _texts_of(obj, len(group)) if obj is not None else {}
        if why:
            last_why = why
        missing = []
        for k, i in enumerate(group):
            if k in got:
                texts[i] = got[k]
            else:
                missing.append(i)
        key = tuple(missing)
        if missing and key not in retried:
            retried.add(key)
            half = max(1, (len(missing) + 1) // 2)
            pending.extend(missing[j:j + half] for j in range(0, len(missing), half))
    return texts, (last_why if not texts else "")


def graphic_blocks(found: list, line_h: float, marked: set) -> set:
    """哪几块当图贴（不当字排）：比一行字高出 `GRAPHIC_HEIGHT_RATIO` 倍的、又窄又高的（竖着写的字，`VERTICAL_RATIO`）
    ——这两种不送模型——模型写「#」的（`marked`），外加紧挨在这些块上下、横向大半跟它重叠、又比一行字高一截的块
    （logo 里的艺术字、logo 下面那行字号）。"""
    graphic = {i for i, b in enumerate(found)
               if (b[3] - b[1]) > GRAPHIC_HEIGHT_RATIO * line_h
               or ((b[3] - b[1]) > VERTICAL_RATIO * line_h and (b[3] - b[1]) > VERTICAL_RATIO * (b[2] - b[0]))}
    graphic |= set(marked)
    for _round in range(3):
        grown = set(graphic)
        for i, b in enumerate(found):
            if i in graphic or (b[3] - b[1]) < GRAPHIC_NEIGHBOR_RATIO * line_h:
                continue
            width = max(1.0, b[2] - b[0])
            for g in graphic:
                o = found[g]
                overlap = min(b[2], o[2]) - max(b[0], o[0])
                gap = max(o[1] - b[3], b[1] - o[3])
                if overlap >= 0.6 * width and gap <= 0.5 * line_h:
                    grown.add(i)
                    break
        if grown == graphic:
            break
        graphic = grown
    return graphic


# ---------------------------------------------------------------- 字号、粗细、颜色

def _is_cjk_char(ch: str) -> bool:
    code = ord(ch)
    return (0x2E80 <= code <= 0x9FFF or 0xF900 <= code <= 0xFAFF or 0xFF00 <= code <= 0xFFEF
            or 0x3000 <= code <= 0x303F)


def text_ems(text: str) -> float:
    """这一行字在宋体里占几个字宽（中文一个、西文半个）。"""
    return sum(1.0 if _is_cjk_char(c) else 0.5 for c in text) or 1.0


def fits_box(text: str, width: float, height: float) -> bool:
    """模型认出来的这一行配不配得上那一块的形状：按这一块的宽算出来的字号（宋体：中文一个字宽、西文半个），
    与按墨迹高算出来的差得太多（`FIT_RANGE`）就不是这些字——图纸上一段圆弧认成「0」、一截斜线认成「/2」，
    或者只认出了半行。配不上的照原样贴图。只有标点、符号的不判（「-」本来就又扁又宽）。"""
    if not any(ch.isalnum() for ch in text):
        return True
    by_width = width / text_ems(text)
    by_height = height / (0.86 if any(_is_cjk_char(c) for c in text) else 0.72)
    ratio = by_width / max(by_height, 1e-6)
    return FIT_RANGE[0] <= ratio <= FIT_RANGE[1]


def font_size(text: str, width_pt: float, height_pt: float) -> float:
    """按原件上占的宽与墨迹高取小的那个（只按高估，长串西文装不进原来那一格）。"""
    by_width = width_pt / text_ems(text)
    by_height = height_pt / (0.86 if any(_is_cjk_char(c) for c in text) else 0.72)
    size = min(by_width, by_height)
    return max(5.0, min(48.0, round(size * 2) / 2))


def line_chars(text: str, box_pt: tuple, size: float, bold: bool, color: str) -> list:
    """一行字 → 一串 `_Char`：按字宽把这一行的框分给每个字（排版只用头尾两个字的位置判在哪一格）。"""
    x0, top, x1, bottom = box_pt
    weights = [1.0 if _is_cjk_char(c) else 0.5 for c in text]
    total = sum(weights) or 1.0
    out = []
    x = x0
    for ch, wgt in zip(text, weights):
        step = (x1 - x0) * wgt / total
        out.append(_Char(ch=ch, x0=x, x1=x + step, top=top, bottom=bottom, size=size, font="宋体",
                         bold=bold, italic=False, color=color))
        x += step
    return out


def core_dark(gray, text_mask, inked, box: tuple, pad: int = 6) -> float:
    """这一行的墨色：墨迹最黑那三成的灰度（细笔画边上那圈灰不算）÷ 这一行周围纸的灰度（`inked` 以外、外扩 `pad`
    像素那一圈的中位数）。0 最黑；没有墨迹回 -1。除以纸色是因为垫着灰底的格子里字也显得黑（见 `bold_marks`）。"""
    import numpy as np

    x0, y0, x1, y1 = (int(v) for v in box)
    mask = text_mask[y0:y1, x0:x1] > 0
    if not mask.any():
        return -1.0
    vals = np.sort(gray[y0:y1, x0:x1][mask])
    core = float(np.mean(vals[:max(1, len(vals) * 3 // 10)]))
    h, w = gray.shape[:2]
    ya, yb, xa, xb = max(0, y0 - pad), min(h, y1 + pad), max(0, x0 - pad), min(w, x1 + pad)
    around = inked[ya:yb, xa:xb] == 0
    paper = float(np.median(gray[ya:yb, xa:xb][around])) if around.any() else 255.0
    return core / max(paper, 1.0)


def bold_marks(darks: list) -> list:
    """每一行是不是粗体：墨色（`core_dark`）不到这一页各行中位数的 `BOLD_DARK_RATIO`。

    **别改回按笔画粗细判、也别交给模型判**（2026-10-13 那份真扫描件上量过）：扫描件上的字只有两三个像素粗，
    距离变换只取得到几档，按它判出来随机几行变粗；模型在清单图上判，同一页正文随手标几行粗体。
    **也别只看灰度不除纸色**：垫着灰底的表头（纸色 183）灰度 39～64，正文（纸色 245）中位数 94，只看灰度
    整排表头一半判粗一半判细，原件上它们跟正文一样粗。除以纸色之后：页 1 粗体标题 0.06～0.10，灰底表头
    0.22～0.40，正文 0.33～0.37；页 0 没有粗体字（比中位数一半还黑的只有 logo 与签名，它们当图贴、不在这里比）。"""
    vals = sorted(d for d in darks if d >= 0)
    if not vals:
        return [False] * len(darks)
    median = vals[len(vals) // 2]
    if median < BOLD_MIN_MEDIAN:
        return [False] * len(darks)
    return [0 <= d <= BOLD_DARK_RATIO * median for d in darks]


def _ink_color(rgb, text_mask, box: tuple) -> str:
    """这一行墨迹的颜色：灰黑的写空串（黑色是缺省），彩色的写 8 位色值（铁律 8）。"""
    import numpy as np

    x0, y0, x1, y1 = (int(v) for v in box)
    mask = text_mask[y0:y1, x0:x1] > 0
    if not mask.any():
        return ""
    px = rgb[y0:y1, x0:x1][mask].astype(float)
    r, g, b = (float(np.median(px[:, k])) for k in range(3))
    if max(r, g, b) - min(r, g, b) < 60:
        return ""
    return _hex_color(int(r), int(g), int(b))


# ---------------------------------------------------------------- 剩下的墨迹、底色

def leftover_pics(rgb, text_mask, covered, px_per_pt: float, cap: int, gray=None,
                  inked=None) -> tuple[list, int, int]:
    """没被哪一行字盖住、也不是格子线的墨迹（印章、签名、logo、没认出的字）→ 按原位置裁成小图。
    浅得跟周围的纸差不多的（`LOW_CONTRAST`，给了 `gray` / `inked` 才判）不贴。
    回 (图, 盖住半页以上没贴的块数, 超过上限没贴的块数)。"""
    import cv2
    import numpy as np

    h, w = text_mask.shape[:2]
    left = cv2.bitwise_and(text_mask, cv2.bitwise_not(covered))
    left = cv2.morphologyEx(left, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    grow = max(5, int(0.006 * max(w, h)))
    joined = cv2.dilate(left, np.ones((grow, grow), np.uint8))
    n, _lab, stats, _ = cv2.connectedComponentsWithStats(joined, 8)
    found = []
    min_side = max(6, int(0.004 * max(w, h)))
    for k in range(1, n):
        x, y, bw_, bh_, _area = (int(v) for v in stats[k])
        if bw_ < min_side and bh_ < min_side:
            continue
        if int(np.count_nonzero(left[y:y + bh_, x:x + bw_])) < 30:
            continue
        if gray is not None and inked is not None and \
                core_dark(gray, left, inked, (x, y, x + bw_, y + bh_)) > LOW_CONTRAST:
            continue
        found.append((bw_ * bh_, x, y, bw_, bh_))
    big = 0
    pics = []
    for area, x, y, bw_, bh_ in sorted(found, reverse=True):
        if area > 0.4 * w * h:
            big += 1
            continue
        xa, ya = max(0, x), max(0, y)
        xb, yb = min(w, x + bw_), min(h, y + bh_)
        ok, png = cv2.imencode(".png", cv2.cvtColor(rgb[ya:yb, xa:xb], cv2.COLOR_RGB2BGR))
        if not ok:
            continue
        pics.append(_Pic(x0=xa / px_per_pt, top=ya / px_per_pt, x1=xb / px_per_pt, bottom=yb / px_per_pt,
                         png=png.tobytes()))
    extra = max(0, len(pics) - cap)
    return pics[:cap], big, extra


def fills(rgb, ink, segs: list, px_per_pt: float) -> list:
    """格子底色：格子里纸的颜色（墨迹以外）比这一页的纸色深出一截的，当底色。"""
    import numpy as np

    hs = sorted({round(s[1]) for s in segs if s[0]})
    vs = sorted({round(s[1]) for s in segs if not s[0]})
    if len(hs) < 2 or len(vs) < 2:
        return []
    gray = rgb.mean(axis=2)
    paper = gray[ink == 0]
    if paper.size == 0:
        return []
    paper_level = float(np.median(paper))
    out = []
    inset = 3
    for ya, yb in zip(hs, hs[1:]):
        if yb - ya < 8:
            continue
        for xa, xb in zip(vs, vs[1:]):
            if xb - xa < 8:
                continue
            cell = gray[ya + inset:yb - inset, xa + inset:xb - inset]
            m = ink[ya + inset:yb - inset, xa + inset:xb - inset] == 0
            if cell.size == 0 or not m.any():
                continue
            level = float(np.median(cell[m]))
            if level > paper_level - 35 or level < 60:
                continue
            patch = rgb[ya + inset:yb - inset, xa + inset:xb - inset][m]
            r, g, b = (int(np.median(patch[:, k])) for k in range(3))
            out.append(_Fill(x0=xa / px_per_pt, top=ya / px_per_pt, x1=xb / px_per_pt, bottom=yb / px_per_pt,
                             color=f"FF{r:02X}{g:02X}{b:02X}"))
    return out


# ---------------------------------------------------------------- 一页

class ScanPage:
    """一页扫描件认下来的结果：`grab` 交给 `pdf_excel.layout` 排；`why` 非空 = 没认成（照旧整页贴图）。"""

    def __init__(self) -> None:
        self.grab: PageGrab | None = None
        self.why = ""
        self.turn = 0
        self.skew = 0.0
        self.lines = 0          # 认出来的行
        self.unread = 0         # 送去认、模型没认出字的块（照原样贴图）
        self.leftover = 0       # 贴成的小图（印章、签名、logo、没认出的字）


def read_scan_page(path: Path, index: int, params: dict, *, native: float = 0.0, should_stop=None) -> ScanPage:
    """认一页扫描件（`native`：那张图本身每 pt 几像素，见 `_render`）。不抛：没认成的原因写在 `why` 里。"""
    import cv2
    import numpy as np

    out = ScanPage()
    sp = scan_params(params)
    try:
        rgb, px_per_pt = _render(path, index, int(sp["scan_max_edge"]), native)
    except Exception as exc:                # noqa: BLE001
        print(f"[pdf_excel_scan] 渲第 {index + 1} 页出错: {exc!r}", file=sys.stderr, flush=True)
        out.why = "这一页渲不出图。"
        return out
    if should_stop is not None and should_stop():
        out.why = _STOPPED
        return out
    turn, why = ask_turn(rgb, should_stop)
    if turn is None and why != _STOPPED:
        turn, why = ask_turn(rgb, should_stop)
    if why == _STOPPED:
        out.why = _STOPPED
        return out
    if turn is None:
        out.why = why or "模型没说哪一张是正的。"
        return out
    out.turn = turn
    rgb = _turned(rgb, out.turn)
    bw = _binary(rgb)
    hm, vm = _line_masks(bw)
    angle = _skew(hm)
    if abs(angle) >= 0.05:
        rgb = _deskewed(rgb, angle)
        bw = _binary(rgb)
        hm, vm = _line_masks(bw)
        out.skew = angle
    h, w = bw.shape[:2]
    segs = grid_only(segments_px(hm, vm), w, h)
    line_mask = cv2.dilate(grid_mask(hm, vm, segs), np.ones((3, 3), np.uint8))
    text_mask = cv2.bitwise_and(bw, cv2.bitwise_not(line_mask))
    text_mask = cv2.morphologyEx(text_mask, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    label, boxes = regions(segs, w, h)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    inked = cv2.dilate(bw, np.ones((3, 3), np.uint8))
    char_h = char_height(text_mask)
    found = [b for b in units(text_mask, label, boxes, gap_cap=GAP_CHARS * char_h)
             if 0 <= core_dark(gray, text_mask, inked, b) <= LOW_CONTRAST]
    heights = sorted(b[3] - b[1] for b in found)
    line_h = float(heights[len(heights) // 2]) if heights else 12.0
    found = split_paragraphs(text_mask, found, line_h)
    tall = graphic_blocks(found, line_h, set())
    asked = [i for i in range(len(found)) if i not in tall]
    texts_of, why = read_lines(rgb, [found[i] for i in asked], int(sp["scan_batch"]), should_stop)
    if why == _STOPPED:
        out.why = _STOPPED
        return out
    if not texts_of and asked:
        out.why = why or "视觉模型一行字都没认出来。"
        return out
    texts = {asked[k]: v for k, v in texts_of.items()}
    marked = {i for i, v in texts.items() if str(v).strip() == "#"}
    graphic = graphic_blocks(found, line_h, marked)
    grab = PageGrab(width=w / px_per_pt, height=h / px_per_pt)
    covered = np.zeros_like(text_mask)
    placed: list = []
    for i in asked:
        if i in graphic:
            continue
        text = _ILLEGAL.sub("", str(texts.get(i, ""))).strip()
        if not text:
            out.unread += 1 if i not in texts else 0
            continue
        parts = [t.strip() for t in text.split("\n") if t.strip()] or [text]
        x0, y0, x1, y1 = found[i]
        step = (y1 - y0) / len(parts)
        if not all(fits_box(part, x1 - x0, step) for part in parts):
            out.unread += 1                 # 认出来的字跟这一块的形状对不上：照原样贴图
            continue
        for k, part in enumerate(parts):
            sub = (x0, y0 + k * step, x1, y0 + (k + 1) * step)
            placed.append((part, sub, core_dark(gray, text_mask, inked, sub), _ink_color(rgb, text_mask, sub)))
        cv2.rectangle(covered, (int(x0) - 1, int(y0) - 1), (int(x1) + 1, int(y1) + 1), 255, -1)
        out.lines += len(parts)
    heavy = bold_marks([d for _t, _b, d, _c in placed])
    for (part, sub, _dark, color), bold in zip(placed, heavy):
        box_pt = (sub[0] / px_per_pt, sub[1] / px_per_pt, sub[2] / px_per_pt, sub[3] / px_per_pt)
        size = font_size(part, box_pt[2] - box_pt[0], box_pt[3] - box_pt[1])
        grab.lines.append(line_chars(part, box_pt, size, bold, color))
    grab.rules = _rules_pt(segs, px_per_pt)
    grab.fills = fills(rgb, inked, segs, px_per_pt)
    cap = int(params.get("max_images_per_page", 30))
    grab.pics, grab.big_pics, grab.extra_pics = leftover_pics(rgb, text_mask, covered, px_per_pt, cap, gray, inked)
    out.leftover = len(grab.pics)
    out.grab = grab
    return out


def read_scan_pages(path, indexes: list, params: dict, *, native: dict | None = None, progress=None,
                    should_stop=None) -> tuple[dict, bool]:
    """几页扫描件一起认（`scan_workers` 页并着跑；`native`：{页下标: 那张图每 pt 几像素}）。
    回 ({页下标: ScanPage}, 停没停)。"""
    native = native or {}
    sp = scan_params(params)
    p = Path(str(path))
    total = len(indexes)
    done = [0]
    lock = threading.Lock()
    stop_flag = threading.Event()

    def stopped() -> bool:
        if stop_flag.is_set():
            return True
        if should_stop is not None and should_stop():
            stop_flag.set()
            return True
        return False

    def one(index: int) -> tuple[int, ScanPage]:
        if stopped():
            page = ScanPage()
            page.why = _STOPPED
            return index, page
        try:
            page = read_scan_page(p, index, params, native=float(native.get(index) or 0.0), should_stop=stopped)
        except Exception as exc:            # noqa: BLE001 - 一页出错不拖垮别的页
            print(f"[pdf_excel_scan] 认第 {index + 1} 页出错: {exc!r}", file=sys.stderr, flush=True)
            page = ScanPage()
            page.why = "认这一页时出错了。"
        if page.why == _STOPPED:
            stop_flag.set()
        with lock:
            done[0] += 1
            n = done[0]
        if progress is not None:
            try:
                progress(f"视觉模型正在认扫描页：已认完 {n} / {total} 页……")
            except Exception:               # noqa: BLE001 - 进度说不出不碍事
                pass
        return index, page

    results: dict = {}
    if progress is not None:
        progress(f"视觉模型正在认扫描页：共 {total} 页……")
    workers = max(1, min(int(sp["scan_workers"]), total or 1))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for index, page in pool.map(one, indexes):
            results[index] = page
    return results, stop_flag.is_set()
