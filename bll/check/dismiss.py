"""核对发现的「忽略」（用户反馈 v0.4.1：右键错误和提醒就能有忽略选项）。

场景：有些发现是已知的、判过「不算事」的——比如客户单据本来就这么写、
现场已经口头确认过的复尺。每次核对都顶在列表最上面，真正的新问题反而被淹掉。

口径：

1. **忽略不是删除**：`check_findings.dismissed` 置 1，行还在库里、随时可恢复；
   核对页有「看已忽略」开关，忽略的东西看得见查得到（铁律 3——不许把问题藏没）。
2. **忽略要跨核对生效**：重跑核对会生成全新的 findings 行，光标记旧行的话
   一重跑又全冒出来。所以忽略同时登记一条**签名**（rule_id + where_text）进
   `check_dismissals`；`save_check_report` 落库时对着签名表把新行自动标掉。
3. 被忽略的发现**不算进**阶段角标、流水线的错误闸门与 AI 的核对报告主列表
   ——但三处都要如实带一句「另有 N 条已忽略」，不许当它们不存在。
4. **任务单出处换过一次写法**（2026-10-23，用户「合同号和任务单号都弃用，只用订单号」）：
   原先是「任务单 JX260801004.1/楼层编号 A-1」，现在是「生产任务单 JX260801004（第 12 页）/楼层编号 A-1」
   （`rules.task_sheet_label`）。老签名照逐字比对不上，所以 `apply_dismissals` 另按
   `task_where_key`（订单号 + 后半截）把老签名认回来，并补登一条新写法的签名（取消忽略时两条一起撤）。
   代价说在明处：同一单几张分单上同一条规则、同一个楼层编号的发现，老签名忽略了其中一张，就都算忽略了。
"""

from __future__ import annotations

import re
import sqlite3

_SEVERITY_ZH = {"error": "错误", "warning": "提醒", "info": "说明"}

#: 2026-10-23 之前的任务单出处：「任务单 <任务单号>」+ 可选的「/后半截」
_OLD_TASK_WHERE = re.compile(r"^任务单 (?P<no>[^/]+)(?P<tail>/.*)?$")
#: 2026-10-23 起：「生产任务单 <订单号>（第 N 页）」+ 可选的「/后半截」
_NEW_TASK_WHERE = re.compile(r"^生产任务单 (?P<no>[A-Za-z0-9]+)(?:（第 \d+ 页）)?(?P<tail>/.*)?$")


def task_where_key(where: str) -> tuple[str, str] | None:
    """一条任务单出处 → (订单号, 后半截)：新老两种写法认成同一把钥匙。认不出订单号回 None。"""
    from bll.store.order_ops import is_order_no, normalize_order_no

    text = str(where or "").strip()
    m = _NEW_TASK_WHERE.match(text) or _OLD_TASK_WHERE.match(text)
    if m is None:
        return None
    no = m.group("no").strip()
    if not is_order_no(no):
        return None
    return normalize_order_no(no), (m.group("tail") or "")


def _legacy_task_signatures(conn: sqlite3.Connection) -> list:
    """库里老写法（「任务单 …」）的忽略签名。"""
    # 模式当参数绑（2026-11-08）：SQL 里不写字面的 %——公司库上参数非空时 PyMySQL 拿 `query % args` 拼语句
    return conn.execute(
        "SELECT rule_id, where_text FROM check_dismissals WHERE where_text LIKE ?", ("任务单 %",)).fetchall()


def _apply_legacy_task_dismissals(conn: sqlite3.Connection, run_id: int) -> int:
    """按老签名把这一次新写法的任务单发现标成已忽略，并补登新写法的签名。返回标了几条。"""
    keys = set()
    for r in _legacy_task_signatures(conn):
        key = task_where_key(r["where_text"])
        if key is not None:
            keys.add((str(r["rule_id"]), key))
    if not keys:
        return 0
    # 原先写的是字面 LIKE '生产任务单 %' 又带着 run_id：公司 MySQL 上 PyMySQL 把「% '」当格式符，库里有老签名时
    # 每次重跑核对都在这里抛（2026-10-23 起）。模式改成参数（2026-11-08）
    rows = conn.execute(
        "SELECT id, rule_id, where_text FROM check_findings"
        " WHERE check_run_id = ? AND dismissed = 0 AND where_text LIKE ?",
        (run_id, "生产任务单 %")).fetchall()
    hit = [r for r in rows if (str(r["rule_id"]), task_where_key(r["where_text"])) in keys]
    for r in hit:
        conn.execute("UPDATE check_findings SET dismissed = 1 WHERE id = ?", (r["id"],))
        conn.execute(
            "INSERT INTO check_dismissals(rule_id, where_text)"
            " SELECT ?, ? WHERE NOT EXISTS("
            "   SELECT 1 FROM check_dismissals WHERE rule_id = ? AND where_text = ?)",
            (r["rule_id"], r["where_text"], r["rule_id"], r["where_text"]))
    return len(hit)


def _drop_legacy_task_signatures(conn: sqlite3.Connection, rows) -> None:
    """取消忽略时，把同一把钥匙的老写法签名一起撤掉（不撤的话下次重跑又被它标回已忽略）。"""
    keys = set()
    for r in rows:
        key = task_where_key(r["where_text"])
        if key is not None:
            keys.add((str(r["rule_id"]), key))
    if not keys:
        return
    for old in _legacy_task_signatures(conn):
        if (str(old["rule_id"]), task_where_key(old["where_text"])) in keys:
            conn.execute("DELETE FROM check_dismissals WHERE rule_id = ? AND where_text = ?",
                         (old["rule_id"], old["where_text"]))


def dismiss_findings(conn: sqlite3.Connection, ids: list[int]) -> str:
    """忽略若干条发现（按行 id），并登记签名让忽略跨核对生效。"""
    if not ids:
        return "没有选中任何发现。"
    rows = conn.execute(
        f"SELECT id, rule_id, where_text, severity FROM check_findings"
        f" WHERE id IN ({','.join('?' * len(ids))})", ids).fetchall()
    if not rows:
        return "选中的发现已经不在了。"
    for r in rows:
        conn.execute("UPDATE check_findings SET dismissed = 1 WHERE id = ?", (r["id"],))
        conn.execute(
            "INSERT INTO check_dismissals(rule_id, where_text)"
            " SELECT ?, ? WHERE NOT EXISTS("
            "   SELECT 1 FROM check_dismissals WHERE rule_id = ? AND where_text = ?)",
            (r["rule_id"], r["where_text"], r["rule_id"], r["where_text"]))
    conn.commit()
    kinds = sorted({_SEVERITY_ZH.get(r["severity"], r["severity"]) for r in rows})
    # 2026-09-28 铁律 12：只说做成了什么；「以后重跑…」「在哪儿找回」是说明与指路，删
    return f"已忽略 {len(rows)} 条{'、'.join(kinds)}。"


def restore_findings(conn: sqlite3.Connection, ids: list[int]) -> str:
    """取消忽略：行恢复显示，签名同步撤销（否则下次重跑又被自动标掉）。"""
    if not ids:
        return "没有选中任何发现。"
    rows = conn.execute(
        f"SELECT id, rule_id, where_text FROM check_findings"
        f" WHERE id IN ({','.join('?' * len(ids))})", ids).fetchall()
    for r in rows:
        conn.execute("UPDATE check_findings SET dismissed = 0 WHERE id = ?", (r["id"],))
        conn.execute("DELETE FROM check_dismissals WHERE rule_id = ? AND where_text = ?",
                     (r["rule_id"], r["where_text"]))
    _drop_legacy_task_signatures(conn, rows)
    conn.commit()
    return f"已恢复 {len(rows)} 条发现的显示。"


def apply_dismissals(conn: sqlite3.Connection, run_id: int) -> int:
    """按签名表把一次新核对里的发现自动标为已忽略。返回标了几条。

    `save_check_report` 落库后调——没有这一步，重跑核对时忽略等于白做。
    """
    cur = conn.execute(
        "UPDATE check_findings SET dismissed = 1"
        " WHERE check_run_id = ? AND dismissed = 0 AND EXISTS("
        "   SELECT 1 FROM check_dismissals d"
        "   WHERE d.rule_id = check_findings.rule_id"
        "     AND d.where_text = check_findings.where_text)", (run_id,))
    return int(cur.rowcount or 0) + _apply_legacy_task_dismissals(conn, run_id)


def dismissed_count(conn: sqlite3.Connection, run_id: int) -> int:
    return int(conn.execute(
        "SELECT COUNT(*) FROM check_findings WHERE check_run_id = ? AND dismissed = 1",
        (run_id,)).fetchone()[0])
