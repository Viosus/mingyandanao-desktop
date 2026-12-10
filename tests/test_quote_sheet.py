"""整理页「报价单」（2026-11-28，`bll/formats/quote_sheet` + `bll/exports_quote_sheet` + `any_export._plan_quote`）。

用户：「现在整理功能需要保证两个格式能转：一个是外协单，一个是报价单。需要保证双端都能做。」拍板三条：原件没写价的照价目表补、
还算不出的问人；Word 和 Excel 都出；一种产品一行。钉的是：
- 第二个框里「转 Excel」「转 Word」下面都有「报价单」，两个键出两种文件，走「填 → 问缺漏 → 落文件」那条、照合同的规则；
  图纸放进来转 Word 报价单照样能转；
- 逐片按（产品名称, 单价）并成一行：尺寸取面积最大的那一片的原值（宽×高），弯玻璃另起一行「R≥最小半径」；面积照逐片加，
  有一片缺面积就空着；单价原件写了照原件、人答的填进那一种、还空着的照价目表补（标出补了几种）；
- 「注」那一句照合同那一份拼（价格说明、包装与提货、附加计费），什么都拼不出只剩模板上那半句；
- 确认窗只问报价单用得着的：逐片那几格、单价、客户、联系人、联系电话、有效期（程序规则预填了标本厂缺省）；
- 没有看价权限在填表那一步就停；
- 模板里只有占位格与那张 logo 占位图（页眉里的），不写哪一家厂的字；页眉 logo 照本厂资料换上或拿掉。
零模型（填表那一步打桩）、临时库。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.formats import planner  # noqa: E402
from bll.formats import quote_sheet as qs  # noqa: E402

CURVED = "8mm超白钢化+1.52PVB+8mm超白双银Low-E钢化+12Ar暖边条+12mm超白钢化"
FLAT = "6mm超白钢化+12A+6mm超白钢化"
PROF = {"name": "某某玻璃有限公司", "address": "某省某市某路1号", "phone": "0000-1234567"}


@pytest.fixture
def factory(monkeypatch):
    from bll import company

    monkeypatch.setattr(company, "load_company_config", lambda: dict(PROF))
    return PROF


def _items() -> list[dict]:
    return [
        {"glass_no": "BL-1\nR4000", "product_config": CURVED, "height_mm": 3270, "width_mm": 3890, "qty": 2,
         "area_m2": 25.4406, "unit_price": 739},
        {"glass_no": "BL-2\nR4500", "product_config": CURVED, "height_mm": 3000, "width_mm": 3500, "qty": 3,
         "area_m2": 31.5, "unit_price": 739},
        {"glass_no": "BL-3", "product_config": CURVED, "height_mm": 2000, "width_mm": 2000, "qty": 1,
         "area_m2": 4.0, "unit_price": 781},
        {"glass_no": "C-1", "product_config": FLAT, "height_mm": 1500, "width_mm": 1200, "qty": 4,
         "area_m2": 7.2, "unit_price": None},
    ]


# ---------------------------------------------------------------- 第二个框与分路

def test_both_targets_list_the_quote_and_route_it_as_a_doc_plan() -> None:
    from bll.formats import any_export

    assert planner.QUOTE == any_export.QUOTE_LAYOUT and planner.QUOTE_WORD == any_export.QUOTE_WORD_LAYOUT
    box = planner.Box(primary="x.txt", kinds=("text",), layouts=[])
    xlsx = [(k, n) for k, n, _ok in planner.options_for(box, "xlsx")]
    docx = [(k, n) for k, n, _ok in planner.options_for(box, "docx")]
    assert (planner.QUOTE, "报价单") in xlsx and (planner.QUOTE_WORD, "报价单") in docx
    assert planner.QUOTE not in [k for k, _n in docx] and planner.QUOTE_WORD not in [k for k, _n in xlsx]
    assert xlsx.index((planner.OUTSOURCE, "外协单")) < xlsx.index((planner.QUOTE, "报价单"))
    pdf = [k for k, _n, _ok in planner.options_for(box, "pdf")]
    assert planner.QUOTE not in pdf and planner.QUOTE_WORD not in pdf
    assert planner.is_doc_plan("xlsx", planner.QUOTE) and planner.is_doc_plan("docx", planner.QUOTE_WORD)
    assert not planner.is_doc_plan("docx", planner.QUOTE) and not planner.is_doc_plan("xlsx", planner.QUOTE_WORD)
    assert planner.route(box, "xlsx", planner.QUOTE).kind == "content"
    assert planner.route(box, "docx", planner.QUOTE_WORD).args == ("docx", planner.QUOTE_WORD)
    assert planner.doc_label(planner.QUOTE) == "Excel（报价单）"
    assert planner.doc_label(planner.QUOTE_WORD) == "Word（报价单）"
    assert planner.rules_scope(box, "docx", planner.QUOTE_WORD, blocked="").layout == "contract"
    assert planner.notes_used(planner.route(box, "xlsx", planner.QUOTE))


def test_a_drawing_can_be_turned_into_a_word_quote_but_not_a_plain_word_file() -> None:
    from types import SimpleNamespace

    sniff = SimpleNamespace(kind="drawing", zh="CAD 图纸", is_pdf=False, is_image_like=False, why="")
    box = planner.Box(primary="a.dwg", sniff=sniff, kinds=("drawing",), layouts=[])
    assert planner.convert_blocked(box, "docx", planner.QUOTE_WORD) == ""
    assert planner.convert_blocked(box, "docx", "") != ""
    assert planner.route(box, "docx", planner.QUOTE_WORD).kind == "content"


# ---------------------------------------------------------------- 一种产品一行

def test_pieces_are_grouped_per_product_and_price() -> None:
    rows = qs.group_rows(_items())
    assert [(r.name, r.unit_price) for r in rows] == [(CURVED, 739), (CURVED, 781), (FLAT, None)]
    first = rows[0]
    assert first.size == "3890×3270\nR≥4000", "面积最大那一片的原值（宽×高），弯的写最小半径"
    assert first.area == pytest.approx(56.94)
    assert rows[1].size == "2000×2000" and rows[1].area == 4.0
    assert rows[2].size == "1200×1500"


def test_a_missing_area_leaves_the_group_area_blank_and_exact_areas_are_summed() -> None:
    items = _items()
    items[1]["area_m2"] = None
    assert qs.group_rows(items)[0].area is None
    items = _items()
    items[0]["_area_exact"] = 25.44
    assert qs.group_rows(items)[0].area == pytest.approx(56.94)


def test_a_glass_number_starting_with_r_is_not_a_radius() -> None:
    rows = qs.group_rows([{"glass_no": "R1-01", "product_config": FLAT, "width_mm": 1000, "height_mm": 800,
                           "qty": 1, "area_m2": 0.8, "unit_price": 200}])
    assert rows[0].size == "1000×800"


def test_signed_price_tiers_are_used_when_there_are_no_pieces() -> None:
    rows = qs.group_rows([], [{"config": FLAT, "size_tier": "3米以内", "area_m2": 120.5, "unit_price": 210}])
    assert [(r.name, r.size, r.area, r.unit_price) for r in rows] == [(FLAT, "3米以内", 120.5, 210)]


def test_prices_answered_by_the_person_then_from_the_price_book(monkeypatch) -> None:
    calls: list = []

    def fake_price_rows(rows, tables, params=None, today=None):
        calls.append([r["glass_no"] for r in rows])
        return [300.0 if r["product_config"] == FLAT else None for r in rows], [None] * len(rows)

    monkeypatch.setattr(qs, "price_rows", fake_price_rows)
    data = {"items": _items()}
    got = qs.priced_items(data, tables=object())
    assert [it["unit_price"] for it in got][-1] == 300.0 and got[-1]["_by_book"]
    assert data["items"][-1]["unit_price"] is None, "取数那一份不改"
    asked = qs.priced_items(data, tables=object(), answers={"quote_price:0": "260"},
                            sources={"quote_price:0": FLAT})
    assert asked[-1]["unit_price"] == 260 and not asked[-1].get("_by_book")
    assert calls == [["C-1"]], "人答了的那一种不再去对价目表"
    none = qs.priced_items(data, tables=None)
    assert none[-1]["unit_price"] is None


def test_price_rows_uses_the_quote_engine_on_a_real_price_book(tmp_path, monkeypatch) -> None:
    from bll.store import db as db_mod

    path = str(tmp_path / "q.db")
    conn = db_mod.connect(path)
    conn.execute("INSERT INTO price_books(name, enabled) VALUES('标准价目表', 1)")
    book = int(conn.execute("SELECT id FROM price_books").fetchone()["id"])
    conn.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(?, ?, 300)", (book, FLAT))
    conn.commit()
    tables = qs.load_tables(conn, customer="不认识的客户")
    conn.close()
    prices, _extras = qs.price_rows(_items(), tables)
    assert prices[-1] == 300.0 and prices[0] is None
    asks, sources = qs.price_asks(qs.priced_items({"items": _items()}, tables))
    assert asks == [] and sources == {}, "价目表补上了就不问"


# ---------------------------------------------------------------- 「注」那一句

def test_terms_come_from_the_contract_requirements_and_extras() -> None:
    data = {"items": [], "requirements": "成品质量符合国标。\n此单价含税。\n木箱包装，自提。",
            "contract_extras": [{"name": "调弧费共计2个", "qty": 2, "unit": "个", "unit_price": 500, "amount": 1000},
                                {"name": "运费", "qty": 1, "unit": "项", "unit_price": None, "amount": 800}]}
    values = {"requirements": data["requirements"]}
    assert qs.terms_text(data, values) == "以上单价为含税、木箱包装、出厂价，调弧费500元/个，运费800元。"
    data2 = {"items": [], "requirements": "此单价不含税。\n裸片，送至天津某工厂。"}
    assert qs.terms_text(data2, {"requirements": data2["requirements"]}) == "以上单价为不含税、裸片、送至天津某工厂。"
    assert qs.terms_text({"items": []}, {}) == ""


def test_bend_arc_fee_from_the_price_table_when_the_source_did_not_say_it() -> None:
    """有弯钢、价格表有调弧费、原件没写调弧：照员工的信义报价单接「弯钢调弧费500元/个」（2026-12-02）。"""
    from bll.quote_core.model import Tables

    tables = Tables(cost_cells=[{"charge": "bend_arc", "amount": 500, "rule_id": 1}])
    bent = {"items": [{"product_config": "8超白弯钢化+1.52PVB+8超白弯钢化"}], "requirements": "此单价含税。"}
    values = {"requirements": bent["requirements"]}
    assert qs.terms_text(bent, values, tables) == "以上单价为含税，弯钢调弧费500元/个。"
    flat = {"items": [{"product_config": "8超白钢化"}], "requirements": "此单价含税。"}
    assert qs.terms_text(flat, values, tables) == "以上单价为含税。"
    said = dict(bent, contract_extras=[{"name": "调弧费", "unit": "个", "unit_price": 600}])
    assert qs.terms_text(said, values, tables) == "以上单价为含税，调弧费600元/个。"   # 原件写了的不重复
    assert qs.terms_text(bent, values, None) == "以上单价为含税。"


def test_head_values_prefer_the_person_then_the_contract_then_the_rule() -> None:
    got = qs.head_values({"customer": "甲公司"}, answers={"salesman": "张三", "valid_days": "7天"},
                         defaults={"valid_days": "15"}, today="2026-11-28")
    assert got["customer"] == "甲公司" and got["salesman"] == "张三" and got["valid_days"] == "7"
    assert got["quote_date"] == "2026年11月28日"
    assert qs.head_values({}, defaults={"valid_days": "15"}, today="2026-11-28")["valid_days"] == "15"


# ---------------------------------------------------------------- 填表 → 问 → 落文件

def _contract_payload() -> str:
    return json.dumps({
        "doc_type": "加工承揽合同", "customer": "甲玻璃科技有限公司", "contract_no": None,
        "order_date": None, "delivery_date": None, "delivery_mode": "甲方自提",
        "requirements": "精磨四边。", "project_name": None,
        "items": [{"glass_no": "C-1", "product_config": "6超白钢+12A+6超白钢", "height_mm": 1500, "width_mm": 1200,
                   "qty": 4, "area_m2": None, "unit_price": None, "amount": None}],
        "extras": [], "total_amount": None, "deposit": None, "balance": None, "texts": [], "note": "",
    }, ensure_ascii=False)


SOURCE = "需方：甲玻璃科技有限公司\n6超白钢+12A+6超白钢 1200×1500 4片\n精磨四边，自提\n"


def _stub_model(monkeypatch) -> None:
    import bll.ai.llm_client as client
    from bll.ai.llm_client import ChatResult

    payload = _contract_payload()

    def fake_chat(messages, **kw):
        cb = kw.get("stream_cb")
        if cb is not None:
            cb(payload)
        return ChatResult(content=payload, finish_reason="stop")

    monkeypatch.setattr(client, "chat", fake_chat)


@pytest.mark.parametrize("key,suffix", [("quote", ".xlsx"), ("quote_word", ".docx")])
def test_fill_ask_and_land_both_formats(monkeypatch, tmp_path, factory, key, suffix) -> None:
    from bll import exports
    from bll.formats import any_export

    _stub_model(monkeypatch)
    monkeypatch.setattr(exports, "export_root", lambda: tmp_path / "exports")
    monkeypatch.setattr(any_export, "_quote_tables", lambda customer: None)
    src = tmp_path / "下单资料.txt"
    src.write_text(SOURCE, encoding="utf-8")
    plan = any_export.plan_doc_with_layout(src, layout_key=key)
    assert plan.ok and plan.kind == "quote" and plan.layout_key == key, plan.note
    asked = {k: label for k, label, _v in plan.asks}
    price_key = next(k for k in asked if k.startswith(qs.PRICE_ASK))
    assert asked[price_key].startswith("单价（6mm超白钢化")
    assert {"salesman", "salesman_tel", "valid_days"} <= set(asked)
    assert "customer" not in asked, "合同那一份填出了需方就不问"
    assert not any(k in asked for k in ("order_date", "delivery_date", "customer_address", "customer_bank"))
    path, said = any_export.render_plan(plan, filled={price_key: "260", "salesman": "张三",
                                                      "salesman_tel": "13900000000", "valid_days": "7"})
    assert path.endswith(suffix) and "报价单" in Path(path).name and "甲玻璃科技有限公司" in Path(path).name, said
    assert said.startswith("已按《报价单》的版式出好：1 种产品"), said
    text = _all_text(path)
    price = "260.00" if suffix == ".docx" else "260"           # Excel 那一格写的是数（显示格式两位小数）
    for want in ("报价单", "TO：甲玻璃科技有限公司", "6mm超白钢化", "1200×1500", "7.2", price, "有效期为7天",
                 "联系电话：13900000000", "张三", "某某玻璃有限公司", "地址：某省某市某路1号"):
        assert want in text, (want, text)
    assert "{{" not in text


def test_without_price_permission_the_plan_stops(monkeypatch, tmp_path) -> None:
    from bll import exports_contract
    from bll.formats import any_export

    _stub_model(monkeypatch)

    def deny():
        raise PermissionError("当前账号没有查看价格的权限，导不了带单价和金额的订单文书。")

    monkeypatch.setattr(exports_contract, "require_price_permission", deny)
    monkeypatch.setattr(any_export, "_quote_tables", lambda customer: pytest.fail("没权限不该去读价目表"))
    src = tmp_path / "a.txt"
    src.write_text(SOURCE, encoding="utf-8")
    plan = any_export.plan_doc_with_layout(src, layout_key="quote")
    assert not plan.ok and "价格的权限" in plan.note
    path, said = any_export.render_plan(plan)
    assert path == "" and "价格的权限" in said


def test_valid_days_rule_is_prefilled_as_a_factory_default(monkeypatch, tmp_path) -> None:
    from bll.formats import any_export
    from bll.formats.ai_form import FormResult
    from bll.rules import program

    assert program.validate("field_default", {"field": "valid_days", "value": "7"}) == []
    form = FormResult(ok=True, values={"customer": "甲公司"}, data={"items": _items()})
    form.field_defaults = {"valid_days": "7", "deposit_days": "3"}
    contract = any_export.DocPlan(layout_key="contract", title="合同", form=form, ok=True)
    monkeypatch.setattr(any_export, "plan_doc_with_layout",
                        lambda src, **kw: contract if kw.get("layout_key") == "contract" else None)
    monkeypatch.setattr(any_export, "_quote_tables", lambda customer: None)
    plan = any_export._plan_quote("x.txt", layout_key="quote")
    asked = {k: v for k, _l, v in plan.asks}
    assert asked["valid_days"] == "7" and plan.factory == {"valid_days": "7"} and "deposit_days" not in asked


# ---------------------------------------------------------------- 模板

def _all_text(path) -> str:
    p = Path(path)
    if p.suffix == ".docx":
        from docx import Document

        doc = Document(str(p))
        bits = [x.text for x in doc.paragraphs]
        for t in doc.tables:
            for r in t.rows:
                bits.extend(c.text for c in r.cells)
        for s in doc.sections:
            bits.extend(x.text for x in s.header.paragraphs)
            bits.extend(x.text for x in s.footer.paragraphs)
        return "\n".join(bits)
    from openpyxl import load_workbook

    ws = load_workbook(str(p)).active
    return "\n".join(str(c.value) for row in ws.iter_rows() for c in row if c.value is not None)


def test_templates_carry_only_placeholders_and_one_logo_placeholder() -> None:
    from docx import Document

    from bll import company_logo

    for name in ("报价单.docx", "报价单.xlsx"):
        text = _all_text(ROOT / "templates" / name)
        for key in qs.HEAD_KEYS:
            assert "{{%s}}" % key in text, (name, key)
        for key in ("name", "size", "area", "unit_price", "remark"):
            assert "{{row.%s}}" % key in text, (name, key)
        assert "{{company_name}}" in text and "{{company_address}}" in text
    doc = Document(str(ROOT / "templates" / "报价单.docx"))
    marked = [d for root, _part in company_logo._stories(doc) for d in company_logo._marked_drawings(root)]
    pics = [d for root, _part in company_logo._stories(doc) for d in company_logo._picture_drawings(root)]
    assert len(marked) == 1 and marked == pics, "只有页眉里那一张 logo 占位图"


def test_generator_reproduces_the_shipped_templates(tmp_path) -> None:
    from tools import make_quote_templates as gen

    for name, make in (("报价单.docx", gen.make_docx), ("报价单.xlsx", gen.make_xlsx)):
        out = make(tmp_path / name)
        assert _all_text(out) == _all_text(ROOT / "templates" / name), name


def test_header_logo_is_swapped_in_or_removed(tmp_path, factory) -> None:
    import base64

    from docx import Document

    from bll import company_logo
    from bll.exports_quote_sheet import render_quote

    made = qs.Made(True, rows=[qs.QuoteRow(name=FLAT, size="1200×1500", area=7.2, unit_price=260)],
                   values=qs.head_values({"customer": "甲公司"}, today="2026-11-28"))
    out, _missing, _note = render_quote(made, fmt="docx", out_path=tmp_path / "a.docx")
    doc = Document(str(out))
    assert not [d for root, _p in company_logo._stories(doc) for d in company_logo._picture_drawings(root)]
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (4, 2), (200, 30, 30)).save(buf, "PNG")
    logo = buf.getvalue()
    prof = dict(PROF, logo=base64.b64encode(logo).decode())
    doc = Document(str(ROOT / "templates" / "报价单.docx"))
    assert company_logo.apply(doc, prof) is True
    header = doc.sections[0].header
    blips = [b for b in header._element.iter() if b.tag.endswith("}blip")]
    assert len(blips) == 1
    rid = blips[0].get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed")
    assert header.part.related_parts[rid].blob == logo


def test_excel_quote_shifts_the_rows_below_the_table(tmp_path, factory) -> None:
    from openpyxl import load_workbook

    from bll.exports_quote_sheet import render_quote

    rows = [qs.QuoteRow(name=CURVED, size="3890×3270\nR≥4000", area=56.94, unit_price=739),
            qs.QuoteRow(name=FLAT, size="1200×1500", area=7.2, unit_price=None)]
    made = qs.Made(True, rows=rows, values=qs.head_values({"customer": "甲公司"}, today="2026-11-28"), note="")
    out, missing, note = render_quote(made, fmt="xlsx", out_path=tmp_path / "a.xlsx")
    ws = load_workbook(str(out)).active
    names = [ws.cell(row=r, column=1).value for r in range(1, ws.max_row + 1)]
    i = names.index(CURVED)
    assert names[i + 1] == FLAT and ws.cell(row=i + 1, column=4).value == 739
    assert ws.cell(row=i + 2, column=4).value is None, "单价空着就空着"
    assert names[i + 2].startswith("注：") and names[-1].startswith("地址：")
    merged = {str(rng) for rng in ws.merged_cells.ranges}
    assert f"A{i + 3}:E{i + 3}" in merged, "表下面那几行的合并跟着往下挪"
    assert set(missing) == {"联系人", "联系电话", "有效期"} and "空着" in note
