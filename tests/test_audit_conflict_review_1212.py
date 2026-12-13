# -*- coding: utf-8 -*-
"""审单冲突与订单助手那一块（2026-12-12 用户第 9、2、3 条）复核修掉的那几处，程序这一侧（不碰界面）。

锁的：
- 有冲突、而人在这一行上填过的（没记 `seen` 的老答案）：下拉上摆着他填的那一个，转换也照它（`handoff.decided_one`）；
- 定了「钢化」而只用了一起选：人定的那一段后面接「钢化逐片选：」每一种配置每一片，程序照它改产品名称（配置名那道闸不让模型改钢化程度）；
- 程序那几步认人定的：包装照定下的写（文件里别的包装说法不算）；粘附框定了「否」，编号上不接「/粘附框」、副框计费不写、
  中空那一行不补「粘附框由客户提供」；交给程序扫词的那一份原文去掉括号里被否掉的说法；
- 只有人定的那一段时不算人写的临时信息（「这几格按临时信息填的」「另有临时信息」）；「其他」版式也带那一条规矩；
- 合同草稿判「审单详情改过」也认 `seen`（同一个值重新选一次把老冲突定下来）；
- 记进 `seen` 的只认页面上 / 确认卡上摆过的那几种（`actions.seen_for`；明言AI 的确认卡由 `brief_inbox_answer` 记下）；
- 「审几个文件」放进云文件夹：这几份文件没有全进那一单，人填的答案不带；
- 订单助手：「其他」整句写进去不截；任务存档时跳过的题不被这一轮开头那一份盖掉；点过的那一行夹在人打的那一句与回答中间时
  交给模型照样不出现两条 user 挨着；卡片摆在人眼前就记「摆过」（之后冒出来的冲突排到最前面）。
库是临时 SQLite，不碰真数据盘，不调模型。
"""

from __future__ import annotations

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
from bll.inbox import actions, answers, handoff, service, view  # noqa: E402
from bll.inbox.checklist import CONFLICT, MANUAL  # noqa: E402
from tests.inbox_builders import add_contract, add_file, add_material, add_order, item, new_db  # noqa: E402


@pytest.fixture(autouse=True)
def _no_model(monkeypatch):
    monkeypatch.setattr(llm_client, "chat", lambda *a, **k: pytest.fail("这里一次模型都不该叫"))


def _seed(conn, *, requirements="1、粗磨四边\n2、半钢化\n3、粘附框由客户提供", notes=("精磨四边",)) -> int:
    """一单：合同粗磨、料单精磨（磨边有冲突）；合同写半钢化、料单配置是全钢（钢化有冲突）；合同写粘附框由客户提供。"""
    oid = add_order(conn, order_no="JX260814051", customer="冠鲁", project="")
    cf = add_file(conn, oid, "合同.xls", doc_kind="contract")
    add_contract(conn, oid, cf, customer="山东冠鲁玻璃有限公司", requirements=requirements)
    mf = add_file(conn, oid, "料单.xls", doc_kind="material_list")
    add_material(conn, oid, mf, [("6钢+12A+6钢", 1200, 2400)], notes=list(notes))
    return oid


def _evaluate(conn, oid):
    return service.evaluate(conn, oid, model_evidence=[], plant={})


# ======================================================================= 有冲突、人填过的老答案

def test_an_old_pick_on_a_conflict_row_is_shown_and_used_alike(tmp_path) -> None:
    conn = new_db(tmp_path)
    oid = _seed(conn)
    answers.fill(conn, oid, "edge", "精磨四边")              # 2026-12-07 之前的老答案：没记 seen
    res = _evaluate(conn, oid)
    row = item(res, "edge")
    assert row.status == CONFLICT, "没记 seen：照旧判冲突、照旧标红"
    assert view.choice_values(row) == ("精磨四边",), "下拉上摆着他填的那一个"
    got = {d.key: d for d in handoff.decided_items(res, cells=answers.load(conn, oid))}
    assert "edge" in got and got["edge"].value == "精磨四边" and got["edge"].others == ("粗磨四边",), \
        "摆出来的和转出来的是同一个：转换照他填的写"


# ======================================================================= 钢化：一起选也改得动产品名称

def test_a_decided_temper_writes_every_pane_and_the_program_rewrites_the_names(tmp_path) -> None:
    from bll.formats.temper_said import apply_picks
    from bll.inbox import temper_pick

    conn = new_db(tmp_path)
    oid = _seed(conn)
    assert item(_evaluate(conn, oid), "temper").status == CONFLICT
    answers.fill(conn, oid, "temper", "半钢")
    res = _evaluate(conn, oid)
    text = handoff.decided_block(res, cells=answers.load(conn, oid))
    lines = text.split("\n")
    assert lines[0] == handoff.DECIDED_HEAD and "钢化：半钢（文件上另写着：全钢）" in lines
    assert temper_pick.NOTES_HEAD in lines and "6钢+12A+6钢：第1片半钢，第2片半钢" in lines
    assert handoff.block_lines(text) == [x for x in lines[1:lines.index(temper_pick.NOTES_HEAD)]], \
        "人定的那几项不含后面接着的逐片那几行"
    items = [{"glass_no": "A1", "product_config": "6mm钢化+12A+6mm钢化", "height_mm": 2400, "width_mm": 1200}]
    touched, _flags = apply_picks(items, "临时信息\n" + text)
    assert touched == {0} and items[0]["product_config"].count("半钢化") == 2


# ======================================================================= 那一段读回来、去括号、去掉

_TEXT = ("【第 2 份 / 共 2 份：临时信息】\n交货时间：12月20日\n" + handoff.DECIDED_HEAD
         + "\n包装：标准木箱（文件上另写着：铁架裸片）\n粘附框：否（文件上另写着：是）\n\n【下一段】图纸")


def test_the_block_reads_back_and_strips() -> None:
    got = handoff.parse_decided(_TEXT)
    assert got["packaging"].value == "标准木箱" and got["packaging"].others == ("铁架裸片",)
    assert got["adhesive_frame"].no and not got["packaging"].no
    stripped = handoff.strip_overridden(_TEXT)
    assert "包装：标准木箱\n粘附框：否\n" in stripped and "文件上另写着" not in stripped
    assert "【下一段】图纸" in stripped and "交货时间：12月20日" in stripped
    rest = handoff.without_decided(_TEXT)
    assert handoff.DECIDED_HEAD not in rest and "粘附框" not in rest and "交货时间：12月20日" in rest
    assert handoff.without_decided(handoff.DECIDED_HEAD + "\n磨边：精磨四边") == ""
    assert handoff.strip_overridden("没有那一段") == "没有那一段" == handoff.without_decided("没有那一段")


def test_the_decided_block_alone_is_not_the_persons_notes(tmp_path) -> None:
    from bll.formats import any_export
    from bll.formats.content import notes_filled_line, read_contents

    f = tmp_path / "合同.txt"
    f.write_text("加工要求：粗磨四边\n交货时间：12月25日\n", encoding="utf-8")
    decided = handoff.DECIDED_HEAD + "\n磨边：精磨四边（文件上另写着：粗磨四边）"
    only = read_contents([str(f)], notes=decided)
    assert notes_filled_line(only, [("磨边", "精磨四边")]) == "", "只有程序接上的那一段：不说按临时信息填的"
    both = read_contents([str(f)], notes="交货时间：12月20日\n" + decided)
    assert notes_filled_line(both, [("磨边", "精磨四边"), ("交货时间", "12月20日")]) == "这几格按临时信息填的：交货时间。"
    assert not any_export._has_notes(decided)                                      # noqa: SLF001
    assert "另有" not in any_export._src_label([str(f)], notes=decided)              # noqa: SLF001
    assert "另有临时信息" in any_export._src_label([str(f)], notes="交货时间：12月20日\n" + decided)   # noqa: SLF001


# ======================================================================= 程序那几步认人定的

def test_packaging_follows_the_decided_value() -> None:
    from bll.formats import wording_pass

    files = "加工要求：精磨四边；包装：铁架裸片，自提\n"
    base, _why = wording_pass.pack_line([], files)
    assert base.startswith("铁架+裸片")
    got, _why = wording_pass.pack_line([], files + handoff.DECIDED_HEAD + "\n包装：标准木箱（文件上另写着：铁架裸片）")
    assert got.startswith("木箱包装") and "铁架" not in got
    assert wording_pass.decided_packaging(handoff.DECIDED_HEAD + "\n包装：特殊包装：泡沫箱") == "泡沫箱"
    assert wording_pass.decided_packaging(handoff.DECIDED_HEAD + "\n包装：斜架") == "斜架"
    assert wording_pass.decided_packaging(files) == ""


def _frame_obj() -> dict:
    return {"customer": "", "requirements": "中空：铝条",
            "items": [{"glass_no": "BL-01", "_frame": True, "height_mm": 2400, "width_mm": 1200, "qty": 1,
                       "unit_price": 500, "product_config": "6mm钢化+12A+6mm钢化"},
                      {"glass_no": "BL-02/粘附框", "height_mm": 2400, "width_mm": 1200, "qty": 1,
                       "unit_price": 500, "product_config": "6mm钢化+12A+6mm钢化"}],
            "extras": [{"name": "副框", "qty": None, "unit": "米", "unit_price": 45, "amount": None}]}


def test_a_no_frame_decision_drops_marks_charges_and_the_insulating_half() -> None:
    from bll.formats import ai_form
    from bll.formats.ai_form import FormResult

    source = "加工要求：粘附框由客户提供，副框45元/米，四周粘"
    plain = FormResult()
    ai_form._build(plain, _frame_obj(), "contract_flat", [], needs_pickup=False, source_text=source)   # noqa: SLF001
    assert all("粘附框" in it["glass_no"] for it in plain.data["items"])
    assert any("副框" in str(ex.get("name")) for ex in plain.data["contract_extras"])
    out = FormResult()
    ai_form._build(out, _frame_obj(), "contract_flat", [], needs_pickup=False, source_text=source,   # noqa: SLF001
                   decided_no=frozenset({"adhesive_frame"}))
    assert all("粘附框" not in it["glass_no"] for it in out.data["items"])
    assert not any("副框" in str(ex.get("name")) for ex in out.data["contract_extras"])
    assert "粘附框由客户提供" not in out.data["requirements"]
    assert ai_form.FRAME_OFF_SAID in out.flags


def test_the_custom_form_gets_the_decided_rule_only_with_the_block(tmp_path) -> None:
    from openpyxl import Workbook

    from bll.formats import custom_form

    wb = Workbook()
    wb.active["A1"] = "送货单"
    wb.active["A2"] = "交货日期："
    path = tmp_path / "空白.xlsx"
    wb.save(path)
    blank = custom_form.read_blank_form(path)
    assert custom_form.build_prompt(blank, notes=True) == custom_form.build_prompt(blank, notes=True, decided=False)
    with_rule = custom_form.build_prompt(blank, notes=True, decided=True)
    assert custom_form._DECIDED_RULE in with_rule                                   # noqa: SLF001
    assert custom_form._DECIDED_RULE not in custom_form.build_prompt(blank, decided=True), "没有临时信息就不接"   # noqa: SLF001


# ======================================================================= 合同草稿：重新选一次定下来也算改过

def test_the_answers_digest_counts_seen(tmp_path) -> None:
    from bll.formats import contract_draft

    conn = new_db(tmp_path)
    oid = _seed(conn)
    answers.fill(conn, oid, "edge", "精磨四边")                                     # 老答案，没记 seen
    before, _at = contract_draft.answers_now(conn, oid)
    res = _evaluate(conn, oid)
    answers.fill(conn, oid, "edge", "精磨四边", seen=item(res, "edge").heard)      # 同一个值重新选一次
    after, _at = contract_draft.answers_now(conn, oid)
    assert before != after
    assert contract_draft.answers_stale({"answers": before}, after)


# ======================================================================= seen 只认页面上摆过的

def test_seen_only_counts_what_the_page_showed(tmp_path) -> None:
    from bll.store import db

    conn = new_db(tmp_path)
    oid = _seed(conn)
    shown = _evaluate(conn, oid)
    assert set(item(shown, "edge").heard) == {"精磨四边", "粗磨四边"}
    assert actions.seen_for(shown, "edge", None) == list(item(shown, "edge").heard)
    assert actions.seen_for(shown, "edge", ["精磨四边", "不在这一行上的"]) == ["精磨四边"]
    connect = lambda: db.connect(tmp_path / "inbox.db")                               # noqa: E731
    # 页面上只摆过「精磨四边」（「粗磨四边」是后台在他看过之后才读出来的）：那一种照旧和他的答案比冲突
    out = actions.write(oid, shown, "edge", "fill", "精磨四边", heard=["精磨四边"], connect=connect)
    assert out.ok and item(out.result, "edge").status == CONFLICT
    assert answers.load(conn, oid)["edge"]["seen"] == ["精磨四边"]
    out = actions.write(oid, shown, "edge", "fill", "精磨四边", heard=["精磨四边", "粗磨四边"], connect=connect)
    assert item(out.result, "edge").status == MANUAL


def test_the_ai_answer_records_what_its_card_showed(tmp_path, monkeypatch) -> None:
    """明言AI 补一格：确认卡那一句算的那一刻摆过的几种（`brief_inbox_answer` 记下）才记进 seen——卡摆出来之后才读出来的说法照旧比。"""
    from bll.ai import assist_tools
    from bll.ai import tools as ai_tools
    from bll.store import db

    conn = new_db(tmp_path)
    oid = add_order(conn, order_no="JX260814051", customer="冠鲁", project="")
    cf = add_file(conn, oid, "合同.xls", doc_kind="contract")
    add_contract(conn, oid, cf, customer="山东冠鲁玻璃有限公司", requirements="1、粗磨四边")
    monkeypatch.setattr(actions, "_connect", lambda: db.connect(tmp_path / "inbox.db"))
    monkeypatch.setattr(ai_tools, "find_order_arg", lambda _c, _a: ({"id": oid}, ""))
    args = {"order_no": "JX260814051", "answers": [{"key": "edge", "action": "fill", "value": "精磨四边"}]}
    assist_tools._CARD_HEARD.clear()                                                 # noqa: SLF001
    assist_tools.brief_inbox_answer(conn, args)                                     # 卡上摆着：文件上只写着粗磨四边
    assert assist_tools._CARD_HEARD[(oid, "edge", "精磨四边")] == ("粗磨四边",)      # noqa: SLF001
    mf = add_file(conn, oid, "料单.xls", doc_kind="material_list")                  # 卡摆出来之后：又来一份写着别的
    add_material(conn, oid, mf, [("6钢+12A+6钢", 1200, 2400)], notes=["其他：倒棱"])
    assist_tools.inbox_answer(conn, args)
    cell = answers.load(conn, oid)["edge"]
    assert cell["value"] == "精磨四边" and cell.get("seen") == ["粗磨四边"], "只记卡上摆过的那一种"
    assert (oid, "edge", "精磨四边") not in assist_tools._CARD_HEARD, "用过就取走"  # noqa: SLF001


# ======================================================================= 散件放进云文件夹

def test_loose_answers_ride_along_only_when_every_file_landed(tmp_path) -> None:
    from bll.inbox import loose, loose_answers

    conn = new_db(tmp_path)
    a = add_file(conn, None, "合同.xls", doc_kind="contract")
    add_contract(conn, None, a, requirements="1、粗磨四边")
    m = add_file(conn, None, "料单.xls", doc_kind="material_list")
    add_material(conn, None, m, [("6钢+12A+6钢", 1200, 2400)], notes=["精磨四边"])
    _d, res = loose.audit(conn, [a, m])
    loose_answers.fill(conn, res.audit_key, "edge", "精磨四边")
    other = add_order(conn, order_no="JX260000001")
    conn.execute("UPDATE files SET order_id = ? WHERE id = ?", (other, m))            # 那份料单早在别的文件夹里了
    conn.commit()
    target = add_order(conn, order_no="JX260000002")
    packed = loose.put_into_folder(conn, [a, m], order_id=target)
    assert packed.ok and packed.elsewhere
    assert "edge" not in answers.load(conn, target), "文件没有全进那一单：照别的文件夹里那份定的答案不带"
    assert loose.NOT_ALL_LANDED_SAID in packed.said


# ======================================================================= 订单助手

def test_other_writes_the_whole_sentence() -> None:
    from bll.order_assist import flow

    q = flow.Question(qid="decide:address:1", step=flow.STEP_DECIDE, title="「送货地址」按哪一种？", item_key="address",
                      item_label="送货地址", item_kind="text", other=True)
    long = "山东省济南市历下区" + "某某路" * 120
    plan = flow.answer_plan(q, flow.OTHER, long)
    assert plan["value"] == long and plan["shown"] == long, "人写的那一句整句写进去，不悄悄截掉"


def test_saving_the_turns_task_keeps_skips_made_meanwhile(tmp_path) -> None:
    import bll.ai.chat_service as cs
    from bll.agent import tasks
    from bll.ai import work_modes
    from bll.order_assist import flow
    from bll.store import db

    db_path = str(tmp_path / "flow.db")
    db.connect(db_path).close()
    svc = cs.ChatService(db_path=db_path)
    sid = svc.create_session("冠鲁", mode=work_modes.ORDER_FLOW)
    svc.start_task(sid, work_modes.ORDER_FLOW, title=flow.task_title(12), state={"order_id": 12})
    conn = db.connect(db_path)
    try:
        stale = tasks.load(conn, sid)                       # 这一轮开头读的那一份
    finally:
        conn.close()
    svc.save_flow_state(sid, {"skipped": {"q1": "「磨边」按哪一种？"}})   # 回答途中人点了跳过
    svc._task_save(stale)                                   # noqa: SLF001 - 这一轮记账、收尾整份写回
    assert svc.flow_state(sid)[1].get("skipped") == {"q1": "「磨边」按哪一种？"}


def test_a_flow_line_between_a_typed_line_and_its_answer_joins_the_typed_line() -> None:
    from bll.ai.chat_service import fold_flow_lines

    hist = [{"role": "user", "content": "帮我把磨边定了"}, {"role": "user", "content": "订单助手：磨边：精磨四边"},
            {"role": "assistant", "content": "好的"}]
    out, lead = fold_flow_lines(hist)
    assert [t["role"] for t in out] == ["user", "assistant"] and lead == ""
    assert out[0]["content"] == "帮我把磨边定了\n\n订单助手：磨边：精磨四边"


def test_a_shown_card_is_recorded_without_counting_as_opened(monkeypatch, tmp_path) -> None:
    from bll.order_assist import settings

    seen_file = tmp_path / "seen.json"
    monkeypatch.setattr(settings, "_seen_path", lambda: seen_file)
    assert not settings.has_record(5)
    settings.mark_seen(5, (), opened=False)
    assert settings.has_record(5) and not settings.seen_today(5), "摆过不算今天自动开过"
    assert settings.new_conflicts(5, {"edge#a"}) == {"edge#a"}, "之后冒出来的冲突是新的"
    settings.mark_seen(5, {"edge#a"})
    assert settings.seen_today(5)
    data = json.loads(seen_file.read_text(encoding="utf-8"))
    entry = data[settings._who()]["5"]                                               # noqa: SLF001
    assert entry["conflicts"] == ["edge#a"] and entry["shown"] == entry["day"]
