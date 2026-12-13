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

2026-09-24 并页（明言大脑电脑版改版 P5）：侧栏上不再有「关于」，它成了本页左边**最后一组**
（`_INFO_SECTIONS`），内容就是 `activity/about_activity.AboutPanel`——与独立的关于页同一个类。
2026-10-22 报价页收成两块：价目表与加价规则从报价页搬进本页「价目表」那一组（`_PRICE_SECTIONS`，
`activity/price_books_panel.PriceBooksPanel`，用户「挪到知识库或设置里」）。它是能调的，摆在五组与「关于」之间；
不并进 `_SECTIONS`（那一份有测试锁着五组）。切到这一组那一刻才读库。
（2026-12-04 已取代：「价目表」挪回报价页「价目表」那一段，`focus=prices` 转过去，见 `_PRICE_MOVED`。）
上面那五组**一格没动**（`_SECTIONS` 有测试锁着「设置只放能调的东西」）：关于只是住进来，
不是可调项，所以单放一份名单。它要扫 ODA 目录、读库统计，建页时不读，切到这一组才读。
**2026-09-25 起每一组都这么办**（切页卡顿那一轮）：进门只读账号、外观与当前露着的那一组，
模型 / CAD / 高级切过去那一刻才读各自的（`_refresh_section`）；`showEvent` 不再整页 `refresh()`。

2026-10-04 卡顿与瘦身 W12（四件，别退回去）：
- **进门一条库连接都不开**：底栏那句库状态原先挂在 `_refresh_account` 上、每次进门都刷（云库上新建一条
  连接 0.6～0.75 秒），现在只在登录 / 登出 / 刷新配置做完之后刷（`_refresh_footer`）。带着能认的 focus
  进门时那一组只由 `apply_params` 读一次（`on_enter`）。停在「模型」那一组时进门仍会数一次「待上云」、
  量一遍本机缓存——**2026-10-04 第五波起这两样也挪到后台**（`_count_model_numbers`，同一个 `_run_job`）：
  进门那一下当场只摆读配置就得到的几行，两个数回来才接上，回来之前那两格不写任何新字。
- **登录、登出、刷新配置、列出 / 保存维护权限在后台跑**（`_run_job`，借
  `brain_tasks.BrainTask` 的退出等待与「正在退出」开关，不要明言大脑 client）：跑着时对应的键灰着，
  结果回界面线程才摆；登录那串的先后（auth.yaml 先取、令牌先验再落盘）与逐份那几行在 bll 里，一字没动；
  点之前照旧先 `_forget_db_failures()`。测试缝只认 `upload_tasks.SYNC` 那一个。
- **外观下拉**：滚轮不抢焦点，没点过的下拉滚轮扫过去不换格（`_WheelOnlyWhenFocused`）；换了格等
  `_APPEARANCE_DEBOUNCE_MS` 没再换才重抛光最后那次（整个应用重抛光一遍）。**ui.yaml 每换一格当场写**
  （带 ui_version，几毫秒）：延迟的只有重抛光——选完不到 300 毫秒就关程序，下次启动照样是人选的那个；
  写不下去当场说「外观设置存不下来」、不排重抛光（复核同日改：原先连写也一起延迟，关得快就静默丢了）。
- **登录 / 登出 / 刷新配置在跑时点 ×，壳层先问一句**（`asks_on_quit`）：
  （原先还有「同步综合管理系统」，2026-10-14 随若依弃用删了）
  每份配置各有超时，退出要等它做完，窗口一藏人以为关了、马上重开就是两份进程同时写配置。
- **「关于」每次进门只读一遍**，拆旧标签之前先藏（`AboutPanel._fill`、`_fill_grid`）：原先重进一次
  冒出 24～48 张没有主人的标签小窗。

两条安全口径（别放宽）：
- **key 只读打码，界面里不给编辑**。`bll/config.py` 的白名单只允许写 `ui.yaml`，
  含 API key 的 `llm.yaml` 与含 cloud_secret 的 `auth.yaml` 程序永远不写。
- **客户资料源是只读的**：这里只管「链接/停用/取消链接」，取消链接不删任何文件，
  也不删已入库的单据。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from activity._base import PageActivity
from activity.about_activity import AboutPanel
from bll import errtext
from bll.widgets.theme import T
from ui.widgets.flow_label import FlowLabel
from ui.widgets.tips import bare_placeholder
from ui.widgets.wrap_row import WrapRow
from ui.styles.loader import (
    mark_panel,
    set_btn_role,
    wire_button_cursors,
)

#: 「数据源」（链接本机 / 共享盘目录让系统去扫）2026-09-15 整组摘掉——用户「把整个应用里面
#: 所有链接本地盘的接口全都弃用」。2026-10-05 起 `data_sources` 那张表程序也不读不建了
#: （customer_overview 那条子查询拿掉；共库上那张由用户自己删），bll/sources/store.py 只剩客户档案那一半。
_SECTIONS = (
    ("appearance", "外观"),
    ("account", "账号"),
    ("model", "模型"),
    ("cad", "CAD 通道"),
    # 2026-11-23 改叫「存储位置」（原「高级」；key 不变——AI 的 `focus=advanced`、岗位的 `settings.advanced` 照旧认）：
    # 这一组只管数据存在哪儿，用户两次说找不到「在设置里改数据库位置」的地方
    ("advanced", "存储位置"),
)

#: 「价目表」那一组 2026-12-04 挪回报价页（用户：「把价目表从设置里转移到报价功能里面去维护」）：老调用 `focus=prices`
#: 转到报价页「价目表」那一段（`apply_params`），这里不再有这一组
_PRICE_MOVED = "prices"

#: 绘图标准（2026-12-02 手画图转绘 CAD，`activity/drawing_standard_panel.py`）：这家公司画玻璃加工图的那套规矩，
#: 存它自己的公司库（「AI 规矩」里一条程序执行的规则），在这一组里逐项改。摆在「价目表」后面、「关于」前面
_DRAWING_SECTIONS = (("drawing_standard", "绘图标准"), ("doc_templates", "出单格式"))
#: 出单格式（2026-12-03，`activity/doc_templates_panel.py`）同住这一档：都是这家公司存在「AI 规矩」里的程序规则、
#: 看不到 AI 规则的账号两组都不摆

#: 只能看、不能调的那几组，摆在可调的五组后面（2026-09-24 并页：关于页并进设置）。
#: 不并进 `_SECTIONS`：那一份说的是「设置只放能调的东西」，关于那一组只是住在这里。
_INFO_SECTIONS = (("about", "关于"),)

#: 按岗位能收走的那几组（2026-11-02，`bll/auth/features` 的 `settings.<key>`）：外观、账号、关于谁都收不走
#: （收走了人连登录都找不到地方）。用不了的那一组左边那一项与右边那一页一起不摆（`_apply_features`）
_FEATURE_SECTIONS = ("model", "cad", "advanced", "drawing_standard", "doc_templates")

_FONT_SCALES = (("小", 0.9), ("标准", 1.0), ("大", 1.15), ("特大", 1.3))

#: 字体下拉、缓存那一行最窄多宽（像素，随字号缩放）：窄的时候跟着缩，设置页才塞得进工作区下限 600（2026-12-02）
_COMBO_MIN_PX = 120

#: 外观下拉换了之后等多久才真应用（W12）：连着按方向键 / 连点几下只应用最后那一下。
#: 应用一次 = 整个应用重抛光一遍（开发机 1.5 秒上下、普通电脑估计 5～12 秒），每换一格来一遍就是卡死。
#: 这是界面节拍不是业务限值，与 `drag_feedback` 的 120 毫秒、会议搜索的 250 毫秒同一类
_APPEARANCE_DEBOUNCE_MS = 300

#: 在跑时点标题栏 × 也要先问一句的那几把（`BrainTask.asks_on_quit`）：退出要等得久、人又看不见
_ASK_ON_QUIT_KEYS = frozenset({"auth"})

#: 后台活跑着时退出确认框说的那句（`brain_tasks.busy_quit_note` 收它）。只说在做什么（2026-10-15 用户：
#: 界面上不留提醒——「退出会等它做完再关……只是这次看不到结果」那半句删了）
_QUIT_SAID = "{label}，还没做完。"


class _WheelOnlyWhenFocused(QObject):
    """下拉上的滚轮只在**点过它**（有焦点）或弹出框开着时才算数（W12）。

    原先页面上随手一滚，指针恰好扫过「字号」「主题」，设置就被改掉、整个应用重抛光一遍——人根本没想动它。
    焦点策略改 StrongFocus 只管「滚轮不再抢焦点」，QComboBox 自己的 wheelEvent 不看焦点照样换格，
    换成 `activated` 信号也挡不住（滚轮同样发它），所以要在这里把事件拦下。
    拦下时 `ignore()` 再返回 True：下拉不收，事件照常往父控件传（外面若有滚动区，照样滚）。
    """

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.Wheel and isinstance(obj, QComboBox):
            try:
                popup_open = obj.view().isVisible()
                focused = obj.hasFocus()
            except RuntimeError:
                return False
            if not focused and not popup_open:
                event.ignore()
                return True
        return False


def _forget_db_failures() -> None:
    """人点的登录 / 刷新配置：留着的公司库连接关掉、上一次「连不上」的缓存清掉（2026-10-04，
    见 bll/store/conn_reuse.py）——网刚恢复、人马上点一下，要的是真去连一次，不是 10 秒内的那句旧原因。"""
    try:
        from bll.store import db

        db.reset_connection_pool()
    except Exception:  # noqa: BLE001 - 清不掉也不拦这一下
        pass


class _OdaFetch(QThread):
    """后台从 ODA 官网下转换器安装包、核签名（`bll/dwg/oda_install`）。不碰任何控件，只发信号。

    `local`（2026-11-23「从文件安装…」）：给了就不下载，只核人选的那一份（`oda_install.check_file`）；
    核不过也**不删**——那是人自己的文件。"""

    progress = Signal(int, int)
    done = Signal(object, str)          # (安装包路径 | None, 没成时的原因)

    def __init__(self, parent=None, local: str = "") -> None:
        super().__init__(parent)
        self.local = str(local or "")

    def run(self) -> None:  # noqa: D102
        from bll.dwg import oda_install

        if self.local:
            try:
                ok, why = oda_install.check_file(self.local)
            except Exception as exc:  # noqa: BLE001 - 线程里抛出去是静默的
                import sys

                print(f"[settings] 核对 ODA 安装包出错：{exc!r}", file=sys.stderr, flush=True)
                ok, why = False, "核对安装包时出了意外错误。"
            self.done.emit(Path(self.local) if ok else None, why)
            return
        try:
            path, why = oda_install.download(oda_install.installers_dir(), report=self.progress.emit,
                                             should_stop=self.isInterruptionRequested)
            if path is not None:
                ok, why = oda_install.verify_signature(path)
                if not ok:
                    try:
                        Path(str(path)).unlink()
                    except OSError:
                        pass
                    path = None
        except Exception as exc:  # noqa: BLE001 - 线程里抛出去是静默的
            import sys

            print(f"[settings] 下载 ODA 转换器出错：{exc!r}", file=sys.stderr, flush=True)
            path, why = None, "下载时出了意外错误。"
        self.done.emit(path, why)


class SettingsActivity(PageActivity):
    page_key = "settings"
    page_title = "设置"

    #: 测试里置 False：「修改密码」那一扇只建不 exec（`_last_dialog` 留着给用例填）
    _exec_dialogs = True
    _last_dialog = None

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)

        # 页头只有标题。原先右边有一句「只列可调项；版本、数据口径、CAD 通道状态等在
        # 左边「关于」一组」——2026-09-25 用户拍板这类备注式叙述全砍，「关于」本来就
        # 在左边那一列里，看得见。
        head = QHBoxLayout()
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        head.addWidget(title)
        head.addStretch()
        layout.addLayout(head)

        # W12（2026-10-04）：几颗要走网络 / 连库的键在后台跑（`_run_job`），这里记着哪件活在跑；
        # 下拉的滚轮闸门与外观的延迟应用在建各组之前就要在
        self._jobs: dict = {}
        self._wheel_guard = _WheelOnlyWhenFocused(self)
        self._appearance_timer = QTimer(self)
        self._appearance_timer.setSingleShot(True)
        self._appearance_timer.setInterval(_APPEARANCE_DEBOUNCE_MS)
        self._appearance_timer.timeout.connect(self._apply_appearance)
        #: 「关于」露出来了、还没读（showEvent 置上，排一拍再看；那一组读过就放下）
        self._about_show_pending = False
        #: 「模型」那一组「云存储」那一格：配置那半句（当场读）与它的标签。待上云的数在后台数完才接上
        #: （`_count_model_numbers`）；代数记着「数的这一趟之后又刷过没有」
        self._oss_status = ""
        self._oss_value = None
        self._model_count_gen = 0
        #: 「清理缓存」点过几次：后台数缓存的那一趟回来时比一下，中途清过就不拿旧数盖掉清完的那一行
        self._cache_cleared = 0

        body = QHBoxLayout()
        body.setSpacing(16)

        # 左侧二级导航。2026-08-29 从裸 QVBoxLayout 换成 NavRail（QFrame）：
        # 裸布局没有容器，也就没有自己的底色（第 5 条）。原先顶上那颗「收起」键
        # 2026-09-25 按用户「设置里面的收起展开功能完全没用，删掉」拿掉了。
        from ui.widgets.nav_rail import NavRail

        self._nav = NavRail(list(_SECTIONS) + list(_DRAWING_SECTIONS) + list(_INFO_SECTIONS),
                            min_width=120)
        # 新手引导的锚（2026-10-11）：进设置页那两步指着这条二级导航
        from ui.widgets.coach_mark import mark_anchor

        mark_anchor(self._nav, "nav")
        self._nav.selected.connect(self.show_section)
        self._nav_buttons = self._nav.buttons
        body.addWidget(self._nav)

        self._stack = QStackedWidget()
        self._pages_by_key: dict[str, QWidget] = {}
        for key, _label in _SECTIONS + _DRAWING_SECTIONS + _INFO_SECTIONS:
            page = getattr(self, f"_build_{key}")()
            self._pages_by_key[key] = page
            self._stack.addWidget(page)
        body.addWidget(self._stack, stretch=1)
        layout.addLayout(body, stretch=1)

        # 页面底下这一行只写动作的结果（开页空着）；objectName 给护栏认（铁律 12）
        self._hint = QLabel("")
        self._hint.setObjectName("settingsHint")
        self._hint.setProperty("class", "infoText")
        self._hint.setWordWrap(True)
        layout.addWidget(self._hint)

        wire_button_cursors(self)
        self.show_section("appearance")
        self._apply_features()

    # ---- 按岗位开门关门（2026-11-02） ----

    @staticmethod
    def _section_allowed(key: str) -> bool:
        """这一组这个岗位用不用得了：`_FEATURE_SECTIONS` 里的按 `settings.<key>` 问，别的恒能用。
        「绘图标准」存在「AI 规矩」里，看不到 AI 规则的账号（`limits.can_view_rules`）这一组也不摆。"""
        if key not in _FEATURE_SECTIONS:
            return True
        from bll.auth import features

        if key in ("drawing_standard", "doc_templates"):
            from bll.auth import limits

            if not limits.can_view_rules():
                return False
        return features.allowed(f"settings.{key}")

    def _apply_features(self) -> None:
        """用不了的那几组左边那一项不摆；眼前正停在用不了的那一组上就换到「外观」。建页跑一次、换账号再跑。"""
        for key in _FEATURE_SECTIONS:
            btn = self._nav_buttons.get(key)
            if btn is not None:
                btn.setVisible(self._section_allowed(key))
        if not self._section_allowed(self.current_section()):
            self.show_section("appearance")

    def on_identity_changed(self) -> None:
        """换了账号 / 刷了令牌（壳层 `refresh_identity` 逐页转调）：岗位可能变了，那几组重新开门关门。"""
        self._apply_features()
        self._drawing_std.on_identity_changed()      # 连的公司库换了：上一家那份绘图标准不带过来
        self._doc_templates.on_identity_changed()     # 同上：上一家的出单格式不带过来

    def show_section(self, key: str) -> None:
        page = self._pages_by_key.get(key)
        if page is None or not self._section_allowed(key):
            return
        self._stack.setCurrentWidget(page)
        for k, btn in self._nav_buttons.items():
            btn.setChecked(k == key)
        # 这一组的数据在它露出来那一刻读（2026-09-25 起每一组都这么办，不只是「关于」）
        self._refresh_section(key)

    def _refresh_section(self, key: str) -> None:
        """只读**这一组**的数据（2026-09-25 切页卡顿那一轮）。

        原先 `refresh()` 五组全读：模型那一组要连一次库、问一遍云存储、rglob 整个缓存目录数文件；
        CAD 那一组要探转换器；高级那一组要 stat 数据盘——进一次设置页全做一遍，而人多半只是来改字号。
        现在哪一组露出来才读哪一组（`show_section`），进门（`refresh`）只读账号、外观与当前这一组。
        「关于」原本就是这么办的（扫 ODA 目录、读库统计），建页时一次都不读。
        外观那几格不在这张表里：`refresh()` 每次进门都重摆它们（P7 复核那条），建页时也已摆过。
        """
        readers = {
            "account": self._refresh_account,
            "model": self._refresh_model,
            "cad": self._refresh_cad,
            "advanced": self._refresh_advanced,
            "drawing_standard": self._drawing_std.refresh,
            "doc_templates": self._doc_templates.refresh,
            "about": self._read_about,
        }
        fn = readers.get(key)
        if fn is not None:
            fn()

    def _read_about(self) -> None:
        self._about_show_pending = False      # 读过了：showEvent 排的那一拍不用再读
        self._about.refresh()

    def current_section(self) -> str:
        """左边现在选中的是哪一组（key）。"""
        page = self._stack.currentWidget()
        for key, w in self._pages_by_key.items():
            if w is page:
                return key
        return ""

    def env_screen(self) -> dict:
        """明言AI 看这一页（2026-12-12）：**只交眼前是哪一组**，格子里的值（账号、服务器、ERP 账号、模型配置）一个不交。"""
        from activity.env_screen import checked_text, names_only

        return names_only(checked_text(self._nav_buttons))

    def apply_params(self, params: dict) -> str:
        """AI 或提示条跳过来时定位到某一组（含 2026-09-24 并进来的「关于」）。"""
        focus = str(params.get("focus") or "").strip()
        if not focus:
            return "已打开设置页。"
        groups = _SECTIONS + _DRAWING_SECTIONS + _INFO_SECTIONS
        if focus == _PRICE_MOVED:
            # 价目表 2026-12-04 挪回报价页：排到下一轮再跳（这会儿还在壳层切页那一串调用里）
            tab = str(params.get("tab") or "")
            QTimer.singleShot(0, lambda: self.go("pricing", {"focus": "prices", "tab": tab}))
            from bll.widgets import quote_text

            return quote_text.MOVED_SAID
        if focus not in self._pages_by_key:
            names = "、".join(label for _k, label in groups)
            return f"设置页没有「{focus}」这一组，只有：{names}。"
        if not self._section_allowed(focus):
            # 岗位用不了这一组（2026-11-02）：那一组根本不摆，照实说一句、不切过去
            from bll.auth import features, limits

            if focus in ("drawing_standard", "doc_templates") and not limits.can_view_rules():
                return limits.VIEW_HIDDEN_SAID[limits.RULES_HIDDEN] + "。"
            return features.hidden_said(f"settings.{focus}") + "。"
        self.show_section(focus)
        label = dict(groups)[focus]
        if focus == "cad" and params.get("install_oda"):
            # 整理页放进 DWG、本机没有转换器、人点了「下载安装」（2026-10-12）
            return self.install_oda()
        new_from = str(params.get("new_from") or "")
        if focus == "doc_templates" and new_from:
            # 整理页「其他」那张空白表「存成本厂格式」（2026-12-03）：标记窗排到下一轮再开——这时还在壳层切页那一串里
            QTimer.singleShot(0, lambda p=new_from: self._doc_templates.new_format(p))
        return f"已打开设置页的「{label}」。"

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        # **这里不再 `refresh()`**（2026-09-25 切页卡顿那一轮）：进门的读数由 `on_enter` 发起一次，
        # 拎到单独窗口里时壳层也会补一次 `on_enter(None)`；露出来就再读一遍是白做。
        # 上次停在「关于」、这次没带 focus 直接回到设置页：那一组还是要新的（库统计会变），
        # 不然摆着的是上一次进来时读的数。停在别的组时不读，理由同 show_section。
        # **只排一拍、不当场读**（2026-10-04 卡顿与瘦身 W12）：壳层是先切栈（这里）再 `on_enter`，
        # on_enter 那一下也会读「关于」——原先一进门读两三遍，后一遍把前一遍刚摆上的标签拆下来，
        # 那批标签就成了满屏没有主人的小窗（实测 24～48 张）。紧跟着的 on_enter 读过了，这一拍就什么都不做
        if self._stack.currentWidget() is self._about:
            self._about_show_pending = True
            QTimer.singleShot(0, self._about_after_show)

    def _about_after_show(self) -> None:
        if not self._about_show_pending:
            return
        self._about_show_pending = False
        try:
            if self.isVisible() and self._stack.currentWidget() is self._about:
                self._about.refresh()
        except RuntimeError:
            pass          # 这一页已经被 Qt 释放了

    def on_enter(self, params: dict | None = None) -> str:
        """进门（W12）：带着能认的 focus 时，那一组交给 `apply_params` 读一次，这里不先读一遍当前那组。

        原先 `refresh()` 读当前那一组、`apply_params` → `show_section` 又读要去的那一组——停在「关于」
        再从头像菜单点「关于」就是同一组读两遍（再加 showEvent 一遍）。返回值照基类：就是 apply_params 那句。
        """
        focus = str((params or {}).get("focus") or "").strip()
        if focus and focus in self._pages_by_key:
            self._enter_reads(skip_section=True, skip_account=(focus == "account"))
        else:
            self.refresh()
        return self.apply_params(params) if params else ""

    def refresh(self) -> None:
        """进门那一下读：账号、外观、加上**现在露着的那一组**（别的组切过去时再读，见 `_refresh_section`）。"""
        self._enter_reads()

    def _enter_reads(self, *, skip_section: bool = False, skip_account: bool = False) -> None:
        if not skip_account:
            self._refresh_account()
        # 外观那几格也按配置重摆（P7 复核）：从眼睛右键点了「不显示眼睛助手」，这里原先仍写着「显示」，
        # 再选「显示」不算改动、信号不发，眼睛就回不来；过时的吸附角还会在下次改动时把拖好的位置冲掉
        self._load_appearance()
        if skip_section:
            return
        current = self.current_section()
        if current != "account":
            self._refresh_section(current)

    # ------------------------------------------------------------ 外观

    def _build_appearance(self) -> QWidget:
        page, grid = _panel("外观")

        self._theme_box = QComboBox()
        # 2026-09-24 起浅色是缺省（照抄得到大脑），排在前面；深色留作可选
        self._theme_box.addItem("浅色", "light")
        self._theme_box.addItem("深色", "dark")
        self._theme_box.currentIndexChanged.connect(self._schedule_appearance)
        grid.addWidget(_label("主题"), 0, 0)
        grid.addWidget(self._theme_box, 0, 1)

        self._scale_box = QComboBox()
        for label, value in _FONT_SCALES:
            self._scale_box.addItem(label, value)
        self._scale_box.currentIndexChanged.connect(self._schedule_appearance)
        grid.addWidget(_label("字号"), 1, 0)
        grid.addWidget(self._scale_box, 1, 1)

        self._font_box = QComboBox()
        self._font_box.addItem("跟随系统", "")
        for name in ("Microsoft YaHei", "微软雅黑", "PingFang SC", "SimHei", "Noto Sans CJK SC"):
            self._font_box.addItem(name, name)
        self._font_box.currentIndexChanged.connect(self._schedule_appearance)
        # 窄的时候跟着缩、名字末尾省略（2026-12-02：这一格把「外观」那一组顶到 436，设置页最窄超过工作区下限 600）
        self._font_box.setMinimumWidth(T.px(_COMBO_MIN_PX))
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
        # 原先这里有一段说明（即时生效、配色、眼睛怎么拖）——2026-09-28 铁律 12 删了

        # 关主窗口时退出还是后台运行（2026-11-23 用户：「加上后台运行选项，只让小眼睛在桌面上」）：选了后台运行，
        # 标题栏 × / Alt+F4 把主窗口收起来、只留眼睛（`MainWindow._close_goes_background`）；眼睛设成不显示时照旧退出
        self._close_box = QComboBox()
        self._close_box.addItem("退出程序", False)
        self._close_box.addItem("后台运行", True)
        self._close_box.currentIndexChanged.connect(self._on_eye_changed)
        grid.addWidget(_label("关闭主窗口时"), 5, 0)
        grid.addWidget(self._close_box, 5, 1)

        # 新手引导（2026-10-11）：看过的人气泡不再冒，想再看从这里重来——清掉这个账号的看过记录、
        # 从认门那一圈起（壳层的 `restart_tour`；设置页单独建着、没注入时这颗键什么都不做）
        self._tour_btn = QPushButton("重新看一遍")
        self._tour_btn.clicked.connect(self._on_restart_tour)
        grid.addWidget(_label("新手引导"), 6, 0)
        grid.addWidget(self._tour_btn, 6, 1)

        # 滚轮误改（W12）：滚轮不抢焦点，没点过的下拉滚轮滚过去也不换格（见 `_WheelOnlyWhenFocused`）
        for box in (self._theme_box, self._scale_box, self._font_box,
                    self._eye_box, self._eye_corner_box, self._close_box):
            box.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            box.installEventFilter(self._wheel_guard)

        self._load_appearance()
        return page

    def _load_appearance(self) -> None:
        """从配置回填（**回填期间不触发保存**，否则会把缺省值写回去）。"""
        from bll.config import load_ui_config, ui_theme

        # 人刚选的那一下还在等（W12 的延迟应用）：先应用掉再重摆，不然重摆按配置里的旧值把它冲回去
        self.flush_appearance()
        cfg = load_ui_config() or {}
        eye = cfg.get("eye") or {}
        self._loading_appearance = True
        try:
            _select_by_data(self._theme_box, ui_theme(cfg))
            try:
                scale = float(cfg.get("font_scale") or 1.0)
            except (TypeError, ValueError, OverflowError):
                scale = 1.0     # 手改坏了的字号不许让设置页一打开就抛错（每次露出来都会走这里）
            _select_by_data(self._scale_box, scale)
            _select_by_data(self._font_box, str(cfg.get("font_family") or ""))
            _select_by_data(self._eye_box, bool(eye.get("enabled", True)))
            # 缺省角取眼睛自己那一份缺省（原先这里写死 bl，与眼睛的 br 对不上，
            # 没存过吸附角的机器上设置页显示「左下角」而眼睛其实在右下）
            from ui.widgets.eye_assistant import EYE_DEFAULTS

            _select_by_data(self._eye_corner_box, str(eye.get("corner") or EYE_DEFAULTS["corner"]))
            # 只认真假（同 `eye_setting` 的读法）：手改成别的照缺省「退出程序」
            close_bg = eye.get("close_to_background", EYE_DEFAULTS["close_to_background"])
            _select_by_data(self._close_box,
                            bool(close_bg) if isinstance(close_bg, (bool, int)) else False)
        finally:
            self._loading_appearance = False

    def _on_eye_changed(self) -> None:
        """存眼睛的开关与吸附角，并**当场生效**——不用重启。"""
        if getattr(self, "_loading_appearance", False):
            return
        from bll.config import update_ui_config

        try:
            update_ui_config(eye={"enabled": bool(self._eye_box.currentData()),
                                  "corner": str(self._eye_corner_box.currentData()),
                                  "close_to_background": bool(self._close_box.currentData())})
        except OSError as exc:
            self._hint.setText(f"眼睛助手的设置存不下来：{errtext.said(exc)}")
            return
        # 走壳层注入的回调（2026-09-25）：设置页可能开在单独窗口里，那时 `self.window()`
        # 是那扇窗、找不到眼睛，改了开关却一点动静都没有
        reload = getattr(self, "eye_reload_handler", None)
        if callable(reload):
            reload()
        self._hint.setText("眼睛助手的设置已更新。")

    def _schedule_appearance(self) -> None:
        """主题 / 字号 / 字体换了一格：**ui.yaml 当场写**，重抛光等 `_APPEARANCE_DEBOUNCE_MS` 没再换才来最后那次（W12）。

        重抛光一次就是整个应用重抛光一遍；原先每换一格（方向键按一下、滚轮滚一格）都来一遍。
        写文件只要几毫秒，不跟着延迟（同日复核）：延迟的话，选完不到 300 毫秒就关程序，下拉上显示的是新的、
        ui.yaml 里还是旧的，下次启动静默回到旧主题。写不下去当场说，也就不排重抛光。
        回填（`_loading_appearance`）不算人选的，照旧不写不排。"""
        if getattr(self, "_loading_appearance", False):
            return
        if not self._save_appearance():
            self._appearance_timer.stop()
            return
        self._appearance_timer.start()          # 再换一格就重新计时

    def flush_appearance(self) -> bool:
        """还排着没重抛光的那一下当场重抛光（重摆那几格之前、用例里不想等那 300 毫秒时）。返回做了没有。

        ui.yaml 在换格那一刻已经写过了，这里不再写一遍。"""
        timer = getattr(self, "_appearance_timer", None)
        if timer is None or not timer.isActive():
            return False
        self._apply_appearance()
        return True

    def _save_appearance(self) -> bool:
        """把三个下拉此刻的值写进 ui.yaml（带 ui_version）。写不下去就在页底说一句、返回 False。"""
        from bll.config import UI_CONFIG_VERSION, update_ui_config

        theme = self._theme_box.currentData()
        scale = self._scale_box.currentData()
        family = self._font_box.currentData()
        try:
            # 版本号一起写：这一刻的 theme 是人选的，别让 ui_theme() 当成老模板抄出来的再改判浅色
            update_ui_config(theme=theme, font_scale=scale, font_family=family,
                             ui_version=UI_CONFIG_VERSION)
        except OSError as exc:
            self._hint.setText(f"外观设置存不下来：{errtext.said(exc)}")
            return False
        return True

    def _apply_appearance(self) -> None:
        """整个应用按 ui.yaml 重抛光一遍、通知壳层（计时器到点、flush 都走这里）。"""
        self._appearance_timer.stop()

        from PySide6.QtWidgets import QApplication

        from ui.styles.loader import reload_app_styles

        reload_app_styles(QApplication.instance(), from_config=True)
        refresh = self._shell("refresh_theme")
        if refresh is not None:
            refresh()
        self._hint.setText("外观已更新。")

    def _on_restart_tour(self) -> None:
        fn = self._shell("restart_tour")
        if callable(fn):
            fn()

    def _shell(self, name: str):
        """壳层的回调（`shell_hooks`，壳层建好页面后注入）；没注入时退回 `self.window()` 上的同名方法。

        P7 复核（2026-09-25）：设置页可以拎到单独的窗口里，那时 `self.window()` 是那扇窗——改字号不再
        通知主窗口（眼睛那扇窗还是老尺寸，放大了的眼睛画出窗外），登录后侧栏身份与底栏库状态也不刷新。
        """
        hooks = getattr(self, "shell_hooks", None) or {}
        fn = hooks.get(name)
        if callable(fn):
            return fn
        fn = getattr(self.window(), name, None)
        return fn if callable(fn) else None

    # ------------------------------------------------------------ 账号

    def _build_account(self) -> QWidget:
        page, grid = _panel("账号与权限")
        self._account_grid = grid

        row = QHBoxLayout()
        self._login_user = QLineEdit()
        bare_placeholder(self._login_user, "账号")
        self._login_pass = QLineEdit()
        bare_placeholder(self._login_pass, "密码")
        self._login_pass.setEchoMode(QLineEdit.EchoMode.Password)
        self._login_btn = QPushButton("登录")
        set_btn_role(self._login_btn, "primary")
        self._login_btn.clicked.connect(self._do_login)
        self._logout_btn = QPushButton("登出")
        set_btn_role(self._logout_btn, "ghost")
        self._logout_btn.clicked.connect(self._do_logout)
        # 改自己的密码（2026-11-26，用户「用户也需要有办法改写密码」）：登录了公司账号才摆（`_refresh_account`）
        from bll.auth import password as _pw

        self._passwd_btn = QPushButton(f"{_pw.TITLE}…")
        set_btn_role(self._passwd_btn, "ghost")
        self._passwd_btn.clicked.connect(self.change_password)
        self._passwd_btn.hide()
        for w in (self._login_user, self._login_pass, self._login_btn, self._logout_btn, self._passwd_btn):
            row.addWidget(w)
        row.addStretch()
        grid.addLayout(row, 90, 0, 1, 2)

        self._account_hint = QLabel("")
        self._account_hint.setObjectName("accountHint")        # 登录 / 登出的结果（开页空着）
        self._account_hint.setProperty("class", "infoText")
        self._account_hint.setWordWrap(True)
        grid.addWidget(self._account_hint, 91, 0, 1, 2)

        # ERP 账号（2026-11-18，`bll/erp_api/account.py`）：员工自己的 ERP 账号，口令用 Windows DPAPI 加密存在这台电脑；
        # 本厂资料里没有 ERP 地址时整块不摆（`_refresh_account` 判）
        from bll.widgets import erp_text

        self._erp_box = QWidget()
        erp_row = QHBoxLayout(self._erp_box)
        erp_row.setContentsMargins(0, 0, 0, 0)
        self._erp_user = QLineEdit()
        bare_placeholder(self._erp_user, erp_text.ACCOUNT_USER)
        self._erp_pass = QLineEdit()
        bare_placeholder(self._erp_pass, erp_text.ACCOUNT_PASS)
        self._erp_pass.setEchoMode(QLineEdit.EchoMode.Password)
        self._erp_save_btn = QPushButton(erp_text.ACCOUNT_SAVE)
        set_btn_role(self._erp_save_btn, "outline")
        self._erp_save_btn.clicked.connect(self._do_erp_save)
        self._erp_forget_btn = QPushButton(erp_text.ACCOUNT_FORGET)
        set_btn_role(self._erp_forget_btn, "ghost")
        self._erp_forget_btn.clicked.connect(self._do_erp_forget)
        # ERP 客户档案整份补进本机客户资料（2026-12-07 第 1 条；只补空格，`bll/erp_api/customer_sync.py`）
        self._erp_sync_btn = QPushButton(erp_text.CUSTOMER_SYNC)
        set_btn_role(self._erp_sync_btn, "outline")
        self._erp_sync_btn.clicked.connect(self._do_erp_customer_sync)
        for w in (self._erp_user, self._erp_pass, self._erp_save_btn, self._erp_forget_btn, self._erp_sync_btn):
            erp_row.addWidget(w)
        erp_row.addStretch()
        grid.addWidget(self._erp_box, 92, 0, 1, 2)
        self._erp_hint = QLabel("")
        self._erp_hint.setObjectName("erpAccountHint")         # 存 / 删 ERP 账号的结果（开页空着）
        self._erp_hint.setProperty("class", "infoText")
        self._erp_hint.setWordWrap(True)
        grid.addWidget(self._erp_hint, 93, 0, 1, 2)
        # 「维护权限」那一块 2026-11-01 挪去侧栏「权限管理」（`activity/access_activity.py`，用户「全部权限一页管」）
        return page

    # ------------------------------------------------------------ 后台活（W12，2026-10-04）

    def _job_buttons(self, key: str) -> list:
        """每件后台活管哪几颗键（跑着时灰着）。登录、登出、刷新配置都要写配置 / 凭证，互相不能并着跑，
        所以共用一个 key「auth」：哪一件在跑，三颗键一起灰。"""
        names = {"auth": ("_login_btn", "_logout_btn", "_provision_btn", "_passwd_btn"),
                 "erp": ("_erp_save_btn", "_erp_forget_btn", "_erp_sync_btn"),
                 "storage": ("_storage_btn",)}.get(key, ())
        return [b for b in (getattr(self, n, None) for n in names) if b is not None]

    def _sync_job_buttons(self) -> None:
        """按「哪件活在跑」摆每颗键的灰亮。"""
        for key in ("auth", "erp", "storage"):
            idle = key not in self._jobs
            for btn in self._job_buttons(key):
                try:
                    btn.setEnabled(idle)
                except RuntimeError:
                    pass          # 已经被 Qt 释放了

    def _run_job(self, key: str, job, *, label: str, writes: bool, on_done, on_progress=None) -> bool:
        """把要走网络 / 连库的那一段 `job()` 放到后台跑，跑完在界面线程上调 `on_done(结果, 出错了没有)`。

        2026-10-04 卡顿与瘦身 W12（F5-11）：登录（一次登录请求 + 四五份配置，每份 10 秒超时）、刷新配置、
        列出 / 保存维护权限（当时还有「同步综合管理系统」，2026-10-14 删了）原先全在界面线程上跑，网络一慢窗口就
        「未响应」。现在用 `brain_tasks.BrainTask`（不要明言大脑的 client：`client_factory` 给 None）：
        - 退出时壳层 `brain_tasks.wait_all(None)` 等它跑完（写配置写到一半就析构线程是 qFatal），
          写类的活在退出确认框里说一句（`_QUIT_SAID`）；正在退出时不再起新的；
        - 结果只用 Python 纯数据（元组 / 字符串 / 列表）过信号，PySide2 上也一样；
        - **测试缝只有一个**：`upload_tasks.SYNC` 为 True（tests/conftest.py 钉的）时当场在调用它的线程上跑完、
          当场调 `on_done`——既有的同步用例（`page._do_login()` 之后立刻看结果）一字不改照样过。
        同一个 key 的活在跑时不再起第二件，返回 False。`job` 自己接住业务异常、返回人话；
        漏出来的异常（只进日志）按「出错了」交给 `on_done`。
        给了 `on_progress`（更换存储位置那一趟，2026-11-19）：`job(say)` 拿到一个报进度的 `say(一句话)`，
        那句话在界面线程上交给 `on_progress`（线程那条路走 BrainTask 的 progress 信号）。
        """
        if key in self._jobs:
            return False
        from activity import brain_tasks, upload_tasks

        if brain_tasks.quitting():
            return False          # 人已经点了退出：不再起线程，这次也看不到结果
        self._jobs[key] = None
        self._sync_job_buttons()

        def finish(result, failed: bool) -> None:
            self._jobs.pop(key, None)
            try:
                self._sync_job_buttons()
                if not brain_tasks.quitting():
                    on_done(result, failed)
            except RuntimeError:
                pass              # 页面已经被 Qt 释放了（关窗之后排队送到的结果）

        if upload_tasks.SYNC:
            try:
                result, failed = (job(on_progress) if on_progress is not None else job()), False
            except Exception as exc:  # noqa: BLE001 - 堆栈只进日志，界面给人话
                import sys

                print(f"[settings] 「{label}」出错：{exc!r}", file=sys.stderr, flush=True)
                result, failed = None, True
            finish(result, failed)
            return True

        task = brain_tasks.BrainTask(
            (lambda _client, _cancel, progress: job(progress)) if on_progress is not None
            else (lambda _client, _cancel, _progress: job()), client_factory=lambda: None,
            label=label, writes=writes, quit_note=_QUIT_SAID.format(label=label) if writes else "",
            # 登录 / 登出 / 刷新配置（四五份配置，每份各有超时）退出要等很久、人又看不见：
            # × 也先问一句，别让人以为关了马上重开、两份进程同时写配置（同 #124）
            asks_on_quit=key in _ASK_ON_QUIT_KEYS)
        # BrainTask 把漏出来的异常记日志后交一个 BrainError 回来（err 不为 None）：这里只当「出错了」
        task.done.connect(lambda result, err: finish(result, err is not None))
        if on_progress is not None:
            task.progress.connect(on_progress)
        self._jobs[key] = task
        task.start()
        return True

    def _refresh_account(self) -> None:
        _fill_grid(self._account_grid, self._account_rows(), skip_after=89)
        self._refresh_erp_account()
        self._sync_passwd_btn()
        # 侧栏的身份也一起刷：登录/登出之后不该要人重启才看得到（走 `_shell`：设置页可能开在单独窗口里）
        refresh = self._shell("refresh_identity")
        if refresh is not None:
            refresh()
        # 底栏那句连库状态**不在这里刷**（2026-10-04 W12）：这里每次进门都走，而刷底栏要连一次库
        # （云库上新建一条连接 0.6～0.75 秒）。它只在登录 / 登出 / 刷新配置做完之后刷（`_refresh_footer`）

    @staticmethod
    def _erp_host() -> str:
        """本厂资料里 ERP 地址的主机；没配、地址不对回空串（ERP 那一块不摆）。"""
        from urllib.parse import urlsplit

        from bll.erp_api.session import ErpError, origin_of
        from bll.erp_web import configured_url

        url = configured_url()
        if not url:
            return ""
        try:
            return urlsplit(origin_of(url)).hostname or ""
        except ErpError:
            return ""

    def _refresh_erp_account(self) -> None:
        box = getattr(self, "_erp_box", None)
        if box is None:
            return
        host = self._erp_host()
        box.setVisible(bool(host))
        self._erp_hint.setVisible(bool(host))
        if host and not self._erp_user.text().strip():
            from bll.erp_api import account as erp_account

            self._erp_user.setText(erp_account.saved(host))

    def _do_erp_save(self) -> str:
        """存 ERP 账号：先在后台登一次 ERP（账号口令不对就不存）；ERP 这会儿连不上照样存、说一句。"""
        from bll.erp_api import account as erp_account
        from bll.erp_api.session import ErpError, ErpSession
        from bll.erp_web import configured_url
        from bll.widgets import erp_text

        host, user, password = self._erp_host(), self._erp_user.text().strip(), self._erp_pass.text()
        if not host:
            self._erp_hint.setText("本厂资料里没有 ERP 地址。")
            return self._erp_hint.text()
        if not user or not password:
            self._erp_hint.setText("ERP 账号和口令都要填。")
            return self._erp_hint.text()
        url = configured_url()

        def job():
            try:
                with ErpSession(url, user, password) as session:
                    session.login()
            except ErpError as exc:
                return exc.code, exc.said
            return "ok", ""

        def done(result, failed: bool) -> None:
            code, why = result if isinstance(result, tuple) else ("", "")
            if failed or code in ("login", "config", "blocked"):
                self._erp_hint.setText(f"没存：{why or 'ERP 那一步出错了。'}")
                return
            try:
                erp_account.save(host, user, password)
            except (OSError, ValueError) as exc:
                self._erp_hint.setText(f"没存：{errtext.said(exc)}")
                return
            self._erp_pass.clear()
            if code == "ok":
                self._erp_hint.setText(erp_text.ACCOUNT_SAVED.format(user=user))
            else:
                self._erp_hint.setText(erp_text.ACCOUNT_SAVED_UNCHECKED.format(user=user, why=why))
            _fill_grid(self._account_grid, self._account_rows(), skip_after=89)

        if not self._run_job("erp", job, label="正在登 ERP", writes=False, on_done=done):
            self._erp_hint.setText("上一次还没做完。")
        return self._erp_hint.text()

    def _do_erp_customer_sync(self) -> str:
        """「从 ERP 同步客户资料」：后台用这台电脑上存的 ERP 账号取回 ERP 客户档案整份、补进本机客户资料（只补空格）。"""
        if not self._erp_host():
            self._erp_hint.setText("本厂资料里没有 ERP 地址。")
            return self._erp_hint.text()

        def job():
            from bll.erp_api import customer_sync
            from bll.erp_api.session import ErpError, open_session
            from bll.store import db

            try:
                with open_session() as session:
                    records = customer_sync.fetch_all(session)
            except ErpError as exc:
                return f"没同步：{exc.said.rstrip('。')}。"
            try:
                conn = db.connect()
            except OSError as exc:                  # 连不上库（DbUnavailable 是 OSError）
                return f"没同步：{errtext.said(exc)}"
            try:
                return customer_sync.sync(conn, records)["said"]
            except Exception as exc:  # noqa: BLE001 - 库那边的错说人话（铁律 6）
                return f"没同步完：{errtext.said(exc)}"
            finally:
                conn.close()

        def done(result, failed: bool) -> None:
            self._erp_hint.setText(str(result) if not failed and result else "没同步：ERP 那一步出错了。")

        if not self._run_job("erp", job, label="正在同步 ERP 客户资料", writes=True, on_done=done):
            self._erp_hint.setText("上一次还没做完。")
        return self._erp_hint.text()

    def _do_erp_forget(self) -> str:
        from bll.erp_api import account as erp_account
        from bll.widgets import erp_text

        try:
            gone = erp_account.forget()
        except OSError as exc:              # 文件被占着 / 没权限：原先在槽里抛掉，点了没反应
            self._erp_hint.setText(f"没删掉：{errtext.said(exc)}")
            return self._erp_hint.text()
        self._erp_user.clear()
        self._erp_pass.clear()
        self._erp_hint.setText(erp_text.ACCOUNT_FORGOTTEN if gone else erp_text.ACCOUNT_NONE)
        _fill_grid(self._account_grid, self._account_rows(), skip_after=89)
        return self._erp_hint.text()

    def _refresh_footer(self) -> None:
        """底栏那句连库状态（2026-09-15）：公司库要登录才连，登录成功那一刻底栏还写着「还没登录过公司账号」，
        原先要重启才消失。登录、登出、刷新配置做完都调它；连不上时底栏自己说 DbUnavailable 的原因。"""
        refresh_footer = self._shell("refresh_footer_stats")
        if refresh_footer is not None:
            refresh_footer()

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
            return [("状态", "账号模块加载失败，按无权限处理（单价与金额不可见）。")]
        except OSError as exc:
            import sys

            print(f"[settings] 账号配置读取失败: {exc!r}", file=sys.stderr, flush=True)
            return [("状态", "账号配置读不出来，按未登录处理。")]

        mode = {
            "standalone": "单机模式（未启用账号，全功能可用）",
            "cloud": "已登录（云端账号，本机离线验签）",
            "cache": "未登录 / 凭证已失效",
        }.get(identity.via, identity.via)
        try:
            from bll.auth.caps import CAP_LABELS, granted

            mine = "、".join(CAP_LABELS[c] for c in granted(identity)) or "只能提议"
        except Exception:  # noqa: BLE001 - 判不出来就说判不出来
            mine = "读不出来"
        # 名字是实际姓名、不是登录账号（2026-10-21 用户）；登录账号另摆一行（数据），同名的两个人靠它分得出
        shown = identity.label
        login_row: list[tuple[str, str]] = []
        if identity.via == "cloud":
            try:
                from bll.auth.service import shown_name
                from bll.auth.tokens import membership_label

                name = shown_name(identity, cfg)
                if name:
                    shown = f"{name}（{membership_label(identity.membership)}）"
                if identity.username and name != identity.username:
                    login_row = [("登录账号", identity.username)]
            except Exception:  # noqa: BLE001 - 姓名取不到就照旧摆账号
                pass
        rows = [
            ("运行模式", mode),
            # 未登录必须带原因（Identity.why_not）：「凭证已失效」和「配置文件读坏了」要分得出来
            ("当前身份", shown + (f"　{identity.why_not}" if identity.why_not else "")),
            *login_row,
            ("单价与金额", "可查看" if price else
             ("不可查看（未登录）" if not identity.authenticated else "不可查看（需专业及以上权限）")),
            # 知识库与 AI 规则的维护权限（2026-09-29，按人按公司随令牌下发，判据在 bll/auth/caps.py）
            ("维护权限", mine),
        ]
        try:
            # 现在的密码是统一的初始密码（2026-11-26，用户「告诉用户现在的密码是所有账号初始时一致的」）：只在是的时候摆
            from bll.auth import password as _pw
            from bll.auth.service import password_initial

            if password_initial(cfg):
                rows.append((_pw.INITIAL_ROW, _pw.INITIAL_SAID))
        except Exception:  # noqa: BLE001 - 判不出来就不摆这一行
            pass
        try:
            # 限制（2026-10-20，少给的，随令牌下发，判据在 bll/auth/limits.py）：只在有的时候摆这一行
            from bll.auth.limits import LIMIT_LABELS, held

            limited = "、".join(LIMIT_LABELS[k] for k in held(identity))
        except Exception:  # noqa: BLE001 - 判不出来就不摆，别拦住这一页
            limited = ""
        if limited:
            rows.append(("限制", limited))
        try:
            # 文件夹可见范围（2026-11-01 权限管理，随令牌下发，判据在 bll/auth/limits.py）：只在有范围的时候摆这一行
            from bll.auth.limits import scope_others

            others = scope_others(identity)
        except Exception:  # noqa: BLE001 - 判不出来就不摆
            others = None
        if others is not None:
            rows.append(("能看到的文件夹",
                         "和自己" + (f"、{'、'.join(n for _k, n in others)}" if others else "") + "相关的"))
        if identity.via == "standalone":
            # **单机模式要说清「为什么没在用公司账号」**（2026-09-18 用户报「在其他电脑上
            # 出现此机器没有登陆过公司账号的问题，分明已经登录了」）：单机这条分支
            # 不带 `why_not`，而且根本没看过凭据文件，于是登录过的人和没登录过的人
            # 在这一页看到的是同一句「单机模式（未启用账号，全功能可用）」。
            # 凭据在不在是分得出来的，点名把两条路径摆出来。
            try:
                from bll.auth.service import standalone_diagnosis

                said = standalone_diagnosis(cfg)
            except Exception as exc:      # noqa: BLE001 - 说不清就不摆这一行，别拦住这一页
                import sys

                print(f"[settings] 单机诊断失败: {exc!r}", file=sys.stderr, flush=True)
                said = ""
            if said:
                rows.append(("为什么没在用公司账号", said))
        else:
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
        try:
            # 这台电脑上存的 ERP 账号（2026-11-18，`bll/erp_api/account.py`）：本厂资料里有 ERP 地址才摆这一行
            from bll.erp_api import account as erp_account
            from bll.widgets import erp_text

            host = SettingsActivity._erp_host()
            if host:
                rows.append((erp_text.ACCOUNT_ROW, erp_account.saved(host) or "未提供"))
        except Exception:  # noqa: BLE001 - 判不出来就不摆这一行
            pass
        # 原先这里还有一行「下车间视图：提料分单等下车间单据一律不含价格……」——那是口径说明，
        # 不是这台机器、这个账号的状态，2026-09-28 铁律 12 删了（口径本身留在 CLAUDE.md「数据口径」）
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

    def _do_login(self) -> str:
        """「登录」= 登录 + 把这台机器的四份配置一起取回来（2026-09-12 合一）。

        在此之前这一页有**两处**要输账号密码：这里的「登录」只拿身份、不下发配置，
        模型面板那颗「登录并连接」只拿 llm/db/oss、不留身份。同一套账号密码输两遍，
        而且做完任意一半都像是做完了——换台机器装好之后「登录了却连不上库」就是这么来的。

        2026-10-04 W12：取配置那一串在后台跑（`_run_job`），登录 / 登出 / 刷新配置三颗键跑着时灰着；
        `login_and_provision` 自己的先后（auth.yaml 先取、令牌先验过再落盘）与逐份那几行一字没动。
        返回此刻 `_account_hint` 那一行（测试里当场跑完时就是结果）。
        """
        try:
            from bll.auth.provision import login_and_provision
        except ImportError:
            self._account_hint.setText("账号模块加载失败。")
            return self._account_hint.text()
        user = self._login_user.text().strip()
        password = self._login_pass.text()
        if not user or not password:
            self._account_hint.setText("账号或密码没填。")
            return self._account_hint.text()
        if "auth" in self._jobs:
            self._account_hint.setText("上一次还没做完。")
            return self._account_hint.text()
        self._account_hint.setText("正在登录并取回配置…")
        _forget_db_failures()       # 人点的登录：留着的公司库连接与上一次「连不上」的缓存都不要了

        def job():
            try:
                return login_and_provision(user, password)
            except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
                import sys

                print(f"[auth] 登录异常: {exc!r}", file=sys.stderr, flush=True)
                return None

        self._run_job("auth", job, label="正在登录并取回配置", writes=True, on_done=self._on_login_done)
        return self._account_hint.text()

    def _on_login_done(self, result, failed: bool) -> None:
        self._login_pass.clear()
        if failed or not isinstance(result, tuple):
            # 网络异常在 login_and_provision 里就接住了，能逃到这里的恰恰不是网络问题
            self._account_hint.setText("登录时出了内部错误。")
            return
        _ok, lines, _sid = result
        # 四行结果逐行显示：哪一份没取到要看得见，别用一句「登录成功」把它盖过去（铁律 3）
        self._account_hint.setText(chr(10).join(lines))
        self._refresh_account()
        self._refresh_model_if_shown()
        self._refresh_footer()
        if _ok:
            self._warm_after_login()

    def _refresh_model_if_shown(self) -> None:
        """「模型」那一组露着才当场重读（W12）：它要数一次「待上云」（连库）、扫一遍缓存目录（2026-10-04
        第五波起这两样都在后台，见 `_count_model_numbers`）；没露着的话切过去那一刻 `show_section`
        本来就会读，这里读了也是白读。"""
        if self.current_section() == "model":
            self._refresh_model()

    def _warm_after_login(self):
        """登录成了：在后台刷一次规则与知识的本机快照（`bll.knowledge.startup.warm`）。

        2026-10-04（审计 s4）：原先只在启动时、换完令牌之后跑一次，启动以后才在这里登录的要再重启一次，
        转格式与核对才带得上公司库里的规则与知识。守护线程、一个字都不上屏（同启动那一条）；和启动那一条同时跑
        只是各刷一遍快照（写是原子的）。返回起的那条线程（测试等它）。
        2026-10-05（D14）：原先这一下还迁一次旧的转换规则，迁移整条链删了，只剩刷快照。"""
        import threading

        try:
            from bll.knowledge.startup import warm
        except Exception as exc:  # noqa: BLE001 - 后台动作起不来不拦登录
            import sys

            print(f"[knowledge] 登录后的后台动作起不来：{exc!r}", file=sys.stderr, flush=True)
            return None
        thread = threading.Thread(target=warm, daemon=True, name="knowledge-warm-after-login")
        thread.start()
        self._warm_thread = thread
        return thread

    # ------------------------------------------------------------ 改密码（2026-11-26）

    def _sync_passwd_btn(self) -> None:
        """「修改密码…」只在登录了公司账号时摆（单机、没登录没有密码可改）。"""
        try:
            from bll.auth.service import current_identity

            on = current_identity().via == "cloud"
        except Exception:  # noqa: BLE001 - 判不出来就不摆
            on = False
        self._passwd_btn.setVisible(on)

    def _password_dialog(self):
        """「修改密码」那一扇（Win7 弹窗关也调它）。"""
        from ui.widgets.change_password_dialog import ChangePasswordDialog

        return ChangePasswordDialog(on_submit=self.apply_password_dialog, parent=self.dialog_parent())

    def change_password(self) -> str:
        """「修改密码…」：开小窗填原密码、新密码两遍，点「改密码」在后台改。返回此刻 `_account_hint` 那一行。"""
        dlg = self._password_dialog()
        self._last_dialog = dlg
        if self._exec_dialogs:
            dlg.exec()
        return self._account_hint.text()

    def apply_password_dialog(self, dlg) -> str:
        """把小窗里填的交给账号服务（后台，`bll/auth/password.change_password`）。成了：关窗、账号那一行写结果、
        重摆账号那几行（「密码」那一行跟着没了）；没成：窗不关、窗底写原因。用例填完小窗直接调它。返回此刻那一句。"""
        from bll.auth import password as _pw

        values = dlg.values()
        why = _pw.check(values.get("old"), values.get("new"), values.get("again"))
        if why:
            dlg.set_busy(False, why)
            return why
        out = [_pw.CHANGING]

        def job():
            return _pw.change_password(values["old"], values["new"], values["again"])

        def done(result, failed: bool) -> None:
            ok, said = result if (not failed and isinstance(result, tuple)) else (False, "")
            said = said or "改密码时出了内部错误。"
            out[0] = said
            if not ok:
                if dlg.is_closed():
                    self._account_hint.setText(said)
                else:
                    dlg.set_busy(False, said)
                return
            if not dlg.is_closed():
                dlg.accept()
            self._account_hint.setText(said)
            self._refresh_account()

        dlg.set_busy(True, _pw.CHANGING)
        if not self._run_job("auth", job, label=_pw.CHANGING.rstrip("…"), writes=True, on_done=done):
            out[0] = "上一次还没做完。"
            dlg.set_busy(False, out[0])
        return out[0]

    def _do_logout(self) -> str:
        """登出：删本机凭证、尽力通知服务器（那一下最多等 5 秒，W12 起在后台跑）。"""
        try:
            from bll.auth.service import AuthError, logout
        except ImportError:
            self._account_hint.setText("账号模块加载失败。")
            return self._account_hint.text()
        if "auth" in self._jobs:
            self._account_hint.setText("上一次还没做完。")
            return self._account_hint.text()

        def job():
            try:
                logout()
            except AuthError as exc:
                return False, errtext.said(exc)
            return True, ""

        def done(result, failed: bool) -> None:
            if failed or not isinstance(result, tuple):
                self._account_hint.setText("登出时出了内部错误。")
                return
            ok, why = result
            if not ok:
                self._account_hint.setText(why)
                return
            self._account_hint.setText("已登出。")
            self._refresh_account()
            self._refresh_footer()

        self._run_job("auth", job, label="正在登出", writes=True, on_done=done)
        return self._account_hint.text()

    # ------------------------------------------------------------ 模型

    def _build_model(self) -> QWidget:
        page, grid = _panel("大模型")
        self._model_grid = grid
        # 原先第 90 行是一段「模型与 key 在 config/llm.yaml 里改…」的说明——2026-09-28 铁律 12 删了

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
        refresh_btn.clicked.connect(self._do_refresh_provision)
        self._provision_btn = refresh_btn
        rl.addWidget(refresh_btn)
        rl.addStretch()
        grid.addWidget(row, 91, 1)
        # 开页空着，点了「刷新配置」才写取回的结果（2026-09-28 铁律 12）
        self._provision_hint = QLabel("")
        self._provision_hint.setObjectName("provisionHint")
        self._provision_hint.setProperty("class", "infoText")
        self._provision_hint.setWordWrap(True)
        grid.addWidget(self._provision_hint, 92, 0, 1, 2)

        # 合同预览什么时候让整理功能填（2026-11-21 用户：「打开文件夹就填，但是设置里面可以调，调成手动点一下才填，
        # 有些厂家对于成本控制有要求，有些没有」）：存 ui.yaml 的 `doc_preview.fill`（这台电脑），`contract_draft.fill_mode` 每次现读
        from bll.formats.contract_draft import FILL_MODES

        grid.addWidget(_label("合同预览"), 93, 0)
        self._fill_box = QComboBox()
        self._fill_box.setObjectName("settingsPreviewFill")
        self._fill_box.setAccessibleName("合同预览")
        for key, name in FILL_MODES:
            self._fill_box.addItem(name, key)
        self._fill_box.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._fill_box.installEventFilter(self._wheel_guard)
        self._load_fill_mode()
        self._fill_box.currentIndexChanged.connect(self._on_fill_mode)
        grid.addWidget(self._fill_box, 93, 1)
        self._fill_hint = QLabel("")
        self._fill_hint.setObjectName("fillModeHint")
        self._fill_hint.setProperty("class", "infoText")
        self._fill_hint.setWordWrap(True)
        grid.addWidget(self._fill_hint, 94, 0, 1, 2)

        # 本机缓存（2026-09-12「去本地化」）：云端是真值，本机这份只是取回来的副本，随时可清。
        # **只删 cache/blobs，绝不碰 archive/**——那是导入时留的本机备份，清掉就真没了。
        grid.addWidget(_label("本机缓存"), 95, 0)
        cache_row = QWidget()
        cl = QHBoxLayout(cache_row)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(6)
        self._cache_state = QLabel("")
        self._cache_state.setObjectName("cacheState")          # 缓存份数、占用、目录（数据）
        self._cache_state.setProperty("class", "infoText")
        self._cache_state.setWordWrap(True)
        # 目录是一长串路径，自动换行也断不开，原先把「模型」那一组顶到 980（2026-12-02）：最窄给一点、靠换行往下长
        self._cache_state.setMinimumWidth(T.px(_COMBO_MIN_PX))
        self._cache_state.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        cl.addWidget(self._cache_state, stretch=1)
        clear_btn = QPushButton("清理缓存")
        set_btn_role(clear_btn, "ghost")
        clear_btn.clicked.connect(self._do_clear_cache)
        cl.addWidget(clear_btn)
        grid.addWidget(cache_row, 95, 1)

        # 订单助手（2026-12-09 拍板「设置里能关」）：进订单文件夹、这一单有事要办时自动打开右边 AI 栏，还是只挂红点。
        # 存 ui.yaml 的 `order_assist.auto_open`（这台电脑），`bll/order_assist/settings.auto_open` 每次现读
        from bll.order_assist import text as assist_text

        grid.addWidget(_label(assist_text.CARD_NAME), 96, 0)
        self._assist_box = QComboBox()
        self._assist_box.setObjectName("settingsOrderAssist")
        self._assist_box.setAccessibleName(assist_text.CARD_NAME)
        self._assist_box.addItem("自动打开", True)
        self._assist_box.addItem("不自动打开", False)
        self._assist_box.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._assist_box.installEventFilter(self._wheel_guard)
        self._load_assist_mode()
        self._assist_box.currentIndexChanged.connect(self._on_assist_mode)
        grid.addWidget(self._assist_box, 96, 1)
        self._assist_hint = QLabel("")
        self._assist_hint.setObjectName("assistModeHint")
        self._assist_hint.setProperty("class", "infoText")
        self._assist_hint.setWordWrap(True)
        grid.addWidget(self._assist_hint, 97, 0, 1, 2)

        # 原先这里还有一行「综合管理系统」+「同步综合管理系统」键（2026-09-05 共库：只读若依的表、写本库镜像）。
        # 2026-10-14 用户「若依相关的都可以删了」（若依 2026-10-09 起弃用）：连同 `_do_sync_crm` 与
        # `bll/erp_link` 整个删了。库里已经镜像进来的客户、订单、跟进记录照常显示，一列都没动。
        return page

    def _load_assist_mode(self) -> None:
        """「订单助手」那一格照 ui.yaml 摆（摆的时候不存）。"""
        from bll.order_assist import settings as assist_settings

        self._assist_box.blockSignals(True)
        try:
            _select_by_data(self._assist_box, bool(assist_settings.auto_open()))
        finally:
            self._assist_box.blockSignals(False)

    def _on_assist_mode(self) -> str:
        """换了「订单助手」那一格：存进这台电脑的 ui.yaml，下一次进文件夹就照它。返回那一句结果。"""
        from bll.order_assist import settings as assist_settings

        try:
            assist_settings.save_auto_open(bool(self._assist_box.currentData()))
        except OSError as exc:
            said = f"订单助手的设置存不下来：{errtext.said(exc)}"
        else:
            said = ""
        self._assist_hint.setText(said)
        return said

    def _load_fill_mode(self) -> None:
        """「合同预览」那一格照 ui.yaml 摆（摆的时候不存）。"""
        from bll.formats.contract_draft import fill_mode

        self._fill_box.blockSignals(True)
        try:
            _select_by_data(self._fill_box, fill_mode())
        finally:
            self._fill_box.blockSignals(False)

    def _on_fill_mode(self) -> str:
        """换了「合同预览」那一格：存进这台电脑的 ui.yaml，下一次进文件夹就照它（不用重启）。返回那一句结果。"""
        from bll.config import update_ui_config

        from bll.formats.contract_draft import FILL_CHOSEN_KEY

        key = str(self._fill_box.currentData() or "")
        try:
            # 带上「是人选的」那个记号：没有它的 `fill: auto` 当模板抄进去的老值（contract_draft 文件头 2026-11-28）
            update_ui_config(doc_preview={"fill": key, FILL_CHOSEN_KEY: True})
        except OSError as exc:
            said = f"合同预览的设置存不下来：{errtext.said(exc)}"
        else:
            said = ""
        self._fill_hint.setText(said)
        return said

    def _do_refresh_provision(self) -> str:
        """「刷新配置」：用凭证里留着的会话令牌重拉四份配置，**不再要账号密码**。

        会话过期（401）时如实说去账号栏重登，别让人对着一句「失败了」猜。auth.yaml 被拒时
        `refresh_provision` 自己停下、别的几份不换（那条判据在 bll 里，这里只摆它逐份说的话）。
        W12 起在后台跑，跑着时登录 / 登出 / 刷新配置三颗键灰着。返回此刻 `_provision_hint` 那一行。
        """
        from bll.auth.provision import refresh_provision

        if "auth" in self._jobs:
            self._provision_hint.setText("上一次还没做完。")
            return self._provision_hint.text()
        self._provision_hint.setText("正在从公司服务器取回配置…")
        _forget_db_failures()       # 人点的刷新配置：留着的公司库连接与上一次「连不上」的缓存都不要了

        def job():
            try:
                return refresh_provision()
            except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
                import sys

                print(f"[provision] 刷新配置异常: {exc!r}", file=sys.stderr, flush=True)
                return False, ["取配置时出了内部错误。"]

        def done(result, failed: bool) -> None:
            if failed or not isinstance(result, tuple):
                result = (False, ["取配置时出了内部错误。"])
            any_ok, results = result
            self._provision_hint.setText(chr(10).join(results))
            if any_ok:
                self._refresh_model_if_shown()
                self._refresh_account()
                self._refresh_footer()

        self._run_job("auth", job, label="正在从公司服务器取回配置", writes=True, on_done=done)
        return self._provision_hint.text()

    def _pending_note(self) -> str:
        """「库里还有 N 份没上云」。这是「去本地化」做完没做完的唯一一个可核对的数字。

        读不了库要说没读出来（2026-09-15：原先回空串，人不知道是数完了还是没数）。
        说法在 `bll/widgets/model_text.pending_note`，网页版同一份。
        """
        from bll.widgets.model_text import pending_note

        return pending_note()

    def _count_model_numbers(self) -> None:
        """「待上云」与本机缓存这两个数在后台数（2026-10-04 卡顿与瘦身第五波，W12 剩下的那一半）。

        原先停在「模型」那一组进设置页（或切到这一组），界面线程上要连一次库数 `files`（云库上新建一条
        连接 0.6～0.75 秒），再 rglob 一遍整个缓存目录（几千份时又是几百毫秒）。现在 `_refresh_model`
        当场只摆读配置就得到的那几行，这两个数借 `_run_job` 到后台数，回来才接到「云存储」那一格后面、
        写进「本机缓存」那一行——**回来之前什么新字都不写**（数是数据：没数完就是没有，不写「正在数」，
        铁律 12），说法与原先逐字相同。
        数的过程中又刷过一次（登录 / 刷新配置之后、又切回这一组）：那一趟数的可能是换配置之前的库，
        回来时看代数不对就作废、再数一遍，不把旧库的数接到新配置后面。同一时刻只有一趟在数。
        """
        self._model_count_gen += 1
        gen = self._model_count_gen
        if "model" in self._jobs:
            return          # 在数的那一趟回来时看见代数变了，会再数一遍
        cleared = self._cache_cleared

        def job():
            # 两样都不碰界面：一个只翻文件系统，一个开自己的库连接数一下就关。
            # 缓存目录翻不下去（权限、被别的程序占着）不连累「待上云」那个数：那一行照旧不动
            try:
                usage = self._cache_usage()
            except OSError:
                usage = None
            return self._pending_note(), usage

        def done(result, failed: bool) -> None:
            if gen != self._model_count_gen:
                self._count_model_numbers()
                return
            if failed or not isinstance(result, tuple):
                note, usage = "　待上云数量数不出来。", None
            else:
                note, usage = result
            if cleared != self._cache_cleared:
                usage = None    # 数的过程中人点了「清理缓存」：那一行已经当场摆了清完的数，别拿清之前的盖回去
            self._show_model_counts(note, usage)

        self._run_job("model", job, label="正在数待上云的文件", writes=False, on_done=done)

    def _show_model_counts(self, note: str, usage) -> None:
        """后台数回来的两个数摆上去（界面线程）。「云存储」那一格是 `_refresh_model` 刚摆的那个标签。"""
        label = self._oss_value
        if label is not None:
            try:
                label.setText(self._oss_status + str(note or ""))
            except RuntimeError:
                pass          # 那一格已经被下一次重填拆掉了（排队送到的结果）
        if usage is not None:
            self._show_cache_state(usage)

    def _cache_usage(self) -> tuple[str, int, int]:
        """本机缓存 (目录, 份数, 占用字节)。目录不在就是 0 份（`model_text.cache_usage`）。"""
        from bll.widgets.model_text import cache_usage

        return cache_usage()

    def _refresh_cache_state(self) -> None:
        """当场量一遍缓存再摆（「清理缓存」之后用——那是人点的动作，本来就在界面线程上删文件）。"""
        self._show_cache_state(self._cache_usage())

    def _show_cache_state(self, usage) -> None:
        from bll.widgets.model_text import cache_line

        self._cache_state.setText(cache_line(usage))

    def _do_clear_cache(self) -> str:
        """清掉 `cache/blobs` 下的全部文件。**绝不碰 `archive/`**（那是本机备份，清了就真没了）。

        删与那一句结果在 `model_text.clear_cache`（网页版同一份）。"""
        from bll.widgets.model_text import CACHE_EMPTY_SAID, clear_cache

        self._cache_cleared += 1
        usage = self._cache_usage()
        said = clear_cache(usage)
        if said == CACHE_EMPTY_SAID:
            self._cache_state.setText(said)
            return said
        self._refresh_cache_state()
        self._cache_state.setText(self._cache_state.text() + "　" + said)
        return said

    def _refresh_model(self) -> None:
        # 几行字在 `bll/widgets/model_text`（网页版同一份）。db_line 在 status_text 后面接 connection_status
        # 那半句：status_text 只读 db.yaml，不过登录闸门——没登录时它照样印「MySQL：主机 X」，看着像库好好的。
        # 原先这里还有一行「视觉识别口径」——口径说明不是状态，2026-09-28 铁律 12 删了
        from bll.widgets.model_text import db_line, llm_rows, oss_line

        oss_status = oss_line()
        # 「待上云」那半句与本机缓存那一行要连库、要翻目录：2026-10-04 起在后台数，回来再接上
        rows = llm_rows() + [("公司数据库", db_line()), ("云存储", oss_status)]
        values = _fill_grid(self._model_grid, rows, skip_after=89)
        self._load_fill_mode()
        self._load_assist_mode()
        self._oss_status = oss_status
        self._oss_value = values[[k for k, _v in rows].index("云存储")]
        self._count_model_numbers()

    # ------------------------------------------------------------ 高级

    # ------------------------------------------------------------ CAD 通道

    def _build_cad(self) -> QWidget:
        """CAD 通道（2026-09-08 用户「CAD 的链接通道没有打通」）。

        查明：从源码跑通道是通的（config/dwg.yaml 指向出差包自带的转换器），装好的程序却没有
        任何地方能填转换器路径——安装包只带占位模板，数据盘也没有 dwg.yaml。这里给三件事：
        看现状（找到没有、从哪找到的）、选路径 / 自动查找（写进数据盘 dwg.yaml）、真转一次验证。
        """
        page, grid = _panel("CAD 通道")

        self._cad_state = QLabel("")
        self._cad_state.setObjectName("cadState")              # 转换器可用不可用（数据）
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
        # 只读的路径框：旁边已经摆着字段名「转换器」，不另写占位；三颗键不带悬停说明，
        # 装机步骤那一段说明也删了（2026-09-28 铁律 12，步骤留在 docs《CAD通道装机指引》）
        self._oda_path = QLineEdit()
        self._oda_path.setReadOnly(True)
        rl.addWidget(self._oda_path, stretch=1)
        pick = QPushButton("选择转换器…")
        set_btn_role(pick, "ghost")
        pick.clicked.connect(self._pick_oda_exe)
        rl.addWidget(pick)
        auto = QPushButton("自动查找")
        set_btn_role(auto, "ghost")
        auto.clicked.connect(self._auto_find_oda)
        rl.addWidget(auto)
        grid.addWidget(row, 1, 1)

        keys = QWidget()
        # 三颗键放不下就折行（2026-12-02：排成一行把「CAD 通道」那一组顶到 473，设置页最窄超过工作区下限 600）
        kl = WrapRow(keys, spacing=6)
        self._cad_test_btn = QPushButton("测试转换")
        set_btn_role(self._cad_test_btn, "primary")
        self._cad_test_btn.clicked.connect(self._test_cad_channel)
        kl.addWidget(self._cad_test_btn)
        # 一键下载安装 ODA 转换器（2026-10-12 用户「不要让用户自己下了」；不随包发：ODA 协议不许随商业软件分发，
        # 见 bll/dwg/oda_install.py 文件头）。Windows 10 以前的系统官网没有能用的版本，这颗键不摆
        self._oda_install_btn = QPushButton("下载安装转换器")
        self._oda_install_btn.setObjectName("odaInstall")
        set_btn_role(self._oda_install_btn, "ghost")
        self._oda_install_btn.clicked.connect(self.install_oda)
        from bll.dwg.oda_install import supported

        self._oda_install_btn.setVisible(supported()[0])
        kl.addWidget(self._oda_install_btn)
        # 官网怎么都连不上的机器（2026-11-23）：人在别的电脑上下好 ODA 的安装包、拷过来选它，照样核签名再装
        self._oda_file_btn = QPushButton("从文件安装…")
        self._oda_file_btn.setObjectName("odaInstallFile")
        set_btn_role(self._oda_file_btn, "ghost")
        self._oda_file_btn.clicked.connect(self._pick_oda_installer)
        self._oda_file_btn.setVisible(supported()[0])
        kl.addWidget(self._oda_file_btn)
        grid.addWidget(keys, 2, 1)
        self._cad_worker = None
        self._oda_worker = None
        self._oda_proc = None
        self._oda_timer = QTimer(self)
        self._oda_timer.setInterval(1000)
        self._oda_timer.timeout.connect(self._poll_oda_installer)
        return page

    def _refresh_cad(self) -> None:
        from bll.dwg.service import channel_status

        st = channel_status()
        self._oda_path.setText(st.get("exe") or "")
        if st.get("ok"):
            src = st.get("source") or ""
            where = {"配置": "按配置的路径", "自动找到": "自动找到的"}.get(src, src)
            self._cad_state.setText(f"可用：{st.get('label')}（{where}）。")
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
            said = "常见位置都没找到 ODA File Converter（Program Files\\ODA、数据盘 tools\\、程序旁 toolchain\\）。"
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
            said = f"转换器路径存不下来：{errtext.said(exc)}"
            self._hint.setText(said)
            return said
        self._refresh_cad()
        said = f"已记下转换器：{p}。"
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
                    ok, said = False, "测试时出了意外错误。"
                self.done.emit(ok, said)

        self._cad_test_btn.setEnabled(False)
        self._hint.setText("正在测试转换…")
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

    # ---- 一键下载安装 ODA 转换器（2026-10-12） ----

    #: 测试里换掉起 msiexec 那一下（收安装包路径，回一个有 `poll()` 的进程对象）
    _oda_launcher = None

    def install_oda(self) -> str:
        """「下载安装转换器」：后台从 ODA 官网下安装包、核签名，再起 ODA 自己的安装程序，装完自动认上。
        返回这一下的那一句（也写在提示条上）。已经找到转换器时不下载。"""
        from bll.dwg import oda_install
        from bll.dwg.channels import find_oda_converter

        ok, why = oda_install.supported()
        if not ok:
            return self._say_cad(why)
        if self._oda_worker is not None or self._oda_proc is not None:
            return self._say_cad("ODA 转换器正在下载或安装。")
        found = find_oda_converter()
        if found:
            self._save_oda_path(found)
            return self._say_cad(f"本机已经装了 ODA 转换器：{found}。")
        return self._start_oda_worker("", "正在从 ODA 官网下载转换器。")

    def _pick_oda_installer(self) -> None:
        """「从文件安装…」：挑一份 ODA 的 .msi 安装包（人在别的电脑上下好的）。"""
        from PySide6.QtWidgets import QFileDialog

        chosen, _ = QFileDialog.getOpenFileName(
            self, "选择 ODA 转换器安装包", str(Path.home() / "Downloads"),
            "Windows 安装包 (*.msi);;所有文件 (*)")
        if chosen:
            self.install_oda_from_file(chosen)

    def install_oda_from_file(self, path: str) -> str:
        """核人选的那份安装包（后缀、大小、MSI 魔数、ODA 的签名），过了就起 ODA 的安装程序；装完认上转换器。
        人选的那份不删。返回这一下的那一句。"""
        from bll.dwg import oda_install

        ok, why = oda_install.supported()
        if not ok:
            return self._say_cad(why)
        if self._oda_worker is not None or self._oda_proc is not None:
            return self._say_cad("ODA 转换器正在下载或安装。")
        return self._start_oda_worker(str(path), "正在核对安装包的签名。")

    def _start_oda_worker(self, local: str, said: str) -> str:
        from activity import brain_tasks

        if brain_tasks.quitting():
            return ""
        worker = _OdaFetch(self, local=local)
        worker.progress.connect(self._on_oda_progress)
        worker.done.connect(self._on_oda_fetched)
        worker.finished.connect(self._clear_oda_worker)
        self._oda_worker = worker
        self._oda_keep_file = bool(local)          # 人选的那份装完不删
        self._oda_install_btn.setEnabled(False)
        self._oda_file_btn.setEnabled(False)
        said = self._say_cad(said)              # 先写：很快回来时别把结果盖掉
        worker.start()
        return said

    def _say_cad(self, text: str) -> str:
        self._hint.setText(text)
        return text

    def _on_oda_progress(self, got: int, total: int) -> None:
        mb = got / 1024 / 1024
        if total:
            self._hint.setText(f"正在从 ODA 官网下载转换器（{mb:.0f} / {total / 1024 / 1024:.0f} MB）。")
        else:
            self._hint.setText(f"正在从 ODA 官网下载转换器（{mb:.0f} MB）。")

    def _clear_oda_worker(self) -> None:
        self._oda_worker = None

    def _oda_keys_enabled(self, on: bool) -> None:
        self._oda_install_btn.setEnabled(on)
        self._oda_file_btn.setEnabled(on)

    def _on_oda_fetched(self, path, why: str) -> None:
        if path is None:
            self._oda_keys_enabled(True)
            self._say_cad(f"ODA 转换器没装上：{why}")
            return
        from bll.dwg import oda_install

        try:
            launch = self._oda_launcher or oda_install.launch_installer
            self._oda_proc = (launch(path), Path(str(path)))
        except OSError as exc:
            import sys

            print(f"[settings] 起 ODA 安装程序失败：{exc!r}", file=sys.stderr, flush=True)
            self._oda_keys_enabled(True)
            self._say_cad("ODA 的安装程序没起来。")
            return
        self._say_cad("签名核对过了，ODA 的安装程序已经打开。")
        self._oda_timer.start()

    def _poll_oda_installer(self) -> None:
        """每秒看一眼 ODA 的安装程序退出没有；退出了就认转换器、写进配置、说结果。"""
        if self._oda_proc is None:
            self._oda_timer.stop()
            return
        proc, path = self._oda_proc
        code = proc.poll()
        if code is None:
            return
        self._oda_timer.stop()
        self._oda_proc = None
        self._oda_keys_enabled(True)
        if not getattr(self, "_oda_keep_file", False):
            try:
                path.unlink()                               # 下回来的 33 MB 安装包，装没装上都不留
            except OSError:
                pass
        self._oda_keep_file = False                         # 人自己选的那份（「从文件安装…」）不删
        from bll.dwg import oda_install
        from bll.dwg.channels import find_oda_converter

        ok, said = oda_install.result_said(code)
        found = find_oda_converter()
        if found:
            self._save_oda_path(found)
            self._say_cad(f"ODA 转换器装好了：{found}。")
        elif ok:
            self._say_cad("ODA 的安装程序装完了，但常见位置没找到转换器。")
        else:
            self._say_cad(said)
        self._refresh_cad()

    def oda_installing(self) -> bool:
        """正在下载 ODA 转换器（壳层退出前问；装的那一步是 ODA 自己的程序，关我们不影响它）。"""
        worker = self._oda_worker
        try:
            return bool(worker is not None and worker.isRunning())
        except RuntimeError:
            return False

    def workers_running(self) -> bool:
        """CAD 通道测试或 ODA 转换器下载还在跑没有（壳层退出前问）。"""
        if self.oda_installing():
            return True
        worker = self._cad_worker
        try:
            return bool(worker is not None and worker.isRunning())
        except RuntimeError:
            return False          # 已经被 Qt 释放了

    def stop_workers(self) -> None:
        """退出前等 CAD 通道测试跑完（2026-10-04 卡顿排查实锤的闪退）：它是这一页的子 QThread，
        转换器最长要等到超时；页面随窗口析构时它还在跑就是 qFatal（0xC0000409）。测试本身停不下来，
        只能等它自己结束（上限是转换器的超时）。ODA 转换器的下载请它停、等到停（半截的不留）。"""
        self._oda_timer.stop()
        oda = self._oda_worker
        if oda is not None:
            try:
                if oda.isRunning():
                    oda.requestInterruption()
                    oda.wait()
            except RuntimeError:
                pass
        worker = self._cad_worker
        if worker is None:
            return
        try:
            if worker.isRunning():
                worker.requestInterruption()
                worker.wait()
        except RuntimeError:
            pass                  # 已经被 Qt 释放了

    # ------------------------------------------------------------ 高级

    def _build_advanced(self) -> QWidget:
        page, grid = _panel("数据存放")
        self._advanced_grid = grid

        # 原先这里有「导出目录」选择器（用户反馈第 15 条），2026-09-15 随 paths.yaml 的 export_root
        # 一起删（用户「指向本地目录的配置全不留」）：导出固定落 <数据盘>/exports 并登记上云，
        # 交付页按 file_id 从云端取，目录指到哪儿已经不重要。数据盘根本身仍在 app.yaml 里。
        # 下面那段「数据盘位置在 config/app.yaml…」的说明 2026-09-28 铁律 12 删了——这一组只列目录。
        # 「更换存储位置」（2026-11-19 用户：「设置里做一个改变存储路径的功能」）：挑文件夹 → 判做法（`bll/storage_move.plan`）
        # → 过退出那道闸门 → 后台拷、记新位置 → 关程序重新打开。结果与进度写在本页底下那一行（`_hint`），这一行只摆键
        # 2026-11-23 用户：「现在还是没法在设置里面改数据库的位置，并且能直接在文件管理器里reveal」——这一排原先摆在
        # 那几行路径的最下面（第 90 行），左边那一项又叫「高级」，人找不到。挪到面板最上面（左边那一项同日改叫「存储位置」），
        # 旁边一颗「在文件管理器中显示」（`storage_move.reveal`：打开数据存放的那个文件夹、选中库那一份）
        self._storage_btn = QPushButton("更换存储位置…")
        self._storage_btn.setObjectName("storageMoveBtn")
        set_btn_role(self._storage_btn, "outline")
        self._storage_btn.clicked.connect(self._pick_storage_dir)
        self._reveal_btn = QPushButton("在文件管理器中显示")
        self._reveal_btn.setObjectName("storageRevealBtn")
        set_btn_role(self._reveal_btn, "outline")
        self._reveal_btn.clicked.connect(lambda _=False: self.reveal_storage())
        # 前面不摆「存储位置」那个标签（左边那一项、面板标题已经说了）：带着它这一排比「CAD 通道」那一组还宽，
        # 会把整页的最小宽度顶过工作区下限（离屏量过：这一组 269 → 带标签 420 上下，不带 380 以内）
        holder = QWidget()
        hl = QHBoxLayout(holder)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(8)
        hl.addWidget(self._storage_btn)
        hl.addWidget(self._reveal_btn)
        hl.addStretch()
        page.layout().insertWidget(1, holder)       # 标题下面、那几行路径上面
        return page

    def reveal_storage(self) -> str:
        """「在文件管理器中显示」：打开数据存放的文件夹（库在里面就选中它）。返回底下那一行的字（结果 / 原因）。"""
        from bll import storage_move

        _ok, said = storage_move.reveal()
        self._hint.setText(said)
        return said

    def _pick_storage_dir(self) -> None:
        from bll import data_location
        from bll.config import data_root

        start = data_location.pending_root() or data_root()
        start = start if start.is_dir() else (start.parent if start.parent.is_dir() else Path.home())
        chosen = QFileDialog.getExistingDirectory(self, "选择存储位置", str(start))
        if chosen:
            self._change_storage(chosen)

    def _change_storage(self, chosen: str) -> str:
        """人挑了 `chosen`：判做法 → 问（退出那道闸门，草稿、上传、后台任务那几句照问）→ 后台拷、记新位置 → 关程序重新打开。

        返回此刻底下那一行的字（问过了、开始拷了、没拷成的原因）。"""
        from bll import storage_move

        if "storage" in self._jobs:
            self._hint.setText("上一次还没做完。")
            return self._hint.text()
        the_plan = storage_move.plan(chosen)
        if the_plan.problem:
            self._hint.setText(the_plan.problem)
            return the_plan.problem
        ask = self._shell("ask_to_exit")
        if callable(ask):
            ok = ask(title="更换存储位置", question=the_plan.question, confirm_text=the_plan.confirm)
        else:
            from ui.widgets.confirm_dialog import ask as _ask

            ok = _ask(self, "更换存储位置", the_plan.question, confirm_text=the_plan.confirm)
        if not ok:
            self._hint.setText("")
            return ""
        try:
            from bll.store.changelog import actor_name

            by = actor_name()
        except Exception:  # noqa: BLE001 - 记不下是谁换的也照换
            by = ""

        def job(say):
            last = [0.0]

            def report(done: int, total: int, _name: str) -> None:
                import time

                now = time.monotonic()
                if now - last[0] >= 0.25 or done >= total:
                    last[0] = now
                    say(storage_move.progress_text(done, total))

            return storage_move.execute(the_plan, progress=report, by=by)

        def done(outcome, failed: bool) -> None:
            if failed or outcome is None:
                self._hint.setText("更换存储位置时出错了。")
                return
            self._hint.setText(outcome.said)
            self._refresh_advanced()
            if outcome.ok:
                relaunch = self._shell("close_for_relaunch")
                if callable(relaunch):
                    relaunch()

        self._hint.setText(storage_move.progress_text(0, the_plan.total) if the_plan.mode == storage_move.COPY
                           else "正在换存储位置。")
        self._run_job("storage", job, label="更换存储位置", writes=True, on_done=done,
                      on_progress=self._hint.setText)
        return self._hint.text()

    def _refresh_advanced(self) -> None:
        from bll.config import data_root as _data_root, user_config_dir
        from bll.exports import export_root
        from bll.store.db import default_db_path

        # 数据盘与库都照程序真正用的那一份说（2026-10-04「data_root 只认一处」）：原先这里另读
        # `load_app_config()["data_root"]`，数据盘上放了一份 app.yaml 就会和程序实际开的库对不上
        data_root = _data_root()
        db_path = default_db_path()
        rows = [
            ("数据根目录", f"{data_root}　（{'已就绪' if data_root.is_dir() else '尚未创建'}）"),
            ("数据库", f"{db_path}　（{'已建库' if db_path.is_file() else '尚未建库'}）"),
            ("云端文件缓存", str(data_root / "cache" / "blobs")),
            ("导出落点", str(export_root())),
            ("界面配置", str(user_config_dir() / "ui.yaml")),
        ]
        # 换过存储位置、程序还没重新打开（2026-11-19）：下次打开起用哪一个（数据）
        from bll import data_location

        pending = data_location.pending_root()
        if pending is not None:
            rows.insert(1, ("重新打开之后", str(pending)))
        _fill_grid(self._advanced_grid, rows, skip_after=79)

    # ------------------------------------------------------------ 绘图标准（2026-12-02 手画图转绘 CAD）

    def _build_drawing_standard(self) -> QWidget:
        """「绘图标准」一组：整块是 `DrawingStandardPanel`，结果写进本页底下那一行。建页时不读库，切到这一组才读。
        三栏的编辑器在面板里自己套着滚动区（不把设置页的下限顶过工作区），这里不另套。"""
        from activity.drawing_standard_panel import DrawingStandardPanel

        self._drawing_std = DrawingStandardPanel(self)
        self._drawing_std.said.connect(lambda t: self._hint.setText(t) if hasattr(self, "_hint") else None)
        return self._drawing_std

    def _build_doc_templates(self) -> QWidget:
        """「出单格式」一组（2026-12-03）：整块是 `DocTemplatesPanel`，结果写进本页底下那一行。建页时不读库，切到这一组才读。"""
        from activity.doc_templates_panel import DocTemplatesPanel

        self._doc_templates = DocTemplatesPanel(self)
        self._doc_templates.said.connect(lambda t: self._hint.setText(t) if hasattr(self, "_hint") else None)
        self._doc_templates.ask_ai.connect(self.ask_ai)
        return self._doc_templates

    def unsaved_reason(self) -> str:
        """有没保存的改动时说一句（壳层的退出确认接它，同客户页）：眼下只有绘图标准那一组攥着草稿。"""
        return self._drawing_std.unsaved_reason()

    # ------------------------------------------------------------ 关于（只能看）

    def _build_about(self) -> QWidget:
        """「关于」那一组：整块用 `AboutPanel`，与独立的关于页同一个类，不在这里抄第二份。

        **这里不 refresh**——读的时机在 `show_section` / `showEvent`，只在这一组真摆出来时读。
        """
        self._about = AboutPanel()
        return self._about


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
               skip_after: int) -> list:
    """重填信息行。`skip_after` 之后的行是固定控件（按钮、说明），不动它们。

    返回新摆的值标签（与 `rows` 一一对应）：后台数回来的数要接到其中某一格上（「模型」那一组的云存储）。"""
    for i in reversed(range(grid.count())):
        item = grid.itemAt(i)
        pos = grid.getItemPosition(i)
        if pos[0] > skip_after:
            continue
        w = item.widget()
        if w is not None:
            grid.removeWidget(w)
            w.hide()            # 先藏再拆：理由同 about_activity.AboutPanel._fill（不藏就成了没有主人的小窗）
            w.setParent(None)
            w.deleteLater()
    values = []
    for i, (label, value) in enumerate(rows):
        # FlowLabel 而不是 wordWrap 的 QLabel——理由同 about_activity._fill
        val = FlowLabel(value)
        val.setProperty("class", "infoText")
        # 这一格是数据（账号现状、模型、库、目录）——护栏按这个名字认它（铁律 12）
        val.setObjectName("settingsValue")
        lab = _label(label)
        lab.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        grid.addWidget(lab, i, 0)
        grid.addWidget(val, i, 1)
        values.append(val)
    return values


def _select_by_data(box: QComboBox, value) -> None:
    idx = box.findData(value)
    box.setCurrentIndex(idx if idx >= 0 else 0)
