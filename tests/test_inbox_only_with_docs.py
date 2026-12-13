"""只跟着单据问的三项（2026-12-12，`checklist.ItemSpec.only_with_docs` / `merge` / `date`）。

订单包那一笔（GitHub 6a211fae）往随程序发的清单里加了三项（计划到货时间、发运地、玻璃配置在合同范围），每一单都问——
别家厂、别的单子从此在页签上多三行「没收到」。细化之后：
- 文件夹里没有批次采购计划表 / 玻璃提料单的单子，这三项**整个不摆**：结论、数、卡片、那几句话与清单上没有这三项逐字一样；
- 有的单子才问；几张提料单的发运地合起来一条（不算冲突），计划到货时间按日子比。

全部在临时库里造单，零联网。
"""

from __future__ import annotations

import copy
import json
import sys
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.inbox import checklist, service  # noqa: E402
from bll.inbox.checklist import (CONFLICT, MISSING, NOT_NEEDED, RECEIVED, Evidence,  # noqa: E402
                                 asked_for, merge_parts)
from tests.inbox_builders import add_contract, add_file, add_material, add_order, item, new_db  # noqa: E402

THREE = ("plan_arrival_date", "dispatch_site", "config_in_contract")


def _settings(*, without_three: bool = False) -> dict:
    from bll.inbox.config import inbox_settings

    got = copy.deepcopy(inbox_settings(company=False))
    if without_three:
        for key in THREE:
            got["items"].pop(key)
    return got


def _snapshot(conn, fid: int, payload: dict) -> None:
    conn.execute("UPDATE files SET parsed_json = ? WHERE id = ?", (json.dumps(payload, ensure_ascii=False), fid))
    conn.commit()


def _takeoff(conn, oid, name: str, sites) -> int:
    fid = add_file(conn, oid, name, doc_kind="glass_takeoff", kind="glass_takeoff_xls")
    _snapshot(conn, fid, {"kind": "glass_takeoff",
                          "fields": {"takeoff_no": "T-1", "dispatch": list(dict.fromkeys(s for s in sites if s))},
                          "lines": [{"seq": i + 1, "glass_no": f"B{i + 1}", "dispatch": s} for i, s in enumerate(sites)]})
    return fid


def _plan(conn, oid, name: str, arrival: str) -> int:
    fid = add_file(conn, oid, name, doc_kind="procure_plan", kind="procure_plan_xls")
    _snapshot(conn, fid, {"kind": "procure_plan", "fields": {"arrival_date": arrival}})
    return fid


def _signature(res) -> dict:
    """一单结论里看得见的每一样（判定、数、卡片、那几句话、页签上的分组）。"""
    return {
        "items": [(r.spec.key, r.status, r.value, r.note, r.values, r.counts_as_missing, r.effective_required)
                  for r in res.items],
        "tally": asdict(res.tally),
        "chip": res.chip(),
        "summary": res.summary(),
        "headline": res.headline(),
        "followup": res.followup_text(),
        "groups": [(title, [r.spec.key for r in rows]) for title, rows in res.groups()],
    }


def _ordinary_order(conn) -> int:
    oid = add_order(conn)
    fid = add_file(conn, oid, "合同.xls", doc_kind="contract")
    add_contract(conn, oid, fid, requirements="精磨四边，钢化，打3C标")
    mfid = add_file(conn, oid, "料单.xls", doc_kind="material_list")
    add_material(conn, oid, mfid, [("6+12A+6钢化中空", 1200, 1500), ("6+12A+6钢化中空", 900, 1500)])
    return oid


# ---------------------------------------------------------------- 没有这两种单据的单子：逐字不变

def test_an_order_without_these_documents_reads_exactly_as_if_the_items_were_not_there(tmp_path):
    conn = new_db(tmp_path)
    try:
        oid = _ordinary_order(conn)
        full = service.evaluate(conn, oid, settings=_settings())
        bare = service.evaluate(conn, oid, settings=_settings(without_three=True))
        assert _signature(full) == _signature(bare)
        assert not ({r.spec.key for r in full.items} & set(THREE))
    finally:
        conn.close()


def test_an_order_with_no_files_at_all_is_unchanged_too(tmp_path):
    conn = new_db(tmp_path)
    try:
        oid = add_order(conn)
        full = service.evaluate(conn, oid, settings=_settings())
        bare = service.evaluate(conn, oid, settings=_settings(without_three=True))
        assert _signature(full) == _signature(bare)
    finally:
        conn.close()


# ---------------------------------------------------------------- 有这两种单据的单子才问

def test_an_order_with_a_takeoff_is_asked_the_site_and_the_contract_scope(tmp_path):
    conn = new_db(tmp_path)
    try:
        oid = _ordinary_order(conn)
        _takeoff(conn, oid, "提料单A.xls", ["AZ", "AZ", "GC"])
        res = service.evaluate(conn, oid, settings=_settings())
        keys = {r.spec.key for r in res.items}
        assert {"dispatch_site", "config_in_contract"} <= keys
        assert "plan_arrival_date" not in keys          # 没有采购计划表，计划到货时间不问
        site = item(res, "dispatch_site")
        assert site.status == RECEIVED and site.value == "AZ、GC"
        scope = item(res, "config_in_contract")
        assert scope.status == MISSING and not scope.counts_as_missing     # 缺省可不填：摆出来、不算缺
    finally:
        conn.close()


def test_an_order_with_a_procure_plan_is_asked_the_arrival_date_only(tmp_path):
    conn = new_db(tmp_path)
    try:
        oid = _ordinary_order(conn)
        _plan(conn, oid, "表头.xls", "2026-05-15")
        res = service.evaluate(conn, oid, settings=_settings())
        keys = {r.spec.key for r in res.items}
        assert "plan_arrival_date" in keys and not ({"dispatch_site", "config_in_contract"} & keys)
        got = item(res, "plan_arrival_date")
        assert got.status == RECEIVED and got.value == "2026-05-15"
    finally:
        conn.close()


def test_several_takeoffs_join_their_sites_in_first_seen_order_without_a_conflict(tmp_path):
    conn = new_db(tmp_path)
    try:
        oid = add_order(conn)
        _takeoff(conn, oid, "提料单A.xls", ["GC", "AZ", "GC"])
        _takeoff(conn, oid, "提料单B.xls", ["KF", "AZ", ""])
        res = service.evaluate(conn, oid, settings=_settings())
        site = item(res, "dispatch_site")
        assert site.status == RECEIVED, site.note
        assert site.value == "GC、AZ、KF"
        assert len(site.evidences) == 1 and "2 份" in site.evidences[0].source
        assert site.values == ("gc", "az", "kf")
    finally:
        conn.close()


def test_the_model_reading_each_site_separately_is_not_a_conflict(tmp_path):
    """读文件的模型一张一个、一个代号一条地交（「AZ」「GC」），程序那一条是「AZ、GC」——几份资料各写一部分，不是两种说法。"""
    conn = new_db(tmp_path)
    try:
        oid = add_order(conn)
        fid = _takeoff(conn, oid, "提料单A.xls", ["AZ", "GC"])
        model = [Evidence("dispatch_site", "AZ", file_id=fid, by_model=True),
                 Evidence("dispatch_site", "KF", file_id=fid, by_model=True)]
        res = service.evaluate(conn, oid, settings=_settings(), model_evidence=model)
        site = item(res, "dispatch_site")
        assert site.status == RECEIVED and site.status != CONFLICT
        assert site.value == "AZ、GC、KF"
    finally:
        conn.close()


def test_the_arrival_date_is_compared_as_a_day(tmp_path):
    """计划到货时间：程序从快照读的是「2026-05-15」，模型从表格里抄的是「2026/05/15」——同一天，不算冲突。"""
    conn = new_db(tmp_path)
    try:
        oid = add_order(conn)
        fid = _plan(conn, oid, "表头.xls", "2026-05-15")
        model = [Evidence("plan_arrival_date", "2026/05/15", file_id=fid, by_model=True)]
        res = service.evaluate(conn, oid, settings=_settings(), model_evidence=model)
        got = item(res, "plan_arrival_date")
        assert got.status == RECEIVED, got.note
        other = [Evidence("plan_arrival_date", "2026年5月20日", file_id=fid, by_model=True)]
        res = service.evaluate(conn, oid, settings=_settings(), model_evidence=other)
        assert item(res, "plan_arrival_date").status == CONFLICT        # 真不一样的日子照旧是冲突
    finally:
        conn.close()


# ---------------------------------------------------------------- 判据本身

def test_asked_for_and_the_template():
    specs = {s.key: s for s in checklist.load_specs(_settings())}
    assert specs["plan_arrival_date"].only_with_docs == ("procure_plan",) and specs["plan_arrival_date"].date
    assert specs["dispatch_site"].only_with_docs == ("glass_takeoff",) and specs["dispatch_site"].merge
    assert specs["config_in_contract"].only_with_docs == ("glass_takeoff",)
    assert specs["dispatch_site"].kind == "text" and not specs["dispatch_site"].options
    assert not asked_for(specs["dispatch_site"], ["contract", "material_list"])
    assert asked_for(specs["dispatch_site"], ["glass_takeoff"])
    others = [s for s in specs.values() if s.key not in THREE]
    assert all(not s.only_with_docs and not s.merge and not s.date for s in others), "别的项一项都不许带这三格"
    assert all(asked_for(s, []) for s in others)


def test_a_dependent_of_an_unasked_item_is_not_needed():
    """依赖一项「只跟着单据问」的项：那一项这一单不问，依赖它的跟着「不用问」（同 `when` 的老口径）。"""
    specs = checklist.load_specs({"items": {
        "a": {"qno": 1, "label": "甲", "kind": "choice", "options": ["是", "否"], "only_with_docs": ["glass_takeoff"]},
        "b": {"qno": 2, "label": "乙", "kind": "text", "when": {"a": ["是"]}},
    }})
    got = {r.spec.key: r for r in checklist.resolve(specs, [], {})}
    assert "a" not in got
    assert got["b"].status == NOT_NEEDED


def test_merge_parts_dedupes_and_keeps_order():
    assert merge_parts(["AZ、GC", "gc", "KF / AZ", "", None]) == ["AZ", "GC", "KF"]
    assert merge_parts(["现场 库房", "安装队\n加工厂"]) == ["现场 库房", "安装队", "加工厂"]   # 空格不当分隔
