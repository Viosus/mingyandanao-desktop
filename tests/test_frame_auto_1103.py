# -*- coding: utf-8 -*-
"""粘附框（副框）：聊天里提到了、报了价就自动算米数（2026-11-03 用户：「现在对于粘附框的识别依旧很差，应当所有格式的
聊天记录里面如果提到了粘附框和价格时就应该自动计算」）。

当天那一单（山东友玻 · 井字峪S8）：料单截图每一行「粘附框见图BL-Z101」，聊天截图「友玻粘附框你还没给他报价」「四十五一米」，
客户的副框粘接图上 BL-Z101 把副框画在上下两条宽边上。转出来的合同只有「粘附框 | 45元/米」，米数空着、确认窗里问。
改完：价认得出中文数字、价在下一条消息里；粘哪几条边原文没写就照图上画的（每一片照它那一行点名的图）；
用户确认按两条宽算的 153 米是对的。原文、图纸都看不出粘法时照旧问人（用户没选「按周长算」）。
"""
from __future__ import annotations

import pytest

from bll.dwg import frame_strips
from bll.dwg.frame_strips import FrameFigure, read_frame_strips
from bll.formats import ai_form, frame_text, price_fill
from bll.formats.ai_form import FormResult
from bll.formats.frame_text import FrameHints, FramePrice

#: 井字峪S8 那一单的逐片（编号 / 高 / 宽 / 片数），用户确认副框 153 米
JZY = [("S8-19-B01", 4163, 2110, 12), ("S8-19-B02", 4263, 1727, 11), ("S8-19-B03", 4263, 1803, 10),
       ("S8-19-B04", 1270, 1803, 2), ("S8-19-B05", 575, 1803, 2), ("S8-19-B06", 1320, 1803, 2),
       ("S8-19-B09", 1790, 1727, 1), ("S8-19-B10", 1255, 1727, 1)]


def _items(rows, mark: str = "；粘附框"):
    return [{"glass_no": n + mark, "height_mm": h, "width_mm": w, "qty": q} for n, h, w, q in rows]


# ---------------------------------------------------------------- 认价

@pytest.mark.parametrize("text, value", [
    ("友玻粘附框你还没给他报价\n四十五一米", 45.0),          # 那一单：中文数字、价在下一条消息里
    ("粘附框45元/米", 45.0),
    ("粘附框，45块钱一米", 45.0),
    ("附框每米45元", 45.0),
    ("附框按每延米四十五算", 45.0),
    ("粘附框：45/m", 45.0),
    ("玻璃700一平，粘附框四十五一米", 45.0),
    ("粘附框多少钱一米\n王长锐 2026年11月2日 23:33\n45", 45.0),   # 问「多少钱一米」，回一个数（中间隔着说话人那一行）
    ("付框三十五一米", 35.0),                                # 「付框」是错字
    ("粘附框一百二一米", 120.0),
])
def test_the_frame_price_is_read_however_the_chat_says_it(text, value) -> None:
    got = frame_text.frame_price(text)
    assert got.value == value and not got.ambiguous


@pytest.mark.parametrize("text", [
    "还需要粘副框\n附框您那边提供吗\n是的",                     # 提到了，没报价
    "粘副框四十一米",                                        # 四十一米长，还是四十一米一米：说不清
    "粘附框一米四五",                                        # 一米四五是长度
    "粘附框\n磨边12一米",                                    # 下一条说的是磨边的价
    "粘附框按45元/㎡",                                       # 按平米不是按米
    "S8-19-B01 | TP15(Low-E)+12Ar | 2110 | 4163 | 105.41 | 12 | 粘附框见图BL-Z101",
])
def test_no_frame_price_is_made_up(text) -> None:
    assert frame_text.frame_price(text).value is None


def test_two_different_frame_prices_are_not_picked_from() -> None:
    got = frame_text.frame_price("粘附框45元/米\n副框50元/米")
    assert got.value is None and got.ambiguous


def test_chinese_numerals() -> None:
    assert [frame_text.cn_int(s) for s in ("四十五", "十五", "一百二", "两百", "一百零五", "四五", "四十五一")] == \
        [45, 15, 120, 200, 105, None, None]


# ---------------------------------------------------------------- 认边

@pytest.mark.parametrize("line, key", [
    ("副框四周都粘", "perimeter"),
    ("粘附框上下两边", "w2"),
    ("粘附框双宽", "w2"),
    ("副框左右各一条", "h2"),
    ("副框一宽一高", "w1h1"),
    ("粘附框两条长边", "l2"),
    ("精磨四边，粘附框", ""),                                # 说的是磨边
    ("粘附框四边精磨", ""),
    ("粘附框统一宽度", ""),
])
def test_edge_words(line, key) -> None:
    assert frame_text.edges_in_line(line) == key


def test_the_edges_can_come_in_the_next_message() -> None:
    assert frame_text.edges_in(["粘附框粘几边？", "四周"]) == "perimeter"
    assert frame_text.edges_in(["粘附框", "四周都粘"]) == "perimeter"
    assert frame_text.edges_in(["粘附框", "四周精磨"]) == ""


def test_long_and_short_edges_are_per_piece() -> None:
    items = [{"height_mm": 1000, "width_mm": 500, "qty": 2}, {"height_mm": 300, "width_mm": 800, "qty": 1}]
    assert price_fill.frame_meters(items, "l2") == (4.0 + 1.6, 0)
    assert price_fill.frame_meters(items, "s1") == (1.0 + 0.3, 0)
    assert price_fill.frame_meters(items, "w1h1") == (3.0 + 1.1, 0)


# ---------------------------------------------------------------- 图纸上画的边

def _figure(msp, x: float, y: float, no: str, sides, *, named: bool = False) -> None:
    """一张图：图框 + 玻璃轮廓 + 贴边的细长框 + 图签「图 号：」「BL-Z101」。"""
    w, h = 1200.0, 1100.0
    msp.add_lwpolyline([(x - 500, y - 600), (x + w + 1500, y - 600), (x + w + 1500, y + h + 500), (x - 500, y + h + 500)],
                       close=True)
    msp.add_lwpolyline([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], close=True)
    strips = {"top": [(x + 20, y + h - 30), (x + w - 20, y + h - 30), (x + w - 20, y + h - 5), (x + 20, y + h - 5)],
              "bottom": [(x + 20, y + 5), (x + w - 20, y + 5), (x + w - 20, y + 30), (x + 20, y + 30)],
              "left": [(x + 5, y + 20), (x + 30, y + 20), (x + 30, y + h - 20), (x + 5, y + h - 20)],
              "right": [(x + w - 30, y + 20), (x + w - 5, y + 20), (x + w - 5, y + h - 20), (x + w - 30, y + h - 20)]}
    for side in sides:
        msp.add_lwpolyline(strips[side], close=True)
    msp.add_text("图 号：", dxfattribs={"height": 20}).set_placement((x + w + 600, y - 400))
    msp.add_text(no, dxfattribs={"height": 20}).set_placement((x + w + 760, y - 400))
    msp.add_text("LT010-J01", dxfattribs={"height": 20}).set_placement((x + 300, y + h / 2))
    if named:
        msp.add_text("副框粘接加工图", dxfattribs={"height": 20}).set_placement((x, y + h + 300))


def _doc(figs):
    import ezdxf

    doc = ezdxf.new()
    msp = doc.modelspace()
    for k, (no, sides, named) in enumerate(figs):
        _figure(msp, k * 5000.0, 0.0, no, sides, named=named)
    return doc


def test_the_edges_drawn_on_each_figure_are_read() -> None:
    got = read_frame_strips(_doc([("BL-Z101", ["top", "bottom"], False), ("BL-Z103A", ["right"], False),
                                  ("BL-Z104", ["top", "left"], True)]))
    by_name = {f.name: (f.n_w, f.n_h, f.named) for f in got.figures}
    assert by_name == {"BL-Z101": (2, 0, False), "BL-Z103A": (0, 1, False), "BL-Z104": (1, 1, True)}
    assert all("LT010-J01" not in f.labels for f in got.figures), "几张图都有的型材代号不当图名"


def test_a_spacer_ring_or_a_single_line_is_not_a_frame() -> None:
    import ezdxf

    doc = ezdxf.new()
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (1200, 0), (1200, 1100), (0, 1100)], close=True)
    msp.add_lwpolyline([(20, 20), (1180, 20), (1180, 1080), (20, 1080)], close=True)      # 间隔条那一圈
    msp.add_line((20, 1070), (1180, 1070))                                                 # 只有一道线
    assert read_frame_strips(doc).figures == []


def test_the_frame_section_of_the_template_matches_the_code() -> None:
    from pathlib import Path

    import yaml

    tpl = yaml.safe_load((Path(__file__).resolve().parents[1] / "config" / "dwg.example.yaml").read_text(encoding="utf-8"))
    assert tpl["frame_strips"] == frame_strips._DEFAULTS                                    # noqa: SLF001


def _fig(name, n_w, n_h, *, named=False, extra=()):
    return FrameFigure(name=name, labels=(name,) + tuple(extra), n_w=n_w, n_h=n_h, named=named)


def test_each_piece_follows_the_figure_its_row_points_at() -> None:
    hints = FrameHints(figures=[_fig("BL-Z101", 2, 0), _fig("BL-Z103A", 0, 1)],
                       lines=["S8-19-B01 | 2110 | 4163 | 12 | 粘附框见图BL-Z101",
                              "S8-19-B02 | 1727 | 4263 | 11 | 粘附框见图BL-Z103A"])
    per, said = frame_text.drawing_edges(_items(JZY[:2]), hints)
    assert per == {0: "w2", 1: "h1"}
    assert set(said) == {"BL-Z101：两条宽", "BL-Z103A：一条高"}


def test_rows_not_matched_follow_the_figure_the_frame_lines_name() -> None:
    hints = FrameHints(figures=[_fig("BL-Z101", 2, 0), _fig("BL-Z103A", 0, 1)],
                       lines=["粘附框见图BL-Z101", "友玻粘附框你还没给他报价", "四十五一米"])
    per, _said = frame_text.drawing_edges(_items(JZY), hints)
    assert per is not None and set(per.values()) == {"w2"}


@pytest.mark.parametrize("figs, lines", [
    ([_fig("BL-Z101", 2, 0), _fig("BL-Z103A", 0, 1)], ["粘附框四十五一米"]),            # 没点名、图又画得不一样
    ([_fig("BL-Z101", 2, 0)], ["粘附框四十五一米"]),                                   # 图上没写副框、也没人点它的名
    ([_fig("BL-Z101", 2, 0), _fig("BL-Z103A", 0, 1)], ["粘附框见图BL-Z101", "粘附框见图BL-Z103A"]),   # 点了两张、对不上行
])
def test_unclear_drawings_leave_it_to_the_person(figs, lines) -> None:
    per, _said = frame_text.drawing_edges(_items(JZY), FrameHints(figures=figs, lines=lines))
    assert per is None


def test_a_figure_titled_with_the_frame_word_counts_without_being_named() -> None:
    hints = FrameHints(figures=[_fig("副框粘接加工图三", 1, 0, named=True, extra=("图三",))], lines=["副框45元/米"])
    per, _said = frame_text.drawing_edges(_items([("N-BL-06", 2614, 1566, 2)], mark=""), hints)
    assert per == {0: "w1"}


# ---------------------------------------------------------------- 算进合同

def _hints(**kw):
    base = dict(figures=[_fig("BL-Z101", 2, 0)], lines=["粘附框见图BL-Z101", "友玻粘附框你还没给他报价", "四十五一米"],
                price=FramePrice(value=45.0, name="粘附框"))
    base.update(kw)
    return FrameHints(**base)


@pytest.mark.parametrize("extras", [
    [{"name": "粘附框", "unit": "米", "unit_price": 45}],      # 模型交了这一行
    [],                                                        # 模型漏了：程序照原文补
])
def test_jing_zi_yu_comes_out_at_153_meters(extras) -> None:
    items = _items(JZY)
    out = FormResult()
    ai_form._ensure_frame_extras(out, items, extras, "友玻粘附框你还没给他报价\n四十五一米", hints=_hints())   # noqa: SLF001
    assert extras[0]["qty"] == 153.238, "用户确认「153米是对的」"
    assert extras[0]["unit_price"] == 45 and out.frame_ask is None
    assert any("BL-Z101：两条宽" in f for f in out.flags)


def test_what_the_text_says_beats_the_drawing() -> None:
    items = _items(JZY[:1])
    extras = [{"name": "粘附框", "unit": "米", "unit_price": 45}]
    ai_form._ensure_frame_extras(FormResult(), items, extras, "", edges="perimeter", hints=_hints())   # noqa: SLF001
    assert extras[0]["qty"] == round(2 * (4163 + 2110) * 12 / 1000, 3)


def test_with_nothing_to_go_on_the_person_is_still_asked() -> None:
    extras = [{"name": "粘附框", "unit": "米", "unit_price": 45}]
    out = FormResult()
    ai_form._ensure_frame_extras(out, _items(JZY), extras, "粘附框四十五一米",           # noqa: SLF001
                                 hints=_hints(figures=[], lines=["粘附框四十五一米"]))
    assert extras[0].get("qty") is None and out.frame_ask is not None


def test_the_models_price_survives_when_the_chat_writes_it_in_chinese() -> None:
    extras = [{"name": "粘附框", "unit": "米", "unit_price": 45, "qty": None, "amount": None}]
    ai_form._vet_frame_extras(FormResult(), extras, "友玻粘附框你还没给他报价\n四十五一米")      # noqa: SLF001
    assert extras and extras[0]["unit_price"] == 45


def test_build_end_to_end_from_a_real_drawing_file(tmp_path) -> None:
    """料单与聊天抄出来的字 + 一份 DXF 副框图，经 `read_contents` → `hints_of` → `_build`：米数、金额、合计都出来。"""
    from bll.formats import content as C

    dxf = tmp_path / "副框粘接图.dxf"
    _doc([("BL-Z101", ["top", "bottom"], False), ("BL-Z103A", ["right"], False)]).saveas(dxf)
    sheet = tmp_path / "料单.txt"
    sheet.write_text("\n".join(f"{n} | {w} | {h} | {q} | 粘附框见图BL-Z101" for n, h, w, q in JZY), encoding="utf-8")
    chat = tmp_path / "聊天.txt"
    chat.write_text("友玻粘附框你还没给他报价\n四十五一米\n", encoding="utf-8")
    content = C.read_contents([str(sheet), str(chat), str(dxf)])
    hints = frame_text.hints_of(content)
    assert hints.price.value == 45.0 and {f.name for f in hints.figures} == {"BL-Z101", "BL-Z103A"}
    obj = {"customer": "", "requirements": "",
           "items": [{"glass_no": n + "；粘附框", "height_mm": h, "width_mm": w, "qty": q, "unit_price": 700,
                      "product_config": "15mm钢化+12Ar+19mm钢化"} for n, h, w, q in JZY],
           "extras": []}
    out = FormResult()
    ai_form._build(out, obj, "contract_flat", [], needs_pickup=False, source_text=content.text,   # noqa: SLF001
                   frame_edges=hints.edges, frame_hints=hints)
    extra = out.data["contract_extras"][0]
    assert extra["qty"] == 153.238 and extra["amount"] == 6895.71
    assert out.data["total_amount"] is not None and out.frame_ask is None
