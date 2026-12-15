"""2026-09-20 用户两条：① 转格式遇到缺漏信息要弹窗确认；② 「导出格式」加一条「其他」，
把别的格式的表放进框里让 ai 照着填。

这份盯的是两件事的**承重口径**，别删：
- 「填」与「落文件」是劈开的（`plan_doc_with_layout` / `render_plan`），中间那一下是给人的；
- 人填的值优先于模型，留空就真的空着（铁律 3：不补数）；
- 「其他」那条**绝不覆盖空白表上原有的字**，数字回原文查不到就整格丢掉。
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
from tests.every_row import every_row


def _blank_form(tmp_path: Path, name: str = "送货单空白.xlsx") -> Path:
    """一份**别家的**空白表：抬头 + 一行表头，下面全是空的。"""
    wb = Workbook()
    ws = wb.active
    ws["A1"] = "某某玻璃送货单"
    ws["A2"] = "客户："
    ws["A3"] = "编号"
    ws["B3"] = "规格"
    ws["C3"] = "数量"
    out = tmp_path / name
    wb.save(out)
    return out


def _source(tmp_path: Path) -> Path:
    p = tmp_path / "资料.txt"
    p.write_text("客户：河北金昌达玻璃制品有限公司\n编号 BL-01 规格 4653x1736 数量 2\n",
                 encoding="utf-8")
    return p


def _fake_model(monkeypatch, obj: dict) -> None:
    """把模型那一次调用换成固定答案。`custom_form` 与 `ai_form` 共用 `ai_form._ask`。"""
    import bll.formats.ai_form as af

    monkeypatch.setattr(af, "_ask", lambda prompt, **kw: (obj, ""))


# ---------------------------------------------------------------- 「其他」：人放一张表当版式

def test_a_blank_form_is_read_as_a_picture_and_a_set_of_printed_cells(tmp_path) -> None:
    from bll.formats.custom_form import read_blank_form

    got = read_blank_form(_blank_form(tmp_path))
    assert got.ok, got.why
    assert "A1=某某玻璃送货单" in got.picture and "C3=数量" in got.picture
    # 印着字的格子逐个记下来——渲染时一律不覆盖
    assert (1, 1) in got.printed and (3, 3) in got.printed
    assert (4, 1) not in got.printed          # 表体是空的，那才是要填的地方


def test_only_xlsx_is_accepted_and_says_why(tmp_path) -> None:
    """**能读不能写的格式要当场拒**：openpyxl 写不了 xls，收下它人会以为转成了。"""
    from bll.formats.custom_form import read_blank_form

    p = tmp_path / "不是表.txt"
    p.write_text("这不是一张表", encoding="utf-8")
    got = read_blank_form(p)
    assert not got.ok
    assert "xlsx" in got.why


def test_the_printed_cells_are_never_overwritten(tmp_path) -> None:
    """**这条是这个功能的安全底线**：表上原有的字被改掉，出来的是一份看着像样、
    其实已经被改坏的表——那种表从外观上看不出来，比不填严重得多。"""
    from bll.formats.custom_form import read_blank_form, render_blank_form

    form = read_blank_form(_blank_form(tmp_path))
    out, said = render_blank_form(
        form,
        [("A3", "我要覆盖表头"), ("B2", "河北金昌达"), ("A4", "BL-01"), ("Z9", "表外")],
        tmp_path / "填好.xlsx")
    ws = load_workbook(out).active
    assert ws["A3"].value == "编号", "表头被覆盖了"
    assert ws["B2"].value == "河北金昌达"
    assert ws["A4"].value == "BL-01", "表体行（印着字的最后一行以下）必须填得进去"
    said_all = "；".join(said)
    assert "原本就印着字" in said_all and "表以外" in said_all


def test_merged_cells_label_slots_and_numbers(tmp_path) -> None:
    """2026-10-14 真跑查出的三处：① 写到合并格中间那一格整份抛错、一格都没写出来——改写到左上角；
    ② 标签右边空着的那一格要点给模型看（它把客户、日期写进了标签那一格，全被拒填）；
    ③ 金额、数量写成数（原先整张表都是「以文本形式存储的数字」），手机号、编号照字写。"""
    from bll.formats.custom_form import read_blank_form, render_blank_form

    wb = Workbook()
    ws = wb.active
    ws["A1"] = "某某玻璃送货单"
    ws["A2"] = "客户："
    ws.merge_cells("B2:C2")
    ws["D2"] = "日期："
    ws["A3"] = "编号"
    ws["B3"] = "数量"
    ws["C3"] = "金额"
    ws["D3"] = "电话"
    ws["E3"] = "备注"
    ws.merge_cells("A1:D1")
    src = tmp_path / "合并.xlsx"
    wb.save(src)
    form = read_blank_form(src)
    assert form.ok, form.why
    assert "标签后面空着、等着填的格子：B2（客户：）、E2（日期：）" in form.picture
    out, said = render_blank_form(
        form,
        [("C2", "河北金昌达"), ("B1", "抬头里"), ("A4", "007"), ("B4", "7"), ("C4", "93395.15"),
         ("D4", "13800000000")],
        tmp_path / "填好.xlsx")
    got = load_workbook(out).active
    assert got["B2"].value == "河北金昌达", "写到合并格中间的改写到左上角"
    assert got["A1"].value == "某某玻璃送货单"
    assert "合并格的中间" in "；".join(said)
    assert got["B4"].value == 7 and got["C4"].value == 93395.15
    assert got["A4"].value == "007" and got["D4"].value == "13800000000"


def test_body_rows_below_the_printed_area_are_not_treated_as_outside(tmp_path) -> None:
    """空白表的 `max_row` 正好停在表头那一行，**下面本来就是空的，那才是要填的地方**。
    第一版拿 `nrows` 当写入行界限，于是每一条表体行都被当成「落在表外」拒掉，
    一张送货单只填得进抬头那两格。"""
    from bll.formats.custom_form import read_blank_form, render_blank_form

    form = read_blank_form(_blank_form(tmp_path))
    assert form.nrows == 3
    rows = [(f"A{r}", f"BL-{r:02d}") for r in range(4, 24)]
    out, _said = render_blank_form(form, rows, tmp_path / "很多行.xlsx")
    ws = load_workbook(out).active
    assert ws["A4"].value == "BL-04" and ws["A23"].value == "BL-23"


def test_numbers_the_source_does_not_contain_are_dropped(tmp_path, monkeypatch) -> None:
    """数字回原文查（铁律 1 那道闸门）：查不到就**整格**丢掉并说清丢了几格。"""
    from bll.formats.any_export import plan_doc_with_layout

    _fake_model(monkeypatch, {"cells": [
        {"ref": "B2", "value": "河北金昌达玻璃制品有限公司"},
        {"ref": "C4", "value": "2"},
        {"ref": "C5", "value": "99999"},        # 原文里没有这个数
    ]})
    plan = plan_doc_with_layout([str(_source(tmp_path))], layout_key="other",
                                template=str(_blank_form(tmp_path)))
    assert plan.ok
    refs = [ref for ref, _v in plan.form.cells]
    assert "C4" in refs and "C5" not in refs
    assert any("查不到" in f for f in plan.flags)


def test_choosing_other_without_a_template_says_so(tmp_path) -> None:
    """选了「其他」却没放表：如实说，**不要悄悄退回「不指定」**。"""
    from bll.formats.any_export import plan_doc_with_layout

    plan = plan_doc_with_layout([str(_source(tmp_path))], layout_key="other", template=None)
    assert not plan.ok
    assert "空白表" in plan.note


def test_the_custom_layout_is_offered_only_under_excel() -> None:
    """往那张表的副本上逐格写字，产物只能是 xlsx——在「转 PDF / 转 Word」下面摆出来是骗人。"""
    from PySide6.QtWidgets import QApplication

    from activity.format_activity import FormatActivity
    from bll.formats.any_export import CUSTOM_LAYOUT

    _app = QApplication.instance() or QApplication([])
    page = FormatActivity()
    page.refresh()
    assert CUSTOM_LAYOUT in [v for v, _t, _ok in page._options_for("xlsx")]   # noqa: SLF001
    for target in ("pdf", "docx"):
        assert CUSTOM_LAYOUT not in [v for v, _t, _ok in page._options_for(target)]  # noqa: SLF001


# ---------------------------------------------------------------- 缺漏确认

def test_the_plan_lists_the_blanks_the_model_left_empty(tmp_path, monkeypatch) -> None:
    """`asks` = **模板上有这一格、而模型没填出来**的那些。判据是确定性的
    （扫模板的 `{{key}}`），不是让模型自评缺不缺（铁律 1）。"""
    from bll.formats.any_export import plan_doc_with_layout

    _fake_model(monkeypatch, {
        "customer": "河北金昌达玻璃制品有限公司",
        "items": [{"glass_no": "BL-01", "height_mm": 4653, "width_mm": 1736, "qty": 2}],
    })
    plan = plan_doc_with_layout([str(_source(tmp_path))], layout_key="contract")
    assert plan.ok
    keys = [k for k, _label, _v in plan.asks]
    assert "customer_tel" in keys, "需方电话没填出来，该问"
    assert "customer" not in keys, "需方模型填出来了，不该再问"
    # 合同号那一格程序填这一单的订单号，不问人也不问模型（2026-10-23 只用订单号）
    assert "contract_no" not in keys
    # 标签是**表上那句话**，不是我们另起的叫法
    labels = {k: label for k, label, _v in plan.asks}
    assert "电 话" in labels["customer_tel"]


def test_what_the_person_types_wins_over_the_model(tmp_path, monkeypatch) -> None:
    """铁律 2 的口径：参数原值回显给人，人明确写进去的那一份才作数。"""
    from bll.formats.any_export import plan_doc_with_layout, render_plan

    _fake_model(monkeypatch, {
        "customer": "河北金昌达玻璃制品有限公司",
        "items": [{"glass_no": "BL-01", "height_mm": 4653, "width_mm": 1736, "qty": 2}],
    })
    plan = plan_doc_with_layout([str(_source(tmp_path))], layout_key="contract", order_no="JX261020001")
    out, said = render_plan(plan, out_path=tmp_path / "补了.xlsx",
                            filled={"customer_tel": "0311-12345678", "contract_no": "20261020051-1"})
    body = "".join(str(c.value) for r in load_workbook(out).active.iter_rows()
                   for c in r if c.value)
    assert "0311-12345678" in body
    # 合同号那一格是程序给的订单号：人在窗里补的值（窗本来也不问它）不顶掉它（2026-10-23）
    assert "合同号：JX261020001" in body and "20261020051-1" not in body
    # 2026-10-15：「其中 N 格是你在确认窗里手填的」不再接在结果后面（结果只说一句）
    assert "手填" not in said and "要注意的" not in said, said


def test_leaving_a_blank_empty_writes_nothing_at_all(tmp_path, monkeypatch) -> None:
    """留空就真的空着——**一个数都不补**（铁律 3）。"""
    from bll.formats.any_export import plan_doc_with_layout, render_plan

    _fake_model(monkeypatch, {
        "customer": "河北金昌达玻璃制品有限公司",
        "items": [{"glass_no": "BL-01", "height_mm": 4653, "width_mm": 1736, "qty": 2}],
    })
    plan = plan_doc_with_layout([str(_source(tmp_path))], layout_key="contract")
    out, _said = render_plan(plan, out_path=tmp_path / "没补.xlsx", filled={})
    ws = load_workbook(out).active
    # 合同号那一格：既不该留着 {{contract_no}}，也不该冒出一个 0 或今天的日期
    body = [str(c.value) for r in ws.iter_rows() for c in r if c.value]
    assert not any("{{" in s for s in body), "占位符漏到成品上了"
    assert not any(s.strip() == "0" for s in body), "空着的格子被补成 0 了"


def test_the_one_shot_entry_point_still_behaves_the_same(tmp_path, monkeypatch) -> None:
    """`export_doc_with_layout`（用例 / AI 工具那条）**不弹窗、一口气跑完**，
    行为逐字不变——它现在只是把 plan + render 串起来。"""
    from bll.formats.any_export import export_doc_with_layout

    _fake_model(monkeypatch, {
        "customer": "河北金昌达玻璃制品有限公司",
        "items": [{"glass_no": "BL-01", "height_mm": 4653, "width_mm": 1736, "qty": 2}],
    })
    out, said = export_doc_with_layout([str(_source(tmp_path))], layout_key="contract",
                                       out_path=tmp_path / "一口气.xlsx")
    assert out and Path(out).is_file(), said
    assert "加工承揽合同" in said


def test_the_dialog_returns_only_what_was_typed() -> None:
    """确认窗**空着开**（不替人预填，铁律 3），只把真填了字的那几格交回去。"""
    from PySide6.QtWidgets import QApplication

    from ui.widgets.missing_info_dialog import MissingInfoDialog

    _app = QApplication.instance() or QApplication([])
    dlg = MissingInfoDialog("加工承揽合同", [("contract_no", "合同号：＿＿", ""),
                                             ("order_date", "订货时间：＿＿", "")])
    assert dlg.filled() == {}, "一个格子都不该替人填"
    dlg._edits["contract_no"].setText("  JX-1  ")        # noqa: SLF001
    assert dlg.filled() == {"contract_no": "JX-1"}, "要去掉首尾空格，空的那格不返回"


def test_confirming_is_on_by_default_even_when_the_config_section_is_missing() -> None:
    """**代码层缺省是弹**——升级上来的机器读不到新增的配置段（`bll/config` 命中第一份
    就整份返回、不与模板合并），这个坑本仓踩过五次了。"""
    from PySide6.QtWidgets import QApplication

    from activity.format_activity import FormatActivity

    _app = QApplication.instance() or QApplication([])
    page = FormatActivity()
    import bll.formats.content as content_mod

    real = content_mod.load_formats_config
    try:
        content_mod.load_formats_config = lambda: {}        # 老配置：没有这一格
        assert page._confirm_missing() is True              # noqa: SLF001
        content_mod.load_formats_config = lambda: {"confirm_missing": False}
        assert page._confirm_missing() is False             # noqa: SLF001
    finally:
        content_mod.load_formats_config = real


@every_row("layout_key", ["contract", "order", "statement"])
def test_every_doc_layout_can_be_planned_and_rendered(tmp_path, monkeypatch, layout_key) -> None:
    """劈成两半之后，厂里那几种版式**每一种**都还走得通（别只验合同那一种）。"""
    from bll.formats.any_export import plan_doc_with_layout, render_plan

    _fake_model(monkeypatch, {
        "customer": "河北金昌达玻璃制品有限公司",
        "items": [{"glass_no": "BL-01", "height_mm": 4653, "width_mm": 1736, "qty": 2,
                   "unit_price": 700, "amount": 16093.98, "area_m2": 22.9914}],
    })
    plan = plan_doc_with_layout([str(_source(tmp_path))], layout_key=layout_key)
    assert plan.ok, plan.note
    out, said = render_plan(plan, out_path=tmp_path / f"{layout_key}.xlsx")
    assert out and Path(out).is_file(), said


def test_the_template_box_follows_the_selection(tmp_path) -> None:
    """选了「其他」框才出来，切走就收起。

    **这条是实测逼出来的**：第一版把这一句写在 `_fill_option_combo` 里，而换第二个框里
    那一条走的是 `_on_option_changed`，它**有意不重建那个框**（2026-09-16「点了别的格式，
    但是切不过去」那条修法）——于是人选中「其他」，框根本不出来，而选项确实是 other，
    点「确认转换」只会得到一句「先把空白表放进框里」，人却找不到那个框。
    """
    from PySide6.QtWidgets import QApplication

    from activity.format_activity import FormatActivity

    _app = QApplication.instance() or QApplication([])
    page = FormatActivity()
    page.refresh()
    page.show()
    try:
        def _pick(combo, value):
            for i in range(combo.count()):
                if combo.itemData(i) == value:
                    combo.setCurrentIndex(i)
                    return True
            return False

        assert _pick(page._fmt_combo, "xlsx")                # noqa: SLF001
        assert not page._tpl_box.isVisible()                 # noqa: SLF001
        assert _pick(page._layout_combo, "other")            # noqa: SLF001
        assert page._tpl_box.isVisible(), "选了「其他」，放版式的框必须出来"  # noqa: SLF001
        page._layout_combo.setCurrentIndex(0)                # noqa: SLF001 - 切回「不指定」
        assert not page._tpl_box.isVisible()                 # noqa: SLF001
        assert _pick(page._fmt_combo, "pdf")                 # noqa: SLF001 - 转 PDF 没有「其他」
        assert not page._tpl_box.isVisible()                 # noqa: SLF001
    finally:
        page.hide()


def test_choosing_other_with_an_empty_box_says_why_it_did_not_run(tmp_path) -> None:
    """选了「其他」却没放表就点确认：**说清为什么没转**，别静默 return
    （2026-09-16 复核记的那条「按钮亮着、点下去不出文件、提示条一个字不变」）。
    2026-09-28 铁律 12：只说原因（空白表那个框里没有表），不再接「放进下面那个框里（要 .xlsx…）」的指路。"""
    from PySide6.QtWidgets import QApplication

    from activity.format_activity import FormatActivity

    _app = QApplication.instance() or QApplication([])
    page = FormatActivity()
    page.refresh()
    # 左边那个框**有**要转的资料，右边那个放版式的框空着——要验的正是这一种
    page._source_path = str(_source(tmp_path))                # noqa: SLF001
    page._run_doc_plan("Excel（其他）", layout_key="other")   # noqa: SLF001
    said = page._hint.text()                                  # noqa: SLF001
    assert "空白表" in said and "没有转" in said, said
    assert page._export_worker is None, "没放表就不该起线程"   # noqa: SLF001


def test_the_custom_layout_key_is_the_same_on_both_sides() -> None:
    """界面那份字面量与 bll 那份必须一样。

    两边不一致时：界面选了「其他」，bll 认不出那个 key，于是走到「不指定」那条通用表
    ——**一声不吭地转出另一种东西**。界面那边有意不 import bll（那个文件一个模块级的
    bll import 都没有，`any_export` 一进来就拖着 openpyxl 整条链，而页面建得起来是在
    启动路上的事），所以两边各写一份、由这条用例钉死（同
    `sheets.is_scale_pair is pdf_scale.is_scale_pair` 那条的办法）。
    """
    from activity.format_activity import _CUSTOM_LAYOUT      # noqa: PLC2701
    from bll.formats.any_export import CUSTOM_LAYOUT

    assert _CUSTOM_LAYOUT == CUSTOM_LAYOUT
