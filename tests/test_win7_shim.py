"""Win7 版 PySide2 垫片的守卫（2026-09-09）。

为什么必须有这个文件
--------------------
用户装上 Win7 包后报「**点『更多』程序未响应，设置根本打不开**」——而当时仓库里
1174 个离屏测试在 Python 3.8 上**全绿**。漏掉的原因有两层，两层都在这里补上：

1. **垫片把「报错」升级成了「崩溃」**：第一版写的是 `cls.exec = cls.exec_`。
   PySide2 里 `QMenu.exec_` 在 `__dict__` 里是 **staticmethod**（QMenu 有静态重载），
   通过类取到的是**未绑定的 `builtin_function_or_method`**，而内建函数**不实现描述符
   协议**——挂到类上当 `exec` 之后，实例访问不会重新绑定，`menu.exec(pos)` 实际调用
   `exec_(pos)`，**self 丢了**，shiboken 拿错位参数直接 0xC0000005 访问违例。
   实测：旧写法退出码 -1073741819，新写法正常返回。
   讽刺的是不打这个别名反而更安全（裸 PySide2 只抛 AttributeError）。

2. **测试把最容易坏的路整个跳过了**：离屏用例一律 `_exec_dialogs = False`，
   于是 `menu.exec(...)` / `dialog.exec()` 一次都没被真正调用过。所以这里有一条
   **真实模态**用例：让菜单真的 exec 起来，用定时器关掉。

第 1 条的守卫**在 Win10（PySide6）上也跑**——它测的是垫片自己的逻辑，用一个模仿
shiboken 形状的替身类，不需要装 PySide2。第 2 条两个绑定上都跑。
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

_app = QApplication.instance() or QApplication([])

_SHIM = ROOT / "packaging" / "win7" / "PySide6" / "_qt5_compat.py"


def _load_shim():
    """按路径加载垫片模块（它不在 sys.path 上——那是 Win7 打包时才放进去的）。"""
    spec = importlib.util.spec_from_file_location("_win7_qt5_compat", _SHIM)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_shim_file_exists():
    assert _SHIM.is_file(), f"Win7 垫片不见了：{_SHIM}"


# ---------------------------------------------------------------- 别名的形状

class _FakeModule:
    """冒充一个 Qt 模块，只装我们要测的替身类。"""

    def __init__(self, **classes):
        self.__name__ = "FakeQt"
        for k, v in classes.items():
            setattr(self, k, v)


class _StaticExecClass:
    """模仿 PySide2 里 `QMenu` 的形状：`exec_` 是 staticmethod 包着的函数。

    真实 shiboken 给的是 builtin_function_or_method（无 `__get__`）；这里用
    staticmethod 包普通函数来复现同一个坑——两者取出来都**不会绑定 self**。
    """

    @staticmethod
    def exec_(*args):
        # 没有 self：调用方传了几个参数就收到几个
        return ("static", args)


def test_alias_must_be_a_real_function_not_the_raw_builtin():
    """别名必须是真正的 Python 函数——直接把 `exec_` 赋过去会丢 self，进而 0xC0000005。

    这是用户报「点『更多』程序未响应」的根因，测试直接盯住那个形状。
    """
    shim = _load_shim()
    cls = type("Probe", (_StaticExecClass,), {})
    shim.install(_FakeModule(Probe=cls))

    installed = cls.__dict__.get("exec")
    assert installed is not None, "垫片没给这个类补上 exec"
    # 关键断言：必须是普通函数（有 __get__，实例访问会绑定），不能是那个未绑定的原物
    assert callable(getattr(installed, "__get__", None)), \
        "exec 别名不是描述符——实例调用时会丢 self，shiboken 上直接访问违例"
    assert installed is not _StaticExecClass.__dict__["exec_"], \
        "exec 别名直接指向了 exec_ 原物，正是 2026-09-09 崩溃的写法"


def test_alias_forwards_self_and_arguments():
    """`obj.exec(a, b)` 必须原样转成 `obj.exec_(a, b)`，self 不能丢、参数不能错位。"""
    shim = _load_shim()

    calls = []

    class Recorder:
        def exec_(self, *args, **kwargs):
            calls.append((self, args, kwargs))
            return "ok"

    shim.install(_FakeModule(Recorder=Recorder))
    obj = Recorder()
    assert obj.exec(1, 2, k=3) == "ok"
    assert len(calls) == 1
    who, args, kwargs = calls[0]
    assert who is obj, "self 丢了——正是崩溃的那个形态"
    assert args == (1, 2) and kwargs == {"k": 3}


def test_install_never_overwrites_an_existing_exec():
    """Qt 自己有 `exec` 时不许覆盖——覆盖等于拿垫片去改 Qt 的行为。"""
    shim = _load_shim()

    def original(self):
        return "qt 自己的"

    cls = type("HasBoth", (), {"exec": original,
                               "exec_": lambda self: "旧的"})
    shim.install(_FakeModule(HasBoth=cls))
    assert cls.__dict__["exec"] is original


def test_event_alias_also_forwards_self():
    """取坐标的别名同理：`position()` 要转成绑定好的 `localPos()`。"""
    shim = _load_shim()
    seen = []

    class Ev:
        def localPos(self):          # noqa: N802 - Qt5 的名字
            seen.append(self)
            return "点"

    shim.install_event_aliases(_FakeModule(Ev=Ev))
    e = Ev()
    assert e.position() == "点"
    assert seen == [e], "self 丢了"


# ---------------------------------------------------------------- 真实模态

def _exec_and_close(run) -> list[str]:
    """跑 `run()`（里面会真 exec 一个菜单），期间每隔一会儿把弹出来的那个关掉。

    原先写的是三个 `QTimer.singleShot(150 / 400 / 900)`：连着 exec 两个菜单时，没用上的那几枪
    会留到后面别的用例的事件循环里去关人家的弹窗。这里换成一个**用完就停**的重复定时器，
    意思不变（不同平台弹出时机不同，多打几枪总能关到）。
    """
    from PySide6.QtCore import QTimer

    closed: list[str] = []

    def close_it():
        w = QApplication.activePopupWidget() or QApplication.activeModalWidget()
        if w is not None:
            closed.append(type(w).__name__)
            w.close()

    timer = QTimer()
    timer.setInterval(150)
    timer.timeout.connect(close_it)
    timer.start()
    try:
        run()
    finally:
        timer.stop()
    return closed


def test_sidebar_menus_really_exec_without_hanging():
    """**真的**把侧栏的两个菜单 exec 起来（不打桩），用定时器关掉。

    仓库里其它离屏用例一律 `_exec_dialogs = False`，把这条路跳过了——
    用户真机上崩的恰恰就是这条。两个绑定上都要跑得通。

    原先 exec 的是顶部阶段条的「更多」菜单（用户报「点『更多』程序未响应」的那一个）。
    2026-09-24 改版阶段条退休，「更多」里的东西分进了侧栏的两个菜单：导航项右键
    （「在单独窗口打开」，双开窗口的入口）与头像菜单（关于 / 退出）——两个都走真 exec。
    `main.py` 的 `selftest_menu_targets` 与 `tools/win7_click_sweep.py` 真 exec 的也是这两个。
    """
    from ui.widgets.sidebar import Sidebar

    bar = Sidebar()
    _exec_and_close(bar.show_account_menu)
    _exec_and_close(lambda: bar.show_nav_menu("orders"))
    # 跑到这里没崩、没挂死就算过；菜单有没有被关到不强求（不同平台弹出时机不同）


def test_menu_exec_with_a_point_is_callable_on_this_binding():
    """`menu.exec(QPoint)` 在当前绑定上必须能调、能返回。

    Win10（PySide6）本来就有 exec；Win7（PySide2）靠垫片。这条两边都锁。
    """
    from PySide6.QtCore import QTimer

    menu = QMenu()
    menu.addAction("甲")
    QTimer.singleShot(150, lambda: (QApplication.activePopupWidget() or menu).close())
    QTimer.singleShot(600, lambda: (QApplication.activePopupWidget() or menu).close())
    menu.exec(QPoint(0, 0))       # 不崩即可（返回 None 表示没选中）


# ---------------------------------------------- 2026-09-12 系统排查扫出来的两处

def test_row_handlers_guard_against_stale_row_cache() -> None:
    """选中信号越界必须挡住——Qt 槽里抛 IndexError 的表现就是「点了没反应」。

    2026-09-12 用户要求排查 Win7 版「点某个功能没反应」，在 PySide2 上逐张表点右键时
    扫出来的：`dict_activity._show_slots` 与 `kb_activity._on_select` 直接
    `self._rows[rows[0].row()]`，没有同仓库其它 9 处都有的 `0 <= i < len(...)` 护栏。
    表格行数与行缓存是分两步换的，选中信号在中间那一刻触发就会越界。
    """
    import re

    for rel in ("activity/dict_activity.py", "activity/kb_activity.py"):
        src = (ROOT / rel).read_text(encoding="utf-8")
        assert re.search(r"if not 0 <= i < len\(self\._(?:r_)?rows\)", src), \
            f"{rel} 里取选中行时没有越界护栏"


def test_pdf_fallback_says_it_in_chinese_without_leaking_the_exception() -> None:
    """Win7 版一定走 PDF 降级路径，那句话是常态说辞，不许把英文异常与构建机路径摆给用户。"""
    src = (ROOT / "ui" / "widgets" / "pdf_viewer.py").read_text(encoding="utf-8")
    i = src.index("def available(")
    body = src[i: src.index("class PdfPreviewDialog", i)]
    assert "改用系统程序打开" in body
    assert "{exc}" not in body, "异常原文只进日志，不进给用户看的那句话（铁律 6）"
    assert "file=sys.stderr" in body, "细节要留在日志里，不能一声不响地丢掉"


def test_win7_sweep_scripts_are_shipped() -> None:
    """三个排查脚本要跟着仓库走——改完 Qt 相关代码得能再扫一遍（CLAUDE.md 留档）。"""
    for name in ("win7_qt_scan.py", "win7_click_sweep.py", "win7_dialog_sweep.py"):
        p = ROOT / "tools" / name
        assert p.is_file(), f"缺 tools/{name}"
        head = p.read_text(encoding="utf-8")[:800]
        assert "PySide2" in head, f"tools/{name} 的文件头要写明它得用 PySide2 那个环境跑"
