"""读 PDF 与图纸有上限、能停下、同一张 DWG 两件活不再撞车（2026-10-04 卡顿排查 W07）。

用户：「双击一个东西以后后台计算量很大，普通电脑会闪退或者卡顿。」查下来读图纸 / PDF 这一侧有几处：
- 矢量图纸 PDF 拖进核对框交给 pdfplumber 逐页抽字（59 页 46 秒、+2GB）——改 pdfium；
- 核对框里任何一个框一变，所有框里的所有文件从头再读一遍——按「路径 + 大小 + 改动时间」记住；
- 按库里一单核对先把图纸全取回全解析，再发现这一单一份单据都没有——空单先说；
- AI 核对给模型看合同 / 任务单正文时把整份 PDF 抽完再截前 1.2 万字——抽够就停；
- 同一张 DWG 两件活同时转，往同一个缓存文件里写（三轮里两轮报「存不到目标位置」）——一个产物一把锁、
  拿到锁再看一眼、同目录临时名 + os.replace；缓存名只按内容；
- 图纸转 PDF / 图片按「停止」没用——停止一路交到转换器进程与排版，停下来不出文件；
- 用户拍板的上限：「自动」那几条路上 DXF 超过 80MB 不解析、图纸 / 附带的 PDF 超过 120 页不读，各说一句；
  合同与任务单 PDF 不受页数上限，人自己点的转换不受限。

这里只用造出来的小文件（不解析 10MB 以上的东西）。
"""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll import drawings  # noqa: E402
from bll.check import from_files  # noqa: E402


@pytest.fixture(autouse=True)
def _fresh_memo():
    from_files.clear_read_memo()
    yield
    from_files.clear_read_memo()


# ---------------------------------------------------------------- 造文件

def _vector_pdf(tmp_path: Path, *, pages: int = 1, name: str = "图纸.pdf") -> Path:
    """一份「矢量图纸」PDF：每页 600 条线（分段数过 pdf_classify 的 500 段门槛）+ 一行图号。"""
    canvas_mod = pytest.importorskip("reportlab.pdfgen.canvas")
    path = tmp_path / name
    c = canvas_mod.Canvas(str(path))
    for n in range(pages):
        for i in range(600):
            x = 20 + (i % 60) * 9
            y = 40 + (i // 60) * 70
            c.line(x, y, x + 6, y + 50)
        c.drawString(72, 800, f"DRAWING NO: BLJG-{201 + n}")
        c.showPage()
    c.save()
    return path


def _text_pdf(tmp_path: Path, pages: list[list[str]], name: str = "t.pdf") -> Path:
    canvas_mod = pytest.importorskip("reportlab.pdfgen.canvas")
    path = tmp_path / name
    c = canvas_mod.Canvas(str(path))
    for lines in pages:
        y = 800
        for line in lines:
            c.drawString(72, y, line)
            y -= 20
        c.showPage()
    c.save()
    return path


def _dxf(tmp_path: Path, name: str = "图.dxf", texts=("图号：BLJG-201",)) -> Path:
    ezdxf = pytest.importorskip("ezdxf")
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    for i in range(50):
        msp.add_line((0, i * 10), (100, i * 10))
    for i, t in enumerate(texts):
        msp.add_text(t, dxfattribs={"height": 5}).set_placement((0, -20 - 10 * i))
    path = tmp_path / name
    doc.saveas(str(path))
    return path


def _no_pdfplumber(monkeypatch) -> None:
    """矢量图纸 PDF 这条路不许再碰 pdfplumber（它在真实图纸上有 46～89 秒的记录）。"""
    import pdfplumber

    def _boom(*_a, **_k):
        raise AssertionError("这条路不该用 pdfplumber")

    monkeypatch.setattr(pdfplumber, "open", _boom)


# ---------------------------------------------------------------- 矢量图纸 PDF

def test_vector_pdf_in_a_check_box_reads_fast_with_pdfium_and_an_honest_note(tmp_path, monkeypatch):
    path = _vector_pdf(tmp_path)
    from bll.formats.sniff import sniff

    assert sniff(path).kind == "pdf_vector"
    _no_pdfplumber(monkeypatch)
    t0 = time.perf_counter()
    box = from_files.read_box([path], label="核对框 1")
    took = time.perf_counter() - t0
    assert took < 1.5, f"一页的矢量图纸 PDF 读了 {took:.2f} 秒"
    assert len(box.files) == 1 and len(box.drawings) == 1
    bf = box.files[0]
    assert bf.fmt == "pdf_vector" and bf.doc_kind == "drawing" and bf.read
    assert "BLJG-201" in box.drawings[0].drawing_nos
    assert "有文字层" in bf.note and "1 页" in bf.note


def test_open_any_drawing_pdf_vector_branch_uses_the_capped_pdfium_text(tmp_path, monkeypatch):
    path = _vector_pdf(tmp_path, pages=3)
    _no_pdfplumber(monkeypatch)
    monkeypatch.setattr(drawings, "_drawing_text_max_pages", lambda: 2)
    out = drawings.open_any_drawing(path, fmt="pdf_vector")
    assert out.fmt == "pdf_vector" and out.readable
    assert out.drawing_nos == ["BLJG-201", "BLJG-202"]     # 第 3 页没读
    assert "共 3 页，只读了前 2 页" in out.note


def test_no_fmt_given_judges_by_content_not_pdfplumber(tmp_path, monkeypatch):
    """按库里一单核对与 AI 核对的读件不给 fmt：先按内容判（pdfium），不走 detect_format。"""
    path = _vector_pdf(tmp_path)
    _no_pdfplumber(monkeypatch)
    out = drawings.open_any_drawing(path)
    assert out.fmt == "pdf_vector" and "BLJG-201" in out.drawing_nos


# ---------------------------------------------------------------- 自动那几条路的上限

def _limits(monkeypatch, **section) -> None:
    import bll.config as cfg_mod

    monkeypatch.setattr(cfg_mod, "load_check_rules", lambda: {"auto_read": dict(section)})


def test_auto_read_limits_have_code_defaults_when_the_yaml_has_no_section(monkeypatch):
    import bll.config as cfg_mod

    monkeypatch.setattr(cfg_mod, "load_check_rules", lambda: {"rules": {}})
    assert drawings.auto_read_limits() == {"max_dxf_mb": 80.0, "max_pdf_pages": 120}
    _limits(monkeypatch, max_dxf_mb="不是数", max_pdf_pages=7)
    assert drawings.auto_read_limits() == {"max_dxf_mb": 80.0, "max_pdf_pages": 7}


def test_drawing_pdf_over_the_page_cap_is_not_read_on_the_automatic_path_only(tmp_path, monkeypatch):
    path = _vector_pdf(tmp_path, pages=3)
    _limits(monkeypatch, max_pdf_pages=2)
    box = from_files.read_box([path], label="核对框 1")
    bf = box.files[0]
    assert not bf.read and box.drawings[0].texts == []
    assert bf.note == "这份 PDF 有 3 页，超过自动读取的上限 2 页，这一次没有读。"
    # 人自己点的（不带 automatic）不受限
    out = drawings.open_any_drawing(path, fmt="pdf_vector")
    assert out.readable and len(out.drawing_nos) == 3


def test_dxf_over_the_size_cap_is_not_parsed_on_the_automatic_path_only(tmp_path, monkeypatch):
    path = _dxf(tmp_path)
    _limits(monkeypatch, max_dxf_mb=0.001)

    import bll.dwg.dxf_reader as dxf_reader

    seen = []
    real = dxf_reader.read_dxf

    def _spy(*a, **k):
        seen.append(a)
        return real(*a, **k)

    monkeypatch.setattr("bll.dwg.service.read_dxf", _spy)
    box = from_files.read_box([path], label="核对框 1")
    bf = box.files[0]
    assert seen == [], "超过上限就不该开始解析"
    assert not bf.read and bf.fmt == "dxf"
    assert "超过自动读取的上限 0.001 MB，这一次没有读。" in bf.note
    assert "设置" not in bf.note and "请" not in bf.note        # 铁律 12：只说结果
    out = drawings.open_any_drawing(path, fmt="dxf")              # 人自己点的：照读
    assert out.readable and "BLJG-201" in out.drawing_nos


def test_contract_and_task_sheet_pdfs_are_not_page_capped(tmp_path, monkeypatch):
    """合同与任务单是核对的正主：页数上限只管图纸 / 附带说明类 PDF。"""
    from schemas.order import TaskLine, TaskSheet

    path = _text_pdf(tmp_path, [["page"]] * 3)
    _limits(monkeypatch, max_pdf_pages=1)
    monkeypatch.setattr("bll.parsers.pdf_contract.is_contract_pdf", lambda p: False)
    sheet = TaskSheet(task_no="T-1", lines=[TaskLine(glass_no="A-1", width_mm=1000,
                                                     height_mm=2000, qty=1)])
    monkeypatch.setattr("bll.parsers.pdf_task_sheet.parse_task_sheets",
                        lambda p: [sheet, sheet, sheet])
    # 页数过了上限时先只看第 1 页：真任务单第 1 页认得出单号（这里的假页认不出，替它说「像」）
    monkeypatch.setattr(from_files, "_first_page_looks_like_task_sheet", lambda p: True)
    box = from_files.read_box([path], label="核对框 1")
    assert len(box.task_sheets) == 3 and box.files[0].doc_kind == "task_sheet"


def test_a_task_sheet_with_zero_lines_is_not_accepted_and_says_why(tmp_path, monkeypatch):
    from schemas.order import TaskSheet

    path = _text_pdf(tmp_path, [["BLJG-301 just some text"]])
    monkeypatch.setattr("bll.parsers.pdf_contract.is_contract_pdf", lambda p: False)
    monkeypatch.setattr("bll.parsers.pdf_task_sheet.parse_task_sheets",
                        lambda p: [TaskSheet(task_no="T-1", lines=[])])
    box = from_files.read_box([path], label="核对框 1")
    assert box.task_sheets == []
    bf = box.files[0]
    assert bf.doc_kind == "drawing"
    assert bf.note.startswith("按生产任务单读出 1 张，但一行明细都没有，不当任务单用；")
    assert "共 0 行明细" not in box.summary_text()


def test_a_dwg_in_a_check_box_is_handed_over_as_dwg_not_dxf(tmp_path, monkeypatch):
    """原先 DWG 一律当 DXF 交，读 DXF 那一侧当场拒——框里的 DWG 一份都读不出来。"""
    dwg = tmp_path / "图.dwg"
    dwg.write_bytes(b"AC1032" + b"\x00" * 200)
    got = {}

    def _fake_open(path, **kw):
        got.update(kw)
        return drawings.AnyDrawing(path=str(path), fmt=kw.get("fmt", ""), note="假的")

    monkeypatch.setattr(drawings, "open_any_drawing", _fake_open)
    from_files.read_box([dwg], label="核对框 1")
    assert got["fmt"] == "dwg" and got["automatic"] is True
    # 2026-11-04 起一次读全（`full`，图上的玻璃参与逐片比对）；认图上描出来的尺寸（`read_dims`）只给矢量图纸 PDF
    assert got["full"] is True and got["read_dims"] is False
    assert set(got) <= {"fmt", "automatic", "should_stop", "full", "read_dims"}   # 停止键另有用例（test_drawing_review_fixes）


# ---------------------------------------------------------------- 读取备忘

def test_the_check_memo_rereads_a_file_only_after_it_changes(tmp_path, monkeypatch):
    path = tmp_path / "记录.txt"
    path.write_text("第一行\n第二行\n", encoding="utf-8")
    calls = []
    real = from_files.read_into

    def _count(box, p):
        calls.append(str(p))
        return real(box, p)

    monkeypatch.setattr(from_files, "read_into", _count)
    a = from_files.read_box([path], label="核对框 1")
    b = from_files.read_box([path], label="核对框 1")
    assert len(calls) == 1, "文件没动过，第二趟不该再读"
    assert [f.note for f in a.files] == [f.note for f in b.files]
    assert b.documents and b.documents[0].text == "第一行\n第二行\n"
    # 拿到的是自己那一份：改这一趟的东西不会改到备忘里（AI 核对会改 BoxFile）
    b.files[0].note = "被改了"
    c = from_files.read_box([path], label="核对框 1")
    assert c.files[0].note != "被改了" and len(calls) == 1
    # 原地改过（改动时间变了）就重读
    path.write_text("第一行\n改了\n", encoding="utf-8")
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    d = from_files.read_box([path], label="核对框 1")
    assert len(calls) == 2 and "改了" in d.documents[0].text
    from_files.clear_read_memo()
    from_files.read_box([path], label="核对框 1")
    assert len(calls) == 3


def test_the_memo_does_not_keep_a_failed_visual_read(tmp_path, monkeypatch):
    """模型这次不可用，下次可能就可用了：没读出来的扫描件 / 图片不记。"""
    from PIL import Image

    img = tmp_path / "照片.png"
    Image.new("RGB", (40, 30), "white").save(str(img))
    calls = []
    monkeypatch.setattr(from_files, "_transcribe",
                        lambda p: (calls.append(1), ("", "", "模型这次不可用"))[1])
    from_files.read_box([img], label="核对框 1")
    from_files.read_box([img], label="核对框 1")
    assert len(calls) == 2


# ---------------------------------------------------------------- AI 核对的读件

def test_ai_view_reuses_drawing_text_and_reads_only_the_head_of_other_pdfs(tmp_path, monkeypatch):
    from bll.check import ai_review
    from bll.formats import content

    drawing_pdf = _vector_pdf(tmp_path, name="图纸.pdf")
    long_pdf = _text_pdf(tmp_path, [[f"line {p}-{i} " + "x" * 60 for i in range(30)]
                                    for p in range(40)], name="合同.pdf")
    box = from_files.read_box([drawing_pdf], label="核对框 1")
    box.files.append(from_files.BoxFile(path=str(long_pdf), fmt="pdf_text",
                                        doc_kind="contract", read=True, note="合同"))
    pages_read = []
    real = content._pdf_text_pages

    def _spy(p, max_pages, max_chars=0):
        out = real(p, max_pages, max_chars)
        pages_read.append((Path(p).name, len(out[0])))
        return out

    monkeypatch.setattr(content, "_pdf_text_pages", _spy)
    monkeypatch.setattr(drawings, "open_any_drawing",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("不该再开一遍")))
    views = ai_review.render_boxes([box], cfg={"ai_review": {"max_chars_per_file": 2000}})
    assert [v.name for v in views] == ["图纸.pdf", "合同.pdf"]
    assert "BLJG-201" in views[0].text                  # 框里读过的直接用
    assert len(views[1].text) == 2000
    assert pages_read and pages_read[0][0] == "合同.pdf" and pages_read[0][1] < 40
    assert "共 40 页" in views[1].note


# ---------------------------------------------------------------- 按库里一单核对

def test_from_db_returns_early_for_an_empty_order_without_touching_drawings(tmp_path, monkeypatch):
    from bll.check import from_db
    from bll.store import db

    conn = db.connect(str(tmp_path / "erpf.db"))
    try:
        conn.execute("INSERT INTO orders(customer) VALUES('空单')")
        oid = conn.execute("SELECT id FROM orders").fetchone()[0]
        conn.commit()
        monkeypatch.setattr(from_db, "load_drawings",
                            lambda *a, **k: (_ for _ in ()).throw(AssertionError("空单不该取图纸")))
        run_id, said = from_db.run_check_from_db(conn, oid)
        assert run_id is None and "一份单据都没有" in said
    finally:
        conn.close()


def test_load_drawings_reads_with_the_automatic_caps(tmp_path, monkeypatch):
    from bll.check import from_db
    from bll.store import blobs, db

    pdf = _vector_pdf(tmp_path, pages=3)
    conn = db.connect(str(tmp_path / "erpf.db"))
    try:
        conn.execute("INSERT INTO orders(customer) VALUES('X')")
        oid = conn.execute("SELECT id FROM orders").fetchone()[0]
        conn.execute("INSERT INTO files(order_id, src_path, kind, doc_kind) VALUES(?,?,?,?)",
                     (oid, str(pdf), "pdf", "drawing"))
        conn.commit()
        monkeypatch.setattr(blobs, "materialize", lambda c, row, **kw: (str(pdf), ""))
        _limits(monkeypatch, max_pdf_pages=2)
        _no_pdfplumber(monkeypatch)
        got, unreadable = from_db.load_drawings(conn, oid)
        assert len(got) == 1 and unreadable == 1
        assert got[0].fmt == "pdf_vector" and "超过自动读取的上限 2 页" in got[0].note
    finally:
        conn.close()


# ---------------------------------------------------------------- DWG 缓存

class _SlowChannel:
    name = "fake"
    label = "假的转换器"

    def __init__(self, delay: float = 0.3) -> None:
        self.calls = 0
        self.delay = delay
        self._lock = threading.Lock()

    def available(self):
        return True, ""

    def require(self):
        return None

    def dwg_to_dxf(self, src, out):
        with self._lock:
            self.calls += 1
        time.sleep(self.delay)
        tmp = Path(out).with_name(Path(out).name + ".w")
        tmp.write_text("  0\nSECTION\n  0\nENDSEC\n  0\nEOF\n", encoding="utf-8")
        os.replace(str(tmp), str(out))
        return out


def test_two_concurrent_conversions_of_one_dwg_both_succeed_and_convert_once(tmp_path, monkeypatch):
    import bll.dwg.service as svc

    src = tmp_path / "图.dwg"
    src.write_bytes(b"AC1032" + b"\x00" * 100)
    ch = _SlowChannel()
    monkeypatch.setattr(svc, "get_channel", lambda cfg=None: ch)
    monkeypatch.setattr(svc, "_cache_root", lambda: tmp_path / "cache")
    results, errors = [], []

    def job():
        try:
            results.append(svc.convert_dwg_to_dxf(src))
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=job) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert errors == [] and len(results) == 3 and len(set(results)) == 1
    assert ch.calls == 1, "第二、三件拿到锁之后应该看到已经转好了"
    assert svc.dxf_complete(results[0])


def test_cache_is_keyed_by_content_and_old_named_files_are_still_used(tmp_path, monkeypatch):
    import bll.dwg.service as svc

    a = tmp_path / "甲.dwg"
    b = tmp_path / "乙（改了名）.dwg"
    a.write_bytes(b"AC1032" + b"\x07" * 100)
    b.write_bytes(a.read_bytes())
    ch = _SlowChannel(delay=0)
    monkeypatch.setattr(svc, "get_channel", lambda cfg=None: ch)
    monkeypatch.setattr(svc, "_cache_root", lambda: tmp_path / "cache")
    first = svc.convert_dwg_to_dxf(a)
    second = svc.convert_dwg_to_dxf(b)
    assert first == second and ch.calls == 1
    assert first.name == f"{svc._file_key(a)}.dxf"
    # 老版本留下的「文件名_指纹.dxf」：完整的照样认，不再转
    c = tmp_path / "丙.dwg"
    c.write_bytes(b"AC1032" + b"\x08" * 100)
    legacy = tmp_path / "cache" / "dxf" / f"丙_{svc._file_key(c)}.dxf"
    legacy.write_text("  0\nSECTION\n  0\nENDSEC\n  0\nEOF\n", encoding="utf-8")
    assert svc.convert_dwg_to_dxf(c) == legacy and ch.calls == 1


def test_deliver_replaces_the_target_atomically_and_leaves_no_temp(tmp_path):
    from bll.dwg.channels import OdaChannel

    work = tmp_path / "临时"
    work.mkdir()
    produced = work / "out.dxf"
    produced.write_text("新的", encoding="utf-8")
    target = tmp_path / "缓存" / "abc.dxf"
    target.parent.mkdir()
    target.write_text("旧的", encoding="utf-8")
    OdaChannel._deliver(produced, target)
    assert target.read_text(encoding="utf-8") == "新的"
    assert [p.name for p in target.parent.iterdir()] == ["abc.dxf"]


def test_the_converter_process_is_killed_when_stop_is_pressed(tmp_path):
    from bll.dwg.channels import DwgStopped, OdaChannel

    pressed = {"at": time.monotonic() + 0.4}
    t0 = time.monotonic()
    with pytest.raises(DwgStopped) as ei:
        OdaChannel()._run([sys.executable, "-c", "import time; time.sleep(30)"], 60.0,
                          tmp_path / "x.dwg", should_stop=lambda: time.monotonic() > pressed["at"])
    assert time.monotonic() - t0 < 10
    assert str(ei.value) == "已停下，这一次没有转。"


def test_content_read_drawing_does_not_convert_again_after_a_failure(tmp_path, monkeypatch):
    import bll.dwg.service as svc
    from bll.dwg.channels import DwgChannelError
    from bll.formats.content import read_content

    dwg = tmp_path / "图.dwg"
    dwg.write_bytes(b"AC1032" + b"\x00" * 200)
    calls = []

    def _fail(*a, **k):
        calls.append(1)
        raise DwgChannelError("转换器没能转出结果：图.dwg。")

    monkeypatch.setattr(svc, "convert_dwg_to_dxf", _fail)
    monkeypatch.setattr(svc, "channel_status", lambda: {"ok": True})
    got = read_content(dwg)
    assert calls == [1], "转换刚失败过，不许再转一遍"
    assert not got.ok
    assert "转成 DXF 那一步没成" in got.note and "不是通道没配" in got.note
    assert any("转换器没能转出结果" in f for f in got.flags)


# ---------------------------------------------------------------- 图纸转 PDF / 图片能停

def _big_dxf(tmp_path: Path, n: int = 3000) -> Path:
    ezdxf = pytest.importorskip("ezdxf")
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    for i in range(n):
        msp.add_line((i, 0), (i, 10))
    path = tmp_path / "大.dxf"
    doc.saveas(str(path))
    return path


def test_render_pdf_stops_inside_the_recording_and_writes_no_file(tmp_path):
    from bll.dwg import to_pdf

    src = _big_dxf(tmp_path)
    asked = {"n": 0}

    def should_stop():
        asked["n"] += 1
        return asked["n"] > 2          # 读完图、第 1 页之前都放行，录到一半按下

    target = tmp_path / "出" / "图.pdf"
    got = to_pdf.render_pdf(src, target, mode="whole", should_stop=should_stop)
    assert got.stopped and not got.ok and got.path == ""
    assert got.note == to_pdf.STOPPED_NOTE
    assert not target.exists()
    assert asked["n"] == 3, "录制途中就该停下（记录器里看了停止键）"


def test_render_pdf_stops_between_pages_and_reports_page_progress(tmp_path, monkeypatch):
    from bll.dwg import to_pdf

    src = _dxf(tmp_path)
    pages = [("第 1 张", None, None), ("第 2 张", None, None), ("第 3 张", None, None)]

    def _pages_of(doc, p, mode):
        return "sheet", [(t, doc.modelspace(), r) for t, _s, r in pages]

    monkeypatch.setattr(to_pdf, "_pages_of", _pages_of)
    said: list[str] = []
    target = tmp_path / "图.pdf"
    got = to_pdf.render_pdf(src, target, should_stop=lambda: any("第 2 / 3" in s for s in said),
                            progress=said.append)
    assert got.stopped and not target.exists()
    assert said[0] == "正在读图……" and "正在排版：第 1 / 3 页……" in said
    # 不按停止：照常三页，进度逐页报
    said.clear()
    ok = to_pdf.render_pdf(src, target, progress=said.append)
    assert ok.ok and ok.pages == 3 and target.is_file()
    assert [s for s in said if s.startswith("正在排版")] == [
        "正在排版：第 1 / 3 页……", "正在排版：第 2 / 3 页……", "正在排版：第 3 / 3 页……"]


def test_export_drawing_pdf_and_images_pass_stop_through(tmp_path):
    from bll.formats import any_export

    src = _dxf(tmp_path)
    path, said = any_export.export_drawing_pdf(src, should_stop=lambda: True)
    assert path == "" and said == "已停下，这一次没有出文件。"
    path, said = any_export.export_drawing_images(src, should_stop=lambda: True)
    assert path == "" and said == "已停下，这一次没有出文件。"
    msgs: list[str] = []
    path, said = any_export.export_drawing_pdf(src, progress=msgs.append)
    assert path and Path(path).is_file()
    assert not any("一两分钟" in m for m in msgs)


def test_chat_convert_file_hands_its_stop_to_the_drawing_exporters():
    src = (ROOT / "bll" / "ai" / "file_tools.py").read_text(encoding="utf-8")
    assert "export_drawing_pdf(paths[0], conn=conn, out_path=out_path,\n" \
           "                                                   should_stop=stop)" in src
    assert "export_drawing_images(paths[0], conn=conn, should_stop=should_stop)" in src
    assert "pdf_to_images(paths[0], conn=conn, should_stop=should_stop)" in src
