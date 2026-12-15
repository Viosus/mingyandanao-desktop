"""车间草稿本：把一张订单的生产任务单同步进公司库（2026-12-02）。

排单人的电脑上跑（电脑版的后台线程，`activity/shop_board.py` 调）::

    读来源（`sources.from_erp`：排单人本人的 ERP 账号；`sources.from_pdf`：已导入的任务单 PDF）
     → 一张任务单一行（`store.upsert_sheet`，身份 = 任务单号 + ERP 订单内码）
     → 状态跟着来源走（ERP 里撤了 → 撤了；又有了 → 回原来那一种；走完流程 → 完工；退回没走完 → 回去）
     → 内容、版式或图纸对应变了才出新版：排任务单页（`sheet_page`）→ 对图纸（`drawing_index` + `match`）
       → 出图纸页（`drawing_pages`）→ 页图传上云（`pages.put`）→ **全成了**才写这一版的清单（`store.add_rev`）

口径
----
- **读不出不等于没有**：来源出了错（网断、ERP 报错、没登录）这一单什么都不动，交回那一句原因。
  「ERP 里没有这张任务单了」只在来源明确答了（订单不在、订单还在而任务单没了、号被发给了另一张订单）才判。
- **完工以 ERP 为准**：ERP 说这张任务单走完流程了，它就转完工、从工人那里消失；ERP 又说没走完，
  而它当初是照 ERP 转的完工（`extra.done_by == "erp"`），就回到转之前那一种。排单的人手工标的完工不照 ERP 翻回去。
  ERP 读不出走没走完（`finished is None`）时状态一个字不动。我们的勾只是车间的草稿，不写回 ERP、也不拿它判完工。
- **出新版不动状态、不动标注**：勾挂在行键上、手写挂在页键上，都不挂版本号（`model.py` 文件头）。
- **页图有一张没传上去，这一版就不写**——清单指着一张别的设备取不到的图，比晚一版糟。
  单机没配云存储不算传不上去：清单照写、记 `cloud: false`，之后配好了云存储，下一次同步整版重出重传。
- **图纸页出不成不拦任务单**：那一页不进清单、交回一句原因；任务单页照出。
- 只有图纸对应变了（排单的人指定了图、点了「核过」）而内容没变时，任务单页不重排，沿用上一版的页与几何。
- **一个项目可以挂几单，一份图纸属于整个项目**（2026-12-07 用户）：同一个项目（`_project_orders`：客户、项目名称都一样）
  另几单文件夹里的图纸也拿来对（`_project_drawings`），对上的照旧只挂对上的那几页；借来的一律等排单的人核过（`match`）。
- 两台排单的电脑同时出同一版：`add_rev` 只让一台写进去，另一台当成没有变化。
- 已导入的任务单 PDF 建起来的单（`order_uid` 是 `local:…`），后来由 ERP 读到同一个任务单号时接到 ERP 的订单内码上
  （`store.rekey_sheet`）：勾与手写接着用。ERP 同步从不把 `local:` 的单判成撤了。

这条路零模型。纯 bll、零 Qt；取件走 `blobs.materialize`，读图走 `bll/dwg`（经 `drawing_index`）。
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

from bll.shop import config as shop_config
from bll.shop import manifest as mf
from bll.shop import marks, model, pages, store, text

SOURCE_ERP = model.SOURCE_ERP
SOURCE_PDF = model.SOURCE_PDF
LOCAL_UID = "local:"


#: 这几种单据类型的文件不是图纸，不拿去对图（任务单 PDF 上本来就印着图号，拿它对图会对上它自己）
NOT_DRAWING_KINDS = ("task_sheet", "contract", "material_list", "base_sheet", "quote", "customer_list",
                     "customer_standard", "contract_final", "kb_original", "export", "ledger", "drawing_sheets",
                     "converted")
_CAD_SUFFIXES = (".dwg", ".dxf")
_PDF_SUFFIX = ".pdf"

_LOG = logging.getLogger(__name__)
#: 图纸索引的进程内备忘：{(文件编号, 库里记的指纹, 大小, 对象键): (内容指纹, DrawingIndex)}——每十分钟同步一轮，
#: 不为没变的图纸再取件、再算指纹
_INDEX_MEMO: dict = {}
_INDEX_MEMO_MAX = 400


class Stopped(Exception):
    """人按了停止 / 程序在退出：这一单同步到一半，已经写进库的那几张照留。"""


@dataclass
class OrderSync:
    """一张订单同步的结果。各个列表里是任务单号。"""

    order_no: str = ""
    ok: bool = False                 # 来源读成了（哪怕一张都没变）
    said: str = ""                   # 给人看的一句结果
    source_state: str = ""           # ok / missing / not_placed
    new: list = field(default_factory=list)
    revised: list = field(default_factory=list)
    same: list = field(default_factory=list)
    failed: list = field(default_factory=list)       # [(任务单号, 原因)]
    gone: list = field(default_factory=list)
    back: list = field(default_factory=list)
    done: list = field(default_factory=list)
    undone: list = field(default_factory=list)
    notes: list = field(default_factory=list)        # 附带的事实（图纸没出成页这类），一句一条
    cloud_said: str = ""             # 页图没上云的原因（单机没配云存储）
    stopped: bool = False

    def changed(self) -> bool:
        return bool(self.new or self.revised or self.gone or self.back or self.done or self.undone)

    def parts(self) -> list:
        out = []
        for names, tpl in ((self.new, text.SYNC_NEW), (self.revised, text.SYNC_REVISED),
                           (self.gone, text.SYNC_GONE), (self.back, text.SYNC_BACK),
                           (self.done, text.SYNC_DONE), (self.undone, text.SYNC_UNDONE),
                           (self.failed, text.SYNC_FAILED), (self.same, text.SYNC_SAME)):
            if names:
                out.append(tpl.format(n=len(names)))
        return out

    def line(self) -> str:
        if self.said:
            return self.said
        parts = self.parts()
        if not parts:
            return text.SYNC_NO_TASKS.format(order_no=self.order_no)
        return text.SYNC_LINE.format(order_no=self.order_no, parts="，".join(parts))


@dataclass
class RunResult:
    orders: list = field(default_factory=list)       # list[OrderSync]
    said: str = ""
    stopped: bool = False

    def changed(self) -> bool:
        return any(o.changed() for o in self.orders)


class _Run:
    """一轮同步里共用的东西：配置、现在几点、云存储客户端、已经出过的图纸页。"""

    _UNSET = object()

    def __init__(self, conn, *, by: str = "", should_stop=None, progress=None, conf=None):
        from bll import clock

        self.conn = conn
        self.by = str(by or "")
        self.should_stop = should_stop or (lambda: False)
        self.progress = progress
        self.conf = conf or shop_config.settings()
        self.now = clock.now_str()
        #: 这一趟读没读来源：读了才把「同步于」换成现在（重新对图那一趟不读，置空串 = 同步时间不动）
        self.synced_at = self.now
        self._client = self._UNSET
        self.drawn: dict = {}        # 图纸页键 -> {"sha", "w", "h", "px"}
        self.paths: dict = {}        # 文件编号 -> (本机路径, 那一句)

    def check(self) -> None:
        if self.should_stop():
            raise Stopped()

    def say(self, said: str) -> None:
        if self.progress is not None:
            try:
                self.progress(str(said))
            except Exception:  # noqa: BLE001 - 进度回调出错不拦同步
                pass

    def client(self):
        if self._client is self._UNSET:
            from bll.store import oss

            self._client = oss.load_client()
        return self._client

    def path_of(self, file_id: int) -> tuple:
        got = self.paths.get(int(file_id))
        if got is None:
            from bll.store import blobs

            try:
                path, said = blobs.materialize(self.conn, {"id": int(file_id)})
            except Exception as exc:  # noqa: BLE001 - 取件那一路的错只当这份图纸取不回来
                _LOG.warning("车间：图纸 %s 取件出错：%s: %s", file_id, type(exc).__name__, exc)
                path, said = "", ""
            got = self.paths[int(file_id)] = (str(path or ""), str(said or ""))
        return got


# ---------------------------------------------------------------- 状态跟着来源走

def next_state(state: str, prev_state: str, extra: dict, finished) -> tuple:
    """来源读到这张任务单了：它该是什么状态。交回 (新状态, extra 里要改的几格)；不用动交回 (state, {})。

    - 之前判成撤了的，又有了：回撤之前那一种（没记就是待下发）；
    - ERP 说走完流程了（`finished is True`）：转完工，记下是照 ERP 转的、转之前是哪一种；
    - ERP 说没走完（`finished is False`）而它是照 ERP 转的完工：回转之前那一种；
    - 排单的人把 ERP 判完工的单手工退回过（`extra.keep_open`）：ERP 还说走完了也不再转，等 ERP 说没走完才放开；
    - 读不出走没走完（None）：不动。"""
    extra = extra if isinstance(extra, dict) else {}
    patch: dict = {}
    if state == model.GONE:
        state = prev_state if prev_state in model.STATES and prev_state != model.GONE else model.DRAFT
    if finished is True and state in (model.DRAFT, model.WITHDRAWN, model.RELEASED):
        if extra.get("keep_open"):
            return state, patch
        patch = {"done_by": model.DONE_BY_ERP, "done_from": state}
        state = model.DONE
    elif finished is False and state == model.DONE and extra.get("done_by") == model.DONE_BY_ERP:
        back = str(extra.get("done_from") or "")
        state = back if back in (model.DRAFT, model.WITHDRAWN, model.RELEASED) else model.RELEASED
        patch = {"done_by": "", "done_from": ""}
    elif finished is False and extra.get("keep_open"):
        patch = {"keep_open": False}
    return state, patch


def _settle_state(run: _Run, out: OrderSync, sheet, task) -> None:
    """照 `next_state` 改这张单的状态，记进结果。没下发过的单转完工不记更改记录（第一次同步会带进来一大批早就做完的）。"""
    before = sheet.state
    target, patch = next_state(sheet.state, sheet.prev_state, sheet.extra, task.finished)
    if target == before:
        if patch:
            store.touch(run.conn, sheet.id, extra=patch)
            sheet.extra.update(patch)
        return
    quiet = before == model.DRAFT and target == model.DONE
    if before == model.GONE:
        mid = sheet.prev_state if sheet.prev_state in model.STATES and sheet.prev_state != model.GONE else model.DRAFT
        if not store.set_state(run.conn, sheet, mid, by=run.by):
            return
        out.back.append(sheet.task_no)
        if mid == target:
            return
    if not store.set_state(run.conn, sheet, target, by=run.by, log=not quiet):
        return
    if patch:
        store.touch(run.conn, sheet.id, extra=patch)
        sheet.extra.update(patch)
    if target == model.DONE:
        out.done.append(sheet.task_no)
    elif before == model.DONE:
        out.undone.append(sheet.task_no)


def _mark_gone(run: _Run, out: OrderSync, order_no: str, live: set) -> None:
    """这张订单名下、来源里已经没有的任务单：转成撤了（留在列表里标红，勾与手写留档）。`local:` 的单不判。"""
    for sheet in store.list_sheets(run.conn, order_no=order_no):
        if sheet.state == model.GONE or sheet.order_uid.startswith(LOCAL_UID):
            continue
        if (sheet.task_no, sheet.order_uid) in live:
            continue
        if store.set_state(run.conn, sheet, model.GONE, by=run.by):
            out.gone.append(sheet.task_no)


# ---------------------------------------------------------------- 这一单的图纸

def _name_of(row: dict) -> str:
    raw = str(row.get("archive_path") or row.get("src_path") or "")
    name = Path(raw.replace(chr(92), "/")).name if raw else ""
    if not name and row.get("oss_key"):
        name = str(row["oss_key"]).rsplit("/", 1)[-1]
    return name


def drawing_candidates(rows) -> list:
    """这一单的文件里哪几份拿去对图：[(files 行, 是不是确定是图纸)]。

    - DWG / DXF：是；
    - 单据类型标成「图纸」的（PDF、图片）：是；
    - 没分类的 PDF：先当候选，读出来是矢量图纸才用（`_pdf_is_drawing`）；
    - 任务单、合同、料单这些认得出不是图纸的：不拿（`NOT_DRAWING_KINDS`）。"""
    out = []
    for row in rows or ():
        row = dict(row)
        doc_kind = str(row.get("doc_kind") or "")
        if doc_kind in NOT_DRAWING_KINDS:
            continue
        suffix = Path(_name_of(row)).suffix.lower()
        if suffix in _CAD_SUFFIXES or doc_kind == "drawing" or str(row.get("kind") or "") == "drawing":
            out.append((row, True))
        elif suffix == _PDF_SUFFIX:
            out.append((row, False))
    return out


def _pdf_is_drawing(path: str) -> bool:
    """没分类的 PDF 是不是矢量图纸（判据 `pdf_classify`，只看第 1 页，毫秒级）。判不出当不是。"""
    try:
        from bll.dwg.pdf_classify import classify_pdf

        return str(classify_pdf(path).kind) == "pdf_vector"
    except Exception as exc:  # noqa: BLE001
        _LOG.warning("车间：判不出 %s 是不是图纸：%s: %s", path, type(exc).__name__, exc)
        return False


def _file_sha(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _order_drawings(run: _Run, out: OrderSync, order_id) -> dict:
    """这一单的图纸索引：{文件编号: DrawingIndex}。取不回来、读不出的那几份各记一句，不拦别的。"""
    if order_id is None:
        return {}
    from bll.shop import drawing_index
    from bll.store.customer_overview import order_file_rows

    try:
        rows = order_file_rows(run.conn, int(order_id))
    except Exception as exc:  # noqa: BLE001 - 列不出这一单的文件就当没有图纸，任务单页照出
        _LOG.warning("车间：列不出订单 %s 的文件：%s: %s", order_id, type(exc).__name__, exc)
        return {}
    indexes: dict = {}
    for row, sure in drawing_candidates(rows):
        run.check()
        fid = int(row["id"])
        name = _name_of(row) or f"#{fid}"
        memo_key = (fid, str(row.get("sha256") or ""), row.get("size_bytes"), str(row.get("oss_key") or ""))
        hit = _INDEX_MEMO.get(memo_key)
        if hit is None:
            path, _said = run.path_of(fid)
            if not path:
                out.notes.append(text.DRAWING_NOT_HERE.format(name=name))
                continue
            if not sure and not _pdf_is_drawing(path):
                _remember(memo_key, None)
                continue
            run.say(name)
            try:
                index = drawing_index.index_file(path, file_id=fid, sha=_file_sha(path), name=name,
                                                 should_stop=run.should_stop)
            except Exception as exc:  # noqa: BLE001 - 一份图纸读炸了不拦这一单
                _LOG.warning("车间：图纸 %s 读不出：%s: %s", name, type(exc).__name__, exc)
                continue
            run.check()
            _remember(memo_key, index)
            hit = index
        elif hit is False:
            continue
        if not hit.ok or not hit.pages:
            if sure and hit.said:
                out.notes.append(text.DRAWING_FAILED.format(name=name, why=hit.said))
            continue
        indexes[fid] = hit
    return indexes


def _key_of(value) -> str:
    """客户、项目名称比的时候：折全角、去空白、不分大小写。"""
    import unicodedata

    return "".join(unicodedata.normalize("NFKC", str(value or "")).split()).casefold()


def _day_of(value):
    from datetime import date

    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


def _project_orders(conn, order_id, conf, *, customer: str = "", project: str = "") -> list:
    """同一个项目的另几单：[(订单编号, 订单号)]，登记日期离这一单近的先。

    一个项目 = 客户与项目名称都一样（`_key_of` 比），两格都不空；订单表上没写的那一格拿任务单上的（`customer` /
    `project`）。只看登记日期离这一单不超过 `match.project_days` 天的（0 = 不限），最多 `match.project_max_orders` 单。
    读不出就当没有别的订单。"""
    limit = int(conf["match"].get("project_max_orders") or 0)
    if order_id is None or limit <= 0:
        return []
    try:
        me = conn.execute("SELECT customer, project_name, created_at FROM orders WHERE id = ?",
                          (int(order_id),)).fetchone()
    except Exception as exc:  # noqa: BLE001 - 订单表读不出就只看本单
        _LOG.warning("车间：读不出订单 %s：%s: %s", order_id, type(exc).__name__, exc)
        return []
    if me is None:
        return []
    me = dict(me)
    cust = str(me.get("customer") or "").strip() or str(customer or "").strip()
    proj = _key_of(me.get("project_name")) or _key_of(project)
    if not cust or not proj:
        return []
    try:
        rows = conn.execute("SELECT id, order_no, project_name, created_at FROM orders WHERE customer = ? AND id <> ?",
                            (cust, int(order_id))).fetchall()
    except Exception as exc:  # noqa: BLE001
        _LOG.warning("车间：列不出客户 %s 的订单：%s: %s", cust, type(exc).__name__, exc)
        return []
    days = int(conf["match"].get("project_days") or 0)
    mine = _day_of(me.get("created_at"))
    picked = []
    for row in rows:
        row = dict(row)
        if _key_of(row.get("project_name")) != proj:
            continue
        theirs = _day_of(row.get("created_at"))
        gap = abs((theirs - mine).days) if theirs is not None and mine is not None else 0
        if days and gap > days:
            continue
        picked.append((gap, int(row["id"]), str(row.get("order_no") or "")))
    picked.sort()
    return [(oid, no) for _gap, oid, no in picked[:limit]]


def _project_drawings(run: _Run, out: OrderSync, order_id, *, customer: str = "", project: str = "") -> tuple:
    """这一单的图纸，外加同一个项目另几单的：({文件编号: DrawingIndex}, {借来的文件编号: 那一单的订单号})。
    本单的排在前面（同一份内容本单先占）；另几单取不回来的那几份不记原因（不是这一单的事）。"""
    indexes = _order_drawings(run, out, order_id)
    borrowed: dict = {}
    for oid, order_no in _project_orders(run.conn, order_id, run.conf, customer=customer, project=project):
        run.check()
        quiet = OrderSync(order_no=order_no)
        for fid, index in _order_drawings(run, quiet, oid).items():
            if fid not in indexes:
                indexes[fid] = index
                borrowed[fid] = order_no or f"#{oid}"
    return indexes, borrowed


def _scan_refs(run: _Run, out: OrderSync, tasks, indexes: dict) -> None:
    """扫描件 / 照片样的图纸：行上的图号在图框图号与 PDF 文字里都没对上时，认这几份图纸图签上的图号（`scan_refs`，
    2026-12-07）。认出来的挂在页上（`DrawingPage.scan_ref`），`match` 照判定表 3' 对、恒等排单的人核过。"""
    from bll.shop import scan_refs
    from bll.shop.drawing_index import KIND_IMAGE

    images = [i for i in indexes.values() if i.kind == KIND_IMAGE]
    if not images or not scan_refs.wanted_refs(tasks, indexes.values()):
        return
    paths = {i.file_id: run.path_of(i.file_id)[0] for i in images}
    for name, why in scan_refs.attach(images, paths, conf=run.conf, should_stop=run.should_stop, progress=run.say):
        out.notes.append(text.SCAN_NOT_READ.format(name=name, why=why))
    run.check()


def _remember(key: tuple, index) -> None:
    if len(_INDEX_MEMO) >= _INDEX_MEMO_MAX:
        _INDEX_MEMO.clear()
    _INDEX_MEMO[key] = index if index is not None else False


def forget_indexes() -> None:
    """清掉进程里记着的图纸索引：换了账号 / 公司（文件编号是另一个库的）时调，测试也用。"""
    _INDEX_MEMO.clear()


# ---------------------------------------------------------------- 出一版

def _sig(parts) -> str:
    raw = json.dumps(parts, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def row_sig(row) -> str:
    """一行内容的指纹（和上一版比哪几行改过）。"""
    return _sig([model.num_text(row.seq), row.glass_no, model.num_text(row.width_mm), model.num_text(row.height_mm),
                 model.num_text(row.qty), model.num_text(row.area_m2), row.process_req, row.flow_card_text])


def head_sig(task) -> str:
    return _sig([task.customer, task.project, task.product, [str(s) for s in task.flow], task.delivery_date,
                 task.packaging, task.quality, task.remark])


def _links_of_match(tm) -> dict:
    """对图结果里决定清单长相的那几样（比新旧用）。"""
    if tm is None:
        return {"links": [], "rows": {}, "none": False}
    return {"links": sorted([str(l.page_key), str(l.how), bool(l.pending)] for l in tm.links),
            "rows": {str(k): [str(p) for p in v] for k, v in sorted(tm.rows.items()) if v},
            "none": bool(tm.no_drawing)}


def _links_of_manifest(manifest: dict) -> dict:
    drawings = [d for d in (manifest.get("drawings") or []) if isinstance(d, dict)]
    return {"links": sorted([str(d.get("key") or ""), str(d.get("how") or ""), bool(d.get("pending"))]
                            for d in drawings),
            "rows": {str(r.get("key") or ""): [str(p) for p in (r.get("drawings") or [])]
                     for r in sorted(mf.rows(manifest), key=lambda r: str(r.get("key") or "")) if r.get("drawings")},
            "none": bool(manifest.get("no_drawing"))}


def _draw_missing(run: _Run, out: OrderSync, tm, indexes: dict, old: dict) -> None:
    """把这张任务单用到、手上还没有的图纸页出成 PNG，记进 `run.drawn`。上一版清单里有同一个页键的直接沿用：
    上一版传上云了的不用再传；上一版没上云（单机）而这台电脑留着底的，沿用那张图、标成要传（现在配了云存储就补传）。"""
    from bll.shop import drawing_pages

    known = {str(d.get("key") or ""): d for d in (old.get("drawings") or []) if isinstance(d, dict)}
    todo: dict = {}
    for link in tm.links:
        key = str(link.page_key)
        if key in run.drawn:
            continue
        prev = known.get(key)
        if prev and pages.valid_sha(prev.get("sha")):
            in_cloud = old.get("cloud", True) is not False
            if in_cloud or pages.local_path(str(prev["sha"])) is not None:
                run.drawn[key] = {"sha": str(prev["sha"]), "w": prev.get("w"), "h": prev.get("h"),
                                  "px": list(prev.get("px") or []), "fresh": not in_cloud}
                continue
        todo.setdefault(int(link.file_id), []).append(int(link.page_no))
    for fid, page_nos in todo.items():
        run.check()
        index = indexes.get(fid)
        name = getattr(index, "name", "") or f"#{fid}"
        path, _said = run.path_of(fid)
        if index is None or not path:
            out.notes.append(text.DRAWING_NOT_HERE.format(name=name))
            continue
        run.say(name)
        try:
            got, said = drawing_pages.render_pages(path, index, sorted(set(page_nos)), conf=run.conf,
                                                   should_stop=run.should_stop)
        except Exception as exc:  # noqa: BLE001 - 出图那一路的错只当这份图纸没出成
            _LOG.warning("车间：图纸 %s 出页出错：%s: %s", name, type(exc).__name__, exc)
            got, said = {}, ""
        run.check()
        for page_no, page in (got or {}).items():
            run.drawn[index.page_key(int(page_no))] = {"sha": str(page.sha), "w": page.w, "h": page.h,
                                                       "px": list(page.px or ()), "fresh": True}
        if len(got or {}) < len(set(page_nos)):
            out.notes.append(text.DRAWING_FAILED.format(name=name, why=said) if said
                             else text.DRAWING_NO_PAGES.format(name=name))


def _upload(run: _Run, shas) -> tuple:
    """把这一版新出的页图传上云。交回 (上云了没有, 没传上去的原因)。没配云存储：(False, "")，照写清单。"""
    client = run.client()
    if client is None:
        return False, ""
    for sha in shas:
        run.check()
        ok, why = pages.put(sha, client=client)
        if not ok:
            return False, why or pages.NOT_HERE
    return True, ""


def _publish(run: _Run, out: OrderSync, sheet, task, tm, indexes: dict) -> str:
    """看这张任务单要不要出新版，要就出。交回 "new" / "revised" / "same" / "failed"（failed 的原因已记进 out）。"""
    from bll.shop import sheet_page

    content = model.content_hash(task)
    old = store.manifest_of(run.conn, sheet.id) if sheet.cur_rev else {}
    meta = store.rev_meta(run.conn, sheet.id, sheet.cur_rev) if sheet.cur_rev else {}
    same_content = bool(old) and meta.get("content_hash") == content \
        and int(meta.get("layout_ver") or 0) == sheet_page.LAYOUT_VERSION
    late_cloud = bool(old) and old.get("cloud") is False and run.client() is not None
    links = _links_of_match(tm)
    if same_content and not late_cloud and links == _links_of_manifest(old):
        return "same"

    if same_content and not late_cloud:
        page_list = [dict(p) for p in (old.get("pages") or []) if isinstance(p, dict)]
        row_list = [dict(r) for r in mf.rows(old)]
        fresh_shas: list = []
    else:
        got = sheet_page.render(task, conf=run.conf, should_stop=run.should_stop)
        if got.stopped:
            raise Stopped()
        if not got.ok:
            out.failed.append((sheet.task_no, got.said or text.BROKEN))
            return "failed"
        page_list = sheet_page.manifest_pages(got)
        row_list = sheet_page.manifest_rows(task, got)
        fresh_shas = [str(p.get("sha") or "") for p in page_list]

    drawings: list = []
    if tm is not None and tm.links:
        _draw_missing(run, out, tm, indexes, old)
        for link in tm.links:
            page = run.drawn.get(str(link.page_key))
            if page is None:
                continue
            drawings.append({"key": str(link.page_key), "sha": page["sha"], "w": page["w"], "h": page["h"],
                             "px": list(page.get("px") or []), "title": str(link.title or ""),
                             "file_id": int(link.file_id), "page": int(link.page_no), "how": str(link.how),
                             "pending": bool(link.pending)})
            if link.from_order:
                drawings[-1]["from_order"] = str(link.from_order)
            if page.get("fresh"):
                fresh_shas.append(page["sha"])
    have = {d["key"] for d in drawings}
    sigs = {r.row_key: row_sig(r) for r in task.rows}
    row_links = tm.rows if tm is not None else {}
    for row in row_list:
        key = str(row.get("key") or "")
        row["drawings"] = [str(p) for p in (row_links.get(key) or []) if str(p) in have]
        row["sig"] = sigs.get(key, "")

    cloud, why = _upload(run, [s for s in dict.fromkeys(fresh_shas) if s])
    if why:
        out.failed.append((sheet.task_no, text.PAGE_UPLOAD_FAILED.format(why=why)))
        return "failed"
    if not cloud:
        out.cloud_said = pages.NO_CLOUD
    old_sigs = {str(r.get("key") or ""): str(r.get("sig") or "") for r in mf.rows(old)}
    head = head_sig(task)
    manifest = {
        "v": mf.VERSION,
        "task": {"task_no": task.task_no, "order_no": task.order_no, "customer": task.customer,
                 "project": task.project, "product": task.product, "delivery_date": task.delivery_date,
                 "packaging": task.packaging, "quality": task.quality, "source": task.source},
        "flow": shop_config.flow_colors(task.flow, run.conf),
        "pages": page_list,
        "rows": row_list,
        "drawings": drawings,
        "no_drawing": bool(tm is not None and tm.no_drawing),
        "changed": [k for k, sig in sigs.items() if old and old_sigs.get(k) != sig],
        "head_changed": bool(old) and str(old.get("head_sig") or "") != head,
        "head_sig": head,
        "cloud": bool(cloud),
        "synced_at": run.synced_at or str(old.get("synced_at") or ""),
        "src": task.to_dict(),
    }
    first = not sheet.cur_rev
    rev = store.add_rev(run.conn, sheet, manifest, content_hash=content, layout_ver=sheet_page.LAYOUT_VERSION,
                        by=run.by)
    if rev is None:
        return "same"                # 别的电脑刚出了这一版
    marks.rebuild_progress(run.conn, sheet, manifest)
    run.conn.commit()
    return "new" if first else "revised"


def _order_id(conn, order_no: str):
    from bll.store import order_ops

    try:
        found = order_ops.find_order(conn, order_no)
    except Exception as exc:  # noqa: BLE001 - 订单表读不出不拦车间
        _LOG.warning("车间：找不到订单 %s 的文件夹：%s: %s", order_no, type(exc).__name__, exc)
        return None
    return int(found["id"]) if found and found.get("id") is not None else None


def _adopt_local(run: _Run, task) -> None:
    """ERP 读到的任务单，库里只有从 PDF 建起来的那一行（`local:`）：接到 ERP 的订单内码上。"""
    if task.order_uid.startswith(LOCAL_UID) or store.find_sheet(run.conn, task.task_no, task.order_uid) is not None:
        return
    for sheet in store.list_sheets(run.conn, task_no=task.task_no):
        if sheet.order_uid.startswith(LOCAL_UID) and sheet.state != model.GONE:
            if store.rekey_sheet(run.conn, sheet.id, task.order_uid, task.erp_uid):
                run.conn.commit()
            return


def _apply(run: _Run, out: OrderSync, tasks, *, judge_gone: bool) -> None:
    """把读到的这几张任务单写进库：建行 / 更新抬头 → 状态 → 要出新版就出。"""
    order_no = out.order_no
    order_id = _order_id(run.conn, order_no)
    tasks = [t for t in tasks if t.task_no]
    matches: dict = {}
    indexes: dict = {}
    if tasks:
        from bll.shop import match

        indexes, borrowed = _project_drawings(run, out, order_id, customer=tasks[0].customer,
                                              project=tasks[0].project)
        _scan_refs(run, out, tasks, indexes)
        pins = store.load_pins(run.conn, order_no)
        matches = match.match_order(tasks, list(indexes.values()), pins, conf=run.conf, borrowed=borrowed) or {}
    live = set()
    for task in tasks:
        run.check()
        run.say(task.task_no)
        if judge_gone:
            _adopt_local(run, task)
        sheet, _created = store.upsert_sheet(run.conn, task, order_id=order_id, synced_at=run.synced_at)
        run.conn.commit()
        live.add((sheet.task_no, sheet.order_uid))
        _settle_state(run, out, sheet, task)
        what = _publish(run, out, sheet, task, matches.get(task.task_no), indexes)
        {"new": out.new, "revised": out.revised, "same": out.same}.get(what, []).append(task.task_no)
        store.touch(run.conn, sheet.id, synced_at=run.synced_at,
                    erp_progress=dict(task.step_progress) if task.step_progress else None)
    if judge_gone:
        _mark_gone(run, out, order_no, live)


def sync_order(conn, order_no: str, *, session=None, source: str = SOURCE_ERP, by: str = "", should_stop=None,
               progress=None, conf=None) -> OrderSync:
    """同步一张订单的任务单。`source="erp"` 要给 `session`（排单人本人的 ERP 会话）；`"pdf"` 读已导入的任务单。
    永不抛：来源、库、排版出的错都落成 `OrderSync.said` 里的一句。"""
    from bll.shop import sources

    order_no = model.clean_no(order_no)
    out = OrderSync(order_no=order_no)
    run = _Run(conn, by=by, should_stop=should_stop, progress=progress, conf=conf)
    try:
        run.check()
        if source == SOURCE_PDF:
            tasks = sources.from_pdf(conn, order_no=order_no)
            out.source_state = "ok"
            judge_gone = False
        else:
            got = sources.from_erp(session, order_no)
            out.source_state = str(got.state or "ok")
            tasks = list(got.tasks or ()) if out.source_state == "ok" else []
            judge_gone = True
        out.ok = True
        _apply(run, out, tasks, judge_gone=judge_gone)
        if out.source_state == "missing" and not out.changed():
            out.said = text.SYNC_MISSING.format(order_no=order_no)
        elif out.source_state == "not_placed" and not out.changed():
            out.said = text.SYNC_NOT_PLACED.format(order_no=order_no)
    except Stopped:
        out.stopped = True
        out.said = text.SYNC_STOPPED.format(order_no=order_no)
    except store.ShopUnavailable as exc:
        out.ok = False
        out.said = text.SYNC_ERR.format(order_no=order_no, why=str(exc))
    except Exception as exc:  # noqa: BLE001 - 来源（ErpError 的 str 就是中文原因）与别的错：这一单不动
        out.ok = False
        out.said = text.SYNC_ERR.format(order_no=order_no, why=_why(exc))
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
    return out


def _why(exc: Exception) -> str:
    try:
        from bll.erp_api.session import ErpError

        if isinstance(exc, ErpError):
            return str(exc)
    except Exception:  # noqa: BLE001
        pass
    from bll import errtext

    _LOG.warning("车间：同步出错：%s: %s", type(exc).__name__, exc)
    return errtext.said(exc)


def rematch_order(conn, order_no: str, *, by: str = "", should_stop=None, progress=None, conf=None) -> OrderSync:
    """排单的人改了这一单的图纸对应（指定图纸、核过、这张没有图、全给每张任务单）之后：不读来源，
    照库里记着的归一数据（清单的 `src`）重新对图，变了的任务单出新版。"""
    order_no = model.clean_no(order_no)
    out = OrderSync(order_no=order_no, source_state="ok")
    run = _Run(conn, by=by, should_stop=should_stop, progress=progress, conf=conf)
    try:
        tasks = []
        for sheet in store.list_sheets(conn, order_no=order_no):
            if sheet.state == model.GONE or not sheet.cur_rev:
                continue
            src = store.manifest_of(conn, sheet.id).get("src")
            if isinstance(src, dict):
                tasks.append(model.ShopTask.from_dict(src))
        out.ok = True
        for task in tasks:
            task.finished = None             # 重新对图不碰状态
            task.step_progress = {}          # 也不拿出这一版时的 ERP 进度盖掉后来同步到的
        run.synced_at = ""
        _apply(run, out, tasks, judge_gone=False)
        out.said = (text.PINS_SAVED.format(order_no=order_no, n=len(out.revised)) if out.revised
                    else text.PINS_SAME.format(order_no=order_no))
    except Stopped:
        out.stopped = True
        out.said = text.SYNC_STOPPED.format(order_no=order_no)
    except store.ShopUnavailable as exc:
        out.ok = False
        out.said = str(exc)
    except Exception as exc:  # noqa: BLE001
        out.ok = False
        out.said = text.SYNC_ERR.format(order_no=order_no, why=_why(exc))
    return out


# ---------------------------------------------------------------- 一轮同步哪几张订单

def scope(conn, session=None, *, conf=None, extra=()) -> list:
    """这一轮要同步的订单号，照先后：手输的 → 已下发 / 撤回的单所在的订单（工人正看着的，恒在）
    → ERP 里近 N 天动过、本机还没有它的任务单的订单（新审的）→ 待下发的单所在的订单（最久没同步的先）
    → 其余近 N 天动过的订单。手输与已下发 / 撤回之外最多 `sync.max_orders` 张。

    2026-12-15 排查：原先待下发的照排序（最老的先）排在近几天的订单前面，没下发、ERP 里又没做完的单攒过 `max_orders`
    （缺省 40，四天左右的量）之后，新审的订单一张都进不来，只有排单人手输单号才看得到；待下发的也总是最老那 40 张被同步，
    后面的轮不到。现在新审的先给；待下发的按 `synced_at` 轮着来，每一轮同步过的排到后面去。"""
    conf = conf or shop_config.settings()
    out: list = []

    def add(no) -> None:
        no = model.clean_no(no)
        if no and no not in out:
            out.append(no)

    for no in extra or ():
        add(no)
    sheets = [s for s in store.list_sheets(conn) if not s.order_uid.startswith(LOCAL_UID)]
    for sheet in sheets:
        if sheet.state in (model.RELEASED, model.WITHDRAWN):
            add(sheet.order_no)
    fixed = len(out)
    recent: list = []
    if session is not None:
        from bll.erp_api import tasks as erp_tasks

        try:
            recent = list(erp_tasks.recent_orders(session, conf["sync"]["recent_days"]) or ())
        except Exception as exc:  # noqa: BLE001 - 列不出近几天的订单不拦已经在排的那几张
            _LOG.warning("车间：列不出近几天的订单：%s: %s", type(exc).__name__, exc)
            recent = []
    known = {model.clean_no(s.order_no) for s in sheets}
    for no in recent:
        if model.clean_no(no) not in known:
            add(no)
    for sheet in sorted((s for s in sheets if s.state == model.DRAFT), key=lambda s: s.synced_at or ""):
        add(sheet.order_no)
    for no in recent:
        add(no)
    return out[:fixed + int(conf["sync"]["max_orders"])]


def run(conn, session, *, order_nos=None, by: str = "", should_stop=None, progress=None, conf=None) -> RunResult:
    """同步一轮（`order_nos` 不给 = 照 `scope` 算）。连着两张订单都读不出就停——多半是 ERP 整个连不上，
    不逐张去撞。顺手把 ERP 的工序字典存下来（车间名单挑工序用）。"""
    conf = conf or shop_config.settings()
    result = RunResult()
    stop = should_stop or (lambda: False)
    try:
        todo = [model.clean_no(n) for n in order_nos] if order_nos is not None else scope(conn, session, conf=conf)
    except store.ShopUnavailable as exc:
        result.said = str(exc)
        return result
    if order_nos is None and session is not None:
        from bll.erp_api import tasks as erp_tasks

        try:
            store.save_steps(conn, erp_tasks.step_names(session))
        except Exception as exc:  # noqa: BLE001 - 工序字典读不出只是名单里少几样可挑的
            _LOG.warning("车间：工序字典没存上：%s: %s", type(exc).__name__, exc)
    misses = 0
    for order_no in [n for n in todo if n]:
        if stop():
            result.stopped = True
            break
        got = sync_order(conn, order_no, session=session, by=by, should_stop=should_stop, progress=progress,
                         conf=conf)
        result.orders.append(got)
        if got.stopped:
            result.stopped = True
            break
        misses = 0 if got.ok else misses + 1
        if misses >= 2:
            break
    if not result.orders:
        result.said = text.SYNC_RUN_NONE
        return result
    bad = [o for o in result.orders if not o.ok and not o.stopped]
    if bad and len(bad) == len(result.orders):
        result.said = bad[0].said
        return result
    totals = OrderSync()
    for o in result.orders:
        for name in ("new", "revised", "same", "failed", "gone", "back", "done", "undone"):
            getattr(totals, name).extend(getattr(o, name))
    parts = totals.parts()
    result.said = text.SYNC_RUN.format(orders=len([o for o in result.orders if o.ok]),
                                       parts="，".join(parts) if parts else text.SYNC_SAME.format(n=0))
    return result
