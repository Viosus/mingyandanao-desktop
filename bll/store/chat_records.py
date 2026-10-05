"""客户沟通记录的存取（2026-09-04 建；接单页「沟通记录」页签那一路）。

定位
----
客户公司此前没有一个地方管客户的聊天记录、图纸、料单（用户原话）。ERPF 自己**不采集微信**——微信侧
归兄弟项目（明言大脑 / 小程序，见 docs/工厂考察答案_修改需求映射.md ⑤-B1）。

现在谁在用（2026-10-04 卡顿与瘦身第五波核过）：
- 明言AI 的「记沟通要点」（`bll/ai/tools._add_chat_note` → `add_message`，时间先过 `normalize_stamp`）；
- 明言AI 的「归到合同号」（`bll/store/order_ops.bind_chat_messages`，直接改表）；
- `bll/store/customer_overview.chat_part` → `list_messages` / `count_messages`（资源页概况里那一段沟通记录）。
  **D2 之后生产路径已经不走它**：资源页三处 `build_overview` 都传 `include_chat=False`，只剩用例在走；
  `chat_part` 不归这一路删（交接在第五波的报告里），它删了之后这两个与 `_where` 也就跟着没人调了；
- 若依 CRM 跟进记录的只读镜像（`bll/erp_link/follow_ups.py`，自己写表，`source='crm_follow_up'`）。

**导入聊天记录那一整条 2026-10-04 删了**：「导入聊天记录」与沟通记录页签 2026-09-08 起就不在任何布局里
（D2 当天连页面上那个页签一起删了），`import_chat_file` / `parse_chat_text` / `parse_chat_csv` 与它们独用的
小件（txt 两种行形态、CSV 表头别名、utf-8 / gb18030 两试、幂等键）从此只剩用例在调；`MESSAGE_TYPE_ZH`
一处都没人用。要重新接「导入聊天记录」，从 git 历史里取（最后一版在 2026-10-04 之前）。

口径
----
- 表 `chat_messages`（bll/store/db.py）：一条消息一行。`customer` 存客户名文本
  （与 orders.customer 同口径，按名字关联）；`customer_id` 对得上客户档案才填。
- 标记词表现读 config/app.yaml 的 `workbench.chat_import.type_markers`（铁律 4），配置缺失回落代码里的缺省。
  **它是给导入用的**：导入删了之后，按标记分类的 `classify_content` 跟着删了；读词表的 `type_markers`
  （连同 `_DEFAULT_MARKERS`）只因为随包模板里还印着那一格才留着（`tests/test_config_templates_all_read.py`
  要求模板里每一格都有程序读，而模板不归这一路改）——模板那一格与这两样要同一笔删，交接在第五波的报告里。
"""

from __future__ import annotations

import re
import sqlite3

from bll.config import load_app_config

#: 缺省标记词表；真值在 config/app.yaml，这里只是配置缺失时的兜底
_DEFAULT_MARKERS: dict[str, tuple[str, ...]] = {
    "image": ("[图片]", "[Image]", "[照片]"),
    "voice": ("[语音]", "[Voice]"),
    "file": ("[文件]", "[File]"),
    "video": ("[视频]", "[Video]"),
}

_STAMP_RE = re.compile(
    r"^(?P<date>\d{4}[-/.]\d{1,2}[-/.]\d{1,2})[ T](?P<time>\d{1,2}:\d{2}(?::\d{2})?)$")


# ---------------------------------------------------------------- 词表与分类

def type_markers() -> dict[str, tuple[str, ...]]:
    """正文开头标记 → 消息类型。现读配置，缺失回落缺省。"""
    try:
        cfg = ((load_app_config().get("workbench") or {}).get("chat_import") or {}
               ).get("type_markers")
    except Exception:  # noqa: BLE001 - 配置坏了回落缺省，不往外抛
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


# ---------------------------------------------------------------- 时间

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


# ---------------------------------------------------------------- 存取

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
