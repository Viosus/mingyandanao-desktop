"""散件审单（2026-11-08 用户「AI审单不仅仅审理已经建好的单子，随便放进去几个文件也应该能审」→ 拍板「先审不建单」，`bll/inbox/loose.py`）。

钉住：收哪几份（不收知识库原件 / 本系统产物 / 看不见的 / 有限制的人别人登记的）、审单键稳定、零写库出结论（与空白单同判法）、
读一次按内容存、放进新文件夹之后不再问模型、全在别处时不建空壳单、按单号写的那几处见了散件一律不写、页签只读。
全程临时 SQLite + 假模型。
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from bll.ai import availability, llm_client
from bll.ai.llm_client import ChatResult
from bll.inbox import answers, capability_ai, customer_link, facts_store, loose, service, status_sync, view
from bll.inbox.config import inbox_settings
from tests.inbox_builders import add_file, add_order, new_db

_WRITES = {sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE, sqlite3.SQLITE_CREATE_TABLE,
           sqlite3.SQLITE_DROP_TABLE, sqlite3.SQLITE_ALTER_TABLE}


@pytest.fixture
def model(monkeypatch):
    calls: list = []

    def fake(messages, **kw):
        calls.append(messages[-1]["content"])
        return ChatResult(content=json.dumps({"items": [{"key": "salesman", "value": "张三", "quote": "业务员：张三"}]},
                                             ensure_ascii=False), finish_reason="stop")

    monkeypatch.setattr(llm_client, "chat", fake)
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    return calls


def _loose_txt(conn, tmp_path, name, text, *, actor="sales01@PC-1", sha=None):
    """一份没挂任何单的散件（样子同 `importer.import_file(parse=False)` 登记的：order_id 空、change_log 一笔 import_file）。"""
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    fid = add_file(conn, None, name, kind="txt", sha=sha)
    conn.execute("UPDATE files SET src_path = ?, parse_status = 'registered' WHERE id = ?", (str(p), fid))
    conn.execute("INSERT INTO change_log(actor, action, entity_kind, entity_id, order_id, field, old_value, new_value, note)"
                 " VALUES(?, 'import_file', 'file', ?, NULL, '', '', ?, '归到「未分类」')", (actor, fid, name))
    conn.commit()
    return fid


def _count(conn, table):
    return int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])


# ---------------------------------------------------------------- 收哪几份

def test_rows_keep_loose_files_and_say_why_others_were_dropped(tmp_path):
    conn = new_db(tmp_path)
    a = _loose_txt(conn, tmp_path, "下单资料.txt", "业务员：张三")
    oid = add_order(conn)
    inside = add_file(conn, oid, "合同.xls", doc_kind="contract")
    kb = add_file(conn, None, "国标原件.pdf", doc_kind="kb_original", kind="pdf")
    made = add_file(conn, None, "导出合同.xlsx", doc_kind="export")
    data = loose.load(conn, [a, a, inside, kb, made, 999999])
    assert [f["id"] for f in data.files] == [a, inside], "照给的先后、去重"
    assert data.elsewhere == {inside: {oid}}, "已经在某一单里的照审、标出来"
    assert data.dropped == {loose.DROP_MISSING: [999999], loose.DROP_NOT_MATERIAL: [kb, made]}
    assert data.order["id"] is None and data.answers == {} and data.status_base == {}


def test_too_many_files_are_cut_at_the_configured_cap(tmp_path):
    conn = new_db(tmp_path)
    ids = [_loose_txt(conn, tmp_path, f"f{i}.txt", "x") for i in range(4)]
    settings = dict(inbox_settings(), loose={"max_files": 3})
    data = loose.load(conn, ids, settings=settings)
    assert [f["id"] for f in data.files] == ids[:3] and data.dropped == {loose.DROP_TOO_MANY: ids[3:]}


def test_restricted_people_only_get_their_own_loose_files(tmp_path, monkeypatch):
    from bll.auth import limits

    conn = new_db(tmp_path)
    mine = _loose_txt(conn, tmp_path, "我的.txt", "x", actor="sales01@PC-1")
    other = _loose_txt(conn, tmp_path, "别人的.txt", "y", actor="sales011@PC-2")      # 账号是前缀也不算
    monkeypatch.setattr(limits, "restricted", lambda ident=None: True)
    data = loose.load(conn, [mine, other], username="sales01")
    assert [f["id"] for f in data.files] == [mine] and data.dropped == {loose.DROP_HIDDEN: [other]}
    monkeypatch.setattr(limits, "restricted", lambda ident=None: False)
    assert len(loose.load(conn, [mine, other], username="sales01").files) == 2, "没有限制的人照电脑版看得见全部散件"


def test_audit_key_follows_content_not_ids_or_order(tmp_path):
    conn = new_db(tmp_path)
    a = _loose_txt(conn, tmp_path, "a.txt", "1", sha="a" * 64)
    b = _loose_txt(conn, tmp_path, "b.txt", "2", sha="b" * 64)
    again = _loose_txt(conn, tmp_path, "a副本.txt", "1", sha="a" * 64)       # 同内容、换了编号
    k = loose.load(conn, [a, b]).audit_key
    assert k and k == loose.load(conn, [b, a, a]).audit_key == loose.load(conn, [again, b]).audit_key
    assert k != loose.load(conn, [a]).audit_key
    assert loose.audit_key([]) == "" and loose.audit_key([{"id": 7, "sha256": ""}]) == loose.audit_key([{"id": 7}])


# ---------------------------------------------------------------- 零写库出结论

def test_evaluate_writes_nothing_and_matches_a_blank_order(tmp_path, model):
    conn = new_db(tmp_path)
    fid = _loose_txt(conn, tmp_path, "下单资料.txt", "业务员：张三\n无返利")
    orders_before = _count(conn, "orders")
    data = loose.load(conn, [fid])
    conn.set_authorizer(lambda action, *a: sqlite3.SQLITE_DENY if action in _WRITES else sqlite3.SQLITE_OK)
    try:
        res = loose.evaluate(conn, data)
    finally:
        # `set_authorizer(None)` 3.11 起才算撤掉；更早的版本（Win7 那套 3.8）换成一律放行的
        conn.set_authorizer(lambda *_a: sqlite3.SQLITE_OK)
    assert res is not None and res.loose and res.order_id == loose.LOOSE_ORDER_ID and res.audit_key == data.audit_key
    assert _count(conn, "orders") == orders_before and not model, "零模型、不建单"
    blank = add_order(conn, order_no="", customer="", project="", order_date="")
    conn.execute("UPDATE files SET order_id = ? WHERE id = ?", (blank, fid))
    conn.commit()
    same = service.evaluate(conn, blank)
    assert [(r.spec.key, r.status) for r in res.items] == [(r.spec.key, r.status) for r in same.items]
    assert res.chip() == same.chip()


def test_followup_head_says_these_files(tmp_path):
    conn = new_db(tmp_path)
    fid = _loose_txt(conn, tmp_path, "下单资料.txt", "x")
    _data, res = loose.audit(conn, [fid])
    text = res.followup_text()
    assert text.startswith("这几份文件还缺下面这几项，麻烦补一下。")


# ---------------------------------------------------------------- 按单号写的那几处一律不写

def test_order_keyed_writers_refuse_loose_results(tmp_path):
    conn = new_db(tmp_path)
    fid = _loose_txt(conn, tmp_path, "下单资料.txt", "x")
    _data, res = loose.audit(conn, [fid])
    assert status_sync.sync(conn, res) is None
    assert customer_link.sync(conn, res) == ""
    with pytest.raises(ValueError, match=answers.NO_ORDER_SAID):
        answers.fill(conn, 0, "salesman", "张三")
    with pytest.raises(ValueError, match=answers.NO_ORDER_SAID):
        answers.fill_many(conn, None, {"salesman": ("张三", "")})
    assert capability_ai.store(conn, 0, {"ok": True}, inbox_settings()) == ""
    assert capability_ai.stored_for(conn, 0) is None and capability_ai.key_for(0) == ""
    assert capability_ai.key_for(0, res.audit_key).startswith(capability_ai.SET_PREFIX)
    assert capability_ai.key_for(5, res.audit_key) == capability_ai.order_key(5)
    keys = [str(r[0]) for r in conn.execute(f"SELECT sha256 FROM {facts_store.TABLE}")]
    assert not any(k.startswith(capability_ai.ORDER_PREFIX) and k.endswith("-0") for k in keys)


def test_payload_is_read_only_for_loose_results(tmp_path):
    conn = new_db(tmp_path)
    fid = _loose_txt(conn, tmp_path, "下单资料.txt", "x")
    _data, res = loose.audit(conn, [fid])
    got = view.payload(res)
    assert got["read_only"] is True and got["loose"] is True and got["audit_key"] == res.audit_key
    for g in got["groups"]:
        for it in g.get("items") or ():
            assert [m["key"] for m in it["menu"]] in ([], ["open"]), it["name"]
            assert "choice" not in it and it["can_clear"] is False and it["excusable"] is False
    assert view.payload(res, read_only=False)["read_only"] is False


def test_global_tag_ignores_the_loose_section():
    s = inbox_settings()
    assert service.global_tag(dict(s, loose={"max_files": 3}), {}, True) == service.global_tag(s, {}, True)
    assert loose.max_files() == loose.DEFAULT_MAX_FILES == 20 and loose.chunk_files() == loose.DEFAULT_CHUNK_FILES


# ---------------------------------------------------------------- 后台读一轮、放进云文件夹

def test_a_pass_reads_once_and_the_new_folder_needs_no_model_call(tmp_path, model):
    from bll.inbox import board

    conn = new_db(tmp_path)
    fid = _loose_txt(conn, tmp_path, "下单资料.txt", "业务员：张三\n无返利")
    got: list = []
    p = loose.pass_class()([fid], username="sales01")
    p.emit_evaluated = lambda oid, res: got.append(res)
    p._work(conn)                                                            # noqa: SLF001
    assert len(model) == 1 and p.left == 0 and p.progressed == 1
    assert got and got[-1].loose and any(r.spec.key == "salesman" and r.value == "张三" for r in got[-1].items)
    assert loose.file_states(conn, loose.load(conn, [fid])) == {fid: "read"}
    again = loose.pass_class()([fid])
    again._work(conn)                                                        # noqa: SLF001
    assert len(model) == 1, "读过的按内容认，不再问"
    orders = _count(conn, "orders")
    packed = loose.put_into_folder(conn, [fid], username="sales01", new_order={"customer": "山东冠鲁玻璃"})
    assert packed.ok and packed.created and packed.attached == 1 and _count(conn, "orders") == orders + 1
    oid = int(packed.order["order_id"])
    assert conn.execute("SELECT order_id FROM files WHERE id = ?", (fid,)).fetchone()[0] == oid
    w = board.Pass([oid], known={}, force=[oid])
    w._work(conn)                                                            # noqa: SLF001
    assert len(model) == 1, "放进文件夹之后那一单直接认得读过的，不再问模型"


def test_putting_files_that_all_live_elsewhere_into_a_new_folder_creates_nothing(tmp_path):
    conn = new_db(tmp_path)
    oid = add_order(conn)
    inside = add_file(conn, oid, "合同.xls", doc_kind="contract")
    orders = _count(conn, "orders")
    packed = loose.put_into_folder(conn, [inside], new_order={"customer": "山东冠鲁玻璃"})
    assert not packed.ok and packed.said.endswith(loose.ALL_ELSEWHERE_SAID) and _count(conn, "orders") == orders


def test_putting_into_an_existing_folder_moves_only_the_loose_ones(tmp_path):
    conn = new_db(tmp_path)
    target = add_order(conn, order_no="JX260814052")
    other = add_order(conn, order_no="JX260814053")
    mine = _loose_txt(conn, tmp_path, "料单.txt", "x")
    theirs = add_file(conn, other, "别人的合同.xls", doc_kind="contract")
    orders = _count(conn, "orders")
    packed = loose.put_into_folder(conn, [mine, theirs], order_id=target)
    assert packed.ok and not packed.created and packed.attached == 1 and len(packed.elsewhere) == 1
    assert conn.execute("SELECT order_id FROM files WHERE id = ?", (theirs,)).fetchone()[0] == other
    assert _count(conn, "orders") == orders


def test_capability_record_is_carried_to_a_new_folder_only_when_it_has_none(tmp_path):
    conn = new_db(tmp_path)
    fid = _loose_txt(conn, tmp_path, "料单.txt", "x")
    data = loose.load(conn, [fid])
    rec = {"ok": True, "products": [], "files": [fid]}
    assert capability_ai.store_at(conn, capability_ai.set_key(data.audit_key), rec, inbox_settings())
    packed = loose.put_into_folder(conn, [fid], new_order={"customer": "山东冠鲁玻璃"})
    oid = int(packed.order["order_id"])
    got = capability_ai.stored_for(conn, oid)
    assert got is not None and got.get("ok") and got.get("files") == [fid]
    assert loose.carry_capability(conn, data.audit_key, oid, [fid]) is False, "那一单有了就不再抄"


# ---------------------------------------------------------------- 登记

def test_register_paths_reuses_the_same_file_and_logs_one_import(tmp_path):
    conn = new_db(tmp_path)
    p = tmp_path / "报价单.txt"
    p.write_text("单价 120 元", encoding="utf-8")
    ids, said = loose.register_paths(conn, [p, p])
    assert len(ids) == 1 and not said
    again, _ = loose.register_paths(conn, [p])
    assert again == ids, "同内容同路径登记过的直接用"
    row = conn.execute("SELECT order_id, parse_status FROM files WHERE id = ?", (ids[0],)).fetchone()
    assert row[0] is None and row[1] == "registered"
    logs = conn.execute("SELECT COUNT(*) FROM change_log WHERE action = 'import_file' AND entity_id = ?",
                        (ids[0],)).fetchone()[0]
    assert logs == 1, "不多记一笔导入"
    missing, said = loose.register_paths(conn, [tmp_path / "没有这份.txt"])
    assert missing == [] and said == ["找不到文件：没有这份.txt"]


def test_new_order_fields_take_only_settled_values_and_never_prices(tmp_path):
    from bll.inbox.checklist import ItemSpec

    class _Row:
        def __init__(self, key, status, value):
            self.spec = ItemSpec(key=key, label=key, kind="text") if _spec_ok() else type("S", (), {"key": key})()
            self.status, self.value = status, value

    def _spec_ok():
        try:
            ItemSpec(key="x", label="x", kind="text")
            return True
        except TypeError:
            return False

    res = type("R", (), {"items": [_Row("customer", "received", "山东冠鲁玻璃"), _Row("delivery_date", "manual", "2026.9.3"),
                                   _Row("price", "received", "有")], "customer_link": None})()
    assert loose.new_order_fields(res) == {"customer": "山东冠鲁玻璃", "project_name": "", "order_date": "",
                                           "delivery_date": "2026-09-03"}
    res.items[0].status = "inferred"
    assert loose.new_order_fields(res)["customer"] == ""


def test_parsed_rows_of_another_order_are_never_pulled_in(tmp_path):
    """已经在别的单里的那一份：它解析出来的合同那一行是那一单的，散件审单不取（只取还没挂在任何一单上的）。"""
    from tests.inbox_builders import add_contract

    conn = new_db(tmp_path)
    oid = add_order(conn)
    fid = add_file(conn, oid, "合同.xls", doc_kind="contract")
    add_contract(conn, oid, fid, requirements="1、精磨四边")
    data = loose.load(conn, [fid])
    assert data.elsewhere == {fid: {oid}} and data.contracts == []


def test_status_sync_refuses_a_loose_result_even_if_its_order_row_has_an_id(tmp_path):
    """状态那一路认 `res.loose`，不靠「订单那一行没有编号」那一条兜（有人给散件那一份塞了编号也不许标状态）。"""
    conn = new_db(tmp_path)
    oid = add_order(conn)
    fid = _loose_txt(conn, tmp_path, "下单资料.txt", "x")
    _data, res = loose.audit(conn, [fid])
    res.order = dict(res.order, id=oid, status="")
    before = conn.execute("SELECT status FROM orders WHERE id = ?", (oid,)).fetchone()[0]

    class _Spy:
        """记下状态那一路碰了几条 SQL：散件一条都不该碰（认 `res.loose` 当场回）。"""

        def __init__(self, inner):
            self._inner, self.sql = inner, []

        def execute(self, sql, *args):
            self.sql.append(sql)
            return self._inner.execute(sql, *args)

        def __getattr__(self, name):
            return getattr(self._inner, name)

    spy = _Spy(conn)
    assert status_sync.sync(spy, res) is None and spy.sql == []
    assert conn.execute("SELECT status FROM orders WHERE id = ?", (oid,)).fetchone()[0] == before


def test_register_paths_never_retags_a_system_product_row_and_maps_paths(tmp_path):
    """复审（2026-11-08）：同内容同路径撞上本系统出的那一份（导出 / 已制合同……）不收、不改它的单据类型；`by_path` 照路径对得上。"""
    from bll.store.stores import file_sha256

    conn = new_db(tmp_path)
    made = tmp_path / "导出合同.txt"
    made.write_text("本系统出的", encoding="utf-8")
    fid = add_file(conn, None, "导出合同.txt", doc_kind="export", kind="txt", sha=file_sha256(made))
    conn.execute("UPDATE files SET src_path = ? WHERE id = ?", (str(made), fid))
    conn.commit()
    plain = tmp_path / "料单.txt"
    plain.write_text("业务员：张三", encoding="utf-8")
    got: dict = {}
    ids, said = loose.register_paths(conn, [made, plain], by_path=got)
    assert said == [loose.PRODUCT_SAID.format(name="导出合同.txt")]
    assert conn.execute("SELECT doc_kind FROM files WHERE id = ?", (fid,)).fetchone()[0] == "export"
    assert list(got) == [str(plain)] and got[str(plain)] == ids[0] and fid not in ids


def test_restricted_people_never_reuse_someone_elses_row_on_a_path_hit(tmp_path, monkeypatch):
    from bll.auth import limits
    from bll.store.stores import file_sha256

    conn = new_db(tmp_path)
    p = tmp_path / "报价.txt"
    p.write_text("单价 120", encoding="utf-8")
    other = _loose_txt(conn, tmp_path, "报价.txt", "单价 120", actor="someone@PC", sha=file_sha256(p))
    monkeypatch.setattr(limits, "restricted", lambda ident=None: True)
    ids, said = loose.register_paths(conn, [p], username="sales01")
    assert ids == [] and said == [loose.OTHERS_SAID.format(name="报价.txt")] and other


def test_elsewhere_only_names_orders_the_person_can_see(tmp_path, monkeypatch):
    from bll.auth import limits

    conn = new_db(tmp_path)
    seen = add_order(conn, order_no="JX261108011")
    hidden = add_order(conn, order_no="JX261108012")
    fid = add_file(conn, seen, "合同.xls", doc_kind="contract")
    conn.execute("INSERT INTO material_lists(order_id, file_id, project_name) VALUES(?,?,?)", (hidden, fid, "乙"))
    conn.commit()
    monkeypatch.setattr(limits, "restricted", lambda ident=None: True)
    monkeypatch.setattr(limits, "visible_order_ids", lambda conn, ids, ident=None: {i for i in ids if i == seen})
    data = loose.load(conn, [fid], username="sales01")
    assert data.elsewhere == {fid: {seen}}


def test_the_pass_matches_the_customer_archive_like_loose_evaluate(tmp_path, model):
    """复审（2026-11-08）：散件那一轮先对上客户档案，交出的「缺 N 项」与零模型现算的那一份一样。"""
    conn = new_db(tmp_path)
    fid = _loose_txt(conn, tmp_path, "下单资料.txt", "业务员：张三")
    _data, zero = loose.audit(conn, [fid])
    got: list = []
    p = loose.pass_class()([fid])
    p.emit_evaluated = lambda oid, res: got.append(res)
    p._work(conn)                                                            # noqa: SLF001
    assert zero is not None and got
    assert got[-1].chip() == loose.evaluate(conn, loose.load(conn, [fid])).chip(), "读完之后与零模型现算的一字不差"
