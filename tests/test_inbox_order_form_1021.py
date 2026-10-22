"""AI 收件箱照《下单信息表（新）》与《必查-从客户那来的信息》改的清单（2026-10-21），页签上直接勾「是 / 否」
（2026-10-22 改成下拉：列全部选项，核查推断出来的、人定的那一个直接摆着）。

用户给的三份（`docs/ai收件箱/`）：下单信息表（新）定有哪几项、先后与选项；必查表上大字的是必查的（重要）、小字的是选了
「是」之后才问的选项（可不填）；截图上批的「更改为可直接勾选的是/否，是则跳出填空框或其它选项的选择」。

全部落在临时库（`tmp_path`）或 conftest 隔离过的库里，零联网、零模型。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
import yaml  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.inbox import ai_read, answers, checklist, evidence, facts_store, handoff, service  # noqa: E402
from bll.inbox.checklist import (INFERRED, MANUAL, MISSING, PARTIAL, RECEIVED, Evidence,  # noqa: E402
                                 ItemResult)
from bll.inbox.config import inbox_settings  # noqa: E402
from tests import probes_inbox as probe  # noqa: E402
from tests.inbox_builders import add_contract, add_file, add_material, add_order, item, new_db  # noqa: E402
from ui.widgets.inbox_panel import InboxPanel, InboxPickDialog, option_name  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _specs() -> dict:
    return {s.key: s for s in checklist.load_specs(inbox_settings())}


def _resolve(evs, answers_=None) -> dict:
    settings = inbox_settings()
    res = checklist.resolve(checklist.load_specs(settings), evs, answers_ or {}, settings["synonyms"],
                            settings["negations"])
    return {r.spec.key: r for r in res}


# ======================================================================= 清单：「否 / 是」与具体

def test_yes_no_items_and_the_options_that_want_a_word_more():
    s = _specs()
    assert s["temper"].no_option == "不钢化" and s["temper"].yes_options == ("全钢", "半钢", "弯钢")
    assert s["packaging"].no_option == "铁架裸片" and s["packaging"].detail == ("特殊包装",)
    assert s["rebate"].no_option == "否" and s["rebate"].detail == ()          # 返利的价格不在这里写（敏感）
    assert s["raw_glass"].detail == ("是",)                                    # 是：写哪家的原片
    assert s["edge"].no_option == "" and s["edge"].detail == ("其他",)          # 没「否」：一个选项一颗键
    assert s["gas"].no_option == "否" and s["gas"].yes_options == ("氩气", "其他") and s["gas"].detail == ("其他",)
    assert s["frit_pattern"].detail == ()                                      # 其他（附图纸）：图放进文件夹
    assert s["transport"].no_option == ""
    assert option_name("是（附图纸）") == "是" and option_name("我司送货（附位置）") == "我司送货"
    assert option_name("是（提供价格）") == "是" and option_name("全钢") == "全钢"


def test_follow_ups_are_the_small_items_under_a_big_one():
    specs = checklist.load_specs(inbox_settings())

    def keys(key, opt):
        return [f.key for f in checklist.follow_ups(specs, key, opt)]

    assert keys("temper", "全钢") == ["mark", "mark_position", "heat_soak"]     # 马克图纸是附件：不在窗里填
    assert keys("temper", "不钢化") == []
    assert keys("laminated", "是") == ["film_type", "film_color", "film_thickness"]
    assert keys("insulated", "是") == ["spacer_color", "spacer", "spacer_method", "gas", "sealant", "seal_depth"]
    assert keys("frit", "是") == ["frit_pattern", "frit_color"]
    assert keys("transport", "我司送货（附位置）") == ["delivery_address"]
    assert keys("transport", "客户自提") == []
    assert keys("shape", "是（附图纸）") == []


# ======================================================================= 零模型取证

def _by_key(evs) -> dict:
    out: dict = {}
    for e in evs:
        out.setdefault(e.key, []).append(e)
    return out


def test_the_glass_config_settles_laminated_insulated_and_temper():
    base = dict(source="料单 · 玻璃配置", scope="x", lines=2)
    hollow = _by_key(evidence.config_evidence("6钢+12A+6钢", 2, dict(base)))
    assert [e.value for e in hollow["laminated"]] == ["否"] and [e.value for e in hollow["insulated"]] == ["是"]
    assert [e.value for e in hollow["temper"]] == ["全钢"]
    lam = _by_key(evidence.config_evidence("8超白钢+1.52PVB+8超白钢", 2, dict(base)))
    assert lam["laminated"][0].value == "是" and lam["insulated"][0].value == "否"
    assert _by_key(evidence.config_evidence("12mm超白弯钢", 1, dict(base)))["temper"][0].value == "弯钢"
    assert _by_key(evidence.config_evidence("6彩釉钢化", 1, dict(base)))["frit"][0].value == "是"
    plain = _by_key(evidence.config_evidence("6mm白玻", 2, dict(base)))["temper"][0]
    assert plain.value == "没写" and plain.partial == "2 行没写钢不钢" and plain.blank
    bad = _by_key(evidence.config_evidence("", 1, dict(base)))
    for key in ("laminated", "insulated", "temper", "process"):
        assert bad[key][0].partial and bad[key][0].blank, key


def test_answering_a_temper_nobody_wrote_down_is_manual_not_a_conflict():
    """原先「没写」那一条和人答的「不钢化」比成了有冲突：点了「否」反倒更糟。"""
    blank = Evidence("temper", "没写", partial="2 行没写钢不钢", blank=True, scope="6mm白玻", lines=2)
    assert _resolve([blank])["temper"].status == PARTIAL
    got = _resolve([blank], {"temper": {"mode": "fill", "value": "不钢化"}})["temper"]
    assert got.status == MANUAL and got.values == ("不钢化",)


def test_a_manual_detail_is_shown_but_only_the_option_counts():
    got = _resolve([Evidence("temper", "全钢")],
                   {"edge": {"mode": "fill", "value": "其他", "detail": "倒棱"},
                    "mark": {"mode": "fill", "value": "打客户自带标", "detail": "不打国标打企标"}})
    assert got["edge"].status == MANUAL and got["edge"].value == "其他：倒棱" and got["edge"].values == ("其他",)
    # 具体那一句里的「不」不当否定：值照旧是人点的那个选项
    assert got["mark"].values == ("打客户自带标",) and got["mark"].value == "打客户自带标：不打国标打企标"
    assert got["mark_drawing"].status == MISSING                    # 自带标要附图，照问


def _order(tmp_path, requirements="1、彩釉：满版彩釉\n2、信义原片\n3、精磨四边\n4、铁架裸片，客户自提"):
    conn = new_db(tmp_path)
    oid = add_order(conn)
    cf = add_file(conn, oid, "合同.xls", doc_kind="contract")
    add_contract(conn, oid, cf, requirements=requirements)
    conn.execute("UPDATE contracts SET delivery_date = ?, price_rows_json = ? WHERE order_id = ?",
                 ("2026.11.5", json.dumps([{"product_config": "6钢", "size_tier": "", "area_m2": 10,
                                            "unit_price": 100}], ensure_ascii=False), oid))
    conn.commit()
    mf = add_file(conn, oid, "料单.xls", doc_kind="material_list")
    add_material(conn, oid, mf, [("6钢+12A+6钢", 1200, 2400), ("8超白钢+1.52PVB+8超白钢", 900, 1800)])
    return conn, oid


def test_an_order_fills_the_new_items_without_a_model(tmp_path):
    conn, oid = _order(tmp_path)
    res = service.evaluate(conn, oid, plant={})
    assert item(res, "delivery_date").status == RECEIVED and item(res, "delivery_date").value == "2026.11.5"
    price = item(res, "price")
    assert price.status == RECEIVED and price.value == "有"
    assert not any(e.quote for e in price.evidences), "价格只记有没有，原文片段就是那一行单价"
    assert item(res, "frit").status == RECEIVED and item(res, "frit").value == "是"
    assert item(res, "frit_pattern").value == "满版彩釉"
    raw = item(res, "raw_glass")
    assert raw.status == RECEIVED and raw.value == "是：信义原片" and raw.values == ("是",)
    lam = item(res, "laminated")
    assert lam.status == RECEIVED and "是（1 行）" in lam.value and "否（1 行）" in lam.value
    assert item(res, "insulated").status == RECEIVED
    assert item(res, "temper").status == RECEIVED and item(res, "temper").value.startswith("全钢")
    assert item(res, "packaging").value == "铁架裸片" and item(res, "transport").value == "客户自提"
    # 小字的（胶片国产进口没写）照摆、不算缺；大字的都有了，还缺的是联系人电话、形状、钻铣这几样
    assert item(res, "film_type").status == PARTIAL and not item(res, "film_type").counts_as_missing
    missing = {r.spec.key for r in res.items if r.counts_as_missing}
    assert missing == {"contact_phone", "shape", "cnc", "rebate"}, missing


def test_a_price_the_model_read_shows_no_number(tmp_path):
    conn = new_db(tmp_path)
    oid = add_order(conn)
    fid = add_file(conn, oid, "下单资料.pdf", kind="pdf")
    row = conn.execute("SELECT * FROM files WHERE id = ?", (fid,)).fetchone()
    facts = ai_read.FileFacts(items=[{"key": "price", "value": "700元/㎡", "quote": "单价 700元/㎡"},
                                     {"key": "frit", "value": "否", "quote": "不做彩釉"}],
                              ok=True, rev=ai_read.READER_REV)
    assert facts_store.put(conn, ai_read.fact_key(dict(row)), facts.to_dict(), model="test", spec_version=1)
    res = service.evaluate(conn, oid, plant={})
    price = item(res, "price")
    assert price.value == "有" and all(not e.quote and "700" not in e.value for e in price.evidences)
    assert item(res, "frit").value == "否"


# ======================================================================= 升级上来的机器

def test_a_copy_of_the_old_template_does_not_hold_the_new_checklist_back():
    """装机那天抄出去的 2026-10-20 那份模板整份盖上来：清单、同义词、表单键照新的；人改过的照人的。"""
    frozen = yaml.safe_load((ROOT / "tests" / "fixtures" / "inbox_template_20261020.yaml").read_text(encoding="utf-8"))
    eff = inbox_settings(frozen)
    specs = {s.key: s for s in checklist.load_specs(eff)}
    assert specs["temper"].when == {} and specs["temper"].important
    assert specs["film_type"].when == {"laminated": ["是"]} and specs["film_type"].label == "胶片类型"
    assert eff["form_draft_keys"]["spacer"] == "spacer_color"
    assert "弯钢" in eff["synonyms"]["temper"]
    frozen["items"]["gas"]["label"] = "充氩"                      # 人改过这一项
    frozen["form_draft_keys"]["pvb"] = "film_color"               # 人改过这一格
    eff = inbox_settings(frozen)
    assert {s.key: s for s in checklist.load_specs(eff)}["gas"].label == "充氩"
    assert eff["form_draft_keys"]["pvb"] == "film_color"


# ======================================================================= 一次记下几项

def test_fill_many_reads_once_writes_once_and_logs_each(tmp_path):
    conn = new_db(tmp_path)
    oid = add_order(conn)
    answers.fill_many(conn, oid, {"temper": ("全钢", ""), "mark": ("打客户自带标", "企标"), "heat_soak": ("", "")},
                      labels={"temper": "钢化", "mark": "马克"}, actor="t@pc")
    cells = answers.load(conn, oid)
    assert cells["temper"]["value"] == "全钢" and cells["mark"]["detail"] == "企标" and "heat_soak" not in cells
    logs = conn.execute("SELECT field, new_value FROM change_log WHERE action = 'inbox_answer' ORDER BY id").fetchall()
    assert [(r["field"], r["new_value"]) for r in logs] == [("钢化", "全钢"), ("马克", "打客户自带标：企标")]
    assert conn.execute("SELECT COUNT(*) FROM form_drafts WHERE form_key = 'inbox'").fetchone()[0] == 1


def test_a_no_answer_is_not_carried_into_the_notes_but_bare_glass_packaging_is():
    s = _specs()
    no_frit = ItemResult(s["frit"], MANUAL, "否", [Evidence("frit", "否", kind=MANUAL)], values=("否",))
    assert handoff.item_value(no_frit, inbox_settings()) == ""
    bare = ItemResult(s["packaging"], RECEIVED, "铁架裸片",
                      [Evidence("packaging", "铁架裸片", source="合同《x》 · 加工要求", norm="铁架裸片")],
                      values=("铁架裸片",))
    assert handoff.item_value(bare, inbox_settings()) == "铁架裸片"


def test_the_specifics_are_what_goes_into_the_notes():
    """带进整理页临时信息的是具体那一句：「原片要求：信义原片」「磨边：倒棱」，不是「是：…」「其他：…」。"""
    s = _specs()
    raw = ItemResult(s["raw_glass"], RECEIVED, "是：信义原片",
                     [Evidence("raw_glass", "是", source="合同《x》 · 加工要求", norm="是", detail="信义原片")],
                     values=("是",))
    assert handoff.item_value(raw, inbox_settings()) == "信义原片"
    got = _resolve([], {"edge": {"mode": "fill", "value": "其他", "detail": "倒棱"},
                        "packaging": {"mode": "fill", "value": "特殊包装", "detail": "铁箱"},
                        "transport": {"mode": "fill", "value": "我司送货（附位置）", "detail": "工地北门"}})
    assert handoff.item_value(got["edge"], inbox_settings()) == "倒棱"
    assert handoff.item_value(got["packaging"], inbox_settings()) == "铁箱"
    assert handoff.item_value(got["transport"], inbox_settings()) == "我司送货：工地北门"


# ======================================================================= 页签上直接选（2026-10-22 起是下拉）

@pytest.fixture
def shown(tmp_path):
    conn, oid = _order(tmp_path, requirements="1、精磨四边")
    panel = InboxPanel()
    panel.exec_dialogs = False
    panel.show_result(service.evaluate(conn, oid, plant={}))
    got: list = []
    panel.fill_requested.connect(lambda k, v: got.append(("fill", k, v)))
    panel.confirm_requested.connect(lambda k, v: got.append(("confirm", k, v)))
    panel.answers_requested.connect(lambda picks: got.append(("save", picks)))
    yield panel, got
    panel.deleteLater()


def test_missing_choice_rows_get_a_dropdown_and_received_ones_do_not(shown):
    panel, _got = shown
    frit = probe.cell_for(panel, "frit")
    assert frit is not None and probe.option_names(frit) == ["是", "否"]
    assert panel.tree().itemWidget(panel.row_for("frit"), 1) is frit
    assert probe.shown_option(frit) == ""                                # 没收到：下拉上没摆选项
    assert frit.combo.placeholderText() == "未提供"                       # 摆的是灰色的「未提供」
    assert frit.combo.property("unset") is True
    assert panel.row_for("frit").text(1) == "未提供"                      # 原来的字照旧在（复制、读屏）
    assert probe.option_names(probe.cell_for(panel, "transport")) == ["客户自提", "我司送货", "工厂装柜"]
    assert probe.cell_for(panel, "edge") is None                         # 文件里读到了：只摆字
    assert probe.cell_for(panel, "contact_phone") is None                # 填空题：双击补答
    from PySide6.QtWidgets import QPushButton

    assert not panel.findChildren(QPushButton, "inboxChoiceButton"), "改成下拉之后不再摆一颗颗的键"


def test_the_dropdown_lists_every_option_including_the_packing_kinds(shown):
    """「是 / 否」题不再只摆「是」「否」两颗再弹窗挑：包装那几种包法直接列在下拉里。"""
    panel, _got = shown
    cell = probe.cell_for(panel, "packaging")
    spec = item(panel.result(), "packaging").spec
    assert probe.option_names(cell) == [option_name(o) for o in spec.options]
    assert "特殊包装" in probe.option_names(cell)


def test_no_is_recorded_at_once(shown):
    panel, got = shown
    probe.choose(probe.cell_for(panel, "frit"), "否")
    assert got == [("fill", "frit", "否")]


def test_an_option_with_nothing_to_follow_is_recorded_at_once(shown):
    panel, got = shown
    assert panel.choose("rebate", "是（提供价格）") == "fill"
    assert got == [("fill", "rebate", "是（提供价格）")]


def test_yes_opens_the_small_window_with_what_follows(shown):
    panel, got = shown
    seen: list = []

    def hook(dlg: InboxPickDialog):
        seen.append(dlg.field_keys())
        probe.set_field(dlg, "frit_pattern", "满版彩釉")
        probe.click_save(dlg)

    panel.pick_hook = hook
    probe.choose(probe.cell_for(panel, "frit"), "是")
    assert seen == [["frit_pattern", "frit_color"]]
    assert got == [("save", {"frit": ("是", ""), "frit_pattern": ("满版彩釉", "")})]


def test_a_yes_that_wants_the_specifics_cannot_be_saved_empty(shown):
    panel, got = shown
    states: list = []

    def hook(dlg):
        states.append(probe.save_enabled(dlg))
        probe.set_detail(dlg, "信义")
        states.append(probe.save_enabled(dlg))
        probe.click_save(dlg)

    panel.pick_hook = hook
    assert panel.choose("raw_glass", "是") == "save"
    assert states == [False, True]
    assert got == [("save", {"raw_glass": ("是", "信义")})]


def test_picking_the_special_packing_asks_how_it_is_packed(shown):
    panel, got = shown

    def hook(dlg):
        assert not probe.save_enabled(dlg)
        probe.set_detail(dlg, "铁箱")
        probe.click_save(dlg)

    panel.pick_hook = hook
    probe.choose(probe.cell_for(panel, "packaging"), "特殊包装")
    assert got == [("save", {"packaging": ("特殊包装", "铁箱")})]


def test_delivering_asks_for_the_place_in_the_same_window(shown):
    panel, got = shown

    def hook(dlg):
        assert dlg.field_keys() == ["delivery_address"]
        probe.set_field(dlg, "delivery_address", "淄博")
        probe.click_save(dlg)

    panel.pick_hook = hook
    probe.choose(probe.cell_for(panel, "transport"), "我司送货")
    assert got == [("save", {"transport": ("我司送货（附位置）", ""), "delivery_address": ("淄博", "")})]


def test_cancelling_the_window_records_nothing_and_puts_the_dropdown_back(shown):
    panel, got = shown
    panel.pick_hook = lambda dlg: dlg.reject()
    cell = probe.cell_for(panel, "frit")
    probe.choose(cell, "是")
    assert got == []
    assert probe.shown_option(cell) == "", "取消了：下拉不许停在「是」上，像是选上了"
    assert cell.combo.property("unset") is True                         # 又摆回灰色的「未提供」


def test_a_save_that_did_not_land_puts_the_dropdown_back(shown):
    """写库没成（页签没跟着重摆）：下拉放回原来那一个。"""
    panel, got = shown
    cell = probe.cell_for(panel, "frit")
    probe.choose(cell, "否")
    assert got == [("fill", "frit", "否")]
    assert probe.shown_option(cell) == ""


def test_the_inferred_option_is_shown_in_the_dropdown(shown):
    """12A 推出来「不充气」：下拉直接摆着「否」（2026-10-22 用户：核查出来了是选项中的某一项，直接显示此选项）。"""
    panel, _got = shown
    gas = item(panel.result(), "gas")
    assert gas.status == INFERRED and gas.values == ("否",)
    assert probe.shown_option(probe.cell_for(panel, "gas")) == "否"


def test_picking_the_inferred_value_confirms_it(shown):
    """推断的那一个再选一次 = 确认推断，记成已确认，不是人工填写。"""
    panel, got = shown
    gas = item(panel.result(), "gas")
    probe.choose(probe.cell_for(panel, "gas"), "否")
    assert got == [("confirm", "gas", gas.value)]


def test_the_wheel_never_changes_an_answer(shown):
    """滚动这棵树时指针扫过下拉：不换格、不记答案。"""
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent

    panel, got = shown
    cell = probe.cell_for(panel, "frit")
    combo = cell.combo
    combo.setCurrentIndex(0)
    before = combo.currentIndex()
    for delta in (-120, 120, -120):
        ev = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, delta), Qt.MouseButton.NoButton,
                         Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(combo, ev)
    assert combo.currentIndex() == before
    assert got == []


def test_a_manual_answer_is_shown_in_the_dropdown(tmp_path):
    conn, oid = _order(tmp_path, requirements="1、精磨四边")
    answers.fill(conn, oid, "frit", "否", label="彩釉", actor="t@pc")
    panel = InboxPanel()
    panel.show_result(service.evaluate(conn, oid, plant={}))
    cell = probe.cell_for(panel, "frit")
    assert probe.shown_option(cell) == "否"
    assert not cell.combo.property("unset") and cell.combo.placeholderText() == ""
    from PySide6.QtWidgets import QLabel

    assert not cell.findChildren(QLabel, "inboxChoiceValue"), "下拉上摆着的就是那个值，后面不再写一遍"
    panel.deleteLater()


def test_the_specifics_follow_the_option_shown(tmp_path):
    """人选了「其他」又写了「倒棱」：下拉摆「其他」，后面跟着「倒棱」（数据）。"""
    from PySide6.QtWidgets import QLabel

    conn, oid = _order(tmp_path, requirements="1、彩釉：满版彩釉")
    answers.fill(conn, oid, "edge", "其他", label="磨边", actor="t@pc", detail="倒棱")
    panel = InboxPanel()
    panel.show_result(service.evaluate(conn, oid, plant={}))
    cell = probe.cell_for(panel, "edge")
    assert probe.shown_option(cell) == "其他"
    labels = [w.text() for w in cell.findChildren(QLabel, "inboxChoiceValue")]
    assert labels == ["倒棱"]
    panel.deleteLater()


def test_a_conflict_shows_no_option_but_keeps_what_was_written(tmp_path):
    """有冲突的不摆选项（摆一个就像这一单已经定了），几份资料各写的照旧跟在后面。"""
    from PySide6.QtWidgets import QLabel

    conn, oid = _order(tmp_path, requirements="1、精磨四边")
    panel = InboxPanel()
    res = service.evaluate(conn, oid, plant={})
    gas = item(res, "gas")
    gas.status = "conflict"
    gas.values = ("否", "氩气")
    gas.value = "否；氩气"
    panel.show_result(res)
    cell = probe.cell_for(panel, "gas")
    assert probe.shown_option(cell) == ""
    assert [w.text() for w in cell.findChildren(QLabel, "inboxChoiceValue")] == ["否；氩气"]
    panel.deleteLater()


def test_versions_moved():
    assert service.LOGIC_VERSION >= 9 and ai_read.READER_REV >= 4
