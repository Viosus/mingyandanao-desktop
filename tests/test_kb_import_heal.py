# -*- coding: utf-8 -*-
"""拖进 / 导入「公司知识」时存原件、放进文件夹、认出导过的就补原件（`doc_digest.import_item` / `maintain.import_document`，2026-11-08）。

锁（计划第二、四节）：
- 全文页与要点页共用一行原件；资源页拖来的拷一份进知识分区、业务那一行一个字不动；看不见的资源页编号一份都不取件；
- 认法 ①（来历里的内容指纹，名字换了也认）②（分类行记着的原件指纹）③（「从文件导入：名」只差 .doc/.docx，要「维护知识库」，
  没有就只说已有、不另存也不补）④（同 slug 的参考资料、全文逐字相同）：认上了只补原件、不另存；④ 正文不同照另存；
- 1.13.0 上被删掉 / 改了类型的那一行：再拖同一份进来，页挂回一行新的知识库原件；别的机器登记、没上云的那一行，这台拖同一份进来就补传；
- 停下 / 读不出：一行原件都不留；选了文件夹：两页落在那个文件夹、原件指纹记上；AI 那条路（`heal=False`）认上了只报、一个字不写；
- 两张分类表不在：导入照常、结果句里不多一句。
模型一律是假的（`chat_fn` 打桩），OSS 是 MockTransport 的假桶或者干脆没配（conftest 隔离）。
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.auth import limits  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.knowledge import classify, maintain, originals, store  # noqa: E402
from bll.knowledge import doc_digest as D  # noqa: E402
from bll.knowledge.model import Page  # noqa: E402
from bll.store import db, oss  # noqa: E402
from bll.store.customer_overview import KB_ORIGINAL_KIND  # noqa: E402

SOURCE = ("钢化玻璃加工要求\n"
          "1、钢化炉最大加工尺寸 3600×22000mm，最小 300×400mm。\n"
          "2、中空玻璃间隔条用 12A 铝条，充氩气。\n")
GOOD = {"summary": "钢化与中空玻璃的加工要求。",
        "points": ["钢化炉最大加工尺寸 3600×22000mm，最小 300×400mm", "中空玻璃间隔条用 12A 铝条，充氩气"]}
_CFG = {"enabled": True, "endpoint": "oss-cn-beijing.aliyuncs.com", "bucket": "erpf-private-test",
        "access_key_id": "AK_TEST", "access_key_secret": "SK_TEST", "key_prefix": "erpf/blobs/",
        "signed_url_ttl_s": 900}


class _Result:
    def __init__(self, content: str, *, stopped: bool = False) -> None:
        self.content, self.stopped, self.truncated = content, stopped, False


def _chat(reply=GOOD, *, stopped: bool = False):
    calls: list[str] = []

    def fn(messages, **_kw):
        calls.append(messages[0]["content"])
        return _Result(json.dumps(reply, ensure_ascii=False), stopped=stopped)

    fn.calls = calls
    return fn


def _bucket(store_: dict) -> oss.OssClient:
    def handler(request: httpx.Request) -> httpx.Response:
        key = request.url.path.lstrip("/")
        if request.method == "PUT":
            store_[key] = request.read()
            return httpx.Response(200)
        if request.method == "HEAD":
            return httpx.Response(200 if key in store_ else 404)
        return httpx.Response(404)

    return oss.OssClient(oss.OssConfig.from_dict(_CFG), transport=httpx.MockTransport(handler))


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "heal.db"))
    yield c
    c.close()


def _txt(tmp_path, name: str = "钢化工艺.txt", text: str = SOURCE) -> Path:
    p = tmp_path / "in" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def _sha(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _pages(conn) -> list[Page]:
    got, why = store.list_pages(conn, owner=None)
    assert not why
    return got


def _kb_rows(conn) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM files WHERE doc_kind = ? ORDER BY id",
                                          (KB_ORIGINAL_KIND,)).fetchall()]


def _as(monkeypatch, ident) -> None:
    monkeypatch.setattr("bll.auth.service.current_identity", lambda: ident)


def test_full_and_summary_share_one_original_and_land_in_the_chosen_folder(conn, tmp_path, monkeypatch) -> None:
    bucket: dict = {}
    monkeypatch.setattr(oss, "load_client", lambda *a, **k: _bucket(bucket))
    craft, _ = classify.add_folder(conn, "pages", "工艺")
    src = _txt(tmp_path)
    out = D.import_item(conn, D.Item(name="钢化工艺.txt", path=str(src)), chat_fn=_chat(), folder_id=craft)
    assert out.ok and out.saved == 2 and "原件" not in out.said, out.said
    (kb,) = _kb_rows(conn)
    assert out.original_id == kb["id"] and kb["sha256"] == _sha(src) and kb["oss_key"].startswith("erpf/blobs/kb/")
    pages = _pages(conn)
    assert {p.file_id for p in pages} == {kb["id"]} and sorted(p.db_id for p in pages) == sorted(out.new_ids)
    shelf = classify.load(conn)
    for p in pages:
        assert shelf.folder_of(p) == craft and shelf.label_of(p).orig_sha256 == _sha(src)
        assert shelf.label_of(p).orig_name == "钢化工艺.txt"


def test_without_a_cloud_the_pages_still_come_in_and_the_note_says_so(conn, tmp_path) -> None:
    out = D.import_item(conn, D.Item(name="钢化工艺.txt", path=str(_txt(tmp_path))), chat_fn=_chat())
    assert out.ok and out.saved == 2
    assert out.said.endswith("；原件还没上云：云存储未启用：还没配置云存储的桶名（oss.yaml 的 bucket 还是占位符）。"), out.said
    assert len(_kb_rows(conn)) == 1 and not _kb_rows(conn)[0]["oss_key"]


def test_an_industry_page_never_files_into_a_company_folder(conn, tmp_path) -> None:
    craft, _ = classify.add_folder(conn, "pages", "工艺")
    src = _txt(tmp_path, "GB-T 11944-2025 中空玻璃.txt")
    out = D.import_item(conn, D.Item(name=src.name, path=str(src)), chat_fn=_chat(), folder_id=craft)
    (page,) = _pages(conn)
    shelf = classify.load(conn)
    assert out.ok and classify.section_of(page) == "industry" and shelf.folder_of(page) == 0
    assert shelf.label_of(page).orig_sha256 == _sha(src), "原件指纹照记"


def test_a_library_file_is_copied_in_and_a_hidden_one_is_refused(conn, tmp_path, monkeypatch) -> None:
    cached = _txt(tmp_path, "0f3a.bin")
    oid = int(conn.execute("INSERT INTO orders(customer, status) VALUES('冠鲁', 'collecting')").lastrowid)
    bid = int(conn.execute("INSERT INTO files(order_id, sha256, src_path, kind, doc_kind, parse_status)"
                           " VALUES(?, ?, ?, 'doc', 'other', 'registered')", (oid, _sha(cached), "D:/x.txt")).lastrowid)
    conn.commit()
    before = dict(conn.execute("SELECT * FROM files WHERE id = ?", (bid,)).fetchone())
    fetched: list[int] = []

    def materialize(_c, row, **_k):
        fetched.append(row["id"])
        return str(cached), ""

    monkeypatch.setattr("bll.store.blobs.materialize", materialize)
    _as(monkeypatch, Identity("czwds", "pro", "cloud", "jxqc", caps=(), limits=(limits.CONFIRMED_ONLY,)))
    out = D.import_item(conn, D.Item(name="报价说明.txt", file_id=bid), chat_fn=_chat())
    assert not out.ok and out.said == f"「报价说明.txt」没导入：{D.HIDDEN_SAID}" and fetched == []
    _as(monkeypatch, Identity("", "admin", "standalone"))
    out = D.import_item(conn, D.Item(name="报价说明.txt", file_id=bid), chat_fn=_chat())
    assert out.ok and fetched == [bid] and out.original_id not in (None, bid)
    assert {p.file_id for p in _pages(conn)} == {out.original_id}
    assert dict(conn.execute("SELECT * FROM files WHERE id = ?", (bid,)).fetchone()) == before, "业务那一行一个字不动"


def test_a_stopped_or_unreadable_import_leaves_no_original_row(conn, tmp_path) -> None:
    out = D.import_item(conn, D.Item(name="钢化工艺.txt", path=str(_txt(tmp_path))), chat_fn=_chat(stopped=True))
    assert out.stopped and _pages(conn) == [] and _kb_rows(conn) == []
    bad = tmp_path / "in" / "x.bin"
    bad.write_bytes(b"\x00\x01\x02\x03" * 200)
    out = D.import_item(conn, D.Item(name="x.bin", path=str(bad)), chat_fn=_chat())
    assert not out.ok and _pages(conn) == [] and _kb_rows(conn) == []


# ---------------------------------------------------------------- 四条认法

def test_way_one_fingerprint_heals_a_page_that_lost_its_original(conn, tmp_path) -> None:
    src = _txt(tmp_path)
    first = D.import_item(conn, D.Item(name="钢化工艺.txt", path=str(src)), chat_fn=_chat())
    renamed = _txt(tmp_path, "钢化工艺（定稿）.txt")
    chat = _chat()
    out = D.import_item(conn, D.Item(name=renamed.name, path=str(renamed)), chat_fn=chat)
    assert out.ok and out.saved == 0 and chat.calls == [], "认出导过：不读不问模型"
    assert out.said.startswith(f"「{renamed.name}」导入过了（编号 ") and "补上了原件" not in out.said
    # 1.13.0 那几台改了那一行的类型：页的原件从此「未提供」；再拖同一份进来挂回一行新的知识库原件
    conn.execute("UPDATE files SET doc_kind = 'contract' WHERE id = ?", (first.original_id,))
    conn.commit()
    out = D.import_item(conn, D.Item(name=src.name, path=str(src)), chat_fn=_chat())
    assert "补上了原件" in out.said and out.saved == 0
    (kb,) = _kb_rows(conn)
    assert kb["id"] != first.original_id and {p.file_id for p in _pages(conn)} == {kb["id"]}
    # 那一行被删了：同样补回
    conn.execute("DELETE FROM files WHERE id = ?", (kb["id"],))
    conn.commit()
    out = D.import_item(conn, D.Item(name=src.name, path=str(src)), chat_fn=_chat())
    assert "补上了原件" in out.said and len(_kb_rows(conn)) == 1 and len(_pages(conn)) == 2


def test_way_two_original_fingerprint_on_the_label(conn, tmp_path) -> None:
    src = _txt(tmp_path, "工艺手册.txt")
    full = Page(slug="", title="工艺手册", body=SOURCE, kind="reference", doc_kind="参考资料")
    summary = Page(slug="", title="工艺手册（要点）", body="要点。", kind="doc")
    for p in (full, summary):
        assert store.add_page(conn, p, updated_by="t")[0]
    classify.note_original(conn, [full, summary], sha256=_sha(src), name="工艺手册.txt")
    out = D.import_item(conn, D.Item(name="随便起的名字.txt", path=str(src)), chat_fn=_chat())
    assert out.said.startswith(f"「随便起的名字.txt」导入过了（编号 {summary.db_id}、{full.db_id}），补上了原件。")
    assert {p.file_id for p in _pages(conn)} == {out.original_id} and len(_pages(conn)) == 2


def test_way_three_file_name_needs_kb_edit_and_never_saves_another_copy(conn, tmp_path, monkeypatch) -> None:
    old = Page(slug="", title="标准加工工艺", body="老的全文。", kind="reference",
               source_ref="从文件导入：标准加工工艺.doc")
    assert store.add_page(conn, old, updated_by="t")[0]
    src = _txt(tmp_path, "标准加工工艺.docx", "不一样的内容")
    _as(monkeypatch, Identity("czme", "pro", "cloud", "jxqc", caps=()))
    chat = _chat()
    out = D.import_item(conn, D.Item(name=src.name, path=str(src)), chat_fn=chat)
    assert out.said == f"「标准加工工艺.docx」：已有「标准加工工艺」（编号 {old.db_id}）。"
    assert _kb_rows(conn) == [] and len(_pages(conn)) == 1 and chat.calls == []
    _as(monkeypatch, Identity("", "admin", "standalone"))
    out = D.import_item(conn, D.Item(name=src.name, path=str(src)), chat_fn=chat)
    assert out.said.startswith(f"「标准加工工艺.docx」：已有「标准加工工艺」（编号 {old.db_id}），补上了原件。")
    assert len(_pages(conn)) == 1 and store.pages_of(conn, [old.db_id])[0].file_id == out.original_id
    assert chat.calls == [], "③ 不写要点"


def test_way_four_same_text_heals_and_a_different_text_is_saved_anew(conn, tmp_path) -> None:
    src = _txt(tmp_path, "交货说明.txt")
    full = D.read_full(src, src.name)
    same = Page(slug="", title=full.title, body=full.body.replace("\n", "  \n"), kind="reference")
    assert store.add_page(conn, same, updated_by="t")[0]
    out = D.import_item(conn, D.Item(name=src.name, path=str(src)), chat_fn=_chat())
    assert out.said.startswith(f"「交货说明.txt」：已有「交货说明」（编号 {same.db_id}），补上了原件，记下了要点")
    assert store.pages_of(conn, [same.db_id])[0].file_id == out.original_id and len(_pages(conn)) == 2
    other = _txt(tmp_path / "b", "交货说明.txt", SOURCE + "3、新加的一条。\n")
    out = D.import_item(conn, D.Item(name=other.name, path=str(other)), chat_fn=_chat())
    assert out.saved == 2 and len(_pages(conn)) == 4, "正文不同：照另存"


def test_the_ai_path_only_reports_and_writes_nothing(conn, tmp_path) -> None:
    src = _txt(tmp_path)
    first = D.import_item(conn, D.Item(name=src.name, path=str(src)), chat_fn=_chat())
    conn.execute("UPDATE knowledge_pages SET file_id = NULL")
    conn.commit()
    before = [dict(r) for r in conn.execute("SELECT * FROM files ORDER BY id").fetchall()]
    out = D.import_item(conn, D.Item(name=src.name, path=str(src)), chat_fn=_chat(), heal=False)
    assert out.ok and out.said.startswith(f"「{src.name}」：已有「") and out.said.endswith("。")
    assert "补上" not in out.said and out.original_id is None and first.original_id
    assert [dict(r) for r in conn.execute("SELECT * FROM files ORDER BY id").fetchall()] == before
    assert {p.file_id for p in _pages(conn)} == {None}


def test_another_machines_unuploaded_row_is_pushed_from_this_copy(conn, tmp_path, monkeypatch) -> None:
    src = _txt(tmp_path)
    D.import_item(conn, D.Item(name=src.name, path=str(src)), chat_fn=_chat())
    (kb,) = _kb_rows(conn)
    conn.execute("UPDATE files SET src_path = ? WHERE id = ?", ("C:/别的机器/数据盘/cache/kb/x/y/钢化工艺.txt", kb["id"]))
    conn.commit()
    bucket: dict = {}
    monkeypatch.setattr(oss, "load_client", lambda *a, **k: _bucket(bucket))
    out = D.import_item(conn, D.Item(name=src.name, path=str(src)), chat_fn=_chat())
    assert out.said.startswith(f"「{src.name}」") and "没有再导" not in out.said, out.said
    (kb2,) = _kb_rows(conn)
    assert kb2["id"] == kb["id"] and kb2["oss_key"] and bucket[kb2["oss_key"]] == src.read_bytes()
    assert kb2["src_path"] == "C:/别的机器/数据盘/cache/kb/x/y/钢化工艺.txt"


def test_missing_label_tables_change_nothing_in_the_import_sentence(conn, tmp_path) -> None:
    conn.execute("DROP TABLE knowledge_labels")
    conn.execute("DROP TABLE knowledge_folders")
    conn.commit()
    out = D.import_item(conn, D.Item(name="钢化工艺.txt", path=str(_txt(tmp_path))), chat_fn=_chat(), folder_id=3)
    assert out.ok and out.saved == 2 and classify.MISSING_SAID not in out.said and "文件夹" not in out.said
    assert {p.file_id for p in _pages(conn)} == {out.original_id}


def test_import_document_registers_the_original_and_knows_it_next_time(conn, tmp_path) -> None:
    import docx

    doc = docx.Document()
    doc.add_paragraph("一、钢化要求")
    doc.add_paragraph("钢化炉最大加工尺寸 3600×22000mm，最小 300×400mm。")
    doc.add_paragraph("二、中空要求")
    doc.add_paragraph("中空玻璃间隔条用 12A 铝条，充氩气。")
    path = tmp_path / "工艺.docx"
    doc.save(str(path))
    craft, _ = classify.add_folder(conn, "pages", "工艺")
    said = maintain.import_file(conn, path, rules=False, who="t", folder_id=craft)
    (page,) = _pages(conn)
    (kb,) = _kb_rows(conn)
    assert page.file_id == kb["id"] and kb["sha256"] == _sha(path), said
    shelf = classify.load(conn)
    assert shelf.folder_of(page) == craft and shelf.label_of(page).orig_sha256 == _sha(path)
    again = maintain.import_file(conn, path, rules=False, who="t")
    assert again.startswith(f"「工艺.docx」：已有「{page.title}」（编号 {page.db_id}）。"), again
    assert again.endswith("原件还没上云：云存储未启用：还没配置云存储的桶名（oss.yaml 的 bucket 还是占位符）。"),         "原件在、只是还没上云：拿这一份补传，没配云存储照说"
    assert len(_pages(conn)) == 1 and len(_kb_rows(conn)) == 1


# ---------------------------------------------------------------- 2026-11-08 复核：再拖进来不多一份、新版本导得进来

def _docx(path: Path, *paras: str) -> Path:
    import docx

    doc = docx.Document()
    for text in paras:
        doc.add_paragraph(text)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    return path


def _full_pages(conn) -> list[Page]:
    return [p for p in _pages(conn) if p.kind == "reference"]


#: 不带数字的要点（原文里没有 3600 这类数的几份文件也写得成要点）
PLAIN = {"summary": "这份文件的要点。", "points": ["送货上门"]}


def test_a_document_from_file_then_dragged_twice_keeps_one_full_page(conn, tmp_path) -> None:
    """「从文件导入」过的一份（全文那一页的原件指纹记在分类行里，认法 ②），再拖进来两次：第一次补一页要点，第二次
    「导入过了」。原先第二次 ① 只认出那一页要点就停，全文那一页被当成不在、又存了一份。"""
    path = _docx(tmp_path / "工艺手册.docx", "一、钢化要求", "钢化炉最大加工尺寸 3600×22000mm，最小 300×400mm。")
    maintain.import_file(conn, path, rules=False, who="t")
    (full,) = _full_pages(conn)
    first = D.import_item(conn, D.Item(name=path.name, path=str(path)), chat_fn=_chat())
    assert first.saved == 1 and len(_pages(conn)) == 2, first.said
    chat = _chat()
    second = D.import_item(conn, D.Item(name=path.name, path=str(path)), chat_fn=chat)
    assert second.saved == 0 and chat.calls == [], second.said
    assert second.said.startswith(f"「{path.name}」导入过了（编号 "), second.said
    assert [p.db_id for p in _full_pages(conn)] == [full.db_id] and len(_pages(conn)) == 2


def test_pages_healed_by_name_or_by_text_are_not_duplicated_by_later_drags(conn, tmp_path) -> None:
    """按 ③（来历里的文件名）或 ④（同 slug、全文逐字相同）补上过原件的老页：再拖进来先补一页要点，之后「导入过了」，
    全文页一直只有那一页（原先第三次、第二次拖进来各多存一份全文页）。"""
    legacy = Page(slug="", title="钢化工艺", body="老的全文。", kind="reference", source_ref="从文件导入：钢化工艺.txt")
    assert store.add_page(conn, legacy, updated_by="t")[0]
    src = _txt(tmp_path)
    outs = [D.import_item(conn, D.Item(name=src.name, path=str(src)), chat_fn=_chat()) for _ in range(3)]
    assert "补上了原件" in outs[0].said and outs[1].saved == 1 and outs[2].saved == 0, [o.said for o in outs]
    assert [p.db_id for p in _full_pages(conn)] == [legacy.db_id] and len(_pages(conn)) == 2
    other = _txt(tmp_path / "b", "交货说明.txt", "交货说明\n1、送货上门，卸货到工地。\n")
    full = D.read_full(other, other.name)
    same = Page(slug="", title=full.title, body=full.body, kind="reference")
    assert store.add_page(conn, same, updated_by="t")[0]
    outs = [D.import_item(conn, D.Item(name=other.name, path=str(other)), chat_fn=_chat(PLAIN)) for _ in range(2)]
    assert "补上了原件" in outs[0].said and "记下了要点" in outs[0].said and outs[1].saved == 0, \
        [o.said for o in outs]
    assert [p.db_id for p in _full_pages(conn) if p.title == "交货说明"] == [same.db_id]


def test_without_label_tables_the_attached_original_still_proves_the_content(conn, tmp_path) -> None:
    """两张分类表还没建（原件指纹记不下来）：页挂着的就是记着这份内容的那一行原件，照样认得出是同一份——换了名字拖进来
    两次也只多一页要点（原先 ②③④ 都认不上，存了第二份全文页）。"""
    conn.execute("DROP TABLE knowledge_labels")
    conn.execute("DROP TABLE knowledge_folders")
    conn.commit()
    path = _docx(tmp_path / "工艺手册.docx", "一、钢化要求", "钢化炉最大加工尺寸 3600×22000mm，最小 300×400mm。")
    maintain.import_file(conn, path, rules=False, who="t")
    (full,) = _full_pages(conn)
    assert full.file_id is not None
    renamed = tmp_path / "另存" / "工艺手册（定稿）.docx"
    renamed.parent.mkdir()
    renamed.write_bytes(path.read_bytes())
    outs = [D.import_item(conn, D.Item(name=renamed.name, path=str(renamed)), chat_fn=_chat()) for _ in range(2)]
    assert outs[0].saved == 1 and outs[1].saved == 0, [o.said for o in outs]
    assert [p.db_id for p in _full_pages(conn)] == [full.db_id] and len(_pages(conn)) == 2


def test_a_new_version_with_the_same_name_comes_in(conn, tmp_path) -> None:
    """同名的新版本（厂里改过的那一份）：老页自己挂着的原件是另一份内容，认法 ③ 不算认上——新版本照导进来，老页的原件
    一个字不动。原先被拦成「已有…没有再导」，新版本永远导不进来。内控标准那一种同样：新版本存成内控标准、落在选中的文件夹。"""
    v1 = _docx(tmp_path / "v1" / "工艺规程.docx", "一、钢化要求", "钢化炉最大 3600mm。")
    maintain.import_file(conn, v1, rules=False, who="t")
    (old,) = _pages(conn)
    v2 = _docx(tmp_path / "v2" / "工艺规程.docx", "一、钢化要求", "钢化炉最大 3660mm，新版。")
    out = D.import_item(conn, D.Item(name=v2.name, path=str(v2)), chat_fn=_chat(PLAIN))
    assert out.saved == 2 and "没有再导" not in out.said, out.said
    assert any("3660" in p.body for p in _full_pages(conn))
    assert store.pages_of(conn, [old.db_id])[0].file_id == old.file_id, "老页的原件一个字不动"
    from bll.knowledge.model import is_internal_standard

    craft, _ = classify.add_folder(conn, "pages", "质量")
    i1 = _docx(tmp_path / "i1" / "（青县）内控质量标准.docx", "一、外观", "爆边不允许。")
    maintain.import_file(conn, i1, rules=False, who="t", folder_id=craft)
    i2 = _docx(tmp_path / "i2" / "（青县）内控质量标准.docx", "一、外观", "爆边不允许，缺角不超过 2mm。")
    out = D.import_item(conn, D.Item(name=i2.name, path=str(i2)), chat_fn=_chat(PLAIN), folder_id=craft)
    assert out.saved == 1 and "没有再导" not in out.said, out.said
    (new,) = [p for p in _pages(conn) if "缺角" in p.body]
    shelf = classify.load(conn)
    assert is_internal_standard(new) and shelf.folder_of(new) == craft and new.file_id is not None


def _std_docx(path: Path) -> Path:
    """一份转成 Word 的国标（`doc_import._word_standard` 认得出：封面标准号 + 十条以上条款）。"""
    return _docx(path, "中 华 人 民 共 和 国 国 家 标 准", "GB/T 99999.2—2025代替 GB 99999.2—2005", "建筑用安全玻璃",
                 "第 2 部分 :钢化玻璃", "2025-10-31发布        2026-08-01实施", "前    言", "本文件代替 GB 99999. 2—2005。",
                 "1   范围", "本文件规定了钢化玻璃的要求。", "2   规范性引用文件", "下列文件中的内容构成本文件必不可少的条款。",
                 "3   术语和定义", "本文件没有需要界定的术语。", "4   分类", "按形状分为平型和弯型。", "5   要求",
                 "5. 1   尺寸及偏差", "边长偏差应符合表 1 的规定 。", "5.2   边部加工", "边部加工由供需双方商定 。",
                 "5. 3   圆孔", "孔径不应小于玻璃公称厚度 。", "5.4   外观质量", "不允许有爆边 。", "5.5   平整度",
                 "弓形弯曲度不应超过 0. 3% 。", "5. 12   表面应力", "表面应力不应小于 80 MPa。", "6   试验方法",
                 "6. 8.2. 1   试验样品支架应符合附录 E 的规定 。")


def _as_legacy(conn, page: Page) -> None:
    """把一页摆成老页：没原件、没分类行、来历里的文件名认法 ③ 认不上。"""
    conn.execute("UPDATE knowledge_pages SET file_id = NULL, source_ref = ? WHERE id = ?",
                 ("从文件导入：GB-T 99999.2-2025.pdf", page.db_id))
    conn.execute("DELETE FROM knowledge_labels")
    conn.execute("DELETE FROM files WHERE doc_kind = ?", (KB_ORIGINAL_KIND,))
    conn.commit()


def test_rule_four_finds_a_legacy_standard_page_by_its_own_slug(conn, tmp_path) -> None:
    """「从文件导入」的国标页按标准号起 slug（`doc_import._standard_page`）：认法 ④ 拿这一份真会用的 slug 去找，
    换了名字的同一份国标再「从文件导入」或拖进来，都补上原件、不另存。原先照标题现算 slug，永远对不上它——
    「从文件导入」随即按同名跳过、原件挂不上；拖进来则多存一份。"""
    first = _std_docx(tmp_path / "a" / "20260824150703_7710.docx")
    maintain.import_file(conn, first, rules=False, who="t")
    (page,) = _pages(conn)
    assert page.slug == "gb-t-99999-2-2025"
    _as_legacy(conn, page)
    said = maintain.import_file(conn, _std_docx(tmp_path / "b" / "01 钢化玻璃 GB-T 99999.2-2025.docx"),
                                rules=False, who="t")
    assert "补上了原件" in said and store.pages_of(conn, [page.db_id])[0].file_id is not None, said
    assert len(_pages(conn)) == 1
    _as_legacy(conn, page)
    third = _std_docx(tmp_path / "c" / "钢化玻璃国标（最新）.docx")
    out = D.import_item(conn, D.Item(name=third.name, path=str(third)), chat_fn=_chat())
    assert "补上了原件" in out.said and out.saved == 0, out.said
    assert len(_pages(conn)) == 1 and store.pages_of(conn, [page.db_id])[0].file_id == out.original_id


# ---------------------------------------------------------------- 终审（2026-11-08）

def _role(name: str, *feats: str, caps=()) -> Identity:
    return Identity(name, "pro", "cloud", "jxqc", caps=tuple(caps), features=tuple(feats))


def test_a_standard_is_not_filed_into_industry_for_a_role_that_cannot_use_it(conn, tmp_path, monkeypatch) -> None:
    """认出是标准、要进「行业通识」，而岗位用不了那一段：拖进来（文件名 / 封面认出的）、「从文件导入」（PDF / Word 的封面、
    .erpfkb.md 里的标准页）一律不导、说一句——原先悄悄落进他看不见、改不了的那一页签（终审 phase2 遗留那一条）。"""
    _as(monkeypatch, _role("czme", "kb", "kb.pages", caps=("kb.edit",)))
    src = _txt(tmp_path, "GB-T 11944-2025 中空玻璃.txt")
    out = D.import_item(conn, D.Item(name=src.name, path=str(src)), chat_fn=_chat())
    assert not out.ok and out.saved == 0
    assert out.said == "「GB-T 11944-2025 中空玻璃.txt」：这个岗位用不了「行业通识」，这份标准没有导入。", out.said
    said = maintain.import_file(conn, _std_docx(tmp_path / "w" / "随便起的名字.docx"), rules=False, who="t")
    assert said == "「随便起的名字.docx」：这个岗位用不了「行业通识」，这份标准没有导入。", said
    from bll.knowledge.pagefile import export_text

    text = export_text([Page(slug="gb-std", title="GB/T 15763.2-2025 钢化玻璃", body="条款。", kind="reference",
                             source="db"),
                        Page(slug="note", title="交货说明", body="木箱包装。", kind="doc", source="db")], who="t")
    path = tmp_path / "x.erpfkb.md"
    path.write_text(text, encoding="utf-8")
    said = maintain.import_file(conn, path, rules=False, who="t")
    assert "存进 1 页" in said and "另有 1 页是标准，没导：这个岗位用不了「行业通识」。" in said, said
    assert "放进了行业通识" not in said and "不是公司知识" not in said, said
    assert [p.title for p in _pages(conn)] == ["交货说明"]
    assert _kb_rows(conn) == [], "一份原件都没登记"


def test_matching_only_looks_in_the_tree_the_role_can_use(conn, tmp_path, monkeypatch) -> None:
    """四条认法只在看的人岗位用得了的那一棵树上认（`originals.usable_pages`）：只用得了「行业通识」的人往行业通识拖一份
    文件，内容指纹（①）、来历文件名（③）对得上一页公司知识，都当没认上——不说那一页的标题与编号、不挂原件、照常导进行业通识。"""
    src = _txt(tmp_path, "钢化工艺.txt")
    fp = _sha(src)[:12]
    secret = Page(slug="", title="内部成本价（机密）", body="只给公司知识的人看。", kind="doc",
                  source_ref=D.source_ref_of("钢化工艺.txt", fp))
    named = Page(slug="", title="内部报价口径（机密）", body="也不给看。", kind="doc", source_ref="从文件导入：工艺2.txt")
    for p in (secret, named):
        ok, said = store.add_page(conn, p, updated_by="t")
        assert ok, said
    _as(monkeypatch, _role("czind", "kb", "kb.industry"))
    got, why = originals.match_existing(conn, owner="", sha=_sha(src), name="工艺2.txt",
                                        steps=(originals.FINGERPRINT, originals.ORIGINAL, originals.FILENAME))
    assert got is None and not why
    for name in ("钢化工艺.txt", "工艺2.txt"):
        out = D.import_item(conn, D.Item(name=name, path=str(src)), chat_fn=_chat(), industry=True)
        assert "机密" not in out.said and f"编号 {secret.db_id}" not in out.said and f"编号 {named.db_id}" not in out.said
    assert store.pages_of(conn, [secret.db_id])[0].file_id is None
    assert store.pages_of(conn, [named.db_id])[0].file_id is None
    assert any(classify.section_of(p) == "industry" for p in _pages(conn)), "照常导进了行业通识"
    _as(monkeypatch, _role("czall", "kb", "kb.pages", "kb.industry"))
    seen, _why = originals.match_existing(conn, owner="", sha=_sha(src), name="x.txt",
                                          steps=(originals.FINGERPRINT,))
    assert seen is not None and secret.db_id in {p.db_id for p in seen.pages}, "两棵树都用得了的人照旧认得出"


def test_two_rows_sharing_one_seed_both_get_the_key_when_one_is_uploaded(conn, tmp_path, monkeypatch) -> None:
    """同一份内容、同一个种子登记出了两行（两个人同时拖进来、`find_kb_original` 都没找着）：传成第一行时，种子挪进缓存之前
    另一行一起记上对象键——原先那一行既没对象键也没种子，补传挑不着、取件说「还没上云，本机也找不到」（终审 data-compat）。"""
    from bll.store import blobs, stores

    bucket: dict = {}
    client = _bucket(bucket)
    monkeypatch.setattr(oss, "load_client", lambda *a, **k: client)
    src = _txt(tmp_path)
    sha = _sha(src)
    first, said = originals.register(conn, src, name=src.name, send=False)
    assert first is not None, said
    seed = str(conn.execute("SELECT src_path FROM files WHERE id = ?", (first,)).fetchone()["src_path"])
    st = Path(seed).stat()
    second = stores.register_kb_original(conn, sha256=sha, src_path=seed, size_bytes=st.st_size, mtime=st.st_mtime)
    conn.commit()
    ok, said = originals.upload(conn, first, client=client)
    assert ok, said
    assert not Path(seed).exists(), "种子挪进了缓存"
    keys = {int(r["id"]): r["oss_key"] for r in conn.execute("SELECT id, oss_key FROM files WHERE id IN (?, ?)",
                                                              (first, second)).fetchall()}
    assert keys[first] and keys[second] == keys[first], keys
    path, note = blobs.materialize(conn, {"id": second}, client=client)
    assert path and Path(path).read_bytes() == src.read_bytes(), note


def test_opening_an_unuploaded_original_moves_its_seed_into_the_cache(conn, tmp_path, monkeypatch) -> None:
    """还没上云的原件第一次打开（`blobs.materialize` 第 1 步先补传）：传成了种子挪进缓存，本机不存两份（终审 data-compat）。"""
    from bll.store import blobs

    bucket: dict = {}
    client = _bucket(bucket)
    src = _txt(tmp_path)
    fid, said = originals.register(conn, src, name=src.name, send=False)
    assert fid is not None, said
    seed = Path(str(conn.execute("SELECT src_path FROM files WHERE id = ?", (fid,)).fetchone()["src_path"]))
    assert seed.is_file()
    path, note = blobs.materialize(conn, {"id": fid}, client=client)
    assert path and Path(path).read_bytes() == src.read_bytes(), note
    assert not seed.exists(), "种子不再留在 cache/kb 下"
    assert "/kb/" in Path(path).as_posix() and bucket, "落在取件缓存的 kb 那一格、对象传上去了"
