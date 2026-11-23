"""壳层那一侧关于小眼睛的全部逻辑（2026-09-25，P7「小眼睛上桌面」）。

用户原话：「右下角一直存在着一个ai助手的图标，点击就可以展开ai会话界面（我们的助手点击是展开
功能气泡，双击是展开会话页面，默认半屏展开）……这个助手就是我们的小眼睛，功能以及设计好了，
就是美术风格要统一，以及要在所有窗口之上悬浮，可以像豆包ai一样在应用最小化的时候依然存在于桌面上。」

为什么单拆一个模块（D12）：眼睛从主窗口的子控件变成桌面上的顶层窗之后，「主窗口在不在桌面上」
成了每一条规矩的前提，这一摊逻辑有三百来行，留在 `main_window.py` 里会和外壳改版天天撞车。
`MainWindow` 只留 `_eye / _bubbles / _dock / _eye_ctl` 四个名字和三个一行转调：
`_load_eye_position`（设置页改了开关后重摆，经 `eye_reload_handler`）、`set_eye_state`（对话页换状态外圈，
经 `eye_state_handler`）、`_return_dock_for`（壳层切页 / 开窗 / 分屏之前把小窗借走的控件还回来）。
眼睛与泡的信号接的是本控制器自己的方法；截图（`main._shoot_eye`，`--shots` 那条，不是 `--selftest`）
直接调 `win._eye_ctl.on_eye_clicked()`，用例直接调 `on_eye_clicked()` / `on_bubble_picked()` /
`on_eye_menu()`；自检真 exec 的是眼睛自己的右键菜单（`_eye.show_menu`）。原先另有四个只剩用例在调的转调
（`_on_eye_clicked` / `_on_bubble_picked` / `_on_eye_menu` / `open_workbench`），这里还写着「设置页、自检、
外壳按这几个名字找」——那句话 2026-10-04 查实不成立，四个转调随卡顿与瘦身第五波删了。

**眼睛不说话**（2026-09-25 用户拍板：「眼睛气泡不要切到一个页面就自己开始说话，最好一句话都不说，
只当一个桌面助手的作用」）：切页的引导气泡（`maybe_guide` / `eye.tips` / `eye.seen`）、主窗口最小化时
在眼睛旁边说的那句结果（`eye.say` / `notice_ms`）、右键菜单的「重新显示各页引导」全删了。壳层要说的
一律进主窗口的状态条（`_tell`）；主窗口最小化着又出了问题，眼睛只亮红圈、把那句话挂在悬停说明里。

**主窗口在桌面上 / 最小化了，是两套规矩**（改版计划「统一接口约定」定稿，压过设计稿）：
- 主窗口摆在桌面上：点「明言AI」那个泡、双击眼睛，都打开**窗里右半边**的明言AI 栏
  （`MainWindow.open_ai_panel`）——窗就在眼前，另开一扇浮窗是多此一举；「整理」「核对」照旧
  开眼睛头上那扇小窗（那一页正摆在人眼前、或者开在单独窗口里时如实拒绝）。
- 主窗口最小化了：泡开眼睛头上那扇小窗；双击开**桌面右半边**的半屏对话（眼睛那块屏的可用区、占满整高）。
  这时「那一页正摆在人眼前」不成立（主窗口看不见），照借。
- 主窗口一恢复，半屏对话交还给窗里的明言AI 栏（D6）；小窗照旧浮着，只是它借着的恰好是窗里
  此刻摆着的那一页时，还回去并说一句。
- 眼睛**只在半屏对话开着时**让开（D7，它会压在对话上）；关了就回来。关掉的眼睛（设置里「不显示」）
  照旧关着。
- 右键「打开小对话框」字面上就是小窗：不管主窗口在不在，都开眼睛头上那扇小对话窗。
- **后台运行**（2026-11-23 用户：「加上后台运行选项，只让小眼睛在桌面上」）：主窗口 `hide()`、任务栏上也没有它
  （`MainWindow.go_background`），这里一律当「主窗口不在桌面上」——同最小化那一套。拉回来的几条路
  （`restore_main_window`、右键「显示主窗口」）都认得它；眼睛设成不显示时不转（`eye_on_desktop` 为假），
  在后台时从右键关掉眼睛会先把主窗口拉回来——桌面上不许什么都不剩。右键「退出」在后台时是唯一的出口。

**眼睛等主窗口第一次露面之后才出来**：建窗口（离屏自检、用例、Win7 排查）不许凭空弹出一只眼睛。

测试里主窗口常常建了不关：眼睛与它名下的几扇窗是没有父控件的顶层窗，主窗口一析构，
`destroyed` 连着的 `hide` 当场把它们藏起来（计时器随之停），`deleteLater` 等下一次事件循环再删
——一个用例留下的窗不会露在后面几千个用例的桌面上。

**「新建订单文件夹」那一颗泡（2026-10-08）**开的小窗没有页面可借：本控制器养着一块
`activity/eye_new_folder.NewFolderPanel`（第一次用到才建），经小窗的 `page_getter("new_folder")` 交过去。
它建成一单时（`created`）这里刷新阶段与首页文件夹、把那句结果写进底栏；它的「打开文件夹」（`open_folder`）
这里收起小窗、拉回主窗口、进那一单的文件夹（资源页 `apply_params(order_id=)` 那一条）。
它不是哪一页，所以「那一页正摆在人眼前就不借」那两道判断对它不适用。

纯壳层：这里不画任何东西、不存业务数据；配置只动 `eye` 那一段。
"""

from __future__ import annotations

import sys

from PySide6.QtCore import QObject
from PySide6.QtGui import QGuiApplication

from bll.version import AI_NAME
from ui.widgets.eye_assistant import EyeAssistant, eye_setting, show_quietly
from ui.widgets.eye_bubbles import EyeBubbleMenu
from ui.widgets.eye_dock import EyeDock


class EyeController(QObject):
    """眼睛、四个泡、小窗口三样的主人。父对象是主窗口（跟着它走），但那三样是没有父控件的窗。"""

    def __init__(self, window) -> None:
        super().__init__(window)
        self._win = window
        #: 半屏对话开着，眼睛让开了（D7）
        self._parked = False
        #: 设置里是不是开着（`eye.enabled`）；`load_position` 每次现读
        self._enabled = True
        #: 主窗口露过面没有（露过面之后眼睛才出来）
        self._seen_up = False
        self._disposed = False
        #: 跳转途中拉回主窗口时置上：那一刻不判「小窗借的正是眼前这一页」（见 restore_main_window）
        self._skip_page_handback = False

        self.eye = EyeAssistant()
        self.bubbles = EyeBubbleMenu(self.eye)
        self.bubbles.hide()
        #: 「新建订单文件夹」那块面板（第一次用到才建，见文件头末节）
        self._new_folder = None
        self.dock = EyeDock(self._dock_part, self.eye)

        self.eye.clicked.connect(self.on_eye_clicked)
        self.eye.double_clicked.connect(self.on_eye_double_clicked)
        self.eye.hovered.connect(self.bubbles.note_hover)
        # 可用区变了（任务栏挪位、改分辨率）：小窗 / 半屏窗也照新可用区重摆——原先只接了加屏 / 拔屏 /
        # 换主屏，半屏窗还顶着老高度压在任务栏上、小窗整个落在屏外（P7 复核实测）
        self.eye.area_changed.connect(self._on_eye_area_changed)
        self.eye.menu_action.connect(self.on_eye_menu)
        self.eye.attach_popup(self.bubbles)
        self.bubbles.picked.connect(self.on_bubble_picked)
        self.dock.open_page.connect(self.on_dock_open_page)
        self.dock.closed.connect(self.on_dock_closed)
        self.dock.mode_changed.connect(self._on_dock_mode)

        # 插拔屏、换主屏：眼睛与小窗按新的可用区重摆
        self._app_hooks = []
        app = QGuiApplication.instance()
        if app is not None:
            for signal in (app.screenAdded, app.screenRemoved, app.primaryScreenChanged):
                signal.connect(self.on_screens_changed)
                self._app_hooks.append(signal)

        # 兜底：主窗口没走 closeEvent 就被析构了（用例里常见）——藏起来当场停计时器，删留给事件循环
        for widget in (self.bubbles, self.dock, self.eye):
            window.destroyed.connect(widget.hide)
        window.destroyed.connect(self.eye.deleteLater)

    # ---------------------------------------------------------------- 小窗要摆的东西

    def _dock_part(self, key: str):
        """小窗按 key 要东西：页面 key 给那一页（借），`new_folder` 给本控制器养着的那块面板。"""
        if key == "new_folder":
            return self._new_folder_panel()
        return self._win._pages.get(key)                        # noqa: SLF001

    def _new_folder_panel(self):
        if self._new_folder is None:
            from activity.eye_new_folder import NewFolderPanel

            panel = NewFolderPanel()
            win = self._win
            # 上传进度照各页面那样交给底栏（主窗口最小化时看不见，面板上自己有转圈与结果那一句）
            panel.progress_sink = getattr(getattr(win, "_footer", None), "set_progress", None)
            panel.progress_done = getattr(win, "_clear_progress_if_idle", None)
            panel.created.connect(self._on_folder_created)
            panel.open_folder.connect(self._on_open_new_folder)
            self._new_folder = panel
        return self._new_folder

    def _on_folder_created(self, _oid: int, said: str) -> None:
        """库里多了一单：阶段与首页文件夹要重算；结果写进底栏（小窗关了也看得到）。"""
        if self._disposed:
            return
        win = self._win
        refresh = getattr(win, "_request_stage_refresh", None)
        if callable(refresh):
            refresh()
        if said:
            win.show_status(said)

    def _on_open_new_folder(self, oid: int) -> None:
        """面板上的「打开文件夹」：收起小窗、拉回主窗口、进这一单的文件夹。"""
        if self._disposed:
            return
        self.dock.close_dock()
        self.bubbles.hide()
        self.restore_main_window()
        win = self._win
        self._tell(win._go("orders", {"order_id": int(oid)}))    # noqa: SLF001
        try:
            win.raise_()
            win.activateWindow()
        except RuntimeError:
            pass

    # ---------------------------------------------------------------- 主窗口的样子

    def eye_on_desktop(self) -> bool:
        """眼睛这会儿在桌面上当得了入口：设置里开着、主窗口露过面（眼睛已经出来了）、没收尾。

        后台运行（2026-11-23）只在这时才转——转过去之后桌面上只剩它。半屏对话开着时眼睛让开了（`_parked`），
        那时对话那扇窗就在桌面上，照样算。"""
        return bool(not self._disposed and self._enabled and self._seen_up)

    def main_window_is_up(self) -> bool:
        """主窗口摆在桌面上（显示着、没最小化）。后台运行时（`hide()` 了）为假，同最小化。"""
        win = self._win
        try:
            return bool(win.isVisible() and not win.isMinimized())
        except RuntimeError:
            return False

    def restore_main_window(self, *, navigating: bool = False) -> bool:
        """主窗口最小化着就拉回来（原先是最大化的就还原成最大化）。返回拉没拉。

        还没显示过的主窗口（离屏自检、用例）不动它——别替谁把窗口弹出来。
        `navigating=True`（`_go` 里调）：这是跳转途中，拉回来那一刻摆着的还是跳之前那一页，
        「小窗借的正是眼前这一页就还回去」那条不在这时判（P7 复核：从核对小窗里双击一条发现跳去 Excel，
        核对小窗被收掉、底栏还说「放回这一页」而眼前是 Excel）；目标页借出去的东西由 `_return_dock_for` 还。
        """
        win = self._win
        try:
            # 在后台运行（2026-11-23）：窗口是藏着的，不是「还没显示过」——拉回来
            away = bool(getattr(win, "in_background", lambda: False)())
            if not away and (win.isHidden() or not win.isMinimized()):
                return False
            self._skip_page_handback = navigating
            try:
                if away:
                    win.leave_background()
                else:
                    win._raise_window(win)      # noqa: SLF001 - 外壳那一份「抬到眼前」，判据只此一处
            finally:
                self._skip_page_handback = False
        except RuntimeError:
            return False
        return True

    def on_main_window_state_changed(self) -> None:
        """主窗口显示 / 最小化 / 还原（`showEvent` 与 `changeEvent` 都转到这儿）。"""
        if self._disposed:
            return
        win = self._win
        try:
            visible = win.isVisible()
        except RuntimeError:
            return
        if visible and not self._seen_up:
            # 主窗口第一次露面：眼睛这才出来。**不用替主窗口把活动状态要回来**：Qt 先发 showEvent
            # 再把主窗口真正摆上屏，眼睛这一下排在主窗口前面，最后活动的照样是主窗口（离屏实测）；
            # 反过来在主窗口还没上屏时去激活它，真机上是对一扇还不存在的窗 SetForegroundWindow
            self._seen_up = True
            self._show_eye()
        if self.main_window_is_up():
            self.on_main_window_shown()
        else:
            self.bubbles.hide()

    def on_main_window_shown(self) -> None:
        """主窗口回到桌面上（D6）。可重入：显示与状态变化各来一趟。"""
        dock = self.dock
        key = dock.current_key()
        if not key:
            return
        win = self._win
        if key == "chat":
            if dock.mode() != "half":
                return              # 小对话窗照旧浮着（人右键点出来的就是它）
            dock.close_dock()
            # 一律交还到窗里**右半屏的 AI 栏**（计划 D6），哪怕借之前它占满着工作区（P7 复核）：
            # 照原样还成占满，紧接着的那次跳转（AI 开页面、功能栏链接——正是它把窗口拉回来的）一切页
            # 就把对话收掉了，回答还在往一个看不见的对话里写。open_ai_panel 对已经在右栏的只放光标
            win.open_ai_panel(focus=True)
            return
        if self._skip_page_handback:
            return                  # 正在跳转途中拉回窗口：此刻摆着的还是跳之前那一页，不该据此收小窗
        if key in win.visible_page_keys():
            # 小窗借着的恰好是窗里此刻摆着的那一页（分屏时两格里的任一页都算，2026-09-28）：
            # 还回去，不然人一抬头就看见一页缺了几块
            dock.close_dock()
            title = getattr(win._pages.get(key), "page_title", key) or key   # noqa: SLF001
            self._tell(f"「{title}」小窗口里的东西已经放回这一页。")

    # ---------------------------------------------------------------- 眼睛本身

    def load_position(self) -> None:
        """读配置摆好眼睛。**可重入**——设置页改了开关后再调一次即可生效，不用重启
        （用户反馈第 18 条：`eye.enabled` 原先只在启动时读一次，设置里怎么改都关不掉）。"""
        if self._disposed:
            return
        self._enabled = bool(eye_setting("enabled"))
        if not self._enabled:
            self.eye.hide()
            # 眼睛关掉了，从它身上长出来的那两层也要收干净——尤其小窗，
            # 借着页面控件不还的话那一页就空着一块
            self.bubbles.hide()
            self.dock.close_dock()
            return
        offset = eye_setting("offset")
        self.eye.set_screen_name(eye_setting("screen"))
        self.eye.set_corner(eye_setting("corner"), (offset[0], offset[1]))
        self._show_eye()

    def _show_eye(self) -> None:
        if (self._disposed or self._parked or not self._enabled or not self._seen_up
                or not self.eye.isHidden()):
            return
        show_quietly(self.eye)

    def set_state(self, state: str) -> None:
        self.eye.set_state(state)

    def on_screens_changed(self, *_args) -> None:
        if self._disposed:
            return
        self.eye.reposition()
        self.dock.reclamp()

    def _on_eye_area_changed(self) -> None:
        if not self._disposed:
            self.dock.reclamp()             # 眼睛已经自己重摆过了

    def refresh_theme(self) -> None:
        """换主题 / 字号之后：眼睛按新字号量一次、泡重新对准、小窗重新夹进屏幕（画出来的颜色本来就是现取的）。

        小窗与泡不再单独 `refresh_style_tree`（2026-10-04 W17）：它们也是顶层窗，`app.setStyleSheet`
        已经连它们一起重抛光过了。
        """
        if self._disposed:
            return
        self.eye.refresh_metrics()
        if not self.bubbles.isHidden():
            self.bubbles.point_at(self.eye)
        self.dock.reclamp()

    # ---------------------------------------------------------------- 单击 / 双击 / 泡

    def on_eye_clicked(self) -> None:
        """点眼睛 = **在它头上冒四个泡**（2026-09-23 用户拍板）。再点一次收起来。

        眼睛藏着（关掉了、半屏对话开着让开了、主窗口还没露过面）时不理：人点不到一只藏着的眼睛，
        来的只可能是程序替人点的，泡凭空冒在桌面上没人认得出是从哪儿来的。
        """
        if self._disposed or self.eye.isHidden():
            return
        # 判 isHidden 不判 isVisible：窗口还没 show 的时候后者恒为假，
        # 拿它当「泡露着没有」会让这颗开关永远只会开
        if not self.bubbles.isHidden():
            if self.bubbles.collapsing():
                # 正在倒放收起时又点了眼睛：人是想重新冒泡（复核抓到这一下原先被吞掉）——收到头、接着往下冒
                self.bubbles._finish_now()      # noqa: SLF001
            else:
                # 再点一次收起来：倒放那 180ms 的弹出动画再藏（2026-09-27 S6；点别处 / 鼠标走开那两条路照旧即时收）
                self.bubbles.hide_animated()
                return
        self.bubbles.set_leave_ms(eye_setting("bubble_leave_ms"))
        self.bubbles.show_at(self.eye)

    def on_eye_double_clicked(self) -> None:
        """双击眼睛 = 开对话（D4 + 改版计划）。已经开着就只抬到前面、放好光标，**绝不收起**。"""
        if self._disposed or not self._enabled:
            return
        self.bubbles.hide()
        why = self._hidden_said("chat")
        if why:                                  # 岗位用不了明言AI（2026-11-02）：窗里的 AI 栏与半屏对话都不开
            self._tell(why, problem=True)
            return
        win = self._win
        if self.main_window_is_up():
            self._open_chat_in_window()
            return
        # 主窗口最小化了：桌面右半边的半屏对话
        if self.dock.current_key() == "chat":
            self.dock.set_mode("half")
            self.dock.raise_()
            self.dock.activateWindow()
        else:
            mode_before = win.chat_mode()
            said = self.dock.open_for("chat", self.eye, mode="half")
            if self.dock.current_key() != "chat":
                self._tell(said, problem=True)
                return
            win._park_chat_column(mode_before)                   # noqa: SLF001
        self._focus_docked_chat()

    def _open_chat_in_window(self) -> str:
        """窗里右半边的明言AI 栏：对话正借在小窗里就先还回来；已经开着（半屏或占满）只放光标。"""
        win = self._win
        if self.dock.current_key() == "chat":
            self.dock.close_dock()
        mode = win.chat_mode()
        if mode in ("panel", "page"):
            win._focus_chat()                                    # noqa: SLF001
            # 按它此刻真摆在哪儿说（P7 复核：占满工作区时还说「开在右边」）
            said = f"{AI_NAME}就开在右边。" if mode == "panel" else f"{AI_NAME}就开在眼前。"
        else:
            said = win.open_ai_panel(focus=True)
        win.raise_()
        win.activateWindow()
        return said

    def _focus_docked_chat(self) -> None:
        chat = self._win._pages.get("chat")                     # noqa: SLF001
        put = getattr(chat, "focus_input", None)
        if callable(put):
            put()

    def on_bubble_picked(self, key: str) -> None:
        """点了某一个泡。「工作台」回完整界面；其余三个见文件头那两套规矩。"""
        if self._disposed:
            return
        # 点了一颗圆钮眼睛不换表情（2026-11-03 用户「点击眼睛的时候也不要有任何表情」；11-02 那版在这儿笑一下）
        if key == "workbench":
            self._tell(self.open_workbench())
            return
        if key == "new_folder":
            # 不是哪一页、不借页面控件：「正摆在眼前 / 开在单独窗口里」那两道判断不适用
            self._open_compact(key)
            return
        why = self._hidden_said(key)
        if why:                                  # 岗位用不了那一页（2026-11-02）：小窗不借它的控件，只说一句
            self.bubbles.hide()
            self._tell(why, problem=True)
            return
        win = self._win
        title = getattr(win._pages.get(key), "page_title", key) or key   # noqa: SLF001
        # **那一页正摆在人眼前时不借**——借了他正看着的那一页当场空掉一块。
        if key in getattr(win, "_windows", {}):
            self.bubbles.hide()
            # 只说开不了与原因（铁律 12：原先接「先关掉那扇窗再点这个泡」，是下一步）
            self._tell(f"「{title}」正开在单独的窗口里，小窗口开不了", problem=True)
            return
        up = self.main_window_is_up()
        if key == "chat" and up:
            self.bubbles.hide()
            self._tell(self._open_chat_in_window())
            return
        # 「摆在人眼前」= 工作区里露着的那一两页（分屏时副格那一页也算，2026-09-28；
        # `visible_page_keys` 在明言AI 占满工作区时是空的）
        if key != "chat" and up and key in win.visible_page_keys():
            self.bubbles.hide()
            # 只说开不了与原因（铁律 12：原先接「要用小窗口，先切到别的页面再点这个泡」，是下一步）
            self._tell(f"「{title}」这一页正摆在眼前，小窗口开不了", problem=True)
            return
        self._open_compact(key)

    @staticmethod
    def _hidden_said(key: str) -> str:
        """这个岗位用不了 `key` 那一页时那一句（2026-11-02，`bll/auth/features`；目录外的恒能用）；用得了回空串。"""
        try:
            from bll.auth import features

            return "" if features.allowed(key) else features.hidden_said(key)
        except Exception:  # noqa: BLE001 - 判不出来就照旧开
            return ""

    def _open_compact(self, key: str) -> None:
        """开眼睛头上那扇小窗（`key` 那一页）。对话是整页借走的，右边那一格收起来。"""
        win = self._win
        dock = self.dock
        toggling = dock.current_key() == key and dock.mode() == "compact"
        mode_before = win.chat_mode()
        # 新手引导的气泡指着的控件要被借走了：收起来、不记看过（2026-10-11）
        tour_ctl = getattr(win, "_tour_ctl", None)
        if tour_ctl is not None:
            tour_ctl.interrupt()
        said = dock.open_for(key, self.eye)
        if dock.current_key() == "chat":
            win._park_chat_column(mode_before)                   # noqa: SLF001
        self._tell(said, problem=not toggling and dock.current_key() != key)

    def open_workbench(self) -> str:
        """收起小窗，回到完整的工作界面，停在现在这一页。**不做成开关**。主窗口最小化着就拉回来。"""
        self.dock.close_dock()
        self.bubbles.hide()
        self.restore_main_window()
        win = self._win
        key = win.current_page_key() or ("home" if "home" in win._pages else "orders")  # noqa: SLF001
        return win._go(key)                                      # noqa: SLF001

    def on_dock_open_page(self, key: str) -> None:
        """小窗上的「在工作台打开」。东西已经在 `close_dock` 里还回去了。"""
        self.bubbles.hide()
        self.restore_main_window()
        win = self._win
        if key == "chat":
            self._tell(win.open_ai_panel(focus=True))
            return
        self._tell(win._go(key))                                 # noqa: SLF001

    def on_dock_closed(self) -> None:
        """小窗收起来了：对话页是整页借走的，把对话那一格按原样补回来；眼睛回来（D7）。"""
        win = self._win
        if getattr(win, "_chat_docked_mode", None) is not None:
            win._unpark_chat_column()                            # noqa: SLF001
        self._parked = False
        self._show_eye()

    def _on_dock_mode(self, mode: str) -> None:
        """半屏开着时眼睛让开（它会压在对话上）；换回小窗就回来。"""
        if mode == "half":
            self._parked = True
            self.bubbles.hide()
            self.eye.hide()
        else:
            self._parked = False
            self._show_eye()

    def return_dock_for(self, key: str) -> None:
        """有人要去某一页：这一页的控件正被小窗借着的话，先还回去。"""
        if self.dock.current_key() == key:
            self.dock.close_dock()

    # ---------------------------------------------------------------- 给明言AI 的几个口

    def ask_ai_docked(self, question: str) -> bool:
        """对话正借在小窗里：问题就填在那儿（别把人正用着的小窗收掉）。返回填了没有。"""
        if self.dock.current_key() != "chat":
            return False
        self.dock.raise_()
        self.dock.activateWindow()
        chat = self._win._pages.get("chat")                     # noqa: SLF001
        prefill = getattr(chat, "prefill_input", None)
        if callable(prefill):
            prefill(question)
        return True

    def navigate_for_ai(self, page: str, params=None) -> str:
        """AI 发起的跳转（对话页的 `navigate_handler`）。

        AI 要开「明言AI」而对话正开在小窗里（D8 的例外）：对话留在人正说着话的那儿，抬到前面、
        回一句话——原先这一下会在一轮回答的半中间把小窗收掉。其余照外壳那条：页面开在左边、
        对话留在右边（`_go_keep_chat`）；主窗口最小化着由 `_go` 拉回来。结果原样交回（回灌给模型）。
        """
        win = self._win
        if page == "chat" and self.dock.current_key() == "chat":
            self.dock.raise_()
            self.dock.activateWindow()
            chat = win._pages.get("chat")                       # noqa: SLF001
            said = chat.on_enter(params) if params and hasattr(chat, "on_enter") else ""
            if isinstance(said, str) and said:
                return said
            return f"{AI_NAME} 的对话就开在眼前的小窗口里。"
        return win._go_keep_chat(page, params)                   # noqa: SLF001

    # ---------------------------------------------------------------- 右键菜单

    def on_eye_menu(self, action: str) -> None:
        """眼睛右键菜单的动作。配置由壳层来存（控件不碰业务配置）。"""
        if self._disposed:
            return
        from bll.config import update_ui_config

        win = self._win
        try:
            if action == "show_main":
                # 主窗口最小化了，桌面上唯一还看得见的就是这只眼睛
                self.restore_main_window()
                if win.isHidden():
                    win.show()
                win.raise_()
                win.activateWindow()
                return
            if action == "chat":
                # 那条快捷方式写的是「打开小对话框」：**开，不收**；已经开着就只抬到前面
                if self.dock.current_key() == "chat":
                    self.dock.raise_()
                    self.dock.activateWindow()
                    self._focus_docked_chat()
                    return
                self.bubbles.hide()
                self._open_compact("chat")
                return
            if action == "background":
                # 后台运行（2026-11-23）：主窗口收起来、只留眼睛。转不了（眼睛关着——这里点得到右键就不会）照实说
                said = win.go_background()
                if said:
                    self._tell(said, problem=True)
                return
            if action == "quit":
                # 退出（2026-11-23）：后台运行时主窗口藏着，眼睛是唯一的出口。与头像菜单「退出」同一道问法
                self.bubbles.hide()
                win._confirm_exit()                              # noqa: SLF001
                return
            if action == "hide":
                update_ui_config(eye={"enabled": False})
                # **走 `load_position` 那一条**：它会连带把四个泡收掉、把小窗借走的控件还回去
                self.load_position()
                # 在后台运行时关掉眼睛：桌面上就什么都不剩了，先把主窗口拉回来（2026-11-23）
                if getattr(win, "in_background", lambda: False)():
                    win.leave_background()
        except OSError as exc:
            # 存不下就如实说，不假装改成功（铁律 3）。眼睛不说话，这句进主窗口的状态条；
            # 原因原文只进 stderr（铁律 6）
            print(f"eye menu: ui.yaml not saved: {exc!r}", file=sys.stderr)
            win.show_status("这个设置没能存下来")

    # ---------------------------------------------------------------- 结果怎么交代

    def _tell(self, said: str, *, problem: bool = False) -> None:
        """一句结果：**一律写进主窗口的状态条**——眼睛不说话（2026-09-25 用户拍板）。

        主窗口最小化着、又出了问题（`problem=True`）时状态条没人看得见：眼睛亮红圈、把那句话挂在
        自己的悬停说明里（`set_note`），人看得见有事、凑近才读得到；开成了的事小窗自己就摆在眼前。
        """
        if not said:
            return
        self._win.show_status(said)
        if problem and not self._disposed and not self.main_window_is_up():
            self.eye.set_state("alert")
            self.eye.set_note(said)

    # ---------------------------------------------------------------- 收尾

    def dispose(self) -> None:
        """主窗口关之前调（在等完工作线程之后）。可以调多次。

        顺序有讲究：**先还借走的东西**（那几页此刻还在），再摘泡的应用级过滤器、停眼睛的计时器，
        最后三扇窗都藏起来、眼睛交给 deleteLater（它名下的泡与小窗跟着一起没）。
        """
        if self._disposed:
            return
        self._disposed = True
        for step in (self.dock.close_dock, self.bubbles.hide, self.eye.dispose):
            try:
                step()
            except RuntimeError:
                pass            # 已经被 Qt 释放了
        for signal in self._app_hooks:
            try:
                signal.disconnect(self.on_screens_changed)
            except (RuntimeError, TypeError):
                pass
        self._app_hooks = []
        for widget in (self.bubbles, self.dock, self.eye):
            try:
                widget.hide()
            except RuntimeError:
                pass
        try:
            self.eye.deleteLater()
        except RuntimeError:
            pass
