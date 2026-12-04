"""网页版整理页的「眼前这一份」（2026-10-27 网页版第 5 期）：一个人一份，挂在这个进程的内存里（服务进程重启就空了，
同对话、报价那一份的口径）。照电脑版 `activity/format_activity.py`，只是把「页面上的控件」换成「浏览器交上来的那几样」：

- **框里的文件是来源**（同核对页）：`lib-<文件编号>`（库里的，放进来那一刻在后台取回、按原名挂一份）或 `staged-<号>`
  （这个人交上来还在暂存目录里的）。判档（`sniff`）在放进来那一刻做一次、记着；
- 第二个框能选哪几条、为什么转不了、点「确认转换」走哪条出口、「转换规则」带哪一类：**全交给 `bll/formats/planner`**
  （电脑版同一份判据）；
- 一次转换 = 一条队里的任务（`bll/formats/convert_queue.ConvertJob`，电脑版同一份）：排队那一刻把要用的全定下来，
  一个人一次只转一条，前一条完了接着转下一条；缺格子的停在「待补 N 格」等人补；
- 料单表（框里是 Excel 料单时逐格读出来的那一张，`sheet_scan.read_sheet_table`，零模型）、逐格核对、「按图上的比例」那两步式、
  转出来的文件（每一份挂一个暂存号，预览 / 下载 / 拖进别处都按它走）都记在这里。

**服务器上的路径不交给浏览器**：交出去的话里出现的路径一律换成原名（`routers/check._plain`）。
"""

from __future__ import annotations

import copy
import logging
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

_LOG = logging.getLogger(__name__)

#: 取回库里的文件那一趟底栏上的动词
FETCH_VERB = "正在取回文件"
#: 一个框最多几份
MAX_SOURCES = 60
#: 「按图上的比例」回显之后多久之内点进来的不算确认（同电脑版「一个双击间隔」：网页上连点两下的第二下）
ECHO_GUARD_S = 0.6
#: 转出来的文件最多记几份（再多从最早的拿掉，同队里转完了的那几条）
KEEP_PRODUCTS = 60


def _stamp(path: str):
    try:
        st = Path(path).stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


@dataclass
class Entry:
    """框里的一份：来源、原名、服务器上的路径、库编号（暂存的是 None）、判档。"""

    src: str
    name: str
    path: str
    fid: int | None
    sniff: object
    pages: int = 0
    sheets: list = field(default_factory=list)

    def public(self) -> dict:
        got = self.sniff
        return {"src": self.src, "name": self.name, "kind": getattr(got, "kind", "") or "",
                "zh": getattr(got, "zh", "") or "", "pages": int(self.pages or 0),
                "sheets": list(self.sheets or [])}


@dataclass
class Product:
    """转出来的一份：暂存号（浏览器按它预览 / 下载 / 拖走）、服务器上那一份、名字、格式那一列、单据类型、出自哪一条任务。"""

    id: str
    path: str
    name: str
    label: str
    doc_kind: str
    time: str
    job: int | None = None
    sources: list = field(default_factory=list)
    notes: str = ""
    erp: dict | None = None
    #: 哪一批（2026-11-14）：同一条任务落出来的几份同一批（编号对照图跟着它那一份），排「转出来的文件」用
    batch: str = ""
    #: 库里登记着它的那一行（2026-11-23：存进过文件夹、或点过「修改」）。有了它，预览 / 下载 / 拖走读库里那一份
    #: ——人在 Excel 编辑页改的是库里那一行，服务器上 `path` 这一份还是转出来时的老内容
    file_id: int | None = None
    #: 存进了哪一单、存的时候叫什么路径（`{order_id, path}`）：早先存进别的文件夹、之后没改过名的，下一趟不带它
    stored: dict | None = None
    #: 改名之前叫过的路径（库里登记着的可能还是老路径，存的时候按它认回那一行）
    was: list = field(default_factory=list)

    def src(self) -> str:
        """浏览器按哪个来源读它：登记进库了读库里那一份（人改过的也是它），没登记读暂存的那一份。"""
        return f"lib-{int(self.file_id)}" if self.file_id else f"staged-{self.id}"

    def public(self) -> dict:
        from bll import erp_entry

        erp = self.erp or {}
        return {"id": self.id, "src": self.src(), "name": self.name, "label": self.label,
                "time": self.time, "job": self.job,
                # 能不能在 Excel 编辑页改（同电脑版「修改」：只有 .xlsx 进应用里的 Excel 页）
                "xlsx": self.name.lower().endswith(".xlsx"),
                "erp": bool(erp and erp_entry.layout_ok(erp.get("layout")) and isinstance(erp.get("data"), dict))}


class FormatSession:
    """一个人眼前的整理页。所有改状态的地方都在 `lock` 里。"""

    def __init__(self) -> None:
        from bll.formats import convert_queue as cq

        self.cq = cq
        self.lock = threading.RLock()
        self.entries: dict[str, Entry] = {}
        #: 料单表与它是照哪一份、哪几张表读的（(来源, 勾的表, 文件的改动时间)）
        self.table = None
        self.table_key: tuple | None = None
        self.reviewed_for = ""
        #: 「其他」那张空白表
        self.template: Entry | None = None
        #: 「其他」那张空白表是什么单据（2026-11-13 放表后的小窗定的版式 key；空 = 没定，只带「都适用」的规则）
        self.template_kind = ""
        #: 「按图上的比例」：{src, stamp, mm, note, at}
        self.pending_scale: dict | None = None
        self.scale_busy = False
        self.jobs: list = []
        self.seq = 0
        self.running = None
        self.products: list[Product] = []
        #: 矢量 PDF 能不能转 DXF：(路径, 改动时间) → (能不能, 为什么)，只记「能」
        self._pdf_ok: dict = {}

    # ---------------------------------------------------------------- 框里的东西

    def entry(self, src: str) -> Entry | None:
        with self.lock:
            return self.entries.get(str(src or ""))

    def resolve(self, sources: list) -> list[Entry]:
        """浏览器交上来的框（先后照框里）→ 记着的那几份。没记着的不算（还没放进来、或服务进程重启过）。"""
        out = []
        with self.lock:
            for s in sources or []:
                got = self.entries.get(str(s.get("src") if isinstance(s, dict) else s))
                if got is not None and got not in out:
                    out.append(got)
        return out[-MAX_SOURCES:]

    def remember(self, entry: Entry) -> None:
        with self.lock:
            self.entries[entry.src] = entry

    def forget(self, src: str) -> None:
        with self.lock:
            self.entries.pop(str(src), None)

    # ---------------------------------------------------------------- 判据的输入

    def can_convert_pdf(self, path: str):
        key = (str(path), _stamp(path))
        with self.lock:
            got = self._pdf_ok.get(key)
        if got is not None:
            return got
        from bll.formats.exporters import can_convert_pdf

        got = can_convert_pdf(path)
        if got[0]:
            with self.lock:
                self._pdf_ok[key] = got
        return got

    def has_table_for(self, entry: Entry | None) -> bool:
        with self.lock:
            return bool(entry is not None and self.table is not None and self.table.rows
                        and self.table_key and self.table_key[0] == entry.src)

    def box(self, entries: list[Entry], notes: str):
        from bll.formats import planner

        primary = entries[-1] if entries else None

        def final() -> bool:
            if primary is None:
                return False
            from bll.formats import final_sheet

            return final_sheet.detect(primary.path) is not None

        with self.lock:
            kind = self.template_kind
        return planner.Box(
            primary=primary.path if primary else "", name=primary.name if primary else "",
            sniff=primary.sniff if primary else None,
            kinds=tuple(getattr(e.sniff, "kind", "") or "" for e in entries),
            notes=str(notes or "").strip(), table=self.has_table_for(primary),
            scale_busy=self.scale_busy, final_sheet=final, can_convert_pdf=self.can_convert_pdf,
            custom_kind=kind)

    # ---------------------------------------------------------------- 料单表

    def sync_table(self, entries: list[Entry], picks: dict) -> str:
        """主文件是 Excel / CSV 时照勾上的那几张表逐格读成料单表（换了主文件、换了勾的表、文件改过才重读）。
        回这一下读出了什么那一句（没重读回空串）。主文件不是表格就把料单表放下。"""
        primary = entries[-1] if entries else None
        kind = getattr(primary.sniff, "kind", "") if primary else ""
        if primary is None or kind not in ("sheet", "csv"):
            with self.lock:
                self.table, self.table_key, self.reviewed_for = None, None, ""
            return ""
        sheets = picks.get(primary.path)
        key = (primary.src, tuple(sheets) if sheets is not None else None, _stamp(primary.path))
        with self.lock:
            if self.table_key == key:
                return ""
        from bll.formats import sheet_pick
        from bll.parsers.sheet_scan import read_sheet_table

        with sheet_pick.only({primary.path: list(sheets)} if sheets is not None else {}):
            table = read_sheet_table(primary.path)
        with self.lock:
            self.table, self.table_key = table, key
            self.reviewed_for = primary.src if (table.rows and not any(r.issues for r in table.detail_rows)) else ""
        return f"{primary.name}：{table.note}"

    def table_payload(self) -> dict | None:
        from bll.parsers.scan_table import COLUMNS
        from bll.widgets import format_text as ft

        with self.lock:
            table = self.table
            key = self.table_key
            if table is None:
                return None
            rows = []
            for row in table.detail_rows:
                rows.append({"selected": bool(row.selected), "issues": list(row.issues or []),
                             "cells": {k: str(row.get(k) or "") for k, _zh in COLUMNS}})
            bits = list(table.issues)
            for row in table.detail_rows:
                for issue in row.issues:
                    bits.append(f"第 {row.index + 1} 行：{issue}")
            src = key[0] if key else ""
            entry = self.entries.get(src)
            n_issues = sum(1 for r in table.detail_rows if r.issues)
            return {
                "src": src, "reviewed": bool(src and self.reviewed_for == src),
                "head": ft.review_head(entry.name if entry else "", table.note or "", n_issues),
                "columns": [{"key": k, "label": zh} for k, zh in COLUMNS],
                "check_column": ft.REVIEW_CHECK_COLUMN, "rows": rows, "issues": ft.issues_line(bits),
                "note": table.note or "", "count": len(rows),
            }

    def edit_cell(self, row_i: int, key: str, value: str) -> str:
        """改一格 → 回写料单表 → 当场复检（规则 > AI）。这张表只会是 Excel 逐格读出来的，复检照那条路的口径跑（verbatim）。"""
        from bll.parsers.scan_selfcheck import selfcheck
        from bll.parsers.scan_table import COLUMNS, ScanCell

        with self.lock:
            table = self.table
            if table is None:
                return ""
            rows = table.detail_rows
            if not (0 <= int(row_i) < len(rows)) or key not in {k for k, _zh in COLUMNS}:
                return ""
            row = rows[int(row_i)]
            cell = row.cells.get(key)
            if cell is None:
                cell = ScanCell(key=key)
                row.cells[key] = cell
            cell.raw = str(value or "")
            selfcheck(table, verbatim=True)
        return ""

    def tick(self, row_i: int, wanted: bool) -> str:
        """勾一行 / 取掉一行。有问题的行不许勾——先改好，自检过了才放行。回不许时那一句。"""
        from bll.widgets import format_text as ft

        with self.lock:
            table = self.table
            if table is None:
                return ""
            rows = table.detail_rows
            if not (0 <= int(row_i) < len(rows)):
                return ""
            row = rows[int(row_i)]
            if wanted and row.issues:
                return ft.row_has_issue(row.issues)
            row.selected = bool(wanted)
        return ""

    def mark_reviewed(self) -> None:
        with self.lock:
            if self.table_key:
                self.reviewed_for = self.table_key[0]

    def needs_review(self, primary: Entry | None) -> bool:
        with self.lock:
            return bool(primary is not None and self.table is not None and self.reviewed_for != primary.src)

    def reviewed_ok(self, doing: str = "转") -> str:
        """核对过了还要至少勾一行。回不成那一句（空串 = 可以）。"""
        from bll.widgets import format_text as ft

        with self.lock:
            table = self.table
            if table is None:
                return ft.NO_TABLE
            if not any(r.selected for r in table.detail_rows):
                return ft.nothing_ticked(doing)
        return ""

    def table_copy(self):
        with self.lock:
            try:
                return copy.deepcopy(self.table)
            except Exception:  # noqa: BLE001 - 复制不了就用原表
                return self.table

    # ---------------------------------------------------------------- 「按图上的比例」

    def pending_label(self, primary: Entry | None, target: str, option: str) -> str:
        """确认键上写什么：回显过、下一次点就按它转时写「按 1:5 转换」，否则「确认转换」。
        回显记着的不是现在这一份图、这一种做法时那次回显作废。"""
        from bll.widgets import format_text as ft

        with self.lock:
            pend = self.pending_scale
            if pend and not (target == "dxf" and option == "pdf_scaled" and primary is not None
                             and pend["src"] == primary.src and pend["stamp"] == _stamp(primary.path)):
                self.pending_scale = pend = None
            return ft.scale_button(pend["note"]) if pend else ft.CONFIRM

    # ---------------------------------------------------------------- 队

    def new_job(self, kind: str, label: str, *, name: str, params: dict, fn=None,
                sources: list | None = None, notes: str = ""):
        cq = self.cq
        src = params.get("src")
        paths = list(src) if isinstance(src, (list, tuple)) else ([src] if src else [])
        stamps = tuple((str(p).lower(), _stamp(str(p))) for p in paths if p)
        fn_id = f"{getattr(fn, '__module__', '')}.{getattr(fn, '__qualname__', '')}" if fn is not None else ""
        rest = {k: v for k, v in params.items() if k not in ("src", "fn", "busy_text", "unused")}
        signature = (kind, label, fn_id, stamps, cq.simple_value(rest))
        with self.lock:
            self.seq += 1
            return cq.ConvertJob(seq=self.seq, kind=kind, name=name, label=label, params=params,
                                 steps=cq.steps_for(kind, fn), sources=list(sources or []), notes=str(notes or ""),
                                 signature=signature)

    def same_open(self, job) -> str:
        cq = self.cq
        with self.lock:
            for other in self.jobs:
                if other.is_open() and other.signature == job.signature:
                    return {cq.RUNNING: "这一条正在转。", cq.QUEUED: "这一条已经排着。",
                            cq.AWAITING: "这一条在等补格子。"}.get(other.state, "")
        return ""

    def job_of(self, seq) -> object | None:
        with self.lock:
            return next((j for j in self.jobs if j.seq == int(seq)), None)

    def open_jobs(self) -> int:
        with self.lock:
            return sum(1 for j in self.jobs if j.is_open())

    def queue_payload(self) -> list:
        cq = self.cq
        with self.lock:
            out = []
            for j in self.jobs:
                out.append({
                    "seq": j.seq, "name": j.name, "state": j.state, "state_text": j.state_text(),
                    "marks": [{"name": n, "mark": m} for n, m in j.marks()],
                    "said": "" if j.is_open() else j.said, "progress": getattr(j, "_web_progress", ""),
                    "open": j.is_open(), "tone": "warn" if j.state in (cq.AWAITING, cq.FAILED) else "",
                    "products": [p.id for p in self.products if p.job == j.seq],
                    "can_compare": bool(j.products), "can_stop": j.state == cq.RUNNING and j.kind != "dxf",
                    # 「拿掉」：不在转的都拿得掉（排着的不转了、待补的作废、转完了 / 没转成 / 停下了的从队里收走），
                    # 同电脑版 `format_activity._queue_menu` / `_drop_job`（2026-11-05 网页版对齐）
                    "can_drop": j.state != cq.RUNNING,
                    # 人按过「停止」、这一条还在转：键上写「正在停…」、灰着（同电脑版 `_stop_job`）
                    "stopping": bool(j.state == cq.RUNNING and j.stop_requested),
                })
            return out

    def products_payload(self) -> list:
        """「转出来的文件」那张表（2026-11-14，同电脑版 `format_activity._refresh_product_cells`，摆法只在 `format_text`）：
        最新的一批排最上面（同一条任务落出来的几份挨着、照落出来的先后），`newest` = 最新那一批（页面上加粗）；
        `time` 只写时分秒、`when` 是完整时间（悬停）；`shown` 是折掉几份共同开头的名字，`name` 照旧是真文件名。"""
        from bll import clock
        from bll.widgets import format_text as ft

        with self.lock:
            prods = list(self.products)
        batches = [p.batch for p in prods]
        order = ft.product_order(batches)
        ranked = [prods[i] for i in order]
        shown = ft.product_shown_names([p.name for p in ranked])
        today = clock.today_str()
        newest = ranked[0].batch if ranked else None
        out = []
        for p, label in zip(ranked, shown):
            got = p.public()
            got.update({"time": ft.product_time(p.time, today), "when": p.time, "shown": label,
                        "newest": p.batch == newest})
            out.append(got)
        return out

    def product(self, pid: str) -> Product | None:
        with self.lock:
            return next((p for p in self.products if p.id == str(pid)), None)

    def products_to_store(self, order_id) -> list[Product]:
        """「存进文件夹」这一趟要存的转出来的文件：全部。只有早先存进了**别的**文件夹、之后没改过名的不带
        （它已经在那边，库里一份只归一单；同电脑版 `format_activity._products_to_store`）。
        `order_id` = 这一趟存进哪一单（新建一单时是 None）。"""
        with self.lock:
            out = []
            for p in self.products:
                st = p.stored
                if isinstance(st, dict) and st.get("order_id") != order_id and st.get("path") == p.path:
                    continue
                out.append(p)
            return out

    def mark_stored(self, order_id, ids: dict) -> None:
        """存完了：进了那一单的那几份各记一笔（库里的编号、哪一单、那一刻的路径）；改名之前叫过的路径用完了。"""
        if order_id is None or not ids:
            return
        by = {str(Path(str(k))).lower(): int(v) for k, v in ids.items()}
        with self.lock:
            for p in self.products:
                fid = by.get(str(Path(p.path)).lower())
                if fid is None:
                    continue
                p.file_id = fid
                p.stored = {"order_id": int(order_id), "path": p.path}
                p.was = []

    def drop_products(self, ids) -> list[Product]:
        """从「转出来的文件」里拿掉这几份（只动这张表，文件与库里那一行都不动）。交回拿掉的那几份。"""
        want = {str(i) for i in ids or ()}
        with self.lock:
            gone = [p for p in self.products if p.id in want]
            self.products = [p for p in self.products if p.id not in want]
        return gone

    def add_product(self, user, path: str, label: str, *, doc_kind: str, job=None, erp=None, _batch: str = "") -> None:
        """记一份转出来的文件（只记真转成了的）；编号对照图那一份跟着摆一行（同电脑版 `_add_product`）。
        `batch`（2026-11-14）：同一条任务落出来的几份一批；不是从队里落进来的一次一批，编号对照图跟着它那一份走。"""
        if not path or not Path(path).is_file():
            return
        from bll import clock
        from web.server import staging

        token = staging.adopt(user, Path(path))
        batch = _batch or (f"job:{job.seq}" if job is not None else f"loose:{token}")
        prod = Product(id=token, path=str(path), name=Path(path).name, label=label, doc_kind=doc_kind,
                       time=clock.now_str(), job=job.seq if job is not None else None,
                       sources=list(job.sources) if job is not None else [],
                       notes=job.notes if job is not None else "", erp=erp, batch=batch)
        with self.lock:
            self.products.append(prod)
            while len(self.products) > KEEP_PRODUCTS:
                self.products.pop(0)
        from bll.dwg.bubbles import DOC_KIND as BUBBLES_KIND, companion_of

        extra = companion_of(path)
        if extra:
            self.add_product(user, extra, "PDF（编号对照图）", doc_kind=BUBBLES_KIND, job=job, _batch=batch)


_LOCK = threading.Lock()


def session_of(state, user) -> FormatSession:
    """这个人眼前的整理页（挂在这个应用实例上：一家公司一个进程，测试里每个应用各一份）。"""
    with _LOCK:
        sessions = getattr(state, "formats", None)
        if sessions is None:
            sessions = state.formats = {}
        got = sessions.get(user.key)
        if got is None:
            got = sessions[user.key] = FormatSession()
        return got


def now() -> float:
    return time.monotonic()
