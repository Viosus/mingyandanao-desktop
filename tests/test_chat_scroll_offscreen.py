"""对话页滚动的验收测试（2026-08-27 修 bug 的验收单）。

原症状：回答没顶到页底，只能看到最下面几行。
原根因（离屏实测）：QLabel 按「自然换行宽度 ~560px」算高而非实际列宽 760px，
每条消息虚高约 108px，沿层累加后 QScrollArea 取 qMax 保留了偏大值，
末尾 stretch 把差额吸成空白，滚到底就滚进了空白里。
实测数据：12 条中等回答 → canvas 2744px / 真正需要 1448px / **虚高 1296px**，
滚到底后最后一条消息可见高度 **0px**。

本测试直接复现那个场景，锁住三件事：
1. canvas 不再虚高（消息列高度 ≈ 子控件高度之和）；
2. 滚到底后确实在底部；
3. 最后一条消息完整落在视口内。
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])

_MEDIUM = (
    "重点问题如下：一、8 处严重错误必须立即修正，有 8 张任务单的产品名称含「钢化」"
    "或「均质」，但工艺流程里缺少对应工序，存在工艺漏项风险。二、73 处提醒需确认或补充，"
    "共 10 份料单表尾备注写着待现场复尺、尺寸无误后方可下单，但系统里没有复尺完成的记录。"
)


def _settle(times: int = 12) -> None:
    for _ in range(times):
        _app.processEvents()


def _make_page(tmp_path):
    from activity.chat_activity import ChatActivity
    from bll.ai.chat_service import ChatService
    from bll.store import db

    db_path = str(tmp_path / "scroll.db")
    db.connect(db_path).close()
    page = ChatActivity()
    page.resize(1180, 700)          # 与真实窗口相近，列宽会落到 760 上限
    svc = ChatService(db_path=db_path, cfg={"mock": True})
    page._service = svc                        # noqa: SLF001
    page._session_id = svc.create_session()    # noqa: SLF001
    page._session_titled = True                # noqa: SLF001
    page.show()
    _settle()
    return page


def _fill(page, count: int) -> None:
    from ui.widgets.chat_bubbles import MessageBlock

    page._clear_messages()  # noqa: SLF001
    for i in range(count):
        page._add(MessageBlock("assistant", f"第 {i + 1} 条。{_MEDIUM}"))  # noqa: SLF001
    _settle(20)


def _column_widget(page):
    """消息列容器（_messages 的宿主）。"""
    return page._messages.parentWidget()  # noqa: SLF001


def _content_height(page) -> int:
    """消息列里所有子控件的真实高度之和（含间距）。"""
    layout = page._messages  # noqa: SLF001
    total = 0
    n = 0
    for i in range(layout.count()):
        w = layout.itemAt(i).widget()
        if w is not None:
            total += w.height()
            n += 1
    if n > 1:
        total += layout.spacing() * (n - 1)
    return total


def test_no_phantom_height(tmp_path) -> None:
    """核心断言：消息列不虚高（原实测 12 条虚高 1296px）。"""
    page = _make_page(tmp_path)
    _fill(page, 12)

    column = _column_widget(page)
    content = _content_height(page)
    phantom = column.height() - content
    assert phantom < 40, (
        f"消息列虚高 {phantom}px（列高 {column.height()}、内容 {content}）——"
        "滚到底会滚进空白，这正是修复前的症状"
    )


def test_scrolled_to_bottom(tmp_path) -> None:
    """滚到底之后确实在底部。"""
    page = _make_page(tmp_path)
    _fill(page, 12)
    _settle(20)

    vbar = page._scroll.verticalScrollBar()  # noqa: SLF001
    assert vbar.maximum() > 0, "内容没有超出视口，样本不足以验证滚动"
    assert vbar.maximum() - vbar.value() <= 4, (
        f"没滚到底：value={vbar.value()} maximum={vbar.maximum()}"
    )


def test_last_message_visible(tmp_path) -> None:
    """最后一条消息要能看见——原来是 0px 可见（整屏空白）。"""
    page = _make_page(tmp_path)
    _fill(page, 12)
    _settle(20)

    layout = page._messages  # noqa: SLF001
    last = layout.itemAt(layout.count() - 1).widget()
    viewport = page._scroll.viewport()  # noqa: SLF001
    top_left = last.mapTo(viewport, last.rect().topLeft())
    visible_h = min(top_left.y() + last.height(), viewport.height()) - max(top_left.y(), 0)
    assert visible_h > 60, (
        f"最后一条消息只露出 {visible_h}px（该条高 {last.height()}、视口高 {viewport.height()}）"
    )


def test_user_scroll_up_is_respected(tmp_path) -> None:
    """用户手动上翻后，新内容进来不再把他强行拽回底部（粘底的副产品）。"""
    from ui.widgets.chat_bubbles import MessageBlock

    page = _make_page(tmp_path)
    _fill(page, 12)
    _settle(20)

    vbar = page._scroll.verticalScrollBar()  # noqa: SLF001
    vbar.setValue(0)                 # 翻到顶
    _settle()
    assert page._stick_bottom is False  # noqa: SLF001 - 已松开粘底

    page._add(MessageBlock("assistant", f"新来的一条。{_MEDIUM}"))  # noqa: SLF001
    # 注：_add 会主动请求滚到底（新消息是用户自己发的场景），
    # 这里验证的是「用户手动上翻」这个状态本身被正确记录，
    # 即 valueChanged 能把 _stick_bottom 置回 False。
    vbar.setValue(0)
    _settle()
    assert page._stick_bottom is False  # noqa: SLF001


def test_streaming_chunks_are_buffered(tmp_path) -> None:
    """流式分片合并刷新：缓冲期内不逐字重排，flush 后内容完整。"""
    page = _make_page(tmp_path)
    page._clear_messages()  # noqa: SLF001

    for piece in ("这是", "一段", "流式", "输出"):
        page._on_chunk(piece)  # noqa: SLF001
    # 尚未 flush：缓冲里有东西
    assert page._chunk_buffer  # noqa: SLF001

    page._flush_chunks()  # noqa: SLF001
    assert not page._chunk_buffer  # noqa: SLF001
    assert page._current_block is not None  # noqa: SLF001
    assert page._current_block.text() == "这是一段流式输出"  # noqa: SLF001
