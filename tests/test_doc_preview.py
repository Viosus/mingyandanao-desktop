"""资源页「文件」页签下面那张合同预览的业务层（2026-11-04，`bll/inbox/doc_preview.py`）。

锁的是意图（用户原话：「在所有文件的下面会出现一张根据已有信息做的合同，合同上空着的格子标红，用户可以自行往合同里面
填字。虽然默认的是用合同格式预览，用户也需要能用其他的格式预览」）：
- 照这一单已有的数据拼厂里那几份真模板（合同附 / 不附明细、订单、对账单两种），缺什么空着、一个数不编；
- 空着、人能在这儿填的格子标出来（模板上的空、表体逐片的编号尺寸单价、产品名称、定金、提货方式），程序算的格子不标、不能填；
- 人填的字存进公司库那一行，几种版式共用，压过库里的、收件箱的；数字那几格要是数；
- 收件箱有着落的项补进空着的格子；料单与价档都没有时用收件箱从文本原件读到的逐行尺寸；
- 没有看价权限：预览里一个价钱都没有，单价那一列不能填，看价闸门出了这一段照旧拦。
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.inbox import doc_preview as dp  # noqa: E402
from tests.inbox_builders import add_file, add_material, add_order  # noqa: E402


@pytest.fixture
def conn(tmp_path, monkeypatch):
    from bll.store import db as db_mod

    path = str(tmp_path / "preview.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(path))
    c = real(path)
    yield c
    c.close()


def _order(conn, *, price=True) -> int:
    oid = add_order(conn, order_no="JX260814051", customer="山东冠鲁玻璃", project="冠鲁（A地块）")
    fid = add_file(conn, oid, "料单.xlsx", doc_kind="material_list")
    add_material(conn, oid, fid, [("6钢+12A+6钢", 1200, 800), ("6钢+12A+6钢", 900, 600), ("8钢", 500, 400)])
    if price:
        conn.execute("UPDATE material_lines SET unit_price = 200 WHERE glass_no = 'BL-1'")
        conn.commit()
    return oid


def _cells(sheet, **want):
    return [(pos, c) for pos, c in sorted(sheet.cells.items())
            if all(getattr(c, k) == v for k, v in want.items())]


def _texts(sheet) -> str:
    return "\n".join(c.text for c in sheet.cells.values())


def test_the_default_is_the_contract_with_its_detail_sheet(conn) -> None:
    oid = _order(conn)
    assert dp.layout_titles()[0][0] == "contract" == dp.DEFAULT_LAYOUT
    pv = dp.build(conn, oid, priced=True)
    assert pv.ok and pv.layout == "contract"
    assert [s.title for s in pv.sheets] == ["加工承揽合同", "明细"]
    contract, detail = pv.sheets
    assert "需方：山东冠鲁玻璃" in _texts(contract)
    # 空着、人能填的：提货方式、预付定金、需方落款那几格；交货时间那一格印的是空格模板，也算空
    blank = {c.key or c.role for _p, c in _cells(contract, blank=True)}
    assert {"delivery_mode", "deposit", "customer_tel", "customer_address", "delivery_date"} <= blank
    # 订单号那一格只认这一单的订单号，不能在这儿填（2026-10-23 只用订单号）
    assert not [c for _p, c in _cells(contract) if c.key == "contract_no" and c.editable]
    # 明细那一张：逐片能填，没单价的两片标红；面积（程序算的）不能填
    priced = [c for _p, c in _cells(detail, kind="item", role="unit_price")]
    assert len(priced) == 3 and sum(1 for c in priced if c.blank) == 2
    assert not [c for _p, c in _cells(detail, kind="item") if c.role in ("area", "amount")]
    assert {c.key for _p, c in _cells(detail, kind="config")} == {"6钢+12A+6钢", "8钢"}


def test_every_other_layout_renders_too(conn) -> None:
    oid = _order(conn)
    for key in dp.LAYOUTS:
        pv = dp.build(conn, oid, key, priced=True)
        assert pv.ok, (key, pv.said)
        assert pv.sheets and pv.blanks > 0
    flat = dp.build(conn, oid, "contract_flat", priced=True)
    assert len(flat.sheets) == 1 and "BL-3" in _texts(flat.sheets[0])
    order = dp.build(conn, oid, "order", priced=True)
    assert order.sheets[0].title == "订单"
    assert {c.key for _p, c in _cells(order.sheets[0], blank=True, kind="key")} >= {"salesman", "preparer"}


def test_the_statement_shows_the_computed_area_and_amount(conn) -> None:
    oid = _order(conn)
    pv = dp.build(conn, oid, "statement", priced=True)
    rows = ["|".join(pv.sheets[0].cells.get((r, c)).text if pv.sheets[0].cells.get((r, c)) else ""
                     for c in range(pv.sheets[0].n_cols)) for r in range(pv.sheets[0].n_rows)]
    bl1 = next(r for r in rows if "BL-1" in r)
    assert "=" not in bl1, "公式格摆算好的值，不摆公式原文"
    assert "0.9600" in bl1 and "192.00" in bl1


def test_formulas_are_evaluated_and_unknown_ones_stay_blank() -> None:
    raw = {(0, 0): 800, (0, 1): 1200, (0, 2): 1, (0, 3): "=IF(A1*B1/1000000<0.5,0.5*C1,A1*B1*C1/1000000)",
           (0, 4): 200, (0, 5): "=D1*E1", (1, 5): "=SUM(F1:F1)", (2, 0): "=MAX(0.2,0.5)*2",
           (3, 0): "=VLOOKUP(A1,B1:C1,1)", (4, 0): "=A5+1", (5, 0): "=F1-A99"}
    got = dp.eval_formulas(raw)
    assert got[(0, 3)] == pytest.approx(0.96)
    assert got[(0, 5)] == pytest.approx(192.0)
    assert got[(1, 5)] == pytest.approx(192.0)
    assert got[(2, 0)] == pytest.approx(1.0)
    assert got[(3, 0)] is None, "认不出的公式不拿猜的数顶"
    assert got[(4, 0)] is None, "引用自己算不出"
    assert got[(5, 0)] is None, "引用空格子：缺值，不当 0"


def test_what_a_person_types_in_is_kept_and_shared_across_layouts(conn) -> None:
    oid = _order(conn)
    assert dp.save_edit(conn, oid, {"kind": "item", "ref": "line:2", "role": "unit_price"}, "300") == ""
    assert dp.save_edit(conn, oid, {"kind": "key", "key": "delivery_date"}, "2026-12-01") == ""
    assert dp.save_edit(conn, oid, {"kind": "key", "key": "customer_tel"}, "13800000000") == ""
    assert dp.save_edit(conn, oid, {"kind": "field", "key": "delivery_mode"}, "甲方自提") == ""
    assert dp.save_edit(conn, oid, {"kind": "config", "key": "8钢"}, "8mm超白钢化") == ""
    assert dp.save_edit(conn, oid, {"kind": "field", "key": "deposit"}, "1000") == ""
    flat = dp.build(conn, oid, "contract_flat", priced=True).sheets[0]
    text = _texts(flat)
    assert "2026 年 12 月 01 日" in text and "电  话：13800000000" in text
    assert "产品名称：8mm超白钢化" in text and "自提 （√）" in text
    bl2 = next(c for _p, c in _cells(flat, kind="item", ref="line:2", role="unit_price"))
    assert bl2.text == "300.00" and not bl2.blank
    assert "162.00" in text, "改了单价金额照面积 × 单价重算"
    deposit = next(c for _p, c in _cells(flat, kind="field", key="deposit"))
    assert deposit.text == "1000.00" and not deposit.blank
    # 换成订单看：交货日期还是人填的那一个
    order = dp.build(conn, oid, "order", priced=True).sheets[0]
    assert "2026 年 12 月 01 日" in _texts(order)


def test_number_cells_only_take_numbers_and_fixed_keys_are_not_written(conn) -> None:
    oid = _order(conn)
    assert dp.save_edit(conn, oid, {"kind": "item", "ref": "line:1", "role": "height"}, "约一米二") == \
        "「约一米二」不是数，没有改。"
    assert dp.save_edit(conn, oid, {"kind": "field", "key": "deposit"}, "一千") == "「一千」不是数，没有改。"
    dp.save_edit(conn, oid, {"kind": "key", "key": "contract_no"}, "HT-999")
    assert dp.load_edits(conn, oid)["items"] == {} and "contract_no" not in dp.load_edits(conn, oid)["keys"]
    text = _texts(dp.build(conn, oid, "contract_flat", priced=True).sheets[0])
    assert "HT-999" not in text and "合同号：JX260814051" in text


def test_inbox_values_fill_blank_cells_but_never_override(conn, monkeypatch) -> None:
    from bll.inbox import handoff

    oid = _order(conn)
    got = {"delivery_date": "2026-11-30", "contact_phone": "13900001111", "customer": "别家",
           "edge": "精磨四边", "packaging": "铁架裸片"}
    monkeypatch.setattr(handoff, "item_value", lambda item, settings=None: got.get(item.spec.key, ""))
    res = SimpleNamespace(items=[SimpleNamespace(spec=SimpleNamespace(key=k)) for k in got], products=[])
    text = _texts(dp.build(conn, oid, "contract_flat", inbox=res, priced=True).sheets[0])
    assert "2026 年 11 月 30 日" in text and "电  话：13900001111" in text
    assert "需方：山东冠鲁玻璃" in text and "别家" not in text, "库里有的客户名不被收件箱的顶掉"
    assert "磨边：精磨四边" in text and "包装：铁架裸片" in text, "原文没有一句加工要求时补下单信息"
    # 人填的压过收件箱的
    dp.save_edit(conn, oid, {"kind": "key", "key": "delivery_date"}, "2026-12-08")
    text = _texts(dp.build(conn, oid, "contract_flat", inbox=res, priced=True).sheets[0])
    assert "2026 年 12 月 08 日" in text and "2026 年 11 月 30 日" not in text


def test_inbox_rows_become_the_body_when_there_is_no_material_list(conn) -> None:
    from bll.inbox.products import Piece

    oid = add_order(conn, order_no="JX1", customer="某某", project="")
    res = SimpleNamespace(items=[], products=[
        Piece(name="6钢", no="A1", width="1200", height="800", qty="2", row=True),
        Piece(name="6钢", no="A2", width="900", height="600", qty="1", row=True, review=True),
    ])
    sheet = dp.build(conn, oid, "contract_flat", inbox=res, priced=True).sheets[0]
    text = _texts(sheet)
    assert "A1" in text and "A2" not in text, "扫描件抄来的（要人核的）不当表体"
    a1 = next(c for _p, c in _cells(sheet, kind="item", role="height"))
    assert a1.text == "800" and a1.ref == "ai:0"
    assert "1.9200" in text, "面积由程序按 高 × 宽 × 数量 算"


def test_no_price_account_sees_no_price_and_cannot_type_one(conn, monkeypatch) -> None:
    from bll import exports_contract

    oid = _order(conn)
    dp.save_edit(conn, oid, {"kind": "field", "key": "deposit"}, "1000")
    monkeypatch.setattr("bll.auth.service.can_see_price", lambda *a, **k: False)
    for key in dp.LAYOUTS:
        pv = dp.build(conn, oid, key)
        assert pv.ok and not pv.priced, (key, pv.said)
        text = "\n".join(_texts(s) for s in pv.sheets)
        assert "200.00" not in text and "192.00" not in text and "1000.00" not in text, key
        for s in pv.sheets:
            assert not _cells(s, kind="item", role="unit_price"), key
            assert not _cells(s, kind="field", key="deposit"), key
    with pytest.raises(PermissionError):
        exports_contract.require_price_permission()      # 出了预览那一段，看价闸门照旧拦


def test_area_and_amount_are_derived_when_the_list_had_no_area_column(conn) -> None:
    """料单没有面积那一列：面积按 高 × 宽 × 数量 算、有单价再算金额（同整理页 `price_fill`），没单价的金额照旧空着。"""
    oid = _order(conn)
    sheet = dp.build(conn, oid, "contract_flat", priced=True).sheets[0]
    rows = ["|".join(sheet.cells.get((r, c)).text if sheet.cells.get((r, c)) else "" for c in range(sheet.n_cols))
            for r in range(sheet.n_rows)]
    bl1 = next(r for r in rows if r.startswith("BL-1|"))
    bl2 = next(r for r in rows if r.startswith("BL-2|"))
    assert "0.9600" in bl1 and "192.00" in bl1
    assert "0.5400" in bl2 and bl2.endswith("||"), "没单价：面积照算、金额空着（不当 0）"


def test_a_missing_order_says_so(conn) -> None:
    pv = dp.build(conn, 9999, priced=True)
    assert not pv.ok and pv.said


def test_rendering_outside_the_preview_records_nothing(conn, tmp_path) -> None:
    """没开预览时渲染器逐字照旧：不记格子、不套人填的字。"""
    from bll import exports_piece_sheet as sheet
    from bll.exports_contract_xls import render_contract_flat_sheet
    from bll.exports_order import collect_order_sheet

    oid = _order(conn)
    data, _ = collect_order_sheet(conn, oid)
    assert sheet._PREVIEW.get() is None       # noqa: SLF001
    out, _missing, _note = render_contract_flat_sheet(data, {}, out_path=tmp_path / "a.xlsx", allow_empty=True)
    assert Path(out).is_file() and sheet._PREVIEW.get() is None   # noqa: SLF001


# ---------------------------------------------------------------- 底子是整理功能填出来的那一份（2026-11-21）

FILLED = {"data": {"customer": "整理功能填的需方",
                   "items": [{"glass_no": "F-1", "product_config": "10mm超白钢化", "height_mm": 2000, "width_mm": 1000,
                              "qty": 1, "area_m2": 2.0, "unit_price": 300, "amount": 600.0},
                             {"glass_no": "F-1", "product_config": "10mm超白钢化", "height_mm": 1500, "width_mm": 1000,
                              "qty": 2, "area_m2": 3.0, "unit_price": 300, "amount": None}],
                   "total_qty": 3, "total_area": 5.0, "total_amount": None},
          "values": {"customer": "整理功能填的需方"}, "bubbles": "", "made_at": "2026-11-21 10:00:00"}


def test_a_filled_base_replaces_the_library_rows(conn) -> None:
    oid = _order(conn)
    pv = dp.build(conn, oid, "contract_flat", priced=True, edits={}, filled=FILLED)
    assert pv.ok and pv.filled and pv.made_at == "2026-11-21 10:00:00"
    text = _texts(pv.sheets[0])
    assert "F-1" in text and "整理功能填的需方" in text
    assert "BL-1" not in text                                               # 库里料单那几行不再拼进来
    # 整理功能故意空着的金额不由预览补出来（`_fill_derived` 不跑）
    cells = [c for c in pv.sheets[0].cells.values() if c.kind == "item" and c.ref == "fill:F-1#1"]
    assert cells, "同编号的第二行按「第几个」认"


def test_edits_land_on_the_filled_rows_and_blank_cells_take_the_library_values(conn, monkeypatch) -> None:
    oid = _order(conn)
    monkeypatch.setattr(dp, "_form_values", lambda *a, **k: {"customer": "库里的需方", "customer_tel": "0531-1"})
    dp.save_edit(conn, oid, {"kind": "item", "ref": "fill:F-1#0", "role": "qty"}, "3")
    pv = dp.build(conn, oid, "contract_flat", priced=True, filled=FILLED)
    text = _texts(pv.sheets[0])
    assert "整理功能填的需方" in text and "库里的需方" not in text           # 底子写了的不被库里的顶掉
    assert "0531-1" in text                                                 # 底子空着的格子照库里的补
    qty = [c for c in pv.sheets[0].cells.values() if c.ref == "fill:F-1#0" and c.role == "qty"]
    assert qty and qty[0].text.strip().startswith("3")


def test_library_values_never_shadow_what_the_filled_base_wrote_under_another_key(conn, monkeypatch) -> None:
    """2026-12-03 用户「合同预览里出文件的和整理功能出的有时候不一样」：整理功能把订货时间、项目名称写在取数那一格
    （`data.order_date` / `data.project_name`），表单那一格（`sign_date` / `project_name`）空着；预览原先按表单的键看是空的、
    拿库里订单上那一格补上，渲染器又先认表单值——整理功能读出来的日子与项目名被库里的顶掉。"""
    import copy

    oid = _order(conn)
    filled = copy.deepcopy(FILLED)
    filled["data"].update(order_date="2026-11-20", project_name="整理功能读的项目")
    monkeypatch.setattr(dp, "_form_values", lambda *a, **k: {"sign_date": "2026-08-14", "project_name": "库里的项目",
                                                              "customer_tel": "0531-1"})
    data, values = dp._from_filled(conn, oid, "contract", filled)                # noqa: SLF001
    assert "sign_date" not in values and "project_name" not in values
    assert values["customer_tel"] == "0531-1"                                  # 真空着的格照旧补
    pv = dp.build(conn, oid, "contract_flat", priced=True, edits={}, filled=filled)
    text = _texts(pv.sheets[0])
    assert "整理功能读的项目" in text and "库里的项目" not in text
    assert "2026 年 11月 20日" in text or "2026年11月20日" in text.replace(" ", "")


def test_no_price_account_never_uses_the_filled_base(conn) -> None:
    oid = _order(conn)
    pv = dp.build(conn, oid, "contract_flat", priced=False, edits={}, filled=FILLED)
    assert pv.ok and not pv.filled and "F-1" not in _texts(pv.sheets[0])


def test_saving_carries_the_bubbles_pdf(conn, tmp_path, monkeypatch) -> None:
    from bll.store import blobs

    monkeypatch.setattr(blobs, "upload_file", lambda *a, **k: (None, "云存储没配"), raising=False)
    oid = _order(conn)
    pv = dp.build(conn, oid, "contract_flat", priced=True, edits={}, filled=FILLED)
    pic = tmp_path / "图.pdf"
    pic.write_bytes(b"%PDF-1.4")
    ok, said = dp.save_into_order(conn, oid, pv.path, name="JX_合同", layout="contract_flat", extra=str(pic))
    kinds = [r[0] for r in conn.execute("SELECT doc_kind FROM files WHERE order_id = ? AND doc_kind = 'converted'",
                                        (oid,))]
    assert ok and len(kinds) == 2 and "编号对照图" in said, said
