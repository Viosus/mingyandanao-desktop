"""左侧主导航。改造自 D:\\GlassApp正式版\\ui\\widgets\\side_nav.py（页面表换 ERPF 八页）。"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QPushButton, QVBoxLayout, QWidget

from bll.widgets.theme import T
from ui.styles.loader import set_nav_theme, wire_button_cursors
from ui.widgets.brand_logo import make_brand_logo
from ui.widgets.eye_widget import EyeWidget

NAV_ITEMS = (
    ("chat", "对话"),
    ("orders", "订单"),
    ("check", "核对"),
    ("dwg", "图纸"),
    ("dict", "词典"),
    ("kb", "记录"),
    ("settings", "设置"),
    ("exit", "退出"),
    ("about", "关于"),
)

# 页面 → 侧栏选中色维度（对话=青 订单=绿 核对=橙 图纸=紫；词典/记录跟订单绿）
_NAV_THEME = {
    "chat": "chat",
    "orders": "order",
    "check": "check",
    "dwg": "dwg",
    "dict": "order",
    "kb": "order",
    "settings": "order",
    "about": "chat",
}


class SideNav(QFrame):
    page_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("sideNav")
        self.setFixedWidth(T.sider_width)
        self._buttons: dict[str, QPushButton] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 12, 4, 12)
        layout.setSpacing(4)

        logo_wrap = QFrame()
        logo_wrap.setObjectName("navLogo")
        lw = QVBoxLayout(logo_wrap)
        lw.setContentsMargins(0, 0, 0, 0)
        lw.addWidget(make_brand_logo(), alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(logo_wrap)
        layout.addSpacing(12)

        for key, label in NAV_ITEMS:
            btn = QPushButton(label)
            btn.setCheckable(key != "exit")
            btn.clicked.connect(lambda checked=False, k=key: self._on_click(k))
            layout.addWidget(btn)
            self._buttons[key] = btn

        layout.addStretch()

        self._eye = EyeWidget()
        self._eye.setObjectName("navEye")
        layout.addWidget(self._eye, alignment=Qt.AlignmentFlag.AlignHCenter)

        wire_button_cursors(self)
        self.set_active("chat")

    def _on_click(self, key: str) -> None:
        if key == "exit":
            self.page_requested.emit("exit")
            return
        self.set_active(key)
        self.page_requested.emit(key)

    def set_active(self, key: str) -> None:
        if key not in self._buttons:
            return
        set_nav_theme(self, _NAV_THEME.get(key, "order"))
        for k, btn in self._buttons.items():
            if k == "exit":
                continue
            btn.setChecked(k == key)
