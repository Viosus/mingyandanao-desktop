"""导入链路：识别 → 解析 → 入库 → 归档（纯 bll）。

用真实样例跑，不用构造的假文件——样例在则跑，不在则跳过（金标准依赖本机存在）。

锁死三条：
- **扫描件与图片永远不自动解析入库**（CLAUDE.md 明令，qwen-vl 会编造公司名）；
- **归档只复制不移动**，原文件一个字节不动；
- **重复导入不产生重复数据**。
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.sources.importer import archive_file, import_file  # noqa: E402
from bll.store import db as db_mod  # noqa: E402

SAMPLES = ROOT / "samples"
CONTRACT = SAMPLES / "26.8.13山东冠鲁昌平区北七家镇歇甲庄村(A地块.xls"
PRICED = SAMPLES / "26.8.13山东冠鲁歇甲城料单带单价.xls"
SCAN_PDF = SAMPLES / "26.8.17山东冠鲁回传合同.pdf"
#: 2026-09-07「合同和料单功能没有正常运作」那三份真实单据（版式各不相同）
ORDER_SHEET = SAMPLES / "26.8.17廊坊顺捷.xls"                       # 厂里自己开的订单
PIECE_CONTRACT = SAMPLES / "26.8.19北京米兰之窗节能建材有限公司.xls"   # 表体是逐片明细的合同
CONTRACT_PDF = SAMPLES / "26.8.17金昌达合同带料钢均质夹胶.pdf"          # 打印成 PDF 的合同

needs_samples = pytest.mark.skipif(
    not CONTRACT.is_file(), reason="samples/ 不在本机（真实客户单据，不进 git）")


@pytest.fixture
def conn(tmp_path, monkeypatch):
    """独立库 + 独立归档目录（绝不碰真实数据盘）。"""
    from bll import config as cfg_mod
    from bll.sources import importer

    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path / "archive")
    monkeypatch.setattr(cfg_mod, "load_app_config",
                        lambda: {"data_root": str(tmp_path / "data")})
    c = db_mod.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


# ---------------------------------------------------------------- 闸门

@needs_samples
def test_scan_pdf_is_never_parsed(conn):
    """**这条是闸门**：扫描件即使 parse=True 也只登记档案。

    2026-08-27 实测 qwen-vl 对这份真实回传合同把供需方认反、编造出不存在的
    公司名、合计面积三次给出三个错数。它的产物绝不许自动落库。
    """
    res = import_file(conn, SCAN_PDF, parse=True)
    assert res.ok is True
    assert res.parsed is False              # 没解析
    assert "不可靠" in res.message or "不能自动入库" in res.message
    # 库里没多出任何业务数据
    assert conn.execute("SELECT COUNT(*) FROM contracts").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM material_lines").fetchone()[0] == 0
    # 但档案登记上了（留 sha256 可追溯）
    assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1


def test_unknown_format_says_so_not_guesses(conn, tmp_path):
    """认不出格式就直说，不猜（铁律 3）。"""
    junk = tmp_path / "随手记.txt"
    junk.write_text("这不是单据", encoding="utf-8")
    res = import_file(conn, junk, parse=True)
    assert res.parsed is False
    assert "认不出" in res.message


def test_missing_file_says_so(conn, tmp_path):
    res = import_file(conn, tmp_path / "根本不存在.xls")
    assert res.ok is False and "找不到文件" in res.message


# ---------------------------------------------------------------- 解析入库

@needs_samples
def test_import_contract(conn):
    res = import_file(conn, CONTRACT, parse=True)
    assert res.ok and res.parsed
    assert res.doc_kind == "contract"
    assert res.order_id is not None
    assert "已入库合同" in res.message and "价档" in res.message
    assert conn.execute("SELECT COUNT(*) FROM contracts").fetchone()[0] == 1
    # 客户顺手建了档（客户维度原先全空）
    assert conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0] == 1


@needs_samples
def test_import_material_list(conn):
    order = import_file(conn, CONTRACT, parse=True)
    res = import_file(conn, PRICED, parse=True, order_id=order.order_id)
    assert res.ok and res.parsed
    assert res.doc_kind == "material_list"
    assert "已入库料单" in res.message and "带单价" in res.message
    n = conn.execute("SELECT COUNT(*) FROM material_lines").fetchone()[0]
    assert n > 0


@pytest.mark.skipif(not ORDER_SHEET.is_file(), reason="本机无廊坊顺捷订单样例")
def test_factory_order_sheet_lands_in_the_database(conn):
    """厂里自己开的订单（表头写「编号」、明细行无序号）原先一行都读不出来。

    2026-09-07 用户报「补上合同和料单的功能没有正常的运作」的第一份文件：
    当时的回话是「这份表格里既没读出合同价档、也没读出料单明细，已只登记档案」。
    """
    res = import_file(conn, ORDER_SHEET, parse=True)

    assert res.ok and res.parsed
    assert res.doc_kind == "material_list"
    assert conn.execute("SELECT COUNT(*) FROM material_lists").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM material_lines").fetchone()[0] == 5


@pytest.mark.skipif(not PIECE_CONTRACT.is_file(), reason="本机无米兰之窗合同样例")
def test_piece_body_contract_stores_both_price_rows_and_pieces(conn):
    """表体是逐片明细的合同：价档不再是 0 行，逐片明细也一并落库供核对用。"""
    res = import_file(conn, PIECE_CONTRACT, parse=True)

    assert res.ok and res.doc_kind == "contract"
    assert "价档 1 行" in res.message and "逐片明细 5 行" in res.message
    row = conn.execute("SELECT price_rows_json, total_area_m2 FROM contracts").fetchone()
    assert "8mm超白Low-e钢化" in str(row[0])
    assert row[1] == pytest.approx(39.979444)
    # 合同与料单指向同一份文件，不重复登记档案
    assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM material_lines").fetchone()[0] == 5


@pytest.mark.skipif(not CONTRACT_PDF.is_file(), reason="本机无金昌达合同样例")
def test_contract_pdf_is_not_stored_as_an_empty_task_sheet(conn):
    """合同 PDF 原先被丢给任务单解析器，存成一张 0 明细行的空壳任务单。"""
    res = import_file(conn, CONTRACT_PDF, parse=True)

    assert res.ok and res.doc_kind == "contract"
    assert conn.execute("SELECT COUNT(*) FROM task_sheets").fetchone()[0] == 0
    assert conn.execute("SELECT contract_no FROM contracts").fetchone()[0] == "20260818051-1"
    assert conn.execute("SELECT COUNT(*) FROM material_lines").fetchone()[0] == 3


@needs_samples
def test_repeat_import_does_not_duplicate(conn):
    """重复导入同一份文件不该让明细行成倍增长。"""
    order = import_file(conn, CONTRACT, parse=True)
    import_file(conn, PRICED, parse=True, order_id=order.order_id)
    first = conn.execute("SELECT COUNT(*) FROM material_lines").fetchone()[0]

    import_file(conn, PRICED, parse=True, order_id=order.order_id)
    second = conn.execute("SELECT COUNT(*) FROM material_lines").fetchone()[0]
    assert second == first

    assert conn.execute("SELECT COUNT(*) FROM contracts").fetchone()[0] == 1
    import_file(conn, CONTRACT, parse=True)
    assert conn.execute("SELECT COUNT(*) FROM contracts").fetchone()[0] == 1


@needs_samples
def test_register_only_mode(conn):
    """「只登记档案」不解析内容。"""
    res = import_file(conn, CONTRACT, parse=False)
    assert res.ok and res.parsed is False
    assert conn.execute("SELECT COUNT(*) FROM contracts").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1


# ---------------------------------------------------------------- 归档

def test_archive_copies_never_moves(tmp_path, monkeypatch):
    """**原文件一个字节不动**——客户目录是只读的地盘。"""
    from bll.sources import importer

    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path / "archive")
    src = tmp_path / "客户目录" / "料单.xls"
    src.parent.mkdir()
    src.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"content")
    before = src.read_bytes()

    dest = archive_file(src, customer="山东冠鲁", order_no="HT001")
    assert dest and Path(dest).is_file()
    assert src.is_file()                    # 原件还在
    assert src.read_bytes() == before       # 一个字节没变
    assert Path(dest).read_bytes() == before
    assert "山东冠鲁" in dest and "HT001" in dest


def test_archive_handles_illegal_chars(tmp_path, monkeypatch):
    """客户名/合同号里带路径非法字符时不能让归档炸掉。"""
    from bll.sources import importer

    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path / "archive")
    src = tmp_path / "料单.xls"
    src.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")

    dest = archive_file(src, customer='山东/冠鲁:玻璃*', order_no="HT?001")
    assert dest and Path(dest).is_file()
    assert "冠鲁" in dest


def test_archive_failure_does_not_block_import(conn, tmp_path, monkeypatch):
    """归档失败不许拦住入库——数据进库才是要紧的。"""
    from bll.sources import importer

    monkeypatch.setattr(importer, "_archive_root",
                        lambda: (_ for _ in ()).throw(OSError("盘满了")))
    junk = tmp_path / "料单.xls"
    junk.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")

    res = import_file(conn, junk, parse=False)
    assert res.ok is True
    assert res.archived_to == ""
    assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1


@needs_samples
def test_imported_file_gets_doc_kind_and_size(conn):
    """files 表的 doc_kind/mtime/size 要真写上（增量扫描与阶段判定都靠它）。"""
    import_file(conn, CONTRACT, parse=True)
    row = conn.execute(
        "SELECT doc_kind, mtime, size_bytes, archive_path FROM files").fetchone()
    assert row["doc_kind"] == "contract"
    assert row["mtime"] and row["size_bytes"]
    assert row["archive_path"]              # 归档路径不再恒空


# ---------------------------------------------------------------- 回归：文件名不可靠

@needs_samples
def test_contract_recognized_despite_filename_without_the_word(conn):
    """**回归**：真实合同文件名里一个「合同」字都没有，照样要认出来。

    2026-08-28 踩过：按文件名分类判成 unknown，兜底路由把它当料单解析——
    把合同当料单解产出的是一堆假数据，正是铁律 3 要挡的事。
    改成结论由内容定之后必须一直成立。
    """
    from bll.sources.scanner import classify_doc_kind

    # 前提：这份样例的文件名确实分不出类（不然这条测试就白测了）
    assert "合同" not in CONTRACT.name
    assert classify_doc_kind(CONTRACT.name) == "unknown"

    res = import_file(conn, CONTRACT, parse=True)
    assert res.doc_kind == "contract", f"按内容应判为合同，实际 {res.doc_kind}"
    assert conn.execute("SELECT COUNT(*) FROM contracts").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM material_lines").fetchone()[0] == 0


def test_empty_xls_is_not_forced_into_a_parser(conn, tmp_path, monkeypatch):
    """两个解析器都读不出东西时如实说，不硬塞给其中一个（铁律 3）。"""
    from bll.sources import importer

    blank = tmp_path / "空表.xls"
    blank.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 512)
    monkeypatch.setattr(importer, "_sniff_xls", lambda src, hint: ("", None))

    res = import_file(conn, blank, parse=True)
    assert res.parsed is False
    assert "既没读出合同价档" in res.message and "人工确认" in res.message
    assert conn.execute("SELECT COUNT(*) FROM contracts").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM material_lines").fetchone()[0] == 0
