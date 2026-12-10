"""pdfium 全进程一把锁（2026-10-04 卡顿排查 S-format 复核）。

定位：pypdfium2 / PDFium 不是线程安全的（库里与本仓都没有锁）。两个线程同时开、关、读 PDF，
进程直接 abort（0x80000003），应用自己的日志里一个字都不留——复核用探针实测过：一个线程
`export_pdf_dxf` 转稠密图纸，主线程同时 `classify_pdf`（落文件时判档就是这一句），两次跑崩两次。

为什么现在才冒出来：整理页转 DXF 那五条与找比例 2026-10-04 挪进后台线程之前，转换占着界面线程，
界面线程上的判档根本插不进去；挪走之后这扇窗从 0 秒变成整次转换的 7～10 秒。

口径（拍板记录，2026-10-04 第二轮：锁下沉到 bll 每个调 pdfium 的地方）：
- 一把 `threading.RLock`，可重入：同一线程里外层拿了、里层再拿不会自锁。
- **谁拿**：app 代码里每一次碰 pypdfium2 都在 `held()` 里——开文档、取页、抽字、数对象、
  逐个 `raw.FPDF*`、渲染、存盘，**连关也算**。拿锁的是 bll 里直接调 pdfium 的那几处
  （`dwg/pdf_classify`、`dwg/pdf_vector`、`dwg/to_pdf`、`formats/content`、`formats/any_export`、
  `formats/pdf_rotate`、`parsers/registry`、`parsers/scan_material`、`drawings`），
  调用方（整理页、对话放文件、核对框、收件箱、导入）**不必也不该**在外面再包一层：
  外层整段拿着就是把锁攥上好几秒（第一轮整理页转 DXF 就是整次 7～10 秒拿着）。
  `bll/knowledge/doc_import` 是另一个会话的地盘，那一处的改法写在交接里。
- **每一段要短**：界面线程（对话页放文件判档、核对框展开文件夹、方向预览窗）会在 `held()`
  上等，所以一段攥着不放的时间就是界面可能卡住的上限。长活按页 / 按一批对象分段：
  按页的循环每页一段；一页里几十万个对象的（`pdf_vector.read_page` 稠密图纸 7～10 秒）
  在循环里调 `breathe()`——攥够 `SECTION_BUDGET_S` 就整把放一下、有人在等就让他先进，
  再接着拿。渲一页走 `render_pil()` 的分步渲染，两步之间同样 `breathe()`（复核实测：
  A0 大幅面稠密图纸一口气渲要 2.7～3.1 秒，界面线程就得等这么久）。剩下放不开的单个原子
  操作只有开一页，实测稠密图纸那一页 0.1 秒上下。
- **有界面线程在等就早点让**（复核第二轮）：主线程在 `held()` 上等、或 `try_hold(timeout)`
  在等时，后台线程攥满 `URGENT_SLICE_S`（5 毫秒）就让；两个后台线程互相等时仍按
  `SECTION_BUDGET_S` 轮流。**界面线程自己的段、`try_hold()` 拿到的段永远不让**：那一段本来
  就短，做到一半让给后台，自己反倒要等后台整整一段。
- **一段里只做 pdfium 的事**：不发 Qt 信号、不调 progress / should_stop 回调、不拿别的锁
  （DWG 的逐文件锁、数据库）、不做 pdfium 以外的读写（PNG 编码、写文件放到段外）。
  停不停、报进度，都在两段之间做。
- **当场显式关**：`doc.close()`（连带关它名下的页与文字页）放在 `held()` 里的 try/finally；
  交给垃圾回收的对象，关闭函数（weakref finalizer 里的 FPDF_Close*）会在**随便哪个线程**
  丢掉最后一个引用时跑，那时候没人拿着锁。pypdfium2 不登记的裸句柄（例如
  `raw.FPDFText_LoadPage` 拿到的文字页）要在关页 / 关文档之前自己 `FPDFText_ClosePage`。
  位图不挂在页下面，渲完用 `render_pil()` 当场关掉。
- **界面线程能不等就不等**：整理页落文件判档、`can_convert_pdf` 用 `try_hold(GUI_TRY_S)`
  最多等 30 毫秒，拿不到就挪后（落进框的 PDF 先摆名字，每 250 毫秒再试，那条活收尾时也再判）。
  一点不等的话，后台逐页循环里锁空出来的几微秒永远抢不到。别的界面线程调用方直接走 bll，
  在 `held()` 上最多等一段（见 `tests/test_pdfium_guard_*.py` 量出来的上限）。
- 守门：`tests/test_pdfium_guard_audit.py` 在运行时把 `pypdfium2.raw` 的每个函数换成
  「调用时没拿锁就记一笔」的版本（含关闭与 finalizer），再静态扫一遍 `PdfDocument(` 与
  `raw.FPDF` 必须写在 `held()` / `try_hold()` 里面。
"""
from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from pathlib import Path

#: 全进程唯一的一把 pdfium 锁。
LOCK = threading.RLock()

#: 一段最多攥这么久（秒）就在 `breathe()` 那里放一下。量出来的：稠密图纸一页 7～10 秒的取点
#: 按这个数切开后，界面线程在 `held()` 上的等待落在 0.1～0.2 秒（含一次开页的原子操作）。
SECTION_BUDGET_S = 0.08
#: 放手时有人在 `held()` 上等，最多等他这么久接手（秒），过了就自己接着拿
_HANDOFF_S = 0.05

#: PDF 文件的魔数（同 `bll/formats/sniff` 的判据：开头就是 %PDF）
_PDF_MAGIC = b"%PDF"

#: 界面线程（或 `try_hold(timeout)`）在等时，后台线程攥满这么久就让（秒）。复核量的：只按
#: `SECTION_BUDGET_S` 让，界面线程每拿一次都要等满 80 毫秒，核对框展开一个 20 份 PDF 的文件夹
#: 要拿 25 次、白等两秒；两个后台线程互相等时仍按 `SECTION_BUDGET_S` 轮流，不来回倒手
URGENT_SLICE_S = 0.005
#: 界面线程用 `try_hold(GUI_TRY_S)` 最多等这么久（秒）：比整段放不开的一次开页短得多，
#: 等不到就照旧挪后；一点都不等的话，后台逐页循环里锁空出来的那几微秒永远抢不到
GUI_TRY_S = 0.03

_tls = threading.local()
_meta = threading.Lock()          # 只护下面几个计数，从不在拿着它的时候去拿 LOCK
_waiting = 0                      # 正在 held() / try_hold(timeout) 上等的线程数
_urgent = 0                       # 其中界面线程（主线程）与 try_hold(timeout) 的个数
_grants = 0                       # 等到锁的次数（breathe 看它判「有人接手了」）
#: 量段长用：不为 None 时，每一段（最外层拿到 → 放手，或 breathe 放手）的秒数记进来
_record: list | None = None


def _now() -> float:
    return time.perf_counter()


def _on_main_thread() -> bool:
    return threading.current_thread() is threading.main_thread()


def _enter(blocking: bool, timeout: float = 0.0, soft: bool = False) -> bool:
    """拿锁。最外层那一下记开始时间（breathe 与量段长用）与这一段让不让（`soft`）。

    `blocking=False`：`timeout` 为 0 只试一下；大于 0 时最多等这么久，等的时候算「急着等」
    （后台线程攥满 `URGENT_SLICE_S` 就让）。主线程（界面线程）在 `held()` 上等也算急着等。
    """
    global _waiting, _urgent, _grants
    if LOCK._is_owned():                      # 同一线程里再拿：可重入，不等、不算新的一段
        LOCK.acquire()
        return True
    if not blocking and timeout <= 0:
        if not LOCK.acquire(False):
            return False
    else:
        urgent = 1 if (not blocking or _on_main_thread()) else 0
        with _meta:
            _waiting += 1
            _urgent += urgent
        got = False
        try:
            got = LOCK.acquire() if blocking else LOCK.acquire(True, timeout)
        finally:
            with _meta:
                _waiting -= 1
                _urgent -= urgent
                _grants += 1 if got else 0
        if not got:
            return False
    _tls.since = _now()
    _tls.soft = soft
    return True


def _leave() -> None:
    since = getattr(_tls, "since", None)
    LOCK.release()
    if not LOCK._is_owned():
        _tls.soft = False
        if since is not None:
            _tls.since = None
            if _record is not None:
                _record.append(_now() - since)


@contextmanager
def held():
    """拿着锁做一段 pdfium 的事（等到拿到为止）。一段要短，见文件头。"""
    _enter(True)
    try:
        yield
    finally:
        _leave()


@contextmanager
def try_hold(timeout: float = 0.0):
    """界面线程用：试一下（`timeout` 为 0 不等，大于 0 最多等这么久；缺省不等）。

    `with try_hold() as ok:`，`ok` 为假时这一步别碰 pdfium。拿到的这一段**不让**
    （`breathe()` 与分步渲染在这一段里什么都不做）：界面线程拿到了就一口气做完，
    别做到一半把锁让给后台、自己再等后台那一段。
    """
    got = _enter(False, timeout, soft=True)
    try:
        yield got
    finally:
        if got:
            _leave()


def _due(budget: float | None = None) -> bool:
    """这一段该不该让了（`breathe()` 与分步渲染的暂停判据，只此一处）。

    界面线程上的段、`try_hold()` 拿到的段永远不让——界面线程的段本来就短，让出去反倒要
    等后台整整一段（复核实测：`try_hold` 里判稠密图纸，让了两次就从 0.2 秒拖到 3.2 秒）。
    有人急着等（见 `_enter`）时攥满 `URGENT_SLICE_S` 就让，否则攥满 `budget`
    （缺省 `SECTION_BUDGET_S`）。
    """
    if not LOCK._is_owned() or getattr(_tls, "soft", False) or _on_main_thread():
        return False
    since = getattr(_tls, "since", None)
    if since is None:
        return False
    elapsed = _now() - since
    if _urgent and elapsed >= URGENT_SLICE_S:
        return True
    return elapsed >= (SECTION_BUDGET_S if budget is None else budget)


def breathe(budget: float | None = None) -> bool:
    """长循环里调：这一段该让了（见 `_due`）就整把放一下再拿回来。

    有人在等时先让他进（最多等 `_HANDOFF_S`），没人等只是放了又拿、几微秒。
    **调用处手上的句柄（页、对象）放手期间照样有效**：pdfium 怕的是两个线程同时在里面，
    不是同一份文档被不同时刻的调用碰到；放手期间这份文档没有别人碰。
    没拿着锁、界面线程上、`try_hold()` 拿到的段里什么都不做。返回这一次放没放过手。
    """
    if not _due(budget):
        return False
    since = _tls.since
    now = _now()
    if _record is not None:
        _record.append(now - since)
    state = LOCK._release_save()              # 整把放开（外层嵌套的那几层一起），下面原样拿回
    try:
        if _waiting:
            seen = _grants
            end = now + _HANDOFF_S
            while _grants == seen and _waiting and _now() < end:
                time.sleep(0.0005)
    finally:
        LOCK._acquire_restore(state)
        _tls.since = _now()
    return True


def render_pil(page, **kwargs):
    """`page.render(**kwargs)` → 一张**与 pdfium 内存脱开**的 PIL 图，位图当场关掉。

    在 `held()` 里外调都行（里面每一步自己拿锁，可重入）。**分步渲染**：大幅面的稠密图纸
    渲一页要好几秒（复核实测 A0 3370×2384 点、54 万顶点：2.7～3.1 秒一整段），界面线程在
    `held()` 上就得等这么久。所以走 pdfium 的分步渲染（`FPDF_RenderPageBitmap_Start` /
    `FPDF_RenderPage_Continue`），每一步之间 `breathe()`；与 `page.render` 是同一个渲染器，
    出来的图逐像素相同（2026-10-04 在 A0 合成图、F7 两份图纸与 samples 里六份 PDF 上、
    五种倍数与旋转逐字节比过）。界面线程与 `try_hold()` 的段里不暂停，一口气渲完。
    带颜色方案、带表单的页、自带位图工厂的（我们都不用）退回 `page.render`，整段一口气。

    `to_pil()` 在位图格式与目标格式相同时（RGBA / RGBX / L）与 pdfium 的缓冲区共用内存，
    那时先 `copy()` 一份再关位图——不然关掉之后图里是悬空的内存；缺省渲出来的 BGR 本来就是
    解码出来的新图，不多复制。不关就交给垃圾回收，`FPDFBitmap_Destroy` 会在随便哪个线程、锁外跑。
    """
    bitmap = _render_stepwise(page, kwargs)
    try:
        with held():
            image = bitmap.to_pil()
            if getattr(bitmap, "mode", None) == image.mode:
                image = image.copy()
        return image
    finally:
        with held():
            bitmap.close()


def _render_stepwise(page, kwargs: dict):
    """照 pypdfium2 5.13 `PdfPage.render` 的算法建位图，用分步渲染画上去（见 `render_pil`）。"""
    try:
        import math
        import weakref

        import pypdfium2.internal as pdfium_i
        import pypdfium2.raw as pdfium_c
        from pypdfium2._helpers.bitmap import PdfBitmap
        from pypdfium2._helpers.page import _parse_renderopts
    except Exception:                         # noqa: BLE001 - 换了版本没有这几样：退回一口气渲
        _parse_renderopts = None
    opts = dict(kwargs)
    scale = opts.pop("scale", 1)
    rotation = opts.pop("rotation", 0)
    crop = opts.pop("crop", (0, 0, 0, 0))
    opts.pop("may_draw_forms", None)
    special = [opts.pop(k, None) for k in ("bitmap_maker", "color_scheme", "fill_to_stroke")]
    with held():
        if _parse_renderopts is None or any(special) or getattr(page, "formenv", None):
            return page.render(**kwargs)
        src_width = math.ceil(page.get_width() * scale)
        src_height = math.ceil(page.get_height() * scale)
        if rotation in (90, 270):
            src_width, src_height = src_height, src_width
        crop = [math.ceil(c * scale) for c in crop]
        width = src_width - crop[0] - crop[2]
        height = src_height - crop[1] - crop[3]
        if any(d < 1 for d in (width, height)):
            raise ValueError("Crop exceeds page dimensions")
        cl_format, rev_byteorder, fill_color, flags = _parse_renderopts(page, **opts)
        bitmap = PdfBitmap.new_native(width, height, format=cl_format, rev_byteorder=rev_byteorder)
    started = done = False
    try:
        pos_args = (-crop[0], -crop[3], src_width, src_height, pdfium_i.RotationToConst[rotation])
        pause = pdfium_c.IFSDK_PAUSE(version=1)
        pdfium_i.set_callback(pause, "NeedToPauseNow", _pause_now)
        with held():
            bitmap.fill_rect(fill_color, 0, 0, width, height)
            started = True
            status = pdfium_c.FPDF_RenderPageBitmap_Start(bitmap, page, *pos_args, flags, pause)
        while status == pdfium_c.FPDF_RENDER_TOBECONTINUED:
            breathe()                         # 两步之间该让就让（不该让时 pdfium 根本不会暂停）
            with held():
                status = pdfium_c.FPDF_RenderPage_Continue(page, pause)
        bitmap._render_args = (weakref.ref(page), pos_args)   # noqa: SLF001 - 同 page.render
        done = True
        return bitmap
    finally:
        with held():                          # 先收渲染上下文、再（出错时）关位图
            if started:
                pdfium_c.FPDF_RenderPage_Close(page)
            if not done:
                bitmap.close()


def _pause_now(_arg) -> bool:
    """分步渲染的暂停判据（pdfium 在渲染循环里回调，就在拿着锁的这个线程上）。"""
    try:
        return _due()
    except Exception:                         # noqa: BLE001 - 回调里抛出去 pdfium 接不住
        return False


def close_quietly(*objs) -> None:
    """依次关掉 pypdfium2 对象（页、文字页、文档……），关不掉的不抛。必须在 `held()` 里调。"""
    for obj in objs:
        if obj is None:
            continue
        try:
            obj.close()
        except Exception:                     # noqa: BLE001 - 关不掉不该盖住原来的结果
            pass


def is_pdf_file(path) -> bool:
    """只看开头几个字节判是不是 PDF（不碰 pdfium，界面线程上随便调）。读不了按「不是」。"""
    try:
        with Path(str(path)).open("rb") as fh:
            return fh.read(len(_PDF_MAGIC)) == _PDF_MAGIC
    except OSError:
        return False
