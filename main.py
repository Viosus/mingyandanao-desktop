"""明之言ERPF系统 显示端入口。

用法：
    python main.py             正常启动
    python main.py --selftest  离屏自检（不显示窗口，建全部页面后退出；CI/装机验证用）
"""

import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


def main() -> None:
    selftest = "--selftest" in sys.argv
    if selftest:
        # 离屏平台必须在 QApplication 创建前设置
        import os

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from activity.main_window import MainWindow
    from ui.styles.loader import apply_app_styles

    app = QApplication(sys.argv)
    app.setApplicationName("明之言ERPF系统")
    # Fusion 之后必须铺 QPalette（apply_app_styles 内部会做）：否则 QSS 没显式
    # 给背景的控件会掉进系统浅色，白字画在白底上（详见 ui/styles/palette.py）
    app.setStyle("Fusion")
    apply_app_styles(app)
    window = MainWindow()

    if selftest:
        # 逐页切换一遍，验证全部页面可建、QSS 可加载
        for key in window._pages:  # noqa: SLF001 - 自检允许触达内部页表
            window._go(key)  # noqa: SLF001
        print("selftest ok:", ", ".join(window._pages))  # noqa: SLF001
        QTimer.singleShot(0, app.quit)
        app.exec()
        return

    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
