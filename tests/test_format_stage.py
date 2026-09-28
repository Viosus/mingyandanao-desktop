"""第六阶段「格式」的判定真值表 + 四条导出出口（用户反馈第 11 条）。

判定表按对抗核验订正后的口径锁死：
- 判据是**显式白名单**（doc_kind='handwritten' 或 kind='image'），刻意不用
  kind LIKE '%scan%'——那会把合同扫描件捞进来，而合同归 pdf_scan 链路管
  （有电子原件一律用原件）；
- wanted==0 → skipped（空库/纯电子原件的单子不挡推进）；
- rejected → blocked，且**先于**「核了一半」判；
- 每一档都有中文 detail（阶段底栏会把空 detail 直接拼进「当前：格式——」）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.parsers.scan_table import ScanCell, ScanRow, ScanTable  # noqa: E402
from bll.store import db  # noqa: E402
from bll.workflow.stages import STAGE_ORDER, _stage_format, stage_states  # noqa: E402


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "erpf.db"))
    yield c
    c.close()


def by_key(states):
    return {s.key: s for s in states}


def _add_file(conn, *, kind="image", doc_kind="handwritten", review=""):
    conn.execute(
        "INSERT INTO files(kind, doc_kind, review_status, src_path, sha256)"
        " VALUES(?,?,?,?,?)",
        (kind, doc_kind, review, f"D:/扫/{kind}{review}.jpg", f"{kind}{review}"[:8].ljust(8, "x")))
    conn.commit()


# ---------------------------------------------------------------- 阶段真值表

def test_format_sits_between_intake_and_check() -> None:
    assert STAGE_ORDER == ("intake", "format", "check", "quote", "deliver")


def test_no_scans_means_skipped_not_blocking(conn) -> None:
    """纯电子原件的单子用不上格式这一步——skipped，不挡推进。"""
    st = by_key(stage_states(conn))["format"]
    assert st.state == "skipped"
    assert "电子原件" in st.detail


def test_contract_scan_does_not_belong_to_format(conn) -> None:
    """合同扫描件归 pdf_scan 链路管（有电子原件一律用原件），格式阶段不许认领。"""
    conn.execute("INSERT INTO files(kind, doc_kind, src_path, sha256)"
                 " VALUES('contract_scan', '', 'D:/合同扫描.pdf', 'cs000000')")
    conn.commit()
    st = _stage_format(conn, None)
    assert st.state == "skipped", "合同扫描件被格式阶段捞进去了"


def test_unreviewed_scan_makes_it_active(conn) -> None:
    _add_file(conn)
    st = _stage_format(conn, None)
    assert st.state == "active"
    assert st.badge == "0/1"
    assert "核对" in st.detail and st.detail, "detail 空着会漏到阶段底栏"


def test_half_done_shows_progress(conn) -> None:
    _add_file(conn, review="")
    _add_file(conn, kind="image2", review="done")
    st = _stage_format(conn, None)
    assert st.state == "active" and st.badge == "1/2"


def test_rejected_blocks_and_wins_over_partial(conn) -> None:
    """有废件 → blocked，且要盖过「核了一半」——废件不处理这一步就没走完。"""
    _add_file(conn, review="done")
    _add_file(conn, kind="image2", review="rejected")
    st = _stage_format(conn, None)
    assert st.state == "blocked"
    assert "废件" in st.badge or "废件" in st.detail


def test_all_reviewed_is_done(conn) -> None:
    _add_file(conn, review="done")
    st = _stage_format(conn, None)
    assert st.state == "done" and st.badge == "1 张"


def test_every_state_has_chinese_detail(conn) -> None:
    """每一档都要有中文 detail——空串会被底栏拼成「当前：格式——」。"""
    for setup in (lambda: None,
                  lambda: _add_file(conn),
                  lambda: _add_file(conn, kind="image", doc_kind="handwritten",
                                    review="rejected"),
                  lambda: _add_file(conn, kind="image", doc_kind="handwritten",
                                    review="done")):
        setup()
        st = _stage_format(conn, None)
        assert st.detail.strip(), f"state={st.state} 的 detail 是空的"


# ---------------------------------------------------------------- 导出出口

def _table(selected=True, with_issue=False) -> ScanTable:
    t = ScanTable(source_path="D:/扫/手写单.jpg")
    row = ScanRow(index=0, cells={
        "glass_no": ScanCell(key="glass_no", raw="A-01"),
        "product_config": ScanCell(key="product_config", raw="8超白"),
        "width_mm": ScanCell(key="width_mm", raw="1200"),
        "height_mm": ScanCell(key="height_mm", raw="2400"),
        "qty": ScanCell(key="qty", raw="2"),
    })
    if with_issue:
        row.issues = ["宽度可疑"]
    row.selected = selected and not with_issue
    t.rows.append(row)
    return t


def test_exports_refuse_when_nothing_selected(tmp_path) -> None:
    """没勾选任何行 → 四条出口都如实拒绝，不导空表。"""
    from bll.formats.exporters import (
        export_scan_docx,
        export_scan_dxf,
        export_scan_pdf,
        export_scan_xlsx,
    )

    t = _table(selected=False)
    for fn in (export_scan_xlsx, export_scan_docx, export_scan_pdf, export_scan_dxf):
        path, said = fn(t, out_path=tmp_path / "x")
        assert path == "" and "没有勾选" in said


def test_xlsx_export_writes_and_registers(conn, tmp_path) -> None:
    from bll.formats.exporters import export_scan_xlsx

    pytest.importorskip("openpyxl")
    path, said = export_scan_xlsx(_table(), conn=conn, out_path=tmp_path / "转换.xlsx")
    assert path and Path(path).is_file()
    n = conn.execute("SELECT COUNT(*) FROM files WHERE doc_kind='export'").fetchone()[0]
    assert n == 1, "导出没登记进档案，交付阶段数不到它"


def test_pdf_export_produces_chinese_pdf(tmp_path) -> None:
    from bll.formats.exporters import export_scan_pdf

    pytest.importorskip("reportlab")
    path, said = export_scan_pdf(_table(), out_path=tmp_path / "转换.pdf")
    assert path and Path(path).stat().st_size > 1000
    assert "已生成 PDF" in said


def test_dxf_export_reuses_numbering_plan(tmp_path) -> None:
    from bll.formats.exporters import export_scan_dxf

    pytest.importorskip("ezdxf")
    path, said = export_scan_dxf(_table(), out_path=tmp_path / "编号图.dxf")
    assert path and Path(path).is_file()
    assert "1 片" in said


def test_underlay_dxf_copies_the_image(tmp_path) -> None:
    """描图底 DXF：图片必须复制到 DXF 旁边（DXF 里存的是引用不是像素）。"""
    from bll.formats.exporters import export_underlay_dxf

    pytest.importorskip("ezdxf")
    pytest.importorskip("PIL")
    from PIL import Image

    src = tmp_path / "手写图.png"
    Image.new("RGB", (400, 300), "white").save(src)
    path, said = export_underlay_dxf(src, out_path=tmp_path / "打底.dxf")
    assert path
    assert (tmp_path / "打底.png").is_file(), "底图没复制过去，CAD 打开就是空框"
    assert "同一个" in said and "比例" in said, "没提醒用户底图同放与自行定比例"


def test_issue_rows_never_get_selected() -> None:
    """有 issue 的行 sync_selection 后恒不勾选——识别不可信的最后一道闸。"""
    t = _table(with_issue=True)
    t.rows[0].selected = True
    t.rows[0].sync_selection()
    assert t.rows[0].selected is False


# ---------------------------------------------------------------- 页面注册

def test_format_page_is_registered() -> None:
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from activity.format_activity import FormatActivity

    from PySide6.QtCore import QCoreApplication, QEvent

    _app = QApplication.instance() or QApplication([])
    page = FormatActivity()
    try:
        assert page._convert_page.parent() is page      # noqa: SLF001 - 只有一页，没有页签容器
        # 2026-09-28 读图纠错整个删掉：老调用方传 focus=readhints 落到缺省那句，不再提那个页签
        said = page.apply_params({"focus": "readhints"})
        assert "整理" in said and "读图纠错" not in said
    finally:
        # 当场删干净，别留给 Python 的循环 GC：GC 在后面别的用例里半路收它时，
        # 析构那张成品表会调到一个 __dict__ 已被清空的 RowMenu（2026-09-28 复核实测红过）。
        # 光 processEvents 不处理 DeferredDelete，要显式送一遍
        page.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_ai_can_open_the_format_page() -> None:
    from activity.ui_actions import KNOWN_PAGES, resolve

    assert "format" in KNOWN_PAGES
    page, _params, problem = resolve("open_page", {"page": "format"})
    assert page == "format" and not problem
