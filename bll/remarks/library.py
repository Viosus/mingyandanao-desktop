"""话术库的公共写入口（新增 / 确认 / 删除）。

为什么从 `bll/ai/tools.py` 提出来（2026-08-29，用户反馈第 1 条）：
词典页要给话术库补一个「新增」按钮，而那套逻辑（查重 + 计数 + 工序名册校验）
原先只长在 AI 工具里。页面直接 import `bll.ai.tools` 是把「界面 → AI 工具」
这条反向依赖坐实，改一次工具签名就会牵连页面。所以逻辑放这里，
AI 工具与词典页**各自调同一个函数**，口径只有一份。

status 口径（沿用 `bll/remarks/seed.py` 的三态，不新造）：
- `seed`      从真实生产任务单播种进来的，ERP 已经放行过；
- `pending`   AI 提议的、或人在界面上新加的，**等运营部确认**；
- `confirmed` 人工确认过，可放心引用。

新加的一律 `pending`——哪怕是人自己敲的，也走一遍确认，
免得手滑打错的话术直接被当成标准话术引用出去。
"""

from __future__ import annotations

import sqlite3

from bll.config import load_remark_slots


def known_processes() -> list[str]:
    """工序名册（归一后的标准名）。每次现读配置，改完即生效（铁律 4）。"""
    aliases = load_remark_slots().get("process_aliases") or {}
    return sorted(set(aliases.values()))


def add_template(conn: sqlite3.Connection, process: str, text: str, *,
                 source_ref: str = "") -> tuple[bool, str]:
    """新增一条话术。返回 (是否新建, 中文人话)。

    重复不报错也不重插：命中同样的 (工序, 正文) 就把出现次数 +1
    ——同一句话在多份单据里出现过，本来就该计数而不是存两条。
    """
    process = str(process or "").strip()
    text = str(text or "").strip()
    if not text:
        return False, "话术正文是空的，没法入库。"
    if process and process not in known_processes():
        return False, (f"「{process}」不在工序名册里。可用的是："
                       + "、".join(known_processes()))

    dup = conn.execute(
        "SELECT id, seen_count FROM remark_templates WHERE process = ? AND text = ?",
        (process, text)).fetchone()
    if dup is not None:
        conn.execute(
            "UPDATE remark_templates SET seen_count = seen_count + 1,"
            " updated_at = datetime('now', '+8 hours') WHERE id = ?", (dup["id"],))
        conn.commit()
        return False, (f"这条话术库里已经有了（编号 {dup['id']}），"
                       f"出现次数记到 {int(dup['seen_count'] or 0) + 1}。")

    cur = conn.execute(
        "INSERT INTO remark_templates(process, text, status, source_ref)"
        " VALUES(?,?,'pending',?)", (process, text, source_ref))
    conn.commit()
    where = f"「{process}」" if process else "全局说明行"
    return True, f"已新增{where}话术（编号 {cur.lastrowid}，状态：待确认）。"


def confirm_templates(conn: sqlite3.Connection, ids: list[int]) -> str:
    """待确认 → 已确认。要「审核确认」权限（2026-09-29，`bll/auth/caps.py`）；
    词典页「确认选中」与对话 `confirm_remark_template` 都走这里（原先两处各写一条 UPDATE）。"""
    from bll.auth import caps

    if not ids:
        return "没有选中任何话术。"
    ok, why = caps.check(caps.KB_REVIEW)
    if not ok:
        return f"{why}，话术没有确认。"
    conn.executemany(
        "UPDATE remark_templates SET status = 'confirmed',"
        " updated_at = datetime('now', '+8 hours') WHERE id = ?",
        [(i,) for i in ids])
    conn.commit()
    return f"已确认 {len(ids)} 条话术。"


def delete_templates(conn: sqlite3.Connection, ids: list[int]) -> str:
    """删话术。要「维护 AI 规则」权限（2026-09-29）；词典页两种删法都走这里。"""
    from bll.auth import caps

    if not ids:
        return "没有选中任何话术。"
    ok, why = caps.check(caps.RULES_EDIT)
    if not ok:
        return f"{why}，话术没有删。"
    conn.executemany("DELETE FROM remark_templates WHERE id = ?", [(i,) for i in ids])
    conn.commit()
    return f"已删除 {len(ids)} 条话术。"
