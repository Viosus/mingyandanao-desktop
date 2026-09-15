"""设置页：**只放能调的东西**（用户反馈第 11 条）。

v0.1 的设置页是一张只读信息表（数据盘状态、模型配置、CAD 通道状态…），
用户反馈「设置中的信息很多都可以放到关于，设置只放一些可以调的东西就行」。
现在按这条重做，五组：

    外观    深色/浅色、字号、字体 —— 改动即时生效
    数据源  客户资料文件夹（可链接多个、可停用、可立即扫描）
    账号    登录/登出/切换
    模型    文本/视觉模型切换、演示模式开关
    CAD 通道 转换器路径（自动查找 / 手选）、测试转换 —— 2026-09-08「通道没有打通」后加
    高级    数据盘位置与归档开关

CAD 通道状态、数据口径声明、库统计、版本、文档入口这些**只能看不能改**的，
全部挪到关于页。

两条安全口径（别放宽）：
- **key 只读打码，界面里不给编辑**。`bll/config.py` 的白名单只允许写 `ui.yaml`，
  含 API key 的 `llm.yaml` 与含 cloud_secret 的 `auth.yaml` 程序永远不写。
- **客户资料源是只读的**：这里只管「链接/停用/取消链接」，取消链接不删任何文件，
  也不删已入库的单据。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from activity._base import PageActivity
from bll.widgets.theme import T
from ui.widgets.flow_label import FlowLabel
from ui.styles.loader import (
    apply_message_box_style,
    mark_panel,
    set_btn_role,
    wire_button_cursors,
)

_SECTIONS = (
    ("appearance", "外观"),
    ("sources", "数据源"),
    ("account", "账号"),
    ("model", "模型"),
    ("cad", "CAD 通道"),
    ("advanced", "高级"),
)

_FONT_SCALES = (("小", 0.9), ("标准", 1.0), ("大", 1.15), ("特大", 1.3))


def _mask_key(key: str) -> str:
    """key 只显示可辨识度：前 4 后 2，中间打码；未配置如实说。

    **界面里永远不给编辑 key**——含密钥的配置只能手工改 config/llm.yaml。
    """
    key = (key or "").strip()
    if not key or key.startswith("TODO"):
        return "未配置"
    if len(key) <= 8:
        return "已配置（••••）"
    return f"已配置（{key[:4]}••••{key[-2:]}）"


class SettingsActivity(PageActivity):
    page_key = "settings"
    theme_key = "order"
    page_title = "设置"

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)

        head = QHBoxLayout()
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        head.addWidget(title)
        head.addStretch()
        more = QLabel("只列可调项；版本、数据口径、CAD 通道状态等在「关于」页")
        more.setProperty("class", "infoText")
        head.addWidget(more)
        layout.addLayout(head)

        body = QHBoxLayout()
        body.setSpacing(16)

        # 左侧二级导航。2026-08-29 从裸 QVBoxLayout 换成 NavRail（QFrame）：
        # 裸布局没有容器，既没地方挂收起按钮（第 3 条），也没有自己的底色（第 5 条）。
        from ui.widgets.nav_rail import NavRail

        self._nav = NavRail(list(_SECTIONS), caption="收起设置分组", min_width=120)
        self._nav.selected.connect(self.show_section)
        self._nav_buttons = self._nav.buttons
        body.addWidget(self._nav)

        self._stack = QStackedWidget()
        self._pages_by_key: dict[str, QWidget] = {}
        for key, _label in _SECTIONS:
            page = getattr(self, f"_build_{key}")()
            self._pages_by_key[key] = page
            self._stack.addWidget(page)
        body.addWidget(self._stack, stretch=1)
        layout.addLayout(body, stretch=1)

        self._hint = QLabel("")
        self._hint.setProperty("class", "infoText")
        self._hint.setWordWrap(True)
        layout.addWidget(self._hint)

        wire_button_cursors(self)
        self.show_section("appearance")

    def show_section(self, key: str) -> None:
        page = self._pages_by_key.get(key)
        if page is None:
            return
        self._stack.setCurrentWidget(page)
        for k, btn in self._nav_buttons.items():
            btn.setChecked(k == key)

    def apply_params(self, params: dict) -> str:
        """AI 或提示条跳过来时定位到某一组。"""
        focus = str(params.get("focus") or "").strip()
        if not focus:
            return "已打开设置页。"
        if focus not in self._pages_by_key:
            names = "、".join(label for _k, label in _SECTIONS)
            return f"设置页没有「{focus}」这一组，只有：{names}。"
        self.show_section(focus)
        label = dict(_SECTIONS)[focus]
        return f"已打开设置页的「{label}」。"

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.refresh()

    def refresh(self) -> None:
        self._refresh_sources()
        self._refresh_account()
        self._refresh_model()
        self._refresh_cad()
        self._refresh_advanced()

    # ------------------------------------------------------------ 外观

    def _build_appearance(self) -> QWidget:
        page, grid = _panel("外观")

        self._theme_box = QComboBox()
        self._theme_box.addItem("深色（工控绿黑）", "dark")
        self._theme_box.addItem("浅色", "light")
        self._theme_box.currentIndexChanged.connect(self._on_appearance_changed)
        grid.addWidget(_label("主题"), 0, 0)
        grid.addWidget(self._theme_box, 0, 1)

        self._scale_box = QComboBox()
        for label, value in _FONT_SCALES:
            self._scale_box.addItem(label, value)
        self._scale_box.currentIndexChanged.connect(self._on_appearance_changed)
        grid.addWidget(_label("字号"), 1, 0)
        grid.addWidget(self._scale_box, 1, 1)

        self._font_box = QComboBox()
        self._font_box.addItem("跟随系统（自动挑中文字体）", "")
        for name in ("Microsoft YaHei", "微软雅黑", "PingFang SC", "SimHei", "Noto Sans CJK SC"):
            self._font_box.addItem(name, name)
        self._font_box.currentIndexChanged.connect(self._on_appearance_changed)
        grid.addWidget(_label("字体"), 2, 0)
        grid.addWidget(self._font_box, 2, 1)

        # 眼睛助手（用户反馈第 18 条：没有选项让它不要出现）。
        # `eye.enabled` 这个配置项一直存在，但设置页 grep「eye」零命中
        # ——也就是说改配置文件才关得掉，界面上没有任何入口。
        self._eye_box = QComboBox()
        self._eye_box.addItem("显示", True)
        self._eye_box.addItem("不显示", False)
        self._eye_box.currentIndexChanged.connect(self._on_eye_changed)
        grid.addWidget(_label("眼睛助手"), 3, 0)
        grid.addWidget(self._eye_box, 3, 1)

        self._eye_corner_box = QComboBox()
        for label, value in (("左下角", "bl"), ("右下角", "br"),
                             ("左上角", "tl"), ("右上角", "tr")):
            self._eye_corner_box.addItem(label, value)
        self._eye_corner_box.currentIndexChanged.connect(self._on_eye_changed)
        grid.addWidget(_label("眼睛吸附角"), 4, 0)
        grid.addWidget(self._eye_corner_box, 4, 1)

        note = QLabel(
            "改动即时生效并写入配置。浅色主题下工控绿会压得比较暗（白底上的亮绿"
            "对比度不够），这是刻意为之——浅色不如深色精致，但看得清。"
            "眼睛可以直接拖到任意位置，这里选的是它靠哪个角；右键眼睛也有同样的选项。")
        note.setProperty("class", "infoText")
        note.setWordWrap(True)
        grid.addWidget(note, 5, 0, 1, 2)

        self._load_appearance()
        return page

    def _load_appearance(self) -> None:
        """从配置回填（**回填期间不触发保存**，否则会把缺省值写回去）。"""
        from bll.config import load_ui_config

        cfg = load_ui_config() or {}
        eye = cfg.get("eye") or {}
        self._loading_appearance = True
        try:
            _select_by_data(self._theme_box, str(cfg.get("theme") or "dark"))
            _select_by_data(self._scale_box, float(cfg.get("font_scale") or 1.0))
            _select_by_data(self._font_box, str(cfg.get("font_family") or ""))
            _select_by_data(self._eye_box, bool(eye.get("enabled", True)))
            _select_by_data(self._eye_corner_box, str(eye.get("corner") or "bl"))
        finally:
            self._loading_appearance = False

    def _on_eye_changed(self) -> None:
        """存眼睛的开关与吸附角，并**当场生效**——不用重启。"""
        if getattr(self, "_loading_appearance", False):
            return
        from bll.config import update_ui_config

        try:
            update_ui_config(eye={"enabled": bool(self._eye_box.currentData()),
                                  "corner": str(self._eye_corner_box.currentData())})
        except OSError as exc:
            self._hint.setText(f"眼睛助手的设置存不下来：{exc}")
            return
        window = self.window()
        reload = getattr(window, "_load_eye_position", None)
        if callable(reload):
            reload()
        self._hint.setText("眼睛助手的设置已更新。")

    def _on_appearance_changed(self) -> None:
        if getattr(self, "_loading_appearance", False):
            return
        from bll.config import update_ui_config

        theme = self._theme_box.currentData()
        scale = self._scale_box.currentData()
        family = self._font_box.currentData()
        try:
            update_ui_config(theme=theme, font_scale=scale, font_family=family)
        except OSError as exc:
            self._hint.setText(f"外观设置存不下来：{exc}")
            return

        from PySide6.QtWidgets import QApplication

        from ui.styles.loader import reload_app_styles

        reload_app_styles(QApplication.instance(), from_config=True)
        window = self.window()
        if hasattr(window, "refresh_theme"):
            window.refresh_theme()
        self._hint.setText("外观已更新。")

    # ------------------------------------------------------------ 数据源

    def _build_sources(self) -> QWidget:
        page = QFrame()
        mark_panel(page)
        col = QVBoxLayout(page)
        col.setContentsMargins(14, 10, 14, 12)
        col.setSpacing(8)

        cap = QLabel("客户资料文件夹")
        cap.setProperty("class", "formSectionTitle")
        col.addWidget(cap)

        note = QLabel(
            "把客户资料所在的文件夹链接进来，料单、合同、图纸就能直接从里面取。"
            "可以链接多个。系统只读扫描，永远不往这些目录里写东西。")
        note.setProperty("class", "infoText")
        note.setWordWrap(True)
        col.addWidget(note)

        self._source_list = QListWidget()
        self._source_list.setObjectName("sourceList")
        col.addWidget(self._source_list, stretch=1)

        row = QHBoxLayout()
        row.setSpacing(8)
        add = QPushButton("链接文件夹")
        set_btn_role(add, "primary")
        add.clicked.connect(self._add_source)
        row.addWidget(add)

        self._scan_btn = QPushButton("立即扫描")
        set_btn_role(self._scan_btn, "ghost")
        self._scan_btn.clicked.connect(self._scan_selected)
        row.addWidget(self._scan_btn)

        self._toggle_btn = QPushButton("停用/启用")
        set_btn_role(self._toggle_btn, "ghost")
        self._toggle_btn.clicked.connect(self._toggle_selected)
        row.addWidget(self._toggle_btn)

        unlink = QPushButton("取消链接")
        set_btn_role(unlink, "fail")
        unlink.setToolTip("只解除链接，不删任何文件，也不删已入库的单据")
        unlink.clicked.connect(self._unlink_selected)
        row.addWidget(unlink)
        row.addStretch()
        col.addLayout(row)

        self._source_hint = QLabel("")
        self._source_hint.setProperty("class", "infoText")
        self._source_hint.setWordWrap(True)
        col.addWidget(self._source_hint)
        return page

    def _refresh_sources(self) -> None:
        from bll.sources.store import load_data_sources
        from bll.store import db

        self._source_list.clear()
        try:
            conn = db.connect()
        except OSError as exc:
            self._source_hint.setText(f"打不开数据库：{exc}")
            return
        try:
            sources = load_data_sources(conn)
        finally:
            conn.close()

        for s in sources:
            who = f"（{s.customer_name}）" if s.customer_name else ""
            item = QListWidgetItem(f"{s.label}{who}　·　{s.root_path}　·　{s.status_text()}")
            item.setData(Qt.ItemDataRole.UserRole, s.id)
            self._source_list.addItem(item)
        self._source_hint.setText(
            f"已链接 {len(sources)} 个文件夹。" if sources
            else "还没有链接任何文件夹。链接之后，单据可以直接从文件夹里拖进对话。")

    def _selected_source_id(self) -> int | None:
        item = self._source_list.currentItem()
        if item is None:
            self._source_hint.setText("请先在上面选中一个文件夹。")
            return None
        return int(item.data(Qt.ItemDataRole.UserRole))

    def _add_source(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择客户资料文件夹")
        if not folder:
            return
        from bll.sources.store import add_data_source
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            self._source_hint.setText(f"打不开数据库：{exc}")
            return
        try:
            add_data_source(conn, folder)
        finally:
            conn.close()
        self._refresh_sources()
        self._source_hint.setText(
            f"已链接「{Path(folder).name}」。点「立即扫描」看看里面有什么单据。")
        self.notify_stage_changed()

    def _scan_selected(self) -> None:
        source_id = self._selected_source_id()
        if source_id is None:
            return
        from bll.sources.scanner import scan_folder
        from bll.sources.store import load_data_sources, mark_scanned
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            self._source_hint.setText(f"打不开数据库：{exc}")
            return
        try:
            target = [s for s in load_data_sources(conn) if s.id == source_id]
            if not target:
                self._source_hint.setText("这个文件夹已经不在列表里了。")
                return
            # 扫描可能要几十秒（共享盘），先把状态说清楚再动手
            self._source_hint.setText("正在扫描……共享盘上可能要等一会儿。")
            self._source_hint.repaint()
            result = scan_folder(target[0].root_path, conn=conn, source_id=source_id)
            mark_scanned(conn, source_id, result.summary_text())
        finally:
            conn.close()
        self._refresh_sources()
        self._source_hint.setText(result.summary_text())

    def _toggle_selected(self) -> None:
        source_id = self._selected_source_id()
        if source_id is None:
            return
        from bll.sources.store import load_data_sources, set_source_enabled
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            self._source_hint.setText(f"打不开数据库：{exc}")
            return
        try:
            target = [s for s in load_data_sources(conn) if s.id == source_id]
            if not target:
                return
            set_source_enabled(conn, source_id, not target[0].enabled)
            now = "启用" if not target[0].enabled else "停用"
        finally:
            conn.close()
        self._refresh_sources()
        self._source_hint.setText(f"已{now}。")

    def _unlink_selected(self) -> None:
        source_id = self._selected_source_id()
        if source_id is None:
            return
        box = QMessageBox(self)
        box.setWindowTitle("取消链接")
        box.setText("取消链接之后，这个文件夹里的文件一个都不会删，"
                    "已经入库的单据也仍在库里。只是不再从这里取新文件了。")
        box.setStandardButtons(
            QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Ok)
        box.button(QMessageBox.StandardButton.Ok).setText("取消链接")
        box.button(QMessageBox.StandardButton.Cancel).setText("再想想")
        apply_message_box_style(box)
        if box.exec() != QMessageBox.StandardButton.Ok:
            return

        from bll.sources.store import remove_data_source
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            self._source_hint.setText(f"打不开数据库：{exc}")
            return
        try:
            said = remove_data_source(conn, source_id)
        finally:
            conn.close()
        self._refresh_sources()
        self._source_hint.setText(said)

    # ------------------------------------------------------------ 账号

    def _build_account(self) -> QWidget:
        page, grid = _panel("账号与权限")
        self._account_grid = grid

        row = QHBoxLayout()
        self._login_user = QLineEdit()
        self._login_user.setPlaceholderText("账号")
        self._login_pass = QLineEdit()
        self._login_pass.setPlaceholderText("密码")
        self._login_pass.setEchoMode(QLineEdit.EchoMode.Password)
        self._login_btn = QPushButton("登录")
        set_btn_role(self._login_btn, "primary")
        self._login_btn.clicked.connect(self._do_login)
        self._logout_btn = QPushButton("登出")
        set_btn_role(self._logout_btn, "ghost")
        self._logout_btn.clicked.connect(self._do_logout)
        for w in (self._login_user, self._login_pass, self._login_btn, self._logout_btn):
            row.addWidget(w)
        row.addStretch()
        grid.addLayout(row, 90, 0, 1, 2)

        self._account_hint = QLabel("")
        self._account_hint.setProperty("class", "infoText")
        self._account_hint.setWordWrap(True)
        grid.addWidget(self._account_hint, 91, 0, 1, 2)
        return page

    def _refresh_account(self) -> None:
        _fill_grid(self._account_grid, self._account_rows(), skip_after=89)
        # 顶栏的身份也一起刷：登录/登出之后不该要人重启才看得到
        window = self.window()
        refresh = getattr(window, "refresh_identity", None)
        if callable(refresh):
            refresh()

    @staticmethod
    def _account_rows() -> list[tuple[str, str]]:
        """账号与权限现状。单机模式如实标注「全功能可用」，不含糊其辞。"""
        try:
            from bll.auth.service import can_see_price, current_identity, load_auth_config

            cfg = load_auth_config()
            identity = current_identity(cfg)
            price = can_see_price(cfg)
        except ImportError as exc:
            # 与报价页的看价门同一口径：导入链坏了 = 状态不明 = 按无权限处理，别说成「全功能可用」
            import sys

            print(f"[settings] 账号模块导入失败: {exc!r}", file=sys.stderr, flush=True)
            return [("状态", "账号模块加载失败，按无权限处理（单价与金额不可见）。请用安装包重装程序。")]
        except OSError as exc:
            import sys

            print(f"[settings] 账号配置读取失败: {exc!r}", file=sys.stderr, flush=True)
            return [("状态", "账号配置读不出来，按未登录处理。请到「账号与权限」重新登录一次；若反复出现请联系管理员。")]

        mode = {
            "standalone": "单机模式（未启用账号，全功能可用）",
            "cloud": "已登录（云端账号，本机离线验签）",
            "cache": "未登录 / 凭证已失效",
        }.get(identity.via, identity.via)
        rows = [
            ("运行模式", mode),
            # 未登录必须带原因（Identity.why_not）：「凭证已失效」和「配置文件读坏了」要分得出来
            ("当前身份", identity.label + (f"　{identity.why_not}" if identity.why_not else "")),
            ("单价与金额", "可查看" if price else
             ("不可查看（未登录）" if not identity.authenticated else "不可查看（需专业及以上权限）")),
        ]
        if identity.via != "standalone":
            # RDS 与 OSS 每家客户公司各一套，「这台机器配的是哪家」是唯一的公司判别键，
            # 而界面上至今一处都没显示过它——配错公司时人只看到「你的账号不属于这家」，
            # 看不到「这家」是哪家，没法自己核对。（`auth_provision.status_text` 本来格式化过
            # 这句，但那个函数零调用，2026-09-14 删掉了，信息挪到这里。）
            sid = str(cfg.get("server_id") or "")
            mine = identity.server_id
            if sid and mine and sid != mine:
                shown = f"{sid}（你的账号属于 {mine}，对不上）"
            else:
                shown = sid or mine or "未配置（这台机器还没取回账号配置）"
            rows.append(("所属公司", shown))
            rows.append(("账号服务", str(cfg.get("base_url") or "未配置")))
        rows.append(
            ("下车间视图", "提料分单等下车间单据一律不含价格——与账号权限无关，是单据本身的口径"))
        # 「单机模式 · 全功能可用」这句在 2026-09-12 加了登录闸门之后就不再全对了：
        # `db.company_db_login_gate` 只放 via == "cloud" 过，所以单机形态下**公司云库
        # 是连不上的**，而这一页却写着「全功能可用」、一个字没提库。装机指引又让人先配
        # db.yaml 再登录，于是「配好了库、页面说全功能可用、库还是连不上」三件事凑在一起，
        # 人只会以为是库坏了（2026-09-15 放行前审指出）。把库那边的实话原样搬过来。
        try:
            from bll.store import db as _db

            st = _db.connection_status()
            if not st.get("cloud") and str(st.get("engine") or "") == "mysql":
                rows.append(("公司数据库", str(st.get("reason") or "连不上，原因未知")))
        except Exception as exc:      # noqa: BLE001 - 查库状态失败不该拦住这一页
            import sys

            print(f"[settings] 查连库状态失败: {exc!r}", file=sys.stderr, flush=True)
        return rows

    def _do_login(self) -> None:
        """「登录」= 登录 + 把这台机器的四份配置一起取回来（2026-09-12 合一）。

        在此之前这一页有**两处**要输账号密码：这里的「登录」只拿身份、不下发配置，
        模型面板那颗「登录并连接」只拿 llm/db/oss、不留身份。同一套账号密码输两遍，
        而且做完任意一半都像是做完了——换台机器装好之后「登录了却连不上库」就是这么来的。
        """
        try:
            from bll.auth.provision import login_and_provision
        except ImportError:
            self._account_hint.setText("账号模块加载失败，请用安装包重装程序。")
            return
        user = self._login_user.text().strip()
        password = self._login_pass.text()
        if not user or not password:
            self._account_hint.setText("请把账号和密码都填上。")
            return
        from PySide6.QtWidgets import QApplication

        self._account_hint.setText("正在登录并取回配置…")
        QApplication.processEvents()
        try:
            _ok, lines, _sid = login_and_provision(user, password)
        except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
            import sys

            print(f"[auth] 登录异常: {exc!r}", file=sys.stderr, flush=True)
            self._login_pass.clear()
            # 网络异常在 login_and_provision 里就接住了，能逃到这里的恰恰不是网络问题
            self._account_hint.setText("登录时出了内部错误，请重试；若反复出现请联系管理员。")
            return
        self._login_pass.clear()
        # 四行结果逐行显示：哪一份没取到要看得见，别用一句「登录成功」把它盖过去（铁律 3）
        self._account_hint.setText(chr(10).join(lines))
        self._refresh_account()
        self._refresh_model()

    def _do_logout(self) -> None:
        try:
            from bll.auth.service import AuthError, logout
        except ImportError:
            self._account_hint.setText("账号模块加载失败，请用安装包重装程序。")
            return
        try:
            logout()
        except AuthError as exc:
            self._account_hint.setText(str(exc))
            return
        self._account_hint.setText("已登出。")
        self._refresh_account()

    # ------------------------------------------------------------ 模型

    def _build_model(self) -> QWidget:
        page, grid = _panel("大模型")
        self._model_grid = grid
        note = QLabel(
            "模型与 key 在 config/llm.yaml 里改（含密钥的配置程序不写，只能手工编辑）。"
            "这里只显示当前用的是什么。")
        note.setProperty("class", "infoText")
        note.setWordWrap(True)
        grid.addWidget(note, 90, 0, 1, 2)

        # 连接模型服务（2026-08-31 拍板：所有人同一套百炼/DeepSeek 账号，
        # 密钥集中在公司云服务器，登录公司账号即自动拉取——安装包里不带密钥）。
        # 行号 >= 90：_refresh_model 的 _fill_grid(skip_after=89) 不会清掉它们。
        # 2026-09-12 合一：这里**不再有第二个账号密码框**。原先「账号」面板的「登录」只拿身份、
        # 这颗「登录并连接」只拿配置，同一套账号密码输两遍，做完任意一半都像是做完了
        # （「登录了却连不上库」就是这么来的）。现在登录一次全拿回，这里只剩「刷新配置」：
        # 用凭证里留着的会话令牌重拉，不必再输密码。
        grid.addWidget(_label("公司配置"), 91, 0)
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(6)
        refresh_btn = QPushButton("刷新配置")
        set_btn_role(refresh_btn, "primary")
        refresh_btn.setToolTip("用已登录的会话重新取回模型、公司数据库、云存储、账号四份配置；"
                               "管理员在服务器上换了配置之后点这里")
        refresh_btn.clicked.connect(self._do_refresh_provision)
        rl.addWidget(refresh_btn)
        rl.addStretch()
        grid.addWidget(row, 91, 1)
        self._provision_hint = QLabel(
            "到「账号与权限」面板登录一次，模型、公司数据库、云存储、账号四份配置会一起取回本机，"
            "密钥不经人手。之后管理员在服务器上换了配置，点「刷新配置」即可，不必再输密码。")
        self._provision_hint.setProperty("class", "infoText")
        self._provision_hint.setWordWrap(True)
        grid.addWidget(self._provision_hint, 92, 0, 1, 2)

        # 本机缓存（2026-09-12「去本地化」）：云端是真值，本机这份只是取回来的副本，随时可清。
        # **只删 cache/blobs，绝不碰 archive/**——那是导入时留的本机备份，清掉就真没了。
        grid.addWidget(_label("本机缓存"), 95, 0)
        cache_row = QWidget()
        cl = QHBoxLayout(cache_row)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(6)
        self._cache_state = QLabel("")
        self._cache_state.setProperty("class", "infoText")
        self._cache_state.setWordWrap(True)
        self._cache_state.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        cl.addWidget(self._cache_state, stretch=1)
        clear_btn = QPushButton("清理缓存")
        set_btn_role(clear_btn, "ghost")
        clear_btn.setToolTip("只删从云端取回来的副本（cache 目录），不动订单文件夹里的本机备份；"
                             "下次打开文件会重新取一次")
        clear_btn.clicked.connect(self._do_clear_cache)
        cl.addWidget(clear_btn)
        grid.addWidget(cache_row, 95, 1)

        # 共库后的一键同步（2026-09-05）：只读若依的表，写本库镜像；接单页不自动拉（公网慢）
        grid.addWidget(_label("综合管理系统"), 93, 0)
        sync_row = QWidget()
        sl = QHBoxLayout(sync_row)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(6)
        sync_btn = QPushButton("同步综合管理系统")
        set_btn_role(sync_btn, "ghost")
        sync_btn.setToolTip("把 CRM 客户、ERP 的 JX 订单与图纸链接、跟进记录拉到本库；只读对方，不删任何东西")
        sync_btn.clicked.connect(self._do_sync_crm)
        sl.addWidget(sync_btn)
        sl.addStretch()
        grid.addWidget(sync_row, 93, 1)
        self._sync_hint = QLabel("共库后点这里同步；没共库时会如实说读不了对方的表。")
        self._sync_hint.setProperty("class", "infoText")
        self._sync_hint.setWordWrap(True)
        grid.addWidget(self._sync_hint, 94, 0, 1, 2)
        return page

    def _do_sync_crm(self) -> str:
        from bll.erp_link.sync import sync_all
        from bll.store import db

        from PySide6.QtWidgets import QApplication

        self._sync_hint.setText("正在同步…")
        QApplication.processEvents()
        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库：{exc}"
            self._sync_hint.setText(said)
            return said
        try:
            said = sync_all(conn)
        except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
            import sys

            print(f"[erp_link] 同步异常: {exc!r}", file=sys.stderr, flush=True)
            said = "同步时出了内部错误，请重试；若反复出现请联系管理员。"
        finally:
            conn.close()
        self._sync_hint.setText(said)
        return said

    def _do_refresh_provision(self) -> str:
        """「刷新配置」：用凭证里留着的会话令牌重拉四份配置，**不再要账号密码**。

        会话过期（401）时如实说去账号栏重登，别让人对着一句「失败了」猜。
        """
        from bll.auth.provision import refresh_provision
        from PySide6.QtWidgets import QApplication

        self._provision_hint.setText("正在从公司服务器取回配置…")
        QApplication.processEvents()
        try:
            any_ok, results = refresh_provision()
        except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
            import sys

            print(f"[provision] 刷新配置异常: {exc!r}", file=sys.stderr, flush=True)
            any_ok, results = False, ["取配置时出了内部错误，请重试。"]
        said = chr(10).join(results)
        self._provision_hint.setText(said)
        if any_ok:
            self._refresh_model()
            self._refresh_account()
        return said

    def _pending_note(self) -> str:
        """「库里还有 N 份没上云」。这是「去本地化」做完没做完的唯一一个可核对的数字。

        读不了库就返回空串——设置页不能因为库连不上就画不出来（同 db_status 的口径）。
        """
        from bll.store import blobs, db

        try:
            conn = db.connect()
        except OSError:
            return ""
        try:
            n = blobs.pending_count(conn)
        except Exception:  # noqa: BLE001 - 数不出来就不说，别把页面拖黄
            return ""
        finally:
            conn.close()
        if not n:
            return "　库里的文件全都在云端了。"
        return f"　库里还有 {n} 份没上云（开机与每半小时会自动补传一轮）。"

    def _cache_usage(self) -> tuple[str, int, int]:
        """本机缓存 (目录, 份数, 占用字节)。目录不在就是 0 份。"""
        from bll.store import blobs

        try:
            root = blobs.cache_root()
        except Exception:  # noqa: BLE001 - 配置坏了就当没有缓存
            return "", 0, 0
        n = total = 0
        if root.is_dir():
            for f in root.rglob("*"):
                try:
                    if f.is_file():
                        n += 1
                        total += f.stat().st_size
                except OSError:
                    continue
        return str(root), n, total

    def _refresh_cache_state(self) -> None:
        root, n, total = self._cache_usage()
        if not root:
            self._cache_state.setText("云存储还没配好，本机还没有缓存目录。")
            return
        if not n:
            self._cache_state.setText(f"还没有缓存文件。目录：{root}")
            return
        self._cache_state.setText(
            f"{n} 份、共 {total / 1024 / 1024:.1f} MB。目录：{root}"
            "　（这些是从云端取回来的副本，清掉不影响云端，下次打开会重新取）")

    def _do_clear_cache(self) -> str:
        """清掉 `cache/blobs` 下的全部文件。**绝不碰 `archive/`**（那是本机备份，清了就真没了）。"""
        import shutil

        root, n, _total = self._cache_usage()
        if not root or not n:
            said = "本机没有缓存文件，没什么可清的。"
            self._cache_state.setText(said)
            return said
        from pathlib import Path as _P

        failed = 0
        for child in _P(root).iterdir():
            try:
                if child.is_dir():
                    shutil.rmtree(child)
                else:
                    child.unlink()
            except OSError:
                failed += 1
        self._refresh_cache_state()
        if failed:
            said = f"清了缓存，有 {failed} 项没删掉（多半正被别的程序占着），可以关掉那些文件再清一次。"
        else:
            said = f"已清掉 {n} 份缓存。"
        self._cache_state.setText(self._cache_state.text() + "　" + said)
        return said

    def _refresh_model(self) -> None:
        from bll.config import load_llm_config

        cfg = load_llm_config()
        text_cfg = cfg.get("text") or {}
        vision_cfg = cfg.get("vision") or {}
        try:
            from bll.auth.db_provision import status_text

            db_status = status_text()
        except Exception:  # noqa: BLE001 - 配置坏了也要把页面画出来
            db_status = "数据库配置读取失败，请检查 config/app.yaml 与 db.yaml"
        try:
            from bll.auth.oss_provision import status_text as oss_status_text

            oss_status = oss_status_text()
        except Exception:  # noqa: BLE001
            oss_status = "云存储配置读取失败，请检查 oss.yaml"
        oss_status += self._pending_note()
        self._refresh_cache_state()
        _fill_grid(self._model_grid, [
            ("运行模式", "演示模式（mock：不联网、不出真实数据）"
                        if cfg.get("mock") else "联网调用真实模型"),
            ("文本模型", f"{text_cfg.get('model') or '未配置'}　@　{text_cfg.get('base_url') or '—'}"),
            ("文本 key", _mask_key(str(text_cfg.get("api_key") or ""))),
            ("视觉模型", f"{vision_cfg.get('model') or '未配置'}　@　{vision_cfg.get('base_url') or '—'}"),
            ("视觉 key", _mask_key(str(vision_cfg.get("api_key") or ""))),
            ("视觉识别口径", "扫描件与图片的识别结果只作录入辅助，必须人工逐项核对后才入库"),
            ("公司数据库", db_status),
            ("云存储", oss_status),
        ], skip_after=89)

    # ------------------------------------------------------------ 高级

    # ------------------------------------------------------------ CAD 通道

    def _build_cad(self) -> QWidget:
        """CAD 通道（2026-09-08 用户「CAD 的链接通道没有打通」）。

        查明：从源码跑通道是通的（config/dwg.yaml 指向出差包自带的转换器），装好的程序却没有
        任何地方能填转换器路径——安装包只带占位模板，数据盘也没有 dwg.yaml。这里给三件事：
        看现状（找到没有、从哪找到的）、选路径 / 自动查找（写进数据盘 dwg.yaml）、真转一次验证。
        """
        page, grid = _panel("CAD 通道（读 DWG 图纸要用）")

        self._cad_state = QLabel("")
        self._cad_state.setProperty("class", "infoText")
        self._cad_state.setWordWrap(True)
        self._cad_state.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        grid.addWidget(_label("状态"), 0, 0)
        grid.addWidget(self._cad_state, 0, 1)

        grid.addWidget(_label("转换器"), 1, 0)
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(6)
        self._oda_path = QLineEdit()
        self._oda_path.setPlaceholderText("ODAFileConverter.exe 的完整路径；装在默认位置会自动找到")
        self._oda_path.setReadOnly(True)
        rl.addWidget(self._oda_path, stretch=1)
        pick = QPushButton("选择转换器…")
        set_btn_role(pick, "ghost")
        pick.setToolTip("指到 ODA File Converter 的 ODAFileConverter.exe，存进数据盘的 dwg.yaml")
        pick.clicked.connect(self._pick_oda_exe)
        rl.addWidget(pick)
        auto = QPushButton("自动查找")
        set_btn_role(auto, "ghost")
        auto.setToolTip("在 Program Files\\ODA、数据盘 tools\\、程序旁 toolchain\\ 里找")
        auto.clicked.connect(self._auto_find_oda)
        rl.addWidget(auto)
        grid.addWidget(row, 1, 1)

        self._cad_test_btn = QPushButton("测试转换")
        set_btn_role(self._cad_test_btn, "primary")
        self._cad_test_btn.setToolTip("造一张小图 DXF 转 DWG 再转回来，真跑一遍才算打通（几秒到几十秒）")
        self._cad_test_btn.clicked.connect(self._test_cad_channel)
        grid.addWidget(self._cad_test_btn, 2, 1, alignment=Qt.AlignmentFlag.AlignLeft)

        note = QLabel(
            "ODA File Converter 免费，装到默认位置（C:\\Program Files\\ODA\\…）程序就能自动认出来；"
            "也可以把转换器整个目录放到数据盘的 tools\\ 下。装完先手动双击运行一次、点掉许可协议，"
            "否则后台调用会卡在那个窗口上直到超时。装机步骤见 docs 目录的《CAD通道装机指引》。"
            "没有转换器时 DWG 只能看内嵌缩略图，读不出图层和文字。")
        note.setProperty("class", "infoText")
        note.setWordWrap(True)
        grid.addWidget(note, 3, 0, 1, 2)
        self._cad_worker = None
        return page

    def _refresh_cad(self) -> None:
        from bll.dwg.service import channel_status

        st = channel_status()
        self._oda_path.setText(st.get("exe") or "")
        if st.get("ok"):
            src = st.get("source") or ""
            where = {"配置": "按配置的路径", "自动找到": "自动找到的"}.get(src, src)
            self._cad_state.setText(f"可用：{st.get('label')}（{where}）。点「测试转换」真跑一遍确认。")
        else:
            self._cad_state.setText(f"不可用：{st.get('why') or '原因未知'}")

    def _pick_oda_exe(self) -> None:
        start = self._oda_path.text().strip() or "C:/Program Files/ODA"
        chosen, _ = QFileDialog.getOpenFileName(
            self, "选择 ODAFileConverter.exe", start,
            "ODA File Converter (ODAFileConverter.exe);;可执行文件 (*.exe);;所有文件 (*)")
        if chosen:
            self._save_oda_path(chosen)

    def _auto_find_oda(self) -> str:
        from bll.dwg.channels import find_oda_converter

        found = find_oda_converter()
        if not found:
            said = ("常见位置都没找到 ODA File Converter（Program Files\\ODA、数据盘 tools\\、程序旁 toolchain\\）。"
                    "请先安装它，或点「选择转换器」手动指到 ODAFileConverter.exe。")
            self._hint.setText(said)
            return said
        return self._save_oda_path(found)

    def _save_oda_path(self, path: str) -> str:
        """把转换器路径写进数据盘 dwg.yaml（通道切到 oda），并当场复查可用性。"""
        from bll.config import update_dwg_config

        p = Path(str(path))
        if not p.is_file():
            said = f"这个路径不存在：{p}"
            self._hint.setText(said)
            return said
        if not p.name.lower().startswith("odafileconverter"):
            said = f"选的不是 ODA File Converter（要的是 ODAFileConverter.exe），现在选的是 {p.name}。"
            self._hint.setText(said)
            return said
        try:
            update_dwg_config(channel="oda", oda_converter_path=str(p).replace("\\", "/"))
        except (OSError, PermissionError) as exc:
            said = f"转换器路径存不下来：{exc}"
            self._hint.setText(said)
            return said
        self._refresh_cad()
        said = f"已记下转换器：{p}。点「测试转换」真跑一遍确认。"
        self._hint.setText(said)
        return said

    def _test_cad_channel(self) -> None:
        """真转一次（线程里跑，几秒到几十秒；转换器弹窗卡住时最长等到超时）。"""
        if self._cad_worker is not None:
            self._hint.setText("上一次测试还没跑完。")
            return
        from PySide6.QtCore import QThread, Signal

        class _Probe(QThread):
            done = Signal(bool, str)

            def run(self) -> None:  # noqa: D102
                from bll.dwg.service import probe_channel

                try:
                    ok, said = probe_channel()
                except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
                    import sys

                    print(f"[settings] 通道探针异常: {exc!r}", file=sys.stderr, flush=True)
                    ok, said = False, "测试时出了意外错误，请重试；反复出现请联系管理员。"
                self.done.emit(ok, said)

        self._cad_test_btn.setEnabled(False)
        self._hint.setText("正在测试转换……转换器第一次运行可能要点掉许可协议窗口。")
        worker = _Probe(self)
        worker.done.connect(self._on_cad_probe)
        worker.finished.connect(self._clear_cad_worker)
        self._cad_worker = worker
        worker.start()

    def _on_cad_probe(self, ok: bool, said: str) -> None:
        self._cad_test_btn.setEnabled(True)
        self._hint.setText(said if ok else f"没打通：{said}")
        self._refresh_cad()

    def _clear_cad_worker(self) -> None:
        self._cad_worker = None

    def wait_cad_probe(self, timeout_ms: int = 300000) -> None:
        """等测试跑完并把结果送进界面（离屏测试用）。"""
        from PySide6.QtWidgets import QApplication

        if self._cad_worker is not None:
            self._cad_worker.wait(timeout_ms)
        app = QApplication.instance()
        if app is not None:
            for _ in range(3):
                app.processEvents()

    # ------------------------------------------------------------ 高级

    def _build_advanced(self) -> QWidget:
        page, grid = _panel("数据存放")
        self._advanced_grid = grid

        # 导出目录（用户反馈第 15 条：导出的文件夹需要可以选择，就在设置里选）。
        # 存 paths.yaml 而不是 app.yaml——`_data_root()` 只读仓库那份 app.yaml，
        # 写进 data_root 的根本不会被读到（见 config/paths.example.yaml 头部）。
        grid.addWidget(_label("导出目录"), 80, 0)
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(6)
        self._export_dir = QLineEdit()
        self._export_dir.setPlaceholderText("留空即用默认的 <数据盘>/exports")
        self._export_dir.setReadOnly(True)
        rl.addWidget(self._export_dir, stretch=1)
        pick = QPushButton("选择…")
        set_btn_role(pick, "ghost")
        pick.clicked.connect(self._pick_export_dir)
        rl.addWidget(pick)
        reset = QPushButton("恢复默认")
        set_btn_role(reset, "ghost")
        reset.clicked.connect(lambda: self._save_export_dir(""))
        rl.addWidget(reset)
        grid.addWidget(row, 80, 1)

        note = QLabel(
            "数据盘位置在 config/app.yaml 的 data_root。改它要重启，且不要指到"
            "客户共享盘——那样系统会往人家目录里写库和缓存。"
            "导出目录可以随便指，选完会当场试写一下，写不进去会告诉你。")
        note.setProperty("class", "infoText")
        note.setWordWrap(True)
        grid.addWidget(note, 90, 0, 1, 2)
        return page

    def _pick_export_dir(self) -> None:
        from bll.exports import export_root

        start = self._export_dir.text().strip() or str(export_root())
        chosen = QFileDialog.getExistingDirectory(self, "选择导出目录", start)
        if chosen:
            self._save_export_dir(chosen)

    def _save_export_dir(self, path: str) -> None:
        """存导出目录，并**当场试写一次**——选到断了的网络盘或只读 U 盘时
        要现在就说清楚，而不是等用户点导出才失败（铁律 6）。"""
        from bll.config import load_paths_config, update_paths_config
        from bll.exports import export_root_writable

        before = str((load_paths_config() or {}).get("export_root") or "")
        try:
            update_paths_config(export_root=path)
        except OSError as exc:
            self._hint.setText(f"导出目录存不下来：{exc}")
            return

        ok, said = export_root_writable()
        if not ok:
            update_paths_config(export_root=before)     # 写不进去就退回原来的
            self._hint.setText(f"{said}（已保留原来的导出目录）")
            self._refresh_advanced()
            return
        if path and _looks_like_share(path):
            self._hint.setText(f"已把导出目录改到 {said}。"
                               "注意：这看着像客户共享盘，导出的带价文件会落到人家目录里。")
        else:
            self._hint.setText(f"已把导出目录改到 {said}。" if path
                               else f"已恢复默认导出目录：{said}")
        self._refresh_advanced()

    def _refresh_advanced(self) -> None:
        from bll.config import load_app_config, user_config_dir

        from bll.config import load_paths_config
        from bll.exports import export_root

        app_cfg = load_app_config()
        data_root = Path(str(app_cfg.get("data_root") or ""))
        db_path = data_root / "erpf.db"
        custom = str((load_paths_config() or {}).get("export_root") or "").strip()
        self._export_dir.setText(custom)
        self._export_dir.setToolTip(f"当前实际导出到：{export_root()}")
        _fill_grid(self._advanced_grid, [
            ("数据根目录", f"{data_root}　（{'已就绪' if data_root.is_dir() else '尚未创建（首次写入时自动建）'}）"),
            ("数据库", f"{db_path}　（{'已建库' if db_path.is_file() else '尚未建库'}）"),
            ("归档目录", str(data_root / "archive")),
            ("实际导出到", str(export_root())),
            ("规矩文件目录", str(_skills_root_text())),
            ("界面配置", str(user_config_dir() / "ui.yaml")),
        ], skip_after=79)


def _skills_root_text() -> str:
    """AI 规矩 md 的生成目录（bll/skills/render.py 的 skills_root，只显示不建目录）。"""
    try:
        from bll.skills.render import skills_root

        return str(skills_root())
    except Exception:  # noqa: BLE001 - 显示不出来不该拖垮设置页
        return "（读取失败）"


def _looks_like_share(path: str) -> bool:
    """像不像客户共享盘。只是提醒，不拦——用户可能就是要导到共享盘上。"""
    p = str(path).replace("/", "\\")
    return p.startswith("\\\\") or "共享" in p or "客户" in p


# ---------------------------------------------------------------- 小工具

def _panel(caption: str) -> tuple[QWidget, QGridLayout]:
    page = QFrame()
    mark_panel(page)
    col = QVBoxLayout(page)
    col.setContentsMargins(14, 10, 14, 12)
    col.setSpacing(8)
    cap = QLabel(caption)
    cap.setProperty("class", "formSectionTitle")
    col.addWidget(cap)
    grid = QGridLayout()
    grid.setColumnStretch(1, 1)
    grid.setSpacing(6)
    col.addLayout(grid)
    col.addStretch()
    return page, grid


def _label(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setProperty("class", "fieldLabel")
    return lab


def _fill_grid(grid: QGridLayout, rows: list[tuple[str, str]], *,
               skip_after: int) -> None:
    """重填信息行。`skip_after` 之后的行是固定控件（按钮、说明），不动它们。"""
    for i in reversed(range(grid.count())):
        item = grid.itemAt(i)
        pos = grid.getItemPosition(i)
        if pos[0] > skip_after:
            continue
        w = item.widget()
        if w is not None:
            grid.removeWidget(w)
            w.setParent(None)
            w.deleteLater()
    for i, (label, value) in enumerate(rows):
        # FlowLabel 而不是 wordWrap 的 QLabel——理由同 about_activity._fill
        val = FlowLabel(value)
        val.setProperty("class", "infoText")
        lab = _label(label)
        lab.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        grid.addWidget(lab, i, 0)
        grid.addWidget(val, i, 1)


def _select_by_data(box: QComboBox, value) -> None:
    idx = box.findData(value)
    box.setCurrentIndex(idx if idx >= 0 else 0)
