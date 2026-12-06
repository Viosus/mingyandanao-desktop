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


def test_empty_session_keeps_the_greeting_and_the_chips_only() -> None:
    """2026-09-28 铁律 12：空对话留问候与示例问题（示例问题是按钮，点了就发）；
    chip 的悬停「点一下就问这一句」与底下那句「查库里的数据我一定先调工具……」都删了。"""
    from PySide6.QtWidgets import QLabel

    from ui.widgets.chat_bubbles import EXAMPLE_QUESTIONS, EmptyHint

    hint = EmptyHint()
    labels = [w.text() for w in hint.findChildren(QLabel) if w.text()]
    assert labels == ["你好，来和明言AI聊聊"], labels
    assert [c.full_text() for c in hint.chips] == list(EXAMPLE_QUESTIONS)
    assert all(c.toolTip() == "" for c in hint.chips)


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
    # 标题就是那一问（2026-10-15：「需要你确认：X」的口吻删了，不留提醒）
    assert "确认" in joined and "需要你确认" not in joined


def test_no_usage_hints_anywhere(tmp_path) -> None:
    """2026-09-25 P10 先把「Enter 发送，Shift+Enter 换行」「右键对话可重命名或删除」挪进 tooltip，
    2026-09-28 铁律 12（界面上不写提示）连 tooltip 一起删：标签、悬停、占位里都不许再有。
    输入框下面那一行平时是空的，只写动作的结果。图标键的悬停就是名字本身。"""
    from PySide6.QtWidgets import QLabel

    page, _ = _make_page(tmp_path, "tips.db")
    assert page._hint.text() == ""                                  # noqa: SLF001
    assert page._input.toolTip() == ""                              # noqa: SLF001
    assert page._input.placeholderText() == ""                      # noqa: SLF001
    assert page._session_list.toolTip() == ""                       # noqa: SLF001
    assert page._mode_btn.toolTip() == "" and page._mode_btn.text() == "模式切换"  # noqa: SLF001
    texts = [w.text() for w in page.findChildren(QLabel)]
    assert not any("Enter 发送" in t or "右键对话可重命名" in t for t in texts), texts
    for btn, name in ((page._send_btn, "发送"), (page._stop_btn, "停止"),   # noqa: SLF001
                      (page._file_btn, "文件"), (page._panel_btn, "功能栏")):  # noqa: SLF001
        assert btn.toolTip() == name == btn.accessibleName(), (btn.toolTip(), name)
    # 功能栏那颗勾不勾跟着功能栏走，悬停不跟着换一句说明
    page._side_panel.set_pinned(True)                               # noqa: SLF001
    page._sync_panel_btn()                                          # noqa: SLF001
    assert page._panel_btn.isChecked() and page._panel_btn.toolTip() == "功能栏"  # noqa: SLF001


_PRICE_BRIEF = {
    "title": "改价", "said": "把流动价格表里「8mm-12mm超白 金晶」的价从 1700 改成 1760 元/吨，2026-12-20 起生效。",
    "rows": [{"name": "哪一行", "value": "8mm-12mm超白 金晶"}, {"name": "现在的价", "value": "1700 元/吨"},
             {"name": "改成", "value": "1760 元/吨"}, {"name": "生效日期", "value": "2026-12-20"},
             {"name": "备注", "value": "12 月调价通知，这一格故意写长一些看它在窄的卡片上怎么折行、折成几行"}],
    "lines": [], "unit": "处", "more": 0}
_PRICE_ARGS = '{\n "changes": [\n  {\n   "rule_id": 311,\n   "amount": 1760\n  }\n ],\n "note": "12 月调价通知"\n}'


def _by_class(widget, name: str) -> list:
    from PySide6.QtWidgets import QLabel

    return [w for w in widget.findChildren(QLabel) if w.property("class") == name]


def _key(widget, text: str):
    from PySide6.QtWidgets import QPushButton

    return next(b for b in widget.findChildren(QPushButton) if b.text() == text)


def test_confirm_card_does_not_show_the_tool_description(tmp_path) -> None:
    """写操作确认卡上不摆工具说明——那段是写给模型的（2026-09-28 铁律 12：送给模型的字不许再写到页面上）。
    2026-12-06 起卡上摆的是程序拼的那一句与逐项「中文名  值」；参数原值一字不差（铁律 2），收在
    「展开原始参数」后面、点了才露出来。"""
    from PySide6.QtWidgets import QLabel

    from ui.widgets.chat_bubbles import ConfirmCard

    page, _ = _make_page(tmp_path, "card.db")
    page._on_confirm_required({                                      # noqa: SLF001
        "name": "excel_set_cells", "title": "改 Excel 单元格",
        "brief": {"title": "改 Excel 单元格", "said": "改《26.8.13山东冠鲁料单.xls》工作表「Sheet1」的 1 格。",
                  "rows": [{"name": "哪份表", "value": "《26.8.13山东冠鲁料单.xls》"}],
                  "lines": ["B2：「1」改成「2」"], "unit": "格", "more": 0},
        "description": "按单元格改一份 Excel（只写）。改完回传云端。\n动的是：26.8.13山东冠鲁料单.xls",
        "arguments": '{"file_id": 37}'})
    card = page.findChildren(ConfirmCard)[-1]
    joined = "\n".join(w.text() for w in card.findChildren(QLabel) if w.text())
    assert "改完回传云端" not in joined and "只写" not in joined and "动的是：" not in joined
    assert [w.text() for w in _by_class(card, "confirmTitle")] == ["确认改 Excel 单元格？"]
    said = _by_class(card, "confirmSaid")
    assert [w.text() for w in said] == ["改《26.8.13山东冠鲁料单.xls》工作表「Sheet1」的 1 格。"]
    assert not said[0].isHidden()
    assert [w.text() for w in _by_class(card, "briefRowValue")] == ["《26.8.13山东冠鲁料单.xls》"]
    assert [w.text() for w in _by_class(card, "briefLines")] == ["B2：「1」改成「2」"]
    assert "将写入的内容" not in joined
    raw = _by_class(card, "confirmArgs")
    assert len(raw) == 1 and raw[0].text() == '{"file_id": 37}', "参数原值一字不差"
    assert raw[0].isHidden(), "原始参数建好但藏着"
    key = _key(card, "展开原始参数")
    key.click()
    assert not raw[0].isHidden() and key.text() == "收起原始参数"
    key.click()
    assert raw[0].isHidden() and key.text() == "展开原始参数"


def test_a_card_without_a_brief_still_says_each_argument_by_name(tmp_path) -> None:
    """对话服务没交那一句的（老的挂起卡）：按参数现算逐项「中文名  值」，那块 JSON 照样收着。"""
    from ui.widgets.chat_bubbles import ConfirmCard

    page, _ = _make_page(tmp_path, "card_plain.db")
    args = '{"order_no": "JX260801004", "field": "delivery_date", "value": "2026-12-20"}'
    page._on_confirm_required({"name": "update_order_field", "description": "改订单上的一格（只写）。", "arguments": args})  # noqa: SLF001
    card = page.findChildren(ConfirmCard)[-1]
    assert [w.text() for w in _by_class(card, "confirmTitle")] == ["确认改订单字段？"]
    assert not _by_class(card, "confirmDesc") and not _by_class(card, "confirmSaid"), "工具说明不上卡；没有那一句就不摆那一行"
    names = [w.text() for w in _by_class(card, "briefRowName")]
    assert names and not {"order_no", "field", "value"} & set(names), "参数按中文名逐项摆"
    assert [w.text() for w in _by_class(card, "briefRowValue")] == ["JX260801004", "交货日期", "2026-12-20"]
    raw = _by_class(card, "confirmArgs")
    assert len(raw) == 1 and raw[0].isHidden() and raw[0].text() == args


def test_many_lines_show_eight_first_and_page_in_the_rest() -> None:
    """逐件那几行先摆 8 条，其余点一次「另有 N 格」补一块（一块一个标签），补完那颗键收起来。"""
    from PySide6.QtWidgets import QPushButton

    from ui.widgets.chat_bubbles import ConfirmCard

    cells = [f"D{i}：「{1300 + i}」改成「{1350 + i}」" for i in range(5, 85)]
    card = ConfirmCard("excel_set_cells", "", '{"file_id": 37}', brief={
        "title": "改 Excel 单元格", "said": "改《料单.xlsx》工作表「Sheet1」的 80 格。", "rows": [], "lines": cells,
        "unit": "格", "more": 0})
    blocks = _by_class(card, "briefLines")
    assert len(blocks) == 1 and blocks[0].text().splitlines() == cells[:8]
    key = _key(card, "另有 72 格")
    key.click()
    blocks = _by_class(card, "briefLines")
    assert len(blocks) == 2 and blocks[1].text().splitlines() == cells[8:], "一块一个标签，不是一格一个控件"
    assert key.isHidden()
    assert len(card.findChildren(QPushButton)) <= 5


def test_many_item_card_says_one_sentence_per_item() -> None:
    """多项卡：每一项一个不带字的勾 + 那一句 + 逐项行（能收起）+ 各自的原始参数；勾选与跳过的口径不变。"""
    from PySide6.QtWidgets import QCheckBox

    from ui.widgets.chat_bubbles import ConfirmCard

    todo = {"title": "删除待办", "said": "删除待办「周六回电话」。", "rows": [], "lines": [], "unit": "项", "more": 0}
    card = ConfirmCard("cost_price_update", "", "{}", items=[
        {"call_id": "c1", "name": "cost_price_update", "title": "改价", "brief": _PRICE_BRIEF, "arguments": _PRICE_ARGS},
        {"call_id": "c2", "name": "todo_delete", "title": "删除待办", "brief": todo, "arguments": '{"keys": ["manual:7"]}'},
    ])
    boxes = card.findChildren(QCheckBox)
    assert len(boxes) == 2 and all(b.isChecked() and b.text() == "" for b in boxes)
    assert [b.accessibleName() for b in boxes] == ["改价", "删除待办"]
    assert [w.text() for w in _by_class(card, "confirmTitle")] == ["确认这 2 项？"]
    assert [w.text() for w in _by_class(card, "confirmSaid")] == [_PRICE_BRIEF["said"], todo["said"]]
    raw = _by_class(card, "confirmArgs")
    assert [w.text() for w in raw] == [_PRICE_ARGS, '{"keys": ["manual:7"]}'] and all(w.isHidden() for w in raw)
    values = _by_class(card, "briefRowValue")
    assert len(values) == 5
    fold = _key(card, "收起明细")
    fold.click()
    assert fold.text() == "展开明细" and all(not v.isVisibleTo(card) for v in values)
    boxes[1].setChecked(False)
    assert card.skipped() == ["c2"]
    boxes[0].setChecked(False)
    assert not card._ok.isEnabled()                   # noqa: SLF001
    boxes[0].setChecked(True)
    assert card._ok.isEnabled()                       # noqa: SLF001
    assert card.mark_done("已改 1 处。", "cost_price_update") is False
    assert card.mark_done("已取消。", "todo_delete") is True


def test_a_writing_tool_strip_says_what_it_does_while_still_running() -> None:
    """工具条：写操作的那一句建的时候就摆在名字下面（「进行中」也看得见），结果句在它下面；
    「展开」里的东西第一次点开才建（重开长对话要建几百条工具条）。"""
    from ui.widgets.chat_bubbles import BriefBlock, ToolStrip

    brief = {"title": "记一条待办", "said": "记一条待办「催款」，到 2099-01-02 09:30 提醒。",
             "rows": [{"name": "内容", "value": "催款"}, {"name": "提醒时间", "value": "2099-01-02 09:30"}],
             "lines": [], "unit": "项", "more": 0}
    args = '{"title": "催款", "remind_at": "2099-01-02 09:30"}'
    strip = ToolStrip("todo_add", args, wrote=True, brief=brief, title="记一条待办")
    assert strip._title.text() == "记一条待办"                      # noqa: SLF001
    assert "进行中" in strip._status.text()                         # noqa: SLF001
    assert strip._said.text() == brief["said"] and not strip._said.isHidden()   # noqa: SLF001
    assert strip._summary.isHidden()                                # noqa: SLF001
    assert not strip.findChildren(BriefBlock) and not _by_class(strip, "toolBody"), "没点开之前不建展开里的东西"

    strip.set_result("已记下待办「催款」。")
    assert not strip._summary.isHidden() and strip._summary.text() == "已记下待办「催款」。"   # noqa: SLF001
    assert not strip.findChildren(BriefBlock)

    strip._on_toggle()                                              # noqa: SLF001
    assert len(strip.findChildren(BriefBlock)) == 1
    assert [w.text() for w in _by_class(strip, "briefRowValue")] == ["催款", "2099-01-02 09:30"]
    raw = next(w for w in _by_class(strip, "toolBody") if w.text() == args)
    assert raw.isHidden(), "原始参数再收一层"
    _key(strip, "展开原始参数").click()
    assert not raw.isHidden()
    assert any(w.text() == "已记下待办「催款」。" for w in _by_class(strip, "toolBody"))
    strip._on_toggle()                                              # noqa: SLF001
    strip._on_toggle()                                              # noqa: SLF001
    assert len(strip.findChildren(BriefBlock)) == 1, "再点开不重建"


def test_a_reading_tool_strip_has_no_sentence_and_keeps_its_json_behind_the_key() -> None:
    """只读工具：没有那一句；展开里按参数现算逐项「中文名  值」，那块 JSON 同样收在「展开原始参数」后面、照旧截长。"""
    from ui.widgets.chat_bubbles import ToolStrip

    long_args = '{"keyword": "' + "长" * 900 + '"}'
    strip = ToolStrip("query_task_sheets", long_args)
    assert strip._said.isHidden() and strip._said.text() == ""      # noqa: SLF001
    strip.set_result("找到 3 张")
    assert strip._summary.isHidden(), "只读的结果照旧在展开里"       # noqa: SLF001
    strip._on_toggle()                                              # noqa: SLF001
    assert _by_class(strip, "briefRowValue"), "参数按中文名逐项摆"
    raw = [w for w in _by_class(strip, "toolBody") if w.text().startswith("{")]
    assert len(raw) == 1 and raw[0].isHidden() and raw[0].text().endswith("…（已截断）")
    assert len(raw[0].text()) < len(long_args)


def test_a_reopened_turn_shows_the_archived_sentence_and_result(tmp_path) -> None:
    """重开对话：存档里带着那一句的工具条摆那一句与结果；老记录（没有这一格）照旧只有名字。"""
    import json

    from ui.widgets.chat_bubbles import ToolStrip

    page, _ = _make_page(tmp_path, "reopen.db")
    brief = {"title": "删除待办", "said": "删除待办「周六回电话」。", "rows": [], "lines": [], "unit": "项"}
    turn = {"role": "assistant", "content": "删好了。", "tool_calls_json": json.dumps([
        {"name": "todo_delete", "arguments": '{"keys": ["manual:7"]}', "result": "已删除 1 条。", "brief": brief},
        {"name": "query_task_sheets", "arguments": '{"keyword": "JX"}', "result": "{}"},
    ], ensure_ascii=False)}
    strips = [w for w in page._turn_widgets(turn) if isinstance(w, ToolStrip)]   # noqa: SLF001
    assert len(strips) == 2
    assert strips[0]._title.text() == "删除待办"                                  # noqa: SLF001
    assert strips[0]._said.text() == "删除待办「周六回电话」。" and not strips[0]._said.isHidden()   # noqa: SLF001
    assert strips[0]._summary.text() == "已删除 1 条。" and not strips[0]._summary.isHidden()       # noqa: SLF001
    assert strips[1]._said.isHidden() and strips[1]._summary.isHidden()           # noqa: SLF001


def test_the_card_is_exactly_as_tall_as_its_rows_at_any_width() -> None:
    """不同宽度下卡片的高度等于里面各行真实高度之和（两列里折行的值不许把卡撑出一截空白，也不许被裁掉）。"""
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from ui.styles.loader import load_app_stylesheet
    from ui.widgets.chat_bubbles import ConfirmCard

    sheet = load_app_stylesheet()            # 套真样式表量（只套在这一块上，不动整个应用）
    heights = {}
    for width in (320, 480, 760):
        host = QWidget()
        host.setStyleSheet(sheet)
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, 0, 0)
        card = ConfirmCard("cost_price_update", "", _PRICE_ARGS, brief=_PRICE_BRIEF, title="改价")
        lay.addWidget(card)
        lay.addStretch()
        host.resize(width, 2000)
        host.show()
        for _ in range(4):
            _app.processEvents()
        inner = card.layout()
        margins = inner.contentsMargins()
        parts = [inner.itemAt(i) for i in range(inner.count())]
        shown = [it for it in parts if it.widget() is None or not it.widget().isHidden()]
        total = (margins.top() + margins.bottom() + sum(it.geometry().height() for it in shown)
                 + inner.spacing() * (len(shown) - 1))
        assert abs(card.height() - total) <= 2, (width, card.height(), total)
        values = _by_class(card, "briefRowValue")
        for v in values:
            assert v.height() == v.heightForWidth(v.width()), (width, v.text(), v.height(), v.heightForWidth(v.width()))
        said = _by_class(card, "confirmSaid")[0]
        assert said.height() == said.heightForWidth(said.width())
        heights[width] = card.height()
        host.close()
    assert heights[320] > heights[480] >= heights[760], heights


def test_every_ai_tool_has_a_chinese_name() -> None:
    """确认卡与工具条的标题就是 `ToolStrip._NAME_ZH` 那一格——卡上不再摆工具说明
    （2026-09-28 铁律 12）之后，缺一个中文名，人在确认一次**写操作**时就只看得见英文码
    与一串 JSON（铁律 2：参数原值回显要让人看得懂自己在确认什么；铁律 6：不摆原码）。
    复核抓到过六个写工具（create_order / set_doc_no / assign_to_order / add_chat_note /
    update_customer_info）缺名；只读的也一并要有，工具条上同样会摆出来。"""
    from bll.ai.tools import TOOLS
    from ui.widgets.chat_bubbles import ConfirmCard, ToolStrip

    names = ToolStrip._NAME_ZH                                         # noqa: SLF001
    missing = sorted(n for n in TOOLS if not names.get(n))
    assert not missing, f"这些工具在界面上只剩英文码：{missing}"
    writes = [n for n, spec in TOOLS.items() if not spec.readonly]
    assert writes, "TOOLS 里应当有写工具"

    from PySide6.QtWidgets import QLabel

    for n in writes:
        card = ConfirmCard(n, "", '{"order_id": 3}')
        title = next(w.text() for w in card.findChildren(QLabel)
                     if w.property("class") == "confirmTitle")
        assert n not in title, title


def test_done_replaces_the_bubble_with_the_sanitized_final_and_urls_open(tmp_path) -> None:
    """2026-10-12 联网查：答完之后气泡上就是净化后的 `final`（原先只在气泡空着时才换，流式答完屏上留的是
    没净化的那份），回答里的来源网址做成能点开的链接；没网址的回答仍是纯文字；用户气泡永远是纯文字。"""
    from PySide6.QtCore import Qt

    from bll.ai.sanitize import sanitize_reply
    from ui.widgets.chat_bubbles import MessageBlock

    page, _svc = _make_page(tmp_path, "links.db")
    raw = "**ASTM C1048** 是美国的热处理平板玻璃标准。来源：https://www.astm.org/c1048 。"
    page._on_chunk(raw)                                                  # noqa: SLF001
    page._flush_chunks()                                                 # noqa: SLF001
    streaming = _bubbles(page)[-1]
    assert "**" in streaming._body.text(), "流式中屏上是原样（分片阶段不净化）"   # noqa: SLF001
    final = sanitize_reply(raw)
    page._on_done(final)                                                 # noqa: SLF001
    block = _bubbles(page)[-1]
    assert block.role == "assistant" and block.text() == final
    body = block._body                                                   # noqa: SLF001
    assert body.openExternalLinks()
    assert body.textFormat() == Qt.TextFormat.RichText
    assert '<a href="https://www.astm.org/c1048">https://www.astm.org/c1048</a>' in body.text()
    assert "**" not in body.text() and "▌" not in body.text()
    assert body.textInteractionFlags() & Qt.TextInteractionFlag.LinksAccessibleByMouse
    assert body.textInteractionFlags() & Qt.TextInteractionFlag.TextSelectableByMouse

    # 没网址的回答：纯文字摆，不让 Qt 按 AutoText 猜
    page._current_block = None                                           # noqa: SLF001
    page._on_done("库里一单都没有。")                                     # noqa: SLF001
    plain = _bubbles(page)[-1]
    assert plain._body.text() == "库里一单都没有。"                        # noqa: SLF001
    assert plain._body.textFormat() == Qt.TextFormat.PlainText           # noqa: SLF001

    # 用户气泡不做链接
    user = MessageBlock("user", "看看 https://www.astm.org/c1048")
    assert user._body.text() == "看看 https://www.astm.org/c1048"         # noqa: SLF001
    assert "<a " not in user._body.text()                                 # noqa: SLF001


def test_reopened_history_links_assistant_urls_too() -> None:
    """重开会话摆回来的记录走同一个 `MessageBlock._render`，来源网址照样点得开；
    `sanitize` 留下的「字（网址）」那个全角括号要还给正文，不进链接。"""
    from activity.chat_activity import ChatActivity
    from ui.widgets.flow_label import linkify_html

    widgets = ChatActivity._turn_widgets({"role": "assistant",                 # noqa: SLF001
                                          "content": "见 ASTM（https://www.astm.org/c1048）。",
                                          "tool_calls_json": "[]"})
    body = widgets[0]._body                                                   # noqa: SLF001
    assert '<a href="https://www.astm.org/c1048">' in body.text() and body.openExternalLinks()
    assert linkify_html("a <b> https://x.y/p?q=1&r=2) 完\n下一行") == (
        'a &lt;b&gt; <a href="https://x.y/p?q=1&amp;r=2">https://x.y/p?q=1&amp;r=2</a>) 完<br>下一行')
