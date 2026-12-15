"""把库里**已经存着的**备注原文，补成结构化的槽位（话术库那一半 2026-10-08 随话术库撤掉了）。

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

from bll.remarks.slots import extract_slots
from bll.remarks.split import split_remark_block


def backfill_remark_slots(conn: sqlite3.Connection, *, overwrite: bool = False) -> dict:
    """把 `task_sheets.remark_raw` 拆成槽位写进 `remark_slots_json`。

    存的结构是**条目列表**（不是平铺 dict）：一张任务单的备注块里，
    「钢化：」和「中空：」是两条独立的话，各有各的槽位——拍平会互相覆盖。

        [{"process": "钢化", "process_raw": "钢化", "text": "…", "slots": {...}}, …]
    """
    sql = ("SELECT id, task_no, remark_raw, remark_slots_json FROM task_sheets"
           " WHERE remark_raw IS NOT NULL AND remark_raw <> ''")
    skipped = empty = 0
    writes: list = []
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
        writes.append((int(row["id"]), json.dumps(payload, ensure_ascii=False)))
    # 按批写（2026-10-04 W09）：原先一张一条 UPDATE，在共库上一张就是一个来回
    _set_by_id(conn, "task_sheets", "remark_slots_json", writes)
    if writes:
        conn.commit()
    return {"filled": len(writes), "skipped": skipped, "empty": empty}


#: 一条 UPDATE 里最多改几行（每行 3 个参数，SQLite 老版本一条语句最多 999 个参数）
_UPDATE_CHUNK = 300


def _set_by_id(conn, table: str, column: str, pairs: list) -> None:
    """把 `pairs`（[(id, 值)]）写进 `table.column`，一批一条语句。表名列名只来自本模块的常量。"""
    for i in range(0, len(pairs), _UPDATE_CHUNK):
        part = pairs[i:i + _UPDATE_CHUNK]
        whens = " ".join("WHEN ? THEN ?" for _ in part)
        marks = ",".join("?" for _ in part)
        args: list = []
        for rid, value in part:
            args += [rid, value]
        args += [rid for rid, _v in part]
        conn.execute(f"UPDATE {table} SET {column} = CASE id {whens} END WHERE id IN ({marks})",
                     args)


def backfill_material_notes(conn: sqlite3.Connection) -> dict:
    """给老料单补**表尾备注**——只能回原文件重读一遍。

    `material_lists.notes_json` 是 2026-08-29 才加的列，之前入库的料单里
    那句「待现场复尺、尺寸无误后方可下单!」根本没落下来。备注只存在于源文件，
    库里推不出来，所以必须重读；**文件不在了就如实计数，不猜也不留空当作没事**。

    2026-10-04（卡顿与瘦身 W09）：导入每一份任务单都会跑到这里（它唯一的调用方是导入链路的
    `backfill_all`），而原先的条件把**今天导入、本来就没有表尾备注**的料单也算进来
    （`save_material_list` 没备注时写的是空串）——于是每导一份任务单，库里所有没备注、原件又还在
    这台机器上的料单都被重新解析一遍。现在只认老料单：这一列是 08-29 用 ALTER 补上的，
    老行留着的是列的缺省值 `'[]'`，而现在的代码从来不写 `'[]'`。补过一遍、确实没有备注的，
    改写成空串（与新导入的料单同一个写法），下一次就不再碰它；原件找不到的照旧留着、照旧计数。

    2026-12-15 起读法经 `bll/formats/column_map`（与导入同一份）：客户的表头没记过的问一次模型；没问成的这一份照「找不到」计、
    留着 `'[]'` 下次再补。认过的表头记在 `conn` 上、随这一批一起提交。
    """
    from bll.formats import column_map

    rows = conn.execute(
        "SELECT ml.id, f.src_path, f.archive_path FROM material_lists ml"
        " LEFT JOIN files f ON f.id = ml.file_id"
        " WHERE ml.notes_json = '[]'"
    ).fetchall()
    filled = missing = no_notes = 0
    writes: list = []
    for row in rows:
        path = ""
        for candidate in (row["src_path"], row["archive_path"]):
            if candidate and Path(str(candidate)).is_file():
                path = str(candidate)
                break
        if not path:
            missing += 1
            continue
        got = column_map.read_material(path, conn=conn)       # 永不抛
        if got.ml is None and got.unasked:
            missing += 1
            continue
        notes = {s.sheet_name: list(s.notes) for s in (got.ml.sheets if got.ml is not None else []) if s.notes}
        if not notes:
            no_notes += 1
            writes.append((int(row["id"]), ""))       # 补过了、确实没有：下次不再重读
            continue
        writes.append((int(row["id"]), json.dumps(notes, ensure_ascii=False)))
        filled += 1
    _set_by_id(conn, "material_lists", "notes_json", writes)
    if writes:
        conn.commit()
    return {"filled": filled, "missing": missing, "no_notes": no_notes}


def backfill_all(conn: sqlite3.Connection) -> str:
    """两件事一起做，返回中文人话（导入链路共用这一句）。原先第三件是给话术库播种，
    2026-10-08 话术库撤了（与 AI 规矩重合），那一步连同 `bll/remarks/seed.py`、`library.py` 一起删了。"""
    slots = backfill_remark_slots(conn)
    notes = backfill_material_notes(conn)
    parts = [f"备注槽位：补了 {slots['filled']} 张任务单"]
    if slots["skipped"]:
        parts.append(f"已有的 {slots['skipped']} 张没动")
    if slots["empty"]:
        parts.append(f"{slots['empty']} 张的备注拆不出条目")
    if notes["filled"] or notes["missing"]:
        said = f"料单表尾备注：补了 {notes['filled']} 份"
        if notes["missing"]:
            said += f"，{notes['missing']} 份的原文件找不到了、补不上"
        parts.append(said)
    return "；".join(parts) + "。"
