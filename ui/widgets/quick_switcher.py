"""快速跳转（Ctrl+K / 点侧栏「搜索」）：打几个字，回车跳过去（2026-09-24 明言大脑电脑版改版）。

它接替退休的索引栏：「客户 → 合同 / 任务单」那棵树、它的搜索框、「常用功能」那几颗键，
都在这里（查询在 `bll/search/quick.py`）。

几条口径：
- **查库放在工作线程**（同本仓八个 QThread 的范式）：云库一次查询几百毫秒，打一个字卡一下界面
  不行。收尾一律接 `finished` 不接 `done`（转圈那条教训：只在成功分支收尾，失败时就永远转）。
- **只认最后一次，而且只认「就是框里这个词」的那一次**（2026-09-24 复核）：每次查询带一个序号，
  回来的不是最新那一次就扔掉；序号对得上、但查的词已经不是框里现在这个词（人在它回来之前又打了字）
  的，也不摆、更不许回车选中——原先打开窗口那一刻起的空词查询（常用功能）晚到，会摆在「米兰」下面、
  回车就跳到一个不相干的页面。空词那一次的结果（常用功能）与上一个词的结果**分开存**：
  清空输入框摆的是常用功能，不是刚才那个词查出来的东西。
- **没查过不说「没有」**（2026-09-24 复核，同「列不出 ≠ 没有」那一族）：打字之后到结果回来之前
  ——等防抖、排队、线程在跑——摆一行「正在查「X」…」；「没有找到」**只**在「就是框里这个词」
  那一次查成了、而且一条都没有时才说。「X 列不出来」那行提示一直摆着，直到下一次结果把它换掉
  （原先每打一个字就先藏掉，库明明连不上却看着像「没有」）。
- 窗口关了线程还没回来（`adopt_workers`）：线程**脱开对话框、不挂到任何 QObject 下面**
  （`setParent(None)`），Python 引用交给主窗口留着（`MainWindow._adopted_workers`），主窗口关的时候
  等它；跑完自己 `deleteLater`。原先是挂到主窗口下面——主窗口析构时会去删一个还在跑的 QThread，
  Qt 当场 qFatal（「QThread: Destroyed while thread is still running」，进程 0xC0000409 退出）：
  云库卡住时按 Ctrl+K、Esc、马上退出，就是这个结局（2026-09-24 复核实测）。
- 查不出来的那一组明说「X 列不出来：原因」，**不说「没有」**。
- 不透明（Win7 没开合成时半透明的四角是黑的），一扇普通的无边框对话框；圆角**切**出来的
  （`window_corners.round_corners`：Win11 请合成器切、别处退回遮罩，`showEvent` / `resizeEvent` 各切一次
  ——2026-09-26 用户拍板只给无边框顶层窗切圆角）。
  **右上角有一颗「关闭」**（2026-09-24 复核）：无边框、模态，窗外点不动，原先只有 Esc 与
  「选一条」两条出路，拿鼠标点侧栏「搜索」打开它的人找不到怎么关。
- **只有名字、数据与结果**（2026-09-28 铁律 12）：输入框的占位就是「搜索」（原先列了一串能搜什么）；
  关闭键的悬停就是「关闭」（原先接「Esc 也行」）；窗底那行「上下键选择，回车打开，Esc 关闭」删了；
  查无结果只说「没有找到「X」」。「正在查」与「X 列不出来：原因」是结果，留着。
"""

from __future__ import annotations

from PySide6.QtCore import QThread, QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bll.widgets.theme import T
from ui.widgets.line_icons import IconButton
from ui.widgets.tips import bare_placeholder
from ui.widgets.window_corners import round_corners

#: 打字之后停多久再查（毫秒）与每组最多几条。代码里一份缺省，config/ui.example.yaml 的 search 段同值。
SEARCH_DEFAULT = {"debounce_ms": 200, "per_group": 6}
#: 切圆角用的半径（像素）。**不过 `T.px`**：base.qss 里 `#quickSwitcher` 的 `border-radius: 10px`
#: 不随字号缩放（loader 只缩 font-size / min-height / max-height），遮罩要切得和它一样大——
#: 切大了，QSS 画的那 1px 描边在四个角上会被遮罩裁掉
CORNER_RADIUS = 10

_ROLE_HIT = Qt.ItemDataRole.UserRole + 1


def search_setting(key: str) -> int:
    """现读 `ui.yaml` 的 search 段；读不出、类型不对就用代码缺省（铁律 4）。"""
    try:
        from bll.config import load_ui_config

        value = int(((load_ui_config() or {}).get("search") or {}).get(key, SEARCH_DEFAULT[key]))
    except (TypeError, ValueError, AttributeError):
        value = SEARCH_DEFAULT[key]
    return max(0, min(value, 2000)) if key == "debounce_ms" else max(1, min(value, 30))


class _LocalSearchWorker(QThread):
    """在本地库（或云库）里查一次。本线程不碰任何 Qt 控件（公司 worker 范式）。"""

    done = Signal(int, object, object)          # (序号, 结果, 列不出来的原因)

    def __init__(self, seq: int, text: str, per_group: int, parent=None) -> None:
        super().__init__(parent)
        self._seq, self._text, self._per_group = seq, text, per_group

    def run(self) -> None:  # noqa: D102
        try:
            from bll.search.quick import reason_of, search_local
            from bll.store import db

            try:
                conn = db.connect()
            except OSError as exc:
                # DbUnavailable 的中文原样说；别的 OSError 原文进 stderr（铁律 6，判据在 reason_of）
                self.done.emit(self._seq, [], [
                    f"资源、文件与知识库列不出来：{reason_of(exc, 'quick_switcher')}"])
                return
            try:
                hits, problems = search_local(conn, self._text, per_group=self._per_group)
            finally:
                conn.close()
            self.done.emit(self._seq, hits, problems)
        except Exception as exc:  # noqa: BLE001 - 线程里的异常不许静默吞掉，也不许抛给 Qt
            # 也走 reason_of：原文进 stderr，界面上说「列不出来」+ 固定的中文原因——
            # 「换个词再试试」会让人以为是词不对，而这是读库出了错（空 ≠ 没查成）
            from bll.search.quick import reason_of

            self.done.emit(self._seq, [], [
                f"资源、文件与知识库列不出来：{reason_of(exc, 'quick_switcher')}"])


class QuickSwitcher(QDialog):
    """`exec()` 之后看 `choice()`：选中的那一条 `Hit`，没选就是 None。"""

    def __init__(self, parent: QWidget | None = None, *, pages=(), run_search: bool = True) -> None:
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("quickSwitcher")
        self.setModal(True)
        self.setMinimumWidth(T.px(560))
        #: 页面条目（由壳层给）：[(key, 显示名, 别名们, 在哪儿)]
        self._pages = list(pages)
        self._run_search = run_search
        self._seq = 0
        self._worker: _LocalSearchWorker | None = None
        #: 线程正在查的那个词（None = 没有在查的）；序号 → 那一次查的词
        self._inflight_text: str | None = None
        self._texts: dict[int, str] = {}
        self._pending: str | None = None
        self._choice = None
        #: 空词那一次（常用功能）的结果，与某个词查出来的结果分开存
        self._common_hits: list = []
        #: `_found_hits` / `_found_problems` 是查 `_found_text` 这个词查出来的
        self._found_text: str | None = None
        self._found_hits: list = []
        self._found_problems: list = []
        #: 最近一次结果里「X 列不出来」那几句——下一次结果回来之前一直摆着
        self._problems: list = []

        v = QVBoxLayout(self)
        v.setContentsMargins(T.px(14), T.px(12), T.px(14), T.px(10))
        v.setSpacing(T.px(8))
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(T.px(8))
        self._input = QLineEdit()
        self._input.setObjectName("switcherInput")
        bare_placeholder(self._input, "搜索")
        self._input.textChanged.connect(self._on_text)
        self._input.returnPressed.connect(self._accept_current)
        top.addWidget(self._input, stretch=1)
        self._close_btn = IconButton("close", label="关闭")
        # 对话框里的按钮缺省会抢「默认按钮」：输入框里回车没选中东西时，Qt 会替人点它，
        # 等于回车把窗口关了（订单选择窗那条同一个坑）。不许它当默认、也不进 Tab 顺序
        self._close_btn.setAutoDefault(False)
        self._close_btn.setDefault(False)
        self._close_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._close_btn.clicked.connect(self.reject)
        top.addWidget(self._close_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        v.addLayout(top)
        self._list = QListWidget()
        self._list.setObjectName("switcherList")
        self._list.itemActivated.connect(self._accept_item)
        self._list.itemClicked.connect(self._accept_item)
        v.addWidget(self._list, stretch=1)
        self._note = QLabel("")
        self._note.setObjectName("switcherNote")
        self._note.setWordWrap(True)
        self._note.hide()
        v.addWidget(self._note)
        self._input.installEventFilter(self)

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.timeout.connect(self._start_search)
        # 按下的波纹：这扇窗不经过任何页面的 `wire_button_cursors`（壳层现建现弹），自己接
        from ui.widgets import press_feedback

        press_feedback.attach(self)
        self._render()
        if self._run_search:
            self._start_search()

    # ---- 查询 ----

    def _current_text(self) -> str:
        return self._input.text().strip()

    def _on_text(self, _text: str) -> None:
        if self._run_search:
            self._debounce.start(search_setting("debounce_ms"))
        self._render()                          # 防抖先起、再画：画的时候知道「还在等」

    def _is_pending(self) -> bool:
        """框里这个词的结果还在路上：等防抖、排着队、或者线程正在查。"""
        if not self._run_search:
            return False                        # 不查库的那种（测试 / 壳层直接灌）：没人会去查
        return (self._debounce.isActive() or self._pending is not None
                or self._inflight_text is not None)

    def _start_search(self) -> None:
        if not self._run_search:
            return
        text = self._current_text()
        if self._worker is not None:
            self._pending = text               # 上一次还没回来：记下最新的词，回来再查
            return
        self._seq += 1
        self._texts[self._seq] = text
        self._inflight_text = text
        worker = _LocalSearchWorker(self._seq, text, search_setting("per_group"), self)
        worker.done.connect(self._on_done)
        worker.finished.connect(self._on_finished)
        self._worker = worker
        worker.start()

    def _on_done(self, seq: int, hits, problems) -> None:
        if seq != self._seq:
            return                              # 旧的那一次晚到了：扔掉
        text = self._texts.pop(seq, None)
        if text is None:
            text = self._current_text()         # 不是本窗口起的线程（测试直接跑线程体）：算框里这个词的
        self._inflight_text = None
        self._take(text, hits, problems)

    def _on_finished(self) -> None:
        self._worker = None
        stale = self._inflight_text is not None  # 线程收了尾却没交结果：「正在查」要撤掉
        self._inflight_text = None
        pending, self._pending = self._pending, None
        if pending is not None and not self.isHidden() and not self._debounce.isActive():
            self._start_search()                # 查框里现在这个词（排队时记下的可能又变了）
        elif stale or pending is not None:
            self._render()

    def _take(self, text: str, hits, problems) -> None:
        """收下一次结果：`text` 是那一次查的词。不是框里现在这个词的，存着但不摆。"""
        hits, problems = list(hits or []), list(problems or [])
        if text:
            self._found_text, self._found_hits, self._found_problems = text, hits, problems
        else:
            self._common_hits = hits
        self._problems = problems               # 提示换成这一次的（没问题就收掉）
        self._render()

    def set_results(self, hits, problems=()) -> None:
        """测试与壳层直接灌结果用（不查库）：算框里现在这个词的结果。"""
        self._take(self._current_text(), hits, problems)

    # ---- 列表 ----

    def _render(self) -> None:
        from bll.search.quick import match_pages

        text = self._current_text()
        if text:
            searched = self._found_text == text
            hits = list(self._found_hits) if searched else []
        else:
            searched, hits = True, list(self._common_hits)
        pending = self._is_pending()
        rows = hits + match_pages(text, self._pages)
        self._list.clear()
        if text and pending and not hits:
            # 结果还在路上：说「正在查」，绝不先说「没有」（没查过的列表不许说没有）
            wait = QListWidgetItem(f"正在查「{text}」…")
            wait.setFlags(Qt.ItemFlag.NoItemFlags)
            wait.setForeground(_color("text.faint"))
            self._list.addItem(wait)
        group = None
        for hit in rows:
            if hit.group != group:
                group = hit.group
                head = QListWidgetItem(group)
                head.setFlags(Qt.ItemFlag.NoItemFlags)
                head.setForeground(_color("text.faint"))
                self._list.addItem(head)
            label = hit.title + (f"　{hit.subtitle}" if hit.subtitle else "")
            item = QListWidgetItem(label)
            item.setData(_ROLE_HIT, hit)
            self._list.addItem(item)
        if not rows and text and searched and not pending and not self._found_problems:
            # 只有「就是这个词」那一次查成了、一条都没有，才说没有（只说事实，铁律 12）
            empty = QListWidgetItem(f"没有找到「{text}」")
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            self._list.addItem(empty)
        self._note.setText("　".join(self._problems))
        self._note.setVisible(bool(self._problems))
        self._select_first()

    def _select_first(self) -> None:
        for i in range(self._list.count()):
            if self._list.item(i).data(_ROLE_HIT) is not None:
                self._list.setCurrentRow(i)
                return

    def visible_titles(self) -> list[str]:
        """列表里能选的那几条的文字（测试用）。"""
        return [self._list.item(i).text() for i in range(self._list.count())
                if self._list.item(i).data(_ROLE_HIT) is not None]

    def all_texts(self) -> list[str]:
        return [self._list.item(i).text() for i in range(self._list.count())] + \
            [self._note.text(), self._input.placeholderText()]

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        from PySide6.QtCore import QEvent

        if obj is self._input and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                self._step(1 if key == Qt.Key.Key_Down else -1)
                return True
        return super().eventFilter(obj, event)

    def _step(self, delta: int) -> None:
        n = self._list.count()
        i = self._list.currentRow()
        for _ in range(n):
            i = (i + delta) % n if n else 0
            if self._list.item(i) is not None and self._list.item(i).data(_ROLE_HIT) is not None:
                self._list.setCurrentRow(i)
                return

    def _accept_current(self) -> None:
        item = self._list.currentItem()
        if item is not None:
            self._accept_item(item)

    def _accept_item(self, item: QListWidgetItem) -> None:
        hit = item.data(_ROLE_HIT)
        if hit is None:
            return
        self._choice = hit
        self.accept()

    def choice(self):
        return self._choice

    # ---- 收尾 ----

    def adopt_workers(self, new_parent=None) -> list:  # noqa: ARG002 - 参数留着，调用方不用改
        """窗口要关了、线程还没回来：线程脱开对话框，返回这几个线程，**调用方必须留着引用**。

        不再挂到 `new_parent`（主窗口）下面（2026-09-24 复核）：挂上去之后主窗口析构时会去删
        一个还在跑的 QThread，Qt 当场 qFatal、进程非正常退出。现在 `setParent(None)`——没有
        任何父对象会去删它；调用方（`MainWindow._adopted_workers`）留着引用、关窗时等它，
        它跑完自己 `deleteLater`。
        """
        self._debounce.stop()                   # 窗口要拆了：不许再起新的查询线程
        alive = [w for w in (self._worker,) if w is not None and w.isRunning()]
        for w in alive:
            # 两个信号都断：对话框拆掉之后再打到它的槽上就是打在已删除的对象上
            for sig in (w.done, w.finished):
                try:
                    sig.disconnect()
                except (RuntimeError, TypeError):
                    pass
            w.setParent(None)
            w.finished.connect(w.deleteLater)
        self._worker = None
        self._inflight_text = None
        self._pending = None
        return alive

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        round_corners(self, CORNER_RADIUS)
        self._input.setFocus()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        # 遮罩是按此刻的大小切的，窗变了它不跟着变（合成器切的那条路重切是空操作）
        round_corners(self, CORNER_RADIUS)

    def hideEvent(self, event) -> None:  # noqa: N802
        # 窗口收起来了（回车选中 / Esc / 点「关闭」）：还没到点的防抖不许再起一个查询线程
        # ——起了没人收它的结果，而对话框紧接着就要拆掉，拆一个还在跑、挂在它下面的线程
        # Qt 当场 qFatal（#29 那一族，2026-09-24 复核）
        self._debounce.stop()
        super().hideEvent(event)


def _color(token: str):
    from ui.widgets.line_icons import token_color

    return token_color(token)
