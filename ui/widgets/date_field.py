"""点选日期的输入框（2026-10-12 用户「筛选里面的……日期都变成日历选择格式」）。

一个只读的 `QLineEdit`：点框、框尾那枚日历图标、或者按空格 / 回车 / 下箭头，弹一个月历小窗，点一天就填成
`YYYY-MM-DD`；框尾另有一枚叉，有值时露出来，点了清空。月历小窗底下两颗键「今天」「清除」。

为什么不用 `QDateEdit`
--------------------
`QDateEdit` 没有「空」这一档——它恒有一个日期，筛选里的「起始日期」空着才是常态，表单那边（`chat_form.py`）原先为此
另记一个 `wasEmpty` 属性兜着、不点就当空（2026-10-25 起那边也换成了这个框）；它也没有占位字（铁律 12 的占位只许走
`tips.bare_placeholder`）。
这里照旧是一个 `QLineEdit`，**`text()` / `setText()` / `clear()` 与原来那几个框一模一样**——资源页检索栏读值、清空、
挪走再放回的那几处代码一行不用改，测试拿坏格式（「2026/1/1」）去走「日期写错」那条路的用例也照样走得通（只读挡的是人敲，
不挡程序写）。

口径
----
- 只读：人打不进错格式。程序 `setText` 不发 `date_chosen`；只有人点了一天 / 点了清除才发（调用方接它去 refresh）。
- 占位只写字段名（`bare_placeholder`，「起始日期」「交货日期」）；两枚图标的悬停与读屏名只是名字（「日历」「清除」）。
- 月历跟着本程序的主题：样式在 `base.qss` 的 `#dateFieldPopup` / `QCalendarWidget` 那几条；翻月的两颗箭头换成
  `arrow_marks` 画的（Qt 自带的那两枚在深色主题上看不见）；周六周日不标红（红字在这个应用里是出错的颜色）。
- 月份名、星期名按中文写（`QLocale(Chinese, China)`），与开发机的系统语言无关。
- 图标颜色每次换主题现画（`changeEvent` 里 StyleChange 重建），同 `line_icons.bind_icon` 那条口径。
- 纯界面，零 IO。

能手敲的那一种（2026-10-25 用户「在所有的有日期填写 / 筛选的界面都加上日历表点选填写」）
--------------------------------------------------------------------------
有些格子写的是日期、却也许写一句约定——合同「交期」可以是「2026-09-30」也可以是「定金到账后 15 个工作日」，
收件箱的「交货日期」原文写「N 天」也算。这种格子只读就把约定挡在外面了，所以 `DateField(editable=True)`：
照旧是一个能打字的 `QLineEdit`，只是框尾多了那枚日历图标（点它、或按 F4 / 下箭头弹月历），点一天照样写成
`YYYY-MM-DD`、发 `date_chosen`；点框本身是把光标放进去，不弹月历；空格 / 回车 / 退格是打字，不被劫走。
哪些格子算日期由 `looks_like_date(key, label)` 判（键里带 date，或名字里带「日期 / 交期 / 时间」）——判错一格的代价
只是多一枚图标，所以宁可宽一点。下拉里要点选日期的（缺漏确认窗两遍不一样的格），`put_in_combo(box)` 把下拉的输入框
换成这一种。
"""

from __future__ import annotations

from PySide6.QtCore import QDate, QEvent, QLocale, QPoint, Qt, Signal
from PySide6.QtGui import QAction, QTextCharFormat
from PySide6.QtWidgets import (
    QApplication,
    QCalendarWidget,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from bll.widgets.theme import T
from ui.styles.loader import set_btn_role
from ui.widgets.arrow_marks import arrow_icon
from ui.widgets.line_icons import line_icon, token_color
from ui.widgets.tips import bare_placeholder

#: 写进框里的格式（与 `bll/store/order_filter._DATE_RE`、`order_ops` 校验的那个一致）
DATE_FORMAT = "yyyy-MM-dd"
#: 两枚图标的名字（悬停与读屏名都是它）
CALENDAR_NAME = "日历"
CLEAR_NAME = "清除"
TODAY_TEXT = "今天"
#: 名字里带这几个词的格子算日期（「签订日期」「交期」「订货时间」）；键里带 date 的也算（order_date / sign_date）
DATE_WORDS = ("日期", "交期", "时间")


def looks_like_date(key: str = "", label: str = "") -> bool:
    """这一格像不像一个日期：键里带 date，或名字里带 `DATE_WORDS` 里的词。只用来决定挂不挂月历图标。"""
    if "date" in str(key or "").lower():
        return True
    name = str(label or "")
    return any(word in name for word in DATE_WORDS)


class _CalendarPopup(QFrame):
    """月历小窗（`Qt.Popup`：点别处自己收）。只发信号，不碰输入框。"""

    picked = Signal(QDate)
    cleared = Signal()

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent, Qt.WindowType.Popup)
        self.setObjectName("dateFieldPopup")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(8), T.px(8), T.px(8), T.px(8))
        col.setSpacing(T.px(6))
        self.calendar = QCalendarWidget()
        self.calendar.setLocale(QLocale("zh_CN"))
        self.calendar.setFirstDayOfWeek(Qt.DayOfWeek.Monday)
        self.calendar.setGridVisible(False)
        self.calendar.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        self.calendar.setHorizontalHeaderFormat(QCalendarWidget.HorizontalHeaderFormat.ShortDayNames)
        self.calendar.clicked.connect(self.picked)
        self.calendar.activated.connect(self.picked)
        col.addWidget(self.calendar)
        keys = QHBoxLayout()
        keys.setSpacing(T.px(6))
        self.today_btn = QPushButton(TODAY_TEXT)
        set_btn_role(self.today_btn, "ghost")
        self.today_btn.clicked.connect(lambda: self.picked.emit(QDate.currentDate()))
        self.clear_btn = QPushButton(CLEAR_NAME)
        set_btn_role(self.clear_btn, "ghost")
        self.clear_btn.clicked.connect(self.cleared)
        keys.addWidget(self.today_btn)
        keys.addStretch(1)
        keys.addWidget(self.clear_btn)
        col.addLayout(keys)
        self.repaint_marks()

    def repaint_marks(self) -> None:
        """翻月箭头与周末字色跟着主题现画。"""
        for name, way in (("qt_calendar_prevmonth", "left"), ("qt_calendar_nextmonth", "right")):
            btn = self.calendar.findChild(QToolButton, name)
            if btn is not None:
                btn.setIcon(arrow_icon(way, token="text.secondary"))
        fmt = QTextCharFormat()
        fmt.setForeground(token_color("text.primary"))
        for day in (Qt.DayOfWeek.Saturday, Qt.DayOfWeek.Sunday):
            self.calendar.setWeekdayTextFormat(day, fmt)

    def changeEvent(self, event) -> None:  # noqa: N802
        if event.type() == QEvent.Type.StyleChange:
            self.repaint_marks()
        super().changeEvent(event)


class DateField(QLineEdit):
    """点选日期的输入框。`text()` 是 `YYYY-MM-DD` 或空串；`editable=True` 时也可能是人敲的一句约定。"""

    #: 人点了一天或点了清除之后发（值是新的那一串，清除时是空串）。程序 `setText`、人打字都不发
    date_chosen = Signal(str)

    def __init__(self, name: str = "", parent: QWidget | None = None, *, text: str = "",
                 editable: bool = False) -> None:
        super().__init__(parent)
        self._editable = bool(editable)
        self.setReadOnly(not self._editable)
        if not self._editable:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        if name:
            bare_placeholder(self, name)
            self.setAccessibleName(name)
        self._popup: _CalendarPopup | None = None
        self._cal_action = QAction(self)
        self._cal_action.setText(CALENDAR_NAME)             # 框尾那颗的悬停与读屏名就是动作的名字
        self._cal_action.triggered.connect(self.open_popup)
        self._clear_action = QAction(self)
        self._clear_action.setText(CLEAR_NAME)
        self._clear_action.triggered.connect(self.clear_date)
        self.addAction(self._clear_action, QLineEdit.ActionPosition.TrailingPosition)
        self.addAction(self._cal_action, QLineEdit.ActionPosition.TrailingPosition)
        self._repaint_icons()
        self.textChanged.connect(self._sync_clear)
        if text:
            self.setText(text)
        self._sync_clear(self.text())

    # ---- 值 ----

    def date(self) -> QDate:
        """框里的日期；空的或认不出的是一个无效的 QDate。"""
        return QDate.fromString(self.text().strip(), DATE_FORMAT)

    def pick(self, day: QDate) -> None:
        """选定一天（月历里点的、「今天」、测试都走这里）：写进框里、收起小窗、发 `date_chosen`。"""
        if not day.isValid():
            return
        self.setText(day.toString(DATE_FORMAT))
        self._close_popup()
        self.date_chosen.emit(self.text())

    def clear_date(self) -> None:
        """清空（框尾那枚叉、小窗里「清除」、Delete 键）。本来就空着也收起小窗，但不发信号。"""
        was = self.text()
        self.clear()
        self._close_popup()
        if was:
            self.date_chosen.emit("")

    # ---- 小窗 ----

    def open_popup(self) -> None:
        if not self.isEnabled():
            return
        if self._popup is None:
            self._popup = _CalendarPopup(self)
            self._popup.picked.connect(self.pick)
            self._popup.cleared.connect(self.clear_date)
        current = self.date()
        self._popup.calendar.setSelectedDate(current if current.isValid() else QDate.currentDate())
        self._popup.adjustSize()
        self._popup.move(self._popup_pos(self._popup.sizeHint()))
        self._popup.show()
        self._popup.calendar.setFocus()

    def _popup_pos(self, size) -> QPoint:
        """贴着框的下沿摆；屏幕下面放不下就摆到框上面，左右不出屏幕。"""
        below = self.mapToGlobal(QPoint(0, self.height()))
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return below
        area = screen.availableGeometry()
        x = max(area.left(), min(below.x(), area.right() - size.width()))
        y = below.y()
        if y + size.height() > area.bottom():
            y = self.mapToGlobal(QPoint(0, 0)).y() - size.height()
        return QPoint(x, max(area.top(), y))

    def _close_popup(self) -> None:
        if self._popup is not None and self._popup.isVisible():
            self._popup.hide()

    # ---- 交互 ----

    def mousePressEvent(self, event) -> None:  # noqa: N802
        super().mousePressEvent(event)
        # 能手敲的那一种点框是放光标，月历只由框尾那枚图标（或 F4 / 下箭头）弹
        if event.button() == Qt.MouseButton.LeftButton and not self._editable:
            self.open_popup()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        key = event.key()
        if self._editable:
            if key in (Qt.Key.Key_Down, Qt.Key.Key_F4):
                self.open_popup()
                return
            super().keyPressEvent(event)                 # 空格 / 回车 / 退格都是打字
            return
        if key in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Down, Qt.Key.Key_F4):
            self.open_popup()
            return
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.clear_date()
            return
        super().keyPressEvent(event)

    def _sync_clear(self, text: str) -> None:
        self._clear_action.setVisible(bool(str(text or "").strip()))

    def _repaint_icons(self) -> None:
        self._cal_action.setIcon(line_icon("calendar", size=T.icon_px(16), token="text.secondary"))
        self._clear_action.setIcon(line_icon("close", size=T.icon_px(14), token="text.faint"))

    def changeEvent(self, event) -> None:  # noqa: N802
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.EnabledChange):
            self._repaint_icons()
        super().changeEvent(event)


def put_in_combo(box: QComboBox, name: str = "") -> DateField:
    """把一个能自己敲的下拉的输入框换成能手敲的 `DateField`（框尾有月历图标，下拉里的选项照旧能选）。返回那个框。"""
    box.setEditable(True)
    field = DateField(name, editable=True)
    box.setLineEdit(field)
    return field
