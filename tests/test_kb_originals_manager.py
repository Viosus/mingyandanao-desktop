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


def _page(conn, file_id: int, title: str, *, owner: str = "", doc_kind: str = "参考资料",
          kind: str = "reference") -> None:
    conn.execute(
        "INSERT INTO knowledge_pages(slug, owner, kind, doc_kind, title, body, status, file_id)"
        " VALUES(?,?,?,?,?,?,'confirmed',?)",
        (f"p-{file_id}-{owner or 'c'}-{title}", owner, kind, doc_kind, title, "正文", int(file_id)))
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
    assert said.count("没删成") == 1 and "「国标.pdf」" in said, said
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


# ---------------------------------------------------------------- 2026-12-12 复核
# 原先「挂着的页」只按岗位那一段筛、不看是谁的：别人个人页的标题照样摆进「挂在」、写进删除问句；只挂在看不见的页上的
# 被当成孤儿列给有「维护知识库」的人、打得开删得掉；删一份还会连带删掉 / 摘掉他没见过的页；两行共用的对象与种子一删全没

#: 有「维护知识库」的职员（不是 admin；自己的个人页算数，别人的不算）
MAINT = Identity("czme", "pro", "cloud", "jxqc", caps=("kb.edit",))
#: 有「维护知识库」、岗位只有「公司知识」那一段
PAGES_MAINT = Identity("czme", "pro", "cloud", "jxqc", caps=("kb.edit",), role="营运", features=("kb", "kb.pages"))
#: 有「维护知识库」、岗位两段都用不了
CLOSED = Identity("czme", "pro", "cloud", "jxqc", caps=("kb.edit",), role="外协人员", features=("orders",))


def test_hung_on_titles_leave_out_pages_the_person_cannot_see(conn, monkeypatch):
    """一份原件同时挂在公司页、别人的个人页、行业通识的页、他自己的用户记忆上：「挂在」只带他看得见的那几页。"""
    fid = _original(conn, "共用.pdf")
    _page(conn, fid, "公司共享的页")
    _page(conn, fid, "别人的个人页", owner="czother")
    _page(conn, fid, "行业通识的页", doc_kind="行业通识")
    _page(conn, fid, "我的记忆", owner="czme", kind="memory")
    _as(monkeypatch, STAFF)
    rows, why = originals.managed_rows(conn)
    assert not why and [r["name"] for r in rows] == ["共用.pdf"]
    assert {p.title for p in rows[0]["pages"]} == {"公司共享的页", "行业通识的页"}, "别人的个人页、用户记忆一个字不露"
    _as(monkeypatch, PAGES_ONLY)
    rows, _why = originals.managed_rows(conn)
    assert {p.title for p in rows[0]["pages"]} == {"公司共享的页"}, "岗位用不了的那一段也不露"


def test_an_original_hung_only_on_unseen_pages_is_not_an_orphan(conn, monkeypatch):
    """只挂在看不见的页上的（别人的个人页、岗位用不了那一段的页）不是孤儿：有「维护知识库」也不列、删不了、名字不露；
    一页都没挂的真孤儿照列。"""
    others = _original(conn, "别人的.pdf")
    industry = _original(conn, "国标.pdf")
    _original(conn, "没人挂的.pdf")
    _page(conn, others, "别人的个人页", owner="czother")
    _page(conn, industry, "行业通识的页", doc_kind="行业通识")
    _as(monkeypatch, PAGES_MAINT)
    rows, _why = originals.managed_rows(conn, with_orphans=True)
    assert [r["name"] for r in rows] == ["没人挂的.pdf"]
    n, said = originals.delete(conn, [others, industry], with_pages=True, updated_by="t", client=_bucket({}))
    assert n == 0 and "别人的.pdf" not in said and "国标.pdf" not in said, said
    assert _pages(conn, others) and _pages(conn, industry), "那几页一页没删、挂绳一根没摘"
    assert conn.execute("SELECT COUNT(*) FROM files WHERE id IN (?, ?)", (others, industry)).fetchone()[0] == 2


def test_nothing_is_listed_or_deleted_when_the_knowledge_base_is_closed(conn, monkeypatch):
    """岗位「公司知识」「行业通识」两段都用不了（外协、看不到公司知识库同理）：孤儿也不列，手里有「维护知识库」也删不了。"""
    fid = _original(conn, "没人挂的.pdf")
    _as(monkeypatch, CLOSED)
    assert originals.managed_rows(conn, with_orphans=True) == ([], "")
    n, said = originals.delete(conn, [fid], updated_by="t", client=_bucket({}))
    assert n == 0 and said.endswith("，没有删。"), said
    assert conn.execute("SELECT COUNT(*) FROM files WHERE id = ?", (fid,)).fetchone()[0] == 1


def test_delete_refuses_an_original_still_hung_on_a_page_the_person_cannot_see(conn, monkeypatch):
    """看得见的原件，同时还挂在别人的个人页上：不删——原件一删那一页就成了「未提供」，而问句里只点名了他看得见的页。"""
    bucket: dict = {}
    data = b"shared"
    fid = _original(conn, "共用.pdf", data=data, oss_key=_key(data))
    bucket[_key(data)] = data
    _page(conn, fid, "公司共享的页")
    _page(conn, fid, "别人的个人页", owner="czother")
    _as(monkeypatch, MAINT)
    rows, _why = originals.managed_rows(conn, with_orphans=True)
    assert [p.title for p in rows[0]["pages"]] == ["公司共享的页"]
    n, said = originals.delete(conn, [fid], with_pages=True, updated_by="t", client=_bucket(bucket))
    assert n == 0 and "「共用.pdf」还挂在你看不到的知识页上" in said and "别人的个人页" not in said, said
    assert len(_pages(conn, fid)) == 2 and _key(data) in bucket
    assert conn.execute("SELECT COUNT(*) FROM files WHERE id = ?", (fid,)).fetchone()[0] == 1


def test_delete_keeps_an_object_and_a_seed_another_row_still_uses(conn, monkeypatch):
    """同一份内容登记出两行（两台电脑同时导，共用一个对象键与种子，`_share_key`）：删一行，对象与种子都不动；两行都删了才删。"""
    bucket: dict = {}
    data = b"twin"
    key = _key(data)
    seed = originals.seed_path(_sha(data), "孪生.pdf")
    seed.parent.mkdir(parents=True, exist_ok=True)
    seed.write_bytes(data)
    ids = []
    for _ in range(2):
        conn.execute(
            "INSERT INTO files(sha256, src_path, archive_path, kind, doc_kind, parse_status, parsed_json,"
            " customer, size_bytes, oss_key) VALUES(?,?,'',?,?,'registered','{}','',?,?)",
            (_sha(data), str(seed), KB_ORIGINAL_KIND, KB_ORIGINAL_KIND, len(data), key))
        conn.commit()
        ids.append(int(conn.execute("SELECT id FROM files ORDER BY id DESC LIMIT 1").fetchone()[0]))
    bucket[key] = data
    client = _bucket(bucket)
    _as(monkeypatch, ALL)
    n, said = originals.delete(conn, [ids[0]], updated_by="t", client=client)
    assert n == 1 and said == "已删除 1 份原件。", said
    assert key in bucket and seed.is_file(), "另一行还在用：对象与种子都留着"
    n, _said = originals.delete(conn, [ids[1]], updated_by="t", client=client)
    assert n == 1 and key not in bucket and not seed.exists()


def test_pages_left_behind_by_a_failed_page_delete_are_detached(conn, monkeypatch):
    """「一起删」那几页没删掉（库那边出错）：原件照删，剩下的页把挂绳摘掉，不留指着已经删掉那一行的 file_id。"""
    from bll.knowledge import store as kstore

    fid = _original(conn, "残页.pdf", data=b"left")
    _page(conn, fid, "删不掉的页")
    _as(monkeypatch, ALL)
    monkeypatch.setattr(kstore, "delete_pages", lambda conn, ids, updated_by="": "没删成：库那边出错了。")
    n, said = originals.delete(conn, [fid], with_pages=True, updated_by="t", client=_bucket({}))
    assert n == 1 and "没删成：库那边出错了。" in said, said
    assert conn.execute("SELECT file_id FROM knowledge_pages WHERE title = '删不掉的页'").fetchone()[0] is None
