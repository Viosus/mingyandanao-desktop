"""读之前把 PDF 与图片自动摆正（2026-10-14）。

用户原话：「确实现在的 ai 收件箱能不能读图纸和没有正确转向的 pdf，不能读就改成能读。」
查实收件箱读文件那条路上**哪一处都不摆正**：
- 有文字层、整页倒着的 PDF：pdfium 抽出来的字逐字倒读（真合同 `/Rotate 180` 时「93395.15」变「51.59339」），
  而 quote 本来就在这份「原文」里，闸门照收——过得了核对、却是错的；横躺着的页字是对的，但划表那一步整页不划；
- 扫描件横着 / 倒着：整份直发也好、渲染成图交给视觉模型也好，都照原样交出去；
- 照片带 EXIF 方向（手机竖着拍）：交给视觉模型的那张是躺着的（整理页的「图片转 CAD」走 cv2 会照 EXIF 摆正，
  同一张照片在同一个应用里两条路方向不一致——CLAUDE.md 2026-09-18 记过的已知项）。

整理页那条路不在这里：那边转换之前弹预览窗、**由人定方向**（2026-09-18 用户拍板）。收件箱是后台自动读、没有人在场，
所以这里由程序判：

1. **有文字层的页**：按字的方向判（pdfium 每个字的角度 + 这一页的 `/Rotate`），零模型、不花钱。
   字少于 `TEXT_MIN_CHARS`、或者说不出主方向（`TEXT_SHARE`）的页不判——图纸上横竖都有字，宁可不转。
2. **扫描页**（没有文字层，或字少到只可能是扫描 App 的水印、整页又被一张图盖住）：渲一张小图，四个方向各一张交给视觉模型
   问哪一张是正的（`pdf_excel_scan.ask_turn`，照原样排版那条路 2026-10-13 真跑过的那一套）。一份里最多问 `scan_pages` 页；
   后面的扫描页照前面问过的那几页——几页说的都一样才照着转，说法不一的不转并说一句。模型用不上（演示模式、没配）就不问。
3. 要转的页写进一份副本的 `/Rotate`（`pdf_rotate.rotated_pages_copy`，落 `<data_root>/cache/rotated/`）——同人在看图软件里
   转一下再另存，往下几条路（pdfium 抽字、pdfplumber 划表、整份直发）看到的是同一份摆正了的文件。原件一个字节不动。
4. **图片**：先照 EXIF 摆正（`exif_upright`，零模型；整理页那条路也走它），再问一次视觉模型（同第 2 条）。

只说事实（铁律 12）：「第 1 页倒着、第 3 页横着，读之前转正了」；问不出方向的「第 2 页方向没判出来，照原样读的」。
pdfium 不是线程安全的：每一句都在 `pdfium_guard.held()` 里（`tests/test_pdfium_guard_audit.py` 盯着）。纯 bll、零 Qt。
"""

from __future__ import annotations

import io
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path

#: 一页有文字层的页至少几个字才按字的方向判（同 `content.min_page_chars` 的缺省）
TEXT_MIN_CHARS = 8
#: 主方向的字至少占几成才转（图纸上横竖都有标注，说不出主方向就不转）
TEXT_SHARE = 0.6
#: 字的角度离 0 / 90 / 180 / 270 多少度以内才算那个方向（斜着的水印不算）
ANGLE_TOL = 10.0
#: 字少于这么多、整页又被一张图盖住的页按扫描页问（扫描 App 的水印，同 `content.PDF_WATERMARK_CHARS`）
WATERMARK_CHARS = 40
#: 问方向时渲的那张图最长边（`ask_turn` 自己再缩成四张 640 的小图）
RENDER_EDGE = 1600
#: 一份 PDF 最多看几页的字的方向（同 `formats.yaml` 的 `pdf.max_text_pages` 缺省）
MAX_TEXT_PAGES = 60

_WHITESPACE = {0x09, 0x0A, 0x0D, 0x20, 0x3000, 0xA0, 0xFFFE, 0xFFFF, 0x02}


@dataclass
class Oriented:
    """摆正一份 PDF 的结果：`path` 是该拿去读的那一份（没转就是原件），`turns` = {页序号: 顺时针转了几度}。"""

    path: Path
    turns: dict = field(default_factory=dict)
    notes: list = field(default_factory=list)
    stopped: bool = False


def _turn_from(angle_cw: float, rotation: int) -> int:
    """pdfium 给的字的角度是**顺时针**的（实测：逆时针转 90 度写的字报 270），页上还有 `/Rotate`：
    要再顺时针转多少度才正 = −(字的角度) − `/Rotate`。2026-10-14 拿真合同四个 `/Rotate` 与四个方向写的字逐一核过。"""
    return int(round((-float(angle_cw) - float(rotation)) / 90.0)) % 4 * 90


def _page_text_turn(page, raw) -> tuple[int | None, int]:
    """这一页按字的方向该转多少度：(度数 / None = 判不了, 字数)。必须在 `held()` 里调。"""
    tp = None
    try:
        rotation = int(page.get_rotation() or 0)
        tp = page.get_textpage()
        n = int(raw.FPDFText_CountChars(tp.raw) or 0)
        counts = {0: 0, 90: 0, 180: 0, 270: 0}
        chars = 0
        for k in range(max(0, n)):
            u = raw.FPDFText_GetUnicode(tp.raw, k)
            if u in _WHITESPACE:
                continue
            chars += 1
            a = raw.FPDFText_GetCharAngle(tp.raw, k)
            if a is None or a < 0:
                continue
            deg = math.degrees(float(a)) % 360.0
            q = int(round(deg / 90.0)) % 4 * 90
            off = abs(((deg - q + 180.0) % 360.0) - 180.0)
            if off <= ANGLE_TOL:
                counts[q] += 1
        if chars < TEXT_MIN_CHARS:
            return None, chars
        best = max(counts, key=lambda q: counts[q])
        if counts[best] < TEXT_SHARE * chars:
            return None, chars
        return _turn_from(best, rotation), chars
    finally:
        from bll import pdfium_guard

        pdfium_guard.close_quietly(tp)


def text_turns(path, *, max_pages: int = MAX_TEXT_PAGES) -> tuple[dict, dict, int]:
    """有文字层的页按字的方向判。返回 ({页序号: 顺时针度数（只列要转的）}, {页序号: 字数（判不了的页）}, 总页数)。
    打不开就三样都空（调用方照原样读，读的那一步自己会说打不开）。"""
    try:
        import pypdfium2 as pdfium
        import pypdfium2.raw as raw
    except ImportError:
        return {}, {}, 0
    from bll import pdfium_guard

    turns: dict = {}
    unsure: dict = {}
    doc = None
    with pdfium_guard.held():
        try:
            doc = pdfium.PdfDocument(str(path))
            total = len(doc)
        except Exception as exc:  # noqa: BLE001 - 细节进日志，读的那一步自己会说
            print(f"[auto_orient] 打不开 {path}: {exc!r}", file=sys.stderr, flush=True)
            pdfium_guard.close_quietly(doc)
            return {}, {}, 0
    try:
        for i in range(min(total, max(0, int(max_pages)))):
            with pdfium_guard.held():
                page = doc[i]
                try:
                    turn, chars = _page_text_turn(page, raw)
                finally:
                    pdfium_guard.close_quietly(page)
            if turn is None:
                unsure[i] = chars
            elif turn:
                turns[i] = turn
    finally:
        with pdfium_guard.held():
            pdfium_guard.close_quietly(doc)
    return turns, unsure, total


def _scan_pages(path, unsure: dict) -> list:
    """判不了的那几页里，哪几页是扫描页（该问视觉模型）：没字的，或者字少到只可能是水印、整页又被一张图盖住的。
    图纸上横竖都有字（字不少、只是说不出主方向）的页不算。"""
    bare = [i for i, n in unsure.items() if n < TEXT_MIN_CHARS]
    thin = [i for i, n in unsure.items() if TEXT_MIN_CHARS <= n < WATERMARK_CHARS]
    if thin:
        try:
            from bll.dwg.pdf_classify import image_cover_of_pages
            from bll.formats.content import watermark_cover_floor

            # 与读的那一侧（`content._watermark_only_pages`）同一个门槛（2026-11-08：图只盖住六成的扫描页原先两边都漏）
            floor = watermark_cover_floor()
            covers = image_cover_of_pages(path, [i + 1 for i in thin])
            bare += [i for i in thin if covers.get(i + 1, 0.0) >= floor]
        except Exception:  # noqa: BLE001 - 判不出就只当没字的那几页是扫描页
            pass
    return sorted(bare)


def page_turn_by_vision(path, index: int, *, should_stop=None) -> tuple[int | None, str]:
    """渲这一页（照人看到的方向：pdfium 渲染本来就照 `/Rotate` 转），问视觉模型哪个方向是正的。
    回 (顺时针度数 / None, 没问成的原因)；按了停止回 (None, `STOPPED`)。"""
    from bll.formats import pdf_excel_scan as scan

    try:
        rgb, _scale = scan._render(Path(str(path)), int(index), RENDER_EDGE)  # noqa: SLF001
    except Exception as exc:  # noqa: BLE001 - 渲不出来就不问
        print(f"[auto_orient] 第 {index + 1} 页渲不出来 {path}: {exc!r}", file=sys.stderr, flush=True)
        return None, "渲不出来"
    return scan.ask_turn(rgb, should_stop)


#: 按了停止（同 `pdf_excel_scan` 的那一句）
def _stopped_word() -> str:
    from bll.formats import pdf_excel_scan as scan

    return scan._STOPPED  # noqa: SLF001


def _pages_said(pages) -> str:
    pages = sorted(int(p) + 1 for p in pages)
    return "、".join(str(p) for p in pages)


def _turned_said(turns: dict) -> str:
    """「第 1 页倒着、第 3、4 页横着，读之前转正了」。"""
    side = [i for i, t in turns.items() if t in (90, 270)]
    flip = [i for i, t in turns.items() if t == 180]
    bits = []
    if flip:
        bits.append(f"第 {_pages_said(flip)} 页倒着")
    if side:
        bits.append(f"第 {_pages_said(side)} 页横着")
    return "、".join(bits) + "，读之前转正了" if bits else ""


def upright_pdf(path, *, scan_pages: int = 5, vision: bool = True, should_stop=None,
                out_dir: Path | None = None) -> Oriented:
    """把这份 PDF 摆正：有文字层的页按字判，扫描页问视觉模型（`vision=False` 就不问）。
    一页都不用转时原样交回原件、一句话都不说。"""
    from bll.formats.pdf_rotate import rotated_pages_copy

    p = Path(str(path))
    out = Oriented(path=p)
    turns, unsure, _total = text_turns(p)
    scans = _scan_pages(p, unsure) if vision and unsure else []
    asked: dict = {}
    lost: list = []
    for i in scans[:max(0, int(scan_pages))]:
        if should_stop is not None and should_stop():
            out.stopped = True
            return out
        turn, why = page_turn_by_vision(p, i, should_stop=should_stop)
        if why == _stopped_word():
            out.stopped = True
            return out
        if turn is None:
            lost.append(i)
            continue
        asked[i] = turn
        if turn:
            turns[i] = turn
    rest = scans[max(0, int(scan_pages)):]
    if rest and asked:
        seen = set(asked.values())
        if len(seen) == 1 and not lost:
            only = next(iter(seen))
            for i in rest:
                if only:
                    turns[i] = only
            if only:
                out.notes.append(f"第 {_pages_said(rest)} 页没有逐页看方向，照前面几页转的")
        else:
            out.notes.append(f"第 {_pages_said(rest)} 页没有逐页看方向，前面几页的方向不一样，照原样读的")
    if lost:
        out.notes.append(f"第 {_pages_said(lost)} 页方向没判出来，照原样读的")
    if not turns:
        return out
    copy, said = rotated_pages_copy(p, turns, out_dir=out_dir)
    if said:
        out.notes.append(said.rstrip("。"))
        return out
    out.path = copy
    out.turns = dict(turns)
    out.notes.insert(0, _turned_said(turns))
    return out


# ---------------------------------------------------------------- 图片

def exif_upright(data: bytes) -> bytes:
    """照片带 EXIF 方向（手机竖着拍、相机转过）的照它摆正，交回 JPEG / PNG。没有方向、方向就是正的、读不了的原样交回。
    整理页与收件箱交给视觉模型的图都走它（`content._read_image`）：同一张照片两条路方向一致。"""
    try:
        from PIL import Image, ImageOps

        with Image.open(io.BytesIO(data)) as im:
            try:
                orient = int(im.getexif().get(0x0112) or 1)
            except Exception:  # noqa: BLE001
                orient = 1
            if orient in (0, 1):
                return data
            fmt = "PNG" if im.format == "PNG" else "JPEG"
            fixed = ImageOps.exif_transpose(im)
            buf = io.BytesIO()
            if fmt == "JPEG":
                fixed.convert("RGB").save(buf, format="JPEG", quality=92)
            else:
                fixed.save(buf, format="PNG")
            return buf.getvalue()
    except Exception as exc:  # noqa: BLE001 - 摆不正就照原样
        print(f"[auto_orient] 照 EXIF 摆正没成：{exc!r}", file=sys.stderr, flush=True)
        return data


def turn_image(data: bytes, turn: int) -> bytes:
    """顺时针转 `turn` 度，交回 PNG（转不动就原样）。"""
    if not int(turn or 0) % 360:
        return data
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as im:
            # PIL 的 rotate 是逆时针的：顺时针转 t 度 = 逆时针转 −t 度
            fixed = im.convert("RGB").rotate(-int(turn), expand=True)
            buf = io.BytesIO()
            fixed.save(buf, format="PNG")
            return buf.getvalue()
    except Exception as exc:  # noqa: BLE001
        print(f"[auto_orient] 图片转不动：{exc!r}", file=sys.stderr, flush=True)
        return data


def upright_image(data: bytes, *, vision: bool = True, should_stop=None) -> tuple[bytes, str, bool]:
    """图片摆正：(摆正之后的图, 说在明处的话, 是不是按了停止)。EXIF 那一步由读图片的时候做过了（`content._read_image`），
    这里只问视觉模型（`vision=False` 就原样交回）。"""
    if not vision:
        return data, "", False
    try:
        import numpy as np
        from PIL import Image

        with Image.open(io.BytesIO(data)) as im:
            rgb = np.array(im.convert("RGB"))
    except Exception as exc:  # noqa: BLE001 - 认不出是图就不问
        print(f"[auto_orient] 图片打不开：{exc!r}", file=sys.stderr, flush=True)
        return data, "", False
    from bll.formats import pdf_excel_scan as scan

    turn, why = scan.ask_turn(rgb, should_stop)
    if why == _stopped_word():
        return data, "", True
    if turn is None:
        return data, "方向没判出来，照原样读的", False
    if not turn:
        return data, "", False
    side = "倒着" if turn == 180 else "横着"
    return turn_image(data, turn), f"图片{side}，读之前转正了", False


__all__ = ["Oriented", "text_turns", "upright_pdf", "page_turn_by_vision", "exif_upright", "turn_image",
           "upright_image"]
