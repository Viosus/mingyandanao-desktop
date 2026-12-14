# -*- coding: utf-8 -*-
"""两框图纸逐处比对（2026-12-14，`box-picture-diff`）：两张图叠起来，找出哪几处不一样。

由来：用户反映「现在的核对功能不能核对两张图纸」，给了同一张加工图的两版（JPG，一张清楚、一张糊一点，
只改了一个标注：352 改成 377）。查实两张图进框以后只被视觉模型抄成字放进 `box.texts`，而那堆字只拿来比图号，
两张图之间一项都没比——报告却写「没发现问题」（`checked` 是空的，同 2026-09-15「零条发现不等于对上了」那一族）。

为什么不比抄出来的字（2026-12-14 真跑测试那把 key 量的）：同一张图抄两遍就有出入——841 抄成 811、Φ200 抄成 Φ300、
43 抄成 4.5、「背侧」抄成「丝印」「单面」，按抄出来的字比会满篇假差异，真改的那一处淹在里面。

分工（铁律 1：哪儿不一样由程序定，模型只读字）
---------------------------------------------
1. **对齐**（程序，OpenCV SIFT 特征点 + RANSAC，再用整张图的灰度 ECC 精对齐到零点几个像素）：被查那张照范本那张的
   位置摆好。先试只有平移、旋转、缩放的相似变换，它解释得了绝大多数对上的点就用它，拍歪的照片才用透视——线条简单、
   剖面线一排排重复的图特征点少，直接求透视会带出不该有的歪斜，整块错开（2026-12-14 合成图上实见）。缩放、转一点、拍歪了都对得上；
   对不上的（两张不同的图、配不上的页）不比，如实说。一个框里几张图时**按对不对得上位置配对**（互为最好的那一对），
   不按文件名、不按顺序猜。
2. **逐处比**（程序，`spots`）：每个像素周围一小块（约一个字大），在对面同一位置附近错开几个像素里找最像的一块
   （归一化相关，不怕深浅、线粗细不同）；找不着算这一块对不上。**两边都对不上才算不一样**：点划线重新渲染后
   虚实的位置错开、一边糊一点，只会单向对不上（实测：原版的实线段在改版里找得到，改版的空档在原版里找不到）；
   一边是白纸、另一边有东西（加了一个孔、删了一个标注）照算。挨着的并成一处。
   范本那页先缩到长边不超过 `work_side` 像素（不放大：放大不出原来没有的东西），被查那页照它摆；小块 7 像素、
   错开 2 像素是在那对样例（A3 图截成 1260 像素宽，字高约 9 像素）上定的。按图上的字有多高来定缩放试过，
   量字高不稳（JPEG 噪点、剖面线碎段跟着分辨率变多），弃了。
3. **读字**（模型，只在调用方给了 `read` 时）：每一处两边各裁一块，排成一张带编号的清单图交给看图模型逐块抄
   （整理页「照原样转 Excel」认扫描件那一份，`from_files._read_spots` 接上）。范本那一块全排在被查那一块前面，
   模型不会两块挨着看着抄。**本模块不碰模型**：`read` 由 `from_files` 在函数体里接上（源码扫描测试钉着）。
4. **报不报**（程序）：两边读出来的字不一样，报「X 是『352』，Y 是『377』」；两边读出来的字一样（不是空的），不报、
   只计数——清晰度不同、另一套软件排的字距稍有出入，整行字会错开几个像素，那不是改了图；明显的一处（`strong_px`）
   没有字（线、孔、图形）或没读成字，报「图形不一样」；没读成字的细小出入收成一条说。
5. **哪一张少了一截**（程序，`_edge_gaps`）：一张的某一边比另一张少了一截、而另一张那一截上有东西（图框下沿、
   图签一角被截掉），报一条说明「那一截没比」——叠不上的地方逐处比对看不见，不说就成了静默漏比（铁律 3）。

教给明言大脑的那一半（2026-12-14 用户「你用 claude 的逻辑做一遍核对，然后把工作流教给明言大脑」）
-----------------------------------------------------------------------------------------------
人核两张图是七步：认是不是同一张图、分块都看完、每处差异读两边的字、改的数图跟着动了没 / 和别的数接不接得上、
版本日期跟着改了没、两张全不全有没有本来就缺的、先报差异再报要留意的。前三步与「全不全」里能量的那一半是程序
（上面 1～5）；其余几步要看懂图，交给 AI 核对的模型——它看的**不是两份抄字**，而是程序比出来的事实
（`_facts_of`：这一对比出了哪几处、两边各读出什么、别处叠起来都对得上）加上被查那一张抄出来的字；
「要查什么、怎么说」写在随包规则 `config/prompt_knowledge_check.md`（适用核对、单据图纸），不写进代码。
用户同日定的分工：「模型提疑点、程序核实」，选「后续好维护、内容变多不熵增」的办法——要多查一样，多半只改那条规则的字。

CAD 图纸（2026-12-14 用户「cad文件必须要能叠图比和放大看」）
------------------------------------------------------------
DWG / DXF 先画成 PDF（`cad_pages.pdf_of`，即整理页「转 PDF」那一份：按图框 / 视口一张小图一页），再照 PDF 比；
每页带着它是哪张小图（「图号 图名」），报告里说「第 3 页（BLJG-201 幕墙玻璃加工图）」——CAD 在预览里点不亮，
双击交给电脑上的 CAD 打开，人照这一句去找。起先这里写着「DWG / DXF 不在这一项里（渲成图要几分钟、按小图分页）」，
同日量过：2 MB 以下几秒、T6 加工图（12.6 MB、59 张小图）124 秒，画过的按内容存着不重画；一个框的页数上限随之从 8 提到 60。
图上的玻璃照旧另进逐片比对。

做不到的，说在明处
------------------
- 极小的字（缩放后不到 6 像素高：A1 以上的大图、截得很小的图、没有图框只好整张排成一页的 CAD）上改一个字可能比不出来：
  那个大小上换一个字与重新渲染的毛刺分不开。几个字一起改、加减孔与线照样比得出来；核对员放大看时按要看的那一块重新渲，看得清。
- 一处不一样只说在图上哪一块（第几页、左上右下），双击在预览里点亮那一块（CAD 点不亮，见上）；说不出是哪个尺寸。
- 一个框超了页数上限，后面的页不比，报告里一份一句（`compare_pictures` 的 `cut_said`）。

纯 bll、零 Qt、不连库、本模块不写文件（CAD 画成的 PDF 由 `cad_pages` 存在 `cache/check_cad/`）。参数在 `config/check_rules.yaml` 的 `rules.box-picture-diff`，代码层 `DEFAULTS` 同值
（升级上来的机器读不到新增的段，铁律 4）。
"""
from __future__ import annotations

import copy
import os
import sys
import threading
import unicodedata
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

from schemas.order import CheckFinding

RULE_ID = "box-picture-diff"
#: 计数单位（报告「对上了」那一行叫「图纸逐处 N 对图」）
UNIT = "对图"

#: 读不到配置时的缺省（`config/check_rules.example.yaml` 的 `rules.box-picture-diff` 逐项同值，测试钉着）
DEFAULTS: dict = {
    "enabled": True,
    "severity": "warning",
    #: 比之前把范本那页缩到长边不超过这么多像素（不放大；PDF 照它渲）。下面几个像素数都是在这个分辨率上说的
    "work_side": 1600,
    #: 一个框最多拿几页图来比（一份 PDF 几页按几页算、CAD 一张小图算一页）。2026-12-14 接 CAD 时从 8 提到 60：
    #: T6 加工图 59 张小图，8 页只比得了开头几张；量过 59 对 59 两两配对约 40 秒、逐处比约 90 秒。超了的如实说
    "max_pages": 60,
    #: 一小块在对面附近找最像的，归一化相关够不上这个算这一块对不上
    "ncc": 0.6,
    #: 一处不一样的像素点够这么多、而且最低的相关不超过 `strong_ncc`，算明显：读不成字、字一样也照报
    #: （样例上真改的几处相关在 0.25 以下，重新渲染的毛刺在 0.3 以上）
    "strong_px": 30,
    "strong_ncc": 0.35,
    #: 最多逐处列几处
    "max_report": 30,
    #: 一对图超过这么多处不一样、或者不一样的地方占了图上有东西的地方这么多，就不逐处列（不像同一张图改了几处，
    #: 像两张不同的图套着同一个图框）。2026-12-14 量的：改一个标注、加一个孔占 0.0002～0.0033，套同一个图框的两张不同的图占 0.65
    "max_spots": 60,
    "max_diff_share": 0.15,
    #: 对齐要有这么多个对得上的特征点才算对上了位置
    "min_inliers": 30,
}

#: 算法本身的形状（不是厂里要调的门槛）：小块边长、错开范围、比之前轻轻模糊的程度（像素）——
#: 2026-12-14 在那对样例（1260 像素宽、字高约 9 像素）上定的
_PATCH = 7
_SHIFT = 2
_BLUR = 0.5
#: 块里灰度方差够这么多才算「有东西」（白纸上的 JPEG 噪点不算）
_INK_VAR = 60.0
#: 配对时先缩到这么大找特征点（几张对几张时两两都要试一遍）
_PAIR_SIDE = 1100
#: 被查那张盖住范本那张的面积不到这么多，不算同一张图（只拍了一角的照片不硬比）
_MIN_COVER = 0.5
#: 读字那一块：在不一样的那几个像素外面左右各带这么多、上下各带这么多（像素；改了的常常只是一个数里的两位，
#: 带上左右两个字整个数才读得全）
_READ_PAD = (10, 4)
#: 一次最多读几处（两边各一块；清单图一张排几块由读字那一步定，`from_files._SPOT_BATCH`）
_READ_MAX = 24
#: 竖着的一块（高是宽的这么多倍）转过来再读：CAD 竖向标注的字从下往上写，顺时针转 90 度是正的
_TALL = 1.6
#: 一张的某一边比另一张少了这么多（占那一边的边长）才算少了一截；那一截上灰度低于 `_INK_DARK` 的像素够
#: `_INK_MIN_PX` 个才算「有东西」（白边截掉了不算）。2026-12-14 那对样例：改版下边截掉 18 像素（902 的 2%），图框下沿与「A3图框」在里面
_GAP_SHARE = 0.01
_INK_DARK = 128
_INK_MIN_PX = 20
_EDGE_ZH = {"top": ("上边", "图高"), "bottom": ("下边", "图高"), "left": ("左边", "图宽"), "right": ("右边", "图宽")}


def params_of(cfg: dict | None) -> dict:
    """`rules.box-picture-diff` 那一段，缺的格、坏的格按 `DEFAULTS`。"""
    out = dict(DEFAULTS)
    raw = ((cfg or {}).get("rules") or {}).get(RULE_ID) if isinstance(cfg, dict) else None
    if not isinstance(raw, dict):
        return out
    if isinstance(raw.get("enabled"), bool):
        out["enabled"] = raw["enabled"]
    if raw.get("severity") in ("error", "warning", "info"):
        out["severity"] = raw["severity"]
    for key, lo, hi in (("work_side", 600, 6000), ("max_pages", 1, 200),
                        ("strong_px", 1, 100000), ("max_report", 1, 1000), ("max_spots", 1, 10000),
                        ("min_inliers", 8, 100000)):
        val = raw.get(key)
        if isinstance(val, (int, float)) and not isinstance(val, bool) and lo <= val <= hi:
            out[key] = int(val)
    for key in ("ncc", "strong_ncc", "max_diff_share"):
        val = raw.get(key)
        if isinstance(val, (int, float)) and not isinstance(val, bool) and -1.0 < float(val) < 1.0:
            out[key] = float(val)
    return out


# ---------------------------------------------------------------- 哪几份是图

#: 读成了这几种单据的扫描件不当图比（它们按行比，叠图只会把两份不同的单子报成满篇不一样）
_BUSINESS = ("contract", "material_list", "task_sheet")


def picture_files(box) -> list:
    """框里能叠起来比的那几份（`from_files.BoxFile`）：照片 / 图片、扫描件、矢量图纸 PDF、按图纸读的文字版 PDF、
    DWG / DXF（画成 PDF 再比，`cad_pages`）。读成合同、料单、任务单的扫描件不算。"""
    from bll.check.cad_pages import is_cad

    out = []
    for bf in getattr(box, "files", None) or []:
        fmt = str(getattr(bf, "fmt", "") or "")
        kind = str(getattr(bf, "doc_kind", "") or "")
        if fmt in ("image", "pdf_scan") and kind not in _BUSINESS:
            out.append(bf)
        elif fmt == "pdf_vector" or (fmt == "pdf_text" and kind == "drawing") or is_cad(fmt):
            out.append(bf)
    return out


def page_counts(boxes, cfg: dict | None = None) -> list[int]:
    """几个有图的框各有几页要叠起来比（照 `max_pages` 截）：给进度那一句估叠图比要多久，只数不渲。
    这一项关着、不到两个框有图回空。CAD 照画好的那份数（`cad_pages.pdf_of`：核对开跑时已经画过，这里直接拿）。"""
    from bll.check import cad_pages

    params = params_of(cfg)
    if not params["enabled"]:
        return []
    out = []
    for box in boxes or []:
        n = 0
        for bf in picture_files(box):
            fmt = str(getattr(bf, "fmt", "") or "")
            try:
                if fmt == "image":
                    n += 1
                elif cad_pages.is_cad(fmt):
                    n += cad_pages.pdf_of(bf.path).pages or 1
                else:
                    n += _pdf_count(str(bf.path))
            except Exception:  # noqa: BLE001 - 只为估时间，数不出按一页
                n += 1
        if n:
            out.append(min(n, int(params["max_pages"])))
    return out if len(out) >= 2 else []


def _pdf_count(path: str) -> int:
    import pypdfium2 as pdfium

    from bll import pdfium_guard

    doc = None
    try:
        with pdfium_guard.held():
            doc = pdfium.PdfDocument(str(path))
            return len(doc)
    finally:
        if doc is not None:
            with pdfium_guard.held():
                pdfium_guard.close_quietly(doc)


# ---------------------------------------------------------------- 读成灰度图

@dataclass
class Page:
    """一页图。`gray` 是原样（或渲染出来）的灰度图；`unit` / `per_px`：`gray` 上一个像素是原件上多少（图片「px」1.0，
    PDF「pt」1/渲染倍数）——点亮那一块要换回原件坐标（预览里图片按像素、PDF 按点摆）。"""

    path: str
    name: str
    index: int
    pages: int
    gray: object
    per_px: float = 1.0
    unit: str = "px"
    why: str = ""
    #: CAD 图纸画成的那一页是哪张小图（「图号 图名」，`to_pdf` 给的）：CAD 在预览里点不亮，人照它去 CAD 里找
    title: str = ""

    @property
    def label(self) -> str:
        return (f"「{self.name}」" + (f"第 {self.index + 1} 页" if self.pages > 1 else "")
                + (f"（{self.title}）" if self.title and self.pages > 1 else ""))


def _image_gray(path: str):
    """照预览那样摆正（EXIF）再转灰度。中文路径：PIL 认（铁律 7 说的是 cv2.imread）。"""
    import numpy as np
    from PIL import Image, ImageOps

    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
            bg.alpha_composite(im)
            im = bg
        return np.array(im.convert("L"))


def _pdf_pages(path: str, max_pages: int, max_side: int) -> tuple[list, int]:
    """渲 PDF 前几页 → [(灰度图, 每像素几点)]、一共几页。照人看到的方向（pdfium 照 /Rotate 渲，同预览）。"""
    import numpy as np
    import pypdfium2 as pdfium

    from bll import pdfium_guard

    out = []
    doc = None
    try:
        with pdfium_guard.held():
            doc = pdfium.PdfDocument(str(path))
            total = len(doc)
        for i in range(min(total, max_pages)):
            page = None
            try:
                with pdfium_guard.held():
                    page = doc[i]
                    w, h = page.get_size()
                scale = float(max_side) / max(float(w), float(h), 1.0)
                pil = pdfium_guard.render_pil(page, scale=scale)     # 分步渲染，自己按段拿锁
            finally:
                if page is not None:
                    with pdfium_guard.held():
                        pdfium_guard.close_quietly(page)
            out.append((np.array(pil.convert("L")), 1.0 / scale))
    finally:
        if doc is not None:
            with pdfium_guard.held():
                pdfium_guard.close_quietly(doc)
    return out, total


def load_pages(bf, *, max_pages: int, max_side: int, should_stop=None) -> list[Page]:
    """一份图 → 几页灰度图。读不出的回一页空图、`why` 里是原因（如实说，不丢）。
    DWG / DXF 先画成 PDF（`cad_pages.pdf_of`，画过的直接拿），再照 PDF 渲；每页带上它是哪张小图。"""
    from bll.check import cad_pages

    path = str(getattr(bf, "path", "") or "")
    name = str(getattr(bf, "name", "") or "") or Path(path).name
    fmt = str(getattr(bf, "fmt", "") or "")
    try:
        if fmt == "image":
            return [Page(path=path, name=name, index=0, pages=1, gray=_image_gray(path))]
        titles: list = []
        src = path
        if cad_pages.is_cad(fmt):
            cad = cad_pages.pdf_of(path, should_stop=should_stop)
            if not cad.ok:
                return [Page(path=path, name=name, index=0, pages=1, gray=None,
                             why="：" + (cad.note or "没画成图").rstrip("。"))]
            src, titles = cad.path, cad.titles
        got, total = _pdf_pages(src, max_pages, max_side)
        return [Page(path=path, name=name, index=i, pages=total, gray=g, per_px=k, unit="pt",
                     title=str(titles[i]) if i < len(titles) else "")
                for i, (g, k) in enumerate(got)]
    except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
        print(f"[picture_diff] 读 {path} 出错: {exc!r}", file=sys.stderr, flush=True)
        return [Page(path=path, name=name, index=0, pages=1, gray=None, why="这份图打不开")]


# ---------------------------------------------------------------- 缩放

def work_scale(gray, params: dict) -> float:
    """范本那一页缩放多少倍去比：长边不超过 `work_side`，不放大。"""
    h, w = gray.shape[:2]
    return min(1.0, float(params["work_side"]) / float(max(h, w, 1)))


def _resize(gray, scale: float):
    import cv2

    if abs(scale - 1.0) < 1e-3:
        return gray
    h, w = gray.shape[:2]
    interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_CUBIC
    return cv2.resize(gray, (max(1, int(round(w * scale))), max(1, int(round(h * scale)))), interpolation=interp)


# ---------------------------------------------------------------- 对齐

@dataclass
class _Feats:
    kp: list
    desc: object
    scale: float            # 特征点坐标 = 原图坐标 × scale


def _features(gray, side: int, nfeatures: int = 6000) -> _Feats | None:
    import cv2

    h, w = gray.shape[:2]
    scale = min(1.0, float(side) / max(h, w, 1))
    small = _resize(gray, scale)
    det = cv2.SIFT_create(nfeatures=nfeatures)
    kp, desc = det.detectAndCompute(small, None)
    if desc is None or len(kp) < 8:
        return None
    return _Feats(kp=kp, desc=desc, scale=scale)


#: 相似变换（平移、旋转、缩放）对上的点不少于透视的这么多，就用相似变换
_SIMILAR_ENOUGH = 0.85


def _homography(fa: _Feats, fb: _Feats, min_inliers: int):
    """b 的原图坐标 → a 的原图坐标的 3×3 变换；对不上回 (None, 对上的点数)。先试相似变换，不够才用透视（见文件头）。
    回的第三项：是不是透视（精对齐按它选 ECC 的变换种类）。"""
    import cv2
    import numpy as np

    pairs = cv2.BFMatcher(cv2.NORM_L2).knnMatch(fb.desc, fa.desc, k=2)
    good = [m for m, n in (p for p in pairs if len(p) == 2) if m.distance < 0.75 * n.distance]
    if len(good) < min_inliers:
        return None, len(good), False
    src = np.float32([fb.kp[m.queryIdx].pt for m in good]).reshape(-1, 1, 2) / fb.scale
    dst = np.float32([fa.kp[m.trainIdx].pt for m in good]).reshape(-1, 1, 2) / fa.scale
    thr = 3.0 / fa.scale
    H, mask = cv2.findHomography(src, dst, cv2.RANSAC, thr)
    A, amask = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=thr)
    h_inl = int(mask.sum()) if H is not None and mask is not None else 0
    a_inl = int(amask.sum()) if A is not None and amask is not None else 0
    if a_inl and a_inl >= _SIMILAR_ENOUGH * h_inl:
        M, inl, persp = np.vstack([np.asarray(A, float), [0.0, 0.0, 1.0]]), a_inl, False
    elif h_inl:
        M, inl, persp = np.asarray(H, float), h_inl, True
    else:
        return None, 0, False
    if inl < min_inliers or inl < 0.25 * len(good) or not _sane(M):
        return None, inl, False
    return M, inl, persp


def _refine(work_a, src_b, H_b, persp: bool):
    """整张图的灰度 ECC 精对齐（`H_b`：src_b → work_a）。收不拢、挪得离谱就照特征点那一版。"""
    import cv2
    import numpy as np

    try:
        inv = np.linalg.inv(np.asarray(H_b, float))
        ta = cv2.GaussianBlur(work_a, (0, 0), 1.5).astype(np.float32)
        tb = cv2.GaussianBlur(src_b, (0, 0), 1.5).astype(np.float32)
        motion = cv2.MOTION_HOMOGRAPHY if persp else cv2.MOTION_AFFINE
        warp = (inv if persp else inv[:2]).astype(np.float32)
        cc, warp = cv2.findTransformECC(ta, tb, warp, motion,
                                        (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 60, 1e-6), None, 5)
    except (cv2.error, np.linalg.LinAlgError) as exc:
        print(f"[picture_diff] 精对齐没收拢：{exc!r}", file=sys.stderr, flush=True)
        return H_b
    full = np.asarray(warp, float) if persp else np.vstack([np.asarray(warp, float), [0.0, 0.0, 1.0]])
    try:
        refined = np.linalg.inv(full)
    except np.linalg.LinAlgError:
        return H_b
    h, w = work_a.shape[:2]
    corners = np.float32([[0, 0], [w, 0], [0, h], [w, h]]).reshape(-1, 1, 2)
    # 精对齐把四个角挪了一个字以上（几十个像素）：多半是收错了地方，照特征点那一版
    a0 = cv2.perspectiveTransform(corners, np.linalg.inv(np.asarray(H_b, float)))
    a1 = cv2.perspectiveTransform(corners, full)
    if cc < 0.3 or float(np.abs(a0 - a1).max()) > 0.02 * max(h, w):
        return H_b
    return refined


def _sane(H) -> bool:
    """单应别太离谱：不翻面、缩放在 0.1～10 倍之间、透视不大（拍歪的照片有一点，翻过来的不算）。"""
    import numpy as np

    a = np.asarray(H, float)
    det = a[0, 0] * a[1, 1] - a[0, 1] * a[1, 0]
    if not (0.01 < det < 100):
        return False
    return abs(a[2, 0]) < 0.01 and abs(a[2, 1]) < 0.01


def pair_pages(left: list[Page], right: list[Page], min_inliers: int) -> tuple[list, list, list]:
    """几页对几页：两两试对齐，互为最好的那一对配上。回 (配上的 [(范本页, 被查页)], 范本没配上的, 被查没配上的)。"""
    la = [(p, _features(p.gray, _PAIR_SIDE, 2500)) if p.gray is not None else (p, None) for p in left]
    rb = [(p, _features(p.gray, _PAIR_SIDE, 2500)) if p.gray is not None else (p, None) for p in right]
    score: dict = {}
    for i, (_pa, fa) in enumerate(la):
        for j, (_pb, fb) in enumerate(rb):
            if fa is None or fb is None:
                continue
            H, inl, _persp = _homography(fa, fb, max(8, min_inliers // 2))
            if H is not None:
                score[(i, j)] = inl
    pairs, used_a, used_b = [], set(), set()
    for (i, j), _s in sorted(score.items(), key=lambda kv: -kv[1]):
        if i in used_a or j in used_b:
            continue
        best_i = max((s, ii) for (ii, jj), s in score.items() if jj == j)[1]
        best_j = max((s, jj) for (ii, jj), s in score.items() if ii == i)[1]
        if best_i == i and best_j == j:
            pairs.append((left[i], right[j]))
            used_a.add(i)
            used_b.add(j)
    return (pairs, [p for k, p in enumerate(left) if k not in used_a],
            [p for k, p in enumerate(right) if k not in used_b])


# ---------------------------------------------------------------- 逐处比

@dataclass
class Spot:
    """一处不一样（范本那一页缩放后的坐标）。`strength`：不一样的像素点数；`worst`：最低的相关；
    `strong`：像素点够 `strong_px`、相关低到 `strong_ncc`（读不成字、字一样也照报）。"""

    x: int
    y: int
    w: int
    h: int
    strength: float
    worst: float
    strong: bool = False
    text_a: str = ""
    text_b: str = ""
    read: bool = False


@dataclass
class PairDiff:
    """一对图比完的样子。`H`：被查那页原图 → 范本那页缩放后（`scale`）坐标。"""

    a: Page
    b: Page
    scale: float = 1.0
    H: object = None
    spots: list = field(default_factory=list)
    #: 不一样的像素占两张图上有东西的地方多少
    share: float = 0.0
    cover: float = 0.0
    #: 哪一张少了一截：[(少了的那一张 "a" / "b", 哪一边, 占边长多少)]（`_edge_gaps`）
    gaps: list = field(default_factory=list)
    why: str = ""
    #: 读字用：范本缩放后、被查摆好之后的两张图（只在这一趟里留着）
    work_a: object = None
    work_b: object = None


def _box(x, k: int):
    import cv2

    return cv2.boxFilter(x, cv2.CV_32F, (k, k), normalize=True, borderType=cv2.BORDER_REPLICATE)


def _best_ncc(x, y, patch: int, shift: int):
    """x 的每一小块（以每个像素为中心）在 y 里错开 ±shift 找最像的。回 (最好的相关, x 那一块的方差)。"""
    import numpy as np

    mx = _box(x, patch)
    vx = _box(x * x, patch) - mx * mx
    best = np.full(x.shape, -1.0, np.float32)
    h, w = x.shape
    pad = shift
    yp = np.pad(y, pad, mode="edge")
    for dy in range(-shift, shift + 1):
        for dx in range(-shift, shift + 1):
            ys = yp[pad + dy:pad + dy + h, pad + dx:pad + dx + w]
            my = _box(ys, patch)
            vy = _box(ys * ys, patch) - my * my
            cxy = _box(x * ys, patch) - mx * my
            ncc = cxy / np.sqrt(np.maximum(vx * vy, 1e-6))
            ncc[vy < _INK_VAR * 0.3] = 0.0            # 对面那一块是白纸：算没找着
            np.maximum(best, ncc, out=best)
    return best, vx


def spots(work_a, work_b, valid, params: dict) -> tuple[list[Spot], float]:
    """两张摆好的图（同样大小）→ (不一样的那几处, 不一样的像素占两张图上有东西的地方多少)。`valid`：被查那张盖得住的地方。"""
    import cv2
    import numpy as np

    patch, shift, sigma = _PATCH, _SHIFT, _BLUR
    fa = cv2.GaussianBlur(work_a.astype(np.float32), (0, 0), sigma)
    fb = cv2.GaussianBlur(work_b.astype(np.float32), (0, 0), sigma)
    ok = cv2.erode(valid.astype(np.uint8), np.ones((patch + 2 * shift, patch + 2 * shift), np.uint8)) > 0
    ba, va = _best_ncc(fa, fb, patch, shift)
    bb, vb = _best_ncc(fb, fa, patch, shift)
    thr = float(params["ncc"])
    ink_a, ink_b = va >= _INK_VAR, vb >= _INK_VAR
    fail_a = ink_a & (ba < thr) & ok
    fail_b = ink_b & (bb < thr) & ok
    k = cv2.getStructuringElement(cv2.MORPH_RECT, (2 * shift + 1, 2 * shift + 1))
    near_a = cv2.dilate(fail_a.astype(np.uint8), k) > 0
    near_b = cv2.dilate(fail_b.astype(np.uint8), k) > 0
    blank_a = ~(cv2.dilate(ink_a.astype(np.uint8), k) > 0)
    blank_b = ~(cv2.dilate(ink_b.astype(np.uint8), k) > 0)
    # 两边都对不上才算（见文件头第 2 条）；一边是白纸的照算
    diff = (fail_a & (near_b | blank_b)) | (fail_b & (near_a | blank_a))
    if not diff.any():
        return [], 0.0
    share = float(diff.sum()) / max(1.0, float(((ink_a | ink_b) & ok).sum()))
    grp = cv2.dilate(diff.astype(np.uint8), np.ones((patch, patch), np.uint8))
    n, _lab, stats, _c = cv2.connectedComponentsWithStats(grp, connectivity=8)
    out: list[Spot] = []
    for i in range(1, n):
        x, y, w, h, _area = (int(v) for v in stats[i])
        sub = diff[y:y + h, x:x + w]
        px = float(sub.sum())
        worst = 1.0
        for best, fail in ((ba, fail_a), (bb, fail_b)):
            f = fail[y:y + h, x:x + w]
            if f.any():
                worst = min(worst, float(best[y:y + h, x:x + w][f].min()))
        out.append(Spot(x=x, y=y, w=w, h=h, strength=px, worst=round(worst, 2),
                        strong=px >= float(params["strong_px"]) and worst <= float(params["strong_ncc"])))
    out.sort(key=lambda s: -s.strength)
    return out, share


def compare_pair(a: Page, b: Page, params: dict) -> PairDiff:
    """一对页：缩放、对齐、逐处比。对不上位置的回 `why`。"""
    import cv2
    import numpy as np

    res = PairDiff(a=a, b=b)
    scale = work_scale(a.gray, params)
    work_a = _resize(a.gray, scale)
    res.scale = scale
    # 范本那页的特征点就在缩放后的图上找（坐标即 work_a 坐标）；被查那页缩到同样大小去找（假定两张画的是同一片范围）
    fa = _features(work_a, max(work_a.shape))
    fb = _features(b.gray, max(work_a.shape))
    if fa is None or fb is None:
        res.why = "图上没有可以对位置的东西"
        return res
    H, _inl, persp = _homography(fa, fb, int(params["min_inliers"]))
    if H is None:
        res.why = "两张对不上位置"
        return res
    h, w = work_a.shape
    # 被查那张比范本缩放后清楚得多（高清扫描对截图）：先按面积缩到差不多大再摆，摆的时候只做线性插值不出锯齿
    pre = float(np.sqrt(abs(np.linalg.det(np.asarray(H, float)[:2, :2]))))
    src_b, H_b = b.gray, np.asarray(H, float)
    if pre < 0.8:
        src_b = _resize(b.gray, pre)
        H_b = H_b @ np.diag([1.0 / pre, 1.0 / pre, 1.0])
    H_b = _refine(work_a, src_b, H_b, persp)
    work_b = cv2.warpPerspective(src_b, H_b, (w, h), flags=cv2.INTER_LINEAR, borderValue=255)
    valid = cv2.warpPerspective(np.full(src_b.shape, 255, np.uint8), H_b, (w, h), flags=cv2.INTER_NEAREST,
                                borderValue=0) > 0
    res.cover = round(float(valid.mean()), 3)
    if res.cover < _MIN_COVER:
        res.why = "被查那张只盖得住范本那张的一小半"
        return res
    # 被查原图 → 范本缩放后（点亮那一块要倒回去）
    res.H = H_b @ np.diag([pre, pre, 1.0]) if pre < 0.8 else H_b
    res.work_a, res.work_b = work_a, work_b
    res.spots, res.share = spots(work_a, work_b, valid, params)
    # 哪一张少了一截：被查那张盖不住范本那张的边（范本那一截上有东西）= 被查那张少了；范本那张的框摆到被查那张上、
    # 被查那张框外还有东西 = 范本那张少了
    res.gaps = [("b", e, s) for e, s in _edge_gaps(valid, work_a)]
    bh, bw = b.gray.shape[:2]
    in_b = cv2.warpPerspective(np.full(work_a.shape, 255, np.uint8), np.linalg.inv(np.asarray(res.H, float)),
                               (bw, bh), flags=cv2.INTER_NEAREST, borderValue=0) > 0
    res.gaps += [("a", e, s) for e, s in _edge_gaps(in_b, b.gray)]
    return res


def _edge_gaps(mask, gray) -> list[tuple[str, float]]:
    """`mask`（另一张盖得住的地方）四条边上盖不住的那一条有多宽，`gray` 那一条上有东西的才算。回 [(哪一边, 占边长多少)]。"""
    import numpy as np

    h, w = mask.shape[:2]
    rows = mask.mean(axis=1) >= 0.5
    cols = mask.mean(axis=0) >= 0.5
    if not rows.any() or not cols.any():
        return []

    def run(flags) -> int:
        """开头连着几格盖不住。"""
        hit = np.flatnonzero(flags)
        return int(hit[0]) if hit.size else len(flags)

    strips = {"top": (run(rows), h, (slice(0, run(rows)), slice(None))),
              "bottom": (run(rows[::-1]), h, (slice(h - run(rows[::-1]), h), slice(None))),
              "left": (run(cols), w, (slice(None), slice(0, run(cols)))),
              "right": (run(cols[::-1]), w, (slice(None), slice(w - run(cols[::-1]), w)))}
    out = []
    for edge, (n, side, where) in strips.items():
        if n < max(3, _GAP_SHARE * side):
            continue
        if int(np.count_nonzero(gray[where] < _INK_DARK)) >= _INK_MIN_PX:
            out.append((edge, round(n / float(side), 3)))
    return out


# ---------------------------------------------------------------- 读字

def _read_box(s: Spot, w: int, h: int) -> tuple[int, int, int, int]:
    px, py = _READ_PAD
    return (max(0, s.x - px), max(0, s.y - py), min(w, s.x + s.w + px), min(h, s.y + s.h + py))


def read_spots(res: PairDiff, read) -> str:
    """不一样的那几处两边各裁一块交给 `read` 读字，读出来的记在每一处上。回没读成的原因（读成了回空串）。"""
    import numpy as np

    todo = res.spots[:_READ_MAX]
    if not todo or read is None or res.work_a is None:
        return ""
    h, w = res.work_a.shape
    canvas = np.vstack([res.work_a, res.work_b])
    rgb = np.dstack([canvas, canvas, canvas])
    boxes, turns = [], []
    for s in todo:
        x0, y0, x1, y1 = _read_box(s, w, h)
        turn = 90 if (y1 - y0) > _TALL * (x1 - x0) else 0
        boxes.append((x0, y0, x1, y1))
        turns.append(turn)
    boxes += [(x0, y0 + h, x1, y1 + h) for x0, y0, x1, y1 in boxes]
    turns += turns
    try:
        texts, why = read(rgb, boxes, turns)
    except Exception as exc:  # noqa: BLE001 - 读字是附加的一步，坏了照样报位置
        print(f"[picture_diff] 读字出错: {exc!r}", file=sys.stderr, flush=True)
        return "读字出错了"
    n = len(todo)
    for k, s in enumerate(todo):
        if k in (texts or {}) and n + k in (texts or {}):
            s.text_a, s.text_b, s.read = str(texts[k] or ""), str(texts[n + k] or ""), True
    return "" if any(s.read for s in todo) else (why or "没读出字")


def norm_text(text: str) -> str:
    """比读出来的字用：全角半角归一、去空白、去清单图那几个记号（「#」= 不是字、开头的 ~ ^ |）。"""
    t = unicodedata.normalize("NFKC", str(text or ""))
    t = "".join(t.split())
    t = t.lstrip("~^|")
    return "" if t.strip("#") == "" else t


# ---------------------------------------------------------------- 报告

def _pos(s: Spot, w: int, h: int) -> str:
    """一处在图上哪一块（九宫格：左上角、上方居中、右上角、左侧居中、正中、右侧居中、左下角、下方居中、右下角）。"""
    cx, cy = (s.x + s.w / 2) / max(w, 1), (s.y + s.h / 2) / max(h, 1)
    col = "左" if cx < 1 / 3 else ("右" if cx > 2 / 3 else "")
    row = "上" if cy < 1 / 3 else ("下" if cy > 2 / 3 else "")
    if not col and not row:
        return "正中"
    if not row:
        return f"{col}侧居中"
    if not col:
        return f"{row}方居中"
    return f"{col}{row}角"


def _where(p: Page, pos: str = "") -> str:
    """出处（`present._split_plain` 认「图纸「路径」/…」这一种）：被查那一半单独存 `at_where`。"""
    page = f"第 {p.index + 1} 页" + (f"（{p.title}）" if p.title else "")      # CAD 带上是哪张小图（预览里点不亮，照它去 CAD 里找）
    parts = [f"图纸「{p.path}」"] + ([page] if p.pages > 1 else []) + ([pos] if pos else [])
    return "/".join(parts)


def _area_on_b(res: PairDiff, s: Spot) -> list:
    """这一处在被查那一页原件上的矩形 [页(0 起), x, y, 宽, 高]（图片按像素、PDF 按点）。算不出回空。"""
    import cv2
    import numpy as np

    try:
        inv = np.linalg.inv(np.asarray(res.H, float))
    except Exception:  # noqa: BLE001
        return []
    pts = np.float32([[s.x, s.y], [s.x + s.w, s.y], [s.x, s.y + s.h], [s.x + s.w, s.y + s.h]]).reshape(-1, 1, 2)
    got = cv2.perspectiveTransform(pts, inv).reshape(-1, 2)
    x0, y0 = got.min(axis=0)
    x1, y1 = got.max(axis=0)
    k = float(res.b.per_px)
    pad = 3.0 / max(res.scale, 1e-6) * k
    return [int(res.b.index), round(float(x0) * k - pad, 1), round(float(y0) * k - pad, 1),
            round(float(x1 - x0) * k + 2 * pad, 1), round(float(y1 - y0) * k + 2 * pad, 1)]


def findings_of(res: PairDiff, la: str, lb: str, params: dict) -> tuple[list[CheckFinding], dict]:
    """一对图比完 → 发现与计数（{报了几处, 细小没报几处, 没读成的细小几处}）。"""
    h, w = res.work_a.shape if res.work_a is not None else (1, 1)
    sev = str(params["severity"])
    out: list[CheckFinding] = []
    told = {"reported": 0, "same": 0, "unread": 0, "omitted": 0}
    unread_weak: list[Spot] = []
    cap = int(params["max_report"])
    for s in res.spots:
        ta, tb = norm_text(s.text_a), norm_text(s.text_b)
        pos = _pos(s, w, h)
        at = (f"第 {res.a.index + 1} 页" if res.a.pages > 1 else "") + pos
        if s.read and ta != tb:
            if ta and tb:
                msg = f"{at}那一处对不上：{la} 是「{ta}」，{lb} 是「{tb}」"
            elif ta:
                msg = f"{at}那一处对不上：{la} 写着「{ta}」，{lb} 那里没有这几个字"
            else:
                msg = f"{at}那一处对不上：{lb} 多了「{tb}」"
            exp, act = ta or "未提供", tb or "未提供"
        elif s.read and ta:
            told["same"] += 1             # 字一样：不管多明显都不报（见文件头第 4 条）
            continue
        elif s.strong:
            msg = f"{at}那一处图形不一样"
            exp, act = la, lb
        elif s.read:
            told["same"] += 1
            continue
        else:
            unread_weak.append(s)
            continue
        if len(out) >= cap:
            told["omitted"] += 1
            continue
        out.append(CheckFinding(
            rule_id=RULE_ID, severity=sev, message=msg, expected=exp, actual=act,
            where=f"{_where(res.a, pos)}　对　{_where(res.b, pos)}",
            source_file=res.b.path, source_kind="drawing", at_where=_where(res.b, pos),
            area=_area_on_b(res, s), aspects=["drawing"]))
        told["reported"] += 1
    if unread_weak:
        told["unread"] = len(unread_weak)
        first = unread_weak[0]
        out.append(CheckFinding(
            rule_id=RULE_ID, severity="info",
            message=f"另有 {len(unread_weak)} 处细小出入，这一次没读出字",
            expected="", actual="未提供",
            where=f"{_where(res.a, _pos(first, w, h))}　对　{_where(res.b, _pos(first, w, h))}",
            source_file=res.b.path, source_kind="drawing", at_where=_where(res.b, _pos(first, w, h)),
            area=_area_on_b(res, first), aspects=["drawing"]))
    if told["omitted"]:
        out.append(CheckFinding(
            rule_id=RULE_ID, severity="info",
            message=f"还有 {told['omitted']} 处不一样没列出来（只列了前 {cap} 处）",
            expected="", actual="未提供", where=f"{_where(res.a)}　对　{_where(res.b)}",
            source_file=res.b.path, source_kind="drawing", aspects=["drawing"]))
    for short, edge, share in res.gaps:
        cut, other = (res.b, res.a) if short == "b" else (res.a, res.b)
        lc, lo = (lb, la) if short == "b" else (la, lb)
        side, dim = _EDGE_ZH[edge]
        out.append(CheckFinding(
            rule_id=RULE_ID, severity="info",
            message=f"{lc}{cut.label}{side}比{lo}{other.label}少了一截（约占{dim} {max(1, round(share * 100))}%），那一截没比",
            expected="", actual="未提供", where=f"{_where(res.a)}　对　{_where(res.b)}",
            source_file=res.b.path, source_kind="drawing", aspects=["drawing"]))
    return out, told


def _facts_of(res: PairDiff, la: str, lb: str, found: list[CheckFinding], told: dict) -> dict:
    """一对图比出来的事实：只给 AI 核对的模型看（`ai_review.render_boxes` 接在被查那张抄出来的字后面），不上屏。
    已经写进报告的照报告的话列一遍（模型不再写），再说程序量出来、没写进报告的——「别处叠起来都对得上」就是
    「只改了数字、图没跟着动」「改了图、版本栏没跟着改」的依据（见文件头「教给明言大脑的那一半」）。"""
    a, b = f"{la}{res.a.label}", f"{lb}{res.b.label}"
    lines = [f"【程序叠图比出来的】{a}与{b}叠起来对上了位置，是同一张图。"]
    if found:
        lines.append("下面这几条程序已经写进报告了：")
        lines += [f"- {f.message}" for f in found]
    lines.append("程序量出来、没写进报告的：")
    if told.get("same"):
        lines.append(f"- 另有 {told['same']} 处出入两边读出来的字一样（清晰度不同），不算改动")
    lines.append("- " + ("除了上面这几处，" if found else "")
                 + "两张图叠起来别处都对得上：线条、孔、尺寸界线、标题栏都在原来的位置，字也一样")
    # 给「改了图，版本没跟着换」用（`ai_review._revision_findings`）：改了的几处两边各读出什么；看不出改了什么字的几处
    # （图形不一样、没读成字、范本那张少了一截而被查那张那一截上有东西）算「看不全」——那几处可能正是版本栏，不下结论
    changed, blind = [], 0
    for s in res.spots:
        ta, tb = norm_text(s.text_a), norm_text(s.text_b)
        if s.read and ta != tb:
            changed.append([ta, tb])
        elif not (s.read and ta) and (s.strong or not s.read):
            blind += 1
    blind += sum(1 for short, _e, _s in res.gaps if short == "a")
    return {"a": res.a.path, "b": res.b.path, "a_label": a, "b_label": b, "spotwise": True, "lines": lines,
            "changed": changed, "blind": blind}


# ---------------------------------------------------------------- 一趟

#: 比过的一对框（按两边每一份图的「路径 + 大小 + 改动时间」与参数记）：核对页每改一次框都要重跑整趟，
#: 图没变不再读、不再对齐、不再问模型。读字没成的那一趟不记（原因下一次可能就没了：模型这次用不上）
_MEMO: "OrderedDict[tuple, tuple]" = OrderedDict()
_MEMO_MAX = 8
_MEMO_LOCK = threading.Lock()


def clear_memo() -> None:
    with _MEMO_LOCK:
        _MEMO.clear()


def _file_sig(path: str) -> tuple:
    try:
        st = os.stat(path)
    except OSError:
        return (path,)
    return (os.path.normcase(os.path.abspath(path)), int(st.st_size), int(st.st_mtime_ns))


def _stopped(should_stop) -> bool:
    try:
        return bool(should_stop and should_stop())
    except Exception:  # noqa: BLE001 - 问不出就当没停
        return False


def compare_pictures(boxes, cfg: dict | None = None, *, tally: dict | None = None,
                     read=None, should_stop=None, compared_paths: set | None = None,
                     facts: list | None = None) -> tuple[list[CheckFinding], list[str]]:
    """各框两两比图（编号小的那框当范本）。回 (发现, 这一趟真比过的规则 id)。

    `read(清单图 RGB, [(x0, y0, x1, y1)], [顺时针转几度]) -> ({第几块: 字}, 没读成的原因)`：读字的那一步，
    不给就不读（只按像素报明显的几处、细小的收成一条）。
    只有一个框有图：不跑、不报（「图纸 × 料单」是最常见的一组，那里本来就没得叠）。
    `should_stop`：按了停止，没比的那几对不再比（不算比过）。
    `compared_paths`：给一个集合，真叠起来比过的那几份图的路径加进去（调用方拿它让这几份抄出来的表别再按普通表格比）。
    `facts`：给一个列表，每比过一对图加一份事实（`_facts_of`：两边的路径、名字、逐处比了没有、给模型看的那几句）。"""
    params = params_of(cfg)
    if not params["enabled"]:
        return [], []
    withs = [(b, picture_files(b)) for b in boxes]
    withs = [(b, fs) for b, fs in withs if fs]
    if len(withs) < 2:
        return [], []
    loaded: dict = {}
    #: 每个框里超了页数上限没比全的：(名字, 路径, 比了几页, 一共几页 | None = 没打开)
    cut: dict = {}

    def pages_of(box, files) -> list[Page]:
        key = id(box)
        if key not in loaded:
            pages: list[Page] = []
            cut[key] = []
            for bf in files:
                path = str(getattr(bf, "path", "") or "")
                name = str(getattr(bf, "name", "") or "") or Path(path).name
                left = int(params["max_pages"]) - len(pages)
                if left <= 0:
                    cut[key].append((name, path, 0, None))
                    continue
                got = load_pages(bf, max_pages=left, max_side=int(params["work_side"]), should_stop=should_stop)
                pages.extend(got)
                total = got[0].pages if got and got[0].gray is not None else 0
                if total > len(got):
                    cut[key].append((name, path, len(got), total))
            loaded[key] = pages
        return loaded[key]

    def cut_said(box, label: str, pair: str) -> list[CheckFinding]:
        """超了一个框的页数上限、没比全的那几份如实说（2026-12-14 接 CAD 时补：原先后面的页悄悄不比，报告里一句没有）。"""
        cap = int(params["max_pages"])
        out_: list[CheckFinding] = []
        for name, path, n, total in cut.get(id(box)) or ():
            if total is None:
                msg = f"{label}「{name}」没进图纸逐处比对：一个框最多比 {cap} 页，前面几份已经占满。"
            else:
                msg = f"{label}「{name}」一共 {total} 页，图纸逐处比对只比了前 {n} 页（一个框最多比 {cap} 页）。"
            out_.append(CheckFinding(rule_id="box-nothing-to-compare", severity="info", message=msg,
                                     actual="未提供", where=pair, source_file=path, aspects=["drawing"]))
        return out_

    out: list[CheckFinding] = []
    ran = False
    psig = tuple(sorted((k, str(v)) for k, v in params.items()))
    for i in range(len(withs)):
        for j in range(i + 1, len(withs)):
            if _stopped(should_stop):
                return out, ([RULE_ID] if ran else [])
            (box_a, files_a), (box_b, files_b) = withs[i], withs[j]
            la = str(getattr(box_a, "label", "") or "范本")
            lb = str(getattr(box_b, "label", "") or "被查")
            key = (la, tuple(_file_sig(f.path) for f in files_a), lb, tuple(_file_sig(f.path) for f in files_b),
                   psig, read is not None)
            with _MEMO_LOCK:
                hit = _MEMO.get(key)
                if hit is not None:
                    _MEMO.move_to_end(key)
                    hit = copy.deepcopy(hit)
            if hit is None:
                found, note, did, read_why = _compare_boxes(
                    la, pages_of(box_a, files_a), lb, pages_of(box_b, files_b), params, read, should_stop)
                found = found + cut_said(box_a, la, f"{la} × {lb}") + cut_said(box_b, lb, f"{la} × {lb}")
                if not read_why and not _stopped(should_stop):
                    with _MEMO_LOCK:
                        _MEMO[key] = copy.deepcopy((found, note, did, read_why))
                        _MEMO.move_to_end(key)
                        while len(_MEMO) > _MEMO_MAX:
                            _MEMO.popitem(last=False)
            else:
                found, note, did, _why = hit
            # 一个框在几对里都出现（三个框以上），它「没比全」那一句只说一遍
            said = {f.message for f in out if f.rule_id == "box-nothing-to-compare"}
            out.extend(f for f in found if f.rule_id != "box-nothing-to-compare" or f.message not in said)
            if facts is not None:
                facts.extend(note.get("facts") or ())
            if did:
                ran = True
                _tally(tally, note)
                if compared_paths is not None:
                    compared_paths.update(note.get("paths") or ())
    return out, ([RULE_ID] if ran else [])


def _tally(tally: dict | None, note: dict) -> None:
    """一对框的计数加进这一趟的口袋（报告「对上了」「其余」那几行照它说）。"""
    if tally is None:
        return
    cur = tally.get(RULE_ID) or {"compared": 0, "skipped": 0, "unit": UNIT, "note": ""}
    cur["compared"] = int(cur.get("compared") or 0) + int(note.get("compared") or 0)
    cur["skipped"] = int(cur.get("skipped") or 0) + int(note.get("skipped") or 0)
    cur["unit"] = UNIT
    cur["note"] = "；".join(x for x in (str(cur.get("note") or ""), str(note.get("note") or "")) if x)
    tally[RULE_ID] = cur


def _compare_boxes(la: str, pages_a: list[Page], lb: str, pages_b: list[Page], params: dict,
                   read, should_stop=None) -> tuple[list[CheckFinding], dict, bool, str]:
    """一对框：配对、逐对比、读字。回 (发现, 计数, 比过没有, 读字没成的原因)。"""
    pair = f"{la} × {lb}"
    out: list[CheckFinding] = []
    for p in [p for p in pages_a + pages_b if p.gray is None]:
        out.append(CheckFinding(rule_id="box-nothing-to-compare", severity="info",
                                message=f"{p.label}{p.why}，图纸逐处比对没比它。", actual="未提供",
                                where=pair, source_file=p.path, aspects=["drawing"]))
    good_a = [p for p in pages_a if p.gray is not None]
    good_b = [p for p in pages_b if p.gray is not None]
    pairs, lone_a, lone_b = pair_pages(good_a, good_b, int(params["min_inliers"]))
    compared = 0
    notes: list[str] = []
    paths: list[str] = []
    facts: list[dict] = []
    read_why = ""
    for pa, pb in pairs:
        if _stopped(should_stop):
            break
        res = compare_pair(pa, pb, params)
        if res.why:
            lone_a.append(pa)
            lone_b.append(pb)
            continue
        if len(res.spots) > int(params["max_spots"]) or res.share > float(params["max_diff_share"]):
            msg = f"{pa.label}与{pb.label}对上了位置，但有 {len(res.spots)} 处不一样，不像同一张图改了几处，没逐处列"
            found = [CheckFinding(
                rule_id=RULE_ID, severity=str(params["severity"]), message=msg,
                expected=la, actual=lb, where=f"{_where(pa)}　对　{_where(pb)}",
                source_file=pb.path, source_kind="drawing", aspects=["drawing"])]
            told = {"same": 0}
            # 不像同一张图：两张抄出来的字照旧都给模型看（它们本来就是两张图），只告诉它程序比到哪一步
            facts.append({"a": pa.path, "b": pb.path, "a_label": f"{la}{pa.label}", "b_label": f"{lb}{pb.label}",
                          "spotwise": False,
                          "lines": [f"【程序叠图比出来的】{la}{pa.label}与{lb}{pb.label}对上了位置，但有 {len(res.spots)} 处"
                                    "不一样，不像同一张图改了几处，程序没逐处比。"]})
        else:
            why = read_spots(res, read) if read is not None else ""
            read_why = read_why or why
            found, told = findings_of(res, la, lb, params)
            facts.append(_facts_of(res, la, lb, found, told))
        res.work_a = res.work_b = None
        compared += 1
        paths.extend((pa.path, pb.path))
        out.extend(found)
        notes.append(f"{pa.label}对{pb.label}"
                     + (f"，另有 {told['same']} 处出入两边读出来的字一样，没报" if told.get("same") else ""))
    if lone_a or lone_b:
        names = "、".join(p.label for p in lone_a + lone_b)
        out.append(CheckFinding(
            rule_id="box-nothing-to-compare", severity="info",
            message=f"{pair}：{names}在另一个框里找不到对得上位置的图，图纸逐处比对没比它们。",
            actual="未提供", where=pair, aspects=["drawing"]))
    note = {"compared": compared, "skipped": len(lone_a) + len(lone_b), "paths": sorted(set(paths)),
            "facts": facts, "note": f"{pair}：" + "；".join(notes) if notes else ""}
    return out, note, compared > 0, read_why


__all__ = ["RULE_ID", "UNIT", "DEFAULTS", "params_of", "picture_files", "page_counts", "load_pages", "work_scale",
           "pair_pages", "spots", "compare_pair", "read_spots", "norm_text", "findings_of", "compare_pictures",
           "clear_memo", "Page", "Spot", "PairDiff"]
