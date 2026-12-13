"""侧栏「权限管理」页（2026-11-01）：本厂管理员一页管每个人的全部权限，外加岗位与每个订单文件夹和谁相关。

由来
----
用户 2026-11-01：「给工厂的管理员做一个权限管理系统，管理所有业务人员和营运人员的访问权限：每一个人能看到和多少人
相关的云文件夹。管理系统需要在侧边栏上作为单独一个功能出现。」又「能否看到公司知识库和 ai 规则也是需要做权限管理的。
这个权限管理需要手机版和电脑版共用。」拍板：文件夹和谁相关 = 自动认（更改记录里谁建的、谁往里放过文件）+ 管理员补；
认不出和谁相关的，有范围的人看不见；全部权限一页管；知识库与规则「只管看」。
2026-11-02：「管理员需要能管理人员名单，在名单中可以管理每一个用户的岗位和权限，管理人员可以创建和删除岗位，然后单独管理
每一个岗位用到的的权限……每一个功能下面的子功能的使用也要能管理。」——多了「岗位」一段，人员那一段多了「岗位」一列。

三段（页头一排分段，`SegmentedTabs`，先后同 `access_admin.SEGMENTS`）
----------------------------------------------------------------------
- **人员**：本公司每个人一行——账号、姓名、等级、岗位、能看到的文件夹（全部 / 只看自己的 / 自己 + 某某…）、看公司知识库、
  看 AI 规则、只看收集完全、维护知识库、维护 AI 规则、审核确认。勾选框直接勾；「岗位」那一格是下拉（第一条「没有岗位」）；
  「能看到的文件夹」那一格双击或点「改能看到的文件夹…」开挑人的小窗（`ui/widgets/people_picker_dialog.py`）。
  「保存」只发改过的那几个人（`bll/auth/access_admin.changes` / `save_many`，一个人没存成不拦其余的人、逐个说）。
  管理员那几行恒全有、恒全部，不给改。岗位名单读不出来时那一格只摆名字、不给改，原因写在页头下面那一行（`_state`）。
  「新建账号…」（2026-11-02，用户「管理员也有权限可以帮新员工注册账号」）：小窗 `ui/widgets/register_account_dialog.py`
  填账号、姓名、等级、岗位、密码，后台 `bll/auth/outsource_admin.register_account`；建成了结果行写账号与初始密码（只这一次）、
  重读名单（手上改了还没存的照留），没建成窗不关、原因写在窗底。
  「等级」那一格（2026-11-26）：不是管理员的那几行是下拉（普通 / 高级，`access_admin.MEMBERSHIP_CHOICES`），同岗位那一格——
  改了只记在手上、「保存」才发；管理员账号由明之言发，这里改不出管理员。
  「重置密码…」（2026-11-26，用户「重置密码为一个固定格式」，拍板统一 123456）：选中一个不是管理员的人，先问一句
  （`ConfirmDialog`，问题 + 对象名），再在后台把他的密码重置成初始密码（`access_admin.reset_password`），结果行写初始密码；
  本人改过的密码哪儿都看不到（账号服务只存哈希）。
  数据在明之言的账号服务里（`D:\\GlassApp\\server\\access.py`），随登录令牌下发——**被改的人重启程序或点「刷新配置」才生效**，
  电脑版、网页版、手机版同一份。
- **岗位**：左边一张表（岗位 / 能用的功能 / 人数），右边编辑区——岗位名 +「外协人员」勾选框（`Role.outsourcer`）+ 功能树
  （`bll/auth/features.PAGES`，一页一个可勾的
  父项、下面子功能各一个可勾的子项）+「保存这个岗位」。勾父项 = 整页，去掉父项 = 子项跟着去掉；只勾了几样的父项画成半勾
  （点它 = 整页勾上，再点 = 整页去掉）；勾一个子项时它那一页没勾就跟着勾上（子功能没有它那一页存了也用不上）。
  「设置」那一页的父项恒勾着、改不了（`features.ALWAYS`），子项照常勾。表上面「新建岗位」「删除岗位」（删之前问一句，
  `ConfirmDialog`；上面还有人的不发请求、照 `ROLE_HAS_MEMBERS` 说）。新建走 `create_role`，改已有的走 `update_role`
  （只发 `role_changed` 比出来的那几格），存成了重读岗位名单，人员那一段的下拉跟着换。
- **文件夹**：每个订单文件夹和谁相关——「相关的人」是更改记录里认出来的（`bll/store/folder_people.py`），「指定的人」是
  管理员补的（存在公司库 `form_drafts`，零 DDL）。筛「认不出和谁相关的」，多选几个、「指定相关的人…」一次改完。

只给用公司账号登录的管理员：侧栏上那一项只对他们摆（`MainWindow._sync_admin_items`）；别人进来（AI、旧调用）照实说一句。
建页不联网、不连库：进门那一刻才在后台取（账号服务走 `BrainTask`，公司库走 `upload_tasks.run_task`），测试缝同设置页
（`upload_tasks.SYNC`）。字只有名字、数据与结果（铁律 12），都取自 `bll/auth/access_admin`（网页版同一份）；纯文字（铁律 5）。
"""

from __future__ import annotations

import logging
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from activity._base import PageActivity
from bll.auth import access_admin
from bll.auth.access_admin import FOLDER_FILTERS, NOT_ADMIN, SEGMENTS  # noqa: F401 - 字与段名只在 bll 一份（网页版同用）
from bll.widgets.theme import T
from ui.styles.loader import mark_table, set_btn_role, wire_button_cursors
from ui.widgets.note_line import NoteLine
from ui.widgets.cell_widgets import fit_rows, put_cell_widget
from ui.widgets.line_icons import IconButton, token_color
from ui.widgets.segmented_tabs import SegmentedTabs

_log = logging.getLogger(__name__)

MEMBERSHIP_COL = 2            # 「等级」那一列（下拉，2026-11-26）
ROLE_COL = 3                  # 「岗位」那一列（下拉）
SCOPE_COL = 4                 # 「能看到的文件夹」那一列
TOGGLE_COL0 = 5               # 三个「看 / 只看」开关从这一列起，后面接三项维护权限
_KEY_ROLE = Qt.ItemDataRole.UserRole      # 功能树每一格上记着的功能键
_QUIT_SAID = "{label}，还没做完。"


def is_admin() -> bool:
    """用公司账号登录的管理员（判据在 `bll/auth/access_admin.is_admin`，网页版同一份）。"""
    from bll.auth.access_admin import is_admin as _is_admin

    return _is_admin()


class _RoleCombo(QComboBox):
    """人员表「岗位」「等级」那两格的下拉：滚轮一律不收（同收件箱页签那一格）。
    QComboBox 自己的 wheelEvent 不看焦点就换格，人滚动这张表时指针扫过下拉，就等于替他改了岗位。"""

    def wheelEvent(self, event) -> None:  # noqa: N802
        event.ignore()


class AccessActivity(PageActivity):
    page_key = "access"
    page_title = "权限管理"

    #: 测试里置 False：挑人的小窗、删岗位的确认框只建不 exec（`_last_dialog` 留着给用例填）
    _exec_dialogs = True

    def _build(self) -> None:
        from bll.auth import access_admin

        self._jobs: dict = {}
        self._members: list = []          # 手上正在改的那一份（access_admin.Member）
        self._members_ok = False          # 名单读回来了没有（没有：「新建账号…」灰着）
        self._loaded: list = []           # 读回来那一刻的样子（比出改过的那几个人）
        self._seen: list[str] = []        # 公司库里出现过的人
        self._people: list = []           # 能选的人（access_admin.Person）
        self._folders: list[dict] = []    # 文件夹那一段的每一行
        self._roles: list = []            # 岗位名单（access_admin.Role）
        self._roles_ok = False            # 岗位名单读回来了没有（没有：人员那一段「岗位」那一格只摆名字）
        self._role_editing = None         # 右边编辑区正在改的那个岗位（access_admin.Role）
        self._role_new = False            # 编辑区里是一个还没存的新岗位
        self._last_dialog = None
        self._filling = False
        self._tree_filling = False
        self._shop_crew: list = []        # 公司库里的车间名单（`service.crew_board` 的 rows，还没合上本公司账号）
        self._shop_steps: list = []       # 能挑的工序
        self._shop_ok = False             # 车间名单读回来了没有（表没建 / 库断了：编辑区灰着，原因写在那一行）

        layout = QVBoxLayout(self)
        layout.setContentsMargins(T.px(24), T.px(20), T.px(24), T.px(20))
        layout.setSpacing(T.px(10))

        head = QHBoxLayout()
        head.setSpacing(T.px(12))
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        head.addWidget(title)
        self._tabs = SegmentedTabs(list(SEGMENTS))
        self._tabs.set_current("people")
        self._tabs.picked.connect(self._on_segment)
        head.addWidget(self._tabs)
        head.addStretch(1)
        self._refresh_btn = IconButton("refresh", label="刷新")
        self._refresh_btn.clicked.connect(self.refresh)
        head.addWidget(self._refresh_btn)
        layout.addLayout(head)

        self._state = QLabel("")
        self._state.setObjectName("accessState")             # 这个账号不是管理员 / 岗位名单读不出来：一句事实
        self._state.setProperty("class", "infoText")
        self._state.setWordWrap(True)
        layout.addWidget(self._state)

        # 栈里的先后 = `SEGMENTS` 的先后（`_on_segment` 按段名在名单里的下标切栈）
        self._stack = QStackedWidget()
        self._stack.addWidget(self._build_people(access_admin))
        self._stack.addWidget(self._build_roles(access_admin))
        self._stack.addWidget(self._build_folders(access_admin))
        self._stack.addWidget(self._build_shop())
        layout.addWidget(self._stack, 1)
        wire_button_cursors(self)
        self._sync_buttons()

    # ---------------------------------------------------------------- 人员

    def _build_people(self, access_admin) -> QWidget:
        panel = QWidget()
        col = QVBoxLayout(panel)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(T.px(8))
        headers = access_admin.member_columns()
        self._people_table = QTableWidget(0, len(headers))
        self._people_table.setObjectName("accessPeopleTable")
        self._people_table.setHorizontalHeaderLabels(list(headers))
        self._people_table.verticalHeader().setVisible(False)
        self._people_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._people_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._people_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._people_table.horizontalHeader().setStretchLastSection(True)
        self._people_table.itemChanged.connect(self._on_people_item)
        self._people_table.cellDoubleClicked.connect(self._on_people_double)
        self._people_table.itemSelectionChanged.connect(self._sync_buttons)
        mark_table(self._people_table)
        from ui.widgets.table_menu import install_row_menu

        self._people_menu = install_row_menu(
            self._people_table, kind="account", label="账号",
            row_getter=lambda i: self._member_row(i),
            on_result=lambda t: self._people_hint.setText(t))
        self._people_menu.ask_ai.connect(self.ask_ai)
        col.addWidget(self._people_table, 1)

        row = QHBoxLayout()
        self._scope_btn = QPushButton("改能看到的文件夹…")
        set_btn_role(self._scope_btn, "ghost")
        self._scope_btn.clicked.connect(self.edit_scope)
        from bll.auth.outsource_admin import REGISTER_TITLE

        self._register_btn = QPushButton(f"{REGISTER_TITLE}…")   # 帮新员工 / 外协人员在账号服务里建账号（2026-11-02）
        set_btn_role(self._register_btn, "ghost")
        self._register_btn.clicked.connect(self.new_account)
        self._save_btn = QPushButton("保存")
        set_btn_role(self._save_btn, "primary")
        self._save_btn.clicked.connect(self.save_people)
        self._reset_btn = QPushButton(f"{access_admin.RESET_BTN}…")   # 重置成统一的初始密码（2026-11-26）
        set_btn_role(self._reset_btn, "ghost")
        self._reset_btn.clicked.connect(self.reset_password)
        row.addWidget(self._scope_btn)
        row.addWidget(self._register_btn)
        row.addWidget(self._reset_btn)
        row.addStretch(1)
        row.addWidget(self._save_btn)
        col.addLayout(row)
        self._people_hint = QLabel("")
        self._people_hint.setObjectName("accessPeopleHint")   # 读回来几个人 / 存了几个人 / 没存成的原因
        self._people_hint.setProperty("class", "infoText")
        self._people_hint.setWordWrap(True)
        col.addWidget(self._people_hint)
        return panel

    def _member_row(self, i: int) -> dict | None:
        if not (0 <= i < len(self._members)):
            return None
        m = self._members[i]
        return {"username": m.username, "name": m.name, "membership": m.membership_label}

    # ---------------------------------------------------------------- 岗位

    def _build_roles(self, access_admin) -> QWidget:
        from bll.auth import features

        panel = QWidget()
        col = QVBoxLayout(panel)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(T.px(8))
        bar = QHBoxLayout()
        self._role_new_btn = QPushButton(access_admin.ROLE_NEW)
        set_btn_role(self._role_new_btn, "ghost")
        self._role_new_btn.clicked.connect(self.new_role)
        self._role_delete_btn = QPushButton(access_admin.ROLE_DELETE)
        set_btn_role(self._role_delete_btn, "fail")
        self._role_delete_btn.clicked.connect(self.delete_role)
        bar.addWidget(self._role_new_btn)
        bar.addWidget(self._role_delete_btn)
        bar.addStretch(1)
        col.addLayout(bar)

        body = QHBoxLayout()
        body.setSpacing(T.px(12))
        headers = access_admin.ROLE_COLUMNS
        self._role_table = QTableWidget(0, len(headers))
        self._role_table.setObjectName("accessRoleTable")
        # 右键菜单（每一张表都要有，`tests/test_table_menu.py` 盯着）：只有「问 AI」这一类，删岗位走上面那颗键
        from ui.widgets.table_menu import install_row_menu

        self._role_menu = install_row_menu(
            self._role_table, kind="account", label="岗位",
            row_getter=lambda i: ({"name": self._roles[i].name, "id": self._roles[i].id}
                                  if 0 <= i < len(self._roles) else None),
            on_result=lambda t: self._roles_hint.setText(t))
        self._role_menu.ask_ai.connect(self.ask_ai)
        self._role_table.setHorizontalHeaderLabels(list(headers))
        self._role_table.verticalHeader().setVisible(False)
        self._role_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._role_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._role_table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self._role_table.horizontalHeader().setStretchLastSection(True)
        self._role_table.itemSelectionChanged.connect(self._on_role_row)
        mark_table(self._role_table)
        body.addWidget(self._role_table, 3)

        editor = QVBoxLayout()
        editor.setSpacing(T.px(8))
        name_row = QHBoxLayout()
        name_row.setSpacing(T.px(8))
        name_row.addWidget(QLabel(access_admin.ROLE_NAME_LABEL))
        self._role_name = QLineEdit()
        self._role_name.setObjectName("accessRoleName")
        self._role_name.setAccessibleName(access_admin.ROLE_NAME_LABEL)
        self._role_name.setMaxLength(access_admin.ROLE_NAME_MAX)
        self._role_name.textChanged.connect(self._on_role_name)
        name_row.addWidget(self._role_name, 1)
        editor.addLayout(name_row)
        self._role_outsourcer = QCheckBox(access_admin.ROLE_OUTSOURCER)    # 这个岗位是外协人员
        self._role_outsourcer.setObjectName("accessRoleOutsourcer")
        self._role_outsourcer.toggled.connect(lambda _on: self._sync_buttons())
        editor.addWidget(self._role_outsourcer)
        self._role_title = NoteLine("")
        self._role_title.setObjectName("accessRoleFeaturesTitle")   # 「X」能用的功能：带着岗位名（数据）
        editor.addWidget(self._role_title)
        self._role_tree = QTreeWidget()
        self._role_tree.setObjectName("accessRoleTree")
        self._role_tree.setColumnCount(1)
        self._role_tree.setHeaderLabels([headers[1]])
        self._role_tree.setUniformRowHeights(True)
        self._role_tree.itemChanged.connect(self._on_tree_item)
        faint = QBrush(QColor(token_color("text.faint")))
        for page in features.PAGES:
            top = QTreeWidgetItem([page.label])
            top.setData(0, _KEY_ROLE, page.key)
            flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
            if page.key in features.ALWAYS:
                top.setForeground(0, faint)             # 恒勾着、改不了
            else:
                flags |= Qt.ItemFlag.ItemIsUserCheckable
            top.setFlags(flags)
            top.setCheckState(0, Qt.CheckState.Checked if page.key in features.ALWAYS else Qt.CheckState.Unchecked)
            for key, zh in page.subs:
                child = QTreeWidgetItem([zh])
                child.setData(0, _KEY_ROLE, key)
                child.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
                               | Qt.ItemFlag.ItemIsUserCheckable)
                child.setCheckState(0, Qt.CheckState.Unchecked)
                top.addChild(child)
            self._role_tree.addTopLevelItem(top)
        self._role_tree.expandAll()
        editor.addWidget(self._role_tree, 1)
        save_row = QHBoxLayout()
        save_row.addStretch(1)
        self._role_save_btn = QPushButton(access_admin.ROLE_SAVE)
        set_btn_role(self._role_save_btn, "primary")
        self._role_save_btn.clicked.connect(self.save_role)
        save_row.addWidget(self._role_save_btn)
        editor.addLayout(save_row)
        body.addLayout(editor, 2)
        col.addLayout(body, 1)

        self._roles_hint = QLabel("")
        self._roles_hint.setObjectName("accessRolesHint")     # 读回来几个岗位 / 存了 / 删了 / 没成的原因
        self._roles_hint.setProperty("class", "infoText")
        self._roles_hint.setWordWrap(True)
        col.addWidget(self._roles_hint)
        self._load_role_editor(None)
        return panel

    # ---------------------------------------------------------------- 文件夹

    def _build_folders(self, access_admin) -> QWidget:
        panel = QWidget()
        col = QVBoxLayout(panel)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(T.px(8))
        bar = QHBoxLayout()
        self._folder_filter = QComboBox()
        self._folder_filter.setObjectName("accessFolderFilter")
        for key, zh in FOLDER_FILTERS:
            self._folder_filter.addItem(zh, key)
        self._folder_filter.currentIndexChanged.connect(lambda _i: self._fill_folders())
        bar.addWidget(self._folder_filter)
        bar.addStretch(1)
        self._assign_btn = QPushButton("指定相关的人…")
        set_btn_role(self._assign_btn, "ghost")
        self._assign_btn.clicked.connect(self.assign_people)
        bar.addWidget(self._assign_btn)
        col.addLayout(bar)
        headers = access_admin.folder_columns()
        self._folder_table = QTableWidget(0, len(headers))
        self._folder_table.setObjectName("accessFolderTable")
        self._folder_table.setHorizontalHeaderLabels(list(headers))
        self._folder_table.verticalHeader().setVisible(False)
        self._folder_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._folder_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._folder_table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self._folder_table.horizontalHeader().setStretchLastSection(True)
        self._folder_table.itemSelectionChanged.connect(self._sync_buttons)
        self._folder_table.cellDoubleClicked.connect(lambda _r, _c: self.assign_people())
        mark_table(self._folder_table)
        from ui.widgets.table_menu import install_row_menu

        self._folder_menu = install_row_menu(
            self._folder_table, kind="order", label="订单号",
            row_getter=lambda i: self._shown_folder(i),
            on_result=lambda t: self._folder_hint.setText(t))
        self._folder_menu.ask_ai.connect(self.ask_ai)
        col.addWidget(self._folder_table, 1)
        self._folder_hint = QLabel("")
        self._folder_hint.setObjectName("accessFolderHint")   # 几个文件夹 / 改了几个 / 没改成的原因
        self._folder_hint.setProperty("class", "infoText")
        self._folder_hint.setWordWrap(True)
        col.addWidget(self._folder_hint)
        return panel

    # ---------------------------------------------------------------- 车间（2026-12-09）

    def _build_shop(self) -> QWidget:
        """「车间」那一段：谁是排单的人、谁做哪几道工序、谁停用（公司库里的车间名单，车间页「车间名单」窗同一个编辑区）。
        本公司的账号都摆（外协不摆），名单里还没有的改了才登记进去；管理员恒是排单的人。"""
        from ui.widgets.shop_crew_dialog import ShopCrewEditor

        panel = QWidget()
        col = QVBoxLayout(panel)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(T.px(8))
        self._shop_hint = NoteLine("")
        self._shop_hint.setObjectName("accessShopHint")      # 几个账号、几个在名单里 / 读不出来的原因（数据与结果）
        col.addWidget(self._shop_hint)
        self._shop_editor = ShopCrewEditor((), (), admin=True, show_post=True)
        self._shop_editor.save_requested.connect(self.save_shop)
        self._shop_editor.ask_ai.connect(self.ask_ai)
        col.addWidget(self._shop_editor, 1)
        return panel

    def _load_shop(self) -> None:
        from bll.errtext import said
        from bll.shop import service, store

        def job(conn) -> dict:
            try:
                return dict(service.crew_board(conn), ok=True)
            except store.ShopUnavailable as exc:
                return {"ok": False, "why": said(exc)}

        self._shop_hint.setText("正在读取…")
        if not self._run_db("shop", job, label="正在读车间名单", on_done=self._on_shop):
            self._shop_hint.setText("上一次还没做完。")

    def _on_shop(self, payload, said: str) -> None:
        if not isinstance(payload, dict) or not payload.get("ok"):
            self._shop_crew, self._shop_steps, self._shop_ok = [], [], False
            self._shop_editor.set_rows([], [])
            self._shop_editor.setEnabled(False)
            why = payload.get("why") if isinstance(payload, dict) else ""
            self._shop_hint.setText(str(why or said or ""))
            return
        self._shop_crew = list(payload.get("rows") or [])
        self._shop_steps = list(payload.get("steps") or [])
        self._shop_ok = True
        self._fill_shop(force=True)

    def _fill_shop(self, *, force: bool = False) -> None:
        """车间名单合上本公司账号再摆（名单与账号各自读回来，谁后到谁重摆）。手上改了还没存的不冲掉（`force` 是名单刚读回来）。"""
        from bll.auth import access_admin
        from bll.shop import service

        if not self._shop_ok:
            return
        if self._shop_editor.dirty() and not force:
            return
        rows = service.crew_rows(self._shop_crew, access_admin.shop_people(self._members, self._roles))
        self._shop_editor.setEnabled(True)
        self._shop_editor.set_rows(rows, self._shop_steps)
        self._shop_hint.setText(service.crew_note(rows))

    def save_shop(self, changes=None) -> str:
        """「车间」那一段的「保存」：改过的那几个人在后台逐个存（`service.save_crew`，谁是排单的人只有管理员能改），
        结果一人一句摆在编辑区底下。返回中文一句话。"""
        from bll.shop import service, text

        if not is_admin():
            return NOT_ADMIN
        changes = self._shop_editor.changes() if changes is None else list(changes)
        if not changes:
            self._shop_editor.show_results([text.CREW_SAME])
            return text.CREW_SAME

        def job(conn) -> dict:
            return service.save_crew(conn, changes)

        def done(payload, said: str) -> None:
            payload = payload if isinstance(payload, dict) else {}
            self._shop_editor.show_results(payload.get("lines") or [said], payload.get("saved") or [])
            saved = set(payload.get("saved") or [])
            if saved:
                rows = {r["username"]: r for r in self._shop_editor.rows()}
                kept = [r for r in self._shop_crew if r.get("username") not in saved]
                self._shop_crew = kept + [dict(rows[u], listed=True) for u in sorted(saved) if u in rows]

        if not self._run_db("shop_save", job, label="正在存车间名单", on_done=done):
            return "上一次还没做完。"
        return "正在存车间名单。"

    # ---------------------------------------------------------------- 进门 / 刷新

    def on_enter(self, params: dict | None = None) -> str:
        self.refresh()
        return self.apply_params(params or {}) if params else ""

    def env_screen(self) -> dict:
        """明言AI 看这一页（2026-12-12）：**只交眼前是哪一段**，名单、岗位、权限的值一个不交。"""
        from activity.env_screen import checked_text, names_only

        return names_only(checked_text(self._tabs.buttons))

    def apply_params(self, params: dict) -> str:
        seg = str(params.get("focus") or "").strip()
        if seg in dict(SEGMENTS):
            self._on_segment(seg)
        return ""

    def on_identity_changed(self) -> None:
        """换了账号：上一个人那份名单不许留在页上。"""
        self._members, self._loaded, self._people, self._folders = [], [], [], []
        self._members_ok = False
        self._roles, self._roles_ok = [], False
        self._role_editing, self._role_new = None, False
        self._fill_people()
        self._fill_roles()
        self._load_role_editor(None)
        self._fill_folders()
        self._shop_crew, self._shop_steps, self._shop_ok = [], [], False
        self._shop_editor.set_rows([], [])
        self._shop_editor.say("")
        self._shop_hint.setText("")
        self._state.setText("" if is_admin() else NOT_ADMIN)

    def refresh(self) -> None:
        if not is_admin():
            self.on_identity_changed()
            return
        self._state.setText("")
        self._load_members()
        self._load_roles()
        self._load_folders()
        self._load_shop()

    def _on_segment(self, key: str) -> None:
        keys = [k for k, _zh in SEGMENTS]
        if key not in keys:
            return
        self._tabs.set_current(key)
        self._stack.setCurrentIndex(keys.index(key))
        self._sync_buttons()

    # ---------------------------------------------------------------- 后台活

    def _run_net(self, key: str, job, *, label: str, writes: bool, on_done) -> bool:
        """要走网络（账号服务）的那一段放后台，跑完在界面线程上调 `on_done(结果, 出错了没有)`。
        同设置页 `_run_job`：BrainTask、退出时等它、`upload_tasks.SYNC` 时当场跑完。同一个 key 在跑时不再起第二件。"""
        if key in self._jobs:
            return False
        from activity import brain_tasks, upload_tasks

        if brain_tasks.quitting():
            return False
        self._jobs[key] = None
        self._sync_buttons()

        def finish(result, failed: bool) -> None:
            self._jobs.pop(key, None)
            try:
                self._sync_buttons()
                if not brain_tasks.quitting():
                    on_done(result, failed)
            except RuntimeError:
                pass

        if upload_tasks.SYNC:
            try:
                result, failed = job(), False
            except Exception as exc:  # noqa: BLE001 - 堆栈只进日志，界面给人话
                print(f"[access] 「{label}」出错：{exc!r}", file=sys.stderr, flush=True)
                result, failed = None, True
            finish(result, failed)
            return True
        task = brain_tasks.BrainTask(
            lambda _client, _cancel, _progress: job(), client_factory=lambda: None,
            label=label, writes=writes, quit_note=_QUIT_SAID.format(label=label) if writes else "")
        task.done.connect(lambda result, err: finish(result, err is not None))
        self._jobs[key] = task
        task.start()
        return True

    def _run_db(self, key: str, job, *, label: str, on_done) -> bool:
        """要连公司库的那一段放后台（`upload_tasks.run_task`）：`job(conn)` 回结果，`on_done(结果, 那一句)`。"""
        if key in self._jobs:
            return False
        from activity import upload_tasks

        self._jobs[key] = None
        self._sync_buttons()

        def done(payload, said, _flag) -> None:
            self._jobs.pop(key, None)
            try:
                self._sync_buttons()
                on_done(payload, said)
            except RuntimeError:
                pass

        task = upload_tasks.run_task(self, lambda conn, _report: job(conn), label=label, on_done=done,
                                     transfer=False, ask_on_quit=False)
        if key in self._jobs:
            self._jobs[key] = task
        return True

    def stop_workers(self) -> None:
        """关窗时（壳层收尾）：等后台那几件停。BrainTask 由 `brain_tasks.wait_all` 统一等，这里只等库的那一件。"""
        for task in list(self._jobs.values()):
            if task is not None and hasattr(task, "wait"):
                try:
                    task.wait()
                except RuntimeError:
                    pass

    # ---------------------------------------------------------------- 人员：读

    def _load_members(self) -> str:
        from bll.auth import access_admin

        self._people_hint.setText("正在读取…")
        if not self._run_net("members", access_admin.list_members, label="正在列出本公司的人", writes=False,
                             on_done=self._on_members):
            self._people_hint.setText("上一次还没做完。")
        return self._people_hint.text()

    def _on_members(self, result, failed: bool, said: str = "", keep_pending: bool = False) -> None:
        """名单回来了：换掉手上那一份。`keep_pending`（新建账号之后重读那一次）：手上改了还没存的那几个人照留
        （连同读回来那一刻的样子，「保存」照旧只发他们改过的那几格），别的人与新建的那个换成读回来的。"""
        from bll.auth import access_admin

        if failed or not isinstance(result, tuple):
            self._people_hint.setText(said or "读取时出了内部错误。")
            return
        members, why = result
        if members is None:
            self._people_hint.setText(said or why)
            return
        loaded = [_copy(m) for m in members]
        if keep_pending:
            held = {u for u, _diff in self.pending()}
            mine = {m.username: m for m in self._members if m.username in held}
            was = {m.username: m for m in self._loaded if m.username in held}
            members = [mine.get(m.username, m) if m.username in was else m for m in members]
            loaded = [_copy(was[m.username]) if m.username in was else m for m in loaded]
        self._members = members
        self._members_ok = True
        self._loaded = loaded
        self._rebuild_people()
        self._fill_people()
        self._fill_folders()
        self._fill_shop()
        if not members:
            self._people_hint.setText(said or access_admin.NO_MEMBERS)
            return
        self._people_hint.setText(said or access_admin.members_note(len(members), len(self._people)))

    def _rebuild_people(self) -> None:
        from bll.auth import access_admin

        self._people = access_admin.roster(self._members, self._seen)

    def _fill_people(self) -> None:
        from bll.auth import access_admin

        t = self._people_table
        self._filling = True
        try:
            t.setRowCount(len(self._members))
            for i, m in enumerate(self._members):
                for c, value in enumerate((m.username, m.name, access_admin.membership_text(m),
                                           access_admin.role_text(m),
                                           access_admin.scope_text(m, self._people, self._members))):
                    t.setItem(i, c, QTableWidgetItem(value))
                # 「等级」那一格（2026-11-26）：不是管理员、等级是普通 / 高级的那几行才摆下拉；不然只摆名字、改不了
                t.removeCellWidget(i, MEMBERSHIP_COL)
                if not m.fixed and m.membership in dict(access_admin.MEMBERSHIP_CHOICES):
                    put_cell_widget(t, i, MEMBERSHIP_COL, self._membership_combo(i, m))
                # 「岗位」那一格：岗位名单在手上、不是管理员那几行才摆下拉；不然只摆名字、改不了
                t.removeCellWidget(i, ROLE_COL)
                if self._roles_ok and not m.fixed:
                    put_cell_widget(t, i, ROLE_COL, self._role_combo(i, m))
                state = access_admin.switches_of(m)          # 管理员：恒看得见、恒不受「只看收集完全」管、维护权限恒有
                switches = [state[k] for k, _zh in access_admin.switch_columns()]
                for j, on in enumerate(switches):
                    item = QTableWidgetItem("")
                    flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
                    if not m.fixed:
                        flags |= Qt.ItemFlag.ItemIsUserCheckable
                    item.setFlags(flags)
                    item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
                    t.setItem(i, TOGGLE_COL0 + j, item)
            t.resizeColumnsToContents()
            # 下拉比字高：行高、「岗位」那一列的宽都按下拉定、上下留空（2026-11-04 原先 30px 的行压着 42px 的下拉，
            # 每一个都叠在下一行上），判据在 `ui/widgets/cell_widgets.py`
            fit_rows(t)
        finally:
            self._filling = False
        self._sync_buttons()

    def _role_combo(self, i: int, m) -> QComboBox:
        """第 i 行「岗位」那一格的下拉：「没有岗位」+ 每个岗位，停在这个人现在的岗位上。"""
        from bll.auth import access_admin

        box = _RoleCombo()
        box.setObjectName("accessRoleCombo")
        box.setAccessibleName(access_admin.member_columns()[ROLE_COL])
        for rid, name in access_admin.role_choices(self._roles):
            box.addItem(name, rid)
        idx = box.findData(m.role_id)
        box.setCurrentIndex(idx if idx >= 0 else 0)
        box.currentIndexChanged.connect(lambda idx, row=i, b=box: self._on_role_pick(row, b, idx))
        return box

    def _membership_combo(self, i: int, m) -> QComboBox:
        """第 i 行「等级」那一格的下拉：普通 / 高级，停在这个人现在的等级上（2026-11-26）。"""
        from bll.auth import access_admin

        box = _RoleCombo()
        box.setObjectName("accessMembershipCombo")
        box.setAccessibleName(access_admin.member_columns()[MEMBERSHIP_COL])
        for code, label in access_admin.MEMBERSHIP_CHOICES:
            box.addItem(label, code)
        idx = box.findData(m.membership)
        box.setCurrentIndex(idx if idx >= 0 else 0)
        box.currentIndexChanged.connect(lambda idx, row=i, b=box: self._on_membership_pick(row, b, idx))
        return box

    # ---------------------------------------------------------------- 人员：改

    def _on_people_item(self, item: QTableWidgetItem) -> None:
        """勾选框改了：只改手上那一份（存的时候再发）。"""
        if self._filling or item.column() < TOGGLE_COL0:
            return
        i = item.row()
        if not (0 <= i < len(self._members)) or self._members[i].fixed:
            return
        from bll.auth import access_admin

        keys = [k for k, _zh in access_admin.switch_columns()]
        j = item.column() - TOGGLE_COL0
        if 0 <= j < len(keys):
            access_admin.set_switch(self._members[i], keys[j], item.checkState() == Qt.CheckState.Checked)
        self._sync_buttons()

    def _on_role_pick(self, i: int, box: QComboBox, idx: int) -> None:
        """「岗位」下拉换了一条：只改手上那一份（存的时候再发）。"""
        if self._filling or not (0 <= i < len(self._members)) or self._members[i].fixed:
            return
        from bll.auth import access_admin

        rid = box.itemData(idx)
        role = next((r for r in self._roles if rid is not None and r.id == rid), None)
        access_admin.set_role(self._members[i], role)
        item = self._people_table.item(i, ROLE_COL)
        if item is not None:
            item.setText(access_admin.role_text(self._members[i]))
        self._sync_buttons()

    def _on_membership_pick(self, i: int, box: QComboBox, idx: int) -> None:
        """「等级」下拉换了一条：只改手上那一份（存的时候再发）。"""
        if self._filling or not (0 <= i < len(self._members)) or self._members[i].fixed:
            return
        from bll.auth import access_admin

        access_admin.set_membership(self._members[i], str(box.itemData(idx) or ""))
        item = self._people_table.item(i, MEMBERSHIP_COL)
        if item is not None:
            item.setText(access_admin.membership_text(self._members[i]))
        self._sync_buttons()

    def _reset_confirm(self, m):
        """重置密码之前那一问（Win7 弹窗关也调它）：问题 + 对象名（铁律 12）。"""
        from ui.widgets.confirm_dialog import ConfirmDialog

        return ConfirmDialog(self.dialog_parent(), access_admin.RESET_BTN, access_admin.RESET_ASK.format(name=m.display),
                             confirm_text=access_admin.RESET_BTN, danger=True)

    def reset_password(self) -> str:
        """「重置密码…」：选中的那个人（不是管理员），先问一句，再在后台把他的密码重置成统一的初始密码。
        返回此刻人员那一段那一行字（测试里当场跑完时就是结果）。"""
        from bll.auth import access_admin

        i = self._people_table.currentRow()
        if not (0 <= i < len(self._members)):
            self._people_hint.setText(access_admin.NO_PERSON_SELECTED)
            return access_admin.NO_PERSON_SELECTED
        m = self._members[i]
        if m.fixed:
            self._people_hint.setText(access_admin.RESET_ADMIN)
            return access_admin.RESET_ADMIN
        if not is_admin():
            self._people_hint.setText(NOT_ADMIN)
            return NOT_ADMIN
        dlg = self._reset_confirm(m)
        self._last_dialog = dlg
        if self._exec_dialogs and int(dlg.exec()) != 1:
            return ""
        self._people_hint.setText(access_admin.RESETTING)
        who = _copy(m)

        def done(result, failed: bool) -> None:
            _ok, said = result if (not failed and isinstance(result, tuple)) else (False, "")
            self._people_hint.setText(said or "重置密码时出了内部错误。")

        if not self._run_net("reset", lambda: access_admin.reset_password(who), label="正在重置密码",
                             writes=True, on_done=done):
            self._people_hint.setText("上一次还没做完。")
        return self._people_hint.text()

    def _on_people_double(self, row: int, column: int) -> None:
        if column == SCOPE_COL:
            self._people_table.selectRow(row)
            self.edit_scope()

    def edit_scope(self) -> str:
        """「改能看到的文件夹…」：给选中那个人挑「全部 / 只看和这些人相关的」。返回结果那一句。"""
        from bll.auth import access_admin
        from ui.widgets.people_picker_dialog import PeoplePickerDialog

        i = self._people_table.currentRow()
        if not (0 <= i < len(self._members)):
            return ""
        m = self._members[i]
        if m.fixed:
            self._people_hint.setText(access_admin.ADMIN_ALL_SCOPE)
            return self._people_hint.text()
        dlg = PeoplePickerDialog(self._people, set(m.scope or ()),
                                 title=access_admin.SCOPE_TITLE.format(name=m.name or m.username),
                                 scope_mode=True, all_on=m.scope is None, fixed_keys={m.key},
                                 parent=self.dialog_parent())
        self._last_dialog = dlg
        if self._exec_dialogs and dlg.exec() != dlg.DialogCode.Accepted:
            return ""
        return self.apply_scope_dialog(i, dlg)

    def apply_scope_dialog(self, i: int, dlg) -> str:
        """把挑人小窗里的选择记到第 i 个人手上那一份（还没存）。用例填完小窗直接调它。"""
        from bll.auth import access_admin

        if not (0 <= i < len(self._members)):
            return ""
        all_on, picked = dlg.values()
        m = self._members[i]
        m.scope = None if all_on else tuple(picked)
        item = self._people_table.item(i, SCOPE_COL)
        if item is not None:
            item.setText(access_admin.scope_text(m, self._people, self._members))
        self._sync_buttons()
        return item.text() if item is not None else ""

    def pending(self) -> list:
        from bll.auth import access_admin

        return access_admin.changes(self._loaded, self._members)

    def save_people(self) -> str:
        """「保存」：只发改过的那几个人；发完再取一遍名单。返回此刻那一行字（测试里当场跑完时就是结果）。"""
        from bll.auth import access_admin

        changed = self.pending()
        if not changed:
            self._people_hint.setText(access_admin.NO_CHANGE)
            return access_admin.NO_CHANGE
        self._people_hint.setText("正在保存…")

        def job():
            return access_admin.save_many(changed), access_admin.list_members()

        def done(result, failed: bool) -> None:
            if failed or not isinstance(result, tuple):
                self._people_hint.setText("保存时出了内部错误。")
                return
            said, listed = result
            self._on_members(listed, False, said=said)

        if not self._run_net("save", job, label="正在保存权限", writes=True, on_done=done):
            self._people_hint.setText("上一次还没做完。")
        return self._people_hint.text()

    # ---------------------------------------------------------------- 人员：新建账号（2026-11-02）

    def _register_dialog(self):
        """「新建账号」那一扇（Win7 弹窗关也调它）：岗位下拉 =「没有岗位」+ 页上已读回的岗位名单（没读回就只有「没有岗位」）。"""
        from bll.auth import access_admin
        from ui.widgets.register_account_dialog import RegisterAccountDialog

        roles = access_admin.role_choices(self._roles if self._roles_ok else [])
        return RegisterAccountDialog(roles, on_submit=self.apply_register_dialog, parent=self.dialog_parent())

    def new_account(self) -> str:
        """「新建账号…」：开小窗填账号、姓名、等级、岗位、密码，点「建账号」在后台建。返回此刻人员那一段那一行字。"""
        if not is_admin() or not self._members_ok:
            return ""
        dlg = self._register_dialog()
        self._last_dialog = dlg
        if self._exec_dialogs:
            dlg.exec()
        return self._people_hint.text()

    def apply_register_dialog(self, dlg) -> str:
        """把小窗里填的交给账号服务建账号（后台，`outsource_admin.register_account`）。成了：关窗、人员那一段的结果行写
        已建账号与初始密码（数据，只显示这一次）、重读名单（手上改了还没存的照留）；没成：窗不关、窗底写原因。
        用例填完小窗直接调它。返回此刻那一句（测试里当场跑完时就是结果）。"""
        from bll.auth import access_admin, outsource_admin

        if not is_admin():
            dlg.set_busy(False, NOT_ADMIN)
            return NOT_ADMIN
        values = dlg.values()
        out = [outsource_admin.REGISTERING]

        def job():
            ok, said, _password = outsource_admin.register_account(
                values["username"], values["name"], values["membership"], values["role_id"], values["password"])
            listed = None
            if ok:
                try:                     # 初始密码只回这一次：重读名单出了什么事也不许把建成的那一句弄丢
                    listed = access_admin.list_members()
                except Exception as exc:  # noqa: BLE001 - 堆栈只进日志
                    _log.warning("新建账号之后重读名单出错：%r", exc)
            return ok, said, listed

        def done(result, failed: bool) -> None:
            ok, said, listed = result if (not failed and isinstance(result, tuple)) else (False, "", None)
            said = said or "新建账号时出了内部错误。"
            out[0] = said
            if not ok:
                if dlg.is_closed():
                    self._people_hint.setText(said)      # 窗已经关了：原因落到页上，不丢
                else:
                    dlg.set_busy(False, said)
                return
            if not dlg.is_closed():
                dlg.accept()
            self._count_new_member(values["role_id"], values["username"])
            self._on_members(listed, False, said=said, keep_pending=True)

        dlg.set_busy(True, outsource_admin.REGISTERING)
        if not self._run_net("register", job, label="正在新建账号", writes=True, on_done=done):
            out[0] = "上一次还没做完。"
            dlg.set_busy(False, out[0])
        return out[0]

    def _count_new_member(self, role_id, username: str) -> None:
        """新建的那个人分了岗位：岗位表那一行的人数跟着加一（不重读岗位——重读会把编辑区里没存的改动冲掉）。"""
        if role_id is None or not self._roles_ok:
            return
        from dataclasses import replace

        bumped = {}
        for i, r in enumerate(self._roles):
            if r.id == role_id and username not in r.members:
                bumped[i] = replace(r, members=tuple(r.members) + (username,))
        if not bumped:
            return
        for i, r in bumped.items():
            self._roles[i] = r
            if self._role_editing is not None and self._role_editing.id == r.id:
                self._role_editing = r
        self._fill_roles()

    def unsaved_reason(self) -> str:
        """退出时问一句用（同客户页）：手上有改过还没存的权限 / 岗位。"""
        parts = []
        n = len(self.pending())
        if n:
            parts.append(f"权限管理里有 {n} 个人的权限改了还没保存")
        if self._role_dirty():
            parts.append(access_admin.ROLE_UNSAVED)
        if self._shop_editor.dirty():
            parts.append(access_admin.SHOP_UNSAVED)
        return "；".join(parts)

    # ---------------------------------------------------------------- 岗位：读

    def _load_roles(self) -> None:
        from bll.auth import access_admin

        self._roles_hint.setText("正在读取…")
        if not self._run_net("roles", access_admin.list_roles, label="正在列出岗位", writes=False,
                             on_done=self._on_roles):
            self._roles_hint.setText("上一次还没做完。")

    def _on_roles(self, result, failed: bool, said: str = "", select_id=None) -> None:
        """岗位名单回来了：摆表、换掉人员那一段的下拉。读不出：那一格只摆名字、原因写在页头下面那一行。"""
        from bll.auth import access_admin

        why = ""
        roles = None
        if failed or not isinstance(result, tuple):
            why = "岗位读取时出了内部错误。"
        else:
            roles, why = result
        if roles is None:
            self._roles, self._roles_ok = [], False
            self._state.setText(said or why)
            self._roles_hint.setText(said or why)
            self._fill_roles()
            self._load_role_editor(None)
            self._fill_people()
            self._fill_shop()
            return
        self._roles, self._roles_ok = list(roles), True
        if select_id is None and self._role_editing is not None:
            select_id = self._role_editing.id
        keep = next((r for r in self._roles if select_id is not None and r.id == select_id), None)
        self._role_editing, self._role_new = keep, False
        self._fill_roles()
        self._load_role_editor(keep)
        self._fill_people()
        self._fill_shop()
        self._roles_hint.setText(said or access_admin.roles_note(len(self._roles)))

    def _fill_roles(self) -> None:
        from bll.auth import access_admin

        t = self._role_table
        self._filling = True
        try:
            t.setRowCount(len(self._roles))
            for i, r in enumerate(self._roles):
                for c, value in enumerate((r.name, access_admin.role_features_text(r), str(len(r.members)))):
                    t.setItem(i, c, QTableWidgetItem(value))
            t.resizeColumnsToContents()
            row = next((i for i, r in enumerate(self._roles)
                        if self._role_editing is not None and r.id == self._role_editing.id), -1)
            t.blockSignals(True)
            try:
                if row >= 0:
                    t.selectRow(row)
                else:
                    t.clearSelection()
                    t.setCurrentCell(-1, -1)
            finally:
                t.blockSignals(False)
        finally:
            self._filling = False
        self._sync_buttons()

    def _on_role_row(self) -> None:
        """表里点了一个岗位：右边编辑区换成它。"""
        if self._filling:
            return
        i = self._role_table.currentRow()
        role = self._roles[i] if 0 <= i < len(self._roles) else None
        if role is None or not self._role_table.selectionModel().selectedRows():
            return
        self._role_editing, self._role_new = role, False
        self._load_role_editor(role)

    # ---------------------------------------------------------------- 岗位：编辑区

    def _load_role_editor(self, role) -> None:
        """把一个岗位摆进编辑区（None = 清空：没选中 / 新建一个没存的）。"""
        from bll.auth import features

        granted = role.granted() if role is not None else set(features.ALWAYS)
        self._tree_filling = True
        try:
            self._role_name.setText(role.name if role is not None else "")
            self._role_outsourcer.setChecked(bool(role is not None and role.outsourcer))
            for top in self._top_items():
                page = features.PAGE_BY_KEY.get(top.data(0, _KEY_ROLE))
                on = page is not None and (page.key in granted or page.key in features.ALWAYS)
                subs_on = 0
                for k in range(top.childCount()):
                    child = top.child(k)
                    sub_on = on and child.data(0, _KEY_ROLE) in granted
                    child.setCheckState(0, Qt.CheckState.Checked if sub_on else Qt.CheckState.Unchecked)
                    subs_on += int(sub_on)
                always = page is not None and page.key in features.ALWAYS
                top.setCheckState(0, Qt.CheckState.Checked if always else _page_state(on, subs_on, top.childCount()))
        finally:
            self._tree_filling = False
        self._sync_role_title()
        self._sync_buttons()

    def _top_items(self) -> list:
        tree = self._role_tree
        return [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]

    def _tree_keys(self) -> set:
        """功能树此刻勾着的具体键（父项半勾也算这一页勾着；「设置」恒在）。"""
        from bll.auth import features

        out = set(features.ALWAYS)
        for top in self._top_items():
            if top.checkState(0) == Qt.CheckState.Unchecked:
                continue
            out.add(top.data(0, _KEY_ROLE))
            for k in range(top.childCount()):
                child = top.child(k)
                if child.checkState(0) == Qt.CheckState.Checked:
                    out.add(child.data(0, _KEY_ROLE))
        return out

    def _on_tree_item(self, item, column: int) -> None:
        """勾了一格：父项带着整页走，子项勾上时它那一页跟着勾上；「设置」的父项改不动。"""
        if self._tree_filling or column != 0:
            return
        from bll.auth import features

        self._tree_filling = True
        try:
            parent = item.parent()
            if parent is None:
                key = item.data(0, _KEY_ROLE)
                state = item.checkState(0)
                if key in features.ALWAYS:
                    if state != Qt.CheckState.Checked:
                        item.setCheckState(0, Qt.CheckState.Checked)
                elif state in (Qt.CheckState.Checked, Qt.CheckState.Unchecked):
                    for k in range(item.childCount()):
                        item.child(k).setCheckState(0, state)
            elif parent.data(0, _KEY_ROLE) in features.ALWAYS:
                parent.setCheckState(0, Qt.CheckState.Checked)       # 「设置」的父项恒整勾，子项各勾各的
            else:
                on = parent.checkState(0) != Qt.CheckState.Unchecked or item.checkState(0) == Qt.CheckState.Checked
                subs_on = sum(1 for k in range(parent.childCount())
                              if parent.child(k).checkState(0) == Qt.CheckState.Checked)
                parent.setCheckState(0, _page_state(on, subs_on, parent.childCount()))
        finally:
            self._tree_filling = False
        self._sync_buttons()

    def _on_role_name(self, _text: str) -> None:
        self._sync_role_title()
        self._sync_buttons()

    def _sync_role_title(self) -> None:
        from bll.auth import access_admin

        name = self._role_name.text().strip()
        editing = self._role_new or self._role_editing is not None
        self._role_title.setText(access_admin.ROLE_FEATURES_TITLE.format(name=name) if editing and name else "")

    def _role_dirty(self) -> bool:
        """编辑区里有没有改了还没存的：新岗位写了名字 / 勾了东西，或改了已有的一格。"""
        from bll.auth import access_admin, features

        if self._role_new:
            return (bool(self._role_name.text().strip()) or bool(self._tree_keys() - set(features.ALWAYS))
                    or self._role_outsourcer.isChecked())
        if self._role_editing is None:
            return False
        return bool(access_admin.role_changed(self._role_editing, self._role_name.text(), self._tree_keys(),
                                              outsourcer=self._role_outsourcer.isChecked()))

    # ---------------------------------------------------------------- 岗位：改

    def new_role(self) -> None:
        """「新建岗位」：编辑区清成一个没存的新岗位（名字空、什么都不勾），存的时候走 `create_role`。"""
        self._role_editing, self._role_new = None, True
        t = self._role_table
        t.blockSignals(True)
        try:
            t.clearSelection()
            t.setCurrentCell(-1, -1)
        finally:
            t.blockSignals(False)
        self._load_role_editor(None)
        self._role_name.setFocus()

    def _name_taken(self, name: str, except_id=None) -> bool:
        return any(r.name == name and r.id != except_id for r in self._roles)

    def save_role(self) -> str:
        """「保存这个岗位」：新的走 `create_role`，已有的只发改过的那几格（`role_changed`）；存成了重读名单。返回此刻那一行字。"""
        from bll.auth import access_admin, features

        name = self._role_name.text().strip()
        keys = self._tree_keys()
        outsourcer = self._role_outsourcer.isChecked()
        if self._role_new:
            if not name:
                self._roles_hint.setText(access_admin.ROLE_NAME_EMPTY)
                return self._roles_hint.text()
            if self._name_taken(name):
                self._roles_hint.setText(access_admin.ROLE_NAME_TAKEN.format(name=name))
                return self._roles_hint.text()
            wanted = features.compact(keys)

            def job():
                return access_admin.create_role(name, wanted, outsourcer=outsourcer), access_admin.list_roles()

            saying = access_admin.ROLE_CREATED
        elif self._role_editing is not None:
            editing = self._role_editing
            diff = access_admin.role_changed(editing, name, keys, outsourcer=outsourcer)
            if not diff:
                self._roles_hint.setText(access_admin.NO_CHANGE)
                return access_admin.NO_CHANGE
            if "name" in diff and self._name_taken(diff["name"], except_id=editing.id):
                self._roles_hint.setText(access_admin.ROLE_NAME_TAKEN.format(name=diff["name"]))
                return self._roles_hint.text()

            def job():
                return access_admin.update_role(editing.id, **diff), access_admin.list_roles()

            saying = access_admin.ROLE_SAVED
        else:
            self._roles_hint.setText(access_admin.ROLE_NONE_SELECTED)
            return access_admin.ROLE_NONE_SELECTED
        self._roles_hint.setText("正在保存…")

        def done(result, failed: bool) -> None:
            if failed or not isinstance(result, tuple):
                self._roles_hint.setText("保存时出了内部错误。")
                return
            (role, why), listed = result
            if role is None:
                self._roles_hint.setText(why)
                return
            self._on_roles(listed, False, said=saying.format(name=role.name), select_id=role.id)

        if not self._run_net("role_save", job, label="正在保存岗位", writes=True, on_done=done):
            self._roles_hint.setText("上一次还没做完。")
        return self._roles_hint.text()

    def _delete_confirm(self, name: str):
        """删岗位之前那一问（Win7 弹窗关也调它）。"""
        from ui.widgets.confirm_dialog import ConfirmDialog

        return ConfirmDialog(self.dialog_parent(), access_admin.ROLE_DELETE, access_admin.ROLE_DELETE_ASK.format(name=name),
                             confirm_text="删除", danger=True)

    def delete_role(self) -> str:
        """「删除岗位」：选中的那个，先问一句再发 `delete_role`；上面还有人的不发、照实说。返回此刻那一行字。"""
        from bll.auth import access_admin

        i = self._role_table.currentRow()
        role = self._roles[i] if 0 <= i < len(self._roles) and not self._role_new else None
        if role is None:
            self._roles_hint.setText(access_admin.ROLE_NONE_SELECTED)
            return access_admin.ROLE_NONE_SELECTED
        if role.members:
            self._roles_hint.setText(access_admin.ROLE_HAS_MEMBERS.format(name=role.name, n=len(role.members)))
            return self._roles_hint.text()
        dlg = self._delete_confirm(role.name)
        self._last_dialog = dlg
        if self._exec_dialogs and int(dlg.exec()) != 1:
            return ""
        self._roles_hint.setText("正在删除…")

        def job():
            return access_admin.delete_role(role.id), access_admin.list_roles()

        def done(result, failed: bool) -> None:
            if failed or not isinstance(result, tuple):
                self._roles_hint.setText("删除时出了内部错误。")
                return
            (ok, why), listed = result
            if not ok:
                self._roles_hint.setText(why)
                return
            if self._role_editing is not None and self._role_editing.id == role.id:
                self._role_editing = None
            self._on_roles(listed, False, said=access_admin.ROLE_DELETED.format(name=role.name))

        if not self._run_net("role_delete", job, label="正在删除岗位", writes=True, on_done=done):
            self._roles_hint.setText("上一次还没做完。")
        return self._roles_hint.text()

    # ---------------------------------------------------------------- 文件夹：读

    def _load_folders(self) -> None:
        from bll.auth import access_admin

        self._folder_hint.setText("正在读取…")
        if not self._run_db("folders", access_admin.folder_rows, label="正在列出订单文件夹", on_done=self._on_folders):
            self._folder_hint.setText("上一次还没做完。")

    def _on_folders(self, payload, said: str) -> None:
        if not isinstance(payload, dict):
            self._folder_hint.setText(said or "读取时出了内部错误。")
            return
        self._folders = list(payload["rows"])
        self._seen = list(payload["seen"])
        self._rebuild_people()
        self._fill_people()
        self._fill_folders()

    def _shown_folders(self) -> list[dict]:
        from bll.auth import access_admin

        return access_admin.shown_folders(self._folders, self._folder_filter.currentData() or "all")

    def _shown_folder(self, i: int) -> dict | None:
        shown = self._shown_folders()
        return shown[i] if 0 <= i < len(shown) else None

    def _fill_folders(self) -> None:
        from bll.auth import access_admin
        from bll.store.order_ops import order_no_text

        shown = self._shown_folders()
        t = self._folder_table
        t.setRowCount(len(shown))
        for i, r in enumerate(shown):
            values = (order_no_text(r), str(r.get("customer") or ""), str(r.get("project_name") or ""),
                      "、".join(access_admin.labels(r.get("auto"), self._people, self._members)),
                      "、".join(access_admin.labels(r.get("manual"), self._people, self._members)))
            for c, value in enumerate(values):
                t.setItem(i, c, QTableWidgetItem(value))
        t.resizeColumnsToContents()
        unknown = sum(1 for r in self._folders if access_admin.unknown_folder(r))
        if self._folders:
            self._folder_hint.setText(access_admin.folders_note(len(self._folders), unknown))
        self._sync_buttons()

    def _selected_folders(self) -> list[dict]:
        rows = sorted({ix.row() for ix in self._folder_table.selectionModel().selectedRows()})
        shown = self._shown_folders()
        return [shown[i] for i in rows if 0 <= i < len(shown)]

    # ---------------------------------------------------------------- 文件夹：改

    def assign_people(self) -> str:
        """「指定相关的人…」：给选中的几个文件夹整份换掉「指定的人」（一个都不勾 = 清掉）。返回结果那一句。"""
        from ui.widgets.people_picker_dialog import PeoplePickerDialog

        picked = self._selected_folders()
        if not picked:
            return ""
        common = set(picked[0].get("manual") or ())
        for r in picked[1:]:
            common &= set(r.get("manual") or ())
        from bll.auth import access_admin

        dlg = PeoplePickerDialog(self._people, common, title=access_admin.ASSIGN_TITLE, scope_mode=False,
                                 parent=self.dialog_parent())
        self._last_dialog = dlg
        if self._exec_dialogs and dlg.exec() != dlg.DialogCode.Accepted:
            return ""
        return self.apply_assign_dialog(picked, dlg)

    def apply_assign_dialog(self, folders: list[dict], dlg) -> str:
        """把小窗里勾的人写进这几个文件夹（后台连库）。用例填完小窗直接调它。返回此刻那一行字。"""
        from bll.auth import access_admin
        from bll.store import folder_people

        _all, keys = dlg.values()
        ids = [int(r["id"]) for r in folders]
        names = "、".join(access_admin.labels(keys, self._people, self._members))

        def job(conn):
            return folder_people.set_manual(conn, ids, keys, said_people=names)

        def done(payload, said: str) -> None:
            if isinstance(payload, int):
                self._load_folders_then(access_admin.assigned_said(payload))
            else:
                self._folder_hint.setText(said or "保存时出了内部错误。")

        self._folder_hint.setText("正在保存…")
        if not self._run_db("assign", job, label="正在指定相关的人", on_done=done):
            self._folder_hint.setText("上一次还没做完。")
        return self._folder_hint.text()

    def _load_folders_then(self, said: str) -> None:
        """改完再列一遍；列完那一行字换成刚才的结果。"""
        def after(payload, why: str) -> None:
            self._on_folders(payload, why)
            if isinstance(payload, dict):
                self._folder_hint.setText(said)

        from bll.auth import access_admin

        if not self._run_db("folders", access_admin.folder_rows, label="正在列出订单文件夹", on_done=after):
            self._folder_hint.setText(said)

    # ---------------------------------------------------------------- 键的灰亮

    def _sync_buttons(self) -> None:
        admin = is_admin()
        busy = bool(self._jobs)
        i = self._people_table.currentRow() if hasattr(self, "_people_table") else -1
        selected = 0 <= i < len(self._members) and not self._members[i].fixed
        role_busy = "role_save" in self._jobs or "role_delete" in self._jobs or "roles" in self._jobs
        roles_ready = admin and getattr(self, "_roles_ok", False) and not role_busy
        ri = self._role_table.currentRow() if hasattr(self, "_role_table") else -1
        role_picked = 0 <= ri < len(self._roles) and not self._role_new
        editing = self._role_new or self._role_editing is not None
        for btn, on in ((getattr(self, "_scope_btn", None), admin and selected),
                        (getattr(self, "_reset_btn", None), admin and selected and "reset" not in self._jobs),
                        (getattr(self, "_register_btn", None),
                         admin and getattr(self, "_members_ok", False) and "register" not in self._jobs),
                        (getattr(self, "_save_btn", None), admin and not busy and bool(self._members)),
                        (getattr(self, "_assign_btn", None),
                         admin and "assign" not in self._jobs and bool(self._folders)
                         and bool(self._folder_table.selectionModel().selectedRows())),
                        (getattr(self, "_refresh_btn", None), admin),
                        (getattr(self, "_role_new_btn", None), roles_ready),
                        (getattr(self, "_role_delete_btn", None), roles_ready and role_picked),
                        (getattr(self, "_role_save_btn", None), roles_ready and editing),
                        (getattr(self, "_role_name", None), roles_ready and editing),
                        (getattr(self, "_role_outsourcer", None), roles_ready and editing),
                        (getattr(self, "_role_tree", None), roles_ready and editing)):
            if btn is not None:
                btn.setEnabled(bool(on))
        editor = getattr(self, "_shop_editor", None)
        if editor is not None:
            editor.set_busy(not admin or "shop_save" in self._jobs or "shop" in self._jobs)


def _page_state(on: bool, subs_on: int, subs: int) -> Qt.CheckState:
    """一页的父项该画成哪一种：没勾 / 整页（子功能都勾了，或这一页没有子功能）/ 半勾（页勾了、子功能没全勾）。"""
    if not on:
        return Qt.CheckState.Unchecked
    if subs == 0 or subs_on == subs:
        return Qt.CheckState.Checked
    return Qt.CheckState.PartiallyChecked


def _copy(m):
    from dataclasses import replace

    return replace(m)
