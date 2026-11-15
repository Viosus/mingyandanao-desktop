"""明言大脑那几份用例共用的查法（2026-10-06 卡顿与瘦身，从会话记录页与 `ui/widgets/brain/` 的控件上挪过来）。

用户 2026-10-06 拍板「测试用的界面其实可以不用了」：页面与控件上**只有用例在调**的那些公开方法
（`list_widget()` / `action_button()` / `trigger_action()` 这一类）从程序里删掉，用例改走这里。
每个函数按原来那个方法起名、第一个参数是原来的 `self`，读的是同一批私有属性与控件树，判据一字没改
——用例钉的还是同一件事。程序自己从来不调它们；要在程序里用，别从这儿 import，回控件上加正经的方法。

只用了一两次的那几个（`search_hint` / `customer_text` / `has_clear` / `tab_keys` …）没有挪过来，
用例里当场读私有属性。
"""

from __future__ import annotations

from typing import Any, List, Optional, Set, Tuple

from PySide6.QtWidgets import QLabel, QPushButton


# ── 会话记录页（activity/meetings_activity.py 的 MeetingsActivity）──────────────────────

def current_scope(page) -> str:
    """摆的是「我的」还是「团队共享」那一块（`_scope`：mine / team）。"""
    return page._scope


def customer_filter(page) -> Optional[Tuple[int, str]]:
    """只看某一家客户时的 (客户 id, 名字)；没筛是 None。"""
    return page._customer_filter


def poll_active(page) -> bool:
    """转写中的那几场有没有在定时重读。"""
    return page._poll_timer.isActive()


def list_widget(page):
    """「我的」那一块的列表（`VisitList`）。"""
    return page._list


def detail_widget(page):
    """开着一场时的详情（`VisitDetail`）。"""
    return page._detail


def status_chips(page):
    """按状态筛的那一排（`ChoiceChips`）。"""
    return page._chips


def upload_button(page):
    """「上传录音」那颗图标键。"""
    return page._upload_btn


def view_tabs(page):
    """「我的 / 团队共享」两个页签（`SegmentedTabs`）。"""
    return page._view_tabs


def team_list_widget(page):
    """团队共享那一块的列表（`ArchiveList`）。"""
    return page._team_list


def team_state(page):
    """团队共享列表上面那条状态（`StatePanel`）。"""
    return page._team_state


def team_detail_widget(page):
    """团队共享开着一场时的只读详情（`ArchiveDetailView`）。"""
    return page._team_detail


def team_items(page) -> List[Any]:
    """团队共享已取回的那几场（副本）。"""
    return list(page._team_items)


def uploading_ids(page) -> Set[int]:
    """正在传录音的那几场 id（副本）。"""
    return set(page._uploading)


# ── 状态条（ui/widgets/brain/state_panel.py 的 StatePanel）──────────────────────────────

def trigger_action(panel) -> None:
    """替人点一下动作键；键藏着时什么都不做。"""
    if not panel._action.isHidden():
        panel._on_action()


# ── 一排单选（ui/widgets/brain/choice_chips.py 的 ChoiceChips）─────────────────────────

def extra_value(chips) -> Optional[str]:
    """为保住未知值多摆的那一颗；没有返回 None。"""
    return chips._extra[0] if chips._extra else None


def button_for(chips, value: Optional[str]) -> Optional[QPushButton]:
    """某个值对应的那颗键；没有返回 None。"""
    for v, b in chips._buttons:
        if v == value:
            return b
    return None


# ── 客户编辑区的联系人行（ui/widgets/brain/customer_editor.py 的 ContactRow）─────────────

def phone_note(row) -> str:
    """电话那一格下面那句（查重结果 / 没查成）。"""
    return row._phone_note.text()


# ── 客户双端同步的清单窗（ui/widgets/brain/customer_sync_dialog.py 的 CustomerSyncDialog）──

def tab_titles(dlg) -> List[str]:
    """看得见的页签（带条数）。"""
    return [dlg._tabs.tabText(i) for i in range(dlg._tabs.count()) if dlg._tabs.isTabVisible(i)]


def totals_text(dlg) -> str:
    """「照现在的勾选会写多少」那一行。"""
    return dlg._totals.text()


# ── 复盘汇总（ui/widgets/brain/recap_view.py 的 RecapView）─────────────────────────────

def header_text(rv) -> str:
    """抬头那一句；藏着时是空串。"""
    return "" if rv._header.isHidden() else rv._header.text()


def section_texts(rv, key: str) -> List[str]:
    """某一段摆出来的字：每条一项（正文、元信息、免责行用换行连着）；空段是那一句空态。"""
    return list(rv._texts.get(key, []))


# ── 会话详情（ui/widgets/brain/visit_detail.py 的 VisitDetail）─────────────────────────

def scroll_value(detail) -> int:
    return detail._scroll.verticalScrollBar().value()


def set_scroll_value(detail, v: int) -> None:
    detail._scroll.verticalScrollBar().setValue(int(v))


def scroll_area(detail):
    return detail._scroll


def head_link(detail, text: str) -> Optional[QPushButton]:
    """抬头里那几颗链接样的键（「关联客户」「本场信息」「回到现场那场」）按字找；没摆就是 None。"""
    for b in detail._head.findChildren(QPushButton):
        if b.text() == text and not b.isHidden():
            return b
    return None


def action_button(detail, text: str) -> Optional[QPushButton]:
    """按键上的字找动作行上那颗键；图标键（播放 / 复制）按读屏名找（字就在那里）。"""
    for b in (detail._btn_play, detail._btn_copy, detail._btn_finish, detail._btn_rerun,
              detail._btn_delete):
        if b.text() == text or b.accessibleName() == text:
            return b
    return None


def transcript_state(detail) -> str:
    """「纲要与转写」那一页取转写的状态（`_tr_state`：空串没取 / loading / ok / error）。"""
    return detail._tr_state


def attachments_state(detail) -> str:
    """「补充资料」那一页取附件的状态（`_att_state`）。"""
    return detail._att_state


def todo_box(detail, card_id: int):
    """某一条待办前面那个勾（`QCheckBox`）；没摆就是 None。"""
    return detail._todo_boxes.get(card_id)


def status_notes(detail) -> List[Tuple[str, str]]:
    """动作行下面那几条状态说明：[(第一行字, 色调 info / warn / error / accent)]，按摆的顺序。"""
    from ui.widgets.brain.visit_detail import _Bar

    out: List[Tuple[str, str]] = []
    if detail._notes.isHidden():
        return out
    for i in range(detail._notes_v.count()):
        bar = detail._notes_v.itemAt(i).widget()
        if isinstance(bar, _Bar) and not bar.isHidden() and bar.v.count():
            first = bar.v.itemAt(0).widget()
            text = first.text() if isinstance(first, QLabel) else ""
            out.append((text, str(bar.property("tone") or "")))
    return out


# ── 会话列表的一张卡片（ui/widgets/brain/visit_list.py 的 VisitCard）──────────────────

def bar_text(card) -> str:
    """录音条上的时长那一句；没摆录音条是空串。"""
    return card._duration.full_text() if card._bar is not None else ""


def play_button(card):
    """录音条上的播放键（`PlayMark`）；没摆是 None。"""
    return card._play


def minutes_button(card) -> Optional[QPushButton]:
    return card._minutes_btn


def transcript_button(card) -> Optional[QPushButton]:
    return card._transcript_btn


# ── 2026-11-15 瘦身：页面与控件上只剩用例在调的那几个查法（照原方法起名，第一个参数是原来的 self）────────

def _is(obj, *names: str) -> bool:
    """`obj` 是不是（或继承自）这几个类之一——按类名认，探针不 import 页面模块。"""
    return any(c.__name__ in names for c in type(obj).__mro__)


def wait_tasks_idle(tasks: set, ms: int = 3000) -> bool:
    """等页面发出去的任务都回来（回来之后又发的也等），再处理三遍事件。都回来了返回 True。主线程调。

    `tasks` 是页面自己那个集合——跑完的任务由 `brain_tasks.discard_on_finish` 从里面拿掉，所以要传集合本身、
    每一轮现取。原先在 `activity/brain_tasks.py`（客户页与首页待办的 `wait_idle` 共用），程序里没人调，挪来这里。
    """
    from PySide6.QtCore import QCoreApplication, QElapsedTimer

    app = QCoreApplication.instance()
    timer = QElapsedTimer()
    timer.start()
    while True:
        pending = list(tasks)
        if not pending:
            break
        left = int(ms) - int(timer.elapsed())
        if left <= 0:
            break
        for task in pending:
            task.wait(max(0, left))
        if app is not None:
            for _ in range(3):
                app.processEvents()
    if app is not None:
        for _ in range(3):
            app.processEvents()
    return not tasks


def _wait_meetings_idle(page, ms: int) -> bool:
    """会话记录页那一份：按「连着三轮都没有在跑的」判、超时回 False（判法与上面那份不一样，没并）。"""
    from PySide6.QtCore import QElapsedTimer
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    timer = QElapsedTimer()
    timer.start()
    quiet_rounds = 0
    while quiet_rounds < 3:
        if app is not None:
            app.processEvents()
        live = [t for t in list(page._tasks) if not t.isFinished()]
        if live:
            quiet_rounds = 0
            for t in live:
                t.wait(10)
        else:
            quiet_rounds += 1
        if timer.elapsed() > ms:
            return False
    if app is not None:
        for _ in range(3):
            app.processEvents()
    return not [t for t in list(page._tasks) if not t.isFinished()]


def wait_idle(obj, ms: int = 3000) -> bool:
    """等客户页 / 会话记录页 / 首页待办（`TodoFeed`）发出去的任务都回来。都回来了返回 True。"""
    if _is(obj, "MeetingsActivity"):
        return _wait_meetings_idle(obj, ms)
    return wait_tasks_idle(obj._tasks, ms)


def list_state(page):
    """客户页 / 会话记录页列表那一块的状态条（`StatePanel`）。"""
    return page._list_state


def detail_state(page):
    """客户页 / 会话记录页详情那一块的状态条（`StatePanel`）。"""
    return page._detail_state


def search_box(w):
    """客户页、会话记录页、挑客户那扇窗的搜索框（`QLineEdit`）。"""
    return w._search


def current_view(page) -> str:
    """会话记录页此刻摆的是列表还是详情（"list" / "detail"）。"""
    return page._view


def title_text(w) -> str:
    """卡片 / 详情 / 联系人行 / 待办行的标题（ArchiveCard、VisitCard、待办栏那一行取全文，其余取标签上的字）。"""
    if _is(w, "ArchiveDetailView", "ContactRow"):
        return w._title.text()
    return w._title.full_text()


def sub_text(w) -> str:
    """卡片 / 团队共享详情第二行。"""
    if _is(w, "ArchiveDetailView"):
        return w._sub.text()
    return w._sub.full_text()


def tag_texts(w) -> List[str]:
    """主题标签（已过 `plain()`）：会话卡片是 `_tags`，团队共享的卡片与详情是 `_topics`。"""
    if _is(w, "VisitCard"):
        return w._tags.texts()
    return w._topics.texts()


def card_for(lst, mid: int):
    """列表（`VisitList` / `ArchiveList`）里这一场的那张卡片；没有是 None。"""
    for c in lst._cards:
        if c.mid() == mid:
            return c
    return None


def month_headers(lst) -> List[str]:
    """列表里的月份小标题。"""
    return [h.text() for h in lst._months]


def more_button(w):
    """会话卡片的「···」（`_more`）；列表底下的「加载更多」（`_more_btn`）。"""
    if _is(w, "VisitCard"):
        return w._more
    return w._more_btn


def visible_texts(w) -> List[str]:
    """详情现在摆着的全部文字（标签与按钮），按控件建的顺序；团队共享详情外加总结正文。"""
    from PySide6.QtWidgets import QWidget

    out: List[str] = []
    if _is(w, "ArchiveDetailView"):
        for c in w.findChildren(QWidget):
            if not c.isVisibleTo(w):
                continue
            if isinstance(c, (QLabel, QPushButton)) and c.text():
                out.append(c.text())
        if not w._summary.isHidden():
            out.append(w.summary_text())
        return out
    for c in w._body.findChildren(QWidget):
        if not c.isVisibleTo(w._body):
            continue
        if isinstance(c, QLabel) and c.text():
            out.append(c.text())
        elif isinstance(c, QPushButton) and c.text():
            out.append(c.text())
    return out


def disabled_reason(editor) -> str:
    """客户编辑区整块置灰时记下的原因（`CustomerEditor.set_disabled_reason`）。"""
    return editor._disabled_reason


def row_texts(w) -> List[str]:
    """往来记录（`HistoryView`）或挑客户那扇窗的列表，一行一句。"""
    if _is(w, "HistoryView"):
        return list(w._row_texts)
    return [w._list.item(i).text() for i in range(w._list.count())]


def set_tick(dlg, key: str, on: bool) -> None:
    """客户双端同步清单窗：勾 / 不勾「只在手机端 / 只在电脑端 / 补格子」里键为 `key` 的那一行。"""
    from PySide6.QtCore import Qt

    from ui.widgets.brain.customer_sync_dialog import _ROLE_KEY

    for t in (dlg._t_server, dlg._t_local, dlg._t_changes):
        for r in range(t.rowCount()):
            item = t.item(r, 0)
            if item is not None and item.data(_ROLE_KEY) == key:
                item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
                return
    raise KeyError(key)


def set_pick(dlg, key: str, value: str) -> None:
    """客户双端同步清单窗：「两边不一样」里键为 `key` 的那一格选用哪边（`PICKS` 里的值）。"""
    from ui.widgets.brain.customer_sync_dialog import PICKS

    t = dlg._t_conflicts
    rows = [cf for p in dlg._plan.pairs for cf in p.conflicts]
    for r, cf in enumerate(rows):
        if cf.key == key:
            box = t.cellWidget(r, 7)
            box.setCurrentIndex([v for v, _t in PICKS].index(value))
            return
    raise KeyError(key)
