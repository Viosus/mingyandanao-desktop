"""AI收件箱与收件规则那一批的复核修补（2026-10-04，复核后成立的发现逐条修，每条一个修之前红的用例）。

锁住的（纯 bll，零模型；库一律是 `tmp_path` 里的临时 SQLite）：
- 料单里**写了玻璃编号**、配置宽高数量都空着的一行是一片还没定尺寸的真玻璃，不是说明行（原先按说明行丢掉，
  尺寸、加工两项——都在判不得名单里——从「没收齐」静默翻成「已收到」）；
- 模板上可不填、被已确认的「算缺」规则收紧成必答的项上标「这一单不算缺」：压过规则、真生效（原先静默不生效）；
- 指纹：这一版新加的 `relax` 段等于代码缺省时不进指纹（原先每一家厂升级后列着的单整批重算一遍）；
- 「这一单不算缺 / 还是要问」照旧记 `inbox_answer`、用备注分（原先各起一个新动作码，0.10～0.12 的「更改记录」
  把英文原码摆给人看）；
- 「不算缺」小窗数没读到的文件：一条 `IN` 查询取齐（原先逐份一趟库，在界面线程上）；
- 复核行覆盖报的、原先没有用例走到的几支：句式写坏的四种、客户不相交不算矛盾、条件里的值对不上问卷选项、
  这次核对过的另外几单一单都不缺、一条规则从几单交上来、导入预检里 AI 那几种说法与程序已查出的那一对不再摆。
"""

from __future__ import annotations

import copy

import pytest

from bll.inbox import answers, checklist, evidence, policy, service
from bll.inbox.checklist import PARTIAL, Evidence
from bll.inbox.config import inbox_settings
from bll.knowledge.model import INBOX_SENTINEL, Page
from tests.inbox_builders import add_file, add_material, add_order, item, new_db

_WHO = "张浩雨（czzhy）"


@pytest.fixture(autouse=True)
def _fresh_policy_cache():
    policy.reset_cache()
    yield
    policy.reset_cache()


def _settings(cfg=None):
    return inbox_settings(cfg or {})


def _body(item_text, action="不算缺", customer="所有客户", cond="无", why="本厂习惯，单据上一般不写"):
    return f"{policy.HEADER}\n项：{item_text}\n处理：{action}\n客户：{customer}\n条件：{cond}\n理由：{why}"


def _page(pid, body, *, status="confirmed", title=""):
    return Page(slug=f"inbox-{pid}", title=title or f"规则{pid}", body=body, id=f"db:{pid}", db_id=pid,
                feature="inbox", kind="rule", status=status, match_terms=(INBOX_SENTINEL,),
                updated_at="2026-10-04 09:00:00", updated_by=_WHO)


def _resolve(evs, settings=None):
    settings = settings or _settings()
    return checklist.resolve(checklist.load_specs(settings), evs, {}, settings["synonyms"], settings["negations"])


def _by(items):
    return {r.spec.key: r for r in items}


def _evs(*more):
    return [Evidence("customer", "某某门窗"), Evidence("product_detail", "料单 3 行"),
            Evidence("sizes", "3 行都有宽高", aspect="rows"), *more]


# ======================================================================= 写了玻璃编号的不是说明行

def test_a_glass_row_with_its_number_but_nothing_else_is_not_a_note(tmp_path):
    """复核真实导入实跑：xls 料单只收「序号是数字、玻璃编号不空」的行，那条路上产不出编号也空的说明行——
    「3 | BL-3 | … | 尺寸待复测」是一片还没定尺寸的真玻璃。"""
    conn = new_db(tmp_path)
    oid = add_order(conn, contract_no="JX261004001", customer="某某门窗")
    ml = add_material(conn, oid, add_file(conn, oid, "料单.xls", doc_kind="material_list"),
                      [("6钢+12A+6钢", 1200, 2400), ("6钢+12A+6钢", 1000, 1500)])
    conn.execute("INSERT INTO material_lines(material_list_id, seq, glass_no, product_config, remark)"
                 " VALUES(?, 3, 'BL-3', '', '尺寸待复测')", (ml,))
    conn.commit()
    res = service.evaluate(conn, oid, model_evidence=[], settings=_settings(), plant={})
    sizes, process = item(res, "sizes"), item(res, "process")
    assert sizes.status == PARTIAL and "1 行没写宽高" in sizes.note, (sizes.status, sizes.value, sizes.note)
    assert process.status == PARTIAL and "1 行没写玻璃配置" in process.note, (process.status, process.note)
    assert sizes.counts_as_missing and process.counts_as_missing
    assert not evidence.note_row({"glass_no": "BL-3", "product_config": "", "width_mm": None, "height_mm": None,
                                  "qty": None})
    assert evidence.note_row({"glass_no": " ", "product_config": "", "width_mm": None, "height_mm": None,
                              "qty": None})


# ======================================================================= 规则收紧成必答的项上标「这一单不算缺」

def test_waiving_an_optional_item_a_rule_made_required_takes_effect():
    """开票信息在模板上可不填，已确认的「算缺」规则把它收紧成必答；这一单标「不算缺」——原先只认模板上的必答，
    人工那一格静默不生效（提示条却说已标、菜单还留着「不算缺…」），与先后「这一单标了不算缺 > 已确认的规则」相反。"""
    pol = policy.build([_page(1, _body("invoice_info", "算缺"), title="开票信息算缺")], settings=_settings())
    plain = _resolve(_evs())
    policy.apply(plain, pol, ["某某门窗"], {}, _settings())
    inv = _by(plain)["invoice_info"]
    assert inv.spec.required is False and inv.counts_as_missing and inv.excusable, "规则把它收紧成了必答"
    items = _resolve(_evs())
    cell = {"mode": policy.WAIVE, "why": "这一单客户不开票", "by": "czlq@PC", "at": "2026-10-04 10:00:00"}
    policy.apply(items, pol, ["某某门窗"], {"invoice_info": cell}, _settings())
    inv = _by(items)["invoice_info"]
    assert not inv.counts_as_missing and inv.excused_kind == "manual" and inv.required is False
    assert not inv.excusable
    assert "不算缺：这一单人工（czlq 2026-10-04 10:00）：这一单客户不开票" in inv.rule_notes
    assert any(x.startswith("按规则「开票信息算缺」本来算缺") for x in inv.rule_notes), inv.rule_notes
    # 模板上可不填、也没有规则收紧它：标了也只写一句，它本来就不算缺
    loose = _resolve(_evs())
    policy.apply(loose, None, (), {"invoice_info": cell}, _settings())
    inv = _by(loose)["invoice_info"]
    assert not inv.counts_as_missing and inv.excused_kind == "" and inv.waived_by


# ======================================================================= 指纹：relax 段等于缺省时不进来

def test_the_default_relax_section_does_not_change_the_fingerprint():
    """这一版新加的 `relax` 段（代码缺省与随包模板都有）：整份照哈希的话，升级上来的每一家厂列着的单都要重算一遍
    （复核拿旧版与新版各跑一轮对过）。改严了才算进来。"""
    settings = _settings()
    assert "relax" in settings
    before = {k: v for k, v in settings.items() if k != "relax"}              # 改之前那一版的配置
    for ai in (True, False):
        assert service.global_tag(settings, {}, ai) == service.global_tag(before, {}, ai)
    tight = copy.deepcopy(settings)
    tight["relax"]["max_dependents"] = 1
    assert service.global_tag(tight, {}, True) != service.global_tag(settings, {}, True), "数据盘改严了要重算"


# ======================================================================= 更改记录：老客户端认得的动作

#: 0.10～0.12 的 `changelog.ACTION_ZH`（三个版本逐字节相同，复核用 git 导出比过）
_OLD_ACTION_ZH = {
    "create_order": "新建合同号", "rename_order": "换合同号", "assign_order_no": "自动补合同号",
    "set_doc_no": "填单据号", "delete_order": "删除合同号", "import_file": "导入文件", "delete_file": "删除文件",
    "move_file": "文件归到合同号", "set_doc_kind": "改单据类型", "sync_cloud": "回传云端",
    "export_order": "导出订单", "move_task_sheet": "任务单归到合同号", "delete_task_sheet": "删除任务单",
    "update_order_field": "改订单字段", "inbox_answer": "收件箱补答",
}


def test_waive_and_ask_are_logged_with_the_action_old_clients_can_read(tmp_path, monkeypatch):
    from bll.store import changelog

    conn = new_db(tmp_path)
    oid = add_order(conn, contract_no="JX261004002", customer="某某门窗")
    answers.waive(conn, oid, "rebate", "这家从来不谈返利", label="是否有返利", actor="czlq@PC")
    answers.ask(conn, oid, "sealant", label="封胶", actor="czlq@PC")
    answers.clear(conn, oid, "rebate", label="是否有返利", actor="czlq@PC")
    rows = [tuple(r) for r in conn.execute("SELECT action, note, new_value FROM change_log ORDER BY id")]
    assert rows == [("inbox_answer", "标为这一单不算缺", "不算缺：这家从来不谈返利"),
                    ("inbox_answer", "定了这一单要问", "这一单要问"),
                    ("inbox_answer", "撤回", "")]
    monkeypatch.setattr(changelog, "ACTION_ZH", _OLD_ACTION_ZH)               # 老客户端打开同一单的「更改记录」
    texts = [r["text"] for r in changelog.list_changes(conn, order_id=oid)]
    assert all(r["action_zh"] == "收件箱补答" for r in changelog.list_changes(conn, order_id=oid))
    assert "收件箱补答，是否有返利：（空） → 不算缺：这家从来不谈返利，标为这一单不算缺" in texts


# ======================================================================= 「不算缺」小窗数没读到的文件：一条查询

def test_counting_unread_files_asks_the_database_once(tmp_path):
    from bll.inbox import ai_read, facts_store

    conn = new_db(tmp_path)
    oid = add_order(conn, contract_no="JX261004003")
    for i in range(12):
        add_file(conn, oid, f"资料{i}.xls", doc_kind="contract")
    add_file(conn, oid, "图.dwg", kind="dwg")
    files = [dict(r) for r in conn.execute("SELECT * FROM files WHERE order_id = ? ORDER BY id", (oid,))]
    settings = _settings()
    ver = int(settings.get("spec_version") or 1)
    facts_store.put(conn, ai_read.fact_key(files[0]), {"ok": True, "items": []}, model="m", spec_version=ver)
    facts_store.put(conn, ai_read.fact_key(files[1]), {"ok": False, "items": []}, model="m", spec_version=ver)
    seen: list = []
    conn.set_trace_callback(seen.append)
    try:
        got = ai_read.unread(conn, files, settings)
    finally:
        conn.set_trace_callback(None)
    asked = [s for s in seen if "inbox_facts" in s]
    assert len(asked) == 1, asked
    assert got == {"drawing": 1, "old": 0, "failed": 1, "todo": 10}, got


# ======================================================================= 原先没有用例走到的几支（复核行覆盖）

@pytest.mark.parametrize("body, said", [
    (_body("封胶").replace("客户：所有客户\n", "客户：所有客户\n随便写一句\n"), "第 5 行不是「名字：值」的写法"),
    (_body("封胶").replace("处理：不算缺\n", "处理：不算缺\n处理：算缺\n"), "第 4 行又写了一次「处理」（第 3 行写过）"),
    (_body("封胶", customer="所有客户、某某门窗"), "第 4 行「客户」里既写了所有客户又写了客户名"),
    (_body("封胶").replace("条件：无\n", "条件：无\n条件：加工是中空\n"), "第 5 行「条件」写着不限条件，另一行又写了条件"),
])
def test_four_more_broken_bodies_name_the_line(body, said):
    rule, bad = policy.parse_body(body, settings=_settings())
    assert rule is None and bad == [said], bad


def test_opposite_rules_for_customers_that_never_meet_are_not_a_contradiction():
    pending = [_page(2, _body("封胶", "算缺", customer="某某门窗"), status="pending")]
    assert policy.review_conflicts(pending, [_page(1, _body("封胶", customer="别家门窗"))],
                                   settings=_settings()) == []
    got = policy.review_conflicts(pending, [_page(1, _body("封胶", customer="某某门窗、别家门窗"))],
                                  settings=_settings())
    assert [c.kind for c in got] == ["矛盾"]


def test_the_trial_says_when_the_condition_item_is_off_the_options():
    items = _resolve(_evs(Evidence("process", "中空", scope="6+12A+6", lines=3)))
    _by(items)["process"].values = ("奇怪",)
    rule, _bad = policy.parse_body(_body("封胶", cond="加工是中空"), settings=_settings())
    assert policy.trial(rule, items, ["某某门窗"], _settings()) == (False, "「加工」写的「奇怪」对不上问卷选项")


def test_the_trial_says_when_no_other_listed_order_is_missing_the_item():
    rule, _bad = policy.parse_body(_body("封胶", cond="加工是中空"), settings=_settings())
    mine = _resolve(_evs(Evidence("process", "中空", scope="6+12A+6", lines=3)))
    other = _resolve(_evs(Evidence("process", "中空", scope="6+12A+6", lines=3), Evidence("sealant", "黑色")))
    assert _by(other)["sealant"].status not in ("missing", "partial")
    lines = policy.trial_lines(rule, (mine, ["某某门窗"]), [(other, ["别家门窗"])], _settings())
    assert lines == ["这一单套得上", "这次核对过的另外 1 单里，「封胶」没有一单是没收到或没收齐"], lines


def test_a_rule_proposed_from_two_orders_names_both(tmp_path, monkeypatch):
    from bll import company
    from bll.knowledge import store

    monkeypatch.setattr(company, "load_company_config", lambda: {"inbox": {"rules_enabled": True}})
    conn = new_db(tmp_path)
    a = add_order(conn, contract_no="JX261004011", customer="某某门窗")
    b = add_order(conn, contract_no="JX261004012", customer="某某门窗")
    rule, _bad = policy.parse_body(_body("封胶", cond="加工是中空", why="本厂中空一律黑色结构胶"),
                                   settings=_settings())
    page = policy.make_page(rule, updated_by=_WHO, order="JX261004011")
    ok, said = store.add_page(conn, page, updated_by=_WHO, order_id=a)
    assert ok, said
    for oid in (a, b):
        answers.waive(conn, oid, "sealant", "本厂中空一律黑色结构胶", label="封胶", actor="czlq@PC", rule_id=page.db_id)
    said = answers.proposed_said(conn, [page])
    assert said == (f"「{page.title}」是从 JX261004011、JX261004012 这几单交的；"
                    "JX261004011 的「封胶」还标着这一单不算缺；JX261004012 的「封胶」还标着这一单不算缺。"), said


def test_the_import_preview_names_the_other_rule_three_ways_and_skips_a_pair_the_program_found():
    from bll.knowledge import conflicts, migrate_rules

    mine = Page(slug="new-rule", title="新交的那一条", body="正文。", id="new:1", kind="rule", status="pending")
    mine.db_id = -1
    shipped = Page(slug="fmt-x", title="随包的那一条", body="正文。", id="shipped:rules/fmt-x", kind="rule",
                   status="confirmed", source="shipped")
    seven = Page(slug="r7", title="库里待确认的", body="正文。", id="db:7", kind="rule", status="pending")
    seven.db_id = 7
    five = Page(slug="new-rule-2", title="新交的那一条", body="正文。", id="db:5", kind="rule", status="pending")
    five.db_id = 5
    preview = migrate_rules.Preview(items=[migrate_rules.PreviewItem(page=mine, slug="new-rule", versions=[five])],
                                    ai_pending=[seven, five, mine], ai_existing=[shipped])
    report = conflicts.Report(ok=True, checked=["new:1"], conflicts=[
        conflicts.Conflict("new:1", "shipped:rules/fmt-x", "矛盾", "说反了"),
        conflicts.Conflict("db:7", "new:1", "重复", "说的是同一件事"),
        conflicts.Conflict("new:1", "db:5", "矛盾", "程序已经查出这一对")])
    migrate_rules.apply_ai(preview, report)
    assert preview.items[0].ai == [("矛盾", "「随包的那一条」（随程序发）", "说反了"),
                                   ("重复", "「库里待确认的」#7（待确认）", "说的是同一件事")]
    assert preview.ai_note == "AI 按意思查了这 1 条要交的规则：2 处和别的规则冲突（AI 看出来的，需人工核实）。"
