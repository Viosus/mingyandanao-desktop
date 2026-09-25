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


def main() -> int:
    # **先隔离库，再建窗口**（2026-09-24 补，理由同 win7_click_sweep.py 开头那段：
    # 逐页 `_go` 会触发接单页「无号单自动补 LS 号」的写库，验证动作不许改生产数据）
    from main import _isolate_db_for_selftest

    print("库已隔离到临时目录：", _isolate_db_for_selftest())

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
    #    「双击一次回显比例、再双击一次才转」的两步式，不走模态（2026-09-14）。
    cases = []
    if orders is not None:
        cases += [
            ("接单页 新建合同号", lambda: orders._new_order_dialog()),          # noqa: SLF001
            ("接单页 换合同号", lambda: orders.rename_current_order()),
            ("接单页 填单据号", lambda: orders.doc_no_dialog()),
            ("接单页 客户资料", lambda: orders.customer_profile_dialog()),
            ("接单页 改单据类型", lambda: orders._change_doc_kind(               # noqa: SLF001
                [{"id": 1, "doc_kind_zh": "未分类"}])),
            ("接单页 归到哪个合同号", lambda: orders._pick_target_order()),      # noqa: SLF001
            ("接单页 删除合同号（确认框）", lambda: orders.delete_current_order()),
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
        # 这一关对它是真 exec 得到的。样本用仓库里的真 PDF；samples 不在就跳过这一条
        # （samples 是真实客户数据、不进 git，别因为它缺就让整关变红）。
        from pathlib import Path

        sample = (Path(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
                  / "samples" / "26.8.17金昌达合同带料钢均质夹胶.pdf")
        if sample.is_file():
            def _pdf_rotate_dialog():
                from ui.widgets.pdf_rotate_dialog import PdfRotateDialog

                dlg = PdfRotateDialog(sample, parent=fmt)
                return dlg.exec()

            cases.append(("格式页 PDF 方向确认窗", _pdf_rotate_dialog))

    if fmt is not None and hasattr(fmt, "_open_rules"):
        # 「转换规则」编辑窗（2026-09-18 加）。同样是 QDialog，这一关真 exec 得到。
        cases.append(("格式页 转换规则", lambda: fmt._open_rules()))          # noqa: SLF001

    if fmt is not None:
        # 缺漏确认窗（2026-09-20 加）。它在**落文件之前**挡着，Win7 上要是它一弹就崩，
        # 人就再也出不了一份合同——所以这一条必须进这关。QDialog，真 exec 得到。
        def _missing_dialog():
            from ui.widgets.missing_info_dialog import MissingInfoDialog

            dlg = MissingInfoDialog("加工承揽合同（附明细表）",
                                    [("contract_no", "合同号：＿＿", ""),
                                     ("order_date", "订货时间：＿＿", "")],
                                    ["合计金额对不上：原文写 100，明细加出来 90"], fmt)
            return dlg.exec()

        cases.append(("格式页 缺漏确认窗", _missing_dialog))

    # 对话页「解析入库 · 挂到哪一单」（2026-09-20 加）。它挡在解析入库之前，
    # 崩了就等于对话页再也导不进一份单据。QDialog，真 exec 得到。
    def _parse_target_dialog():
        from ui.widgets.parse_target_dialog import ParseTargetDialog

        dlg = ParseTargetDialog(
            "26.8.13山东冠鲁料单.xls", "老版 Excel　·　看文件名像料单",
            orders=[{"id": 1, "contract_no": "LS260920001", "doc_no": "",
                     "project_name": "歇甲庄村 A 地块"}],
            current={"order_id": 1, "order_no": "LS260920001", "project": "歇甲庄村 A 地块"})
        return dlg.exec()

    cases.append(("对话页 解析入库挂哪一单", _parse_target_dialog))

    # 确认小窗（2026-09-24 起替掉三处 QMessageBox：表格删除、资源页删除类、退出；P5 又换了知识库与
    # 词典那三处，还没换的只剩两处——对话页删对话、Excel 页不保存就走，见 ui/widgets/confirm_dialog.py 文件头）。
    # 它是 QDialog，这一关**真 exec 得到**——以前那三处在这里要么早退空跑、要么根本没登记。
    def _confirm_danger():
        from ui.widgets.confirm_dialog import ConfirmDialog

        return ConfirmDialog(window, "确认删除", "从列表中删除选中的 1 条订单？删除后不可恢复。",
                             confirm_text="删除", danger=True).exec()

    cases.append(("通用确认小窗（删除类）", _confirm_danger))
    cases.append(("壳层 退出确认", lambda: window._confirm_exit()))      # noqa: SLF001

    # 知识库与词典的删除确认（2026-09-24 P5 并页时从 QMessageBox 换成 ConfirmDialog）：
    # 以前那三处在这一关上一个都 exec 不到。关掉窗返回 False，什么都不删。
    for key, label in (("kb", "知识库 删除记录（确认框）"), ("dict", "知识库 删除话术 / 规矩（确认框）")):
        page = pages.get(key)
        if page is not None and hasattr(page, "_confirm_delete"):
            for attr in ("_exec_dialogs", "_confirm_dialogs"):
                if hasattr(page, attr):
                    setattr(page, attr, True)
            cases.append((label, lambda p=page: p._confirm_delete(      # noqa: SLF001
                "删除选中的 1 条？删除后不可恢复。")))

    # 2026-09-24 得到式外壳新加的两扇窗：侧栏「搜索」/ Ctrl+K 的快速跳转、首页「导出合同」挑一单
    cases.append(("壳层 快速跳转（Ctrl+K）", lambda: window.open_switcher()))

    def _order_picker():
        from ui.widgets.order_picker_dialog import OrderPickerDialog

        dlg = OrderPickerDialog([{"id": 1, "contract_no": "LS260920001", "doc_no": "",
                                  "project_name": "歇甲庄村 A 地块", "customer": "山东冠鲁"}],
                                window, title="导出合同 · 挑一单", confirm_text="导出合同")
        return dlg.exec()

    cases.append(("首页 导出合同 · 挑一单", _order_picker))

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
    customers = pages.get("customers")
    if customers is not None:
        for attr in ("_exec_dialogs", "_confirm_dialogs"):
            if hasattr(customers, attr):
                setattr(customers, attr, True)
        cases += [("客户页 删除客户（确认框）", lambda: customers.confirm_delete("示例幕墙工程有限公司")),
                  ("客户页 改动还没保存（确认框）", lambda: customers.confirm_discard("示例幕墙工程有限公司")),
                  ("客户页 别处改过（确认框）", lambda: customers.confirm_overwrite())]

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

    print(f"点了 {ran} 个模态入口。")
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
