"""AI 收件箱接上收件规则与「这一单不算缺 / 还是要问」（2026-10-04 用户拍板，实现计划第 7 步 + 评审补的几条）。

`service.evaluate(rules=…)` 在 `checklist.resolve` 之后套 `policy.apply`（只改「算不算缺」）；后台一轮读一次规则、
版本并进指纹（`activity/inbox_board`），界面线程那条不传、由 evaluate 现读。这里锁住：
- 界面线程与后台对同一个库给出同一个结论；规则一确认指纹就变；没有收件规则时 `global_tag` 与原先只差判法版本那一截
  （`service.LOGIC_VERSION`，2026-10-04 用户拍板「升级当天重算」：判法改了要让列着的单整批重算一遍）；
  有按客户的规则时客户名与别名表的摘要也进指纹（评审第 4 条 (d)）；
- 被放过的项不许让卡片只写「齐了」：写「齐了（N 项不算缺）」；被放过的里有异形 / 钻铣时工厂判断那一行说明是按
  不异形、不钻铣判的，状态片不落到「齐了」；下游行说「「是否异形」这一单不算缺，这一项跟着不问」（评审第 4 条那一族）；
- 「不算缺」一组排在已收到之后、缺省收起；「没收到」按有效必答认；
- 给小窗的两样数据（`customer_label`、`class_values`）；
- 交上去的规则被驳回 / 关掉 / 删掉：提议那一单的悬停与「说明」说一句，驳回的结果里说是从哪一单交的（评审第 12 条）；
- 套规则出了岔子照清单原样判、说一句。
库是临时 SQLite（`tmp_path`，或 conftest 隔离过的 `db.connect()`），开关走真读法（本厂资料的 `inbox.rules_enabled`），
零模型。
"""

from __future__ import annotations

import hashlib
import json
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
from bll.inbox import answers, checklist, policy, service  # noqa: E402
from bll.inbox.checklist import MISSING, PARTIAL, PENDING, Evidence  # noqa: E402
from bll.inbox.config import inbox_settings  # noqa: E402
from bll.knowledge.model import INBOX_SENTINEL  # noqa: E402
from tests.rules_fixtures import delete_rules_titled, set_rule_body, set_rule_status  # noqa: E402
from tests.inbox_builders import add_contract, add_file, add_material, add_order, item, new_db, legacy_checklist  # noqa: E402

_app = QApplication.instance() or QApplication([])

_ACTOR = "czlq@PC-1"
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


def _body(item_text, action="不算缺", customer="所有客户", cond="无", why="本厂习惯，单据上一般不写"):
    return f"{policy.HEADER}\n项：{item_text}\n处理：{action}\n客户：{customer}\n条件：{cond}\n理由：{why}"


def _insert_rule(conn, body, *, status="confirmed", title="收件规则", updated_at="2026-10-04 09:00:00") -> int:
    """直接写库（同 test_inbox_rules）：公司共享、适用是收件核对。2026-10-09 起写进规则中心（`tests/rules_fixtures`）。"""
    from tests.rules_fixtures import insert_rule

    return insert_rule(conn, body, status=status, feature="inbox", title=title, updated_at=updated_at, who=_WHO)


def _seed(conn, order_no="JX261001001") -> int:
    """某某门窗的中空单（同 test_inbox_rules 的原型 A 单）：没收到 7 项——业务员、返利、异形、钻铣、飞边、封胶、胶深；
    可推断 4 项——联系人电话、膜系膜面、均质、充气。"""
    oid = add_order(conn, order_no=order_no, customer="某某门窗", project="某小区一期")
    cf = add_file(conn, oid, f"{order_no}合同.xls", doc_kind="contract")
    mf = add_file(conn, oid, f"{order_no}料单.xls", doc_kind="material_list")
    add_contract(conn, oid, cf, customer="某某门窗有限公司", order_date="2026.10.1",
                 requirements="1、精磨四边\n2、钢化打3C标\n3、铁架裸片\n4、客户自提")
    add_material(conn, oid, mf, [("6钢+12A+6钢", 1200, 2400), ("6钢+12A+6钢", 1000, 1500)], project="某小区一期")
    if conn.execute("SELECT 1 FROM customers WHERE name = ?", ("某某门窗",)).fetchone() is None:
        conn.execute("INSERT INTO customers(name, phone, contact, address) VALUES(?,?,?,?)",
                     ("某某门窗", "0531-1234567", "赵六", "济南市某路 1 号"))
        conn.commit()
    return oid


def _order(tmp_path):
    conn = new_db(tmp_path)
    return conn, _seed(conn)


def _evaluate(conn, oid, **kw):
    return service.evaluate(conn, oid, model_evidence=[], plant={}, **kw)


def _confirm_inferred(conn, oid) -> None:
    for r in _evaluate(conn, oid).items:
        if r.status == "inferred":
            answers.confirm(conn, oid, r.spec.key, r.value, actor=_ACTOR)


#: 同 test_inbox_rules 的原型规则里套得上 A 单的那几条（含一条按客户的，走客户名那一路）
_RULES = [
    ("是否有返利", "不算缺", "所有客户", "无"),
    ("封胶", "不算缺", "所有客户", "加工是中空、夹层中空"),
    ("胶深（结构胶+铝隔条）", "不算缺", "所有客户", "无"),
    ("业务员姓名", "不算缺", "某某门窗", "无"),
]


def _rows(res):
    return [(r.spec.key, r.status, r.value, r.counts_as_missing, r.excused_kind, r.rule_ids, r.rule_notes)
            for r in res.items]


# ======================================================================= 界面线程与后台

def test_ui_thread_and_background_reach_the_same_verdict(switch):
    """后台一轮读一次规则交给 evaluate；界面线程那条不传、evaluate 自己现读——同一个库，结论逐字一样。"""
    from bll.store import db

    switch(True)
    conn = db.connect()                        # conftest 已把它指到临时库；后台线程连的也是它
    try:
        oid = _seed(conn)
        for i, spec in enumerate(_RULES):
            _insert_rule(conn, _body(*spec), title=f"规则{i + 1}")
        got: list = []
        worker = inbox_board.InboxWorker([oid], known={})
        worker.evaluated.connect(lambda _oid, res: got.append(res))
        worker.start()                         # conftest：SYNC，当场跑完
        assert got, "后台一单都没交出来"
        background = got[-1]
        ui = service.evaluate(conn, oid)
        assert background.tally.excused_rule == 4 and background.tally.missing == 3
        assert (ui.tally, ui.chip(), ui.summary(), ui.notes) == (
            background.tally, background.chip(), background.summary(), background.notes)
        assert _rows(ui) == _rows(background)
        assert ui.customer_label == background.customer_label == "某某门窗"
    finally:
        conn.close()


def test_the_background_reads_the_rules_once_per_round(switch, monkeypatch):
    from bll.store import db

    switch(True)
    conn = db.connect()
    try:
        a, b = _seed(conn), _seed(conn, "JX261001002")
        _insert_rule(conn, _body("是否有返利"))
        calls: list = []
        real = policy.load

        def counted(*args, **kw):
            calls.append(1)
            return real(*args, **kw)

        monkeypatch.setattr(policy, "load", counted)
        got: dict = {}
        worker = inbox_board.InboxWorker([a, b], known={})
        worker.evaluated.connect(lambda oid, res: got.__setitem__(oid, res))
        worker.start()
        assert len(calls) == 1                                       # 一轮一次，两单四次 evaluate 共用
        assert all(item(got[o], "rebate").excused_kind == "rule" for o in (a, b))
    finally:
        conn.close()


# ======================================================================= 指纹

def _old_global_tag(settings, plant, ai_ready):
    """改之前的 `global_tag` 原样（逐字比用）。"""
    try:
        text = json.dumps([settings, plant], ensure_ascii=False, sort_keys=True, default=str)
    except (TypeError, ValueError):
        text = ""
    return f"{hashlib.sha1(text.encode('utf-8')).hexdigest()[:12]}|{'ai' if ai_ready else 'noai'}"


def test_without_inbox_rules_the_global_tag_is_the_old_one_plus_the_logic_version(tmp_path, switch):
    conn, _oid = _order(tmp_path)
    settings = inbox_settings()
    plant = {"equipment": {"cutting": {"present": True}}}
    _insert_rule(conn, _body("是否有返利"))                  # 库里有一条已确认的，但开关关着
    off = service.rules_tag(conn, policy.load(conn, settings=settings))
    switch(True)
    _insert_rule(conn, _body("封胶"), status="pending", title="待审")
    conn.execute("UPDATE rules SET closed = 1, status = 'hidden'"
                 " WHERE id IN (SELECT rule_id FROM rule_versions WHERE title = '收件规则')")
    conn.commit()
    only_pending = service.rules_tag(conn, policy.load(conn, settings=settings))
    assert off == only_pending == ""
    # 改之前的那一版没有 `relax` 这一段（这一版新加的，等于代码缺省时不进指纹，2026-10-04 复核）：
    # 「逐字相同」比的是旧实现对旧配置算出来的那一个
    before = {k: v for k, v in settings.items() if k != "relax"}
    # `ai.max_file_mb` 同理（2026-10-04 卡顿与瘦身新加，等于代码缺省时不进指纹）
    # `ai.max_chunks_per_file`（2026-10-07 长文件分段读）只管往后怎么读，一律不进指纹
    # `ai.auto_orient` / `ai.orient_scan_pages`（2026-10-14 读之前自动摆正）同理
    before["ai"] = {k: v for k, v in (before.get("ai") or {}).items()
                    if k not in ("max_file_mb", "max_chunks_per_file", "auto_orient", "orient_scan_pages")}
    # `scan` 段 0.13.1 新加的两格（接着排、冷却）只管调度，一律不进指纹（2026-10-05）
    before["scan"] = {k: v for k, v in (before.get("scan") or {}).items()
                      if k not in ("continue_after_s", "retry_after_min")}
    # `standards` 段（2026-10-25 客户标准对国标）只管往后怎么比，一律不进指纹
    before.pop("standards", None)
    # `internal_std` 段（2026-11-08 客户加工要求对内控标准）同理
    before.pop("internal_std", None)
    # `loose` 段（2026-11-08 散件审单：一次审几份、一批读几份）与哪一单的结论都无关，一律不进指纹
    before.pop("loose", None)
    # 0.12.0 那一版的尾巴上没有判法版本：多出来的只有「|j<版本>」那一截——升级上来那天列着的单整批重算一遍
    # （用户拍板），而没开收件规则、没改配置的厂，除此之外一个字不多
    for ai in (True, False):
        new = _old_global_tag(before, plant, ai) + f"|j{service.LOGIC_VERSION}"
        assert service.global_tag(settings, plant, ai) == new
        assert service.global_tag(settings, plant, ai, "") == new
        assert service.global_tag(settings, plant, ai, off) == new


def test_bumping_the_logic_version_changes_every_fingerprint(tmp_path, monkeypatch):
    """判法改了（`LOGIC_VERSION` 加一）列着的单都要重算：指纹跟着变，而资料一点没变（2026-10-04 用户拍板）。"""
    conn, oid = _order(tmp_path)
    settings = inbox_settings()

    def fp() -> str:
        return service.fingerprints(conn, [oid], extra=service.global_tag(settings, {}, True))[0][oid]

    assert service.LOGIC_VERSION >= 1                       # 0.13.0 起有这一截（0.12.0 那一版没有）
    now = fp()
    monkeypatch.setattr(service, "LOGIC_VERSION", service.LOGIC_VERSION + 1)
    assert fp() != now


def test_confirming_an_inbox_rule_changes_the_fingerprint(tmp_path, switch):
    switch(True)
    conn, oid = _order(tmp_path)
    settings = inbox_settings()

    def fp() -> str:
        tag = service.global_tag(settings, {}, False, service.rules_tag(conn, policy.load(conn, settings=settings)))
        return service.fingerprints(conn, [oid], extra=tag)[0][oid]

    plain = fp()
    pid = _insert_rule(conn, _body("是否有返利"), status="pending")
    assert fp() == plain                                      # 待确认的不进版本：交一条不会让整批重算
    set_rule_status(conn, pid, "confirmed")
    confirmed = fp()
    assert confirmed != plain
    set_rule_body(conn, pid, _body("是否有返利", why="改了理由"), "2026-10-05 08:00:00")
    assert fp() not in (plain, confirmed)                     # 改过也变
    set_rule_status(conn, pid, "hidden")
    assert fp() == plain                                      # 关掉了：又是没有收件规则


def test_board_rescans_listed_orders_once_a_rule_is_confirmed(switch, monkeypatch):
    from bll.store import db

    switch(True)
    monkeypatch.setattr(inbox_board, "AUTO", True)
    conn = db.connect()
    board = inbox_board.InboxBoard()
    try:
        oid = _seed(conn)
        changed: list = []
        board.changed.connect(changed.append)
        board.scan([oid])
        assert board.chip(oid)[0] == "缺 7 项"
        n = len(changed)
        pid = _insert_rule(conn, _body("是否有返利"), status="pending")
        board.scan([oid])
        assert len(changed) == n                              # 待确认的规则：不重算
        set_rule_status(conn, pid, "confirmed")
        board.scan([oid])
        assert len(changed) > n and board.chip(oid)[0] == "缺 6 项"
        assert "不算缺 1（按规则 1）" in board.chip(oid)[2]
    finally:
        board.shutdown()
        conn.close()


def test_customer_alias_table_joins_the_tag_only_when_a_rule_names_a_customer(tmp_path, switch):
    """评审第 4 条 (d)：客户资料后来补了别名，按客户的规则套不套得上就变了，而订单指纹只按 c.name = o.customer 连。"""
    switch(True)
    conn, _oid = _order(tmp_path)
    settings = inbox_settings()

    def tag() -> str:
        return service.rules_tag(conn, policy.load(conn, settings=settings))

    _insert_rule(conn, _body("是否有返利"))
    before = tag()
    conn.execute("UPDATE customers SET aliases_json = ? WHERE name = ?", ('["某门窗"]', "某某门窗"))
    conn.commit()
    assert tag() == before                                    # 没有按客户的规则：客户表变了不关它的事
    _insert_rule(conn, _body("封胶", customer="某某门窗有限公司"), title="按客户")
    with_customer = tag()
    assert with_customer.startswith(policy.load(conn, settings=settings).version + "+")
    conn.execute("UPDATE customers SET aliases_json = ? WHERE name = ?", ('["某门窗", "某某"]', "某某门窗"))
    conn.commit()
    assert tag() != with_customer


# ======================================================================= 状态片、结论、分组

def test_excused_items_never_leave_the_chip_saying_just_done(tmp_path, switch):
    switch(True)
    conn, oid = _order(tmp_path)
    _confirm_inferred(conn, oid)
    answers.fill(conn, oid, "shape", "否", actor=_ACTOR)
    answers.fill(conn, oid, "cnc", "否", actor=_ACTOR)
    for key in ("salesman", "rebate", "fly_edge", "sealant"):
        answers.waive(conn, oid, key, actor=_ACTOR)
    _insert_rule(conn, _body("胶深（结构胶+铝隔条）"))
    res = _evaluate(conn, oid)
    assert (res.tally.missing, res.tally.conflict, res.tally.inferred) == (0, 0, 0)
    # 2026-10-19 起字色按「谁来补」分：必答的都齐了、被放过的另算，这一单还剩老清单里两项可不填的没收到
    # （客户开票信息、马克位置）→ 绿字「缺 2 项」，数的只是它们；「不算缺 5」照旧在悬停那一句里，被放过的绝不落到「齐了」
    optional = [r.spec.key for r in res.items
                if r.status in (MISSING, PARTIAL) and not r.spec.required and not r.excused_kind]
    assert len(optional) == 2 == res.tally.optional_missing
    assert res.chip() == ("缺 2 项", service.LEVEL_MINOR)
    assert "不算缺 5（按规则 1、人工 4）" in res.summary() and "可不填没收到 2" in res.summary()
    assert res.followup_text() == ""
    # 一项都没放过、可不填的也都填了时照旧只写「齐了」
    for key in ("salesman", "rebate", "fly_edge", "sealant", "seal_depth", *optional):
        answers.fill(conn, oid, key, "有", actor=_ACTOR)
    assert _evaluate(conn, oid).chip() == ("齐了", service.LEVEL_OK)


#: 工厂能不能做由 AI 照知识库判（2026-10-15）：这几条用例给一页公司知识，判断照「能做」存好（不调模型）
def _plant_pages():
    from bll.knowledge.model import Page

    return [Page(slug="plant", title="设备与加工能力", body="平钢化炉：长 400～22000，宽不超过 3600。", id="db:1",
                 kind="doc", feature="any", status="confirmed", owner="")]


def _judged(conn, oid):
    """评一次；工厂能不能做还没判过就照「能做」存一份（依据是那一页的原文），再评一次。"""
    from bll.inbox import capability_ai, evidence

    res = _evaluate(conn, oid)
    if res.capability_pending:
        data = evidence.load(conn, oid)
        job = capability_ai.prepare(data, res.items, res.products, inbox_settings(), pages=_plant_pages(),
                                    said=res.requirements)
        record = {"ok": True, "products": [{"product": n, "verdict": "ok",
                                            "reasons": [{"why": "尺寸在钢化炉范围内", "quote": "宽不超过 3600"}]}
                                           for n in job.products], "dropped": [], "pages": ["设备与加工能力"]}
        assert capability_ai.store(conn, oid, capability_ai.finish(record, job, data), inbox_settings())
        res = _evaluate(conn, oid)
    return res


def test_unasked_shape_and_drilling_keep_the_chip_off_done(tmp_path):
    conn, oid = _order(tmp_path)
    _confirm_inferred(conn, oid)
    for key in ("salesman", "rebate", "fly_edge", "sealant", "seal_depth", "shape", "cnc"):
        answers.waive(conn, oid, key, actor=_ACTOR)
    res = _judged(conn, oid)
    assert res.tally.missing == 0 and res.excused() == 7
    assert res.chip() == ("异形 / 钻铣没问到", service.LEVEL_CONFIRM)
    # 2026-10-15 用户「检查所有页面上的提醒文字，全删」：工厂判断那一行不再接「按不异形、不钻铣判的」
    assert "判的" not in res.capability.summary
    assert f"工厂判断：{res.capability.summary}" in res.summary()
    # 只放过「是否异形」：只说异形那一半
    answers.fill(conn, oid, "cnc", "否", actor=_ACTOR)
    one = _judged(conn, oid)
    assert one.chip() == ("异形没问到", service.LEVEL_CONFIRM)
    assert "没问到" not in one.capability.summary
    # 没有产品明细：工厂判断本来就判断不了
    bare = new_db(tmp_path / "bare")
    oid2 = add_order(bare)
    answers.waive(bare, oid2, "shape", actor=_ACTOR)
    nothing = _judged(bare, oid2)
    assert nothing.capability.summary == "没有产品明细，判断不了"


def test_the_row_below_an_excused_control_item_says_it_follows(tmp_path, switch):
    conn, oid = _order(tmp_path)
    plain = item(_evaluate(conn, oid), "shape_drawing")
    assert plain.status == PENDING and plain.note == "先要知道「是否异形」"
    answers.waive(conn, oid, "shape", "这家从来不做异形", actor=_ACTOR)
    res = _evaluate(conn, oid)
    sd = item(res, "shape_drawing")
    assert sd.status == PENDING and not sd.counts_as_missing          # 状态一个字不动
    assert sd.note == "「是否异形」这一单不算缺，这一项跟着不问"
    assert item(res, "fly_edge_drawing").note == "先要知道「飞边」"     # 飞边还算缺：下游照旧
    # 按收件规则放过的那样说
    answers.clear(conn, oid, "shape", actor=_ACTOR)
    switch(True)
    _insert_rule(conn, _body("是否异形", customer="某某门窗"))
    assert item(_evaluate(conn, oid), "shape_drawing").note == "「是否异形」按收件规则不算缺，这一项跟着不问"


def test_a_partial_excuse_keeps_the_rows_below_waiting():
    """「没收齐不算缺」只放宽了没收齐那一半：下游照旧要先知道读不出的那几行，说明不换。"""
    settings = inbox_settings()
    evs = [Evidence("customer", "某某门窗"), Evidence("product_detail", "料单 2 行"),
           Evidence("sizes", "2 行都有宽高", aspect="rows"),
           Evidence("process", "钢化单片", scope="10钢", lines=1),
           Evidence("process", "读不出：空", partial="1 行没写玻璃配置", scope="（没写配置）", lines=1)]
    items = checklist.resolve(checklist.load_specs(settings), evs, {}, settings["synonyms"], settings["negations"])
    by = {r.spec.key: r for r in items}
    assert by["process"].status == PARTIAL and by["sealant"].status == PENDING
    before = by["sealant"].note
    pol = policy.build([_page(1, _body("加工", "没收齐不算缺"))], settings=settings)
    policy.apply(items, pol, ["某某门窗"], {}, settings)
    assert by["process"].excused_kind == "rule" and by["process"].partial_ok
    service._follow_excused(items)                                     # noqa: SLF001
    assert by["sealant"].note == before == "「加工」还有几行没读出，要先知道"


def _page(pid, body):
    from bll.knowledge.model import Page

    return Page(slug=f"inbox-{pid}", title=f"规则{pid}", body=body, id=f"db:{pid}", db_id=pid, feature="inbox",
                kind="rule", status="confirmed", match_terms=(INBOX_SENTINEL,), updated_at="2026-10-04 09:00:00",
                updated_by=_WHO)


def test_excused_rows_get_their_own_group_after_received_and_it_starts_folded(tmp_path, switch):
    switch(True)
    conn, oid = _order(tmp_path)
    answers.waive(conn, oid, "rebate", "另谈", actor=_ACTOR)
    _insert_rule(conn, _body("客户开票信息", "算缺", customer="某某门窗"))      # 模板上可不填的：按客户收紧成算缺
    res = _evaluate(conn, oid)
    names = [n for n, _rows in res.groups()]
    assert names.index(service.EXCUSED_GROUP) == names.index("已收到") + 1
    groups = dict(res.groups())
    assert [r.spec.key for r in groups[service.EXCUSED_GROUP]] == ["rebate"]
    assert "invoice_info" in [r.spec.key for r in groups["没收到"]]           # 「没收到」按有效必答认
    assert "invoice_info" not in [r.spec.key for r in groups[service.REST_GROUP]]
    assert res.folded(service.EXCUSED_GROUP) and res.folded(service.REST_GROUP) and not res.folded("没收到")
    # 页签：「不算缺」那一组缺省收起，「没收到」展开
    from ui.widgets.inbox_panel import InboxPanel

    panel = InboxPanel()
    panel.show_result(res)
    tops = {panel.tree().topLevelItem(i).text(0): panel.tree().topLevelItem(i)
            for i in range(panel.tree().topLevelItemCount())}
    assert not tops["不算缺（1）"].isExpanded()
    assert next(v for k, v in tops.items() if k.startswith("没收到（")).isExpanded()
    panel.deleteLater()


# ======================================================================= 给小窗的数据

def test_customer_label_follows_the_standard_name_or_the_settled_customer(tmp_path):
    conn, oid = _order(tmp_path)
    assert _evaluate(conn, oid).customer_label == "某某门窗"
    conn.execute("INSERT INTO customers(name, aliases_json) VALUES(?, ?)", ("山东冠鲁玻璃有限公司", '["冠鲁"]'))
    conn.commit()
    guanlu = add_order(conn, order_no="JX2", customer="冠鲁")
    assert _evaluate(conn, guanlu).customer_label == "山东冠鲁玻璃有限公司"
    # 订单上没写客户：用合同需方（已着落的「客户名称」）；什么都没有就空着，不编一个
    blank = add_order(conn, order_no="JX3", customer="")
    add_contract(conn, blank, add_file(conn, blank, "合同3.xls", doc_kind="contract"), customer="某某幕墙有限公司")
    assert _evaluate(conn, blank).customer_label == "某某幕墙有限公司"
    nobody = add_order(conn, order_no="JX4", customer="")
    assert _evaluate(conn, nobody).customer_label == ""


def test_class_values_offer_only_settled_questionnaire_options(tmp_path):
    conn, oid = _order(tmp_path)
    assert _evaluate(conn, oid).class_values == {"process": ("中空",), "transport": ("客户自提",)}
    settings = inbox_settings()
    specs = checklist.load_specs(settings)
    base = [Evidence("customer", "某某门窗"), Evidence("product_detail", "料单 3 行"),
            Evidence("sizes", "3 行都有宽高", aspect="rows")]

    def values(evs):
        items = checklist.resolve(specs, base + evs, {}, settings["synonyms"], settings["negations"])
        return service._class_values(items, settings)                     # noqa: SLF001

    # 混单两种都摆；没收齐的按读出的几组；运输只是「提到了」（可推断）不摆
    assert values([Evidence("process", "中空", scope="a", lines=2), Evidence("process", "钢化单片", scope="b", lines=1),
                   Evidence("transport", "我司送货（附位置）", kind="inferred", fallback=True, rule="原文提到「运至」")]) \
        == {"process": ("中空", "钢化单片")}
    assert values([Evidence("process", "中空", scope="a", lines=2),
                   Evidence("process", "读不出：空", partial="1 行没写玻璃配置", scope="（没写配置）", lines=1)]) \
        == {"process": ("中空",)}
    # 对不上问卷选项的不摆（摆出来交上去，这一单自己反倒套不上）
    assert values([Evidence("process", "镀膜玻璃")]) == {}


# ======================================================================= 交上去的规则被驳回 / 关掉 / 删掉

@pytest.fixture
def reviewer(monkeypatch):
    """有「审核确认」与「维护 AI 规则」的人（张浩雨）。"""
    from bll.auth import caps
    from bll.auth.service import Identity

    ident = Identity("czzhy", "basic", "cloud", "jxqc", caps=(caps.KB_REVIEW, caps.RULES_EDIT))
    monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
    monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: "czzhy")
    return ident


def _propose(conn, oid, item_text, key, label):
    """照第 8 步的小窗交一条：交成待确认的收件规则（记着从哪一单交的），这一单也先不算缺（记着那条的编号）。"""
    from bll.rules import store                        # 2026-10-09 起规则在规则中心

    rule, bad = policy.parse_body(_body(item_text, why="本厂一律黑色结构胶"))
    assert rule is not None, bad
    page = policy.make_page(rule, updated_by="李群（czlq）", order="JX261001001")
    ok, said = store.add_page(conn, page, updated_by="李群（czlq）", order_id=oid)
    assert ok, said
    answers.waive(conn, oid, key, "本厂一律黑色结构胶", label=label, actor=_ACTOR, rule_id=page.db_id)
    return page


def test_a_rejected_rule_comes_back_to_the_order_it_was_proposed_from(tmp_path, switch, reviewer):
    from bll.rules import store                        # 2026-10-09 起规则在规则中心

    switch(True)
    conn, oid = _order(tmp_path)
    page = _propose(conn, oid, "封胶", "sealant", "封胶")
    pending = item(_evaluate(conn, oid), "sealant")
    assert pending.excused_kind == "manual"
    assert f"待审核：规则「{page.title}」（编号 {page.db_id}）" in pending.rule_notes
    said = store.reject_pending(conn, [page.db_id], updated_by=_WHO)
    assert said == (f"驳回了 1 条提议：「{page.title}」。 "
                    f"「{page.title}」是从 JX261001001 那一单交的，那一单的「封胶」还标着这一单不算缺。")
    res = _evaluate(conn, oid)
    sealant = item(res, "sealant")
    assert sealant.excused_kind == "manual"                  # 这一单的不算缺是人的意思，照旧在
    line = f"交的规则「{page.title}」（编号 {page.db_id}）已驳回"
    assert line in sealant.rule_notes and not sealant.pending_rules
    assert f"「封胶」这一单标过不算缺，{line}" in res.notes
    # 人撤回了这一单的不算缺：那一句跟着没了
    answers.clear(conn, oid, "sealant", actor=_ACTOR)
    assert not [n for n in _evaluate(conn, oid).notes if "交的规则" in n]


def test_a_hidden_or_deleted_rule_is_said_too(tmp_path, switch, reviewer):
    from bll.rules import store                        # 2026-10-09 起规则在规则中心

    switch(True)
    conn, oid = _order(tmp_path)
    page = _propose(conn, oid, "封胶", "sealant", "封胶")
    store.set_status(conn, [page.db_id], "confirmed", updated_by=_WHO)
    said = store.set_status(conn, [page.db_id], "hidden", updated_by=_WHO)
    assert said.startswith("已关掉 1 条")
    assert f"「{page.title}」是从 JX261001001 那一单交的，那一单的「封胶」还标着这一单不算缺。" in said
    assert f"交的规则「{page.title}」（编号 {page.db_id}）已关掉" in item(_evaluate(conn, oid), "sealant").rule_notes
    said = store.delete_pages(conn, [page.db_id], updated_by=_WHO)
    assert said.startswith("已删掉 1 条。 ") and "是从 JX261001001 那一单交的" in said
    assert f"交的规则「{page.title}」（编号 {page.db_id}）已删掉" in item(_evaluate(conn, oid), "sealant").rule_notes


def test_rules_from_nowhere_add_nothing_to_the_result(tmp_path, switch, reviewer):
    """不是从收件箱交的（没记单、这一单也没标）：驳回的结果照旧，一个字不多。"""
    from bll.rules import store                        # 2026-10-09 起规则在规则中心

    switch(True)
    conn, _oid = _order(tmp_path)
    rule, _bad = policy.parse_body(_body("封胶"))
    page = policy.make_page(rule)
    ok, _said = store.add_page(conn, page, updated_by=_WHO)
    assert ok
    assert store.reject_pending(conn, [page.db_id], updated_by=_WHO) == f"驳回了 1 条提议：「{page.title}」。"


# ======================================================================= 出岔子、开关

def test_a_failure_while_relaxing_falls_back_to_the_plain_checklist(tmp_path, monkeypatch):
    conn, oid = _order(tmp_path)
    answers.waive(conn, oid, "rebate", "另谈", actor=_ACTOR)

    def boom(*_a, **_k):
        raise RuntimeError("规则解析炸了")

    monkeypatch.setattr(policy, "apply", boom)
    res = _evaluate(conn, oid)
    assert res is not None and res.tally.missing == 7 and item(res, "rebate").excused_kind == ""
    assert "收件规则与这一单标的「不算缺」这一次没套上，按清单原样判" in res.notes
    assert all(r.required is None and not r.rule_notes for r in res.items)


def test_customer_names_are_looked_up_only_when_a_rule_names_a_customer(tmp_path, switch, monkeypatch):
    conn, oid = _order(tmp_path)
    _insert_rule(conn, _body("是否有返利"))
    _insert_rule(conn, _body("封胶", customer="某某门窗"), title="按客户")
    calls: list = []
    real = policy.customer_names

    def counted(*a, **k):
        calls.append(1)
        return real(*a, **k)

    monkeypatch.setattr(policy, "customer_names", counted)
    off = _evaluate(conn, oid)                                # 开关关着：一条规则都不读，客户名也不查
    assert not calls and off.tally.excused_rule == 0
    switch(True)
    on = _evaluate(conn, oid)
    assert calls and item(on, "sealant").excused_kind == "rule" and item(on, "rebate").excused_kind == "rule"
    calls.clear()
    delete_rules_titled(conn, "按客户")
    _evaluate(conn, oid)
    assert not calls                                          # 没有按客户的规则：不查


def test_given_rules_are_used_as_is_and_the_db_is_not_read_again(tmp_path, switch, monkeypatch):
    switch(True)
    conn, oid = _order(tmp_path)
    _insert_rule(conn, _body("是否有返利"))
    pol = policy.load(conn, settings=inbox_settings())

    def no_reading(*_a, **_k):
        raise AssertionError("给了规则就不该再读库")

    monkeypatch.setattr(policy, "load", no_reading)
    assert item(_evaluate(conn, oid, rules=pol), "rebate").excused_kind == "rule"
    empty = item(_evaluate(conn, oid, rules=policy.Policy()), "rebate")      # 给一份空的 = 不套任何公司规则
    assert empty.status == MISSING and empty.counts_as_missing
