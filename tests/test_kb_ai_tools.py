# -*- coding: utf-8 -*-
"""明言AI 管知识库的文件夹、标签、原件，把对话里的文件存进知识库（2026-11-08，计划第七节，`bll/ai/kb_tools.py`）。

用户 2026-11-07：「需要一个用文件夹和 tag 分类的知识管理格式」；拍板 5：导入、新增时不让 AI 自动归类。锁：
- 五个新工具照计划那张表登记：kb_folder_list 只读；kb_folder_create、kb_file_import 只新增、不弹卡（2026-11-05「只新增的直接做」）；
  kb_folder_edit、kb_page_classify 弹卡，卡上那一句（`ToolSpec.brief`）写清动的是什么；建 / 改 / 删文件夹要「维护知识库」，给页分类的闸在 bll
  （自己的个人页不拦）；中文名；知识组里每个 kb_* 工具都在 TOOL_VIEW（看不到公司知识库的人一个都用不了）；
- 带段（页签）的工具先过岗位那一段（`features.allowed('kb.'+段)`），在 bll 这一层拒；
- kb_page_search 按文件夹（含子文件夹、「未分类」）/ 标签找、关键词也认标签，每行带文件夹 / 标签 / 原件；
  kb_page_get 多交这三样，原件只在看得见时带 file_id；别人的个人页与用户记忆读不到；
- kb_page_propose 与 kb_file_import 不收文件夹与标签，新页落「未分类」；
- kb_file_import 缺省用对话里刚放进来的那几份、看不见的编号一份都不取件；认上已经导过的（①～④）只报「已有」、一个字不写；
- kb_folder_edit 删文件夹连同子文件夹、页挪到上一层；改名同一层重名在卡片之前拦下；
- 两张分类表不在：文件夹那几样说那一句，查页照常（只是不带文件夹与标签）。
库是临时 SQLite（conftest 隔离数据盘、库、模型、云存储），身份按用例换 `bll.auth.service.current_identity`；
知识文件里的页（随程序发的那几份种子）一律换成空的，数页数时不掺进来。
"""

from __future__ import annotations

import ast
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bll.ai.chat_service as cs  # noqa: E402
from bll.ai import kb_tools, tools  # noqa: E402
from bll.ai.chat_service import TurnState, _denial  # noqa: E402
from bll.ai.llm_client import ChatResult, ToolCall  # noqa: E402
from bll.ai.tool_names import tool_name_zh  # noqa: E402
from bll.auth import limits  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.knowledge import classify, originals, store  # noqa: E402
from bll.knowledge import doc_digest as D  # noqa: E402
from bll.knowledge.model import Page, tag_industry  # noqa: E402
from bll.store import db  # noqa: E402
from bll.store.customer_overview import KB_ORIGINAL_KIND, hidden_file_said, size_text  # noqa: E402

_NEW = ("kb_folder_list", "kb_folder_create", "kb_folder_edit", "kb_page_classify", "kb_file_import")
#: 单机模式（全权）
ALL = Identity("", "admin", "standalone")
SOURCE = ("钢化玻璃加工要求\n"
          "1、钢化炉最大加工尺寸 3600×22000mm，最小 300×400mm。\n"
          "2、中空玻璃间隔条用 12A 铝条，充氩气。\n")
GOOD = {"summary": "钢化与中空玻璃的加工要求。",
        "points": ["钢化炉最大加工尺寸 3600×22000mm，最小 300×400mm", "中空玻璃间隔条用 12A 铝条，充氩气"]}


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "kb_ai.db"))
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _no_seed_pages(monkeypatch):
    """随程序发的那几份知识文件不掺进来（页数、标签都只数用例自己造的）；要文件里的页的用例自己再换。"""
    monkeypatch.setattr("bll.knowledge.sources.load_shipped", lambda: ([], []))


def _as(monkeypatch, ident) -> None:
    monkeypatch.setattr("bll.auth.service.current_identity", lambda: ident)


def _who(name: str = "czme", *caps: str, lim=(), feats=None) -> Identity:
    return Identity(name, "pro", "cloud", "jxqc", caps=tuple(caps), limits=tuple(lim), features=feats)


def _page(conn, title: str, *, owner: str = "", industry: bool = False, body: str = "正文一段。") -> Page:
    p = Page(slug="", title=title, body=body, kind="doc", owner=owner)
    if industry:
        p.kind = "reference"
        tag_industry(p)
    ok, said = store.add_page(conn, p, updated_by="测试")
    assert ok, said
    return p


def _txt(tmp_path, name: str = "钢化工艺.txt", text: str = SOURCE) -> Path:
    p = tmp_path / "in" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def _sha(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _library_file(conn, path: Path, *, name: str, order_id=None) -> int:
    """资源页 / 对话里登记过的一份业务文件（库里那一行的名字取 src_path 的最后一截）。"""
    cur = conn.execute("INSERT INTO files(order_id, sha256, src_path, kind, doc_kind, parse_status)"
                       " VALUES(?, ?, ?, 'doc', 'other', 'registered')", (order_id, _sha(path), f"D:/客户/{name}"))
    conn.commit()
    return int(cur.lastrowid)


def _rows(conn, table: str) -> list[dict]:
    return [dict(r) for r in conn.execute(f"SELECT * FROM {table} ORDER BY id").fetchall()]


def _snapshot(conn) -> dict:
    return {t: _rows(conn, t) for t in ("files", "knowledge_pages", "knowledge_labels", "knowledge_folders")}


def _kb_rows(conn) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM files WHERE doc_kind = ? ORDER BY id",
                                          (KB_ORIGINAL_KIND,)).fetchall()]


def _ids(conn, args: dict) -> list:
    return [p["id"] for p in json.loads(kb_tools.kb_page_search(conn, args))["pages"]]


class _Result:
    def __init__(self, content: str) -> None:
        self.content, self.stopped, self.truncated = content, False, False


def _chat(messages, **_kw):
    return _Result(json.dumps(GOOD, ensure_ascii=False))


# ---------------------------------------------------------------- 登记：照计划那张表

def test_the_new_tools_are_registered_as_the_plan_table_says() -> None:
    T = tools.TOOLS
    assert T["kb_folder_list"].readonly is True
    for name in _NEW[1:]:
        assert T[name].readonly is False and T[name].surface == "data", name
    # 只新增的不弹卡、改已有的弹卡（`asks_card` 就是 chat_service 判的那一道）
    assert tools.asks_card(T["kb_folder_create"], lambda: None, {"folder": "工艺"}) is False
    assert tools.asks_card(T["kb_file_import"], lambda: None, {}) is False
    assert tools.asks_card(T["kb_folder_edit"], lambda: None, {"folder": "工艺", "action": "delete"}) is True
    assert tools.asks_card(T["kb_page_classify"], lambda: None, {"ids": ["1"], "folder": "工艺"}) is True
    # 建 / 改 / 删文件夹要「维护知识库」；给页分类的闸在 bll（自己的个人页不拦）；存文件照新增
    assert T["kb_folder_create"].requires_cap == T["kb_folder_edit"].requires_cap == "kb.edit"
    assert T["kb_page_classify"].requires_cap == "" and T["kb_file_import"].requires_cap == ""
    assert T["kb_folder_list"].requires_cap == ""
    for name in ("kb_folder_edit", "kb_page_classify"):
        assert T[name].brief is not None and T[name].precheck is not None, name
    assert T["kb_file_import"].needs_ctx is True
    assert set(_NEW) <= set(tools.TOOL_GROUPS["knowledge"][2])
    assert {n: tool_name_zh(n) for n in _NEW} == {
        "kb_folder_list": "看知识库文件夹", "kb_folder_create": "新建知识库文件夹", "kb_folder_edit": "改知识库文件夹",
        "kb_page_classify": "给知识页分类", "kb_file_import": "把文件存进知识库"}
    # 拍板 5：导入、新增时不让 AI 归类
    for name in ("kb_page_propose", "kb_file_import"):
        props = set(T[name].parameters["properties"])
        assert not props & {"folder", "folder_id", "tag", "tags", "add_tags"}, name
    assert {"folder", "tag"} <= set(T["kb_page_search"].parameters["properties"])
    assert "folder" in T["focus_dict"].parameters["properties"]
    assert "知识页的文件夹与标签" in tools.TOOL_GROUPS["knowledge"][1]
    # 网页版服务端（Python 3.10）也走这几份（明言AI 的对话照它们登记工具）
    for rel in ("bll/ai/kb_tools.py", "bll/ai/tools.py", "bll/ai/tool_names.py"):
        ast.parse((ROOT / rel).read_text(encoding="utf-8"), filename=rel, feature_version=(3, 10))


def test_every_kb_tool_in_the_knowledge_group_is_out_of_reach_when_the_kb_is_hidden(conn, monkeypatch) -> None:
    kb_names = [n for n in tools.TOOL_GROUPS["knowledge"][2] if n.startswith("kb_")]
    assert set(_NEW) <= set(kb_names)
    for name in kb_names:
        assert tools.TOOL_VIEW.get(name) == "kb.hidden", f"{name} 不在 TOOL_VIEW 里，看不到公司知识库的人照样用得了"
    _as(monkeypatch, _who("czme", "kb.edit", "kb.review", lim=(limits.KB_HIDDEN,)))
    shown = {s["function"]["name"] for s in tools.tool_schemas("normal")}
    assert not set(kb_names) & shown
    hidden = limits.VIEW_HIDDEN_SAID[limits.KB_HIDDEN]
    assert _denial(tools.TOOLS["kb_folder_list"], TurnState(session_id=1, messages=[])) == \
        (f"{hidden}，「看知识库文件夹」不能用，没有做。", "（工具 kb_folder_list）")
    # 绕过 chat_service 直接调 handler：bll 那一层照样拒
    assert kb_tools.kb_folder_list(conn, {}) == f"{hidden}，没有列。"
    assert kb_tools.kb_file_import(conn, {"file_ids": [1]}) == f"{hidden}，没有导入。"


def test_tools_with_a_tab_stop_in_bll_when_the_role_cannot_use_that_tab(conn, monkeypatch) -> None:
    _as(monkeypatch, ALL)
    craft, _ = classify.add_folder(conn, "pages", "工艺")
    std = _page(conn, "GB/T 11944 中空玻璃", industry=True)
    own = _page(conn, "工艺页")
    before = _snapshot(conn)
    _as(monkeypatch, _who("czme", "kb.edit", "kb.review", feats=("kb", "kb.industry")))
    no = "这个岗位用不了「公司知识」"
    assert kb_tools.kb_folder_list(conn, {"section": "pages"}) == f"{no}，没有列。"
    assert kb_tools.kb_folder_create(conn, {"folder": "钢化"}) == f"{no}，没有新建文件夹。"
    assert kb_tools.precheck_kb_folder_edit(conn, {"folder": "工艺", "action": "delete"}) == f"{no}，没有改。"
    assert kb_tools.kb_folder_edit(conn, {"folder": "工艺", "action": "delete"}) == f"{no}，没有改。"
    assert kb_tools.precheck_kb_page_classify(conn, {"ids": [own.db_id], "add_tags": ["钢化"]}) == f"{no}，没有改。"
    assert kb_tools.kb_page_classify(conn, {"ids": [own.db_id], "add_tags": ["钢化"]}) == f"{no}，没有改。"
    assert kb_tools.kb_file_import(conn, {"file_ids": [1]}) == f"{no}，没有导入。"
    assert kb_tools.kb_page_get(conn, {"id": own.db_id}) == f"{no}，没有读。"
    assert _snapshot(conn) == before
    # 行业通识那一段照常；查页只列用得了的那一段
    assert json.loads(kb_tools.kb_folder_list(conn, {"section": "industry"}))["页签"] == "行业通识"
    assert _ids(conn, {}) == [std.db_id]
    assert classify.load(conn).folders.keys() == {craft}


# ---------------------------------------------------------------- 看文件夹

def test_folder_list_counts_only_pages_the_person_can_see(conn, monkeypatch) -> None:
    _as(monkeypatch, ALL)
    craft, _ = classify.add_folder(conn, "pages", "工艺")
    temper, _ = classify.add_folder(conn, "pages", "钢化", parent_id=craft)
    a, b = _page(conn, "钢化炉尺寸"), _page(conn, "磨边要求")
    mine, other = _page(conn, "我的笔记", owner="czme"), _page(conn, "别人的笔记", owner="czother")
    _page(conn, "中空玻璃国标", industry=True)
    assert classify.set_folder(conn, [a, mine, other], temper)[0]
    assert classify.set_folder(conn, [b], craft)[0]
    assert classify.change_tags(conn, [a], add=["钢化"])[0]
    assert classify.change_tags(conn, [other], add=["机密"])[0]
    _as(monkeypatch, _who("czme"))
    got = json.loads(kb_tools.kb_folder_list(conn, {}))
    assert got["页签"] == "公司知识"
    assert [(row["文件夹"], row["页数"]) for row in got["文件夹"]] == [
        ("全部", 3), ("未分类", 0), ("工艺", 3), ("工艺 / 钢化", 2)], "别人的个人页、行业通识的页不数"
    assert got["已有的标签"] == [{"标签": "钢化", "页数": 1}], "别人的个人页上的标签不摆"
    industry = json.loads(kb_tools.kb_folder_list(conn, {"section": "行业通识"}))
    assert [(row["文件夹"], row["页数"]) for row in industry["文件夹"]] == [("全部", 1), ("未分类", 1)]
    assert kb_tools.kb_folder_list(conn, {"section": "规则"}) == \
        "section 只认 pages（公司知识）和 industry（行业通识），收到的是「规则」。"


# ---------------------------------------------------------------- 查页、读页

def test_search_by_folder_tag_and_keyword_on_tags(conn, monkeypatch) -> None:
    _as(monkeypatch, ALL)
    craft, _ = classify.add_folder(conn, "pages", "工艺")
    temper, _ = classify.add_folder(conn, "pages", "钢化", parent_id=craft)
    a = _page(conn, "钢化炉尺寸", body="最大 3600×22000。")
    b = _page(conn, "磨边要求", body="精磨四边。")
    c = _page(conn, "包装说明", body="铁架裸片。")
    classify.set_folder(conn, [a], temper)
    classify.set_folder(conn, [b], craft)
    classify.change_tags(conn, [b], add=["中空"])
    assert sorted(_ids(conn, {"folder": "工艺"})) == sorted([a.db_id, b.db_id]), "含子文件夹"
    assert _ids(conn, {"folder": "工艺/钢化"}) == _ids(conn, {"folder": "工艺 / 钢化"}) == [a.db_id]
    assert _ids(conn, {"folder": "未分类"}) == [c.db_id]
    assert sorted(_ids(conn, {"folder": "全部"})) == sorted([a.db_id, b.db_id, c.db_id])
    assert _ids(conn, {"tag": "中空"}) == [b.db_id]
    assert _ids(conn, {"keyword": "中空"}) == [b.db_id], "正文里没有这两个字：标签命中也算"
    assert kb_tools.kb_page_search(conn, {"folder": "不存在"}) == "没有「不存在」这个文件夹。"
    assert kb_tools.kb_page_search(conn, {"folder": "工艺", "tag": "钢化"}) == "「工艺」里没有标签是「钢化」的页。"
    rows = {p["id"]: p for p in json.loads(kb_tools.kb_page_search(conn, {}))["pages"]}
    assert rows[a.db_id]["文件夹"] == "工艺 / 钢化" and rows[a.db_id]["标签"] == []
    assert rows[b.db_id]["文件夹"] == "工艺" and rows[b.db_id]["标签"] == ["中空"]
    assert rows[c.db_id]["文件夹"] == "未分类" and rows[c.db_id]["原件"] == "未提供"


def test_search_lists_and_files_a_page_from_the_knowledge_files_by_its_own_id(conn, monkeypatch) -> None:
    shipped = Page(slug="plant", title="设备与加工能力", body="钢化炉最大 22000", kind="doc", source="local",
                   id="local:本厂工艺/plant")
    monkeypatch.setattr("bll.knowledge.sources.load_shipped", lambda: ([shipped], []))
    _as(monkeypatch, ALL)
    craft, _ = classify.add_folder(conn, "pages", "工艺")
    said = kb_tools.kb_page_classify(conn, {"ids": ["local:本厂工艺/plant"], "folder": "工艺", "add_tags": ["炉子"]})
    assert said == "已把 1 页放进「工艺」。 已给 1 页加上标签「炉子」。"
    assert classify.load(conn).labels["local:本厂工艺/plant"].folder_id == craft
    got = json.loads(kb_tools.kb_page_search(conn, {"folder": "工艺"}))
    assert [p["id"] for p in got["pages"]] == ["local:本厂工艺/plant"] and got["pages"][0]["标签"] == ["炉子"]
    assert _ids(conn, {"keyword": "炉子"}) == ["local:本厂工艺/plant"], "标题正文里没有这两个字：文件里的页也认标签"
    assert kb_tools.kb_page_search(conn, {"keyword": "炉子", "folder": "未分类"}) == "「未分类」里没有匹配「炉子」的页。"


def test_get_carries_folder_tags_and_the_original_only_when_visible(conn, monkeypatch, tmp_path) -> None:
    _as(monkeypatch, ALL)
    craft, _ = classify.add_folder(conn, "pages", "工艺")
    src = _txt(tmp_path)
    page = _page(conn, "钢化工艺")
    fid, said = originals.register(conn, str(src), name="钢化工艺.txt", send=False)
    assert fid is not None and not said, said
    assert store.set_file(conn, [page.db_id], fid, gate=False)[0] == 1
    classify.note_original(conn, [page], sha256=_sha(src), name="钢化工艺.txt")
    classify.set_folder(conn, [page], craft)
    classify.change_tags(conn, [page], add=["钢化"])
    got = json.loads(kb_tools.kb_page_get(conn, {"id": page.db_id}))
    assert got["文件夹"] == "工艺" and got["标签"] == ["钢化"]
    assert got["原件"] == {"文件名": "钢化工艺.txt", "大小": size_text(src.stat().st_size), "file_id": fid}
    row = json.loads(kb_tools.kb_page_search(conn, {"keyword": "钢化工艺"}))["pages"][0]
    assert row["原件"] == f"钢化工艺.txt　{size_text(src.stat().st_size)}"
    # 挂着一份业务文件的老页：那份文件在他看不到的订单文件夹里，原件就是「未提供」、不交编号
    oid = int(conn.execute("INSERT INTO orders(customer, status) VALUES('冠鲁', 'collecting')").lastrowid)
    bid = _library_file(conn, _txt(tmp_path, "报价说明.txt", "报价说明。"), name="报价说明.txt", order_id=oid)
    legacy = _page(conn, "报价说明")
    store.set_file(conn, [legacy.db_id], bid, gate=False)
    assert json.loads(kb_tools.kb_page_get(conn, {"id": legacy.db_id}))["原件"]["file_id"] == bid
    _as(monkeypatch, Identity("czwds", "pro", "cloud", "jxqc", caps=(), limits=(limits.CONFIRMED_ONLY,)))
    got = json.loads(kb_tools.kb_page_get(conn, {"id": legacy.db_id}))
    assert got["原件"] == "未提供", "看不见的原件不交编号"
    # 查页那一格同一个判据：看不见的原件连名字都不摆（originals.cell 看 visible）
    listed = kb_tools.kb_page_search(conn, {"keyword": "报价说明"})
    (row,) = json.loads(listed)["pages"]
    assert row["id"] == legacy.db_id and row["原件"] == "未提供", "看不见的原件不摆名字"
    assert "报价说明.txt" not in listed and str(bid) not in json.dumps(row["原件"], ensure_ascii=False)


def test_a_keyword_on_someone_elses_tag_does_not_list_their_personal_page(conn, monkeypatch) -> None:
    """关键词也认标签：标签在另一张表里，按标签命中的页由 store.pages_by_ids 按「公司的 + 这个人的」补查——
    别人的个人页上打着同一个标签也不许列出来（标题、正文都没有这两个字，只有标签有）。"""
    _as(monkeypatch, ALL)
    mine = _page(conn, "我的笔记", owner="czme", body="自己的。")
    other = _page(conn, "别人的机要", owner="czother", body="不给看。")
    assert classify.change_tags(conn, [mine, other], add=["机密"])[0]
    _as(monkeypatch, _who("czme"))
    assert _ids(conn, {"keyword": "机密"}) == [mine.db_id], "自己的页按标签命中；别人的个人页不列"
    assert _ids(conn, {"tag": "机密"}) == [mine.db_id]
    assert "别人的机要" not in kb_tools.kb_page_search(conn, {"keyword": "机密"})


def test_get_never_reads_someone_elses_personal_page_or_a_memory(conn, monkeypatch) -> None:
    _as(monkeypatch, ALL)
    other = _page(conn, "别人的笔记", owner="czother", body="机密。")
    mine = _page(conn, "我的笔记", owner="czme", body="自己的。")
    mem = int(conn.execute("INSERT INTO knowledge_pages(slug, owner, feature, kind, title, body, status)"
                           " VALUES('m', 'czme', 'chat', 'memory', '称呼', '叫我张工', 'confirmed')").lastrowid)
    conn.commit()
    _as(monkeypatch, _who("czme"))
    assert kb_tools.kb_page_get(conn, {"id": other.db_id}) == f"没有编号为 {other.db_id} 的页。"
    assert kb_tools.kb_page_get(conn, {"id": mem}) == f"没有编号为 {mem} 的页。"
    assert json.loads(kb_tools.kb_page_get(conn, {"id": f"db:{mine.db_id}"}))["正文"] == "自己的。"


# ---------------------------------------------------------------- 提议一页：不收文件夹与标签

def test_propose_takes_no_folder_or_tags_and_the_page_lands_unclassified(conn, monkeypatch) -> None:
    desc = tools.TOOLS["kb_page_propose"].description
    assert "「未分类」" in desc and "kb_page_classify" in desc, "模型要知道新页落未分类、归类另走 kb_page_classify"
    _as(monkeypatch, ALL)
    craft, _ = classify.add_folder(conn, "pages", "工艺")
    said = kb_tools.kb_page_propose(conn, {"title": "钢化炉尺寸", "body": "宽不超过 3600", "folder": "工艺",
                                           "folder_id": craft, "tags": ["钢化"], "add_tags": ["钢化"]})
    assert said.startswith("已记下「钢化炉尺寸」"), said
    (page,), _why = store.list_pages(conn, owner=None)
    shelf = classify.load(conn)
    assert shelf.folder_of(page) == 0 and shelf.tags_of(page) == () and shelf.label_of(page) is None
    assert _rows(conn, "knowledge_labels") == []


# ---------------------------------------------------------------- 给页分类（弹卡）

def test_classify_moves_and_tags_and_never_touches_the_page_itself(conn, monkeypatch) -> None:
    _as(monkeypatch, ALL)
    craft, _ = classify.add_folder(conn, "pages", "工艺")
    temper, _ = classify.add_folder(conn, "pages", "钢化", parent_id=craft)
    a, b = _page(conn, "钢化炉尺寸"), _page(conn, "磨边要求")
    pages_before = _rows(conn, "knowledge_pages")
    spec = tools.TOOLS["kb_page_classify"]
    args = {"ids": [str(a.db_id), b.db_id], "folder": "工艺/钢化", "add_tags": ["钢化", "#钢化"]}
    assert spec.precheck(conn, args) == ""
    brief = spec.brief(conn, args, None)
    assert brief.said == "把「钢化炉尺寸」、「磨边要求」放进文件夹「工艺 / 钢化」，加标签：钢化。", brief
    assert {r.name: r.value for r in brief.rows if r.value} == {
        "哪几页": "「钢化炉尺寸」、「磨边要求」", "放进": "工艺 / 钢化", "加标签": "钢化"}
    assert spec.handler(conn, args) == "已把 2 页放进「工艺 / 钢化」。 已给 2 页加上标签「钢化」。"
    shelf = classify.load(conn)
    assert {shelf.folder_of(p) for p in (a, b)} == {temper} and shelf.tags_of(a) == ("钢化",)
    assert _rows(conn, "knowledge_pages") == pages_before, "分类一个字都不写 knowledge_pages（不退回待确认）"
    args = {"ids": [a.db_id], "folder": "未分类", "remove_tags": "钢化"}
    assert spec.brief(conn, args, None).said == "把「钢化炉尺寸」放进「未分类」，去掉标签：钢化。"
    assert spec.handler(conn, args) == "已把 1 页放进「未分类」。 已给 1 页去掉标签「钢化」。"
    assert spec.brief(conn, {"ids": [b.db_id], "add_tags": ["中空"], "remove_tags": ["钢化"]}, None).said == \
        "给「磨边要求」加标签：中空，去掉标签：钢化。"


def test_classify_is_stopped_before_the_card_when_it_cannot_be_done(conn, monkeypatch) -> None:
    _as(monkeypatch, ALL)
    classify.add_folder(conn, "pages", "工艺")
    company = _page(conn, "公司页")
    mine = _page(conn, "我的页", owner="czme")
    other = _page(conn, "别人的页", owner="czother")
    std = _page(conn, "GB/T 11944 中空玻璃", industry=True)
    spec = tools.TOOLS["kb_page_classify"]
    assert spec.precheck(conn, {"ids": [company.db_id], "folder": "不存在"}) == "公司知识里没有「不存在」这个文件夹。"
    assert spec.precheck(conn, {"ids": [std.db_id], "folder": "工艺"}) == "行业通识里没有「工艺」这个文件夹。", "两棵树"
    assert spec.precheck(conn, {"ids": [company.db_id], "folder": "全部"}) == "「全部」不是文件夹，放不进去。"
    assert spec.precheck(conn, {"ids": [company.db_id]}).startswith("参数缺失：folder")
    assert spec.precheck(conn, {"ids": [999], "add_tags": ["x"]}) == "没有编号为 999 的页。"
    assert spec.precheck(conn, {"ids": [company.db_id, 999], "add_tags": ["x"]}) == "没有编号为 999 的页。一页都没有改。"
    assert spec.precheck(conn, {"ids": ["rule:3"], "add_tags": ["x"]}) == "「rule:3」不是公司知识页的编号。"
    # 做不了的那几种弹卡前就拦下了；那一句照样说得出、不点名
    unsure = spec.brief(conn, {"ids": [company.db_id], "folder": "不存在"}, None)
    assert unsure.said == "给 1 页知识页分类（这几页或要放进的文件夹没查到）。" and "公司页" not in unsure.said
    labels_before = _rows(conn, "knowledge_labels")
    assert spec.handler(conn, {"ids": [company.db_id], "folder": "不存在"}) == "公司知识里没有「不存在」这个文件夹。"
    assert _rows(conn, "knowledge_labels") == labels_before
    # 没有「维护知识库」：公司共享的页卡片之前就拦下，自己的个人页照放；别人的个人页当没有
    _as(monkeypatch, _who("czme"))
    assert spec.precheck(conn, {"ids": [company.db_id], "folder": "工艺"}) == "没有「维护知识库」权限，没有改。"
    assert spec.handler(conn, {"ids": [company.db_id], "folder": "工艺"}) == "没有「维护知识库」权限，没有改。"
    assert spec.precheck(conn, {"ids": [mine.db_id], "folder": "工艺"}) == ""
    assert spec.handler(conn, {"ids": [mine.db_id], "folder": "工艺"}) == "已把 1 页放进「工艺」。"
    assert spec.precheck(conn, {"ids": [other.db_id], "add_tags": ["x"]}) == f"没有编号为 {other.db_id} 的页。"


# ---------------------------------------------------------------- 按编号动页的老工具：同 kb_page_get 那一道闸

def test_the_old_page_writers_never_touch_what_get_cannot_read(conn, monkeypatch) -> None:
    """kb_page_get 读不到的页（别人的个人页、用户记忆、岗位用不了那一段的页），kb_page_update / hide / confirm / delete
    也动不了；删除的确认卡上不摆它们的标题；一页都动不了时弹卡前就拦下（2026-11-08 复核）。"""
    _as(monkeypatch, ALL)
    company = _page(conn, "公司页")
    std = _page(conn, "GB/T 11944 中空玻璃", industry=True)
    mine = _page(conn, "我的笔记", owner="czme")
    other = _page(conn, "别人的机密笔记", owner="czother")
    pending = Page(slug="", title="待确认的页", body="正文。", kind="doc", status="pending")
    assert store.add_page(conn, pending, updated_by="测试")[0]
    mem = int(conn.execute("INSERT INTO knowledge_pages(slug, owner, feature, kind, title, body, status)"
                           " VALUES('m', 'czother', 'chat', 'memory', '他的称呼', '叫他老王', 'confirmed')").lastrowid)
    conn.commit()
    gone = f"没有编号为 {other.db_id} 的页。 没有编号为 {mem} 的页。"
    T = tools.TOOLS
    for name in ("kb_page_update", "kb_page_hide", "kb_page_confirm", "kb_page_delete"):
        assert T[name].precheck is not None, name

    # 有「维护知识库」「审核确认」的人：别人的个人页与用户记忆当没有
    _as(monkeypatch, _who("czme", "kb.edit", "kb.review"))
    before = _snapshot(conn)
    brief = T["kb_page_delete"].brief(conn, {"ids": [other.db_id, mem, company.db_id]}, None)
    # 别人的个人页、用户记忆不摆标题，只写没查到
    assert brief.said == (f"删除公司知识 3 页：知识页（编号 {other.db_id}，没查到）、知识页（编号 {mem}，没查到）、"
                          f"「公司页」（编号 {company.db_id}，公司共享）。"), brief
    assert "他的称呼" not in brief.said and other.title not in brief.said
    assert T["kb_page_delete"].precheck(conn, {"ids": [other.db_id, mem]}) == gone, "一页都动不了：卡片之前就拦下"
    assert T["kb_page_delete"].precheck(conn, {"ids": [other.db_id, company.db_id]}) == ""
    assert kb_tools.kb_page_delete(conn, {"ids": [other.db_id, mem]}) == gone
    assert kb_tools.kb_page_hide(conn, {"ids": [other.db_id, mem]}) == gone
    assert kb_tools.kb_page_confirm(conn, {"ids": [mem]}) == f"没有编号为 {mem} 的页。"
    assert kb_tools.kb_page_update(conn, {"id": other.db_id, "body": "改"}) == f"没有编号为 {other.db_id} 的页。"
    assert T["kb_page_update"].precheck(conn, {"id": mem, "body": "改"}) == f"没有编号为 {mem} 的页。"
    assert _snapshot(conn) == before, "一个字都没动"
    said = kb_tools.kb_page_hide(conn, {"ids": [company.db_id, other.db_id]})
    assert said == f"已关掉 1 页。 没有编号为 {other.db_id} 的页。", said

    # 岗位只有「行业通识」：公司知识那一段的页一页都不动，行业通识的照常
    _as(monkeypatch, _who("czme", "kb.edit", "kb.review", feats=("kb", "kb.industry")))
    before = _snapshot(conn)
    no = "这个岗位用不了「公司知识」"
    assert kb_tools.kb_page_update(conn, {"id": mine.db_id, "body": "改"}) == f"{no}，没有改。"
    assert kb_tools.kb_page_hide(conn, {"ids": [pending.db_id]}) == f"{no}，没有改。"
    assert kb_tools.kb_page_confirm(conn, {"ids": [pending.db_id]}) == f"{no}，没有改。"
    assert kb_tools.kb_page_delete(conn, {"ids": [std.db_id, mine.db_id]}) == f"{no}，没有删。"
    assert T["kb_page_delete"].precheck(conn, {"ids": [mine.db_id]}) == f"{no}，没有删。"
    assert T["kb_page_hide"].precheck(conn, {"ids": [pending.db_id]}) == f"{no}，没有改。"
    assert _snapshot(conn) == before
    assert T["kb_page_hide"].precheck(conn, {"ids": [std.db_id]}) == ""
    assert kb_tools.kb_page_hide(conn, {"ids": [std.db_id]}) == "已关掉 1 页。"

    # 自己的个人页照旧不要权限
    _as(monkeypatch, _who("czme"))
    assert kb_tools.kb_page_delete(conn, {"ids": [mine.db_id]}) == "已删除 1 页。"


# ---------------------------------------------------------------- 文件夹：建（不弹卡）、改名与删（弹卡）

def test_folder_create_runs_without_a_card_and_edit_says_what_goes(conn, monkeypatch) -> None:
    _as(monkeypatch, ALL)
    create, edit = tools.TOOLS["kb_folder_create"], tools.TOOLS["kb_folder_edit"]
    assert create.handler(conn, {"folder": "工艺/钢化"}) == "已新建文件夹「工艺 / 钢化」。"
    assert create.handler(conn, {"folder": "工艺 / 钢化"}) == "文件夹「工艺 / 钢化」本来就有。"
    assert create.handler(conn, {"folder": "未分类"}) == "「全部」「未分类」不是文件夹，没有新建。"
    assert create.handler(conn, {"folder": "a/b/c/d/e"}) == "文件夹最多 4 层。"
    assert create.handler(conn, {}).startswith("参数缺失：folder")
    assert create.handler(conn, {"folder": "规范", "section": "industry"}) == "已新建文件夹「规范」。"
    shelf = classify.load(conn)
    craft, temper = shelf.resolve_path("pages", "工艺"), shelf.resolve_path("pages", "工艺/钢化")
    assert shelf.resolve_path("industry", "规范") and shelf.resolve_path("pages", "规范") is None, "两棵树互不串"
    p = _page(conn, "钢化炉尺寸")
    classify.set_folder(conn, [p], temper)
    rename = {"folder": "工艺/钢化", "action": "rename", "new_name": "钢化线"}
    assert edit.precheck(conn, rename) == ""
    told = edit.brief(conn, rename, None)
    assert (told.title, told.said) == ("给文件夹改名", "把文件夹「工艺 / 钢化」改名为「钢化线」。"), told
    assert edit.handler(conn, rename) == "已把文件夹「工艺 / 钢化」改名为「钢化线」。"
    classify.add_folder(conn, "pages", "包装", parent_id=craft)
    assert edit.precheck(conn, {"folder": "工艺/钢化线", "action": "改名", "new_name": "包装"}) == "同一层已经有「包装」。"
    assert edit.precheck(conn, {"folder": "工艺/钢化线", "action": "rename", "new_name": "a/b"}) == "文件夹名里不能有斜杠。"
    assert edit.precheck(conn, {"folder": "工艺/钢化线", "action": "rename"}) == "参数缺失：new_name（这一层的新名字）"
    delete = {"folder": "工艺", "action": "delete"}
    assert edit.precheck(conn, delete) == ""
    told = edit.brief(conn, delete, None)
    assert (told.title, told.said) == ("删除文件夹", "删除文件夹「工艺」（连同下面 2 个）。"), told
    assert edit.handler(conn, delete) == "已删除文件夹「工艺」（连同下面 2 个），里面的 1 页挪进了「未分类」。"
    assert classify.load(conn).folder_of(p) == 0
    assert store.pages_of(conn, [p.db_id])[0].title == "钢化炉尺寸", "页本身一个字不动"
    assert edit.precheck(conn, delete) == "公司知识里没有「工艺」这个文件夹。"
    assert edit.precheck(conn, {"folder": "未分类", "action": "delete"}) == "「未分类」不是文件夹，改不了。"
    assert edit.precheck(conn, {"folder": "规范", "action": "move", "section": "industry"}) == \
        "action 只认 rename（改名）和 delete（删除），收到的是「move」。"
    assert edit.brief(conn, {"folder": "不存在", "action": "delete"}, None).said == "删除文件夹「不存在」（没查到）。"
    # 没有「维护知识库」：模型看不见、chat_service 拦，handler 直接调也在 classify 那一道拒
    _as(monkeypatch, _who("czme"))
    assert create.handler(conn, {"folder": "新的"}) == "没有「维护知识库」权限，没有新建文件夹。"
    assert "没有「维护知识库」权限" in _denial(create, TurnState(session_id=1, messages=[]))[0]
    names = {s["function"]["name"] for s in tools.tool_schemas("normal")}
    assert "kb_folder_create" not in names and "kb_folder_edit" not in names
    assert {"kb_folder_list", "kb_page_classify", "kb_file_import"} <= names


def test_without_the_two_tables_folders_say_why_and_search_still_works(conn, monkeypatch) -> None:
    _as(monkeypatch, ALL)
    p = _page(conn, "钢化炉尺寸")
    conn.execute("DROP TABLE knowledge_labels")
    conn.execute("DROP TABLE knowledge_folders")
    conn.commit()
    assert kb_tools.kb_folder_list(conn, {}) == classify.MISSING_SAID
    assert kb_tools.kb_folder_create(conn, {"folder": "工艺"}) == classify.MISSING_SAID
    assert kb_tools.kb_page_search(conn, {"folder": "工艺"}) == classify.MISSING_SAID
    assert kb_tools.precheck_kb_page_classify(conn, {"ids": [p.db_id], "add_tags": ["钢化"]}) == classify.MISSING_SAID
    row = json.loads(kb_tools.kb_page_search(conn, {}))["pages"][0]
    assert "文件夹" not in row and "标签" not in row and row["原件"] == "未提供"
    got = json.loads(kb_tools.kb_page_get(conn, {"id": p.db_id}))
    assert "文件夹" not in got and got["原件"] == "未提供"


# ---------------------------------------------------------------- 把文件存进知识库（不弹卡）

def test_file_import_takes_the_files_just_put_into_the_conversation(conn, monkeypatch, tmp_path) -> None:
    _as(monkeypatch, ALL)
    classify.add_folder(conn, "pages", "工艺")
    src = _txt(tmp_path)
    std = _txt(tmp_path, "GB-T 11944-2025 中空玻璃.txt", "中空玻璃\n5.1 露点应低于 -40 ℃。\n")
    bid = _library_file(conn, src, name="钢化工艺.txt")
    sid = _library_file(conn, std, name="GB-T 11944-2025 中空玻璃.txt")
    paths = {bid: src, sid: std}
    fetched: list[int] = []

    def materialize(_c, row, **_k):
        fetched.append(row["id"])
        return str(paths[row["id"]]), ""

    monkeypatch.setattr("bll.store.blobs.materialize", materialize)
    business = {i: dict(conn.execute("SELECT * FROM files WHERE id = ?", (i,)).fetchone()) for i in (bid, sid)}
    ctx = SimpleNamespace(context_files=[{"file_id": bid, "name": "钢化工艺.txt", "batch": True}], should_stop=None)
    said = tools.TOOLS["kb_file_import"].handler(conn, {}, ctx)
    assert fetched == [bid], "不传编号：用对话里刚放进来的那几份"
    assert said.startswith("「钢化工艺.txt」：记下了参考资料「钢化工艺」（编号 "), said
    pages, _why = store.list_pages(conn, owner=None)
    shelf = classify.load(conn)
    assert pages and all(shelf.folder_of(p) == 0 for p in pages), "新页落「未分类」"
    (kb,) = _kb_rows(conn)
    assert {p.file_id for p in pages} == {kb["id"]} and kb["id"] != bid and kb["sha256"] == _sha(src)
    said = kb_tools.kb_file_import(conn, {"file_ids": [sid], "section": "industry"}, ctx)
    assert "行业通识「" in said, said
    for i, row in business.items():
        assert dict(conn.execute("SELECT * FROM files WHERE id = ?", (i,)).fetchone()) == row, "业务那一行一个字不动"
    assert kb_tools.kb_file_import(conn, {}) == "参数缺失：file_ids（库里的文件编号；用户刚放进对话的那几份可以不传）"
    assert kb_tools.kb_file_import(conn, {"file_ids": [99999]}) == "库里没有编号为 99999 的文件。"


def test_file_import_only_reports_a_known_file_and_writes_nothing(conn, monkeypatch, tmp_path) -> None:
    _as(monkeypatch, ALL)
    src = _txt(tmp_path)
    first = D.import_item(conn, D.Item(name=src.name, path=str(src)), chat_fn=_chat)
    assert first.saved == 2, first.said
    conn.execute("UPDATE knowledge_pages SET file_id = NULL")      # 缺原件：人再拖一次会补，AI 这条路不补
    conn.commit()
    old = Page(slug="", title="标准加工工艺", body="老的全文。", kind="reference",
               source_ref="从文件导入：标准加工工艺.doc")
    assert store.add_page(conn, old, updated_by="测试")[0]
    renamed = _library_file(conn, src, name="钢化工艺（定稿）.txt")
    named_src = _txt(tmp_path / "b", "标准加工工艺.docx", "不一样的内容")
    named = _library_file(conn, named_src, name="标准加工工艺.docx")
    paths = {renamed: src, named: named_src}
    monkeypatch.setattr("bll.store.blobs.materialize", lambda _c, row, **_k: (str(paths[row["id"]]), ""))
    heals: list = []
    real = D.import_item

    def spy(*a, **k):
        heals.append(k.get("heal"))
        return real(*a, **k)

    monkeypatch.setattr(D, "import_item", spy)
    full = next(p for p in store.list_pages(conn, owner=None)[0] if p.title == "钢化工艺")
    before = _snapshot(conn)
    said = kb_tools.kb_file_import(conn, {"file_ids": [renamed, named]})
    assert heals == [False, False], "AI 那条路一律 heal=False"
    assert said == (f"「钢化工艺（定稿）.txt」：已有「钢化工艺」（编号 {full.db_id}）。 "
                    f"「标准加工工艺.docx」：已有「标准加工工艺」（编号 {old.db_id}）。")
    assert _snapshot(conn) == before, "认上了已有的页只报、一个字不写（不补原件、不另存）"


def test_file_import_reports_rules_two_and_four_without_mending(conn, monkeypatch, tmp_path) -> None:
    """② 分类行记着这份原件的指纹、④ 同 slug 的参考资料页全文逐字相同：AI 这条路都只报「已有」、不补原件不补要点；
    同一份文件人拖进来（heal=True）就会补——证明这两页确实缺东西，「一个字没写」不是白来的。"""
    from bll.knowledge.model import REFERENCE, slugify

    _as(monkeypatch, ALL)
    noted_src = _txt(tmp_path / "b", "钢化工艺（新）.txt", "钢化规程第二版。\n")
    noted = Page(slug="", title="钢化工艺规程", body="规程正文。", kind=REFERENCE)
    assert store.add_page(conn, noted, updated_by="测试")[0]
    classify.note_original(conn, [noted], sha256=_sha(noted_src), name="钢化工艺规程.pdf")
    same_src = _txt(tmp_path / "c")
    full = D.read_full(str(same_src), same_src.name)
    assert full.ok, full.note
    same = Page(slug=slugify(full.title), title=full.title, body=full.body, kind=REFERENCE)
    assert store.add_page(conn, same, updated_by="测试")[0]
    first = _library_file(conn, noted_src, name=noted_src.name)
    second = _library_file(conn, same_src, name=same_src.name)        # 标题照文件名起：④ 认的是这一份真会用的 slug
    paths = {first: noted_src, second: same_src}
    monkeypatch.setattr("bll.store.blobs.materialize", lambda _c, row, **_k: (str(paths[row["id"]]), ""))
    before = _snapshot(conn)
    said = kb_tools.kb_file_import(conn, {"file_ids": [first, second]})
    assert said == (f"「{noted_src.name}」：已有「钢化工艺规程」（编号 {noted.db_id}）。 "
                    f"「{same_src.name}」：已有「{full.title}」（编号 {same.db_id}）。")
    assert _snapshot(conn) == before, "② ④ 认上了只报、不补原件、不另写要点"
    for src, page in ((noted_src, noted), (same_src, same)):
        out = D.import_item(conn, D.Item(name=src.name, path=str(src)), chat_fn=_chat)
        assert out.original_id is not None, out.said
        assert store.pages_of(conn, [page.db_id])[0].file_id == out.original_id, "人拖进来那条路补上了原件"
    assert {r["sha256"] for r in _kb_rows(conn)} == {_sha(noted_src), _sha(same_src)}


def test_file_import_never_fetches_a_file_the_person_cannot_see(conn, monkeypatch, tmp_path) -> None:
    _as(monkeypatch, ALL)
    oid = int(conn.execute("INSERT INTO orders(customer, status) VALUES('冠鲁', 'collecting')").lastrowid)
    bid = _library_file(conn, _txt(tmp_path, "报价说明.txt", "报价说明。"), name="报价说明.txt", order_id=oid)
    fetched: list[int] = []

    def materialize(_c, row, **_k):
        fetched.append(row["id"])
        return "", "取不回来"

    monkeypatch.setattr("bll.store.blobs.materialize", materialize)
    _as(monkeypatch, Identity("czwds", "pro", "cloud", "jxqc", caps=(), limits=(limits.CONFIRMED_ONLY,)))
    said = kb_tools.kb_file_import(conn, {"file_ids": [bid]})
    assert fetched == [] and said == f"{hidden_file_said(conn, bid)}，没有导入（编号 {bid}）。"
    assert store.list_pages(conn, owner=None)[0] == [] and _kb_rows(conn) == []


def test_file_import_never_files_a_standard_into_a_tab_the_role_cannot_use(conn, monkeypatch, tmp_path) -> None:
    """存进「公司知识」时名字像标准的会被自动存进「行业通识」：岗位用不了「行业通识」的人，这一份不取件、不导入；
    别的照导，落在公司知识。岗位用得了「行业通识」的人照旧（同电脑版拖进来）。"""
    _as(monkeypatch, ALL)
    std = _txt(tmp_path, "GB-T 11944-2025 中空玻璃.txt", "中空玻璃\n5.1 露点应低于 -40 ℃。\n")
    plain = _txt(tmp_path)
    sid = _library_file(conn, std, name="GB-T 11944-2025 中空玻璃.txt")
    pid = _library_file(conn, plain, name="钢化工艺.txt")
    paths = {sid: std, pid: plain}
    fetched: list[int] = []

    def materialize(_c, row, **_k):
        fetched.append(row["id"])
        return str(paths[row["id"]]), ""

    monkeypatch.setattr("bll.store.blobs.materialize", materialize)
    _as(monkeypatch, _who("czme", "kb.review", feats=("kb", "kb.pages")))
    said = kb_tools.kb_file_import(conn, {"file_ids": [sid, pid]})
    assert said.startswith("「GB-T 11944-2025 中空玻璃.txt」：这个岗位用不了「行业通识」，这份标准没有导入。 "), said
    assert fetched == [pid], "那一份标准不取件"
    pages, _why = store.list_pages(conn, owner=None)
    assert pages and all(classify.section_of(p) == "pages" for p in pages), "一页都没写进用不了的那一段"
    assert {p.file_id for p in pages} == {r["id"] for r in _kb_rows(conn)} and len(_kb_rows(conn)) == 1
    # 岗位用得了「行业通识」：照旧自动存进行业通识
    _as(monkeypatch, _who("czme", "kb.review", feats=("kb", "kb.pages", "kb.industry")))
    said = kb_tools.kb_file_import(conn, {"file_ids": [sid]})
    assert "行业通识「" in said, said
    assert any(classify.section_of(p) == "industry" for p in store.list_pages(conn, owner=None)[0])


# ---------------------------------------------------------------- 对话里走一轮：建文件夹直接做、分类弹卡

class _Events:
    def __init__(self) -> None:
        self.items: list[tuple[str, object]] = []

    def __call__(self, kind, payload) -> None:
        self.items.append((kind, payload))

    def kinds(self) -> list[str]:
        return [k for k, _ in self.items]


def _scripted(responses):
    queue = list(responses)

    def fake(messages, **kwargs):
        result = queue.pop(0)
        if kwargs.get("stream_cb") and result.content:
            kwargs["stream_cb"](result.content)
        return result

    return fake


def test_a_chat_turn_creates_without_a_card_and_classifies_through_one(tmp_path, monkeypatch) -> None:
    _as(monkeypatch, ALL)
    db_path = str(tmp_path / "chat_kb.db")
    c = db.connect(db_path)
    page = _page(c, "钢化炉尺寸")
    c.close()
    create = json.dumps({"folder": "工艺"}, ensure_ascii=False)
    move = json.dumps({"ids": [str(page.db_id)], "folder": "工艺", "add_tags": ["钢化"]}, ensure_ascii=False)
    monkeypatch.setattr(cs, "chat", _scripted([
        ChatResult(tool_calls=[ToolCall("c1", "kb_folder_create", create)]),
        ChatResult(tool_calls=[ToolCall("c2", "kb_page_classify", move)]),
        ChatResult(content="放好了"),
    ]))
    svc = cs.ChatService(db_path=db_path)
    ev = _Events()
    state = svc.run_turn(svc.create_session(), "建个工艺文件夹，把钢化炉尺寸放进去", ev)
    created = [p for k, p in ev.items if k == "tool_result" and p["name"] == "kb_folder_create"]
    assert created and created[0]["result"] == "已新建文件夹「工艺」。", "只新增：不弹卡、当场做"
    cards = [p for k, p in ev.items if k == "confirm_required"]
    assert state is not None and len(cards) == 1 and cards[0]["name"] == "kb_page_classify"
    said = "把「钢化炉尺寸」放进文件夹「工艺」，加标签：钢化。"
    assert cards[0]["items"][0]["brief"]["said"] == said
    # 直接执行的新建文件夹：工具条上摆同一种那一句
    told = [p for k, p in ev.items if k == "tool_call" and p["name"] == "kb_folder_create"]
    assert told and told[0]["brief"]["said"] == "在公司知识里新建文件夹「工艺」。"
    c = db.connect(db_path)
    assert classify.load(c).labels == {}, "卡片点之前一个字没写"
    c.close()
    assert svc.resume(state, True, ev) is None
    c = db.connect(db_path)
    shelf = classify.load(c)
    assert shelf.path_text(shelf.folder_of(store.pages_of(c, [page.db_id])[0])) == "工艺"
    assert shelf.tags_of(store.pages_of(c, [page.db_id])[0]) == ("钢化",)
    c.close()


# ---------------------------------------------------------------- 提示词与 3.10

def test_the_knowledge_guide_tells_the_model_when_to_use_them() -> None:
    text = (ROOT / "config" / "prompt_chat.md").read_text(encoding="utf-8")
    _head, guides = cs.split_tool_guides(text)
    for name in (*_NEW, "kb_page_propose", "read_file"):
        assert name in guides["knowledge"], name
    assert "「未分类」" in guides["knowledge"]
    assert "一、**凡是涉及库里数据的问题，必须先调工具，拿到返回再回答。**" in _head, "铁律一一个字没动"
