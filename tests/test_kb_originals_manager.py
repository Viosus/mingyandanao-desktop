# -*- coding: utf-8 -*-
"""知识库「原件」页签的判据（`bll/knowledge/originals.py` 的 `managed_rows` / `delete`，2026-12-11）。

用户 2026-12-11：「唯一需要的功能是能够批量管理原件，你加一个类似于资源管理器一样的原件管理功能就行」——
锁：
- `managed_rows`：全部原件新的在前、带原名与「挂在哪几页」；看得见的口径同 `hidden_file_ids`（别人个人页上的、
  孤儿都不列）；`with_orphans`（有「维护知识库」）连孤儿也列（删页之后留在云上的要收拾）；
- 「挂着的页」只带公司共享或他自己的、岗位用得了那一段的——别人的个人页一个字不露；
- `delete`：要「维护知识库」；有对象键的先删 OSS 对象，RAM 没给 DeleteObject（403）那一份整份不动、点名；
  一起删页走 `store.delete_pages`（它自己再过权限闸），只删原件就把挂绳摘掉（file_id 置空）；
  删成再删行，顺手清种子与缓存。
零联网：OSS 是 httpx.MockTransport 的假桶；数据盘、库、缓存由 conftest 隔离。
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.auth.service import Identity  # noqa: E402
from bll.knowledge import originals  # noqa: E402
from bll.store import db, oss  # noqa: E402
from bll.store.customer_overview import KB_ORIGINAL_KIND  # noqa: E402

#: 单机管理员：全部权限
ALL = Identity("", "admin", "standalone")
#: 普通职员（自己的个人页算数，别人的不算）
STAFF = Identity("czme", "pro", "cloud", "jxqc", caps=())
#: 只有「公司知识」那一段
PAGES_ONLY = Identity("czme", "pro", "cloud", "jxqc", caps=(), role="营运", features=("kb", "kb.pages"))

_CFG = {"enabled": True, "endpoint": "oss-cn-beijing.aliyuncs.com", "bucket": "erpf-private-test",
        "access_key_id": "AK_TEST", "access_key_secret": "SK_TEST", "key_prefix": "erpf/blobs/",
        "signed_url_ttl_s": 900}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _key(data: bytes) -> str:
    return f"erpf/blobs/kb/{_sha(data)[:2]}/{_sha(data)}.pdf"


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "manager.db"))
    yield c
    c.close()


def _as(monkeypatch, ident) -> None:
    monkeypatch.setattr("bll.auth.service.current_identity", lambda cfg=None: ident)


def _bucket(bucket: dict, *, deny_delete: bool = False) -> oss.OssClient:
    def handler(request: httpx.Request) -> httpx.Response:
        key = request.url.path.lstrip("/")
        if request.method == "PUT":
            bucket[key] = request.read()
            return httpx.Response(200)
        if request.method == "HEAD":
            return httpx.Response(200 if key in bucket else 404)
        if request.method == "GET":
            return httpx.Response(200, content=bucket[key]) if key in bucket else httpx.Response(404)
        if request.method == "DELETE":
            if deny_delete:
                return httpx.Response(403, content=b"AccessDenied")
            bucket.pop(key, None)
            return httpx.Response(204)
        return httpx.Response(405)

    return oss.OssClient(oss.OssConfig.from_dict(_CFG), transport=httpx.MockTransport(handler))


def _original(conn, name: str, data: bytes = b"", *, oss_key: str = "") -> int:
    """登记一份原件（原名、种子落数据盘；`oss_key` 给了就当它在云端）。"""
    from bll.config import data_root

    data = data or ("原件 " + name).encode("utf-8")
    path = data_root() / "cache" / "kb" / _CFG["bucket"] / _sha(data)[:16] / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    conn.execute(
        "INSERT INTO files(sha256, src_path, archive_path, kind, doc_kind, parse_status, parsed_json,"
        " customer, size_bytes, oss_key) VALUES(?,?,'',?,?,'registered','{}','',?,?)",
        (_sha(data), str(path), KB_ORIGINAL_KIND, KB_ORIGINAL_KIND, len(data), oss_key))
    conn.commit()
    return int(conn.execute("SELECT id FROM files ORDER BY id DESC LIMIT 1").fetchone()[0])


def _page(conn, file_id: int, title: str, *, owner: str = "", doc_kind: str = "参考资料") -> None:
    conn.execute(
        "INSERT INTO knowledge_pages(slug, owner, kind, doc_kind, title, body, status, file_id)"
        " VALUES(?,?,?,?,?,?,'confirmed',?)",
        (f"p-{file_id}-{owner or 'c'}-{title}", owner, "reference", doc_kind, title, "正文", int(file_id)))
    conn.commit()


def _pages(conn, fid) -> list[int]:
    return [int(r["id"]) for r in conn.execute(
        "SELECT id FROM knowledge_pages WHERE file_id = ? ORDER BY id", (int(fid),)).fetchall()]


# ---------------------------------------------------------------- 列表

def test_managed_rows_lists_newest_first_with_names_and_pages(conn, monkeypatch):
    _as(monkeypatch, STAFF)
    a = _original(conn, "钢化工艺.docx")
    b = _original(conn, "GB-T 11944.pdf")
    _page(conn, a, "钢化工艺作业指导书")
    _page(conn, b, "GB/T 11944-2025 中空玻璃")
    _page(conn, b, "中空玻璃要点", owner="czme")
    rows, why = originals.managed_rows(conn)
    assert not why
    assert [r["name"] for r in rows] == ["GB-T 11944.pdf", "钢化工艺.docx"]
    got = rows[0]
    assert got["id"] == b and got["oss_key"] == ""
    assert got["size_bytes"] == len(("原件 " + "GB-T 11944.pdf").encode("utf-8"))
    assert {p.title for p in got["pages"]} == {"GB/T 11944-2025 中空玻璃", "中空玻璃要点"}, "自己的个人页照算"
    assert [p.title for p in rows[1]["pages"]] == ["钢化工艺作业指导书"]


def test_managed_rows_hides_by_person_and_lists_orphans_only_for_maintainers(conn, monkeypatch):
    company = _original(conn, "公司.pdf")
    others = _original(conn, "别人的.pdf")
    own = _original(conn, "自己的.pdf")
    industry = _original(conn, "国标.pdf")
    _original(conn, "没人挂的.pdf")
    _page(conn, company, "公司共享的页")
    _page(conn, others, "别人的个人页", owner="czother")
    _page(conn, own, "自己的个人页", owner="czme")
    _page(conn, industry, "行业通识的页", doc_kind="行业通识")

    _as(monkeypatch, STAFF)
    rows, _why = originals.managed_rows(conn)
    assert {r["name"] for r in rows} == {"公司.pdf", "自己的.pdf", "国标.pdf"}, "别人的个人页、孤儿不列"
    # 挂着的页只带看得见的（别人的个人页不露）
    assert all("别人的个人页" not in [p.title for p in r["pages"]] for r in rows)
    # 有「维护知识库」：孤儿也列（管理页签要收拾它们）
    rows, _why = originals.managed_rows(conn, with_orphans=True)
    assert {r["name"] for r in rows} == {"公司.pdf", "自己的.pdf", "国标.pdf", "没人挂的.pdf"}

    _as(monkeypatch, PAGES_ONLY)
    rows, _why = originals.managed_rows(conn)
    assert {r["name"] for r in rows} == {"公司.pdf", "自己的.pdf"}, "只有公司知识那一段：行业通识的原件不列"


def test_managed_rows_without_the_page_table_keeps_the_first_three_rules(conn, monkeypatch):
    _original(conn, "国标.pdf")
    conn.execute("DROP TABLE knowledge_pages")
    conn.commit()
    _as(monkeypatch, STAFF)
    rows, why = originals.managed_rows(conn)
    assert not why and [r["name"] for r in rows] == ["国标.pdf"], "判不出引用关系：不替它全藏起来"


# ---------------------------------------------------------------- 删除

def test_delete_requires_the_maintain_permission(conn, monkeypatch):
    from bll.auth import caps

    fid = _original(conn, "国标.pdf")
    _as(monkeypatch, STAFF)
    monkeypatch.setattr(caps, "has", lambda name: False)
    assert originals.delete(conn, [fid], updated_by="t") == (0, "没有「维护知识库」权限，没有删。")


def test_delete_removes_object_row_and_detaches_or_deletes_pages(conn, monkeypatch):
    bucket: dict = {}
    client = _bucket(bucket)
    data_a, data_b = b"first", b"second"
    a = _original(conn, "甲.pdf", data=data_a, oss_key=_key(data_a))
    b = _original(conn, "乙.pdf", data=data_b, oss_key=_key(data_b))
    bucket[_key(data_a)] = data_a
    bucket[_key(data_b)] = data_b
    _page(conn, a, "甲的页")
    _page(conn, b, "乙的页")
    _as(monkeypatch, ALL)
    # 一起删：页删掉（store.delete_pages 的闸照过），对象删掉，行删掉
    n, said = originals.delete(conn, [a], with_pages=True, updated_by="t", client=client)
    assert n == 1 and said.startswith("已删除 1 份原件。") and "已删除 1 页。" in said
    assert conn.execute("SELECT COUNT(*) FROM files WHERE id = ?", (a,)).fetchone()[0] == 0
    assert _pages(conn, a) == [] and _key(data_a) not in bucket
    # 只删原件：页留着、挂绳摘掉（file_id 置空），对象照样删
    n, said = originals.delete(conn, [b], with_pages=False, updated_by="t", client=client)
    assert n == 1 and said == "已删除 1 份原件。"
    assert conn.execute("SELECT COUNT(*) FROM files WHERE id = ?", (b,)).fetchone()[0] == 0
    assert _pages(conn, b) == [], "页还在，只是 file_id 摘掉了"
    assert conn.execute("SELECT COUNT(*) FROM knowledge_pages WHERE title = '乙的页'").fetchone()[0] == 1
    assert conn.execute("SELECT file_id FROM knowledge_pages WHERE title = '乙的页'").fetchone()[0] is None
    assert _key(data_b) not in bucket


def test_delete_object_refused_keeps_the_row_and_the_pages(conn, monkeypatch):
    bucket: dict = {}
    client = _bucket(bucket, deny_delete=True)
    data = b"data"
    fid = _original(conn, "国标.pdf", data=data, oss_key=_key(data))
    bucket[_key(data)] = data
    _page(conn, fid, "国标的页")
    _as(monkeypatch, ALL)
    n, said = originals.delete(conn, [fid], updated_by="t", client=client)
    assert n == 0 and "没删成" in said and "403" in said
    assert conn.execute("SELECT COUNT(*) FROM files WHERE id = ?", (fid,)).fetchone()[0] == 1, "403：整份不动"
    assert _pages(conn, fid) != [], "对象没删掉，页也不许先删"
    assert bucket.get(_key(data)) is not None
    assert "AccessDenied" not in said, "异常原文不上屏"


def test_delete_leaves_rows_of_other_kinds_alone(conn, monkeypatch):
    bucket: dict = {}
    client = _bucket(bucket)
    fid = _original(conn, "原件.pdf")
    _as(monkeypatch, ALL)
    conn.execute("UPDATE files SET doc_kind = 'contract' WHERE id = ?", (fid,))
    conn.commit()
    n, said = originals.delete(conn, [fid], updated_by="t", client=client)
    assert n == 0 and said == "已删除 0 份原件。 没删成：这一行不是知识库原件。"
    assert conn.execute("SELECT COUNT(*) FROM files WHERE id = ?", (fid,)).fetchone()[0] == 1
