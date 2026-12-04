"""设置 →「价目表」那一组（2026-10-27 网页版第 6 期），照电脑版 `activity/price_books_panel.py`。

读写与判据都在 `bll/pricing/books.py`（电脑版同一份）：下拉里摆哪几本（成本模型那本只给管理员）、基价与加价规则两张表、
添加之前查什么、新建一张空表；建表（从合同 / 从料单 / 导入成本模型价表）与删价目行在 `bll/pricing/engine.py`
（删只给管理员、每条记一笔更改记录；导入成本模型价表要管理员）。**整组受看价权限门控**，没权限每个接口都回那一句原因（403）。
设置页里没有「当前单」：从合同 / 从料单建表先挑一单（浏览器那扇挑单窗，`resources` 的订单名册）。

2026-12-02 成本模型那本能改价（只给管理员，同电脑版）：选中那本时表换成一格一行（`books.COST_COLUMNS`、带改动记录），
`prices/cost-edit` 改一格的金额；`prices/notice/read` 读调价单（交上来的文件号或粘贴的字）、`prices/notice/apply` 照勾着的那几格改。
读与写都在 `bll/pricing/books.py` / `price_updates.py`，电脑版同一份。

2026-12-03 工厂自己改价（同电脑版「成本模型系数…」「加一格…」，只给有「维护价格」的人，`books.can_edit_prices`）：
`prices/cost-params` 读 / 存成本模型系数、舍入口径、起算面积 / 起步价 / 让价上限（`bll/pricing/company_params`：表单那几格、
利润系数表、改动记录；存之前它自己判权限、核）；`prices/cost-cell` 读加一格那扇窗的目录（`bll/pricing/cost_schema`）与
「照选中那一格先填好」、往成本模型那本加一格（`price_updates.add_cell`）。两个写接口挂 `WRITABLE`（外协人员 403）。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from web.server.db import bad_request, forbidden, open_conn
from web.server.deps import WRITABLE, WebUser, current_user
from web.server.features import require_feature

# 岗位用不了设置「价目表」那一组（`settings.prices`，2026-11-02）的人：整组接口 403、照实说一句；看价权限那道闸照旧在后面
router = APIRouter(dependencies=[Depends(require_feature("settings.prices"))])


def _gate() -> None:
    from bll.pricing import books

    if not books.can_see_price():
        raise forbidden(books.price_denied_text())


@router.get("/prices/meta")
def meta(user: WebUser = Depends(current_user)) -> dict:
    from bll.pricing import books

    return {
        "tabs": [{"key": k, "label": v} for k, v in books.TABS],
        "item_columns": list(books.ITEM_COLUMNS), "rule_columns": list(books.RULE_COLUMNS),
        "item_fields": [{"key": k, "label": v} for k, v in books.ITEM_FIELDS],
        "rule_fields": [{"key": k, "label": v} for k, v in books.RULE_FIELDS],
        "kinds": [{"value": k, "label": v} for k, v in books.rule_kinds()],
        "names": dict(books.NAMES),
        "can_see": books.can_see_price(),
        "denied": "" if books.can_see_price() else books.price_denied_text(),
        "can_admin": books.can_edit_prices(),
        # 「成本模型系数」「加一格」两颗键摆不摆（2026-12-03，有「维护价格」的人；同电脑版 refresh 里 setVisible）
        "can_edit": books.can_edit_prices(),
        "cost_columns": list(books.COST_COLUMNS), "cost_amount_col": books.COST_AMOUNT_COL,
        "notice_columns": list(books.NOTICE_COLUMNS),
    }


def _rows(conn, book_id) -> dict:
    from bll import clock
    from bll.pricing import books

    admin = books.can_edit_prices()
    if admin and books.is_cost_book(conn, book_id):
        # 成本模型那本（2026-12-02）：一格一行、带改动记录（新的在前）
        return {
            "items": [{"id": int(r["id"]), "cells": list(books.item_cells(r))} for r in books.list_items(conn, book_id)],
            "rules": [{"id": int(r["id"]), "cells": list(r["cells"]), "name": r["name"], "history": list(r["history"])}
                      for r in books.cost_rows(conn, book_id, today=clock.now().date())],
            "cost": True, "suppliers": books.cost_suppliers(conn, book_id),
        }
    return {
        "items": [{"id": int(r["id"]), "cells": list(books.item_cells(r))} for r in books.list_items(conn, book_id)],
        # `name`：右键「问 AI」的问句里认它（同电脑版那一行的行缓存，`chat_text.default_question` 认 name）
        "rules": [{"id": int(r["id"]), "cells": list(books.rule_cells(r)), "name": str(r.get("name") or "")}
                  for r in books.list_rules(conn, book_id, admin=admin)],
        "cost": False,
    }


def _payload(conn, book_id) -> dict:
    from bll.pricing import books

    rows = books.list_books(conn, admin=books.can_edit_prices())
    ids = [int(r["id"]) for r in rows]
    if book_id not in ids:
        book_id = ids[0] if ids else None
    out = {"books": [{"id": int(r["id"]), "label": r["label"]} for r in rows], "book_id": book_id}
    out.update(_rows(conn, book_id))
    return out


@router.get("/prices/books")
def list_books(book_id: int | None = Query(None), user: WebUser = Depends(current_user)) -> dict:
    _gate()
    with open_conn() as conn:
        return _payload(conn, book_id)


class ItemBody(BaseModel):
    book_id: int | None = None
    product_config: str = ""
    config_pattern: str = ""
    thickness_mm: float = 0
    unit_price: float = 0
    area_min_m2: float = 0
    area_max_m2: float = 0
    min_charge_m2: float = 0


@router.post("/prices/items")
def add_item(body: ItemBody, user: WebUser = Depends(current_user)) -> dict:
    from bll.pricing import books

    _gate()
    with open_conn() as conn:
        ok, said = books.add_item(conn, body.book_id, product_config=body.product_config,
                                  config_pattern=body.config_pattern, thickness_mm=body.thickness_mm,
                                  unit_price=body.unit_price, area_min_m2=body.area_min_m2,
                                  area_max_m2=body.area_max_m2, min_charge_m2=body.min_charge_m2)
        out = _payload(conn, body.book_id)
    out.update(result=said, bad=not ok)
    return out


class RuleBody(BaseModel):
    book_id: int | None = None
    name: str = ""
    kind: str = ""
    amount: float = 0
    trigger: str = ""


@router.post("/prices/rules")
def add_rule(body: RuleBody, user: WebUser = Depends(current_user)) -> dict:
    from bll.pricing import books

    _gate()
    with open_conn() as conn:
        ok, said = books.add_rule(conn, body.book_id, name=body.name, kind=body.kind, amount=body.amount,
                                  trigger=body.trigger)
        out = _payload(conn, body.book_id)
    out.update(result=said, bad=not ok)
    return out


@router.post("/prices/new-book")
def new_book(user: WebUser = Depends(current_user)) -> dict:
    from bll.pricing import books

    _gate()
    with open_conn() as conn:
        book_id, said = books.new_book(conn)
        out = _payload(conn, book_id)
    out.update(result=said)
    return out


class SeedBody(BaseModel):
    kind: str
    order_id: int | None = None


@router.post("/prices/seed")
def seed(body: SeedBody, user: WebUser = Depends(current_user)) -> dict:
    """从合同建表 / 从料单建表（要挑一单）/ 导入成本模型价表（要管理员）。"""
    from bll.pricing import books, engine

    _gate()
    fns = {"contract": engine.seed_book_from_contract, "material": engine.seed_book_from_material_list}
    with open_conn() as conn:
        if body.kind == "cost":
            if not books.can_edit_prices():
                return {"result": books.COST_ADMIN_ONLY, "bad": True, **_payload(conn, None)}
            book_id, said = engine.seed_cost_model_book(conn)
        elif body.kind in fns:
            if body.order_id is None:
                raise bad_request(books.PICK_NO_ID)
            from web.server.routers.resources import _visible_order

            _visible_order(conn, int(body.order_id))
            book_id, said = fns[body.kind](conn, int(body.order_id))
        else:
            raise bad_request("没有这种建表办法。")
        out = _payload(conn, book_id)
    out.update(result=said, bad=book_id is None)
    return out


class DeleteBody(BaseModel):
    table: str
    ids: list[int] = Field(default_factory=list)
    book_id: int | None = None


@router.post("/prices/delete")
def delete_rows(body: DeleteBody, user: WebUser = Depends(current_user)) -> dict:
    """删除选中（只给管理员删、每条记一笔更改记录，都在 `engine.delete_price_rows` 一处）。"""
    from bll.pricing import books
    from bll.pricing.engine import delete_price_rows

    _gate()
    if body.table not in ("price_items", "price_rules"):
        raise bad_request("没有这张表。")
    with open_conn() as conn:
        said = delete_price_rows(conn, body.table, [int(i) for i in body.ids]) if body.ids else books.NO_ROW
        out = _payload(conn, body.book_id)
    out.update(result=said)
    return out


# ---------------------------------------------------------------- 成本模型那本：改价（2026-12-02）

class CostEditBody(BaseModel):
    rule_id: int
    text: str = ""
    book_id: int | None = None


@router.post("/prices/cost-edit")
def cost_edit(body: CostEditBody, user: WebUser = Depends(current_user)) -> dict:
    """改成本模型一格的金额（只给管理员，`price_updates.edit_amount` 记历史）。"""
    from bll.pricing import books

    _gate()
    with open_conn() as conn:
        ok, said = books.edit_cost(conn, body.rule_id, body.text)
        out = _payload(conn, body.book_id)
    out.update(result=said, bad=not ok)
    return out


class NoticeBody(BaseModel):
    token: str = ""          # 交上来的调价单（暂存号）
    text: str = ""           # 粘贴的调价通知
    supplier: str = ""
    valid_from: str = ""
    picks: list[int] = Field(default_factory=list)
    book_id: int | None = None


def _notice(conn, body: NoticeBody, user):
    from bll import clock
    from bll.pricing import books
    from web.server import staging

    path = ""
    if body.token and not body.text.strip():
        path = str(staging.take(user, [body.token])[0])
    return books.notice_plan(conn, path=path, text=body.text, supplier=body.supplier.strip(),
                             valid_from=body.valid_from.strip(), today=clock.now().date())


@router.post("/prices/notice/read")
def notice_read(body: NoticeBody, user: WebUser = Depends(current_user)) -> dict:
    """读调价单：哪几格从多少改到多少（不写库）。"""
    from bll.pricing import books

    _gate()
    if not books.can_edit_prices():
        raise forbidden(books.COST_ADMIN_ONLY)
    with open_conn() as conn:
        planned, supplier, valid_from, said = _notice(conn, body, user)
    return {"rows": books.notice_rows(planned), "supplier": supplier, "valid_from": valid_from, "result": said}


@router.post("/prices/notice/apply")
def notice_apply(body: NoticeBody, user: WebUser = Depends(current_user)) -> dict:
    """照勾着的那几格改（重读一遍再改：读的那一刻与点「改价」之间价表可能变了）。"""
    from bll.pricing import books
    from bll.pricing import price_updates as pu

    _gate()
    if not books.can_edit_prices():
        raise forbidden(books.COST_ADMIN_ONLY)
    with open_conn() as conn:
        planned, _supplier, _valid_from, _said = _notice(conn, body, user)
        chosen = [p for i, p in enumerate(planned) if i in set(body.picks) and p.action]
        _n, said = pu.apply(conn, chosen, source=pu.SOURCE_IMPORT, note="调价单")
        out = _payload(conn, body.book_id)
    out.update(result=said, bad=not chosen)
    return out


# ---------------------------------------------------------------- 成本模型系数、加一格（2026-12-03）

def _edit_gate() -> None:
    """看得到价、还要有「维护价格」（同电脑版两颗键开窗之前那一道；存 / 加时 bll 自己再判一次）。"""
    from bll.pricing import books

    _gate()
    if not books.can_edit_prices():
        raise forbidden(books.NO_PRICE_EDIT)


def _form_text(value) -> str:
    """一格数给人看的样子（同电脑版两扇窗的 `_text`）：空 / None 写空串，数照 6 位小数去尾零。"""
    from bll.numfmt import fmt_num

    if value is None or value == "":
        return ""
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return fmt_num(value, 6) or str(value)
    return str(value)


def _params_view(conn) -> dict:
    """表单那几格（名字、种类、下拉几项）、利润系数表的列、现在报价用的那一份（摆成表单上的样子）、改动记录。"""
    from bll.pricing import company_params as cp

    values = cp.form_values(conn)
    shown: dict = {}
    for sec, key, _name, kind in cp.FIELDS:
        v = (values.get(sec) or {}).get(key)
        if kind == "bool":
            got = bool(v) if v is not None else True
        elif kind == "choice":
            codes = [c for c, _n in cp.CHOICES[(sec, key)]]
            got = str(v or "") if str(v or "") in codes else codes[0]
        else:
            got = _form_text(v)
        shown.setdefault(sec, {})[key] = got
    profit = [{k: _form_text(row.get(k)) for k, _n in cp.PROFIT_COLUMNS}
              for row in ((values.get("cost_model") or {}).get("profit") or []) if isinstance(row, dict)]
    return {
        "title": cp.ROW_NAME,
        "fields": [{"section": sec, "key": key, "label": name, "kind": kind,
                    "choices": [{"value": c, "label": n} for c, n in cp.CHOICES.get((sec, key), ())]}
                   for sec, key, name, kind in cp.FIELDS],
        "profit_columns": [{"key": k, "label": n} for k, n in cp.PROFIT_COLUMNS],
        "values": shown, "profit": profit,
        "history": cp.history_lines(conn),
    }


@router.get("/prices/cost-params")
def cost_params(user: WebUser = Depends(current_user)) -> dict:
    """「成本模型系数」那扇窗摆的（同电脑版 `open_cost_params`）。"""
    _edit_gate()
    with open_conn() as conn:
        return _params_view(conn)


class CostParamsBody(BaseModel):
    #: 三段 {段: {键: 值}}；`cost_model.profit` 是利润系数表一行一档（同电脑版 `CostParamsDialog.params`）
    params: dict = Field(default_factory=dict)
    note: str = ""
    book_id: int | None = None


@router.post("/prices/cost-params", dependencies=WRITABLE)
def save_cost_params(body: CostParamsBody, user: WebUser = Depends(current_user)) -> dict:
    """「存」：`company_params.save` 判权限、核、记改动记录（同电脑版 `save_cost_params`）。没存成那一句交回窗底下。"""
    from bll.pricing import company_params as cp

    _gate()
    with open_conn() as conn:
        ok, said = cp.save(conn, dict(body.params or {}), note=str(body.note or "").strip())
        out = _payload(conn, body.book_id)
        out["params"] = _params_view(conn) if ok else None
    out.update(result=said, bad=not ok, ok=ok)
    return out


@router.get("/prices/cost-cell")
def cost_cell(rule_id: int | None = Query(None), user: WebUser = Depends(current_user)) -> dict:
    """「加一格」那扇窗：哪几类、每一类有哪几格（字的那几格带下拉：缺省几种 + 价表里写过的）、单位；
    给了 `rule_id`（成本模型那张表上选中的那一格）就照它先填好（同电脑版 `add_cost_cell`）。"""
    from bll.pricing import books
    from bll.pricing import cost_schema as cs
    from bll.pricing import price_updates as pu

    _edit_gate()
    with open_conn() as conn:
        book = pu.cost_book_id(conn)
        cells = pu.book_cells(conn, book) if book is not None else []
    template = None
    if rule_id is not None:
        hit = next((c for c in cells if int(c["rule_id"]) == int(rule_id)), None)
        if hit is not None and hit.get("charge") in cs.CHARGES:
            charge = str(hit["charge"])
            template = {"charge": charge, "amount": _form_text(hit.get("amount")),
                        "values": {k: _form_text(hit.get(k)) for k in cs.keys_of(charge) if _form_text(hit.get(k))}}
    return {
        "charges": [{"value": code, "label": zh, "unit": books.UNIT_ZH.get(cs.unit_of(code), ""),
                     "keys": [{"key": k, "label": cs.KEY_ZH.get(k, k), "numeric": k in cs.NUMERIC,
                               "suggest": [] if k in cs.NUMERIC else cs.suggestions(code, k, cells)}
                              for k in cs.keys_of(code)]}
                    for code, zh in cs.charge_list()],
        "template": template,
    }


class CostCellBody(BaseModel):
    charge: str = ""
    values: dict = Field(default_factory=dict)
    amount: str = ""
    book_id: int | None = None


@router.post("/prices/cost-cell", dependencies=WRITABLE)
def add_cost_cell(body: CostCellBody, user: WebUser = Depends(current_user)) -> dict:
    """「加上」：`price_updates.add_cell` 判权限、核、查重（同电脑版 `save_cost_cell`）。加上了交回成本模型那本、新的那一格的编号。"""
    from bll.pricing import price_updates as pu

    _gate()
    values = {str(k): ("" if v is None else str(v)) for k, v in dict(body.values or {}).items()}
    with open_conn() as conn:
        rule_id, said = pu.add_cell(conn, str(body.charge or ""), values, str(body.amount or "").strip())
        out = _payload(conn, pu.cost_book_id(conn) if rule_id is not None else body.book_id)
    out.update(result=said, bad=rule_id is None, added_id=rule_id)
    return out
