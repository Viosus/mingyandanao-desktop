"""报价页（2026-10-27 网页版第 6 期），照电脑版 `activity/pricing_activity.py` 的两段：**报价**（放图纸和规格进去直接出价）
与**报价文件**（存下来的那些）。

真干活的都是 bll（与电脑版同一份）：眼前这一份报价的状态与判据在 `bll/quote/session.py`（每人一个，放在这个进程的内存里），
算、存、删、转订单在 `bll/quote/service.py`，字在 `bll/widgets/quote_text.py`，读框里的东西是 `bll/quote/inputs.items_from_sources`。

- **框里的文件是来源**（同核对页）：`lib-<文件编号>`（库里的，读的时候取回来、按原名挂一份）或 `staged-<号>`（交上来还在暂存的）。
  报价单存下来的 `source_files` 记的就是来源（`[{path: "lib-12", name}]`），再打开时还在的放回框里；电脑版存的那份记的是本机路径，
  在这里一律算「原件不在服务器上」。
- **读是一件后台任务**（读图纸要几秒）：交上来框里那几份与规格，服务端按代次丢掉过时的那一趟（同电脑版 `_read_gen`）；
  只有规格时也走任务（统一一条路）。
- **整页受看价权限门控**（`books.can_see_price`）：没权限每个接口都回那一句原因（403），一个数都不交。
- **回程**：资源页出单发现没价转过来时（`return_to=orders_export`、`doc`），`quote/finish-return` 照电脑版 `finish_and_return`
  判、没存的先存一版，交回要跳的那一页（资源页 `focus=export`）。
- 服务器上的路径一律不交给浏览器（换成原名，同核对页 `_plain`）。
- **品牌与利润系数**（2026-12-04 报价改版，同电脑版条目框那两格）：状态里带 `profit`（利润系数那一格摆的）与 `brands`
  （这一单用到的流动价格表那几类：名字、能选的品牌、缺省、选着的；**没有价**）；`quote/brands` 交 {类别键: 品牌名}
  （带 `item_key` = 那一条单换，同时可带那一条的 `profit`），`quote/profit` 改这一单的利润系数，`quote/item-brands` 读某一条的。
  原先的 `quote/supplier`（原片厂家）删了。价目表那一段（`focus=prices`）在 `routers/prices.py`。
- **「新报价」**（2026-12-03，同电脑版 `quote_workbench.new_quote`）：`quote/new` 清掉框、规格、名称、客户与眼前这一份；
  眼前这一份改过没存（`QuoteSession.needs_new_ask`）就先交回要问的那一句（`ask`），浏览器问完带 `confirm` 再交。
"""

from __future__ import annotations

import threading
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from web.server import staging
from web.server.db import bad_request, forbidden, open_conn
from web.server.deps import WebUser, current_user
from web.server.routers.check import _named_link, _plain, _swaps
from web.server.routers.preview import parse_source
from web.server.routers.resources import _file_row, _visible_order
from web.server.features import require_feature

# 岗位用不了「报价」这一页的人（2026-11-02，`bll/auth/features`）：整个 router 403、照实说一句；
# 存成报价文件 / 转成订单 / 删除报价文件三条各在那一条接口上再拦一道
router = APIRouter(dependencies=[Depends(require_feature("pricing"))])

#: 规格停笔多久才读（毫秒；同电脑版 `quote_workbench.NOTES_DEBOUNCE_MS`）
NOTES_DEBOUNCE_MS = 800
FETCH_VERB = "正在取回文件"
READ_VERB = "正在读文件"
MAX_SOURCES = 60
#: 网页版报价单里记的原件在服务器上不在了时那一句的「在哪」
WHERE = "服务器上"


class _UserQuote:
    """一个人眼前的报价（进程内存；服务进程重启就空了，同对话那一份的口径）。"""

    def __init__(self) -> None:
        from bll.quote.session import QuoteSession

        self.lock = threading.RLock()
        self.session = QuoteSession()
        #: 框里那几份：[{src, name, sheets, note}]
        self.sources: list[dict] = []
        self.text = ""
        self.read_gen = 0
        #: 从资源页出单转过来的回程（`return_to`、`doc`、那一单）
        self.return_to = ""
        self.return_doc = "order"
        self.order_id: int | None = None


_STATE_LOCK = threading.Lock()


def _mine(request: Request, user: WebUser) -> _UserQuote:
    """这个人眼前的报价（挂在这个应用实例上：一家公司一个进程，测试里每个应用各一份）。"""
    state = request.app.state.brain
    with _STATE_LOCK:
        quotes = getattr(state, "quotes", None)
        if quotes is None:
            quotes = state.quotes = {}
        got = quotes.get(user.key)
        if got is None:
            got = quotes[user.key] = _UserQuote()
        return got


def _gate() -> None:
    from bll.pricing import books

    if not books.can_see_price():
        raise forbidden(books.price_denied_text())


def _role() -> str:
    from bll.quote import service

    return service.current_role()


# ---------------------------------------------------------------- 交给浏览器的样子

def state_payload(uq: _UserQuote) -> dict:
    from bll.widgets import quote_text as qt

    s = uq.session
    doc = s.doc
    items = s.items()
    view = qt.annotate(s.view()) if s.has_quote() else {}
    configs = sorted({i["config"] for i in items if i.get("config")})
    return {
        "sources": [{"src": x["src"], "name": x["name"], "note": x.get("note") or "", "sheets": x.get("sheets")}
                    for x in uq.sources],
        "text": uq.text,
        "has_quote": s.has_quote(),
        "doc_id": doc.id if doc is not None else None,
        "title": doc.title if doc is not None else "",
        "customer": doc.customer if doc is not None else "",
        # 利润系数那一格与「品牌」那一行（2026-12-04，`QuoteSession.profit_text` / `brand_rows`；只有名字没有价）
        "profit": s.profit_text() if doc is not None else "",
        "brands": s.brand_rows() if doc is not None else [],
        "brands_line": qt.brands_line(s.brand_rows()) if doc is not None else "",
        "total_text": s.total_text(),
        "total_missing": bool(s.has_quote() and s.computed.ledger.total is None),
        "warnings": s.warnings_line(),
        "items": items,
        "count_text": s.count_text(),
        "view": view,
        "last": {c: s.last_line(c) for c in configs if s.last_line(c)},
        "kb": {"count": len(s.kb_pages) if doc is not None else 0, "why": s.kb_why,
               "label": qt.knowledge_button(len(s.kb_pages) if doc is not None else 0),
               "show": bool(doc is not None and (s.kb_pages or s.kb_why))},
        "saved": s.is_saved(),
        "returning": _return_view(uq),
    }


def _return_view(uq: _UserQuote) -> dict | None:
    from bll.widgets import quote_text as qt

    if uq.return_to != "orders_export":
        return None
    bad = uq.session.missing_count() if _quote_is_this_order(uq) else 0
    return {"action": qt.return_action(uq.return_doc), "extra": qt.return_extra(bad)}


def _quote_is_this_order(uq: _UserQuote) -> bool:
    s = uq.session
    return (uq.order_id is not None and s.has_quote() and s.doc.order_id is not None
            and int(s.doc.order_id) == int(uq.order_id))


def _ok(uq: _UserQuote, said: str = "", *, bad: bool = False) -> dict:
    return {"state": state_payload(uq), "result": said, "bad": bad}


# ---------------------------------------------------------------- 名字

@router.get("/quote/meta")
def meta(request: Request, user: WebUser = Depends(current_user)) -> dict:
    from bll.pricing import books
    from bll.widgets import quote_text as qt

    return {
        "sections": [{"key": k, "label": v} for k, v in qt.SECTIONS],
        "price_tabs": [{"key": k, "label": v} for k, v in qt.PRICE_TABS],
        "price_tab_aliases": dict(qt.PRICE_TAB_ALIASES),
        "file_columns": list(qt.FILE_COLUMNS),
        "names": dict(qt.NAMES, source_box=qt.SOURCE_BOX, spec=qt.SPEC, new_quote=qt.NEW_QUOTE),
        "debounce_ms": NOTES_DEBOUNCE_MS,
        "can_see": books.can_see_price(),
        "denied": "" if books.can_see_price() else books.price_denied_text(),
        "can_admin": books.can_admin(),
        "page_title": "报价",
    }


@router.get("/quote/state")
def get_state(request: Request, user: WebUser = Depends(current_user)) -> dict:
    _gate()
    uq = _mine(request, user)
    with uq.lock:
        uq.session.set_role(_role())
        if uq.session.has_quote():
            # 从设置页改完价目表回来：眼前这一份按现在的价目表重算（同电脑版进页 `recompute_with`）
            with open_conn() as conn:
                uq.session.compute(conn, reload_tables=True)
        return _ok(uq)


# ---------------------------------------------------------------- 框里的东西

class Source(BaseModel):
    src: str
    name: str = ""
    sheets: list[str] | None = None


class SourcesBody(BaseModel):
    sources: list[Source] = Field(default_factory=list)
    text: str = ""
    title: str = ""
    customer: str = ""


@router.post("/quote/sources")
def set_sources(body: SourcesBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """框里的文件与规格变了：读成条目、算价（任务）。交回任务号；没东西可读时当场收起。"""
    from bll.ai.tools import name_of

    _gate()
    if len(body.sources) > MAX_SOURCES:
        raise bad_request("一次交上来的文件太多了，没有读。")
    uq = _mine(request, user)
    plan: list[dict] = []
    with open_conn() as conn:
        for s in body.sources:
            kind, value = parse_source(s.src)
            if kind == "lib":
                row = _file_row(conn, int(value))
                plan.append({"src": s.src, "fid": int(value), "name": name_of(row) or s.name or f"文件{value}",
                             "size": int(row.get("size_bytes") or 0), "sheets": s.sheets})
            else:
                path = staging.take(user, [value])[0]
                plan.append({"src": s.src, "path": path, "name": s.name or path.name, "sheets": s.sheets})
    with uq.lock:
        uq.read_gen += 1
        gen = uq.read_gen
        uq.sources = [{"src": p["src"], "name": p["name"], "sheets": p["sheets"], "note": ""} for p in plan]
        uq.text = str(body.text or "")
        text, title, customer = uq.text, body.title, body.customer
    role = _role()

    def work(job):
        from bll.formats import sheet_pick
        from bll.pricing import engine
        from bll.quote.inputs import items_from_sources
        from bll.store import blobs, db
        from bll.widgets import quote_text as qt

        paths: list[str] = []
        names: dict = {}
        picks: dict = {}
        srcs: dict = {}
        failed: list[str] = []
        lib = [it for it in plan if "fid" in it]
        if lib:
            conn = db.connect()
            try:
                total = sum(int(it["size"]) for it in lib)
                done_before = 0
                for it in lib:
                    if job.should_stop():
                        return {"stopped": True}

                    def shifted(sent, one_total, *_a, base=done_before, who=it["name"]):
                        if total:
                            job.progress(done=min(total, base + max(0, int(sent))), total=total, label=who,
                                         verb=FETCH_VERB)
                        else:
                            job.progress(done=int(sent), total=int(one_total or 0), label=who, verb=FETCH_VERB)

                    try:
                        local, why = blobs.materialize(conn, {"id": it["fid"]}, progress=shifted)
                    except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
                        import sys

                        print(f"[web.quote] 取文件失败 {it['fid']}: {exc!r}", file=sys.stderr, flush=True)
                        local, why = "", "取这份文件时出错了"
                    done_before += int(it["size"])
                    if not local:
                        failed.append(f"{it['name']}（{why or '找不到实体'}）")
                        it["path"] = None
                        continue
                    it["path"] = _named_link(it["fid"], it["name"], Path(str(local)))
            finally:
                conn.close()
        for it in plan:
            if not it.get("path"):
                continue
            p = str(it["path"])
            paths.append(p)
            names[p] = it["name"]
            srcs[p] = it["src"]
            if it.get("sheets") is not None:
                picks[p] = list(it["sheets"])
        job.progress(phase="reading", text=READ_VERB)
        counts: dict = {}
        prefer = engine.load_quote_params().rounding == "area_first"
        if paths or text.strip():
            with sheet_pick.only(picks):
                items, problems = items_from_sources(paths, text, names=names, prefer_given_area=prefer,
                                                     counts=counts)
        else:
            items, problems = [], []
        if failed:
            problems = list(problems) + ["没取回来：" + "；".join(failed)]
        entries = dict(qt.read_entries(paths, names, counts, problems))
        swaps = _swaps({p: {"name": names[p]} for p in paths})
        with uq.lock:
            if gen != uq.read_gen:
                return {"stale": True}                 # 框里又变了 / 换了一份：这一趟作废
            uq.session.set_role(role)
            for x in uq.sources:
                local = next((p for p, s in srcs.items() if s == x["src"]), None)
                x["note"] = entries.get(local, "") if local else "没取回来"
            kept = uq.session.take_items(items, paths=paths, names=names, text=text, title=title,
                                         customer=customer)
            said = ""
            if not kept:
                said = qt.problems_said(problems) if problems else ""
            else:
                # 报价单里记来源（lib- / staged-），不记服务器上的路径
                doc = uq.session.doc
                doc.source_files = [{"path": x["src"], "name": x["name"]} for x in uq.sources]
                doc.source_path = uq.sources[0]["src"] if uq.sources else ""
                with open_conn() as conn:
                    why = uq.session.after_change(conn, reload_tables=True)
                said = why or qt.read_said(len(items), problems)
            return _plain(_ok(uq, said), swaps)

    state = request.app.state.brain
    return {"job_id": state.jobs.submit(user.key, "quote_read", work, heavy=True).id}


# ---------------------------------------------------------------- 人点的

class TextBody(BaseModel):
    text: str = ""


@router.post("/quote/title")
def set_title(body: TextBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    _gate()
    uq = _mine(request, user)
    with uq.lock:
        if uq.session.set_title(body.text):
            with open_conn() as conn:
                why = uq.session.persist_draft(conn)
            return _ok(uq, why, bad=bool(why))
        return _ok(uq)


@router.post("/quote/customer")
def set_customer(body: TextBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    _gate()
    uq = _mine(request, user)
    with uq.lock:
        uq.session.set_role(_role())
        with open_conn() as conn:
            uq.session.set_customer(conn, body.text)
        return _ok(uq)


class BrandsBody(BaseModel):
    #: {类别键: 品牌名}（空 = 这一单跟缺省 / 这一条跟这一单）
    picks: dict = Field(default_factory=dict)
    #: 给了就是那一条单换
    item_key: str = ""
    #: 那一条的利润系数（只在 item_key 给了时认；None = 不动）
    profit: str | None = None


@router.post("/quote/brands")
def set_brands(body: BrandsBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """品牌窗点「确定」（同电脑版 `quote_workbench.apply_brands`）：只重算一遍。"""
    _gate()
    uq = _mine(request, user)
    picks = {str(k): str(v or "") for k, v in dict(body.picks or {}).items()}
    with uq.lock:
        uq.session.set_role(_role())
        with open_conn() as conn:
            _changed, why = uq.session.set_brands(conn, picks, item_key=str(body.item_key or ""))
            if body.profit is not None and body.item_key and not why:
                _more, why = uq.session.set_item_profit(conn, str(body.item_key), str(body.profit))
        return _ok(uq, why, bad=bool(why))


@router.post("/quote/profit")
def set_profit(body: TextBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """这一单的利润系数（空 = 用本厂缺省）；核不过回那一句（同电脑版 `_on_profit_edited`）。"""
    _gate()
    uq = _mine(request, user)
    with uq.lock:
        uq.session.set_role(_role())
        with open_conn() as conn:
            _changed, why = uq.session.set_profit(conn, body.text)
        return _ok(uq, why, bad=bool(why))


@router.get("/quote/item-brands")
def item_brands(key: str, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """某一条的品牌与系数那扇窗摆的（第一项写「跟这一单（X）」由浏览器照 `quote_chosen` 拼）。"""
    _gate()
    uq = _mine(request, user)
    with uq.lock:
        return {"rows": uq.session.item_brand_rows(str(key)), "profit": uq.session.item_profit_text(str(key))}


class ValueBody(BaseModel):
    key: str
    text: str = ""


@router.post("/quote/value")
def set_value(body: ValueBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    _gate()
    uq = _mine(request, user)
    with uq.lock:
        uq.session.set_role(_role())
        with open_conn() as conn:
            ok, said = uq.session.set_value(conn, body.key, body.text)
        return _ok(uq, said, bad=not ok)


class KeyBody(BaseModel):
    key: str


@router.post("/quote/reset")
def reset_value(body: KeyBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    _gate()
    uq = _mine(request, user)
    with uq.lock:
        with open_conn() as conn:
            said = uq.session.reset_value(conn, body.key)
        return _ok(uq, said)


class ConfirmBody(BaseModel):
    key: str = ""
    yes: bool = True
    all: bool = False


@router.post("/quote/confirm")
def confirm(body: ConfirmBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    _gate()
    uq = _mine(request, user)
    with uq.lock:
        if body.all:
            uq.session.confirm_all()
        elif body.key:
            uq.session.confirm(body.key, body.yes)
        with open_conn() as conn:
            why = uq.session.persist_draft(conn)
        return _ok(uq, why, bad=bool(why))


class WholeBody(BaseModel):
    name: str = ""
    amount: str = ""


@router.post("/quote/whole")
def whole_item(body: WholeBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    _gate()
    uq = _mine(request, user)
    with uq.lock:
        with open_conn() as conn:
            said = uq.session.set_whole_item(conn, body.name, body.amount)
        from bll.widgets import quote_text as qt

        return _ok(uq, said, bad=said != qt.whole_said(body.name, body.amount))


@router.post("/quote/discount")
def discount(request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「让价」：没有这一格就加一格 0（浏览器接着在计算明细里打开它来改）。"""
    _gate()
    uq = _mine(request, user)
    with uq.lock:
        with open_conn() as conn:
            why = uq.session.ensure_discount(conn)
        out = _ok(uq, why, bad=bool(why))
        out["edit_key"] = "" if why else "discount"
        return out


class SaveBody(BaseModel):
    title: str = ""
    customer: str = ""


@router.post("/quote/save", dependencies=[Depends(require_feature("pricing.save"))])
def save(body: SaveBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    _gate()
    uq = _mine(request, user)
    with uq.lock:
        uq.session.set_role(_role())
        uq.session.take_fields(body.title, body.customer)
        with open_conn() as conn:
            version, said = uq.session.save(conn)
        return _ok(uq, said, bad=version is None)


class NewBody(BaseModel):
    confirm: bool = False


@router.post("/quote/new")
def new_quote(body: NewBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「新报价」：眼前这一份改过没存先回要问的那一句（问题 + 对象名，同电脑版 `_new_confirm`）；
    不用问或带了 `confirm` 就清掉（在读的那一趟作废），交回空的状态与那一句结果。不碰库。"""
    from bll.widgets import quote_text as qt

    _gate()
    uq = _mine(request, user)
    with uq.lock:
        s = uq.session
        if s.needs_new_ask() and not body.confirm:
            title = (s.doc.title if s.doc is not None else "") or qt.NO_QUOTE
            return {"ask": qt.NEW_ASK.format(title=title), "title": qt.NEW_QUOTE}
        uq.read_gen += 1                          # 在读的那一趟作废
        s.clear()
        uq.sources = []
        uq.text = ""
        return _ok(uq, qt.NEW_SAID)


# ---------------------------------------------------------------- 开一份

def _source_alive(user: WebUser, conn, src: str) -> bool:
    try:
        kind, value = parse_source(src)
    except Exception:  # noqa: BLE001 - 电脑版存的本机路径：不是来源
        return False
    try:
        if kind == "lib":
            _file_row(conn, int(value))
        else:
            staging.take(user, [value])
        return True
    except Exception:  # noqa: BLE001 - 不在了 / 看不见
        return False


def _after_open(uq: _UserQuote, files: list[dict]) -> None:
    doc = uq.session.doc
    uq.read_gen += 1                          # 在读的那一趟作废
    uq.sources = [{"src": f["path"], "name": f["name"], "sheets": None, "note": ""} for f in files]
    uq.text = doc.source_text if (doc is not None and uq.session.from_box) else ""


class OpenBody(BaseModel):
    doc_id: int


@router.post("/quote/open")
def open_doc(body: OpenBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """打开一份存过的报价文件（「报价文件」里双击 / 右键「打开」）：还在的原件放回框里，不重读。"""
    _gate()
    uq = _mine(request, user)
    with uq.lock:
        uq.session.set_role(_role())
        with open_conn() as conn:
            ok, said, files = uq.session.open_doc(conn, body.doc_id, exists=lambda p: _source_alive(user, conn, p),
                                                  where=WHERE)
        if ok:
            _after_open(uq, files)
        return _ok(uq, said, bad=not ok)


class OrderBody(BaseModel):
    order_id: int
    return_to: str = ""
    doc: str = ""


@router.post("/quote/open-order")
def open_order(body: OrderBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """带着一单进门（资源页文件夹那一行「报价」、「更多」→「报价」、出单发现没价转过来）：这一单有报价文件就开最近那一份，
    没有就照它的料单建一份（先不存）。`return_to=orders_export` 时记下回程。"""
    _gate()
    uq = _mine(request, user)
    with uq.lock:
        uq.session.set_role(_role())
        with open_conn() as conn:
            _visible_order(conn, body.order_id)
            why = uq.session.open_order(conn, body.order_id)
            files = [f for f in (uq.session.doc.source_files if uq.session.doc else [])
                     if _source_alive(user, conn, str(f.get("path") or ""))]
        uq.order_id = int(body.order_id)
        uq.return_to = str(body.return_to or "").strip()
        if body.doc:
            uq.return_doc = "contract" if body.doc == "contract" else "order"
        if not why:
            _after_open(uq, [{"path": str(f["path"]), "name": str(f.get("name") or "")} for f in files])
        return _ok(uq, why, bad=bool(why))


@router.post("/quote/finish-return")
def finish_return(request: Request, user: WebUser = Depends(current_user)) -> dict:
    """提示条上那颗「报价完成，回去出X」（同电脑版 `finish_and_return`）：齐了就（没存的先存一版）交回要跳的那一页。"""
    from bll.store.order_ops import order_said
    from bll.widgets import quote_text as qt

    _gate()
    uq = _mine(request, user)
    with uq.lock:
        doc_kind = uq.return_doc
        if not _quote_is_this_order(uq):
            return _ok(uq, qt.no_quote_to_return(doc_kind), bad=True)
        bad = uq.session.missing_count()
        if bad:
            return _ok(uq, qt.missing_to_return(bad, doc_kind), bad=True)
        with open_conn() as conn:
            if not uq.session.is_saved():
                uq.session.set_role(_role())
                version, said = uq.session.save(conn)
                if version is None:
                    return _ok(uq, said, bad=True)
            row = conn.execute("SELECT order_no, customer, project_name FROM orders WHERE id = ?",
                               (uq.order_id,)).fetchone()
        oid = uq.order_id
        uq.return_to = ""
        uq.return_doc = "order"
        out = _ok(uq, qt.returning_said(order_said(dict(row) if row else None), doc_kind))
        out["go"] = {"page": "orders", "params": {"order_id": oid, "focus": "export", "doc": doc_kind}}
        return out


@router.get("/quote/knowledge")
def knowledge(request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「相关知识」小窗：(标题, 正文) 几页；一页都没有时那一句。"""
    from bll.widgets import quote_text as qt

    _gate()
    uq = _mine(request, user)
    with uq.lock:
        rows = qt.knowledge_rows(uq.session.kb_pages)
        why = uq.session.kb_why or ("" if rows else qt.NO_KNOWLEDGE)
        return {"pages": [{"title": t, "body": b} for t, b in rows], "why": why, "title": qt.NAMES["knowledge"]}


# ---------------------------------------------------------------- 报价文件

@router.get("/quote/files")
def files(request: Request, q: str = "", user: WebUser = Depends(current_user)) -> dict:
    """报价文件一张表；`q` 是「搜索」那一格（按名称 / 客户筛，判据是 `quote_text.matches` 那一份）。"""
    from bll import errtext
    from bll.quote import store
    from bll.quote.store import QuoteStoreUnavailable
    from bll.widgets import quote_text as qt

    _gate()
    note = ""
    rows: list = []
    with open_conn() as conn:
        try:
            rows = [r for r in store.list_docs(conn) if qt.matches(r, q)]
        except QuoteStoreUnavailable as exc:
            note = errtext.said(exc)
    return {"columns": list(qt.FILE_COLUMNS), "note": note,
            "rows": [{"id": int(r["id"]), "title": str(r.get("title") or ""), "customer": str(r.get("customer") or ""),
                      "cells": list(qt.file_cells(r))} for r in rows]}


class DeleteBody(BaseModel):
    ids: list[int] = Field(default_factory=list)
    confirm: bool = False


@router.post("/quote/files/delete", dependencies=[Depends(require_feature("pricing.delete"))])
def delete_files(body: DeleteBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """从列表中删除（不带 `confirm` 先回要问的那一句，同电脑版表格右键那一套）。"""
    from bll import errtext
    from bll.quote import service, store
    from bll.quote.store import QuoteStoreUnavailable
    from bll.widgets import quote_text as qt
    from bll.store.folder_actions import delete_rows_question

    _gate()
    ids = [int(i) for i in body.ids]
    if not ids:
        return {"result": ""}
    if not body.confirm:
        return {"ask": delete_rows_question(len(ids), "报价文件")}
    said = ""
    with open_conn() as conn:
        for fid in ids:
            try:
                doc = store.get_doc(conn, fid)
            except QuoteStoreUnavailable as exc:
                said = errtext.said(exc)
                break
            if doc is None:
                said = qt.DOC_GONE
                continue
            said = service.delete(conn, doc)
    return {"result": qt.deleted_said(len(ids), said)}


@router.post("/quote/files/{doc_id}/to-order", dependencies=[Depends(require_feature("pricing.to_order"))])
def to_order(doc_id: int, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """转成订单（闸门在 `service.to_order`：没全确认、有算不出的行、低于底价都转不了）。"""
    from bll import errtext
    from bll.quote import service, store
    from bll.quote.store import QuoteStoreUnavailable
    from bll.widgets import quote_text as qt

    _gate()
    with open_conn() as conn:
        try:
            doc = store.get_doc(conn, int(doc_id))
        except QuoteStoreUnavailable as exc:
            return {"result": errtext.said(exc), "bad": True, "order_id": None}
        if doc is None:
            return {"result": qt.DOC_GONE, "bad": True, "order_id": None}
        oid, said = service.to_order(conn, doc, service.compute(conn, doc), role=_role())
    return {"result": said, "bad": oid is None, "order_id": oid}
