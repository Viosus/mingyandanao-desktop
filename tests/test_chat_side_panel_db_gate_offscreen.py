"""对话侧栏：公司库连不上（没登录）时不许静默空着，要在「当前上下文」区说出原因。

2026-09-15 起公司库要登录才连（388d6f8）。侧栏原先 `except Exception: return`——
没登录时它就那么空着或挂着上一次的内容，人分不清是没订单、没登录还是侧栏坏了。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel, QPushButton  # noqa: E402

REASON = "这台机器还没登录过公司账号。公司数据库要登录之后才能连。"


def _texts(box) -> list[str]:
    out = []
    for i in range(box.count()):
        w = box.itemAt(i).widget()
        if w is None:
            continue
        for lab in [w] + w.findChildren(QLabel):
            if isinstance(lab, QLabel) and lab.text():
                out.append(lab.text())
        for btn in [w] + w.findChildren(QPushButton):
            if isinstance(btn, QPushButton) and btn.text():
                out.append(btn.text())
    return out


def test_side_panel_says_why_when_db_is_gated(monkeypatch) -> None:
    from bll.store import db
    from bll.store.dbapi import DbUnavailable
    from ui.widgets.chat_side_panel import ChatSidePanel

    _app = QApplication.instance() or QApplication([])
    panel = ChatSidePanel()

    def refuse():
        raise DbUnavailable(REASON)

    monkeypatch.setattr(db, "connect", refuse)
    panel.refresh()                                            # 原先这里静默 return
    texts = _texts(panel._sections["context"])                 # noqa: SLF001
    assert any(REASON in t for t in texts), texts
    # 原因说完就停：原先挂的那颗「去设置页登录」跳转键 2026-09-28 铁律 12 删了
    box = panel._sections["context"]                           # noqa: SLF001
    assert box.count() == 1, texts                             # 只有那一句
    assert not isinstance(box.itemAt(0).widget(), QPushButton)
    assert "actions" not in panel._sections                    # noqa: SLF001 - 快捷动作那一区 2026-10-08 删了


def test_side_panel_other_errors_still_do_not_crash_but_say_so(monkeypatch) -> None:
    from bll.store import db
    from ui.widgets.chat_side_panel import ChatSidePanel

    _app = QApplication.instance() or QApplication([])
    panel = ChatSidePanel()

    def boom():
        raise RuntimeError("x")

    monkeypatch.setattr(db, "connect", boom)
    panel.refresh()
    texts = _texts(panel._sections["context"])                 # noqa: SLF001
    assert any("读不出来" in t for t in texts), texts
    # 英文类名只进日志，不上屏（铁律 6；2026-09-25 P9 复核：原先写「侧栏读不出来（RuntimeError）」）
    assert not any("RuntimeError" in t for t in texts), texts
