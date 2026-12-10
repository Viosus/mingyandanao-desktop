"""录进 ERP 2026-12-07 第 5 条的后一半（2026-12-08）：旗滨生产加工单上的产品结构代号照它的《ERP系统产品结构编码规则》写成
ERP 产品名再去对（`bll/terms/structure.py`、`terms.erp_name`），代号里的胶深是这一行自己的；信义的扫描件排成 Excel 之后
照「单据格式」读。假 ERP（`tests/erp_fake.py`），零联网。"""

from __future__ import annotations

import copy
import os
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bll.erp_api import new_product, order_push  # noqa: E402
from bll.erp_api.session import ErpSession  # noqa: E402
from bll.terms import library as terms  # noqa: E402
from bll.terms.structure import qibin  # noqa: E402
from tests.erp_fake import FakeErp, URL  # noqa: E402

PROF = {"erp": {"url": URL, "order_prefix": "JX", "requirements_join": "&",
                "order_defaults": {"SoType": "001", "SoTypeName": "普通订单", "SoType2": "内销", "OursNo": "01",
                                   "PackType": "不需包装", "MinMJ": 0.5},
                "delivery_fh": {"乙方送货": "送货", "甲方自提": "自提"}}}

SGP = "19(C)G/2.28SG/19(C)G-Z"
HOLLOW = "8(C)W/2.28/8(C)W+19Er(国结)+8(C)W/2.28/8(C)W-YZ《23.0"
HOLLOW_NAME = "(8mm超白弯钢化+2.28PVB(透明)+8mm超白弯钢化)+19Ar暖边(结)+(8mm超白弯钢化+2.28PVB(透明)+8mm超白弯钢化)"
DRAFT = {
    "customer": "嘉林建设集团有限公司", "customer_no": "", "project_name": "", "salesman": "翟某",
    "order_date": "2026-11-18", "delivery_date": "2026-11-25", "delivery_mode": "",
    "format_title": "旗滨：生产加工单", "requirements": ["磨边：精磨四边；", "中空：胶深见图纸；"],
    "items": [
        {"glass_no": "Q-1", "product_config": SGP, "width_mm": "1000", "height_mm": "2000", "qty": "1", "unit_price": "900"},
        {"glass_no": "Q-2", "product_config": HOLLOW, "width_mm": "1200", "height_mm": "2400", "qty": "2",
         "unit_price": "1500"},
    ],
}
EXTRA = [
    {"FID": 4001, "ItemID": 4001, "ItemNo": "T19(SC)+2.28SGP(C)+T19(SC)",
     "ItemName": "19mm超白钢化+2.28SGP(透明)+19mm超白钢化", "KindName": "夹层", "Placed": "T"},
    {"FID": 4002, "ItemID": 4002, "ItemNo": "(W8(SC)+2.28PVB(C)+W8(SC))+19Ar暖边(结)+(W8(SC)+2.28PVB(C)+W8(SC))-23",
     "ItemName": HOLLOW_NAME, "KindName": "夹层中空", "Placed": "T"},
    {"FID": 4003, "ItemID": 4003, "ItemNo": "(W8(SC)+2.28PVB(C)+W8(SC))+19Ar暖边(结)+(W8(SC)+2.28PVB(C)+W8(SC))-12",
     "ItemName": HOLLOW_NAME, "KindName": "夹层中空", "Placed": "T"},
]


def _draft(**more) -> dict:
    return copy.deepcopy(dict(DRAFT, **more))


def _fake() -> FakeErp:
    fake = FakeErp()
    fake.extra_products = copy.deepcopy(EXTRA)
    return fake


def _session(fake: FakeErp) -> ErpSession:
    return ErpSession(URL, "2026017", "pw", transport=fake.transport())


# ---------------------------------------------------------------- 写法规则

def test_qibin_codes_become_erp_style_names_with_glue_and_features():
    got = qibin("10(C)WM(KNG178W)#2+12E(国结)+10(C)W-YK》18.0")
    assert got.name == "10mm超白镀膜(KNG178W)弯钢化+12A暖边(结)+10mm超白弯钢化"
    assert got.glue == "18" and got.features == ("异形", "装U槽", "外凹")
    got = qibin("8(C)WM(KNG178W)#2+12Er(国结)+6(C)V/1.52/6(C)V-Y《10.0")
    assert got.name == "8mm超白镀膜(KNG178W)弯钢化+12Ar暖边(结)+(6mm超白弯半钢化+1.52PVB(透明)+6mm超白弯半钢化)"
    assert qibin(HOLLOW).name == HOLLOW_NAME and qibin(HOLLOW).glue == "23"
    assert qibin(SGP).name == "19mm超白钢化+2.28SGP(透明)+19mm超白钢化" and qibin(SGP).glue == ""
    assert qibin("8(C)GJ+12HBr(进结)+8(C)FW").name == "8mm超白钢化均质+12Ar黑铝(结)+8mm超白防火弯钢化"
    assert qibin("6HY（CYT0810002）#1").name == "6mm白玻彩釉半钢化"          # 全角括号也认；空着是白玻（旗滨的规则）


def test_anything_outside_the_rules_is_left_untranslated():
    for code in ("5(F)+6Ar+5(H)",                      # F 绿、H 绿：ERP 里没有现成写法
                 "6+6TAr(进结)+6", "6+12Bd(结构)+6",      # 装饰条、不锈钢充氮气
                 "6/0.76*0.38RB/6", "6/0.38HS/6",         # 几张胶片叠着、彩色胶片
                 "8K#2", "8GH", "12mm超白钢化+12Ar(结)+12mm超白钢化", "", "abc", "8(C)G-X"):
        assert qibin(code) is None, code


def test_the_rules_apply_only_when_the_document_is_qibins():
    shipped, scopes = terms._shipped()  # noqa: SLF001
    lib = terms.Library(shipped, scopes)
    assert lib.erp_name(SGP, "旗滨：生产加工单").name.startswith("19mm超白钢化")
    assert lib.erp_name(SGP, "别家的合同") is None
    assert lib.erp_name("6+12A+6", "别家的合同") is None              # 别家的简写照本厂的口径读，不当成旗滨的白玻


# ---------------------------------------------------------------- 录单窗那一份

def test_make_plan_matches_translated_names_and_each_lines_own_glue():
    with _session(_fake()) as s:
        plan = order_push.make_plan(s, _draft(), prof=PROF)
    sgp, hollow = plan.lines
    assert sgp["code"] == SGP and sgp["product"].startswith("19mm超白钢化") and sgp["item"]["ItemID"] == 4001
    assert hollow["code"] == HOLLOW and hollow["glue"] == "23"
    assert hollow["item"]["ItemID"] == 4002 and hollow["how"] == "glue"        # 同名的两个按代号里的胶深挑
    assert order_push.line_glue(plan, hollow) == "23" and order_push.line_glue(plan, sgp) == plan.glue


def test_other_customers_codes_are_not_read_as_qibins():
    with _session(_fake()) as s:
        plan = order_push.make_plan(s, _draft(format_title="", customer="嘉林建设集团有限公司"), prof=PROF)
    assert all(not ln["code"] and ln["item"] is None for ln in plan.lines)


def test_choosing_a_product_changes_only_lines_with_the_same_glue():
    draft = _draft()
    other = dict(draft["items"][1], glass_no="Q-3", product_config=HOLLOW.replace("《23.0", "《12.0"))
    draft["items"].append(other)
    fake = _fake()
    fake.extra_products = [p for p in fake.extra_products if p["ItemID"] != 4003]
    with _session(fake) as s:
        plan = order_push.make_plan(s, draft, prof=PROF)
    assert plan.lines[2]["glue"] == "12" and plan.lines[2]["item"] is None    # 12 的那个 ERP 里没有
    order_push.choose_product(plan, 2, EXTRA[2])
    assert plan.lines[2]["item"]["ItemID"] == 4003 and plan.lines[1]["item"]["ItemID"] == 4002


def test_a_new_product_draft_uses_the_lines_own_glue(monkeypatch):
    seen = []

    def fake_plan_product(session, name, products, *, requirements=None, **_kw):
        seen.append((name, list(requirements or [])))
        return new_product.ProductDraft(name=name)

    monkeypatch.setattr(new_product, "plan_product", fake_plan_product)
    fake = _fake()
    fake.extra_products = [EXTRA[0]]
    with _session(fake) as s:
        order_push.make_plan(s, _draft(), prof=PROF)
    name, reqs = next(x for x in seen if x[0] == HOLLOW_NAME)
    assert reqs[0] == "胶深23mm" and new_product.glue_depth(reqs) == "23"


def test_the_window_shows_the_code_from_the_document():
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from ui.widgets.erp_push_dialog import ErpPushDialog

    fake = _fake()
    with _session(fake) as s:
        plan = order_push.make_plan(s, _draft(), prof=PROF)
        dlg = ErpPushDialog(plan, session=s, conn_factory=None)
        try:
            cell = dlg._lines.item(1, 1)  # noqa: SLF001
            assert cell.text() == HOLLOW and cell.data(Qt.ItemDataRole.ToolTipRole) == HOLLOW_NAME
        finally:
            dlg.deleteLater()


# ---------------------------------------------------------------- 信义的扫描件

def test_a_scanned_pdf_falls_through_to_the_format_reader(monkeypatch, tmp_path):
    import openpyxl

    from bll.erp_api import from_contract
    from bll.formats import pdf_excel

    pdf = tmp_path / "外协产品加工单.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF\n")
    monkeypatch.setattr(pdf_excel, "read_pdf", lambda *a, **k: (
        [SimpleNamespace(picture=b"", picture_why="", vision="视觉模型", vision_note="")], 1, "", False))
    monkeypatch.setattr(pdf_excel, "build_workbook", lambda pages, params: (openpyxl.Workbook(), {}))
    seen = []

    def fake_format(path, shown):
        seen.append(Path(path).suffix)
        return {"items": [{"glass_no": "X-1"}], "customer": "信义"}, ""

    monkeypatch.setattr(from_contract, "_format_draft", fake_format)
    draft, said = from_contract.draft_from_file(str(pdf), "外协产品加工单.pdf")
    assert said == "" and seen == [".xlsx"]
    assert draft["scanned"] is True and draft["items"][0]["glass_no"] == "X-1"     # 录之前人逐行核对
