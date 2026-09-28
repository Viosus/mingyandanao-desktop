# -*- coding: utf-8 -*-
"""界面反馈三件套：按键按下有反应、拖进框里看得见、跑着的时候有东西在转。

对应 2026-09-15 用户那条：「按键要圆角且点下去有反馈。把文件拉到文件框里的时候框也要有
反馈，起码让人知道是放进了哪个框。加载的时候要有转圈的动画。」

**为什么这份测试非有不可**：这仓库咬过两次「写好了没人调用 = 这个功能不存在」
（`blobs.upload_pending` 落地后全仓零调用；`auth_provision.status_text` 从落地到删除
全程零调用）。拖放高亮与转圈都是「不接上就完全看不出来」的东西，所以这里逐页
真的建控件、真的投事件，不只测模块本身能不能跑。

零联网、零真库：只建控件、投假的拖放事件。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

STYLES = ROOT / "ui" / "styles"


@pytest.fixture(scope="module")
def app():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _flush_deferred_deletes():
    """用例里 `deleteLater()` 的控件，跑完当场真删掉。

    不在事件循环里时 `processEvents()` 不处理 DeferredDelete（2026-09-28 实测），那些页面照样活着，
    最后交给 Python 的循环 GC 去收；GC 在后面别的用例里半路收它时，析构一张表会调到一个
    __dict__ 已被清空的 RowMenu（同日复核实测红过）。所以显式送一遍。
    """
    yield
    try:
        from PySide6.QtCore import QCoreApplication, QEvent
    except ImportError:
        return
    if QCoreApplication.instance() is not None:
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


# ================================================================ 假拖放事件
# 直接调页面的 dragEnterEvent/dropEvent，不去构造真的 QDragEnterEvent：
# 那个构造签名在 PySide6 与 Win7 版的 PySide2 上不一样（位置参数一个收 QPoint
# 一个收 QPointF），测试没必要绑死在某一个绑定上。dragLeave 用真事件——它要传给 super()。

class _Mime:
    def __init__(self, paths: list[str]) -> None:
        from PySide6.QtCore import QUrl

        self._urls = [QUrl.fromLocalFile(p) for p in paths]

    def hasUrls(self) -> bool:  # noqa: N802
        return bool(self._urls)

    def urls(self):
        return self._urls


class _DragEvent:
    def __init__(self, paths: list[str]) -> None:
        self._mime = _Mime(paths)
        self.accepted = False

    def mimeData(self):  # noqa: N802
        return self._mime

    def acceptProposedAction(self) -> None:  # noqa: N802
        self.accepted = True


# ================================================================ 拖放反馈

_DRAG_PAGES = [
    ("activity.orders_activity", "OrdersActivity"),
    ("activity.chat_activity", "ChatActivity"),
    ("activity.format_activity", "FormatActivity"),
    ("activity.excel_activity", "ExcelActivity"),
    ("activity.home_activity", "HomeActivity"),    # 2026-09-24 首页：拖进来挂成会话框附件
]


@pytest.mark.parametrize(("module", "cls_name"), _DRAG_PAGES)
def test_every_drop_page_lights_up_and_goes_dark_again(app, module, cls_name, tmp_path):
    """四个收拖放的页面：拖进来要亮，放开/移走要灭。

    2026-09-15 之前这四页**一律没有任何视觉反馈**——文件拖到页面上，屏幕一动不动。
    """
    import importlib

    from PySide6.QtGui import QDragLeaveEvent

    page = getattr(importlib.import_module(module), cls_name)()
    assert page.property("dragOver") in (None, "false"), "还没拖就亮着"

    page.dragEnterEvent(_DragEvent([str(tmp_path / "a.xls")]))
    assert page.property("dragOver") == "true", f"{cls_name} 拖进来没反应"

    # 移走：关灯是**延迟**的（见 drag_feedback 文件头），先确认预约上了再快进
    page.dragLeaveEvent(QDragLeaveEvent())
    assert page._drag_off_timer().isActive(), "移走了却没安排关灯"      # noqa: SLF001
    page._set_drag_over(False)                                         # noqa: SLF001
    assert page.property("dragOver") == "false"

    page.deleteLater()
    app.processEvents()


@pytest.mark.parametrize(("module", "cls_name"), _DRAG_PAGES)
def test_dropping_turns_the_light_off_immediately(app, module, cls_name, tmp_path,
                                                  monkeypatch):
    """放开的一瞬间就要灭，不能等那 120ms——文件已经收下了，灯还亮着是在说假话。"""
    import importlib

    page = getattr(importlib.import_module(module), cls_name)()
    got: list[list[str]] = []
    monkeypatch.setattr(page, "on_files_dropped", got.append)

    page.dragEnterEvent(_DragEvent([str(tmp_path / "a.xls")]))
    event = _DragEvent([str(tmp_path / "a.xls")])
    page.dropEvent(event)

    assert page.property("dragOver") == "false", "放开了灯还亮着"
    assert not page._drag_off_timer().isActive()                       # noqa: SLF001
    # QUrl.toLocalFile 在 Windows 上给的是正斜杠，比字符串前先归一
    assert event.accepted
    assert [[Path(x) for x in batch] for batch in got] == [[tmp_path / "a.xls"]]
    page.deleteLater()
    app.processEvents()


def test_a_drag_with_no_files_never_lights_up(app):
    """拖的是一段文字而不是文件：不许亮，亮了就是承诺了一件做不到的事。"""
    from activity.excel_activity import ExcelActivity

    page = ExcelActivity()
    page.dragEnterEvent(_DragEvent([]))
    assert page.property("dragOver") in (None, "false")
    page.deleteLater()
    app.processEvents()


def test_check_box_highlights_on_enter_and_on_move(app, tmp_path):
    """核对框：拖着在两个框之间来回移动，高亮要跟着走。

    只有 dragEnterEvent 置位是不够的——从 A 移到 B 会触发 A 的 dragLeave，
    而 B 只在**首次**进入时收到 dragEnter；再移回 B，B 就不亮了。
    """
    from PySide6.QtGui import QDragLeaveEvent

    from ui.widgets.check_drop_box import CheckDropBox

    box = CheckDropBox("核对框1")
    assert box.property("dragOver") in (None, "false")

    box.dragEnterEvent(_DragEvent([str(tmp_path / "a.xls")]))
    assert box.property("dragOver") == "true"

    box.dragLeaveEvent(QDragLeaveEvent())
    assert box.property("dragOver") == "false"

    box.dragMoveEvent(_DragEvent([str(tmp_path / "a.xls")]))
    assert box.property("dragOver") == "true", "移回来没再亮——只在 dragEnter 里置位了"
    box.deleteLater()
    app.processEvents()


def test_the_check_box_title_really_changes_color_not_just_the_property(app, tmp_path):
    """真查生效的样式，不只查属性置没置位。

    标题变色写成后代选择器 `[dragOver="true"] #checkDropTitle`，而 **Qt 不会因为祖先的
    动态属性变了就重算后代**——`_set_drag_over` 里必须是 `refresh_style_tree`。
    只断言 `property("dragOver") == "true"` 的话，有人改回 `refresh_style` 测试照样绿，
    而界面上标题一动不动（erpf-61 2026-09-15 复核时点出来的）。
    这里比的是标题真实的前景色。
    """
    from PySide6.QtGui import QPalette

    from ui.styles.loader import load_app_stylesheet
    from ui.widgets.check_drop_box import CheckDropBox

    # 样式只铺在这棵小控件树上，不碰 app 级样式表：`app.setStyleSheet` 会把进程里所有活着的控件
    # 重抛光一遍，全量里排到后面时前面漏下几百个窗口，一次要几分钟（erpf-dd 2026-09-15 实测
    # 24 个 MainWindow 时 30.8 秒），看着就是挂死。子树抛光与进程里堆了多少窗口无关。
    box = CheckDropBox("核对框1")
    box.setStyleSheet(load_app_stylesheet())
    box.show()
    app.processEvents()

    def title_color() -> str:
        return box._title.palette().color(QPalette.ColorRole.WindowText).name()   # noqa: SLF001

    plain = title_color()
    box.dragEnterEvent(_DragEvent([str(tmp_path / "a.xls")]))
    app.processEvents()
    assert title_color() != plain, "标题颜色没变——多半是只刷了框自己，没刷整棵树"
    box.deleteLater()
    app.processEvents()


def test_the_check_box_highlight_is_more_than_a_thin_border():
    """高亮得看得出来：2px 实线 + 换底 + 标题变色，缺一条就退回「两个框看着一样」。"""
    qss = (STYLES / "pages" / "check.qss").read_text(encoding="utf-8")
    # 先把 @{token} 抹掉再按大括号切——token 自己带一对大括号，不抹就切在它身上
    flat = _TOKEN_RE.sub("TOKEN", qss)
    block = flat.split('#checkDropBox[dragOver="true"]', 1)[1].split("}", 1)[0]
    assert "2px solid" in block, "还是 1px，两个框并排时看不出是哪个亮了"
    assert "background-color" in block, "只换了边框没换底"
    assert '#checkDropBox[dragOver="true"] #checkDropTitle' in qss, "标题没跟着变色"


# ================================================================ 转圈

def test_spinner_starts_stops_and_never_leaves_a_timer_running(app):
    """转圈最要紧的一条：停下来（含被藏起来）时定时器真的停了。

    常驻的 33ms 定时器会让整个进程永远不空闲，而这种控件绝大多数时间是藏着的。
    """
    from ui.widgets.busy_spinner import BusySpinner

    sp = BusySpinner()
    assert not sp._timer.isActive() and sp.isHidden()          # noqa: SLF001

    sp.start()
    assert sp._timer.isActive() and sp.is_spinning()           # noqa: SLF001

    sp.hide()                       # 页面被切走、窗口最小化都会走到这里
    assert not sp._timer.isActive(), "藏起来了还在烧 CPU"       # noqa: SLF001

    sp.show()                       # 回到这一页：还标着忙就该接着转
    assert sp._timer.isActive()                                # noqa: SLF001

    sp.stop()
    assert not sp._timer.isActive() and sp.isHidden()          # noqa: SLF001
    assert not sp.is_spinning()
    sp.deleteLater()
    app.processEvents()


def test_spinner_paints_without_a_theme_switch_blowing_up(app):
    """深浅两套主题下都要画得出来（颜色是每帧现取的）。"""
    from PySide6.QtGui import QPixmap

    from bll.widgets import theme
    from ui.widgets.busy_spinner import BusySpinner

    sp = BusySpinner()
    sp.start()
    try:
        for mode in ("dark", "light"):
            theme.set_mode(mode)
            sp._tick()                                          # noqa: SLF001
            sp.render(QPixmap(sp.size()))                       # 真走一遍 paintEvent
    finally:
        theme.set_mode("dark")
        sp.stop()
        sp.deleteLater()
        app.processEvents()


def test_the_check_page_spins_while_it_checks_and_stops_on_both_paths(app):
    """核对页：开跑就转，**成功与失败两条路都要停**。

    收尾接的是 QThread.finished，不是 done——只在成功分支停圈的话，
    文件读不出来时圈会一直转下去。
    """
    from activity.check_activity import CheckActivity

    page = CheckActivity()
    assert not page._busy.is_busy()                            # noqa: SLF001

    page._busy.set_busy(True)                                  # noqa: SLF001
    assert page._busy.is_busy()                                # noqa: SLF001
    page._clear_box_worker()                                   # noqa: SLF001 - finished 那条路
    assert not page._busy.is_busy(), "按框核对结束了圈还在转"    # noqa: SLF001

    page._busy.set_busy(True)                                  # noqa: SLF001
    page._clear_run_worker()                                   # noqa: SLF001
    assert not page._busy.is_busy(), "按库核对结束了圈还在转"    # noqa: SLF001
    page.deleteLater()
    app.processEvents()


def test_the_format_page_spins_on_its_hint_bar(app):
    """格式页的提示条有自己的圈（原先还有读图那一页的第二条，2026-09-28 随读图纠错删掉）。"""
    from activity.format_activity import FormatActivity

    page = FormatActivity()
    busy = page._busy                                          # noqa: SLF001
    busy.set_busy(True)
    assert busy.is_busy(), "转格式那条没转起来"
    busy.set_busy(False)
    assert not busy.is_busy(), "转格式那条没停"
    assert not hasattr(page, "_h_busy")
    page._clear_worker()                                       # noqa: SLF001
    page.deleteLater()
    app.processEvents()


def test_the_chat_page_spins_while_the_model_thinks(app):
    """对话页：「正在思考…」旁边要有个动的东西（眼睛离输入框太远，看不见）。"""
    from activity.chat_activity import ChatActivity

    page = ChatActivity()
    page._set_busy(True)                                       # noqa: SLF001
    assert page._busy_spinner.is_spinning()                    # noqa: SLF001
    page._set_busy(False)                                      # noqa: SLF001
    assert not page._busy_spinner.is_spinning()                # noqa: SLF001
    # keep_hint=True 是「话留着、但已经不忙了」那条路，圈同样要停
    page._set_busy(True)                                       # noqa: SLF001
    page._set_busy(False, keep_hint=True)                      # noqa: SLF001
    assert not page._busy_spinner.is_spinning()                # noqa: SLF001
    page.deleteLater()
    app.processEvents()


def test_no_character_spinner_anywhere():
    """转圈一律自绘，不许用字符拼——那才是铁律 5 说的图形小图标。"""
    bad = "◐◓◑◒⣾⣽⣻⢿⡿⣟⣯⣷|/-\\"
    text = (ROOT / "ui" / "widgets" / "busy_spinner.py").read_text(encoding="utf-8")
    body = text.split('"""', 2)[-1]              # 文件头 docstring 里提到它们是允许的
    for ch in "◐◓◑◒⣾⣽⣻⢿⡿⣟⣯⣷":
        assert ch not in body, f"busy_spinner 里出现了字符转圈 {ch}"
    assert bad  # 关键字自身不参与断言，只作留档


# ================================================================ 按钮：圆角与三态

#: `@{token}` 与 `@{token|lighten:12}`——抹掉它才能安全地按大括号切规则
_TOKEN_RE = re.compile(r"@\{[^{}]*\}")
#: 这几种是「摆出来给人点」的主力按钮，圆角与 hover/pressed 三样都要齐。
#: toggle（分段按钮）与 settingsNav（二级导航）是别的形态，不在此列。
_MAIN_ROLES = {"primary", "ghost", "muted", "outline", "fail"}


def _button_rules() -> dict[str, dict[str, str]]:
    """{role: {"": 基态声明, ":hover": …, ":pressed": …}}，扫全部 qss。

    **先抹 @{token} 再按大括号切**：token 自己带着一对大括号，不抹的话
    `border: 1px solid @{accent.primary}` 里那个 `}` 会被当成规则结束，
    后面的声明全都归错人（第一版就栽在这里，`accent` 角色整条读不出来）。
    """
    out: dict[str, dict[str, str]] = {}
    for path in sorted(STYLES.rglob("*.qss")):
        text = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.DOTALL)
        text = _TOKEN_RE.sub("TOKEN", text)
        # 一条规则可能挂多个选择器（逗号分隔），逐个记
        for chunk in re.finditer(r"([^{}]+)\{([^}]*)\}", text):
            body = chunk.group(2)
            for sel in chunk.group(1).split(","):
                m = re.search(r'QPushButton\[btnRole="(\w+)"\]([:\w]*)\s*$', sel.strip())
                if m:
                    out.setdefault(m.group(1), {})[m.group(2)] = \
                        out.setdefault(m.group(1), {}).get(m.group(2), "") + body
    return out


def test_every_main_button_role_is_rounded():
    """用户原话「按键要圆角」：五种主力角色的圆角都要 ≥ 6px，且互相一致。

    不一致的话同一排按钮看着像两套控件（原先全是 2px，几乎看不出圆角）。
    """
    rules = _button_rules()
    radii = {}
    for role in sorted(_MAIN_ROLES):
        assert role in rules, f"qss 里没有 btnRole={role} 这个角色了"
        m = re.search(r"border-radius:\s*(\d+)px", rules[role].get("", ""))
        assert m, f"{role} 没写 border-radius"
        radii[role] = int(m.group(1))
        assert radii[role] >= 6, f"{role} 的圆角只有 {radii[role]}px"
    assert len(set(radii.values())) == 1, f"五种角色圆角不一致：{radii}"


def test_every_main_button_role_reacts_to_hover_and_press():
    """用户原话「点下去有反馈」。

    2026-09-15 之前 ghost / muted / outline / fail 四种**只有 pressed 没有 hover**
    ——鼠标划过去毫无反应，看着像不能点。
    """
    rules = _button_rules()
    for role in sorted(_MAIN_ROLES):
        states = rules[role]
        assert ":hover" in states, f"btnRole={role} 没有 hover 态，鼠标划过去没反应"
        assert ":pressed" in states, f"btnRole={role} 没有 pressed 态"


def test_pressing_a_button_sinks_it_by_one_pixel():
    """按下去不只压暗，还要下沉 1px——压暗在深色主题上很不明显。

    写法是把上下内边距各挪 1px（QSS 没有相对内边距）。**基态的横向内边距改了，
    pressed 那份也要跟着改**，否则按下去会横着跳一下，这条测试就是盯这个。
    """
    rules = _button_rules()
    for role in sorted(_MAIN_ROLES):
        base = re.search(r"padding:\s*(\d+)px\s+(\d+)px", rules[role].get("", ""))
        sunk = re.search(r"padding:\s*(\d+)px\s+(\d+)px\s+(\d+)px\s+(\d+)px",
                         rules[role].get(":pressed", ""))
        assert base and sunk, f"{role} 的按下内边距没写全"
        top, side = int(base.group(1)), int(base.group(2))
        assert int(sunk.group(1)) == top + 1, f"{role} 按下去没有下沉"
        assert int(sunk.group(3)) == top - 1, f"{role} 下沉了但总高变了，按下去会撑大"
        assert int(sunk.group(2)) == int(sunk.group(4)) == side, \
            f"{role} 按下时横向内边距和基态不一样，会横着跳一下"
