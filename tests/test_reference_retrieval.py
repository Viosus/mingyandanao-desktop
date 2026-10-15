"""参考资料：国标 / 作业指导书读成一页、按条款切、按问题检索（2026-09-30 第二期）。

用户原话：「首先要录入所有国标文档和深加工工艺」「既然还没上 RAG，那么现在的检索原理是什么？
RAG 的原理又是什么？」「可以用最新版，以及原文可以每次都录入一遍」。

锁的几件事：
① 参考资料**永不按标签整页带**进提示词，只按问题检索；老客户端靠「单据：参考资料」那一格跳过它；
② 切条款只认「往后走」的条号，正文里折行的「…见\\n附录 D。」不当附录标题（实测踩过：第 6 章往后全被吞掉），
   表格里一行一个序号不当章号；
③ 问句里资料没有的词按最稀有算进分母（实测踩过：「今天有哪些订单还没交付」覆盖率 1.00）；
④ 顺着「符合 X.Y 的规定」再取一跳，但不从前言里引；
⑤ 对话里提到的标准号不在这一轮查到的资料里，要说一句。
不碰真 PDF（国标原文不进仓库）：用合成的条款正文。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.knowledge import doc_import, retrieve  # noqa: E402
from bll.knowledge.model import Page, validate_keys  # noqa: E402

_STD_LINES = [
    "GB/T 99999-2025 中空玻璃；2025-12-02 发布，2026-07-01 实施；代替 GB/T 99999-2012。",
    "### 前言", "与 2012 版相比更改了露点（见 6.3）。",
    "### 6 技术要求 > 6.1 尺寸及其偏差 > 6.1.6 外道密封胶深度",
    "刚性间隔条中空玻璃外道密封胶深度应不小于7mm，高层建筑应不小于10mm。",
    "### 6 技术要求 > 6.3 露点", "露点温度应低于-40 ℃。",
    "### 6 技术要求 > 6.6 惰性气体初始含量", "充气中空玻璃的惰性气体初始含量应不小于85%。",
    "### 7 试验方法 > 7.3 露点 > 7.3.4 试验程序", "将露点仪温度降到-40 ℃以下，接触试样表面3 min。",
    "### 8 检验规则 > 8.3 判定规则 > 8.3.2 露点", "全部试样符合 6.3 的规定时为合格。",
]


def _page(body: str, *, title="GB/T 99999-2025 中空玻璃", kind="reference", status="confirmed",
          pid="db:1") -> Page:
    p = Page(slug="gb-t-99999", title=title, body=body, kind=kind, status=status,
             doc_kind=doc_import.REFERENCE_DOC_KIND)
    p.id = pid
    return p


def _std() -> Page:
    return _page("\n".join(_STD_LINES))


def test_reference_pages_never_go_into_prompts_by_tags() -> None:
    from bll.knowledge.assemble import Context, assemble

    got = assemble(Context(feature="chat", text_probe="中空玻璃露点"), pages=[_std()])
    assert got.included == [] and got.omitted == [] and "露点温度" not in got.text
    assert validate_keys(_std()) == []


def test_old_clients_skip_reference_pages_because_of_the_doc_kind_cell() -> None:
    """0.11.0 不认 `reference` 这一类；它判「单据」那一格时，从来没有哪种单据叫「参考资料」。"""
    from bll.knowledge.assemble import Context, _visible

    page = _std()
    page.kind = "doc"            # 老客户端眼里它就是一页普通知识
    for feature, kinds in (("chat", ()), ("format", ()), ("check", ("contract", "material"))):
        hit, _w = _visible(page, Context(feature=feature, doc_kinds=kinds), "", "", set())
        assert hit is False


def test_clauses_are_cut_by_heading_and_cited_with_their_number() -> None:
    chunks = retrieve.chunks_of(_std())
    cites = [c.cite for c in chunks]
    assert "GB/T 99999-2025 中空玻璃 第 6.3 条" in cites
    assert "GB/T 99999-2025 中空玻璃 第 6.1.6 条" in cites
    assert cites[0] == "GB/T 99999-2025 中空玻璃"          # 抬头那一行（版本、实施日期）也是一段


def test_search_finds_the_requirement_and_follows_the_reference() -> None:
    found = retrieve.search("中空玻璃的露点要求是多少", [_std()], top_k=3, min_coverage=0.0)
    assert found.hits and found.hits[0].chunk.clause in ("6.3", "8.3.2")
    cited = [h.chunk.clause for h in found.hits]
    assert "6.3" in cited


def test_synonyms_bridge_what_people_say_and_what_the_standard_says() -> None:
    cfg = {"search": {"synonyms": {"氩气": "惰性气体"}}}
    found = retrieve.search("氩气含量至少多少", [_std()], top_k=1, min_coverage=0.0, cfg=cfg)
    assert found.hits and found.hits[0].chunk.clause == "6.6"


def test_words_absent_from_the_library_lower_the_coverage() -> None:
    """实测踩过：原先资料里没有的词不进分母，「今天有哪些订单还没交付」覆盖率 1.00。"""
    found = retrieve.search("今天有哪些订单还没交付", [_std()], top_k=1, min_coverage=0.0)
    assert not found.hits or found.hits[0].coverage < 0.3
    text, _f = retrieve.auto_context("帮我把冠鲁那单转成合同", [_std()])
    assert text == ""


def test_auto_context_cites_sources_and_says_how_to_use_them() -> None:
    text, found = retrieve.auto_context("中空玻璃外道密封胶深度至少多少", [_std()])
    assert found.hits and "第 6.1.6 条" in text
    assert text.startswith(retrieve.AUTO_HEAD)


def test_references_in_the_preface_are_not_followed() -> None:
    index = retrieve.Index(retrieve.chunks_of(_std()))
    pre = next(c for c in index.chunks if c.heading == "前言")
    hit = retrieve.Hit(chunk=pre, score=1.0, coverage=1.0)
    assert retrieve._follow(index, hit, set(), 2) == []                      # noqa: SLF001
    judge = next(c for c in index.chunks if c.clause == "8.3.2")
    got = retrieve._follow(index, retrieve.Hit(chunk=judge, score=1.0, coverage=1.0), set(), 2)  # noqa: SLF001
    assert [h.chunk.clause for h in got] == ["6.3"] and got[0].via.startswith("由")


def test_rules_and_pending_pages_are_not_searched() -> None:
    rule = _page("露点温度应低于-40 ℃。", kind="rule", pid="db:2")
    pending = _page("露点温度应低于-40 ℃。", status="pending", pid="db:3")
    assert retrieve.searchable([rule, pending, _std()]) == [_std()] or \
        [p.id for p in retrieve.searchable([rule, pending, _std()])] == ["db:1"]


def test_unseen_standards_in_an_answer_are_named() -> None:
    seen = "【资料1　GB/T 11944-2025 中空玻璃 第 6.3 条】露点温度应低于-40 ℃。"
    assert retrieve.unseen_standards("依据 GB/T 11944-2025 第 6.3 条，露点应低于 -40℃。", seen) == []
    assert retrieve.unseen_standards("依据 GB/T 11944-2012 第 5.3.2 条", seen) == []   # 同一份标准，版本另说
    assert retrieve.unseen_standards("依据 GB 15763.2-2005 第 6.4 条", seen) == ["GB 15763.2"]


def test_chat_notice_when_the_answer_cites_an_unseen_standard() -> None:
    from bll.ai.chat_service import _unseen_standards_note

    msgs = [{"role": "system", "content": "（没有查到任何资料）"}, {"role": "user", "content": "钢化玻璃碎片要求"}]
    said = _unseen_standards_note("依据 GB 15763.2-2005 第 6.4 条，最少 40 片。", msgs)
    assert "GB 15763.2" in said and "凭记忆" in said
    assert _unseen_standards_note("没查到。", msgs) == ""


# ---------------------------------------------------------------- 读成一页

def test_appendix_heading_must_be_a_whole_line() -> None:
    """实测踩过：注释折行成「…见\\n附录 D。」，当成附录标题之后第 6 章往后的条款全被吞掉。"""
    lines = ["1 范围", "本文件规定了中空玻璃。", "2 技术要求", "2.2 外观质量", "注：现象说明见",
             "附录 D。", "2.3 露点", "露点温度应低于-40 ℃。", "附录 A", "(资料性)", "A.1 说明", "说明文字"]
    units, _pre = doc_import._clause_body(lines)                              # noqa: SLF001
    heads = [h for h, _r in units]
    assert "2 技术要求 > 2.3 露点" in heads
    assert "附录 A" in heads and "附录 A > A.1 说明" in heads


def test_table_rows_numbered_in_sequence_are_not_chapters() -> None:
    """实测踩过：夹层玻璃那份检验项目表一行一个序号（「8 耐热性能 5.9 6.8 √ ○」），被当成第 8～13 章。"""
    lines = ["1 范围", "范围文字", "2 检验规则", "2.1 检验分类", "3 耐热性能 5.9 6.8 √ ○",
             "4 耐湿性能 5.10 6.9 √ ○", "2.2 组批", "组批文字", "3 包装、运输和贮存", "包装文字"]
    units, _pre = doc_import._clause_body(lines)                              # noqa: SLF001
    heads = [h for h, _r in units]
    assert "2 检验规则 > 2.2 组批" in heads
    assert "3 包装、运输和贮存" in heads
    assert not any(h.startswith("3 耐热") or h.startswith("4 ") for h in heads)


def test_cover_is_read_into_code_title_and_dates() -> None:
    cover = doc_import._cover("ICS81.040.30\nCCS Q33\n中 华 人 民 共 和 国 国 家 标 准\nGB/T11944—2025\n"  # noqa: SLF001
                              "代替 GB/T11944—2012\n中 空 玻 璃\nInsulatingglassunit\n"
                              "2025-12-02发布 2026-07-01实施\n")
    assert (cover.code, cover.title, cover.replaces) == ("GB/T 11944-2025", "中空玻璃", "GB/T 11944-2012")
    assert (cover.issued, cover.effective) == ("2025-12-02", "2026-07-01")


def test_word_instructions_split_on_their_own_numbered_titles(tmp_path) -> None:
    """作业指导书把整段「程序」装在一个大格子里，小标题在格子里分行写（实测：原先压成一行，只切出一两段）。"""
    import docx

    doc = docx.Document()
    t = doc.add_table(rows=2, cols=1)
    t.cell(0, 0).text = "目的：规范钢化生产操作。"
    t.cell(1, 0).text = ("一、钢化前准备\n1、检查传动系统，皮带应无脱落。\n二、工艺参数设置\n"
                         "1、上片\n上片前检查玻璃，摆在炉体宽度的中部。\n2、进炉\n进炉前再次检验玻璃质量。")
    doc.add_paragraph("第 1 页 共 2 页")
    path = tmp_path / "钢化.docx"
    doc.save(str(path))
    got = doc_import.from_word(path, title="钢化工艺作业指导书")
    assert got.ok and got.page.kind == "reference" and got.page.doc_kind == "参考资料"
    cites = [c.cite for c in retrieve.chunks_of(got.page)]
    assert "钢化工艺作业指导书 · 1、上片" in cites and "钢化工艺作业指导书 · 2、进炉" in cites
    assert "第 1 页" not in got.page.body


def test_tables_nested_inside_a_layout_cell_are_read_in_order(tmp_path) -> None:
    """作业指导书把表套在排版用的大格子里（2026-10-14 真跑查出：`_Cell.text` 只拼格子自己的段落，
    钢化那份 68% 的内容、磨边那份的「磨轮配置明细表」整张没了、一句话都没说）。套着的表要读，而且照格子里的先后。"""
    import docx

    doc = docx.Document()
    outer = doc.add_table(rows=1, cols=1)
    cell = outer.cell(0, 0)
    cell.paragraphs[0].text = "4、基本磨轮配置"
    inner = cell.add_table(rows=2, cols=2)
    inner.cell(0, 0).text, inner.cell(0, 1).text = "磨轮", "规格"
    inner.cell(1, 0).text, inner.cell(1, 1).text = "粗磨轮", "150目"
    cell.add_paragraph("5、常见故障与处理")
    two = doc.add_table(rows=1, cols=2)
    two.cell(0, 0).text = "左格"
    two.cell(0, 1).text = "右格"
    two.cell(0, 1).add_table(rows=1, cols=2)
    two.cell(0, 1).tables[0].cell(0, 0).text = "崩边"
    two.cell(0, 1).tables[0].cell(0, 1).text = "降速"
    path = tmp_path / "磨边.docx"
    doc.save(str(path))
    blocks = [text for _style, text in doc_import._docx_blocks(path)]          # noqa: SLF001
    assert blocks[:4] == ["4、基本磨轮配置", "磨轮 | 规格", "粗磨轮 | 150目", "5、常见故障与处理"], blocks
    assert "崩边 | 降速" in blocks and blocks.index("左格 | 右格") < blocks.index("崩边 | 降速")


def test_old_word_and_unknown_files_are_refused_in_plain_words(tmp_path) -> None:
    doc = tmp_path / "a.doc"
    doc.write_bytes(b"\xd0\xcf\x11\xe0" + b"\0" * 100)
    assert "另存成 .docx" in doc_import.from_file(doc).note
    txt = tmp_path / "a.txt"
    txt.write_text("随便写点", encoding="utf-8")
    assert "只收 PDF 与 Word" in doc_import.from_file(txt).note


def test_the_chat_tool_returns_cited_passages(monkeypatch) -> None:
    from bll.ai import kb_tools
    from bll.knowledge import sources

    monkeypatch.setattr(sources, "load_pages", lambda *a, **k: ([_std()], {}))
    out = kb_tools.search_reference(None, {"query": "中空玻璃外道密封胶深度"})
    assert "第 6.1.6 条" in out and "不小于7mm" in out
    none = kb_tools.search_reference(None, {"query": "钢化玻璃最大加工尺寸"})
    assert "没查到" in none
