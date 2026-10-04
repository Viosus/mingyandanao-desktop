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
- **所属订单那一格按五路并集写**（2026-09-24 资源页）：文件自己没挂单号、只经它解析出来的
  任务单 / 料单 / 合同进了某一单的，「所属订单」写那一单，不写「未归属」——同一份文件在
  那一单的文件夹里列着、那一格却说它哪一单都不属于，是自己打自己的脸。按单号收窄时只写
  收窄的那几单（它就是经这几单被列出来的）；没收窄时写所有够得着它的单。五路一路都够不着
  的才空着（界面写「未归属」）。「在这一单里」与「写哪一单」共用 `_FILE_REFS` 一份清单。
- **单据类型码一律翻成中文**（`doc_kind_zh`）：插件写进来的、我们没见过的码写「未知类型」，
  **不把英文码原样交出去**——表格、卡片、复制出来的字都从这一格取，翻不出时三处说同一句人话
  （CLAUDE.md 2026-09-11「翻不出就说人话、别显示原码」）。不改表结构（`erpf_app` 没有 ALTER）。
- 预览分类按后缀名查 config/app.yaml 的 `workbench.preview`（铁律 4）。
- 沟通记录取最近 N 条（`workbench.chat_limit`，缺省 50），按时间倒序返回；页面自己倒过来画。
- `order` = 单号框**精确**等于某 contract_no 的那一单；没有就是 None，**不编**（铁律 3）。
- 旧签名 `build_overview(conn, customer_name, order_id=...)` 保留为兼容入口（内部转成条件对象）。
- **少往返共库（2026-10-04 卡顿与瘦身）**：资源页每次刷新都在界面线程上调这里，共库一次往返
  40～60 毫秒。文件只取用得着的那几列（`_FILE_COLS`，不再拉 parsed_json）；订单概况六个数一句取齐；
  沟通记录可以不取（`include_chat=False`；资源页那张沟通记录表 2026-10-04 随 D2 删了，资源页恒不取）；
  同一份条件的订单行可以由调用方交进来；
  客户名册可以把这一趟已经取过的 `customer_choices` 交给 `customer_name_index`。缺省全是老行为。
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
#: 单据类型码不在 DOC_KIND_ZH 里时的说法（2026-09-24）。与 AI 工具 order_files / recent_files
#: 对同一份文件的说法一字不差（bll/ai/tools.py、file_tools.py 写的就是「未知类型」）：人在资源页
#: 看到的与问 AI 听到的是同一句话。**不用「其他」**——那是已知码 `other` 的译名，插件明确标成
#: 「其他」的件与我们根本认不出的码会被说成一回事。
UNKNOWN_DOC_KIND_ZH = "未知类型"


def doc_kind_zh(code) -> str:
    """单据类型码 → 中文。空码是「未分类」；翻不出（插件新写进来的码）是「未知类型」，
    **绝不返回英文码本身**（2026-09-24 以前是 `DOC_KIND_ZH.get(code, code)`：卡片那边另写了一道
    判断改成「其他」，表格与复制出来的字却原样是英文码——同一份文件三处说两样话）。"""
    key = str(code or "").strip()
    zh = DOC_KIND_ZH.get(key)
    return zh if zh else UNKNOWN_DOC_KIND_ZH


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


def preview_kind(name: str, table: dict[str, tuple[str, ...]] | None = None) -> str:
    """pdf / image / cad / excel / docx / other。

    `table` 是调用方已经读好的 `preview_table()`（2026-10-04 卡顿与瘦身）：`_files` 一次列几百份，
    原先逐行各读一遍 app.yaml；现在每次列文件读一遍、逐行共用，配置仍是「每次使用现读」（铁律 4）。"""
    suffix = Path(str(name or "")).suffix.lower().lstrip(".")
    if not suffix:
        return "other"
    for kind, exts in (table if table is not None else preview_table()).items():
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


def customer_name_index(conn: sqlite3.Connection, choices: list[str] | None = None) -> dict[str, str]:
    """每种写法 → 标准名。档案里的简称 / 别名折到标准名**优先**（任务单里也常写别名，
    不能让它把别名映射成自己）；名册里其余的名字指向自己。

    `choices` 是调用方这一趟已经取过的 `customer_choices(conn)`（2026-10-04 卡顿与瘦身：资源页
    每次刷新原先把那条五表 UNION 跑两遍）；不给就自己取一遍，老调用方不变。"""
    index: dict[str, str] = {}
    for std, variants in _customer_variants(conn):
        for v in variants:
            index.setdefault(v, std)
    for name in (customer_choices(conn) if choices is None else choices):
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
    # 六个数一句 SQL 取齐（2026-10-04 卡顿与瘦身：原先六条各一次往返共库，每进一次文件夹就是六次）。
    # 每个子查询与原先那六条逐字同一个 WHERE（files 那两格的 `doc_kind <> 'export'` 对 NULL 的口径不变）；
    # 标量子查询在 SQLite 与 MySQL 上写法一致。
    parts = ", ".join(f"({sql}) AS {key}" for key, sql in _SUMMARY_COUNTS)
    row = conn.execute(f"SELECT {parts}", (oid,) * len(_SUMMARY_COUNTS)).fetchone()
    return {key: int(row[key] or 0) for key, _sql in _SUMMARY_COUNTS}


#: 订单概况那六个数：(键, 数它的那条子查询)。顺序即返回 dict 的顺序。
_SUMMARY_COUNTS: tuple[tuple[str, str], ...] = (
    ("task_sheets", "SELECT COUNT(*) FROM task_sheets WHERE order_id = ?"),
    ("material_lists", "SELECT COUNT(*) FROM material_lists WHERE order_id = ?"),
    ("contracts", "SELECT COUNT(*) FROM contracts WHERE order_id = ?"),
    ("files", "SELECT COUNT(*) FROM files WHERE order_id = ? AND doc_kind <> 'export'"),
    ("quotes", "SELECT COUNT(*) FROM quotes WHERE order_id = ?"),
    ("exports", "SELECT COUNT(*) FROM files WHERE order_id = ? AND doc_kind = 'export'"),
)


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


#: 一份文件除了自己的 files.order_id，还会经「由它解析出来的单据」挂到某一单上——这四处
#: 引用加上 files.order_id，就是「这份文件归哪一单」的五路并集。
#: 按单号列文件用它取「在这一单里」，「所属订单」那一格用它查「经哪一单被列出来」（2026-09-24）。
#: 两处**共用这一份清单**：本仓反复吃过「两处各写一份判据，修了一处另一处还错着」的亏——
#: 列的时候经任务单进了这一单、写的时候却说它哪一单都不属于，就是这么来的。
#: 将来多一种单据引用文件，只加这里一行。
_FILE_REFS: tuple[tuple[str, str], ...] = (
    ("task_sheets", "file_id"),
    ("material_lists", "file_id"),
    ("contracts", "file_id"),
    ("contracts", "scan_file_id"),
)


def _files_where(f: LedgerFilter) -> tuple[list[str], list]:
    """文件列表的 WHERE（条件 + 参数）。"""
    not_kinds = ",".join("?" * len(_NOT_CUSTOMER_DOC_KINDS))
    conds = [f"doc_kind NOT IN ({not_kinds})"]
    params: list = list(_NOT_CUSTOMER_DOC_KINDS)

    if f.order_ids is not None:
        if f.order_ids:
            holes = ",".join("?" * len(f.order_ids))
            # 单号维度：文件自己挂在单号下，或它解析出的任务单 / 料单 / 合同挂在单号下
            parts = [f"order_id IN ({holes})"] + [
                f"id IN (SELECT {col} FROM {table} WHERE order_id IN ({holes}) AND {col} IS NOT NULL)"
                for table, col in _FILE_REFS]
            conds.append("(" + " OR ".join(parts) + ")")
            params += list(f.order_ids) * (1 + len(_FILE_REFS))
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
    return conds, params


def _order_label_text(contract_no, project_name) -> str:
    """文件所属那一单的显示名：「合同号 · 项目名」，缺哪样就不写哪样；两样都缺写「合同号：未提供」
    ——那一单是在的，空着的话界面会写成「未归属」，说它哪一单都不属于（2026-09-24）。"""
    text = " · ".join(str(x) for x in (contract_no, project_name) if x)
    return text or "合同号：未提供"


#: 补查所属订单名时一次最多带几个 id（老 SQLite 一句 SQL 最多 999 个参数，Win7 那套 Python 3.8
#: 带的正是老版本；file_limit 可以在配置里调大）
_LABEL_CHUNK = 500
#: 查「经哪一单够得着」时一次最多带几个文件 id：一句 SQL 里四路各带一遍，四倍之后仍在 999 以内
_REACH_CHUNK = 240


def _reaching_orders(conn: sqlite3.Connection, file_ids, scope) -> dict[int, list[int]]:
    """自己没挂单号的那几份文件，经 `_FILE_REFS` 四路各被哪几单够着：`{文件 id: [订单 id…]}`。

    `scope` 不是 None 时只认这几单：按单号收窄时文件就是经这几单被列出来的，写成别的单
    会让人以为串了单。一个分块一句 SQL（四路 UNION ALL），**不逐行查**——资源页不按单号列文件时
    一次几百份，逐行查就是几百次往返共库（2026-09-24）。
    """
    found: dict[int, set] = {}
    ids = sorted({int(i) for i in file_ids})
    for start in range(0, len(ids), _REACH_CHUNK):
        chunk = ids[start:start + _REACH_CHUNK]
        holes = ",".join("?" * len(chunk))
        sql = " UNION ALL ".join(
            f"SELECT {col} AS fid, order_id AS oid FROM {table}"
            f" WHERE order_id IS NOT NULL AND {col} IN ({holes})"
            for table, col in _FILE_REFS)
        for hit in conn.execute(sql, chunk * len(_FILE_REFS)):
            oid = int(hit["oid"])
            if scope is None or oid in scope:
                found.setdefault(int(hit["fid"]), set()).add(oid)
    return {fid: sorted(oids) for fid, oids in found.items()}


#: 按订单取文件时一次最多带几单：一句 SQL 里五路各带一遍（外加排除的那几种单据类型），
#: 五倍之后仍在老 SQLite 的 999 个参数以内
_MARK_CHUNK = 190

_MARK_COLS = "f.id AS id, f.sha256 AS sha256, f.created_at AS created_at, f.doc_kind AS doc_kind," \
             " f.kind AS kind, f.src_path AS src_path, f.oss_key AS oss_key"


def order_file_marks(conn: sqlite3.Connection, order_ids) -> dict[int, list[dict]]:
    """每一单**五路并集**下的文件（不含导出 / 台账这类不是客户资料的）：
    `{订单 id: [{"id", "sha256", "created_at", "doc_kind", "kind", "src_path", "oss_key"}…]}`，
    每单内按文件 id 升序、不重复。

    AI 收件箱（2026-09-28）算「这一单的文件变没变」的指纹、取证时列文件都走它——判据与资源页
    进文件夹列的是**同一份** `_FILE_REFS`，不另写一份。一个分块一句 SQL（五路 UNION ALL），
    不逐单查：资源页一次列几十单，逐单查就是几十次往返共库。
    """
    ids = sorted({int(i) for i in order_ids or []})
    found: dict[int, dict[int, dict]] = {oid: {} for oid in ids}
    not_kinds = list(_NOT_CUSTOMER_DOC_KINDS)
    not_holes = ",".join("?" * len(not_kinds))
    for start in range(0, len(ids), _MARK_CHUNK):
        chunk = ids[start:start + _MARK_CHUNK]
        holes = ",".join("?" * len(chunk))
        parts = [f"SELECT f.order_id AS oid, {_MARK_COLS} FROM files f"
                 f" WHERE f.order_id IN ({holes}) AND f.doc_kind NOT IN ({not_holes})"]
        params: list = chunk + not_kinds
        for table, col in _FILE_REFS:
            parts.append(f"SELECT t.order_id AS oid, {_MARK_COLS} FROM {table} t"
                         f" JOIN files f ON f.id = t.{col}"
                         f" WHERE t.order_id IN ({holes}) AND f.doc_kind NOT IN ({not_holes})")
            params += chunk + not_kinds
        for row in conn.execute(" UNION ALL ".join(parts), params):
            r = dict(row)
            oid = int(r.pop("oid"))
            if oid in found:
                found[oid].setdefault(int(r["id"]), r)
    return {oid: [rows[k] for k in sorted(rows)] for oid, rows in found.items()}


#: `_files` 真正读的那几列（2026-10-04 卡顿与瘦身）：原先 `SELECT *`，连 parsed_json（读出来的整份
#: 快照）一起从共库拉回来再扔掉，每次刷新多传几百 KB。**加一格输出就要在这里加一列**——
#: tests/test_folder_entry_budget.py 拿 `SELECT *` 的结果逐格比着。
_FILE_COLS = ("id, order_id, sha256, src_path, archive_path, kind, doc_kind, size_bytes, mtime,"
              " customer, oss_key, created_at")


def _files(conn: sqlite3.Connection, f: LedgerFilter, orders: list[dict],
           limit: int) -> list[dict]:
    conds, params = _files_where(f)
    sql = (f"SELECT {_FILE_COLS} FROM files WHERE {' AND '.join(conds)}"
           " ORDER BY id DESC LIMIT ?")
    params.append(max(1, int(limit)))
    table = preview_table()

    order_label = {
        int(o["id"]): _order_label_text(o.get("contract_no"), o.get("project_name"))
        for o in orders}
    rows = [dict(r) for r in conn.execute(sql, params)]
    # 自己没挂单号的文件：经五路并集的另外四路够得着哪一单（见文件头「所属订单那一格」）。
    # 按单号收窄时只认收窄的那几单；列表为空的真没有任何一单够得着它，才写「未归属」。
    scope = set(int(i) for i in f.order_ids) if f.order_ids else None
    reached = _reaching_orders(
        conn, [int(r["id"]) for r in rows if r.get("order_id") is None], scope)
    # 所属订单不在 orders 里的（没按单号收窄时 orders 本来就不全），一次补查齐。
    # 2026-09-24 以前是逐行各查一次、且只取合同号：资源页不按单号列文件时就是几百次
    # 往返共库，而同一份文件在两条路上显示成「JX-1 · 歇甲庄」与「JX-1」两个样子。
    wanted = {int(r["order_id"]) for r in rows if r.get("order_id") is not None}
    for oids in reached.values():
        wanted.update(oids)
    missing = sorted(wanted - set(order_label))
    for start in range(0, len(missing), _LABEL_CHUNK):
        chunk = missing[start:start + _LABEL_CHUNK]
        holes = ",".join("?" * len(chunk))
        for hit in conn.execute(
                f"SELECT id, contract_no, project_name FROM orders WHERE id IN ({holes})", chunk):
            order_label[int(hit["id"])] = _order_label_text(hit["contract_no"], hit["project_name"])
    out: list[dict] = []
    for row in rows:
        src, archive = str(row.get("src_path") or ""), str(row.get("archive_path") or "")
        file_name = Path(src or archive).name if (src or archive) else "未提供"
        kind = preview_kind(file_name, table)
        oid = row.get("order_id")
        if oid is not None:
            label = order_label.get(int(oid), "")
        else:
            # 同一份文件被好几单够着（合同在甲单、任务单在乙单）就都写上：只写一单是说了一半
            label = "、".join(order_label[o] for o in reached.get(int(row["id"]), ())
                             if order_label.get(o))
        out.append({
            "id": int(row["id"]),
            "file_name": file_name,
            "doc_kind": str(row.get("doc_kind") or ""),
            "doc_kind_zh": doc_kind_zh(row.get("doc_kind")),
            "kind": str(row.get("kind") or ""),
            "preview_kind": kind,
            "preview_zh": PREVIEW_ZH.get(kind, PREVIEW_ZH["other"]),
            "size_bytes": row.get("size_bytes"),
            "size_text": size_text(row.get("size_bytes")),
            "created_at": str(row.get("created_at") or ""),
            # 文件自己的修改时间（epoch 秒，REAL；没量到是 None）。2026-09-24 起透传：资源页的
            # 文件卡片页脚写「…修改」用它，**原值交出去、不在这里换算**——换成哪个时区的
            # 墙上时间是 bll/widgets/card_text 的事（按厂里的北京时间），0 / 负数 / 乱值也由那边判缺。
            "mtime": row.get("mtime"),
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
                   chat_limit_override: int | None = None, include_chat: bool = True,
                   orders: list[dict] | None = None) -> dict:
    """按全局检索条件取总览。结构见文件头；所有缺值都是空串 / None，界面自己写「未提供」。

    兼容入口：不传 `filters` 时按 `customer_name`（精确名单）+ `order_id`（单号不属于该客户
    时按没选处理，不编）转成条件对象。

    2026-10-04 卡顿与瘦身加的两个开关（缺省 = 老行为）：
    - `include_chat=False`：不取沟通记录。资源页的沟通记录表 2026-09-07 下线、2026-10-04 删了（D2），
      每次刷新原先照样查两条；不取时 `chat` 是 None、`stats.message_count` 是 None——**没取不等于 0 条**，
      要用的地方（`chat_part`）当场取（D2 之后 `chat_part` 只剩测试在用，CLAUDE.md 记着第五波一起清）。
    - `orders`：调用方这一趟已经按**同一份条件**列过的订单行，给了就不再查一遍 orders 表。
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

    head_name = f.customer_names[0] if f.customer_names else f.customer
    customer = _customer_card(conn, head_name, f.customer_names)
    orders = _orders(conn, f) if orders is None else [dict(o) for o in orders]
    order = None
    if f.order_no:
        # 「当前单」精确命中：单号，或单据号（S 打头，小写 s 也认；2026-09-07 单据号与单号一一对应）
        from bll.store.order_ops import normalize_doc_no

        wanted_doc = normalize_doc_no(f.order_no)
        order = next((o for o in orders
                      if str(o.get("contract_no") or "") == f.order_no
                      or (str(o.get("doc_no") or "") and str(o.get("doc_no") or "") == wanted_doc)), None)
    files = _files(conn, f, orders, file_limit())
    chat = chat_part(conn, f, chat_limit_override) if include_chat else None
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
            "message_count": chat["total"] if chat is not None else None,
            "last_order_date": last_order_date,
        },
        "orders": orders,
        "files": files,
        "chat": chat,
        "generated_at": clock.now_str(),
    }


def chat_part(conn: sqlite3.Connection, f: LedgerFilter, chat_limit_override: int | None = None) -> dict:
    """总览里「沟通记录」那一段：最近 N 条（倒序）+ 总数。`build_overview(include_chat=False)` 之后
    真要用沟通记录的地方（那张建着不挂的表）按同一份条件当场取它。"""
    limit = chat_limit_override or chat_limit()
    messages = chat_records.list_messages(conn, [], limit=limit, filters=f)
    total = chat_records.count_messages(conn, [], filters=f)
    return {"messages": messages, "limit": limit, "total": total, "order": "desc"}
