# -*- coding: utf-8 -*-
"""在明言大脑服务器上搜客户、挑一家：会话记录「本场信息」里关联 / 更换客户用（2026-09-25 P8a）。

- **服务端搜**：客户可能成百上千家，一页只取 `customers.page_size` 家；打字停手
  `search_debounce_ms` 毫秒后才问服务器（防抖），回车立刻问；搜的是名称、简称、联系人姓名与电话
  （服务器 `GET /api/customers?q=` 的口径）。
- 每次搜都走 `BrainTask`（线程里建 client），**过期的结果丢掉**（`ReadGeneration`）：人打得快，
  先发的请求后回来，不能拿旧词的结果盖掉新词的。
- 状态只在一处说（`StatePanel`）：正在找 / 没找到 / 没取回来 / 要先登录。没登录时点「去设置登录」
  发 `login_requested` 并关窗，页面接去设置页。**「列不出」绝不说成「没有」**。
- `static_results=[Customer…]`：给 Win7 模态排查与测试用——不联网、不起线程，只在给定的几家里按字过滤。

用法::

    picked = CustomerPickDialog.choose(self, current_id=m.customer_id, allow_clear=True)
    if picked is None: return                        # 取消
    cid = None if picked is CustomerPickDialog.CLEAR else picked.id
"""

from __future__ import annotations

from typing import Any, Callable, List, Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.brain.choice_dialog import ChoiceDialog
from ui.widgets.brain.state_panel import StatePanel

_ROLE_CUSTOMER = Qt.ItemDataRole.UserRole + 1

SEARCH_PLACEHOLDER = "搜索客户名称、联系人或电话"
LOADING_TEXT = "正在从明言大脑找客户……"
EMPTY_TEXT = "明言大脑里还没有你名下的客户。可以先到「客户」页新建。"
PREFIX_FAILED = "客户没取回来："


def _no_match(q: str) -> str:
    return f"没有找到和「{q}」匹配的客户，换个关键词试试。"


def _row_text(c: Any) -> str:
    """一行：客户名 + 卡片上那几行。全部过 `plain()`（客户名是人填的，可能带 emoji / Markdown，R3#5）。"""
    from bll.brain.present import customer_card_lines, plain

    name = plain(getattr(c, "name", None)) or "未命名客户"
    lines = customer_card_lines(c)
    return name + (f"　{'　'.join(lines)}" if lines else "")


class CustomerPickDialog(QDialog):
    """挑一家客户。`chosen()`：Customer / `CLEAR`（点了解除关联）/ None（取消）。"""

    CLEAR = ChoiceDialog.CLEAR
    #: 人点了「去设置登录」（窗随即关掉）
    login_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None, *, title: str = "关联客户",
                 current_id: Optional[int] = None, allow_clear: bool = False,
                 clear_text: str = "解除关联", static_results: Optional[List[Any]] = None,
                 client_factory: Optional[Callable[[], Any]] = None) -> None:
        super().__init__(parent)
        from bll.brain.settings import load_settings
        from activity.brain_tasks import ReadGeneration

        self.setObjectName("brainCustomerPick")
        self.setWindowTitle(title or "关联客户")
        self.setModal(True)
        self.setMinimumSize(T.px(460), T.px(420))
        self._settings = load_settings()
        self._static = list(static_results) if static_results is not None else None
        self._client_factory = client_factory
        self._current_id = current_id
        self._chosen: Any = None
        self._reads = ReadGeneration()
        self._task = None
        self._closed = False

        v = QVBoxLayout(self)
        v.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(12))
        v.setSpacing(T.px(8))

        self._search = QLineEdit()
        self._search.setPlaceholderText(SEARCH_PLACEHOLDER)
        self._search.textEdited.connect(self._on_text)
        self._search.returnPressed.connect(self._search_now)
        v.addWidget(self._search)

        self._state = StatePanel(self)
        self._state.login_requested.connect(self._on_login)
        v.addWidget(self._state)

        self._list = QListWidget()
        self._list.setObjectName("brainCustomerList")
        self._list.itemDoubleClicked.connect(lambda _i: self._accept())
        self._list.itemActivated.connect(lambda _i: self._accept())
        self._list.currentRowChanged.connect(lambda _r: self._sync())
        v.addWidget(self._list, stretch=1)

        row = QHBoxLayout()
        self._clear_btn: Optional[QPushButton] = None
        if allow_clear:
            self._clear_btn = QPushButton(clear_text or "解除关联")
            set_btn_role(self._clear_btn, "muted")
            self._clear_btn.setAutoDefault(False)
            self._clear_btn.clicked.connect(self._pick_clear)
            row.addWidget(self._clear_btn)
        row.addStretch()
        cancel = QPushButton("取消")
        set_btn_role(cancel, "muted")
        cancel.setAutoDefault(False)
        cancel.setDefault(False)
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        self._ok = QPushButton("就选这一家")
        set_btn_role(self._ok, "primary")
        self._ok.setAutoDefault(True)
        self._ok.setDefault(True)
        self._ok.clicked.connect(self._accept)
        row.addWidget(self._ok)
        v.addLayout(row)
        wire_button_cursors(self)

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(int(self._settings.search_debounce_ms))
        self._debounce.timeout.connect(self._search_now)

        self._sync()
        self._search_now()

    # ------------------------------------------------------------------ 搜

    def _on_text(self, _text: str) -> None:
        self._debounce.start()

    def _query(self) -> str:
        return self._search.text().strip()

    def _search_now(self) -> None:
        self._debounce.stop()
        q = self._query()
        if self._static is not None:
            self._show([c for c in self._static if self._hit(c, q)], q)
            return
        from activity.brain_tasks import BrainTask

        gen = self._reads.next()
        self._state.show_loading(LOADING_TEXT)
        limit = int(self._settings.customer_page_size)
        task = BrainTask(lambda c, _cancel, _progress: c.list_customers(q=q, limit=limit),
                         client_factory=self._client_factory, label="找客户")
        task.done.connect(lambda result, err, g=gen, qq=q: self._on_done(g, qq, result, err))
        self._task = task
        task.start()

    @staticmethod
    def _hit(c: Any, q: str) -> bool:
        if not q:
            return True
        hay = [getattr(c, "name", None) or "", getattr(c, "short_name", None) or ""]
        for p in getattr(c, "contacts", None) or []:
            hay += [getattr(p, "name", None) or "", getattr(p, "phone", None) or ""]
        return q in " ".join(hay)

    def _on_done(self, gen: int, q: str, result: Any, err: Any) -> None:
        if self._closed or not self._reads.is_current(gen):
            return
        if err is not None:
            self._list.clear()
            self._state.show_error(err, retry=self._search_now, prefix=PREFIX_FAILED)
            self._sync()
            return
        self._show(list(getattr(result, "items", None) or []), q)

    def _show(self, customers: List[Any], q: str) -> None:
        self._list.clear()
        for c in customers:
            text = _row_text(c)
            if self._current_id is not None and getattr(c, "id", None) == self._current_id:
                text += "（当前）"
            item = QListWidgetItem(text)
            item.setData(_ROLE_CUSTOMER, c)
            self._list.addItem(item)
        if self._list.count():
            self._list.setCurrentRow(0)
            self._state.clear()
        else:
            self._state.show_message(_no_match(q) if q else EMPTY_TEXT)
        self._sync()

    # ------------------------------------------------------------------ 选

    def _sync(self) -> None:
        ok = self._list.currentItem() is not None
        self._ok.setEnabled(ok)
        self._ok.setToolTip("" if ok else "先在上面点中一家客户")

    def _accept(self) -> None:
        item = self._list.currentItem()
        if item is None:
            return
        self._chosen = item.data(_ROLE_CUSTOMER)
        self.accept()

    def _pick_clear(self) -> None:
        self._chosen = CustomerPickDialog.CLEAR
        self.accept()

    def _on_login(self) -> None:
        self.login_requested.emit()
        self.reject()

    def chosen(self) -> Any:
        return self._chosen if int(self.result()) == 1 else None

    def done(self, code: int) -> None:  # noqa: D102
        # 关了窗就不再接结果（线程可能还在路上；BrainTask 自己由 _LIVE 握着，不挂在这扇窗上）
        self._closed = True
        self._debounce.stop()
        self._reads.bump()
        super().done(code)

    # ------------------------------------------------------------------ 查（测试用）

    def search_box(self) -> QLineEdit:
        return self._search

    def state_panel(self) -> StatePanel:
        return self._state

    def row_texts(self) -> List[str]:
        return [self._list.item(i).text() for i in range(self._list.count())]

    def select_row(self, index: int) -> None:
        self._list.setCurrentRow(index)

    def task(self):
        return self._task

    # ------------------------------------------------------------------ 一步到位

    @staticmethod
    def choose(parent: Optional[QWidget] = None, *, exec_dialog: bool = True,
               on_login: Optional[Callable[[], Any]] = None, **kw: Any) -> Any:
        """弹一次、等人挑。返回 Customer / `CLEAR` / None（取消）。

        `on_login`：人在窗里点了「去设置登录」时调（窗已关、返回 None），页面接去设置页。
        `exec_dialog=False`：只建不弹、按取消算（测试、离屏扫描用）。
        """
        dlg = CustomerPickDialog(parent, **kw)
        if on_login is not None:
            dlg.login_requested.connect(on_login)
        if not exec_dialog:
            return None
        if int(dlg.exec()) != 1:
            return None
        return dlg.chosen()
