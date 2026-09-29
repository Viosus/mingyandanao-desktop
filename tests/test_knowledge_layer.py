"""公司知识层（`bll/knowledge/`，2026-09-26「prompt wiki 还是 RAG」评估拍板的第一层）。

锁六件事：
1. 装配是**确定性**的：同一份输入两次得到同一份 `included`；挑选只按键等值匹配；
2. 预算**整页取舍**、「必带」不裁、裁掉的页要在 `note` 里点名（静默少接一段是假成功）；
3. 客户 / 命中词的页**只在原文里真出现了它们时才带**；版式页只在转格式且版式对得上时带；
4. 库里的页按 (owner, slug) 盖住随程序发的页、`hidden` 关掉它；pending 与别人的个人页不进；
5. 表没建 / 没连接时退到本机快照并说清；快照过旧要说一句；
6. `knowledge_pages` / `knowledge_vectors` 是可选表（不进必需名单）、DDL 与 GRANT 都给到管理员。
全程 mock 模型、临时库；快照与回执由 conftest 指到临时目录。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.knowledge import assemble as A  # noqa: E402
from bll.knowledge import knowledge_log, lint, pagefile, snapshot, sources, store  # noqa: E402
from bll.knowledge.model import Page, normalize, validate_keys  # noqa: E402
from bll.store import db  # noqa: E402


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "erpf.db"))
    yield c
    c.close()


def _page(slug: str, title: str = "", body: str = "正文一句", **kw) -> Page:
    p = Page(slug=slug, title=title or slug, body=body, source="db", id=f"db:{slug}")
    for k, v in kw.items():
        setattr(p, k, v)
    return normalize(p)


def _ctx(**kw) -> A.Context:
    base = {"feature": "format", "layout": "contract", "owner": ""}
    base.update(kw)
    return A.Context(**base)


# ---------------------------------------------------------------- 页模型

def test_normalize_maps_aliases_and_validate_speaks_chinese() -> None:
    p = Page(slug="", title=" 抬头 ", body=" 正文 ", layout="contract_flat", priority="must")
    normalize(p)
    assert p.slug and p.title == "抬头" and p.layout == "contract" and p.priority == 3
    bad = validate_keys(Page(slug="x", title="", body="", feature="nope"))
    assert any("标题" in b for b in bad) and any("正文" in b for b in bad)
    assert any("适用" in b and "nope" in b for b in bad)


# ---------------------------------------------------------------- md 解析

def test_pagefile_round_trip_keeps_keys_and_body() -> None:
    pages = [
        _page("a", "甲", "第一行\n第二行", feature="format", layout="contract", kind="profile",
              customer="青岛锦绣前程节能玻璃有限公司", match_terms=("青岛锦绣", "锦绣前程节能"),
              priority=3, source_ref="样本 1 份"),
        _page("b", "乙", "只有一行", feature="check", stage="check", kind="case", priority=1),
    ]
    text = pagefile.build(pages, head="# 头\n说明")
    got, problems = pagefile.parse(text, source="db")
    assert problems == []
    assert [(p.slug, p.title, p.body) for p in got] == [(p.slug, p.title, p.body) for p in pages]
    a = got[0]
    assert (a.feature, a.layout, a.kind, a.priority) == ("format", "contract", "profile", 3)
    assert a.customer == "青岛锦绣前程节能玻璃有限公司"
    assert a.match_terms == ("青岛锦绣", "锦绣前程节能")
    b = got[1]
    assert (b.feature, b.stage, b.kind, b.priority) == ("check", "check", "case", 1)


def test_pagefile_accepts_chinese_and_english_labels_and_skips_bad_pages() -> None:
    text = ("## ok 好页\n- 适用：format\n- 版式：合同\n- 级别：must\n正文\n\n"
            "## bad 坏页\n- 适用：火星\n正文\n\n"
            "## empty 空页\n- 适用：chat\n")
    pages, problems = pagefile.parse(text, source="shipped", file_label="t")
    assert [p.slug for p in pages] == ["ok"]
    assert pages[0].id == "shipped:t/ok" and pages[0].layout == "contract" and pages[0].priority == 3
    assert len(problems) == 2
    assert any("bad" in s and "适用" in s for s in problems)
    assert any("empty" in s and "正文" in s for s in problems)


def test_export_import_keeps_origin_line_and_bom() -> None:
    text = pagefile.export_text([_page("x", "某页", "正文")], who="张三")
    got, problems, origin = pagefile.parse_export("\ufeff" + text)
    assert problems == [] and len(got) == 1 and got[0].slug == "x"
    assert "张三" in origin


def test_shipped_seed_files_parse_clean() -> None:
    pages, problems = sources.load_shipped()
    assert problems == [], problems
    assert any(p.id.startswith("shipped:") for p in pages)
    # 种子页的正文不带金额 / 面积数字（知识页只管写法与取舍，铁律 2 / 3）
    for p in pages:
        assert not lint._MONEY_RE.search(p.body), p.id


# ---------------------------------------------------------------- 装配

def test_assemble_is_deterministic_and_matches_keys_only() -> None:
    pages = [
        _page("any-fmt", feature="format", layout="any"),
        _page("contract-only", feature="format", layout="contract"),
        _page("order-only", feature="format", layout="order"),
        _page("chat-only", feature="chat"),
        _page("pending", feature="format", status="pending"),
    ]
    one = A.assemble(_ctx(), pages=pages)
    two = A.assemble(_ctx(), pages=list(reversed(pages)))
    assert one.included == two.included
    assert set(one.included) == {"db:any-fmt", "db:contract-only"}
    assert one.omitted == [] and one.note == ""
    assert A.HEAD in one.text and "〔db:contract-only〕" in one.text
    # 版式页排在「都适用」前面（具体度高的在前）
    assert one.included == ["db:contract-only", "db:any-fmt"]


def test_customer_pages_only_when_their_words_appear_in_the_probe() -> None:
    pages = [
        _page("jx", customer="青岛锦绣前程节能玻璃有限公司", match_terms=("青岛锦绣",)),
        _page("gl", customer="山东冠鲁", match_terms=("冠鲁",)),
    ]
    got = A.assemble(_ctx(text_probe="下单资料-青岛沐鑫家居，盖章：青岛锦绣前程节能玻璃有限公司"), pages=pages)
    assert got.included == ["db:jx"]
    assert got.probe_hits == {"db:jx": ["青岛锦绣前程节能玻璃有限公司", "青岛锦绣"]}
    # 全角 / 大小写差异也认（同 Ctrl+K 的 _fold）
    got = A.assemble(_ctx(text_probe="ＳＨＡＮＤＯＮＧ 冠鲁"), pages=pages)
    assert got.included == ["db:gl"]
    # 一个都没出现：客户页一页不带
    assert A.assemble(_ctx(text_probe="无关的原文"), pages=pages).included == []
    # 调用方直接给客户名也算
    assert A.assemble(_ctx(customers=("山东冠鲁",)), pages=pages).included == ["db:gl"]


def test_budget_drops_whole_pages_keeps_must_and_says_so() -> None:
    long_body = "字" * 400
    pages = [
        _page("must", "必带的", long_body, priority=3),
        _page("p2a", "应带甲", long_body, priority=2),
        _page("p2b", "应带乙", long_body, priority=2),
        _page("p1", "提示丙", "短", priority=1),
    ]
    cfg = {"budget_chars": {"format": 500}}
    got = A.assemble(_ctx(), cfg=cfg, pages=pages)
    assert "db:must" in got.included                       # 必带不裁
    assert "db:p2a" in got.included and "db:p2b" in got.omitted   # 整页取舍
    assert "db:p1" in got.included                         # 装不下的跳过、后面短的继续试
    assert "为省篇幅略去 1 页" in got.note and "应带乙" in got.note
    assert "budget_chars" not in got.note                  # 2026-09-28 铁律 12：不指去配置文件
    assert got.budget == 500


def test_layout_and_drawing_pages_apply_only_to_format() -> None:
    pages = [_page("c", layout="contract"), _page("d", layout="drawing"), _page("g", layout="any")]
    assert A.assemble(A.Context(feature="chat", owner=""), pages=pages).included == ["db:g"]
    assert A.assemble(_ctx(layout=""), pages=pages).included == ["db:g"]
    assert A.assemble(_ctx(layout="contract_flat"), pages=pages).included == ["db:c", "db:g"]
    assert A.assemble(_ctx(layout="order", drawing=True), pages=pages).included == ["db:d", "db:g"]


def test_stage_and_doc_kind_filters_and_maintenance_sees_all() -> None:
    pages = [_page("g", stage="global"), _page("q", stage="quote"), _page("k", doc_kind="contract")]
    normal = A.assemble(A.Context(feature="chat", stage="check", owner=""), pages=pages)
    assert normal.included == ["db:g"]
    maint = A.assemble(A.Context(feature="chat", stage="check", mode="maintenance", owner=""),
                       pages=pages)
    assert set(maint.included) == {"db:g", "db:q"}
    chk = A.assemble(A.Context(feature="check", doc_kinds=("contract",), owner=""), pages=pages)
    assert set(chk.included) == {"db:g", "db:k"}


def test_other_peoples_personal_pages_stay_out() -> None:
    pages = [_page("mine", owner="张三"), _page("his", owner="李四"), _page("co", owner="")]
    got = A.assemble(_ctx(owner="张三"), pages=pages)
    assert set(got.included) == {"db:mine", "db:co"}


# ---------------------------------------------------------------- 来源合成

def test_db_pages_override_shipped_by_slug_and_hidden_removes_them() -> None:
    shipped = [Page(slug="s1", title="随包", body="旧正文", source="shipped", id="shipped:f/s1"),
               Page(slug="s2", title="随包二", body="正文", source="shipped", id="shipped:f/s2")]
    dbp = [_page("s1", "库里改过的", "新正文"), _page("s2", status="hidden")]
    got = sources.merge(shipped, dbp)
    assert [p.id for p in got] == ["db:s1"]
    assert got[0].body == "新正文"


# ---------------------------------------------------------------- 本机文件（2026-09-28）
# 用户：「这个软件不只是给锦绣前程用的，注意写死的内容的边界，不能影响到别的公司使用」。
# 某一家厂自己的页（红章对照这类）在公司库那张表建好之前放在数据盘 config 下——
# 那只在这一台机器上，界面上必须说「本机文件」，不许说「随程序发」。

_LOCAL_TEXT = """# 本厂自己的知识（只在这台机器上）

## stamp-names 某客户：红章上的字样与全称
- 适用：转格式
- 类型：客户档案
- 级别：应带
章上认出某个简称的，需方写全称。
"""


def _write_local(name: str, text: str) -> Path:
    from bll import config as cfg_mod

    path = cfg_mod.user_config_dir() / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_pages_on_the_data_disk_are_local_not_shipped() -> None:
    from bll.knowledge.model import SOURCE_ZH

    _write_local("prompt_knowledge_本厂客户.md", _LOCAL_TEXT)
    pages, problems = sources.load_shipped()
    assert problems == [], problems
    mine = [p for p in pages if p.slug == "stamp-names"]
    assert len(mine) == 1
    page = mine[0]
    assert page.source == "local" and page.id == "local:本厂客户/stamp-names"
    assert SOURCE_ZH[page.source] == "本机文件"
    # 仓库里随程序发的那几份仍然是 shipped
    others = [p for p in pages if p is not page]
    assert others and all(p.source == "shipped" for p in others)
    # 装配照常带它，记账用的就是这个 id
    got = A.assemble(_ctx(), pages=sources.merge(pages, []))
    assert page.id in got.included
    # 库里同 slug 的页照样盖住它、hidden 照样关掉它（同随包页的规矩）
    assert [p.id for p in sources.merge([page], [_page("stamp-names", "库里的")])] == ["db:stamp-names"]
    assert sources.merge([page], [_page("stamp-names", status="hidden")]) == []


def test_a_data_disk_copy_of_a_shipped_file_wins_and_is_labelled_local() -> None:
    """同名文件以数据盘那份为准——那份才是这台机器真在用的，所以它的页是本机文件。"""
    shipped_before, _ = sources.load_shipped()
    shipped_labels = {p.id.split(":", 1)[1].split("/", 1)[0] for p in shipped_before}
    assert "cases" in shipped_labels
    _write_local("prompt_knowledge_cases.md", _LOCAL_TEXT)
    pages, problems = sources.load_shipped()
    assert problems == [], problems
    from_cases = [p for p in pages if p.id.split(":", 1)[1].startswith("cases/")]
    assert [p.id for p in from_cases] == ["local:cases/stamp-names"]


def test_a_data_disk_config_that_is_the_repo_config_still_counts_as_shipped(monkeypatch) -> None:
    from bll import config as cfg_mod

    monkeypatch.setattr(cfg_mod, "user_config_dir", lambda: cfg_mod._CONFIG_DIR)   # noqa: SLF001
    pages, _ = sources.load_shipped()
    assert pages and all(p.source == "shipped" for p in pages)


def test_a_broken_local_file_is_named_as_local_without_a_class_name(monkeypatch, tmp_path) -> None:
    _write_local("prompt_knowledge_坏的.md", "## bad 一页\n- 适用：没有这个功能\n正文\n")
    pages, problems = sources.load_shipped()
    assert any(b.startswith("本机数据盘上的 坏的 ## bad") for b in problems), problems
    _all, status = sources.load_pages(None, owner="")
    assert status["shipped"].startswith("知识文件里有几页没接进去") and "本机数据盘上的" in status["shipped"]
    # 读不出来的那份：只说哪一份没接进去，异常类名只进日志（铁律 6）
    gone = tmp_path / "prompt_knowledge_不在了.md"
    monkeypatch.setattr(sources, "knowledge_files", lambda: [(gone, "local")])
    pages, problems = sources.load_shipped()
    assert pages == [] and problems == ["本机数据盘上的 prompt_knowledge_不在了.md 读不出来，这一份没接进去"]


def test_missing_table_falls_back_to_snapshot_and_names_the_table(conn) -> None:
    class _Boom:
        def execute(self, *_a, **_k):
            raise RuntimeError("1146 Table 'jx.erpf_knowledge_pages' doesn't exist")

    snapshot.write([_page("snap", "快照里的")])
    pages, why, how = sources.load_db(_Boom(), "")
    assert how == "snapshot" and [p.slug for p in pages] == ["snap"]
    assert "erpf_knowledge_pages" in why and "存不进去" in why
    assert "请管理员" not in why and "装机与部署" not in why      # 2026-09-28 铁律 12：只说原因
    # 表没建又没快照：一页没有，原因照说
    snapshot.path().unlink()
    pages, why, how = sources.load_db(_Boom(), "")
    assert how == "none" and pages == [] and "erpf_knowledge_pages" in why


def test_without_a_connection_the_snapshot_is_used_and_staleness_is_said(monkeypatch) -> None:
    snapshot.write([_page("snap", "快照里的")])
    pages, why, how = sources.load_db(None, "")
    assert how == "snapshot" and [p.slug for p in pages] == ["snap"] and why == ""
    # 快照过旧要说一句
    body = json.loads(snapshot.path().read_text(encoding="utf-8"))
    body["taken_at"] = "2020-01-01 00:00:00"
    snapshot.path().write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    pages, why, how = sources.load_db(None, "")
    assert how == "snapshot" and "快照" in why and "2020-01-01" in why
    # 没快照没连接：什么都没有，也不报错
    snapshot.path().unlink()
    assert sources.load_db(None, "") == ([], "", "none")


def test_reading_from_the_db_refreshes_the_snapshot(conn) -> None:
    p = _page("live", "库里的")
    ok, _said = store.add_page(conn, p)
    assert ok
    store.set_status(conn, [p.db_id], "confirmed")
    pages, why, how = sources.load_db(conn, "")
    assert how == "db" and why == "" and [x.slug for x in pages] == ["live"]
    got, taken = snapshot.read()
    assert [x.slug for x in got] == ["live"] and taken


# ---------------------------------------------------------------- 库存取

def test_store_round_trip_and_update_goes_back_to_pending(conn) -> None:
    p = _page("r1", "一页", "正文", feature="format", layout="order", match_terms=("甲", "乙"),
              status="pending")
    ok, said = store.add_page(conn, p, updated_by="张三")
    assert ok and "待确认" in said and p.db_id
    got, why = store.list_pages(conn, owner="")
    assert why == "" and len(got) == 1
    assert got[0].match_terms == ("甲", "乙") and got[0].status == "pending"
    assert store.load_for_prompt(conn, "")[0] == []           # pending 不进提示词
    assert "已确认" in store.set_status(conn, [p.db_id], "confirmed")
    assert [x.slug for x in store.load_for_prompt(conn, "")[0]] == ["r1"]
    p.body = "改过的正文"
    ok, said = store.update_page(conn, p.db_id, p)
    assert ok and "待确认" in said
    assert store.load_for_prompt(conn, "")[0] == []
    # 同 owner 下 slug 撞了自动补后缀，不覆盖
    ok, _ = store.add_page(conn, _page("r1", "另一页", "正文"))
    assert ok and {x.slug for x in store.list_pages(conn, owner="")[0]} == {"r1", "r1-2"}
    assert "已删除 2 页" in store.delete_pages(conn, [x.db_id for x in store.list_pages(conn, owner="")[0]])


def test_store_import_skips_duplicates_and_lands_pending(conn) -> None:
    kept, skipped, said = store.import_pages(conn, [_page("i1"), _page("i2")], owner="")
    assert (kept, skipped) == (2, 0) and "待确认" in said
    kept, skipped, said = store.import_pages(conn, [_page("i1"), _page("i3")], owner="")
    assert (kept, skipped) == (1, 1) and "跳过 1 页" in said


def test_store_missing_table_is_named_never_swallowed() -> None:
    class _Boom:
        def execute(self, *_a, **_k):
            raise RuntimeError("no such table: knowledge_pages")

        executemany = execute

    pages, why = store.list_pages(_Boom(), owner="")
    assert pages == [] and "erpf_knowledge_pages" in why
    ok, said = store.add_page(_Boom(), _page("x"))
    assert not ok and "erpf_knowledge_pages" in said
    assert "erpf_knowledge_pages" in store.set_status(_Boom(), [1], "confirmed")
    # 别的错原样报，不冒充「表没建」
    class _Other:
        def execute(self, *_a, **_k):
            raise RuntimeError("connection lost")

        executemany = execute

    pages, why = store.list_pages(_Other(), owner="")
    # 0.9.0 放行审：原先把异常类名拼进这句（铁律 6 只许进日志）；现在只说没成、请稍后再试
    assert "erpf_knowledge_pages" not in why and "没成" in why
    assert "RuntimeError" not in why


def test_promote_rule_entry_makes_a_pending_company_page(monkeypatch, tmp_path) -> None:
    """规则窗「升为公司规矩」：自己连缺省库、落一页公司共享的待确认页；个人那份不动。"""
    path = tmp_path / "erpf.db"
    monkeypatch.setattr(db, "default_db_path", lambda: path)
    said = store.promote_rule_entry("contract", "需方怎么认", "一、需方看红章。")
    assert "待确认" in said and "个人规矩不动" in said
    c = db.connect(str(path))
    try:
        got, _ = store.list_pages(c, owner="")
    finally:
        c.close()
    assert len(got) == 1 and got[0].layout == "contract" and got[0].status == "pending"
    assert got[0].feature == "format" and got[0].owner == "" and "升上来" in got[0].source_ref
    # common 那一节 → 都适用
    store.promote_rule_entry("common", "日期写法", "二、日期写成 2026 年 09月 18日。")
    c = db.connect(str(path))
    try:
        layouts = {p.slug: p.layout for p in store.list_pages(c, owner="")[0]}
    finally:
        c.close()
    assert layouts["日期写法"] == "any"


# ---------------------------------------------------------------- 表是可选的

def test_tables_are_optional_and_in_the_admin_ddl() -> None:
    for name in ("knowledge_pages", "knowledge_vectors"):
        assert name in db._OPTIONAL_TABLES          # noqa: SLF001
        assert name not in db._TABLES               # noqa: SLF001
    schema = db.mysql_schema("erpf_")
    names = [n for n, _ddl in schema["tables"]]
    assert "knowledge_pages" in names and "knowledge_vectors" in names
    idx = {n for n, _t, _s in schema["indexes"]}
    assert {"idx_kpages_owner_slug", "idx_kpages_status", "idx_kvec_page"} <= idx
    extra = schema["extra"]
    assert extra and extra[0][0] == "ft_kpages_text" and "WITH PARSER ngram" in extra[0][2]
    assert "erpf_knowledge_pages" in extra[0][2]


def test_sqlite_builds_the_optional_tables(conn) -> None:
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"knowledge_pages", "knowledge_vectors"} <= names


# ---------------------------------------------------------------- lint 与回执

def test_lint_flags_refs_money_taken_cells_and_oversize() -> None:
    pages = [
        _page("ref", "互指", "按上面第四条排好", feature="format"),
        _page("money", "钱", "合同价 93395.15 元照这个写", feature="format"),
        _page("taken", "合计", "合计金额要写在最后一行", feature="format"),
        _page("big", "太长", "字" * 4000, feature="check", priority=2),
        _page("fine", "好页", "需方看红章上的全称", feature="format"),
    ]
    notes = lint.lint_pages(pages)
    said = " ".join(n.where + n.what for n in notes)
    assert "「互指」" in said and "第四条" in said
    assert "「钱」" in said and "93395.15 元" in said
    assert "「合计」" in said and "由程序" in said
    assert "「太长」" in said and "预算" in said
    assert "「好页」" not in said
    assert lint.say([]) == "" and "要注意的" in lint.say(notes)
    assert "照样可以保存" not in lint.say(notes)          # 2026-09-28 铁律 12：只说哪几处可能不生效


def test_knowledge_log_writes_jsonl_and_never_raises(monkeypatch) -> None:
    path = knowledge_log.record(feature="chat", included=["db:1"], omitted=["db:2"], chars=12,
                                budget=3000, legacy=["rules:common"], note="裁了一页",
                                probe_hits={"db:1": ["冠鲁"]})
    assert path is not None and path.is_file()
    row = json.loads(path.read_text(encoding="utf-8-sig").splitlines()[-1])
    assert row["功能"] == "chat" and row["带了哪几页"] == ["db:1"] and row["为省篇幅略去"] == ["db:2"]
    assert row["既有来源"] == ["rules:common"] and row["命中词"] == {"db:1": ["冠鲁"]}
    monkeypatch.setattr(knowledge_log, "log_path", lambda: Path("Z:/不存在/x.log"))
    assert knowledge_log.record(feature="chat", included=[], omitted=[], chars=0, budget=0) is None


# ---------------------------------------------------------------- 0.9.0 放行审：没有那张表的权限（1142）

def _denied_conn(select_denied: bool = False):
    """应用账号没有那张表的权限：MySQL 回 1142（表在不在都一样，它先查权限再开表）。
    `select_denied=False` 是整库授了 SELECT 的共库（读得到、写被拒），`True` 是逐表授权、那张表一个都没授。"""
    import pymysql.err

    class _Denied:
        def execute(self, sql, *_a, **_k):
            verb = sql.lstrip().split(None, 1)[0].upper()
            if verb == "SELECT" and not select_denied:
                class _Cur:
                    def fetchall(self):
                        return []

                    def fetchone(self):
                        return None
                return _Cur()
            raise pymysql.err.OperationalError(
                1142, f"{verb} command denied to user 'app'@'10.0.0.1' for table 'erpf_knowledge_pages'")

        executemany = execute

        def commit(self):
            pass

    return _Denied()


def test_a_denied_write_says_what_failed_and_why_without_a_class_name() -> None:
    ok, said = store.add_page(_denied_conn(), _page("g1", "没授权"))
    assert not ok and said.startswith("没存进公司库：") and store.DENIED_SAID in said
    assert "OperationalError" not in said and "1142" not in said
    assert "已经建了" not in said                                        # 1142 不能证明表在
    assert store.set_status(_denied_conn(), [1], "confirmed").startswith("没改成：")
    assert store.delete_pages(_denied_conn(), [1]).startswith("没删成：")


def test_a_denied_read_never_says_nothing_was_saved() -> None:
    """逐表授权的库上，读也会撞 1142——那时不许说「没存进去」（人什么都没存）。"""
    pages, why = store.list_pages(_denied_conn(select_denied=True), owner="")
    assert pages == [] and why.startswith("从公司库读知识页没成：") and store.DENIED_SAID in why
    assert "存进" not in why and "已经建了" not in why
    pages, why = store.load_for_prompt(_denied_conn(select_denied=True), "")
    assert pages == [] and store.DENIED_SAID in why


def test_import_stops_and_says_why_instead_of_counting_skips() -> None:
    """原先把 add_page 的那句扔掉、数成「跳过 N 页（已有同名的页，或键不合法）」，人会去翻文件找重名。"""
    pages = [_page("i1", "一"), _page("i2", "二"), _page("i3", "三")]
    kept, skipped, said = store.import_pages(_denied_conn(), pages)
    assert kept == 0 and skipped == 3
    assert store.DENIED_SAID in said and "已有同名" not in said


def test_the_missing_table_sentence_does_not_claim_pages_are_kept_locally() -> None:
    """表没建时新写的页哪儿都没存（快照只照抄库里读到的页）——不许再说「只在这台机器上」。"""
    assert "只在" not in store.MISSING_SAID and "存不进去" in store.MISSING_SAID


def test_any_other_db_error_says_it_failed_without_the_class_name() -> None:
    class _Other:
        def execute(self, *_a, **_k):
            raise ValueError("连接被重置")

        executemany = execute

    ok, said = store.add_page(_Other(), _page("o1", "别的错"))
    assert not ok and said.startswith("没存进公司库") and "ValueError" not in said
    assert "日志" not in said                         # 装出来的程序没有日志文件，不许指去那儿
    assert store.list_pages(_Other())[1] == "从公司库读知识页没成。"      # 铁律 12：不接「稍后再试 / 联系管理员」
