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
            name = table.objectName() or table.__class__.__name__
            # 有几张表是「建着不挂」的（接单页的任务单表），照样要点——用户看不见它，
            # 但它的菜单代码与别的表共用一份，炸了就是全仓的事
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

    # ---- 已知的三个弹出菜单（与 main.py 的闸门同一批，这里再点一次） ----
    targets = [
        ("阶段条『更多』", getattr(window, "_stage_bar", None), "_show_more"),
        ("接单页『导入资料』", pages.get("orders"), "_show_import_menu"),
        ("核对页『点核对框』", pages.get("check"), "show_box_menu"),
        ("眼睛的右键菜单", getattr(window, "_eye", None), "show_menu"),
    ]
    for label, owner, attr in targets:
        fn = getattr(owner, attr, None)
        if fn is None:
            failures.append((label, "找不到入口，接口改名了？"))
            continue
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

    print(f"\n点了 {checked} 处（每张表的右键 + 三个弹出菜单）。")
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
