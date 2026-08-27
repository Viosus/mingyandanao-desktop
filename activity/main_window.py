"""应用外壳（托管侧栏 + 顶栏 + 页面堆叠 + 底栏）。

改造自 D:\\GlassApp正式版\\activity\\main_window.py：去掉炉次监听/时间轴/重算等
业务逻辑，只保留壳层结构与退出确认；页面表换成 ERPF 八页。
后续里程碑在此挂接：工作线程收尾（AI 请求线程等）在 closeEvent 里等待完成。
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QHBoxLayout,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from activity.about_activity import AboutActivity
from activity.chat_activity import ChatActivity
from activity.check_activity import CheckActivity
from activity.dict_activity import DictActivity
from activity.dwg_activity import DwgActivity
from activity.kb_activity import KbActivity
from activity.orders_activity import OrdersActivity
from activity.settings_activity import SettingsActivity
from ui.styles.loader import apply_message_box_style
from ui.widgets.footer_bar import FooterBar
from ui.widgets.header_bar import HeaderBar
from ui.widgets.side_nav import SideNav


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("明之言ERPF系统 V0.1")
        self.resize(1280, 800)

        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self._nav = SideNav()
        self._nav.page_requested.connect(self._on_nav)
        root.addWidget(self._nav)

        main_col = QVBoxLayout()
        main_col.setContentsMargins(0, 0, 0, 0)
        main_col.setSpacing(0)

        self._header = HeaderBar()
        main_col.addWidget(self._header)

        self._stack = QStackedWidget()
        self._pages: dict[str, QWidget] = {
            "chat": ChatActivity(),
            "orders": OrdersActivity(),
            "check": CheckActivity(),
            "dwg": DwgActivity(),
            "dict": DictActivity(),
            "kb": KbActivity(),
            "settings": SettingsActivity(),
            "about": AboutActivity(),
        }
        for page in self._pages.values():
            self._stack.addWidget(page)
        main_col.addWidget(self._stack, stretch=1)

        self._footer = FooterBar()
        main_col.addWidget(self._footer)

        wrap = QWidget()
        wrap.setLayout(main_col)
        root.addWidget(wrap, stretch=1)

        self._go("chat")

    def _on_nav(self, key: str) -> None:
        if key == "exit":
            self._confirm_exit()
            return
        self._go(key)

    def _go(self, key: str) -> None:
        page = self._pages.get(key)
        if page is None:
            return
        self._stack.setCurrentWidget(page)
        self._nav.set_active(key)

    def set_footer_stats(self, text: str) -> None:
        self._footer.set_stats(text)

    def _confirm_exit(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("提示")
        box.setText("是否确认退出软件？")
        box.setStandardButtons(
            QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Ok
        )
        box.button(QMessageBox.StandardButton.Ok).setText("确认")
        box.button(QMessageBox.StandardButton.Cancel).setText("取消")
        apply_message_box_style(box)
        if box.exec() == QMessageBox.StandardButton.Ok:
            self.close()
