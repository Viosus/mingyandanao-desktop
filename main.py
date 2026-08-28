"""明之言ERPF系统 显示端入口。

用法：
    python main.py                  正常启动
    python main.py --selftest       离屏自检（不显示窗口，建全部页面后退出；CI/装机验证用）
    python main.py --shots <目录>   逐页截图（深浅两套各一份），人工过目

`--shots` 是对比度与排版的**最终验收手段**：自动化测试能锁住 token 配对，锁不住
「某个控件忘了写 background-color」——那种问题只有眼睛看得出来（2026-08-27 浅色
主题没生效就是截图发现的，测试全绿）。
"""

import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


def _shots_dir() -> str:
    """取 --shots 后面那个目录（没给就用默认）。"""
    if "--shots" not in sys.argv:
        return ""
    i = sys.argv.index("--shots")
    if i + 1 < len(sys.argv) and not sys.argv[i + 1].startswith("-"):
        return sys.argv[i + 1]
    return "shots"


def _take_shots(window, out_dir: str) -> None:
    """逐页截图，深浅两套各一份。"""
    from pathlib import Path

    from PySide6.QtWidgets import QApplication

    from ui.styles.loader import reload_app_styles

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance()

    for mode in ("dark", "light"):
        from bll.widgets import theme

        theme.set_mode(mode)
        reload_app_styles(app)
        window.refresh_theme()      # QSS 管不着图片资产：logo 要换变体
        for key in window._pages:  # noqa: SLF001
            window._go(key)  # noqa: SLF001
            # 跑够几轮事件循环再抓：自动换行的标签要靠 heightForWidth 迭代收敛，
            # 只跑一轮会拍到「文字没换行、行高塌陷互相重叠」的**假象**
            # （2026-08-28 差点照着这个假象去改本来没问题的布局）
            for _ in range(4):
                app.processEvents()
            path = out / f"{mode}_{key}.png"
            # grab() 抓的是控件自身的渲染，离屏平台下同样有效
            window.grab().save(str(path))
            print(f"  {path}")
    print(f"截图完成：{out.resolve()}")


def main() -> None:
    selftest = "--selftest" in sys.argv
    shots = _shots_dir()
    if selftest or shots:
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

    if shots:
        window.resize(1440, 900)
        window.show()
        app.processEvents()
        _take_shots(window, shots)
        QTimer.singleShot(0, app.quit)
        app.exec()
        return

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
