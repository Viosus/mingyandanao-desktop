"""订单助手卡的高度与对话页那根上下可拖的分隔条（2026-12-12 用户第 7 条：「订单助手卡太小，有时滚不动」，离屏）。

锁：
1. 卡不再定死最高：`content_height` 按眼前这么宽折了行算，一题十几个选项时比原先那个 420 的上限高；
2. 对话页 400×700：消息列与卡之间一根分隔条（`chatAssistSplit`），卡这一格至少 min(内容, 几成 × 这一块)，
   消息列至少 `messages_min_px`；内容装不下时卡里面滚得动（滚动条的最大值 > 0）；
3. 同一单重摆（样子变了）卡里面滚到哪儿照留，换成别的单回到顶上；样子一个字没变就什么都不拆；
4. 人拖了分隔条记进 ui.yaml `chat.assist_share`，程序 `setSizes` 不写；收起时这一格只剩收起那一行；
5. 代码缺省与模板 `config/ui.example.yaml` 那三格同值；
6. 主窗口 1366×768 开着右半边 AI 栏：卡与消息列都看得见（量的数印在失败信息里）。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.order_assist import flow as F  # noqa: E402
from bll.order_assist.card import Card  # noqa: E402
from bll.widgets import chat_text  # noqa: E402
from bll.widgets import theme as T  # noqa: E402
from ui.widgets.order_assist_card import OrderAssistCard  # noqa: E402
from tests.every_row import every_row

_app = QApplication.instance() or QApplication([])


def _spin(n: int = 6) -> None:
    for _ in range(n):
        _app.processEvents()


def _question(n: int = 12, qid: str = "q1") -> F.Question:
    opts = [F.Option(key=f"o{i}", label=f"第 {i} 种说法：精磨四边，倒角 {i} 毫米，安全角",
                     note=f"出处：下单资料第 {i} 页") for i in range(1, n + 1)]
    return F.Question(qid=qid, step=F.STEPS[0][0], title="磨边要怎么做？", head="几份资料写得不一样",
                      item_key="grind", options=opts, other=True)


def _card(order_id: int = 7, head: str = "冠鲁 · 米兰之窗 · JX260814015") -> Card:
    return Card(order_id=order_id, head=head, step=0, state_line="缺 3 项", opening="",
                attention=True)


def _view(q=None, skipped: int = 0) -> F.View:
    return F.View(in_flow=True, question=q, left=3, skipped=skipped)


@pytest.fixture
def chat(monkeypatch):
    from activity.chat_activity import ChatActivity

    page = ChatActivity()
    page.resize(400, 700)
    page.show()
    _spin()
    yield page
    page.hide()
    page.deleteLater()
    _spin(2)


def test_the_card_has_no_fixed_cap_and_measures_folded_rows():
    card = OrderAssistCard()
    card.resize(320, 400)
    card.show_card(_card(), _view(_question(12)))
    _spin()
    full = card.content_height(320)
    assert full > T.px(420), f"一题十二个选项在 320 宽里折了行应比原先的上限高：{full}"
    low, high = card.wanted_heights(320)
    assert high == full and low < high
    card.set_folded(True)
    assert card.wanted_heights(320)[0] == card.wanted_heights(320)[1] == card.head_height()
    card.deleteLater()


def test_the_chat_page_splits_messages_and_card(chat):
    split = chat._assist_split                                     # noqa: SLF001
    assert split.objectName() == "chatAssistSplit"
    assert split.widget(0) is chat._scroll                         # noqa: SLF001
    card = chat.order_card
    assert split._row.isHidden(), "没开文件夹时那一格藏着"           # noqa: SLF001
    card.show_card(_card(), _view(_question(12)))
    _spin(10)
    row = split._row                                               # noqa: SLF001
    assert not row.isHidden()
    sizes = split.sizes()
    area = sum(sizes)
    layout = chat_text.assist_layout()
    low, high = card.wanted_heights()
    m = row.layout().contentsMargins()
    want = min(high + m.top() + m.bottom(), int(layout["assist_share"] * area))
    assert sizes[1] >= want - 2, f"卡这一格 {sizes[1]}，应不少于 {want}（这一块 {area}）"
    assert sizes[0] >= T.px(int(layout["messages_min_px"])), f"消息列只剩 {sizes[0]}"
    vbar = card._scroll.verticalScrollBar()                        # noqa: SLF001
    assert vbar.maximum() > 0, "内容装不下时卡里面滚得动"
    print("400×700：消息列 / 卡", sizes, "内容要", high, "滚动最大", vbar.maximum(),
          "视口", card._scroll.viewport().height(), "卡", card.height(), "body", card._body.height(),
          "fold", card._fold.height(), card._fold.isVisible(), card._scroll.isVisible())
    card.show_card(None)
    _spin()
    assert row.isHidden() and split.sizes()[0] == sum(split.sizes()), "卡藏起来消息列占满"


def test_scroll_position_survives_a_same_order_rebuild(chat):
    card = chat.order_card
    card.show_card(_card(), _view(_question(12)))
    _spin(10)
    vbar = card._scroll.verticalScrollBar()                        # noqa: SLF001
    assert vbar.maximum() > 40
    vbar.setValue(40)
    body_rows = card._body_v.count()                               # noqa: SLF001
    card.show_card(_card(), _view(_question(12)))                  # 一个字没变：什么都不拆
    _spin(4)
    assert vbar.value() == 40 and card._body_v.count() == body_rows  # noqa: SLF001
    card.show_card(_card(head="冠鲁 · 米兰之窗 · JX260814015 · 改过"), _view(_question(12)))
    _spin(10)
    assert vbar.value() == 40, "同一单换了样子：滚到哪儿照留"
    card.show_card(_card(order_id=8, head="别的单"), _view(_question(12, qid="q9")))
    _spin(10)
    assert vbar.value() == 0, "换成别的单回到顶上"


def test_a_drag_is_remembered_and_set_sizes_writes_nothing(chat, monkeypatch):
    import bll.config as cfg

    written = []
    monkeypatch.setattr(cfg, "update_ui_config", lambda **patch: written.append(patch) or {})
    card = chat.order_card
    split = chat._assist_split                                     # noqa: SLF001
    card.show_card(_card(), _view(_question(12)))
    _spin(10)
    assert written == [], "程序自己摆（setSizes）不写盘"
    area = sum(split.sizes())
    split.moveSplitter(int(area * 0.6), 1)
    split.splitterMoved.emit(int(area * 0.6), 1)
    split._save_timer.timeout.emit()                               # noqa: SLF001 - 不等那半秒
    assert written and "assist_share" in written[-1]["chat"]
    saved = written[-1]["chat"]["assist_share"]
    lo, hi = chat_text.ASSIST_LAYOUT_LIMITS["assist_share"]
    assert lo <= saved <= hi


def test_folded_card_takes_only_the_fold_bar(chat):
    card = chat.order_card
    split = chat._assist_split                                     # noqa: SLF001
    card.show_card(_card(), _view(_question(12)))
    _spin(10)
    card.set_folded(True)
    _spin(10)
    m = split._row.layout().contentsMargins()                      # noqa: SLF001
    assert split.sizes()[1] <= card.head_height() + m.top() + m.bottom() + 2


def test_the_code_default_and_the_template_agree():
    from tests.probes_shell import load_ui_template

    chat = load_ui_template().get("chat") or {}
    for key, value in chat_text.ASSIST_LAYOUT_DEFAULT.items():
        assert chat.get(key) == value, f"ui.example.yaml 的 chat.{key} 与代码缺省不一样"


@every_row(("raw", "want"), [
    ({"assist_share": 0.4}, 0.4),
    ({"assist_share": "很多"}, 0.55),
    ({"assist_share": 3}, 0.85),
    ({"assist_share": True}, 0.55),
])
def test_assist_share_is_read_defensively(monkeypatch, raw, want):
    import bll.config as cfg

    monkeypatch.setattr(cfg, "load_ui_config", lambda: {"chat": raw})
    assert chat_text.assist_layout()["assist_share"] == pytest.approx(want)


def test_main_window_at_1366x768_shows_both(monkeypatch):
    from activity.main_window import MainWindow

    win = MainWindow()
    try:
        win.resize(1366, 768)
        win.show()
        _spin(6)
        win.open_ai_panel(focus=False)
        _spin(6)
        chat = win._chat                                           # noqa: SLF001
        chat.order_card.show_card(_card(), _view(_question(12)))
        _spin(12)
        split = chat._assist_split                                 # noqa: SLF001
        sizes = split.sizes()
        assert win.is_chat_open() and not split._row.isHidden()     # noqa: SLF001
        assert sizes[1] >= T.px(160), f"1366×768 开着 AI 栏，卡这一格只有 {sizes}"
        assert sizes[0] >= T.px(120), f"消息列只剩 {sizes}"
        print("1366×768 AI 栏：消息列 / 卡", sizes, "卡宽", chat.order_card.width())
    finally:
        win.close()
        win.deleteLater()
        _spin(2)


# ======================================================================= 2026-12-13 看得见的分隔条、占满整个 AI 栏
#
# 用户：「显示的窗口太小，需要能沾满整个ai会话框，且调整大小的方法要更清晰可见，比如在边框上加一个双向箭头按键负责调整大小。」

def assist_full(split) -> bool:
    from tests.probes_shell import assist_full as probe

    return probe(split)


def _grip(chat):
    split = chat._assist_split                                     # noqa: SLF001
    grip = split.grip()
    assert grip is not None and grip.objectName() == "assistGrip"
    return split, grip


def _click_grip_button(grip) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    QTest.mouseClick(grip, Qt.MouseButton.LeftButton, pos=grip.button_rect().center().toPoint())
    _spin(6)


def test_the_grip_is_a_visible_bar_with_a_double_arrow_button(chat):
    from ui.widgets.assist_split import GRIP_NAME

    chat.order_card.show_card(_card(), _view(_question(3)))
    _spin(10)
    split, grip = _grip(chat)
    assert grip.height() >= T.px(16), f"那根条只有 {grip.height()} 像素高"
    assert grip.accessibleName() == GRIP_NAME and grip.toolTip() == GRIP_NAME
    rect = grip.button_rect()
    assert rect.width() >= T.px(14) and abs(rect.center().x() - grip.width() / 2) <= 1, "圆钮在正中"
    img = grip.grab().toImage()
    cx, cy = int(rect.center().x()), int(rect.center().y())
    assert img.pixelColor(cx, cy) != img.pixelColor(2, 1), "圆钮里画着东西"


def test_clicking_the_button_fills_the_whole_panel_and_again_restores(chat, monkeypatch):
    import bll.config as cfg

    written = []
    monkeypatch.setattr(cfg, "update_ui_config", lambda **patch: written.append(patch) or {})
    card = chat.order_card
    card.show_card(_card(), _view(_question(3)))                  # 内容不多：原先最高只到内容那么高
    _spin(10)
    split, grip = _grip(chat)
    before = split.sizes()
    assert before[0] > 0
    _click_grip_button(grip)
    sizes = split.sizes()
    assert assist_full(split) and sizes[0] == 0 and sizes[1] == sum(before), f"占满：{sizes}"
    assert grip.full() and written[-1] == {"chat": {"assist_full": True}}
    assert card.height() > card.content_height() - 2, "内容少也照样占满（下面空着）"
    chat.resize(400, 800)                                          # 这一块变大：照样占满
    _spin(8)
    assert split.sizes()[0] == 0
    _click_grip_button(grip)
    sizes = split.sizes()
    assert not assist_full(split) and sizes[0] >= T.px(int(chat_text.assist_layout()["messages_min_px"]))
    assert written[-1] == {"chat": {"assist_full": False}}


def test_dragging_to_the_top_fills_and_dragging_down_remembers_the_share(chat, monkeypatch):
    import bll.config as cfg

    written = []
    monkeypatch.setattr(cfg, "update_ui_config", lambda **patch: written.append(patch) or {})
    chat.order_card.show_card(_card(), _view(_question(3)))
    _spin(10)
    split, _grip_ = _grip(chat)
    split.moveSplitter(0, 1)
    split.splitterMoved.emit(0, 1)
    assert split.sizes()[0] == 0 and assist_full(split), "拖到顶就是占满"
    assert {"chat": {"assist_full": True}} in written
    area = sum(split.sizes())
    split.moveSplitter(int(area * 0.5), 1)
    split.splitterMoved.emit(int(area * 0.5), 1)
    assert not assist_full(split) and {"chat": {"assist_full": False}} in written
    split._save_timer.timeout.emit()                               # noqa: SLF001
    assert "assist_share" in written[-1]["chat"]


def test_double_clicking_the_bar_toggles_and_a_folded_card_does_not_fill(chat, monkeypatch):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    import bll.config as cfg

    monkeypatch.setattr(cfg, "update_ui_config", lambda **patch: {})
    card = chat.order_card
    card.show_card(_card(), _view(_question(3)))
    _spin(10)
    split, grip = _grip(chat)
    QTest.mouseDClick(grip, Qt.MouseButton.LeftButton, pos=QPoint(T.px(10), grip.height() // 2))
    _spin(6)
    assert assist_full(split) and split.sizes()[0] == 0
    card.set_folded(True)
    _spin(10)
    m = split._row.layout().contentsMargins()                      # noqa: SLF001
    assert split.sizes()[1] <= card.head_height() + m.top() + m.bottom() + 2, "收着的卡不跟着占满"
    card.set_folded(False)
    _spin(10)
    assert split.sizes()[0] == 0, "展开了还是占满"


def test_assist_full_is_read_only_from_a_real_true(monkeypatch):
    import bll.config as cfg
    from tests.probes_shell import load_ui_template

    assert (load_ui_template().get("chat") or {}).get("assist_full") is chat_text.ASSIST_FULL_DEFAULT is False
    for raw, want in (({"assist_full": True}, True), ({"assist_full": "yes"}, False), ({"assist_full": 1}, False),
                      ({}, False)):
        monkeypatch.setattr(cfg, "load_ui_config", lambda raw=raw: {"chat": raw})
        assert chat_text.assist_layout()["assist_full"] is want, raw
