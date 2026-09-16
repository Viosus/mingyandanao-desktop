# -*- coding: utf-8 -*-
"""文件上云（OSS）的护栏与行为锁定（2026-09-06 拍板：所有业务文件上云）。

零联网：所有 OSS 请求走 httpx.MockTransport。锁住的东西：
- endpoint 白名单（只认阿里云 OSS 地域域名）——配置可改的白名单等于没有白名单；
- 签名算法（V1 头部式 / 查询式）逐字节可复算；
- 私有桶：预览给的是带签名的临时 URL，不是裸地址；
- 上云失败不拦入库；同内容重复上传只记键不重传；
- 归档三层目录 客户/项目/单号。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import sqlite3
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.store import blobs, oss  # noqa: E402

_CFG = {
    "enabled": True,
    "endpoint": "oss-cn-beijing.aliyuncs.com",
    "bucket": "erpf-private-test",
    "access_key_id": "AK_TEST",
    "access_key_secret": "SK_TEST",
    "key_prefix": "erpf/blobs/",
    "signed_url_ttl_s": 900,
}


def _client(handler) -> oss.OssClient:
    cfg = oss.OssConfig.from_dict(_CFG)
    return oss.OssClient(cfg, transport=httpx.MockTransport(handler))


# ---------------------------------------------------------------- endpoint 白名单

@pytest.mark.parametrize("endpoint, ok", [
    ("oss-cn-beijing.aliyuncs.com", True),
    ("oss-cn-hangzhou-internal.aliyuncs.com", True),
    ("oss-cn-beijing.aliyuncs.com.evil.com", False),   # 后缀拼接绕过
    ("evil.com", False),
    ("s3.amazonaws.com", False),
    ("", False),
])
def test_endpoint_whitelist(endpoint, ok):
    assert oss.endpoint_allowed(endpoint) is ok


def test_config_not_ready_reasons():
    """没配好时 is_ready 说人话，且 load_client 返回 None 而不是抛异常（不拦主流程）。"""
    bad = oss.OssConfig.from_dict({**_CFG, "bucket": "TODO(plant)"})
    ok, why = bad.is_ready()
    assert not ok and "桶名" in why

    bad2 = oss.OssConfig.from_dict({**_CFG, "endpoint": "evil.com"})
    ok2, why2 = bad2.is_ready()
    assert not ok2 and "阿里云 OSS" in why2

    off = oss.OssConfig.from_dict({**_CFG, "enabled": False})
    assert off.is_ready()[0] is False


def test_client_refuses_bad_endpoint():
    with pytest.raises(oss.OssUnavailable):
        oss.OssClient(oss.OssConfig.from_dict({**_CFG, "endpoint": "evil.com"}))


# ---------------------------------------------------------------- 签名

def test_put_signature_matches_manual_computation():
    """PUT 的 Authorization 必须等于按 OSS V1 规则手算的值。"""
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers["Authorization"]
        seen["date"] = request.headers["Date"]
        seen["md5"] = request.headers["Content-MD5"]
        seen["ctype"] = request.headers["Content-Type"]
        seen["url"] = str(request.url)
        return httpx.Response(200)

    cli = _client(handler)
    cli.put_object("erpf/blobs/ab/abcdef.txt", b"hello", content_type="text/plain")

    string_to_sign = "\n".join([
        "PUT", seen["md5"], "text/plain", seen["date"],
        f"/{_CFG['bucket']}/erpf/blobs/ab/abcdef.txt",
    ])
    expect = base64.b64encode(hmac.new(b"SK_TEST", string_to_sign.encode(), hashlib.sha1).digest()).decode()
    assert seen["auth"] == f"OSS AK_TEST:{expect}"
    assert seen["md5"] == base64.b64encode(hashlib.md5(b"hello").digest()).decode()
    assert seen["url"] == "https://erpf-private-test.oss-cn-beijing.aliyuncs.com/erpf/blobs/ab/abcdef.txt"


def test_signed_url_is_temporary_and_signed():
    """私有桶：预览链接必须带 Expires 与 Signature，且不联网就能生成。"""
    cli = _client(lambda r: httpx.Response(200))
    url = cli.signed_get_url("erpf/blobs/ab/abc.png", ttl_s=600)
    assert url.startswith("https://erpf-private-test.oss-cn-beijing.aliyuncs.com/erpf/blobs/ab/abc.png?")
    assert "OSSAccessKeyId=AK_TEST" in url and "Expires=" in url and "Signature=" in url
    assert "SK_TEST" not in url          # 密钥本身绝不出现在链接里


def test_put_failure_says_chinese_without_secret():
    cli = _client(lambda r: httpx.Response(403, text="AccessDenied"))
    with pytest.raises(oss.OssUnavailable) as exc:
        cli.put_object("k", b"x")
    said = str(exc.value)
    assert "403" in said and "SK_TEST" not in said and "AK_TEST" not in said


def test_blob_key_is_content_addressed():
    sha = "a" * 64
    assert oss.blob_key("erpf/blobs/", sha, ".xls") == f"erpf/blobs/aa/{sha}.xls"
    assert oss.blob_key("erpf/blobs/", sha, "xls") == f"erpf/blobs/aa/{sha}.xls"


# ---------------------------------------------------------------- 上传 / 回取

def _db() -> sqlite3.Connection:
    from bll.store import db as db_mod

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    for name, ddl in db_mod._TABLES.items():        # noqa: SLF001
        conn.execute(ddl.format(name=name))
    db_mod._ensure_columns(conn)                    # noqa: SLF001 - 补上 oss_key 等列
    return conn


def _add_file(conn, path: Path, *, order_id=None, customer="") -> int:
    sha = blobs.content_sha256(path)
    cur = conn.execute(
        "INSERT INTO files(order_id, sha256, src_path, archive_path, kind, parse_status,"
        " parsed_json, customer, oss_key) VALUES(?,?,?,?,?,?,?,?,'')",
        (order_id, sha, str(path), str(path), "xls", "registered", "{}", customer))
    conn.commit()
    return int(cur.lastrowid)


def test_upload_records_key_and_skips_reupload(tmp_path):
    src = tmp_path / "料单.xls"
    src.write_bytes(b"material-list-bytes")
    conn = _db()
    fid = _add_file(conn, src)

    calls = {"head": 0, "put": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "HEAD":
            calls["head"] += 1
            return httpx.Response(404 if calls["put"] == 0 else 200)
        if request.method == "PUT":
            calls["put"] += 1
            return httpx.Response(200)
        return httpx.Response(400)

    cli = _client(handler)
    ok, said = blobs.upload_file(conn, fid, client=cli)
    assert ok and "已上传" in said
    key = conn.execute("SELECT oss_key FROM files WHERE id = ?", (fid,)).fetchone()["oss_key"]
    assert key == oss.blob_key("erpf/blobs/", blobs.content_sha256(src), ".xls")
    assert calls["put"] == 1

    # 第二次：已有 oss_key，直接返回，不再发请求
    ok2, said2 = blobs.upload_file(conn, fid, client=cli)
    assert ok2 and "已经在云端" in said2
    assert calls["put"] == 1


def test_upload_skips_put_when_object_already_there(tmp_path):
    """同内容换个文件名再导入：云上已有该键，只记键不重传（省流量）。"""
    src = tmp_path / "另存一份.xls"
    src.write_bytes(b"same-bytes")
    conn = _db()
    fid = _add_file(conn, src)
    calls = {"put": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "HEAD":
            return httpx.Response(200)          # 云上已有
        calls["put"] += 1
        return httpx.Response(200)

    ok, _said = blobs.upload_file(conn, fid, client=_client(handler))
    assert ok and calls["put"] == 0
    assert conn.execute("SELECT oss_key FROM files WHERE id=?", (fid,)).fetchone()["oss_key"]


def test_upload_failure_does_not_raise_and_leaves_key_empty(tmp_path):
    """上云失败不拦入库：返回 False + 中文，oss_key 仍为空，日后可重传。"""
    src = tmp_path / "图纸.pdf"
    src.write_bytes(b"pdf")
    conn = _db()
    fid = _add_file(conn, src)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "HEAD":
            return httpx.Response(404)
        raise httpx.ConnectError("网络断了")

    ok, said = blobs.upload_file(conn, fid, client=_client(handler))
    assert ok is False
    assert "连不上云存储" in said
    assert conn.execute("SELECT oss_key FROM files WHERE id=?", (fid,)).fetchone()["oss_key"] == ""


def test_url_file_without_local_copy_is_not_uploaded():
    """云端图纸还没下载时没有实体可传，如实说，不报错。

    2026-09-12 补：现在 `upload_file` 会为白名单里的主机去 URL 取一次本体
    （插件 erp-assistant 的图纸就放在若依那个公共读桶上）。本用例这条 `example.com`
    **不在名单里**，所以行为一个字没变——不传、如实说为什么，只是说辞更具体了。
    """
    conn = _db()
    cur = conn.execute(
        "INSERT INTO files(order_id, sha256, src_path, archive_path, kind, parse_status,"
        " parsed_json, customer, oss_key) VALUES(NULL,?,?,'','url','registered','{}','','')",
        ("deadbeef", "https://example.com/a.pdf"))
    conn.commit()
    ok, said = blobs.upload_file(conn, int(cur.lastrowid), client=_client(lambda r: httpx.Response(200)))
    assert ok is False and "不在允许的取件主机名单里" in said
    assert conn.execute("SELECT oss_key FROM files WHERE id=?",
                        (int(cur.lastrowid),)).fetchone()["oss_key"] == ""


def test_ensure_local_downloads_back_from_cloud(tmp_path):
    """本机文件被删了、云端有备份：能取回来，**落缓存、不回填 archive_path**。

    2026-09-12 改口径（用户「绝对不能把读取本地文件变成主要读取方法」）：取回来的那份是
    `<data_root>/cache/blobs/<桶>/<对象键>` 下的缓存，不是归档。原先回写 `archive_path`
    正是「云端文件被打开一次就变成本地文件、第二次起再不走云端」的那个机制。
    """
    src = tmp_path / "被删的料单.xls"
    src.write_bytes(b"cloud-copy")
    conn = _db()
    fid = _add_file(conn, src)

    cli = _client(lambda r: httpx.Response(200))
    blobs.upload_file(conn, fid, client=cli)
    src.unlink()                                    # 本机没了

    row = dict(conn.execute("SELECT * FROM files WHERE id=?", (fid,)).fetchone())
    before = row["archive_path"]
    got = _client(lambda r: httpx.Response(200, content=b"cloud-copy"))
    path, said = blobs.ensure_local(conn, row, client=got)
    assert path and Path(path).read_bytes() == b"cloud-copy"
    assert "已从云端取回" in said
    assert Path(path) == blobs.cache_path_for(got.cfg, row["oss_key"])
    after = conn.execute("SELECT archive_path FROM files WHERE id=?", (fid,)).fetchone()["archive_path"]
    assert after == before                          # 取件是只读的，一个字都没往库里写


def test_preview_url_needs_upload_first(tmp_path):
    conn = _db()
    src = tmp_path / "a.xls"
    src.write_bytes(b"x")
    fid = _add_file(conn, src)
    url, said = blobs.preview_url(conn, fid)
    assert url == "" and "还没上云" in said


# ---------------------------------------------------------------- 三层归档目录

def test_archive_path_is_three_levels(tmp_path, monkeypatch):
    """归档目录必须是 客户/项目/单号 三层（2026-09-06 用户拍板）。"""
    from bll.sources import importer

    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path / "archive")
    src = tmp_path / "料单.xls"
    src.write_bytes(b"x")

    got = importer.archive_file(src, customer="信义玻璃", project="北七家A地块", order_no="JX260901001")
    rel = Path(got).relative_to(tmp_path / "archive")
    assert rel.parts[:3] == ("信义玻璃", "北七家A地块", "JX260901001")


def test_archive_path_keeps_three_levels_without_project(tmp_path, monkeypatch):
    """没有项目名时用占位，层数不变——接单页的树才不会时深时浅。"""
    from bll.sources import importer

    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path / "archive")
    src = tmp_path / "b.xls"
    src.write_bytes(b"x")

    got = importer.archive_file(src, customer="某客户", project="", order_no="LS260906001")
    rel = Path(got).relative_to(tmp_path / "archive")
    assert rel.parts[:3] == ("某客户", importer._NO_PROJECT, "LS260906001")


# ---------------------------------------------------------------- 打开路径的如实提示

def test_best_path_without_an_id_never_looks_at_the_local_disk():
    """2026-09-15 本机盘接口全部弃用：不带 id 的行原先退回看 src_path / archive_path 并按本机
    有没有实体说「云端有备份」/「已经不在了」——那是拿本机当真值。现在一律如实说没法按云端取件、
    指去「文件」页签，**不对本机盘做任何判断**（也就不会再说「已经不在了」这种关于本机的话）。"""
    from bll.files_open import best_path

    path, said = best_path({"src_path": "D:/没了/a.xls", "archive_path": "", "oss_key": "erpf/blobs/aa/x"})
    assert path == "" and "没法按云端取件" in said and "文件」页签" in said

    path2, said2 = best_path({"src_path": "D:/没了/a.xls", "archive_path": "", "oss_key": ""})
    assert path2 == "" and "没法按云端取件" in said2
    assert "已经不在了" not in said2 and "云端有备份" not in said
