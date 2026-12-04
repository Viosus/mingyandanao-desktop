"""客户资料：查看、录入、修改（2026-09-05 用户第 4 条「录入客户信息」）。

口径
----
- 客户以「名称」为主键（customers.name 唯一）；ERP 客户编号 customer_no 是第二把钥匙，
  导入 ERP 客户资料表时先按编号对、再按名称对。
- 可编辑字段全列在 EDITABLE_FIELDS（界面对话框与 AI 工具 update_customer_info 共用一份名册，
  不在名册里的列谁都改不了——crm_customer_id / customer_no / profile_json 这些是来源系统的事实）。
- 校验只做形态（电话里不许有汉字、邮箱要有 @），**不猜值**；改成空串是允许的（清掉一条错的电话）。
- 合同表单（config/forms.yaml 的 contract）的甲方信息经 `profile_for_form` 带出：
  取不到就留空并显示「未提供」，绝不编。
- 本模块只增改不删（AI 不能删任何东西，见 tests/test_ai_no_delete.py）。
"""

from __future__ import annotations

import re
import sqlite3
from bll import clock


#: 可编辑字段：列名 → 中文标签（顺序就是对话框里的顺序）
EDITABLE_FIELDS: tuple[tuple[str, str], ...] = (
    ("short_name", "简称"),
    ("category", "客户分类"),
    ("contact", "联系人"),
    ("phone", "联系电话"),
    ("mobile", "手机"),
    ("email", "电子邮箱"),
    ("province", "省"),
    ("city", "市"),
    ("address", "地址"),
    ("tax_no", "税号"),
    ("bank", "开户行"),
    ("bank_account", "银行账号"),
    ("salesman", "销售员"),
    ("note", "备注"),
)
_EDITABLE = {k for k, _ in EDITABLE_FIELDS}
_LABELS = dict(EDITABLE_FIELDS)

#: 只读展示字段（来源系统的事实）
READONLY_FIELDS: tuple[tuple[str, str], ...] = (
    ("customer_no", "ERP 客户编号"),
    ("grade", "客户等级"),
    ("region", "物流区域"),
    ("source", "资料来源"),
    ("updated_at", "最近修改"),
)

_PHONE_RE = re.compile(r"^[0-9+\-() 　转/、,，;；]+$")
_HAN_RE = re.compile(r"[一-鿿]")

# `lkd_xlsx`：ERP（LKD）的客户资料——资源页「导入客户资料表」与 ERP 助手插件「客户」页签同步进来的都记这个码
# （2026-10-26 插件同步上线后叫法从「ERP 客户资料表」改成「ERP 客户资料」：码不换，老客户端照样翻得出中文）
SOURCE_ZH = {"manual": "手工录入", "lkd_xlsx": "ERP 客户资料", "crm": "综合管理系统",
             "brain": "明言大脑",
             # 2026-10-25 收件箱按资料里的客户名自动建的档（`bll/inbox/customer_link`）
             "inbox": "AI收件箱", "": "未标明"}


def _now() -> str:
    return clock.now_str()


def get_customer(conn: sqlite3.Connection, name: str = "", *, customer_id: int | None = None) -> dict | None:
    """按 id 或名称取一条客户资料（含所有列）。取不到返回 None。"""
    if customer_id is not None:
        row = conn.execute("SELECT * FROM customers WHERE id = ?", (int(customer_id),)).fetchone()
    else:
        name = (name or "").strip()
        if not name:
            return None
        row = conn.execute("SELECT * FROM customers WHERE name = ?", (name,)).fetchone()
        if row is None:
            # 简称 / 别名也认（同 customer_overview.match_names 的精确口径）
            from bll.store.customer_overview import match_names

            names = match_names(conn, name)
            if len(names) > 1:
                holes = ",".join("?" * len(names))
                row = conn.execute(f"SELECT * FROM customers WHERE name IN ({holes}) ORDER BY id LIMIT 1",
                                   names).fetchone()
    return dict(row) if row is not None else None


def validate_field(field: str, value) -> tuple[str, str]:
    """(规范化后的值, 错误人话)。错误为空串表示合法。"""
    if field not in _EDITABLE:
        return "", f"「{field}」不是可以改的客户资料项，能改的有：" + "、".join(_LABELS.values())
    text = " ".join(str(value if value is not None else "").split())
    if not text:
        return "", ""
    if field in ("phone", "mobile") and (_HAN_RE.search(text) or not _PHONE_RE.match(text)):
        return "", f"{_LABELS[field]}只能是数字与常见分隔符（给的是「{text}」）"
    if field == "email" and ("@" not in text or " " in text):
        return "", f"电子邮箱格式不对（给的是「{text}」）"
    if field == "bank_account" and _HAN_RE.search(text):
        return "", f"银行账号里不该有汉字（给的是「{text}」）"
    if len(text) > 500:
        return "", f"{_LABELS[field]}太长了（超过 500 字）"
    return text, ""


def update_customer(conn: sqlite3.Connection, customer_id: int, fields: dict) -> str:
    """改若干字段。全部校验通过才写；返回中文结果。"""
    row = conn.execute("SELECT id, name FROM customers WHERE id = ?", (int(customer_id),)).fetchone()
    if row is None:
        return f"没有 id 为 {customer_id} 的客户。"
    clean: dict[str, str] = {}
    for field, value in (fields or {}).items():
        text, err = validate_field(str(field), value)
        if err:
            return err
        clean[str(field)] = text
    if not clean:
        return "没有要改的内容。"
    sets = ", ".join(f"{k} = ?" for k in clean)
    conn.execute(f"UPDATE customers SET {sets}, updated_at = ? WHERE id = ?",
                 [*clean.values(), _now(), int(customer_id)])
    conn.commit()
    changed = "、".join(_LABELS[k] for k in clean)
    return f"已更新客户「{row['name']}」的{changed}。"


def fill_blanks(conn: sqlite3.Connection, customer_id: int, fields: dict) -> dict:
    """只补空着的格（2026-12-03 审单详情认出客户之后补客户资料，`bll/inbox/customer_link.fill_archive`）：
    每一格条件 UPDATE（`WHERE 那一格是空的`），别的机器、别的人这期间填过的不覆盖；校验同 `validate_field`，
    过不了的那一格不补（不拦别的格）。返回真补上的 {列: 值}；一格都没补不动 `updated_at`。"""
    done: dict = {}
    now = _now()
    for field, value in (fields or {}).items():
        text, err = validate_field(str(field), value)
        if err or not text:
            continue
        cur = conn.execute(f"UPDATE customers SET {field} = ?, updated_at = ? WHERE id = ?"
                           f" AND TRIM(COALESCE({field}, '')) = ''", (text, now, int(customer_id)))
        if getattr(cur, "rowcount", 0):
            done[str(field)] = text
    conn.commit()
    return done


def create_customer(conn: sqlite3.Connection, name: str, fields: dict | None = None, *,
                    source: str = "manual") -> tuple[int, str]:
    """新建客户（名称已存在就返回已有的 id 并说明）。返回 (id, 中文结果)。"""
    name = " ".join(str(name or "").split())
    if not name:
        raise ValueError("客户名称不能为空")
    row = conn.execute("SELECT id FROM customers WHERE name = ?", (name,)).fetchone()
    if row is not None:
        cid = int(row["id"])
        said = update_customer(conn, cid, fields or {}) if fields else ""
        return cid, f"客户「{name}」已经有档案了。{said}".strip()
    clean: dict[str, str] = {}
    for field, value in (fields or {}).items():
        text, err = validate_field(str(field), value)
        if err:
            raise ValueError(err)
        clean[str(field)] = text
    cols = ["name", "aliases_json", "source", "updated_at", *clean.keys()]
    vals = [name, "[]", source, _now(), *clean.values()]
    cur = conn.execute(f"INSERT INTO customers({', '.join(cols)}) VALUES({', '.join('?' * len(cols))})", vals)
    conn.commit()
    return int(cur.lastrowid), f"已新建客户「{name}」。"


def profile_lines(row: dict) -> list[str]:
    """一条客户资料的中文摘要（界面与 AI 回话共用）。空值显示「未提供」。"""
    out = [f"客户名称：{row.get('name') or '未提供'}"]
    for key, label in (*READONLY_FIELDS[:3], *EDITABLE_FIELDS):
        value = str(row.get(key) or "").strip()
        if key == "source":
            value = SOURCE_ZH.get(value, value)
        out.append(f"{label}：{value or '未提供'}")
    return out


def profile_for_form(conn: sqlite3.Connection, customer_name: str) -> dict:
    """合同表单预填用：`customer.<列>` → 值（只放有值的键，取不到的键不放）。"""
    row = get_customer(conn, customer_name)
    if row is None:
        return {}
    ctx: dict = {}
    for key in ("contact", "phone", "mobile", "address", "tax_no", "bank", "bank_account",
                "short_name", "customer_no", "salesman", "province", "city"):
        text = str(row.get(key) or "").strip()
        if text:
            ctx[f"customer.{key}"] = text
    # 合同落款的「电话」：有手机用手机，否则座机
    if ctx.get("customer.mobile") or ctx.get("customer.phone"):
        ctx["customer.tel"] = ctx.get("customer.mobile") or ctx.get("customer.phone")
    return ctx


def list_customers(conn: sqlite3.Connection, keyword: str = "", *, limit: int = 200) -> list[dict]:
    """按关键词（名称 / 简称 / 编号 / 联系人 包含）列客户，给检索与 AI 用。"""
    keyword = (keyword or "").strip()
    sql = "SELECT * FROM customers"
    params: list = []
    if keyword:
        like = f"%{keyword}%"
        sql += (" WHERE name LIKE ? OR short_name LIKE ? OR customer_no LIKE ?"
                " OR contact LIKE ? OR aliases_json LIKE ?")
        params = [like] * 5
    sql += " ORDER BY name LIMIT ?"
    params.append(int(limit))
    return [dict(r) for r in conn.execute(sql, params)]
