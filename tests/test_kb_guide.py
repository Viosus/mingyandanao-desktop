# -*- coding: utf-8 -*-
"""知识库引导（2026-11-22，`bll/knowledge/guide.py`、`bll/ai/kb_guide_tools.py`、工作模式 `kb_guide`）。

用户：「给知识库加一个引导。现在来看很多用户根本不知道要放什么文件和内容进什么库。需要有一个让明言助手对他们进行输入引导的流程。」

锁：
- 资料类目清单（`config/knowledge_guide.example.yaml`）读得出、每一类该有的格都有；数据盘那一份按 key 盖、能加能停；
- 「现在有了哪几类」是程序认的：引导里放进去的 → 这一类文件夹里的 → 照 detect 认的；行业通识与内控标准只凭标签；
  一页只算进一类；厂里说没有 / 以后再说记得住，放进东西之后记号自己清；不存知识页的那几类问各自的库；
- 放文件照这一类定：行业通识、内控标准、只存全文不写要点（一个模型都不叫）、按客户记的要点只挂这家客户、放进这一类的文件夹；
- 口述的记成待确认；「问到才查」的那几类不给命中词不记；按客户记的不说是哪家不放；不存知识页的只回去处、一个字不写；
- 三个工具照规矩登记：status 只读，put 放文件 / 记待确认直接做、confirm_now 才弹卡，mark 直接做；看不到公司知识库的人不给看；
- 工作模式、任务步骤、提示词里那两节、常用工具栏的名册都在。
模型一律打桩（conftest 把真配置钉成 mock），库是临时 SQLite。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.agent import tasks  # noqa: E402
from bll.ai import kb_guide_tools as KG  # noqa: E402
from bll.ai import tools, work_modes  # noqa: E402
from bll.ai.tool_names import tool_name_zh  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.knowledge import classify, guide, store  # noqa: E402
from bll.knowledge import doc_digest as D  # noqa: E402
from bll.knowledge.model import Page, is_industry, is_internal_standard, tag_industry, tag_internal  # noqa: E402
from bll.store import db  # noqa: E402

#: 单机模式（全权）
ALL = Identity("", "admin", "standalone")
SOURCE = ("钢化作业指导书\n"
          "1、钢化炉最大加工尺寸 3600×22000mm，最小 300×400mm。\n"
          "2、出炉后自然冷却，不得叠放。\n")
GOOD = {"summary": "钢化工序的要求。", "points": ["钢化炉最大加工尺寸 3600×22000mm，最小 300×400mm"]}


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "guide.db"))
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _no_seed_pages(monkeypatch):
    """随程序发的那几份知识文件不掺进来（只数用例自己造的页）。"""
    monkeypatch.setattr("bll.knowledge.sources.load_shipped", lambda: ([], []))


def _as(monkeypatch, ident) -> None:
    monkeypatch.setattr("bll.auth.service.current_identity", lambda: ident)


def _page(conn, title, *, kind="doc", industry=False, internal=False, status="confirmed", feature="any",
          body="正文一段。") -> Page:
    p = Page(slug="", title=title, body=body, kind=kind, status=status, feature=feature)
    if industry:
        p.kind = "reference"
        tag_industry(p)
    if internal:
        p.kind = "reference"
        tag_internal(p)
    ok, said = store.add_page(conn, p, updated_by="测试")
    assert ok, said
    return p


def _txt(tmp_path, name="钢化作业指导书.txt", text=SOURCE) -> Path:
    p = tmp_path / "in" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


class _Result:
    def __init__(self, content: str) -> None:
        self.content, self.stopped, self.truncated = content, False, False


def _chat():
    calls: list = []

    def fn(messages, **_kw):
        calls.append(messages)
        return _Result(json.dumps(GOOD, ensure_ascii=False))

    fn.calls = calls
    return fn


def _cover(conn, key, **kw):
    covers, why = guide.coverage(conn, **kw)
    assert not why, why
    return next(c for c in covers if c.category.key == key)


def _pages(conn):
    got, why = store.list_pages(conn, owner=None)
    assert not why
    return sorted(got, key=lambda p: p.db_id)


# ---------------------------------------------------------------- 清单

def test_the_shipped_catalog_reads_and_every_category_is_complete() -> None:
    cats = guide.catalog()
    keys = [c.key for c in cats]
    assert len(keys) == len(set(keys)) >= 15
    assert [c.batch for c in cats] == sorted(c.batch for c in cats), "先第一批、后第二批"
    for c in cats:
        assert c.name and c.what, c.key
        assert c.dest in guide.DEST_ZH, c.key
        if c.is_page:
            assert c.use and c.ask and c.no_file, f"{c.key}：存知识页的那几类要说清有什么用、怎么问、没有成文的怎么办"
        else:
            assert c.where, f"{c.key}：不存知识页的要说清放哪儿"
    by = {c.key: c for c in cats}
    # 明言大脑真拿它干活的那几类去处钉住：行业通识只按问题检索、内控标准给审单比、设备参数走问卷、规则与词典不是知识页
    assert by["standards"].dest == "industry" and by["internal_std"].dest == "internal"
    assert by["plant"].dest == "plant" and by["wording"].dest == "rules" and by["synonyms"].dest == "normalize"
    assert by["pricing"].dest == "pricing", "价格不放知识库"
    assert by["customers"].needs_customer and by["customers"].kind == "profile"
    assert by["cases"].kind == "case" and by["cases"].carry == guide.CARRY_RETRIEVE
    assert by["quote_notes"].feature == "quote"
    assert {c.key for c in cats if c.batch == 1} >= {"plant", "internal_std", "standards", "customers", "cases"}
    assert len(guide.avoid_list()) >= 5


def test_the_template_only_uses_keys_the_reader_knows() -> None:
    raw = yaml.safe_load((ROOT / "config" / "knowledge_guide.example.yaml").read_text(encoding="utf-8"))
    known = {"key", "name", "batch", "what", "examples", "dest", "folder", "carry", "needs_customer", "kind", "feature",
             "use", "ask", "no_file", "where", "detect"}
    for cat in raw["categories"]:
        assert set(cat) <= known, f"{cat.get('key')}：模板里有程序不读的格 {set(cat) - known}"
        assert set(cat.get("detect") or {}) <= {"title_any", "slug_any", "kind", "feature"}
    assert set(raw) == {"categories", "avoid", "disabled"}


def test_the_factory_copy_overrides_by_key_adds_and_disables() -> None:
    user = {"categories": [{"key": "sop", "name": "工艺卡"},                       # 只改名字，别的格照模板
                           {"key": "molds", "name": "模具台账", "what": "模具", "dest": "pages", "batch": 1}],
            "disabled": ["habits"], "avoid": ["草稿"]}
    cats = guide.catalog(user)
    by = {c.key: c for c in cats}
    assert by["sop"].name == "工艺卡" and by["sop"].folder == "设备与工艺/作业指导书"
    assert by["molds"].batch == 1 and "habits" not in by
    assert guide.avoid_list(user) == ["草稿"]
    assert guide.find("工艺卡", cats).key == "sop" and guide.find("SOP", cats).key == "sop"
    assert guide.catalog({"categories": [{"key": "x", "name": "坏的", "dest": "nowhere"}]})[0].key != "x"


# ---------------------------------------------------------------- 现在有了哪几类

def test_an_empty_library_has_nothing_and_says_so(conn, monkeypatch) -> None:
    _as(monkeypatch, ALL)
    covers, why = guide.coverage(conn)
    assert not why
    counted = [c for c in covers if c.category.counted]
    assert counted and all(c.state == guide.MISSING for c in counted)
    assert all(c.state == guide.ELSE for c in covers if not c.category.counted)
    assert guide.progress_text(covers) == f"{len(counted)} 类里已有 0 类，还没有 {len(counted)} 类。"
    assert _cover(conn, "sop").text() == "还没有"
    assert _cover(conn, "order_files").text() == "不放知识库，放「资源（订单文件夹）」"


def test_pages_are_recognised_by_tag_kind_and_title(conn, monkeypatch) -> None:
    _as(monkeypatch, ALL)
    _page(conn, "GB/T 11944-2025 中空玻璃", industry=True)
    _page(conn, "内控质量标准", internal=True)
    _page(conn, "钢化作业指导书", kind="reference")
    _page(conn, "钢化作业指导书（要点）")
    _page(conn, "某某幕墙的固定要求", kind="profile")
    _page(conn, "报价口径", feature="quote")
    _page(conn, "待定的工艺卡", kind="reference", status="pending")
    hidden = _page(conn, "切割操作规程", kind="reference")
    store.set_status(conn, [hidden.db_id], "hidden", updated_by="测试")
    assert _cover(conn, "standards").titles == ["GB/T 11944-2025 中空玻璃"]
    assert _cover(conn, "internal_std").titles == ["内控质量标准"]
    sop = _cover(conn, "sop")
    assert sop.state == guide.HAVE and sop.titles == ["待定的工艺卡", "钢化作业指导书"], "全文与要点是同一份；关掉的不算"
    assert sop.pending == 1 and sop.text() == "已有 2 份：「待定的工艺卡」、「钢化作业指导书」（其中 1 份待确认）"
    assert _cover(conn, "customers").titles == ["某某幕墙的固定要求"]
    assert _cover(conn, "quote_notes").titles == ["报价口径"]
    # 标题里带「工艺」的国标不算作业指导书：行业通识的页只算行业通识那一类
    _page(conn, "GB/T 9999 玻璃工艺规程", industry=True)
    assert "GB/T 9999 玻璃工艺规程" not in _cover(conn, "sop").titles


def test_pages_shipped_with_the_program_do_not_count_as_the_factory_having_it(conn, monkeypatch) -> None:
    """随程序发的样例页每家厂装上就有：算进来，新厂一打开引导就看到「已有 1 类」，而他一份都没放过（真跑照出来的）。
    数据盘上厂里自己写的知识文件照算。"""
    _as(monkeypatch, ALL)
    shipped = Page(slug="demo-case", title="料单里同一个编号出现两行怎么看", body="正文。", kind="case",
                   status="confirmed", feature="chat", source="shipped")
    monkeypatch.setattr("bll.knowledge.sources.load_shipped", lambda: ([shipped], []))
    assert _cover(conn, "cases").state == guide.MISSING
    local = Page(slug="own-case", title="弯钢半径太小的那一单是怎么处理的", body="正文。", kind="case",
                 status="confirmed", feature="chat", source="local")
    monkeypatch.setattr("bll.knowledge.sources.load_shipped", lambda: ([shipped, local], []))
    cov = _cover(conn, "cases")
    assert cov.state == guide.HAVE and cov.titles == ["弯钢半径太小的那一单是怎么处理的"]


def test_a_category_is_found_by_its_short_name_or_where_it_goes() -> None:
    """模型常拿短名字来问（真跑时问的是「设备参数」「归一词典」）：恰好对上一类才算，对上几类当没找到。"""
    cats = guide.catalog()
    assert guide.find("plant", cats).key == "plant"
    assert guide.find("设备参数", cats).key == "plant", "名字去掉括号里那一截"
    assert guide.find("归一词典", cats).key == "synonyms", "去处的叫法，只有这一类去那儿"
    assert guide.find("行业通识", cats).key == "standards"
    assert guide.find("老客户", cats).key == "customers", "名字的开头"
    assert guide.find("公司知识", cats) is None, "好几类都放公司知识：不替人挑"
    assert guide.find("设备", cats) is None, "「设备参数」「设备说明书」两类都以它开头"
    assert guide.find("没有的东西", cats) is None and guide.find("", cats) is None


def test_what_the_guide_placed_and_the_category_folder_come_first(conn, monkeypatch) -> None:
    _as(monkeypatch, ALL)
    odd = _page(conn, "老李的笔记", kind="reference")               # 标题认不出是哪一类
    assert _cover(conn, "materials").state == guide.MISSING
    guide.note_placed(conn, "materials", [odd.db_id])
    assert _cover(conn, "materials").titles == ["老李的笔记"]
    # 放在「外协」文件夹里的页算外协那一类，哪怕标题里写着「流程」（一页只算进一类）
    fid, _said = classify.ensure_path(conn, "pages", "外协", create=True)
    doc = _page(conn, "委托加工流程", kind="reference")
    ok, said = classify.set_folder(conn, [doc], fid)
    assert ok, said
    assert _cover(conn, "outsourcing").titles == ["委托加工流程"]
    assert "委托加工流程" not in _cover(conn, "process_flow").titles


def test_the_factory_answer_is_remembered_and_cleared_once_something_is_placed(conn, monkeypatch) -> None:
    _as(monkeypatch, ALL)
    cat = guide.find("certs")
    ok, said = guide.mark(conn, cat, "none", note="证书在总部", by="张三（zs）")
    assert ok and said == "已记下：「认证证书与检测报告」厂里没有成文的资料。"
    cover = _cover(conn, "certs")
    assert cover.state == guide.NONE and cover.text().startswith("厂里说没有（张三（zs），")
    assert cover.text().endswith("：证书在总部")
    assert guide.mark(conn, guide.find("sop"), "以后再说")[1] == "已记下：「各工序的作业指导书与工艺文件」先放着。"
    covers, _why = guide.coverage(conn)
    assert "厂里说没有 1 类" in guide.progress_text(covers) and "以后再说 1 类" in guide.progress_text(covers)
    assert guide.mark(conn, cat, "whatever")[0] is False
    # 放进了东西：记号清掉，这一类算已有
    page = _page(conn, "3C 证书", kind="reference")
    guide.note_placed(conn, "certs", [page.db_id])
    assert _cover(conn, "certs").state == guide.HAVE and "certs" not in guide.read_state(conn)["marks"]
    assert guide.mark(conn, guide.find("sop"), "clear")[1] == "已清掉「各工序的作业指导书与工艺文件」的记号。"
    assert guide.mark(conn, guide.find("sop"), "clear")[1] == "「各工序的作业指导书与工艺文件」本来就没有记号。"
    assert conn.execute("SELECT COUNT(*) AS n FROM form_drafts WHERE form_key = ?", (guide.FORM_KEY,)).fetchone()["n"] == 1


def test_things_that_are_not_pages_are_counted_from_their_own_stores(conn, monkeypatch) -> None:
    _as(monkeypatch, ALL)
    assert _cover(conn, "synonyms").state == guide.MISSING
    from bll.store import normalize_dict

    ok, said = normalize_dict.add(conn, "glass", "超白", "C")
    assert ok, said
    cover = _cover(conn, "synonyms")
    assert cover.state == guide.HAVE and cover.count == 1 and cover.text() == "已有 1 条"
    monkeypatch.setitem(guide._PROBES, "pricing", lambda _c: (_ for _ in ()).throw(OSError("断了")))
    broken = _cover(conn, "pricing")
    assert broken.state == guide.UNKNOWN and broken.text().startswith("读不出来")
    assert _cover(conn, "synonyms").state == guide.HAVE, "一类数不出来不拦别的类"


def test_a_section_the_role_cannot_use_is_not_listed(conn, monkeypatch) -> None:
    _as(monkeypatch, ALL)
    _page(conn, "GB/T 11944-2025 中空玻璃", industry=True)
    cover = _cover(conn, "standards", hidden_sections={"industry": "这个岗位用不了「行业通识」"})
    assert cover.state == guide.HIDDEN and cover.titles == [] and cover.text() == "这个岗位用不了「行业通识」"


# ---------------------------------------------------------------- 放文件

def test_a_retrieve_only_category_stores_the_full_text_without_asking_the_model(conn, monkeypatch, tmp_path) -> None:
    _as(monkeypatch, ALL)
    chat = _chat()
    src = _txt(tmp_path)
    outs = guide.put_files(conn, guide.find("sop"), [D.Item(name=src.name, path=str(src))], updated_by="测试",
                           chat_fn=chat)
    assert outs[0].ok and outs[0].saved == 1, outs[0].said
    assert chat.calls == [], "只存全文的那一类不写要点：一个模型都不叫"
    (page,) = _pages(conn)
    assert page.kind == "reference" and page.title == "钢化作业指导书" and page.status == "confirmed"
    shelf = classify.load(conn)
    assert shelf.path_text(shelf.folder_of(page)) == "设备与工艺 / 作业指导书", "放进这一类的文件夹（没有就建）"
    assert guide.read_state(conn)["placed"]["sop"] == [page.db_id]
    assert _cover(conn, "sop").titles == ["钢化作业指导书"]
    # 同一份再放一次：只报已有、一页不多
    again = guide.put_files(conn, guide.find("sop"), [D.Item(name=src.name, path=str(src))], chat_fn=chat)
    assert "已有「钢化作业指导书」" in again[0].said and len(_pages(conn)) == 1


def test_internal_standards_are_tagged_whatever_the_file_is_called(conn, monkeypatch, tmp_path) -> None:
    _as(monkeypatch, ALL)
    src = _txt(tmp_path, "成品检验规程.txt", "成品检验规程\n1、钢化玻璃弯曲度不大于 0.2%。\n")
    chat = _chat()
    outs = guide.put_files(conn, guide.find("internal_std"), [D.Item(name=src.name, path=str(src))], chat_fn=chat)
    assert outs[0].ok, outs[0].said
    (page,) = _pages(conn)
    assert is_internal_standard(page) and not chat.calls, "标成内控标准、不写要点"
    assert _cover(conn, "internal_std").titles == ["成品检验规程"]


def test_standards_go_to_industry_knowledge(conn, monkeypatch, tmp_path) -> None:
    _as(monkeypatch, ALL)
    src = _txt(tmp_path, "中空玻璃标准.txt", "中空玻璃\n5.1 露点应低于 -40 ℃。\n")
    outs = guide.put_files(conn, guide.find("standards"), [D.Item(name=src.name, path=str(src))], chat_fn=_chat())
    assert outs[0].ok, outs[0].said
    (page,) = _pages(conn)
    assert is_industry(page)
    assert _cover(conn, "standards").titles == ["中空玻璃标准"]


def test_a_customer_file_binds_both_pages_to_that_customer(conn, monkeypatch, tmp_path) -> None:
    _as(monkeypatch, ALL)
    src = _txt(tmp_path, "技术协议.txt")
    chat = _chat()
    outs = guide.put_files(conn, guide.find("customers"), [D.Item(name=src.name, path=str(src))], chat_fn=chat,
                           customer="某某幕墙")
    assert outs[0].saved == 2, outs[0].said
    assert len(chat.calls) == 1, "按客户记的那一类写要点"
    pages = _pages(conn)
    assert {p.customer for p in pages} == {"某某幕墙"}
    from bll.knowledge.assemble import customer_hit

    summary = next(p for p in pages if p.kind == "doc")
    assert customer_hit(summary, probe="这是某某幕墙的单子") and not customer_hit(summary, probe="别家的单子")
    assert guide.put_refusal(guide.find("customers")) == "「老客户的固定要求」是按客户记的，没说是哪一家客户，没有放。"


def test_the_old_import_path_is_unchanged_without_the_new_options(conn, monkeypatch, tmp_path) -> None:
    """`doc_digest.import_item` 新加的三格不给 = 原来的行为：两页、标题不像内控的不标、谁家的都不记。"""
    _as(monkeypatch, ALL)
    src = _txt(tmp_path)
    out = D.import_item(conn, D.Item(name=src.name, path=str(src)), chat_fn=_chat())
    assert out.saved == 2, out.said
    pages = _pages(conn)
    assert {p.kind for p in pages} == {"doc", "reference"} and {p.customer for p in pages} == {""}
    assert not any(is_internal_standard(p) for p in pages)


# ---------------------------------------------------------------- 口述的

def test_dictated_knowledge_is_pending_until_confirmed(conn, monkeypatch) -> None:
    _as(monkeypatch, ALL)
    cat = guide.find("cases")
    ok, said = guide.put_text(conn, cat, "大板钢化后尺寸", "超过 4 米的板钢化后会缩，下料要加 2 毫米。")
    assert not ok and said == "「常问的问题与容易出错的地方」的页只在提到相关的词时才带上，没给命中词，没有记。"
    assert _pages(conn) == [], "问到才查的那一类：不给命中词不记"
    ok, said = guide.put_text(conn, cat, "大板钢化后尺寸", "超过 4 米的板钢化后会缩，下料要加 2 毫米。",
                              terms=["钢化", "大板"], updated_by="对话（测试）")
    assert ok, said
    (page,) = _pages(conn)
    assert page.status == "pending" and page.kind == "case" and page.feature == "chat"
    assert page.match_terms == ("钢化", "大板") and page.source_ref == guide.TEXT_REF
    assert _cover(conn, "cases").pending == 1
    ok, said = guide.put_text(conn, guide.find("business"), "交期口径", "钢化单片 3 天，中空 7 天。", confirm=True)
    assert ok, said
    assert [p.status for p in _pages(conn) if p.title == "交期口径"] == ["confirmed"], "每次都带的那一类不用命中词"
    ok, said = guide.put_text(conn, guide.find("customers"), "某某幕墙的固定要求", "铁架裸片，送到工地。",
                              customer="某某幕墙")
    assert ok, said
    profile = next(p for p in _pages(conn) if p.kind == "profile")
    assert profile.customer == "某某幕墙" and profile.match_terms == ("某某幕墙",)
    assert guide.put_text(conn, guide.find("standards"), "标准", "口述的条文", terms=["x"])[1] == \
        "「国家标准与行业标准」只收标准的原文，口述的没有记。"


def test_without_the_review_right_confirm_now_still_lands_as_pending(conn, monkeypatch) -> None:
    monkeypatch.setattr("bll.auth.service.current_identity", lambda: Identity("zs", "basic", "cloud", "jxqc"))
    ok, said = guide.put_text(conn, guide.find("business"), "包装口径", "一律铁架。", confirm=True)
    assert ok and said.startswith("已记下") and said.endswith("待确认：没有「审核确认」权限）。"), said
    assert _pages(conn)[0].status == "pending"


# ---------------------------------------------------------------- 三个工具

def test_the_three_tools_are_registered_the_way_the_rules_say() -> None:
    T = tools.TOOLS
    names = ("kb_guide_status", "kb_guide_put", "kb_guide_mark")
    assert tools.TOOL_GROUPS["kb_guide"][2] == names
    for n in names:
        assert n in T and tools.group_of(n) == "kb_guide"
        assert tools.TOOL_VIEW[n] == "kb.hidden", "看不到公司知识库的人不给看"
        assert tool_name_zh(n) != n, "每个 AI 工具都要有中文名"
    assert T["kb_guide_status"].readonly is True
    assert T["kb_guide_put"].readonly is False and T["kb_guide_put"].needs_ctx is True
    assert T["kb_guide_mark"].readonly is False
    # 只新增的直接做；口述的要当场生效才弹卡（「让知识生效的照旧弹卡」）
    assert tools.asks_card(T["kb_guide_mark"], lambda: None, {}) is False
    assert tools.asks_card(T["kb_guide_put"], lambda: None, {"category": "sop"}) is False
    assert tools.asks_card(T["kb_guide_put"], lambda: None, {"category": "business", "title": "a", "body": "b"}) is False
    assert tools.asks_card(T["kb_guide_put"], lambda: None,
                           {"category": "business", "title": "a", "body": "b", "confirm_now": True}) is True
    assert tools.asks_card(T["kb_guide_put"], lambda: None, {"category": "sop", "confirm_now": True}) is False
    from bll.auth.features import GROUP_FEATURES

    assert GROUP_FEATURES["kb_guide"] == "kb"
    # 确认卡与工具条上那一句（2026-12-06 起是 `brief_*`）
    assert T["kb_guide_put"].brief is KG.brief_kb_guide_put and T["kb_guide_mark"].brief is KG.brief_kb_guide_mark
    told = KG.brief_kb_guide_put(None, {"category": "business", "title": "交期口径", "body": "x", "confirm_now": True})
    assert told.said == "在知识库「交期、包装运输、付款的本厂口径」这一类里新记一页「交期口径」，当场生效。"
    assert KG.brief_kb_guide_put(None, {"category": "business", "title": "交期口径", "body": "x"}).said.endswith("存成待确认。")
    assert KG.brief_kb_guide_mark(None, {"category": "sop", "status": "none"}).said == \
        "把知识库引导里「各工序的作业指导书与工艺文件」这一类记成「厂里没有」。"


def test_status_tells_what_is_there_what_is_missing_and_what_goes_elsewhere(conn, monkeypatch) -> None:
    _as(monkeypatch, ALL)
    _page(conn, "GB/T 11944-2025 中空玻璃", industry=True)
    guide.mark(conn, guide.find("certs"), "later")
    got = json.loads(KG.kb_guide_status(conn, {}))
    assert got["已有的"] == {"国家标准与行业标准": "已有 1 份：「GB/T 11944-2025 中空玻璃」"}
    assert list(got["厂里答过的"]) == ["认证证书与检测报告"]
    # 「还没有的」只细列接下来该问的几类（照清单的先后），后面的只列名字——每一轮都要再看一遍现状，全细列太费
    missing = {r["key"]: r for r in got["还没有的"]}
    assert list(missing) == ["internal_std", "plant", "customers", "cases"] and len(missing) == KG.DETAIL_ROWS
    later = {r["key"]: r for r in got["后面还没有的"]}
    assert "sop" in later and set(later["sop"]) == {"key", "名字", "第几批", "放哪儿"}
    assert "价目表" in later["pricing"]["怎么放"], "不存知识页的那几类，简列里也带着去处（不带，模型就凭名字猜）"
    assert "standards" not in {**missing, **later} and "certs" not in {**missing, **later}
    row = missing["customers"]
    assert row["放哪儿"] == "公司知识" and row["怎么带"] == "另写一页要点，每次都带上" and "按客户记" in row
    assert row["是什么"] and row["有什么用"] and row["怎么问"] and row["没有成文的"]
    assert missing["plant"]["放哪儿"] == "设备参数" and "填设备参数" in missing["plant"]["怎么放"]
    assert "confirm_now=true" in got["口述的"], "单机全权：口述的内容能当场生效"
    sop = json.loads(KG.kb_guide_status(conn, {"category": "sop"}))["类目"]
    assert sop["是什么"] and sop["有什么用"] and sop["怎么问"], "后面的哪一类要细看，带 category 再调一次"
    elsewhere = {r["key"] for r in got["不放知识库的"]}
    assert {"order_files", "customer_list", "company_profile", "habits"} <= elsewhere
    assert got["别往知识库里放"] and got["进度"].endswith("。")
    only_first = json.loads(KG.kb_guide_status(conn, {"batch": "1"}))
    assert {r["第几批"] for r in only_first["还没有的"]} == {1}
    every = json.loads(KG.kb_guide_status(conn, {"only_missing": False}))
    rows = {r["key"]: r for r in every["类目"]}
    assert "standards" in rows and set(rows["sop"]) == {"key", "名字", "第几批", "现在", "放哪儿"}, "每一类都列，只列名字与现在的样子"
    assert "归一词典" in rows["synonyms"]["怎么放"] and "怎么放" not in rows["sop"]
    monkeypatch.setattr("bll.auth.caps.has", lambda cap, ident=None: False)
    plain = json.loads(KG.kb_guide_status(conn, {}))["口述的"]
    assert "confirm_now" not in plain and "等审核的人确认后生效" in plain
    one = json.loads(KG.kb_guide_status(conn, {"category": "国家标准与行业标准"}))
    assert one["类目"]["已有的"] == ["GB/T 11944-2025 中空玻璃"]
    assert KG.kb_guide_status(conn, {"category": "没有的"}).startswith("清单里没有「没有的」这一类。")


def test_put_refuses_what_does_not_belong_and_writes_nothing(conn, monkeypatch) -> None:
    _as(monkeypatch, ALL)
    put = tools.TOOLS["kb_guide_put"].handler
    assert put(conn, {"category": "pricing"}) == "「价目表与约定价」不存成知识页，归「价目表」，没有放。"
    assert put(conn, {"category": "wording"}).endswith("不存成知识页，归「AI 规矩」，没有放。")
    assert put(conn, {}) == "参数缺失：category（kb_guide_status 交回的 key）"
    assert put(conn, {"category": "nope"}).startswith("清单里没有「nope」这一类。")
    assert put(conn, {"category": "customers", "file_ids": [1]}) == "「老客户的固定要求」是按客户记的，没说是哪一家客户，没有放。"
    assert put(conn, {"category": "sop"}, SimpleNamespace(context_files=[], should_stop=None)) == \
        "没有要放的文件：对话里最近没有放进文件，也没有给 file_ids。"
    assert put(conn, {"category": "sop", "file_ids": [99999]}) == "库里没有编号为 99999 的文件。"
    assert put(conn, {"category": "sop", "title": "只有标题"}) == "口述的内容缺标题或正文，没有记。"
    assert _pages(conn) == [] and guide.read_state(conn) == {"marks": {}, "placed": {}}


def test_put_takes_the_files_just_put_into_the_conversation(conn, monkeypatch, tmp_path) -> None:
    _as(monkeypatch, ALL)
    src = _txt(tmp_path)
    cur = conn.execute("INSERT INTO files(order_id, sha256, src_path, kind, doc_kind, parse_status)"
                       " VALUES(NULL, 'x', 'D:/厂里/钢化作业指导书.txt', 'doc', 'other', 'registered')")
    conn.commit()
    fid = int(cur.lastrowid)
    monkeypatch.setattr("bll.store.blobs.materialize", lambda _c, row, **_k: (str(src), ""))
    ctx = SimpleNamespace(context_files=[{"file_id": fid, "name": src.name, "batch": True}], should_stop=None)
    said = tools.TOOLS["kb_guide_put"].handler(conn, {"category": "sop"}, ctx)
    assert said.startswith("「钢化作业指导书.txt」：记下了参考资料「钢化作业指导书」（编号 "), said
    assert _cover(conn, "sop").titles == ["钢化作业指导书"]
    # 口述的：记成待确认；当场生效的那一种也走同一个 handler
    said = tools.TOOLS["kb_guide_put"].handler(
        conn, {"category": "cases", "title": "镀膜面朝向", "body": "单银镀膜面朝中空层。", "terms": ["镀膜面"]}, ctx)
    assert "镀膜面朝向" in said
    assert next(p for p in _pages(conn) if p.title == "镀膜面朝向").status == "pending"


def test_mark_through_the_tool(conn, monkeypatch) -> None:
    _as(monkeypatch, ALL)
    mark = tools.TOOLS["kb_guide_mark"].handler
    assert mark(conn, {"category": "outsourcing", "status": "none"}) == "已记下：「外协厂与外协的活」厂里没有成文的资料。"
    assert _cover(conn, "outsourcing").state == guide.NONE
    assert mark(conn, {"category": "outsourcing", "status": "bad"}).startswith("status 只认")


def test_someone_who_cannot_see_the_library_gets_nothing(conn, monkeypatch) -> None:
    from bll.auth import limits

    _as(monkeypatch, Identity("zs", "pro", "cloud", "jxqc", limits=(limits.KB_HIDDEN,)))
    hidden = limits.VIEW_HIDDEN_SAID[limits.KB_HIDDEN]
    assert KG.kb_guide_status(conn, {}) == f"{hidden}，没有查。"
    assert KG.kb_guide_put(conn, {"category": "sop", "file_ids": [1]}) == f"{hidden}，没有放。"
    assert KG.kb_guide_mark(conn, {"category": "sop", "status": "none"}) == f"{hidden}，没有记。"
    assert not tools.view_allowed("kb_guide_status")
    assert work_modes.kb_guide_allowed() is False and work_modes.kb_guide_refusal() == hidden + "。"
    from bll.widgets.chat_text import chat_tools

    assert "kb_guide" not in [k for k, _n, _i in chat_tools()]


# ---------------------------------------------------------------- 工作模式、任务、提示词、名册

def test_the_work_mode_the_task_plan_and_the_prompt_sections_exist(monkeypatch) -> None:
    _as(monkeypatch, ALL)
    modes = {m.key: m for m in work_modes.builtins()}
    mode = modes["kb_guide"]
    assert mode.name == "知识库引导" and mode.groups == ("kb_guide",) and mode.strong
    assert work_modes.normalize_key("kb_guide") == "kb_guide"
    assert work_modes.kb_guide_allowed() and work_modes.kb_guide_refusal() == ""
    assert tasks.tasked("kb_guide")
    steps = tasks.plan_for("kb_guide")
    assert [s.key for s in steps] == ["status", "first", "second", "wrap"]
    assert steps[0].tools == ("kb_guide_status",) and set(steps[1].tools) == {"kb_guide_put", "kb_guide_mark"}
    from bll.ai.chat_service import split_prompt

    text = (ROOT / "config" / "prompt_chat.md").read_text(encoding="utf-8")
    _head, guides, mode_texts = split_prompt(text)
    assert {"kb_guide_status", "kb_guide_put", "kb_guide_mark"} <= {w for w in ("kb_guide_status", "kb_guide_put",
                                                                               "kb_guide_mark") if w in guides["kb_guide"]}
    assert "先念给他听" in guides["kb_guide"], "口述的先念给人听再记"
    block = work_modes.prompt_block(mode, mode_texts)
    assert block.startswith("【本对话的工作模式：知识库引导】") and mode_texts["kb_guide"] in block
    assert work_modes.KB_GUIDE_FALLBACK in work_modes.prompt_block(mode, {})
    assert "知识库引导" in _head, "常驻那一段要告诉模型有这一组"
    from bll.widgets.chat_text import CHAT_TOOLS, chat_tools

    assert ("kb_guide", "知识库引导", "book") in CHAT_TOOLS and "kb_guide" in [k for k, _n, _i in chat_tools()]
    assert work_modes.KB_GUIDE_OPENING and "月" in work_modes.kb_guide_session_title()
