"""接单页导出：有料单、又有一份签过字的合同时，钱以合同原件为准（2026-09-28 用户「接单页那个也修」）。

原先 `collect_order_sheet` 只在「没有料单」时才看合同，于是冠鲁那单导出去合计印 619914.57
（料单逐行按面积 × 单价算、不含合同上按米 / 按个的附加计费），而签过字的是 622384.45。锁：

1. 合同的价档 + 附加计费正好加出合同合计，才算签过字的数（`signed_contract_total`）；
2. 逐片金额加上附加计费也正好等于它：逐片照印，附加计费行补上，合计取合同原件；
3. 对不上：逐片**不印金额**、合同那一页照价档印、合计与定金取合同原件，并说清差多少；
   不再报「缺金额」（那是故意不印的）；
4. 合同自己加不平：一切照旧（逐片算的合计），不拿一个没核过的「原值」顶掉别的数；
5. Word 大合同与 Excel 合同都照同一份取数摆行。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll import exports_order  # noqa: E402
from bll.store import db, order_ops  # noqa: E402

#: 两片玻璃，照冠鲁那单 370 元那一档的面积；入库时金额按 round(面积 × 单价, 2) 算（stores._line_amount）
LINES = (("BL-503", 1773.5, 5969, 2, 21.172043, 370.0), ("BL-501", 1773.5, 5969, 1, 10.5860215, 370.0))
PIECE_SUM = round(21.172043 * 370, 2) + round(10.5860215 * 370, 2)          # 11750.49
TIER = {"product_config": "10mm超白双银Low-E钢化+16Ar（结）+10mm超白钢化",
        "size_tier": "6米以内具体尺寸见料单", "area_m2": 31.76, "unit_price": 370.0,
        "amount": 11751.2}                                                     # 31.76 × 370
EXTRA = {"name": "切边共计4个", "qty": 4.0, "unit": "个", "unit_price": 30.0, "amount": 120.0}


def _seed(conn, *, tier=TIER, total=11871.2, extras=(EXTRA,), deposit=1000.0):
    oid, _ = order_ops.create_order(conn, customer="山东冠鲁百川幕墙有限公司", project_name="昌平区北七家镇",
                                    order_date="2026-08-13", delivery_date="2026-08-25",
                                    contract_no="20260814051-1")
    fid = conn.execute("INSERT INTO files(sha256, src_path) VALUES('x','料单.xls')").lastrowid
    ml = conn.execute("INSERT INTO material_lists(order_id, file_id, has_price) VALUES(?,?,1)",
                      (oid, fid)).lastrowid
    for seq, (no, w, h, qty, area, price) in enumerate(LINES, start=1):
        conn.execute(
            "INSERT INTO material_lines(material_list_id, seq, glass_no, product_config, width_mm,"
            " height_mm, qty, total_area_m2, unit_price, amount) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (ml, seq, no, "10超白（双银Low-E）+16Ar+10钢化", w, h, qty, area, price,
             round(area * price, 2)))
    conn.execute(
        "INSERT INTO contracts(order_id, contract_no, price_rows_json, extra_rows_json,"
        " total_area_m2, total_amount, deposit, requirements_text) VALUES(?,?,?,?,?,?,?,?)",
        (oid, "20260814051-1", json.dumps([tier], ensure_ascii=False),
         json.dumps(list(extras), ensure_ascii=False), 31.76, total, deposit, "精磨四边"))
    conn.commit()
    return oid


def test_the_signed_total_counts_only_when_tiers_and_extras_add_up() -> None:
    assert exports_order.signed_contract_total([TIER], [EXTRA], {"total_amount": 11871.2}) == 11871.2
    assert exports_order.signed_contract_total([TIER], [EXTRA], {"total_amount": 11871.21}) is None
    assert exports_order.signed_contract_total([TIER], [{**EXTRA, "amount": None}],
                                               {"total_amount": 11871.2}) is None
    assert exports_order.signed_contract_total([], [], {"total_amount": 11871.2}) is None
    assert exports_order.signed_contract_total([TIER], [EXTRA], {}) is None


def test_pieces_that_disagree_with_the_signed_contract_print_no_money() -> None:
    conn = db.connect(":memory:")
    data, missing = exports_order.collect_order_sheet(conn, _seed(conn))
    assert len(data["items"]) == 2 and all(i["amount"] is None for i in data["items"]), \
        "逐片金额是自己算的、和签过字的合同对不上：不印"
    assert [r["size_tier"] for r in data["contract_items"]] == ["6米以内具体尺寸见料单"]
    assert [r["name"] for r in data["contract_extras"]] == ["切边共计4个"]
    assert data["total_amount"] == 11871.2 and data["deposit"] == 1000.0 and data["balance"] == 10871.2
    assert data["total_area"] == 31.76
    joined = "、".join(missing)
    assert "对不上" in joined and "照签过字的价档印" in joined and f"{PIECE_SUM + 120:.2f}" in joined
    assert "行的金额" not in joined, "故意不印的金额不算「缺金额」"
    conn.close()


def test_pieces_that_add_up_keep_their_money_and_the_extras_are_added() -> None:
    conn = db.connect(":memory:")
    tier = {**TIER, "amount": PIECE_SUM}
    oid = _seed(conn, tier=tier, total=round(PIECE_SUM + 120, 2))
    data, missing = exports_order.collect_order_sheet(conn, oid)
    assert [i["amount"] for i in data["items"]] == [7833.66, 3916.83]
    assert data["contract_items"] == [] and [r["name"] for r in data["contract_extras"]] == ["切边共计4个"]
    assert data["total_amount"] == round(PIECE_SUM + 120, 2)
    assert any("附加计费" in m and "补进文书" in m for m in missing), missing
    conn.close()


def test_a_contract_that_does_not_add_up_changes_nothing() -> None:
    conn = db.connect(":memory:")
    data, missing = exports_order.collect_order_sheet(conn, _seed(conn, total=99999.0))
    assert data["contract_items"] == [] and data["contract_extras"] == []
    assert data["total_amount"] == pytest.approx(PIECE_SUM), "照旧按逐片算"
    assert not any("合同原件" in m for m in missing), missing
    conn.close()


def test_the_area_note_speaks_when_the_pieces_miss_the_contract_area() -> None:
    conn = db.connect(":memory:")
    oid = _seed(conn)
    conn.execute("UPDATE contracts SET total_area_m2 = 40.0 WHERE order_id = ?", (oid,))
    conn.commit()
    data, missing = exports_order.collect_order_sheet(conn, oid)
    assert data["total_area"] == 40.0
    assert any("逐片面积加起来是" in m and "漏行或多行" in m for m in missing), missing
    conn.close()


def test_the_word_contract_picks_rows_from_one_place() -> None:
    from bll.exports_contract import product_rows

    tiers = [{"config": "全称", "size_tier": "6米以内具体尺寸见料单", "area_m2": 31.76,
              "unit_price": 370.0, "amount": 11751.2}]
    extras = [{"name": "切边共计4个", "qty": 4.0, "unit": "个", "unit_price": 30.0, "amount": 120.0}]
    items = [{"product_config": "简写", "unit_price": 370.0, "area_m2": 31.758, "amount": None,
              "qty": 3, "width_mm": 1773.5, "height_mm": 5969}]
    got = product_rows({"items": items, "contract_items": tiers, "contract_extras": extras})
    assert [r["config"] for r in got] == ["全称", "切边共计4个"], "签过字的价档 + 附加计费"
    got = product_rows({"items": [{**items[0], "amount": 11750.49}], "contract_extras": extras})
    assert [r["config"] for r in got] == ["简写", "切边共计4个"], "逐片并行之后补上附加计费行"
    assert product_rows({}) == []


def test_the_excel_contract_follows_the_signed_tiers(tmp_path, monkeypatch) -> None:
    import bll.exports_contract_xls as ecx
    from openpyxl import load_workbook

    monkeypatch.setattr(ecx, "require_price_permission", lambda: None)
    conn = db.connect(":memory:")
    data, missing = exports_order.collect_order_sheet(conn, _seed(conn))
    conn.close()
    path, _missing, note = ecx.render_contract_with_detail_sheet(
        data, {}, out_path=tmp_path / "合同.xlsx", missing=missing)
    wb = load_workbook(str(path))
    first = [str(v) for row in wb.worksheets[0].iter_rows(values_only=True) for v in row if v is not None]
    assert "6米以内具体尺寸见料单" in first and "11751.2" in first and "120" in first
    assert "照合同原件的价档" in note
