# -*- coding: utf-8 -*-
"""AI 收件箱「工艺审核」（2026-10-19，`bll/inbox/process_review`）：AI 把知识库读成参数表、程序逐片判。

用户：「现在的ai收件箱缺失一个工艺审核的功能，现在公司知识库里面已经有了所有工艺的信息，以及工艺的限制，可以作为参考，
以判断一单中哪些玻璃能做哪些不能做。」

锁的：
- 参数表的格子取自随程序发的骨架；填进来的每一格要在表里、原文逐字在知识库里、值里的数在原文里，否则丢；
- 2026-10-19 第二版：数字由程序按格式读（`plant_parse`），模型只逐组复核两遍——程序读出的格两遍都答「对」才留、
  程序没读到的格两遍都补且值一样才收，有一遍不认的丢掉并记进 disagree；拖进来文件的「要点」页不进参数表那一路；
- 逐片判走原有的确定性判法：超尺寸外协、参数没填判断不了（不当成能做）、配置读不出判断不了；按产品判得更重时每一片跟着；
- 参数表知识库每变一次读一次、公司共享；模型用不上不读；
- evaluate 零模型拿存着的那份判，卡片上「外协 N 片」；页签一片一行。
模型全是假的，库是临时 SQLite，缓存是 conftest 的沙箱。
"""

from __future__ import annotations

import copy
import json
import os
import re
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
            elif key == "confirm_long":
                cell["value"] = 6000           # 不低于最大长边就永远不触发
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

_PATH_RE = re.compile(r"^((?:equipment|raw_glass|interlayer|insulating|coating)\.[\w.]+) \| ", re.M)
_READ_RE = re.compile(r"^((?:equipment|raw_glass|interlayer|insulating|coating)\.[\w.]+) \| .*? \| 出自：", re.M)


class _Fake:
    """按组答（`process_review.verify_group` 一组问几遍）：程序读出来的格一律答「对」，`wrong` 里的答「错」；
    `answer["values"]` 里属于这一组的格补进 values；`flaky` 里的格只在这一组第一遍补（两遍对不上）。"""

    def __init__(self, answer, wrong=(), flaky=()):
        self.answer = answer
        self.wrong = set(wrong)
        self.flaky = set(flaky)
        self.prompts: list = []
        self.seen: dict = {}

    def __call__(self, messages, **kw):
        text = messages[-1]["content"]
        self.prompts.append(text)
        group = frozenset(_PATH_RE.findall(text))
        self.seen[group] = self.seen.get(group, 0) + 1
        checks = [{"path": p, "verdict": "错" if p in self.wrong else "对", "why": "照资料"} for p in _READ_RE.findall(text)]
        vals = [v for v in self.answer.get("values", []) if v["path"] in group
                and (v["path"] not in self.flaky or self.seen[group] == 1)]
        return ChatResult(content=json.dumps({"checks": checks, "values": vals}, ensure_ascii=False), finish_reason="stop")


_ANSWER = {"values": [{"path": "equipment.temper_flat.params.max_long", "value": 3600, "quote": "可加工玻璃最大 3600×2440"},
                      {"path": "equipment.temper_flat.present", "value": "是", "quote": "平钢化炉一台"},
                      {"path": "equipment.waterjet.present", "value": "否", "quote": "厂里没有水刀"}]}

#: 「设备名：正文」写法的一页（程序读得出）；均质炉那一句故意不按格式写（只有模型补得上）
KNOWLEDGE2 = ("设备与加工能力\n尺寸单位毫米；「最小 N」指两条边都不能小于 N。\n"
              "- 切割：版面 6000×3300，玻璃厚度 3～19。\n"
              "- 平钢化炉：长 300～3600，宽不超过 2440。超过 3000 的单子要跟车间确认。\n"
              "- 中空线：400～3500；能充氩气。\n"
              "- 厂里没有：水刀。\n"
              "- 工厂可加工的最大尺寸按钢化炉判。\n"
              "原片常用厚度 5、6、8、10、12。均质炉有一台。\n")


def _settings():
    return inbox_settings()


def test_extract_keeps_program_values_only_when_every_run_confirms(monkeypatch) -> None:
    fake = _Fake({"values": []})
    monkeypatch.setattr(llm_client, "chat", fake)
    got, why, transient = pr.extract(KNOWLEDGE2, _settings())
    assert got and got["ok"] and not why and not transient
    v = got["values"]
    assert v["equipment.cutting.params.max_long"] == 6000 and v["equipment.cutting.params.max_short"] == 3300
    assert v["equipment.cutting.params.thickness_min"] == 3 and v["equipment.cutting.params.thickness_max"] == 19
    assert v["equipment.temper_flat.params.min_long"] == 300 and v["equipment.temper_flat.params.max_long"] == 3600
    assert v["equipment.temper_flat.params.max_short"] == 2440 and v["equipment.temper_flat.params.confirm_long"] == 3000
    assert v["equipment.temper_flat.params.min_short"] == 300, "页上写了「最小 N 指两条边」，只写长 300～3600 时最小短边也是 300"
    assert v["equipment.insulating_line.params.max_long"] == 3500 and v["equipment.insulating_line.params.max_short"] == "不限"
    assert v["equipment.insulating_line.params.argon"] is True and v["equipment.waterjet.present"] is False
    assert v["raw_glass.thicknesses_mm"] == [5, 6, 8, 10, 12]
    assert set(got["verified"]) == set(v) and got["added"] == [] and got["disagree"] == []
    assert got["runs"] == 2 and got["groups_asked"] >= 4
    # 每一组问了两遍、提示词里只有这一组的格与程序读出来的值
    tf = [p for p in fake.prompts if "equipment.temper_flat.params.max_long |" in p]
    assert len(tf) == 2 and "equipment.cutting.params.max_long" not in tf[0] and "出自：" in tf[0] and "【参数表" in tf[0]
    assert "超过 3000 的单子要跟车间确认" in tf[0], "只给这一组有关的那几句"
    # 资料里没提到的组（夹胶线）一遍都不问
    assert not any("equipment.laminating.params.max_long |" in p for p in fake.prompts)


def test_a_run_that_rejects_a_program_value_drops_it(monkeypatch) -> None:
    fake = _Fake({"values": []}, wrong={"equipment.cutting.params.max_long"})
    monkeypatch.setattr(llm_client, "chat", fake)
    got, _why, _t = pr.extract(KNOWLEDGE2, _settings())
    assert "equipment.cutting.params.max_long" not in got["values"] and got["values"]["equipment.cutting.params.max_short"] == 3300
    assert got["parsed"]["equipment.cutting.params.max_long"] == 6000, "程序读出来的照记，只是没采用"
    assert any("自动切割机版面最大长边：程序读出 6000" in d and "没有采用" in d for d in got["disagree"])
    assert got["plant"]["equipment"]["cutting"]["params"]["max_long"]["value"] == "TODO(plant)"


def test_model_additions_need_both_runs_to_agree(monkeypatch) -> None:
    answer = {"values": [{"path": "equipment.heat_soak.present", "value": "是", "quote": "均质炉有一台"},
                         {"path": "equipment.heat_soak.params.max_long", "value": 3500, "quote": "中空线：400～3500"}]}
    fake = _Fake(answer, flaky={"equipment.heat_soak.params.max_long"})
    monkeypatch.setattr(llm_client, "chat", fake)
    got, _why, _t = pr.extract(KNOWLEDGE2, _settings())
    assert got["values"]["equipment.heat_soak.present"] is True and "equipment.heat_soak.present" in got["added"]
    assert "equipment.heat_soak.params.max_long" not in got["values"]
    assert any("热浸炉）最大长边：程序没读到，复核 2 遍给的不一致（3500、没填）" in d for d in got["disagree"])


def test_a_run_without_json_does_not_count_and_the_group_is_asked_again(monkeypatch) -> None:
    calls = {"n": 0}
    good = _Fake({"values": []})

    def flaky(messages, **kw):
        calls["n"] += 1
        if calls["n"] == 1:
            return ChatResult(content="不是 JSON", finish_reason="stop")
        return good(messages, **kw)

    monkeypatch.setattr(llm_client, "chat", flaky)
    got, _why, _t = pr.extract(KNOWLEDGE2, _settings())
    assert got["values"]["raw_glass.thicknesses_mm"] == [5, 6, 8, 10, 12], "第一遍没按格式回答，再问一遍凑够两遍"
    assert any("没按格式回答" in n for n in got["dropped"])


def test_model_failure_leaves_nothing_stored(tmp_path, monkeypatch) -> None:
    from bll.ai.llm_client import LlmError

    def boom(messages, **kw):
        raise LlmError("连不上模型服务")

    monkeypatch.setattr(llm_client, "chat", boom)
    conn = new_db(tmp_path)
    rec, said = pr.ensure(conn, _settings(), [_page(KNOWLEDGE2)], True)
    assert rec is None and said == "连不上模型服务" and pr.stored(conn) is None


def test_parameter_pages_exclude_digests_of_dropped_in_files() -> None:
    digest = Page(slug="report-要点", title="性能参数报告（要点）", body="- 中空结构为 6mm 基片+12A+6C", id="db:9",
                  kind="doc", owner="", status="confirmed", source_ref="拖进来的文件：报告.pdf（内容指纹 abc）", db_id=9)
    by_ref = Page(slug="x", title="别的", body="中空层 12A", id="db:10", kind="doc", owner="", status="confirmed",
                  source_ref="拖进来的文件：x.pdf（内容指纹 def）", db_id=10)
    plant = _page(KNOWLEDGE2)
    kept = pr._for_params([plant, digest, by_ref])             # noqa: SLF001
    assert kept == [plant]
    text, included = pr.knowledge_text(_settings(), pages=[plant, digest, by_ref])
    assert "12A" not in text and included == ["设备与加工能力"]


def test_review_model_defaults_to_the_strong_model(monkeypatch) -> None:
    from bll.ai import router

    seen = {}

    def fake_route(text, **kw):
        seen.update(kw)
        return router.Route("qwen-strong", router.HEAVY, "x")

    monkeypatch.setattr(router, "pick_route", fake_route)
    assert pr.review_model(_settings()) == "qwen-strong" and seen["strong"] == pr.STRONG_WHY
    assert pr.review_model(inbox_settings({"capability": {"review_model": "qwen3.8-max"}})) == "qwen3.8-max"
    assert pr.review_runs(_settings()) == 2 and pr.review_runs(inbox_settings({"capability": {"review_runs": 9}})) == 5
    assert inbox_settings()["capability"]["review_runs"] == pr.DEFAULTS["review_runs"], "模板与代码缺省一致"
    assert inbox_settings()["capability"]["review_model"] == pr.DEFAULTS["review_model"]


def test_ensure_reads_the_table_once_per_knowledge_version(tmp_path, monkeypatch) -> None:
    conn = new_db(tmp_path)
    fake = _Fake(_ANSWER)
    monkeypatch.setattr(llm_client, "chat", fake)
    settings = inbox_settings()
    pages = [_page()]
    rec, said = pr.ensure(conn, settings, pages, True)
    n1 = len(fake.prompts)
    assert not said and rec["ok"] and n1 >= 2
    # 这一页不是「设备名：正文」的写法，程序只读得出原片厚度那一格，其余全靠模型补、两遍一致才收
    assert rec["parsed"] == {"raw_glass.thicknesses_mm": [5, 6, 8, 10, 12]}
    assert set(rec["added"]) | set(rec["verified"]) == set(rec["values"]) and rec["verified"] == ["raw_glass.thicknesses_mm"]
    assert rec["values"]["equipment.temper_flat.params.max_long"] == 3600 and rec["values"]["equipment.waterjet.present"] is False
    assert rec["plant"]["equipment"]["temper_flat"]["params"]["max_long"]["value"] == 3600
    assert all("【参数表" in p for p in fake.prompts) and any("3600×2440" in p for p in fake.prompts)
    assert rec["knowledge"] == service.knowledge_version(pages) and rec["pages"] == ["设备与加工能力"]
    # 存下了：再来一轮不问模型
    again, _ = pr.ensure(conn, settings, pages, True)
    assert again["values"] == rec["values"] and len(fake.prompts) == n1
    assert pr.stored(conn)["ok"]
    # 知识库改了（版本变了）才重读
    changed = [_page(KNOWLEDGE.replace("3600×2440", "4200×2440"), updated="2026-10-20 08:00:00")]
    fake.answer = {"values": [{"path": "equipment.temper_flat.params.max_long", "value": 4200, "quote": "最大 4200×2440"}]}
    rec3, _ = pr.ensure(conn, settings, changed, True)
    n3 = len(fake.prompts)
    assert n3 > n1 and rec3["values"]["equipment.temper_flat.params.max_long"] == 4200
    assert pr.record_tag(rec3) != pr.record_tag(rec) and pr.record_tag(None) == ""
    # 模型用不上：不问，照存着的那份
    newer = [_page(KNOWLEDGE, updated="2026-10-21 08:00:00")]
    rec4, _ = pr.ensure(conn, settings, newer, False)
    assert len(fake.prompts) == n3 and rec4 is not None and rec4["values"] == rec3["values"]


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
    # 2026-10-20 起按结论分组（「外协（1 片）」下面一片一行：编号 / 尺寸 × 数量 + 配置 / 理由）
    rows = {}
    for j in range(groups[name].childCount()):
        sub = groups[name].child(j)
        for k in range(sub.childCount()):
            rows[sub.child(k).text(0)] = (sub.text(0), sub.child(k).text(1))
    assert rows["BL-2"][0] == "外协（1 片）" and rows["BL-2"][1].startswith("5000 × 2000 × 1")
    assert rows["BL-1"][0] == "能做（2 片）" and rows["BL-1"][1].startswith("1200 × 2400 × 1")
    sig_before = panel._shown_sig                          # noqa: SLF001
    pr.store(conn, _record(_filled_plant() | {"equipment": _filled_plant()["equipment"]}), inbox_settings())
    panel.show_result(service.evaluate(conn, oid, model_evidence=[], plant={}))
    assert panel._shown_sig == sig_before, "参数表没变就不重摆"          # noqa: SLF001



def test_template_plant_leaves_the_sample_lists_empty() -> None:
    """随包模板里原片厚度 / PVB / SGP / 中空层那四份清单是样例值：知识库没写就空着，空清单判法里不查
    （原先 24A 会被按样例清单判「不在工艺清单里」）。"""
    from bll.inbox.capability import glass_spec, judge_line

    plant = pr.template_plant()
    assert plant["raw_glass"]["thicknesses_mm"] == [] and plant["interlayer"]["pvb_mm"] == []
    assert plant["interlayer"]["sgp_mm"] == [] and plant["insulating"]["spacer_mm"] == []
    line = judge_line(glass_spec.read("5+24A+6钢化中空"), 1200, 800, plant)
    assert not any("工艺清单" in r or "常用厚度" in r for r in line.reasons)
    assert pr.SPEC_VERSION >= 3, "骨架变了，存着的参数表要重读"



def test_a_bound_is_not_a_list_for_the_verify_gate() -> None:
    """真 qwen3.8-max 两遍都把「PVB 单张厚度不小于 1.52」填成 pvb_mm = [1.52]：界不是清单，不收。"""
    knowledge = "- 夹胶线：PVB 单张厚度不小于 1.52，SGP 单张厚度不小于 1.14；原片常用厚度 5、6、8。"
    slots = pr.catalog()
    values, _quotes, dropped = pr.gate({"values": [
        {"path": "interlayer.pvb_mm", "value": [1.52], "quote": "PVB 单张厚度不小于 1.52"},
        {"path": "interlayer.sgp_mm", "value": [1.14], "quote": "SGP 单张厚度不小于 1.14"},
        {"path": "raw_glass.thicknesses_mm", "value": [5, 6, 8], "quote": "原片常用厚度 5、6、8"},
    ]}, slots, knowledge)
    assert values == {"raw_glass.thicknesses_mm": [5, 6, 8]}
    assert len(dropped) == 2 and all("界不是清单" in d for d in dropped)
