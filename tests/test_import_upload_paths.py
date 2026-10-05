# -*- coding: utf-8 -*-
"""写入侧的上云漏口（2026-09-12「去本地化」）。

用户原话：「现在很多上传的文件都只是在 RDS 有个链接，文件本身还在本地。」
补传能救的只是「已经漏出去的」，真正要堵的是**每一个往 `files` 表写行的地方都得同时上云**——
漏一个，那条路以后写进去的每一行都是「只有这台机器看得见的文件」。

本文件锁三个当时实际漏着的口子：
- 导入照样上云，且 **2026-09-15 起不再在本机留备份**（用户「本机备份目录去掉」；此前是
  `archive_on_import: false` 连带把上云也关掉了那个 bug）；
- 客户清单（`_import_customers`）不归档到某个客户目录，于是从来没走过上云那一步；
- 导出产物（`stores.register_export`）只登记本机路径。
以及一条说辞：没上成云的**必须出现在导入汇总里**，并说清本机没留备份（铁律 3；
2026-09-28 铁律 12 起不再接「原件先别删别搬」那条嘱咐，只说状态与原因）。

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
    # 数据盘根由 conftest 换成每条用例自己的空目录（2026-10-04 起只认 `bll.config._data_root`）；
    # 老备份目录钉在 tmp_path 下，「archive/ 一个目录都不建」那条才有地方可查
    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path / "archive")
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


# ---------------------------------------------------------------- 不再留本机备份，但照样上云

def test_import_uploads_and_leaves_no_local_backup(conn, cloud, tmp_path):
    """2026-09-15 用户「本机备份目录去掉」：导入只上云，archive/ 一个目录都不建、archive_path 不写。

    （在此之前这里锁的是「`archive_on_import: false` 不许连带关掉上云」——备份整个没了之后
    那个开关也没了，上云是导入的唯一去向。）
    """
    f = tmp_path / "客户来的图.png"
    f.write_bytes(b"\x89PNG fake")

    res = importer.import_file(conn, f, parse=False)
    assert res.ok and res.archived_to == "" and res.cloud_note == ""
    assert len(cloud) == 1 and _keys(conn) == [next(iter(cloud))]
    assert not (tmp_path / "archive").exists(), "又往本机备份目录里复制了"
    from bll.config import data_path

    assert not data_path("archive").exists(), "绕开 _archive_root、直接往数据盘的 archive/ 里复制了"
    assert conn.execute("SELECT archive_path FROM files").fetchone()["archive_path"] == ""
    assert not hasattr(importer, "archive_file") and not hasattr(importer, "_archive_enabled")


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
    # 2026-09-15 起本机不留备份：记录里只有原件那条路径——这个状态必须说出来；
    # 2026-09-28 铁律 12：「原件先别删别搬」那条嘱咐删了，改钉状态本身与没上云的原因
    assert "本机没留备份" in said and results[0].cloud_note in said
    assert "别删别搬" not in said


def test_an_unlocked_import_does_not_claim_it_only_registered(conn, cloud, tmp_path, monkeypatch):
    """没锁定客户或合同号时，汇总只说这个原因——**不许说「只登记了档案」**。

    `import_paths` 恒按 parse=True 导：料单照样解析入库（只是没挂单），合同按自己的号另落一单。
    2026-09-28 删提示时那半句被写成「只登记了档案」，而同一句后面紧跟「已入库料单，75 行」，
    汇总自己打自己的脸（复核实跑冠鲁那份带价料单查出来的）。
    """
    def fake_import(_conn, path, **_kw):
        return importer.ImportResult(ok=True, file_id=1, fmt="xls", doc_kind="material_list",
                                     message=f"{Path(path).name}：已入库料单，共 3 行。",
                                     parsed=True)

    monkeypatch.setattr(importer, "import_file", fake_import)
    f = tmp_path / "料单.xls"
    f.write_bytes(b"x")
    _results, said, parsed = importer.import_paths(conn, [str(f)])
    assert parsed is True
    assert "还没锁定客户或合同号" in said
    assert "只登记" not in said, said


_PRICED = ROOT / "samples" / "26.8.13山东冠鲁歇甲城料单带单价.xls"


@pytest.mark.skipif(not _PRICED.is_file(), reason="samples/ 不进 git，这台机器没有样例单据")
def test_an_unlocked_real_material_list_is_parsed_and_said_so(conn, cloud, tmp_path):
    """同上，用真料单走一遍：解析成了，汇总就不许说只登记了。"""
    import shutil

    f = tmp_path / _PRICED.name
    shutil.copyfile(_PRICED, f)
    _results, said, parsed = importer.import_paths(conn, [str(f)])
    assert parsed is True
    assert conn.execute("SELECT COUNT(*) FROM material_lists").fetchone()[0] == 1
    assert "只登记" not in said, said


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
