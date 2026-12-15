# -*- coding: utf-8 -*-
"""重复判据收成一份（2026-10-04 卡顿与瘦身第五波 W21）：「一单有哪些文件」与「认一个日子」。

一、一单有哪些文件（F11-3）
---------------------------
此前六处各写一份 SQL：资源页文件夹与收件箱按五路并集（files.order_id + 任务单 / 料单 / 合同 / 合同扫描件
四路引用）减去本系统出的产物；AI 的 order_files 与「从文件读出来的信息」面板只认 files.order_id；
核对页挑文件的窗只排除 export / ledger；整理页那扇不筛、行上印英文码；订单概况与底栏只排除 export。
最凶的一种：**一份任务单 PDF 采用了几单时 files.order_id 是空的**（importer 那条），资源页文件夹里列着它，
AI 却对用户说「这一单名下库里没有登记任何文件」。这里拿同一单逐个入口问一遍，答案必须是同一份。

二、认一个日子（F11-9）——见本文件后半。
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from bll.store import db  # noqa: E402
from tests.every_row import every_row

#: 本系统出的四种产物：缺省（列表层、两扇挑文件的窗、AI）不列；资源页文件夹 2026-11-21 起列
#: （`FOLDER_SKIP_KINDS` 只把已制合同留给专门那一页签），AI 与面板有意列
_OUTPUT_KINDS = ("export", "converted", "ledger", "drawing_sheets")


def _seed() -> dict:
    """两单 A / B。一份 ERP 任务单 PDF 同时采用了 A、B 两单（files.order_id 是空的，只经任务单挂上）；
    A 还有自己的合同、四种本系统出的产物；B 有自己的料单；另有一份哪一单都不挂的散件。"""
    conn = db.connect()
    try:
        ids: dict = {}
        for key, no in (("A", "JX260801001"), ("B", "JX260801002")):
            ids[key] = int(conn.execute(
                "INSERT INTO orders(order_no, customer, project_name) VALUES(?, '山东冠鲁玻璃', '歇甲庄')",
                (no,)).lastrowid)

        def file(name, *, order_id=None, doc_kind="", oss_key=""):
            return int(conn.execute(
                "INSERT INTO files(order_id, sha256, src_path, kind, doc_kind, oss_key)"
                " VALUES(?,?,?,?,?,?)",
                (order_id, name, f"D:/客户/{name}", "x", doc_kind, oss_key)).lastrowid)

        ids["pdf"] = file("ReportServer任务单.pdf", doc_kind="task_sheet")
        for key, task_no in (("A", "JX260801001.1"), ("B", "JX260801002.1")):
            conn.execute("INSERT INTO task_sheets(order_id, task_no, customer, file_id) VALUES(?,?,?,?)",
                         (ids[key], task_no, "山东冠鲁玻璃", ids["pdf"]))
        ids["contract"] = file("合同.xls", order_id=ids["A"], doc_kind="contract",
                               oss_key="erpf/blobs/ab/abc.xls")
        conn.execute("INSERT INTO contracts(order_id, file_id) VALUES(?,?)", (ids["A"], ids["contract"]))
        for kind in _OUTPUT_KINDS:
            ids[kind] = file(f"产物_{kind}.xlsx", order_id=ids["A"], doc_kind=kind)
        ids["b_list"] = file("B的料单.xls", order_id=ids["B"], doc_kind="material_list")
        ids["loose"] = file("散件.dwg", doc_kind="drawing")
        conn.commit()
        return ids
    finally:
        conn.close()


@pytest.fixture
def seeded():
    return _seed()


def _ids(rows) -> set:
    return {int(r["id"]) for r in rows}


def _mine(ids) -> set:
    """A 这一单的客户资料文件：自己的合同 + 只经任务单挂上的那份 PDF。"""
    return {ids["contract"], ids["pdf"]}


def _with_outputs(ids) -> set:
    return _mine(ids) | {ids[k] for k in _OUTPUT_KINDS}


# ---------------------------------------------------------------- 一份判据

def test_order_file_rows_is_the_five_way_union_minus_outputs(seeded) -> None:
    from bll.store.customer_overview import order_file_rows

    conn = db.connect()
    try:
        assert _ids(order_file_rows(conn, seeded["A"])) == _mine(seeded)
        assert _ids(order_file_rows(conn, seeded["A"], include_outputs=True)) == _with_outputs(seeded)
        # 那份任务单 PDF 同时在 B 的名下（一份 PDF 采用了两单）
        assert _ids(order_file_rows(conn, seeded["B"])) == {seeded["pdf"], seeded["b_list"]}
        got = order_file_rows(conn, seeded["A"], columns="id, doc_kind")
        assert [int(r["id"]) for r in got] == sorted(_mine(seeded)), "按 id 升序、不重复"
        assert set(got[0]) == {"id", "doc_kind"}
    finally:
        conn.close()


def test_folder_view_lists_outputs_but_keeps_final_contracts_in_their_tab(seeded) -> None:
    """文件夹「文件」页签 2026-11-21 起列本系统出的产物（用户：「存进云文件夹」之后要在文件夹里看得到这份文件），
    已制合同照旧只在专门那一页签（2026-10-19 的口径没动）；不传 `FOLDER_SKIP_KINDS` 的老口径一行不变。"""
    from bll.store import customer_overview as co
    from bll.store.order_filter import LedgerFilter

    conn = db.connect()
    try:
        final = int(conn.execute(
            "INSERT INTO files(order_id, sha256, src_path, kind, doc_kind)"
            " VALUES(?, 'x', 'D:/客户/已制.xlsx', 'x', 'contract_final')", (seeded["A"],)).lastrowid)
        conn.commit()
        folder = co.build_overview(conn, filters=LedgerFilter(order_ids=(seeded["A"],)),
                                   orders=[{"id": seeded["A"]}], skip_kinds=co.FOLDER_SKIP_KINDS)["files"]
        ids = _ids(folder)
        assert _with_outputs(seeded) <= ids, "四种产物都在「文件」页签里"
        assert final not in ids, "已制合同只进专门那一页签"
        assert _mine(seeded) <= ids, "客户资料一份不少"
        plain = co.build_overview(conn, filters=LedgerFilter(order_ids=(seeded["A"],)))["files"]
        assert _ids(plain) == _mine(seeded), "列表层、两扇挑文件的窗照旧不含产物"
    finally:
        conn.close()


def test_order_summary_exports_counts_only_export_documents(seeded) -> None:
    """资源页概况那一句写的是「导出的订单文书：N 份」——`exports` 只数导出文书（export）；四种产物
    合计另给 `outputs`（2026-10-04 复核：第一版把四种都算进 exports，转出来的 txt 与图纸文字清单被说成了
    订单文书）。`files + outputs` 恰好是 AI 那份清单（`order_file_rows(include_outputs=True)`）的份数。"""
    from bll.store import customer_overview as co

    conn = db.connect()
    try:
        s = co.order_summary(conn, seeded["A"])
        every = co.order_file_rows(conn, seeded["A"], include_outputs=True)
    finally:
        conn.close()
    assert (s["files"], s["exports"], s["outputs"]) == (2, 1, len(_OUTPUT_KINDS)), s
    assert s["files"] + s["outputs"] == len(every)


def test_files_where_never_hands_back_an_empty_where() -> None:
    """连产物一起要、又什么都不筛：条件一个都没有，拼出来就是「WHERE 」——SQL 当场语法错。"""
    from bll.store import customer_overview as co
    from bll.store.order_filter import LedgerFilter

    conds, params = co._files_where(LedgerFilter(), include_outputs=True)            # noqa: SLF001
    assert conds and params == []
    conn = db.connect()
    try:
        n = conn.execute(f"SELECT COUNT(*) FROM files WHERE {' AND '.join(conds)}", params).fetchone()[0]
    finally:
        conn.close()
    assert n == 0


def test_every_entry_point_answers_with_the_same_files(seeded) -> None:
    """收件箱、核对页挑文件的窗：同一单问出来是同一份（不含产物）；整理页那扇与资源页文件夹连产物一起列
    （文件夹 2026-11-21 起：用户「存进云文件夹」之后要在文件夹里看得到这份文件，`FOLDER_SKIP_KINDS`
    只把已制合同留给专门那一页签）。"""
    from activity.check_activity import CheckActivity
    from activity.format_activity import FormatActivity
    from bll.store import customer_overview as co
    from bll.store.order_filter import LedgerFilter

    a = seeded["A"]
    want = _mine(seeded)
    conn = db.connect()
    try:
        folder = co.build_overview(conn, filters=LedgerFilter(order_ids=(a,)), orders=[{"id": a}],
                                   skip_kinds=co.FOLDER_SKIP_KINDS)["files"]
        marks = co.order_file_marks(conn, [a])[a]
        summary = co.order_summary(conn, a)
    finally:
        conn.close()
    assert _ids(folder) == _with_outputs(seeded), "资源页这一单的文件夹：连产物一起列"
    assert _ids(marks) == want, "收件箱"
    assert summary["files"] == len(want), "订单概况的「客户资料文件」"
    assert summary["exports"] == 1, "订单概况的「导出的订单文书」只数导出文书"
    assert summary["outputs"] == len(_OUTPUT_KINDS), "四种产物都算"

    stub = SimpleNamespace(order_context=lambda: {"order_id": a, "order_no": "JX260801001"})
    rows, why = CheckActivity.order_file_rows_or_why(stub)
    # 核对页那扇只不列导出文书与台账（2026-09-11 的口径）；转格式产物、图纸文字清单原先挑得到，照旧挑得到
    assert why == "" and _ids(rows) == want | {seeded["converted"], seeded["drawing_sheets"]}, "核对页挑文件的窗"
    assert not _ids(rows) & {seeded["export"], seeded["ledger"]}
    rows, why = FormatActivity._order_files(stub, "any")
    assert why == "" and _ids(rows) == _with_outputs(seeded), "整理页挑文件的窗：连产物一起列"
    assert [int(r["id"]) for r in rows] == sorted(_with_outputs(seeded), reverse=True), "照旧新的在前"


def test_the_ai_lists_the_multi_order_pdf_and_counts_match(seeded) -> None:
    """AI：order_files 列出那份只经任务单挂上的 PDF（原先只认 files.order_id，拿不到它的 file_id）；
    导出文书照旧列；get_order 报的份数与 order_files 列出来的一样多。"""
    from bll.ai import tools

    conn = db.connect()
    try:
        out = json.loads(tools._order_files(conn, {"order_no": "JX260801001"}))   # noqa: SLF001
        said = tools._get_order(conn, {"order_no": "JX260801001"})               # noqa: SLF001
        b_out = json.loads(tools._order_files(conn, {"order_no": "JX260801002"}))   # noqa: SLF001
    finally:
        conn.close()
    listed = {f["file_id"] for f in out["文件"]}
    assert listed == _with_outputs(seeded)
    kinds = {f["file_id"]: f["单据类型"] for f in out["文件"]}
    assert kinds[seeded["pdf"]] == "任务单" and kinds[seeded["converted"]] == "转格式产物"
    assert f"列出这 {len(listed)} 份" in said, said
    assert "客户资料文件 2 份" in said and "没有任何文件" not in said
    assert "本系统导出与转出的文件 4 份" in said, said          # 四种产物都算（订单概况的 outputs）
    # B 那一单原先也看不见那份 PDF
    assert {f["file_id"] for f in b_out["文件"]} == {seeded["pdf"], seeded["b_list"]}


def test_ai_no_longer_says_an_order_with_only_a_shared_pdf_has_no_files() -> None:
    """一单名下只有那份采用了几单的任务单 PDF（files.order_id 是空的）：原先 AI 回「名下库里没有登记任何文件」。"""
    from bll.ai import tools

    conn = db.connect()
    try:
        oid = int(conn.execute("INSERT INTO orders(order_no, customer) VALUES('JX260802001', '甲')").lastrowid)
        fid = int(conn.execute("INSERT INTO files(sha256, src_path, doc_kind) VALUES('p', 'D:/x/任务单.pdf',"
                               " 'task_sheet')").lastrowid)
        conn.execute("INSERT INTO task_sheets(order_id, task_no, file_id) VALUES(?, 'JX260802001.1', ?)",
                     (oid, fid))
        conn.commit()
        said = tools._order_files(conn, {"order_no": "JX260802001"})               # noqa: SLF001
        head = tools._get_order(conn, {"order_no": "JX260802001"})                 # noqa: SLF001
    finally:
        conn.close()
    assert "没有登记任何文件" not in said
    assert [f["file_id"] for f in json.loads(said)["文件"]] == [fid]
    assert "客户资料文件 1 份" in head and "列出这 1 份" in head


def test_readout_panel_lists_the_same_files_and_names_every_kind_in_chinese(seeded) -> None:
    """「从文件读出来的信息」面板：与 AI 同一份（含导出文书）；台账、转格式产物、图纸文字清单、
    插件写进来的码原先把英文码原样摆在面板上（铁律 6）。"""
    from bll import readout

    conn = db.connect()
    try:
        conn.execute("UPDATE files SET doc_kind = 'customer_source' WHERE id = ?", (seeded["contract"],))
        conn.commit()
        entries = readout.order_readout(conn, seeded["A"])
    finally:
        conn.close()
    assert {e["file_id"] for e in entries} == _with_outputs(seeded)
    kinds = {e["file_id"]: e["kind"] for e in entries}
    assert kinds[seeded["export"]] == "本系统导出的文书"          # 面板自己那一句照旧
    assert kinds[seeded["converted"]] == "转格式产物"
    assert kinds[seeded["ledger"]] == "台账导出"
    assert kinds[seeded["drawing_sheets"]] == "图纸文字清单"
    assert kinds[seeded["contract"]] == "客户来件"
    raw = " ".join(kinds.values())
    assert not re.search(r"[a-z_]{4,}", raw), raw


def test_format_picker_rows_say_the_kind_in_chinese(seeded, monkeypatch) -> None:
    """整理页「从这一单的文件里选」那扇窗：每一行与核对页同一句「单据类型　文件名　（在哪儿）」，
    原先印的是英文码（「task_sheet　ReportServer任务单.pdf」）。"""
    from PySide6.QtWidgets import QApplication, QDialog, QListWidget

    from activity import format_activity

    QApplication.instance() or QApplication([])
    seen: list = []

    class _Peek(QDialog):
        def exec(self):          # noqa: A003 - 照 Qt 的名字
            lst = self.findChild(QListWidget)
            seen.extend(lst.item(i).text() for i in range(lst.count()))
            return 0

    monkeypatch.setattr(format_activity, "QDialog", _Peek)
    said: list = []
    stub = SimpleNamespace(order_context=lambda: {"order_id": seeded["A"], "order_no": "JX260801001"},
                           _hint=SimpleNamespace(setText=said.append),
                           dialog_parent=lambda: None)
    stub._order_files = lambda which: format_activity.FormatActivity._order_files(stub, which)   # noqa: SLF001
    format_activity.FormatActivity._choose_order_file(stub, "any")                                 # noqa: SLF001
    assert said == [], said
    # 新的在前；本系统出的四种产物也列（2026-10-04 复核），单据类型同样写中文
    assert seen == [
        "图纸文字清单　产物_drawing_sheets.xlsx　（还没上云）",
        "台账导出　产物_ledger.xlsx　（还没上云）",
        "转格式产物　产物_converted.xlsx　（还没上云）",
        "导出产物　产物_export.xlsx　（还没上云）",
        "合同　合同.xls　（云端）",
        "任务单　ReportServer任务单.pdf　（还没上云）",
    ], seen
    assert not any(re.search(r"[a-z_]{4,}", s.split("　")[0]) for s in seen), seen   # 单据类型那一格


def test_a_product_saved_into_the_order_can_be_picked_again_on_the_format_page(monkeypatch, tmp_path) -> None:
    """整理页「存进本单（云文件夹）」存进来的转格式产物：资源页文件夹、Ctrl+K、交付页都不列，
    换一台机器只有整理页那扇窗挑得回它。第一版照核对页不列产物，存完点开就说
    「这一单的文件夹里没有文件。」——而存的那一刻提示条刚说过「已存进 X 名下并上云」。
    核对页那扇照 2026-09-11 的口径只不列导出文书与台账，人存进本单的转格式产物照列（原先就挑得到）。"""
    from PySide6.QtWidgets import QApplication, QDialog, QListWidget

    from activity import format_activity
    from activity.check_activity import CheckActivity
    from bll.store import blobs, stores

    monkeypatch.setattr(blobs, "upload_file", lambda conn, fid, **_k: (False, "用例里不上云"))
    product = tmp_path / "扫描合同_整理.xlsx"
    product.write_bytes(b"PK\x03\x04")
    conn = db.connect()
    try:
        oid = int(conn.execute("INSERT INTO orders(order_no, customer) VALUES('JX260803001', '甲')").lastrowid)
        conn.commit()
        fid = stores.register_export(conn, product, order_id=oid, doc_kind="converted")   # 「存进本单」走的就是它
    finally:
        conn.close()
    assert fid is not None

    QApplication.instance() or QApplication([])
    seen: list = []

    class _Peek(QDialog):
        def exec(self):          # noqa: A003 - 照 Qt 的名字
            lst = self.findChild(QListWidget)
            seen.extend(lst.item(i).text() for i in range(lst.count()))
            return 0

    monkeypatch.setattr(format_activity, "QDialog", _Peek)
    said: list = []
    stub = SimpleNamespace(order_context=lambda: {"order_id": oid, "order_no": "JX260803001"},
                           _hint=SimpleNamespace(setText=said.append), dialog_parent=lambda: None)
    stub._order_files = lambda which: format_activity.FormatActivity._order_files(stub, which)   # noqa: SLF001
    format_activity.FormatActivity._choose_order_file(stub, "any")                                 # noqa: SLF001
    assert said == [], f"不许说「文件夹里没有文件」：{said}"
    assert seen == ["转格式产物　扫描合同_整理.xlsx　（还没上云）"], seen

    rows, why = CheckActivity.order_file_rows_or_why(SimpleNamespace(order_context=lambda: {"order_id": oid}))
    assert why == "" and [int(r["id"]) for r in rows] == [fid], "核对页那扇也挑得到人存进本单的转格式产物"


def test_pickers_never_show_raw_doc_kind_codes(seeded) -> None:
    """插件往共库写的、我们没见过的单据类型码：两扇挑文件的窗写「未知类型」，不印英文码（共库那条）。
    核对页原先 `DOC_KIND_ZH.get(码, 码)`——翻不出就把码原样交出去。"""
    from activity.check_activity import CheckActivity
    from activity.format_activity import FormatActivity

    conn = db.connect()
    try:
        conn.execute("UPDATE files SET doc_kind = 'plugin_new_kind' WHERE id = ?", (seeded["contract"],))
        conn.commit()
    finally:
        conn.close()
    stub = SimpleNamespace(order_context=lambda: {"order_id": seeded["A"]})
    for rows, _why in (CheckActivity.order_file_rows_or_why(stub), FormatActivity._order_files(stub, "any")):
        kinds = {int(r["id"]): r["kind_zh"] for r in rows}
        assert kinds[seeded["contract"]] == "未知类型" and kinds[seeded["pdf"]] == "任务单", kinds


def test_status_bar_counts_only_customer_files(seeded) -> None:
    """底栏「文件 N 份」数客户来的单据：台账、图纸文字清单、转格式产物原先都被数了进去。"""
    from bll.store import stores

    conn = db.connect()
    try:
        said = stores.order_stats_text(conn)
    finally:
        conn.close()
    # 客户来的：任务单 PDF、合同、B 的料单、散件 = 4
    assert said == "订单 2 个，任务单 2 张，文件 4 份", said


def test_quick_search_skips_the_same_kinds() -> None:
    from bll.search import quick
    from bll.store.customer_overview import _NOT_CUSTOMER_DOC_KINDS

    assert quick._SKIP_DOC_KINDS is _NOT_CUSTOMER_DOC_KINDS   # noqa: SLF001 - 名单只此一份


def test_the_order_file_queries_translate_for_mysql(seeded) -> None:
    """订单概况那一句与 order_file_rows 真正发出去的 SQL 过 MySQL 翻译层：不留 `?`、表名都加前缀、
    占位符与参数个数对得上（共库是 MySQL；拼出来的表名 test_dbapi 的语料扫描看不见）。"""
    from bll.store import customer_overview as co
    from bll.store import dbapi

    class _Rec:
        def __init__(self, conn):
            self.conn, self.calls = conn, []

        def execute(self, sql, params=()):
            self.calls.append((sql, list(params)))
            return self.conn.execute(sql, params)

    conn = db.connect()
    try:
        rec = _Rec(conn)
        co.order_summary(rec, seeded["A"])
        co.order_file_rows(rec, seeded["A"])
        co.order_file_rows(rec, seeded["A"], include_outputs=True)
    finally:
        conn.close()
    tables = tuple({**db._TABLES, **db._OPTIONAL_TABLES})                      # noqa: SLF001
    bare = re.compile(rf"\b(FROM|JOIN|INTO|UPDATE)\s+({'|'.join(tables)})\b", re.IGNORECASE)
    assert len(rec.calls) == 3, "订单概况仍是一句"
    for sql, params in rec.calls:
        out = dbapi.translate_sql(sql, prefix="erpf_", tables=tables)
        assert "?" not in out and out.count("%s") == len(params), out
        assert not bare.search(out), out
        assert len(params) <= 999, "老 SQLite 一句最多 999 个参数"


# ================================================================ 二、认一个日子（F11-9）
#
# 此前五条日期正则（合同 xls / pdf 两份逐字相同）各认各的：合同只认「年月日」、任务单不许空格、
# AI 填表认两位年份却把「13.5.2026」读成 2013 年、若依那条截前 10 个字。现在都走 `bll/dates.parse`，
# 每家**只保留自己写明的退路与输出格式**：合同写空串、任务单留原文、AI 填表留原文且写厂里那种写法。
# （若依班组订单那一家 2026-10-14 随若依弃用删了，`bll/erp_link/orders._iso_date` 与它那两条断言一起没了。）
# 下面这张表是真实单据上见过 / 手敲最常见的写法，一行一行过每一家。

#: (原文, 四位年份时认出的日子, 允许两位年份时认出的日子)；None = 认不出
_DATE_TABLE = (
    ("2026 年 08月 14日", "2026-08-14", "2026-08-14"),          # 厂里自己那种写法（空格随机）
    ("2026年8月14日", "2026-08-14", "2026-08-14"),
    ("订货时间：2026 年 08月 14日", "2026-08-14", "2026-08-14"),  # 合同上的标签格
    ("交货时间: 2026 年 09月 04日（具体以通知为准）", "2026-09-04", "2026-09-04"),
    ("2026.08.14", "2026-08-14", "2026-08-14"),
    ("2026.8.14", "2026-08-14", "2026-08-14"),                  # 手敲的点分写法：合同原先读成空
    ("2026-8-14", "2026-08-14", "2026-08-14"),
    ("2026/8/14", "2026-08-14", "2026-08-14"),
    ("2026 - 08 - 14", "2026-08-14", "2026-08-14"),
    ("2026年8月14号", "2026-08-14", "2026-08-14"),
    ("2026-08-14 10:00:00", "2026-08-14", "2026-08-14"),        # 库里 DATETIME 的文字形式
    ("26.8.14", None, "2026-08-14"),                            # 两位年份：只有开了口子的认
    ("26年9月16日", None, "2026-09-16"),
    # 随机空格把日子劈成两截（2026-10-04 复核）：第一版只认出「1」读成 08-01，错日子比读不出糟
    ("2026 年 08月 1 4日", None, None),
    ("订货时间：2026年8月1 4 日", None, None),
    ("2026.8.14 15号楼", "2026-08-14", "2026-08-14"),          # 日子已经两位：后面那串不是它的一半
    # 年份窗口 1900～2099（2026-10-04 复核）：尺寸写法不是日子，前导零的年份不补成 2026
    ("规格 2400/12/6mm", None, None),
    ("0026-08-14", None, None),
    ("规格 2400/12/6，2026年8月14日", "2026-08-14", "2026-08-14"),   # 窗口外的不算日子，照常往后找
    ("13.5.2026", None, None),                                  # 日在前：原先 AI 填表读成 2013-05-20
    ("合同号：20260814051-1", None, None),                      # 编号里抠不出日子
    ("2026年13月40日", None, None),                             # 不存在的日子
    ("2026年2月30日", None, None),
    ("定金到账后15天", None, None),
    ("见附件", None, None),
    ("", None, None),
)


@every_row("raw, four, two", _DATE_TABLE)
def test_one_date_table_reads_the_same_through_every_caller(raw, four, two) -> None:
    from bll import dates
    from bll.formats.ai_form import _norm_date
    from bll.parsers import pdf_contract, pdf_task_sheet, xls_contract

    assert dates.iso(dates.parse(raw)) == (four or "")
    assert dates.iso(dates.parse(raw, two_digit_year=True)) == (two or "")
    # 合同：认不出写空串（xls 与 pdf 原先逐字抄了同一条只认「年月日」的正则）
    assert xls_contract._iso_date(raw) == (four or "")                     # noqa: SLF001
    assert pdf_contract._iso_date(raw) == (four or "")                     # noqa: SLF001
    # 任务单：认不出按原文如实保留
    assert pdf_task_sheet._iso_date(raw) == (four or raw.strip())          # noqa: SLF001
    # AI 填表：两位年份也认，写厂里那种写法；认不出原样返回
    want = dates.zh(dates.parse(two)) if two else raw
    assert _norm_date(raw) == want


def test_dates_module_formats_and_objects() -> None:
    from datetime import date, datetime

    from bll import dates

    assert dates.zh(date(2026, 9, 18)) == "2026 年 09月 18日"
    assert dates.iso(date(2026, 9, 8)) == "2026-09-08"
    assert dates.iso(None) == "" and dates.zh(None) == ""
    assert dates.parse(datetime(2026, 8, 14, 10, 30)) == date(2026, 8, 14)
    assert dates.parse(date(2026, 8, 14)) == date(2026, 8, 14)
    assert dates.parse(None) is None


def test_contract_pdf_order_date_is_only_looked_for_before_the_delivery_date() -> None:
    """合同 PDF 上订货时间与交货时间印在同一行。订货时间那格空着时，原先整行找第一个日子，
    交货时间就被当成了订货时间——下单日期凭空多出来、还是错的（铁律 3）。"""
    from bll.parsers.pdf_contract import _read_header_fields
    from schemas.order import Contract

    def line(*texts):
        return [{"text": t, "x0": 100.0 * i, "top": 10.0} for i, t in enumerate(texts)]

    c = Contract()
    _read_header_fields([line("订货时间：", "交货时间：2026 年 08月 25日")], c)     # noqa: SLF001
    assert c.order_date == "" and c.delivery_date == "2026-08-25"

    c = Contract()
    _read_header_fields([line("订货时间：2026.8.17", "交货时间：2026.8.25")], c)    # noqa: SLF001
    assert c.order_date == "2026-08-17" and c.delivery_date == "2026-08-25"

    # 订货时间的日子被随机空格劈开（「1 7 日」）：认不出就空着，不读成 1 号、更不拿交货时间顶上
    c = Contract()
    _read_header_fields([line("订货时间：2026 年 08 月 1 7 日", "交货时间：2026 年 08 月 25 日")], c)   # noqa: SLF001
    assert c.order_date == "" and c.delivery_date == "2026-08-25"


# ================================================================ 三、几处逐字相同的小工具（F11-10）

def test_delivery_date_cell_is_written_by_one_function() -> None:
    """交货时间那一格：合同与订单原先逐字各一份（`delivery_text` / `_delivery_text`），收进 exports_piece_sheet。"""
    from bll import exports_contract_xls, exports_order_xls
    from bll import exports_piece_sheet as sheet

    assert not hasattr(exports_contract_xls, "delivery_text")
    assert not hasattr(exports_order_xls, "_delivery_text")
    assert sheet.delivery_text({}, {"delivery_date": "2026-09-30"}) == "2026 年 09 月 30 日"
    assert sheet.delivery_text({"delivery_date": "定金到账后 15 天"}, {}) == "定金到账后 15 天"
    assert sheet.delivery_text({}, {}) == "    年    月    日"           # 空着印空格模板，不编日子
    data = {"delivery_date": "2026-09-30", "order_date": "2026-09-18"}
    contract, _missing = exports_contract_xls.build_values(data, {}, "")
    order = exports_order_xls.build_values(data, {}, "")
    assert contract["delivery_date"] == order["delivery_date"] == "2026 年 09 月 30 日"


def test_block_attributes_are_read_by_one_function() -> None:
    from bll.dwg import geom, pieces, sheets

    assert pieces._tags_of is sheets._tags_of is geom.tags_of              # noqa: SLF001

    class _Attr:
        def __init__(self, tag, text):
            self.dxf = SimpleNamespace(tag=tag, text=text)

    insert = SimpleNamespace(attribs=[_Attr(" 图号 ", "  T6-01 "), _Attr("", "无名"),
                                      _Attr("BZ", "%%u12超白钢%%u")])
    got = geom.tags_of(insert)
    assert got["图号"] == "T6-01" and "" not in got
    assert got["BZ"] == "12超白钢", got                                     # 单行文字的格式码剥掉


def test_new_dxf_doc_is_made_by_one_function(tmp_path) -> None:
    from bll.dwg import geom, pdf_vector, sketch_vector

    assert not hasattr(pdf_vector, "_new_doc")
    assert not hasattr(sketch_vector, "_new_doc"), "第五波合并那一笔收过来了"
    assert geom.new_doc("ACAD2018").dxfversion == "AC1032"                 # ODA 写法换成 ezdxf 认的
    assert geom.new_doc("胡写的").dxfversion == "AC1024"                   # 认不出回落 R2010
    page = pdf_vector.PdfPage(polylines=[[(0.0, 0.0), (10.0, 0.0), (10.0, 5.0)]], page_pt=(100.0, 100.0))
    out = pdf_vector.write_dxf(page, tmp_path / "a.dxf", dxf_version="ACAD2018")
    assert out.is_file()


def test_dwg_params_read_switches_strictly(monkeypatch) -> None:
    """pdf_classify / pdf_scale / pdf_vector / pieces / sheets 的读法收成 `geom.dwg_params` 一份。
    布尔严格认：YAML 里写成带引号的 "false" 原先读成 True（`bool("false")`），关不掉图上文字。"""
    from bll import config as cfg_mod
    from bll.dwg import glass_no, pdf_classify, pdf_scale, pdf_vector, pieces, sheets

    conf = {
        "pdf_vector": {"with_text": "false", "text_layer_by_angle": "yes", "max_points": "1000"},
        "pdf_classify": {"vector_seg_floor": "坏值", "scan_cover_floor": "0.9"},
        "pdf_scale": {"max_denominator": 200},
        "pieces": {"glass_no_tags": ["BH", 7], "size_tol": "2", "label_pattern": 12},
        "sheet_index": {"frame_scale_tags": "不是列表"},
    }
    monkeypatch.setattr(cfg_mod, "load_dwg_config", lambda: conf)
    v = pdf_vector.load_params()
    assert v["with_text"] is False and v["text_layer_by_angle"] is True and v["max_points"] == 1000
    assert pdf_vector.load_params({"with_text": "随便写"})["with_text"] is False, "认不出的照上一层"
    c = pdf_classify.load_params()
    assert c["vector_seg_floor"] == 500 and c["scan_cover_floor"] == 0.9   # 坏值跳过、照缺省
    assert pdf_scale.load_params()["max_denominator"] == 200
    p = pieces.load_params()
    assert p["glass_no_tags"] == ["BH", "7"] and p["size_tol"] == 2.0
    assert glass_no.load_params()["label_pattern"] == "12", "编号判据同在 pieces 段（2026-11-28 收进 glass_no）"
    assert sheets.load_params()["frame_scale_tags"] == ["比例", "比 例"], "给的不是列表就照缺省"


def test_sketch_params_read_switches_strictly_too(monkeypatch) -> None:
    """手画图自动描线（`sketch_vector.load_params`）第五波合并那一笔也收进 `geom.dwg_params`：原先 `bool(值)`，
    YAML 里写成带引号的 `"false"` 读成 True，「原图底图」那一层关不掉。数值那几格照旧按缺省的类型转。"""
    from bll import config as cfg_mod
    from bll.dwg import sketch_vector

    conf = {"sketch": {"with_underlay": "false", "min_len_px": "12.5", "hough_threshold": "不是数"}}
    monkeypatch.setattr(cfg_mod, "load_dwg_config", lambda: conf)
    p = sketch_vector.load_params()
    assert p["with_underlay"] is False
    assert p["min_len_px"] == 12.5 and p["hough_threshold"] == 40, "坏值跳过、照缺省"
    assert sketch_vector.load_params({"with_underlay": 0})["with_underlay"] is False
