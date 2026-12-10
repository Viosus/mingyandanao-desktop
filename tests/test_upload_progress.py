# -*- coding: utf-8 -*-
"""上传进度那条管道（2026-09-27 #13b 第一半）：从 `oss.put_object` 的分块，经 `blobs` / `importer`，
到 `activity/upload_tasks.UploadTask` 那根线程。

用户原话：「上传文件也有卡顿，要做系统性优化……上传的文件如果在上传中，给一个小的环形的进度条说明进度」。
锁住的东西：
- 大文件（≥ 1 MiB）给了回调才分块发：显式 Content-Length（不许变成 chunked）、Content-MD5 仍按整份算、
  对端拿到的字节一个不少、回调单调递增且最后一次恰是 (总, 总)；
- 小文件与没人要进度时发的还是从前那份 bytes（既有 MockTransport 用例读 `request.content`）；
- `get_object` 流式下载逐段报 (已收, 总)；
- `importer.import_paths(progress=)` 按整批的字节数报、带文件名、最后一次恰是 (总, 总)；
- `UploadTask`：`SYNC=True` 当场跑完同步发信号；`SYNC=False` 真的在别的线程上跑、`wait_all` 等得到它；
  job 抛了发 `failed`、中文；`run_import` 照页面上下文给关键字、进度接到 `progress_sink`、
  收尾清进度，并且对方不认 `progress` 时不硬塞。

零联网：OSS 全走 httpx.MockTransport；库是临时 sqlite。
"""

from __future__ import annotations

import base64
import hashlib
import math
import os
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bll.sources import importer  # noqa: E402
from bll.store import blobs, db as db_mod, oss  # noqa: E402
from tests import probes_shell as ps  # noqa: E402

_CFG = {
    "enabled": True,
    "endpoint": "oss-cn-beijing.aliyuncs.com",
    "bucket": "erpf-private-test",
    "access_key_id": "AK_TEST",
    "access_key_secret": "SK_TEST",
    "key_prefix": "erpf/blobs/",
}

_MIB = 1 << 20


def _client(handler) -> oss.OssClient:
    return oss.OssClient(oss.OssConfig.from_dict(_CFG), transport=httpx.MockTransport(handler))


def _monotonic(pairs) -> bool:
    values = [p[0] for p in pairs]
    return all(a <= b for a, b in zip(values, values[1:]))


# ================================================================ oss.put_object

def test_large_put_streams_with_content_length_md5_and_monotonic_progress():
    """≥ 1 MiB 且要进度：分块发、显式 Content-Length、MD5 仍是整份的、对端拿全、进度走到头。"""
    data = os.urandom(_MIB + 12345)
    seen: dict = {}
    reports: list = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = request.read()           # 流式请求体，handler 里得先读
        seen["headers"] = dict(request.headers)
        return httpx.Response(200)

    _client(handler).put_object("erpf/blobs/aa/big.bin", data,
                                progress=lambda sent, total: reports.append((sent, total)))

    assert seen["body"] == data
    assert seen["headers"]["content-length"] == str(len(data))
    assert "chunked" not in seen["headers"].get("transfer-encoding", "").lower()
    assert seen["headers"]["content-md5"] == base64.b64encode(hashlib.md5(data).digest()).decode()
    assert reports and _monotonic(reports)
    assert reports[-1] == (len(data), len(data))
    assert all(t == len(data) for _s, t in reports)
    assert len(reports) == math.ceil(len(data) / oss._CHUNK)          # noqa: SLF001


def test_streamed_put_signature_is_unchanged_by_streaming():
    """签名照旧按整份 MD5 手算得出——分块只改运输方式，不改 StringToSign。"""
    data = b"z" * (_MIB + 1)
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        request.read()
        seen.update(auth=request.headers["Authorization"], date=request.headers["Date"],
                    md5=request.headers["Content-MD5"], ctype=request.headers["Content-Type"])
        return httpx.Response(200)

    _client(handler).put_object("erpf/blobs/zz/z.txt", data, content_type="text/plain",
                                progress=lambda *_a: None)
    import hmac

    string_to_sign = "\n".join(["PUT", seen["md5"], "text/plain", seen["date"],
                                f"/{_CFG['bucket']}/erpf/blobs/zz/z.txt"])
    expect = base64.b64encode(hmac.new(b"SK_TEST", string_to_sign.encode(), hashlib.sha1).digest()).decode()
    assert seen["auth"] == f"OSS AK_TEST:{expect}"


def test_small_put_is_sent_as_plain_bytes_and_reports_once():
    """< 1 MiB：发的还是 bytes（handler 直接读 `request.content` 不用 read()），传成后回调一次 (总, 总)。"""
    data = b"small-file-bytes" * 100
    seen: dict = {}
    reports: list = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen["content"] = request.content       # 流式请求体在这里会抛 RequestNotRead
        seen["te"] = request.headers.get("transfer-encoding", "")
        return httpx.Response(200)

    _client(handler).put_object("erpf/blobs/ss/s.bin", data,
                                progress=lambda sent, total: reports.append((sent, total)))
    assert seen["content"] == data and seen["te"] == ""
    assert reports == [(len(data), len(data))]


def test_large_put_without_progress_is_still_plain_bytes():
    """没人要进度时大文件也一口气发出去——既有用例读 `request.content` 的路一个字不变。"""
    data = b"q" * (2 * _MIB)
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["content"] = request.content
        return httpx.Response(200)

    _client(handler).put_object("erpf/blobs/qq/q.bin", data)
    assert seen["content"] == data


def test_failed_small_put_reports_no_progress():
    """传失败了不许回调 (总, 总)——那会让圈走到头、看着像传成了。"""
    reports: list = []
    cli = _client(lambda r: httpx.Response(403))
    with pytest.raises(oss.OssUnavailable):
        cli.put_object("k", b"x", progress=lambda s, t: reports.append((s, t)))
    assert reports == []


# ================================================================ oss.get_object

def test_get_object_streams_and_reports_got_over_total():
    body = os.urandom(300 * 1024)
    reports: list = []
    got = _client(lambda r: httpx.Response(200, content=body)).get_object(
        "erpf/blobs/aa/x.bin", progress=lambda g, t: reports.append((g, t)))
    assert got == body
    assert reports and _monotonic(reports)
    assert reports[-1] == (len(body), len(body))
    assert all(t == len(body) for _g, t in reports)


def test_get_object_without_progress_and_non_200_keep_the_old_behaviour():
    body = b"plain"
    assert _client(lambda r: httpx.Response(200, content=body)).get_object("k") == body
    with pytest.raises(oss.OssUnavailable) as exc:
        _client(lambda r: httpx.Response(404)).get_object("k", progress=lambda *_a: None)
    assert "404" in str(exc.value) and "SK_TEST" not in str(exc.value)


def test_get_object_total_is_zero_when_no_content_length():
    """没有 Content-Length（chunked 回应）：总数报 0，调用方按「不知道多大」处理，字节照样拿全。"""
    body = b"c" * 5000

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=httpx.ByteStream(body))

    reports: list = []
    got = _client(handler).get_object("k", progress=lambda g, t: reports.append((g, t)))
    assert got == body and reports and all(t == 0 for _g, t in reports)


# ================================================================ blobs：只在给了回调时往下传

def _mem_db():
    import sqlite3

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    for name, ddl in db_mod._TABLES.items():        # noqa: SLF001
        conn.execute(ddl.format(name=name))
    db_mod._ensure_columns(conn)                    # noqa: SLF001
    return conn


def _add_file(conn, path: Path) -> int:
    sha = blobs.content_sha256(path)
    cur = conn.execute(
        "INSERT INTO files(order_id, sha256, src_path, archive_path, kind, parse_status,"
        " parsed_json, customer, oss_key) VALUES(NULL,?,?,?,?,'registered','{}','','')",
        (sha, str(path), "", "bin"))
    conn.commit()
    return int(cur.lastrowid)


def test_upload_file_passes_progress_down_and_skips_it_when_already_in_the_cloud(tmp_path):
    src = tmp_path / "大图纸.bin"
    src.write_bytes(os.urandom(_MIB + 7))
    conn = _mem_db()
    fid = _add_file(conn, src)
    reports: list = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "PUT":
            request.read()
        return httpx.Response(404 if request.method == "HEAD" else 200)

    ok, _said = blobs.upload_file(conn, fid, client=_client(handler),
                                  progress=lambda s, t: reports.append((s, t)))
    assert ok and reports and reports[-1] == (src.stat().st_size, src.stat().st_size)

    # 云上已有同键：不发 PUT，也**不回调**（没发过一个字节，报「传完了」是假话）
    conn.execute("UPDATE files SET oss_key = '' WHERE id = ?", (fid,))
    conn.commit()
    reports.clear()
    ok2, _ = blobs.upload_file(conn, fid, client=_client(lambda r: httpx.Response(200)),
                               progress=lambda s, t: reports.append((s, t)))
    assert ok2 and reports == []


def test_materialize_passes_progress_to_the_download(tmp_path):
    src = tmp_path / "料单.bin"
    src.write_bytes(b"cloud-copy-bytes")
    conn = _mem_db()
    fid = _add_file(conn, src)
    blobs.upload_file(conn, fid, client=_client(lambda r: httpx.Response(404 if r.method == "HEAD" else 200)))
    src.unlink()
    row = dict(conn.execute("SELECT * FROM files WHERE id=?", (fid,)).fetchone())
    reports: list = []
    path, said = blobs.ensure_local(conn, row, client=_client(lambda r: httpx.Response(200, content=b"cloud-copy-bytes")),
                                    progress=lambda g, t: reports.append((g, t)))
    assert path and Path(path).read_bytes() == b"cloud-copy-bytes" and "已从云端取回" in said
    assert reports and reports[-1] == (16, 16)


def test_materialize_without_progress_tolerates_fakes_that_do_not_know_it(tmp_path, monkeypatch):
    """几处既有用例把 `upload_file` / 客户端 `get_object` 换成不认 `progress` 的假件：不给回调时一律不传。"""
    src = tmp_path / "老件.bin"
    src.write_bytes(b"old")
    conn = _mem_db()
    fid = _add_file(conn, src)
    monkeypatch.setattr(blobs, "upload_file", lambda c, f, *, client=None: (False, "云存储没配好"))
    path, note = blobs.materialize(conn, {"id": fid})
    assert path == str(src) and "还没上云" in note


# ================================================================ importer.import_paths

@pytest.fixture
def conn(tmp_path, monkeypatch):
    # 数据盘根由 conftest 换成每条用例自己的空目录（2026-10-04 起只认 `bll.config._data_root`）
    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path / "archive")
    c = db_mod.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


@pytest.fixture
def cloud(monkeypatch) -> dict:
    store: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        key = request.url.path.lstrip("/")
        if request.method == "PUT":
            store[key] = request.read()
            return httpx.Response(200)
        if request.method == "HEAD":
            return httpx.Response(200 if key in store else 404)
        return httpx.Response(404)

    client = oss.OssClient(oss.OssConfig.from_dict(_CFG), transport=httpx.MockTransport(handler))
    monkeypatch.setattr(oss, "load_client", lambda *a, **k: client)
    return store


def test_import_paths_reports_per_file_with_names_and_ends_at_the_sum_of_sizes(conn, cloud, tmp_path):
    big = tmp_path / "大图纸.png"
    big.write_bytes(os.urandom(_MIB + 500))          # ≥ 1 MiB → 分块，中途会报几次
    small = tmp_path / "小图.png"
    small.write_bytes(b"\x89PNG small")
    total = big.stat().st_size + small.stat().st_size
    reports: list = []

    results, said, _parsed = importer.import_paths(
        conn, [str(big), str(small)], progress=lambda d, t, n: reports.append((d, t, n)))

    assert len(results) == 2 and all(r.ok and r.cloud_note == "" for r in results)
    assert len(cloud) == 2
    assert reports and _monotonic(reports)
    assert all(t == total for _d, t, _n in reports)
    assert reports[-1] == (total, total, small.name)
    assert {n for _d, _t, n in reports} == {big.name, small.name}
    # 大文件传到一半时报的是它自己的位置（不是 0 也不是整份）
    mid = [d for d, _t, n in reports if n == big.name and 0 < d < big.stat().st_size]
    assert mid, "分块上传的中途进度一次都没报"
    # 小文件那份的进度接在大文件之后（平移过了）
    assert all(d >= big.stat().st_size for d, _t, n in reports if n == small.name)


def test_import_paths_still_ends_at_total_when_nothing_is_uploaded(conn, tmp_path, monkeypatch):
    """云存储没配（不上云）与文件不存在（大小算 0）：进度照样走到头，圈不会卡在半路。"""
    monkeypatch.setattr(oss, "load_client", lambda *a, **k: None)
    f = tmp_path / "只登记.png"
    f.write_bytes(b"\x89PNG x")
    reports: list = []
    results, said, _ = importer.import_paths(
        conn, [str(f), str(tmp_path / "不存在.png")],
        progress=lambda d, t, n: reports.append((d, t, n)))
    size = f.stat().st_size
    assert reports[-1] == (size, size, "不存在.png")
    assert _monotonic(reports) and all(t == size for _d, t, _n in reports)
    assert "还没上云" in said and any("找不到文件" in r.message for r in results)


def test_import_paths_without_progress_is_unchanged(conn, cloud, tmp_path):
    f = tmp_path / "老路.png"
    f.write_bytes(b"\x89PNG old")
    results, said, parsed = importer.import_paths(conn, [str(f)])
    assert results[0].ok and len(cloud) == 1 and "已处理 1 份文件" in said


# ================================================================ UploadTask

@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _collect(task):
    got: dict = {"progress": [], "done": [], "failed": [], "finished": 0}
    task.progress.connect(lambda d, t, n, *_v: got["progress"].append((d, t, n)))
    task.done.connect(lambda payload, said, flag: got["done"].append((payload, said, flag)))
    task.failed.connect(lambda said: got["failed"].append(said))

    def _fin():
        got["finished"] += 1
    task.finished.connect(_fin)
    return got


def test_upload_task_sync_runs_inline_and_emits_in_order(app):
    """conftest 把 SYNC 钉成 True：`start()` 返回之前 progress → done → finished 都已经发过了。"""
    from activity import upload_tasks

    assert upload_tasks.SYNC is True
    seen: dict = {}

    def job(conn, report):
        seen["conn_ok"] = conn.execute("SELECT 1").fetchone()[0] == 1
        report(3, 10, "a.xls")
        report(10, 10, "a.xls")
        return (["r"], "已处理 1 份文件", True)

    task = upload_tasks.UploadTask(job, label="正在上传")
    got = _collect(task)
    task.start()
    assert seen["conn_ok"]
    assert got["progress"] == [(3, 10, "a.xls"), (10, 10, "a.xls")]
    assert got["done"] == [(["r"], "已处理 1 份文件", True)] and got["failed"] == []
    assert got["finished"] == 1
    assert upload_tasks.live_tasks() == []


def test_upload_task_sync_reports_a_raising_job_in_chinese(app):
    from activity import upload_tasks

    def job(conn, report):
        raise RuntimeError("boom")

    task = upload_tasks.UploadTask(job, label="上传")
    got = _collect(task)
    task.start()
    assert got["done"] == [] and len(got["failed"]) == 1
    assert "出错了" in got["failed"][0] and "boom" not in got["failed"][0]
    # 2026-09-28 铁律 12：只说结果，不接「请重试；若反复出现请联系管理员」
    assert got["failed"][0] == "上传时出错了。"
    assert got["finished"] == 1


def test_upload_task_threaded_runs_off_the_gui_thread_and_wait_all_joins(app, monkeypatch):
    from PySide6.QtCore import QEventLoop, QThread, QTimer

    from activity import upload_tasks

    monkeypatch.setattr(upload_tasks, "SYNC", False)
    seen: dict = {}

    def job(conn, report):
        seen["thread"] = QThread.currentThread()
        report(1, 2, "x")
        return ([], "线程上跑完了", False)

    task = upload_tasks.UploadTask(job, label="正在上传")
    got = _collect(task)
    loop = QEventLoop()
    task.finished.connect(loop.quit)
    guard = QTimer()
    guard.setSingleShot(True)
    guard.timeout.connect(loop.quit)
    guard.start(8000)
    task.start()
    assert task in upload_tasks._LIVE                              # noqa: SLF001
    loop.exec()
    assert upload_tasks.wait_all(3000) is True
    app.processEvents()
    assert seen["thread"] is not app.thread(), "job 跑在了界面线程上"
    assert got["done"] == [([], "线程上跑完了", False)] and got["progress"] == [(1, 2, "x")]
    assert got["finished"] == 1
    app.processEvents()
    assert upload_tasks.live_tasks() == []


def test_upload_task_unpacks_non_tuple_results(app):
    from activity import upload_tasks

    task = upload_tasks.UploadTask(lambda conn, report: 42)
    got = _collect(task)
    task.start()
    assert got["done"] == [(42, "", False)]


# ================================================================ run_import

class _Page:
    def __init__(self):
        self.sink: list = []
        self.cleared = 0
        self.progress_sink = lambda d, t, n, *_v: self.sink.append((d, t, n))

    def progress_done(self):
        self.cleared += 1


def test_run_import_mirrors_the_page_context_and_feeds_the_sink(app, monkeypatch):
    from activity import upload_tasks

    seen: dict = {}

    def fake_import(conn, paths, *, customer="", order_id=None, progress=None):
        seen.update(paths=list(paths), customer=customer, order_id=order_id)
        progress(5, 10, "料单.xls")
        progress(10, 10, "料单.xls")
        return [], f"已处理 {len(paths)} 份文件，已归到第 {order_id} 单名下。", True

    monkeypatch.setattr(importer, "import_paths", fake_import)
    page = _Page()
    outcome: list = []
    upload_tasks.run_import(page, ["D:/x/料单.xls"],
                            ctx={"customer": "河北金昌达", "order_id": 7, "order_no": "JX-7"},
                            label="正在上传",
                            on_done=lambda results, said, parsed: outcome.append((results, said, parsed)))
    # 订单号不再交给导入（2026-10-23：那句话按 order_id 说是哪一单，订单号可能是空的）
    assert seen == {"paths": ["D:/x/料单.xls"], "customer": "河北金昌达", "order_id": 7}
    assert page.sink == [(5, 10, "料单.xls"), (10, 10, "料单.xls")]
    assert page.cleared == 1
    assert outcome == [([], "已处理 1 份文件，已归到第 7 单名下。", True)]


def test_run_import_does_not_force_progress_on_a_stub_that_does_not_take_it(app, monkeypatch):
    """既有用例的 fake_import 不认 progress（test_check_cloud_folder_offscreen）：不硬塞，导入照跑。"""
    from activity import upload_tasks

    def fake_import(conn, paths, *, customer="", order_id=None):
        return [], "老式假件也跑完了", False

    monkeypatch.setattr(importer, "import_paths", fake_import)
    outcome: list = []
    upload_tasks.run_import(_Page(), ["a.xls"], ctx={"order_id": None}, label="上传",
                            on_done=lambda r, s, p: outcome.append(s))
    assert outcome == ["老式假件也跑完了"]


def test_run_import_hands_a_failure_to_on_done_instead_of_dropping_it(app, monkeypatch):
    from activity import upload_tasks

    def fake_import(conn, paths, **kw):
        raise RuntimeError("坏了")

    monkeypatch.setattr(importer, "import_paths", fake_import)
    page = _Page()
    outcome: list = []
    upload_tasks.run_import(page, ["a.xls"], ctx=None, label="正在上传",
                            on_done=lambda r, s, p: outcome.append((r, s, p)))
    assert len(outcome) == 1 and outcome[0][0] == [] and "出错了" in outcome[0][1]
    assert page.cleared == 1, "没跑成也要把进度圈清掉"


def test_run_import_with_the_real_importer_on_a_temp_db(app, monkeypatch, tmp_path, cloud):
    """整条管道：run_import → UploadTask（SYNC）→ importer.import_paths → blobs → oss（Mock）。

    临时库是 conftest 给的（`db.connect()` 不带路径时落到每条用例自己的沙箱库）；原先这里还换了一个
    `load_app_config`，里面那个 data_root 2026-10-04 起没人读（只认 `bll.config._data_root`），删了。"""
    from activity import upload_tasks

    f = tmp_path / "客户来的图.png"
    f.write_bytes(b"\x89PNG real")
    page = _Page()
    outcome: list = []
    upload_tasks.run_import(page, [str(f)], ctx={"customer": "某客户"}, label="正在上传",
                            on_done=lambda r, s, p: outcome.append((r, s, p)))
    assert len(cloud) == 1
    assert outcome and outcome[0][0][0].ok and "已归到「某客户」名下" in outcome[0][1]
    assert page.sink and page.sink[-1] == (f.stat().st_size, f.stat().st_size, f.name)
    assert page.cleared == 1
    c = db_mod.connect()                     # 就是 run_import 那一趟开的那个沙箱库
    try:
        assert c.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1
    finally:
        c.close()


# ================================================================ 三个页面接上线程（第二半，2026-09-27）
#
# 每一页一条：把 `SYNC` 翻回 False，用一个**会睡一会儿、会报进度**的假件顶掉 importer / blobs / stores，
# 验三件事——入口**当场返回**「已开始…」那句话（界面没被按住）、底栏的环形进度**真的看见了**字节进度、
# 跑完之后页面上出现的是**最终**那句话（结果没有静默丢掉）。收尾槽必须跑在界面线程上（`no_slot_errors`
# 兜住槽里抛的异常，另用 `notify_stage_changed` 记线程）。

def _pump_until_idle(app, timeout_ms: int = 8000) -> None:
    """转事件循环直到上传任务全停、排队的信号都送完（真线程那条路）。"""
    import time

    from PySide6.QtCore import QElapsedTimer

    from activity import upload_tasks

    timer = QElapsedTimer()
    timer.start()
    while upload_tasks.live_tasks() and timer.elapsed() < timeout_ms:
        app.processEvents()
        time.sleep(0.01)
    assert upload_tasks.wait_all(3000) is True
    for _ in range(5):
        app.processEvents()


def _ring_on(page):
    """给页面接一枚**真的**底栏进度圈，并记下每次进度到达时圈是不是亮着的。"""
    from ui.widgets.footer_bar import FooterBar

    footer = FooterBar()
    seen: list = []

    def sink(done, total, name, verb=""):
        footer.set_progress(done, total, name, verb)
        seen.append((done, total, name, ps.progress_showing(footer)))

    page.progress_sink = sink
    page.progress_done = footer.clear_progress
    return footer, seen


def _temp_db(monkeypatch, tmp_path, name: str) -> str:
    db_path = str(tmp_path / name)
    db_mod.connect(db_path).close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    return db_path


def test_orders_page_import_runs_off_the_gui_thread_and_reports_in_the_footer(
        app, monkeypatch, tmp_path, no_slot_errors):
    """资源页 `import_paths`：立刻回「已开始导入 N 份文件」，圈走到头，导完提示条换成导入那句汇总。"""
    import time

    from PySide6.QtCore import QThread

    from activity import upload_tasks
    from activity.orders_activity import OrdersActivity

    monkeypatch.setattr(upload_tasks, "SYNC", False)
    _temp_db(monkeypatch, tmp_path, "orders.db")

    def fake_import(conn, paths, *, customer="", order_id=None, progress=None):
        time.sleep(0.05)
        progress(4, 8, "料单.xls")
        time.sleep(0.05)
        progress(8, 8, "料单.xls")
        return [], f"已处理 {len(paths)} 份文件，已归到「{customer or '未锁定'}」名下。", False

    monkeypatch.setattr(importer, "import_paths", fake_import)
    page = OrdersActivity()
    page._exec_dialogs = False                                   # noqa: SLF001
    page._confirm_dialogs = False                                # noqa: SLF001
    footer, seen = _ring_on(page)
    threads: list = []
    monkeypatch.setattr(page, "notify_stage_changed", lambda: threads.append(QThread.currentThread()))

    said = page.import_paths([str(tmp_path / "料单.xls")])

    assert said.startswith("已开始导入 1 份文件"), said
    assert page._hint.text() == said                             # noqa: SLF001 - 当场就说了
    assert upload_tasks.live_tasks(), "任务没起来（还是在界面线程上同步跑的）"
    _pump_until_idle(app)
    assert seen and seen[-1][:3] == (8, 8, "料单.xls") and all(on for *_x, on in seen), seen
    assert ps.progress_showing(footer) is False, "导完了圈还亮着"
    assert "已处理 1 份文件" in page._hint.text()                # noqa: SLF001 - 最终那句话到了
    assert threads == [app.thread()], "收尾槽没跑在界面线程上"


def test_chat_page_file_import_runs_off_the_gui_thread_and_writes_the_card_when_done(
        app, monkeypatch, tmp_path, no_slot_errors):
    """对话页 `_on_file_decided`：问「挂哪一单」的窗在任务之前（这里 register 不问），导入在线程上，
    卡片上最终那句话（带 #file_id）在跑完之后才出现，会话文件表也在那之后才记上。"""
    import time

    from PySide6.QtWidgets import QLabel

    from activity import upload_tasks
    from activity.chat_activity import ChatActivity
    from bll.sources.importer import ImportResult

    monkeypatch.setattr(upload_tasks, "SYNC", False)
    _temp_db(monkeypatch, tmp_path, "chat.db")
    src = tmp_path / "合同.pdf"
    src.write_bytes(b"%PDF-1.4 x")

    def fake_import_file(conn, path, *, parse=True, order_id=None, progress=None, **_kw):
        time.sleep(0.05)
        progress(3, 6)
        time.sleep(0.05)
        progress(6, 6)
        return ImportResult(True, 41, "合同.pdf：已登记档案（没有解析内容）。")

    monkeypatch.setattr(importer, "import_file", fake_import_file)
    page = ChatActivity()
    page._session_id = 5                                         # noqa: SLF001
    footer, seen = _ring_on(page)
    page.offer_files([str(src)])
    card = page._drop_cards[str(src)]                            # noqa: SLF001

    def card_texts() -> list:
        return [lb.text() for lb in card.findChildren(QLabel) if lb.objectName() == "fileDropInfo"]

    said = page._on_file_decided("register", str(src))          # noqa: SLF001

    assert said and said.startswith("已开始导入"), said
    assert not any("#41" in t for t in card_texts()), "还没跑完卡片上就写了结果"
    assert page.context_files() == []
    assert upload_tasks.live_tasks(), "任务没起来（还是在界面线程上同步跑的）"
    _pump_until_idle(app)
    # 2026-09-28 铁律 12：卡片只说「文件编号 #N。」，后面那句「直接问我」删了
    assert any("#41" in t for t in card_texts()), card_texts()
    assert page.context_files() == [{"file_id": 41, "name": "合同.pdf", "batch": True}]
    assert seen and seen[-1][:3] == (6, 6, "合同.pdf") and all(on for *_x, on in seen), seen
    assert ps.progress_showing(footer) is False


def test_format_page_fetches_a_cloud_file_off_the_gui_thread_then_opens_it(
        app, monkeypatch, tmp_path, no_slot_errors):
    """格式页「从这一单的文件里选」：选中之后的取回（`blobs.materialize`，可能要下载）跑在线程上，
    下载进度到圈上，取回来才 `open_path`（带库里登记的原名与 file_id）。"""
    import time

    from activity import upload_tasks
    from activity.format_activity import FormatActivity

    monkeypatch.setattr(upload_tasks, "SYNC", False)
    _temp_db(monkeypatch, tmp_path, "format.db")
    local = tmp_path / ("ab" * 32 + ".xlsx")
    local.write_bytes(b"PK\x03\x04 cached")

    def fake_materialize(conn, row, *, client=None, progress=None):
        time.sleep(0.05)
        progress(2, 4)
        time.sleep(0.05)
        progress(4, 4)
        return str(local), "已从云端取回。"

    monkeypatch.setattr(blobs, "materialize", fake_materialize)
    page = FormatActivity()
    page._exec_dialogs = False                                   # noqa: SLF001
    footer, seen = _ring_on(page)
    opened: list = []
    monkeypatch.setattr(page, "open_path",
                        lambda path, name="", file_id=None: (opened.append((path, name, file_id)) or "打开了。"))

    said = page._fetch_order_file({"id": 9, "name": "料单.xlsx", "src_path": "料单.xlsx"}, "any")  # noqa: SLF001

    assert "正在取回" in said and "料单.xlsx" in said, said
    assert page._hint.text() == said                             # noqa: SLF001
    assert opened == [], "还没取回就开了"
    assert upload_tasks.live_tasks(), "任务没起来（还是在界面线程上同步跑的）"
    _pump_until_idle(app)
    assert opened == [(str(local), "料单.xlsx", 9)]
    assert seen and seen[-1][:3] == (4, 4, "料单.xlsx") and all(on for *_x, on in seen), seen
    assert ps.progress_showing(footer) is False


def test_format_page_saves_products_into_the_order_off_the_gui_thread(
        app, monkeypatch, tmp_path, no_slot_errors):
    """整理页「存进文件夹 → 存进本单」：登记 + 上云（`stores.register_export`）跑在线程上，
    立刻回「正在把 N 份文件存进文件夹……」，跑完提示条写「转出来的 N 份已存进订单号「…」名下并上云」。"""
    import time

    from bll.store import order_ops, stores

    from activity import upload_tasks
    from activity.format_activity import FormatActivity

    monkeypatch.setattr(upload_tasks, "SYNC", False)
    _temp_db(monkeypatch, tmp_path, "save.db")
    conn = db_mod.connect()
    try:
        oid, no = order_ops.create_order(conn, customer="甲", project_name="乙", order_no="JX260927001")
    finally:
        conn.close()
    out = tmp_path / "料单_260927.xlsx"
    out.write_bytes(b"x" * 100)
    real_register = stores.register_export

    def slow_register(conn, path, *, order_id=None, doc_kind="export", progress=None):
        time.sleep(0.05)
        progress(50, 100)
        time.sleep(0.05)
        progress(100, 100)
        return real_register(conn, path, order_id=order_id, doc_kind=doc_kind)

    monkeypatch.setattr(stores, "register_export", slow_register)
    page = FormatActivity()
    page._exec_dialogs = False                                   # noqa: SLF001
    page.context_provider = lambda: {"order_id": oid, "order_no": no, "customer": "甲", "project": "乙"}
    footer, seen = _ring_on(page)
    page._add_product(str(out), "Excel")                         # noqa: SLF001

    said = page._save_to_current()                               # noqa: SLF001

    assert said == "正在把 1 份文件存进文件夹……", said
    assert page._hint.text() == said                             # noqa: SLF001
    assert upload_tasks.live_tasks(), "任务没起来（还是在界面线程上同步跑的）"
    _pump_until_idle(app)
    assert "转出来的 1 份已存进订单号「JX260927001」名下并上云" in page._hint.text()   # noqa: SLF001
    assert seen and seen[-1][:3] == (100, 100, out.name) and all(on for *_x, on in seen), seen
    assert ps.progress_showing(footer) is False


def test_check_page_import_runs_off_the_gui_thread_then_reruns_the_check(
        app, monkeypatch, tmp_path, no_slot_errors):
    """核对页「导入文件到这一单…」（`import_paths`）：立刻回「已开始导入 N 份文件」，圈走到头，
    导完提示条换成导入那句汇总，**然后**才对落到的那一单重跑核对（重跑在界面线程上）。"""
    import time

    from PySide6.QtCore import QThread

    from activity import upload_tasks
    from activity.check_activity import CheckActivity

    monkeypatch.setattr(upload_tasks, "SYNC", False)
    _temp_db(monkeypatch, tmp_path, "check.db")

    class _Res:
        def __init__(self, oid):
            self.order_id = oid

    def fake_import(conn, paths, *, customer="", order_id=None, progress=None):
        time.sleep(0.05)
        progress(4, 8, "料单.xls")
        time.sleep(0.05)
        progress(8, 8, "料单.xls")
        return [_Res(order_id)], f"已处理 {len(paths)} 份文件，已归到第 {order_id} 单名下。", True

    monkeypatch.setattr(importer, "import_paths", fake_import)
    page = CheckActivity()
    page._exec_dialogs = False                                   # noqa: SLF001
    page.set_auto_box_check(False)
    page.context_provider = lambda: {"order_id": 1, "order_no": "JX-1", "customer": "甲", "project": "乙"}
    footer, seen = _ring_on(page)
    reran: list = []
    monkeypatch.setattr(page, "run_check",
                        lambda oid=None: reran.append((oid, QThread.currentThread())) or "已开始重新核对。")

    said = page.import_paths([str(tmp_path / "料单.xls")])

    assert said.startswith("已开始导入 1 份文件"), said
    assert page._hint.text() == said                             # noqa: SLF001 - 当场就说了
    assert reran == [], "还没导完就重跑了核对"
    assert upload_tasks.live_tasks(), "任务没起来（还是在界面线程上同步跑的）"
    _pump_until_idle(app)
    assert reran == [(1, app.thread())], reran                   # 只重跑落到的那一单，且在界面线程上
    assert seen and seen[-1][:3] == (8, 8, "料单.xls") and all(on for *_x, on in seen), seen
    assert ps.progress_showing(footer) is False, "导完了圈还亮着"
    final = page._hint.text()                                    # noqa: SLF001
    assert "已处理 1 份文件" in final and "已开始重新核对" in final, final


def test_check_page_fetches_this_orders_files_off_the_gui_thread_and_names_what_it_could_not(
        app, monkeypatch, tmp_path, no_slot_errors):
    """核对页「从这一单的文件里选（含云端）」→ `_take_order_files`：逐份 `blobs.ensure_local`
    跑在线程上、几份的字节进度合成一枚圈（按文件大小平移），取回来的才进框（带库里的原名），
    取不回来的那份**点名**在最终那句话里，不静默丢掉。"""
    import time

    from activity import upload_tasks
    from activity.check_activity import CheckActivity

    monkeypatch.setattr(upload_tasks, "SYNC", False)
    _temp_db(monkeypatch, tmp_path, "check_fetch.db")
    cached = tmp_path / ("6e" * 32 + ".xls")
    cached.write_bytes(b"\xd0\xcf\x11\xe0" + b"x" * 60)

    def fake_ensure_local(conn, row, *, client=None, progress=None):
        if row["id"] == 106:
            return "", "云端没有这份文件的备份"
        time.sleep(0.05)
        progress(32, 64)
        time.sleep(0.05)
        progress(64, 64)
        return str(cached), ""

    monkeypatch.setattr(blobs, "ensure_local", fake_ensure_local)
    page = CheckActivity()
    page._exec_dialogs = False                                   # noqa: SLF001
    page.set_auto_box_check(False)
    footer, seen = _ring_on(page)
    box = page._boxes[0]                                         # noqa: SLF001

    said = page._take_order_files(box, [                         # noqa: SLF001
        {"id": 105, "name": "合同.xls", "size_bytes": 64},
        {"id": 106, "name": "料单.xls", "size_bytes": 0}])

    assert "正在取回" in said and "2 份" in said, said
    assert page._hint.text() == said                             # noqa: SLF001
    assert box.paths() == [], "还没取回就进框了"
    assert upload_tasks.live_tasks(), "任务没起来（还是在界面线程上同步跑的）"
    _pump_until_idle(app)
    assert box.paths() == [str(cached)]
    assert box.rows()[0].name == "合同.xls", "库里的原名没跟着路径进框"
    final = page._hint.text()                                    # noqa: SLF001
    assert "另有 1 份没取回来" in final and "料单.xls" in final and "云端没有这份文件的备份" in final, final
    assert seen and seen[0][:3] == (32, 64, "合同.xls"), seen    # 这一份自己的进度平移到整批上
    assert seen[-1][:2] == (64, 64) and all(on for *_x, on in seen), seen
    assert ps.progress_showing(footer) is False, "取完了圈还亮着"


def test_sync_seam_still_hands_the_final_sentence_back_from_import_paths(app, monkeypatch, tmp_path):
    """`SYNC=True`（conftest 钉着）：`import_paths` 返回的仍是导入那句汇总——既有的二十多处同步用例靠它。"""
    from activity.orders_activity import OrdersActivity

    _temp_db(monkeypatch, tmp_path, "sync.db")
    monkeypatch.setattr(importer, "import_paths",
                        lambda conn, paths, **kw: ([], f"已处理 {len(paths)} 份文件。", False))
    page = OrdersActivity()
    page._exec_dialogs = False                                   # noqa: SLF001
    page._confirm_dialogs = False                                # noqa: SLF001
    said = page.import_paths(["a.xls", "b.xls"])
    assert said == "已处理 2 份文件。" and page._hint.text() == said   # noqa: SLF001
