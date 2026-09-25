"""快速跳转（Ctrl+K）：查询层 bll/search/quick.py 与常用功能 bll/store/kb_actions.py。

它接替退休的索引栏：索引树的「客户 → 合同 / 任务单」、它的搜索框、「常用功能」按钮，功能都在这里。
所以原先锁索引栏的那几条意图搬到这里锁：从库里长出来、点了带对参数跳、绑了页面的常用功能跳过去、
没绑页面的交给 AI、查不出来的一组说「列不出」不说「没有」。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.search.quick import Hit, match_pages, search_local  # noqa: E402
from bll.store import db  # noqa: E402
from bll.store.kb_actions import list_actions  # noqa: E402


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "erpf.db"))
    c.execute("INSERT INTO orders(contract_no, customer, project_name, doc_no)"
              " VALUES('HT-1','山东冠鲁','歇甲庄村 A 地块','S2601')")
    c.execute("INSERT INTO orders(contract_no, customer, project_name) VALUES('LS-2','北京孙建峰','')")
    for i, cust in enumerate(("山东冠鲁", "山东冠鲁", "北京孙建峰")):
        c.execute("INSERT INTO task_sheets(task_no, customer) VALUES(?,?)", (f"JX{i}", cust))
    oid = c.execute("SELECT id FROM orders WHERE contract_no='HT-1'").fetchone()[0]
    c.execute("INSERT INTO files(src_path, order_id, doc_kind) VALUES(?,?,?)",
              (r"D:\客户\冠鲁\26.8.13山东冠鲁料单.xls", oid, "material_list"))
    c.execute("INSERT INTO files(src_path, doc_kind) VALUES(?,?)",
              (r"D:\客户\冠鲁\导出\冠鲁合同导出.xlsx", "export"))
    c.execute("INSERT INTO kb_entries(kind, title, body, action_json) VALUES(?,?,?,?)",
              ("action", "看冠鲁的单", "", json.dumps({"page": "orders",
                                                     "params": {"keyword": "冠鲁"}})))
    c.execute("INSERT INTO kb_entries(kind, title, body, action_json) VALUES(?,?,?,?)",
              ("action", "每日核对小结", "把今天核对出的问题列一下", "{}"))
    c.execute("INSERT INTO kb_entries(kind, title, body) VALUES(?,?,?)",
              ("note", "冠鲁带料", "客户带料要去掉切割工序"))
    c.commit()
    yield c
    c.close()


def test_orders_and_customers_come_from_the_database(conn) -> None:
    hits, problems = search_local(conn, "冠鲁")
    assert not problems
    order = next(h for h in hits if h.group == "资源" and h.title == "歇甲庄村 A 地块")
    assert order.page == "orders" and order.params == {"order_no": "HT-1"}
    customer = next(h for h in hits if h.group == "资源" and h.title == "山东冠鲁")
    assert customer.params == {"customer": "山东冠鲁"}, "客户那一条按客户名筛，不锁第一单"
    assert "任务单 2 张" in customer.subtitle


def test_an_order_without_a_project_name_says_so(conn) -> None:
    hits, _ = search_local(conn, "LS-2")
    hit = next(h for h in hits if h.group == "资源")
    assert hit.title == "合同号 LS-2", "项目名空着时拿合同号当标题，不编一个项目名"


def test_files_match_by_file_name_and_skip_products(conn) -> None:
    hits, _ = search_local(conn, "冠鲁")
    files = [h for h in hits if h.group == "文件"]
    assert [h.title for h in files] == ["26.8.13山东冠鲁料单.xls"], "导出件不是资料，不列"
    assert files[0].params == {"order_no": "HT-1", "focus": "files"}


def test_a_file_hit_lands_where_that_file_is_listed(conn) -> None:
    """跳过去之后要看得见这份文件（2026-09-24 P6 复核）：资源页改版后 focus=files 是「进当前单的
    文件夹」，没挂单的文件原先也带它，于是进了人上回点中的那一单、列的是别家的文件。
    没挂单的走「当前范围的全部文件」；挂在一张还没有合同号的单上的按订单编号锁（空号锁不上）。"""
    oid = conn.execute("INSERT INTO orders(contract_no, customer) VALUES('', '无号客户')").lastrowid
    conn.execute("INSERT INTO files(src_path, order_id, doc_kind) VALUES(?,?,?)",
                  (r"D:\客户\无号\无号单的图纸.dxf", oid, "drawing"))
    conn.execute("INSERT INTO files(src_path, doc_kind) VALUES(?,?)",
                  (r"D:\客户\散件\没挂单的图纸.dxf", "drawing"))
    conn.commit()
    hits, _ = search_local(conn, "图纸")
    by_title = {h.title: h for h in hits if h.group == "文件"}
    assert by_title["没挂单的图纸.dxf"].params == {"focus": "scope"}
    assert by_title["没挂单的图纸.dxf"].subtitle == "还没归到哪一单"
    assert by_title["无号单的图纸.dxf"].params == {"order_id": oid, "focus": "files"}


def test_kb_and_actions(conn) -> None:
    hits, _ = search_local(conn, "冠鲁")
    kb = next(h for h in hits if h.group == "知识库")
    assert kb.page == "kb" and kb.params["keyword"] == "冠鲁"
    action = next(h for h in hits if h.group == "常用功能")
    assert action.page == "orders" and action.params == {"keyword": "冠鲁"}


def test_empty_query_shows_only_the_common_actions(conn) -> None:
    hits, _ = search_local(conn, "")
    assert {h.group for h in hits} == {"常用功能"}
    unbound = next(h for h in hits if h.title == "每日核对小结")
    assert unbound.page == "" and unbound.ask == "把今天核对出的问题列一下", "没绑页面的交给 AI"


def test_a_group_that_cannot_be_listed_says_so_instead_of_nothing() -> None:
    """库打不开 / 表缺列：那一组说「列不出来」，不当成「没有」（全仓口径）。"""
    class _Broken:
        def execute(self, *_a, **_k):
            raise RuntimeError("表不存在")

    hits, problems = search_local(_Broken(), "冠鲁")
    assert hits == []
    assert problems and all("列不出来" in p for p in problems)


def test_list_actions_tolerates_broken_json(conn) -> None:
    conn.execute("INSERT INTO kb_entries(kind, title, body, action_json) VALUES(?,?,?,?)",
                 ("action", "坏的", "正文", "{不是 JSON"))
    conn.commit()
    got = {a["title"]: a for a in list_actions(conn)}
    assert got["坏的"]["page"] == "" and got["坏的"]["body"] == "正文"


def test_pages_match_by_name_and_alias() -> None:
    entries = [("pricing", "报价", ("价目表", "加价"), "在「资源」里"),
               ("dict", "词典与话术库", ("话术", "归一"), "在「知识库」里")]
    assert [h.page for h in match_pages("价目表", entries)] == ["pricing"]
    assert [h.page for h in match_pages("话术", entries)] == ["dict"]
    assert len(match_pages("", entries)) == 2, "没打字时列出全部页面"
    assert match_pages("价目表", entries)[0].subtitle == "在「资源」里"


def test_hit_defaults_are_independent() -> None:
    a, b = Hit("资源", "a"), Hit("资源", "b")
    assert a.params == {} and a.params is not b.params
