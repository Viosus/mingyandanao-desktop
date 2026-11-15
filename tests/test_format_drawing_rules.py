"""图纸有专门的规则区、CAD 来的原文一律走它、和料单一起转时图纸额外过一层（2026-09-23 用户拍板）。

用户原话：「现在转格式功能聚焦在图纸信息读取，给图纸一个专门的规则区，只要是 CAD 格式的都要走
图纸规则，包括如果和料单一起出合同的时候，图纸要额外过一层 prompt。」

锁住的：
- AI 规则里有「版式：图纸」那一族（2026-09-30 起在规则库，随程序发的在 `config/prompt_knowledge_rules.md`；
  原先是 `prompt_doc_format.md` 的 `## drawing` 一节）；原文来自 CAD 时它接进提示词，不来自 CAD 时不接；
- 几份并起来时 `Content.parts` 分得出哪份是图纸；
- 图纸 + 料单：第一层只看图纸、只带图纸规矩；第二层看到的是「料单 + 图纸信息」，不再有图上的散文字，
  并多三条「以料单为准」的规矩；
- 图纸信息里的编号 / 数字回原文查，查不到整片丢掉并说明；第一层没成就退回老路并说清；开关关了也说清；
- 图纸单独转不多调一次模型；`to_document`（不指定版式）同样走这两条。
模型全是假的（打桩），不联网。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from bll.formats import ai_convert, ai_form, drawing_brief, drawing_sheets  # noqa: E402
from bll.formats.content import read_content, read_contents  # noqa: E402

#: 图纸那一族规则里独有的一句（随包那条规则的标题；改规则时这句也要跟着改）
DRAWING_SENTENCE = "加工图不读尺寸"


def _dxf(tmp_path, name="编号图.dxf") -> Path:
    import ezdxf

    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    for text, y in (("BL-101", 0), ("1000×2000", 60), ("2片", 120),
                    ("技术要求：精磨四边；均质钢化", 200), ("项目名称：歇甲城", 260)):
        msp.add_text(text, dxfattribs={"height": 30}).set_placement((0, y))
    p = tmp_path / name
    doc.saveas(str(p))
    return p


def _sheet(tmp_path, name="料单.txt") -> Path:
    p = tmp_path / name
    p.write_text("玻璃编号,宽,高,数量\nBL-101,1000,2000,2\nBL-102,900,1500,1\n", encoding="utf-8")
    return p


_GOOD_BRIEF = {
    "items": [{"glass_no": "BL-101", "qty": "2", "width_mm": "1000", "height_mm": "2000",
               "product_config": None, "drawing_no": None, "note": None}],
    "requirements": ["精磨四边", "均质钢化"],
    "project_name": "歇甲城", "customer": None, "drawing_nos": [], "configs": [], "notes": [],
}


def _fake_stage1(calls, obj=None, err=""):
    def fake(prompt, *, cfg=None, progress=None, pdf=None, should_stop=None):
        calls.append(prompt)
        return (obj if obj is not None else dict(_GOOD_BRIEF)), err
    return fake


def _fake_stage2(calls):
    def fake(prompt, *, cfg=None, progress=None, pdf=None, should_stop=None):
        calls.append(prompt)
        return {}, ""
    return fake


# ---------------------------------------------------------------- 规则区

def test_the_shipped_rules_have_a_drawing_family() -> None:
    from bll.knowledge.sources import load_shipped

    pages, _problems = load_shipped()
    drawing = [p for p in pages if p.kind == "rule" and p.layout == "drawing"]
    assert drawing and any(DRAWING_SENTENCE in p.title for p in drawing)


def test_drawing_rules_join_only_when_the_source_is_a_drawing() -> None:
    from bll.knowledge.assemble import Context, assemble

    with_drawing = assemble(Context(feature="format", layout="contract", drawing=True))
    assert DRAWING_SENTENCE in with_drawing.rules_text
    plain = assemble(Context(feature="format", layout="contract"))
    assert plain.rules and DRAWING_SENTENCE not in plain.rules_text


# ---------------------------------------------------------------- 几份并起来分得出图纸

def test_merged_content_keeps_each_part(tmp_path) -> None:
    got = read_contents([str(_sheet(tmp_path)), str(_dxf(tmp_path))])
    # 逗号分隔的 .txt 按内容判成 CSV（读法 sheet）——判档看内容不看后缀，这里要的只是「分得出图纸」
    assert [p.fmt for p in got.parts] == ["sheet", "drawing"]
    drawings, others = drawing_brief.split_parts(got)
    assert [Path(p.path).name for p in drawings] == ["编号图.dxf"]
    assert [Path(p.path).name for p in others] == ["料单.txt"]
    single = read_content(_dxf(tmp_path))
    assert single.parts == [] and drawing_brief.split_parts(single)[0] == [single]


# ---------------------------------------------------------------- 图纸 + 料单：两层

def test_a_drawing_with_a_sheet_goes_through_its_own_prompt_first(tmp_path, monkeypatch) -> None:
    first, second = [], []
    monkeypatch.setattr(drawing_brief, "_ask", _fake_stage1(first))
    monkeypatch.setattr(ai_form, "_ask", _fake_stage2(second))
    content = read_contents([str(_sheet(tmp_path)), str(_dxf(tmp_path))])

    out = ai_form.fill_doc_form(content, "contract")

    assert len(first) == 1 and len(second) == 1
    p1 = first[0]
    from bll.knowledge.assemble import RULES_HEAD_HARD

    assert RULES_HEAD_HARD in p1 and DRAWING_SENTENCE in p1, "第一层只带图纸规则（随包的是程序规则，2026-10-12）"
    assert "需方和项目名称" not in p1, "第一层不带填单据那几条规则"
    assert "精磨四边" in p1 and "编号图.dxf" in p1
    assert "BL-102" not in p1, "第一层只看图纸，料单的行不许进去"
    p2 = second[0]
    assert "BL-102" in p2 and drawing_brief.BRIEF_TITLE in p2, "第二层是料单 + 图纸信息"
    assert "BL-101 | 2 | 1000 | 2000" in p2 and "- 精磨四边" in p2
    assert "图上的文字" not in p2.split("【原文开始】", 1)[1], "第二层不再看图上的散文字"
    assert "以料单 / 合同那几份为准" in p2, "第二层要多那三条「以料单为准」"
    assert "来自 **CAD 图纸**" not in p2, "第二层不按图纸那套走（那套是给只有图纸时用的）"
    # 2026-10-15：成了不再说「图纸先单独过了一层…这些都是模型认的」（不讲 AI 怎么干的活）
    assert not any("先单独过了一层" in f or "模型认的" in f for f in out.flags), out.flags


def test_brief_numbers_must_be_on_the_drawing(tmp_path, monkeypatch) -> None:
    bad = dict(_GOOD_BRIEF)
    bad["items"] = [dict(_GOOD_BRIEF["items"][0], width_mm="9999"),
                    {"glass_no": "BL-999", "qty": "1", "width_mm": "1000", "height_mm": "2000"},
                    dict(_GOOD_BRIEF["items"][0])]
    first, second = [], []
    monkeypatch.setattr(drawing_brief, "_ask", _fake_stage1(first, obj=bad))
    monkeypatch.setattr(ai_form, "_ask", _fake_stage2(second))
    content = read_contents([str(_sheet(tmp_path)), str(_dxf(tmp_path))])

    out = ai_form.fill_doc_form(content, "contract")

    assert "9999" not in second[0] and "BL-999" not in second[0]
    assert "BL-101 | 2 | 1000 | 2000" in second[0]
    assert any("2 片" in f and "找不到" in f for f in out.flags), out.flags


def test_placeholder_words_in_the_brief_are_not_passed_on_as_values(tmp_path, monkeypatch) -> None:
    """模型回 `drawing_nos: ["未提供"]`、项目名称「无」：第二层提示词里不许出现「图号：未提供」（2026-10-14 真跑）。"""
    odd = dict(_GOOD_BRIEF, drawing_nos=["未提供", "BLJG-101"], project_name="无", customer="-")
    first, second = [], []
    monkeypatch.setattr(drawing_brief, "_ask", _fake_stage1(first, obj=odd))
    monkeypatch.setattr(ai_form, "_ask", _fake_stage2(second))
    content = read_contents([str(_sheet(tmp_path)), str(_dxf(tmp_path))])
    ai_form.fill_doc_form(content, "contract")
    assert "图号：未提供" not in second[0] and "图号：BLJG-101" in second[0]


def test_when_the_drawing_pass_fails_the_old_single_pass_runs_and_says_so(tmp_path, monkeypatch) -> None:
    first, second = [], []
    monkeypatch.setattr(drawing_brief, "_ask", _fake_stage1(first, obj=None, err="连不上模型服务"))
    monkeypatch.setattr(ai_form, "_ask", _fake_stage2(second))
    content = read_contents([str(_sheet(tmp_path)), str(_dxf(tmp_path))])

    out = ai_form.fill_doc_form(content, "contract")

    assert len(first) == 1 and len(second) == 1
    assert drawing_sheets.LIST_TITLE in second[0], "退回老路：图纸原文和料单一起交"
    assert drawing_brief.BRIEF_TITLE not in second[0]
    # 2026-10-15：图纸那一层没成、活照样出了——那一步没成的话只进日志，不写进说明
    assert not any("单独过一层" in f for f in out.flags), out.flags


def test_the_switch_in_formats_yaml_turns_the_second_layer_off(tmp_path, monkeypatch) -> None:
    first, second = [], []
    monkeypatch.setattr(drawing_brief, "_formats_cfg", lambda: {"drawing": {"two_pass": False}})
    monkeypatch.setattr(drawing_brief, "_ask", _fake_stage1(first))
    monkeypatch.setattr(ai_form, "_ask", _fake_stage2(second))
    content = read_contents([str(_sheet(tmp_path)), str(_dxf(tmp_path))])

    out = ai_form.fill_doc_form(content, "contract")

    assert first == [] and len(second) == 1
    assert not any("关了" in f for f in out.flags), "2026-10-15：开关关着不再说给人听"
    assert drawing_brief.two_pass_enabled() is False
    monkeypatch.setattr(drawing_brief, "_formats_cfg", lambda: {})
    assert drawing_brief.two_pass_enabled() is True, "老配置没这一格按开"


def test_a_drawing_alone_makes_one_call_with_the_drawing_rules(tmp_path, monkeypatch) -> None:
    first, second = [], []
    monkeypatch.setattr(drawing_brief, "_ask", _fake_stage1(first))
    monkeypatch.setattr(ai_form, "_ask", _fake_stage2(second))

    ai_form.fill_doc_form(read_content(_dxf(tmp_path)), "contract")

    assert first == [], "图纸单独转不多调一次模型"
    assert len(second) == 1
    assert "来自 **CAD 图纸**" in second[0] and DRAWING_SENTENCE in second[0]


def test_to_document_uses_the_same_two_layers(tmp_path, monkeypatch) -> None:
    first, second = [], []
    monkeypatch.setattr(drawing_brief, "_ask", _fake_stage1(first))

    def fake2(prompt, *, cfg=None, progress=None, pdf=None, should_stop=None):
        second.append(prompt)
        return {"fields": [], "tables": [], "texts": []}, ""

    monkeypatch.setattr(ai_convert, "_ask_text", fake2)
    content = read_contents([str(_sheet(tmp_path)), str(_dxf(tmp_path))])

    doc = ai_convert.to_document(content)

    assert len(first) == 1 and len(second) == 1
    assert drawing_brief.BRIEF_TITLE in second[0] and "以料单 / 单据那几份为准" in second[0]
    assert not any("先单独过了一层" in f for f in doc.flags), doc.flags     # 2026-10-15 不再说
    # 图纸单独整理：一次调用，带图纸规矩
    first.clear()
    second.clear()
    ai_convert.to_document(read_content(_dxf(tmp_path)))
    assert first == [] and len(second) == 1 and DRAWING_SENTENCE in second[0]


def test_the_shipped_config_and_manual_mention_it() -> None:
    yaml_text = (ROOT / "config" / "formats.example.yaml").read_text(encoding="utf-8")
    assert "two_pass" in yaml_text


def test_the_drawing_pass_does_not_recopy_rows_the_program_already_read(tmp_path, monkeypatch) -> None:
    """程序已经从 Excel 料单读出逐片时，图纸那一层不再让模型把清单逐行抄一遍（2026-10-14 真跑：73 行抄了 95 秒，
    第二层又用不上）；读不了的料单（这里是 txt）照旧要它抄。"""
    from bll.formats import sheet_facts

    first: list = []
    monkeypatch.setattr(drawing_brief, "_ask", _fake_stage1(first))
    monkeypatch.setattr(ai_form, "_ask", _fake_stage2([]))
    content = read_contents([str(_sheet(tmp_path)), str(_dxf(tmp_path))])
    ai_form.fill_doc_form(content, "contract")
    assert drawing_brief._ITEMS_LINE in first[-1] and drawing_brief._ITEMS_SKIPPED not in first[-1]

    read = sheet_facts.SheetFacts(rows=[{"glass_no": "BL-101", "qty": 2, "width_mm": 1000, "height_mm": 2000}],
                                  row_files=["料单.xls"])
    monkeypatch.setattr(sheet_facts, "collect", lambda _content: read)
    ai_form.fill_doc_form(read_contents([str(_sheet(tmp_path)), str(_dxf(tmp_path))]), "contract")
    assert drawing_brief._ITEMS_SKIPPED in first[-1] and drawing_brief._ITEMS_LINE not in first[-1]
    assert drawing_brief._ITEMS_RULE not in first[-1]
