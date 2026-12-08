# -*- coding: utf-8 -*-
"""Win7 版排查（第三关）：把**模态弹窗**在 PySide2 上真的 exec 一遍。

为什么单独有这一关
------------------
离屏测试普遍 `_exec_dialogs = False`，**模态那条路整个被跳过**——1174 条全绿而真机
一点就崩，0.5.9 就是这么发出去的（用户报「点『更多』程序未响应、设置根本打不开」）。
菜单那一关已由 `win7_click_sweep.py` 覆盖；这一关专打 QInputDialog / QMessageBox /
自家 QDialog 这些**会 exec 的**入口。

做法：把页面的 `_exec_dialogs` 打开，定时器到点就把活着的模态关掉，然后逐个调入口。
只要构造或 exec 的那一刻用到 Qt5 没有的名字，这里就会抛出来——而不是等用户去点。

文件对话框（QFileDialog）**有意不打**：离屏平台上它走的是 Qt 自己的非原生实现，
在真机上走的是系统对话框，这里跑通不代表真机跑得通，跑不通也不说明真机有问题。

跑法（PySide2 的 3.8 环境 + ASCII 工作目录）：
    C:\\erpf7\\venv\\Scripts\\python.exe tools\\win7_dialog_sweep.py
"""
from __future__ import annotations

import os
import sys
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


# ---------------------------------------------------------------- 单拆出来的两条（P9）
#
# doc 21 §4.3 与改版验收审计都点名这两扇窗不在名单里。拆成模块级函数是为了
# `tests/test_tooling_guards.py` 能在 .venv 上把它们真跑一遍——名单里的条目要是早退空跑，
# 这一关照样报绿（「删除合同号」那条就是这么空跑了很久）。

def review_dialog_case(fmt):
    """整理页「逐格核对识别结果」：识别件转换前挡着的那一扇，doc 21 说**风险最高**。

    它是铁律 1/2/3 的人工防线（左原图 + 右识别表 + 勾选），崩了人就再也转不出一份识别件。
    走**真入口** `_ensure_reviewed`（`_on_confirm` 用到料单表时调的就是它），不直接 exec 那扇窗：
    入口前面那几道判断（有没有表、这一份核对过没有）也要在 PySide2 上走一遍。
    数据全是静态假数据——两行料单（一行自检没过、默认不勾）+ 一张纯色图，不读任何文件、不联网。
    窗真没弹出来就抛：入口早退也算失败，不许空跑报绿。跑完把整理页原样复位。
    返回 (说明, 可调对象)。
    """
    label = "整理页 逐格核对识别结果（识别件转换前挡着的那一扇）"

    def run() -> None:
        from PySide6.QtGui import QColor, QPixmap

        from bll.parsers.scan_table import ScanCell, ScanRow, ScanTable

        def cells(**values):
            return {k: ScanCell(key=k, raw=v, confidence="medium") for k, v in values.items()}

        fake = "win7_sweep_fake_photo.jpg"      # 只当「这一份」的名字用，这个文件不存在、也不去读
        table = ScanTable(source_path=fake, note="识别出 2 行（排查用的静态假数据）。", rows=[
            ScanRow(index=1, selected=True,
                    cells=cells(glass_no="BL-101", product_config="6+12A+6", width_mm="1200",
                                height_mm="1500", qty="2", piece_area_m2="1.8", total_area_m2="3.6")),
            ScanRow(index=2, issues=["单件面积对不上：1.2 × 1.0 = 1.2，写的是 1.5"],
                    cells=cells(glass_no="BL-102", product_config="6+12A+6", width_mm="1200",
                                height_mm="1000", qty="1", piece_area_m2="1.5", total_area_m2="1.5")),
        ])
        keys = ("_source_path", "_source_name", "_table_data", "_reviewed_for", "_exec_dialogs")
        saved = {k: getattr(fmt, k) for k in keys}
        old_hint = fmt._hint.text()                                  # noqa: SLF001
        dlg = fmt._ensure_review_dialog()                            # noqa: SLF001
        shown: list = []

        def _seen(code) -> None:
            shown.append(code)

        dlg.finished.connect(_seen)
        try:
            fmt._exec_dialogs = True                                 # noqa: SLF001
            fmt._source_path = fmt._source_name = fake               # noqa: SLF001
            fmt._table_data, fmt._reviewed_for = table, ""           # noqa: SLF001
            fmt._fill_grid()                                         # noqa: SLF001
            pix = QPixmap(320, 240)
            pix.fill(QColor(200, 200, 200))
            fmt._photo.clear()                                       # noqa: SLF001
            fmt._photo.set_pixmap(pix)                               # noqa: SLF001
            passed = fmt._ensure_reviewed()                          # noqa: SLF001
            if not shown:
                raise RuntimeError("核对窗没弹出来：入口早退了，这一条是空跑。"
                                   f"提示条写的是「{fmt._hint.text()}」")  # noqa: SLF001
            if passed:
                raise RuntimeError("核对窗关掉（取消）之后入口却放行了——没核对过的识别件会被转出去。")
        finally:
            try:
                dlg.finished.disconnect(_seen)
            except (RuntimeError, TypeError):
                pass
            for k, v in saved.items():
                setattr(fmt, k, v)
            fmt._photo.clear()                                       # noqa: SLF001
            fmt._fill_grid()                                         # noqa: SLF001
            fmt._hint.setText(old_hint)                              # noqa: SLF001

    return label, run


def rules_window_case(fmt):
    """整理页「转换规则」小窗（2026-10-05）：那颗键点下去开的就是它。走**真入口** `_open_rules`，两种样子各弹一次——
    列着规则的（转 Excel · 加工承揽合同，里面是知识库那一页同一个面板）与只有一句事实的（转 DXF，不带规则）。
    `exec` 真被调到那一下记一笔（摆没摆面板），再由自己排的计时器关掉（外面那三个计时器可能在第一扇窗建窗时
    就过点了，第二扇窗不能指望它们）；没 exec 到就抛（不许空跑报绿）。跑完把整理页的选择复位。
    只读：开窗时连的是隔离出来的库，面板只读不写。返回 (说明, 可调对象)。"""
    label = "整理页 转换规则小窗（列规则 / 不带规则各一次）"

    def run() -> None:
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication

        from activity.format_rules_window import FormatRulesWindow

        saved = fmt._exec_dialogs                                     # noqa: SLF001
        target, option = fmt._current_target(), fmt._current_option()  # noqa: SLF001
        real_exec = FormatRulesWindow.exec
        seen: list = []

        def spy(self, *a, **k):
            seen.append(self.panel is not None)
            return real_exec(self, *a, **k)

        def closer(tries=[0]) -> None:                               # noqa: B006 - 一次 run 里共用的计数
            w = QApplication.activeModalWidget()
            if isinstance(w, FormatRulesWindow):
                w.reject()
                return
            tries[0] += 1
            if tries[0] < 200:
                QTimer.singleShot(30, closer)

        FormatRulesWindow.exec = spy
        try:
            fmt._exec_dialogs = True                                  # noqa: SLF001
            for tgt, opt, want_panel in (("xlsx", "contract", True), ("dxf", "", False)):
                fmt.choose_target(tgt, opt)
                seen.clear()
                QTimer.singleShot(30, closer)
                fmt._open_rules()                                     # noqa: SLF001
                if seen != [want_panel]:
                    raise RuntimeError(f"「转换规则」小窗没有照样弹出来（{tgt} {opt}）：{seen}")
        finally:
            FormatRulesWindow.exec = real_exec
            fmt._exec_dialogs = saved                                 # noqa: SLF001
            fmt.choose_target(target, option)

    return label, run


def rotate_dialog_case(fmt, workdir):
    """整理页「PDF 方向确认窗」（2026-09-18 加；2026-10-14 改成逐页：左边一列缩略图在**后台线程**里渲）。

    样本现造（三页 A4，第 2 页字倒着写；reportlab，不读 samples、不联网），落在隔离出来的目录里。
    先**不模态地**露出来，等缩略图线程把三页渲完、按字的方向判出第 2 页该转 180 度（这一步要在 PySide2 上
    真走一遍：线程、信号、QImage），点「这一页顺时针转」「全部顺时针转」核一遍角度；再真 exec 一次，由自己排的
    计时器关掉（没 exec 到就抛，不许空跑报绿）。返回 (说明, 可调对象)。
    """
    label = "整理页 PDF 方向确认窗（逐页缩略图 + 后台线程）"

    def run() -> None:
        import time
        from pathlib import Path

        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas

        from ui.widgets.pdf_rotate_dialog import PdfRotateDialog

        pdf = Path(str(workdir)) / "win7_sweep_rotate.pdf"
        c = canvas.Canvas(str(pdf), pagesize=A4)
        w, h = A4
        for i in range(3):
            c.saveState()
            if i == 1:
                c.translate(w, h)
                c.rotate(180)
            for k in range(3):
                c.drawString(60, h - 100 - k * 30, f"WIN7 SWEEP ROTATE PAGE {i + 1} LINE {k + 1} 12345")
            c.restoreState()
            c.showPage()
        c.save()

        dlg = PdfRotateDialog(pdf, parent=fmt)
        try:
            dlg.setModal(False)
            dlg.show()
            end = time.monotonic() + 30
            while time.monotonic() < end and (dlg._worker is not None or len(dlg._thumb_raw) < 3):  # noqa: SLF001
                QApplication.processEvents()
                time.sleep(0.02)
            if len(dlg._thumb_raw) != 3:                                  # noqa: SLF001
                raise RuntimeError(f"缩略图没渲全：{sorted(dlg._thumb_raw)}")   # noqa: SLF001
            if dlg.turns() != {1: 180}:
                raise RuntimeError(f"按字的方向没判出第 2 页倒着：{dlg.turns()}")
            dlg._list.setCurrentRow(0)                                    # noqa: SLF001
            dlg._right.click()                                            # noqa: SLF001
            dlg._all_right.click()                                        # noqa: SLF001
            if dlg.turns() != {0: 180, 1: 270, 2: 90}:
                raise RuntimeError(f"逐页 / 全部转出来的角度不对：{dlg.turns()}")
            dlg.hide()
            # exec 真被调到那一下记一笔（外面每条入口都排着 80 / 260 / 600ms 的「关掉弹着的窗」，上一条留下的
            # 那几个可能抢在自己的计时器前头把它关掉——那也算弹出来了，只是角度不归它核）
            seen: list = []
            accepted: list = []
            real_exec = PdfRotateDialog.exec

            def spy(self, *a, **k):
                seen.append(True)
                return real_exec(self, *a, **k)

            def closer(tries=[0]) -> None:                               # noqa: B006 - 一次 run 里共用的计数
                m = QApplication.activeModalWidget()
                if m is dlg:
                    accepted.append(True)
                    m.accept()
                    return
                tries[0] += 1
                if tries[0] < 200 and not dlg.isHidden():
                    QTimer.singleShot(30, closer)

            dlg.setModal(True)
            PdfRotateDialog.exec = spy
            try:
                QTimer.singleShot(30, closer)
                code = dlg.exec()
            finally:
                PdfRotateDialog.exec = real_exec
            if not seen:
                raise RuntimeError("方向确认窗没有真弹出来")
            if accepted and int(code) != 1:
                raise RuntimeError(f"点了「按这个方向转」，窗回的是 {code}")
            if dlg._worker is not None:                                   # noqa: SLF001
                raise RuntimeError("关窗之后缩略图线程还挂着")
        finally:
            dlg.deleteLater()

    return label, run


def pdf_pages_case(fmt, workdir):
    """整理页文件框里 PDF 的「页：…」那一格点开的平铺选页窗（2026-10-21 加，QDialog 不是 QMessageBox）。

    样本现造（一份 25 页的空白 PDF，pypdfium2 现建，不读 samples、不联网），走**真入口**：放进「要转的文件」框、
    点那一行文件名下面那一格（`CheckDropBox._open_pages` 里真 exec 那扇窗）；自己排的计时器认出那扇窗、在平铺的
    缩略图里选第 2、3、7 页（照资源管理器的选法：单击 + Ctrl），点确定。框里要记成这三页；没 exec 到就抛（不许空跑报绿）。
    跑完把框清空。返回 (说明, 可调对象)。
    """
    label = "整理页 PDF 选页（平铺缩略图，资源管理器选法）"

    def run() -> None:
        from pathlib import Path

        import pypdfium2 as pdfium
        from PySide6.QtCore import QItemSelectionModel, QTimer
        from PySide6.QtWidgets import QApplication

        from ui.widgets.pdf_pages_dialog import PdfPagesDialog

        pdf = Path(str(workdir)) / "win7_sweep_pages.pdf"
        doc = pdfium.PdfDocument.new()
        for i in range(25):
            doc.new_page(400 + i, 600)
        doc.save(str(pdf))
        doc.close()
        box = fmt._src_box                                                # noqa: SLF001
        box.clear_files()
        box.add_paths([str(pdf)])
        row = box.row_for(str(pdf))
        if row is None or row.picker is None:
            raise RuntimeError("PDF 那一行文件名下面没有「页：…」那一格")
        seen: list = []
        mine: list = []
        real_exec = PdfPagesDialog.exec

        def spy(self, *a, **k):
            # exec 真被调到那一下记一笔（外面每条入口都排着「关掉弹着的窗」，上一条留下的可能抢在自己的计时器前头
            # 把它关掉——那也算弹出来了，只是选页不归它核；同方向确认窗那一条）
            seen.append(True)
            return real_exec(self, *a, **k)

        def closer(tries=[0]) -> None:                                   # noqa: B006 - 一次 run 里共用的计数
            m = QApplication.activeModalWidget()
            if isinstance(m, PdfPagesDialog):
                mine.append(True)
                grid = m._list                                            # noqa: SLF001
                grid.clearSelection()
                model = grid.selectionModel()
                for i in (1, 2, 6):
                    model.select(grid.model().index(i, 0), QItemSelectionModel.SelectionFlag.Select)
                m.accept()
                return
            tries[0] += 1
            if tries[0] < 200:
                QTimer.singleShot(30, closer)

        PdfPagesDialog.exec = spy
        try:
            QTimer.singleShot(30, closer)
            row.picker.click()
            if not seen:
                raise RuntimeError("选页窗没有真弹出来")
            if not mine:
                return                                                    # 别人的计时器先关掉了：弹出来了就算数
            got = box.page_picks()
            if got != {str(pdf): [1, 2, 6]}:
                raise RuntimeError(f"选的页没记上：{got}")
            text = box.row_for(str(pdf)).picker.text()
            if text != "页：2-3、7（共 25 页）":
                raise RuntimeError(f"那一格上写的不对：{text}")
        finally:
            PdfPagesDialog.exec = real_exec
            box.clear_files()

    return label, run


def check_items_case(check, workdir):
    """核对框里一份文件名下面「核对项」那一格点开的那一扇（2026-11-04 加，QDialog 不是 QMessageBox）。

    样本现造（一份 3 行的 CSV，不读 samples、不联网）。框里那份读出来的清单直接交给框（`set_catalog`，免得等一趟核对线程），
    再点那一格（`CheckDropBox._open_items` 里真 exec 那扇窗）；自己排的计时器认出那扇窗、只勾 BL-2、点确定。
    框里要记成只核 BL-2；没 exec 到就抛（不许空跑报绿）。跑完把框清空、自动核对放回原样。返回 (说明, 可调对象)。
    """
    label = "核对页 核对项（只核哪几片）"

    def run() -> None:
        from pathlib import Path

        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication

        from bll.check import focus as focus_mod
        from bll.check.from_files import read_box
        from ui.widgets.check_items_dialog import CheckItemsDialog

        csv = Path(str(workdir)) / "win7_sweep_items.csv"
        csv.write_text("玻璃编号,宽,高,数量\nBL-1,1000,2000,2\nBL-2,1500,2000,1\nBL-3,1200,2000,1\n",
                       encoding="utf-8-sig")
        box = check._boxes[0]                                              # noqa: SLF001
        was_auto = getattr(check, "_auto_box_check", True)
        check.set_auto_box_check(False)
        box.clear_files()
        box.add_paths([str(csv)])
        # 同页面核对跑完那一下：先交清单，再摆读出来的结果（「核对项」那一格是摆行时建的）
        box.set_catalog(focus_mod.catalog_of([read_box([str(csv)], label="核对框 1")]))
        box.set_result("1 份文件", [(str(csv), "普通表格 1 张（3 行）")])
        btns = [b for b in box.picker_buttons(str(csv)) if b.objectName() == "checkDropItems"]
        if not btns:
            raise RuntimeError("那份 CSV 文件名下面没有「核对项」那一格")
        seen: list = []
        mine: list = []
        real_exec = CheckItemsDialog.exec

        def spy(self, *a, **k):
            seen.append(True)
            return real_exec(self, *a, **k)

        def closer(tries=[0]) -> None:                                   # noqa: B006 - 一次 run 里共用的计数
            m = QApplication.activeModalWidget()
            if isinstance(m, CheckItemsDialog):
                mine.append(True)
                m.set_all(False)
                m.set_row_checked("BL-2", True)
                m.accept()
                return
            tries[0] += 1
            if tries[0] < 200:
                QTimer.singleShot(30, closer)

        CheckItemsDialog.exec = spy
        try:
            QTimer.singleShot(30, closer)
            btns[0].click()
            if not seen:
                raise RuntimeError("「核对项」那一扇没有真弹出来")
            if not mine:
                return                                                    # 别人的计时器先关掉了：弹出来了就算数
            got = box.item_picks()
            if got != {str(csv): {"items": ["BL-2"], "aspects": [], "columns": []}}:
                raise RuntimeError(f"勾的没记上：{got}")
        finally:
            CheckItemsDialog.exec = real_exec
            box.clear_files()
            check.set_auto_box_check(was_auto)

    return label, run


def drawings_pdf_choice_case(fmt):
    """整理页「几份图纸转 PDF：分开转还是并成一份」那扇小窗（2026-10-14 加，QDialog 不是 QMessageBox）。

    走**真入口** `_ask_drawings_pdf_mode`：自己排的计时器认出那扇窗、点「并成一份」，入口要回 merge；
    没 exec 到就抛（不许空跑报绿）。跑完把整理页的开关复位。返回 (说明, 可调对象)。
    """
    label = "整理页 几份图纸转 PDF（分开转 / 并成一份）"

    def run() -> None:
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication

        from activity.format_activity import _DrawingsPdfModeDialog

        saved = fmt._exec_dialogs                                     # noqa: SLF001
        # exec 真被调到那一下记一笔（同 `rotate_dialog_case`：上一条留下的计时器可能抢先把它关掉——那也算弹出来了，
        # 只是那一次入口回空串）；自己的计时器点到了「并成一份」，入口就得回 merge
        seen: list = []
        clicked: list = []
        over: list = []
        real_exec = _DrawingsPdfModeDialog.exec

        def spy(self, *a, **k):
            seen.append(True)
            return real_exec(self, *a, **k)

        def closer(tries=[0]) -> None:                               # noqa: B006 - 一次 run 里共用的计数
            m = QApplication.activeModalWidget()
            if isinstance(m, _DrawingsPdfModeDialog):
                clicked.append(True)
                m._merge.click()                                      # noqa: SLF001
                return
            tries[0] += 1
            if tries[0] < 200 and not over:
                QTimer.singleShot(30, closer)

        _DrawingsPdfModeDialog.exec = spy
        try:
            fmt._exec_dialogs = True                                  # noqa: SLF001
            QTimer.singleShot(30, closer)
            got = fmt._ask_drawings_pdf_mode(3)                       # noqa: SLF001
        finally:
            over.append(True)                                         # 还排着的计时器不再接着找
            _DrawingsPdfModeDialog.exec = real_exec
            fmt._exec_dialogs = saved                                 # noqa: SLF001
        if not seen:
            raise RuntimeError("「分开转 / 并成一份」那扇窗没有真弹出来")
        if clicked and got != "merge":
            raise RuntimeError(f"点了「并成一份」，入口回的是「{got}」")
        if not clicked and got != "":
            raise RuntimeError(f"窗被关掉了，入口回的却是「{got}」")

    return label, run


def custom_kind_case(fmt):
    """整理页「其他」那条：空白表放进框里之后问它是什么单据的小窗（2026-11-13 加，QDialog 不是 QMessageBox）。

    走**真入口** `_ask_custom_kind`：自己排的计时器认出那扇窗、点「订单」，入口要回 order；
    没 exec 到就抛（不许空跑报绿）。跑完把整理页的开关复位。返回 (说明, 可调对象)。
    """
    label = "整理页 空白表是什么单据（加工承揽合同 / 订单 / 对账单 / 订货明细 / 其他）"

    def run() -> None:
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication

        from activity.format_activity import _CustomKindDialog

        saved = fmt._exec_dialogs                                     # noqa: SLF001
        seen: list = []
        clicked: list = []
        over: list = []
        real_exec = _CustomKindDialog.exec

        def spy(self, *a, **k):
            seen.append(True)
            return real_exec(self, *a, **k)

        def closer(tries=[0]) -> None:                               # noqa: B006 - 一次 run 里共用的计数
            m = QApplication.activeModalWidget()
            if isinstance(m, _CustomKindDialog):
                clicked.append(True)
                m._pick("order")                                      # noqa: SLF001
                return
            tries[0] += 1
            if tries[0] < 200 and not over:
                QTimer.singleShot(30, closer)

        _CustomKindDialog.exec = spy
        try:
            fmt._exec_dialogs = True                                  # noqa: SLF001
            QTimer.singleShot(30, closer)
            got = fmt._ask_custom_kind("送货单空白.xlsx")             # noqa: SLF001
        finally:
            over.append(True)                                         # 还排着的计时器不再接着找
            _CustomKindDialog.exec = real_exec
            fmt._exec_dialogs = saved                                 # noqa: SLF001
        if not seen:
            raise RuntimeError("「这张表是什么单据」那扇窗没有真弹出来")
        if clicked and got != "order":
            raise RuntimeError(f"点了「订单」，入口回的是「{got}」")
        if not clicked and got is not None:
            raise RuntimeError(f"窗被关掉了，入口回的却是「{got}」")

    return label, run


def compare_window_case(fmt, workdir):
    """整理页「对照」窗（2026-10-21 加，QDialog 不是 QMessageBox）：左边原件、右边产物，读文件在线程里。
    样本现造（一份一页的 PDF 当原件，reportlab 现画；一份带合并格的 xlsx 当产物，openpyxl 现写；不读 samples、不联网），
    走**真入口** `_open_compare`（队里转好了的一条、「转出来的文件」右键「对照」都走它）；自己排的计时器认出那扇窗、
    等两边都读完摆上、核对左边是 PDF（一页）、右边是表（合并格并起来了），再关掉。没 exec 到就抛（不许空跑报绿）。
    返回 (说明, 可调对象)。
    """
    label = "整理页 对照（左原件 / 右产物）"

    def run() -> None:
        from pathlib import Path

        from openpyxl import Workbook
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication
        from reportlab.pdfgen import canvas

        from ui.widgets.compare_dialog import CompareDialog

        pdf = Path(str(workdir)) / "win7_sweep_compare.pdf"
        page = canvas.Canvas(str(pdf))
        page.drawString(72, 720, "BL-503 1654 x 2200")
        page.save()
        xlsx = Path(str(workdir)) / "win7_sweep_compare.xlsx"
        book = Workbook()
        ws = book.active
        ws["A1"] = "加工承揽合同"
        ws.merge_cells("A1:C1")
        ws["A2"], ws["B2"], ws["C2"] = "编号", "宽", "高"
        ws["A3"], ws["B3"], ws["C3"] = "BL-503", 1654, 2200
        book.save(str(xlsx))
        seen: list = []
        checked: list = []
        problems: list = []
        real_exec = CompareDialog.exec

        def spy(self, *a, **k):
            seen.append(True)
            return real_exec(self, *a, **k)

        def closer(tries=[0]) -> None:                                   # noqa: B006 - 一次 run 里共用的计数
            m = QApplication.activeModalWidget()
            if isinstance(m, CompareDialog):
                if m.left.kind == "loading" or m.right.kind == "loading":
                    tries[0] += 1
                    if tries[0] < 400:
                        QTimer.singleShot(30, closer)
                        return
                checked.append(True)
                if m.left.kind != "pdf" or m.left.viewer.page_count() != 1:
                    problems.append(f"左边没摆出 PDF：{m.left.kind}")
                if m.right.kind != "table" or m.right.table.columnSpan(0, 0) != 3:
                    problems.append(f"右边没摆出表或合并格没并：{m.right.kind}")
                m.reject()
                return
            tries[0] += 1
            if tries[0] < 400:
                QTimer.singleShot(30, closer)

        saved = fmt._exec_dialogs                                         # noqa: SLF001
        CompareDialog.exec = spy
        try:
            fmt._exec_dialogs = True                                      # noqa: SLF001
            QTimer.singleShot(30, closer)
            fmt._open_compare([(str(pdf), pdf.name)], [(str(xlsx), xlsx.name)], "", "排查")   # noqa: SLF001
        finally:
            CompareDialog.exec = real_exec
            fmt._exec_dialogs = saved                                     # noqa: SLF001
        if not seen:
            raise RuntimeError("对照窗没有真弹出来")
        if problems:
            raise RuntimeError("；".join(problems))

    return label, run


def erp_entry_case(fmt):
    """整理页「转出来的文件」右键「录入 ERP…」弹的确认窗（2026-10-24，ConfirmDialog，真 exec 得到）。
    喂一行静态假产物（按合同版式填出来的值）、临时给一个当前单；关掉按取消算、库里一个字不写。
    窗没弹出来就抛（入口早退也算失败）。跑完把整理页复位。返回 (说明, 可调对象)。"""
    label = "整理页 录入 ERP（确认窗）"

    def run() -> None:
        row = {"src_path": "win7_sweep_fake_contract.xlsx", "archive_path": "", "kind": "export", "doc_kind": "converted",
               "erp": {"layout": "contract", "data": {"customer": "示例客户", "project_name": "示例项目",
                                                      "order_date": "2026 年 10月 24日", "requirements": "精磨四边。",
                                                      "items": [{"glass_no": "B-1", "product_config": "6mm钢化",
                                                                 "width_mm": "1200", "height_mm": "2400", "qty": "2"}]}}}
        saved = (fmt.context_provider, fmt._exec_dialogs, fmt._hint.text())        # noqa: SLF001
        fmt.context_provider = lambda: {"order_id": 1, "customer": "示例客户"}
        fmt._exec_dialogs = True                                                    # noqa: SLF001
        before = getattr(fmt, "last_erp_entry", None)
        try:
            fmt._erp_entry_for(row)                                                 # noqa: SLF001
            dlg = getattr(fmt, "last_erp_entry", None)
            if dlg is None or dlg is before:
                raise RuntimeError(f"「录入 ERP」的确认窗没弹出来：提示条写的是「{fmt._hint.text()}」")  # noqa: SLF001
        finally:
            fmt.context_provider, fmt._exec_dialogs = saved[0], saved[1]           # noqa: SLF001
            fmt._hint.setText(saved[2])                                             # noqa: SLF001

    return label, run


def erp_push_case(fmt):
    """整理页「录进 ERP…」那一窗（2026-11-18，`ui/widgets/erp_push_dialog.py`，QDialog，真 exec 得到）。
    喂一份静态的 Plan（不连 ERP：客户对上、一行产品没对上摆候选、合同户新建一张销售合同），关掉按取消算。
    返回 (说明, 可调对象)。"""
    label = "整理页 录进 ERP（挑选窗）"

    def run() -> None:
        from bll.erp_api import order_push, sales_contract
        from bll.erp_api.settings import order_settings
        from ui.widgets.erp_push_dialog import ErpPushDialog

        lines = [{"glass_no": "B-1", "product": "6mm钢化", "item": None,
                  "candidates": [{"ItemID": 1, "ItemName": "6mm白玻钢化"}], "width": 1200, "height": 2400, "qty": 2,
                  "price": 100, "area": None, "amount": None},
                 {"glass_no": "B-2", "product": "8mm钢化", "item": {"ItemID": 2, "ItemName": "8mm白玻钢化"},
                  "candidates": [], "width": 600, "height": 900, "qty": 1, "price": 150, "area": None, "amount": None}]
        plan = order_push.Plan(draft={}, settings=order_settings({"erp": {}}),
                               customer={"CTNo": "1", "CTName": "示例客户", "IsHT": "T"}, lines=lines,
                               delivery_date="2026-11-25", contract_required=True, contract_mode="new")
        plan.new_contract = sales_contract.new_lines(lines)
        ErpPushDialog(plan, parent=fmt.dialog_parent()).exec()

    return label, run


def erp_push_new_customer_case(fmt):
    """同一扇「录进 ERP」窗，客户对不上、人点了「新建客户」之后的样子（新建客户那一块露出来；2026-11-18 第 4 期）。
    静态 Plan，不连 ERP（那一块的下拉要从 ERP 取，这里空着）。返回 (说明, 可调对象)。"""
    label = "整理页 录进 ERP（新建客户）"

    def run() -> None:
        from bll.erp_api import masterdata, order_push, sales_contract
        from bll.erp_api.settings import order_settings
        from ui.widgets.erp_push_dialog import ErpPushDialog

        lines = [{"glass_no": "B-1", "product": "6mm白玻钢化", "item": {"ItemID": 1, "ItemName": "6mm白玻钢化"},
                  "candidates": [], "width": 1200, "height": 2400, "qty": 2, "price": 100, "area": None, "amount": None}]
        plan = order_push.Plan(draft={"customer": "示例新客户"}, settings=order_settings({"erp": {}}), lines=lines,
                               delivery_date="2026-11-25")
        plan.new_contract = sales_contract.new_lines(lines)
        order_push.choose_new_customer(plan, masterdata.NewCustomer(name="示例新客户", province="河北省"))
        ErpPushDialog(plan, parent=fmt.dialog_parent()).exec()

    return label, run


def erp_new_product_case(fmt):
    """「录进 ERP」窗里点了「新建产品」开出来的那一窗（2026-12-02，`ui/widgets/erp_new_product_dialog.py`，QDialog，
    真 exec 得到）：合同上的产品 ERP 里没有，一层一行挑 ERP 的层。静态 Plan（产品清单只有两个现成的），不连 ERP。
    返回 (说明, 可调对象)。"""
    label = "整理页 录进 ERP（新建产品）"

    def run() -> None:
        from bll.erp_api import order_push
        from bll.erp_api.settings import order_settings
        from ui.widgets.erp_new_product_dialog import ErpNewProductDialog

        lines = [{"glass_no": "B-1", "product": "6mm超白钢化+12A+6mm超白钢化", "item": None, "candidates": [],
                  "width": 1200, "height": 2400, "qty": 2, "price": 100, "area": None, "amount": None}]
        plan = order_push.Plan(draft={}, settings=order_settings({"erp": {}}), lines=lines)
        plan.catalog = [{"ItemID": 1, "ItemName": "6mm超白钢化+12A+6mm超白钢化", "Placed": "F"},
                        {"ItemID": 2, "ItemName": "5mm白玻钢化+9A+5mm白玻钢化"}]
        ErpNewProductDialog(plan, 0, parent=fmt.dialog_parent()).exec()

    return label, run


def erp_new_layer_case(fmt):
    """「新建产品」那一窗里某一层挑「新建这一层」开出来的那一窗（2026-12-04，`ui/widgets/erp_new_layer_dialog.py`，QDialog，
    真 exec 得到）：照 ERP 产品定义窗那几格从字典里挑一层玻璃。静态字典，不连 ERP。返回 (说明, 可调对象)。"""
    label = "整理页 录进 ERP（新建这一层）"

    def run() -> None:
        from bll.erp_api import new_layer
        from ui.widgets.erp_new_layer_dialog import ErpNewLayerDialog

        dicts = new_layer.Dicts(rows={
            "ddItemGPly": [{"FName": f"{n}mm", "Name": f"{n}mm({n})"} for n in (8, 12, 15)],
            "ddItemGColor": [{"FName": "超白", "NameMemo": "超白(SC)"}, {"FName": "白玻", "NameMemo": "白玻(C)"}],
        }, stype=[{"FName": "钢化", "Name": "钢化(T)"}, {"FName": "无处理", "Name": "无处理"}],
            surdeal=[{"FName": "彩釉", "Name": "彩釉(CY)"}])
        form = {"kind": "玻璃", "dicts": dicts, "prefill": {"kind": "玻璃", "ply": "15mm", "color": "超白", "temper": "钢化"},
                "combos": [("0", "0")], "names": []}
        ErpNewLayerDialog(form, part="15mm超白钢化", parent=fmt.dialog_parent()).exec()

    return label, run


def erp_region_case(fmt):
    """「录进 ERP」窗里点「项目地区」开出来的那一窗（2026-12-08，`ui/widgets/erp_region_dialog.py`，QDialog，真 exec 得到）：
    省、市、区县三格照地区表摆。静态地区表，不连 ERP。返回 (说明, 可调对象)。"""
    label = "整理页 录进 ERP（项目地区）"

    def run() -> None:
        from ui.widgets.erp_region_dialog import ErpRegionDialog

        tree = {"中国": ["河北省", "山东省"], "河北省": ["沧州市"], "沧州市": ["青县", "沧县"]}
        ErpRegionDialog(lambda name: tree.get(name, []), ("河北省", "沧州市", ""), parent=fmt.dialog_parent()).exec()

    return label, run


def erp_scan_review_case(fmt):
    """扫描件录进 ERP 之前的「核对明细」（2026-11-21，`ui/widgets/erp_scan_review_dialog.py`，QDialog，真 exec 得到）。
    喂一份静态的待录入单（两片、一行附加计费、有一格对不上），关掉按取消算。返回 (说明, 可调对象)。"""
    label = "资源页 录进 ERP（核对扫描件明细）"

    def run() -> None:
        from ui.widgets.erp_scan_review_dialog import ErpScanReviewDialog

        draft = {"scanned": True, "customer": "示例客户", "order_date": "2026-11-21",
                 "items": [{"glass_no": "A-1", "product_config": "6mm白玻钢化", "width_mm": "1000", "height_mm": "2000",
                            "qty": "1", "unit_price": "120", "area_m2": "2", "amount": "240"},
                           {"glass_no": "A-2", "product_config": "6mm白玻钢化", "width_mm": "500", "height_mm": "600",
                            "qty": "1", "unit_price": "120", "area_m2": "3", "amount": "360"}],
                 "contract_extras": [{"name": "粘附框", "qty": "10", "unit": "米", "unit_price": "45", "amount": "450"}]}
        ErpScanReviewDialog(draft, parent=fmt.dialog_parent()).exec()

    return label, run


def caption_close_case(window):
    """壳层「标题栏关闭（有草稿）」：自绘标题栏右上角那颗关闭键（2026-09-28 真无边框）。

    它等于窗口系统的 ×：有没保存的草稿时要问，问的是菜单「退出」那一扇 `ConfirmDialog`
    （`_ask_to_exit`）。离屏上窗框走 `close()` 那条退路（`closing_from_titlebar()` 为真），
    进的是 `closeEvent` 同一道闸门。这一条把「点关闭键 → 弹确认框 → 被 close_modals 取消 →
    窗口留着」真走一遍：草稿用一句静态的话顶上（不建真草稿、不连库）。
    **不许空跑**：确认框没弹出来、或者取消之后窗口照样往下关（各页 on_leave、眼睛收干净）都抛。
    主窗口原先没显示就先显示（没显示过的窗，关闭键在真机上根本点不到），跑完藏回去、草稿那句拿掉。
    返回 (说明, 可调对象)。
    """
    label = "壳层 标题栏关闭（有草稿）"

    def run() -> None:
        from PySide6.QtCore import QEvent, QObject
        from PySide6.QtWidgets import QApplication

        from ui.widgets.confirm_dialog import ConfirmDialog

        shown: list = []

        class _Watch(QObject):
            """确认框是在 closeEvent 里面建的，拿不到它本人——在全应用上看「有没有一扇确认框露出来」。"""

            def eventFilter(self, obj, ev):                          # noqa: N802 - Qt 的名字
                if ev.type() == QEvent.Type.Show and isinstance(obj, ConfirmDialog):
                    shown.append(obj.windowTitle())
                return False

        app = QApplication.instance()
        watch = _Watch()
        was_hidden = window.isHidden()
        window._unsaved_reasons = lambda: ["客户页有一份没保存的草稿"]    # noqa: SLF001 - 实例上顶一下
        app.installEventFilter(watch)
        try:
            if was_hidden:
                window.show()
                app.processEvents()
            window.title_bar().caption.close_button.click()
            if not shown:
                raise RuntimeError("点了标题栏的关闭键，确认框没弹出来：这一条是空跑。")
            if window._eye_ctl._disposed:                                 # noqa: SLF001
                raise RuntimeError("确认框取消了，窗口却照样往下关了（眼睛已经收掉）。")
            if window.isHidden():
                raise RuntimeError("确认框取消了，窗口却关掉了。")
        finally:
            app.removeEventFilter(watch)
            try:
                del window._unsaved_reasons                                # noqa: SLF001 - 拿掉实例上那一句
            except AttributeError:
                pass
            if was_hidden:
                window.hide()

    return label, run


def _tiny_pdf(path, text: str = "BL-503"):
    """手搓一份单页 PDF，页上印一串 `text`（给高亮去找）。xref 偏移量算准，PDFium 不用重建。"""
    from pathlib import Path

    stream = ("BT /F1 18 Tf 20 100 Td (%s) Tj ET" % text).encode("latin-1")
    objs = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]"
        b"/Resources<</Font<</F1 5 0 R>>>>/Contents 4 0 R>>",
        b"<</Length %d>>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n" % (len(objs) + 1)
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    p = Path(str(path))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(bytes(out))
    return p


def pdf_preview_entry(check, workdir):
    """`PdfPreviewDialog`：接单页双击 PDF、核对页「跳到某页并点亮」两个真实入口共用的那扇窗。

    **有 PDF 渲染库（pdfium，两份安装包都带着，2026-10-12 起 Win7 版也在应用内预览）**：走核对页 `_open_plan`
    那条真入口（一份手搓的单页 PDF，停第 1 页、点亮「BL-503」），真 exec 到——返回的第三格是 True，
    算进「点了 N 个模态入口」。
    **缺渲染库**（pypdfium2 装不上 / 坏了）：两个入口走降级、不弹窗，退回系统程序打开。
    这时不 exec、不算模态入口，但**要登记一行说明**（第三格 False，可调对象返回那一行），
    而不是静默不登记——doc 21 点名的就是「名单里没有一行字说明这一点」。
    降级那一半仍然把窗构造一遍：核对页真会构造它（`ok` 为假才退回系统程序），构造在 PySide2 上抛了就是真问题。

    两条路都**绝不替人打开外部程序**：预览没建起来时核对页会退回系统程序，这里临时把那两个
    出口换成抛错——走到那一步就是这一条失败，而不是在排查机器上弹出一个 Edge。
    返回 (说明, 可调对象, 是不是模态入口)。
    """
    from pathlib import Path

    import ui.widgets.pdf_viewer as pdf_viewer

    pdf = _tiny_pdf(Path(str(workdir)) / "win7_sweep" / "sweep_sample.pdf")
    ok, why = pdf_viewer.available()
    label = "PDF 预览（接单页双击 PDF / 核对页跳到某页并点亮）"

    if not ok:
        def degraded() -> str:
            parent = check.dialog_parent()
            dlg = pdf_viewer.PdfPreviewDialog(pdf, parent, page=1, highlight="BL-503")
            try:
                if dlg.ok:
                    raise RuntimeError("available() 说这台机器缺 PDF 渲染库，预览窗却建起来了。")
                if "系统程序" not in dlg.why_not:
                    raise RuntimeError(f"降级那句话没指去系统程序：「{dlg.why_not}」")
            finally:
                dlg.shutdown()
                dlg.deleteLater()
            return ("缺 PDF 渲染库，走降级、不弹：两个入口都退回系统程序打开，"
                    f"窗构造得出来、降级那句人话在——「{why}」")

        return label, degraded, False

    def run() -> None:
        from PySide6.QtCore import QEvent, QObject
        from PySide6.QtWidgets import QApplication

        import bll.files_open as files_open
        from bll.check.locate import LocatePlan

        def refuse(*_a, **_k):
            raise RuntimeError("PDF 预览没建起来，走到了系统程序那条退路（排查不替人打开外部程序）。")

        shown: list = []

        class _Watch(QObject):
            """窗是在入口里面建的，拿不到它本人——就在全应用上看「有没有一扇预览窗露出来」。
            **不用定时器去瞄**：外面那三个关窗的定时器先到期的话，窗已经被关了才轮到瞄，
            明明弹过也会判成空跑（实测撞到：入口里第一次 import 就要几十毫秒）。"""

            def eventFilter(self, obj, ev):                          # noqa: N802 - Qt 的名字
                if ev.type() == QEvent.Type.Show and isinstance(obj, pdf_viewer.PdfPreviewDialog):
                    shown.append(obj.windowTitle())
                return False

        app = QApplication.instance()
        watch = _Watch()
        saved = (files_open.open_at_page, files_open.open_file, check._exec_dialogs)  # noqa: SLF001
        files_open.open_at_page = files_open.open_file = refuse
        check._exec_dialogs = True                                   # noqa: SLF001
        app.installEventFilter(watch)
        try:
            plan = LocatePlan(kind="pdf", path=str(pdf), page=1, highlight="BL-503",
                              depth="page", ok=True)
            check._open_plan(plan)                                   # noqa: SLF001
            if not shown:
                raise RuntimeError("PDF 预览窗没弹出来：核对页那条入口早退了，这一条是空跑。")
        finally:
            app.removeEventFilter(watch)
            files_open.open_at_page, files_open.open_file = saved[0], saved[1]
            check._exec_dialogs = saved[2]                           # noqa: SLF001

    return label, run, True


def image_preview_entry(check, workdir):
    """图片预览（接单页双击照片 / 核对页双击落在图片上的发现，2026-10-12 起走同一扇 `DocPreviewDialog`）。

    一张现画的 PNG，走核对页 `_open_plan(kind="image")` 那条真入口（`show_image_dialog`），真 exec 到；
    窗没弹出来就抛（入口早退也算失败，不许空跑报绿）。**绝不替人打开外部程序**：预览没建起来时
    `show_image_dialog` 会说读不出来、核对页不会退到系统程序，这里仍把那个出口换成抛错兜一道。
    返回 (说明, 可调对象)。
    """
    from pathlib import Path

    label = "图片预览（接单页双击图片 / 核对页跳到图片）"

    def run() -> None:
        from PySide6.QtCore import QEvent, QObject
        from PySide6.QtGui import QColor, QImage
        from PySide6.QtWidgets import QApplication

        import bll.files_open as files_open
        from bll.check.locate import LocatePlan
        from ui.widgets.doc_viewer import DocPreviewDialog

        png = Path(str(workdir)) / "win7_sweep" / "sweep_photo.png"
        png.parent.mkdir(parents=True, exist_ok=True)
        image = QImage(640, 480, QImage.Format.Format_RGB32)
        image.fill(QColor(200, 210, 230))
        image.save(str(png))

        def refuse(*_a, **_k):
            raise RuntimeError("图片预览没建起来，走到了系统程序那条退路（排查不替人打开外部程序）。")

        shown: list = []

        class _Watch(QObject):
            def eventFilter(self, obj, ev):                          # noqa: N802 - Qt 的名字
                if ev.type() == QEvent.Type.Show and isinstance(obj, DocPreviewDialog):
                    shown.append(obj.windowTitle())
                return False

        app = QApplication.instance()
        watch = _Watch()
        saved = (files_open.open_file, check._exec_dialogs)          # noqa: SLF001
        files_open.open_file = refuse
        check._exec_dialogs = True                                   # noqa: SLF001
        app.installEventFilter(watch)
        try:
            plan = LocatePlan(kind="image", path=str(png), depth="file", ok=True)
            check._open_plan(plan)                                   # noqa: SLF001
            if not shown:
                raise RuntimeError("图片预览窗没弹出来：核对页那条入口早退了，这一条是空跑。")
            if not any(t.startswith("预览：") for t in shown):
                raise RuntimeError(f"弹出来的窗标题不是「预览：…」：{shown}")
        finally:
            app.removeEventFilter(watch)
            files_open.open_file = saved[0]
            check._exec_dialogs = saved[1]                           # noqa: SLF001

    return label, run


def png_1x1() -> bytes:
    """一枚 1×1 的红点 PNG（现画；Pillow 两份安装包都带着，手打的字节常量 CRC 容易错）。"""
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGBA", (1, 1), (220, 20, 20, 255)).save(buf, format="PNG")
    return buf.getvalue()


def make_lossy_xlsx(path, *, image_id: str = "ID_6B0C5D6F"):
    """手造一份「WPS 嵌入格图片」的 xlsx：C1 写着 `=DISPIMG("ID",1)`，包里多 `xl/cellimages.xml` + rels + 一张 PNG。

    openpyxl 保存会把这三样整个丢掉——Excel 页「保存会丢东西要先问」那一问、AI 工具的拒绝、
    `read_cell_images` 认格子，都拿它当样本（排查脚本与 `tests/test_excel_images_offscreen.py` 共用这一份）。
    """
    import zipfile
    from pathlib import Path

    from openpyxl import Workbook

    p = Path(str(path))
    p.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "料单"
    ws["A1"] = "编号"
    ws["B1"] = 1200
    ws["C1"] = f'=DISPIMG("{image_id}",1)'
    ws["A2"] = "BL-503"
    wb.save(str(p))
    cell_images = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<etc:cellImages xmlns:etc="http://www.wps.cn/officeDocument/2017/etCustomData"'
        ' xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"'
        ' xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
        ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<etc:cellImage><xdr:pic><xdr:nvPicPr><xdr:cNvPr id="2" name="%s"/><xdr:cNvPicPr/></xdr:nvPicPr>'
        '<xdr:blipFill><a:blip r:embed="rId1"/><a:stretch><a:fillRect/></a:stretch></xdr:blipFill>'
        '<xdr:spPr><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></xdr:spPr></xdr:pic></etc:cellImage>'
        '</etc:cellImages>' % image_id)
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"'
        ' Target="media/image9.png"/></Relationships>')
    with zipfile.ZipFile(str(p), "a", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/cellimages.xml", cell_images)
        z.writestr("xl/_rels/cellimages.xml.rels", rels)
        z.writestr("xl/media/image9.png", png_1x1())
    return p


def excel_lossy_save_case(excel, workdir):
    """Excel 页「保存会丢东西要先问」（2026-10-12）：一份带 WPS 嵌入格图片的 xlsx，打开、改一格、点保存
    → `ConfirmDialog`「这份表里的…存不进去，照样保存？」真 exec（外面的计时器会取消它），
    取消之后文件没被写、改动还在。窗没弹出来就抛（不许空跑报绿）。跑完把页面复位。返回 (说明, 可调对象)。
    """
    from pathlib import Path

    label = "Excel 页 保存会丢掉格子里的图片（确认框）"

    def run() -> None:
        from PySide6.QtCore import QEvent, QObject
        from PySide6.QtWidgets import QApplication

        from ui.widgets.confirm_dialog import ConfirmDialog

        xlsx = make_lossy_xlsx(Path(str(workdir)) / "win7_sweep" / "sweep_lossy.xlsx")
        before = xlsx.read_bytes()
        shown: list = []

        class _Watch(QObject):
            def eventFilter(self, obj, ev):                          # noqa: N802 - Qt 的名字
                if ev.type() == QEvent.Type.Show and isinstance(obj, ConfirmDialog):
                    shown.append(obj.windowTitle())
                return False

        app = QApplication.instance()
        watch = _Watch()
        saved = (excel._exec_dialogs, excel._path, excel._file_id)  # noqa: SLF001
        app.installEventFilter(watch)
        try:
            excel._exec_dialogs = False                              # noqa: SLF001 - 打开时不问丢改动
            excel._dirty = {}                                        # noqa: SLF001
            excel.open_path(str(xlsx))
            if not excel._lossy:                                     # noqa: SLF001
                raise RuntimeError("这份手造的 xlsx 没被认出「保存会丢东西」，确认框根本不会弹。")
            excel._exec_dialogs = True                               # noqa: SLF001
            excel._table.item(0, 1).setText("1300")                  # noqa: SLF001
            excel._save()                                            # noqa: SLF001
            if not shown:
                raise RuntimeError("点了保存，「保存会丢东西」的确认框没弹出来：这一条是空跑。")
            if xlsx.read_bytes() != before:
                raise RuntimeError("确认框被取消了，文件却被写了。")
            if not excel._dirty:                                     # noqa: SLF001
                raise RuntimeError("确认框被取消了，改动却被当成存上了。")
        finally:
            app.removeEventFilter(watch)
            excel._dirty = {}                                        # noqa: SLF001
            excel._sync_save_btn()                                   # noqa: SLF001
            excel._exec_dialogs = saved[0]                           # noqa: SLF001
            excel._path, excel._file_id = saved[1], saved[2]         # noqa: SLF001

    return label, run


def main() -> int:
    # **先隔离库，再建窗口**（2026-09-24 补，理由同 win7_click_sweep.py 开头那段：
    # 逐页 `_go` 会触发接单页「无号单自动补 LS 号」的写库，验证动作不许改生产数据）
    from main import _isolate_db_for_selftest

    sandbox = _isolate_db_for_selftest()
    print("库已隔离到临时目录：", sandbox)

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from ui.styles.loader import apply_app_styles

    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    apply_app_styles(app)

    from activity.main_window import MainWindow

    window = MainWindow()
    pages = dict(window._pages)                        # noqa: SLF001
    for key in pages:
        window._go(key)                                # noqa: SLF001

    def close_modals() -> None:
        for _ in range(8):
            w = QApplication.activeModalWidget() or QApplication.activePopupWidget()
            if w is None:
                return
            w.reject() if hasattr(w, "reject") else w.close()

    orders, check, fmt = pages.get("orders"), pages.get("check"), pages.get("format")
    for page in (orders, check, fmt):
        if page is not None and hasattr(page, "_exec_dialogs"):
            page._exec_dialogs = True                  # noqa: SLF001
        if page is not None and hasattr(page, "_confirm_dialogs"):
            page._confirm_dialogs = True               # noqa: SLF001

    # (说明, 可调对象)。全部是**会 exec 模态**的入口；取消/关掉都算通过——
    # 这一关看的是「弹得出来、不炸」，业务结果另有离屏用例把关。
    #
    # ⚠ 2026-09-14 查明的覆盖缺口，别把这一关的绿当成「模态都验过了」：
    # ① 「接单页 删除合同号（确认框）」在没有当前单时**走的是 `oid is None` 那条早退**，
    #    根本没弹框——这一条一直是空跑。
    # ② **`QMessageBox.exec()` 在 PySide2 + offscreen 上必段错误**（退出码 139），
    #    与怎么关它无关（close / done / Esc 三种关法都炸），与是不是我们的代码无关
    #    （拿现成的 `orders_activity._confirm` 直接调也炸）。
    #    所以本仓所有基于 QMessageBox 的确认框，在这一关上**一个都没真正 exec 过**。
    #    真机（Qt5.15 有平台插件）上会不会炸没有证据——没有 Win7 真机之前别下结论。
    #    新功能因此**不再新增 QMessageBox 确认框**：格式页「按图上的比例转 DXF」改成
    #    「点一次「确认转换」回显比例、再点一次才转」的两步式，不走模态（2026-09-14 定的时候
    #    入口还是双击转换树上那一条，2026-09-16 下拉取代转换树之后改成点「确认转换」）。
    cases = []
    if orders is not None:
        cases += [
            # 2026-10-23 只用订单号：「新建合同号」改叫「新建订单」、「换合同号」改叫「填 / 改订单号」，
            # 「填单据号」那一扇删了（单据号弃用）
            ("接单页 新建订单", lambda: orders._new_order_dialog()),            # noqa: SLF001
            ("接单页 填订单号", lambda: orders.rename_current_order()),
            ("接单页 客户资料", lambda: orders.customer_profile_dialog()),
            ("接单页 改单据类型", lambda: orders._change_doc_kind(               # noqa: SLF001
                [{"id": 1, "doc_kind_zh": "未分类"}])),
            ("接单页 归到哪一单", lambda: orders._pick_target_order()),          # noqa: SLF001
            ("接单页 删除订单（确认框）", lambda: orders.delete_current_order()),
        ]
    if check is not None:
        cases += [
            ("核对页 从这一单的文件里选", lambda: check._pick_from_order_files(  # noqa: SLF001
                check._boxes[0])),                                               # noqa: SLF001
            ("核对页 点核对框（菜单）", lambda: check.show_box_menu()),
        ]
    if fmt is not None and hasattr(fmt, "_choose_order_file"):
        cases.append(("格式页 从本单文件里选", lambda: fmt._choose_order_file("scan")))  # noqa: SLF001
    if fmt is not None:
        # PDF 方向确认窗（2026-09-18 加）。**它是 QDialog 不是 QMessageBox**，
        # 所以上面那条「QMessageBox 在 PySide2 + offscreen 上必段错误」的缺口不适用，
        # 这一关对它是真 exec 得到的。2026-10-14 改成逐页（左边一列缩略图在后台线程里渲）：
        # 样本改成现造的三页 PDF（原先用 samples 里的真合同，samples 不在就整条跳过），见 `rotate_dialog_case`。
        cases.append(rotate_dialog_case(fmt, sandbox))
        # 几份图纸转 PDF 先问「分开转 / 并成一份」（2026-10-14 加，QDialog）。见 `drawings_pdf_choice_case`
        cases.append(drawings_pdf_choice_case(fmt))
        # 「其他」那条放空白表之后问它是什么单据（2026-11-13 加，QDialog）。见 `custom_kind_case`
        cases.append(custom_kind_case(fmt))
        # 文件框里 PDF 选页的平铺窗（2026-10-21 加，QDialog）。见 `pdf_pages_case`
        cases.append(pdf_pages_case(fmt, sandbox))
        # 原件与产物「对照」窗（2026-10-21 加，QDialog，读文件在线程里）。见 `compare_window_case`
        cases.append(compare_window_case(fmt, sandbox))
        # 「录入 ERP…」存成待录入单之前的确认窗（2026-10-24 加，ConfirmDialog）。见 `erp_entry_case`
        cases.append(erp_entry_case(fmt))
        # 「录进 ERP…」那一窗（2026-11-18，ErpPushDialog）。见 `erp_push_case`
        cases.append(erp_push_case(fmt))
        cases.append(erp_push_new_customer_case(fmt))
        # 「新建产品」那一窗（2026-12-02，QDialog）。见 `erp_new_product_case`
        cases.append(erp_new_product_case(fmt))
        # 「新建这一层」那一窗（2026-12-04，QDialog）。见 `erp_new_layer_case`
        cases.append(erp_new_layer_case(fmt))
        # 「项目地区」那一窗（2026-12-08，QDialog）。见 `erp_region_case`
        cases.append(erp_region_case(fmt))
        # 扫描件录进 ERP 之前的「核对明细」（2026-11-21，QDialog）。见 `erp_scan_review_case`
        cases.append(erp_scan_review_case(fmt))

    # 「转换规则」编辑窗（2026-09-18 加）2026-09-30 撤掉了：转换规则并进 AI 规则库，那颗键改成跳到
    # 知识库「AI 规矩」页签，不再弹窗，这一关少一个模态入口。
    # 2026-10-05 那颗键又开窗了：只列眼前这一条转换会带的规则的小窗（QDialog，真 exec 得到）。见 `rules_window_case`
    if fmt is not None and hasattr(fmt, "_open_rules"):
        cases.append(rules_window_case(fmt))

    # 整理页「逐格核对识别结果」（2026-09-25 P9 补登记，doc 21 §4.3 说它是**风险最高的遗漏**）：
    # 识别件转换前挡着的那一扇，铁律 1/2/3 的人工防线。裸 QDialog，真 exec 得到；静态假数据，
    # 走真入口 `_ensure_reviewed`，窗没弹出来算失败。见上面 `review_dialog_case`。
    if fmt is not None and hasattr(fmt, "_ensure_reviewed"):
        cases.append(review_dialog_case(fmt))

    # `PdfPreviewDialog`（同批补登记）：有渲染库（pdfium，两份包都带）就走核对页跳页点亮那条真入口、真 exec；
    # 缺渲染库时两个入口**本来就不弹**——那时不算模态入口，但要在结果里登记一行说明，
    # 别让人以为这扇窗被漏掉了。见上面 `pdf_preview_entry`。
    degraded = []
    if check is not None:
        pdf_label, pdf_fn, pdf_modal = pdf_preview_entry(check, sandbox)
        (cases if pdf_modal else degraded).append((pdf_label, pdf_fn))
        # 图片走同一扇窗（2026-10-12）：不依赖渲染库，恒是模态入口
        cases.append(image_preview_entry(check, sandbox))
        # 核对框里「核对项」那一扇（2026-11-04 加，QDialog）。见 `check_items_case`
        cases.append(check_items_case(check, sandbox))

    if fmt is not None:
        # 缺漏确认窗（2026-09-20 加）。它在**落文件之前**挡着，Win7 上要是它一弹就崩，
        # 人就再也出不了一份合同——所以这一条必须进这关。QDialog，真 exec 得到。
        def _missing_dialog():
            from ui.widgets.missing_info_dialog import MissingInfoDialog

            # 跑两遍比一比那几格是能自己写的下拉（2026-10-23），一起 exec 一次
            dlg = MissingInfoDialog("加工承揽合同（附明细表）",
                                    [("contract_no", "合同号：＿＿", ""),       # 模板上那一格的标签（合同单据上照旧叫合同号）
                                     ("order_date", "订货时间：＿＿", ""),
                                     ("twice:items.0.size", "B-1 高×宽（mm）", "")], fmt,
                                    choices={"twice:items.0.size": ["6879×1009", "1009×6879"]})
            return dlg.exec()

        cases.append(("格式页 缺漏确认窗", _missing_dialog))

    # 对话页「解析入库 · 挂到哪一单」（2026-09-20 加）。它挡在解析入库之前，
    # 崩了就等于对话页再也导不进一份单据。QDialog，真 exec 得到。
    def _parse_target_dialog():
        from ui.widgets.parse_target_dialog import ParseTargetDialog

        dlg = ParseTargetDialog(
            "26.8.13山东冠鲁料单.xls", "老版 Excel　·　看文件名像料单",
            orders=[{"id": 1, "order_no": "JX260920001", "project_name": "歇甲庄村 A 地块"}],
            current={"order_id": 1, "order_no": "JX260920001", "project": "歇甲庄村 A 地块"})
        return dlg.exec()

    cases.append(("对话页 解析入库挂哪一单", _parse_target_dialog))

    # 确认小窗（2026-09-24 起替掉三处 QMessageBox：表格删除、资源页删除类、退出；P5 又换了知识库与
    # 词典那三处，2026-09-26 换了对话页删对话，Excel 页不保存就走那一问也换了——全仓已没有 QMessageBox，
    # 见 ui/widgets/confirm_dialog.py 文件头）。
    # 它是 QDialog，这一关**真 exec 得到**——以前那三处在这里要么早退空跑、要么根本没登记。
    def _confirm_danger():
        from ui.widgets.confirm_dialog import ConfirmDialog

        return ConfirmDialog(window, "确认删除", "从列表中删除选中的 1 条订单？",
                             confirm_text="删除", danger=True).exec()

    cases.append(("通用确认小窗（删除类）", _confirm_danger))

    # 对话页 删除对话（2026-09-26 从 QMessageBox 换成 ConfirmDialog）：入口是页面的 `_delete_confirm`
    # ——`_delete_session` 弹的就是它建的那一扇（同一份字、同一种键），这里不用真建会话。
    chat = pages.get("chat")
    if chat is not None and hasattr(chat, "_delete_confirm"):
        cases.append(("对话页 删除对话（确认框）",
                      lambda: chat._delete_confirm("示例对话", 3).exec()))     # noqa: SLF001
    if chat is not None and hasattr(chat, "_mode_dialog"):
        # 明言AI「模式切换」里的「创建工作模式…」（2026-10-16，QDialog）与删人建模式前那扇确认小窗
        cases.append(("对话页 创建工作模式", lambda: chat._mode_dialog().exec()))          # noqa: SLF001
        cases.append(("对话页 删除工作模式（确认框）",
                      lambda: chat._mode_delete_confirm("示例模式").exec()))              # noqa: SLF001
    if chat is not None and hasattr(chat, "_rule_optimize_dialog"):
        # 明言AI 常用工具栏「优化转换规则」那扇窗（2026-11-01，QDialog：两个文件框 + 改哪几类规则）
        cases.append(("对话页 优化转换规则", lambda: chat._rule_optimize_dialog().exec()))  # noqa: SLF001

    def _picker_case():
        # 侧栏「权限管理」挑人的小窗（2026-11-01，QDialog：「全部 / 只看和这些人相关的」+ 可勾的名单）
        from bll.auth.access_admin import Person
        from ui.widgets.people_picker_dialog import PeoplePickerDialog

        people = [Person("u:a", "甲", "a", True), Person("u:b", "乙", "b", True), Person("n:丙", "丙")]
        return PeoplePickerDialog(people, {"n:丙"}, title="甲能看到的文件夹", scope_mode=True,
                                  fixed_keys={"u:a"}).exec()

    cases.append(("权限管理 能看到的文件夹（挑人）", _picker_case))
    outsource = pages.get("outsource")
    if outsource is not None and hasattr(outsource, "share_files"):
        # 侧栏「外协管理」给选中的文件挑外协人员那一扇（2026-11-02，PeoplePickerDialog）：不连库——
        # 往页面里塞一单一份文件与一个外协人员，选中那一行就能真 exec；关掉 = 什么都不发
        def _share_case(p=outsource):
            from bll.auth.outsource_admin import Outsourcer

            saved = (p._order_id, list(p._files), dict(p._shares), list(p._people), p._exec_dialogs)  # noqa: SLF001
            p._order_id, p._shares, p._exec_dialogs = 1, {}, True                                   # noqa: SLF001
            p._files = [{"id": 1, "name": "示例合同.pdf", "orig_name": "示例合同.pdf",               # noqa: SLF001
                         "doc_kind": "contract", "created_at": ""}]
            p._people = [Outsourcer("wx", "外协甲")]                                                  # noqa: SLF001
            try:
                p._fill_files()                                                                     # noqa: SLF001
                p._file_table.selectRow(0)                                                          # noqa: SLF001
                return p.share_files()
            finally:
                p._order_id, p._files, p._shares, p._people, p._exec_dialogs = saved                # noqa: SLF001
                p._fill_files()                                                                     # noqa: SLF001

        cases.append(("外协管理 外协可见（挑人）", _share_case))

    # 车间页的两扇小窗（2026-12-02 车间草稿本，QDialog）：「车间名单」与「指定图纸」。页面上真弹的就是这两个类（数据由页面在后台读好
    # 交进来）；这里喂示例数据、不连库，关掉 = 什么都不存
    def _shop_crew():
        from ui.widgets.shop_crew_dialog import ShopCrewDialog

        return ShopCrewDialog([{"username": "w1", "name": "王师傅", "role": "worker", "steps": ["钢化"], "active": True}],
                              ["切割", "磨边", "钢化"], admin=False, parent=window).exec()

    def _shop_pin():
        from ui.widgets.shop_pin_dialog import ShopPinDialog

        return ShopPinDialog(task_no="JX260801004.1", rows=[{"key": "r1", "seq": 1, "glass_no": "BL-01", "w": 1000,
                                                             "h": 2000}],
                             pages=[{"key": "dp1", "file": "加工图.dwg", "page": 1, "title": "BLJG-201", "unused": True}],
                             pins={}, parent=window).exec()

    cases += [("车间页 车间名单", _shop_crew), ("车间页 指定图纸", _shop_pin)]
    access = pages.get("access")
    if access is not None and hasattr(access, "_delete_confirm"):
        # 「岗位」那一段删岗位之前那一问（2026-11-02，ConfirmDialog）：页面上真弹的就是它建的那一扇（同一份字、同一种键），
        # 不走 `delete_role`——那一条先要表里有一个没人用的岗位，没有就早退空跑。关掉 = 什么都不删
        cases.append(("权限管理 删除岗位（确认框）",
                      lambda: access._delete_confirm("营运").exec()))                     # noqa: SLF001
    if access is not None and hasattr(access, "_register_dialog"):
        # 「人员」那一段「新建账号…」那一扇（2026-11-02，QDialog：账号 / 姓名 / 等级 / 岗位 / 密码）：页面上真弹的就是它建的
        # 那一扇。只 exec 不点「建账号」——关掉 = 一次请求都不发
        cases.append(("权限管理 新建账号", lambda: access._register_dialog().exec()))      # noqa: SLF001
    if access is not None and hasattr(access, "_reset_confirm"):
        # 「人员」那一段「重置密码…」之前那一问（2026-11-26，ConfirmDialog）：拿一个假的人建那一扇，关掉 = 一次请求都不发
        from bll.auth.access_admin import Member as _Member

        cases.append(("权限管理 重置密码（确认框）",
                      lambda: access._reset_confirm(_Member(username="demo", name="示例", membership_label="普通",
                                                            fixed=False, caps=(), limits=(), scope=None)).exec()))  # noqa: SLF001
    settings = pages.get("settings")
    if settings is not None and hasattr(settings, "_password_dialog"):
        # 设置页「修改密码…」那一扇（2026-11-26，QDialog：原密码 / 新密码 / 再输一次）。只 exec 不点「改密码」——关掉 = 一次请求都不发
        cases.append(("设置页 修改密码", lambda: settings._password_dialog().exec()))      # noqa: SLF001
    def _redraw_dialog():
        # 手画图转绘的确认窗（2026-12-02，QDialog：参数表 + 实时预览）。从空白起步那一种、中性基线当标准；关掉 = 不出图
        from bll.dwg import redraw_review
        from bll.dwg.draw import standard
        from ui.widgets.redraw_dialog import RedrawDialog

        dlg = RedrawDialog(redraw_review.blank(), standard.merged(None), window)
        try:
            return dlg.exec()
        finally:
            dlg.deleteLater()

    cases.append(("整理页 手画图转绘（确认窗）", _redraw_dialog))

    def _standard_history():
        # 设置页「绘图标准」的「历史」那一扇（2026-12-02，QDialog）：现造两版；关掉 = 不回滚
        from activity.drawing_standard_panel import StandardHistoryDialog
        from bll.dwg.draw import standard_form as form
        from bll.rules.model import Version

        versions = [Version(title="t", body="b", id=k, rule_id=1, no=k, decision=d, params={"name": "示例"},
                            created_by="示例", created_at=f"2026-12-0{k} 09:00:00")
                    for k, d in ((1, "superseded"), (2, "confirmed"))]
        dlg = StandardHistoryDialog(form.history_rows(versions, 2, review=True), window)
        try:
            return dlg.exec()
        finally:
            dlg.deleteLater()

    cases.append(("设置页 绘图标准的历史", _standard_history))

    def _template_mark():
        # 出单格式的标记窗（2026-12-03，QDialog：原件的样子 + 格子与列的两张表）。现造一张空白订单、不交给模型；
        # 关掉 = 什么都不存
        from openpyxl import Workbook

        from bll.formats import template_mark
        from ui.widgets.template_mark_dialog import TemplateMarkDialog

        wb = Workbook()
        ws = wb.active
        ws["A1"], ws["A3"], ws["B3"], ws["C3"], ws["D3"] = "客户名称：", "编号", "宽", "高", "数量"
        ws["A4"], ws["B4"], ws["C4"], ws["D4"] = "C1", 1000, 1500, 2
        dlg = TemplateMarkDialog(wb, template_mark.propose(wb), key="tpl-0000abcd", name="示例", base="order",
                                 ask_model=False, parent=window)
        try:
            return dlg.exec()
        finally:
            dlg.deleteLater()

    cases.append(("设置页 出单格式的标记窗", _template_mark))
    cases.append(("壳层 退出确认", lambda: window._confirm_exit()))      # noqa: SLF001

    # Excel 页 有未保存改动时换表 / 换文件（2026-09-28 从 QMessageBox 换成 ConfirmDialog）：
    # 造一处假改动让它真问一声；关掉窗按「取消」算，什么都不丢。问完把假改动清掉
    excel = pages.get("excel")
    if excel is not None and hasattr(excel, "_confirm_discard"):
        def _excel_discard(p=excel):
            saved = (p._dirty, p._exec_dialogs)                            # noqa: SLF001
            p._dirty, p._exec_dialogs = {(1, 1): "示例"}, True              # noqa: SLF001
            try:
                return p._confirm_discard()                                # noqa: SLF001
            finally:
                p._dirty, p._exec_dialogs = saved                          # noqa: SLF001
        cases.append(("Excel 页 丢改动确认", _excel_discard))
        # 保存会丢东西要先问（2026-10-12 第 5 条）：带 WPS 嵌入格图片的 xlsx 点保存弹的那一问
        cases.append(excel_lossy_save_case(excel, sandbox))
    # 自绘标题栏的关闭键（2026-09-28 真无边框）：有草稿时点它 = ×，弹同一扇确认框。见 `caption_close_case`
    cases.append(caption_close_case(window))

    # 知识库与词典的删除确认（2026-09-24 P5 并页时从 QMessageBox 换成 ConfirmDialog）：
    # 以前那三处在这一关上一个都 exec 不到。关掉窗返回 False，什么都不删。
    # （「知识库 删除记录」那一扇 2026-10-08 随常用功能〔kb 页〕删了）
    for key, label in (("dict", "知识库 删除规矩 / 知识（确认框）"),):
        page = pages.get(key)
        if page is not None and hasattr(page, "_confirm_delete"):
            for attr in ("_exec_dialogs", "_confirm_dialogs"):
                if hasattr(page, attr):
                    setattr(page, attr, True)
            cases.append((label, lambda p=page: p._confirm_delete(      # noqa: SLF001
                "删除选中的 1 条？")))
            # 拖进「公司知识」之前那一问（2026-10-13）：关掉窗返回 False，什么都不导
            cases.append(("知识库 拖进公司知识（确认导入）",
                          lambda p=page: p._confirm_import(["报价说明.pdf", "钢化工艺.docx"])))  # noqa: SLF001

    # 2026-09-24 得到式外壳新加的两扇窗：侧栏「搜索」/ Ctrl+K 的快速跳转、首页「导出合同」挑一单
    cases.append(("壳层 快速跳转（Ctrl+K）", lambda: window.open_switcher()))

    def _inbox_answer() -> None:
        # 资源页文件夹「AI收件箱」页签的补答小窗（2026-09-28，QDialog 不是 QMessageBox，这一关真 exec 得到）
        from ui.widgets.inbox_panel import InboxAnswerDialog

        # can_excuse=True：「不算缺…」那颗键也摆出来（2026-10-04）
        InboxAnswerDialog(None, label="是否均质", kind="choice", options=("是", "否"),
                          inferred="否", can_clear=True, can_excuse=True).exec()
    cases.append(("资源页 AI收件箱 补答小窗", _inbox_answer))

    def _inbox_pick() -> None:
        # 页签上点「是」弹的那扇（2026-10-21）：几个选项挑一个、写具体的、跟着的几项一起填
        from bll.inbox import checklist
        from bll.inbox.config import inbox_settings
        from ui.widgets.inbox_panel import InboxPickDialog

        specs = checklist.load_specs(inbox_settings())
        spec = next(s for s in specs if s.key == "temper")
        follow = {o: checklist.follow_ups(specs, "temper", o) for o in spec.yes_options}
        InboxPickDialog(None, spec=spec, choices=spec.yes_options, follow=follow).exec()
    cases.append(("资源页 AI收件箱 点「是」小窗", _inbox_pick))

    def _inbox_excuse() -> None:
        # 资源页「AI收件箱」页签的「不算缺」小窗（2026-10-04，QDialog 不是 QMessageBox，这一关真 exec 得到）：
        # 示例数据（不连库、不调模型），关掉 = 什么都不判
        from ui.widgets.inbox_excuse_dialog import InboxExcuseDialog, demo_kwargs

        InboxExcuseDialog(None, **demo_kwargs()).exec()
    cases.append(("资源页 AI收件箱 不算缺小窗", _inbox_excuse))

    def _inbox_items() -> None:
        # 资源页「AI收件箱」页签的「检查项」窗（2026-10-14 收件检查项，QDialog，这一关真 exec 得到）：示例数据，关掉 = 什么都不存
        from ui.widgets.inbox_items_dialog import InboxItemsDialog, demo_kwargs

        InboxItemsDialog(None, **demo_kwargs()).exec()
    cases.append(("资源页 AI收件箱 检查项窗", _inbox_items))

    def _inbox_temper() -> None:
        # 「钢化」那一行「逐片…」那扇窗（2026-12-07，逐片、逐层选钢化）：两种配置、一组展开到每一行
        from bll.inbox import temper_pick
        from bll.inbox.products import Piece
        from ui.widgets.temper_pick_dialog import TemperPickDialog

        pieces = [Piece(name="6mm钢化+12A+6mm钢化", no=f"BL-{i}", width="1200", height=str(800 + i), row=True)
                  for i in range(1, 4)] + [Piece(name="8mm白玻+12A+8mm白玻", no="BL-9", width="600", height="400",
                                                 row=True)]
        dlg = TemperPickDialog(None, temper_pick.dialog_data(temper_pick.prepare(pieces, {}, {})))
        dlg._tree.expandItem(dlg._tree.topLevelItem(0))  # noqa: SLF001
        dlg.exec()
    cases.append(("资源页 AI收件箱 逐片选钢化", _inbox_temper))

    def _inbox_item_edit() -> None:
        # 检查项窗里新加一项的那一扇（QDialog）：关掉 = 不存
        from ui.widgets.inbox_items_dialog import InboxItemEditDialog

        InboxItemEditDialog(None, controls=[("transport", "运输方式", ("客户自提", "我司送货（附位置）"))]).exec()
    cases.append(("资源页 AI收件箱 新加检查项", _inbox_item_edit))

    def _inbox_level() -> None:
        # 检查项窗里「级别」那一扇（2026-10-14，QDialog）：关掉 = 不存
        from ui.widgets.inbox_items_dialog import InboxLevelDialog

        InboxLevelDialog(None, names=["充气", "封胶"], current="可不填").exec()
    cases.append(("资源页 AI收件箱 定级别", _inbox_level))
    # 「知识库 导入旧转换规则（预检窗）」那一扇 2026-10-05 随旧规则迁移整条链删了（D14）

    def _order_picker():
        from ui.widgets.order_picker_dialog import OrderPickerDialog

        dlg = OrderPickerDialog([{"id": 1, "order_no": "JX260920001",
                                  "project_name": "歇甲庄村 A 地块", "customer": "山东冠鲁"}],
                                window, title="导出合同 · 选云文件夹", confirm_text="打开这个文件夹",
                                skip_text="不选文件夹", current_id=1)
        return dlg.exec()

    cases.append(("首页 导出合同 · 选云文件夹", _order_picker))

    # 整理页「存进文件夹」（2026-11-23 起一颗键、点了弹三项；原 11-02「放进云文件夹」）：「存进已有文件夹」挑一单，
    # 「新建文件夹」直接填新建那几格。新建那一扇与资源页「新建订单」是同一个类（`ui/widgets/new_order_dialog.py`）。
    # 关掉 = 什么都不存
    def _to_folder_picker():
        from ui.widgets.order_picker_dialog import OrderPickerDialog

        dlg = OrderPickerDialog([{"id": 1, "order_no": "JX260920001",
                                  "project_name": "歇甲庄村 A 地块", "customer": "山东冠鲁"}],
                                window, title="放进哪个云文件夹", confirm_text="放进这个文件夹", current_id=1)
        return dlg.exec()

    def _new_folder_dialog():
        from ui.widgets.new_order_dialog import NewOrderDialog

        return NewOrderDialog(window, title="新建订单文件夹", confirm_text="新建并放进去",
                              customers=["山东冠鲁", "示例幕墙工程有限公司"]).exec()

    cases += [("整理页 存进文件夹 · 挑一单", _to_folder_picker),
              ("整理页 存进文件夹 · 新建文件夹", _new_folder_dialog)]

    def _quick_actions():
        # 首页「你还可以」的「管理」窗（2026-10-26，QDialog）：示例单子，关掉 = 什么都不改
        from ui.widgets.quick_actions_dialog import QuickActionsDialog, demo_entries

        return QuickActionsDialog(demo_entries(), window).exec()

    cases.append(("首页 管理「你还可以」", _quick_actions))

    def _price_notice():
        # 报价页「价目表」→「流动价格」的「导入调价单…」（2026-12-02，QDialog；2026-12-04 从设置页挪来）：读法给一个不连库的，
        # 关掉 = 什么都不改
        from ui.widgets.price_notice_dialog import PriceNoticeDialog

        def _planner(_path, _text, _supplier, _valid_from):
            return [], "", "", ""

        return PriceNoticeDialog(_planner, ["信义", "河北南玻"], window).exec()

    cases.append(("报价页 导入调价单", _price_notice))

    def _brand_row():
        # 报价页「价目表」→「流动价格」的「加一类…」（2026-12-04，QDialog；本厂参数原先那扇窗成了页签里的表单）：
        # 存的那一手不连库；关掉 = 什么都不加
        from ui.widgets.brand_row_dialog import FieldsDialog, category_fields

        return FieldsDialog("加一类", category_fields(), lambda _v: (False, ""), parent=window).exec()

    def _quote_brands():
        # 报价页条目右键「这一条的品牌与系数…」（2026-12-04，QDialog）：示例一类原片、成员写「奥华（其他）」；关掉 = 什么都不改
        from ui.widgets.quote_brand_dialog import QuoteBrandDialog

        rows = [{"cat": "g1", "name": "19超白", "brands": ["金晶", "其他", "奥华"], "default": "金晶",
                 "others": {"奥华": "其他"}, "chosen": "", "quote_chosen": "金晶"}]
        return QuoteBrandDialog(rows, item=True, profit="0.7", parent=window).exec()

    def _cost_cell():
        # 报价页「价目表」→「加工费」的「加一格…」（2026-12-03，QDialog；2026-12-04 从设置页挪来）：照一格示例先填好，
        # 加的那一手不连库；关掉 = 什么都不加
        from ui.widgets.cost_cell_dialog import CostCellDialog

        tpl = {"charge": "insulate", "spacer_mm": 18, "length_max_m": 6, "amount": 50}
        return CostCellDialog([tpl], tpl, lambda *_a: (None, ""), window).exec()

    def _agreed_dialog(form):
        # 报价页「价目表」→「约定价」的三扇小窗（2026-12-06，都是 `FieldsDialog`；格子取 `bll/pricing/agreed.py`，
        # 与页面上真弹的是同一份）：新增 / 修改单价、新增 / 修改另加的费用、改这一本。存的那一手不连库；关掉 = 什么都不改
        from ui.widgets.brand_row_dialog import Field, FieldsDialog

        return FieldsDialog(form["title"], [Field(**f) for f in form["fields"]], lambda _v: (False, ""),
                            ok_text=form["ok"], parent=window).exec()

    def _agreed_item():
        from bll.pricing import agreed

        return _agreed_dialog(agreed.item_form({"id": 1, "product_config": "6超白钢化+12A+6超白钢化",
                                                "unit_price": 380, "area_min_m2": 3}))

    def _agreed_rule():
        from bll.pricing import agreed

        return _agreed_dialog(agreed.rule_form({"id": 1, "name": "打孔费", "kind": "per_hole", "amount": 5,
                                                "condition_json": '{"remark_contains": ["打孔"]}', "enabled": 1}))

    def _agreed_book():
        from bll.pricing import agreed

        return _agreed_dialog(agreed.book_form({"id": 1, "name": "价目表 1", "customer": "山东冠鲁", "customer_id": 1,
                                                "enabled": 1}, ["山东冠鲁", "示例幕墙工程有限公司"]))

    cases += [("报价页 流动价格 加一类", _brand_row), ("报价页 这一条的品牌与系数", _quote_brands),
              ("报价页 加一格", _cost_cell), ("报价页 约定价 单价", _agreed_item),
              ("报价页 约定价 另加的费用", _agreed_rule), ("报价页 约定价 改这一本", _agreed_book)]
    pricing = pages.get("pricing")
    wb = getattr(pricing, "_workbench", None) if pricing is not None else None
    if wb is not None and hasattr(wb, "_new_confirm"):
        # 报价页「新报价」之前那一问（2026-12-03，ConfirmDialog）：页面上真弹的就是它建的那一扇；关掉 = 什么都不清
        cases.append(("报价页 新报价（确认框）", lambda: wb._new_confirm().exec()))        # noqa: SLF001

    def _outsource_confirm():
        # 外协单的确认窗（2026-11-23，QDialog）：示例两种产品三片、一行都没有工艺审核的结论；关掉 = 什么都不存
        from bll.inbox import outsource_doc
        from ui.widgets.outsource_confirm_dialog import OutsourceConfirmDialog

        items = [{"glass_no": "A-1", "product_config": "10mm超白钢化", "height_mm": 800, "width_mm": 1200, "qty": 2},
                 {"glass_no": "B-1", "product_config": "8mm超白弯钢化", "height_mm": 3937, "width_mm": 1584, "qty": 1},
                 {"glass_no": "B-2", "product_config": "8mm超白弯钢化", "height_mm": 4067, "width_mm": 1584, "qty": 1}]
        choice = outsource_doc.collect({"items": items}, {}, review=None).choice
        return OutsourceConfirmDialog(choice, window).exec()

    cases.append(("资源页 确认外协单", _outsource_confirm))

    # 标题栏「公告」那一扇（2026-12-07，QDialog）：随包那一份公告的前两节；关掉 = 什么都不记
    def _release_notes():
        from bll import release_notes
        from ui.widgets.release_notes_dialog import ReleaseNotesDialog

        return ReleaseNotesDialog(release_notes.read()[:2], window).exec()

    cases.append(("标题栏 更新公告", _release_notes))

    orders_page = pages.get("orders")
    if orders_page is not None and hasattr(orders_page, "_ask_outsourcers"):
        # 资源页文件夹「外协」页签挑给哪几位外协看（2026-12-07，同「外协管理」的 PeoplePickerDialog）：示例两位、缺省勾一位；
        # 关掉 = 什么都不放
        def _outsource_tab_pick(p=orders_page):
            from bll.auth.outsource_admin import Outsourcer

            saved = p._exec_dialogs                                                                 # noqa: SLF001
            p._exec_dialogs = True                                                                  # noqa: SLF001
            try:
                return p._ask_outsourcers([Outsourcer("wx", "外协甲"), Outsourcer("wx2", "外协乙")], ["wx"])  # noqa: SLF001
            finally:
                p._exec_dialogs = saved                                                             # noqa: SLF001

        cases.append(("资源页 外协页签（挑人）", _outsource_tab_pick))

    rebate_tab = getattr(orders_page, "_rebate_tab", None) if orders_page is not None else None
    if rebate_tab is not None and hasattr(rebate_tab, "_ask_rebuild"):
        # 「返利明细」页签「照合同重新带出」之前那一问（2026-12-07，ConfirmDialog）；关掉 = 不重新带出
        def _rebate_rebuild(t=rebate_tab, p=orders_page):
            saved = getattr(p, "_confirm_dialogs", True)
            p._confirm_dialogs = True                                                               # noqa: SLF001
            try:
                return t._ask_rebuild()                                                             # noqa: SLF001
            finally:
                p._confirm_dialogs = saved                                                          # noqa: SLF001

        cases.append(("资源页 返利明细 照合同重新带出（确认框）", _rebate_rebuild))

    # 报价页的两扇小窗（QDialog）：加一项整单项（2026-10-21）、相关知识（2026-10-22，「粘贴规格」那扇随报价页收成两块删了）。
    # 关掉 = 什么都不改
    def _quote_whole_item():
        from ui.widgets.quote_dialogs import WholeItemDialog

        return WholeItemDialog(window, name="铁架", amount="400").exec()

    def _quote_knowledge():
        from ui.widgets.quote_dialogs import QuoteKnowledgeDialog

        return QuoteKnowledgeDialog([("起步价与运费", "整单不足 2000 元按 2000 元收。")], "", window).exec()

    # 报价页「价目表」→「约定价」（原「基价与加价规则」）从合同 / 料单建表先挑一单（2026-12-04 从设置页挪回来）：与资源页那扇是同一个类
    def _price_book_pick_order():
        from ui.widgets.order_picker_dialog import OrderPickerDialog

        dlg = OrderPickerDialog([{"id": 1, "order_no": "JX260901001",
                                  "project_name": "歇甲庄村 A 地块", "customer": "山东冠鲁"}],
                                window, title="价目表 · 选一单", confirm_text="照这一单建表")
        return dlg.exec()

    cases += [("报价页 整单项", _quote_whole_item), ("报价页 相关知识", _quote_knowledge),
              ("报价页 价目表 挑一单建表", _price_book_pick_order)]

    # 客户 / 会话记录两页（2026-09-25 P8a）：八个入口——会话记录三扇（挑一项、关联客户、本场信息）、
    # 会话记录两扇确认（删除这一场、生成复盘，第二轮复核 D5 补进来的），客户页三扇确认。全是 QDialog，
    # 这一关真 exec 得到。不联网——`_isolate_db_for_selftest()` 已经把明言大脑服务器屏蔽了，挑客户那扇喂静态结果。
    from bll.brain.models import Customer

    demo = Customer.from_api({"id": 1, "name": "示例幕墙工程有限公司", "short_name": "示例幕墙",
                              "contacts": [{"id": 1, "name": "王总", "phone": "13800000000",
                                            "is_primary": True}]})

    def _choice_dialog():
        from ui.widgets.brain.choice_dialog import ChoiceDialog

        return ChoiceDialog(window, "目的", ["初次拜访", "需求洽谈", "报价跟进"],
                            current="需求洽谈", clear_text="清除").exec()

    def _customer_pick():
        from ui.widgets.brain.customer_pick_dialog import CustomerPickDialog

        return CustomerPickDialog(window, static_results=[demo], allow_clear=True).exec()

    def _visit_info():
        from ui.widgets.brain.visit_info_dialog import VisitInfoDialog

        return VisitInfoDialog(window, {"id": 1, "status": "analyzed", "share_state": "private",
                                        "customer_id": 1, "customer_name": "示例幕墙工程有限公司",
                                        "has_audio": True}).exec()

    cases += [("会话记录 挑一项（目的 / 性质 / 联系人）", _choice_dialog),
              ("会话记录 关联客户", _customer_pick),
              ("会话记录 本场信息", _visit_info)]
    if pages.get("meetings") is not None:
        # 会话记录页自己的两扇确认（第二轮复核 D5）：删除这一场、「录音超时已停」的场生成复盘之前那一问（C3）。
        # 入口是页面模块的 `confirm_dialog(parent, which)`——页面上真弹的就是它建的那一扇（同一份字、同一种
        # 样子）。**不走 `delete` / `finish`**：那两个先要列表里有这一场才弹框，没有就早退——正是上面
        # 「删除合同号」那条空跑的教训。关掉窗返回 0，什么都不删、不生成
        import activity.meetings_activity as meetings_mod

        cases += [
            ("会话记录 删除这一场（确认框）",
             lambda: meetings_mod.confirm_dialog(window, "delete").exec()),
            ("会话记录 生成复盘（确认框）",
             lambda: meetings_mod.confirm_dialog(window, "finish").exec()),
        ]
        # 2026-09-27 第二轮 S7 多的两扇：上传录音时选「当面谈话 / 电话录音」、重新生成复盘之前那一问。
        # 同样走模块级的建窗函数（与页面上真弹的同一份字），不走 `start_upload` / `rerun`——前者先要一个
        # 真录音文件、后者先要列表里有一场已复盘的，都会早退空跑。选文件那扇 QFileDialog 有意不打（见文件头）
        cases += [
            ("会话记录 上传录音 选类型（当面 / 电话）",
             lambda: meetings_mod.upload_kind_dialog(window).exec()),
            ("会话记录 重新生成复盘（确认框）",
             lambda: meetings_mod.confirm_dialog(window, "rerun").exec()),
        ]
    customers = pages.get("customers")
    if customers is not None:
        for attr in ("_exec_dialogs", "_confirm_dialogs"):
            if hasattr(customers, attr):
                setattr(customers, attr, True)
        cases += [("客户页 删除客户（确认框）", lambda: customers.confirm_delete("示例幕墙工程有限公司")),
                  ("客户页 改动还没保存（确认框）", lambda: customers.confirm_discard("示例幕墙工程有限公司")),
                  ("客户页 别处改过（确认框）", lambda: customers.confirm_overwrite())]

    def _customer_sync():
        # 2026-10-03 客户双端同步的清单窗：五个页签都有内容的示例快照（勾选、下拉都在），关掉 = 什么都不写。
        # 不走页面的 `sync_both`——那一条先要连上明言大脑读两边，这一关不联网
        from ui.widgets.brain.customer_sync_dialog import CustomerSyncDialog, demo_snapshot

        return CustomerSyncDialog(window, demo_snapshot()).exec()

    cases.append(("客户页 双端同步清单", _customer_sync))

    dict_page = pages.get("dict")
    if dict_page is not None:
        def _rule_conflict_window():
            # 2026-10-12「AI 规矩」规则冲突对照窗（QDialog，页面上是非模态 show；这一关 exec 一次看它建得出、
            # 月历之外的两栏与标亮在 Qt5 上不炸）。拿随程序发的第一条规则摆左栏，不连库也有
            from activity.rule_conflict_window import RuleConflictWindow
            from bll.rules import audit

            panel = dict_page._rules                   # noqa: SLF001
            # 刷新「AI 规矩」会起一次规则体检（强模型）：这一关不碰模型，体检换成「查过、没冲突」
            # ——当场跑（不起线程），不然线程晚到、换回去之后才调真的那一个
            real_run, real_threads = audit.run, panel._conflict_threads     # noqa: SLF001
            audit.run = lambda live, pending, **_kw: audit.Audit(ok=True, checked=len(live) + len(pending))
            panel._conflict_threads = False                                 # noqa: SLF001
            try:
                panel.refresh()
            finally:
                audit.run = real_run
                panel._conflict_threads = real_threads                      # noqa: SLF001
            if not panel.rows:
                # 随程序发的规则 2026-10-13 起不在页签里摆（b68d3c1）：沙箱库是空的，先往**沙箱库**里放一条
                # 公司共享的待确认规则（这一关开头 `_isolate_db_for_selftest` 已把库换成沙箱，不碰真数据）
                from bll.knowledge.model import Page
                from bll.rules import store as rule_store
                from bll.store import db as _db

                conn = _db.connect()
                try:
                    rule_store.add_page(conn, Page(slug="sweep-demo", title="对照窗演示", body="演示用的一条规则。",
                                                   feature="format", kind="rule", status="pending"),
                                        updated_by="sweep")
                finally:
                    conn.close()
                audit.run = lambda live, pending, **_kw: audit.Audit(ok=True, checked=len(live) + len(pending))
                panel._conflict_threads = False                             # noqa: SLF001
                try:
                    panel.refresh()
                finally:
                    audit.run = real_run
                    panel._conflict_threads = real_threads                  # noqa: SLF001
            if not panel.rows:
                raise RuntimeError("「AI 规矩」一条规则都没列出来，对照窗没得摆")
            return RuleConflictWindow(panel, panel.rows[0]).exec()

        cases.append(("知识库 AI 规矩 规则冲突对照窗", _rule_conflict_window))

        def _page_editor_window(panel):
            # 2026-10-20 知识库两个页签的编辑小窗（QDialog，页面上是非模态 show；这一关 exec 一次，看它在 Qt5 上建得出、
            # 借进去的那一整块编辑区摆得出）。新的一条，不连库
            panel.new_page()
            return panel.editor_window.exec()

        cases.append(("知识库 AI 规矩 编辑小窗", lambda: _page_editor_window(dict_page._rules)))      # noqa: SLF001
        cases.append(("知识库 公司知识 编辑小窗", lambda: _page_editor_window(dict_page._pages)))     # noqa: SLF001

    def _date_field_popup():
        # 2026-10-12 日期一律点选：月历小窗是 Qt.Popup（不是模态），这里弹一次、看 QCalendarWidget 在 Qt5 上建得出
        from ui.widgets.date_field import DateField

        field = DateField("起始日期")
        field.show()
        field.open_popup()
        # 先看、再转事件循环：每一条入口都排着 80 / 260 / 600ms 的「关掉弹着的窗」，上一条留下的那几个
        # 在这里一转就会把这个（不是模态的）小窗关掉——机器一忙就红（2026-10-13 全套测试同时在跑时实见）
        shown = field._popup is not None and field._popup.isVisible()   # noqa: SLF001
        app.processEvents()
        if not shown:
            raise RuntimeError("日期框的月历小窗没有弹出来")
        field._popup.calendar.clicked.emit(field._popup.calendar.selectedDate())  # noqa: SLF001
        ok = bool(field.text())
        field.close()
        field.deleteLater()
        if not ok:
            raise RuntimeError("点了月历里的一天，框里没有写上日期")

    cases.append(("资源页 检索栏 日期月历小窗", _date_field_popup))

    def _editable_date_in_combo():
        # 2026-10-25 能手敲的那一种（合同「交期」、缺漏确认窗两遍不一样的日期格）：下拉的输入框换成 DateField、
        # 框尾那枚图标弹月历、点一天写进下拉的输入框——看 QComboBox.setLineEdit 接一个带 QAction 的子类在 Qt5 上不炸
        from PySide6.QtWidgets import QComboBox

        from ui.widgets.date_field import put_in_combo

        box = QComboBox()
        field = put_in_combo(box)
        box.addItems(["2026-10-01", "2026-10-02"])
        box.setCurrentIndex(-1)
        box.show()
        field.open_popup()
        shown = field._popup is not None and field._popup.isVisible()   # noqa: SLF001
        app.processEvents()
        if not shown:
            raise RuntimeError("下拉里那个日期框的月历小窗没有弹出来")
        field._popup.calendar.clicked.emit(field._popup.calendar.selectedDate())  # noqa: SLF001
        ok = bool(field.text()) and box.currentText() == field.text()
        box.close()
        box.deleteLater()
        if not ok:
            raise RuntimeError("点了月历里的一天，下拉的输入框里没有写上日期")

    cases.append(("缺漏确认窗 下拉里的日期月历小窗", _editable_date_in_combo))

    failures, ran = [], 0
    for label, fn in cases:
        try:
            for ms in (80, 260, 600):
                QTimer.singleShot(ms, close_modals)
            fn()
            app.processEvents()
            ran += 1
        except Exception:                              # noqa: BLE001
            failures.append((label, traceback.format_exc()))
        finally:
            close_modals()

    # 这套 Qt 上本来就不弹的入口：构造一遍、确认降级那句人话在，登记一行说明（不算进上面的数）
    notes = []
    for label, fn in degraded:
        try:
            notes.append(f"{label}：{fn()}")
        except Exception:                              # noqa: BLE001
            failures.append((label, traceback.format_exc()))

    print(f"点了 {ran} 个模态入口。")
    if notes:
        print(f"另有 {len(notes)} 个入口在这套 Qt 上本来就不弹（走降级），已登记、不算进上面的数：")
        for line in notes:
            print(f"  {line}")
    if failures:
        print(f"\n!! {len(failures)} 个炸了：")
        for label, tb in failures:
            print(f"\n--- {label} ---")
            print(tb.strip())
        return 1
    print("全部弹得出来、没有一个抛异常。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
