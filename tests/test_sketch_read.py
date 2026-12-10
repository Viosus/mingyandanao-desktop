"""手画草图读成参数（`bll/dwg/sketch_read`，2026-12-02 手画图转绘 CAD）：模型抄数、程序只从抄录表取数。

全部假模型、零联网：问模型的那一个函数（`sketch_read._ask`）换成照写好的 JSON 回话；要看截断、停止这几种的，
换的是 `llm_client.chat`。绘图标准用 `tests/draw_fixtures` 那份自造的中性标准，图上的数都是现编的。
"""

from __future__ import annotations

import copy
import io
import json
import threading
from pathlib import Path

import pytest
import yaml

from bll.ai import llm_client
from bll.ai.llm_client import ChatResult, LlmError
from bll.dwg import draw
from bll.dwg import redraw_review as rv
from bll.dwg import sketch_read as sr
from bll.formats import twice
from tests import draw_fixtures as fx

ROOT = Path(__file__).resolve().parents[1]
STD = fx.standard()

#: 不是演示模式的一份模型配置（看图那一段在百炼上；读不读第二遍由用例自己定）
CFG = {
    "vision": {"base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "看图的模型",
               "api_key": "test-key"},
    "text": {"base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "文字的模型",
             "api_key": "test-key"},
}


def _png(size=(60, 40)) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", size, "white").save(buf, format="PNG")
    return buf.getvalue()


PNG = _png()
BLANK = rv.blank().model_dump()


@pytest.fixture(autouse=True)
def _one_read_and_no_network(request, monkeypatch):
    """缺省只读一遍——要读两遍的用例挂 `@pytest.mark.twice_pass`（同 conftest 对转格式「跑两遍」的做法）；
    谁都不许真去问模型：`llm_client.chat` 换成一碰就红的（要它回话的用例自己再换）。"""

    def boom(*_a, **_k):
        raise AssertionError("测试里真去问模型了")

    monkeypatch.setattr(llm_client, "chat", boom)
    if not request.node.get_closest_marker("twice_pass"):
        real = sr.load_params
        monkeypatch.setattr(sr, "load_params", lambda overrides=None: {**real(overrides), "twice": False})
    yield
    twice.reset_unavailable()


def _answer(monkeypatch, reply=None, *, by_model=None, second_thread=None) -> list[dict]:
    """把问模型的那一个函数换成照写好的回话。`by_model`：模型名 → 回话；`second_thread`：另一遍那条线程上
    （没在 `by_model` 里点名的模型）的回话。回话是一份 JSON，或者 (JSON, 没成的原因, 是不是停了)。交回每次调用的记录。"""
    calls: list[dict] = []
    lock = threading.Lock()

    def fake(prompt, uris, *, cfg, model="", progress=None, should_stop=None):
        on_second = threading.current_thread().name.startswith("sketch")
        with lock:
            calls.append({"prompt": prompt, "uris": list(uris), "model": model, "second": on_second, "cfg": cfg})
        if by_model is not None and model in by_model:
            got = by_model[model]
        elif on_second and second_thread is not None:
            got = second_thread
        else:
            got = reply
        if isinstance(got, tuple):
            return got
        return copy.deepcopy(got), "", False

    monkeypatch.setattr(sr, "_ask", fake)
    return calls


def _seen(*rows) -> list[dict]:
    """抄录表：("n1", "1200") 这种；t 开头的是字。"""
    return [{"id": i, "text": t, "kind": "text" if i.startswith("t") else "number"} for i, t in rows]


def _rect(**more) -> dict:
    """一张矩形：一个孔、下边一个方口、一句朝向说明，另有一个没人用的数（n10）。"""
    answer = {
        "seen": _seen(("n1", "1200"), ("n2", "2000"), ("n3", "φ36"), ("n4", "110"), ("n5", "120"), ("n6", "500"),
                      ("n7", "200"), ("n8", "120"), ("n9", "R20"), ("n10", "75"), ("t1", "正面朝外")),
        "outline": {"kind": "rect", "width": "n1", "height": "n2"},
        "holes": [{"id": "h1", "shape": "round", "dia": "n3",
                   "at": [{"to": "L", "dist": "n4"}, {"to": "B", "dist": "n5"}]}],
        "cutouts": [{"on": "B", "shape": "rect", "start": {"to": "L", "dist": "n6"}, "w": "n7", "d": "n8",
                     "inner_r": "n9"}],
        "front": {"pick": 1, "ref": "t1"},
    }
    answer.update(more)
    return answer


def _read(**kw) -> sr.SketchRead:
    return sr.read_sketch([PNG], STD, cfg=CFG, **kw)


# ---------------------------------------------------------------- 正常读出

def test_reads_a_rect_with_a_hole_and_a_cutout_every_number_from_the_table(monkeypatch):
    calls = _answer(monkeypatch, _rect())
    got = _read()
    assert got.ok and got.said == "" and not got.stopped
    spec = got.spec
    assert spec.kind == "rect" and spec.outline.kind == "rect"
    w = spec.outline.width
    assert (w.v, w.src, w.review, w.ref, w.other) == (1200.0, "sketch", True, "n1", "")
    hole = spec.holes[0]
    assert (hole.shape, hole.dia.v, hole.dia.ref) == ("round", 36.0, "n3")          # 「φ36」剥掉了记号
    assert [(r.to, r.dist.v, r.dist.ref) for r in hole.at] == [("L", 110.0, "n4"), ("B", 120.0, "n5")]
    cut = spec.cutouts[0]
    assert (cut.on, cut.shape, cut.start.to, cut.start.dist.v, cut.w.v, cut.d.v, cut.inner_r.v) == \
        ("B", "rect", "L", 500.0, 200.0, 120.0, 20.0)
    assert (spec.front.v, spec.front.src, spec.front.review, spec.front.ref) == ("正面朝外", "sketch", True, "t1")
    # 表上每一个有值的数都出自抄录表、都待核
    given = [num for _path, num in sr._nums(spec) if num.given]  # noqa: SLF001
    assert len(given) == 9 and all(n.src == "sketch" and n.review and n.ref for n in given)
    assert draw.build(spec, STD).ok
    # 只问了一次：一张图、提示词尾部带着这家的词表、模型名留空（= 看图那一段配的那个）
    (call,) = calls
    assert call["model"] == "" and call["cfg"] is CFG
    assert len(call["uris"]) == 1 and call["uris"][0].startswith("data:image/jpeg;base64,")
    assert "样例夹" in call["prompt"] and "正面朝外" in call["prompt"]


def test_what_was_read_waits_in_the_review_window(monkeypatch):
    _answer(monkeypatch, _rect())
    spec = _read().spec
    st = rv.status(spec, STD)
    assert not st.can_draw and st.said == "还有 10 格待核。"          # 九个数 + 朝向说明那一句
    row = next(r for r in rv.rows(spec, STD) if r.path == "holes[0].dia")
    assert row.review and row.src == "图上写的" and row.value == "36"
    for group in ("outline", "holes[0]", "cutouts[0]", "front"):
        rv.confirm(spec, group)
    assert rv.status(spec, STD).can_draw


def test_numbers_nobody_used_stay_in_the_table(monkeypatch):
    _answer(monkeypatch, _rect())
    spec = sr.read_sketch(PNG, STD, cfg=CFG).spec                     # 只有一张图，不包成列表也行
    used = {s.id: s.used for s in spec.seen}
    assert used["n10"] is False and used["n1"] and used["n9"] and used["t1"]
    assert [r.label for r in rv.rows(spec, STD) if r.group == "seen" and r.kind == "seen"] == ["75"]


# ---------------------------------------------------------------- 程序只从抄录表取数

def test_a_literal_number_an_unknown_id_or_a_non_number_is_not_given(monkeypatch):
    answer = _rect()
    answer["outline"]["width"] = 1200                        # 结构里直接写了数
    answer["holes"][0]["dia"] = "36"                         # 写成字串的数也一样
    answer["holes"][0]["at"][0]["dist"] = "n99"              # 抄录表里没有的编号
    answer["cutouts"][0]["w"] = "t1"                         # 抄录表那一条不是数
    answer["cutouts"][0]["d"] = 0                            # 0 也是直接写的数（只有顶点贴边认）
    _answer(monkeypatch, answer)
    got = _read()
    spec = got.spec
    assert got.ok                                            # 高还在：外形读出了一半，不挡路
    for num in (spec.outline.width, spec.holes[0].dia, spec.holes[0].at[0].dist, spec.cutouts[0].w,
                spec.cutouts[0].d):
        assert (num.v, num.src, num.review, num.ref) == (None, "", False, "")
    text = "\n".join(got.flags)
    assert "宽：结构里直接写了数 1200" in text and "第 1 个孔的孔径：结构里直接写了数 36" in text
    assert "第 1 个孔的定位：抄录表里没有「n99」" in text and "第 1 处开口的宽：抄录表里的「t1」不是一个数（正面朝外）" in text
    assert "第 1 处开口的深：结构里直接写了数 0" in text
    assert rv.status(spec, STD).said.startswith("宽未提供")   # 缺的照实缺着，不拿别的数顶
    assert "1200" in [r.label for r in rv.rows(spec, STD) if r.group == "seen"]   # n1 没人引用了：留在没用上的数里


def test_no_outline_read_gives_a_blank_table_and_one_reason(monkeypatch):
    answer = _rect(outline={"kind": "rect", "width": 1200, "height": "2000"})
    _answer(monkeypatch, answer)
    got = _read()
    assert not got.ok and got.said == sr.SAID_NO_OUTLINE and not got.stopped
    assert got.spec.model_dump() == BLANK and got.flags


@pytest.mark.parametrize("text, value", [
    ("1200", 1200.0), ("φ12", 12.0), ("Φ12", 12.0), ("Ø 12", 12.0), ("⌀12.5", 12.5), ("R80", 80.0), ("r80", 80.0),
    ("SR50", 50.0), ("R=80", 80.0), ("4-φ12", 12.0), ("4×Φ12.5", 12.5), ("2-R50", 50.0), ("4个φ12", 12.0),
    ("φ12孔", 12.0), ("直径12", 12.0), ("1200mm", 1200.0), ("φ12 mm", 12.0), ("１２００", 1200.0), ("1,200", 1200.0),
    ("12，000", 12000.0), ("90°", 90.0), ("45度", 45.0),
    # 读不成数的：不猜
    ("4-12", None), ("1200×2000", None), ("300,300", None), ("300 600", None), ("约1200", None), ("-5", None),
    ("1200±2", None), ("", None), ("正面朝外", None),
])
def test_a_transcribed_entry_becomes_a_number_after_its_prefix_is_stripped(text, value):
    assert sr.seen_value(text) == value


def test_strip_prefix_returns_the_bare_number_and_leaves_the_rest_alone():
    assert sr.strip_prefix("4-φ12") == "12" and sr.strip_prefix(" R80 ") == "80" and sr.strip_prefix("1200mm") == "1200"
    assert sr.strip_prefix("4-12") == "4-12" and sr.strip_prefix("正面朝外") == "正面朝外"
    assert sr.strip_prefix("300,300") == "300,300"            # 两个数挤在一条里：不并成一个数
    # 这家标准自己的直径、半径前缀也认（中性标准里是 D、R）
    assert sr.seen_value("K18") is None and sr.seen_value("K18", ("K",)) == 18.0
    assert sr._vocab(STD).prefixes == ("D", "R")              # noqa: SLF001


def test_the_transcription_table_is_tidied_not_trusted(monkeypatch):
    answer = _rect()
    answer["seen"] += [
        {"id": "n1", "text": "999"},                                       # 编号重了
        {"id": "7", "text": "55"},                                         # 纯数字的编号
        {"text": "88", "box": [0.1, 0.2, 0.3, 0.4], "unsure": True},       # 没写编号、没写是数还是字
        {"id": "n20", "text": 640, "box": [10, 20, 300, 400]},             # 写成了 JSON 的数；框是像素不是比例
        {"id": "n21", "text": ""}, "乱写",
    ]
    _answer(monkeypatch, answer)
    got = _read()
    by = {s.text: s for s in got.spec.seen}
    assert got.spec.outline.width.v == 1200.0                 # 重号的后一条不顶掉前一条
    assert by["999"].id != "n1" and by["55"].id != "7" and "" not in by and len(got.spec.seen) == 15
    assert (by["88"].box, by["88"].unsure, by["88"].kind) == ([0.1, 0.2, 0.3, 0.4], True, "number")
    assert by["640"].box == [] and by["640"].kind == "number"
    assert any("编号「n1」" in f for f in got.flags) and any("编号「7」" in f for f in got.flags)


# ---------------------------------------------------------------- 词只认这家标准里的

def test_presets_orientation_labels_and_mark_only_from_this_companys_words(monkeypatch):
    answer = _rect(
        hardware=[{"preset": "样例夹", "on": "TL", "along": "v"},
                  {"preset": "别家的夹子", "on": "TR"},
                  {"preset": "样例蝶", "on": "R", "start": {"to": "T", "dist": "n10"}},
                  {"preset": "样例锁", "on": "L"}],                         # 地锁开在角上，图上读成了边
        pair={"kind": "ab", "label_a": "t2", "label_b": "t3"},
        front={"say": "此面朝上", "ref": "t4"},
        mark="右下角",
    )
    answer["seen"] += _seen(("t2", "甲 片"), ("t3", "乙片有釉"), ("t4", "此面朝上"), ("t5", "记"))
    answer["holes"][0]["panes"] = "b"
    _answer(monkeypatch, answer)
    got = _read()
    spec = got.spec
    clamp, unknown, butterfly, lock = spec.hardware
    assert (clamp.preset, clamp.on, clamp.along, clamp.start) == ("样例夹", "TL", "v", None)
    assert (unknown.preset, unknown.on) == ("", "TR")          # 词表里没有的预设：留空，等人选
    assert (butterfly.preset, butterfly.on, butterfly.start.to, butterfly.start.dist.v) == ("样例蝶", "R", "T", 75.0)
    assert (lock.preset, lock.on) == ("样例锁", "")
    assert spec.pair.kind == "ab" and spec.holes[0].panes == "B"
    assert spec.pair.label_a.v == ""                           # 图上写的就是标准里的标签：空着 = 照标准
    assert (spec.pair.label_b.v, spec.pair.label_b.src, spec.pair.label_b.review, spec.pair.label_b.ref) == \
        ("乙片有釉", "sketch", True, "t3")
    assert spec.front.v == "" and not spec.front.review        # 词表里没有意思一样的一句：空着
    assert spec.mark == "BR"
    text = "\n".join(got.flags)
    assert "这家的五金预设里没有「别家的夹子」" in text and "「此面朝上」在这家的词表里没有对得上的一句" in text
    assert "「样例锁」开在角上" in text
    rv.rows(spec, STD)                                         # 确认窗摆得出来


def test_orientation_and_mark_need_the_words_to_be_on_the_sketch(monkeypatch):
    # 说得出第几句、却没指到图上抄下来的那句字：不收（图上没写的说明不许凭空多出来）
    _answer(monkeypatch, _rect(front={"pick": 2}, mark="BL"))
    got = _read()
    assert got.spec.front.v == "" and got.spec.mark == ""
    assert any("抄录表里没有这个字" in f for f in got.flags)
    # 分两行写的那一句：选第二句，交回的是「/」接起来的那一句（确认窗那一格的键）
    answer = _rect(front={"pick": 2, "ref": "t1"})
    answer["seen"][-1]["text"] = "正面朝里（背面有釉）"
    _answer(monkeypatch, answer)
    spec = _read().spec
    assert spec.front.v == "正面朝里，/（背面有釉）"
    row = next(r for r in rv.rows(spec, STD) if r.path == "front")
    assert row.chosen == spec.front.v and row.review


# ---------------------------------------------------------------- 异形

def test_a_polygon_takes_edge_for_vertices_on_the_frame(monkeypatch):
    answer = {
        "seen": _seen(("n1", "1000"), ("n2", "2000"), ("n3", "300"), ("n4", "400"), ("n5", "φ20"), ("n6", "125")),
        "outline": {"kind": "points", "width": "n1", "height": "n2",
                    "points": [{"x": {"to": "L", "dist": "edge"}, "y": {"to": "B", "dist": "edge"}},
                               {"x": {"to": "R", "dist": 0}, "y": {"to": "B", "dist": "n3"}},
                               {"x": {"to": "右", "dist": "edge"}, "y": {"to": "T", "dist": "edge"}},
                               {"x": {"to": "L", "dist": "edge"}, "y": {"to": "T", "dist": "n4"}}]},
        "holes": [{"dia": "n5", "at": [{"to": "L", "dist": "n6"}, {"to": "E1", "dist": "n6"}]}],
        "cutouts": [{"on": "V9", "w": "n3", "d": "n3"}],
    }
    _answer(monkeypatch, answer)
    got = _read()
    spec = got.spec
    assert got.ok and spec.kind == "polygon" and spec.outline.kind == "points" and len(spec.outline.points) == 4
    on_edge = spec.outline.points[0].x.dist
    assert (on_edge.v, on_edge.src, on_edge.review, on_edge.ref) == (0.0, "sketch", True, "")   # 贴边：0，照旧待核
    assert spec.outline.points[1].x.dist.v == 0.0 and spec.outline.points[1].y.dist.v == 300.0
    assert spec.outline.points[2].x.to == "R"
    assert [r.to for r in spec.holes[0].at] == ["L", "E1"] and spec.holes[0].id == "h1"
    assert spec.cutouts[0].on == ""                           # 没有第 9 个顶点：位置空着，数留着
    assert spec.cutouts[0].w.v == 300.0 and any("开在「V9」认不出" in f for f in got.flags)
    spec.cutouts.clear()
    assert draw.build(spec, STD).ok
    rv.rows(got.spec, STD)


def test_a_quad_always_has_four_sides_for_the_review_rows(monkeypatch):
    _answer(monkeypatch, {"seen": _seen(("n1", "830"), ("n2", "1060"), ("n3", "1350")),
                          "outline": {"kind": "quad", "sides": ["n1", "n2"], "diag": "n3"}})
    got = _read()
    o = got.spec.outline
    assert got.ok and got.spec.kind == "polygon" and [s.v for s in o.sides] == [830.0, 1060.0, None, None]
    assert o.diag.v == 1350.0
    assert [r.label for r in rv.rows(got.spec, STD) if r.path.startswith("outline.sides")] == \
        ["下边长", "右边长", "上边长", "左边长"]


def test_arc_glass_reads_its_height_and_the_bend_numbers_the_sketch_gives(monkeypatch):
    answer = {
        "seen": _seen(("n1", "1500"), ("n2", "R500"), ("n3", "90°"), ("n4", "80"), ("n5", "80"), ("n6", "12")),
        "outline": {"kind": "arc", "height": "n1",
                    "bend": {"radius": "n2", "angle": "n3", "straight_a": "n4", "straight_b": "n5", "thickness": "n6",
                             "chord": 707}},                   # 弦长直接写了数：不采用，由引擎照另外几样算
    }
    _answer(monkeypatch, answer)
    got = _read()
    spec = got.spec
    assert got.ok and spec.kind == "arc_straight" and spec.outline.kind == "rect" and rv.shape_of(spec) == "arc"
    assert spec.outline.width.v is None and spec.outline.height.v == 1500.0
    b = spec.bend
    assert (b.radius.v, b.angle.v, b.straight_a.v, b.straight_b.v, b.thickness.v, b.chord.v, b.arc_len.v) == \
        (500.0, 90.0, 80.0, 80.0, 12.0, None, None)
    assert (b.radius.src, b.radius.review, b.radius.ref) == ("sketch", True, "n2")
    assert any("弯的弦长：结构里直接写了数 707" in f for f in got.flags)
    assert draw.build(spec, STD).ok
    rows = rv.rows(spec, STD)
    assert rv.status(spec, STD).said == "还有 6 格待核。" and sum(1 for r in rows if r.review) == 6   # 每一格表上都有行
    for r in rows:
        if r.review:
            rv.confirm(spec, r.path)
    assert rv.status(spec, STD).can_draw


def test_a_section_sketch_is_kept_only_with_spec_lines_from_the_table(monkeypatch):
    answer = _rect(lites=[{"side": "inner", "text": "t2"}, {"side": "室外", "text": "t3"}], cavity=True, curved=True)
    answer["seen"] += _seen(("t2", "8白钢"), ("t3", "8镀膜钢"))
    _answer(monkeypatch, answer)
    spec = _read().spec
    assert [(x.side, x.text.v, x.text.src, x.text.review, x.text.ref) for x in spec.lites] == \
        [("inner", "8白钢", "sketch", True, "t2"), ("outer", "8镀膜钢", "sketch", True, "t3")]
    assert spec.cavity is True and spec.bend is not None and spec.kind == "rect"
    rows = {r.path: r for r in rv.rows(spec, STD)}
    assert rows["curved"].chosen == "1" and rows["cavity"].chosen == "1" and rows["lites[1].text"].review
    # 规格那行字没指到抄录表（直接写了字）：整个示意不收——图上没写的东西不许凭空多出来
    _answer(monkeypatch, _rect(lites=[{"side": "inner", "text": "8白钢"}], cavity=True, curved=True))
    got = _read()
    assert got.spec.lites == [] and got.spec.cavity is False and got.spec.bend is None
    assert any("分面示意里没有一片的规格" in f for f in got.flags)


@pytest.mark.parametrize("name", ["光板", "四边形", "顶点异形"])
def test_edges_and_corners_are_the_ones_the_review_window_offers(name):
    spec = fx.spec(name)
    shape = sr._Shape.of(spec.outline)                        # noqa: SLF001
    assert shape.own_edges == list(rv._own_edges(spec))       # noqa: SLF001
    assert shape.ref_edges == list(rv._edges(spec))           # noqa: SLF001
    assert shape.corners == list(rv._corners(spec))           # noqa: SLF001
    for on in shape.own_edges:
        assert shape.ends(on) == list(rv._ends(spec, on))     # noqa: SLF001


def test_a_hole_with_one_reference_gets_an_empty_second_one_to_fill(monkeypatch):
    answer = _rect()
    answer["holes"] = [{"dia": "n3", "at": [{"to": "R", "dist": "n4"}]},
                       {"id": "h1", "dia": "n3", "at": [{"to": "hole:h1", "dir": "右", "dist": "n6"},
                                                        {"to": "hole:nobody", "dir": "up", "dist": "n5"},
                                                        {"to": "T", "dist": "n5"}]},
                       {"shape": "rect", "w": "n7", "h": "n8", "dia": "n3"}]
    _answer(monkeypatch, answer)
    got = _read()
    one, two, three = got.spec.holes
    assert [(r.to, r.dist.v) for r in one.at] == [("R", 110.0), ("B", None)]
    assert one.id == "h1a" and two.id == "h1"                 # 模型起的名字先占着，没起名字的那个另起
    assert [(r.to, r.dir, r.dist.v) for r in two.at] == [("", "", 500.0), ("", "", 120.0)]   # 指着自己、指着没有的孔
    assert (three.shape, three.w.v, three.h.v, three.dia.v) == ("rect", 200.0, 120.0, None)   # 方孔不收孔径
    assert [r.to for r in three.at] == ["L", "B"]
    assert any("只用前两条" in f for f in got.flags)
    rv.rows(got.spec, STD)


def test_a_hole_positioned_from_another_hole_keeps_that_datum(monkeypatch):
    answer = _rect(cutouts=[])
    answer["seen"] += _seen(("n11", "900"))
    answer["holes"].append({"id": "h2", "dia": "n3", "at": [{"to": "L", "dist": "n4"},
                                                            {"to": "hole:H1", "dir": "up", "dist": "n11"}]})
    _answer(monkeypatch, answer)
    spec = _read().spec
    ref = spec.holes[1].at[1]
    assert (ref.to, ref.dir, ref.dist.v, ref.dist.ref) == ("hole:h1", "up", 900.0, "n11")   # 图上标的是孔距：不换算成离边
    assert draw.build(spec, STD).ok
    row = next(r for r in rv.rows(spec, STD) if r.path == "holes[1].at[1].dist")
    assert row.label == "离孔 1 往上" and row.value == "900"


# ---------------------------------------------------------------- 读两遍

def _second_model(monkeypatch, *names) -> None:
    monkeypatch.setattr(twice, "second_models", lambda *_a, **_k: list(names))


@pytest.mark.twice_pass
def test_two_reads_that_disagree_keep_the_first_and_note_the_other(monkeypatch):
    _second_model(monkeypatch, "第二个模型")
    other = _rect()
    other["seen"][1]["text"] = "2080"
    other["seen"][2]["text"] = "φ38"
    other["holes"][0]["at"].reverse()                         # 两条定位谁先谁后不算不一样
    other["holes"][0]["id"] = "k9"
    other["cutouts"][0]["inner_r"] = ""                       # 另一遍没读出的不算不一样
    calls = _answer(monkeypatch, _rect(), by_model={"第二个模型": other})
    got = _read()
    spec = got.spec
    h = spec.outline.height
    assert (h.v, h.other, h.review, h.ref) == (2000.0, "2080", True, "n2")
    assert (spec.holes[0].dia.v, spec.holes[0].dia.other) == (36.0, "38")
    others = {path: num.other for path, num in sr._nums(spec) if num.other}  # noqa: SLF001
    assert others == {"outline.height": "2080", "holes[0].dia": "38"}
    assert sorted(c["model"] for c in calls) == ["", "第二个模型"]
    assert any("两遍有 2 格读得不一样" in f and "outline.height：2000 对 2080" in f for f in got.flags)


@pytest.mark.twice_pass
def test_what_only_the_other_read_saw_is_noted_on_the_empty_cell(monkeypatch):
    _second_model(monkeypatch, "第二个模型")
    first = _rect()
    first["outline"]["height"] = ""
    first["holes"] = []
    calls = _answer(monkeypatch, first, by_model={"第二个模型": _rect()})
    got = _read()
    h = got.spec.outline.height
    assert (h.v, h.other, h.review) == (None, "2000", True)   # 值照旧空着，只记下另一遍读作多少
    assert got.spec.holes == [] and any("孔：第一遍 0 处、另一遍 1 处" in f for f in got.flags)
    assert len(calls) == 2


@pytest.mark.twice_pass
def test_a_second_read_that_fails_only_leaves_a_note(monkeypatch):
    _second_model(monkeypatch, "第二个模型")
    calls = _answer(monkeypatch, _rect(), by_model={"第二个模型": (None, llm_client.MODEL_NOT_ACTIVATED, False)},
                    second_thread=(None, "连不上模型服务", False))
    got = _read()
    assert got.ok and got.said == "" and got.spec.outline.width.v == 1200.0
    assert all(num.other == "" for _path, num in sr._nums(got.spec))  # noqa: SLF001
    assert any(f.startswith("另一遍没读成：") and "第二个模型" in f and "连不上模型服务" in f for f in got.flags)
    # 第二个模型没成，照第一遍的模型再读一遍（同转格式「跑两遍」的退路）；没开通的那个记下来不再撞
    assert [c["model"] for c in calls if c["second"]] == ["第二个模型", ""]
    assert "第二个模型" in twice._UNAVAILABLE                 # noqa: SLF001


@pytest.mark.twice_pass
def test_when_the_second_model_fails_the_first_model_reads_the_other_pass(monkeypatch):
    _second_model(monkeypatch, "第二个模型")
    _answer(monkeypatch, _rect(), by_model={"第二个模型": (None, sr.SAID_TRUNCATED, False)})
    got = _read()
    assert got.ok and all(num.other == "" for _path, num in sr._nums(got.spec))  # noqa: SLF001
    assert any("第二个模型没成" in f and "另一遍用的是第一遍的模型" in f for f in got.flags)
    assert "第二个模型" not in twice._UNAVAILABLE             # 截断是一时的，不记成用不了  # noqa: SLF001


@pytest.mark.twice_pass
def test_when_only_the_other_read_works_it_is_the_one_used(monkeypatch):
    _second_model(monkeypatch, "第二个模型")
    _answer(monkeypatch, (None, sr.SAID_NOT_JSON, False), by_model={"第二个模型": _rect()})
    got = _read()
    assert got.ok and got.said == "" and got.spec.outline.width.v == 1200.0
    assert any(f.startswith("第一遍没读成") for f in got.flags)


@pytest.mark.twice_pass
def test_no_second_model_or_the_switch_off_means_one_read(monkeypatch):
    _second_model(monkeypatch)                                # 没给第二个模型
    calls = _answer(monkeypatch, _rect())
    assert _read().ok and len(calls) == 1
    _second_model(monkeypatch, "第二个模型", "看图的模型")
    real = sr.load_params
    monkeypatch.setattr(sr, "load_params", lambda overrides=None: {**real(overrides), "twice": False})
    assert _read().ok and len(calls) == 2                     # 开关关着：给了也只读一遍


# ---------------------------------------------------------------- 确定性校验：只留线索

def test_the_checks_only_leave_notes_they_change_nothing(monkeypatch):
    answer = _rect(chains=[{"side": "B", "parts": ["n4", "n6", "n7"], "total": "n1"},      # 110 + 500 + 200 ≠ 1200
                           {"side": "T", "parts": ["n6", "n7", "n6"], "total": "n1"},      # 500 + 200 + 500 = 1200
                           {"side": "左", "parts": ["n6", "n6"], "total": "n10"},           # 加不平，总尺寸也不是高
                           {"side": "R", "parts": ["n6", "t1"], "total": "n2"}])           # 里面有一条不是数：不判
    answer["holes"][0]["at"][0]["dist"] = "n1"                # 孔离左边 1200：落在玻璃外面
    _answer(monkeypatch, answer)
    got = _read()
    assert got.ok and got.said == ""                          # 不挡路
    assert got.spec.holes[0].at[0].dist.v == 1200.0           # 不改数
    text = "\n".join(got.flags)
    assert "下边那一串分段尺寸 110 + 500 + 200 加起来是 810，图上的总尺寸写的是 1200" in text
    assert "左边那一串分段尺寸 500 + 500 加起来是 1000，图上的总尺寸写的是 75" in text
    assert "左边的总尺寸写的是 75，高读的是 2000" in text
    assert "上边" not in text and "右边" not in text
    assert "照读出来的参数画不了：第 1 个孔伸到玻璃外面了" in text
    assert [s.used for s in got.spec.seen if s.id == "n10"] == [False]    # 写进 chains 不算用上


def test_an_absurd_outline_size_is_noted(monkeypatch):
    answer = _rect(holes=[], cutouts=[])
    answer["seen"] += _seen(("n11", "12"))
    answer["outline"]["width"] = "n11"
    _answer(monkeypatch, answer)
    got = _read()
    assert got.ok and got.spec.outline.width.v == 12.0
    assert "宽读作 12，不在 50～20000 之间" in got.flags


# ---------------------------------------------------------------- 读不出不挡路

def _chat(monkeypatch, result=None, *, error=None, seen=None) -> None:
    def fake(messages, **kw):
        if seen is not None:
            seen.append((messages, kw))
        if kw.get("stream_cb") is not None:
            kw["stream_cb"]("{")
        if error is not None:
            raise error
        return result

    monkeypatch.setattr(llm_client, "chat", fake)


@pytest.mark.parametrize("result, said, stopped", [
    (ChatResult(content='{"seen": [{"id": "n1", "te', finish_reason="length"), sr.SAID_TRUNCATED, False),
    (ChatResult(content="这张图我看不清。", finish_reason="stop"), sr.SAID_NOT_JSON, False),
    (ChatResult(content='[{"id": "n1"}, {"id": "n2"}]', finish_reason="stop"), sr.SAID_NOT_JSON, False),
    (ChatResult(content="", finish_reason="stopped"), sr.SAID_STOPPED, True),
])
def test_truncated_not_json_and_stopped_each_say_their_own_reason(monkeypatch, result, said, stopped):
    _chat(monkeypatch, result)
    got = _read()
    assert not got.ok and got.said == said and got.stopped is stopped
    assert got.spec.model_dump() == BLANK
    assert sr.SAID_TRUNCATED != sr.SAID_NOT_JSON and "截断" in sr.SAID_TRUNCATED


def test_a_model_error_is_said_as_it_is(monkeypatch):
    _chat(monkeypatch, error=LlmError("连不上模型服务"))
    got = _read()
    assert not got.ok and got.said == "连不上模型服务。" and not got.stopped and got.spec.model_dump() == BLANK


def test_stop_pressed_while_reading_comes_back_as_stopped(monkeypatch):
    _answer(monkeypatch, _rect())
    got = _read(should_stop=lambda: True)
    assert got.stopped and not got.ok and got.said == sr.SAID_STOPPED and got.spec.model_dump() == BLANK


def test_the_call_is_a_streamed_vision_call_with_the_image_attached(monkeypatch):
    seen: list = []
    _chat(monkeypatch, ChatResult(content=json.dumps(_rect(), ensure_ascii=False), finish_reason="stop"), seen=seen)
    ticks: list[int] = []
    got = _read(progress=ticks.append)
    assert got.ok and got.spec.outline.width.v == 1200.0
    ((messages, kw),) = seen
    assert kw["use_vision"] is True and kw["json_mode"] is True and kw["stream_cb"] is not None
    assert kw["cfg"] is CFG and kw["model"] == "" and kw["temperature"] == 0.0
    assert [part["type"] for part in messages[-1]["content"]] == ["text", "image_url"]
    assert ticks == [1]                                       # 进度报的是已经收到多少字


def test_demo_mode_and_a_missing_vision_model_send_nothing():
    got = sr.read_sketch([PNG], STD)                          # conftest 把模型钉成演示模式
    assert not got.ok and got.said == "现在是演示模式，不调视觉模型。" and got.spec.model_dump() == BLANK
    for cfg, said in (({"vision": {}}, "视觉模型没有配置。"),
                      ({"vision": {"base_url": "https://dashscope.aliyuncs.com/x", "model": "m",
                                   "api_key": "TODO(plant)"}}, "视觉模型没有配密钥。")):
        got = sr.read_sketch([PNG], STD, cfg=cfg)
        assert not got.ok and got.said == said and not got.stopped   # 真去问了的话这里会是「没读成」


def test_images_come_as_bytes_or_paths_and_a_broken_one_says_so(monkeypatch, tmp_path):
    calls = _answer(monkeypatch, _rect())
    path = tmp_path / "手画草图.png"
    path.write_bytes(PNG)
    assert sr.read_sketch([str(path), PNG], STD, cfg=CFG).ok and len(calls[0]["uris"]) == 2
    assert sr.read_sketch([b"not an image"], STD, cfg=CFG).said == sr.SAID_BAD_IMAGE
    assert sr.read_sketch([str(tmp_path / "没有这份.png")], STD, cfg=CFG).said == sr.SAID_BAD_IMAGE
    assert sr.read_sketch([], STD, cfg=CFG).said == sr.SAID_NO_IMAGE
    assert len(calls) == 1


def test_it_never_raises_whatever_comes_back(monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("坏了")

    monkeypatch.setattr(sr, "_ask", boom)
    got = _read()
    assert not got.ok and got.said == sr.SAID_FAILED and got.spec.model_dump() == BLANK
    _answer(monkeypatch, {"seen": "乱写", "outline": [1, 2], "holes": {"a": 1}, "cutouts": [None, 3],
                          "corners": "x", "hardware": [[]], "frit": 5, "pair": "ab", "front": 7, "mark": 3,
                          "chains": [{"parts": "n1"}, 4]})
    got = _read()
    assert not got.ok and got.said == sr.SAID_NO_OUTLINE and got.spec.model_dump() == BLANK
    # 没有绘图标准也读得了外形（词表是空的）
    _answer(monkeypatch, _rect(hardware=[{"preset": "样例夹", "on": "TL"}]))
    got = sr.read_sketch([PNG], None, cfg=CFG)
    assert got.ok and got.spec.front.v == "" and got.spec.hardware[0].preset == ""


# ---------------------------------------------------------------- 配置、提示词

@pytest.mark.twice_pass
def test_code_defaults_equal_the_shipped_template():
    tpl = yaml.safe_load((ROOT / "config" / "dwg.example.yaml").read_text(encoding="utf-8"))
    assert tpl["redraw"] == sr.DEFAULTS
    assert sr.load_params({"twice": False, "min_size": "80", "nobody_reads_this": 1}) == \
        {**sr.DEFAULTS, "twice": False, "min_size": 80.0}


def test_the_prompt_file_is_generic_and_the_company_words_come_from_the_standard():
    text = (ROOT / "config" / sr.PROMPT_FILE).read_text(encoding="utf-8")
    for word in ("样例夹", "正面朝外", "甲片", "「记」"):
        assert word not in text                               # 一家的词不写进对每家通用的提示词
    prompt = sr._prompt(sr._vocab(STD))                       # noqa: SLF001
    assert prompt.startswith(text.strip()[:60]) and "只输出一个 JSON 对象" in prompt
    tail = prompt[len(text.strip()):]
    for piece in ("样例夹（门夹，开在角上）", "样例蝶（蝴蝶夹，开在边上）", "1. 正面朝外", "2. 正面朝里，（背面有釉）",
                  "第一片「甲片」，第二片「乙片」", "写着「记」这个字"):
        assert piece in tail
    bare = sr._prompt(sr._vocab(None))                        # noqa: SLF001
    assert "五金预设：没有" in bare and "朝向说明：没有" in bare and "两片的标签" not in bare


def test_the_fallback_prompt_asks_for_the_same_shape(monkeypatch):
    from bll import config

    monkeypatch.setattr(config, "load_prompt_text", lambda _name: ("", None))
    prompt = sr._prompt(sr._vocab(STD))                       # noqa: SLF001
    assert '"seen"' in prompt and '"outline"' in prompt and "只输出一个 JSON 对象" in prompt and "样例夹" in prompt


# ---------------------------------------------------------------- 弧边落在第几条边（2026-12-02 真跑照出来的）

def _arc_answer(edge: int, arc_len="n6") -> dict:
    """外接框 1400×1700、左上角往下 500 的四边形，上面那条斜边（第 3 条）是半径 3600 的弧，弧长约 1497。"""
    arc = {"edge": edge, "radius": "n4", "bulge": "out"}
    if arc_len:
        arc["arc_len"] = arc_len
    return {
        "seen": _seen(("n1", "1400"), ("n2", "1700"), ("n3", "500"), ("n4", "R3600"), ("n5", "1200"), ("n6", "1497")),
        "outline": {"kind": "points", "width": "n1", "height": "n2",
                    "points": [{"x": {"to": "L", "dist": "edge"}, "y": {"to": "B", "dist": "edge"}},
                               {"x": {"to": "R", "dist": "edge"}, "y": {"to": "B", "dist": "edge"}},
                               {"x": {"to": "R", "dist": "edge"}, "y": {"to": "T", "dist": "edge"}},
                               {"x": {"to": "L", "dist": "edge"}, "y": {"to": "T", "dist": "n3"}}],
                    "arcs": [arc]},
    }


def test_an_arc_put_on_the_wrong_edge_is_moved_to_the_one_its_written_length_fits(monkeypatch):
    """模型把弧放到了旁边那条边上（第 4 条，长 1200）：图上写的弧长 1497 只和第 3 条边对得上，程序照弧长挪过去、记一笔。"""
    _answer(monkeypatch, _arc_answer(4))
    got = _read()
    arc = got.spec.outline.arcs[0]
    assert got.ok and arc.edge == 3 and (arc.radius.v, arc.arc_len.v) == (3600.0, 1497.0)      # 只挪序号，数一个不动
    assert any("照半径 3600 与弧长 1497 核是第 3 条边" in f for f in got.flags)
    assert not any("按半径算出来的弧长" in f for f in got.flags)                # 挪对了，引擎那条对不上的话就没有了


def test_an_arc_on_the_right_edge_or_without_a_written_length_is_left_alone(monkeypatch):
    _answer(monkeypatch, _arc_answer(3))
    got = _read()
    assert got.spec.outline.arcs[0].edge == 3 and not any("已照弧长改" in f for f in got.flags)

    _answer(monkeypatch, _arc_answer(4, arc_len=""))           # 图上没写弧长：没得核，照模型写的（确认窗里人能改）
    got = _read()
    assert got.spec.outline.arcs[0].edge == 4 and not any("已照弧长改" in f for f in got.flags)


def test_an_arc_whose_written_length_fits_no_edge_or_two_edges_is_left_alone(monkeypatch):
    answer = _arc_answer(4)
    answer["seen"][-1]["text"] = "2222"                         # 哪条边都对不上
    _answer(monkeypatch, answer)
    assert _read().spec.outline.arcs[0].edge == 4

    square = {                                                  # 正方形：四条边一样长，弧长对得上的不止一条——不猜
        "seen": _seen(("n1", "1000"), ("n2", "1000"), ("n3", "R2000"), ("n4", "1011")),
        "outline": {"kind": "points", "width": "n1", "height": "n2",
                    "points": [{"x": {"to": "L", "dist": "edge"}, "y": {"to": "B", "dist": "edge"}},
                               {"x": {"to": "R", "dist": "edge"}, "y": {"to": "B", "dist": "edge"}},
                               {"x": {"to": "R", "dist": "edge"}, "y": {"to": "T", "dist": "edge"}},
                               {"x": {"to": "L", "dist": "edge"}, "y": {"to": "T", "dist": "edge"}}],
                    "arcs": [{"edge": 9, "radius": "n3", "bulge": "out", "arc_len": "n4"}]},
    }
    _answer(monkeypatch, square)
    got = _read()
    assert not any("已照弧长改" in f for f in got.flags)
