# -*- coding: utf-8 -*-
"""知识库原件的知识层那一半（`bll/knowledge/originals.py`，2026-11-08）。存储层那一半在 `test_kb_originals.py`。

锁（计划第二、四节）：
- `register`：种子按桶分、用原名、只读、能带宏的老格式打「来自网络」标记（Windows 上真去读 `:Zone.Identifier` 流：
  先置只读再打标记的话流写不进去，2026-11-08 复核）；同一份内容复用那一行；太大不存、急停开关关着不存；
  上云成了种子挪进缓存（本机不存两份）；没配云存储说「原件还没上云：原因」；
- `upload_missing` 只挑**种子在这台机器上**的（别的机器登记的一份都不碰、不算没传成）；`upload(path=)` 拿这台机器的那一份补传；
- `describe` 两种证据：存过原件指纹的要那一行还是 kb 行、指纹对得上；老页挂着业务那一行照摆、来历里的指纹要对得上；看不见的是「未提供」；
- `match_existing` 四条认法（只看同一归属；①② 一起看、合起来算，③ 手上证据说是另一份内容的不算，④ 认调用方交的 slug——
  后三样是 2026-11-08 复核改的）；`attach_path` 改公司页要「维护知识库」、换一份另挂一行旧行不动；
- `open_copy` 给系统程序的是一份临时只读副本（老格式带标记，复用已有副本时也补上）；`plan_backfill` 拿真实文件名
  （标准号不锚定、`.doc`→`.docx`、只认唯一）、一个字不写。
零联网：OSS 一律是 httpx.MockTransport 的假桶；数据盘、库、缓存都由 conftest 隔离。
"""

from __future__ import annotations

import hashlib
import os
import stat
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.auth import limits  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.knowledge import classify, originals, store  # noqa: E402
from bll.knowledge.doc_digest import source_ref_of  # noqa: E402
from bll.knowledge.model import Page, slugify  # noqa: E402
from bll.store import blobs, db, oss  # noqa: E402
from bll.store.customer_overview import KB_ORIGINAL_KIND, size_text  # noqa: E402

_CFG = {"enabled": True, "endpoint": "oss-cn-beijing.aliyuncs.com", "bucket": "erpf-private-test",
        "access_key_id": "AK_TEST", "access_key_secret": "SK_TEST", "key_prefix": "erpf/blobs/",
        "signed_url_ttl_s": 900}
ALL = Identity("", "admin", "standalone")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _bucket(store_: dict) -> oss.OssClient:
    def handler(request: httpx.Request) -> httpx.Response:
        key = request.url.path.lstrip("/")
        if request.method == "PUT":
            store_[key] = request.read()
            return httpx.Response(200)
        if request.method == "HEAD":
            return httpx.Response(200 if key in store_ else 404)
        if request.method == "GET":
            return httpx.Response(200, content=store_[key]) if key in store_ else httpx.Response(404)
        return httpx.Response(405)

    return oss.OssClient(oss.OssConfig.from_dict(_CFG), transport=httpx.MockTransport(handler))


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "orig.db"))
    yield c
    c.close()


def _file(tmp_path, name: str, data: bytes) -> Path:
    p = tmp_path / "src" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def _row(conn, fid) -> dict:
    return dict(conn.execute("SELECT * FROM files WHERE id = ?", (int(fid),)).fetchone())


def _kb_count(conn) -> int:
    return conn.execute("SELECT COUNT(*) FROM files WHERE doc_kind = ?", (KB_ORIGINAL_KIND,)).fetchone()[0]


def _page(conn, title: str, *, owner: str = "", kind: str = "doc", body: str = "正文。", source_ref: str = "",
          file_id=None) -> Page:
    p = Page(slug="", title=title, body=body, kind=kind, owner=owner, source_ref=source_ref, file_id=file_id)
    ok, said = store.add_page(conn, p, updated_by="t")
    assert ok, said
    return p


def _fresh(conn, page: Page) -> Page:
    return store.pages_of(conn, [page.db_id])[0]


def _as(monkeypatch, ident) -> None:
    monkeypatch.setattr("bll.auth.service.current_identity", lambda: ident)


def _writable(path) -> bool:
    return bool(os.stat(path).st_mode & stat.S_IWRITE)


_WIN = sys.platform.startswith("win")


def _zone(path) -> str:
    """这份文件的「来自网络」标记（NTFS 的 `:Zone.Identifier` 流）；没有回空串。只有 Windows 上有这回事。"""
    try:
        with open(str(path) + ":Zone.Identifier", encoding="ascii") as fh:
            return fh.read()
    except OSError:
        return ""


# ---------------------------------------------------------------- 登记

def test_register_seeds_a_read_only_copy_per_bucket_and_reuses_the_row(conn, tmp_path) -> None:
    data = b"\xd0\xcf\x11\xe0 old word file"
    src = _file(tmp_path, "钢化工艺.doc", data)
    fid, said = originals.register(conn, src)
    assert fid is not None and said.startswith("原件还没上云：云存储未启用")
    row = _row(conn, fid)
    assert (row["doc_kind"], row["kind"], row["sha256"], row["order_id"]) == (KB_ORIGINAL_KIND, KB_ORIGINAL_KIND,
                                                                             _sha(data), None)
    seed = Path(row["src_path"])
    assert seed == originals.seed_path(_sha(data), "钢化工艺.doc")
    from bll.config import data_root

    assert seed.parts[-2:] == (_sha(data)[:16], "钢化工艺.doc") and seed.parts[-5:-3] == ("cache", "kb")
    assert str(seed).startswith(str(data_root())), "种子在数据盘 cache 下（三种用途都认）"
    assert seed.read_bytes() == data and not _writable(seed)
    if _WIN:
        # 2026-11-08 复核：先置只读再打标记，Windows 上只读文件的流写不进去——种子一份标记都没有
        assert "ZoneId=3" in _zone(seed), "能带宏的老格式：先打「来自网络」标记、再置只读"
    again, _ = originals.register(conn, _file(tmp_path, "改了名.doc", data))
    assert again == fid and _kb_count(conn) == 1, "同一份内容只登记一行"
    if _WIN:
        pdf, _ = originals.register(conn, _file(tmp_path, "不带宏的.pdf", b"%PDF-1.7 no macros"))
        assert _zone(_row(conn, pdf)["src_path"]) == "", "新格式 / PDF 不打标记"
    other = originals.seed_path(_sha(data), "x.doc", cfg=oss.OssConfig.from_dict(_CFG))
    assert other.parts[-3] == "erpf-private-test", "种子按桶分：同一台电脑先后连两家公司不串"
    assert originals.safe_name("../x\\y:z?.pdf") == "y_z_.pdf" and originals.safe_name("") == "未命名"
    assert originals.safe_name("长" * 200 + ".pdf") == "长" * 120 + ".pdf"


def test_too_big_or_switched_off_stores_no_original(conn, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(originals, "settings", lambda cfg=None: {"enabled": True, "max_mb": 1})
    big = _file(tmp_path, "大.pdf", b"x" * (1024 * 1024 + 1))
    assert originals.register(conn, big) == (None, "原件超过 1 MB，没有存。")
    monkeypatch.setattr(originals, "settings", lambda cfg=None: {"enabled": False, "max_mb": 100})
    assert originals.register(conn, _file(tmp_path, "小.pdf", b"small")) == (None, "")
    assert originals.register(conn, tmp_path / "没有这份.pdf")[0] is None
    assert _kb_count(conn) == 0


def test_a_successful_upload_moves_the_seed_into_the_cache(conn, tmp_path) -> None:
    bucket: dict = {}
    client = _bucket(bucket)
    data = b"%PDF-1.7 hollow glass"
    fid, said = originals.register(conn, _file(tmp_path, "GB-T 11944-2025.pdf", data), client=client)
    assert fid is not None and said == ""
    key = _row(conn, fid)["oss_key"]
    assert key == f"erpf/blobs/kb/{_sha(data)[:2]}/{_sha(data)}.pdf" and bucket[key] == data
    seed = originals.seed_path(_sha(data), "GB-T 11944-2025.pdf", cfg=client.cfg)
    cached = blobs.cache_path_for(client.cfg, key)
    assert cached.read_bytes() == data and not seed.exists() and not seed.parent.exists()


def test_upload_missing_only_touches_seeds_on_this_machine(conn, tmp_path) -> None:
    assert originals.upload_missing(conn) == (0, 0, ""), "没有要传的：一个字都不说"
    here, _ = originals.register(conn, _file(tmp_path, "本机的.pdf", b"here"), send=False)
    elsewhere = int(conn.execute(
        "INSERT INTO files(order_id, sha256, src_path, archive_path, kind, doc_kind, parse_status)"
        " VALUES(NULL, ?, ?, '', ?, ?, 'registered')",
        (_sha(b"there"), "C:/别的机器/数据盘/cache/kb/b/x/那边的.pdf", KB_ORIGINAL_KIND, KB_ORIGINAL_KIND)).lastrowid)
    conn.commit()
    assert originals.local_seed(_row(conn, here)) and not originals.local_seed(_row(conn, elsewhere))
    assert originals.upload_missing(conn) == (0, 0, oss.status_text()), "没配云存储：不算没传成"
    bucket: dict = {}
    assert originals.upload_missing(conn, client=_bucket(bucket)) == (1, 0, "原件补传：成功 1 份，没传成 0 份。")
    assert _row(conn, here)["oss_key"] and not _row(conn, elsewhere)["oss_key"]
    # 别的机器登记的那一行：这台机器有同一份就拿它补传，那一行记着的路径一个字不改
    ok, said = originals.upload(conn, elsewhere, path=str(_file(tmp_path, "这台的.pdf", b"there")),
                                client=_bucket(bucket))
    assert ok and _row(conn, elsewhere)["src_path"] == "C:/别的机器/数据盘/cache/kb/b/x/那边的.pdf"
    assert originals.upload(conn, elsewhere)[0], "已经在云端了"


def test_a_changed_seed_is_not_uploaded_and_counts_as_this_machines_failure(conn, tmp_path) -> None:
    fid, _ = originals.register(conn, _file(tmp_path, "原件.pdf", b"original"), send=False)
    seed = Path(_row(conn, fid)["src_path"])
    os.chmod(seed, stat.S_IREAD | stat.S_IWRITE)
    seed.write_bytes(b"tampered")
    ok, bad, said = originals.upload_missing(conn, client=_bucket({}))
    assert (ok, bad) == (0, 1) and said == ("原件补传：成功 0 份，没传成 1 份。　没传成的原因："
                                            f"{blobs.KB_CONTENT_MISMATCH_SAID.rstrip('。')}（1 份）")
    assert not _row(conn, fid)["oss_key"]


# ---------------------------------------------------------------- 一页挂着的原件

def test_describe_has_two_kinds_of_evidence(conn, tmp_path, monkeypatch) -> None:
    data = b"%PDF-1.7 a real original"
    page = _page(conn, "中空玻璃")
    ok, _said = originals.attach_path(conn, page, _file(tmp_path, "GB-T 11944.pdf", data))
    assert ok
    page = _fresh(conn, page)
    got = originals.describe(conn, [page])[page.id]
    assert got is not None and not got.legacy and got.visible and got.name == "GB-T 11944.pdf"
    assert originals.cell(got) == f"GB-T 11944.pdf　{size_text(len(data))}" and originals.cloud_text(got) == "还没上云"
    assert got.to_dict() == {"file_id": got.file_id, "name": "GB-T 11944.pdf", "size_text": size_text(len(data)),
                             "on_cloud": False, "preview": got.preview}
    # 还停在 1.13.0 的电脑把那一行改了类型：存过原件指纹的页从此「未提供」
    conn.execute("UPDATE files SET doc_kind = 'contract' WHERE id = ?", (got.file_id,))
    conn.commit()
    assert originals.describe(conn, [page])[page.id] is None and originals.cell(None) == "未提供"
    # 老页（2026-10-13 起从资源页拖来的）挂着业务那一行：照摆；来历里的指纹对不上就「未提供」
    biz = _file(tmp_path, "报价说明.txt", b"business file")
    bid = int(conn.execute("INSERT INTO files(sha256, src_path, kind, doc_kind, parse_status) VALUES(?,?,?,?,?)",
                           (_sha(b"business file"), str(biz), "doc", "other", "registered")).lastrowid)
    conn.commit()
    good = _page(conn, "报价说明", source_ref=source_ref_of("报价说明.txt", _sha(b"business file")[:12]), file_id=bid)
    bad = _page(conn, "报价说明二", source_ref=source_ref_of("报价说明.txt", "0" * 12), file_id=bid)
    got = originals.describe(conn, [good, bad])
    assert got[good.id] is not None and got[good.id].legacy and got[bad.id] is None
    _as(monkeypatch, Identity("czhid", "pro", "cloud", "jxqc", caps=(), limits=(limits.KB_HIDDEN,)))
    kb_page = _page(conn, "另一份")
    _as(monkeypatch, ALL)
    originals.attach_path(conn, kb_page, _file(tmp_path, "另一份.pdf", b"another"))
    _as(monkeypatch, Identity("czhid", "pro", "cloud", "jxqc", caps=(), limits=(limits.KB_HIDDEN,)))
    hidden = originals.describe(conn, [_fresh(conn, kb_page)])[kb_page.id]
    assert hidden is not None and not hidden.visible
    assert originals.cell(hidden) == "未提供" and originals.cloud_text(hidden) == ""


# ---------------------------------------------------------------- 认法

def test_match_existing_four_ways_first_hit_wins(conn, tmp_path) -> None:
    data = b"same content"
    sha = _sha(data)
    by_fp = _page(conn, "按指纹", kind="reference", source_ref=source_ref_of("旧名.pdf", sha[:12]))
    got, why = originals.match_existing(conn, owner="", sha=sha, name="新名.pdf")
    assert not why and got.how == originals.FINGERPRINT and [p.db_id for p in got.pages] == [by_fp.db_id]
    assert got.missing and got.page.db_id == by_fp.db_id
    by_name = _page(conn, "标准加工工艺", kind="reference", source_ref="从文件导入：标准加工工艺.doc")
    got, _ = originals.match_existing(conn, owner="", sha=sha, name="标准加工工艺.docx")
    assert got.how == originals.FINGERPRINT, "第一条认上就停"
    got, _ = originals.match_existing(conn, owner="", sha=_sha(b"x"), name="标准加工工艺.docx")
    assert got.how == originals.FILENAME and [p.db_id for p in got.pages] == [by_name.db_id]
    assert originals.match_existing(conn, owner="czme", sha=_sha(b"x"), name="标准加工工艺.docx") == (None, ""), \
        "只看同一归属"
    by_orig = _page(conn, "按原件指纹")
    classify.note_original(conn, [by_orig], sha256=_sha(b"labelled"), name="l.pdf")
    got, _ = originals.match_existing(conn, owner="", sha=_sha(b"labelled"), name="随便.pdf")
    assert got.how == originals.ORIGINAL and [p.db_id for p in got.pages] == [by_orig.db_id]
    text = "第一条  中空玻璃\n第二条 钢化玻璃"
    same = _page(conn, "交货说明", kind="reference", body=text)
    got, _ = originals.match_existing(conn, owner="", sha=_sha(b"y"), name="交货.pdf", title="交货说明",
                                      body="第一条 中空玻璃 第二条 钢化玻璃", steps=(originals.SAME_TEXT,))
    assert got.how == originals.SAME_TEXT and got.page.db_id == same.db_id
    assert originals.match_existing(conn, owner="", sha=_sha(b"y"), name="交货.pdf", title="交货说明",
                                    body="第一条 中空玻璃", steps=(originals.SAME_TEXT,)) == (None, "")
    originals.attach_path(conn, same, _file(tmp_path, "交货.pdf", b"y"))
    assert originals.match_existing(conn, owner="", sha=_sha(b"z"), name="交货.pdf", title="交货说明",
                                    body=text, steps=(originals.SAME_TEXT,)) == (None, ""), "有原件的不算 ④"
    assert slugify("交货说明") == same.slug
    assert originals.same_file_name("a.DOC", "A.docx") and originals.same_file_name("Ａ.doc", "a.doc")
    assert not originals.same_file_name("a.pdf", "a.docx") and not originals.same_file_name("", "a.doc")


def test_match_existing_pools_content_evidence_and_trusts_a_name_only_without_contrary_evidence(conn, tmp_path) -> None:
    """2026-11-08 复核改的三处：
    ①② 一起看——① 认出一页要点、② 认出全文那一页，两页都交出来（原先 ① 认出要点就停，`import_item` 以为全文不在、再存一份）；
    页挂着的就是记着这份内容的那一行原件也算（分类行不在时也认得出），但分类行记着的是另一份的不算；
    ③ 只凭名字：这一页自己的证据（记着的原件指纹、挂着的原件）说是另一份内容的不算——同名的新版本要导得进来；
    ④ 认调用方交的 slug（「从文件导入」的国标页按标准号起 slug，照标题现算的那一个对不上它）。"""
    data = b"same document"
    sha = _sha(data)
    summary = _page(conn, "工艺手册（要点）", source_ref=source_ref_of("工艺手册.docx", sha[:12]))
    full = _page(conn, "工艺手册", kind="reference", source_ref="从文件导入：工艺手册.docx")
    classify.note_original(conn, [full], sha256=sha, name="工艺手册.docx")
    got, why = originals.match_existing(conn, owner="", sha=sha, name="工艺手册.docx")
    assert not why and got.how == originals.FINGERPRINT
    assert sorted(p.db_id for p in got.pages) == sorted([summary.db_id, full.db_id]) and got.page.db_id == full.db_id
    # 分类行不在：页挂着的那一行原件就是这份内容，照样认得出全文那一页
    fid, _said = originals.register(conn, _file(tmp_path, "工艺手册.docx", data), send=False)
    store.set_file(conn, [full.db_id], fid, gate=False)
    conn.execute("DELETE FROM knowledge_labels")
    conn.commit()
    got, _ = originals.match_existing(conn, owner="", sha=sha, name="随便.docx", steps=(originals.ORIGINAL,))
    assert got is not None and got.how == originals.ORIGINAL and [p.db_id for p in got.pages] == [full.db_id]
    # 分类行记着的原件是另一份（那一行被还停在 1.13.0 的电脑回传改过内容）：挂着它不算证据
    classify.note_original(conn, [full], sha256=_sha(b"older content"), name="工艺手册.docx")
    assert originals.match_existing(conn, owner="", sha=sha, name="随便.docx",
                                    steps=(originals.ORIGINAL,)) == (None, "")
    # ③：名字一样、自己挂着的原件是另一份内容——同名的新版本，不算认上
    named = _page(conn, "规程", kind="reference", source_ref="从文件导入：规程.docx")
    ok, _said = originals.attach_path(conn, named, _file(tmp_path / "v1", "规程.docx", b"version one"))
    assert ok
    assert originals.match_existing(conn, owner="", sha=_sha(b"version two"), name="规程.docx") == (None, "")
    conn.execute("DELETE FROM knowledge_labels")
    conn.commit()
    assert originals.match_existing(conn, owner="", sha=_sha(b"version two"), name="规程.docx") == (None, ""), \
        "分类行不在时照挂着的原件那一行认"
    loose = _page(conn, "老规程", kind="reference", source_ref="从文件导入：老规程.doc")
    got, _ = originals.match_existing(conn, owner="", sha=_sha(b"whatever"), name="老规程.docx")
    assert got is not None and got.how == originals.FILENAME and got.page.db_id == loose.db_id, "没有证据的老页照旧认"
    # ④：认交进来的 slug
    std = _page(conn, "GB/T 99999.2-2025 钢化玻璃", kind="reference", body="5.1 尺寸偏差\n5.2 边部加工")
    conn.execute("UPDATE knowledge_pages SET slug = 'gb-t-99999-2-2025' WHERE id = ?", (std.db_id,))
    conn.commit()
    assert originals.match_existing(conn, owner="", sha=_sha(b"std"), name="x.docx", title=std.title, body=std.body,
                                    steps=(originals.SAME_TEXT,)) == (None, ""), "照标题现算的 slug 对不上"
    got, _ = originals.match_existing(conn, owner="", sha=_sha(b"std"), name="x.docx", title=std.title, body=std.body,
                                      steps=(originals.SAME_TEXT,), slugs=("gb-t-99999-2-2025",))
    assert got is not None and got.how == originals.SAME_TEXT and got.page.db_id == std.db_id


def test_attach_path_gates_company_pages_and_a_new_file_gets_its_own_row(conn, tmp_path, monkeypatch) -> None:
    company = _page(conn, "公司的页")
    mine = _page(conn, "我的页", owner="czme")
    before = dict(conn.execute("SELECT status, updated_at, updated_by FROM knowledge_pages WHERE id = ?",
                               (company.db_id,)).fetchone())
    _as(monkeypatch, Identity("czme", "pro", "cloud", "jxqc", caps=()))
    assert originals.attach_path(conn, company, _file(tmp_path, "a.pdf", b"a")) == (
        False, "没有「维护知识库」权限，原件没有挂上。")
    assert _kb_count(conn) == 0, "没权限：一行都不登记"
    ok, said = originals.attach_path(conn, mine, _file(tmp_path, "b.pdf", b"b"))
    assert ok and said.startswith("已给「我的页」挂上原件「b.pdf」。")
    _as(monkeypatch, ALL)
    ok, _ = originals.attach_path(conn, company, _file(tmp_path, "c.pdf", b"c"))
    first = _fresh(conn, company).file_id
    ok2, _ = originals.attach_path(conn, company, _file(tmp_path, "d.pdf", b"d"))
    second = _fresh(conn, company).file_id
    assert ok and ok2 and first != second and _row(conn, first)["doc_kind"] == KB_ORIGINAL_KIND, "换一份：旧行不动"
    assert classify.load(conn).label_of(company).orig_sha256 == _sha(b"d")
    after = dict(conn.execute("SELECT status, updated_at, updated_by FROM knowledge_pages WHERE id = ?",
                              (company.db_id,)).fetchone())
    assert after == before, "挂原件不是改内容：状态、最后改的人都不动"
    loose = Page(slug="x", title="还没存进库的页", body="正文")
    assert originals.attach_path(conn, loose, _file(tmp_path, "e.pdf", b"e")) == (False, originals.NOT_DB_PAGE_SAID)


def test_open_copy_is_a_read_only_copy_outside_the_cache(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(originals, "open_root", lambda: tmp_path / "open")
    src = _file(tmp_path, "1a2b3c.bin", b"cached bytes")
    path, said = originals.open_copy(src, "钢化工艺.docx")
    got = Path(path)
    assert said == "" and got.parent.parent == tmp_path / "open" and got.name == "钢化工艺.docx"
    assert got.read_bytes() == b"cached bytes" and not _writable(got) and _writable(src)
    assert originals.open_copy(src, "钢化工艺.docx")[0] == path, "同一份再开：同一个副本"
    assert originals.open_copy(tmp_path / "没有.pdf", "x.pdf") == ("", originals.NO_SEED_SAID)
    # 能带宏的老格式交给 Word 的那一份要带「来自网络」标记（先打标记再置只读）；复用已有的只读副本时也补上
    old = _file(tmp_path, "9f8e.bin", b"\xd0\xcf\x11\xe0 macro doc")
    copy, said = originals.open_copy(old, "带宏.doc")
    assert said == "" and Path(copy).name == "带宏.doc" and not _writable(copy)
    if _WIN:
        assert "ZoneId=3" in _zone(copy), "交给 Word 的老格式副本没有标记：不进受保护的视图"
        os.chmod(copy, stat.S_IREAD | stat.S_IWRITE)
        os.remove(copy + ":Zone.Identifier")
        os.chmod(copy, stat.S_IREAD)
        assert _zone(copy) == ""
    again, said = originals.open_copy(old, "带宏.doc")
    assert again == copy and said == "" and not _writable(again)
    if _WIN:
        assert "ZoneId=3" in _zone(again), "复用已有的那一份只读副本：标记照样补上"


# ---------------------------------------------------------------- 补原件工具的计划

#: `D:\明言大脑资料备份\国标与工艺资料\原件\` 里的真实文件名（2026-11-08 列的）
REAL_NAMES = {
    "hollow": "01 中空玻璃GbT 11944-2025-.pdf",
    "laminated": "03 夹层玻璃GB_T 15763.3-2025(2).pdf",
    "safety": "GB 46030-2025 建筑用安全玻璃安全技术要求.pdf",
    "tempered": "GB-T 15763.2-2025 建筑用安全玻璃 第2部分 钢化玻璃（Word 版，原名20260824150703_7710）.docx",
    "fire": "防火玻璃 GBT+15763.1-2025(1)(2).pdf",
    "cutting": "1.切割工艺作业指导书.docx",
    "tempering": "6.钢化工艺作业指导书-已修改2025.5.10最新.docx",
    "craft": "标准加工工艺（锦绣前程）.docx",
    "blank": "玻璃深加工厂标准加工工艺（通用空白版）.docx",
}


def test_standard_codes_are_found_anywhere_in_real_file_names() -> None:
    assert [originals.standard_code(REAL_NAMES[k]) for k in ("hollow", "laminated", "safety", "tempered", "fire")] == \
        ["GB/T 11944", "GB/T 15763.3", "GB 46030", "GB/T 15763.2", "GB/T 15763.1"]
    assert originals.standard_code("GB/T 11944-2025 中空玻璃") == "GB/T 11944"
    assert originals.standard_code("JC/T 2071-2011") == "JC/T 2071" and originals.standard_code("钢化工艺") == ""
    assert originals.norm_title(REAL_NAMES["craft"]) == originals.norm_title("标准加工工艺（锦绣前程）")
    assert originals.norm_title("3.钻孔工艺作业指导书(1).docx") == originals.norm_title("钻孔工艺作业指导书")


def test_plan_backfill_matches_real_names_uniquely_and_writes_nothing(conn, tmp_path) -> None:
    files = {k: _file(tmp_path, name, f"内容 {k}".encode()) for k, name in REAL_NAMES.items()}
    hollow = _page(conn, "GB/T 11944-2025 中空玻璃", kind="reference", source_ref="从文件导入：GB-T 11944.pdf")
    summary = _page(conn, "GB/T 11944-2025 中空玻璃（要点）")
    laminated = _page(conn, "GB/T 15763.3-2025 建筑用安全玻璃 第3部分：夹层玻璃", kind="reference")
    safety = _page(conn, "GB 46030-2025 建筑用安全玻璃安全技术要求", kind="reference")
    tempered = _page(conn, "GB/T 15763.2-2025 建筑用安全玻璃 第2部分：钢化玻璃", kind="reference")
    fire = _page(conn, "GB/T 15763.1-2025 建筑用安全玻璃 第1部分：防火玻璃", kind="reference")
    cutting = _page(conn, "切割工艺作业指导书", kind="reference", source_ref="从文件导入：1.切割工艺作业指导书.doc")
    tempering = _page(conn, "钢化工艺作业指导书-已修改2025.5.10最新", kind="reference",
                      source_ref="从文件导入：6.钢化工艺作业指导书-已修改2025.5.10最新.doc")
    craft = _page(conn, "标准加工工艺（锦绣前程）", kind="reference")
    originals.attach_path(conn, tempering, _file(tmp_path, "已经挂了.docx", b"attached"))
    counts = [conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("files", "knowledge_pages",
                                                                                  "knowledge_labels")]
    plan = originals.plan_backfill(conn, [files[k] for k in REAL_NAMES])
    by = {row.name: row for row in plan}
    want = {"hollow": (hollow, "code"), "laminated": (laminated, "code"), "safety": (safety, "code"),
            "tempered": (tempered, "code"), "fire": (fire, "code"), "cutting": (cutting, originals.FILENAME),
            "craft": (craft, "title")}
    for key, (page, how) in want.items():
        row = by[REAL_NAMES[key]]
        assert row.page is not None and row.page.db_id == page.db_id and row.how == how, (key, row)
    assert [p.db_id for p in by[REAL_NAMES["hollow"]].followers] == [summary.db_id], "要点页跟着全文页"
    assert by[REAL_NAMES["tempering"]].page is None and by[REAL_NAMES["tempering"]].said.endswith("已经有原件了。")
    assert by[REAL_NAMES["blank"]].page is None and by[REAL_NAMES["blank"]].said == "没认出是哪一页。"
    assert counts == [conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                      for t in ("files", "knowledge_pages", "knowledge_labels")], "只读，一个字不写"
    # 只认唯一：两份文件认到同一页、一份文件认出好几页，一律不配
    copy = _file(tmp_path, "防火玻璃 GBT+15763.1-2025.pdf", b"another copy")
    twice = originals.plan_backfill(conn, [files["fire"], copy])
    assert all(r.page is None and r.said.startswith("好几份文件都认到") for r in twice)
    _page(conn, "GB 46030-2025 建筑用安全玻璃安全技术要求（2）", kind="reference")
    (many,) = originals.plan_backfill(conn, [files["safety"]])
    assert many.page is None and many.said.startswith("认出好几页：")
    # ④ 全文逐字相同：给了读全文的办法才跑
    same = _page(conn, "交货说明", kind="reference", body="这一份的全文")
    txt = _file(tmp_path, "交货（终版）.txt", b"whatever")
    assert originals.plan_backfill(conn, [txt])[0].page is None
    (row,) = originals.plan_backfill(conn, [txt], read_text=lambda _p: "这一份的全文")
    assert row.page.db_id == same.db_id and row.how == originals.SAME_TEXT


# ---------------------------------------------------------------- 电脑版每轮补传

def test_the_sweep_pushes_this_machines_originals_first_and_counts_only_its_own_failures(monkeypatch) -> None:
    """`_BlobSweepWorker`：先 `originals.upload_missing`（只挑种子在本机的），再 `blobs.upload_pending`（不碰 kb 行）；
    两边的数并成一份交给底栏。业务文件那边没事可做时只说原件那一句。"""
    from activity.main_window import _BlobSweepWorker

    order: list[str] = []
    kb = {"got": (1, 1, "原件补传：成功 1 份，没传成 1 份。")}
    biz = {"got": (0, 0, "没有待上传的文件，全都在云端了。")}

    def upload_missing(_conn, **kw):
        assert callable(kw.get("should_stop"))
        order.append("kb")
        return kb["got"]

    def upload_pending(_conn, **kw):
        order.append("biz")
        return biz["got"]

    monkeypatch.setattr("bll.knowledge.originals.upload_missing", upload_missing)
    monkeypatch.setattr("bll.store.blobs.upload_pending", upload_pending)

    def run() -> tuple:
        got: list[tuple] = []
        worker = _BlobSweepWorker()
        worker.done.connect(lambda *a: got.append(a))
        worker.run()
        return got[-1]

    assert run() == (1, 1, "原件补传：成功 1 份，没传成 1 份。", "") and order == ["kb", "biz"]
    biz["got"] = (2, 0, "补传完成：成功 2 份，没传成 0 份。")
    assert run() == (3, 1, "补传完成：成功 2 份，没传成 0 份。　原件补传：成功 1 份，没传成 1 份。", "")
    kb["got"] = (0, 0, "")
    assert run() == (2, 0, "补传完成：成功 2 份，没传成 0 份。", ""), "原件那边没事：一个字都不多说"
