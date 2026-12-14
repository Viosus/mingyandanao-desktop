"""核对里的 CAD 图纸画成 PDF：给叠图比（`picture_diff`）与核对员放大看（`agent` 的 look）用（2026-12-14）。

用户原话（同日，问「现在还支持所有格式的核对嘛」之后）：「cad文件必须要能叠图比和放大看。」
在此之前 DWG / DXF 进核对只读图上的字与玻璃（`from_files._read_drawing`），叠图比与核对员的 look 都不收
（`picture_diff` 文件头写着「渲成图要几分钟、按小图分页」）——两版 CAD 加工图只比得了读出来的字，图形本身没比，
同一天那组 JPG 里「孔还画在 352 的位置」这种事放到 CAD 上就查不出来。

怎么画
------
- 交给整理页「转 PDF」那一份（`bll/dwg/to_pdf.render_pdf`，分页 auto：按图框 / 视口一张小图一页，切不出退布局，
  再退整张一页），本模块不另画一份：分页、裁切、中文字体、白色遮罩都是那边现成的，两处看到的是同一张图。
- 画出来的 PDF 按图纸内容（sha256）存在 `<data_root>/cache/check_cad/`：叠图比画过、核对员再看、下一次再核同一份
  都不重画。那个目录随时可清（清了下一次重画），留最近 `_KEEP` 份。写完整再换上去，不会读到半份。
- 同一份图纸两件活同时要（网页版几个人同时核、叠图比与核对员）只画一次：每份一把锁，后到的等前一个画完直接用。
- 上限照核对自动读图那一道（`drawings.auto_read_limits` 的 `max_dxf_mb`，2026-10-04 用户拍板；DWG 量的是转出来的
  那份 DXF）：超了不画，如实说。页数上限是 `to_pdf` 自己那一道（超了整份不出，不截断）。
- 画不成（DWG 转不成 DXF、图里没有能画的、按了停止）回原因，不抛；停下来的不记，下一次照常画。

零 Qt、不连库、不碰模型；只写 `cache/check_cad/`。
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path

#: 进核对时 `BoxFile.fmt` 是这两种的，就是 CAD 图纸（`from_files._read_drawing`）
CAD_FMTS = ("dwg", "dxf")
#: 画法改了（`to_pdf` 分页、配字体的口径变了）就加一，老的那批自然不认
_REV = 1
#: `cache/check_cad/` 里最多留几份（按最近用过的留）
_KEEP = 40

_GUARD = threading.Lock()
_LOCKS: dict = {}
#: 这个程序开着时问过的：(路径, 大小, 改动时间) → CadPdf（画成的、画不成的都记，停下来的不记）
_MEMO: dict = {}


@dataclass
class CadPdf:
    """一份 CAD 图纸画成的 PDF。`path` 空 = 没画成，`note` 是原因；画成了 `note` 也可能有一句（整张排成了一页……）。"""

    path: str = ""
    pages: int = 0
    titles: list = field(default_factory=list)
    mode: str = ""
    note: str = ""
    stopped: bool = False

    @property
    def ok(self) -> bool:
        return bool(self.path)


def is_cad(fmt) -> bool:
    return str(fmt or "").lower() in CAD_FMTS


def clear_memo() -> None:
    with _GUARD:
        _MEMO.clear()


def _cache_dir() -> Path:
    from bll.config import data_path

    return Path(data_path("cache", "check_cad"))


def _stat_key(p: Path):
    try:
        st = p.stat()
    except OSError:
        return None
    return os.path.normcase(os.path.abspath(str(p))), st.st_size, st.st_mtime_ns


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:32]


def _lock(key: str) -> threading.Lock:
    with _GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = _LOCKS[key] = threading.Lock()
        return lock


def _stopped(should_stop) -> bool:
    if should_stop is None:
        return False
    try:
        return bool(should_stop())
    except Exception:  # noqa: BLE001 - 停止判据自己出错就当没按
        return False


def _take_lock(lock: threading.Lock, should_stop) -> bool:
    """拿到锁回 True；等着的时候按了停止回 False（别的活正画着这一份，最长几分钟，停止要当场管用）。"""
    while not lock.acquire(timeout=0.25):
        if _stopped(should_stop):
            return False
    return True


def _too_big(p: Path, should_stop) -> tuple[str, Path]:
    """超了核对自动读图那道上限回原因；DWG 先转成 DXF（转换有自己的缓存，读图时多半已经转过）再量。
    回 (原因, 拿去画的那一份)。"""
    from bll.drawings import auto_read_limits

    limit = float(auto_read_limits().get("max_dxf_mb") or 0)
    src = p
    if p.suffix.lower() == ".dwg":
        from bll.dwg.service import convert_dwg_to_dxf

        src = Path(convert_dwg_to_dxf(p, should_stop=should_stop))
    if limit > 0:
        mb = src.stat().st_size / (1024.0 * 1024.0)
        if mb > limit:
            what = "转出来的 DXF" if src is not p else "这份 DXF"
            return f"{what}有 {mb:.0f} MB，超过核对自动读图的上限 {limit:.0f} MB，没画成图。", src
    return "", src


def _prune(folder: Path) -> None:
    """留最近用过的 `_KEEP` 份；画到一半程序被关掉留下的半份（`.part`，一个钟头以前的）一起删。"""
    import time

    try:
        pdfs = sorted(folder.glob("*.pdf"), key=lambda f: f.stat().st_mtime, reverse=True)
        stale = [f for f in folder.glob("*.part") if time.time() - f.stat().st_mtime > 3600]
    except OSError:
        return
    for old in pdfs[_KEEP:]:
        stale += [old, old.with_suffix(".json")]
    for f in stale:
        try:
            f.unlink()
        except OSError:
            pass


def _from_disk(pdf: Path) -> CadPdf | None:
    meta = pdf.with_suffix(".json")
    if not (pdf.is_file() and meta.is_file()):
        return None
    try:
        got = json.loads(meta.read_text(encoding="utf-8"))
        os.utime(pdf, None)                      # 最近用过：清理时留它
    except (OSError, ValueError):
        return None
    return CadPdf(path=str(pdf), pages=int(got.get("pages") or 0), titles=list(got.get("titles") or []),
                  mode=str(got.get("mode") or ""), note=str(got.get("note") or ""))


def pdf_of(path, *, should_stop=None, progress=None) -> CadPdf:
    """这份 CAD 图纸画成的 PDF（画过的直接拿）。`progress(str)` 收 `to_pdf` 那几句（「正在读图……」「正在排版：第 i / n 页……」）。
    不抛。"""
    p = Path(str(path))
    skey = _stat_key(p)
    if skey is None:
        return CadPdf(note="找不到这份图纸。")
    with _GUARD:
        hit = _MEMO.get(skey)
    if hit is not None and (not hit.ok or Path(hit.path).is_file()):
        return hit
    try:
        got = _pdf_of(p, should_stop, progress)
    except Exception as exc:  # noqa: BLE001 - 细节进日志，给人一句
        from bll import errtext

        print(f"[cad_pages] 画 {p} 出错: {exc!r}", file=sys.stderr, flush=True)
        got = CadPdf(note=f"这份图纸没画成图：{errtext.said(exc)}")
    if not got.stopped:
        with _GUARD:
            _MEMO[skey] = got
    return got


def _pdf_of(p: Path, should_stop, progress) -> CadPdf:
    from bll.dwg.channels import DwgStopped

    folder = _cache_dir()
    name = f"{_sha(p)}-r{_REV}"
    pdf = folder / f"{name}.pdf"
    hit = _from_disk(pdf)
    if hit is not None:
        return hit
    lock = _lock(name)
    if not _take_lock(lock, should_stop):
        return CadPdf(note="已停下。", stopped=True)
    try:
        hit = _from_disk(pdf)                    # 等锁的时候别的活已经画好了
        if hit is not None:
            return hit
        try:
            why, src = _too_big(p, should_stop)
        except DwgStopped:
            return CadPdf(note="已停下。", stopped=True)
        except Exception as exc:  # noqa: BLE001 - DWG 转不成 DXF：说人话
            from bll import errtext

            return CadPdf(note=f"这份 DWG 转不成 DXF，没画成图：{errtext.said(exc)}")
        if why:
            return CadPdf(note=why)
        from bll.dwg.to_pdf import render_pdf

        folder.mkdir(parents=True, exist_ok=True)
        part = folder / f"{name}.{uuid.uuid4().hex[:8]}.part"
        res = render_pdf(src, part, mode="auto", should_stop=should_stop, progress=progress)
        if res.stopped:
            return CadPdf(note="已停下。", stopped=True)
        if not res.ok or not part.is_file():
            try:
                part.unlink()
            except OSError:
                pass
            return CadPdf(note=res.note or "这份图纸没画成图。")
        note = "；".join(x for x in res.flags if x)
        pdf.with_suffix(".json").write_text(json.dumps(
            {"pages": res.pages, "titles": list(res.titles), "mode": res.mode, "note": note},
            ensure_ascii=False), encoding="utf-8")
        os.replace(part, pdf)
        _prune(folder)
        return CadPdf(path=str(pdf), pages=int(res.pages), titles=list(res.titles), mode=res.mode, note=note)
    finally:
        lock.release()


__all__ = ["CAD_FMTS", "CadPdf", "clear_memo", "is_cad", "pdf_of"]
