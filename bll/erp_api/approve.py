"""订单录好之后在 ERP 里审核（2026-11-18，用户拍板「程序一并审核」）。

ERP 里一张订单审核前要过三步，界面上是营运一颗一颗点的（2026-11-18 在真 ERP 的测试单上走过一遍、再反审回去）：
1. **尺寸确认** `/SellOrder/SizeQR` {djno, placed: T}。之前 ERP 自己查一道 `/SellOrder/JudgeSoRepeat` {DJNo: 单号 + "`SizeTGYz"}：
   回 `msg` 的是拦（例：合同户没挂销售合同），回 `error` 的是提醒（例：明细几格没填），界面上问「是否继续」；
2. **工艺确认** `/SellOrder/SopWipPass` {djno, type: pass}。之前查一道 `/BaseItem/VerifyWipSort` {Wips: 单号, Xtype: SopWipPass}：
   `message` 是拦、`error` 是提醒。普通订单不过工艺确认不许审；
3. **审核** `/BillOperate/SHItem` {menucode: 2502, djno} 给出这个人此刻能按的审核项（`shbtn` 0 是审、非 0 是反审），
   `/BillOperate/BillPass` {djno, placed, …那一项原样}。审之前 ERP 查一道账款 `/SellOrder/AccountsCheck` {DJNo, DJType: 2502}：
   余额不足回 `success: false` 和一段话，界面上问「是否继续审核」。

审核是**一级一级走**的（「按流程审批」：制单 F → 1 → 2 → 生效 T；内部试制一级就到 T）。锦绣前程的营运平时自己点到第 2 级、
最后一级多半是别人点（2026-11-18 看了几张真单的审核记录 `/BillOperate/SHRecord`），也有营运一路点到生效的。所以
**审到哪一级由人定**（`until`：本厂资料 `approve_until` 给缺省，录单窗里可以改）；ERP 不让这个人再往下按了就停。
「免批」是另一项（一下到生效、跳过流程），只在本厂资料 `approve_item` 写了它才用；缺省用「按流程审批」那一项。

提醒（单价是 0、明细几格没填、账款余额不足……）**不替人决定**：有一条就不审、把原话交回（`warnings`），人点了
「照样审核」再来一次（`accept_warnings=True`）。拦的（`msg` / `message`、ERP 审核回的错）照原话抛。
反审没做成功能：ERP 里是 `BillPass` 用 SHItem 给的「反审」那一项（`shbtn` 非 0），一级一级退到制单，
反审到制单时 ERP 自己把工艺确认、尺寸确认也退回（2026-11-18 测试单上走过）。
"""

from __future__ import annotations

import json
import re

from bll.erp_api import catalog
from bll.erp_api.session import ErpError

MENU_CODE = "2502"
_TAG = re.compile(r"<[^>]+>")
_SPACE = re.compile(r"\s+")
#: Placed 的先后：制单 F（或空）< 1 < 2 < … < 生效 T
LEVEL_ZH = {"": "制单", "F": "制单", "T": "已审核"}


def _s(value) -> str:
    return str(value).strip() if value is not None else ""


def rank(placed: str) -> int:
    p = _s(placed)
    if p in ("", "F"):
        return 0
    if p == "T":
        return 99
    return int(p) if p.isdigit() else 0


def level_zh(placed: str) -> str:
    p = _s(placed)
    return LEVEL_ZH.get(p) or (f"第 {p} 级" if p.isdigit() else p)


def plain(text) -> str:
    """ERP 回的那段话去掉 HTML（`</br>`、`<span>`），连着的空白收成一个，句末的「是否继续审核！」那类问句去掉。"""
    s = _TAG.sub("；", str(text or ""))
    s = _SPACE.sub(" ", s)
    s = re.sub(r"\s*[；;]\s*", "；", s)
    s = re.sub(r"；+", "；", s).strip("；; ")
    s = re.sub(r"[；;]?\s*是否继续[^；;]*$", "", s).strip("；; ")
    return s


def _raw(session, path: str, data: dict):
    """不按 `success: false` 抛（审核前那几道检查要看它说了什么）；回来的不是 JSON 照 session 的口径抛。"""
    resp = session._request("POST", path, data=data)
    text = resp.text or ""
    if not text.strip():
        return {}
    try:
        got = json.loads(text)
    except ValueError as exc:
        raise ErpError("ERP 回来的不是数据。", code="data") from exc
    return got if isinstance(got, dict) else {}


def head(session, djno: str) -> dict:
    rows = catalog.records(session.get_json("/SellOrder/List", {"DJNo": djno, "page": 1, "start": 0, "limit": 5}))
    got = next((r for r in rows if _s(r.get("DJNo")) == djno), None)
    if got is None:
        raise ErpError(f"ERP 里查不到 {djno}。", code="verify")
    return got


def checks(session, djno: str, row: dict) -> list[str]:
    """审核前的几道检查：拦的抛 ErpError，提醒一条一句交回。"""
    warnings = []
    lines = catalog.records(session.get_json("/SellOrder/Line", {"djno": djno}))
    zero = [_s(r.get("FLine")) for r in lines if not (r.get("Price") or 0)]
    if zero:
        warnings.append(f"第 {'、'.join(zero[:8])} 行单价是 0")
    if _s(row.get("SizeQR")) != "T":
        got = _raw(session, "/SellOrder/JudgeSoRepeat", {"DJNo": djno + "`SizeTGYz"})
        if not got.get("success"):
            if _s(got.get("msg")):
                raise ErpError("ERP 说：" + plain(got["msg"]), code="refused")
            if plain(got.get("error")):
                warnings.append(plain(got.get("error")))
    if _s(row.get("GyQR")) != "T":
        got = _raw(session, "/BaseItem/VerifyWipSort", {"Wips": djno, "Xtype": "SopWipPass"})
        if not got.get("success"):
            if _s(got.get("message")):
                raise ErpError("ERP 说：" + plain(got["message"]), code="refused")
            if plain(got.get("error")):
                warnings.append(plain(got.get("error")))
    got = _raw(session, "/SellOrder/AccountsCheck", {"DJNo": djno, "DJType": MENU_CODE})
    if not got.get("success") and plain(got.get("error")):
        warnings.append(plain(got.get("error")))
    return warnings


def _pass(session, djno: str, item: dict, placed: str) -> None:
    param = {"djno": djno, "placed": placed}
    param.update(item)
    got = _raw(session, "/BillOperate/BillPass", param)
    errs = [plain(r.get("errmsg")) for r in (got.get("result") or []) if isinstance(r, dict) and _s(r.get("errmsg"))]
    if errs:
        raise ErpError("ERP 说：" + "；".join(errs), code="refused")
    if got.get("success") is False:
        raise ErpError("ERP 说：" + (plain(got.get("error")) or "没审成"), code="refused")


def _items(session, djno: str) -> list[dict]:
    got = _raw(session, "/BillOperate/SHItem", {"menucode": MENU_CODE, "djno": djno})
    return [i for i in (got.get("items") or []) if isinstance(i, dict)]


#: `routes` 里记「人在录单窗『工艺流程』表里勾掉的、ERP 产品自带的工序」那一格的键：{明细 ID: [工序…]}（2026-12-07 第 7 条；
#: 明细 ID 是数，撞不上。老版本照旧把它当一条认不出的明细、什么都不做）
DROP_KEY = "drop"


def split_routes(routes) -> tuple[dict, dict]:
    """(要加的 {明细 ID: [[工序, 排在哪道后面, 第几片]…]}, 要去掉的 {明细 ID: [工序…]})。"""
    routes = routes or {}
    adds = {str(k): v for k, v in routes.items() if k != DROP_KEY and isinstance(v, list)}
    raw = routes.get(DROP_KEY) if isinstance(routes.get(DROP_KEY), dict) else {}
    drops = {str(k): [_s(w) for w in v if _s(w)] for k, v in raw.items() if isinstance(v, list)}
    return adds, {k: v for k, v in drops.items() if v}


def edit_processes(session, djno: str, routes: dict) -> None:
    """工艺确认之前，照录单窗定的改那几片的工艺流程：加上要加的、去掉人勾掉的（`split_routes`）。要加的：打孔那几样来自
    `fees.routes`（每一片都加，老的记账里只有前两格），彩釉、均质这类来自 `processes.routes`（第几片从 0 数，None = 每一片；
    「排在哪道后面」空着 = 照 ERP 工序字典的先后插），人在「工艺流程」表里新勾上的同样每一片都加。要去掉的：ERP 产品自带、
    人勾掉的那几道（2026-12-07 第 7 条，用户拍板「在 ERP 里也去掉，ERP 不让去就停下说原因」）。
    工艺确认表（`/SellOrder/SOWip`，尺寸确认之后才有那几片，每片带 SoID = 明细 ID、ItemTag = 层号）里那一片没有这道工序才加、
    有才去；第几片按这一行 ERP 产品各层里玻璃那几层的先后认（`processes.glass_tags`）。先过 ERP 自己的工序先后核对
    （`/BaseItem/VerifyWipSort`），再 `/SellOrder/SopWipsEdit` {fids, djno, wip}（ERP「工艺流程」窗「保存」交的就是这三样，
    wip 是这几片改完之后的整串，2026-12-08 读的 ERP 前端 `saveWip`），回读核对。排不进去（工序里没有「排在哪道后面」
    那一道、ERP 工序字典里没有这道工序）、认不出是第几片、去掉之后一道都不剩、ERP 说先后不对、ERP 不让改，都停下抛 ErpError（不替人排）。
    2026-11-18 在测试单上加过打孔（磨边后面）、回读两片都对、删掉；去掉那一路没在真 ERP 上走过。"""
    from bll.erp_api import processes

    adds, drops = split_routes(routes)
    got = _raw(session, "/SellOrder/SOWip", {"djno": djno, "source": "sellorderedit"})
    pieces = [r for r in (got.get("records") or []) if isinstance(r, dict)]
    entries = {sid: [(list(e) + [None])[:3] for e in es] for sid, es in adds.items()}
    by_pane = any(e[2] is not None for es in entries.values() for e in es)
    by_order = any(not e[1] for es in entries.values() for e in es)
    item_of = {_s(r.get("ID")): r.get("ItemID")
               for r in catalog.records(session.get_json("/SellOrder/Line", {"djno": djno}))} if by_pane else {}
    tags: dict = {}
    order = processes.wip_order(session) if by_order else {}
    groups: dict = {}
    dropped: dict = {}
    for piece in pieces:
        sid = _s(piece.get("SoID"))
        wanted = entries.get(sid) or []
        wips = [w for w in _s(piece.get("Wip")).split(",") if w]
        changed = False
        row_no = _s(piece.get("SoLine")) or "?"
        gone = [w for w in drops.get(sid) or [] if w in wips]
        if gone:
            wips = [w for w in wips if w not in gone]
            if not wips:
                raise ErpError(f"第 {row_no} 行的工序全勾掉了，没有工艺确认。", code="refused")
            changed = True
        for wip, after, panes in wanted:
            if wip in (drops.get(sid) or []):
                continue
            if wip in wips:
                continue
            if panes is not None:
                item_id = item_of.get(sid)
                if item_id not in tags:
                    tags[item_id] = processes.glass_tags(session, item_id) if item_id is not None else []
                glass = tags[item_id]
                tag = _s(piece.get("ItemTag"))
                if tag not in glass:
                    raise ErpError(f"第 {row_no} 行认不出层号「{tag}」是第几片玻璃，「{wip}」没有加，没有工艺确认。",
                                   code="refused")
                if max(panes, default=-1) >= len(glass):
                    raise ErpError(f"第 {row_no} 行的产品在 ERP 里只有 {len(glass)} 片玻璃，合同上第 "
                                   f"{'、'.join(str(i + 1) for i in panes)} 片要做{wip}，没有工艺确认。", code="refused")
                if glass.index(tag) not in panes:
                    continue
            new = processes.insert_wip(wips, wip, after, order)
            if new is None:
                why = f"工艺流程里没有「{after}」" if after else "ERP 工序字典里没有这道工序（或没有先后）"
                raise ErpError(f"第 {row_no} 行{why}，「{wip}」排不进去，没有工艺确认。", code="refused")
            wips, changed = new, True
        if changed:
            key = ",".join(wips)
            groups.setdefault(key, []).append(piece)
            dropped.setdefault(key, []).extend(w for w in gone if w not in dropped.get(key, []))
    for wip, group in groups.items():
        ok = _raw(session, "/BaseItem/VerifyWipSort", {"Wips": wip, "Xtype": "SopWipsEdit"})
        if not ok.get("success"):
            raise ErpError(f"工序「{wip}」ERP 说先后不对：{plain(ok.get('error')) or 'ERP 没说原因'}，没有工艺确认。",
                           code="refused")
        done = _raw(session, "/SellOrder/SopWipsEdit", {"fids": ",".join(_s(p.get("FID")) for p in group),
                                                        "djno": djno, "wip": wip})
        if not done.get("success"):
            why = plain(done.get("error")) or "ERP 没说原因"
            gone = dropped.get(wip) or []
            if gone:
                raise ErpError(f"ERP 不让去掉「{'、'.join(gone)}」：{why}，没有工艺确认。", code="refused")
            raise ErpError("改工艺流程没成：" + why, code="refused")
    if groups:
        back = _raw(session, "/SellOrder/SOWip", {"djno": djno, "source": "sellorderedit"})
        now = {_s(r.get("FID")): _s(r.get("Wip")) for r in (back.get("records") or []) if isinstance(r, dict)}
        for wip, group in groups.items():
            if any(now.get(_s(p.get("FID"))) != wip for p in group):
                raise ErpError("改了工艺流程，回读对不上，没有工艺确认。", code="verify")


def approve(session, djno: str, *, until: str = "T", item_title: str = "按流程审批", accept_warnings: bool = False,
            progress=None, should_stop=None, routes: dict | None = None) -> dict:
    """把 ERP 里的这张订单审到 `until` 那一级（F / 1 / 2 / … / T）。返回
    {"done": 审到了没有, "placed": 现在的 Placed, "warnings": [提醒…], "said": 一句给人看的}。拦的抛 ErpError。"""

    def say(text: str) -> None:
        if progress is not None:
            progress(text)

    def stop() -> None:
        if should_stop is not None and should_stop():
            raise ErpError("已停下来了。", code="stopped")

    target = rank(until)
    row = head(session, djno)
    if target == 0 or rank(row.get("Placed")) >= target:
        return {"done": True, "placed": _s(row.get("Placed")), "warnings": [], "said": ""}
    say("正在查审核前的几道检查")
    warnings = checks(session, djno, row)
    if warnings and not accept_warnings:
        return {"done": False, "placed": _s(row.get("Placed")), "warnings": warnings,
                "said": "没有审核：" + "；".join(warnings) + "。"}
    stop()
    if _s(row.get("SizeQR")) != "T":
        say("正在尺寸确认")
        got = _raw(session, "/SellOrder/SizeQR", {"djno": djno, "placed": "T"})
        if not got.get("success"):
            raise ErpError("尺寸确认没成：" + (plain(got.get("error")) or "ERP 没说原因"), code="refused")
    stop()
    if _s(head(session, djno).get("GyQR")) != "T":
        if routes:
            say("正在改工艺流程")
            edit_processes(session, djno, routes)
        say("正在工艺确认")
        got = _raw(session, "/SellOrder/SopWipPass", {"djno": djno, "type": "pass"})
        if not got.get("success"):
            raise ErpError("工艺确认没成：" + (plain(got.get("error")) or "ERP 没说原因"), code="refused")
    placed = _s(head(session, djno).get("Placed"))
    for _ in range(8):
        stop()
        if rank(placed) >= target:
            break
        items = [i for i in _items(session, djno) if int(i.get("shbtn") or 0) == 0]
        pick = [i for i in items if _s(i.get("shtitle")) == item_title] if item_title else items
        if len(pick) != 1:
            if not items:
                break                                  # 这个人不能再往下审了（下一级是别人的）
            names = "、".join(_s(i.get("shtitle")) for i in items)
            raise ErpError(f"ERP 里能按的审核项是 {names}，本厂资料里配的是「{item_title or '未提供'}」，没有审核。",
                           code="config")
        say(f"正在审核（{level_zh(placed)}）")
        _pass(session, djno, pick[0], "T")
        now = _s(head(session, djno).get("Placed"))
        if rank(now) <= rank(placed):
            break
        placed = now
    done = rank(placed) >= target
    tasks = tasks_of(session, djno) if placed == "T" else []
    if placed == "T":
        said = "已审核。"
        if tasks:
            said += "ERP 生成了生产任务单 " + "、".join(t["djno"] for t in tasks) + "。"
    elif rank(placed) > 0:
        said = f"已审到{level_zh(placed)}。" if done else f"审到{level_zh(placed)}，下一级这个账号审不了。"
    else:
        said = "没有审核：这个账号在 ERP 里审不了这一单。"
    return {"done": done, "placed": placed, "warnings": warnings, "said": said, "tasks": tasks}


def tasks_of(session, djno: str) -> list[dict]:
    """这张订单在 ERP 里的生产任务单（2026-11-18 拿锦绣前程最近 85 张任务单对过）：订单审到生效那一刻 ERP 自己生成，
    **按「产品 + 工艺流程」分组、一组一张**，号是订单号接「.1」「.2」（同一个产品、有几行多了打孔，也分成两张）；
    人还能在 ERP「任务单管理」里再拆。明言大脑这一单的订单号是订单号本身（不带 .n，`order_ops.normalize_order_no`
    认任务单号时去掉 .n 对到这一单）。读不出回 []（只是说不出来，不算没审成）。
    读法在 `tasks.list_tasks`（2026-12-02 起，翻页取全、照分单序排好）；吞错只在这一层——车间那边读任务单要的是照抛。"""
    from bll.erp_api import tasks as erp_tasks

    try:
        rows = erp_tasks.list_tasks(session, djno)
    except ErpError:
        return []
    return [{"djno": t["task_no"], "item": t["product"], "pieces": t["pieces_raw"], "wip": t["wip"]} for t in rows]

