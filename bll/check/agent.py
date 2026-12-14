"""核对员：程序做完它会做的之后，让模型自己定查哪儿、怎么查，再写要留意的事（2026-12-14 起试）。

为什么有这一步
--------------
同一个模型，国内的办公软件（用户举的是 WorkBuddy）能把两张改过的图纸核对得像样——对齐、做差、放大、换几种阈值再看，
最后只报真改了的那一处——而核对 AI 原先是固定的一趟：程序摊好文字，模型看一眼、按格式填一份 JSON，就完了。
差别不在模型，在用法：一个是模型自己定步骤、调工具、看结果再定下一步，一个是程序替它定死了步骤。
用户同日：「我觉得死板是明言大脑最大的问题，其实稍微贵一点没问题，能每次解决不一样的问题更重要」；
又早先定「回答什么应该由模型自己去猜测用户的想法」。所以这一步不给模型列「只许查这几样」，
给它几样通用的工具和程序已经核过的事实，查什么、查多深、最后说什么由它定。

分工（守铁律 1、2、3 的那一半没变）
----------------------------------
- 程序先跑完（`ai_review.run_ai_check`：初看认列 → 模块按厂里口径算数 → 两张图纸叠图逐处比），写进报告的那些原样留着，
  这一步**推翻不了**模块的任何一条，只能加「要留意」的几条（rule_id `ai-semantic`）。
- 模型能用的工具（`TOOLS`，全是只读的）：`look` 放大看图纸、扫描件、照片、PDF 页上的一块（裁下来交给看图模型，回的是一段话，
  所以看到的每个数都落在文字里、数字闸门查得到）；`read` 读表格与正文里没给它看全的部分；`find` 在文件里找一段字；`calc` 算数。
- 它最后交的每一条照旧过数字闸门：数字要在它看过的东西里（文件文字、模块的报告、工具回的话）逐字有，或者是它写出算式、
  程序重算对得上的（`ai_review._check_calcs`）；过不了整条丢掉。面积、金额、单价、价档、片数不让它核（提示词里说，模块核过了）。
- 它指得出位置（哪份文件、第几页、哪一块）的那几条带上 `area`，双击在预览里点亮那一块（`bll/check/locate`）。

花多少（`config/check_rules.yaml` 的 `ai_review` 段，代码层同值缺省见 `ai_review._DEFAULTS`）
-------------------------------------------------------------------------------------------
`agent` 开关、`agent_max_rounds` 最多问几轮、`agent_max_looks` 最多看几次图、`agent_max_seconds` 最长多久、`agent_thinking` 开不开思考。
到了上限不硬断：再问一次、不给工具，让它照已经查到的下结论。没成（连不上、停了、交的不是那个 JSON）时，
`run_ai_check` 退回初看那一步写的意见（同这一步之前的样子）。

不做的：不落库、不写文件；纯 bll 零 Qt；不往界面上说它查了几轮、看了几次（铁律 12），那些只进日志与 `CheckAgentRun.trace`。
"""

from __future__ import annotations

import base64
import copy
import hashlib
import io
import json
import re
import sys
import time
import unicodedata
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

from schemas.order import CheckFinding

_PROMPT_NAME = "prompt_check_agent.md"
_PROMPT_PATH = Path(__file__).resolve().parents[2] / "config" / _PROMPT_NAME
_FALLBACK_PROMPT = (
    "你是核对员。程序已经核过的写在下面；你用工具（look 看图、read 读全文、find 找字、calc 算数）自己去查，"
    "最后只输出一个 JSON 对象 {\"findings\": [{\"text\": \"一句话\", \"calc\": [], \"file\": 1, \"page\": 1, "
    "\"box\": [0, 0, 1, 1], \"important\": false}]}。数字照原文或看到的写，自己算的写进 calc；面积、金额、单价、片数不核。"
)

#: 只给看图模型看（`look` 那一次调用的 system）
_LOOK_SYSTEM = (
    "你替核对员看图。照他的问题看这几张图，只说图上看得到的：字和数字照图上逐字抄，标注说清标在哪两条线或哪两个边之间、"
    "朝哪个方向；看不清就说看不清，不猜、不补。几张图时按图1、图2分开说。不要 Markdown，不要 emoji。"
)

#: 一个工具结果最多回多少字（再长的收到这么长，说清还有多少）
_TOOL_CHARS = 6000
#: `read` 一次最多几行、`find` 最多列几处、`look` 一次最多几块、`calc` 一次最多几个算式
_READ_MAX = 200
_FIND_MAX = 40
_LOOK_ITEMS = 4
_CALC_MAX = 20
#: 裁下来的那一块交给看图模型时长边多大、最多放大几倍；PDF 页先按长边渲多大再裁
_LOOK_SIDE = 1600
_LOOK_ZOOM = 4.0
_PDF_SIDE = 3200
#: 矢量页（CAD 画成的、矢量图纸 PDF）那一块单独渲时最多放大几倍（PDF 点 x16 约 1150 dpi）
_CROP_SCALE = 16.0
#: CAD 画成几页时，文件清单里最多列几页各是哪张小图（T6 加工图 59 张、一张十几个字）
_CAD_TITLES = 80
#: 交上来的结论最多收几条（防一次刷满屏；一份核对正常是零到几条）
_MAX_FINDINGS = 30
#: 读全文时的上限（`read` / `find` 用；比给模型看的那一份大得多）
_FULL_ROWS = 20000
_FULL_COLS = 200
_FULL_CHARS = 500000

#: 计时（测试换成假钟；别直接改 `time.monotonic`，那是整个进程的）
_now = time.monotonic

_LOOKABLE_FMT = ("image", "pdf_scan", "pdf_vector", "pdf_text")
_IMAGE_SUFFIX = (".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp", ".gif")
_SEV_ZH = {"error": "错", "warning": "提醒", "info": "说明"}

TOOLS: list[dict] = [
    {"type": "function", "function": {
        "name": "look",
        "description": ("放大看图纸、扫描件、照片、PDF 页或 CAD 图纸（DWG / DXF，按小图分页画好了，文件清单里写着各页是哪张小图）"
                        "上的一块，问一个具体的问题（这一块写的是什么；这个尺寸标在哪两条线之间；"
                        "两张图这一块有什么不一样）。一次可以看几块（最多 4 块，比如两张图的同一块并排看）。"
                        "CAD 与矢量 PDF 框得越小放得越大、字照样清楚。"
                        "box 是那一页上的比例坐标 [左, 上, 右, 下]，0 到 1，不写就是整页。回的是看图的人照你的问题说的话，"
                        "他也会看错，要紧的地方换个问法或放大再看一次。"),
        "parameters": {"type": "object", "properties": {
            "items": {"type": "array", "items": {"type": "object", "properties": {
                "file": {"type": "integer", "description": "文件编号"},
                "page": {"type": "integer", "description": "第几页，从 1 起，不写是第 1 页"},
                "box": {"type": "array", "items": {"type": "number"}, "description": "[左, 上, 右, 下]，0 到 1"}},
                "required": ["file"]}},
            "question": {"type": "string"}},
            "required": ["items", "question"]}}},
    {"type": "function", "function": {
        "name": "read",
        "description": ("读一份文件里没给你看全的部分。表格按行读：sheet 写表名（不写是第一张），start 从第几行起，count 读几行（最多 200）；"
                        "没有表格的按正文的行读。"),
        "parameters": {"type": "object", "properties": {
            "file": {"type": "integer"},
            "sheet": {"type": "string"},
            "start": {"type": "integer"},
            "count": {"type": "integer"}},
            "required": ["file"]}}},
    {"type": "function", "function": {
        "name": "find",
        "description": "在文件里找一段字（不计空白与全角半角），回每一处在哪份文件、哪张表哪一行或正文哪一行、那一行写着什么。不写 file 就在所有文件里找。",
        "parameters": {"type": "object", "properties": {
            "text": {"type": "string"},
            "file": {"type": "integer"}},
            "required": ["text"]}}},
    {"type": "function", "function": {
        "name": "calc",
        "description": "算数：给几个算式（数字和 + - × ÷ 括号），回每个的结果。",
        "parameters": {"type": "object", "properties": {
            "exprs": {"type": "array", "items": {"type": "string"}}},
            "required": ["exprs"]}}},
]


@dataclass
class CheckAgentRun:
    """核对员这一趟。`ok` 假时 `error` 是原因（中文），`findings` 空——调用方退回初看的意见。"""

    findings: list[CheckFinding] = field(default_factory=list)
    #: 只交给对话里的模型（同 `AiCheckResult.notes`）：丢了几条、为什么
    notes: list[str] = field(default_factory=list)
    ok: bool = False
    error: str = ""
    model: str = ""
    #: 每一步调了什么（只进日志与评测，不上屏）
    trace: list[str] = field(default_factory=list)
    rounds: int = 0
    looks: int = 0
    seconds: float = 0.0
    #: 用量（平台回的 token 数相加；平台没给的那几次不在里面）：text_in / text_out / look_in / look_out
    usage: dict = field(default_factory=dict)


#: 同样的文件、同样的报告、同样的核对要求，这个程序这一趟开着时只查一次（同 `ai_review._UNDERSTAND_MEMO`）
_MEMO: "OrderedDict[str, CheckAgentRun]" = OrderedDict()
_MEMO_MAX = 8


def clear_memo() -> None:
    _MEMO.clear()


# ---------------------------------------------------------------- 文件

@dataclass
class _Source:
    """工具按编号取的那一份文件（编号同 `render_boxes` 给的 `FileView.index`）。"""

    index: int
    box: str
    name: str
    path: str
    fmt: str
    kind: str
    bf: object
    box_obj: object
    drawing_pair: bool = False
    full: object = None          # 读全了的 FileView（懒读）
    n_pages: int | None = None
    cad_pdf: object = None       # CAD 图纸画成的 PDF（`cad_pages.CadPdf`，懒画）

    @property
    def cad(self) -> bool:
        from bll.check.cad_pages import is_cad

        return is_cad(self.fmt)

    @property
    def lookable(self) -> bool:
        suffix = Path(self.path).suffix.lower()
        return self.cad or self.fmt in _LOOKABLE_FMT or suffix == ".pdf" or suffix in _IMAGE_SUFFIX

    @property
    def is_pdf(self) -> bool:
        return self.fmt.startswith("pdf") or Path(self.path).suffix.lower() == ".pdf"

    @property
    def vector(self) -> bool:
        """放大看时按那一块重新渲（画出来的是线和字，渲多大都清楚）：CAD 画成的 PDF、矢量图纸、有文字层的 PDF。"""
        return self.cad or self.fmt in ("pdf_vector", "pdf_text")


def _sources(boxes, views) -> list[_Source]:
    by_index = {v.index: v for v in views}
    out: list[_Source] = []
    for box in boxes or []:
        for bf in getattr(box, "files", []) or []:
            idx = len(out) + 1
            v = by_index.get(idx)
            out.append(_Source(index=idx, box=str(getattr(box, "label", "") or "核对框"),
                               name=str(getattr(bf, "name", "") or Path(str(bf.path)).name),
                               path=str(bf.path), fmt=str(getattr(bf, "fmt", "") or ""),
                               kind=str(getattr(bf, "doc_kind", "") or ""), bf=bf, box_obj=box,
                               drawing_pair=bool(getattr(v, "drawing_pair", False))))
    return out


def _full_view(src: _Source, cfg: dict | None):
    """这一份读全了的样子（表格全行、正文全文）：照给模型看的那条读法（`ai_review._fill_view`），只把上限放大。"""
    if src.full is None:
        from bll.check import ai_review as ar

        p = dict(ar._params(cfg), max_rows_per_table=_FULL_ROWS, max_cols_per_table=_FULL_COLS,
                 max_chars_per_file=_FULL_CHARS)
        v = ar.FileView(index=src.index, box=src.box, path=src.path, name=src.name, module_kind=src.kind)
        try:
            ar._fill_view(v, src.box_obj, src.bf, p)
        except Exception as exc:  # noqa: BLE001 - 读不全就当没读出
            print(f"[check_agent] 读全 {src.name} 出错: {exc!r}", file=sys.stderr, flush=True)
        src.full = v
    return src.full


def _fold(text) -> str:
    return re.sub(r"[\s　]+", "", unicodedata.normalize("NFKC", str(text or ""))).lower()


def _as_int(value) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _box_of(raw) -> tuple[float, float, float, float] | None:
    """[左, 上, 右, 下] 比例 → 收进 0～1、至少 1% 宽高；不写或写坏了回 None（= 整页）。"""
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        return None
    try:
        x0, y0, x1, y1 = (min(1.0, max(0.0, float(v))) for v in raw)
    except (TypeError, ValueError):
        return None
    x0, x1 = min(x0, x1), max(x0, x1)
    y0, y1 = min(y0, y1), max(y0, y1)
    if x1 - x0 < 0.01 or y1 - y0 < 0.01:
        return None
    if x1 - x0 > 0.999 and y1 - y0 > 0.999:
        return None
    return x0, y0, x1, y1


# ---------------------------------------------------------------- 看图

class _Pages:
    """这一趟里渲过的页（同一页看几次只渲一次）。键 (路径, 页)；值 (RGB 图, 原件宽, 原件高)，宽高按原件单位
    （图片像素、PDF 点——同预览里摆页的坐标，`CheckFinding.area` 用它）。"""

    def __init__(self, should_stop=None) -> None:
        self._got: dict = {}
        self._should_stop = should_stop

    def cad(self, src: _Source):
        """CAD 图纸画成的 PDF（`cad_pages.pdf_of`：核对开跑时多半已经画好，画过的直接拿）。"""
        if src.cad_pdf is None or getattr(src.cad_pdf, "stopped", False):
            from bll.check.cad_pages import pdf_of

            src.cad_pdf = pdf_of(src.path, should_stop=self._should_stop)
        return src.cad_pdf

    def _pdf(self, src: _Source) -> str:
        return self.cad(src).path if src.cad else src.path

    def count(self, src: _Source) -> int:
        if src.n_pages is None:
            if src.cad:
                got = self.cad(src)
                if got.stopped:
                    return 0
                src.n_pages = got.pages if got.ok else 0
            else:
                src.n_pages = _pdf_page_count(src.path) if src.is_pdf else 1
        return src.n_pages

    def get(self, src: _Source, page: int):
        key = (src.path, page)
        if key not in self._got:
            self._got[key] = (_render_pdf(self._pdf(src), page) if (src.is_pdf or src.cad)
                              else _open_image(src.path))
        return self._got[key]

    def crop(self, src: _Source, page: int, box):
        """矢量页上的一块：只渲这一块，渲到长边 `_LOOK_SIDE`——放大的是图本身，不是把像素拉大
        （CAD 没图框只好整张排成一页时，整页渲 3200 像素字只有一两个像素高，拉大了还是糊的）。"""
        return _render_pdf_crop(self._pdf(src), page, box)


def _open_image(path: str):
    """照预览那样摆正（EXIF），透明底铺白。中文路径：PIL 认。"""
    from PIL import Image, ImageOps

    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
            bg.alpha_composite(im)
            im = bg
        rgb = im.convert("RGB")
    return rgb, float(rgb.width), float(rgb.height)


def _pdf_page_count(path: str) -> int:
    import pypdfium2 as pdfium

    from bll import pdfium_guard

    doc = None
    try:
        with pdfium_guard.held():
            doc = pdfium.PdfDocument(str(path))
            return len(doc)
    except Exception as exc:  # noqa: BLE001 - 打不开当 0 页，look 如实说
        print(f"[check_agent] 数 PDF 页数出错 {path}: {exc!r}", file=sys.stderr, flush=True)
        return 0
    finally:
        if doc is not None:
            with pdfium_guard.held():
                pdfium_guard.close_quietly(doc)


def _render_pdf(path: str, page_index: int):
    import pypdfium2 as pdfium

    from bll import pdfium_guard

    doc = page = None
    try:
        with pdfium_guard.held():
            doc = pdfium.PdfDocument(str(path))
            page = doc[page_index]
            w, h = page.get_size()
        scale = min(8.0, float(_PDF_SIDE) / max(float(w), float(h), 1.0))
        pil = pdfium_guard.render_pil(page, scale=scale)
        return pil.convert("RGB"), float(w), float(h)
    finally:
        with pdfium_guard.held():
            if page is not None:
                pdfium_guard.close_quietly(page)
            if doc is not None:
                pdfium_guard.close_quietly(doc)


def _render_pdf_crop(path: str, page_index: int, box):
    """PDF 一页上的一块（[左, 上, 右, 下] 比例）单独渲到长边 `_LOOK_SIDE`（最多 `_CROP_SCALE` 倍，约 1150 dpi）。
    pdfium 的 crop 是从四边各裁掉多少点（左、下、右、上），照转过之后人看到的方向算，同 `get_size`。"""
    import pypdfium2 as pdfium

    from bll import pdfium_guard

    doc = page = None
    try:
        with pdfium_guard.held():
            doc = pdfium.PdfDocument(str(path))
            page = doc[page_index]
            w, h = page.get_size()
        x0, y0, x1, y1 = box
        cw, ch = max(1.0, (x1 - x0) * w), max(1.0, (y1 - y0) * h)
        scale = min(_CROP_SCALE, float(_LOOK_SIDE) / max(cw, ch))
        crop = (x0 * w, (1.0 - y1) * h, (1.0 - x1) * w, y0 * h)
        return pdfium_guard.render_pil(page, scale=scale, crop=crop).convert("RGB")
    finally:
        with pdfium_guard.held():
            if page is not None:
                pdfium_guard.close_quietly(page)
            if doc is not None:
                pdfium_guard.close_quietly(doc)


def _crop_uri(img, box) -> str:
    """裁下那一块，放大或缩到长边 `_LOOK_SIDE`（最多放大 `_LOOK_ZOOM` 倍），交 JPEG data URI。"""
    from PIL import Image

    W, H = img.size
    if box is not None:
        x0, y0, x1, y1 = box
        img = img.crop((int(x0 * W), int(y0 * H), max(int(x0 * W) + 1, int(x1 * W)), max(int(y0 * H) + 1, int(y1 * H))))
    long_side = max(img.size)
    k = min(_LOOK_ZOOM, float(_LOOK_SIDE) / max(long_side, 1))
    if abs(k - 1.0) > 0.02:
        img = img.resize((max(1, int(img.width * k)), max(1, int(img.height * k))),
                         Image.LANCZOS if k > 1 else Image.BOX)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


# ---------------------------------------------------------------- 一趟

class _Run:
    def __init__(self, sources: list[_Source], *, cfg, llm_cfg, model: str, chat_fn, should_stop, p: dict) -> None:
        self.sources = {s.index: s for s in sources}
        self.cfg = cfg
        self.llm_cfg = llm_cfg
        self.model = model
        self.chat = chat_fn
        self.should_stop = should_stop
        self.max_looks = int(p["agent_max_looks"])
        self.pages = _Pages(should_stop)
        self.looks = 0
        self.seen: list[str] = []          # 工具回的话（数字闸门的原文里算上它们）
        self.trace: list[str] = []
        self.usage: dict = {}

    def stopped(self) -> bool:
        if self.should_stop is None:
            return False
        try:
            return bool(self.should_stop())
        except Exception:  # noqa: BLE001
            return False

    def add_usage(self, res, kind: str) -> None:
        u = getattr(res, "usage", None) or {}
        for key, name in (("prompt_tokens", f"{kind}_in"), ("completion_tokens", f"{kind}_out")):
            val = u.get(key)
            if isinstance(val, (int, float)):
                self.usage[name] = self.usage.get(name, 0) + int(val)

    def src(self, value) -> _Source | None:
        return self.sources.get(_as_int(value) or 0)

    def will_look(self, args: dict) -> bool:
        """这一下 look 真会去看：要看的都是图或 PDF、次数没用完。进度那一句只报真会做的
        （2026-12-14 烟台那组真跑：它 look 了两份 Excel，当场被拒，进度却说了「放大看「….xls」整页」）。"""
        items = args.get("items") if isinstance(args.get("items"), list) else []
        if self.looks >= self.max_looks or not items:
            return False
        for it in items[:_LOOK_ITEMS]:
            src = self.src(it.get("file")) if isinstance(it, dict) else None
            if src is None or not src.lookable:
                return False
        return True

    # -------------------------------------------------- 工具
    def run_tool(self, name: str, args: dict) -> str:
        try:
            fn = {"look": self.look, "read": self.read, "find": self.find, "calc": self.calc}.get(name)
            out = fn(args) if fn else f"没有叫 {name} 的工具。"
        except Exception as exc:  # noqa: BLE001 - 一个工具坏了说一句，模型换条路
            print(f"[check_agent] 工具 {name} 出错: {exc!r}", file=sys.stderr, flush=True)
            out = "这一下没做成。"
        out = str(out or "")
        if len(out) > _TOOL_CHARS:
            out = out[:_TOOL_CHARS] + f"\n（后面还有 {len(out) - _TOOL_CHARS} 字没给，缩小范围再要）"
        self.seen.append(out)
        return out

    def look(self, args: dict) -> str:
        if self.looks >= self.max_looks:
            return "看图的次数用完了，照已经查到的下结论。"
        question = str(args.get("question") or "").strip()
        items = args.get("items") if isinstance(args.get("items"), list) else []
        if not question or not items:
            return "要写看哪几块（items）和问什么（question）。"
        uris, labels = [], []
        for it in items[:_LOOK_ITEMS]:
            it = it if isinstance(it, dict) else {}
            src = self.src(it.get("file"))
            if src is None:
                return f"没有文件 {it.get('file')}。"
            if not src.lookable:
                return f"「{src.name}」不是图，用 read 或 find 看。"
            n = self.pages.count(src)
            page = _as_int(it.get("page")) or 1
            if n <= 0:
                if src.cad:
                    why = str(getattr(self.pages.cad(src), "note", "") or "没画成图").rstrip("。")
                    return f"「{src.name}」{why}，用 read 或 find 看。"
                return f"「{src.name}」打不开。"
            if not 1 <= page <= n:
                return f"「{src.name}」只有 {n} 页。"
            box = _box_of(it.get("box"))
            if box is not None and src.vector:
                uris.append(_crop_uri(self.pages.crop(src, page - 1, box), None))
            else:
                img, _w, _h = self.pages.get(src, page - 1)
                uris.append(_crop_uri(img, box))
            where = "整页" if box is None else "[" + ", ".join(f"{v:.2f}" for v in box) + "] 那一块"
            labels.append(f"图{len(uris)}：「{src.name}」" + (f"第 {page} 页" if n > 1 else "") + where)
        self.looks += 1
        content = [{"type": "text", "text": "\n".join(labels) + "\n\n问题：" + question}]
        content += [{"type": "image_url", "image_url": {"url": u}} for u in uris]
        from bll.ai.llm_client import LlmError

        try:
            res = self.chat([{"role": "system", "content": _LOOK_SYSTEM}, {"role": "user", "content": content}],
                            cfg=self.llm_cfg, use_vision=True, temperature=0.0, stream_cb=_quiet,
                            thinking=False, should_stop=self.should_stop)
        except LlmError as exc:
            return f"看图没成：{exc}"
        self.add_usage(res, "look")
        return str(getattr(res, "content", "") or "").strip() or "看图的人没回话。"

    def read(self, args: dict) -> str:
        src = self.src(args.get("file"))
        if src is None:
            return f"没有文件 {args.get('file')}。"
        v = _full_view(src, self.cfg)
        start = max(1, _as_int(args.get("start")) or 1)
        count = min(_READ_MAX, max(1, _as_int(args.get("count")) or 60))
        sheet = str(args.get("sheet") or "").strip()
        if v.tables and (sheet or not v.text.strip()):
            t = _pick_table(v.tables, sheet)
            if t is None:
                return f"「{src.name}」里没有叫「{sheet}」的表，有：" + "、".join(f"「{x.sheet}」" for x in v.tables)
            rows = t.grid[start - 1:start - 1 + count]
            if not rows:
                return f"表「{t.sheet}」一共 {len(t.grid)} 行。"
            lines = [f"r{start + i}: " + "\t".join(_trim(row)) for i, row in enumerate(rows)]
            return (f"「{src.name}」表「{t.sheet}」一共 {len(t.grid)} 行，第 {start} 到 {start + len(rows) - 1} 行：\n"
                    + "\n".join(lines))
        text_lines = v.text.splitlines()
        if not text_lines:
            return f"「{src.name}」没读出文字。" + (f"（{v.note}）" if v.note else "")
        got = text_lines[start - 1:start - 1 + count]
        if not got:
            return f"「{src.name}」正文一共 {len(text_lines)} 行。"
        return (f"「{src.name}」正文一共 {len(text_lines)} 行，第 {start} 到 {start + len(got) - 1} 行：\n"
                + "\n".join(f"L{start + i}: {ln}" for i, ln in enumerate(got)))

    def find(self, args: dict) -> str:
        needle = _fold(args.get("text"))
        if not needle:
            return "没写要找什么。"
        if args.get("file") not in (None, ""):
            one = self.src(args.get("file"))
            if one is None:
                return f"没有文件 {args.get('file')}。"
            targets = [one]
        else:
            targets = list(self.sources.values())
        hits: list[str] = []
        total = 0
        for src in targets:
            v = _full_view(src, self.cfg)
            for t in v.tables:
                for r, row in enumerate(t.grid, start=1):
                    line = "\t".join(_trim(row))
                    if needle in _fold(line):
                        total += 1
                        if len(hits) < _FIND_MAX:
                            hits.append(f"「{src.name}」表「{t.sheet}」r{r}: {line[:240]}")
            for n, ln in enumerate(v.text.splitlines(), start=1):
                if needle in _fold(ln):
                    total += 1
                    if len(hits) < _FIND_MAX:
                        hits.append(f"「{src.name}」正文 L{n}: {ln[:240]}")
        if not hits:
            return f"没找到「{args.get('text')}」。"
        more = f"\n（另有 {total - len(hits)} 处没列）" if total > len(hits) else ""
        return f"找到 {total} 处：\n" + "\n".join(hits) + more

    def calc(self, args: dict) -> str:
        from bll.check.ai_review import _CALC_SIGNS, _eval_arith

        exprs = args.get("exprs") if isinstance(args.get("exprs"), list) else [args.get("exprs")]
        out = []
        for e in [x for x in exprs if str(x or "").strip()][:_CALC_MAX]:
            s = unicodedata.normalize("NFKC", str(e)).translate(_CALC_SIGNS).replace(",", "").split("=")[0]
            val = _eval_arith(s.strip())
            out.append(f"{str(e).strip()} = {_num_text(val)}" if val is not None else f"{str(e).strip()}：算不出")
        return "\n".join(out) or "没写算式。"

    # -------------------------------------------------- 结论
    def area(self, src: _Source | None, page, box) -> list:
        """这一条说的那一块在原件上的位置 [页(0 起), x, y, 宽, 高]（图片按像素、PDF 按点）；指不出回空。"""
        b = _box_of(box)
        # CAD 在预览里点不亮（双击交给电脑上的 CAD 打开，`locate`），位置由它那一条的字说（第几页、哪张小图、哪一块）
        if src is None or b is None or not src.lookable or src.cad:
            return []
        n = self.pages.count(src)
        pg = _as_int(page) or 1
        if not 1 <= pg <= max(n, 0):
            return []
        try:
            _img, w, h = self.pages.get(src, pg - 1)
        except Exception as exc:  # noqa: BLE001 - 算不出位置就不点亮
            print(f"[check_agent] 取页出错 {src.name}: {exc!r}", file=sys.stderr, flush=True)
            return []
        x0, y0, x1, y1 = b
        return [pg - 1, round(x0 * w, 1), round(y0 * h, 1), round((x1 - x0) * w, 1), round((y1 - y0) * h, 1)]


def _quiet(_piece: str) -> None:
    """看图调用一律流式（只为两段回传之间的超时口径，CLAUDE.md「AI 与模型」那条）；增量没人接。"""


def _trim(row) -> list[str]:
    cells = [str(c) for c in row]
    while cells and not cells[-1].strip():
        cells.pop()
    return cells


def _pick_table(tables, sheet: str):
    if not tables:
        return None
    if not sheet:
        return tables[0]
    want = _fold(sheet)
    for t in tables:
        if _fold(t.sheet) == want:
            return t
    for t in tables:
        if want in _fold(t.sheet) or _fold(t.sheet) in want:
            return t
    return None


def _num_text(val: float) -> str:
    if abs(val - round(val)) < 1e-9:
        return str(int(round(val)))
    return f"{val:.6f}".rstrip("0").rstrip(".")


def _parse_args(arguments: str) -> dict:
    """工具参数 → dict（解析不出就给空 dict，同 `chat_service._parse_args`）。"""
    try:
        obj = json.loads(arguments, strict=False) if str(arguments or "").strip() else {}
    except ValueError:
        return {}
    return obj if isinstance(obj, dict) else {}


# ---------------------------------------------------------------- 给它看的

def _prompt() -> str:
    try:
        from bll.config import load_prompt_text

        text, _where = load_prompt_text(_PROMPT_NAME)
        if text.strip():
            return text
    except Exception:  # noqa: BLE001 - data_root 读不到也不该让核对崩
        pass
    try:
        if _PROMPT_PATH.is_file():
            return _PROMPT_PATH.read_text(encoding="utf-8")
    except OSError:
        pass
    return _FALLBACK_PROMPT


def overview(sources: list[_Source], views, reported, first_notes, focus_text: str, pages: _Pages) -> str:
    """交给它的那段用户消息：核对要求、有哪几份文件（哪几份能看图、哪几份没给全）、程序已经写进报告的、初看写下的意见、文件里读出来的字。"""
    from bll.check.ai_review import render_prompt_text

    out = ["核对要求：" + (focus_text.strip() or "没写（照全部核）"), "", "【各框里的文件】（编号用在工具里）"]
    by_index = {v.index: v for v in views}
    for s in sources:
        v = by_index.get(s.index)
        bits = []
        if s.cad:
            n = pages.count(s)
            got = pages.cad(s)
            if n > 0:
                titles = [str(t) for t in (getattr(got, "titles", None) or [])][:_CAD_TITLES]
                each = ("，各页是：" + "；".join(f"第 {i} 页 {t}" for i, t in enumerate(titles, start=1))
                        if n > 1 and titles else "")
                bits.append(f"CAD 图纸，画成 {n} 页，可以 look{each}")
            else:
                bits.append("CAD 图纸，" + (str(getattr(got, "note", "") or "没画成图").rstrip("。")) + "，不能 look")
        elif s.lookable:
            n = pages.count(s)
            bits.append(f"PDF {n} 页，可以 look" if s.is_pdf else "图片，可以 look")
        if v is not None and any(t.note for t in v.tables):
            bits.append("表格没给全，可以 read")
        if v is not None and v.note and ("只给模型看了" in v.note or "不给你看" in v.note):
            bits.append("文字没给全，可以 read")
        out.append(f"文件 {s.index}　{s.box} /「{s.name}」" + ("　" + "；".join(bits) if bits else ""))
    out += ["", "【程序已经写进报告的】"]
    lines = []
    for f in reported or []:
        msg = str(getattr(f, "message", "") or "").strip()
        if not msg:
            continue
        where = str(getattr(f, "where", "") or "").strip()
        lines.append(f"- {_SEV_ZH.get(str(getattr(f, 'severity', '')), '说明')}：{msg}" + (f"（{where}）" if where else ""))
    if len(lines) > 80:
        lines = lines[:80] + [f"（另有 {len(lines) - 80} 条没列）"]
    out += lines or ["没有"]
    notes = []
    for n in first_notes or []:
        text = str(n.get("text") if isinstance(n, dict) else n).strip()
        calc = n.get("calc") if isinstance(n, dict) else None
        if text:
            notes.append("- " + text + (f"（算式：{'；'.join(str(c) for c in calc)}）" if calc else ""))
    if notes:
        out += ["", "【初看时写下的意见】（还没查证：认可的照写进结论，不认可的不写）"] + notes
    out += ["", "【文件里读出来的字】（表格只给了前若干行；扫描件与图片上的字是抄的）", render_prompt_text(views)]
    return "\n".join(out)


# ---------------------------------------------------------------- 入口

def investigate(boxes, views, u: dict, reported, *, cfg: dict | None = None, llm_cfg: dict | None = None,
                focus_text: str = "", chat_fn=None, should_stop=None, progress=None, tracker=None) -> CheckAgentRun:
    """让核对员查一趟。`reported`：程序已经写进报告的那些（模块的、初看比对的）；`u`：初看那一步的理解（取它写的 notes）。
    `chat_fn` 留给测试塞假模型（看图那一次也走它，`use_vision=True`）；缺省是 `llm_client.chat`。
    `tracker`：核对进度（`bll/check/progress`）——第几步、这一步在看哪份文件的哪一块 / 翻哪几行 / 找什么。"""
    from bll.check import ai_review as ar

    p = ar._params(cfg)
    t0 = _now()
    if llm_cfg is None:
        try:
            from bll.ai import llm_client

            llm_cfg = llm_client.load_llm_config()
        except Exception as exc:  # noqa: BLE001 - 配置坏了如实说
            print(f"[check_agent] 读模型配置失败: {exc!r}", file=sys.stderr, flush=True)
            return CheckAgentRun(error="读不到模型配置。")
    if llm_cfg.get("mock"):
        return CheckAgentRun(error="模型是演示（mock）模式。")
    from bll.ai.llm_client import LlmError, chat, extract_json_object

    model = ""
    try:
        from bll.ai.router import pick_route

        model = pick_route("核对这几份单据", rounds=1, tools_used=("run_check",)).model
    except Exception:  # noqa: BLE001 - 分流读不到就用缺省模型
        model = ""
    shown = model or str(((llm_cfg.get("text") or {}).get("model")) or "")
    sources = _sources(boxes, views)
    run = _Run(sources, cfg=cfg, llm_cfg=llm_cfg, model=model, chat_fn=chat_fn or chat, should_stop=should_stop, p=p)
    knowledge, _note = ar._knowledge_block(views)
    first = overview(sources, views, reported, (u or {}).get("notes"), focus_text, run.pages)
    messages: list[dict] = [{"role": "system", "content": _prompt() + (("\n\n" + knowledge) if knowledge else "")},
                            {"role": "user", "content": first}]
    memo_key = ""
    if chat_fn is None:
        memo_key = hashlib.sha256(json.dumps(
            [messages, model, {k: p[k] for k in p if str(k).startswith("agent")},
             str(((llm_cfg.get("text") or {}).get("base_url")) or "")],
            ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()
        hit = _MEMO.get(memo_key)
        if hit is not None:
            _MEMO.move_to_end(memo_key)
            return copy.deepcopy(hit)

    def _sink(piece: str) -> None:
        if progress is not None:
            try:
                progress(str(piece or ""))
            except Exception:  # noqa: BLE001 - 进度回调出错不该拖垮整次核对
                pass

    max_rounds = int(p["agent_max_rounds"])
    max_seconds = float(p["agent_max_seconds"])
    thinking = p.get("agent_thinking")
    raw = None
    rounds = 0
    wrap_up = False
    asked_json = False
    deadline = t0 + max_seconds

    def _time_up() -> bool:
        # 秒数上限在**一次调用里面**也算（2026-12-14 真跑：开着思考的一轮能想六分钟，只在两轮之间看表，300 秒的上限跑成 423 秒）。
        # 收尾那一次不再掐：它不给工具、不开思考，一次说完
        return not wrap_up and _now() > deadline

    def _stop_now() -> bool:
        return run.stopped() or _time_up()

    while True:
        if run.stopped():
            return _done(run, t0, rounds, shown, error="停了。")
        if (rounds >= max_rounds or _time_up()) and not wrap_up:
            wrap_up = True
            messages.append({"role": "user", "content": _WRAP_UP})
        rounds += 1
        tools = None if wrap_up else TOOLS
        if tracker is not None:
            from bll.check import progress as prog

            if wrap_up:
                tracker.step("wrap", prog.STEP_WRAP)
            else:
                tracker.agent_round(rounds, prog.AGENT_FIRST if rounds == 1 else prog.AGENT_NEXT)
        try:
            from bll import model_limits

            folded = model_limits.fit_messages(messages, tools)
            if folded:
                print(f"[check_agent] 攒下的工具结果太长，收起了最早的 {folded} 条", file=sys.stderr, flush=True)
        except Exception as exc:  # noqa: BLE001 - 估不出就照原样发，超了由 chat 那道闸说
            print(f"[check_agent] 估算输入出错: {exc!r}", file=sys.stderr, flush=True)
        try:
            res = run.chat(messages, cfg=llm_cfg, tools=tools, temperature=0.2, model=model, stream_cb=_sink,
                           thinking=False if wrap_up else thinking, should_stop=_stop_now)
        except LlmError as exc:
            return _done(run, t0, rounds, shown, error=f"连模型没成：{exc}")
        except Exception as exc:  # noqa: BLE001 - 细节进日志，给人话（铁律 6）
            print(f"[check_agent] 调模型异常: {exc!r}", file=sys.stderr, flush=True)
            return _done(run, t0, rounds, shown, error="调模型时出错了。")
        run.add_usage(res, "text")
        if run.stopped():
            return _done(run, t0, rounds, shown, error="停了。")
        if getattr(res, "stopped", False):
            # 到点了被掐在半路：这一轮想到一半的不要，照已经查到的收尾
            wrap_up = True
            messages.append({"role": "user", "content": _WRAP_UP})
            continue
        calls = list(getattr(res, "tool_calls", None) or [])
        if calls and not wrap_up:
            messages.append({"role": "assistant", "content": str(getattr(res, "content", "") or ""),
                             "tool_calls": [{"id": c.call_id, "type": "function",
                                             "function": {"name": c.name, "arguments": c.arguments}} for c in calls]})
            for c in calls:
                args = _parse_args(c.arguments)
                if tracker is not None and (c.name != "look" or run.will_look(args)):
                    from bll.check.progress import tool_said

                    tracker.agent_tool(rounds, tool_said(c.name, args, _name_of(run), _box_of, _pages_of(run)))
                out = run.run_tool(c.name, args)
                run.trace.append(f"第{rounds}轮 {c.name} {json.dumps(args, ensure_ascii=False)[:200]}"
                                 f" -> {out[:120].replace(chr(10), ' / ')}")
                print(f"[check_agent] {run.trace[-1]}", file=sys.stderr, flush=True)
                messages.append({"role": "tool", "tool_call_id": c.call_id, "content": out})
            continue
        content = str(getattr(res, "content", "") or "")
        raw = extract_json_object(content)
        if raw is None and not asked_json:
            # 只说了话、没交那个 JSON：再要一次（不给工具）
            asked_json = wrap_up = True
            messages.append({"role": "assistant", "content": content})
            messages.append({"role": "user", "content": "只输出那个 JSON 对象，不要别的字。"})
            continue
        break
    if not isinstance(raw, dict):
        return _done(run, t0, rounds, shown, error="交上来的不是那个结构。")
    out = _done(run, t0, rounds, shown, error="")
    out.findings, out.notes = _findings(raw, run, views, reported, first, p)
    out.ok = True
    if memo_key and not run.stopped():
        _MEMO[memo_key] = copy.deepcopy(out)
        while len(_MEMO) > _MEMO_MAX:
            _MEMO.popitem(last=False)
    return out


_WRAP_UP = "查到这里为止。照已经查到的下结论，现在只输出那个 JSON 对象。"


def _name_of(run: _Run):
    def name(index) -> str:
        src = run.src(index)
        return src.name if src is not None else ""
    return name


def _pages_of(run: _Run):
    """进度那一句说看第几页用：那份一共几页（看不了的回 0）。CAD 这时多半已经画好（开跑时先画的），数页不费事。"""
    def pages(index) -> int:
        src = run.src(index)
        return run.pages.count(src) if src is not None and src.lookable else 0
    return pages


def _done(run: _Run, t0: float, rounds: int, model: str, *, error: str) -> CheckAgentRun:
    secs = _now() - t0
    print(f"[check_agent] 共 {rounds} 轮、看图 {run.looks} 次、{secs:.1f} 秒、用量 {run.usage}"
          + (f"、没成：{error}" if error else ""), file=sys.stderr, flush=True)
    return CheckAgentRun(ok=False, error=error, model=model, trace=list(run.trace), rounds=rounds,
                         looks=run.looks, seconds=round(secs, 1), usage=dict(run.usage))


def _findings(raw: dict, run: _Run, views, reported, first: str, p: dict) -> tuple[list[CheckFinding], list[str]]:
    """它交的结论 → 发现。数字闸门：数字要在它看过的东西里逐字有（文件文字、程序的报告、工具回的话），或是它算式算出来的。"""
    from bll.ai.sanitize import sanitize_reply
    from bll.check import ai_review as ar

    corpus = "\n".join([first] + [v.all_text() for v in views] + run.seen
                       + [str(getattr(f, "message", "") or "") for f in reported or []])
    items = raw.get("findings")
    items = items if isinstance(items, list) else []
    sev_differ = str(p["severity_differ"] or "warning")
    sev_other = str(p["severity_other"] or "info")
    out: list[CheckFinding] = []
    seen_text: set = set()
    n_dropped = n_miscalc = 0
    for it in items:
        it = it if isinstance(it, dict) else {"text": it}
        text = sanitize_reply(str(it.get("text") or "")).strip()
        if not text or text in seen_text:
            continue
        calc = it.get("calc")
        calc = calc if isinstance(calc, list) else ([calc] if calc else [])
        results, bad = ar._check_calcs(calc, corpus)
        if bad:
            n_miscalc += 1
            continue
        if ar._foreign_numbers(text, corpus + "\n" + "\n".join(results)):
            n_dropped += 1
            continue
        seen_text.add(text)
        src = run.src(it.get("file"))
        aspects = {"text"} | ar._aspects_of_fields(text)
        if src is not None and (src.drawing_pair or src.kind == "drawing"):
            aspects.add("drawing")
        out.append(CheckFinding(
            rule_id=ar.RULE_AI_SEMANTIC, severity=sev_differ if it.get("important") is True else sev_other,
            message=text, where=f"{src.box} / {src.name}" if src is not None else "AI 核对",
            source_file=src.path if src is not None else "", aspects=sorted(aspects),
            area=run.area(src, it.get("page"), it.get("box"))))
        if len(out) >= _MAX_FINDINGS:
            break
    notes = []
    if n_dropped:
        notes.append(f"核对员有 {n_dropped} 条意见里写了它没看到过、也不是算式算出来的数字，已整条丢掉。")
    if n_miscalc:
        notes.append(f"核对员有 {n_miscalc} 条意见里的算式重算对不上（或用了没看到过的数），已整条丢掉。")
    return out, notes


__all__ = ["CheckAgentRun", "TOOLS", "clear_memo", "investigate", "overview"]
