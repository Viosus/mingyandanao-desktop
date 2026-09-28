# -*- coding: utf-8 -*-
"""明言大脑客户端：请求长什么样、失败怎么说、下载怎么落盘（2026-09-25 P8a）。

全部走 `httpx.MockTransport`，**一次真网都不打**（conftest 的断网开关挡着 `from_login()`，
这里显式给 transport 的客户端不受它挡）。服务器的路径、参数、形状对着真仓库
`D:\\明之言明言大脑（销售用app）\\server\\routers\\` 核过。
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import httpx
import pytest

from bll.auth.service import Identity
from bll.brain import cache, client as client_mod, errors, session
from bll.brain.client import BrainClient
from bll.brain.errors import BrainError
from bll.brain.models import Attachment
from bll.brain.settings import settings_from

BASE = "http://106.15.230.133/sales"
TOKEN = "a" * 48


def _client(handler, **settings) -> BrainClient:
    return BrainClient(BASE, TOKEN, settings_from(settings), username="张三",
                       transport=httpx.MockTransport(handler))


class _Recorder:
    def __init__(self, responder=None):
        self.requests = []
        self._responder = responder

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self._responder is not None:
            return self._responder(request)
        return httpx.Response(200, json={"items": [], "total": 0})


def _body(req: httpx.Request):
    return json.loads(req.content.decode("utf-8")) if req.content else None


# ── 请求长什么样 ─────────────────────────────────────────────────────────────

def test_token_goes_in_the_header_and_url_is_under_sales_api() -> None:
    rec = _Recorder(lambda r: httpx.Response(200, json={"username": "张三", "membership": "pro",
                                                         "profile": {}, "limits": {}}))
    c = _client(rec)
    me = c.me()
    req = rec.requests[0]
    assert req.url.path == "/sales/api/me"
    assert req.headers["X-Token"] == TOKEN
    assert "token" not in str(req.url)                      # 令牌绝不进 URL
    assert req.headers["User-Agent"].startswith("MingYanBrainDesktop/")
    assert me.username == "张三" and not me.is_admin


def test_client_does_not_trust_env_or_follow_redirects() -> None:
    c = _client(_Recorder())
    assert c._http.follow_redirects is False                 # noqa: SLF001
    assert c._http._trust_env is False                       # noqa: SLF001


def test_a_redirect_is_a_bad_response_and_is_not_followed() -> None:
    rec = _Recorder(lambda r: httpx.Response(302, headers={"location": "http://evil.example/x"}))
    with pytest.raises(BrainError) as ei:
        _client(rec).list_customers()
    assert ei.value.kind == "bad_response" and not ei.value.needs_login
    assert len(rec.requests) == 1                            # 没跟过去


def test_list_customers_query_params() -> None:
    rec = _Recorder()
    c = _client(rec, customers={"page_size": 30})
    c.list_customers(q="  冠鲁 ", offset=60)
    params = dict(rec.requests[0].url.params)
    assert params == {"limit": "30", "offset": "60", "q": "冠鲁"}
    c.list_customers()
    assert "q" not in dict(rec.requests[1].url.params)       # 空关键词不发 q


def test_list_meetings_params_and_page_shape() -> None:
    rec = _Recorder(lambda r: httpx.Response(200, json={
        "items": [{"id": 5, "status": "analyzed", "customer_id": 9, "customer_name": "冠鲁",
                   "has_audio": True, "tags": ["报价", ""], "conversation_kind": "social"}],
        "total": 12}))
    page = _client(rec).list_meetings(customer_id=9, limit=20)
    assert dict(rec.requests[0].url.params) == {"limit": "20", "offset": "0", "customer_id": "9"}
    assert page.total == 12 and page.items[0].id == 5
    m = page.items[0]
    assert m.tags == ["报价"] and m.has_audio and m.conversation_kind.kind == "social"


def _strict_meetings_server(r: httpx.Request) -> httpx.Response:
    """照服务器 `routers/meetings.py::list_meetings` 校验 limit / offset：超了回 400 原话。"""
    lim, off = int(r.url.params.get("limit", "50")), int(r.url.params.get("offset", "0"))
    if lim < 1 or lim > 500:
        return httpx.Response(400, json={"detail": "limit 须为 1 到 500 之间的整数"})
    if off < 0:
        return httpx.Response(400, json={"detail": "offset 不能为负数"})
    return httpx.Response(200, json={"items": [], "total": 812})


def test_list_meetings_never_asks_for_more_than_the_server_allows() -> None:
    """复核 C1/C20：攒过 500 场后页面要 len(items)+page_size 条，服务器回 400「limit 须为 1 到 500…」，
    刷新、轮询、写后重取从此一直失败，英文参数名还上了界面。客户端这一层把 limit 夹到 [1, 500]。"""
    rec = _Recorder(_strict_meetings_server)
    c = _client(rec)
    for want, sent in ((900, "500"), (501, "500"), (500, "500"), (-3, "1"), (None, "50")):
        page = c.list_meetings(limit=want)
        assert rec.requests[-1].url.params["limit"] == sent, want
        assert page.total == 812
    c.list_meetings(limit=20, offset=-5)
    assert rec.requests[-1].url.params["offset"] == "0"
    # 页面算分段要用这个数：从 client 取，唯一真值在 settings（上限表也用它）
    from bll.brain import settings as settings_mod

    assert client_mod.MEETINGS_LIMIT_MAX == 500
    assert client_mod.MEETINGS_LIMIT_MAX is settings_mod.MEETINGS_LIMIT_MAX
    assert settings_mod._UPPER[("meetings", "page_size")] == client_mod.MEETINGS_LIMIT_MAX  # noqa: SLF001


def test_list_endpoints_reject_a_wrong_shape() -> None:
    rec = _Recorder(lambda r: httpx.Response(200, json={"customers": []}))
    with pytest.raises(BrainError) as ei:
        _client(rec).list_customers()
    assert ei.value.kind == "bad_response"


def test_create_customer_strips_contact_ids() -> None:
    rec = _Recorder(lambda r: httpx.Response(200, json={"id": 3, "name": "冠鲁", "contacts": []}))
    payload = {"name": "冠鲁", "contacts": [{"id": 7, "name": "王总", "is_primary": True}]}
    out = _client(rec).create_customer(payload)
    body = _body(rec.requests[0])
    assert rec.requests[0].method == "POST" and rec.requests[0].url.path == "/sales/api/customers"
    assert body["contacts"] == [{"name": "王总", "is_primary": True}]
    assert payload["contacts"][0]["id"] == 7                 # 调用方那份没被改
    assert out.id == 3


def test_update_customer_sends_the_patch_and_refuses_an_empty_one() -> None:
    rec = _Recorder(lambda r: httpx.Response(200, json={"id": 3, "name": "冠鲁"}))
    c = _client(rec)
    c.update_customer(3, {"short_name": "冠鲁"})
    assert rec.requests[0].method == "PATCH" and rec.requests[0].url.path == "/sales/api/customers/3"
    assert _body(rec.requests[0]) == {"short_name": "冠鲁"}
    with pytest.raises(BrainError) as ei:
        c.update_customer(3, {})
    assert ei.value.kind == "invalid" and len(rec.requests) == 1


def test_delete_customer_and_recap_params() -> None:
    rec = _Recorder(lambda r: httpx.Response(200, json={"ok": True} if r.method == "DELETE" else {
        "meetings_scanned": 2, "concerns": [{"meeting_id": 1, "kind": "concern", "text": "怕自爆",
                                             "is_verbatim": True, "start_ms": 5000}],
        "promises": [], "open_questions": [], "cues": [],
        "todos_open": [{"id": 4, "kind": "todo", "title": "回电", "resolved": False,
                        "meeting_started_at": "2026-09-01 10:00:00"}], "recent_topics": []}))
    c = _client(rec, customers={"recap_meetings": 3})
    c.delete_customer(3)
    assert rec.requests[0].method == "DELETE"
    recap = c.customer_recap(3)
    assert dict(rec.requests[1].url.params) == {"meetings": "3"}
    assert recap.meetings_scanned == 2 and recap.concerns[0].start_ms == 5000
    assert recap.todos_open[0].title == "回电"
    c2 = _client(rec)                                        # 配置 null：不传，让服务器定
    c2.customer_recap(3)
    assert "meetings" not in dict(rec.requests[2].url.params)


def test_lookup_by_phone_normalizes_and_short_numbers_make_no_request() -> None:
    rec = _Recorder(lambda r: httpx.Response(200, json={"items": [
        {"customer_id": 1, "customer_name": "冠鲁", "contact_id": 2, "contact_name": "王总",
         "phone": "138 0013 8000"}]}))
    c = _client(rec)
    with pytest.raises(BrainError) as ei:
        c.lookup_by_phone("12-34")
    assert ei.value.kind == "invalid" and "6 位" in ei.value.message
    assert rec.requests == []
    hits = c.lookup_by_phone("+86 138-0013-8000")
    assert dict(rec.requests[0].url.params) == {"phone": "13800138000", "limit": "20"}
    assert hits[0].contact_name == "王总"


def test_patch_meeting_sends_only_given_keys_and_keeps_null() -> None:
    rec = _Recorder(lambda r: httpx.Response(200, json={"id": 8, "status": "analyzed"}))
    c = _client(rec)
    c.patch_meeting(8, customer_id=None)
    assert _body(rec.requests[0]) == {"customer_id": None}
    c.patch_meeting(8, visit_purpose="报价跟进", conversation_kind=None, tags=("a", "b"))
    assert _body(rec.requests[1]) == {"visit_purpose": "报价跟进", "conversation_kind": None,
                                      "tags": ["a", "b"]}
    with pytest.raises(BrainError):
        c.patch_meeting(8)
    assert len(rec.requests) == 2


def test_share_delete_finish_set_card_minutes_transcript_attachments() -> None:
    def respond(r: httpx.Request) -> httpx.Response:
        p = r.url.path
        if p.endswith("/share"):
            return httpx.Response(200, json={"id": 8, "share_state": "shared"})
        if p.endswith("/finish"):
            return httpx.Response(200, json={"id": 8, "status": "transcribing"})
        if "/cards/" in p:
            return httpx.Response(200, json={"id": 4, "kind": "todo", "resolved": True})
        if p.endswith("/minutes.md"):
            return httpx.Response(200, text="# 记录 #8\n## 纪要\n- [ ] 回电",
                                  headers={"content-type": "text/markdown; charset=utf-8"})
        if p.endswith("/transcript"):
            return httpx.Response(200, json={"segments": [{"seq": 1, "start_ms": 0, "text": "你好",
                                                           "speaker": "0"}], "total": 1})
        if p.endswith("/attachments"):
            return httpx.Response(200, json={"items": [{"id": 3, "filename": "料单.xlsx",
                                                        "extract_status": "done",
                                                        "text_chars": 120}], "total": 1})
        return httpx.Response(200, json={"ok": True})

    rec = _Recorder(respond)
    c = _client(rec)
    assert c.set_share(8, True).share_state == "shared"
    assert _body(rec.requests[-1]) == {"shared": True}
    c.delete_meeting(8)
    assert rec.requests[-1].method == "DELETE" and rec.requests[-1].url.path == "/sales/api/meetings/8"
    assert c.finish_meeting(8) == "transcribing"
    assert _body(rec.requests[-1]) == {}
    assert c.set_card(8, 4, resolved=True).resolved is True
    assert rec.requests[-1].method == "PATCH" and _body(rec.requests[-1]) == {"resolved": True}
    with pytest.raises(BrainError):
        c.set_card(8, 4)
    assert "## 纪要" in c.minutes_text(8)
    segs = c.get_transcript(8)
    assert segs[0].text == "你好" and segs[0].speaker == "0"
    atts = c.list_attachments("meeting", 8)
    assert dict(rec.requests[-1].url.params) == {"owner_kind": "meeting", "owner_id": "8",
                                                 "limit": "200"}
    assert atts[0].filename == "料单.xlsx" and atts[0].text_chars == 120


def test_minutes_that_come_back_as_html_are_not_trusted() -> None:
    rec = _Recorder(lambda r: httpx.Response(200, text="<html>登录</html>",
                                             headers={"content-type": "text/html"}))
    with pytest.raises(BrainError) as ei:
        _client(rec).minutes_text(8)
    assert ei.value.kind == "bad_response"


# ── 失败怎么说：一行一种情形 ───────────────────────────────────────────────────

_ENGLISH_422 = [{"type": "missing", "loc": ["body", "name"], "msg": "Field required"}]

_TABLE = [
    # (状态码, 回的 JSON, kind, 界面上那句（完全相等）, needs_login)
    (401, {"detail": "登录已过期，请重新登录"}, "expired", errors.EXPIRED_MSG, True),
    (401, None, "expired", errors.EXPIRED_MSG, True),
    (403, {"detail": "只有这场的销售本人能改共享状态"}, "forbidden", "只有这场的销售本人能改共享状态", False),
    (403, {"detail": "Forbidden"}, "forbidden", errors.FORBIDDEN_MSG, False),
    (404, {"detail": "记录不存在"}, "not_found", "记录不存在", False),
    (404, {"detail": "Not Found"}, "not_found", errors.NOT_FOUND_MSG, False),
    (409, {"detail": "这场已经共享给运营了，先撤回共享再删"}, "conflict",
     "这场已经共享给运营了，先撤回共享再删", False),
    (409, {}, "conflict", errors.CONFLICT_MSG, False),
    (400, {"detail": "客户名称不能为空"}, "invalid", "客户名称不能为空", False),
    (400, {"detail": "bad request"}, "invalid", errors.INVALID_MSG, False),
    (400, {"detail": ["不是字符串"]}, "invalid", errors.INVALID_MSG, False),
    (422, {"detail": _ENGLISH_422}, "invalid", errors.INVALID_MSG, False),
    (422, {"detail": "中文也不透传"}, "invalid", errors.INVALID_MSG, False),
    (413, {"detail": "Request Entity Too Large"}, "invalid", errors.TOO_LARGE_MSG, False),
    (502, {"detail": "账号服务不可达，请稍后再试"}, "server", "账号服务不可达，请稍后再试", False),
    (502, None, "server", errors.server_msg(502), False),
    # 5xx 的中文原话一律透传（2026-09-27 S7：上传时服务器那句 500「录音存盘失败…」原先被吞掉）
    (500, {"detail": "内部错误"}, "server", "内部错误", False),
    (500, {"detail": "Internal Server Error"}, "server", errors.server_msg(500), False),
    (500, {"detail": "录音存盘失败，请联系管理员检查服务器磁盘空间与目录权限"}, "server",
     "录音存盘失败，请联系管理员检查服务器磁盘空间与目录权限", False),
    (503, None, "server", errors.server_msg(503), False),
    (429, None, "server", errors.refused_msg(429), False),
    (302, None, "bad_response", errors.BAD_RESPONSE_MSG, False),
]


@pytest.mark.parametrize(("status", "payload", "kind", "message", "login"), _TABLE)
def test_error_mapping_table(status, payload, kind, message, login) -> None:
    def respond(_r):
        if payload is None:
            return httpx.Response(status, text="")
        return httpx.Response(status, json=payload)

    with pytest.raises(BrainError) as ei:
        _client(respond).get_customer(1)
    err = ei.value
    assert (err.kind, err.message, err.needs_login) == (kind, message, login)
    assert err.status == status
    assert "Field required" not in err.message and "Forbidden" not in err.message


def test_200_that_is_not_json_or_not_an_object_is_a_bad_response() -> None:
    for resp in (httpx.Response(200, text="<html>portal</html>"), httpx.Response(200, json=[1, 2])):
        with pytest.raises(BrainError) as ei:
            _client(lambda _r, resp=resp: resp).get_customer(1)
        assert ei.value.kind == "bad_response"


def test_timeout_and_offline_do_not_ask_for_login() -> None:
    def timeout(r):
        raise httpx.ReadTimeout("read timed out", request=r)

    def refused(r):
        raise httpx.ConnectError("connection refused", request=r)

    with pytest.raises(BrainError) as ei:
        _client(timeout).me()
    assert ei.value.kind == "timeout" and not ei.value.needs_login
    assert ei.value.message == errors.TIMEOUT_MSG
    with pytest.raises(BrainError) as ei:
        _client(refused).me()
    assert ei.value.kind == "offline" and not ei.value.needs_login
    assert "106.15.230.133" in ei.value.message and "refused" not in ei.value.message


def test_chinese_detail_rule() -> None:
    assert errors.chinese_detail("  记录不存在 ") == "记录不存在"
    assert errors.chinese_detail("Not Found") == ""
    assert errors.chinese_detail("") == ""
    assert errors.chinese_detail(["记录不存在"]) == ""
    assert errors.chinese_detail(None) == ""


# ── from_login：三样不过一次请求都不发 ────────────────────────────────────────

class _SpyClient:
    made = 0

    def __init__(self, *a, **k):
        type(self).made += 1


def test_blocked_network_makes_no_request(monkeypatch) -> None:
    _SpyClient.made = 0
    monkeypatch.setattr(client_mod.httpx, "Client", _SpyClient)
    assert client_mod.network_blocked() == "测试不联网"           # conftest 打开的
    with pytest.raises(BrainError) as ei:
        BrainClient.from_login()
    assert ei.value.kind == "blocked" and ei.value.message == "测试不联网"
    assert _SpyClient.made == 0


def test_block_switch_round_trip() -> None:
    client_mod.unblock_network()
    try:
        assert client_mod.network_blocked() == ""
        client_mod.block_network("")
        assert client_mod.network_blocked()                   # 空原因也给一句
    finally:
        client_mod.block_network("测试不联网")


def _no_request_handler(r):
    raise AssertionError(f"不该发请求：{r.url}")


@pytest.mark.parametrize(("base", "kind"), [
    ("", "not_configured"),
    ("TODO(plant)", "not_configured"),
    ("http://evil.example/sales", "bad_host"),
    ("http://106.15.230.133.evil.example/sales", "bad_host"),
])
def test_from_login_refuses_before_any_request(monkeypatch, base, kind) -> None:
    called = []
    monkeypatch.setattr(session, "current_session", lambda: called.append(1) or (TOKEN, "张三", ""))
    with pytest.raises(BrainError) as ei:
        BrainClient.from_login(transport=httpx.MockTransport(_no_request_handler),
                               settings=settings_from({"base_url": base}))
    assert ei.value.kind == kind and not ei.value.needs_login
    assert called == []                                       # 连令牌都没去取


def test_from_login_without_session_says_why(monkeypatch) -> None:
    monkeypatch.setattr(session, "current_session", lambda: ("", "", "离线太久了，请重新登录。"))
    with pytest.raises(BrainError) as ei:
        BrainClient.from_login(transport=httpx.MockTransport(_no_request_handler),
                               settings=settings_from({}))
    assert ei.value.kind == "no_session" and ei.value.needs_login
    assert ei.value.message == "离线太久了，请重新登录。"


def test_from_login_with_session_uses_the_token(monkeypatch) -> None:
    monkeypatch.setattr(session, "current_session", lambda: (TOKEN, "张三", ""))
    rec = _Recorder()
    c = BrainClient.from_login(transport=httpx.MockTransport(rec), settings=settings_from({}))
    c.list_customers()
    assert rec.requests[0].headers["X-Token"] == TOKEN and c.username == "张三"
    assert str(rec.requests[0].url).startswith("http://106.15.230.133/sales/api/customers")


# ── session：以本机身份为准 ──────────────────────────────────────────────────

def _fake_auth(monkeypatch, identity, cred):
    from bll.auth import service

    monkeypatch.setattr(service, "current_identity", lambda cfg=None: identity)
    monkeypatch.setattr(service, "read_credential", lambda cfg=None: dict(cred))


def test_session_local_identity_invalid_even_with_a_token(monkeypatch) -> None:
    why = "离线太久了，需要回连一次公司账号服务。请到设置页「账号与权限」重新登录。"
    _fake_auth(monkeypatch, Identity(username="", membership="basic", via="cache", why_not=why),
               {"session_token": TOKEN, "username": "张三"})
    assert session.current_session() == ("", "", why)


def test_session_standalone(monkeypatch) -> None:
    _fake_auth(monkeypatch, Identity(username="本机", membership="admin", via="standalone"),
               {"session_token": TOKEN, "username": "张三"})
    token, user, why = session.current_session()
    assert token == "" and why == errors.STANDALONE_MSG


def test_session_logged_in(monkeypatch) -> None:
    _fake_auth(monkeypatch, Identity(username="张三", membership="pro", via="cloud"),
               {"session_token": TOKEN, "username": "别的名字"})
    assert session.current_session() == (TOKEN, "张三", "")
    fp = session.fingerprint()
    assert fp == session.fingerprint_of(TOKEN, "张三") and len(fp) == 12


def test_session_logged_in_but_credential_has_no_session_token(monkeypatch) -> None:
    _fake_auth(monkeypatch, Identity(username="", membership="pro", via="cloud"),
               {"username": "李四"})
    token, user, why = session.current_session()
    assert token == "" and user == "李四" and why == errors.NO_SESSION_TOKEN_MSG


def test_session_when_reading_identity_blows_up(monkeypatch) -> None:
    from bll.auth import service

    def boom(cfg=None):
        raise RuntimeError("坏了")

    monkeypatch.setattr(service, "current_identity", boom)
    assert session.current_session() == ("", "", session.READ_FAILED_MSG)


def test_fingerprint_changes_with_the_account() -> None:
    assert session.fingerprint_of(TOKEN, "张三") != session.fingerprint_of(TOKEN, "李四")
    assert session.fingerprint_of(TOKEN, "张三") != session.fingerprint_of("b" * 48, "张三")


# ── 下载 ──────────────────────────────────────────────────────────────────

def _audio_responder(body=b"RIFF" + b"x" * 100, ctype="audio/mp4", status=200):
    def respond(r):
        if status != 200:
            return httpx.Response(status, json={"detail": "录音还在进行，结束后才能回放"})
        return httpx.Response(200, content=body, headers={"content-type": ctype})
    return respond


def test_download_audio_writes_part_then_renames_with_ext_from_content_type() -> None:
    rec = _Recorder(_audio_responder())
    said = []
    path = _client(rec).download_audio(8, audio_sha256="ABCDEF0123456789ff", progress=said.append)
    assert path.name == "8_abcdef012345.m4a" and path.read_bytes().startswith(b"RIFF")
    assert path.parent == cache.audio_dir("张三")
    assert not list(path.parent.glob("*.part"))
    req = rec.requests[0]
    assert req.url.path == "/sales/api/meetings/8/audio" and "token" not in str(req.url)
    assert req.headers["X-Token"] == TOKEN
    assert said and said[-1].startswith("正在下载录音")


def test_download_audio_cache_hit_needs_a_sha() -> None:
    rec = _Recorder(_audio_responder())
    c = _client(rec)
    first = c.download_audio(8, audio_sha256="abc123abc123")
    again = c.download_audio(8, audio_sha256="abc123abc123")
    assert again == first and len(rec.requests) == 1         # 命中缓存，没再下
    c.download_audio(8)
    c.download_audio(8)
    assert len(rec.requests) == 3                             # 不知道 sha：一律重下


def test_download_audio_unknown_format_leaves_nothing() -> None:
    rec = _Recorder(_audio_responder(ctype="application/octet-stream"))
    with pytest.raises(BrainError) as ei:
        _client(rec).download_audio(8)
    assert ei.value.kind == "bad_response" and ei.value.message == client_mod.AUDIO_FORMAT_UNKNOWN
    d = cache.audio_dir("张三")
    assert not d.exists() or not list(d.iterdir())


def test_download_audio_409_is_passed_through() -> None:
    with pytest.raises(BrainError) as ei:
        _client(_audio_responder(status=409)).download_audio(8)
    assert ei.value.kind == "conflict" and ei.value.message == "录音还在进行，结束后才能回放"


def test_download_audio_can_be_cancelled_and_leaves_no_part() -> None:
    chunks = [b"a" * 1000, b"b" * 1000, b"c" * 1000]
    calls = []

    def respond(_r):
        return httpx.Response(200, content=iter(chunks), headers={"content-type": "audio/wav"})

    def cancel():
        calls.append(1)
        return len(calls) > 2

    with pytest.raises(BrainError) as ei:
        _client(respond).download_audio(8, cancel=cancel)
    assert ei.value.kind == "cancelled"
    d = cache.audio_dir("张三")
    assert not list(d.glob("*")) if d.exists() else True


def test_download_prunes_the_oldest_but_keeps_the_new_one() -> None:
    d = cache.audio_dir("张三")
    d.mkdir(parents=True, exist_ok=True)
    old = []
    for i in range(3):
        p = d / f"{100 + i}_nosha.wav"
        p.write_bytes(b"z" * 600 * 1024)
        t = time.time() - 3600 * (10 - i)
        os.utime(p, (t, t))
        old.append(p)
    path = _client(_audio_responder(body=b"n" * 200 * 1024, ctype="audio/wav"),
                   meetings={"audio_cache_max_mb": 1}).download_audio(9)
    assert path.is_file()
    left = sorted(p.name for p in d.iterdir())
    assert old[0].name not in left and old[1].name not in left   # 最旧的先删
    assert path.name in left
    assert sum(p.stat().st_size for p in d.iterdir()) <= 1024 * 1024


def test_download_attachment_keeps_the_filename_and_hits_cache() -> None:
    rec = _Recorder(lambda r: httpx.Response(200, content=b"PK\x03\x04data",
                                             headers={"content-type": "application/vnd.ms-excel"}))
    c = _client(rec)
    p = c.download_attachment(3, filename="料单:9月.xlsx")
    assert p.name == "3_料单_9月.xlsx" and p.parent == cache.attachment_dir("张三")
    assert rec.requests[0].url.path == "/sales/api/attachments/3/file"
    assert c.download_attachment(3, filename="料单:9月.xlsx") == p and len(rec.requests) == 1


def test_cache_helpers() -> None:
    assert cache.ext_for_content_type("audio/mpeg") == "mp3"
    assert cache.ext_for_content_type("audio/wav; charset=binary") == "wav"
    assert cache.ext_for_content_type("audio/x-ms-wma") == "wma"
    assert cache.ext_for_content_type("text/html") == ""
    assert cache.safe_name("../..") == "_"
    assert cache.safe_name("a/b:c") == "a_b_c"
    assert cache.safe_name("CON") == "_CON"
    assert cache.user_dir("") != cache.user_dir("张三")
    assert Path(cache._root()) in cache.audio_dir("张三").parents     # 测试里落临时目录


# ── 2026-09-25 复核后的修复：补充资料下载（R1#4 / R3#1 / R1#7 / R1#6） ────────────

def _att_responder(body=b"hello", ctype="text/plain; charset=utf-8", status=200):
    calls = []

    def respond(r):
        calls.append(r)
        if status != 200:
            return httpx.Response(status, json={"detail": "附件文件已不存在，请重新上传"})
        return httpx.Response(200, content=body, headers={"content-type": ctype})
    respond.calls = calls
    return respond


def test_a_script_named_attachment_lands_as_txt_not_vbs() -> None:
    """复核实测：「报价说明.vbs」原样落盘再交给 os.startfile，Windows 当脚本直接跑起来。"""
    rec = _att_responder(body=b'CreateObject("WScript.Shell").Run "calc"')
    p = _client(rec).download_attachment(71, filename="报价说明.vbs", kind="text",
                                         mime="text/plain; charset=utf-8")
    assert p.name == "71_报价说明.txt" and p.suffix == ".txt"
    for bad in ("x.exe", "x.lnk", "x.bat", "x.cmd", "x.ps1", "x.js", "x.hta", "x.html",
                "x.docm", "x.xlsm", "x.pptm", "x.scr", "x.url"):
        assert cache.attachment_ext(bad) == "", bad


@pytest.mark.skipif(not sys.platform.startswith("win"), reason="「来自网络」标记是 NTFS 的备用数据流")
def test_downloaded_attachments_carry_the_mark_of_the_web() -> None:
    """白名单收着能带宏的老 Office 格式（doc / xls / ppt）：下下来要带「来自网络」标记，
    Office 才会开在受保护的视图里、不跑宏。缓存命中的老文件也要补上。"""
    rec = _att_responder(body=b"\xd0\xcf\x11\xe0 fake xls", ctype="application/vnd.ms-excel")
    c = _client(rec)
    p = c.download_attachment(72, filename="客户发来的料单.xls", kind="excel")
    with open(str(p) + ":Zone.Identifier", encoding="ascii") as fh:
        assert "ZoneId=3" in fh.read()
    os.remove(str(p) + ":Zone.Identifier")            # 老缓存：没有标记
    assert c.download_attachment(72, filename="客户发来的料单.xls", kind="excel") == p
    assert len(rec.calls) == 1, "缓存命中不该再下一次"
    with open(str(p) + ":Zone.Identifier", encoding="ascii") as fh:
        assert "ZoneId=3" in fh.read()


@pytest.mark.parametrize(("filename", "kind", "mime", "ctype", "ext"), [
    ("料单.xlsx", "excel", None, "", "xlsx"),
    ("料单.XLSX", None, None, "", "xlsx"),                                  # 大小写不碍事
    ("料单", "excel", "application/vnd.ms-excel", "", "xls"),               # 没后缀：看 mime
    ("图纸.dwg", "image", "image/png", "", "png"),                          # 后缀不在名单：看 mime
    ("说明", "pdf", None, "", "pdf"),                                       # 看 kind（一对一的才收）
    ("照片", "image", None, "image/jpeg", "jpg"),                           # 看回应的 Content-Type
    ("备注.rtf", "text", None, "", "txt"),                                  # kind 是 text：落 txt
    ("报价.pdf:evil.exe", None, "application/pdf", "", "pdf"),              # 冒号换掉，后缀是 exe，看 mime
])
def test_attachment_ext_whitelist_order(filename, kind, mime, ctype, ext) -> None:
    assert cache.attachment_ext(filename, kind, mime, ctype) == ext
    assert ext in cache.SAFE_FILE_EXTS


def test_every_mime_and_kind_mapping_stays_inside_the_whitelist() -> None:
    assert set(cache._FILE_TYPES.values()) <= cache.SAFE_FILE_EXTS          # noqa: SLF001
    assert set(cache._KIND_EXTS.values()) <= cache.SAFE_FILE_EXTS           # noqa: SLF001
    for risky in ("exe", "bat", "cmd", "vbs", "js", "ps1", "lnk", "url", "hta", "html", "htm",
                  "svg", "docm", "xlsm", "pptm", "scr", "msi", "jar", "reg", "chm"):
        assert risky not in cache.SAFE_FILE_EXTS, risky


def test_an_attachment_with_no_safe_extension_is_refused_and_leaves_nothing() -> None:
    rec = _att_responder(body=b"MZ\x90\x00", ctype="application/octet-stream")
    with pytest.raises(BrainError) as ei:
        _client(rec).download_attachment(9, filename="安装包.exe", kind="odd")
    assert ei.value.kind == "unsupported" and "为安全没下载" in ei.value.message
    d = cache.attachment_dir("张三")
    assert not d.exists() or not list(d.iterdir())


def test_a_web_page_never_goes_into_the_cache() -> None:
    """门户页 / 登录页顶着资料的名字进缓存，下次点就直接「命中」那张网页。"""
    rec = _att_responder(body=b"<html>login</html>", ctype="text/html; charset=utf-8")
    c = _client(rec)
    with pytest.raises(BrainError) as ei:
        c.download_attachment(3, filename="料单.pdf", kind="pdf")
    assert ei.value.kind == "bad_response" and "网页" in ei.value.message
    d = cache.attachment_dir("张三")
    assert not d.exists() or not list(d.iterdir())


def test_cache_hit_checks_size_and_sha_and_refetches_when_they_differ() -> None:
    import hashlib

    good = b"%PDF-1.4 real"
    sha = hashlib.sha256(good).hexdigest()
    rec = _att_responder(body=good, ctype="application/pdf")
    c = _client(rec)
    att = {"id": 4, "filename": "合同.pdf", "kind": "pdf", "mime": "application/pdf",
           "size_bytes": len(good), "sha256": sha}
    p = c.download_attachment(4, attachment=att)
    assert p.read_bytes() == good and len(rec.calls) == 1
    assert c.download_attachment(4, attachment=att) == p and len(rec.calls) == 1   # 核对过才算命中
    p.write_bytes(b"<html>portal</html>")                                          # 缓存被污染
    assert c.download_attachment(4, attachment=att).read_bytes() == good
    assert len(rec.calls) == 2                                                    # 对不上：删掉重下
    p.write_bytes(b"%PDF-1.4 fake")                                               # 大小一样、内容不同
    assert c.download_attachment(4, attachment=att).read_bytes() == good and len(rec.calls) == 3


def test_a_download_that_fails_the_checksum_twice_is_not_kept() -> None:
    rec = _att_responder(body=b"%PDF-tampered", ctype="application/pdf")
    att = Attachment.from_api({"id": 5, "filename": "合同.pdf", "kind": "pdf",
                               "mime": "application/pdf", "size_bytes": 13, "sha256": "0" * 64})
    assert att.sha256 == "0" * 64
    with pytest.raises(BrainError) as ei:
        _client(rec).download_attachment(5, attachment=att)
    assert ei.value.kind == "bad_response" and "校验没过" in ei.value.message
    assert len(rec.calls) == 2                                                    # 重下过一次
    d = cache.attachment_dir("张三")
    assert not list(d.glob("*")) if d.exists() else True


def test_a_long_filename_is_cut_in_the_stem_and_keeps_its_suffix() -> None:
    """R1#7：原先整名截到 100 字，长文件名把 .xlsx 一起截掉，系统就不知道拿什么打开。"""
    long_name = "山东冠鲁幕墙玻璃" * 30 + ".xlsx"
    p = _client(_att_responder(body=b"PK\x03\x04", ctype="application/octet-stream")) \
        .download_attachment(6, filename=long_name, kind="excel")
    assert p.suffix == ".xlsx" and len(p.stem) <= len("6_") + cache.NAME_STEM_LIMIT
    assert cache.attachment_file_name(6, "..", "pdf") == "6_附件6.pdf"


def test_disk_failures_say_disk_not_server(monkeypatch) -> None:
    """R1#6：建目录 / 开临时文件失败是本机的事，别说成服务器出错。"""
    def boom(*_a, **_k):
        raise PermissionError("拒绝访问")

    monkeypatch.setattr(Path, "mkdir", boom)
    with pytest.raises(BrainError) as ei:
        _client(_att_responder(ctype="application/pdf")).download_attachment(7, filename="a.pdf")
    assert ei.value.kind == "disk" and ei.value.message == errors.DISK_MSG


def test_a_file_held_open_by_a_player_gets_a_fresh_name_or_a_plain_reason(monkeypatch) -> None:
    """R1#6：改名那一步失败而正式文件在，多半是播放器还开着它——另起名字放，放不下才说「关掉再点」。"""
    real_replace = os.replace
    held = set()

    def replace(src, dst):
        if str(dst) in held:
            raise PermissionError("另一个程序正在使用此文件")
        return real_replace(src, dst)

    monkeypatch.setattr(client_mod.os, "replace", replace)
    c = _client(_audio_responder(ctype="audio/wav"))
    first = c.download_audio(8)                                      # 不知道 sha：每次都重下同一个名字
    held.add(str(first))
    second = c.download_audio(8)
    assert second != first and second.name == "8_nosha-2.wav" and second.is_file()
    for n in range(2, 12):
        held.add(str(first.with_name(f"8_nosha-{n}.wav")))
    with pytest.raises(BrainError) as ei:
        c.download_audio(8)
    assert ei.value.kind == "busy" and ei.value.message == "这份录音正被别的程序打开着，关掉再点。"
    assert not list(first.parent.glob("*.part"))


def test_two_downloads_of_the_same_attachment_do_not_share_a_part_file() -> None:
    """复核 C5：同一份资料连点两下「打开」，原先两次下载写同一个 `<正式名>.part`——
    一方还开着它时另一方改名撞上共享冲突，报「存不进本机缓存目录，请检查数据盘空间与权限」（假话）。
    这里让第二次下载在第一次写到一半时整个跑完（两个客户端 = 两个 BrainTask），两次都得成、内容都对。"""
    import hashlib

    good = b"%PDF-1.4 " + b"x" * 5000
    att = {"id": 9, "filename": "合同.pdf", "kind": "pdf", "mime": "application/pdf",
           "size_bytes": len(good), "sha256": hashlib.sha256(good).hexdigest()}
    second = []
    parts_seen = []
    calls = []

    def body_with_a_second_click():
        yield good[:2000]
        parts_seen.extend(p.name for p in cache.attachment_dir("张三").glob("*.part"))
        try:
            second.append(_client(respond).download_attachment(9, attachment=att))
        except BrainError as exc:                      # 修之前：这一下报 disk「存不进本机缓存目录」
            second.append(exc)
        yield good[2000:]

    def respond(_r):
        calls.append(1)
        content = body_with_a_second_click() if len(calls) == 1 else good
        return httpx.Response(200, content=content, headers={"content-type": "application/pdf"})

    first = _client(respond).download_attachment(9, attachment=att)
    assert len(second) == 1 and not isinstance(second[0], BrainError), second
    assert first.read_bytes() == good and second[0].read_bytes() == good
    assert len(calls) == 2
    assert len(parts_seen) == 1 and parts_seen[0].endswith(cache.PART_SUFFIX)
    assert parts_seen[0] != first.name + cache.PART_SUFFIX           # 不是那个人人共用的名字
    assert not list(first.parent.glob("*.part"))                   # 两次都收拾干净了
    a, b = cache.part_path(first), cache.part_path(first)
    assert a != b and a.name.endswith(cache.PART_SUFFIX) and a.name.startswith(first.name + ".")


def test_prune_and_find_cached_still_recognize_the_new_part_names() -> None:
    """C5 换了临时文件名，`prune` 不删一小时内还在写的、`find_cached` 不把它当成正式文件，都还认得。"""
    d = cache.audio_dir("张三")
    d.mkdir(parents=True, exist_ok=True)
    part = cache.part_path(d / "8_abc123abc123.wav")
    part.write_bytes(b"w" * 2 * 1024 * 1024)
    old = d / "7_nosha.wav"
    old.write_bytes(b"o" * 10)
    t = time.time() - 3600 * 5
    os.utime(old, (t, t))
    assert cache.find_cached(d, "8_abc123abc123") is None
    cache.prune(d, 1)
    assert part.exists() and not old.exists()                     # 写到一半的留着，旧的先删


def test_user_dirs_never_collide_on_case_or_sanitizing() -> None:
    """R1#11：Windows 不分大小写、安全化把几个字符换成同一个 _、太长会截断——都不许并到一个目录。"""
    pairs = [("Zhang", "zhang"), ("a/b", "a:b"), ("x" * 64 + "1", "x" * 64 + "2"), ("", "_unknown")]
    for a, b in pairs:
        assert cache.user_dir(a) != cache.user_dir(b), (a, b)
        assert cache.user_dir(a).name.lower() != cache.user_dir(b).name.lower(), (a, b)
    assert cache.user_dir("张三") == cache.user_dir("张三")                  # 同一个人还是同一个目录
    assert cache.user_dir("张三").name.startswith("张三_")


# ── base_url 写坏（R3#8）与服务器原话（R3#7） ─────────────────────────────────

@pytest.mark.parametrize("base", [
    "http://[::1", "http://evil.com\t@106.15.230.133/sales", "http://106.15.230.133/sa les",
    "http://evil.com@106.15.230.133/sales", "http://106.15.230.133:99999/sales",
    "ftp://106.15.230.133/sales", "106.15.230.133/sales",
])
def test_a_broken_base_url_is_a_brain_error_not_an_exception(monkeypatch, base) -> None:
    called = []
    monkeypatch.setattr(session, "current_session", lambda: called.append(1) or (TOKEN, "张三", ""))
    with pytest.raises(BrainError) as ei:
        BrainClient.from_login(transport=httpx.MockTransport(_no_request_handler),
                               settings=settings_from({"base_url": base}))
    assert ei.value.kind in ("not_configured", "bad_host") and not ei.value.needs_login
    assert called == []
    assert "Invalid" not in ei.value.message and "URL" not in ei.value.message


def test_server_detail_is_plained_before_it_reaches_the_screen() -> None:
    c = _client(lambda r: httpx.Response(403, json={"detail": "无权限 ✅ **x**"}))
    with pytest.raises(BrainError) as ei:
        c.me()
    assert ei.value.message == "无权限 x" and ei.value.detail == "无权限 x"
    assert errors.chinese_detail("✅ **ok**") == ""                        # 剥完没有汉字：不透传


# ── 2026-09-27 第二轮 S7（P8b）：上传录音、重新生成复盘、团队共享 ───────────────────

_WAV_HEAD = b"RIFF\x24\x08\x00\x00WAVEfmt "


def _wav_file(tmp_path: Path, size: int, name: str = "客户录音 9月.wav") -> Path:
    p = tmp_path / name
    p.write_bytes(_WAV_HEAD + b"\x01" * (size - len(_WAV_HEAD)))
    return p


def _upload_ok(r: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"ok": True, "received_chunks": 1, "share_state": "private"})


def _multipart(req: httpx.Request) -> dict:
    """把多部分表单拆成 {字段名: (那一段的头, 内容字节)}。"""
    import re

    ctype = req.headers["content-type"]
    assert ctype.startswith("multipart/form-data"), ctype
    boundary = ctype.split("boundary=", 1)[1].encode("ascii")
    parts = {}
    for raw in req.content.split(b"--" + boundary)[1:]:
        if raw.startswith(b"--"):
            break
        raw = raw[2:] if raw.startswith(b"\r\n") else raw
        raw = raw[:-2] if raw.endswith(b"\r\n") else raw
        head, _sep, body = raw.partition(b"\r\n\r\n")
        name = re.search(rb'name="([^"]+)"', head).group(1).decode("utf-8")
        parts[name] = (head.decode("utf-8", "replace"), body)
    return parts


def test_upload_audio_multipart_field_names_and_content_length(tmp_path) -> None:
    """服务器 `routers/meetings.py::upload_audio`：文件那一格叫 file、另一格 chunk_seq（表单字段）。
    文件大小事先量得出来，请求头是 Content-Length、不是分块传输；令牌只在请求头。"""
    wav = _wav_file(tmp_path, 300 * 1024)
    rec = _Recorder(_upload_ok)
    out = _client(rec).upload_audio(7, wav)
    assert out == {"ok": True, "received_chunks": 1, "share_state": "private"}
    req = rec.requests[0]
    assert req.method == "POST" and req.url.path == "/sales/api/meetings/7/audio"
    assert req.headers["X-Token"] == TOKEN and "token" not in str(req.url)
    assert "content-length" in req.headers and "transfer-encoding" not in req.headers
    assert int(req.headers["content-length"]) == len(req.content)
    parts = _multipart(req)
    assert set(parts) == {"file", "chunk_seq"}
    head, body = parts["file"]
    assert body == wav.read_bytes()
    assert 'filename="客户录音 9月.wav"' in head
    assert parts["chunk_seq"][1] == b"0"
    # 这一次的超时是 upload_s（两段发送之间），连接那一段仍是 connect_s
    timeout = req.extensions["timeout"]
    assert timeout["write"] == 600.0 and timeout["read"] == 600.0 and timeout["connect"] == 5.0


def test_upload_progress_is_monotonic_and_ends_with_the_total(tmp_path) -> None:
    import re

    from bll.brain.present import size_text, upload_progress_text

    size = 2_500_000
    wav = _wav_file(tmp_path, size)
    said = []
    _client(_Recorder(_upload_ok)).upload_audio(7, wav, progress=said.append)
    assert len(said) >= 3                                    # 第一块、每过 1 MiB、读到末尾
    assert said[-1] == upload_progress_text(size, size)
    assert said[-1].endswith(f"/ {size_text(size)}）")
    units = {"B": 1, "KB": 1000, "MB": 1000 * 1000}
    done = []
    for line in said:
        m = re.match(r"正在上传录音（([\d.]+) (B|KB|MB) / ", line)
        assert m, line
        done.append(float(m.group(1)) * units[m.group(2)])
    assert done == sorted(done) and len(set(said)) == len(said)   # 单调、不重复说同一句


def test_upload_can_be_cancelled_before_the_request_is_finished(tmp_path) -> None:
    wav = _wav_file(tmp_path, 400 * 1024)
    calls = []

    def cancel():
        calls.append(1)
        return len(calls) >= 3                               # 发之前问一次、第一块放行、第二块停

    rec = _Recorder(_upload_ok)
    with pytest.raises(BrainError) as ei:
        _client(rec).upload_audio(7, wav, cancel=cancel)
    assert ei.value.kind == "cancelled" and ei.value.message == errors.CANCELLED_MSG
    assert rec.requests == []                                # 请求体没发完，服务器那头什么都没收到


class _WriteErrorAfterCancel(httpx.BaseTransport):
    """模拟真连接：请求体读到一半人按了停，httpx 掐断连接时先报了个写失败（而不是那个 cancelled）。"""

    def __init__(self, flip):
        self.flip = flip

    def handle_request(self, request):
        try:
            for chunk in request.stream:
                if len(chunk) >= 1024:                       # 读到文件内容了：人这时按了停
                    self.flip.append(1)
        except BrainError:
            raise httpx.WriteError("connection aborted", request=request) from None
        raise AssertionError("请求体不该发完")


def test_a_cancel_that_surfaces_as_a_write_error_is_still_cancelled(tmp_path) -> None:
    wav = _wav_file(tmp_path, 400 * 1024)
    flip = []
    c = BrainClient(BASE, TOKEN, settings_from({}), username="张三",
                    transport=_WriteErrorAfterCancel(flip))
    with pytest.raises(BrainError) as ei:
        c.upload_audio(7, wav, cancel=lambda: bool(flip))
    assert ei.value.kind == "cancelled"                      # 不说成「连不上服务器」


def test_upload_a_missing_file_says_it_cannot_read_it_and_sends_nothing(tmp_path) -> None:
    rec = _Recorder(_upload_ok)
    with pytest.raises(BrainError) as ei:
        _client(rec).upload_audio(7, tmp_path / "不在了.wav")
    assert ei.value.kind == "disk" and ei.value.message == errors.FILE_READ_MSG
    assert rec.requests == []


def test_a_read_error_in_the_middle_is_a_disk_error_not_an_exception() -> None:
    class _Broken:
        def read(self, n=-1):
            raise PermissionError("另一个程序正在使用此文件")

        def close(self):
            pass

    reader = client_mod._CancellableReader(_Broken(), total=10)            # noqa: SLF001
    with pytest.raises(BrainError) as ei:
        reader.read(4)
    assert ei.value.kind == "disk" and ei.value.message == errors.FILE_READ_MSG


def test_upload_that_does_not_say_ok_is_a_bad_response(tmp_path) -> None:
    wav = _wav_file(tmp_path, 1000)
    with pytest.raises(BrainError) as ei:
        _client(lambda r: httpx.Response(200, json={"received_chunks": 1})).upload_audio(7, wav)
    assert ei.value.kind == "bad_response"


def test_upload_server_refusals_are_passed_through(tmp_path) -> None:
    wav = _wav_file(tmp_path, 1000)
    for status, detail, kind in (
            (400, "这个录音格式认不出来，请导出为 wav 或 mp3 后再导入", "invalid"),
            (409, "这条记录已结束录音，不能再上传音频", "conflict"),
            (500, "录音存盘失败，请联系管理员检查服务器磁盘空间与目录权限", "server")):
        with pytest.raises(BrainError) as ei:
            _client(lambda r, s=status, d=detail: httpx.Response(s, json={"detail": d})) \
                .upload_audio(7, wav)
        assert (ei.value.kind, ei.value.message) == (kind, detail)


# ── 第二轮 S7 复核：文件在上传途中变了、库里漏出来的异常、停止要能打断卡住的发送 ──────────

def test_a_file_that_grows_during_upload_is_a_disk_error_not_a_raw_exception(tmp_path) -> None:
    """复核 #3：请求头的 Content-Length 开始前就量定了，文件还在写（微信下载中、同步盘在补）时照读到底，
    真连接上 h11 抛自己的 LocalProtocolError、httpx 不翻译。读出来的字节数钉死在那个长度上，多出来就说人话。"""
    wav = _wav_file(tmp_path, 200 * 1024)
    grown = []

    def progress(_text):
        if not grown:
            with open(wav, "ab") as fh:              # 第一块读完，文件还在往后写
                fh.write(b"\x02" * 56)
            grown.append(1)

    rec = _Recorder(_upload_ok)
    with pytest.raises(BrainError) as ei:
        _client(rec).upload_audio(7, wav, progress=progress)
    assert (ei.value.kind, ei.value.message) == ("disk", errors.FILE_GREW_MSG)
    assert rec.requests == []                                # 请求体没发完，服务器那头什么都没收到


def test_a_file_that_shrinks_during_upload_is_a_disk_error(tmp_path) -> None:
    wav = _wav_file(tmp_path, 200 * 1024)
    cut = []

    def progress(_text):
        if not cut:
            os.truncate(wav, 100 * 1024)                    # 第一块读完，文件被别的程序截短了
            cut.append(1)

    rec = _Recorder(_upload_ok)
    with pytest.raises(BrainError) as ei:
        _client(rec).upload_audio(7, wav, progress=progress)
    assert (ei.value.kind, ei.value.message) == ("disk", errors.FILE_SHRANK_MSG)
    assert rec.requests == []


def test_the_reader_never_hands_out_more_than_the_declared_length() -> None:
    import io

    reader = client_mod._CancellableReader(io.BytesIO(b"abcdefghij"), total=6)  # noqa: SLF001
    assert reader.read(4) == b"abcd" and reader.read(4) == b"ef"          # 第二次只给到 6
    with pytest.raises(BrainError) as ei:
        reader.read(4)                                                    # 该到头了还读得出来
    assert ei.value.kind == "disk" and ei.value.message == errors.FILE_GREW_MSG
    exact = client_mod._CancellableReader(io.BytesIO(b"abcdef"), total=6)  # noqa: SLF001
    assert exact.read(-1) == b"abcdef" and exact.read(4) == b"" and exact.finished
    assert exact.read(0) == b""


def test_an_untranslated_library_error_is_still_a_brain_error(tmp_path) -> None:
    """发请求体那一层漏出来的库异常（h11 的 LocalProtocolError 这类，httpx 不翻译）：翻成 BrainError，
    类名只进日志。原先原样冒到任务那一层，上传那一趟的收拾一步都没跑。"""
    import h11

    def boom(r):
        raise h11.LocalProtocolError("Too much data for declared Content-Length")

    wav = _wav_file(tmp_path, 1000)
    with pytest.raises(BrainError) as ei:
        _client(boom).upload_audio(7, wav)
    assert ei.value.kind == "bad_response" and "Content-Length" not in ei.value.message

    class _RawBoom(httpx.BaseTransport):                     # 不读请求体、直接漏一个库异常
        def handle_request(self, request):
            flag.append(1)                                   # 人这时按了停
            raise h11.LocalProtocolError("Too little data for declared Content-Length")

    flag = []
    c = BrainClient(BASE, TOKEN, settings_from({}), username="张三", transport=_RawBoom())
    with pytest.raises(BrainError) as ei:                    # 要停了的时候漏出来的：照「已停下来了」算
        c.upload_audio(7, wav, cancel=lambda: bool(flag))
    assert ei.value.kind == "cancelled"


def test_a_stop_while_waiting_for_the_reply_is_cancelled_whatever_httpx_says(tmp_path) -> None:
    """复核 #4 / #5：请求体发完在等回话时要停，httpx 报的是读超时 / 读失败，读文件那一层再没被问到——
    原先按 timeout 报、上传那一趟走「重读再删」那条路。只要要停了，一律算 cancelled，
    并且记下请求体已经整份发出去了（录音可能已经到了服务器）。"""
    wav = _wav_file(tmp_path, 100 * 1024)
    flag = []

    def reply_lost(r):
        r.read()                                             # 整份请求体都发出去了
        flag.append(1)                                       # 人这时按了停
        raise httpx.ReadTimeout("read timed out", request=r)

    with pytest.raises(BrainError) as ei:
        _client(reply_lost).upload_audio(7, wav, cancel=lambda: bool(flag))
    assert ei.value.kind == "cancelled" and ei.value.message == errors.CANCELLED_MSG
    assert ei.value.maybe_sent is True


class _StallingTransport(httpx.BaseTransport):
    """模拟网络卡住：上传的请求体发了一块就不动了（`read_all=False`，socket 发送缓冲写满），
    或整份发完在等回话（`read_all=True`）。有人关连接池（`close()`）就当场报读写失败，
    像真 socket 被关掉那样；没人关就卡满 `limit` 秒再按超时报（旧代码走的就是这条）。"""

    def __init__(self, *, read_all: bool, limit: float = 5.0) -> None:
        import threading

        self.read_all = read_all
        self.limit = limit
        self.closed = threading.Event()
        self.requests = []

    def handle_request(self, request):
        self.requests.append(request)
        if not request.url.path.endswith("/audio"):
            return httpx.Response(200, json={"ok": True})
        stream = iter(request.stream)
        if self.read_all:
            for _chunk in stream:
                pass
        else:
            next(stream)
        if self.closed.wait(self.limit):
            if self.read_all:
                raise httpx.ReadError("连接被关掉了", request=request)
            raise httpx.WriteError("连接被关掉了", request=request)
        if self.read_all:
            raise httpx.ReadTimeout("read timed out", request=request)
        raise httpx.WriteTimeout("write timed out", request=request)

    def close(self) -> None:
        self.closed.set()


@pytest.mark.parametrize("read_all", [False, True], ids=["卡在发送上", "发完在等回话"])
def test_a_stop_breaks_a_stalled_upload_within_about_a_second(tmp_path, read_all) -> None:
    """复核 #4 / #5：网络卡住时一次发送要等到写超时（upload_s，缺省 600 秒）才回来，读文件那一层根本
    没被问到，退出时窗口藏起来、进程隐身挂十分钟。守望线程每 0.2 秒看一次停不停，要停就关连接池。"""
    import threading

    wav = _wav_file(tmp_path, 600 * 1024)
    transport = _StallingTransport(read_all=read_all)
    c = BrainClient(BASE, TOKEN, settings_from({}), username="张三", transport=transport)
    flag = threading.Event()
    timer = threading.Timer(0.3, flag.set)
    timer.start()
    started = time.monotonic()
    try:
        with pytest.raises(BrainError) as ei:
            c.upload_audio(7, wav, cancel=flag.is_set)
    finally:
        timer.cancel()
    elapsed = time.monotonic() - started
    assert ei.value.kind == "cancelled", ei.value
    assert elapsed < 2.5, elapsed                            # 不是等到超时（这里 5 秒）才停
    assert transport.closed.is_set()
    assert ei.value.maybe_sent is read_all                   # 整份发完才停的，录音可能已经到了
    # 客户端照常能用：上传停下之后还要删那场空记录
    c.delete_meeting(7, timeout=10)
    assert transport.requests[-1].method == "DELETE"


def test_the_stop_watch_never_fires_after_it_was_stopped() -> None:
    """上传一结束客户端还要接着删那场空记录：守望线程要是这时才关连接池，就把那次删除也掐了。"""
    import threading

    fired = []
    flag = threading.Event()
    watch = client_mod._StopWatch(flag.is_set, lambda: fired.append(1))  # noqa: SLF001
    watch.stop()
    flag.set()
    time.sleep(3 * client_mod._STOP_POLL_S)                                # noqa: SLF001
    assert fired == [] and not watch.fired
    live = client_mod._StopWatch(flag.is_set, lambda: fired.append(1))   # noqa: SLF001
    deadline = time.monotonic() + 3
    while not fired and time.monotonic() < deadline:
        time.sleep(0.02)
    live.stop()
    assert fired == [1] and live.fired                                     # 要停就关一次，只关一次


def test_a_stop_that_lands_between_the_poll_and_the_close_still_wins() -> None:
    """复核二 #102：守望线程刚问完「停不停」、答案是「停」、还没拿到锁——上传恰在这时结束、调了 `stop()`。
    锁里那一次复查（`_done` 已经置位就走）保证它不再关连接池：否则 `stop()` 回来之后连接池照样被关，
    紧跟着删那场空记录的那次 DELETE 就被掐掉。上面那条只在守望线程第一次问之前就 stop，走不到这一步。"""
    import threading

    entered, proceed = threading.Event(), threading.Event()
    fired = []

    def stopped() -> bool:
        entered.set()                    # 守望线程已经在问了
        proceed.wait(5)
        return True                      # 答案是「停」

    watch = client_mod._StopWatch(stopped, lambda: fired.append(1))       # noqa: SLF001
    assert entered.wait(3)
    watch.stop()                         # 上传这时结束了
    proceed.set()
    watch._thread.join(3)                                                  # noqa: SLF001
    assert not watch._thread.is_alive()                                    # noqa: SLF001
    assert fired == [] and not watch.fired


def test_stop_waits_for_a_close_that_is_already_running() -> None:
    """同一条保证的另一半：守望线程已经在关连接池（拿着锁），`stop()` 要等它关完才回来——
    调用方拿到返回之后再发的删除请求，不会被这一次关连接掐掉。"""
    import threading

    closing, release = threading.Event(), threading.Event()
    order = []

    def on_stop() -> None:
        closing.set()
        release.wait(5)
        order.append("关完了")

    watch = client_mod._StopWatch(lambda: True, on_stop)                  # noqa: SLF001
    assert closing.wait(3)
    caller = threading.Thread(target=lambda: (watch.stop(), order.append("stop 回来了")))
    caller.start()
    caller.join(0.3)
    assert caller.is_alive()             # 还在等那一次关连接
    release.set()
    caller.join(3)
    assert order == ["关完了", "stop 回来了"] and watch.fired


def test_the_client_owns_the_transport_it_closes_on_stop() -> None:
    """不给 transport 时客户端自己建那一个（trust_env=False，其余同 httpx 的缺省），停止上传关的就是它。"""
    c = BrainClient(BASE, TOKEN, settings_from({}), username="张三")
    try:
        assert isinstance(c._transport, httpx.HTTPTransport)               # noqa: SLF001
        assert c._http._transport is c._transport                          # noqa: SLF001
        assert c._http._trust_env is False                                 # noqa: SLF001
    finally:
        c.close()


def test_maybe_sent_tells_a_lost_reply_from_a_request_that_never_left() -> None:
    """复核 #29：连都没连上的，服务器肯定什么都没收到；读超时、连接被重置……请求可能已经到了。"""
    req = httpx.Request("POST", BASE + "/api/meetings")
    for exc, kind, sent in (
            (httpx.ConnectError("refused", request=req), "offline", False),
            (httpx.ConnectTimeout("connect timed out", request=req), "timeout", False),
            (httpx.PoolTimeout("pool", request=req), "timeout", False),
            (httpx.ReadTimeout("read timed out", request=req), "timeout", True),
            (httpx.ReadError("reset", request=req), "offline", True),
            (httpx.RemoteProtocolError("peer closed", request=req), "offline", True)):
        err = errors.from_transport(exc, "h")
        assert (err.kind, err.maybe_sent) == (kind, sent), exc
    # 不经 from_transport、直接构造的：只有超时算「可能已发」（与改之前的判据一致）
    assert BrainError("timeout", errors.TIMEOUT_MSG).maybe_sent is True
    assert BrainError("offline", "连不上").maybe_sent is False
    assert BrainError("cancelled", errors.CANCELLED_MSG, maybe_sent=True).maybe_sent is True


def test_create_meeting_always_sends_imported_mode() -> None:
    """服务器缺 mode 按 realtime（现场实时录音）建：请求体恒带 mode 与 segment_kind，别的只发给了的。"""
    rec = _Recorder(lambda r: httpx.Response(200, json={
        "id": 90, "mode": "imported", "segment_kind": "phone", "status": "recording",
        "share_state": "private", "has_audio": False}))
    c = _client(rec)
    m = c.create_meeting()
    assert rec.requests[0].method == "POST" and rec.requests[0].url.path == "/sales/api/meetings"
    assert _body(rec.requests[0]) == {"mode": "imported", "segment_kind": "in_person"}
    assert m.id == 90 and m.status == "recording"
    c.create_meeting(segment_kind="phone", customer_id=3)
    assert _body(rec.requests[1]) == {"mode": "imported", "segment_kind": "phone", "customer_id": 3}
    c.create_meeting(customer_id=3, contact_id=5, visit_purpose="报价跟进")
    assert _body(rec.requests[2]) == {"mode": "imported", "segment_kind": "in_person",
                                      "customer_id": 3, "contact_id": 5, "visit_purpose": "报价跟进"}


def test_create_meeting_without_an_id_is_a_bad_response() -> None:
    with pytest.raises(BrainError) as ei:
        _client(lambda r: httpx.Response(200, json={"status": "recording"})).create_meeting()
    assert ei.value.kind == "bad_response"


def test_rerun_200_with_failed_status_is_returned_not_raised() -> None:
    """服务器重跑复盘失败也回 200（带 status=failed 与原因）：客户端原样交回，成没成由页面判。"""
    rec = _Recorder(lambda r: httpx.Response(200, json={
        "id": 11, "status": "failed", "fail_reason": "复盘生成失败，请稍后重试或联系管理员"}))
    m = _client(rec).rerun_debrief(11)
    assert m.status == "failed" and m.fail_reason == "复盘生成失败，请稍后重试或联系管理员"
    req = rec.requests[0]
    assert req.method == "POST" and req.url.path == "/sales/api/meetings/11/debrief"
    assert _body(req) == {"use_attachments": True}
    assert req.extensions["timeout"]["read"] == 180.0         # rerun_s，不是 read_s
    _client(rec).rerun_debrief(11, use_attachments=False)
    assert _body(rec.requests[1]) == {"use_attachments": False}


def test_rerun_timeout_and_conflict() -> None:
    def timeout(r):
        raise httpx.ReadTimeout("read timed out", request=r)

    with pytest.raises(BrainError) as ei:
        _client(timeout).rerun_debrief(11)
    assert ei.value.kind == "timeout" and not ei.value.needs_login
    with pytest.raises(BrainError) as ei:
        _client(lambda r: httpx.Response(409, json={"detail": "正在转写分析中，请稍候刷新"})) \
            .rerun_debrief(11)
    assert (ei.value.kind, ei.value.message) == ("conflict", "正在转写分析中，请稍候刷新")


def test_get_and_delete_meeting_take_a_timeout_for_the_cleanup() -> None:
    rec = _Recorder(lambda r: httpx.Response(200, json={"id": 8, "has_audio": True}
                                             if r.method == "GET" else {"ok": True}))
    c = _client(rec)
    assert c.get_meeting(8, timeout=10).has_audio is True
    assert rec.requests[-1].extensions["timeout"]["read"] == 10.0
    c.delete_meeting(8, timeout=10)
    assert rec.requests[-1].method == "DELETE" and rec.requests[-1].extensions["timeout"]["read"] == 10.0
    c.get_meeting(8)
    assert rec.requests[-1].extensions["timeout"]["read"] == 20.0     # 不给就照 read_s


def _archive_server(r: httpx.Request) -> httpx.Response:
    """照 `routers/archive.py::list_archive` 校验 limit / offset：超了回 400 原话。"""
    lim, off = int(r.url.params.get("limit", "50")), int(r.url.params.get("offset", "0"))
    if lim < 1 or lim > 200:
        return httpx.Response(400, json={"detail": "limit 须为 1 到 200 之间的整数"})
    if off < 0:
        return httpx.Response(400, json={"detail": "offset 不能为负数"})
    return httpx.Response(200, json={"items": [
        {"meeting_id": 7, "started_at": "2026-09-23 10:36:00", "customer_id": 3,
         "customer_name": "冠鲁", "salesperson_username": "李四", "duration_text": "3 小时 5 分",
         "has_audio": True, "summary_chars": 812, "order_ids": [2, True, "3", 4],
         "shared_at": "2026-09-23 18:00:00", "title": "报价跟进", "tags": ["报价", ""]}],
        "total": 5})


def test_list_archive_clamps_limit_to_200() -> None:
    rec = _Recorder(_archive_server)
    c = _client(rec)
    page = c.list_archive(limit=500)
    assert rec.requests[-1].url.path == "/sales/api/archive/meetings"
    assert rec.requests[-1].url.params["limit"] == "200"
    c.list_archive(offset=-1)
    assert dict(rec.requests[-1].url.params) == {"limit": "50", "offset": "0"}
    c.list_archive(customer_id=3, date_from=" 2026-09-01 ", date_to="", limit=-2)
    assert dict(rec.requests[-1].url.params) == {"limit": "1", "offset": "0", "customer_id": "3",
                                                 "date_from": "2026-09-01"}
    big = _client(rec, meetings={"page_size": 500})
    big.list_archive()
    assert rec.requests[-1].url.params["limit"] == "200"      # 会话记录一页 500 也不照搬
    assert page.total == 5
    item = page.items[0]
    assert item.meeting_id == 7 and item.id == 7               # 键是 meeting_id，id 只是别名
    assert item.order_ids == [2, 4] and item.tags == ["报价"] and item.has_audio is True
    assert item.duration_text == "3 小时 5 分"                  # 原样保住，界面不显示（见 present）
    assert client_mod.ARCHIVE_LIMIT_MAX == 200


def test_list_archive_rejects_a_wrong_shape() -> None:
    with pytest.raises(BrainError) as ei:
        _client(lambda r: httpx.Response(200, json={"meetings": []})).list_archive()
    assert ei.value.kind == "bad_response"


def test_archive_403_is_verbatim() -> None:
    with pytest.raises(BrainError) as ei:
        _client(lambda r: httpx.Response(403, json={"detail": "该功能仅运营管理账号可用"})).list_archive()
    assert (ei.value.kind, ei.value.message) == ("forbidden", "该功能仅运营管理账号可用")
    assert not ei.value.needs_login


def test_get_archive_accepts_item_or_meeting() -> None:
    """代码回 `{item, summary_text, audio_url}`，契约写的是 `meeting`：两种都读得出编号。"""
    summary = "# 记录 #7\n> 本纪要由系统按录音自动整理\n## 纪要\n- [x] 回电"
    shapes = [
        {"item": {"meeting_id": 7, "title": "报价"}, "summary_text": summary,
         "audio_url": "/api/meetings/7/audio"},
        {"meeting": {"meeting_id": 7, "title": "报价"}, "summary_text": summary, "audio_url": None},
    ]
    for shape in shapes:
        rec = _Recorder(lambda r, s=shape: httpx.Response(200, json=s))
        d = _client(rec).get_archive(7)
        assert rec.requests[0].url.path == "/sales/api/archive/meetings/7"
        assert d.item.meeting_id == 7 and d.item.title == "报价"
        assert d.summary_text == summary                       # Markdown 原样留着，上界面前页面过 plain
    d = _client(lambda r: httpx.Response(200, json={"summary_text": 3})).get_archive(7)
    assert d.item.meeting_id is None and d.summary_text == "" and d.audio_url is None
    with pytest.raises(BrainError) as ei:
        _client(lambda r: httpx.Response(404, json={"detail": "这场共享记录不存在"})).get_archive(7)
    assert (ei.value.kind, ei.value.message) == ("not_found", "这场共享记录不存在")


# ── 那几句字（present） ─────────────────────────────────────────────────────

def test_upload_progress_text_examples() -> None:
    from bll.brain.present import upload_progress_text

    assert upload_progress_text(3_200_000, 48_000_000) == "正在上传录音（3.2 MB / 48 MB）"
    assert upload_progress_text(512) == "正在上传录音（512 B）"
    assert upload_progress_text(0, 0) == "正在上传录音（0 B）"


def test_archive_sub_line_never_shows_duration() -> None:
    """archive 的 duration_text 是服务器起止相减（导入的录音那是上传花的时间）：一律「时长未提供」。"""
    from bll.brain import present
    from bll.brain.models import ArchiveItem

    item = ArchiveItem.from_api({"meeting_id": 7, "salesperson_username": "李四 ✅",
                                 "duration_text": "3 小时 5 分", "shared_at": "2026-09-23 18:00:00"})
    line = present.archive_sub_line(item)
    assert line == "销售 李四 · 时长未提供 · 共享于 2026-09-23 18:00"
    assert "3 小时" not in line
    assert present.archive_sub_line({}) == "销售 未提供 · 时长未提供 · 共享于 未提供"


def test_archive_title_and_matches() -> None:
    from bll.brain import present
    from bll.brain.models import ArchiveItem

    full = ArchiveItem.from_api({"meeting_id": 7, "title": "**报价** 跟进", "customer_name": "冠鲁",
                                 "salesperson_username": "李四", "tags": ["幕墙"],
                                 "started_at": "2026-09-23 10:36:00"})
    assert present.archive_title(full) == "报价 跟进"          # 主题优先，已过 plain
    assert present.archive_title(ArchiveItem.from_api({"meeting_id": 7, "customer_name": "冠鲁"})) == "冠鲁"
    assert present.archive_title(ArchiveItem.from_api({"meeting_id": 7})) == "记录 #7"
    assert present.archive_title({}) == "记录（编号未提供）"
    for q in ("", "报价", "幕墙", "冠鲁", "李四", "2026-09-23"):
        assert present.archive_matches(full, q), q
    assert not present.archive_matches(full, "米兰")


def test_shared_done_points_at_the_team_view() -> None:
    from bll.brain import present

    assert "团队共享" in present.SHARED_DONE and "ERPF" not in present.SHARED_DONE
