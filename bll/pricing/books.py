"""价目表与加价规则的读写与字（2026-10-27 网页版第 6 期从 `activity/price_books_panel.py` 挪来，零 Qt）。

电脑版设置页「价目表」那一组（`PriceBooksPanel`）与网页版设置页那一组走同一份：下拉里摆哪几本（成本模型那本只给管理员）、
基价与加价规则两张表的列与每一格、添加一条之前查什么、新建一张空表叫什么；看价权限与管理员的判据（导不进账号模块一律不放行）。
建表（从合同 / 从料单 / 导入成本模型价表）与删价目行仍在 `bll/pricing/engine.py`（只给管理员删、每条记一笔更改记录）。

只有名字、数据、结果（铁律 12）；缺值「未提供」（铁律 3）。
"""

from __future__ import annotations

import json
import sys

from bll.numfmt import fmt_num

#: 两张表（`show_tab` 认这两个 key；AI 的 `open_page pricing focus=items|rules` 落到这里）
TABS = (("items", "基价"), ("rules", "加价规则"))
ITEM_COLUMNS = ("编号", "配置", "配置正则", "厚度", "面积下限", "面积上限", "单价", "最小计费")
ITEM_KEYS = ("id", "product_config", "config_pattern", "thickness_mm", "area_min_m2", "area_max_m2", "unit_price",
             "min_charge_m2")
RULE_COLUMNS = ("编号", "规则名", "计价方式", "金额", "触发条件")
#: 输入框的名字（占位只写字段名，铁律 12）
ITEM_FIELDS = (("product_config", "玻璃配置"), ("config_pattern", "配置正则"), ("thickness_mm", "厚度mm"),
               ("unit_price", "单价"), ("area_min_m2", "面积下限"), ("area_max_m2", "面积上限"),
               ("min_charge_m2", "最小计费面积"))
RULE_FIELDS = (("name", "规则名"), ("kind", "计价方式"), ("amount", "金额"), ("trigger", "触发词"))
NAMES = {"book": "价目表", "from_contract": "从合同建表", "from_material": "从料单建表",
         "cost_model": "导入成本模型价表", "new_book": "新建空表", "add": "添加", "delete": "删除选中",
         "pick_title": "价目表 · 选一单", "pick_ok": "照这一单建表"}

NO_BOOK = "还没有价目表。"
NO_ROW = "没有选中要删的行。"
COST_ADMIN_ONLY = "导入成本模型价表需要管理员权限。"
PICK_NO_ID = "挑中的这一单没有带出编号。"
EVERY_ROW = "每一行都加"


def _log(msg: str) -> None:
    print(f"[pricing.books] {msg}", file=sys.stderr, flush=True)


# ---------------------------------------------------------------- 权限

def can_see_price() -> bool:
    """**导不进账号模块 = 状态不明 = 不放行**（2026-09-13 erpf-49 审出，原先是 fail-open）。
    单机模式的信号是 `auth.yaml` 的 `enabled: false`，`can_see_price()` 自己就处理了单机。"""
    try:
        from bll.auth.service import can_see_price as _can

        return _can()
    except ImportError as exc:
        _log(f"账号模块导入失败，按无权限处理: {exc!r}")
        return False


def can_admin() -> bool:
    """改价盘要管理员。判据只在 `bll.auth.service.can_admin`（单机模式恒为真）；导入链坏了不放行。"""
    try:
        from bll.auth.service import can_admin as _can

        return _can()
    except ImportError as exc:
        _log(f"账号模块导入失败，按无权限处理: {exc!r}")
        return False


def price_denied_text() -> str:
    """看不到价的原因分「没登录」和「等级不够」（铁律 12：只说原因，不接下一步）。"""
    try:
        from bll.auth.service import current_identity

        who = current_identity()
        if not who.authenticated:
            return "未登录：单价与金额不可见，报价内容不予显示。" + (f"{who.why_not}" if who.why_not else "")
    except Exception:  # noqa: BLE001 - 判不出来就按等级不够说
        pass
    return "当前账号没有查看价格的权限，报价内容不予显示。"


# ---------------------------------------------------------------- 读

def cell(value) -> str:
    """表格里的数字：空值显示「未提供」，整数不带尾零（铁律 3：缺值如实说）。数的写法是 `bll/numfmt.fmt_num`
    那一份（4 位小数）；**文字格子原样摆**——配置名、编号读成数会把「001」摆成「1」。"""
    if value is None or value == "":
        return "未提供"
    if isinstance(value, (int, float)):
        return fmt_num(value, 4) or "未提供"
    return str(value)


def list_books(conn, *, admin: bool) -> list[dict]:
    """启用着的价目表（下拉那几本）：{id, name, customer, label}。成本模型那本是内部成本价，只给管理员。"""
    from bll.pricing.cost_model import COST_BOOK_NAME

    rows = [dict(r) for r in conn.execute(
        "SELECT b.id, b.name, COALESCE(c.name,'') AS customer FROM price_books b"
        " LEFT JOIN customers c ON c.id = b.customer_id"
        " WHERE b.enabled = 1 ORDER BY b.id")]
    if not admin:
        rows = [r for r in rows if r["name"] != COST_BOOK_NAME]
    for r in rows:
        r["label"] = r["name"] + (f"（{r['customer']}）" if r["customer"] else "（通用）")
    return rows


def list_items(conn, book_id) -> list[dict]:
    if book_id is None:
        return []
    return [dict(r) for r in conn.execute(
        "SELECT id, product_config, config_pattern, thickness_mm, area_min_m2,"
        " area_max_m2, unit_price, min_charge_m2 FROM price_items"
        " WHERE price_book_id = ? ORDER BY id", (int(book_id),))]


def item_cells(row: dict) -> tuple:
    return tuple(cell(row.get(k)) for k in ITEM_KEYS)


def list_rules(conn, book_id, *, admin: bool) -> list[dict]:
    if book_id is None:
        return []
    rows = [dict(r) for r in conn.execute(
        "SELECT id, name, kind, amount, condition_json FROM price_rules"
        " WHERE price_book_id = ? ORDER BY seq, id", (int(book_id),))]
    if not admin:
        from bll.pricing.cost_model import is_cost_cell

        rows = [r for r in rows if not is_cost_cell(r)]     # 成本模型价表格子只给管理员看
    return rows


def rule_cells(row: dict) -> tuple:
    from bll.pricing.engine import rule_kind_zh

    try:
        cond = json.loads(row.get("condition_json") or "{}")
    except ValueError:
        cond = {}
    words = "、".join(cond.get("remark_contains", []) or []) or EVERY_ROW
    return (str(row["id"]), row.get("name") or "", rule_kind_zh(row.get("kind")), cell(row.get("amount")), words)


def rule_kinds() -> list[tuple[str, str]]:
    """计价方式下拉：(码, 中文)。"""
    from bll.pricing.engine import RULE_KINDS, rule_kind_zh

    return [(k, rule_kind_zh(k)) for k in RULE_KINDS]


# ---------------------------------------------------------------- 写

def _num(value) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _none_if_zero(value) -> float | None:
    v = _num(value)
    return None if v == 0 else v


def item_problem(product_config="", config_pattern="", unit_price=0) -> str:
    """添加一条基价之前查的（不连库）：空串 = 可以。"""
    if not str(product_config or "").strip() and not str(config_pattern or "").strip():
        return "配置与配置正则至少填一个。"
    if _num(unit_price) <= 0:
        return "单价要大于 0。"
    return ""


def rule_problem(name="", kind="", amount=0) -> str:
    """添加一条加价规则之前查的（不连库）：空串 = 可以。"""
    from bll.pricing.engine import RULE_KINDS

    if not str(name or "").strip():
        return "规则名没填。"
    if kind not in RULE_KINDS:
        return "没有这种计价方式。"
    if _num(amount) <= 0:
        return "金额要大于 0。"
    return ""


#: 往成本模型那本里加东西时说的那一句（2026-11-04 安全评估：下拉里只给管理员摆，按编号却谁都加得进去）
COST_EDIT_ADMIN_ONLY = "成本模型价表只有管理员能改。"


def _cost_book_locked(conn, book_id) -> bool:
    """这一本是成本模型价表（内部成本价）而这个人不是管理员。"""
    try:
        from bll.pricing.cost_model import COST_BOOK_NAME

        row = conn.execute("SELECT name FROM price_books WHERE id = ?", (int(book_id),)).fetchone()
    except Exception:  # noqa: BLE001 - 判不出来就当是，宁可多拦（内部成本价）
        return not can_admin()
    if row is None:
        return False
    name = row["name"] if hasattr(row, "keys") else row[0]
    return str(name or "") == COST_BOOK_NAME and not can_admin()


def add_item(conn, book_id, *, product_config: str = "", config_pattern: str = "", thickness_mm=0,
             unit_price=0, area_min_m2=0, area_max_m2=0, min_charge_m2=0) -> tuple[bool, str]:
    """添加一条基价。数字 0 = 不限（存成空）。回 (成没成, 一句)。"""
    if book_id is None:
        return False, NO_BOOK
    if _cost_book_locked(conn, book_id):
        return False, COST_EDIT_ADMIN_ONLY
    why = item_problem(product_config, config_pattern, unit_price)
    if why:
        return False, why
    config = str(product_config or "").strip()
    pattern = str(config_pattern or "").strip()
    price = _num(unit_price)
    conn.execute(
        "INSERT INTO price_items(price_book_id, product_config, config_pattern,"
        " thickness_mm, area_min_m2, area_max_m2, unit_price, min_charge_m2)"
        " VALUES(?,?,?,?,?,?,?,?)",
        (int(book_id), config, pattern, _none_if_zero(thickness_mm), _none_if_zero(area_min_m2),
         _none_if_zero(area_max_m2), price, _none_if_zero(min_charge_m2)))
    conn.commit()
    return True, "已添加一条基价。"


def add_rule(conn, book_id, *, name: str, kind: str, amount, trigger: str = "") -> tuple[bool, str]:
    """添加一条加价规则（触发词留空 = 每一行都加）。回 (成没成, 一句)。"""
    if book_id is None:
        return False, NO_BOOK
    if _cost_book_locked(conn, book_id):
        return False, COST_EDIT_ADMIN_ONLY
    why = rule_problem(name, kind, amount)
    if why:
        return False, why
    name = str(name or "").strip()
    value = _num(amount)
    trigger = str(trigger or "").strip()
    cond = {"remark_contains": [trigger]} if trigger else {}
    conn.execute(
        "INSERT INTO price_rules(price_book_id, name, kind, amount,"
        " condition_json, enabled, seq) VALUES(?,?,?,?,?,1,0)",
        (int(book_id), name, kind, value, json.dumps(cond, ensure_ascii=False)))
    conn.commit()
    return True, f"已添加规则「{name}」。"


def new_book(conn) -> tuple[int, str]:
    """新建一张通用价目表（叫「价目表 N+1」）。回 (编号, 一句)。"""
    n = conn.execute("SELECT COUNT(*) FROM price_books").fetchone()[0]
    cur = conn.execute("INSERT INTO price_books(name, enabled) VALUES(?, 1)", (f"价目表 {n + 1}",))
    conn.commit()
    return int(cur.lastrowid), "已新建一张通用价目表。"
