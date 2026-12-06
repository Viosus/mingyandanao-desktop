"""报价页「价目表」那一段（2026-10-27 网页版第 6 期在设置页；2026-12-04 报价改版挪回报价页，照电脑版
`activity/price_maintenance.py` 四个页签）。

2026-12-06（用户：「现在条目太多，需要有搜索条目的功能」「基价与加价规则的界面太过于抽象，人类无法理解使用逻辑」）：
- 「基价与加价规则」整页重排、改叫**约定价**（页签 key 仍是 `books`）：左边每一本价目表（给谁用、现在在不在用），右边「单价」
  「另加的费用」两张表、每条读成一句话，新增与修改都走带名字的小窗，底下一行试算。摆什么、每一句怎么读、小窗有哪几格、
  怎么存全在 `bll/pricing/agreed.py`（电脑版同一份），这里只转交：`prices/books?book_id=&q=`（`agreed.page`）、
  `prices/form`（三扇小窗的格子）、`prices/items` / `prices/rules`（体 `{book_id, id, values}`，带 `id` = 改这一条）、
  `prices/book`（改这一本）、`prices/trial`（`bll/quote/trial.book_trial`，不写库）；
- **三处搜索走服务端 `q`**，判据只在 bll（`bll/pricing/find.py`）：约定价 `agreed.page(..., q)`、加工费 `find.keep` 照
  `books.COST_FIND_COLS`、流动价格 `brand_table.flat_rows(query=q)`（搜到的「其他」成员那一行带 `hit`）。交回整张表的写接口也收 `q`、
  交回的照样筛过；带着搜索词而刚加 / 刚改的那一条被搜索词挡在外面时，交回没筛过的那一份并标 `dropped`（浏览器把搜索框清掉，
  同电脑版 `query_dropped`）；
- 权限（用户拍板）：新增一条、新建一本照旧只过看价闸门；修改、改这一本要「维护价格」（`books.update_*` 自己判，那一句照实交回）；
  删除照旧在 `engine.delete_price_rows`；
- **写库的接口全部挂 `WRITABLE`**（外协人员 403；原先 `new-book`、`seed`、`delete`、`cost-edit`、`notice/apply`、`items`、`rules` 没挂）；
- 成本价不漏给没有「维护价格」的人：`cost-edit`、`cost-cell`、加工费那一页的删除，没有这项权限时只交回那一句、不交加工费那张表
  （原先 `cost-cell` 被 bll 拒了之后照样把整张加工费交了回去）。

2026-12-04（用户：「把价目表从设置里转移到报价功能里面去维护」）：
- 岗位键 `pricing.prices`（老键 `settings.prices` 照认，`features.KEY_RENAMED`）；
- 「流动价格」（`bll/pricing/brand_table.py`，电脑版同一份）：`prices/brands` 读整张表（一行一行 + 每一类的样子），
  `prices/brand-op` 一条接口做加一类 / 改一类 / 删一类 / 加一个品牌 / 改价 / 单列出来 / 并回其他 / 设为缺省 / 改名 /
  其他里包含 / 删除 / 上移下移（`op` 只认 `BRAND_OPS` 里那几样）；调价单 `prices/notice/*` 改投到这张表；
- 「加工费」：`prices/fees` 只交成本模型那本（流动价格表那几类与退役的老格子不交，`books.cost_rows`）；
- 「本厂参数」：`prices/cost-params` 不再交利润系数表（存的时候 bll 把存着的原样带过去）。
流动价格、加工费、本厂参数只给有「维护价格」的人（`books.can_edit_prices`）。下面是原先的留档。

建表（从合同 / 从料单 / 导入成本模型价表）与删价目行在 `bll/pricing/engine.py`（删要「维护价格」、每条记一笔更改记录；
导入成本模型价表要「维护价格」）。**整组受看价权限门控**，没权限每个接口都回那一句原因（403）。
报价页里没有「当前单」：从合同 / 从料单建表先挑一单（浏览器那扇挑单窗，`resources` 的订单名册）。

2026-12-02 成本模型那本能改价：`prices/cost-edit` 改一格的金额；`prices/notice/read` 读调价单（交上来的文件号或粘贴的字）、
`prices/notice/apply` 照勾着的那几格改。读与写都在 `bll/pricing/books.py` / `price_updates.py`，电脑版同一份。

2026-12-03 工厂自己改价（只给有「维护价格」的人，`books.can_edit_prices`）：`prices/cost-params` 读 / 存成本模型系数、舍入口径、
起算面积 / 起步价 / 让价上限（`bll/pricing/company_params`）；`prices/cost-cell` 读加一格那扇窗的目录（`bll/pricing/cost_schema`）与
「照选中那一格先填好」、往成本模型那本加一格（`price_updates.add_cell`）。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from web.server.db import bad_request, forbidden, open_conn
from web.server.deps import WRITABLE, WebUser, current_user
from web.server.features import require_feature
from bll.pricing import brand_table as bt

# 岗位用不了「价目表」（`pricing.prices`，2026-12-04 前是设置页的 `settings.prices`）的人：整组接口 403、照实说一句；
# 看价权限那道闸照旧在后面
router = APIRouter(dependencies=[Depends(require_feature("pricing.prices"))])

#: 流动价格表能做的几样：op → (bll 函数名, 交过去的参数名)。浏览器交 {op, args}，只认这里有的
BRAND_OPS = {
    "add_category": ("add_category", ("kind", "name", "glass", "thickness_min", "thickness_max")),
    "edit_category": ("edit_category", ("cat", "name", "glass", "thickness_min", "thickness_max")),
    "delete_category": ("delete_category", ("cat",)),
    "add_brand": ("add_brand", ("cat", "brand", "amount", "members")),
    "edit_price": ("edit_price", ("rule_id", "amount", "valid_from")),
    "split": ("split_out", ("rule_id", "member", "amount")),
    "merge": ("merge_back", ("rule_id",)),
    "default": ("set_default", ("cat", "brand")),
    "rename": ("rename_brand", ("rule_id", "name")),
    "members": ("set_members", ("rule_id", "members")),
    "delete": ("delete_brand", ("rule_id",)),
    "move": ("move", ("rule_id", "delta")),
}
#: 流动价格表上做完之后「那一行还在不在眼前」要核一下的几样（带着搜索词时：新加的、改了名字的可能被搜索词挡住）
_BRAND_WATCHED = ("add_category", "add_brand", "split", "rename", "edit_category")
#: 小窗里几个名字连着写的那一格用什么隔开
_LIST_GAP = "、"


def _gate() -> None:
    from bll.pricing import books

    if not books.can_see_price():
        raise forbidden(books.price_denied_text())


def _edit_gate() -> None:
    """看得到价、还要有「维护价格」（同电脑版两颗键开窗之前那一道；存 / 加时 bll 自己再判一次）。"""
    from bll.pricing import books

    _gate()
    if not books.can_edit_prices():
        raise forbidden(books.NO_PRICE_EDIT)


@router.get("/prices/meta")
def meta(user: WebUser = Depends(current_user)) -> dict:
    from bll.pricing import agreed, books

    return {
        "names": dict(books.NAMES),
        # 约定价那一页（2026-12-06，`bll/pricing/agreed`，电脑版同一份）：三张表的表头、几颗键与小标题的名字
        "agreed_names": dict(agreed.NAMES),
        "book_columns": list(agreed.BOOK_COLUMNS), "item_columns": list(agreed.ITEM_COLUMNS),
        "rule_columns": list(agreed.RULE_COLUMNS),
        "can_see": books.can_see_price(),
        "denied": "" if books.can_see_price() else books.price_denied_text(),
        "can_admin": books.can_edit_prices(),
        # 有「维护价格」（2026-12-03）：流动价格、加工费、本厂参数三个页签，约定价的 修改 / 删除 / 改这一本
        "can_edit": books.can_edit_prices(),
        "cost_columns": list(books.COST_COLUMNS), "cost_amount_col": books.COST_AMOUNT_COL,
        "notice_columns": list(books.NOTICE_COLUMNS),
        # 流动价格那一页（2026-12-04）：列名、几颗键与几格的名字、能加的种类、原片颜色
        "brand_columns": list(bt.COLUMNS), "brand_names": dict(bt.NAMES),
        "brand_kinds": [{"value": k, "label": v} for k, v in bt.KIND_CHOICES], "glass_choices": list(bt.GLASS_CHOICES),
        "no_price_edit": books.NO_PRICE_EDIT,
    }


# ---------------------------------------------------------------- 约定价（2026-12-06，`bll/pricing/agreed.py`）

def _page_json(got: dict) -> dict:
    return {
        "books": [{"id": int(b["id"]), "cells": list(b["cells"]), "state": str(b["state"])} for b in got["books"]],
        "book_id": got["book_id"], "head": got["head"],
        "items": [{"id": int(r["id"]), "cells": list(r["cells"]), "text": r["text"]} for r in got["items"]],
        # `name`：右键「问 AI」的问句里认它（同电脑版那一行的行缓存，`chat_text.default_question` 认 name）
        "rules": [{"id": int(r["id"]), "cells": list(r["cells"]), "text": r["text"], "name": r["name"]}
                  for r in got["rules"]],
    }


def _agreed(conn, book_id=None, q: str = "") -> dict:
    from bll.pricing import agreed

    return _page_json(agreed.page(agreed.snapshot(conn), book_id, q))


def _agreed_after(conn, book_id, q: str = "", *, item=None, rule=None) -> dict:
    """写完之后交回的那一页（照搜索词筛过）。

    带着搜索词、而眼前那一本或刚加 / 刚改的那一条被搜索词挡在外面时：交回**没筛过**的那一页并标 `dropped`——浏览器把搜索框清掉
    （同电脑版 `query_dropped`；不然人加了一条却看不见它）。`item` / `rule`：那一条的编号，刚加的写 `"new"`（取这一本里编号最大的）。"""
    from bll.pricing import agreed

    snap = agreed.snapshot(conn)
    got = agreed.page(snap, book_id, q)
    if not str(q or "").strip():
        return _page_json(got)
    try:
        bid = int(book_id) if book_id is not None else None
    except (TypeError, ValueError):
        bid = None
    hidden = bid is not None and got["book_id"] != bid and any(int(b["id"]) == bid for b in snap.books)
    for want, pool, shown in ((item, snap.items, got["items"]), (rule, snap.rules, got["rules"])):
        if hidden or want is None or bid is None:
            continue
        ids = [int(r["id"]) for r in pool.get(bid, [])]
        target = (max(ids) if ids else None) if want == "new" else int(want)
        hidden = target is not None and target in ids and target not in {int(r["id"]) for r in shown}
    if not hidden:
        return _page_json(got)
    out = _page_json(agreed.page(snap, book_id, ""))
    out["dropped"] = True
    return out


@router.get("/prices/books")
def list_books(book_id: int | None = None, q: str = "", user: WebUser = Depends(current_user)) -> dict:
    """约定价那一页：左边每一本（给谁用、现在怎么样）、眼前那一本的抬头与两张表（每条读成一句话）。成本模型那本不在里面。"""
    _gate()
    with open_conn() as conn:
        return _agreed(conn, book_id, q)


def _form_json(spec: dict) -> dict:
    """小窗的格子（`agreed.*_form`）摆成浏览器认的样子：下拉项 `{value, label}`、几个名字的那一格连成一串、
    「只在另一格是这几个值时才摆」写成 `[那一格, [几个值]]`。"""
    fields = []
    for f in spec.get("fields") or ():
        value = f.get("value")
        if isinstance(value, (list, tuple)):
            value = _LIST_GAP.join(str(v) for v in value)
        when = tuple(f.get("shown_when") or ())
        fields.append({
            "key": str(f["key"]), "name": str(f["name"]), "kind": str(f.get("kind") or "text"),
            "value": "" if value is None else str(value),
            "options": [{"value": str(v), "label": str(n)} for v, n in (f.get("options") or ())],
            "shown_when": [str(when[0]), [str(x) for x in when[1]]] if len(when) == 2 else None,
        })
    return {"title": str(spec.get("title") or ""), "ok": str(spec.get("ok") or ""), "fields": fields}


@router.get("/prices/form")
def form(kind: str = "item", row_id: int | None = Query(None, alias="id"),
         book_id: int | None = None, user: WebUser = Depends(current_user)) -> dict:
    """约定价那三扇小窗摆哪几格：`kind=item` 单价 / `rule` 另加的费用（带 `id` = 改这一条，照它的现值先填好）、
    `book` 改这一本。不写库；能不能存由存的那一步判。"""
    from bll.pricing import agreed, books

    _gate()
    with open_conn() as conn:
        snap = agreed.snapshot(conn)
        if kind == "book":
            book = next((b for b in snap.books if book_id is not None and int(b["id"]) == int(book_id)), None)
            if book is None:
                raise bad_request(books.BOOK_GONE)
            spec = agreed.book_form(book, agreed.customer_names(conn))
        elif kind in ("item", "rule"):
            row = None
            if row_id is not None:
                pool = snap.items if kind == "item" else snap.rules
                row = next((r for rows in pool.values() for r in rows if int(r["id"]) == int(row_id)), None)
                if row is None:
                    raise bad_request(books.ROW_GONE)
            spec = agreed.item_form(row) if kind == "item" else agreed.rule_form(row)
        else:
            raise bad_request("没有这一扇窗。")
    return _form_json(spec)


class RowBody(BaseModel):
    book_id: int | None = None
    #: 给了 = 改这一条（要「维护价格」，bll 判）；没给 = 新增
    id: int | None = None
    #: 小窗里的那几格（`agreed.item_form` / `rule_form` 的 key → 人填的）
    values: dict = Field(default_factory=dict)
    q: str = ""


@router.post("/prices/items", dependencies=WRITABLE)
def save_item(body: RowBody, user: WebUser = Depends(current_user)) -> dict:
    """约定价的一条单价：新增或修改（`agreed.save_item`）。交回那一页与那一句。"""
    from bll.pricing import agreed

    _gate()
    with open_conn() as conn:
        ok, said = agreed.save_item(conn, body.book_id, dict(body.values or {}), item_id=body.id)
        mark = None if not ok else ("new" if body.id is None else body.id)
        out = _agreed_after(conn, body.book_id, body.q, item=mark)
    out.update(result=said, bad=not ok)
    return out


@router.post("/prices/rules", dependencies=WRITABLE)
def save_rule(body: RowBody, user: WebUser = Depends(current_user)) -> dict:
    """约定价的一条另加的费用：新增或修改（`agreed.save_rule`）。交回那一页与那一句。"""
    from bll.pricing import agreed

    _gate()
    with open_conn() as conn:
        ok, said = agreed.save_rule(conn, body.book_id, dict(body.values or {}), rule_id=body.id)
        mark = None if not ok else ("new" if body.id is None else body.id)
        out = _agreed_after(conn, body.book_id, body.q, rule=mark)
    out.update(result=said, bad=not ok)
    return out


class BookBody(BaseModel):
    book_id: int | None = None
    values: dict = Field(default_factory=dict)
    q: str = ""


@router.post("/prices/book", dependencies=WRITABLE)
def save_book(body: BookBody, user: WebUser = Depends(current_user)) -> dict:
    """「改这一本」：名字 / 给谁用 / 用不用（要「维护价格」，`books.update_book` 判）。"""
    from bll.pricing import agreed, books

    _gate()
    if body.book_id is None:
        raise bad_request(books.NO_BOOK)
    with open_conn() as conn:
        ok, said = agreed.save_book(conn, body.book_id, dict(body.values or {}))
        out = _agreed_after(conn, body.book_id, body.q)
    out.update(result=said, bad=not ok)
    return out


class TrialBody(BaseModel):
    book_id: int | None = None
    text: str = ""


@router.post("/prices/trial")
def trial(body: TrialBody, user: WebUser = Depends(current_user)) -> dict:
    """试算：拿一个规格照这一本价目表算一遍（`bll/quote/trial.book_trial`，不写库；成本层明细 bll 不交）。
    交回 {ok, said, lines, item_ids, rule_ids}——对上的单价、加上的费用的编号，浏览器在两张表里点亮。"""
    from bll.quote import trial as trial_mod

    _gate()
    with open_conn() as conn:
        got = trial_mod.book_trial(conn, body.book_id, body.text)
    return {"ok": bool(got.get("ok")), "said": str(got.get("said") or ""), "lines": [str(x) for x in got.get("lines") or ()],
            "item_ids": [int(i) for i in got.get("item_ids") or ()], "rule_ids": [int(i) for i in got.get("rule_ids") or ()]}


class NewBookBody(BaseModel):
    q: str = ""


@router.post("/prices/new-book", dependencies=WRITABLE)
def new_book(body: NewBookBody | None = None, user: WebUser = Depends(current_user)) -> dict:
    from bll.pricing import books

    _gate()
    with open_conn() as conn:
        book_id, said = books.new_book(conn)
        out = _agreed_after(conn, book_id, body.q if body is not None else "")
    out.update(result=said)
    return out


class SeedBody(BaseModel):
    kind: str
    order_id: int | None = None
    q: str = ""


@router.post("/prices/seed", dependencies=WRITABLE)
def seed(body: SeedBody, user: WebUser = Depends(current_user)) -> dict:
    """从合同建表 / 从料单建表（要挑一单；交回约定价那一页）/ 导入成本模型价表（要「维护价格」；交回加工费那张表）。"""
    from bll.pricing import books, engine

    _gate()
    fns = {"contract": engine.seed_book_from_contract, "material": engine.seed_book_from_material_list}
    with open_conn() as conn:
        if body.kind == "cost":
            if not books.can_edit_prices():
                return {"result": books.COST_ADMIN_ONLY, "bad": True}
            book_id, said = engine.seed_cost_model_book(conn)
            out = _fees(conn, body.q)
        elif body.kind in fns:
            if body.order_id is None:
                raise bad_request(books.PICK_NO_ID)
            from web.server.routers.resources import _visible_order

            _visible_order(conn, int(body.order_id))
            book_id, said = fns[body.kind](conn, int(body.order_id))
            out = _agreed_after(conn, book_id, body.q)
        else:
            raise bad_request("没有这种建表办法。")
    out.update(result=said, bad=book_id is None)
    return out


class DeleteBody(BaseModel):
    table: str
    ids: list[int] = Field(default_factory=list)
    book_id: int | None = None
    #: 加工费那一页删的（交回加工费那张表）；不是就交回约定价那一页
    fees: bool = False
    q: str = ""


@router.post("/prices/delete", dependencies=WRITABLE)
def delete_rows(body: DeleteBody, user: WebUser = Depends(current_user)) -> dict:
    """删除（要「维护价格」、每条记一笔更改记录，都在 `engine.delete_price_rows` 一处）。"""
    from bll.pricing import books
    from bll.pricing.engine import delete_price_rows

    _gate()
    if body.table not in ("price_items", "price_rules"):
        raise bad_request("没有这张表。")
    with open_conn() as conn:
        said = delete_price_rows(conn, body.table, [int(i) for i in body.ids]) if body.ids else books.NO_ROW
        if body.fees:
            out = _fees(conn, body.q) if books.can_edit_prices() else {}
        else:
            out = _agreed_after(conn, body.book_id, body.q)
    out.update(result=said)
    return out


# ---------------------------------------------------------------- 加工费：成本模型那本一格一行

def _fees(conn, q: str = "") -> dict:
    """「加工费」：成本模型那本一格一行（2026-12-04），照搜索词筛过（搜「哪一格」与「厂家」，`books.COST_FIND_COLS`）。
    **是内部成本价：调用方先核过「维护价格」才许交出去。**"""
    from bll import clock
    from bll.pricing import books, find
    from bll.pricing import price_updates as pu

    book = pu.cost_book_id(conn)
    rows = books.cost_rows(conn, book, today=clock.now().date()) if book is not None else []
    rows = find.keep(rows, q, lambda r: [r["cells"][i] for i in books.COST_FIND_COLS])
    return {
        "book_id": book, "cost": True, "items": [],
        "rules": [{"id": int(r["id"]), "cells": list(r["cells"]), "name": r["name"], "history": list(r["history"])}
                  for r in rows],
    }


@router.get("/prices/fees")
def list_fees(q: str = "", user: WebUser = Depends(current_user)) -> dict:
    _edit_gate()
    with open_conn() as conn:
        return _fees(conn, q)


class CostEditBody(BaseModel):
    rule_id: int
    text: str = ""
    book_id: int | None = None
    q: str = ""


@router.post("/prices/cost-edit", dependencies=WRITABLE)
def cost_edit(body: CostEditBody, user: WebUser = Depends(current_user)) -> dict:
    """改加工费一格的金额（要「维护价格」，`price_updates.edit_amount` 判、记历史）。交回加工费那张表与那一句。"""
    from bll.pricing import books

    _gate()
    with open_conn() as conn:
        ok, said = books.edit_cost(conn, body.rule_id, body.text)
        out = _fees(conn, body.q) if books.can_edit_prices() else {}
    out.update(result=said, bad=not ok)
    return out


# ---------------------------------------------------------------- 流动价格（2026-12-04）

def _brand_rows(blocks, q: str = "") -> list:
    """表上一行一行（「其他」的成员一律摆出来：浏览器自己收起 / 展开；带搜索词时只留搜得到的，搜到的成员那一行带 `hit`）。"""
    return [dict(r, cells=list(r["cells"])) for r in bt.flat_rows(
        blocks, expanded={b.rule_id for blk in blocks for b in blk.brands if b.members}, query=q)]


def _brands(conn, q: str = "") -> dict:
    from bll import clock

    blocks = bt.table(conn, clock.now().date())
    return {
        "rows": _brand_rows(blocks, q),
        "blocks": [{"cat": b.cat, "rule_id": b.rule_id, "name": b.name, "kind": b.kind, "kind_zh": b.kind_zh,
                    "glass": b.glass, "thickness_min": b.thickness_min, "thickness_max": b.thickness_max,
                    "default": b.default, "unit": b.unit,
                    "brands": [{"rule_id": x.rule_id, "brand": x.brand, "amount": x.amount, "members": list(x.members),
                                "history": list(x.history), "is_default": x.is_default,
                                "is_other": x.brand == bt.B.OTHER} for x in b.brands]}
                   for b in blocks],
    }


@router.get("/prices/brands")
def list_brands(q: str = "", user: WebUser = Depends(current_user)) -> dict:
    """整张流动价格表（行上有 `kind`=member 与它挂的那一行编号）；`q` 只留搜得到的行（`brand_table.flat_rows`）。
    `q` 的缺省写成普通的空串（不写 `Query("")`）：手机那座桥 `quote_bridge` 把这个函数当普通函数直接调。"""
    _edit_gate()
    with open_conn() as conn:
        return _brands(conn, q)


def _brand_seen(op: str, args: dict, res, out: dict) -> bool:
    """流动价格表上刚做完的那一样，它动的那一行还在不在交回的那几行里（只在带着搜索词时问）。"""
    rows = out["rows"]
    if op == "add_category":
        cat = next((b["cat"] for b in out["blocks"] if b["rule_id"] == res[0]), None)
        return any(r["cat"] == cat for r in rows)
    if op == "edit_category":
        return any(r["cat"] == args.get("cat") for r in rows)
    if op == "add_brand":
        name = str(args.get("brand") or "").strip()
        return any(r["kind"] == "brand" and r["cat"] == args.get("cat") and r["brand"] == name for r in rows)
    if op == "split":
        name = str(args.get("member") or "").strip()
        return any(r["kind"] == "brand" and r["brand"] == name for r in rows)
    if op == "rename":
        return any(r["kind"] == "brand" and r["rule_id"] == args.get("rule_id") for r in rows)
    return True


class BrandOpBody(BaseModel):
    op: str
    args: dict = Field(default_factory=dict)
    q: str = ""


@router.post("/prices/brand-op", dependencies=WRITABLE)
def brand_op(body: BrandOpBody, user: WebUser = Depends(current_user)) -> dict:
    """流动价格表上做一件事（判权限、核、记历史全在 `brand_table`）；交回整张表（照搜索词筛过）与那一句。"""
    _edit_gate()
    got = BRAND_OPS.get(str(body.op or ""))
    if got is None:
        raise bad_request("没有这一样。")
    fn_name, keys = got
    args = dict(body.args or {})
    kwargs = {k: args[k] for k in keys if k in args}
    for k in ("rule_id", "delta"):
        if k in kwargs:
            try:
                kwargs[k] = int(kwargs[k])
            except (TypeError, ValueError):
                raise bad_request("编号不对。") from None
    if "members" in kwargs and not isinstance(kwargs["members"], list):
        kwargs["members"] = [x.strip() for x in str(kwargs["members"] or "").replace("，", "、").replace(",", "、")
                             .split("、") if x.strip()]
    fn = getattr(bt, fn_name)
    with open_conn() as conn:
        try:
            res = fn(conn, **kwargs)
        except TypeError:
            raise bad_request("少了几格。") from None
        ok = res[0] is not None and res[0] is not False
        out = _brands(conn, body.q)
        if ok and str(body.q or "").strip() and body.op in _BRAND_WATCHED and not _brand_seen(body.op, kwargs, res, out):
            # 刚加的 / 刚改名的那一行被搜索词挡住了：交回没筛过的，浏览器把搜索框清掉
            out = _brands(conn)
            out["dropped"] = True
    out.update(result=res[1], bad=not ok)
    return out


class NoticeBody(BaseModel):
    token: str = ""          # 交上来的调价单（暂存号）
    text: str = ""           # 粘贴的调价通知
    supplier: str = ""
    valid_from: str = ""
    picks: list[int] = Field(default_factory=list)
    book_id: int | None = None
    q: str = ""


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
    """读调价单：流动价格表哪几行从多少改到多少（不写库；2026-12-04 起改投到流动价格表）。"""
    from bll.pricing import books

    _edit_gate()
    with open_conn() as conn:
        planned, supplier, valid_from, said = _notice(conn, body, user)
    return {"rows": books.notice_rows(planned), "supplier": supplier, "valid_from": valid_from, "result": said}


@router.post("/prices/notice/apply", dependencies=WRITABLE)
def notice_apply(body: NoticeBody, user: WebUser = Depends(current_user)) -> dict:
    """照勾着的那几行改（重读一遍再改：读的那一刻与点「改价」之间表可能变了）。交回整张流动价格表（照搜索词筛过）。"""
    from bll.pricing import books

    _edit_gate()
    with open_conn() as conn:
        planned, _supplier, _valid_from, _said = _notice(conn, body, user)
        chosen = [p for i, p in enumerate(planned) if i in set(body.picks) and p.action]
        _n, said = books.apply_notice(conn, chosen, note="调价单")
        out = _brands(conn, body.q)
    out.update(result=said, bad=not chosen)
    return out


# ---------------------------------------------------------------- 成本模型系数、加一格（2026-12-03）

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
    """表单那几格（名字、种类、下拉几项）、现在报价用的那一份（摆成表单上的样子）、改动记录。
    利润系数表 2026-12-04 起不交（表单上只有缺省利润系数；存的时候 bll 把存着的那张原样带过去）。"""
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
    return {
        "title": cp.ROW_NAME,
        "fields": [{"section": sec, "key": key, "label": name, "kind": kind,
                    "choices": [{"value": c, "label": n} for c, n in cp.CHOICES.get((sec, key), ())]}
                   for sec, key, name, kind in cp.FIELDS],
        "values": shown,
        "history": cp.history_lines(conn),
    }


@router.get("/prices/cost-params")
def cost_params(user: WebUser = Depends(current_user)) -> dict:
    """「成本模型系数」那扇窗摆的（同电脑版 `open_cost_params`）。"""
    _edit_gate()
    with open_conn() as conn:
        return _params_view(conn)


class CostParamsBody(BaseModel):
    #: 三段 {段: {键: 值}}（同电脑版 `CostParamsForm.params`；不带利润系数表）
    params: dict = Field(default_factory=dict)
    note: str = ""
    book_id: int | None = None


@router.post("/prices/cost-params", dependencies=WRITABLE)
def save_cost_params(body: CostParamsBody, user: WebUser = Depends(current_user)) -> dict:
    """「存」：`company_params.save` 判权限、核、记改动记录（同电脑版 `save_cost_params`）。没存成那一句交回窗底下。"""
    from bll.pricing import company_params as cp

    _gate()
    with open_conn() as conn:
        params = dict(body.params or {})
        (params.get("cost_model") or {}).pop("profit", None)     # 表单上没有了：照存着的带过去（bll）
        ok, said = cp.save(conn, params, note=str(body.note or "").strip())
        out = {"params": _params_view(conn) if ok else None}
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
    q: str = ""


@router.post("/prices/cost-cell", dependencies=WRITABLE)
def add_cost_cell(body: CostCellBody, user: WebUser = Depends(current_user)) -> dict:
    """「加上」：`price_updates.add_cell` 判权限、核、查重（同电脑版 `save_cost_cell`）。加上了交回加工费那张表（照搜索词筛过；
    新的那一格被搜索词挡住时交回没筛过的并标 `dropped`）与新的那一格的编号。没有「维护价格」的只交回那一句。"""
    from bll.pricing import books
    from bll.pricing import price_updates as pu

    _gate()
    values = {str(k): ("" if v is None else str(v)) for k, v in dict(body.values or {}).items()}
    with open_conn() as conn:
        rule_id, said = pu.add_cell(conn, str(body.charge or ""), values, str(body.amount or "").strip())
        out: dict = {}
        if books.can_edit_prices():
            out = _fees(conn, body.q)
            if rule_id is not None and str(body.q or "").strip() and all(r["id"] != rule_id for r in out["rules"]):
                out = _fees(conn)
                out["dropped"] = True
    out.update(result=said, bad=rule_id is None, added_id=rule_id)
    return out
