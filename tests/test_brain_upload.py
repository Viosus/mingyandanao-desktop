# -*- coding: utf-8 -*-
"""从电脑上传一段录音：预检零请求、建场 → 上传 → 提交、失败时三路收拾（2026-09-27 第二轮 S7 / P8b）。

全用假客户端记调用顺序与参数，**一次网都不打**（要走真 BrainClient 的几条用 `httpx.MockTransport`）。
服务器的行为对着 `D:\\明之言明言大脑（销售用app）\\server\\routers\\meetings.py`（v0.12.1）核过：
导入件整份只发 seq 0、同 seq 重传原子覆盖；超时发生在请求体发完之后时服务器其实已经收下了录音
（所以失败先重读 has_audio 再决定删不删）；已共享的场 DELETE 回 409；删掉 / 看不见的场一律 404；
时长闸门从建场那一刻计时，超了把这场置 stopped 并回 400「这场录音已超过 N 小时……」。
第二轮 S7 复核（2026-09-27）补的：停在请求体发完之后要作废、重读失败不删、删时 404 算已不在、
建场回话丢了按 `maybe_sent` 提醒、文件在上传途中变了与库里漏出来的异常也要收拾那一场、预检的上限边界。
复核二（同日）：按了停时录音到没到分三种说——没读完说「空的」、读文件那一层整份交出去了（进度走满）
只说「服务器收没收全说不准」、确实知道到了（上传回了 ok / 重读看见有录音）才说「传完了」（#101）。
四次复核（同日 fresh-eyes）：录音已经在服务器上（kept）或到没到说不准（unsure）时摘掉通用的「请稍后重试」
（照它重传就是两份），提交那一下可能已经到了（`maybe_sent`）换成先刷新看状态的那句。
"""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from bll.brain import errors, upload
from bll.brain.audio_sniff import UNKNOWN_FORMAT_MSG
from bll.brain.client import BrainClient
from bll.brain.errors import BrainError
from bll.brain.models import MeetingDetail
from bll.brain.settings import settings_from
from tests.every_row import every_row

_WAV_HEAD = b"RIFF\x24\x08\x00\x00WAVEfmt "


def _wav(tmp_path: Path, size: int = 4096, name: str = "录音.wav") -> Path:
    p = tmp_path / name
    p.write_bytes(_WAV_HEAD + b"\x00" * (size - len(_WAV_HEAD)))
    return p


class FakeClient:
    """记下每一次调用（名字、位置参数、关键字参数）；想让哪一步失败就给哪一步塞个错。"""

    def __init__(self, *, create_error=None, upload_error=None, finish_error=None,
                 get_error=None, delete_error=None, has_audio_after=False, max_bytes=200000000,
                 status_after="recording", on_upload=None, on_get=None):
        self.calls = []
        self.kwargs = {}
        self.create_error = create_error
        self.upload_error = upload_error
        self.finish_error = finish_error
        self.get_error = get_error
        self.delete_error = delete_error
        self.has_audio_after = has_audio_after
        self.status_after = status_after
        #: 上传 / 重读那一刻要做的事（造「人这时按了停」）
        self.on_upload = on_upload
        self.on_get = on_get
        self.settings = settings_from({"upload": {"max_bytes": max_bytes}})

    def _log(self, name, *args, **kw):
        self.calls.append(name)
        self.kwargs.setdefault(name, []).append((args, kw))

    def create_meeting(self, **kw):
        self._log("create_meeting", **kw)
        if self.create_error is not None:
            raise self.create_error
        return MeetingDetail.from_api({"id": 90, "mode": kw.get("mode"), "status": "recording",
                                       "segment_kind": kw.get("segment_kind"),
                                       "share_state": "private", "has_audio": False})

    def upload_audio(self, mid, path, *, chunk_seq=0, cancel=None, progress=None):
        self._log("upload_audio", mid, path, chunk_seq=chunk_seq)
        if self.on_upload is not None:
            self.on_upload()
        if self.upload_error is not None:
            raise self.upload_error
        if progress is not None:
            progress("正在上传录音（4.1 KB / 4.1 KB）")
        return {"ok": True, "received_chunks": 1, "share_state": "private"}

    def get_meeting(self, mid, *, timeout=None):
        self._log("get_meeting", mid, timeout=timeout)
        if self.on_get is not None:
            self.on_get()
        if self.get_error is not None:
            raise self.get_error
        return MeetingDetail.from_api({"id": mid, "status": self.status_after,
                                       "has_audio": self.has_audio_after})

    def delete_meeting(self, mid, *, timeout=None):
        self._log("delete_meeting", mid, timeout=timeout)
        if self.delete_error is not None:
            raise self.delete_error

    def finish_meeting(self, mid):
        self._log("finish_meeting", mid)
        if self.finish_error is not None:
            raise self.finish_error
        return "transcribing"


# ── 预检：一次请求都不发 ──────────────────────────────────────────────────────

def test_precheck_makes_no_request_for_each_of_the_four_reasons(tmp_path) -> None:
    empty = tmp_path / "空.wav"
    empty.write_bytes(b"")
    text = tmp_path / "伪装成录音.mp3"
    text.write_text("这不是录音，只是改了后缀的一段文字", encoding="utf-8")
    big = _wav(tmp_path, 5000, "大.wav")
    cases = [
        (tmp_path / "不在了.wav", upload.FILE_MISSING_MSG, None),
        (tmp_path, upload.FILE_MISSING_MSG, None),                  # 是个目录
        ("", upload.FILE_MISSING_MSG, None),
        (empty, upload.FILE_EMPTY_MSG, None),
        (big, upload.too_large_msg(5000, 4000), 4000),
        (text, UNKNOWN_FORMAT_MSG, None),
    ]
    for path, want, limit in cases:
        fake = FakeClient()
        assert upload.precheck_reason(path, max_bytes=limit) == want, path
        with pytest.raises(BrainError) as ei:
            upload.import_recording(fake, path, max_bytes=limit)
        assert (ei.value.kind, ei.value.message) == ("invalid", want), path
        assert fake.calls == [], path
        assert not isinstance(ei.value, upload.UploadFailed)       # 服务器上什么都没留


def test_too_large_is_refused_before_any_request_using_the_configured_limit(tmp_path) -> None:
    """不给 max_bytes 时用客户端那份配置（upload.max_bytes，十进制字节）。"""
    wav = _wav(tmp_path, 3000)
    fake = FakeClient(max_bytes=2000)
    with pytest.raises(BrainError) as ei:
        upload.import_recording(fake, wav)
    assert ei.value.message == "这个录音文件有 3 KB，超过单次上传上限 2 KB。"
    assert fake.calls == []


def test_too_large_message_uses_decimal_sizes_and_never_says_equal_numbers() -> None:
    assert upload.too_large_msg(250_000_000, 200_000_000) == \
        "这个录音文件有 250 MB，超过单次上传上限 200 MB。"
    # 只超了一点、按 MB 写出来一模一样：改写字节数，不说「有 200 MB，超过上限 200 MB」
    assert upload.too_large_msg(200_000_001, 200_000_000) == \
        "这个录音文件有 200000001 字节，超过单次上传上限 200000000 字节。"


def test_a_file_the_server_would_accept_passes_whatever_its_suffix(tmp_path) -> None:
    three_gp = tmp_path / "通话录音.3gp"
    three_gp.write_bytes(b"\x00\x00\x00\x18ftyp3gp4" + b"\x00" * 100)
    assert upload.precheck_reason(three_gp, max_bytes=200000000) == ""
    renamed = _wav(tmp_path, 200, "录音.dat")
    assert upload.precheck_reason(renamed, max_bytes=None) == ""


# ── 顺序 ───────────────────────────────────────────────────────────────────

def test_order_is_create_upload_finish(tmp_path) -> None:
    wav = _wav(tmp_path)
    fake = FakeClient()
    seen = []
    said = []

    def on_created(mid):
        seen.append((mid, list(fake.calls)))

    mid = upload.import_recording(fake, wav, segment_kind="phone", on_created=on_created,
                                  progress=said.append)
    assert mid == 90
    assert fake.calls == ["create_meeting", "upload_audio", "finish_meeting"]
    assert fake.kwargs["create_meeting"][0][1] == {"mode": "imported", "segment_kind": "phone",
                                                  "customer_id": None}
    args, kw = fake.kwargs["upload_audio"][0]
    assert args == (90, wav) and kw == {"chunk_seq": 0}         # 整份只发 seq 0
    assert seen == [(90, ["create_meeting"])]                   # 建好之后、上传之前告诉页面
    assert said == ["正在上传录音（4.1 KB / 4.1 KB）"]


def test_customer_id_is_only_sent_when_given(tmp_path) -> None:
    fake = FakeClient()
    upload.import_recording(fake, _wav(tmp_path), customer_id=3)
    assert fake.kwargs["create_meeting"][0][1]["customer_id"] == 3


def test_create_failure_leaves_nothing_to_clean(tmp_path) -> None:
    fake = FakeClient(create_error=BrainError("forbidden", "这个账号没有权限做这件事。", status=403))
    with pytest.raises(upload.UploadFailed) as ei:
        upload.import_recording(fake, _wav(tmp_path))
    err = ei.value
    assert (err.kind, err.message, err.cleanup, err.meeting_id) == \
        ("forbidden", "这个账号没有权限做这件事。", "none", None)
    assert fake.calls == ["create_meeting"]


def test_create_timeout_says_an_empty_record_may_exist(tmp_path) -> None:
    fake = FakeClient(create_error=BrainError("timeout", errors.TIMEOUT_MSG))
    with pytest.raises(upload.UploadFailed) as ei:
        upload.import_recording(fake, _wav(tmp_path))
    assert ei.value.message == f"{errors.TIMEOUT_MSG} {upload.CREATE_UNSURE_TAIL}"
    assert ei.value.kind == "timeout" and ei.value.cleanup == "none"


# ── 上传失败：三路收拾 ─────────────────────────────────────────────────────────

_TOO_BIG = BrainError("invalid", "这段录音超过单次上传上限 200 MB，请把录音切成更小的片段分次上传",
                      status=400, detail="这段录音超过单次上传上限 200 MB，请把录音切成更小的片段分次上传")


def test_upload_failure_without_audio_deletes_the_empty_record(tmp_path) -> None:
    fake = FakeClient(upload_error=_TOO_BIG, has_audio_after=False)
    with pytest.raises(upload.UploadFailed) as ei:
        upload.import_recording(fake, _wav(tmp_path))
    err = ei.value
    assert fake.calls == ["create_meeting", "upload_audio", "get_meeting", "delete_meeting"]
    assert err.message == f"{_TOO_BIG.message} {upload.CLEANED_DELETED}"
    assert (err.kind, err.status, err.cleanup, err.meeting_id) == ("invalid", 400, "deleted", 90)
    assert err.cleanup_note == upload.CLEANED_DELETED
    # 清理那两步都只等 10 秒（退出时也走这一步）
    assert fake.kwargs["get_meeting"][0] == ((90,), {"timeout": 10})
    assert fake.kwargs["delete_meeting"][0] == ((90,), {"timeout": 10})
    assert upload.CLEANUP_TIMEOUT_S == 10


def test_upload_failure_whose_audio_arrived_is_kept_and_finished(tmp_path) -> None:
    """超时发生在请求体发完之后：服务器其实已经收下了。照「失败就删」会把一段好录音删掉。"""
    fake = FakeClient(upload_error=BrainError("timeout", errors.TIMEOUT_MSG), has_audio_after=True)
    said = []
    mid = upload.import_recording(fake, _wav(tmp_path), progress=said.append)
    assert mid == 90
    assert fake.calls == ["create_meeting", "upload_audio", "get_meeting", "finish_meeting"]
    assert "delete_meeting" not in fake.calls
    assert said[-1] == upload.KEPT_AUDIO_ARRIVED.format(mid=90)


def test_audio_arrived_but_finish_fails_keeps_the_record(tmp_path) -> None:
    fake = FakeClient(upload_error=BrainError("timeout", errors.TIMEOUT_MSG), has_audio_after=True,
                      finish_error=BrainError("offline", errors.offline_msg("106.15.230.133")))
    with pytest.raises(upload.UploadFailed) as ei:
        upload.import_recording(fake, _wav(tmp_path))
    err = ei.value
    assert "delete_meeting" not in fake.calls
    assert err.cleanup == "kept" and err.kind == "offline" and err.meeting_id == 90
    assert err.message.endswith(upload.FINISH_FAILED_TAIL.format(mid=90))


def test_reread_failure_keeps_the_record_and_says_it_is_unsure(tmp_path) -> None:
    """复核 #27：重读本身失败时录音到没到说不准——这正是重读要分辨的那种情况。原先当「没有」删掉，
    服务器的 DELETE 连同也许已经到了的录音一起清掉，还说那是「空的」。"""
    fake = FakeClient(upload_error=BrainError("offline", errors.offline_msg("h")),
                      get_error=BrainError("timeout", errors.TIMEOUT_MSG))
    with pytest.raises(upload.UploadFailed) as ei:
        upload.import_recording(fake, _wav(tmp_path))
    err = ei.value
    assert fake.calls == ["create_meeting", "upload_audio", "get_meeting"]
    assert "delete_meeting" not in fake.calls and "finish_meeting" not in fake.calls
    assert err.kind == "offline" and err.cleanup == "left" and err.meeting_id == 90
    # 到没到说不准：记着 unsure，通用的「请检查网络后重试」摘掉（照它重传可能就是两份，四次复核 fresh-eyes）
    assert err.unsure is True
    assert err.message == f"连不上明言大脑服务器（h）。 {upload.UNSURE_TAIL.format(mid=90)}"
    assert "#90" in err.message and "空的" not in err.message and "重试" not in err.message


def test_reread_that_finds_the_record_gone_does_not_delete_again(tmp_path) -> None:
    """复核 #30：上传途中这场在手机上被删了——重读 404，就不再发删除、也不说「留了一场空的记录」。"""
    gone = BrainError("not_found", "记录不存在", status=404, detail="记录不存在")
    fake = FakeClient(upload_error=gone, get_error=gone)
    with pytest.raises(upload.UploadFailed) as ei:
        upload.import_recording(fake, _wav(tmp_path))
    err = ei.value
    assert fake.calls == ["create_meeting", "upload_audio", "get_meeting"]
    assert err.cleanup == "deleted" and err.meeting_id == 90
    assert err.message == f"记录不存在 {upload.CLEANED_GONE}"
    assert "留了" not in err.message


def test_delete_failure_names_the_record_left_behind(tmp_path) -> None:
    fake = FakeClient(upload_error=_TOO_BIG,
                      delete_error=BrainError("conflict", "这场已经共享给运营了，先撤回共享再删",
                                              status=409))
    with pytest.raises(upload.UploadFailed) as ei:
        upload.import_recording(fake, _wav(tmp_path))
    err = ei.value
    assert err.cleanup == "left" and err.kind == "invalid"      # kind 保留原来那个错
    assert err.message == f"{_TOO_BIG.message} {upload.CLEANED_LEFT.format(mid=90)}"
    assert "#90" in err.message


def test_finish_failure_after_a_good_upload_keeps_the_meeting(tmp_path) -> None:
    fake = FakeClient(finish_error=BrainError("conflict", "这条记录已经结束了，不能重复结束", status=409))
    with pytest.raises(upload.UploadFailed) as ei:
        upload.import_recording(fake, _wav(tmp_path))
    err = ei.value
    assert fake.calls == ["create_meeting", "upload_audio", "finish_meeting"]
    assert "delete_meeting" not in fake.calls
    assert err.cleanup == "kept" and err.meeting_id == 90 and err.kind == "conflict"
    assert err.message == "这条记录已经结束了，不能重复结束 " + upload.FINISH_FAILED_TAIL.format(mid=90)


def test_cancel_deletes_without_rereading(tmp_path) -> None:
    fake = FakeClient(upload_error=BrainError("cancelled", errors.CANCELLED_MSG))
    with pytest.raises(upload.UploadFailed) as ei:
        upload.import_recording(fake, _wav(tmp_path))
    err = ei.value
    assert err.kind == "cancelled"
    assert "get_meeting" not in fake.calls and fake.calls[-1] == "delete_meeting"
    assert fake.kwargs["delete_meeting"][0] == ((90,), {"timeout": 10})
    assert err.message == f"{errors.CANCELLED_MSG} {upload.CLEANED_DELETED}"
    assert err.cleanup == "deleted"


def test_cancel_before_the_record_is_created_sends_nothing(tmp_path) -> None:
    fake = FakeClient()
    with pytest.raises(upload.UploadFailed) as ei:
        upload.import_recording(fake, _wav(tmp_path), cancel=lambda: True)
    assert (ei.value.kind, ei.value.message, ei.value.cleanup) == \
        ("cancelled", errors.CANCELLED_MSG, "none")
    assert fake.calls == []


def test_cancel_whose_delete_fails_says_what_is_left(tmp_path) -> None:
    fake = FakeClient(upload_error=BrainError("cancelled", errors.CANCELLED_MSG),
                      delete_error=BrainError("timeout", errors.TIMEOUT_MSG))
    with pytest.raises(upload.UploadFailed) as ei:
        upload.import_recording(fake, _wav(tmp_path))
    assert ei.value.kind == "cancelled" and ei.value.cleanup == "left"
    assert ei.value.message == f"{errors.CANCELLED_MSG} {upload.CLEANED_LEFT.format(mid=90)}"


def test_upload_failed_keeps_needs_login(tmp_path) -> None:
    """登录过期照样让页面摆「去登录」：UploadFailed 的 kind 是原来那个。"""
    fake = FakeClient(upload_error=BrainError("expired", errors.EXPIRED_MSG, status=401),
                      get_error=BrainError("expired", errors.EXPIRED_MSG, status=401),
                      delete_error=BrainError("expired", errors.EXPIRED_MSG, status=401))
    with pytest.raises(upload.UploadFailed) as ei:
        upload.import_recording(fake, _wav(tmp_path))
    assert ei.value.needs_login and ei.value.cleanup == "left"
    assert isinstance(ei.value, BrainError)


def test_a_broken_on_created_does_not_orphan_the_record(tmp_path) -> None:
    fake = FakeClient()

    def boom(_mid):
        raise RuntimeError("信号没发出去")

    assert upload.import_recording(fake, _wav(tmp_path), on_created=boom) == 90
    assert fake.calls == ["create_meeting", "upload_audio", "finish_meeting"]


# ── 第二轮 S7 复核（2026-09-27）────────────────────────────────────────────────

def test_precheck_boundary_equal_passes_one_over_is_refused(tmp_path) -> None:
    """复核 #35(a)：服务器的判据是 `written > limit`（routers/meetings.py::_save_chunk）——
    恰好等于上限的收、多一个字节的拒。本机预检得是同一条边界。"""
    at = _wav(tmp_path, 4000, "正好.wav")
    over = _wav(tmp_path, 4001, "多一个字节.wav")
    assert upload.precheck_reason(at, max_bytes=4000) == ""
    assert upload.precheck_reason(over, max_bytes=4000) == upload.too_large_msg(4001, 4000)


def test_stop_after_the_body_was_sent_voids_the_upload(tmp_path) -> None:
    """复核 #6 / #7 / #31 / #32：最后一块读完之后读文件那一层再没人问停不停，请求体还在往外发、
    服务器还在存盘，进度早已是「N MB / N MB」——人最容易在这时按停或退出。原先照样提交生成复盘，
    退出提示说的「这次上传作废」成了假话，照做就传出第二份。现在删掉那一场、不提交。"""
    stop = []
    fake = FakeClient(on_upload=lambda: stop.append(1))
    with pytest.raises(upload.UploadFailed) as ei:
        upload.import_recording(fake, _wav(tmp_path), cancel=lambda: bool(stop))
    err = ei.value
    assert fake.calls == ["create_meeting", "upload_audio", "delete_meeting"]
    assert "finish_meeting" not in fake.calls
    assert fake.kwargs["delete_meeting"][0] == ((90,), {"timeout": 10})
    assert (err.kind, err.cleanup, err.meeting_id) == ("cancelled", "deleted", 90)
    # 那场记录不是空的（录音已经到了），不说「空的」
    assert err.message == f"{errors.CANCELLED_MSG} {upload.CLEANED_DELETED_SENT}"
    assert err.cleanup_note == upload.CLEANED_DELETED_SENT and "空的" not in err.message


def test_stop_after_the_body_was_sent_whose_delete_fails_names_the_record(tmp_path) -> None:
    stop = []
    fake = FakeClient(on_upload=lambda: stop.append(1),
                      delete_error=BrainError("timeout", errors.TIMEOUT_MSG))
    with pytest.raises(upload.UploadFailed) as ei:
        upload.import_recording(fake, _wav(tmp_path), cancel=lambda: bool(stop))
    err = ei.value
    assert "finish_meeting" not in fake.calls
    assert (err.kind, err.cleanup) == ("cancelled", "left")
    assert err.message == f"{errors.CANCELLED_MSG} {upload.CLEANED_LEFT_SENT.format(mid=90)}"
    assert "#90" in err.message and "空的" not in err.message


def _meetings_server(*, on_audio=None, on_create=None):
    """一台假服务器（`httpx.MockTransport`）：记下每个请求的「方法 路径」，按路径回话。"""
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        path = req.url.path.replace("/sales", "", 1)
        calls.append(f"{req.method} {path}")
        if req.method == "POST" and path == "/api/meetings":
            if on_create is not None:
                return on_create(req)
            return httpx.Response(200, json={"id": 90, "mode": "imported", "status": "recording",
                                             "share_state": "private", "has_audio": False})
        if path.endswith("/audio"):
            req.read()
            if on_audio is not None:
                return on_audio(req)
            return httpx.Response(200, json={"ok": True, "received_chunks": 1,
                                             "share_state": "private"})
        if req.method == "GET":
            return httpx.Response(200, json={"id": 90, "status": "recording", "has_audio": False})
        if req.method == "DELETE":
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(200, json={"status": "transcribing"})

    client = BrainClient("http://106.15.230.133/sales", "a" * 48, settings_from({}), username="张三",
                         transport=httpx.MockTransport(handler))
    return client, calls


def test_stop_after_the_body_was_sent_voids_it_through_the_real_client(tmp_path) -> None:
    """同上，走真的 BrainClient：服务器读完整份请求体、人这时按了停、服务器回 ok。"""
    stop = []

    def audio(_req):
        stop.append(1)
        return httpx.Response(200, json={"ok": True, "received_chunks": 1, "share_state": "private"})

    client, calls = _meetings_server(on_audio=audio)
    with pytest.raises(upload.UploadFailed) as ei:
        upload.import_recording(client, _wav(tmp_path), cancel=lambda: bool(stop))
    assert calls == ["POST /api/meetings", "POST /api/meetings/90/audio", "DELETE /api/meetings/90"]
    assert (ei.value.kind, ei.value.cleanup) == ("cancelled", "deleted")


def test_stop_during_the_reread_does_not_submit(tmp_path) -> None:
    """上传报了超时、重读发现录音其实到了——可这几秒里人按了停（或正在退出）：照「停」的意思作废，不提交。"""
    stop = []
    fake = FakeClient(upload_error=BrainError("timeout", errors.TIMEOUT_MSG), has_audio_after=True,
                      on_get=lambda: stop.append(1))
    with pytest.raises(upload.UploadFailed) as ei:
        upload.import_recording(fake, _wav(tmp_path), cancel=lambda: bool(stop))
    assert fake.calls == ["create_meeting", "upload_audio", "get_meeting", "delete_meeting"]
    assert (ei.value.kind, ei.value.cleanup) == ("cancelled", "deleted")
    assert ei.value.message == f"{errors.CANCELLED_MSG} {upload.CLEANED_DELETED_SENT}"


def test_a_cancel_after_the_body_was_sent_does_not_call_the_record_empty(tmp_path) -> None:
    """人在等回话时按了停（客户端的守望线程把连接关了）：读文件那一层已经整份交出去，录音可能已经到了——
    不说「空的」；可也只是**可能**（复核二 #101）：交出去只是进了本机的发送缓冲，不说「传完了」。"""
    fake = FakeClient(upload_error=BrainError("cancelled", errors.CANCELLED_MSG, maybe_sent=True))
    with pytest.raises(upload.UploadFailed) as ei:
        upload.import_recording(fake, _wav(tmp_path))
    assert "get_meeting" not in fake.calls and fake.calls[-1] == "delete_meeting"
    assert ei.value.message == f"{errors.CANCELLED_MSG} {upload.CLEANED_DELETED_MAYBE}"
    assert ei.value.cleanup == "deleted"
    assert "空的" not in ei.value.message and "传完了" not in ei.value.message


def test_a_cancel_after_the_body_was_sent_whose_delete_fails_hedges_too(tmp_path) -> None:
    """同上，删没删成：点名那一场，同样不说「空的」、不说「传完了」。"""
    fake = FakeClient(upload_error=BrainError("cancelled", errors.CANCELLED_MSG, maybe_sent=True),
                      delete_error=BrainError("timeout", errors.TIMEOUT_MSG))
    with pytest.raises(upload.UploadFailed) as ei:
        upload.import_recording(fake, _wav(tmp_path))
    err = ei.value
    assert (err.kind, err.cleanup) == ("cancelled", "left")
    assert err.message == f"{errors.CANCELLED_MSG} {upload.CLEANED_LEFT_MAYBE.format(mid=90)}"
    assert "#90" in err.message and "空的" not in err.message and "传完了" not in err.message


class _StallAfterBody(httpx.BaseTransport):
    """服务器把请求体读完就不回话（最后几百 KB 还在路上、对方卡住），直到有人关连接池——那一刻进度早已
    是「N MB / N MB」，人正是这时觉得卡住了去按停。关连接池就当场报读失败，像真 socket 被关掉那样。"""

    def __init__(self, stop, *, limit: float = 5.0) -> None:
        import threading

        self.stop = stop
        self.limit = limit
        self.closed = threading.Event()
        self.calls = []

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.replace("/sales", "", 1)
        self.calls.append(f"{request.method} {path}")
        if request.method == "POST" and path == "/api/meetings":
            request.read()
            return httpx.Response(200, json={"id": 90, "mode": "imported", "status": "recording",
                                             "share_state": "private", "has_audio": False})
        if path.endswith("/audio"):
            for _chunk in request.stream:                   # 读文件那一层整份交出去了
                pass
            self.stop.set()                                 # 看着卡在 100%：人按了停
            if self.closed.wait(self.limit):
                raise httpx.ReadError("连接被关掉了", request=request)
            raise httpx.ReadTimeout("read timed out", request=request)
        if request.method == "DELETE":
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(200, json={"status": "transcribing"})

    def close(self) -> None:
        self.closed.set()


def test_a_stop_that_looks_stuck_at_full_progress_does_not_claim_the_audio_arrived(tmp_path) -> None:
    """复核二 #101，走真的 BrainClient：请求体整份交给了连接、服务器还没回话时按停，守望线程关掉连接。
    本机实测这时服务器可能只收到 16515349 / 16777493 字节——原先照样说「停的时候录音已经传完了」。
    现在说「进度走满了，但服务器收没收全说不准」；那一场照样删掉、不提交。"""
    import threading

    stop = threading.Event()
    transport = _StallAfterBody(stop)
    client = BrainClient("http://106.15.230.133/sales", "a" * 48, settings_from({}), username="张三",
                         transport=transport)
    from bll.brain.present import upload_progress_text

    said = []
    size = 200 * 1024
    with pytest.raises(upload.UploadFailed) as ei:
        upload.import_recording(client, _wav(tmp_path, size), cancel=stop.is_set,
                                progress=said.append)
    err = ei.value
    assert transport.closed.is_set()                        # 是守望线程关连接打断的，不是等超时
    assert transport.calls == ["POST /api/meetings", "POST /api/meetings/90/audio",
                               "DELETE /api/meetings/90"]
    assert (err.kind, err.cleanup, err.meeting_id) == ("cancelled", "deleted", 90)
    assert err.message == f"{errors.CANCELLED_MSG} {upload.CLEANED_DELETED_MAYBE}"
    assert "传完了" not in err.message and "空的" not in err.message
    assert said[-1] == upload_progress_text(size, size)     # 进度那一行确实已经走满


def test_delete_record_says_one_of_three_things_by_what_is_known_about_the_audio() -> None:
    """`_delete_record` 的三种说法；认不出的 `audio` 按「说不准」说（不说成空的，也不说成到了）。"""
    cases = [(upload.AUDIO_EMPTY, upload.CLEANED_DELETED, upload.CLEANED_LEFT),
             (upload.AUDIO_MAYBE, upload.CLEANED_DELETED_MAYBE, upload.CLEANED_LEFT_MAYBE),
             (upload.AUDIO_ARRIVED, upload.CLEANED_DELETED_SENT, upload.CLEANED_LEFT_SENT),
             ("别的", upload.CLEANED_DELETED_MAYBE, upload.CLEANED_LEFT_MAYBE)]
    for audio, deleted, left in cases:
        assert upload._delete_record(FakeClient(), 90, audio=audio) == ("deleted", deleted)  # noqa: SLF001
        broken = FakeClient(delete_error=BrainError("timeout", errors.TIMEOUT_MSG))
        assert upload._delete_record(broken, 90, audio=audio) == \
            ("left", left.format(mid=90)), audio                                          # noqa: SLF001


_OVERRAN = "这场录音已超过 2 小时，已自动停止；请结束这场并生成复盘"


def test_the_servers_two_hour_gate_is_told_as_an_upload_that_took_too_long(tmp_path) -> None:
    """复核 #28：服务器的时长闸门从建场那一刻计时，弱网传一个大文件超过 2 小时就被当成录音超时拒收
    （400 + 这场置 stopped）。原话让人「结束这场并生成复盘」，而我们接着就把这场删了——换成桌面这边那句。"""
    fake = FakeClient(upload_error=BrainError("invalid", _OVERRAN, status=400, detail=_OVERRAN),
                      status_after="stopped", has_audio_after=False)
    with pytest.raises(upload.UploadFailed) as ei:
        upload.import_recording(fake, _wav(tmp_path))
    err = ei.value
    assert fake.calls == ["create_meeting", "upload_audio", "get_meeting", "delete_meeting"]
    assert err.cleanup == "deleted" and err.kind == "invalid" and err.status == 400
    assert err.message == (upload.UPLOAD_OVERRAN_MSG.format(limit="（2 小时）") + " "
                           + upload.CLEANED_DELETED)
    assert "请结束这场并生成复盘" not in err.message
    # 别的 400（场没被置 stopped）照旧原话透传
    fake2 = FakeClient(upload_error=_TOO_BIG)
    with pytest.raises(upload.UploadFailed) as ei:
        upload.import_recording(fake2, _wav(tmp_path))
    assert ei.value.message.startswith(_TOO_BIG.message)
    # 认不出小时数就不写数（不编）
    assert upload._overran_lead(BrainError("invalid", "超时了", status=400),       # noqa: SLF001
                                MeetingDetail.from_api({"id": 1, "status": "stopped"})) == \
        upload.UPLOAD_OVERRAN_MSG.format(limit="")


@every_row(("exc_type", "tail"), [
    (httpx.ReadError, True), (httpx.RemoteProtocolError, True), (httpx.ReadTimeout, True),
    (httpx.ConnectError, False), (httpx.ConnectTimeout, False)])
def test_a_lost_create_reply_warns_only_when_the_request_may_have_arrived(tmp_path, exc_type,
                                                                          tail) -> None:
    """复核 #29：建场的 INSERT 提交之后回话丢了（连接被重置 / 对方提前断开）也可能留下一场空记录——
    原先只看 kind 是不是 timeout，这两路一句都不提；反过来连接超时（根本没连上）又多说了这句。"""
    def create(req):
        raise exc_type("回话丢了", request=req)

    client, calls = _meetings_server(on_create=create)
    with pytest.raises(upload.UploadFailed) as ei:
        upload.import_recording(client, _wav(tmp_path))
    err = ei.value
    assert calls == ["POST /api/meetings"] and err.cleanup == "none" and err.meeting_id is None
    assert err.message.endswith(upload.CREATE_UNSURE_TAIL) is tail, err.message


def test_delete_404_means_the_record_is_already_gone(tmp_path) -> None:
    """复核 #30：删的时候服务器说这场已经不在了（手机上删掉了）——算删掉了，不说「留了一场空的记录 #N」。"""
    gone = BrainError("not_found", errors.NOT_FOUND_MSG, status=404)
    fake = FakeClient(upload_error=BrainError("offline", errors.offline_msg("h")), delete_error=gone)
    with pytest.raises(upload.UploadFailed) as ei:
        upload.import_recording(fake, _wav(tmp_path))
    assert ei.value.cleanup == "deleted" and ei.value.message.endswith(upload.CLEANED_GONE)
    assert "#90" not in ei.value.message
    # 停下来那条路也一样
    fake2 = FakeClient(upload_error=BrainError("cancelled", errors.CANCELLED_MSG), delete_error=gone)
    with pytest.raises(upload.UploadFailed) as ei:
        upload.import_recording(fake2, _wav(tmp_path))
    assert (ei.value.kind, ei.value.cleanup) == ("cancelled", "deleted")
    assert ei.value.message == f"{errors.CANCELLED_MSG} {upload.CLEANED_GONE}"


def test_a_file_that_grows_during_upload_still_cleans_up_the_record(tmp_path) -> None:
    """复核 #3：文件在上传途中变大（还在写），原先 h11 的异常冒到任务那一层，重读与删除都没跑，
    服务器上留一场「录音中」的空记录没人提。现在说人话，并照常收拾那一场。"""
    wav = _wav(tmp_path, 200 * 1024)
    grown = []

    def progress(_text):
        if not grown:
            with open(wav, "ab") as fh:
                fh.write(b"\x02" * 56)
            grown.append(1)

    client, calls = _meetings_server()
    with pytest.raises(upload.UploadFailed) as ei:
        upload.import_recording(client, wav, progress=progress)
    err = ei.value
    assert calls == ["POST /api/meetings", "GET /api/meetings/90", "DELETE /api/meetings/90"]
    assert (err.kind, err.cleanup, err.meeting_id) == ("disk", "deleted", 90)
    assert err.message == f"{errors.FILE_GREW_MSG} {upload.CLEANED_DELETED}"


def test_an_exception_that_is_not_a_brain_error_still_cleans_up(tmp_path) -> None:
    """兜底：上传那一步漏出不是 BrainError 的异常，也要重读、删掉那场空记录，并抛 UploadFailed。"""
    fake = FakeClient(upload_error=RuntimeError("Too much data for declared Content-Length"))
    with pytest.raises(upload.UploadFailed) as ei:
        upload.import_recording(fake, _wav(tmp_path))
    err = ei.value
    assert fake.calls == ["create_meeting", "upload_audio", "get_meeting", "delete_meeting"]
    assert (err.kind, err.cleanup) == ("bad_response", "deleted")
    assert err.message == f"{errors.BAD_RESPONSE_MSG} {upload.CLEANED_DELETED}"
    assert "Content-Length" not in err.message
    # 要停了的时候漏出来的：照「已停下来了」走，不重读
    stop = []
    fake2 = FakeClient(upload_error=RuntimeError("boom"), on_upload=lambda: stop.append(1))
    with pytest.raises(upload.UploadFailed) as ei:
        upload.import_recording(fake2, _wav(tmp_path), cancel=lambda: bool(stop))
    assert ei.value.kind == "cancelled" and "get_meeting" not in fake2.calls


def test_texts_are_plain_chinese() -> None:
    from tests.test_plain_text_ui import _offenders

    texts = [upload.FILE_MISSING_MSG, upload.FILE_EMPTY_MSG, upload.CLEANED_DELETED,
             upload.CLEANED_LEFT.format(mid=9), upload.KEPT_AUDIO_ARRIVED.format(mid=9),
             upload.FINISH_FAILED_TAIL.format(mid=9), upload.FINISH_UNSURE_TAIL.format(mid=9),
             upload.CREATE_UNSURE_TAIL,
             upload.too_large_msg(250_000_000, 200_000_000), errors.FILE_READ_MSG,
             upload.CLEANED_DELETED_SENT, upload.CLEANED_LEFT_SENT.format(mid=9),
             upload.CLEANED_DELETED_MAYBE, upload.CLEANED_LEFT_MAYBE.format(mid=9),
             upload.CLEANED_GONE, upload.UNSURE_TAIL.format(mid=9),
             upload.UPLOAD_OVERRAN_MSG.format(limit="（2 小时）"),
             upload.UPLOAD_OVERRAN_MSG.format(limit=""),
             errors.FILE_GREW_MSG, errors.FILE_SHRANK_MSG]
    assert _offenders([("上传", t) for t in texts]) == []
    for t in texts:
        assert "拜访" not in t


# ── 四次复核（2026-09-27 fresh-eyes）：录音已经在服务器上时，别让人照「请稍后重试」再传一份 ──────────────

def test_a_finish_failure_drops_the_generic_retry_and_says_what_to_do_instead(tmp_path) -> None:
    """录音已经传到服务器、提交生成复盘那一下没成（kept）：原先那句是「<提交的错>…请稍后重试。 录音已经传到服务器上了……」，
    人照「请稍后重试」把文件再传一遍，服务器上就是两场同样的录音、转写与复盘各跑两遍。现在通用的重试那半句摘掉，唯一的出路是
    收拾结果那句；提交那一下超时（请求可能已经到了，`maybe_sent`）换成先刷新看状态的那句，maybe_sent 跟着带出去。"""
    fake = FakeClient(finish_error=BrainError("server", errors.server_msg(502), status=502))
    with pytest.raises(upload.UploadFailed) as ei:
        upload.import_recording(fake, _wav(tmp_path))
    err = ei.value
    assert (err.cleanup, err.kind, err.status, err.maybe_sent) == ("kept", "server", 502, False)
    assert err.message == ("明言大脑服务器出错了（状态码 502）。 " + upload.FINISH_FAILED_TAIL.format(mid=90))
    assert "请稍后重试" not in err.message and "delete_meeting" not in fake.calls
    # 提交那一下超时：可能已经提交了
    fake2 = FakeClient(finish_error=BrainError("timeout", errors.TIMEOUT_MSG))
    with pytest.raises(upload.UploadFailed) as ei:
        upload.import_recording(fake2, _wav(tmp_path))
    err2 = ei.value
    assert (err2.cleanup, err2.kind, err2.maybe_sent) == ("kept", "timeout", True)
    assert err2.message == ("明言大脑服务器太久没有回应。 " + upload.FINISH_UNSURE_TAIL.format(mid=90))
    # 连接被重置（offline，但请求可能已经到了）：同样说不准；重读看见录音其实到了之后再提交没成，也是这一套
    reset = BrainError("offline", errors.offline_msg("h"), maybe_sent=True)
    fake3 = FakeClient(upload_error=BrainError("timeout", errors.TIMEOUT_MSG), has_audio_after=True,
                       finish_error=reset)
    with pytest.raises(upload.UploadFailed) as ei:
        upload.import_recording(fake3, _wav(tmp_path))
    err3 = ei.value
    assert (err3.cleanup, err3.maybe_sent) == ("kept", True)
    assert err3.message == ("连不上明言大脑服务器（h）。 " + upload.FINISH_UNSURE_TAIL.format(mid=90))
    # 没有重试那半句的原话（服务器 detail、要重新登录的那句）原样留着
    assert upload._no_retry("这条记录已经结束了，不能重复结束") == "这条记录已经结束了，不能重复结束"  # noqa: SLF001
    assert upload._no_retry(errors.EXPIRED_MSG) == errors.EXPIRED_MSG                            # noqa: SLF001
