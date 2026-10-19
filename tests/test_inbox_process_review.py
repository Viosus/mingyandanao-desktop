# -*- coding: utf-8 -*-
"""AI 收件箱「工艺审核」（2026-10-19，`bll/inbox/process_review`）：AI 把知识库读成参数表、程序逐片判。

用户：「现在的ai收件箱缺失一个工艺审核的功能，现在公司知识库里面已经有了所有工艺的信息，以及工艺的限制，可以作为参考，
以判断一单中哪些玻璃能做哪些不能做。」

锁的：
- 参数表的格子取自随程序发的骨架；模型填的每一格要在表里、原文逐字在知识库里、值里的数在原文里，否则丢；
- 逐片判走原有的确定性判法：超尺寸外协、参数没填判断不了（不当成能做）、配置读不出判断不了；按产品判得更重时每一片跟着；
- 参数表知识库每变一次读一次、公司共享；模型用不上不读；
- evaluate 零模型拿存着的那份判，卡片上「外协 N 片」；页签一片一行。
模型全是假的，库是临时 SQLite，缓存是 conftest 的沙箱。
"""

from __future__ import annotations

import copy
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bll.ai import llm_client  # noqa: E402
from bll.ai.llm_client import ChatResult  # noqa: E402
from bll.inbox import process_review as pr  # noqa: E402
from bll.inbox import products as pm  # noqa: E402
from bll.inbox import service  # noqa: E402
from bll.inbox.capability import CONFIRM, OK, OUTSOURCE, UNKNOWN, GroupVerdict, Verdict  # noqa: E402
from bll.inbox.config import inbox_settings  # noqa: E402
from bll.knowledge.model import Page  # noqa: E402
from tests.inbox_builders import add_contract, add_file, add_material, add_order, new_db  # noqa: E402

KNOWLEDGE = ("设备与加工能力\n平钢化炉一台，可加工玻璃最大 3600×2440，最小 300×300。\n"
             "自动切割机版面 6000×3300，切 3-19mm。双边磨连线最大 3600×2600。\n"
             "中空线最大 3500×2500，可充氩气。厂里没有水刀。原片常用厚度 5、6、8、10、12mm。")


def _page(body: str = KNOWLEDGE, pid: str = "db:1", updated: str = "2026-10-19 10:00:00") -> Page:
    return Page(slug="plant-能力", title="设备与加工能力", body=body, id=pid, feature="any", layout="any",
                stage="global", kind="doc", priority=3, owner="", status="confirmed", updated_at=updated, db_id=1)


def _filled_plant() -> dict:
    """骨架每一格都填上（同 `test_inbox_capability._plant`）：钢化炉 3600 × 2440。"""
    plant = copy.deepcopy(pr.template_plant())
    plant["raw_glass"]["brands"] = ["某品牌"]
    for eq in plant["equipment"].values():
        eq["present"] = True
        for key, cell in (eq.get("params") or {}).items():
            if not isinstance(cell, dict):
                continue
            unit = str(cell.get("unit") or "")
            if key.startswith("max_"):
                cell["value"] = 6000
            elif key.startswith("min_") or key == "radius_min":
                cell["value"] = 200
            elif key == "thickness_min":
                cell["value"] = 3
            elif key == "thickness_max":
                cell["value"] = 25
            elif unit:
                cell["value"] = 10
            else:
                cell["value"] = True
    plant["equipment"]["temper_flat"]["params"]["max_long"]["value"] = 3600
    plant["equipment"]["temper_flat"]["params"]["max_short"]["value"] = 2440
    return plant


def _record(plant=None) -> dict:
    return {"ok": True, "plant": plant or _filled_plant(), "values": {"x": 1}, "quotes": {}, "knowledge": "k1"}


def _piece(no, w, h, name, qty="1") -> pm.Piece:
    return pm.Piece(name=name, no=no, width=str(w), height=str(h), qty=qty, source="料单《x》", row=True)


# ---------------------------------------------------------------- 参数表

def test_catalog_lists_equipment_and_fixed_slots() -> None:
    slots = {s.path: s for s in pr.catalog()}
    assert slots["equipment.temper_flat.params.max_long"].title == "平钢化炉最大长边"
    assert slots["equipment.temper_flat.params.max_long"].kind == "number"
    assert slots["equipment.waterjet.present"].kind == "flag"
    assert slots["raw_glass.thicknesses_mm"].kind == "list"
    text = pr.catalog_text(pr.catalog())
    assert "equipment.temper_flat.params.max_long | 平钢化炉最大长边 | 数字，单位 mm" in text


def test_gate_keeps_only_slots_in_the_table_with_verbatim_quotes_and_numbers() -> None:
    slots = pr.catalog()
    raw = {"values": [
        {"path": "equipment.temper_flat.params.max_long", "value": 3600, "quote": "可加工玻璃最大 3600×2440"},
        {"path": "equipment.temper_flat.params.max_short", "value": 2500, "quote": "可加工玻璃最大 3600×2440"},  # 数不在原文
        {"path": "equipment.cutting.params.max_long", "value": 6000, "quote": "版面 6000×3300（我编的）"},     # 原文核不上
        {"path": "equipment.laser.params.max_long", "value": 1, "quote": "设备与加工能力"},                  # 不在表里
        {"path": "equipment.waterjet.present", "value": "没有", "quote": "厂里没有水刀"},
        {"path": "equipment.insulating_line.params.argon", "value": "能", "quote": "可充氩气"},
        {"path": "raw_glass.thicknesses_mm", "value": [5, 6, 8, 10, 12], "quote": "原片常用厚度 5、6、8、10、12mm"},
        {"path": "equipment.edging.params.max_short", "value": "不限", "quote": "双边磨连线最大 3600×2600"},
        {"path": "equipment.cutting.params.thickness_min", "value": "三", "quote": "切 3-19mm"},
    ]}
    values, quotes, dropped = pr.gate(raw, slots, KNOWLEDGE)
    assert values["equipment.temper_flat.params.max_long"] == 3600
    assert values["equipment.waterjet.present"] is False
    assert values["equipment.insulating_line.params.argon"] is True
    assert values["raw_glass.thicknesses_mm"] == [5, 6, 8, 10, 12]
    assert values["equipment.edging.params.max_short"] == "不限"
    assert "equipment.temper_flat.params.max_short" not in values
    assert "equipment.cutting.params.max_long" not in values
    assert "equipment.laser.params.max_long" not in values
    assert "equipment.cutting.params.thickness_min" not in values
    assert len(dropped) == 4 and any("不在参数表里" in d for d in dropped) and any("核不上" in d for d in dropped)
    assert quotes["equipment.temper_flat.params.max_long"] == "可加工玻璃最大 3600×2440"
    assert pr.gate({"nothing": 1}, slots, KNOWLEDGE)[2] == ["模型没交出 values 这一格"]


def test_fill_writes_param_cells_and_plain_paths() -> None:
    plant = pr.fill(pr.template_plant(), {"equipment.temper_flat.params.max_long": 3600,
                                         "equipment.waterjet.present": False,
                                         "raw_glass.thicknesses_mm": [6, 8]})
    assert plant["equipment"]["temper_flat"]["params"]["max_long"]["value"] == 3600
    assert plant["equipment"]["temper_flat"]["params"]["max_long"]["label"] == "最大长边", "骨架那一格的名字留着"
    assert plant["equipment"]["waterjet"]["present"] is False
    assert plant["raw_glass"]["thicknesses_mm"] == [6, 8]
    assert pr.template_plant()["equipment"]["temper_flat"]["params"]["max_long"]["value"] == "TODO(plant)", "骨架没被改"


# ---------------------------------------------------------------- 逐片判

def test_each_piece_is_judged_against_the_table() -> None:
    pieces = [_piece("A-1", 1200, 2400, "6钢+12A+6钢", "2"), _piece("A-2", 5000, 2000, "6钢+12A+6钢"),
              _piece("A-3", 1000, 1000, "看不懂的配置")]
    rv = pr.review(_data(), [], pieces, _record(), None)
    assert rv is not None and rv.total == 3
    by = {r.no: r for r in rv.rows}
    assert by["A-1"].status == OK and by["A-1"].size == "1200 × 2400" and by["A-1"].qty == "2"
    assert by["A-2"].status == OUTSOURCE and any("长边 5000 超过最大 3600" in x for x in by["A-2"].reasons)
    assert by["A-3"].status == UNKNOWN and any("读不出" in x for x in by["A-3"].reasons)
    assert rv.counts == {OK: 1, OUTSOURCE: 1, UNKNOWN: 1, CONFIRM: 0}
    assert rv.summary == "1 片能做、1 片外协、1 片判断不了" and rv.chip == "外协 1 片" and rv.status == "partial"
    assert rv.missing == [] and rv.note == ""


def test_without_a_table_every_piece_is_unknown_and_the_table_is_said_to_be_missing() -> None:
    rv = pr.review(_data(), [], [_piece("A-1", 1200, 2400, "6钢+12A+6钢")], None, None)
    assert rv.rows[0].status == UNKNOWN and rv.note == "参数表还没从知识库里读出来" and rv.chip == ""
    assert "平钢化炉最大长边" in rv.missing or "自动切割机版面最大长边" in rv.missing
    rv2 = pr.review(_data(), [], [_piece("A-1", 1200, 2400, "6钢+12A+6钢")], {"no_knowledge": True}, None)
    assert rv2.note == "知识库里没有挑得出的工艺资料"
    assert pr.review(_data(), [], [], _record(), None) is None, "没有逐片尺寸没得判"


def test_a_heavier_product_level_verdict_lifts_every_piece_of_that_product() -> None:
    cap = Verdict(groups=[GroupVerdict("6钢+12A+6钢", OUTSOURCE, 2, ["先钢化后镀膜要外协（依据：没有自有镀膜线）"])])
    rv = pr.review(_data(), [], [_piece("A-1", 1200, 2400, "6钢+12A+6钢"), _piece("B-1", 1200, 2400, "8钢")],
                   _record(), cap)
    by = {r.no: r for r in rv.rows}
    assert by["A-1"].status == OUTSOURCE and by["A-1"].reasons == ["按产品判：先钢化后镀膜要外协（依据：没有自有镀膜线）"]
    assert by["B-1"].status == OK
    # 按产品判得更轻时不往轻的那边拉
    cap2 = Verdict(groups=[GroupVerdict("6钢+12A+6钢", OK, 1, ["能做"])])
    rv2 = pr.review(_data(), [], [_piece("A-2", 5000, 2000, "6钢+12A+6钢")], _record(), cap2)
    assert rv2.rows[0].status == OUTSOURCE


def test_shape_and_drill_come_from_the_items() -> None:
    from types import SimpleNamespace

    plant = _filled_plant()
    plant["equipment"]["waterjet"]["present"] = False
    plant["equipment"]["cnc"]["present"] = False
    items = [SimpleNamespace(spec=SimpleNamespace(key="shape"), value="是（附图纸）")]
    rv = pr.review(_data(), items, [_piece("A-1", 1200, 2400, "6钢")], _record(plant), None)
    assert rv.rows[0].status == OUTSOURCE and any("异形" in x for x in rv.rows[0].reasons)
    rv2 = pr.review(_data(), [], [_piece("A-1", 1200, 2400, "6钢")], _record(plant), None)
    assert rv2.rows[0].status == OK, "没说异形就不查异形那两台"


def _data():
    from types import SimpleNamespace

    return SimpleNamespace(contracts=[], sheets=[], lists=[])


# ---------------------------------------------------------------- 知识库每变一次读一次

class _Fake:
    def __init__(self, answer):
        self.answer = answer
        self.prompts: list = []

    def __call__(self, messages, **kw):
        self.prompts.append(messages[-1]["content"])
        return ChatResult(content=json.dumps(self.answer, ensure_ascii=False), finish_reason="stop")


_ANSWER = {"values": [{"path": "equipment.temper_flat.params.max_long", "value": 3600, "quote": "可加工玻璃最大 3600×2440"},
                      {"path": "equipment.temper_flat.present", "value": "是", "quote": "平钢化炉一台"},
                      {"path": "equipment.waterjet.present", "value": "否", "quote": "厂里没有水刀"}]}


def test_ensure_reads_the_table_once_per_knowledge_version(tmp_path, monkeypatch) -> None:
    conn = new_db(tmp_path)
    fake = _Fake(_ANSWER)
    monkeypatch.setattr(llm_client, "chat", fake)
    settings = inbox_settings()
    pages = [_page()]
    rec, said = pr.ensure(conn, settings, pages, True)
    assert not said and rec["ok"] and len(fake.prompts) == 1
    assert rec["values"]["equipment.temper_flat.params.max_long"] == 3600 and rec["values"]["equipment.waterjet.present"] is False
    assert rec["plant"]["equipment"]["temper_flat"]["params"]["max_long"]["value"] == 3600
    assert "【参数表" in fake.prompts[0] and "3600×2440" in fake.prompts[0]
    assert rec["knowledge"] == service.knowledge_version(pages) and rec["pages"] == ["设备与加工能力"]
    # 存下了：再来一轮不问模型
    again, _ = pr.ensure(conn, settings, pages, True)
    assert again["values"] == rec["values"] and len(fake.prompts) == 1
    assert pr.stored(conn)["ok"]
    # 知识库改了（版本变了）才重读
    changed = [_page(KNOWLEDGE.replace("3600×2440", "4200×2440"), updated="2026-10-20 08:00:00")]
    fake.answer = {"values": [{"path": "equipment.temper_flat.params.max_long", "value": 4200, "quote": "最大 4200×2440"}]}
    rec3, _ = pr.ensure(conn, settings, changed, True)
    assert len(fake.prompts) == 2 and rec3["values"]["equipment.temper_flat.params.max_long"] == 4200
    assert pr.record_tag(rec3) != pr.record_tag(rec) and pr.record_tag(None) == ""
    # 模型用不上：不问，照存着的那份
    newer = [_page(KNOWLEDGE, updated="2026-10-21 08:00:00")]
    rec4, _ = pr.ensure(conn, settings, newer, False)
    assert len(fake.prompts) == 2 and rec4 is not None and rec4["values"] == rec3["values"]


def test_no_knowledge_page_stores_an_empty_table_without_asking(tmp_path, monkeypatch) -> None:
    conn = new_db(tmp_path)
    fake = _Fake(_ANSWER)
    monkeypatch.setattr(llm_client, "chat", fake)
    rec, said = pr.ensure(conn, inbox_settings(), [], True)
    assert rec["no_knowledge"] and not fake.prompts and not said
    assert pr.review(_data(), [], [_piece("A", 100, 100, "6钢")], rec, None).note == "知识库里没有挑得出的工艺资料"


def test_disabled_review_judges_nothing(tmp_path, monkeypatch) -> None:
    conn = new_db(tmp_path)
    fake = _Fake(_ANSWER)
    monkeypatch.setattr(llm_client, "chat", fake)
    off = inbox_settings({"capability": {"review_rows": False}})
    assert not pr.enabled(off) and pr.ensure(conn, off, [_page()], True) == (None, "")
    assert not fake.prompts
    assert pr.enabled(inbox_settings()) and pr.DEFAULTS["review_rows"] is True
    assert inbox_settings()["capability"]["review_rows"] is True, "模板与代码缺省一致"


# ---------------------------------------------------------------- 接进收件箱

def _order(tmp_path):
    conn = new_db(tmp_path)
    oid = add_order(conn)
    cf = add_file(conn, oid, "合同.xls", doc_kind="contract")
    add_contract(conn, oid, cf, requirements="1、精磨四边\n2、钢化打3C标+代码")
    mf = add_file(conn, oid, "料单.xls", doc_kind="material_list")
    add_material(conn, oid, mf, [("6钢+12A+6钢", 1200, 2400), ("6钢+12A+6钢", 5000, 2000), ("8钢", 900, 1800)])
    return conn, oid


def test_evaluate_reviews_every_piece_from_the_stored_table_without_a_model(tmp_path, monkeypatch) -> None:
    conn, oid = _order(tmp_path)
    monkeypatch.setattr(llm_client, "chat", lambda *a, **k: pytest.fail("evaluate 不该叫模型"))
    before = service.evaluate(conn, oid, model_evidence=[], plant={})
    assert before.review is not None and before.review.note == "参数表还没从知识库里读出来"
    assert all(r.status == UNKNOWN for r in before.review.rows) and before.review.chip == ""
    assert pr.store(conn, _record(), inbox_settings()) in ("公司库", "本机")
    res = service.evaluate(conn, oid, model_evidence=[], plant={})
    rv = res.review
    assert rv is not None and rv.total == 3 and rv.counts[OUTSOURCE] == 1 and rv.counts[OK] == 2
    assert [r.no for r in rv.rows] == ["BL-1", "BL-2", "BL-3"]
    assert rv.chip == "外协 1 片"
    # 卡片：缺东西、有冲突照旧排在前面；都齐了才轮到外协，这时按片说（没有逐片结论的照旧按产品说「外协 N 种」）
    res.tally.missing = res.tally.conflict = 0
    assert res.chip() == ("外协 1 片", service.LEVEL_OUTSOURCE), "卡片按片说"
    # 关掉就没有这一组、卡片照按产品判的那一段说
    off = inbox_settings({"capability": {"review_rows": False}})
    assert service.evaluate(conn, oid, model_evidence=[], plant={}, settings=off).review is None


def test_the_tool_and_the_panel_show_each_piece(tmp_path) -> None:
    from PySide6.QtWidgets import QApplication

    from ui.widgets.inbox_panel import InboxPanel

    _app = QApplication.instance() or QApplication([])
    conn, oid = _order(tmp_path)
    pr.store(conn, _record(), inbox_settings())
    res = service.evaluate(conn, oid, model_evidence=[], plant={})
    said = pr.review_said(res.review)
    assert said["结论"] == "2 片能做、1 片外协" and said["逐片"][1]["结论"] == "外协" and "5000" in said["逐片"][1]["尺寸"]
    panel = InboxPanel()
    panel.show_result(res)
    tree = panel.tree()
    groups = {tree.topLevelItem(i).text(0): tree.topLevelItem(i) for i in range(tree.topLevelItemCount())}
    name = next(k for k in groups if k.startswith("工艺审核："))
    assert name == "工艺审核：2 片能做、1 片外协"
    rows = [(groups[name].child(j).text(0), groups[name].child(j).text(1)) for j in range(groups[name].childCount())]
    assert ("BL-2 · 5000 × 2000 × 1", "外协") in rows and ("BL-1 · 1200 × 2400 × 1", "能做") in rows
    sig_before = panel._shown_sig                          # noqa: SLF001
    pr.store(conn, _record(_filled_plant() | {"equipment": _filled_plant()["equipment"]}), inbox_settings())
    panel.show_result(service.evaluate(conn, oid, model_evidence=[], plant={}))
    assert panel._shown_sig == sig_before, "参数表没变就不重摆"          # noqa: SLF001
