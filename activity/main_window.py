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
            # 页面 → 壳层的反向通道（页面之间不互相持有引用）
            page.navigate.connect(self._on_page_navigate)
            page.stage_changed.connect(self._on_stage_changed)
        main_col.addWidget(self._stack, stretch=1)

        # 跳转历史（供「返回」用；上限防无限增长）
        self._history: list[tuple[str, dict | None]] = []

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

    _HISTORY_MAX = 20

    def _go(self, key: str, params: dict | None = None) -> str:
        """切到某页，可带参数。返回中文结果（AI 跳转时会把它回灌给模型）。

        `params` 缺省为 None，所以 `_go(key)` 的旧调用（含 main.py 的自检循环）
        一字不用改。
        """
        page = self._pages.get(key)
        if page is None:
            return f"没有叫「{key}」的页面"

        current = self._stack.currentWidget()
        if current is not None and current is not page:
            self._history.append((self._page_key_of(current), None))
            del self._history[:-self._HISTORY_MAX]
            if hasattr(current, "on_leave"):
                current.on_leave()

        self._stack.setCurrentWidget(page)
        self._nav.set_active(key)

        fallback = f"已打开「{getattr(page, 'page_title', key) or key}」页"
        if hasattr(page, "on_enter"):
            # 参数只由 on_enter 消化一次；这里绝不再调 apply_params
            # （2026-08-28：两处各调一次，有副作用的动作会执行两遍）
            said = page.on_enter(params)
            return said if isinstance(said, str) and said else fallback
        return fallback

    def _page_key_of(self, widget) -> str:
        for key, page in self._pages.items():
            if page is widget:
                return key
        return ""

    def _on_page_navigate(self, key: str, params) -> None:
        """页面请求跳转（PageActivity.navigate 的接收端）。"""
        self._go(key, params if isinstance(params, dict) else None)

    def _on_stage_changed(self) -> None:
        """某页改了会影响阶段完成度的数据。

        阶段条尚未落地（P1），先只刷新底栏统计；接上 stage_bar 后在这里重算。
        """
        self.refresh_footer_stats()

    def go_back(self) -> bool:
        """回到上一页。没有历史时返回 False。"""
        while self._history:
            key, params = self._history.pop()
            if key and key in self._pages:
                # 直接切，不再压历史（否则会在两页之间来回弹）
                page = self._pages[key]
                current = self._stack.currentWidget()
                if current is not None and hasattr(current, "on_leave"):
                    current.on_leave()
                self._stack.setCurrentWidget(page)
                self._nav.set_active(key)
                if hasattr(page, "on_enter"):
                    page.on_enter(params)
                return True
        return False

    def refresh_footer_stats(self) -> None:
        """底栏统计（读库失败时保持原样，不弹错打断操作）。"""
        try:
            from bll.store import db, stores

            conn = db.connect()
        except OSError:
            return
        try:
            self._footer.set_stats(stores.order_stats_text(conn))
        except Exception:  # noqa: BLE001 - 统计文案失败不该影响主流程
            pass
        finally:
            conn.close()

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
