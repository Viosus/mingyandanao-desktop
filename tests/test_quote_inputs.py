"""报价输入的三条路（`bll/quote/inputs.py`，2026-10-21 独立报价功能）：粘贴的规格、图纸、订单料单。

最要紧的一条是**不猜**（铁律 3）：读不出的格子留 None、说是哪一行缺了什么；两个数对不上两个都不用。
其次是**宽在前、高在后**照写，不按大小换；孔 / 缺口 / 门夹读出来的原文还留在备注里（加价规则靠备注里的字判适用）。

图纸那一半用 ezdxf 现画的小 DXF 走真的 `open_drawing_full`；pieces 与 features 两份读法怎么并起来的那几支
（数量、尺寸对不上）用替身读法测，真画一张能同时让两边说不一样的图太绕。
"""

from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import ezdxf  # noqa: E402
import pytest  # noqa: E402

from bll.quote import inputs  # noqa: E402
from bll.quote.inputs import items_from_drawing, items_from_order, parse_pasted  # noqa: E402
from bll.quote_core import QuoteParams, Tables, build_ledger  # noqa: E402


# ================================================================ 粘贴

def _by_key(items):
    return {it.key: it for it in items}


def test_the_four_shapes_salespeople_paste():
    text = ("GL-01 6超白钢+12A+6LowE钢 1200×1800 20片\n"
            "6mm钢化 1200*1800*20\n"
            "8白玻钢化 900x2100 10块 打孔2个\n"
            "C1  5G+24A+6G  1500X2400  4\n")
    items, problems = parse_pasted(text)
    assert problems == []
    a, b, c, d = items
    assert (a.key, a.glass_no, a.config, a.width_mm, a.height_mm, a.qty) == (
        "P1", "GL-01", "6超白钢+12A+6LowE钢", Decimal(1200), Decimal(1800), 20)
    assert (b.glass_no, b.config, b.width_mm, b.height_mm, b.qty) == ("", "6mm钢化", Decimal(1200), Decimal(1800), 20)
    assert (c.config, c.width_mm, c.height_mm, c.qty, c.holes) == ("8白玻钢化", Decimal(900), Decimal(2100), 10, 2)
    assert c.remark == "打孔2个", "读出了孔数，原文仍留在备注里（加价规则按备注里的「打孔」判适用）"
    assert (d.glass_no, d.config, d.width_mm, d.height_mm, d.qty) == ("C1", "5G+24A+6G", Decimal(1500), Decimal(2400), 4)
    for it in items:
        assert isinstance(it.width_mm, Decimal) and isinstance(it.qty, int)
        assert it.notches is None and it.clamps is None, "没写的不当 0"
    assert a.remark == "" and a.holes is None


def test_sources_keys_and_status_say_where_each_cell_came_from():
    items, _ = parse_pasted("\n\nGL-01 6钢化 1200×1800 2片\n")
    (it,) = items
    assert it.key == "P3", "行号按原文算，空行也算一行（人好对着找）"
    assert (it.source.kind, it.source.ref, it.source.label) == ("paste", "paste#3", "粘贴第 3 行")
    assert it.status == {"glass_no": "原件", "config": "原件", "width": "原件", "height": "原件", "qty": "原件"}


def test_fullwidth_digits_and_chinese_separators():
    text = "ＧＬ－０２，６超白钢＋１２Ａ＋６ＬｏｗＥ钢，１２００×１８００，２０片；缺口１个、门夹２个"
    (it,), problems = parse_pasted(text)
    assert problems == []
    assert (it.glass_no, it.config, it.width_mm, it.height_mm, it.qty) == (
        "GL-02", "6超白钢+12A+6LowE钢", Decimal(1200), Decimal(1800), 20)
    assert (it.notches, it.clamps, it.holes) == (1, 2, None)
    assert it.remark == "缺口１个 门夹２个", "备注取原文（全角照留），不取换过半角的那份"
    (it2,), _ = parse_pasted("６钢化　１２００Ｘ１８００＊５")
    assert (it2.config, it2.width_mm, it2.height_mm, it2.qty) == ("6钢化", Decimal(1200), Decimal(1800), 5)
    (it3,), _ = parse_pasted("6钢化 1200＊1800 3块")
    assert (it3.width_mm, it3.height_mm, it3.qty) == (Decimal(1200), Decimal(1800), 3)


def test_width_first_is_kept_as_written_never_swapped():
    (it,), _ = parse_pasted("6钢化 2400×900 2片")
    assert (it.width_mm, it.height_mm) == (Decimal(2400), Decimal(900))


def test_headers_are_skipped_silently_but_other_wordy_lines_still_count():
    items, problems = parse_pasted("玻璃编号\t配置\t尺寸（mm）\t数量\n编号 规格 宽 高 片数 备注\n客户：张三\n")
    assert [it.key for it in items] == ["P3"], "表头不算一行规格；别的话照样是一行（不丢行）"
    assert items[0].remark == "客户 张三"
    assert problems == ["第 3 行没读出尺寸、玻璃配置、数量"]


def test_missing_cells_stay_none_and_are_named_by_line():
    items, problems = parse_pasted("GL-01 6钢化 1200×1800\n6钢化 20片\nGL-03 1200×1800 2片\n")
    a, b, c = items
    assert a.qty is None and "qty" not in a.status
    assert b.width_mm is None and b.height_mm is None and b.qty == 20
    assert c.config == "" and c.glass_no == "GL-03"
    assert problems == ["第 1 行没读出数量", "第 2 行没读出尺寸", "第 3 行没读出玻璃配置"]


def test_a_config_without_thickness_is_not_a_config():
    (it,), problems = parse_pasted("钢化玻璃 1200×1800 2片")
    assert it.config == "" and it.remark == "钢化玻璃"
    assert problems == ["第 1 行没读出玻璃配置（「钢化玻璃」里没写厚度）"]


def test_two_different_quantities_are_not_guessed():
    (it,), problems = parse_pasted("6钢化 1200×1800 20片 30块")
    assert it.qty is None
    assert problems == ["第 1 行没读出数量（数量写了 20、30 几个不一样的数）"]
    assert it.remark == "20片 30块", "没采用的数量原文留在备注里"


def test_two_different_hole_counts_are_not_guessed():
    (it,), problems = parse_pasted("6钢化 1200×1800 2片 打孔2个 3孔")
    assert it.holes is None and "holes" not in it.status
    assert problems == ["第 1 行孔数写了 2、3 几个不一样的数，没取"]


def test_lone_integers_only_count_when_unambiguous_and_trailing():
    (a,), pa = parse_pasted("6钢化 1200 1800")
    assert (a.width_mm, a.qty) == (None, None)
    assert pa == ["第 1 行没读出尺寸、数量（1200、1800 分不清哪个是数量）"]
    (b,), pb = parse_pasted("1 GL-01 6钢化 1200×1800 20")
    assert b.qty == 20 and pb == []
    assert b.glass_no == "" and b.remark == "1 GL-01", "编号只认行首那一段；序号在前时不硬认"
    (c,), pc = parse_pasted("6钢化 1200×1800 4 异形")
    assert c.qty is None and c.remark == "4 异形" and pc == ["第 1 行没读出数量"], "单独的数不在最后一段就不当数量"


def test_third_number_with_mm_is_a_thickness_not_a_quantity():
    (it,), problems = parse_pasted("6钢化 1200×1800×6mm")
    assert (it.width_mm, it.height_mm, it.qty) == (Decimal(1200), Decimal(1800), None)
    assert any("没读出数量" in p for p in problems)


def test_a_second_size_is_not_used_and_is_said():
    (it,), problems = parse_pasted("6钢化 1200×1800 2片 内切 900×600")
    assert (it.width_mm, it.height_mm) == (Decimal(1200), Decimal(1800))
    assert "900×600" in it.remark
    assert problems == ["第 1 行另有一个尺寸「900×600」，用的是第一个，这一个留在备注里"]


def test_a_layer_inside_the_config_is_not_mistaken_for_the_size():
    (it,), problems = parse_pasted("6+2×1.52PVB+6 1200×1800 3片")
    assert problems == []
    assert (it.config, it.width_mm, it.height_mm, it.qty) == ("6+2×1.52PVB+6", Decimal(1200), Decimal(1800), 3)


def test_other_shapes_codes_and_counts():
    items, problems = parse_pasted(
        "BL-503 6+1.52PVB+6 1736×4653.8 3孔2夹 2块 异形\n"
        "1#-01 6mm 钢化 宽1200 高1800 数量5\n"
        "py-7A 10钢化 1230x3430 1片 钻孔3 2个缺口\n"
        "8超白 + 12A + 8超白 1000×1000 1樘\n")
    assert problems == []
    a, b, c, d = items
    assert (a.glass_no, a.width_mm, a.height_mm, a.qty, a.holes, a.clamps) == (
        "BL-503", Decimal(1736), Decimal("4653.8"), 2, 3, 2)
    assert a.remark == "3孔2夹 异形"
    assert (b.glass_no, b.config, b.width_mm, b.height_mm, b.qty) == ("1#-01", "6mm 钢化", Decimal(1200), Decimal(1800), 5)
    assert (c.glass_no, c.holes, c.notches) == ("py-7A", 3, 2)
    assert (d.config, d.qty) == ("8超白 + 12A + 8超白", 1)


def test_holes_are_not_read_from_a_diameter():
    (it,), _ = parse_pasted("6钢化 1200×1800 2片 开孔直径20mm")
    assert it.holes is None and it.remark == "开孔直径20mm"


def test_two_config_like_runs_are_not_picked_between():
    (it,), problems = parse_pasted("6钢化，1200×1800，2片，8超白")
    assert it.config == ""
    assert problems == ["第 1 行没读出玻璃配置（有 2 段都像配置：「6钢化」「8超白」）"]


def test_empty_text():
    assert parse_pasted("") == ([], [])
    assert parse_pasted(None) == ([], [])
    assert parse_pasted("\n   \n\t\n") == ([], [])


def test_pasted_items_go_straight_into_the_quote_core():
    items, _ = parse_pasted("GL-01 6钢化 1200×1800 2片\n6钢化 1200×1800\n")
    ledger, _steps = build_ledger(items, Tables(), QuoteParams())
    assert ledger.total is None, "缺数量的那一行算不出，合计也不给"


# ================================================================ 图纸：真画一张小 DXF

def _rect_lines(msp, x, y, w, h):
    for a, b in (((x, y), (x + w, y)), ((x + w, y), (x + w, y + h)), ((x + w, y + h), (x, y + h)), ((x, y + h), (x, y))):
        msp.add_line(a, b)


def _door_piece(msp, x, y, w, h, *, label, qty, clamps=("tl", "bl"), holes=()):
    """同 test_dwg_features 那种画法：LINE 画边、角上一条 R80 弧接成门夹缺口、缺口里一条小弧一个圆。"""
    r = 80.0
    corners = {"bl": (x, y), "br": (x + w, y), "tl": (x, y + h), "tr": (x + w, y + h)}
    cut = {k: (k in clamps) for k in corners}
    msp.add_line((x + (r if cut["bl"] else 0), y), (x + w - (r if cut["br"] else 0), y))
    msp.add_line((x + w, y + (r if cut["br"] else 0)), (x + w, y + h - (r if cut["tr"] else 0)))
    msp.add_line((x + w - (r if cut["tr"] else 0), y + h), (x + (r if cut["tl"] else 0), y + h))
    msp.add_line((x, y + h - (r if cut["tl"] else 0)), (x, y + (r if cut["bl"] else 0)))
    angles = {"bl": (0, 90), "br": (90, 180), "tl": (270, 360), "tr": (180, 270)}
    for k in clamps:
        cx, cy = corners[k]
        msp.add_arc((cx, cy), r, *angles[k])
        sx = 1 if k in ("bl", "tl") else -1
        sy = 1 if k in ("bl", "br") else -1
        msp.add_arc((cx + sx * 30, cy + sy * 30), 55.0, 0, 90)
        msp.add_circle((cx + sx * 45, cy + sy * 45), 10.0)
    for hx, hy in holes:
        msp.add_circle((x + hx, y + hy), 6.0)
    msp.add_mtext(label).set_location((x + w / 2, y + h / 2))
    msp.add_text(qty, dxfattribs={"height": 60}).set_placement((x + w / 2, y + h / 2 - 150))


CONFIG = "8超白+1.52PVB+8超白钢化夹层"


def _drawing(tmp_path) -> Path:
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    # BL-101：散线围成的矩形，pieces 认得（编号像），数量是数出来的 1 处；features 读到轮廓里写着「2块」与两个孔
    _rect_lines(msp, 0, 0, 1200, 1800)
    msp.add_text("BL-101", dxfattribs={"height": 80}).set_placement((600, 900))
    msp.add_text("2块", dxfattribs={"height": 60}).set_placement((600, 700))
    msp.add_circle((100, 100), 6.0)
    msp.add_circle((1100, 100), 6.0)
    # py-7A：带门夹（圆弧）的轮廓，pieces 认不得这种编号，只有 features 读到
    _door_piece(msp, 3000, 0, 1230, 3430, label="py-7A", qty="1块", holes=((1180, 500), (1180, 1715), (1180, 2930)))
    # B-XY-01：闭合多段线画的异形（五边形），只有 pieces 读到
    msp.add_lwpolyline([(6000, 0), (9000, 0), (9000, 2000), (7500, 2500), (6000, 2000)], close=True)
    msp.add_text("B-XY-01", dxfattribs={"height": 100}).set_placement((7500, 1000))
    # 没写编号的闭合轮廓：不成行
    _rect_lines(msp, 20000, 0, 500, 500)
    # BL-105：块属性件，画了两次
    blk = doc.blocks.new(name="PIECE_B")
    blk.add_lwpolyline([(0, 0), (1971, 0), (1971, 4653.8), (0, 4653.8)], close=True)
    for tag in ("BH", "BZ"):
        blk.add_attdef(tag, insert=(100, 100), height=100)
    for x in (12000, 15000):
        ins = msp.add_blockref("PIECE_B", (x, 0))
        ins.add_auto_attribs({"BH": "BL-105", "BZ": CONFIG})
    path = tmp_path / "门窗.dxf"
    doc.saveas(path)
    return path


def test_a_real_dxf_joins_pieces_and_features(tmp_path):
    items, problems = items_from_drawing(_drawing(tmp_path))
    by = {it.glass_no: it for it in items}
    assert set(by) == {"BL-101", "BL-105", "B-XY-01", "py-7A"}
    assert sorted(it.key for it in items) == ["D1", "D2", "D3", "D4"]

    one = by["BL-101"]
    assert (one.width_mm, one.height_mm, one.qty, one.holes, one.clamps) == (Decimal(1200), Decimal(1800), 2, 2, 0), \
        "数量取轮廓里写着的「2块」（编号清单只是数出来画了 1 处），孔取 features 数的"
    assert one.status["holes"] == "图纸" and one.status["qty"] == "图纸" and one.status["width"] == "图纸"
    assert "打孔2个" in one.remark
    assert (one.source.kind, one.source.ref, one.source.label) == ("drawing", "门窗.dxf#BL-101", "图纸「门窗.dxf」BL-101")

    seven = by["py-7A"]
    assert (seven.width_mm, seven.height_mm, seven.qty, seven.holes, seven.clamps) == (
        Decimal(1230), Decimal(3430), 1, 3, 2)
    assert "门夹2个" in seven.remark and "打孔3个" in seven.remark

    odd = by["B-XY-01"]
    assert (odd.width_mm, odd.height_mm) == (Decimal(3000), Decimal(2500))
    assert "外接矩形（异形）" in odd.remark, "备注里带「异形」，按异形加价的规则才认得出"
    assert odd.holes is None and odd.clamps is None, "features 没读到这一片：孔数门夹数不知道，不当 0"

    block = by["BL-105"]
    assert (block.config, block.qty, block.width_mm, block.height_mm) == (CONFIG, 2, Decimal(1971), Decimal("4653.8"))
    assert block.status["config"] == "图纸"

    assert any(p.startswith("图纸「门窗.dxf」B-XY-01：") and "异形" in p for p in problems)
    assert any(p.startswith("图纸「门窗.dxf」BL-101：") and "没读出玻璃配置" in p for p in problems)
    assert "图纸「门窗.dxf」上还有 1 个没写编号的闭合轮廓，没列进报价" in problems
    assert not any("BL-105" in p for p in problems), "块属性件读全了，不用说什么"


def test_an_empty_drawing_says_nothing_was_read(tmp_path):
    doc = ezdxf.new(setup=True)
    doc.modelspace().add_text("说明：按图施工", dxfattribs={"height": 100})
    path = tmp_path / "空.dxf"
    doc.saveas(path)
    items, problems = items_from_drawing(path)
    assert items == []
    assert problems and problems[0].startswith("图纸「空.dxf」上没读出玻璃")


def test_a_missing_file_says_so(tmp_path):
    items, problems = items_from_drawing(tmp_path / "没有.dxf")
    assert items == [] and problems == ["图纸「没有.dxf」读不出来：找不到文件：没有.dxf"]


# ================================================================ 图纸：两份读法怎么并（替身）

def _piece(no, **kw):
    base = dict(glass_no=no, qty=1, width=None, height=None, size_from="", config="", drawing_no="", note="",
                flags=[], method="outline")
    base.update(kw)
    return SimpleNamespace(**base)


def _fig(no, **kw):
    base = dict(glass_no=no, drawing_no="", qty=None, width=None, height=None, holes=0, hole_dias=[], clamps=0,
                texts=[], flags=[])
    base.update(kw)
    return SimpleNamespace(**base)


def _fake(monkeypatch, tmp_path, *, pieces=(), labels=(), figures=(), others=(), config_texts=(), unreadable=(),
          fflags=(), features=True, name="图.dxf", dxf_path=None, note=""):
    path = tmp_path / name
    path.write_bytes(b"0\nEOF\n")
    px = SimpleNamespace(pieces=list(pieces), labels_only=list(labels), others=list(others),
                         config_texts=list(config_texts), unreadable=list(unreadable), note=note)
    fx = SimpleNamespace(figures=list(figures), flags=list(fflags)) if features else None
    read = SimpleNamespace(doc=object(), dxf_path=str(dxf_path or path), why="", pieces=px, features=fx)
    from bll.dwg import service
    monkeypatch.setattr(service, "open_drawing_full", lambda p, **_k: read)
    return path


def test_quantities_that_disagree_are_left_empty(monkeypatch, tmp_path):
    path = _fake(monkeypatch, tmp_path, pieces=[
        _piece("BL-1", qty=3, width=1000.0, height=2000.0, config="6钢化"),
        _piece("BL-2", qty=2, width=1000.0, height=2000.0, config="6钢化", method="block"),
        _piece("BL-3", qty=1, width=1000.0, height=2000.0, config="6钢化"),
    ], figures=[_fig("BL-1", qty=2, width=1000.0, height=2000.0), _fig("BL-2", qty=3, width=1000.0, height=2000.0),
                _fig("bl－3", qty=4, width=1000.0, height=2000.0)])
    items, problems = items_from_drawing(path)
    by = {it.glass_no: it for it in items}
    assert by["BL-1"].qty is None and by["BL-2"].qty is None
    assert by["BL-3"].qty == 4, "编号归一（大小写、全角短横）后对上；数出来的 1 处让位给轮廓里写着的块数"
    assert "图纸「图.dxf」BL-1：数量对不上：编号清单是 3 片，轮廓里写着 2 块" in problems
    assert "图纸「图.dxf」BL-2：数量对不上：编号清单是 2 片，轮廓里写着 3 块" in problems
    assert len(items) == 3, "对上的轮廓不再单成一行"


def test_sizes_that_disagree_are_left_empty_unless_the_outline_followed_a_dimension(monkeypatch, tmp_path):
    path = _fake(monkeypatch, tmp_path, pieces=[
        _piece("A-01", width=1200.0, height=1800.0, config="6钢化"),
        _piece("A-02", width=840.0, height=3590.0, config="6钢化"),
        _piece("A-03", width=None, height=None, config="6钢化",
               flags=["图上把这个编号画成了 2 种尺寸：1654×2000 / 1654.3×2000，宽高列留空"]),
        _piece("A-04", width=1200.0, height=1800.0, config="6钢化"),
    ], figures=[
        _fig("A-01", qty=1, width=1300.0, height=1800.0),
        _fig("A-02", qty=1, width=840.0, height=3553.0, flags=["高按标注 3553（轮廓量出来 3590）"]),
        _fig("A-03", qty=1, width=1654.0, height=2000.0),
        _fig("A-04", qty=1, width=1200.4, height=1800.0),
    ])
    items, problems = items_from_drawing(path)
    by = {it.glass_no: it for it in items}
    assert by["A-01"].width_mm is None and by["A-01"].height_mm is None
    assert "图纸「图.dxf」A-01：尺寸对不上：编号清单是 1200×1800，轮廓量出来是 1300×1800" in problems
    assert (by["A-02"].width_mm, by["A-02"].height_mm) == (Decimal(840), Decimal(3553)), "人写明的标注压过量出来的"
    assert by["A-03"].width_mm is None, "pieces 自己说了画成两种尺寸，不拿轮廓的数去填"
    a3 = [p for p in problems if "A-03" in p][0]
    assert "没读出尺寸" not in a3 and "宽高列留空" in a3, "已经说了留空，不再重复一句没读出尺寸"
    assert (by["A-04"].width_mm, by["A-04"].height_mm) == (Decimal(1200), Decimal(1800)), "差不到 1mm 算一样"
    assert not any("A-04" in p for p in problems)


def test_several_outlines_of_one_number_must_agree_on_holes(monkeypatch, tmp_path):
    path = _fake(monkeypatch, tmp_path, figures=[
        _fig("py-1", qty=1, width=1000.0, height=2000.0, holes=2),
        _fig("py-1", qty=1, width=1000.0, height=2000.0, holes=3, clamps=1),
        _fig("py-2", qty=None, width=900.0, height=2100.0, holes=0, texts=["开孔直径20mm"], drawing_no="4"),
        _fig("", qty=1, width=500.0, height=500.0),
    ])
    items, problems = items_from_drawing(path)
    by = {it.glass_no: it for it in items}
    one = by["py-1"]
    assert one.holes is None and one.clamps is None and one.qty == 2
    assert any("py-1" in p and "孔数不一样（2、3）" in p and "门夹数不一样（0、1）" in p for p in problems)
    two = by["py-2"]
    assert two.qty is None and two.holes == 0 and two.status["holes"] == "图纸"
    assert "图4" in two.remark and "开孔直径20mm" in two.remark
    assert "图纸「图.dxf」py-2：没读出数量、玻璃配置" in problems, "轮廓里没写块数就不按 1 片算"
    assert "图纸「图.dxf」上还有 1 个没写编号的闭合轮廓，没列进报价" in problems


def test_an_inconsistent_config_is_not_picked_and_drawing_level_notes_are_passed_on(monkeypatch, tmp_path):
    path = _fake(monkeypatch, tmp_path, pieces=[
        _piece("BL-9", qty=2, width=1000.0, height=2000.0, config="6钢化 / 8钢化", method="block",
               flags=["同一个编号的 2 处配置写得不一样：6钢化 / 8钢化"]),
        _piece("BL-8", qty=1, width=1000.0, height=2000.0, config="钢化玻璃"),
    ], labels=[_piece("BL-7", qty=3, method="label", flags=["图上只有编号文字，没找到围着它的闭合轮廓，尺寸读不出"])],
        others=[_piece("120X60X4方钢")], config_texts=["玻璃配置为6+12A+6"], unreadable=["Model：图上有 9 万条散线"],
        features=False)
    items, problems = items_from_drawing(path)
    by = {it.glass_no: it for it in items}
    assert by["BL-9"].config == "" and by["BL-9"].qty == 2
    assert by["BL-8"].config == "钢化玻璃"
    assert by["BL-7"].width_mm is None and by["BL-7"].qty == 3
    assert any(p.startswith("图纸「图.dxf」BL-9：没读出玻璃配置") and "写得不一样" in p for p in problems)
    assert "图纸「图.dxf」BL-8：配置「钢化玻璃」读不出厚度" in problems
    assert any(p.startswith("图纸「图.dxf」BL-7：没读出玻璃配置；图上只有编号文字") for p in problems)
    assert "图纸「图.dxf」上有 1 种带编号的构件不像玻璃编号（型材之类），没列进报价" in problems
    assert "图纸「图.dxf」上写着配置「玻璃配置为6+12A+6」，没归到具体哪一片" in problems
    assert "图纸「图.dxf」：Model：图上有 9 万条散线" in problems
    assert "图纸「图.dxf」上的孔与门夹没数成，孔数、门夹数空着" in problems


def test_dwg_that_cannot_be_converted_returns_the_reason_once(monkeypatch, tmp_path):
    from bll.dwg import service
    path = tmp_path / "加工图.dwg"
    path.write_bytes(b"AC1032" + b"\0" * 64)
    read = SimpleNamespace(doc=None, dxf_path="", why="本机还没有可用的 CAD 通道。", pieces=None, features=None)
    monkeypatch.setattr(service, "open_drawing_full", lambda p, **_k: read)
    monkeypatch.setattr(service, "channel_hint", lambda: "本机还没有可用的 CAD 通道。")
    assert items_from_drawing(path) == ([], ["图纸「加工图.dwg」读不出来：本机还没有可用的 CAD 通道。"])
    read.why = "转出来的 DXF 不完整（文件没有结尾），转换可能中途失败了。"
    monkeypatch.setattr(service, "channel_hint", lambda: "转换器本身是通的，不是通道没配，是这份图纸它转不出来。")
    assert items_from_drawing(path) == ([], [
        "图纸「加工图.dwg」读不出来：转出来的 DXF 不完整（文件没有结尾），转换可能中途失败了。"
        "转换器本身是通的，不是通道没配，是这份图纸它转不出来。"])


def test_a_reader_that_raises_is_said_in_plain_words(monkeypatch, tmp_path):
    from bll.dwg import service
    path = tmp_path / "坏.dxf"
    path.write_bytes(b"x")

    def boom(_p, **_k):
        raise PermissionError(13, "Permission denied")
    monkeypatch.setattr(service, "open_drawing_full", boom)
    items, problems = items_from_drawing(path)
    assert items == [] and len(problems) == 1
    assert problems[0].startswith("图纸「坏.dxf」读不出来：") and "Errno" not in problems[0]


def test_converter_notes_are_passed_on(monkeypatch, tmp_path):
    from bll.dwg import service
    path = _fake(monkeypatch, tmp_path, name="加工图.dwg", dxf_path=tmp_path / "cache.dxf",
                 pieces=[_piece("BL-1", width=1000.0, height=2000.0, config="6钢化", qty=1)])
    monkeypatch.setattr(service, "conversion_notes", lambda _p: ["转换器报告：这份图里有 9 处实体转换失败（面域）"])
    items, problems = items_from_drawing(path)
    assert len(items) == 1 and problems == ["图纸「加工图.dwg」：转换器报告：这份图里有 9 处实体转换失败（面域）"]


# ================================================================ 订单料单

@pytest.fixture
def conn(tmp_path):
    from bll.store import db as db_mod
    c = db_mod.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


def test_items_from_order_marks_every_read_cell_as_original(conn):
    oid = int(conn.execute("INSERT INTO orders(order_no, customer) VALUES('JX260801001', '冠鲁')").lastrowid)
    ids = []
    for has_price in (1, 0):        # 同一批的带价版与分单：只留一份
        ml = int(conn.execute("INSERT INTO material_lists(order_id, has_price) VALUES(?, ?)",
                              (oid, has_price)).lastrowid)
        ids.append(ml)
        conn.execute("INSERT INTO material_lines(material_list_id, seq, glass_no, product_config, width_mm, height_mm, qty)"
                     " VALUES(?, 1, 'BL-1', '6钢化', 1000, 2000, 2)", (ml,))
        conn.execute("INSERT INTO material_lines(material_list_id, seq, glass_no, product_config, width_mm, height_mm, qty)"
                     " VALUES(?, 2, 'BL-2', '6钢化', NULL, 2000, NULL)", (ml,))
    conn.commit()
    items = items_from_order(conn, oid)
    assert [it.glass_no for it in items] == ["BL-1", "BL-2"]
    a, b = items
    assert a.status == {"glass_no": "原件", "config": "原件", "width": "原件", "height": "原件", "qty": "原件"}
    assert b.width_mm is None and b.qty is None and b.status == {"glass_no": "原件", "config": "原件", "height": "原件"}
    assert a.source.kind == "material_line" and a.source.label == "料单第 1 行"
    assert a.material_line_id is not None


def test_module_has_no_qt():
    src = Path(inputs.__file__).read_text(encoding="utf-8")
    assert "PySide" not in src and "from ui" not in src and "import ui" not in src
