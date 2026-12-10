"""绘图标准按公司存：「AI 规矩」里一条程序执行的规则（2026-12-02，手画图转绘 CAD）。

零联网；库是每条用例自己的临时 SQLite；标准用自造的中性夹具。
"""

from __future__ import annotations

from bll.dwg.draw import company, standard
from tests import draw_fixtures as fx


def _std(**over) -> dict:
    d = fx.standard()
    for path, value in over.items():
        d = standard.put(d, path.replace("__", "."), value)
    return d


def test_the_rule_type_is_registered_and_checked_by_the_standard_itself():
    from bll.rules import program

    assert program.TYPES[company.TYPE_CODE] == "绘图标准"
    assert program.validate(company.TYPE_CODE, _std()) == []
    assert program.validate(company.TYPE_CODE, {}) == ["绘图标准是空的"]
    assert program.validate(company.TYPE_CODE, _std(dim__tick="x"))        # 坏的一格存不进去
    title, body = program.render(company.TYPE_CODE, _std())
    assert title == "绘图标准：测试用标准" and standard.fingerprint(_std()) in body
    # 参数改了一格，正文就不一样（规则换没换版只看标题与正文）
    assert program.render(company.TYPE_CODE, _std(dim__tick=25.0))[1] != body
    assert "样例夹" in program.summary(company.TYPE_CODE, _std())


def test_saving_makes_it_live_and_the_next_read_gets_the_merged_standard():
    from bll.rules import store
    from bll.store import db

    conn = db.connect()
    try:
        assert company.state(conn).live is None and company.active() is None and not company.ready()
        ok, said = company.save(conn, _std(), note="从文件导入：标准.json")
        assert ok and said == company.SAVED_LIVE                 # 单机：审核确认在手上，当场生效
        st = company.state(conn)
        assert st.live is not None and st.name == "测试用标准" and st.live_no == 1 and st.pending is None
        assert "从文件导入：标准.json" in st.live_by
        rule = store.find_slot(conn, "", company.SLUG)
        assert rule.status == "confirmed" and rule.live.type_code == company.TYPE_CODE
        # 取的是本机快照里的那一份，并上了基线
        got = company.active()
        assert got is not None and got["dim"]["tick"] == 24.0 and got["hardware"]["样例夹"]["family"] == "door_clamp"
        assert company.ready()

        assert company.save(conn, _std()) == (True, company.NO_CHANGE)
        assert company.state(conn).live_no == 1

        ok, said = company.save(conn, _std(dim__tick=26.0))
        assert ok and said == company.SAVED_LIVE
        assert company.state(conn).live_no == 2 and company.active()["dim"]["tick"] == 26.0
        assert len(store.versions_of(conn, rule.id)) == 2          # 上一版留在历史里
    finally:
        conn.close()


def test_a_broken_standard_is_refused_with_the_reason():
    from bll.store import db

    conn = db.connect()
    try:
        ok, said = company.save(conn, _std(lines__glass__lw=41))
        assert not ok and said.startswith("绘图标准没存：") and "线宽" in said
        assert company.state(conn).live is None
    finally:
        conn.close()


def test_the_outward_standard_lives_in_its_own_slot():
    from bll.rules import store
    from bll.store import db

    conn = db.connect()
    try:
        ok, said = company.save(conn, _std(), which="out", note="从文件导入：对外.json")
        assert ok and said == company.OUT_SAVED_LIVE
        st = company.state(conn, which="out")
        assert st.live is not None and st.live_no == 1 and "对外.json" in st.live_by
        assert company.state(conn).live is None, "对内那一条不受影响"
        rule = store.find_slot(conn, "", company.SLUG_OUT)
        assert rule is not None and rule.status == "confirmed" and rule.live.type_code == company.TYPE_CODE
        assert "对外绘图标准" in rule.live.title
        assert company.save(conn, _std(), which="out") == (True, company.OUT_NO_CHANGE)
        # 坏标准同样拦（对外那一条的报错带名字）
        ok, said = company.save(conn, _std(lines__glass__lw=41), which="out")
        assert not ok and said.startswith("对外绘图标准没存：")
    finally:
        conn.close()


def test_the_snapshot_tells_the_two_standards_apart():
    from bll.knowledge.model import Page

    def page(slug, tick):
        return Page(slug=slug, title="t", body="b", kind="rule", owner="", status="confirmed", source="db",
                    extra={"enforce": "program", "type_code": company.TYPE_CODE, "params": _std(dim__tick=tick)})

    pages = [page(company.SLUG, 31.0), page(company.SLUG_OUT, 32.0)]
    assert company.active(pages=pages, which="in")["dim"]["tick"] == 31.0
    assert company.active(pages=pages, which="out")["dim"]["tick"] == 32.0
    assert company.active(pages=[page(company.SLUG_OUT, 32.0)], which="in") is None


def test_without_review_rights_it_waits_and_nothing_goes_live(monkeypatch):
    from bll.auth import caps
    from bll.store import db

    real = caps.has
    monkeypatch.setattr(caps, "has", lambda cap, ident=None: False if cap == caps.KB_REVIEW else real(cap, ident))
    conn = db.connect()
    try:
        ok, said = company.save(conn, _std())
        assert ok and said == company.SAVED_PENDING
        st = company.state(conn)
        assert st.live is None and st.pending is not None and st.pending_ref.startswith("ver:")
        assert company.active() is None
    finally:
        conn.close()


def test_only_a_confirmed_company_wide_rule_counts(monkeypatch):
    from bll.knowledge.model import Page

    def page(status="confirmed", owner="", params=None):
        return Page(slug=company.SLUG, title="t", body="b", kind="rule", owner=owner, status=status, source="db",
                    extra={"enforce": "program", "type_code": company.TYPE_CODE, "params": params or _std()})

    assert company.active(pages=[page()])["name"] == "测试用标准"
    assert company.active(pages=[page(status="pending")]) is None
    assert company.active(pages=[page(owner="某人")]) is None
    assert company.active(pages=[page(params=_std(dim__tick="x"))]) is None
    assert company.active(pages=[]) is None


def test_it_stays_out_of_the_audit_the_assistant_and_other_categories():
    from bll.knowledge import listing
    from bll.knowledge.model import Page
    from bll.rules import assistant, audit

    page = Page(slug=company.SLUG, title="绘图标准：X", body="b", kind="rule", feature="format", layout="drawing",
                status="confirmed", source="db",
                extra={"enforce": "program", "type_code": company.TYPE_CODE, "params": _std()})
    assert audit.ai_batch([page]) == []
    assert company.TYPE_CODE not in assistant.catalog()["type"]
    assert (company.FILTER_KEY, "绘图标准") in listing.feature_choices(True)
    assert (company.FILTER_KEY, "绘图标准") not in listing.feature_choices(False)
    assert listing.feature_hit(page, company.FILTER_KEY) and not listing.feature_hit(page, "format")
    assert listing.feature_hit(page, "")
    assert listing.row_values(page, True)[1] == "绘图标准"


def test_the_copy_tool_never_carries_one_companys_standard_to_another():
    import sqlite3

    from tools import copy_company_rules as tool

    dst = sqlite3.connect(":memory:")
    dst.row_factory = sqlite3.Row
    dst.execute("CREATE TABLE rules(id INTEGER PRIMARY KEY, owner TEXT, slug TEXT, live_version_id INTEGER)")
    src = [{"id": 1, "slug": company.SLUG, "title": "绘图标准：X", "body": "b", "type_code": company.TYPE_CODE,
            "feature": "format"},
           {"id": 2, "slug": "别的", "title": "别的规则", "body": "b", "type_code": "", "feature": "format"}]
    copy, _same, held = tool.plan(src, dst)
    assert [r["slug"] for r in copy] == ["别的"]
    assert held == ["「绘图标准：X」是那一家自己的绘图标准，不抄"]
