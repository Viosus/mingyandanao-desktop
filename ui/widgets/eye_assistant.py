"""眼睛助手：可拖动、会说话、有状态的 AI 向导。

定位（2026-08-28 用户反馈第 3 条「左下角的眼睛互动感太弱，也不能调位置」、
第 5 条「切到词典/话术库时眼睛需要作为 AI 小助手起指引作用」）。

v0.1 的眼睛是侧栏里一个只会转眼珠的装饰件。这一版给它三样东西：

1. **能拖**：拖到任意位置，松手吸附最近的角，位置存进 ui.yaml，下次还在那儿。
2. **会说话**：切到陌生页面时冒一个气泡讲三句以内的人话，带「知道了 / 别再提示」。
   看过的页面记在 `ui.yaml` 的 `eye.seen` 里，不重复啰嗦。
3. **有状态**：闲着 / 在想 / 在说 / 出错 —— 一眼看出 AI 在干什么。

几个实现上的坑（都踩过）：
- **不能放进布局**：放在 QVBoxLayout 里 `move()` 会被下一次布局复位。所以它是
  MainWindow 中央控件的**无布局子控件**，靠 `raise_()` 浮在最上层。
- **圆外要能点穿**：方形控件盖在内容上，不设遮罩的话四个角会吃掉点击。
  用 `setMask` 切成圆形。
- **窗口缩放要钳位**：不钳的话缩小窗口后眼睛跑到可视区外，再也点不着。
- **颜色一律读 token**：v0.1 在 paintEvent 里硬编码了三处 QColor，切浅色主题时
  眼睛还是深色的。
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPoint, QPointF, QRect, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QPainter, QPainterPath, QRegion
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from bll.widgets.theme import T, tokens

#: 状态 → (外圈色 token, 中文说明)。纯文字，不用图形记号（铁律 5）。
_STATES = {
    "idle": ("accent.primary", ""),
    "thinking": ("state.warn", "正在想…"),      # 黄：与常态橙拉开，一眼看出它在忙
    "speaking": ("accent.primary", "正在回答"),  # 原 state.ok 绿圈（2026-09-15 界面退绿）
    "alert": ("state.error", "有问题要看"),
    "busy": ("state.warn", "正在忙"),
}

#: 吸附角
_CORNERS = ("bl", "br", "tl", "tr")


class EyeAssistant(QWidget):
    """浮在界面上的眼睛。父控件应是 MainWindow 的中央控件（无布局）。"""

    #: 用户点了眼睛（壳层接它去展开对话）
    clicked = Signal()
    #: 气泡里的动作被点了（如「知道了」「别再提示」）
    bubble_action = Signal(str)
    #: 右键菜单里的动作（hide / reset_tips），壳层负责真正执行并存配置
    menu_action = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("eyeAssistant")
        self.setFixedSize(T.px(44), T.px(44))
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        # 2026-09-23 起点它是**选功能**（头上冒四个泡），不再是「开对话」
        self.setToolTip("点我选功能：对话、格式、核对、工作台。拖我换位置")

        self._angle = 0.6
        self._offset = 0.0
        self._state = "idle"
        self._drag_from: QPoint | None = None
        self._moved = False
        self._corner = "br"          # 默认右下（左下角是对话输入框，见 main_window）
        self._margin = (T.px(16), T.px(96))
        self._bubble: EyeBubble | None = None
        #: 挂在它身上、要跟着它走的那几层（四个泡的菜单等）。**只此一份清单**——
        #: 原先「气泡跟着走」这句话在 reposition 与 mouseMoveEvent 里各写了一遍，
        #: 再加一层就成了三处，改一处漏两处是迟早的事（2026-09-23）。
        self._popups: list[QWidget] = []

        # 圆外点击穿透：不设遮罩的话方形四角会吃掉下层内容的点击
        self._apply_mask()

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._track_cursor)
        self._timer.start(60)

    def attach_popup(self, widget: QWidget) -> None:
        """让某一层跟着眼睛走（它得有 `point_at(eye)`）。壳层建好四个泡之后调一次。"""
        if widget is not None and widget not in self._popups:
            self._popups.append(widget)

    def _follow_popups(self) -> None:
        """眼睛挪了：把跟着它的那几层重新摆一遍。露着的才摆。"""
        if self._bubble is not None:
            self._bubble.point_at(self)
        for widget in self._popups:
            try:
                # 判 isHidden 不判 isVisible：窗口还没 show 的时候后者恒为假
                if not widget.isHidden():
                    widget.point_at(self)
            except RuntimeError:
                pass        # 控件已经销毁（关窗时）

    def _apply_mask(self) -> None:
        path = QPainterPath()
        path.addEllipse(0, 0, self.width(), self.height())
        self.setMask(QRegion(path.toFillPolygon().toPolygon()))

    # ---------------------------------------------------------------- 状态

    def set_state(self, state: str) -> None:
        """idle / thinking / speaking / alert / busy。认不出的状态回落 idle。"""
        self._state = state if state in _STATES else "idle"
        self.update()

    def state(self) -> str:
        return self._state

    def set_look(self, angle: float) -> None:
        """让它看向某个方向（弧度）。AI 流式输出时看向对话栏。"""
        self._angle = angle
        self._offset = 1.0
        self.update()

    def look_at(self, widget: QWidget) -> None:
        """看向某个控件（比记弧度直观）。"""
        if widget is None or not widget.isVisible():
            return
        target = widget.mapToGlobal(widget.rect().center())
        here = self.mapToGlobal(self.rect().center())
        dx, dy = target.x() - here.x(), target.y() - here.y()
        if math.hypot(dx, dy) >= 1.0:
            self.set_look(math.atan2(dy, dx))

    def _track_cursor(self) -> None:
        # 拖动中或正在说话时不追鼠标（那时它该看着该看的地方）
        if not self.isVisible() or self._drag_from is not None:
            return
        if self._state in ("thinking", "speaking"):
            return
        center = self.mapToGlobal(self.rect().center())
        gp = QCursor.pos()
        dx, dy = gp.x() - center.x(), gp.y() - center.y()
        dist = math.hypot(dx, dy)
        if dist < 1.0:
            return
        self._angle = math.atan2(dy, dx)
        self._offset = min(1.0, dist / 240.0)
        self.update()

    # ---------------------------------------------------------------- 位置

    def set_corner(self, corner: str, margin: tuple[int, int] | None = None) -> None:
        self._corner = corner if corner in _CORNERS else "br"
        if margin:
            self._margin = (int(margin[0]), int(margin[1]))
        self.reposition()

    def corner(self) -> str:
        return self._corner

    def margin(self) -> tuple[int, int]:
        return self._margin

    def reposition(self) -> None:
        """按当前吸附角摆好。父控件尺寸变了也调这个（否则会跑到可视区外）。"""
        parent = self.parentWidget()
        if parent is None:
            return
        mx, my = self._margin
        w, h = self.width(), self.height()
        pw, ph = parent.width(), parent.height()
        x = mx if self._corner in ("bl", "tl") else max(0, pw - w - mx)
        y = my if self._corner in ("tl", "tr") else max(0, ph - h - my)
        # 钳位：窗口缩小后不许跑到可视区外，否则再也点不着
        x = max(0, min(x, max(0, pw - w)))
        y = max(0, min(y, max(0, ph - h)))
        self.move(x, y)
        self.raise_()
        self._follow_popups()

    def _nearest_corner(self) -> str:
        parent = self.parentWidget()
        if parent is None:
            return self._corner
        cx = self.x() + self.width() / 2
        cy = self.y() + self.height() / 2
        left = cx < parent.width() / 2
        top = cy < parent.height() / 2
        return ("tl" if left else "tr") if top else ("bl" if left else "br")

    def _margin_for(self, corner: str) -> tuple[int, int]:
        """当前落点相对某个角的实际边距。

        用户反馈第 18 条：「小眼睛没法放在除了四个角之外其他的位置」。
        根子在这里——松手时只更新了吸附角，**边距从来没跟着更新过**
        （实测用户的 ui.yaml 里 corner 变了 offset 一直是 16,16），
        所以不管拖到哪儿都会弹回四个角之一。

        现在改成「锚在最近的角 + 记住到那个角的真实距离」：
        任意位置都能停，而窗口缩放时仍有一个明确的参照点，
        `reposition()` 的钳位逻辑一个字不用改。
        """
        parent = self.parentWidget()
        if parent is None:
            return self._margin
        w, h = self.width(), self.height()
        mx = self.x() if corner in ("bl", "tl") else parent.width() - self.x() - w
        my = self.y() if corner in ("tl", "tr") else parent.height() - self.y() - h
        return (max(0, int(mx)), max(0, int(my)))

    # ---------------------------------------------------------------- 交互

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_from = event.position().toPoint()
            self._moved = False
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_from is None:
            return
        delta = event.position().toPoint() - self._drag_from
        if not self._moved and delta.manhattanLength() < 4:
            return          # 手抖不算拖动，否则点一下就被当成拖
        self._moved = True
        self.move(self.pos() + delta)
        self._follow_popups()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        was_drag = self._moved
        self._drag_from = None
        self._moved = False
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        if was_drag:
            # 松手停在原地：锚到最近的角，边距取**实际落点**算出来的距离
            self._corner = self._nearest_corner()
            self._margin = self._margin_for(self._corner)
            self.reposition()
            self._save_position()
        elif event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        """右键菜单（用户反馈第 18 条：点它没有任何功能，也没法让它别出现）。"""
        self.show_menu(event.globalPos())

    def show_menu(self, at=None):
        """把右键菜单真的弹出来。`at` 缺省是眼睛自己的中心。

        单拆出来是为了**让它进得了闸门**：`main.py --selftest` 与
        `tools/win7_click_sweep.py` 那两关是按「对象 + 方法名」去 exec 菜单的，
        而 `contextMenuEvent` 要一个事件对象，喂不进去——于是这个菜单从 2026-08-28
        建起来那天起就没被任何一关真正 exec 过（2026-09-23 对抗式复核点出来的）。
        Win7 那次事故（PySide2 上 `QMenu.exec` 别名丢了 self，一点就访问违例）
        栽的正是「菜单从没被真正 exec 过」。
        """
        from PySide6.QtWidgets import QMenu

        menu = QMenu(self)
        # 「打开对话」原先发的是 clicked，而 2026-09-23 起 clicked 是「冒四个泡」
        # ——那样这一条就成了「打开对话」却冒出一列泡，说的和做的不是一回事。
        # 现在它是一条真的快捷方式：直接开那个小对话框。
        menu.addAction("打开小对话框", lambda: self.menu_action.emit("chat"))
        menu.addAction("回到左下角", lambda: self._snap_to("bl"))
        menu.addAction("回到右下角", lambda: self._snap_to("br"))
        menu.addSeparator()
        menu.addAction("重新显示各页引导", lambda: self.menu_action.emit("reset_tips"))
        menu.addAction("不显示眼睛助手", lambda: self.menu_action.emit("hide"))
        menu.exec(at if at is not None else self.mapToGlobal(self.rect().center()))
        return menu

    def _snap_to(self, corner: str) -> None:
        self.set_corner(corner, (16, 16))
        self._save_position()

    def _save_position(self) -> None:
        try:
            from bll.config import update_ui_config

            update_ui_config(eye={"corner": self._corner,
                                  "offset": list(self._margin)})
        except Exception:  # noqa: BLE001 - 存不下不该影响使用
            pass

    # ---------------------------------------------------------------- 气泡

    def say(self, text: str, *, actions: tuple[tuple[str, str], ...] = ()) -> None:
        """冒个气泡说句话。`actions` 是 ((按钮文字, 动作名), …)。"""
        parent = self.parentWidget()
        if parent is None or not text.strip():
            return
        self.hush()
        self._bubble = EyeBubble(text, actions, parent)
        self._bubble.acted.connect(self._on_bubble_acted)
        self._bubble.point_at(self)
        self._bubble.show()
        self._bubble.raise_()
        self.raise_()
        self.set_state("speaking")

    def hush(self) -> None:
        """收起气泡。"""
        if self._bubble is not None:
            self._bubble.setParent(None)     # 先断父子，否则残影还在
            self._bubble.deleteLater()
            self._bubble = None
        if self._state == "speaking":
            self.set_state("idle")

    def is_talking(self) -> bool:
        return self._bubble is not None

    def _on_bubble_acted(self, action: str) -> None:
        self.hush()
        self.bubble_action.emit(action)

    # ---------------------------------------------------------------- 绘制

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect()
        cx, cy = rect.center().x(), rect.center().y()
        tk = tokens()

        # 外圈：颜色跟状态走（v0.1 这里硬编码了 QColor，切浅色主题时不跟着变）
        ring_token, _zh = _STATES.get(self._state, _STATES["idle"])
        p.setBrush(QColor(tk.get(ring_token, tk["accent.primary"])))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(rect.adjusted(1, 1, -1, -1))

        # 白虹膜与黑瞳孔同向偏移；瞳孔偏移更大，形成「整眼在看」的效果
        scale = max(0.25, self._offset)
        cos_a, sin_a = math.cos(self._angle), math.sin(self._angle)
        r = min(rect.width(), rect.height())
        iris_r = r * 0.27
        pupil_r = r * 0.12
        wx = cx + r * 0.09 * scale * cos_a
        wy = cy + r * 0.09 * scale * sin_a
        px = cx + r * 0.14 * scale * cos_a
        py = cy + r * 0.14 * scale * sin_a

        p.setBrush(QColor(tk.get("text.primary", "#e8edf4")))
        p.drawEllipse(QPointF(wx, wy), iris_r, iris_r)
        p.setBrush(QColor(tk.get("bg.app", "#05070c")))
        p.drawEllipse(QPointF(px, py), pupil_r, pupil_r)
        p.end()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._apply_mask()


class EyeBubble(QFrame):
    """眼睛旁边的说话气泡。纯文字，带指向小三角。"""

    acted = Signal(str)

    #: 三角的边长
    _TAIL = 8

    def __init__(self, text: str, actions: tuple[tuple[str, str], ...],
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("eyeBubble")
        self._tail_side = "left"

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(14), T.px(10), T.px(14), T.px(10))
        col.setSpacing(T.px(8))

        label = QLabel(text)
        label.setObjectName("eyeBubbleText")
        label.setWordWrap(True)
        label.setMaximumWidth(T.px(300))
        col.addWidget(label)

        if actions:
            row = QHBoxLayout()
            row.setSpacing(T.px(8))
            row.addStretch()
            for caption, action in actions:
                btn = QPushButton(caption)
                btn.setObjectName("eyeBubbleBtn")
                btn.clicked.connect(lambda _=False, a=action: self.acted.emit(a))
                row.addWidget(btn)
            col.addLayout(row)

        from ui.styles.loader import wire_button_cursors

        wire_button_cursors(self)
        self.adjustSize()

    def point_at(self, eye: QWidget) -> None:
        """摆到眼睛旁边。**优先放在窗口内侧**——放外面就看不见了。"""
        parent = self.parentWidget()
        if parent is None:
            return
        self.adjustSize()
        w, h = self.width(), self.height()
        eye_rect = QRect(eye.pos(), eye.size())

        # 眼睛在左半边就把气泡放右侧，反之放左侧
        if eye_rect.center().x() < parent.width() / 2:
            x = eye_rect.right() + self._TAIL + T.px(4)
            self._tail_side = "left"
        else:
            x = eye_rect.left() - w - self._TAIL - T.px(4)
            self._tail_side = "right"
        y = eye_rect.center().y() - h // 2

        # 钳进可视区
        x = max(T.px(4), min(x, max(T.px(4), parent.width() - w - T.px(4))))
        y = max(T.px(4), min(y, max(T.px(4), parent.height() - h - T.px(4))))
        self.move(x, y)
