# -*- coding: utf-8 -*-
"""`tools/erp_lookup_probe.py`（2026-12-15 ERP 交互排查第二批）：按号查 ERP 订单查不查得到老单的只读探查。假 ERP，零联网；
锁它：除登录那一下**一次写都不发**、不印客户名与单价；挑得出各段年纪的单；按号查得到 / 查不到都说得对——
后一种用一个「按号查也只认最近几天」的假 ERP 造出来（真 ERP 要是这样，删单核对会清掉老单还有效的号），
这时还要说出「按号 + 日期范围」查不查得到。"""

from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll import dates  # noqa: E402
from bll.erp_api.session import ErpSession  # noqa: E402
from tests.erp_fake import URL, FakeErp  # noqa: E402
from tools import erp_lookup_probe  # noqa: E402

TODAY = date(2026, 12, 15)
CUSTOMER = "某某幕墙工程有限公司"


def _fake() -> FakeErp:
    fake = FakeErp()
    line = {"ItemName": "8mm超白钢化", "Length": 1000, "Width": 2000, "Num": 1, "Price": 987.65}
    for no, ago in (("JX261213001", 2), ("JX261128001", 17), ("JX261013001", 63), ("JX260612001", 180)):
        fake.add_order(no, [dict(line)], ctname=CUSTOMER, day=(TODAY - timedelta(days=ago)).isoformat())
    return fake


def _windowed(fake: FakeErp, days: int = 5) -> httpx.MockTransport:
    """按号查（不带日期）也只认最近 `days` 天的假 ERP——就是这个脚本要在真 ERP 上排除的那种。"""
    def handler(request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        if request.url.path == "/SellOrder/List" and params.get("DJNo") and not params.get("dstart"):
            head = fake.orders.get(params["DJNo"])
            day = dates.parse((head or {}).get("DJDate"))
            if head is None or day is None or (TODAY - day).days > days:
                fake.calls.append((request.method, request.url.path))
                return httpx.Response(200, json={"success": True, "records": []})
        if request.url.path == "/SellOrder/List" and params.get("DJNo") and params.get("dstart"):
            fake.calls.append((request.method, request.url.path))
            head = fake.orders.get(params["DJNo"])
            return httpx.Response(200, json={"success": True, "records": [head] if head else []})
        return fake.handle(request)

    return httpx.MockTransport(handler)


def _run(transport, fake: FakeErp, **kw) -> str:
    with ErpSession(URL, "2026017", "pw", transport=transport) as s:
        text = "\n".join(erp_lookup_probe.run(s, today=TODAY, **kw))
    assert all(method == "GET" for method, path in fake.calls if path != "/Index/doLogin"), "只读：一次写都不发"
    assert CUSTOMER not in text and "987.65" not in text and "987" not in text, "不印客户名与单价"
    return text


def test_old_orders_found_by_number_are_reported_as_found():
    fake = _fake()
    text = _run(fake.transport(), fake)
    tail = text.split("== 结论", 1)[1]
    for no in ("JX261213001", "JX261128001", "JX261013001", "JX260612001"):
        assert f"{no}（" in tail and "查得到" in tail.split(no, 1)[1].split("\n", 1)[0], no
    assert "查不到" not in tail
    assert "车间 tasks.order_head：查得到" in text
    assert "明细（/SellOrder/Line?djno=）：1 行" in text


def test_an_erp_that_only_looks_up_recent_numbers_is_caught_and_the_date_range_way_is_tried():
    fake = _fake()
    text = _run(_windowed(fake), fake, extra=["jx261128001 "])
    tail = text.split("== 结论", 1)[1]
    assert "JX261213001（2 天前）：按号查（不带日期）查得到" in tail
    assert "JX261128001（17 天前）：按号查（不带日期）查不到" in tail
    assert "JX260612001（180 天前）：按号查（不带日期）查不到" in tail
    assert "JX261128001（另给的号）：按号查（不带日期）查不到" in tail, "另给的号去掉空白、转大写"
    assert "按号 + 前后 3 天的日期范围：查得到" in text
    assert "车间 tasks.order_head：查不到" in text


def test_the_recent_list_and_shop_windows_are_counted():
    fake = _fake()
    text = _run(fake.transport(), fake)
    assert "== 不带日期的订单清单" in text and "第 2 页" in text
    assert "现在的 recent_orders（不带日期、翻页）：" in text
    assert "带日期范围（按单据日期，datetype=空）：" in text and "带日期范围（按审核日期，datetype=tg）：" in text
    json.dumps(text)                                                     # 纯文字，能整份贴出来
