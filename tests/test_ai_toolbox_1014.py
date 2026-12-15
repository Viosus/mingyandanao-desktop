# -*- coding: utf-8 -*-
"""明言AI 接上应用里其余功能、删除放开、规则在普通对话里确认、读表与改表放开上限（2026-10-14）。

由来：用户 2026-10-14 核对明言AI 的六条能力之后拍板：「删除要放开到所有，可以推翻 9.04 的那一条，用户确定就行。
普通对话里有审核权限的人可以直接确认规则。若依的工具全删。」外加核对时说定要补的：全库找文件、公司知识与规则
看得全、一次把要改的改完、用法问题按使用手册答。

锁：
- 全库找文件（search_files）按文件名 / 客户 / 单据类型 / 日期筛、能翻页、不交本机路径；
- 填改订单号（2026-10-23 起原先的「换合同号」）、改单据类型、删对话（不删眼前这个）走与界面同一个函数；确认卡上那一句（`ToolSpec.brief`）说清动的是什么；
- 规则：普通对话里看得见确认 / 驳回 / 关掉 / 重新打开 / 改 / 删（按权限），「我自己」的规则交了就生效，
  有审核权限的人带 confirm_now 一张卡交完就生效、没有的照旧待确认；
- 公司知识：kb_page_search 连知识文件里的页一起找、能翻页，kb_page_get 读全文（长的分段），kb_page_delete 删库里的页；
- read_file / excel_read 读不完能接着读；excel_set_cells 一次几千格、确认卡逐格摆原值与新值；
- 一句话里最多调几次模型由 ai_routing.yaml 的 max_tool_rounds 定（缺省 20）；
- chat_service 弹卡前调 `ToolSpec.brief`（2026-12-06 起，原先是 `preview`），那一句进卡片；它出错不拦卡；
- 若依的三个工具不在了。
身份钉在 `bll.auth.caps._identity`，库是临时 SQLite。
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from bll.ai import kb_tools, library_tools, tools
from bll.auth import caps
from bll.auth.service import Identity


def _who(*granted, user="sales", membership="basic"):
    return Identity(user, membership, "cloud", "jxqc", caps=tuple(granted))


@pytest.fixture
def as_user(monkeypatch):
    def use(ident):
        monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: ident.username)
    return use


@pytest.fixture
def conn(tmp_path):
    from bll.store import db

    c = db.connect(tmp_path / "toolbox.db")
    yield c
    c.close()


def _file(conn, name, *, kind="material_list", order_id=None, created="2026-10-01 09:00:00"):
    cur = conn.execute("INSERT INTO files(sha256, src_path, doc_kind, order_id, created_at) VALUES(?,?,?,?,?)",
                       (name, f"D:/客户/{name}", kind, order_id, created))
    conn.commit()
    return int(cur.lastrowid)


def _order(conn, no, customer="冠鲁"):
    cur = conn.execute("INSERT INTO orders(order_no, customer) VALUES(?,?)", (no, customer))
    conn.commit()
    return int(cur.lastrowid)


# ---------------------------------------------------------------- 若依工具删了

def test_the_ruoyi_tools_are_gone():
    for name in ("sync_crm", "get_customer_finance", "get_receivables"):
        assert name not in tools.TOOLS, name
    import importlib.util

    # 2026-10-14 第二轮：若依整套删了（用户「若依相关的都可以删了」），bll/erp_link 整个包都不在了
    assert importlib.util.find_spec("bll.erp_link") is None


# ---------------------------------------------------------------- 全库找文件

def test_search_files_finds_by_name_customer_kind_and_date(conn):
    oid = _order(conn, "JX260101001", "冠鲁")
    a = _file(conn, "冠鲁合同.pdf", kind="contract", order_id=oid, created="2026-09-01 10:00:00")
    b = _file(conn, "米兰料单.xls", kind="material_list", created="2026-10-02 10:00:00")
    got = json.loads(library_tools.search_files(conn, {"keyword": "合同"}))
    assert [f["file_id"] for f in got["文件"]] == [a]
    assert got["文件"][0]["客户"] == "冠鲁" and got["文件"][0]["单据类型"] == "合同"
    assert "D:/客户" not in json.dumps(got, ensure_ascii=False), "不交本机路径"
    got = json.loads(library_tools.search_files(conn, {"customer": "冠鲁"}))
    assert [f["file_id"] for f in got["文件"]] == [a]
    got = json.loads(library_tools.search_files(conn, {"doc_kind": "料单"}))
    assert [f["file_id"] for f in got["文件"]] == [b]
    got = json.loads(library_tools.search_files(conn, {"date_from": "2026-10-01", "date_to": "2026-10-02"}))
    assert [f["file_id"] for f in got["文件"]] == [b]
    assert "认不得" in library_tools.search_files(conn, {"doc_kind": "不存在的类型"})
    assert library_tools.search_files(conn, {"keyword": "没有这个"}) == "库里没有对得上的文件。"
    # 按订单号找（只认 orders.order_no，2026-10-23）；挂在哪一单写订单号，没挂单的写「还没挂单」
    got = json.loads(library_tools.search_files(conn, {"order_no": "jx260101001"}))
    assert [f["file_id"] for f in got["文件"]] == [a] and got["文件"][0]["挂在哪一单"] == "订单号 JX260101001"
    got = json.loads(library_tools.search_files(conn, {"doc_kind": "料单"}))
    assert got["文件"][0]["挂在哪一单"] == "还没挂单"


def test_search_files_names_a_numberless_order_by_its_id(conn):
    """没有订单号的单（2026-10-23 不再出 LS 临时号）：「挂在哪一单」写订单 id，下一步模型只能按它点名；
    老列 contract_no 里的号不认。"""
    oid = int(conn.execute("INSERT INTO orders(contract_no, customer) VALUES('LS261014001','冠鲁')").lastrowid)
    fid = _file(conn, "冠鲁合同.pdf", kind="contract", order_id=oid)
    got = json.loads(library_tools.search_files(conn, {"customer": "冠鲁"}))
    assert got["文件"][0]["file_id"] == fid
    assert got["文件"][0]["挂在哪一单"] == f"订单号未提供（订单 id {oid}）"
    assert library_tools.search_files(conn, {"order_no": "LS261014001"}) == "库里没有对得上的文件。"


def test_search_files_pages_through(conn):
    ids = [_file(conn, f"料单{i}.xls") for i in range(5)]
    got = json.loads(library_tools.search_files(conn, {"limit": 2}))
    assert got["一共"] == 5 and len(got["文件"]) == 2 and "offset=2" in got["后面还有"]
    got2 = json.loads(library_tools.search_files(conn, {"limit": 2, "offset": 2}))
    assert {f["file_id"] for f in got["文件"]}.isdisjoint({f["file_id"] for f in got2["文件"]})
    assert sorted(f["file_id"] for f in got["文件"] + got2["文件"]) == sorted(ids)[-4:]


def test_search_files_is_a_core_tool():
    assert "search_files" in tools.CORE_TOOLS and tools.TOOLS["search_files"].readonly


# ---------------------------------------------------------------- 换号 / 改单据类型 / 删对话

def test_order_rename_fills_changes_and_clears_the_order_number(conn):
    """填改订单号（2026-10-23 只用订单号）：走资源页同一个函数 `order_ops.set_order_no`；没号的单按 order_id 指；
    号的形态与一号一单由它判，原因原样交回；new_no 空串 = 清掉。"""
    oid = _order(conn, "")
    brief = tools.TOOLS["order_rename"].brief(conn, {"order_id": oid, "new_no": "jx261014001"}, None)
    assert (brief.title, brief.said) == ("填订单号", "把「冠鲁」这一单的订单号填成「JX261014001」。"), brief
    said = library_tools.order_rename(conn, {"order_id": oid, "new_no": "JX261014001"})
    assert "已填上「JX261014001」" in said, said
    assert conn.execute("SELECT order_no FROM orders").fetchone()[0] == "JX261014001"
    changing = tools.TOOLS["order_rename"].brief(conn, {"order_no": "JX261014001", "new_no": "JX261014009.1"}, None)
    assert (changing.title, changing.said) == (
        "改订单号", "把订单号「JX261014001」（客户 冠鲁，项目 未提供）的订单号改成「JX261014009」。"), changing
    said = library_tools.order_rename(conn, {"order_no": "JX261014001", "new_no": "JX261014009.1"})
    assert "改成「JX261014009」" in said, said
    _order(conn, "JX261014002", "米兰")
    said = library_tools.order_rename(conn, {"order_no": "JX261014009", "new_no": "JX261014002"})
    assert said.startswith("订单号没有改：") and "另一单" in said, said
    said = library_tools.order_rename(conn, {"order_no": "JX261014009", "new_no": "LS261014001"})
    assert said.startswith("订单号没有改：") and "形态" in said, said
    cleared = tools.TOOLS["order_rename"].brief(conn, {"order_no": "JX261014009", "new_no": ""}, None)
    assert (cleared.title, cleared.said) == (
        "清掉订单号", "清掉订单号「JX261014009」（客户 冠鲁，项目 未提供）的订单号。"), cleared
    assert "已清掉" in library_tools.order_rename(conn, {"order_no": "JX261014009", "new_no": ""})
    assert "没有找到" in library_tools.order_rename(conn, {"order_no": "JX999999999", "new_no": "JX261014003"})
    assert "参数缺失：new_no" in library_tools.order_rename(conn, {"order_id": oid})
    fid = _file(conn, "底单.xls", kind="unknown")
    said = library_tools.file_set_kind(conn, {"file_id": fid, "doc_kind": "底单"})
    assert conn.execute("SELECT doc_kind FROM files WHERE id=?", (fid,)).fetchone()[0] == "base_sheet", said
    assert "只能改成" in library_tools.file_set_kind(conn, {"file_id": fid, "doc_kind": "导出产物"})
    # 2026-12-15 助手真跑：要改成的就是现在那一种，弹卡之前当场回「已经是」，不摆「从底单改成底单」那张卡
    assert library_tools.precheck_file_set_kind(conn, {"file_id": fid, "doc_kind": "底单"}) == "单据类型已经是「底单」，没有改。"
    assert library_tools.precheck_file_set_kind(conn, {"file_id": fid, "doc_kind": "合同"}) == ""


def test_assigning_files_to_the_order_they_are_already_in_asks_nothing(conn):
    """2026-12-15 助手真跑：新文件进了单，它照做法又要「归到这一单」，卡上摆着挪到它本来就在的那一单等人点。
    弹卡之前当场回「本来就在」；有一份不在、解析出的料单挂在别处、取消归属、看不出哪一单的照旧弹卡（交给 handler）。"""
    pre = tools.TOOLS["assign_to_order"].precheck
    a, b = _order(conn, "JX261215001"), _order(conn, "JX261215002")
    f1 = _file(conn, "下单表.xlsx", order_id=a)
    f2 = _file(conn, "明细.xlsx", order_id=a)
    assert pre(conn, {"order_no": "JX261215001", "kind": "file", "ids": [f1, f2]}) == "本来就在订单号「JX261215001」名下，没有动。"
    assert pre(conn, {"order_id": a, "kind": "file", "ids": [f1]}).startswith("本来就在")
    assert pre(conn, {"order_no": "JX261215002", "kind": "file", "ids": [f1]}) == ""
    f3 = _file(conn, "别处.xlsx", order_id=b)
    assert pre(conn, {"order_no": "JX261215001", "kind": "file", "ids": [f1, f3]}) == ""
    assert pre(conn, {"order_no": "JX261215001", "kind": "file", "ids": [f1, 99999]}) == ""
    assert pre(conn, {"kind": "file", "ids": [f1], "unbind": True}) == ""
    assert pre(conn, {"order_no": "JX261215001", "kind": "task_sheet", "ids": [1]}) == ""
    conn.execute("INSERT INTO material_lists(file_id, order_id) VALUES(?, ?)", (f2, b))
    conn.commit()
    assert pre(conn, {"order_no": "JX261215001", "kind": "file", "ids": [f2]}) == "", "解析出的料单挂在别处：要归一归"


def test_chat_session_delete_never_deletes_the_current_one(conn):
    a = int(conn.execute("INSERT INTO chat_sessions(title) VALUES('旧的')").lastrowid)
    b = int(conn.execute("INSERT INTO chat_sessions(title) VALUES('眼前这个')").lastrowid)
    conn.execute("INSERT INTO chat_turns(session_id, role, content) VALUES(?, 'user', 'x')", (a,))
    conn.commit()
    brief = library_tools.brief_chat_session_delete(conn, {"session_ids": [a, b]}, SimpleNamespace(session_id=b))
    assert brief.said == f"删除 1 个对话：「旧的」（编号 {a}，1 条记录）。", brief
    assert brief.lines == ("眼前这个对话不会删",)
    said = library_tools.chat_session_delete(conn, {"session_ids": [a, b]}, SimpleNamespace(session_id=b))
    assert "已删除对话「旧的」" in said and "眼前这个对话没有删" in said
    left = [r[0] for r in conn.execute("SELECT id FROM chat_sessions")]
    assert left == [b]
    assert conn.execute("SELECT COUNT(*) FROM chat_turns WHERE session_id=?", (a,)).fetchone()[0] == 0
    listed = json.loads(library_tools.sessions_list(conn, {}))
    assert [s["session_id"] for s in listed["对话"]] == [b]


# ---------------------------------------------------------------- 规则：普通对话里按权限

def test_rule_maintenance_tools_are_in_normal_chat_by_cap(as_user):
    names = lambda: {s["function"]["name"] for s in tools.tool_schemas("normal")}  # noqa: E731
    as_user(_who())
    got = names()
    assert {"skill_propose", "skill_list", "skill_get"} <= got
    assert not ({"skill_confirm", "skill_reject", "skill_reopen", "skill_update", "skill_close",
                 "skill_delete"} & got)
    as_user(_who("kb.review"))
    got = names()
    assert {"skill_confirm", "skill_reject", "skill_reopen"} <= got
    assert not ({"skill_update", "skill_close", "skill_delete"} & got)
    as_user(_who("rules.edit"))
    assert {"skill_update", "skill_close", "skill_delete"} <= names()
    for name in ("skill_confirm", "skill_update", "skill_delete"):
        assert tools.TOOLS[name].requires_mode == "", name


def _checked_ctx(args):
    from bll.rules import assistant

    return SimpleNamespace(source_ref="session:1/turn:1", session_id=1, should_stop=None,
                           checked={assistant.draft_key(args)})


def test_a_personal_rule_takes_effect_at_once(conn, as_user):
    from bll.rules import store as rules_store

    as_user(_who(user="czzhy"))
    args = {"title": "我的合同日期写法", "body": "我开的合同日期写成 2026年10月14日", "feature": "format",
            "layout": "contract", "mine": True}
    said = kb_tools.skill_propose(conn, args, _checked_ctx(args))
    assert "我自己的规则，直接生效" in said, said
    rule = rules_store.load_rules(conn)[0]
    assert rule.owner == "czzhy" and rule.status == "confirmed"


def test_a_personal_rule_needs_a_login(conn, as_user):
    as_user(_who(user=""))
    args = {"title": "t", "body": "b", "mine": True}
    assert "没登录" in kb_tools.skill_propose(conn, args, _checked_ctx(args))


def test_confirm_now_works_only_with_the_review_cap(conn, as_user):
    from bll.rules import store as rules_store

    as_user(_who("kb.review", user="czzhy"))
    args = {"title": "需方写全称", "body": "需方一律写公司全称", "feature": "format", "layout": "contract",
            "confirm_now": True}
    said = kb_tools.skill_propose(conn, args, _checked_ctx(args))
    assert "已生效" in said and "待确认" not in said, said      # 卡片上一句结果，不前后打架
    assert rules_store.load_rules(conn)[0].status == "confirmed"

    as_user(_who(user="sales2"))
    args = {"title": "订单交期写法", "body": "交期写到日", "feature": "format", "layout": "order",
            "confirm_now": True}
    said = kb_tools.skill_propose(conn, args, _checked_ctx(args))
    assert "待确认" in said and "没有确认" in said, said
    statuses = sorted(r.status for r in rules_store.load_rules(conn))
    assert statuses == ["confirmed", "pending"]


def test_reject_close_reopen_and_get_in_normal_chat(conn, as_user):
    from bll.rules import store as rules_store

    as_user(_who("kb.review", "rules.edit", user="czzhy"))
    args = {"title": "磨边写法", "body": "磨边一律写精磨四边", "feature": "format", "layout": "contract"}
    kb_tools.skill_propose(conn, args, _checked_ctx(args))
    rule = rules_store.load_rules(conn)[0]
    ver = f"ver:{rule.pending_version_id}"
    full = json.loads(kb_tools.skill_get(conn, {"id": ver}))
    assert full["body"] == "磨边一律写精磨四边"
    brief = tools.TOOLS["skill_confirm"].brief(conn, {"ids": [ver]}, None)
    assert brief.said == f"确认 1 条规矩：「磨边写法」（等审的改法，编号 {rule.pending_version_id}）。", brief
    assert "已确认 1 条" in kb_tools.skill_confirm(conn, {"ids": [ver]})
    ref = f"rule:{rule.id}"
    assert "已关掉 1 条" in kb_tools.skill_close(conn, {"ids": [ref]})
    assert "已重新打开 1 条" in kb_tools.skill_reopen(conn, {"ids": [ref]})
    args2 = {"title": "另一条", "body": "钢化写全称", "feature": "format", "layout": "contract"}
    kb_tools.skill_propose(conn, args2, _checked_ctx(args2))
    other = [r for r in rules_store.load_rules(conn) if r.id != rule.id][0]
    assert "驳回了 1 条" in kb_tools.skill_reject(conn, {"ids": [f"ver:{other.pending_version_id}"]})


def test_skill_list_pages_through(conn, as_user):
    as_user(_who("rules.edit", user="czzhy"))
    for i in range(4):
        args = {"title": f"规则{i}", "body": f"正文{i}", "feature": "chat", "mine": True}
        kb_tools.skill_propose(conn, args, _checked_ctx(args))
    got = json.loads(kb_tools.skill_list(conn, {"keyword": "正文", "limit": 3}))
    assert got["count"] == 4 and len(got["rules"]) == 3 and "offset=3" in got["后面还有"]
    assert got["rules"][0]["owner"] == "我自己"


# ---------------------------------------------------------------- 公司知识看得全

def test_kb_page_get_reads_the_whole_page_in_parts(conn, as_user):
    from bll.knowledge import store
    from bll.knowledge.model import Page

    as_user(_who("kb.edit", "kb.review", user="czzhy"))
    body = "甲" * 9000
    ok, _said = store.add_page(conn, Page(slug="long", title="长页", body=body, kind="doc", owner="",
                                          status="confirmed"), updated_by="t")
    assert ok
    pid = conn.execute(f"SELECT id FROM {store.TABLE} WHERE slug='long'").fetchone()[0]
    first = json.loads(kb_tools.kb_page_get(conn, {"id": pid}))
    assert len(first["正文"]) == kb_tools._PAGE_TEXT_CAP and "offset=" in first["后面还有"]   # noqa: SLF001
    rest = json.loads(kb_tools.kb_page_get(conn, {"id": pid, "offset": kb_tools._PAGE_TEXT_CAP}))  # noqa: SLF001
    assert first["正文"] + rest["正文"] == body and "后面还有" not in rest
    listed = json.loads(kb_tools.kb_page_search(conn, {"keyword": "长页"}))
    assert listed["pages"][0]["字数"] == 9000
    brief = tools.TOOLS["kb_page_delete"].brief(conn, {"ids": [pid]}, None)
    # 只说动的是哪一页：「删掉之后：…」2026-10-15 删了
    assert brief.said == f"删除公司知识 1 页：「长页」（编号 {pid}，公司共享）。" and not brief.lines, brief
    assert "已删除 1 页" in kb_tools.kb_page_delete(conn, {"ids": [pid]})


def test_kb_page_search_includes_pages_from_the_knowledge_files(conn, as_user, monkeypatch):
    from bll.knowledge.model import Page

    as_user(_who())
    shipped = Page(slug="plant", title="设备与加工能力", body="钢化炉最大 22000", kind="doc",
                   source="local", id="local:本厂工艺/plant")
    monkeypatch.setattr("bll.knowledge.sources.load_shipped", lambda: ([shipped], []))
    got = json.loads(kb_tools.kb_page_search(conn, {"keyword": "钢化炉"}))
    assert got["pages"][0]["id"] == "local:本厂工艺/plant"
    full = json.loads(kb_tools.kb_page_get(conn, {"id": "local:本厂工艺/plant"}))
    assert full["正文"] == "钢化炉最大 22000"


# ---------------------------------------------------------------- 读表 / 改表放开

def _xlsx(tmp_path, rows=80):
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "料单"
    ws.append(["编号", "宽", "高"])
    for i in range(1, rows + 1):
        ws.append([f"BL-{i}", 1000 + i, 2000])
    p = tmp_path / "料单.xlsx"
    wb.save(p)
    return p


def test_excel_read_pages_and_set_cells_takes_a_big_batch(conn, tmp_path, monkeypatch):
    from bll.store import blobs

    p = _xlsx(tmp_path, rows=80)
    fid = _file(conn, "料单.xlsx")
    monkeypatch.setattr(blobs, "materialize", lambda c, row, **kw: (str(p), ""))
    monkeypatch.setattr(blobs, "resync_if_changed", lambda *a, **kw: (False, ""))
    got = json.loads(tools.TOOLS["excel_read"].handler(conn, {"file_id": fid, "max_rows": 50}))
    assert len(got["rows"]) == 50 and "start_row=50" in got["note"]
    got = json.loads(tools.TOOLS["excel_read"].handler(conn, {"file_id": fid, "start_row": 50, "max_rows": 50}))
    assert got["rows"][0][0] == "BL-50" and len(got["rows"]) == 31

    cells = [{"cell": f"B{r}", "value": 9000 + r} for r in range(2, 82)]          # 80 格，原先上限 20
    brief = tools.TOOLS["excel_set_cells"].brief(conn, {"file_id": fid, "cells": cells}, None)
    assert brief.said == f"改《料单.xlsx》（料单，编号 {fid}）工作表「料单」的 80 格。", brief
    # 逐格全量摆出来（界面分页摆），不再把人指到参数原值里去找
    assert len(brief.lines) == 80 and brief.unit == "格"
    assert brief.lines[0] == "B2：「1001」改成「9002」" and brief.lines[-1] == "B81：「1080」改成「9081」"
    said = tools.TOOLS["excel_set_cells"].handler(conn, {"file_id": fid, "cells": cells})
    assert "已改 80 格" in said, said
    from openpyxl import load_workbook

    ws = load_workbook(p).active
    assert ws["B81"].value == 9081


def test_the_cell_cap_comes_from_formats_yaml(monkeypatch):
    from bll.excel import session

    monkeypatch.setattr("bll.config.load_formats_config", lambda: {"excel": {"max_cells_per_write": 3}})
    assert session.max_cells_per_write() == 3
    ok, said = session.set_cells("x.xlsx", "", [{"cell": "A1"}] * 4)
    assert not ok and "一次最多改 3 格" in said
    monkeypatch.setattr("bll.config.load_formats_config", lambda: {})
    assert session.max_cells_per_write() == session.MAX_CELLS_PER_WRITE == 5000


def test_read_file_pages_through_a_long_table(conn, tmp_path, monkeypatch):
    from bll.ai import file_tools
    from bll.store import blobs

    p = tmp_path / "长表.csv"
    p.write_text("编号,宽\n" + "\n".join(f"BL-{i},{i}" for i in range(1, 301)), encoding="utf-8")
    fid = _file(conn, "长表.csv")
    monkeypatch.setattr(blobs, "materialize", lambda c, row, **kw: (str(p), ""))
    got = json.loads(file_tools.read_file(conn, {"file_id": fid}))
    table = got["表格"][0]
    assert table["总行数"] == 301 and len(table["行"]) == 200, "缺省一次给 200 行（原先 30）"
    assert "start_row=200" in table["没给完"]
    more = json.loads(file_tools.read_file(conn, {"file_id": fid, "start_row": 200}))
    assert more["表格"][0]["行"][0][0] == "BL-200" and "没给完" not in more["表格"][0]


# ---------------------------------------------------------------- 一句话里最多调几次模型

def test_max_tool_rounds_is_configurable(monkeypatch):
    from bll.ai import chat_service as cs

    monkeypatch.setattr("bll.config.load_ai_routing_config", lambda: {})
    assert cs._max_tool_rounds() == 20                                      # noqa: SLF001
    monkeypatch.setattr("bll.config.load_ai_routing_config", lambda: {"max_tool_rounds": 30})
    assert cs._max_tool_rounds() == 30                                      # noqa: SLF001
    monkeypatch.setattr("bll.config.load_ai_routing_config", lambda: {"max_tool_rounds": 999})
    assert cs._max_tool_rounds() == 50                                      # noqa: SLF001
    monkeypatch.setattr("bll.config.load_ai_routing_config", lambda: {"max_tool_rounds": "坏了"})
    assert cs._max_tool_rounds() == 20                                      # noqa: SLF001


# ---------------------------------------------------------------- 确认卡预览接进 chat_service

def test_the_preview_lines_go_onto_the_confirm_card(conn, tmp_path, monkeypatch):
    from bll.ai import chat_service as cs
    from bll.ai.llm_client import ToolCall

    fid = _file(conn, "要删的料单.xls")
    svc = cs.ChatService(db_path=str(tmp_path / "toolbox.db"))
    events: list = []
    state = cs.TurnState(session_id=1, messages=[], db_path=svc._db_path, mode="normal",   # noqa: SLF001
                         user_turn_id=1, user_text="删掉它")
    state.queue.append(ToolCall("c1", "file_delete", json.dumps({"file_ids": [fid]})))
    assert svc._process_queue(state, lambda k, p: events.append((k, p))) is False   # noqa: SLF001
    kind, payload = events[-1]
    assert kind == "confirm_required"
    said = f"删除 1 份文件，连同由它们解析出的任务单、料单、合同：《要删的料单.xls》（料单，编号 {fid}，还没挂单）。"
    assert payload["brief"]["said"] == said and payload["title"] == "删除文件"
    assert "找不回来" not in said   # 确认卡只留问题 + 对象（2026-10-15）

    # 那一句抛了也照常弹卡（退到照参数逐项摆：文件照样点名）
    def boom(conn, args, ctx):
        raise RuntimeError("坏了")

    spec = tools.TOOLS["file_delete"]
    monkeypatch.setitem(tools.TOOLS, "file_delete",
                        tools.ToolSpec(spec.name, spec.description, spec.parameters, spec.handler, False,
                                       brief=boom))
    monkeypatch.setattr(cs, "TOOLS", tools.TOOLS)
    events.clear()
    state.queue[:] = [ToolCall("c2", "file_delete", json.dumps({"file_ids": [fid]}))]
    state.awaiting = False
    assert svc._process_queue(state, lambda k, p: events.append((k, p))) is False   # noqa: SLF001
    assert events[-1][0] == "confirm_required"
    fallback = events[-1][1]["brief"]
    assert fallback["said"] == "" and "《要删的料单.xls》" in fallback["rows"][0]["value"], fallback


# ---------------------------------------------------------------- 对话文件名单落盘

def test_session_files_round_trip_and_forget():
    from bll.ai import session_files

    session_files.save(7, [{"file_id": 1, "name": "a.pdf", "seq": 0}, {"file_id": 2, "name": "b.xls", "seq": 1}], 1)
    files, sends = session_files.load(7)
    assert [f["file_id"] for f in files] == [1, 2] and files[1]["seq"] == 1 and sends == 1
    session_files.forget(7)
    assert session_files.load(7) == ([], 0)
    assert session_files.load("坏的") == ([], 0)


# ================================================================ 2026-10-14 第二轮：只给管理员删价目行、正在上传那一场、库里的文件解析入库

def _admin(monkeypatch, is_admin: bool):
    monkeypatch.setattr("bll.auth.service.can_admin", lambda cfg=None: is_admin)


def _price_rows(conn):
    book = int(conn.execute("INSERT INTO price_books(name, enabled) VALUES('价目表 1', 1)").lastrowid)
    item = int(conn.execute("INSERT INTO price_items(price_book_id, product_config, unit_price)"
                            " VALUES(?, '8超白钢化', 300)", (book,)).lastrowid)
    conn.commit()
    return book, item


def test_only_a_price_editor_deletes_price_rows_and_each_one_is_logged(conn, monkeypatch):
    """用户「只给管理员删」；2026-12-03 起管理员 + 有「维护价格」的人（判据 `books.can_edit_prices`，管理员那一半走
    `service.can_admin`）。报价页那颗键、明言AI 的工具都走 `delete_price_rows`。"""
    from bll.pricing.engine import delete_price_rows

    _book, item = _price_rows(conn)
    _admin(monkeypatch, False)
    said = delete_price_rows(conn, "price_items", [item])
    assert "维护价格" in said and "一条都没有删" in said
    assert conn.execute("SELECT COUNT(*) FROM price_items").fetchone()[0] == 1
    _admin(monkeypatch, True)
    said = delete_price_rows(conn, "price_items", [item])
    assert said.startswith("已删除 1 条")
    log = conn.execute("SELECT action, old_value FROM change_log WHERE action='delete_price_row'").fetchall()
    assert [tuple(r) for r in log] == [("delete_price_row", "8超白钢化")], "只记配置、不记单价"


def test_the_price_delete_tool_is_hidden_and_refused_for_non_admins(monkeypatch):
    from bll.ai.chat_service import TurnState, _denial

    _admin(monkeypatch, False)
    names = {s["function"]["name"] for s in tools.tool_schemas("normal")}
    assert "price_rows_delete" not in names
    said, advice = _denial(tools.TOOLS["price_rows_delete"], TurnState(session_id=1, messages=[]))
    assert "维护价格" in said and "price_rows_delete" not in said and "price_rows_delete" in advice
    _admin(monkeypatch, True)
    assert "price_rows_delete" in {s["function"]["name"] for s in tools.tool_schemas("normal")}
    assert _denial(tools.TOOLS["price_rows_delete"], TurnState(session_id=1, messages=[])) == ("", "")


def test_can_admin_lets_standalone_through(monkeypatch):
    from bll.auth import service

    monkeypatch.setattr(service, "current_identity",
                        lambda cfg=None: Identity("", "admin", "standalone", ""))
    assert service.can_admin() is True
    monkeypatch.setattr(service, "current_identity", lambda cfg=None: _who(membership="pro"))
    assert service.can_admin() is False
    monkeypatch.setattr(service, "current_identity", lambda cfg=None: _who(membership="admin"))
    assert service.can_admin() is True


def test_the_upload_on_this_computer_shows_and_blocks_deleting_that_meeting(tmp_path, monkeypatch):
    """用户「这台电脑正在上传的状态还是要显示的」：会话记录页交来的那一场，明言AI 看得见、删不了，卡片都不弹。"""
    from bll.ai import brain_tools
    from bll.ai import chat_service as cs
    from bll.ai.llm_client import ToolCall
    from bll.brain import upload_state

    upload_state.publish({42})
    try:
        assert upload_state.line_for(42) == upload_state.UPLOADING_LINE and upload_state.line_for(7) == ""
        held = brain_tools.precheck_brain_meeting_delete(None, {"meeting_id": 42})
        assert held == f"记录 #42 没删：{upload_state.UPLOADING_LINE}。"
        assert brain_tools.brain_meeting_delete(None, {"meeting_id": 42}) == held, "确认了也照样不删、不发请求"
        assert brain_tools._uploading_here(42) == {"这台电脑上": upload_state.UPLOADING_LINE}   # noqa: SLF001
        assert brain_tools._uploading_here(7) == {}                                         # noqa: SLF001

        svc = cs.ChatService.__new__(cs.ChatService)
        svc._db_path = str(tmp_path / "c.db")                               # noqa: SLF001
        events: list = []
        state = cs.TurnState(session_id=1, messages=[], mode="normal")
        state.queue.append(ToolCall("c1", "brain_meeting_delete", json.dumps({"meeting_id": 42})))
        assert svc._process_queue(state, lambda k, p: events.append((k, p))) is True   # noqa: SLF001
        assert "confirm_required" not in [k for k, _p in events], "做不了的操作不许弹卡让人确认"
        assert state.messages[-1]["content"] == held

        upload_state.publish({42}, stopping={42})
        assert upload_state.line_for(42) == upload_state.STOPPING_LINE
    finally:
        upload_state.publish(())
    assert brain_tools.precheck_brain_meeting_delete(None, {"meeting_id": 42}) == ""


def test_the_meetings_page_publishes_what_it_is_uploading():
    """会话记录页那一侧：真正在传的那一场交给 `upload_state`；收尾后清掉。"""
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from activity.meetings_activity import MeetingsActivity
    from bll.brain import upload_state

    page = MeetingsActivity()
    try:
        page._upload_task = object()                                         # noqa: SLF001
        page._upload_mid = 9                                                  # noqa: SLF001
        page._publish_upload_state()                                          # noqa: SLF001
        assert upload_state.is_uploading(9)
        page._upload_task = None                                              # noqa: SLF001
        page._publish_upload_state()                                          # noqa: SLF001
        assert not upload_state.is_uploading(9)
    finally:
        upload_state.publish(())
        page.deleteLater()


def _material_xlsx(path):
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "1-玻璃单"
    ws.append(["采购订单(玻璃)"])
    ws.append(["项目名称：测试工程"])
    ws.append(["序号", "玻璃编号", "玻璃配置", "宽度W", "高度H", "数量", "单件面积", "总面积", "单价"])
    ws.append(["", "", "", "宽度 W", "高度 H", "", "", "", ""])
    ws.append([1, "A-01", "8超白", 1000, 2000, 2, 2.0, 4.0, 128])
    ws.append([2, "A-02", "8超白", 1200, 2000, 1, 2.4, 2.4, 128])
    wb.save(path)
    return path


def test_file_parse_parses_a_library_file_in_place_into_the_named_order(conn, tmp_path, monkeypatch):
    """用户「解析入库还是需要的」：库里已有的一份料单解析进指定的那一单，写回原来那条档案、不多登记一份；反复解析结果一样。"""
    from bll.store import blobs

    p = _material_xlsx(tmp_path / "料单.xlsx")
    fid = _file(conn, "料单.xlsx", kind="unknown")
    oid = _order(conn, "JX261014005")
    monkeypatch.setattr(blobs, "materialize", lambda c, row, **kw: (str(p), ""))
    brief = tools.TOOLS["file_parse"].brief(conn, {"file_id": fid, "order_no": "JX261014005"}, None)
    assert brief.said == (f"把《料单.xlsx》（未分类，编号 {fid}）解析入库，读成明细写进业务库，"
                          "挂到订单号「JX261014005」。"), brief
    assert "合同号" not in brief.said, "合同上的合同号 2026-10-23 起不读，合同也挂到指定的那一单"
    for _ in range(2):
        said = library_tools.file_parse(conn, {"file_id": fid, "order_no": "JX261014005"})
        assert "已解析入库：料单" in said and "共 2 行" in said and "JX261014005" in said, said
    assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1, "不许多登记一份"
    assert conn.execute("SELECT COUNT(*) FROM material_lists WHERE file_id=? AND order_id=?",
                        (fid, oid)).fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM material_lines").fetchone()[0] == 2
    row = conn.execute("SELECT order_id, doc_kind, parse_status FROM files WHERE id=?", (fid,)).fetchone()
    assert tuple(row) == (oid, "material_list", "parsed")
    assert conn.execute("SELECT COUNT(*) FROM change_log WHERE action='parse_file'").fetchone()[0] == 2
    assert "没有找到" in library_tools.file_parse(conn, {"file_id": fid, "order_no": "JX999999999"})


def test_file_parse_leaves_scans_and_images_alone(conn, tmp_path, monkeypatch):
    from bll.store import blobs

    from PIL import Image

    img = tmp_path / "照片.png"
    Image.new("RGB", (40, 40), "white").save(img)
    fid = _file(conn, "照片.png", kind="unknown")
    monkeypatch.setattr(blobs, "materialize", lambda c, row, **kw: (str(img), ""))
    said = library_tools.file_parse(conn, {"file_id": fid})
    assert "按规矩不自动解析入库" in said
    assert conn.execute("SELECT parse_status FROM files WHERE id=?", (fid,)).fetchone()[0] != "parsed"


def test_the_pricing_page_greys_its_delete_buttons_for_non_admins(monkeypatch):
    """价目表的删除只给有「维护价格」的人（灰着不说为什么，铁律 12）。2026-12-06 起是两个面板：
    「约定价」（`activity/agreed_prices_panel.py`）的 修改… / 删除 / 改这一本…，「加工费」（`price_books_panel.py`）的「删除选中」。"""
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from activity.agreed_prices_panel import AgreedPricesPanel
    from activity.price_books_panel import PriceBooksPanel

    monkeypatch.setattr("bll.auth.service.can_see_price", lambda *a, **k: False)   # 不连库：只看那几颗键
    agreed_panel, fees = AgreedPricesPanel(None), PriceBooksPanel(None)
    keys = (agreed_panel._item_edit_btn, agreed_panel._item_del_btn, agreed_panel._rule_edit_btn,   # noqa: SLF001
            agreed_panel._rule_del_btn, agreed_panel._edit_book_btn, fees._remove_btn)             # noqa: SLF001
    try:
        _admin(monkeypatch, False)
        agreed_panel.refresh()
        fees.refresh()
        assert not any(b.isEnabled() for b in keys) and not any(b.toolTip() for b in keys)
        _admin(monkeypatch, True)
        agreed_panel.refresh()
        fees.refresh()
        assert all(b.isEnabled() for b in keys)
    finally:
        agreed_panel.deleteLater()
        fees.deleteLater()


def _dxf(path, label):
    import ezdxf

    doc = ezdxf.new()
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (1000, 0), (1000, 600), (0, 600)], close=True)
    msp.add_text(label, dxfattribs={"height": 40}).set_placement((100, 300))
    doc.saveas(path)
    return path


def test_several_drawings_to_pdf_ask_first_then_split_or_merge(conn, tmp_path, monkeypatch):
    """用户「放几份图纸转pdf的时候就问用户是分开转还是并成一份」：对话里没说就拦在卡片之前叫模型去问；说了就照办。"""
    from bll.ai import file_tools
    from bll.store import blobs

    a = _dxf(tmp_path / "甲.dxf", "BL-1")
    b = _dxf(tmp_path / "乙.dxf", "BL-2")
    fa = _file(conn, "甲.dxf", kind="drawing")
    fb = _file(conn, "乙.dxf", kind="drawing")
    srcs = {fa: str(a), fb: str(b)}
    monkeypatch.setattr(blobs, "materialize", lambda c, row, **kw: (srcs[int(row["id"])], ""))
    monkeypatch.setattr("bll.exports.export_root", lambda: tmp_path / "exports")

    args = {"file_ids": [fa, fb], "target": "pdf"}
    assert file_tools.precheck_convert_file(conn, args) == file_tools.ASK_MERGE
    assert tools.TOOLS["convert_file"].precheck is file_tools.precheck_convert_file
    ctx = SimpleNamespace(outputs=[], should_stop=None, context_files=[])
    assert file_tools.convert_file(conn, args, ctx) == file_tools.ASK_MERGE   # 卡片之后照样拦得住

    said = file_tools.convert_file(conn, {**args, "merge": False}, ctx)
    assert "放进对话" in said and len(ctx.outputs) == 2, said
    ctx2 = SimpleNamespace(outputs=[], should_stop=None, context_files=[])
    said = file_tools.convert_file(conn, {**args, "merge": True}, ctx2)
    assert "并成一份" in said and len(ctx2.outputs) == 1, said
    assert file_tools.precheck_convert_file(conn, {**args, "merge": True}) == ""
    assert file_tools.precheck_convert_file(conn, {"file_ids": [fa], "target": "pdf"}) == ""


# ---------------------------------------------------------------- 只用订单号（2026-10-23）
# 用户「把现有结构里的合同号和任务单号都弃用，只用订单号，也就是JX开头的erp系统里的唯一号」：工具里指一单只认订单号，
# 还没有订单号的单按订单 id 指；单据号（set_doc_no）随之弃用；任务单上印的号不当一列摆出来；合同上的合同号不读。

def test_set_doc_no_is_gone_but_old_conversations_still_show_a_name():
    assert "set_doc_no" not in tools.TOOLS
    assert all("set_doc_no" not in names for _zh, _what, names in tools.TOOL_GROUPS.values())
    pytest.importorskip("PySide6")
    from ui.widgets.chat_bubbles import ToolStrip

    assert ToolStrip._NAME_ZH.get("set_doc_no"), "重开老对话时工具条照旧摆中文"      # noqa: SLF001


def test_tool_descriptions_name_the_order_number_only():
    for name, spec in tools.TOOLS.items():
        text = spec.description + json.dumps(spec.parameters, ensure_ascii=False)
        assert "单据号" not in text and "任务单号" not in text, name
        assert "contract_no" not in text and "doc_no" not in text and "task_no" not in text, name
        assert "临时号" not in text, name
    assert "order_id" in tools.TOOLS["get_order"].parameters["properties"]
    assert "order_no" in tools.TOOLS["create_order"].parameters["properties"]
    assert "order_no" in tools.TOOLS["get_contract"].parameters["properties"]


def test_get_order_finds_a_numberless_order_by_keyword_then_by_id(conn):
    oid = int(conn.execute("INSERT INTO orders(order_no, contract_no, customer, project_name)"
                           " VALUES('', 'LS261023001', '冠鲁', '歇甲庄')").lastrowid)
    conn.commit()
    got = json.loads(tools._get_order(conn, {"keyword": "歇甲"}))          # noqa: SLF001
    assert got["订单"] == [{"订单 id": oid, "订单号": "未提供", "客户": "冠鲁", "项目": "歇甲庄", "状态": "collecting",
                         "下单日期": "未提供", "交货日期": "未提供"}]
    said = tools._get_order(conn, {"order_id": oid})                       # noqa: SLF001
    assert said.startswith("订单号：未提供\n订单 id：") and "单据号" not in said and "合同号" not in said
    assert "没有找到订单号「LS261023001」" in tools._get_order(conn, {"order_no": "LS261023001"}), \
        "老列 contract_no 里的号不认"                                         # noqa: SLF001
    # 把客户名当订单号传进来：说没找到，再按这几个字列几单（拿到订单 id 接着问）
    said = tools._get_order(conn, {"order_no": "冠鲁"})                      # noqa: SLF001
    assert said.startswith("没有找到订单号「冠鲁」") and f'"订单 id": {oid}' in said, said
    assert "参数缺失：order_no" in tools._get_order(conn, {})              # noqa: SLF001
    assert "没有订单 id 为 999 的订单" in tools._get_order(conn, {"order_id": 999})   # noqa: SLF001


def test_task_sheets_are_shown_under_their_order_number(conn):
    oid = int(conn.execute("INSERT INTO orders(order_no, customer) VALUES('JX260801004', '冠鲁')").lastrowid)
    for i, no in enumerate(("JX260801004.1", "JX260801004.2", "JX260801004.3"), 1):
        tid = conn.execute("INSERT INTO task_sheets(order_id, task_no, customer, total_qty) VALUES(?,?,?,?)",
                           (oid, no, "冠鲁", i)).lastrowid
        conn.execute("INSERT INTO task_lines(task_sheet_id, glass_no, qty) VALUES(?, ?, 1)", (tid, f"G{i}"))
    conn.execute("INSERT INTO task_sheets(task_no, customer) VALUES('JX260801009.1', '米兰')")   # 还没挂单
    conn.commit()

    got = json.loads(tools._query_task_sheets(conn, {"keyword": "冠鲁"}))   # noqa: SLF001
    assert [s["订单号"] for s in got["task_sheets"]] == ["JX260801004"] * 3
    assert all("task_no" not in s for s in got["task_sheets"])
    got = json.loads(tools._query_task_sheets(conn, {"keyword": "JX260801009"}))   # 单上印的号照旧找得到
    assert got["task_sheets"][0]["订单号"] == "JX260801009" and "订单 id" not in got["task_sheets"][0]

    monkey = tools._TASK_SHEET_CAP                                         # noqa: SLF001
    try:
        tools._TASK_SHEET_CAP = 2                                          # noqa: SLF001
        first = json.loads(tools._get_task_sheet(conn, {"order_no": "jx260801004"}))   # noqa: SLF001
        assert first["一共几张"] == 3 and [s["第几张"] for s in first["生产任务单"]] == ["1/3", "2/3"]
        assert "offset=2" in first["后面还有"]
        assert all("task_no" not in s for s in first["生产任务单"])
        assert first["生产任务单"][0]["lines"][0]["glass_no"] == "G1"
        rest = json.loads(tools._get_task_sheet(conn, {"order_id": oid, "offset": 2}))   # noqa: SLF001
        assert [s["第几张"] for s in rest["生产任务单"]] == ["3/3"] and "后面还有" not in rest
    finally:
        tools._TASK_SHEET_CAP = monkey                                     # noqa: SLF001
    # 还没挂单的任务单：按单上印的号去掉分单序认
    loose = json.loads(tools._get_task_sheet(conn, {"order_no": "JX260801009"}))   # noqa: SLF001
    assert loose["一共几张"] == 1 and loose["生产任务单"][0]["订单号"] == "JX260801009"
    assert "没有找到订单号「JX260801099」" in tools._get_task_sheet(conn, {"order_no": "JX260801099"})   # noqa: SLF001
    bare = int(conn.execute("INSERT INTO orders(order_no, customer) VALUES('', '甲')").lastrowid)
    assert "名下没有生产任务单" in tools._get_task_sheet(conn, {"order_id": bare})   # noqa: SLF001


def test_get_contract_by_order_and_without_a_contract_number(conn):
    oid = int(conn.execute("INSERT INTO orders(order_no, customer) VALUES('JX260801004', '冠鲁')").lastrowid)
    conn.execute("INSERT INTO contracts(order_id, contract_no, customer, supplier) VALUES(?, '20260814051-1', '冠鲁', '本厂')",
                 (oid,))
    conn.execute("INSERT INTO contracts(contract_no, customer) VALUES('X-2', '米兰')")       # 最近一份、没挂单
    conn.commit()
    got = json.loads(tools._get_contract(conn, {"order_no": "JX260801004"}))   # noqa: SLF001
    assert got["订单号"] == "JX260801004" and got["customer"] == "冠鲁"
    assert "contract_no" not in got and "20260814051-1" not in json.dumps(got, ensure_ascii=False), "合同上的合同号不读"
    latest = json.loads(tools._get_contract(conn, {}))                     # noqa: SLF001
    assert latest["订单号"] == "还没挂单" and latest["customer"] == "米兰"
    bare = int(conn.execute("INSERT INTO orders(order_no, customer) VALUES('', '甲')").lastrowid)
    assert tools._get_contract(conn, {"order_id": bare}) == "「甲」这一单（订单号未提供，订单 id %d）名下没有合同记录" % bare   # noqa: SLF001
