"""pdfium 锁：两个线程一起碰 PDF 不崩、界面线程不被攥长（2026-10-04 卡顿排查：锁下沉到 bll）。

- **不崩**在子进程里跑：没锁的时候进程是直接 abort（0x80000003）的，放在 pytest 自己的进程里
  一回归就把整套测试带走、还看不出是哪一条。子进程退出码 0 才算过。
  复核当天的探针：后台线程转稠密图纸、主线程同时 `classify_pdf` / 找比例，没锁时一两次就崩。
  这个子进程拿掉锁（`held` 换成空的）实测 4 次崩 3 次（访问违例 / 堆损坏），带锁 6 次 0 次。
- **不攥长**：后台线程逐点读一页稠密图纸时，主线程每一次 `held()` 等的时间有上限
  （量出来的数写在 `_MAX_WAIT_S` 旁边）。界面线程（对话页放文件判档、核对框、方向预览）
  就是在这一步上等的。
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests import pdfium_samples as S  # noqa: E402

#: 主线程在 `held()` 上最多等这么久（秒）。2026-10-04 这台开发机量的：一段最长 0.11 秒上下
#: （开一页稠密图纸的原子操作 0.09 秒 + 一个 `SECTION_BUDGET_S`），主线程实际最长等 0.1 秒左右；
#: 留出慢机器与 CI 的余量。第一轮整理页整段拿锁时，这个数是整次转换的 7～10 秒。
_MAX_WAIT_S = 0.6

_CHILD = textwrap.dedent('''
    import faulthandler, sys, threading, time
    faulthandler.enable()
    sys.path.insert(0, sys.argv[1])
    sys.setswitchinterval(0.0005)            # 多切几次线程，撞得更勤
    from pathlib import Path
    dense, light, scan, out = (Path(a) for a in sys.argv[2:6])
    seconds = float(sys.argv[6])
    from bll.dwg import pdf_classify, pdf_scale, pdf_vector
    from bll.formats import content, pdf_rotate
    from bll.formats.sniff import sniff
    from bll.parsers import registry

    stop = threading.Event()
    rounds = [0]
    errors = []

    def worker():
        try:
            k = 0
            while not stop.is_set():
                page = pdf_vector.read_page(dense)
                assert page.points > 0, page.error
                if k % 3 == 0:
                    path, said, _ = pdf_vector.pdf_to_dxf(light, out / f"w{k}.dxf")
                    assert path, said
                content.first_page_png(scan)
                rounds[0] += 1
                k += 1
        except Exception as exc:
            errors.append(repr(exc))

    def opener():                            # 第二个后台线程：只管开、判、关
        try:
            while not stop.is_set():
                pdf_classify.classify_pdf(scan)
                pdf_rotate.page_count(dense)
        except Exception as exc:
            errors.append(repr(exc))

    t = threading.Thread(target=worker)
    t.start()
    t2 = threading.Thread(target=opener)
    t2.start()
    end = time.monotonic() + seconds
    loops = 0
    while time.monotonic() < end or rounds[0] < 2:
        pdf_classify.classify_pdf(light)
        registry.legacy_kind(sniff(dense), dense)
        pdf_rotate.preview_png(scan, turn=90, max_px=300)
        content._pdf_text_pages(light, 1)
        pdf_scale.recover_scale(light)
        loops += 1
        if time.monotonic() > end + 30:
            break
    stop.set()
    t.join()
    t2.join()
    print("rounds", rounds[0], "loops", loops, "errors", errors, flush=True)
    sys.exit(1 if errors else 0)
''')


def test_two_threads_in_pdfium_do_not_kill_the_process(tmp_path):
    dense = S.vector_pdf(tmp_path / "稠密.pdf", paths=20000, segs=10)
    light = S.vector_pdf(tmp_path / "轻.pdf", paths=1500, segs=6)
    scan = S.scan_pdf(tmp_path / "扫描.pdf")
    child = tmp_path / "child.py"
    child.write_text(_CHILD, encoding="utf-8")
    env = dict(os.environ)
    env.pop("QT_QPA_PLATFORM", None)
    t0 = time.monotonic()
    proc = subprocess.run([sys.executable, str(child), str(ROOT), str(dense), str(light), str(scan),
                           str(tmp_path), "4"],
                          capture_output=True, timeout=120, env=env, cwd=str(tmp_path))
    out = proc.stdout.decode("utf-8", "replace") + proc.stderr.decode("utf-8", "replace")
    assert proc.returncode == 0, f"子进程退出码 {proc.returncode}（3 = pdfium 两个线程撞上 abort）：\n{out[-3000:]}"
    assert "rounds" in out and time.monotonic() - t0 < 120


def test_the_gui_thread_waits_at_most_one_short_section(tmp_path):
    from bll import pdfium_guard
    from bll.dwg import pdf_classify, pdf_vector

    dense = S.vector_pdf(tmp_path / "稠密.pdf", paths=40000, segs=10)
    light = S.text_pdf(tmp_path / "文字.pdf", pages=1)
    done = threading.Event()
    got = {}

    def worker():
        try:
            got["page"] = pdf_vector.read_page(dense)
        finally:
            done.set()

    t = threading.Thread(target=worker)
    t.start()
    time.sleep(0.05)
    waits = []
    overlapped = 0
    while not done.is_set():
        a = time.perf_counter()
        with pdfium_guard.held():
            waits.append(time.perf_counter() - a)
        pdf_classify.classify_pdf(light)
        overlapped += not done.is_set()
        time.sleep(0.005)
    t.join()
    assert got["page"].points > 300_000 and not got["page"].error
    assert overlapped >= 3, "后台那一页读得太快，没量到"
    assert max(waits) < _MAX_WAIT_S, f"界面线程最长等了 {max(waits):.3f} 秒"


def _in_thread(fn):
    """在一个后台线程里跑 `fn`，把它的异常带回来（breathe 在主线程上是不让的）。"""
    box = {}

    def run():
        try:
            box["value"] = fn()
        except BaseException as exc:          # noqa: BLE001 - 原样带回主线程再抛
            box["error"] = exc

    t = threading.Thread(target=run)
    t.start()
    t.join(30)
    assert not t.is_alive(), "后台线程卡住了"
    if "error" in box:
        raise box["error"]
    return box.get("value")


def test_breathe_hands_over_to_a_waiter_and_keeps_nesting():
    """`breathe()` 攥够一段就放手、有人等就让他先进；嵌套拿着的几层原样拿回。"""
    from bll import pdfium_guard

    entered = threading.Event()
    order = []

    def waiter():
        entered.set()
        with pdfium_guard.held():
            order.append("waiter")

    def breather():
        with pdfium_guard.held():
            with pdfium_guard.held():
                t = threading.Thread(target=waiter)
                t.start()
                entered.wait(5)
                time.sleep(0.05)                          # 让它真的在 held() 上等着
                assert not pdfium_guard.breathe(budget=10.0), "后台线程互相等时没攥够不放"
                assert pdfium_guard.breathe(budget=0.0)
                order.append("me")
                assert pdfium_guard.LOCK._is_owned()     # noqa: SLF001
            assert pdfium_guard.LOCK._is_owned(), "外层那一层还拿着"  # noqa: SLF001
        t.join(5)

    _in_thread(breather)
    assert order == ["waiter", "me"]
    assert not _in_thread(lambda: pdfium_guard.breathe(budget=0.0)), "没拿锁时什么都不做"


# ------------------------------------------------ 复核第二轮（2026-10-04）逐条锁定

def test_breathe_never_yields_on_the_gui_thread_or_inside_try_hold():
    """界面线程自己的段、`try_hold()` 拿到的段不让：让出去自己反倒要等后台整整一段
    （复核实测：try_hold 里判稠密图纸让了两次，0.2 秒拖成 3.2 秒）。"""
    from bll import pdfium_guard

    assert threading.current_thread() is threading.main_thread()
    with pdfium_guard.held():
        assert not pdfium_guard.breathe(budget=0.0), "主线程上不让"

    def soft():
        with pdfium_guard.try_hold() as ok:
            assert ok
            with pdfium_guard.held():                     # try_hold 里面再拿一层也算同一段
                return pdfium_guard.breathe(budget=0.0)

    assert _in_thread(soft) is False, "try_hold 拿到的段不让"

    def hard():
        with pdfium_guard.held():
            return pdfium_guard.breathe(budget=0.0)

    assert _in_thread(hard) is True, "后台线程 held() 的段照常让"


def test_a_waiting_gui_thread_gets_in_after_a_short_slice_not_a_full_budget():
    """主线程在 held() 上等时，后台攥满 `URGENT_SLICE_S` 就让，不等满 `SECTION_BUDGET_S`。
    复核实测：按 80 毫秒才让时，核对框展开 20 份 PDF 的文件夹要拿 25 次锁、白等两秒。"""
    from bll import pdfium_guard

    stop = threading.Event()

    def spinner():                                        # 一段长循环，每一小步 breathe 一下
        while not stop.is_set():
            with pdfium_guard.held():
                end = time.perf_counter() + 1.0
                while time.perf_counter() < end and not stop.is_set():
                    pdfium_guard.breathe()
                    time.sleep(0.0005)

    t = threading.Thread(target=spinner)
    t.start()
    try:
        time.sleep(0.05)
        waits = []
        for _ in range(15):
            a = time.perf_counter()
            with pdfium_guard.held():
                waits.append(time.perf_counter() - a)
            time.sleep(0.01)
    finally:
        stop.set()
        t.join(5)
    waits.sort()
    # 量的：中位数 6 毫秒上下（5 毫秒的让 + 一次 sleep）；按旧规矩是 80 毫秒起
    assert waits[len(waits) // 2] < pdfium_guard.SECTION_BUDGET_S / 2, waits


def test_try_hold_with_a_timeout_gets_in_between_a_workers_sections(tmp_path):
    """整理页挪后的判档用 `try_hold(GUI_TRY_S)`：后台逐页 / 逐点读的时候也拿得到。
    复核实测：一点不等的 try_hold 在 read_page 循环期间 20 次 0 次拿到。"""
    from bll import pdfium_guard
    from bll.dwg import pdf_vector

    dense = S.vector_pdf(tmp_path / "稠密.pdf", paths=20000, segs=10)
    stop = threading.Event()

    def worker():
        while not stop.is_set():
            pdf_vector.read_page(dense)

    t = threading.Thread(target=worker)
    t.start()
    try:
        time.sleep(0.2)
        got = 0
        for _ in range(10):
            a = time.perf_counter()
            with pdfium_guard.try_hold(pdfium_guard.GUI_TRY_S) as ok:
                got += bool(ok)
            assert time.perf_counter() - a < pdfium_guard.GUI_TRY_S + 0.25, "等得比说好的久"
            time.sleep(0.05)
    finally:
        stop.set()
        t.join(60)
    assert got >= 7, f"10 次只拿到 {got} 次"


def _a0_dense(path: Path, paths: int = 20000) -> Path:
    """一页 A0 横版的稠密矢量图（复核用的那种大幅面图纸）。"""
    import random

    from reportlab.pdfgen import canvas

    rnd = random.Random(3)
    c = canvas.Canvas(str(path), pagesize=(3370.0, 2384.0))
    c.setLineWidth(0.3)
    for _ in range(paths):
        p = c.beginPath()
        x, y = rnd.uniform(20, 3350), rnd.uniform(20, 2360)
        p.moveTo(x, y)
        for _k in range(8):
            x += rnd.uniform(-30, 30)
            y += rnd.uniform(-30, 30)
            p.lineTo(x, y)
        c.drawPath(p, stroke=1, fill=rnd.random() < 0.1)
    c.save()
    return path


def test_render_pil_is_pixel_identical_to_page_render(tmp_path):
    """分步渲染与 `page.render` 是同一个渲染器：倍数、旋转各几种，逐字节相同。"""
    import pypdfium2 as pdfium

    from bll import pdfium_guard

    files = [S.vector_pdf(tmp_path / "图.pdf", paths=4000, segs=8),
             S.scan_pdf(tmp_path / "扫描.pdf"), S.text_pdf(tmp_path / "文字.pdf", pages=1)]
    variants = [{"scale": 1}, {"scale": 200 / 72}, {"scale": 0.5, "rotation": 90},
                {"scale": 1.3, "rotation": 270}, {"scale": 1, "rotation": 180}]

    def compare():
        for f in files:
            with pdfium_guard.held():
                doc = pdfium.PdfDocument(str(f))
            try:
                with pdfium_guard.held():
                    page = doc[0]
                for kw in variants:
                    with pdfium_guard.held():
                        bitmap = page.render(**kw)
                        try:
                            want = bitmap.to_pil().copy()
                        finally:
                            pdfium_guard.close_quietly(bitmap)
                    pdfium_guard.SECTION_BUDGET_S, old = 0.0, pdfium_guard.SECTION_BUDGET_S
                    try:                                  # 预算设 0：每一步都暂停一次，最难的那种
                        got = pdfium_guard.render_pil(page, **kw)
                    finally:
                        pdfium_guard.SECTION_BUDGET_S = old
                    assert (got.mode, got.size) == (want.mode, want.size), (f.name, kw)
                    assert got.tobytes() == want.tobytes(), (f.name, kw)
            finally:
                with pdfium_guard.held():
                    pdfium_guard.close_quietly(doc)

    _in_thread(compare)                                   # 在后台线程里才真的分步


def test_rendering_a_large_dense_page_is_split_into_short_sections(tmp_path):
    """大幅面稠密图纸渲一页：后台线程分步渲，每一段都短，主线程等的也短。
    复核实测（A0、54 万顶点）：原先一口气 2.7～3.1 秒，主线程放文件判档跟着等 3.1 秒。"""
    from bll import pdfium_guard
    from bll.formats import content

    a0 = _a0_dense(tmp_path / "A0.pdf")
    rec = []
    done = threading.Event()
    got = {}

    def worker():
        try:
            got["png"] = content.first_page_png(a0)
        finally:
            done.set()

    old = pdfium_guard._record                            # noqa: SLF001
    pdfium_guard._record = rec                            # noqa: SLF001
    t0 = time.perf_counter()
    t = threading.Thread(target=worker)
    t.start()
    waits = []
    try:
        time.sleep(0.05)
        while not done.is_set():
            a = time.perf_counter()
            with pdfium_guard.held():
                waits.append(time.perf_counter() - a)
            time.sleep(0.02)
        t.join(60)
    finally:
        pdfium_guard._record = old                        # noqa: SLF001
    total = time.perf_counter() - t0
    data, said = got["png"]
    assert data.startswith(b"\x89PNG") and not said
    assert total > 0.5, f"这一页渲得太快（{total:.2f} 秒），量不出分段"
    # 量的（这台开发机）：一共 1.4 秒上下，最长一段 0.1 秒（开一页那个原子操作），主线程最长等 0.1 秒
    assert len(rec) >= 5 and max(rec) < _MAX_WAIT_S, (len(rec), max(rec))
    assert waits and max(waits) < _MAX_WAIT_S, f"主线程最长等了 {max(waits):.3f} 秒"
