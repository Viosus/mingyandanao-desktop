"""长对话只先摆最后几条，「更早的对话」一批一批往上补（2026-10-04 用户拍板 D12「按推荐」）。

动机（量过的）：200 条的对话每次打开 AI 栏、换会话、拖分栏都要把整段重排一遍，开发机 0.4~0.54 秒、
普通电脑估 1~2.5 秒，随对话变长一直涨。现在打开一个对话只摆最后 `history_render_turns` 条（缺省 40，
`config/ui.example.yaml` 的 `chat.history_render_turns`，代码里同一份缺省），消息列最上面一颗
「更早的对话」，点一次往上补一批，全摆完键就收起来——**一条都不丢**。

锁的是这几件：
1. 缺省 40，代码与模板两份相等；装过的机器那份 ui.yaml 没有这一格照缺省；写坏了退回缺省、越界夹住；
   每次用时现读（改完下一次点就生效）；
2. 打开长对话：只摆最后 N 条、工具条照 tool_calls_json 重建、键露着、粘底；
3. 点「更早的对话」：上一批摆在上面（顺序不乱、工具条照样重建），一次只补 N 条，全摆完键收起；
   视口钉在人点键那一刻正看着的那条上，不跳到底、不拉回顶上；
4. 短对话没有键；记录读不出来那句照旧、没有键；换会话把上一个对话没摆的那段放掉；
5. 正在回答时重列会话（只刷新列表那条早退）不动没摆出来的那段；新的回答照旧摆在最下面；
6. 键上只有名字（铁律 12）：没有悬停、没有数字；键不在 `_messages` 里（用例按 `_messages` 数消息）；
7. 会话命名规则看的是整段记录，不是摆出来的那几条。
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
import yaml  # noqa: E402
from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])

from bll.ai import chat_service as cs  # noqa: E402
from bll.ai.chat_service import ChatService  # noqa: E402
from bll.store import db as db_mod  # noqa: E402
from bll.store.dbapi import DbUnavailable  # noqa: E402
from tests.every_row import every_row

_TEXT = "料单BL-503与BL-504在「1-玻璃单」和「4-南立面玻璃」各一行，尺寸数量单价逐字相同。"


def _settle(times: int = 12) -> None:
    for _ in range(times):
        _app.processEvents()


def _service(tmp_path) -> ChatService:
    path = str(tmp_path / "t.db")
    db_mod.connect(path).close()
    return ChatService(db_path=path, cfg={"mock": True})


def _ui(monkeypatch, chat: dict | None) -> None:
    """把 ui.yaml 换成只有这一段 chat 的（None = 整段都没有，像装过的老机器）。"""
    import bll.config as cfg

    data = {} if chat is None else {"chat": chat}
    monkeypatch.setattr(cfg, "load_ui_config", lambda: dict(data))


def _long_session(svc: ChatService, rows: int, title: str = "长对话") -> int:
    """rows 条记录；每第 5 条（i % 5 == 1，都是助手）带一个工具调用。"""
    sid = svc.create_session(title)
    for i in range(rows):
        tc = [{"name": "db_stats", "arguments": "{}", "result": f"结果{i}"}] if i % 5 == 1 else None
        svc._save_turn(sid, "user" if i % 2 == 0 else "assistant",           # noqa: SLF001
                       f"第{i}条 " + _TEXT * (i % 3 + 1), tc)
    return sid


def _page(svc: ChatService, *, show: bool = False):
    from activity.chat_activity import ChatActivity

    page = ChatActivity()
    page.resize(1000, 640)
    page._service = svc                                                   # noqa: SLF001
    if show:
        page.show()
        _settle()
    return page


def _widgets(page) -> list:
    lay = page._messages                                                  # noqa: SLF001
    return [lay.itemAt(i).widget() for i in range(lay.count())]


def _numbers(page) -> list[int]:
    """摆出来的消息块各是第几条（按正文开头的「第N条」认）。"""
    from ui.widgets.chat_bubbles import MessageBlock

    return [int(w.text().split("条")[0][1:]) for w in _widgets(page)
            if isinstance(w, MessageBlock) and w.text().startswith("第")]


def _strip_rows(page) -> list[int]:
    """每一条工具条紧跟在哪一条消息后面。"""
    from ui.widgets.chat_bubbles import MessageBlock, ToolStrip

    out, last = [], None
    for w in _widgets(page):
        if isinstance(w, MessageBlock):
            last = int(w.text().split("条")[0][1:])
        elif isinstance(w, ToolStrip):
            out.append(last)
    return out


# ---------------------------------------------------------------- 1. 配置

def test_default_is_40_in_code_and_template() -> None:
    from bll.widgets import chat_text

    template = yaml.safe_load((ROOT / "config" / "ui.example.yaml").read_text(encoding="utf-8"))
    assert chat_text.HISTORY_RENDER_DEFAULT == 40
    assert template["chat"]["history_render_turns"] == chat_text.HISTORY_RENDER_DEFAULT, "代码缺省与模板两份不一样"


@every_row("chat, expected", [
    (None, 40),                                   # 装过的老机器：整段 chat 都没有
    ({"dock_width": 420}, 40),                    # 有 chat 段、没有这一格
    ({"history_render_turns": 25}, 25),
    ({"history_render_turns": "30"}, 30),
    ({"history_render_turns": "很多"}, 40),        # 写坏了退回缺省
    ({"history_render_turns": True}, 40),         # YAML 的 yes 不是 1 条
    ({"history_render_turns": None}, 40),
    ({"history_render_turns": 0}, 1),             # 越界夹住
    ({"history_render_turns": 99999}, 1000),
])
def test_setting_reads_with_code_default(monkeypatch, chat, expected) -> None:
    from activity import chat_activity as ca

    _ui(monkeypatch, chat)
    assert ca.history_render_turns() == expected


def test_setting_survives_a_broken_config(monkeypatch) -> None:
    import bll.config as cfg
    from activity import chat_activity as ca
    from bll.widgets import chat_text

    def boom():
        raise OSError("读不出来")

    monkeypatch.setattr(cfg, "load_ui_config", boom)
    assert ca.history_render_turns() == chat_text.HISTORY_RENDER_DEFAULT
    monkeypatch.setattr(cfg, "load_ui_config", lambda: {"chat": ["不是一段"]})
    assert ca.history_render_turns() == chat_text.HISTORY_RENDER_DEFAULT


# ---------------------------------------------------------------- 2/3. 摆最后 N 条、一批批往上补

def test_long_session_shows_last_batch_and_earlier_batches_on_click(tmp_path, monkeypatch) -> None:
    _ui(monkeypatch, None)
    svc = _service(tmp_path)
    sid = _long_session(svc, 100)
    page = _page(svc)
    page._reload_sessions(select_id=sid)                                  # noqa: SLF001
    btn = page._earlier_btn                                               # noqa: SLF001

    assert _numbers(page) == list(range(60, 100)), "打开长对话该只摆最后 40 条"
    assert _strip_rows(page) == [i for i in range(60, 100) if i % 5 == 1], "工具条没按记录重建"
    assert not btn.isHidden()
    assert btn not in _widgets(page), "键不该在 _messages 里（用例按它数消息）"
    assert page._session_titled is True                                   # noqa: SLF001

    btn.click()
    assert _numbers(page) == list(range(20, 100)), "第一次只该往上补 40 条，而且摆在上面"
    assert _strip_rows(page) == [i for i in range(20, 100) if i % 5 == 1], "后补的那批工具条没重建"
    assert not btn.isHidden()

    btn.click()
    assert _numbers(page) == list(range(0, 100)), "一条都不能丢"
    assert _strip_rows(page) == [i for i in range(0, 100) if i % 5 == 1]
    assert btn.isHidden(), "全摆完了键该收起来"
    assert page._older_turns == []                                        # noqa: SLF001

    btn.click()                                                           # 藏着时再点（信号排队）也不出事
    assert _numbers(page) == list(range(0, 100))


def test_batch_size_is_read_fresh_on_each_click(tmp_path, monkeypatch) -> None:
    _ui(monkeypatch, {"history_render_turns": 10})
    svc = _service(tmp_path)
    sid = _long_session(svc, 35)
    page = _page(svc)
    page._reload_sessions(select_id=sid)                                  # noqa: SLF001
    assert _numbers(page) == list(range(25, 35))
    _ui(monkeypatch, {"history_render_turns": 20})                       # 改完下一次点就生效
    page._earlier_btn.click()                                             # noqa: SLF001
    assert _numbers(page) == list(range(5, 35))
    page._earlier_btn.click()                                             # noqa: SLF001
    assert _numbers(page) == list(range(0, 35))
    assert page._earlier_btn.isHidden()                                   # noqa: SLF001


def test_opening_sticks_to_bottom_and_click_keeps_the_viewport_on_the_same_turn(tmp_path, monkeypatch) -> None:
    from ui.widgets.chat_bubbles import MessageBlock

    _ui(monkeypatch, None)
    svc = _service(tmp_path)
    sid = _long_session(svc, 100)
    page = _page(svc, show=True)
    page._reload_sessions(select_id=sid)                                  # noqa: SLF001
    _settle()
    vbar = page._scroll.verticalScrollBar()                               # noqa: SLF001
    assert vbar.maximum() > 0
    assert vbar.value() == vbar.maximum(), "打开对话该粘在最底下"

    # 人往上翻到某一条中间（不在最顶上，也不在底下），然后点键
    target = next(w for w in _widgets(page) if isinstance(w, MessageBlock) and w.text().startswith("第70条"))
    vbar.setValue(page._canvas_y(target) - 30)                            # noqa: SLF001
    _settle()
    top = page._top_visible_widget()                                      # noqa: SLF001
    before = page._canvas_y(top) - vbar.value()                           # noqa: SLF001
    page._earlier_btn.click()                                             # noqa: SLF001
    _settle()
    assert _numbers(page)[0] == 20
    after = page._canvas_y(top) - vbar.value()                            # noqa: SLF001
    assert abs(after - before) <= 1, f"视口跑了：点之前那条离顶边 {before}px，点之后 {after}px"
    assert 0 < vbar.value() < vbar.maximum(), "不该跳到底，也不该拉回顶上"

    # 人自己滚一下就放开那颗钉子；之后回到底照旧粘底
    vbar.setValue(vbar.maximum())
    _settle()
    assert page._anchor is None and page._stick_bottom is True            # noqa: SLF001

    # 停在最顶上点（键就在那儿）：补完视口仍对着原先最上面那条，不停在新补的第 0 条上
    vbar.setValue(0)
    _settle()
    first_before = _widgets(page)[0]
    before = page._canvas_y(first_before) - vbar.value()                 # noqa: SLF001
    page._earlier_btn.click()                                             # noqa: SLF001
    _settle()
    assert page._earlier_btn.isHidden()                                   # noqa: SLF001
    assert abs((page._canvas_y(first_before) - vbar.value()) - before) <= 1   # noqa: SLF001
    assert vbar.value() > 0, "被拉回了顶上"
    page.close()


def test_new_reply_still_lands_at_the_bottom(tmp_path, monkeypatch) -> None:
    _ui(monkeypatch, None)
    svc = _service(tmp_path)
    sid = _long_session(svc, 60)
    page = _page(svc)
    page._reload_sessions(select_id=sid)                                  # noqa: SLF001
    page._on_chunk("新的回答")                                             # noqa: SLF001
    page._flush_chunks()                                                  # noqa: SLF001
    assert _widgets(page)[-1] is page._current_block                      # noqa: SLF001
    page._earlier_btn.click()                                             # noqa: SLF001
    assert _widgets(page)[-1] is page._current_block, "补上来的较早记录跑到正在写的回答下面去了"
    assert _numbers(page)[:2] == [0, 1]


# ---------------------------------------------------------------- 4. 短对话 / 读不出 / 换会话

def test_short_session_has_no_button(tmp_path, monkeypatch) -> None:
    _ui(monkeypatch, None)
    svc = _service(tmp_path)
    sid = _long_session(svc, 40)
    page = _page(svc)
    page._reload_sessions(select_id=sid)                                  # noqa: SLF001
    assert _numbers(page) == list(range(40))
    assert page._earlier_btn.isHidden()                                   # noqa: SLF001


def test_switching_sessions_drops_the_unrendered_part(tmp_path, monkeypatch) -> None:
    _ui(monkeypatch, None)
    svc = _service(tmp_path)
    long_id = _long_session(svc, 90, "长")
    short_id = _long_session(svc, 3, "短")
    page = _page(svc)
    page._reload_sessions(select_id=long_id)                              # noqa: SLF001
    assert page._older_turns and not page._earlier_btn.isHidden()        # noqa: SLF001
    page._open_session(short_id)                                          # noqa: SLF001
    assert _numbers(page) == [0, 1, 2]
    assert page._older_turns == [] and page._earlier_btn.isHidden()      # noqa: SLF001
    page._open_session(long_id)                                           # noqa: SLF001
    assert _numbers(page) == list(range(50, 90))
    assert not page._earlier_btn.isHidden()                               # noqa: SLF001


def test_history_read_error_still_says_so_and_has_no_button(tmp_path, monkeypatch) -> None:
    from ui.widgets.chat_bubbles import NoticeLine

    _ui(monkeypatch, None)
    svc = _service(tmp_path)
    sid = _long_session(svc, 90)
    page = _page(svc)
    page._reload_sessions(select_id=sid)                                  # noqa: SLF001
    assert not page._earlier_btn.isHidden()                               # noqa: SLF001

    def broken(conn, session_id):
        raise DbUnavailable("读到一半断了。")

    monkeypatch.setattr(cs, "_history", broken)
    page._reload_sessions(select_id=sid)                                  # noqa: SLF001
    widgets = _widgets(page)
    assert len(widgets) == 1 and isinstance(widgets[0], NoticeLine)
    assert "这个对话的记录读不出来：读到一半断了" in widgets[0].text()
    assert page._earlier_btn.isHidden() and page._older_turns == []      # noqa: SLF001


# ---------------------------------------------------------------- 5. 正在回答时

def test_relisting_while_answering_keeps_the_unrendered_part(tmp_path, monkeypatch) -> None:
    _ui(monkeypatch, None)
    svc = _service(tmp_path)
    sid = _long_session(svc, 90)
    other = svc.create_session("另一个")
    page = _page(svc)
    page._reload_sessions(select_id=sid)                                  # noqa: SLF001
    older = list(page._older_turns)                                       # noqa: SLF001
    shown = _numbers(page)
    page._worker = object()                                               # noqa: SLF001 - 假装正在回答
    try:
        svc.delete_session(other)
        page._reload_sessions()                                           # noqa: SLF001 - 只刷新列表那条早退
        assert page._older_turns == older and _numbers(page) == shown    # noqa: SLF001
        assert not page._earlier_btn.isHidden()                           # noqa: SLF001
        page._earlier_btn.click()                                         # noqa: SLF001 - 回答途中也补得出来
        assert _numbers(page) == list(range(10, 90))
    finally:
        page._worker = None                                               # noqa: SLF001


# ---------------------------------------------------------------- 6. 铁律 12

def test_button_is_only_a_name() -> None:
    from activity.chat_activity import ChatActivity

    page = ChatActivity()
    btn = page._earlier_btn                                               # noqa: SLF001
    assert btn.text() == "更早的对话"
    assert btn.toolTip() == "" and btn.statusTip() == "" and btn.whatsThis() == ""
    assert btn.isHidden(), "空页面上不该露出来"


# ---------------------------------------------------------------- 7. 复核修掉的三条（2026-10-04）

def _wait(ms: int) -> None:
    """真等一段墙上时间，事件循环一直转着（钉子在布局沉降完之后才放开，要等计时器开火）。"""
    import time

    end = time.perf_counter() + ms / 1000.0
    while time.perf_counter() < end:
        _app.processEvents()
        time.sleep(0.01)


def _strip_session(svc: ChatService, rows: int) -> int:
    """每一条助手回答后面都跟一条工具条（复核那个场景：钉住那条的正上方就是一条工具条）。"""
    sid = svc.create_session("每条都带工具")
    for i in range(rows):
        assistant = i % 2 == 1
        tc = [{"name": "db_stats", "arguments": "{}", "result": f"结果{i}"}] if assistant else None
        svc._save_turn(sid, "assistant" if assistant else "user", f"第{i}条 " + _TEXT, tc)   # noqa: SLF001
    return sid


def test_pin_lets_go_once_the_batch_has_settled(tmp_path, monkeypatch) -> None:
    """补完一批、布局沉降下来之后钉子要自己放开：人接着点上面那条工具条的「展开」，
    他点的那颗键不许被钉子拽出视口（复核 #1：原先钉子一直挂着，直到人自己滚一下）。"""
    from ui.widgets.chat_bubbles import ToolStrip

    _ui(monkeypatch, None)
    svc = _service(tmp_path)
    sid = _strip_session(svc, 100)
    page = _page(svc, show=True)
    page._reload_sessions(select_id=sid)                                  # noqa: SLF001
    _settle()
    vbar = page._scroll.verticalScrollBar()                               # noqa: SLF001
    vbar.setValue(0)
    _settle()
    page._earlier_btn.click()                                             # noqa: SLF001
    _settle()
    _wait(800)
    assert page._anchor is None, "布局早就沉降了，钉子还挂着"              # noqa: SLF001

    viewport = page._scroll.viewport()                                    # noqa: SLF001
    strip = next(w for w in _widgets(page) if isinstance(w, ToolStrip)
                 and 0 <= w._toggle.mapTo(viewport, QPoint(0, 0)).y() < viewport.height() // 2)  # noqa: SLF001
    before = strip._toggle.mapTo(viewport, QPoint(0, 0)).y()              # noqa: SLF001
    strip._toggle.click()                                                 # noqa: SLF001
    _settle()
    after = strip._toggle.mapTo(viewport, QPoint(0, 0)).y()               # noqa: SLF001
    assert after == before, f"点「展开」的那颗键从 {before}px 跑到了 {after}px"
    page.close()


def test_streaming_does_not_yank_the_view_after_earlier_click(tmp_path, monkeypatch) -> None:
    """回答还在往外冒字时点「更早的对话」：视口照样钉在点键那一刻看着的那条上，
    下一刷分片不许把人拽到底（复核 #2）；人自己翻回底下，之后的分片照旧跟到底。"""
    _ui(monkeypatch, None)
    svc = _service(tmp_path)
    sid = _long_session(svc, 120)
    page = _page(svc, show=True)
    page._reload_sessions(select_id=sid)                                  # noqa: SLF001
    page._on_chunk("正在写的回答")                                         # noqa: SLF001
    page._flush_chunks()                                                  # noqa: SLF001
    _settle()
    vbar = page._scroll.verticalScrollBar()                               # noqa: SLF001
    assert vbar.value() == vbar.maximum(), "跟着回答的时候该粘在底下"
    page._on_chunk("，接着写")                                             # noqa: SLF001
    page._flush_chunks()                                                  # noqa: SLF001
    _settle()
    assert vbar.value() == vbar.maximum(), "粘底时分片照旧跟到底"

    vbar.setValue(0)
    _settle()
    top = page._top_visible_widget()                                      # noqa: SLF001
    before = page._canvas_y(top) - vbar.value()                           # noqa: SLF001
    page._earlier_btn.click()                                             # noqa: SLF001
    for piece in ("一", "二", "三"):
        page._on_chunk(piece)                                             # noqa: SLF001
        page._flush_chunks()                                              # noqa: SLF001
        _settle()
    after = page._canvas_y(top) - vbar.value()                            # noqa: SLF001
    assert abs(after - before) <= 1, f"回答途中点了「更早的对话」，视口从 {before}px 跑到了 {after}px"
    assert vbar.value() < vbar.maximum(), "被分片拽到底了"

    _wait(800)                                                            # 钉子放开之后，人没翻回底，也不拽
    page._on_chunk("四")                                                   # noqa: SLF001
    page._flush_chunks()                                                  # noqa: SLF001
    _settle()
    assert vbar.value() < vbar.maximum(), "钉子放开以后分片又把人拽到底了"

    vbar.setValue(vbar.maximum())                                         # 人自己翻回底下
    _settle()
    page._on_chunk("五" * 400)                                             # noqa: SLF001
    page._flush_chunks()                                                  # noqa: SLF001
    _settle()
    assert vbar.value() == vbar.maximum(), "翻回底下之后分片该接着跟到底"
    page.close()


@every_row("bad", ["{not json", "null", '{"a": 1}', "[1, 2]", '"字"'])
def test_a_broken_tool_record_does_not_block_the_history(bad, monkeypatch) -> None:
    """某一条的 tool_calls_json 坏了：那一条照样摆出来、工具条换成一句说明，
    「更早的对话」照样点得动，前后的记录一条都不丢（复核 #3：原先点一下抛异常、键点不动）。"""
    from ui.widgets.chat_bubbles import NoticeLine, ToolStrip

    _ui(monkeypatch, None)
    page = _page(None)
    good = '[{"name": "db_stats", "arguments": "{}", "result": "好的"}]'
    history = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"第{i}条 {_TEXT}",
                "tool_calls_json": bad if i in (5, 55) else (good if i == 7 else None)}
               for i in range(60)]
    page._show_session(1, history, "normal", "")                          # noqa: SLF001 - 第 55 条在先摆的那批里
    page._earlier_btn.click()                                             # noqa: SLF001 - 第 5 条在后补的那批里
    assert _numbers(page) == list(range(60)), "坏掉的那条把别的记录挡住了"
    assert page._earlier_btn.isHidden() and page._older_turns == []      # noqa: SLF001

    widgets = _widgets(page)
    notes = [w for w in widgets if isinstance(w, NoticeLine)]
    assert [w.text() for w in notes] == ["这一条的工具记录读不出来。"] * 2
    for i in (5, 55):
        block = next(w for w in widgets if getattr(w, "text", lambda: "")().startswith(f"第{i}条"))
        assert widgets[widgets.index(block) + 1] in notes, f"第{i}条后面该跟着那句说明"
    assert sum(isinstance(w, ToolStrip) for w in widgets) == 1, "好的那条工具条该照样重建"
