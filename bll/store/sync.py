"""离线写队列与重放（多机部署预留）：断网照常干活，联网自动补记。

定位
----
ERPF 现在是单机直连 SQLite。规划是「先单机，预留多机」——日后数据盘所在的机器起
FastAPI 服务，各桌面客户端连它。工厂网络不稳（车间交换机/无线经常断），所以客户端
必须能断网继续干活：写操作先在本机落地（`local_apply`），同时进 `pending_ops` 队列
（`enqueue`）；网一通就把队列逐条补记到服务端（`replay`）。

范式抄自 D:\\AnnotationApp\\desktop\\store_local.py（服务端成功即镜像 upsert；断网写
本地 + 入队；`replay_pending` 重放，服务端 `INSERT OR IGNORE` 幂等）。本模块把那套
写法改成「多种 op_type + 可注入 sender」的通用形态，队列表用 db.py 里已建好的
`pending_ops`。

调用方式（写操作的完整一轮，UI 层照此串）::

    if online:
        server.update_order_field(**payload)        # 直连服务端
    else:
        msg = sync.local_apply(conn, sync.OP_UPDATE_ORDER_FIELD, payload)   # 本机先生效
        sync.enqueue(conn, sync.OP_UPDATE_ORDER_FIELD, payload)             # 排队等补记
    ...
    result = sync.replay(conn, sender)              # 网恢复时调；界面显示 summary_zh()

口径
----
- **op_id 是幂等键**：不传则由 `(op_type + 关键字段)` 的 sha256 生成稳定 id，入队用
  `INSERT OR IGNORE`——同一操作重复入队只留一条；服务端按同一 op_id 去重，重放重复
  发送也不会写两遍。注意幂等只在「这条还在队列里」期间成立：已 drop 的操作再做一次
  是新的一次业务动作，会重新入队（同 id，队列里没有了，插得进）。
- **重试信息为什么放 payload_json 而不是加表列**：`pending_ops` 的 DDL 在 db.py 里由
  `ensure_schema` 统一管，加 `retry_count`/`last_error` 两列要动 DDL 并给老库写迁移；
  而这两个值是**客户端本地的运行时状态**（服务端根本不关心，重放时也不发给它），
  为它改共享 schema 不值当。故存进 payload_json 的保留键 `_retry_count`/`_last_error`，
  读出来时剥掉，`PendingOp.payload` 拿到的永远是干净的业务参数。日后真要建索引统计
  重试，再谈加列不迟（2026-08-27 定）。
- **达到重试上限的条目不静默删除**（铁律 3：如实呈现）：跳过、计入 `given_up`、
  留在队列里等人工处理，`summary_zh()` 会把它说出来。
- **限值不硬编码**（铁律 4）：`max_retry` 是带缺省的参数；缺省不写死在逻辑里，而是
  现读 `config/app.yaml` 的 `sync.max_retry`，配置没有才回落 `DEFAULT_MAX_RETRY`。
- **给用户看的话都是中文人话**（铁律 6）：异常类名与堆栈只进日志，返回文本里只有
  「连不上服务端，请检查网络后重试」这类说法。
- 事务：本模块每个写函数自己 commit（与 bll/ai/tools.py 的 handler 一致），调用方
  不用管事务边界。
- 分层：本模块在 bll 层，不 import ui；`local_apply` 与 tools.py 的写 handler 语义
  重叠但**有意不 import tools.py**（避免循环依赖与 UI 对话链路的耦合），自己写 SQL；
  两处的字段白名单/校验口径需同步改，见 `LOCAL_ORDER_FIELDS` 注释。
"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable

from bll import clock
from bll.config import load_app_config, load_remark_slots

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------- 常量

# 支持的操作类型：取值 = bll/ai/tools.py 里对应写工具的 name（对得上，排障时一眼认得出）
OP_UPDATE_ORDER_FIELD = "update_order_field"      # 改订单主档单个字段
OP_ADD_REMARK_TEMPLATE = "add_remark_template"    # 新话术入库（状态=待确认）
OP_CONFIRM_REMARK = "confirm_remark_template"     # 话术模板转正
OP_ADD_KB_ENTRY = "kb_add"                        # 记录库添条目

SUPPORTED_OPS: tuple[str, ...] = (
    OP_UPDATE_ORDER_FIELD, OP_ADD_REMARK_TEMPLATE, OP_CONFIRM_REMARK, OP_ADD_KB_ENTRY,
)

# 幂等键取哪些字段：只取「决定这是同一次操作」的参数，别的（如时间戳）不参与
_KEY_FIELDS: dict[str, tuple[str, ...]] = {
    OP_UPDATE_ORDER_FIELD: ("contract_no", "field", "value"),
    OP_ADD_REMARK_TEMPLATE: ("process", "text"),
    OP_CONFIRM_REMARK: ("template_id",),
    OP_ADD_KB_ENTRY: ("kind", "title", "body"),
}

_OP_ZH: dict[str, str] = {
    OP_UPDATE_ORDER_FIELD: "改订单字段",
    OP_ADD_REMARK_TEMPLATE: "新增话术",
    OP_CONFIRM_REMARK: "确认话术模板",
    OP_ADD_KB_ENTRY: "记录库添条目",
}

# payload_json 里的保留键（本地运行时状态，不发服务端）——理由见文件头
_META_RETRY = "_retry_count"
_META_ERROR = "_last_error"
_META_KEYS = (_META_RETRY, _META_ERROR)

DEFAULT_LIMIT = 100        # 一轮重放最多处理多少条（够一次同步用，别把界面卡死）
DEFAULT_MAX_RETRY = 5      # 兜底；config/app.yaml 的 sync.max_retry 优先（铁律 4）
_ERROR_MAX_CHARS = 500     # 失败原因入库截断长度（完整堆栈进日志，不进库）
_HINT_MAX_CHARS = 20       # 摘要里回显参数的截断长度

# 可离线改的订单字段白名单：与 bll/ai/tools.py 的 _ORDER_FIELDS 一致。
# 有意重复一份（不 import tools 以免循环依赖）——两边任一处放宽，另一处要跟着改。
LOCAL_ORDER_FIELDS: tuple[str, ...] = (
    "status", "order_date", "delivery_date", "project_name", "customer",
)


# ---------------------------------------------------------------- 数据结构

@dataclass(frozen=True)
class PendingOp:
    """队列里的一条待补记操作。payload 已剥掉 `_retry_count`/`_last_error` 保留键。"""

    op_id: str
    op_type: str
    payload: dict
    created_at: str
    retry_count: int = 0
    last_error: str = ""


@dataclass(frozen=True)
class ReplayResult:
    """一轮重放的结果。errors 里全是中文人话，可直接贴到界面。"""

    sent: int = 0
    failed: int = 0
    given_up: int = 0
    errors: list[str] = field(default_factory=list)

    def summary_zh(self) -> str:
        """中文人话摘要（底栏/同步页直接显示）。"""
        parts: list[str] = []
        if self.sent:
            parts.append(f"补记 {self.sent} 条")
        if self.failed:
            parts.append(f"失败 {self.failed} 条（仍在队列里，下次联网再试）")
        if self.given_up:
            parts.append(f"另有 {self.given_up} 条重试过多需人工处理（仍留在队列，请到同步页看原因）")
        if not parts:
            return "没有要补记的操作。"
        return "，".join(parts) + "。"


# ---------------------------------------------------------------- 内部工具

def _now() -> str:
    """本地时间，微秒级。

    表默认值 `datetime('now', '+8 hours')` 只到秒——同一秒入队的多条会并列，重放顺序
    就不确定了。这里显式写微秒（格式仍是 `YYYY-MM-DD HH:MM:SS.ffffff`，与表默认值同序）。
    """
    return clock.now().isoformat(sep=" ", timespec="microseconds")


def _canonical(obj: dict) -> str:
    """稳定 JSON 串：键排序 + 不转义中文（同参数每次得到同一串，哈希才稳）。"""
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str)


def _loads(text: str) -> dict:
    """宽容读 payload_json：坏数据不炸队列，当空 payload 处理并记日志。"""
    try:
        value = json.loads(text or "{}")
    except (TypeError, ValueError):
        _log.warning("pending_ops.payload_json 不是合法 JSON，按空 payload 处理：%r", text)
        return {}
    return value if isinstance(value, dict) else {}


def _strip_meta(payload: dict) -> dict:
    return {k: v for k, v in payload.items() if k not in _META_KEYS}


def _truncate(text: str, limit: int) -> str:
    text = str(text)
    return text if len(text) <= limit else text[:limit] + "…"


def _row_to_op(row: sqlite3.Row) -> PendingOp:
    raw = _loads(row["payload_json"])
    return PendingOp(
        op_id=row["op_id"],
        op_type=row["op_type"],
        payload=_strip_meta(raw),
        created_at=row["created_at"],
        retry_count=int(raw.get(_META_RETRY) or 0),
        last_error=str(raw.get(_META_ERROR) or ""),
    )


def _op_label(op: PendingOp) -> str:
    """一条操作的中文标识（写进 errors 给用户看，带关键参数回显）。"""
    zh = _OP_ZH.get(op.op_type, f"操作 {op.op_type}")
    hint = ""
    for key in ("contract_no", "title", "text", "template_id"):
        value = op.payload.get(key)
        if value not in (None, ""):
            hint = _truncate(value, _HINT_MAX_CHARS)
            break
    return f"{zh}「{hint}」" if hint else zh


def _human_error(exc: BaseException) -> str:
    """异常 → 中文人话（铁律 6：类名/堆栈只进日志）。"""
    if isinstance(exc, (ConnectionError, TimeoutError)):
        return "连不上服务端，请检查网络后重试"
    if isinstance(exc, OSError):
        return "网络不通或磁盘不可用，请稍后重试"
    text = str(exc).strip()
    return _truncate(text, _ERROR_MAX_CHARS) if text else "未知原因（详情见日志）"


# ---------------------------------------------------------------- 队列

def make_op_id(op_type: str, payload: dict) -> str:
    """由 (op_type + 关键字段) 算稳定幂等 id：`<op_type>-<sha256 前 24 位>`。

    带上 op_type 前缀是为了排障时肉眼能认出这条是什么操作（纯哈希看不出）。
    未登记关键字段的 op_type（日后新增的）退化为「整个 payload 参与哈希」。
    """
    fields = _KEY_FIELDS.get(op_type)
    key = {k: payload.get(k) for k in fields} if fields else _strip_meta(payload)
    digest = hashlib.sha256(f"{op_type}|{_canonical(key)}".encode("utf-8")).hexdigest()
    return f"{op_type}-{digest[:24]}"


def enqueue(conn: sqlite3.Connection, op_type: str, payload: dict, *,
            op_id: str | None = None) -> str:
    """把一次写操作入队等补记。返回 op_id（幂等键）。

    同 op_id 重复入队用 `INSERT OR IGNORE` 忽略——断网时用户连点两下不会排出两条。
    """
    body = _strip_meta(dict(payload or {}))
    oid = str(op_id).strip() if op_id else make_op_id(op_type, body)
    conn.execute(
        "INSERT OR IGNORE INTO pending_ops(op_id, op_type, payload_json, created_at)"
        " VALUES(?,?,?,?)",
        (oid, op_type, _canonical(body), _now()),
    )
    conn.commit()
    return oid


def list_pending(conn: sqlite3.Connection, *, limit: int = DEFAULT_LIMIT) -> list[PendingOp]:
    """待补记操作，按入队时间升序（同刻按插入次序）——补记顺序 = 用户操作顺序。"""
    # 同刻并列按 op_id 定序（原先用 rowid，MySQL 没有；_now() 已是微秒级，实际极少并列）
    rows = conn.execute(
        "SELECT op_id, op_type, payload_json, created_at FROM pending_ops"
        " ORDER BY created_at, op_id LIMIT ?",
        (int(limit),),
    ).fetchall()
    return [_row_to_op(r) for r in rows]


def pending_count(conn: sqlite3.Connection) -> int:
    """队列里还剩几条（底栏「待补记 N 条」用）。"""
    return int(conn.execute("SELECT COUNT(1) AS n FROM pending_ops").fetchone()["n"])


def mark_failed(conn: sqlite3.Connection, op_id: str, error: str) -> None:
    """重放失败：retry_count +1、记下最后一次原因（都写回 payload_json）。条目仍留队列。"""
    row = conn.execute(
        "SELECT payload_json FROM pending_ops WHERE op_id = ?", (op_id,)
    ).fetchone()
    if row is None:
        _log.info("mark_failed：队列里没有 op_id=%s（可能已补记成功），跳过", op_id)
        return
    raw = _loads(row["payload_json"])
    raw[_META_RETRY] = int(raw.get(_META_RETRY) or 0) + 1
    raw[_META_ERROR] = _truncate(str(error or ""), _ERROR_MAX_CHARS)
    conn.execute(
        "UPDATE pending_ops SET payload_json = ? WHERE op_id = ?", (_canonical(raw), op_id)
    )
    conn.commit()


def drop(conn: sqlite3.Connection, op_id: str) -> None:
    """补记成功后出队（只在服务端确认成功后调）。"""
    conn.execute("DELETE FROM pending_ops WHERE op_id = ?", (op_id,))
    conn.commit()


def resolve_max_retry(max_retry: int | None = None) -> int:
    """重试上限：显式传参优先，否则现读 `config/app.yaml` 的 `sync.max_retry`，再回落常量。

    传 0 会让所有条目一上来就「放弃」，没有意义，故最小取 1。
    """
    if max_retry is not None:
        return max(1, int(max_retry))
    value = None
    try:
        value = (load_app_config().get("sync") or {}).get("max_retry")
    except Exception:  # 配置坏了不该拖垮补记，回落缺省并记日志
        _log.warning("读 config/app.yaml 的 sync.max_retry 失败，回落缺省 %d", DEFAULT_MAX_RETRY,
                     exc_info=True)
    try:
        return max(1, int(value)) if value is not None else DEFAULT_MAX_RETRY
    except (TypeError, ValueError):
        _log.warning("config 里 sync.max_retry=%r 不是整数，回落缺省 %d", value, DEFAULT_MAX_RETRY)
        return DEFAULT_MAX_RETRY


def replay(conn: sqlite3.Connection, sender: Callable[[PendingOp], None], *,
           limit: int = DEFAULT_LIMIT, max_retry: int | None = None) -> ReplayResult:
    """把队列逐条补记到服务端。

    `sender(op)` 负责真正发送（日后是 FastAPI 客户端；测试注入假实现）：正常返回 = 成功，
    抛异常 = 失败。成功即 `drop` 出队；失败 `mark_failed` 留队列下次再试；`retry_count`
    已达 `max_retry` 的**跳过、不调 sender、也不删除**，计入 `given_up` 等人工处理
    （铁律 3：不静默丢用户的操作）。

    注：放弃的条目仍占 `limit` 名额，人工处理页可用 `list_pending` 按 retry_count 过滤。
    """
    cap = resolve_max_retry(max_retry)
    sent = failed = given_up = 0
    errors: list[str] = []
    for op in list_pending(conn, limit=limit):
        if op.retry_count >= cap:
            given_up += 1
            reason = f"（上次原因：{op.last_error}）" if op.last_error else ""
            errors.append(
                f"{_op_label(op)}：已重试 {op.retry_count} 次仍不成功，暂停重试，请人工处理{reason}"
            )
            continue
        try:
            sender(op)
        except Exception as exc:  # 单条失败不影响后面的条目
            _log.exception("补记失败 op_id=%s op_type=%s", op.op_id, op.op_type)
            reason = _human_error(exc)
            mark_failed(conn, op.op_id, reason)
            failed += 1
            errors.append(f"{_op_label(op)}：补记失败（{reason}）")
            continue
        drop(conn, op.op_id)
        sent += 1
    return ReplayResult(sent=sent, failed=failed, given_up=given_up, errors=errors)


# ---------------------------------------------------------------- 断网时的本地落地

def _local_update_order_field(conn: sqlite3.Connection, payload: dict) -> str:
    contract_no = str(payload.get("contract_no") or "").strip()
    fld = str(payload.get("field") or "").strip()
    value = str(payload.get("value") or "").strip()
    if not contract_no or not fld:
        return "参数缺失：合同号与字段名都必填"
    if fld not in LOCAL_ORDER_FIELDS:
        return f"字段「{fld}」不允许改（可改：{'、'.join(LOCAL_ORDER_FIELDS)}）"
    from bll.store.order_ops import validate_order_field

    why = validate_order_field(fld, value)      # 与 tools.py 同一套校验（2026-09-04）
    if why:
        return why
    row = conn.execute("SELECT id FROM orders WHERE contract_no = ?", (contract_no,)).fetchone()
    if row is None:
        return f"没有找到合同号为 {contract_no} 的订单"
    # 字段名来自上面的白名单，不是用户输入直拼——参数值仍走占位符
    conn.execute(
        f"UPDATE orders SET {fld} = ?, updated_at = datetime('now', '+8 hours') WHERE id = ?",
        (value, int(row["id"])),
    )
    conn.commit()
    return f"订单 {contract_no} 的 {fld} 已改为「{value}」（本机已生效，联网后随队列补记）"


def _local_add_remark_template(conn: sqlite3.Connection, payload: dict) -> str:
    process = str(payload.get("process") or "").strip()
    text = str(payload.get("text") or "").strip()
    if not text:
        return "参数缺失：话术正文必填"
    # 工序名册现读 config（铁律 4）；名册读不到就不拦，免得断网时配置缺失把活卡死
    known = set((load_remark_slots().get("process_aliases") or {}).values())
    if process and known and process not in known:
        return f"工序「{process}」不在工序名册里（可用：{'、'.join(sorted(known))}）"
    dup = conn.execute(
        "SELECT id FROM remark_templates WHERE process = ? AND text = ?", (process, text)
    ).fetchone()
    if dup is not None:
        conn.execute(
            "UPDATE remark_templates SET seen_count = seen_count + 1,"
            " updated_at = datetime('now', '+8 hours') WHERE id = ?",
            (int(dup["id"]),),
        )
        conn.commit()
        return f"话术已存在（id={dup['id']}），出现次数 +1（本机已生效，联网后随队列补记）"
    cur = conn.execute(
        "INSERT INTO remark_templates(process, text, status) VALUES(?,?, 'pending')",
        (process, text),
    )
    conn.commit()
    return f"已入话术库（id={cur.lastrowid}，状态：待确认；本机已生效，联网后随队列补记）"


def _local_confirm_remark(conn: sqlite3.Connection, payload: dict) -> str:
    raw = payload.get("template_id")
    try:
        tid = int(raw)
    except (TypeError, ValueError):
        return "参数缺失：话术模板 id（整数）"
    row = conn.execute(
        "SELECT id, status FROM remark_templates WHERE id = ?", (tid,)
    ).fetchone()
    if row is None:
        return f"没有找到话术模板 id={tid}"
    conn.execute(
        "UPDATE remark_templates SET status = 'confirmed',"
        " updated_at = datetime('now', '+8 hours') WHERE id = ?",
        (tid,),
    )
    conn.commit()
    return f"话术模板 id={tid} 已确认（{row['status']} → confirmed；本机已生效，联网后随队列补记）"


def _local_add_kb_entry(conn: sqlite3.Connection, payload: dict) -> str:
    kind = str(payload.get("kind") or "note").strip()
    title = str(payload.get("title") or "").strip()
    body = str(payload.get("body") or "").strip()
    if not title or not body:
        return "参数缺失：标题与正文都必填"
    if kind not in ("note", "action"):
        return "条目类型只能是 note（知识条目）或 action（常用功能）"
    cur = conn.execute(
        "INSERT INTO kb_entries(kind, title, body) VALUES(?,?,?)", (kind, title, body)
    )
    conn.commit()
    return f"已记入记录库（条目 id={cur.lastrowid}；本机已生效，联网后随队列补记）"


_LOCAL_APPLIERS: dict[str, Callable[[sqlite3.Connection, dict], str]] = {
    OP_UPDATE_ORDER_FIELD: _local_update_order_field,
    OP_ADD_REMARK_TEMPLATE: _local_add_remark_template,
    OP_CONFIRM_REMARK: _local_confirm_remark,
    OP_ADD_KB_ENTRY: _local_add_kb_entry,
}


def local_apply(conn: sqlite3.Connection, op_type: str, payload: dict) -> str:
    """断网时把一次写操作**先落到本机库**，返回中文结果（不抛异常，参数不合规如实说）。

    与 `enqueue` 配对使用：本机先生效，用户接着干活；联网后 `replay` 把同一 payload
    补到服务端（服务端按 op_id 幂等，不会写两遍）。

    不支持的 op_type 只返回中文说明——断网时弹异常没意义，界面照原样显示这句话即可。
    """
    handler = _LOCAL_APPLIERS.get(op_type)
    if handler is None:
        return f"不支持离线执行的操作类型「{op_type}」：本机无法先行落地，请联网后重试"
    return handler(conn, dict(payload or {}))
