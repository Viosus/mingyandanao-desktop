"""一单只有一个号：订单号（2026-10-23 用户「把现有结构里的合同号和任务单号都弃用，只用订单号，
也就是 JX 开头的 ERP 系统里的唯一号」）。

拍板（问过用户）：没有 JX 号的单空着、界面写「未提供」，不再出 LS 临时号；纸面合同上的合同号彻底不读；
订单表新加一列 `order_no`，老数据里认得出的 JX 号搬过去；单据号一起弃用。
"""

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.store import db, order_no_move, order_ops  # noqa: E402


# ---------------------------------------------------------------- 号的形态

def test_order_numbers_are_folded_and_split_suffix_dropped():
    assert order_ops.normalize_order_no(" jx260801004 ") == "JX260801004"
    assert order_ops.normalize_order_no("JX２６０８０１００４") == "JX260801004"     # 全角数字
    assert order_ops.normalize_order_no("JX260801004.1") == "JX260801004"           # 任务单的分单序
    assert order_ops.is_order_no("JX260801004.12")
    for bad in ("LS260904001", "20260814051-1", "S2026001", "JX-1", ""):
        assert not order_ops.is_order_no(bad)
    assert order_ops.order_no_problem("JX260801004") == ""
    assert "不是订单号的形态" in order_ops.order_no_problem("LS260904001")


def test_pattern_comes_from_config(monkeypatch):
    monkeypatch.setattr(order_ops, "load_app_config",
                        lambda: {"order_no": {"external_pattern": r"^MZ\d{6}$"}})
    assert order_ops.is_order_no("mz123456") and not order_ops.is_order_no("JX260801004")
    monkeypatch.setattr(order_ops, "load_app_config", lambda: {"order_no": {"external_pattern": "("}})
    assert order_ops.is_order_no("JX260801004")          # 写坏了回落缺省


# ---------------------------------------------------------------- 建单 / 填号

def test_create_order_without_number_stays_blank():
    conn = db.connect(":memory:")
    oid, no = order_ops.create_order(conn, customer="山东冠鲁玻璃")
    assert no == ""
    row = conn.execute("SELECT order_no, contract_no FROM orders WHERE id = ?", (oid,)).fetchone()
    assert row["order_no"] == "" and row["contract_no"] == ""      # 没有 LS 临时号
    assert order_ops.order_no_text({"order_no": ""}) == "未提供"
    assert "未提供" in order_ops.order_said({"customer": "山东冠鲁玻璃", "project_name": "A地块"})


def test_create_order_with_number_checks_shape_and_uniqueness():
    conn = db.connect(":memory:")
    oid, no = order_ops.create_order(conn, customer="甲", order_no="jx260904001")
    assert no == "JX260904001"
    assert order_ops.find_order(conn, "JX260904001")["id"] == oid
    with pytest.raises(ValueError, match="已经有一单"):
        order_ops.create_order(conn, customer="乙", order_no="JX260904001")
    with pytest.raises(ValueError, match="不是订单号的形态"):
        order_ops.create_order(conn, customer="乙", order_no="LS260904001")
    # JX 号只核形态，不再要求库里先有带这个号的任务单
    oid2, no2 = order_ops.create_order(conn, customer="乙", order_no="JX260904002")
    assert no2 == "JX260904002" and oid2 != oid


def test_set_order_no_fills_changes_and_clears():
    conn = db.connect(":memory:")
    oid, _ = order_ops.create_order(conn, customer="甲")
    assert "已填上" in order_ops.set_order_no(conn, oid, "JX260904001")
    assert "改成" in order_ops.set_order_no(conn, oid, "JX260904002.1")
    assert order_ops.order_no_of(conn, oid) == "JX260904002"
    other, _ = order_ops.create_order(conn, customer="乙", order_no="JX260904003")
    with pytest.raises(ValueError, match="另一单"):
        order_ops.set_order_no(conn, oid, "JX260904003")
    with pytest.raises(ValueError, match="形态"):
        order_ops.set_order_no(conn, oid, "LS1")
    assert "已清掉" in order_ops.set_order_no(conn, oid, "")
    assert order_ops.order_no_of(conn, oid) == ""
    actions = [r["action"] for r in conn.execute("SELECT action FROM change_log WHERE order_id = ?", (oid,))]
    assert actions.count("set_order_no") == 3


def test_adopt_order_finds_or_creates_by_order_no():
    conn = db.connect(":memory:")
    oid, created = order_ops.adopt_order(conn, "JX260801001", customer="甲", project_name="一期")
    assert created
    again, created2 = order_ops.adopt_order(conn, "JX260801001", customer="乙")
    assert again == oid and not created2
    row = conn.execute("SELECT order_no, customer, source FROM orders WHERE id = ?", (oid,)).fetchone()
    assert (row["order_no"], row["customer"], row["source"]) == ("JX260801001", "甲", "lkd")


def test_visible_lookup_and_missing_wording():
    conn = db.connect(":memory:")
    order_ops.create_order(conn, customer="甲", order_no="JX260904001")
    assert order_ops.find_visible_order(conn, "jx260904001") is not None
    assert order_ops.missing_order_said(conn, "JX999999999") == "没有找到订单号「JX999999999」"


# ---------------------------------------------------------------- 老数据搬家

def _old_style_db(path: Path) -> None:
    """建一个 2026-10-23 之前的单机库：orders 没有 order_no 那一列（照现在的建表语句去掉那一行建，
    不用 `ALTER TABLE … DROP COLUMN`——Win7 那套 Python 3.8 带的 SQLite 没有它）。"""
    orders_ddl = db._TABLES["orders"].format(name="orders")                 # noqa: SLF001
    orders_ddl = orders_ddl.replace("    order_no TEXT NOT NULL DEFAULT '',\n", "")
    assert "\n    order_no TEXT" not in orders_ddl
    raw = sqlite3.connect(path)
    raw.execute(orders_ddl)
    raw.execute(db._TABLES["task_sheets"].format(name="task_sheets"))       # noqa: SLF001
    rows = [
        (1, "JX260801001", ""),               # 合同号就是 JX 号
        (2, "LS260901001", "JX260801002"),    # 临时号，但记过 ERP 号
        (3, "20260814051-1", ""),             # 纸面合同号：认不出，空着
        (4, "LS260901002", ""),               # 临时号、挂着任务单 JX260801004.1
        (5, "JX260801005", "JX260801006"),    # 两个不一样的号：要人定
        (6, "LS260901003", ""),               # 任务单号也是 JX260801001：给第 1 单
    ]
    for oid, contract_no, external in rows:
        raw.execute("INSERT INTO orders(id, contract_no, external_order_no, customer) VALUES(?,?,?,'甲')",
                    (oid, contract_no, external))
    raw.execute("INSERT INTO task_sheets(order_id, task_no) VALUES(4, 'JX260801004.1')")
    raw.execute("INSERT INTO task_sheets(order_id, task_no) VALUES(4, 'JX260801004.2')")
    raw.execute("INSERT INTO task_sheets(order_id, task_no) VALUES(6, 'JX260801001.3')")
    raw.execute("PRAGMA user_version = 0")
    raw.commit()
    raw.close()


def test_plan_reads_old_columns_and_leaves_ambiguity_to_people(tmp_path):
    path = tmp_path / "erpf.db"
    _old_style_db(path)
    raw = sqlite3.connect(path)
    raw.execute("ALTER TABLE orders ADD COLUMN order_no TEXT NOT NULL DEFAULT ''")
    raw.commit()
    raw.row_factory = sqlite3.Row
    plan = order_no_move.plan(raw)
    assert [(oid, no) for oid, no, _how in plan.assign] == [
        (1, "JX260801001"), (2, "JX260801002"), (4, "JX260801004")]
    assert plan.ambiguous == [(5, ["JX260801005", "JX260801006"])]
    assert plan.lost == [(6, "JX260801001", 1)]
    assert plan.blank == 1
    raw.close()


def test_old_single_machine_db_gets_order_numbers_once(tmp_path):
    path = tmp_path / "erpf.db"
    _old_style_db(path)
    conn = db.connect(path)              # 补列那一刻搬一次
    got = {int(r["id"]): r["order_no"] for r in conn.execute("SELECT id, order_no FROM orders")}
    assert got == {1: "JX260801001", 2: "JX260801002", 3: "", 4: "JX260801004", 5: "", 6: ""}
    # 过渡期：临时号那一格跟着写成订单号（还没升级的 1.5.0 按 contract_no 认单）；纸面合同号、没认出号的单不动
    old = {int(r["id"]): r["contract_no"] for r in conn.execute("SELECT id, contract_no FROM orders")}
    assert old == {1: "JX260801001", 2: "JX260801002", 3: "20260814051-1", 4: "JX260801004",
                   5: "JX260801005", 6: "LS260901003"}
    # 人后来清掉的号不会被再填回去：列已经在了，就不再搬
    order_ops.set_order_no(conn, 1, "")
    conn.close()
    raw = sqlite3.connect(path)
    raw.execute("PRAGMA user_version = 0")          # 逼它再跑一次建表
    raw.commit()
    raw.close()
    conn = db.connect(path)
    assert conn.execute("SELECT order_no FROM orders WHERE id = 1").fetchone()[0] == ""
    conn.close()


def test_unique_index_holds_one_number_to_one_order():
    from bll.store import dbapi

    conn = db.connect(":memory:")
    conn.execute("INSERT INTO orders(order_no, customer) VALUES('JX260801001', '甲')")
    conn.execute("INSERT INTO orders(order_no, customer) VALUES('', '乙')")
    conn.execute("INSERT INTO orders(order_no, customer) VALUES('', '丙')")      # 空号放行多个
    with pytest.raises(dbapi.IntegrityError):
        conn.execute("INSERT INTO orders(order_no, customer) VALUES('JX260801001', '丁')")


# ---------------------------------------------------------------- 导入

class _Sheet:
    def __init__(self, task_no, customer="甲"):
        self.task_no = task_no
        self.customer = customer
        self.project_name = ""
        self.order_date = ""


def test_task_sheet_number_becomes_the_order_number():
    from bll.sources import importer

    conn = db.connect(":memory:")
    assert importer.sheet_order_no(_Sheet("JX260801004.2")) == "JX260801004"
    assert importer.sheet_order_no(_Sheet("ABC")) == ""
    oid, created = importer.adopt_order_for_sheet(conn, _Sheet("JX260801004.1"))
    assert created and order_ops.order_no_of(conn, oid) == "JX260801004"


def test_task_sheets_imported_into_a_numberless_folder_fill_its_number():
    from bll.sources import importer

    conn = db.connect(":memory:")
    oid, _ = order_ops.create_order(conn, customer="甲")
    said = importer._fill_order_no_from_sheets(conn, oid, [_Sheet("JX260801004.1"), _Sheet("JX260801004.2")])
    assert "已填上 JX260801004" in said
    assert order_ops.order_no_of(conn, oid) == "JX260801004"
    # 已经有号、任务单上的不一样：不动，照实说
    said = importer._fill_order_no_from_sheets(conn, oid, [_Sheet("JX260801009.1")])
    assert "不一样" in said and order_ops.order_no_of(conn, oid) == "JX260801004"
    # 这个号已经在别的单上：不填
    other, _ = order_ops.create_order(conn, customer="乙")
    said = importer._fill_order_no_from_sheets(conn, other, [_Sheet("JX260801004.3")])
    assert "已经在另一单上" in said and order_ops.order_no_of(conn, other) == ""
    # 几个号：不替人挑
    said = importer._fill_order_no_from_sheets(conn, other, [_Sheet("JX260801007.1"), _Sheet("JX260801008.1")])
    assert "几个订单号" in said and order_ops.order_no_of(conn, other) == ""


def test_contract_goes_to_the_open_folder_or_a_new_numberless_order(tmp_path):
    from bll.sources import importer
    from schemas.order import Contract

    conn = db.connect(":memory:")
    src = tmp_path / "合同.xls"
    src.write_bytes(b"x")
    oid, _ = order_ops.create_order(conn, customer="甲", order_no="JX260801001")
    contract = Contract(customer="乙", order_date="2026-08-14")
    got, said = importer.contract_order_id(conn, src, contract, oid)
    assert got == oid and said == ""
    new, said = importer.contract_order_id(conn, src, contract, None)
    assert new != oid and "未提供" in said
    assert order_ops.order_no_of(conn, new) == ""
    assert not hasattr(contract, "contract_no")      # 合同号彻底不读


# ---------------------------------------------------------------- 检索 / 显示

def test_search_box_matches_order_numbers_only():
    from bll.store import order_filter

    conn = db.connect(":memory:")
    a, _ = order_ops.create_order(conn, customer="甲", order_no="JX260801001")
    conn.execute("INSERT INTO orders(contract_no, doc_no, customer) VALUES('JX260801009', 'S001', '乙')")
    f = order_filter.resolve_filters(conn, order_no="jx260801001.1")
    assert f.order_ids == (a,)
    assert order_filter.resolve_filters(conn, order_no="JX260801009").order_ids == ()     # 老列不认
    assert order_filter.resolve_filters(conn, order_no="S001").order_ids == ()
    assert "订单号「" in f.describe()


def test_card_shows_order_number_or_says_missing():
    from bll.widgets import card_text

    values = card_text.order_values({"order_no": "", "customer": "甲", "status": "draft"})
    assert len(values) == 7 and values[0] == "未提供"
    item = card_text.folder_card({"id": 1, "order_no": "JX260801001", "customer": "甲", "project_name": "一期"})
    assert "JX260801001" in item.lines
    item = card_text.folder_card({"id": 2, "order_no": "", "customer": "甲", "project_name": "一期"})
    assert "订单号：未提供" in item.lines
    assert card_text._norm_sort("contract_no") == "order_no"


def test_chat_conversion_fills_the_contract_box_only_from_one_numbered_order():
    """明言AI 转合同时「合同号」那一格填文件所在那一单的订单号：几份不在同一单、没挂单、没号都空着。"""
    from bll.ai.file_tools import _order_no_of_files

    conn = db.connect(":memory:")
    a, _ = order_ops.create_order(conn, customer="甲", order_no="JX260801001")
    b, _ = order_ops.create_order(conn, customer="乙")
    f1 = conn.execute("INSERT INTO files(sha256, src_path, order_id) VALUES('1','a.xls',?)", (a,)).lastrowid
    f2 = conn.execute("INSERT INTO files(sha256, src_path, order_id) VALUES('2','b.xls',?)", (a,)).lastrowid
    f3 = conn.execute("INSERT INTO files(sha256, src_path, order_id) VALUES('3','c.xls',?)", (b,)).lastrowid
    f4 = conn.execute("INSERT INTO files(sha256, src_path) VALUES('4','d.xls')").lastrowid
    assert _order_no_of_files(conn, [f1, f2]) == "JX260801001"
    assert _order_no_of_files(conn, [f1, f3]) == ""
    assert _order_no_of_files(conn, [f3]) == ""
    assert _order_no_of_files(conn, [f4]) == ""
