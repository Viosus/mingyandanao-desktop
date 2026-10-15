"""AI 收件箱：这一单的两种人工判断——「这一单不算缺」「这一单还是要问」（2026-10-04 用户拍板，实现计划第 6 步）。

存在 `form_drafts` 那一格里（`bll/inbox/answers.py`，mode = waive / ask），不受按公司下发的收件规则开关管；
判法在 `bll/inbox/policy.apply`（只改「算不算缺」）。这里锁住的是存的那一侧与它在 `service.evaluate` 里的效果：
- 写进那一格、记 change_log（评审审计那一条：waive 的改后写「不算缺：理由」，ask 写「这一单要问」，
  撤回或被别的写法盖掉时改前写原来的那一种与理由——原先照 value 记，这两种 value 是空的，记录里一个字都看不出）；
- 能撤回；不冲掉同一单别的格（先读、只合这一格）；
- 标过之后来了原文照常显示已收到、两份资料对不上照常是有冲突（「不算缺」不是「否」，不进证据）；
  人工格还在就在悬停里写出来（评审第 16 条：被证据盖过去的格子看得见、撤得掉）；
- 老客户端（不认这两种 mode）的判定照旧算缺、不崩。
库一律是 `tmp_path` 里的临时 SQLite，零模型。
"""

from __future__ import annotations

import pytest

from bll.forms import load_draft, save_draft
from bll.inbox import answers, checklist, policy, service
from bll.inbox.checklist import CONFLICT, MISSING, RECEIVED
from bll.inbox.config import inbox_settings
from tests.inbox_builders import add_contract, add_file, add_material, add_order, add_task_sheet, item, new_db, legacy_checklist

_ACTOR = "czlq@PC-1"


@pytest.fixture(autouse=True)
def _old_checklist(monkeypatch):
    """规则这台机器照 2026-10-14 之前那份清单测（加工选项都必答、没有「重要」），见 `inbox_builders.legacy_checklist`。"""
    legacy_checklist(monkeypatch)


@pytest.fixture(autouse=True)
def _fresh_policy_cache():
    policy.reset_cache()
    yield
    policy.reset_cache()


def _order(tmp_path):
    """某某门窗的中空单：业务员、返利、异形、钻铣、飞边、封胶、胶深没收到（同 test_inbox_rules 的原型 A 单）。"""
    conn = new_db(tmp_path)
    oid = add_order(conn, contract_no="JX261001001", customer="某某门窗", project="某小区一期")
    cf = add_file(conn, oid, "合同.xls", doc_kind="contract")
    mf = add_file(conn, oid, "料单.xls", doc_kind="material_list")
    add_contract(conn, oid, cf, customer="某某门窗有限公司", order_date="2026.10.1",
                 requirements="1、精磨四边\n2、钢化打3C标\n3、铁架裸片\n4、客户自提")
    add_material(conn, oid, mf, [("6钢+12A+6钢", 1200, 2400), ("6钢+12A+6钢", 1000, 1500)], project="某小区一期")
    conn.execute("INSERT INTO customers(name, phone, contact, address) VALUES(?,?,?,?)",
                 ("某某门窗", "0531-1234567", "赵六", "济南市某路 1 号"))
    conn.commit()
    return conn, oid


def _evaluate(conn, oid):
    return service.evaluate(conn, oid, model_evidence=[], plant={})


def _logs(conn):
    return [tuple(r) for r in conn.execute(
        "SELECT action, field, old_value, new_value, note, order_id FROM change_log ORDER BY id")]


# ---------------------------------------------------------------- 存那一格、记 change_log

def test_waive_writes_its_cell_and_the_log_says_why(tmp_path):
    conn, oid = _order(tmp_path)
    answers.waive(conn, oid, "rebate", "  这家从来不谈返利 ", label="是否有返利", actor=_ACTOR)
    cell = answers.load(conn, oid)["rebate"]
    assert (cell["mode"], cell["value"], cell["why"], cell["by"]) == (policy.WAIVE, "", "这家从来不谈返利", _ACTOR)
    assert cell["at"] and "rule" not in cell
    assert _logs(conn)[-1] == ("inbox_answer", "是否有返利", "", "不算缺：这家从来不谈返利", "标为这一单不算缺", oid)
    # 理由可以空着；同一个窗里交了规则时记着那条的编号
    answers.waive(conn, oid, "sealant", label="封胶", actor=_ACTOR, rule_id=15)
    cell = answers.load(conn, oid)["sealant"]
    assert cell["why"] == "" and cell["rule"] == 15
    assert _logs(conn)[-1][:5] == ("inbox_answer", "封胶", "", "不算缺", "标为这一单不算缺")


def test_ask_writes_its_cell_and_the_log_says_so(tmp_path):
    conn, oid = _order(tmp_path)
    answers.ask(conn, oid, "rebate", label="是否有返利", actor=_ACTOR)
    cell = answers.load(conn, oid)["rebate"]
    assert (cell["mode"], cell["value"], cell["by"]) == (policy.ASK, "", _ACTOR)
    assert _logs(conn)[-1] == ("inbox_answer", "是否有返利", "", "这一单要问", "定了这一单要问", oid)


def test_withdrawing_or_overwriting_says_what_was_there(tmp_path):
    conn, oid = _order(tmp_path)
    answers.waive(conn, oid, "rebate", "另谈", label="是否有返利", actor=_ACTOR)
    answers.clear(conn, oid, "rebate", label="是否有返利", actor=_ACTOR)
    assert "rebate" not in answers.load(conn, oid)
    assert _logs(conn)[-1] == ("inbox_answer", "是否有返利", "不算缺：另谈", "", "撤回", oid)
    answers.ask(conn, oid, "rebate", label="是否有返利", actor=_ACTOR)
    answers.clear(conn, oid, "rebate", label="是否有返利", actor=_ACTOR)
    assert _logs(conn)[-1][2:5] == ("这一单要问", "", "撤回")
    # 被人工填写盖掉：改前照原来那一种写；反过来，填过的被标成不算缺：改前是填的值
    answers.waive(conn, oid, "salesman", "业务员没定", label="业务员姓名", actor=_ACTOR)
    answers.fill(conn, oid, "salesman", "张三", label="业务员姓名", actor=_ACTOR)
    assert _logs(conn)[-1][:5] == ("inbox_answer", "业务员姓名", "不算缺：业务员没定", "张三", "人工填写")
    answers.waive(conn, oid, "salesman", label="业务员姓名", actor=_ACTOR)
    assert _logs(conn)[-1][:5] == ("inbox_answer", "业务员姓名", "张三", "不算缺", "标为这一单不算缺")
    # 更改记录里那一行是中文、看得出判了什么
    from bll.store import changelog

    texts = [r["text"] for r in changelog.list_changes(conn, order_id=oid)]
    assert "收件箱补答，业务员姓名：张三 改成 不算缺，标为这一单不算缺" in texts
    assert "收件箱补答，是否有返利：不算缺：另谈 改成 （空），撤回" in texts
    assert "收件箱补答，是否有返利：（空） 改成 这一单要问，定了这一单要问" in texts


def test_waive_and_ask_keep_the_other_cells(tmp_path):
    """整行覆盖的草稿表：标一格要先读再合，别把别人（别的机器）刚存的那一格冲掉。"""
    conn, oid = _order(tmp_path)
    answers.fill(conn, oid, "salesman", "张三", actor=_ACTOR)
    values, _ = load_draft(conn, answers.FORM_KEY, order_id=oid)
    values["edge"] = {"mode": "fill", "value": "粗磨四边", "by": "b@pc", "at": "x"}      # 另一台机器刚存的
    save_draft(conn, answers.FORM_KEY, values, order_id=oid)
    answers.waive(conn, oid, "rebate", "另谈", actor=_ACTOR)
    answers.ask(conn, oid, "sealant", actor=_ACTOR)
    got = answers.load(conn, oid)
    assert set(got) == {"salesman", "edge", "rebate", "sealant"}
    assert got["salesman"]["value"] == "张三" and got["edge"]["value"] == "粗磨四边"


# ---------------------------------------------------------------- 在判定里的效果

def test_waived_item_leaves_missing_and_comes_back_when_withdrawn(tmp_path):
    conn, oid = _order(tmp_path)
    plain = _evaluate(conn, oid)
    assert item(plain, "rebate").counts_as_missing and plain.tally.missing == 7
    answers.waive(conn, oid, "rebate", "这家从来不谈返利", label="是否有返利", actor=_ACTOR)
    res = _evaluate(conn, oid)
    rebate = item(res, "rebate")
    assert rebate.status == MISSING and rebate.value == ""                      # 状态与值一个字不动
    assert not rebate.counts_as_missing and rebate.excused_kind == "manual" and rebate.excused_by == "人工（czlq）"
    assert any(x.startswith("不算缺：这一单人工（czlq ") and x.endswith("：这家从来不谈返利") for x in rebate.rule_notes)
    assert (res.tally.missing, res.tally.excused_manual, res.tally.excused_rule) == (6, 1, 0)
    assert res.chip() == ("缺 6 项", service.LEVEL_MISSING)
    assert "没收到 6、不算缺 1（人工 1）" in res.summary()
    assert "是否有返利" not in res.followup_text()
    assert [r.spec.key for r in dict(res.groups())["不算缺"]] == ["rebate"]
    answers.clear(conn, oid, "rebate", label="是否有返利", actor=_ACTOR)
    back = _evaluate(conn, oid)
    assert item(back, "rebate").counts_as_missing and back.tally.missing == 7 and "不算缺" not in back.summary()


def test_ask_needs_no_rule_to_be_stored_and_changes_nothing_without_one(tmp_path):
    """「这一单还是要问」只推翻规则的放宽；没有规则放宽它时这一项本来就算缺，结论不变，悬停照样写出来。"""
    conn, oid = _order(tmp_path)
    answers.ask(conn, oid, "rebate", actor=_ACTOR)
    rebate = item(_evaluate(conn, oid), "rebate")
    assert rebate.counts_as_missing and rebate.asked_by.startswith("czlq ")
    assert any(x.startswith("这一单定了要问（czlq ") for x in rebate.rule_notes)


def test_received_after_waive_still_shows_the_cell_and_it_can_be_withdrawn(tmp_path):
    """评审第 16 条：标过不算缺之后来了原文，这一项照常显示已收到；那一格还在就在悬停里写出来、能撤回。"""
    conn, oid = _order(tmp_path)
    answers.waive(conn, oid, "salesman", "业务员还没定", label="业务员姓名", actor=_ACTOR)
    add_task_sheet(conn, oid, salesman="王五")
    sm = item(_evaluate(conn, oid), "salesman")
    assert sm.status == RECEIVED and sm.value == "王五" and sm.excused_kind == ""
    assert sm.waived_by.startswith("czlq ")
    assert any(x.startswith("这一单标过不算缺（czlq ") and x.endswith("：业务员还没定") for x in sm.rule_notes)
    answers.clear(conn, oid, "salesman", label="业务员姓名", actor=_ACTOR)
    sm = item(_evaluate(conn, oid), "salesman")
    assert sm.status == RECEIVED and sm.waived_by == "" and not sm.rule_notes


def test_waive_never_hides_a_conflict(tmp_path):
    """「不算缺」不进证据：两份资料对不上照常是有冲突，照常算进「有冲突」。"""
    conn, oid = _order(tmp_path)
    answers.waive(conn, oid, "salesman", "业务员还没定", actor=_ACTOR)
    add_task_sheet(conn, oid, salesman="王五", task_no="T-1")
    add_task_sheet(conn, oid, salesman="李四", task_no="T-2")
    res = _evaluate(conn, oid)
    assert item(res, "salesman").status == CONFLICT and res.tally.conflict >= 1
    assert "业务员姓名：" in res.followup_text()


def test_waive_on_an_item_that_may_not_be_relaxed_is_kept_but_says_why(tmp_path):
    """判不得的项（加工）标了也不生效：存着（人的意思），判定照算缺、在「说明」里说原因。"""
    conn = new_db(tmp_path)
    oid = add_order(conn)
    answers.waive(conn, oid, "process", "附加行", label="加工", actor=_ACTOR)
    assert answers.load(conn, oid)["process"]["mode"] == policy.WAIVE
    res = _evaluate(conn, oid)
    assert item(res, "process").counts_as_missing and item(res, "process").excused_kind == ""
    assert "「加工」这一单标的不算缺没用上：「加工」这一项不许放宽" in res.notes


def test_the_switch_does_not_govern_the_order_level_judgements(tmp_path, monkeypatch):
    """拍板第 4 条：开关管的是公司规则；这一单的不算缺 / 还是要问存在每一单自己那里，关着也照用。"""
    from bll import company

    monkeypatch.setattr(company, "load_company_config", lambda: {"inbox": {"rules_enabled": False}})
    assert policy.switch_on() is False
    conn, oid = _order(tmp_path)
    answers.waive(conn, oid, "rebate", "另谈", actor=_ACTOR)
    assert item(_evaluate(conn, oid), "rebate").excused_kind == "manual"


# ---------------------------------------------------------------- 老客户端

def _old_judgement(conn, oid):
    """0.10～0.12 的判定：`checklist.resolve` + `tally`，不套 `policy.apply`（老版不认 waive / ask）。
    老版的 `counts_as_missing` 就是「必答，并且没收到或没收齐」。"""
    from bll.inbox import evidence, infer

    settings = inbox_settings()
    data = evidence.load(conn, oid)
    found = evidence.collect(data, settings)
    found += infer.infer(data, found, settings, {})
    items = checklist.resolve(checklist.load_specs(settings), found, answers.load(conn, oid),
                              settings["synonyms"], settings["negations"])
    return items, checklist.tally(items)


def test_old_clients_still_count_waived_and_asked_items_as_missing(tmp_path):
    conn, oid = _order(tmp_path)
    answers.waive(conn, oid, "rebate", "另谈", actor=_ACTOR)
    answers.ask(conn, oid, "sealant", actor=_ACTOR)
    items, tally = _old_judgement(conn, oid)
    by = {r.spec.key: r for r in items}
    for key in ("rebate", "sealant"):
        r = by[key]
        assert r.status == MISSING and r.spec.required and r.counts_as_missing          # 照旧没收到、照旧算缺
    assert tally.missing == 7 and tally.excused_manual == 0
    # 老客户端改别的格（同一条「先读、只合这一格」）：这两格原样留着
    answers.fill(conn, oid, "salesman", "张三", actor="old@pc")
    got = answers.load(conn, oid)
    assert got["rebate"]["mode"] == policy.WAIVE and got["rebate"]["why"] == "另谈"
    assert got["sealant"]["mode"] == policy.ASK
