"""顶部栏。改造自 D:\\GlassApp正式版\\ui\\widgets\\header_bar.py（改抬头文案）。"""

from __future__ import annotations


from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QWidget

from bll import clock
from bll.version import APP_TITLE
from bll.widgets.theme import T


class HeaderBar(QFrame):
    def __init__(
        self,
        company_name: str = "明之言",
        app_title: str = APP_TITLE,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("headerBar")
        self.setFixedHeight(T.header_height)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(20, 0, 24, 0)
        layout.setSpacing(0)

        title = QLabel(app_title)
        title.setObjectName("headerTitle")
        layout.addWidget(title)
        layout.addStretch()

        self._clock = QLabel()
        self._clock.setObjectName("headerClock")
        layout.addWidget(self._clock)

        # 当前身份（2026-09-12 启用账号系统）。**平时不占地方**：单机模式与未启用账号时
        # 整个标签隐藏，老机器看不出任何变化；只有启用了账号的机器才显示，
        # 未登录时把原因说在这儿——「为什么我看不到价格」要在人看得见的地方回答（铁律 6）。
        self._identity = QLabel("")
        self._identity.setObjectName("headerIdentity")
        self._identity.setVisible(False)
        layout.addWidget(self._identity)

        self._company = QLabel(company_name)
        self._company.setObjectName("headerCompany")
        layout.addWidget(self._company)

        timer = QTimer(self)
        timer.timeout.connect(self._tick)
        timer.start(1000)
        self._tick()

    def set_company_name(self, name: str) -> None:
        self._company.setText(name)

    def set_identity(self, text: str, tooltip: str = "") -> None:
        """显示当前身份。传空串 = 藏起来（单机模式、账号模块未就绪）。"""
        text = str(text or "").strip()
        self._identity.setText(text + "　" if text else "")
        self._identity.setToolTip(tooltip or "")
        self._identity.setVisible(bool(text))

    def refresh_identity(self) -> None:
        """按当前账号配置刷一次。读不了账号模块就当单机模式，藏起来。"""
        try:
            from bll.auth.service import current_identity, load_auth_config

            conf = load_auth_config()
            if not bool(conf.get("enabled", False)):
                self.set_identity("")
                return
            who = current_identity(conf)
        except Exception:  # noqa: BLE001 - 顶栏画不出来不该拦住整个界面
            self.set_identity("")
            return
        if who.authenticated:
            self.set_identity(who.label, "到设置页「账号与权限」可以查看权限与重新登录")
            return
        # why_not 自己就带「到设置页「账号与权限」…」那句，别再说一遍
        self.set_identity("未登录：单价与金额不可见",
                          (who.why_not or "到设置页「账号与权限」登录。") + "　变更记录会记成本机用户。")

    def _tick(self) -> None:
        self._clock.setText(clock.now().strftime("%Y/%m/%d %H:%M:%S"))
