"""客户沟通记录：存取与导入（接单页「沟通记录」页签，2026-09-04）。

定位
----
客户公司此前没有一个地方管客户的聊天记录、图纸、料单（用户原话）。接单页做成
「客户工作台」后，沟通记录成为第三个页签。ERPF 自己**不采集微信**——微信侧归兄弟
项目（明言大脑 / 小程序，见 docs/工厂考察答案_修改需求映射.md ⑤-B1），ERPF 只管
**落到本机之后的记录**：微信电脑版导出的聊天 txt、或按约定表头整理的 CSV。

口径
----
- 表 `chat_messages`（bll/store/db.py）：一条消息一行。`customer` 存客户名文本
  （与 orders.customer 同口径，按名字关联）；`customer_id` 对得上客户档案才填。
- **幂等导入**：同一份文件导两次不产生重复——`source_ref` = 文件 sha256 前 16 位
  + 序号，唯一索引配 `INSERT OR IGNORE`。
- **认不出的行如实报**（铁律 3）：解析不了的行数写进返回文案，不静默丢。
- **附件只登记路径不搬文件**：`[图片]` `[语音]` 这类标记只决定 message_type；
  微信导出的 txt 里本来就没有附件文件，attachment_path 留空，界面显示「未提供」。
- 标记词表现读 config/app.yaml 的 `workbench.chat_import.type_markers`（铁律 4），
  配置缺失回落代码里的缺省。
- 读文件先试 utf-8（带不带 BOM 都行），再试 gb18030——微信/WPS 导出两种都见过。

微信电脑版导出 txt 的两种行形态（都要认）::

    2026-09-01 10:23:45 张三
    今天的料单发你了
    2026-09-01 10:24 李四：收到，下午回你

CSV 表头（中英文都认，顺序随意）：时间、发送人、内容，可选：类型、附件。
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from bll.config import load_app_config
from bll.store import dbapi

#: 缺省标记词表；真值在 config/app.yaml，这里只是配置缺失时的兜底
_DEFAULT_MARKERS: dict[str, tuple[str, ...]] = {
    "image": ("[图片]", "[Image]", "[照片]"),
    "voice": ("[语音]", "[Voice]"),
    "file": ("[文件]", "[File]"),
    "video": ("[视频]", "[Video]"),
}

MESSAGE_TYPE_ZH = {
    "text": "文字", "image": "图片", "voice": "语音", "file": "文件", "video": "视频",
}

#: 「日期 时间 其余」——其余部分可能是「发送人」或「发送人：正文」
_HEADER_RE = re.compile(
    r"^(?P<date>\d{4}[-/.]\d{1,2}[-/.]\d{1,2})[ T]"
    r"(?P<time>\d{1,2}:\d{2}(?::\d{2})?)\s+(?P<rest>\S.*)$")
_STAMP_RE = re.compile(
    r"^(?P<date>\d{4}[-/.]\d{1,2}[-/.]\d{1,2})[ T](?P<time>\d{1,2}:\d{2}(?::\d{2})?)$")

#: CSV 列名别名（小写比较）
_CSV_ALIASES: dict[str, tuple[str, ...]] = {
    "sent_at": ("sent_at", "时间", "发送时间", "time", "timestamp"),
    "sender": ("sender", "发送人", "发送者", "from"),
    "content": ("content", "内容", "正文", "message", "text"),
    "message_type": ("message_type", "类型", "type"),
    "attachment_path": ("attachment_path", "attachment", "附件", "附件路径"),
}


@dataclass
class ParsedMessage:
    sent_at: str
    sender: str
    content: str
    message_type: str = "text"
    attachment_path: str = ""


@dataclass
class ParseResult:
    messages: list[ParsedMessage] = field(default_factory=list)
    #: 认不出格式、被跳过的行数（如实报给用户）
    unparsed: int = 0
    fmt: str = ""


@dataclass
class ChatImportResult:
    ok: bool
    added: int = 0
    skipped: int = 0
    unparsed: int = 0
    #: 中文人话，可直接进界面
    message: str = ""


# ---------------------------------------------------------------- 词表与分类

def type_markers() -> dict[str, tuple[str, ...]]:
    """正文开头标记 → 消息类型。现读配置，缺失回落缺省。"""
    try:
        cfg = ((load_app_config().get("workbench") or {}).get("chat_import") or {}
               ).get("type_markers")
    except Exception:  # noqa: BLE001 - 配置坏了不该拦住导入
        cfg = None
    if not isinstance(cfg, dict) or not cfg:
        return dict(_DEFAULT_MARKERS)
    out: dict[str, tuple[str, ...]] = {}
    for key, tokens in cfg.items():
        if isinstance(tokens, (list, tuple)):
            toks = tuple(str(t) for t in tokens if str(t).strip())
            if toks:
                out[str(key)] = toks
    return out or dict(_DEFAULT_MARKERS)


def classify_content(content: str, markers: dict[str, tuple[str, ...]] | None = None) -> str:
    text = (content or "").strip()
    for mtype, toks in (markers or type_markers()).items():
        if any(text.startswith(t) for t in toks):
            return mtype
    return "text"


# ---------------------------------------------------------------- 解析

def _norm_time(date: str, time: str) -> str | None:
    """`2026/9/1` + `10:23` → `2026-09-01 10:23:00`。日期时间不合法返回 None。"""
    try:
        y, m, d = (int(x) for x in re.split(r"[-/.]", date))
        parts = [int(x) for x in time.split(":")]
        hh, mm = parts[0], parts[1]
        ss = parts[2] if len(parts) > 2 else 0
    except (ValueError, IndexError):
        return None
    if not (1 <= m <= 12 and 1 <= d <= 31 and 0 <= hh <= 23 and 0 <= mm <= 59 and 0 <= ss <= 59):
        return None
    return f"{y:04d}-{m:02d}-{d:02d} {hh:02d}:{mm:02d}:{ss:02d}"


def normalize_stamp(text: str) -> str | None:
    """「2026/9/1 10:23」→「2026-09-01 10:23:00」；认不出返回 None（AI 记沟通要点时校验用）。"""
    m = _STAMP_RE.match(str(text or "").strip())
    return _norm_time(m.group("date"), m.group("time")) if m else None


def _split_sender(rest: str) -> tuple[str, str]:
    """「张三：收到」→ (张三, 收到)；「张三」→ (张三, "")。"""
    for sep in ("：", ":"):
        i = rest.find(sep)
        if i > 0:
            return rest[:i].strip(), rest[i + 1:].strip()
    return rest.strip(), ""


def parse_chat_text(text: str) -> ParseResult:
    """解析微信电脑版导出的 txt。头行之前的非空行算认不出（计入 unparsed）。"""
    markers = type_markers()
    result = ParseResult(fmt="txt")
    current: ParsedMessage | None = None
    body: list[str] = []

    def flush() -> None:
        nonlocal current, body
        if current is not None:
            content = "\n".join(body).strip()
            current.content = content
            current.message_type = classify_content(content, markers)
            result.messages.append(current)
        current, body = None, []

    for raw in text.splitlines():
        line = raw.rstrip("\r")
        m = _HEADER_RE.match(line.strip())
        if m:
            flush()
            stamp = _norm_time(m.group("date"), m.group("time"))
            if stamp is None:
                result.unparsed += 1
                continue
            sender, inline = _split_sender(m.group("rest"))
            current = ParsedMessage(sent_at=stamp, sender=sender, content="")
            body = [inline] if inline else []
            continue
        if current is None:
            if line.strip():
                result.unparsed += 1
            continue
        body.append(line)
    flush()
    return result


def _map_columns(fieldnames: list[str]) -> dict[str, str]:
    """把 CSV 实际表头映射到标准字段名。"""
    out: dict[str, str] = {}
    lowered = {str(f).strip().lower(): str(f) for f in fieldnames if f is not None}
    for key, aliases in _CSV_ALIASES.items():
        for alias in aliases:
            if alias.lower() in lowered:
                out[key] = lowered[alias.lower()]
                break
    return out


def parse_chat_csv(text: str) -> ParseResult:
    """解析约定表头的 CSV。缺「时间」或「内容」列直接抛 ValueError（中文原因）。"""
    result = ParseResult(fmt="csv")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return result
    colmap = _map_columns(list(reader.fieldnames))
    if "sent_at" not in colmap or "content" not in colmap:
        raise ValueError(
            "CSV 缺少「时间」或「内容」列。表头需含：时间、发送人、内容；可选：类型、附件。")
    markers = type_markers()
    for row in reader:
        stamp_raw = str(row.get(colmap["sent_at"]) or "").strip()
        m = _STAMP_RE.match(stamp_raw)
        stamp = _norm_time(m.group("date"), m.group("time")) if m else None
        if stamp is None:
            result.unparsed += 1
            continue
        content = str(row.get(colmap["content"]) or "").strip()
        sender = str(row.get(colmap.get("sender", ""), "") or "").strip()
        mtype = str(row.get(colmap.get("message_type", ""), "") or "").strip().lower()
        attach = str(row.get(colmap.get("attachment_path", ""), "") or "").strip()
        result.messages.append(ParsedMessage(
            sent_at=stamp, sender=sender, content=content,
            message_type=mtype or classify_content(content, markers),
            attachment_path=attach))
    return result


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


# ---------------------------------------------------------------- 入库

def import_chat_file(conn: sqlite3.Connection, path: str | Path, *,
                     customer: str, customer_id: int | None = None,
                     order_id: int | None = None) -> ChatImportResult:
    """把一份聊天导出文件归到某客户（可再归到某单号）名下。幂等：同一份文件再导一次 added=0。"""
    p = Path(path)
    customer = (customer or "").strip()
    if not customer:
        return ChatImportResult(False, message="先选一个客户，聊天记录要归到客户名下。")
    if not p.is_file():
        return ChatImportResult(False, message=f"找不到文件：{p}")
    try:
        data = p.read_bytes()
    except OSError as exc:
        return ChatImportResult(False, message=f"读不了这个文件：{exc}")

    text = _decode(data)
    try:
        parsed = parse_chat_csv(text) if p.suffix.lower() == ".csv" else parse_chat_text(text)
    except ValueError as exc:
        return ChatImportResult(False, message=str(exc))

    if not parsed.messages:
        return ChatImportResult(
            False, unparsed=parsed.unparsed,
            message=(f"{p.name}：没读出任何一条消息（{parsed.unparsed} 行认不出格式）。"
                     "txt 每条要以「日期 时间 发送人」开头，CSV 表头要有时间、发送人、内容。"))

    if customer_id is None:
        try:
            from bll.sources.store import find_customer

            found = find_customer(conn, customer)
            customer_id = found.id if found else None
        except dbapi.Error:
            customer_id = None

    # 幂等键带客户名：同一份导出文件归给两个客户是两回事（群聊里两家都在），
    # 同一客户重复导才算重复
    digest = hashlib.sha256(data).hexdigest()[:16]
    added = skipped = rebound = 0
    for i, m in enumerate(parsed.messages):
        ref = f"{digest}:{customer}:{i}"
        cur = conn.execute(
            "INSERT OR IGNORE INTO chat_messages(customer_id, order_id, customer, sender,"
            " message_type, content, attachment_path, sent_at, source, source_ref)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)",
            (customer_id, order_id, customer, m.sender, m.message_type or "text", m.content,
             m.attachment_path, m.sent_at, f"import_{parsed.fmt}", ref))
        if cur.rowcount:
            added += 1
            continue
        skipped += 1
        # 之前没带单号导过、这次带了单号再导：把旧记录补挂到单号上（不重复插）
        if order_id is not None:
            rebound += int(conn.execute(
                "UPDATE chat_messages SET order_id = ? WHERE source_ref = ? AND order_id IS NULL",
                (order_id, ref)).rowcount or 0)
    conn.commit()

    if added:
        bits = [f"{p.name}：已归入「{customer}」名下 {added} 条"]
        if skipped:
            bits.append(f"跳过已导入过的 {skipped} 条")
    else:
        bits = [f"{p.name}：这份文件之前已经导入过「{customer}」名下，没有新增（{skipped} 条都已存在）"]
    if rebound:
        bits.append(f"其中 {rebound} 条已有记录补挂到了当前合同号")
    if parsed.unparsed:
        bits.append(f"另有 {parsed.unparsed} 行认不出格式，没有入库")
    return ChatImportResult(True, added=added, skipped=skipped, unparsed=parsed.unparsed,
                            message="，".join(bits) + "。")


def add_message(conn: sqlite3.Connection, *, customer: str, sender: str, content: str,
                sent_at: str, message_type: str = "text", attachment_path: str = "",
                customer_id: int | None = None, order_id: int | None = None,
                source: str = "manual") -> int:
    """手工记一条（非导入通道；无 source_ref，不参与去重）。

    **聊天附件本期没有上云（2026-09-12 拍板，写在这里免得以为已经做了）**：
    `attachment_path` 是一条本机路径，不是 `files` 表里的一行，因此走不到
    `blobs.upload_file`——后果是这些截图/语音只在这台机器上有，换台机器打不开、AI 也读不到。
    要做的话得给 `chat_messages` 加列（存 file_id 或 oss_key），而共库上 `erpf_app`
    **没有 ALTER 权限**，必须先请管理员执行 DDL，所以不在这一轮里。
    """
    customer = (customer or "").strip()
    if not customer:
        raise ValueError("客户名不能为空")
    cur = conn.execute(
        "INSERT INTO chat_messages(customer_id, order_id, customer, sender, message_type,"
        " content, attachment_path, sent_at, source, source_ref) VALUES(?,?,?,?,?,?,?,?,?,'')",
        (customer_id, order_id, customer, (sender or "").strip(), message_type or "text",
         content or "", attachment_path or "", sent_at or "", source))
    conn.commit()
    return int(cur.lastrowid)


def _where(names: list[str], order_id: int | None, filters=None) -> tuple[str, list]:
    """三种维度的 WHERE：客户名单 / 单号 / 全局检索条件（LedgerFilter，2026-09-05）。

    给了 filters 就以它为准：客户（精确名单或包含匹配）、单号集合、任务单条件经
    task_sheets 反查 order_id，日期 = 发送时间。
    """
    conds: list[str] = []
    params: list = []
    if filters is not None:
        f = filters
        if f.customer_names:
            conds.append(f"customer IN ({','.join('?' * len(f.customer_names))})")
            params += list(f.customer_names)
        elif f.customer:
            conds.append("customer LIKE ?")
            params.append(f"%{f.customer}%")
        if f.order_ids is not None:
            if f.order_ids:
                conds.append(f"order_id IN ({','.join('?' * len(f.order_ids))})")
                params += list(f.order_ids)
            else:
                conds.append("0 = 1")
        if f.has_sheet_conds():
            sheet_where, sheet_params = f.sheet_only_where()
            conds.append(f"order_id IN (SELECT DISTINCT order_id FROM task_sheets {sheet_where}"
                         " AND order_id IS NOT NULL)")
            params += sheet_params
        if f.date_from:
            conds.append("sent_at >= ?")
            params.append(f.date_from)
        if f.date_to:
            conds.append("sent_at <= ?")
            params.append(f.date_to + " 23:59:59")
    elif order_id is not None:
        conds.append("order_id = ?")
        params.append(int(order_id))
    else:
        clean = [n for n in (names or []) if n and n.strip()]
        if clean:
            conds.append(f"customer IN ({','.join('?' * len(clean))})")
            params += clean
    return (f" WHERE {' AND '.join(conds)}" if conds else ""), params


def list_messages(conn: sqlite3.Connection, names: list[str], *,
                  limit: int = 50, order_id: int | None = None, filters=None) -> list[dict]:
    """最近 N 条，**按时间倒序**（页面自己倒过来画成最新在底部）。names 为空 = 全部客户。"""
    where, params = _where(names, order_id, filters)
    rows = conn.execute(
        "SELECT id, customer_id, order_id, customer, sender, message_type, content,"
        f" attachment_path, sent_at, source FROM chat_messages{where}"
        " ORDER BY sent_at DESC, id DESC LIMIT ?", [*params, max(1, int(limit))])
    return [dict(r) for r in rows]


def count_messages(conn: sqlite3.Connection, names: list[str], *,
                   order_id: int | None = None, filters=None) -> int:
    where, params = _where(names, order_id, filters)
    return int(conn.execute(f"SELECT COUNT(*) AS n FROM chat_messages{where}", params)
               .fetchone()["n"])
