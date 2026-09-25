"""全仓唯一的确认小窗（ui/widgets/confirm_dialog.py，2026-09-24 替掉三处 QMessageBox）。

为什么要替：`QMessageBox.exec()` 在 PySide2 + offscreen 上必段错误，Win7 弹窗关里
所有基于它的确认框一个都没真 exec 过。这里锁：是 QDialog、字是纯中文、危险动作缺省焦点
在「取消」、三处老调用点都换过来了。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

from ui.widgets.confirm_dialog import ConfirmDialog, ask  # noqa: E402

_app = QApplication.instance() or QApplication([])


def test_is_a_qdialog_with_plain_chinese() -> None:
    from tests.test_plain_text_ui import _pictograph_in

    dlg = ConfirmDialog(None, "确认删除", "删掉后不可恢复。", confirm_text="删除", danger=True)
    assert isinstance(dlg, QDialog)
    for text in (dlg.windowTitle(), dlg.body_text(), dlg._ok.text(), dlg._cancel.text()):  # noqa: SLF001
        assert text and not _pictograph_in(text)


def test_danger_defaults_to_cancel_and_plain_defaults_to_confirm() -> None:
    danger = ConfirmDialog(None, "确认删除", "……", confirm_text="删除", danger=True)
    assert danger._cancel.isDefault() and not danger._ok.isDefault()          # noqa: SLF001
    assert danger._ok.property("btnRole") == "fail"                            # noqa: SLF001
    plain = ConfirmDialog(None, "提示", "是否确认退出软件？")
    assert plain._ok.isDefault()                                                # noqa: SLF001
    assert plain._ok.property("btnRole") == "primary"                          # noqa: SLF001


def _answer(accept: bool) -> None:
    def act() -> None:
        w = QApplication.activeModalWidget()
        if isinstance(w, ConfirmDialog):
            (w.accept if accept else w.reject)()
    QTimer.singleShot(50, act)


def test_ask_really_execs_and_returns_the_choice() -> None:
    """真 exec 一遍（离屏测试普遍跳过模态这条路，0.5.9 就是这么漏过去的）。"""
    _answer(True)
    assert ask(None, "提示", "要继续吗？") is True
    _answer(False)
    assert ask(None, "提示", "要继续吗？") is False


def test_the_three_old_message_boxes_are_gone() -> None:
    # 退出确认 2026-09-25（P8a 第二轮复核 C9 / C35）收成 `_ask_to_exit` 一份问法，菜单「退出」与
    # 标题栏 × 共用它；`_confirm_exit` 只剩「问过了才关」，所以看的是问法那一处
    for rel, fn in (("ui/widgets/table_menu.py", "def _delete("),
                    ("activity/orders_activity.py", "def _confirm("),
                    ("activity/main_window.py", "def _ask_to_exit(")):
        src = (ROOT / rel).read_text(encoding="utf-8")
        body = src[src.index(fn):]
        body = body[:body.index("\n    def ", 1)]
        assert "QMessageBox(" not in body, f"{rel} 的 {fn} 还在用 QMessageBox"
        assert "confirm_dialog import ask" in body, f"{rel} 的 {fn} 没换成 ConfirmDialog"
