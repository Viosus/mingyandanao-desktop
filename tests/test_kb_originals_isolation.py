# -*- coding: utf-8 -*-
"""知识库原件不进业务那一边（2026-11-08，计划第二节「业务那一边看不见原件」与「按编号读的闸」）。

用户原话：「现在知识库所有的知识都没有储存原来的格式……所以需要 oss 的一个新分区存储」——原件是 `files` 里
`doc_kind = 'kb_original'` 的一行，它哪一单的文件都不是。这里钉三件事：

1. **列不出来**：资源页文件夹与「所有文件」（`order_file_rows` 三种问法、`build_overview`、订单概况）、收件箱 `order_file_marks`、
   Ctrl+K、底栏的文件数、AI 的 `search_files` / `recent_files`、`tools/reparse_files`、核对读图纸、阶段条——
   包括还停在 1.13.0 的电脑把原件挂到了某一单上的那一行；
2. **写不进去**：归到一单、回标识别件、解析入库、导入去重、删除、放进云文件夹、AI 改 Excel、网页 Excel 页保存与转 xlsx；
3. **按编号读的闸**（`hidden_file_ids` / `hidden_file_said`）：看不到知识库 / 外协 / 岗位两段都没有 / 只被别人的个人页引用 /
   `knowledge_pages` 不在，五种人各自看到的；`hidden_file_said` 四个调用点各说对原因，不带参数照旧那句；
4. **看不见的那一份在明言AI 写的那几条上**（2026-11-08 复核）：确认卡不摆它的名字（`file_label` / `file_name`）、删文件的卡
   不说成「库里已经没有」；改单据类型、解析入库、删除、归到一单按原因说、一个字不写（业务那一边藏着的文件同样）；
   看得见的原件改单据类型、解析入库在弹卡之前就拦；转格式不拿原件出一份业务副本。

库是临时 SQLite（`db.connect(临时路径)` 建全套表，含 `knowledge_pages`）；原件那一行直接 INSERT（不经 `register_kb_original`），
所以这几条在老代码上也跑得到要钉的那一步。零联网：OSS 没配，取件那几处打桩成会抛的。
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.auth import limits  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.store import customer_overview as co  # noqa: E402
from bll.store import db  # noqa: E402

KB = "kb_original"
#: 只看收集完全的人按编号碰到看不见的那份文件时说的那句
HIDDEN_FILE_SAID = "这份文件在你看不到的订单文件夹里（只看标过信息收集完全的订单文件夹）"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "iso.db"))
    yield c
    c.close()


def _seed(name: str, data: bytes) -> Path:
    from bll.config import data_root

    path = data_root() / "cache" / "kb" / "erpf-private-test" / _sha(data)[:16] / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _kb_row(c, name: str, *, order_id=None, data: bytes | None = None) -> int:
    """一行知识库原件，照 `register_kb_original` 的样子直接写（`order_id` 给了 = 还停在 1.13.0 的电脑给它挂了单）。"""
    data = data if data is not None else ("原件 " + name).encode("utf-8")
    path = _seed(name, data)
    return int(c.execute(
        "INSERT INTO files(order_id, sha256, src_path, archive_path, kind, doc_kind, parse_status, parsed_json,"
        " customer, size_bytes) VALUES(?,?,?,'',?,?,'registered','{}','',?)",
        (order_id, _sha(data), str(path), KB, KB, len(data))).lastrowid)


def _biz_row(c, name: str, *, order_id=None, doc_kind: str = "contract", kind: str = "xls",
             src: str = "") -> int:
    return int(c.execute(
        "INSERT INTO files(order_id, sha256, src_path, archive_path, kind, doc_kind, parse_status, parsed_json,"
        " customer) VALUES(?,?,?,'',?,?,'registered','{}','')",
        (order_id, _sha(name.encode("utf-8")), src or f"D:/客户来件/{name}", kind, doc_kind)).lastrowid)


def _order(c, no: str = "JX261108001") -> int:
    return int(c.execute(
        "INSERT INTO orders(order_no, customer, project_name, status) VALUES(?,?,?,?)",
        (no, "山东冠鲁玻璃", "冠鲁A地块", "complete")).lastrowid)


def _page(c, file_id: int, *, owner: str = "", kind: str = "reference", doc_kind: str = "参考资料") -> None:
    c.execute(
        "INSERT INTO knowledge_pages(slug, owner, kind, doc_kind, title, body, status, file_id)"
        " VALUES(?,?,?,?,?,?,'confirmed',?)",
        (f"page-{file_id}-{owner or 'company'}", owner, kind, doc_kind, f"页 {file_id}", "正文", int(file_id)))


def _row(c, fid: int) -> dict:
    return dict(c.execute("SELECT * FROM files WHERE id = ?", (int(fid),)).fetchone())


def _as(monkeypatch, ident) -> None:
    monkeypatch.setattr("bll.auth.service.current_identity", lambda cfg=None: ident)


@pytest.fixture
def shelf(conn):
    """一单：一份合同、一份导出文书、一份「1.13.0 挂上来的」原件；外加一份散着的原件与一份散着的业务文件。"""
    oid = _order(conn)
    got = {
        "oid": oid,
        "contract": _biz_row(conn, "冠鲁合同 规范.xls", order_id=oid),
        "export": _biz_row(conn, "冠鲁合同_订单.xlsx", order_id=oid, doc_kind="export", kind="export"),
        "kb_in_order": _kb_row(conn, "GB-T 11944-2025 规范.pdf", order_id=oid),
        "kb_loose": _kb_row(conn, "钢化作业指导书 规范.docx"),
        "loose": _biz_row(conn, "散件 规范.xls"),
    }
    conn.commit()
    return got


# ================================================================ 1. 列不出来

def test_order_folder_listings_never_show_a_kb_original(conn, shelf):
    oid = shelf["oid"]
    kb = {shelf["kb_in_order"], shelf["kb_loose"]}
    plain = {int(r["id"]) for r in co.order_file_rows(conn, oid)}
    assert plain == {shelf["contract"]}
    everything = {int(r["id"]) for r in co.order_file_rows(conn, oid, include_outputs=True)}
    assert everything == {shelf["contract"], shelf["export"]}, "带上本系统的产物也轮不到原件"
    picker = {int(r["id"]) for r in co.order_file_rows(conn, oid, skip_kinds=co.CHECK_PICKER_SKIPS)}
    assert picker == {shelf["contract"]}
    marks = {int(r["id"]) for r in co.order_file_marks(conn, [oid])[oid]}
    assert marks == {shelf["contract"]}, "收件箱的指纹与取证"

    from bll.store.order_filter import LedgerFilter

    folder = {int(r["id"]) for r in co.build_overview(conn, filters=LedgerFilter(order_ids=(oid,)))["files"]}
    assert folder == {shelf["contract"]}
    scope = {int(r["id"]) for r in co.build_overview(conn, filters=LedgerFilter())["files"]}
    assert scope == {shelf["contract"], shelf["loose"]} and not scope & kb, "当前范围的全部文件"

    summary = co.order_summary(conn, oid)
    assert (summary["files"], summary["exports"], summary["outputs"]) == (1, 1, 1)


def test_ctrl_k_and_the_footer_do_not_count_kb_originals(conn, shelf):
    from bll.search import quick
    from bll.store import stores

    hits, problems = quick.search_local(conn, "规范")
    names = {h.title for h in hits if h.group == "文件"}
    assert names == {"冠鲁合同 规范.xls", "散件 规范.xls"}, (names, problems)
    assert stores.order_stats_text(conn).endswith("文件 2 份"), stores.order_stats_text(conn)


def test_ai_search_files_and_recent_files_leave_kb_originals_out(conn, shelf):
    from bll.ai import file_tools, library_tools

    got = json.loads(library_tools.search_files(conn, {"keyword": "规范"}))
    assert {f["file_id"] for f in got["文件"]} == {shelf["contract"], shelf["loose"]} and got["一共"] == 2
    for asked in ("知识库原件", "kb_original"):
        assert library_tools.search_files(conn, {"doc_kind": asked}) == library_tools.KB_ORIGINAL_ELSEWHERE_SAID
    unknown = library_tools.search_files(conn, {"doc_kind": "乱写的类型"})
    assert "认不得" in unknown and "知识库原件" not in unknown and "kb_original" not in unknown
    assert library_tools._kind_code("知识库原件") == ""                         # noqa: SLF001

    ctx = SimpleNamespace(context_files=[{"file_id": shelf["kb_loose"]}, {"file_id": shelf["loose"]}])
    recent = json.loads(file_tools.recent_files(conn, {}, ctx))
    listed = {f["file_id"] for f in recent["文件"]}
    for key, rows in recent.items():
        if isinstance(rows, list) and key != "文件":
            listed |= {f["file_id"] for f in rows}
    assert shelf["loose"] in listed and not listed & {shelf["kb_loose"], shelf["kb_in_order"]}


def test_reparse_tool_check_drawings_and_stage_counts_skip_kb_originals(conn, monkeypatch):
    """`tools/reparse_files` 列不出、点名了也跳过；核对读图纸与阶段条按 `kind` 全库扫，原件的 kind 是 kb_original 不是 dwg / image。"""
    import tools.reparse_files as rp
    from bll.check import from_db
    from bll.store import blobs
    from bll.workflow import stages

    kb_dwg = _kb_row(conn, "立面图.dwg", data=b"AC1027 fake dwg")
    kb_png = _kb_row(conn, "钢化标.png", data=b"\x89PNG fake")
    biz_dwg = _biz_row(conn, "客户图纸.dwg", doc_kind="drawing", kind="dwg")
    conn.commit()
    assert {int(r["id"]) for r in rp._rows(conn, [])} == {biz_dwg}             # noqa: SLF001
    assert {int(r["id"]) for r in rp._rows(conn, [kb_dwg, biz_dwg])} == {biz_dwg}   # noqa: SLF001

    asked: list = []

    def fake(_conn, row, **_kw):
        asked.append(int(row["id"]))
        return "", "取不到"

    monkeypatch.setattr(blobs, "materialize", fake)
    drawings, unreadable = from_db.load_drawings(conn, None)
    assert asked == [biz_dwg] and (drawings, unreadable) == ([], 1)
    assert stages._stage_format(conn, None).state == "skipped"                  # noqa: SLF001
    _biz_row(conn, "拍的料单.png", doc_kind="", kind="image")
    conn.commit()
    assert stages._stage_format(conn, None).badge == "0/1", "业务那边的图片照常算"   # noqa: SLF001
    assert kb_png


# ================================================================ 2. 写不进去

def test_bind_files_leaves_kb_originals_where_they_are(conn, shelf):
    from bll.store import order_ops

    oid = shelf["oid"]
    kb, kb2 = shelf["kb_loose"], _kb_row(conn, "第二份原件.pdf")
    conn.commit()
    assert order_ops.bind_files(conn, oid, [kb]) == "这一份是知识库里的原件，没有动。"
    assert order_ops.bind_files(conn, oid, [kb, kb2]) == "这 2 份都是知识库里的原件，没有动。"
    said = order_ops.bind_files(conn, oid, [shelf["loose"], kb])
    assert said.endswith("另有 1 份是知识库里的原件，没有动。"), said
    assert _row(conn, shelf["loose"])["order_id"] == oid
    assert _row(conn, kb)["order_id"] is None and _row(conn, kb2)["order_id"] is None
    moved = [int(r[0]) for r in conn.execute("SELECT entity_id FROM change_log WHERE action = 'move_file'")]
    assert moved == [shelf["loose"]]


def test_marking_a_recognized_source_never_touches_a_kb_original(conn, shelf):
    from bll.formats import to_order

    kb = shelf["kb_loose"]
    before = _row(conn, kb)
    to_order._mark_source_reviewed(conn, before["src_path"], shelf["oid"])                       # noqa: SLF001
    to_order._mark_source_reviewed(conn, "", shelf["oid"], source_file_id=kb)                    # noqa: SLF001
    after = _row(conn, kb)
    assert (after["order_id"], after["review_status"]) == (before["order_id"], before["review_status"])
    # 业务那一份照常回标
    to_order._mark_source_reviewed(conn, "", shelf["oid"], source_file_id=shelf["loose"])        # noqa: SLF001
    assert _row(conn, shelf["loose"])["review_status"] == "done"


def test_parse_registered_skips_a_kb_original_before_fetching_it(conn, shelf, monkeypatch):
    from bll.sources import reparse
    from bll.store import blobs

    def boom(*_a, **_k):
        raise AssertionError("原件不该取件")

    monkeypatch.setattr(blobs, "materialize", boom)
    got = reparse.parse_registered(conn, shelf["kb_loose"], order_id=shelf["oid"])
    assert (got.status, got.said) == ("skip", reparse.KB_NOT_PARSED_SAID)
    row = _row(conn, shelf["kb_loose"])
    assert (row["doc_kind"], row["kind"], row["order_id"], row["parse_status"]) == (KB, KB, None, "registered")


def test_importing_the_same_bytes_registers_a_new_business_row(conn):
    """导入一份与原件种子同路径同内容的文件：新登记一行业务文件，原件那一行的类型、客户、大小一个字不改。"""
    from bll.sources import importer

    kb = _kb_row(conn, "作业指导书.txt", data="一、切割\n二、磨边\n".encode("utf-8"))
    conn.commit()
    before = _row(conn, kb)
    seed = Path(before["src_path"])
    res = importer.import_file(conn, seed, parse=False, customer="甲客户")
    assert res.ok and res.file_id not in (None, kb)
    importer._tag_file(conn, kb, doc_kind="contract", source_id=None, src=seed, customer="乙客户")   # noqa: SLF001
    conn.commit()
    after = _row(conn, kb)
    for col in ("doc_kind", "kind", "customer", "size_bytes", "mtime", "order_id"):
        assert after[col] == before[col], col


def test_delete_files_keeps_kb_originals(conn, shelf):
    from bll.store import deletes

    kb, kb2 = shelf["kb_loose"], shelf["kb_in_order"]
    one = deletes.delete_files(conn, [kb])
    two = deletes.delete_files(conn, [kb, kb2])
    said = deletes.delete_files(conn, [shelf["loose"], kb])
    left = {int(r[0]) for r in conn.execute("SELECT id FROM files")}
    assert {kb, kb2} <= left and shelf["loose"] not in left
    gone = [int(r[0]) for r in conn.execute("SELECT entity_id FROM change_log WHERE action = 'delete_file'")]
    assert gone == [shelf["loose"]], "原件不记删除"
    assert said.startswith("已删除 1 份文件的档案记录") and said.endswith("另有 1 份是知识库里的原件，没有删。"), said
    assert one == deletes.KB_NOT_DELETED_ONE_SAID == "这一份是知识库里的原件，没有删。"
    assert two == deletes.KB_NOT_DELETED_ALONE_SAID.format(n=2) == "这 2 份都是知识库里的原件，没有删。"


def test_put_into_folder_drops_kb_originals_before_counting(conn, shelf):
    from bll.formats import to_folder
    from bll.formats.to_folder import BoxFile, put_into_folder

    kb = BoxFile(path="", name="GB-T 11944-2025.pdf", file_id=shelf["kb_loose"])
    orders_before = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
    alone = put_into_folder(conn, [kb], new_order={"customer": "新客户", "order_no": "", "project_name": "新项目"})
    assert conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == orders_before, "全是原件就不新建一单"
    assert alone.ok is False and _row(conn, shelf["kb_loose"])["order_id"] is None

    mixed = put_into_folder(conn, [kb, BoxFile(path="", name="散件 规范.xls", file_id=shelf["loose"])],
                            order_id=shelf["oid"])
    assert _row(conn, shelf["kb_loose"])["order_id"] is None
    assert _row(conn, shelf["loose"])["order_id"] == shelf["oid"]
    assert mixed.ok and mixed.attached == 1
    said = to_folder.kb_not_put_said(["GB-T 11944-2025.pdf"])
    assert said == "1 份是知识库里的原件，没有放进去：GB-T 11944-2025.pdf。"
    assert alone.said == said and mixed.said.startswith(said), mixed.said


def test_ai_excel_set_cells_refuses_a_visible_kb_original_without_fetching(conn, shelf, monkeypatch):
    from bll.ai import tools
    from bll.store import blobs

    def boom(*_a, **_k):
        raise AssertionError("原件不该取件")

    monkeypatch.setattr(blobs, "materialize", boom)
    seen_kb = shelf["kb_loose"]
    _page(conn, seen_kb)                           # 公司共享的一页引用它：看得见
    conn.commit()
    args = {"file_id": seen_kb, "sheet": "Sheet1", "cells": [{"cell": "A1", "value": "1"}]}
    assert tools._excel_set_cells(conn, args) == blobs.KB_READONLY_SAID              # noqa: SLF001
    assert tools._precheck_excel_set_cells(conn, args) == blobs.KB_READONLY_SAID    # noqa: SLF001
    assert blobs.KB_READONLY_SAID == "这一份是知识库里的原件，只能看，没有改。"
    # 看不见的原件：确认卡之前不先说「是原件」，交给取件那一句说看不见
    hidden = {**args, "file_id": shelf["kb_in_order"]}
    assert tools._excel_set_cells(conn, hidden) == (                                  # noqa: SLF001
        f"{co.KB_ORIGINAL_HIDDEN_SAID}，没有打开（编号 {shelf['kb_in_order']}）。")
    assert tools._precheck_excel_set_cells(conn, hidden) == ""                        # noqa: SLF001
    assert tools.kb_readonly_refusal(conn, {"file_id": shelf["contract"]}) == ""
    assert tools.kb_readonly_refusal(conn, {"file_id": "x"}) == ""


def test_web_excel_page_refuses_to_save_or_convert_a_kb_original(conn, shelf):
    pytest.importorskip("fastapi")
    from bll.store import blobs
    from web.server import excel_work

    seen_kb = shelf["kb_loose"]
    _page(conn, seen_kb)
    conn.commit()
    with pytest.raises(excel_work.Refused) as saved:
        excel_work.save(conn, None, seen_kb, sid="", base_sha="", sheet="Sheet1",
                        cells=[{"row": 1, "col": 1, "text": "1"}])
    assert str(saved.value) == blobs.KB_READONLY_SAID
    with pytest.raises(excel_work.Refused) as converted:
        excel_work.convert(conn, None, seen_kb, "")
    assert str(converted.value) == blobs.KB_READONLY_SAID
    with pytest.raises(excel_work.Refused) as hidden:
        excel_work.visible_row(conn, shelf["kb_in_order"])
    assert str(hidden.value) == co.KB_ORIGINAL_HIDDEN_SAID + "。"
    assert excel_work.visible_row(conn, shelf["contract"])["id"] == shelf["contract"]


# ================================================================ 3. 按编号读的闸

STAFF = Identity("czme", "pro", "cloud", "jxqc", caps=())
KB_OFF = Identity("czme", "pro", "cloud", "jxqc", caps=(), limits=(limits.KB_HIDDEN,))
OUT = Identity("wx", "basic", "cloud", "jxqc", caps=(), limits=(limits.SHARED_ONLY,))
NO_KB_ROLE = Identity("czme", "pro", "cloud", "jxqc", caps=(), role="生产线", features=("orders",))
PAGES_ONLY = Identity("czme", "pro", "cloud", "jxqc", caps=(), role="营运", features=("kb", "kb.pages"))
INDUSTRY_ONLY = Identity("czme", "pro", "cloud", "jxqc", caps=(), role="制图", features=("kb", "kb.industry"))
CONFIRMED = Identity("czwds", "pro", "cloud", "jxqc", caps=(), limits=(limits.CONFIRMED_ONLY,))


@pytest.fixture
def library(conn):
    """六份原件各被不同的页引用（或没有），外加一份散着的业务文件。"""
    got = {name: _kb_row(conn, f"{name}.pdf") for name in
           ("company", "others_page", "own_page", "industry", "nobody", "rule_only")}
    got["biz"] = _biz_row(conn, "散件.xls")
    _page(conn, got["company"])                                        # 公司共享的参考资料（「公司知识」页签）
    _page(conn, got["others_page"], owner="czother")                   # 别人的个人页
    _page(conn, got["own_page"], owner="czme")                         # 自己的个人页
    _page(conn, got["industry"], doc_kind="行业通识")                   # 公司共享的行业通识
    _page(conn, got["rule_only"], kind="rule", doc_kind="")            # 只被一条规则引用（不在这两个页签里）
    conn.commit()
    return got


def _hidden_names(conn, library) -> set[str]:
    ids = list(library.values())
    hidden = co.hidden_file_ids(conn, ids)
    return {name for name, fid in library.items() if fid in hidden}


_ALL_KB = {"company", "others_page", "own_page", "industry", "nobody", "rule_only"}


@pytest.mark.parametrize("who, expected", [
    (None, {"others_page", "own_page", "nobody", "rule_only"}),           # 单机：只认公司共享的页
    (STAFF, {"others_page", "nobody", "rule_only"}),                      # 自己的个人页算数，别人的不算
    (KB_OFF, _ALL_KB),                                                    # 看不到公司知识库
    (OUT, _ALL_KB | {"biz"}),                                             # 外协（业务散件本来就看不见）
    (NO_KB_ROLE, _ALL_KB),                                                # 岗位「公司知识」「行业通识」两段都没有
    (PAGES_ONLY, {"others_page", "industry", "nobody", "rule_only"}),     # 只有「公司知识」那一段
    (INDUSTRY_ONLY, _ALL_KB - {"industry"}),                              # 只有「行业通识」那一段
], ids=["standalone", "staff", "kb_hidden", "outsourcer", "no_kb_role", "pages_only", "industry_only"])
def test_hidden_file_ids_for_each_kind_of_person(conn, library, monkeypatch, who, expected):
    if who is not None:
        _as(monkeypatch, who)
    assert _hidden_names(conn, library) == expected


def test_without_the_page_table_only_the_first_three_rules_apply(conn, library, monkeypatch):
    conn.execute("DROP TABLE knowledge_pages")
    conn.commit()
    _as(monkeypatch, STAFF)
    assert _hidden_names(conn, library) == set(), "判不出引用关系，不替它把原件全藏起来"
    for who in (KB_OFF, NO_KB_ROLE):
        _as(monkeypatch, who)
        assert _hidden_names(conn, library) == _ALL_KB
    _as(monkeypatch, STAFF)
    assert co.hidden_file_said(conn, library["nobody"]) == "这份文件在你看不到的订单文件夹里"


class _Counting:
    """数这一趟发了几条语句。"""

    def __init__(self, conn):
        self._conn = conn
        self.sql: list[str] = []

    def execute(self, sql, params=()):
        self.sql.append(sql)
        return self._conn.execute(sql, params)

    def __getattr__(self, name):
        return getattr(self._conn, name)


def test_rows_without_any_kb_original_cost_no_query(conn, library):
    counting = _Counting(conn)
    biz = library["biz"]
    assert co.hidden_file_ids(counting, [biz], rows=[{"id": biz, "doc_kind": "contract"}]) == set()
    assert counting.sql == []
    # 交的行里有原件：只为原件那一半查（引用它的页），照样判得出来
    nobody = library["nobody"]
    assert co.hidden_file_ids(counting, [nobody], rows=[{"id": nobody, "doc_kind": KB}]) == {nobody}
    assert len(counting.sql) == 1 and "knowledge_pages" in counting.sql[0]


def test_kb_original_ids_and_is_kb_original(conn, library):
    every = set(library.values())
    assert co.kb_original_ids(conn, list(range(1, 1500)) + ["x", None]) == every - {library["biz"]}
    assert co.kb_original_ids(conn, []) == set()
    row = conn.execute("SELECT * FROM files WHERE id = ?", (library["company"],)).fetchone()
    assert co.is_kb_original(row) and co.is_kb_original({"doc_kind": KB})
    assert not co.is_kb_original({"doc_kind": " kb_original"}) and not co.is_kb_original(None)
    assert not co.is_kb_original({"doc_kind": None}) and not co.is_kb_original(SimpleNamespace())


def test_hidden_file_said_names_the_right_reason(conn, library, monkeypatch):
    old = "这份文件在你看不到的订单文件夹里"
    for who in (KB_OFF, OUT, NO_KB_ROLE):
        _as(monkeypatch, who)
        assert co.hidden_file_said(conn, library["company"]) == "这个账号看不到公司知识库", who
    _as(monkeypatch, STAFF)
    assert co.hidden_file_said(conn, library["others_page"]) == co.KB_ORIGINAL_HIDDEN_SAID
    assert co.hidden_file_said(conn, library["nobody"]) == co.KB_ORIGINAL_HIDDEN_SAID
    assert co.hidden_file_said(conn, library["biz"]) == old, "业务文件照旧那一句"
    assert co.hidden_file_said(conn, library["company"]) == old, "原件这一半放行了，就是订单那一半藏的"
    assert co.hidden_file_said() == old and co.hidden_file_said(conn) == old
    assert co.hidden_file_said(conn, "不是编号") == old, "判不出就照旧那一句，不抛"
    _as(monkeypatch, CONFIRMED)
    assert co.hidden_file_said() == HIDDEN_FILE_SAID, "不带参数照旧那一句（括号里照限制说）"
    assert co.hidden_file_said(conn, library["biz"]) == HIDDEN_FILE_SAID


def test_the_reason_reaches_each_call_site(conn, library, monkeypatch):
    """四个调用点里能直接调的三个（AI 取件、网页 Excel 页、网页取文件）；第四个（网页收入文件夹）在下一条。"""
    from bll.ai import tools

    def boom(*_a, **_k):
        raise AssertionError("看不见的不该取件")

    monkeypatch.setattr("bll.store.blobs.materialize", boom)
    nobody = library["nobody"]
    _as(monkeypatch, STAFF)
    assert tools._library_file(conn, {"file_id": nobody}) == (                   # noqa: SLF001
        "", f"{co.KB_ORIGINAL_HIDDEN_SAID}，没有打开（编号 {nobody}）。", nobody)
    _as(monkeypatch, KB_OFF)
    assert tools._library_file(conn, {"file_id": nobody})[1] == f"这个账号看不到公司知识库，没有打开（编号 {nobody}）。"  # noqa: SLF001

    pytest.importorskip("fastapi")
    from fastapi import HTTPException

    from web.server import excel_work
    from web.server.routers import resources

    for who, said in ((STAFF, co.KB_ORIGINAL_HIDDEN_SAID), (KB_OFF, "这个账号看不到公司知识库")):
        _as(monkeypatch, who)
        with pytest.raises(excel_work.Refused) as refused:
            excel_work.visible_row(conn, nobody)
        assert str(refused.value) == said + "。"
        with pytest.raises(HTTPException) as missing:
            resources._file_row(conn, nobody)                                    # noqa: SLF001
        assert (missing.value.status_code, missing.value.detail) == (404, said + "。")


def test_web_into_folder_says_why_a_kb_original_was_not_put_in():
    """网页「收入文件夹」交进来一份看不见的原件：照第一份看不见的那一份说原因，一份都不放。"""
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from web.server import testing

    app, _fake = testing.make_app()
    c = db.connect()
    try:
        oid = _order(c, "JX261108009")
        loose = _biz_row(c, "散件.xls")
        kb = _kb_row(c, "没人引用的原件.pdf")
        c.commit()
    finally:
        c.close()
    client = TestClient(app, base_url="https://testserver")
    resp = testing.login(client)
    assert resp.status_code == 200, resp.text
    headers = {"X-CSRF-Token": resp.json()["csrf"]}
    with client:
        got = client.post("/api/resources/into_folder",
                          json={"library": [{"id": loose}, {"id": kb}], "order_id": oid}, headers=headers)
    assert got.status_code == 400, got.text
    assert got.json()["detail"] == co.KB_ORIGINAL_HIDDEN_SAID + "，没有放进去。"
    c = db.connect()
    try:
        assert c.execute("SELECT order_id FROM files WHERE id = ?", (loose,)).fetchone()[0] is None
    finally:
        c.close()


# ================================================================ 4. 看不见的那一份：卡上不摆名字，写的那几条按原因说（2026-11-08 复核）

def test_cards_do_not_name_a_file_the_person_cannot_see(conn, library, monkeypatch):
    """看不到知识库的人：确认卡（`file_label` / `file_name` 与几张卡上那一句 `ToolSpec.brief`，同一个 `tools._shown_row`）
    不摆那份原件的名字与「知识库原件」，同 `library_tools._file_rows` 那条「看不见的当库里没有」。看得见的人照常摆；
    业务文件、没有限制的账号照常只那一句取名字，不为原件多查。"""
    from bll.ai import library_tools, tools

    fid = library["company"]
    _as(monkeypatch, KB_OFF)
    assert co.hidden_file_ids(conn, [fid]) == {fid}
    assert (tools.file_label(conn, fid), tools.file_name(conn, fid)) == ("", "")
    T = tools.TOOLS
    told = [T["excel_set_cells"].brief(conn, {"file_id": fid, "cells": [{"cell": "A1", "value": "1"}]}, None),
            T["file_set_kind"].brief(conn, {"file_id": fid, "doc_kind": "合同"}, None),
            T["file_parse"].brief(conn, {"file_id": fid}, None)]
    for brief in told:
        shown = " ".join([brief.said, *brief.lines, *(r.value for r in brief.rows)])
        assert f"文件（编号 {fid}，没查到）" in brief.said, brief
        assert "company.pdf" not in shown and "知识库原件" not in shown, brief
    assert told[0].lines == ("A1：改成「1」",), "看不见的那一份不取件，原值不摆"

    _as(monkeypatch, STAFF)
    assert tools.file_label(conn, fid) == f"文件 #{fid}《company.pdf》（知识库原件）"
    assert tools.file_name(conn, fid) == "company.pdf"
    counting = _Counting(conn)
    assert tools.file_name(counting, library["biz"]) == "散件.xls"
    # 2026-12-08 起登录了公司账号的人多一句：那份文件是不是只挂在别人不公开的文件夹里（`order_private.files_sql`）
    assert len(counting.sql) == 2 and "order-private" in counting.sql[1], counting.sql


def test_write_tools_answer_a_hidden_file_by_reason_and_leave_it_alone(conn, library, monkeypatch):
    """改单据类型、解析入库、删除、归到一单：看不见的那一份照取件那一句说原因（`hidden_file_said(conn, fid)`），一个字不写。
    原先原件那几句（「这一份是知识库里的原件，…」）照样说给看不到知识库的人听；业务那一边藏着的文件（只看收集完全的账号）
    更是照删、照改——`_file_rows` 写着「删、改单据类型都不碰」，只在确认卡上做到了。"""
    from bll.ai import library_tools, tools

    fid = library["company"]
    oid = _order(conn, "JX261108020")
    conn.commit()
    before = _row(conn, fid)
    _as(monkeypatch, KB_OFF)
    why = "这个账号看不到公司知识库"
    assert library_tools.file_set_kind(conn, {"file_id": fid, "doc_kind": "合同"}) == (
        f"{why}，单据类型没有改（编号 {fid}）。")
    assert library_tools.file_parse(conn, {"file_id": fid}) == f"{why}，没有解析（编号 {fid}）。"
    assert library_tools.file_delete(conn, {"file_ids": [fid]}) == f"{why}，没有删（编号 {fid}）。"
    assert tools._assign_to_order(conn, {"kind": "file", "ids": [fid], "order_id": oid}) == (   # noqa: SLF001
        f"{why}，没有动（编号 {fid}）。")
    assert _row(conn, fid) == before

    # 看得到知识库、只是没有一页他看得见的页引用它：照那一句说；一起删的业务散件照删、一起归的照归
    _as(monkeypatch, STAFF)
    nobody, biz = library["nobody"], library["biz"]
    moved = tools._assign_to_order(conn, {"kind": "file", "ids": [biz, nobody], "order_id": oid})   # noqa: SLF001
    assert moved.endswith(f"{co.KB_ORIGINAL_HIDDEN_SAID}，没有动（编号 {nobody}）。"), moved
    assert _row(conn, biz)["order_id"] == oid and _row(conn, nobody)["order_id"] is None
    said = library_tools.file_delete(conn, {"file_ids": [biz, nobody]})
    assert said.startswith("已删除 1 份文件的档案记录") and said.endswith(
        f"{co.KB_ORIGINAL_HIDDEN_SAID}，没有删（编号 {nobody}）。"), said
    left = {int(r[0]) for r in conn.execute("SELECT id FROM files")}
    assert nobody in left and biz not in left

    # 业务那一边藏着的（只看收集完全的账号，挂在一单没标收集完全的单上）：同样不删不改
    _as(monkeypatch, CONFIRMED)
    other = int(conn.execute("INSERT INTO orders(order_no, customer, project_name, status) VALUES(?,?,?,?)",
                             ("JX261108021", "乙客户", "乙项目", "collecting")).lastrowid)
    hid = _biz_row(conn, "没确认那一单的合同.xls", order_id=other)
    conn.commit()
    assert co.hidden_file_ids(conn, [hid]) == {hid}
    assert library_tools.file_delete(conn, {"file_ids": [hid]}) == f"{HIDDEN_FILE_SAID}，没有删（编号 {hid}）。"
    assert library_tools.file_set_kind(conn, {"file_id": hid, "doc_kind": "料单"}) == (
        f"{HIDDEN_FILE_SAID}，单据类型没有改（编号 {hid}）。")
    row = _row(conn, hid)
    assert (row["doc_kind"], row["order_id"]) == ("contract", other)


def test_the_delete_card_tells_hidden_from_missing(conn, library, monkeypatch):
    """删文件的确认卡：看不见的那几份不再说成「库里已经没有」（看不见不等于没有），也不摆名字；看得见的原件单列「不会动」。"""
    from bll.ai import library_tools

    _as(monkeypatch, STAFF)
    biz, company, nobody = library["biz"], library["company"], library["nobody"]
    brief = library_tools.brief_file_delete(conn, {"file_ids": [biz, company, nobody, 99999]}, None)
    assert brief.said.startswith("删除 1 份文件") and "散件.xls" in brief.said, brief
    assert brief.lines == (f"知识库里的原件，不会动：编号 {company}",
                           f"不在你能看的范围里，不会动：编号 {nobody}",
                           "没查到，不会动：编号 99999"), brief
    assert "nobody.pdf" not in brief.said and not any("nobody.pdf" in line for line in brief.lines)
    only = library_tools.brief_file_delete(conn, {"file_ids": [nobody]}, None)
    assert only.said == "删除文件：给的 1 个编号里没有会删掉的。"
    assert only.lines == (f"不在你能看的范围里，不会动：编号 {nobody}",)


def test_prechecks_stop_a_visible_kb_original_before_the_card(conn, library, monkeypatch):
    """改单据类型、解析入库：看得见的原件在弹卡之前就拦下（同 `excel_set_cells` 那一道），别让人确认一张一定做不成的卡；
    看不见的、业务文件、编号认不出的都放过去，由 handler 自己说。"""
    from bll.ai import library_tools, tools
    from bll.sources import reparse
    from bll.store import stores

    _as(monkeypatch, STAFF)
    company = library["company"]
    assert library_tools.precheck_file_set_kind(conn, {"file_id": company, "doc_kind": "合同"}) == (
        stores.KB_KIND_LOCKED_SAID)
    assert library_tools.precheck_file_parse(conn, {"file_id": company}) == reparse.KB_NOT_PARSED_SAID
    for args in ({"file_id": library["nobody"]}, {"file_id": library["biz"]}, {"file_id": "x"}, {}):
        assert library_tools.precheck_file_set_kind(conn, args) == "", args
        assert library_tools.precheck_file_parse(conn, args) == "", args
    assert tools.TOOLS["file_set_kind"].precheck is library_tools.precheck_file_set_kind
    assert tools.TOOLS["file_parse"].precheck is library_tools.precheck_file_parse


def test_convert_file_never_turns_a_kb_original_into_a_business_copy(conn, library, monkeypatch):
    """转格式的产物登记成一份业务文件（`converted`，找文件、最近登记的都列得出），看不到知识库的人也就读得到原件的内容——
    同网页 Excel 页「转成 xlsx」那一道（`excel_work.convert`）：看得见的原件在取件之前就拒、什么都不登记；
    看不见的交给取件那一句。整理成文、厂里的版式、照原样排版这类（`convert_more`）三条出口都拦，缺省用会话里那几份时也拦。"""
    from bll.ai import file_tools
    from bll.store import blobs

    def boom(*_a, **_k):
        raise AssertionError("原件不该取件")

    monkeypatch.setattr(blobs, "materialize", boom)
    _as(monkeypatch, STAFF)
    company, nobody, biz = library["company"], library["nobody"], library["biz"]
    files_before = conn.execute("SELECT COUNT(*) FROM files").fetchone()[0]
    ctx = SimpleNamespace(outputs=[], context_files=[], should_stop=None)
    for target, layout in (("text", ""), ("excel", "contract"), ("excel", "same")):
        args = {"file_ids": [company], "target": target, "layout": layout}
        assert file_tools.precheck_convert_file(conn, args) == file_tools.KB_NOT_CONVERTED_SAID, args
        assert file_tools.convert_file(conn, args, ctx) == file_tools.KB_NOT_CONVERTED_SAID, args
    mixed = {"file_ids": [biz, company], "target": "text"}
    expected = f"其中编号 {company} 是知识库里的原件，不转格式，这一次一份都没有转。"
    assert file_tools.precheck_convert_file(conn, mixed) == expected
    assert file_tools.convert_file(conn, mixed, ctx) == expected
    by_default = SimpleNamespace(outputs=[], context_files=[{"file_id": company}], should_stop=None)
    assert file_tools.convert_file(conn, {"target": "text"}, by_default) == file_tools.KB_NOT_CONVERTED_SAID
    hidden = {"file_ids": [nobody], "target": "text"}
    assert file_tools.precheck_convert_file(conn, hidden) == ""
    assert file_tools.convert_file(conn, hidden, ctx) == f"{co.KB_ORIGINAL_HIDDEN_SAID}，没有打开（编号 {nobody}）。"
    assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == files_before and ctx.outputs == []
