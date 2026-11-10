"""散件审单：几份不属于任何一单的文件先审一遍、不建单（2026-11-08）。

由来
----
用户 2026-11-08：「AI审单不仅仅审理已经建好的单子，随便放进去几个文件也应该能审，所以需要单独界面」；
问过怎么审，拍板「先审不建单」——登记成不属于任何一单的散件、当场出审单结果，满意了再「放进云文件夹」（新建一单或追加进已有），
不留空壳单（`bll/check/from_files.py` 当年为临时核对建单，库里留下过 340 张空壳）。

口径
----
1. **散件就是 `files.order_id` 为空的那几行**，样子与电脑版对话里放进来的文件、资源页「只登记档案」的一模一样
   （`importer.import_file(parse=False)`：`parse_status='registered'`、单据类型按名字认、`change_log` 记一笔 `import_file`、
   「归到「未分类」」；手机那边登记的同样子，源路径写 `mobile://<账号>/<文件名>`）。**不解析**——解析合同 / 任务单会建单。
2. **零写库、零模型就能出结论**：`load` 照 `evidence.load` 的样子摆一份没有订单的 `LooseData`（订单那一行一格都没有、
   人工答案空、状态基线空），`evaluate` 交给 `service.evaluate(conn, 0, data=…)`——判法与订单那一路**同一个函数**。
   交结论时不标状态、不建客户档案（`status_sync` / `customer_link.sync` 认 `res.loose` 不写），也不许补答（`answers` 认 ≤ 0 的单号不写）。
3. **读过的跟着内容走**：AI 读后记录按文件内容的 sha 存（`facts_store`），这几份放进文件夹之后那一单直接认得、不重读；
   工厂能不能做那一份按这几份文件的内容存（`capability_ai.set_key`，`cap-set-<库>-<审单键>`），新建一单、全数搬进去时抄给那一单。
4. **谁的散件谁审**：看不见的文件不收（`customer_overview.hidden_file_ids`）；有限制的身份（`limits.restricted`）只收自己登记的散件
   （`change_log` 里那一笔 `import_file` 的 actor 以「<账号>@」开头）；已经在某一单里的照审、标 `elsewhere`，放的时候不挪。
   知识库原件与本系统出的产物（导出、台账、已制合同…）一律不收（字面量 `NOT_LOOSE_KINDS`，不依赖别处那一份带没带它）。
5. **放进云文件夹**走整理页同一扇门（`to_folder.put_into_folder`）；这里只先拦一道：要新建一单、却一份都搬不进去（全在别的
   文件夹里）就不建，免得留一张空壳。

界面不在这一层：电脑版「AI审单」页（`activity/audit_activity.py`）、网页版（`web/server/routers/audit.py`）、手机服务端（快照里照调）。
"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from bll.inbox import evidence

_log = logging.getLogger(__name__)

#: 散件那一份结论的「订单编号」（`InboxResult.order_id`）；凡是按单号存的东西见了 ≤ 0 一律不存（见文件头第 2、3 条）
LOOSE_ORDER_ID = 0
#: 不收的单据类型：本系统出的产物、已制合同（同 `customer_overview._NOT_CUSTOMER_DOC_KINDS`）+ 知识库原件（2026-11-08）
NOT_LOOSE_KINDS = ("export", "ledger", "drawing_sheets", "converted", "contract_final", "kb_original")
#: 缺省值（与 `config/inbox.example.yaml` 的 `loose` 段、`bll/inbox/config.INBOX_DEFAULTS` 同值）
DEFAULT_MAX_FILES = 20
DEFAULT_CHUNK_FILES = 5
#: 没收的几种原因（`LooseData.dropped` 的键）
DROP_TOO_MANY = "too_many"
DROP_MISSING = "missing"
DROP_NOT_MATERIAL = "not_material"
DROP_HIDDEN = "hidden"
#: 一次查库最多带几个编号（老 SQLite 一句最多 999 个参数）
_CHUNK = 400
#: 散件那几行取哪几列（`evidence.load` 交给判法的文件行就是这几格 + parsed_json / archive_path）
_FILE_COLS = "id, order_id, sha256, created_at, doc_kind, kind, src_path, oss_key, parsed_json, archive_path"
_MARK_KEYS = ("id", "sha256", "created_at", "doc_kind", "kind", "src_path", "oss_key")


def loose_order() -> dict:
    """散件那一份「订单」：一格都没有（客户、项目、日期等读出来的证据说话）。`id` 是 None——按单号写的那几处一律不写。"""
    return {"id": None, "order_no": "", "customer": "", "project_name": "", "order_date": "",
            "delivery_date": "", "status": ""}


@dataclass
class LooseData(evidence.OrderData):
    """几份散件要看的全部行（形状同 `evidence.OrderData`，判法照用）。"""

    #: 这几份文件的审单键（`audit_key`）：同样几份文件（按内容）恒是同一个
    audit_key: str = ""
    #: 已经在某一单里的那几份：{文件 id: {订单 id…}}（照审，放进文件夹时不挪）
    elsewhere: dict = field(default_factory=dict)
    #: 没收的：{原因: [文件 id…]}（`DROP_*`）
    dropped: dict = field(default_factory=dict)


# ---------------------------------------------------------------- 配置

def _section(settings) -> dict:
    if settings is None:
        from bll.inbox.config import inbox_settings

        settings = inbox_settings()
    sec = settings.get("loose") if isinstance(settings, dict) else None
    return sec if isinstance(sec, dict) else {}


def _knob(settings, name: str, default: int) -> int:
    try:
        value = int(_section(settings).get(name, default))
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


def max_files(settings=None) -> int:
    """一次最多审几份（`inbox.yaml` 的 `loose.max_files`，写错 / 不写按缺省）。"""
    return _knob(settings, "max_files", DEFAULT_MAX_FILES)


def chunk_files(settings=None) -> int:
    """网页版后台一批读几份（`loose.chunk_files`）。"""
    return _knob(settings, "chunk_files", DEFAULT_CHUNK_FILES)


# ---------------------------------------------------------------- 审单键

def content_key(row: dict) -> str:
    """一份文件按内容认的那一格：整份内容的 sha；没量到的退回 `id-<编号>`（同读后记录标记那一截）。"""
    sha = str(row.get("sha256") or "").strip()
    return sha or f"id-{int(row['id'])}"


def audit_key(rows) -> str:
    """这几份文件的审单键：各自内容键去重、排好再取摘要的前 16 位。先后、重复、换编号重新登记都不变。没有文件是空串。"""
    keys = sorted({content_key(r) for r in rows or () if isinstance(r, dict) and r.get("id") is not None})
    if not keys:
        return ""
    return hashlib.sha1(json.dumps(keys, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------- 认哪几份

def _ids(file_ids) -> list[int]:
    out: list[int] = []
    seen: set = set()
    for x in file_ids or ():
        try:
            i = int(x)
        except (TypeError, ValueError):
            continue
        if i > 0 and i not in seen:
            seen.add(i)
            out.append(i)
    return out


def owned_ids(conn: sqlite3.Connection, ids, username: str) -> set[int]:
    """这几份里哪几份是这个账号登记的（`change_log` 里那一笔 `import_file` 的 actor 以「<账号>@」开头）。
    在 Python 里比开头，不拼 LIKE（账号里有 `_` / `%` 也不会认错人）。没给账号 = 一份都不算。"""
    user = str(username or "").strip()
    ids = sorted({int(i) for i in ids or ()})
    if not user or not ids:
        return set()
    head = f"{user}@"
    out: set[int] = set()
    for start in range(0, len(ids), _CHUNK):
        chunk = ids[start:start + _CHUNK]
        rows = evidence._rows(  # noqa: SLF001 - 同一个包里的取数小工具
            conn, f"SELECT entity_id, actor FROM change_log WHERE action = ? AND entity_kind = ?"
                  f" AND entity_id IN ({evidence._in(chunk)})",   # noqa: SLF001
            ["import_file", "file", *chunk])
        out.update(int(r["entity_id"]) for r in rows if str(r.get("actor") or "").startswith(head))
    return out


def file_rows(conn: sqlite3.Connection, file_ids, *, username: str = "",
              settings=None) -> tuple[list[dict], dict, dict]:
    """这几份里收下哪几份（见文件头第 4 条）→ (收下的文件行（照给的先后）, 没收的 {原因: [id]}, 已在某一单里的 {id: {订单…}})。"""
    from bll.auth import limits
    from bll.store import customer_overview

    ids = _ids(file_ids)
    dropped: dict = {}
    cap = max_files(settings)
    if len(ids) > cap:
        dropped[DROP_TOO_MANY] = ids[cap:]
        ids = ids[:cap]
    if not ids:
        return [], dropped, {}
    by_id: dict = {}
    for start in range(0, len(ids), _CHUNK):
        chunk = ids[start:start + _CHUNK]
        for r in evidence._rows(conn, f"SELECT {_FILE_COLS} FROM files WHERE id IN ({evidence._in(chunk)})",  # noqa: SLF001
                                chunk):
            by_id[int(r["id"])] = r
    missing = [i for i in ids if i not in by_id]
    not_material = [i for i in ids if i in by_id and str(by_id[i].get("doc_kind") or "") in NOT_LOOSE_KINDS]
    left = [i for i in ids if i in by_id and i not in set(not_material)]
    hidden: set = set(customer_overview.hidden_file_ids(conn, left)) if left else set()
    where = customer_overview.file_orders(conn, left) if left else {}
    if left and limits.restricted():
        free = [i for i in left if not where.get(i)]
        mine = owned_ids(conn, free, username)
        hidden |= {i for i in free if i not in mine}
    kept = [by_id[i] for i in left if i not in hidden]
    for reason, got in ((DROP_MISSING, missing), (DROP_NOT_MATERIAL, not_material),
                        (DROP_HIDDEN, [i for i in left if i in hidden])):
        if got:
            dropped[reason] = got
    elsewhere = {int(r["id"]): set(where[int(r["id"])]) for r in kept if where.get(int(r["id"]))}
    if elsewhere and limits.restricted():
        # 他看不见的那几单的编号不往外报（一份文件可能同时挂在他看得见与看不见的单上）
        seen = limits.visible_order_ids(conn, {o for oids in elsewhere.values() for o in oids})
        elsewhere = {fid: {o for o in oids if o in seen} for fid, oids in elsewhere.items()}
    return kept, dropped, elsewhere


def load(conn: sqlite3.Connection, file_ids, *, username: str = "", names=None, settings=None) -> LooseData:
    """几份散件要看的全部行（形状同 `evidence.load`）。一份都没收下也交回一份（`files` 空着、`dropped` 说为什么）。
    解析出来的行（合同 / 料单 / 任务单）**只取还没挂在任何一单上的**——已经在别的单里的文件，它那几行是那一单的。"""
    kept, dropped, elsewhere = file_rows(conn, file_ids, username=username, settings=settings)
    data = LooseData(order=loose_order(), dropped=dropped, elsewhere=elsewhere)
    data.files = []
    for r in kept:
        row = {k: r.get(k) for k in _MARK_KEYS}
        row["parsed_json"] = r.get("parsed_json") or "{}"
        row["archive_path"] = r.get("archive_path") or ""
        data.files.append(row)
    data.audit_key = audit_key(data.files)
    data.answers, data.drafts, data.status_base, data.final_files = {}, {}, {}, []
    fids = [int(f["id"]) for f in data.files]
    if fids:
        holes = evidence._in(fids)   # noqa: SLF001
        rows = evidence._rows        # noqa: SLF001
        data.contracts = rows(conn, f"SELECT * FROM contracts WHERE order_id IS NULL"
                                    f" AND (file_id IN ({holes}) OR scan_file_id IN ({holes})) ORDER BY id", fids + fids)
        data.lists = rows(conn, f"SELECT * FROM material_lists WHERE order_id IS NULL AND file_id IN ({holes})"
                                " ORDER BY id", fids)
        list_ids = [int(x["id"]) for x in data.lists]
        if list_ids:
            data.lines = rows(conn, f"SELECT * FROM material_lines WHERE material_list_id IN ({evidence._in(list_ids)})"  # noqa: SLF001
                                    " ORDER BY material_list_id, id", list_ids)
        data.sheets = rows(conn, f"SELECT * FROM task_sheets WHERE order_id IS NULL AND file_id IN ({holes})"
                                 " ORDER BY id", fids)
        sheet_ids = [int(x["id"]) for x in data.sheets]
        if sheet_ids:
            data.task_lines = rows(conn, f"SELECT * FROM task_lines WHERE task_sheet_id IN ({evidence._in(sheet_ids)})"  # noqa: SLF001
                                         " ORDER BY task_sheet_id, id", sheet_ids)
    return data


# ---------------------------------------------------------------- 结论（零写库、零模型）

def enrich(data: LooseData, res, names) -> bool:
    """读出来的客户名对上了档案（逐字 / 简写）就把那一家的档案带进 `data`（放进那一家的新文件夹之后「缺 N 项」不变）。
    带上了回 True（调用方再算一遍）。零写库：只读客户资料。"""
    link = getattr(res, "customer_link", None) if res is not None else None
    name = str(getattr(link, "customer", "") or "") if link is not None else ""
    if not name or data.customer is not None or str(getattr(link, "kind", "") or "") not in ("exact", "abbrev"):
        return False
    try:
        cust = names.customer(name)
        for n in names.match(name) or [name]:
            data.canonical_customer[str(n)] = str((cust or {}).get("name") or name)
    except Exception:  # noqa: BLE001 - 客户资料读不出只是少一条兜底
        cust = None
    if not cust:
        return False
    data.customer = cust
    return True


def evaluate(conn: sqlite3.Connection, data: LooseData | None, *, settings=None, plant=None, rules=None,
             names=None):
    """几份散件的结论（`service.evaluate(conn, 0, data=…)`，判法与订单那一路同一个函数），带上对得上的客户档案（`enrich`）。"""
    from bll.inbox import service

    if data is None:
        return None
    if names is None:
        names = evidence.CustomerNames(conn)
    res = service.evaluate(conn, LOOSE_ORDER_ID, settings=settings, plant=plant, rules=rules, data=data, names=names)
    if res is None:
        return None
    if enrich(data, res, names):
        again = service.evaluate(conn, LOOSE_ORDER_ID, settings=settings, plant=plant, rules=rules, data=data,
                                 names=names)
        if again is not None:
            res = again
    return res


def audit(conn: sqlite3.Connection, file_ids, *, username: str = "", settings=None, plant=None, rules=None,
          names=None):
    """收文件 + 出结论 → (LooseData, InboxResult | None)。一份都没收下时结论是 None。"""
    data = load(conn, file_ids, username=username, names=names, settings=settings)
    if not data.files:
        return data, None
    return data, evaluate(conn, data, settings=settings, plant=plant, rules=rules, names=names)


def file_states(conn: sqlite3.Connection, data: LooseData, settings: dict | None = None) -> dict[int, str]:
    """每一份读没读过：{文件 id: "read" | "unread" | "skipped"}（skipped = 这一类文件不交给 AI 读）。
    读失败过的算「还没读」（人点「让 AI 读一遍」才重读）。永不抛：读后记录取不出就一律算还没读。"""
    from bll.inbox import ai_read

    if settings is None:
        from bll.inbox.config import inbox_settings

        settings = inbox_settings()
    out: dict[int, str] = {}
    try:
        pending, _old = ai_read.pending_files(conn, data, settings, include_old=True)
        todo = {int(f["id"]) for f in pending}
    except Exception:  # noqa: BLE001
        _log.exception("散件审单数读没读过出错")
        todo = {int(f["id"]) for f in data.files}
    for f in data.files:
        fid = int(f["id"])
        if ai_read.skipped(f, settings):
            out[fid] = "skipped"
        else:
            out[fid] = "unread" if fid in todo else "read"
    return out


def new_order_fields(res) -> dict:
    """「放进云文件夹 → 新建一单」那几格的预填：只取已经定下来的值（收到 / 人工 / 已确认），绝不带价钱。
    客户写档案里的标准名（对上了的话）；交货日期写成 YYYY-MM-DD（认不出就空着）。"""
    from bll.inbox import checklist

    out = {"customer": "", "project_name": "", "order_date": "", "delivery_date": ""}
    if res is None:
        return out
    settled = set(getattr(checklist, "SETTLED", ()) or ())
    for row in getattr(res, "items", None) or ():
        key = getattr(getattr(row, "spec", None), "key", "")
        if getattr(row, "status", "") not in settled:
            continue
        value = str(getattr(row, "value", "") or "").strip()
        if key == "customer" and value:
            out["customer"] = value
        elif key == "delivery_date" and value:
            out["delivery_date"] = evidence.norm_date(value)
    link = getattr(res, "customer_link", None)
    if link is not None and str(getattr(link, "kind", "") or "") in ("exact", "abbrev") and getattr(link, "customer", ""):
        out["customer"] = str(link.customer)
    return out


# ---------------------------------------------------------------- 登记（电脑版 / 网页版；手机服务端自己写那两行）

def reusable_file(conn: sqlite3.Connection, sha: str, *, username: str) -> int | None:
    """库里有没有这个账号自己登记过、同样内容、还没挂在任何一单上的散件（再审一次不再登记一份）：有回编号。
    知识库原件、本系统出的产物不算；没上云的不算（别的机器取不到）；已经解析出东西的不算（那是导入，不是散件）。"""
    sha = str(sha or "").strip()
    if not sha:
        return None
    rows = evidence._rows(  # noqa: SLF001
        conn, "SELECT id, doc_kind, oss_key, parse_status FROM files WHERE sha256 = ? AND order_id IS NULL ORDER BY id DESC",
        (sha,))
    rows = [r for r in rows if str(r.get("doc_kind") or "") not in NOT_LOOSE_KINDS and str(r.get("oss_key") or "")
            and str(r.get("parse_status") or "registered") == "registered"]
    if not rows:
        return None
    from bll.store import customer_overview

    ids = [int(r["id"]) for r in rows]
    reached = customer_overview.file_orders(conn, ids)
    mine = owned_ids(conn, ids, username)
    for i in ids:
        if i in mine and not reached.get(i):
            return i
    return None


#: 登记时撞上本系统出的那一份（同内容同路径）那一句（结果，不指路）：不当散件、也不改它的单据类型
PRODUCT_SAID = "{name} 是本系统出的文件，不是客户资料，没有审"
#: 有限制的人登记时撞上别人名下那一份（同内容同路径）那一句
OTHERS_SAID = "{name} 库里已经有一份，在别人名下，没有审"


def register_paths(conn: sqlite3.Connection, paths, *, username: str = "", progress=None,
                   by_path: dict | None = None) -> tuple[list[int], list[str]]:
    """把几份本机文件登记成散件（见文件头第 1 条）→ (编号（照给的先后、去重）, 没登记上的那几句)。
    `by_path`：给了就照每一份路径记下它落到的编号（没登记上的不记）——调用方别拿两张表按位置对（去重、失败都会错位）。
    同内容同路径登记过的、自己登记过的同内容散件直接用（不再登记一份、不改单据类型、不多记一笔导入）；
    同内容同路径的是本系统出的那一份（导出、已制合同……）→ 不收（交给导入会把它改成别的单据类型）；有限制的人撞上别人名下那一份 → 不收；
    别的走 `importer.import_file(parse=False)`（只登记、上云，不解析）。"""
    from bll.auth import limits
    from bll.sources import importer
    from bll.store import customer_overview
    from bll.store.stores import file_sha256

    ids: list[int] = []
    said: list[str] = []
    for raw in paths or ():
        p = Path(str(raw))
        if not p.is_file():
            said.append(f"找不到文件：{p.name}")
            continue
        try:
            sha = file_sha256(p)
        except OSError:
            said.append(f"读不了这份文件：{p.name}")
            continue
        hit = conn.execute("SELECT id, order_id, doc_kind FROM files WHERE sha256 = ? AND src_path = ?"
                           " AND COALESCE(doc_kind, '') <> 'kb_original'", (sha, str(p))).fetchone()
        fid = None
        if hit is not None:
            if str(hit["doc_kind"] or "") in NOT_LOOSE_KINDS:
                said.append(PRODUCT_SAID.format(name=p.name))
                continue
            hid = int(hit["id"])
            if limits.restricted() and not customer_overview.file_orders(conn, [hid]).get(hid) \
                    and hid not in owned_ids(conn, [hid], username):
                said.append(OTHERS_SAID.format(name=p.name))
                continue
            fid = hid
        if fid is None:
            fid = reusable_file(conn, sha, username=username)
        if fid is None:
            res = importer.import_file(conn, p, parse=False, progress=progress)
            if not res.ok or res.file_id is None:
                said.append(res.message or f"{p.name} 没登记上")
                continue
            fid = int(res.file_id)
        if by_path is not None:
            by_path[str(raw)] = fid
        if fid not in ids:
            ids.append(fid)
    return ids, said


# ---------------------------------------------------------------- 放进云文件夹

def carry_capability(conn: sqlite3.Connection, audit_key_: str, order_id: int, file_ids, settings=None) -> bool:
    """这几份散件判过的工厂能不能做抄给新建的那一单（那一单自己还没有一份时才抄；不问模型）。抄了回 True。"""
    from bll.inbox import capability_ai

    if not audit_key_ or int(order_id or 0) <= 0:
        return False
    record = capability_ai.stored_at(conn, capability_ai.set_key(audit_key_))
    if not isinstance(record, dict) or capability_ai.stored_for(conn, order_id) is not None:
        return False
    if settings is None:
        from bll.inbox.config import inbox_settings

        settings = inbox_settings()
    got = dict(record, files=sorted({int(i) for i in file_ids or ()}))
    return bool(capability_ai.store_at(conn, capability_ai.order_key(order_id), got, settings))


#: 要新建一单、却一份都搬不进去（全在别的文件夹里）时那一句（结果，不指路；接在 `to_folder_not_created` 后面）
ALL_ELSEWHERE_SAID = "这几份文件都已经在别的订单文件夹里了"


def put_into_folder(conn: sqlite3.Connection, file_ids, *, username: str = "", order_id: int | None = None,
                    new_order: dict | None = None, settings=None):
    """这几份散件放进一个云文件夹（`order_id` = 追加进已有的那一单；`new_order` = 新建一单的那几格）→ `to_folder.Packed`。
    要新建却一份都搬不进去就不建（见文件头第 5 条）；新建且全数搬进去时把这几份判过的工厂能不能做抄给新单。"""
    from bll.formats import to_folder
    from bll.widgets import format_text as ft

    data = load(conn, file_ids, username=username, settings=settings)
    if not data.files:
        return to_folder.Packed(False, ft.TO_FOLDER_NOTHING)
    names = {int(f["id"]): evidence._name_of(f) for f in data.files}   # noqa: SLF001
    if new_order is not None and all(int(f["id"]) in data.elsewhere for f in data.files):
        return to_folder.Packed(False, ft.to_folder_not_created(ALL_ELSEWHERE_SAID),
                                elsewhere=[names[int(f["id"])] for f in data.files])
    box = [to_folder.BoxFile(path="", name=names[int(f["id"])], file_id=int(f["id"])) for f in data.files]
    packed = to_folder.put_into_folder(conn, box, order_id=order_id, new_order=new_order)
    oid = int((packed.order or {}).get("order_id") or (packed.order or {}).get("id") or 0) if packed.ok else 0
    if packed.ok and packed.created and oid > 0 and not packed.elsewhere and not packed.missing \
            and packed.attached == len(data.files):
        try:
            carry_capability(conn, data.audit_key, oid, [int(f["id"]) for f in data.files], settings)
        except Exception:  # noqa: BLE001 - 抄不过去只是那一单下一轮自己判一次
            _log.exception("散件审单抄工厂能力判断出错")
    return packed


# ---------------------------------------------------------------- 后台读一轮（电脑版、网页版；手机服务端不读文件）

#: 人放进来要审的文件不管多老都读（订单那一路只自动读近 `auto_read_days` 天登记的，免得一开资源页把历史文件全读一遍）
_ALL_DAYS = 36500


def _make_pass_class():
    """`board` 晚一点导入：手机服务端的快照只用上面那几样（零模型），不为它拉进读文件那一层。"""
    from bll.inbox import board

    class _LoosePass(board.Pass):
        """几份散件跑一轮：读还没读的文件、比客户标准与内控标准、判工厂能不能做——`board.Pass` 只换几处钩子，
        判法与读法一个字不抄。不标订单状态、不建客户档案（`_deliver`）；工厂能不能做按这几份的内容存（`cap-set-…`），
        读完了才判（还有没读完的这一轮不判）。
        `reread` = 人点了「让 AI 读一遍」：读失败过的也重读、工厂能不能做整份重判；`chunk` = 这一轮最多读几份（网页版一批一批读）。
        跑完 `left` = 还有几份没读、`progressed` = 这一轮读掉了几份（> 0 才值得接着排）、`data` / `result` = 最后那一份。"""

        def __init__(self, file_ids=(), *, username: str = "", reread: bool = False, chunk: int | None = None,
                     force_judge: bool | None = None) -> None:
            super().__init__([LOOSE_ORDER_ID], include_old=[LOOSE_ORDER_ID] if reread else ())
            self._file_ids = list(file_ids or ())
            self._username = str(username or "")
            self._reread = bool(reread)
            #: 工厂能不能做整份重判（「让 AI 读一遍」那一组分批读时，接着排的那几批照样带着它，读完最后一批才判）
            self._force_judge = bool(reread) if force_judge is None else bool(force_judge)
            self._chunk = int(chunk) if chunk else None
            self.data: LooseData | None = None
            self.result = None
            self.left = 0
            self.progressed = 0
            #: 这一轮被叫去让路了（订单那边有人点了一单）：没做完，调度要原样排回去
            self.yielded = False

        # ---- 换掉的钩子
        def _load(self, conn, oid, files, names):
            return self.data

        def _cap_store(self, conn, oid, record, settings):
            from bll.inbox import capability_ai

            key = capability_ai.set_key(self.data.audit_key) if self.data is not None and self.data.audit_key else ""
            return capability_ai.store_at(conn, key, record, settings)

        def _cap_force(self, oid):
            return self._force_judge

        def _deliver(self, conn, oid, data, res, settings):
            self.result = res
            self.emit_evaluated(oid, res)

        def _capability(self, conn, oid, data, res, settings, plant, rules, names, files, ai_ready, *, unsettled=()):
            if unsettled:
                return ""            # 还有没读完的：读完了再判（判早了，读完那份就不会再判了）
            return super()._capability(conn, oid, data, res, settings, plant, rules, names, files, ai_ready)

        # ---- 一轮
        def _work(self, conn) -> None:
            from bll.inbox import ai_read

            rnd = self._round(conn)
            ai = dict(rnd.settings.get("ai") or {})
            ai["auto_read_days"] = _ALL_DAYS          # 人放进来要审的：不管多老都读（「让 AI 读一遍」另外连读失败过的）
            if self._chunk:
                ai["max_files_per_pass"] = self._chunk
            settings = dict(rnd.settings, ai=ai)
            names = evidence.CustomerNames(conn)
            self.data = load(conn, self._file_ids, username=self._username, names=names, settings=settings)
            if not self.data.files:
                return
            # 先对上客户档案（同 `loose.evaluate`）：这一轮交出的每一份「缺 N 项」与网页版、手机零模型算的那一份一样
            first = evaluate(conn, self.data, settings=settings, plant=rnd.plant, rules=rnd.rules, names=names)
            del first
            try:
                before = len(ai_read.pending_files(conn, self.data, settings, include_old=self._reread)[0])
            except Exception:  # noqa: BLE001 - 数不出来就当都还没读
                _log.exception("散件审单数还没读的文件出错")
                before = len(self.data.files)
            files = {LOOSE_ORDER_ID: self.data.files}
            interrupted = self._one(conn, LOOSE_ORDER_ID, {LOOSE_ORDER_ID: ""}, files, settings, rnd.plant, rnd.ai_on,
                                    rnd.rules, rnd.ai_ready, names)
            self.yielded = bool((interrupted or self._yield) and not self._stop)
            try:
                self.left = len(ai_read.pending_files(conn, self.data, settings, include_old=False)[0])
            except Exception:  # noqa: BLE001
                _log.exception("散件审单数还没读的文件出错")
                self.left = 0
            self.progressed = max(0, before - self.left)

    return _LoosePass


def loose_pass(file_ids=(), *, username: str = "", reread: bool = False, chunk: int | None = None,
               force_judge: bool | None = None):
    """建一个散件那一轮（`board.Pass` 的子类实例）。电脑版的线程类另行多重继承它的类（`pass_class()`）。"""
    return pass_class()(file_ids, username=username, reread=reread, chunk=chunk, force_judge=force_judge)


_PASS_CLASS: list = []


def pass_class():
    """散件那一轮的类（建一次）：电脑版 `activity/audit_board.LooseWorker(QThread, pass_class())`、网页版的后台线程照用。"""
    if not _PASS_CLASS:
        _PASS_CLASS.append(_make_pass_class())
    return _PASS_CLASS[0]


__all__ = ["LOOSE_ORDER_ID", "NOT_LOOSE_KINDS", "DEFAULT_MAX_FILES", "DEFAULT_CHUNK_FILES", "DROP_TOO_MANY",
           "DROP_MISSING", "DROP_NOT_MATERIAL", "DROP_HIDDEN", "ALL_ELSEWHERE_SAID", "LooseData", "loose_order",
           "max_files", "chunk_files", "content_key", "audit_key", "owned_ids", "file_rows", "load", "evaluate",
           "audit", "file_states", "new_order_fields", "reusable_file", "register_paths", "carry_capability",
           "put_into_folder", "loose_pass", "pass_class", "enrich", "PRODUCT_SAID", "OTHERS_SAID"]
