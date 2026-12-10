"""跑两遍比一比（2026-10-23 用户拍板「现在做」，`bll/formats/twice.py`）。

同一份原件让模型填两遍，两遍不一样的那几格清空、交给缺漏确认窗问人：那一格的下拉是两遍各自给的值，
编辑框空着开；人答了之后 `ai_form.rebuild` 整个 `_build` 重跑（面积、金额、合计跟着重算）。
两遍里只有一个值在原文里找得到的数字格直接用它；程序自己补得上的不问；只在一遍里有的行不问、只进回执。
"""

from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("openpyxl")

from tests.test_format_ai_form import _ITEMS, _SOURCE, _content, _payload  # noqa: E402


def _two(monkeypatch, first: str, second: str, *, second_error: bool = False, first_error: bool = False) -> dict:
    """假模型：主线程那一遍回 `first`，另起的那一遍（线程名 twice_*）回 `second`。"""
    import bll.ai.llm_client as client
    from bll.ai.llm_client import ChatResult, LlmError

    seen = {"calls": 0}
    lock = threading.Lock()

    def fake_chat(messages, **kw):
        with lock:
            seen["calls"] += 1
        other = threading.current_thread().name.startswith("twice")
        if (other and second_error) or (not other and first_error):
            raise LlmError("连不上模型服务")
        text = second if other else first
        cb = kw.get("stream_cb")
        if cb is not None:
            cb(text)
        return ChatResult(content=text, finish_reason="stop")

    monkeypatch.setattr(client, "chat", fake_chat)
    return seen


def _items(**rows) -> list:
    out = [dict(it) for it in _ITEMS]
    for idx, over in rows.items():
        out[int(idx[1:])].update(over)
    return out


# ---------------------------------------------------------------- 比（纯函数）

def _cmp(a: dict, b: dict, src: str = "", header=None, items=True):
    from bll.formats import twice

    return twice.compare(a, b, header=header or {"customer": "需方"}, source_text=src, items=items, cfg=None)


def test_a_header_cell_that_differs_is_asked_with_both_values():
    res = _cmp({"customer": "肖文"}, {"customer": "昆山越翔"})
    assert [(c.path, c.choices, c.take) for c in res.cells] == [("customer", ["肖文", "昆山越翔"], None)]
    same = _cmp({"customer": "0532-1234567"}, {"customer": "0532 1234567"})
    assert same.cells == [], "空白与标点不算不一样"
    one = _cmp({"customer": "肖文"}, {"customer": None})
    assert one.cells[0].choices == ["肖文"], "一遍有、一遍没有也算不一样"


def test_a_number_only_one_run_found_in_the_source_is_taken():
    res = _cmp({"deposit": "19000"}, {"deposit": "15000"}, src="定金 19000 元", header={"deposit": "预付定金"})
    assert res.cells[0].take == "19000" and res.cells[0].choices == ["19000"]
    both = _cmp({"deposit": "19000"}, {"deposit": "15000"}, src="定金 19000 元 旧单 15000", header={"deposit": "预付定金"})
    assert both.cells[0].take is None and both.cells[0].choices == ["19000", "15000"]


def test_height_and_width_written_the_other_way_round_is_one_question():
    a = {"items": [{"glass_no": "B-1", "height_mm": "6879", "width_mm": "1009", "qty": "1"}]}
    b = {"items": [{"glass_no": "B-1", "height_mm": "1009", "width_mm": "6879", "qty": "1"}]}
    res = _cmp(a, b, src="B-1 1009*6879 1块", header={})
    assert [(c.path, c.label, c.choices) for c in res.cells] == [
        ("items.0.size", "B-1 高×宽（mm）", ["6879×1009", "1009×6879"])]


def test_unit_price_missing_in_one_run_is_asked():
    a = {"items": [{"glass_no": "", "height_mm": "2000", "width_mm": "1000", "qty": "2", "unit_price": "165"}]}
    b = {"items": [{"glass_no": "", "height_mm": "2000", "width_mm": "1000", "qty": "2", "unit_price": None}]}
    res = _cmp(a, b, header={})
    assert [(c.path, c.label, c.choices) for c in res.cells] == [("items.0.unit_price", "第 1 行 单价", ["165"])]


def test_product_names_compare_only_what_makes_another_glass():
    def diff(x, y):
        a = {"items": [{"glass_no": "A", "product_config": x}]}
        b = {"items": [{"glass_no": "A", "product_config": y}]}
        return [c.path for c in _cmp(a, b, header={}).cells]

    assert diff("6钢+12A+6钢", "6mm钢化+12A+6mm钢化") == []
    assert diff("15mm白玻+PVB（瓷白）+15mm白玻", "15+15夹胶") == []
    assert diff("6+12A+6", "8+12A+8") == ["items.0.product_config"]
    assert diff("19mm钢化", "19mm超白钢化") == ["items.0.product_config"]
    assert diff("6+12Ar+6", "6+12A+6") == ["items.0.product_config"]


def test_rows_in_only_one_run_are_not_asked_but_counted():
    a = {"items": [{"glass_no": "A1", "qty": "1"}, {"glass_no": "A2", "qty": "2"}, {"glass_no": "A3", "qty": "3"}]}
    b = {"items": [{"glass_no": "A1", "qty": "1"}, {"glass_no": "A3", "qty": "4"}]}
    res = _cmp(a, b, header={})
    assert res.unmatched == 1 and (res.rows_a, res.rows_b) == (3, 2)
    assert [(c.path, c.choices) for c in res.cells] == [("items.2.qty", ["3", "4"])], "配上的行照比，行号是第一遍的"
    swapped_no = _cmp({"items": [{"glass_no": "FF-0C", "qty": "1"}, {"glass_no": "FF-1", "qty": "1"},
                                 {"glass_no": "FF-2", "qty": "1"}, {"glass_no": "FF-3", "qty": "1"},
                                 {"glass_no": "FF-4", "qty": "1"}]},
                      {"items": [{"glass_no": "FF-OC", "qty": "1"}, {"glass_no": "FF-1", "qty": "1"},
                                 {"glass_no": "FF-2", "qty": "1"}, {"glass_no": "FF-3", "qty": "1"},
                                 {"glass_no": "FF-4", "qty": "1"}]}, header={})
    assert [(c.path, c.choices) for c in swapped_no.cells] == [("items.0.glass_no", ["FF-0C", "FF-OC"])]


def test_what_the_gate_clears_decides_before_anyone_is_asked():
    """两遍各自先过落地前核对：被清掉的值不摆成选项；只剩一遍的值、另一遍写了却被清掉 → 直接用留下的。"""
    from bll.formats import twice

    a = {"project_name": "天津工地", "items": [{"glass_no": "A", "qty": "5"}]}
    b = {"project_name": None, "items": [{"glass_no": "A", "qty": "4"}]}
    a_kept = {"project_name": None, "items": [{"glass_no": "A", "qty": "5"}]}
    b_kept = {"project_name": None, "items": [{"glass_no": "A", "qty": None}]}
    res = twice.compare(a, b, header={"project_name": "项目名称"}, a_kept=a_kept, b_kept=b_kept)
    assert [(c.path, c.choices, c.take) for c in res.cells] == [("items.0.qty", ["5"], "5")]


def test_twice_follows_formats_yaml_and_skips_rule_trials(monkeypatch):
    from bll.formats import twice

    assert twice.DEFAULTS["enabled"] is True
    assert twice.settings({"twice": {"enabled": False}})["enabled"] is False
    assert twice.settings({"twice": {"layouts": ["order"]}})["layouts"] == ["order"]
    from bll.rules import drafts

    monkeypatch.setattr(drafts, "in_trial", lambda: True)
    assert twice.enabled_for("contract", {"twice": {"enabled": True}}) is False


# ---------------------------------------------------------------- 填表那一路

@pytest.mark.twice_pass
def test_identical_runs_change_nothing(monkeypatch):
    from bll.formats.ai_form import fill_doc_form

    seen = _two(monkeypatch, _payload(), _payload())
    form = fill_doc_form(_content(), "contract")
    assert seen["calls"] == 2 and form.ok
    assert form.twice.ran and form.twice.cells == [] and form.twice.asks == []
    assert form.data["customer"] == "河北金昌达玻璃制品有限公司" and form.data["total_amount"] == 93395.15
    assert form.prebuild == {}, "没有不一样的格子，不留重算那一份"


@pytest.mark.twice_pass
def test_a_disagreeing_customer_is_cleared_and_offered_as_choices(monkeypatch):
    from bll.formats import any_export
    from bll.formats.ai_form import fill_doc_form
    from bll.formats.excel_layouts import load_layout

    _two(monkeypatch, _payload(), _payload(customer="肖文"))
    form = fill_doc_form(_content(_SOURCE + "聊天：肖文\n"), "contract")
    assert form.ok and form.values["customer"] == "" and form.data["customer"] == ""
    asks = any_export._plan_asks(form, load_layout("contract"))           # noqa: SLF001
    assert "customer" in [k for k, _l, _v in asks]
    assert form.twice.choices["customer"] == ["河北金昌达玻璃制品有限公司", "肖文"]
    assert all(v == "" for k, _l, v in asks if k == "customer"), "编辑框空着开，一个都不替人选"


@pytest.mark.twice_pass
def test_a_swapped_size_is_asked_and_the_answer_rebuilds_the_money(monkeypatch):
    from bll.formats import any_export, ai_form
    from bll.formats.excel_layouts import load_layout

    b = _payload(items=_items(r1={"height_mm": "3063", "width_mm": "7920", "area_m2": None, "amount": None}))
    _two(monkeypatch, _payload(), b)
    form = ai_form.fill_doc_form(_content(), "contract")
    row = form.data["items"][1]
    assert row["height_mm"] is None and row["width_mm"] is None, "两遍写反了的那一行宽高清空"
    assert form.data["total_amount"] is None, "那一行算不出，合计不给"
    asks = any_export._plan_asks(form, load_layout("contract"))           # noqa: SLF001
    assert ("twice:items.1.size", "第 2 行 高×宽（mm）", "") in asks
    assert form.twice.choices["twice:items.1.size"] == ["7920×3063", "3063×7920"]
    values, data = ai_form.rebuild(form, {"twice:items.1.size": "7920×3063"})
    assert (data["items"][1]["height_mm"], data["items"][1]["width_mm"]) == (7920, 3063)
    assert data["total_amount"] == 93395.15, "人答了之后面积金额合计跟着重算"
    assert values["customer"] == "河北金昌达玻璃制品有限公司"


@pytest.mark.twice_pass
def test_render_plan_takes_the_answer_through_rebuild(monkeypatch, tmp_path):
    from bll.formats import any_export, ai_form
    from bll.formats.excel_layouts import load_layout

    # 4 原文里没有：直接用 5，不问
    _two(monkeypatch, _payload(), _payload(items=_items(r1={"qty": "4", "area_m2": None, "amount": None})))
    form = ai_form.fill_doc_form(_content(), "contract")
    assert form.twice.taken() == 1 and form.data["items"][1]["qty"] == 5 and form.twice.asks == []
    # 1 原文里也有（第 1 行）：两个都摆，问人
    _two(monkeypatch, _payload(), _payload(items=_items(r1={"qty": "1", "area_m2": None, "amount": None})))
    form = ai_form.fill_doc_form(_content(), "contract")
    plan = any_export.DocPlan(layout_key="contract", title="加工承揽合同", form=form, ok=True)
    plan.asks = any_export._plan_asks(form, load_layout("contract"))      # noqa: SLF001
    assert "twice:items.1.qty" in [k for k, _l, _v in plan.asks]
    assert form.twice.choices["twice:items.1.qty"] == ["5", "1"]
    seen = {}
    real = ai_form.rebuild

    def spy(f, answers):
        seen["answers"] = dict(answers)
        return real(f, answers)

    monkeypatch.setattr(ai_form, "rebuild", spy)
    path, _said = any_export.render_plan(plan, out_path=tmp_path / "合同.xlsx",
                                         filled={"twice:items.1.qty": "5", "customer_tel": "0532-1234567"})
    assert path and seen["answers"] == {"twice:items.1.qty": "5"}
    import openpyxl

    text = "\n".join(str(c.value) for ws in openpyxl.load_workbook(path).worksheets
                     for r in ws.iter_rows() for c in r if c.value is not None)
    assert "0532-1234567" in text, "别的几格照旧由 apply_answers 并进来"


@pytest.mark.twice_pass
def test_a_disagreeing_pickup_is_asked_and_answered(monkeypatch):
    from bll.formats import any_export, ai_form
    from bll.formats.excel_layouts import load_layout

    src = _SOURCE.replace("提货方式：自提", "提货方式：自提或代办运输")
    _two(monkeypatch, _payload(), _payload(delivery_mode="代办运输"))
    form = ai_form.fill_doc_form(_content(src), "contract")
    assert "delivery_mode" not in form.values
    asks = any_export._plan_asks(form, load_layout("contract"))           # noqa: SLF001
    assert ("twice:delivery_mode", "提货方式", "") in asks
    assert form.twice.choices["twice:delivery_mode"] == ["自提", "代办运输"]
    values, _data = ai_form.rebuild(form, {"twice:delivery_mode": "自提"})
    assert values["delivery_mode"] == "甲方自提"


@pytest.mark.twice_pass
def test_a_cell_the_program_fills_by_itself_is_not_asked(monkeypatch):
    """开单当天：订货时间由程序填，两遍不一样也不问。"""
    from bll.formats import ai_form

    monkeypatch.setattr(ai_form, "_wording", lambda: {"order_date_today": True})
    _two(monkeypatch, _payload(), _payload(order_date="2026 年 08月 18日"))
    form = ai_form.fill_doc_form(_content(_SOURCE + "2026 年 08月 18日\n"), "contract")
    assert form.values["order_date"] and "order_date" not in form.twice.choices
    assert [c.path for c in form.twice.cells] == []


@pytest.mark.twice_pass
def test_a_value_the_gate_clears_anyway_is_not_a_disagreement(monkeypatch):
    """2026-10-23 真跑组1：一遍写了「天津工地」、一遍空着——项目名称以「工地」结尾的落地前核对本来就清掉，
    不该算不一样、更不该摆进下拉。"""
    from bll.formats.ai_form import fill_doc_form

    _two(monkeypatch, _payload(project_name="天津工地"), _payload(project_name=None))
    form = fill_doc_form(_content(_SOURCE + "送天津工地\n"), "contract")
    assert form.twice.cells == [] and form.twice.asks == []
    assert form.data["project_name"] == ""


@pytest.mark.twice_pass
def test_one_run_failing_falls_back_to_the_other(monkeypatch):
    from bll.formats.ai_form import fill_doc_form

    _two(monkeypatch, _payload(), _payload(), second_error=True)
    form = fill_doc_form(_content(), "contract")
    assert form.ok and form.twice.ran is False and "第二遍没成" in form.twice.why
    assert form.data["total_amount"] == 93395.15
    _two(monkeypatch, _payload(), _payload(), first_error=True)
    form = fill_doc_form(_content(), "contract")
    assert form.ok and form.twice is None, "第一遍没成照另一遍往下走"


@pytest.mark.twice_pass
def test_the_receipt_says_what_was_compared_without_values(monkeypatch):
    from bll.formats import ai_form, convert_log

    got = {}
    monkeypatch.setattr(convert_log, "record", lambda **kw: got.update(kw))
    _two(monkeypatch, _payload(), _payload(customer="肖文"))
    ai_form.fill_doc_form(_content(_SOURCE + "聊天：肖文\n"), "contract")
    receipt = got["twice"]
    assert receipt["跑了吗"] is True and receipt["不一样的格"] == ["customer"]
    assert "肖文" not in json.dumps(receipt, ensure_ascii=False), "回执不记值"


@pytest.mark.twice_pass
def test_pictures_are_transcribed_once_per_run(monkeypatch):
    """两次转换之间不一样的格子多半出在看图抄字这一步（2026-10-23 比对组十组）：两遍各抄一份、各填一份。"""
    import copy

    import bll.ai.llm_client as client
    from bll.ai.llm_client import ChatResult
    from bll.formats import ai_form
    from bll.formats.content import Content

    pic = Content(path="a.png", kind="image", fmt="image", text="", ok=True, images=[b"png"])
    calls = {"transcribe": 0}

    def fake_transcribe(content, **_kw):
        calls["transcribe"] += 1
        other = threading.current_thread().name.startswith("twice")
        got = copy.copy(content)
        got.images = []
        got.text = _SOURCE.replace("提货方式：自提", "提货方式：代办运输" if other else "提货方式：自提")
        return got, ""

    def fake_chat(messages, **kw):
        text = _payload(delivery_mode="代办运输") if "提货方式：代办运输" in messages[0]["content"] else _payload()
        return ChatResult(content=text, finish_reason="stop")

    monkeypatch.setattr(ai_form, "transcribe_first", fake_transcribe)
    monkeypatch.setattr(client, "chat", fake_chat)
    form = ai_form.fill_doc_form(pic, "contract")
    assert calls["transcribe"] == 2
    assert [c.path for c in form.twice.cells] == ["delivery_mode"]
    assert form.twice.choices["twice:delivery_mode"] == ["自提", "代办运输"]


def test_twice_off_asks_the_model_once(monkeypatch):
    from bll.formats.ai_form import fill_doc_form

    seen = _two(monkeypatch, _payload(), _payload(customer="肖文"))
    form = fill_doc_form(_content(), "contract")
    assert seen["calls"] == 1 and form.twice is None and form.data["customer"] == "河北金昌达玻璃制品有限公司"


# ---------------------------------------------------------------- 确认窗

@pytest.mark.twice_pass
def test_regrouping_by_the_marks_still_runs_over_cells_the_two_runs_disagreed_on(monkeypatch):
    """两遍在带手写记号的几行上分组不一样（2026-10-24 第二遍换 kimi-k3 真跑组4 撞到的）：清掉的那几格不许把
    按记号重新分组那一步挡住。原先它们也进了重分组的 `protected`，清空的产品名称让「带记号的与其余的各是一种」
    判不成立、整步不做，连两遍都填错的那一行也没改过来，最后合同上几行空着、一行印错；第一遍单独跑反倒全对。
    重分组是程序按原文的记号与报价定的，它填上了的格就不再问。"""
    from bll.ai.llm_client import ChatResult
    from bll.formats.ai_form import fill_doc_form
    from bll.formats.content import Content
    from tests.test_mark_regroup import GOOD, SOURCE, _reply
    from tests.test_mark_regroup import _items as regroup_items
    import bll.ai.llm_client as client

    def fill(rows):
        return json.dumps({"customer": "某某玻璃制品有限公司", "contract_no": None, "order_date": None,
                           "delivery_date": None, "requirements": "精磨四边。", "delivery_mode": None,
                           "items": rows, "extras": [], "total_qty": None, "total_area": None,
                           "total_amount": None, "deposit": None, "balance": None, "texts": [],
                           "note": "订货明细"}, ensure_ascii=False)

    first = regroup_items()                            # 照底单上印的分组抄：A-01、A-03 写成了 15mm
    second = regroup_items()
    for row in second:
        if row["glass_no"] == "A-03":                  # 另一遍改对了 A-03，A-01 两遍一样地错
            row.update(product_config="10mm超白钢化", unit_price="130.00")
    asked: list = []

    def fake_chat(messages, **kw):
        text = messages[0]["content"]
        asked.append(text)
        if text.startswith("你是填单员。原文是一张"):
            payload = _reply(GOOD)
        else:
            payload = fill(second if threading.current_thread().name.startswith("twice") else first)
        cb = kw.get("stream_cb")
        if cb is not None:
            cb(payload)
        return ChatResult(content=payload, finish_reason="stop")

    monkeypatch.setattr(client, "chat", fake_chat)
    content = Content(path="x.pdf", kind="pdf_text", fmt="pdf_text", text=SOURCE, ok=True, note="文字版 PDF，共 1 页")
    form = fill_doc_form(content, "contract")
    assert form.ok, form.note
    assert "items.2.product_config" in form.twice.receipt()["不一样的格"]
    assert form.regroup is not None and form.regroup.done, "清掉的格不许挡住按记号重新分组"
    got = [(r["glass_no"], r["product_config"], r["unit_price"]) for r in form.data["items"]]
    # A-03 落在报价两档中间的空档：单价空着、按玻璃种类问（2026-12-04 用户拍板，原先取上面那一档 130）
    assert got == [("A-01", "10mm超白钢化", 80.0), ("A-03", "10mm超白钢化", None),
                   ("B-01", "10mm超白钢化", 80.0), ("A-02", "15mm超白钢化", 170.0)]
    assert not [k for k, _l in form.twice.asks if "items" in k], "重分组填上了的格不再问"


def test_the_dialog_offers_the_two_values_but_picks_none():
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QComboBox

    _app = QApplication.instance() or QApplication([])

    from ui.widgets.missing_info_dialog import MissingInfoDialog

    dlg = MissingInfoDialog("加工承揽合同", [("customer", "需方：", ""), ("twice:items.1.size", "第 2 行 高×宽（mm）", "")],
                            choices={"customer": ["河北金昌达", "肖文"]})
    boxes = dlg.findChildren(QComboBox, "missingInfoChoices")
    assert len(boxes) == 1 and [boxes[0].itemText(i) for i in range(boxes[0].count())] == ["河北金昌达", "肖文"]
    assert boxes[0].currentText() == "" and dlg.filled() == {}
    boxes[0].setCurrentIndex(1)
    assert dlg.filled() == {"customer": "肖文"}
    dlg.deleteLater()
