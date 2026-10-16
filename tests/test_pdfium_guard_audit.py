"""pdfium 锁的守门：每一次碰 pypdfium2 都在锁里（2026-10-04 卡顿排查：锁下沉到 bll）。

为什么要守：pypdfium2 / PDFium 不是线程安全的，两个线程同时进去进程直接 abort（0x80000003），
应用自己的日志里一个字都不留——普通电脑上「闪退」的一个真候选。锁的口径见 `bll/pdfium_guard.py`。

两道：
- **运行时**：把 `pypdfium2.raw` 的每个函数换成「调用时这个线程没拿着锁就记一笔」的版本
  （pypdfium2 自己的帮手类在调用时才去 raw 模块上取函数，关闭函数在对象建出来时取，
  所以先换再建，连 finalizer 里的 FPDF_Close* 也逮得到），再走一遍 bll 的公开入口，
  最后 `gc.collect()` 把没关的对象的 finalizer 也逼出来；一笔都不许有。
- **静态**：activity/、bll/、ui/ 里每个 `PdfDocument(` 与 `raw.FPDF*` 调用，要么字面上写在
  `with pdfium_guard.held()` / `try_hold()` 里，要么在只从这种地方调用的函数里——新代码悄悄
  漏掉锁会当场红。
"""

from __future__ import annotations

import ast
import ctypes
import gc
import sys
import threading
import traceback
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests import pdfium_samples as S  # noqa: E402


# ---------------------------------------------------------------- 运行时

@pytest.fixture()
def audit(monkeypatch):
    """换掉 raw 模块上的每个函数；返回「没拿锁的调用」清单。"""
    import pypdfium2.raw as raw

    from bll import pdfium_guard

    bad: list = []
    calls = [0]
    active = [True]

    def wrap(name, fn):
        def checked(*args, **kwargs):
            if active[0]:
                calls[0] += 1
                if not pdfium_guard.LOCK._is_owned():                # noqa: SLF001
                    stack = "".join(traceback.format_stack(limit=7)[:-1])
                    bad.append((name, threading.current_thread().name, stack))
            return fn(*args, **kwargs)

        checked.__name__ = name
        return checked

    # 别的用例（测试自己读产物时）留下没关的对象先收掉：**要在换函数之前**——
    # 文档的关闭函数是关的那一刻才去 raw 模块上取的，换完再收就算到这一条头上
    gc.collect()
    for name in dir(raw):
        fn = getattr(raw, name)
        if isinstance(fn, ctypes._CFuncPtr):                         # noqa: SLF001
            monkeypatch.setattr(raw, name, wrap(name, fn))
    state = {"bad": bad, "calls": calls}
    yield state
    active[0] = False


def _check(state) -> None:
    gc.collect()                       # 没关的对象：finalizer 在这里跑，也要在锁里
    assert state["calls"][0] > 0, "一次 pdfium 都没走到，这条守门是空的"
    if state["bad"]:
        name, thread, stack = state["bad"][0]
        names = sorted({b[0] for b in state["bad"]})
        pytest.fail(f"{len(state['bad'])} 次 pdfium 调用没拿锁：{names}\n第一处（{thread}）：\n{stack}")


@pytest.fixture()
def pdfs(tmp_path):
    return {
        "text": S.text_pdf(tmp_path / "文字版.pdf", pages=3),
        "vector": S.vector_pdf(tmp_path / "图纸.pdf", paths=1500, segs=6),
        "scan": S.scan_pdf(tmp_path / "扫描件.pdf", pages=2),
    }


def test_the_runtime_audit_catches_unguarded_calls_and_finalizers(audit, pdfs):
    """守门自己要灵：锁外开文档要记一笔；锁里开了不关、交给垃圾回收，finalizer 那一下也要记。"""
    import pypdfium2 as pdfium

    from bll import pdfium_guard

    doc = pdfium.PdfDocument(str(pdfs["text"]))           # 锁外开
    with pdfium_guard.held():
        doc.close()
    assert any(b[0].startswith("FPDF_Load") for b in audit["bad"]), audit["bad"]
    audit["bad"].clear()
    with pdfium_guard.held():
        doc = pdfium.PdfDocument(str(pdfs["text"]))
        page = doc[0]
    del page, doc                                          # 不关，交给垃圾回收（锁外）
    gc.collect()
    assert any(b[0].startswith("FPDF_Close") for b in audit["bad"]), audit["bad"]
    audit["bad"].clear()


def test_classify_and_cover_hold_the_lock(audit, pdfs):
    from bll.dwg import pdf_classify

    kinds = {k: pdf_classify.classify_pdf(p).kind for k, p in pdfs.items()}
    assert kinds == {"text": "pdf_text", "vector": "pdf_vector", "scan": "pdf_scan"}
    covers = pdf_classify.image_cover_of_pages(pdfs["scan"], [1, 2])
    assert covers and min(covers.values()) >= 0.8
    assert pdf_classify.can_convert(pdfs["vector"])[0]
    _check(audit)


def test_content_reading_holds_the_lock(audit, pdfs):
    from bll.formats import content

    got = content.read_content(pdfs["text"])
    assert got.ok and "93395.15" in got.text
    scan = content.read_content(pdfs["scan"], allow_direct=False)
    assert scan.images, "扫描页渲成图那条路要真走到"
    png, why = content.first_page_png(pdfs["scan"])
    assert png and not why
    pages, total, why = content._pdf_text_pages(pdfs["text"], 2, max_chars=10)  # noqa: SLF001
    assert total == 3 and pages and not why
    _check(audit)


def test_images_and_rotation_hold_the_lock(audit, pdfs, tmp_path):
    from bll.formats import any_export, pdf_rotate

    path, said = any_export.pdf_to_images(pdfs["text"], dpi=40)
    assert path and Path(path).is_file(), said
    assert pdf_rotate.page_count(pdfs["text"]) == 3
    png, said = pdf_rotate.preview_png(pdfs["scan"], turn=90, max_px=300)
    assert png, said
    out, said = pdf_rotate.rotated_copy(pdfs["text"], 90, out_dir=tmp_path / "rot")
    # 写进去的角度由 test_pdf_rotate_confirm 验；这里只管锁（`current_rotation` 2026-10-04 删了）
    assert Path(out) != pdfs["text"] and Path(out).is_file()
    img, why = any_export.image_for_cad(pdfs["scan"])
    assert img and not why
    _check(audit)


def test_auto_orient_holds_the_lock(audit, pdfs, tmp_path, monkeypatch):
    """AI 收件箱读之前自动摆正（2026-10-14，`bll/formats/auto_orient`）：数字的方向、认扫描页、渲图问方向、逐页写副本。"""
    from bll.formats import auto_orient
    from bll.formats import pdf_excel_scan as scan

    turns, _unsure, total = auto_orient.text_turns(pdfs["text"])
    assert total == 3 and turns == {}
    monkeypatch.setattr(scan, "ask_turn", lambda rgb, should_stop=None: (90, ""))   # 渲图那一步照真的走
    got = auto_orient.upright_pdf(pdfs["scan"], scan_pages=1, out_dir=tmp_path / "rot")
    assert got.turns and Path(got.path).is_file()
    auto_orient.text_turns(pdfs["vector"])
    _check(audit)


def test_pdf_to_same_excel_holds_the_lock(audit, pdfs, tmp_path):
    """PDF 照原样转 Excel（2026-10-13）：逐字取字、走页面对象、取图片位图、整页贴图都在锁里，
    读完的东西关在锁里（文字页、页、位图、文档）。文字版、图纸（线多到整页贴图）、扫描件各转一遍。"""
    from bll.formats import pdf_excel

    for key in ("text", "vector", "scan"):
        path, said = pdf_excel.export_pdf_same_xlsx(pdfs[key])
        assert path and Path(path).is_file(), (key, said)
    # 小图（红章那种）：取图片对象的位图那一段也在锁里
    import io

    from PIL import Image
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    Image.new("RGBA", (120, 120), (220, 30, 30, 200)).save(buf, format="PNG")
    buf.seek(0)
    stamp = tmp_path / "红章.pdf"
    c = canvas.Canvas(str(stamp))
    c.drawString(72, 700, "Seal")
    c.drawImage(ImageReader(buf), 100, 500, width=90, height=90, mask="auto")
    c.showPage()
    c.save()
    path, said = pdf_excel.export_pdf_same_xlsx(stamp)
    assert path, said
    from openpyxl import load_workbook

    assert len(load_workbook(path).active._images) == 1               # noqa: SLF001
    _check(audit)


def test_scan_pages_read_by_the_vision_model_hold_the_lock(audit, pdfs, monkeypatch):
    """扫描页交给视觉模型（2026-10-13 第二版）：读页时量那张图多清楚、几页并着渲图，都在锁里。模型打桩。"""
    from bll.formats import pdf_excel, pdf_excel_scan

    monkeypatch.setattr(pdf_excel_scan, "vision_unready", lambda: "")
    monkeypatch.setattr(pdf_excel_scan, "vision_model_name", lambda: "qwen-vl-test")
    monkeypatch.setattr(pdf_excel_scan, "ask_turn", lambda rgb, should_stop=None: (0, ""))
    asked: list = []

    def read_lines(rgb, boxes, batch, should_stop=None, **_kw):
        asked.append(len(boxes))
        return {k: f"C{k}" for k in range(len(boxes))}, ""

    monkeypatch.setattr(pdf_excel_scan, "read_lines", read_lines)
    path, said = pdf_excel.export_pdf_same_xlsx(pdfs["scan"])
    # 真走了视觉那一路（2026-10-15 起结果那句话不再说「字是视觉模型认的」，改看认字那一步有没有被叫到）
    assert path and asked, said
    _check(audit)


def test_vector_conversion_and_scale_hold_the_lock(audit, pdfs, tmp_path):
    from bll.dwg import pdf_scale, pdf_vector
    from bll.formats.exporters import export_pdf_dxf

    page = pdf_vector.read_page(pdfs["vector"])
    assert page.points > 5000 and not page.error
    path, said, _stats = pdf_vector.pdf_to_dxf(pdfs["vector"], tmp_path / "a.dxf")
    assert path, said
    path, said = export_pdf_dxf(pdfs["vector"], out_path=tmp_path / "b.dxf")
    assert path, said
    pdf_scale.recover_scale(pdfs["vector"])
    _check(audit)


def test_import_side_sniffing_holds_the_lock(audit, pdfs, tmp_path):
    from bll.parsers import registry, scan_material
    from bll.formats.sniff import sniff

    for p in pdfs.values():
        registry.detect_format(p)
        registry.legacy_kind(sniff(p), p)
    assert registry._pdf_page_one_is_a_document(pdfs["vector"]) is False  # noqa: SLF001
    assert scan_material.pdf_page_count(pdfs["scan"]) == 2
    data, why = scan_material.pdf_first_page_image(pdfs["scan"])
    assert data and not why
    data, why = scan_material.read_image_bytes(pdfs["scan"])
    assert data and not why
    _check(audit)


def test_drawing_reads_hold_the_lock(audit, pdfs, tmp_path):
    from bll import drawings
    from bll.check import ai_review, from_files

    got = drawings.open_any_drawing(pdfs["text"], fmt="pdf_text")
    assert got.readable
    got = drawings.open_any_drawing(pdfs["scan"], fmt="pdf_scan", thumbnail_dir=tmp_path / "th")
    assert got.thumbnail_path and Path(got.thumbnail_path).is_file()
    assert from_files._pdf_page_count(pdfs["text"]) == 3                 # noqa: SLF001
    text, total, read = ai_review._pdf_head_text(str(pdfs["text"]), 50)  # noqa: SLF001
    assert text and total == 3
    _check(audit)


def test_drawing_to_images_holds_the_lock(audit, tmp_path):
    ezdxf = pytest.importorskip("ezdxf")
    from bll.dwg import to_pdf

    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    for k in range(10):
        msp.add_line((0, k * 10), (100, k * 10))
    src = tmp_path / "图.dxf"
    doc.saveas(str(src))
    got = to_pdf.render_images(src, tmp_path / "out", dpi=30)
    assert got.ok and got.images, got.note
    _check(audit)


def test_a_worker_thread_and_the_main_thread_both_stay_guarded(audit, pdfs):
    """两个线程同时走公开入口：每一次调用都在锁里（不管哪个线程）。"""
    from bll.dwg import pdf_classify, pdf_vector

    errors = []

    def work():
        try:
            for _ in range(3):
                pdf_vector.read_page(pdfs["vector"])
        except Exception as exc:       # noqa: BLE001
            errors.append(exc)

    t = threading.Thread(target=work, name="后台读图")
    t.start()
    while t.is_alive():
        pdf_classify.classify_pdf(pdfs["text"])
    t.join()
    assert not errors
    _check(audit)


def test_stepwise_rendering_in_a_worker_holds_the_lock(audit, pdfs, tmp_path, monkeypatch):
    """分步渲染（复核第二轮）：开始、每一步继续、收尾、关位图都在锁里，两步之间放手也不漏。

    主线程上不暂停（一口气渲完），所以放在后台线程里跑；预算设 0，每一步都暂停一次。
    """
    from bll import drawings, pdfium_guard
    from bll.formats import any_export, content, pdf_rotate

    monkeypatch.setattr(pdfium_guard, "SECTION_BUDGET_S", 0.0)
    errors = []
    steps = []

    real_breathe = pdfium_guard.breathe

    def counting_breathe(budget=None):
        gave = real_breathe(budget)
        steps.append(gave)
        return gave

    monkeypatch.setattr(pdfium_guard, "breathe", counting_breathe)

    def work():
        try:
            png, why = content.first_page_png(pdfs["vector"])
            assert png and not why, why
            path, said = any_export.pdf_to_images(pdfs["vector"], dpi=60)
            assert path, said
            png, said = pdf_rotate.preview_png(pdfs["vector"], turn=90, max_px=400)
            assert png, said
            assert drawings._make_preview(pdfs["vector"], tmp_path / "th")       # noqa: SLF001
        except Exception as exc:       # noqa: BLE001
            errors.append(exc)

    t = threading.Thread(target=work, name="后台渲染")
    t.start()
    while t.is_alive():
        pdf_rotate.page_count(pdfs["text"])               # 主线程同时进出，逼着两步之间真有人接手
    t.join()
    assert not errors, errors
    assert any(steps), "一步都没暂停过，分步那条路没走到"
    _check(audit)


# ---------------------------------------------------------------- 静态

#: 写在锁外、有理由的。键 = (文件, 所在函数)。
_ALLOWED: dict = {}

_GUARDS = {"held", "try_hold"}


def _is_guard_with(node: ast.AST) -> bool:
    if not isinstance(node, (ast.With, ast.AsyncWith)):
        return False
    for item in node.items:
        call = item.context_expr
        if isinstance(call, ast.Call):
            f = call.func
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
            if name in _GUARDS:
                return True
    return False


#: 这些方法的返回值本身还是 pdfium 的对象（页、文字页、位图、对象迭代器），拿它的名字也要盯着
_PRODUCERS = {"get_textpage", "render", "get_objects", "get_page", "new_page", "init_forms"}


def _aliases(tree: ast.AST) -> dict:
    """一份文件里指着 pypdfium2 的名字（2026-10-04 复核第二轮：别名、子模块、from-import 都要认）。

    - `mod`：pypdfium2 模块本身（`import pypdfium2 [as X]`、`import pypdfium2.raw` 绑的是 pypdfium2）；
    - `raw`：raw 模块（`import pypdfium2.raw as X`、`from pypdfium2 import raw`、`pypdfium2_raw`），
      外加名字就叫 `raw` 的（老写法）；
    - `bound`：从 pypdfium2 任一子模块 from-import 进来的名字（`PdfDocument`、`PdfBitmap`、
      `_parse_renderopts`、`FPDF_GetPageCount`……），调它、调它的方法都算碰 pdfium。
    """
    mod, raw, bound = set(), {"raw"}, set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                top = a.name.split(".")[0]
                if top == "pypdfium2_raw":
                    raw.add(a.asname or "pypdfium2_raw")
                elif top == "pypdfium2":
                    if a.asname is None:
                        mod.add("pypdfium2")
                    elif a.name == "pypdfium2.raw":
                        raw.add(a.asname)
                    elif a.name == "pypdfium2":
                        mod.add(a.asname)
                    # 其余子模块（internal 之类）只有 ctypes 的结构体与小工具，不算
        elif isinstance(node, ast.ImportFrom) and node.module:
            top = node.module.split(".")[0]
            if top not in ("pypdfium2", "pypdfium2_raw"):
                continue
            for a in node.names:
                name = a.asname or a.name
                if a.name == "raw" or top == "pypdfium2_raw" and a.name == "*":
                    raw.add(name)
                else:
                    bound.add(name)
    return {"mod": mod, "raw": raw, "bound": bound}


def _is_pdfium_call(node: ast.AST, al: dict | None = None) -> str:
    """直接碰 pdfium 的调用：开文档、raw.FPDF*、from-import 进来的 pypdfium2 名字。"""
    if not isinstance(node, ast.Call):
        return ""
    al = al or {"mod": set(), "raw": {"raw"}, "bound": set()}
    f = node.func
    if isinstance(f, ast.Attribute) and f.attr == "PdfDocument":
        return "PdfDocument("
    if isinstance(f, ast.Name) and (f.id == "PdfDocument" or f.id in al["bound"]):
        return f"{f.id}("
    if isinstance(f, ast.Attribute):
        base = f.value
        if f.attr.startswith("FPDF"):
            if isinstance(base, ast.Name) and base.id in al["raw"]:
                return f"raw.{f.attr}"
            if (isinstance(base, ast.Attribute) and base.attr == "raw"
                    and isinstance(base.value, ast.Name) and base.value.id in al["mod"]):
                return f"raw.{f.attr}"
        if isinstance(base, ast.Name) and base.id in al["bound"]:
            return f"{base.id}.{f.attr}("
        if (isinstance(base, ast.Name) and base.id in al["mod"] and f.attr.startswith("Pdf")
                and f.attr != "PdfiumError"):
            return f"{base.id}.{f.attr}("
    return ""


def _scan(path: Path) -> list[tuple[str, str, int]]:
    """一份文件里没在锁里的 pdfium 调用：[(所在函数, 调用, 行号)]。

    两类：直接碰 pdfium 的调用（`_is_pdfium_call`），以及**拿着 pdfium 对象的名字**在锁外被用
    （`doc = PdfDocument(...)` / `page = doc[i]` / `tp = page.get_textpage()` 之后的
    `len(doc)`、`doc[i]`、`for x in doc`、`page.render(...)`、`doc.close()` 这类）——
    开在锁里、用在锁外，与开在锁外一样会撞。
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    al = _aliases(tree)
    parents: dict = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node

    def chain(node):
        while node in parents:
            node = parents[node]
            yield node

    def enclosing_func(node):
        for up in chain(node):
            if isinstance(up, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return up
        return None

    funcs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    calls_by_name: dict = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            calls_by_name.setdefault(node.func.id, []).append(node)

    guarded_funcs: set = set()

    def lexically_guarded(node) -> bool:
        for up in chain(node):
            if _is_guard_with(up):
                return True
            if isinstance(up, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return up in guarded_funcs
        return False

    def inside(node, scope) -> bool:
        return scope is None or any(up is scope for up in chain(node))

    # 「只从锁里调用的函数」：在定义它的那一层（嵌套函数 = 外层函数里，模块级 = 整个文件）
    # 每一处调用都在锁里；自己递归调自己的不算（反复推到不再变）
    changed = True
    while changed:
        changed = False
        for fn in funcs:
            if fn in guarded_funcs:
                continue
            scope = enclosing_func(fn)
            sites = [c for c in calls_by_name.get(fn.name, [])
                     if inside(c, scope) and not inside(c, fn)]
            if sites and all(lexically_guarded(c) for c in sites):
                guarded_funcs.add(fn)
                changed = True

    # 拿着 pdfium 对象的名字（按所在函数分，不看先后：宁可多盯）
    handles: dict = {}

    def scope_of(node):
        return enclosing_func(node)

    def produces(value, scope) -> bool:
        if _is_pdfium_call(value, al):
            return True
        names = handles.get(scope, set())
        if isinstance(value, ast.Subscript):
            return isinstance(value.value, ast.Name) and value.value.id in names
        if isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute):
            base = value.func.value
            return (value.func.attr in _PRODUCERS and isinstance(base, ast.Name)
                    and base.id in names)
        return False

    def target_names(t):
        if isinstance(t, ast.Name):
            yield t.id
        elif isinstance(t, (ast.Tuple, ast.List)):
            for e in t.elts:
                yield from target_names(e)

    changed = True
    while changed:
        changed = False
        for node in ast.walk(tree):
            pairs = []
            if isinstance(node, ast.Assign):
                pairs = [(t, node.value) for t in node.targets]
            elif isinstance(node, (ast.AnnAssign, ast.AugAssign)) and node.value is not None:
                pairs = [(node.target, node.value)]
            elif isinstance(node, (ast.For, ast.AsyncFor)):
                it = node.iter
                if (isinstance(it, ast.Name) and it.id in handles.get(scope_of(node), set())) \
                        or produces(it, scope_of(node)):
                    pairs = [(node.target, None)]
            for target, value in pairs:
                scope = scope_of(node)
                if value is not None and not produces(value, scope):
                    continue
                for name in target_names(target):
                    if name not in handles.setdefault(scope, set()):
                        handles[scope].add(name)
                        changed = True

    def is_handle(name_node, at) -> bool:
        if not isinstance(name_node, ast.Name):
            return False
        scope = scope_of(at)
        while True:
            if name_node.id in handles.get(scope, set()):
                return True
            if scope is None:
                return False
            scope = enclosing_func(scope)

    def handle_use(node) -> str:
        if isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Attribute) and is_handle(f.value, node):
                return f"{f.value.id}.{f.attr}("
            if (isinstance(f, ast.Name) and f.id == "len" and len(node.args) == 1
                    and is_handle(node.args[0], node)):
                return f"len({node.args[0].id})"
        if isinstance(node, ast.Subscript) and is_handle(node.value, node):
            return f"{node.value.id}[...]"
        if isinstance(node, (ast.For, ast.AsyncFor)) and is_handle(node.iter, node):
            return f"for ... in {node.iter.id}"
        return ""

    out = []
    for node in ast.walk(tree):
        what = _is_pdfium_call(node, al) or handle_use(node)
        if what and not lexically_guarded(node):
            fn = enclosing_func(node)
            out.append((fn.name if fn else "<module>", what, node.lineno))
    return out


def test_every_pdfium_call_site_is_inside_the_lock():
    bad = []
    seen_allowed = set()
    for top in ("activity", "bll", "ui"):
        for path in sorted((ROOT / top).rglob("*.py")):
            rel = path.relative_to(ROOT).as_posix()
            for func, what, line in _scan(path):
                if (rel, func) in _ALLOWED:
                    seen_allowed.add((rel, func))
                    continue
                bad.append(f"{rel}:{line} {func}() 里的 {what} 没写在 pdfium_guard.held() / try_hold() 里")
    assert not bad, "\n".join(bad)


def test_the_static_guard_catches_an_unguarded_call(tmp_path):
    """守门自己要灵：故意写一个锁外的调用、一个锁里的、一个只从锁里调的帮手。"""
    src = tmp_path / "x.py"
    src.write_text(
        "import pypdfium2 as pdfium\n"
        "import pypdfium2.raw as raw\n"
        "from bll import pdfium_guard\n"
        "def bad(p):\n"
        "    return pdfium.PdfDocument(p)\n"
        "def good(p):\n"
        "    with pdfium_guard.held():\n"
        "        doc = pdfium.PdfDocument(p)\n"
        "        return _helper(doc)\n"
        "def _helper(doc):\n"
        "    return raw.FPDF_GetPageCount(doc)\n"
        "def leaky(doc):\n"
        "    return raw.FPDF_GetPageCount(doc)\n"
        "def caller(doc):\n"
        "    leaky(doc)\n"
        "    with pdfium_guard.held():\n"
        "        leaky(doc)\n",
        encoding="utf-8")
    found = {(f, w) for f, w, _line in _scan(src)}
    assert found == {("bad", "PdfDocument("), ("leaky", "raw.FPDF_GetPageCount")}


def test_the_static_guard_sees_aliases_and_handles_used_outside_the_lock(tmp_path):
    """复核第二轮（2026-10-04）：开在锁里、用在锁外；换了名字的构造器与 raw 模块，原先都扫不出。"""
    src = tmp_path / "y.py"
    src.write_text(
        "import pypdfium2 as pdfium\n"
        "import pypdfium2.raw as pdfium_c\n"
        "from pypdfium2 import PdfDocument as Doc\n"
        "from pypdfium2._helpers.bitmap import PdfBitmap\n"
        "from bll import pdfium_guard\n"
        "def opened_inside_used_outside(p):\n"
        "    with pdfium_guard.held():\n"
        "        doc = pdfium.PdfDocument(p)\n"
        "    n = len(doc)\n"
        "    page = doc[0]\n"
        "    for obj in page.get_objects():\n"
        "        pass\n"
        "    img = page.render(scale=2).to_pil()\n"
        "    doc.close()\n"
        "    return n, img\n"
        "def all_inside(p):\n"
        "    with pdfium_guard.held():\n"
        "        doc = pdfium.PdfDocument(p)\n"
        "        tp = doc[0].get_textpage()\n"
        "        text = tp.get_text_range()\n"
        "        pdfium_guard.close_quietly(tp, doc)\n"
        "    return text, doc is None\n"
        "def aliased(p):\n"
        "    return Doc(p)\n"
        "def raw_alias(doc):\n"
        "    return pdfium_c.FPDF_GetPageCount(doc)\n"
        "def raw_through_module(doc):\n"
        "    return pdfium.raw.FPDF_GetPageCount(doc)\n"
        "def helper_class(w, h):\n"
        "    return PdfBitmap.new_native(w, h, 4)\n"
        "def harmless():\n"
        "    return pdfium_c.IFSDK_PAUSE(version=1), pdfium.PdfiumError\n",
        encoding="utf-8")
    found = {(f, w) for f, w, _line in _scan(src)}
    assert found == {
        ("opened_inside_used_outside", "len(doc)"),
        ("opened_inside_used_outside", "doc[...]"),
        ("opened_inside_used_outside", "page.get_objects("),
        ("opened_inside_used_outside", "page.render("),
        ("opened_inside_used_outside", "doc.close("),
        ("aliased", "Doc("),
        ("raw_alias", "raw.FPDF_GetPageCount"),
        ("raw_through_module", "raw.FPDF_GetPageCount"),
        ("helper_class", "PdfBitmap.new_native("),
    }, found
