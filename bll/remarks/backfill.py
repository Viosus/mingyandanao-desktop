"""把库里**已经存着的**备注原文，补成结构化的槽位与话术库条目。

定位（2026-08-29，用户反馈第 19 条与第 1 条）：这两条抱怨的根子是同一个——
能力写好了但没人调。实测当时的库：

- `task_sheets.remark_raw` 有 364 条真实备注，而 `remark_slots_json`
  **是彻底的死列**（建了、INSERT 不写、全库无一行非空）；
- `remark_templates` 话术库**一条都没有**，因为 `seed_templates()` 只有 CLI
  调用过——用户在词典页看到的就是一张空表。

所以这里给出两个**幂等**的补齐函数：从库里的 `remark_raw` 出发，
拆条 → 抽槽位 → 回填/入库。导入链路结束时调一次，设置页也给一个手动入口。

口径：
- **只补不覆盖**：已有非空 `remark_slots_json` 的任务单跳过（人工改过的不许被冲掉）；
- **不编内容**：拆不出工序前缀的行按「全局说明行」原样留着，不硬塞分类；
- 统计如实返回，包括「有几条备注拆不出任何条目」。
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from bll.remarks.seed import seed_templates
from bll.remarks.slots import extract_slots
from bll.remarks.split import split_remark_block
from schemas.order import TaskSheet


def backfill_remark_slots(conn: sqlite3.Connection, *, overwrite: bool = False) -> dict:
    """把 `task_sheets.remark_raw` 拆成槽位写进 `remark_slots_json`。

    存的结构是**条目列表**（不是平铺 dict）：一张任务单的备注块里，
    「钢化：」和「中空：」是两条独立的话，各有各的槽位——拍平会互相覆盖。

        [{"process": "钢化", "process_raw": "钢化", "text": "…", "slots": {...}}, …]
    """
    sql = ("SELECT id, task_no, remark_raw, remark_slots_json FROM task_sheets"
           " WHERE remark_raw IS NOT NULL AND remark_raw <> ''")
    filled = skipped = empty = 0
    for row in conn.execute(sql).fetchall():
        existing = str(row["remark_slots_json"] or "").strip()
        if existing and existing not in ("[]", "{}") and not overwrite:
            skipped += 1
            continue
        entries = split_remark_block(str(row["remark_raw"]))
        payload = [
            {"process": e.process, "process_raw": e.process_raw, "text": e.text,
             "slots": extract_slots(e.process, e.text)}
            for e in entries if e.text.strip()
        ]
        if not payload:
            empty += 1
            continue
        conn.execute("UPDATE task_sheets SET remark_slots_json = ? WHERE id = ?",
                     (json.dumps(payload, ensure_ascii=False), row["id"]))
        filled += 1
    conn.commit()
    return {"filled": filled, "skipped": skipped, "empty": empty}


def seed_templates_from_db(conn: sqlite3.Connection) -> dict:
    """用库里已有的任务单备注给话术库播种（幂等，见 `seed_templates`）。

    `seed_templates` 收的是 `TaskSheet` 契约对象，而这里只需要它的
    `task_no` 与 `remark_raw` 两个字段——所以造轻量对象喂进去，
    **不重写一份计数逻辑**（那样两处口径迟早会分叉）。
    """
    sheets = [
        TaskSheet(task_no=str(r["task_no"] or ""), remark_raw=str(r["remark_raw"] or ""))
        for r in conn.execute(
            "SELECT task_no, remark_raw FROM task_sheets"
            " WHERE remark_raw IS NOT NULL AND remark_raw <> ''")
    ]
    if not sheets:
        return {"unique": 0, "inserted": 0, "updated": 0, "by_process": {},
                "note": "库里还没有带备注的任务单，话术库无从播种。"}
    return seed_templates(conn, sheets)


def backfill_material_notes(conn: sqlite3.Connection) -> dict:
    """给老料单补**表尾备注**——只能回原文件重读一遍。

    `material_lists.notes_json` 是 2026-08-29 才加的列，之前入库的料单里
    那句「待现场复尺、尺寸无误后方可下单!」根本没落下来。备注只存在于源文件，
    库里推不出来，所以必须重读；**文件不在了就如实计数，不猜也不留空当作没事**。
    """
    from bll.parsers.xls_material import parse_material_list

    rows = conn.execute(
        "SELECT ml.id, f.src_path, f.archive_path FROM material_lists ml"
        " LEFT JOIN files f ON f.id = ml.file_id"
        " WHERE ml.notes_json IS NULL OR ml.notes_json IN ('', '[]', '{}')"
    ).fetchall()
    filled = missing = no_notes = 0
    for row in rows:
        path = ""
        for candidate in (row["src_path"], row["archive_path"]):
            if candidate and Path(str(candidate)).is_file():
                path = str(candidate)
                break
        if not path:
            missing += 1
            continue
        try:
            ml = parse_material_list(path)
        except Exception:  # noqa: BLE001 - 单份读不了不该拖垮整批
            missing += 1
            continue
        notes = {s.sheet_name: list(s.notes) for s in ml.sheets if s.notes}
        if not notes:
            no_notes += 1
            continue
        conn.execute("UPDATE material_lists SET notes_json = ? WHERE id = ?",
                     (json.dumps(notes, ensure_ascii=False), row["id"]))
        filled += 1
    conn.commit()
    return {"filled": filled, "missing": missing, "no_notes": no_notes}


def backfill_all(conn: sqlite3.Connection) -> str:
    """三件事一起做，返回中文人话（导入链路与设置页共用这一句）。"""
    slots = backfill_remark_slots(conn)
    seeded = seed_templates_from_db(conn)
    notes = backfill_material_notes(conn)
    parts = [f"备注槽位：补了 {slots['filled']} 张任务单"]
    if slots["skipped"]:
        parts.append(f"已有的 {slots['skipped']} 张没动")
    if slots["empty"]:
        parts.append(f"{slots['empty']} 张的备注拆不出条目")
    parts.append(f"话术库：新入 {seeded.get('inserted', 0)} 条"
                 f"（共 {seeded.get('unique', 0)} 条去重话术）")
    if notes["filled"] or notes["missing"]:
        said = f"料单表尾备注：补了 {notes['filled']} 份"
        if notes["missing"]:
            said += f"，{notes['missing']} 份的原文件找不到了、补不上"
        parts.append(said)
    return "；".join(parts) + "。"
