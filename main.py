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


def _selftest_menus(window, QTimer) -> int:
    """自检时**真的**把几个弹出菜单 exec 一遍，用定时器关掉。返回弹了几个。

    2026-09-09 补。起因：Win7 版发出去之后用户报「点『更多』程序未响应、设置根本
    打不开」，而当时两个版本的测试都全绿——因为离屏用例一律 `_exec_dialogs = False`，
    **模态菜单这条路一次都没被真正调用过**。根因是 PySide2 上 `QMenu.exec` 别名丢了
    self（详见 packaging/win7/PySide6/_qt5_compat.py 文件头），一点就 0xC0000005。

    菜单是最容易被绑定差异咬到的地方（`QMenu.exec_` 在 PySide2 里是 staticmethod），
    所以把它放进自检：`tools/build_win7.ps1` 的冒烟闸门跑的就是 `--selftest`，
    这样同类问题在**出包那一刻**就被拦住，不会再等用户去发现。

    任何一个菜单弹不出来都直接抛，让自检失败——**别拿一个点不开菜单的包去发版**。
    """
    from PySide6.QtWidgets import QApplication

    def close_popup() -> None:
        for _ in range(6):
            w = QApplication.activePopupWidget() or QApplication.activeModalWidget()
            if w is None:
                break
            w.close()

    def exercise(fn) -> None:
        for ms in (120, 350, 800):
            QTimer.singleShot(ms, close_popup)
        fn()

    # 属性名写错就等于没测——所以这里**取不到就抛**，不静默跳过
    # （第一版把 `_stage_bar` 写成了 `_stage`，结果用户报的那个菜单恰恰没被测到）
    targets = [
        ("阶段条『更多』", getattr(window, "_stage_bar", None), "_show_more"),
        ("接单页『导入资料』", getattr(window, "_pages", {}).get("orders"),
         "_show_import_menu"),
        # 核对页点核对框弹的「从哪儿选文件」（2026-09-11 新加的菜单，同样进闸门）
        ("核对页『点核对框』", getattr(window, "_pages", {}).get("check"),
         "show_box_menu"),
        # 格式页点左边那个「要转的文件」框弹的菜单（2026-09-15 转格式界面重做时新加）
        ("格式页『点要转的文件框』", getattr(window, "_pages", {}).get("format"),
         "_show_source_menu"),
    ]
    n = 0
    for label, owner, attr in targets:
        if owner is None or not hasattr(owner, attr):
            raise RuntimeError(
                f"自检找不到「{label}」的入口（{attr}）——接口改名了？"
                "菜单没被真正点过，等于这道闸门是空的，先修这里。")
        exercise(getattr(owner, attr))
        n += 1
    return n


def _isolate_db_for_selftest() -> str:
    """自检与截图**绝不许碰生产库**：把缺省库指到临时目录并强制 engine=sqlite。返回那个目录。

    2026-09-11 的事故（必须留档，别再犯）：`--selftest` 会把每一页都建一遍，而接单页
    `refresh()` 里有「没有合同号的单自动补 LS 号」这条写操作——于是**一次自检把公司云库里
    84 张单的合同号改了**，改动本身是对的（用户要的就是这个），但它发生在一个「验证动作」里，
    在改动还没提交、没人复核的时候，而且当时三个会话都在跑自检，谁干的都分不出来。
    一个验证动作绝不该改生产数据。

    口径照 `tests/conftest.py::_isolate_real_database`（那条注释记的是同类事故：测试把
    24 条记录写进了开发机真库）。自检要验的是「每一页建得起来、QSS 加载得上、菜单弹得出来」，
    这些在空库上一样验得到，不需要真数据。
    """
    import tempfile
    from pathlib import Path as _Path

    from bll.store import db as _db

    sandbox = _Path(tempfile.mkdtemp(prefix="erpf-selftest-"))
    _db.default_db_path = lambda: sandbox / "erpf.db"
    _db.load_db_config = lambda: {"engine": "sqlite"}
    return str(sandbox)


def main() -> None:
    selftest = "--selftest" in sys.argv
    shots = _shots_dir()
    if selftest or shots:
        # 离屏平台必须在 QApplication 创建前设置
        import os

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if selftest or shots:
        # **截图跑的是同一条路**：`_take_shots` 也把每一页 `_go` 一遍（深浅两套各一遍），
        # 接单页 refresh() 里那条「无号单自动补 LS 号」照样会写库。2026-09-11 只堵了
        # `--selftest`，截图这条一直开着——两者都是「验证动作」，都不许改生产数据。
        _isolate_db_for_selftest()      # 必须在建窗口之前——建页就会连库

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
        n_menus = _selftest_menus(window, QTimer)
        # 这一行保持**纯 ASCII**：它会被 tests/test_smoke.py 和 CI 当子进程输出读，
        # 掺中文就得看控制台代码页脸色（2026-09-09 加「弹出菜单」时把冒烟测试撑爆过）
        print("selftest ok:", ", ".join(window._pages),  # noqa: SLF001
              f"| menus ok: {n_menus}")
        QTimer.singleShot(0, app.quit)
        app.exec()
        return

    window.show()
    # 没上云的文件本体补传（2026-09-12）：只在真正启动这条路上发起。自检与截图都在上面
    # 提前 return 了，碰不到它——**验证动作不许改生产数据**（2026-09-11 那次事故的口径）。
    QTimer.singleShot(window._SWEEP_DELAY_MS, window.start_blob_sweep)  # noqa: SLF001
    # 底栏统计开机就刷一次（2026-09-15）。**发起时机放在这里而不是 MainWindow.__init__**，
    # 理由同上面那条：建窗口不该有连库这种副作用，离屏测试与截图碰不到才对。
    # 不刷的话底栏会一直挂着「正在读取统计…」——同样是一句没被核实过的话。
    QTimer.singleShot(300, window.refresh_footer_stats)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
