"""比对组第二轮（2026-10-16 用户：「组和组之间是共存的关系，以后会有更多的组」）——拍板之后写死在程序里的那几处。

用户拍板（第一轮之后列的十三问）：5A 编号先取「标识」、不像编号才取分架编号；11C 彩釉没写哪一面在确认窗里问、不预填；
12A 一次放几份委外单就出几份合同；13C 合同填表改用强模型；3A 比对组存进公司库的规则样本、试规则时全部回归。
组4 另查出一处：订货明细上客户手画的三角（聊天里说「画三角是15厘」）抄字时被当成墨迹丢掉了。
全是合成样本，真实客户单据不进 git。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

openpyxl = pytest.importorskip("openpyxl")


@pytest.fixture(scope="module")
def app():
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _outsourcing(path: Path, *, no: str = "W0000-0001", mark: str = "126100000000001") -> Path:
    """委外订货单的样子（数字是编的）：表头有「分架编号」也有「标识」。"""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["委外订货单"])
    ws.append(["委外单位:", "某某玻璃有限公司", "委外单号:", no])
    ws.append(["分架编号", "序号", "宽度", "高度", "片数", "面积", "半径", "标识", "摘要"])
    ws.append(["产品名称", "15mm超白(半钢)/3.04PVB/15mm超白(半钢)"])
    ws.append(["1000.001.1", 3, 3000, 2000, 2, 12, None, mark, "某某"])
    ws.append(["小计", 2, 12, 1000, 12000, 900, 12900])
    wb.save(path)
    return path


# ---------------------------------------------------------------- 5A 编号先取「标识」

def _glass_nos(path: Path) -> list[str]:
    from tests.probes_column_map import read as parse_material_list

    ml = parse_material_list(str(path))
    return [line.glass_no for sheet in ml.sheets for line in sheet.lines]


def test_the_mark_column_is_the_glass_number_when_it_looks_like_one(tmp_path) -> None:
    assert _glass_nos(_outsourcing(tmp_path / "a.xlsx")) == ["126100000000001"]


@pytest.mark.parametrize("mark", ["/261007-J013-C2F1", "", "（无）"])
def test_a_mark_that_does_not_look_like_a_number_falls_back_to_the_rack_number(tmp_path, mark) -> None:
    assert _glass_nos(_outsourcing(tmp_path / "b.xlsx", mark=mark)) == ["1000.001.1"]


# ---------------------------------------------------------------- 13C 合同填表用强模型

def test_the_form_model_defaults_to_the_text_section_not_the_flash_model(monkeypatch) -> None:
    from bll.formats import ai_form

    # 老机器上那份 formats.yaml：只有 model.text: flash，没有 model.form
    monkeypatch.setattr(ai_form, "_cfg", lambda: {"model": {"text": "qwen3.8-flash", "thinking": False}})
    assert ai_form._text_model() == ""                               # 空 = llm.yaml text 段（max）
    monkeypatch.setattr(ai_form, "_cfg", lambda: {"model": {"text": "qwen3.8-flash", "form": "某个模型"}})
    assert ai_form._text_model() == "某个模型"


def test_filling_asks_the_model_named_by_model_form(monkeypatch) -> None:
    from bll.ai import llm_client
    from bll.formats import ai_form

    monkeypatch.setattr(ai_form, "_cfg", lambda: {"model": {"text": "qwen3.8-flash"}})
    seen = {}

    def fake_chat(messages, **kw):
        seen.update(kw)
        return SimpleNamespace(stopped=False, truncated=False, content='{"customer": null}')

    monkeypatch.setattr(llm_client, "chat", fake_chat)
    obj, err = ai_form._ask("题目", cfg=None, progress=None)
    assert err == "" or not err
    assert seen.get("model") == ""                                   # 不是 flash


def test_the_template_has_the_form_key_and_it_is_empty() -> None:
    import yaml

    data = yaml.safe_load((ROOT / "config" / "formats.example.yaml").read_text(encoding="utf-8"))
    assert data["model"]["form"] == ""
    assert data["model"]["text"] == ""                               # 整理成文那几条：2026-11-17 换 qwen4 时留空（= text 段）


# ---------------------------------------------------------------- 11C 「提到某几个字时」

_GLAZE = {"name": "彩釉面", "detect": ["彩釉面", "釉面在"], "mode": "ask_empty", "when": "mentions",
          "about": ["彩釉", "烤黑油"]}


def test_mentions_needs_its_words() -> None:
    from bll.rules import program

    assert not program.validate("when_missing", _GLAZE)
    bad = dict(_GLAZE, about=[])
    assert any("提到某几个字" in x for x in program.validate("when_missing", bad))
    title, body = program.render("when_missing", _GLAZE)
    assert "提到「彩釉」、「烤黑油」" in body and "问「彩釉面」" in body


def test_mentions_asks_only_when_the_words_are_there_and_the_face_is_not() -> None:
    from bll.rules import program

    rules = [("rule:1", "when_missing", _GLAZE)]
    items = [{"product_config": "15mm超白钢化"}]
    got = program.apply(rules, "精磨四边。\n彩釉：低温边部彩釉见图纸；", "聊天：15超白钢化彩釉", items, "contract")
    assert [a.name for a in got.asks] == ["彩釉面"] and got.asks[0].prefill == ""
    assert not program.apply(rules, "精磨四边。", "15超白钢化", items, "contract").asks          # 没提彩釉
    said = "彩釉：低温边部彩釉见图纸，彩釉面在室外看第二面；"
    assert not program.apply(rules, said, "", items, "contract").asks                         # 写了哪一面
    assert not program.apply(rules, "", "边底烤黑油", items, "contract").asks == []            # 原文里提到也算


# ---------------------------------------------------------------- 12A 几份委外单分开出

def test_two_outsourcing_orders_split_and_share_the_other_files(tmp_path) -> None:
    from bll.formats.order_split import outsourcing_no, split_by_order

    a = _outsourcing(tmp_path / "a.xlsx", no="W2610-0001")
    b = _outsourcing(tmp_path / "b.xlsx", no="W2610-0002")
    pic = tmp_path / "截图.png"
    pic.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 32)
    assert outsourcing_no(a) == "W2610-0001"
    assert outsourcing_no(pic) == ""
    groups = split_by_order([a, b, pic])
    assert [(no, [p.name for p in files]) for no, files in groups] == [
        ("W2610-0001", ["a.xlsx", "截图.png"]), ("W2610-0002", ["b.xlsx", "截图.png"])]


def test_one_order_or_two_copies_of_the_same_order_are_not_split(tmp_path) -> None:
    from bll.formats.order_split import split_by_order

    a = _outsourcing(tmp_path / "a.xlsx", no="W2610-0001")
    a2 = _outsourcing(tmp_path / "a2.xlsx", no="W2610-0001")
    assert split_by_order([a]) == [("", [a])]
    assert split_by_order([a, a2]) == [("", [a, a2])]


def test_plan_docs_makes_one_plan_per_order_and_tells_each_which_one(tmp_path, monkeypatch) -> None:
    from bll.formats import any_export

    a = _outsourcing(tmp_path / "a.xlsx", no="W2610-0001")
    b = _outsourcing(tmp_path / "b.xlsx", no="W2610-0002")
    calls = []

    def fake_plan(src, *, layout_key, scope="", **kw):
        calls.append(([Path(p).name for p in src], scope, kw.get("notes"), kw.get("order_no")))
        return any_export.DocPlan(layout_key=layout_key, ok=True)

    monkeypatch.setattr(any_export, "plan_doc_with_layout", fake_plan)
    plans = any_export.plan_docs_with_layout([a, b], layout_key="contract_flat", notes="临时",
                                             order_no="JX261016001")
    assert [p.outsource_no for p in plans] == ["W2610-0001", "W2610-0002"]
    # 几张委外单各出一份时「合同号」那一格一份都不印订单号（2026-10-23：程序不知道哪一份是哪一单）
    assert calls == [(["a.xlsx"], "W2610-0001", "临时", None), (["b.xlsx"], "W2610-0002", "临时", None)]
    calls.clear()
    one = any_export.plan_docs_with_layout([a], layout_key="contract_flat", order_no="JX261016001")
    assert len(one) == 1 and calls[0][1] == ""                          # 一份照旧，不带 scope
    assert calls[0][3] == "JX261016001", "一份时订单号照交过去"


def test_the_scope_rule_is_in_the_prompt_only_when_given() -> None:
    from bll.formats import ai_form

    with_scope, _ = ai_form._prompt("加工承揽合同", scope="W2610-0002")
    without, _ = ai_form._prompt("加工承揽合同")
    assert "只开委外单号 W2610-0002 那一张" in with_scope
    assert "委外单号" not in without


def test_the_format_page_renders_each_plan_and_lists_all_products(app, monkeypatch) -> None:
    from activity.format_activity import FormatActivity
    from bll.formats import any_export

    page = FormatActivity()
    page._exec_dialogs = False                                       # noqa: SLF001
    plans = [any_export.DocPlan(layout_key="contract_flat", title="加工承揽合同", ok=True, outsource_no="W1"),
             any_export.DocPlan(layout_key="contract_flat", title="加工承揽合同", ok=True, outsource_no="W2")]
    monkeypatch.setattr(any_export, "render_plan",
                        lambda plan, conn=None, filled=None, **k: (f"/x/{plan.outsource_no}.xlsx", "已出。"))
    monkeypatch.setattr(page, "_db_or_why", lambda: (None, ""))
    done = []
    monkeypatch.setattr(page, "_on_export_done", lambda path, said, label: done.append((path, said)))
    page._on_doc_planned(plans, "", "合同")                          # noqa: SLF001
    assert done == [("/x/W1.xlsx\n/x/W2.xlsx", "委外单 W1：已出。　委外单 W2：已出。")]


# ---------------------------------------------------------------- 组4：抄字时手画的记号也抄

def test_both_transcription_prompts_ask_for_handwritten_marks(monkeypatch) -> None:
    from bll.formats import ai_convert
    from bll.formats.content import Content

    prompts = []
    monkeypatch.setattr(ai_convert, "_ask_vision_x",
                        lambda prompt, images, **k: (prompts.append(prompt) or ({"text": "字"}, "", False)))
    monkeypatch.setattr(ai_convert, "_ask_text_x",
                        lambda prompt, **k: (prompts.append(prompt) or ({"text": "字"}, "", False)))
    ai_convert.extract_text(Content(ok=True, images=[b"png"]))
    ai_convert.extract_text(Content(ok=True, raw_pdf=("a.pdf", b"%PDF-")))
    assert len(prompts) == 2
    assert all(ai_convert.HANDWRITTEN_MARKS in p for p in prompts)
    assert "三角" in ai_convert.HANDWRITTEN_MARKS
    # 2026-12-14：条目编号照原件的样子抄、和后面那句同一行（用户：「1.、a. 抄出来千奇百怪，或者自己占一行」）
    assert all(ai_convert.LIST_NUMBERS in p for p in prompts)
    assert "同一行" in ai_convert.LIST_NUMBERS and "1." in ai_convert.LIST_NUMBERS


# ---------------------------------------------------------------- 3A 样本带临时信息、全部回归

def test_a_sample_keeps_its_notes(monkeypatch) -> None:
    from bll.knowledge import store
    from bll.rules import samples

    saved = {}
    monkeypatch.setattr(samples, "_file_exists", lambda conn, fid: True)
    monkeypatch.setattr(store, "add_page", lambda conn, page, updated_by="": (saved.setdefault("p", page), (True, "存了"))[1])
    ok, _said, _sid = samples.add(None, originals=[1, 2], human=3, layout="contract", notes="厚度以订货明细为准")
    assert ok
    body = json.loads(saved["p"].body)
    assert body["notes"] == "厚度以订货明细为准"
    got = samples._from_page(saved["p"])
    assert got.notes == "厚度以订货明细为准" and got.shown()["临时信息"] == "厚度以订货明细为准"
    samples.add(None, originals=[1], human=3, layout="contract")       # 不写临时信息：JSON 里没有这一格
    saved.clear()
    samples.add(None, originals=[1], human=3, layout="contract")
    assert "notes" not in json.loads(saved["p"].body)


def test_trial_converts_a_sample_with_its_notes(monkeypatch, tmp_path) -> None:
    from bll.formats import any_export
    from bll.rules import trial

    seen = {}

    def fake_plan(paths, *, layout_key, should_stop=None, notes=None, **kw):
        seen["notes"] = notes
        return any_export.DocPlan(ok=False, note="停在这儿")

    monkeypatch.setattr(any_export, "plan_doc_with_layout", fake_plan)
    trial.convert([str(tmp_path / "x.pdf")], "contract", notes="厚度以订货明细为准", out_path=tmp_path / "o.xlsx")
    assert seen["notes"] == "厚度以订货明细为准"


def test_regression_takes_all_samples_unless_turned_off() -> None:
    from bll.rules import trial

    assert trial.regress_count() == 20
    assert trial.regress_count({"rule_learn": {"regress_all": False}}) == 2
    # 装过 1.0.0 的机器上那份 knowledge.yaml 写着 regress_samples: 2、没有 regress_all：照样全部
    assert trial.regress_count({"rule_learn": {"regress_samples": 2}}) == 20


# ---------------------------------------------------------------- 3A 员工那份是扫描件：照原样抄成的 Excel 也读得出

def _laid_out_copy(path: Path) -> Path:
    """「照原样排版」抄出来的合同的样子：加工要求一行一格、「合 计」两个字和数字差一行、需方连着标签。"""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["L4"] = "某某玻璃有限责任公司加工承揽合同"
    ws["B8"] = "需方：某某客户有限公司"
    ws["X8"] = "合同号：20260000051-1"
    ws["A9"] = "订货时间：2026 年 10月 15日"
    ws["J10"] = "交货时间：2026 年 10月 25日"
    for col, text in (("A", "编号"), ("F", "高度H（mm）"), ("I", "宽度W（mm）"), ("J", "数 量/片"),
                      ("M", "面积/㎡"), ("N", "单价 元/㎡"), ("R", "金 额/元")):
        ws[f"{col}11"] = text
    ws["S12"] = "提货方式："
    ws["W12"] = "代办运输 （√）"
    ws["Y12"] = "自提 （ ）"
    ws["A14"] = "产品名称：19mm超白钢化"
    ws["S15"] = "加工要求："
    ws["F16"], ws["I16"], ws["J16"], ws["M16"], ws["N16"], ws["R16"] = 1620, 6810, 7, 77.2254, 180, 13900.57
    ws["S19"] = "精磨四边。"
    ws["S20"] = "成品质量符合国标。"
    ws["S21"] = "此单价含税含运费。"
    ws["T33"] = "公司名称：某某玻璃有限责任公司"
    ws["J36"], ws["M36"], ws["R36"] = 7, 77.2254, 13900.57
    ws["G37"], ws["H37"] = "合", "计"
    ws["A40"] = "付款方式"
    ws["F40"] = "预付定金：5000.00"
    ws["K41"] = "提(送)货前应结算货款："
    ws["N41"] = 8900.57
    wb.save(path)
    return path


def test_a_laid_out_copy_of_a_scanned_contract_reads_back(tmp_path) -> None:
    from bll.rules.contract_diff import read_contract

    doc = read_contract(_laid_out_copy(tmp_path / "copy.xlsx"))
    assert doc.head["customer"] == "某某客户有限公司"
    assert doc.head["pickup_method"] == "代办运输"
    assert doc.requirements == ["精磨四边。", "成品质量符合国标。", "此单价含税含运费。"]
    assert doc.totals["合计金额"] == pytest.approx(13900.57)
    assert doc.totals["合计数量"] == 7
    assert doc.totals["预付定金"] == pytest.approx(5000.0)
    assert doc.totals["应结算货款"] == pytest.approx(8900.57)


def test_a_normal_contract_is_not_touched_by_the_cell_reader(tmp_path, monkeypatch) -> None:
    """读得出的那几样一格不动：补读只补原来空着的。"""
    from bll.rules import contract_diff

    doc = contract_diff.ContractDoc(path=str(_laid_out_copy(tmp_path / "c.xlsx")), name="c")
    doc.head = {"customer": "原来读出的", "pickup_method": "自提"}
    doc.requirements = ["原来那一行"]
    doc.totals = {"合计金额": 1.0, "合计面积": 2.0, "合计数量": 3, "预付定金": 4.0, "应结算货款": 5.0}
    contract_diff._fill_from_cells(doc)
    assert doc.head["customer"] == "原来读出的" and doc.head["pickup_method"] == "自提"
    # 原来没读出的订货、交货时间按标签补上（2026-11-01 抬头按几种叫法认，`_HEAD_LABELS`）——补的是空着的，读出的一格不动
    assert doc.head["order_date"] == "2026 年 10月 15日" and doc.head["delivery_date"] == "2026 年 10月 25日"
    assert "project_name" not in doc.head, "表上没有的不编"
    assert doc.requirements == ["原来那一行"]
    assert doc.totals == {"合计金额": 1.0, "合计面积": 2.0, "合计数量": 3, "预付定金": 4.0, "应结算货款": 5.0}


def test_a_scanned_human_contract_is_copied_once_and_reused(tmp_path, monkeypatch) -> None:
    from bll.formats import pdf_excel
    from bll.parsers import pdf_contract
    from bll.rules import trial

    scan = tmp_path / "人工.pdf"
    scan.write_bytes(b"%PDF-1.4 scanned")
    monkeypatch.setattr(trial, "out_dir", lambda: tmp_path / "cache")
    monkeypatch.setattr(pdf_contract, "is_contract_pdf", lambda p: False)
    made = []

    def fake_export(src, conn=None, should_stop=None, **k):
        out = tmp_path / f"exp{len(made)}.xlsx"
        _laid_out_copy(out)
        made.append(out)
        return str(out), "已照原样转成 Excel"

    monkeypatch.setattr(pdf_excel, "export_pdf_same_xlsx", fake_export)
    first = trial.readable_human(str(scan))
    second = trial.readable_human(str(scan))
    assert first == second and first.endswith(".xlsx") and len(made) == 1
    plain = tmp_path / "人工.xlsx"
    _laid_out_copy(plain)
    assert trial.readable_human(str(plain)) == str(plain)              # 不是扫描件：照旧


# ---------------------------------------------------------------- 第二轮真跑照出来的三处（强模型填表之后）

def test_marks_and_units_are_cut_from_number_cells_only() -> None:
    from bll.formats import ai_form

    obj = {"items": [{"height_mm": "2684（画了三角）", "qty": "7块", "unit_price": "180元", "glass_no": "A（画了三角）"},
                     {"height_mm": "看不清（？）", "qty": "1（打勾）"}]}
    got = ai_form._strip_cell_marks(obj)
    assert got["items"][0] == {"height_mm": "2684", "qty": "7", "unit_price": "180", "glass_no": "A（画了三角）"}
    assert got["items"][1] == {"height_mm": "看不清（？）", "qty": "1"}            # 去了还不是数的照原样
    assert obj["items"][0]["height_mm"] == "2684（画了三角）"                      # 模型交回的那一份不动


@pytest.mark.parametrize("text, want", [
    ("19mm超白钢化原片；精磨四边。", "精磨四边。"),
    ("15mm超白原片；精磨四边。", "精磨四边。"),
    ("某某原片；精磨四边。", "某某原片；精磨四边。"),
    ("某某超白原片；精磨四边。", "某某超白原片；精磨四边。"),
    ("15mm超白原片。\n钢化：打CCC标+代码；", "钢化：打CCC标+代码；"),
    ("精磨四边。", "精磨四边。"),
])
def test_thickness_and_colour_are_not_a_sheet_brand(text, want) -> None:
    from bll.formats import ai_form

    assert ai_form._drop_spec_sheet(text) == want


@pytest.mark.parametrize("order_no", ["", "JX261016001"])
def test_an_outsourcing_number_is_not_the_contract_number(order_no) -> None:
    """2026-10-23 只用订单号：合同号整个不问模型，模型交回的委外单号进不了那一格；那一格是程序给的订单号（或空着）。"""
    from bll.formats import ai_form

    out = ai_form.FormResult()
    ai_form._build(out, {"contract_no": "W2610-0001", "items": []}, "contract_flat", [],  # noqa: SLF001
                   order_no=order_no)
    assert out.data["contract_no"] == out.values["contract_no"] == order_no


def test_a_rewritten_number_is_copied_as_the_new_one() -> None:
    from bll.formats import ai_convert

    assert "改过" in ai_convert.HANDWRITTEN_MARKS and "涂黑" in ai_convert.HANDWRITTEN_MARKS


def test_the_marks_reminder_follows_the_original_only_when_marks_were_copied() -> None:
    from bll.formats import ai_form

    assert "先按记号定每一行是哪一种" in ai_form.marks_tail("13 | D-XY-02 | 2684（画了三角） | 6588")
    assert ai_form.marks_tail("13 | D-XY-02 | 2684 | 6588 | 1（打勾）") == ""          # 打勾不算记号
    assert ai_form.marks_tail("") == ""


@pytest.mark.parametrize("added, ok", [
    ("裸片，送至天津。", True),          # 「含运送至天津」撑着「送至天津」，「裸片」是原件没写包装时的写法
    ("裸片，送货。", True),
    ("裸片，自提。", False),             # 原件没说自提、也没说出厂价
    ("木箱，送货。", False),             # 原件没提木箱
    ("珍珠棉+木箱，送至北京。", False),
    ("钢化：打客户自带标。", False),      # 别的行照旧要原件里逐字有
])
def test_the_review_may_add_back_the_package_line_built_from_fixed_words(added, ok) -> None:
    from bll.formats.rule_review import accept_change

    src = "19超白钢化 精磨边 天津工地 临时信息：19mm超白钢化，180/平方米，含税含运送至天津"
    old = "精磨四边。\n成品质量符合国标。\n此单价含税含运费。"
    assert accept_change(old, old + "\n" + added, src)[0] is ok


def _swap_case():
    orig = {"items": [{"height_mm": "6810", "width_mm": "1620"}, {"height_mm": "3880", "width_mm": "1855"}]}
    return orig


def test_the_review_may_swap_height_and_width_of_every_row_when_it_cites_one() -> None:
    from bll.formats.rule_review import Breach, merge_fix

    fixed = {"items": [{"height_mm": "1620", "width_mm": "6810"}, {"height_mm": "1855", "width_mm": "3880"}]}
    out, changed, _refused = merge_fix(_swap_case(), fixed, [Breach(rule="宽和高", field="items[0].height_mm",
                                                                     evidence="", why="")], source_text="x")
    assert out["items"] == fixed["items"] and len(changed) == 2


def test_a_half_swapped_fix_takes_only_the_cited_row_and_new_numbers_are_still_refused() -> None:
    from bll.formats.rule_review import Breach, merge_fix

    cite = [Breach(rule="宽和高", field="items[0].height_mm", evidence="", why="")]
    half = {"items": [{"height_mm": "1620", "width_mm": "6810"}, {"height_mm": "3880", "width_mm": "1855"}]}
    out, _c, _r = merge_fix(_swap_case(), half, cite, source_text="x")
    assert out["items"][0] == {"height_mm": "1620", "width_mm": "6810"}
    new_number = {"items": [{"height_mm": "1700", "width_mm": "6810"}, {"height_mm": "3880", "width_mm": "1855"}]}
    out, changed, _r = merge_fix(_swap_case(), new_number, cite, source_text="1700")
    assert out["items"][0] == {"height_mm": "6810", "width_mm": "1620"} and not changed


def test_an_amount_left_over_from_another_unit_price_is_cleared() -> None:
    """改单之后单价从 130 改成 80、模型把旧金额 875.65 照抄了——875.65 原件里有，原先照样放行。"""
    from bll.formats import form_check

    src = "D-XY-08 | 2356 | 2859 | 1 | 6.7358 | 130.00 | 875.65 |\n报价：10超白钢化4米以内80元一平方，15超白钢化130元"
    obj = {"items": [{"height_mm": "2356", "width_mm": "2859", "qty": "1", "area_m2": "6.7358",
                      "unit_price": "80", "amount": "875.65"},
                     {"height_mm": "2356", "width_mm": "2859", "qty": "1", "area_m2": "6.7358",
                      "unit_price": "130", "amount": "875.65"}]}
    form_check._check_items(obj, src, 0.005, form_check.VerifyReport())
    assert obj["items"][0]["amount"] is None                              # 按 130 算的金额配上了 80 的单价
    assert obj["items"][1]["amount"] == "875.65"                          # 单价对得上的照旧


def test_piece_rows_are_read_by_position_when_height_and_width_share_a_header_cell(tmp_path) -> None:
    """照原样抄出来的订货明细：「高度(mm) 宽度W(mm)」挤在一格里，按表头认不出列——按位置读（编号后面六个数）。"""
    from bll.rules.contract_diff import read_contract

    wb = openpyxl.Workbook()
    ws = wb.active
    ws["L4"] = "某某玻璃有限责任公司加工承揽合同"
    ws["A11"] = "编号"
    ws["S15"] = "加工要求:"
    ws["T19"] = "1、精磨直边，异形边粗磨。"
    detail = wb.create_sheet("第2页")
    detail["A8"], detail["B8"], detail["D8"] = "序号", "编号", "图号"
    detail["E9"] = "高度(mm) 宽度W(mm)"
    detail["A12"] = "产品名称：10mm超白钢化"
    detail.append([])
    for col, v in zip("ABDEGIKLM", [1, "B-XY-01", "JG-BL-001", 2489, 3183, 1, 7.9225, 80, 633.8]):
        detail[f"{col}13"] = v
    detail["A14"] = "小计"
    detail["I14"], detail["K14"], detail["M14"] = 1, 7.9225, 633.8
    detail["A15"] = "产品名称：15mm超白钢化"
    for col, v in zip("ABDEGIKLM", [2, "D-XY-02", "JG-BL-013", 2684, 6588, 1, 17.6822, 170, 3005.97]):
        detail[f"{col}16"] = v
    path = tmp_path / "copy.xlsx"
    wb.save(path)
    doc = read_contract(path)
    assert [(p.product, p.glass_no, p.height, p.width, p.qty, p.unit_price) for p in doc.pieces] == [
        ("10mm超白钢化", "B-XY-01", 2489.0, 3183.0, 1.0, 80.0), ("15mm超白钢化", "D-XY-02", 2684.0, 6588.0, 1.0, 170.0)]
    assert doc.requirements == ["1、精磨直边，异形边粗磨。"]                        # 条目比标题往右挪了一格


def test_rules_one_and_five_carry_the_changed_order_exception() -> None:
    """1A（2026-10-17 用户拍板「放开护栏」）：原文里后来写明改了单的，受影响的格子照改后的说法填、旧底单上的钱填 null。

    例外写进护栏本身（第 1、5 条与前言），体检拿规则对着查的也是这两句；原文之后重述的第 5 条同样带着它。
    """
    from bll.formats import ai_form
    from bll.rules import audit

    one, five = ai_form._BASE_RULES[0], ai_form._BASE_RULES[4]                    # noqa: SLF001
    assert one.startswith("每一格都逐字照抄原文") and "后来写明了改动的" in one
    assert "改动没说到的照旧逐字照抄" in one
    assert "一个都不要自己算" in five
    assert "改之前开出去的那份底单上的定金、余款、合计" in five and "填 null（程序按明细重算）" in five
    assert "改了单那一种填 null" in ai_form._RULES_PREAMBLE                          # noqa: SLF001
    guards = [g.text for g in audit.guardrails() if g.feature == "format"]
    assert any("改之前开出去的那份底单" in t for t in guards)
    assert "改之前开出去的那份底单" in ai_form.restate_tail()
