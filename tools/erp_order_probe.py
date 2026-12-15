# -*- coding: utf-8 -*-
"""ERP 订单清单只读探查：按客户、按日期筛订单那几个参数叫什么，订单明细挂的销售合同与「返利平方单价」在哪一格
（2026-12-14，明言AI 读 ERP 订单出返利审批表）。

为什么要有这个脚本
------------------
用户 2026-12-14：「今天锦绣前程张迪尝试用明言AI读取erp中某公司11月的所有订单然后出返利审批表，没有成功。」明言AI 读不了 ERP
（`bll/erp_api` 只有录单那条路与车间读任务单）。要读「某客户某个月的全部订单」，得先知道 `/SellOrder/List` 按客户、按日期
筛的参数名（前端脚本里找 + 拿几组候选名真筛一次看条数对不对），以及订单明细上挂销售合同的那几格（`TransNo` / `TransID`，
11-18 挂合同时见过）对不对得上合同明细（`/SaleSoCtrl/Line`）那一行的 `FLPrice`。

它做什么（全是 GET，不写 ERP、不写库、不写数据盘）
------------------------------------------------
- 前端脚本里带 SellOrder / SaleSoCtrl 字样的视图、控制器：印出 `name:` 字段名与请求参数名（只印名字）；
- `/SellOrder/List` 不带条件一页：键名与类型、顶层几格、新的在前还是旧的在前；
- 拿第一行的客户与 2026-11 整月，挨个试几组候选筛法：印条数、其中客户对得上 / 日期落在范围里的条数（**不印客户名与日期**）；
- 第一张订单的明细：键名与类型；`TransNo` 像不像 S 号、合同明细里有没有 `LID` = `TransID` 那一行、那一行有没有 `FLPrice`；
- `/SaleSoCtrl/List` 一页的键名。
**不印任何值**：客户名、尺寸、单价金额一个都不印（单价金额类的键连类型都打码）；不印口令。

2026-12-14 在锦绣前程的真 ERP 上跑过两趟（用户「可以，直接跑」；账号只经环境变量交进来，没存盘），探到的写进了
`bll/erp_api/orders_read.py` 文件头：
- `/SellOrder/List` 按 `CTName` / `ctname` / `CTNo` 服务端能筛（Customer / KeyWord / query 不认）；按日期是前端检索栏 `dstart` / `dend`
  （BDate / EDate、DJDate1 / DJDate2 等都不认），`datetype` 取 ''（单据日期）/ 'jh'（交货日期）/ 'tg'（审核日期）；**带日期范围一次
  交回全部行、不翻页**（第 1 页、第 2 页、limit=200 都是同样 334 行）；不带日期只给最近几天 30 行；新的在前；顶层只有 success / records。
- 订单明细上 `FLPrice`（返利平方单价）、`PFPrice`、`Price`、`TransNo` / `TransID` 都在；`TransNo` 像 S 号、`TransID` 对得上合同明细
  （`/SaleSoCtrl/Line`）里一行的 `LID`，那一行的 FLPrice 与订单行一样；订单行 Price 与 PFPrice 不一样或一边空。
- `/SaleSoCtrl/List` 的 CTName 服务端筛不了。

跑法（口令只经环境变量，不进文件、不进日志）
------------------------------------------
    set ERP_PROBE_USER=…  &  set ERP_PROBE_PASS=…
    .venv\\Scripts\\python.exe -X utf8 tools\\erp_order_probe.py
没设这两个变量时用这台电脑上存着的 ERP 账号（`bll/erp_api/account.py`）。**不是 pytest 的一部分**（测试全程不连 ERP）。
"""
from __future__ import annotations

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

#: 试按客户筛的几组参数名（值都是第一行那张单的客户）
CUSTOMER_KEYS = ("CTName", "ctname", "CTNo", "Customer", "KeyWord", "keyword", "query")
#: 试按日期筛的几组参数名（值都是 2026-11-01 到 2026-11-30）
DATE_PAIRS = (("dstart", "dend"), ("BDate", "EDate"), ("DJDate1", "DJDate2"))
#: 前端「订单管理」检索栏里日期那一格的类型（`datetype`）试这几个值
DATE_TYPES = ("", "0", "1", "2", "DJDate", "djdate")
SINCE, UNTIL = "2026-11-01", "2026-11-30"
_NAME_RE = re.compile(r"""name\s*:\s*['"]([A-Za-z_]\w*)['"]""")
_PARAM_RE = re.compile(r"""(?:params|extraParams)\s*[.:=]\s*\{([^{}]{0,600})\}""")
_KEY_RE = re.compile(r"""['"]?([A-Za-z_]\w*)['"]?\s*:""")
_CLASS_RE = re.compile(r"""['"](XZ\.(?:view|controller|store|model)\.[\w.]*(?:SellOrder|SaleSo)\w*(?:\.\w+)*)['"]""")
_S_NO_RE = re.compile(r"^S\d{6,}$")


def _open():
    from bll.erp_api import session as erp_session

    user, password = os.environ.get("ERP_PROBE_USER", ""), os.environ.get("ERP_PROBE_PASS", "")
    if not (user and password):
        return erp_session.open_session()
    from bll.erp_api.settings import order_settings
    from bll.erp_web import configured_url

    url = configured_url(None)
    if not url:
        raise erp_session.ErpError("本厂资料里没有 ERP 地址。", code="config")
    return erp_session.ErpSession(url, user, password, timeout=order_settings(None)["timeout_s"])


def _shape(rows: list) -> dict:
    from bll.erp_api.tasks import is_price_key

    keys: dict = {}
    for row in rows[:20]:
        for key, value in (row or {}).items():
            if key not in keys or keys[key] == "NoneType":
                keys[key] = "（价）" if is_price_key(key) else type(value).__name__
    return keys


def _script(session, path: str) -> str:
    from bll.erp_api.session import ErpError

    try:
        return session._request("GET", path, retry=False).text or ""      # noqa: SLF001 - 只读一份静态脚本
    except ErpError as exc:
        if exc.code in ("blocked", "config", "network", "login"):
            raise
        return ""


def front_end(session) -> list[str]:
    """前端脚本里 SellOrder / SaleSoCtrl 那几份：字段名与请求参数名。"""
    out: list[str] = []
    app = _script(session, "/App/app.js")
    classes = sorted(set(_CLASS_RE.findall(app)))
    guesses = ["XZ.view.SellOrder.List", "XZ.view.SellOrder.Main", "XZ.view.SellOrder.Search", "XZ.controller.SellOrder",
               "XZ.store.SellOrder", "XZ.view.SaleSoCtrl.List", "XZ.controller.SaleSoCtrl"]
    out.append(f"app.js {'读到' if app else '没读到'}；里面带 SellOrder / SaleSo 的类 {len(classes)} 个")
    seen = 0
    for cls in classes + [g for g in guesses if g not in classes]:
        parts = cls.split(".")[1:]
        path = "/app/" + "/".join(parts) + ".js"
        text = _script(session, path)
        if not text:
            continue
        seen += 1
        names = sorted(set(_NAME_RE.findall(text)))
        params = sorted({k for block in _PARAM_RE.findall(text) for k in _KEY_RE.findall(block)})
        urls = sorted(set(re.findall(r"""['"](/(?:SellOrder|SaleSoCtrl)/\w+)""", text)))
        out.append(f"【{path}】接口 {'、'.join(urls) or '无'}")
        if params:
            out.append(f"  请求参数名：{'、'.join(params)}")
        if names:
            out.append(f"  name: 字段名：{'、'.join(names[:80])}")
        if seen >= 14:
            break
    if not seen:
        out.append("一份 SellOrder / SaleSoCtrl 的前端脚本都没读到。")
    return out


def _list(session, params: dict) -> tuple[list, dict]:
    from bll.erp_api import catalog

    data = session.get_json("/SellOrder/List", params)
    top = {k: type(v).__name__ for k, v in data.items()} if isinstance(data, dict) else {}
    total = data.get("total") if isinstance(data, dict) else None
    return catalog.records(data), {"top": top, "total": total}


def run(session) -> list[str]:
    from bll import dates
    from bll.erp_api import catalog
    from bll.erp_api.session import ErpError

    lines = ["== 前端脚本"] + front_end(session) + [""]
    base = {"page": 1, "start": 0, "limit": 50}
    rows, meta = _list(session, base)
    lines.append(f"== /SellOrder/List 不带条件：{len(rows)} 行；顶层 {meta['top']}；total {'有' if meta['total'] is not None else '没有'}"
                 + (f"（{meta['total']}）" if meta["total"] is not None else ""))
    days = [dates.parse(r.get("DJDate")) for r in rows]
    days = [d for d in days if d is not None]
    if len(days) >= 2:
        lines.append("  先后：" + ("新的在前" if days[0] >= days[-1] else "旧的在前")
                     + f"；这一页头尾相差 {abs((days[0] - days[-1]).days)} 天")
    lines.append("  键：" + "、".join(f"{k}:{t}" for k, t in sorted(_shape(rows).items())))
    if not rows:
        return lines
    who = str(rows[0].get("CTName") or "")
    lines.append("")
    lines.append("== 按客户筛（客户 = 第一行那张单的客户，不印名字）")
    for key in CUSTOMER_KEYS:
        value = who if key != "CTNo" else str(rows[0].get("CTNo") or "")
        if not value:
            lines.append(f"  {key}: 第一行没有这一格的值，没试")
            continue
        try:
            got, m = _list(session, {**base, key: value})
        except ErpError as exc:
            lines.append(f"  {key}: 没读成（{exc.said}）")
            continue
        hit = sum(1 for r in got if str(r.get("CTName") or "") == who)
        lines.append(f"  {key}: {len(got)} 行，客户对得上 {hit} 行；total {m['total']}")
    lines.append("")
    lines.append(f"== 按日期筛（{SINCE} 到 {UNTIL}）")
    lo, hi = dates.parse(SINCE), dates.parse(UNTIL)
    for a, b in DATE_PAIRS:
        for kind in DATE_TYPES if a == "dstart" else ("",):
            params = {**base, a: SINCE, b: UNTIL, **({"datetype": kind} if kind else {})}
            try:
                got, m = _list(session, params)
            except ErpError as exc:
                lines.append(f"  {a}/{b} datetype={kind or '不给'}: 没读成（{exc.said}）")
                continue
            inside = sum(1 for r in got if (d := dates.parse(r.get("DJDate"))) is not None and lo <= d <= hi)
            lines.append(f"  {a}/{b} datetype={kind or '不给'}: {len(got)} 行，制单日期落在范围里 {inside} 行")
    # 客户 + 日期一起筛；翻页（page 2 / start 30）、limit 给大
    try:
        got, _m = _list(session, {**base, "CTName": who, "dstart": SINCE, "dend": UNTIL})
        inside = sum(1 for r in got if (d := dates.parse(r.get("DJDate"))) is not None and lo <= d <= hi)
        lines.append(f"  CTName + dstart/dend: {len(got)} 行，客户对得上 {sum(1 for r in got if str(r.get('CTName') or '') == who)}、"
                     f"日期在范围里 {inside}")
        p1, _ = _list(session, {"page": 1, "start": 0, "limit": 30, "dstart": SINCE, "dend": UNTIL})
        p2, _ = _list(session, {"page": 2, "start": 30, "limit": 30, "dstart": SINCE, "dend": UNTIL})
        big, _ = _list(session, {"page": 1, "start": 0, "limit": 200, "dstart": SINCE, "dend": UNTIL})
        overlap = len({r.get("DJNo") for r in p1} & {r.get("DJNo") for r in p2})
        lines.append(f"  翻页：第 1 页 {len(p1)} 行、第 2 页 {len(p2)} 行、两页重的 {overlap} 张；limit=200 一页 {len(big)} 行")
    except ErpError as exc:
        lines.append(f"  客户 + 日期 / 翻页没读成：{exc.said}")
    view = _script(session, "/app/view/SellOrder/List.js")
    at = view.find("datetype")
    if at >= 0:
        snippet = re.sub(r"\s+", " ", view[max(0, at - 400):at + 600])
        lines.append("  前端 datetype 那一段（界面配置，不是业务数据）：" + snippet[:1000])
    for key in ("dstart", "dend"):
        at = view.find(key)
        if at >= 0:
            lines.append(f"  前端 {key} 那一段：" + re.sub(r"\s+", " ", view[max(0, at - 200):at + 200])[:400])
    lines.append("")
    first = str(rows[0].get("DJNo") or "")
    linked = next((r for r in rows if str(r.get("DJNo") or "")), None)
    lines.append("== 订单明细（第一张单）")
    try:
        items = catalog.records(session.get_json("/SellOrder/Line", {"djno": first}))
    except ErpError as exc:
        lines.append(f"  没读成：{exc.said}")
        items = []
    lines.append(f"  {len(items)} 行；键：" + "、".join(f"{k}:{t}" for k, t in sorted(_shape(items).items())))
    # 往下找一张明细挂了销售合同的单（前 15 张里找）
    trans = None
    for r in rows[:15]:
        no = str(r.get("DJNo") or "")
        if not no:
            continue
        try:
            its = items if no == first else catalog.records(session.get_json("/SellOrder/Line", {"djno": no}))
        except ErpError:
            continue
        hit = next((i for i in its if str(i.get("TransNo") or "").strip()), None)
        if hit is not None:
            trans = hit
            break
    if trans is None:
        lines.append("  前 15 张单的明细里没见到 TransNo 有值的行")
    else:
        tno, tid = str(trans.get("TransNo") or "").strip(), str(trans.get("TransID") or "").strip()
        lines.append(f"  有一行 TransNo {'像 S 号' if _S_NO_RE.match(tno) else '不像 S 号'}，TransID {'有值' if tid else '空着'}")
        try:
            clines = catalog.records(session.get_json("/SaleSoCtrl/Line", {"djno": tno}))
        except ErpError as exc:
            lines.append(f"  合同明细没读成：{exc.said}")
            clines = []
        lines.append(f"  合同明细 {len(clines)} 行；键：" + "、".join(f"{k}:{t}" for k, t in sorted(_shape(clines).items())))
        match = [c for c in clines if str(c.get("LID") or "").strip() == tid]
        lines.append(f"  LID = TransID 的合同行 {len(match)} 行；那一行 FLPrice {'有值' if match and str(match[0].get('FLPrice') or '').strip() not in ('', 'None') else '空着或没有'}")
        if match:
            from bll.numfmt import parse_num

            a, b = parse_num(trans.get("FLPrice")), parse_num(match[0].get("FLPrice"))
            lines.append(f"  订单那一行的 FLPrice 与合同那一行的 {'一样' if a is not None and b is not None and abs(a - b) < 1e-6 else '不一样或有一边空'}；"
                         f"订单那一行 FLPrice {'大于 0' if a else '是 0 或空'}")
            pa, pb = parse_num(trans.get("PFPrice")), parse_num(match[0].get("Price"))
            pc = parse_num(trans.get("Price"))
            lines.append(f"  订单行 PFPrice 与合同行 Price {'一样' if pa is not None and pb is not None and abs(pa - pb) < 1e-6 else '不一样或有一边空'}；"
                         f"订单行 Price 与 PFPrice {'一样' if pa is not None and pc is not None and abs(pa - pc) < 1e-6 else '不一样或有一边空'}")
            per = [parse_num(trans.get(k)) for k in ("Length", "Width", "Num", "PJSMJ", "ZJSMJ", "ZMJ", "PMJ")]
            lines.append("  订单行 Length/Width/Num/PJSMJ/ZJSMJ/ZMJ/PMJ 有值：" + "/".join("有" if v else "空" for v in per)
                         + (f"；ZJSMJ ≈ PJSMJ × Num {'对' if per[3] and per[2] and per[4] and abs(per[3] * per[2] - per[4]) < 0.01 else '不对'}"
                            if per[3] and per[2] and per[4] else ""))
        same_item = [c for c in clines if str(c.get("ItemID") or "") == str(trans.get("ItemID") or "")]
        lines.append(f"  合同里同一产品（ItemID 一样）的行 {len(same_item)} 行")
    lines.append("")
    try:
        heads = catalog.records(session.get_json("/SaleSoCtrl/List", {"page": 1, "start": 0, "limit": 20}))
        lines.append(f"== /SaleSoCtrl/List 一页 {len(heads)} 行；键：" + "、".join(f"{k}:{t}" for k, t in sorted(_shape(heads).items())))
        if heads and who:
            got = catalog.records(session.get_json("/SaleSoCtrl/List", {"page": 1, "start": 0, "limit": 50, "CTName": who}))
            lines.append(f"  CTName 筛：{len(got)} 行，客户对得上 {sum(1 for r in got if str(r.get('CTName') or '') == who)} 行")
    except ErpError as exc:
        lines.append(f"== /SaleSoCtrl/List 没读成：{exc.said}")
    if linked is None:
        lines.append("（没有带单号的行）")
    return lines


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    from bll.erp_api.session import ErpError

    try:
        with _open() as session:
            print("\n".join(run(session)))
    except ErpError as exc:
        print(f"没探成：{exc.said}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
