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


def _stream_widgets(page, kind=None) -> list:
    """消息流里的组件（Claude 式文档流：直接顺排，不再包在左右分置的行布局里）。"""
    out = []
    layout = page._messages  # noqa: SLF001
    for i in range(layout.count()):
        w = layout.itemAt(i).widget()
        if w is None:
            continue
        if kind is None or isinstance(w, kind):
            out.append(w)
    return out


def _bubbles(page) -> list:
    from ui.widgets.chat_bubbles import MessageBlock

    return _stream_widgets(page, MessageBlock)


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
    # 生成结束：发送按钮回来、停止按钮收起、流式光标已撤
    # （页面未 show 时 isVisible() 恒 False，故用 isHidden 判显式隐藏状态）
    assert not page._send_btn.isHidden()  # noqa: SLF001
    assert page._stop_btn.isHidden()      # noqa: SLF001
    assert "▌" not in bubbles[1]._body.text()  # noqa: SLF001


def _make_page(tmp_path, name="ui.db"):
    from activity.chat_activity import ChatActivity
    from bll.ai.chat_service import ChatService
    from bll.store import db

    db_path = str(tmp_path / name)
    db.connect(db_path).close()
    page = ChatActivity()
    svc = ChatService(db_path=db_path, cfg={"mock": True})
    page._service = svc  # noqa: SLF001
    page._session_id = svc.create_session()  # noqa: SLF001
    page._session_titled = True  # noqa: SLF001
    return page, svc


def test_empty_session_shows_guidance(tmp_path) -> None:
    """空会话给引导而不是一片空白。"""
    from ui.widgets.chat_bubbles import EmptyHint

    page, svc = _make_page(tmp_path, "empty.db")
    page._open_session(page._session_id)  # noqa: SLF001
    hints = _stream_widgets(page, EmptyHint)
    assert len(hints) == 1

    # 发出第一条消息后引导消失
    page._input.setPlainText("你好")  # noqa: SLF001
    page._send()  # noqa: SLF001
    _wait_worker(page)
    assert _stream_widgets(page, EmptyHint) == []


def test_enter_sends_shift_enter_newlines(tmp_path) -> None:
    """Claude 手感：Enter 发送，Shift+Enter 换行。"""
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent

    page, _ = _make_page(tmp_path, "keys.db")
    page._input.setPlainText("测试")  # noqa: SLF001

    shift_enter = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return,
                            Qt.KeyboardModifier.ShiftModifier)
    assert page.eventFilter(page._input, shift_enter) is False  # noqa: SLF001 - 交给输入框换行
    assert page._input.toPlainText() == "测试"  # noqa: SLF001 - 没被发出去

    plain_enter = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return,
                            Qt.KeyboardModifier.NoModifier)
    assert page.eventFilter(page._input, plain_enter) is True  # noqa: SLF001 - 已消费
    _wait_worker(page)
    assert page._input.toPlainText() == ""  # noqa: SLF001 - 已发送并清空


def test_tool_strip_collapsed_by_default() -> None:
    """工具调用默认折叠成一行，点展开才看细节。"""
    from ui.widgets.chat_bubbles import ToolStrip

    strip = ToolStrip("query_task_sheets", '{"keyword": "JX2608"}')
    assert not strip._detail.isVisible()   # noqa: SLF001
    assert strip._toggle.text() == "展开"  # noqa: SLF001
    assert "查任务单" in strip._title.text()   # noqa: SLF001 - 工具名说人话

    strip._on_toggle()  # noqa: SLF001
    assert strip._toggle.text() == "收起"  # noqa: SLF001

    strip.set_result("找到 3 张")
    assert "已完成" in strip._status.text()  # noqa: SLF001


def test_streaming_cursor_shows_and_clears() -> None:
    from ui.widgets.chat_bubbles import MessageBlock

    block = MessageBlock("assistant", "")
    block.set_streaming(True)
    block.append_text("正在说")
    assert block._body.text().endswith("▌")  # noqa: SLF001
    assert block.text() == "正在说"           # 光标不进正文
    block.set_streaming(False)
    assert block._body.text() == "正在说"     # noqa: SLF001


def test_input_autosizes(tmp_path) -> None:
    """输入框随内容长高，有上限。"""
    page, _ = _make_page(tmp_path, "autosize.db")
    start = page._input.height()  # noqa: SLF001
    page._input.setPlainText("\n".join(f"第{i}行" for i in range(12)))  # noqa: SLF001
    _app.processEvents()
    grown = page._input.height()  # noqa: SLF001
    assert grown > start
    assert grown <= 168     # _INPUT_MAX_H


def test_confirm_card_shows_raw_arguments() -> None:
    """确认卡必须原值回显参数（铁律 2 的 UI 落点）。"""
    from ui.widgets.chat_bubbles import ConfirmCard

    args = '{\n "title": "客户带料处理",\n "body": "去掉切割工序"\n}'
    card = ConfirmCard("kb_add", "往记录库添加条目", args)
    texts = [w.text() for w in card.findChildren(type(card._state))]  # noqa: SLF001
    joined = "\n".join(texts)
    assert "客户带料处理" in joined
    assert "去掉切割工序" in joined
    assert "需要你确认" in joined


def test_usage_hints_live_in_tooltips_not_in_labels(tmp_path) -> None:
    """2026-09-25 P10 用户拍板「备注式的叙述全砍」：「Enter 发送，Shift+Enter 换行」进输入框的
    tooltip、「右键对话可重命名或删除」进会话列表的 tooltip；输入框下面那一行只写动作的结果。"""
    from PySide6.QtWidgets import QLabel

    page, _ = _make_page(tmp_path, "tips.db")
    assert page._hint.text() == ""                                  # noqa: SLF001
    assert "Enter 发送" in page._input.toolTip()                     # noqa: SLF001
    assert "重命名" in page._session_list.toolTip()                  # noqa: SLF001
    texts = [w.text() for w in page.findChildren(QLabel)]
    assert not any("Enter 发送" in t or "右键对话可重命名" in t for t in texts), texts
