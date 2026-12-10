"""按订单文件夹报价（2026-12-07 用户：「可以直接选择订单文件夹进行报价，这样就可以调用审单和整理功能里的信息」）。

锁的事（`bll/quote/from_folder.py`）：
- 先后取**一份**逐片来源：整理功能填的合同（连人在合同预览上改的字）→ 库里的料单（套预览上改的字）→ 合同价档 →
  审单读到的尺寸（几份文件读出同一批的只算一份）→ 文件夹里的文件直接读（不叫模型）；
- 整理功能填的、审单（模型）读的出处要人勾；预览上人改过的那一格是「人填」；库里的料单照原件、一建就勾上；
- 图纸只并孔与门夹，料单里没有的编号不算进来、只说个数；
- `QuoteSession.open_folder`：这一单存过报价文件就只换条目（存下来是新一版），没有就另起一份挂着这一单；
- 报价页：「从订单文件夹报价」读完开一份、框下面写「订单文件夹：…（取自…）」；带着一单进门、这一单没存过报价文件时，
  库里有料单就当场开（一条连接），没有才在后台读文件夹。
"""

from __future__ import annotations

import os
import sys
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from bll.quote import from_folder, service, store  # noqa: E402
from bll.quote.session import QuoteSession  # noqa: E402
from bll.quote_core import QuoteItem, Source  # noqa: E402
from bll.store import db as db_mod  # noqa: E402


@pytest.fixture
def conn(tmp_path):
    c = db_mod.connect(str(tmp_path / "f.db"))
    c.execute("INSERT INTO orders(order_no, customer, project_name) VALUES('JX261207001','山东冠鲁','歇甲庄')")
    c.execute("INSERT INTO price_books(name, enabled) VALUES('通用', 1)")
    c.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(1, '6钢', 100)")
    c.commit()
    yield c
    c.close()


def _lines(conn, rows):
    conn.execute("INSERT INTO material_lists(order_id, project_name) VALUES(1,'歇甲庄')")
    for no, cfg, w, h, q in rows:
        conn.execute("INSERT INTO material_lines(material_list_id, glass_no, product_config, width_mm, height_mm, qty,"
                     " remark) VALUES(1, ?, ?, ?, ?, ?, '')", (no, cfg, w, h, q))
    conn.commit()


def _no_audit(monkeypatch):
    from bll.inbox import service as inbox_service

    monkeypatch.setattr(inbox_service, "evaluate", lambda *a, **k: None)


def _no_filled(monkeypatch):
    from bll.formats import contract_draft

    monkeypatch.setattr(contract_draft, "filled_base", lambda *a, **k: None)


# ================================================================ 取哪一份


def test_library_lines_with_the_preview_edits(conn, monkeypatch):
    _no_filled(monkeypatch)
    _lines(conn, [("A1", "6钢", 1000, 1000, 2), ("A2", "6钢", 500, 1000, 1)])
    from bll.forms import save_draft

    save_draft(conn, "doc-preview", {"items": {"line:2": {"width": "600"}}}, order_id=1)
    conn.commit()
    read = from_folder.read_order_folder(conn, 1, fetch=False)
    assert read.used == from_folder.USED_LIBRARY and read.title == "歇甲庄 JX261207001" and read.customer == "山东冠鲁"
    a1, a2 = read.items
    assert a1.width_mm == Decimal(1000) and not service.needs_look(a1)
    assert a2.width_mm == Decimal(600) and a2.status["width"] == "人填", "人在审单详情合同预览上改过的那一格照改过的"


def test_the_contract_filled_by_the_format_function_comes_first(conn, monkeypatch):
    _lines(conn, [("A1", "6钢", 1000, 1000, 2)])
    from bll.formats import contract_draft

    base = {"data": {"customer": "冠鲁幕墙", "items": [
        {"glass_no": "Z-1", "product_config": "8mm超白钢化", "width_mm": 1500.0, "height_mm": 2500.0, "qty": 3.0,
         "area_m2": 11.25, "unit_price": 300.0, "amount": 3375.0}]}, "values": {}}
    monkeypatch.setattr(contract_draft, "filled_base", lambda oid, layout=None: base if layout == "contract" else None)
    read = from_folder.read_order_folder(conn, 1, fetch=False)
    assert read.used == from_folder.USED_FILLED
    assert [(i.glass_no, i.config, i.width_mm, i.height_mm, i.qty) for i in read.items] == [
        ("Z-1", "8mm超白钢化", Decimal(1500), Decimal(2500), 3)]
    assert read.items[0].status["width"] == "整理" and service.needs_look(read.items[0])


def test_only_contract_tiers_quote_by_area(conn, monkeypatch):
    _no_filled(monkeypatch)
    import json

    conn.execute("INSERT INTO contracts(order_id, customer, price_rows_json) VALUES(1, '山东冠鲁', ?)",
                 (json.dumps([{"product_config": "6钢", "size_tier": "4米以内具体尺寸见料单", "area_m2": 12.5,
                               "unit_price": 100, "amount": 1250}], ensure_ascii=False),))
    conn.commit()
    read = from_folder.read_order_folder(conn, 1, fetch=False)
    assert read.used == from_folder.USED_TIERS
    (one,) = read.items
    assert one.total_area_m2 == Decimal("12.5") and one.config == "6钢" and "4米以内" in one.remark
    assert any("按每一档的面积报" in p for p in read.problems)


def _piece(no, w, h, q, *, source, name="6钢", quote="原文", review=False):
    from bll.inbox.products import Piece

    return Piece(name=name, no=no, width=str(w), height=str(h), qty=str(q), source=source, quote=quote,
                 review=review, row=True)


def test_audit_rows_from_two_files_of_the_same_batch_count_once(conn, monkeypatch):
    _no_filled(monkeypatch)
    from bll.inbox import service as inbox_service

    pieces = [_piece("C1", 1200, 1800, 2, source="《下单资料.pdf》", review=True),
              _piece("C2", 900, 1500, 1, source="《下单资料.pdf》", review=True),
              _piece("C1", 1200, 1800, 2, source="《料单.xlsx》"),
              _piece("C2", 900, 1500, 1, source="《料单.xlsx》"),
              _piece("C3", 600, 600, 4, source="《料单.xlsx》"),
              _piece("K9", 2000, 3000, 1, source="《补单.xlsx》")]
    monkeypatch.setattr(inbox_service, "evaluate",
                        lambda *a, **k: SimpleNamespace(products=pieces, customer_label="冠鲁"))
    read = from_folder.read_order_folder(conn, 1, fetch=False)
    assert read.used.startswith(from_folder.USED_AUDIT)
    assert sorted(i.glass_no for i in read.items) == ["C1", "C2", "C3", "K9"], "同一批只算一份，另一批照算"
    assert any("《下单资料.pdf》和《料单.xlsx》写的是同一批玻璃，只算一份。" == p for p in read.problems), read.problems
    assert all(service.needs_look(i) for i in read.items), "模型读的出处「审单」要人勾"


def test_audit_rows_written_as_two_bare_numbers_follow_the_factory_rule(conn, monkeypatch):
    """2026-12-08 用户「报价也按照那条规则吧」：审单抄下的原文「1620×6810=7块」没标宽高，照本厂规则（前高后宽）摆。"""
    _no_filled(monkeypatch)
    from bll.inbox import service as inbox_service
    from bll.quote import size_order

    monkeypatch.setattr(size_order, "written_first", lambda: "height")
    pieces = [_piece("", 1620, 6810, 7, source="《纸板.jpg》", quote="1620×6810=7块", review=True)]
    monkeypatch.setattr(inbox_service, "evaluate",
                        lambda *a, **k: SimpleNamespace(products=pieces, customer_label=""))
    (one,) = from_folder.read_order_folder(conn, 1, fetch=False).items
    assert (one.height_mm, one.width_mm, one.qty) == (Decimal("1620"), Decimal("6810"), 7)


def test_folder_files_are_read_without_models_when_nothing_else_has_rows(conn, monkeypatch, tmp_path):
    _no_filled(monkeypatch)
    _no_audit(monkeypatch)
    csv = tmp_path / "f1"
    csv.write_text("编号,玻璃配置,宽,高,数量\nG1,6钢,1000,1000,2\n", encoding="utf-8")
    png = tmp_path / "f2"
    from PIL import Image

    Image.new("RGB", (20, 20), "white").save(png, format="PNG")
    rows = [{"id": 11, "src_path": str(tmp_path / "明细.csv"), "doc_kind": "material_list"},
            {"id": 12, "src_path": str(tmp_path / "截图.png"), "doc_kind": ""}]
    from bll.store import blobs, customer_overview

    monkeypatch.setattr(customer_overview, "order_file_rows", lambda *a, **k: rows)
    monkeypatch.setattr(blobs, "materialize", lambda conn, row, **k: (str(csv if row["id"] == 11 else png), ""))
    from bll.quote import box_items

    monkeypatch.setattr(box_items, "items_from_read_box", lambda *a, **k: pytest.fail("这条路不许叫模型"))
    read = from_folder.read_order_folder(conn, 1)
    assert read.used == from_folder.USED_FILES + "：《明细.csv》"
    assert [(i.glass_no, i.qty) for i in read.items] == [("G1", 2)]
    assert any("截图.png" in p and "审单还没读过" in p for p in read.problems)


def test_drawings_only_add_holes_and_extra_numbers_are_left_out(conn, monkeypatch, tmp_path):
    _no_filled(monkeypatch)
    _lines(conn, [("BL-1", "6钢", 1000, 1000, 2)])
    dwg = tmp_path / "x.dxf"
    dwg.write_text("0\nEOF\n", encoding="utf-8")
    rows = [{"id": 21, "src_path": str(tmp_path / "立面.dwg"), "doc_kind": "drawing"}]
    from bll.quote import inputs
    from bll.store import blobs, customer_overview

    monkeypatch.setattr(customer_overview, "order_file_rows", lambda *a, **k: rows)
    monkeypatch.setattr(blobs, "materialize", lambda conn, row, **k: (str(dwg), ""))
    src = Source("drawing", "立面.dwg#BL-1", "图纸「立面.dwg」编号 BL-1")
    monkeypatch.setattr(inputs, "items_from_drawing", lambda p: ([
        QuoteItem(key="D1", glass_no="BL-1", holes=3, source=src, status={"holes": "图纸"}),
        QuoteItem(key="D2", glass_no="BL-99", width_mm=Decimal(500), height_mm=Decimal(500), qty=1, source=src)], []))
    read = from_folder.read_order_folder(conn, 1)
    assert [(i.glass_no, i.holes) for i in read.items] == [("BL-1", 3)]
    assert read.items[0].status["holes"] == "图纸"
    assert any(p.startswith("图纸上另有 1 个编号料单里没有，没算进来：BL-99") for p in read.problems)


def test_nothing_readable_says_so(conn, monkeypatch):
    _no_filled(monkeypatch)
    _no_audit(monkeypatch)
    read = from_folder.read_order_folder(conn, 1, fetch=False)
    assert read.items == [] and read.said == from_folder.NOTHING
    assert from_folder.read_order_folder(conn, 999).said == from_folder.NO_ORDER


# ================================================================ 开一份


def _read(items):
    return from_folder.FolderRead(order_id=1, title="歇甲庄 JX261207001", customer="山东冠鲁", items=items,
                                  used=from_folder.USED_AUDIT)


def _two():
    return [QuoteItem(key="A1", glass_no="C1", config="6钢", width_mm=Decimal(1000), height_mm=Decimal(1000), qty=2,
                      status={"width": "审单"}),
            QuoteItem(key="A2", glass_no="C2", config="6钢", width_mm=Decimal(500), height_mm=Decimal(1000), qty=1,
                      status={"width": "审单"})]


def test_open_folder_starts_a_new_quote_hung_on_the_order(conn):
    s = QuoteSession()
    s.set_role("pro")
    assert s.open_folder(conn, _read(_two())) == ""
    assert s.doc.order_id == 1 and s.doc.customer == "山东冠鲁" and s.doc.id is None and s.dirty
    assert s.folder_used == from_folder.USED_AUDIT and not s.from_box
    assert s.computed.ledger.total == Decimal("250.00")
    assert s.doc.confirmed == [], "审单读的要人勾"


def test_open_folder_on_an_order_with_a_saved_quote_makes_its_next_version(conn):
    doc = service.new_from_items(_two(), source="order", title="老报价", customer="冠鲁", order_id=1)
    doc.confirmed = ["A1", "A2"]
    c = service.compute(conn, doc)
    ver, _said = service.save(conn, doc, c, role="pro")
    assert ver == 1
    s = QuoteSession()
    s.set_role("pro")
    newer = _two()[:1] + [QuoteItem(key="A3", glass_no="C3", config="6钢", width_mm=Decimal(600),
                                    height_mm=Decimal(600), qty=1, status={"width": "审单"})]
    assert s.open_folder(conn, _read(newer)) == ""
    assert s.doc.id == doc.id and s.doc.title == "老报价", "同一份报价文件、名称照留"
    assert [i.key for i in s.doc.items] == ["A1", "A3"]
    assert s.doc.confirmed == ["A1"], "内容没变的那一条的勾照留"


def test_open_folder_with_nothing_keeps_the_current_quote(conn):
    s = QuoteSession()
    s.set_role("pro")
    s.open_folder(conn, _read(_two()))
    before = s.doc
    assert s.open_folder(conn, from_folder.FolderRead(order_id=1, said=from_folder.NOTHING)) == from_folder.NOTHING
    assert s.doc is before


# ================================================================ 报价页


def _page(monkeypatch, path):
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(path))
    monkeypatch.setattr(service, "current_role", lambda: "pro")
    from activity.pricing_activity import PricingActivity

    page = PricingActivity()
    page._exec_dialogs = False                           # noqa: SLF001
    monkeypatch.setattr(page, "_can_see_price", lambda: True)
    return page


def test_the_button_quotes_the_picked_folder_and_says_where_from(monkeypatch, tmp_path):
    path = str(tmp_path / "p.db")
    c = db_mod.connect(path)
    c.execute("INSERT INTO orders(order_no, customer, project_name) VALUES('JX261207001','山东冠鲁','歇甲庄')")
    c.commit()
    c.close()
    _no_filled(monkeypatch)
    from bll.inbox import service as inbox_service

    monkeypatch.setattr(inbox_service, "evaluate", lambda *a, **k: SimpleNamespace(
        products=[_piece("C1", 1200, 1800, 2, source="《下单资料.pdf》", review=True)], customer_label=""))
    from bll.store import customer_overview

    monkeypatch.setattr(customer_overview, "order_file_rows", lambda *a, **k: [])
    page = _page(monkeypatch, path)
    page.refresh()
    wb = page._workbench                                 # noqa: SLF001
    assert wb._folder_btn.text() == "从订单文件夹报价" and not wb._folder_btn.isHidden()   # noqa: SLF001
    assert wb.quote_folder() == "", "离屏没有当前单就不挑"
    wb.quote_folder(1)
    assert wb.doc is not None and wb.doc.order_id == 1 and [i.glass_no for i in wb.doc.items] == ["C1"]
    assert not wb._folder_line.isHidden()                # noqa: SLF001
    assert wb._folder_line.text().startswith("订单文件夹：歇甲庄 JX261207001（取自审单读到的尺寸")   # noqa: SLF001
    assert page._hint.text().startswith("读出 1 行。")   # noqa: SLF001
    assert wb._confirm_count.text() == "0/1 已确认"     # noqa: SLF001
    wb.new_quote(force=True)
    assert wb._folder_line.isHidden()                    # noqa: SLF001


def test_entering_with_an_order_without_a_saved_quote_reads_its_folder(monkeypatch, tmp_path):
    path = str(tmp_path / "p2.db")
    c = db_mod.connect(path)
    c.execute("INSERT INTO orders(order_no, customer, project_name) VALUES('JX261207002','冠鲁','B区')")
    c.commit()
    c.close()
    _no_filled(monkeypatch)
    from bll.inbox import service as inbox_service

    monkeypatch.setattr(inbox_service, "evaluate", lambda *a, **k: SimpleNamespace(
        products=[_piece("Q1", 1000, 1000, 1, source="《截图.png》", review=True)], customer_label=""))
    from bll.store import customer_overview

    monkeypatch.setattr(customer_overview, "order_file_rows", lambda *a, **k: [])
    page = _page(monkeypatch, path)
    page.apply_params({"order_id": 1, "focus": "quote"})
    wb = page._workbench                                 # noqa: SLF001
    assert wb.doc is not None and [i.glass_no for i in wb.doc.items] == ["Q1"], "库里没有料单：后台读文件夹"
