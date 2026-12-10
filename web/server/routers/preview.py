"""预览窗（2026-10-26 网页版第 2 期），照电脑版 `ui/widgets/doc_viewer.py`：PDF 一页一张图，放大缩小、转、画笔都在浏览器里做，
**文件一个字节都不动**（同电脑版 `tests/test_pdf_highlight_readonly.py` 那条底线）。

- `GET files/{id}/pages`：逐页尺寸（点，`/Rotate` 已算进去，`pdf_render.open_info`）+ 预览窗的那几个限值（`formats.yaml`
  的 `preview` 段，`pdf_render.preview_settings`）+ 画笔六种颜色（`bll/widgets/viewer_text`，电脑版同一份）；
- `GET files/{id}/page/{n}?px=`：渲第 n 页（0 起），最长边 px 像素，PNG。渲出来的存进 `<data_root>/cache/web_preview/`
  （按文件编号、云端那一份的键与哈希、页、像素算名字：同一份文件换了内容就是另一个名字），下一次直接给。
- **按来源**那一路（第 3 期，核对页双击跳原件用）：`preview/src/{来源}/pages|page/{n}|content|find`，来源是
  `lib-<文件编号>`（库里那一份，同上）或 `staged-<号>`（这个人自己交上来、还在暂存目录里的那一份，`web/server/staging.py`）。
  `find?q=&page=` 在那一页（没给页就每一页）找那串字，回矩形（点，原点左上、`/Rotate` 已算进去，与 `pages` 的尺寸同一个坐标）
  ——**点亮只画在浏览器的视图上**，文件一个字节都不动（同电脑版 `pdf_render.find`）；接在结果后面那半句照电脑版
  `viewer_text.highlight_said`。
- **Word 看文字**（2026-11-05 网页版对齐，同电脑版资源页 `_preview_docx`）：`GET files/{id}/docx_text`、
  `GET preview/src/{来源}/docx_text`——抽出全文（段落 + 表格按行拼，`viewer_text.docx_text_or_empty`，电脑版同一份）交回
  `{title, text, said}`；一个字都没读出来时 `text` 空、`said` 是那半句原因（`viewer_text.docx_empty`），浏览器照旧摆「下载」。
  只认 .docx（老 .doc 照旧下载）；不是 .docx 的 400。

取件同「取一份文件」那一条（`blobs.materialize`）：没上云的照实说取不到（网页上的服务器手里没有那份本机文件）——
例外同那一条（2026-11-08）：种子就在这台服务器上的知识库原件走 `materialize`（先补传，传不成交种子，`resources.kb_seed_here`）。
pdfium 不是线程安全的：渲染与找字走 `pdf_render.PageRenderer`，每一句都在 `pdfium_guard.held()` 里。
"""

from __future__ import annotations

import hashlib
import io
import mimetypes
import os
import re
import threading
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse

from web.server import staging
from web.server.db import bad_request, not_found, open_conn
from web.server.deps import WebUser, current_user
from web.server.routers.resources import INLINE_TYPES, NOT_UPLOADED, TEXT_TYPES, _file_row, kb_seed_here

router = APIRouter()

#: 渲好的页放哪儿（数据盘里的缓存，随时可清）
CACHE_DIR = ("cache", "web_preview")
#: 浏览器要的像素数落到这几档里（同一页不为每一次缩放都渲一张）
PX_STEP = 200
PX_MIN = 200
#: 来源的样子：lib-<编号> / staged-<号>
SRC_RE = re.compile(r"^(lib)-(\d{1,12})$|^(staged)-([0-9a-f]{24})$")
#: 来源认不出时那一句
BAD_SOURCE = "要预览的文件认不出来。"
#: 要看文字的不是一份 .docx 时那一句
NOT_DOCX = "这份文件不是 Word（.docx），看不了文字。"

#: 取过的件：(数据盘, 编号) → (云端键 + 哈希, 本机路径)。同一份文件翻页时不每一页都去核一次哈希
_PATHS: dict = {}
_PATHS_LOCK = threading.Lock()


def _identity(row: dict) -> str:
    return f"{row.get('oss_key') or ''}|{row.get('sha256') or ''}"


def _local(fid: int) -> tuple[Path, dict]:
    from bll.config import data_root
    from bll.store import blobs

    slot = (str(data_root()), int(fid))
    with open_conn() as conn:
        row = _file_row(conn, fid)
        if not str(row.get("oss_key") or "").strip() and not kb_seed_here(row):
            raise not_found(NOT_UPLOADED)
        ident = _identity(row)
        with _PATHS_LOCK:
            hit = _PATHS.get(slot)
        if hit and hit[0] == ident and Path(hit[1]).is_file():
            return Path(hit[1]), row
        path, said = blobs.materialize(conn, {"id": int(fid)})
    if not path:
        raise HTTPException(status_code=502, detail=said or NOT_UPLOADED)
    with _PATHS_LOCK:
        _PATHS[slot] = (ident, str(path))
    return Path(path), row


def parse_source(src: str) -> tuple[str, str]:
    """「lib-12」→ ("lib", "12")；「staged-<号>」→ ("staged", 号)。认不出抛 400。"""
    m = SRC_RE.match(str(src or ""))
    if not m:
        raise bad_request(BAD_SOURCE)
    return (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))


def source_path(user: WebUser, src: str) -> tuple[Path, str, str]:
    """一个来源 → (服务器上的路径, 缓存用的身份, 显示名)。库里那一份走 `_local`（看得见才给）；暂存的只认这个人自己的号。"""
    kind, value = parse_source(src)
    if kind == "lib":
        from bll.ai.tools import name_of

        path, row = _local(int(value))
        return path, f"lib|{int(value)}|{_identity(row)}", name_of(row) or f"文件{value}"
    path = staging.take(user, [value])[0]
    st = path.stat()
    return path, f"staged|{value}|{st.st_size}|{st.st_mtime_ns}", path.name


def _settings_json() -> dict:
    from bll.formats import pdf_render
    from bll.widgets import viewer_text

    s = pdf_render.preview_settings()
    return {
        "max_px": int(s["max_render_px"]),
        "boost": float(s["render_boost"]),
        "pen_px": int(s["pen_default_px"]),
        "pen_max_px": int(s["pen_max_px"]),
        "pen_colors": [{"name": n, "color": c} for n, c in viewer_text.PEN_COLORS],
        # 「第 {n} / {total} 页」（浏览器里填空，电脑版 viewer_text.page_label 同一句）
        "page_label": viewer_text.page_label(1, 2).replace("1", "{n}", 1).replace("2", "{total}", 1),
    }


@router.get("/preview/settings")
def settings(user: WebUser = Depends(current_user)) -> dict:
    """预览窗的那几个限值与画笔颜色（图片那一路用：图片的尺寸浏览器自己量）。"""
    return _settings_json()


def _pages_json(path: Path) -> dict:
    from bll.formats import pdf_render

    sizes, said = pdf_render.open_info(path)
    if not sizes:
        raise HTTPException(status_code=422, detail=said)
    return {"pages": [[round(w, 2), round(h, 2)] for w, h in sizes], **_settings_json()}


@router.get("/files/{fid}/pages")
def pages(fid: int, user: WebUser = Depends(current_user)) -> dict:
    """一份 PDF 的逐页尺寸（点），外加预览窗的那几个限值与画笔颜色。"""
    path, _row = _local(fid)
    return _pages_json(path)


def _bucket(px: int, max_px: int) -> int:
    px = max(PX_MIN, min(int(px), int(max_px)))
    return min(int(max_px), ((px + PX_STEP - 1) // PX_STEP) * PX_STEP)


def _render_page(path: Path, ident: str, n: int, px: int):
    from PIL import Image

    from bll.config import data_path
    from bll.formats import pdf_render

    s = pdf_render.preview_settings()
    px = _bucket(px, int(s["max_render_px"]))
    key = hashlib.sha1(f"{ident}|{int(n)}|{px}".encode("utf-8")).hexdigest()
    folder = Path(data_path(*CACHE_DIR))
    target = folder / f"{key}.png"
    if not target.is_file():
        sizes, said = pdf_render.open_info(path)
        if not sizes:
            raise HTTPException(status_code=422, detail=said)
        if not 0 <= int(n) < len(sizes):
            raise not_found(f"这份文件只有 {len(sizes)} 页。")
        w, h = sizes[int(n)]
        renderer = pdf_render.PageRenderer(path)
        try:
            got = renderer.render(int(n), px / max(w, h))
        except OSError as exc:
            from bll.errtext import said as _said

            raise HTTPException(status_code=422, detail=_said(exc)) from exc
        finally:
            renderer.close()
        if got is None:
            raise not_found(f"这份文件只有 {len(sizes)} 页。")
        data, width, height, stride = got
        image = Image.frombuffer("RGB", (width, height), data, "raw", "RGB", stride, 1)
        buf = io.BytesIO()
        image.save(buf, "PNG", optimize=False)
        folder.mkdir(parents=True, exist_ok=True)
        tmp = folder / f"{key}.{os.getpid()}.{threading.get_ident()}.tmp"
        tmp.write_bytes(buf.getvalue())
        os.replace(tmp, target)
    return FileResponse(target, media_type="image/png",
                        headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"})


def _docx_json(path: Path, name: str) -> dict:
    from bll.widgets import viewer_text

    if not str(name or "").lower().endswith(".docx"):
        raise bad_request(NOT_DOCX)
    text = viewer_text.docx_text_or_empty(path)
    return {"title": viewer_text.docx_title(name), "text": text,
            "said": "" if text.strip() else viewer_text.docx_empty(name) + "。"}


@router.get("/files/{fid}/docx_text")
def docx_text(fid: int, user: WebUser = Depends(current_user)) -> dict:
    """一份库里的 Word（.docx）的全文（同电脑版资源页「预览」一份 Word：看文字）。"""
    from bll.ai.tools import name_of

    path, row = _local(fid)
    return _docx_json(path, name_of(row) or str(row.get("file_name") or ""))


@router.get("/files/{fid}/page/{n}")
def page(fid: int, n: int, px: int = Query(1600), user: WebUser = Depends(current_user)):
    path, row = _local(fid)
    # 缓存名的身份照第 2 期（编号 + 云端键与哈希）：已经渲好的那些不作废
    return _render_page(path, f"{int(fid)}|{_identity(row)}", n, px)


# ── 按来源（第 3 期） ────────────────────────────────────────────────────


@router.get("/preview/src/{src}/pages")
def src_pages(src: str, user: WebUser = Depends(current_user)) -> dict:
    path, _ident, _name = source_path(user, src)
    return _pages_json(path)


@router.get("/preview/src/{src}/page/{n}")
def src_page(src: str, n: int, px: int = Query(1600), user: WebUser = Depends(current_user)):
    path, ident, _name = source_path(user, src)
    return _render_page(path, ident, n, px)


@router.get("/preview/src/{src}/docx_text")
def src_docx_text(src: str, user: WebUser = Depends(current_user)) -> dict:
    path, _ident, name = source_path(user, src)
    return _docx_json(path, name)


@router.get("/preview/src/{src}/content")
def src_content(src: str, inline: bool = Query(False), user: WebUser = Depends(current_user)):
    """一个来源的整份文件：库里那一份同 `files/{id}/content`；暂存的那一份照原名交出去（PDF 与图片 inline 时直接看）。"""
    kind, value = parse_source(src)
    if kind == "lib":
        from web.server.routers.resources import file_content

        return file_content(int(value), inline=inline, user=user)
    path, _ident, name = source_path(user, src)
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    show_inline = bool(inline) and (ext in INLINE_TYPES or ext in TEXT_TYPES)
    media = INLINE_TYPES.get(ext) if (show_inline and ext in INLINE_TYPES) else (
        "text/plain; charset=utf-8" if show_inline else (mimetypes.guess_type(name)[0] or "application/octet-stream"))
    ascii_name = name.encode("ascii", "replace").decode("ascii").replace('"', "_")
    headers = {
        "Content-Disposition": f"{'inline' if show_inline else 'attachment'}; filename=\"{ascii_name}\"; "
                               f"filename*=UTF-8''{quote(name)}",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
    }
    return FileResponse(path, media_type=media, headers=headers)


@router.get("/preview/src/{src}/find")
def src_find(src: str, q: str = Query(""), page: int = Query(0), user: WebUser = Depends(current_user)) -> dict:
    """在第 `page` 页（1 起；0 = 每一页）找 `q`：回 {hits, pages: {页序号(0 起): [[x, y, 宽, 高]…]}, said}。
    找不到是正常结果（hits 0，said 照实说只停到了页）。"""
    from bll.formats import pdf_render
    from bll.widgets.viewer_text import highlight_said

    needle = str(q or "").strip()
    if not needle:
        return {"hits": 0, "pages": {}, "said": ""}
    path, _ident, _name = source_path(user, src)
    sizes, said = pdf_render.open_info(path)
    if not sizes:
        raise HTTPException(status_code=422, detail=said)
    wanted = [int(page) - 1] if 0 < int(page) <= len(sizes) else list(range(len(sizes)))
    renderer = pdf_render.PageRenderer(path)
    hits = 0
    found: dict = {}
    try:
        for i in wanted:
            n, rects = renderer.find(i, needle)
            if n:
                hits += int(n)
                found[str(i)] = [[round(x, 2), round(y, 2), round(w, 2), round(h, 2)] for x, y, w, h in rects]
    finally:
        renderer.close()
    return {"hits": hits, "pages": found, "said": highlight_said(needle, hits, True)}
