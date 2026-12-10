# -*- coding: utf-8 -*-
"""CAD 图纸也能选合同 / 订单版式转 Excel（2026-09-22 用户「CAD 文件一旦放进转化框，就没有了
转化成 excel 合同的选项……CAD 里面的信息很多是要写进合同的」）。

此前图纸转 Excel 只有图纸清单那一条、版式框整个藏起来。现在：缺省那一条仍是图纸清单（不经过模型），
厂里那几种版式照样摆出来，选了就走 qwen 填真模板那条路（`_run_doc_plan`），和 PDF / Word 一样。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import ezdxf
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.probes_pages import wait_workers  # noqa: E402

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")


def _numbering_dxf(path: Path) -> Path:
    doc = ezdxf.new(setup=True)
    blk = doc.blocks.new(name="PIECE")
    blk.add_lwpolyline([(0, 0), (1736, 0), (1736, 4653.8), (0, 4653.8)], close=True)
    for tag in ("BH", "BZ", "JGTH", "BZ2"):
        blk.add_attdef(tag, insert=(100, 100), height=100)
    msp = doc.modelspace()
    for x, bh in ((500, "BL-105"), (2500, "BL-105"), (4500, "BL-101")):
        ins = msp.add_blockref("PIECE", (x, 500))
        ins.add_auto_attribs({"BH": bh, "BZ": "8超白+18Ar+12钢化双中空", "JGTH": "BLJG-101", "BZ2": "无"})
    msp.add_text("1、玻璃选用 8超白+18Ar+12钢化双中空,色号按封样", dxfattribs={"height": 60}).set_placement((0, -500))
    doc.saveas(path)
    return path


def _use_temp_db(monkeypatch, tmp_path) -> str:
    from bll.store import db as db_mod

    db_path = str(tmp_path / "fmt.db")
    db_mod.connect(db_path).close()
    real_connect = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real_connect(db_path))
    return db_path


def _page(monkeypatch, tmp_path):
    from PySide6.QtWidgets import QApplication

    from bll.sources import importer

    _use_temp_db(monkeypatch, tmp_path)
    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path / "archive")
    out = tmp_path / "exports"
    out.mkdir(exist_ok=True)
    monkeypatch.setattr("bll.exports.export_root", lambda: out)
    _app = QApplication.instance() or QApplication([])
    from activity.format_activity import FormatActivity

    page = FormatActivity()
    page.refresh()
    page.show()
    return page


def _pick(combo, value) -> bool:
    for i in range(combo.count()):
        if combo.itemData(i) == value:
            combo.setCurrentIndex(i)
            return True
    return False


def test_a_drawing_offers_the_contract_layouts_under_excel(monkeypatch, tmp_path) -> None:
    page = _page(monkeypatch, tmp_path)
    try:
        page.open_path(str(_numbering_dxf(tmp_path / "编号图.dxf")))
        wait_workers(page)
        assert _pick(page._fmt_combo, "xlsx")                                   # noqa: SLF001
        assert page._layout_combo.isVisible(), "图纸转 Excel 也要有版式可选"     # noqa: SLF001
        keys = [page._layout_combo.itemData(i) for i in range(page._layout_combo.count())]  # noqa: SLF001
        assert keys[0] == "" and "图纸清单" in page._layout_combo.itemText(0)    # noqa: SLF001
        assert "contract" in keys and "order" in keys and "other" in keys
        # 每一条只摆名字，不挂悬停说明（2026-09-28 铁律 12；原先合同那条悬停里写着「玻璃清单 + qwen」）
        assert page._layout_combo.itemData(keys.index("contract"), 3) in (None, "")   # noqa: SLF001
    finally:
        page.close()


def test_default_still_makes_the_drawing_list_and_contract_goes_to_qwen(monkeypatch, tmp_path) -> None:
    page = _page(monkeypatch, tmp_path)
    try:
        page.open_path(str(_numbering_dxf(tmp_path / "编号图.dxf")))
        wait_workers(page)
        assert _pick(page._fmt_combo, "xlsx")                                   # noqa: SLF001
        calls: list = []
        monkeypatch.setattr(page, "_export_sheet_index", lambda: calls.append(("list",)))
        monkeypatch.setattr(page, "_run_doc_plan",
                            lambda label, *, layout_key: calls.append(("plan", layout_key)))
        page._layout_combo.setCurrentIndex(0)                                   # noqa: SLF001
        page._on_confirm()                                                      # noqa: SLF001
        assert calls == [("list",)], "缺省那一条仍是图纸清单，不经过模型"
        calls.clear()
        assert _pick(page._layout_combo, "contract")                            # noqa: SLF001
        page._on_confirm()                                                      # noqa: SLF001
        assert calls == [("plan", "contract")], "选了合同就交给 qwen 填真模板"
    finally:
        page.close()


def test_the_model_is_told_which_lines_are_the_piece_list(tmp_path, monkeypatch) -> None:
    """图纸的正文和一份单据长得完全不一样：不说清哪几行是逐片明细，模型会拿散文字去凑。"""
    from bll.formats import ai_form
    from bll.formats.content import read_content

    seen: dict = {}

    def fake_ask(prompt, **kwargs):
        seen["prompt"] = prompt
        return {"items": [], "texts": []}, ""

    monkeypatch.setattr(ai_form, "_ask", fake_ask)
    monkeypatch.setattr("bll.knowledge.sources.load_shipped", lambda: ([], []))
    c = read_content(_numbering_dxf(tmp_path / "编号图.dxf"))
    ai_form.fill_doc_form(c, "contract")
    assert "来自 **CAD 图纸**" in seen["prompt"]
    assert "glass_no / qty / width_mm / height_mm / product_config" in seen["prompt"]
    assert "单价、金额、定金、提货方式一律 null" in seen["prompt"]
    assert '"contract_no"' not in seen["prompt"], "合同号不问模型（2026-10-23：那一格程序填订单号）"
    # 不是图纸的原文不许带这几条
    head, _keys = ai_form._prompt("加工承揽合同", None, drawing=False)   # noqa: SLF001
    assert "CAD 图纸" not in head


def test_a_pickup_tick_the_model_invents_for_a_drawing_is_dropped(tmp_path, monkeypatch) -> None:
    """真跑撞到的：客户的窗型图填成合同，「自提」被打了勾，图上一个字都没提过提货方式。
    规则 > AI：原文来自图纸就不采信提货方式，两个框都空着，并说在明处。"""
    from bll.formats import ai_form
    from bll.formats.content import read_content

    def fake_ask(prompt, **kwargs):
        return {"customer": "北京筑和铝业有限公司", "delivery_mode": "自提",
                "items": [{"glass_no": "C1", "qty": 1, "product_config": "5G+24A+6G双层钢化中空玻璃"}],
                "texts": []}, ""

    monkeypatch.setattr(ai_form, "_ask", fake_ask)
    monkeypatch.setattr("bll.knowledge.sources.load_shipped", lambda: ([], []))
    form = ai_form.fill_doc_form(read_content(_numbering_dxf(tmp_path / "编号图.dxf")), "contract")
    assert form.ok, form.note
    assert not form.values.get("delivery_mode")
    assert any("提货方式" in f and "不采信" in f for f in form.flags)
    assert form.values.get("customer") == "北京筑和铝业有限公司"      # 图签上的单位照常保留


def test_drawing_text_for_the_model_leads_with_the_glass_list(tmp_path) -> None:
    """拿图去填合同时最要紧的是清单那几行，它们要摆在前面（文字超长被截的是尾巴）。"""
    from bll.formats.content import read_content

    c = read_content(_numbering_dxf(tmp_path / "编号图.dxf"))
    assert c.ok
    assert c.text.startswith("【模块从图上读出的玻璃清单")
    assert "BL-105 | 2 | 1736 | 4653.8" in c.text
    assert c.text.index("【图上的文字") > c.text.index("BL-105 | 2")
