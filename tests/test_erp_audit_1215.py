# -*- coding: utf-8 -*-
"""ERP 交互排查（2026-12-15 用户：「借此机会，排查一下erp交互相关的问题，重点考察订单号返回对应、任务单在车间中的对应
和写入时的格式不符引起的录入失败」）——第一批，只改代码、不碰真 ERP 的三处（订单助手那一处在 `test_order_assist_stuck_1213.py`）：

1. **读 ERP 前端模型脚本不认注释**：订单模型里被注释掉的 `// defaultValue: '现金'`（结算方式）、`'001'`（订单类型）、
   `//defaultValue:'产品'`（统计分类）原先都被当成缺省值交上去——锦绣前程本厂资料没配结算方式，明言大脑录进去的每一单都是
   「现金」；`//calculate:` 那一行又让 `IsQrcode` 被当成算出来的整个丢掉。拿 12-08 抓下来的真模型脚本比过：只变了这几格。
2. **ERP 说没成的原因别丢、错误页的要点进运行记录**：原因写在 `message` 里的原先只说「ERP 说没成。」；回 500 错误页、回来的
   不是数据时 ERP 自己写的那句原因哪儿都没留下，格式不对被拒查不了。给人看的那一句不变，要点只进运行记录、只记回话不记参数。
3. **车间一轮同步的范围**：待下发的单（最老的先）排在近几天的订单前面，攒过 `sync.max_orders`（缺省 40）之后新审的订单
   一张都进不来、待下发的也总是同样那几张被同步。现在本机还没有的新订单先给，待下发的按上次同步的先后轮着来。

零联网：假 ERP（`httpx.MockTransport`）与临时库。
"""

from __future__ import annotations

import json

import httpx
import pytest

from bll.erp_api import order_push
from bll.erp_api import session as erp_session
from bll.erp_api.session import ErpError, ErpSession
from tests.erp_fake import URL, FakeErp


# ---------------------------------------------------------------- 1. 模型脚本里的注释

#: 照真 ERP 订单模型（/app/model/SellOrder.js，2026-12-08 抓的）那几处写法缩的一份
_MODEL_WITH_COMMENTS = """Ext.define('XZ.model.SellOrder', {
    extend: 'Ext.data.Model',
    fields: [{
        name: 'DJNo',
        type: 'string'
    }, {
        name: 'SoType',
        type: 'string'
		// ,
        // defaultValue: '001'
    }, {
        name: 'PayType',
        type: 'string'
        // ,
        // defaultValue: '现金'
    }, {
        name: 'FHType',
        type: 'string',
        defaultValue: '自提'
    }, {
        name: 'Memo',
        type: 'string',
        defaultValue: 'http://不是注释 // 也不是'
    }, {
        name: 'StatisticsType',
        //defaultValue:'产品',
        type: 'string'
    }, {
        name: 'IsQrcode',
        type: 'int'
		//calculate:(d)=>{return d.IsQrcode===1?'是':'否';}
    }, {
        /* name: 'Gone', */
        name: 'MinMJ',
        type: 'float',
        defaultValue: 0.5
    }, {
        name: 'IsQrcodeName',
        type: 'string',
        calculate: function (d) { return d.IsQrcode === 1 ? '是' : '否'; }
    }],
    proxy: { type: 'ajax', url: '/SellOrder/List' }
});
"""


def test_commented_out_defaults_are_not_sent_as_defaults():
    got = order_push.model_fields(_MODEL_WITH_COMMENTS)
    assert got["PayType"] == "", "注释掉的「现金」不是缺省（原先每一单都交成现金）"
    assert got["SoType"] == "" and got["StatisticsType"] == ""
    assert got["IsQrcode"] == 0, "注释掉的 calculate 不算：字段照交（原先整个丢了）"
    assert got["FHType"] == "自提" and got["MinMJ"] == 0.5, "没注释的缺省照读"
    assert got["Memo"] == "http://不是注释 // 也不是", "引号里的 // 不是注释"
    assert "IsQrcodeName" not in got and "Gone" not in got


def test_order_header_no_longer_says_cash_when_the_profile_does_not():
    """表头：本厂资料的 `order_defaults` 没写结算方式，就不交「现金」（ERP 自己的窗口那一格是空着或照客户档案带）。"""
    fields = order_push.model_fields(_MODEL_WITH_COMMENTS)
    assert fields["PayType"] == ""
    with_cash = order_push.model_fields(_MODEL_WITH_COMMENTS.replace("// defaultValue: '现金'", "defaultValue: '现金'")
                                        .replace("        // ,\n", "        ,\n"))
    assert with_cash["PayType"] == "现金", "真写着的缺省照旧认"


# ---------------------------------------------------------------- 2. ERP 说没成的原因、错误页的要点

def _replying(fake: FakeErp, path: str, response):
    """到 `path` 那一步回 `response`（别的照假 ERP 走）。"""
    def handler(request):
        if request.url.path == path:
            return response
        return fake.handle(request)

    return ErpSession(URL, "2026017", "pw", transport=httpx.MockTransport(handler))


def test_a_refusal_written_in_message_keeps_its_reason(capsys):
    body = json.dumps({"success": False, "message": "楼层编号超长"}, ensure_ascii=False)
    with _replying(FakeErp(), "/SellOrder/QuickEditLine", httpx.Response(200, text=body)) as s:
        with pytest.raises(ErpError) as got:
            s.post_form("/SellOrder/QuickEditLine", {"id": 1})
    assert got.value.said == "ERP 说：楼层编号超长" and got.value.code == "refused"
    assert "楼层编号超长" in capsys.readouterr().err


def test_a_refusal_without_a_reason_logs_what_erp_sent(capsys):
    body = json.dumps({"success": False, "code": 17}, ensure_ascii=False)
    with _replying(FakeErp(), "/SellOrder/QuickEditLine", httpx.Response(200, text=body)) as s:
        with pytest.raises(ErpError) as got:
            s.post_form("/SellOrder/QuickEditLine", {"id": 1})
    assert got.value.said == "ERP 说没成。"
    assert '"code": 17' in capsys.readouterr().err


def test_an_error_page_says_the_status_and_logs_erps_own_reason_without_the_request(capsys):
    page = ("<html><head><title>输入字符串的格式不正确。</title><style>body{color:red}</style></head>"
            "<body><h1>“/”应用程序中的服务器错误。</h1><h2><i>输入字符串的格式不正确。</i></h2>"
            "<script>var x = 1;</script></body></html>")
    with _replying(FakeErp(), "/SellOrder/RapidInput", httpx.Response(500, text=page)) as s:
        with pytest.raises(ErpError) as got:
            s.post_form("/SellOrder/RapidInput", {"DJNo": "JX261215001", "lines": "[口令不该进日志]"})
    assert got.value.said == "ERP 回了 500。" and got.value.code == "http"
    err = capsys.readouterr().err
    assert "/SellOrder/RapidInput 回了 500：" in err and "输入字符串的格式不正确" in err
    assert "<" not in err.split("回了 500：", 1)[1], "去掉网页标签"
    assert "color:red" not in err and "var x" not in err
    assert "口令不该进日志" not in err and "JX261215001" not in err, "只记回话，不记交上去的参数"


def test_a_reply_that_is_not_data_logs_its_gist(capsys):
    with _replying(FakeErp(), "/SellOrder/Line", httpx.Response(200, text="<b>系统繁忙</b>")) as s:
        with pytest.raises(ErpError) as got:
            s.get_json("/SellOrder/Line", {"djno": "JX1"})
    assert got.value.said == erp_session.NOT_DATA
    assert "/SellOrder/Line 回来的不是数据：系统繁忙" in capsys.readouterr().err


def test_the_logged_gist_is_cut_short():
    assert len(erp_session._gist("<p>" + "错" * 1000 + "</p>")) == erp_session.GIST_CHARS    # noqa: SLF001


# ---------------------------------------------------------------- 3. 车间一轮同步的范围

@pytest.fixture
def shop_conn(tmp_path):
    from bll.store import db

    c = db.connect(str(tmp_path / "shop.db"))
    yield c
    c.close()


def _draft(conn, order_no: str, synced_at: str):
    from bll.shop import model, store

    task = model.ShopTask(task_no=f"{order_no}.1", order_no=order_no, order_uid=f"uid-{order_no}")
    sheet, _new = store.upsert_sheet(conn, task, synced_at=synced_at)
    conn.commit()
    return sheet


def test_new_orders_get_in_even_when_drafts_fill_the_cap(shop_conn, monkeypatch):
    """41 张订单压着没下发：原先近几天新审的订单一张都排不进这一轮（只有手输单号才看得到）。"""
    from bll.erp_api import tasks as erp_tasks
    from bll.shop import config as shop_config, sync

    for n in range(41):
        _draft(shop_conn, f"JX2612{n:05d}", f"2026-12-15 10:{n:02d}:00")
    monkeypatch.setattr(erp_tasks, "recent_orders", lambda _s, _d: ["JX261215901", "JX261200003"])
    got = sync.scope(shop_conn, object(), conf=shop_config.settings({"sync": {"max_orders": 40}}))
    assert len(got) == 40
    assert got[0] == "JX261215901", "本机还没有任务单的新订单先给"
    assert got[1] == "JX261200000", "待下发的：上次同步最早的先"
    assert "JX261200040" not in got, "最近刚同步过的那张这一轮让出来"


def test_drafts_take_turns_by_when_they_were_last_synced(shop_conn, monkeypatch):
    from bll.shop import config as shop_config, store, sync

    for n, at in enumerate(("2026-12-15 10:00:00", "2026-12-15 09:00:00", "")):
        _draft(shop_conn, f"JX26121500{n}", at)
    conf = shop_config.settings({"sync": {"max_orders": 2}})
    assert sync.scope(shop_conn, None, conf=conf) == ["JX261215002", "JX261215001"], "没同步过的、最久没同步的先"
    sheet = next(s for s in store.list_sheets(shop_conn) if s.order_no == "JX261215002")
    store.touch(shop_conn, sheet.id, synced_at="2026-12-15 11:00:00")
    shop_conn.commit()
    assert sync.scope(shop_conn, None, conf=conf) == ["JX261215001", "JX261215000"], "同步过的排到后面，轮到下一张"
