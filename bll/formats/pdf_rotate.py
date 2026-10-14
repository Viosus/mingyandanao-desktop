"""转换之前先把 PDF 摆正：渲一张预览图，把人选的旋转真正写进一份副本。

拍板（2026-09-18 用户）
----------------------
用户报「pdf 有些时候如果没有旋转过就读不出来了」，随后拍板做法：
**「很简单，pdf 在转换前给用户一个自动预览弹窗，让用户确定旋转就行。」**

为什么是「写一份转好的副本」而不是「往下游传一个角度」
------------------------------------------------------
下游要看这份 PDF 的地方有四处，各自对旋转的态度还不一样：
  · pdfium 抽文字 / 渲染 —— 渲染**照 `/Rotate` 转**（2026-10-14 实测更正：原先这里写「不应用」，预览因此多转了一次）；
    抽文字时倒着的页逐字倒读
  · pdfplumber 划表      —— **应用 `/Rotate`**
  · 整份直发给 qwen 让它自己 OCR —— 那是**平台在读这份文件**，我们传什么参数都没用
  · 判档 `classify_pdf`
往下游加一个 `rotate=` 形参，就要在这四处各写一遍、还要保证四处口径一致——
而第三处**根本传不进去**（文件是整份发出去的）。所以这里走「把 `/Rotate` 写进一份副本」：
这正是人在看图软件里转一下再另存的那个动作（用户现在的土办法），一次改完，
四条路看到的都是同一份摆正了的文件。

**不改原件**：副本落 `<data_root>/cache/rotated/`，按「原文件 + 大小 + 改动时间 + 角度」
取名，同一份文件转同一个角度第二次直接命中，不会越堆越多。

**逐页转（2026-10-14 用户「pdf要求用户的旋转的时候要把所有页用一列的方式列在旁边，用户可以一眼看到哪几页需要旋转，
也可以选择全部页一起旋转」）**：预览窗左边一列是所有页的缩略图，每一页各有自己的角度；确认之后 `apply_turns`
把每一页自己的角度写进同一份副本（复用 `rotated_pages_copy`，AI 收件箱自动摆正也走它，**签名别改**）。
副本名里算进了每一页转了多少，同一份文件换一种转法不会命中旧副本。缩略图多大、最多给几页渲缩略图在
`config/formats.yaml` 的 `pdf.rotate_thumb_px` / `pdf.rotate_thumb_max_pages`（`thumb_settings`，代码层同缺省）。

**这一页本来写着的 `/Rotate` 是起点**：人在预览里看到的本来就是转过之后的样子，人选的那一下叠在它上面
（`preview_png` 渲染时、`rotated_copy` 写副本时都是就地读这一页的 `/Rotate` 再加）。原先另有一个只读它的
`current_rotation`，生产代码一处都没调，2026-10-04 卡顿与瘦身第五波删了；用例改成自己问 pdfium。

纯 bll：零 Qt、不联网、不落库。
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

#: 允许的角度（顺时针度数）。PDF 的 `/Rotate` 本来就只认这四个
TURNS = (0, 90, 180, 270)

#: 预览图最长边（像素）。够看清方向就行，不必看清字——这一步问的是「正没正」
PREVIEW_MAX_PX = 1100


#: 方向确认窗那一列缩略图的缺省（`config/formats.yaml` 的 `pdf` 段读不到时用；两处同值，测试钉着）
THUMB_DEFAULTS = {
    "rotate_thumb_px": 120,          # 缩略图最长边（像素，按屏幕像素比再放大渲）
    "rotate_thumb_max_pages": 300,   # 最多给几页渲缩略图（再往后的页只摆页码，点了照样看大图、照样能转）
}


def thumb_settings() -> dict:
    """缩略图那两格，逐格读、坏值退回缺省（铁律 4：限值进配置，代码层同一份缺省——升级机器读不到新增的格）。"""
    try:
        from bll.config import load_formats_config

        raw = ((load_formats_config() or {}).get("pdf") or {})
    except Exception:      # noqa: BLE001 - 配置读不出就按缺省，方向确认窗不该因此打不开
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    out = dict(THUMB_DEFAULTS)
    for key, lo, hi in (("rotate_thumb_px", 48, 400), ("rotate_thumb_max_pages", 1, 5000)):
        got = raw.get(key)
        if isinstance(got, bool):
            continue
        try:
            out[key] = max(lo, min(hi, int(got)))
        except (TypeError, ValueError, OverflowError):
            continue
    return out


def _norm(deg) -> int:
    """归一成 0 / 90 / 180 / 270。认不出就当 0（不猜）。"""
    try:
        got = int(round(float(deg))) % 360
    except (TypeError, ValueError):
        return 0
    return got if got in TURNS else 0


def is_pdf(path: str | Path) -> bool:
    """这份文件是不是 PDF——**看内容不看后缀**（同格式页那条口径）。"""
    try:
        from bll.formats.sniff import sniff

        return str(sniff(Path(str(path))).kind or "").startswith("pdf")
    except Exception:      # noqa: BLE001 - 判不出就当不是，调用方不弹窗而已
        return False


def page_count(path: str | Path) -> int:
    """几页。读不出返回 0。"""
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return 0
    from bll import pdfium_guard

    with pdfium_guard.held():        # 开、数、关一段（bll/pdfium_guard）
        try:
            doc = pdfium.PdfDocument(str(path))
        except Exception:      # noqa: BLE001
            return 0
        try:
            return len(doc)
        finally:
            pdfium_guard.close_quietly(doc)


def preview_png(path: str | Path, *, page_no: int = 1, turn: int = 0,
                max_px: int = PREVIEW_MAX_PX) -> tuple[bytes, str]:
    """渲一页给人看。返回 (png 字节, 中文说明)；渲不出时字节为空、说明写清为什么。

    `turn` 是**人在预览窗里额外转的那一下**，叠在这一页本来的 `/Rotate` 上面
    ——渲染时一并传给 pdfium，所见即最终副本的样子。
    """
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return b"", "这台机器缺少 pypdfium2，看不了 PDF 预览。"
    from bll import pdfium_guard

    # 开、渲这一页、关是锁里的一段（bll/pdfium_guard；这扇窗在界面线程上，段要短）；
    # PNG 编码在段外做
    open_exc = None
    with pdfium_guard.held():
        try:
            doc = pdfium.PdfDocument(str(path))
        except Exception as exc:      # noqa: BLE001 - 细节进日志，界面给人话（下面说）
            doc, open_exc = None, exc
    if doc is None:
        print(f"[pdf_rotate] 打不开 {path}: {open_exc!r}", file=sys.stderr, flush=True)
        return b"", "这份 PDF 打不开——可能没传完、已损坏，或者加了打开口令。"
    try:
        with pdfium_guard.held():     # 开页一段（稠密图纸解析内容流零点一秒上下）
            total = len(doc)
            if total:
                idx = max(0, min(int(page_no) - 1, total - 1))
                page = doc[idx]
        if total:
            with pdfium_guard.held():     # 渲染一段
                try:
                    base = _norm(int(page.get_rotation()))
                    w, h = float(page.get_width()), float(page.get_height())
                    long_pt = max(w, h) or 1.0
                    scale = max(0.2, min(4.0, float(max_px) / long_pt))
                    # **只传人额外转的那一下**：pdfium 渲染本来就照这一页的 /Rotate 转（2026-10-14 实测：A4 写着
                    # /Rotate 90 的页渲出来是横的）。原先把本来的 /Rotate 再传一遍，写着 /Rotate 的页在预览里多转了一次
                    # ——人照着预览「转正」，写进副本的角度就是错的（同 `pdf_excel_scan._render` 2026-10-13 那条实测）
                    img = pdfium_guard.render_pil(page, scale=scale, rotation=_norm(turn))
                finally:
                    page.close()
        if not total:
            return b"", "这份 PDF 一页都没有。"
        import io

        buf = io.BytesIO()
        img.save(buf, format="PNG")
        said = f"第 {idx + 1} 页 / 共 {total} 页"
        if base:
            said += f"（这一页在 PDF 里本来就写着旋转 {base} 度）"
        return buf.getvalue(), said
    except Exception as exc:      # noqa: BLE001
        print(f"[pdf_rotate] 渲不出 {path} 第 {page_no} 页: {exc!r}", file=sys.stderr, flush=True)
        return b"", "这一页渲染不出来（文件可能损坏）。"
    finally:
        with pdfium_guard.held():
            pdfium_guard.close_quietly(doc)


def _cache_dir() -> Path:
    from bll.config import data_root

    return data_root() / "cache" / "rotated"


def _cache_name(p: Path, turn: int) -> str:
    """副本文件名：认「哪份文件 + 转了多少」。

    把大小与改动时间也算进去——同名文件被换过内容时不能命中旧副本
    （那会拿着上一份文件的内容去转，而且一个字都不会说）。
    """
    try:
        st = p.stat()
        sig = f"{p.resolve()}|{st.st_size}|{int(st.st_mtime)}|{turn}"
    except OSError:
        sig = f"{p}|{turn}"
    return hashlib.sha1(sig.encode("utf-8")).hexdigest()[:20] + ".pdf"


def rotated_pages_copy(path: str | Path, turns: dict, *, out_dir: Path | None = None) -> tuple[Path, str]:
    """逐页转：`turns` = {页序号（从 0 起）: 顺时针度数}，写进一份副本（AI 收件箱读之前自动摆正用，2026-10-14，
    `bll/formats/auto_orient`）。一页都不用转时原样返回原文件；写不出副本退回原文件并说为什么（同 `rotated_copy`）。
    副本名算进每一页转了多少——同一份文件换一种转法不会命中旧副本。"""
    p = Path(str(path))
    want = {int(i): _norm(t) for i, t in (turns or {}).items()}
    want = {i: t for i, t in want.items() if t and i >= 0}
    if not want:
        return p, ""
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return p, "这台机器缺少 pypdfium2，没能把这份 PDF 转正。"
    folder = out_dir or _cache_dir()
    sig = ",".join(f"{i}:{t}" for i, t in sorted(want.items()))
    try:
        folder.mkdir(parents=True, exist_ok=True)
        out = folder / _cache_name(p, sig)
        if out.is_file() and out.stat().st_size > 0:
            return out, ""
        from bll import pdfium_guard

        with pdfium_guard.held():
            doc = pdfium.PdfDocument(str(p))
            try:
                for i in range(len(doc)):
                    if i not in want:
                        continue
                    page = doc[i]
                    try:
                        page.set_rotation(_norm(int(page.get_rotation()) + want[i]))
                    finally:
                        page.close()
                    pdfium_guard.breathe()
                doc.save(str(out))
            finally:
                pdfium_guard.close_quietly(doc)
        if not out.is_file() or not out.stat().st_size:
            return p, "没能把这份 PDF 转正（写副本失败）。"
        return out, ""
    except Exception as exc:      # noqa: BLE001 - 细节进日志，界面给人话
        print(f"[pdf_rotate] 转不动 {p}: {exc!r}", file=sys.stderr, flush=True)
        return p, "没能把这份 PDF 转正（文件可能有写保护或已损坏）。"


def _pages_said(indices) -> str:
    return "、".join(str(int(i) + 1) for i in sorted(indices))


def turn_text(deg) -> str:
    """一个角度怎么说：90 →「顺时针转 90 度」、180 →「转 180 度」、270 →「逆时针转 90 度」、0 → 空串。
    预览窗的页码旁边、结果那一句都用它（一处说法）。"""
    return {90: "顺时针转 90 度", 180: "转 180 度", 270: "逆时针转 90 度"}.get(_norm(deg), "")


def turns_said(turns: dict, total: int = 0) -> str:
    """「第 1、3 页顺时针转 90 度，第 2 页转 180 度」；每一页都转了同一个角度时说「整份顺时针转 90 度」。
    只说事实（铁律 12）。`turns` = {页序号（从 0 起）: 顺时针度数}，0 度的页不算。"""
    want = {int(i): _norm(t) for i, t in (turns or {}).items()}
    want = {i: t for i, t in want.items() if t}
    if not want:
        return ""
    if total and len(want) == int(total) and len(set(want.values())) == 1:
        return "整份" + turn_text(next(iter(want.values())))
    bits = []
    for deg in (90, 180, 270):
        pages = [i for i, t in want.items() if t == deg]
        if pages:
            bits.append(f"第 {_pages_said(pages)} 页{turn_text(deg)}")
    return "，".join(bits)


def apply_turns(path: str | Path, turns: dict, *, total: int = 0,
                out_dir: Path | None = None) -> tuple[Path, str]:
    """把预览窗里**每一页自己的角度**写进一份副本，返回 (要拿去转的那份, 中文说明)。

    一页都不用转时原样返回原文件、一个字都不说（绝大多数单据本来就是正的）；写不出副本退回原文件并说清
    （同 `rotated_copy` 的口径：转出来的东西方向不对，比转不出来轻，但人得知道这一次没转成）。
    `total` 是这份一共几页（说「整份」要用；不给就自己数）。
    """
    p = Path(str(path))
    want = {int(i): _norm(t) for i, t in (turns or {}).items()}
    want = {i: t for i, t in want.items() if t and i >= 0}
    if not want:
        return p, ""
    out, why = rotated_pages_copy(p, want, out_dir=out_dir)
    if why or str(out) == str(p):
        return p, (why or "没能把这份 PDF 转正。").rstrip("。") + "，按原方向转的。"
    said = turns_said(want, total or page_count(p))
    return out, f"已按你选的方向转正：{said}。"


def rotated_copy(path: str | Path, turn: int, *, out_dir: Path | None = None) -> tuple[Path, str]:
    """把人选的角度写进一份副本，返回 (要拿去转的那份, 中文说明)。

    `turn == 0` 时**原样返回原文件**，一个字节都不动、也不复制
    ——绝大多数单据本来就是正的，不该为它们平白生一份副本。
    写不出副本时同样退回原文件并说清为什么：**转出来的东西方向不对，比转不出来轻**，
    但人得知道这一次没转成（铁律 6）。
    """
    p = Path(str(path))
    turn = _norm(turn)
    if not turn:
        return p, ""
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return p, "这台机器缺少 pypdfium2，没能把这份 PDF 转正，按原方向转的。"
    folder = out_dir or _cache_dir()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        out = folder / _cache_name(p, turn)
        if out.is_file() and out.stat().st_size > 0:
            return out, f"已按你选的方向（顺时针 {turn} 度）转正。"
        from bll import pdfium_guard

        # 开、逐页改角度、存、关都在锁里（bll/pdfium_guard）；页数多的逐页放一下
        with pdfium_guard.held():
            doc = pdfium.PdfDocument(str(p))
            try:
                for i in range(len(doc)):
                    page = doc[i]
                    try:
                        page.set_rotation(_norm(int(page.get_rotation()) + turn))
                    finally:
                        page.close()
                    pdfium_guard.breathe()
                doc.save(str(out))
            finally:
                pdfium_guard.close_quietly(doc)
        if not out.is_file() or not out.stat().st_size:
            return p, "没能把这份 PDF 转正（写副本失败），按原方向转的。"
        return out, f"已按你选的方向（顺时针 {turn} 度）转正。"
    except Exception as exc:      # noqa: BLE001 - 细节进日志，界面给人话
        print(f"[pdf_rotate] 转不动 {p}: {exc!r}", file=sys.stderr, flush=True)
        return p, "没能把这份 PDF 转正（文件可能有写保护或已损坏），按原方向转的。"
