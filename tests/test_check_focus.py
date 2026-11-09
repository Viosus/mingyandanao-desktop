"""核对要求：只核几样、几片（2026-11-04 用户：「现在核对不能要求只核对几个项，需要能手动提要求，提要求的方法最好包括打字、
进入文件选中需要核查的项目。这一点需要在ai会话窗里面也能做到。」）。

钉的是 `bll/check/focus` 那几条口径（文件头「怎么生效」）：
- 打字按词表认（尺寸 / 数量 / 单价…、框里真有的编号与编号段、工作表名、「不核」那一截），认不出不猜；
- 规则照全跑，报告只摆要求里的；不在要求里的照实说「另有 N 处」；
- 只核几个编号时上限放开（先截再筛会把选中那几片的差异截掉，报告就成了「没发现问题」的假话）；
- 只核几个编号时不拿全部编号的计数说「对上了」；点名的编号框里没有照实说；
- 没核成的不按编号筛（不然「这几片都对」是假话）；
- 明言AI 那条路（`check_files`）同一份判据，文件卡片上勾的也认。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.check import focus as F  # noqa: E402
from bll.check.from_files import Box, BoxFile, run_box_check  # noqa: E402
from bll.check.report_text import build  # noqa: E402
from schemas.order import CheckFinding, MaterialLine, MaterialList, MaterialSheet  # noqa: E402


def _ml(path: str, rows, sheet="1-玻璃单") -> MaterialList:
    lines = [MaterialLine(glass_no=no, width_mm=w, height_mm=h, qty=q, piece_area_m2=round(w * h / 1e6, 3),
                          total_area_m2=round(w * h / 1e6 * q, 3), unit_price=p, product_config=c)
             for no, w, h, q, p, c in rows]
    return MaterialList(source_file=path, sheets=[MaterialSheet(sheet_name=sheet, lines=lines)])


def _boxes(rows_a, rows_b):
    a = Box(label="核对框 1", files=[BoxFile(path="甲.xls", name="甲.xls", fmt="xls", read=True)],
            material_lists=[_ml("甲.xls", rows_a)])
    b = Box(label="核对框 2", files=[BoxFile(path="乙.xls", name="乙.xls", fmt="xls", read=True)],
            material_lists=[_ml("乙.xls", rows_b, sheet="4-南立面玻璃")])
    return [a, b]


def _std():
    a = [("BL-501", 1000, 2000, 2, 300, "6+12A+6"), ("BL-502", 1000, 2000, 2, 300, "6+12A+6"),
         ("BL-503", 1500, 2000, 1, 300, "6钢化"), ("BL-504", 1500, 2000, 1, 300, "6钢化")]
    b = [("BL-501", 1000, 2000, 2, 300, "6+12A+6"), ("BL-502", 1010, 2000, 2, 300, "6+12A+6"),
         ("BL-503", 1500, 2000, 3, 300, "6钢化"), ("BL-504", 1500, 2000, 1, 300, "6钢化")]
    return _boxes(a, b)


# ---------------------------------------------------------------- 打字怎么认

@pytest.fixture
def catalog():
    return F.catalog_of(_std())


@pytest.mark.parametrize("text, aspects, skip", [
    ("只核尺寸和数量", ["size", "qty"], []),
    ("看看单价对不对", ["price"], []),
    ("单价不用核", [], ["price"]),
    ("只核尺寸不核单价", ["size"], ["price"]),
    ("除了数量都核", [], ["qty"]),
    ("客户名称对不对", ["head"], []),
    ("加工要求是不是一个意思", ["text"], []),
])
def test_typed_aspects_are_read_by_the_word_table(catalog, text, aspects, skip) -> None:
    got = F.parse(text, catalog)
    assert got.aspects == aspects and got.skip == skip, got.to_dict()
    assert not got.unread


def test_glass_numbers_are_only_the_ones_really_in_the_boxes(catalog) -> None:
    got = F.parse("BL-502 和 bl-503", catalog)
    assert sorted(got.items) == ["BL-502", "BL-503"], "大小写不算不一样"
    assert F.parse("BL-50", catalog).items == [], "「BL-50」不许认进「BL-503」里"
    miss = F.parse("BL-999 的尺寸", catalog)
    assert miss.items == [] and miss.missing == ["BL-999"] and miss.aspects == ["size"]


@pytest.mark.parametrize("text", ["BL-501 到 BL-503", "BL-501~503", "BL-501至BL-503"])
def test_a_range_of_numbers_expands_to_what_is_between(catalog, text) -> None:
    got = F.parse(text, catalog)
    assert sorted(got.items) == ["BL-501", "BL-502", "BL-503"], got.to_dict()
    assert got.missing == [], "一段的另一头不算「框里没有」"


def test_a_sheet_name_picks_the_pieces_on_that_sheet(catalog) -> None:
    got = F.parse("南立面那张", catalog)
    assert sorted(got.items) == ["BL-501", "BL-502", "BL-503", "BL-504"]


def test_words_that_point_at_pieces_are_not_mistaken_for_aspects(catalog) -> None:
    """「编号 BL-503」「钢化的那几片」说的是哪几片：不许读成「只核编号」「只核配置 / 数量」（那会把要的差异整条藏掉）。"""
    got = F.parse("编号 BL-503", catalog)
    assert got.items == ["BL-503"] and got.aspects == []
    vague = F.parse("钢化的那几片", catalog)
    assert vague.unread and not vague.active, "认不出就照全部核，不猜"


def test_the_word_table_is_configurable_and_has_code_defaults() -> None:
    """词表在 config/check_rules.yaml 的 focus 段（铁律 4），代码层缺省逐项相等（升级机器读不到新增段那个坑）。"""
    import yaml

    template = yaml.safe_load((ROOT / "config" / "check_rules.example.yaml").read_text(encoding="utf-8"))
    sec = template["focus"]
    assert sec["words"] == F.DEFAULTS["words"]
    for key in ("negations", "fillers", "range_words", "item_hints", "place_words", "lift_max_report"):
        assert sec[key] == F.DEFAULTS[key], key
    cfg = {"focus": {"words": {"size": ["尺码"]}}}
    assert F.parse("看看尺码", F.Catalog(), cfg).aspects == ["size"]


# ---------------------------------------------------------------- 怎么筛

def _run(focus_text="", picks=None, boxes=None, cfg=None):
    boxes = boxes or _std()
    cat = F.catalog_of(boxes)
    want = F.merge(F.parse(focus_text, cat), picks)
    report = run_box_check(boxes, F.cfg_for(cfg or {}, want, focus_text) if cfg is not None else
                           F.cfg_for(_cfg(), want, focus_text))
    got = F.apply(report.findings, report.tallies, want, cat)
    text = build(got.findings, checked_rules=F.checked_rules(got, report.checked_rules), tallies=got.tallies,
                 focus_lines=got.lines)
    return got, text, report


def _cfg():
    from bll.config import load_check_rules

    return load_check_rules() or {}


def test_without_a_focus_everything_is_shown() -> None:
    got, text, report = _run("")
    assert len(got.findings) == len(report.findings) and got.lines == []


def test_only_the_asked_aspect_is_shown_and_the_rest_is_counted() -> None:
    got, text, _report = _run("只核尺寸")
    msgs = " ".join(f.message for f in got.findings if f.severity != "info")
    assert "BL-502" in msgs and "尺寸" in msgs
    assert "数量对不上" not in msgs, "数量的差异不在要求里"
    assert "这一次只核尺寸。" in text
    assert got.hidden >= 1 and f"另有 {got.hidden} 处问题不在这次要求里" in text, "没摆出来的照实说条数"


def test_only_the_asked_pieces_are_shown() -> None:
    got, text, _report = _run("BL-503")
    probs = [f for f in got.findings if f.severity != "info"]
    assert probs and all("BL-503" in (f.message + f.where) for f in probs), [f.message for f in probs]
    assert "这一次只核编号 BL-503。" in text
    assert "对上了" not in text and "没报问题" not in text, "规则的计数是全部编号的，不许拿来说这一片"


def test_picks_made_inside_a_file_work_the_same_as_typing() -> None:
    got, text, _report = _run("", picks={"乙.xls": {"items": ["BL-502"], "aspects": ["size"]}})
    probs = [f for f in got.findings if f.severity != "info"]
    assert len(probs) == 1 and "BL-502" in probs[0].message and "尺寸" in probs[0].message
    assert "这一次只核编号 BL-502的尺寸。" in text


def test_a_number_that_is_not_in_the_boxes_shows_nothing_and_says_so() -> None:
    got, text, _report = _run("BL-999")
    assert not [f for f in got.findings if f.severity != "info"], "框里没有的编号不许拿整份报告当答案"
    assert "框里没有这几个编号：BL-999。" in text
    assert "发现" not in text


def test_lifting_the_cap_keeps_the_asked_piece_s_difference() -> None:
    """上限 1 条、差异排在后面的那一片被点名：不放开上限就会被截掉，报告成了「没发现问题」——放开之后照样逐条出。"""
    cfg = _cfg()
    cfg = {**cfg, "rules": {**(cfg.get("rules") or {}),
                            "box-piece-diff": {**((cfg.get("rules") or {}).get("box-piece-diff") or {}),
                                               "max_report": 1}}}
    boxes = _std()
    capped = run_box_check(boxes, cfg)
    assert not [f for f in capped.findings if f.severity != "info" and "BL-503" in f.message], \
        "前提：上限 1 条时 BL-503 那条被截掉了"
    got, text, _report = _run("BL-503", boxes=_std(), cfg=cfg)
    assert [f for f in got.findings if f.severity != "info" and "BL-503" in f.message], text
    assert F.cfg_for(cfg, F.parse("BL-503", F.catalog_of(_std())))["rules"]["box-piece-diff"]["max_report"] \
        == F.DEFAULTS["lift_max_report"]
    assert F.cfg_for(cfg, F.parse("只核尺寸", F.catalog_of(_std()))) is cfg, "只按样子筛不动上限"


def test_not_checked_items_are_not_dropped_by_a_piece_focus() -> None:
    """「有一边没有逐片明细」这种没核成的不按编号筛：筛掉就成了「这一片对上了」的假话。"""
    f_cannot = CheckFinding(rule_id="box-nothing-to-compare", severity="info",
                            message="核对框 1 × 核对框 2：「核对框 1」里没有带玻璃编号的明细，逐片比对这一项没得比。",
                            aspects=["pieces", "size", "qty"])
    f_text = CheckFinding(rule_id="box-nothing-to-compare", severity="info",
                          message="「核对框 1」读到了 1 段文字说明，但还没有规则在核对这些文字。", aspects=["text"])
    want = F.parse("BL-503", F.catalog_of(_std()))
    got = F.apply([f_cannot, f_text], [], want, F.catalog_of(_std()))
    assert f_cannot in got.findings
    assert f_text not in got.findings, "说的不是一片一片那几样的，只核几个编号时不摆"


def test_a_general_not_checked_line_survives_an_aspect_focus() -> None:
    f = CheckFinding(rule_id="box-nothing-to-compare", severity="info",
                     message="只有「核对框 1」一个框读出了内容，框与框之间没得比。")
    got = F.apply([f], [], F.parse("只核尺寸", F.Catalog()), F.Catalog())
    assert got.findings == [f], "不是哪一样的「没核成」恒摆，不然「没发现问题」是假话"


def test_coverage_says_which_box_lacks_the_asked_piece() -> None:
    a = [("BL-501", 1000, 2000, 2, 300, ""), ("BL-502", 1000, 2000, 2, 300, "")]
    b = [("BL-501", 1000, 2000, 2, 300, "")]
    got, text, _report = _run("BL-502", boxes=_boxes(a, b))
    assert "「核对框 2」里没有：BL-502。" in text


def test_unread_text_says_so_and_checks_everything() -> None:
    got, text, report = _run("随便看看")
    assert len(got.findings) == len(report.findings)
    assert "没认出要核哪几样、哪几片，这一次照全部核" in text


# ---------------------------------------------------------------- 模型翻译（打的字一样都认不出时）

class _Result:
    def __init__(self, content):
        self.content = content


def test_translation_only_keeps_what_the_program_can_verify() -> None:
    """模型只翻译、程序认：样子只认那几个键，编号只认框里真有的，编出来的一个都不收。"""
    cat = F.catalog_of(_std())

    def fake(messages, **_k):
        assert "BL-503｜4-南立面玻璃｜6钢化" in messages[0]["content"], "清单（带配置）交给它了"
        return _Result('{"aspects": ["size", "bogus"], "items": ["BL-503", "BL-504", "BL-777"], "sheets": [], '
                       '"skip": [], "unclear": ""}')

    got = F.translate("钢化的那几片的尺寸", cat, llm_cfg={"text": {}}, chat_fn=fake)
    assert got.by_model and got.aspects == ["size"]
    assert sorted(got.items) == ["BL-503", "BL-504"], "框里没有的 BL-777 不收"


def test_translation_that_returns_nothing_usable_falls_back_to_everything() -> None:
    cat = F.catalog_of(_std())
    got = F.translate("帮我看看", cat, llm_cfg={"text": {}},
                      chat_fn=lambda *_a, **_k: _Result('{"aspects": [], "items": [], "unclear": "没说要核什么"}'))
    assert got.unread and not got.active and not got.by_model


def test_translation_is_skipped_when_the_word_table_already_understood() -> None:
    def boom(*_a, **_k):
        raise AssertionError("认得出就不问模型")

    got = F.translate("只核数量", F.catalog_of(_std()), llm_cfg={"text": {}}, chat_fn=boom)
    assert got.aspects == ["qty"]
    got = F.translate("BL-501 的尺寸", F.catalog_of(_std()), llm_cfg={"text": {}}, chat_fn=boom)
    assert got.items == ["BL-501"]


def test_pointing_at_pieces_without_numbers_asks_the_model_and_keeps_the_word_table_part() -> None:
    """「钢化的那几片的尺寸」：词表认得出「尺寸」、认不出是哪几片——问模型那几片，尺寸照留。"""
    cat = F.catalog_of(_std())
    got = F.translate("钢化的那几片的尺寸", cat, llm_cfg={"text": {}},
                      chat_fn=lambda *_a, **_k: _Result('{"aspects": [], "items": ["BL-503", "BL-504"], "unclear": ""}'))
    assert got.by_model and got.aspects == ["size"] and sorted(got.items) == ["BL-503", "BL-504"]


# ---------------------------------------------------------------- 名字与字

def test_said_and_picks_said_are_plain_text() -> None:
    from bll.check import orchestrate

    assert orchestrate.focus_name() == "核对要求"
    assert F.picks_said({}) == "核对项：全部"
    fc = F.catalog_of(_std()).file("乙.xls")
    assert F.picks_said({"items": ["BL-501"], "aspects": ["size"]}, fc) == "核对项：1 个编号（共 4 个） · 尺寸"
    for text in (F.said(F.parse("BL-501 到 BL-503 的尺寸，单价不用核", F.catalog_of(_std()))),
                 F.unread_said("随便看看")):
        for bad in ("→", "⚠", "✓", "**"):
            assert bad not in text


# ---------------------------------------------------------------- 第二轮（2026-11-09）：「图纸上有的那几片」

def _drawing_and_table():
    """框 1：图纸上读出 D-1、D-2（加工详图那种，`cross_box.index_box` 按图纸收）；框 2：员工表，比图纸多几片。"""
    from types import SimpleNamespace

    from bll.dwg.features import Figure

    fx = SimpleNamespace(figures=[Figure(glass_no="D-1", width=1000.0, height=2000.0, qty=1),
                                  Figure(glass_no="D-2", width=1100.0, height=2000.0, qty=1)])
    d = SimpleNamespace(path="图.dxf", readable=True, features=fx, pieces=None, drawing_nos=[], note="", details=None)
    a = Box(label="核对框 1", files=[BoxFile(path="图.dxf", name="图.dxf", fmt="dxf", doc_kind="drawing", read=True)],
            drawings=[d])
    rows = [("D-1", 1000, 2000, 1, 300, "6钢化"), ("D-2", 1100, 2000, 1, 300, "6钢化"),
            ("X-1", 900, 1800, 1, 300, "6钢化"), ("X-2", 900, 1800, 1, 300, "6钢化")]
    b = Box(label="核对框 2", files=[BoxFile(path="表.xls", name="表.xls", fmt="xls", read=True)],
            material_lists=[_ml("表.xls", rows, sheet="1104")])
    return [a, b]


def test_pieces_on_the_drawing_are_not_read_as_only_the_drawing_numbers() -> None:
    """「只核对图纸上有的那几片」里的「图纸」说的是那几片在哪儿：原先认成「只核图号」，什么都没核成（第二轮复核 critic-4）。
    词表认不出是哪几片，照全部核并问模型（`wants_model`）。"""
    cat = F.catalog_of(_drawing_and_table())
    got = F.parse("只核对图纸上有的那几片", cat)
    assert got.aspects == [] and not got.items and got.unread, got.to_dict()
    assert F.wants_model(got, "只核对图纸上有的那几片")
    assert F.parse("只核图号", cat).aspects == ["drawing"], "真说图号的照旧认"
    assert F.parse("只核图纸上那几片的尺寸", cat).aspects == ["size"], "说在哪儿的字拿掉，别的样子照认"


def test_the_translation_prompt_lists_the_codes_read_off_the_drawings_by_box() -> None:
    """翻译提示词按框列出图纸上读出的编号（第二轮第 4 条）：模型才分得出哪几片在图纸上；翻出来的程序再认一遍。"""
    cat = F.catalog_of(_drawing_and_table())
    seen = {}

    def fake(messages, **_k):
        seen["prompt"] = messages[0]["content"]
        return _Result('{"aspects": [], "items": ["D-1", "D-2"], "sheets": [], "skip": [], "unclear": ""}')

    got = F.translate("只核对图纸上有的那几片", cat, llm_cfg={"text": {}}, chat_fn=fake)
    assert "「核对框 1」图纸上读出的 2 个编号：D-1、D-2" in seen["prompt"], seen["prompt"]
    assert "X-1｜1104｜6钢化｜核对框 2" in seen["prompt"], "表格那几行带上在哪个框"
    assert got.by_model and sorted(got.items) == ["D-1", "D-2"] and got.aspects == [], got.to_dict()


def test_bending_radius_is_read_as_the_size_aspect_not_drawing_numbers() -> None:
    """「只核加工图上的弯钢半径」原先被读成只核图号（词表里没有「半径」，「加工图」又是图号那一样的词）。
    弯钢半径随逐片尺寸一起比，读成「尺寸」那一样（2026-11-09）。"""
    want = F.parse("只核加工图上的弯钢半径", F.Catalog())
    assert "size" in want.aspects and "drawing" not in want.aspects, want.aspects


def test_a_place_word_does_not_turn_a_request_into_drawing_numbers() -> None:
    """「图纸上」「加工图上」说的是在哪儿：拿掉之后还认得出别的样子时按拿掉之后的认；只说「图纸」时照旧是图号。"""
    assert F.parse("只核图纸上的尺寸", F.Catalog()).aspects == ["size"]
    no = F.parse("不核图纸上的尺寸", F.Catalog())
    assert no.skip == ["size"] and "drawing" not in no.skip
    assert F.parse("只核图纸", F.Catalog()).aspects == ["drawing"]
    assert F.parse("只核图号", F.Catalog()).aspects == ["drawing"]
