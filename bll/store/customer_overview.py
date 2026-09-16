"""客户工作台的聚合读取：按全局检索条件把订单、文件、沟通记录一次取齐。

定位（2026-09-04；2026-09-05 改全局检索）
------------------------------------------
对应「运营统一工作台」需求里的 `GET /api/customer/overview`：运营人员不登任何
控制台，客户相关的东西在**同一个页面**看完、点完。ERPF 现在的主数据层是同一份 SQL
（sqlite / MySQL 由 bll/store/dbapi 适配），这一层只是纯函数；日后服务端照原样调它，
只把 `files[].src_path/archive_path` 换成带时效的签名链接——页面结构不用改。

口径
----
- **客户按名字关联**：orders / task_sheets / files / chat_messages 都存客户名文本
  （同 CONVENTIONS），customers 档案只是附加信息。精确命中用 `resolve_customer`
  （标准名 / 简称 / 别名 / 单据里出现过的名字，**只认相等**）；没命中按包含匹配。
- **三个页签共用一份条件**（bll/store/order_filter.LedgerFilter，用户第 1 条）：
  - 台账：任务单表按全部条件筛，日期 = 制单日期；
  - 文件：客户条件走四路并集（文件自带客户标签 / 订单挂的 / 任务单来源文件 / 客户资料源），
    单号条件走五路并集（文件挂单号 / 它解析出的任务单、料单、合同挂单号），
    任务单号 / 项目 / 业务员 / 等级经 task_sheets 反查，**日期 = 文件登记时间**；
  - 沟通记录：客户 / 单号直接筛，任务单条件经 task_sheets 反查到 order_id，**日期 = 发送时间**。
  **导出产物不算文件**（doc_kind 为 export / ledger 的是交付页与台账的事）。
- 预览分类按后缀名查 config/app.yaml 的 `workbench.preview`（铁律 4）。
- 沟通记录取最近 N 条（`workbench.chat_limit`，缺省 50），按时间倒序返回；页面自己倒过来画。
- `order` = 单号框**精确**等于某 contract_no 的那一单；没有就是 None，**不编**（铁律 3）。
- 旧签名 `build_overview(conn, customer_name, order_id=...)` 保留为兼容入口（内部转成条件对象）。
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from bll import clock
from bll.config import load_app_config
from bll.store import chat_records
from bll.store.order_filter import LedgerFilter

DEFAULT_CHAT_LIMIT = 50
DEFAULT_FILE_LIMIT = 500

_DEFAULT_PREVIEW: dict[str, tuple[str, ...]] = {
    "pdf": ("pdf",),
    "image": ("png", "jpg", "jpeg", "bmp", "gif", "webp"),
    "cad": ("dwg", "dxf"),
    "excel": ("xls", "xlsx"),
    "docx": ("docx",),
}

#: 不算「客户资料」的 doc_kind：交付物与台账导出
#: 这些是**我们自己导出来的**产物，不是客户给的资料——客户台账不列它们。
#: 新增一种导出时记得加进来（2026-09-15 补 drawing_sheets 时踩到：不加的话
#: 自己导的图纸文字清单会出现在「客户资料」里，看着像客户传来的件）。
_NOT_CUSTOMER_DOC_KINDS = ("export", "ledger", "drawing_sheets", "converted")

DOC_KIND_ZH = {
    "contract": "合同", "material_list": "料单", "task_sheet": "任务单",
    # 底单（2026-09-11 用户第 4 条）：厂里留存的那一联原始单据——分单是按它拆的
    # （见 bll/check/rules.py「同底单号所有分单」），既不是客户料单也不是生产任务单，
    # 此前只能标「未分类」。关键词表在 config/sources.yaml 的 doc_kinds（铁律 4）。
    "base_sheet": "底单",
    "drawing": "图纸", "quote": "报价", "export": "导出产物", "ledger": "台账导出",
    # 图纸文字清单（2026-09-15）：单列一种码而不是混进 export——交付阶段的完成判定
    # 数的就是 export，导一份清单就会把交付判成 done。
    "drawing_sheets": "图纸文字清单",
    # 格式页「提取文字 / 整理成 Excel」的产物（2026-09-16）：同上，单列一种码不混进 export
    "converted": "转格式产物",
    "customer_list": "客户资料表",
    # 下面两个不是 ERPF 写的：插件 erp-assistant 直接往共库 erpf_files 里写的 doc_kind
    # （2026-09-11 实查共库，12 行；全仓搜 customer_source 零命中）。没有这两行的话
    # 「单据类型」那一列原样显示英文码 customer_source / other，违反铁律 6。
    # 只做**显示**翻译，不替它改判语义——这批件具体是底单还是料单，由人在「改单据类型」里定。
    "customer_source": "客户来件", "other": "其他",
    "unknown": "未分类", "": "未分类",
}
PREVIEW_ZH = {
    "pdf": "应用内预览", "image": "应用内预览", "cad": "用 CAD 打开",
    "excel": "Excel 编辑页", "docx": "文字预览", "other": "系统程序打开",
}


# ---------------------------------------------------------------- 配置

def _workbench_cfg() -> dict:
    try:
        cfg = load_app_config().get("workbench")
    except Exception:  # noqa: BLE001 - 配置坏了用缺省，不让页面瘫掉
        cfg = None
    return cfg if isinstance(cfg, dict) else {}


def _int_cfg(key: str, default: int) -> int:
    value = _workbench_cfg().get(key)
    try:
        return max(1, int(value)) if value is not None else default
    except (TypeError, ValueError):
        return default


def chat_limit() -> int:
    return _int_cfg("chat_limit", DEFAULT_CHAT_LIMIT)


def file_limit() -> int:
    return _int_cfg("file_limit", DEFAULT_FILE_LIMIT)


def preview_table() -> dict[str, tuple[str, ...]]:
    """预览分类 → 扩展名集合（小写、不带点）。配置缺失回落缺省。"""
    raw = _workbench_cfg().get("preview")
    if not isinstance(raw, dict) or not raw:
        return dict(_DEFAULT_PREVIEW)
    out: dict[str, tuple[str, ...]] = {}
    for kind, exts in raw.items():
        if isinstance(exts, (list, tuple)):
            cleaned = tuple(str(e).strip().lower().lstrip(".") for e in exts
                            if str(e).strip())
            if cleaned:
                out[str(kind)] = cleaned
    return out or dict(_DEFAULT_PREVIEW)


def preview_kind(name: str) -> str:
    """pdf / image / cad / excel / docx / other。"""
    suffix = Path(str(name or "")).suffix.lower().lstrip(".")
    if not suffix:
        return "other"
    for kind, exts in preview_table().items():
        if suffix in exts:
            return kind
    return "other"


def size_text(size) -> str:
    """字节数 → 「1.2 MB」；缺值显示「未提供」（铁律 3）。"""
    if size is None:
        return "未提供"
    try:
        n = int(size)
    except (TypeError, ValueError):
        return "未提供"
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.0f} KB"
    return f"{n / (1024 * 1024):.1f} MB"


# ---------------------------------------------------------------- 客户名

def _customer_variants(conn: sqlite3.Connection) -> list[tuple[str, set[str]]]:
    """customers 档案：[(标准名, {标准名, 简称, 别名…})]。"""
    out: list[tuple[str, set[str]]] = []
    for row in conn.execute("SELECT name, short_name, aliases_json FROM customers"):
        try:
            aliases = json.loads(row["aliases_json"] or "[]")
        except (TypeError, ValueError):
            aliases = []
        variants = {str(row["name"] or ""), str(row["short_name"] or ""),
                    *(str(a) for a in (aliases if isinstance(aliases, list) else []))}
        variants.discard("")
        out.append((str(row["name"] or ""), variants))
    return out


def match_names(conn: sqlite3.Connection, name: str) -> list[str]:
    """一个客户的所有写法：标准名 + 简称 + 别名。传空返回空表（= 全部）。

    **只认精确相等**（标准名 / 简称 / 别名之一等于 name），刻意不用
    bll/sources/store.find_customer 的「包含匹配」回落——那条回落是给料单里的简写
    折到标准客户用的；用在这里，「玻璃公司A」会把「玻璃公司AB」的档案与订单并进来。
    """
    name = (name or "").strip()
    if not name:
        return []
    names = {name}
    for _std, variants in _customer_variants(conn):
        if name in variants:
            names |= variants
            break
    others = sorted(n for n in names if n and n.strip() and n != name)
    return [name, *others]          # 用户填的那个名字排第一（筛选描述用它）


def resolve_customer(conn: sqlite3.Connection, text: str) -> list[str]:
    """检索栏客户文本的**精确命中**判定：命中返回名单（含别名），没命中返回空表。

    命中 = 等于某档案的标准名 / 简称 / 别名，或等于订单 / 任务单 / 文件 / 沟通记录里
    出现过的客户名（没建档的客户也能精确选中）。
    """
    text = (text or "").strip()
    if not text:
        return []
    names = match_names(conn, text)
    if len(names) > 1:
        return names
    for table in ("customers", "orders", "task_sheets", "files", "chat_messages"):
        column = "name" if table == "customers" else "customer"
        if conn.execute(f"SELECT 1 FROM {table} WHERE {column} = ? LIMIT 1", (text,)).fetchone():
            return names
    return []


def customer_choices(conn: sqlite3.Connection) -> list[str]:
    """客户名册：档案 + 订单 + 任务单 + 文件 + 沟通记录里出现过的客户名并集（补全器用）。"""
    rows = conn.execute(
        "SELECT name AS n FROM customers WHERE TRIM(name) <> ''"
        " UNION SELECT DISTINCT customer FROM orders WHERE TRIM(customer) <> ''"
        " UNION SELECT DISTINCT customer FROM task_sheets WHERE TRIM(customer) <> ''"
        " UNION SELECT DISTINCT customer FROM files WHERE TRIM(customer) <> ''"
        " UNION SELECT DISTINCT customer FROM chat_messages WHERE TRIM(customer) <> ''"
        " ORDER BY 1")
    return [str(r[0]) for r in rows]


def customer_name_index(conn: sqlite3.Connection) -> dict[str, str]:
    """每种写法 → 标准名。档案里的简称 / 别名折到标准名**优先**（任务单里也常写别名，
    不能让它把别名映射成自己）；名册里其余的名字指向自己。"""
    index: dict[str, str] = {}
    for std, variants in _customer_variants(conn):
        for v in variants:
            index.setdefault(v, std)
    for name in customer_choices(conn):
        index.setdefault(name, name)
    return index


def _in_clause(column: str, names) -> tuple[str, list]:
    names = list(names or [])
    if not names:
        return "", []
    return f"{column} IN ({','.join('?' * len(names))})", names


# ---------------------------------------------------------------- 各段

def _customer_card(conn: sqlite3.Connection, name: str, names) -> dict:
    if not name:
        return {"id": None, "name": "全部客户", "short_name": "", "aliases": [],
                "note": "", "found": False, "all": True}
    clause, params = _in_clause("name", names)
    row = conn.execute(
        f"SELECT id, name, short_name, aliases_json, note, crm_customer_id FROM customers"
        f" WHERE {clause} ORDER BY id LIMIT 1", params).fetchone() if clause else None
    if row is None:
        return {"id": None, "name": name, "short_name": "", "aliases": [],
                "note": "", "found": False, "all": False}
    try:
        aliases = json.loads(row["aliases_json"] or "[]")
    except (TypeError, ValueError):
        aliases = []
    return {"id": int(row["id"]), "name": row["name"], "short_name": row["short_name"] or "",
            "aliases": [str(a) for a in aliases] if isinstance(aliases, list) else [],
            "note": row["note"] or "", "found": True, "all": False,
            "crm_customer_id": row["crm_customer_id"]}


def _customer_conds(f: LedgerFilter, table: str) -> tuple[list[str], list]:
    """客户维度在某张表上的条件（精确名单优先，其次包含匹配）。"""
    conds: list[str] = []
    params: list = []
    if f.customer_names:
        clause, p = _in_clause("customer", f.customer_names)
        conds.append(clause)
        params += p
    elif f.customer:
        conds.append("customer LIKE ?")
        params.append(f"%{f.customer}%")
    return conds, params


def order_summary(conn: sqlite3.Connection, order_id: int) -> dict:
    """订单概况页签（2026-09-07 用户第 6 条）：一单名下各类单据的数量。缺值为 0，不编。"""
    oid = int(order_id)
    out: dict = {}
    for key, sql in (
        ("task_sheets", "SELECT COUNT(*) AS n FROM task_sheets WHERE order_id = ?"),
        ("material_lists", "SELECT COUNT(*) AS n FROM material_lists WHERE order_id = ?"),
        ("contracts", "SELECT COUNT(*) AS n FROM contracts WHERE order_id = ?"),
        ("files", "SELECT COUNT(*) AS n FROM files WHERE order_id = ? AND doc_kind <> 'export'"),
        ("quotes", "SELECT COUNT(*) AS n FROM quotes WHERE order_id = ?"),
        ("exports", "SELECT COUNT(*) AS n FROM files WHERE order_id = ? AND doc_kind = 'export'"),
    ):
        out[key] = int(conn.execute(sql, (oid,)).fetchone()["n"] or 0)
    return out


def list_orders(conn: sqlite3.Connection, f: LedgerFilter) -> list[dict]:
    """按检索条件列订单——订单页签主表用（2026-09-07「订单为主、任务单为详情」）。

    与 build_overview 里的 orders 是同一条 SQL。单独暴露是为了让接单页在「单号框已精确锁定
    当前单」时，用去掉单号条件的过滤再取一次：否则一点某行，列表就缩成那一单，用户看不到全部订单。
    """
    return _orders(conn, f)


#: 订单的「有效日期」：下单日期；ERP 镜像来的 340 单下单日期是空的，按进入本系统的时间兜底
#: （2026-09-07 用户第 7 条拍板）。SUBSTR / COALESCE / NULLIF 在 SQLite 与 MySQL 里写法一致。
_ORDER_DATE_EXPR = "COALESCE(NULLIF(order_date, ''), SUBSTR(created_at, 1, 10))"


def _orders(conn: sqlite3.Connection, f: LedgerFilter) -> list[dict]:
    conds, params = _customer_conds(f, "orders")
    if f.order_ids is not None:
        if f.order_ids:
            conds.append(f"id IN ({','.join('?' * len(f.order_ids))})")
            params += list(f.order_ids)
        else:
            conds.append("0 = 1")
    # 日期范围也筛订单（此前只筛任务单；resolve_filters 已把格式校验过）
    for value, op in ((f.date_from, ">="), (f.date_to, "<=")):
        v = str(value or "").strip()
        if v:
            conds.append(f"{_ORDER_DATE_EXPR} {op} ?")
            params.append(v)
    where = f" WHERE {' AND '.join(conds)}" if conds else ""
    rows = conn.execute(
        "SELECT id, contract_no, doc_no, customer, project_name, status, order_date,"
        f" delivery_date, created_at, updated_at, external_order_no, source FROM orders{where}"
        " ORDER BY updated_at DESC, id DESC", params)
    return [dict(r) for r in rows]


def _files(conn: sqlite3.Connection, f: LedgerFilter, orders: list[dict],
           limit: int) -> list[dict]:
    not_kinds = ",".join("?" * len(_NOT_CUSTOMER_DOC_KINDS))
    conds = [f"doc_kind NOT IN ({not_kinds})"]
    params: list = list(_NOT_CUSTOMER_DOC_KINDS)

    if f.order_ids is not None:
        if f.order_ids:
            holes = ",".join("?" * len(f.order_ids))
            # 单号维度：文件自己挂在单号下，或它解析出的任务单 / 料单 / 合同挂在单号下
            conds.append(
                f"(order_id IN ({holes})"
                f" OR id IN (SELECT file_id FROM task_sheets WHERE order_id IN ({holes}) AND file_id IS NOT NULL)"
                f" OR id IN (SELECT file_id FROM material_lists WHERE order_id IN ({holes}) AND file_id IS NOT NULL)"
                f" OR id IN (SELECT file_id FROM contracts WHERE order_id IN ({holes}) AND file_id IS NOT NULL)"
                f" OR id IN (SELECT scan_file_id FROM contracts WHERE order_id IN ({holes})"
                f"           AND scan_file_id IS NOT NULL))")
            params += list(f.order_ids) * 5
        else:
            conds.append("0 = 1")

    if f.customer_names:
        names = list(f.customer_names)
        holes = ",".join("?" * len(names))
        conds.append(
            f"(customer IN ({holes})"
            f" OR order_id IN (SELECT id FROM orders WHERE customer IN ({holes}))"
            f" OR id IN (SELECT file_id FROM task_sheets"
            f"           WHERE file_id IS NOT NULL AND customer IN ({holes}))"
            f" OR source_id IN (SELECT s.id FROM data_sources s"
            f"                  JOIN customers c ON c.id = s.customer_id"
            f"                  WHERE c.name IN ({holes})))")
        params += names * 4
    elif f.customer:
        like = f"%{f.customer}%"
        conds.append(
            "(customer LIKE ?"
            " OR order_id IN (SELECT id FROM orders WHERE customer LIKE ?)"
            " OR id IN (SELECT file_id FROM task_sheets WHERE file_id IS NOT NULL AND customer LIKE ?))")
        params += [like, like, like]

    if f.has_sheet_conds():
        sheet_where, sheet_params = f.sheet_only_where()
        conds.append(
            f"(id IN (SELECT file_id FROM task_sheets {sheet_where} AND file_id IS NOT NULL)"
            + (" OR order_id IN (SELECT id FROM orders WHERE project_name LIKE ?)" if f.project_name else "")
            + ")")
        params += sheet_params
        if f.project_name:
            params.append(f"%{f.project_name}%")

    # 文件的时间 = 登记时间（created_at 形如 2026-09-04 21:18:02）
    if f.date_from:
        conds.append("created_at >= ?")
        params.append(f.date_from)
    if f.date_to:
        conds.append("created_at <= ?")
        params.append(f.date_to + " 23:59:59")

    sql = f"SELECT * FROM files WHERE {' AND '.join(conds)} ORDER BY id DESC LIMIT ?"
    params.append(max(1, int(limit)))

    order_label = {
        int(o["id"]): " · ".join(x for x in (o.get("contract_no"), o.get("project_name")) if x)
        for o in orders}
    out: list[dict] = []
    for r in conn.execute(sql, params):
        row = dict(r)
        src, archive = str(row.get("src_path") or ""), str(row.get("archive_path") or "")
        file_name = Path(src or archive).name if (src or archive) else "未提供"
        kind = preview_kind(file_name)
        oid = row.get("order_id")
        label = order_label.get(int(oid)) if oid is not None else ""
        if oid is not None and not label:
            hit = conn.execute("SELECT contract_no FROM orders WHERE id = ?", (int(oid),)).fetchone()
            label = str(hit["contract_no"]) if hit and hit["contract_no"] else ""
        out.append({
            "id": int(row["id"]),
            "file_name": file_name,
            "doc_kind": str(row.get("doc_kind") or ""),
            "doc_kind_zh": DOC_KIND_ZH.get(str(row.get("doc_kind") or ""), str(row.get("doc_kind") or "")),
            "kind": str(row.get("kind") or ""),
            "preview_kind": kind,
            "preview_zh": PREVIEW_ZH.get(kind, PREVIEW_ZH["other"]),
            "size_bytes": row.get("size_bytes"),
            "size_text": size_text(row.get("size_bytes")),
            "created_at": str(row.get("created_at") or ""),
            "src_path": src,
            "archive_path": archive,
            "sha256": str(row.get("sha256") or ""),
            "oss_key": str(row.get("oss_key") or ""),   # 让文件页签/预览知道哪份在云上（2026-09-06）
            "order_id": oid,
            "order_label": label or "",
            "customer": str(row.get("customer") or ""),
        })
    return out


def _sheet_stats(conn: sqlite3.Connection, f: LedgerFilter) -> tuple[int, str]:
    from bll.store.order_filter import build_task_sheet_where

    where, params = build_task_sheet_where(**f.sheet_kwargs())
    row = conn.execute(
        f"SELECT COUNT(*) AS n, MAX(order_date) AS last_at FROM task_sheets {where}",
        params).fetchone()
    return int(row["n"] or 0), str(row["last_at"] or "")


# ---------------------------------------------------------------- 入口

def build_overview(conn: sqlite3.Connection, customer_name: str = "", *,
                   order_id: int | None = None, filters: LedgerFilter | None = None,
                   chat_limit_override: int | None = None) -> dict:
    """按全局检索条件取总览。结构见文件头；所有缺值都是空串 / None，界面自己写「未提供」。

    兼容入口：不传 `filters` 时按 `customer_name`（精确名单）+ `order_id`（单号不属于该客户
    时按没选处理，不编）转成条件对象。
    """
    if filters is None:
        name = (customer_name or "").strip()
        names = tuple(match_names(conn, name)) if name else ()
        order_ids = None
        order_no = ""
        if order_id is not None:
            row = conn.execute("SELECT contract_no, customer FROM orders WHERE id = ?",
                               (int(order_id),)).fetchone()
            belongs = row is not None and (not names or str(row["customer"] or "") in names)
            if belongs:
                order_ids = (int(order_id),)
                order_no = str(row["contract_no"] or "")
        filters = LedgerFilter(customer_names=names, order_ids=order_ids, order_no=order_no)
    f = filters
    limit = chat_limit_override or chat_limit()

    head_name = f.customer_names[0] if f.customer_names else f.customer
    customer = _customer_card(conn, head_name, f.customer_names)
    orders = _orders(conn, f)
    order = None
    if f.order_no:
        # 「当前单」精确命中：单号，或单据号（S 打头，小写 s 也认；2026-09-07 单据号与单号一一对应）
        from bll.store.order_ops import normalize_doc_no

        wanted_doc = normalize_doc_no(f.order_no)
        order = next((o for o in orders
                      if str(o.get("contract_no") or "") == f.order_no
                      or (str(o.get("doc_no") or "") and str(o.get("doc_no") or "") == wanted_doc)), None)
    files = _files(conn, f, orders, file_limit())
    messages = chat_records.list_messages(conn, [], limit=limit, filters=f)
    message_total = chat_records.count_messages(conn, [], filters=f)
    sheet_count, last_order_date = _sheet_stats(conn, f)

    return {
        "customer": customer,
        "order": order,
        "filters": f,
        "match_names": list(f.customer_names),
        "stats": {
            "order_count": len(orders),
            "sheet_count": sheet_count,
            "file_count": len(files),
            "message_count": message_total,
            "last_order_date": last_order_date,
        },
        "orders": orders,
        "files": files,
        "chat": {"messages": messages, "limit": limit, "total": message_total,
                 "order": "desc"},
        "generated_at": clock.now_str(),
    }
