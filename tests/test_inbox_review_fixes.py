"""AI 收件箱：2026-09-28 对抗式复核（判定逻辑 / 数据与 AI 闸门两路）确认的问题，逐条锁住。

每条都是复核代理用探针真跑出来的：测试全绿，而真数据上是错的。全部落在临时库、假模型。
"""

from __future__ import annotations

import json

import pytest

from bll.ai import availability, llm_client
from bll.ai.llm_client import ChatResult
from bll.inbox import ai_read, answers, capability, checklist, evidence, facts_store, glass_spec, service
from bll.inbox.checklist import (CONFLICT, INFERRED, MANUAL, MISSING, NOT_NEEDED, PARTIAL, PENDING,
                                 RECEIVED, Evidence)
from bll.inbox.config import inbox_settings, plant_settings
from tests.inbox_builders import add_contract, add_file, add_material, add_order, add_task_sheet, item, new_db


def _order(tmp_path, requirements="", configs=(("6钢+12A+6钢", 1000, 2000),), notes=None):
    conn = new_db(tmp_path)
    oid = add_order(conn)
    cf = add_file(conn, oid, "合同.xls", doc_kind="contract")
    add_contract(conn, oid, cf, requirements=requirements)
    if configs:
        mf = add_file(conn, oid, "料单.xls", doc_kind="material_list")
        add_material(conn, oid, mf, list(configs), notes=notes)
    return conn, oid


def _res(tmp_path, requirements="", **kw):
    conn, oid = _order(tmp_path, requirements, **kw)
    return service.evaluate(conn, oid)


# ---------------------------------------------------------------- 判定逻辑那一路

def test_material_list_notes_stored_per_sheet_are_scanned(tmp_path):
    """notes_json 是 {工作表名: [备注…]}：原先遍历出来的是表名，备注一条都没扫到。"""
    res = _res(tmp_path, notes=["中空：黑色结构胶，胶深12mm", "包装：防雨膜+标准木箱"],
               configs=(("6钢+12Ar+6钢", 1000, 2000),))
    assert item(res, "sealant").value == "黑色结构胶"
    assert item(res, "seal_depth").status == RECEIVED
    assert item(res, "packaging").value == "防雨膜+标准木箱"
    assert "1-玻璃单" not in item(res, "packaging").value


@pytest.mark.parametrize("text, key, expected", [
    ("钢化：不打3C标", "mark", "不打任何钢化标"),
    ("均质：无需均质处理", "heat_soak", "否"),
    ("本单价格不含返利", "rebate", "否"),
    ("返利：无", "rebate", "否"),
    ("玻璃不钻孔", "cnc", "否"),
    ("非异形", "shape", "否"),
])
def test_negated_mentions_become_the_negative_option(tmp_path, text, key, expected):
    got = item(_res(tmp_path, text), key)
    assert got.value == expected and got.status == RECEIVED


def test_not_argon_agrees_with_12a_instead_of_conflicting(tmp_path):
    gas = item(_res(tmp_path, "中空：不充氩气"), "gas")
    assert gas.status != CONFLICT and "否" in gas.value


@pytest.mark.parametrize("text, key", [
    ("1、反弯 R=3000", "temper"),                         # 反弯只说弯的方向，不当钢化说法（2026-10-21）
    ("1、防火玻璃 2、钢化打3C标", "mark"),                   # 防火玻璃不是马克选项
    ("如需代办运输运费另计", "transport"),                  # 条件句是固定话术
])
def test_unmappable_or_conditional_mentions_are_not_received(tmp_path, text, key):
    got = item(_res(tmp_path, text), key)
    assert got.status != CONFLICT
    if key == "transport":
        assert got.status == MISSING


def test_glaze_surface_is_not_a_coating_surface(tmp_path):
    coating = item(_res(tmp_path, "彩釉在室内第2面"), "coating")
    assert not any(e.aspect == "surface" for e in coating.evidences)


def test_a_manual_answer_overrides_a_keyword_hint_and_the_capability_ignores_the_hint(tmp_path):
    conn, oid = _order(tmp_path, "客户提供已切磨打孔好的原片和胶片")
    res = service.evaluate(conn, oid)
    assert item(res, "cnc").status == INFERRED
    answers.fill(conn, oid, "cnc", "否", actor="t@pc")
    res = service.evaluate(conn, oid)
    assert item(res, "cnc").status == MANUAL                      # 不再是冲突
    assert item(res, "cnc_drawing").status == NOT_NEEDED


def test_unmapped_controller_makes_dependents_pending(tmp_path):
    conn, oid = _order(tmp_path, configs=())
    answers.fill(conn, oid, "transport", "水路运输", actor="t@pc")
    res = service.evaluate(conn, oid)
    addr = item(res, "delivery_address")
    assert addr.status == PENDING and "对不上问卷选项" in addr.note


@pytest.mark.parametrize("value, option", [("其他（需提供图片）", "打客户自带标"), ("物流托运", "我司送货（附位置）"),
                                           ("夹胶中空", "夹层中空"), ("夹胶", "夹层")])
def test_new_synonyms(value, option):
    settings = inbox_settings()
    specs = {s.key: s for s in checklist.load_specs(settings)}
    key = {"打客户自带标": "mark", "我司送货（附位置）": "transport", "夹层中空": "process", "夹层": "process"}[option]
    assert checklist.match_option(specs[key], value, settings["synonyms"]) == option


@pytest.mark.parametrize("raw, key, expected", [
    ("不充氩气", "gas", "否"), ("无需均质", "heat_soak", "否"), ("不需要钻孔", "cnc", "否"),
    ("是否均质：是", "heat_soak", "是"),
])
def test_negations_inside_a_value_map_to_the_negative_option(raw, key, expected):
    settings = inbox_settings()
    specs = {s.key: s for s in checklist.load_specs(settings)}
    assert checklist.match_option(specs[key], raw, settings["synonyms"], settings["negations"]) == expected


def test_packaging_longest_word_wins_and_form_wording_is_normalized(tmp_path):
    res = _res(tmp_path, "包装：防雨膜+全封闭木箱")
    assert item(res, "packaging").value == "防雨膜+全封闭木箱"
    conn, oid = _order(tmp_path / "b", configs=())
    add_task_sheet(conn, oid, packaging="铁架裸片")
    from bll.forms import save_draft

    save_draft(conn, "order", {"packaging": "铁架、裸片"}, order_id=oid)
    pack = item(service.evaluate(conn, oid), "packaging")
    assert pack.status == RECEIVED and pack.value == "铁架裸片"


@pytest.mark.parametrize("config, process, tempers", [
    ("8非钢化", "普通单片", ["不钢化"]),
    ("8未钢化+1.52PVB+8非钢化", "夹层", ["不钢化", "不钢化"]),
    ("6钢＋12A＋6钢", "中空", ["全钢", "全钢"]),
    ("6钢+12Ａ+6钢", "中空", ["全钢", "全钢"]),
])
def test_glass_config_negated_temper_and_fullwidth(config, process, tempers):
    spec = glass_spec.read(config)
    assert spec.process == process and [p.temper for p in spec.panes] == tempers


@pytest.mark.parametrize("config", ["6钢+12A充氩气+6钢", "6钢+12A+6钢（充氩）"])
def test_argon_written_elsewhere_in_the_config_counts(tmp_path, config):
    gas = item(_res(tmp_path, configs=((config, 1000, 2000),)), "gas")
    assert gas.value.startswith("氩气") and gas.status == RECEIVED


def test_plain_coating_is_not_inferred_as_single_silver(tmp_path):
    coating = item(_res(tmp_path, configs=(("6热反射镀膜钢+12A+6钢", 1000, 2000),)), "coating")
    assert not any("单银" in str(e.value) for e in coating.evidences)


def test_partially_known_process_keeps_dependents_pending(tmp_path):
    res = _res(tmp_path, configs=(("", 1000, 2000), ("8白玻", 1000, 2000)))
    assert item(res, "process").status == PARTIAL
    # 2026-10-21 起钢化每一种都问：读不出那一行与「8白玻」都没写钢不钢，钢化是没收齐（算缺）；
    # 中空那一项也有一行读不出，铝条跟着待定
    assert item(res, "temper").status == PARTIAL and item(res, "temper").counts_as_missing
    assert item(res, "insulated").status == PARTIAL
    assert item(res, "spacer").status == PENDING and item(res, "mark").status == PENDING


def test_either_machine_unknown_means_unknown_not_outsource():
    plant = plant_settings({"equipment": {"cnc": {"present": True, "params": {"max_long": {"value": 2000}}}}})
    line = capability.judge_line(glass_spec.read("6钢"), 3000, 1000, plant, shape=True)
    assert line.status == capability.UNKNOWN


def test_thicker_than_the_cutter_is_to_confirm():
    line = capability.judge_line(glass_spec.read("25钢"), 1000, 1000, plant_settings())
    assert any("超出一般能切的厚度" in r for r in line.reasons)
    assert line.status != capability.OUTSOURCE


def test_summary_counts_pending_separately(tmp_path):
    res = _res(tmp_path, configs=())
    assert "待定 " in res.summary()


def test_coating_needs_both_series_and_surface(tmp_path):
    coating = item(_res(tmp_path, "膜面在室外看第二面", configs=(("6钢（双银Low-E）+12A+6钢", 1000, 2000),)),
                   "coating")
    assert coating.status == PARTIAL and coating.note == "膜系号没写"
    assert "双银Low-E" in coating.value


def test_order_row_date_does_not_conflict_with_the_contract(tmp_path):
    conn, oid = _order(tmp_path)
    conn.execute("UPDATE orders SET order_date = '2026-09-28' WHERE id = ?", (oid,))
    conn.commit()
    assert item(service.evaluate(conn, oid), "order_date").status == RECEIVED


def test_confirmation_survives_one_more_row_of_the_same_config(tmp_path):
    conn, oid = _order(tmp_path)
    res = service.evaluate(conn, oid)
    answers.confirm(conn, oid, "gas", item(res, "gas").value, actor="t@pc")
    ml = conn.execute("SELECT id FROM material_lists").fetchone()[0]
    conn.execute("INSERT INTO material_lines(material_list_id, product_config, width_mm, height_mm, qty)"
                 " VALUES(?,?,?,?,1)", (ml, "6钢+12A+6钢", 900, 900))
    conn.commit()
    assert item(service.evaluate(conn, oid), "gas").status == checklist.CONFIRMED


# ---------------------------------------------------------------- 数据与 AI 闸门那一路

def _specs():
    return checklist.load_specs(inbox_settings())


def test_gate_ties_text_values_to_the_quote_and_caps_its_length():
    src = "需方：山东冠鲁玻璃有限公司\n业务员：张三\n" + "说明" * 60
    kept, dropped = ai_read.gate([
        {"key": "customer", "value": "青岛编造建材有限公司", "quote": "需方"},
        {"key": "salesman", "value": "王小明", "quote": "："},
        {"key": "salesman", "value": "张三", "quote": "业务员：张三"},
        {"key": "project_name", "value": "说明", "quote": "说明" * 60},
    ], src, _specs())
    assert [k["value"] for k in kept] == ["张三"]
    assert any("值不在" in d for d in dropped) and any("太长" in d for d in dropped)


def test_gate_digit_check_respects_number_boundaries():
    kept, _ = ai_read.gate([{"key": "seal_depth", "value": "16", "quote": "2016年胶深"}],
                           "2016年胶深", _specs())
    assert not kept


def test_own_company_check_looks_at_the_value_not_the_quote():
    own = [ai_read._bare("本厂玻璃有限公司"), ai_read._bare("5380 1201 0000 0694 806")]
    src = "供方：本厂玻璃有限公司　需方：山东冠鲁玻璃有限公司\n账号：5380-1201-0000-0694-806"
    kept, dropped = ai_read.gate([
        {"key": "customer", "value": "山东冠鲁玻璃有限公司",
         "quote": "供方：本厂玻璃有限公司　需方：山东冠鲁玻璃有限公司"},
        {"key": "invoice_info", "value": "5380-1201-0000-0694-806", "quote": "账号：5380-1201-0000-0694-806"},
    ], src, _specs(), own=own)
    assert [k["key"] for k in kept] == ["customer"]
    assert any("本厂自己的" in d for d in dropped)


def test_explicit_no_is_an_answer_not_a_placeholder():
    kept, _ = ai_read.gate([{"key": "rebate", "value": "无", "quote": "返利：无"}], "返利：无", _specs(),
                           negations=inbox_settings()["negations"])
    assert kept == [{"key": "rebate", "value": "否", "quote": "返利：无"}]


class _Fake:
    def __init__(self, items, finish="stop"):
        self.items, self.finish, self.calls = items, finish, 0

    def __call__(self, messages, **kw):
        self.calls += 1
        return ChatResult(content=json.dumps({"items": self.items}, ensure_ascii=False), finish_reason=self.finish)


def _txt_order(tmp_path, text, *, sha=None):
    conn = new_db(tmp_path)
    oid = add_order(conn)
    p = tmp_path / "资料.txt"
    p.write_text(text, encoding="utf-8")
    fid = add_file(conn, oid, "资料.txt", kind="txt")
    conn.execute("UPDATE files SET src_path = ?, sha256 = ? WHERE id = ?", (str(p), sha if sha is not None else "e" * 64, fid))
    conn.commit()
    return conn, oid


def test_empty_sha_rows_are_read_once(tmp_path, monkeypatch):
    fake = _Fake([{"key": "salesman", "value": "张三", "quote": "业务员：张三"}])
    monkeypatch.setattr(llm_client, "chat", fake)
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    conn, oid = _txt_order(tmp_path, "业务员：张三", sha="")
    assert ai_read.read_order(conn, oid).read == 1
    assert ai_read.read_order(conn, oid).read == 0 and fake.calls == 1
    assert item(service.evaluate(conn, oid), "salesman").value == "张三"


def test_truncation_and_failures_are_recorded_and_not_retried_automatically(tmp_path, monkeypatch):
    fake = _Fake([], finish="length")
    monkeypatch.setattr(llm_client, "chat", fake)
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    conn, oid = _txt_order(tmp_path, "业务员：张三")
    ai_read.read_order(conn, oid)
    ai_read.read_order(conn, oid)
    assert fake.calls == 1                                   # 失败记下了，不每轮都重读
    res = service.evaluate(conn, oid)
    # 截断照记进读后记录；「《X》AI 没读成：…」那一句 2026-10-15 起不上页签（界面上不说 AI 怎么干的活）
    assert not any("没读成" in n or "截断" in n for n in res.notes), res.notes
    sha = conn.execute("SELECT sha256 FROM files").fetchone()[0]
    stored = facts_store.get(conn, sha, int(inbox_settings().get("spec_version") or 1))
    assert stored is not None and not stored.get("ok") and "截断" in str(stored.get("note") or "")
    ai_read.read_order(conn, oid, include_old=True)          # 人点「让 AI 读一遍」才重读
    assert fake.calls == 2


def test_long_file_note_is_recorded_not_shown(tmp_path, monkeypatch):
    """「只读了前 N 字」照记进读后记录；2026-10-15 起不上页签（讲 AI 读了多少的，铁律 12 延伸）。"""
    monkeypatch.setattr(llm_client, "chat", _Fake([]))
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    conn, oid = _txt_order(tmp_path, "说明" * 8000)
    ai_read.read_order(conn, oid)
    sha = conn.execute("SELECT sha256 FROM files").fetchone()[0]
    assert "只读了前" in str((facts_store.get(conn, sha, int(inbox_settings().get("spec_version") or 1)) or {}).get("note") or "")
    assert not any("只读了前" in n for n in service.evaluate(conn, oid).notes)


def test_transcribed_items_are_only_inferred(tmp_path):
    conn, oid = _txt_order(tmp_path, "x")
    sha = conn.execute("SELECT sha256 FROM files").fetchone()[0]
    facts_store.put(conn, sha, {"items": [{"key": "salesman", "value": "张三", "quote": "业务员：张三"}],
                                "transcribed": True, "ok": True}, model="m", spec_version=1)
    sm = item(service.evaluate(conn, oid), "salesman")
    # 只算可推断（判据不动）；2026-10-15 起依据格不再写「由模型抄录，需对着原件核对」、出处不挂「（AI 读）」
    assert sm.status == INFERRED and not sm.evidences[0].rule and "AI" not in sm.evidences[0].source


def test_unread_files_are_counted_after_a_restart_but_not_said(tmp_path):
    conn, oid = _txt_order(tmp_path, "业务员：张三")
    todo, _old = ai_read.pending_files(conn, evidence.load(conn, oid), inbox_settings())
    assert len(todo) == 1
    # 「还有 N 份文件没交给 AI 读」2026-10-15 删了（界面上不说 AI 怎么干的活）
    assert not any("没交给 AI 读" in n for n in service.evaluate(conn, oid).notes)


def test_is_drawing_means_a_cad_file_not_the_doc_kind():
    """`is_drawing` = 这份是 CAD 文件（类型或名字 / 网址的后缀）；单据类型标成「图纸」的照片不算（2026-10-11 起它走图片那条路）。
    开关关着时只有这几份不读（`skipped`）。"""
    assert ai_read.is_drawing({"kind": "url", "doc_kind": "", "src_path": "https://x.invalid/a/图.DWG?x=1"})
    assert ai_read.is_drawing({"kind": "dxf", "doc_kind": "", "src_path": ""})
    assert not ai_read.is_drawing({"kind": "url", "doc_kind": "drawing", "src_path": "https://x.invalid/a"})
    assert not ai_read.is_drawing({"kind": "png", "doc_kind": "drawing", "src_path": "C:/现场照片.png"})
    assert not ai_read.is_drawing({"kind": "txt", "doc_kind": "", "src_path": "C:/a.txt"})
    off = {"ai": {"read_drawings": False}}
    assert ai_read.skipped({"kind": "dwg"}, off) and not ai_read.skipped({"kind": "dwg"}, {})
    assert not ai_read.skipped({"kind": "png", "doc_kind": "drawing"}, off)


def test_fingerprint_follows_reparse_and_customer_profile(tmp_path):
    conn, oid = _order(tmp_path, "精磨四边")
    fp1, _ = service.fingerprints(conn, [oid])
    conn.execute("UPDATE contracts SET requirements_text = '粗磨四边'")
    conn.commit()
    fp2, _ = service.fingerprints(conn, [oid])
    conn.execute("INSERT INTO customers(name, phone) VALUES('山东冠鲁玻璃', '0531-1')")
    conn.commit()
    fp3, _ = service.fingerprints(conn, [oid])
    assert len({fp1[oid], fp2[oid], fp3[oid]}) == 3
    assert service.fingerprints(conn, [oid], extra="x")[0][oid] != fp3[oid]


def test_answers_write_refuses_when_the_read_fails(tmp_path, monkeypatch):
    conn, oid = _order(tmp_path)
    answers.fill(conn, oid, "salesman", "张三", actor="t@pc")
    import bll.forms as forms

    def broken(*a, **k):
        raise RuntimeError("database is locked")
    monkeypatch.setattr(forms, "load_draft", broken)
    with pytest.raises(RuntimeError):
        answers.fill(conn, oid, "rebate", "否", actor="t@pc")
    monkeypatch.undo()
    assert set(answers.load(conn, oid)) == {"salesman"}          # 原先那格没被冲掉


def test_chip_cache_tolerates_a_broken_partition():
    from bll.inbox import chip_cache

    path = facts_store.cache_dir() / chip_cache.FILE_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"k": ["bad"]}), encoding="utf-8")
    assert chip_cache.load("k") == {}
