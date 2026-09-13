# -*- coding: utf-8 -*-
"""写入侧的上云漏口（2026-09-12「去本地化」）。

用户原话：「现在很多上传的文件都只是在 RDS 有个链接，文件本身还在本地。」
补传能救的只是「已经漏出去的」，真正要堵的是**每一个往 `files` 表写行的地方都得同时上云**——
漏一个，那条路以后写进去的每一行都是「只有这台机器看得见的文件」。

本文件锁三个当时实际漏着的口子：
- `archive_on_import: false`（关掉本机备份）连带把上云也关掉了；
- 客户清单（`_import_customers`）不归档到某个客户目录，于是从来没走过上云那一步；
- 导出产物（`stores.register_export`）只登记本机路径。
以及一条说辞：没上成云的**必须出现在导入汇总里**（铁律 3）。

零联网：OSS 走 httpx.MockTransport。
"""

from __future__ import annotations

import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.sources import importer  # noqa: E402
from bll.store import db as db_mod, oss  # noqa: E402

_CFG = {
    "enabled": True,
    "endpoint": "oss-cn-beijing.aliyuncs.com",
    "bucket": "erpf-private-test",
    "access_key_id": "AK_TEST",
    "access_key_secret": "SK_TEST",
    "key_prefix": "erpf/blobs/",
}


@pytest.fixture
def conn(tmp_path, monkeypatch):
    from bll import config as cfg_mod

    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path / "archive")
    monkeypatch.setattr(cfg_mod, "load_app_config",
                        lambda: {"data_root": str(tmp_path / "data")})
    c = db_mod.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


@pytest.fixture
def cloud(monkeypatch) -> dict[str, bytes]:
    """一个假 OSS 桶。返回的字典就是「云上现在有什么」。"""
    store: dict[str, bytes] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        key = request.url.path.lstrip("/")
        if request.method == "PUT":
            store[key] = request.content
            return httpx.Response(200)
        if request.method == "HEAD":
            return httpx.Response(200 if key in store else 404)
        return httpx.Response(404)

    client = oss.OssClient(oss.OssConfig.from_dict(_CFG), transport=httpx.MockTransport(handler))
    monkeypatch.setattr(oss, "load_client", lambda *a, **k: client)
    return store


def _keys(conn) -> list[str]:
    return [str(r["oss_key"] or "") for r in conn.execute("SELECT oss_key FROM files ORDER BY id")]


# ---------------------------------------------------------------- 关掉本机备份 ≠ 关掉上云

def test_turning_off_local_archiving_does_not_turn_off_the_cloud(conn, cloud, tmp_path, monkeypatch):
    """`archive_on_import: false` 只是不在本机留备份，**文件照样要上云**。

    原先 `_archive` 开头就是 `if not _archive_enabled(): return ""`，上云那一句写在它后面
    ——关备份的人想省的是磁盘，不是想让文件从此只存在于他这台机器上。
    """
    monkeypatch.setattr(importer, "_archive_enabled", lambda: False)
    f = tmp_path / "客户来的图.png"
    f.write_bytes(b"\x89PNG fake")

    res = importer.import_file(conn, f, parse=False)
    assert res.ok
    assert len(cloud) == 1, "关掉归档把上云也关掉了"
    assert res.archived_to == "" and res.cloud_note == ""
    assert _keys(conn) == [next(iter(cloud))]


def test_archiving_on_still_uploads_and_keeps_a_local_backup(conn, cloud, tmp_path):
    f = tmp_path / "客户来的图.png"
    f.write_bytes(b"\x89PNG fake")
    res = importer.import_file(conn, f, parse=False)
    assert res.ok and res.archived_to and Path(res.archived_to).is_file()
    assert len(cloud) == 1


# ---------------------------------------------------------------- 没上成云要说出来

def test_the_summary_names_what_did_not_reach_the_cloud(conn, tmp_path, monkeypatch):
    """云存储没配好时，导入照常成功，但汇总里**必须有一句「还没上云」**。

    入库成功而只存在于本机，是「换台机器就看不见」的隐性失败：不说的话人以为一切正常。
    """
    monkeypatch.setattr(oss, "load_client", lambda *a, **k: None)
    f = tmp_path / "客户来的图.png"
    f.write_bytes(b"\x89PNG fake")

    results, said, _parsed = importer.import_paths(conn, [str(f)], order_no="LS260912001")
    assert results[0].ok
    assert results[0].cloud_note
    assert "还没上云" in said and "1 份" in said


def test_a_clean_import_says_nothing_about_the_cloud(conn, cloud, tmp_path):
    """传上去了就别多嘴——每次导入都念一句「已上云」是噪声。"""
    f = tmp_path / "客户来的图.png"
    f.write_bytes(b"\x89PNG fake")
    _results, said, _parsed = importer.import_paths(conn, [str(f)])
    assert "还没上云" not in said


# ---------------------------------------------------------------- 客户清单

def test_the_customer_list_workbook_goes_to_the_cloud_too(conn, cloud, tmp_path):
    """客户清单不归到某个客户目录，于是从来没走过 `_archive`，也就从来没上过云。"""
    pytest.importorskip("openpyxl")
    from openpyxl import Workbook

    f = tmp_path / "客户清单.xlsx"
    wb = Workbook()
    wb.active.append(["客户编号", "客户名称", "联系人"])
    wb.active.append(["C001", "甲公司", "小王"])
    wb.save(str(f))

    res = importer._import_customers(conn, f, "xlsx", None)      # noqa: SLF001
    assert res.ok and res.doc_kind == "customer_list"
    assert len(cloud) == 1, "客户清单没上云"
    assert res.cloud_note == ""


# ---------------------------------------------------------------- 导出产物

def test_exports_are_uploaded_when_they_are_registered(conn, cloud, tmp_path):
    """导出产物只登记本机路径的话，换台机器就打不开；路径一过期连补传都找不着本体。"""
    from bll.store import stores

    out = tmp_path / "提料单.xlsx"
    out.write_bytes(b"fake xlsx bytes")
    fid = stores.register_export(conn, out, doc_kind="export")
    assert fid is not None
    assert len(cloud) == 1
    key = conn.execute("SELECT oss_key FROM files WHERE id = ?", (fid,)).fetchone()["oss_key"]
    assert key and cloud[key] == b"fake xlsx bytes"


def test_a_failed_upload_never_fails_the_export(conn, tmp_path, monkeypatch):
    """上云失败只进日志：文件已经写到磁盘上了，导出就是成功的（同登记失败的口径）。"""
    from bll.store import stores

    monkeypatch.setattr(oss, "load_client", lambda *a, **k: None)
    out = tmp_path / "提料单.xlsx"
    out.write_bytes(b"fake xlsx bytes")
    assert stores.register_export(conn, out, doc_kind="export") is not None
