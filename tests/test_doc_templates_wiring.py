"""出单格式接进转格式那一路（2026-12-03，单据格式自助管理一期第 4 步）：零联网、零模型。

「这家公司有哪几份格式」靠把 `company_templates.active` 换成交回现造的记录；模板文件是用例现标的一份（`_blank()` 那张
别家样子的空白订单），留在本机，所以取得到——取不到的那条另造一份不在本机、也没有云存储的。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from openpyxl import load_workbook  # noqa: E402

from bll.formats import company_templates as ct  # noqa: E402
from bll.formats import template_mark as tm  # noqa: E402
from tests.test_template_mark import _blank  # noqa: E402

NEW = "tpl-0000abcd"


def _marked_bytes() -> bytes:
    wb = _blank()
    mp = tm.propose(wb)
    for s in list(mp.unresolved):
        tm.set_key(mp, s, "")
    tm.apply(wb, mp)
    return tm.to_bytes(wb)


@pytest.fixture
def formats(monkeypatch):
    """这家公司：订单换成了本厂那一份、新建一份照合同填的「别家订单」、停用了不带序号的对账单。"""
    ref = ct.keep_local(_marked_bytes(), ".xlsx", name="别家订单.xlsx")
    recs = {
        "order": ct.record_from_params(ct.make_params(key="order", name="本厂订单", file=ref)),
        NEW: ct.record_from_params(ct.make_params(key=NEW, name="别家订单", base="contract", file=ref)),
        "statement_plain": ct.record_from_params(ct.make_params(key="statement_plain", hidden=True)),
    }
    monkeypatch.setattr(ct, "active", lambda **_k: dict(recs))
    return recs


# ---------------------------------------------------------------- 规则那一侧：新格式带它那一族的规则，自己的规则只给它自己

def test_family_and_rule_layouts(formats):
    from bll.knowledge import model

    assert model.family(NEW) == "contract" and model.family("contract_flat") == "contract"
    assert model.family("order") == "order" and model.family("tpl-ffffffff") == ""
    page = model.Page(slug="x", title="t", body="b", kind="rule", feature="format", layout=f"contract,{NEW}")
    assert model.validate_keys(page) == []
    assert model.normalize(page).layout == f"contract,{NEW}"
    assert model.legacy_layout(page.layout) == "contract"           # 老版本只多带不了：照合同带
    assert model.layout_zh(NEW) == "别家订单"
    assert (NEW, "别家订单") in model.pick_layouts()
    assert model.layout_listed(NEW, ["contract"]) and not model.layout_listed(NEW, ["order"])


def test_assembly_picks_family_rules_for_a_new_format_and_own_rules_only_for_it(formats):
    from bll.knowledge.assemble import Context, _layout_ok
    from bll.knowledge.model import Page

    for_contract = Page(slug="a", title="a", body="b", kind="rule", feature="format", layout="contract")
    for_new = Page(slug="b", title="b", body="b", kind="rule", feature="format", layout=NEW)
    for_order = Page(slug="c", title="c", body="b", kind="rule", feature="format", layout="order")
    new_ctx, contract_ctx = Context(feature="format", layout=NEW), Context(feature="format", layout="contract")
    assert _layout_ok(for_contract, new_ctx) and _layout_ok(for_new, new_ctx)
    assert not _layout_ok(for_order, new_ctx)
    assert not _layout_ok(for_new, contract_ctx)                     # 挂在新格式身上的，别的合同不带


def test_family_checks_elsewhere(formats):
    from bll import erp_entry
    from bll.formats import ai_form
    from bll.rules import program

    assert ai_form._has_requirements_block(NEW) and ai_form._contract_min_area("order") == 0.0  # noqa: SLF001
    assert ai_form._doc_zh(NEW) == "别家订单"  # noqa: SLF001
    assert program.has_requirements(NEW) and not program.has_requirements("statement")
    assert erp_entry.layout_ok(NEW) and not erp_entry.layout_ok("statement")


# ---------------------------------------------------------------- 版式清单：换名字、停用的拿掉、新建的接在后面

def test_layout_list_shows_company_formats(formats):
    from bll.formats import excel_layouts

    titles = excel_layouts.layout_titles()
    assert titles["order"] == "本厂订单" and titles[NEW] == "别家订单" and "statement_plain" not in titles
    assert list(titles)[-1] == NEW
    layout = excel_layouts.load_layout(NEW)
    assert layout.ok and Path(layout.template).is_file()
    assert {"seq", "glass_no", "height", "width", "qty", "amount"} <= set(layout.roles)
    blanks = {b.key for b in excel_layouts.template_blanks(layout)}
    assert {"customer", "order_date", "delivery_date", "requirements"} <= blanks
    assert not any("." in k for k in blanks)                         # 表体与合计那几格不问模型
    picture = excel_layouts.template_picture(layout)
    assert "{{" not in picture and "＿＿" in picture
    gone = excel_layouts.load_layout("statement_plain")
    assert not gone.ok and "停用" in gone.why


def test_a_replaced_format_whose_file_is_nowhere_stops_and_never_falls_back(monkeypatch):
    from bll.formats import any_export, excel_layouts

    lost = ct.FileRef(sha="a" * 64, ext=".xlsx", size=10, name="丢了.xlsx")
    rec = ct.record_from_params(ct.make_params(key="order", name="本厂订单", file=lost))
    monkeypatch.setattr(ct, "active", lambda **_k: {"order": rec})
    listed = excel_layouts.load_layout("order", fetch=False)
    assert listed.ok                                                 # 界面线程上列选项：照能选摆着、不去取
    layout = excel_layouts.load_layout("order")
    assert not layout.ok and "本厂订单" in layout.why
    with pytest.raises(ValueError) as err:
        any_export.company_renderer("order")
    assert "本厂订单" in str(err.value)


# ---------------------------------------------------------------- 落文件：公司那一份模板

def test_render_plan_uses_the_company_template(formats, tmp_path):
    from bll.formats import any_export
    from bll.formats.ai_form import FormResult

    assert any_export.is_doc_layout(NEW) and not any_export.is_doc_layout("tpl-ffffffff")
    assert any_export.layout_title(NEW) == "别家订单" and any_export.layout_title("order") == "本厂订单"
    data = tm.sample_data()
    plan = any_export.DocPlan(layout_key=NEW, title=any_export.layout_title(NEW),
                              form=FormResult(ok=True, values={"customer": "某客户", "delivery_mode": "甲方自提"},
                                              data=data), ok=True)
    path, said = any_export.render_plan(plan, out_path=tmp_path / "out.xlsx")
    assert path, said
    assert "别家订单" in said
    ws = load_workbook(path).active
    texts = [c.value for row in ws.iter_rows() for c in row if c.value not in (None, "")]
    assert "某某玻璃有限公司订单" in texts                            # 公司模板上印着的抬头
    assert "产品名称：6mm钢化+12A+6mm钢化" in texts and "C1" in texts
    assert not any(isinstance(v, str) and "{{" in v for v in texts)
    # 换过的原有格式也走这一条
    plan.layout_key = "order"
    path2, said2 = any_export.render_plan(plan, out_path=tmp_path / "out2.xlsx")
    assert path2 and "本厂订单" in said2


def test_render_plan_stops_when_the_company_file_is_gone(monkeypatch, tmp_path):
    from bll.formats import any_export
    from bll.formats.ai_form import FormResult

    lost = ct.FileRef(sha="b" * 64, ext=".xlsx", size=10)
    rec = ct.record_from_params(ct.make_params(key="order", name="本厂订单", file=lost))
    monkeypatch.setattr(ct, "active", lambda **_k: {"order": rec})
    plan = any_export.DocPlan(layout_key="order", title="订单",
                              form=FormResult(ok=True, values={}, data=tm.sample_data()), ok=True)
    path, said = any_export.render_plan(plan, out_path=tmp_path / "x.xlsx")
    assert path == "" and "本厂订单" in said and not (tmp_path / "x.xlsx").exists()


# ---------------------------------------------------------------- 整理页第二个框、分路

def test_planner_lists_and_routes_company_formats(formats):
    from bll.formats import excel_layouts, planner
    from bll.formats.sniff import Sniff

    box = planner.Box(primary="a.pdf", name="a.pdf", sniff=Sniff(path="a.pdf", kind="pdf_text"),
                      kinds=("pdf_text",), layouts=excel_layouts.available())
    opts = {key: (zh, ok) for key, zh, ok in planner.options_for(box, "xlsx")}
    assert opts[NEW] == ("别家订单", True) and opts["order"] == ("本厂订单", True)
    assert "statement_plain" not in opts
    assert planner.route(box, "xlsx", NEW).kind == "content"
    assert planner.is_doc_plan("xlsx", NEW) and not planner.is_doc_plan("pdf", NEW)
    assert planner.doc_label(NEW) == "Excel（别家订单）"
    assert planner.rules_scope(box, "xlsx", NEW, busy=True).layout == NEW


def test_a_stopped_outsource_leaves_the_second_box(monkeypatch):
    from bll.formats import planner

    rec = ct.record_from_params(ct.make_params(key="outsource", hidden=True))
    monkeypatch.setattr(ct, "active", lambda **_k: {"outsource": rec})
    box = planner.Box(primary="", layouts=[])
    keys = [k for k, _zh, _ok in planner.options_for(box, "xlsx")]
    assert planner.OUTSOURCE not in keys and planner.QUOTE in keys


# ---------------------------------------------------------------- 合同预览、明言AI

def test_preview_drops_stopped_formats_and_renders_with_the_company_template(formats, tmp_path):
    from bll.inbox import doc_preview

    keys = [k for k, _t in doc_preview.layout_titles()]
    assert "statement_plain" not in keys and "order" in keys and NEW not in keys
    render = doc_preview._renderer("order")  # noqa: SLF001
    out, _missing, note = render(tm.sample_data(), {}, out_path=tmp_path / "p.xlsx", allow_empty=True)
    assert Path(out).is_file() and "本厂订单" in note


def test_convert_file_tells_the_model_about_company_formats(formats, monkeypatch):
    from bll.ai import file_tools, tools

    note = file_tools.company_formats_note()
    assert NEW in note and "别家订单" in note and "statement_plain" in note and "本厂订单" in note
    desc = next(t["function"]["description"] for t in tools.tool_schemas() if t["function"]["name"] == "convert_file")
    assert desc.endswith(note)
    monkeypatch.setattr(ct, "active", lambda **_k: {})
    assert file_tools.company_formats_note() == ""
    plain = next(t["function"]["description"] for t in tools.tool_schemas() if t["function"]["name"] == "convert_file")
    assert plain == tools.TOOLS["convert_file"].description              # 没有出单格式：工具表逐字不变


def test_layout_checks_list_company_formats_and_keep_unknown_keys(formats):
    from PySide6.QtWidgets import QApplication

    from ui.widgets.layout_checks import LayoutChecks

    _app = QApplication.instance() or QApplication([])
    box = LayoutChecks()
    assert NEW in box._boxes  # noqa: SLF001
    box.set_value(f"contract,{NEW}")
    assert box.currentData() == f"contract,{NEW}"
    box.set_value("contract,tpl-99999999")                            # 这里没有格子的键：照原样留着
    assert box.currentData() == "contract,tpl-99999999"
    box.deleteLater()


# ---------------------------------------------------------------- 填表：问的是公司那张表上的空，带它那一族的规则

def test_filling_a_new_format_asks_its_own_blanks_and_carries_family_rules(formats, monkeypatch, tmp_path):
    from bll.formats import ai_form, any_export
    from bll.formats.content import Content

    seen = []

    def fake(prompt, **_kw):
        seen.append(prompt)
        return {"customer": "某客户", "delivery_date": "2026-12-20",
                "items": [{"product_config": "8mm钢化", "glass_no": "D1", "height_mm": 2000, "width_mm": 1000,
                           "qty": 1, "unit_price": 150}]}, ""

    monkeypatch.setattr(ai_form, "_ask", fake)
    content = Content(path="a.txt", kind="text", fmt="text", ok=True,
                      text="需方：某客户\n8mm钢化 D1 2000×1000 1块 150元\n交货日期 2026-12-20")
    form = ai_form.fill_doc_form(content, NEW)
    assert form.ok, form.note
    prompt = seen[0]
    assert "别家订单" in prompt                                          # 单据叫它自己的名字
    assert "交货日期" in prompt and "某某玻璃有限公司订单" in prompt      # 公司那张表的样子与空格
    assert "【需方和项目名称是两样东西，别混】" in prompt                 # 合同那一族的规则照带
    plan = any_export.DocPlan(layout_key=NEW, title="别家订单", form=form, ok=True)
    path, said = any_export.render_plan(plan, out_path=tmp_path / "filled.xlsx")
    assert path, said
    texts = [c.value for row in load_workbook(path).active.iter_rows() for c in row if c.value not in (None, "")]
    assert "D1" in texts and "客户名称：某客户" in texts
