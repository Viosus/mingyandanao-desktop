"""Excel 编辑页在服务器上的工作副本（2026-10-26 网页版第 2 期），照电脑版 `activity/excel_activity.py`。

电脑版打开一份库里的表是 `blobs.materialize` 取回本机缓存（`cache/blobs/<键>`），**直接改那一份**，保存后
`blobs.resync_if_changed(..., on_moved=)` 回传云端、缓存搬到新键。服务器上不能照抄：缓存是这家厂所有人共用的一份，
两个人同时开着同一份表、一个人存了，缓存就被搬走了，另一个人的下一次保存「找不到文件」；写到一半的那几秒别人取件
一核哈希就把它删掉重取。所以这里每打开一次就在**这个人自己的目录**（`<data_root>/web/users/<人>/excel/<号>/`）复制一份
工作副本，读、改、备份（`write_cells` 的 .bak）都在副本上，保存后用同一个 `resync_if_changed(local_path=副本)` 回传——
回传、改 `files` 那一行、记更改记录的判据一个字没换。

保存前比一下库里那一行（`files.sha256`）还是不是打开时那一份：别处（另一个网页、另一台电脑）在你打开之后存过，就不写，
回来问「仍然保存」（把你改的那几格写进别处改过的那一份）还是重新载入——电脑版没有这一问（每台机器各一份缓存）。

几条口径（与电脑版 2026-10-12 修过的那几处一一对应，别退回去）：
- 第二次保存照样存得上：副本的路径不变；回传那一步判「比基准新」要 mtime 比库里那一格新一秒以上，同一秒里连存两次时
  副本的 mtime 往后挪到够格（它就是刚写的那一份，不是躺着的老备份）；
- 数字按数字写（`num_or_text`）、清空一格写 None；只写人改过的那几格；
- 保存会丢东西（`lossy`）时没带「照样保存」一格不写；
- 老 .xls 只能看，「转成 xlsx」登记成库里新的一份（`bll/excel/library.register_copy`）。
回传没成时副本里的改动留着（`unsynced`），之后读别的分表不拿库里那一份盖掉它，下一次保存再回传。

知识库原件（2026-11-08，`customer_overview.is_kb_original`）只能看：保存与「转成 xlsx」之前就拒（`blobs.KB_READONLY_SAID`），
一格不写、不另登记——回传本来就拒 kb 行；转出来的那一份会是一份谁都看得见的业务文件，看不到知识库的人也就看见了原件的内容。
"""

from __future__ import annotations

import os
import re
import secrets
import shutil
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from bll.excel import page_text as pt

SID_RE = re.compile(r"^[0-9a-f]{24}$")
#: 一个人最多同时开着几份（再开就把最久没动的那份收掉）
MAX_PER_PERSON = 6
#: 工作目录里认不出主的（进程重启丢了记录），放了这么久就扫掉
ORPHAN_KEEP_S = 120.0
#: 多久没人动过的工作副本收掉（谁再开一份时顺手扫；里面没回传成的改动随之没了——那一次保存时已经照实说过没回传）
IDLE_KEEP_S = 12 * 3600.0
#: 一次最多改多少格（界面那一下保存；电脑版不设上限，这里只挡写坏了的请求）
MAX_CELLS = 100000
FILE_GONE = "要找的文件不存在，可能已经被删掉了。"
BAD_CELLS = "改动里有一格的位置认不出，一格都没改。"
NOT_EDITED = "没有给出要改的单元格。"


class Refused(Exception):
    """做不了、说得出原因的（找不到、看不到、没上云、读不出）：接口照这句话回，不算出错。"""


@dataclass
class Work:
    sid: str
    owner: str
    file_id: int
    name: str
    folder: Path
    path: Path
    #: 副本取自库里哪一版（`files.sha256`）
    copy_sha: str
    #: 副本里有存过但还没回传成的改动
    unsynced: bool = False
    #: {(分表, 图的引用): PNG 缩略}
    thumbs: dict = field(default_factory=dict)
    lock: threading.RLock = field(default_factory=threading.RLock)
    touched: float = field(default_factory=time.time)


class WorkStore:
    """这个进程里开着的工作副本（按号记，只认开它的那个人）。"""

    def __init__(self) -> None:
        self._items: dict[str, Work] = {}
        self._lock = threading.Lock()

    def get(self, owner: str, sid: str) -> Optional[Work]:
        if not SID_RE.match(str(sid or "")):
            return None
        with self._lock:
            work = self._items.get(sid)
        if work is None or work.owner != owner:
            return None
        work.touched = time.time()
        return work

    def add(self, work: Work) -> None:
        cutoff = time.time() - IDLE_KEEP_S
        with self._lock:
            self._items[work.sid] = work
            mine = sorted((w for w in self._items.values() if w.owner == work.owner), key=lambda w: w.touched)
            extra = [w for w in mine if w.sid != work.sid][:max(0, len(mine) - MAX_PER_PERSON)]
            idle = [w for w in self._items.values() if w.touched < cutoff and w.sid != work.sid]
        for old in extra + idle:
            self.drop(old)

    def drop(self, work: Work) -> None:
        if not work.lock.acquire(blocking=False):
            return                                # 正在用（另一件任务在读写它）：下一次再收
        try:
            with self._lock:
                if self._items.get(work.sid) is work:
                    del self._items[work.sid]
            shutil.rmtree(work.folder, ignore_errors=True)
        finally:
            work.lock.release()

    def unsynced_of(self, owner: str, fid: int) -> Optional[Work]:
        """这个人开过的这一份里、存过却没回传成的那一份（最近动过的）：再打开时接着用它，存下的改动不丢。"""
        with self._lock:
            mine = [w for w in self._items.values() if w.owner == owner and w.file_id == int(fid) and w.unsynced]
        if not mine:
            return None
        work = max(mine, key=lambda w: w.touched)
        work.touched = time.time()
        return work

    def known(self) -> set:
        with self._lock:
            return set(self._items)


WORKS = WorkStore()


def root_for(user) -> Path:
    from bll.context import user_dir

    return user_dir("excel", ctx=user.ctx)


def sweep_orphans(root: Path, known: set, keep_s: float = ORPHAN_KEEP_S) -> int:
    """扫掉 `root` 底下认不出主的号目录（进程重启前开的那些）。回扫掉几个。"""
    removed = 0
    cutoff = time.time() - float(keep_s)
    try:
        entries = list(Path(root).iterdir())
    except OSError:
        return 0
    for d in entries:
        if not d.is_dir() or not SID_RE.match(d.name) or d.name in known:
            continue
        try:
            if d.stat().st_mtime >= cutoff:
                continue
        except OSError:
            continue
        shutil.rmtree(d, ignore_errors=True)
        removed += 1
    return removed


# ---------------------------------------------------------------- 库里那一行

def visible_row(conn, fid: int) -> dict:
    """这个人看得见的那一行（只看标过信息收集完全的账号看不见别处的文件）。看不见 / 没有就 Refused。
    知识库原件按它自己那几条判、按原因说（2026-11-08，`hidden_file_said(conn, fid)`）。"""
    from bll.store.customer_overview import hidden_file_ids, hidden_file_said

    row = conn.execute("SELECT * FROM files WHERE id = ?", (int(fid),)).fetchone()
    if row is None:
        raise Refused(FILE_GONE)
    row = dict(row)
    if int(fid) in hidden_file_ids(conn, [int(fid)], rows=[row]):
        raise Refused(hidden_file_said(conn, int(fid)) + "。")
    return row


def _refuse_kb_original(row: dict) -> None:
    """知识库原件只能看（见文件头末段）：要写之前拒。"""
    from bll.store.blobs import KB_READONLY_SAID
    from bll.store.customer_overview import is_kb_original

    if is_kb_original(row):
        raise Refused(KB_READONLY_SAID)


def _server_has_body(row: dict) -> bool:
    """服务器拿得到这份的本体吗：上了云的；记着取件网址的（取件时先补传）；本体就在这台服务器上的（网页上传进来、
    还没上成云的那一份）。别的机器盘上那份路径在服务器上没有，不去碰（同资源页「没上云的网页上取不到」）。"""
    if str(row.get("oss_key") or "").strip():
        return True
    src = str(row.get("src_path") or "").strip()
    if src.lower().startswith(("http://", "https://")):
        return True
    for key in ("archive_path", "src_path"):
        raw = str(row.get(key) or "").strip()
        if raw and not raw.lower().startswith(("http://", "https://")):
            try:
                if Path(raw).is_file():
                    return True
            except OSError:
                continue
    return False


def _in_cache(path: str) -> bool:
    from bll.config import data_path

    try:
        return Path(path).resolve().is_relative_to(Path(data_path("cache", "blobs")).resolve())
    except (OSError, ValueError):
        return False


def display_name(row: dict, fallback: str = "") -> str:
    from bll.ai.tools import name_of

    return name_of(row) or fallback or f"文件{row.get('id')}"


def fresh_copy(conn, user, row: dict) -> tuple[Work, dict, str]:
    """从库里那一版取回本体、复制成这个人自己的一份工作副本。回 (副本, 取件之后重读的那一行, 取件那一句——
    只在读的不是云端那一份时才有：没上成云、读的是服务器上那一份时说一句为什么)。"""
    from bll.store import blobs
    from web.server import staging

    if not _server_has_body(row):
        raise Refused(pt.NOT_UPLOADED)
    fid = int(row["id"])
    path, note = blobs.materialize(conn, {"id": fid})
    if not path:
        raise Refused(note or pt.NOT_UPLOADED)
    row = visible_row(conn, fid)          # 取件时可能先补传了一次（oss_key 变了）
    name = display_name(row, Path(path).name)
    suffix = Path(path).suffix or Path(name).suffix
    stem = Path(staging.safe_name(name)).stem or "未命名"
    root = root_for(user)
    sweep_orphans(root, WORKS.known())
    sid = secrets.token_hex(12)
    folder = root / sid
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{stem}{suffix}"
    shutil.copy2(path, target)
    work = Work(sid=sid, owner=user.key, file_id=fid, name=name, folder=folder, path=target,
                copy_sha=str(row.get("sha256") or ""))
    WORKS.add(work)
    shown = "" if _in_cache(path) else str(note or "")
    return work, row, shown


def ensure(conn, user, fid: int, sid: str = "") -> tuple[Work, dict, str]:
    """这一次要用的工作副本：开着的那一份还是库里那一版（或里面有还没回传成的改动）就接着用，否则新开一份。"""
    row = visible_row(conn, fid)
    work = WORKS.get(user.key, sid) or WORKS.unsynced_of(user.key, fid)
    if work is not None and not work.path.is_file():
        WORKS.drop(work)                          # 副本被人从盘上清掉了：当没有
        work = None
    current = str(row.get("sha256") or "")
    if work is not None and work.file_id == int(fid) and (work.copy_sha == current or work.unsynced):
        return work, row, ""
    if work is not None and work.file_id == int(fid):
        WORKS.drop(work)
    return fresh_copy(conn, user, row)


# ---------------------------------------------------------------- 读

def _pairs(mapping: dict) -> list:
    return [[int(k), v] for k, v in sorted(mapping.items())]


def grid_of(work: Work, sheet: str, data: dict) -> dict:
    """`read_sheet` 读出来的那一份 → 浏览器摆表格要的样子（字一律照电脑版 `shown_value` 的写法）。缩略图记在副本上。"""
    rows = data.get("rows") or []
    cell_images = data.get("cell_images") or {}
    styles = data.get("styles") or {}
    formulas = data.get("formulas") or {}
    n_rows = max(len(rows), 1)
    n_cols = max((len(r) for r in rows), default=1)
    text = []
    for r in range(n_rows):
        row = rows[r] if r < len(rows) else []
        text.append([pt.shown_value(row[c] if c < len(row) else "", (r, c) in cell_images) for c in range(n_cols)])
    merges = []
    for r0, c0, rs, cs in data.get("merges") or []:
        if (rs > 1 or cs > 1) and r0 < n_rows and c0 < n_cols:
            merges.append([int(r0), int(c0), int(min(rs, n_rows - r0)), int(min(cs, n_cols - c0))])
    widths = {int(c): pt.column_px(w) for c, w in (data.get("col_widths") or {}).items() if 0 <= int(c) < n_cols}
    heights = {int(r): pt.row_px(h) for r, h in (data.get("row_heights") or {}).items() if 0 <= int(r) < n_rows}
    thumbs = data.get("image_thumbs") or {}
    images = []
    for (r, c), ref in cell_images.items():
        thumb = thumbs.get(ref)
        if thumb and 0 <= r < n_rows and 0 <= c < n_cols:
            work.thumbs[(sheet, str(ref))] = thumb
            images.append({"row": int(r), "col": int(c), "ref": str(ref)})
    for img in data.get("images") or []:
        r, c, ref, thumb = int(img["row"]), int(img["col"]), str(img["ref"]), img.get("thumb") or b""
        if thumb and 0 <= r < n_rows and 0 <= c < n_cols:
            work.thumbs[(sheet, ref)] = thumb
            images.append({"row": r, "col": c, "ref": ref})
    return {
        "sheet": sheet,
        "n_rows": n_rows,
        "n_cols": n_cols,
        "columns": [pt.col_letter(c + 1) for c in range(n_cols)],
        "rows": text,
        "styles": [[int(r), int(c), dict(st)] for (r, c), st in sorted(styles.items()) if r < n_rows and c < n_cols],
        "merges": merges,
        "col_widths": _pairs(widths),
        "row_heights": _pairs(heights),
        "formulas": [[int(r), int(c), pt.formula_said(v)] for (r, c), v in sorted(formulas.items())
                     if (r, c) not in cell_images],
        "images": images,
        "image_cells": [[int(r), int(c)] for (r, c) in sorted(cell_images)],
        "image_count": int(data.get("image_count") or 0),
    }


def load_sheet(work: Work, sheet: str, focus=None) -> tuple[Optional[dict], str]:
    """摆一张分表（电脑版 `_load_sheet`）。回 (表格, 那一句)；读不出时表格为 None、那一句是原因。"""
    from bll.excel.session import read_sheet

    data, said = read_sheet(str(work.path), sheet)
    if data is None:
        return None, said
    grid = grid_of(work, sheet, data)
    said = pt.opened(work.name, sheet, data.get("truncated") or "", grid["image_count"])
    grid["focus"] = None
    if focus:
        r0, c0, fsaid = pt.focus_target(focus, grid["n_rows"], grid["n_cols"])
        if r0 is not None:
            grid["focus"] = {"row": r0, "col": c0}
        said = f"{said}　{fsaid}".strip()
    return grid, said


def open_book(conn, user, fid: int, *, sid: str = "", sheet: str = "", focus=None, wrap=None) -> dict:
    """打开一份表（电脑版 `open_path`）：工作副本 → 能不能改 → 摆第一张（或点名的那张）分表。那一句的先后照电脑版：
    摆出来那一句，点名的分表不在就换成「没有叫…的分表」，只能看就换成为什么只能看；读的不是云端那一份时取件那一句在前
    （电脑版 `fetch_then` 那样）。`wrap(那一句)` 由调用方把它包成自己的那一句（导入 / 转成 xlsx 之后那一句）。"""
    from bll.excel.session import inspect_book
    from bll.parsers.registry import detect_format

    work, _row, note = ensure(conn, user, fid, sid)

    def said_of(text: str) -> str:
        if wrap is not None:
            return wrap(text)
        return f"{note} {text}".strip() if note else text

    with work.lock:
        base = {"ok": True, "sid": work.sid, "file_id": work.file_id, "name": work.name,
                "base_sha": work.copy_sha, "sheets": [], "sheet": "", "editable": False, "convertible": False,
                "lossy": [], "lossy_body": "", "grid": None, "reopened": False}
        info, isaid = inspect_book(str(work.path))
        if info is None:
            if detect_format(str(work.path)) == "xls_html":
                return {**base, "convertible": True, "said": said_of(pt.HTML_XLS)}
            return {**base, "ok": False, "said": said_of(isaid)}
        sheets = list(info["sheets"])
        want = str(sheet or "").strip()
        missing = bool(want) and want not in sheets
        picked = want if (want and not missing) else sheets[0]
        grid, said = load_sheet(work, picked, focus)
        if missing:
            said = pt.missing_sheet(want, picked)
        editable = bool(info["editable"])
        if not editable:
            said = info["why_readonly"]
        lossy = list(info.get("lossy") or [])
        return {**base, "sheets": sheets, "sheet": picked if grid is not None else "", "editable": editable,
                "convertible": (not editable) and work.path.suffix.lower() == ".xls",
                "lossy": lossy, "lossy_body": pt.lossy_body(lossy) if lossy else "", "grid": grid,
                "said": said_of(said)}


def read_other_sheet(conn, user, fid: int, sid: str, sheet: str) -> dict:
    """换一张分表（电脑版 `_on_sheet_changed` → `_load_sheet`，那一句是摆出来那一句）。库里那一版变了就先换一份副本。"""
    work, _row, note = ensure(conn, user, fid, sid)
    if work.sid != sid:
        # 换了一份副本（库里那一版变了、或这一份已经不在服务器上了）：分表名单与能不能改都按新的那份重摆
        out = open_book(conn, user, fid, sid=work.sid, sheet=sheet)
        out["reopened"] = True
        return out
    with work.lock:
        grid, said = load_sheet(work, sheet)
        said = f"{note} {said}".strip() if note else said
        return {"ok": grid is not None, "sid": work.sid, "base_sha": work.copy_sha, "sheet": sheet if grid else "",
                "grid": grid, "said": said, "reopened": False}


# ---------------------------------------------------------------- 存

def _cells_of(cells) -> list:
    from bll.excel.session import num_or_text

    if not isinstance(cells, list) or not cells:
        raise Refused(NOT_EDITED)
    if len(cells) > MAX_CELLS:
        raise Refused(BAD_CELLS)
    out = []
    for c in cells:
        try:
            row, col = int(c.get("row")), int(c.get("col"))
        except (AttributeError, TypeError, ValueError):
            raise Refused(BAD_CELLS) from None
        if not (1 <= row <= 1048576 and 1 <= col <= 16384):
            raise Refused(BAD_CELLS)
        text = c.get("text")
        out.append({"cell": pt.cell_ref(row, col), "value": num_or_text("" if text is None else str(text))})
    return out


def _bump_mtime(path: Path, known) -> None:
    """回传那一步只认「比库里那一格 mtime 新一秒以上」的才算改动（防的是躺着的老备份）；副本就是刚写的那一份，
    同一秒里连存两次时把它的 mtime 往后挪到够格，不然第二次的改动就被当成老备份不回传。"""
    if known is None:
        return
    try:
        floor = float(known) + 2.0
        if path.stat().st_mtime <= float(known) + 1.0:
            os.utime(path, (floor, floor))
    except (OSError, TypeError, ValueError):
        pass


def save(conn, user, fid: int, *, sid: str, base_sha: str, sheet: str, cells, confirm_lossy: bool = False,
         force: bool = False) -> dict:
    """存人改过的那几格（电脑版 `_save` + `_resync_to_cloud`）。别处在打开之后存过就不写、回 conflict。"""
    from bll.excel.session import inspect_book, write_cells
    from bll.store import blobs

    wanted = _cells_of(cells)
    row = visible_row(conn, fid)
    _refuse_kb_original(row)
    current = str(row.get("sha256") or "")
    if current != str(base_sha or "") and not force:
        return {"ok": False, "conflict": True, "said": pt.CONFLICT_SAID}
    work = WORKS.get(user.key, sid)
    if work is not None and work.file_id != int(fid):
        work = None
    reload = False
    if work is None or (work.copy_sha != current and (force or not work.unsynced)):
        if work is not None:
            WORKS.drop(work)
        work, row, _note = fresh_copy(conn, user, row)
        reload = current != str(base_sha or "")
    with work.lock:
        info, isaid = inspect_book(str(work.path))
        if info is None:
            return {"ok": False, "said": isaid, "sid": work.sid}
        if not info["editable"]:
            return {"ok": False, "said": info["why_readonly"], "sid": work.sid}
        lossy = list(info.get("lossy") or [])
        if lossy and not confirm_lossy:
            return {"ok": False, "said": pt.lossy_refused(lossy), "lossy": lossy, "sid": work.sid}
        ok, wsaid = write_cells(str(work.path), sheet, wanted)
        if not ok:
            return {"ok": False, "said": wsaid, "sid": work.sid}
        _bump_mtime(work.path, row.get("mtime"))

        def moved(path: str) -> None:
            if path:
                work.path = Path(path)

        try:
            changed, note = blobs.resync_if_changed(conn, int(fid), local_path=str(work.path), on_moved=moved)
            tail = pt.resync_said(changed, note)
        except Exception as exc:  # noqa: BLE001 - 回传是旁路，不拦保存（文件确实已经存下了）
            import logging

            logging.getLogger(__name__).warning("回传失败 %s: %r", fid, exc)
            tail = pt.RESYNC_FAILED
        after = str((visible_row(conn, fid).get("sha256")) or "")
        try:
            synced = blobs.content_sha256(work.path) == after
        except OSError:
            synced = False
        work.copy_sha = after if synced else work.copy_sha
        work.unsynced = not synced
        return {"ok": True, "sid": work.sid, "base_sha": work.copy_sha, "saved": len(wanted), "reload": reload,
                "said": pt.saved(len(wanted)) + tail}


# ---------------------------------------------------------------- 转成 xlsx / 登记本机交来的那一份

def convert(conn, user, fid: int, sid: str) -> dict:
    """老 .xls（或网页伪装的假 xls）转成 xlsx、登记成库里新的一份（原件那一行的单与客户跟过去），再打开它。"""
    from bll.excel.library import register_copy
    from bll.excel.session import convert_xls_to_xlsx

    _refuse_kb_original(visible_row(conn, fid))
    work, _row, _note = ensure(conn, user, fid, sid)
    with work.lock:
        out, conv_said = convert_xls_to_xlsx(str(work.path))
    if out is None:
        return {"ok": False, "said": conv_said}
    new_fid, note = register_copy(conn, out, fid)
    if new_fid is None:
        return {"ok": False, "said": pt.converted(work.name, out.name, "", note)}
    lead = pt.converted(work.name, out.name, "", note)
    return open_book(conn, user, new_fid, wrap=lambda _said: lead)


def import_staged(conn, user, path: Path, *, sheet: str = "") -> dict:
    """本机选的 / 拖进来的表：**先登记进库并上云，再按 file_id 打开**（电脑版 `_import_then_open`）。只登记档案，不解析。"""
    from bll.sources.importer import import_file
    from web.server import staging

    result = import_file(conn, path, parse=False)
    if not result.ok or result.file_id is None:
        return {"ok": False, "said": result.message}
    staging.drop_if_on_cloud(conn, path, result.file_id)
    cloud = str(getattr(result, "cloud_note", "") or "")
    return open_book(conn, user, int(result.file_id), sheet=sheet,
                     wrap=lambda said: pt.imported(result.message, cloud, said))


def image_type(data: bytes) -> str:
    """浏览器摆得出来的图是什么类型；认不出（WMF / EMF、坏图）回空串。"""
    head = bytes(data[:16])
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head[:4] in (b"GIF8",):
        return "image/gif"
    if head.startswith(b"BM"):
        return "image/bmp"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    return ""
