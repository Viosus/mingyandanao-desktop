# -*- coding: utf-8 -*-
"""明言AI 读写明言大脑服务器的工具处理函数（`bll/ai/brain_tools.py`，2026-10-14）。

全部走 `httpx.MockTransport` 或打桩的 `_new_client`，**一次真网都不打**（conftest 的断网开关挡着
`BrainClient.from_login()`；这里显式给 transport 的客户端不受它挡）。服务器的路径、参数、形状照
`tests/test_brain_client.py` 那一份（对着真仓库 `server/routers/` 核过）。
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from bll.ai import brain_tools as bt
from bll.brain import errors, present, session
from bll.brain.client import BrainClient
from bll.brain.settings import settings_from

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://106.15.230.133/sales"
TOKEN = "a" * 48


# ── 假服务器 ─────────────────────────────────────────────────────────────────

def _path(req: httpx.Request) -> str:
    p = req.url.path
    return p[len("/sales"):] if p.startswith("/sales") else p


@pytest.fixture
def server(monkeypatch):
    """`routes[(方法, 路径)]` = (状态码, JSON) 或 callable(req)；`calls` 记下每一个请求。"""
    routes: dict = {}
    calls: list = []

    def handler(req: httpx.Request) -> httpx.Response:
        key = (req.method, _path(req))
        calls.append((req.method, _path(req), dict(req.url.params)))
        if key not in routes:
            raise AssertionError(f"没想到的请求：{key}")
        resp = routes[key]
        if callable(resp):
            return resp(req)
        status, body = resp
        return httpx.Response(status, json=body)

    def make() -> BrainClient:
        return BrainClient(BASE, TOKEN, settings_from({}), username="张三",
                           transport=httpx.MockTransport(handler))

    monkeypatch.setattr(bt, "_new_client", make)
    return SimpleNamespace(routes=routes, calls=calls)


def _no_request(req: httpx.Request) -> httpx.Response:
    raise AssertionError(f"不该发请求：{req.url}")


def _raise(exc_type):
    def responder(req: httpx.Request) -> httpx.Response:
        raise exc_type("断了", request=req)
    return responder


CUSTOMER = {
    "id": 12, "name": "<b>某某玻璃</b>🎉", "short_name": "**某某**", "company_type": "门窗厂",
    "owner_username": "zhangsan", "created_at": "2026-08-01 08:00:00",
    "updated_at": "2026-10-01 10:20:30", "last_contact_at": "2026-09-30 09:00:00",
    "tax_no": "91370000", "bank_info": {"bank": "工商银行", "account": "6222000011112222"},
    "contacts": [
        {"id": 1, "name": "王总", "role": "总经理", "phone": "13800000000", "is_primary": True},
        {"id": 2, "name": "李工", "phone": None},
    ],
}

RECAP = {
    "meetings_scanned": 2,
    "todos_open": [{"id": 5, "meeting_id": 30, "kind": "todo", "title": "**发报价**",
                    "payload": {"due_text": "本周五"}, "meeting_started_at": "2026-09-30 09:00:00"}],
    "concerns": [{"meeting_id": 30, "started_at": "2026-09-30 09:00:00", "kind": "concern",
                  "text": "担心交期", "is_verbatim": False}],
    "promises": [{"meeting_id": 30, "started_at": "2026-09-30 09:00:00", "kind": "promise",
                  "text": "下周给样", "is_verbatim": True, "start_ms": 65000}],
    "open_questions": [], "cues": [],
    "recent_topics": [{"meeting_id": 30, "started_at": "2026-09-30 09:00:00", "title": "报价",
                       "detail": "单价 380 元/㎡"}],
}

MEETING_A = {"id": 30, "customer_id": 12, "customer_name": "某某玻璃", "title": "报价跟进",
             "visit_purpose": "报价跟进", "status": "analyzed", "mode": "realtime",
             "share_state": "private", "started_at": "2026-09-30 09:00:00",
             "ended_at": "2026-09-30 09:30:00", "contact_name": "王总"}
MEETING_B = {"id": 31, "customer_id": None, "title": None, "status": "weird_new",
             "mode": "imported", "segment_kind": "phone", "started_at": "2026-09-29 15:00:00"}
MEETING_C = {"id": 32, "customer_id": 12, "customer_name": "某某玻璃", "title": "关系维护",
             "status": "transcribing", "mode": "realtime", "started_at": "2026-09-28 11:00:00"}


def _detail(**extra) -> dict:
    d = dict(MEETING_A)
    d.update({
        "minutes": {"topics": [{"title": "交期", "detail": "## 两周\n- 走海运"}],
                    "decisions": [{"text": "先发样", "source": "todo", "start_ms": 65000}]},
        "summary": {"relationship_cues": ["王总老家也是青岛的"]},
        "cards": [{"id": 7, "kind": "todo", "title": "发样", "resolved": False, "body": "下周发样",
                   "payload": {"due_text": "下周一"}},
                  {"id": 8, "kind": "risk", "title": "价格敏感", "body": "<i>嫌贵</i>"}],
        "debrief": {"confirmed": {"ok": True, "content": "需求明确"}},
        "facts": {"project_name": "青岛某小区", "deposit_yuan": 19000},
        "deal_signals": [{"label": "问交期", "evidence": "什么时候能到", "start_ms": 12000}],
    })
    d.update(extra)
    return d


# ── 只读 ─────────────────────────────────────────────────────────────────────

def test_list_customers_plains_html_markdown_and_emoji(server) -> None:
    server.routes[("GET", "/api/customers")] = (200, {"items": [CUSTOMER], "total": 1})
    out = json.loads(bt.brain_customers(None, {"keyword": "某某"}))
    method, path, params = server.calls[0]
    assert params == {"limit": "20", "offset": "0", "q": "某某"}
    row = out["客户"][0]
    assert row == {"id": 12, "名称": "某某玻璃", "简称": "某某", "主联系人": "王总",
                   "电话": "13800000000", "联系人数": 2, "归属人": "zhangsan",
                   "最近联系": "2026-09-30 09:00", "最近更新": "2026-10-01 10:20"}
    assert out["列出"] == 1 and out["服务器一共"] == 1 and out["关键词"] == "某某"


def test_list_customers_says_when_there_are_more_and_when_none(server) -> None:
    server.routes[("GET", "/api/customers")] = (200, {"items": [CUSTOMER], "total": 300})
    out = json.loads(bt.brain_customers(None, {}))
    assert "300" in out["说明"] and "前 1 家" in out["说明"]
    server.routes[("GET", "/api/customers")] = (200, {"items": [], "total": 0})
    out = json.loads(bt.brain_customers(None, {"keyword": "没有这家"}))
    assert out["客户"] == [] and "没有这家" in out["说明"]


def test_customer_without_primary_contact_says_not_provided(server) -> None:
    c = dict(CUSTOMER, contacts=[{"id": 2, "name": "李工"}], owner_username=None)
    server.routes[("GET", "/api/customers")] = (200, {"items": [c]})
    out = json.loads(bt.brain_customers(None, {}))
    row = out["客户"][0]
    assert row["主联系人"] == "未提供" and row["电话"] == "未提供" and row["归属人"] == "未提供"
    assert out["服务器一共"] == "未提供"            # 服务器没给总数，不拿本页条数冒充


@pytest.mark.parametrize(("limit", "sent"), [
    (None, "20"), (5, "5"), (9999, "500"), (0, "1"), (-3, "1"), ("7", "7"), ("abc", "20"), (True, "20"),
])
def test_limit_is_clamped_to_what_the_server_allows(server, limit, sent) -> None:
    server.routes[("GET", "/api/customers")] = (200, {"items": [], "total": 0})
    args = {} if limit is None else {"limit": limit}
    bt.brain_customers(None, args)
    assert server.calls[0][2]["limit"] == sent


def test_customer_detail_with_recap_and_recent_meetings(server) -> None:
    server.routes[("GET", "/api/customers/12")] = (200, CUSTOMER)
    server.routes[("GET", "/api/customers/12/recap")] = (200, RECAP)
    server.routes[("GET", "/api/meetings")] = (200, {"items": [MEETING_A, MEETING_C], "total": 2})
    out = json.loads(bt.brain_customer(None, {"customer_id": "12"}))
    assert out["名称"] == "某某玻璃" and out["开户银行"] == "工商银行"
    assert out["行业"] == "未提供" and out["客户类型"] == "门窗厂"
    assert out["联系人"][0]["主联系人"] == "是" and out["联系人"][1]["电话"] == "未提供"
    recap = out["复盘摘要"]
    assert recap["看了几场已复盘的记录"] == 2
    todo = recap["未完成待办"][0]
    assert todo == {"待办": "发报价", "记录编号": 30, "日期": "2026-09-30", "时间要求": "本周五"}
    assert recap["上次他关心的"][0].startswith("担心交期") and present.NOT_VERBATIM_NOTE in recap["上次他关心的"][0]
    assert present.NOT_VERBATIM_NOTE not in recap["我承诺的"][0]
    assert recap["上次没谈定的"] == present.RECAP_EMPTY["open_questions"]
    assert recap["最近谈到的"][0]["议题"] == "报价"
    recent = out["最近的记录（你录的）"]
    assert [r["id"] for r in recent] == [30, 32]
    assert recent[0]["状态"] == "已复盘" and recent[1]["状态"] == "转写中"
    # 最近的记录按这家客户取、只取几场
    meet_call = [c for c in server.calls if c[1] == "/api/meetings"][0]
    assert meet_call[2]["customer_id"] == "12" and meet_call[2]["limit"] == str(bt.RECENT_MEETINGS)


def test_customer_detail_keeps_going_when_the_recap_fails(server) -> None:
    server.routes[("GET", "/api/customers/12")] = (200, CUSTOMER)
    server.routes[("GET", "/api/customers/12/recap")] = (500, {"detail": "回看算不出来"})
    server.routes[("GET", "/api/meetings")] = (200, {"items": [], "total": 0})
    out = json.loads(bt.brain_customer(None, {"customer_id": 12}))
    assert out["复盘摘要"] == "没取到：回看算不出来"
    assert out["最近的记录（你录的）"] == "你录的记录里没有挂在这家名下的"


def test_customer_detail_with_nothing_scanned_does_not_claim_todos_are_done(server) -> None:
    server.routes[("GET", "/api/customers/12")] = (200, CUSTOMER)
    server.routes[("GET", "/api/customers/12/recap")] = (200, {"meetings_scanned": 0})
    server.routes[("GET", "/api/meetings")] = (200, {"items": [], "total": 0})
    out = json.loads(bt.brain_customer(None, {"customer_id": 12}))
    assert out["复盘摘要"] == present.RECAP_NONE_SCANNED


def test_customer_detail_needs_an_id_and_makes_no_request(server) -> None:
    for args in ({}, {"customer_id": "abc"}, {"customer_id": True}, {"customer_id": 0}):
        assert bt.brain_customer(None, args).startswith("参数缺失：customer_id")
    assert server.calls == []


def test_list_meetings_statuses_in_chinese_and_never_the_raw_code(server) -> None:
    server.routes[("GET", "/api/meetings")] = (200, {"items": [MEETING_A, MEETING_B], "total": 2})
    text = bt.brain_meetings(None, {"customer_id": 12})
    out = json.loads(text)
    assert server.calls[0][2]["customer_id"] == "12" and server.calls[0][2]["limit"] == "20"
    a, b = out["记录"]
    assert a["状态"] == "已复盘" and a["类型"] == "现场录音" and a["客户"] == "某某玻璃"
    assert b["状态"] == present.UNKNOWN_STATUS and "weird_new" not in text
    assert b["类型"] == "电话录音" and b["标题"] == "未提供" and b["客户"] == "未关联客户"
    assert "自己录的" in out["说明"]


def test_list_meetings_keyword_is_filtered_here_and_says_so(server) -> None:
    server.routes[("GET", "/api/meetings")] = (200, {"items": [MEETING_A, MEETING_B, MEETING_C],
                                                    "total": 800})
    out = json.loads(bt.brain_meetings(None, {"keyword": "报价", "limit": 5}))
    assert server.calls[0][2]["limit"] == "500"          # 有关键词：一页取满再在本机筛
    assert "q" not in server.calls[0][2] and "keyword" not in server.calls[0][2]
    assert [r["id"] for r in out["记录"]] == [30]
    assert "本机" in out["说明"] and "3 场" in out["说明"] and "797" in out["说明"]


def test_list_meetings_rejects_a_bad_customer_id_without_a_request(server) -> None:
    assert bt.brain_meetings(None, {"customer_id": "某某"}).startswith("参数不对")
    assert server.calls == []


def test_meeting_detail_has_what_the_page_shows_and_plains_it(server) -> None:
    server.routes[("GET", "/api/meetings/30")] = (200, _detail())
    text = bt.brain_meeting(None, {"meeting_id": 30})
    out = json.loads(text)
    assert out["状态"] == "已复盘" and out["存放"] == "已上传，只有你看得见"
    assert out["录音时长"] == "约 30 分 0 秒"          # 现场实时录音、已经正常结束
    assert out["纪要"]["议题"][0]["议题"] == "交期"
    assert "##" not in text and "<i>" not in text and "嫌贵" in text
    assert out["纪要"]["定下的事"][0] == "待办：「先发样」（录音 01:05）"
    assert out["会后待办"] == [{"卡片编号": 7, "待办": "发样", "完成了": "否",
                            "详情": "原话：「下周发样」；时间要求：下周一"}]
    assert out["关系线索"]["原话摘录"] == ["王总老家也是青岛的"]
    assert out["订单信息核对"]["客户信息"]["项目"] == "青岛某小区"
    assert out["订单信息核对"]["商务条款"]["定金"] == "19000 元"
    assert out["订单信息核对"]["商务条款"]["交货时间"] == "未提供"
    assert out["复盘点评"][0] == {"节": "已确认需求", "内容": "需求明确"}
    assert out["复盘点评"][1]["资料不全"] == present.DEBRIEF_MISSING_UNSPECIFIED
    assert out["过程提醒"] == ["【风险】价格敏感：嫌贵"]
    assert out["成交信号"] == ["问交期：「什么时候能到」（录音 00:12）"]
    assert "截断" not in out


def test_meeting_detail_recording_length_only_for_finished_realtime(server) -> None:
    server.routes[("GET", "/api/meetings/30")] = (200, _detail(mode="imported"))
    assert json.loads(bt.brain_meeting(None, {"meeting_id": 30}))["录音时长"] == "未提供"


def test_meeting_detail_failed_and_stopped(server) -> None:
    server.routes[("GET", "/api/meetings/30")] = (200, dict(MEETING_A, status="failed",
                                                            fail_reason="**转写**失败"))
    out = json.loads(bt.brain_meeting(None, {"meeting_id": 30}))
    assert out["失败原因"] == "转写失败" and out["状态"] == "失败"
    server.routes[("GET", "/api/meetings/30")] = (200, dict(MEETING_A, status="stopped"))
    out = json.loads(bt.brain_meeting(None, {"meeting_id": 30}))
    assert out["提醒"] == present.STOPPED_NOTE and out["录音时长"] == "未提供"


def test_a_long_meeting_detail_is_cut_and_says_so(server) -> None:
    topics = [{"title": f"议题{i}", "detail": "很长的详情" * 120} for i in range(25)]
    server.routes[("GET", "/api/meetings/30")] = (200, _detail(minutes={"topics": topics}))
    text = bt.brain_meeting(None, {"meeting_id": 30})
    out = json.loads(text)
    assert len(text) <= bt.MAX_CHARS
    assert "截断" in out and "4000" in out["截断"]
    assert out["id"] == 30 and out["状态"] == "已复盘" and out["客户"] == "某某玻璃"   # 抬头一格不少
    assert any("没给" in str(x) for x in out["纪要"]["议题"])         # 长清单只给了开头，并说后面还有


def test_fit_drops_whole_blocks_from_the_back_when_cutting_is_not_enough() -> None:
    out = {"id": 1, "状态": "已复盘", **{f"块{i}": "字" * 40 for i in range(200)}}
    fitted = bt._fit(out, keep=2, limit=600)
    assert fitted["id"] == 1 and fitted["状态"] == "已复盘"
    assert len(json.dumps(fitted, ensure_ascii=False)) <= 600
    assert "整块没给" in fitted["截断"] and " 等" in fitted["截断"]   # 块多了只点前几块的名字
    assert "块0" in fitted and "块199" not in fitted            # 前面的块留着，从后面去


def test_meeting_detail_needs_an_id(server) -> None:
    assert bt.brain_meeting(None, {"meeting_id": None}).startswith("参数缺失：meeting_id")
    assert server.calls == []


# ── 登录 / 连不上 ─────────────────────────────────────────────────────────────

def test_401_says_the_login_expired(server) -> None:
    server.routes[("GET", "/api/customers")] = (401, {"detail": "token expired"})
    out = bt.brain_customers(None, {})
    assert out == f"没取到明言大脑的数据：{errors.EXPIRED_MSG}"
    server.routes[("GET", "/api/meetings/30")] = (401, {})
    server.routes[("DELETE", "/api/meetings/30")] = (401, {})
    assert bt.brain_meeting_delete(None, {"meeting_id": 30}) == f"没删成：{errors.EXPIRED_MSG}"


def test_timeout_and_502_do_not_say_login(server) -> None:
    server.routes[("GET", "/api/customers")] = _raise(httpx.ReadTimeout)
    out = bt.brain_customers(None, {})
    assert errors.TIMEOUT_MSG in out and errors.EXPIRED_MSG not in out and "登录" not in out
    server.routes[("GET", "/api/customers")] = (502, {"detail": "账号服务不可达"})
    out = bt.brain_customers(None, {})
    assert out == "没取到明言大脑的数据：账号服务不可达" and "登录" not in out


def test_not_logged_in_sends_nothing_and_says_why(monkeypatch) -> None:
    why = "还没登录公司账号。"
    monkeypatch.setattr(session, "current_session", lambda: ("", "", why))
    monkeypatch.setattr(bt, "_new_client", lambda: BrainClient.from_login(
        transport=httpx.MockTransport(_no_request), settings=settings_from({})))
    for fn, args in ((bt.brain_customers, {}), (bt.brain_customer, {"customer_id": 12}),
                     (bt.brain_meetings, {}), (bt.brain_meeting, {"meeting_id": 30})):
        assert fn(None, args) == f"没取到明言大脑的数据：{why}"
    assert bt.brain_customer_delete(None, {"customer_id": 12}) == f"没删成：{why}"
    assert bt.brain_meeting_delete(None, {"meeting_id": 30}) == f"没删成：{why}"
    # 确认卡上那一句（2026-12-06）：读不到就不点名，句子照样出得来
    assert bt.brief_brain_customer_delete(None, {"customer_id": 12}).said == "删除手机端客户（编号 12，没查到）。"
    assert bt.brief_brain_meeting_delete(None, {"meeting_id": 30}).said == "删除会话记录（编号 30，没查到）。"


def test_a_server_outside_the_allowlist_gets_no_request(monkeypatch) -> None:
    asked = []
    monkeypatch.setattr(session, "current_session", lambda: asked.append(1) or (TOKEN, "张三", ""))
    monkeypatch.setattr(bt, "_new_client", lambda: BrainClient.from_login(
        transport=httpx.MockTransport(_no_request),
        settings=settings_from({"base_url": "http://evil.example/sales"})))
    assert bt.brain_customers(None, {}) == f"没取到明言大脑的数据：{errors.BAD_HOST_MSG}"
    assert asked == []                                        # 连令牌都没去取


def test_the_real_client_factory_respects_the_network_block() -> None:
    """不打桩：conftest 断着网，`from_login()` 一律说「测试不联网」，处理函数不抛。"""
    assert bt.brain_customers(None, {}) == "没取到明言大脑的数据：测试不联网"
    assert bt.brain_meeting_delete(None, {"meeting_id": 30}) == "没删成：测试不联网"
    assert bt.brief_brain_meeting_delete(None, {"meeting_id": 30}).said == "删除会话记录（编号 30，没查到）。"


def test_an_untranslated_library_error_becomes_plain_chinese(server) -> None:
    def boom(req):
        raise RuntimeError("库里漏出来的")
    server.routes[("GET", "/api/customers")] = boom
    out = bt.brain_customers(None, {})
    assert out == f"没取到明言大脑的数据：{errors.FALLBACK_MSG}" and "RuntimeError" not in out


# ── 删除 ─────────────────────────────────────────────────────────────────────

def test_delete_customer_reads_then_deletes(server) -> None:
    server.routes[("GET", "/api/customers/12")] = (200, CUSTOMER)
    server.routes[("DELETE", "/api/customers/12")] = (200, {"ok": True})
    assert bt.brain_customer_delete(None, {"customer_id": 12}) == "已删除客户「某某玻璃」。"
    assert [c[:2] for c in server.calls] == [("GET", "/api/customers/12"),
                                             ("DELETE", "/api/customers/12")]


def test_delete_meeting_reads_then_deletes(server) -> None:
    server.routes[("GET", "/api/meetings/30")] = (200, MEETING_A)
    server.routes[("DELETE", "/api/meetings/30")] = (200, {"ok": True})
    assert bt.brain_meeting_delete(None, {"meeting_id": 30}) == "已删除这场录音：记录 #30「报价跟进」。"
    assert [c[:2] for c in server.calls] == [("GET", "/api/meetings/30"),
                                             ("DELETE", "/api/meetings/30")]


def test_delete_shared_meeting_passes_the_server_reason(server) -> None:
    server.routes[("GET", "/api/meetings/30")] = (200, MEETING_A)
    server.routes[("DELETE", "/api/meetings/30")] = (409, {"detail": "这场已经共享给运营了，先撤回共享再删"})
    assert bt.brain_meeting_delete(None, {"meeting_id": 30}) == "没删成：这场已经共享给运营了，先撤回共享再删"


def test_deleting_someone_elses_customer_says_who_owns_it(server) -> None:
    """同公司看得见、删不了：服务器回 404「客户不存在或已删除」，再读一次读得到就不转那句「不存在」。"""
    server.routes[("GET", "/api/customers/12")] = (200, dict(CUSTOMER, owner_username="lisi"))
    server.routes[("DELETE", "/api/customers/12")] = (404, {"detail": "客户不存在或已删除"})
    out = bt.brain_customer_delete(None, {"customer_id": 12})
    assert out == "没删成：「某某玻璃」在 lisi 名下，只有归属人和管理员能删。"


def test_deleting_a_customer_that_is_really_gone(server) -> None:
    seen = {"n": 0}

    def get(req):
        seen["n"] += 1
        if seen["n"] == 1:
            return httpx.Response(200, json=CUSTOMER)
        return httpx.Response(404, json={"detail": "客户不存在或已删除"})

    server.routes[("GET", "/api/customers/12")] = get
    server.routes[("DELETE", "/api/customers/12")] = (404, {"detail": "客户不存在或已删除"})
    assert bt.brain_customer_delete(None, {"customer_id": 12}) == "没删成：客户不存在或已删除"


def test_a_timeout_on_the_delete_itself_is_unsure_but_before_it_is_not(server) -> None:
    server.routes[("GET", "/api/customers/12")] = (200, CUSTOMER)
    server.routes[("DELETE", "/api/customers/12")] = _raise(httpx.ReadTimeout)
    assert bt.brain_customer_delete(None, {"customer_id": 12}) == f"不确定删掉没有：{errors.TIMEOUT_MSG}"
    server.calls.clear()
    server.routes[("GET", "/api/customers/12")] = _raise(httpx.ReadTimeout)
    assert bt.brain_customer_delete(None, {"customer_id": 12}) == f"没删成：{errors.TIMEOUT_MSG}"
    assert [c[0] for c in server.calls] == ["GET"]           # 读都没读回来就不删
    server.routes[("GET", "/api/meetings/30")] = (200, MEETING_A)
    server.routes[("DELETE", "/api/meetings/30")] = _raise(httpx.ConnectError)
    out = bt.brain_meeting_delete(None, {"meeting_id": 30})
    assert out.startswith("没删成：连不上明言大脑服务器")       # 连都没连上：服务器肯定没收到


def test_delete_without_an_id_sends_nothing(server) -> None:
    assert bt.brain_customer_delete(None, {}) == "没删成：没给客户编号。"
    assert bt.brain_meeting_delete(None, {"meeting_id": "abc"}) == "没删成：没给记录编号。"
    assert server.calls == []


def test_delete_results_carry_no_html(server) -> None:
    server.routes[("GET", "/api/customers/12")] = (200, dict(CUSTOMER, name="<script>x</script>某厂"))
    server.routes[("DELETE", "/api/customers/12")] = (200, {"ok": True})
    out = bt.brain_customer_delete(None, {"customer_id": 12})
    assert "<" not in out and "某厂" in out


# ── 确认卡上「要做的事」那一句（2026-12-06 起是 `brief_*`；原先的 `preview_*` 每行以「动的是：」开头） ─────────

def test_brief_customer_delete_names_who_it_is(server) -> None:
    server.routes[("GET", "/api/customers/12")] = (200, CUSTOMER)
    got = bt.brief_brain_customer_delete(None, {"customer_id": 12})
    assert got.said == "删除手机端客户「某某玻璃」（编号 12，归属人 zhangsan）。"
    assert "删掉之后" not in got.said and not got.lines
    assert [c[0] for c in server.calls] == ["GET"]           # 那一句只读，不删


def test_brief_meeting_delete_says_which_meeting(server) -> None:
    server.routes[("GET", "/api/meetings/30")] = (200, dict(MEETING_A, share_state="shared"))
    got = bt.brief_brain_meeting_delete(None, {"meeting_id": 30})
    assert got.said == "删除会话记录「报价跟进」（编号 30）：客户 某某玻璃，2026-09-30 09:00，已复盘。"
    assert [(r.name, r.value) for r in got.rows] == [
        ("客户", "某某玻璃"), ("时间", "2026-09-30 09:00"), ("状态", "已复盘")]
    assert not hasattr(bt, "AFTER_MEETING_DELETE") and not hasattr(bt, "AFTER_CUSTOMER_DELETE")
    server.routes[("GET", "/api/meetings/30")] = (200, dict(MEETING_A, status="recording"))
    got = bt.brief_brain_meeting_delete(None, {"meeting_id": 30})
    # 还在录的那一场：状态照旧说（数据），「之后再传上来的录音收不进来」那一行后果说明 2026-10-15 删了
    assert "录音中" in got.said and "收不进来" not in got.said
    assert all(c[0] == "GET" for c in server.calls)


@pytest.mark.parametrize("fn,key,path,said", [
    (bt.brief_brain_customer_delete, "customer_id", "/api/customers/12", "删除手机端客户（编号 12，没查到）。"),
    (bt.brief_brain_meeting_delete, "meeting_id", "/api/meetings/12", "删除会话记录（编号 12，没查到）。"),
])
def test_briefs_do_not_name_what_is_not_found_and_never_raise(server, fn, key, path, said) -> None:
    server.routes[("GET", path)] = (404, {"detail": "不存在"})
    assert fn(None, {key: 12}).said == said

    def boom(req):
        raise RuntimeError("坏了")
    server.routes[("GET", path)] = boom
    assert fn(None, {key: 12}).said == said
    server.calls.clear()
    assert fn(None, {}).said.endswith("。") and fn(None, None).said.endswith("。") and server.calls == []


def test_briefs_survive_a_broken_client_factory(monkeypatch) -> None:
    def broken():
        raise ValueError("配置读坏了")
    monkeypatch.setattr(bt, "_new_client", broken)
    assert bt.brief_brain_customer_delete(None, {"customer_id": 1}).said == "删除手机端客户（编号 1，没查到）。"
    assert bt.brain_customers(None, {}) == f"没取到明言大脑的数据：{errors.FALLBACK_MSG}"


# ── 护栏 ─────────────────────────────────────────────────────────────────────

def test_module_touches_no_qt_ui_or_activity() -> None:
    """处理函数在工作线程里跑：不碰任何 Qt；bll 不许 import ui / activity（铁律 9）。"""
    tree = ast.parse((ROOT / "bll/ai/brain_tools.py").read_text(encoding="utf-8"))
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names.append(node.module or "")
    bad = [n for n in names if n.split(".")[0] in ("PySide6", "PySide2", "ui", "activity")]
    assert not bad, bad


def test_on_screen_strings_carry_no_next_step_markers() -> None:
    """写的结果与预览会印在确认卡上（铁律 12）：同 `BLL_MESSAGE_MODULES` 那道扫描，只查「下一步」的记号。"""
    from tests.test_no_hints_ui import scan_source

    rel = "bll/ai/brain_tools.py"
    hits = [h for h in scan_source((ROOT / rel).read_text(encoding="utf-8"), rel)
            if h.rule == "tail-marker"]
    assert not hits, hits
