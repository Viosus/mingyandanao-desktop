# -*- coding: utf-8 -*-
"""知识库的文件夹与标签（`bll/knowledge/classify.py`，2026-11-08）。

用户 2026-11-07：「现在知识库所有的知识都没有储存原来的格式，且所有知识都没有被分类，所以需要 oss 的一个新分区存储，
也需要一个用文件夹和 tag 分类的知识管理格式。」钉的是计划第一、三节那几条：
- 名字与标签的规矩（NFKC、斜杠、保留名、长短、层数、个数）；同一层按 name_key 不重名，另一台机器刚建的同名的回读复用；
- 删文件夹：子文件夹一起删、里面的页挪到上一层（顶层的进未分类），一个事务；
- 两棵树互不串：读的时候文件夹在另一棵树上算未分类，挪段再挪回还在原文件夹；
- 权限：新页写分类（`label_new`）人人可；改已有公司页要「维护知识库」、自己的个人页不要；外协、看不到知识库、岗位用不了那一段一律不写；
- 两张表不在：人点的分类动作说那一句，`label_new` 不说话；
- **分类一个字都不写 `knowledge_pages`**；标签按关键词命中、改名与去掉只动改得动的页；
- 编辑小窗 `maintain.save_labelled` 三种情形（只改分类不退回待确认）；配置模板那两段与代码缺省逐项相等。
库是临时 SQLite（conftest 隔离数据盘、库、模型），身份按用例换 `bll.auth.service.current_identity`。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.auth import features, limits  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.knowledge import classify, listing, maintain, store  # noqa: E402
from bll.knowledge.model import Page, tag_industry  # noqa: E402
from bll.store import db  # noqa: E402


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "kb.db"))
    yield c
    c.close()


def _as(monkeypatch, ident) -> None:
    monkeypatch.setattr("bll.auth.service.current_identity", lambda: ident)


def _who(name: str = "czme", *caps: str, lim=(), feats=None) -> Identity:
    return Identity(name, "pro", "cloud", "jxqc", caps=tuple(caps), limits=tuple(lim), features=feats)


#: 单机模式（全权）：用例里先换成别人、再换回来时用它（`None` 是「判不出是谁」，什么权限都没有）
ALL = Identity("", "admin", "standalone")


def _page(conn, title: str, *, owner: str = "", industry: bool = False, body: str = "正文一段。",
          kind: str = "doc") -> Page:
    p = Page(slug="", title=title, body=body, kind=kind, owner=owner)
    if industry:
        p.kind = "reference"
        tag_industry(p)
    ok, said = store.add_page(conn, p, updated_by="测试")
    assert ok, said
    return p


def _fresh(conn, page: Page) -> Page:
    return store.pages_of(conn, [page.db_id])[0]


def _page_row(conn, page: Page) -> dict:
    return dict(conn.execute("SELECT * FROM knowledge_pages WHERE id = ?", (page.db_id,)).fetchone())


# ---------------------------------------------------------------- 名字与标签

def test_folder_names_and_paths_follow_the_rules() -> None:
    assert classify.norm_name("  工  艺 ") == ("工 艺", "")
    assert classify.norm_name("工艺/钢化")[1] == "文件夹名里不能有斜杠。"
    assert classify.norm_name("未分类")[1] == "文件夹不能叫「未分类」。"
    assert classify.norm_name("全部")[1] == "文件夹不能叫「全部」。"
    assert classify.norm_name("")[1] == "文件夹名是空的。"
    assert classify.norm_name("钢" * 31)[1] == "文件夹名最多 30 个字。"
    assert classify.name_key("工 艺") == classify.name_key("工艺")
    assert classify.name_key("ＬＯＷ－Ｅ") == classify.name_key("low-e")
    assert classify.split_path("工艺 / 钢化") == (("工艺", "钢化"), "")
    assert classify.split_path("工艺／钢化") == (("工艺", "钢化"), "")
    assert classify.split_path(["工艺", " 钢化 "]) == (("工艺", "钢化"), "")
    assert classify.split_path("") == ((), "") and classify.split_path("未分类") == ((), "")
    assert classify.split_path("a/b/c/d/e") == ((), "文件夹最多 4 层。")


def test_tags_are_folded_spelled_like_existing_ones_and_capped() -> None:
    assert classify.norm_tags("#钢化、中空，钢化;＃夹胶") == ["钢化", "中空", "夹胶"]
    assert classify.norm_tags(["Low-E", "low-e"], known=["LOW-E"]) == ["LOW-E"]
    conf = {**classify.DEFAULTS, "max_tags": 2, "tag_chars": 3}
    assert classify.fit_tags(["钢化", "中空玻璃很长很长", "夹胶", "彩釉"], conf) == (["钢化", "夹胶"], 2)
    assert classify.tag_problem(["中空玻璃"], conf) == "标签「中空玻璃」超过 3 个字。"
    assert classify.tag_problem(["钢化", "中空", "夹胶"], conf) == "一页最多 2 个标签。"


def test_tag_spelling_only_follows_pages_the_person_can_see(conn, monkeypatch) -> None:
    """「同名照已有写法」只照看的人看得见的那几页上的（`classify.vocabulary`，2026-11-08 复核）：别人的个人页上的写法不跟——
    跟了就等于告诉他「有人有这个标签」；公司共享的、自己的个人页上的照跟。新页（`label_new`）、加标签（`change_tags`）、
    编辑小窗存标签（`set_label`）三条路同一份词表。"""
    theirs = _page(conn, "张三的私人笔记", owner="czzs")
    classify.change_tags(conn, [theirs], add=["ABC回扣"])
    shared = _page(conn, "公司的另一页")
    classify.change_tags(conn, [shared], add=["Low-E"])
    fresh, page, other = (_page(conn, t) for t in ("刚存的页", "公司的页", "公司的第三页"))
    _as(monkeypatch, _who("czls", "kb.edit"))
    assert classify.label_new(conn, [fresh], tags=["abc回扣", "low-e"]) == ""
    assert classify.load(conn).tags_of(fresh) == ("abc回扣", "Low-E"), "别人的个人页上的写法不跟；看得见的照跟"
    ok, said = classify.change_tags(conn, [page], add=["ABC回扣".lower()])
    assert ok and classify.load(conn).tags_of(page) == ("abc回扣",), said
    ok, said = classify.set_label(conn, other, tags=["LOW-E"])
    assert ok and classify.load(conn).tags_of(other) == ("Low-E",), said
    shelf = classify.load(conn)
    assert classify.visible_refs(conn, [f"db:{theirs.db_id}", f"db:{shared.db_id}", "db:999999"]) == \
        {f"db:{shared.db_id}"}, "别人的个人页、库里没有的页都不算"
    assert classify.vocabulary(conn, shelf) == ["abc回扣", "Low-E"]
    _as(monkeypatch, _who("czzs"))
    assert "ABC回扣" in classify.vocabulary(conn, shelf), "自己的个人页照算"
    _as(monkeypatch, _who("czout", lim=(limits.KB_HIDDEN,)))
    assert classify.vocabulary(conn, shelf) == [], "看不到公司知识库的人一个词都没有"


def test_the_template_sections_equal_the_code_defaults_and_bad_values_clamp() -> None:
    import yaml

    from bll.knowledge import originals

    tpl = yaml.safe_load((ROOT / "config" / "knowledge.example.yaml").read_text(encoding="utf-8"))
    assert tpl["classify"] == classify.DEFAULTS
    assert tpl["originals"] == originals.DEFAULTS
    got = classify.settings({"classify": {"max_depth": 99, "sort_batch": "x", "max_tags": float("nan")}})
    assert (got["max_depth"], got["sort_batch"], got["max_tags"]) == (6, 30, 8)
    got = originals.settings({"originals": {"enabled": "off", "max_mb": 0}})
    assert got == {"enabled": False, "max_mb": 1}


# ---------------------------------------------------------------- 两张表不在

def test_missing_tables_are_said_only_on_what_people_click(conn) -> None:
    page = _page(conn, "钢化工艺")
    conn.execute("DROP TABLE knowledge_labels")
    conn.execute("DROP TABLE knowledge_folders")
    conn.commit()
    shelf = classify.load(conn)
    assert not shelf.ok and shelf.missing and shelf.said == classify.MISSING_SAID
    assert classify.add_folder(conn, "pages", "工艺") == (None, classify.MISSING_SAID)
    assert classify.set_folder(conn, [page], 1) == (False, classify.MISSING_SAID)
    assert classify.change_tags(conn, [page], add=["钢化"]) == (False, classify.MISSING_SAID)
    # 刚存进库的页写分类、补原件指纹、删页清分类：不说话、不抛
    assert classify.label_new(conn, [page], folder_id=0, tags=["钢化"]) == ""
    classify.note_original(conn, [page], sha256="a" * 64, name="x.pdf")
    classify.forget(conn, [classify.ref_of(page)])
    assert classify.refs_with_original(conn, "a" * 64) == []
    assert _fresh(conn, page).status == "confirmed"


# ---------------------------------------------------------------- 文件夹

def test_folders_build_rename_and_delete_moving_pages_up(conn) -> None:
    craft, said = classify.add_folder(conn, "pages", "工艺")
    assert said == "已新建文件夹「工艺」。"
    temper, said = classify.add_folder(conn, "pages", "钢化", parent_id=craft)
    assert said == "已新建文件夹「工艺 / 钢化」。"
    assert classify.add_folder(conn, "pages", "工 艺") == (None, "同一层已经有「工艺」。")
    assert classify.add_folder(conn, "industry", "工艺")[0] is not None, "另一棵树上可以同名"
    a, b, c = _page(conn, "钢化炉"), _page(conn, "磨边"), _page(conn, "中空")
    assert classify.set_folder(conn, [a], temper) == (True, "已把 1 页放进「工艺 / 钢化」。")
    assert classify.set_folder(conn, [b], craft)[0]
    assert classify.rename_folder(conn, temper, "钢化炉区") == (True, "已把文件夹「工艺 / 钢化」改名为「钢化炉区」。")
    # 只删子文件夹：里面的页挪到上一层
    ok, said = classify.delete_folder(conn, temper)
    assert ok and said == "已删除文件夹「工艺 / 钢化炉区」，里面的 1 页挪进了「工艺」。"
    shelf = classify.load(conn)
    assert shelf.folder_of(a) == craft and shelf.folder_of(b) == craft and shelf.folder_of(c) == 0
    # 删顶层（连子文件夹）：页进未分类
    sub, _ = classify.add_folder(conn, "pages", "钢化", parent_id=craft)
    classify.set_folder(conn, [c], sub)
    assert classify.delete_preview(classify.load(conn), craft) == "删除文件夹「工艺」（连同下面 1 个）"
    ok, said = classify.delete_folder(conn, craft)
    assert ok and said == "已删除文件夹「工艺」（连同下面 1 个），里面的 3 页挪进了「未分类」。"
    shelf = classify.load(conn)
    assert [shelf.folder_of(p) for p in (a, b, c)] == [0, 0, 0]
    assert shelf.count("pages") == 0 and shelf.count("industry") == 1
    assert classify.delete_folder(conn, craft) == (False, classify.GONE_SAID)


def test_a_folder_another_machine_just_made_is_reused(conn, monkeypatch) -> None:
    stale = classify.load(conn)                       # 这台机器手上的样子：还没有「工艺」
    conn.execute("INSERT INTO knowledge_folders(section, parent_id, name, name_key) VALUES('pages', 0, '工艺', '工艺')")
    conn.commit()
    fid, said = classify.ensure_path(conn, "pages", "工艺 / 钢化", shelf=stale)
    assert fid is not None and said == "已新建文件夹「工艺 / 钢化」。"
    rows = conn.execute("SELECT id, parent_id, name FROM knowledge_folders WHERE section = 'pages' ORDER BY id").fetchall()
    assert [(r["parent_id"], r["name"]) for r in rows] == [(0, "工艺"), (rows[0]["id"], "钢化")]
    assert stale.path_text(fid) == "工艺 / 钢化"
    assert classify.ensure_path(conn, "pages", ["工艺", "钢化"]) == (fid, "文件夹「工艺 / 钢化」本来就有。")
    # 人点「新建文件夹」时撞上：说「同一层已经有」，不另建
    monkeypatch.setattr(classify, "load", lambda _c: classify.Shelf())
    assert classify.add_folder(conn, "pages", "工艺") == (None, "同一层已经有「工艺」。")


def test_depth_and_count_limits(conn, monkeypatch) -> None:
    conf = {**classify.DEFAULTS, "max_depth": 2, "max_folders": 3}
    monkeypatch.setattr(classify, "settings", lambda cfg=None: dict(conf))
    a, _ = classify.add_folder(conn, "pages", "甲")
    b, _ = classify.add_folder(conn, "pages", "乙", parent_id=a)
    assert classify.add_folder(conn, "pages", "丙", parent_id=b) == (None, "「甲 / 乙」下面不能再建一层了（最多 2 层）。")
    assert classify.ensure_path(conn, "pages", "x / y / z") == (None, "文件夹最多 2 层。")
    classify.add_folder(conn, "pages", "丁")
    assert classify.add_folder(conn, "pages", "戊") == (None, "这一棵树最多 3 个文件夹，没有再建。")
    assert classify.ensure_path(conn, "pages", "戊") == (None, "这一棵树最多 3 个文件夹，没有再建。")
    assert classify.load(conn).count("pages") == 3


# ---------------------------------------------------------------- 两棵树

def test_two_trees_never_mix_and_a_page_moved_back_finds_its_folder(conn) -> None:
    craft, _ = classify.add_folder(conn, "pages", "工艺")
    norms, _ = classify.add_folder(conn, "industry", "国标")
    gb = _page(conn, "GB/T 99999-2025 钢化玻璃", industry=True)
    ours = _page(conn, "钢化工艺作业指导书", kind="reference")
    assert classify.set_folder(conn, [gb], craft) == (False, "这一页在另一个页签，没动。")
    assert classify.set_folder(conn, [gb], norms)[0] and classify.set_folder(conn, [ours], craft)[0]
    assert store.set_industry(conn, [ours.db_id], True).startswith("放进行业通识 1 页。")
    moved = _fresh(conn, ours)
    shelf = classify.load(conn)
    assert shelf.folder_of(moved) == 0, "文件夹在另一棵树上：读的时候算未分类"
    nodes = classify.nodes(shelf, [_fresh(conn, gb), moved], "industry")
    assert [(n.name, n.count) for n in nodes] == [("全部", 2), ("未分类", 1), ("国标", 1)]
    assert store.set_industry(conn, [ours.db_id], False).startswith("放回公司知识 1 页。")
    assert classify.load(conn).folder_of(_fresh(conn, ours)) == craft, "挪回原来那一边回到原文件夹"


def test_nodes_pick_tag_choices_and_keyword_hits_are_pure(conn) -> None:
    craft, _ = classify.add_folder(conn, "pages", "工艺")
    temper, _ = classify.add_folder(conn, "pages", "钢化", parent_id=craft)
    a, b, c = _page(conn, "钢化炉参数"), _page(conn, "铝条规格"), _page(conn, "交货说明")
    classify.set_folder(conn, [a], temper)
    classify.set_folder(conn, [b], craft)
    classify.change_tags(conn, [a, c], add=["钢化"])
    classify.change_tags(conn, [b], add=["中空"])
    shelf = classify.load(conn)
    rows = [_fresh(conn, p) for p in (a, b, c)]
    assert [(n.name, n.count, n.depth) for n in classify.nodes(shelf, rows, "pages")] == [
        ("全部", 3, 0), ("未分类", 1, 0), ("工艺", 2, 0), ("钢化", 1, 1)]
    assert [(n.name, n.count) for n in shelf.nodes(rows, "pages", tag="钢化")] == [
        ("全部", 2), ("未分类", 1), ("工艺", 1), ("钢化", 1)]
    assert [p.title for p in classify.pick(shelf, rows, str(craft))] == ["钢化炉参数", "铝条规格"]
    assert [p.title for p in classify.pick(shelf, rows, classify.NONE_KEY)] == ["交货说明"]
    assert [p.title for p in classify.pick(shelf, rows, classify.ALL_KEY, tag="#中空")] == ["铝条规格"]
    assert classify.tag_choices(shelf, rows) == [("钢化", 2), ("中空", 1)]
    assert classify.tag_hit_refs(shelf, "钢") == {f"db:{a.db_id}", f"db:{c.db_id}"}
    # 列表按关键词查库只查标题正文：标签命中的那几页由调用方另外补查
    hit, why = store.pages_by_ids(conn, [int(r[3:]) for r in classify.tag_hit_refs(shelf, "中空")])
    assert not why and [p.title for p in hit] == ["铝条规格"]
    assert listing.keyword_hit(rows[1], "中空", tags=shelf.tags_of(rows[1]))
    assert not listing.keyword_hit(rows[1], "中空")
    assert [p.title for p in listing.filter_file_rows(rows, rules=False, keyword="中空", tags_of=shelf.tags_of)] == \
        ["铝条规格"]


def test_empty_list_facts_name_the_folder_and_the_tag() -> None:
    assert listing.empty_fact("", "", folder="工艺 / 钢化") == "「工艺 / 钢化」里没有页。"
    assert listing.empty_fact("", "", tag="中空") == "没有标签是「中空」的页。"
    assert listing.empty_fact("X", "", folder="工艺", tag="中空") == "「工艺」里没有匹配「X」、标签是「中空」的页。"
    assert listing.empty_fact("", "") == listing.NO_PAGES
    assert listing.columns(False) == ["编号", "适用", "版式", "阶段", "客户", "类型", "级别", "状态", "来源", "提议人",
                                      "标签", "标题"]
    assert "标签" not in listing.columns(True)


# ---------------------------------------------------------------- 权限

def test_permissions_gate_every_write(conn, monkeypatch) -> None:
    craft, _ = classify.add_folder(conn, "pages", "工艺")
    company = _page(conn, "公司的页")
    mine = _page(conn, "我的页", owner="czme")
    _as(monkeypatch, _who("czme"))                        # 没有「维护知识库」
    assert classify.add_folder(conn, "pages", "新") == (None, "没有「维护知识库」权限，没有新建文件夹。")
    assert classify.set_folder(conn, [company], craft) == (False, "没有「维护知识库」权限，没有改。")
    assert classify.change_tags(conn, [company], add=["钢化"]) == (False, "没有「维护知识库」权限，没有改。")
    assert classify.set_folder(conn, [mine], craft)[0], "自己的个人页不要「维护知识库」"
    assert classify.change_tags(conn, [mine], add=["钢化"])[0]
    assert not classify.can_edit("pages") and classify.can_label([mine]) and not classify.can_label([company])
    fresh = Page(slug="", title="刚交的提议", body="正文", kind="doc")
    assert store.add_page(conn, fresh, updated_by="czme")[0]
    assert classify.label_new(conn, [fresh], folder_id=craft, tags=["钢化"]) == ""
    shelf = classify.load(conn)
    assert shelf.folder_of(fresh) == craft and shelf.tags_of(fresh) == ("钢化",), "新页写分类人人可"

    _as(monkeypatch, _who("czout", "kb.edit", lim=(limits.SHARED_ONLY,)))
    assert classify.set_folder(conn, [mine], 0) == (False, f"{limits.READ_ONLY_SAID}，没有改。")
    other = Page(slug="", title="外协那边", body="正文", kind="doc")
    _as(monkeypatch, ALL)
    assert store.add_page(conn, other, updated_by="t")[0]
    _as(monkeypatch, _who("czout", "kb.edit", lim=(limits.SHARED_ONLY,)))
    classify.label_new(conn, [other], folder_id=craft, tags=["x"])
    assert classify.load(conn).label_of(other) is None, "外协一行都不写"

    _as(monkeypatch, _who("czhid", "kb.edit", lim=(limits.KB_HIDDEN,)))
    assert classify.add_folder(conn, "pages", "新") == (None, "这个账号看不到公司知识库，没有新建文件夹。")

    _as(monkeypatch, _who("czrole", "kb.edit", feats=("kb", "kb.pages")))
    assert classify.add_folder(conn, "industry", "国标") == (
        None, features.hidden_said("kb.industry") + "，没有新建文件夹。")
    assert classify.add_folder(conn, "pages", "新")[0] is not None
    assert classify.can_edit("pages") and not classify.can_edit("industry")


def test_classifying_never_touches_knowledge_pages(conn, monkeypatch) -> None:
    craft, _ = classify.add_folder(conn, "pages", "工艺")
    page = _page(conn, "钢化工艺")
    before = _page_row(conn, page)
    assert classify.set_folder(conn, [page], craft)[0]
    assert classify.change_tags(conn, [page], add=["钢化", "中空"])[0]
    assert classify.set_label(conn, page, folder_id=0, tags=["钢化"])[0]
    assert classify.rename_tag(conn, [page], "钢化", "钢化玻璃")[0]
    assert classify.remove_tag(conn, [page], "钢化玻璃")[0]
    assert classify.place(conn, [(page, craft, ["夹胶"])], updated_by="t") == (1, 0, "")
    assert classify.delete_folder(conn, craft)[0]
    assert _page_row(conn, page) == before, "页本身一个字不动、状态不退回待确认"


def test_rename_and_remove_tags_only_where_the_person_may(conn, monkeypatch) -> None:
    company = _page(conn, "公司的页")
    mine = _page(conn, "我的页", owner="czme")
    classify.change_tags(conn, [company], add=["钢化", "中空"])
    classify.change_tags(conn, [mine], add=["钢化"])
    _as(monkeypatch, _who("czme"))
    ok, said = classify.rename_tag(conn, [company, mine], "钢化", "钢化玻璃")
    assert ok and said == "已把 1 页的标签「钢化」改成「钢化玻璃」。另有 1 页没有改：没有「维护知识库」权限。"
    _as(monkeypatch, ALL)
    shelf = classify.load(conn)
    assert shelf.tags_of(mine) == ("钢化玻璃",) and shelf.tags_of(company) == ("钢化", "中空")
    assert classify.remove_tag(conn, [company, mine], "中空") == (True, "已从 1 页去掉标签「中空」。")
    assert classify.remove_tag(conn, [company], "彩釉") == (False, "没有带标签「彩釉」的页。")


def test_label_new_cuts_tags_and_never_files_a_page_in_the_other_tree(conn) -> None:
    craft, _ = classify.add_folder(conn, "pages", "工艺")
    gb = _page(conn, "GB/T 11944-2025 中空玻璃", industry=True)
    said = classify.label_new(conn, [gb], folder_id=craft, tags=[f"t{i}" for i in range(10)], orig_sha256="ab" * 32,
                              orig_name="GB-T 11944.pdf")
    assert said == "另有 2 个标签没有收（一页最多 8 个、每个最多 16 个字）。"
    lab = classify.load(conn).label_of(gb)
    assert lab.folder_id == 0 and len(lab.tags) == 8 and lab.orig_sha256 == "ab" * 32
    skipped = Page(slug="x", title="被跳过的页", body="正文", id="db:x")
    assert classify.ref_of(skipped) == "" and classify.label_new(conn, [skipped], tags=["钢化"]) == ""
    assert conn.execute("SELECT COUNT(*) FROM knowledge_labels").fetchone()[0] == 1


# ---------------------------------------------------------------- 编辑小窗

def test_save_labelled_three_ways(conn) -> None:
    craft, _ = classify.add_folder(conn, "pages", "工艺")
    page = _page(conn, "钢化工艺")
    row = _fresh(conn, page)
    edit = f"db:{page.db_id}"
    same = _fresh(conn, page)
    assert maintain.save_labelled(conn, same, edit, row=row, folder_id=0, tags=[], who="t") == \
        maintain.Saved(True, "没有改动。")
    before = _page_row(conn, page)
    got = maintain.save_labelled(conn, _fresh(conn, page), edit, row=row, folder_id=craft, tags=["钢化"], who="t")
    assert got.ok and got.labels and not got.content
    assert _page_row(conn, page) == before, "只改了分类：不退回待确认"
    shelf = classify.load(conn)
    assert shelf.folder_of(page) == craft and shelf.tags_of(page) == ("钢化",)
    changed = _fresh(conn, page)
    changed.body = "改过的正文。"
    got = maintain.save_labelled(conn, changed, edit, row=_fresh(conn, page), folder_id=0, tags=["钢化", "中空"],
                                 who="t")
    assert got.ok and got.content and got.labels
    assert _fresh(conn, page).status == "pending" and _fresh(conn, page).body == "改过的正文。"
    shelf = classify.load(conn)
    assert shelf.folder_of(page) == 0 and shelf.tags_of(page) == ("钢化", "中空")
    too_many = maintain.save_labelled(conn, _fresh(conn, page), edit, row=_fresh(conn, page),
                                      tags=[f"t{i}" for i in range(9)], who="t")
    assert too_many == maintain.Saved(False, "一页最多 8 个标签，没有存。")
    new = Page(slug="", title="新的一页", body="正文", kind="doc")
    got = maintain.save_labelled(conn, new, "", folder_id=craft, tags=["彩釉"], who="t")
    assert got.ok and got.content and got.labels and classify.load(conn).folder_of(new) == craft


def test_menu_names_and_questions_are_names() -> None:
    assert maintain.folder_delete_question("工艺") == "删除文件夹「工艺」？"
    assert maintain.tag_drop_question("中空") == "从所有页去掉标签「中空」？"
    body = maintain.import_question(["a.pdf", "b.pdf"], folder="工艺 / 钢化")[1]
    assert body.split("\n")[0] == "把这 2 份文件导入公司知识「工艺 / 钢化」？"
    assert maintain.import_question(["a.pdf"], folder="未分类") == maintain.import_question(["a.pdf"])
    for name in (maintain.MENU_TO_FOLDER, maintain.MENU_ADD_TAG, maintain.MENU_REMOVE_TAG, maintain.MENU_NEW_FOLDER,
                 maintain.MENU_NEW_SUB, maintain.MENU_RENAME, maintain.MENU_DEL_FOLDER, maintain.MENU_TAG_DROP,
                 maintain.MENU_SORT):
        assert name and len(name) <= 8 and "，" not in name


# ---------------------------------------------------------------- 终审（2026-11-08）

def test_a_folder_whose_parent_is_gone_counts_as_missing_and_its_pages_land_in_unsorted(conn) -> None:
    """另一台机器删「工艺」的同时，这一台拿着还有「工艺」的那一份在它下面建了「钢化」、放了页：「钢化」那一行的上一层
    不在了——当它不在（页落「未分类」、树上数得着），不然那几页哪一格都不在、只在「全部」里。"""
    craft, _ = classify.add_folder(conn, "pages", "工艺")
    temper, _ = classify.add_folder(conn, "pages", "钢化", parent_id=craft)
    a = _page(conn, "钢化炉")
    assert classify.set_folder(conn, [a], temper)[0]
    conn.execute("DELETE FROM knowledge_folders WHERE id = ?", (craft,))      # 另一台机器的删，只删到了「工艺」那一行
    conn.commit()
    shelf = classify.load(conn)
    assert temper not in shelf.folders and shelf.folder_of(a) == 0
    nodes = {n.key: n.count for n in classify.nodes(shelf, [a], "pages")}
    assert nodes == {classify.ALL_KEY: 1, classify.NONE_KEY: 1}, nodes
    # 上一层在另一棵树上的、成了环的同样不算
    top, _ = classify.add_folder(conn, "industry", "国标")
    conn.execute("UPDATE knowledge_folders SET parent_id = ? WHERE id = ?", (top, temper))
    conn.commit()
    assert temper not in classify.load(conn).folders


def test_deleting_a_folder_counts_only_the_pages_the_viewer_can_see(conn, monkeypatch) -> None:
    """别人放进这个公司文件夹的个人页照样挪出来，但结果那一句不数它（同树上的计数，也不该告诉他藏着几页别人的页）。"""
    craft, _ = classify.add_folder(conn, "pages", "工艺")
    company = _page(conn, "公司的页")
    theirs = _page(conn, "别人的个人页", owner="czother")
    assert classify.set_folder(conn, [company, theirs], craft)[0]
    ok, said = classify.delete_folder(conn, craft)
    assert ok and said == "已删除文件夹「工艺」，里面的 1 页挪进了「未分类」。", said
    shelf = classify.load(conn)
    assert shelf.folder_of(company) == 0 and shelf.folder_of(theirs) == 0, "看不见的那一页也挪了"
