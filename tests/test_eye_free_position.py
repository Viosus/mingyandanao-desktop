"""眼睛助手的三个毛病（用户反馈第 18 条）。

原话：「小眼睛没法放在除了四个角之外其他的位置，点它之后它也没有任何功能提供，
也没有选项让他不要出现」。三条各有各的根因，实测确认过：

1. **只能停四角**：松手时只更新了吸附角，`_margin` **从来没跟着更新过**
   （用户的 ui.yaml 里 corner 变了 offset 一直是 16,16）→ 拖到哪儿都弹回角上。
2. **点了没反应**：`clicked` 接的是 `show_chat(focus=True)`，而 v0.2 起对话栏常驻
   展开，`is_chat_open()` 恒为真 → 整段跳过；且 `setFocus` 打在容器上不是输入框
   → 界面零变化。
3. **关不掉**：`eye.enabled` 这个配置项一直在，但设置页 grep「eye」零命中，
   且它只在启动时读一次。

注：本文件不写真实 ui.yaml——`tests/conftest.py` 已把可写配置目录重定向到临时路径
（2026-08-28 有一次拖动测试真把开发机的 corner 改掉了）。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def win():
    from activity.main_window import MainWindow

    w = MainWindow()
    w.resize(1440, 900)
    w.show()
    _app.processEvents()
    return w


def _drop_at(eye, x: int, y: int) -> None:
    """模拟「拖到 (x,y) 后松手」——走的是 mouseReleaseEvent 里的那两行。"""
    eye.move(x, y)
    eye._corner = eye._nearest_corner()            # noqa: SLF001
    eye._margin = eye._margin_for(eye._corner)     # noqa: SLF001
    eye.reposition()
    eye._save_position()                           # noqa: SLF001


# ---------------------------------------------------------------- 任意位置

def test_eye_stays_where_it_was_dropped(win) -> None:
    """拖到屏幕中间松手，它就该待在那儿——不许弹回角上。"""
    eye = win._eye                                 # noqa: SLF001
    _drop_at(eye, 700, 400)
    assert (eye.x(), eye.y()) == (700, 400), "松手后被弹回角上了"


def test_dropped_position_survives_a_resize(win) -> None:
    """窗口变大后仍锚在同一个角上，相对距离不变（这就是记角+记边距的意义）。"""
    eye = win._eye                                 # noqa: SLF001
    _drop_at(eye, 300, 600)
    corner, margin = eye.corner(), eye.margin()
    win.resize(1600, 1000)
    _app.processEvents()
    eye.reposition()
    assert eye.corner() == corner and eye.margin() == margin
    parent = eye.parentWidget()
    # 锚在左下：到左边与到下边的距离都该保持
    if corner == "bl":
        assert eye.x() == margin[0]
        assert parent.height() - eye.y() - eye.height() == margin[1]


def test_eye_is_clamped_back_into_view(win) -> None:
    """窗口缩小后不许跑出可视区，否则再也点不着。"""
    eye = win._eye                                 # noqa: SLF001
    _drop_at(eye, 1200, 800)
    win.resize(700, 500)
    _app.processEvents()
    eye.reposition()
    parent = eye.parentWidget()
    assert 0 <= eye.x() <= max(0, parent.width() - eye.width())
    assert 0 <= eye.y() <= max(0, parent.height() - eye.height())


def test_margin_is_actually_saved(win) -> None:
    """边距要真的写进配置——只存角不存边距正是原来那个 bug。"""
    from bll.config import load_ui_config

    _drop_at(win._eye, 500, 300)                   # noqa: SLF001
    saved = (load_ui_config() or {}).get("eye") or {}
    assert list(saved.get("offset") or []) == list(win._eye.margin())  # noqa: SLF001
    assert saved.get("corner") == win._eye.corner()                    # noqa: SLF001


# ---------------------------------------------------------------- 点它有反应

def test_clicking_the_eye_shows_something(win) -> None:
    """点眼睛必须有看得见的变化。

    2026-09-23 起那个变化是**头上冒四个泡**（用户拍板），不再是「光标进输入框」
    ——对话栏常驻展开之后，那一下在屏幕上几乎什么都不变，正是用户反馈第 18 条
    「点它没有任何功能」的由来。选了「对话」那个泡，焦点照旧会进输入框，
    锁在 `tests/test_eye_dock_offscreen.py`。
    """
    win._on_eye_clicked()                          # noqa: SLF001
    _app.processEvents()
    assert win._bubbles.isVisible(), "点了眼睛，头上什么都没冒出来"      # noqa: SLF001


def test_picking_the_chat_bubble_focuses_the_input(win) -> None:
    """点「对话」那个泡：小浮层出来，光标落进输入框本身（不是容器）。"""
    win._on_eye_clicked()                          # noqa: SLF001
    win._bubbles.buttons()[0].click()              # noqa: SLF001
    _app.processEvents()
    assert win._dock.current_key() == "chat"       # noqa: SLF001
    assert win._chat._input.hasFocus(), "开了小对话框，输入框却没拿到焦点"  # noqa: SLF001


def test_chat_focus_input_targets_the_editor_not_the_container(win) -> None:
    """`focus_input()` 要把焦点放到输入框本身——放在容器上等于什么都没做。

    2026-09-24 改版起启动在首页、明言AI 收着（原先对话栏常驻展开，建窗就能放焦点）。
    收着的时候 `focus_input()` 要如实返回 False：看不见的输入框放了焦点也没用，
    不许报「放进去了」。打开右边的 AI 栏之后才放得进去，而且落在输入框上、不在容器上。
    """
    assert not win.is_chat_open()
    assert win._chat.focus_input() is False, "明言AI 收着，却说光标放进去了"  # noqa: SLF001

    win.open_ai_panel(focus=False)
    _app.processEvents()
    assert win._chat.focus_input() is True         # noqa: SLF001
    assert win._chat._input.hasFocus()             # noqa: SLF001
    assert not win._chat.hasFocus(), "焦点落在了容器上"  # noqa: SLF001


# ---------------------------------------------------------------- 关得掉

def test_eye_can_be_turned_off_and_takes_effect_at_once(win) -> None:
    """右键「不显示眼睛助手」→ 当场消失，且配置里记下来。"""
    from bll.config import load_ui_config

    win._on_eye_menu("hide")                       # noqa: SLF001
    assert win._eye.isHidden()                     # noqa: SLF001
    assert ((load_ui_config() or {}).get("eye") or {}).get("enabled") is False


def test_settings_page_has_an_eye_switch(win) -> None:
    """设置页要有开关——之前只能改配置文件，界面上 grep「eye」零命中。"""
    from bll.config import load_ui_config

    page = win._pages["settings"]                  # noqa: SLF001
    assert hasattr(page, "_eye_box"), "设置页没有眼睛助手开关"

    page._eye_box.setCurrentIndex(1)               # noqa: SLF001 - 选「不显示」
    _app.processEvents()
    assert ((load_ui_config() or {}).get("eye") or {}).get("enabled") is False
    assert win._eye.isHidden(), "设置里关了，界面上还在——说明没有当场生效"  # noqa: SLF001

    page._eye_box.setCurrentIndex(0)               # noqa: SLF001 - 再打开
    _app.processEvents()
    assert not win._eye.isHidden()                 # noqa: SLF001


def test_eye_context_menu_exists() -> None:
    """右键菜单本身要在（用户原话：点它之后没有任何功能提供）。"""
    from ui.widgets.eye_assistant import EyeAssistant

    eye = EyeAssistant()
    assert hasattr(eye, "contextMenuEvent")
    assert hasattr(eye, "menu_action")


def test_default_offset_matches_the_config_template() -> None:
    """代码里的缺省边距要和 ui.example.yaml 一致，否则两处会悄悄分叉。"""
    import yaml

    from activity.main_window import _EYE_DEFAULT_OFFSET

    template = yaml.safe_load(
        (ROOT / "config" / "ui.example.yaml").read_text(encoding="utf-8"))
    assert list(template["eye"]["offset"]) == list(_EYE_DEFAULT_OFFSET)


# ---------------------------------------------------------------- 退出收尾

def test_window_waits_for_the_worker_on_close(win) -> None:
    """退出要等在跑的工作线程收尾（B7）。

    模块注释从 v0.2 起就写着「工作线程收尾在 closeEvent 里等待完成」，
    而这个方法**一直不存在**——退出时 worker 还在跑就会被析构。
    """
    calls = []

    class _FakeWorker:
        def isRunning(self):        # noqa: N802
            return True

        def requestInterruption(self):   # noqa: N802
            calls.append("interrupt")

        def wait(self, ms):
            calls.append(("wait", ms))
            return True

    win._chat._worker = _FakeWorker()      # noqa: SLF001
    win.close()
    assert calls and calls[0] == "interrupt", "退出时没有请求中断工作线程"
    assert calls[1][0] == "wait", "请求了中断却没等它收尾"
