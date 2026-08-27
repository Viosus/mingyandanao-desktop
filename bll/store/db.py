"""SQLite 存储层：连接管理 + 全量 DDL。

公司惯例（照 D:\\AnnotationApp\\server\\advice_store.py）：
- 纯 stdlib sqlite3，无 ORM；
- DDL 用 `_XXX_TABLE_SQL` 字符串模板，表名留 `{name}` 空位——"新建库"与
  "老库迁移重建"共用同一份 DDL，不漂移；
- 复杂嵌套一律 `*_json TEXT` 列；
- 枚举不用 CHECK 锁死（现场会扩），校验在 config 层。

库文件位置：`<data_root>/erpf.db`（data_root 见 config/app.yaml；仓库内不落业务数据）。
pending_ops 为多机预留（M4 落地重放；建表先行，客户端代码日后不重写）。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from bll.config import load_app_config

_ORDERS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    contract_no TEXT NOT NULL DEFAULT '',
    customer TEXT NOT NULL DEFAULT '',
    customer_raw TEXT NOT NULL DEFAULT '',
    project_name TEXT NOT NULL DEFAULT '',
    project_aliases_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'draft',
    order_date TEXT NOT NULL DEFAULT '',
    delivery_date TEXT NOT NULL DEFAULT '',
    gate_flags_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
)
"""

_FILES_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER,
    sha256 TEXT NOT NULL DEFAULT '',
    src_path TEXT NOT NULL DEFAULT '',
    archive_path TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT '',
    parse_status TEXT NOT NULL DEFAULT 'pending',
    parsed_json TEXT NOT NULL DEFAULT '{{}}',
    thumbnail_path TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
)
"""

_CONTRACTS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER,
    file_id INTEGER,
    contract_no TEXT NOT NULL DEFAULT '',
    supplier TEXT NOT NULL DEFAULT '',
    customer TEXT NOT NULL DEFAULT '',
    order_date TEXT NOT NULL DEFAULT '',
    delivery_date TEXT NOT NULL DEFAULT '',
    price_rows_json TEXT NOT NULL DEFAULT '[]',
    extra_rows_json TEXT NOT NULL DEFAULT '[]',
    total_area_m2 REAL,
    total_amount REAL,
    deposit REAL,
    balance_due REAL,
    requirements_text TEXT NOT NULL DEFAULT '',
    scan_file_id INTEGER
)
"""

_MATERIAL_LISTS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER,
    file_id INTEGER,
    project_name TEXT NOT NULL DEFAULT '',
    has_price INTEGER NOT NULL DEFAULT 0,
    sheet_count INTEGER NOT NULL DEFAULT 0
)
"""

_MATERIAL_LINES_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    material_list_id INTEGER NOT NULL,
    sheet_name TEXT NOT NULL DEFAULT '',
    seq INTEGER,
    glass_no TEXT NOT NULL DEFAULT '',
    product_config TEXT NOT NULL DEFAULT '',
    config_layers_json TEXT NOT NULL DEFAULT '[]',
    width_mm REAL,
    height_mm REAL,
    qty INTEGER,
    piece_area_m2 REAL,
    total_area_m2 REAL,
    unit_price REAL,
    drawing_no TEXT NOT NULL DEFAULT '',
    frame_drawing_no TEXT NOT NULL DEFAULT '',
    remark TEXT NOT NULL DEFAULT ''
)
"""

_TASK_SHEETS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER,
    file_id INTEGER,
    page_no INTEGER,
    task_no TEXT NOT NULL DEFAULT '',
    quality_grade TEXT NOT NULL DEFAULT '',
    customer TEXT NOT NULL DEFAULT '',
    project_name TEXT NOT NULL DEFAULT '',
    salesman TEXT NOT NULL DEFAULT '',
    order_date TEXT NOT NULL DEFAULT '',
    delivery_date TEXT NOT NULL DEFAULT '',
    packaging TEXT NOT NULL DEFAULT '',
    product_name TEXT NOT NULL DEFAULT '',
    process_flow_json TEXT NOT NULL DEFAULT '[]',
    remark_raw TEXT NOT NULL DEFAULT '',
    remark_slots_json TEXT NOT NULL DEFAULT '[]',
    total_qty INTEGER,
    total_area_m2 REAL,
    total_perimeter_m REAL
)
"""

_TASK_LINES_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_sheet_id INTEGER NOT NULL,
    seq INTEGER,
    glass_no TEXT NOT NULL DEFAULT '',
    width_mm REAL,
    height_mm REAL,
    qty INTEGER,
    area_m2 REAL,
    perimeter_m REAL,
    process_req TEXT NOT NULL DEFAULT '',
    flow_card TEXT NOT NULL DEFAULT ''
)
"""

_CHECK_RUNS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER,
    started_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    passed INTEGER NOT NULL DEFAULT 0,
    summary TEXT NOT NULL DEFAULT '',
    checked_rules_json TEXT NOT NULL DEFAULT '[]'
)
"""

_CHECK_FINDINGS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    check_run_id INTEGER NOT NULL,
    rule_id TEXT NOT NULL DEFAULT '',
    severity TEXT NOT NULL DEFAULT 'error',
    message TEXT NOT NULL DEFAULT '',
    expected TEXT NOT NULL DEFAULT '',
    actual TEXT NOT NULL DEFAULT '',
    where_text TEXT NOT NULL DEFAULT ''
)
"""

_REMARK_TEMPLATES_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    process TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL DEFAULT '',
    slots_json TEXT NOT NULL DEFAULT '{{}}',
    status TEXT NOT NULL DEFAULT 'seed',
    seen_count INTEGER NOT NULL DEFAULT 1,
    source_ref TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
)
"""

_NORMALIZE_DICT_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dict_type TEXT NOT NULL DEFAULT '',
    variant TEXT NOT NULL DEFAULT '',
    standard TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'confirmed',
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
)
"""

_CHAT_SESSIONS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
)
"""

_CHAT_TURNS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL,
    role TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    tool_calls_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
)
"""

_KB_ENTRIES_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL DEFAULT 'note',
    title TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    action_json TEXT NOT NULL DEFAULT '{{}}',
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
)
"""

_PENDING_OPS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    op_id TEXT PRIMARY KEY,
    op_type TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL DEFAULT '{{}}',
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
)
"""

_TABLES: dict[str, str] = {
    "orders": _ORDERS_TABLE_SQL,
    "files": _FILES_TABLE_SQL,
    "contracts": _CONTRACTS_TABLE_SQL,
    "material_lists": _MATERIAL_LISTS_TABLE_SQL,
    "material_lines": _MATERIAL_LINES_TABLE_SQL,
    "task_sheets": _TASK_SHEETS_TABLE_SQL,
    "task_lines": _TASK_LINES_TABLE_SQL,
    "check_runs": _CHECK_RUNS_TABLE_SQL,
    "check_findings": _CHECK_FINDINGS_TABLE_SQL,
    "remark_templates": _REMARK_TEMPLATES_TABLE_SQL,
    "normalize_dict": _NORMALIZE_DICT_TABLE_SQL,
    "chat_sessions": _CHAT_SESSIONS_TABLE_SQL,
    "chat_turns": _CHAT_TURNS_TABLE_SQL,
    "kb_entries": _KB_ENTRIES_TABLE_SQL,
    "pending_ops": _PENDING_OPS_TABLE_SQL,
}

_INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_files_order ON files(order_id)",
    "CREATE INDEX IF NOT EXISTS idx_files_sha ON files(sha256)",
    "CREATE INDEX IF NOT EXISTS idx_mlines_list ON material_lines(material_list_id)",
    "CREATE INDEX IF NOT EXISTS idx_mlines_glassno ON material_lines(glass_no)",
    "CREATE INDEX IF NOT EXISTS idx_tlines_sheet ON task_lines(task_sheet_id)",
    "CREATE INDEX IF NOT EXISTS idx_tsheets_taskno ON task_sheets(task_no)",
    "CREATE INDEX IF NOT EXISTS idx_findings_run ON check_findings(check_run_id)",
    "CREATE INDEX IF NOT EXISTS idx_norm_variant ON normalize_dict(dict_type, variant)",
    "CREATE INDEX IF NOT EXISTS idx_turns_session ON chat_turns(session_id)",
)


def default_db_path() -> Path:
    cfg = load_app_config()
    root = Path(str(cfg.get("data_root") or "D:/明之言ERPF系统_data"))
    return root / "erpf.db"


def connect(db_path: str | Path | None = None) -> sqlite3.Connection:
    """打开（必要时创建）库并保证 schema 就绪。返回 Row 工厂连接。"""
    path = Path(db_path) if db_path is not None else default_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    ensure_schema(conn)
    return conn


def ensure_schema(conn: sqlite3.Connection) -> None:
    for name, ddl in _TABLES.items():
        conn.execute(ddl.format(name=name))
    for idx in _INDEXES:
        conn.execute(idx)
    conn.commit()
