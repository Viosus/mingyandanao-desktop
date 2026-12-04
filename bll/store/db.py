"""SQLite 存储层：连接管理 + 全量 DDL。

公司惯例（照 D:\\AnnotationApp\\server\\advice_store.py）：
- 纯 stdlib sqlite3，无 ORM；
- DDL 用 `_XXX_TABLE_SQL` 字符串模板，表名留 `{name}` 空位——"新建库"与
  "老库迁移重建"共用同一份 DDL，不漂移；
- 复杂嵌套一律 `*_json TEXT` 列；
- 枚举不用 CHECK 锁死（现场会扩），校验在 config 层。

库文件位置：`<data_root>/erpf.db`（data_root 见 config/app.yaml；仓库内不落业务数据）。

退役的五张表（2026-10-05，用户「没人读写的表是哪几张我看着删」）：`skill_entries`（AI 规矩，2026-09-30 并进规则库）、
`read_hints`（读图认知词典，2026-09-28 随读图纠错删了）、`pending_ops`（离线写队列，2026-10-04 D3 删了）、
`data_sources`（链接客户文件夹，2026-09-15 撤入口、2026-10-04 D6 删读写；最后一个读它的 customer_overview 子查询
2026-10-05 拿掉）、`doc_rules`（各人的转换规则，可选表；唯一读它的旧规则迁移 2026-10-05 D14 删了）。
程序从这一版起**不读、不写、不建、不核对**它们（`_TABLES` / `_OPTIONAL_TABLES` / 补列 / 索引 / MySQL 列宽里都拿掉了，
`--print-ddl` / `--print-grants` / `--check` / `--migrate` 跟着不提）。**程序哪里都不发 DROP**：
老的单机库里留着它们不碍事（多一张表 `ensure_schema` 不管）；公司库上那几张由用户自己删，前提对五张**一样**
（2026-10-05 复核改正：原先写成「四张先删、read_hints 后删」，像是前四张更安全，其实不是）：
- **每一台机器都升到这一版之后才删任何一张**：0.9.0～0.13.1 的 `verify_schema` 要求四张必需表（read_hints 也在里面）
  全在，缺哪一张都整台连不上库；0.11.0～0.13.1 登录时还会从 doc_rules 迁一次旧规则。read_hints 还有人在写
  （隔几天 `MAX(updated_at)` 还在变）是「还有 0.9.0 客户端活着」唯一看得见的信号，所以删**任何一张**之前都先查它；
- read_hints（0.9.0 客户端写的）与 doc_rules（各人旧的转换规则）里有数据，删之前先留底；
- **没升完之前别照新版 `--print-grants` 新建或重建应用账号**：新版那份不再给这五张授权，而 MySQL 的
  information_schema 只列账号有权限的表，老客户端照它核对就判成缺表、整台连不上（表其实还在）；
  只改口令（`ALTER USER`）不受影响。
`tests/test_retired_tables.py` 钉着。

共库（2026-09-05）：`connect()` 按 config 的 `database.engine` 分流——sqlite 照旧；mysql 走
bll/store/dbapi.connect_mysql（同一份 DDL 模板加 `erpf_` 前缀建在 RDS 上，翻译规则见 dbapi 文件头）。
MySQL 上应用账号只有 DML：建表交给 tools/db_migrate_to_mysql.py，运行时只 `verify_schema` 核对。
`_MYSQL_COLUMN_TYPES` 是被索引的 TEXT 列在 MySQL 侧的长度（索引不能建在无长度的 TEXT 上）；
新加索引若碰到 TEXT 列，这张表必须跟着补一行，tests/test_dbapi.py 锁着。

SQLite 上 `ensure_schema` 不再每次 connect 都跑（2026-09-25 切页卡顿那一轮）：跑干净了就把
`SCHEMA_STAMP`（DDL 全文的 CRC32）写进 `PRAGMA user_version`，`connect()` 先读它，相同就跳过。
老库（user_version 0）与改过 DDL 的照旧全跑、照旧「已为老库补列」。`tests/test_switch_lag_guards.py` 锁着。
"""

from __future__ import annotations

import sqlite3
import threading
import zlib
from pathlib import Path

from bll.config import load_app_config, load_db_config

_ORDERS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_no TEXT NOT NULL DEFAULT '',
    contract_no TEXT NOT NULL DEFAULT '',
    customer TEXT NOT NULL DEFAULT '',
    customer_raw TEXT NOT NULL DEFAULT '',
    project_name TEXT NOT NULL DEFAULT '',
    project_aliases_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'collecting',
    order_date TEXT NOT NULL DEFAULT '',
    delivery_date TEXT NOT NULL DEFAULT '',
    gate_flags_json TEXT NOT NULL DEFAULT '[]',
    external_order_no TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'erpf',
    external_ref TEXT NOT NULL DEFAULT '',
    doc_no TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours'))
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
    source_id INTEGER,
    doc_kind TEXT NOT NULL DEFAULT '',
    mtime REAL,
    size_bytes INTEGER,
    review_status TEXT NOT NULL DEFAULT '',
    customer TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours'))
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
    sheet_count INTEGER NOT NULL DEFAULT 0,
    notes_json TEXT NOT NULL DEFAULT '[]'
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
    amount REAL,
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
    started_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours')),
    passed INTEGER NOT NULL DEFAULT 0,
    summary TEXT NOT NULL DEFAULT '',
    checked_rules_json TEXT NOT NULL DEFAULT '[]',
    inputs_json TEXT NOT NULL DEFAULT '[]'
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
    where_text TEXT NOT NULL DEFAULT '',
    dismissed INTEGER NOT NULL DEFAULT 0,
    file_id INTEGER,
    source_kind TEXT NOT NULL DEFAULT '',
    source_ref TEXT NOT NULL DEFAULT ''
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
    created_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours'))
)
"""

_NORMALIZE_DICT_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dict_type TEXT NOT NULL DEFAULT '',
    variant TEXT NOT NULL DEFAULT '',
    standard TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'confirmed',
    created_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours'))
)
"""

_CHAT_SESSIONS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL DEFAULT '',
    mode TEXT NOT NULL DEFAULT 'normal',
    created_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours'))
)
"""

_CHAT_TURNS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL,
    role TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    tool_calls_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours'))
)
"""

# 客户沟通记录（2026-09-04 接单页「客户工作台」第三页签；那个页签 2026-10-04 随 D2 删了，
# 「导入聊天记录」同日第五波删了）。
# 与 chat_sessions/chat_turns（AI 对话）是两码事：这里是**客户与业务员之间**的聊天。
# 现在只有一处往这张表里加行：明言AI「记沟通要点」（bll/store/chat_records.add_message，AI 工具传 source='ai'、
# source_ref 留空）。另一处若依 CRM 跟进记录的只读镜像（原 bll/erp_link/follow_ups.py，source='crm_follow_up'、
# source_ref='crm:follow:<follow_id>'）2026-10-14 随若依弃用删了，已经镜像进来的老行照常显示。
# customer 存客户名文本，口径同 orders.customer；customer_id 对得上客户档案时才填。
# source_ref 非空时唯一（SQLite 上是部分唯一索引 idx_chatmsg_ref；MySQL 上不是唯一索引——原先那条镜像
# 先把已镜像过的一次读回再成批插，靠它保幂等）。
_CHAT_MESSAGES_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER,
    order_id INTEGER,
    customer TEXT NOT NULL DEFAULT '',
    sender TEXT NOT NULL DEFAULT '',
    message_type TEXT NOT NULL DEFAULT 'text',
    content TEXT NOT NULL DEFAULT '',
    attachment_path TEXT NOT NULL DEFAULT '',
    sent_at TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '',
    source_ref TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours'))
)
"""

_KB_ENTRIES_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL DEFAULT 'note',
    title TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    action_json TEXT NOT NULL DEFAULT '{{}}',
    status TEXT NOT NULL DEFAULT 'active',
    stage TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0,
    usage_count INTEGER NOT NULL DEFAULT 0,
    source_ref TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours'))
)
"""

_CUSTOMERS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL DEFAULT '',
    short_name TEXT NOT NULL DEFAULT '',
    aliases_json TEXT NOT NULL DEFAULT '[]',
    note TEXT NOT NULL DEFAULT '',
    crm_customer_id INTEGER,
    customer_no TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '',
    grade TEXT NOT NULL DEFAULT '',
    region TEXT NOT NULL DEFAULT '',
    province TEXT NOT NULL DEFAULT '',
    city TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL DEFAULT '',
    contact TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    mobile TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    tax_no TEXT NOT NULL DEFAULT '',
    bank TEXT NOT NULL DEFAULT '',
    bank_account TEXT NOT NULL DEFAULT '',
    salesman TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '',
    profile_json TEXT NOT NULL DEFAULT '{{}}',
    updated_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours'))
)
"""

# ── 定价三层（用户反馈第 12 条）──
#
# 口径冲突的处置（写在这里免得反复）：铁律 4 说「限值/词表/规则参数全放 config」，
# 但**价目表是业务数据不是配置**——它频繁变、按客户存、要审计、要版本化。塞进
# config 或合同 JSON 会导致没法检索比价，改一次价还得回溯改历史合同。
# 所以价目表与费率规则入库 + 界面维护，config/pricing.yaml 只放「启用哪张价目表、
# 是否自动报价」这类开关。这不违反铁律 4 的本意（本意是别写死在 Python 里、
# 改完即生效，入库同样满足）。2026-08-28 拍板。

_PRICE_BOOKS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL DEFAULT '',
    customer_id INTEGER,
    valid_from TEXT NOT NULL DEFAULT '',
    valid_to TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours'))
)
"""

# 基价：按「配置 × 厚度 × 尺寸档」定单价。
# min_charge_m2 是最小计费面积（不足按此计），真实业务里普遍存在。
_PRICE_ITEMS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    price_book_id INTEGER NOT NULL,
    product_config TEXT NOT NULL DEFAULT '',
    config_pattern TEXT NOT NULL DEFAULT '',
    thickness_mm REAL,
    area_min_m2 REAL,
    area_max_m2 REAL,
    unit_price REAL,
    min_charge_m2 REAL,
    note TEXT NOT NULL DEFAULT ''
)
"""

# 加价规则：异形、打孔按孔、磨边按延米、粘副框按米、加急费…
# kind 决定算法，condition_json 决定什么时候适用，两者都由数据说了算，不写死在代码里。
_PRICE_RULES_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    price_book_id INTEGER NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT 'per_m2',
    amount REAL,
    condition_json TEXT NOT NULL DEFAULT '{{}}',
    enabled INTEGER NOT NULL DEFAULT 1,
    seq INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT ''
)
"""

# 报价单：多版本不覆盖历史（改过价要能查出改前是什么）
_QUOTES_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER,
    price_book_id INTEGER,
    version INTEGER NOT NULL DEFAULT 1,
    total_amount REAL,
    total_area_m2 REAL,
    needs_input_count INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours'))
)
"""

# 报价明细：trace_json 存逐步计算链，界面点一行就能展开成中文人话。
# needs_input=1 表示这一行**算不出来**（没匹配到价目表行、备注里读不出孔数…），
# 金额恒为 NULL——绝不猜价（铁律 3）。
_QUOTE_LINES_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    quote_id INTEGER NOT NULL,
    material_line_id INTEGER,
    glass_no TEXT NOT NULL DEFAULT '',
    product_config TEXT NOT NULL DEFAULT '',
    width_mm REAL,
    height_mm REAL,
    qty INTEGER,
    charge_area_m2 REAL,
    base_unit_price REAL,
    base_amount REAL,
    extra_amount REAL,
    amount REAL,
    needs_input INTEGER NOT NULL DEFAULT 0,
    reason TEXT NOT NULL DEFAULT '',
    trace_json TEXT NOT NULL DEFAULT '[]'
)
"""

# 会话里那些可填写表单的草稿（用户反馈第 4 条「可以重复写的、保存的」）。
# 按 (form_key, order_id) 存一份，随存随改；提交生成正式单据时不删草稿——
# 下次开同一张表还能载入上次填的，不用从头敲。
_FORM_DRAFTS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    form_key TEXT NOT NULL DEFAULT '',
    order_id INTEGER,
    title TEXT NOT NULL DEFAULT '',
    values_json TEXT NOT NULL DEFAULT '{{}}',
    updated_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours'))
)
"""

# ── v0.3 新表 ──
# （v0.3 的 AI 规矩表 2026-09-30 停用、2026-10-05 退役，见文件头「退役的五张表」）

_CHECK_DISMISSALS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rule_id TEXT NOT NULL DEFAULT '',
    where_text TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours'))
)
"""
# 读图认知词典那张表 2026-09-28 随读图纠错停用、2026-10-05 退役（见文件头「退役的五张表」）：
# 共库上它还有 0.9.0 客户端写进去的 669 行（当天只读实测），表由用户自己删、删之前先看要不要留底。

# 变更日志（2026-09-07 用户第 6 条「更改记录查看（log）」）：订单与文件的所有变动各记一行，
# 谁（登录账号@机器）、何时、对哪单、动了什么、改前改后。只追加不改不删；界面「更改记录」页签按单号看。
_CHANGE_LOG_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours')),
    actor TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL DEFAULT '',
    entity_kind TEXT NOT NULL DEFAULT '',
    entity_id INTEGER,
    order_id INTEGER,
    field TEXT NOT NULL DEFAULT '',
    old_value TEXT NOT NULL DEFAULT '',
    new_value TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT ''
)
"""

# 各人的转换规则那张可选表（2026-09-20 按人存、2026-09-30 只读）2026-10-05 退役：唯一读它的旧规则迁移删了（D14），
# 见文件头「退役的五张表」。

# 公司知识页（2026-09-26 用户「让 ai 在所有的功能里记住更多公司相关的内容……prompt wiki 还是 RAG」
# 评估拍板：先做 prompt wiki）。一行 = 一页：给模型看的一段公司内容 + 几个看得见的键
# （适用功能 / 版式 / 阶段 / 单据种类 / 客户与命中词），装配时按键等值匹配（bll/knowledge/assemble.py）。
# `owner` 空串 = 公司共享，登录名 = 个人；`status` 三态 pending / confirmed / hidden
# （hidden 只用来关掉一页随包的内容）。`file_id` / `heading_path` 是第二期导入制度文档切页要用的，
# **现在就建**——共库上 erpf_app 没有 ALTER，少一列就是再求一次管理员。
_KNOWLEDGE_PAGES_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL DEFAULT '',
    owner TEXT NOT NULL DEFAULT '',
    feature TEXT NOT NULL DEFAULT 'any',
    layout TEXT NOT NULL DEFAULT 'any',
    stage TEXT NOT NULL DEFAULT 'global',
    doc_kind TEXT NOT NULL DEFAULT '',
    customer TEXT NOT NULL DEFAULT '',
    match_terms TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT 'rule',
    title TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    priority INTEGER NOT NULL DEFAULT 2,
    status TEXT NOT NULL DEFAULT 'pending',
    source_ref TEXT NOT NULL DEFAULT '',
    heading_path TEXT NOT NULL DEFAULT '',
    file_id INTEGER,
    created_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours')),
    updated_by TEXT NOT NULL DEFAULT ''
)
"""
# 第三期（向量）预留：一页一个模型一行，向量存 JSON 数组。现在没有任何代码写它，
# 只是与上面那张一起让管理员**一次**建齐。
# 2026-10-05：至今没人读也没人写；要不要做向量检索还等用户拍板，所以这一次退役五张表时它照旧留着（可选表）。
# 2026-10-10：向量检索做了（`bll/knowledge/vectors.py`），**但向量只存本机**、这张表照旧没人读写——它是一页一行、
# `vec_json TEXT`（MySQL 只有 64KB），装不下一页几百段的向量；要跨机器共享得另建按段的表（管理员 DDL），
# 而每台机器各算一遍一份国标不到三分钱，暂时不值得。留着不碰。
_KNOWLEDGE_VECTORS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    page_id INTEGER NOT NULL,
    model TEXT NOT NULL DEFAULT '',
    dim INTEGER NOT NULL DEFAULT 0,
    vec_json TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours'))
)
"""

# AI 收件箱（2026-09-28）：模型读一份文件读到了哪几项，按文件内容指纹（sha256）一行。
# 存公司库是为了两台机器看同一单时结论一样、也不重复花 token；表不在时退回本机
# `<data_root>/cache/inbox/facts/`（`bll/inbox/facts_store.py`）。不加索引：共库上建不了，行也不多。
_INBOX_FACTS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sha256 TEXT NOT NULL DEFAULT '',
    spec_version INTEGER NOT NULL DEFAULT 0,
    model TEXT NOT NULL DEFAULT '',
    facts_json TEXT NOT NULL DEFAULT '{{}}',
    created_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours'))
)
"""

# ── 报价单（2026-10-21 独立报价功能；`bll/quote/store.py`） ──
# 报价从订单流程里独立出来：一份报价单可以不挂订单（粘贴规格、图纸、手机上新建），客户点头了再转成订单。
# - `quote_docs`：报价单本身。`inputs_json` 是每一片的输入（`quote_core.QuoteItem.to_dict`，建单时的快照，
#   料单后来改了不影响已经报出去的价）；`overrides_json` 是本单改动（参数 key → 新值）；`extras_json` 是
#   整单项与让价；`confirmed_json` 是人点过「已确认」的条目 key。
# - `quote_versions`：每存一版一行，只增不改。`ledger_json` 是那一版完整的计算明细（`quote_core.Ledger.to_dict`），
#   `params_json` 是当时的口径快照（舍入、起算面积、价目表编号与名字、算法版本）——价目表后来改了，旧版照样摊得开。
# 两张都是可选表（`_OPTIONAL_TABLES`）：共库上 `erpf_app` 没有建表权，管理员建之前报价单存不进公司库，
# 挂在订单上的报价照旧走 `quotes` / `quote_lines`，谁都连得上库。
_QUOTE_DOCS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL DEFAULT '',
    customer TEXT NOT NULL DEFAULT '',
    order_id INTEGER,
    source TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft',
    owner TEXT NOT NULL DEFAULT '',
    price_book_id INTEGER,
    inputs_json TEXT NOT NULL DEFAULT '[]',
    overrides_json TEXT NOT NULL DEFAULT '{{}}',
    extras_json TEXT NOT NULL DEFAULT '{{}}',
    confirmed_json TEXT NOT NULL DEFAULT '[]',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours'))
)
"""

_QUOTE_VERSIONS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_id INTEGER NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    ledger_json TEXT NOT NULL DEFAULT '{{}}',
    params_json TEXT NOT NULL DEFAULT '{{}}',
    total_amount REAL,
    total_area_m2 REAL,
    pieces INTEGER,
    needs_input_count INTEGER NOT NULL DEFAULT 0,
    below_floor INTEGER NOT NULL DEFAULT 0,
    created_by TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours'))
)
"""

# ── 规则中心（2026-10-09，用户：若依弃用、可以建删表；代码地图 docs/claude/平台/25-规则中心.md） ──
# AI 规则从 `knowledge_pages` 搬出来，一条规则一个身份、内容按版本只增不改（`bll/rules/`）：
# - `rules`：身份。(owner, slug) 唯一；slug 等于随程序发的某一条时就是那一条在这家公司的改法 / 关法。
#   `live_version_id` = 正在生效的那一版，`pending_version_id` = 交上来等审的那一版（同一条最多一份）。
#   `closed` = 关掉（不发给模型；slug 是随包那一条时连它一起关）。`legacy_ids` = 搬家前在 knowledge_pages 里的编号。
# - `rule_versions`：每一版一行，**只增不改**（定没定、谁定的那几格除外）。`body` 就是发给模型的那段字，
#   一个字不改；`source_text` 是写规则的人的原话，只留档，永不发给模型。用在哪 / 级别 / 怎么执行都跟着版本走
#   ——改了用在哪也要重新审。
# - `rule_events`：审计（提议、确认、驳回、关掉、退回、回滚、合并、不算冲突……）。
# - `rule_conflicts`：AI / 程序查出来的冲突与人的决定。两边按「页的编号 + 这一版的指纹」记，任一边改了就重开。
# - `rule_usage`：全公司共享的效果账，一次转换里带了的每条规则一行。
_RULES_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL DEFAULT '',
    owner TEXT NOT NULL DEFAULT '',
    closed INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',
    live_version_id INTEGER,
    pending_version_id INTEGER,
    legacy_ids TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours'))
)
"""

_RULE_VERSIONS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rule_id INTEGER NOT NULL,
    version_no INTEGER NOT NULL DEFAULT 1,
    enforce TEXT NOT NULL DEFAULT 'prompt',
    type_code TEXT NOT NULL DEFAULT '',
    params_json TEXT NOT NULL DEFAULT '{{}}',
    title TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    feature TEXT NOT NULL DEFAULT 'any',
    layout TEXT NOT NULL DEFAULT 'any',
    stage TEXT NOT NULL DEFAULT 'global',
    doc_kind TEXT NOT NULL DEFAULT '',
    priority INTEGER NOT NULL DEFAULT 2,
    source_text TEXT NOT NULL DEFAULT '',
    source_ref TEXT NOT NULL DEFAULT '',
    fingerprint TEXT NOT NULL DEFAULT '',
    decision TEXT NOT NULL DEFAULT '',
    decided_by TEXT NOT NULL DEFAULT '',
    decided_at TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours'))
)
"""

_RULE_EVENTS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours')),
    actor TEXT NOT NULL DEFAULT '',
    rule_id INTEGER,
    version_id INTEGER,
    action TEXT NOT NULL DEFAULT '',
    order_id INTEGER,
    note TEXT NOT NULL DEFAULT ''
)
"""

_RULE_CONFLICTS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    a_ref TEXT NOT NULL DEFAULT '',
    a_fp TEXT NOT NULL DEFAULT '',
    b_ref TEXT NOT NULL DEFAULT '',
    b_fp TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT '',
    why TEXT NOT NULL DEFAULT '',
    found_by TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'open',
    found_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours')),
    decided_by TEXT NOT NULL DEFAULT '',
    decided_at TEXT NOT NULL DEFAULT ''
)
"""

_RULE_USAGE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours')),
    machine TEXT NOT NULL DEFAULT '',
    actor TEXT NOT NULL DEFAULT '',
    feature TEXT NOT NULL DEFAULT '',
    layout TEXT NOT NULL DEFAULT '',
    ref TEXT NOT NULL DEFAULT '',
    fp TEXT NOT NULL DEFAULT '',
    checked INTEGER NOT NULL DEFAULT 0,
    violated INTEGER NOT NULL DEFAULT 0,
    fixed INTEGER NOT NULL DEFAULT 0
)
"""

# ── 知识库的文件夹与标签（2026-11-08，用户：「现在知识库所有的知识都没有储存原来的格式，且所有知识都没有被分类，
# 所以需要 oss 的一个新分区存储，也需要一个用文件夹和 tag 分类的知识管理格式。」计划见代码地图 18 号文档） ──
# 只管「公司知识」「行业通识」两个页签；唯一写入口 `bll/knowledge/classify.py`。**分类一个字都不写 `knowledge_pages`**
# （写了就把页退回待确认，老客户端也会看见改动），所以另起两张可选表：
# - `knowledge_folders`：两棵树，`section` = 页签键 `pages`（公司知识）/ `industry`（行业通识）；顶层 `parent_id = 0`
#   （不用 NULL：唯一索引放过多个 NULL）。同一层按 `name_key`（NFKC + casefold + 空白归一）不重名，唯一索引兜住多机并发。
#   `sort_order` 现在都是 0（按名字排），留给以后手动排序——共库上 erpf_app 没有 ALTER，后加一列又要再找一次管理员。
# - `knowledge_labels`：一页一行，按 `page_ref` = `Page.id` 认（`db:N` / `shipped:<文件>/<slug>` / `local:<文件>/<slug>`：
#   库里的编号永不复用、随程序发与本机文件的页也能分类）。`folder_id` 0 = 未分类；`tags` 是 `model.join_terms` 拼的一串。
#   `orig_sha256` / `orig_name` 是这一页原件的冗余指纹：`files` 那一行被还停在 1.13.0 的 Win7 删掉或改掉之后，
#   按 sha 推得出 kb 分区里的对象键、找得回来。
# 两张都是可选表（`_OPTIONAL_TABLES`）：管理员建之前客户端照常连库，只是建不了文件夹、存不了标签。
# MySQL 侧 `name_key` / `page_ref` 用 `utf8mb4_bin`（见 `_MYSQL_COLUMN_TYPES`）：建表缺省的 utf8mb4_0900_ai_ci 不分大小写重音，
# 与程序的判法对不上——程序认作两个名字的，唯一索引会当成同一个拒掉。
_KNOWLEDGE_FOLDERS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    section TEXT NOT NULL DEFAULT 'pages',
    parent_id INTEGER NOT NULL DEFAULT 0,
    name TEXT NOT NULL DEFAULT '',
    name_key TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours')),
    updated_by TEXT NOT NULL DEFAULT ''
)
"""
_KNOWLEDGE_LABELS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    page_ref TEXT NOT NULL DEFAULT '',
    folder_id INTEGER NOT NULL DEFAULT 0,
    tags TEXT NOT NULL DEFAULT '',
    orig_sha256 TEXT NOT NULL DEFAULT '',
    orig_name TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours')),
    updated_by TEXT NOT NULL DEFAULT ''
)
"""

# ── 车间草稿本（2026-12-02，用户：「需要有一个给车间用的草稿本功能：将云文件夹中的图纸和 erp 中的 JX 号一一对应……
# 工人可以在明言大脑中看到最新的生产任务单和其对应的图纸……勾单和手动标注，这些标注都要分图层」；
# 代码地图 docs/claude/平台/32-车间.md，唯一写入口 `bll/shop/store.py` 与 `bll/shop/marks.py`） ──
# - `shop_sheets`：一张生产任务单一行。**身份 = (task_no, order_uid)**：`order_uid` 是 ERP 订单的内码
#   （ERP 会把删掉的单号再发给别的新单，内码不会；已导入的任务单 PDF 那一路写 `local:<orders.id>`）。
#   `state`：draft 待下发 / released 已下发 / withdrawn 撤回 / done 走完流程 / gone ERP 里没了（`prev_state` 记没了之前是哪一种）。
#   `sort_no` 是先后（REAL：挪一张取两边的中间值，只改一行）。`only_json` 只给哪几个账号（空 = 按工序自动分）。
#   `mark_seq` 是这张单自己的标注序号：写标注先 `UPDATE … SET mark_seq = mark_seq + n` 拿行锁，提交顺序 = 序号顺序，
#   客户端拿它当增量游标（自增 id 在两个进程并发写时会乱序可见）。`progress_json` 缓存各工序勾了几行（列表不读标注表）。
#   `extra_json` 是以后加字段的唯一出口（共库上 erpf_app 没有 ALTER）。
# - `shop_revs`：每出一版一行，**只增不改**。`manifest_json` 是这一版的清单（页图、每行的格子、对上的图纸页）；
#   `content_hash` 只算归一的源数据（不含页图字节与版式版本——不然两台不同版本的电脑会轮流出新版本），`layout_ver` 另存。
# - `shop_crew`：车间名单，一个账号一行。`role`：worker / planner（**只有管理员改得了谁是排单的人**）；
#   `steps_json` 是他做哪几道工序。工人第一次打开车间时自己登记一行（没有工序），排单的人再给他定。
# - `shop_marks`：勾与手写的操作日志，**只增不改**。`kind`：tick / untick / stroke / erase；`step` 是图层（工序名）；
#   `target`：勾 = 行键、笔迹 = 页键（都不挂在版本号上）；`ref`：擦的是哪一笔的 client_id；`client_id` 由客户端生成、
#   同一张单里唯一（重发不重存，给以后断网可用留的位置）；`client_at` 是客户端记的时间。
# 四张都是可选表（`_OPTIONAL_TABLES`）：管理员建之前客户端照常连库，只是没有车间这一页的数据。
# MySQL 侧 `order_uid` / `username` / `client_id` 用 `utf8mb4_bin`：缺省排序规则不分大小写，只差大小写的两个值会被唯一索引当成同一个。
_SHOP_SHEETS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_no TEXT NOT NULL DEFAULT '',
    order_no TEXT NOT NULL DEFAULT '',
    order_uid TEXT NOT NULL DEFAULT '',
    erp_uid TEXT NOT NULL DEFAULT '',
    order_id INTEGER,
    customer TEXT NOT NULL DEFAULT '',
    project TEXT NOT NULL DEFAULT '',
    product TEXT NOT NULL DEFAULT '',
    flow_json TEXT NOT NULL DEFAULT '[]',
    cur_rev INTEGER NOT NULL DEFAULT 0,
    state TEXT NOT NULL DEFAULT 'draft',
    prev_state TEXT NOT NULL DEFAULT '',
    sort_no REAL NOT NULL DEFAULT 0,
    only_json TEXT NOT NULL DEFAULT '[]',
    mark_seq INTEGER NOT NULL DEFAULT 0,
    progress_json TEXT NOT NULL DEFAULT '{{}}',
    extra_json TEXT NOT NULL DEFAULT '{{}}',
    released_by TEXT NOT NULL DEFAULT '',
    released_at TEXT NOT NULL DEFAULT '',
    synced_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours'))
)
"""
_SHOP_REVS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sheet_id INTEGER NOT NULL,
    rev INTEGER NOT NULL DEFAULT 1,
    content_hash TEXT NOT NULL DEFAULT '',
    layout_ver INTEGER NOT NULL DEFAULT 0,
    manifest_json TEXT NOT NULL DEFAULT '{{}}',
    created_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours'))
)
"""
_SHOP_CREW_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL DEFAULT 'worker',
    steps_json TEXT NOT NULL DEFAULT '[]',
    active INTEGER NOT NULL DEFAULT 1,
    seen_at TEXT NOT NULL DEFAULT '',
    extra_json TEXT NOT NULL DEFAULT '{{}}',
    updated_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours'))
)
"""
_SHOP_MARKS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sheet_id INTEGER NOT NULL,
    seq INTEGER NOT NULL DEFAULT 0,
    rev INTEGER NOT NULL DEFAULT 0,
    kind TEXT NOT NULL DEFAULT '',
    step TEXT NOT NULL DEFAULT '',
    target TEXT NOT NULL DEFAULT '',
    ref TEXT NOT NULL DEFAULT '',
    data_json TEXT NOT NULL DEFAULT '{{}}',
    author TEXT NOT NULL DEFAULT '',
    author_name TEXT NOT NULL DEFAULT '',
    device TEXT NOT NULL DEFAULT '',
    client_id TEXT NOT NULL DEFAULT '',
    client_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours'))
)
"""

#: 规则中心那五张，**必需**（`_TABLES`）：读规则的地方 2026-10-09 起都走它们。开发那几笔先挂在可选表下，
#: 切换这一笔挪进必需——所有电脑同一天升级、管理员先建表并跑 `--migrate-rules`（用户 2026-10-09 拍板）。
_RULE_TABLES: dict[str, str] = {
    "rules": _RULES_TABLE_SQL,
    "rule_versions": _RULE_VERSIONS_TABLE_SQL,
    "rule_events": _RULE_EVENTS_TABLE_SQL,
    "rule_conflicts": _RULE_CONFLICTS_TABLE_SQL,
    "rule_usage": _RULE_USAGE_TABLE_SQL,
}

#: **不进 `verify_schema` 那张必需名单**的表（2026-09-20 立）。
#:
#: 为什么要有这一档：`verify_schema` 缺一张表就抛 `DbUnavailable`，而共库上 `erpf_app`
#: **没有建表权**——把新表加进 `_TABLES`，所有客户端在管理员执行那条 DDL 之前**直接连不上库**
#: （同 CLAUDE.md 记的「往 `_ADDED_COLUMNS` 加列」那个坑，代价是一样的）。
#: 所以：SQLite 上照建（`ensure_schema`）、DDL 照进 `--print-ddl` 给管理员，
#: 但**核对时不要求它在**。用它的那条路自己兜住「表还没建」并如实说（`bll/knowledge/store`、
#: `bll/inbox/facts_store`）。
#: 一句话：**没有这张表只是少一个功能，不能变成「谁都连不上库」。**
#: （第一张可选表是各人的转换规则，2026-10-05 退役，见文件头。）
_OPTIONAL_TABLES: dict[str, str] = {
    "knowledge_pages": _KNOWLEDGE_PAGES_TABLE_SQL,       # 2026-09-26 公司知识页
    "knowledge_vectors": _KNOWLEDGE_VECTORS_TABLE_SQL,   # 同日预留给第三期
    "inbox_facts": _INBOX_FACTS_TABLE_SQL,               # 2026-09-28 AI 收件箱：模型读到的
    "quote_docs": _QUOTE_DOCS_TABLE_SQL,                 # 2026-10-21 独立报价功能：报价单
    "quote_versions": _QUOTE_VERSIONS_TABLE_SQL,         # 同上：报价单每一版的计算明细
    "knowledge_folders": _KNOWLEDGE_FOLDERS_TABLE_SQL,   # 2026-11-08 知识库的文件夹（公司知识 / 行业通识两棵树）
    "knowledge_labels": _KNOWLEDGE_LABELS_TABLE_SQL,     # 同上：每一页在哪个文件夹、带哪些标签、原件指纹
    "shop_sheets": _SHOP_SHEETS_TABLE_SQL,               # 2026-12-02 车间草稿本：一张生产任务单一行
    "shop_revs": _SHOP_REVS_TABLE_SQL,                   # 同上：任务单每一版的清单（只增不改）
    "shop_crew": _SHOP_CREW_TABLE_SQL,                   # 同上：车间名单（账号、工序、谁是排单的人）
    "shop_marks": _SHOP_MARKS_TABLE_SQL,                 # 同上：勾与手写的操作日志（只增不改）
}

_TABLES: dict[str, str] = {
    "orders": _ORDERS_TABLE_SQL,
    "form_drafts": _FORM_DRAFTS_TABLE_SQL,
    "customers": _CUSTOMERS_TABLE_SQL,
    "price_books": _PRICE_BOOKS_TABLE_SQL,
    "price_items": _PRICE_ITEMS_TABLE_SQL,
    "price_rules": _PRICE_RULES_TABLE_SQL,
    "quotes": _QUOTES_TABLE_SQL,
    "quote_lines": _QUOTE_LINES_TABLE_SQL,
    "files": _FILES_TABLE_SQL,
    "contracts": _CONTRACTS_TABLE_SQL,
    "material_lists": _MATERIAL_LISTS_TABLE_SQL,
    "material_lines": _MATERIAL_LINES_TABLE_SQL,
    "task_sheets": _TASK_SHEETS_TABLE_SQL,
    "task_lines": _TASK_LINES_TABLE_SQL,
    "check_runs": _CHECK_RUNS_TABLE_SQL,
    "check_dismissals": _CHECK_DISMISSALS_TABLE_SQL,
    "check_findings": _CHECK_FINDINGS_TABLE_SQL,
    "remark_templates": _REMARK_TEMPLATES_TABLE_SQL,
    "normalize_dict": _NORMALIZE_DICT_TABLE_SQL,
    "chat_sessions": _CHAT_SESSIONS_TABLE_SQL,
    "chat_turns": _CHAT_TURNS_TABLE_SQL,
    "chat_messages": _CHAT_MESSAGES_TABLE_SQL,
    "kb_entries": _KB_ENTRIES_TABLE_SQL,
    "change_log": _CHANGE_LOG_TABLE_SQL,      # 2026-09-07（当时的第 28 张）
    **_RULE_TABLES,                           # 2026-10-09 规则中心（五张）
}
# 2026-10-05 起必需的是 24 张（2026-10-09 加规则中心五张，现在 29 张）：原先的 28 张里退役了四张（见文件头「退役的五张表」），名单里一张都别加回来，
# 加回来就是让每一台机器重新要求公司库里有它（`tests/test_retired_tables.py` 钉着）。

_INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_files_order ON files(order_id)",
    "CREATE INDEX IF NOT EXISTS idx_files_sha ON files(sha256)",
    "CREATE INDEX IF NOT EXISTS idx_mlines_list ON material_lines(material_list_id)",
    "CREATE INDEX IF NOT EXISTS idx_mlines_glassno ON material_lines(glass_no)",
    "CREATE INDEX IF NOT EXISTS idx_tlines_sheet ON task_lines(task_sheet_id)",
    "CREATE INDEX IF NOT EXISTS idx_tsheets_taskno ON task_sheets(task_no)",
    "CREATE INDEX IF NOT EXISTS idx_tsheets_order ON task_sheets(order_id)",
    # 订单页筛选栏（bll/store/order_filter.py 的条件列）：= 与范围查询直接受益，
    # 排序也走得上；LIKE '%x%' 虽走不了索引，但库量小、主要防现场数据涨起来后
    # 每次筛选全表扫（2026-08-31 订单页加筛选栏时一起补）。
    "CREATE INDEX IF NOT EXISTS idx_tsheets_customer ON task_sheets(customer)",
    "CREATE INDEX IF NOT EXISTS idx_tsheets_salesman ON task_sheets(salesman)",
    "CREATE INDEX IF NOT EXISTS idx_tsheets_orderdate ON task_sheets(order_date)",
    "CREATE INDEX IF NOT EXISTS idx_tsheets_project ON task_sheets(project_name)",
    "CREATE INDEX IF NOT EXISTS idx_tsheets_grade ON task_sheets(quality_grade)",
    "CREATE INDEX IF NOT EXISTS idx_findings_run ON check_findings(check_run_id)",
    "CREATE INDEX IF NOT EXISTS idx_norm_variant ON normalize_dict(dict_type, variant)",
    "CREATE INDEX IF NOT EXISTS idx_turns_session ON chat_turns(session_id)",
    # 客户维度：原先 orders.customer 无索引、全库无 GROUP BY customer
    "CREATE INDEX IF NOT EXISTS idx_orders_customer ON orders(customer)",
    # 订单号（2026-10-23 起唯一的单号，ERP 出的 JX 号）：find_order / 采用 / 检索栏都按它查
    "CREATE INDEX IF NOT EXISTS idx_orders_orderno ON orders(order_no)",
    # 老的合同号列：2026-10-23 起新代码不拿它当号用（过渡期认领 / 镜像见 order_ops 文件头），索引留着给还没升级的客户端
    "CREATE INDEX IF NOT EXISTS idx_orders_contract ON orders(contract_no)",
    "CREATE INDEX IF NOT EXISTS idx_mlists_order ON material_lists(order_id)",
    "CREATE INDEX IF NOT EXISTS idx_contracts_order ON contracts(order_id)",
    "CREATE INDEX IF NOT EXISTS idx_checkruns_order ON check_runs(order_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_customers_name ON customers(name)",
    # ERP 客户编号：导入客户资料表按它幂等（2026-09-05）
    "CREATE INDEX IF NOT EXISTS idx_customers_no ON customers(customer_no)",
    # 链接客户文件夹那张表上的 idx_sources_root 随表退役（2026-10-05）；files.source_id 这一列与索引留着
    "CREATE INDEX IF NOT EXISTS idx_files_source ON files(source_id)",
    # 增量扫描靠 (路径, 修改时间, 大小) 判变——共享盘上大文件算 sha256 很慢
    "CREATE INDEX IF NOT EXISTS idx_files_srcpath ON files(src_path)",
    "CREATE INDEX IF NOT EXISTS idx_pitems_book ON price_items(price_book_id)",
    "CREATE INDEX IF NOT EXISTS idx_prules_book ON price_rules(price_book_id)",
    "CREATE INDEX IF NOT EXISTS idx_quotes_order ON quotes(order_id)",
    "CREATE INDEX IF NOT EXISTS idx_qlines_quote ON quote_lines(quote_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_drafts_key"
    " ON form_drafts(form_key, COALESCE(order_id, -1))",
    # v0.3（AI 规矩与读图词典那三条 idx_skills_stage / idx_skills_cat / idx_hints_type 随表退役，2026-10-05）
    # 右栏快捷动作原先是全表扫
    "CREATE INDEX IF NOT EXISTS idx_kb_kind ON kb_entries(kind, status, sort_order)",
    "CREATE INDEX IF NOT EXISTS idx_findings_file ON check_findings(file_id)",
    # 客户工作台（2026-09-04）：按客户取沟通记录 / 文件；source_ref 非空时唯一（如今只有 CRM 跟进镜像写它）
    "CREATE INDEX IF NOT EXISTS idx_chatmsg_customer ON chat_messages(customer, sent_at)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_chatmsg_ref ON chat_messages(source_ref)"
    " WHERE source_ref <> ''",
    "CREATE INDEX IF NOT EXISTS idx_files_customer ON files(customer)",
    # 单号维度（用户第 3 条：概况/订单/图纸/聊天都绑单号、一起筛）
    "CREATE INDEX IF NOT EXISTS idx_chatmsg_order ON chat_messages(order_id)",
    # 变更日志：按单号看、按时间倒序（2026-09-07）
    "CREATE INDEX IF NOT EXISTS idx_changelog_order ON change_log(order_id, at)",
    "CREATE INDEX IF NOT EXISTS idx_changelog_at ON change_log(at)",
    # 单据号（S 打头，ERP 给的另一套号）：唯一性校验按它查
    "CREATE INDEX IF NOT EXISTS idx_orders_docno ON orders(doc_no)",
    # 单据号**库层唯一**（一一对应；2026-09-07 审计：共库多机同时填同一个 S 号，应用层查重拦不住）。
    # 空串按 NULL 放行多个；函数唯一索引 SQLite 与 MySQL 8.0.13+ 都认（form_drafts 的 COALESCE 已走通这条路）。
    # 不能用部分索引 WHERE（dbapi 翻译时会去掉 UNIQUE），也不能改原名（IF NOT EXISTS 不升级已有索引）。
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_orders_docno_uniq ON orders(NULLIF(doc_no, ''))",
    # 合同号也**库层唯一**（2026-09-11 用户第 1 条「此号必须 one-to-one」）：当时没有号的单
    # 一律自动补 LS 临时号，多机同时补号必须撞得出来（2026-10-23 起新代码不再补号、不再写这一列），
    # 应用层的「出号前先查一遍」拦不住并发。空串按 NULL 放行多个（补号失败的单还留着空）。
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_orders_contract_uniq ON orders(NULLIF(contract_no, ''))",
    # 订单号**库层唯一**（2026-10-23 用户「只用订单号，也就是 JX 开头的 ERP 系统里的唯一号」）：一个 JX 号只对一单。
    # 没有号的单空着（不再补 LS 临时号），空串按 NULL 放行多个
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_orders_orderno_uniq ON orders(NULLIF(order_no, ''))",
    # 公司知识页（2026-09-26）：同一个人（owner ''=公司）下 slug 唯一，库里的页按它覆盖随包的页；
    # 装配按状态筛
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_kpages_owner_slug ON knowledge_pages(owner, slug)",
    "CREATE INDEX IF NOT EXISTS idx_kpages_status ON knowledge_pages(status)",
    "CREATE INDEX IF NOT EXISTS idx_kvec_page ON knowledge_vectors(page_id)",
    # 规则中心（2026-10-09）：一个归属下 slug 唯一；版本按规则取；审计按规则按时间；冲突按状态、按两边取；
    # 效果账按规则按时间数
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_rules_owner_slug ON rules(owner, slug)",
    "CREATE INDEX IF NOT EXISTS idx_rules_status ON rules(status)",
    "CREATE INDEX IF NOT EXISTS idx_rversions_rule ON rule_versions(rule_id)",
    "CREATE INDEX IF NOT EXISTS idx_revents_rule ON rule_events(rule_id, at)",
    "CREATE INDEX IF NOT EXISTS idx_rconflicts_status ON rule_conflicts(status)",
    "CREATE INDEX IF NOT EXISTS idx_rconflicts_a ON rule_conflicts(a_ref)",
    "CREATE INDEX IF NOT EXISTS idx_rconflicts_b ON rule_conflicts(b_ref)",
    "CREATE INDEX IF NOT EXISTS idx_rusage_ref ON rule_usage(ref, at)",
    # 知识库的文件夹与标签（2026-11-08）：同一棵树的同一层不重名（按 name_key，几台机器同时建也撞得出来）；
    # 一页只有一行分类（按 page_ref）。两条都是普通的唯一索引——不用部分索引（dbapi 翻译时会去掉 UNIQUE）
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_kfolders_sibling ON knowledge_folders(section, parent_id, name_key)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_klabels_ref ON knowledge_labels(page_ref)",
    # 车间草稿本（2026-12-02）：任务单身份（号 + ERP 订单内码）唯一；列表按状态与先后取；按订单号找它的几张任务单；
    # 一张单一版只有一行；一个账号在名单里只有一行；标注的序号与客户端编号在一张单里唯一（重发不重存）。
    # 都是普通的唯一索引——不用部分索引（dbapi 翻译时会去掉 UNIQUE）
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_shopsheets_ident ON shop_sheets(task_no, order_uid)",
    "CREATE INDEX IF NOT EXISTS idx_shopsheets_state ON shop_sheets(state, sort_no)",
    "CREATE INDEX IF NOT EXISTS idx_shopsheets_order ON shop_sheets(order_no)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_shoprevs_rev ON shop_revs(sheet_id, rev)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_shopcrew_user ON shop_crew(username)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_shopmarks_seq ON shop_marks(sheet_id, seq)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_shopmarks_cid ON shop_marks(sheet_id, client_id)",
)

# 建表之后要补的列：{表名: {列名: 列定义}}。
# `CREATE TABLE IF NOT EXISTS` 对已存在的表不会加列，老库升级必须走 ALTER TABLE，
# 否则开发机/现场的现有库起不来（2026-08-28）。
_ADDED_COLUMNS: dict[str, dict[str, str]] = {
    "files": {
        "source_id": "INTEGER",                               # 来自哪个客户资料源
        "doc_kind": "TEXT NOT NULL DEFAULT ''",               # material_list/contract/drawing…
        "mtime": "REAL",                                      # 增量扫描用
        "size_bytes": "INTEGER",
        "review_status": "TEXT NOT NULL DEFAULT ''",          # 识别件的人工复核状态
        # 2026-09-04 客户工作台：接单页选着某客户导入的文件挂到该客户名下
        # （图纸/扫描件只登记档案、没有订单可挂时，靠这一列才能在客户的
        # 「文件」页签里找到它）。口径同 orders.customer，存客户名文本。
        "customer": "TEXT NOT NULL DEFAULT ''",
        # 2026-09-06 所有文件上云：这份文件在 OSS 里的对象键（内容寻址，见 bll/store/oss.blob_key）。
        # 空 = 还没上云（云存储没配 / 上传失败留待重试）。下载走 bll/store/blobs.ensure_local。
        "oss_key": "TEXT NOT NULL DEFAULT ''",
    },
    "material_lines": {
        # 名册里 unit_price/amount 是成对的，DB 原先只落了一半
        "amount": "REAL",
    },
    # ── v0.3 ──
    "material_lists": {
        # 料单表尾备注（含「待现场复尺、尺寸无误后方可下单!」这个下生产的闸门条件）。
        # 解析器一直在读它、核对规则一直在用它，但从来没有存它的列 —— 入库即永久丢失，
        # 于是导出的备注列每一格都是空的（2026-08-28 实测）。
        "notes_json": "TEXT NOT NULL DEFAULT '[]'",
    },
    # read_hints 的两列（updated_at / confirmed_at）随表退役（2026-10-05）：留着的话 verify_schema 会照旧要求
    # 公司库里有那张表的那两列，用户删了表就谁都连不上库
    "chat_sessions": {
        # 维护模式会话：只有它能确认/修改/删除 skill
        "mode": "TEXT NOT NULL DEFAULT 'normal'",
    },
    "chat_messages": {
        # 2026-09-04 用户第 3 条：沟通记录也绑单号（同天建的老表靠这里补列）
        "order_id": "INTEGER",
    },
    # ── 2026-09-05 与综合管理系统共库（原 bll/erp_link，2026-10-14 随若依弃用删了；列照留、老行照常显示）──
    "orders": {
        "external_order_no": "TEXT NOT NULL DEFAULT ''",   # 采用的 ERP（JX）单号
        "source": "TEXT NOT NULL DEFAULT 'erpf'",          # erpf / lkd / pdteam（pdteam 是 2026-10-14 前若依同步来的老行）
        "external_ref": "TEXT NOT NULL DEFAULT ''",        # 来源表的主键，如 pdteam:3
        # 2026-09-07 用户第 2、8 条：ERP 给的**单据号**（S 打头），与 JX 号是两套号。
        # 2026-10-23 起弃用（用户「只用订单号」）：新代码不拿它当号用（过渡期认领 / 镜像见 order_ops 文件头），列留着给还没升级的客户端
        "doc_no": "TEXT NOT NULL DEFAULT ''",
        # 2026-10-23 订单号：ERP（LKD）出的 JX 号，一单一个、库层唯一，没有就空着（界面写「未提供」）。
        # 合同号（contract_no）、任务单号（task_sheets.task_no）、单据号（doc_no）、采用号（external_order_no）
        # 从此都不当号用。公司库上要管理员补这一列（`tools/db_migrate_to_mysql.py --print-ddl` 末段「补列」），
        # 再用 `--migrate-order-no` 把老数据里认得出的 JX 号填进来；单机库第一次连库时自动填（`order_no_move`）
        "order_no": "TEXT NOT NULL DEFAULT ''",
    },
    "customers": {
        "crm_customer_id": "INTEGER",                      # tb_hrmcrm_customer.customer_id（2026-10-14 起不再写，老行照留）
        # 2026-09-05 用户第 4 条「录入客户信息」：ERP（LKD）客户资料表的字段落成列，
        # 合同表单的甲方信息从这里带；全部原始字段原样存 profile_json
        "customer_no": "TEXT NOT NULL DEFAULT ''",         # ERP 客户编号，如 01862
        "category": "TEXT NOT NULL DEFAULT ''",            # 客户分类：散户 / 幕墙公司 / 玻璃公司
        "grade": "TEXT NOT NULL DEFAULT ''",               # 客户等级
        "region": "TEXT NOT NULL DEFAULT ''",              # 物流区域
        "province": "TEXT NOT NULL DEFAULT ''",
        "city": "TEXT NOT NULL DEFAULT ''",
        "address": "TEXT NOT NULL DEFAULT ''",
        "contact": "TEXT NOT NULL DEFAULT ''",             # 联系人
        "phone": "TEXT NOT NULL DEFAULT ''",               # 联系电话
        "mobile": "TEXT NOT NULL DEFAULT ''",              # 手机
        "email": "TEXT NOT NULL DEFAULT ''",
        "tax_no": "TEXT NOT NULL DEFAULT ''",              # 税号
        "bank": "TEXT NOT NULL DEFAULT ''",                # 开户行
        "bank_account": "TEXT NOT NULL DEFAULT ''",
        "salesman": "TEXT NOT NULL DEFAULT ''",            # 我方销售员
        "source": "TEXT NOT NULL DEFAULT ''",              # manual / lkd_xlsx / crm
        "profile_json": "TEXT NOT NULL DEFAULT '{}'",
        "updated_at": "TEXT NOT NULL DEFAULT ''",
    },
    "kb_entries": {
        "status": "TEXT NOT NULL DEFAULT 'active'",
        "stage": "TEXT NOT NULL DEFAULT ''",
        "sort_order": "INTEGER NOT NULL DEFAULT 0",
        "usage_count": "INTEGER NOT NULL DEFAULT 0",
        "source_ref": "TEXT NOT NULL DEFAULT ''",
    },
    "check_findings": {
        # 结构化来源：右键「打开所属文件」靠它。
        # **不解析 where_text 字符串**——任务单类的 where_text 只有单号没有路径。
        "file_id": "INTEGER",
        "source_kind": "TEXT NOT NULL DEFAULT ''",
        "source_ref": "TEXT NOT NULL DEFAULT ''",
        # v0.4.1：右键「忽略错误/忽略提醒」。忽略不是删除，行还在、可恢复；
        # 跨核对的持久化靠 check_dismissals 签名表。**别再另开一段**——
        # dict 重键会静默覆盖，这个坑 2026-08-30 踩过一次（迁移悄悄失效）。
        "dismissed": "INTEGER NOT NULL DEFAULT 0",
    },
    "check_runs": {
        # 这次核对读了哪些文件（用户不只是不知道触发了什么规则，也不知道读了什么）
        "inputs_json": "TEXT NOT NULL DEFAULT '[]'",
    },
}


def _ensure_columns(conn: sqlite3.Connection) -> list[str]:
    """给已存在的表补列（幂等）。返回本次真正加上的 "表.列" 列表。"""
    added: list[str] = []
    for table, columns in _ADDED_COLUMNS.items():
        existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        if not existing:            # 表还不存在（首次建库时 CREATE 已含这些列）
            continue
        for name, ddl in columns.items():
            if name not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")
                added.append(f"{table}.{name}")
    return added


#: 被索引的 TEXT 列在 MySQL 侧的类型（MySQL 索引不能建在无长度的 TEXT 上）。
#: 键 = "表.列"。新加索引碰到 TEXT 列必须补这里，tests/test_dbapi.py 锁着。
_MYSQL_COLUMN_TYPES: dict[str, str] = {
    "files.sha256": "VARCHAR(64)", "files.src_path": "VARCHAR(500)", "files.customer": "VARCHAR(200)",
    "material_lines.glass_no": "VARCHAR(100)",
    "task_sheets.task_no": "VARCHAR(100)", "task_sheets.customer": "VARCHAR(200)",
    "task_sheets.salesman": "VARCHAR(100)", "task_sheets.order_date": "VARCHAR(32)",
    "task_sheets.project_name": "VARCHAR(200)", "task_sheets.quality_grade": "VARCHAR(32)",
    "normalize_dict.dict_type": "VARCHAR(64)", "normalize_dict.variant": "VARCHAR(200)",
    "orders.customer": "VARCHAR(200)", "orders.contract_no": "VARCHAR(100)",
    "customers.name": "VARCHAR(200)", "customers.customer_no": "VARCHAR(32)",
    "form_drafts.form_key": "VARCHAR(100)",
    "kb_entries.kind": "VARCHAR(32)", "kb_entries.status": "VARCHAR(32)",
    "chat_messages.customer": "VARCHAR(200)", "chat_messages.sent_at": "VARCHAR(32)",
    "chat_messages.source_ref": "VARCHAR(191)",
    # change_log.at 不用列：带 datetime('now') 默认值的时间列由 dbapi 的时间列规则统一给 VARCHAR(32)
    "orders.doc_no": "VARCHAR(100)",
    "orders.order_no": "VARCHAR(100)",
    "knowledge_pages.owner": "VARCHAR(100)", "knowledge_pages.slug": "VARCHAR(191)",
    "knowledge_pages.status": "VARCHAR(32)",
    # 规则中心（2026-10-09）
    "rules.owner": "VARCHAR(100)", "rules.slug": "VARCHAR(191)", "rules.status": "VARCHAR(32)",
    "rule_conflicts.a_ref": "VARCHAR(191)", "rule_conflicts.b_ref": "VARCHAR(191)",
    "rule_conflicts.status": "VARCHAR(32)",
    "rule_usage.ref": "VARCHAR(191)",
    # rule_events.at / rule_usage.at 不用列：带 datetime('now') 默认值的时间列由 dbapi 的时间列规则统一给 VARCHAR(32)
    # 知识库的文件夹与标签（2026-11-08）：`dbapi._mysql_column` 原样照抄类型串，排序规则跟着类型走。
    # name_key / page_ref 要**逐字节比**（utf8mb4_bin）：表缺省的 utf8mb4_0900_ai_ci 不分大小写、不分重音，
    # 程序按 NFKC + casefold 认作两个的名字（或 page_ref 里大小写不同的 slug）会被唯一索引当成同一个拒掉
    "knowledge_folders.section": "VARCHAR(16)",
    "knowledge_folders.name_key": "VARCHAR(100) COLLATE utf8mb4_bin",
    "knowledge_labels.page_ref": "VARCHAR(191) COLLATE utf8mb4_bin",
    # 车间草稿本（2026-12-02）。order_uid / username / client_id 逐字节比（utf8mb4_bin）：缺省排序规则不分大小写，
    # 只差大小写的两个客户端编号会被唯一索引当成重复、吞掉一笔
    "shop_sheets.task_no": "VARCHAR(100)", "shop_sheets.order_no": "VARCHAR(100)",
    "shop_sheets.order_uid": "VARCHAR(100) COLLATE utf8mb4_bin", "shop_sheets.state": "VARCHAR(16)",
    "shop_crew.username": "VARCHAR(64) COLLATE utf8mb4_bin",
    "shop_marks.client_id": "VARCHAR(64) COLLATE utf8mb4_bin",
}

#: 只有 MySQL 才有的语句（sqlite 的 DDL 翻不出来那几条）：(索引名, 表名(不带前缀), 语句模板)。
#: `mysql_schema()` 原样带上，`--print-ddl` 印在最后、`--check` 按 information_schema 核对索引名。
#: 全文索引 ngram 分词给第二期的词法检索用（MySQL 8 InnoDB 自带）；没建也只是检索退到 Python 打分。
_MYSQL_EXTRA_DDL: tuple[tuple[str, str, str], ...] = (
    ("ft_kpages_text", "knowledge_pages",
     "ALTER TABLE {prefix}knowledge_pages ADD FULLTEXT INDEX ft_kpages_text (title, body)"
     " WITH PARSER ngram"),
)


def mysql_schema(prefix: str = "erpf_") -> dict:
    """MySQL 侧的建表 / 建索引 / 补列语句（给 tools/db_migrate_to_mysql.py 与测试用）。

    返回 {"tables": [(表名, DDL)], "indexes": [(索引名, 表名, DDL)],
          "columns": [(表名, 列名, 列定义)]}，表名都不带前缀，DDL 里已带。
    """
    from bll.store import dbapi

    # 可选表也要进 DDL：管理员照着建了，公司知识页与收件箱记下的事实才存得进公司库；没建也不影响连库
    # （2026-10-05：原先这里写的「规则跟着人走」说的是 doc_rules，那张表同日退役了）
    tables = [(name, dbapi.to_mysql_ddl(name, ddl.format(name=name), prefix=prefix,
                                        column_types=_MYSQL_COLUMN_TYPES))
              for name, ddl in {**_TABLES, **_OPTIONAL_TABLES}.items()]
    indexes = [dbapi.to_mysql_index(sql, prefix=prefix) for sql in _INDEXES]
    columns = [(table, col, dbapi.mysql_column_ddl(table, col, ddl, column_types=_MYSQL_COLUMN_TYPES))
               for table, cols in _ADDED_COLUMNS.items() for col, ddl in cols.items()]
    # MySQL 专用的那几条（全文索引），sqlite 那边没有对应物（2026-09-26）
    extra = [(name, table, sql.format(prefix=prefix)) for name, table, sql in _MYSQL_EXTRA_DDL]
    return {"tables": tables, "indexes": indexes, "columns": columns, "extra": extra}


_VERIFIED: set[str] = set()


def verify_schema(conn) -> None:
    """MySQL 上不建表，只核对必需的那几张表（`_TABLES`，2026-10-09 起 29 张）与补列齐不齐；进程内每个库只核一次。
    缺什么说什么。公司库里多出来的表（退役还没删的那几张、若依的）不管。"""
    from bll.store import dbapi

    key = f"{conn.host}/{conn.database}/{conn.prefix}"
    if key in _VERIFIED:
        return
    existing = {str(r[0]) for r in conn.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = DATABASE()")}
    missing = [n for n in _TABLES if conn.prefix + n not in existing]
    if missing:
        raise dbapi.DbUnavailable(
            f"公司数据库里还没有本程序的表（缺 {'、'.join(missing[:3])} 等 {len(missing)} 张）。")
    have = {(str(r[0]), str(r[1])) for r in conn.execute(
        "SELECT table_name, column_name FROM information_schema.columns"
        " WHERE table_schema = DATABASE()")}
    missing_cols = [f"{t}.{c}" for t, cols in _ADDED_COLUMNS.items()
                    for c in cols if (conn.prefix + t, c) not in have]
    if missing_cols:
        raise dbapi.DbUnavailable(
            f"公司数据库里本程序的表缺列：{'、'.join(missing_cols[:4])}"
            f"{' 等' if len(missing_cols) > 4 else ''}。")
    _VERIFIED.add(key)


def default_db_path() -> Path:
    """单机库 `<data_root>/erpf.db`。数据盘只认 `bll.config.data_root()`（2026-10-04；原先读
    `load_app_config()["data_root"]`，那一份先看数据盘上的 app.yaml——人手放一份进去，库就悄悄
    挪到别处，而 `connection_status` 与设置页说的还是安装目录那一份）。延迟 import，换
    `bll.config._data_root` 就换得到这里。"""
    from bll.config import data_root

    root = data_root()
    return root / "erpf.db"


def connection_status(conn=None) -> dict:
    """现在连的是哪个库、为什么——给设置页与 AI 工具 `db_status` 用。

    为什么要有这个函数（2026-09-11 用户报「内置 AI 无法查看云数据库」查明）
    ----------------------------------------------------------------------
    `load_db_config` 的 `auto` 在取不到 db.yaml 时**静默**退回单机 SQLite，
    而 `connect()` 又会把库文件的父目录 `mkdir(parents=True)` 现建出来。两件事
    叠在一起，一个写错的 `data_root`（当天实际情况：出差包从 D 盘搬到 E 盘，
    app.yaml 那一行没跟着改）就变成「程序在一个凭空建出来的目录里开了个空库」，
    界面与 AI 都只看得到空库，**没有任何一处告诉用户这不是公司云库**——
    AI 于是照着空库如实回答「库里没有」，看起来就像它读不了云数据库。

    单机 SQLite 本身是正当形态（没上云的厂就该这么跑），所以不能把它当错误拦掉；
    能做也该做的是**让它可被问出来**。本函数只读配置、不建连接，返回：
      engine/cloud/reason 是给人看的结论，其余是佐证用的路径与主机。
    传了 `conn` 就以**活连接**上的主机 / 库 / 前缀为准（配置改过但没重连时不会说错）。
    """
    from bll import config as _cfg
    from bll.store import dbapi

    root = _cfg.data_root()
    out: dict = {
        "engine": "sqlite", "cloud": False, "reason": "",
        "data_root": str(root), "data_root_exists": root.is_dir(),
        "host": "", "database": "", "prefix": "", "path": "",
    }

    if conn is not None and dbapi.is_mysql(conn):
        out.update(engine="mysql", cloud=True, host=conn.host,
                   database=conn.database, prefix=conn.prefix,
                   reason="已连上公司云数据库。")
        return out

    cfg = load_db_config()
    if str(cfg.get("engine") or "sqlite").lower() == "mysql":
        blocked = company_db_login_gate(cfg)
        out.update(engine="mysql", cloud=not blocked, host=str(cfg.get("host") or ""),
                   database=str(cfg.get("database") or ""),
                   prefix=str(cfg.get("table_prefix") or dbapi.DEFAULT_PREFIX),
                   reason=(f"配置指向公司云数据库，但还连不上：{blocked}" if blocked
                           else "配置指向公司云数据库。"))
        return out

    # 到这里就是单机 SQLite：把「为什么不是云库」查清楚说明白
    out["path"] = str(default_db_path())
    out["db_yaml_searched"] = [str(p) for p in _cfg.config_search_paths("db")]
    section = load_app_config().get("database")
    app_engine = section.get("engine") if isinstance(section, dict) else None
    whys = []
    if not out["data_root_exists"]:
        from bll import data_location

        if data_location.chosen_root() is not None:
            # 设置页「更换存储位置」记下的那一个（2026-11-19）：这时 app.yaml 那一行不起作用，别把人指过去
            whys.append(f"数据根目录 {root} 不存在——它是设置页「更换存储位置」记下的位置，那块盘可能被拔掉了"
                        "或换了盘符，连接配置和业务库都会找不到")
        else:
            whys.append(f"数据根目录 {root} 不存在——换机或换盘之后 config/app.yaml 的 "
                        "data_root 多半没跟着改，连接配置和业务库都会找不到")
    if str(app_engine or "").strip().lower() == "sqlite":
        whys.append("config/app.yaml 里明确指定了 database.engine: sqlite（单机模式）")
    else:
        found = next((p for p in _cfg.config_search_paths("db") if p.is_file()), None)
        if found is None:
            # 2026-09-12 起连接配置随登录下发：没找到它，最常见的原因就是这台机器还没登录过。
            # 2026-09-28 铁律 12：只说原因，不再带「到设置页登录一次」那半句。
            whys.append(f"没有找到公司数据库的连接配置（按 {_cfg.user_config_dir() / 'db.yaml'} 的顺序找过）")
        else:
            # **这一支才是新机器实际会命中的那个**（安装包总带着 config/db.example.yaml，
            # 所以「一个都没找到」几乎不发生）——2026-09-12 加登录提示时只加在了上面那支，
            # 等于加在了一条基本走不到的路上。两支说同一句。
            whys.append(f"连接配置 {found} 里主机或口令还是占位（TODO），当作没配")
    out["reason"] = "现在连的是本机 SQLite，不是公司云数据库。原因：" + "；".join(whys) + "。"
    return out


def company_db_login_gate(cfg: dict | None = None) -> str:
    """连**公司云数据库**之前必须先登录公司账号。返回拦住的中文原因；能连就返回空串。

    为什么要有这道闸（2026-09-15 用户「现在我不登陆都能连数据库，不该这样」）
    ------------------------------------------------------------------------
    现场机器普遍是这个形态：数据盘上有**老流程下发的 `db.yaml`**（带 RDS 真口令），
    却没有 `auth.yaml` —— 于是 `current_identity` 判成单机模式、给「本机（管理员）」全权，
    不登录也能连公司库、看单价与财务。2026-09-13 上账号系统时**有意没堵**这个口，
    理由写在 `docs/账号系统上线_管理员落地.md` 第 5 节：发号之前堵上会把所有人锁在门外。
    **2026-09-15 号已发完（12 个真账号），那个理由到期了。**

    判据只有一条：**公司库 = 公司账号**。`via == "cloud"` 才放行；单机 SQLite 不受影响
    （那是没上云的厂本来就该有的形态）。

    **说清楚这道闸能做什么、不能做什么**：它锁的是**这个应用的前门**。`db.yaml` 还在磁盘上，
    谁拿它配个 MySQL 客户端照样连得上——**真正收权只有一个动作：在 RDS 上给 `erpf_app`
    换口令并更新服务器上那份 `db.yaml`**（见管理员落地清单第 5 节第 3 步）。
    别把这道闸当成权限边界，它是「让应用的行为对得上账号系统」。
    """
    try:
        from bll.auth.service import current_identity
    except Exception as exc:  # noqa: BLE001 - 账号模块坏了 = 状态不明 = 不放行
        return f"账号模块加载失败（{exc.__class__.__name__}），为安全起见不连公司数据库。"
    try:
        who = current_identity()
    except Exception as exc:  # noqa: BLE001
        return f"判不出当前身份（{exc.__class__.__name__}），为安全起见不连公司数据库。"
    if who.via == "cloud":
        return ""
    if who.why_not:
        return who.why_not
    if who.via == "standalone":
        # **单机这条分支不带 `why_not`，而它根本没看过凭据文件**——原先在这儿一律回
        # 「这台机器还没登录过公司账号」，对着一台登录过的机器就是假话（2026-09-18 用户
        # 报「分明已经登录了」）。现在去看两份文件（凭据 / 启用配置）到底哪份不在，
        # 并把路径点名说出来（铁律 6）。
        try:
            from bll.auth.service import standalone_diagnosis

            said = standalone_diagnosis()
        except Exception:      # noqa: BLE001 - 说不清就退回通用那句，别在这条路上抛
            said = ""
        if said:
            return "公司数据库要登录之后才能连。" + said
    return "这台机器还没登录过公司账号，公司数据库要登录之后才能连。"


def _open_mysql(cfg: dict):
    """新连一条公司云库连接（复用池没有可借的时候走这里）。"""
    from bll.store import dbapi

    # **可选表也要进这张名单**：它只管「SQL 里这个名字要不要加 erpf_ 前缀」，
    # 与「必须存在」无关（那是 verify_schema 的事，它只看 _TABLES）。
    # 漏了的后果很隐蔽：`SELECT … FROM knowledge_pages` 不会被翻成 `erpf_knowledge_pages`，
    # 于是 1146 报的是不带前缀的那个名字——看着正好像「表还没建」，管理员照着建了带前缀的那张也永远好不了
    # （2026-09-20 写规则同步时差点漏掉，当时那张可选表 2026-10-05 已退役）。
    return dbapi.connect_mysql(cfg, tables=tuple({**_TABLES, **_OPTIONAL_TABLES}),
                               verify=verify_schema)


def reset_connection_pool() -> None:
    """把界面线程上留着的公司库连接全关掉、断库快速失败的记录清掉。

    调它的是设置页里人点的那几下（登录、刷新配置）：网刚恢复、人马上点一下，
    要的是真去连一次。退出程序由 conn_reuse 自己的 atexit 收，换账号由连接配置的指纹变了自然作废。"""
    from bll.store import conn_reuse

    conn_reuse.reset()


def connect(db_path: str | Path | None = None):
    """打开库并保证 schema 就绪。

    - 给了 `db_path`：永远是 SQLite（测试、工具、离线库）；
    - 没给：按 config 的 `database.engine` 分流——sqlite 开 `<data_root>/erpf.db`；
      mysql 连 RDS（返回 dbapi.MySqlConn，表面与 sqlite3.Connection 一致）。
      **界面线程上的 MySQL 连接 `close()` 是还回去、下一次接着用**（2026-10-04，见 bll/store/conn_reuse.py）：
      调用方照旧「用完就 close」，不用改；没提交的改动在还回去时回滚，与真关一样。
    连不上 MySQL 抛 dbapi.DbUnavailable（OSError 子类，中文）；刚慢失败过的那份配置在
    `database.fail_fast_s` 秒内直接抛同一句原因，不再干等超时。
    """
    if db_path is None:
        cfg = load_db_config()
        if str(cfg.get("engine") or "sqlite").lower() == "mysql":
            from bll.store import conn_reuse, dbapi

            blocked = company_db_login_gate(cfg)
            if blocked:
                conn_reuse.reset()      # 登录不在了：留着的公司库连接一条不留（2026-10-04）
                raise dbapi.DbUnavailable(blocked)
            # 界面线程上的连接复用、断库快速失败（2026-10-04 卡顿排查）：见 bll/store/conn_reuse.py
            return conn_reuse.open_company_db(cfg, lambda: _open_mysql(cfg))
        path = default_db_path()
    else:
        path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    # 这一份库上一次已经按**这一版** DDL 建齐过了就不再跑一遍（见 SCHEMA_STAMP）；
    # 老库（没盖过章，user_version 是 0）与换过 DDL 的照旧全跑、照旧补列
    if _schema_stamp_of(conn) != SCHEMA_STAMP:
        # 建表那一段同一进程里排队（2026-10-04 第四波）：几条线程同时第一次开一份没盖这一版章的库，
        # WAL 下两个事务都想从读升成写，后到的直接 BUSY、不走等待——4 条线程 30 轮撞 18 轮「database is locked」。
        # 首页列文件夹挪进后台之后，开机就是它与阶段角标两条线程同时开库（单机版升级后的第一次启动）。
        with _SCHEMA_LOCK:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            if _schema_stamp_of(conn) != SCHEMA_STAMP:      # 排到了再看一眼：前一条线程可能已经建完盖了章
                ensure_schema(conn)
        return conn
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


#: 建表那一段的进程内锁（见 `connect`）
_SCHEMA_LOCK = threading.Lock()


#: 跟着建表章一起只跑一次的数据搬家（`ensure_schema` 末尾）。写进章的原文：加一项，章就变，每个单机库下次连库跑一遍。
#: - `rules-moved-1`（2026-10-09）：AI 规则从 knowledge_pages 搬进规则中心（`bll/rules/migrate.move_sqlite`；
#:   公司库由管理员工具 `--migrate-rules` 搬，这里只管单机库）。
_DATA_MOVES = ("rules-moved-1",)


def _schema_stamp_text() -> str:
    """盖章的原文：全部建表 DDL + 补列 + 索引，按定义顺序拼起来。任一处改一个字，章就变。"""
    parts = [f"{name}\n{ddl}" for name, ddl in {**_TABLES, **_OPTIONAL_TABLES}.items()]
    parts += [f"{table}.{col} {ddl}"
              for table, cols in _ADDED_COLUMNS.items() for col, ddl in cols.items()]
    parts += list(_INDEXES)
    parts += list(_DATA_MOVES)
    return "\n".join(parts)


#: 这一版 schema 的章（2026-09-25 切页卡顿那一轮）：DDL / 补列 / 索引全文的 CRC32，压成正的 31 位整数
#: （SQLite 的 `PRAGMA user_version` 是 32 位有符号整数）。`ensure_schema` 跑干净之后写进库；
#: `connect()` 先读它，与这一版相等就跳过二十几张表 + 40 来条索引那一串 `CREATE … IF NOT EXISTS`
#: ——它们本来就是幂等的，但每开一次连接都要执行一遍，切一次页要开好几次连接。
#: **章永远不是 0**（0 = 从没盖过章 = 老库，必须全跑一遍补列）。MySQL 那条路不看它。
SCHEMA_STAMP = (zlib.crc32(_schema_stamp_text().encode("utf-8")) & 0x7FFFFFFF) or 1


def _schema_stamp_of(conn: sqlite3.Connection) -> int:
    """库文件上盖着的章；读不出（不该发生）当 0 = 没盖过。"""
    try:
        row = conn.execute("PRAGMA user_version").fetchone()
        return int(row[0]) if row is not None else 0
    except (sqlite3.Error, TypeError, ValueError):
        return 0


def ensure_schema(conn: sqlite3.Connection) -> None:
    """建表 + 补列 + 建索引（全幂等）。

    2026-09-25 起不再每次 connect 都跑：跑干净了就在库上盖 `SCHEMA_STAMP` 的章，
    下次 connect 见章相同就跳过。**有一条索引没建成就不盖章**——那是老库里有重复数据，
    人工清掉之后下一次 connect 还要再试一次建它，盖了章就永远建不上了。
    """
    import sys

    for name, ddl in {**_TABLES, **_OPTIONAL_TABLES}.items():
        conn.execute(ddl.format(name=name))
    added = _ensure_columns(conn)
    clean = True
    for idx in _INDEXES:
        try:
            conn.execute(idx)
        except sqlite3.IntegrityError as exc:
            clean = False
            # 唯一索引撞上老库里**已有的**重复数据。索引没建成只是少了一道兜底，
            # 让整个库打不开却会把人挡在系统外面——两害相权，如实记一行、接着跑
            # （2026-09-11 加合同号唯一索引时补的；重复数据要人工清，程序不替人删）。
            print(f"[db] 索引没建成（库里已有重复数据，需人工清理）：{idx} —— {exc}",
                  file=sys.stderr, flush=True)
    try:
        # 跟着这一版章的数据搬家（`_DATA_MOVES`）：单机库的 AI 规则搬进规则中心（复制并删旧行，一个事务）
        from bll.rules.migrate import move_sqlite  # noqa: PLC0415 - 只在单机库升级那一次用到

        moved, said = move_sqlite(conn)
        if moved:
            print(f"[db] {' '.join(said)}", file=sys.stderr, flush=True)
    except Exception as exc:  # noqa: BLE001 - 搬不成不许让库打不开；不盖章，下次连库再搬
        clean = False
        print(f"[db] 规则搬家没成（下次连库再试）：{exc!r}", file=sys.stderr, flush=True)
    if "orders.order_no" in added:
        # 订单号这一列刚补上（2026-10-23）：把老数据里认得出的 JX 号填进来，只这一次。
        # 列已在、人后来清掉的号不会被再填回去——只在补列那一刻跑
        try:
            from bll.store.order_no_move import move_sqlite as move_order_nos  # noqa: PLC0415

            for line in move_order_nos(conn):
                print(f"[db] {line}", file=sys.stderr, flush=True)
        except Exception as exc:  # noqa: BLE001 - 填不成不许让库打不开；号空着照样能用，人能补
            print(f"[db] 订单号没能从老数据里填进来：{exc!r}", file=sys.stderr, flush=True)
    if clean:
        # PRAGMA 不能绑参数；SCHEMA_STAMP 是我们自己算出来的整数，不是外来的字符串
        conn.execute(f"PRAGMA user_version = {int(SCHEMA_STAMP)}")
    conn.commit()
    if added:
        print(f"[db] 已为老库补列：{'、'.join(added)}", file=sys.stderr, flush=True)
