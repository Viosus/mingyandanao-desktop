"""导入 ERP（LKD）导出的客户资料表（docs/Copy of 客户资料.xlsx 的版式，2026-09-05 用户第 4 条）。

版式（ERP `Customer/List` 接口导出）：
    第 1-3 行 标题 / 说明 / 空行
    第 4 行   表头：状态 | 客户编号 | 客户名称 | 客户简称 | … | 联系人 | 联系电话 | 手机 | … | 税号 | 开户行 | 银行账号 | 销售员 | …
    第 5 行起 一行一个客户（勘察时 1836 行、55 列）
表头行不写死在第 4 行：扫前 20 行，找到同时含「客户编号」「客户名称」的那一行就是表头。

口径
----
- 幂等：先按 ERP 客户编号对，再按名称对；都没有就新建。重复导入不重复建档。
- **不覆盖运营在 ERPF 里手改过的值**：只填空着的列；ERP 表里的值全部原样存 profile_json
  （下次要用哪一列再从那里取）。「客户简称」与名称不同时进别名（不改 name）。
- 「停止销售 / 停止下单 = 是」的客户照样导（是历史客户，单据里会出现），在 note 里不动、
  category 照录；要不要接单由人判断。
- 电话「1」「0」这种占位值不当真：纯 0/1 一位数不落到 phone 列（原值仍在 profile_json）。
- **profile_json 里客户双端同步记的来历照留**（`brain_*` / `sync_*` 那几个键，`bll/brain/sync_customers.py`）：
  再导一次表只换 ERP 那一份，不许把「这一行对上了手机端哪一家、人认过哪几对不是同一家、哪几家人没勾」整份冲掉
  （2026-10-03 双端同步提交前复核：原先整份替换，人去掉勾的几家下一次又勾上推到了手机端）。
- 读不到表头如实报错（ValueError 中文），不猜列。
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime
from pathlib import Path
from bll import clock


#: profile_json 里客户双端同步记的那几个键的前缀（再导一次表时照留）
_SYNC_PREFIXES = ("brain_", "sync_")


def _keep_sync_keys(old_json: object, values: dict) -> str:
    """新导进来的 ERP 那一份 + 原来 profile_json 里双端同步记的那几个键（见文件头）。"""
    try:
        old = json.loads(old_json or "{}") if isinstance(old_json, str) else {}
    except (TypeError, ValueError):
        old = {}
    kept = {k: v for k, v in (old.items() if isinstance(old, dict) else ())
            if str(k).startswith(_SYNC_PREFIXES)}
    merged = dict(values)
    merged.update(kept)
    return json.dumps(merged, ensure_ascii=False)


#: 表头中文 → customers 列
_COLUMN_MAP = {
    "客户编号": "customer_no",
    "客户名称": "name",
    "客户简称": "short_name",
    "客户分类": "category",
    "客户等级": "grade",
    "物流区域": "region",
    "省": "province",
    "市": "city",
    "地址": "address",
    "联系人": "contact",
    "联系电话": "phone",
    "手机": "mobile",
    "电子邮箱": "email",
    "税号": "tax_no",
    "开户行": "bank",
    "银行账号": "bank_account",
    "销售员": "salesman",
    "备注": "note",
}
_REQUIRED_HEADERS = ("客户编号", "客户名称")
_HEADER_SCAN_ROWS = 20


def _cell_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return " ".join(str(value).split())


def _placeholder(text: str) -> bool:
    return text in ("0", "1", "-", "无")


def sniff_customer_workbook(path: str | Path) -> bool:
    """是不是 ERP 客户资料表：某个工作表前 20 行里有同时含「客户编号」「客户名称」的表头行。"""
    try:
        header, _rows, _ws = _locate(path)
    except (ValueError, OSError):
        return False
    return bool(header)


def _locate(path: str | Path):
    """返回 (表头列表, 数据行迭代器, 工作表名)。找不到表头抛 ValueError。"""
    try:
        import openpyxl
    except ImportError as exc:
        raise ValueError("这台机器缺少 openpyxl，读不了 xlsx 客户资料表。") from exc
    p = Path(path)
    if p.suffix.lower() != ".xlsx":
        # 2026-10-15：只说原因，「老 .xls 请另存为 xlsx 再导」那半句下一步删了（不留提醒）
        raise ValueError("客户资料表只认 .xlsx。")
    wb = openpyxl.load_workbook(str(p), read_only=True, data_only=True)
    for ws in wb.worksheets:
        rows = ws.iter_rows(values_only=True)
        for i, row in enumerate(rows):
            if i >= _HEADER_SCAN_ROWS:
                break
            texts = [_cell_text(c) for c in row]
            if all(h in texts for h in _REQUIRED_HEADERS):
                return texts, rows, ws.title
    raise ValueError("这份表里没找到「客户编号」「客户名称」表头，不是 ERP 导出的客户资料表。")


def import_customer_workbook(conn: sqlite3.Connection, path: str | Path) -> dict:
    """导入。返回 {"total", "created", "linked", "updated", "skipped", "message"}。"""
    header, rows, sheet = _locate(path)
    col_index = {h: i for i, h in enumerate(header) if h}
    total = created = linked = updated = skipped = 0
    stamp = clock.now_str()

    for row in rows:
        values = {h: _cell_text(row[i]) if i < len(row) else "" for h, i in col_index.items()}
        name = values.get("客户名称", "")
        if not name:
            if any(values.values()):
                skipped += 1
            continue
        total += 1
        fields: dict[str, str] = {}
        for zh, col in _COLUMN_MAP.items():
            text = values.get(zh, "")
            if col in ("phone", "mobile") and _placeholder(text):
                text = ""
            if col in ("name",):
                continue
            fields[col] = text
        profile = json.dumps(values, ensure_ascii=False)
        no = fields.get("customer_no", "")

        row_db = None
        if no:
            row_db = conn.execute("SELECT * FROM customers WHERE customer_no = ?", (no,)).fetchone()
        if row_db is None:
            row_db = conn.execute("SELECT * FROM customers WHERE name = ?", (name,)).fetchone()

        if row_db is None:
            short = fields.get("short_name", "")
            aliases = [short] if short and short != name else []
            cols = ["name", "aliases_json", "source", "profile_json", "updated_at", *fields.keys()]
            vals = [name, json.dumps(aliases, ensure_ascii=False), "lkd_xlsx", profile, stamp,
                    *fields.values()]
            conn.execute(f"INSERT INTO customers({', '.join(cols)}) VALUES({', '.join('?' * len(cols))})",
                         vals)
            created += 1
            continue

        current = dict(row_db)
        sets: dict[str, str] = {}
        for col, text in fields.items():
            if text and not str(current.get(col) or "").strip():
                sets[col] = text
        short = fields.get("short_name", "")
        if short and short != name and short != str(current.get("short_name") or ""):
            try:
                old = json.loads(current.get("aliases_json") or "[]")
            except (TypeError, ValueError):
                old = []
            old = old if isinstance(old, list) else []
            if short not in old and short != current.get("name"):
                sets["aliases_json"] = json.dumps([*old, short], ensure_ascii=False)
        sets["profile_json"] = _keep_sync_keys(current.get("profile_json"), values)
        if not str(current.get("source") or "").strip():
            sets["source"] = "lkd_xlsx"
        if current.get("customer_no") != no and no and not str(current.get("customer_no") or "").strip():
            sets["customer_no"] = no
            linked += 1
        elif len(sets) > 1:
            updated += 1
        sets["updated_at"] = stamp
        assign = ", ".join(f"{k} = ?" for k in sets)
        conn.execute(f"UPDATE customers SET {assign} WHERE id = ?", [*sets.values(), int(current["id"])])

    conn.commit()
    message = (f"客户资料表「{sheet}」：共 {total} 个客户，新建档 {created} 个，"
               f"补上 ERP 编号 {linked} 个，补齐空项 {updated} 个")
    if skipped:
        message += f"，{skipped} 行没有客户名称已跳过"
    message += "。已有档案里你改过的值一律没动。"
    return {"total": total, "created": created, "linked": linked, "updated": updated,
            "skipped": skipped, "message": message}
