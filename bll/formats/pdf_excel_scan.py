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
   逐行认对），30 行一批约 6 秒。缺了编号的那几行拆小再问一次。
   **红章先剥出来**（`stamp_mask`：红色墨迹连成的一大片）：章压在字上，字与章连成一大块，整块当图贴了——
   2026-10-15 用户那份下单资料上，图号、箱号与两个图号就这么没了。剥出来的章单独贴图，章底下的字照常认。
6. **认不出来的，自己换法子再认，不报数**（2026-10-15 用户：「这种情况不需要模型报告，既然它自己意识到没识别出来，
   就再自己想办法识别。报告出来没有任何用。」）。第一遍认完，凡是要贴成图的墨迹——比一行字高出三倍的块（一段
   上下挨着的说明没切开、图纸）、又窄又高的块（竖着写的字）、模型漏了的、认出来跟形状对不上的——**第二道**
   （`find_words`）在这些墨迹里按连通块重新找字：几笔并成一个字，字按最近的邻居分横排、竖排连成一行 / 一列，
   跟线条、图形分开；竖排的转正了交给模型（`turns`），倒着的模型在前面标 ^。第二道还没认出来的，**换强一档的模型**
   （`strong_model`：同一家、文本那一段的模型名，只换名不换家）放大了再认一次。模型写「#」的（印章、签名、图形）
   不再问。最后还是认不出来的照原样贴图——**不报「没认出几块」**：图就在原处，人看得见。
7. **字号、颜色**（程序）：字号按这一行在原件上占的宽（宋体：中文一个字宽、西文半个）与墨迹高度取小的那个
   ——只按高估，「GL01a:8HS+20A+8HS+1.52PVB+8HS」装不进原来那一格、数字成了「#####」；颜色按墨迹颜色取。
   **粗体按墨色判**（`bold_marks`：这一行最黑那三成墨迹 ÷ 周围纸色，不到这一页中位数的一半）——按笔画粗细判、
   交给模型判、只看灰度都试过，都随机几行变粗（理由在那个函数里）。认出来的字跟那一块的形状对不上的
   （`fits_box`：图纸上的圆弧认成「0」）不收。
8. **剩下的墨迹贴成图片**（程序，`leftover_pics`）：印章、签名、图纸的线、还是没认出来的字——按原位置裁成小图贴回去，
   **透明底、只留墨迹**：Excel 的图浮在格子上，不透明的图会把它底下认出来的字盖住（原先因此盖住半页以上的不贴）；
   认出来的字的墨迹从图里抠掉，图纸上的「外视图」「高」是格子里的字，线是图。一页超过 `max_images_per_page`
   就把挨得近的几块并成一张（原先多出来的直接不贴）。
9. **格子底色**（程序）：格子里纸的颜色比这一页的纸色深出一截的当底色。
10. 交给 `pdf_excel.layout` 原样排：每一行字是一个现成的段（`PageGrab.lines`），**不再按字重新连段**；
    竖排的字按列放进 `PageGrab.chars`（`deg` 90 / 270），排成转了方向的格子。

做不到的，说在明处
------------------
- 字是视觉模型认的（8-27 视觉实测口径不放宽：产物不入库）；2026-10-15 起结果那句话与工作簿都不再说「需人工核对」
  （用户「不要出现任何关于ai的工作状况的提醒文字」）；
  扫描件上没有文字层可对，核不了「这个数是不是原件上那个数」（实测仍会把 XYTJ 认成 XTTJ 这类小字）。
- 字体只写宋体（扫描件看不出字体）；字号是按原件上的宽与高估的。
- 碰着线的字（压在尺寸线上的标注）分不出来，跟线一起贴图；手写的字模型多半写「#」。
- 模型没配、演示模式、这一页认不成：照旧整页贴图，原因写进结果。

零 Qt；模型调用只走 `bll.ai.llm_client`（llm.yaml 的 vision 段）；pdfium 每一句在锁里。参数在 `config/formats.yaml`
的 `pdf_excel` 段（`scan_vision` / `scan_max_edge` / `scan_workers` / `scan_batch`），缺省只在 `pdf_excel.DEFAULTS` 一份。
第二道、换强一档、红章、透明图、文字层里字码抽不出来的字（`read_blind`）那几个数是设计常量，在下面各自那一行写着为什么。
测试 `tests/test_pdf_excel_scan.py`、`tests/test_pdf_excel_scan_retry.py`（模型打桩）。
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
#: 比一行字高出这么多倍的块第一遍不送模型（印章、签名、logo、图纸、没切开的一段话），交给第二道在里面找字
GRAPHIC_HEIGHT_RATIO = 3.0
#: 粗体：这一行的墨色（最黑那三成墨迹的灰度 ÷ 它周围纸的灰度）不到这一页各行中位数的这么多就算粗体。
#: 中位数本来就低于 `BOLD_MIN_MEDIAN`（黑白二值扫描，墨迹全是纯黑）时分不出粗细，一行都不判粗
BOLD_DARK_RATIO = 0.5
BOLD_MIN_MEDIAN = 0.08
#: 又窄又高（高过一行字这么多倍、又比自己宽这么多倍）的块第一遍不送模型：竖着的字横着切下来交给模型，
#: 它认成「1 i L」（2026-10-13 那份扫描件上的加工图实见）——交给第二道按列找、转正了再认
VERTICAL_RATIO = 1.5
#: 红章（`stamp_mask`）：红色墨迹 R 比 G、B 都高出这么多、R 本身又过这么多；连成的一片外接框两边都过
#: `STAMP_MIN_CHARS` 个字高、长宽比不过 `STAMP_MAX_ASPECT`（红字写的一段话是扁长的，不当章）
STAMP_RED_DIFF = 40
STAMP_RED_MIN = 70
#: 认定是章的那一片里，R 比 G、B 高出这么多就算章的笔画（章的暗红边、跟黑字叠着的地方；黑字的这个差 99% 在 4 以内，
#: 2026-10-15 用户那份下单资料上量的）——只按 `STAMP_RED_DIFF` 剥，章里暗一点的笔画留在字里，被认成了「章」字
STAMP_EDGE_DIFF = 18
STAMP_MIN_CHARS = 2.5
STAMP_MAX_ASPECT = 3.0
#: 第二道找字（`find_words`），都以这一页的字高 `char_h` 计：
#: 连通块长边不到 `WORD_MIN_SIDE` 的是脏点、超过 `WORD_MAX_SIDE` 的是框线 / 图形；长边过两个字高、短边又不到长边
#: `WORD_THIN` 的是一条线。短边够 `SEED_SIDE` 才「像字」能自己起一组（点、横、逗号只能挂到别的组上）；
#: 长短边比过 `STROKE_RATIO` 又细的是一笔（虚线的一段），只由这种笔画组成的组不是字。
#: 同一个字的几笔：框之间空出不到 `CHAR_JOIN`、并起来两边都不过 `CHAR_SPAN`。一行（一列）里两个字之间空出不到
#: `WORD_GAP` 就连在一起
WORD_MIN_SIDE = 0.2
WORD_MAX_SIDE = 4.0
WORD_THIN = 0.22
SEED_SIDE = 0.35
STROKE_RATIO = 2.5
CHAR_JOIN = 0.15
CHAR_SPAN = 1.6
WORD_GAP = 1.0
#: 第二道一页最多问这么多块；第二道还没认出来、换强一档模型再认的，一页最多这么多块
WORDS_MAX = 300
RETRY_MAX = 40
#: 第二道清单图上每一块多高（比第一遍的 36 大：图纸上的字小）、换强模型再认时多高、一张排几块
WORD_LINE_H = 44
RETRY_LINE_H = 64
RETRY_BATCH = 8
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

#: 第二道（在要贴成图的墨迹里重新找出来的字）接在规则后面
_WORD_RULES = """
4. 一块里有几行字，按从上到下的顺序抄，行与行之间用 \\n 隔开。
5. 有几块是把竖着写的字转过来的，转过来可能是上下颠倒的：字是倒着的，就在抄出来的字前面加一个 ^，
   后面照把它转正之后读出来的样子抄。不是倒着的，前面什么都不加。
6. 转过来以后字反而是躺着的（原来就是一列正着写的字，一个字一个字从上往下排），在前面加一个 |，
   后面照原来从上往下的顺序抄。"""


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


def strong_model() -> str:
    """认不出来时换的那一档：llm.yaml 文本那一段的模型名，**只在它跟视觉那一段是同一家（base_url 相同）、
    名字又不一样时**才用（这台开发机：视觉 qwen3.8-flash、文本 qwen3.8-max；max 原先就是看图的那一档）。
    只换模型名、base_url 与密钥仍是视觉那一段的（数据口径只授权了那两家，同 `bll/ai/router.py`）。
    不同家、同一个名字、演示模式：回空串（不换，第二道照样用视觉模型放大了再认）。"""
    try:
        from bll.ai.llm_client import load_llm_config

        cfg = load_llm_config()
    except Exception:                       # noqa: BLE001
        return ""
    if cfg.get("mock"):
        return ""
    vision, text = cfg.get("vision") or {}, cfg.get("text") or {}
    v_model, t_model = str(vision.get("model") or "").strip(), str(text.get("model") or "").strip()
    v_home = str(vision.get("base_url") or "").strip().rstrip("/")
    t_home = str(text.get("base_url") or "").strip().rstrip("/")
    if not t_model or t_model == v_model or not v_home or v_home != t_home:
        return ""
    return t_model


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


def stamp_mask(rgb, ink, char_h: float):
    """红章的墨迹（`ink` 里红色的那些像素，连成的一片够大才算章，见 `STAMP_*`）。没有章回全零。

    章压在字上时，字与章连成一大块、整块当图贴（2026-10-15 用户那份下单资料：图号、箱号、两个图号全在章底下）；
    剥出来之后章底下的字照常一行行找、照常认，章单独透明贴回去，跟原件一样压在字上。
    **只剥大片的**：格子里用红笔写的几个字、一段红字（扁长）照常当字认。"""
    import cv2
    import numpy as np

    out = np.zeros(ink.shape[:2], np.uint8)
    if char_h <= 0:
        return out
    r = rgb[..., 0].astype(np.int16)
    gb = np.maximum(rgb[..., 1], rgb[..., 2]).astype(np.int16)
    red = ((r - gb) >= STAMP_RED_DIFF) & (r >= STAMP_RED_MIN) & (ink > 0)
    if not red.any():
        return out
    red = red.astype(np.uint8) * 255
    k = max(3, round(char_h))
    joined = cv2.dilate(red, np.ones((k, k), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(joined, 8)
    keep = []
    for idx in range(1, n):
        ww, hh = int(stats[idx][2]), int(stats[idx][3])
        if min(ww, hh) > STAMP_MIN_CHARS * char_h and max(ww, hh) <= STAMP_MAX_ASPECT * min(ww, hh):
            keep.append(idx)
    if keep:
        out[np.isin(lab, keep) & ((r - gb) >= STAMP_EDGE_DIFF) & (ink > 0)] = 255
    return out


# ---------------------------------------------------------------- 第二道：要贴成图的墨迹里再找字

class Word:
    """第二道找出来的一行（一列）字：外接框（像素）、竖排没有、由哪几个连通块组成（贴图时抠掉它们）。"""

    __slots__ = ("box", "labels", "vertical")

    def __init__(self, box: tuple, vertical: bool, labels: tuple) -> None:
        self.box = box
        self.vertical = vertical
        self.labels = labels


def _near_pairs(boxes: list, reach: float):
    """横向相距不到 `reach` 的每一对（按左边排序扫，过了就停）：下标 (i, j)。"""
    order = sorted(range(len(boxes)), key=lambda i: boxes[i][0])
    for a, i in enumerate(order):
        right = boxes[i][2] + reach
        for j in order[a + 1:]:
            if boxes[j][0] > right:
                break
            yield i, j


def _groups(n: int, pairs) -> list:
    parent = list(range(n))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for i, j in pairs:
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[rj] = ri
    out: dict = {}
    for i in range(n):
        out.setdefault(find(i), []).append(i)
    return list(out.values())


def _hull(items: list, members: list) -> tuple:
    return (min(items[i][0] for i in members), min(items[i][1] for i in members),
            max(items[i][2] for i in members), max(items[i][3] for i in members))


def _hgap(a, b):
    """同一行（上下重叠过矮的那个一半）的两块之间横向空出多少；不在同一行回 None。"""
    overlap = min(a[3], b[3]) - max(a[1], b[1])
    if overlap < 0.5 * min(a[3] - a[1], b[3] - b[1]):
        return None
    return max(b[0] - a[2], a[0] - b[2])


def _vgap(a, b):
    """同一列（左右重叠过窄的那个一半）的两块之间竖向空出多少；不在同一列回 None。"""
    overlap = min(a[2], b[2]) - max(a[0], b[0])
    if overlap < 0.5 * min(a[2] - a[0], b[2] - b[0]):
        return None
    return max(b[1] - a[3], a[1] - b[3])


def find_words(left, char_h: float, gray=None, inked=None) -> tuple[list, object]:
    """在要贴成图的墨迹里按连通块找字 → ([Word], 连通块标号图——够大小当字的那些连通块才有标号，别的是 0)。

    为什么不用第一遍那套按投影切：图纸上一条长线横穿整页，投影切出来就是整张图一块（2026-10-15 用户那份图纸页，
    「外视图」「弦长」「ELEVATION」全在里面）；一段几行字上下挨着、左边又压着一条竖线，也切不开。连通块不怕这些：
    1. 连通块按大小筛：脏点、长线、大图形不要（`WORD_*`）；
    2. 同一个字的几笔并成一个字（框挨着、并起来不过一个大字）；
    3. 每个字看最近的邻居在左右还是上下：横排的字左右挨得近，竖排（转了 90 度）的上下挨得近。**横排是缺省**：
       上下那个邻居要跟它一样宽（转过来的字母宽度都是字高）、又比左右那个近出一截才算竖排——logo 里几行大字母
       上下挨得很紧，只比远近会被拆成一个个字母（同上那份实见「GLORIOUS FUTURE」拆成「F」「TU」「RE」）；
    4. 横排的左右连成一行，竖排的上下连成一列；点、逗号这类细小的挂到旁边的行上；
    5. 只由细长笔画组成的（虚线）不要；浅得跟纸差不多的（`LOW_CONTRAST`）不要。
    最多交 `WORDS_MAX` 块（大的先）。"""
    import cv2
    import numpy as np

    if char_h <= 0:
        return [], None
    n, lab, stats, _ = cv2.connectedComponentsWithStats((left > 0).astype(np.uint8), 8)
    comps: list = []
    for k in range(1, n):
        x, y, ww, hh, _area = (int(v) for v in stats[k])
        big, small = max(ww, hh), min(ww, hh)
        if big < WORD_MIN_SIDE * char_h or big > WORD_MAX_SIDE * char_h:
            continue
        if big > 2.0 * char_h and small < WORD_THIN * big:
            continue
        comps.append((x, y, x + ww, y + hh, k))
    lut = np.zeros(max(n, 1), np.int32)
    for c in comps:
        lut[c[4]] = c[4]
    lab = lut[lab]                       # 长线、大图形、脏点的标号清成 0：贴图时它们不抠
    if not comps:
        return [], lab
    join, span = CHAR_JOIN * char_h, CHAR_SPAN * char_h
    pairs = []
    for i, j in _near_pairs(comps, join):
        a, b = comps[i], comps[j]
        if max(b[1] - a[3], a[1] - b[3]) > join:
            continue
        if max(a[2], b[2]) - min(a[0], b[0]) <= span and max(a[3], b[3]) - min(a[1], b[1]) <= span:
            pairs.append((i, j))
    chars: list = []                     # (x0, y0, x1, y1, 像字, 一笔, 标号们)
    for members in _groups(len(comps), pairs):
        x0, y0, x1, y1 = _hull(comps, members)
        big, small = max(x1 - x0, y1 - y0), max(1, min(x1 - x0, y1 - y0))
        seed = small >= SEED_SIDE * char_h
        stroke = big / small > STROKE_RATIO and small < 0.5 * char_h
        chars.append((x0, y0, x1, y1, seed, stroke, tuple(comps[i][4] for i in members)))
    lim = WORD_GAP * char_h
    best_h = [1e9] * len(chars)
    best_v = [1e9] * len(chars)
    near = list(_near_pairs(chars, lim))

    def alike(u: float, v: float, ratio: float) -> bool:
        return min(u, v) >= ratio * max(u, v)

    for i, j in near:
        a, b = chars[i], chars[j]
        g = _hgap(a, b)
        if g is not None and -0.3 * char_h <= g <= lim and alike(a[3] - a[1], b[3] - b[1], 0.5):
            if b[4]:
                best_h[i] = min(best_h[i], g)
            if a[4]:
                best_h[j] = min(best_h[j], g)
        g = _vgap(a, b)
        if g is not None and -0.3 * char_h <= g <= lim and alike(a[2] - a[0], b[2] - b[0], 0.7):
            if b[4]:
                best_v[i] = min(best_v[i], g)
            if a[4]:
                best_v[j] = min(best_v[j], g)
    vert = [best_v[i] < 1e9 and max(best_v[i], 0.0) + 1.0 < 0.6 * (max(best_h[i], 0.0) + 1.0)
            for i in range(len(chars))]
    pairs = []
    for i, j in near:
        a, b = chars[i], chars[j]
        if vert[i] and vert[j]:
            g = _vgap(a, b)
        elif vert[i] == vert[j] or not (a[4] and b[4]):
            g = _hgap(a, b)
        else:
            g = None
        if g is not None and g <= lim:
            pairs.append((i, j))
    words: list = []
    for members in _groups(len(chars), pairs):
        if not any(chars[i][4] and not chars[i][5] for i in members):
            continue                                     # 没有一个像字的：虚线、散点
        box = _hull(chars, members)
        if gray is not None and inked is not None:
            dark = core_dark(gray, left, inked, box)
            if not 0 <= dark <= LOW_CONTRAST:
                continue
        seeds = [i for i in members if chars[i][4]]
        vertical = len(seeds) >= 2 and all(vert[i] for i in seeds)
        labels = tuple(k for i in members for k in chars[i][6])
        words.append(Word(box=box, vertical=vertical, labels=labels))
    if len(words) > WORDS_MAX:
        words.sort(key=lambda w: (w.box[2] - w.box[0]) * (w.box[3] - w.box[1]), reverse=True)
        words = words[:WORDS_MAX]
    words.sort(key=lambda w: (w.box[1], w.box[0]))
    return words, lab


def vertical_stacks(found: list, line_h: float, label) -> list:
    """第一遍里一列上下紧挨着的单个字（几个字摞成一列）：交给第二道按列认，第一遍不逐个问。

    竖着写的字（转了 90 度）按投影切，字与字之间空出两三个像素就被切成一个个字，逐个横着交给模型——
    2026-10-15 用户那份：右边竖着的水印「扫描全能王 创建」认成「王」「凸凹」「合白」「苗」一串乱字，
    图纸上竖着的「FABRICATION DRAWING」认成「FA」「RI」「AB」。第二道按连通块重新判横竖，正着摞的照样认得出来
    （模型在前面标 |，见 `_WORD_RULES` 第 6 条）。只看同一格里、一个字大小、左右没有挨着的邻居、上下空出不到
    这一列字宽六成、宽窄差不多、不比自己高还窄的（转过来的字母是扁的，汉字是方的）。回 [[这一列的块下标]]，
    第二道整列交给模型（不再按连通块拆：水印那种大字一个字好几笔，按这一页的字高并不起来，拆开认又是乱字）。"""
    sizes = []
    for i, (x0, y0, x1, y1) in enumerate(found):
        w, h = x1 - x0, y1 - y0
        if max(w, h) <= 3.0 * line_h and min(w, h) >= 0.3 * line_h and w >= 0.85 * h:
            sizes.append(i)                 # 正着的数字、字母是瘦高的，不算（一格里上下几行数字别当竖排）
    if len(sizes) < 2:
        return []
    hh, ww = label.shape[:2]

    def region(b) -> int:
        cx = min(ww - 1, max(0, int((b[0] + b[2]) / 2)))
        cy = min(hh - 1, max(0, int((b[1] + b[3]) / 2)))
        return int(label[cy, cx])

    lone = []
    for i in sizes:
        a = found[i]
        side = False
        for j, b in enumerate(found):
            if j == i or (b[3] - b[1]) > 3.0 * line_h:
                continue                    # 整张图那样的大块不算邻居（它跟哪一行都「同一行」）
            g = _hgap(a, b)
            if g is not None and g <= 0.8 * max(a[3] - a[1], b[3] - b[1]) and region(a) == region(b):
                side = True
                break
        if not side:
            lone.append(i)
    boxes = [found[i] for i in lone]
    pairs = []
    for p, q in _near_pairs(boxes, 0.0):
        a, b = boxes[p], boxes[q]
        wa, wb = a[2] - a[0], b[2] - b[0]
        g = _vgap(a, b)
        if (g is not None and 0 <= g <= 0.6 * min(wa, wb) and min(wa, wb) >= 0.6 * max(wa, wb)
                and region(a) == region(b)):
            pairs.append((p, q))
    return [[lone[m] for m in members] for members in _groups(len(boxes), pairs) if len(members) >= 2]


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


def _ask(prompt: str, images: list[bytes], max_edge: int, should_stop,
         model: str = "") -> tuple[dict | None, str]:
    """问一次视觉模型（流式，非流式会被 120 秒盖死——CLAUDE.md 看图调用那条）。回 (JSON, 没成的原因)。
    一时没成的（`LlmError.retryable`）隔 `RETRY_WAIT_S` 秒再问一次；这份东西本身过不去的不再问。
    `model`：换强一档（`strong_model`），只换模型名，空 = 视觉那一段的。"""
    from bll.ai.llm_client import LlmError, attach_images, bytes_image_data_uri, chat, extract_json_object

    try:
        uris = [bytes_image_data_uri(b, max_edge=max_edge, quality=92) for b in images]
    except LlmError as exc:
        return None, str(exc)
    for attempt in range(2):
        try:
            result = chat(attach_images([{"role": "user", "content": prompt}], uris),
                          use_vision=True, json_mode=True, temperature=0.0, stream_cb=lambda _p: None,
                          thinking=False, should_stop=should_stop, model=model)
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


def ask_turn(rgb, should_stop=None, *, model: str = "") -> tuple[int | None, str]:
    """四个方向各一张小图，问哪一张是正的。回 (顺时针转几度, 没成的原因)。`model`：换强一档（见 `strong_model`）。"""
    from PIL import Image

    images = []
    for t in TURNS:
        pil = Image.fromarray(_turned(rgb, t))
        pil.thumbnail((ORIENT_EDGE, ORIENT_EDGE))
        images.append(_encode(pil.convert("RGB"), "JPEG", 85))
    obj, why = _ask(_ORIENT_PROMPT, images, ORIENT_EDGE, should_stop, model)
    if obj is None:
        return None, why
    try:
        k = int(obj.get("upright"))
    except (TypeError, ValueError):
        return None, "模型没说哪一张是正的。"
    if not 1 <= k <= 4:
        return None, "模型没说哪一张是正的。"
    return TURNS[k - 1], ""


def _sheet(rgb, boxes: list, turns: list | None = None, line_h: int = SHEET_LINE_H):
    """一行行字裁下来排成一张清单图：左边红色编号（从 1 起），右边那一块，行与行之间一条灰线。
    `turns`：每一块顺时针转几度再排（竖排的字转正，见 `find_words`）；`line_h`：每一块缩放到多高。"""
    from PIL import Image, ImageDraw, ImageFont

    src = Image.fromarray(rgb)
    crops = []
    for k, (x0, y0, x1, y1) in enumerate(boxes):
        pad = 3
        c = src.crop((max(0, int(x0) - pad), max(0, int(y0) - pad),
                      min(src.width, int(x1) + pad), min(src.height, int(y1) + pad)))
        turn = int(turns[k]) if turns else 0
        if turn:
            c = c.rotate(-turn, expand=True)
        s = line_h / max(1, c.height)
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


def read_lines(rgb, boxes: list, batch: int, should_stop=None, *, turns: list | None = None, model: str = "",
               line_h: int = SHEET_LINE_H, words: bool = False) -> tuple[dict, str]:
    """逐行认字：一张清单图 `batch` 行（按位置从上到下），缺了编号的那几行拆小再问一次。
    回 ({第几块: 字}, 停了 / 一行都没认出时的原因)。

    `turns`（每一块顺时针转几度）、`line_h`、`words`（第二道：提示词多几行 / 倒着的标 ^，见 `_WORD_RULES`）、
    `model`（换强一档）给第二道与再认用；第一遍全缺省，提示词与清单图逐字节不变。"""
    texts: dict = {}
    order = sorted(range(len(boxes)), key=lambda i: (boxes[i][1], boxes[i][0]))
    pending = [order[i:i + batch] for i in range(0, len(order), max(1, batch))]
    retried: set = set()
    last_why = ""
    prompt = _SHEET_PROMPT + (_WORD_RULES if words else "")
    while pending:
        group = pending.pop(0)
        if not group:
            continue
        if should_stop is not None and should_stop():
            return texts, _STOPPED
        sheet = _sheet(rgb, [boxes[i] for i in group], [turns[i] for i in group] if turns else None, line_h)
        obj, why = _ask(prompt.format(n=len(group)), [_encode(sheet)], 2560, should_stop, model)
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


def graphic_blocks(found: list, line_h: float) -> set:
    """第一遍不送模型的块：比一行字高出 `GRAPHIC_HEIGHT_RATIO` 倍的、又窄又高的（竖着写的字，`VERTICAL_RATIO`）。
    它们的墨迹交给第二道（`find_words`）在里面一行行找字。

    原先还把紧挨这些块的、比一行字高一截的块一起当图（logo 里的艺术字被拆出来当字认了，2026-10-13），
    2026-10-15 拿掉了：用户那份下单资料上，一段说明没切开、整段当图，它上面那一行正文跟着当了图。
    logo、印章由模型写「#」（提示词第 2 条），不再按位置猜。"""
    return {i for i, b in enumerate(found)
            if (b[3] - b[1]) > GRAPHIC_HEIGHT_RATIO * line_h
            or ((b[3] - b[1]) > VERTICAL_RATIO * line_h and (b[3] - b[1]) > VERTICAL_RATIO * (b[2] - b[0]))}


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


def column_chars(text: str, box_pt: tuple, size: float, bold: bool, color: str, deg: int) -> list:
    """竖排的一列字 → 一串 `_Char`（`deg` 90 = 从下往上读，第一个字在最下面；270 = 从上往下）。
    放进 `PageGrab.chars`，排版时 `_vertical_segments` 按列连成一段、写成转了方向的格子。"""
    x0, top, x1, bottom = box_pt
    weights = [1.0 if _is_cjk_char(c) else 0.5 for c in text]
    total = sum(weights) or 1.0
    out = []
    y = bottom if deg == 90 else top
    for ch, wgt in zip(text, weights):
        step = (bottom - top) * wgt / total
        a, b = (y - step, y) if deg == 90 else (y, y + step)
        out.append(_Char(ch=ch, x0=x0, x1=x1, top=a, bottom=b, size=size, font="宋体",
                         bold=bold, italic=False, color=color, deg=deg))
        y = a if deg == 90 else b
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

def leftover_pics(rgb, ink, px_per_pt: float, cap: int, gray=None, inked=None,
                  glue=None) -> tuple[list, int, int]:
    """没认成字、也不是格子线的墨迹（印章、签名、图纸的线、还是没认出来的字）→ 按原位置裁成小图，**透明底、只留墨迹**。
    浅得跟周围的纸差不多的（`LOW_CONTRAST`，给了 `gray` / `inked` 才判）不贴。回 (图, 0, 超过上限没贴的块数)。

    - 透明底：Excel 的图浮在格子上面，不透明的图会把它底下认出来的字盖住——原先因此「盖住半页以上的不贴」，
      图纸页上整张图就这么丢了；现在图只盖住它自己的墨迹，大的照贴。
    - 一页超过 `cap` 块就把挨得近的并成一张（越并越大，直到不超过 `cap`），**一块都不丢**——原先多出来的直接不贴，
      2026-10-15 用户那份 8 页里 5 页撞上了 30 张的上限。`cap` 是 0（配置里写了一页一张图都不贴）才不贴。
    - `glue`：一块里的墨迹不管隔多远都并成一张（一枚章的边与章里的字）。"""
    import cv2
    import numpy as np

    h, w = ink.shape[:2]
    left = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    grow = max(5, int(0.006 * max(w, h)))
    joined = cv2.dilate(left, np.ones((grow, grow), np.uint8))
    if glue is not None:
        joined = cv2.bitwise_or(joined, glue)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(joined, 8)
    keep = []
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
        keep.append(k)
    if not keep:
        return [], 0, 0
    kept = np.where(np.isin(lab, keep), left, 0).astype(np.uint8)
    boxes = [tuple(int(v) for v in stats[k][:4]) for k in keep]
    while cap > 0 and len(boxes) > cap and grow < max(w, h):
        grow *= 2
        n, _lab, stats, _ = cv2.connectedComponentsWithStats(cv2.dilate(kept, np.ones((grow, grow), np.uint8)), 8)
        boxes = [tuple(int(v) for v in stats[k][:4]) for k in range(1, n)]
    if cap <= 0:
        return [], 0, len(boxes)
    alpha_all = cv2.dilate(kept, np.ones((3, 3), np.uint8))
    pics = []
    for x, y, bw_, bh_ in sorted(boxes, key=lambda b: b[2] * b[3], reverse=True):
        xa, ya = max(0, x), max(0, y)
        xb, yb = min(w, x + bw_), min(h, y + bh_)
        if xb <= xa or yb <= ya:
            continue
        rgba = np.dstack([rgb[ya:yb, xa:xb], alpha_all[ya:yb, xa:xb]])
        ok, png = cv2.imencode(".png", cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGRA))
        if not ok:
            continue
        pics.append(_Pic(x0=xa / px_per_pt, top=ya / px_per_pt, x1=xb / px_per_pt, bottom=yb / px_per_pt,
                         png=png.tobytes()))
    return pics, 0, 0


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
        self.lines = 0          # 认出来的行（第一遍 + 第二道 + 再认）
        self.leftover = 0       # 贴成的小图（印章、签名、图纸的线、还是没认出来的字）


def _clean(text) -> str:
    return _ILLEGAL.sub("", str(text or "")).strip()


def _marked(text: str) -> tuple[str, str]:
    """第二道竖排那几块，模型在前面标的记号（见 `_WORD_RULES`）：^ = 倒着的，| = 原来就是一列正着摞的字。
    回 (去掉记号的字, 记号)。**每一行开头的记号都去掉**：模型几行都标、或者只在第二行标（2026-10-15 实见「^2.」
    原样摆进了格子），记号只认第一行的。"""
    lines = text.split("\n")
    mark = ""
    first = lines[0].lstrip()
    if first[:1] in ("^", "|"):
        mark = first[:1]
    lines = [ln.strip().lstrip("^|").strip() for ln in lines]
    return "\n".join(ln for ln in lines if ln).strip(), mark


def _accept(text: str, box: tuple, vertical: bool, upright: bool = False) -> list | None:
    """模型认出来的一块 → 摆得下的几行 [(字, 子框)]；「#」、空、跟形状对不上的回 None。
    竖排的子框按列切（`vertical`：框的高是字的走向）；`upright`：一列正着摞的字，一个字一行从上往下摆
    （同第一遍逐个认出来的样子）。"""
    if not text or text == "#":
        return None
    x0, y0, x1, y1 = box
    if upright:
        chars = [c for c in text.replace("\n", "") if c.strip()]
        if not chars:
            return None
        step = (y1 - y0) / len(chars)
        subs = [(x0, y0 + k * step, x1, y0 + (k + 1) * step) for k in range(len(chars))]
        if not all(fits_box(c, x1 - x0, step) for c in chars):
            return None
        return list(zip(chars, subs))
    parts = [t.strip() for t in text.split("\n") if t.strip()] or [text]
    if vertical:
        step = (x1 - x0) / len(parts)
        subs = [(x0 + k * step, y0, x0 + (k + 1) * step, y1) for k in range(len(parts))]
        if not all(fits_box(p, y1 - y0, step) for p in parts):
            return None
    else:
        step = (y1 - y0) / len(parts)
        subs = [(x0, y0 + k * step, x1, y0 + (k + 1) * step) for k in range(len(parts))]
        if not all(fits_box(p, x1 - x0, step) for p in parts):
            return None
    return list(zip(parts, subs))


def _inside(box: tuple, boxes: list) -> bool:
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return any(b[0] <= cx <= b[2] and b[1] <= cy <= b[3] for b in boxes)


def _take(raw: str, wd) -> tuple | None:
    """第二道一块认出来的字 → (几行 [(字, 子框)], 走向 0 / 90 / 270)；「#」、空、对不上回 None。"""
    text, mark = _marked(_clean(raw))
    if text in ("", "#"):
        return None
    if wd.vertical and mark == "|":
        rows = _accept(text, wd.box, False, upright=True)
        return (rows, 0) if rows is not None else None
    rows = _accept(text, wd.box, wd.vertical)
    if rows is None:
        return None
    if not wd.vertical:
        return rows, 0
    if mark == "^":
        # 倒着的（从上往下读）：转正之后的第一行在最右边那一列
        return [(t, sub) for (t, _s), sub in zip(rows, reversed([s for _t, s in rows]))], 270
    return rows, 90                     # 从下往上读：转正之后的第一行在最左边那一列


def _merge_columns(words: list) -> list:
    """竖排的几块框叠在一起（第一遍认定的一列与第二道按连通块找出来的同一列）、或者同一列首尾挨着，就并成一块：
    各认一遍，排版时两份字母按位置交错成「FFAABBRRIICATIONN」（2026-10-15 那份图纸页的标题实见）；首尾挨着的两截
    各成一格，排版时也会接成一串、中间多出一个字母。叠出较小那块两成、或左右重叠过窄的那块一半而上下空出不到
    它宽的六成，就并。"""
    vert = [w for w in words if w.vertical]
    rest = [w for w in words if not w.vertical]
    merged = True
    while merged:
        merged = False
        for i in range(len(vert)):
            for j in range(i + 1, len(vert)):
                a, b = vert[i].box, vert[j].box
                ix = min(a[2], b[2]) - max(a[0], b[0])
                iy = min(a[3], b[3]) - max(a[1], b[1])
                small = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
                narrow = min(a[2] - a[0], b[2] - b[0])
                touch = ix >= 0.5 * narrow and -iy <= 0.6 * narrow
                if (ix > 0 and iy > 0 and ix * iy >= 0.2 * max(1, small)) or touch:
                    box = (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))
                    vert[i] = Word(box=box, vertical=True, labels=tuple(set(vert[i].labels) | set(vert[j].labels)))
                    del vert[j]
                    merged = True
                    break
            if merged:
                break
    return sorted(rest + vert, key=lambda w: (w.box[1], w.box[0]))


def _mend_under(text_mask, stamp, char_h: float):
    """章的笔画横穿过字和线，剥掉章之后字被切成上下（左右）两截、各成一块各认一遍（「CODE」认出好几个），
    表格线被章上的字切成一小段一小段、认不成线（格子并错）。只在章的笔画上、两边都有墨迹的地方补回来
    （上下、左右各闭一次，宽度 `0.45 × 字高`）：章底下什么都没有的地方闭不出东西。"""
    import cv2
    import numpy as np

    k = max(5, round(0.45 * char_h))
    closed = cv2.morphologyEx(text_mask, cv2.MORPH_CLOSE, np.ones((k, 1), np.uint8))
    closed = cv2.morphologyEx(closed, cv2.MORPH_CLOSE, np.ones((1, k), np.uint8))
    near = cv2.dilate(stamp, np.ones((3, 3), np.uint8))
    return cv2.bitwise_or(text_mask, cv2.bitwise_and(closed, near))


def _second_pass(rgb, left, declined: list, char_h: float, gray, inked, batch: int, strong: str,
                 should_stop, columns: list = ()) -> tuple[list, object, str]:
    """第二道（见文件头第 6 条）：在 `left`（要贴成图的墨迹）里重新找字、认字；没认出来的换强一档放大了再认。
    `declined`：第一遍模型写了「#」的块（印章、签名、图形），里面的不再问。`columns`：第一遍认定的一列列竖排字
    （`vertical_stacks`）的外接框，整列当一块竖排的交给模型。
    回 ([(字, 框, 走向 0/90/270)], 认成了的那几块墨迹（贴图时抠掉）, 停了时的原因)。"""
    import numpy as np

    words, lab = find_words(left, char_h, gray, inked)
    if lab is None:
        lab = np.zeros(left.shape[:2], np.int32)
    words = [wd for wd in words if not _inside(wd.box, declined)
             and not (not wd.vertical and _inside(wd.box, list(columns)))]
    for x0, y0, x1, y1 in columns:
        x0, y0, x1, y1 = int(x0), int(y0), int(x1), int(y1)
        inside = np.unique(lab[y0:y1, x0:x1])
        words.append(Word(box=(x0, y0, x1, y1), vertical=True, labels=tuple(int(k) for k in inside if k)))
    words = _merge_columns(words)
    taken = np.zeros(left.shape[:2], np.uint8)
    if not words:
        return [], taken, ""
    boxes = [wd.box for wd in words]
    turns = [90 if wd.vertical else 0 for wd in words]
    texts, why = read_lines(rgb, boxes, batch, should_stop, turns=turns, line_h=WORD_LINE_H, words=True)
    if why == _STOPPED:
        return [], taken, _STOPPED
    got: dict = {}
    again: list = []
    for k, wd in enumerate(words):
        if k not in texts:
            again.append(k)
            continue
        text, _mark = _marked(_clean(texts[k]))
        if text in ("", "#"):
            continue                                # 模型说不是字 / 没有字：照原样贴图，不再问
        took = _take(texts[k], wd)
        if took is None:
            again.append(k)                         # 认出来的跟形状对不上：再认一次
            continue
        got[k] = took
    if again:
        again.sort(key=lambda k: (boxes[k][2] - boxes[k][0]) * (boxes[k][3] - boxes[k][1]), reverse=True)
        again = again[:RETRY_MAX]
        texts2, why = read_lines(rgb, [boxes[k] for k in again], RETRY_BATCH, should_stop,
                                 turns=[turns[k] for k in again], model=strong, line_h=RETRY_LINE_H, words=True)
        if why == _STOPPED:
            return [], taken, _STOPPED
        for j, k in enumerate(again):
            took = _take(texts2.get(j, ""), words[k])
            if took is not None:
                got[k] = took
    # 抠掉认成了的：这几个字的连通块，外加框里没归到别的（没认成的）那几块的小碎块（章压过的字断成好几截，
    # 只抠字自己那几块，剩下的碎块留在章那张图上、压在格子里的字上，看着像重影）；长线、图形不抠
    others = [k for k in range(len(words)) if k not in got]
    owned = np.zeros(int(lab.max()) + 1 if lab is not None and lab.size else 1, bool)
    for k in others:
        owned[list(words[k].labels)] = True
    out: list = []
    for k, (rows, deg) in got.items():
        wd = words[k]
        out.extend((t, sub, deg) for t, sub in rows)
        x0, y0, x1, y1 = wd.box
        sub_lab = lab[y0:y1, x0:x1]
        mine = np.isin(sub_lab, wd.labels) | ((sub_lab > 0) & ~owned[sub_lab])
        taken[y0:y1, x0:x1][mine] = 255
    return out, taken, ""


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
    strong = strong_model()
    turn, why = ask_turn(rgb, should_stop)
    if turn is None and why != _STOPPED:
        turn, why = ask_turn(rgb, should_stop)
    if turn is None and why != _STOPPED and strong:
        turn, why = ask_turn(rgb, should_stop, model=strong)      # 问了两次没问成：换强一档再问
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
    # 红章先剥出来再找线：方框章的四条边是又长又直的红线，留着就被当成表格线，把格子切乱；
    # 剥完在章的笔画上把被切断的线、字补回连着（`_mend_under`）
    stamp = stamp_mask(rgb, bw, char_height(bw))
    ink = bw
    if stamp.any():
        ink = _mend_under(cv2.bitwise_and(bw, cv2.bitwise_not(stamp)), stamp, char_height(bw))
        hm, vm = _line_masks(ink)
    segs = grid_only(segments_px(hm, vm), w, h)
    line_mask = cv2.dilate(grid_mask(hm, vm, segs), np.ones((3, 3), np.uint8))
    text_mask = cv2.bitwise_and(ink, cv2.bitwise_not(line_mask))
    text_mask = cv2.morphologyEx(text_mask, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    char_h = char_height(text_mask)
    label, boxes = regions(segs, w, h)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    inked = cv2.dilate(bw, np.ones((3, 3), np.uint8))
    found = [b for b in units(text_mask, label, boxes, gap_cap=GAP_CHARS * char_h)
             if 0 <= core_dark(gray, text_mask, inked, b) <= LOW_CONTRAST]
    heights = sorted(b[3] - b[1] for b in found)
    line_h = float(heights[len(heights) // 2]) if heights else 12.0
    found = split_paragraphs(text_mask, found, line_h)
    columns = vertical_stacks(found, line_h, label)
    tall = graphic_blocks(found, line_h) | {i for col in columns for i in col}
    asked = [i for i in range(len(found)) if i not in tall]
    batch = int(sp["scan_batch"])
    texts_of, why = read_lines(rgb, [found[i] for i in asked], batch, should_stop)
    if why == _STOPPED:
        out.why = _STOPPED
        return out
    if not texts_of and asked and strong:
        texts_of, why2 = read_lines(rgb, [found[i] for i in asked], batch, should_stop, model=strong)
        if why2 == _STOPPED:
            out.why = _STOPPED
            return out
        why = why2 or why
    if not texts_of and asked:
        out.why = why or "视觉模型一行字都没认出来。"
        return out
    texts = {asked[k]: v for k, v in texts_of.items()}
    marked = {i for i, v in texts.items() if _clean(v) == "#"}
    grab = PageGrab(width=w / px_per_pt, height=h / px_per_pt)
    covered = np.zeros_like(text_mask)
    placed: list = []                       # (字, 框, 走向)
    for i in asked:
        if i in marked:
            continue
        rows = _accept(_clean(texts.get(i, "")), found[i], False)
        if rows is None:
            continue                        # 没认出来 / 对不上：墨迹留给第二道
        placed.extend((t, sub, 0) for t, sub in rows)
        x0, y0, x1, y1 = found[i]
        cv2.rectangle(covered, (int(x0) - 1, int(y0) - 1), (int(x1) + 1, int(y1) + 1), 255, -1)
    left = cv2.bitwise_and(text_mask, cv2.bitwise_not(covered))
    more, taken, why = _second_pass(rgb, left, [found[i] for i in marked], char_h, gray, inked, batch, strong,
                                    should_stop, columns=[_hull(found, col) for col in columns])
    if why == _STOPPED:
        out.why = _STOPPED
        return out
    placed.extend(more)
    covered = cv2.bitwise_or(covered, taken)
    darks = [core_dark(gray, text_mask, inked, sub) for _t, sub, _d in placed]
    heavy = bold_marks(darks)
    for (part, sub, deg), bold in zip(placed, heavy):
        color = _ink_color(rgb, text_mask, sub)
        box_pt = (sub[0] / px_per_pt, sub[1] / px_per_pt, sub[2] / px_per_pt, sub[3] / px_per_pt)
        if deg:
            size = font_size(part, box_pt[3] - box_pt[1], box_pt[2] - box_pt[0])
            grab.chars.extend(column_chars(part, box_pt, size, bold, color, deg))
        else:
            size = font_size(part, box_pt[2] - box_pt[0], box_pt[3] - box_pt[1])
            grab.lines.append(line_chars(part, box_pt, size, bold, color))
    out.lines = len(placed)
    grab.rules = _rules_pt(segs, px_per_pt)
    grab.fills = fills(rgb, inked, segs, px_per_pt)
    cap = int(params.get("max_images_per_page", 30))
    rest = cv2.bitwise_or(cv2.bitwise_and(text_mask, cv2.bitwise_not(covered)), stamp)
    glue = None
    if stamp.any():
        k = max(3, round(char_h))
        glue = cv2.morphologyEx(stamp, cv2.MORPH_CLOSE, np.ones((k * 4, k * 4), np.uint8))   # 一枚章一张图
    grab.pics, grab.big_pics, grab.extra_pics = leftover_pics(rgb, rest, px_per_pt, cap, gray, inked, glue)
    out.leftover = len(grab.pics)
    out.grab = grab
    return out


#: 照图认字码抽不出来的字（有文字层的页，`read_blind`）：渲图最长边最多多少像素；一截里比纸深过这个灰度的才算墨迹
BLIND_MAX_EDGE = 4000
BLIND_INK = 160


class BlindResult:
    """一页上字码抽不出来的字照图认完：认出来的字（并回 `PageGrab.chars`）、贴成图的、认出来几个。"""

    def __init__(self) -> None:
        self.chars: list = []
        self.pics: list = []
        self.read = 0


def blind_runs(chars: list) -> list:
    """挨着的几个字码抽不出来的字连成一截：同一行、横向空出不到半个字号；竖排的一个一截。"""
    runs: list = []
    for c in sorted(chars, key=lambda c: (c.top, c.x0)):
        last = runs[-1][-1] if runs else None
        if (last is not None and c.deg == 0 and last.deg == 0
                and abs(c.cy - last.cy) <= 0.5 * max(c.size, last.size)
                and -0.2 * c.size <= c.x0 - last.x1 <= 0.5 * c.size):
            runs[-1].append(c)
        else:
            runs.append([c])
    return runs


def _ink_pic(rgb, box: tuple, px_per_pt: float):
    """原件上这一块照原样裁下来，透明底只留墨迹；一点墨迹都没有（本来就是看不见的字）回 None。"""
    import cv2
    import numpy as np

    h, w = rgb.shape[:2]
    xa, ya = max(0, int(box[0] * px_per_pt)), max(0, int(box[1] * px_per_pt))
    xb, yb = min(w, int(box[2] * px_per_pt) + 1), min(h, int(box[3] * px_per_pt) + 1)
    if xb <= xa or yb <= ya:
        return None
    crop = rgb[ya:yb, xa:xb]
    ink = (cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY) < BLIND_INK).astype(np.uint8) * 255
    if int(np.count_nonzero(ink)) < 3:
        return None
    alpha = cv2.dilate(ink, np.ones((3, 3), np.uint8))
    ok, png = cv2.imencode(".png", cv2.cvtColor(np.dstack([crop, alpha]), cv2.COLOR_RGBA2BGRA))
    if not ok:
        return None
    return _Pic(x0=xa / px_per_pt, top=ya / px_per_pt, x1=xb / px_per_pt, bottom=yb / px_per_pt, png=png.tobytes())


#: 照图认字码抽不出来的字时左右各带几个已知的字一起裁（`_context`）
BLIND_CONTEXT = 4


def _context(run: list, known: list) -> tuple[list, list]:
    """这一截左右同一行上紧挨着的已知字（文字层里抽得出来的），各最多 `BLIND_CONTEXT` 个：(左边的, 右边的)。"""
    first, last = run[0], run[-1]
    size = max(c.size for c in run)
    row = sorted((c for c in known if c.deg == 0 and c.ch.strip() and abs(c.cy - first.cy) <= 0.4 * size),
                 key=lambda c: c.x0)
    before: list = []
    edge = first.x0
    for c in reversed([c for c in row if c.x1 <= first.x0 + 0.3 * size]):
        if edge - c.x1 > 1.0 * size or len(before) >= BLIND_CONTEXT:
            break
        before.insert(0, c)
        edge = c.x0
    after: list = []
    edge = last.x1
    for c in [c for c in row if c.x0 >= last.x1 - 0.3 * size]:
        if c.x0 - edge > 1.0 * size or len(after) >= BLIND_CONTEXT:
            break
        after.append(c)
        edge = c.x1
    return before, after


def _middle(answer: str, before: str, after: str, n: int) -> str:
    """模型照抄的「左边已知字 + 这一截 + 右边已知字」→ 这一截那 n 个字；对不上回空串。
    先在答案里找左边那几个已知字，紧跟着的 n 个字后面得接着右边那几个已知字（框边上带进来半个邻字，
    模型会在头尾多抄一个「′」，2026-10-15 实见，所以不要求整串从头对到尾）；左边没有已知字的从头找、
    右边没有的不查。找不到时整串字数得正好对、已知字逐位置对上七成以上，才按位置取中间那几个。"""
    text = "".join(answer.split())
    if not text or "#" in text:
        return ""
    if before:
        start = text.find(before)
        while start >= 0:
            mid = text[start + len(before):start + len(before) + n]
            if len(mid) == n and text[start + len(before) + n:].startswith(after):
                return mid
            start = text.find(before, start + 1)
    elif after:
        end = text.find(after)
        while end >= 0:
            if end >= n:
                return text[end - n:end]
            end = text.find(after, end + 1)
    elif len(text) == n:
        return text
    if len(text) != len(before) + n + len(after):
        return ""
    known = before + after
    seen = text[:len(before)] + text[len(text) - len(after):] if after else text[:len(before)]
    if known and sum(a == b for a, b in zip(known, seen)) < 0.7 * len(known):
        return ""
    return text[len(before):len(before) + n]


def read_blind(path, todo: dict, params: dict, *, progress=None, should_stop=None) -> tuple[dict, bool]:
    """有文字层的页上字码抽不出来的字照图认 → ({页下标: BlindResult}, 停没停)。
    `todo`：{页下标: (ch 空着的 _Char, 这一页抽得出来的 _Char)}。

    一截一截裁下来交给视觉模型（同扫描页那张清单图）：**左右各带几个已知的字一起裁**（`_context`）——只裁那一个字，
    旁边半个字也进了框，模型把「SQZS-」末尾那个「-」认成「；-」（2026-10-15 ReportServer.pdf 实测）；带上已知的字，
    模型照抄整串，程序拿已知的那几个字对一遍，对得上才取中间那几个（`_middle`，字数也得正好），每个字的位置、
    字体、字号照 PDF 里的。没认出来的换强一档放大了再认一次；还不行、或者模型用不了（演示模式、没配、`scan_vision`
    关着）就按原位置贴成透明小图（`_ink_pic`），本来就看不见的字（一点墨迹都没有）不贴。不报「认不出几个」。"""
    from dataclasses import replace

    sp = scan_params(params)
    usable = bool(params.get("scan_vision", True)) and not vision_unready()
    strong = strong_model() if usable else ""
    results: dict = {}
    p = Path(str(path))
    for index, (chars, known) in todo.items():
        if should_stop is not None and should_stop():
            return results, True
        runs = blind_runs(chars)
        res = results[index] = BlindResult()
        try:
            rgb, px_per_pt = _render(p, index, BLIND_MAX_EDGE)
        except Exception as exc:            # noqa: BLE001 - 一页渲不出图不拖垮整份
            print(f"[pdf_excel_scan] 渲第 {index + 1} 页出错: {exc!r}", file=sys.stderr, flush=True)
            continue
        sides = [_context(r, known) for r in runs]
        boxes_pt = []
        crops_px = []
        for r, (before, after) in zip(runs, sides):
            box = (min(c.x0 for c in r) - 1.0, min(c.top for c in r) - 1.0,
                   max(c.x1 for c in r) + 1.0, max(c.bottom for c in r) + 1.0)
            boxes_pt.append(box)
            wide = r + before + after
            crops_px.append(tuple(v * px_per_pt for v in (min(c.x0 for c in wide) - 1.0, box[1],
                                                           max(c.x1 for c in wide) + 1.0, box[3])))
        got: dict = {}
        if usable:
            for model, line_h, batch in (("", SHEET_LINE_H, int(sp["scan_batch"])),
                                         (strong, RETRY_LINE_H, RETRY_BATCH)):
                left = [k for k in range(len(runs)) if k not in got]
                if not left:
                    break
                texts, why = read_lines(rgb, [crops_px[k] for k in left], batch, should_stop,
                                        model=model, line_h=line_h)
                if why == _STOPPED:
                    return results, True
                for j, k in enumerate(left):
                    before, after = sides[k]
                    mid = _middle(_clean(texts.get(j, "")), "".join(c.ch for c in before),
                                  "".join(c.ch for c in after), len(runs[k]))
                    if mid:
                        got[k] = mid
        for k, run in enumerate(runs):
            if k in got:
                res.chars.extend(replace(c, ch=ch) for c, ch in zip(run, got[k]))
                res.read += len(run)
                continue
            pic = _ink_pic(rgb, boxes_pt[k], px_per_pt)
            if pic is not None:
                res.pics.append(pic)
    return results, False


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
                progress(f"正在读扫描页：已读完 {n} / {total} 页……")
            except Exception:               # noqa: BLE001 - 进度说不出不碍事
                pass
        return index, page

    results: dict = {}
    if progress is not None:
        progress(f"正在读扫描页：共 {total} 页……")
    workers = max(1, min(int(sp["scan_workers"]), total or 1))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for index, page in pool.map(one, indexes):
            results[index] = page
    return results, stop_flag.is_set()
