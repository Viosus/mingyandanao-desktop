"""整理页一次转换的「活本身」（2026-10-27 网页版第 5 期，从 `activity/format_activity.py` 挪过来）：连库、调出口、拼那一句结果。

电脑版的几条后台线程（`_ExportWorker` / `_DocPlanWorker` / `_SheetIndexWorker` / `_TakeoffWorker` / `_ScaleWorker`）与网页版的
任务器跑的是这里同一段代码，「没登记进档案」那句话只有一种说法。全部不抛：出错只进日志，交回一句人话（铁律 6）。

转 DXF 那几条出口的转接（`dxf_*`）只做两件事：把 progress / should_stop 收下不用（bll 那一侧不认这两个参数），以及把扫描件 /
图片先落一张 PNG 的那一步（`image_for_cad`）也放进线程。pdfium 那把全进程锁由 bll 里每个调 pdfium 的地方按段自己拿，
这几个转接**不在外面整段包**（第一轮那样包，转一次 DXF 就把锁攥上 7～10 秒，别的页面放文件判档全得等）。
"""
from __future__ import annotations

import logging
import sys

_LOG = logging.getLogger(__name__)


def export_job(fn, src, kwargs: dict, *, progress, should_stop, sheets: dict | None = None) -> tuple:
    """连库（连不上照样转，只是不登记档案）→ 在勾上的那几张表里调出口 → 拼一句结果。回 (产物路径或空串, 那一句)。不抛。"""
    from bll import errtext

    try:
        from bll.store import db

        no_db = ""
        try:
            conn = db.connect()
        except OSError as exc:
            conn, no_db = None, errtext.said(exc)      # 没登录也能转，只是登记不进档案
        try:
            from bll.formats import sheet_pick

            # 框里的 Excel 只读勾上的那几张（2026-10-21）：读工作簿的那几处在这条线程上问 `sheet_pick.keep`
            with sheet_pick.only(sheets):
                path, said = fn(src, conn=conn, progress=progress, should_stop=should_stop, **kwargs)
        finally:
            if conn is not None:
                conn.close()
        if path and no_db:
            from bll.widgets.format_text import not_registered

            said += not_registered(no_db)
        return path or "", said
    except Exception as e:  # noqa: BLE001 - 细节进日志，界面给人话
        from bll.widgets.format_text import CONVERT_FAILED

        print(f"[format] 转换异常: {e!r}", file=sys.stderr, flush=True)
        return "", CONVERT_FAILED


def dxf_pdf(src, *, conn=None, progress=None, should_stop=None, mm_per_pt=None):
    from bll.formats.exporters import export_pdf_dxf

    return export_pdf_dxf(src, conn=conn, mm_per_pt=mm_per_pt)


def dxf_underlay(src, *, conn=None, progress=None, should_stop=None):
    from bll.formats.any_export import image_for_cad
    from bll.formats.exporters import export_underlay_dxf

    img, why = image_for_cad(src)
    return export_underlay_dxf(img, conn=conn) if img else ("", why)


def dxf_sketch(src, *, conn=None, progress=None, should_stop=None):
    from bll.formats.any_export import image_for_cad
    from bll.formats.exporters import export_sketch_dxf

    img, why = image_for_cad(src)
    return export_sketch_dxf(img, conn=conn) if img else ("", why)


def dxf_numbering(_src, *, conn=None, progress=None, should_stop=None, scan_table=None):
    from bll.formats.exporters import export_scan_dxf

    return export_scan_dxf(scan_table, conn=conn)


def pdf_same(src, **kwargs):
    """PDF → 照原样排版的 Excel（`bll/formats/pdf_excel`）。pdfium 的锁由它逐页自己拿，进度与停止在两页之间。"""
    from bll.formats.pdf_excel import export_pdf_same_xlsx

    return export_pdf_same_xlsx(src, **kwargs)


def images_pdf(src, **kwargs):
    """PDF → 图片（逐页渲）。锁由 `pdf_to_images` 逐页自己拿，进度与停止在两页之间，不在锁里。"""
    from bll.formats.any_export import pdf_to_images

    return pdf_to_images(src, **kwargs)


def drawings_pdf(src, *, merge: bool = False, names=None, page_mode: str = "auto", **kwargs):
    """几份图纸 → PDF（分开转 / 并成一份，2026-10-14）。`any_export.export_drawings_pdf` 交回一串路径，
    一次转换只交回一个字符串：几份路径用换行接起来（路径里不会有换行），收尾那边拆开、一份一份摆进「转出来的文件」。"""
    from bll.formats.any_export import export_drawings_pdf

    paths, said = export_drawings_pdf(list(src) if isinstance(src, (list, tuple)) else [src],
                                      merge=merge, names=names, page_mode=page_mode, **kwargs)
    return "\n".join(paths), said


def find_scale(src: str):
    """矢量图纸 PDF 上写着的比例（`pdf_scale.recover_scale`）；出错回 None。锁由 bll 按段自己拿。"""
    try:
        from bll.dwg import pdf_scale

        return pdf_scale.recover_scale(src)
    except Exception:  # noqa: BLE001 - 细节进日志，界面给人话
        _LOG.exception("找图上的比例出错：%s", src)
        return None


def order_no_for_files(file_ids: list) -> str:
    """合同上「合同号」那一格印的订单号：框里每一份都是同一单名下的库里文件才有（`order_ops.order_no_of_files`）。
    在填单据的线程里查库；有一份不是库里的文件就不查库、空着；库连不上也空着（那一格空着不是错，铁律 3）。"""
    if not file_ids or any(i is None for i in file_ids):
        return ""
    try:
        from bll.store import db
        from bll.store.order_ops import order_no_of_files

        conn = db.connect()
    except Exception:  # noqa: BLE001 - 连不上库：这一格空着
        return ""
    try:
        return order_no_of_files(conn, file_ids)
    except Exception:  # noqa: BLE001
        return ""
    finally:
        conn.close()


def plan_docs(src, *, progress, should_stop, sheets: dict | None = None, order_file_ids=None, **kwargs) -> tuple:
    """「填单据」那一半（读文件 + 调模型），**不落文件**：回 (一份或一串 DocPlan，或 None；出岔子时那一句)。
    几份委外单一起转时一份委外单一份单据（2026-10-16 用户拍板），回的是一串；只有一份时回那一份。"""
    try:
        from bll.formats import sheet_pick
        from bll.formats.any_export import plan_docs_with_layout

        order_no = order_no_for_files(list(order_file_ids or ()))
        with sheet_pick.only(sheets):
            plans = plan_docs_with_layout(src, progress=progress, should_stop=should_stop, order_no=order_no,
                                          **kwargs)
        return (plans[0] if len(plans) == 1 else plans), ""
    except Exception as e:  # noqa: BLE001 - 细节进日志，界面给人话
        from bll.widgets.format_text import FILL_FAILED

        print(f"[format] 填单据异常: {e!r}", file=sys.stderr, flush=True)
        return None, FILL_FAILED


def sheet_index(path, *, progress, should_stop) -> tuple:
    """一份或几份图纸 → 「玻璃清单 + 每张小图 + 图号对照」的 xlsx。回 (产物路径或空串, 那一句)。不抛。"""
    from bll import errtext
    from bll.formats.drawing_sheets import export_sheet_index_xlsx
    from bll.store import db

    conn = None
    no_db = ""
    try:
        try:
            conn = db.connect()
        except Exception as exc:  # noqa: BLE001 - 连不上库照样能导，只是不登记档案
            conn = None
            no_db = errtext.said(exc)
        # learn：人自己点的，程序什么都没读出来的图让模型读这张图的约定（2026-11-28，`bll/dwg/convention_learn`）
        out, said = export_sheet_index_xlsx(path, conn=conn, progress=progress, should_stop=should_stop, learn=True)
        if out and no_db:
            # 导是导出来了，但没登记进档案——不说的话人以为它已经在这一单名下了（2026-09-15）
            said += f"　没登记进档案（打不开数据库：{no_db}）。"
    except Exception as exc:    # noqa: BLE001 - 线程里抛出去没人接（铁律 6）
        _LOG.exception("整理图纸文字清单失败：%s", path)
        out, said = "", f"整理不出来：{errtext.said(exc)}"
    finally:
        if conn is not None:
            conn.close()
    return out, said


def takeoff(path, *, progress, should_stop) -> tuple:
    """立面图 → 玻璃尺寸统计 xlsx。回 (产物路径或空串, 一句结果)。不抛。"""
    from bll import errtext
    from bll.formats.glass_takeoff import export_takeoff_xlsx
    from bll.store import db

    conn = None
    no_db = ""
    try:
        try:
            conn = db.connect()
        except Exception as exc:  # noqa: BLE001 - 连不上库照样能导，只是不登记档案
            conn = None
            no_db = errtext.said(exc)
        out, said = export_takeoff_xlsx(path, conn=conn, progress=progress, should_stop=should_stop)
        if out and no_db:
            said += f"　没登记进档案（打不开数据库：{no_db}）。"
    except Exception:           # noqa: BLE001 - 线程里抛出去没人接（铁律 6）
        _LOG.exception("玻璃尺寸统计失败：%s", path)
        out, said = "", "这份图纸没统计出来。"
    finally:
        if conn is not None:
            conn.close()
    return out, said
