# -*- coding: utf-8 -*-
"""按号查 ERP 订单查不查得到老单：只读探查（2026-12-15 ERP 交互排查第二批，用户「写吧」）。

为什么要有这个脚本
------------------
删单核对（`bll/erp_api/gone._head`）、接着录（`order_push._existing`）、审核（`approve.head`）、车间（`tasks.order_head`）、
明言AI 按号读单（`orders_read.list_orders`）按号查单都是同一个请求：`/SellOrder/List?DJNo=<号>`，**不带日期范围**。
12-14 `tools/erp_order_probe.py` 探到：`/SellOrder/List` 不带日期时 ERP 只给最近几天约 30 行。这个请求只在当天 / 隔天的单上用过——
要是 ERP 对按号查也套「最近几天」那个窗口，两三周前的单就查不到：
- 删单核对会当成「ERP 里删了」，清掉文件夹上还有效的号，下次录建出重单；
- 接着录录到一半的老单会悄悄另取一个新号；
- 车间把老订单的任务单全判成「撤了」。
车间取「近几天的订单」（`tasks.recent_orders`）也不带日期，实际可能只覆盖两三天。这个脚本把这几样在真 ERP 上各查一次。

它做什么（全是 GET；除登录那一下，一次写都不发；不写库、不写数据盘）
------------------------------------------------------------------
1. 不带日期的订单清单：几行、最老一张是几天前的、翻第 2 页有没有新的；
2. 挑几张不同年纪的单（1～3 天、14～21 天、56～70 天、170～190 天前，用带日期范围的清单挑，那一路 12-14 验过能用；
   `--no` 还能另给几个号），每一张照上面那几处的原样按号查：查不查得到、单据 ID 对不对得上；查不到再试
   小写 `djno`、按号 + 那张单前后三天的日期范围，看哪一种查得到；再读它的生产任务单（`/ProduceTask/List?sodjno=`）
   与明细（`/SellOrder/Line?djno=`）各几行；
3. 车间那一路：`recent_orders(30 天)` 交回几张；换成带日期范围（近 30 天，按单据日期 / 审核日期）各几行。
**不印客户名、尺寸、单价金额**；印订单号与它是几天前的单（订单号是本厂自己的单号，核对时要用）。不印口令。

跑法（口令只经环境变量，不进文件、不进日志）
------------------------------------------
    set ERP_PROBE_USER=…  &  set ERP_PROBE_PASS=…
    .venv\\Scripts\\python.exe -X utf8 tools\\erp_lookup_probe.py [--no JX2611xxxxx ...]
没设这两个变量时用这台电脑上存着的 ERP 账号（`bll/erp_api/account.py`）。**不是 pytest 的一部分**（测试全程不连 ERP；
`tests/test_erp_lookup_probe.py` 在假 ERP 上锁它只发 GET、不印客户名与价）。
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

#: 挑哪几段年纪的单（多少天前，含两头）
AGES = ((1, 3), (14, 21), (56, 70), (170, 190))
#: 车间「近几天的订单」看多少天（同 `config/shop.example.yaml` 的 `sync.recent_days` 缺省）
RECENT_DAYS = 30
#: 按号查不到时，按号 + 那张单前后几天的日期范围再试一次
NEAR_DAYS = 3
ORDER_LIST = "/SellOrder/List"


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


def _s(value) -> str:
    return str(value or "").strip()


def _rows(session, params: dict) -> list:
    from bll.erp_api import catalog

    return catalog.records(session.get_json(ORDER_LIST, params))


def _day(row):
    from bll import dates

    return dates.parse((row or {}).get("DJDate"))


def _ago(day, today: date):
    return (today - day).days if day is not None else None


def recent_list(session, today: date) -> list[str]:
    """不带日期的订单清单：几行、最老一张几天前、翻页有没有新的。"""
    out = ["== 不带日期的订单清单（车间 recent_orders、删单核对按号查用的都是这个接口）"]
    first = _rows(session, {"page": 1, "start": 0, "limit": 100})
    ages = [a for a in (_ago(_day(r), today) for r in first) if a is not None]
    out.append(f"  第 1 页 {len(first)} 行；单据日期最新 {min(ages) if ages else '读不出'} 天前、最老 {max(ages) if ages else '读不出'} 天前")
    second = _rows(session, {"page": 2, "start": len(first), "limit": 100})
    seen = {_s(r.get("DJNo")) for r in first}
    fresh = [r for r in second if _s(r.get("DJNo")) not in seen]
    out.append(f"  第 2 页 {len(second)} 行，其中第 1 页没有的 {len(fresh)} 张（0 = ERP 不认翻页）")
    return out


def pick_samples(session, today: date) -> tuple[list[dict], list[str]]:
    """各段年纪各挑一张有单号的单（带日期范围的清单挑：那一路 12-14 在真 ERP 上验过）。"""
    from bll.erp_api.session import ErpError

    picked: list[dict] = []
    said: list[str] = []
    for lo, hi in AGES:
        since, until = today - timedelta(days=hi), today - timedelta(days=lo)
        try:
            rows = _rows(session, {"page": 1, "start": 0, "limit": 50,
                                   "dstart": since.isoformat(), "dend": until.isoformat()})
        except ErpError as exc:                            # 一段挑不出不拦别的
            said.append(f"  {lo}～{hi} 天前：带日期的清单没读成（{exc.said}）")
            continue
        row = next((r for r in rows if _s(r.get("DJNo")) and _day(r) is not None
                    and lo <= _ago(_day(r), today) <= hi), None)
        if row is None:
            said.append(f"  {lo}～{hi} 天前：带日期的清单交回 {len(rows)} 行，没有落在这一段里、带单号的")
            continue
        picked.append({"no": _s(row["DJNo"]), "djid": _s(row.get("DJID")), "day": _day(row),
                       "label": f"{_ago(_day(row), today)} 天前"})
    return picked, said


def look_up(session, sample: dict, today: date) -> tuple[list[str], bool | None]:
    """一张单照各处的原样按号查一遍；查不到再换两种问法。回 (几行, 按号查得到没有；没读成是 None)。"""
    from bll.erp_api import gone, tasks
    from bll.erp_api.session import ErpError

    no = sample["no"]
    out = [f"【{no}】{sample['label']}"]
    try:
        raw = _rows(session, {"DJNo": no, "page": 1, "start": 0, "limit": 5})
        head = gone._head(session, no)                    # noqa: SLF001 - 照删单核对的原样
    except ErpError as exc:
        out.append(f"  按号查（不带日期）没读成：{exc.said}")
        return out, None
    others = sum(1 for r in raw if _s(r.get("DJNo")).upper() != no.upper())
    if head is None:
        out.append(f"  按号查（不带日期，删单核对 / 接着录 / 审核 / 车间 都是这一个请求）：查不到；ERP 交回 {len(raw)} 行，"
                   f"都不是这张单（{others} 行别的单）")
    else:
        same = (not sample["djid"]) or _s(head.get("DJID")) == sample["djid"]
        out.append(f"  按号查（不带日期，删单核对 / 接着录 / 审核 / 车间 都是这一个请求）：查得到；ERP 交回 {len(raw)} 行"
                   f"（{others} 行别的单）；单据 ID {'对得上' if same else '对不上'}")
    try:
        shop = tasks.order_head(session, no)
        out.append(f"  车间 tasks.order_head：{'查得到' if shop is not None else '查不到'}")
    except ErpError as exc:
        out.append(f"  车间 tasks.order_head 没读成：{exc.said}")
    if head is None:
        try:
            low = [r for r in _rows(session, {"djno": no, "page": 1, "start": 0, "limit": 5})
                   if _s(r.get("DJNo")).upper() == no.upper()]
            out.append(f"  换小写 djno：{'查得到' if low else '查不到'}")
        except ErpError as exc:
            out.append(f"  换小写 djno 没读成：{exc.said}")
        day = sample.get("day")
        if day is not None:
            since, until = day - timedelta(days=NEAR_DAYS), min(today, day + timedelta(days=NEAR_DAYS))
            try:
                near = _rows(session, {"DJNo": no, "page": 1, "start": 0, "limit": 5,
                                       "dstart": since.isoformat(), "dend": until.isoformat()})
                hit = [r for r in near if _s(r.get("DJNo")).upper() == no.upper()]
                out.append(f"  按号 + 前后 {NEAR_DAYS} 天的日期范围：{'查得到' if hit else '查不到'}；ERP 交回 {len(near)} 行"
                           f"（{len(near) - len(hit)} 行别的单：多于 0 = 带了日期之后号不筛了）")
            except ErpError as exc:
                out.append(f"  按号 + 日期范围没读成：{exc.said}")
    try:
        out.append(f"  生产任务单（/ProduceTask/List?sodjno=）：{len(tasks.list_tasks(session, no))} 张")
    except ErpError as exc:
        out.append(f"  生产任务单没读成：{exc.said}")
    try:
        from bll.erp_api import catalog

        lines = catalog.records(session.get_json("/SellOrder/Line", {"djno": no}))
        out.append(f"  明细（/SellOrder/Line?djno=）：{len(lines)} 行")
    except ErpError as exc:
        out.append(f"  明细没读成：{exc.said}")
    return out, head is not None


def recent_for_shop(session, today: date) -> list[str]:
    """车间取「近几天的订单」：现在的 recent_orders，对比带日期范围（单据日期 / 审核日期）各几行。"""
    from bll import dates
    from bll.erp_api import tasks
    from bll.erp_api.session import ErpError

    out = [f"== 车间「近 {RECENT_DAYS} 天的订单」"]
    try:
        got = tasks.recent_orders(session, RECENT_DAYS)
        out.append(f"  现在的 recent_orders（不带日期、翻页）：{len(got)} 张")
    except ErpError as exc:
        out.append(f"  现在的 recent_orders 没读成：{exc.said}")
    since = (today - timedelta(days=RECENT_DAYS)).isoformat()
    for kind, name, key in (("", "单据日期", "DJDate"), ("tg", "审核日期", "TGDate")):
        try:
            rows = _rows(session, {"page": 1, "start": 0, "limit": 100, "dstart": since, "dend": today.isoformat(),
                                   "datetype": kind})
        except ErpError as exc:
            out.append(f"  带日期范围（按{name}）没读成：{exc.said}")
            continue
        inside = sum(1 for r in rows if (d := dates.parse(r.get(key))) is not None and _ago(d, today) <= RECENT_DAYS)
        out.append(f"  带日期范围（按{name}，datetype={kind or '空'}）：{len(rows)} 行，{key} 落在近 {RECENT_DAYS} 天的 {inside} 行")
    return out


def run(session, *, today: date | None = None, extra=()) -> list[str]:
    from bll import clock

    today = today or clock.now().date()
    lines = [f"今天（北京时间）{today.isoformat()}", ""]
    lines += recent_list(session, today) + [""]
    samples, said = pick_samples(session, today)
    samples += [{"no": _s(no).upper(), "djid": "", "day": None, "label": "另给的号"} for no in extra or () if _s(no)]
    lines.append("== 按号查单")
    lines += said
    verdict: list[str] = []
    for sample in samples:
        got, found = look_up(session, sample, today)
        lines += got
        result = "没读成" if found is None else ("查得到" if found else "查不到")
        verdict.append(f"  {sample['no']}（{sample['label']}）：按号查（不带日期）{result}")
    lines.append("")
    lines += recent_for_shop(session, today)
    lines += ["", "== 结论（按号查单不带日期）"] + (verdict or ["  一张都没挑出来"])
    return lines


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    parser = argparse.ArgumentParser(description="按号查 ERP 订单查不查得到老单（只读）")
    parser.add_argument("--no", action="append", default=[], help="另外要查的订单号（可给几次）")
    args = parser.parse_args()
    from bll.erp_api.session import ErpError

    try:
        with _open() as session:
            print("\n".join(run(session, extra=args.no)))
    except ErpError as exc:
        print(f"没探成：{exc.said}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
