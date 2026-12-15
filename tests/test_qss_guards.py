"""QSS 的几道护栏（2026-10-04 卡顿与瘦身 W17）。

定位：这一轮审计在样式表里查出三件「不报错、只是悄悄不生效」的事，这里各锁一条，外加一次换主题
只抛光一遍：
1. **花括号不许嵌套**：chat.qss 的 ``#noticeLine[kind="error"]`` 那一块 2026-08-30 起少了 ``;}``，
   把下面 warn 那条一起吞掉，Qt 整段丢弃——对话里的出错与警示提示一直是提示灰，一个多月没人发现。
   去掉注释、把 ``@{token}`` 换成占位之后逐字数括号，深度过 1 就红。
2. **出错 / 警示提示的颜色跟普通提示不一样**（深浅两套都验，真控件读 palette，不看源码）；
3. **设置页 / 报价页二级导航的当前项看得出来**：NavRail 标当前项用的是 ``setChecked``，原规则写的却是
   ``[navActive="true"]``（没有一处设过），当前项与别的项画得一模一样。拿像素 A/B 锁着；
4. **换一次主题，我们自己不再多抛光**：`app.setStyleSheet` 本身就会把每个活着的控件重抛光，
   原先 `reload_app_styles` 与 `MainWindow.refresh_theme` 又各对整棵树来一遍（约 2100 个控件 × 2）。
   这一条在子进程里建一个真 MainWindow 量：走设置页那条路的抛光次数，不许比光 `app.setStyleSheet`
   多出「一整棵树」那么多。

另有两条只读文件名、不建控件（2026-10-04 第五波）：`loader` 里登记的样式都真有文件，pages/ 与
widgets/ 下每一份 qss 也都登记了——哪一边对不上，都是那份样式静默不生效。

前三条只把样式表设在测试自己那棵小控件树上，**绝不 `app.setStyleSheet`**（原因见
tests/test_single_accent.py 文件头：全量跑时进程里活着几十个窗口，铺一次要半分钟）。第 4 条要的正是
app 级那一下，所以放进子进程，与本进程里活着多少窗口无关。
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from bll.widgets import theme  # noqa: E402
from tests.every_row import every_row

STYLES = ROOT / "ui" / "styles"
_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_TOKEN_RE = re.compile(r"@\{[^}]*\}")


# ---------------------------------------------------------------- 1. 花括号


def _brace_problems(text: str) -> list[str]:
    """去掉注释与 ``@{token}`` 之后逐字数括号：深度过 1、出现负数、末尾没收口都算问题。"""
    body = _TOKEN_RE.sub("X", _COMMENT_RE.sub("", text))
    problems = []
    depth = 0
    line = 1
    for ch in body:
        if ch == "\n":
            line += 1
        elif ch == "{":
            depth += 1
            if depth > 1:
                problems.append(f"第 {line} 行附近：规则块里又开了一个块（上一块没收口）")
        elif ch == "}":
            depth -= 1
            if depth < 0:
                problems.append(f"第 {line} 行附近：多了一个右括号")
                depth = 0
    if depth:
        problems.append("文件末尾还有没收口的块")
    return problems


def test_the_brace_checker_catches_the_old_notice_bug() -> None:
    old = ('#noticeLine[kind="error"] {\n    color: @{state.error|lighten:15}\n\n'
           '#noticeLine[kind="warn"] QLabel {\n    color: @{state.warn};\n};\n}\n')
    assert _brace_problems(old), "检查器认不出 2026-08-30 那一块"
    assert not _brace_problems('#a { color: @{state.warn}; }\n/* { 注释里的括号不算 */\n#b { x: y }\n')


def test_no_qss_file_nests_a_brace() -> None:
    files = sorted(STYLES.rglob("*.qss"))
    assert files, "一份 qss 都没找到"
    bad = {p.relative_to(ROOT).as_posix(): probs for p in files
           if (probs := _brace_problems(p.read_text(encoding="utf-8")))}
    assert not bad, f"QSS 花括号没对齐（Qt 会静默丢掉整段）：{bad}"


def test_message_box_styles_are_gone() -> None:
    """全仓早已没有 QMessageBox（确认框是 QDialog），它的样式与加载函数 2026-10-04 一起删了。"""
    from ui.styles import loader

    assert not (STYLES / "widgets" / "message_box.qss").exists()
    assert "message_box" not in loader.WIDGET_STYLES
    assert not hasattr(loader, "apply_message_box_style")
    for path in STYLES.rglob("*.qss"):
        assert "QMessageBox" not in _COMMENT_RE.sub("", path.read_text(encoding="utf-8")), path.name


def test_every_registered_style_file_is_on_disk() -> None:
    """登记了的页面 / 组件样式都真有文件（2026-10-04 第五波）：原先 PAGE_STYLES 里列着 dwg / dict / kb /
    settings / about 五个磁盘上没有的文件——dwg 那一页 2026-09-06 就删了，另外四页从来没有专属样式。
    `loader._read` 对不存在的文件回空串、一声不吭，表里写错一个文件名，那一页的样式就静默没了。"""
    from ui.styles import loader

    missing = [f"pages/{name}" for name in loader.PAGE_STYLES.values()
               if not (STYLES / "pages" / name).is_file()]
    missing += [f"widgets/{name}.qss" for name in loader.WIDGET_STYLES
                if not (STYLES / "widgets" / f"{name}.qss").is_file()]
    assert not missing, f"登记了却没有文件：{missing}"


def test_every_style_file_on_disk_is_registered() -> None:
    """反过来也要成立（2026-10-04 第五波复核）：`PAGE_STYLES` 只登记真有文件的页之后，在 pages/ 下
    新建一份 qss 却忘了在 loader 里登一行，这份样式**一条都进不了全应用样式表**，也不报错——原先
    dict / kb / settings / about 预先登记着，文件一放进去就生效；这四行删了，「忘了登记」就靠这一条挡。
    widgets/ 同理：`WIDGET_STYLES` 按顺序拼，没登记的那份一样静默不进。"""
    from ui.styles import loader

    stray = sorted(f"pages/{p.name}" for p in (STYLES / "pages").glob("*.qss")
                   if p.name not in set(loader.PAGE_STYLES.values()))
    stray += sorted(f"widgets/{p.name}" for p in (STYLES / "widgets").glob("*.qss")
                    if p.stem not in loader.WIDGET_STYLES)
    assert not stray, f"磁盘上有、loader 里没登记（不会进全应用样式表）：{stray}"


# ---------------------------------------------------------------- 2/3. 真控件真颜色


def _app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _styled_host(mode: str):
    from PySide6.QtWidgets import QWidget

    from ui.styles.loader import load_app_stylesheet

    theme.set_mode(mode)
    host = QWidget()
    host.setStyleSheet(load_app_stylesheet())
    return host


@every_row("mode", ["light", "dark"])
def test_error_and_warn_notices_are_not_the_info_grey(mode: str) -> None:
    from PySide6.QtGui import QPalette
    from PySide6.QtWidgets import QVBoxLayout

    from ui.widgets.chat_bubbles import NoticeLine

    _app()
    before = theme.current_mode()
    try:
        host = _styled_host(mode)
        lay = QVBoxLayout(host)
        lines = {kind: NoticeLine("这一句", kind) for kind in ("info", "error", "warn")}
        for line in lines.values():
            lay.addWidget(line)
        host.show()
        got = {k: w.palette().color(QPalette.ColorRole.WindowText).name().lower() for k, w in lines.items()}
        t = theme.tokens(mode)
        assert got["info"] == t["text.hint"].lower(), got
        assert got["error"] == t["state.error"].lower(), got
        assert got["warn"] == t["state.warn"].lower(), got
        assert len(set(got.values())) == 3, f"{mode}：出错 / 警示 / 普通提示颜色撞了：{got}"
        host.close()
    finally:
        theme.set_mode(before)


@every_row("mode", ["light", "dark"])
def test_settings_nav_current_item_looks_different(mode: str) -> None:
    """三项同名：当前那一项与另两项像素不同，另两项彼此像素相同（对照组，证明差异只来自选中）。"""
    from PySide6.QtGui import QColor

    from ui.widgets.nav_rail import NavRail

    _app()
    before = theme.current_mode()
    try:
        host = _styled_host(mode)
        rail = NavRail([("a", "外观"), ("b", "外观"), ("c", "外观")], parent=host)
        rail.set_current("a")
        host.resize(240, 200)
        rail.resize(240, 200)
        host.show()
        a, b, c = (rail.buttons[k] for k in ("a", "b", "c"))
        assert a.size() == b.size() == c.size()
        img = {k: btn.grab().toImage() for k, btn in (("a", a), ("b", b), ("c", c))}
        assert img["b"] == img["c"], "两个都没选中的项画得不一样，A/B 对照不成立"
        assert img["a"] != img["b"], f"{mode}：当前项与别的项画得一模一样"
        # 差异是强调色那一条左边线（:checked 的颜色在画的时候才用，palette 里读不到，只能看像素）
        accent = QColor(theme.tokens(mode)["accent.primary"]).rgb()

        def accent_pixels(image) -> int:
            mid = image.height() // 2
            return sum(1 for x in range(min(4, image.width())) if image.pixel(x, mid) == accent)

        assert accent_pixels(img["a"]) >= 1, f"{mode}：当前项左边没有强调色竖线"
        assert accent_pixels(img["b"]) == 0
        host.close()
    finally:
        theme.set_mode(before)


# ---------------------------------------------------------------- 4. 换主题只抛光一遍

_POLISH_PROBE = r'''
import collections, os, sys
sys.path.insert(0, ROOT)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
import main
main._isolate_db_for_selftest()                 # 建窗口之前：建页就会连库（同 --selftest）
from PySide6.QtWidgets import QApplication, QProxyStyle, QWidget
try:
    from shiboken6 import getCppPointer
except ImportError:                              # Win7 版（PySide2）
    from shiboken2 import getCppPointer

app = QApplication([])
counts = collections.Counter()
state = {"on": False}

class Counting(QProxyStyle):
    def polish(self, arg):
        if state["on"] and isinstance(arg, QWidget):
            counts[getCppPointer(arg)[0]] += 1
        return super().polish(arg)

app.setStyle(Counting("Fusion"))
from bll.widgets import theme
from ui.styles import loader
loader.apply_app_styles(app)
from activity.main_window import MainWindow
win = MainWindow()
win.resize(1280, 800)
win.show()
app.processEvents()

def measure(fn):
    counts.clear(); state["on"] = True
    fn(); app.processEvents()
    state["on"] = False
    return sum(counts.values()), len(counts)

theme.set_mode("dark")
bare, n = measure(lambda: app.setStyleSheet(loader.load_app_stylesheet()))
theme.set_mode("light")
path, _ = measure(lambda: (loader.reload_app_styles(app), win.refresh_theme()))
theme.set_font_scale(1.25)
font, _ = measure(lambda: (loader.reload_app_styles(app), win.refresh_theme()))
extra, _ = measure(lambda: loader.refresh_style_tree(win))
print("POLISH", bare, path, font, extra, n)
win.close()
'''


def test_one_theme_switch_adds_no_tree_pass_of_our_own() -> None:
    code = "ROOT = " + repr(str(ROOT)) + "\n" + _POLISH_PROBE
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=240, cwd=str(ROOT))
    assert proc.returncode == 0, proc.stderr[-3000:]
    line = [ln for ln in proc.stdout.splitlines() if ln.startswith("POLISH ")]
    assert line, proc.stdout[-2000:]
    bare, path, font, extra, widgets = map(int, line[-1].split()[1:])
    assert widgets > 500, f"主窗口才 {widgets} 个控件被抛光，量错了对象"
    # 一整棵树多抛光一遍会多出约「控件数」那么多次；量具本身要灵敏到看得见它
    assert extra >= widgets * 0.9, (extra, widgets)
    # 设置页那条路（换主题、换字号）与光 app.setStyleSheet 相比，多出来的不到半棵树
    # （留的余量给侧栏 / 底栏那几处画出来的东西各自 refresh_style 一下）
    assert path - bare < widgets / 2, f"换主题多抛光了 {path - bare} 次（控件 {widgets} 个）"
    assert font - bare < widgets / 2, f"换字号多抛光了 {font - bare} 次（控件 {widgets} 个）"
