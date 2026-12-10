"""AI收件箱「不算缺」小窗与收件规则进页签（离屏，2026-10-04 用户拍板，实现计划第 8 步 + 评审补的几条）。

用户原话：「是否无关紧要用户也需要判断」——一项没收到要不要紧由在场的人当场判。资源页文件夹「AI收件箱」页签上：
- 右键「不算缺…」弹小窗（`ui/widgets/inbox_excuse_dialog.py`），缺省「只这一单」：存进这一单那一格，这一项挪进收起的
  「不算缺」组、卡片计数跟着变、能撤回；
- 「以后都不算缺」**只在按公司下发的开关打开时摆出来**（拍板第 4 条），交成待确认的收件规则、这一单也先不算缺；
  同一项同范围同处理的不再交（2026-10-15 起不再点名范围不同的待确认提议、不再写「老版机器上照旧算缺」：
  界面上不留提醒）；
- 被规则放过的行右键「这一单还是要问」只管这一单、能撤回；「看规则」跳到知识库「AI 规矩」并选中那一条；
- 小窗摆数据：拿草拟的规则对这一单与这次核对过的另外几单当场试跑的结果（2026-10-15 起不再摆「这一单有 N 份文件
  AI 没读到内容」那一行）；
  订单没有客户时范围不给缺省；判控制项时提示条点名跟着不问的下游。
库是临时 SQLite（`db.connect` 钉到它上面）；调度自动排、线程当场跑完（conftest 的 `SYNC`）；零模型。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from activity import inbox_board  # noqa: E402
from bll.inbox import answers, policy  # noqa: E402
from tests.inbox_builders import add_contract, add_file, add_material, add_order, legacy_checklist  # noqa: E402
from tests import probes_shell as ps  # noqa: E402
from tests import probes_inbox as pi  # noqa: E402

_app = QApplication.instance() or QApplication([])

_WHO = "张浩雨（czzhy）"


@pytest.fixture(autouse=True)
def _old_checklist(monkeypatch):
    """规则这台机器照 2026-10-14 之前那份清单测（加工选项都必答、没有「重要」），见 `inbox_builders.legacy_checklist`。"""
    legacy_checklist(monkeypatch)


@pytest.fixture(autouse=True)
def _fresh_policy_cache():
    policy.reset_cache()
    yield
    policy.reset_cache()


@pytest.fixture
def switch(monkeypatch):
    """按公司下发的收件规则开关（本厂资料 company.yaml 的 `inbox.rules_enabled`）：夹具先关着，`switch(True)` 打开（代码层 1.0 起缺省开）。"""
    from bll import company

    def use(on: bool) -> None:
        monkeypatch.setattr(company, "load_company_config", lambda: {"inbox": {"rules_enabled": on}})

    use(False)
    return use


def _seed(conn) -> dict:
    """A：某某门窗的中空单（没收到业务员、返利、异形、钻铣、飞边、封胶、胶深）；B：别家门窗的混单（中空 + 钢化单片）；
    C：没有客户、一份文件都没有的单。"""
    a = add_order(conn, order_no="JX261001001", customer="某某门窗", project="某小区一期")
    cf = add_file(conn, a, "A合同.xls", doc_kind="contract")
    mf = add_file(conn, a, "A料单.xls", doc_kind="material_list")
    add_contract(conn, a, cf, customer="某某门窗有限公司", order_date="2026.10.1",
                 requirements="1、精磨四边\n2、钢化打3C标\n3、铁架裸片\n4、客户自提")
    add_material(conn, a, mf, [("6钢+12A+6钢", 1200, 2400), ("6钢+12A+6钢", 1000, 1500)], project="某小区一期")
    conn.execute("INSERT INTO customers(name, phone, contact, address) VALUES(?,?,?,?)",
                 ("某某门窗", "0531-1234567", "赵六", "济南市某路 1 号"))
    conn.commit()
    b = add_order(conn, order_no="JX261001002", customer="别家门窗", project="某小区二期")
    mf2 = add_file(conn, b, "B料单.xls", doc_kind="material_list")
    add_material(conn, b, mf2, [("6钢+12A+6钢", 1200, 2400), ("8钢", 1000, 1500)], project="某小区二期")
    c = add_order(conn, order_no="JX261001003", customer="", project="某小区三期")
    return {"A": a, "B": b, "C": c}


@pytest.fixture
def page(monkeypatch, tmp_path):
    from bll.store import db as db_mod

    db_path = str(tmp_path / "inbox_excuse.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    conn = real(db_path)
    ids = _seed(conn)
    conn.close()
    monkeypatch.setattr(inbox_board, "AUTO", True)
    from activity.orders_activity import OrdersActivity

    p = OrdersActivity()
    p._exec_dialogs = False          # noqa: SLF001 - 离屏不 exec
    p._confirm_dialogs = False       # noqa: SLF001
    p._inbox_panel.exec_dialogs = False                       # noqa: SLF001
    p.ids = ids
    p.db_path = db_path
    p.went = []
    p.navigate.connect(lambda key, params: p.went.append((key, params)))
    yield p
    p.inbox_board.shutdown()
    p.deleteLater()


def _conn(page):
    from bll.store import db

    return db.connect()


def _enter(page, which: str):
    page.refresh()
    page.enter_folder(page.ids[which])
    return page._inbox_panel                                   # noqa: SLF001


def _menu(panel, key: str) -> list:
    menu = panel.build_menu(panel.row_for(key))
    try:
        return [a.text() for a in menu.actions()] if menu is not None else []
    finally:
        if menu is not None:
            menu.deleteLater()


def _trigger(panel, key: str, text: str) -> None:
    menu = panel.build_menu(panel.row_for(key))
    try:
        next(a for a in menu.actions() if a.text() == text).trigger()
    finally:
        menu.deleteLater()


def _group(panel, key: str) -> str:
    return panel.row_for(key).parent().text(0)


def _chip(page, which: str) -> str:
    return page.inbox_board.chip(page.ids[which])[0]


def _missing(page, which: str) -> int:
    return page.inbox_board.result(page.ids[which]).tally.missing


def _excuse(panel, key: str, fill) -> str:
    """弹「不算缺」小窗，`fill(dlg)` 替人挑、点键；返回 once / rule / 空串。"""
    seen = {}

    def hook(dlg):
        seen["dlg"] = dlg
        fill(dlg)

    panel.excuse_hook = hook
    try:
        return panel.excuse(key)
    finally:
        panel.excuse_hook = None


def _once(why: str = ""):
    def fill(dlg):
        ps.set_why(dlg, why)
        dlg.confirm()
    return fill


def _rule(*conds: str, why: str = "本厂习惯，单据上一般不写", mine: bool = False, also: bool = True):
    def fill(dlg):
        assert ps.rule_allowed(dlg)
        ps.pick_rule_mode(dlg)
        ps.pick_scope(dlg, mine)
        ps.pick_conds(dlg, *conds)
        ps.set_why(dlg, why)
        dlg._also.setChecked(bool(also))
        dlg.confirm()
    return fill


def _insert_rule(conn, rule, *, status: str = "confirmed") -> int:
    """直接写库（同 test_inbox_rules）：公司共享、适用是收件核对。2026-10-09 起写进规则中心（`tests/rules_fixtures`）。"""
    from tests.rules_fixtures import insert_rule

    return insert_rule(conn, policy.format_body(rule), status=status, feature="inbox", title=policy.title_for(rule),
                       slug=f"inbox-{rule.item}-{status}", who=_WHO)


def _sealant_in_hollow(**kw) -> policy.InboxRule:
    return policy.InboxRule(item="sealant", action=policy.EXCUSE, conds=(("process", ("中空",)),),
                            reason="本厂中空一律黑色结构胶", **kw)


# ======================================================================= 只这一单

def test_waiving_once_moves_the_row_and_the_count_and_can_be_withdrawn(page, switch):
    panel = _enter(page, "A")
    before = _missing(page, "A")
    assert _chip(page, "A") == f"缺 {before} 项"
    assert "不算缺…" in _menu(panel, "rebate") and "撤回不算缺" not in _menu(panel, "rebate")
    # 可推断行的菜单不变（test_inbox_ui_offscreen 钉着同一条）
    assert _menu(panel, "heat_soak") == ["填写…", "确认"]

    assert _excuse(panel, "rebate", _once("这家从来不谈返利")) == "once"
    assert page._hint.text() == "已标「是否有返利」这一单不算缺"                   # noqa: SLF001
    row = panel.row_for("rebate")
    group = row.parent()
    assert group.text(0) == "不算缺（1）" and not group.isExpanded(), "「不算缺」一组缺省收起"
    assert row.text(1) == "未提供" and row.text(2).startswith("人工（")
    assert "不算缺：这一单人工（" in row.toolTip(0) and "这家从来不谈返利" in row.toolTip(0)
    assert _missing(page, "A") == before - 1 and _chip(page, "A") == f"缺 {before - 1} 项"
    assert "不算缺 1（人工 1）" in panel._summary.toolTip()      # noqa: SLF001 - 完整那一句在悬停里（2026-11-17）
    assert "不算缺…" not in _menu(panel, "rebate") and "撤回不算缺" in _menu(panel, "rebate")
    conn = _conn(page)
    try:
        last = conn.execute("SELECT action, field, new_value, note, order_id FROM change_log"
                            " ORDER BY id DESC").fetchone()
    finally:
        conn.close()
    # 动作照旧记 inbox_answer（2026-10-04 复核：老客户端的「更改记录」认得它），用备注分是哪一种
    assert tuple(last) == ("inbox_answer", "是否有返利", "不算缺：这家从来不谈返利", "标为这一单不算缺",
                           page.ids["A"])

    _trigger(panel, "rebate", "撤回不算缺")
    assert page._hint.text() == "已撤回「是否有返利」的不算缺"                     # noqa: SLF001
    assert _group(panel, "rebate").startswith("没收到") and _missing(page, "A") == before


def test_the_answer_dialog_offers_excuse_and_the_menu_reaches_the_win7_sweep(page, switch):
    panel = _enter(page, "A")
    panel.answer_hook = lambda dlg: dlg._done("excuse")       # noqa: SLF001 - 填写窗里点「不算缺」
    panel.excuse_hook = _once()
    assert panel.answer("salesman") == "excuse"
    assert _group(panel, "salesman").startswith("不算缺")
    panel.excuse_hook = None
    # Win7 点击那一关从这里真 exec：页签空着时摆一份全空的清单，菜单里有「不算缺…」
    page.leave_folder()
    menu = page.show_inbox_row_menu()
    try:
        assert "不算缺…" in [a.text() for a in menu.actions()]
    finally:
        menu.deleteLater()


def test_a_waive_covered_by_a_later_file_can_still_be_withdrawn(page, switch):
    """标过「不算缺」之后来了原文：这一项照常是已收到，那一格还在——悬停写出来、菜单给「撤回不算缺」（评审第 16 条：
    被证据盖过去的格子原先看不见、撤不掉，以后文件挪走了又会悄悄复活）。"""
    from tests.inbox_builders import add_task_sheet

    panel = _enter(page, "A")
    _excuse(panel, "salesman", _once("业务员没定"))
    conn = _conn(page)
    try:
        add_task_sheet(conn, page.ids["A"], add_file(conn, page.ids["A"], "任务单.xls", doc_kind="task_sheet"),
                       salesman="张三")
    finally:
        conn.close()
    page._inbox_evaluate_now(page.ids["A"])                                   # noqa: SLF001
    page._show_inbox()                                                         # noqa: SLF001
    row = panel.row_for("salesman")
    assert row.parent().text(0).startswith("已收到") and row.text(1) == "张三"
    assert "这一单标过不算缺（" in row.toolTip(0) and "业务员没定" in row.toolTip(0)
    assert "撤回不算缺" in _menu(panel, "salesman")
    _trigger(panel, "salesman", "撤回不算缺")
    assert page._hint.text() == "已撤回「业务员姓名」的不算缺"                     # noqa: SLF001
    assert "撤回不算缺" not in _menu(panel, "salesman")


def test_a_control_item_names_what_follows_it(page, switch):
    panel = _enter(page, "A")
    _excuse(panel, "shape", _once())
    assert page._hint.text() == "已标「是否异形」这一单不算缺（「异形图纸」跟着不问）"   # noqa: SLF001
    assert panel.row_for("shape_drawing").text(1) == "「是否异形」这一单不算缺，这一项跟着不问"


def test_a_waive_that_cannot_take_effect_is_not_written(page, switch):
    """判不得的项：菜单里不给「不算缺…」；硬发过来也只说原因、不写库。"""
    panel = _enter(page, "C")
    assert panel.row_for("process").parent().text(0).startswith("没收到")
    assert "不算缺…" not in _menu(panel, "process")
    page._inbox_write("process", "waive", "随便")                              # noqa: SLF001
    assert page._hint.text() == "「加工」没标不算缺：「加工」这一项不许放宽"        # noqa: SLF001
    conn = _conn(page)
    try:
        assert conn.execute("SELECT COUNT(*) FROM change_log WHERE action = 'inbox_answer'").fetchone()[0] == 0
    finally:
        conn.close()


# ======================================================================= 以后都不算缺

def test_the_rule_option_and_the_rules_button_follow_the_switch(page, switch):
    panel = _enter(page, "A")
    assert not pi.rules_enabled(panel)
    seen = {}

    def look(dlg):
        seen["allowed"] = ps.rule_allowed(dlg)
        dlg.reject()
    _excuse(panel, "rebate", look)
    assert seen["allowed"] is False, "开关关着：只有「只这一单」"

    switch(True)
    page._show_inbox()                                                         # noqa: SLF001
    assert pi.rules_enabled(panel)

    def inspect(dlg):
        seen.update(allowed=ps.rule_allowed(dlg), scopes=ps.scope_names(dlg), conds=ps.cond_names(dlg),
                    actions=[btn.text() for _code, btn in dlg._action_btns], chosen=ps.scope_chosen(dlg))
        ps.pick_rule_mode(dlg)
        seen["blank_ok"] = dlg.can_confirm()
        ps.set_why(dlg, "返利另谈")
        seen["ok"] = dlg.can_confirm()
        seen["text"] = dlg._text.toPlainText()
        seen["trial"] = ps.trial_text(dlg)
        dlg.reject()
    assert _excuse(panel, "rebate", inspect) == ""
    assert seen["allowed"] and seen["scopes"] == ["所有客户", "只这家：某某门窗"] and seen["chosen"] == "all"
    assert seen["conds"] == ["加工是中空", "运输是客户自提"] and seen["actions"] == ["不算缺"]
    assert not seen["blank_ok"] and seen["ok"], "理由空着「确定」灰着"
    # 2026-10-18 起第一行是大白话（`bll/inbox/plain.explain`），下面照旧是程序将来照着执行的那六行
    lines = seen["text"].splitlines()
    assert lines[0] == "所有单子，「是否有返利」没收到不算缺。" and lines[1] == policy.HEADER
    assert "项：是否有返利（rebate）" in seen["text"]
    assert "条件：无" in seen["text"] and "理由：返利另谈" in seen["text"]
    assert "提议：" in seen["text"] and "JX261001001" in seen["text"]
    assert seen["trial"].splitlines()[0] == "这一单套得上"
    # 「收件规则」那颗键：跳到知识库「AI 规矩」、筛好「收件核对」
    panel._rules_btn.click()                                                  # noqa: SLF001
    assert page.went[-1] == ("dict", {"focus": "skills", "feature": "inbox"})


def test_proposing_stores_a_pending_rule_and_waives_this_order(page, switch):
    switch(True)
    panel = _enter(page, "A")
    before = _missing(page, "A")
    assert _excuse(panel, "sealant", _rule("加工是中空", why="本厂中空一律黑色结构胶")) == "rule"
    conn = _conn(page)
    try:
        # 2026-10-09 起收件规则在规则中心：一条规则一个身份、交上来的那一版等审
        row = conn.execute("SELECT r.id, v.title, v.body, r.status, v.feature, r.owner FROM rules r"
                           " JOIN rule_versions v ON v.id = r.pending_version_id").fetchone()
        cell = answers.load(conn, page.ids["A"])["sealant"]
        log = conn.execute("SELECT order_id FROM change_log WHERE action = 'kb_inbox_rule_add'").fetchone()
    finally:
        conn.close()
    rid = int(row["id"])
    assert (row["title"], row["status"], row["feature"], row["owner"]) == (
        "收件：封胶不算缺（加工是中空）", "pending", "inbox", "")
    assert "条件：加工是中空" in row["body"] and "从 JX261001001 那一单" in row["body"]
    assert (cell["mode"], cell["why"], cell["rule"]) == (policy.WAIVE, "本厂中空一律黑色结构胶", rid)
    assert int(log["order_id"]) == page.ids["A"], "交规则那一笔挂在那一单上"
    hint = page._hint.text()                                                  # noqa: SLF001
    assert hint.startswith(f"已交待确认的收件规则「收件：封胶不算缺（加工是中空）」（编号 {rid}）；这一单已标不算缺")
    assert "老版机器" not in hint, hint                       # 2026-10-15 那条提醒删了
    assert _group(panel, "sealant").startswith("不算缺") and _missing(page, "A") == before - 1
    assert f"待审核：规则「收件：封胶不算缺（加工是中空）」（编号 {rid}）" in panel.row_for("sealant").toolTip(0)
    assert {"看规则", "撤回不算缺"} <= set(_menu(panel, "sealant"))


def test_the_same_rule_is_not_submitted_twice_and_a_sibling_proposal_is_not_named(page, switch):
    switch(True)
    panel = _enter(page, "A")
    _excuse(panel, "sealant", _rule("加工是中空"))
    conn = _conn(page)
    try:
        first = int(conn.execute("SELECT id FROM rules").fetchone()[0])
    finally:
        conn.close()
    # 混单上同一项、同一个范围、同样处理：不再交，说出那一条；这一单那一格记着它
    panel = _enter(page, "B")
    _excuse(panel, "sealant", _rule("加工是中空", also=False))
    assert page._hint.text() == (                                             # noqa: SLF001
        f"没再交：同一项、同一个范围、同样处理的「收件：封胶不算缺（加工是中空）」（编号 {first}，待确认）已经有了")
    assert _group(panel, "sealant").startswith("没收到"), "没勾「这一单也先不算缺」：这一单不动"
    # 同一项、范围不同（只这家）：照交；2026-10-15 起不再点名那一条待确认的、不再接「老版机器上…」（界面上不留提醒）
    _excuse(panel, "sealant", _rule(mine=True))
    hint = page._hint.text()                                                  # noqa: SLF001
    assert hint.startswith("已交待确认的收件规则「收件：封胶不算缺（别家门窗）」"), hint
    assert "同一项还有待确认的" not in hint and "老版机器" not in hint, hint
    conn = _conn(page)
    try:
        assert conn.execute("SELECT COUNT(*) FROM rules").fetchone()[0] == 2
    finally:
        conn.close()


def test_without_the_knowledge_table_the_order_level_waive_is_still_kept(page, switch):
    """公司库里还没有存规则的那张表（2026-10-09 起是规则中心那几张）：规则交不上就照实转述那一句，这一单的「不算缺」照样记下。"""
    from bll.rules import store

    switch(True)
    conn = _conn(page)
    try:
        conn.execute("DROP TABLE rules")
        conn.commit()
    finally:
        conn.close()
    panel = _enter(page, "A")
    _excuse(panel, "sealant", _rule("加工是中空"))
    hint = page._hint.text()                                                  # noqa: SLF001
    assert hint == f"规则没交：{store.MISSING_SAID.rstrip('。')}；这一单已标不算缺", hint
    assert _group(panel, "sealant").startswith("不算缺")
    conn = _conn(page)
    try:
        assert answers.load(conn, page.ids["A"])["sealant"]["mode"] == policy.WAIVE
    finally:
        conn.close()


def test_the_rules_button_fits_at_half_width(page, switch):
    """开关打开、页签多一颗「收件规则」：资源页与明言AI 五五分（640）时不被压窄。"""
    switch(True)
    page.resize(640, 900)
    page.show()
    try:
        panel = _enter(page, "A")
        page.show_section("AI收件箱")
        for _ in range(3):
            QApplication.processEvents()
        btn = panel._rules_btn                                                 # noqa: SLF001
        assert btn.isVisible() and btn.width() >= btn.sizeHint().width() - 2
    finally:
        page.hide()


def test_without_a_customer_the_scope_has_no_default(page, switch):
    switch(True)
    panel = _enter(page, "C")
    seen = {}

    def inspect(dlg):
        ps.pick_rule_mode(dlg)
        ps.set_why(dlg, "没有就算了")
        seen.update(scopes=ps.scope_names(dlg), chosen=ps.scope_chosen(dlg), before=dlg.can_confirm())
        ps.pick_scope(dlg, False)
        seen["after"] = dlg.can_confirm()
        dlg.reject()
    _excuse(panel, "rebate", inspect)
    assert seen["scopes"] == ["所有客户"] and seen["chosen"] == ""
    assert not seen["before"] and seen["after"], "订单没有客户：「所有客户」也要明着点一下"


def test_a_rule_on_a_control_item_needs_a_scope(page, switch):
    switch(True)
    panel = _enter(page, "A")
    seen = {}

    def inspect(dlg):
        ps.pick_rule_mode(dlg)
        ps.set_why(dlg, "异形另说")
        seen.update(ok=dlg.can_confirm(), trial=ps.trial_text(dlg))
        ps.pick_conds(dlg, "加工是中空")
        seen.update(scoped=dlg.can_confirm())
        dlg.reject()
    _excuse(panel, "shape", inspect)
    assert not seen["ok"]
    assert "存不进去：「是否异形」决定着「异形图纸」问不问，规则里没写客户也没写条件" in seen["trial"]
    assert seen["scoped"]


# ======================================================================= 小窗里的数据

def test_the_window_shows_the_trial_and_not_the_unread_files(page, switch):
    """2026-10-15 用户：界面上不说 AI 怎么干的活（铁律 12 延伸）——窗顶那一行「这一单有 N 份文件 AI 没读到内容：…」
    不摆了；试跑结果照旧。"""
    from PySide6.QtWidgets import QLabel
    from datetime import timedelta

    from bll import clock
    from bll.inbox import facts_store
    from bll.inbox.config import inbox_settings

    switch(True)
    old_at = (clock.now() - timedelta(days=60)).strftime("%Y-%m-%d %H:%M:%S")
    conn = _conn(page)
    try:
        a = page.ids["A"]
        add_file(conn, a, "立面.dwg", kind="dwg", doc_kind="drawing")
        add_file(conn, a, "老资料.docx", kind="docx", created_at=old_at)
        bad = add_file(conn, a, "坏的.pdf", kind="pdf")
        sha = conn.execute("SELECT sha256 FROM files WHERE id = ?", (bad,)).fetchone()[0]
        facts_store.put(conn, sha, {"items": [], "ok": False, "note": "读不出"}, model="m",
                        spec_version=int(inbox_settings().get("spec_version") or 1))
    finally:
        conn.close()
    panel = _enter(page, "A")
    seen = {}

    def inspect(dlg):
        seen["labels"] = [w.text() for w in dlg.findChildren(QLabel)]
        seen["has_unread"] = hasattr(dlg, "_unread")
        ps.pick_rule_mode(dlg)
        ps.pick_conds(dlg, "加工是中空")
        ps.set_why(dlg, "返利另谈")
        seen["trial"] = ps.trial_text(dlg).splitlines()
        dlg.reject()
    _excuse(panel, "rebate", inspect)
    # 这一单照样有没读到内容的文件（图纸、老资料、读不出的那份），窗上一个字都不说
    assert not seen["has_unread"]
    assert not any("没读到内容" in t or "AI" in t for t in seen["labels"]), seen["labels"]
    # 列着的另外两单：B 是混单（加工里还有钢化单片）、C 的加工没收到——都套不上
    assert seen["trial"] == ["这一单套得上", "这次核对过的另外 2 单里，「是否有返利」没收到或没收齐的 2 单，能套上 0 单"]

    # 混单那一单自己：按「加工是中空」写，这一单套不上，并说为什么（评审第 2 条）
    panel = _enter(page, "B")

    def mixed(dlg):
        seen["conds"] = ps.cond_names(dlg)
        ps.pick_rule_mode(dlg)
        ps.pick_conds(dlg, "加工是中空")
        seen["mixed"] = ps.trial_text(dlg).splitlines()[0]
        ps.pick_conds(dlg, "加工是中空", "加工是钢化单片")
        seen["both"] = ps.trial_text(dlg).splitlines()[0]
        dlg.reject()
    _excuse(panel, "rebate", mixed)
    assert seen["conds"] == ["加工是中空", "加工是钢化单片"]
    assert seen["mixed"] == "这一单套不上：「加工」里还有钢化单片"
    assert seen["both"] == "这一单套得上"


# ======================================================================= 规则放过的行

def test_still_ask_overrides_a_confirmed_rule_for_this_order_only(page, switch):
    switch(True)
    conn = _conn(page)
    try:
        rid = _insert_rule(conn, _sealant_in_hollow())
    finally:
        conn.close()
    panel = _enter(page, "A")
    row = panel.row_for("sealant")
    assert row.parent().text(0).startswith("不算缺") and row.text(2) == "按规则「收件：封胶不算缺（加工是中空）」"
    assert f"不算缺：按规则「收件：封胶不算缺（加工是中空）」（编号 {rid}" in row.toolTip(0)
    assert {"这一单还是要问", "看规则"} <= set(_menu(panel, "sealant"))
    assert "不算缺…" not in _menu(panel, "sealant")

    _trigger(panel, "sealant", "这一单还是要问")
    assert page._hint.text() == "已标「封胶」这一单还是要问"                        # noqa: SLF001
    row = panel.row_for("sealant")
    assert row.parent().text(0).startswith("没收到") and "这一单定了要问（" in row.toolTip(0)
    assert "撤回要问" in _menu(panel, "sealant") and "这一单还是要问" not in _menu(panel, "sealant")
    # 只管这一单：混单 B 的封胶照旧按规则不算缺（只看触发它的中空那几组）
    assert page.inbox_board.result(page.ids["B"]) is not None
    b_row = next(r for r in page.inbox_board.result(page.ids["B"]).items if r.spec.key == "sealant")
    assert b_row.excused_kind == "rule"

    _trigger(panel, "sealant", "撤回要问")
    assert page._hint.text() == "已撤回「封胶」的还是要问"                          # noqa: SLF001
    assert _group(panel, "sealant").startswith("不算缺")


def test_look_at_the_rule_jumps_to_the_rules_tab_and_selects_it(page, switch):
    from activity.dict_activity import DictActivity

    switch(True)
    conn = _conn(page)
    try:
        rid = _insert_rule(conn, _sealant_in_hollow())
    finally:
        conn.close()
    panel = _enter(page, "A")
    _trigger(panel, "sealant", "看规则")
    key, params = page.went[-1]
    assert (key, params) == ("dict", {"focus": "skills", "feature": "inbox", "select": rid})
    d = DictActivity()
    d._exec_dialogs = False                                                   # noqa: SLF001
    try:
        d._rules.status.setCurrentIndex(d._rules.status.findData("hidden"))     # noqa: SLF001 - 人留着的筛选
        said = d.on_enter(params)
        rules = d._rules                                                          # noqa: SLF001
        assert d._tabs.currentIndex() == d._TAB_INDEX["skills"]                   # noqa: SLF001
        assert rules.feature_filter.currentData() == "inbox" and rules.status.currentIndex() == 0
        assert [p.db_id for p in rules.selected()] == [rid]
        assert "收件核对用的" in said and f"选中了「收件：封胶不算缺（加工是中空）」（编号 {rid}）" in said
        assert rules.readout.text() == "程序读到的：加工是中空的单子，「封胶」没收到不算缺。"
    finally:
        d.deleteLater()


# ======================================================================= 窗与页签的字

def test_the_signature_carries_the_excuse_cells():
    """标了「不算缺」之后状态与值一个字没变：签名不带那几格，页签就不重摆（人看到的是点了没反应）。"""
    from dataclasses import replace

    from bll.inbox import checklist, service
    from bll.inbox.config import inbox_settings
    from ui.widgets.inbox_panel import _signature

    settings = inbox_settings()
    items = checklist.resolve(checklist.load_specs(settings), [], {}, settings.get("synonyms") or {})
    res = service.InboxResult(order_id=1, order={}, items=items, tally=checklist.tally(items))
    other = service.InboxResult(order_id=1, order={}, items=[replace(r) for r in items], tally=res.tally)
    assert _signature(res, "") == _signature(other, "")
    other.items[0].excused_kind, other.items[0].excused_by = "manual", "人工（czlq）"
    assert _signature(res, "") != _signature(other, "")


def test_the_windows_carry_only_names_and_data(monkeypatch):
    """两扇窗上的字只有名字与数据（铁律 12）、纯文字（铁律 5）。数据标签的对象名要登进
    `tests/hint_allowlist.DATA_LABELS`（那份登记表归别的会话，这里先临时放进去照样扫一遍）。"""
    from tests import hint_allowlist as allow
    from tests.test_no_hints_ui import runtime_offenders
    from tests.test_plain_text_ui import _offenders, _visible_texts
    from ui.widgets.inbox_excuse_dialog import InboxExcuseDialog, demo_kwargs
    from ui.widgets.inbox_panel import InboxAnswerDialog

    for name in ("inboxExcuseTrial", "inboxExcuseScopeMine", "inboxExcuseCond"):
        monkeypatch.setitem(allow.DATA_LABELS, name, "「不算缺」小窗：试跑结果、客户与条件的值（数据）")
    dlg = InboxExcuseDialog(None, **demo_kwargs())
    answer = InboxAnswerDialog(None, label="是否有返利", kind="choice", options=("是", "否"), can_excuse=True)
    try:
        ps.pick_rule_mode(dlg)
        ps.set_why(dlg, "本厂习惯")
        for w, name in ((dlg, "InboxExcuseDialog"), (answer, "InboxAnswerDialog")):
            found = _visible_texts(w) + [("窗口标题", w.windowTitle())]
            assert not _offenders(found)
            assert not runtime_offenders(w, name)
        assert dlg.windowTitle() == "不算缺：封胶"
        assert ps.trial_text(dlg).splitlines()[0] == "这一单套得上" and dlg.can_confirm()
    finally:
        dlg.deleteLater()
        answer.deleteLater()


# ======================================================================= 2026-10-04 复核修补（每条一个修之前红的用例）

def _insert_invoice_rule(page) -> int:
    """已确认的「客户开票信息算缺」（所有客户）：模板上可不填的那一项被收紧成必答。"""
    conn = _conn(page)
    try:
        return _insert_rule(conn, policy.InboxRule(item="invoice_info", action=policy.REQUIRE,
                                                   reason="每一单都要开票"))
    finally:
        conn.close()


def test_waiving_an_item_a_rule_made_required_really_moves_it(page, switch):
    """开票信息在模板上可不填，已确认的「算缺」规则把它收紧成必答；右键「不算缺…」→「只这一单」：
    原先提示条说「已标…不算缺」，这一项却照旧在「没收到」里、缺的项数不变，菜单「不算缺…」「撤回不算缺」同时挂着。"""
    switch(True)
    _insert_invoice_rule(page)
    panel = _enter(page, "A")
    before = _missing(page, "A")
    assert _group(panel, "invoice_info").startswith("没收到") and "不算缺…" in _menu(panel, "invoice_info")
    assert _excuse(panel, "invoice_info", _once("这一单客户不开票")) == "once"
    assert page._hint.text() == "已标「客户开票信息」这一单不算缺"                  # noqa: SLF001
    assert _group(panel, "invoice_info").startswith("不算缺") and _missing(page, "A") == before - 1
    menu = _menu(panel, "invoice_info")
    assert "不算缺…" not in menu and "撤回不算缺" in menu, menu
    assert "按规则「" in panel.row_for("invoice_info").toolTip(0)


def test_the_hint_follows_what_the_recomputed_result_says(page, switch, monkeypatch):
    """标了「这一单不算缺」之后提示条照重算之后的结论说：重算之后这一项还算缺（这里把判定换成不认人工那一格），
    就说记下了、这一项照旧算缺——不许照「写进去了」说「已标」。"""
    real = policy.apply

    def ignore_waives(items, pol=None, names=(), answers_=None, settings=None):
        kept = {k: v for k, v in (answers_ or {}).items() if v.get("mode") != policy.WAIVE}
        return real(items, pol, names, kept, settings)

    panel = _enter(page, "A")
    monkeypatch.setattr(policy, "apply", ignore_waives)
    _excuse(panel, "rebate", _once("另谈"))
    assert page._hint.text() == "已记下「是否有返利」这一单不算缺，这一项照旧算缺"     # noqa: SLF001
    assert _group(panel, "rebate").startswith("没收到")


def test_a_rule_stored_before_the_order_level_waive_failed_is_said_to_be_stored(page, switch, monkeypatch):
    """「以后都不算缺」：规则已经交进库里（`add_page` 自己提交），后面标这一单那一步出错——原先一律说「没交」，
    人再交一次才看到「已经有了」。"""
    switch(True)
    panel = _enter(page, "A")

    def boom(*_a, **_k):
        raise RuntimeError("连接被重置")

    monkeypatch.setattr(answers, "waive", boom)
    _excuse(panel, "sealant", _rule("加工是中空"))
    hint = page._hint.text()                                                  # noqa: SLF001
    assert hint.startswith("已交待确认的收件规则「收件：封胶不算缺（加工是中空）」"), hint
    assert "这一单没标成不算缺：写库出错了" in hint and "没交" not in hint.split("；")[0], hint
    conn = _conn(page)
    try:
        assert conn.execute("SELECT COUNT(*) FROM rules").fetchone()[0] == 1
    finally:
        conn.close()


def test_a_partly_received_row_offers_the_partial_option(page, switch):
    """没收齐的那一行（料单里有一片没写宽高）：小窗多一档「没收齐不算缺」——尺寸是判不得的项，只有这一档。"""
    switch(True)
    conn = _conn(page)
    try:
        ml = conn.execute("SELECT id FROM material_lists WHERE order_id = ?", (page.ids["A"],)).fetchone()[0]
        conn.execute("INSERT INTO material_lines(material_list_id, glass_no, product_config, height_mm, qty)"
                     " VALUES(?, 'BL-9', '6钢+12A+6钢', 1500, 1)", (ml,))
        conn.commit()
    finally:
        conn.close()
    _enter(page, "A")
    ctx = page._inbox_excuse_context("sizes")                                   # noqa: SLF001
    assert ctx is not None and ctx["actions"] == [(policy.PARTIAL_OK, policy.ACTION_ZH[policy.PARTIAL_OK])]


def test_proposing_does_not_name_an_opposite_rule_but_names_the_items_that_follow(page, switch):
    switch(True)
    conn = _conn(page)
    try:
        opp = _insert_rule(conn, policy.InboxRule(item="sealant", action=policy.REQUIRE,
                                                  conds=(("process", ("中空",)),), reason="要问"))
    finally:
        conn.close()
    panel = _enter(page, "A")
    _excuse(panel, "sealant", _rule("加工是中空"))
    hint = page._hint.text()                                                  # noqa: SLF001
    # 2026-10-15 界面上不留提醒：原先接「说法相反的「…」也在」，删了（规则照交）
    assert "说法相反的" not in hint and f"编号 {opp}" not in hint, hint
    assert hint.startswith("已交待确认的收件规则"), hint
    # 控制项：交规则时提示条点名跟着不问的下游
    _excuse(panel, "shape", _rule(mine=True, why="这家一律不做异形"))
    hint = page._hint.text()                                                  # noqa: SLF001
    assert "这一单已标不算缺（「异形图纸」跟着不问）" in hint, hint


def test_proposing_with_an_order_level_waive_that_cannot_take_effect_says_why(page, switch):
    switch(True)
    _enter(page, "C")
    rule = policy.InboxRule(item="process", action=policy.PARTIAL_OK, reason="读不全的单子不催")
    page._inbox_propose("process", {"rule": rule, "also_waive": True})          # noqa: SLF001
    hint = page._hint.text()                                                  # noqa: SLF001
    assert hint.startswith("已交待确认的收件规则「收件：加工没收齐不算缺」"), hint
    assert "这一单没标不算缺：「加工」这一项不许放宽" in hint, hint
