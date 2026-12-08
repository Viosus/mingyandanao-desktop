"""报价页「要报价的文件」框里几份 + 「规格」几行 → 条目（2026-10-22 报价页收成两块）。

锁的事：
- Excel 料单按导入那一套读（`xls_material.parse_material_list`），每一格出处「原件」，键带按文件名算的前缀；
- 图纸和料单写着同一个编号的并成一行：宽高数量配置取料单，孔取图纸（出处「图纸」）——同一片玻璃不算两遍钱；
- 图纸上编号在料单里找不到的单列一行、说一句；
- 两份逐行一样的 Excel 只算一份；认不出是什么的文件说一句「报不了价」（PDF、图片 2026-12-07 起也读，`test_quote_read_more.py`）；
- 每一格都写在原件上的条目一建就勾上，图纸上读的要人勾；没全确认存不下；
- 换条目时本单改过的数、已确认的勾只留内容没变的那几条。
"""

from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import ezdxf  # noqa: E402
import pytest  # noqa: E402

from bll.quote import service  # noqa: E402
from bll.quote.inputs import UNSUPPORTED, items_from_sheet, items_from_sources, source_prefix  # noqa: E402
from bll.store import db as db_mod  # noqa: E402


def _sheet(path: Path, rows) -> Path:
    """一份客户料单（表头照冠鲁那份：序号 / 玻璃编号 / 玻璃配置 / 规格尺寸，次行「宽度 W / 高度 H」）。"""
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "1-玻璃单"
    ws.append(["项目名称：测试项目"])
    ws.append(["序号", "玻璃编号", "玻璃配置", "规格尺寸（mm）", "", "数量（块）", "备注"])
    ws.append(["", "", "", "宽度 W", "高度 H"])
    for seq, no, config, w, h, q, remark in rows:
        ws.append([seq, no, config, w, h, q, remark])
    wb.save(str(path))
    return path


ROWS = [(1, "BL-101", "6钢", 1200, 1800, 2, ""), (2, "BL-102", "6钢", 1000, 1000, 1, "")]


def _drawing(path: Path) -> Path:
    """BL-101：散线围成的矩形，轮廓里写「2块」、两个孔；BL-900：只在图纸上有。"""
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    for x0, no in ((0, "BL-101"), (3000, "BL-900")):
        for a, b in (((x0, 0), (x0 + 1200, 0)), ((x0 + 1200, 0), (x0 + 1200, 1800)),
                     ((x0 + 1200, 1800), (x0, 1800)), ((x0, 1800), (x0, 0))):
            msp.add_line(a, b)
        msp.add_text(no, dxfattribs={"height": 80}).set_placement((x0 + 600, 900))
        msp.add_text("2块", dxfattribs={"height": 60}).set_placement((x0 + 600, 700))
        msp.add_circle((x0 + 100, 100), 6.0)
        msp.add_circle((x0 + 1100, 100), 6.0)
    doc.saveas(path)
    return path


def test_an_excel_material_list_reads_row_by_row(tmp_path):
    items, problems = items_from_sheet(_sheet(tmp_path / "料单.xlsx", ROWS))
    assert [(i.glass_no, i.config, i.width_mm, i.height_mm, i.qty) for i in items] == [
        ("BL-101", "6钢", Decimal(1200), Decimal(1800), 2), ("BL-102", "6钢", Decimal(1000), Decimal(1000), 1)]
    assert items[0].status == {"glass_no": "原件", "config": "原件", "width": "原件", "height": "原件", "qty": "原件"}
    assert items[0].source.label == "「料单.xlsx」1-玻璃单 第 1 行"
    assert problems == []


def test_a_drawing_and_its_material_list_merge_by_glass_number(tmp_path):
    sheet = _sheet(tmp_path / "料单.xlsx", ROWS)
    dxf = _drawing(tmp_path / "门窗.dxf")
    counts: dict = {}
    items, problems = items_from_sources([str(sheet), str(dxf)], counts=counts)
    by = {i.glass_no: i for i in items}
    assert set(by) == {"BL-101", "BL-102", "BL-900"}, "BL-101 不算两遍；BL-900 只在图纸上，单列"
    assert counts == {str(sheet): 2, str(dxf): 2}, "并进料单的那一片也算图纸读出来的"
    assert not any(p.startswith("图纸「门窗.dxf」BL-101：") for p in problems), "并上了：「没读出玻璃配置」不成立了"
    assert any(p.startswith("图纸「门窗.dxf」BL-900：") and "没读出玻璃配置" in p for p in problems)
    one = by["BL-101"]
    assert (one.width_mm, one.height_mm, one.qty, one.holes) == (Decimal(1200), Decimal(1800), 2, 2)
    assert one.status["width"] == "原件" and one.status["holes"] == "图纸", "宽高取料单，孔取图纸"
    assert one.key.startswith(source_prefix("料单.xlsx")) and by["BL-900"].key.startswith(source_prefix("门窗.dxf"))
    assert "图纸上 1 个编号和料单对上了，孔、门夹并进料单那几行。" in problems
    assert any(p.startswith("图纸上 1 个编号在料单里找不到，单列了：BL-900") for p in problems)
    assert service.needs_look(one) and not service.needs_look(by["BL-102"])


def test_two_identical_sheets_count_once_and_unknown_files_say_why(tmp_path):
    """两份逐行一样的 Excel 只算一份；一份坏掉的 PDF（2026-12-07 起 PDF 也读）读不出东西照说原因；
    认不出是什么的文件说「报不了价」。"""
    a = _sheet(tmp_path / "带价.xlsx", ROWS)
    b = _sheet(tmp_path / "分单.xlsx", ROWS)
    pdf = tmp_path / "合同.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF\n")
    junk = tmp_path / "东西.bin"
    junk.write_bytes(bytes(range(256)) * 4)
    items, problems = items_from_sources([str(a), str(b), str(pdf), str(junk)])
    assert len(items) == 2
    assert "「分单.xlsx」与「带价.xlsx」逐行一样，只算一份。" in problems
    assert any(p.startswith("「合同.pdf」里没读出逐片明细") for p in problems), problems
    assert f"「东西.bin」{UNSUPPORTED}。" in problems


def test_spec_text_and_display_names(tmp_path):
    sheet = _sheet(tmp_path / "841eccaf.xlsx", ROWS[:1])
    items, problems = items_from_sources([str(sheet)], "6钢 500×500 3片", names={str(sheet): "客户料单.xlsx"})
    assert [i.key for i in items] == [source_prefix("客户料单.xlsx") + "S1", "P1"]
    assert items[0].source.label.startswith("「客户料单.xlsx」"), "云端取回的文件按库里的名字说"
    assert problems == []


def test_auto_confirm_leaves_only_drawing_items_to_tick(tmp_path):
    sheet = _sheet(tmp_path / "料单.xlsx", ROWS)
    dxf = _drawing(tmp_path / "门窗.dxf")
    items, _ = items_from_sources([str(sheet), str(dxf)])
    doc = service.new_from_items(items, source="drawing", title="门窗", customer="示例客户")
    done, total = service.confirmed_count(doc)
    assert (done, total) == (1, 3), "只有 BL-102 每一格都在料单上；BL-101 的孔与 BL-900 整片来自图纸"


@pytest.fixture
def conn(tmp_path, monkeypatch):
    path = str(tmp_path / "q.db")
    c = db_mod.connect(path)
    c.execute("INSERT INTO price_books(name, enabled) VALUES('通用', 1)")
    c.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(1, '6钢', 100)")
    c.commit()
    monkeypatch.setattr(service, "current_role", lambda: "pro")
    yield c
    c.close()


def test_saving_needs_every_item_confirmed(tmp_path, conn):
    dxf = _drawing(tmp_path / "门窗.dxf")
    items, _ = items_from_sources([str(dxf)])
    doc = service.new_from_items(items, source="drawing", title="门窗")
    c = service.compute(conn, doc)
    version, said = service.save(conn, doc, c, role="pro")
    assert version is None and said == "还有 2 条没确认，没存。"
    for it in doc.items:
        service.confirm_item(doc, it.key, True)
    version, said = service.save(conn, doc, service.compute(conn, doc), role="pro")
    assert version == 1 and said == "已存为第 1 版。"


def test_replacing_items_keeps_edits_only_on_unchanged_rows():
    a, _ = items_from_sources([], "6钢 1000×1000 2片\n6钢 500×1000 1片")
    doc = service.new_from_items(a, source="paste", title="t")
    doc.overrides = {"item:P1:unit_price": "120", "item:P2:unit_price": "130", "discount": "5"}
    b, _ = items_from_sources([], "6钢 1000×1000 2片\n6钢 600×1000 1片")
    service.replace_items(doc, b)
    assert doc.overrides == {"item:P1:unit_price": "120", "discount": "5"}, "P2 尺寸变了：在它上面改的单价不再算数"
    assert doc.confirmed == ["P1", "P2"], "规格文字每一格都是原件：新的那一条照样直接勾上"
