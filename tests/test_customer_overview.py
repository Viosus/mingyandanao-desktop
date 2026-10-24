"""客户工作台的聚合读取（bll/store/customer_overview.py）。

锁三件事：文件三路并集且不含导出产物（第四路「客户资料源」2026-10-05 随资料源表退役拿掉了）；找不到档案如实说；沟通记录那一段已经删了（2026-10-04 第五波 B5：
资源页那张沟通记录表随 D2 删掉之后只剩测试在调它；2026-10-05 连 `include_chat` 形参也删了，再传是 TypeError）。
2026-09-24 资源页又加三件：文件清单（`_files`，资源页文件夹里的文件卡片走它）与 build_overview
同一份文件、带 mtime；「所属订单」那一格按五路并集写（经任务单进了这一单的文件不再写成「未归属」）；
单据类型码翻不出时写「未知类型」、不把英文码交出去。新 SQL 过得了 MySQL 翻译层。
"""

import inspect
import re
import sys
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.store import chat_records, customer_overview, db, dbapi  # noqa: E402


def _list_files(conn, f, *, limit=None):
    """资源页文件夹里那份文件清单走的那段代码（`build_overview` 里的 `_files`），不带概况与统计。

    2026-09-24 P6 复核：原先另有一个公开的 `customer_overview.list_files`，生产代码一处都没调用
    （资源页进文件夹用的是 build_overview），删了；这些用例锁的是 `_files` 本身，照原样调它。
    """
    from bll.store import customer_overview as _co

    orders = _co._orders(conn, f) if f.order_ids is not None else []
    return _co._files(conn, f, orders, limit or _co.file_limit())
from bll.store.order_filter import LedgerFilter  # noqa: E402


def _seed(conn):
    from bll.sources.store import upsert_customer

    cid = upsert_customer(conn, "山东冠鲁玻璃", short_name="冠鲁", aliases=["冠鲁玻璃"])
    conn.execute("INSERT INTO orders(order_no, customer, project_name) VALUES('JX-1','山东冠鲁玻璃','歇甲庄')")
    o1 = conn.execute("SELECT id FROM orders WHERE order_no='JX-1'").fetchone()[0]
    conn.execute("INSERT INTO orders(order_no, customer, project_name) VALUES('JX-2','别家','别的项目')")
    o2 = conn.execute("SELECT id FROM orders WHERE order_no='JX-2'").fetchone()[0]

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
    # 一张客户标签挂着的图片（原先这一格是「经链接过的客户文件夹够着的那一份」：资料源那一路 2026-10-05 拿掉了，
    # 见 test_a_file_reachable_only_through_an_old_folder_link_is_not_listed）
    f_source = file("D:/客户/山东冠鲁/d.png", doc_kind="unknown", customer="冠鲁玻璃")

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
    assert [o["order_no"] for o in ov["orders"]] == ["JX-1"]
    by_id = {f["id"]: f for f in ov["files"]}
    assert by_id[ids["f_order"]]["order_label"].startswith("JX-1")
    assert by_id[ids["f_order"]]["size_text"] == "2 KB"
    assert by_id[ids["f_tag"]]["preview_kind"] == "cad"
    assert by_id[ids["f_sheet"]]["preview_kind"] == "pdf"
    assert by_id[ids["f_source"]]["preview_kind"] == "image"
    conn.close()


def test_a_file_reachable_only_through_an_old_folder_link_is_not_listed():
    """按客户筛文件不再经「链接过的客户文件夹」那一路（2026-10-05：资料源表退役，公司库实测 0 行、带 source_id 的
    文件 0 行）：`files.source_id` 还留着一个老值的那一份，只经那一路够得着的就不再列在这家客户名下，查询里也不再
    提那张表。"""
    conn = db.connect(":memory:")
    _seed(conn)
    cur = conn.execute("INSERT INTO files(sha256, src_path, kind, doc_kind, source_id) VALUES('x', ?, 'k', '', 7)",
                       ("D:/客户/山东冠鲁/e.pdf",))
    linked = int(cur.lastrowid)
    conn.commit()
    ov = customer_overview.build_overview(conn, "山东冠鲁玻璃")
    assert linked not in {f["id"] for f in ov["files"]}
    conds, _params = customer_overview._files_where(LedgerFilter(customer_names=("山东冠鲁玻璃",)))   # noqa: SLF001
    assert not any("source_id" in c for c in conds), conds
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


def test_overview_no_longer_carries_chat():
    """沟通记录那一段删了（2026-10-04 第五波 B5）：返回里没有 `chat` 与 `stats.message_count`。
    原先只为资源页那三处 `include_chat=False` 留着的形参 2026-10-05 也删了：要沟通记录的调用方
    当场 TypeError，不许让它以为取到了。"""
    conn = db.connect(":memory:")
    _seed(conn)
    ov = customer_overview.build_overview(conn, "山东冠鲁玻璃")
    assert "chat" not in ov and "message_count" not in ov["stats"]
    assert not hasattr(customer_overview, "chat_part") and not hasattr(customer_overview, "chat_limit")
    assert "include_chat" not in inspect.signature(customer_overview.build_overview).parameters
    for wanted in (True, False):
        with pytest.raises(TypeError):
            customer_overview.build_overview(conn, "山东冠鲁玻璃", include_chat=wanted)
    conn.close()


def test_overview_unknown_customer_and_all():
    conn = db.connect(":memory:")
    ids = _seed(conn)
    ov = customer_overview.build_overview(conn, "根本没有的客户")
    assert ov["customer"]["found"] is False and ov["customer"]["name"] == "根本没有的客户"
    assert ov["files"] == [] and ov["orders"] == []

    every = customer_overview.build_overview(conn, "")
    assert every["customer"]["all"] is True
    got = {f["id"] for f in every["files"]}
    assert ids["f_other"] in got and ids["f_export"] not in got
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

    conn.execute("INSERT INTO orders(order_no, customer) VALUES('JX-1b','山东冠鲁玻璃')")
    conn.commit()
    ov = customer_overview.build_overview(conn, "山东冠鲁玻璃", order_id=ids["o1"])
    assert ov["order"] is not None and ov["order"]["order_no"] == "JX-1"
    assert ov["stats"]["order_count"] == 1                      # 全局检索：订单也按单号收窄
    assert {f["id"] for f in ov["files"]} == {ids["f_order"]}   # 文件只看这一单
    # 传了别家的单号：按没选处理，不编
    foreign = customer_overview.build_overview(conn, "山东冠鲁玻璃", order_id=ids["o2"])
    assert foreign["order"] is None and foreign["stats"]["order_count"] == 2
    assert len(foreign["files"]) == 4
    conn.close()


def test_global_filter_reaches_files():
    """2026-09-05 用户第 1 条：检索栏是全局的——任务单条件 / 单号文本 / 日期同时筛文件
    （沟通记录那一段 2026-10-04 删了，第五波 B5）。"""
    from bll.store.order_filter import resolve_filters

    conn = db.connect(":memory:")
    ids = _seed(conn)
    # 任务单 T1（客户山东冠鲁玻璃、file_id=f_sheet）挂到订单 o1
    conn.execute("UPDATE task_sheets SET order_id = ?, salesman = '张三' WHERE task_no = 'T1'", (ids["o1"],))
    conn.commit()

    f = resolve_filters(conn, salesman="张三")        # 「任务单号」那一格 2026-10-23 删了，任务单条件用业务员
    ov = customer_overview.build_overview(conn, filters=f)
    assert {x["id"] for x in ov["files"]} == {ids["f_sheet"]}          # 经任务单反查到来源文件
    assert ov["stats"]["sheet_count"] == 1

    f = resolve_filters(conn, order_no="JX-")                          # 单号包含匹配：两单都中
    ov = customer_overview.build_overview(conn, filters=f)
    assert ov["order"] is None and ov["stats"]["order_count"] == 2
    f = resolve_filters(conn, order_no="JX-1")                          # 精确命中 → 当前单
    ov = customer_overview.build_overview(conn, filters=f)
    assert ov["order"]["id"] == ids["o1"] and ov["stats"]["order_count"] == 1
    f = resolve_filters(conn, order_no="没有的单号")
    ov = customer_overview.build_overview(conn, filters=f)
    assert ov["files"] == [] and ov["stats"]["sheet_count"] == 0

    # 客户精确命中（别名）与包含匹配
    f = resolve_filters(conn, customer="冠鲁玻璃")
    assert f.customer == "" and "山东冠鲁玻璃" in f.customer_names
    f = resolve_filters(conn, customer="冠鲁")                          # 简称也是精确命中
    assert f.customer == "" and "山东冠鲁玻璃" in f.customer_names
    f = resolve_filters(conn, customer="山东冠")                        # 半截名字 → 包含匹配
    assert f.customer == "山东冠" and f.customer_names == ()
    ov = customer_overview.build_overview(conn, filters=f)
    # LIKE 只中「山东冠鲁玻璃」：经订单与任务单够得着的那两份；只写「冠鲁玻璃」的图纸不中
    assert {x["id"] for x in ov["files"]} == {ids["f_order"], ids["f_sheet"]}

    # 日期：文件按登记时间
    f = resolve_filters(conn, customer="山东冠鲁玻璃", date_from="2026-09-02", date_to="2026-09-02")
    ov = customer_overview.build_overview(conn, filters=f)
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


# ---------------------------------------------------------------- 2026-09-24 资源页：文件清单 / 所属订单 / 单据类型

class _Recorder:
    """把 conn.execute 记下来再原样转交：数往返次数，把真正发出去的 SQL 交给 MySQL 翻译层过一遍。"""

    def __init__(self, conn):
        self._conn = conn
        self.calls: list = []

    def execute(self, sql, params=()):
        self.calls.append((sql, list(params)))
        return self._conn.execute(sql, params)


def _one_order_db():
    """一单 + 造文件的小工具：五路并集逐路单测用，别的东西一概没有。"""
    conn = db.connect(":memory:")
    conn.execute("INSERT INTO orders(order_no, customer, project_name) VALUES('JX-9','甲','项目甲')")
    oid = int(conn.execute("SELECT id FROM orders WHERE order_no='JX-9'").fetchone()[0])

    def file(src, *, order_id=None, doc_kind="material_list"):
        cur = conn.execute("INSERT INTO files(order_id, sha256, src_path, kind, doc_kind)"
                           " VALUES(?,?,?,?,?)", (order_id, "x", src, "k", doc_kind))
        return int(cur.lastrowid)

    return conn, oid, file


#: 五路并集：「这份文件归哪一单」的五条路，每条单独造一份只走这一条路的文件
_UNION_BRANCHES = {
    "files.order_id": lambda conn, oid, fid: conn.execute(
        "UPDATE files SET order_id = ? WHERE id = ?", (oid, fid)),
    "task_sheets.file_id": lambda conn, oid, fid: conn.execute(
        "INSERT INTO task_sheets(task_no, order_id, file_id) VALUES('T9', ?, ?)", (oid, fid)),
    "material_lists.file_id": lambda conn, oid, fid: conn.execute(
        "INSERT INTO material_lists(order_id, file_id) VALUES(?, ?)", (oid, fid)),
    "contracts.file_id": lambda conn, oid, fid: conn.execute(
        "INSERT INTO contracts(order_id, file_id) VALUES(?, ?)", (oid, fid)),
    "contracts.scan_file_id": lambda conn, oid, fid: conn.execute(
        "INSERT INTO contracts(order_id, scan_file_id) VALUES(?, ?)", (oid, fid)),
}
#: 只经解析出来的单据（不经 files.order_id）挂进某一单的那四条路
_VIA_DOCUMENTS = sorted(b for b in _UNION_BRANCHES if b != "files.order_id")


def _ids(rows) -> set:
    return {int(r["id"]) for r in rows}


def _labels(rows) -> dict:
    return {int(r["id"]): r["order_label"] for r in rows}


def test_list_files_passes_mtime_and_matches_build_overview():
    """文件卡片的页脚要写「…修改」，得有 mtime；而且单列文件与 build_overview 必须是
    同一份文件——资源页进文件夹走前者、「当前范围」走后者，两边对不上人会以为丢了文件。"""
    from bll.store.order_filter import resolve_filters

    conn = db.connect(":memory:")
    ids = _seed(conn)
    conn.execute("UPDATE files SET mtime = 1758690000.25 WHERE id = ?", (ids["f_order"],))
    conn.execute("UPDATE task_sheets SET order_id = ?, salesman = '张三' WHERE task_no = 'T1'", (ids["o1"],))
    conn.commit()

    for f in (LedgerFilter(),
              resolve_filters(conn, customer="山东冠鲁玻璃"),
              LedgerFilter(order_ids=(ids["o1"],), order_no="JX-1"),
              resolve_filters(conn, salesman="张三")):
        overview = customer_overview.build_overview(conn, filters=f)["files"]
        listed = _list_files(conn, f)
        assert [x["id"] for x in listed] == [x["id"] for x in overview], f
        assert listed == overview, "同一份文件逐键相同，连所属订单的写法也一样"

    by_id = {x["id"]: x for x in _list_files(conn, LedgerFilter())}
    assert by_id[ids["f_order"]]["mtime"] == 1758690000.25     # 原值交出去，不在这里换算
    assert "mtime" in by_id[ids["f_tag"]] and by_id[ids["f_tag"]]["mtime"] is None
    conn.close()


@pytest.mark.parametrize("branch", _VIA_DOCUMENTS)
def test_order_label_follows_the_union_inside_the_folder(branch):
    """只经任务单 / 料单 / 合同（原件或回传扫描件）挂进 JX-9 的文件，自己的 files.order_id 是空的。
    它在 JX-9 的文件夹里列着，「所属订单」那一格就得写 JX-9——2026-09-24 以前写的是空串，
    表格照空串写「未归属」：同一张表上一边列在这一单里、一边说它哪一单都不属于。"""
    conn, oid, file = _one_order_db()
    linked = file("D:/客户/经单据挂上的.xls")
    loose = file("D:/客户/没挂的.xls")
    _UNION_BRANCHES[branch](conn, oid, linked)
    conn.commit()

    folder = _list_files(conn, LedgerFilter(order_ids=(oid,), order_no="JX-9"))
    assert _labels(folder) == {linked: "JX-9 · 项目甲"}
    assert folder[0]["order_id"] is None, "只改写法，不替它挂单号"
    unscoped = _labels(_list_files(conn, LedgerFilter()))
    assert unscoped[linked] == "JX-9 · 项目甲", "当前范围里也一样：够得着它的那一单"
    assert unscoped[loose] == "", "五路一路都够不着的才空着（界面写「未归属」）"
    over = _labels(customer_overview.build_overview(conn, filters=LedgerFilter(order_ids=(oid,)))["files"])
    assert over == {linked: "JX-9 · 项目甲"}
    conn.close()


@pytest.mark.parametrize("branch", _VIA_DOCUMENTS)
def test_a_document_that_is_not_in_any_order_does_not_lend_one(branch):
    """解析出来的单据本身还没挂单时，它的来源文件照样哪一单都不属于——不许凭空写一单。"""
    conn, _oid, file = _one_order_db()
    parsed = file("D:/客户/解析过的.pdf")
    _UNION_BRANCHES[branch](conn, None, parsed)
    conn.commit()
    assert _labels(_list_files(conn, LedgerFilter())) == {parsed: ""}
    conn.close()


def test_a_folder_names_only_its_own_order_and_the_scope_view_names_all():
    """同一份文件的合同在 JX-9、任务单在 JX-8：JX-9 的文件夹里只写 JX-9（它就是经 JX-9 被列出来的，
    写成 JX-8 会让人以为串了单）；不按单号收窄时两单都写上（只写一单是说了一半）。
    自己挂着单号的文件照旧写自己那一单，不被并集改掉。"""
    conn, oid, file = _one_order_db()
    conn.execute("INSERT INTO orders(order_no, customer) VALUES('JX-8','乙')")
    other = int(conn.execute("SELECT id FROM orders WHERE order_no='JX-8'").fetchone()[0])
    both = file("D:/客户/两单都用.pdf")
    _UNION_BRANCHES["contracts.file_id"](conn, oid, both)
    _UNION_BRANCHES["task_sheets.file_id"](conn, other, both)
    tagged = file("D:/客户/自己挂着乙单.xls", order_id=other)
    _UNION_BRANCHES["material_lists.file_id"](conn, oid, tagged)
    conn.commit()

    nine = _labels(_list_files(conn, LedgerFilter(order_ids=(oid,), order_no="JX-9")))
    assert nine == {both: "JX-9 · 项目甲", tagged: "JX-8"}
    eight = _labels(_list_files(conn, LedgerFilter(order_ids=(other,), order_no="JX-8")))
    assert eight == {both: "JX-8", tagged: "JX-8"}
    unscoped = _labels(_list_files(conn, LedgerFilter()))
    assert unscoped[both] == "JX-9 · 项目甲、JX-8"
    conn.close()


def test_an_order_with_no_number_and_no_name_is_not_called_unassigned():
    """那一单是在的，只是订单号与项目名都空着：写「订单号：未提供」，不写空串——空串到了界面
    就是「未归属」，说它哪一单都不属于（铁律 3：缺值如实说）。"""
    conn = db.connect(":memory:")
    conn.execute("INSERT INTO orders(order_no, project_name) VALUES('', '')")
    oid = int(conn.execute("SELECT id FROM orders").fetchone()[0])
    own = int(conn.execute("INSERT INTO files(order_id, sha256, src_path, doc_kind)"
                           " VALUES(?, 'x', 'D:/a.pdf', 'contract')", (oid,)).lastrowid)
    via = int(conn.execute("INSERT INTO files(sha256, src_path, doc_kind)"
                           " VALUES('x', 'D:/b.pdf', 'contract')").lastrowid)
    conn.execute("INSERT INTO contracts(order_id, file_id) VALUES(?, ?)", (oid, via))
    conn.commit()
    for f in (LedgerFilter(), LedgerFilter(order_ids=(oid,))):
        assert _labels(_list_files(conn, f)) == {own: "订单号：未提供",
                                                                  via: "订单号：未提供"}
    conn.close()


def test_list_files_respects_the_limit(monkeypatch):
    """给了 limit 就只取那么多份（按 id 新的在前）；不给按 workbench.file_limit。"""
    conn = db.connect(":memory:")
    _seed(conn)
    every = _list_files(conn, LedgerFilter())
    assert len(every) == 5                                        # 导出产物与台账不算文件
    two = _list_files(conn, LedgerFilter(), limit=2)
    assert [x["id"] for x in two] == [x["id"] for x in every[:2]]

    monkeypatch.setattr(customer_overview, "file_limit", lambda: 3)
    assert len(_list_files(conn, LedgerFilter())) == 3
    assert len(_list_files(conn, LedgerFilter(), limit=0)) == 3
    conn.close()


def test_a_filter_scoped_to_one_order_returns_exactly_its_union_files():
    """进一个文件夹 = 按这一单收窄：五条路各一份都在，别家的、没挂的、导出产物一份都不混进来。"""
    conn, oid, file = _one_order_db()
    conn.execute("INSERT INTO orders(order_no, customer) VALUES('JX-8','乙')")
    other = int(conn.execute("SELECT id FROM orders WHERE order_no='JX-8'").fetchone()[0])
    mine = set()
    for branch in sorted(_UNION_BRANCHES):
        fid = file(f"D:/客户/{branch}.xls")
        _UNION_BRANCHES[branch](conn, oid, fid)
        mine.add(fid)
    for branch in sorted(_UNION_BRANCHES):                        # 同样五条路挂到别家那一单
        _UNION_BRANCHES[branch](conn, other, file(f"D:/别家/{branch}.xls"))
    file("D:/客户/没挂的.xls")
    file("D:/out/分单.xlsx", order_id=oid, doc_kind="export")
    conn.commit()

    base = LedgerFilter()
    folder = replace(base, order_ids=(oid,), order_no="JX-9")
    listed = _list_files(conn, folder)
    assert _ids(listed) == mine
    assert set(_labels(listed).values()) == {"JX-9 · 项目甲"}, "五条路进来的每一份都写这一单"
    assert _ids(customer_overview.build_overview(conn, filters=folder)["files"]) == mine
    conn.close()


def test_unscoped_list_files_looks_up_order_names_in_a_fixed_number_of_queries():
    """没按单号收窄时不去取全部订单，所属订单名由 _files 一次补查齐——
    逐行各查一次的话，共库上就是几百次往返；而且写法要与按单号收窄时一样（订单号 · 项目名）。
    自己没挂单号的文件经哪一单够得着，也是一个分块一句查询，不是一份一句。"""
    conn = db.connect(":memory:")
    for n in (1, 2, 3):
        conn.execute("INSERT INTO orders(order_no, project_name) VALUES(?, ?)", (f"JX-{n}", f"项目{n}"))
        oid = int(conn.execute("SELECT id FROM orders WHERE order_no = ?", (f"JX-{n}",)).fetchone()[0])
        for k in (1, 2):
            conn.execute("INSERT INTO files(order_id, sha256, src_path, doc_kind) VALUES(?, 'x', ?, 'drawing')",
                         (oid, f"D:/客户/{n}-{k}.dwg"))
    conn.execute("INSERT INTO files(sha256, src_path, doc_kind) VALUES('x', 'D:/客户/散件.pdf', '')")
    conn.commit()

    rec = _Recorder(conn)
    listed = _list_files(rec, LedgerFilter())
    assert len(listed) == 7
    assert len(rec.calls) == 3, [sql for sql, _ in rec.calls]     # 列文件 + 查并集 + 补查订单名
    labels = {x["file_name"]: x["order_label"] for x in listed}
    assert labels["1-1.dwg"] == "JX-1 · 项目1" and labels["3-2.dwg"] == "JX-3 · 项目3"
    assert labels["散件.pdf"] == ""

    # 几百份只经任务单挂单的文件：查询次数只随分块数涨，不随份数涨
    oid = int(conn.execute("SELECT id FROM orders WHERE order_no = 'JX-2'").fetchone()[0])
    n_files = 2 * customer_overview._REACH_CHUNK + 5          # noqa: SLF001 - 跨三个分块
    for k in range(n_files):
        fid = int(conn.execute("INSERT INTO files(sha256, src_path, doc_kind) VALUES('x', ?, 'task_sheet')",
                               (f"D:/客户/任务单{k}.pdf",)).lastrowid)
        conn.execute("INSERT INTO task_sheets(task_no, order_id, file_id) VALUES(?, ?, ?)", (f"T{k}", oid, fid))
    conn.commit()
    rec = _Recorder(conn)
    listed = _list_files(rec, LedgerFilter(), limit=n_files + 50)
    assert len(rec.calls) == 1 + 3 + 1, [sql[:60] for sql, _ in rec.calls]
    sheets = [x for x in listed if x["file_name"].startswith("任务单")]
    assert len(sheets) == n_files and {x["order_label"] for x in sheets} == {"JX-2 · 项目2"}
    assert max(len(p) for _sql, p in rec.calls) <= 999, "老 SQLite 一句最多 999 个参数"
    conn.close()


def test_doc_kind_zh_never_hands_out_the_raw_code():
    """插件往共库写的码我们没见过时（2026-09-11 实见 customer_source / other，将来还会有别的），
    表格、卡片、复制出来的字都从 doc_kind_zh 这一格取——这里翻不出就说「未知类型」，
    三处说同一句人话；以前原样交出英文码，卡片那边另写一道判断改成「其他」，同一份文件说两样话。"""
    assert customer_overview.doc_kind_zh("contract") == "合同"
    assert customer_overview.doc_kind_zh("customer_source") == "客户来件"
    assert customer_overview.doc_kind_zh("other") == "其他"
    for empty in ("", None, "  ", "unknown"):
        assert customer_overview.doc_kind_zh(empty) == "未分类", empty
    assert customer_overview.doc_kind_zh("plugin_new_kind") == customer_overview.UNKNOWN_DOC_KIND_ZH == "未知类型"
    assert customer_overview.UNKNOWN_DOC_KIND_ZH not in customer_overview.DOC_KIND_ZH.values(), \
        "认不出的码不能与某个认得出的码说成一回事"

    conn = db.connect(":memory:")
    conn.execute("INSERT INTO files(sha256, src_path, doc_kind) VALUES('x', 'D:/插件/来件.xlsx', 'plugin_new_kind')")
    conn.commit()
    for rows in (_list_files(conn, LedgerFilter()),
                 customer_overview.build_overview(conn, "")["files"]):
        assert rows[0]["doc_kind"] == "plugin_new_kind"            # 码照旧交出去（改单据类型要用）
        assert rows[0]["doc_kind_zh"] == "未知类型"
    conn.close()


def test_the_new_file_queries_translate_for_mysql():
    """共库是 MySQL：真正发出去的每一句（按单号、按单号 + 客户、按客户 + 日期列文件，查并集，补查订单名）
    翻译后不留 `?`、表名都加前缀、占位符与参数个数对得上。查并集那一句的表名是按 _FILE_REFS
    拼出来的，test_dbapi 的全仓语料扫描看不见它们，所以在这里对着实际发出去的 SQL 查。"""
    conn, oid, file = _one_order_db()
    file("D:/客户/挂上的.xls", order_id=oid)
    _UNION_BRANCHES["contracts.scan_file_id"](conn, oid, file("D:/客户/扫描件.pdf"))
    conn.commit()
    rec = _Recorder(conn)
    _list_files(rec, LedgerFilter(order_ids=(oid,), order_no="JX-9"))
    _list_files(rec, LedgerFilter(order_ids=(oid,), customer_names=("甲",)))
    _list_files(rec, LedgerFilter(customer="甲", date_from="2026-09-01"))
    _list_files(rec, LedgerFilter())
    tables = tuple({**db._TABLES, **db._OPTIONAL_TABLES})  # noqa: SLF001
    bare = re.compile(rf"\b(FROM|JOIN|INTO|UPDATE)\s+({'|'.join(tables)})\b", re.IGNORECASE)

    unions = 0
    for sql, params in rec.calls:
        out = dbapi.translate_sql(sql, prefix="erpf_", tables=tables)
        assert "?" not in out and out.count("%s") == len(params), out
        assert not bare.search(out), out
        if " UNION ALL " in out:
            unions += 1
            assert out.count("FROM erpf_") == 4 and "erpf_contracts" in out, out
    assert unions == 2, "查并集那一句真的发出去过（按单号与不收窄时都列到了那份没挂单号的扫描件）"
    conn.close()
