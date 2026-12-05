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
         "pick_title": "价目表 · 选一单", "pick_ok": "照这一单建表",
         # 成本模型那本的改价（2026-12-02，`bll/pricing/price_updates.py`）
         "notice": "导入调价单…", "history": "改动记录", "notice_title": "导入调价单", "notice_file": "从文件读…",
         "notice_text": "调价通知", "notice_read": "读一下", "notice_apply": "改价", "supplier": "厂家",
         "valid_from": "生效日期", "edit_amount": "改金额", "supplier_none": "不分厂家"}
#: 成本模型那本（内部成本价，只给管理员）的表头（2026-12-02：能改价、按厂家与生效日期记）
COST_COLUMNS = ("编号", "哪一格", "金额", "单位", "厂家", "生效日期", "现在作数", "最近改动")
#: 「金额」在哪一列（双击改的那一列）
COST_AMOUNT_COL = 2
#: 调价单那张表的表头
NOTICE_COLUMNS = ("哪一格", "现在", "改成", "生效日期", "原文")
#: 价表格子的单位 → 给人看的
UNIT_ZH = {"per_ton": "元/吨", "per_m2": "元/㎡", "per_layer_m2": "元/㎡/层", "percent": "%", "per_mm_m2": "元/mm/㎡",
           "per_hole": "元/个", "per_clamp": "元/个", "per_corner": "元/个", "per_arc": "元/个", "per_m": "元/延米",
           "per_cm_m": "元/公分/延米", "mm": "mm",
           # 流动价格表与胶片拼接（2026-12-04）
           "per_sheet_m2": "元/㎡/张", "per_076_m2": "元/㎡/0.76mm", "per_piece": "元/片"}

NO_BOOK = "还没有价目表。"
NO_ROW = "没有选中要删的行。"
COST_ADMIN_ONLY = "没有「维护价格」权限，成本模型价表导不进来。"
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


def can_edit_prices() -> bool:
    """改价钱（成本模型的格子与系数、舍入口径、起算面积 / 起步价 / 让价上限、删价目行）：有「维护价格」的人（2026-12-03 用户拍板
    「管理员 + 授权的人」；管理员恒有，单机模式恒有）。判据只在 `bll.auth.caps.has(PRICE_EDIT)`；导入链坏了不放行。
    看得到成本模型那本（内部成本价）的也是这些人。

    管理员与单机模式走 `service.can_admin`（同原先那道门）；别的人看令牌里勾没勾「维护价格」（`caps.has`，还要能看价）。
    界面置灰、bll 闸门、明言AI 工具的可见与拦截都调这里，别直接读 `caps.has(PRICE_EDIT)`。"""
    try:
        from bll.auth import caps
        from bll.auth.service import can_admin as _admin

        if _admin():
            return True
        ident = caps._identity(None)  # noqa: SLF001 - 同一份「当前身份」
        if ident is None or not ident.authenticated or ident.via == "standalone":
            return False
        return caps.has(caps.PRICE_EDIT, ident)
    except ImportError as exc:
        _log(f"账号模块导入失败，按无权限处理: {exc!r}")
        return False


#: 没有「维护价格」时说的那一句（铁律 12：只说原因）
NO_PRICE_EDIT = "没有「维护价格」权限，价钱改不了。"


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
    """启用着的价目表（下拉那几本）：{id, name, customer, label}。成本模型那本是内部成本价，`admin` = 看得到它
    （调用方传 `can_edit_prices()`：管理员 + 有「维护价格」的人，2026-12-03）。"""
    from bll.pricing.cost_model import COST_BOOK_NAME

    rows = [dict(r) for r in conn.execute(
        "SELECT b.id, b.name, b.customer_id, COALESCE(c.name,'') AS customer FROM price_books b"
        " LEFT JOIN customers c ON c.id = b.customer_id"
        " WHERE b.enabled = 1 ORDER BY b.id")]
    if not admin:
        rows = [r for r in rows if r["name"] != COST_BOOK_NAME]
    for r in rows:
        # 挂着客户、而客户档案里已经找不到那一家的不写「通用」（2026-12-03：照「通用」读会以为全厂都用这张表）
        if r["customer"]:
            r["label"] = r["name"] + f"（{r['customer']}）"
        elif r.get("customer_id") is not None:
            r["label"] = r["name"] + "（客户档案里没有了）"
        else:
            r["label"] = r["name"] + "（通用）"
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
    from bll.pricing.company_params import is_params_row

    rows = [r for r in rows if not is_params_row(r)]        # 「成本模型系数」那一行在它自己那扇窗里改，不摆成一条规则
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


#: 往成本模型那本里加东西时说的那一句（2026-11-04 安全评估：下拉里只给管理员摆，按编号却谁都加得进去；
#: 2026-12-03 起管理员 + 有「维护价格」的人）
COST_EDIT_ADMIN_ONLY = "没有「维护价格」权限，成本模型价表改不了。"


def _cost_book_locked(conn, book_id) -> bool:
    """这一本是成本模型价表（内部成本价）而这个人没有「维护价格」。"""
    try:
        from bll.pricing.cost_model import COST_BOOK_NAME

        row = conn.execute("SELECT name FROM price_books WHERE id = ?", (int(book_id),)).fetchone()
    except Exception:  # noqa: BLE001 - 判不出来就当是，宁可多拦（内部成本价）
        return not can_edit_prices()
    if row is None:
        return False
    name = row["name"] if hasattr(row, "keys") else row[0]
    return str(name or "") == COST_BOOK_NAME and not can_edit_prices()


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


# ---------------------------------------------------------------- 成本模型那本：改价（2026-12-02）

def is_cost_book(conn, book_id) -> bool:
    """这一本是不是成本模型价表。"""
    if book_id is None:
        return False
    from bll.pricing.cost_model import COST_BOOK_NAME

    row = conn.execute("SELECT name FROM price_books WHERE id = ?", (int(book_id),)).fetchone()
    if row is None:
        return False
    name = row["name"] if hasattr(row, "keys") else row[0]
    return str(name or "") == COST_BOOK_NAME


def cost_rows(conn, book_id, *, today) -> list[dict]:
    """成本模型那本一格一行：{id, cells（照 COST_COLUMNS）, amount, history（改动记录，新的在前）, name}。只给管理员（调用方判）。

    2026-12-04 起这张表是报价页「价目表」→「加工费」：流动价格表那几行（原片、PVB、SGP、间隔条、结构胶按品牌）在「流动价格」里，
    老的 `raw_glass` / `pvb` / `sgp` / `insulate_warm` / `sealant_import` 那几类这一版起不读（还没升级的电脑照旧用），都不摆；按类排。"""
    from bll.pricing import cost_schema
    from bll.pricing import price_updates as pu
    from bll.quote_core.prices import in_force

    cells = [c for c in pu.book_cells(conn, int(book_id)) if cost_schema.shown_in_fees(str(c.get("charge") or ""))]
    order = {k: i for i, k in enumerate(cost_schema.CHARGES)}
    cells.sort(key=lambda c: (order.get(str(c.get("charge") or ""), 999), c["rule_id"]))
    live = {c["rule_id"] for c in in_force(cells, today) or []}
    out = []
    for c in cells:
        hist = pu.history_lines(c)
        out.append({"id": c["rule_id"], "name": pu.label_of(c), "amount": c.get("amount"), "history": hist,
                    "cells": (str(c["rule_id"]), pu.label_of(c), cell(c.get("amount")),
                              UNIT_ZH.get(str(c.get("unit") or ""), str(c.get("unit") or "")),
                              str(c.get("supplier") or NAMES["supplier_none"]), pu.date_of(c) or "一直有效",
                              "是" if c["rule_id"] in live else "否", hist[0] if hist else "")})
    return out


def edit_cost(conn, rule_id, text: str, *, note: str = "") -> tuple[bool, str]:
    """改成本模型一格的金额（人在表上填的字）。只给管理员（`price_updates.edit_amount` 判）。"""
    from bll.pricing import price_updates as pu

    raw = str(text or "").strip().replace(",", "").replace("，", "")
    try:
        value = float(raw)
    except ValueError:
        return False, "金额要是数。"
    return pu.edit_amount(conn, int(rule_id), value, note=note)


def cost_suppliers(conn, book_id) -> list[str]:
    """流动价格表里原片那几类有哪些品牌（调价单那扇窗的厂家下拉；2026-12-04 起取自流动价格表）。"""
    from bll.pricing import brand_table

    if book_id is None:
        return []
    return brand_table.suppliers(brand_table.rows(conn))


def notice_rows(planned) -> list[dict]:
    """调价单读成的那几行 → 表上一行：{cells（照 NOTICE_COLUMNS）, ok（能改）, why}。"""
    from bll.pricing import brand_table

    return brand_table.notice_rows(planned)


def apply_notice(conn, planned, *, note: str = "调价单") -> tuple[int, str]:
    """调价单那扇窗点「改」：照 `notice_plan` 的结果写流动价格表（2026-12-04 起调价单改投到这张表）。"""
    from bll.pricing import brand_table

    return brand_table.apply_notice(conn, list(planned or []), note=note)


def notice_plan(conn, *, path: str = "", text: str = "", supplier: str = "", valid_from: str = "", today):
    """调价单：文件或粘贴的字 → (几格怎么改, 通篇的厂家, 通篇的日期, 一句)。不写库。电脑版那扇窗与网页版同一份。
    `supplier` / `valid_from` 是人在窗上填的（压过通篇认出来的）。"""
    from bll.pricing import brand_table
    from bll.pricing import price_updates as pu

    book = pu.cost_book_id(conn)
    if book is None:
        return [], "", "", pu.NO_BOOK
    table_rows = brand_table.rows(conn)
    if not table_rows:
        return [], "", "", "流动价格表还没建。"
    sups = brand_table.suppliers(table_rows)
    thick = brand_table.known_thicknesses(table_rows)
    if str(text or "").strip():
        notice, why = pu.notice_from_text(text, today=today, suppliers=sups, known_thick=thick), ""
    elif path:
        notice, why = pu.read_notice(path, today=today, suppliers=sups, known_thick=thick)
    else:
        return [], "", "", ""
    if why:
        return [], "", "", why
    changes = pu.with_defaults(notice.changes, supplier=supplier or notice.supplier,
                               valid_from=valid_from or notice.valid_from)
    planned = brand_table.plan_notice(table_rows, changes, today=today)
    ok = sum(1 for p in planned if p.action)
    said = f"读出 {len(planned)} 行，能改 {ok} 行。" if planned else "没读出原片价。"
    if notice.unread:
        said += f"有 {len(notice.unread)} 行写着价钱、认不出是哪一种原片：{'；'.join(notice.unread[:3])}"
    return planned, notice.supplier, notice.valid_from, said
