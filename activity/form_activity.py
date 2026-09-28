"""表单页：合同等可填写表单的**工作区**宿主（v0.4.1）。

用户拍板：「会话界面只要展开了，没有任何一个界面的优先级比它高，
新开的功能直接占用别的页面的位置就行了」。此前交付页点「生成合同文书」
会把表单塞进会话的消息流——表单占了会话。现在表单开在这里（工作区页面栈），
会话保持原样；AI 的 open_form 动作也落到这页。

流程逻辑在 `activity/form_flow.py`（与对话页共用一份：打开 → 存草稿 →
确认卡回显终值 → 生成 docx）。本页只是一个滚动的卡片列。
"""

from __future__ import annotations

from PySide6.QtWidgets import QFrame, QLabel, QScrollArea, QVBoxLayout, QWidget

from activity._base import PageActivity
from activity.form_flow import FormFlowMixin
from ui.styles.loader import wire_button_cursors


class FormActivity(FormFlowMixin, PageActivity):
    page_key = "form"
    theme_key = "order"
    page_title = "表单"

    _FORM_WHERE = "工作区"

    def _build(self) -> None:
        self._form_cards: dict = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        layout.addWidget(title)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        canvas = QWidget()
        self._column = QVBoxLayout(canvas)
        self._column.setContentsMargins(0, 0, 0, 0)
        self._column.setSpacing(12)
        self._column.addStretch()
        self._scroll.setWidget(canvas)
        layout.addWidget(self._scroll, stretch=1)

        # 页底那一行原先挂着一段「这里放要填写的单据表单。从交付页点…」的说明，
        # 2026-09-28 铁律 12（界面上不写提示）删；控件留着，平时是空的
        self._hint = QLabel("")
        self._hint.setProperty("class", "infoText")
        self._hint.setWordWrap(True)
        layout.addWidget(self._hint)
        wire_button_cursors(self)

    # ------------------------------------------------------------ FormFlow 的宿主接口

    def _add(self, widget) -> None:
        # stretch 恒在末尾（占位在 _build 里加了），卡片插在它前面
        self._column.insertWidget(self._column.count() - 1, widget)

    def _scroll_to_bottom(self) -> None:
        bar = self._scroll.verticalScrollBar()
        bar.setValue(bar.maximum())

    # ------------------------------------------------------------ 生命周期

    def apply_params(self, params: dict) -> str:
        form = str(params.get("form") or "").strip()
        if not form:
            n = len(self._form_cards)
            return (f"已打开表单页，当前有 {n} 张表单。" if n
                    else "已打开表单页，还没有打开任何表单。")
        order_id = params.get("order_id")
        order_id = order_id if isinstance(order_id, int) and not isinstance(order_id, bool) else None
        # 同一张表单**为同一单**已开着就不重复开，把已有那张滚出来。点名了另一单就另开一张
        # （2026-09-24 P5 复核：交付页「生成合同文书」说按当前单预填，而这里只认表单名，
        # 第二次点出来的还是第一单的那张——要签出去的合同按错单预填，比多一张卡糟得多）
        card = self._form_cards.get(form)
        if card is not None:
            spec = getattr(card, "_spec", None)
            open_for = getattr(spec, "order_id", None)
            if order_id is None or order_id == open_for:
                self._scroll_to_bottom()
                return f"「{form}」表单已经开着了，就在表单页里。"
        return self.open_form(form, order_id)

    def refresh(self) -> None:
        """不自动刷新：表单里可能有人填了一半的值，重建会冲掉。"""
