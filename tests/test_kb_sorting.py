# -*- coding: utf-8 -*-
"""「整理分类」：模型只交建议、程序核、人勾了才放（`bll/knowledge/sorting.py`，2026-11-08）。

锁（计划第四节）：
- 程序核：编号要在这一批里（多交的、重复的丢掉），路径过名字规矩与层数，看不出 / 不合规的那一格照现在的；
  已有的照树上那一个，新的标「（新建）」，这一次要新建的文件夹（各层分开数）不超过 `sort_new_folders`；标签归一、照已有写法；
- 提示词里「已有的标签」只摆看的人看得见的那几页上的（别人的个人页上的不交给百炼，2026-11-08 复核）；
- 分批问、报进度；第一批没成说「没整理成：原因」，后面的没成说「后面 N 页没整理成：原因」；按了停止什么都不交；
- 没有「维护知识库」：只有全是自己的个人页时能整理、提示词里写着不许新建、建议里的新路径丢掉，`apply` 再拒一遍；
- `apply` 整份重新核：先建浅层再建深层，标签整个换，不对的文件夹、另一棵树上的页不放并点名；两张表不在说那一句。
模型一律是假的（`chat_fn` 打桩；不给时 conftest 钉成 mock，`suggest` 说演示模式）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.ai.llm_client import LlmError  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.knowledge import classify, sorting, store  # noqa: E402
from bll.knowledge.model import Page, tag_industry  # noqa: E402
from bll.store import db  # noqa: E402


class _Result:
    def __init__(self, content: str, *, stopped: bool = False, truncated: bool = False) -> None:
        self.content, self.stopped, self.truncated = content, stopped, truncated


def _chat(*replies):
    """假模型：依次回 `replies`（dict 转 JSON；Exception 就抛；_Result 原样回），记下每次收到的提示词。"""
    calls: list[str] = []
    todo = list(replies)

    def fn(messages, **_kw):
        calls.append(messages[0]["content"])
        got = todo.pop(0) if todo else {"items": []}
        if isinstance(got, Exception):
            raise got
        if isinstance(got, _Result):
            return got
        return _Result(got if isinstance(got, str) else json.dumps(got, ensure_ascii=False))

    fn.calls = calls
    return fn


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "sort.db"))
    yield c
    c.close()


def _page(conn, title: str, *, owner: str = "", body: str = "正文一段。", industry: bool = False) -> Page:
    p = Page(slug="", title=title, body=body, kind="doc", owner=owner)
    if industry:
        p.kind = "reference"
        tag_industry(p)
    ok, said = store.add_page(conn, p, updated_by="t")
    assert ok, said
    return p


def _conf(**over) -> dict:
    return {**classify.DEFAULTS, **over}


def test_suggestions_are_checked_and_new_folders_capped(conn) -> None:
    craft, _ = classify.add_folder(conn, "pages", "工艺")
    pages = [_page(conn, t, body=f"{t}的正文" * 50) for t in ("钢化炉参数", "铝条规格", "包装要求", "说不清的")]
    classify.change_tags(conn, [pages[1]], add=["铝材"])
    reply = {"items": [
        {"id": 1, "folder": "工艺", "tags": ["钢化", "#钢化"]},
        {"id": 2, "folder": "工艺/中空", "tags": "中空、铝条"},
        {"id": 3, "folder": "包装", "tags": []},                  # 第二个新文件夹：超了上限，照现在的
        {"id": 4, "folder": "a/b/c/d/e", "tags": ["x"]},          # 太深：照现在的
        {"id": 9, "folder": "工艺"},                              # 不在这一批
        {"id": 1, "folder": "包装"},                              # 重复
        "不是一条",
    ]}
    chat = _chat(reply)
    got = sorting.suggest(conn, pages, section="pages", conf=_conf(sort_new_folders=1), chat_fn=chat)
    assert got.ok and not got.said and got.can_create and got.new_paths == [("工艺", "中空")]
    by = {s.title: s for s in got.items}
    assert set(by) == {"钢化炉参数", "铝条规格", "包装要求", "说不清的"}
    assert (by["钢化炉参数"].folder_id, by["钢化炉参数"].tags, by["钢化炉参数"].changed) == (craft, ("钢化",), True)
    assert by["铝条规格"].new and by["铝条规格"].folder_id is None
    assert by["铝条规格"].folder_text == "工艺 / 中空（新建）" and by["铝条规格"].prefill == ("铝材", "中空", "铝条")
    assert (by["包装要求"].folder_id, by["包装要求"].changed) == (0, False)
    assert by["说不清的"].folder_text == "未分类" and by["说不清的"].tags == ("x",) and by["说不清的"].changed
    prompt = chat.calls[0]
    assert "已有的文件夹：\n工艺" in prompt and "已有的标签：铝材" in prompt and "这一批最多新建 1 个" in prompt
    assert "【编号 1】标题：钢化炉参数｜类型：制度文档｜原件：未提供" in prompt
    excerpt = next(ln for ln in prompt.split("\n") if ln.startswith("正文开头：钢化炉参数"))
    assert len(excerpt) == len("正文开头：") + 300 + len("……"), "正文开头只交 sort_excerpt_chars 字"
    assert '{"items"' in prompt and "{max_depth}" not in prompt


def test_an_empty_folder_from_the_model_keeps_the_page_where_it_is(conn) -> None:
    craft, _ = classify.add_folder(conn, "pages", "工艺")
    page = _page(conn, "钢化炉参数")
    classify.set_folder(conn, [page], craft)
    got = sorting.suggest(conn, [page], section="pages", conf=_conf(), chat_fn=_chat(
        {"items": [{"id": 1, "folder": "", "tags": ["钢化"]}]}))
    (s,) = got.items
    assert s.folder_id == craft and s.current_path == "工艺" and s.prefill == ("钢化",) and s.changed


def test_batches_report_progress_and_say_why_they_stopped(conn) -> None:
    pages = [_page(conn, f"第{i}页") for i in range(7)]
    seen: list[tuple] = []
    good = {"items": [{"id": i, "folder": "", "tags": ["甲"]} for i in range(1, 6)]}
    got = sorting.suggest(conn, pages, section="pages", conf=_conf(sort_batch=5), progress=lambda a, b: seen.append((a, b)),
                          chat_fn=_chat(good, LlmError("连不上模型服务")))
    assert seen == [(0, 7), (5, 7)] and len(got.items) == 5
    assert got.ok and got.said == "后面 2 页没整理成：连不上模型服务。"
    got = sorting.suggest(conn, pages, section="pages", conf=_conf(), chat_fn=_chat(LlmError("连不上模型服务")))
    assert not got.ok and got.said == "没整理成：连不上模型服务。" and not got.items
    got = sorting.suggest(conn, pages, section="pages", conf=_conf(), chat_fn=_chat("这不是 JSON"))
    assert got.said == "没整理成：模型这次没有按格式回答。"
    got = sorting.suggest(conn, pages, section="pages", conf=_conf(), chat_fn=_chat(_Result('{"items": [', truncated=True)))
    assert got.said == "没整理成：模型交回来的内容被截断了。"
    got = sorting.suggest(conn, pages, section="pages", conf=_conf(), chat_fn=_chat(_Result("", stopped=True)))
    assert got.stopped and not got.ok and got.said == "" and not got.items
    got = sorting.suggest(conn, pages, section="pages", conf=_conf())        # 不给 chat_fn：conftest 钉的是 mock
    assert not got.ok and got.said == "没整理成：模型是演示模式。"
    assert sorting.suggest(conn, [], section="pages").said == sorting.NOTHING_SAID


def test_without_kb_edit_only_own_pages_and_no_new_folders(conn, monkeypatch) -> None:
    craft, _ = classify.add_folder(conn, "pages", "工艺")
    company = _page(conn, "公司的页")
    mine = [_page(conn, "我的一页", owner="czme"), _page(conn, "我的另一页", owner="czme")]
    monkeypatch.setattr("bll.auth.service.current_identity",
                        lambda: Identity("czme", "pro", "cloud", "jxqc", caps=()))
    assert sorting.allowed([company], "pages") == (False, False, "没有「维护知识库」权限")
    assert sorting.allowed([company, *mine], "pages")[0] is False
    got = sorting.suggest(conn, [company], section="pages", conf=_conf(), chat_fn=_chat())
    assert not got.ok and got.said == "没有「维护知识库」权限，没有整理。"
    assert sorting.allowed(mine, "pages") == (True, False, "")
    chat = _chat({"items": [{"id": 1, "folder": "工艺", "tags": []}, {"id": 2, "folder": "新的", "tags": ["乙"]}]})
    got = sorting.suggest(conn, mine, section="pages", conf=_conf(), chat_fn=chat)
    assert got.ok and not got.can_create and got.new_paths == []
    assert "不许新建文件夹" in chat.calls[0]
    by = {s.title: s for s in got.items}
    assert by["我的一页"].folder_id == craft and by["我的另一页"].folder_id == 0 and not by["我的另一页"].new
    ok, said = sorting.apply(conn, [(mine[0], craft, []), (mine[1], "新的（新建）", ["乙"])], section="pages",
                             updated_by="czme")
    assert ok and said == "已放好 1 页。另有 1 页要放进新文件夹，没有放。"
    shelf = classify.load(conn)
    assert shelf.folder_of(mine[0]) == craft and shelf.count("pages") == 1 and shelf.label_of(mine[1]) is None
    assert sorting.apply(conn, [(company, craft, [])], section="pages") == (False, "没有「维护知识库」权限，没有整理。")


def test_apply_builds_shallow_then_deep_and_rechecks_everything(conn, monkeypatch) -> None:
    p1, p2, p3, p4, p5 = (_page(conn, t) for t in ("钢化炉", "中空", "交货", "年份", "不对的"))
    gb = _page(conn, "GB/T 11944-2025 中空玻璃", industry=True)
    classify.change_tags(conn, [p3], add=["旧的"])
    suggestion = sorting.Suggestion(page=p2, ref=classify.ref_of(p2), title="中空", folder=("工艺",), folder_id=None,
                                    new=True, prefill=("中空",))
    ok, said = sorting.apply(conn, [(p1, "工艺 / 钢化（新建）", ["钢化"]), suggestion, (p3, 0, []),
                                    (p4, "2024", ["年"]), (p5, 9999, []), (gb, "工艺", [])],
                             section="pages", updated_by="t")
    assert ok and said == "已放好 4 页，新建 3 个文件夹。另有 2 页的文件夹不对，没有放。"
    shelf = classify.load(conn)
    assert shelf.path_text(shelf.folder_of(p1)) == "工艺 / 钢化" and shelf.tags_of(p1) == ("钢化",)
    assert shelf.path_text(shelf.folder_of(p2)) == "工艺" and shelf.tags_of(p2) == ("中空",)
    assert shelf.folder_of(p3) == 0 and shelf.tags_of(p3) == (), "标签按框里写的整个换"
    assert shelf.path_text(shelf.folder_of(p4)) == "2024", "字符串一律是路径：名字可以就是「2024」"
    assert shelf.label_of(p5) is None and shelf.label_of(gb) is None
    monkeypatch.setattr(classify, "settings", lambda cfg=None: _conf(sort_new_folders=1))
    ok, said = sorting.apply(conn, [(p1, "包装 / 木箱", [])], section="pages")
    assert not ok and said == "另有 1 页要放进新文件夹，没有放。", "包装 / 木箱 要建两层，已经超了"
    ok, said = sorting.apply(conn, [(p1, "运输", []), (p2, "包装", [])], section="pages")
    assert ok and said == "已放好 1 页，新建 1 个文件夹。另有 1 页要放进新文件夹，没有放。"
    assert sorting.apply(conn, [], section="pages") == (False, classify.NOTHING_SAID)


def test_scope_is_the_selection_or_the_unfiled_rows_of_this_tree(conn) -> None:
    craft, _ = classify.add_folder(conn, "pages", "工艺")
    filed = _page(conn, "放好了的")
    classify.set_folder(conn, [filed], craft)
    loose = [_page(conn, f"没放的{i}") for i in range(3)]
    gb = _page(conn, "GB/T 11944-2025 中空玻璃", industry=True)
    shelf = classify.load(conn)
    rows = [filed, *loose, gb]
    pages, note = sorting.scope_pages(shelf, rows, "pages", conf=_conf())
    assert [p.title for p in pages] == ["没放的0", "没放的1", "没放的2"] and note == ""
    pages, note = sorting.scope_pages(shelf, rows, "pages", selected=[filed, gb], conf=_conf())
    assert [p.title for p in pages] == ["放好了的"]
    pages, note = sorting.scope_pages(shelf, rows, "pages", conf=_conf(sort_max_pages=2))
    assert len(pages) == 2 and note == "一次最多整理 2 页，这一次整理前 2 页。"
    assert [p.title for p in sorting.scope_pages(shelf, rows, "industry", conf=_conf())[0]] == [gb.title]


def test_only_tags_the_person_can_see_go_into_the_prompt(conn, monkeypatch) -> None:
    """「已有的标签」只摆看的人看得见的那几页上的（`classify.vocabulary`，2026-11-08 复核）：别人的个人页上的标签不交给百炼、
    也不拿来当写法；公司共享的、自己的个人页上的照摆；行业通识那一棵树上的不摆进公司知识的整理。"""
    theirs = _page(conn, "张三的私人笔记", owner="czzs")
    classify.change_tags(conn, [theirs], add=["张三客户王总回扣"])
    shared = _page(conn, "公司的另一页")
    classify.change_tags(conn, [shared], add=["中空"])
    mine = _page(conn, "李四的笔记", owner="czls")
    classify.change_tags(conn, [mine], add=["李四自己的"])
    gb = _page(conn, "GB/T 11944-2025 中空玻璃", industry=True)
    classify.change_tags(conn, [gb], add=["国标"])
    target = _page(conn, "要整理的页")
    monkeypatch.setattr("bll.auth.service.current_identity",
                        lambda: Identity("czls", "pro", "cloud", "jxqc", caps=("kb.edit",)))
    chat = _chat({"items": [{"id": 1, "folder": "", "tags": ["中空", "ABC"]}]})
    got = sorting.suggest(conn, [target], section="pages", conf=_conf(), chat_fn=chat)
    assert got.ok, got.said
    line = next(ln for ln in chat.calls[0].split("\n") if ln.startswith("已有的标签："))
    assert line == "已有的标签：中空、李四自己的", line
    assert "张三客户王总回扣" not in chat.calls[0] and "国标" not in line
    (s,) = got.items
    assert s.tags == ("中空", "ABC")
    shelf = classify.load(conn)
    assert shelf.known_tags([theirs]) == ["张三客户王总回扣"] and shelf.known_tags([]) == [], "只看交进来的那几页"
    assert sorting.prompt_for([target], shelf=shelf, section="pages", conf=_conf(), can_create=True, budget=1,
                              names={}).count("张三客户王总回扣") == 0, "不交词表时只摆这一批自己的"


def test_original_names_go_into_the_prompt(conn, tmp_path) -> None:
    from bll.knowledge import originals

    page = _page(conn, "中空玻璃")
    src = tmp_path / "GB-T 11944-2025.pdf"
    src.write_bytes(b"%PDF-1.7 hollow glass")
    ok, said = originals.attach_path(conn, page, src)
    assert ok, said
    chat = _chat({"items": []})
    sorting.suggest(conn, [store.pages_of(conn, [page.db_id])[0]], section="pages", conf=_conf(), chat_fn=chat)
    assert "｜原件：GB-T 11944-2025.pdf" in chat.calls[0]


def test_missing_tables_are_said(conn) -> None:
    page = _page(conn, "钢化")
    conn.execute("DROP TABLE knowledge_labels")
    conn.execute("DROP TABLE knowledge_folders")
    conn.commit()
    got = sorting.suggest(conn, [page], section="pages", conf=_conf(), chat_fn=_chat())
    assert not got.ok and got.said == classify.MISSING_SAID
    assert sorting.apply(conn, [(page, 0, [])], section="pages") == (False, classify.MISSING_SAID)
