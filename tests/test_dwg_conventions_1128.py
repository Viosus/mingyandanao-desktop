# -*- coding: utf-8 -*-
"""读图回归网第四步（2026-11-28）：程序认不出的图纸，让模型读「这张图的约定」、程序核过照着读、按公司记进「AI 规矩」。

全程零模型（`convention_learn.ask` 换成照写好的 JSON 回话）、不联网，合成三种程序原先认不出的画法：
- 块属性的 tag 叫 `PANEL` / `W` / `H` / `CNT`（不在编号词表里）；
- 编号写成「幕1」（汉字 + 数字，落在玻璃轮廓里）；
- 一条字写着一片：「P-1 W=1200 H=800」。
另钉：模型答的核不过的不收（tag 不在那一组、编号是纯数字、宽高不在范围、例子不是图上的字、样子太宽）、
记下的约定零模型照读、人关掉过的不用不再交、「AI 规矩」里单列「读图纸」一类、参数存进规则再读回来逐字一样。
"""
from __future__ import annotations

import ezdxf
import pytest

from bll.dwg import census as census_mod
from bll.dwg import conventions, glass_no

#: 真的那一份（缺省换成「什么都没记下」的那个 fixture 之前拿到）
_REAL_REMEMBERED = conventions.remembered


# ---------------------------------------------------------------- 合成图纸

def _rect(msp, x, y, w, h):
    msp.add_lwpolyline([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], close=True)


def _panel_doc():
    """块属性的 tag 叫 PANEL / W / H / CNT：编号词表里一个都没有。"""
    doc = ezdxf.new(setup=True)
    blk = doc.blocks.new("GP")
    blk.add_lwpolyline([(0, 0), (1200, 0), (1200, 800), (0, 800)], close=True)
    for i, tag in enumerate(("PANEL", "W", "H", "CNT", "SPEC")):
        blk.add_attdef(tag, (10, 10 + 30 * i))
    msp = doc.modelspace()
    rows = [("GP-A01", "1200", "800", "2", "6+12A+6"), ("GP-A02", "1200", "800", "1", "6+12A+6"),
            ("GP-A03", "1200", "800", "3", "8+12A+8")]
    for i, (no, w, h, n, spec) in enumerate(rows):
        ref = msp.add_blockref("GP", (i * 2000, 0))
        ref.add_auto_attribs({"PANEL": no, "W": w, "H": h, "CNT": n, "SPEC": spec})
    return doc


def _mu_doc():
    """编号写成「幕1」「幕12」，落在玻璃的轮廓里。"""
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    for i, (no, w, h) in enumerate([("幕1", 1500, 2400), ("幕2", 1500, 2400), ("幕12", 900, 2400)]):
        x = i * 3000
        _rect(msp, x, 0, w, h)
        msp.add_text(no, dxfattribs={"height": 120}).set_placement((x + 300, 1000))
    return doc


def _line_doc():
    """一条字写着一片：「P-1 W=1200 H=800」。"""
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    for i, t in enumerate(["P-1 W=1200 H=800", "P-2 W=1500 H=900", "P-1 W=1200 H=800", "说明：玻璃均为钢化"]):
        msp.add_text(t, dxfattribs={"height": 100}).set_placement((0, -300 * i))
    return doc


def _read(doc, tmp_path, name="图.dxf", *, keep_doc=True):
    from bll.dwg.service import open_drawing_full

    path = tmp_path / name
    doc.saveas(path)
    return path, open_drawing_full(path, keep_doc=keep_doc)


@pytest.fixture(autouse=True)
def _nothing_remembered(monkeypatch):
    """缺省「AI 规矩」里一条读法都没有（要的用例自己换）。"""
    monkeypatch.setattr(conventions, "remembered", lambda **_k: [])


# ---------------------------------------------------------------- 普查

def test_the_census_groups_blocks_by_tag_set_and_texts_by_shape(tmp_path):
    _p, read = _read(_panel_doc(), tmp_path)
    assert conventions.blank(read)                         # 程序自己一片都没认出来
    c = census_mod.build(read, read.ezdoc, name="图.dxf")
    assert len(c.blocks) == 1 and c.blocks[0].count == 3
    assert c.blocks[0].tags == ("CNT", "H", "PANEL", "SPEC", "W")
    assert c.blocks[0].rect == (1200, 800)
    assert c.worth_asking()
    text = c.render()
    assert "块1：3 个" in text and "PANEL：3 种，如 GP-A01" in text and "最大矩形 1200×800" in text

    _p, read2 = _read(_line_doc(), tmp_path, "二.dxf")
    c2 = census_mod.build(read2, read2.ezdoc)
    shapes = {k.shape: k.count for k in c2.shapes}
    assert shapes.get("A-# A=# A=#") == 3
    assert "P-1 W=1200 H=800" in c2.texts


def test_the_census_is_bounded_and_skips_title_blocks(tmp_path):
    doc = ezdxf.new(setup=True)
    blk = doc.blocks.new("A3图框")
    blk.add_attdef("图号", (0, 0))
    blk.add_attdef("比例", (0, 10))
    msp = doc.modelspace()
    ref = msp.add_blockref("A3图框", (0, 0))
    ref.add_auto_attribs({"图号": "JG-01", "比例": "1:5"})
    for i in range(400):
        msp.add_text(f"第{i}条说明，这一句很长很长很长很长很长很长很长很长很长", dxfattribs={"height": 50}).set_placement((0, i * 80))
    _p, read = _read(doc, tmp_path)
    c = census_mod.build(read, read.ezdoc, params={"census_max_chars": 1500})
    assert not c.blocks                                   # 图框不摆
    assert len(c.render()) <= 1500 + 20
    assert not c.worth_asking()


# ---------------------------------------------------------------- 照例子推编号的样子、照空位编一条字的样子

def test_number_patterns_follow_the_examples():
    pats = conventions.number_patterns(["幕1", "幕12"])
    assert pats == [r"幕\d{1,3}"]
    rx = [__import__("re").compile(p) for p in pats]
    assert all(r.fullmatch("幕7") for r in rx) and not any(r.fullmatch("墙7") for r in rx)
    assert conventions.number_patterns(["12", "305"]) == []          # 纯数字分不出是编号还是尺寸
    assert conventions.number_patterns(["幕A"]) == []                # 不带数字的不算编号
    two = conventions.number_patterns(["GL01b-02-101", "GL01d-02-04"])
    assert len(two) == 1 and __import__("re").fullmatch(two[0], "GL01c-02-77")
    assert not __import__("re").fullmatch(two[0], "GL01c-02-7")          # 末段至少两位（例子里最短就是两位）


def test_line_templates_compile_and_refuse_ambiguous_ones():
    rx, why = conventions.line_regex("〈编号〉 W=〈宽〉 H=〈高〉")
    assert rx is not None and not why
    m = rx.fullmatch("P-12 W=1200.5 H=800")
    assert m and m.group("glass_no") == "P-12" and m.group("width") == "1200.5"
    assert conventions.line_regex("〈编号〉〈宽〉x〈高〉")[0] is None       # 两个空位挨着
    assert conventions.line_regex("〈宽〉x〈高〉")[0] is None             # 没有编号
    assert conventions.line_regex("〈编号〉-〈编号〉 〈数量〉块")[0] is None  # 一个空位写两次


# ---------------------------------------------------------------- 模型答的要核

def _census(doc, tmp_path, name="图.dxf"):
    _p, read = _read(doc, tmp_path, name)
    return read, census_mod.build(read, read.ezdoc, name=name)


def test_a_block_answer_is_checked_against_the_drawing(tmp_path):
    _read_, c = _census(_panel_doc(), tmp_path)
    good = conventions.check({"blocks": [{"block": 1, "glass_no": "PANEL", "width": "W", "height": "H",
                                          "qty": "CNT", "config": "SPEC"}]}, c)
    assert [p.kind for p in good.parts] == ["block"]
    assert good.parts[0].params["roles"] == {"glass_no": "PANEL", "width": "W", "height": "H", "qty": "CNT",
                                             "config": "SPEC"}
    # tag 不在那一组里、编号对到数量那一格（纯数字）、宽对到了配置那一格（不是数）、没有那一组
    for bad in ({"block": 1, "glass_no": "编号"}, {"block": 1, "glass_no": "CNT"},
                {"block": 1, "glass_no": "PANEL", "width": "SPEC"}, {"block": 2, "glass_no": "PANEL"}):
        got = conventions.check({"blocks": [bad]}, c)
        assert not got.parts and got.dropped, bad


def test_number_and_line_answers_are_checked_against_the_drawing(tmp_path):
    _read_, c = _census(_mu_doc(), tmp_path)
    assert [p.params["examples"] for p in conventions.check({"numbers": ["幕1", "幕12"]}, c).parts] == [["幕1", "幕12"]]
    assert not conventions.check({"numbers": ["幕99"]}, c).parts                 # 不是图上的字
    assert not conventions.check({"numbers": ["1500"]}, c).parts                 # 纯数字
    assert not conventions.check({"numbers": ["JG-BL-001"]}, c).parts            # 不是图上的字，也是加工图号

    _read2, c2 = _census(_line_doc(), tmp_path, "二.dxf")
    ok = conventions.check({"lines": [{"template": "〈编号〉 W=〈宽〉 H=〈高〉", "example": "P-1 W=1200 H=800"}]}, c2)
    assert [p.kind for p in ok.parts] == ["line"] and ok.parts[0].hits == 2     # 两种不同的字（一种写了两遍）
    assert not conventions.check({"lines": [{"template": "〈编号〉 W=〈宽〉 H=〈高〉", "example": "P-9 W=1 H=2"}]}, c2).parts
    # 样子和例子对不上
    assert not conventions.check({"lines": [{"template": "〈编号〉：〈宽〉×〈高〉", "example": "P-1 W=1200 H=800"}]}, c2).parts


def test_a_number_shape_covering_most_of_the_drawing_is_too_wide(tmp_path):
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    for i in range(20):
        msp.add_text(f"层{i}", dxfattribs={"height": 100}).set_placement((0, i * 200))
    _read_, c = _census(doc, tmp_path)
    got = conventions.check({"numbers": ["层1", "层12"]}, c)
    assert not got.parts and any("太宽" in d for d in got.dropped)


def test_numbers_the_program_already_knows_are_not_a_convention(tmp_path):
    doc = ezdxf.new(setup=True)
    doc.modelspace().add_text("BL-101", dxfattribs={"height": 100})
    _read_, c = _census(doc, tmp_path)
    assert not conventions.check({"numbers": ["BL-101"]}, c).parts


# ---------------------------------------------------------------- 照约定读

def _apply(read, parts):
    from bll.dwg.service import apply_conventions

    return apply_conventions(read, read.ezdoc, "图.dxf", parts)


def test_block_attributes_are_read_by_the_answered_tags(tmp_path):
    _p, read = _read(_panel_doc(), tmp_path)
    part = conventions.Part(params={"kind": "block", "tags": ["CNT", "H", "PANEL", "SPEC", "W"],
                                    "roles": {"glass_no": "PANEL", "width": "W", "height": "H", "qty": "CNT",
                                              "config": "SPEC"}})
    used = _apply(read, [part])
    assert used and read.conventions == used
    got = {p.glass_no: (p.width, p.height, p.qty, p.config, p.method) for p in read.pieces.pieces}
    assert got == {"GP-A01": (1200, 800, 2, "6+12A+6", "convention"),
                   "GP-A02": (1200, 800, 1, "6+12A+6", "convention"),
                   "GP-A03": (1200, 800, 3, "8+12A+8", "convention")}


def test_width_and_height_written_the_wrong_way_round_follow_the_drawn_rectangle(tmp_path):
    _p, read = _read(_panel_doc(), tmp_path)
    part = conventions.Part(params={"kind": "block", "tags": ["CNT", "H", "PANEL", "SPEC", "W"],
                                    "roles": {"glass_no": "PANEL", "width": "H", "height": "W"}})
    _apply(read, [part])
    assert {(p.width, p.height) for p in read.pieces.pieces} == {(1200, 800)}
    assert any("方向相反" in u for u in read.pieces.unreadable)


def test_a_number_shape_rereads_the_outlines(tmp_path):
    _p, read = _read(_mu_doc(), tmp_path)
    assert conventions.blank(read)
    used = _apply(read, [conventions.Part(params={"kind": "number", "examples": ["幕1", "幕12"]})])
    assert used
    got = {p.glass_no: (p.width, p.height, p.qty) for p in read.pieces.pieces}
    assert got == {"幕1": (1500, 2400, 1), "幕2": (1500, 2400, 1), "幕12": (900, 2400, 1)}
    # 那一段过去之后照旧不认（线程各管各的、不留在全局）
    assert not glass_no.Rules().in_outline("幕1")


def test_one_line_per_pane_is_read_by_the_template(tmp_path):
    _p, read = _read(_line_doc(), tmp_path)
    part = conventions.Part(params={"kind": "line", "template": "〈编号〉 W=〈宽〉 H=〈高〉",
                                    "example": "P-1 W=1200 H=800"})
    assert _apply(read, [part])
    got = {p.glass_no: (p.width, p.height, p.qty) for p in read.pieces.pieces}
    assert got == {"P-1": (1200, 800, 2), "P-2": (1500, 900, 1)}


def test_a_drawing_the_program_reads_is_not_touched(tmp_path):
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    _rect(msp, 0, 0, 1000, 2000)
    msp.add_text("BL-101", dxfattribs={"height": 100}).set_placement((300, 900))
    _p, read = _read(doc, tmp_path)
    assert not conventions.blank(read)


# ---------------------------------------------------------------- 记下的约定零模型照读

def _rule_page(params, status="confirmed"):
    from bll.knowledge.model import Page

    title, body = conventions.render(params)
    return Page(slug=conventions.slug_of(params), title=title, body=body, kind="rule", feature="format",
                layout="drawing", status=status,
                extra={"enforce": "program", "type_code": conventions.TYPE_CODE, "params": params})


def test_remembered_conventions_are_used_without_the_model(tmp_path, monkeypatch):
    params = {"kind": "line", "template": "〈编号〉 W=〈宽〉 H=〈高〉", "example": "P-1 W=1200 H=800"}
    pages = [_rule_page(params), _rule_page({"kind": "number", "examples": ["幕1"]}, status="pending")]
    monkeypatch.setattr(conventions, "remembered", lambda **_k: _REAL_REMEMBERED(pages=pages))
    _p, read = _read(_line_doc(), tmp_path, keep_doc=False)
    assert {p.glass_no for p in read.pieces.pieces} == {"P-1", "P-2"}
    assert read.conventions
    # 待确认的那一条不用
    _p2, read2 = _read(_mu_doc(), tmp_path, "二.dxf", keep_doc=False)
    assert conventions.blank(read2)


def test_remembered_reads_the_rules_snapshot_and_skips_unconfirmed_or_broken():
    good = {"kind": "line", "template": "〈编号〉 W=〈宽〉 H=〈高〉", "example": "P-1 W=1200 H=800"}
    broken = {"kind": "line", "template": "〈宽〉x〈高〉", "example": "1x2"}
    pages = [_rule_page(good), _rule_page({**good, "example": "P-2 W=1500 H=900"}, status="pending"),
             _rule_page(broken)]
    got = _REAL_REMEMBERED(pages=pages)
    assert [p.params for p in got] == [good]


# ---------------------------------------------------------------- 问模型、核过、照着读、交进「AI 规矩」

def _fake_ask(answer, calls):
    def ask(census, **_k):
        calls.append(census.render())
        return answer, ""
    return ask


def test_learning_reads_the_drawing_and_files_the_convention(tmp_path, monkeypatch):
    from bll.dwg import convention_learn
    from bll.formats import drawing_sheets as ds
    from bll.rules import store
    from bll.store import db

    calls: list[str] = []
    answer = {"blocks": [{"block": 1, "glass_no": "PANEL", "width": "W", "height": "H", "qty": "CNT",
                          "config": "SPEC"}], "numbers": [], "lines": []}
    monkeypatch.setattr(convention_learn, "ask", _fake_ask(answer, calls))
    src = tmp_path / "图.dxf"
    _panel_doc().saveas(src)
    conn = db.connect()
    try:
        path, said = ds.export_sheet_index_xlsx(src, conn=conn, out_path=tmp_path / "清单.xlsx", learn=True)
        assert path and len(calls) == 1 and "块1：3 个" in calls[0]
        assert "已记下" in said and "已生效" in said                 # 单机：审核确认在手上，当场生效
        rows = {r["glass_no"]: r for r in ds._glass_rows(ds._read_all([src]))}  # noqa: SLF001 - 没学之前读不出
        assert not rows
        slug = conventions.slug_of({"kind": "block", "tags": ["CNT", "H", "PANEL", "SPEC", "W"],
                                    "roles": {"glass_no": "PANEL", "width": "W", "height": "H", "qty": "CNT",
                                              "config": "SPEC"}})
        rule = store.find_slot(conn, "", slug)
        assert rule is not None and rule.status == "confirmed"
        import openpyxl

        ws = openpyxl.load_workbook(path)["玻璃清单"]
        cells = [c.value for row in ws.iter_rows() for c in row]
        assert "GP-A01" in cells and "GP-A03" in cells
        # 同一个读法已经在了：再学一次不再交第二条
        said2 = ds.export_sheet_index_xlsx(src, conn=conn, out_path=tmp_path / "清单2.xlsx", learn=True)[1]
        assert "已记下" not in said2
    finally:
        conn.close()


def test_learning_never_runs_on_automatic_reads_or_when_the_answer_fails_its_checks(tmp_path, monkeypatch):
    from bll.dwg import convention_learn
    from bll.formats import drawing_sheets as ds

    calls: list[str] = []
    monkeypatch.setattr(convention_learn, "ask", _fake_ask({"blocks": [{"block": 1, "glass_no": "CNT"}]}, calls))
    src = tmp_path / "图.dxf"
    _panel_doc().saveas(src)
    path, said = ds.export_sheet_index_xlsx(src, out_path=tmp_path / "清单.xlsx")      # 没说 learn：不问
    assert not calls
    path, said = ds.export_sheet_index_xlsx(src, out_path=tmp_path / "清单2.xlsx", learn=True)
    assert len(calls) == 1 and "已记下" not in said                                     # 答的核不过：照旧
    import openpyxl

    ws = openpyxl.load_workbook(path)["玻璃清单"]
    assert ws.max_row <= 1


def test_a_convention_turned_down_in_ai_rules_is_not_used_again(tmp_path, monkeypatch):
    from bll.dwg import convention_learn
    from bll.rules import store
    from bll.store import db

    params = {"kind": "line", "template": "〈编号〉 W=〈宽〉 H=〈高〉", "example": "P-1 W=1200 H=800"}
    answer = {"lines": [{"template": params["template"], "example": params["example"]}]}
    conn = db.connect()
    try:
        page = convention_learn._page(conventions.Part(params=params), "测试")  # noqa: SLF001
        ok, _said, ref = store.propose(conn, page, updated_by="测试")
        assert ok and store.confirm_now(conn, ref, updated_by="测试")[0]
        store.close(conn, [store.find_slot(conn, "", conventions.slug_of(params)).ref], updated_by="测试")
        assert store.find_slot(conn, "", conventions.slug_of(params)).closed
        monkeypatch.setattr(convention_learn, "ask", _fake_ask(answer, []))
        _p, read = _read(_line_doc(), tmp_path)
        got = convention_learn.learn(read, read.ezdoc, name="图.dxf", conn=conn)
        assert not got.used and not got.saved and conventions.blank(read)

        # 驳回过的（交上来还没生效就被驳回，规则那一行删了、更改记录里留着）同样不用、不再交
        other = {"kind": "number", "examples": ["P-1", "P-2"]}
        page2 = convention_learn._page(conventions.Part(params=other), "测试")  # noqa: SLF001
        ok2, _s2, ref2 = store.propose(conn, page2, updated_by="测试")
        assert ok2
        store.reject(conn, [ref2], updated_by="测试")
        assert store.find_slot(conn, "", conventions.slug_of(other)) is None
        assert convention_learn._turned_down(conn, conventions.slug_of(other))  # noqa: SLF001
        assert not convention_learn._turned_down(conn, "dwg-read-line-0000000000")  # noqa: SLF001
    finally:
        conn.close()


# ---------------------------------------------------------------- 「AI 规矩」那一边

def test_the_rule_type_round_trips_through_the_rules_center():
    from bll.rules import program

    params = {"kind": "block", "tags": ["H", "PANEL", "W"], "roles": {"glass_no": "PANEL", "width": "W", "height": "H"}}
    assert program.validate(conventions.TYPE_CODE, params) == []
    title, body = program.render(conventions.TYPE_CODE, params)
    assert "PANEL" in title + body and "宽取「W」" in body
    assert program.summary(conventions.TYPE_CODE, params).startswith("块属性")
    assert program.validate(conventions.TYPE_CODE, {"kind": "block", "tags": ["W"], "roles": {"width": "W"}})
    assert program.validate(conventions.TYPE_CODE, {"kind": "number", "examples": ["123"]})
    assert program.validate(conventions.TYPE_CODE, {"kind": "line", "template": "〈宽〉x〈高〉", "example": "1x2"})
    # 对话里的规则助手不交这一种
    from bll.rules import assistant

    assert conventions.TYPE_CODE not in assistant.catalog()["type"]


def test_ai_rules_lists_drawing_conventions_as_their_own_category():
    from bll.knowledge import listing

    page = _rule_page({"kind": "number", "examples": ["幕1"]})
    keys = [k for k, _zh in listing.feature_choices(True)]
    assert conventions.FILTER_KEY in keys
    assert listing.feature_hit(page, conventions.FILTER_KEY)
    assert not listing.feature_hit(page, "format")
    assert conventions.CATEGORY_ZH in listing.row_values(page, True)


def test_the_template_section_equals_the_code_defaults():
    import yaml
    from pathlib import Path

    tpl = yaml.safe_load(Path(__file__).resolve().parents[1].joinpath("config", "dwg.example.yaml")
                         .read_text(encoding="utf-8"))["conventions"]
    want = dict(conventions.DEFAULTS)
    want.update(census_mod.DEFAULTS)
    assert tpl == want


def test_the_prompt_ships_and_names_no_factory():
    from pathlib import Path

    text = Path(__file__).resolve().parents[1].joinpath("config", "prompt_dwg_conventions.md").read_text(encoding="utf-8")
    assert '"blocks"' in text and '"numbers"' in text and '"lines"' in text
    assert "锦绣" not in text and "明之言" not in text


# ---------------------------------------------------------------- 真模型量出来、当场改的几处（2026-11-28）

def test_letters_right_after_the_digits_are_any_letters():
    """例子里只见过「门玻7A」，图上还有「门玻7B」（电动门那张改写之后量的：10 片漏 2 片）。字头照写。"""
    import re

    pats = conventions.number_patterns(["门玻1", "门玻7A"])
    assert any(re.fullmatch(p, "门玻7B") for p in pats)
    assert not any(re.fullmatch(p, "窗玻7B") for p in pats)
    assert not any(re.fullmatch(p, "QL-1") for p in conventions.number_patterns(["PL-1"]))


def _framed_doc():
    """一张画出来的图框（图签「图号」写着「幕20」——长得和玻璃编号一个样子），框里两片玻璃写着「幕1」「幕2」。"""
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    _rect(msp, 0, 0, 4200, 2970)
    msp.add_text("图号", dxfattribs={"height": 60}).set_placement((3300, 120))
    msp.add_text("幕20", dxfattribs={"height": 60}).set_placement((3600, 120))
    msp.add_text("比例", dxfattribs={"height": 60}).set_placement((3300, 40))
    msp.add_text("1:20", dxfattribs={"height": 60}).set_placement((3600, 40))
    _rect(msp, 500, 600, 1500, 1800)
    msp.add_text("幕1", dxfattribs={"height": 100}).set_placement((900, 1400))
    _rect(msp, 2200, 600, 1500, 1800)
    msp.add_text("幕2", dxfattribs={"height": 100}).set_placement((2600, 1400))
    return doc


def test_a_sheet_number_is_never_a_glass_number(tmp_path):
    _p, read = _read(_framed_doc(), tmp_path)
    if not (read.sheets is not None and read.sheets.sheets):
        pytest.skip("这张合成图没切出小图")
    assert conventions.blank(read)                       # 切出了小图、没有玻璃：也算认不出
    c = census_mod.build(read, read.ezdoc)
    assert "幕20" in c.sheet_names
    got = conventions.check({"numbers": ["幕20"]}, c)
    assert not got.parts and "小图的图号" in got.dropped[0]
    # 答的例子里夹着一条小图图号：认错了这张图，别的例子也不信（组框图那一遍：三条小图图号 + 一条节点号）
    mixed = conventions.check({"numbers": ["幕20", "幕1"]}, c)
    assert not mixed.parts and "小图的图号" in mixed.dropped[0]
    ok = conventions.check({"numbers": ["幕1", "幕2"]}, c)
    assert [p.params["examples"] for p in ok.parts] == [["幕1", "幕2"]]
    # 照这个样子重读时，图框里那一条（小图自己的图号「幕20」）也长这样：不当玻璃
    from bll.dwg.service import apply_conventions

    used = apply_conventions(read, read.ezdoc, "图.dxf", ok.parts)
    nos = {p.glass_no for p in read.pieces.pieces + read.pieces.labels_only}
    assert nos == {"幕1", "幕2"} and used


def test_a_number_shape_backed_by_a_single_text_is_not_a_convention(tmp_path):
    """照一条字推出来的样子只是这一条字本身（组框图上同一条节点号 LT010-J01 写了四遍）。"""
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    for i in range(4):
        msp.add_text("LT010-J01", dxfattribs={"height": 100}).set_placement((0, i * 300))
    msp.add_text("说明：节点做法见详图", dxfattribs={"height": 100}).set_placement((0, 3000))
    _read_, c = _census(doc, tmp_path)
    got = conventions.check({"numbers": ["LT010-J01"]}, c)
    assert not got.parts and "只对得上一条字" in got.dropped[0]


def test_only_the_number_shapes_that_matched_are_reported_as_used(tmp_path):
    _p, read = _read(_mu_doc(), tmp_path)
    from bll.dwg.service import apply_conventions

    used = apply_conventions(read, read.ezdoc, "图.dxf",
                             [conventions.Part(params={"kind": "number", "examples": ["门玻1"]}),
                              conventions.Part(params={"kind": "number", "examples": ["幕1", "幕12"]})])
    assert used == [conventions.render({"kind": "number", "examples": ["幕1", "幕12"]})[0]]


def test_a_drawing_asked_once_without_a_usable_answer_is_not_asked_again(tmp_path, monkeypatch):
    from bll.dwg import convention_learn

    calls: list[str] = []
    monkeypatch.setattr(convention_learn, "ask", _fake_ask({"blocks": [], "numbers": [], "lines": [],
                                                            "none": "图上没有玻璃编号"}, calls))
    _p, read = _read(_panel_doc(), tmp_path)
    convention_learn.learn(read, read.ezdoc, name="图.dxf")
    _p, read2 = _read(_panel_doc(), tmp_path, "二.dxf")
    got = convention_learn.learn(read2, read2.ezdoc, name="图.dxf")
    assert len(calls) == 1 and not got.asked
    # 普查不一样（换了一张图）照样问
    _p, read3 = _read(_line_doc(), tmp_path, "三.dxf")
    convention_learn.learn(read3, read3.ezdoc, name="三.dxf")
    assert len(calls) == 2


def test_a_model_that_did_not_answer_is_asked_again_next_time(tmp_path, monkeypatch):
    from bll.dwg import convention_learn

    calls: list[str] = []

    def down(census, **_k):
        calls.append("x")
        return None, "没问成模型（连不上）"

    monkeypatch.setattr(convention_learn, "ask", down)
    _p, read = _read(_panel_doc(), tmp_path)
    convention_learn.learn(read, read.ezdoc, name="图.dxf")
    convention_learn.learn(read, read.ezdoc, name="图.dxf")
    assert len(calls) == 2



def test_the_same_drawing_answered_once_reuses_the_answer_without_asking(tmp_path, monkeypatch):
    """交进「AI 规矩」的还待确认（没有审核确认的人学的）：同一张图再读一遍照着用记下的答，不再花一次模型。"""
    from bll.auth import caps
    from bll.dwg import convention_learn

    calls: list[str] = []
    answer = {"lines": [{"template": "〈编号〉 W=〈宽〉 H=〈高〉", "example": "P-1 W=1200 H=800"}]}
    monkeypatch.setattr(convention_learn, "ask", _fake_ask(answer, calls))
    monkeypatch.setattr(caps, "has", lambda *_a, **_k: False)       # 没有审核确认：交上去是待确认
    _p, read = _read(_line_doc(), tmp_path)
    first = convention_learn.learn(read, read.ezdoc, name="图.dxf")
    assert first.used and any("待确认" in s for s in first.saved)
    _p, read2 = _read(_line_doc(), tmp_path, "二.dxf")
    assert conventions.blank(read2)                                  # 待确认的不算记下的读法
    again = convention_learn.learn(read2, read2.ezdoc, name="图.dxf")
    assert len(calls) == 1 and again.used and not again.saved
    assert {p.glass_no for p in read2.pieces.pieces} == {"P-1", "P-2"}
