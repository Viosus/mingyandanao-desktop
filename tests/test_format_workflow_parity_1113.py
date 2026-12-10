# -*- coding: utf-8 -*-
"""2026-11-13 用户两条：
①「其他」那条放进空白表之后自动弹小窗问这张表是什么单据（合同 / 订单 / 对账单 / 订货明细 / 其他），
   按它连上相应的 AI 规则；
②别的转 excel（订货明细、其他）与转 excel-合同的工作流一致：跑两遍比一比、缺漏确认窗、定了的类型挑规则。

钉的是承重口径：
- 放表后的小窗五种选择各回各的版式 key；取消不覆盖原来那份；
- 类型跟着任务进 bll（`template_kind`），`fill_blank_form` 按它挑那一类的规则（`assemble` 的 layout）、
  提示词写明照《…》填；没定 = 老行为（只带「都适用」的规则、提示词不变）；
- 「转换规则」小窗照定的类型列规则（`planner.rules_scope` 认 `Box.custom_kind`）；
- 「其他」跑两遍：同一格里两遍一样才直接用，两遍不一样 / 只有一遍填的格子空着、两遍的值摆成下拉问人；
  表上标签右边空着、模型没填出来的格子进缺漏确认窗；人填的值优先（铁律 2），留空就真空着（铁律 3）；
- 订货明细也走「跑两遍 → 问缺漏 → 落文件」（`any_export._plan_table`）；带「原始表」的工作簿照旧一次写成「最终表」。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from openpyxl import Workbook, load_workbook  # noqa: E402


def _blank_form(tmp_path: Path, name: str = "送货单空白.xlsx") -> Path:
    """一份别家的空白表：抬头 + 标签 + 一行表头，下面全是空的。"""
    wb = Workbook()
    ws = wb.active
    ws["A1"] = "某某玻璃送货单"
    ws["A2"] = "客户："
    ws["C2"] = "日期："
    ws["A3"] = "编号"
    ws["B3"] = "规格"
    ws["C3"] = "数量"
    ws["D3"] = "电话"
    out = tmp_path / name
    wb.save(out)
    return out


def _source(tmp_path: Path) -> Path:
    p = tmp_path / "资料.txt"
    p.write_text("客户：河北金昌达玻璃制品有限公司\n编号 BL-01 规格 4653x1736 数量 2\n"
                 "日期 2026/11/13 2026/11/14\n",
                 encoding="utf-8")
    return p


# ---------------------------------------------------------------- 放表后的小窗

def test_the_kind_dialog_returns_a_layout_key_per_choice() -> None:
    from PySide6.QtWidgets import QApplication

    from activity.format_activity import _CustomKindDialog

    _app = QApplication.instance() or QApplication([])
    dlg = _CustomKindDialog("送货单空白.xlsx")
    try:
        assert dlg.windowTitle() == "这张表是什么单据"
        labels = [b.text() for b in dlg.findChildren(type(dlg._cancel))]
        # 取消 + 五种（其他 = 空串 = 不按哪一种）
        assert labels.count("加工承揽合同") == 1 and labels.count("订单") == 1
        assert labels.count("对账单") == 1 and labels.count("订货明细") == 1
        assert labels.count("其他") == 1 and labels.count("取消") == 1
        for key in ("contract", "order", "statement", "detail", ""):
            dlg._pick(key)                                       # noqa: SLF001
            assert dlg.choice() == key
        dlg.reject()
        assert dlg.choice() is None                              # 取消 / Esc：照原来那份
        # 护栏照扫一遍：窗上只有问题与名字（同 `_DrawingsPdfModeDialog` 那条）
        from tests.test_no_hints_ui import runtime_offenders

        assert runtime_offenders(dlg, "_CustomKindDialog") == []
    finally:
        dlg.deleteLater()


def test_dropping_a_template_asks_the_kind_and_removal_resets_it(tmp_path, monkeypatch) -> None:
    """放进格式后自动弹小窗；换一份重新问；拿掉回到「其他」。"""
    from PySide6.QtWidgets import QApplication

    import activity.format_activity as fa
    from activity.format_activity import FormatActivity

    _app = QApplication.instance() or QApplication([])

    class _Fake:
        def __init__(self, name, parent=None):                   # noqa: ANN001
            self.seen = name
            self._got = "order"

        def exec(self):                                          # noqa: A003
            return 0

        def choice(self):
            return self._got

        def deleteLater(self):                                   # noqa: N802
            pass

    monkeypatch.setattr(fa, "_CustomKindDialog", _Fake)
    page = FormatActivity()
    page.refresh()
    page._exec_dialogs = False                                   # noqa: SLF001 - 弹窗换成 _Fake，这里只管读表那一段
    try:
        page._exec_dialogs = True                                # noqa: SLF001
        page._tpl_box.add_paths([str(_blank_form(tmp_path))])    # noqa: SLF001
        assert page._custom_kind == "order"                      # noqa: SLF001
        assert "印着字的格子" in page._hint.text()                # noqa: SLF001
        # 拿掉空白表：回到「其他」
        page._tpl_box.clear_files()                              # noqa: SLF001
        assert page._custom_kind == ""                           # noqa: SLF001
    finally:
        page.deleteLater()


def test_the_kind_rides_the_job_and_the_custom_scope(tmp_path, monkeypatch) -> None:
    """`_run_doc_plan` 把类型装进任务参数；`planner.rules_scope` 照类型列规则。"""
    from PySide6.QtWidgets import QApplication

    from activity.format_activity import FormatActivity
    from bll.formats import planner

    _app = QApplication.instance() or QApplication([])
    page = FormatActivity()
    page.refresh()
    page._exec_dialogs = False                                   # noqa: SLF001
    page._source_paths = [str(_source(tmp_path))]                # noqa: SLF001
    page._source_path = page._source_paths[-1]                   # noqa: SLF001
    captured = {}
    monkeypatch.setattr(page, "_custom_template_path", lambda: str(_blank_form(tmp_path)))
    monkeypatch.setattr(page, "_submit", lambda job: captured.setdefault("job", job) or True)
    try:
        page._custom_kind = "contract"                           # noqa: SLF001
        page._run_doc_plan("Excel（其他）", layout_key="other")  # noqa: SLF001
        job = captured["job"]
        assert job.kind == "plan"
        assert job.params["layout_key"] == "other"
        assert job.params["template_kind"] == "contract"
        assert job.params["template"] == str(_blank_form(tmp_path))
    finally:
        page.deleteLater()

    # planner：类型定成哪一种就列哪一种的规则；框里有图纸时图纸那一族也带（同填表那一份）
    from bll.formats.sniff import Sniff

    box = planner.Box(primary="a.txt", sniff=Sniff(path="a.txt", kind="text"),
                      kinds=("text",), custom_kind="contract")
    got = planner.rules_scope(box, "xlsx", "other")
    assert got.carries and got.layout == "contract" and not got.drawing
    box.custom_kind = ""
    got = planner.rules_scope(box, "xlsx", "other")
    assert got.carries and got.layout == "" and not got.drawing
    box.custom_kind = "order"
    box.kinds = ("drawing",)
    box.sniff = Sniff(path="a.dwg", kind="drawing")
    got = planner.rules_scope(box, "xlsx", "other")
    assert got.layout == "order" and got.drawing


def test_rules_window_title_names_the_kind(tmp_path, monkeypatch) -> None:
    """「转换规则」小窗的名字带上定下的类型（窗里列的正是那一类的规则）。"""
    from PySide6.QtWidgets import QApplication

    from activity.format_activity import FormatActivity

    _app = QApplication.instance() or QApplication([])
    page = FormatActivity()
    page.refresh()
    page._exec_dialogs = False                                   # noqa: SLF001
    try:
        assert page.choose_target("xlsx", "other") == ""
        page._custom_kind = "contract"                           # noqa: SLF001
        title, _scope, _said = page._rules_scope()               # noqa: SLF001
        assert title == "转 Excel · 其他 · 加工承揽合同"
    finally:
        page.deleteLater()


# ---------------------------------------------------------------- 类型 → 规则

def test_fill_blank_form_picks_the_rules_of_the_kind(tmp_path, monkeypatch) -> None:
    """定了「合同」：规则按合同那一类挑（`assemble` 的 layout = contract），提示词写明照《加工承揽合同》填；
    没定时与以前逐字相同（layout 空、提示词里没有「照《」那一句）。"""
    import bll.formats.ai_form as af
    from bll.formats.any_export import plan_doc_with_layout

    seen = {}
    monkeypatch.setattr(af, "_ask", lambda prompt, **kw: (
        {"cells": [{"ref": "B2", "value": "河北金昌达玻璃制品有限公司"}]}, ""))
    from bll.knowledge.assemble import assemble as real_assemble

    def fake_assemble(ctx, **kw):
        seen["layout"] = ctx.layout
        return real_assemble(ctx, **kw)

    monkeypatch.setattr("bll.knowledge.assemble.assemble", fake_assemble)

    plan = plan_doc_with_layout([str(_source(tmp_path))], layout_key="other",
                                template=str(_blank_form(tmp_path)), template_kind="contract")
    assert plan.ok, plan.note
    assert seen["layout"] == "contract"
    got = {}
    monkeypatch.setattr(af, "_ask", lambda prompt, **kw: (
        got.setdefault("p", prompt), "") and ({"cells": []}, ""))
    plan = plan_doc_with_layout([str(_source(tmp_path))], layout_key="other",
                                template=str(_blank_form(tmp_path)), template_kind="")
    assert seen["layout"] == ""
    assert "照《" not in got["p"]


def test_fill_blank_form_mentions_the_kind_in_the_prompt(tmp_path, monkeypatch) -> None:
    """提示词里那张表照《…》的写法与内容填。"""
    import bll.formats.ai_form as af
    from bll.formats.any_export import plan_doc_with_layout

    got = {}
    monkeypatch.setattr(af, "_ask", lambda prompt, **kw: (
        got.setdefault("p", prompt) and ({"cells": []}, "")))
    monkeypatch.setattr("bll.knowledge.assemble.assemble",
                        lambda ctx, **kw: type("K", (), {"text": "", "note": "", "rules": []})())
    plan = plan_doc_with_layout([str(_source(tmp_path))], layout_key="other",
                                template=str(_blank_form(tmp_path)), template_kind="order")
    assert "这张空白表是一份《订单》单据" in got["p"]
    assert not plan.ok          # 一个字都没填出来（假模型回空）

    got.clear()
    plan = plan_doc_with_layout([str(_source(tmp_path))], layout_key="other",
                                template=str(_blank_form(tmp_path)), template_kind="")
    assert "这张空白表是一份《" not in got["p"]


# ---------------------------------------------------------------- 「其他」：跑两遍 + 缺漏确认

def _fake_both(obj, obj_b=None):
    import bll.formats.ai_form as af

    def fake(prompt, both, *, cfg=None, progress=None, pdf=None, should_stop=None, prompt_b=None):
        if not both:
            return obj, "", None, ("", "")
        if obj_b is None:
            return obj, "", ({}, "第二遍没成"), ("kimi-k3", "第二遍没成")
        return obj, "", (obj_b, ""), ("kimi-k3", "")

    return fake


def test_custom_twice_keeps_agreed_cells_and_asks_about_differences(tmp_path, monkeypatch) -> None:
    """两遍一样才直接用；两遍不一样 / 只有一遍填的格子空着、摆成下拉问人；标签右边空着的格子也问。"""
    import bll.formats.ai_form as af
    from bll.formats.any_export import plan_doc_with_layout, render_plan
    from bll.formats import twice

    monkeypatch.setattr(twice, "enabled_for", lambda *_a, **_k: True)
    monkeypatch.setattr(af, "_ask_both", _fake_both(
        {"cells": [{"ref": "B2", "value": "河北金昌达玻璃制品有限公司"},
                   {"ref": "D2", "value": "2026/11/13"},
                   {"ref": "A4", "value": "BL-01"},
                   {"ref": "C4", "value": "2"},
                   {"ref": "C5", "value": "99999"}]},
        {"cells": [{"ref": "B2", "value": "河北金昌达玻璃制品有限公司"},
                   {"ref": "D2", "value": "2026/11/14"},
                   {"ref": "A4", "value": "BL-01"},
                   {"ref": "C4", "value": "3"},
                   {"ref": "D4", "value": "只有第二遍有"}]}))
    blank = _blank_form(tmp_path)
    plan = plan_doc_with_layout([str(_source(tmp_path))], layout_key="other",
                                template=str(blank), template_kind="contract")
    assert plan.ok, plan.note
    refs = {ref for ref, _v in plan.form.cells}
    assert refs == {"B2", "A4"}, refs           # 两遍一样的留着；C5 数字回查也丢
    # D2（日期，两遍不一样）、C4（2 对 3，两个数都在原文里）、D4（只有第二遍填了）→ 问人
    asks = {k: (label, v) for k, label, v in plan.asks}
    assert "D2" in asks and "C4" in asks and "D4" in asks
    assert asks["D2"][0] == "日期", asks["D2"]
    assert plan.choices["D2"] == ["2026/11/13", "2026/11/14"]
    assert plan.choices["C4"] == ["2", "3"]
    assert plan.choices["D4"] == ["只有第二遍有"]
    # 标签右边空着、模型没填出来的格子：这张表没有，但 B2/D2 之外不会多问
    assert set(plan.choices) <= {"D2", "C4", "D4"}
    out, _said = render_plan(plan, out_path=tmp_path / "填好.xlsx",
                             filled={"D2": "2026/11/13", "C4": "2"})
    ws = load_workbook(out).active
    assert ws["B2"].value == "河北金昌达玻璃制品有限公司"
    assert ws["D2"].value == "2026/11/13" and ws["C4"].value == 2
    assert ws["D4"].value is None, "没答的那一格空着，不替人挑一个印上去"


def test_custom_plan_asks_about_unfilled_label_slots(tmp_path, monkeypatch) -> None:
    """表上「客户：」右边空着、模型没填出来的格子进缺漏确认窗；人补的值写进去。"""
    import bll.formats.ai_form as af
    from bll.formats.any_export import plan_doc_with_layout, render_plan

    monkeypatch.setattr(af, "_ask", lambda prompt, **kw: (
        {"cells": [{"ref": "A4", "value": "BL-01"}]}, ""))
    blank = _blank_form(tmp_path)
    plan = plan_doc_with_layout([str(_source(tmp_path))], layout_key="other", template=str(blank))
    assert plan.ok, plan.note
    asks = {k: label for k, label, _v in plan.asks}
    assert "B2" in asks and asks["B2"] == "客户：＿＿"
    out, _said = render_plan(plan, out_path=tmp_path / "补了.xlsx",
                             filled={"B2": "河北金昌达玻璃制品有限公司"})
    assert load_workbook(out).active["B2"].value == "河北金昌达玻璃制品有限公司"


def test_custom_without_kind_keeps_the_old_behaviour(tmp_path, monkeypatch) -> None:
    """没定类型：只带「都适用」的规则、不跑两遍比一比需要的第二遍之外的东西（conftest 把 twice 关着）——
    老用例与老行为一个字不变。"""
    import bll.formats.ai_form as af
    from bll.formats.any_export import plan_doc_with_layout

    calls = []
    monkeypatch.setattr(af, "_ask", lambda prompt, **kw: (
        calls.append(prompt) or {"cells": [{"ref": "B2", "value": "河北金昌达玻璃制品有限公司"}]}, ""))
    plan = plan_doc_with_layout([str(_source(tmp_path))], layout_key="other",
                                template=str(_blank_form(tmp_path)))
    assert plan.ok and len(calls) == 1
    assert plan.form.twice is None


# ---------------------------------------------------------------- 订货明细：跑两遍 + 问缺漏

def _fake_to_table(*, first, second):
    from bll.formats.ai_convert import AiTable

    def fake(content, *, cfg=None, layout=None, progress=None, should_stop=None, model=""):
        rows, ok, note = (second, True, "") if model else (first, True, "")
        return AiTable(headers=["编号", "数量", "金额"], rows=[list(r) for r in rows],
                       ok=ok, needs_review=True, method="整理", note=note, flags=[])

    return fake


def test_detail_plan_runs_twice_and_asks_about_differing_cells(tmp_path, monkeypatch) -> None:
    """订货明细也走「跑两遍 → 不一样的格子清空问人 → 落文件」；人补的值写回表里。"""
    import bll.formats.ai_convert as ac
    from bll.formats.any_export import plan_doc_with_layout, render_plan
    from bll.formats import twice

    monkeypatch.setattr(twice, "enabled_for", lambda *_a, **_k: True)
    monkeypatch.setattr(twice, "second_models", lambda *_a, **_k: ["kimi-k3"])
    monkeypatch.setattr(ac, "to_table", _fake_to_table(
        first=[["BL-01", "2", "93395.15"], ["BL-02", "1", "100"]],
        second=[["BL-01", "2", "93395.15"], ["BL-02", "3", "100"]]))
    plan = plan_doc_with_layout([str(_source(tmp_path))], layout_key="detail")
    assert plan.ok, plan.note
    assert plan.kind == "table"
    assert [k for k, _l, _v in plan.asks] == ["twice:1:1"]
    assert plan.choices["twice:1:1"] == ["1", "3"]
    assert plan.table.rows[1][1] == "", "不一样的格子清空，不替人挑一个印上去"
    out, said = render_plan(plan, out_path=tmp_path / "明细.xlsx", filled={"twice:1:1": "3"})
    assert out and Path(out).is_file(), said
    got = load_workbook(out).active
    assert str(got["B3"].value) == "3", "人补的值写回那一格"


def test_detail_plan_without_twice_is_one_pass_and_renders(tmp_path, monkeypatch) -> None:
    """跑两遍关着（conftest 缺省）：一次整理、没有缺漏问、照原样出表。"""
    import bll.formats.ai_convert as ac
    from bll.formats.any_export import plan_doc_with_layout, render_plan

    monkeypatch.setattr(ac, "to_table", _fake_to_table(
        first=[["BL-01", "2", "93395.15"]], second=None))
    plan = plan_doc_with_layout([str(_source(tmp_path))], layout_key="detail")
    assert plan.ok and not plan.asks
    out, said = render_plan(plan, out_path=tmp_path / "一份.xlsx")
    assert out and load_workbook(out).active["A2"].value == "BL-01", said


def test_detail_plan_second_pass_failing_keeps_the_first(tmp_path, monkeypatch) -> None:
    """第二遍没成：只记一句、照第一遍出表（没得比比慢一点糟）。"""
    import bll.formats.ai_convert as ac
    from bll.formats.any_export import plan_doc_with_layout
    from bll.formats import twice

    monkeypatch.setattr(twice, "enabled_for", lambda *_a, **_k: True)
    monkeypatch.setattr(twice, "second_models", lambda *_a, **_k: ["kimi-k3"])

    calls = []

    def fake(content, *, cfg=None, layout=None, progress=None, should_stop=None, model=""):
        from bll.formats.ai_convert import AiTable

        calls.append(model)
        if len(calls) > 1:      # 第二遍（换了模型、退回第一遍的模型都一样）都没整理出来
            return AiTable(headers=["编号"], rows=[], ok=False, note="第二遍没整理出表。")
        return AiTable(headers=["编号", "数量"], rows=[["BL-01", "2"]], ok=True, method="整理")

    monkeypatch.setattr(ac, "to_table", fake)
    plan = plan_doc_with_layout([str(_source(tmp_path))], layout_key="detail")
    assert plan.ok and not plan.asks
    assert any("第二遍没整理出表" in f for f in plan.flags)


def test_detail_plan_asks_about_rows_only_one_run_read(tmp_path, monkeypatch) -> None:
    """两遍行数不一样：按编号对齐，对上的照比；只在一遍有的那一行问「列上 / 不列」（2026-12-04 用户「所有对不上的不确定的
    都要问人」——原先不比、照第一遍出表）。人留空照原样。"""
    import bll.formats.ai_convert as ac
    from bll.formats.any_export import _table_row_answers, plan_doc_with_layout
    from bll.formats import twice

    monkeypatch.setattr(twice, "enabled_for", lambda *_a, **_k: True)
    monkeypatch.setattr(twice, "second_models", lambda *_a, **_k: ["kimi-k3"])
    monkeypatch.setattr(ac, "to_table", _fake_to_table(
        first=[["BL-01", "2"], ["BL-02", "1"]],
        second=[["BL-01", "2"], ["BL-03", "4"], ["BL-04", "5"]]))
    plan = plan_doc_with_layout([str(_source(tmp_path))], layout_key="detail")
    keys = [k for k, _label, _v in plan.asks]
    assert plan.ok and "twice:drop:1" in keys and "twice:add:0" in keys and "twice:add:1" in keys, keys
    assert plan.choices["twice:drop:1"] == [twice.ROW_KEEP, twice.ROW_SKIP]
    assert any("两遍行数不一样" in f for f in plan.flags)
    rows = [list(r) for r in plan.table.rows]
    _table_row_answers(plan.table, plan.add_rows, {"twice:drop:1": "不列", "twice:add:1": twice.ROW_KEEP})
    assert len(plan.table.rows) == 2 and plan.table.rows[0] == rows[0] and plan.table.rows[1] == plan.add_rows[1]
    plan.table.rows = [list(r) for r in rows]
    _table_row_answers(plan.table, plan.add_rows, {})
    assert plan.table.rows == rows, "留空照原样"


def test_detail_still_writes_into_the_final_sheet_workbook(tmp_path, monkeypatch) -> None:
    """带「原始表」的工作簿（订单明细组1）：`planner.is_doc_plan` 不认 detail，页面那一侧才决定走不走 plan；
    判据没把这一条也拽进 plan 流。"""
    from bll.formats import planner

    assert not planner.is_doc_plan("xlsx", "detail")
    assert planner.is_doc_plan("xlsx", "other")
    assert planner.is_doc_plan("xlsx", "contract")


def test_desktop_routes_detail_to_the_plan_flow_but_not_the_final_sheet(tmp_path, monkeypatch) -> None:
    """整理页「订货明细」走「填 → 问缺漏 → 落文件」；带「原始表」的工作簿照旧一次写成「最终表」。"""
    from PySide6.QtWidgets import QApplication

    from activity.format_activity import FormatActivity

    _app = QApplication.instance() or QApplication([])
    page = FormatActivity()
    page.refresh()
    page._exec_dialogs = False                                   # noqa: SLF001
    page._source_paths = [str(_source(tmp_path))]                # noqa: SLF001
    page._source_path = page._source_paths[-1]                   # noqa: SLF001
    plan_calls = []
    export_calls = []
    monkeypatch.setattr(page, "_run_doc_plan",
                        lambda label, *, layout_key: plan_calls.append((label, layout_key)))
    monkeypatch.setattr(page, "_run_export",
                        lambda fn, label, **kw: export_calls.append((fn.__name__, label)))
    monkeypatch.setattr(page, "_final_sheet_plan", lambda: None)
    try:
        page._export_content("xlsx", "detail")                   # noqa: SLF001
        assert plan_calls == [("Excel（订货明细）", "detail")]
        monkeypatch.setattr(page, "_final_sheet_plan", lambda: object())
        page._export_content("xlsx", "detail")                   # noqa: SLF001
        assert len(plan_calls) == 1, "带「原始表」的工作簿照旧一次写成「最终表」"
        assert export_calls and export_calls[-1][0] == "export_content_as"
    finally:
        page.deleteLater()


# ---------------------------------------------------------------- 网页版：类型与 detail 也走 plan

pytest.importorskip("fastapi")

from tests.test_web_format import _add, _logged_in, _upload, _wait_queue, app  # noqa: E402,F401


def _template_xlsx() -> bytes:
    import io

    wb = Workbook()
    a = wb.active
    a["A1"] = "送货单"
    a["A2"] = "客户："
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_web_passes_template_kind_into_the_plan(app, monkeypatch):
    from bll.formats import convert_jobs

    seen = {}
    monkeypatch.setattr(convert_jobs, "plan_docs", lambda *a, **k: (seen.update(k) or (None, "没填出这份单据。")))
    client, h = _logged_in(app)
    with client:
        src = f"staged-{_upload(client, h, '下单资料.txt', '需方 冠鲁'.encode('utf-8'))}"
        _add(client, h, app, [src])
        tpl = f"staged-{_upload(client, h, '空白表.xlsx', _template_xlsx())}"
        got = _add(client, h, app, [tpl], template=True)
        assert got["template_ok"], got
        body = {"sources": [{"src": src}], "target": "xlsx", "option": "other", "template": tpl,
                "template_kind": "contract"}
        out = client.post("/api/format/convert", json=body, headers=h).json()
        assert "queued" in out, out
        _wait_queue(client, out["queued"])
        assert seen["template_kind"] == "contract" and seen["layout_key"] == "other"


def test_web_routes_detail_to_the_plan_flow(app, monkeypatch):
    from bll.formats import convert_jobs

    seen = {}
    monkeypatch.setattr(convert_jobs, "plan_docs", lambda *a, **k: (seen.update(k) or (None, "没整理出表。")))
    client, h = _logged_in(app)
    with client:
        src = f"staged-{_upload(client, h, '下单资料.txt', '编号 BL-01 数量 2'.encode('utf-8'))}"
        _add(client, h, app, [src])
        out = client.post("/api/format/convert",
                          json={"sources": [{"src": src}], "target": "xlsx", "option": "detail"},
                          headers=h).json()
        assert "queued" in out, out
        _wait_queue(client, out["queued"])
        assert seen["layout_key"] == "detail"
