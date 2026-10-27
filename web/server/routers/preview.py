"""预览窗（2026-10-26 网页版第 2 期），照电脑版 `ui/widgets/doc_viewer.py`：PDF 一页一张图，放大缩小、转、画笔都在浏览器里做，
**文件一个字节都不动**（同电脑版 `tests/test_pdf_highlight_readonly.py` 那条底线）。

- `GET files/{id}/pages`：逐页尺寸（点，`/Rotate` 已算进去，`pdf_render.open_info`）+ 预览窗的那几个限值（`formats.yaml`
  的 `preview` 段，`pdf_render.preview_settings`）+ 画笔六种颜色（`bll/widgets/viewer_text`，电脑版同一份）；
- `GET files/{id}/page/{n}?px=`：渲第 n 页（0 起），最长边 px 像素，PNG。渲出来的存进 `<data_root>/cache/web_preview/`
  （按文件编号、云端那一份的键与哈希、页、像素算名字：同一份文件换了内容就是另一个名字），下一次直接给。

取件同「取一份文件」那一条（`blobs.materialize`）：没上云的照实说取不到（网页上的服务器手里没有那份本机文件）。
pdfium 不是线程安全的：渲染走 `pdf_render.PageRenderer`，每一句都在 `pdfium_guard.held()` 里。
"""

from __future__ import annotations

import hashlib
import io
import os
import threading
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse

from web.server.db import not_found, open_conn
from web.server.deps import WebUser, current_user
from web.server.routers.resources import NOT_UPLOADED, _file_row

router = APIRouter()

#: 渲好的页放哪儿（数据盘里的缓存，随时可清）
CACHE_DIR = ("cache", "web_preview")
#: 浏览器要的像素数落到这几档里（同一页不为每一次缩放都渲一张）
PX_STEP = 200
PX_MIN = 200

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
        if not str(row.get("oss_key") or "").strip():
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


@router.get("/files/{fid}/pages")
def pages(fid: int, user: WebUser = Depends(current_user)) -> dict:
    """一份 PDF 的逐页尺寸（点），外加预览窗的那几个限值与画笔颜色。"""
    from bll.formats import pdf_render

    path, _row = _local(fid)
    sizes, said = pdf_render.open_info(path)
    if not sizes:
        raise HTTPException(status_code=422, detail=said)
    return {"pages": [[round(w, 2), round(h, 2)] for w, h in sizes], **_settings_json()}


def _bucket(px: int, max_px: int) -> int:
    px = max(PX_MIN, min(int(px), int(max_px)))
    return min(int(max_px), ((px + PX_STEP - 1) // PX_STEP) * PX_STEP)


@router.get("/files/{fid}/page/{n}")
def page(fid: int, n: int, px: int = Query(1600), user: WebUser = Depends(current_user)):
    from PIL import Image

    from bll.config import data_path
    from bll.formats import pdf_render

    path, row = _local(fid)
    s = pdf_render.preview_settings()
    px = _bucket(px, int(s["max_render_px"]))
    key = hashlib.sha1(f"{int(fid)}|{_identity(row)}|{int(n)}|{px}".encode("utf-8")).hexdigest()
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
