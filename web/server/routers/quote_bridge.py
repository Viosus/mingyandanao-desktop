"""手机报价：本机的手机服务端调的那几条，`/api/bridge/quote/*` 与 `/api/bridge/prices/*`（2026-12-04 报价改版第 8 条）。

手机 App 的报价页、录音时的实时报价卡、导出合同三处原先用手机服务端自己那一套（`server/quote.py` + 本地 `price_list`），
从这一版起都交给这里：App → 手机服务端（销售仓，零判据透传）→ 这个进程（跑本仓 HEAD 的 `bll/quote` 与 `bll/quote_core`）。
算价、品牌、利润系数、底价、存版的判据与电脑版、网页版报价页同一份（`bll/quote/mobile.py` 文件头写着交回去的样子）。

**门：只给本机的手机服务端，绝不对外**——同 `routers/mobile_bridge.py`（`bridge_user`：只认本机直连 + 这个人的 gls1、外协 403）。
另挂岗位那几道（同浏览器那一套）：

| 方法与路径 | 门 | 回应 |
|---|---|---|
| `GET /api/bridge/quote/meta` | 「报价」 | `{can_see, denied, can_save, can_edit_prices, can_admin, profit_default, names}` |
| `POST /api/bridge/quote/compute` | 「报价」+ 看价 | `quote_view`（不存） |
| `POST /api/bridge/quote/save` | 「存成报价文件」+ 看价 + 不是只读账号 | `quote_view`（`ok` 假 = 没存成，`said` 是原因） |
| `GET /api/bridge/quote/docs?q=` | 「报价」+ 看价 | `{columns, note, rows: [{id, title, customer, cells}]}` |
| `GET /api/bridge/quote/docs/{id}` | 「报价」+ 看价 | `quote_view` + `items`（存着的明细，照 order_item 的几格交回，手机好接着改） |
| `GET /api/bridge/prices/brands` | 「价目表」+ 维护价格 | 整张流动价格表（同 `routers/prices.py` 的 `/prices/brands`） |
| `POST /api/bridge/prices/brand-op` `{op, args}` | 同上 + 不是只读账号 | 同 `/prices/brand-op` |

请求体（compute / save）：`{items: [order_item]|null, text: "规格文字"|null, customer, title, brands: {类别键: 品牌名},
item_brands: {条目 key: {类别键: 品牌名}}, profit, item_profit: {条目 key: 系数}, doc_id|null}`。`items` 与 `text` 都给时两份并起来
（明细在前）。一行都没有 → 400；超过 `mobile.MAX_LINES` 行 → 413。品牌或利润系数核不过照样交回算好的那一份，`ok` 假、`said` 写原因。

这一版网页版有没有手机报价，手机服务端看 `GET /api/bridge/hello` 的 `features` 里有没有 `quote`（`mobile_bridge.BRIDGE_FEATURES`）。
零 Qt。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from web.server.db import bad_request, forbidden, open_conn
from web.server.deps import WebUser
from web.server.routers.mobile_bridge import bridge_user


def _quote_user(user: WebUser = Depends(bridge_user)) -> WebUser:
    """岗位用不了「报价」的人一律 403（同浏览器 `routers/quote.py` 整个 router 那道门）。"""
    from web.server.features import check

    check("pricing", user.ctx.identity)
    return user


def _see_gate() -> None:
    from bll.pricing import books

    if not books.can_see_price():
        raise forbidden(books.price_denied_text())


def _writable(user: WebUser) -> None:
    from bll.auth import limits

    if limits.read_only(user.ctx.identity):
        raise HTTPException(status_code=403, detail=limits.READ_ONLY_SAID + "。")


def _role() -> str:
    from bll.quote import service

    return service.current_role()


router = APIRouter()


class QuoteBody(BaseModel):
    items: list[dict] | None = None
    text: str | None = None
    customer: str = ""
    title: str = ""
    brands: dict = Field(default_factory=dict)
    item_brands: dict = Field(default_factory=dict)
    profit: str = ""
    item_profit: dict = Field(default_factory=dict)
    doc_id: int | None = None


def _items(body: QuoteBody) -> list:
    from bll.quote import inputs, mobile

    items, _said = inputs.items_from_order_items(body.items or [])
    if str(body.text or "").strip():
        more, _why = inputs.parse_pasted(str(body.text))
        taken = {i.key for i in items}
        for it in more:
            while it.key in taken:
                it.key += "_"
            taken.add(it.key)
            items.append(it)
    if not items and body.doc_id is None:
        raise bad_request(mobile.NO_LINES)
    if len(items) > mobile.MAX_LINES:
        raise HTTPException(status_code=413, detail=mobile.TOO_MANY)
    return items


def _picks(raw: dict) -> dict:
    return {str(k): str(v or "") for k, v in dict(raw or {}).items()}


def _session(conn, body: QuoteBody, items):
    from bll.quote import mobile

    return mobile.session_for(conn, items=items, customer=body.customer, title=body.title,
                              brands=_picks(body.brands),
                              item_brands={str(k): _picks(v) for k, v in dict(body.item_brands or {}).items()
                                           if isinstance(v, dict)},
                              profit=str(body.profit or ""),
                              item_profit={str(k): str(v or "") for k, v in dict(body.item_profit or {}).items()},
                              role=_role(), doc_id=body.doc_id)


@router.get("/bridge/quote/meta")
def bridge_quote_meta(user: WebUser = Depends(_quote_user)) -> dict:
    """手机报价页摆什么：能不能看价、能不能存、能不能改流动价格表，本厂缺省利润系数，界面上那几个名字。"""
    from bll.auth import features
    from bll.pricing import books, company_params
    from bll.widgets import quote_text as qt

    see = books.can_see_price()
    default = ""
    if see:
        with open_conn() as conn:
            got = (company_params.effective(conn) or {}).get("cost_model") or {}
        if got.get("profit_default") not in (None, ""):
            default = qt.coef_text(got.get("profit_default"))
    ident = user.ctx.identity
    return {"can_see": see, "denied": "" if see else books.price_denied_text(),
            "can_save": bool(see and features.allowed("pricing.save", ident)),
            "can_edit_prices": bool(features.allowed("pricing.prices", ident) and books.can_edit_prices()),
            "can_admin": books.can_admin(), "profit_default": default,
            "names": {k: qt.NAMES[k] for k in ("brands", "item_brands", "profit", "follow_default", "follow_quote")
                      if k in qt.NAMES}}


@router.post("/bridge/quote/compute")
def bridge_quote_compute(body: QuoteBody, user: WebUser = Depends(_quote_user)) -> dict:
    from bll.quote import mobile

    _see_gate()
    items = _items(body)
    with open_conn() as conn:
        s, why = _session(conn, body, items)
    return mobile.view_of(s, said=why, ok=not why)


@router.post("/bridge/quote/save")
def bridge_quote_save(body: QuoteBody, user: WebUser = Depends(_quote_user)) -> dict:
    from bll.quote import mobile
    from web.server.features import check

    check("pricing.save", user.ctx.identity)
    _writable(user)
    _see_gate()
    items = _items(body)
    with open_conn() as conn:
        s, why = _session(conn, body, items)
        if why:
            return mobile.view_of(s, said=why, ok=False)
        version, said = s.save(conn)
    return mobile.view_of(s, said=said, ok=version is not None)


@router.get("/bridge/quote/docs")
def bridge_quote_docs(q: str = Query(""), user: WebUser = Depends(_quote_user)) -> dict:
    from web.server.routers.quote import files

    _see_gate()
    return files(request=None, q=q, user=user)


def _item_out(item) -> dict:
    """存着的一条明细照 order_item 的几格交回（手机好接着改）。"""
    return {"key": item.key, "item_no": item.glass_no, "spec_text_raw": item.config,
            "width_mm": None if item.width_mm is None else float(item.width_mm),
            "height_mm": None if item.height_mm is None else float(item.height_mm),
            "qty": item.qty, "remark": item.remark}


@router.get("/bridge/quote/docs/{doc_id}")
def bridge_quote_doc(doc_id: int, user: WebUser = Depends(_quote_user)) -> dict:
    from bll.quote import mobile
    from bll.quote.session import QuoteSession

    _see_gate()
    s = QuoteSession()
    s.set_role(_role())
    with open_conn() as conn:
        ok, said, _files = s.open_doc(conn, int(doc_id), exists=lambda _p: False, where="手机上")
        if not ok:
            raise HTTPException(status_code=404, detail=said)
        s.compute(conn, reload_tables=True)
    out = mobile.view_of(s)
    out["items"] = [_item_out(i) for i in s.doc.items]
    out["item_brands"] = {k: dict(v) for k, v in s.doc.item_brands.items()}
    return out


def _prices_user(user: WebUser = Depends(_quote_user)) -> WebUser:
    """流动价格表：「价目表」这个子功能 + 维护价格（同浏览器 `routers/prices.py` 的 `_edit_gate`）。"""
    from bll.pricing import books
    from web.server.features import check

    check("pricing.prices", user.ctx.identity)
    if not books.can_edit_prices():
        raise forbidden(books.NO_PRICE_EDIT)
    return user


class BrandOpBody(BaseModel):
    op: str
    args: dict = Field(default_factory=dict)


@router.get("/bridge/prices/brands")
def bridge_brands(user: WebUser = Depends(_prices_user)) -> dict:
    from web.server.routers.prices import list_brands

    return list_brands(user=user)


@router.post("/bridge/prices/brand-op")
def bridge_brand_op(body: BrandOpBody, user: WebUser = Depends(_prices_user)) -> dict:
    from web.server.routers.prices import BrandOpBody as WebBody, brand_op

    _writable(user)
    return brand_op(WebBody(op=body.op, args=dict(body.args or {})), user=user)
