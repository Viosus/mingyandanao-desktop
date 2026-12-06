# -*- coding: utf-8 -*-
"""明言AI「优化转换规则」的后台那一半（2026-11-01，`bll/rules/optimize.py`）。

用户原话：「只要把人工做的正确格式的文件和所有的输入给到ai会话窗口，会话就会自行对转换规则进行优化……
用户需要可以自行选择修改的规则的分类。」拍板：分类按单据（版式那一排）；点「开始优化」就算同意试转（试转不弹卡、交规则照旧弹卡）。

锁：
- 任务存在对话那一条里，重存文件名单不丢；文件那一行记得住角色，交给对话服务的那一份带着它；
- 只许改勾的那几类：管着别的单据的规则、别的「适用」、收件规则一律拦（新提、改、关、删、确认、试转的草稿与版式）；
  勾了「都适用」哪一类都能改；
- 新提的规则没写「用在哪」按任务补；试转没写转成哪种单据按任务补；
- 对话服务：每一轮摆那段话；试转不弹卡、直接跑；超范围的交规则拦在弹卡之前；补过缺省的参数就是卡上摆的；
  换出「总结规则」模式之后不再算优化对话；
- 对照与试转认订单、对账单：抬头的几种叫法、日期写法不同、公式格没存值的那几格不算不一样。
"""

from __future__ import annotations

import dataclasses
import json

import pytest

from bll.ai import session_files
from bll.rules import optimize
from tests.rules_fixtures import insert_rule


@pytest.fixture
def conn(tmp_path):
    from bll.store import db

    c = db.connect(str(tmp_path / "opt.db"))
    yield c
    c.close()


# ---------------------------------------------------------------- 任务与文件的角色

def test_the_task_lives_with_the_chat_and_survives_saving_the_file_list() -> None:
    task = optimize.make("contract,order", "  玻璃都要超白  ")
    assert task.layouts == "contract,order" and task.notes == "玻璃都要超白"
    optimize.save(7, task)
    session_files.save(7, [{"file_id": 3, "name": "员工.xls", "seq": 0, "role": "human"},
                           {"file_id": 4, "name": "料单.pdf", "seq": 0, "role": "input"},
                           {"file_id": 5, "name": "别的.pdf", "seq": 0, "role": "老板"}], 1)
    assert optimize.load(7) == task, "重存文件名单不许把任务丢了"
    rows, sends = session_files.load(7)
    assert [r.get("role") for r in rows] == ["human", "input", None] and sends == 1
    from bll.widgets.chat_text import context_rows

    shown = context_rows(rows)
    assert optimize.human_id(shown) == 3 and optimize.input_ids(shown) == [4]
    session_files.save_task(7, None)
    assert optimize.load(7) is None and session_files.load(7)[0], "去掉任务不动文件名单"
    assert optimize.from_dict({"kind": "别的"}) is None and optimize.from_dict("坏了") is None


def test_the_trial_layout_follows_the_ticked_kinds() -> None:
    assert optimize.trial_layout(optimize.make("any")) == "contract"
    assert optimize.trial_layout(optimize.make("order,statement")) == "order"
    assert optimize.trial_layout(optimize.make("detail")) == "detail"
    assert optimize.trial_layout(optimize.make("drawing")) == "contract"
    only_contract = optimize.make("contract")
    assert optimize.trial_layout_problem(only_contract, "contract_flat") == ""
    assert "订单" in optimize.trial_layout_problem(only_contract, "order")
    assert optimize.trial_layout_problem(optimize.make("drawing"), "order") == "", "图纸规则在什么单据上都用得上"


# ---------------------------------------------------------------- 只许改这几类

def test_new_rules_must_stay_inside_the_ticked_kinds(conn) -> None:
    task = optimize.make("contract")
    ok = {"title": "磨边", "body": "照原件写", "feature": "format", "layout": "contract"}
    assert optimize.deny(conn, task, "skill_propose", ok) == ""
    said = optimize.deny(conn, task, "skill_propose", {**ok, "layout": "forms"})
    assert said.startswith("没有交：这个对话只许改「加工承揽合同」这几类转换规则") and "订单" in said, said
    assert "不是转格式" in optimize.deny(conn, task, "skill_propose", {**ok, "feature": "chat"})
    assert optimize.deny(conn, task, "skill_propose", {**ok, "layout": "any"}), "都适用的规则连别的单据一起管"
    everything = optimize.make("any")
    assert optimize.deny(conn, everything, "skill_propose", {**ok, "layout": "forms"}) == ""
    assert optimize.deny(conn, everything, "skill_propose", {**ok, "feature": "any", "layout": "any"}) == ""
    assert optimize.deny(conn, everything, "skill_propose", {**ok, "feature": "chat"}), "都适用也只管转换规则"


def test_existing_rules_that_reach_other_documents_are_off_limits(conn) -> None:
    task = optimize.make("contract")
    shared = insert_rule(conn, "加工要求按这个先后排", feature="format", layout="forms", title="加工要求的先后",
                         slug="req-order")
    mine = insert_rule(conn, "合同上配置写全称", feature="format", layout="contract", title="配置写全称",
                       slug="cfg-full")
    inbox = insert_rule(conn, "收件规则：封胶 不算缺", feature="inbox", title="收件规则", slug="inbox-x")
    said = optimize.deny(conn, task, "skill_propose", {"rule_id": f"rule:{shared}", "title": "t", "body": "b"})
    assert f"rule:{shared}「加工要求的先后」" in said and "订单" in said, said
    # 给人看的那一句（工具条的结果、存档）只留事实：不带「另提一条怎么提」那半句与规则的内部写法（2026-12-06）
    shown = optimize.shown_part(said)
    assert shown.startswith("没有交：这个对话只许改「加工承揽合同」这几类转换规则，「加工要求的先后」") and shown.endswith("。")
    assert "另提一条" not in shown and "rule" not in shown and "另提一条" in said
    assert optimize.deny(conn, task, "skill_propose", {"rule_id": f"rule:{mine}", "title": "t", "body": "b"}) == ""
    assert optimize.deny(conn, task, "skill_update", {"id": f"rule:{mine}", "body": "改"}) == ""
    assert optimize.deny(conn, task, "skill_update", {"id": f"rule:{mine}", "layout": "contract,order"}), \
        "改完之后管到订单也不行"
    for name in ("skill_close", "skill_delete", "skill_confirm", "skill_reject", "skill_reopen"):
        said = optimize.deny(conn, task, name, {"ids": [f"rule:{shared}"]})
        assert said.startswith("没有动：") and "另提一条" not in said, (name, said)
        shown = optimize.shown_part(said)
        assert shown.startswith("没有动：") and "「加工要求的先后」" in shown and "rule:" not in shown, (name, shown)
        assert optimize.deny(conn, task, name, {"ids": [f"rule:{mine}"]}) == "", name
    assert "收件规则" in optimize.deny(conn, task, "skill_close", {"ids": [f"rule:{inbox}"]})
    assert optimize.deny(conn, task, "skill_close", {"ids": ["rule:9999"]}) == "", "认不出的交给工具自己说"
    assert optimize.deny(None, None, "skill_close", {"ids": [f"rule:{shared}"]}) == "", "不是优化对话不拦"


def test_trial_drafts_and_trial_layout_are_checked_too(conn) -> None:
    task = optimize.make("contract")
    shared = insert_rule(conn, "加工要求按这个先后排", feature="format", layout="forms", title="加工要求的先后",
                         slug="req-order")
    said = optimize.deny(conn, task, "rule_trial", {"layout": "order", "drafts": []})
    assert said.startswith("没有试转：") and "这一次试转转成订单不在这几类里" in said, said
    assert optimize.deny(conn, task, "rule_trial", {"layout": "contract",
                                                    "drafts": [{"title": "t", "body": "b", "feature": "format",
                                                                "layout": "contract"}]}) == ""
    said = optimize.deny(conn, task, "rule_trial", {"layout": "contract",
                                                    "drafts": [{"title": "t", "body": "b", "feature": "format",
                                                                "layout": "order"}]})
    assert "第 1 份草稿" in said, said
    said = optimize.deny(conn, task, "rule_trial", {"layout": "contract", "drafts": [
        {"rule_id": f"rule:{shared}", "close": True}]})
    assert f"第 1 份草稿改的 rule:{shared}" in said, "关掉一条管着别的单据的规则也算改它"


def test_missing_scope_is_filled_from_the_task() -> None:
    task = optimize.make("contract,order")
    got = optimize.fill_defaults(task, "skill_propose", {"title": "t", "body": "b"})
    assert got["feature"] == "format" and got["layout"] == "contract,order"
    kept = optimize.fill_defaults(task, "skill_propose", {"rule_id": "rule:3", "title": "t", "body": "b"})
    assert "feature" not in kept and "layout" not in kept, "改已有那一条的照那一条原来的"
    trial = optimize.fill_defaults(task, "rule_trial", {"drafts": [{"title": "t", "body": "b"}]})
    assert trial["layout"] == "contract" and trial["drafts"][0]["layout"] == "contract,order"
    assert optimize.fill_defaults(None, "skill_propose", {"title": "t"}) == {"title": "t"}
    assert optimize.fill_defaults(task, "read_file", {"a": 1}) == {"a": 1}


def test_the_note_and_the_request_say_what_was_decided() -> None:
    task = optimize.make("contract", "全是超白")
    files = [{"file_id": 12, "name": "员工开的.xls", "role": "human"},
             {"file_id": 13, "name": "下单资料.pdf", "role": "input"},
             {"file_id": 14, "name": "聊天.png", "role": "input"}]
    note = optimize.note(task, files)
    assert "人工做的（员工开的、格式正确的那份）：#12「员工开的.xls」" in note
    assert "输入：#13「下单资料.pdf」、#14「聊天.png」" in note
    assert "只许改这几类转换规则：加工承揽合同。" in note and "临时信息" in note and "全是超白" in note
    text = optimize.request_text(task, ["员工开的.xls"], ["下单资料.pdf", "聊天.png"])
    assert text == ("优化转换规则：人工做的是「员工开的.xls」，输入是「下单资料.pdf」、「聊天.png」；"
                    "只改这几类规则：加工承揽合同。\n临时信息：全是超白")
    assert not any(ch in text for ch in "→←↔⇒"), "上屏的那一句不许带箭头（铁律 5）"


# ---------------------------------------------------------------- 对话服务

def _call(cid, name, args):
    from bll.ai.llm_client import ChatResult, ToolCall

    return ChatResult(tool_calls=[ToolCall(call_id=cid, name=name, arguments=json.dumps(args, ensure_ascii=False))],
                      finish_reason="tool_calls")


@pytest.fixture
def svc(tmp_path, monkeypatch):
    import bll.ai.chat_service as cs
    from bll.auth import caps
    from bll.auth.service import Identity
    from bll.store import db

    monkeypatch.setattr(caps, "_identity", lambda ident_=None: Identity("zhy", "basic", "cloud", "jxqc"))
    monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: "zhy")
    db_path = str(tmp_path / "turn.db")
    db.connect(db_path).close()
    return cs.ChatService(db_path=db_path)


def _fake_trial(monkeypatch, seen: list):
    from bll.ai import tools

    spec = tools.TOOLS["rule_trial"]

    def handler(conn, args, ctx=None):
        seen.append((dict(args), getattr(ctx, "rule_task", None)))
        return "照现有规则转了一份《加工承揽合同（附明细表）》：「x_照现有规则_1.xlsx」，没存进库。"

    monkeypatch.setitem(tools.TOOLS, "rule_trial", dataclasses.replace(spec, handler=handler))


FILES = [{"file_id": 21, "name": "员工开的.xls", "role": "human", "batch": True},
         {"file_id": 22, "name": "下单资料.pdf", "role": "input", "batch": True}]


def test_an_optimize_chat_runs_trials_without_a_card_and_stops_out_of_scope_rules(svc, monkeypatch) -> None:
    import bll.ai.chat_service as cs
    from bll.ai.llm_client import ChatResult
    from bll.rules import assistant

    sid = svc.create_session("优化", mode="rule_learn")
    optimize.save(sid, optimize.make("contract"))
    seen: list = []
    _fake_trial(monkeypatch, seen)
    monkeypatch.setattr(assistant, "check", lambda *_a, **_k: {"体检": "假的", "和它有关的": "没有"})
    sent: list = []
    draft = {"title": "磨边照原件写", "body": "原件写了精磨就写成「磨边：精磨四边」"}
    replies = [_call("c1", "rule_trial", {}),
               _call("c2", "skill_propose", {**draft, "feature": "format", "layout": "forms"}),
               _call("c3", "skill_check", draft),
               _call("c4", "skill_propose", draft),
               ChatResult(content="交了。")]

    def fake(messages, **_kw):
        sent.append(messages)
        return replies.pop(0)

    monkeypatch.setattr(cs, "chat", fake)
    events: list = []
    state = svc.run_turn(sid, "优化转换规则：…", lambda kind, payload: events.append((kind, payload)),
                         context_files=FILES)
    note = next(m["content"] for m in sent[0] if m["role"] == "system" and m["content"].startswith("【优化转换规则"))
    assert "#21「员工开的.xls」" in note and "只许改这几类转换规则：加工承揽合同" in note
    trial_call = next(p for k, p in events if k == "tool_call" and p["name"] == "rule_trial")
    assert trial_call["readonly"] is False and json.loads(trial_call["arguments"]) == {"layout": "contract"}
    assert len(seen) == 1 and seen[0][1] is not None, "试转不弹卡、直接跑，手上拿得到任务"
    wide = next(p for k, p in events if k == "tool_result" and p["name"] == "skill_propose")
    assert wide.get("cancelled") and wide["result"].startswith("没有交：这个对话只许改"), wide
    assert "另提一条" not in wide["result"] and "rule_id" not in wide["result"], "怎么另提一条只回给模型，不上工具条"
    assert any("另提一条只管这几类的" in str(m.get("content") or "") for m in sent[2] if m.get("role") == "tool")
    # 新提一条规则 2026-11-05 起直接交（只新增的直接做）；交上去的是补过缺省的参数，补过之后查过的那一份对得上
    assert not any(k == "confirm_required" for k, _p in events)
    sent_call = [p for k, p in events if k == "tool_call" and p["name"] == "skill_propose"][-1]
    assert json.loads(sent_call["arguments"]) == {**draft, "feature": "format", "layout": "contract"}
    last = [p for k, p in events if k == "tool_result" and p["name"] == "skill_propose"][-1]
    assert not last.get("cancelled"), last
    assert state is None


def test_without_the_task_or_after_leaving_the_mode_trials_run_without_the_task(svc, monkeypatch) -> None:
    """2026-11-05 起试转只产文件、一律直接跑（原先没有任务的对话里要先弹卡）；没有任务就不按任务补缺省。"""
    import bll.ai.chat_service as cs
    from bll.ai.llm_client import ChatResult

    seen: list = []
    _fake_trial(monkeypatch, seen)
    plain = svc.create_session("总结", mode="rule_learn")
    moved = svc.create_session("换走了", mode="rule_learn")
    optimize.save(moved, optimize.make("contract"))
    svc.set_session_mode(moved, "normal")
    for sid in (plain, moved):
        replies = [_call("c1", "rule_trial", {}), ChatResult(content="转了。")]
        monkeypatch.setattr(cs, "chat", lambda messages, **_kw: replies.pop(0))
        events: list = []
        state = svc.run_turn(sid, "试一下", lambda kind, payload: events.append((kind, payload)), context_files=FILES)
        assert not any(k == "confirm_required" for k, _p in events), sid
        assert state is None
    assert [task for _args, task in seen] == [None, None]
    assert all(args == {} for args, _task in seen)


# ---------------------------------------------------------------- 试转与对照：不只认合同

def _items():
    return [{"product_config": "6mm超白钢化", "glass_no": "A-1", "height_mm": 1000, "width_mm": 500, "qty": 2,
             "area_m2": 1.0, "unit_price": 100, "amount": 100.0},
            {"product_config": "8mm超白钢化", "glass_no": "A-2", "height_mm": 2000, "width_mm": 600, "qty": 1,
             "area_m2": 1.2, "unit_price": 120, "amount": 144.0}]


def _data(**over):
    data = {"customer": "测试客户甲", "order_date": "2026 年 10月 20日", "delivery_date": "2026 年 10月 27日",
            "project_name": "某项目", "items": _items(), "total_qty": 3, "total_area": 2.2, "total_amount": 244.0,
            "requirements": "精磨四边。\n裸片，自提。"}
    data.update(over)
    return data


def test_orders_are_read_and_compared_by_the_same_rules(tmp_path) -> None:
    from bll import exports_order_xls
    from bll.rules import contract_diff

    a, _m, _n = exports_order_xls.render_order_sheet(_data(), {}, out_path=tmp_path / "人工.xlsx")
    doc = contract_diff.read_contract(a)
    assert doc.head["customer"] == "测试客户甲" and doc.head["order_date"].startswith("2026")
    assert len(doc.pieces) == 2 and "精磨四边。" in doc.requirements
    b, _m, _n = exports_order_xls.render_order_sheet(
        _data(customer="测试客户乙", requirements="精磨四边。\n木箱包装，自提。"), {}, out_path=tmp_path / "转出.xlsx")
    lines = contract_diff.difference_lines(contract_diff.diff_files(a, b))
    assert "抬头「需方」：人工「测试客户甲」，明言大脑「测试客户乙」" in lines, lines
    assert any(x.startswith("加工要求") and "木箱包装" in x for x in lines), lines


def test_dates_written_differently_are_the_same_day() -> None:
    from bll.rules import contract_diff

    human = contract_diff.ContractDoc(path="", name="人工", head={"order_date": "2026 年 10月 20日"}, ok=True)
    made = contract_diff.ContractDoc(path="", name="转出", head={"order_date": "2026-10-20"}, ok=True)
    assert contract_diff.diff(human, made)["抬头不一样的"] == "没有"


def test_formula_cells_without_values_are_not_called_different(tmp_path) -> None:
    """程序写出来的对账单面积、金额、合计是公式、文件里不存值：和员工那份（Excel 存过、有值）比时那几格不算不一样。"""
    from bll import exports_statement_xls
    from bll.rules import contract_diff

    made, _m, _n = exports_statement_xls.render_statement_sheet(_data(), {}, out_path=tmp_path / "转出.xlsx")
    doc = contract_diff.read_contract(made)
    assert doc.formula_gaps and len(doc.pieces) == 2 and doc.head["customer"] == "测试客户甲"
    human = contract_diff.ContractDoc(path="", name="人工", head=dict(doc.head), products=list(doc.products),
                                      pieces=[dataclasses.replace(p, area=1.0, amount=100.0) for p in doc.pieces],
                                      totals={"合计金额": 244.0, "合计面积": 2.2}, ok=True)
    lines = contract_diff.difference_lines(contract_diff.diff(human, doc))
    assert not any("面积" in x or "金额" in x for x in lines), lines
    assert any("公式格没存算好的值" in x for x in contract_diff.diff(human, doc)["说明"])


def test_the_trial_file_is_found_only_by_name_inside_its_folder(tmp_path) -> None:
    from bll.rules import trial

    made = trial.out_dir() / "x_照现有规则_1.xlsx"
    made.write_bytes(b"PK")
    assert trial.trial_file("x_照现有规则_1.xlsx") == str(made)
    assert trial.trial_file("「x_照现有规则_1.xlsx」") == str(made)
    for bad in ("../x.xlsx", str(made), "x.pdf", "", "没有这份.xlsx"):
        assert trial.trial_file(bad) == "", bad
