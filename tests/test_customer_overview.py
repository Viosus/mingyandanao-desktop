"""客户工作台的聚合读取（bll/store/customer_overview.py）。

锁三件事：文件四路并集且不含导出产物；沟通记录倒序限量；找不到档案如实说。
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.store import chat_records, customer_overview, db  # noqa: E402


def _seed(conn):
    from bll.sources.store import add_data_source, upsert_customer

    cid = upsert_customer(conn, "山东冠鲁玻璃", short_name="冠鲁", aliases=["冠鲁玻璃"])
    conn.execute("INSERT INTO orders(contract_no, customer, project_name) VALUES('JX-1','山东冠鲁玻璃','歇甲庄')")
    o1 = conn.execute("SELECT id FROM orders WHERE contract_no='JX-1'").fetchone()[0]
    conn.execute("INSERT INTO orders(contract_no, customer, project_name) VALUES('JX-2','别家','别的项目')")
    o2 = conn.execute("SELECT id FROM orders WHERE contract_no='JX-2'").fetchone()[0]

    def file(src, *, order_id=None, doc_kind="", customer="", source_id=None, size=None):
        cur = conn.execute(
            "INSERT INTO files(order_id, sha256, src_path, kind, doc_kind, customer, source_id, size_bytes)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (order_id, "x", src, "k", doc_kind, customer, source_id, size))
        return int(cur.lastrowid)

    f_order = file("D:/客户/a.xls", order_id=o1, doc_kind="material_list", size=2048)
    f_tag = file("D:/客户/b.dwg", doc_kind="drawing", customer="冠鲁玻璃")
    f_sheet = file("D:/客户/c.pdf", doc_kind="task_sheet")
    conn.execute("INSERT INTO task_sheets(task_no, customer, file_id, order_date)"
                 " VALUES('T1','山东冠鲁玻璃',?,'2026-08-01')", (f_sheet,))
    conn.execute("INSERT INTO task_sheets(task_no, customer, file_id, order_date)"
                 " VALUES('T2','冠鲁玻璃',?,'2026-08-05')", (f_sheet,))
    f_export = file("D:/out/分单.xlsx", order_id=o1, doc_kind="export")
    f_ledger = file("D:/out/台账.xlsx", doc_kind="ledger", customer="山东冠鲁玻璃")
    f_other = file("D:/客户/z.xls", order_id=o2, doc_kind="material_list")
    sid = add_data_source(conn, "D:/客户/山东冠鲁", customer_name="山东冠鲁玻璃")
    f_source = file("D:/客户/山东冠鲁/d.png", doc_kind="unknown", source_id=sid)

    for i, (at, who, text) in enumerate((
            ("2026-09-01 10:00:00", "张三", "料单发你了"),
            ("2026-09-01 10:05:00", "李四", "收到"),
            ("2026-09-02 09:00:00", "张三", "[图片]"))):
        chat_records.add_message(conn, customer="山东冠鲁玻璃" if i < 2 else "冠鲁玻璃",
                                 sender=who, content=text, sent_at=at,
                                 message_type="image" if text.startswith("[图片]") else "text")
    chat_records.add_message(conn, customer="别家", sender="王五", content="无关", sent_at="2026-09-03 08:00:00")
    conn.commit()
    return {"cid": cid, "o1": o1, "o2": o2, "f_order": f_order, "f_tag": f_tag,
            "f_sheet": f_sheet, "f_export": f_export, "f_ledger": f_ledger,
            "f_other": f_other, "f_source": f_source}


def test_overview_files_union_and_excludes_exports():
    conn = db.connect(":memory:")
    ids = _seed(conn)
    ov = customer_overview.build_overview(conn, "山东冠鲁玻璃")
    got = {f["id"] for f in ov["files"]}
    assert got == {ids["f_order"], ids["f_tag"], ids["f_sheet"], ids["f_source"]}
    assert ids["f_export"] not in got and ids["f_ledger"] not in got and ids["f_other"] not in got
    # 别名也算同一客户：任务单 T2 写的是「冠鲁玻璃」
    assert ov["stats"]["sheet_count"] == 2
    assert ov["stats"]["last_order_date"] == "2026-08-05"
    assert ov["customer"]["found"] is True and ov["customer"]["id"] == ids["cid"]
    assert "冠鲁玻璃" in ov["customer"]["aliases"]
    assert [o["contract_no"] for o in ov["orders"]] == ["JX-1"]
    by_id = {f["id"]: f for f in ov["files"]}
    assert by_id[ids["f_order"]]["order_label"].startswith("JX-1")
    assert by_id[ids["f_order"]]["size_text"] == "2 KB"
    assert by_id[ids["f_tag"]]["preview_kind"] == "cad"
    assert by_id[ids["f_sheet"]]["preview_kind"] == "pdf"
    assert by_id[ids["f_source"]]["preview_kind"] == "image"
    conn.close()


def test_overview_files_carry_oss_key_so_ui_knows_what_is_on_cloud():
    """文件上云后，_files 的返回字典要带出 oss_key——否则文件页签不知道哪份在云上、
    本机没了也没法从 OSS 取回（2026-09-06 与 OSS 层接缝）。"""
    conn = db.connect(":memory:")
    ids = _seed(conn)
    conn.execute("UPDATE files SET oss_key = 'erpf/blobs/ab/abc.xls' WHERE id = ?", (ids["f_order"],))
    conn.commit()
    ov = customer_overview.build_overview(conn, "山东冠鲁玻璃")
    by_id = {f["id"]: f for f in ov["files"]}
    assert by_id[ids["f_order"]]["oss_key"] == "erpf/blobs/ab/abc.xls"
    assert by_id[ids["f_tag"]]["oss_key"] == "", "没上云的文件 oss_key 为空串，不是缺键"
    conn.close()


def test_overview_chat_desc_and_limit():
    conn = db.connect(":memory:")
    _seed(conn)
    ov = customer_overview.build_overview(conn, "山东冠鲁玻璃")
    msgs = ov["chat"]["messages"]
    assert [m["sent_at"] for m in msgs] == [
        "2026-09-02 09:00:00", "2026-09-01 10:05:00", "2026-09-01 10:00:00"]
    assert ov["chat"]["total"] == 3 and ov["stats"]["message_count"] == 3
    assert msgs[0]["message_type"] == "image"

    limited = customer_overview.build_overview(conn, "山东冠鲁玻璃", chat_limit_override=2)
    assert len(limited["chat"]["messages"]) == 2
    assert limited["chat"]["total"] == 3          # 总数如实，不因限量而缩水
    conn.close()


def test_overview_unknown_customer_and_all():
    conn = db.connect(":memory:")
    ids = _seed(conn)
    ov = customer_overview.build_overview(conn, "根本没有的客户")
    assert ov["customer"]["found"] is False and ov["customer"]["name"] == "根本没有的客户"
    assert ov["files"] == [] and ov["orders"] == [] and ov["chat"]["messages"] == []

    every = customer_overview.build_overview(conn, "")
    assert every["customer"]["all"] is True
    got = {f["id"] for f in every["files"]}
    assert ids["f_other"] in got and ids["f_export"] not in got
    assert every["stats"]["message_count"] == 4
    conn.close()


def test_match_names_is_exact_not_substring():
    """复核意见：不能靠 find_customer 的包含匹配——「玻璃公司A」会并进「玻璃公司AB」。"""
    conn = db.connect(":memory:")
    from bll.sources.store import upsert_customer

    upsert_customer(conn, "玻璃公司AB", aliases=["AB"])
    upsert_customer(conn, "玻璃公司A")
    assert customer_overview.match_names(conn, "玻璃公司A") == ["玻璃公司A"]
    assert customer_overview.match_names(conn, "AB") == ["AB", "玻璃公司AB"]
    assert customer_overview.match_names(conn, "没建档的") == ["没建档的"]
    conn.close()


def test_overview_with_order_id_filters_but_keeps_customer_orders():
    conn = db.connect(":memory:")
    ids = _seed(conn)
    from bll.store.order_ops import create_order

    conn.execute("INSERT INTO orders(contract_no, customer) VALUES('JX-1b','山东冠鲁玻璃')")
    conn.commit()
    ov = customer_overview.build_overview(conn, "山东冠鲁玻璃", order_id=ids["o1"])
    assert ov["order"] is not None and ov["order"]["contract_no"] == "JX-1"
    assert ov["stats"]["order_count"] == 1                      # 全局检索：订单也按单号收窄
    assert {f["id"] for f in ov["files"]} == {ids["f_order"]}   # 文件只看这一单
    assert ov["chat"]["messages"] == []                          # 沟通记录没绑这一单
    # 传了别家的单号：按没选处理，不编
    foreign = customer_overview.build_overview(conn, "山东冠鲁玻璃", order_id=ids["o2"])
    assert foreign["order"] is None and foreign["stats"]["order_count"] == 2
    assert len(foreign["files"]) == 4
    conn.close()


def test_global_filter_reaches_files_and_chat():
    """2026-09-05 用户第 1 条：检索栏是全局的——任务单条件 / 单号文本 / 日期同时筛文件与沟通记录。"""
    from bll.store.order_filter import resolve_filters

    conn = db.connect(":memory:")
    ids = _seed(conn)
    # 任务单 T1（客户山东冠鲁玻璃、file_id=f_sheet）挂到订单 o1；沟通记录 1 条挂 o1
    conn.execute("UPDATE task_sheets SET order_id = ?, salesman = '张三' WHERE task_no = 'T1'", (ids["o1"],))
    conn.execute("UPDATE chat_messages SET order_id = ? WHERE sender = '李四'", (ids["o1"],))
    conn.commit()

    f = resolve_filters(conn, task_no="T1")
    ov = customer_overview.build_overview(conn, filters=f)
    assert {x["id"] for x in ov["files"]} == {ids["f_sheet"]}          # 经任务单反查到来源文件
    assert [m["sender"] for m in ov["chat"]["messages"]] == ["李四"]     # 经任务单反查到 order_id
    assert ov["stats"]["sheet_count"] == 1

    f = resolve_filters(conn, order_no="JX-")                          # 单号包含匹配：两单都中
    ov = customer_overview.build_overview(conn, filters=f)
    assert ov["order"] is None and ov["stats"]["order_count"] == 2
    f = resolve_filters(conn, order_no="JX-1")                          # 精确命中 → 当前单
    ov = customer_overview.build_overview(conn, filters=f)
    assert ov["order"]["id"] == ids["o1"] and ov["stats"]["order_count"] == 1
    f = resolve_filters(conn, order_no="没有的单号")
    ov = customer_overview.build_overview(conn, filters=f)
    assert ov["files"] == [] and ov["chat"]["messages"] == [] and ov["stats"]["sheet_count"] == 0

    # 客户精确命中（别名）与包含匹配
    f = resolve_filters(conn, customer="冠鲁玻璃")
    assert f.customer == "" and "山东冠鲁玻璃" in f.customer_names
    f = resolve_filters(conn, customer="冠鲁")                          # 简称也是精确命中
    assert f.customer == "" and "山东冠鲁玻璃" in f.customer_names
    f = resolve_filters(conn, customer="山东冠")                        # 半截名字 → 包含匹配
    assert f.customer == "山东冠" and f.customer_names == ()
    ov = customer_overview.build_overview(conn, filters=f)
    assert ov["stats"]["message_count"] == 2                             # LIKE 只中「山东冠鲁玻璃」的 2 条

    # 日期：文件按登记时间、沟通按发送时间
    f = resolve_filters(conn, customer="山东冠鲁玻璃", date_from="2026-09-02", date_to="2026-09-02")
    ov = customer_overview.build_overview(conn, filters=f)
    assert [m["sent_at"][:10] for m in ov["chat"]["messages"]] == ["2026-09-02"]
    assert ov["files"] == []                                             # 文件都是今天登记的
    with pytest.raises(ValueError, match="制单日期格式"):
        resolve_filters(conn, date_from="09-02")
    conn.close()


def test_customer_choices_union():
    conn = db.connect(":memory:")
    _seed(conn)
    names = customer_overview.customer_choices(conn)
    assert "山东冠鲁玻璃" in names and "别家" in names and "冠鲁玻璃" in names
    assert names == sorted(names)
    conn.close()


def test_preview_kind_and_size_text():
    assert customer_overview.preview_kind("合同.PDF") == "pdf"
    assert customer_overview.preview_kind("图.DWG") == "cad"
    assert customer_overview.preview_kind("照片.jpeg") == "image"
    assert customer_overview.preview_kind("料单.xls") == "excel"       # 去 Excel 编辑页
    assert customer_overview.preview_kind("合同.docx") == "docx"
    assert customer_overview.preview_kind("说明.txt") == "other"
    assert customer_overview.preview_kind("") == "other"
    assert customer_overview.size_text(None) == "未提供"
    assert customer_overview.size_text(512) == "512 B"
    assert customer_overview.size_text(3 * 1024 * 1024) == "3.0 MB"
    assert customer_overview.chat_limit() >= 1
