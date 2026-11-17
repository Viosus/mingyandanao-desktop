# -*- coding: utf-8 -*-
"""网页版「客户」「会话记录」两页的服务端（2026-10-26 网页版第 1 期），照电脑版两页。

假的明言大脑服务器（`web.server.testing.FakeBrain`，`httpx.MockTransport`）上跑，零联网。钉住的几条：
- 客户：卡片的字、没有改动不发请求、带联系人先重读撞上别处改过就问人（仍然保存拿重读回来的那份重新对齐）、
  新建超时说「不确定存上没有」并能按名字认出刚才那一家、改已有的超时之后「重新读一遍」认出已经存上了、删除、电话查重；
- 会话记录：卡片与详情的字、录音超时已停的场放不了录音（一放就弄丢尾巴）、已复盘的场能放且认 Range、补充资料只认白名单、
  重新生成复盘「不确定」之后按住（按住的那几分钟里再点只说一句、不发）、转写那一步就失败的场不发、上传录音的预检与收拾、
  团队共享只给管理员（别人一个请求都不发）。
"""

from __future__ import annotations

import base64
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from bll.brain import customer_flow as cf  # noqa: E402
from bll.brain import meeting_flow as mf  # noqa: E402
from bll.brain import meeting_view as mv  # noqa: E402
from web.server import testing  # noqa: E402

HTTPS = "https://testserver"
OWNER = "jxqc|czzs"
WAV = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 4000


def _app(brain=None, users=None):
    fake = testing.FakeGlassAuth(users=users or {"czzs": testing.FakeUser("pw", name="张三")})
    app, _ = testing.make_app(fake, brain=brain or testing.FakeBrain())
    return app


def _logged_in(app, username="czzs"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, "pw")
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"], "X-Requested-With": "brain-web"}


def _wait_job(app, job_id, owner=OWNER, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = app.state.brain.jobs.get(job_id, owner)
        if job is not None and job.state in ("done", "error", "stopped"):
            return job
        time.sleep(0.02)
    raise AssertionError("任务没在时限里做完")


GUANLU = {"id": 1, "name": "山东冠鲁", "short_name": "冠鲁", "company_type": "工程公司",
          "owner_username": "czzs", "updated_at": "2026-10-01 10:00:00", "last_contact_at": "2026-10-02 09:00:00",
          "contacts": [{"id": 11, "name": "王总", "phone": "13800000000", "is_primary": True}]}


# ════════════════════════════════════════════════════════════════════ 客户


def test_customer_cards_carry_the_desktop_wording():
    brain = testing.FakeBrain(customers=[dict(GUANLU), {"id": 2, "name": "", "contacts": []}])
    app = _app(brain)
    client, _h = _logged_in(app)
    with client:
        got = client.get("/api/customers").json()
        assert got["total"] == 2 and got["admin"] is False
        first, second = got["cards"]
        assert first["title"] == "山东冠鲁" and first["lines"] == ["冠鲁 · 工程公司", "主联系人 王总 13800000000"]
        assert first["footer"] == "最近联系 2026-10-02"
        assert second["title"] == cf.UNNAMED and second["title_missing"] is True
        none = client.get("/api/customers", params={"q": "不存在"}).json()
        assert none["cards"] == [] and none["empty"] == cf.empty_query_text("不存在")
        meta = client.get("/api/customers/meta").json()
        assert meta["labels"]["name"] == "客户名称" and "工程公司" in meta["choices"]["company_types"]
    assert all(token for _m, _p, token in brain.calls), "用的是这个人自己的会话令牌"


def test_admin_sees_the_owner_on_each_card():
    brain = testing.FakeBrain(customers=[dict(GUANLU)])
    app = _app(brain, users={"boss": testing.FakeUser("pw", membership="admin")})
    client, _h = _logged_in(app, "boss")
    with client:
        got = client.get("/api/customers").json()
    assert got["admin"] is True and got["cards"][0]["footer"].endswith("· 归属 czzs")
    assert got["empty"] == ""


def test_saving_without_changes_sends_nothing_and_invalid_drafts_stop_early():
    brain = testing.FakeBrain(customers=[dict(GUANLU)])
    app = _app(brain)
    client, h = _logged_in(app)
    with client:
        cust = client.get("/api/customers/1").json()
        before = len(brain.calls)
        got = client.put("/api/customers/1", json={"draft": cust["draft"], "original": cust["raw"]}, headers=h).json()
        assert got == {"outcome": "nothing", "text": cf.NOTHING_TO_SAVE}
        assert len(brain.calls) == before, "没有改动一个请求都不发"
        bad = client.post("/api/customers", json={"draft": {"name": "  "}}, headers=h).json()
        assert bad["outcome"] == "invalid" and bad["text"] == "客户名称不能为空"


def test_contacts_change_rereads_and_asks_when_changed_elsewhere_then_overwrites():
    brain = testing.FakeBrain(customers=[dict(GUANLU, contacts=[dict(c) for c in GUANLU["contacts"]])])
    app = _app(brain)
    client, h = _logged_in(app)
    with client:
        cust = client.get("/api/customers/1").json()
        draft = cust["draft"]
        draft["contacts"][0]["phone"] = "13900000000"
        # 手机上这期间改了别的（改动时间变了）
        brain.customers[0]["short_name"] = "冠鲁玻璃"
        brain.customers[0]["updated_at"] = "2026-10-05 10:00:00"
        got = client.put("/api/customers/1", json={"draft": draft, "original": cust["raw"]}, headers=h).json()
        assert got["outcome"] == "conflict" and got["text"] == f"{cf.CONFLICT_TITLE}。"
        assert not any(m == "PATCH" for m, _p, _t in brain.calls), "撞上别处改过：先问人，一个字不写"
        fresh = got["fresh"]
        again = client.post("/api/customers/1/overwrite",
                            json={"draft": draft, "original": cust["raw"], "fresh": fresh["raw"]}, headers=h).json()
        assert again["outcome"] == "saved" and again["text"] == cf.saved_text("山东冠鲁")
    row = brain.customers[0]
    assert row["contacts"][0]["phone"] == "13900000000"
    assert row["short_name"] == "冠鲁玻璃", "人没碰过的那一格不拿打开时的旧值盖回去"


def test_create_with_link_relinks_the_meeting():
    brain = testing.FakeBrain(meetings={7: {"id": 7, "status": "analyzed", "customer_id": None}})
    app = _app(brain)
    client, h = _logged_in(app)
    with client:
        got = client.post("/api/customers", json={"draft": {"name": "新客户甲"}, "link_meeting_id": 7},
                          headers=h).json()
    assert got["outcome"] == "created" and got["linked"] is True
    assert got["text"] == "已新建客户「新客户甲」并把记录 #7 关联到这家"
    assert brain.meetings[7]["customer_id"] == got["customer"]["id"]


def test_create_timeout_is_unsure_and_the_check_finds_it():
    brain = testing.FakeBrain(create_timeout=True)
    app = _app(brain)
    client, h = _logged_in(app)
    with client:
        got = client.post("/api/customers", json={"draft": {"name": "新客户乙"}}, headers=h).json()
        assert got["outcome"] == "unsure" and got["text"] == cf.create_unsure_text("明言大脑服务器太久没有回应")
        assert got["name"] == "新客户乙" and got["since"]
        posts = sum(1 for m, p, _t in brain.calls if m == "POST" and p.endswith("/api/customers"))
        check = client.post("/api/customers/check_created",
                            json={"name": got["name"], "since": got["since"]}, headers=h).json()
        assert check["state"] == "found" and "多半就是刚才那一次" in check["note"]
        assert sum(1 for m, p, _t in brain.calls if m == "POST" and p.endswith("/api/customers")) == posts, \
            "查的时候不再新建一家"


def test_check_says_not_saved_when_nothing_matches():
    brain = testing.FakeBrain()
    app = _app(brain)
    client, h = _logged_in(app)
    with client:
        check = client.post("/api/customers/check_created",
                            json={"name": "没这家", "since": "2026-10-26 10:00:00"}, headers=h).json()
    assert check["state"] == "" and check["note"] == "列表里没有叫「没这家」的客户，刚才没存上。"


def test_update_timeout_then_recheck_sees_it_landed():
    brain = testing.FakeBrain(customers=[dict(GUANLU)], update_timeout=True)
    app = _app(brain)
    client, h = _logged_in(app)
    with client:
        cust = client.get("/api/customers/1").json()
        draft = dict(cust["draft"], address="青岛")
        got = client.put("/api/customers/1", json={"draft": draft, "original": cust["raw"]}, headers=h).json()
        assert got["outcome"] == "unsure" and got["text"] == cf.update_unsure_text("明言大脑服务器太久没有回应")
        again = client.post("/api/customers/1/recheck",
                            json={"draft": draft, "original": cust["raw"], "sent": draft}, headers=h).json()
    assert again["kind"] == "already" and again["text"] == cf.already_saved_text("山东冠鲁")


def test_delete_lookup_history_and_recap():
    brain = testing.FakeBrain(customers=[dict(GUANLU)],
                              lookup=[{"customer_id": 9, "customer_name": "别家", "contact_name": "李工"}],
                              meetings={5: {"id": 5, "customer_id": 1, "status": "analyzed",
                                            "started_at": "2026-10-01 09:30:00", "visit_purpose": "送样"}})
    app = _app(brain)
    client, h = _logged_in(app)
    with client:
        note = client.get("/api/customers/lookup", params={"phone": "138 0000 0000", "own": 1}).json()
        assert note["note"] == "这个号码已是「别家」的联系人 李工"
        assert client.get("/api/customers/lookup", params={"phone": "123"}).json() == {"note": ""}
        hist = client.get("/api/customers/1/history").json()
        assert hist["rows"][0]["line"].startswith("2026-10-01 09:30 · 送样")
        recap = client.get("/api/customers/1/recap").json()
        assert recap["header"] == "按最近 1 场已复盘的记录整理"
        gone = client.post("/api/customers/1/delete", json={"name": "山东冠鲁"}, headers=h).json()
        assert gone["text"] == "已删除「山东冠鲁」。"
    assert brain.customers == []


# ════════════════════════════════════════════════════════════════════ 会话记录


def _meeting(mid, **kw):
    base = {"id": mid, "status": "analyzed", "mode": "realtime", "share_state": "private", "has_audio": True,
            "started_at": "2026-10-20 10:00:00", "ended_at": "2026-10-20 10:30:00", "customer_id": 1,
            "customer_name": "山东冠鲁", "title": "送样谈价", "audio_sha256": "ab" * 32}
    base.update(kw)
    return base


def test_meeting_cards_and_detail_use_the_shared_wording():
    brain = testing.FakeBrain(meetings={5: _meeting(5), 6: _meeting(6, status="stopped", title="",
                                                                      started_at="2026-10-21 08:00:00")})
    app = _app(brain)
    client, _h = _logged_in(app)
    with client:
        got = client.get("/api/meetings").json()
        assert [c["id"] for c in got["cards"]] == [6, 5]
        stopped, done = got["cards"]
        from bll.brain.present import status_label

        assert stopped["chip"]["text"] == status_label("stopped", "private", "realtime")
        assert stopped["bar"]["play"] is False and done["bar"]["play"] is True
        assert done["bar"]["text"] == "录音时长：约 30 分 0 秒"
        assert done["open"] == "查看解析" and "送样谈价" in done["hay"]
        detail = client.get("/api/meetings/5").json()
        assert [t["key"] for t in detail["tabs"]] == ["review", "outline", "attachments"]
        assert detail["actions"]["rerun"] == {"show": True, "enabled": True}
        assert detail["sub"].startswith("山东冠鲁")
        filtered = client.get("/api/meetings", params={"customer_id": 9, "customer_name": "别家"}).json()
        assert filtered["cards"] == [] and filtered["empty"] == mf.filter_empty(9, "别家")
        assert filtered["filter_note"] == "只看「别家」"
        gone = client.get("/api/meetings/99")
        assert gone.status_code == 404 and gone.json()["detail"] == mf.DETAIL_GONE_TEXT


def test_meetings_meta_hands_the_page_the_desktop_sentences():
    """浏览器上那几句（打开一场时、加载更多时、挑客户时、本场信息改一样时、选录音类型那一行）与电脑版同一份：
    样子里的空位由浏览器填，填出来要和电脑版那句逐字一样。"""
    brain = testing.FakeBrain(meetings={5: _meeting(5)})
    app = _app(brain)
    client, _h = _logged_in(app)
    with client:
        meta = client.get("/api/meetings/meta").json()
        listed = client.get("/api/meetings", params={"limit": 1}).json()
    said = meta["said"]
    assert said["detail_loading"].format(mid=5) == "正在取记录 #5……"
    assert said["team_detail_loading"].format(mid=7) == "正在取共享记录 #7……"
    assert said["more_busy"] == mf.MORE_BUSY == "正在加载……"
    assert said["pick_loading"] == mv.PICK_LOADING and said["team_not_admin"] == mf.TEAM_NOT_ADMIN
    assert said["upload_kind_note"].format(name="a.m4a") == mf.upload_kind_note("C:/录音/a.m4a") == "文件：a.m4a"
    assert meta["patch_busy"] == {f: mf.patch_busy(f) for f in ("customer", "contact", "purpose", "kind")}
    assert meta["patch_busy"]["purpose"] == "正在保存目的……"
    assert listed["more_text"] == (mf.more_text(listed["total"]) if listed["has_more"] else "")
    assert mf.more_text(6) == "加载更多（共 6 场）" and mf.more_text(None) == "加载更多"


def test_a_stopped_meeting_cannot_be_played_and_an_analyzed_one_streams_with_range():
    brain = testing.FakeBrain(meetings={5: _meeting(5), 6: _meeting(6, status="stopped")})
    app = _app(brain)
    client, _h = _logged_in(app)
    with client:
        blocked = client.get("/api/meetings/6/audio")
        assert blocked.status_code == 409 and blocked.json()["detail"] == mv.PLAY_BLOCKED_STOPPED + "。"
        assert not any(p.endswith("/6/audio") for _m, p, _t in brain.calls), "录音超时已停的场一个下载请求都不发"
        whole = client.get("/api/meetings/5/audio")
        assert whole.status_code == 200 and whole.content == brain.audio
        assert whole.headers["content-disposition"].startswith("inline")
        part = client.get("/api/meetings/5/audio", headers={"Range": "bytes=0-9"})
        assert part.status_code == 206 and part.content == brain.audio[:10]


def test_attachments_only_download_whitelisted_types_and_never_inline():
    brain = testing.FakeBrain(
        meetings={5: _meeting(5)},
        attachments={5: [{"id": 7, "filename": "报价.pdf", "kind": "pdf", "size_bytes": 4},
                         {"id": 8, "filename": "说明.vbs", "kind": "other"}]},
        files={7: (b"%PDF", "application/pdf"), 8: (b"MsgBox", "text/vbscript")})
    app = _app(brain)
    client, _h = _logged_in(app)
    with client:
        rows = client.get("/api/meetings/5/attachments").json()["rows"]
        assert [r["name"] for r in rows] == ["报价.pdf", "说明.vbs"]
        ok = client.get("/api/meetings/5/attachments/7/file")
        assert ok.status_code == 200 and ok.content == b"%PDF"
        assert ok.headers["content-disposition"].startswith("attachment")
        assert ok.headers["x-content-type-options"] == "nosniff"
        bad = client.get("/api/meetings/5/attachments/8/file")
        assert bad.status_code == 502 and bad.json()["detail"].startswith(mf.ATTACHMENT_FAILED)


def test_rerun_timeout_holds_the_meeting_and_a_second_click_sends_nothing():
    brain = testing.FakeBrain(meetings={5: _meeting(5)}, rerun="timeout")
    app = _app(brain)
    client, h = _logged_in(app)
    with client:
        assert client.get("/api/meetings/5/rerun_check").json() == {"ok": True, "text": ""}
        started = client.post("/api/meetings/5/rerun", headers=h).json()
        job = _wait_job(app, started["job_id"])
        assert job.result == {"ok": False, "text": mf.RERUN_UNSURE, "tone": "warn", "unsure": True}
        assert client.get("/api/meetings/5/rerun_check").json() == {"ok": False, "text": mf.RERUN_MAYBE_RUNNING}
        debriefs = sum(1 for _m, p, _t in brain.calls if p.endswith("/debrief"))
        again = client.post("/api/meetings/5/rerun", headers=h).json()
        assert again == {"job_id": "", "text": mf.RERUN_MAYBE_RUNNING}
        assert sum(1 for _m, p, _t in brain.calls if p.endswith("/debrief")) == debriefs
        detail = client.get("/api/meetings/5").json()
        assert detail["actions"]["rerun"]["enabled"] is False
        # 读回来的状态变了（服务器那一轮跑完、失败了）：放开
        brain.meetings[5]["status"] = "failed"
        brain.segments[5] = [{"seq": 0, "text": "你好"}]
        assert client.get("/api/meetings/5/rerun_check").json()["ok"] is True


def test_rerun_result_failed_is_a_failure_and_no_transcript_is_refused():
    brain = testing.FakeBrain(meetings={5: _meeting(5), 6: _meeting(6, status="failed")}, rerun="failed")
    app = _app(brain)
    client, h = _logged_in(app)
    with client:
        started = client.post("/api/meetings/5/rerun", headers=h).json()
        job = _wait_job(app, started["job_id"])
        assert job.result["text"] == mf.RERUN_FAILED_PREFIX + "模型没回话" and job.result["ok"] is False
        assert client.get("/api/meetings/6/rerun_check").json() == {"ok": False, "text": mf.RERUN_NO_TRANSCRIPT}
        note = _meeting(8, mode="note")
        brain.meetings[8] = note
        assert client.get("/api/meetings/8/rerun_check").json()["text"] == mf.RERUN_NOTE_NOT_READY


def test_finish_asks_for_stopped_and_not_for_imported():
    brain = testing.FakeBrain(meetings={6: _meeting(6, status="stopped"),
                                        7: _meeting(7, status="recording", mode="imported"),
                                        8: _meeting(8, status="stopped", has_audio=False)})
    app = _app(brain)
    client, h = _logged_in(app)
    with client:
        assert client.get("/api/meetings/6/finish_check").json() == {"ok": True, "text": "", "confirm": True}
        assert client.get("/api/meetings/7/finish_check").json() == {"ok": True, "text": "", "confirm": False}
        assert client.get("/api/meetings/8/finish_check").json()["text"] == mf.FINISH_NO_AUDIO_TEXT
        started = client.post("/api/meetings/6/finish", headers=h).json()
        job = _wait_job(app, started["job_id"])
    assert job.result == {"ok": True, "text": mf.FINISH_DONE, "tone": "info"}
    assert brain.meetings[6]["status"] == "transcribing"


def test_info_share_minutes_todo_and_delete():
    m = _meeting(5, cards=[{"id": 31, "kind": "todo", "title": "寄样品", "resolved": False}])
    brain = testing.FakeBrain(meetings={5: m}, minutes={5: "## 纪要\n- **报价** 已发"})
    app = _app(brain)
    client, h = _logged_in(app)
    with client:
        got = client.post("/api/meetings/5/info", json={"field": "purpose", "value": "送样"}, headers=h).json()
        assert got["text"] == "目的已改成「送样」。" and brain.meetings[5]["visit_purpose"] == "送样"
        cleared = client.post("/api/meetings/5/info", json={"field": "kind", "value": None}, headers=h).json()
        assert cleared["text"] == "对话性质已清除。"
        shared = client.post("/api/meetings/5/share", headers=h).json()
        assert shared["text"] == mf.SHARED_TEXT and brain.meetings[5]["share_state"] == "shared"
        mins = client.get("/api/meetings/5/minutes").json()
        assert mins["ok"] is True and "**" not in mins["text"] and mins["said"] == mf.MINUTES_COPIED_TEXT
        tick = client.put("/api/meetings/5/cards/31", json={"resolved": True}, headers=h).json()
        assert tick == {"id": 31, "done": True}
        gone = client.post("/api/meetings/5/delete", headers=h).json()
        assert gone["text"] == mf.DELETED_TEXT and 5 not in brain.meetings


# ── 上传录音


def _uploads_left(app) -> list:
    from bll.config import data_path

    folder = Path(data_path("web", "uploads"))
    return [p for p in folder.rglob("*") if p.is_file()] if folder.is_dir() else []


def test_upload_precheck_says_too_large_and_unknown_format_without_sending():
    app = _app()
    client, h = _logged_in(app)
    with client:
        big = client.post("/api/meetings/upload/precheck",
                          json={"size": 10 ** 12, "head": base64.b64encode(WAV[:16]).decode()}, headers=h).json()
        assert big["ok"] is False and big["text"].startswith(mf.UPLOAD_CANT_PREFIX + "这个录音文件有")
        odd = client.post("/api/meetings/upload/precheck",
                          json={"size": 100, "head": base64.b64encode(b"hello world!!!!!").decode()}, headers=h).json()
        from bll.brain.audio_sniff import UNKNOWN_FORMAT_MSG

        assert odd == {"ok": False, "text": mf.UPLOAD_CANT_PREFIX + UNKNOWN_FORMAT_MSG}
        fine = client.post("/api/meetings/upload/precheck",
                           json={"size": len(WAV), "head": base64.b64encode(WAV[:16]).decode()}, headers=h).json()
        assert fine == {"ok": True, "text": ""}
        bad = client.post("/api/meetings/upload", params={"kind": "phone", "name": "a.txt"},
                          content=b"plain text here..", headers=h)
        assert bad.status_code == 400 and bad.json()["detail"].startswith(mf.UPLOAD_CANT_PREFIX)
    assert _uploads_left(app) == [], "没过预检的临时文件当场删掉"


def test_upload_succeeds_and_cleans_the_temp_file():
    brain = testing.FakeBrain()
    app = _app(brain)
    client, h = _logged_in(app)
    with client:
        started = client.post("/api/meetings/upload", params={"kind": "phone", "name": "通话.wav"},
                              content=WAV, headers=h).json()
        assert started["text"] == mf.UPLOAD_STARTED
        job = _wait_job(app, started["job_id"])
    assert job.result["ok"] is True and job.result["text"] == mf.UPLOAD_DONE
    mid = job.result["mid"]
    assert brain.meetings[mid]["has_audio"] is True and brain.meetings[mid]["status"] == "transcribing"
    assert brain.meetings[mid]["segment_kind"] == "phone"
    assert _uploads_left(app) == []


def test_upload_failure_says_where_the_record_went_and_stop_deletes_it():
    brain = testing.FakeBrain(upload_fail=True)
    app = _app(brain)
    client, h = _logged_in(app)
    with client:
        started = client.post("/api/meetings/upload", params={"kind": "in_person", "name": "a.wav"},
                              content=WAV, headers=h).json()
        job = _wait_job(app, started["job_id"])
        assert job.result["ok"] is False and job.result["text"].startswith(mf.UPLOAD_FAILED_PREFIX)
        assert job.result["cleanup"] == "deleted" and brain.meetings == {}
        # 传到一半按「停止」：那场记录删掉，说「已停止上传」
        brain.upload_fail = False

        def stop_now(_mid):
            client.post("/api/meetings/upload/stop", headers=h)

        brain.on_audio = stop_now
        started = client.post("/api/meetings/upload", params={"kind": "in_person", "name": "a.wav"},
                              content=WAV, headers=h).json()
        job = _wait_job(app, started["job_id"])
    assert job.state == "stopped"
    result = [e["data"] for e in job.events if e["event"] == "notice" and e["data"].get("kind") == "result"]
    assert result and result[-1]["ok"] is False and result[-1]["text"].startswith(mf.UPLOAD_STOPPED_PREFIX)
    assert brain.meetings == {}
    assert _uploads_left(app) == []


def test_only_one_upload_at_a_time_per_person():
    from web.server.routers import brain_pages

    app = _app()
    client, h = _logged_in(app)
    with client:
        with brain_pages._UPLOADS_LOCK:
            brain_pages._UPLOADS[OWNER] = brain_pages.UploadState(job_id="x")
        try:
            pre = client.post("/api/meetings/upload/precheck",
                              json={"size": len(WAV), "head": base64.b64encode(WAV[:16]).decode()}, headers=h).json()
            assert pre == {"ok": False, "text": mf.UPLOAD_ONE_AT_A_TIME}
            busy = client.post("/api/meetings/upload", params={"kind": "phone", "name": "a.wav"},
                               content=WAV, headers=h)
            assert busy.status_code == 409 and busy.json()["detail"] == mf.UPLOAD_ONE_AT_A_TIME
        finally:
            with brain_pages._UPLOADS_LOCK:
                brain_pages._UPLOADS.pop(OWNER, None)


# ── 团队共享


def test_team_view_is_admin_only_and_others_send_nothing():
    brain = testing.FakeBrain(archive=[{"meeting_id": 5, "title": "送样谈价", "customer_name": "山东冠鲁",
                                        "salesperson_username": "czzs", "summary_text": "**要点**一"}])
    app = _app(brain, users={"czzs": testing.FakeUser("pw"), "boss": testing.FakeUser("pw", membership="admin")})
    client, _h = _logged_in(app)
    with client:
        denied = client.get("/api/archive")
        assert denied.status_code == 403 and denied.json()["detail"] == mf.TEAM_NOT_ADMIN
    assert not any("/archive/" in p for _m, p, _t in brain.calls)
    boss, _h = _logged_in(app, "boss")
    with boss:
        got = boss.get("/api/archive").json()
        assert [c["id"] for c in got["cards"]] == [5] and got["cards"][0]["open"] == mv.OPEN_SUMMARY
        detail = boss.get("/api/archive/5").json()
    assert detail["summary"] == "要点一" and detail["can_copy"] is True


def test_client_minutes_and_ppt_follow_the_phone_v030():
    """2026-11-16 跟手机 v0.30（明之言对客演示准备）：复制对客纪要、汇报 PPT（没生成过先生成、生成过不再花一次）。"""
    from bll.brain import meeting_view as mv

    brain = testing.FakeBrain(meetings={5: _meeting(5), 6: _meeting(6)},
                              client_minutes={5: "# 沟通纪要\n\n## 本次沟通\n\n谈了**报价**。"})
    app = _app(brain)
    client, _h = _logged_in(app)
    with client:
        meta = client.get("/api/meetings/meta").json()
        assert meta["names"]["client_minutes"] == mv.CLIENT_MINUTES_LABEL and meta["names"]["ppt"] == mv.PPT_LABEL
        body = client.get("/api/meetings/5").json()
        detail = body.get("detail", body)
        assert detail["actions"]["client_minutes"] == {"show": True, "enabled": True}
        got = client.get("/api/meetings/5/client_minutes").json()
        assert got["ok"] is True and "**" not in got["text"] and got["said"] == mv.CLIENT_MINUTES_COPIED_TEXT
        old = client.get("/api/meetings/6/client_minutes")
        # `_fail` 的口径：明言大脑那边不是 401 / 404 的一律 502，话 = 开头 + 服务端原话
        assert old.status_code == 502 and old.json()["detail"].startswith("对客纪要没取回来：")
        assert "还没有对客纪要" in old.json()["detail"]
        ppt = client.get("/api/meetings/5/ppt")
        assert ppt.status_code == 200 and ppt.content.startswith(b"PK")
        assert "attachment" in ppt.headers["content-disposition"]
        assert 5 in brain.ppt_plans
