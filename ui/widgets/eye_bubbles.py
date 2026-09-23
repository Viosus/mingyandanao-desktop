"""点一下眼睛，它头上冒出来的那四个泡（2026-09-23 用户拍板）。

用户原话：「单击它的时候它头上会冒出四个泡，对话、格式、核对、工作台，点击就可以使用功能。」

在此之前点眼睛只有一件事可做——展开对话栏（`main_window._on_eye_clicked`），
而 v0.2 起对话栏本来就常驻展开，于是那一下**界面上什么都不变**，看着像点了个死物
（用户反馈第 18 条就是这么来的，当时只补了一句气泡文案）。现在点它是**选功能**。

五条口径：

1. **不是 QMenu**。这里只要四个按钮，用不着菜单的任何特性；用普通控件顺带绕开
   `main.py --selftest` 的菜单闸门与 Win7 那条 `QMenu.exec_` 雷区（CLAUDE.md Win7 那条：
   PySide2 里 `exec_` 是 staticmethod，别名打歪了直接访问违例）。
2. **父控件是眼睛的爹，不是眼睛自己**。眼睛 44×44 且带圆形遮罩（`setMask`），
   挂在它身上的东西会被那个遮罩一起裁掉。说话气泡 `EyeBubble` 早就是这么摆的。
3. **顺序照用户说的来**：对话、格式、核对、工作台，从上往下。不按「最常用的离眼睛最近」
   重排——他一句话里列的顺序就是他脑子里的顺序，聪明的重排只会让人对不上号。
4. **摆不下就往下摆**。眼睛拖到窗口顶上时「头上」没地方，这时改摆在它下面并钳进可视区
   ——泡跑到窗口外面等于没冒（同 `EyeBubble.point_at` 的口径）。
5. **点别处收起来**，但**弹出层开着时不收**：人从泡上点开一个菜单或文件窗，
   底下这一层不能先没了（同 `chat_activity._collapse_after_hover` 那条护栏）。
   只在泡露着的时候往 QApplication 上挂过滤器，收起就摘掉，且只看鼠标按下。

纯文字，无 emoji 无象形字符（铁律 5）。零业务逻辑：它只发一个 key 出去，干什么由壳层决定。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QRect, Qt, Signal
from PySide6.QtWidgets import QApplication, QPushButton, QVBoxLayout, QWidget

from bll.widgets.theme import T

#: 四个泡：(key, 泡上的字, 悬停时的一句说明)。
#: **前三个 key 与壳层的页面 key 一致**（chat / format / check）——小浮层借的就是那几页的
#: 控件，key 对不上就借错东西；`workbench` 不是某一页，是「回到完整的工作界面」。
#:
#: 为什么这张表写在代码里而不是 config（铁律 4 的边界）：每一条都硬接着一段代码
#: （借哪一页的哪几件控件、点了之后干什么），配置里改一个字并不会改行为——
#: 「旋钮转了没反应比没有旋钮糟」。真正是限值的那一项（浮层多大）才进 ui.yaml。
BUBBLES: tuple[tuple[str, str, str], ...] = (
    ("chat", "对话", "开一个小对话框：文件拖进去、问它，做好的文件也直接给你"),
    ("format", "格式", "开一个小转格式框：放文件、选转成什么格式、改转换规则"),
    ("check", "核对", "开一个小核对框：两个框各放一份，点核对出报告"),
    ("workbench", "工作台", "收起浮层，回到完整的工作界面"),
)


class EyeBubbleMenu(QWidget):
    """眼睛头上那一列泡。父控件应与眼睛同一个（主窗口的中央控件）。"""

    #: 点了哪个泡（值取 BUBBLES 的 key）
    picked = Signal(str)

    #: 泡与眼睛之间、泡与泡之间的空
    _GAP = 8

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("eyeBubbleMenu")
        self._filtering = False
        #: 冲着哪只眼睛冒的。**点在它身上不算「点了别处」**——眼睛自己会切换，
        #: 这边再收一次的话，「点眼睛收起来」会变成「收起来又立刻冒出来」。
        self._eye: QWidget | None = None

        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(T.px(self._GAP))

        self._buttons: list[QPushButton] = []
        for key, caption, tip in BUBBLES:
            btn = QPushButton(caption, self)
            btn.setObjectName("eyeBubbleKey")
            btn.setProperty("bubbleKey", key)
            btn.setToolTip(tip)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, k=key: self._pick(k))
            col.addWidget(btn)
            self._buttons.append(btn)

        self.adjustSize()

    # ---------------------------------------------------------------- 对外

    def buttons(self) -> list[QPushButton]:
        """四个泡本身（自检与用例要看上面写的字）。"""
        return list(self._buttons)

    @staticmethod
    def keys() -> list[str]:
        return [key for key, _caption, _tip in BUBBLES]

    def point_at(self, eye: QWidget) -> None:
        """摆到眼睛头上。上面挤不下就摆到它脚下，两种情形都钳进可视区。"""
        parent = self.parentWidget()
        if parent is None or eye is None:
            return
        self.adjustSize()
        w, h = self.width(), self.height()
        eye_rect = QRect(eye.pos(), eye.size())
        gap = T.px(self._GAP)

        x = eye_rect.center().x() - w // 2
        y = eye_rect.top() - h - gap
        if y < gap:
            # 眼睛贴着窗口顶：头上没地方了，改摆在它脚下
            y = eye_rect.bottom() + gap
        x = max(T.px(4), min(x, max(T.px(4), parent.width() - w - T.px(4))))
        y = max(T.px(4), min(y, max(T.px(4), parent.height() - h - T.px(4))))
        self.move(x, y)

    def show_at(self, eye: QWidget) -> None:
        self._eye = eye
        self.point_at(eye)
        self.show()
        self.raise_()
        self._watch_outside(True)

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt 的名字
        self._watch_outside(False)
        super().hideEvent(event)

    # ---------------------------------------------------------------- 内部

    def _pick(self, key: str) -> None:
        self.hide()
        self.picked.emit(key)

    def _watch_outside(self, on: bool) -> None:
        """只在泡露着的时候盯着「点了别处」。收起就摘掉——常驻的应用级过滤器要不得。"""
        app = QApplication.instance()
        if app is None or on == self._filtering:
            return
        if on:
            app.installEventFilter(self)
        else:
            app.removeEventFilter(self)
        self._filtering = on

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt 的名字
        if event.type() != QEvent.Type.MouseButtonPress or not self.isVisible():
            return False
        app = QApplication.instance()
        if app is not None and (app.activePopupWidget() is not None
                                or app.activeModalWidget() is not None):
            # 人从泡上点开了菜单或对话框，这一层不能先没了
            return False
        if not isinstance(obj, QWidget):
            # **真鼠标按下时第一个收到事件的是 QWidgetWindow（QWindow，不是 QWidget）**。
            # 照着它去找爹一个也找不着，于是「点在泡上」会被当成「点了别处」，
            # 按下那一刻泡就没了，松手时那颗按钮已经不在，clicked 永远不发
            # ——四个泡点哪个都没反应，而 `btn.click()` 写的用例照样全绿
            # （它不经过应用级过滤器）。这一下等会儿还会以 QWidget 的身份再来一趟，
            # 到那时再判。2026-09-23 对抗式复核实跑逮到，`test_eye_dock_offscreen`
            # 里那条走窗口的用例钉着。
            return False
        widget = obj
        while widget is not None:
            if widget is self or (self._eye is not None and widget is self._eye):
                return False
            widget = widget.parentWidget()
        self.hide()
        return False        # 不吃掉这一下：人点的是下面那个控件，该照常生效
