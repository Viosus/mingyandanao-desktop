"""明言AI 的业务工具（`bll/ai/biz_tools.py`，2026-10-14）：待办、AI 收件箱、报价与价目表、归一词典。

全部落在 `tmp_path` 的临时 SQLite 与 conftest 隔离好的 `todos.json` 里，零联网（模型钉成 mock）。
看价权限按 `tests/test_price_gate_fails_closed.py` 的写法 monkeypatch `bll.auth.service.can_see_price`；
归一词典的身份按 `tests/test_caps_gates.py` 的写法钉 `bll.auth.caps._identity`。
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

from bll.ai import biz_tools as bt  # noqa: E402
from bll.auth import caps  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.store import db as db_mod  # noqa: E402


@pytest.fixture
def conn(tmp_path):
    c = db_mod.connect(str(tmp_path / "biz.db"))
    yield c
    c.close()


@pytest.fixture
def price_ok(monkeypatch):
    import bll.auth.service as svc

    monkeypatch.setattr(svc, "can_see_price", lambda *a, **k: True)


@pytest.fixture
def price_denied(monkeypatch):
    import bll.auth.service as svc

    monkeypatch.setattr(svc, "can_see_price", lambda *a, **k: False)


@pytest.fixture
def price_unknown(monkeypatch):
    import bll.auth.service as svc

    def boom(*a, **k):
        raise RuntimeError("配置读坏了")

    monkeypatch.setattr(svc, "can_see_price", boom)


def _who(*granted, membership="basic", username="sales"):
    return Identity(username, membership, "cloud", "jxqc", caps=tuple(granted))


@pytest.fixture
def as_user(monkeypatch):
    def use(ident):
        monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
    return use


# ================================================================ 待办

def _todos():
    from bll.todos import local_store

    return local_store.load()


def test_todo_add_list_update_delete_roundtrip(conn):
    said = bt.todo_add(conn, {"title": "给冠鲁回电话", "remind_at": "2099-01-02 09:30"})
    assert said.startswith("已记下待办「给冠鲁回电话」") and "2099-01-02 09:30" in said
    bt.todo_add(conn, {"title": "催料单"})
    listed = json.loads(bt.todo_list(conn, {}))
    assert listed["条数"] == 2
    by_title = {r["内容"]: r for r in listed["待办"]}
    assert by_title["给冠鲁回电话"]["提醒时间"] == "2099-01-02 09:30"
    assert by_title["给冠鲁回电话"]["到点没有"] == "还没到"
    assert by_title["催料单"]["提醒时间"] == "不提醒"
    assert by_title["催料单"]["来源"] == "这台电脑上（还没传到服务器）"
    assert listed["说明"] == "明言大脑服务器上的待办没取到：测试不联网；上面只有这台电脑上的"

    key = by_title["给冠鲁回电话"]["key"]
    said = bt.todo_update(conn, {"key": key, "title": "给冠鲁回电话（王总）", "remind_at": "", "done": True})
    assert "内容改成「给冠鲁回电话（王总）」" in said and "清掉了提醒时间" in said and "标成做完了" in said
    item = next(t for t in _todos() if t.key == key)
    assert item.title == "给冠鲁回电话（王总）" and item.remind_at == "" and item.done

    # 做完的缺省不列，include_done 才列
    assert json.loads(bt.todo_list(conn, {}))["条数"] == 1
    assert json.loads(bt.todo_list(conn, {"include_done": True}))["条数"] == 2

    said = bt.todo_delete(conn, {"keys": [key, "manual:不存在"]})
    assert "已删除 1 条待办" in said and "给冠鲁回电话（王总）" in said and "manual:不存在" in said
    assert [t.title for t in _todos()] == ["催料单"]


def test_todo_add_refuses_bad_input_and_writes_nothing(conn):
    assert "没有加" in bt.todo_add(conn, {"title": "  "})
    said = bt.todo_add(conn, {"title": "催款", "remind_at": "明天上午"})
    assert "不是「年-月-日 时:分」的样子" in said and "没有加" in said
    said = bt.todo_add(conn, {"title": "催款", "remind_at": "2026-02-30 09:00"})
    assert "不是一个真日子" in said
    assert _todos() == []


def test_todo_update_refuses_before_touching_the_file(conn):
    bt.todo_add(conn, {"title": "催料单"})
    key = _todos()[0].key
    assert "没有改" in bt.todo_update(conn, {"key": key})
    assert "没有改" in bt.todo_update(conn, {"key": key, "title": "新的", "remind_at": "下周"})
    assert "没有改" in bt.todo_update(conn, {"key": key, "done": "也许"})
    assert "没有改" in bt.todo_update(conn, {"key": key, "title": ""})
    assert _todos()[0].title == "催料单"                    # 一样都没动
    assert "没有这条待办" in bt.todo_update(conn, {"key": "manual:nope", "done": True})
    assert bt.todo_update(conn, {"key": "meeting:3:4", "done": True}) == \
        "明言大脑服务器上的待办没取到，没有改：测试不联网"
    assert "参数缺失" in bt.todo_update(conn, {"done": True})


def test_todo_update_treats_null_as_not_given(conn):
    """模型常把没打算改的参数也带上、值是 null：那不是「把内容改成空」，是没给。"""
    bt.todo_add(conn, {"title": "催料单", "remind_at": "2099-01-02 09:30"})
    key = _todos()[0].key
    said = bt.todo_update(conn, {"key": key, "title": None, "remind_at": None, "done": True})
    assert said == "待办「催料单」：标成做完了。"
    item = _todos()[0]
    assert item.done and item.title == "催料单" and item.remind_at == "2099-01-02 09:30"
    assert bt.brief_todo_update(conn, {"key": key, "title": None, "done": False}).said == "把待办「催料单」标成没做完。"


def test_todo_delete_needs_keys_and_says_why_server_ones_were_not_deleted(conn):
    assert "参数缺失" in bt.todo_delete(conn, {"keys": []})
    said = bt.todo_delete(conn, {"keys": ["meeting:3:4"]})
    assert said == "服务器上的待办没删成：测试不联网。一条都没有删。"


# ---- 2026-11-05 三端互通：登录着就读写明言大脑服务器上的那一张清单

@pytest.fixture
def server(monkeypatch):
    from tests.test_todo_feed import FakeClient, _card, _mine

    client = FakeClient([_card(11, 100, "寄样品", customer_name="山东冠鲁"), _mine(901, "周五回电话")])
    monkeypatch.setattr(bt, "_new_brain_client", lambda: client)
    return client


def test_todo_list_shows_server_todos_and_what_is_still_only_here(conn, server):
    from bll.todos import local_store

    local_store.add("还没传上去的")
    listed = json.loads(bt.todo_list(conn, {}))
    by_title = {r["内容"]: r for r in listed["待办"]}
    assert by_title["寄样品"]["来源"] == "会后（山东冠鲁）" and by_title["寄样品"]["能改内容"].startswith("不能")
    assert by_title["周五回电话"]["来源"] == "个人待办" and by_title["周五回电话"]["能改内容"] == "能"
    assert by_title["还没传上去的"]["来源"] == "这台电脑上（还没传到服务器）"
    assert "说明" not in listed and server.closed == 1


def test_todo_add_goes_to_the_server_and_falls_back_on_an_old_one(conn, server):
    said = bt.todo_add(conn, {"title": "催款", "remind_at": "2099-01-02 09:30"})
    assert said == "已记下待办「催款」，到 2099-01-02 09:30 提醒。"
    assert [c["title"] for c in server.cards if c.get("personal")] == ["周五回电话", "催款"]
    assert _todos() == []
    server.personal_api = False
    said = bt.todo_add(conn, {"title": "老服务器"})
    assert said == "已记下待办「老服务器」。（明言大脑服务器还不能存个人待办，先记在这台电脑上）"
    assert [t.title for t in _todos()] == ["老服务器"]


def test_todo_update_and_delete_on_the_server_and_ai_todos_only_tick(conn, server):
    said = bt.todo_update(conn, {"key": "meeting:900:901", "title": "周六回电话", "done": True})
    assert said == "待办「周五回电话」：内容改成「周六回电话」，标成做完了。"
    mine = next(c for c in server.cards if c["id"] == 901)
    assert mine["title"] == "周六回电话" and mine["resolved"] is True
    assert bt.todo_update(conn, {"key": "meeting:100:11", "title": "改它"}).startswith("AI 提的待办不能改内容")
    assert bt.brief_todo_update(conn, {"key": "meeting:100:11", "title": "改它"}).said == \
        "改待办「寄样品」的内容（这一条是会后自动提的，内容改不了）。"
    said = bt.todo_update(conn, {"key": "meeting:100:11", "remind_at": "2099-01-03 10:00", "done": True})
    assert said == "待办「寄样品」：提醒时间改成 2099-01-03 10:00，标成做完了。"
    assert bt.brief_todo_delete(conn, {"keys": ["meeting:900:901", "meeting:100:11"]}).said == \
        "删除待办「周六回电话」。另有 1 条没查到或删不了。"
    said = bt.todo_delete(conn, {"keys": ["meeting:900:901", "meeting:100:11"]})
    assert said.startswith("已删除 1 条待办：「周六回电话」。") and "AI 提的待办不能改内容、不能删" in said
    assert [c["id"] for c in server.cards] == [11]


def test_todo_briefs(conn):
    """确认卡与工具条上那一句（2026-12-06 起是 `brief_*`，原先的 `preview_*` 每行以「动的是：」开头）。"""
    got = bt.brief_todo_add(conn, {"title": "催款", "remind_at": "2099-01-02 09:30"})
    assert got.said == "记一条待办「催款」，到 2099-01-02 09:30 提醒。"
    assert [(r.name, r.value) for r in got.rows] == [("内容", "催款"), ("提醒时间", "2099-01-02 09:30")]
    assert bt.brief_todo_add(conn, {"title": "催款"}).said == "记一条待办「催款」，不提醒。"
    assert bt.brief_todo_add(conn, {"title": ""}).said == "记一条待办「（没给）」，不提醒。"
    assert bt.brief_todo_add(conn, {"title": "催款", "remind_at": "随便"}).said == \
        "记一条待办「催款」（提醒时间「随便」认不出）。"
    bt.todo_add(conn, {"title": "催料单"})
    key = _todos()[0].key
    assert bt.brief_todo_update(conn, {"key": key, "done": True}).said == "把待办「催料单」标成做完了。"
    # 查不到的那一条不摆它的 key
    assert bt.brief_todo_update(conn, {"key": "manual:nope", "done": True}).said == "把待办（没查到）标成做完了。"
    got = bt.brief_todo_update(conn, {"key": key, "title": "催合同", "remind_at": "2099-01-02 09:30"})
    assert got.said == "改待办「催料单」：内容改成「催合同」，提醒时间改成 2099-01-02 09:30。"
    assert [(r.name, r.value) for r in got.rows] == [
        ("哪一条", "催料单"), ("内容", "催料单 改成 催合同"), ("提醒时间", "不提醒 改成 2099-01-02 09:30")]
    # 2026-10-15：确认卡只留问题 + 对象，「删掉之后：找不回来」那一行删了
    assert bt.brief_todo_delete(conn, {"keys": [key]}).said == "删除待办「催料单」。"
    gone = bt.brief_todo_delete(conn, {"keys": ["manual:nope"]})
    assert gone.said == "删除待办：1 条都没查到或删不了。" and "manual" not in gone.said


# ================================================================ AI 收件箱

def test_inbox_status_reports_the_zero_model_verdict(tmp_path, monkeypatch):
    from bll.ai import llm_client
    from tests.inbox_builders import add_contract, add_file, add_material, add_order, new_db

    def no_model(*a, **k):
        raise AssertionError("收件箱查询不许叫模型")

    monkeypatch.setattr(llm_client, "chat", no_model)
    c = new_db(tmp_path)
    oid = add_order(c)
    c.execute("UPDATE orders SET order_no = 'JX260814051' WHERE id = ?", (oid,))   # 只认订单号（2026-10-23）
    cf = add_file(c, oid, "冠鲁合同.xls", doc_kind="contract")
    mf = add_file(c, oid, "冠鲁料单.xls", doc_kind="material_list")
    add_contract(c, oid, cf, requirements="1、精磨四边\n2、钢化打3C标+代码\n3、铁架裸片运至工地")
    add_material(c, oid, mf, [("6超白钢+12A+6超白钢", 1200, 2400), ("6超白钢+12A+6超白钢", 1000, None)])
    out = json.loads(bt.inbox_status(c, {"order_no": "JX260814051"}))
    assert out["订单号"] == "JX260814051" and out["订单 id"] == oid and out["文件夹里的文件"] == 2
    assert "合同号" not in out and "单据号" not in out
    assert out["结论"].startswith("收到")
    received = {r["项"]: r for r in out["已收到"]}
    assert any("磨边" in k or "边" in k for k in received), received
    assert out["没收到"], "冠鲁这一单缺业务员等几项"
    assert all("项" in r and "说明" in r for r in out["没收到"])
    assert "可推断" in out and all(r["注意"].startswith("这是推断") for r in out["可推断"])
    assert "零模型" in out["怎么算的"]
    c.close()


def test_inbox_status_not_found(conn):
    assert "没有找到订单号「JX999」" in bt.inbox_status(conn, {"order_no": "JX999"})
    assert "参数缺失" in bt.inbox_status(conn, {})
    assert "没有订单 id 为 99 的订单" in bt.inbox_status(conn, {"order_id": 99})


# ================================================================ 报价与价目表

def _seed_pricing(conn, *, bad_line=False) -> int:
    oid = int(conn.execute("INSERT INTO orders(order_no, customer) VALUES('JX260001001','山东冠鲁')").lastrowid)
    ml = int(conn.execute("INSERT INTO material_lists(order_id, project_name) VALUES(?, '歇甲庄')",
                          (oid,)).lastrowid)
    conn.execute("INSERT INTO material_lines(material_list_id, glass_no, product_config, width_mm, height_mm,"
                 " qty, remark) VALUES(?, '1-1', '6厚钢化', 1000, 2000, 2, '')", (ml,))
    if bad_line:
        conn.execute("INSERT INTO material_lines(material_list_id, glass_no, product_config, width_mm,"
                     " height_mm, qty, remark) VALUES(?, '1-2', '价目表里没有的配置', 1000, 1000, 1, '')", (ml,))
    conn.execute("INSERT INTO price_books(name, enabled) VALUES('标准价目表', 1)")
    conn.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(1, '6厚钢化', 128)")
    conn.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(1, '8厚钢化', 150)")
    conn.execute("INSERT INTO price_rules(price_book_id, name, kind, amount, condition_json, enabled, seq)"
                 " VALUES(1, '异形加价', 'percent_of_base', 15, ?, 1, 0)",
                 (json.dumps({"remark_contains": ["异形"]}, ensure_ascii=False),))
    conn.commit()
    return oid


def test_quote_preview_computes_without_saving(conn, price_ok):
    oid = _seed_pricing(conn)
    out = json.loads(bt.quote_preview(conn, {"order_no": "JX260001001"}))
    assert out["价目表"] == "标准价目表" and out["行数"] == 1 and out["订单号"] == "JX260001001"
    assert json.loads(bt.quote_preview(conn, {"order_id": oid}))["合计金额元"] == "512"
    row = out["明细"][0]
    assert row["玻璃编号"] == "1-1" and row["单价元每㎡"] == "128" and row["金额元"] == "512"
    assert out["合计金额元"] == "512" and out["合计面积㎡"] == "4"
    assert conn.execute("SELECT COUNT(*) FROM quotes").fetchone()[0] == 0


def test_quote_preview_unpriceable_line_gives_reason_and_no_total(conn, price_ok):
    _seed_pricing(conn, bad_line=True)
    out = json.loads(bt.quote_preview(conn, {"order_no": "JX260001001"}))
    bad = [r for r in out["明细"] if "算不出" in r]
    assert len(bad) == 1 and "金额元" not in bad[0]
    assert out["合计金额元"].startswith("不给出")


def test_quote_tools_refuse_without_price_permission(conn, price_denied):
    _seed_pricing(conn)
    for said in (bt.quote_preview(conn, {"order_no": "JX260001001"}), bt.price_books(conn, {}),
                 bt.price_books(conn, {"book_id": 1})):
        assert "没有查看价格的权限" in said and "128" not in said
    assert "没有存报价" in bt.quote_save(conn, {"order_no": "JX260001001"})
    assert conn.execute("SELECT COUNT(*) FROM quotes").fetchone()[0] == 0
    assert "没有删" in bt.price_rows_delete(conn, {"table": "price_items", "ids": [1]})
    assert conn.execute("SELECT COUNT(*) FROM price_items").fetchone()[0] == 2


def test_price_gate_unknown_refuses(conn, price_unknown):
    _seed_pricing(conn)
    said = bt.quote_preview(conn, {"order_no": "JX260001001"})
    assert "判不出" in said and "128" not in said and "RuntimeError" not in said


def test_quote_preview_not_found_and_no_material(conn, price_ok):
    assert "没有找到订单号「JX260404404」" in bt.quote_preview(conn, {"order_no": "JX260404404"})
    conn.execute("INSERT INTO orders(order_no, customer) VALUES('JX260001002','甲')")
    conn.commit()
    assert "还没有料单明细" in bt.quote_preview(conn, {"order_no": "JX260001002"})
    _seed_pricing(conn)
    assert "没有编号为 99 的价目表" in bt.quote_preview(conn, {"order_no": "JX260001001", "book_id": 99})


def test_quote_save_stores_a_new_version_each_time(conn, price_ok):
    _seed_pricing(conn)
    said = bt.quote_save(conn, {"order_no": "JX260001001"})
    assert said == "订单号「JX260001001」已存为第 1 版报价：共 1 行，合计面积 4 ㎡，合计金额 512 元。"
    assert "第 2 版" in bt.quote_save(conn, {"order_no": "JX260001001"})
    rows = conn.execute("SELECT version, total_amount FROM quotes ORDER BY version").fetchall()
    assert [(r[0], r[1]) for r in rows] == [(1, 512.0), (2, 512.0)]
    assert "没有存" in bt.quote_save(conn, {"order_no": "JX260404404"})


def test_brief_quote_save(conn, price_ok):
    _seed_pricing(conn)
    got = bt.brief_quote_save(conn, {"order_no": "JX260001001"})
    assert got.said == "给订单号「JX260001001」存一版报价：第 1 版，按「标准价目表」算，共 1 行，合计金额 512 元。"
    assert [(r.name, r.value) for r in got.rows] == [
        ("哪一单", "订单号「JX260001001」"), ("第几版", "第 1 版"), ("价目表", "标准价目表"), ("几行", "1 行"),
        ("合计金额", "512 元")]
    assert bt.brief_quote_save(conn, {"order_no": "JX260404404"}).said == \
        "给订单号「JX260404404」（没查到这一单）存一版报价。"
    assert bt.precheck_quote_save(conn, {"order_no": "JX260001001"}) == ""


def test_brief_quote_save_hides_money_without_permission(conn, price_denied):
    _seed_pricing(conn)
    got = bt.brief_quote_save(conn, {"order_no": "JX260001001"})
    assert got.said == "给订单号「JX260001001」存一版报价。"
    assert "512" not in got.said + "".join(r.value for r in got.rows)
    # 确认了也一定被拒的卡不弹（2026-12-06）：弹卡之前就回那一句，同 handler 开头说的
    held = bt.precheck_quote_save(conn, {"order_no": "JX260001001"})
    assert held == bt.quote_save(conn, {"order_no": "JX260001001"}) and held.endswith("没有存报价。")


def test_price_books_lists_books_and_one_book(conn, price_ok):
    _seed_pricing(conn)
    out = json.loads(bt.price_books(conn, {}))
    # 2026-12-06 起照约定价页的叫法：给谁用、现在在不在用、单价与另加的费用各几条
    assert out["价目表"] == [{"id": 1, "名称": "标准价目表", "给谁用": "其余客户", "现在": "在用", "单价": 2,
                           "另加的费用": 1}]
    one = json.loads(bt.price_books(conn, {"book_id": 1}))
    assert one["价目表"] == {"id": 1, "名称": "标准价目表", "给谁用": "其余客户", "现在": "在用"}
    assert [r["id"] for r in one["单价"]] == [1, 2]
    assert one["单价"][0]["单价元每㎡"] == "128" and one["单价"][0]["读作"] == "6厚钢化：128 元/㎡"
    rule = one["另加的费用"][0]
    assert rule["名字"] == "异形加价" and rule["读作"] == "备注或配置里有「异形」：加基价的 15%"
    assert "没有编号为 7 的价目表" in bt.price_books(conn, {"book_id": 7})


def test_price_rows_delete_and_preview(conn, price_ok):
    _seed_pricing(conn)
    got = bt.brief_price_rows_delete(conn, {"table": "price_items", "ids": [1, 9]})
    # 「删掉之后：…」2026-10-15 删了；2026-12-06 起是一句人话，库里没有的那一条照实写
    assert got.said == "删除约定价条目 2 条：「6厚钢化」（编号 1），单价 128 元/㎡；（编号 9，没查到）。"
    assert got.title == "删除约定价条目" and [(r.name, r.value) for r in got.rows] == [("哪一类", "单价")]
    fee = bt.brief_price_rows_delete(conn, {"table": "price_rules", "ids": [1]})
    assert fee.said.startswith("删除约定价条目 1 条：「") and "（编号 1），另加的费用 " in fee.said
    said = bt.price_rows_delete(conn, {"table": "price_items", "ids": [1, 9]})
    assert said == "已删除 1 条单价（编号 1）。编号 9 已经不在了。"     # 2026-12-06 起照约定价页的叫法
    assert [r[0] for r in conn.execute("SELECT id FROM price_items")] == [2]
    assert "已删除 1 条另加的费用" in bt.price_rows_delete(conn, {"table": "price_rules", "ids": [1]})
    assert "table 只能是" in bt.price_rows_delete(conn, {"table": "orders", "ids": [1]})
    assert "参数缺失" in bt.price_rows_delete(conn, {"table": "price_items", "ids": ["一"]})
    assert bt.brief_price_rows_delete(conn, {"table": "price_items", "ids": [404]}).said == \
        "删除约定价条目 1 条：（编号 404，没查到）。"
    assert bt.brief_price_rows_delete(conn, {"table": "orders", "ids": [1]}).said == \
        "删除约定价条目（没说清是单价还是另加的费用）。"


def test_brief_price_rows_delete_hides_price_without_permission(conn, price_denied):
    """价过 handler 那几道闸：没有看价权限时只说删几条，名字与价都不摆。"""
    _seed_pricing(conn)
    got = bt.brief_price_rows_delete(conn, {"table": "price_items", "ids": [1]})
    assert got.said == "删除约定价条目 1 条。" and not got.lines
    assert "128" not in got.said + "".join(r.value for r in got.rows)


def test_delete_price_rows_only_takes_the_two_price_tables(conn):
    from bll.pricing.engine import delete_price_rows

    _seed_pricing(conn)
    before = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
    for bad in ("orders", "price_books", "price_items; DROP TABLE orders", "", "PRICE_ITEMS"):
        said = delete_price_rows(conn, bad, [1])
        assert said.startswith("不能删") and "price_items" in said
    assert conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == before
    assert conn.execute("SELECT COUNT(*) FROM price_items").fetchone()[0] == 2
    assert delete_price_rows(conn, "price_items", [7, 8]) == "编号 7、8 已经不在了。一条都没有删。"
    assert "不是整数" in delete_price_rows(conn, "price_items", ["x"])
    assert delete_price_rows(conn, "price_items", [1, 1, 2]) == "已删除 2 条单价（编号 1、2）。"


def test_pricing_page_delete_row_goes_through_the_engine(tmp_path, monkeypatch):
    """价目表的删除走 `engine.delete_price_rows`；提示条说那一句（删了几条、编号，2026-10-14 起）。
    2026-12-06 起这两张表在报价页「价目表」→「约定价」（`activity/agreed_prices_panel.py`），判据一处没改。"""
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    path = str(tmp_path / "pricing_ui.db")
    c = db_mod.connect(path)
    _seed_pricing(c)
    c.close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(path))
    calls = []
    import bll.pricing.engine as engine

    real_delete = engine.delete_price_rows
    monkeypatch.setattr(engine, "delete_price_rows", lambda *a, **k: calls.append(a[1:]) or real_delete(*a, **k))

    from activity.pricing_activity import PricingActivity

    page = PricingActivity()
    page._exec_dialogs = False                                   # noqa: SLF001 - 删之前那一问不弹
    page.apply_params({"focus": "prices", "tab": "books"})       # 2026-12-04 价目表在报价页「价目表」那一段
    panel = page._prices.books                                   # noqa: SLF001
    assert panel._items_table.rowCount() == 2                    # noqa: SLF001
    panel._items_table.selectRow(0)                              # noqa: SLF001
    panel.delete_rows("price_items")
    assert page._hint.text().startswith("已删除 1 条单价")         # noqa: SLF001 - 说 bll 那一句（2026-10-14）
    assert panel._items_table.rowCount() == 1                    # noqa: SLF001
    assert calls == [("price_items", [1])]
    page.deleteLater()


# ================================================================ 归一词典

def _norm(conn, dict_type, variant, standard, status="confirmed") -> int:
    cur = conn.execute("INSERT INTO normalize_dict(dict_type, variant, standard, status) VALUES(?,?,?,?)",
                       (dict_type, variant, standard, status))
    conn.commit()
    return int(cur.lastrowid)


def test_normalize_list_filters(conn):
    _norm(conn, "品名", "精磨", "精磨边")
    _norm(conn, "品名", "粗磨", "粗磨边", status="pending")
    _norm(conn, "客户名", "冠鲁", "山东冠鲁玻璃有限公司")
    out = json.loads(bt.normalize_list(conn, {"limit": 500}))
    # 2026-12-05：本厂的三条在前（有 id），后面是随程序发的行业术语（没有 id）
    assert out["本厂的"] == 3 and out["随程序发的"] > 0
    assert out["符合条件的"] == out["本厂的"] + out["随程序发的"]
    own = [r for r in out["词条"] if "id" in r]
    assert len(own) == 3 and out["词条"][:3] == own
    assert {r["状态"] for r in own} == {"生效", "待确认"}
    assert {r["状态"] for r in out["词条"] if "id" not in r} == {"随程序发"}
    xinyi = json.loads(bt.normalize_list(conn, {"keyword": "XDTN0080"}))["词条"]
    assert xinyi and xinyi[0]["哪家的写法"] == "信义" and "双银" in xinyi[0]["标准写法"]
    pend = json.loads(bt.normalize_list(conn, {"status": "pending"}))
    assert [r["别写法"] for r in pend["词条"]] == ["粗磨"]
    hit = json.loads(bt.normalize_list(conn, {"keyword": "冠鲁"}))
    assert [r["标准写法"] for r in hit["词条"]] == ["山东冠鲁玻璃有限公司"]
    lim = json.loads(bt.normalize_list(conn, {"limit": 1}))
    assert len(lim["词条"]) == 1 and "没列出的" in lim
    assert "status 只能是" in bt.normalize_list(conn, {"status": "maybe"})


def test_normalize_add_goes_through_the_gate(conn, as_user):
    as_user(_who())
    said = bt.normalize_add(conn, {"dict_type": "品名", "variant": "精磨", "standard": "精磨边"})
    assert said.endswith("（待确认：没有「维护 AI 规则」权限）。"), said
    assert conn.execute("SELECT status FROM normalize_dict").fetchone()[0] == "pending"
    as_user(_who("rules.edit"))
    assert bt.normalize_add(conn, {"dict_type": "品名", "variant": "粗磨", "standard": "粗磨边"}).startswith("已添加")
    assert "都要填" in bt.normalize_add(conn, {"dict_type": "品名", "variant": "", "standard": "x"})


def test_normalize_delete_and_confirm(conn, as_user):
    a = _norm(conn, "品名", "精磨", "精磨边", status="pending")
    b = _norm(conn, "品名", "粗磨", "粗磨边")
    as_user(_who())
    assert "没有删" in bt.normalize_delete(conn, {"ids": [a]})
    assert "没有确认" in bt.normalize_confirm(conn, {"ids": [a]})
    as_user(_who("kb.review"))
    said = bt.normalize_confirm(conn, {"ids": [a, b, 99]})
    assert said.startswith("已确认 1 条") and f"编号 {b} 本来就生效" in said and "编号 99 不在词典里" in said
    assert "没有待确认的词条" in bt.normalize_confirm(conn, {"ids": [b]})
    as_user(_who("rules.edit"))
    said = bt.normalize_delete(conn, {"ids": [a, 99]})
    assert said.startswith("已删除 1 条") and "编号 99 本来就不在词典里" in said
    assert "不在词典里，没有删" in bt.normalize_delete(conn, {"ids": [99]})
    assert "参数缺失" in bt.normalize_delete(conn, {"ids": []})
    assert [r[0] for r in conn.execute("SELECT id FROM normalize_dict")] == [b]


def test_normalize_previews(conn, as_user):
    a = _norm(conn, "品名", "精磨", "精磨边", status="pending")
    b = _norm(conn, "品名", "粗磨", "粗磨边")
    as_user(_who())
    add = bt.preview_normalize_add(conn, {"dict_type": "品名", "variant": "钢", "standard": "钢化"})
    assert add == ["动的是：新加归一词条「钢」统一写成「钢化」（品名），存成待确认的提议（没有「维护 AI 规则」权限）"]
    assert bt.preview_normalize_add(conn, {"dict_type": "品名"}) == []
    # 删、确认 2026-12-06 起是一句人话（`brief_*`）；「删掉之后：…」与后果说明 2026-10-15 删了
    dele = bt.brief_normalize_delete(conn, {"ids": [a, 99]})
    assert dele.said == f"删除归一词条 1 条：「精磨」统一写成「精磨边」（品名，编号 {a}）、（编号 99，没查到）。"
    assert bt.brief_normalize_delete(conn, {"ids": [99]}).said == "删除归一词条：（编号 99，没查到）。"
    conf = bt.brief_normalize_confirm(conn, {"ids": [a, b]})
    assert conf.said == f"确认归一词条 1 条：「精磨」统一写成「精磨边」（品名，编号 {a}）。另有 1 条本来就生效。"
    assert bt.brief_normalize_confirm(conn, {"ids": [b]}).said == "确认归一词条：没有待确认的。另有 1 条本来就生效。"


def test_previews_never_raise_on_garbage(conn):
    garbage = {"ids": "x", "keys": 3, "order_no": None, "table": 5}
    assert bt.preview_normalize_add(conn, garbage) == []
    # 2026-12-06 起别的写工具交的是 `brief_*`：参数乱七八糟也出得来一句（句号结尾），不抛
    for fn in (bt.brief_todo_add, bt.brief_todo_update, bt.brief_todo_delete, bt.brief_quote_save,
               bt.brief_price_rows_delete, bt.brief_normalize_delete, bt.brief_normalize_confirm,
               bt.brief_cost_price_update):
        assert fn(conn, garbage).said.endswith("。")
