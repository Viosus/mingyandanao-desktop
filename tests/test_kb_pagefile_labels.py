# -*- coding: utf-8 -*-
"""导出 / 导入的 `.erpfkb.md` 带上分类（`bll/knowledge/pagefile.py` 第八节，2026-11-08）。

锁：
- 导出的文件头第二行是一行注释 `<!-- erpf-knowledge-labels: {...} -->`，按 `##` 块的先后编号（导入时 `parse` 真会数出来的
  那一个：正文里夹着「## 字」的行也算一块，2026-11-08 复核），注释里没有「--」；
- 往返：导进另一家库，文件夹（缺的那几层补建）、标签、原件指纹都回来；没分类的页不多写；
- 块号不按 slug、坏块也占号：中间夹一个坏块，后面那页照样配对；同名被跳过的页不产生分类行、不改已有页的分类；
- 没有「维护知识库」只放进已有的文件夹；
- 老解析器读得出原来的页：分类那一行在文件头里，老版本那条认来历的正则认不出它，去掉它页一个字不变。
库是临时 SQLite（conftest 隔离），身份按用例换。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.auth.service import Identity  # noqa: E402
from bll.knowledge import classify, maintain, pagefile, store  # noqa: E402
from bll.knowledge.model import Page  # noqa: E402
from bll.store import db, stores  # noqa: E402

#: 1.13.0 那一版认来历的正则（原样抄下：老客户端读到新导出的文件时只认得这一行）
_OLD_HEAD_RE = re.compile(r"^<!--\s*erpf-knowledge\s*[:：]\s*(.*?)\s*-->\s*$")


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "a.db"))
    yield c
    c.close()


@pytest.fixture
def other(tmp_path):
    c = db.connect(str(tmp_path / "b.db"))
    yield c
    c.close()


def _add(conn, title: str, *, body: str = "正文。", slug: str = "", owner: str = "") -> Page:
    p = Page(slug=slug, title=title, body=body, kind="doc", owner=owner)
    ok, said = store.add_page(conn, p, updated_by="t")
    assert ok, said
    return p


def _by_title(conn, owner=None) -> dict:
    pages, why = store.list_pages(conn, owner=owner)
    assert not why
    return {p.title: p for p in pages}


def _library(conn):
    craft, _ = classify.add_folder(conn, "pages", "工艺")
    temper, _ = classify.add_folder(conn, "pages", "钢化", parent_id=craft)
    a = _add(conn, "钢化工艺", slug="gang-hua")
    b = _add(conn, "交货说明", slug="jiao-huo")
    c = _add(conn, "中空工艺", slug="zhong-kong")
    classify.set_folder(conn, [a], temper)
    classify.change_tags(conn, [a], add=["钢化", "A--B>C"])
    classify.set_folder(conn, [c], craft)
    classify.change_tags(conn, [c], add=["中空"])
    return a, b, c


def test_labels_round_trip_through_export_and_import(conn, other, tmp_path) -> None:
    a, b, c = _library(conn)
    text = pagefile.export_text([a, b, c], who="张三", shelf=classify.load(conn))
    head = text.split("\n")[1]
    assert head.startswith("<!-- erpf-knowledge-labels: ") and head.endswith(" -->")
    assert "--" not in head[len("<!--"):-len("-->")], "HTML 注释里不许有「--」"
    assert pagefile.parse_labels(text) == {
        0: {"slug": "gang-hua", "folder": ["工艺", "钢化"], "tags": ["钢化", "A--B>C"], "orig": None},
        2: {"slug": "zhong-kong", "folder": ["工艺"], "tags": ["中空"], "orig": None}}
    path = tmp_path / "导出.erpfkb.md"
    path.write_text(text, encoding="utf-8")
    said = maintain.import_file(other, path, rules=False, who="李四")
    assert "存进 3 页" in said
    shelf = classify.load(other)
    got = _by_title(other)
    assert shelf.path_text(shelf.folder_of(got["钢化工艺"])) == "工艺 / 钢化"
    assert shelf.tags_of(got["钢化工艺"]) == ("钢化", "A--B>C")
    assert shelf.path_text(shelf.folder_of(got["中空工艺"])) == "工艺" and shelf.tags_of(got["中空工艺"]) == ("中空",)
    assert shelf.folder_of(got["交货说明"]) == 0 and shelf.label_of(got["交货说明"]) is None, "没分类的页不多写一行"


def test_a_heading_line_inside_a_body_does_not_shift_later_labels(conn, other, tmp_path) -> None:
    """正文里夹着一行「## 附注 …」（手写的页、模型提议的页都可能有）：导入时它自成一块（老口径，没改），分类那一行按导入时
    真会数出来的块号写（`block_ordinals`），后面那一页的文件夹、标签、原件照样配到它自己身上（2026-11-08 复核：原先按第几页
    编号，这种页后面的分类一路配到了别的页上，还会把别人的原件挂上去）。"""
    import hashlib

    craft, _ = classify.add_folder(conn, "pages", "工艺")
    a = _add(conn, "交货说明", slug="jiao-huo", body="第一段。\n## 附注 运输要求\n木箱包装。")
    b = _add(conn, "钢化工艺", slug="gang-hua")
    classify.set_folder(conn, [b], craft)
    classify.change_tags(conn, [b], add=["钢化"])
    data = b"%PDF-1.7 tempering original"
    sha = hashlib.sha256(data).hexdigest()
    classify.note_original(conn, [b], sha256=sha, name="钢化.pdf")
    assert pagefile.block_ordinals([a, b]) == [0, 2]
    assert pagefile.block_ordinals([Page(slug="", title="", body="正文")]) == [None], "标题行认不出是一块的页不编号"
    text = pagefile.export_text([a, b], who="t", shelf=classify.load(conn))
    assert pagefile.parse_labels(text) == {
        2: {"slug": "gang-hua", "folder": ["工艺"], "tags": ["钢化"], "orig": {"sha256": sha, "name": "钢化.pdf"}}}
    from bll.config import data_root

    seed = data_root() / "cache" / "kb" / "_unconfigured" / sha[:16] / "钢化.pdf"
    seed.parent.mkdir(parents=True, exist_ok=True)
    seed.write_bytes(data)
    fid = stores.register_kb_original(other, sha256=sha, src_path=str(seed), size_bytes=len(data), mtime=None)
    other.commit()
    path = tmp_path / "x.erpfkb.md"
    path.write_text(text, encoding="utf-8")
    maintain.import_file(other, path, rules=False, who="t")
    shelf = classify.load(other)
    got = _by_title(other)
    assert set(got) == {"交货说明", "运输要求", "钢化工艺"}, "正文里那一行照旧自成一页（老口径）"
    assert shelf.path_text(shelf.folder_of(got["钢化工艺"])) == "工艺" and shelf.tags_of(got["钢化工艺"]) == ("钢化",)
    assert got["钢化工艺"].file_id == fid and shelf.label_of(got["钢化工艺"]).orig_sha256 == sha
    assert got["运输要求"].file_id is None and shelf.label_of(got["运输要求"]) is None
    assert got["交货说明"].file_id is None and shelf.label_of(got["交货说明"]) is None
    # 同一份文件里前后两页写法只差大小写：后一页照前一页的写（词表一批共用一份，前面几页的写法跟着加进去）
    mixed = ('<!-- erpf-knowledge: x -->\n'
             '<!-- erpf-knowledge-labels: {"v":1,"pages":[{"i":0,"folder":[],"tags":["Low-E"]},'
             '{"i":1,"folder":[],"tags":["low-e"]}]} -->\n\n'
             "## lowe-1 镀膜一\n正文一\n\n## lowe-2 镀膜二\n正文二\n")
    again = tmp_path / "y.erpfkb.md"
    again.write_text(mixed, encoding="utf-8")
    maintain.import_file(other, again, rules=False, who="t")
    shelf = classify.load(other)
    got = _by_title(other)
    assert shelf.tags_of(got["镀膜一"]) == ("Low-E",) and shelf.tags_of(got["镀膜二"]) == ("Low-E",)


def test_no_labels_means_no_extra_line(conn) -> None:
    page = _add(conn, "交货说明")
    text = pagefile.export_text([page], who="t", shelf=classify.load(conn))
    assert "erpf-knowledge-labels" not in text
    assert pagefile.export_text([page], who="t").count("\n<!--") == 0
    assert pagefile.parse_labels(text) == {}


def test_blocks_are_counted_with_the_bad_ones_and_skipped_pages_get_nothing(other, tmp_path) -> None:
    craft, _ = classify.add_folder(other, "pages", "工艺")
    kept = _add(other, "已经有的页", slug="you-de")
    classify.set_folder(other, [kept], craft)
    labels = ('<!-- erpf-knowledge-labels: {"v":1,"pages":[{"i":0,"folder":["工艺"],"tags":["甲"]},'
              '{"i":2,"folder":["工艺","钢化"],"tags":["丙"]},{"i":3,"folder":[],"tags":["丁"]}]} -->')
    text = ("<!-- erpf-knowledge: 由 张三 于 2026-11-08 导出，共 4 页 -->\n" + labels + "\n\n"
            "## jia 甲页\n- 适用：都适用\n甲的正文\n\n"
            "## bad 坏页\n- 适用：都适用\n\n"                      # 正文是空的：这一块跳过，但占一个号
            "## bing 丙页\n- 适用：都适用\n丙的正文\n\n"
            "## you-de 已经有的页\n- 适用：都适用\n文件里的正文\n")
    pages, problems, _origin, blocks = pagefile.parse_export(text, with_blocks=True)
    assert [p.title for p in pages] == ["甲页", "丙页", "已经有的页"] and blocks == [0, 2, 3] and problems
    path = tmp_path / "x.erpfkb.md"
    path.write_text(text, encoding="utf-8")
    said = maintain.import_file(other, path, rules=False, who="t")
    assert "跳过 1 页" in said
    shelf = classify.load(other)
    got = _by_title(other)
    assert shelf.path_text(shelf.folder_of(got["甲页"])) == "工艺" and shelf.tags_of(got["甲页"]) == ("甲",)
    assert shelf.path_text(shelf.folder_of(got["丙页"])) == "工艺 / 钢化", "坏块之后照样配对（钢化那一层补建）"
    assert shelf.folder_of(kept) == craft and shelf.tags_of(kept) == (), "同名跳过的页：分类不被文件里的那一行改"
    refs = {r[0] for r in other.execute("SELECT page_ref FROM knowledge_labels").fetchall()}
    assert refs == {f"db:{got['甲页'].db_id}", f"db:{got['丙页'].db_id}", f"db:{kept.db_id}"}


def test_without_kb_edit_pages_only_go_into_existing_folders(other, tmp_path, monkeypatch) -> None:
    classify.add_folder(other, "pages", "工艺")
    monkeypatch.setattr("bll.auth.service.current_identity",
                        lambda: Identity("czme", "pro", "cloud", "jxqc", caps=()))
    text = ('<!-- erpf-knowledge: x -->\n'
            '<!-- erpf-knowledge-labels: {"v":1,"pages":[{"i":0,"folder":["工艺"],"tags":["甲"]},'
            '{"i":1,"folder":["新的"],"tags":["乙"]}]} -->\n\n'
            "## jia 甲页\n甲的正文\n\n## yi 乙页\n乙的正文\n")
    path = tmp_path / "x.erpfkb.md"
    path.write_text(text, encoding="utf-8")
    said = maintain.import_file(other, path, rules=False, owner="czme", who="czme")
    assert "存进 2 页" in said, said
    shelf = classify.load(other)
    got = _by_title(other, owner="czme")
    assert shelf.path_text(shelf.folder_of(got["甲页"])) == "工艺"
    assert shelf.folder_of(got["乙页"]) == 0 and shelf.tags_of(got["乙页"]) == ("乙",)
    assert shelf.count("pages") == 1, "没有「维护知识库」不补建文件夹"


def test_an_original_in_the_file_is_hooked_up_when_this_company_has_it(other, tmp_path) -> None:
    from bll.config import data_root

    data = b"%PDF-1.7 fake original"
    import hashlib

    sha = hashlib.sha256(data).hexdigest()
    seed = data_root() / "cache" / "kb" / "_unconfigured" / sha[:16] / "GB-T 11944.pdf"
    seed.parent.mkdir(parents=True, exist_ok=True)
    seed.write_bytes(data)
    fid = stores.register_kb_original(other, sha256=sha, src_path=str(seed), size_bytes=len(data), mtime=None)
    other.commit()
    text = ('<!-- erpf-knowledge: x -->\n'
            '<!-- erpf-knowledge-labels: {"v":1,"pages":[{"i":0,"s":"jia","folder":[],"tags":[],"orig":{"sha256":"' +
            sha + '","name":"GB-T 11944.pdf"}},{"i":1,"s":"yi","folder":[],"tags":[],"orig":{"sha256":"' + "f" * 64 +
            '","name":"没有.pdf"}}]} -->\n\n'
            "## jia 有原件的页\n甲的正文\n\n## yi 原件不在这家的页\n乙的正文\n")
    path = tmp_path / "x.erpfkb.md"
    path.write_text(text, encoding="utf-8")
    maintain.import_file(other, path, rules=False, who="t")
    got = _by_title(other)
    shelf = classify.load(other)
    assert got["有原件的页"].file_id == fid and shelf.label_of(got["有原件的页"]).orig_sha256 == sha
    assert got["原件不在这家的页"].file_id is None and shelf.label_of(got["原件不在这家的页"]) is None


def test_bad_label_lines_are_ignored() -> None:
    page_part = "\n\n## jia 甲页\n正文\n"
    assert pagefile.parse_labels("<!-- erpf-knowledge-labels: {not json} -->" + page_part) == {}
    assert pagefile.parse_labels('<!-- erpf-knowledge-labels: {"v":9,"pages":[]} -->' + page_part) == {}
    late = "## jia 甲页\n" + '<!-- erpf-knowledge-labels: {"v":1,"pages":[{"i":0,"tags":["x"]}]} -->\n'
    assert pagefile.parse_labels(late) == {}, "只看第一个 ## 之前的文件头"
    odd = ('<!-- erpf-knowledge-labels: {"v":1,"pages":[{"i":"0","tags":["x"]},{"i":true,"tags":["y"]},'
           '{"i":1,"tags":["z"],"orig":{"sha256":"不像","name":"n"}}]} -->') + page_part
    assert pagefile.parse_labels(odd) == {1: {"slug": "", "folder": [], "tags": ["z"], "orig": None}}


def test_an_old_parser_still_reads_the_same_pages(conn) -> None:
    a, b, c = _library(conn)
    text = pagefile.export_text([a, b, c], who="张三", shelf=classify.load(conn))
    lines = text.split("\n")
    first_section = next(i for i, ln in enumerate(lines) if ln.startswith("## "))
    label_at = next(i for i, ln in enumerate(lines) if "erpf-knowledge-labels" in ln)
    assert label_at < first_section, "分类那一行在文件头里（老版本整段跳过）"
    assert _OLD_HEAD_RE.match(lines[0]) and not _OLD_HEAD_RE.match(lines[label_at]), "老版本认来历那一行认不出它"
    without = "\n".join(ln for i, ln in enumerate(lines) if i != label_at)
    keep = ("slug", "title", "body", "feature", "layout", "stage", "kind", "priority", "status")
    got = [tuple(getattr(p, k) for k in keep) for p in pagefile.parse_export(text)[0]]
    want = [tuple(getattr(p, k) for k in keep) for p in pagefile.parse_export(without)[0]]
    assert got == want and len(got) == 3
    assert pagefile.parse_export(text)[2] == pagefile.parse_export(without)[2], "来历那一行照旧读得出"


# ---------------------------------------------------------------- 终审（2026-11-08）

def _with_original(conn, page: Page, data: bytes, name: str) -> int:
    """给这一页挂一份知识库原件（种子落在隔离的数据盘下）、把指纹记进分类行；回原件那一行的编号。"""
    import hashlib

    from bll.config import data_root

    sha = hashlib.sha256(data).hexdigest()
    seed = data_root() / "cache" / "kb" / "_unconfigured" / sha[:16] / name
    seed.parent.mkdir(parents=True, exist_ok=True)
    seed.write_bytes(data)
    fid = stores.register_kb_original(conn, sha256=sha, src_path=str(seed), size_bytes=len(data), mtime=None)
    conn.commit()
    n, said = store.set_file(conn, [page.db_id], fid, gate=False)
    assert n == 1, said
    classify.note_original(conn, [page], sha256=sha, name=name)
    return fid


def test_a_hand_trimmed_export_does_not_shift_labels_or_originals_onto_other_pages(other, tmp_path) -> None:
    """收到的人手删了文件里第一个 `##` 块：后面那几条按块号会配到别的页上——slug 对不上的整条不用，原件一份都不挂错。"""
    craft, _ = classify.add_folder(other, "pages", "甲的文件夹")
    c = _add(other, "丙资料", slug="bing")
    b = _add(other, "乙资料", slug="yi")
    a = _add(other, "甲资料", slug="jia")
    fids = {p.title: _with_original(other, p, f"%PDF {p.title}".encode("utf-8"), f"{p.title}.pdf") for p in (c, b, a)}
    classify.set_folder(other, [a], craft)
    text = pagefile.export_text([c, b, a], who="t", shelf=classify.load(other))
    assert all(lab["slug"] for lab in pagefile.parse_labels(text).values()), "每一条都带着那一块的 slug"
    head, _sep, rest = text.partition("## bing 丙资料")
    trimmed = head + rest[rest.index("## yi 乙资料"):]          # 删掉丙那一块
    store.delete_pages(other, [p.db_id for p in (a, b, c)], updated_by="t")
    path = tmp_path / "x.erpfkb.md"
    path.write_text(trimmed, encoding="utf-8")
    said = maintain.import_file(other, path, rules=False, who="t")
    assert "存进 2 页" in said, said
    got = _by_title(other)
    shelf = classify.load(other)
    assert got["乙资料"].file_id != fids["丙资料"] and got["甲资料"].file_id != fids["乙资料"], "没有挂上别的页的原件"
    assert got["乙资料"].file_id is None and got["甲资料"].file_id is None, "块号对不上的那几条整条不用"
    assert shelf.folder_of(got["甲资料"]) == 0, "甲的文件夹也没有错配到乙身上"
    assert shelf.label_of(got["乙资料"]) is None


def test_an_entry_without_a_slug_gets_its_folder_but_never_an_original(other, tmp_path) -> None:
    """没写 slug 的那种条目（手写的、老样子的）：文件夹与标签照配，原件一份不挂（对不上是哪一页的就别挂别人的原件）。"""
    craft, _ = classify.add_folder(other, "pages", "工艺")
    holder = _add(other, "原件的主人", slug="zhu-ren")
    data = b"%PDF-1.7 orphan-ish original"
    fid = _with_original(other, holder, data, "x.pdf")
    store.delete_pages(other, [holder.db_id], updated_by="t")      # 原件成了孤儿（同 sha 再导入本来认得回来）
    import hashlib

    sha = hashlib.sha256(data).hexdigest()
    text = ('<!-- erpf-knowledge: x -->\n'
            '<!-- erpf-knowledge-labels: {"v":1,"pages":[{"i":0,"folder":["工艺"],"tags":["甲"],'
            '"orig":{"sha256":"' + sha + '","name":"x.pdf"}}]} -->\n\n'
            "## jia 甲页\n甲的正文\n")
    path = tmp_path / "x.erpfkb.md"
    path.write_text(text, encoding="utf-8")
    maintain.import_file(other, path, rules=False, who="t")
    got = _by_title(other)["甲页"]
    shelf = classify.load(other)
    assert shelf.folder_of(got) == craft and shelf.tags_of(got) == ("甲",)
    assert got.file_id is None and fid, "没写 slug：原件不挂"


def test_a_crafted_header_cannot_hook_up_an_original_the_importer_cannot_see(other, tmp_path, monkeypatch) -> None:
    """别人个人页上的原件（被那一页引用着、导入的人看不见）：手写一份文件头点名它的 sha 再导入，不挂上——
    原先挂上了，导入的人从此按编号读得到别人的原件（终审 security 第三条）。"""
    import hashlib

    from bll.store.customer_overview import hidden_file_ids

    private = _add(other, "私有工艺", slug="si-you", owner="czrev")
    data = b"%PDF-1.4 private-of-another"
    fid = _with_original(other, private, data, "私有.pdf")
    sha = hashlib.sha256(data).hexdigest()
    monkeypatch.setattr("bll.auth.service.current_identity",
                        lambda: Identity("czb", "pro", "cloud", "jxqc", caps=()))
    assert hidden_file_ids(other, [fid]) == {fid}
    text = ('<!-- erpf-knowledge: x -->\n'
            '<!-- erpf-knowledge-labels: {"v":1,"pages":[{"i":0,"s":"jia","folder":[],"tags":[],'
            '"orig":{"sha256":"' + sha + '","name":"私有.pdf"}}]} -->\n\n'
            "## jia 我的页\n我的正文\n")
    path = tmp_path / "x.erpfkb.md"
    path.write_text(text, encoding="utf-8")
    said = maintain.import_file(other, path, rules=False, owner="czb", who="czb")
    assert "存进 1 页" in said, said
    mine = _by_title(other, owner="czb")["我的页"]
    assert mine.file_id is None, "看不见的原件不挂"
    assert hidden_file_ids(other, [fid]) == {fid}, "导入之后他照样看不见"
