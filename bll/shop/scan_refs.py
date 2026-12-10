"""车间草稿本：扫描件 / 照片样的图纸，从图签里认出图号（2026-12-07 用户拍板「视觉模型认图签里的图号」）。

为什么有这一处
--------------
对图的判定表（`match.py`）第 1 条是「行上的图号 = 图框图号」，可图框图号要从图上读出来：DWG 读块属性、矢量 PDF 读文字层，
**扫描式 PDF 与图片一个字都没有**（`drawing_index` 把它们记成 `KIND_IMAGE`）。`docs/车间` 里山东金晶那四张任务单每行都写着
「图号：G05-050」，对应的图纸却是 56 页整页图片（每页一个图号印在图签角上、整页横着印在竖版纸上）——原先只能排单的人一页一页
指定 56 次。这里让视觉模型**照抄**每一页图签里的图号，程序拿去和任务单行上的图号逐字比。车间这条路原先「整条零模型」，
这是唯一的例外。

口径（别改松）
-------------
- **只抄、不给候选**：提示词里不列这一单有哪些图号（列了它会往候选上靠），抄回来什么程序就拿什么去比（`refs.candidates`，整词、
  逐字相等）；抄错一个字就对不上，留给排单的人指定——宁可少对，不许对错。
- **对上了也恒 pending**（`manifest.HOW_SCAN` 不在 `AUTO_RELEASE` 里）：排单的人在「核过」里一张任务单点一下才给工人。
- **只在有用时才认**：这一单的任务单行里写了图号、而这几个图号在图框与 PDF 文字里都没对上，才去认这一单里的图片 / 扫描页
  （`sync._apply` 判）。每页先问方向（`pdf_excel_scan.ask_turn`，四张小图）、转正了再问图号——一页两次调用。
- **按文件指纹缓存**（`<data_root>/cache/shop/scanref/<sha 前 24 位>-v<SCAN_VERSION>.json`）：认过的页不再认；模型答了
  （哪怕说没有图号）就记下；这一次没认成（没连上、没按格式回答）记时间，`scan.retry_hours` 之内不再认。
- 模型用不上（演示模式、没配齐）一页都不认，交回一句原因；`scan.workers` 写 0 = 整个不认。
- 界面上不说这是模型认的（2026-10-15 那条）：对图那一格写「图签上认出」。

纯 bll、零 Qt；读页走 `pdf_excel_scan._render`（pdfium 在锁里）。
"""

from __future__ import annotations

import io
import json
import logging
import os
import re
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

log = logging.getLogger(__name__)

#: 认法改了（提示词、转正的做法）就加一，老缓存自然作废
SCAN_VERSION = 1

_PROMPT = (
    "这是一张玻璃加工图纸（已经转正）。图签（标题栏，一般在图纸的一角，写着核定、校对、绘图、材料这些格子）里有一格是这张图的"
    "图号（图纸编号），通常由字母、数字、短横组成。\n"
    "请把这一格里**印上去的**编号原样照抄：一个字符都不要改、不要补、不要猜；手写在图上的字不算。"
    "看不清、没有图签、找不到图号就写空串。\n"
    "只回一个 JSON：{\"drawing_no\": \"照抄的图号\"}"
)
_STOPPED = "已停下"


@dataclass
class ScanResult:
    """一份图纸认出来的图号：`refs` 是 {页号: 照抄的图号}（空串 = 这一页模型说没有图号）；`said` 是没认全时的那一句原因。"""

    refs: dict = field(default_factory=dict)
    said: str = ""
    stopped: bool = False


def _cache_file(sha: str) -> Path:
    from bll.config import data_path

    return data_path("cache", "shop", "scanref") / f"{sha[:24]}-v{SCAN_VERSION}.json"


def _load(sha: str) -> dict:
    try:
        raw = json.loads(_cache_file(sha).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"refs": {}, "failed": {}}
    if not isinstance(raw, dict):
        return {"refs": {}, "failed": {}}
    refs = raw.get("refs") if isinstance(raw.get("refs"), dict) else {}
    failed = raw.get("failed") if isinstance(raw.get("failed"), dict) else {}
    return {"refs": {str(k): str(v) for k, v in refs.items()}, "failed": {str(k): str(v) for k, v in failed.items()}}


def _save(sha: str, data: dict) -> None:
    path = _cache_file(sha)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.part")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        log.warning("车间：扫描图纸的图号存不进缓存 %s：%s", path, exc)
        try:
            tmp.unlink()
        except OSError:
            pass


def _now() -> datetime:
    from bll.clock import now

    return now().replace(tzinfo=None)


def _cooling(stamp: str, hours: int) -> bool:
    try:
        when = datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        return False
    return _now() - when < timedelta(hours=hours)


def _page_rgb(path: Path, page_no: int, is_pdf: bool, edge: int):
    import numpy as np
    from PIL import Image

    if is_pdf:
        from bll.formats import pdf_excel_scan as scan

        rgb, _scale = scan._render(path, page_no - 1, edge)  # noqa: SLF001 - 同 auto_orient，pdfium 在它里面拿锁
        return rgb
    from bll.formats.auto_orient import exif_upright

    data = exif_upright(path.read_bytes())
    with Image.open(io.BytesIO(data)) as im:
        pil = im.convert("RGB")
        pil.thumbnail((edge, edge))
        return np.array(pil)


def _vision_ready() -> tuple:
    """看图的模型这会儿用不用得上：(能不能, 不能的原因)。不抛。"""
    from bll.ai import llm_client

    try:
        cfg = llm_client.load_llm_config() or {}
    except Exception:  # noqa: BLE001 - 读不出配置就当用不上
        return False, "模型配置读不出来"
    if cfg.get("mock"):
        return False, "模型是演示（mock）模式"
    base_url, model, key, _timeout = llm_client._pick_backend(cfg, True)  # noqa: SLF001 - 字段名只认它那一份
    if not base_url or not model or not key or str(key).startswith("TODO"):
        return False, "看图的模型没有配置"
    return True, ""


def _clean(text) -> str:
    text = re.sub(r"\s+", "", str(text or ""))
    return text if 0 < len(text) <= 40 else ""


def read_page(path, page_no: int, *, is_pdf: bool, edge: int, should_stop=None) -> tuple:
    """认一页：交回 (照抄的图号 / None, 没认成的原因)。None = 这一次没认成（下次再认）；空串 = 模型说这一页没有图号。"""
    from PIL import Image

    from bll.formats import pdf_excel_scan as scan

    try:
        rgb = _page_rgb(Path(str(path)), int(page_no), is_pdf, int(edge))
    except Exception as exc:  # noqa: BLE001 - 渲不出这一页就不认，细节进日志
        log.warning("车间：扫描图纸第 %s 页渲不出来 %s：%s", page_no, path, exc)
        return None, "这一页渲不出来"
    turn, why = scan.ask_turn(rgb, should_stop)
    if why == scan._STOPPED:  # noqa: SLF001
        return None, _STOPPED
    upright = scan._turned(rgb, turn) if turn else rgb  # noqa: SLF001
    buf = io.BytesIO()
    Image.fromarray(upright).convert("RGB").save(buf, format="JPEG", quality=90)
    obj, why = scan._ask(_PROMPT, [buf.getvalue()], int(edge), should_stop)  # noqa: SLF001
    if obj is None:
        return None, (_STOPPED if why == scan._STOPPED else (why or "没认出来"))  # noqa: SLF001
    return _clean(obj.get("drawing_no")), ""


def read_file(path, *, sha: str, page_nos, is_pdf: bool, conf: dict | None = None, should_stop=None,
              progress=None) -> ScanResult:
    """认一份图纸的这几页（`page_nos`）。认过的页从缓存拿；冷却期里的不认。永不抛。"""
    if conf is None:
        from bll.shop.config import settings

        conf = settings()
    sc = conf.get("scan") or {}
    workers, edge = int(sc.get("workers", 4)), int(sc.get("edge", 2000))
    out = ScanResult()
    sha = str(sha or "").lower()
    if not sha or workers <= 0:
        return out
    data = _load(sha)
    for k, v in data["refs"].items():
        if k.isdigit():
            out.refs[int(k)] = v
    todo = [int(n) for n in list(page_nos)[: int(sc.get("max_pages", 120))]
            if int(n) not in out.refs and not _cooling(data["failed"].get(str(int(n)), ""), int(sc.get("retry_hours", 6)))]
    if not todo:
        return out
    ok, why = _vision_ready()
    if not ok:
        out.said = why
        return out
    if progress is not None:
        progress(f"认图签上的图号（{len(todo)} 页）")
    whys: list = []

    def one(n: int):
        if should_stop is not None and should_stop():
            return n, None, _STOPPED
        got, reason = read_page(path, n, is_pdf=is_pdf, edge=edge, should_stop=should_stop)
        return n, got, reason

    with ThreadPoolExecutor(max_workers=min(workers, len(todo))) as pool:
        results = list(pool.map(one, todo))
    stamp = _now().isoformat(timespec="seconds")
    for n, got, reason in results:
        if got is None:
            if reason == _STOPPED:
                out.stopped = True
                continue
            data["failed"][str(n)] = stamp
            if reason and reason not in whys:
                whys.append(reason)
            continue
        data["refs"][str(n)] = got
        data["failed"].pop(str(n), None)
        out.refs[n] = got
    _save(sha, data)
    if whys:
        out.said = "；".join(whys[:2])
    return out


def wanted_refs(tasks, indexes) -> set:
    """这一单的任务单行上写着、在图框图号与 PDF 文字里都没对上的图号（`refs.norm` 之后）。空 = 不用认。"""
    from bll.shop import refs as refs_mod
    from bll.shop.drawing_index import KIND_PDF

    known: set = set()
    for index in indexes or ():
        for page in getattr(index, "pages", ()) or ():
            if page.ref:
                known.add(refs_mod.norm(page.ref))
            if getattr(index, "kind", "") == KIND_PDF:
                known.update(str(t) for t in page.tokens)
    out: set = set()
    for task in tasks or ():
        for row in getattr(task, "rows", ()) or ():
            for ref in getattr(row, "drawing_refs", ()) or ():
                if not any(c in known for c in refs_mod.candidates(ref)):
                    out.add(refs_mod.norm(ref))
    return out


def attach(indexes, paths: dict, *, conf: dict | None = None, should_stop=None, progress=None) -> list:
    """给这一单的图片 / 扫描页挂上认出来的图号（`DrawingPage.scan_ref`）。`paths` 是 {文件编号: 本机路径}。
    交回要说给排单的人听的几句（哪一份这一次没认全）。"""
    from bll.shop.drawing_index import KIND_IMAGE

    notes: list = []
    for index in indexes or ():
        if getattr(index, "kind", "") != KIND_IMAGE or not getattr(index, "ok", False):
            continue
        path = paths.get(index.file_id)
        if not path:
            continue
        is_pdf = Path(str(path)).suffix.lower() == ".pdf" or _looks_pdf(path)
        got = read_file(path, sha=index.sha, page_nos=[p.page_no for p in index.pages], is_pdf=is_pdf,
                        conf=conf, should_stop=should_stop, progress=progress)
        for page in index.pages:
            page.scan_ref = got.refs.get(page.page_no, "")
        if got.said:
            notes.append((index.name, got.said))
        if got.stopped:
            break
    return notes


def _looks_pdf(path) -> bool:
    try:
        with open(str(path), "rb") as fh:
            return fh.read(5) == b"%PDF-"
    except OSError:
        return False
