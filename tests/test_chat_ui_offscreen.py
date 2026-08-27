"""对话页离屏冒烟：发送 → QThread → mock 模型流式 → 气泡渲染 全闭环（零联网）。"""

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _wait_worker(page, timeout_s: float = 15.0) -> None:
    t0 = time.monotonic()
    while page._worker is not None:  # noqa: SLF001
        _app.processEvents()
        if time.monotonic() - t0 > timeout_s:
            raise TimeoutError("对话线程超时未结束")
        time.sleep(0.01)
    _app.processEvents()


def _bubbles(page) -> list:
    from ui.widgets.chat_bubbles import MessageBubble

    out = []
    layout = page._messages  # noqa: SLF001
    for i in range(layout.count()):
        item = layout.itemAt(i)
        row = item.layout()
        if row is None:
            continue
        for j in range(row.count()):
            w = row.itemAt(j).widget()
            if isinstance(w, MessageBubble):
                out.append(w)
    return out


def test_chat_mock_roundtrip(tmp_path) -> None:
    from activity.chat_activity import ChatActivity
    from bll.ai.chat_service import ChatService
    from bll.store import db

    db_path = str(tmp_path / "chat_ui.db")
    db.connect(db_path).close()

    page = ChatActivity()
    svc = ChatService(db_path=db_path, cfg={"mock": True})
    page._service = svc  # noqa: SLF001 - 离屏测试注入临时库服务
    page._session_id = svc.create_session()  # noqa: SLF001
    page._session_titled = True  # noqa: SLF001

    page._input.setPlainText("你好，测试一下")  # noqa: SLF001
    page._send()  # noqa: SLF001
    _wait_worker(page)

    bubbles = _bubbles(page)
    roles = [b.role for b in bubbles]
    assert roles == ["user", "assistant"]
    assert "你好，测试一下" in bubbles[0].text()
    assert "mock 模式" in bubbles[1].text()

    # 会话已留痕，输入已解锁
    history = svc.load_history(page._session_id)  # noqa: SLF001
    assert [t["role"] for t in history] == ["user", "assistant"]
    assert page._send_btn.isEnabled()  # noqa: SLF001
