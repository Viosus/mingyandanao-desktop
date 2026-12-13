"""一批 = 一个订单文件夹里的批次采购计划表（表头）+ 一张或几张玻璃提料单——从导入时存下的快照现读（不另存一份）。

快照形状见 `bll/sources/importer._wl_snapshot`（表头 `{"kind","fields"}`、提料单再加 `lines` 与 `tech_notes`）。

两件这一层定的事（2026-12-13 用户拍板，问过）：

**重发**：同一个提料单编号在这一批里有几份（总包改了加工图、改了数量重发一包）→ **最新一份算数，老的留作历史**并点名
（「第 2 次发（04-15）：782.84 改成 804.62㎡」）。「最新」= 文件名 / 所在文件夹里的日子更晚的；日子一样或没写按导入先后。

**下单日期**（决定联动调价取哪一版）= **包名日期、重发按第一次**：
1. 人在项目里填过的（`BatchState.order_date`）；
2. 这一批的表头 / 提料单所在文件夹或文件名里**最早**的那个日子（总包的订单包文件夹名带着发包那天：`…20251030`、`…2025.12.16`；
   重发那一包的日子更晚，取最早的就是第一次发的那天）；
3. 都没有：这一批第一份表头 / 提料单导入进来那天（北京时间）。
`date_from` 记是哪一种（人填 / 包名 / 导入）。计划到货早于下单日期的（原件写错年份）照原样摆、标「日期可疑」，不替人改。

纯读：不写库、不联网。
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from pathlib import PurePath

WL_KINDS = ("procure_plan", "glass_takeoff")

#: 日子的写法：20251030 / 2025.12.16 / 2025-12-16 / 2025年12月16日（年份只认 2020～2039，别把料号里的数当日子）
_DATE_COMPACT_RE = re.compile(r"(?<!\d)(20[23]\d)(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?!\d)")
_DATE_SEP_RE = re.compile(r"(?<!\d)(20[23]\d)\s*[.\-/年]\s*(0?[1-9]|1[0-2])\s*[.\-/月]\s*(0?[1-9]|[12]\d|3[01])(?!\d)")
#: 解压缓存那一层（`cache/archives/<内容指纹>/`）到这儿就停，不往上找
_HASH_DIR_RE = re.compile(r"[0-9a-f]{32,}", re.IGNORECASE)
_STOP_PARTS = {"archives", "cache", "blobs", "exports"}

FROM_PERSON = "人填"
FROM_NAME = "包名"
FROM_IMPORT = "导入"


def dates_in(text: str) -> list[date]:
    """一段字里写着的日子（先后照出现的先后）。"""
    out = []
    norm = unicodedata.normalize("NFKC", str(text or ""))
    for rx in (_DATE_COMPACT_RE, _DATE_SEP_RE):
        for m in rx.finditer(norm):
            try:
                out.append((m.start(), date(int(m.group(1)), int(m.group(2)), int(m.group(3)))))
            except ValueError:
                continue
    return [d for _pos, d in sorted(out)]


def date_from_path(path: str) -> date | None:
    """文件名、再往上两层文件夹名里写着的日子（离文件最近的那一层先认）；解压缓存那一层到头。"""
    raw = str(path or "").replace("\\", "/")
    if not raw:
        return None
    parts = PurePath(raw).parts
    names = [PurePath(raw).stem] + list(reversed(parts[:-1]))[:2]
    for part in names:
        if _HASH_DIR_RE.fullmatch(part) or part.casefold() in _STOP_PARTS:
            break
        found = dates_in(part)
        if found:
            return found[-1]
    return None


def norm_no(text) -> str:
    """提料单编号归一：全角换半角、去空白、大写（同一编号的几种写法当一个）。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or ""))).upper()


def _created_day(text) -> date | None:
    m = re.match(r"\s*(\d{4})-(\d{2})-(\d{2})", str(text or ""))
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


@dataclass
class Doc:
    """一份表头或提料单（一个 files 行的快照）。"""

    file_id: int
    name: str
    kind: str                       # procure_plan / glass_takeoff
    path_date: date | None
    created: date | None
    fields: dict
    lines: list[dict] = field(default_factory=list)
    tech_notes: list[str] = field(default_factory=list)
    has_lines_snapshot: bool = False   # 快照里有没有逐行（提料单 PDF 版只登记、不读明细）

    @property
    def when(self) -> date | None:
        return self.path_date or self.created

    @property
    def sort_key(self) -> tuple:
        return (self.when or date.min, self.file_id)

    @property
    def takeoff_no(self) -> str:
        return str(self.fields.get("takeoff_no") or "")

    @property
    def area(self):
        v = self.fields.get("total_area_m2")
        return v if isinstance(v, (int, float)) else None


@dataclass
class Takeoff:
    """一批里的一个提料单编号：算数的那一份 + 老的几份。"""

    no: str                    # 原样写法（显示用）
    key: str                   # 归一后（比的时候用）
    current: Doc
    history: list[Doc] = field(default_factory=list)

    @property
    def application(self) -> str:
        return str(self.current.fields.get("application") or "")

    @property
    def revisions_said(self) -> list[str]:
        """「第 N 次发（日子）：面积 a 改成 b㎡」每一次一句（只有一份时空表）。"""
        docs = self.history + [self.current]
        if len(docs) < 2:
            return []
        out = []
        for i in range(1, len(docs)):
            prev, cur = docs[i - 1], docs[i]
            when = cur.when.isoformat() if cur.when else "日子未提供"

            def area(d):
                return "未提供" if d.area is None else f"{d.area:.2f}"

            out.append(f"{self.no} 第 {i + 1} 次发（{when}）：{area(prev)} 改成 {area(cur)}㎡")
        return out


@dataclass
class Batch:
    order_id: int
    order_no: str = ""
    title: str = ""                 # 文件夹（订单）上的项目名称
    customer: str = ""
    plans: list[Doc] = field(default_factory=list)      # 表头，先后照 sort_key
    takeoffs: list[Takeoff] = field(default_factory=list)
    pdf_only: list[str] = field(default_factory=list)   # 只有 PDF 版、没读明细的提料单文件名
    order_date: date | None = None
    date_from: str = ""
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)       # 程序自己办了的事（重发并过来 / 并走了），照实说、不用人定
    merged_out: list[str] = field(default_factory=list)  # 并到别的批次里算的提料单（归一后的编号）

    @property
    def plan(self) -> Doc | None:
        return self.plans[-1] if self.plans else None

    @property
    def arrival_date(self) -> date | None:
        from bll.projects.model import iso_date

        return iso_date((self.plan.fields if self.plan else {}).get("arrival_date"))

    @property
    def form_no(self) -> str:
        return str((self.plan.fields if self.plan else {}).get("form_no") or "")

    @property
    def label(self) -> str:
        """这一批叫什么：提料单编号（几张用「、」接）> 表头表格编号 > 文件夹上的项目名称 > 订单号。"""
        nos = [t.no for t in self.takeoffs if t.no]
        if nos:
            return "、".join(nos)
        return self.form_no or self.title or self.order_no or f"文件夹 {self.order_id}"

    @property
    def dispatch(self) -> list[str]:
        out: list[str] = []
        for t in self.takeoffs:
            for ln in t.current.lines:
                d = str(ln.get("dispatch") or "").strip()
                if d and d not in out:
                    out.append(d)
        return out


def _doc_of(row: dict) -> Doc | None:
    try:
        snap = json.loads(row.get("parsed_json") or "{}")
    except (TypeError, ValueError):
        snap = {}
    if not isinstance(snap, dict):
        snap = {}
    from bll.ai.tools import name_of

    path = str(row.get("archive_path") or row.get("src_path") or "")
    lines = snap.get("lines")
    return Doc(file_id=int(row["id"]), name=name_of(row), kind=str(row.get("doc_kind") or ""),
               path_date=date_from_path(path), created=_created_day(row.get("created_at")),
               fields=snap.get("fields") if isinstance(snap.get("fields"), dict) else {},
               lines=[x for x in lines if isinstance(x, dict)] if isinstance(lines, list) else [],
               tech_notes=[str(x) for x in snap.get("tech_notes") or [] if str(x).strip()],
               has_lines_snapshot=isinstance(lines, list) and bool(lines))


def load_batch(conn, order_id: int, state=None) -> Batch:
    """读一批：这个文件夹里的表头、提料单快照，认重发与下单日期。`state` 是这一批的项目记录（人填的下单日期在里面）。"""
    from bll.store.customer_overview import order_file_rows

    row = conn.execute("SELECT id, order_no, customer, project_name FROM orders WHERE id = ?",
                       (int(order_id),)).fetchone()
    batch = Batch(order_id=int(order_id))
    if row is None:
        batch.problems.append("这个文件夹已经不在了。")
        return batch
    batch.order_no = str(row["order_no"] or "")
    batch.customer = str(row["customer"] or "")
    batch.title = str(row["project_name"] or "")
    files = order_file_rows(conn, int(order_id),
                            columns="id, src_path, archive_path, oss_key, doc_kind, parsed_json, created_at")
    docs = [d for d in (_doc_of(f) for f in files if str(f.get("doc_kind") or "") in WL_KINDS) if d]
    batch.plans = sorted((d for d in docs if d.kind == "procure_plan"), key=lambda d: d.sort_key)
    groups: dict[str, list[Doc]] = {}
    for d in docs:
        if d.kind != "glass_takeoff":
            continue
        if not d.has_lines_snapshot:
            batch.pdf_only.append(d.name)
            continue
        key = norm_no(d.takeoff_no) or f"#{d.file_id}"
        groups.setdefault(key, []).append(d)
    for key, group in groups.items():
        group.sort(key=lambda d: d.sort_key)
        batch.takeoffs.append(Takeoff(no=group[-1].takeoff_no or group[-1].name, key=key,
                                      current=group[-1], history=group[:-1]))
    batch.takeoffs.sort(key=lambda t: (t.no, t.current.file_id))
    # 下单日期：人填 > 包名里最早的那天（重发按第一次）> 第一份导入那天
    if state is not None and getattr(state, "order_date", None):
        batch.order_date, batch.date_from = state.order_date, FROM_PERSON
    else:
        named = [d.path_date for d in docs if d.path_date]
        made = [d.created for d in docs if d.created]
        if named:
            batch.order_date, batch.date_from = min(named), FROM_NAME
        elif made:
            batch.order_date, batch.date_from = min(made), FROM_IMPORT
    if batch.order_date and batch.arrival_date and batch.arrival_date < batch.order_date:
        batch.problems.append(f"日期可疑：计划到货 {batch.arrival_date.isoformat()} 早于下单 "
                              f"{batch.order_date.isoformat()}（原件照原样）。")
    if not batch.takeoffs and not batch.plans:
        batch.problems.append("这个文件夹里没有读出来的批次采购计划表或玻璃提料单。")
    return batch


def folder_said(b: Batch) -> str:
    """说到一个批次文件夹时怎么叫它：文件夹名（订单上的项目名称）> 订单号，后面括下单日期。"""
    name = b.title or b.order_no or f"文件夹 {b.order_id}"
    return f"{name}（{b.order_date.isoformat()}）" if b.order_date else name


def merge_resends(batches: list[Batch], separate=frozenset()) -> list[str]:
    """同一个提料单编号落在几个批次文件夹里（照归一后的编号认）：

    - 应用部位一样 = **重发**（总包换了加工图又发一包）：并到第一次来的那一批里算——算数的是几份里最新的那一份，
      下单日期照第一次（2026-12-13 拍板「重发按第一次」）；别的文件夹里这一张不再算，两边 `notes` 各说一句。
    - 应用部位不一样 = **编号撞了**（原件可能抄错，正奇未来城 BLT902 那种）：各算各的，交回一句给人定。
    - 人说过「这一张不是重发、单算」的（`separate`，归一后的编号）不并、也不再问。

    就地改 `batches`；回撞了的那几句。"""
    separate = {norm_no(x) for x in separate or ()}
    where: dict[str, list[tuple[Batch, Takeoff]]] = {}
    for b in batches:
        for t in b.takeoffs:
            if not t.key.startswith("#"):
                where.setdefault(t.key, []).append((b, t))
    collided: list[str] = []
    moved: dict[tuple[int, int], list[str]] = {}       # (并进的那一批, 并走的那一批) → 提料单编号
    by_id = {b.order_id: b for b in batches}
    for key, hits in where.items():
        if len(hits) < 2 or key in separate:
            continue
        no = hits[0][1].no
        apps = {norm_no(t.application) for _b, t in hits}
        if len(apps) != 1:
            said = "、".join(f"{folder_said(b)}（{t.application or '应用部位未提供'}）" for b, t in hits)
            collided.append(f"{no} 在 {len(hits)} 个批次文件夹里应用部位不一样，编号撞了（原件可能抄错）：{said}")
            continue
        owner, _t = min(hits, key=lambda h: (h[0].order_date or date.max, h[0].order_id))
        docs: dict[int, Doc] = {}
        for _b, t in hits:
            for d in t.history + [t.current]:
                docs.setdefault(d.file_id, d)
        ordered = sorted(docs.values(), key=lambda d: d.sort_key)
        merged = Takeoff(no=ordered[-1].takeoff_no or no, key=key, current=ordered[-1], history=ordered[:-1])
        owner.takeoffs = [merged if t.key == key else t for t in owner.takeoffs]
        for b, _t in hits:
            if b is owner:
                continue
            b.takeoffs = [t for t in b.takeoffs if t.key != key]
            b.merged_out.append(key)
            moved.setdefault((owner.order_id, b.order_id), []).append(no)
    for (owner_id, other_id), nos in moved.items():
        owner, other = by_id[owner_id], by_id[other_id]
        nos_said = "、".join(nos)
        owner.notes.append(f"{nos_said} 在「{folder_said(other)}」里又发过一次，按最新那一份算、下单日期照第一次。")
        other.notes.append(f"{nos_said} 是重发，并到「{folder_said(owner)}」里算，这个文件夹里的不再算。")
    return collided
