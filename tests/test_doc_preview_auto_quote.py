"""合同预览上的「自动报价」（2026-11-24，`bll/inbox/doc_preview._auto_quote`）。

用户原话：「把ai报价功能做成一个ai审单的可勾选项，这样可以自动出价，也可以在价格已经确定的时候不勾。」拍板「只补没价的行、
缺省不勾」。锁的是：
- 缺省不勾，不勾一行不补；勾了，没写单价的行照价目表补（报价页同一份算法 `quote_core.build_ledger`），金额按这一行的面积乘、
  合计跟着算；价目表对不上的照旧空着（标红），那一句说出补了几行、几行算不出；
- 原件写了价的行一个不动；人在预览上动过单价那一格的不补（清空了也算动过）；人改过的产品名称照改过的去对价目表；
- 看不到价、岗位用不了报价、外协单（那是进价）、签过字的合同价档在场时都不跑；
- 勾不勾一单一份，存在人填的那一行里（`options`），外协单那一行存不进去。
零模型、临时库。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.inbox import doc_preview as dp  # noqa: E402
from tests.inbox_builders import add_file, add_material, add_order  # noqa: E402

OPTION = {"kind": "option", "key": dp.AUTO_QUOTE_KEY}


@pytest.fixture
def conn(tmp_path, monkeypatch):
    from bll.store import db as db_mod

    path = str(tmp_path / "preview.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(path))
    c = real(path)
    yield c
    c.close()


def _order(conn) -> int:
    """三片：BL-1 原件写了 200 元，BL-2 价目表里有（300），BL-3 价目表里没有。"""
    oid = add_order(conn, order_no="JX260814051", customer="山东冠鲁玻璃", project="冠鲁（A地块）")
    fid = add_file(conn, oid, "料单.xlsx", doc_kind="material_list")
    add_material(conn, oid, fid, [("6钢+12A+6钢", 1200, 800), ("6钢+12A+6钢", 900, 600), ("8钢", 500, 400)])
    conn.execute("UPDATE material_lines SET unit_price = 200 WHERE glass_no = 'BL-1'")
    conn.execute("INSERT INTO price_books(name, enabled) VALUES('标准价目表', 1)")
    book = int(conn.execute("SELECT id FROM price_books").fetchone()["id"])
    conn.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(?, '6钢+12A+6钢', 300)",
                 (book,))
    conn.commit()
    return oid


def _items(conn, oid, layout="contract", **kw) -> dict:
    data, _values, _keys = dp.collect(conn, oid, layout, edits=dp.load_edits(conn, oid), priced=True, **kw)
    return {it["glass_no"]: it for it in data["items"]}


def test_nothing_is_priced_until_it_is_ticked(conn) -> None:
    oid = _order(conn)
    got = _items(conn, oid)
    assert [got[n]["unit_price"] for n in ("BL-1", "BL-2", "BL-3")] == [200, None, None]
    pv = dp.build(conn, oid, priced=True)
    assert pv.ok and not pv.auto_quote and "自动报价" not in pv.note


def test_ticked_fills_only_the_rows_without_a_price(conn) -> None:
    oid = _order(conn)
    assert dp.save_edit(conn, oid, OPTION, "1") == ""
    assert dp.auto_quote_on(dp.load_edits(conn, oid))
    got = _items(conn, oid)
    assert got["BL-1"]["unit_price"] == 200, "原件写了价的一个不动"
    assert got["BL-2"]["unit_price"] == 300
    assert got["BL-2"]["amount"] == pytest.approx(round(got["BL-2"]["area_m2"] * 300, 2))
    assert got["BL-3"]["unit_price"] is None, "价目表里没有、成本模型也没有：照旧空着"
    pv = dp.build(conn, oid, priced=True)
    assert pv.ok and pv.auto_quote
    assert "自动报价补了 1 行单价" in pv.note and "1 行价目表与成本模型都算不出" in pv.note
    # 不勾回去：一行都不补
    dp.save_edit(conn, oid, OPTION, "")
    assert _items(conn, oid)["BL-2"]["unit_price"] is None


def test_the_total_is_given_once_every_row_has_a_price(conn) -> None:
    oid = _order(conn)
    conn.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(1, '8钢', 150)")
    conn.commit()
    dp.save_edit(conn, oid, OPTION, "1")
    data, _v, _k = dp.collect(conn, oid, "order", edits=dp.load_edits(conn, oid), priced=True)
    amounts = [it["amount"] for it in data["items"]]
    assert None not in amounts
    assert data["total_amount"] == pytest.approx(round(sum(amounts), 2))


def test_a_price_cell_the_person_touched_is_left_alone(conn) -> None:
    oid = _order(conn)
    dp.save_edit(conn, oid, OPTION, "1")
    ref = next(it["_ref"] for it in dp.collect(conn, oid, "contract", priced=True)[0]["items"]
               if it["glass_no"] == "BL-2")
    # 人把 BL-2 的单价清空了：自动报价不往回补
    dp.save_edit(conn, oid, {"kind": "item", "ref": ref, "role": "unit_price"}, "")
    assert _items(conn, oid)["BL-2"]["unit_price"] is None
    # 人填了 280：照人填的
    dp.save_edit(conn, oid, {"kind": "item", "ref": ref, "role": "unit_price"}, "280")
    assert _items(conn, oid)["BL-2"]["unit_price"] == 280


def test_a_renamed_product_is_priced_by_its_new_name(conn) -> None:
    oid = _order(conn)
    dp.save_edit(conn, oid, OPTION, "1")
    dp.save_edit(conn, oid, {"kind": "config", "key": "8钢"}, "6钢+12A+6钢")
    assert _items(conn, oid)["BL-3"]["unit_price"] == 300


def test_not_run_without_price_rights_for_outsource_or_without_the_pricing_page(conn, monkeypatch) -> None:
    oid = _order(conn)
    dp.save_edit(conn, oid, OPTION, "1")
    data, _v, _k = dp.collect(conn, oid, "contract", edits=dp.load_edits(conn, oid), priced=False)
    assert all(it["unit_price"] is None for it in data["items"])
    assert not dp.auto_quote_usable(priced=False)
    assert not dp.auto_quote_usable(priced=True, layout=dp.OUTSOURCE)
    assert dp.auto_quote_usable(priced=True, layout="statement")
    # 外协单的底子不补（那一张上的单价是进价）
    assert _items(conn, oid, auto_quote=False)["BL-2"]["unit_price"] is None
    # 岗位用不了报价：不补、不摆
    from bll.auth import features

    monkeypatch.setattr(features, "allowed", lambda key, ident=None: key != "pricing")
    assert not dp.auto_quote_usable(priced=True)
    assert _items(conn, oid)["BL-2"]["unit_price"] is None


def test_signed_contract_tiers_are_never_priced_over() -> None:
    data = {"contract_items": [{"config": "6钢", "unit_price": None, "amount": None}],
            "items": [{"glass_no": "BL-1", "product_config": "6钢", "unit_price": None, "_ref": "line:1"}]}
    assert dp._auto_quote(None, 1, data, {}) == ""  # noqa: SLF001 - 一个库都不碰就回来了
    assert data["items"][0]["unit_price"] is None


def test_the_option_only_goes_into_the_contract_preview_row(conn) -> None:
    oid = _order(conn)
    assert dp.save_edit(conn, oid, OPTION, "1", layout=dp.OUTSOURCE) == ""
    assert not dp.auto_quote_on(dp.load_edits(conn, oid))
    assert dp.save_edit(conn, oid, {"kind": "option", "key": "别的"}, "1") == ""
    assert not dp.auto_quote_on(dp.load_edits(conn, oid))
