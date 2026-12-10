"""能直接读的 Excel 料单，逐片明细由程序读、不经模型；合同上的钱取合同原件（2026-09-28）。

由来：第一次用真模型量「转格式到底忘了哪条」，冠鲁那一单（按价档签的 Excel 合同 + 带价料单）
三遍都只交回 73 行——料单里 BL-503 / BL-504 各写了两遍，模型照「同一片玻璃只列一次」删掉了一遍，
合计因此印不出来。用户拍板「都修，怎么稳妥怎么来」。这里锁：

1. 程序读料单**一行不删**（料单里写了两遍的照样两行）；同一批货的两种写法只留一份，
   不是同一批就并起来并说一声；
2. 合同上的钱只在「价档 + 附加计费」正好等于合计时才用，用的是原件上的数，不拿料单重算；
3. 模型改写玻璃配置名只许补规矩里说的那几个字，改到数字 / 括号 / 别的字就照原文印；
4. 填表时 items 由程序给、模型的 items 不采用，提示词里讲 items 怎么取的那一块换掉；
   没有能直接读的表时提示词与以前逐字相同；
5. 合同那一张在逐片没金额、手上又有签过字的价档时照价档摆；
6. 给模型的多文件规矩说死「同一份料单里写了两行的照原样两行都列」。
全程不打模型（conftest 钉成 mock，这里再把 `_ask` 换成假的）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.formats import ai_form, sheet_facts  # noqa: E402
from bll.formats.content import read_contents  # noqa: E402

SAMPLES = ROOT / "samples"
GUANLU = [SAMPLES / "26.8.13山东冠鲁昌平区北七家镇歇甲庄村(A地块.xls",
          SAMPLES / "26.8.13山东冠鲁歇甲城料单带单价.xls"]
JINCHANGDA = SAMPLES / "26.8.17金昌达合同带料钢均质夹胶.pdf"

#: 造料单用的三行：BL-503 写了两遍（尺寸数量都一样，同冠鲁那一单）
ROWS = [
    (1, "BL-501", "10超白（双银Low-E）+16Ar+10钢化", 1773.5, 5969, 1, 10.5860215, 10.5860215, 370),
    (2, "BL-503", "10超白（双银Low-E）+16Ar+10钢化", 1773.5, 5969, 2, 10.5860215, 21.172043, 370),
    (3, "BL-503", "10超白（双银Low-E）+16Ar+10钢化", 1773.5, 5969, 2, 10.5860215, 21.172043, 370),
]


def _make_list(path: Path, rows=ROWS, *, price: bool = True) -> Path:
    """造一份客户料单（表头照冠鲁那份：序号 / 玻璃编号 / … 次行「宽度 W / 高度 H」）。"""
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "1-玻璃单"
    ws.append(["采购订单(玻璃)"])
    ws.append(["项目名称：测试项目"])
    head = ["序号", "玻璃编号", "玻璃配置", "规格尺寸（mm）", "", "数量\n（块）",
            "单件面积\n（m2）", "总面积\n（m2）"] + (["单价"] if price else [])
    ws.append(head)
    ws.append(["", "", "", "宽度 W", "高度 H"])
    for seq, no, config, w, h, q, piece, total, unit in rows:
        ws.append([seq, no, config, w, h, q, piece, total] + ([unit] if price else []))
    wb.save(str(path))
    return path


# ---------------------------------------------------------------- 程序读逐片

def test_every_row_is_kept_including_a_row_written_twice(tmp_path) -> None:
    facts = sheet_facts.collect(read_contents([str(_make_list(tmp_path / "料单.xlsx"))]))
    assert facts.has_rows and len(facts.rows) == 3, "料单里写了两遍的那一行也要照样两行"
    assert [r["glass_no"] for r in facts.rows] == ["BL-501", "BL-503", "BL-503"]
    assert facts.rows[1]["area_m2"] == pytest.approx(21.172043)
    assert facts.rows[0]["amount"] is None, "客户料单没有金额列：空着，不拿面积 × 单价顶上"
    assert any(r.get("amount") is None for r in facts.rows) and facts.configs == [ROWS[0][2]]
    assert not facts.money, "没有合同，就没有合同上的钱"


def test_two_views_of_one_list_count_once_and_different_lists_are_joined(tmp_path) -> None:
    a = _make_list(tmp_path / "带价.xlsx")
    b = _make_list(tmp_path / "分单.xlsx", price=False)
    same = sheet_facts.collect(read_contents([str(a), str(b)]))
    assert len(same.rows) == 3 and same.row_files == ["带价.xlsx"], "带价版优先，分单只算一份"
    assert any("只算了一份" in n for n in same.notes), same.notes

    other = [(1, "BL-601", "8超白钢化", 1000, 2000, 1, 2.0, 2.0, 300)]
    c = _make_list(tmp_path / "另一批.xlsx", rows=other)
    joined = sheet_facts.collect(read_contents([str(a), str(c)]))
    assert [r["glass_no"] for r in joined.rows] == ["BL-501", "BL-503", "BL-503", "BL-601"]
    assert any("并在一起" in n and "一行都没删" in n for n in joined.notes), joined.notes


def test_files_the_program_cannot_read_leave_it_to_the_model(tmp_path) -> None:
    txt = tmp_path / "说明.txt"
    txt.write_text("BL-501 1773.5 5969 1", encoding="utf-8")
    facts = sheet_facts.collect(read_contents([str(txt)]))
    assert not facts.has_rows and not facts.notes


# ---------------------------------------------------------------- 合同上的钱

def _contract(total, *, extras_amount=120.0, deposit=19000.0):
    from schemas.order import Contract, ContractExtraRow, ContractPriceRow

    return Contract(
        price_rows=[ContractPriceRow(product_config="A", size_tier="6米以内具体尺寸见料单",
                                     area_m2=189.3, unit_price=370, amount=70041.0),
                    ContractPriceRow(product_config="B", area_m2=43.7, unit_price=275,
                                     amount=12017.5)],
        extra_rows=[ContractExtraRow(name="切边共计4个", qty=4, unit="个", unit_price=30,
                                     amount=extras_amount)],
        total_amount=total, total_area_m2=233.0, deposit=deposit, balance_due=None)


def test_contract_money_is_used_only_when_it_adds_up_to_the_cent() -> None:
    ok = sheet_facts.SheetFacts(rows=[{"amount": None}])
    sheet_facts._take_money([("合同.xls", _contract(82178.5))], ok)          # noqa: SLF001
    assert ok.money["total_amount"] == 82178.5 and ok.money["deposit"] == 19000.0
    assert len(ok.tiers) == 2 and ok.extras[0]["amount"] == 120.0 and not ok.notes

    off = sheet_facts.SheetFacts(rows=[{"amount": None}])
    sheet_facts._take_money([("合同.xls", _contract(82178.51))], off)        # noqa: SLF001
    assert not off.money and not off.tiers, "差一分也不用"
    assert any("对不上" in n and "没采用" in n for n in off.notes), off.notes

    gap = sheet_facts.SheetFacts(rows=[{"amount": None}])
    sheet_facts._take_money([("合同.xls", _contract(82178.5, extras_amount=None))], gap)  # noqa: SLF001
    assert not gap.money and any("没写金额" in n for n in gap.notes)

    two = sheet_facts.SheetFacts(rows=[{"amount": None}])
    sheet_facts._take_money([("甲.xls", _contract(82178.5)), ("乙.xls", _contract(82178.5))], two)  # noqa: SLF001
    assert not two.money and any("都像是合同" in n for n in two.notes)


# ---------------------------------------------------------------- 配置名护栏

def test_config_renames_may_only_add_the_allowed_characters() -> None:
    rows = [{"product_config": "15超白钢+18Ar暖边(结)+15超白钢"},
            {"product_config": "8超白+1.9PVB+8"},
            {"product_config": "6超白钢"}]
    answer = [
        {"原文": "15超白钢+18Ar暖边(结)+15超白钢", "写成": "15mm超白钢化+18Ar暖边(结)+15mm超白钢化"},
        {"原文": "8超白+1.9PVB+8", "写成": "8mm超白+1.52PVB+8mm"},        # 改了数字
        {"原文": "6超白钢", "写成": "6mm超白钢化（钢化）"},                   # 括号里添了原件没有的字
    ]
    n, rejected = sheet_facts.apply_config_names(rows, answer, cfg={})
    assert n == 2 and rows[0]["product_config"] == "15mm超白钢化+18Ar暖边(结)+15mm超白钢化"
    # 数字被改：模型那一份不采用；2026-10-23 起印的是程序写好的那一份（补了 mm），不再是一个字没动的原文
    assert rows[1]["product_config"] == "8mm超白+1.9PVB+8mm", "数字被改：照原件，程序补 mm"
    # 2026-10-19 起括号里原件没有的那一截去掉、别的照收（原先整条不采用）
    assert rows[2]["product_config"] == "6mm超白钢化"
    assert len(rejected) == 2 and any("没采用，照原件写成「8mm超白+1.9PVB+8mm」" in r for r in rejected) and any("去掉了" in r for r in rejected)
    assert sheet_facts.apply_config_names(rows, "不是列表") == (0, [])
    # 规矩里加了新的改写方式、配置里也加了：照配置认
    n, _ = sheet_facts.apply_config_names([{"product_config": "6钢"}], [{"原文": "6钢", "写成": "6mm超白钢化"}],
                                          cfg={"config_names": {"allowed_inserts": ["mm", "化", "超白"]}})
    assert n == 1


# ---------------------------------------------------------------- 填表

def _fake_ask(reply: dict, seen: dict):
    def ask(prompt, **kw):
        seen["prompt"] = prompt
        return dict(reply), ""
    return ask


def test_fill_uses_the_program_rows_not_the_models(tmp_path, monkeypatch) -> None:
    seen: dict = {}
    reply = {"customer": "测试需方", "items": [{"glass_no": "模型编的", "qty": 9}],
             "configs": [{"原文": ROWS[0][2], "写成": "10mm超白（双银Low-E）+16Ar+10mm钢化"}],
             "texts": [], "note": "料单"}
    monkeypatch.setattr(ai_form, "_ask", _fake_ask(reply, seen))
    content = read_contents([str(_make_list(tmp_path / "料单.xlsx"))])
    form = ai_form.fill_doc_form(content, "contract")
    assert form.ok and form.rows_from == "program"
    items = form.data["items"]
    assert [it["glass_no"] for it in items] == ["BL-501", "BL-503", "BL-503"], "模型给的那行不采用"
    assert {it["product_config"] for it in items} == {"10mm超白（双银Low-E）+16Ar+10mm钢化"}
    said = " ".join(form.flags)
    assert "程序直接从 Excel 料单读的" in said and "改写了 1 种写法" in said
    assert not any("原件里看着可能比这多" in f for f in form.flags), "程序读的逐片不报行数提醒"
    # 提示词：items 换成「留空 + 写配置」，讲 items 怎么取的那一块不出现
    assert "留空：逐片明细共 3 行" in seen["prompt"] and '"configs"' in seen["prompt"]
    assert "items 取**最细的那一份**" not in seen["prompt"]
    # 客户料单没有金额列、给了单价、没有合同：2026-10-12 起由程序按面积 × 单价算（用户「给了价格就自动计算」）
    # ——乘的是料单上那个面积，逐行五入留两位，合计是这几行加出来的
    assert [it["amount"] for it in items] == [3916.83, 7833.66, 7833.66]
    assert form.data["total_amount"] == pytest.approx(19584.15)
    assert "3 行金额按面积 × 单价算的（原件没写，程序算的）" in form.flags
    assert form.data["total_area"] == pytest.approx(10.5860215 + 21.172043 * 2, abs=1e-4)


def test_the_prompt_is_unchanged_when_nothing_is_read_by_the_program() -> None:
    plain, keys = ai_form._prompt("加工承揽合同", None, files=2)            # noqa: SLF001
    same, keys2 = ai_form._prompt("加工承揽合同", None, files=2,            # noqa: SLF001
                                  program=sheet_facts.SheetFacts())
    assert plain == same and keys == keys2
    assert ai_form._ITEMS_FIELD + ai_form._BODY_REST in plain                   # noqa: SLF001
    assert "items 取**最细的那一份**" in plain


def test_the_multi_file_rule_keeps_rows_written_twice_in_one_list() -> None:
    text = "".join(ai_form._MULTI_RULES[1])                                   # noqa: SLF001
    assert "照原样两行都列" in text and "不由你删" in text
    assert "同一片玻璃只列一次" not in text


# ---------------------------------------------------------------- 合同那一张

def test_the_summary_follows_the_signed_price_tiers_only_when_they_are_given() -> None:
    from bll.exports_piece_sheet import build_summary_rows

    items = [{"product_config": "A", "glass_no": "BL-1", "qty": 1, "area_m2": 2.0,
              "unit_price": 370, "amount": None}]
    tiers = [{"config": "A 全称", "size_tier": "6米以内具体尺寸见料单", "area_m2": 189.3,
              "unit_price": 370, "amount": 70041.0}]
    got = build_summary_rows({"items": items, "contract_items": tiers})
    assert [r.get("glass_no") for r in got if r["kind"] == "piece"] == ["6米以内具体尺寸见料单"]
    assert [r.get("amount") for r in got if r["kind"] == "piece"] == [70041]
    # 接单页那条路：有料单时从不给 contract_items——照旧按逐片并行
    plain = build_summary_rows({"items": items})
    assert [r.get("config") for r in plain if r["kind"] == "group"] == ["A"]


# ---------------------------------------------------------------- 真样本（开发机上才有）

@pytest.mark.skipif(not all(p.is_file() for p in GUANLU), reason="samples/ 里没有冠鲁那两份")
def test_guanlu_contract_plus_list_prints_the_signed_money(monkeypatch) -> None:
    seen: dict = {}
    monkeypatch.setattr(ai_form, "_ask", _fake_ask({"customer": "冠鲁", "texts": []}, seen))
    form = ai_form.fill_doc_form(read_contents([str(p) for p in GUANLU]), "contract")
    d = form.data
    assert len(d["items"]) == 75, "BL-503 / BL-504 写了两遍的那两行都在"
    assert d["total_amount"] == 622384.45 and d["deposit"] == 19000.0 and d["balance"] == 603384.45
    assert d["total_area"] == pytest.approx(1283.86) and d["total_qty"] == 194
    assert len(d["contract_items"]) == 8 and len(d["contract_extras"]) == 2
    assert any("取自合同原件" in f and "没有拿料单重算" in f for f in form.flags), form.flags


@pytest.mark.skipif(not JINCHANGDA.is_file(), reason="samples/ 里没有金昌达那份")
def test_a_factory_contract_pdf_gives_a_row_reference_and_nothing_else() -> None:
    content = read_contents([str(JINCHANGDA)])
    assert sheet_facts.pdf_row_reference(content) == 3
    assert not sheet_facts.collect(content).has_rows, "PDF 不当程序读的逐片用，只给个行数参照"
