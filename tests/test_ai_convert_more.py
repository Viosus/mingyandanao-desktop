# -*- coding: utf-8 -*-
"""对话里 `convert_file` 补上的几种出口（`bll/ai/convert_more.py`，2026-10-14；2026-11-09 加第四种「玻璃尺寸表（加工图）」）。

锁的是本模块自己的那几件事，转换本身各有各的测试（test_pdf_excel / test_glass_takeoff /
test_drawing_sheets_export）：
- 三种都出得了文件，而且照整理页那一码登记了（converted / converted / drawing_sheets，不是 export）；
- 产物按**库里的名字**起名——缓存里的文件按内容寻址、天然可能没有后缀（这里就拿没后缀的哈希名当原件）；
  图纸清单表里「来源文件」那一列也是库里的名字；
- 前置条件不满足时一个文件都不出、一行都不登记；
- 按了停就不出文件（照原样排版跑完才按的停也一样）。
模型一律不打网：conftest 会话级把模型钉成 mock，立面图统计那一步再打桩。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.ai import convert_more as cm  # noqa: E402
from tests.test_drawing_sheets_export import _numbering_drawing, _processing_drawing  # noqa: E402
from tests.test_glass_takeoff import _drawing as _elevation_drawing  # noqa: E402

openpyxl = pytest.importorskip("openpyxl")


# ---------------------------------------------------------------- 造文件

def _pdf(path: Path) -> Path:
    """一页小单据：几行字 + 一张小表（只用西文字体，不靠这台机器有没有中文字体）。"""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=A4)
    c.setFont("Helvetica", 12)
    c.drawString(60, 760, "Processing Order No. 20260814051-1")
    c.drawString(60, 740, "Customer: Test Glass Co. Ltd.")
    cols, rows = (60, 200, 300, 480), (700, 680, 660, 640)
    c.setLineWidth(0.75)
    for y in rows:
        c.line(cols[0], y, cols[-1], y)
    for x in cols:
        c.line(x, rows[0], x, rows[-1])
    for (x0, _x1), s in zip(zip(cols, cols[1:]), ("No", "Qty", "Amount")):
        c.drawString(x0 + 4, rows[1] + 6, s)
    for (x0, _x1), s in zip(zip(cols, cols[1:]), ("A-1", "2", "610.00")):
        c.drawString(x0 + 4, rows[2] + 6, s)
    for (x0, _x1), s in zip(zip(cols, cols[1:]), ("A-2", "4", "1220.00")):
        c.drawString(x0 + 4, rows[3] + 6, s)
    c.showPage()
    c.save()
    return path


def _cached(path: Path, name: str) -> Path:
    """把一份文件挪成缓存里那种样子：内容寻址的哈希名，没有后缀。"""
    dst = path.with_name(name)
    path.rename(dst)
    return dst


def _files(conn) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT id, src_path, doc_kind FROM files ORDER BY id")]


def _exports_with(stem: str) -> list[Path]:
    from bll.exports import export_root

    return [p for p in Path(export_root()).iterdir() if stem in p.name]


def _alias_leftovers() -> list[Path]:
    from bll.config import data_path

    root = data_path("cache", "ai_convert")
    return list(root.iterdir()) if root.is_dir() else []


@pytest.fixture
def conn():
    from bll.store import db

    c = db.connect()
    try:
        yield c
    finally:
        c.close()


@pytest.fixture
def no_model(monkeypatch):
    """立面图统计那一步 qwen 打桩：表照出（2026-10-15 起说明页不再说调没调模型）。"""
    from bll.formats import glass_takeoff as G

    monkeypatch.setattr(G, "review_with_ai", lambda read, **kw: G.AiReview(note="打桩：没调模型。"))


# ---------------------------------------------------------------- 产物路径

def test_product_path_uses_the_library_names_and_the_exits_own_pattern() -> None:
    one = cm.product_path(["冠鲁合同.pdf"], "same")
    assert one is not None and one.parent.name == "exports"
    assert one.name.startswith("冠鲁合同_照原样_") and one.suffix == ".xlsx"
    two = cm.product_path(["01-加工图.dwg", "02-编号图.dwg"], "drawing_sheets")
    assert two.name.startswith("图纸清单_01-加工图等2份_")
    elev = cm.product_path(["S1:立面?.dxf"], "glass_takeoff")
    assert elev.name.startswith("玻璃尺寸统计_S1_立面__"), "Windows 文件名里不许的字符换掉"
    with pytest.raises(ValueError):
        cm.product_path(["a.pdf"], "dxf")
    # 2026-11-09 复核 critic-5：「玻璃尺寸表（加工图）」补成第四种
    assert set(cm.LAYOUTS) == {"same", "glass_takeoff", "drawing_sheets", "detail_takeoff"}
    detail = cm.product_path(["武清1F加工图.dwg"], "detail_takeoff")
    assert detail.name.startswith("玻璃尺寸表_武清1F加工图_") and detail.suffix == ".xlsx"


# ---------------------------------------------------------------- 照原样排版

def test_same_layout_is_named_after_the_library_file_and_registered(tmp_path, conn) -> None:
    src = _cached(_pdf(tmp_path / "x.pdf"), "841eccaf0a1b2c3d")
    path, said, fid = cm.same_layout(conn, [str(src)], ["冠鲁合同.pdf"])
    assert path, said
    out = Path(path)
    assert out.is_file() and out.name.startswith("冠鲁合同_照原样_") and out.suffix == ".xlsx"
    assert "841eccaf" not in out.name and "841eccaf" not in said
    assert out.name in said, "结果那句里的文件名跟着换成库里的名字"
    assert said.startswith("已照原样转成 Excel")
    rows = _files(conn)
    assert [(r["id"], r["src_path"], r["doc_kind"]) for r in rows] == [(fid, str(out), "converted")]
    wb = openpyxl.load_workbook(path)
    cells = {str(c.value) for ws in wb.worksheets for row in ws.iter_rows() for c in row if c.value}
    assert "A-1" in cells and any("610" in v for v in cells)
    assert not _exports_with("841eccaf"), "按缓存名落下的那一份不许留着"


def test_same_layout_lands_where_it_is_told(tmp_path, conn) -> None:
    src = _pdf(tmp_path / "合同.pdf")
    want = tmp_path / "out" / "要的名字.xlsx"
    path, said, fid = cm.same_layout(conn, [str(src)], ["合同.pdf"], out_path=want)
    assert path == str(want) and want.is_file(), said
    assert "要的名字.xlsx" in said
    assert _files(conn) == [{"id": fid, "src_path": str(want), "doc_kind": "converted"}]


@pytest.mark.parametrize("make, want", [
    ("two", "一次只转一份"),
    ("text", "照原样排版只转 PDF"),
    ("missing", "找不到文件"),
])
def test_same_layout_refuses_what_the_format_page_refuses(tmp_path, conn, make, want) -> None:
    if make == "two":
        paths = [str(_pdf(tmp_path / "a.pdf")), str(_pdf(tmp_path / "b.pdf"))]
        names = ["甲拒收.pdf", "乙拒收.pdf"]
    elif make == "text":
        t = tmp_path / "abc"
        t.write_text("编号\t数量\nA-1\t2\n", encoding="utf-8")
        paths, names = [str(t)], ["甲拒收.pdf"]
    else:
        paths, names = [str(tmp_path / "没有这份")], ["甲拒收.pdf"]
    path, said, fid = cm.same_layout(conn, paths, names)
    assert (path, fid) == ("", None) and want in said
    if make == "text":
        assert "「甲拒收.pdf」是" in said, "点名用库里的名字"
    assert _files(conn) == [] and not _exports_with("拒收")


def test_same_layout_stopped_before_it_starts_makes_nothing(tmp_path, conn) -> None:
    src = _pdf(tmp_path / "停.pdf")
    path, said, fid = cm.same_layout(conn, [str(src)], ["停一下.pdf"], should_stop=lambda: True)
    assert (path, fid) == ("", None) and "没有出文件" in said
    assert _files(conn) == [] and not _exports_with("停一下")


def test_same_layout_stopped_after_the_export_leaves_no_file(tmp_path, conn, monkeypatch) -> None:
    """出口跑完、还没挪名登记时按的停：那一份删掉，一行都不登记。"""
    from bll.formats import pdf_excel

    flag = {"stop": False}
    real = pdf_excel.export_pdf_same_xlsx

    def run_then_stop(*a, **kw):
        got = real(*a, **kw)
        flag["stop"] = True
        return got

    monkeypatch.setattr(pdf_excel, "export_pdf_same_xlsx", run_then_stop)
    src = _cached(_pdf(tmp_path / "y.pdf"), "feedbeef00112233")
    path, said, fid = cm.same_layout(conn, [str(src)], ["后停.pdf"], should_stop=lambda: flag["stop"])
    assert (path, fid) == ("", None) and "没有出文件" in said
    assert _files(conn) == []
    assert not _exports_with("feedbeef") and not _exports_with("后停")


def test_same_layout_without_a_database_still_converts_and_says_it_was_not_filed(tmp_path) -> None:
    src = _pdf(tmp_path / "单机.pdf")
    path, said, fid = cm.same_layout(None, [str(src)], ["单机合同.pdf"])
    assert path and Path(path).is_file() and fid is None
    assert "没登记进档案" in said


# ---------------------------------------------------------------- 玻璃尺寸统计

def test_glass_takeoff_is_named_after_the_library_file_and_registered(tmp_path, conn, no_model) -> None:
    src = _cached(_elevation_drawing(tmp_path), "0123456789abcdef")
    path, said, fid = cm.glass_takeoff(conn, [str(src)], ["S1配套楼立面.dxf"])
    assert path, said
    out = Path(path)
    assert out.name.startswith("玻璃尺寸统计_S1配套楼立面_") and out.suffix == ".xlsx"
    assert "其中 2 块缺宽或高" in said, "缺数据那一句原样交回"
    rows = _files(conn)
    assert rows[0] == {"id": fid, "src_path": path, "doc_kind": "converted"}
    # 旁边那份编号对照图（2026-10-21，bll/dwg/bubbles）也登记了，单据类型同转格式产物（不是 export）
    assert [(Path(r["src_path"]).name, r["doc_kind"]) for r in rows[1:]] == [(out.stem + "_编号对照.pdf", "converted")]
    wb = openpyxl.load_workbook(path)
    assert wb.sheetnames == ["玻璃明细", "按配置尺寸汇总", "未计入_待确认", "说明"]
    lines = [str(r[0]) for r in wb["说明"].iter_rows(values_only=True) if r[0]]
    assert not any("0123456789abcdef" in x for x in lines), "说明页不许出现缓存里的哈希名"
    assert not _alias_leftovers(), "按库里名字起名的替身用完就删"


def test_glass_takeoff_several_drawings_prefix_elevations_with_library_names(tmp_path, conn, no_model) -> None:
    a = _cached(_elevation_drawing(tmp_path, "a.dxf"), "aaaa1111")
    b = _cached(_elevation_drawing(tmp_path, "b.dxf"), "bbbb2222")
    path, said, fid = cm.glass_takeoff(conn, [str(a), str(b)], ["东立面.dxf", "西立面.dxf"])
    assert path and fid, said
    assert Path(path).name.startswith("玻璃尺寸统计_东立面等2份_")
    ws = openpyxl.load_workbook(path)["玻璃明细"]
    elevations = {str(r[2]) for r in ws.iter_rows(min_row=2, values_only=True) if isinstance(r[0], int)}
    assert any(e.startswith("东立面.dxf·") for e in elevations), elevations
    assert any(e.startswith("西立面.dxf·") for e in elevations), elevations
    assert not any("aaaa1111" in e or "bbbb2222" in e for e in elevations)


def test_glass_takeoff_refuses_anything_that_is_not_a_cad_drawing(tmp_path, conn, no_model) -> None:
    dxf = _elevation_drawing(tmp_path)
    pdf = _pdf(tmp_path / "合同.pdf")
    path, said, fid = cm.glass_takeoff(conn, [str(dxf), str(pdf)], ["立面拒收.dxf", "合同拒收.pdf"])
    assert (path, fid) == ("", None)
    assert "「合同拒收.pdf」是" in said and "只读 CAD 图纸" in said
    assert "立面拒收" not in said, "是图纸的那份不点名"
    assert _files(conn) == [] and not _exports_with("拒收")


def test_glass_takeoff_stopped_makes_nothing(tmp_path, conn, no_model) -> None:
    src = _elevation_drawing(tmp_path)
    out = tmp_path / "不该有.xlsx"
    path, said, fid = cm.glass_takeoff(conn, [str(src)], ["立面.dxf"], out_path=out,
                                       should_stop=lambda: True)
    assert (path, fid) == ("", None) and "没有出文件" in said and not out.exists()
    assert _files(conn) == []


def test_glass_takeoff_stop_is_handed_to_the_exit(tmp_path, conn, no_model) -> None:
    """开跑之后才按的停由出口自己接住（停下不写半截文件）。"""
    calls = {"n": 0}

    def stop_later():
        calls["n"] += 1
        return calls["n"] > 1          # 开跑前那一次放行，出口里第一次问就停

    out = tmp_path / "半截.xlsx"
    path, said, fid = cm.glass_takeoff(conn, [str(_elevation_drawing(tmp_path))], ["立面.dxf"],
                                       out_path=out, should_stop=stop_later)
    assert (path, fid) == ("", None) and "没有出文件" in said and not out.exists()
    assert calls["n"] > 1 and _files(conn) == []


# ---------------------------------------------------------------- 图纸清单

def test_drawing_sheets_two_drawings_make_one_list_with_library_names(tmp_path, conn) -> None:
    a = _cached(_processing_drawing(tmp_path / "p.dxf"), "c0ffee0001")
    b = _cached(_numbering_drawing(tmp_path / "n.dxf"), "c0ffee0002")
    path, said, fid = cm.drawing_sheets(conn, [str(a), str(b)], ["01-加工图.dwg", "02-编号图.dwg"])
    assert path, said
    out = Path(path)
    assert out.name.startswith("图纸清单_01-加工图等2份_")
    # 2026-10-15：图纸清单那句「数字未经核对，不入库、不进报价」删了（界面上不留提醒），这里也不该再有
    assert "未经核对" not in said
    assert "c0ffee" not in said
    rows = _files(conn)
    assert rows[0] == {"id": fid, "src_path": path, "doc_kind": "drawing_sheets"}
    # 旁边那份编号对照图（2026-10-21，bll/dwg/bubbles）也登记了，单据类型同转格式产物（不是 export）
    assert [(Path(r["src_path"]).name, r["doc_kind"]) for r in rows[1:]] == [(out.stem + "_编号对照.pdf", "converted")]
    wb = openpyxl.load_workbook(path)
    assert "图号对照" in wb.sheetnames
    ws = wb["玻璃其他信息"]
    head = [c.value for c in ws[1]]
    files = {r[head.index("来源文件")] for r in ws.iter_rows(min_row=2, values_only=True)}
    # 内容是 DXF：替身的后缀按内容给（库里写的 .dwg 会让 DXF 被当成 DWG 去转）
    assert files == {"02-编号图.dxf"}, files
    assert not _alias_leftovers()


def test_drawing_sheets_refuses_a_mix_with_other_files(tmp_path, conn) -> None:
    dxf = _numbering_drawing(tmp_path / "n.dxf")
    pdf = _pdf(tmp_path / "x.pdf")
    path, said, fid = cm.drawing_sheets(conn, [str(dxf), str(pdf)], ["编号图拒收.dxf", "料单拒收.pdf"])
    assert (path, fid) == ("", None) and "「料单拒收.pdf」是" in said and "图纸清单只读 CAD 图纸" in said
    assert _files(conn) == [] and not _exports_with("拒收")


def test_drawing_sheets_stopped_before_it_starts_makes_nothing(tmp_path, conn) -> None:
    out = tmp_path / "不该有.xlsx"
    path, said, fid = cm.drawing_sheets(conn, [str(_numbering_drawing(tmp_path / "n.dxf"))],
                                        ["编号图.dxf"], out_path=out, should_stop=lambda: True)
    assert (path, fid) == ("", None) and "没有出文件" in said and not out.exists()
    assert _files(conn) == []


# ---------------------------------------------------------------- 玻璃尺寸表（加工图）（2026-11-09 复核 critic-5）

def _detail_drawing(dirpath: Path) -> Path:
    """插件那种「一片一张详图」的加工图（`tests/detail_drawings` 现画的），带两套配置。"""
    from tests.test_detail_check_and_takeoff import _drawing

    dirpath.mkdir(parents=True, exist_ok=True)
    return Path(_drawing(dirpath, with_s_arc=False))


def test_detail_takeoff_is_named_after_the_library_file_and_registered(tmp_path, conn) -> None:
    src = _cached(_detail_drawing(tmp_path / "d"), "9f8e7d6c5b4a3210")
    path, said, fid = cm.detail_takeoff(conn, [str(src)], ["武清1F加工图.dwg"])
    assert path and fid, said
    out = Path(path)
    assert out.name.startswith("玻璃尺寸表_武清1F加工图_") and out.suffix == ".xlsx"
    assert said.startswith("共 3 种编号 3 块（1 份图纸）"), said
    assert "9f8e7d6c" not in said
    rows = _files(conn)
    assert rows == [{"id": fid, "src_path": path, "doc_kind": "converted"}], "照整理页那一码登记（不是 export）"
    wb = openpyxl.load_workbook(path)
    assert wb.sheetnames == ["武清1F加工图", "说明"], "工作表名用库里的名字，不是缓存里的哈希"
    info = [str(c.value) for row in wb["说明"].iter_rows() for c in row if c.value]
    assert "武清1F加工图.dwg" in info[1] and not any("9f8e7d6c" in x for x in info)
    from bll.formats.glass_no_marks import base_of

    nos = {base_of(str(c.value)) for c in wb.worksheets[0]["B"][1:] if c.value}   # 2026-12-07 起记号接「/」
    assert {"立面玻璃1", "栏杆玻璃28", "栏杆玻璃11"} <= nos
    assert not _alias_leftovers(), "按库里名字起名的替身用完就删"


def test_detail_takeoff_twice_in_the_same_second_keeps_both(tmp_path, conn, monkeypatch) -> None:
    """同名的加工图同一秒在对话里转两次：后一份接「_2」，前一份不被盖掉（2026-11-09 复核 takeoff-9）。"""
    import bll.clock as clock

    monkeypatch.setattr(clock, "stamp", lambda: "20261109_120000")
    a = _detail_drawing(tmp_path / "a")
    p1, _s1, f1 = cm.detail_takeoff(conn, [str(a)], ["同名加工图.dwg"])
    p2, _s2, f2 = cm.detail_takeoff(conn, [str(a)], ["同名加工图.dwg"])
    assert p1 and p2 and p1 != p2 and f1 != f2
    assert Path(p2).name == "玻璃尺寸表_同名加工图_20261109_120000_2.xlsx"
    assert [r["src_path"] for r in _files(conn)] == [p1, p2]


def test_detail_takeoff_refuses_anything_that_is_not_a_cad_drawing(tmp_path, conn) -> None:
    dxf = _detail_drawing(tmp_path / "d")
    pdf = _pdf(tmp_path / "合同.pdf")
    path, said, fid = cm.detail_takeoff(conn, [str(dxf), str(pdf)], ["加工图拒收.dxf", "合同拒收.pdf"])
    assert (path, fid) == ("", None)
    assert "「合同拒收.pdf」是" in said and "玻璃尺寸表只读 CAD 图纸" in said
    assert _files(conn) == [] and not _exports_with("拒收")


def test_detail_takeoff_stopped_makes_nothing(tmp_path, conn) -> None:
    out = tmp_path / "不该有.xlsx"
    path, said, fid = cm.detail_takeoff(conn, [str(_detail_drawing(tmp_path / "d"))], ["加工图.dxf"],
                                        out_path=out, should_stop=lambda: True)
    assert (path, fid) == ("", None) and "没有出文件" in said and not out.exists()
    assert _files(conn) == []


def test_convert_file_describes_every_exit(tmp_path, conn) -> None:
    """`convert_file` 的说明里点名这几种出口（模型照它挑 layout；只列三种时「照加工图出表」它根本不知道有这一条）。"""
    from bll.ai import tools

    desc = tools.TOOLS["convert_file"].description
    for key in cm.LAYOUTS:
        assert key in desc, key
    path, said, fid = cm.run("detail_takeoff", conn, [str(_detail_drawing(tmp_path / "d"))], ["分派加工图.dxf"])
    assert path and fid and Path(path).name.startswith("玻璃尺寸表_分派加工图_"), said


# ---------------------------------------------------------------- 分派

def test_run_dispatches_and_refuses_an_unknown_layout(tmp_path, conn) -> None:
    path, said, fid = cm.run("dxf", conn, [str(_pdf(tmp_path / "a.pdf"))], ["a.pdf"])
    assert (path, fid) == ("", None) and "same" in said and "「dxf」" in said
    path, said, fid = cm.run("same", conn, [str(_pdf(tmp_path / "b.pdf"))], ["分派.pdf"])
    assert path and fid and Path(path).name.startswith("分派_照原样_"), said


def test_the_module_text_names_all_four_exits() -> None:
    """说明里不再写「三条」（2026-11-09 第二轮复核：加了「玻璃尺寸表（加工图）」之后 `run` / `product_path` 的说明还写着「三条之一」
    「这三种之一」）：分派与起名那两处点名每一种 layout，模块正文里不剩「三条出口」「三种之一」这类过时的说法。"""
    import ast

    source = Path(cm.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    docs = {node.name: ast.get_docstring(node) or "" for node in tree.body if isinstance(node, ast.FunctionDef)}
    for fn in ("run", "product_path"):
        for key in cm._HANDLERS:                                            # noqa: SLF001
            assert key in docs[fn], (fn, key)
    assert "detail_takeoff" in (ast.get_docstring(tree) or "")
    for stale in ("这三条出口", "那三条出口", "三条之一", "这三种之一", "-- 三条出口"):
        assert stale not in source, stale
