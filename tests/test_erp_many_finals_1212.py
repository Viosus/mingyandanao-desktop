"""一个文件夹几份已制合同各录一次 ERP（2026-12-12 用户：「一个订单文件夹可以对应几个 ERP 的订单号，文件夹里几份已制合同各录一次 ERP，
录出来的号都记在这个文件夹上」）。bll 那一半：`erp_entry` 一份已制合同一行（老那一行照旧是老版本唯一认的那一行）、按份不再录、
认不出是哪一份录出来的号要人点头、写回另记在这个文件夹上、审核与返利按份记。假 ERP（`tests/erp_fake.py`）、临时 SQLite，零联网。"""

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

import pytest  # noqa: E402

from bll import erp_entry  # noqa: E402
from bll.erp_api import order_push  # noqa: E402
from bll.erp_api.session import ErpSession  # noqa: E402
from bll.order_assist import stage as st  # noqa: E402
from bll.store import db, order_ops  # noqa: E402
from bll.store.customer_overview import final_contract_rows  # noqa: E402
from bll.widgets import erp_text  # noqa: E402
from tests.erp_fake import FakeErp, URL  # noqa: E402
from tests.inbox_builders import add_file  # noqa: E402

PROF = {"erp": {"url": URL, "order_prefix": "JX", "requirements_join": "&",
                "order_defaults": {"SoType": "001", "SoTypeName": "普通订单", "SoType2": "内销", "OursNo": "01",
                                   "PackType": "不需包装", "MinMJ": 0.5},
                "delivery_fh": {"乙方送货": "送货", "甲方自提": "自提"}}}

ITEMS = [
    {"glass_no": "南主-7", "product_config": "12mm超白双银LOW-E钢化+12Ar(结)+12mm超白钢化",
     "width_mm": "2120", "height_mm": "2570", "qty": "1", "unit_price": "470", "sheet": "皇派"},
    {"glass_no": "南主-8", "product_config": "６ｍｍ白玻", "width_mm": "300", "height_mm": "400", "qty": 2,
     "unit_price": "15", "sheet": "派雅"},
    {"glass_no": "南主-9", "product_config": "６ｍｍ白玻", "width_mm": "500", "height_mm": "600", "qty": 1,
     "unit_price": "15", "sheet": "派雅"},
]
DRAFT = {
    "status": "pending", "layout": "contract", "customer": "嘉林建设集团有限公司", "customer_no": "",
    "project_name": "尊御府", "salesman": "翟某", "order_date": "2026-11-18", "delivery_date": "2026-11-25",
    "delivery_mode": "乙方送货", "requirements": ["磨边：精磨四边；"], "items": ITEMS,
}
NAME_A, NAME_B = "皇派合同.xlsx", "派雅合同.xlsx"


def _draft(source_file: str, **more) -> dict:
    return copy.deepcopy(dict(DRAFT, source_file=source_file, **more))


def _folder():
    """一单、两份已制合同（A 皇派、B 派雅）。"""
    conn = db.connect(":memory:")
    oid, _ = order_ops.create_order(conn, customer="嘉林建设集团有限公司", project_name="尊御府")
    a = add_file(conn, oid, NAME_A, doc_kind="contract_final")
    b = add_file(conn, oid, NAME_B, doc_kind="contract_final")
    return conn, oid, a, b


def _keys(conn, oid) -> dict:
    return {r["form_key"]: r for r in conn.execute(
        "SELECT form_key, values_json FROM form_drafts WHERE order_id = ? AND SUBSTR(form_key, 1, 9) = 'erp-entry'",
        (oid,))}


def _push(conn, oid, fid, fake: FakeErp, *, parts=None, numbered_ok=False):
    name = NAME_A if fid == min(erp_entry._final_names(conn, oid)) else NAME_B  # noqa: SLF001
    erp_entry.save(conn, oid, _draft(name), file_id=fid, numbered_ok=numbered_ok)
    with ErpSession(URL, "2026017", "pw", transport=fake.transport()) as s:
        plan = order_push.make_plan(s, erp_entry.load(conn, oid, file_id=fid), prof=PROF)
        for i, p in enumerate(parts or ()):
            order_push.set_part(plan, i, str(p))
        if parts:
            erp_entry.save(conn, oid, plan.draft, file_id=fid, numbered_ok=numbered_ok)
        return order_push.push_for_order(conn, oid, s, plan, file_id=fid)


def test_two_final_contracts_each_go_into_erp_once_and_both_numbers_land_on_the_folder():
    conn, oid, a, b = _folder()
    fake = FakeErp()
    first, said = _push(conn, oid, a, fake)
    assert "已写回这一单" in said and order_ops.order_numbers(conn, oid) == [first["djno"]]
    legacy = erp_entry.load(conn, oid)                                       # 老版本看的那一行：A 的、录完了
    assert legacy["status"] == "done" and legacy["final_id"] == a
    # A 录过了：再录 A 不存；B 照录（不问、不要人点头：文件夹上的号认得出是 A 录出来的）
    with pytest.raises(ValueError, match=f"「{NAME_A}」已经录进 ERP 了（{first['djno']}），没有再录。"):
        erp_entry.save(conn, oid, _draft(NAME_A), file_id=a)
    assert erp_entry.unaccounted_numbers(conn, oid) == []
    second, said = _push(conn, oid, b, fake)
    assert second["djno"] != first["djno"] and len(fake.headers_posted) == 2
    assert f"订单号 {second['djno']} 也记在这一单上。" in said
    assert order_ops.order_numbers(conn, oid) == [first["djno"], second["djno"]]
    assert int(order_ops.find_order(conn, second["djno"])["id"]) == oid
    keys = _keys(conn, oid)
    assert set(keys) == {"erp-entry", erp_entry.file_key(b)}               # B 的在它自己那一行，老那一行还是 A 的
    assert erp_entry.load(conn, oid, file_id=b)["status"] == "done"
    states = erp_entry.file_states(conn, oid)
    assert states[a]["numbers"] == [first["djno"]] and states[b]["numbers"] == [second["djno"]]
    rows = final_contract_rows(conn, oid)
    assert {r["id"]: (r["erp_status"], r["erp_nos"]) for r in rows} == {
        a: ("done", [first["djno"]]), b: ("done", [second["djno"]])}
    assert erp_entry.finals_left(rows, order_ops.order_numbers(conn, oid)) == 0
    listed = erp_entry.list_entries(conn, statuses=("done",))
    assert sorted(e["file_id"] for e in listed) == sorted([a, b])


def test_a_split_second_contract_puts_both_of_its_numbers_on_the_folder():
    conn, oid, a, b = _folder()
    fake = FakeErp()
    first, _said = _push(conn, oid, a, fake)
    second, said = _push(conn, oid, b, fake, parts=(1, 2, 2))
    nos = [p["djno"] for p in second["parts"]]
    assert len(nos) == 2
    assert order_ops.order_numbers(conn, oid) == [first["djno"], *nos]
    assert all(f"{n} 也记在这一单上" in said for n in nos)
    assert erp_entry.file_states(conn, oid)[b]["numbers"] == nos


def test_a_number_typed_by_hand_needs_a_yes_before_another_order_is_made():
    conn, oid, a, _b = _folder()
    order_ops.set_order_no(conn, oid, "JX261201009")
    assert erp_entry.unaccounted_numbers(conn, oid) == ["JX261201009"]
    with pytest.raises(ValueError, match="这一单已经有订单号 JX261201009，没有录进 ERP。"):
        erp_entry.save(conn, oid, _draft(NAME_A), file_id=a)
    assert _keys(conn, oid) == {}
    # 人点了「录成新单」：照存、照录，录出来的号另记在这个文件夹上
    first, said = _push(conn, oid, a, FakeErp(), numbered_ok=True)
    assert f"订单号 {first['djno']} 也记在这一单上。" in said
    assert order_ops.order_numbers(conn, oid) == ["JX261201009", first["djno"]]
    rows = final_contract_rows(conn, oid)
    assert erp_entry.finals_left(rows, order_ops.order_numbers(conn, oid)) == 0     # 认不出的号在：不替人催


def test_an_empty_old_row_is_taken_by_whoever_saves_next_and_the_holder_moves_out():
    conn, oid, a, b = _folder()
    erp_entry.save(conn, oid, _draft(NAME_A), file_id=a)
    assert set(_keys(conn, oid)) == {"erp-entry"} and erp_entry.load(conn, oid)["final_id"] == a
    erp_entry.save(conn, oid, _draft(NAME_B), file_id=b)
    assert set(_keys(conn, oid)) == {"erp-entry", erp_entry.file_key(a)}
    assert erp_entry.load(conn, oid)["final_id"] == b
    assert erp_entry.load(conn, oid, file_id=a)["source_file"] == NAME_A
    # B 拿到了号（老那一行写着号）：A 再存只存它自己那一行，老那一行不动
    erp_entry.set_erp_state(conn, oid, {"djno": "JX261201101", "djid": 1, "step": "header"}, file_id=b)
    erp_entry.save(conn, oid, _draft(NAME_A, project_name="改过"), file_id=a)
    assert erp_entry.load(conn, oid)["erp_state"]["djno"] == "JX261201101"
    assert erp_entry.load(conn, oid, file_id=a)["project_name"] == "改过"
    # A 也拿到号之后再存：照留它记下的号（接着录同一张）
    erp_entry.set_erp_state(conn, oid, {"djno": "JX261201102", "djid": 2, "step": "header"}, file_id=a)
    erp_entry.save(conn, oid, _draft(NAME_A), file_id=a)
    assert erp_entry.load(conn, oid, file_id=a)["erp_state"]["djno"] == "JX261201102"
    assert erp_entry.load(conn, oid, file_id=a)["status"] == "filled"


def test_an_old_client_row_without_final_id_is_owned_by_its_source_file_name():
    import json

    conn, oid, a, b = _folder()
    old = dict(_draft(NAME_B), status="filled", erp_state={"djno": "JX261201201", "djid": 9, "step": "lines"})
    conn.execute("INSERT INTO form_drafts(form_key, order_id, title, values_json) VALUES('erp-entry', ?, 'x', ?)",
                 (oid, json.dumps(old, ensure_ascii=False)))
    conn.commit()
    assert erp_entry.owner_of(old, {a: NAME_A, b: NAME_B}) == b
    assert erp_entry.key_of(conn, oid, b) == "erp-entry" and erp_entry.key_of(conn, oid, a) is None
    assert erp_entry.load(conn, oid, file_id=a) == {}
    # B 接着录：老那一行（号照留）；A 另起它自己那一行
    erp_entry.save(conn, oid, _draft(NAME_B), file_id=b)
    assert erp_entry.load(conn, oid, file_id=b)["erp_state"]["djno"] == "JX261201201"
    erp_entry.save(conn, oid, _draft(NAME_A), file_id=a)
    assert erp_entry.key_of(conn, oid, a) == erp_entry.file_key(a)
    # 认不出是哪一份的（名字对不上）、又没录完：哪一份录都接着用它（照原先一单一份）
    odd = dict(old, source_file="别的名字.xlsx")
    assert erp_entry.owner_of(odd, {a: NAME_A, b: NAME_B}) is None


def test_a_contract_with_its_own_row_never_resumes_a_number_the_window_did_not_show():
    """复核（2026-12-12）：新版本先存了 A 再存 B（B 占老那一行，A 挪去自己那一行），老版本随后把老那一行盖成别的一份合同 X
    录到一半（没有 `final_id`，名字对不上任何一份已制合同、拿到了 JX）。A 再录：窗里照 `load` 摆的是 A 自己那一行（没号），
    存的时候也必须是 A 自己那一行——不许悄悄接着录那张别人录到一半的 JX。"""
    import json

    conn, oid, a, b = _folder()
    erp_entry.save(conn, oid, _draft(NAME_A), file_id=a)
    erp_entry.save(conn, oid, _draft(NAME_B), file_id=b)
    assert set(_keys(conn, oid)) == {"erp-entry", erp_entry.file_key(a)}
    stray = dict(_draft("早就移走的合同.xlsx"), status="filled",
                 erp_state={"djno": "JX261212009", "djid": 77, "step": "lines"})
    conn.execute("UPDATE form_drafts SET values_json = ? WHERE form_key = 'erp-entry' AND order_id = ?",
                 (json.dumps(stray, ensure_ascii=False), oid))
    conn.commit()
    assert "erp_state" not in erp_entry.load(conn, oid, file_id=a)          # 窗里不摆「接着录」
    erp_entry.save(conn, oid, _draft(NAME_A, project_name="再录一次"), file_id=a)
    got = erp_entry.load(conn, oid, file_id=a)
    assert "erp_state" not in got and got["project_name"] == "再录一次"
    assert erp_entry.key_of(conn, oid, a) == erp_entry.file_key(a)
    legacy = erp_entry.load(conn, oid)
    assert legacy["erp_state"]["djno"] == "JX261212009" and legacy["source_file"] == "早就移走的合同.xlsx"


def test_an_old_done_row_nobody_can_name_asks_before_a_new_order():
    import json

    conn, oid, a, _b = _folder()
    done = dict(_draft("早就移走的合同.xlsx"), status="done", order_no="JX261201301",
                erp={"djno": "JX261201301"})
    conn.execute("INSERT INTO form_drafts(form_key, order_id, title, values_json) VALUES('erp-entry', ?, 'x', ?)",
                 (oid, json.dumps(done, ensure_ascii=False)))
    conn.commit()
    order_ops.set_order_no(conn, oid, "JX261201301")
    assert erp_entry.load(conn, oid, file_id=a) == {}
    assert erp_entry.unaccounted_numbers(conn, oid) == ["JX261201301"]
    with pytest.raises(ValueError, match=erp_text.has_order_no("JX261201301")):
        erp_entry.save(conn, oid, _draft(NAME_A), file_id=a)
    erp_entry.save(conn, oid, _draft(NAME_A), file_id=a, numbered_ok=True)
    assert erp_entry.key_of(conn, oid, a) == erp_entry.file_key(a)            # 老那一行录完了：不占它
    assert erp_entry.load(conn, oid)["order_no"] == "JX261201301"


def test_approval_and_tasks_are_kept_per_contract():
    conn, oid, a, b = _folder()
    erp_entry.save(conn, oid, _draft(NAME_A), file_id=a)
    erp_entry.mark_done(conn, oid, "JX261201401", {"djno": "JX261201401"}, file_id=a)
    erp_entry.save(conn, oid, _draft(NAME_B), file_id=b)
    back = erp_entry.mark_done(conn, oid, "JX261201402", {"djno": "JX261201402", "parts": [
        {"part": 1, "djno": "JX261201402", "routes": {}}, {"part": 2, "djno": "JX261201403", "routes": {}}]},
        file_id=b)
    assert back == "订单号 JX261201402 也记在这一单上。"
    erp_entry.note_approval(conn, oid, {"done": True, "placed": "T"}, djno="JX261201402", file_id=b)
    pending = erp_entry.approval_pending(erp_entry.load(conn, oid, file_id=b))
    assert pending["pending"] == ["JX261201403"]
    assert erp_entry.approval_pending(erp_entry.load(conn, oid, file_id=a)) == {}
    erp_entry.note_tasks(conn, oid, [{"djno": "JX261201402.1"}], file_id=b)
    assert [t["djno"] for t in erp_entry.load(conn, oid, file_id=b)["erp"]["tasks"]] == ["JX261201402.1"]
    assert "tasks" not in erp_entry.load(conn, oid, file_id=a)["erp"]
    rows = final_contract_rows(conn, oid)
    waiting = {r["id"]: r["erp_waiting"] for r in rows}
    assert waiting == {a: False, b: True}


def test_mark_done_says_where_the_number_went():
    conn, oid, a, b = _folder()
    other, _ = order_ops.create_order(conn, customer="别家", order_no="JX261201509")
    erp_entry.save(conn, oid, _draft(NAME_A), file_id=a)
    assert erp_entry.mark_done(conn, oid, "JX261201501", {}, file_id=a) == "订单号 JX261201501 已写回这一单。"
    erp_entry.save(conn, oid, _draft(NAME_B), file_id=b)
    assert erp_entry.mark_done(conn, oid, "JX261201509", {}, file_id=b) == \
        "订单号 JX261201509 没记上这一单：这个号在别的单上。"
    assert order_ops.order_numbers(conn, other) == ["JX261201509"]


def test_finals_left_counts_what_is_still_to_enter_and_the_stage_follows_it():
    conn, oid, a, b = _folder()
    rows = final_contract_rows(conn, oid)
    assert erp_entry.finals_left(rows, []) == 2
    assert erp_entry.finals_left([{"id": a}], []) == -1                   # 没经过 attach_states：不知道
    erp_entry.save(conn, oid, _draft(NAME_A), file_id=a)
    erp_entry.mark_done(conn, oid, "JX261201601", {}, file_id=a)
    rows = final_contract_rows(conn, oid)
    left = erp_entry.finals_left(rows, order_ops.order_numbers(conn, oid))
    assert left == 1
    res = SimpleNamespace(reading=False, items=[1], final_files=[NAME_A, NAME_B], files=[NAME_A])
    facts = st.FolderFacts(order_id=oid, order_no="JX261201601", erp_usable=True, finals_left=left)
    assert st.compute(res, facts) == st.READY_ERP
    facts.finals_left = 0
    assert st.compute(res, facts) == st.DONE
    facts.finals_left = -1                                                 # 没交：照原先那条（有订单号就是录过）
    assert st.compute(res, facts) == st.DONE


def test_rebates_from_every_contract_are_combined():
    from bll import rebate_form

    conn, oid, a, b = _folder()
    erp_entry.save(conn, oid, _draft(NAME_A), file_id=a)
    erp_entry.mark_done(conn, oid, "JX261201701", {"rebates": [{"product": "甲", "price": "100", "rebate": "5"}]},
                        file_id=a)
    erp_entry.save(conn, oid, _draft(NAME_B), file_id=b)
    erp_entry.mark_done(conn, oid, "JX261201702", {"rebates": [{"product": "乙", "price": "80", "rebate": "3"}]},
                        file_id=b)
    got = rebate_form._erp_rebates(conn, oid)  # noqa: SLF001
    assert sorted(r["product"] for r in got) == ["乙", "甲"]


def test_the_old_way_without_file_id_is_unchanged():
    conn, oid, _a, _b = _folder()
    erp_entry.save(conn, oid, _draft(NAME_A))
    assert erp_entry.key_of(conn, oid, None) == "erp-entry"
    assert "final_id" not in erp_entry.load(conn, oid)
    erp_entry.mark_done(conn, oid, "JX261201801", {})
    with pytest.raises(ValueError, match="已经有订单号 JX261201801，没有存待录入单"):
        erp_entry.save(conn, oid, _draft(NAME_A))
