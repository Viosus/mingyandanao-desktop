"""AI 收件箱读图纸（2026-10-28 用户「系统性检查pdf的读取问题。确认ai收件箱里面也能正确读取。以及排查dwg格式里面的异形玻璃读取」）。

查出来收件箱这一侧三处：
1. 程序整理的清单原先只认 DWG 料单那一种表头（「玻璃编号 | 数量 | 宽 | 高 | 玻璃配置」前五格逐字相同）——矢量图纸 PDF 那张
   （「玻璃编号 | 数量 | **高 | 宽** | 形状 | …」）与数孔与门夹那张一行都读不出，整份交给模型重抄；现在按表头的名字认列；
2. 矢量图纸 PDF 上描出来的尺寸数字收件箱从不认（整理页认），高宽一格都没有；现在同整理页一样认，视觉模型这一次用不上就算一时没成、不存；
3. 程序判出来的异形、孔与门夹不交给「是否异形」「钻铣」——现在交（只算可推断，图纸的口径）。
零模型（读文件那几条用假模型）。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bll.ai import availability, llm_client  # noqa: E402
from bll.ai.llm_client import ChatResult  # noqa: E402
from bll.dwg.features import FeatureIndex, Figure  # noqa: E402
from bll.dwg.pieces import Piece, PieceIndex  # noqa: E402
from bll.formats.content import Content  # noqa: E402
from bll.formats.drawing_sheets import digest_lines  # noqa: E402
from bll.inbox import ai_read, checklist  # noqa: E402
from bll.inbox.config import inbox_settings  # noqa: E402


def _pdf_outline() -> FeatureIndex:
    return FeatureIndex(counted=False, figures=[
        Figure(glass_no="B-1", qty=1, width=1283.0, height=6890.0, shape="异形"),
        Figure(glass_no="N-1", qty=4, width=1430.0, height=5070.0, shape="矩形"),
        Figure(glass_no="N-1", qty=2, width=926.0, height=3332.0, shape="矩形")])


def _sizes(got: list) -> list:
    return [(g["no"], g["value"], g.get("qty"), g.get("name")) for g in got if g["key"] == "sizes"]


def test_the_pdf_outline_list_is_read_by_its_column_names():
    """PDF 那张清单「高」在「宽」前面：值照旧写「宽×高」；同一张清单里同一个编号的两行（两种尺寸）照留两行。"""
    text = "\n".join(_pdf_outline().digest_lines()) + "\n\n【第 1 页】\nHS8+1.9pvb+HS8"
    got = ai_read.drawing_items(text)
    assert _sizes(got) == [("B-1", "1283×6890", "1", None), ("N-1", "1430×5070", "4", None),
                           ("N-1", "926×3332", "2", None)]
    shape = [g for g in got if g["key"] == "shape"]
    assert len(shape) == 1 and shape[0]["value"] == "是（附图纸）" and shape[0]["quote"].startswith("B-1")
    assert all(g["program"] for g in got)


def test_no_shape_item_when_every_piece_is_a_rectangle():
    fx = FeatureIndex(counted=False, figures=[Figure(glass_no="N-1", qty=1, width=1000.0, height=2000.0, shape="矩形")])
    got = ai_read.drawing_items("\n".join(fx.digest_lines()))
    assert [g["key"] for g in got] == ["sizes"]                 # 全是矩形：不交「否」（图上未必是这一单的全部）


def test_the_dwg_lists_merge_by_number_and_counted_holes_answer_cnc():
    """DWG：料单清单在前、数孔与门夹那张在后；同一个编号只算一行，前面缺的宽高拿后面补；数出了孔交「钻铣：是」。"""
    idx = PieceIndex(pieces=[Piece(glass_no="py-1", qty=2, width=None, height=None, config="10钢")], note="整理出 1 种")
    fx = FeatureIndex(figures=[Figure(glass_no="py-1", qty=2, width=1330.0, height=3800.0, holes=4, shape="矩形"),
                               Figure(glass_no="py-2", qty=1, width=1300.0, height=3815.0, shape="矩形")])
    text = "\n".join(digest_lines(SimpleNamespace(pieces=idx, sheets=None, features=fx)))
    got = ai_read.drawing_items(text)
    assert _sizes(got) == [("py-1", "1330×3800", "2", "10钢"), ("py-2", "1300×3815", "1", None)]
    assert [g["value"] for g in got if g["key"] == "cnc"] == ["是（附图纸）"]
    assert not [g for g in got if g["key"] == "shape"]


def test_the_pieces_odd_shape_flag_counts_too():
    idx = PieceIndex(pieces=[Piece(glass_no="YPBL-001", qty=1, width=2320.0, height=1192.0, config="",
                                   flags=["轮廓不是正放的矩形（异形），给的是外接矩形的宽高"])], note="")
    got = ai_read.drawing_items("\n".join(digest_lines(SimpleNamespace(pieces=idx, sheets=None))))
    assert [g["value"] for g in got if g["key"] == "shape"] == ["是（附图纸）"]


class _FakeModel:
    def __init__(self, items):
        self.items = items
        self.prompts: list[str] = []

    def __call__(self, messages, **kw):
        self.prompts.append(messages[-1]["content"])
        return ChatResult(content=json.dumps({"items": self.items}, ensure_ascii=False), finish_reason="stop")


def _read(monkeypatch, text, fake, specs=None):
    monkeypatch.setattr(ai_read, "_source_full", lambda *a, **k: (text, False, "", False, ai_read.ORIGIN_DRAWING, ""))
    monkeypatch.setattr(llm_client, "chat", fake)
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    specs = specs if specs is not None else checklist.load_specs(inbox_settings())
    data = SimpleNamespace(files=[], contracts=[], lists=[], sheets=[], lines=[], task_lines=[])
    return ai_read.read_one(None, data, {"id": 1}, specs, inbox_settings())


def test_a_pdf_drawing_still_asks_the_model_for_the_product_but_not_for_sizes_or_shape(monkeypatch):
    """PDF 那张清单没有配置那一列：「产品明细」照旧交给模型从图上的文字读（原先两项一起不问，产品配置就没了）。"""
    text = "\n".join(_pdf_outline().digest_lines()) + "\n\n【第 1 页】\nHS8+1.9pvb+HS8高透+16A+TP15"
    fake = _FakeModel([{"key": "product_detail", "value": "HS8+1.9pvb+HS8高透+16A+TP15",
                        "quote": "HS8+1.9pvb+HS8高透+16A+TP15"}])
    facts = _read(monkeypatch, text, fake)
    assert facts.ok
    prompt = fake.prompts[0]
    assert "- product_detail｜" in prompt and "- sizes｜" not in prompt and "- shape｜" not in prompt
    keys = [it["key"] for it in facts.items]
    assert keys.count("sizes") == 3 and keys.count("shape") == 1 and "product_detail" in keys


def test_glass_numbers_handed_back_as_products_are_not_products(monkeypatch):
    """2026-11-16 真模型读一张没写逐片配置的异形图：flash 把程序已经读出的六个玻璃编号交成了六种「产品明细」，
    页签上多出六行「宽高未提供」。编号不是产品；真写着配置的那一条照收。"""
    text = "\n".join(_pdf_outline().digest_lines()) + "\n\n【第 1 页】\nB-1\nN-1\n玻璃配置：8mm超白钢化玻璃"
    nos = [it["no"] for it in ai_read.drawing_items(text) if it.get("no")]
    assert len(nos) >= 2
    fake = _FakeModel([{"key": "product_detail", "value": nos[0], "quote": nos[0]},
                       {"key": "product_detail", "value": nos[1].lower(), "quote": nos[1]},
                       {"key": "product_detail", "value": "8mm超白钢化玻璃", "quote": "玻璃配置：8mm超白钢化玻璃"}])
    facts = _read(monkeypatch, text, fake)
    got = [it["value"] for it in facts.items if it["key"] == "product_detail"]
    assert got == ["8mm超白钢化玻璃"], got


def test_a_stopped_shape_item_gets_no_program_answer(monkeypatch):
    text = "\n".join(_pdf_outline().digest_lines())
    specs = [s for s in checklist.load_specs(inbox_settings()) if s.key != "shape"]
    facts = _read(monkeypatch, text, _FakeModel([]), specs=specs)
    assert "shape" not in [it["key"] for it in facts.items]


def test_unread_drawing_dims_are_a_passing_failure_not_stored():
    fx = FeatureIndex(counted=False, figures=[Figure(glass_no="B-1", qty=1, shape="异形")],
                      dims_unread=12, dims_why="视觉模型用不上")
    got = Content(text="\n".join(fx.digest_lines()))
    got.features = fx
    text, transcribed, why, transient, origin = ai_read._drawing_source(got, SimpleNamespace(kind="pdf_vector"), True)  # noqa: SLF001
    assert (text, transcribed, transient, origin) == ("", False, True, "")
    assert why == "图上的尺寸这一次没认出来：视觉模型用不上"
    fx.dims_unread = 0
    text, *_rest, origin = ai_read._drawing_source(got, SimpleNamespace(kind="pdf_vector"), True)  # noqa: SLF001
    assert text and origin == ai_read.ORIGIN_DRAWING


def test_drawings_read_with_the_old_reader_are_read_again(monkeypatch):
    settings = inbox_settings()
    # 2026-12-02 起（`_REV_CUSTOMER`）解析过的老记录为抬头落款再读一遍——那是另一条原因，这里只看图纸那几条，关掉
    monkeypatch.setattr(ai_read, "_REV_CUSTOMER", 0)
    # 2026-12-03 起（`_REV_INVOICE`）一条客户那几项都没有的老记录也再读——另一条原因，关掉
    monkeypatch.setattr(ai_read, "_REV_INVOICE", 0)
    # 「老读法」= 图纸那一版（`_REV_DRAWINGS`）之前；原先写 READER_REV - 1，2026-11-08 READER_REV 到 6 之后那就是 5 了
    old = {"ok": True, "rev": ai_read._REV_DRAWINGS - 1, "origin": ai_read.ORIGIN_DRAWING, "items": []}  # noqa: SLF001
    assert ai_read.stale(old, {"id": 1}, settings) == ai_read.STALE_REV
    # 不是图纸的那一份不为图纸再读；2026-11-08 起（`_REV_QUALITY`，读文件时另抄质量要求原句）它照样要再读一遍——
    # 那是另一条原因，所以拿那一版之后的老读法比：图纸那一版之前、质量那一版之后不可能同时成立，改成只看「图纸」那一条管不管它
    other = {"ok": True, "rev": ai_read.READER_REV, "origin": "", "items": []}
    assert ai_read.stale(other, {"id": 1}, settings) == ""
    drawing_now = {"ok": True, "rev": ai_read.READER_REV, "origin": ai_read.ORIGIN_DRAWING, "items": []}
    assert ai_read.stale(drawing_now, {"id": 1}, settings) == ""
    older = {"ok": True, "rev": ai_read._REV_QUALITY - 1, "origin": "", "items": []}  # noqa: SLF001
    assert ai_read.stale(older, {"id": 1}, settings) == ai_read.STALE_REV
    # 2026-11-16（`_REV_SHAPES`）：圆形 / 不写编号的片、弯玻璃的宽、「R1143」不当编号——只有图纸再读，别的文件不为它再读
    before_shapes = ai_read._REV_SHAPES - 1  # noqa: SLF001
    assert ai_read.stale({"ok": True, "rev": before_shapes, "origin": ai_read.ORIGIN_DRAWING, "items": []},
                         {"id": 1}, settings) == ai_read.STALE_REV
    assert ai_read.stale({"ok": True, "rev": before_shapes, "origin": "", "items": []}, {"id": 1}, settings) == ""
    # 解析器已经结构化过的那一份（交给模型的是库里的正文）不为图纸再读
    assert ai_read.stale({"ok": True, "rev": before_shapes, "origin": ai_read.ORIGIN_DRAWING, "items": []},
                         {"id": 1}, settings, parsed=True) == ""
    # 2026-11-24（`_REV_SIDES`）：异形片的宽1、宽2…、高1、高2…——也只有图纸再读
    before_sides = ai_read._REV_SIDES - 1  # noqa: SLF001
    assert ai_read.stale({"ok": True, "rev": before_sides, "origin": ai_read.ORIGIN_DRAWING, "items": []},
                         {"id": 1}, settings) == ai_read.STALE_REV
    assert ai_read.stale({"ok": True, "rev": before_sides, "origin": "", "items": []}, {"id": 1}, settings) == ""


def test_odd_pieces_carry_their_widths_and_heights_into_the_size_rows():
    """异形玻璃的宽1、宽2…、高1、高2…（2026-11-24 用户：「异形玻璃的宽高不能只显示一个」，拍板摆进审单详情的尺寸）：
    审单读图纸时（`features.listing_sides`）清单多「各边宽 | 各边高」两列；尺寸那一条的值照旧是外接框那一对
    （片数、面积、工艺审核照它），另记 `sides`，页签上那一行摆「宽 926 / 811 × 高 3332 / 3327」。矩形不记。"""
    from bll.dwg import features
    from bll.inbox import products

    figs = _pdf_outline()
    figs.figures.append(Figure(glass_no="FX-40", qty=2, width=926.0, height=3332.0, shape="异形",
                               box_widths=[926.0, 811.0], box_heights=[3332.0, 3327.0]))
    plain = ai_read.drawing_items("\n".join(figs.digest_lines()))
    assert not any("sides" in g for g in plain), "转合同、提取文字那条路的清单没有这两列"
    with features.listing_sides():
        text = "\n".join(figs.digest_lines())
    got = ai_read.drawing_items(text)
    odd = [g for g in got if g.get("no") == "FX-40"][0]
    assert odd["value"] == "926×3332" and odd["sides"] == "宽 926 / 811 × 高 3332 / 3327"
    assert all("sides" not in g for g in got if g.get("no") not in ("FX-40", None))
    rows = products.from_items(got, source="《图.pdf》")
    cells = [products.size_cells(i, p) for i, p in enumerate(rows, 1) if p.row]
    assert ("FX-40", "宽 926 / 811 × 高 3332 / 3327 · 2 片", "《图.pdf》") in cells
    assert ("N-1", "1430 × 5070 · 4 片", "《图.pdf》") in cells
