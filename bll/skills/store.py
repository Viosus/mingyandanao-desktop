"""skill_entries 的唯一写入口（AI 工具与词典页共用，SQL 不许散到别处）。

范式照 `bll/remarks/library.py`：函数返回 (是否变更, 中文人话)，重复不重插只计数。
状态口径（与话术库同一套三态，不新造）：

- ``pending``    AI 提议的、或人在界面上新加的——**不进提示词**；
- ``confirmed``  维护模式会话（或词典页的人）确认过——进提示词，开始约束 AI；
- 删除就是删除，没有「停用」状态：规矩要么算数要么不存在，半死不活最误事。

`severity` 三级：``must``（铁律，违反就是错）/ ``should``（该这么做）/
``hint``（提示）。词表放 `config/skills.example.yaml`，每次现读（铁律 4）。
"""

from __future__ import annotations

import sqlite3

from bll.workflow.stages import STAGE_ORDER, STAGE_TITLES

#: 合法阶段 = 五个业务阶段 + global（全阶段通用）。名册只有 stages.py 一份。
VALID_STAGES = (*STAGE_ORDER, "global")

STAGE_ZH = {**STAGE_TITLES, "global": "全阶段通用"}

STATUS_ZH = {"pending": "待确认", "confirmed": "已确认"}
SEVERITY_ZH = {"must": "铁律", "should": "应当", "hint": "提示"}


def _stage_or_error(stage: str) -> tuple[str, str]:
    stage = (stage or "global").strip() or "global"
    if stage not in VALID_STAGES:
        names = "、".join(f"{k}（{STAGE_ZH[k]}）" for k in VALID_STAGES)
        return "", f"「{stage}」不是有效的阶段。可用的是:{names}"
    return stage, ""


def add_entry(conn: sqlite3.Connection, stage: str, category: str, title: str,
              body: str, *, severity: str = "hint", status: str = "pending",
              source_ref: str = "") -> tuple[bool, str]:
    """新增一条规矩。重复（同阶段同标题）不重插，出现次数 +1。

    `status` 只在**人工路径**（种子导入、词典页）允许传 'confirmed'；
    AI 工具一律走缺省 'pending'——这一层不做会话模式判定，那是
    chat_service 权限闸门的事，这里只管数据。
    """
    stage, err = _stage_or_error(stage)
    if err:
        return False, err
    title = (title or "").strip()
    body = (body or "").strip()
    if not title:
        return False, "规矩得有个标题（一句话说清是什么事）。"
    if not body:
        return False, "规矩的正文是空的——没有内容的规矩约束不了任何人。"
    if severity not in SEVERITY_ZH:
        return False, f"级别只能是 must / should / hint,收到的是「{severity}」。"
    if status not in STATUS_ZH:
        status = "pending"
    downgraded = False
    if status == "confirmed":
        # 直接存成已确认 = 连审核一起做了，要「审核确认」权限；没有就降成待确认的提议（2026-09-29）
        from bll.auth import caps

        if not caps.has(caps.KB_REVIEW):
            status, downgraded = "pending", True

    dup = conn.execute(
        "SELECT id, seen_count FROM skill_entries WHERE stage = ? AND title = ?",
        (stage, title)).fetchone()
    if dup is not None:
        conn.execute(
            "UPDATE skill_entries SET seen_count = seen_count + 1,"
            " updated_at = datetime('now', '+8 hours') WHERE id = ?", (dup["id"],))
        conn.commit()
        return False, (f"这条规矩已经有了(编号 {dup['id']}),"
                       f"出现次数记到 {int(dup['seen_count'] or 0) + 1}——"
                       "同一个问题反复出现,正说明这条规矩重要。")

    cur = conn.execute(
        "INSERT INTO skill_entries(stage, category, title, body, status, severity,"
        " source_ref) VALUES(?,?,?,?,?,?,?)",
        (stage, (category or "").strip(), title, body, status, severity, source_ref))
    conn.commit()
    said = (f"已记下「{STAGE_ZH[stage]}」的规矩(编号 {cur.lastrowid},"
            f"状态:{STATUS_ZH[status]})")
    if downgraded:
        said += "。没有「审核确认」权限,已作为待确认的提议记下"
    if status == "pending":
        said += "。要在维护模式对话里确认之后,才会真正开始约束 AI。"
    return True, said


def list_entries(conn: sqlite3.Connection, *, stage: str = "", status: str = "",
                 keyword: str = "", limit: int = 200) -> list[dict]:
    sql = "SELECT * FROM skill_entries WHERE 1=1"
    params: list = []
    if stage:
        sql += " AND stage = ?"
        params.append(stage)
    if status:
        sql += " AND status = ?"
        params.append(status)
    if keyword:
        sql += " AND (title LIKE ? OR body LIKE ? OR category LIKE ?)"
        params += [f"%{keyword}%"] * 3
    # 待确认排最前（照话术库页的排序惯例），其次新的在前
    sql += (" ORDER BY CASE status WHEN 'pending' THEN 0 ELSE 1 END,"
            " id DESC LIMIT ?")
    params.append(max(1, limit))
    return [dict(r) for r in conn.execute(sql, params)]


def confirm_entries(conn: sqlite3.Connection, ids: list[int]) -> str:
    """待确认 → 已确认。要「审核确认」权限（2026-09-29，`bll/auth/caps.py`）。"""
    from bll.auth import caps

    if not ids:
        return "没有选中任何规矩。"
    ok, why = caps.check(caps.KB_REVIEW)
    if not ok:
        return f"{why}，规矩没有确认。"
    conn.executemany(
        "UPDATE skill_entries SET status = 'confirmed',"
        " confirmed_at = datetime('now', '+8 hours'),"
        " updated_at = datetime('now', '+8 hours') WHERE id = ?",
        [(i,) for i in ids])
    conn.commit()
    return f"已确认 {len(ids)} 条规矩,下一轮对话开始生效。"


def update_entry(conn: sqlite3.Connection, entry_id: int, *, title: str = "",
                 body: str = "", category: str = "", severity: str = "",
                 stage: str = "") -> tuple[bool, str]:
    """改一条规矩。只改给到的字段;改完**退回 pending**——改过的内容没人看过，
    不能顶着「已确认」的名义继续约束 AI（与话术库「人工确认后转正」同理）。
    """
    from bll.auth import caps

    ok, why = caps.check(caps.RULES_EDIT)       # 要「维护 AI 规则」权限（2026-09-29）
    if not ok:
        return False, f"{why}，规矩没有改。"
    row = conn.execute("SELECT id FROM skill_entries WHERE id = ?",
                       (entry_id,)).fetchone()
    if row is None:
        return False, f"没有编号为 {entry_id} 的规矩。"
    sets, params = [], []
    if title.strip():
        sets.append("title = ?")
        params.append(title.strip())
    if body.strip():
        sets.append("body = ?")
        params.append(body.strip())
    if category.strip():
        sets.append("category = ?")
        params.append(category.strip())
    if severity:
        if severity not in SEVERITY_ZH:
            return False, f"级别只能是 must / should / hint,收到的是「{severity}」。"
        sets.append("severity = ?")
        params.append(severity)
    if stage:
        stage, err = _stage_or_error(stage)
        if err:
            return False, err
        sets.append("stage = ?")
        params.append(stage)
    if not sets:
        return False, "没有给出任何要改的内容。"
    sets.append("status = 'pending'")
    sets.append("updated_at = datetime('now', '+8 hours')")
    params.append(entry_id)
    conn.execute(f"UPDATE skill_entries SET {', '.join(sets)} WHERE id = ?", params)
    conn.commit()
    return True, (f"已修改规矩 {entry_id},并退回「待确认」——"
                  "改过的内容要重新确认才会生效。")


def delete_entries(conn: sqlite3.Connection, ids: list[int]) -> str:
    """删规矩。要「维护 AI 规则」权限（2026-09-29）。"""
    from bll.auth import caps

    if not ids:
        return "没有选中任何规矩。"
    ok, why = caps.check(caps.RULES_EDIT)
    if not ok:
        return f"{why}，规矩没有删。"
    conn.executemany("DELETE FROM skill_entries WHERE id = ?", [(i,) for i in ids])
    conn.commit()
    return f"已删除 {len(ids)} 条规矩。"


def confirmed_for_prompt(conn: sqlite3.Connection, stage: str) -> list[dict]:
    """给提示词用的条目：global 恒取,再取当前阶段;只取 confirmed（口径 2）。

    `stage` 传 "all" 时取全部阶段（维护模式会话要看全册才好改）。
    """
    if stage == "all":
        sql = ("SELECT * FROM skill_entries WHERE status = 'confirmed'"
               " ORDER BY stage, category, id")
        params: tuple = ()
    else:
        sql = ("SELECT * FROM skill_entries WHERE status = 'confirmed'"
               " AND stage IN ('global', ?) ORDER BY stage, category, id")
        params = (stage,)
    return [dict(r) for r in conn.execute(sql, params)]
