"""收件规则的判定内核（2026-10-04 用户拍板，`bll/inbox/policy.py`）。

纯 bll：句式解析、判定（只改「算不算缺」）、几道闸、读库、开关、程序查冲突。库一律是 `tmp_path` 里的临时 SQLite
（`tests/inbox_builders.py`），零模型、零联网。原型那几单的数字（研究阶段 probe_policy_sim.py 跑出来的）在这里复跑：
常见中空单缺 7 → 0、钢化单片单缺 5 → 2、夹层单缺 8 → 3，套规则前后每一项的状态与值逐字相同。
"""

from __future__ import annotations

import pytest

from bll.inbox import answers as answers_mod
from bll.inbox import checklist, evidence, policy, service
from bll.inbox.checklist import (CONFLICT, INFERRED, MISSING, NOT_NEEDED, PARTIAL, RECEIVED, Evidence,
                                 ItemResult, ItemSpec)
from bll.inbox.config import inbox_settings
from bll.knowledge.model import INBOX_SENTINEL, Page, is_inbox_rule
from tests.inbox_builders import add_contract, add_file, add_material, add_order, item, new_db, legacy_checklist
from tests.rules_fixtures import insert_rule

_WHO = "张浩雨（czzhy）"


@pytest.fixture(autouse=True)
def _old_checklist(monkeypatch):
    """规则这台机器照 2026-10-14 之前那份清单测（加工选项都必答、没有「重要」），见 `inbox_builders.legacy_checklist`。"""
    legacy_checklist(monkeypatch)


@pytest.fixture(autouse=True)
def _fresh_policy_cache():
    """进程里那份「上一次读成的」兜底副本按库分、跨用例会留着：每条用例从空的开始。"""
    policy.reset_cache()
    yield
    policy.reset_cache()


def _settings(cfg=None):
    return inbox_settings(cfg or {})


def _body(item_text, action="不算缺", customer="所有客户", cond="无", why="本厂习惯，单据上一般不写"):
    return (f"{policy.HEADER}\n项：{item_text}\n处理：{action}\n客户：{customer}\n条件：{cond}\n理由：{why}")


def _rule(item_text, action="不算缺", customer="所有客户", cond="无", why="本厂习惯", settings=None):
    rule, bad = policy.parse_body(_body(item_text, action, customer, cond, why), settings=settings or _settings())
    assert rule is not None, bad
    return rule


def _page(pid, body, *, status="confirmed", feature="inbox", owner="", title="", updated_at="2026-10-04 09:00:00"):
    return Page(slug=f"inbox-{pid}", title=title or f"规则{pid}", body=body, id=f"db:{pid}", db_id=pid,
                feature=feature, kind="rule", status=status, owner=owner, match_terms=(INBOX_SENTINEL,),
                updated_at=updated_at, updated_by=_WHO)


def _policy(*pages, settings=None):
    return policy.build(list(pages), settings=settings or _settings())


def _resolve(evs, answers=None, settings=None):
    settings = settings or _settings()
    return checklist.resolve(checklist.load_specs(settings), evs, answers or {}, settings["synonyms"],
                             settings["negations"])


def _by(items):
    return {r.spec.key: r for r in items}


def _apply(items, pol=None, names=(), answers=None, settings=None):
    return policy.apply(items, pol, names, answers or {}, settings or _settings())


def _snapshot(items):
    return [(r.spec.key, r.status, r.value) for r in items]


def _insert_rule(conn, body, *, status="confirmed", feature="inbox", owner="", kind="rule", title="收件规则",
                 terms=INBOX_SENTINEL, slug=None, updated_at="2026-10-04 09:00:00"):
    """2026-10-09 起收件规则在规则中心（`tests/rules_fixtures.insert_rule`）；不是规则的那一类照旧写 knowledge_pages。"""
    if kind == "rule":
        return insert_rule(conn, body, status=status, feature=feature, owner=owner, title=title, slug=slug,
                           updated_at=updated_at, who=_WHO)
    cur = conn.execute(
        "INSERT INTO knowledge_pages(slug, owner, feature, kind, title, body, status, match_terms, updated_at,"
        " updated_by) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (slug or f"inbox-{title}", owner, feature, kind, title, body, status, terms, updated_at, _WHO))
    conn.commit()
    return int(cur.lastrowid)


# ======================================================================= 句式

def test_three_actions_customers_and_conditions_parse():
    a = _rule("胶深（结构胶+铝隔条）（seal_depth）", "不算缺", "所有客户", "加工是中空、夹层中空")
    assert (a.item, a.action, a.customers, a.conds) == (
        "seal_depth", policy.EXCUSE, (), (("process", ("中空", "夹层中空")),))
    b = _rule("胶膜类别", "没收齐不算缺")
    assert (b.item, b.action) == ("film_type", policy.PARTIAL_OK)
    c = _rule("invoice_info", "算缺", "某某幕墙、某某门窗", "加工是夹层；运输是客户自提")
    assert c.action == policy.REQUIRE and c.customers == ("某某幕墙", "某某门窗")
    assert c.conds == (("process", ("夹层",)), ("transport", ("客户自提",)))
    # 同义词要整格对上才认：「夹胶」是随包模板里「夹层」的写法
    assert _rule("封胶", cond="加工是夹胶").conds == (("process", ("夹层",)),)


def test_format_and_parse_round_trip_stays_word_for_word():
    settings = _settings()
    rules = [
        policy.InboxRule(item="sealant", action=policy.EXCUSE, conds=(("process", ("中空", "夹层中空")),),
                         reason="本厂一律黑色结构胶"),
        policy.InboxRule(item="invoice_info", action=policy.REQUIRE, customers=("某某幕墙", "某某门窗"),
                         reason="每单要开票\n第二行理由：照样算理由"),
        policy.InboxRule(item="film_type", action=policy.PARTIAL_OK,
                         conds=(("process", ("夹层",)), ("shape", ("否",)))),
    ]
    for rule in rules:
        text = policy.format_body(rule, settings=settings)
        back, bad = policy.parse_body(text, settings=settings)
        assert not bad, bad
        assert (back.item, back.action, back.customers, back.conds, back.reason) == (
            rule.item, rule.action, rule.customers, rule.conds, rule.reason)
        assert policy.format_body(back, settings=settings) == text
    assert policy.title_for(rules[0], settings=settings) == "收件：封胶不算缺（加工是中空、夹层中空）"
    assert policy.title_for(policy.InboxRule(item="rebate", action=policy.EXCUSE), settings=settings) \
        == "收件：是否有返利不算缺"
    assert policy.readout(rules[0], settings=settings) == "项 封胶｜不算缺｜所有客户｜加工是中空、夹层中空"
    # 手写骨架自己是一条写了一半的规则：解析得出问题、不会被当成规则存进去
    assert policy.parse_body(policy.skeleton(), settings=settings)[0] is None


@pytest.mark.parametrize("body, said", [
    ("规则\n项：封胶\n处理：不算缺\n客户：所有客户\n条件：无\n理由：x", "第 1 行不是以「收件规则」开头"),
    (_body("胶深"), "第 2 行「项」写的是「胶深」，收件清单里没有这一项"),
    (_body("封胶", action="无所谓"), "第 3 行「处理」写的是「无所谓」"),
    (_body("封胶", cond="加工是中空玻璃窗"), "第 5 行「条件」里「加工」的「中空玻璃窗」对不上问卷选项"),
    (_body("封胶").replace("理由：", "备注：本厂\n理由："), "第 6 行的「备注」不是收件规则里的一格"),
    # 评审第 6 条：理由后面又写了「客户：」想收窄范围——原先被当成理由吞掉，规则照旧管所有客户
    (_body("封胶") + "\n客户：某某门窗", "第 7 行「客户」写在了「理由」后面"),
    (_body("封胶") + "\n条 件：加工是中空", "第 7 行「条件」写在了「理由」后面"),
    (_body("封胶").replace("客户：所有客户\n", ""), "少了「客户」那一行"),
    (_body("封胶", cond="加工是中空") + "\n", ""),     # 对照：写对了的不报
])
def test_broken_bodies_name_the_line(body, said):
    rule, bad = policy.parse_body(body, settings=_settings())
    if not said:
        assert rule is not None and not bad
        return
    assert rule is None
    assert any(said in b for b in bad), bad


def test_conditions_match_the_longest_known_choice_name_not_the_first_shi():
    """「是否异形是否」按第一个「是」切就成了「是否异形」→「否异形是否」；按已知题名最长前缀切才对。"""
    assert _rule("封胶", cond="是否异形是否").conds == (("shape", ("否",)),)
    assert _rule("封胶", cond="是否异形是是（附图纸）").conds == (("shape", ("是（附图纸）",)),)
    assert _rule("封胶", cond="钻铣 / 加工中心是否").conds == (("cnc", ("否",)),)
    assert _rule("封胶", cond="是否均质是是").conds == (("heat_soak", ("是",)),)


def test_conditions_take_single_choice_items_only_and_never_the_item_itself():
    for cond, said in (("膜系、膜面是双银", "不是单选题"), ("封胶是黑色结构胶", "用的是这一项自己"),
                       ("加工是", "后面没写选项"), ("颜色是黑", "认不出是哪一项"),
                       ("加工是中空；加工是夹层", "写了两次")):
        rule, bad = policy.parse_body(_body("封胶", cond=cond), settings=_settings())
        assert rule is None and any(said in b for b in bad), (cond, bad)


def test_condition_options_come_from_the_shipped_template_only():
    """评审第 14 条：一台电脑在数据盘上加的同义词只在那一台套得上，条件只认随程序发的那份。"""
    mine = _settings({"synonyms": {"process": {"中空": ["中空", "中空玻璃", "双玻"]}}})
    rule, bad = policy.parse_body(_body("封胶", cond="加工是双玻"), settings=mine)
    assert rule is None and any("「双玻」对不上问卷选项" in b for b in bad)


def test_names_resolve_the_same_on_every_machine():
    """规则存在公司库里、每台机器都读：只写名字时只认随包模板里的名字，写进正文的也是模板里的名字
    ——某台电脑在数据盘上把「封胶」改叫「密封胶」，照它写，别的机器就认不出。"""
    renamed = _settings({"items": {"sealant": {"label": "密封胶"}}})
    rule, bad = policy.parse_body(_body("密封胶"), settings=renamed)
    assert rule is None and any("收件清单里没有这一项" in b for b in bad)
    assert _rule("封胶", settings=renamed).item == "sealant"
    assert _rule("密封胶（sealant）", settings=renamed).item == "sealant"
    text = policy.format_body(_rule("封胶", settings=renamed), settings=renamed)
    assert "项：封胶（sealant）" in text
    # 这台电脑的清单上压根没有这一项：说清是这台电脑
    specs = [s for s in checklist.load_specs(_settings()) if s.key != "sealant"]
    rule, bad = policy.parse_body(_body("封胶"), specs=specs, settings=_settings())
    assert rule is None and any("这台电脑的收件清单里没有这一项" in b for b in bad)


def test_inbox_rule_is_recognised_by_any_of_its_three_marks():
    from bll.knowledge.model import FEATURE_ZH, FEATURES, validate_keys

    assert "inbox" in FEATURES and FEATURE_ZH["inbox"] == "收件核对"
    page = policy.make_page(_rule("封胶"), settings=_settings())
    assert validate_keys(page) == []
    base = dict(slug="x", title="x", kind="rule", feature="format", body="写法规矩")
    assert is_inbox_rule(Page(**{**base, "feature": "inbox"}))
    assert is_inbox_rule(Page(**{**base, "feature": "any", "body": "\n  收件规则（…）\n项：封胶"}))
    assert is_inbox_rule(Page(**{**base, "match_terms": (INBOX_SENTINEL,)}))
    assert not is_inbox_rule(Page(**{**base, "feature": "inbox", "kind": "doc"}))
    assert not is_inbox_rule(Page(**base))


def test_item_key_and_name_must_agree():
    rule, bad = policy.parse_body(_body("封胶（seal_depth）"), settings=_settings())
    assert rule is None and any("和键「seal_depth」" in b for b in bad)
    assert _rule("（sealant）").item == "sealant"
    assert _rule("sealant").item == "sealant"


# ======================================================================= 原型那几单

_PROTO_RULES = [
    ("是否有返利", "不算缺", "所有客户", "无"),
    # 是否异形 / 钻铣 / 飞边是控制项：全公司放宽必须带条件或客户（评审第 13 条），原型里不带的写法这里存不进去
    ("是否异形", "不算缺", "所有客户", "加工是钢化单片、中空、夹层"),
    ("钻铣 / 加工中心", "不算缺", "所有客户", "加工是钢化单片、中空、夹层"),
    ("飞边", "不算缺", "所有客户", "加工是中空、夹层"),
    ("封胶", "不算缺", "所有客户", "加工是中空、夹层中空"),
    ("胶深（结构胶+铝隔条）", "不算缺", "所有客户", "无"),
    ("胶膜类别", "没收齐不算缺", "所有客户", "无"),
    ("胶膜颜色", "不算缺", "所有客户", "无"),
    ("业务员姓名", "不算缺", "某某门窗", "无"),
    ("客户开票信息", "算缺", "某某幕墙", "无"),
    ("加工", "没收齐不算缺", "所有客户", "无"),
]


def _proto_policy():
    pages = [_page(i + 1, _body(*spec)) for i, spec in enumerate(_PROTO_RULES)]
    pol = _policy(*pages)
    assert not pol.notes, pol.notes
    assert len(pol.rules) == len(_PROTO_RULES)
    return pol


def _order_a(tmp_path):
    conn = new_db(tmp_path / "a")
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


def _order_b(tmp_path):
    conn = new_db(tmp_path / "b")
    oid = add_order(conn, contract_no="JX261001002", customer="某某装饰", project="店面")
    cf = add_file(conn, oid, "合同.xls", doc_kind="contract")
    mf = add_file(conn, oid, "料单.xls", doc_kind="material_list")
    add_contract(conn, oid, cf, customer="某某装饰", order_date="2026.10.2",
                 requirements="1、精磨四边\n2、不打钢化标\n3、木箱\n4、自提")
    add_material(conn, oid, mf, [("10钢", 1200, 2400)], project="店面")
    return conn, oid


def _order_c(tmp_path):
    conn = new_db(tmp_path / "c")
    oid = add_order(conn, contract_no="JX261001003", customer="某某幕墙", project="大厦")
    cf = add_file(conn, oid, "合同.xls", doc_kind="contract")
    mf = add_file(conn, oid, "料单.xls", doc_kind="material_list")
    add_contract(conn, oid, cf, customer="某某幕墙", order_date="2026.10.3",
                 requirements="1、精磨四边\n2、钢化打3C标\n3、铁架裸片运至工地")
    add_material(conn, oid, mf, [("8钢+1.52PVB+8钢", 1200, 2400)], project="大厦")
    return conn, oid


def _evaluate_with(conn, oid, pol, settings=None):
    settings = settings or _settings()
    res = service.evaluate(conn, oid, model_evidence=[], settings=settings, plant={}, rules=policy.Policy())
    # evaluate 自己已经套过这一单的人工判断（第 7 步接上的）：先退回照清单，「之前」才是没套过的样子
    policy.apply(res.items, None, (), {}, settings)
    before = _snapshot(res.items)
    missing_before = [r.spec.label for r in res.items if r.counts_as_missing]
    data = evidence.load(conn, oid)
    names = policy.customer_names(data, res.items, conn=conn)
    notes = policy.apply(res.items, pol, names, answers_mod.load(conn, oid), settings)
    assert _snapshot(res.items) == before, "收件规则改了某一项的状态或值"
    return res, missing_before, notes


@pytest.mark.parametrize("make, before, after, excused", [
    (_order_a, ["业务员姓名", "是否有返利", "是否异形", "钻铣 / 加工中心", "飞边", "封胶", "胶深（结构胶+铝隔条）"],
     [], 7),
    (_order_b, ["业务员姓名", "联系人电话", "是否有返利", "是否异形", "钻铣 / 加工中心"],
     ["业务员姓名", "联系人电话"], 3),
    (_order_c, ["业务员姓名", "联系人电话", "是否有返利", "是否异形", "钻铣 / 加工中心", "飞边", "胶膜颜色", "胶膜类别"],
     ["业务员姓名", "联系人电话", "客户开票信息"], 6),
])
def test_prototype_orders_come_out_with_the_same_numbers(tmp_path, make, before, after, excused):
    conn, oid = make(tmp_path)
    res, missing_before, notes = _evaluate_with(conn, oid, _proto_policy())
    assert missing_before == before
    assert [r.spec.label for r in res.items if r.counts_as_missing] == after
    t = checklist.tally(res.items)
    assert t.missing == len(after) and t.excused_rule == excused and t.excused_manual == 0
    assert not notes
    for r in res.items:
        if r.excused_kind == "rule":
            assert r.rule_ids and r.excused_by.startswith("按规则「")
            assert any(line.startswith("不算缺：按规则「") for line in r.rule_notes)


def test_tightening_rule_names_its_source_in_the_hover(tmp_path):
    conn, oid = _order_c(tmp_path)
    res, _before, _notes = _evaluate_with(conn, oid, _proto_policy())
    inv = item(res, "invoice_info")
    assert inv.counts_as_missing and inv.required is True and inv.excused_kind == ""
    assert any(line.startswith("算缺：按规则「规则10」（编号 10，张浩雨（czzhy） 2026-10-04 确认）") for line in inv.rule_notes)


def test_switch_off_changes_nothing_but_the_order_level_waive_still_works(tmp_path):
    conn, oid = _order_a(tmp_path)
    for i, spec in enumerate(_PROTO_RULES):
        _insert_rule(conn, _body(*spec), title=f"规则{i}")
    off = policy.load(conn, switch=False)
    assert (off.rules, off.pending, off.notes, off.version, off.enabled) == ([], [], [], "", False)
    plain, before, notes = _evaluate_with(conn, oid, off)
    assert [r.spec.label for r in plain.items if r.counts_as_missing] == before and not notes
    assert all(r.required is None and not r.excused_kind and not r.rule_notes for r in plain.items)
    # 「这一单不算缺」存在每一单自己那里，不受开关管
    answers_mod._write(conn, oid, "rebate", {"mode": policy.WAIVE, "value": "", "why": "另谈"},
                       label="是否有返利", actor="czlq@PC")
    res, before, _notes = _evaluate_with(conn, oid, off)
    assert "是否有返利" in before
    still = [r.spec.label for r in res.items if r.counts_as_missing]
    assert still == [x for x in before if x != "是否有返利"]
    rebate = item(res, "rebate")
    assert rebate.excused_kind == "manual" and rebate.excused_by == "人工（czlq）"
    assert checklist.tally(res.items).excused_manual == 1
    # 开关打开、读到那几条规则：照原型那样全放宽
    on = policy.load(conn, switch=True)
    assert len(on.rules) == len(_PROTO_RULES) and on.version
    res2, _b, _n = _evaluate_with(conn, oid, on)
    assert not [r for r in res2.items if r.counts_as_missing]


def test_switch_reads_the_company_profile_and_is_on_unless_written_off(jx_company):
    # 2026-10-14 用户拍板 1.0 起缺省开：没这一段、没这一格都算开，只有写明关才关
    assert policy.switch_on() is True                        # 锦绣前程那份资料里没有 inbox 这一段
    assert policy.switch_on({"inbox": {"rules_enabled": True}}) is True
    for still_on in ({"inbox": {}}, {"inbox": True}, {}, {"inbox": {"rules_enabled": "true"}},
                     {"inbox": {"rules_enabled": 1}}, {"inbox": {"rules_enabled": None}}):
        assert policy.switch_on(still_on) is True, still_on
    for off in (False, "false", "FALSE", " no ", "off", "0", 0, "关", "否"):
        assert policy.switch_on({"inbox": {"rules_enabled": off}}) is False, off


def test_switch_template_default_is_on(monkeypatch):
    from bll import company

    monkeypatch.setattr(company, "load_company_config", lambda: {})
    assert policy.switch_on() is True

    def broken():
        raise OSError("读不出")

    monkeypatch.setattr(company, "load_company_config", broken)
    assert policy.switch_on() is True                        # 读不出本厂资料按缺省（开）
    from bll.config import load_template_yaml

    assert load_template_yaml("company")["inbox"]["rules_enabled"] is True


# ======================================================================= 判定口径

def _sealant_missing_evs(*process):
    out = [Evidence("customer", "某某门窗"), Evidence("product_detail", "料单 3 行"),
           Evidence("sizes", "3 行都有宽高", aspect="rows")]
    for value, scope, lines in process:
        out.append(Evidence("process", value, scope=scope, lines=lines))
    return out


def test_mixed_order_looks_only_at_the_groups_that_trigger_the_item():
    """评审第 2 条：中空 60 行 + 钢化单片 15 行，封胶只是因为中空那几行才问的——「加工是中空」要套得上；
    中空 + 夹层中空两种都触发封胶，「加工是中空」就套不上。"""
    pol = _policy(_page(1, _body("封胶", cond="加工是中空")))
    items = _resolve(_sealant_missing_evs(("中空", "6+12A+6", 60), ("钢化单片", "8钢", 15)))
    assert _by(items)["sealant"].status == MISSING
    _apply(items, pol, ["某某门窗"])
    assert _by(items)["sealant"].excused_kind == "rule" and not _by(items)["sealant"].counts_as_missing
    both = _resolve(_sealant_missing_evs(("中空", "6+12A+6", 60), ("夹层中空", "6+1.52PVB+6+12A+6", 5)))
    _apply(both, pol, ["某某门窗"])
    assert _by(both)["sealant"].counts_as_missing and _by(both)["sealant"].excused_kind == ""
    # 条件里的控制项不是这一项的 when 时，每一组都要在条件里：混单上「是否有返利不算缺（加工是中空）」不套
    pol2 = _policy(_page(2, _body("是否有返利", cond="加工是中空")))
    mixed = _resolve(_sealant_missing_evs(("中空", "6+12A+6", 60), ("钢化单片", "8钢", 15)))
    _apply(mixed, pol2, ["某某门窗"])
    assert _by(mixed)["rebate"].counts_as_missing


def test_partially_read_control_item_uses_the_groups_that_were_read():
    """评审第 1 条：料单里一行没写配置，「加工」没收齐——按已读出的几组判条件，悬停说一句。"""
    evs = _sealant_missing_evs(("中空", "6+12A+6", 2))
    evs.append(Evidence("process", "读不出：空", partial="1 行没写玻璃配置", scope="（没写配置）", lines=1))
    items = _resolve(evs)
    assert _by(items)["process"].status == PARTIAL and _by(items)["sealant"].status == MISSING
    pol = _policy(_page(1, _body("封胶", cond="加工是中空")), _page(2, _body("加工", "没收齐不算缺")))
    _apply(items, pol, ["某某门窗"])
    sealant, process = _by(items)["sealant"], _by(items)["process"]
    assert sealant.excused_kind == "rule"
    assert any("「加工」没收齐：1 行没写玻璃配置，按读出的几组算" in x for x in sealant.rule_notes)
    assert process.excused_kind == "rule" and process.partial_ok and process.required is None


@pytest.mark.parametrize("transport_evs, answers, waiting", [
    ([Evidence("transport", "我司送货（附位置）", kind=INFERRED, fallback=True, rule="原文提到「运至」")], {}, True),
    ([Evidence("transport", "客户自提", source="合同"), Evidence("transport", "我司送货", source="料单")], {}, True),
    ([], {"transport": {"mode": "fill", "value": "货拉拉", "by": "a@pc"}}, True),       # 对不上问卷选项
    ([], {}, True),                                                                    # 没收到
])
def test_unsettled_control_item_means_wait_not_relax(transport_evs, answers, waiting):
    pol = _policy(_page(1, _body("包装", cond="运输是客户自提")))
    items = _resolve(_sealant_missing_evs() + transport_evs, answers)
    assert _by(items)["packaging"].status == MISSING
    _apply(items, pol, ["某某门窗"], answers)
    pack = _by(items)["packaging"]
    assert pack.counts_as_missing and pack.excused_kind == ""
    assert pack.waiting_rules == ((1, "规则1", "运输"),)
    assert "规则「规则1」要等「运输」定下来" in pack.rule_notes


def test_not_needed_control_item_means_the_condition_is_false():
    pol = _policy(_page(1, _body("包装", cond="马克是打CCC")))
    items = _resolve(_sealant_missing_evs(("普通单片", "6白", 3)))
    assert _by(items)["mark"].status == NOT_NEEDED
    _apply(items, pol, ["某某门窗"])
    pack = _by(items)["packaging"]
    assert pack.counts_as_missing and not pack.waiting_rules and not pack.rule_notes


def test_more_specific_rule_wins_and_customer_beats_conditions():
    pol = _policy(_page(1, _body("封胶", "算缺")),
                  _page(2, _body("封胶", "不算缺", cond="加工是中空")),
                  _page(3, _body("封胶", "算缺", customer="某某门窗")))
    evs = _sealant_missing_evs(("中空", "6+12A+6", 2))
    mine = _resolve(evs)
    _apply(mine, pol, ["某某门窗"])
    assert _by(mine)["sealant"].counts_as_missing and _by(mine)["sealant"].rule_ids == (3,)
    other = _resolve(evs)
    _apply(other, pol, ["别家门窗"])
    assert _by(other)["sealant"].excused_kind == "rule" and _by(other)["sealant"].rule_ids == (2,)


def test_same_tier_saying_opposite_things_counts_as_missing():
    """评审第 5 条：同一档说法相反，两条都不用就等于可不填的开票信息少报一项——按「算缺」判，说明组点名。"""
    pol = _policy(_page(1, _body("封胶", "不算缺"), title="甲"), _page(2, _body("封胶", "算缺"), title="乙"),
                  _page(3, _body("客户开票信息", "不算缺"), title="丙"), _page(4, _body("客户开票信息", "算缺"), title="丁"))
    items = _resolve(_sealant_missing_evs(("中空", "6+12A+6", 2)))
    notes = _apply(items, pol, ["某某门窗"])
    assert _by(items)["sealant"].counts_as_missing and _by(items)["sealant"].excused_kind == ""
    inv = _by(items)["invoice_info"]
    assert not inv.spec.required and inv.counts_as_missing and inv.required is True
    assert "「封胶」有两条收件规则说法不一样（「甲」不算缺、「乙」算缺），按算缺判" in notes
    assert any("「客户开票信息」有两条收件规则说法不一样" in n for n in notes)


def test_unknown_more_specific_rule_keeps_the_broader_excuse_from_standing_in():
    """更具体的那条还「先不知道」、而它可能判算缺：不拿宽的「不算缺」顶上，宁可多报一项缺。"""
    inferred = [Evidence("transport", "我司送货（附位置）", kind=INFERRED, fallback=True, rule="原文提到「运至」")]
    veto = _policy(_page(1, _body("包装", "不算缺")), _page(2, _body("包装", "算缺", cond="运输是客户自提")))
    items = _resolve(_sealant_missing_evs() + inferred)
    _apply(items, veto, ["某某门窗"])
    assert _by(items)["packaging"].counts_as_missing and _by(items)["packaging"].waiting_rules
    # 更具体的那条不管成不成立结论都一样（也是不算缺）：宽的那条照用
    same = _policy(_page(1, _body("包装", "不算缺")), _page(2, _body("包装", "不算缺", cond="运输是客户自提")))
    items = _resolve(_sealant_missing_evs() + inferred)
    _apply(items, same, ["某某门窗"])
    assert _by(items)["packaging"].excused_kind == "rule" and _by(items)["packaging"].rule_ids == (1,)


def test_partial_ok_says_nothing_about_an_item_that_is_entirely_missing():
    pol = _policy(_page(1, _body("胶膜类别", "没收齐不算缺")))
    missing = _resolve(_sealant_missing_evs(("夹层", "8+1.52PVB+8", 1)))
    _apply(missing, pol, ["某某门窗"])
    film = _by(missing)["film_type"]
    assert film.status == MISSING and film.counts_as_missing
    assert film.excused_kind == "" and not film.rule_ids and not film.rule_notes
    assert checklist.tally(missing).excused_rule == 0
    half = _resolve(_sealant_missing_evs(("夹层", "8+1.52PVB+8", 1))
                    + [Evidence("film_type", "PVB", partial="国产还是进口没写", aspect="type")])
    _apply(half, pol, ["某某门窗"])
    assert _by(half)["film_type"].status == PARTIAL and not _by(half)["film_type"].counts_as_missing


def test_rules_and_manual_never_touch_inferred_items(tmp_path):
    """可推断是「原文提到了」：放过它会把该追的图纸、送货地址一起藏掉。评审那一单：原文写「部分异形，详见附图；
    门夹孔；…运至…」，确认了三条「不算缺」之后，这三项照旧是可推断、等人点确认。"""
    conn = new_db(tmp_path)
    oid = add_order(conn, customer="某某门窗")
    cf = add_file(conn, oid, "合同.xls", doc_kind="contract")
    add_contract(conn, oid, cf, customer="某某门窗", requirements="部分异形，详见附图；门夹孔；铁架裸片运至工地")
    add_material(conn, oid, add_file(conn, oid, "料单.xls", doc_kind="material_list"), [("10钢", 1200, 2400)])
    pol = _policy(_page(1, _body("是否异形", customer="某某门窗")), _page(2, _body("钻铣 / 加工中心", customer="某某门窗")),
                  _page(3, _body("运输", customer="某某门窗")))
    base = service.evaluate(conn, oid, model_evidence=[], settings=_settings(), plant={})
    inferred_before = checklist.tally(base.items).inferred
    waive = {k: {"mode": policy.WAIVE, "by": "czlq@PC"} for k in ("shape", "cnc", "transport")}
    res, _before, _notes = _evaluate_with(conn, oid, pol)
    policy.apply(res.items, pol, ["某某门窗"], waive, _settings())
    for key in ("shape", "cnc", "transport"):
        r = item(res, key)
        assert r.status == INFERRED and r.required is None and r.excused_kind == "" and not r.excusable
    assert checklist.tally(res.items).inferred == inferred_before


# ======================================================================= 客户

def test_customers_match_exactly_through_aliases_and_say_near_misses(tmp_path):
    conn = new_db(tmp_path)
    conn.execute("INSERT INTO customers(name, aliases_json) VALUES(?, ?)", ("山东冠鲁玻璃有限公司", '["冠鲁"]'))
    conn.commit()
    oid = add_order(conn, customer="冠鲁")
    data = evidence.load(conn, oid)
    names = policy.customer_names(data)
    assert "冠鲁" in names and "山东冠鲁玻璃有限公司" in names
    pol = _policy(_page(1, _body("封胶", customer="山东冠鲁玻璃有限公司")))
    items = _resolve(_sealant_missing_evs(("中空", "6+12A+6", 2)))
    _apply(items, pol, names)
    assert _by(items)["sealant"].excused_kind == "rule"
    # 「冠鲁达门窗」不命中「冠鲁」：不认包含，但悬停说一句为什么没套上（评审第 4 条）
    near = _policy(_page(2, _body("封胶", customer="冠鲁")))
    items = _resolve(_sealant_missing_evs(("中空", "6+12A+6", 2)))
    _apply(items, near, ["冠鲁达门窗"])
    sealant = _by(items)["sealant"]
    assert sealant.counts_as_missing
    assert "规则「规则2」只管「冠鲁」，这一单客户写的是「冠鲁达门窗」" in sealant.rule_notes


def test_settled_customer_item_and_its_aliases_count_too(tmp_path):
    """订单行上没写客户，合同需方写着全称、客户资料里登记了简称：按简称写的规则照样套得上。"""
    conn = new_db(tmp_path)
    conn.execute("INSERT INTO customers(name, aliases_json) VALUES(?, ?)", ("某某门窗有限公司", '["某门窗"]'))
    conn.commit()
    oid = add_order(conn, customer="")
    add_contract(conn, oid, add_file(conn, oid, "合同.xls", doc_kind="contract"), customer="某某门窗有限公司")
    res = service.evaluate(conn, oid, model_evidence=[], settings=_settings(), plant={})
    assert item(res, "customer").status == RECEIVED
    names = policy.customer_names(evidence.load(conn, oid), res.items, conn=conn)
    assert "某门窗" in names and "某某门窗有限公司" in names
    assert "某门窗" not in policy.customer_names(evidence.load(conn, oid), res.items)   # 不给库就不查别名


# ======================================================================= 闸门

def test_never_items_refuse_excuse_but_allow_partial_ok():
    settings = _settings()
    bad = policy.check_page(policy.make_page(_rule("加工", "没收齐不算缺"), settings=settings), settings=settings)
    assert bad == []
    page = policy.make_page(policy.InboxRule(item="process", action=policy.EXCUSE), settings=settings)
    assert any("「加工」这一项不许放宽，不能写「不算缺」" in b for b in policy.check_page(page, settings=settings))
    ok, why = policy.can_relax("process", checklist.load_specs(settings), settings)
    assert not ok and why == "「加工」这一项不许放宽"
    # 「加工」管着后面 13 项（只数必答、算传递）；数据盘写 never: [] 也挪不出判不得名单
    loose = _settings({"relax": {"never": []}})
    assert "process" in policy.never_keys(loose)
    assert len(policy.dependents(checklist.load_specs(settings), "process")) == 13
    assert len(policy.dependents(checklist.load_specs(settings), "mark")) == 1      # 马克位置可不填，不数


def test_order_level_waive_on_never_items():
    cell = {"mode": policy.WAIVE, "why": "附加行", "by": "czlq@PC", "at": "2026-10-04 10:30:00"}
    missing = _resolve([])
    notes = _apply(missing, None, (), {"process": cell})
    proc = _by(missing)["process"]
    assert proc.counts_as_missing and proc.excused_kind == "" and proc.waived_by == "czlq 2026-10-04 10:30"
    assert "「加工」这一单标的不算缺没用上：「加工」这一项不许放宽" in notes
    evs = [Evidence("process", "中空", scope="6+12A+6", lines=2),
           Evidence("process", "读不出：空", partial="1 行没写玻璃配置", scope="（没写配置）", lines=1)]
    half = _resolve(evs)
    assert _by(half)["process"].excusable is False                 # 还没套过
    _apply(half, None, ())
    assert _by(half)["process"].excusable is True                  # 没收齐那一半判得
    _apply(half, None, (), {"process": cell})
    proc = _by(half)["process"]
    assert proc.excused_kind == "manual" and proc.partial_ok and proc.required is None
    assert "不算缺：这一单人工（czlq 2026-10-04 10:30）：附加行" in proc.rule_notes


def test_drawing_and_control_items_need_a_scope_for_company_wide_excuse():
    """评审第 13 条：「是否异形不算缺（所有客户）」会让写了附图纸却没给图的单全公司都不催。"""
    settings = _settings()
    for item_text, said in (("是否异形", "决定着「异形图纸」问不问"), ("异形图纸", "是图纸"),
                            ("运输", "决定着「送货地址」问不问"), ("马克", "决定着「马克图纸、马克位置」问不问")):
        rule = _rule(item_text)
        problems = policy.check_page(policy.make_page(rule, settings=settings), settings=settings)
        assert any(said in p and "没写客户也没写条件" in p for p in problems), (item_text, problems)
        for scoped in (_rule(item_text, customer="某某门窗"), _rule(item_text, cond="加工是中空")):
            assert policy.check_page(policy.make_page(scoped, settings=settings), settings=settings) == []
    # 「算缺」与「没收齐不算缺」不受这一道管
    assert policy.check_page(policy.make_page(_rule("是否异形", "算缺"), settings=settings), settings=settings) == []


def test_drawing_relax_stops_once_the_parent_says_drawing_attached():
    pol = _policy(_page(1, _body("异形图纸", customer="某某门窗")))
    settled = _resolve(_sealant_missing_evs(("中空", "6+12A+6", 2))
                       + [Evidence("shape", "是（附图纸）", source="合同")])
    assert _by(settled)["shape_drawing"].status == MISSING
    _apply(settled, pol, ["某某门窗"])
    sd = _by(settled)["shape_drawing"]
    assert sd.counts_as_missing and sd.excused_kind == ""
    assert "「是否异形」已经定了是（附图纸），规则「规则1」对「异形图纸」不生效" in sd.rule_notes
    # 这一单的人工判断不受这一道管
    _apply(settled, pol, ["某某门窗"], {"shape_drawing": {"mode": policy.WAIVE, "by": "czlq@PC"}})
    assert _by(settled)["shape_drawing"].excused_kind == "manual"
    # 父项还在两份资料之间打架：规则照用
    clash = _resolve(_sealant_missing_evs(("中空", "6+12A+6", 2))
                     + [Evidence("shape", "是（附图纸）", source="合同"), Evidence("shape", "否", source="料单")])
    assert _by(clash)["shape"].status == CONFLICT and _by(clash)["shape_drawing"].status == MISSING
    _apply(clash, pol, ["某某门窗"])
    assert _by(clash)["shape_drawing"].excused_kind == "rule"


def test_never_and_max_dependents_are_code_constants_the_data_disk_can_only_tighten():
    assert policy.NEVER == ("customer", "project_name", "product_detail", "sizes", "process")
    assert policy.MAX_DEPENDENTS == 3
    assert set(policy.never_keys(_settings({"relax": {"never": []}}))) == set(policy.NEVER)
    assert "edge" in policy.never_keys(_settings({"relax": {"never": ["edge"]}}))
    assert policy.max_dependents(_settings({"relax": {"max_dependents": 99}})) == 3
    assert policy.max_dependents(_settings({"relax": {"max_dependents": 1}})) == 1
    assert policy.max_dependents(_settings({"relax": {"max_dependents": 0}})) == 3
    # 数据盘加严之后，这台电脑上「是否异形」（管 1 项）也不许放宽
    strict = _settings({"relax": {"max_dependents": 1}})
    assert not policy.can_relax("shape", checklist.load_specs(strict), strict)[0]
    assert policy.class_keys(_settings()) == ("process", "transport")


def test_ask_overrides_rules_for_this_order_only():
    pol = _policy(_page(1, _body("是否有返利")))
    items = _resolve(_sealant_missing_evs())
    cell = {"mode": policy.ASK, "by": "czlq@PC", "at": "2026-10-04 11:00:00"}
    _apply(items, pol, ["某某门窗"], {"rebate": cell})
    rebate = _by(items)["rebate"]
    assert rebate.counts_as_missing and rebate.asked_by == "czlq 2026-10-04 11:00" and rebate.required is True
    assert rebate.excused_kind == "" and rebate.rule_ids == (1,) and not rebate.excusable
    assert any(x.startswith("按规则「规则1」本来不算缺") for x in rebate.rule_notes)
    other = _resolve(_sealant_missing_evs())
    _apply(other, pol, ["某某门窗"])
    assert _by(other)["rebate"].excused_kind == "rule"


def test_waive_on_a_received_item_is_kept_visible():
    """评审第 16 条：标过不算缺之后来了原文，这一项照常显示已收到；那一格还在就在悬停里写出来。"""
    items = _resolve([Evidence("rebate", "否", source="合同")])
    _apply(items, None, (), {"rebate": {"mode": policy.WAIVE, "why": "另谈", "by": "czlq@PC",
                                        "at": "2026-10-01 09:00:00"}})
    rebate = _by(items)["rebate"]
    assert rebate.status == RECEIVED and rebate.excused_kind == ""
    assert rebate.waived_by == "czlq 2026-10-01 09:00"
    assert "这一单标过不算缺（czlq 2026-10-01 09:00）：另谈" in rebate.rule_notes


def test_pending_rules_only_show_in_the_hover():
    pol = _policy(_page(1, _body("是否有返利"), status="pending", title="返利不算缺"))
    items = _resolve(_sealant_missing_evs())
    _apply(items, pol, ["某某门窗"])
    rebate = _by(items)["rebate"]
    assert rebate.counts_as_missing and rebate.pending_rules == ((1, "返利不算缺"),)
    assert "待审核：规则「返利不算缺」（编号 1）" in rebate.rule_notes


# ======================================================================= checklist 的计数

def test_counts_as_missing_follows_the_effective_required():
    spec = ItemSpec(key="x", no=1, label="x", required=True)
    r = ItemResult(spec, MISSING)
    assert r.counts_as_missing
    r.required = False
    assert not r.counts_as_missing
    p = ItemResult(spec, PARTIAL, partial_ok=True)
    assert not p.counts_as_missing
    m = ItemResult(spec, MISSING, partial_ok=True)
    assert m.counts_as_missing                       # 没收齐不算缺：一点没收到照样算
    opt = ItemResult(ItemSpec(key="y", no=2, label="y", required=False), MISSING, required=True)
    assert opt.counts_as_missing
    t = checklist.tally([r, p, ItemResult(spec, MISSING, required=False, excused_kind="manual")])
    assert (t.missing, t.excused_rule, t.excused_manual, t.optional_missing) == (0, 0, 1, 2)


def test_apply_is_repeatable_and_without_rules_changes_nothing():
    items = _resolve(_sealant_missing_evs(("中空", "6+12A+6", 2)))
    plain = [(r.spec.key, r.counts_as_missing) for r in items]
    assert _apply(items, None, ()) == []
    assert [(r.spec.key, r.counts_as_missing) for r in items] == plain
    pol = _policy(_page(1, _body("封胶", cond="加工是中空")))
    _apply(items, pol, ["某某门窗"])
    once = [(r.spec.key, r.counts_as_missing, r.rule_notes) for r in items]
    _apply(items, pol, ["某某门窗"])
    assert [(r.spec.key, r.counts_as_missing, r.rule_notes) for r in items] == once


# ======================================================================= 读库

def test_load_reads_company_shared_inbox_rules_past_the_list_limit(tmp_path):
    from bll.rules import store                       # 2026-10-09 起规则在规则中心

    conn = new_db(tmp_path)
    for i in range(510):
        _insert_rule(conn, f"规则正文 {i}", status="pending", feature="format", title=f"转格式{i}",
                     terms="", slug=f"fmt-{i}")
    rid = _insert_rule(conn, _body("是否有返利"), title="返利不算缺")
    listed, _why = store.list_pages(conn, owner="", rules=True)
    assert len(listed) == 500 and rid not in {p.db_id for p in listed}      # 列表那 500 行里没有它
    pol = policy.load(conn, switch=True)
    assert [r.page_id for r in pol.rules] == [rid] and not pol.notes


def test_load_keeps_only_usable_confirmed_rules_and_says_why(tmp_path):
    conn = new_db(tmp_path)
    good = _insert_rule(conn, _body("是否有返利"), title="返利")
    _insert_rule(conn, _body("封胶"), title="待审", status="pending")
    _insert_rule(conn, _body("胶深（结构胶+铝隔条）"), title="个人", owner="czzhy")
    _insert_rule(conn, _body("飞边", cond="加工是中空"), title="关掉的", status="hidden")
    forced = _insert_rule(conn, _body("胶膜颜色"), title="强转过", feature="any")
    broken = _insert_rule(conn, _body("封胶", action="无所谓"), title="写坏了")
    _insert_rule(conn, _body("封胶", action="无所谓"), title="写坏了还待审", status="pending")
    pol = policy.load(conn, switch=True)
    assert [r.page_id for r in pol.rules] == [good]
    assert [r.title for r in pol.pending] == ["待审"]
    assert f"收件规则「强转过」（编号 {forced}）没用上：「适用」被改成了「都适用」" in pol.notes
    assert any(n.startswith(f"收件规则「写坏了」（编号 {broken}）没用上：第 3 行「处理」") for n in pol.notes)
    assert len(pol.notes) == 2


def test_rules_this_machine_cannot_use_are_named(tmp_path):
    conn = new_db(tmp_path)
    _insert_rule(conn, _body("封胶", cond="加工是夹层中空"), title="夹层中空")
    narrow = _settings({"items": {"process": {"options": ["普通单片", "钢化单片", "夹层", "中空"]}}})
    pol = policy.load(conn, settings=narrow, switch=True)
    assert not pol.rules
    assert pol.notes == ["收件规则「夹层中空」（编号 1）没用上：这台电脑的收件清单里「加工」没有「夹层中空」这个选项"]


def test_missing_table_is_silent_other_read_errors_use_the_last_copy(tmp_path, monkeypatch):
    conn = new_db(tmp_path)
    _insert_rule(conn, _body("是否有返利"), title="返利")
    monkeypatch.setattr(policy, "_db_key", lambda _conn: "同一个库")

    class _Boom:
        def __init__(self, message):
            self.message = message

        def execute(self, *_a, **_k):
            raise RuntimeError(self.message)

    # 2026-10-09 起收件规则在规则中心：认的是规则中心那几张表的名字与说法
    missing = policy.load(_Boom("no such table: rules"), switch=True)
    assert (missing.rules, missing.notes, missing.enabled) == ([], [], True)
    denied = "(1142, \"SELECT command denied to user 'erpf_app' for table 'erpf_rules'\")"
    first = policy.load(_Boom(denied), switch=True)
    assert not first.rules
    assert first.notes == ["收件规则这一次没读到：应用账号没有公司库里规则中心那几张表（erpf_rules 等）的权限，"
                           "按清单原样判。"]
    good = policy.load(conn, switch=True)
    assert len(good.rules) == 1 and good.read_at
    again = policy.load(_Boom("connection reset"), switch=True)
    assert [r.page_id for r in again.rules] == [good.rules[0].page_id] and again.version == good.version
    assert again.notes[0].startswith("收件规则这一次没读到，按 ") and again.notes[0].endswith("读到的那一份判。")
    # 兜底那一份是副本：拿到的人改了它，下一次兜底不受影响
    again.rules.clear()
    assert len(policy.load(_Boom("connection reset"), switch=True).rules) == 1


def test_version_follows_confirmed_inbox_rules_only():
    a = _page(1, _body("是否有返利"))
    assert policy._version([]) == "" and policy._version([_page(2, _body("封胶"), status="pending")]) == ""
    v = policy._version([a])
    assert v
    assert policy._version([_page(1, _body("是否有返利"), updated_at="2026-10-05 08:00:00")]) != v
    assert policy._version([_page(1, _body("是否有返利", why="改了理由"))]) != v
    assert policy._version([a, _page(2, _body("封胶"), status="pending")]) == v
    assert policy._version([a, _page(3, _body("封胶"), owner="czzhy")]) == v
    assert _policy(a).version == v


def test_ui_and_background_reads_agree(tmp_path):
    conn, oid = _order_a(tmp_path)
    for i, spec in enumerate(_PROTO_RULES):
        _insert_rule(conn, _body(*spec), title=f"规则{i}")
    one = policy.load(conn, switch=True)
    two = policy.load(conn, switch=True)
    assert one.version == two.version and [r.page_id for r in one.rules] == [r.page_id for r in two.rules]
    res1, _b, _n = _evaluate_with(conn, oid, one)
    res2, _b, _n = _evaluate_with(conn, oid, two)
    assert checklist.tally(res1.items) == checklist.tally(res2.items)


# ======================================================================= 存之前的核对

def test_check_page_column_rules():
    settings = _settings()
    rule = _rule("是否有返利")
    page = policy.make_page(rule, settings=settings, updated_by=_WHO)
    assert (page.feature, page.kind, page.owner, page.customer, page.layout, page.stage, page.doc_kind,
            page.status, page.match_terms, page.slug) == (
        "inbox", "rule", "", "", "any", "global", "", "pending", (INBOX_SENTINEL,), "inbox-rebate")
    assert is_inbox_rule(page) and policy.check_page(page, settings=settings) == []
    cases = (
        (dict(feature="any"), "「适用」却是「都适用」"),
        (dict(owner="czzhy"), "不能归个人"),
        (dict(customer="某某门窗"), "「客户」那一格要空着"),
        (dict(layout="contract"), "只能是缺省的"),
        (dict(kind="doc"), "「类型」只能是规矩"),
    )
    for change, said in cases:
        bad = Page(**{**page.__dict__, **change})
        assert any(said in p for p in policy.check_page(bad, settings=settings)), change
    # 不是收件规则的页一律不管
    assert policy.check_page(Page(slug="x", title="x", body="写法规矩", kind="rule", feature="format"),
                             settings=settings) == []


def test_store_gate_says_the_switch_first_then_the_page_problems():
    """拍板第 4 条：开关关着时存不进收件规则，只说一句事实；开着才查句式与列值。不是收件规则的页一律不管。"""
    settings = _settings()
    good = policy.make_page(_rule("是否有返利"), settings=settings)
    broken = Page(**{**good.__dict__, "body": _body("封胶", action="无所谓")})
    assert policy.write_problems(good, settings=settings, switch=False) == [policy.SWITCH_OFF_SAID]
    assert policy.write_problems(broken, settings=settings, switch=False) == [policy.SWITCH_OFF_SAID]
    assert policy.write_problems(good, settings=settings, switch=True) == []
    assert any("「处理」写的是「无所谓」" in p for p in policy.write_problems(broken, settings=settings, switch=True))
    plain = Page(slug="x", title="x", body="写法规矩", kind="rule", feature="format")
    assert policy.write_problems(plain, settings=settings, switch=False) == []
    # 适用写着收件核对、类型却不是规矩：model.is_inbox_rule 不认它，写入口照样拦
    doc = Page(**{**good.__dict__, "kind": "doc"})
    assert not is_inbox_rule(doc) and policy.looks_inbox(doc)
    assert any("「类型」只能是规矩" in p for p in policy.write_problems(doc, settings=settings, switch=True))


def test_unknown_customers_are_no_longer_named_on_save():
    """2026-10-15 用户「检查所有页面上的提醒文字，全删」：保存收件规则时原先接一句「规则里的客户「X」在客户资料和订单里
    都找不到」（`policy.unknown_customers`，评审第 4 条），那一句连同只给它用的函数删了。"""
    assert not hasattr(policy, "unknown_customers")


# ======================================================================= 程序查冲突

def test_review_conflicts_duplicates_contradictions_and_peers():
    pages = [
        _page(1, _body("封胶", cond="加工是中空"), status="confirmed", title="甲"),
        _page(2, _body("封胶", cond="加工是中空"), status="pending", title="乙"),            # 重复
        _page(3, _body("封胶", "算缺", cond="加工是中空"), status="pending", title="丙"),   # 同槽位相反
        _page(4, _body("封胶", "算缺", cond="运输是客户自提"), status="pending", title="丁"),  # 同档、可能同时成立
        _page(5, _body("封胶", "算缺", cond="加工是夹层中空"), status="pending", title="戊"),  # 选项不相交
        _page(6, _body("封胶", "算缺", customer="某某门窗"), status="pending", title="己"),   # 更具体：不算冲突
    ]
    got = {(c.new_id, c.old_id): (c.kind, c.by) for c in policy.review_conflicts(pages[1:], pages[:1])}
    assert got[("db:2", "db:1")] == ("重复", "program")
    assert got[("db:3", "db:1")] == ("矛盾", "program")
    assert got[("db:3", "db:2")] == ("矛盾", "program")
    assert got[("db:4", "db:1")] == ("矛盾", "program")
    assert ("db:5", "db:1") not in got and ("db:6", "db:1") not in got
    assert all(c.why for c in policy.review_conflicts(pages[1:], pages[:1]))
    # 「不算缺」对「没收齐不算缺」同槽位：前者包含后者，算重复
    both = policy.review_conflicts([_page(8, _body("胶膜类别", "没收齐不算缺"), status="pending")],
                                   [_page(7, _body("胶膜类别"))])
    assert [(c.kind, c.new_id) for c in both] == [("重复", "db:8")]
    # 句式坏了、个人的、非收件规则的不在这里说
    assert policy.review_conflicts([_page(9, "随便写的", status="pending")], [_page(1, _body("封胶"))]) == []


def test_find_same_tells_duplicates_from_opposites():
    pol = _policy(_page(1, _body("封胶", cond="加工是中空")), _page(2, _body("封胶", "算缺", customer="某某门窗")),
                  _page(3, _body("封胶", "算缺", cond="加工是中空"), status="pending"))
    same, opposite = policy.find_same(pol, _rule("封胶", cond="加工是中空"))
    assert [r.page_id for r in same] == [1] and [r.page_id for r in opposite] == [3]
    assert policy.find_same(pol, _rule("封胶", cond="加工是夹层中空")) == ([], [])


# ======================================================================= 料单里的纯说明行

def test_pure_note_rows_stay_out_of_process_and_sizes(tmp_path):
    """评审第 1 条：配置、宽高、数量全空的一行（「以上为洞口尺寸」）不是一片玻璃，不许让加工、尺寸恒算缺。"""
    conn = new_db(tmp_path)
    oid = add_order(conn)
    ml = add_material(conn, oid, add_file(conn, oid, "料单.xls", doc_kind="material_list"),
                      [("6钢+12A+6钢", 1200, 2400), ("6钢+12A+6钢", 1000, 1500)])
    conn.execute("INSERT INTO material_lines(material_list_id, glass_no, product_config, remark)"
                 " VALUES(?, '', '', '以上尺寸为洞口尺寸')", (ml,))
    conn.commit()
    res = service.evaluate(conn, oid, model_evidence=[], settings=_settings(), plant={})
    assert item(res, "process").status == RECEIVED and item(res, "process").value == "中空（2 行）"
    assert item(res, "sizes").status == RECEIVED and item(res, "sizes").value == "2 行都有宽高"
    assert item(res, "product_detail").value == "料单 3 行（1 份）"           # 产品明细照旧按原样数
    # 配置空着、可宽高或数量写着的，是一片真玻璃没写配置：照旧没收齐
    conn.execute("INSERT INTO material_lines(material_list_id, product_config, width_mm, height_mm, qty)"
                 " VALUES(?, '', 300, 300, 1)", (ml,))
    conn.commit()
    again = service.evaluate(conn, oid, model_evidence=[], settings=_settings(), plant={})
    assert item(again, "process").status == PARTIAL and "1 行没写玻璃配置" in item(again, "process").note
    assert evidence.note_row({"product_config": " ", "width_mm": None, "height_mm": 0, "qty": None})
    assert not evidence.note_row({"product_config": "", "width_mm": None, "height_mm": None, "qty": 2})
