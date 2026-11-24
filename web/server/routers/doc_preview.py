"""资源页文件夹「文件」页签下面那张合同预览（2026-11-05 网页版跟上电脑版 2026-11-04 那一笔）。

用户原话（电脑版那一笔）：「点进云文件夹的时候第一时间会看到所有的文件，在所有文件的下面会出现一张根据已有信息做的合同，合同上空着的
格子标红，用户可以自行往合同里面填字。虽然默认的是用合同格式预览，用户也需要能用其他的格式预览。」

**拼法、标红、人填的字、几种版式、没看价权限拿掉价钱，全是电脑版那一份 `bll/inbox/doc_preview.py`**（零 Qt、零模型）；
这里只把它交出来的 `Preview` 摆成浏览器认得的样子（格子、样式、合并、列宽行高按电脑版 `page_text.column_px / row_px` 换成像素）。
人填的字存公司库 `form_drafts(doc-preview)` 一单一行，电脑版与网页版共用、几种版式共用。
2026-11-22 版式多一项「外协单」（`doc_preview.OUTSOURCE`：合同那一份照工艺审核判外协的那几片派生，零模型；它上面人填的字
另存一行 `form_drafts(doc-preview-outsource)`，`save_edit(layout=…)`）——这里只是把版式名单与键换成认它的那两个函数。
2026-11-23 外协单能手工挑、先确认（同电脑版）：拼出来的那一份多带 `outsource`（确认窗要摆的：`outsource_doc.choice_payload`）、
`unconfirmed`、`adjust_label`；人在确认窗里点了确认交 `preview/outsource`（存进外协单那一行再拼一张）；还没确认过的外协单
「存进本单」先回 `ask: "outsource"`（浏览器弹确认窗，确认了接着存）。

2026-11-23 版式下拉最前面多出这一单已存的 Excel 单据（「已存：文件名」，键 `file:<编号>`，同电脑版；判据 `bll/inbox/stored_docs`）：
摆的是存着的那份文件本身，只读、没有「存进本单」，多带 `stored` / `file_id` / `edit_label`（浏览器那颗「修改」进 Excel 编辑页）；
浏览器说这一单里人还没挑过版式（`auto`）、要的又是缺省那一种时，有已存的就先摆最新那一份；没有看价权限的人不摆。

- `POST resources/folder/{oid}/preview`  {layout, auto}：拼一张（任务；同电脑版 `_preview_build`）；
- `POST resources/folder/{oid}/preview/edit`  {layout, target, text}：先存那一格（`save_edit`：先读、只合这一格、马上写），再拼一张；
- `POST resources/folder/{oid}/preview/save`  {layout}：「存进本单」（`save_into_order`：落导出目录、登记 converted、上云）；
- `POST resources/folder/{oid}/preview/outsource`  {picked, defaults, head, prices}：外协单确认窗里人定的（`save_outsource_choice`），再拼一张。

几条口径：
- **拼出来的那一份每人一份**：`doc_preview.preview_dir` 绑了上下文时落 `…/web/<人>/<单>/`（看不看得到价拼出来的不一样）；
  「存进本单」存的就是这个人最后拼的那一份（同电脑版存眼前这一份），没有看价权限的人没有这一颗键、接口 403；
- **只认这个人眼前那一张里真有的格子**：改一格时拿交上来的那一格去对他最后拼的那一张（服务端记着），对不上不存——浏览器交上来的
  不能把字写进一张没有那一格的单据（没有看价权限的人那一张里单价格本来就不能填）；
- 收件箱有着落的项用这一家厂那一份收件箱里这一单的结论（`web/server/inbox.InboxHub`）；还没核对过就当场零模型算一遍、记进去
  （同「AI收件箱」页签进门那一下）；
- 字只有名字、数据、结果（铁律 12），不说 AI 怎么干的活（2026-10-15）；服务器上的路径不上屏。
"""

from __future__ import annotations

import threading

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from web.server.db import open_conn
from web.server.deps import WRITABLE, WebUser, current_user
from web.server.features import require_feature

def _not_outsourcer(user: WebUser = Depends(current_user)) -> None:
    """外协人员（只看发给自己的文件，2026-11-02）一律 403：这张预览把这一单没发给他的合同、料单、报价上的东西
    （需方、单价、加工要求）拼在一起，比他看得见的那几份文件多（同 `/files/{n}/content` 那道看文件的闸门）。"""
    from bll.auth import limits

    if limits.is_outsourcer(user.ctx.identity):
        raise HTTPException(status_code=403, detail=limits.READ_ONLY_SAID + "。")


# 岗位用不了「合同预览」（`orders.preview`，2026-11-04）的人：三条接口 403、照实说一句；浏览器上那一块也不摆
router = APIRouter(dependencies=[Depends(require_feature("orders.preview")), Depends(_not_outsourcer)])

#: 这个人最后拼的那一张：{(这个人, 订单, 版式): 那一张里能填的格子 [(kind, key, ref, role)]}——改一格时拿它对（一人最多记几张）
_LAST: dict = {}
_LAST_LOCK = threading.Lock()
_LAST_PER_USER = 12

#: 这个人最后拼的那一张外协单：{(这个人, 订单): {"keys": 能挑的行键, "products": 产品名, "unconfirmed": 还没确认过}}
#: ——确认窗交回来的行键、产品只认这一份里有的；「存进本单」照它拦还没确认过的
_LAST_CHOICE: dict = {}

#: 「存进本单」那一趟底栏上的动词（同电脑版 `run_task(label="正在存进本单")`；拼那一趟只在预览那一块自己转圈）
SAVE_VERB = "正在存进本单"


class BuildBody(BaseModel):
    layout: str = ""
    #: 这一单里人还没自己挑过版式（进文件夹、文件变了自动重拼的那几下）：有已存的单据就先摆最新那一份
    auto: bool = False


class EditBody(BaseModel):
    layout: str = ""
    target: dict = Field(default_factory=dict)
    text: str = ""


class OutsourceBody(BaseModel):
    #: 外协单确认窗里人定的（`outsource_doc.apply_answer` 认的样子）
    picked: list[str] = Field(default_factory=list)
    defaults: list[str] = Field(default_factory=list)
    head: dict[str, str] = Field(default_factory=dict)
    prices: dict[str, str] = Field(default_factory=dict)


def _target_key(target: dict) -> tuple:
    return tuple(str((target or {}).get(k) or "") for k in ("kind", "key", "ref", "role"))


def _remember(user_key: str, oid: int, pv) -> None:
    cells = {_target_key(c.target()) for s in pv.sheets for c in s.cells.values() if c.editable}
    with _LAST_LOCK:
        _LAST.pop((user_key, int(oid), pv.layout), None)
        _LAST[(user_key, int(oid), pv.layout)] = cells
        mine = [k for k in _LAST if k[0] == user_key]
        for k in mine[:-_LAST_PER_USER]:
            _LAST.pop(k, None)


def _remember_choice(user_key: str, oid: int, pv) -> None:
    """外协单那一张（拼成没拼成都记）：确认窗里能挑的行、产品，确认过没有。"""
    from bll.inbox import doc_preview as dp

    choice = getattr(pv, "outsource", None)
    with _LAST_LOCK:
        _LAST_CHOICE.pop((user_key, int(oid)), None)
        if pv.layout != dp.OUTSOURCE or choice is None:
            return
        _LAST_CHOICE[(user_key, int(oid))] = {
            "keys": {c.key for c in choice.rows}, "products": {str(c.config or "") for c in choice.rows},
            "unconfirmed": bool(dp.outsource_unconfirmed(pv))}
        mine = [k for k in _LAST_CHOICE if k[0] == user_key]
        for k in mine[:-_LAST_PER_USER]:
            _LAST_CHOICE.pop(k, None)


def _editable(user_key: str, oid: int, layout: str, target: dict) -> bool:
    with _LAST_LOCK:
        cells = _LAST.get((user_key, int(oid), layout))
    return cells is not None and _target_key(target) in cells


def _sheet_json(sheet) -> dict:
    """一张表交给浏览器：有字或能填的格子、样式、合并、列宽行高（像素，同 Excel 页 `excel_work` 那一份换法）。"""
    from bll.excel import page_text as pt

    cells = []
    for (r, c), cell in sorted(sheet.cells.items()):
        if not cell.text and not cell.editable:
            continue
        item = {"r": int(r), "c": int(c), "t": cell.text}
        if cell.editable:
            item.update({"kind": cell.kind, "key": cell.key, "ref": cell.ref, "role": cell.role, "edit": cell.edit,
                         "blank": bool(cell.blank), "multiline": bool(cell.multiline),
                         "choices": [str(x) for x in cell.choices]})
        cells.append(item)
    return {
        "title": sheet.title, "n_rows": int(sheet.n_rows), "n_cols": int(sheet.n_cols), "cells": cells,
        "styles": [[int(r), int(c), st] for (r, c), st in sorted(sheet.styles.items())],
        "merges": [[int(x) for x in m] for m in sheet.merges],
        "col_widths": [[int(c), pt.column_px(w)] for c, w in sorted(sheet.widths.items())],
        "row_heights": [[int(r), pt.row_px(h)] for r, h in sorted(sheet.heights.items())],
    }


def payload(pv, result: str = "", inbox=None, stored=()) -> dict:
    """一张预览交给浏览器（版式下拉、「存进本单」那颗键的名字跟着交，浏览器不抄字）。
    `inbox` = 这一单的收件结论：版式下拉里「外协单」那一项带着工艺审核判外协的片数（同电脑版）。
    `stored` = 这一单已存的 Excel 单据那几项 `(键, 名字)`（`stored_docs.choices`），摆在版式下拉最前面。"""
    from bll.inbox import doc_preview as dp
    from bll.inbox import stored_docs as sd

    out = {
        "ok": bool(pv.ok), "said": str(pv.said or ""), "order_id": pv.order_id, "layout": pv.layout,
        "layouts": [[k, t] for k, t in [*stored, *dp.order_layout_titles(inbox)]], "priced": bool(pv.priced),
        "save_label": dp.SAVE_LABEL, "blanks": int(pv.blanks) if pv.ok else 0,
        "note": dp.note_of(pv),
        "sheets": [_sheet_json(s) for s in pv.sheets] if pv.ok else [],
        "result": result,
    }
    fid = sd.file_id_of(pv.layout)
    if fid is not None:
        # 已存的单据：只读、没有「存进本单」；那颗键叫「修改」（浏览器按编号进 Excel 编辑页）
        out.update({"stored": True, "file_id": int(fid), "edit_label": sd.EDIT_LABEL})
    elif pv.ok and dp.auto_quote_usable(priced=bool(pv.priced), layout=pv.layout):
        # 「自动报价」那一格（2026-11-24，同电脑版）：勾没勾、名字；看不到价、岗位用不了报价、外协单不摆
        out.update({"auto_quote_usable": True, "auto_quote": bool(getattr(pv, "auto_quote", False)),
                    "auto_quote_label": dp.AUTO_QUOTE_LABEL})
    if pv.layout == dp.OUTSOURCE:
        # 外协单（2026-11-23）：确认窗要摆的那一份、确认过没有、那颗能再打开确认窗的键的名字
        from bll.inbox import outsource_doc

        out["outsource"] = outsource_doc.choice_payload(getattr(pv, "outsource", None))
        out["unconfirmed"] = bool(dp.outsource_unconfirmed(pv))
        out["adjust_label"] = outsource_doc.ADJUST_LABEL
    return out


def _check_order(oid: int) -> dict:
    """这一单要在这个人看得见的范围里（同资源页 `_visible_order`：只看已确认 / 有范围的账号看不见的单 404）。"""
    from web.server.routers.resources import _visible_order

    with open_conn() as conn:
        return _visible_order(conn, int(oid))


def _inbox_result(request: Request, oid: int, conn):
    """这一单的收件结论：这一家厂那一份收件箱里记着的；还没有就当场零模型算一遍、记进去（同「AI收件箱」页签进门那一下）。"""
    hub = getattr(request.app.state.brain, "inbox", None)
    if hub is None:
        return None
    res = hub.result(oid)
    if res is None:
        from bll.inbox import actions

        res, _change = actions.evaluate_now(oid, conn)
        if res is not None:
            hub.put_result(oid, res)
    return res


def _stored_choices(conn, oid: int, priced: bool) -> list:
    """这一单已存的 Excel 单据那几项（新的在前）：文件行就是资源页文件夹「文件」页签列的那一份。"""
    from bll.inbox import stored_docs as sd
    from bll.store import customer_overview as co

    rows = co.order_file_rows(conn, int(oid), skip_kinds=co.FOLDER_SKIP_KINDS)
    return sd.choices(rows, priced=priced)


def _layout_key(layout) -> str:
    """浏览器交来的版式键：已存的单据（`file:<编号>`）照原样，别的照 `norm_order_layout`。"""
    from bll.inbox import doc_preview as dp
    from bll.inbox import stored_docs as sd

    text = str(layout or "").strip()
    return text if sd.is_stored(text) else dp.norm_order_layout(text)


def _build_job(request: Request, user: WebUser, oid: int, layout: str, edit: dict | None = None,
               answer: dict | None = None, auto: bool = False) -> dict:
    from bll.inbox import doc_preview as dp
    from bll.inbox import stored_docs as sd

    layout = _layout_key(layout)
    state = request.app.state.brain

    def work(job):
        from bll.auth.service import can_see_price
        from bll.store import db

        try:
            priced = bool(can_see_price())
        except Exception:  # noqa: BLE001 - 判不出看价权限按没有（同看价闸门）
            priced = False
        said = ""
        conn = db.connect()
        try:
            if answer is not None:
                # 外协单确认窗里人定的（勾的行、外协厂家、单价…）：先存，再拼
                said = dp.save_outsource_choice(conn, oid, answer, priced=priced) or ""
            if edit is not None:
                said = dp.save_edit(conn, oid, edit["target"], edit["text"], layout=layout) or ""
            res = _inbox_result(request, oid, conn)
            stored = _stored_choices(conn, oid, priced)
            keys = [k for k, _t in stored]
            want = layout
            if sd.is_stored(want) and want not in keys:
                want = dp.norm_order_layout("")        # 那一份不在了（删了、挪走了）：退回缺省那一种
            if auto and keys and want == dp.norm_order_layout(""):
                want = keys[0]                          # 人没挑过版式：先摆最新存的那一份
            fid = sd.file_id_of(want)
            if fid is not None:
                pv = sd.build(conn, oid, fid, priced=priced)
            else:
                pv = dp.build(conn, oid, want, inbox=res, priced=priced)
        finally:
            conn.close()
        if pv.ok and fid is None:
            _remember(user.key, oid, pv)
        _remember_choice(user.key, oid, pv)
        return payload(pv, said, inbox=res, stored=stored)

    return {"job_id": state.jobs.submit(user.key, "doc_preview", work).id}


@router.post("/resources/folder/{oid}/preview")
def build_preview(oid: int, body: BuildBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """拼一张（进文件夹、换版式、文件或收件结论变了时浏览器来要；后台任务，零模型）。"""
    _check_order(oid)
    return _build_job(request, user, int(oid), body.layout, auto=bool(body.auto))


@router.post("/resources/folder/{oid}/preview/edit", dependencies=WRITABLE)
def edit_preview(oid: int, body: EditBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """人在一格里填了字：先存这一格，再拼一张。交上来的那一格要在这个人最后拼的那一张里真能填，对不上不存、照拼一张。"""
    from bll.inbox import doc_preview as dp

    _check_order(oid)
    layout = _layout_key(body.layout)
    edit = None
    # 已存的单据只读（要改进 Excel 编辑页）：那一种版式的键在 `_LAST` 里本来就没有格子，这里再挡一道。
    # 「自动报价」那一格不是表上的格子（2026-11-24）：合同 / 订单 / 对账单那几种版式上认它这一个键
    option = (str(body.target.get("kind") or "") == "option" and str(body.target.get("key") or "") == dp.AUTO_QUOTE_KEY
              and layout in dp.LAYOUTS)
    if not layout.startswith("file:") and (option or _editable(user.key, int(oid), layout, body.target)):
        edit = {"target": {k: str(body.target.get(k) or "") for k in ("kind", "key", "ref", "role")},
                "text": str(body.text if body.text is not None else "")}
    return _build_job(request, user, int(oid), layout, edit)


@router.post("/resources/folder/{oid}/preview/outsource", dependencies=WRITABLE)
def confirm_outsource(oid: int, body: OutsourceBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """外协单确认窗里点了确认：勾的行、外协厂家 / 工序 / 日期 / 备注、按产品的单价存进外协单那一行，再拼一张。
    交上来的行键与产品只认这个人最后拼的那一张外协单里有的（对不上的丢掉）；那一张还没拼过就什么都不存、照拼一张。"""
    from bll.inbox import doc_preview as dp

    _check_order(oid)
    with _LAST_LOCK:
        last = _LAST_CHOICE.get((user.key, int(oid)))
    answer = None
    if last is not None:
        keys, products = last["keys"], last["products"]
        answer = {"picked": [k for k in body.picked if k in keys], "defaults": [k for k in body.defaults if k in keys],
                  "head": {str(k): str(v) for k, v in body.head.items()},
                  "prices": {str(k): str(v) for k, v in body.prices.items() if str(k) in products}}
    return _build_job(request, user, int(oid), dp.OUTSOURCE, answer=answer)


@router.post("/resources/folder/{oid}/preview/save", dependencies=WRITABLE)
def save_preview(oid: int, body: BuildBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「存进本单」：把这个人最后拼的那一张（这一种版式）存成这一单的一份文件（落导出目录、登记 converted、上云）。
    没有看价权限的人没有这颗键（同电脑版 `set_save_visible(priced)`）：403。"""
    from bll.auth.service import can_see_price
    from bll.inbox import doc_preview as dp

    row = _check_order(oid)
    try:
        priced = bool(can_see_price())
    except Exception:  # noqa: BLE001 - 判不出看价权限按没有
        priced = False
    if not priced:
        raise HTTPException(status_code=403, detail=dp.NOTHING_TO_SAVE)
    if _layout_key(body.layout).startswith("file:"):
        # 眼前摆的是已存的单据：它已经在文件夹里（别照缺省那一种版式另存一份）
        return {"said": dp.NOTHING_TO_SAVE, "ok": False}
    layout = dp.norm_order_layout(body.layout)
    path = dp.preview_dir(int(oid)) / f"{layout}.xlsx"
    with _LAST_LOCK:
        built = (user.key, int(oid), layout) in _LAST
    if not built or not path.is_file():
        return {"said": dp.NOTHING_TO_SAVE, "ok": False}
    if layout == dp.OUTSOURCE:
        # 外协单还没确认过（或确认之后工艺审核判外协的那几片变了）：先让人在确认窗里定，确认了浏览器接着存（2026-11-23）
        with _LAST_LOCK:
            last = _LAST_CHOICE.get((user.key, int(oid)))
        if last is not None and last["unconfirmed"]:
            return {"said": "", "ok": False, "ask": "outsource"}
    titles = dict(dp.order_layout_titles())
    no = str(row.get("order_no") or "").strip() or f"单{int(oid)}"
    name = f"{no}_{titles.get(layout, layout)}"
    state = request.app.state.brain

    def work(job):
        from bll.store import db

        def progress(sent, total):
            job.progress(done=int(sent or 0), total=int(total or 0), label=path.name, verb=SAVE_VERB)

        conn = db.connect()
        try:
            ok, said = dp.save_into_order(conn, int(oid), path, name=name, progress=progress, layout=layout)
        finally:
            conn.close()
        if ok:
            from web.server.routers.badges import invalidate_stages

            invalidate_stages()
        return {"said": said, "ok": bool(ok)}

    return {"job_id": state.jobs.submit(user.key, "doc_preview_save", work, heavy=True).id, "said": dp.SAVE_STARTED}
