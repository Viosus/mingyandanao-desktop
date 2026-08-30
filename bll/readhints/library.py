"""read_hints 的唯一写入口（AI 工具与格式页共用，SQL 不散到别处）。

范式与 `bll/remarks/library.py` 同宗，但**不是逐行照抄**——read_hints 的列集
不同（updated_at/confirmed_at 是 2026-08-30 后补的），且它有一个历史包袱：

⚠ **status 的建表默认值是 'confirmed'**（与话术库的 pending-first 相反，真库的
表已按此建出、改不了默认值）。所以本模块的每一条 INSERT **都显式写 status**，
绝不省参数——省了的话 AI 提议的条目会静默变成已确认、直接进读图提示词，
等于没人把关（有回归测试锁这条）。

`hint_type` 三类：``layer``（图层名模式）/ ``color``（颜色号）/ ``prefix``
（文字前缀，如「外视面」「高度（H）」）。`meaning` 是给人和 AI 看的中文含义。
"""

from __future__ import annotations

import sqlite3

HINT_TYPES = {"layer": "图层名", "color": "颜色号", "prefix": "文字前缀"}
STATUS_ZH = {"pending": "待确认", "confirmed": "已确认"}


def add_hint(conn: sqlite3.Connection, hint_type: str, pattern: str, meaning: str, *,
             scope: str = "", status: str = "pending",
             source_ref: str = "") -> tuple[bool, str]:
    """新增一条读图认知。重复（同类型同模式）不重插，出现次数 +1。

    缺 meaning 时也收（AI/survey 只知道「见过这个图层」不知道含义），
    但**恒为 pending**——没有含义的条目没资格进提示词。
    """
    hint_type = (hint_type or "layer").strip()
    if hint_type not in HINT_TYPES:
        names = "、".join(f"{k}（{v}）" for k, v in HINT_TYPES.items())
        return False, f"「{hint_type}」不是有效的类型。可用的是:{names}"
    pattern = (pattern or "").strip()
    if not pattern:
        return False, "模式是空的(图层名/颜色号/前缀总得给一个)。"
    meaning = (meaning or "").strip()
    if status not in STATUS_ZH or not meaning:
        status = "pending"

    dup = conn.execute(
        "SELECT id, seen_count FROM read_hints WHERE hint_type = ? AND pattern = ?",
        (hint_type, pattern)).fetchone()
    if dup is not None:
        conn.execute(
            "UPDATE read_hints SET seen_count = seen_count + 1,"
            " updated_at = datetime('now', 'localtime') WHERE id = ?", (dup["id"],))
        conn.commit()
        return False, (f"这条{HINT_TYPES[hint_type]}已经记过了(编号 {dup['id']}),"
                       f"出现次数记到 {int(dup['seen_count'] or 0) + 1}。")

    cur = conn.execute(
        "INSERT INTO read_hints(hint_type, pattern, meaning, scope, status,"
        " source_ref, updated_at)"
        " VALUES(?,?,?,?,?,?, datetime('now', 'localtime'))",
        (hint_type, pattern, meaning, (scope or "").strip(), status, source_ref))
    conn.commit()
    said = f"已记下{HINT_TYPES[hint_type]}「{pattern}」(编号 {cur.lastrowid}"
    if status == "pending":
        said += ",状态:待确认——在格式页的「读图纠错」里确认后才会用于读图)"
    else:
        said += ",已确认)"
    return True, said + "。"


def list_hints(conn: sqlite3.Connection, *, hint_type: str = "", status: str = "",
               keyword: str = "", limit: int = 300) -> list[dict]:
    sql = "SELECT * FROM read_hints WHERE 1=1"
    params: list = []
    if hint_type:
        sql += " AND hint_type = ?"
        params.append(hint_type)
    if status:
        sql += " AND status = ?"
        params.append(status)
    if keyword:
        sql += " AND (pattern LIKE ? OR meaning LIKE ?)"
        params += [f"%{keyword}%"] * 2
    sql += (" ORDER BY CASE status WHEN 'pending' THEN 0 ELSE 1 END, id DESC LIMIT ?")
    params.append(max(1, limit))
    return [dict(r) for r in conn.execute(sql, params)]


def update_hint(conn: sqlite3.Connection, hint_id: int, *, meaning: str = "",
                scope: str = "") -> tuple[bool, str]:
    """改含义。**改完退回 pending**——改过的没人看过（与 skill/话术同口径）。"""
    row = conn.execute("SELECT id FROM read_hints WHERE id = ?", (hint_id,)).fetchone()
    if row is None:
        return False, f"没有编号为 {hint_id} 的条目。"
    sets, params = [], []
    if meaning.strip():
        sets.append("meaning = ?")
        params.append(meaning.strip())
    if scope.strip():
        sets.append("scope = ?")
        params.append(scope.strip())
    if not sets:
        return False, "没有给出任何要改的内容。"
    sets.append("status = 'pending'")
    sets.append("updated_at = datetime('now', 'localtime')")
    params.append(hint_id)
    conn.execute(f"UPDATE read_hints SET {', '.join(sets)} WHERE id = ?", params)
    conn.commit()
    return True, f"已修改条目 {hint_id},并退回「待确认」。"


def confirm_hints(conn: sqlite3.Connection, ids: list[int]) -> str:
    if not ids:
        return "没有选中任何条目。"
    # 没有含义的条目不许确认——确认一条「不知道是什么」毫无意义
    blank = [r[0] for r in conn.execute(
        f"SELECT id FROM read_hints WHERE id IN ({','.join('?' * len(ids))})"
        " AND TRIM(meaning) = ''", ids)]
    if blank:
        return (f"编号 {', '.join(str(b) for b in blank)} 还没有填含义,"
                "先写清这个图层/颜色/前缀是什么意思再确认。")
    conn.executemany(
        "UPDATE read_hints SET status = 'confirmed',"
        " confirmed_at = datetime('now', 'localtime'),"
        " updated_at = datetime('now', 'localtime') WHERE id = ?",
        [(i,) for i in ids])
    conn.commit()
    return f"已确认 {len(ids)} 条读图认知,下次读图开始生效。"


def delete_hints(conn: sqlite3.Connection, ids: list[int]) -> str:
    if not ids:
        return "没有选中任何条目。"
    conn.executemany("DELETE FROM read_hints WHERE id = ?", [(i,) for i in ids])
    conn.commit()
    return f"已删除 {len(ids)} 条。"


def confirmed_hints(conn: sqlite3.Connection) -> list[dict]:
    """给读图提示词用：只取 confirmed（且必然有含义,见 confirm_hints 的闸门）。"""
    return [dict(r) for r in conn.execute(
        "SELECT hint_type, pattern, meaning FROM read_hints"
        " WHERE status = 'confirmed' ORDER BY hint_type, id")]


def hints_prompt_block(conn: sqlite3.Connection) -> str:
    """把已确认的认知拼成一段中文提示词（读图/识图的 vision 调用前拼进去）。"""
    rows = confirmed_hints(conn)
    if not rows:
        return ""
    lines = ["【本厂图纸的私有约定,由人工确认】"]
    for r in rows:
        lines.append(f"{HINT_TYPES.get(r['hint_type'], r['hint_type'])}"
                     f"「{r['pattern']}」= {r['meaning']}")
    return "\n".join(lines)
