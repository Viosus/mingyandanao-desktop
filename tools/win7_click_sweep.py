# -*- coding: utf-8 -*-
"""Win7 版排查：把每一张表的右键菜单、每一个已知弹出菜单，在 PySide2 上**真的 exec 一遍**。

为什么（2026-09-12 用户：「win7 的包很可能存在点击某个功能导致应用未响应的问题，
做一个系统排查」）
--------------------------------------------------------------------------------
「点了没反应」这一类，根子几乎都在**菜单构造或 exec 的那一刻**：
- 0.5.9 那次是垫片把 `QMenu.exec_` 直接赋成 `exec`，实例访问不重新绑定、self 丢了，
  shiboken 拿错位参数直接 0xC0000005（用户报「点『更多』程序未响应」）。
- 离屏测试普遍 `_exec_dialogs = False`，**模态那条路整个被跳过**，1174 条全绿而真机一点就崩。

`main.py --selftest` 的菜单闸门只覆盖 3 个弹出菜单；而全仓有 9 张表装了右键菜单
（`ui/widgets/table_menu.install_row_menu`），它们在构造时会查库、拼中文、判置灰，
任何一步用到 Qt5 没有的名字都会在**点右键的那一刻**炸。这个脚本把它们一张张点一遍。

跑法（必须 PySide2 的 3.8 环境 + ASCII 工作目录）：
    set QT_QPA_PLATFORM=offscreen
    set PYTHONPATH=C:\\erpf7\\src\\packaging\\win7
    C:\\erpf7\\venv\\Scripts\\python.exe tools\\win7_click_sweep.py
"""
from __future__ import annotations

import os
import sys
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main() -> int:
    # **先隔离库，再建窗口**（2026-09-24 补）：这个脚本会把每一页 `_go` 一遍，而接单页
    # refresh() 里有「无号单自动补 LS 号」这条写操作——2026-09-11 一次自检就这样改了公司云库
    # 84 张单的合同号。`main.py --selftest` 当天就堵上了，这里一直没堵：构建树的 data_root
    # 指着真数据、机器又登录着，跑一次排查就是一次生产写入。**验证动作不许改生产数据。**
    from main import (
        _isolate_db_for_selftest,
        selftest_caption_pass,
        selftest_menu_targets,
        selftest_split_pass,
        selftest_tour_pass,
    )

    print("库已隔离到临时目录：", _isolate_db_for_selftest())

    from PySide6.QtCore import QPoint, QTimer
    from PySide6.QtWidgets import QApplication, QTableWidget

    import PySide6

    print("界面库：PySide6 ->", getattr(PySide6, "__version__", "?"))

    from ui.styles.loader import apply_app_styles

    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    apply_app_styles(app)

    from activity.main_window import MainWindow

    window = MainWindow()
    pages = dict(window._pages)                       # noqa: SLF001
    print(f"建起 {len(pages)} 个页面：{'、'.join(pages)}")

    def close_popups() -> None:
        for _ in range(8):
            w = QApplication.activePopupWidget() or QApplication.activeModalWidget()
            if w is None:
                return
            w.close()

    failures = []
    checked = 0

    # ---- 每一页都切一遍（页面自己的构造 + 首次 refresh） ----
    for key in pages:
        try:
            window._go(key)                           # noqa: SLF001
        except Exception:                             # noqa: BLE001
            failures.append((f"切到「{key}」页", traceback.format_exc()))

    # ---- 每一张表的右键菜单：真的建、真的 exec ----
    for key, page in pages.items():
        for table in page.findChildren(QTableWidget):
            try:
                name = table.objectName() or table.__class__.__name__
            except RuntimeError:
                continue        # 排着队等删的控件（换了一张新的那种），上一次弹菜单时已经删了
            # 只扫得到挂在页面里的表（findChildren 够不着没有父控件的）。资源页原先那两张
            # 「建着不挂」的表（任务单明细、沟通记录）从来没被这里扫到过，2026-10-04 D2 已删
            try:
                table.setRowCount(max(table.rowCount(), 1))
                for ms in (60, 200, 500):
                    QTimer.singleShot(ms, close_popups)
                table.customContextMenuRequested.emit(QPoint(4, 4))
                app.processEvents()
                checked += 1
            except Exception:                         # noqa: BLE001
                failures.append((f"{key} 页的表 {name} 右键", traceback.format_exc()))
            finally:
                close_popups()

    # ---- 每一张卡片网格的右键菜单（2026-09-24 资源页改版：订单文件夹与文件摆成卡片）----
    # 卡片的右键、卡片上的「···」、菜单键 / Shift+F10 发的都是这一个信号，菜单与表格那份共用
    # （ui/widgets/table_menu.install_card_menu）；它在点下去那一刻查库、拼中文、判置灰，
    # 任何一步用到 Qt5 没有的名字都会在这里炸。空网格也点：「先选中一张卡片」那条置灰路径同样要走通。
    from ui.widgets.card_grid import CardGridView

    n_grids = 0
    for key, page in pages.items():
        for grid in page.findChildren(CardGridView):
            try:
                name = grid.objectName() or grid.__class__.__name__
            except RuntimeError:
                continue            # 同上面表格那一段：排着队等删、已经删掉的那一张
            try:
                for ms in (60, 200, 500):
                    QTimer.singleShot(ms, close_popups)
                grid.customContextMenuRequested.emit(QPoint(4, 4))
                app.processEvents()
                checked += 1
                n_grids += 1
            except Exception:                         # noqa: BLE001
                failures.append((f"{key} 页的卡片网格 {name} 右键", traceback.format_exc()))
            finally:
                close_popups()

    # ---- 已知的弹出菜单：与 main.py 自检闸门**同一份名单**（2026-09-24 起不再各抄一份：
    # 以前这里手抄了四条，自检那边已经五条，改版时两边各改各的就会漏） ----
    try:
        targets = selftest_menu_targets(window)
    except RuntimeError as exc:
        failures.append(("弹出菜单名单", str(exc)))
        targets = []
    for label, fn in targets:
        try:
            for ms in (60, 200, 500):
                QTimer.singleShot(ms, close_popups)
            fn()
            app.processEvents()
            checked += 1
        except Exception:                             # noqa: BLE001
            failures.append((label, traceback.format_exc()))
        finally:
            close_popups()

    # ---- 自绘标题栏的最小化 / 最大化-还原（2026-09-28 真无边框）：离屏退路上真点一遍，
    # 与 main.py 自检同一份（selftest_caption_pass）。关闭键不点——这一关不关窗；
    # 「有草稿时点关闭键会问」由 win7_dialog_sweep.py 那一条管 ----
    n_caption = 0
    try:
        n_caption = selftest_caption_pass(window)
        checked += n_caption
    except Exception:                                 # noqa: BLE001
        failures.append(("自绘标题栏 最小化 / 最大化-还原", traceback.format_exc()))

    # ---- 工作区左右分屏 / 开到单独的窗口 / 收回半边 / 打开 AI 栏自动取消分屏（2026-09-28 第三轮第 1 条）：
    # 与 main.py 自检同一份（selftest_split_pass）。页签右键菜单在上面那份名单里（「页签右键」）----
    n_split = 0
    try:
        n_split = selftest_split_pass(window)
        checked += n_split
    except Exception:                                 # noqa: BLE001
        failures.append(("工作区左右分屏", traceback.format_exc()))

    # ---- 新手引导的气泡（2026-10-11）：真建、两颗键真点、Esc 真按，什么都不记——与 main.py 自检同一份
    # （selftest_tour_pass）。它平时在 PySide2 上根本不会被建出来（自检关着 seen.AUTO），只有这一关碰得到 ----
    n_tour = 0
    try:
        n_tour = selftest_tour_pass(window)
        checked += n_tour
    except Exception:                                 # noqa: BLE001
        failures.append(("新手引导的气泡", traceback.format_exc()))

    # ---- 收尾：照真程序退出那一步等后台任务全停（main._run_event_loop 同一串）。2026-11-02 发 1.10.0 时没改的脚本跑了七次、撞上一次：
    # 最后几步进客户页、会话记录页起的明言大脑任务还没回来，脚本就返回了，进程退出时 Qt 回收还在跑的 QThread → 0xC0000409。
    # 真程序关窗与事件循环停了之后都等这几样，这一关原先不等，撞没撞上看机器忙不忙 ----
    from activity import brain_tasks, upload_tasks
    from activity.main_window import stop_child_threads

    brain_tasks.wait_all(None)
    upload_tasks.wait_all(None)
    for widget in list(app.topLevelWidgets()):
        stop_child_threads(widget)

    print(f"\n点了 {checked} 处（每张表的右键 + {n_grids} 张卡片网格的右键 + {len(targets)} 个弹出菜单"
          f" + 标题栏窗口键 {n_caption} 下 + 分屏 {n_split} 步 + 新手引导 {n_tour} 步）。")
    if failures:
        print(f"\n!! {len(failures)} 处点不动：")
        for what, why in failures:
            print(f"\n--- {what} ---")
            print(why.strip().splitlines()[-1] if "Traceback" in why else why)
        return 1
    print("全部点得动，没有一处抛异常。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
