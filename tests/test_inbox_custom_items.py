"""AI 收件箱的收件检查项（2026-10-14 用户：「起码要能自由的加新的检查项，而且最后不能说只用于玻璃行业」）。

钉住的口径（`bll/inbox/custom_items.py` 文件头）：
- 新加一项 / 停用随程序发的一项都是规则中心里「适用：收件核对」的一行，正文第一行以「收件规则」开头（认收件那一类的
  几道闸原样认得它），policy 解析收件规则之前先分出它；句式写坏了点名到行、存不进去；
- 新加的项键是 `c<规则编号>`，题号排在随程序发的那几项之后，「怎么认」交给读文件的模型；
- 停用一项连带停掉条件里用到它的那几项；把「加工」停掉之后工厂能不能做那一段不判、一句话都不说；
  提示词里玻璃那一段只在清单上还有玻璃那几项时才交给模型——别的行业整份停掉之后一个玻璃的字都不留；
- **不受收件规则开关管**（开关关着照样加、照样生效），收件规则能拿新加的项当「项」与「条件」；
- 任何人都能交，有「审核确认」的人交了当场生效；删、撤停用要「维护 AI 规则」；
- 新加的项变了（名字、选项、怎么认），近几天的文件照新清单再读一遍；老文件沿用旧记录里随程序发的那几项，
  旧记录里自己加的项不用；指纹跟着变（列着的单整批重算）。
库是临时 SQLite，零模型（读文件那几条用假模型）。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from bll.auth import caps  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.inbox import ai_read, answers, checklist, custom_items, evidence, facts_store, policy, service  # noqa: E402
from bll.inbox.checklist import MANUAL, MISSING  # noqa: E402
from bll.inbox.config import inbox_settings  # noqa: E402
from bll.inbox.custom_items import CustomItem, StopItem  # noqa: E402
from bll.knowledge.model import Page  # noqa: E402
from tests.inbox_builders import add_contract, add_file, add_material, add_order, item, new_db  # noqa: E402
from tests.rules_fixtures import insert_rule  # noqa: E402
from tests.every_row import every_row

_WHO = "张浩雨（czzhy）"


@pytest.fixture(autouse=True)
def _fresh():
    policy.reset_cache()
    custom_items.reset()
    yield
    policy.reset_cache()
    custom_items.reset()


@pytest.fixture
def switch(monkeypatch):
    from bll import company

    def use(on: bool) -> None:
        monkeypatch.setattr(company, "load_company_config", lambda: {"inbox": {"rules_enabled": on}})

    use(False)
    return use


@pytest.fixture
def as_user(monkeypatch):
    def use(username="czxx", membership="pro", granted=()):
        ident = Identity(username, membership, "cloud", "jxqc", caps=tuple(granted))
        monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: username)
        return ident
    return use


def _base() -> dict:
    return inbox_settings(company=False)


def _lex():
    return custom_items.lexicon(_base(), custom_items.Layer())


def _item_body(name="付款方式", kind="单选", options="现金、转账、承兑", required="是", when="无",
               hint="合同末尾写的付款方式", why="财务要按付款方式开票") -> str:
    lines = [custom_items.HEADER, f"名字：{name}", f"类型：{kind}"]
    if options is not None:
        lines.append(f"选项：{options}")
    lines += [f"必答：{required}", f"什么时候问：{when}"]
    if hint:
        lines.append(f"怎么认：{hint}")
    lines.append(f"理由：{why}")
    return "\n".join(lines)


def _stop_body(what="封胶（sealant）", why="本厂不问打胶") -> str:
    return f"{custom_items.HEADER}\n停用：{what}\n理由：{why}"


def _page(body, pid, status="confirmed") -> Page:
    p = Page(slug="inbox-item", title="检查项", body=body, kind="rule", feature="inbox", layout="any",
             stage="global", owner="", status=status, source="db")
    p.db_id = pid
    p.id = f"rule:{pid}"
    return p


def _seed(conn) -> int:
    oid = add_order(conn, order_no="JX261014001", customer="某某门窗", project="某小区一期")
    cf = add_file(conn, oid, "JX261014001合同.xls", doc_kind="contract")
    mf = add_file(conn, oid, "JX261014001料单.xls", doc_kind="material_list")
    add_contract(conn, oid, cf, customer="某某门窗有限公司", order_date="2026.10.1",
                 requirements="1、精磨四边\n2、钢化打3C标\n3、铁架裸片\n4、客户自提")
    add_material(conn, oid, mf, [("6钢+12A+6钢", 1200, 2400)], project="某小区一期")
    return oid


def _evaluate(conn, oid, **kw):
    return service.evaluate(conn, oid, model_evidence=[], plant={}, **kw)


# ======================================================================= 句式

def test_a_new_item_round_trips_through_its_body():
    lex = _lex()
    obj, bad = custom_items.parse_body(_item_body(), lex)
    assert not bad
    assert obj == CustomItem(label="付款方式", kind="choice", options=("现金", "转账", "承兑"), required=True,
                             hint="合同末尾写的付款方式", reason="财务要按付款方式开票")
    again, bad = custom_items.parse_body(custom_items.format_item_body(obj, lex), lex)
    assert not bad and again == obj
    assert custom_items.is_item_body(_item_body()) and custom_items.is_new_item_body(_item_body())
    # 第一行以「收件规则」开头：认收件那一类的闸（不进提示词、不进 AI 体检）原样认得它
    assert _item_body().startswith("收件规则")


def test_a_stop_round_trips_and_only_names_shipped_items():
    lex = _lex()
    obj, bad = custom_items.parse_body(_stop_body(), lex)
    assert not bad and obj == StopItem(key="sealant", label="封胶", reason="本厂不问打胶")
    again, _bad = custom_items.parse_body(custom_items.format_stop_body(obj, lex), lex)
    assert again == obj
    # 只写名字也认
    obj2, bad = custom_items.parse_body(_stop_body("胶深（结构胶+铝隔条）"), lex)
    assert not bad and obj2.key == "seal_depth"
    assert not custom_items.is_new_item_body(_stop_body())
    _none, bad = custom_items.parse_body(_stop_body("没有这一项"), lex)
    assert bad and "没有" in bad[0]
    _none, bad = custom_items.parse_body(f"{custom_items.HEADER}\n停用：封胶\n名字：x\n理由：y", lex)
    assert bad and "只能再写" in bad[0]


@every_row(("body", "said"), [
    (_item_body(kind=None), "只认"),                              # 类型写成「None」
    (_item_body(options="现金"), "至少要写两个"),
    (_item_body(name="封胶"), "重名"),                             # 和随程序发的「封胶」重名
    (_item_body(kind="填空", options="甲、乙"), "只有单选才写"),
    (_item_body(when="业务员姓名是张三"), "不是单选题"),
    (_item_body(when="加工是铝合金"), "对不上问卷选项"),
    (_item_body(name="付款｜方式"), "｜"),
    (_item_body(required="也许"), "只认 是 / 否"),
    ("收件规则·检查项\n名字：x\n颜色：红\n类型：填空", "不是检查项里的一格"),
])
def test_a_broken_body_is_named_line_by_line(body, said):
    obj, bad = custom_items.parse_body(body, _lex())
    assert obj is None
    assert any(said in b for b in bad), bad


def test_conditions_use_the_same_wording_as_inbox_rules():
    obj, bad = custom_items.parse_body(_item_body(when="加工是中空、夹层中空"), _lex())
    assert not bad
    assert obj.conds == (("process", ("中空", "夹层中空")),)


# ======================================================================= 一层盖到清单上

def test_a_confirmed_item_joins_the_checklist_after_the_shipped_ones():
    base = _base()
    layer = custom_items.build_layer([_page(_item_body(), 5)], base)
    assert [it.key for it in layer.items] == ["c5"]
    eff = custom_items.apply(base, layer)
    specs = {s.key: s for s in checklist.load_specs(eff)}
    got = specs["c5"]
    assert got.custom and got.kind == "choice" and got.hint == "合同末尾写的付款方式"
    assert got.no > max(s.no for s in checklist.load_specs(base))
    assert eff["_base"] is base and custom_items.base_settings(eff) is base
    # 待确认的不生效
    layer = custom_items.build_layer([_page(_item_body(), 5, status="pending")], base)
    assert not layer.items and [it.key for it in layer.pending_items] == ["c5"]
    assert custom_items.apply(base, layer) is base


def test_stopping_a_control_item_takes_its_dependents_along():
    base = _base()
    layer = custom_items.build_layer([_page(_stop_body("加工（process）"), 3),
                                      _page(_stop_body("中空（insulated）"), 5),
                                      _page(_item_body(name="中空胶条颜色", kind="填空", options=None,
                                                       when="加工是中空"), 4)], base)
    eff = custom_items.apply(base, layer)
    keys = {s.key for s in checklist.load_specs(eff)}
    assert "process" not in keys and "insulated" not in keys
    assert "c4" not in keys and layer.followed["c4"] == "加工"
    # 2026-10-21 起铝条那几项挂在「中空」下面
    for gone in ("sealant", "seal_depth", "spacer", "spacer_color", "spacer_method", "gas"):
        assert gone not in keys, gone
        assert layer.followed[gone] == "中空", gone
    assert "customer" in keys and "rebate" in keys and "film_type" in keys
    assert custom_items.company_part(eff)["stopped"] == ["insulated", "process"]


def test_two_items_with_the_same_name_keep_the_first():
    base = _base()
    layer = custom_items.build_layer([_page(_item_body(), 5), _page(_item_body(), 9)], base)
    assert [it.key for it in layer.items] == ["c5"]
    assert any("编号 9" in n and "重名" in n for n in layer.notes)


def test_signature_follows_what_the_model_is_asked():
    base = _base()
    assert custom_items.signature(base) == ""
    one = custom_items.apply(base, custom_items.build_layer([_page(_item_body(), 5)], base))
    two = custom_items.apply(base, custom_items.build_layer([_page(_item_body(hint="付款那一行"), 5)], base))
    same = custom_items.apply(base, custom_items.build_layer([_page(_item_body(why="别的理由"), 5)], base))
    assert custom_items.signature(one) and custom_items.signature(one) != custom_items.signature(two)
    assert custom_items.signature(one) == custom_items.signature(same)        # 理由不交给模型
    # 指纹跟着变：列着的单整批重算
    assert service.global_tag(one, {}, True) != service.global_tag(base, {}, True)


# ======================================================================= 判定（临时库）

def test_items_work_with_the_rules_switch_off_and_can_be_filled(tmp_path, switch):
    conn = new_db(tmp_path)
    oid = _seed(conn)
    rid = insert_rule(conn, _item_body(), title="检查项：付款方式", who=_WHO)
    res = _evaluate(conn, oid)
    got = item(res, f"c{rid}")
    assert got.status == MISSING and got.counts_as_missing
    assert inbox_settings()["items"][f"c{rid}"]["custom"] is True        # policy.load 记进了这个进程
    answers.fill(conn, oid, f"c{rid}", "转账", actor="czlq@PC-1")
    assert item(_evaluate(conn, oid), f"c{rid}").status == MANUAL
    # 后台那一轮走的是同一份
    rules = policy.load(conn)
    assert f"c{rid}" in rules.settings["items"] and not rules.enabled


def test_stopping_the_glass_checklist_leaves_no_capability_verdict(tmp_path):
    conn = new_db(tmp_path)
    oid = _seed(conn)
    insert_rule(conn, _stop_body("加工（process）"), title="停用检查项：加工", who=_WHO)
    res = _evaluate(conn, oid)
    keys = {r.spec.key for r in res.items}
    assert "process" not in keys
    assert res.capability is None
    assert not any("工厂能不能做" in n for n in res.notes)
    assert service.judges_capability(checklist.load_specs(_base()))


def test_an_inbox_rule_can_excuse_a_custom_item(tmp_path, switch):
    switch(True)
    conn = new_db(tmp_path)
    oid = _seed(conn)
    rid = insert_rule(conn, _item_body(), title="检查项：付款方式", who=_WHO)
    policy.load(conn)                                      # 规则解析时认得「付款方式」
    body = f"{policy.HEADER}\n项：付款方式（c{rid}）\n处理：不算缺\n客户：所有客户\n条件：无\n理由：单据上一般不写"
    insert_rule(conn, body, title="收件：付款方式不算缺", who=_WHO)
    got = item(_evaluate(conn, oid), f"c{rid}")
    assert got.status == MISSING and not got.counts_as_missing and got.excused_kind == "rule"


def test_rules_about_a_stopped_item_drop_out_without_a_note(tmp_path, switch):
    """「加工」停掉之后，「封胶不算缺（加工是中空）」这条规则管的项都不在清单上了：不用、也不在每一单的「说明」里说一遍。"""
    switch(True)
    conn = new_db(tmp_path)
    oid = _seed(conn)
    rule = f"{policy.HEADER}\n项：封胶\n处理：不算缺\n客户：所有客户\n条件：加工是中空\n理由：本厂习惯"
    insert_rule(conn, rule, title="收件：封胶不算缺", who=_WHO)
    keep = f"{policy.HEADER}\n项：是否有返利\n处理：不算缺\n客户：所有客户\n条件：无\n理由：另谈"
    insert_rule(conn, keep, title="收件：返利不算缺", who=_WHO)
    insert_rule(conn, _stop_body("加工（process）"), title="停用检查项：加工", who=_WHO)
    res = _evaluate(conn, oid)
    assert not any("没用上" in n for n in res.notes), res.notes
    assert item(res, "rebate").excused_kind == "rule"


def test_items_pass_the_write_gate_with_the_switch_off(switch):
    page = custom_items.make_page(CustomItem(label="付款方式", kind="text"))
    assert policy.write_problems(page, switch=False) == []
    rule_page = Page(slug="x", title="收件规则", body=f"{policy.HEADER}\n项：封胶\n处理：不算缺\n客户：所有客户\n条件：无",
                     kind="rule", feature="inbox")
    assert policy.write_problems(rule_page, switch=False) == [policy.SWITCH_OFF_SAID]


# ======================================================================= 交给规则中心（权限与审核）

def test_a_plain_user_proposes_and_a_reviewer_saves_live(tmp_path, as_user):
    from bll.store import db

    conn = db.connect(tmp_path / "items.db")
    try:
        as_user("czxx", "pro", ())
        ok, said = custom_items.save_item(conn, CustomItem(label="付款方式", kind="text"))
        assert ok and "待确认" in said and "检查项" in said
        base, layer = custom_items.read_state(conn)
        rows = {r.label: r for r in custom_items.rows_of(base, layer)}
        assert rows["付款方式"].status == custom_items.ST_NEW_PENDING
        assert not layer.items
        as_user("czlq", "pro", (caps.KB_REVIEW,))
        ok, said = custom_items.save_item(conn, CustomItem(label="交货地点", kind="text"))
        assert ok
        base, layer = custom_items.read_state(conn)
        rows = {r.label: r for r in custom_items.rows_of(base, layer)}
        assert rows["交货地点"].status == custom_items.ST_ON and rows["交货地点"].custom
        # 重名的存不进去
        ok, said = custom_items.save_item(conn, CustomItem(label="封胶", kind="text"))
        assert not ok and "重名" in said
        ok, said = custom_items.save_item(conn, CustomItem(label="交货地点", kind="text"))
        assert not ok and "重名" in said
        # 改名：交一份改法（审核的人当场生效），键不变
        key = rows["交货地点"].key
        ok, said = custom_items.save_item(conn, CustomItem(label="送货地点", kind="text"), base_ref=rows["交货地点"].ref)
        assert ok, said
        base, layer = custom_items.read_state(conn)
        assert [(it.key, it.label) for it in layer.items] == [(key, "送货地点")]
        # 「更改记录」写成检查项，不写成收件规则
        acts = {r["action"] for r in conn.execute("SELECT action FROM change_log").fetchall()}
        assert "kb_inbox_item_add" in acts and "kb_inbox_rule_add" not in acts
    finally:
        conn.close()


def test_stop_and_restore_need_the_right_caps(tmp_path, as_user):
    from bll.store import db

    conn = db.connect(tmp_path / "items.db")
    try:
        as_user("czlq", "pro", (caps.KB_REVIEW,))
        done, said = custom_items.stop_items(conn, ["sealant", "seal_depth"])
        assert done == 2, said
        base, layer = custom_items.read_state(conn)
        rows = {r.key: r for r in custom_items.rows_of(base, layer)}
        assert rows["sealant"].status == rows["seal_depth"].status == custom_items.ST_OFF
        keys = {s.key for s in checklist.load_specs(inbox_settings())}
        assert "sealant" not in keys and "seal_depth" not in keys and "gas" in keys
        # 撤停用要「维护 AI 规则」
        said = custom_items.withdraw(conn, [rows["sealant"].ref])
        assert "没有删" in said or "维护" in said, said
        as_user("czadmin", "admin", ())
        custom_items.withdraw(conn, [rows["sealant"].ref])
        base, layer = custom_items.read_state(conn)
        rows = {r.key: r for r in custom_items.rows_of(base, layer)}
        assert rows["sealant"].status == custom_items.ST_ON and rows["seal_depth"].status == custom_items.ST_OFF
    finally:
        conn.close()


# ======================================================================= 读文件

def _specs_with_custom():
    base = _base()
    eff = custom_items.apply(base, custom_items.build_layer([_page(_item_body(), 5)], base))
    return eff, checklist.load_specs(eff)


def test_the_prompt_carries_the_hint_and_drops_glass_when_glass_is_gone():
    eff, specs = _specs_with_custom()
    text = ai_read._prompt("原文", specs, eff)  # noqa: SLF001
    assert "- c5｜付款方式｜选项：现金 / 转账 / 承兑｜怎么认：合同末尾写的付款方式" in text
    assert "玻璃配置的写法" in text
    assert "玻璃深加工" not in text                       # 通用那一段不分行业
    only = [s for s in specs if s.key in ("customer", "c5")]
    text = ai_read._prompt("原文", only, eff)  # noqa: SLF001
    assert "玻璃" not in text and ai_read.GLASS_MARK not in text


def test_the_gate_keeps_answers_for_a_custom_item():
    _eff, specs = _specs_with_custom()
    kept, dropped = ai_read.gate([{"key": "c5", "value": "转账", "quote": "付款方式：转账"}],
                                 "付款方式：转账", specs, own=())
    assert kept == [{"key": "c5", "value": "转账", "quote": "付款方式：转账"}] and not dropped


def test_a_record_read_before_the_item_existed_is_read_again_only_when_recent(tmp_path):
    conn = new_db(tmp_path)
    oid = add_order(conn)
    fresh = add_file(conn, oid, "下单资料.txt", kind="txt", sha="a" * 64)
    old = add_file(conn, oid, "老资料.txt", kind="txt", sha="b" * 64, created_at="2025-01-01 08:00:00")
    for sha in ("a" * 64, "b" * 64):
        facts_store.put(conn, sha, {"items": [{"key": "salesman", "value": "张三", "quote": "业务员：张三"},
                                              {"key": "c5", "value": "现金", "quote": "付款：现金"}],
                                    "ok": True, "rev": ai_read.READER_REV}, model="m", spec_version=1)
    eff, _specs = _specs_with_custom()
    data = evidence.load(conn, oid)
    todo, _old = ai_read.pending_files(conn, data, eff)
    assert [f["id"] for f in todo] == [fresh]
    by_file: dict = {}
    for ev in ai_read.model_evidence(conn, data, eff):          # 2026-10-15 起只交证据（不再另交「说明」）
        by_file.setdefault(ev.file_id, set()).add(ev.key)
    assert by_file[old] == {"salesman"}                 # 旧清单读的：自己加的项不用，随程序发的照用
    assert ai_read.stale({"ok": True, "items_tag": custom_items.signature(eff), "rev": ai_read.READER_REV},
                         {"src_path": "x.txt"}, eff) == ""


def test_old_reads_of_pdfs_and_images_are_stale_once():
    rec = {"ok": True}
    assert ai_read.stale(rec, {"src_path": "合同.pdf"}, {}) == ai_read.STALE_REV
    assert ai_read.stale(rec, {"src_path": "照片.JPG"}, {}) == ai_read.STALE_REV
    # 2026-10-21 清单新问了几项（READER_REV 4）：读成了的老记录不分文件都再读一遍，库里那几段正文也算
    assert ai_read.stale(rec, {"src_path": "聊天记录.txt"}, {}) == ai_read.STALE_REV
    assert ai_read.stale(rec, {"src_path": "合同.pdf"}, {}, parsed=True) == ai_read.STALE_REV
    assert ai_read.stale({"ok": True, "rev": 3}, {"src_path": "聊天记录.txt"}, {}) == ai_read.STALE_REV
    assert ai_read.stale({"ok": True, "rev": ai_read.READER_REV}, {"src_path": "合同.pdf"}, {}) == ""
    no_text = {"ok": False, "final": True, "note": ai_read.NOT_READ_DRAWING_NO_TEXT}
    assert ai_read.stale(no_text, {"src_path": "图.pdf"}, {}) == ai_read.STALE_REV
    assert ai_read.stale(no_text, {"src_path": "图.pdf"}, {"ai": {"read_drawings": False}}) == ""
    facts = ai_read.FileFacts(ok=True, rev=ai_read.READER_REV, items_tag="abc")
    back = ai_read.FileFacts.from_dict(json.loads(json.dumps(facts.to_dict())))
    assert back.rev == ai_read.READER_REV and back.items_tag == "abc"
    assert service.LOGIC_VERSION >= 5
