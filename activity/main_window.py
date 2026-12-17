"""应用外壳：左侧边栏 + 内容列（工作区 | 右半边明言AI）+ 底部细状态条。

2026-09-24 明言大脑电脑版改版，照抄得到大脑电脑版（参考图 docs/明言大脑电脑版ui设计/）：

    ┌──────────┬──────────────────────────────────────────────────────────────┐
    │ 明言大脑  │ 返回 [首页][资源][核对…] 开窗 明言AI ··拖窗的空白·· 最小化 最大化 关闭 │ 自绘标题栏
    │ 搜索 Ctrl K├───────────────────────────────┬──────────────────────┤
    │ 首页      │     当前页面（页面栈）            │  （右半边 AI 栏，     │
    │ 资源      │                               │   得到2 那样；        │
    │ 明言AI    │                               │   默认收着）          │
    │ 文件与知识 │                               │                      │
    │  整理 核对 知识库                           │                      │
    │ 客户与拜访 │                               │                      │
    │ 设置 头像  ├──────────────── 细状态条：结果 · 库统计 · 时钟 ─────────────┤
    └──────────┴──────────────────────────────────────────────────────┘

**取代了什么**（CLAUDE.md 2026-09-24 那一条留档）：
- 顶部阶段条（接单 › 格式 › 核对 › 报价 › 交付 + 返回 + 更多）→ 侧栏（阶段角标挂在导航项上）、
  内容区顶上那条细栏（返回、单独开窗、明言AI 开关）、头像菜单（关于、退出）；
- 顶栏（标题、时钟、身份、公司）→ 窗口标题、底部状态条的时钟、侧栏最下面的头像块；
- 索引栏（客户 → 合同树、常用功能）→ Ctrl+K 快速跳转（常用功能 2026-10-08 整个删了）；
- 启动即全屏对话（v0.4 第 3 条）→ 启动在首页，AI 栏收着（照得到1）；
- 对话常驻左栏 → 明言AI 在**右半边**（得到2），或者点侧栏「明言AI」占满工作区。
- 阶段底栏（「下一步」「问 AI」、卡住时那句原因）→ **整条去掉**（2026-09-28 铁律 12「界面上不写提示」，
  用户拍板）；卡住的那一步只剩侧栏导航项上那枚红角标，没有悬停说明。`bll.workflow.stages` 算出来的
  状态照旧喂侧栏角标与首页待办栏。

**真无边框**（2026-09-28 第三轮第 2 条，用户：「虽然有了无边浏览器的设计，但是“明言大脑电脑版V0.9”
这几个字还是显示了，说明还没做到无边框。以及右上角的最小化，全屏化和关闭都用的是windows给的ui，
而不是自己设计的」）：窗框在 `ui/widgets/window_chrome.py`（hybrid：Qt 那边无边框，Windows 那边的
缩放边、系统菜单、贴靠、最小化动画全留着），这里只做四件事——
- `__init__` 一开头装 `FramelessChrome`，内容列第一行是 `TitleBar`：左边是 `ContentHeader`
  （返回 / 页签 / 开窗 / 明言AI，原先在工作区卡片顶上那一行），后面至少 `_TITLE_DRAG_MIN` 宽一段拖窗的空白，
  最右三颗自绘的窗口键（2026-11-26 起它们左边多一颗有新版本才露出来的「更新到 X」，归 `UpdateController`）；
  卡片里那一行没了。**标题栏不横跨侧栏**：侧栏照旧从窗口顶上盖到底（它的布局
  用例全靠这个），展开时盖住标题栏左边一截——同它盖住内容列左边一截是同一件事（已知取舍①）；
- `nativeEvent` 交给窗框（`getattr` 先问一句：建窗过程中就有消息进来）；
- 关闭键 = ×：真 Windows 上发 `SC_CLOSE`（与 Alt+F4 同一条路），离屏退回 `close()` 时
  `closing_from_titlebar()` 为真，`closeEvent` 那道「有草稿 / 有会中断的任务 / 在上传才问」的闸门
  两条都认。**不是**菜单「退出」那种每次都问；
- 侧栏顶上标志那一块走客户区拖窗（`_WindowDragSurface`，不算标题栏：侧栏靠 underMouse 判展开）。
`setWindowTitle(APP_TITLE)` 照旧设（任务栏、Alt+Tab 要它），窗里不画；**显示之后别再设**。

几条不能破的约定：
- **`_pages` 仍含 "chat"**，指向对话页本身。`main.py --selftest` 要遍历 `_pages` 逐页 `_go()`，
  对话不在页面栈里，`_go("chat")` 走的是「占满工作区打开明言AI」这条路，不是切栈。
- **`_chat_holder` 这个空壳不许拆**（2026-09-23 那条）：眼睛那个小浮层要把对话页整页借走，
  借的是壳里那一页，分栏结构一动不动。
- **一页一签**（2026-09-27 用户「现在没有浏览器式的标签页系统，加一个」，拍板一页一签）：内容区顶栏
  中间那排页签（`ui/widgets/tab_strip.py`）照 `_open_tabs` 摆——切到过的页按先后各占一签，
  页面仍是单例、状态天然保住；关掉当前那一签落到右邻（没有就左邻），一签不剩就重开首页；
  关掉的那一页从 `_history` 里剔掉（返回不许落到一个已经关掉的签上）。明言AI 不进这排。
  开在单独窗口里的页签只换个样子（`state="window"`）；从没切到过的页直接开进单独窗口
  （侧栏右键）也给一签——不然那扇窗在顶栏上没有影子。首页是最后一签（或其余签全开在窗里）时
  不关（关了当场又重开，等于白跑）。Ctrl+Tab / Ctrl+Shift+Tab 只在主窗口里的签之间轮
  （开在窗里的跳过，同关签落邻居那条），焦点在页内 QTabWidget 里时把键让给它。
  不持久化：每次启动只有首页那一签。
- **按住页签拖、工作区左右分屏**（2026-09-28 第三轮第 1 条，用户：「虽然有了标签页，但是没法拖拽标签页
  进行左右分页或者客户端多开」）：状态与动作全在 `activity/split_controller.py`，这里只留转调。
  外层分栏**仍是两格** [工作区 | AI 栏]；分屏嵌在工作区里（`_panes` = [`_stack` | `_side_pane`]，
  副格没用时藏着）。**主格永远是 `_stack`**，`current_page_key()` 的意思不变；分屏时另有
  `active_page_key()`（活动那一格：焦点落进哪格、点了哪格的签、放下去那一下）与 `visible_page_keys()`。
  侧栏高亮、「开窗」、Ctrl+W、返回、Ctrl+Tab 的起点跟活动格；侧栏、Ctrl+K、AI 跳页一律落主格。
  不在栈里的页（单独窗口、副格）一律经 `_off_stack` 跳过（落脚页、返回、关签落邻居）。
  拖出主窗口外松手 = `open_in_window(key, at=全局点)`；单独窗口标题栏上那一枚签拖回页签条或半边 = 收回来。
  打开 AI 栏放不下两格就先取消分屏、留下活动那一格（`_apply_cells` → `fit_work`），不自动恢复；
  分屏开着时主窗口下限抬到放得下两格（`_sync_min_width`）。进门 / 离开那张表在 split_controller 文件头。
- **分栏两格判「开没开」一律看 `isHidden()`**，不看宽度、更不看 `sizes()[0]`：窗口还没 show 的时候
  （自检、离屏测试）宽度全是 0，判宽度等于没判；收起 = `hide()`，不留一根孤零零的分隔条。
- **阶段状态只读**：`_refresh_stages()` 每次都重新从库里算（`bll.workflow.stages`），界面上任何
  点击都不会写它。AI 也不行。
- **建窗口不碰库**：首页、各页的 `on_enter` 与**第一次算阶段角标**都由 `main.py` 在 `show()` 之后发起
  （资源页 refresh 里有「补 LS 号」这条写操作，离屏测试与自检建窗口不许触发它；2026-09-25 起
  `__init__` 里也不再 `_refresh_stages()`——连库要几百毫秒，建窗口那一下不该等它）。
  某页报「阶段变了」时阶段与底栏统计**共用一条连接**（`_on_stage_changed`），两个方法都收 `conn=`。
  2026-10-04 起（卡顿与瘦身 W04）`stage_changed` 接的是 `_request_stage_refresh`：首页文件夹同步标脏，
  阶段 / 待办 / 底栏统计在**后台一趟**里一条连接算完（一阵子最多两趟、晚回来的旧结果按序号扔掉），
  开机那一下也只发这一趟；`_on_stage_changed` 等三个同步方法留着给用例、测试缝与自检（`activity/stage_refresh.py`）。
- 工作线程收尾（AI 请求线程、补传、快速跳转）在 closeEvent 里等待完成；单独开着的页面窗口
  也在那儿一起关（它们是顶层窗，不关的话进程退不了）。**closeEvent 的顺序**（2026-09-25 P8a 第二轮复核）：
  没保存的草稿、退出前该问的任务（`brain_tasks.asking_tasks()`：会被中断的上传录音，2026-09-27 第二轮 S7
  复核；要等很久而人看不见的重新生成复盘，同日第二轮复核 #124）
  先问（× / Alt+F4 / 任务栏关闭这几条窗口系统发来的，与菜单「退出」共用 `_ask_to_exit`；
  代码里调的 `close()` 不问，见 `_closing_from_window_system`）→ 打开 `brain_tasks` 的「正在退出」开关
  → 各页 `on_leave` → 关单独窗口、等快速跳转 → 有明言大脑任务在跑就先把主窗口、眼睛、小窗、四个泡藏起来
  → `wait_all(None)` → 上传任务 `upload_tasks.wait_all(None)`（2026-09-27 #13b，紧跟明言大脑那一步；上传不可
  中途打断；60 秒超时只管单次读写停下来多久，整批要等多久看份数、大小与网速，没有总上限）→ 核对页的两种工人 `stop_workers()`（页面的子 QThread，
  自动走 AI 之后一趟几十秒是常态）→ 整理页、设置页的 `stop_workers()` → 对话、补传线程（2026-10-04 起都等到停，
  原先各等 3 秒就放手，进程退出时析构还在跑的线程就是 0xC0000409）→ `stop_child_threads` 兜底 → 眼睛 dispose。
  `main.py` 在 `app.exec()` 之后把明言大脑与上传两份 `wait_all(None)` 各再等一次、再兜一次 `stop_child_threads`。
  整理页转换、明言AI 回答、CAD 测试在跑时 × 也先问一句（`_work_quit_notes`）。
  2026-10-15 用户「检查所有页面上的提醒文字，全删」：退出确认只留问题 + 在跑的 / 没保存的是什么（「整理页还在转换。」
  「客户「甲」的改动还没保存。」），「退出会先请它停下、窗口先收起来」「退出就丢了」那半句一律删了；问不问、等不等照旧。
- **上传进度交给底栏**（2026-09-27 #13b）：每一页都注入 `progress_sink = 底栏.set_progress` 与
  `progress_done = _clear_progress_if_idle`（还有别的上传在跑就不清——一枚圈是共用的，先完的那份
  不许把后完那份的圈灭掉），页面把导入 / 上传交给 `activity/upload_tasks.run_import`，
  线程上的进度信号排队送到底栏那枚环形进度上；页面自己不画进度。
- **页面进出单独窗口也算进门 / 离开**：`open_in_window` 把一页从别页拎出来（它不是栈的当前页）时补一次
  `on_enter(None)`；`_return_page` 放回栈里、它不是当前页时补一次 `on_leave()`（客户、会话记录两页的
  「本页露着」全靠这两个钩子）。
- **切栈只有 `_switch_stack` 一处**：`_go` 与 `go_back` 都走它（2026-09-24 对抗式复核 #13，
  go_back 原先自己抄了一份，漏了还浮层、降对话摆位那两步）。
- **小眼睛浮在桌面上**（2026-09-25 P7）：眼睛、四个泡、小窗是没有父控件的顶层窗，主窗口最小化了
  它们还在；逻辑全在 `activity/eye_controller.py`，这里只留 `_eye / _bubbles / _dock / _eye_ctl`
  与七个一行转调。主窗口的显示 / 最小化 / 还原经 `showEvent`、`changeEvent` 告诉它；`_go` 先经它
  把最小化着的主窗口拉回来；关窗最后一步 `_eye_ctl.dispose()`（在等完工作线程之后）。
  **眼睛不说话**（2026-09-25 用户拍板）：切页不再冒引导气泡，原先的 `_maybe_guide` 删了。
"""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPoint, QThread, QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from activity.about_activity import AboutActivity
from activity.chat_activity import ChatActivity
from activity.check_activity import CheckActivity
from activity.customers_activity import CustomersActivity
from activity.deliver_activity import DeliverActivity
from activity.dict_activity import DictActivity
from activity.excel_activity import ExcelActivity
from activity.form_activity import FormActivity
from activity.format_activity import FormatActivity
from activity.home_activity import HomeActivity
from activity.meetings_activity import MeetingsActivity
from activity.orders_activity import OrdersActivity
from activity.audit_activity import AuditActivity
from activity.pricing_activity import PricingActivity
from activity.settings_activity import SettingsActivity
from activity.split_controller import SplitController
from activity.todos_activity import TodosActivity
from activity.access_activity import AccessActivity
from activity.outsource_activity import OutsourceActivity
from activity.shop_activity import ShopActivity
from bll import errtext
from bll.version import AI_NAME, APP_NAME, APP_TITLE
from bll.widgets.theme import T
from ui.widgets.back_fab import BackFab, GeometryWatch, ObstacleWatch
from ui.widgets.content_header import ContentHeader
from ui.widgets.footer_bar import FooterBar
from ui.widgets.sidebar import TIMING_DEFAULT as SIDEBAR_TIMING_DEFAULT
from ui.widgets.sidebar import Sidebar
from ui.widgets.window_chrome import FramelessChrome, TitleBar

#: 对话（右半边 AI 栏）的最小宽度。低于它消息列没法读。
_CHAT_MIN_W = 320
# 2026-09-16 从 560 提到 600：整理页（原格式页）收窄之后最小宽度是 586，给 560 会让三栏互相压住
# （用户报「开启 ai 对话框的时候，格式界面的 ui 有重叠」）。**不要再往上提**——1440 宽、
# 侧栏展开、AI 栏半屏时工作区正好剩 600 上下（tests/test_v041_layout.py 锁五五分）。
_WORK_MIN_W = 600
#: 面板之间那条缝（得到2 里内容与 AI 栏之间那条 8px 的外壳灰）
_PANEL_GAP = 8
#: 标题栏里页签那一截后面，至少留多宽一段拖窗的空白（窗口再窄，也总有一块按得住拖得动的地方；
#: 页签排先缩、先滚，这一段不让）
_TITLE_DRAG_MIN = 48
#: 打开 AI 栏时它占几成——**五五分**（v0.4.1 用户拍板，得到2 也是半屏）
_CHAT_PANEL_RATIO = 0.5
#: 侧栏鼠标展开 / 收起的三个时长（ui.yaml `sidebar:` 那一段，2026-09-27 起）。缺省与
#: `ui/widgets/sidebar.TIMING_DEFAULT` 是同一份：模板 `config/ui.example.yaml` 与代码缺省逐格相等，
#: `tests/test_p4_review_home_offscreen.py` 钉着。老文件里的 `collapsed` / `autofold_below` 两格
#: 从此没人读（收起键与窗口太窄自动收起都退休了），留在用户 ui.yaml 里也不碍事，不为它们升 ui_version
SIDEBAR_DEFAULT = dict(SIDEBAR_TIMING_DEFAULT)
#: 三个时长的上下限（毫秒）：读不成数退回缺省、越界夹进来——手改坏一格不许让侧栏永远弹不出来
SIDEBAR_INT_LIMITS = {"expand_delay_ms": (0, 2000), "collapse_delay_ms": (0, 5000),
                      "animation_ms": (0, 1000)}

#: 快速跳转里「页面」那一组：(key, 显示名, 别名, 在哪儿)。2026-10-26 挪进 `activity/nav_map.SWITCHER_PAGES`
#: （纯数据、零 Qt）：网页版服务端在 Linux 上没有 Qt、import 不了本模块，同一份名册不能抄两份。
from activity.nav_map import SWITCHER_PAGES as _SWITCHER_PAGES  # noqa: E402


def _chat_hidden_said() -> str:
    """岗位用不了明言AI 时那一句（2026-11-02，`bll/auth/features`）；用得了回空串。模块级、不挂在窗口上：
    `submit_to_ai` / `expand_to_ai` 这几条用例拿一个只有几个方法的假壳层调它们。"""
    from bll.auth import features

    return "" if features.page_allowed("chat") else features.hidden_said("chat")


def _notice_stages_unreadable(win, exc) -> None:
    """阶段状态读不出来（没登录 / 连不上）：在底栏说一句，不拦主流程。

    没登录时阶段角标会一直是空的、一个字不说（2026-09-15）——说一句（几秒后自动回到状态句），
    人知道角标为什么是空的。模块级函数而不是方法：`_refresh_stages` 有用例拿一个只带三个属性的
    假对象当 self 调它（`tests/test_db_gate_messages_offscreen.py`），只认 `_footer` 这一个名字。
    """
    footer = getattr(win, "_footer", None)
    if footer is not None:
        footer.notice(f"阶段状态读不出来：{exc}")


def _take_stage_seq(win) -> int:
    """阶段 / 底栏统计这一次读库的序号（越晚开始读的越大；W04：晚回来的旧结果按它扔掉）。

    模块级、按 getattr 取：`_refresh_stages` 有用例拿假对象当 self 调（见上一个函数）。
    """
    seq = int(getattr(win, "_stage_seq", 0) or 0) + 1
    try:
        win._stage_seq = seq                  # noqa: SLF001
    except AttributeError:
        pass
    return seq


#: 连不上库时底栏左边那句（`_say_db_unreachable` 写，连上了只清**这一句**）
_DB_DOWN_STATUS = "公司数据库未连接"


def _clear_db_down_status(win) -> None:
    """连上了：底栏左边若还挂着「公司数据库未连接」就清掉，**别的话一句不动**。

    原先连上就无条件 `set_status("")`；W04 之后统计改在后台算、晚到 0.7 秒～几秒，无条件清会把
    这段时间里别处写上去的结果（单独窗口打开没有、切页结果、眼睛的话）刚摆出来就抹掉
    （2026-10-04 W04 复核）。比的是底栏此刻的字，不另记标志：别处盖过那句之后它本来就不在了。
    """
    footer = getattr(win, "_footer", None)
    if footer is None:
        return
    if str(getattr(footer, "status_text", "") or "") == _DB_DOWN_STATUS:
        footer.set_status("")


def _thread_running(worker) -> bool:
    """这条 QThread 还在跑没有（已经被 Qt 释放的当没在跑）。"""
    try:
        return bool(worker is not None and worker.isRunning())
    except RuntimeError:
        return False


def _page_workers_running(page) -> bool:
    """这一页有没有还在跑的后台活（页面提供 `workers_running()` 才问）。"""
    ask = getattr(page, "workers_running", None)
    if not callable(ask):
        return False
    try:
        return bool(ask())
    except RuntimeError:
        return False


def child_threads_running(root) -> bool:
    """`root` 底下有没有还在跑的 QThread（与 `stop_child_threads` 等的是同一批）。"""
    from PySide6.QtCore import QThread

    try:
        threads = list(root.findChildren(QThread))
    except RuntimeError:
        return False
    return any(_thread_running(t) for t in threads)


def stop_child_threads(root) -> int:
    """`root` 底下还在跑的 QThread：请它停（有 `request_stop` 的先叫它），然后**等到停**。返回等了几条。

    2026-10-04 卡顿排查实锤的闪退：页面起的 QThread 以页面为父，进程退出时窗口析构、里面还在跑的线程
    跟着被析构就是 qFatal（0xC0000409，PySide6 与 Win7 的 PySide2 都复现过），而等它跑完就不会。
    `closeEvent` 在各页自己的 `stop_workers` 之后调一次兜底，`main._run_event_loop` 在事件循环停了之后
    再调一次（关窗之后排队送到的 done 里还可能起一条）。不设时限：上限由各自的超时兜着。
    """
    from PySide6.QtCore import QThread

    try:
        threads = list(root.findChildren(QThread))
    except RuntimeError:
        return 0
    waited = 0
    for t in threads:
        try:
            if not t.isRunning():
                continue
            stop = getattr(t, "request_stop", None)
            if callable(stop):
                stop()
            t.requestInterruption()
            t.quit()          # 跑着自己事件循环的线程（缺省 run()）不叫 quit 永远不会停；重写了 run() 的不受影响
        except RuntimeError:
            continue
    for t in threads:
        try:
            if t.isRunning():
                t.wait()
                waited += 1
        except RuntimeError:
            continue
    return waited


class _BlobSweepWorker(QThread):
    """把没上云的文件本体补传到 OSS。本线程不碰任何 Qt 控件（公司 worker 范式）。

    2026-11-08 知识库原件（`files.doc_kind = 'kb_original'`）另走一条：先 `originals.upload_missing`（只挑种子在这台机器上的、
    新的在前），再 `blobs.upload_pending`（它不碰 kb 行）。两边的数并成一份交给底栏——**没传成的只数这台机器该传却没传成的**：
    别的机器登记、种子不在本机的原件这里一份都不碰，底栏不为它们每半小时红一次。"""

    #: (成功份数, 没传成份数, 中文人话, 没跑成的原因)。第四格 2026-09-15 加：没登录时 db.connect()
    #: 抛 DbUnavailable，原先吞成 (0, 0, "")，底栏把它当「没有失败」把红清掉——其实是这一轮根本没跑。
    #: 「没有待传」与「跑不起来」必须分得开：前者 said 有话、第四格空；后者第四格有话。
    done = Signal(int, int, str, str)

    def run(self) -> None:  # noqa: D102
        try:
            from bll.store import blobs, db

            try:
                conn = db.connect()
            except OSError as exc:
                self.done.emit(0, 0, "", f"没能补传上云：{errtext.said(exc)}")
                return
            kb_ok = kb_bad = 0
            kb_said = ""
            try:
                # 知识库原件先传（只传种子在本机的；没有要传的回 (0, 0, "")，永不抛——这里再兜一道，别拦业务文件那一半）
                try:
                    from bll.knowledge import originals

                    kb_ok, kb_bad, kb_said = originals.upload_missing(conn, should_stop=self.isInterruptionRequested)
                except Exception as exc:  # noqa: BLE001
                    import sys

                    print(f"[main] 知识库原件补传出错: {exc!r}", file=sys.stderr, flush=True)
                # 退出程序时 closeEvent 会请它停：两份之间看一眼，别让人关完窗还等一整批传完
                ok, bad, said = blobs.upload_pending(conn, should_stop=self.isInterruptionRequested)
            finally:
                conn.close()
            if kb_ok or kb_bad:
                # 业务文件那边没事可做时只说原件那一句（「全都在云端了」接在「原件没传成」前面是自相矛盾）
                said = f"{said}　{kb_said}" if (ok or bad) else kb_said
            self.done.emit(int(ok) + int(kb_ok), int(bad) + int(kb_bad), said, "")
        except Exception as exc:  # noqa: BLE001 - 补传失败绝不该影响用起来
            import sys

            print(f"[main] 文件补传上云出错: {exc!r}", file=sys.stderr, flush=True)
            self.done.emit(0, 0, "", "")


class _WindowDragSurface(QObject):
    """侧栏顶上那一块（标志、「明言大脑」几个字、它们上下左右的留白）：按住拖得动整扇窗、双击最大化 / 还原。

    **不回 HTCAPTION**（调研 r3_survey_frameless 第 2 节）：侧栏靠 `underMouse()` 判「鼠标还在栏上」，
    那一块要是算成标题栏，Windows 就把它当非客户区、Qt 发一个 Leave，侧栏在光标底下自己收起来。
    所以这里走客户区那条路：左键按下记位置，挪够起拖距离就交给窗框 `start_move()`（系统自己的挪窗
    循环，贴靠照旧）；双击交给 `toggle_maximize()`。装在控件上的事件过滤器，不是应用级的。
    `watch(widget, zone=)`：`zone(widget, 本地点)` 回真才算这一块（侧栏本身只认搜索框以上那一截）。
    """

    def __init__(self, window: QWidget, chrome: FramelessChrome) -> None:
        super().__init__(window)
        self._chrome = chrome
        #: 按下那一刻的全局坐标（没按着为 None）
        self._press: QPoint | None = None
        self._zones: dict = {}

    def watch(self, widget: QWidget | None, zone=None) -> None:
        if widget is None:
            return
        self._zones[widget] = zone
        widget.installEventFilter(self)

    def armed(self) -> bool:
        return self._press is not None

    def _in_zone(self, obj, event) -> bool:
        if obj not in self._zones:
            return False
        zone = self._zones[obj]
        if zone is None:
            return True
        try:
            return bool(zone(obj, event.position().toPoint()))
        except Exception:  # noqa: BLE001 - 判不出来就当不在这一块（照常交给控件）
            return False

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt 的名字
        try:
            kind = event.type()
            if kind == QEvent.Type.MouseButtonDblClick:
                if event.button() == Qt.MouseButton.LeftButton and self._in_zone(obj, event):
                    self._press = None
                    self._chrome.toggle_maximize()
                    return True
                return False
            if kind == QEvent.Type.MouseButtonPress:
                if event.button() == Qt.MouseButton.LeftButton and self._in_zone(obj, event):
                    self._press = event.globalPosition().toPoint()
                    return True
                return False
            if self._press is None:
                return False
            if kind == QEvent.Type.MouseMove:
                try:
                    held = bool(event.buttons() & Qt.MouseButton.LeftButton)
                except TypeError:                # 两个绑定上按位与的写法不一样（同 tab_strip._left_held）
                    held = event.buttons() == Qt.MouseButton.LeftButton
                if not held:
                    self._press = None           # 松手没送到（系统的挪窗循环吃掉了）：收掉
                    return False
                moved = event.globalPosition().toPoint() - self._press
                if moved.manhattanLength() >= QApplication.startDragDistance():
                    self._press = None
                    self._chrome.start_move()
                return True
            if kind == QEvent.Type.MouseButtonRelease:
                self._press = None
                return True
        except Exception:  # noqa: BLE001 - 过滤器里抛了，那个控件的每个事件都跟着坏
            self._press = None
        return False


class MainWindow(QMainWindow):
    #: 测试时置 False：快速跳转那扇窗只建不弹（同各页的口径，模态会把离屏测试卡死）
    _exec_dialogs = True

    def __init__(self) -> None:
        super().__init__()
        #: 菜单「退出」已经问过了（closeEvent 看到它就不再问第二遍，C9 / C35）
        self._exit_confirmed = False
        # 新建主窗口 = 程序在跑：「正在退出」开关一律从关着开始（C32；正常那条路上只建一次，
        # 这一句只防同一进程里前面有人关过一扇主窗口）
        from activity import brain_tasks

        brain_tasks.end_quit()
        # 任务栏、Alt+Tab、缩略图上的名字——窗口里**不再画它**（2026-09-28 真无边框，见文件头）。
        # 只在这里设一次：显示之后再设，没开桌面合成时会把经典标题栏重画一遍（window_chrome 文件头）
        self.setWindowTitle(APP_TITLE)
        self.resize(T.px(1440), T.px(900))
        # 窗口下限：图标轨 + 工作区 600 + AI 栏 320 + 两条缝，再窄就两边都摆不下（分屏时另算，见 `_sync_min_width`）
        self._sync_min_width()

        central = QWidget()
        central.setObjectName("shellRoot")
        central.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---- 自绘标题栏 + 窗框（2026-09-28 第三轮第 2 条「真无边框」，见文件头） ----
        # 窗框在原生窗口建出来之前装上：构造时就给窗加 FramelessWindowHint（这时加不会闪），
        # 原生窗口一建（WinIdChange）就把 Windows 那几位样式补回来。三颗键缺省接到窗框的
        # 最小化 / 最大化-还原 / 关闭；关闭走 SC_CLOSE，进的是下面 closeEvent 同一道闸门。
        # 1px 窗边（Win10 / Win7 不最大化时）画在 #shellRoot 上
        self._title_bar = TitleBar()
        self._chrome = FramelessChrome(self, self._title_bar.caption, border_widget=central)

        # ---- 对话页（右半边 AI 栏 / 占满工作区的明言AI 页，同一个对象） ----
        self._chat = ChatActivity()
        self._chat.setMinimumWidth(_CHAT_MIN_W)
        # AI 发起的跳转要**同步拿回一句中文结果**回灌给模型——navigate 是无返回值的信号，
        # 所以另挂一个回调位（`navigate_handler`）。挂的是眼睛那一侧的 `navigate_for_ai`，
        # 要等下面建好眼睛之后才挂（它转调 `_go_keep_chat`：AI 开某一页时对话留在右边，不跟着收掉；
        # 对话正开在眼睛的小窗里时，AI 要开明言AI 就留在小窗里）。
        self._chat.collapse_requested.connect(self._on_chat_collapse)
        # 明言AI 改了价目表（2026-12-06「价目表维护」）：报价页那一边跟着重读 / 重算
        self._chat.prices_changed.connect(self._on_ai_prices_changed)
        self._chat.open_full_requested.connect(self._on_chat_open_full)
        # 对话页外面套一个空壳（2026-09-23）：眼睛那个小浮层要把对话页整页借走，借的是壳里那一页
        self._chat_holder = QFrame()
        self._chat_holder.setObjectName("chatCell")
        self._chat_holder.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        chat_holder_col = QVBoxLayout(self._chat_holder)
        chat_holder_col.setContentsMargins(0, 0, 0, 0)
        chat_holder_col.addWidget(self._chat)

        # ---- 页面表。"chat" 指向对话页（不在栈里），其余进栈 ----
        #: 被拎到单独窗口里的页面（2026-09-16 双开窗口）：key → PageWindow
        self._windows: dict = {}
        self._pages: dict[str, QWidget] = {
            "chat": self._chat,
            "home": HomeActivity(),
            # 待办（2026-10-12 用户「在侧边栏里面专门有一个地方可以管理待办事项」）：数据是壳层那份 TodoFeed
            "todos": TodosActivity(),
            "orders": OrdersActivity(),
            # AI审单（2026-11-08 用户「AI审单没有一个单独的界面，也没有在侧边栏里显而易见」）：紧跟资源；文件夹那一份与资源页同一个模型
            "audit": AuditActivity(),
            "format": FormatActivity(),
            "check": CheckActivity(),
            "pricing": PricingActivity(),
            "deliver": DeliverActivity(),
            "excel": ExcelActivity(),
            "form": FormActivity(),
            "dict": DictActivity(),
            "settings": SettingsActivity(),
            "about": AboutActivity(),
            # 客户与拜访（2026-09-25 P8a）：数据在明言大脑手机版服务器上，建页不联网——
            # 进页那一刻才在后台线程里去取（activity/brain_tasks.py）
            "customers": CustomersActivity(),
            "meetings": MeetingsActivity(),
            # 权限管理（2026-11-01）：只给本厂管理员，侧栏那一项按身份开（`_sync_admin_items`）；建页不联网不连库
            "access": AccessActivity(),
            # 外协管理（2026-11-02 外协，claude-54）：只给有「外发给外协」的人，侧栏那一项按能力开（`_sync_admin_items`）
            "outsource": OutsourceActivity(),
            # 车间（2026-12-02 车间草稿本）：建页不连库；同步 / 读任务单 / 重新对图交给 `shop_board()` 那一份（下面注入）
            "shop": ShopActivity(),
        }
        #: 启动落在哪一页（照得到1：首页；岗位用不了首页的落在他能用的第一页——2026-11-02 按岗位管功能，
        #: `bll/auth/features.first_page`，身份一变 `_sync_feature_items` 重算）
        self._start_page = self._pick_start_page()
        #: 顶栏那排页签的名单（一页一签，按第一次切到的先后；见文件头）。"chat" 永远不在里面
        self._open_tabs: list[str] = [self._start_page]

        # ---- 左侧边栏 ----
        # 2026-09-27 起侧栏**不进根布局**：布局里坐着一个 72px 宽的空位（`sidebarSeat`），内容列
        # 永远从空位右边开始；侧栏本身是 central 的子控件，由 `_place_sidebar` 摆在左上角、盖在最上面。
        # 鼠标挪进去展开成 220px 时它盖住内容列的左边一截，**内容列一个像素都不挪**——推着走的话
        # 每次悬停两张卡片网格与五五分的 AI 栏都要重排一遍（先例：对话页那颗浮出的「会话」按钮
        # 「是页面的子控件、不进布局」）
        self._sidebar_seat = QWidget()
        self._sidebar_seat.setObjectName("sidebarSeat")
        self._sidebar_seat.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._sidebar_seat.setFixedWidth(T.sider_width)
        root.addWidget(self._sidebar_seat)
        # 侧栏按「这个 key 有没有页」筛项，而侧栏上的 key 不一定是一页：2026-10-08 删掉「常用功能」之后 `kb` 只是
        # 落到 dict 页的别名（`ui_actions._OPEN_PAGE_ALIASES`），光给页表就把「知识库」整项筛掉——0.15.0 发出去才被
        # 用户看见（2026-10-11）。别名的目标页在，这一项就算有。
        from activity.nav_map import SIDEBAR_KEYS
        from activity.ui_actions import open_page_target

        nav_keys = list(self._pages) + [k for k in SIDEBAR_KEYS
                                        if k not in self._pages and open_page_target(k)[0] in self._pages]
        self._sidebar = Sidebar(pages=nav_keys, parent=central)
        self._sidebar.nav_requested.connect(self._on_nav)
        self._sidebar.window_requested.connect(self._on_window_requested)
        self._sidebar.search_requested.connect(self.open_switcher)
        self._sidebar.link_requested.connect(self._on_link)
        self._sidebar.account_requested.connect(self._on_account_action)
        # 头像菜单「后台运行」灰不灰（2026-11-23）：判据只在壳层这一份
        self._sidebar.background_allowed = lambda: not self.background_unavailable()
        self._sidebar.width_changed.connect(self._place_sidebar)
        self._sync_links()
        self._sync_admin_items()
        # 侧栏顶上标志那一块：按住拖窗、双击最大化 / 还原（走客户区，不算标题栏——见 `_WindowDragSurface`）
        self._drag_surface = _WindowDragSurface(self, self._chrome)
        self._drag_surface.watch(getattr(self._sidebar, "_logo", None))
        self._drag_surface.watch(getattr(self._sidebar, "_wordmark", None))
        self._drag_surface.watch(self._sidebar, self._above_sidebar_search)

        # ---- 内容列：自绘标题栏 + 正文（分栏 [工作区 | AI 栏] + 底部细状态条） ----
        # 标题栏是内容列的第一行（不横跨侧栏：侧栏照旧从窗口顶上盖到底，展开时盖住标题栏左边一截，
        # 同它盖住内容列左边一截是一回事）；它下面的正文右边留 8px 的缝（原先是内容列的右边距，
        # 挪到这一层：三颗窗口键要贴着窗口最右边，关闭键在最大化时就是右上角那一个像素）
        column = QWidget()
        column.setObjectName("contentColumn")
        col = QVBoxLayout(column)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        col.addWidget(self._title_bar)
        body = QWidget()
        body.setObjectName("contentBody")
        body_col = QVBoxLayout(body)
        body_col.setContentsMargins(0, 0, T.px(_PANEL_GAP), 0)
        body_col.setSpacing(0)
        #: 分屏时主窗口下限要按正文右边这条缝的真实宽度算（`_sync_min_width`）
        self._body_col = body_col

        self._split = QSplitter(Qt.Orientation.Horizontal)
        self._split.setChildrenCollapsible(False)
        self._split.setHandleWidth(T.px(_PANEL_GAP))

        self._work_cell = QFrame()
        self._work_cell.setObjectName("workCell")
        self._work_cell.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        work_col = QVBoxLayout(self._work_cell)
        work_col.setContentsMargins(0, 0, 0, 0)
        work_col.setSpacing(0)
        # 返回 / 页签 / 开窗 / 明言AI 那一条在标题栏里，不在卡片里（照得到1 与 Chrome：页签摆在标题栏那一行）。
        # 它只拿自己要的那么宽，后面接一段至少 `_TITLE_DRAG_MIN` 宽的拖窗空白，再往右是三颗窗口键
        self._content_header = ContentHeader()
        self._content_header.window_requested.connect(self._open_current_in_window)
        self._content_header.chat_toggled.connect(self._on_chat_toggled)
        self._content_header.tab_strip().activated.connect(self._on_tab_activated)
        self._content_header.tab_strip().close_requested.connect(self._on_tab_close)
        self._title_bar.add_left(self._content_header)
        self._title_bar.left_layout().addSpacing(T.px(_TITLE_DRAG_MIN))
        self._stack = QStackedWidget()
        self._stack.setMinimumWidth(_WORK_MIN_W)
        # 工作区里是一对 [主格 | 副格]（2026-09-28 第三轮第 1 条「拖页签左右分屏」）：主格永远是页面栈，
        # 副格没分屏时藏着——外层分栏仍是两格 [工作区 | AI 栏]。状态、拖、右键菜单全在 SplitController。
        # 拖的落点那一层建在正文（`body`）名下：明言AI 占满工作区时工作区藏着，工作区中间那一段
        # （开到单独的窗口）的窗口轮廓照样要摆得出来
        self._split_ctl = SplitController(self, self._stack, body)
        self._panes = self._split_ctl.panes
        self._side_pane = self._split_ctl.side_pane
        work_col.addWidget(self._panes, stretch=1)
        self._split_ctl.watch_strip(self._content_header.tab_strip(), "main")
        # 工作区底下原先那条阶段底栏（「下一步」「问 AI」、卡住的原因）2026-09-28 整条去掉（铁律 12）

        self._split.addWidget(self._work_cell)
        self._split.addWidget(self._chat_holder)
        self._split.setStretchFactor(0, 1)
        self._split.setStretchFactor(1, 0)
        body_col.addWidget(self._split, stretch=1)

        self._footer = FooterBar()
        self._footer.stats_clicked.connect(self._on_footer_stats_clicked)
        body_col.addWidget(self._footer)
        col.addWidget(body, stretch=1)
        # 返回圆钮（2026-10-12 用户「返回键需要做的大而显眼，且远离左侧边栏」）：浮在正文上，不进布局；
        # 摆在眼前那一格（工作区，或占满工作区的明言AI）的右下角，见 `_place_back_fab`
        self._body = body
        self._back_fab = BackFab(body)
        self._back_fab.clicked.connect(self._on_back)
        self._split.splitterMoved.connect(lambda *_a: self._place_back_fab())
        self._fab_watch = GeometryWatch((body, self._work_cell, self._chat_holder), self._place_back_fab, self)
        # 让开当前页右下角的键（2026-11-16「权限管理右下角的按键和返回键重叠了」）：那几颗键挪了 / 藏了、
        # 页里切了页签，排到下一轮再摆一次（布局是排队生效的，当场量到的是旧位置）
        self._fab_soon = QTimer(self)
        self._fab_soon.setSingleShot(True)
        self._fab_soon.setInterval(0)
        self._fab_soon.timeout.connect(self._place_back_fab)
        self._fab_obstacle_watch = ObstacleWatch(self._fab_soon.start, self)
        root.addWidget(column, stretch=1)

        for key, page in self._pages.items():
            if key != "chat":
                self._stack.addWidget(page)
            # 页面 → 壳层的反向通道（页面之间不互相持有引用）。**对话页自己发的跳转**（功能栏的链接、
            # 导入后那颗「打开合同表单」）走 `_go_keep_chat`：人正跟 AI 说着话，页面开在左边、对话
            # 留在右边——同 AI 发起的跳转（2026-09-24 对抗式复核 #14：原先走通用那条，在明言AI 页上
            # 点一下功能栏，对话整个收掉了；同一页里 apply_params 开表单却是留着的，自相矛盾）
            page.navigate.connect(self._on_chat_navigate if key == "chat"
                                  else self._on_page_navigate)
            # 「阶段变了」一律走后台那一趟（2026-10-04 卡顿与瘦身 W04：原先每次都在界面线程上连库，
            # 写一次库窗口僵近 1 秒）；`_on_stage_changed` 留着给用例与自检同步调
            page.stage_changed.connect(self._request_stage_refresh)
            # 壳层 → 页面：「当前单」由资源页决定，其他页经壳层问它
            if hasattr(page, "context_provider"):
                page.context_provider = self.order_context
            # 壳层 → 对话页：每一轮拼一段环境快照给模型（`bll/agent/env`，2026-11-08）
            if hasattr(page, "env_snapshot"):
                page.env_provider = self.agent_env
            # 页面 → 壳层：程序拼的待办提议（`bll/agent/proposals`，2026-11-08）记成待办
            if hasattr(page, "proposals_ready"):
                page.proposals_ready.connect(self._on_proposals)
            # 壳层 → 页面：上传进度画在底栏那枚环上（2026-09-27 #13b，见文件头）。每一页都给，
            # 页面用 `getattr(self, "progress_sink", None)` 取——单独建页面的用例里没有壳层
            page.progress_sink = self._footer.set_progress
            page.progress_done = self._clear_progress_if_idle
            # 表格右键的「问 AI」（用户反馈第 7 条）：填进输入框，不自动发送
            page.ask_ai.connect(self._ask_ai)
            # 壳层 → 资源页 / 整理页：文件右键「发送到 ▸ 明言AI」（2026-12-07 第 9 条）交给右半边的对话
            if hasattr(page, "ai_files_handler"):
                page.ai_files_handler = self.give_files_to_ai
            # 壳层 → 知识库页：「引导录入」在明言AI 里开一个「知识库引导」对话（2026-11-22）
            if hasattr(page, "guide_starter"):
                page.guide_starter = self.start_kb_guide
            # 壳层 → 知识库页：「AI 维护」在右半边明言AI 里开一个「知识库维护」对话（2026-11-24）
            if hasattr(page, "maintain_starter"):
                page.maintain_starter = self.start_kb_maintain
            # 壳层 → 报价页：「价目表」那一段的「AI 维护」在右半边明言AI 里开一个「价目表维护」对话（2026-12-06）
            if hasattr(page, "price_maintain_starter"):
                page.price_maintain_starter = self.start_price_maintain
            # 壳层 → 车间页：同步调度那一份（2026-12-02，`shop_board()` 第一次用到才建——车间页进门那一刻）
            if hasattr(page, "shop_board_provider"):
                page.shop_board_provider = self.shop_board
            # 页面里面那一层变了（进文件夹 / 开编辑区 / 回列表）：「返回」键亮不亮跟着重算（2026-09-25）
            page.back_state_changed.connect(self._sync_chrome_state)

        home = self._pages.get("home")
        if home is not None:
            home.navigate_handler = self._go
            home.ai_submitter = self.submit_to_ai
            home.ai_expander = self.expand_to_ai
            home.available_pages = tuple(self._pages)
            home.rebuild_actions()
            # 首页下面那一块是资源页的订单文件夹（2026-09-24 改版第六步）：同一个模型、同一个选中，
            # 当前单只有资源页一个主人。**只接线、不列**——建窗口不碰库（资源页 refresh 会补 LS 号），
            # 列是进首页那一刻由首页的 on_enter 发起的
            feed_of = getattr(self._pages.get("orders"), "folder_feed", None)
            if callable(feed_of) and hasattr(home, "bind_folder_feed"):
                home.bind_folder_feed(feed_of())
        # 「AI审单」那一页的「云文件夹」也接资源页那一份（同首页：只接线、不列），放进云文件夹之后交给资源页那一份收件箱重算
        audit = self._pages.get("audit")
        orders_page = self._pages.get("orders")
        if audit is not None and orders_page is not None:
            feed_of = getattr(orders_page, "folder_feed", None)
            if callable(feed_of):
                audit.bind_folder_feed(feed_of())
            board = getattr(orders_page, "inbox_board", None)          # 资源页那一份收件箱（property）
            if board is not None:
                audit.inbox_board = board() if callable(board) and not hasattr(board, "recheck") else board
            counts_of = getattr(orders_page, "inbox_group_counts", None)
            if callable(counts_of):
                audit.counts_source = counts_of                        # 各组几单照筛之前的全部订单数
        # 待办（2026-09-27 第二轮 S5 #5；2026-10-12 起两源、有侧栏「待办」页与到点提醒）：`TodoFeed` 归壳层养着，
        # 首页那一条、待办页、到点提醒（`_todo_reminder`，只在真正启动那条路上 `start_todo_reminders` 才起）共用一份。
        # 会后待办按 `todos.refresh_minutes` 节流、换账号（`on_identity_changed`）真换了才重取。建窗口不连库、不碰网
        # ——绑上那一下只读一次本机 `<data_root>/todos.json`（自检 / 截图把它指到沙盒）
        todo_pages = [pg for pg in (self._pages.get("home"), self._pages.get("todos"))
                      if pg is not None and hasattr(pg, "bind_todo_feed")]
        if todo_pages:
            from activity.todo_feed import TodoFeed
            from activity.todo_reminder import ReminderScheduler

            self._todo_feed = TodoFeed(self)
            for pg in todo_pages:
                pg.bind_todo_feed(self._todo_feed)
            self._todo_feed.changed.connect(self._sync_todo_badge)
            # 明言AI 改了待办（todo_add / todo_update / todo_delete，2026-10-14）：这一份内存里的作废重读
            chat = self._pages.get("chat")
            if chat is not None and hasattr(chat, "todos_changed"):
                chat.todos_changed.connect(self._todo_feed.reload_manual)
            self._todo_reminder = ReminderScheduler(self, self._todo_feed)
            self._sync_todo_badge()

        # 跳转历史（供「返回」用；上限防无限增长）
        self._history: list[tuple[str, dict | None]] = []
        from PySide6.QtGui import QKeySequence, QShortcut

        # 「返回」的快捷键 Alt+左（与浏览器一致；按钮在内容区顶上那条细栏上，两者都走 _on_back）
        self._back_shortcut = QShortcut(QKeySequence("Alt+Left"), self)
        self._back_shortcut.activated.connect(self._on_back)
        # 快速跳转（得到侧栏那个搜索框写着「Ctrl K」）
        self._switch_shortcut = QShortcut(QKeySequence("Ctrl+K"), self)
        self._switch_shortcut.activated.connect(self.open_switcher)
        # 页签的三个快捷键（浏览器的那三个）：Ctrl+Tab / Ctrl+Shift+Tab 轮着切、Ctrl+W 关当前那一签。
        # 往回那条登记 "Ctrl+Shift+Tab"，**别写成 Backtab**：真键盘上的 Shift+Tab 到 Qt 手里是
        # Key_Backtab，但 Windows 的按键表（QWindowsKeyMapper.possibleKeys）给快捷键匹配的候选是
        # Tab + 修饰键，QShortcutMap 匹配不上 Backtab 时也只会再拿 Shift+Tab 试一遍——
        # 登记成 "Ctrl+Shift+Backtab" 的快捷键从真键盘上永远敲不出来（2026-09-27 复核逮到的）
        self._tab_next_shortcut = QShortcut(QKeySequence("Ctrl+Tab"), self)
        self._tab_next_shortcut.activated.connect(self._cycle_tab_forward)
        self._tab_prev_shortcut = QShortcut(QKeySequence("Ctrl+Shift+Tab"), self)
        self._tab_prev_shortcut.activated.connect(self._cycle_tab_backward)
        self._tab_close_shortcut = QShortcut(QKeySequence("Ctrl+W"), self)
        self._tab_close_shortcut.activated.connect(self._close_current_tab)
        # Ctrl+V 收文件（2026-10-13 用户「现在所有的功能界面里面不能直接黏贴在资源页里复制的文件」）：
        # 剪贴板上有文件时才接，交给眼前那一页的 paste_files（口径在 ui/widgets/paste_files）
        from ui.widgets.paste_files import PasteFiles

        self._paste_files = PasteFiles(self, self._paste_target)
        #: 快速跳转关窗时还没回来的查询线程（收养到这里，关窗口时等它们）
        self._adopted_workers: list = []

        # 眼睛助手、它头上的四个泡、泡点开的小窗口（2026-09-25 P7「小眼睛上桌面」）：三样都是
        # **没有父控件的顶层窗**，浮在桌面最上层，主窗口最小化了还在（像豆包悬浮球）。原先那句
        # 「中央控件的无布局子控件，靠 raise_() 浮在最上层」作废。它们的逻辑全在 EyeController，
        # 这里只留四个名字与几个一行转调（测试、设置页、自检、外壳按这几个名字找）。
        from activity.eye_controller import EyeController

        #: 对话页被小窗整页借走之前，它摆在哪儿（closed / panel / page；还回去时照原样摆回来）
        self._chat_docked_mode: str | None = None
        self._eye_ctl = EyeController(self)
        self._eye = self._eye_ctl.eye
        self._bubbles = self._eye_ctl.bubbles
        self._dock = self._eye_ctl.dock
        # 新手引导（2026-10-11）：什么时候冒、指着谁全在 TourController，这里只留一行转调
        from activity.tour_controller import TourController

        self._tour_ctl = TourController(self)
        # 订单助手（2026-12-09）：进订单文件夹时明言AI 自动出来查缺补漏 → 出合同 → 已制合同 → 录进 ERP。
        # 什么时候开、卡上摆什么、点了做什么全在 OrderAssistController，这里只留一行
        from activity.order_assist_controller import OrderAssistController

        self._assist_ctl = OrderAssistController(self)
        # 审单详情里人定的那几项跟着整理页走（2026-12-12）：资源页那一单的收件结论变了（人刚在页签上定了冲突里的哪一个），
        # 整理页露着、当前单正是它时重取一遍收件箱那一段与「审单详情里人定的」那一段（`FormatActivity.on_inbox_changed`）
        orders_page, format_page = self._pages.get("orders"), self._pages.get("format")
        if (orders_page is not None and format_page is not None
                and hasattr(orders_page, "folder_state_changed") and hasattr(format_page, "on_inbox_changed")):
            orders_page.folder_state_changed.connect(format_page.on_inbox_changed)
        # 应用内自动更新（2026-10-11）：查、问、下载、装全在 UpdateController；装的命令留在 `_pending_update` 上，
        # 由 main._run_event_loop 在循环停了、线程都等完之后取走去起安装器（`take_pending_update`）
        from activity.update_controller import UpdateController

        self._update_ctl = UpdateController(self)
        self._pending_update = None
        # 更新键左边那颗「公告」（2026-12-07 用户：每一次发版都在标题栏右上角发布更新公告）：一直摆着，
        # 这一版的公告这个人没看过就挂红点（`bll/release_notes.py`）。先放它、再放更新键：后放的离窗口键近
        from ui.widgets.notice_button import NoticeButton

        self._notice_btn = NoticeButton()
        self._notice_btn.clicked.connect(lambda: self.show_release_notes())
        self._title_bar.add_right(self._notice_btn)
        self._sync_notice()
        # 标题栏右边、三颗窗口键左边那颗「更新到 X」（2026-11-26）：有新版本就一直摆着，没有就藏着
        self._title_bar.add_right(self._update_ctl.button)
        # 必须在眼睛建好之后挂（见上面对话页那一段）
        self._chat.navigate_handler = self._eye_ctl.navigate_for_ai
        # 对话页的忙闲告诉眼睛：注入，不让对话页 `self.window()` 去找——它被小窗借走时 window() 是小窗
        self._chat.eye_state_handler = self.set_eye_state
        settings = self._pages.get("settings")
        if settings is not None:
            # 设置页改了眼睛的开关 / 吸附角：注入回调，不靠 `self.window()`——设置页可能开在单独窗口里
            settings.eye_reload_handler = self._load_eye_position
            # 改字号 / 登录之后要通知的那几处也一样注入（P7 复核：设置页拎到单独窗口里时 window() 找不到它们）
            settings.shell_hooks = {"refresh_theme": self.refresh_theme,
                                    "refresh_identity": self.refresh_identity,
                                    "refresh_footer_stats": self.refresh_footer_stats,
                                    "restart_tour": self._tour_ctl.restart,
                                    # 「更换存储位置」（2026-11-19）：先过退出那道闸门，拷完关程序重新打开
                                    "ask_to_exit": self._ask_to_exit,
                                    "close_for_relaunch": self.close_for_relaunch}

        self._load_eye_position()
        self._load_sidebar_timing()
        self._place_sidebar()
        # 按岗位开门关门（2026-11-02）：侧栏项、标题栏「明言AI」键、启动页。建窗口这一下只摆不切（不碰任何一页）
        self._sync_feature_items(initial=True)

        # 启动态：首页，AI 栏收着（照得到1）。**不在这里 on_enter、也不在这里算阶段**——建窗口不碰库，
        # 首页的数据与第一次阶段角标都由 main.py 在 show() 之后 `_go(_start_page)` 那一拍发起
        # （2026-09-25 切页卡顿那一轮：原先这里 `_refresh_stages()` 一建窗口就连一次库）
        self._stack.setCurrentWidget(self._pages[self._start_page])
        self._apply_cells(work=self.width(), chat=None)

        #: 补传上云的工作线程（由 `main.py` 在真正启动那条路上择时发起，见 start_blob_sweep）
        self._sweep_worker: _BlobSweepWorker | None = None
        #: 周期补传的计时器（第一轮扫过之后才装，见 _arm_sweep_timer）
        self._sweep_timer = None

    # ------------------------------------------------------------ 分栏（工作区 | AI 栏）

    def is_workspace_open(self) -> bool:
        return not self._work_cell.isHidden()

    def is_chat_open(self) -> bool:
        """AI 栏（或占满工作区的明言AI 页）开着没有。**判 isHidden 不判宽度**（见文件头）。"""
        return not self._chat_holder.isHidden()

    def is_chat_page(self) -> bool:
        """明言AI 占满了工作区（侧栏点「明言AI」的样子）。"""
        return self.is_chat_open() and not self.is_workspace_open()

    def chat_mode(self) -> str:
        """对话页现在在哪儿：dock（被眼睛的小浮层借走）/ page / panel / closed。"""
        dock = getattr(self, "_dock", None)
        if dock is not None and dock.current_key() == "chat":
            return "dock"
        if self.is_chat_page():
            return "page"
        return "panel" if self.is_chat_open() else "closed"

    def chat_width(self) -> int:
        return 0 if self._chat_holder.isHidden() else self._split.sizes()[1]

    def _sync_min_width(self) -> None:
        """主窗口下限。没分屏 = 图标轨 + 工作区 600 + AI 栏 320 + 两条缝（按字号放大）。

        分屏开着 = **正好是 `SplitController.can_put` 放行的那个宽**：图标轨 + 两格（`need()`：两格的下限 +
        中间那道分隔条）+ 正文右边那条缝 + 窗边；AI 栏同时开着再加 AI 栏的下限与它那道分隔条。
        两边必须是同一组数（2026-09-28 复核）：原先这里按字号放大、`can_put` 看的是两格没放大的 600，
        字号「大」（1.15）时 1366 宽的窗口放行了分屏、下限却跳到 1491，窗口被撑出屏幕、右上角的关闭键
        够不着；字号「小」（0.9）时反过来，缩到下限两格只剩 544，又是 2026-09-16 那次互相压住。
        放不下两格时 Qt 会悄悄违反每格的下限（见 split_controller 文件头），所以这道下限不能少。
        取不到比没分屏时的下限小（字号很大时没分屏那一档本来就更宽）。

        取消分屏就放回去。建窗口、分屏开关、AI 栏开关（`_apply_cells`）、换字号时各调一次。"""
        base = T.sider_width + T.px(_WORK_MIN_W + _CHAT_MIN_W + 2 * _PANEL_GAP)
        ctl = getattr(self, "_split_ctl", None)
        if ctl is None or not ctl.is_split():
            self.setMinimumWidth(base)
            return
        body = getattr(self, "_body_col", None)
        body_gap = body.contentsMargins().right() if body is not None else T.px(_PANEL_GAP)
        # Win10 / Win7 不最大化时窗框给 central 加的那 1px 窗边（window_chrome），两边各一
        central = self.centralWidget()
        frame = 0
        if central is not None:
            m = central.contentsMargins()
            frame = m.left() + m.right()
        want = T.sider_width + frame + body_gap + ctl.cell_frame() + ctl.need()
        if self.is_chat_open() and self.is_workspace_open():
            # AI 栏开着还留着分屏（窗口够宽，`fit_work` 放过了）：再加 AI 栏的下限与它那道分隔条——
            # 不加的话把窗口缩到下限，两格又被挤到 600 以下。AI 栏外面那层 `chatCell` 同 `workCell` 有 1px 边，
            # 一样要算（2026-09-28 晚：不算就两格各 599）
            holder = self._chat_holder
            holder.ensurePolished()
            hm = holder.contentsMargins()
            want += self._chat.minimumWidth() + hm.left() + hm.right() + self._split.handleWidth()
        self.setMinimumWidth(max(base, want))

    # ------------------------------------------------------------ 分屏（工作区里的 [主格 | 副格]）
    #
    # 2026-09-28 第三轮第 1 条（用户：「虽然有了标签页，但是没法拖拽标签页进行左右分页或者客户端多开」）。
    # 状态与动作全在 `activity/split_controller.py`，这里只留一行转调——测试、自检、眼睛按这几个名字找。
    # 「拖到哪儿算什么」「在那儿松手」两个转调只有用例在调，2026-10-06 删了（用例经 `tests/probes_shell.py`
    # 直接问 `_split_ctl`）；同一天删的还有 `work_width` / `open_tabs` 两个只给用例看的取值。

    def is_split(self) -> bool:
        return self._split_ctl.is_split()

    def split_page_key(self) -> str:
        """副格里是哪一页（没分屏给空串）。"""
        return self._split_ctl.split_key()

    def split_side(self) -> str:
        """副格在哪一边（left / right；没分屏给空串）。"""
        return self._split_ctl.split_side()

    def active_page_key(self) -> str:
        """人此刻在用的那一页：分屏时是活动的那一格（焦点在哪格、点了哪格的签），否则同 `current_page_key`。"""
        ctl = getattr(self, "_split_ctl", None)
        return ctl.active_key() if ctl is not None else self.current_page_key()

    def _paste_target(self):
        """Ctrl+V 收文件交给谁：焦点落在哪一页里就是哪一页（右边 AI 栏里就是明言AI），
        否则是此刻在用的那一页（`active_page_key`）。"""
        from PySide6.QtWidgets import QApplication

        from activity._base import PageActivity

        widget = QApplication.focusWidget()
        while widget is not None:
            if isinstance(widget, PageActivity) and widget.window() is self:
                return widget
            widget = widget.parentWidget()
        return self._pages.get(self.active_page_key())

    def visible_page_keys(self) -> list:
        """此刻摆在工作区里的一两页（从左到右）；明言AI 占满工作区时是空的。"""
        ctl = getattr(self, "_split_ctl", None)
        if ctl is not None:
            return ctl.visible_keys()
        key = self.current_page_key()
        return [key] if key and self.is_workspace_open() else []

    def _off_stack(self, key: str) -> bool:
        """这一页不在页面栈里（开在单独窗口、或者在副格）：切栈、返回、落邻居都跳过它。"""
        ctl = getattr(self, "_split_ctl", None)
        if ctl is not None:
            return ctl.off_stack(key)
        return key in self._windows

    def split_with(self, key: str, side: str) -> bool:
        """把 `key` 那一页摆进工作区的 `side`（left / right）那一半。放不下回 False。"""
        return self._split_ctl.put(key, side)

    def unsplit(self, keep: str = "active") -> bool:
        """取消分屏（`keep` = primary / split / active：留哪一格在眼前）。"""
        return self._split_ctl.unsplit(keep)

    def redock(self, key: str, side: str | None = None, index: int | None = None) -> bool:
        """把开在单独窗口里的那一页收回主窗口（`side` 给了摆进那一半，没给回主格当前）。"""
        return self._split_ctl.redock(key, side, index)

    def show_tab_menu(self, key: str = "home", pos=None) -> None:
        """页签右键菜单（在左边分屏 / 在右边分屏 / 取消分屏 / 开到单独的窗口 / 关掉这个页签）。
        自检与 Win7 排查从这里真 exec（`main.selftest_menu_targets`）。"""
        self._split_ctl.show_tab_menu(key, pos)

    def _active_page(self):
        """活动那一格里的页面控件。"""
        return self._pages.get(self.active_page_key())

    def _split_total(self) -> int:
        """两格能分的总宽。只露着一格时那条缝（handle）是藏着的、`sizes()` 里含着它那 8px：
        两格一起露出来它就占回去，所以要先刨掉——不刨的话五五分会差 8px（Qt 把凑不够的都从
        stretch 那一格里扣，2026-09-27 内容列变宽之后正好撞出 672 / 680）。"""
        total = sum(self._split.sizes())
        if total <= 0:
            # 内容列从侧栏的空位（图标轨那 72px）右边开始；侧栏展开时是盖上来的，不占这一份
            total = max(self._split.width(),
                        self.width() - T.sider_width - T.px(_PANEL_GAP) * 2, 1)
        if self._work_cell.isHidden() != self._chat_holder.isHidden():
            total -= self._split.handleWidth()
        return max(total, 1)

    def _apply_cells(self, *, work: int | None, chat: int | None) -> None:
        """摆两格：None = 藏起来。**先 show 再 setSizes**（藏着的格子 setSizes 白写）。

        工作区里分着屏、要摆的宽又放不下两格（打开 AI 栏五五分）：**先取消分屏**，留下人此刻在用的
        那一格（`SplitController.fit_work`，不自动恢复）——不取消的话 Qt 会悄悄把两格挤到下限以下
        （调研实测 512 / 506），五五分也跟着歪成 [1032, 320]。"""
        ctl = getattr(self, "_split_ctl", None)
        if ctl is not None:
            ctl.fit_work(work)
        self._work_cell.setVisible(work is not None)
        self._chat_holder.setVisible(chat is not None)
        self._split.setSizes([max(0, int(work or 0)), max(0, int(chat or 0))])
        # AI 栏开关改了分屏时要的宽（宽窗口上开 AI 栏分屏留着，下限得把 AI 栏算进去）
        self._sync_min_width()
        self._sync_chrome_state()

    def open_ai_panel(self, *, focus: bool = True) -> str:
        """在右边半屏打开明言AI（得到2 那样）。已经开着就只把光标放进去。岗位用不了明言AI 的不开、只回那一句。"""
        why = _chat_hidden_said()
        if why:
            return why
        self._return_dock_for("chat")
        if not (self.is_chat_open() and self.is_workspace_open()):
            total = self._split_total()
            half = int(total * _CHAT_PANEL_RATIO)
            self._apply_cells(work=total - half, chat=half)
        if focus:
            self._focus_chat()
        self._tour_ctl.on_page_shown("chat")
        return f"已在右边打开{AI_NAME}"

    def hide_ai_panel(self) -> None:
        """收起右边的 AI 栏（面板头的收起键、内容区顶上的开关都走这里）。"""
        if self.is_chat_page():
            self.show_workspace()
            return
        self._apply_cells(work=self._split_total(), chat=None)

    def show_chat_page(self, *, focus: bool = True) -> None:
        """明言AI 占满工作区（侧栏点「明言AI」）。岗位用不了明言AI 的什么都不动（2026-11-02）。"""
        if _chat_hidden_said():
            return
        self._return_dock_for("chat")
        self._apply_cells(work=None, chat=self._split_total())
        if focus:
            self._focus_chat()

    def show_workspace(self) -> None:
        """把工作区露出来。已经开着就不动；从明言AI 页离开时 AI 栏一并收起。"""
        if self.is_workspace_open():
            return
        self._apply_cells(work=self._split_total(), chat=None)

    def toggle_chat(self) -> bool:
        """开 / 收 AI 栏。返回开合之后「开着没有」。岗位用不了明言AI 的（2026-11-02）只收不开。"""
        if _chat_hidden_said():
            if self.is_chat_page() or self.is_chat_open():
                self.hide_ai_panel()
            return False
        if self._dock.current_key() == "chat":
            # 对话正浮在小页面里：**把它还回来就是展开**（照常往下走会立刻再收一次）
            self._return_dock_for("chat")
            self.open_ai_panel(focus=False)
            return True
        if self.is_chat_page():
            self.show_workspace()
            return False
        if self.is_chat_open():
            self.hide_ai_panel()
            return False
        self.open_ai_panel(focus=True)
        return True

    def _on_chat_toggled(self) -> None:
        self.toggle_chat()

    def _focus_chat(self) -> None:
        put = getattr(self._chat, "focus_input", None)
        if callable(put):
            put()
        else:
            self._chat.setFocus()

    def _sync_chrome_state(self) -> None:
        """分栏变了之后：对话页的面板头、内容区的开关、侧栏的高亮跟着对上。"""
        if self.chat_mode() != "dock":
            self._chat.set_host_mode("page" if self.is_chat_page() else "panel")
        # 2026-09-28 起这一条在标题栏里、明言AI 占满工作区时也看得见：那时明言AI 是开着的，
        # 开关要按着（点它 = 收起、回到底下那一页），不然一颗显示「没开」的键按下去反而把明言AI 收掉
        self._content_header.set_chat_open(self.is_chat_open())
        # 订单助手（2026-12-09）：AI 栏开了就灭红点、该问推荐就问
        assist = getattr(self, "_assist_ctl", None)
        if assist is not None:
            assist.on_chat_visibility()
        # 明言AI 页占满时「返回」= 把底下那一页露出来（go_back 的第一条），没有历史也回得去；
        # 当前页有里面那一层可回（文件夹里、编辑区里、详情里）时也亮——那一下由页面自己接（`_on_back`）
        # 分屏时副格是活动格：历史只管主格（`_on_back`），这时候亮不亮只看副格那一页自己有没有里面那一层
        ctl = getattr(self, "_split_ctl", None)
        history_counts = not (ctl is not None and ctl.split_active())
        fab = getattr(self, "_back_fab", None)
        if fab is not None:
            # 判据与原先标题栏那颗键灰不灰一字不差；没得回就藏起来（一颗灰着的大圆钮只会挡东西）
            fab.set_available(
                ((bool(self._history) and history_counts) or self.is_chat_page() or self._page_handles_back())
                if hasattr(self, "_history") else False)
            self._place_back_fab()
            soon = getattr(self, "_fab_soon", None)
            if soon is not None:
                soon.start()                    # 刚换上来的那一页布局排队生效：下一轮按它真正的位置再让一次键
        # 分屏时「开窗」、侧栏高亮、Ctrl+W 都跟着活动的那一格（`active_page_key`），没分屏时就是栈当前那一页
        key = self.active_page_key()
        # 明言AI 占满工作区时眼前这一页是明言AI，不是栈里压着的那一页：「开窗」对它没有意义。
        # 灰着不说为什么（铁律 12）
        self._content_header.set_window_allowed(bool(key) and key != "chat" and not self.is_chat_page())
        self._sidebar.set_current("chat" if self.is_chat_page() else key)
        self._sync_tabs()

    # ------------------------------------------------------------ 导航

    _HISTORY_MAX = 20

    def current_page_key(self) -> str:
        """工作区里现在摆着的是哪一页（明言AI 占满时也返回栈里那一页）。"""
        return self._page_key_of(self._stack.currentWidget())

    def _on_nav(self, key: str) -> None:
        """侧栏点了某一项——人主动切页。眼睛不会因此说话（2026-09-25 用户拍板，引导气泡删了）。

        也接侧栏右键里「打开『关于』」这类并进别处的页面：落到它现在住的地方（`_human_target`）。
        """
        if key == "exit":
            self._confirm_exit()
            return
        target, params = self._human_target(key)
        self._go(target, params)

    @staticmethod
    def _human_target(key: str, params: dict | None = None) -> tuple[str, dict | None]:
        """人点出来的入口（侧栏与它的右键、头像菜单、Ctrl+K）要打开 `key`：实际去哪一页、带什么参数。

        2026-09-24 并页：关于成了设置页左边的一组，人点「关于」要落到那一组，跟 AI 的 open_page
        查的是同一张表（`ui_actions.open_page_target`），判据只此一处。**`_go` 本身不改道**：
        `_go("about")` 照旧摆独立的关于页，自检遍历与旧调用靠它。已经带着参数的跳转原样走
        （参数是调用方定的，不替它换页）。
        """
        if params:
            return key, params
        from activity.ui_actions import open_page_target

        target, extra = open_page_target(key)
        return target, (extra or None)

    def _go(self, key: str, params: dict | None = None) -> str:
        """切到某页，可带参数。返回中文结果（AI 跳转时会把它回灌给模型）。"""
        if key not in self._pages:
            # 页面本身已经没了、并进别处的 key（2026-10-08：「常用功能」删掉，kb 落到知识库那一页 dict）
            from activity.ui_actions import open_page_target

            alias, _extra = open_page_target(key)
            if alias in self._pages:
                key = alias
        page = self._pages.get(key)
        if page is None:
            return f"没有叫「{key}」的页面"
        # 岗位用不了这一页（2026-11-02，`bll/auth/features`）：不切页、不压历史，只说一句（AI 的 open_page 回给模型的就是它；
        # 「设置」恒放行）。问的是 `allowed`：只管功能目录里的页，目录外的（「权限管理」「外协管理」）照它们自己的门走
        # ——那两页自己会对不是管理员 / 没权限的人说一句，自检也要能走到它们
        from bll.auth import features

        if not features.allowed(key):
            return features.hidden_said(key)
        self._log_visit(key, page)

        # 主窗口最小化着（人在桌面上点了眼睛的「工作台」、小窗的「在工作台打开」、AI 要开某一页）：
        # 先拉回来，原先是最大化的就还原成最大化（D8）。拉回来那一下半屏对话会交还窗里（D6）
        self._eye_ctl.restore_main_window(navigating=True)
        # 这一页的控件正被眼睛那个小窗借着：先还回去，否则切过去看到的是缺了几块的页面
        self._return_dock_for(key)

        # 这一页正被拎在单独窗口里：把那扇窗抬到前面，**别去动页面栈**
        win = self._windows.get(key)
        if win is not None:
            self._raise_window(win)
            title = getattr(page, "page_title", key) or key
            if params and hasattr(page, "on_enter"):
                said = page.on_enter(params)
                if isinstance(said, str) and said:
                    return said
            return f"「{title}」正开在单独的窗口里，已经把那扇窗提到前面"

        # 这一页正摆在分屏的副格里：把工作区露出来、那一格当活动格，**别去动页面栈**（它不在栈里）。
        # 同单独窗口那条：只有带着参数时才补一次 on_enter（它一直露着，没参数再进一次就是白取一遍数）
        if key == self._split_ctl.split_key():
            self.show_workspace()
            self._split_ctl.activate("split")
            if params and hasattr(page, "on_enter"):
                said = page.on_enter(params)
                if isinstance(said, str) and said:
                    return said
            return f"已打开「{getattr(page, 'page_title', key) or key}」页"

        if key == "chat":
            self.show_chat_page(focus=True)
            self._tour_ctl.on_page_shown("chat")
            if params:
                said = self._chat.on_enter(params)
                if isinstance(said, str) and said:
                    return said
            return f"已打开{AI_NAME}对话"

        # 露出工作区、压历史、切栈、on_enter——与 go_back 共用一份（复核 #13）
        said = self._switch_stack(key, params, record=True)
        fallback = f"已打开「{getattr(page, 'page_title', key) or key}」页"
        return said if isinstance(said, str) and said else fallback

    def _log_visit(self, key: str, page) -> None:
        """记一笔「去了哪一页」进本机使用记录（2026-10-08，`bll/use_log.py`；后台画像读它）。
        连着去同一页只记一次；只记页面名，不记参数。没登录时 `use_log` 自己不记。"""
        if key == getattr(self, "_last_visit_logged", ""):
            return
        self._last_visit_logged = key
        from bll import use_log

        use_log.record("page", page=getattr(page, "page_title", "") or key)

    def _go_keep_chat(self, key: str, params: dict | None = None) -> str:
        """AI 发起的跳转：页面开在左边，**对话留在右边**（五五分，v0.4.1 那条的新形态）。

        人在明言AI 页上让 AI「打开核对页」：工作区露出来、对话收到右半边，不是整个收掉——
        他正跟 AI 说着话呢。
        """
        was_open = self.is_chat_open()
        said = self._go(key, params)
        if key != "chat" and was_open and not self.is_chat_open() and key not in self._windows:
            self.open_ai_panel(focus=False)
        return said

    def _on_window_requested(self, key: str) -> None:
        self._footer.set_status(self.open_in_window(key))

    # ---------------------------------------------------------------- 双开窗口
    #
    # 2026-09-16 用户：「现在没法左边开接单界面，右边开格式界面，于是没法直接拖文件进去，
    # 这个 erpf 理应支持除了 ai 会话之外的双开窗口」。2026-09-24 起入口是侧栏导航项右键与
    # 内容区顶上那颗「开窗」键（原先唯一的入口是阶段条「更多」菜单里那一条）。

    def _open_current_in_window(self) -> None:
        """内容区顶上那颗「开窗」键：把**现在这一页**开到单独的窗口。"""
        key = "chat" if self.is_chat_page() else self.active_page_key()
        said = self.open_in_window(key) if key else "现在没有可以单独开窗的页面。"
        self._footer.set_status(said)

    def open_in_window(self, key: str, at=None) -> str:
        """把某一页拎到单独的窗口里。返回一句中文结果。

        **是把同一个页面控件搬过去，不是新建一份**——新建就会有两份状态（当前单、
        左框里放着的文件、识别出来的表），对不上是迟早的事。所以从栈里摘出来换个爹，
        关窗时原样放回去。

        `at`（全局点）= 把页签拖出主窗口外、或拖到工作区中间那一段松手的那一点（2026-09-28 第三轮第 1 条
        与第三波）：新窗摆在那儿、光标落在它标题栏那枚页签上，大小收到右边下边放得下、钳进那块屏的可用区
        （`split_controller.place_torn_off`）。
        分屏时拎走的是两格里露着的一页：另一页留在主格当前、分屏收掉，**谁都不调进门**（两页一直露着）。
        """
        if key not in self._pages:
            # 页面本身已经没了、并进别处的 key（2026-10-08：「常用功能」删掉，kb 落到知识库那一页 dict）
            from activity.ui_actions import open_page_target

            alias, _extra = open_page_target(key)
            if alias in self._pages:
                key = alias
        page = self._pages.get(key)
        if page is None:
            return f"没有叫「{key}」的页面"
        from bll.auth import features

        if not features.allowed(key):                   # 岗位用不了的页不开窗（2026-11-02；目录外的页照它自己的门）
            return features.hidden_said(key)
        if key == "chat":
            return f"{AI_NAME} 不单独开窗"
        # 正被小浮层借着的那几件先还回去，否则搬到新窗口里的是一页缺了几块的东西
        self._return_dock_for(key)
        # 新手引导的气泡指着的控件要搬家了：收起来、不记看过（2026-10-11）
        self._tour_ctl.interrupt()
        win = self._windows.get(key)
        if win is not None:
            self._raise_window(win)
            return f"「{getattr(page, 'page_title', key) or key}」已经开在单独的窗口里了"

        from ui.widgets.page_window import PageWindow

        title = getattr(page, "page_title", key) or key
        # 主窗口这会儿正停在这一页上：摘走之后要落在一个**正经进过门**的页面上（复核 #12）。
        # 原先的判据是「摘完之后栈的当前页是 None」，而 QStackedWidget 摘掉当前页时会自己挑个
        # 邻居顶上——只要还剩别的页，那个判据永远不成立，主窗口就停在一页从没 on_enter 过的邻居上
        # （资源页那样看着像个空台账）。所以先把栈静悄悄停到落脚页上再摘，摘完走一遍 `_go`：
        # 当前页已经是它，不压历史、不调谁的 on_leave，只做 on_enter、还浮层、对侧栏这几步。
        landing = ""
        #: 这一页摘出来之前是不是露在人眼前（栈的当前页，或者分屏的副格）——不是的话它此刻多半「没进门」
        #: （从没进过、或者人早切走了、on_leave 过了），搬进窗里之后要补一次 on_enter（下面 C37）；
        #: 是的话它进过门、一直露着（换个窗而已），再进一次就是白取一遍数
        was_current = self._stack.currentWidget() is page
        if self._split_ctl.detach(key):
            # 分屏里露着的一页：另一页留在主格当前、分屏收掉（split_controller.detach），不用落脚页
            was_current = True
        elif was_current:
            landing = self._landing_page(key)
            if landing:
                self._stack.setCurrentWidget(self._pages[landing])
        if self._stack.indexOf(page) >= 0:
            self._stack.removeWidget(page)
        # 任务栏上叫「明言大脑电脑版 · 资源」；窗里自绘的标题栏左边是这一页那一枚页签（能拖回主窗口）
        win = PageWindow(key, page, f"{APP_NAME} · {title}", self._return_page, label=title)
        self._windows[key] = win
        self._split_ctl.watch_strip(win.tab_strip(), "window")
        # 从没切到过的页（侧栏右键「开到单独的窗口」）也得有一签：那扇窗在顶栏上要有影子，
        # 关窗放回栈里之后人也得有地方点到它。已经有签的只换样子（`_sync_tabs` 里的 state="window"）
        if key not in self._open_tabs:
            self._open_tabs.append(key)
        win.resize(max(self.width() - T.px(120), T.px(900)), max(self.height() - T.px(80), T.px(600)))
        if at is not None:
            self._split_ctl.place_torn_off(win, QPoint(at))
        win.show()
        win.raise_()
        if landing:
            # 明言AI 正占满工作区时（侧栏右键把底下那一页开出去）落脚页照样进门，但人看着的
            # 仍是明言AI——`_go` 会把工作区露出来，走完再摆回去，别替他换掉眼前这一页
            chat_page = self.is_chat_page()
            self._go(landing)
            if chat_page:
                self.show_chat_page(focus=False)
        if not was_current and hasattr(page, "on_enter"):
            # 2026-09-25 P8a 第二轮复核 C8 / C37：从别页把它拎出来（侧栏右键「在单独窗口打开」）时，
            # 这一页从没进过门——客户、会话记录两页全靠 on_enter 取数、置「本页露着」，窗里原先只剩
            # 一个标题和空网格，读起来像「你名下没有客户」；在窗里保存也按「没露着」处理、一个字不说。
            # 这是外壳的老行为（资源、核对页也一样），所以补在这里，所有页都受益。
            # 刚才是当前页的不补：它进过门、一直露着（换个窗而已），再进一次就是白取一遍数
            page.on_enter(None)
        self._sync_chrome_state()
        # 只说结果（铁律 12）：原先后半句「可以和主窗口并排摆着用；关掉那扇窗它就回到主窗口」是用法说明
        return f"已把「{title}」开到单独的窗口"

    def _landing_page(self, leaving: str) -> str:
        """某一页被拎进单独窗口之后，主窗口落在哪一页：首页，首页自己被拎走了就资源页，
        都不在就栈里随便哪一页（明言AI 不在栈里，不算）。"""
        from bll.auth import features

        for cand in (self._start_page, "orders", *self._pages):
            if cand in ("chat", leaving) or self._off_stack(cand):
                continue
            if not features.page_allowed(cand):         # 岗位用不了的页不当落脚页（2026-11-02）
                continue
            page = self._pages.get(cand)
            if page is not None and self._stack.indexOf(page) >= 0:
                return cand
        return ""

    # ------------------------------------------------------------ 待办（2026-10-12）

    def _sync_todo_badge(self) -> None:
        """侧栏「待办」挂首页那一条的未完成数（到点了、没做完的）。"""
        feed = getattr(self, "_todo_feed", None)
        sidebar = getattr(self, "_sidebar", None)
        if feed is None or sidebar is None:
            return
        try:
            n = len(feed.home_items())
        except Exception:  # noqa: BLE001 - 数不出来就不挂，别让角标拖垮壳层
            n = 0
        sidebar.set_todo_count(n)

    def start_todo_reminders(self) -> bool:
        """真正启动那条路上调一次（`main.py`）：起到点提醒。测试与自检 `todo_reminder.AUTO = False`，起都不起。"""
        sched = getattr(self, "_todo_reminder", None)
        return bool(sched is not None and sched.start())

    def shop_board(self):
        """车间草稿本的同步调度（2026-12-02，`activity/shop_board.ShopBoard`）：整扇窗一份，第一次用到才建。
        定时那一趟只由 `main.py` 真正启动那条路起（`start()`）；车间页人点的同步、重新对图也交给它排队。"""
        board = getattr(self, "_shop_board", None)
        if board is None:
            from activity.shop_board import ShopBoard

            board = self._shop_board = ShopBoard(self)
        return board

    def show_todos(self, select: str = "") -> str:
        """提醒小窗「打开待办」：最小化着 / 在后台运行的主窗口拉回来，去待办页并选中那一条。"""
        if self.in_background():
            self.leave_background()
        elif not self.isHidden():
            self._raise_window(self)
        said = self._go("todos")
        page = self._pages.get("todos")
        if select and page is not None:
            page.select_key(select)
        return said

    @staticmethod
    def _raise_window(win) -> None:
        """把一扇窗抬到人眼前。**只在最小化着的时候才还原**（复核 #19）：原先一律 `showNormal()`，
        人自己最大化的那扇单独窗口，点一下侧栏或 Ctrl+K 去那一页就被弄回普通大小。
        最小化之前是最大化的，还原回最大化（`isMaximized()` 在最小化时仍记着这一位）。"""
        if win.isMinimized():
            win.showMaximized() if win.isMaximized() else win.showNormal()
        win.raise_()
        win.activateWindow()

    def _bring_forward(self) -> None:
        """把主窗口拉到人眼前（复核 #20）：首页开在单独窗口里时，从那儿发出去 / 展开的话落在主窗口
        右边的明言AI 上——主窗口最小化着或压在后面，人就看着自己的话从框里消失、回答在看不见的地方
        流。还没 show 过的主窗口（离屏自检、用例）不动它，别替谁把窗口弹出来；在后台运行的（2026-11-23）拉回来。"""
        if self.in_background():
            self.leave_background()
            return
        if self.isHidden():
            return
        self._raise_window(self)

    def _return_page(self, key: str) -> None:
        """单独窗口关掉：把页面放回栈里。漏了这一步，那一页在主窗口里就从此空着。"""
        win = self._windows.pop(key, None)
        page = self._pages.get(key)
        if win is None or page is None:
            return
        win.take_page()
        # 那扇窗交还页面之后就收掉（摘掉窗框的过滤器、deleteLater）：不收的话 PageWindow 与它的窗框
        # 互相攥着，要等垃圾回收哪一轮顺手收，收的那一刻过滤器那头的 Python 属性已经清空（2026-09-28 复核）
        dispose = getattr(win, "dispose", None)
        if callable(dispose):
            dispose()
        if self._stack.indexOf(page) < 0:
            self._stack.addWidget(page)
        if self._stack.currentWidget() is not page and hasattr(page, "on_leave"):
            # 2026-09-25 P8a 第二轮复核 C8 / C38（与 open_in_window 补 on_enter 成对）：放回栈里之后它是
            # 藏着的，得有人告诉它「人已经看不见你了」。漏了的话客户页 `_active`、会话记录页 `_entered`
            # 一直是真——关窗之后「建档并关联」回来把主窗口从首页拽去会话记录，「已保存」说给藏着的
            # 列表、下次进页被清掉。on_leave 只作废读、停轮询，写的结果照样交代（brain_tasks 规矩 3）
            page.on_leave()
        # 页签名单不动，只是那一签上「开在单独窗口」的小标要收掉
        self._sync_tabs()

    def windowed_pages(self) -> list[str]:
        """现在有哪几页开在单独窗口里（自检与用例要看）。"""
        return sorted(self._windows)

    def order_context(self) -> dict:
        """资源页当前锁定的单：{order_id, order_no, customer, project}（order_no = 订单号，没有是空串；2026-10-23 起不带 doc_no）。
        整理页「存为本单料单」、「从本单文件里选」靠它——页面之间不互相引用，经壳层转一手。"""
        orders = self._pages.get("orders")
        getter = getattr(orders, "current_order_context", None)
        return dict(getter() or {}) if callable(getter) else {}

    def agent_env(self) -> dict:
        """明言AI 每一轮要的环境快照（`bll/agent/env.Snapshot` 的字典形，2026-11-08）：人在哪一页、资源页开着的当前单、
        这一单审单详情那一句（收件箱缓存，零查询）、整理页框里的文件名。**不连库**——在界面线程上、每一轮都拼。

        2026-12-12 用户第 8 条（「明言AI 不知道用户在哪一页、在做什么，起码要读得到另外半边屏幕上的任务」）起还交
        此刻摆在屏幕上的**每一页**（`screens`，见 `_screen_pages`）上的字，各页自己的 `env_screen()` 摘
        （`activity/env_screen.py`），外加明言AI 在哪儿（`host`）、主窗口最小化着没有（`minimized`）。摘字有时间上限
        （`agent.screen.budget_ms`），超了后面的页只交页名；某一页摘不出也只交页名，不拦住发送。
        整理页框里的文件、知识库 / 报价页的页签只在那一页摆在屏幕上时才交（原先整理页的文件名不管在不在屏幕上都交）。"""
        from bll.agent import env as env_mod

        key = "chat" if self.is_chat_page() else self.active_page_key()
        out: dict = {"page": key, "page_title": self._page_title(key) if key else ""}
        order = self.order_context()
        out["order"] = order
        orders = self._pages.get("orders")
        if order.get("order_id") is not None and hasattr(orders, "inbox_text"):
            try:
                out["inbox"] = str(orders.inbox_text(order["order_id"]) or "")
            except Exception:  # noqa: BLE001
                out["inbox"] = ""
        pages = self._screen_pages()
        keys = {k for k, _role in pages}
        out["host"] = self.chat_mode()
        out["minimized"] = bool(self.isMinimized() or not self.isVisible())
        # `agent.env_note` 关着：屏幕上的字一个都不摘（那一段与「看屏幕上的页面」都不发，界面线程上也不白摘一遍）
        out["screens"] = self._screen_texts(pages, env_mod.screen_limits()) if env_mod.enabled() else []
        if keys & {"dict", "kb"}:
            # 知识库页（2026-11-24「知识库维护」）：看着哪个页签、选中的是哪一条
            kb = self._pages.get("dict")
            if hasattr(kb, "env_focus"):
                try:
                    out.update(kb.env_focus())
                except Exception:  # noqa: BLE001
                    pass
        if "pricing" in keys:
            # 报价页（2026-12-06「价目表维护」）：看着「价目表」的哪个页签、选中的是哪一行（只有名字与编号，没有价）
            pricing = self._pages.get("pricing")
            if hasattr(pricing, "env_focus"):
                try:
                    out.update(pricing.env_focus())
                except Exception:  # noqa: BLE001
                    pass
        fmt = self._pages.get("format")
        if "format" in keys and hasattr(fmt, "box_file_names"):
            try:
                out["format_files"] = list(fmt.box_file_names())
                out["format_notes"] = bool(fmt.notes_present())
            except Exception:  # noqa: BLE001
                pass
        assist = getattr(self, "_assist_ctl", None)
        if assist is not None:
            # 订单助手卡上此刻摆着的（2026-12-09）：还要办的几项与核过的推荐、下一步
            try:
                got = assist.env()
            except Exception:  # noqa: BLE001
                got = {}
            if got:
                out["order_assist"] = got
        return out

    def _screen_pages(self) -> list:
        """此刻摆在屏幕上的页：[(页 key, 位置)]（2026-12-12）。位置：
        - 主窗口最小化着 / 藏着（后台运行）：最小化前停着的那一页，`minimized`；
        - 明言AI 占满工作区：底下压着的那一页（`current_page_key` 本来就是它），`under`；
        - 否则工作区里摆着的一两页：一页 `work`，分屏两格 `left` / `right`；
        - 眼睛小窗借着的那一页（整理 / 核对），`dock`；
        - 开在单独窗口、没最小化的页，`window`。
        去重、不要明言AI 那一页、最多 `agent.screen.pages_max` 页（壳层在 `_screen_texts` 里收）。"""
        found: list = []
        if self.isMinimized() or not self.isVisible():
            key = self.current_page_key()
            if key:
                found.append((key, "minimized"))
        elif self.is_chat_page():
            key = self.current_page_key()
            if key:
                found.append((key, "under"))
        else:
            visible = [k for k in self.visible_page_keys() if k]
            if len(visible) >= 2:
                found += [(visible[0], "left"), (visible[1], "right")]
            elif visible:
                found.append((visible[0], "work"))
        dock = getattr(self, "_dock", None)
        try:
            dock_key = dock.current_key() if dock is not None and not dock.isHidden() else ""
        except RuntimeError:
            dock_key = ""
        if dock_key and dock_key != "chat":
            found.append((dock_key, "dock"))
        for key, win in list(getattr(self, "_windows", {}).items()):
            try:
                if win.isVisible() and not win.isMinimized():
                    found.append((key, "window"))
            except RuntimeError:
                continue
        out, seen = [], set()
        for key, role in found:
            if key in seen or key == "chat" or key not in self._pages:
                continue
            seen.add(key)
            out.append((key, role))
        return out

    def _screen_texts(self, pages: list, limits: dict) -> list:
        """逐页问 `env_screen()`，收成 `bll/agent/env` 要的样子。界面线程上，有时间上限：超了后面的页只交页名；
        哪一页抛了也只交页名（摘不出不该拦住发送）。他正在用的那一页标 `active`——只标工作区里眼前那一格；
        明言AI 占满窗口时底下压着的、最小化前停着的那一页**不标**（看不见，他此刻在明言AI 里说话；那两种位置的表头
        自己说「之前停在」，复核 2026-12-12）。"""
        import sys
        import time

        from bll.agent import env as env_mod

        active = self.active_page_key()
        budget = float(limits.get("budget_ms") or env_mod.SCREEN_DEFAULT["budget_ms"]) / 1000.0
        start = time.perf_counter()
        out = []
        for key, role in pages[: int(limits.get("pages_max") or env_mod.SCREEN_DEFAULT["pages_max"])]:
            page = self._pages.get(key)
            got: dict = {}
            if time.perf_counter() - start <= budget and hasattr(page, "env_screen"):
                try:
                    got = page.env_screen() or {}
                except (Exception, RuntimeError) as exc:  # noqa: BLE001 - 一页摘不出只交页名
                    print(f"[agent] {key} 页的屏幕内容没摘出来: {exc!r}", file=sys.stderr, flush=True)
                    got = {}
            clipped = env_mod.clip_screen(got, limits)
            out.append({"key": key, "title": self._page_title(key), "role": role,
                        "active": key == active and role in ("work", "left", "right"),
                        "lines": clipped["lines"], "detail": clipped["detail"]})
        return out

    def _on_proposals(self, made) -> None:
        """页面交来的待办提议（已在公司库过过账，同一件事不再来）：记成手写待办、底栏说一句。没有待办那一份就不记。"""
        from bll.agent import proposals

        feed = getattr(self, "_todo_feed", None)
        items = [dict(x) for x in (made or []) if isinstance(x, dict) and str(x.get("title") or "").strip()]
        if feed is None or not items:
            return
        kept = []
        for item in items:
            try:
                feed.add_manual(str(item["title"]))
                kept.append(item)
            except Exception as exc:  # noqa: BLE001 - 记不下只进日志
                import sys

                print(f"[agent] 提议没记成待办: {exc!r}", file=sys.stderr, flush=True)
        said = proposals.said(kept)
        if said:
            self._footer.notice(said)

    def _page_key_of(self, widget) -> str:
        for key, page in self._pages.items():
            if page is widget:
                return key
        return ""

    def _on_page_navigate(self, key: str, params) -> None:
        """页面请求跳转（PageActivity.navigate 的接收端）。

        页面上人点出来的跳转也过 `_human_target`：页面上点「关于」这类链接
        要落到设置页那一组，跟侧栏右键与头像菜单是同一个地方（P5 复核）。
        """
        self._go(*self._human_target(key, params if isinstance(params, dict) else None))

    def _on_chat_navigate(self, key: str, params) -> None:
        """对话页自己请求跳转（功能栏、「打开合同表单」）：对话留在右边（复核 #14）。"""
        self._go_keep_chat(*self._human_target(key, params if isinstance(params, dict) else None))

    def go_back(self) -> bool:
        """回到上一页。没有历史时返回 False。

        **明言AI 页占满时，底下压着的就是人来的那一页**（2026-09-24 对抗式复核 #16）：`_go("chat")`
        不压历史、也不换栈，栈里当前那一页正是他点「明言AI」之前看着的那一页。原先照常弹历史，
        于是从「整理」去明言AI 再按 Alt+左，落在整理之前的那一页上，整理被跳过去了——而这一页上
        内容区顶上那条（含「返回」键）是藏着的，Alt+左是唯一的回路。现在只把工作区露出来，不弹历史。
        """
        if self.is_chat_page():
            # 底下那一页的控件可能正被眼睛浮层借着（明言AI 页占满时工作区是藏着的，泡可以借它）：
            # 先还回来，否则露出来的是缺了几块的一页。只还这一页的——写进 show_workspace 的话，
            # 人从这一页切去别处时也会把别的页借走的东西收掉
            self._return_dock_for(self.current_page_key())
            self.show_workspace()
            return True
        here = self.current_page_key()
        while self._history:
            key, params = self._history.pop()
            # 「回到」眼前这一页不算回去（某一页被拎进单独窗口、主窗口落回它之前那一页时，
            # 历史末尾就是眼前这一页），跳过它接着往前找
            if (key and key in self._pages and key != "chat" and not self._off_stack(key)
                    and key != here):
                # 直接切，不再压历史（否则会在两页之间来回弹）
                self._switch_stack(key, params, record=False)
                return True
        self._sync_chrome_state()
        return False

    def _switch_stack(self, key: str, params: dict | None, *, record: bool, enter: bool = True):
        """把页面栈切到 `key` 那一页——`_go` 的第 4、6、7、8 步，**`_go` 与 `go_back` 共用这一份**。

        `enter=False`（2026-09-28 分屏）：这一页此刻本来就露着（从单独窗口拖回主格、从副格升上来），
        换个位置而已，不再进一次门；页面这时可能还不在栈里（刚从单独窗口摘下来），先放进去。
        切完主格就是活动格（侧栏、Ctrl+K、AI、返回都落在主格）。

        2026-09-24 对抗式复核 #13：`go_back` 原先自己抄了一份切栈，漏了两步——
        ① 这一页的控件正被眼睛浮层借着时先还回来（漏了就落在一页缺了几块的页面上）；
        ② 对话是从「占满工作区」借进浮层的，人这会儿切去了别的页，就等于离开了明言AI 页，
        记着的 `page` 要降成 `closed`（漏了的话浮层一收，对话又把他刚回到的那一页整个盖住）。
        两条路各写一份迟早还会走岔，所以收成一处。`record` = 要不要把离开的那一页压进历史
        （`go_back` 不压，否则会在两页之间来回弹）。返回那一页 `on_enter` 的话（没有就 None）。
        """
        page = self._pages[key]
        if key and key == self._split_ctl.split_key():
            # 副格那一页不在栈里：「切到它」就是把那一格当活动格（调用方本该先认出来，这里兜一道，
            # 别把它从副格里硬拽进栈、留下一个空着的副格）
            self.show_workspace()
            self._split_ctl.activate("split")
            if enter and params and hasattr(page, "on_enter"):
                return page.on_enter(params)
            return None
        # 这一页的控件正被小浮层借着：先还回去（`_go` 在第 2 步已经还过，再调一次是空操作）
        self._return_dock_for(key)
        # 从明言AI 页去任何工作页：先把工作区露出来，否则页面切了人却看不见
        self.show_workspace()
        # 对话正借在眼睛浮窗里、借之前占满工作区：人这会儿切去了别的页，就等于离开了明言AI 页
        # ——浮窗收起时不许再把他刚切过去的这一页盖住（不借的时候离开明言AI 页也是收起对话）
        if self._chat_docked_mode == "page":
            self._chat_docked_mode = "closed"
        if self._stack.indexOf(page) < 0:
            self._stack.addWidget(page)
        current = self._stack.currentWidget()
        if current is not None and current is not page:
            if record:
                self._history.append((self._page_key_of(current), None))
                del self._history[:-self._HISTORY_MAX]
            if hasattr(current, "on_leave"):
                current.on_leave()

        self._stack.setCurrentWidget(page)
        self._split_ctl.on_primary_switched()
        # 一页一签：第一次切到这一页就给它一签（明言AI 不在栈里，走不到这儿）
        if key != "chat" and key not in self._open_tabs:
            self._open_tabs.append(key)
        self._sync_chrome_state()

        said = None
        if enter and hasattr(page, "on_enter"):
            # 参数只由 on_enter 消化一次；这里绝不再调 apply_params
            # （2026-08-28：两处各调一次，有副作用的动作会执行两遍）
            said = page.on_enter(params)
        # 这一页摆到人眼前了：第一次进来的人在 300 毫秒后看到这一页的引导（2026-10-11；AUTO 关着什么都不做）
        tour = getattr(self, "_tour_ctl", None)
        if tour is not None:
            tour.on_page_shown(key)
        return said

    def _page_handles_back(self) -> bool:
        """工作区里这一页此刻会不会自己接「返回」（`PageActivity.can_handle_back`）。
        明言AI 页占满时不算——那一下先把工作区露出来（`go_back` 第一条），页里那一层排在后面。"""
        if self.is_chat_page():
            return False
        # 分屏时问活动的那一格（副格活着就问副格那一页）
        can = getattr(self._active_page(), "can_handle_back", None)
        return bool(callable(can) and can())

    def _on_back(self) -> None:
        """「返回」/ Alt+左：当前页有里面那一层（某一单的文件夹、客户编辑区、会话详情）就先回
        那一层的列表（`PageActivity.handle_back`，2026-09-25）；没有才回上一页；两样都没有就在
        底栏说一声，不静默。

        走 `notice`（几秒钟的一句话）而不是 `set_alarm(False, …)`：后者会把补传上云失败的
        报警文字整个盖掉（2026-09-15 查底栏时发现）。
        """
        if not self.is_chat_page():
            handle = getattr(self._active_page(), "handle_back", None)
            if callable(handle) and handle():
                self._sync_chrome_state()
                return
            if self._split_ctl.split_active():
                # 跳转历史只管主格：副格活着、它自己又没有里面那一层可回，就没有可返回的
                self._footer.notice("没有可返回的上一页")
                return
        if not self.go_back():
            self._footer.notice("没有可返回的上一页")

    # ------------------------------------------------------------ 页签（一页一签，见文件头）

    def _page_title(self, key: str) -> str:
        """页签 / 说明里用的页名：`ui_actions.PAGE_TITLES` 那份（回灌给模型的也是它），
        没登记的退回页面自己的 `page_title`，再没有就是 key。"""
        from activity.ui_actions import PAGE_TITLES

        page = self._pages.get(key)
        return PAGE_TITLES.get(key) or getattr(page, "page_title", "") or key

    def _sync_tabs(self) -> None:
        """把 `_open_tabs` 摆到顶栏那排页签上：标题、哪一签是当前、哪几签开在单独窗口里 / 在分屏的另一格里。
        名单只在 `_switch_stack` / `open_in_window`（加）与 `close_tab`（减）三处改，这里只照着摆。
        悬停只是标题本身（铁律 12；开在单独窗口里、在分屏另一格里由签上那枚画出来的小标说）。"""
        header = getattr(self, "_content_header", None)
        tabs = getattr(self, "_open_tabs", None)
        if header is None or tabs is None:
            return
        items = [(key, self._page_title(key)) for key in tabs]
        strip = header.tab_strip()
        strip.set_tabs(items)
        # 签多了 / 少了，这一截要的宽跟着变：显式告诉标题栏重排一次。页签排自己的 updateGeometry 传不到标题栏
        # 那一层（2026-10-12 以前是返回键每次换图标顺带重排的，返回键挪成圆钮之后签开满了这一截还停在一签那么宽）
        header.updateGeometry()
        # 明言AI 占满工作区时没有哪一签是眼前这一页（它不进这排；这一排在标题栏里、那时也看得见）。
        # 分屏时两格那两签都铺底、底边那道强调色给活动那一格，副格那一签多一枚分屏小标
        chat_page = self.is_chat_page()
        ctl = getattr(self, "_split_ctl", None)
        split_key = ctl.split_key() if ctl is not None else ""
        strip.set_current("" if chat_page else self.active_page_key())
        strip.set_visible_keys(self.visible_page_keys() if split_key and not chat_page else [])
        for key in tabs:
            state = "window" if key in self._windows else ("split" if key == split_key else "")
            strip.set_tab_state(key, state)

    def _on_tab_activated(self, key: str) -> None:
        """人点了某一签：同侧栏点那一项（开在单独窗口里的就把那扇窗提到前面）。
        分屏时点两格里的一签 = 那一格当活动格（不再进一次门）。"""
        self._activate_tab(key)

    def _activate_tab(self, key: str) -> None:
        """点签 / Ctrl+Tab 轮到某一签：分屏时两格里露着的那两页只换活动格，别的页照常 `_go`。"""
        ctl = self._split_ctl
        if ctl.is_split() and self.is_workspace_open():
            if key == ctl.split_key():
                ctl.activate("split")
                return
            if key == self.current_page_key():
                ctl.activate("primary")
                return
        self._go(key)

    def _on_tab_close(self, key: str) -> None:
        """人点了某一签的关闭标。结果说在底栏（几秒钟的一句话）——签没了看得见，
        但「那扇窗还开着」这类话得有人说。"""
        self._footer.notice(self.close_tab(key))

    def _tab_neighbour(self, idx: int) -> str:
        """关掉第 `idx` 签之后该落到哪一签：先右邻、再左邻，开在单独窗口里的跳过
        （它的页面不在栈里，切不过去）。都没有给空串。"""
        tabs = self._open_tabs
        for i in range(idx, len(tabs)):
            if not self._off_stack(tabs[i]):
                return tabs[i]
        for i in range(idx - 1, -1, -1):
            if not self._off_stack(tabs[i]):
                return tabs[i]
        return ""

    def close_tab(self, key: str) -> str:
        """关掉某一签。返回一句中文。

        - 关的是当前那一页：切到右邻，没有右邻切左邻（`_switch_stack(..., record=False)`，同「返回」
          那条：不压历史）；一签不剩就重开首页（`_go(_start_page)`）；
        - **首页是最后一签（或其余的签全开在单独窗口里）时不关**：关了下一拍就得把它重开，
          人看到的是「已关掉」而签还在原地——一句假话加一趟白跑。说清为什么、什么都不动；
        - 关掉的那一页从 `_history` 里整个剔掉——返回不许落到一个已经关掉的签上；
        - 那一页正开在单独窗口里：只去掉签，**窗不动**（关窗是另一件事，人自己关）；
        - 页面控件不销毁（一页一签、页面单例），下次再切到它一签又回来、状态还在。
        """
        key = str(key or "")
        if key not in self._open_tabs:
            return "没有这个页签"
        title = self._page_title(key)
        if key == self._start_page and key not in self._windows and not any(
                t not in self._windows for t in self._open_tabs if t != key):
            return ("首页是最后一个页签，不关" if len(self._open_tabs) == 1
                    else "其余页签都开在单独的窗口里，首页留着不关")
        idx = self._open_tabs.index(key)
        self._open_tabs.remove(key)
        self._history[:] = [(k, p) for (k, p) in self._history if k != key]
        if key in self._windows:
            self._sync_tabs()
            return f"「{title}」的页签关掉了；它还开在单独的窗口里，那扇窗没动"
        ctl = self._split_ctl
        if ctl.is_split() and key == ctl.split_key():
            # 副格那一签：取消分屏，那一页回栈里藏着（on_leave），主格不动
            ctl.unsplit("primary")
            self._sync_tabs()
            return f"已关掉「{title}」页签"
        if ctl.is_split() and key == self.current_page_key():
            # 分屏时关主格那一签：副格那一页升到主格（它一直露着，不再进门），不去落邻居
            ctl.unsplit("split", record=False)
            self._history[:] = [(k, p) for (k, p) in self._history if k != key]
            self._sync_tabs()
            return f"已关掉「{title}」页签"
        if self.current_page_key() == key:
            target = self._tab_neighbour(idx)
            if target:
                self._switch_stack(target, None, record=False)
            elif self._start_page not in self._windows:
                # 一签不剩：首页重开（走 `_go`，会压一条「从哪来」的历史——那正是刚关掉的这一页，
                # 再剔一次）
                self._go(self._start_page)
                self._history[:] = [(k, p) for (k, p) in self._history if k != key]
            else:
                landing = self._landing_page(key)
                if landing:
                    self._switch_stack(landing, None, record=False)
        self._sync_tabs()
        return f"已关掉「{title}」页签"

    def _close_current_tab(self) -> None:
        """Ctrl+W：关当前那一签。没有可关的（明言AI 占满着、或当前页不在名单里）在底栏说一声。"""
        if self.is_chat_page():
            self._footer.notice(f"{AI_NAME} 页不是页签，没有可关的页签")
            return
        # 分屏时关的是活动那一格的签
        key = self.active_page_key()
        if key not in self._open_tabs:
            self._footer.notice("没有可关的页签")
            return
        self._footer.notice(self.close_tab(key))

    def _cycle_tab_forward(self) -> None:
        self._cycle_tab(1)

    def _cycle_tab_backward(self) -> None:
        self._cycle_tab(-1)

    def _cycle_tab(self, step: int) -> None:
        """Ctrl+Tab（+1）/ Ctrl+Shift+Tab（-1）：按页签的先后轮着切，到头绕回去。

        - **开在单独窗口里的签跳过**（同 `_tab_neighbour`）：键盘轮签是在主窗口里换页，轮到一扇
          别处的窗就把它抬到前面、主窗口纹丝不动，人会以为键没反应。用鼠标点那一签照旧抬窗；
          其余签全在窗里就在底栏说一声、停在原地；
        - **焦点在页内的 QTabWidget 里时把键让给它**：资源 / 词典页里面那排页签本来就认
          Ctrl+Tab（QTabWidget.keyPressEvent），壳层这颗快捷键在 ShortcutOverride 那一步先吞掉了
          按键，页内那排从此切不动。让 = 把同一个按键事件发给它，这里不再轮外面这排。
          **发之前先把这两颗快捷键关一下**：Qt 的 notify 对程序发出的按键同样先查快捷键表
          （2026-09-27 实测：不关就是自己触发自己，一路递归到栈溢出、页内那排一格没动）。
        """
        inner = self._focused_inner_tabs()
        if inner is not None:
            from PySide6.QtGui import QKeyEvent

            mods = Qt.KeyboardModifier.ControlModifier
            if step < 0:
                mods = mods | Qt.KeyboardModifier.ShiftModifier
            shortcuts = (self._tab_next_shortcut, self._tab_prev_shortcut)
            for sc in shortcuts:
                sc.setEnabled(False)
            try:
                QApplication.sendEvent(inner, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Tab, mods))
            finally:
                for sc in shortcuts:
                    sc.setEnabled(True)
            return
        tabs = list(self._open_tabs)
        if len(tabs) < 2:
            self._footer.notice("只开着一个页签，没有别的可切")
            return
        # 分屏时从活动那一格那一签起轮；轮到另一格那一签就只换活动格（`_activate_tab`）
        cur = self.active_page_key()
        i = tabs.index(cur) if cur in tabs else (-1 if step > 0 else 0)
        n = len(tabs)
        for k in range(1, n + 1):
            cand = tabs[(i + int(step) * k) % n]
            if cand != cur and cand not in self._windows:
                self._activate_tab(cand)
                return
        self._footer.notice("其余页签都开在单独的窗口里")

    @staticmethod
    def _focused_inner_tabs():
        """键盘焦点此刻落在哪个页内 QTabWidget（或 QTabBar）里；不在任何一个里给 None。
        QTabWidget 的焦点实际落在它内部的 QTabBar 上，所以要一路往上找、优先给 QTabWidget
        （认 Ctrl+Tab 的是它，QTabBar 自己只认左右键）。只有一页的 QTabWidget 不算——键交给它
        等于按了没反应，那时照旧轮外面这排。"""
        from PySide6.QtWidgets import QTabBar, QTabWidget

        w = QApplication.focusWidget()
        bar = None
        while w is not None:
            if isinstance(w, QTabWidget) and w.count() > 1:
                return w
            if bar is None and isinstance(w, QTabBar):
                bar = w
            w = w.parentWidget()
        return bar

    # ------------------------------------------------------------ 交给明言AI

    def _ask_ai(self, question: str) -> None:
        """把一句话丢进对话输入框（**不自动发送**——发不发由用户决定）。"""
        why = _chat_hidden_said()
        if why:                                  # 岗位用不了明言AI（2026-11-02）：只说一句，不开对话
            self._footer.notice(why)
            return
        # 对话正开在眼睛的小窗里：就填在那儿，别把人正用着的小窗收掉再展开右边那一栏，
        # 也别把最小化着的主窗口拉起来（2026-09-25：先问眼睛，再拉主窗口）
        if self._eye_ctl.ask_ai_docked(question):
            return
        # 问的那一页可能开在单独窗口里，而对话在主窗口上：先把主窗口拉到眼前（复核 #20）
        self._bring_forward()
        if not self.is_chat_open():
            self.open_ai_panel(focus=True)
        prefill = getattr(self._chat, "prefill_input", None)
        if callable(prefill):
            why = prefill(question)
            if why:                              # 正在回答 / 框里有人写的半句：说一句（原先点了毫无反应）
                self._footer.notice(why)

    def start_kb_guide(self) -> str:
        """知识库页点了「引导录入」（2026-11-22）：右边打开明言AI，开一个「知识库引导」对话、替人发出头一句
        （`ChatActivity.start_kb_guide`）。返回空串 = 开始了；否则是为什么没开始（同时写在底栏上）。"""
        why = _chat_hidden_said()
        if why:                                  # 岗位用不了明言AI：只说一句
            self._footer.notice(why)
            return why + "。"
        self._bring_forward()
        self.open_ai_panel(focus=False)
        said = self._chat.start_kb_guide()
        if said:
            self._footer.notice(said)
        return said

    def start_kb_maintain(self) -> str:
        """知识库页点了「AI 维护」（2026-11-24 用户：「公司知识库需要有一个独立的ai对话窗口做维护，可以直接从知识库进入，
        和明言助手共享历史和模型」；拍板「右半边、另加新模式」）：右边打开明言AI（五五分），开一个「知识库维护」对话、
        不替人发话、光标放进对话框（`ChatActivity.start_kb_maintain`）。返回空串 = 开始了；否则是为什么没开始（同时写在底栏上）。"""
        why = _chat_hidden_said()
        if why:
            self._footer.notice(why)
            return why + "。"
        self._bring_forward()
        self.open_ai_panel(focus=False)
        said = self._chat.start_kb_maintain()
        if said:
            self._footer.notice(said)
        return said

    def start_price_maintain(self) -> str:
        """报价页「价目表」那一段点了「AI 维护」（2026-12-06 用户：价目表「更好的是配ai助手专门帮忙维护」）：
        右边打开明言AI（五五分），开一个「价目表维护」对话、不替人发话、光标放进对话框
        （`ChatActivity.start_price_maintain`）。返回空串 = 开始了；否则是为什么没开始（同时写在底栏上）。"""
        why = _chat_hidden_said()
        if why:
            self._footer.notice(why)
            return why + "。"
        self._bring_forward()
        self.open_ai_panel(focus=False)
        said = self._chat.start_price_maintain()
        if said:
            self._footer.notice(said)
        return said

    def _on_ai_prices_changed(self) -> None:
        """明言AI 改了价目表（`ChatActivity.prices_changed`）：报价页左边那张表重读、眼前那份报价按新价重算。"""
        hook = getattr(self._pages.get("pricing"), "on_prices_changed_outside", None)
        if callable(hook):
            hook()

    def submit_to_ai(self, text: str, paths=()) -> str:
        """首页会话框按了发送。返回空串 = 交出去了（框可以清空）；否则是为什么没发。

        **带附件照样发出去**（2026-12-13 用户：放文件要和 Claude Code 类似，放进去就默认让 AI 读、不要人确认）：
        原先附件卡上有「让 AI 读 / 解析入库」两条路要人选，这里只放进对话、话填进输入框等他选好再发；现在卡片
        一收下就登记上云，话照常发，还没放完的那几份等放完了再发（`ChatActivity._send` 的 `_held_send`）。

        **填之前先问对话接不接得住**（2026-09-24 对抗式复核 #3 / #15）：明言AI 正在回答、或者
        对话框里还有人没发的半句时，`prefill_input` 一个字都不填，而这里原先照样回空串，首页就把
        话和附件一起清了。现在与不带附件那条同一份判据（`ChatActivity.refusal_reason`）：接不住
        就一样都不放（附件也不放——话和附件留在首页框里，下次再发不会多出一套附件卡），回原因。
        只有附件没有话时不问：放附件卡碰不到输入框，什么都丢不了。

        **库里的文件**（资源页复制来粘进首页的，{id, name}，2026-10-13）本来就登记着，没有卡片要选：
        记成这一回的文件（`on_library_files_dropped`），话照常发出去。
        """
        why = _chat_hidden_said()
        if why:                                  # 岗位用不了明言AI（2026-11-02）：话留在首页框里、说原因
            return why + "。"
        self._bring_forward()
        files = [dict(p) for p in (paths or []) if isinstance(p, dict)]
        paths = [str(p) for p in (paths or []) if p and not isinstance(p, dict)]
        self.open_ai_panel(focus=False)
        if paths:
            if text and text.strip():
                why = self._chat.refusal_reason()
                if why:
                    self._footer.notice(why)
                    return why
            if files:
                self._chat.on_library_files_dropped(files)
            self._chat.offer_files(paths)
            if not (text and text.strip()):
                return ""
            said = self._chat.submit(text)
            if said:
                self._footer.notice(said)
            return said
        if files:
            if text and text.strip():
                why = self._chat.refusal_reason()
                if why:
                    self._footer.notice(why)
                    return why
            self._chat.on_library_files_dropped(files)
            if not (text and text.strip()):
                return ""
        said = self._chat.submit(text)
        if said:
            self._footer.notice(said)
        return said

    def give_files_to_ai(self, rows=(), paths=()) -> str:
        """各页文件右键「发送到 ▸ 明言AI」（2026-12-07 第 9 条：文件在应用里来回转）：右半边明言AI 打开，
        库里的文件（{id, name}）记成这一回放进来的文件、不再登记；本机文件出卡片让人定（同拖进对话）。
        不替人发话。返回中文一句话。"""
        why = _chat_hidden_said()
        if why:                                  # 岗位用不了明言AI（2026-11-02）
            return why + "。"
        files = [dict(r) for r in rows or () if isinstance(r, dict)]
        local = [str(p) for p in paths or () if p and not isinstance(p, dict)]
        if not files and not local:
            return "没有交给明言AI 的文件。"
        self._bring_forward()
        self.open_ai_panel(focus=False)
        put = self._chat.on_library_files_dropped(files) if files else 0
        if local:
            self._chat.offer_files(local)
        n = int(put or 0) + len(local)
        return f"已把 {n} 份文件交给明言AI。" if n else "文件没有交给明言AI。"

    def expand_to_ai(self, text: str, paths=()) -> str:
        """首页会话框右上角「展开」：去明言AI 页接着写（话与附件带过去，不发）。

        返回空串 = 带过去了（首页可以清框）；否则是为什么没带（复核 #3 / #15，同 `submit_to_ai`
        那条：填之前先问对话接不接得住，接不住就一样都不带、哪儿都不去，原因写进底栏；AI 栏没开
        就在右边打开，人看得见它正在回答、或者输入框里那半句，好去处理）。
        """
        why = _chat_hidden_said()
        if why:                                  # 岗位用不了明言AI（2026-11-02）
            return why + "。"
        self._bring_forward()
        files = [dict(p) for p in (paths or []) if isinstance(p, dict)]
        paths = [str(p) for p in (paths or []) if p and not isinstance(p, dict)]
        if text and text.strip():
            why = self._chat.refusal_reason()
            if why:
                if self.chat_mode() == "closed":      # 借在浮窗里、已经开着的都不动它
                    self.open_ai_panel(focus=False)
                self.show_status(why)
                return why
        self._go("chat")
        if files:
            self._chat.on_library_files_dropped(files)
        if paths:
            self._chat.offer_files(paths)
        if text:
            self._chat.prefill_input(text)
        return ""

    def show_status(self, text: str) -> None:
        self._footer.set_status(text)

    # ------------------------------------------------------------ 快速跳转（Ctrl+K）

    def _switcher_pages(self) -> list:
        # 岗位用不了的页不列（2026-11-02，`bll/auth/features`；deliver / excel / about 这几个别名它自己认）
        from bll.auth import features

        return [(k, t, a, w) for k, t, a, w in _SWITCHER_PAGES if k in self._pages and features.page_allowed(k)]

    def open_switcher(self) -> str:
        """侧栏「搜索」/ Ctrl+K：弹快速跳转，选了哪条就去哪儿。返回一句中文结果。"""
        from ui.widgets.quick_switcher import QuickSwitcher

        dlg = QuickSwitcher(self, pages=self._switcher_pages(), run_search=self._exec_dialogs)
        dlg.move(self.geometry().center().x() - dlg.sizeHint().width() // 2,
                 self.geometry().top() + T.px(80))
        if not self._exec_dialogs:
            self._last_switcher = dlg          # 测试拿去看，不 exec（模态会卡死离屏）
            return ""
        dlg.exec()
        # 收养还没跑完的查询线程：Python 这边攥着引用，关窗口时等它们（复核 #29）。
        # 早先收养的、已经跑完的先放掉，免得这张单子只进不出
        self._adopted_workers = [w for w in self._adopted_workers if self._still_running(w)]
        self._adopted_workers.extend(dlg.adopt_workers(self))
        hit = dlg.choice()
        dlg.deleteLater()
        if hit is None:
            return ""
        if hit.page:
            # 「页面」那一组的条目不带参数（`bll.search.quick.match_pages`），「关于」这类并进别处的
            # 页面由 `_human_target` 改道（落到设置页的「关于」一组，同头像菜单与侧栏右键）
            said = self._go(*self._human_target(hit.page, dict(hit.params)))
            self._footer.set_status(said)
            return said
        if hit.ask:
            self._ask_ai(hit.ask)
            return f"已把「{hit.title}」填进{AI_NAME}的输入框"
        return ""

    @staticmethod
    def _still_running(worker) -> bool:
        """收养来的线程还在跑没有。已经被 Qt 释放了（跑完自己 deleteLater）当没在跑。"""
        try:
            return bool(worker.isRunning())
        except RuntimeError:
            return False

    # ------------------------------------------------------------ 侧栏与头像

    def _on_account_action(self, action: str) -> None:
        if action == "account":
            self._go("settings", {"focus": "account"})
        elif action == "about":
            # 2026-09-24 并页：关于是设置页的一组 → _go("settings", {"focus": "about"})
            self._go(*self._human_target("about"))
        elif action == "update":
            # 头像菜单「检查更新」（2026-10-11）：不看到没到点、不看「稍后」，结果写底栏
            self._update_ctl.check_now()
        elif action == "avatar":
            self._change_avatar()
        elif action == "avatar_reset":
            self._reset_avatar()
        elif action == "background":
            said = self.go_background()
            if said:
                self.show_status(said)
        elif action == "exit":
            self._confirm_exit()

    def _change_avatar(self) -> None:
        """头像菜单「更换头像…」（2026-10-21 用户：「让用户可以自己更改头像」）：从电脑上挑一张图，
        `bll.avatar` 摆正、裁方、缩小存进本机数据盘（按公司 + 账号分开），侧栏当场换上；结果一句写底栏。
        图在界面线程上处理：读之前先看像素数，太大的不读；JPEG 按缩小的分辨率解，一张手机照片零点几秒。"""
        from PySide6.QtWidgets import QFileDialog

        from bll import avatar

        key = avatar.current_key()
        if not key:
            self._footer.notice("没有登录，没有换头像。")
            return
        path, _flt = QFileDialog.getOpenFileName(self, "更换头像", "",
                                                 avatar.IMAGE_FILTER + ";;所有文件 (*)")
        if not path:
            return
        _ok, said = avatar.save(path, key)
        self._footer.notice(said)
        self._sidebar.refresh_identity()      # 只换侧栏那块：账号没变，各页不用跟着刷

    def _reset_avatar(self) -> None:
        """头像菜单「恢复默认头像」：删掉换过的那张，侧栏回到名字的第一个字。"""
        from bll import avatar

        _ok, said = avatar.clear(avatar.current_key())
        self._footer.notice(said)
        self._sidebar.refresh_identity()      # 只换侧栏那块：账号没变，各页不用跟着刷

    def _on_link(self, key: str) -> None:
        """侧栏外部入口（2026-10-15「ERP」）：交给 bll 去开那个程序，结果一句写底栏。"""
        if key != "erp":
            return
        from bll import erp_web

        try:
            _ok, said = erp_web.open_erp()
        except Exception as exc:  # noqa: BLE001 - 开不了外部程序不该拦住界面
            from bll.errtext import said as human

            said = f"没打开 ERP：{human(exc)}"
        self._footer.notice(said)

    def _sync_admin_items(self) -> None:
        """「权限管理」只给用公司账号登录的管理员摆（2026-11-01；建窗口时、身份刷新后各看一次，只读本机凭证不联网）。"""
        from activity.access_activity import is_admin

        try:
            show = is_admin()
        except Exception:  # noqa: BLE001 - 判不出来就不摆
            show = False
        self._sidebar.set_item_visible("access", show)
        # 「外协管理」只给有「外发给外协」能力的人（2026-11-02 外协；外协人员自己恒没有）
        from activity.outsource_activity import can_share

        try:
            share = can_share()
        except Exception:  # noqa: BLE001 - 判不出来就不摆
            share = False
        self._sidebar.set_item_visible("outsource", share)

    def _sync_links(self) -> None:
        """「ERP」只在本厂资料写了 ERP 地址、**且**这个岗位用得了它时才摆（建窗口时、身份刷新后各看一次；
        只读本机那份配置，不联网；岗位那一半 2026-11-02，`bll/auth/features` 的 `erp`）。"""
        try:
            from bll import erp_web
            from bll.auth import features

            show = bool(erp_web.configured_url()) and features.allowed("erp")
        except Exception as exc:  # noqa: BLE001 - 本厂资料读不出就当没配
            print(f"[main] 读本厂资料里的 ERP 地址出错：{exc!r}", file=__import__("sys").stderr, flush=True)
            show = False
        self._sidebar.set_link_visible("erp", show)

    # ------------------------------------------------------------ 按岗位开门关门（2026-11-02）

    def _pick_start_page(self) -> str:
        """启动 / 关掉最后一签时落在哪一页：首页，岗位用不了首页就是他能用的第一页（`features.first_page`，目录先后；
        `kb` 这类别名落到它住的那一页）。"""
        from activity.ui_actions import open_page_target
        from bll.auth import features

        try:
            key = features.first_page()
        except Exception:  # noqa: BLE001 - 判不出来就照旧首页
            key = "home"
        target, _extra = open_page_target(key)
        if target in self._pages:
            return target
        return "home" if "home" in self._pages else "orders"

    def _sync_feature_items(self, *, initial: bool = False) -> None:
        """按岗位把用不了的功能从壳层上拿掉（2026-11-02，用户「若是有些功能不被允许使用，那么用户的界面上根本就不显示」；
        判据只在 `bll/auth/features`）：侧栏上每一项按 `page_allowed` 摆 / 藏（只给管理员的那几项另有门 `_sync_admin_items`），
        标题栏「明言AI」那颗键、启动页跟着换；已经开着的页签里有用不了的页就关掉（`close_tab` 那条路），
        拎在单独窗口里的收回并关窗，分屏副格里的收掉，当前页用不了就落到 `_start_page`。
        `initial=True`（建窗口）只摆不切：那时一页都没进过门，切页会去碰库。"""
        from activity.nav_map import ADMIN_KEYS
        from bll.auth import features

        from activity.shop_activity import shop_visible

        sidebar = self._sidebar
        for key in list(sidebar.buttons):
            if key in ADMIN_KEYS:
                continue
            # 「车间」另不给外协人员摆（2026-12-02：外协进来 bll 也拦，侧栏上干脆不摆）
            shown = shop_visible() if key == "shop" else features.page_allowed(key)
            sidebar.set_item_visible(key, shown)
        self._start_page = self._pick_start_page()
        chat_ok = features.page_allowed("chat")
        header = getattr(self, "_content_header", None)
        if header is not None:
            header.set_chat_allowed(chat_ok)
        if initial:
            self._open_tabs[:] = [self._start_page]
            return
        if not chat_ok:
            # 明言AI 用不了：正开着的 AI 栏、占满工作区的对话、借在眼睛小窗里的都收起
            self._return_dock_for("chat")
            if self.is_chat_page() or self.is_chat_open():
                self.hide_ai_panel()
        for key in list(self._windows):
            if not features.page_allowed(key):
                self._return_page(key)
        ctl = getattr(self, "_split_ctl", None)
        split_key = ctl.split_key() if ctl is not None else ""
        if split_key and not features.page_allowed(split_key):
            ctl.unsplit("primary")
        # 先把人从用不了的那一页上挪开，再关它的签：反过来 `close_tab` 会先落到邻居上，而邻居可能也是用不了的一页
        # （进一次门就是白取一遍数，还是一页他根本不该看见的）
        current = self.current_page_key()
        if current and not features.page_allowed(current):
            self._go(self._start_page)
        for key in list(self._open_tabs):
            if not features.page_allowed(key):
                self.close_tab(key)
        self._sync_tabs()
        self._sync_chrome_state()

    def _load_sidebar_timing(self) -> None:
        """侧栏鼠标展开 / 收起的三个时长：**读一次交给侧栏**（建窗口时、界面配置重载时各一次），
        resize 与每次悬停都不读盘（2026-09-24 对抗式复核 #42 那条口径：拖一下窗口边不该是几十次读盘）。
        读不成数退回缺省、越界夹进 `SIDEBAR_INT_LIMITS`。"""
        try:
            from bll.config import load_ui_config

            section = (load_ui_config() or {}).get("sidebar") or {}
        except Exception:  # noqa: BLE001 - 配置读不出按缺省摆
            section = {}
        if not isinstance(section, dict):
            section = {}
        picked = {}
        for key, default in SIDEBAR_DEFAULT.items():
            lo, hi = SIDEBAR_INT_LIMITS[key]
            try:
                value = int(section.get(key, default))
            except (TypeError, ValueError, OverflowError):
                value = default
            picked[key] = min(hi, max(lo, value))
        self._sidebar.set_timing(picked["expand_delay_ms"], picked["collapse_delay_ms"],
                                 picked["animation_ms"])

    def _place_sidebar(self, *_args) -> None:
        """把侧栏摆在 central 的左上角、盖在最上面：宽是它自己的（图标轨 / 展开 / 动画途中），
        高是整个 central。resize、第一次露面、侧栏每一帧宽度变化、窗口状态变化都走这里。

        按 central 的**内容矩形**摆（2026-09-28）：Win10 / Win7 不最大化时窗框给 #shellRoot 留了 1px
        画窗边（`window_chrome` 的 chromeBorder），按 (0, 0) 摆的话侧栏会把左、上、下三条边盖掉。
        离屏与 Win11 那 1px 是 0，结果与原先逐像素相同。"""
        sidebar = getattr(self, "_sidebar", None)
        central = self.centralWidget()
        if sidebar is None or central is None:
            return
        area = central.contentsRect()
        sidebar.setGeometry(area.x(), area.y(), sidebar.width(), area.height())
        sidebar.raise_()

    @staticmethod
    def _above_sidebar_search(sidebar, pos) -> bool:
        """侧栏本身那一块里，只有搜索框以上那一截（标志那一行和它四周的留白）算拖窗的地方。"""
        search = getattr(sidebar, "_search", None)
        return search is not None and pos.y() < search.geometry().top()

    # ------------------------------------------------------------ 眼睛助手
    #
    # 2026-09-25（P7）起眼睛、四个泡、小窗口的逻辑全在 `activity/eye_controller.py`（D12），
    # 这里只留壳层自己要调的三个：设置页改了开关后重摆（`eye_reload_handler`）、对话页换状态外圈
    # （`eye_state_handler`）、去某一页之前把小窗借走的控件还回来。点眼睛 / 点泡 / 右键菜单 / 回到工作台
    # 那四个一行转调 2026-10-04 卡顿与瘦身第五波删了：眼睛的信号接的是控制器自己的方法，那四个只剩用例在调，
    # 用例改成直接调 `win._eye_ctl.on_eye_clicked()` 这些。

    def _load_eye_position(self) -> None:
        """读配置摆好眼睛（可重入：设置页改了开关后再调一次即可生效）。"""
        self._eye_ctl.load_position()

    def set_eye_state(self, state: str) -> None:
        """AI 忙/闲/出错时换眼睛的状态外圈。对话页经 `eye_state_handler` 调它。"""
        ctl = getattr(self, "_eye_ctl", None)
        if ctl is not None:
            ctl.set_state(state)

    def _return_dock_for(self, key: str) -> None:
        """有人要去某一页：这一页的控件正被眼睛的小窗借着的话，先还回去。"""
        ctl = getattr(self, "_eye_ctl", None)
        if ctl is not None:
            ctl.return_dock_for(key)

    def _park_chat_column(self, mode_before: str) -> None:
        """对话被小窗借走了：记下它原来摆在哪儿，右边那一格（空壳）收起来。"""
        if self._chat_docked_mode is None:
            self._chat_docked_mode = mode_before if mode_before != "dock" else "closed"
        self._work_cell.setVisible(True)
        self._chat_holder.setVisible(False)
        self._split.setSizes([self._split_total(), 0])
        self._content_header.set_chat_open(False)
        self._sidebar.set_current(self.active_page_key())
        # 面板头换成小窗那一套：「收起」收的是小窗、多一颗「在工作台打开」。
        # 不换的话它还是 panel 那一套，「收起」去收一个此刻本来就藏着的右栏——点了什么都不发生
        self._chat.set_host_mode("dock")

    def _unpark_chat_column(self) -> None:
        """小窗收了、对话还回来了：**只补对话那一格**，照它原来的样子摆回去。"""
        mode = self._chat_docked_mode
        self._chat_docked_mode = None
        if mode == "panel":
            self.open_ai_panel(focus=False)
        elif mode == "page":
            self.show_chat_page(focus=False)
        else:
            self._sync_chrome_state()

    def _on_chat_collapse(self) -> None:
        """对话面板头的「收起」：借在小窗里时收那扇小窗（对话照借之前的样子还回来），否则收右栏。"""
        if self.chat_mode() == "dock":
            self._dock.close_dock()
            return
        self.hide_ai_panel()

    def _on_chat_open_full(self) -> None:
        """小窗里对话面板头的「在工作台打开」：与整理 / 核对小窗页头那一颗走同一条路。"""
        if self.chat_mode() == "dock":
            self._dock.close_dock()
            self._eye_ctl.on_dock_open_page("chat")

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        # 侧栏是盖在内容列上的浮层，不在布局里：窗口一变就按 central 的新高度重摆它
        # （2026-09-27 之前这里是「窗口太窄自动收成图标轨」，随鼠标展开一起退休了）。
        # 眼睛与小窗 2026-09-25 起按屏幕摆，不再跟着主窗口的大小走
        self._place_sidebar()
        self._place_back_fab()

    def back_fab_region(self):
        """返回圆钮摆在哪一格里（正文坐标的矩形）：明言AI 占满工作区时是对话那一格，别的时候是工作区
        （AI 半屏开着时是左边那一格，分屏时是两格合起来）。"""
        from PySide6.QtCore import QRect

        cell = self._chat_holder if self.is_chat_page() else self._work_cell
        top_left = cell.mapTo(self._body, QPoint(0, 0))
        return QRect(top_left, cell.size())

    def _place_back_fab(self) -> None:
        """返回圆钮摆到眼前那一格的右下角，往上让开当前页自己的底部控件（`back_fab_lift`，对话页是输入框），
        再让开那个角上露着的键 / 下拉 / 输入框（2026-11-16，`back_fab.obstacles` / `clear_top`）。"""
        fab = getattr(self, "_back_fab", None)
        if fab is None:
            return
        from PySide6.QtCore import QRect

        from ui.widgets.back_fab import CLEAR_GAP, MARGIN, clear_top, obstacles

        region = self.back_fab_region()
        page = self._chat if self.is_chat_page() else self._pages.get(self.active_page_key() or "")
        try:
            lift = int(page.back_fab_lift()) if page is not None else 0
        except Exception:  # noqa: BLE001 - 页面量不出来就不让，别让一颗返回键拖垮整个壳
            lift = 0
        gap = T.px(MARGIN)
        x = max(region.left(), region.right() + 1 - gap - fab.width())
        y = max(region.top(), region.bottom() + 1 - gap - lift - fab.height())
        # 圆钮从这儿往上能挪到的那一整条（同宽、到这一格顶上）里的键都量一遍：让开一颗，上面可能还摞着一颗
        lane = QRect(x, region.top(), fab.width(), y + fab.height() - region.top())
        found = obstacles(page, self._body, lane, skip=fab)
        y = clear_top(QRect(x, y, fab.width(), fab.height()), [r for _w, r in found],
                      T.px(CLEAR_GAP), region.top())
        watch = getattr(self, "_fab_obstacle_watch", None)
        if watch is not None:
            watch.watch(w for w, _r in found)
            self._watch_page_switches(page)
        fab.move(x, y)
        if fab.isVisible():
            fab.raise_()

    def _watch_page_switches(self, page) -> None:
        """当前页里的页签 / 栈换了一面（权限管理的人员 / 岗位 / 文件夹），底下的键跟着换了：排到下一轮再摆一次圆钮。
        每个栈只接一次（动态属性记着）。"""
        if page is None:
            return
        from PySide6.QtWidgets import QStackedWidget, QTabWidget

        try:
            for w in page.findChildren(QStackedWidget) + page.findChildren(QTabWidget):
                if not w.property("backFabWatched"):
                    w.setProperty("backFabWatched", True)
                    w.currentChanged.connect(lambda _i: self._fab_soon.start())
        except RuntimeError:
            pass

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        # 第一次露面 central 才有真正的高度，浮着的侧栏按它摆一次
        self._place_sidebar()
        self._place_back_fab()
        # 从后台运行回来（2026-11-23）：哪条路把窗口显示出来都算，先清记号、把一起收起来的单独窗口摆回去
        if self.in_background():
            self._back_from_background()
        # 主窗口第一次露面，眼睛才出来；从最小化还原时半屏对话交还窗里（D6）
        ctl = getattr(self, "_eye_ctl", None)
        if ctl is not None:
            ctl.on_main_window_state_changed()
        tour = getattr(self, "_tour_ctl", None)
        if tour is not None:
            tour.on_window_state_changed()

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            # 最大化键的图形与 1px 窗边由窗框自己跟（它是这扇窗的事件过滤器，比这里先看到这一下）；
            # 窗边一开一关 central 的内容矩形差 1px，浮着的侧栏按新的重摆一次；分屏时的下限把窗边算在里面，
            # 也跟着重算（最大化时分的屏、还原回来窗边多出 2px，不重算两格就各少 1px）
            self._place_sidebar()
            self._sync_min_width()
            ctl = getattr(self, "_eye_ctl", None)
            if ctl is not None:
                ctl.on_main_window_state_changed()
            tour = getattr(self, "_tour_ctl", None)
            if tour is not None:
                tour.on_window_state_changed()

    def nativeEvent(self, event_type, message):  # noqa: N802 - Qt 的名字
        """Windows 的原生消息交给窗框（`WM_NCCALCSIZE` / `WM_NCHITTEST` 这几条它替 Windows 答）。
        建窗过程中就会有消息进来，那时 `_chrome` 还没有：先问一句在不在。离屏平台一条都不会来。"""
        chrome = getattr(self, "_chrome", None)
        r = chrome.native_event(event_type, message) if chrome is not None else None
        return r if r else (False, 0)

    def title_bar(self) -> TitleBar:
        """顶上那条自绘标题栏（自检、用例、Win7 排查按它找三颗窗口键）。"""
        return self._title_bar

    def chrome(self) -> FramelessChrome:
        """装在这扇窗上的窗框（最小化 / 最大化-还原 / 像标题栏那样关 / 从客户区拖窗）。"""
        return self._chrome

    # ------------------------------------------------------------ 主题

    def refresh_theme(self) -> None:
        """主题（深/浅、字号）改完之后调一次。

        QSS 与 QPalette 由 `reload_app_styles` 负责，但**画出来的东西 QSS 管不着**——侧栏的 logo、
        搜索框、头像，都要重画。设置页改外观后走这个入口。

        2026-10-04（卡顿与瘦身 W17）：这里不再对本窗与单独开着的窗口 `refresh_style_tree`——
        `app.setStyleSheet` 已经把每个活着的控件（含单独的窗口）重抛光过一遍，再来一遍只是把约
        2100 个控件多抛光一次（见 ui/styles/loader.py 文件头）。
        """
        # 界面配置刚重载过：侧栏的三个时长也重读一次（悬停与 resize 只用交进去的数，复核 #42 那条口径）
        self._load_sidebar_timing()
        # 图标轨的宽度跟字号走：空位与浮着的侧栏一起按新字号重设，内容列才不会和侧栏错开一截
        self._sidebar_seat.setFixedWidth(T.sider_width)
        # 主窗口下限也跟着字号与图标轨宽走（分屏开着时按两格算）；两格之间那道分隔条跟着量
        self._split_ctl.refresh_theme()
        self._sync_min_width()
        self._sidebar.refresh_theme()
        self._place_sidebar()
        # 眼睛那几扇是桌面上的顶层窗，不在这棵树里：换了字号要按新字号量一次（颜色画的时候现取）
        self._eye_ctl.refresh_theme()

    # ------------------------------------------------------------ 阶段

    #: 后台算阶段 / 底栏统计（2026-10-04 卡顿与瘦身 W04，见 `activity/stage_refresh.py` 文件头）：
    #: 正在跑的那一趟、跑着时又来了请求（跑完再来一趟）、序号（晚回来的旧结果不许盖掉新的）
    _stage_worker = None
    _stage_rerun = False
    _stage_seq = 0
    _stages_applied_seq = 0
    _stats_applied_seq = 0

    def _mark_folders_dirty(self) -> None:
        """首页的订单文件夹要知道「库里的东西变了」——**同步**标，下次进首页才会重列。"""
        orders = self._pages.get("orders")
        mark = getattr(orders, "mark_folders_dirty", None)
        if callable(mark):
            mark()

    def _request_stage_refresh(self, mark_dirty: bool = True) -> None:
        """某页报「阶段变了」：标首页文件夹（同步），阶段角标 / 待办 / 底栏统计交给后台那一趟。

        一次只跑一趟；跑着时又来了请求只记一笔，跑完再来**一趟**（一阵子报五次，最多两趟）。
        测试缝 / 自检 / 截图时当场同步算（`stage_refresh.run_inline`），与原来 `_on_stage_changed` 一字不差。
        `mark_dirty=False` 只给开机那一下用（`main._first_enter`）：首页刚列过文件夹，库里什么都没变，
        标脏的话人第一次回首页就要在界面线程上再列一遍（2026-10-04 W04 复核）。信号 `stage_changed`
        不带参数，走缺省值，照旧标。
        """
        from activity import stage_refresh

        if stage_refresh.run_inline():
            self._on_stage_changed(mark_dirty=mark_dirty)
            return
        if mark_dirty:
            self._mark_folders_dirty()
        if self._stage_worker is not None:
            self._stage_rerun = True
            return
        self._start_stage_worker()

    def _start_stage_worker(self) -> None:
        from activity.stage_refresh import StageRefreshWorker

        self._stage_rerun = False
        worker = StageRefreshWorker(_take_stage_seq(self), self)   # 以窗口为父：关窗时 stop_child_threads 等它
        worker.done.connect(self._apply_stage_refresh)
        worker.finished.connect(self._on_stage_worker_finished)
        self._stage_worker = worker
        worker.start()

    def _on_stage_worker_finished(self) -> None:
        worker, self._stage_worker = self._stage_worker, None
        if worker is not None:
            try:
                worker.wait()           # finished 排队送到时线程可能还没完全退出；没退出就 deleteLater 会崩
                worker.deleteLater()
            except RuntimeError:
                pass
        if self._stage_rerun:
            self._start_stage_worker()

    def _apply_stage_refresh(self, seq: int, snap) -> None:
        """后台那一趟的结果（界面线程上）：比已经摆上去的旧就扔掉，否则照同步那条的口径摆。"""
        if getattr(snap, "unreachable", False):
            if seq > self._stages_applied_seq:
                _notice_stages_unreadable(self, snap.reason)
            if seq > self._stats_applied_seq:
                self._stats_applied_seq = seq
                self._say_db_unreachable(snap.reason)
            return
        if snap.states is not None and seq > self._stages_applied_seq:
            self._stages_applied_seq = seq
            self._apply_stage_states(snap.states)
        if snap.stats is not None and seq > self._stats_applied_seq:
            self._stats_applied_seq = seq
            self._footer.set_stats(snap.stats)
            _clear_db_down_status(self)

    def _on_stage_changed(self, mark_dirty: bool = True) -> None:
        """某页改了会影响阶段完成度的数据 → 重算阶段并刷底栏。

        **只开一条连接**（2026-09-25 切页卡顿那一轮）：原先阶段与底栏统计各开各的，导入一份文件
        就是两次连库；公司库一次连接几百毫秒。连不上时两边各按自己的说法说（角标那句进底栏的提示，
        统计那句写在底栏上并指去登录）。首页的订单文件夹也要知道「库里的东西变了」（`mark_folders_dirty`）
        ——下次进首页才会重列，不然它照上一次列的摆。`mark_dirty=False` 见 `_request_stage_refresh`。
        """
        if mark_dirty:
            self._mark_folders_dirty()
        try:
            from bll.store import db

            conn = db.connect()
        except OSError as exc:
            _notice_stages_unreadable(self, exc)
            self._stats_applied_seq = _take_stage_seq(self)
            self._say_db_unreachable(exc)
            return
        except Exception:  # noqa: BLE001 - 导航辅助失败不打断主流程
            return
        try:
            self._refresh_stages(conn=conn)
            self.refresh_footer_stats(conn=conn)
        finally:
            conn.close()

    def _refresh_stages(self, conn=None) -> None:
        """从库里重算阶段状态。**只读**——界面永远不写阶段状态。

        读库失败时保持原样并不弹错：阶段角标是导航辅助，不该因为库暂时打不开就
        拦住整个界面（真打不开库时，页面自己会说人话）。
        `conn` 给了就用给的（调用方开、调用方关），没给就自己开一条、自己关。
        **建窗口不调它**（2026-09-25）：第一次算阶段由 `main.py` 在首页进门之后发起，
        离屏测试与自检建窗口时不许连库。
        """
        own = conn is None
        if own:
            try:
                from bll.store import db

                conn = db.connect()
            except OSError as exc:
                _notice_stages_unreadable(self, exc)
                return
            except Exception:  # noqa: BLE001 - 导航辅助失败不打断主流程
                return
        seq = _take_stage_seq(self)
        try:
            from bll.workflow.stages import stage_states

            states = stage_states(conn)
        except Exception:  # noqa: BLE001
            return
        finally:
            if own:
                conn.close()

        # 同步这一趟比还在后台跑的那趟新：那趟晚回来时按序号扔掉（W04）
        if seq > getattr(self, "_stages_applied_seq", 0):
            self._stages_applied_seq = seq
        MainWindow._apply_stage_states(self, states)      # 有用例拿只带几个属性的假对象当 self 调

    def _apply_stage_states(self, states) -> None:
        """把算好的阶段状态摆到侧栏角标上（同步那条与后台那趟共用）。2026-10-12 起不再喂首页待办栏
        （「单子卡在哪一步」拿掉了，做完了还反复提醒）；顺带让会后待办按节流刷一次——没登录 / 断网时它只记一句"""
        self._sidebar.set_states(states)
        feed = getattr(self, "_todo_feed", None)
        if feed is not None:
            try:
                feed.refresh_meetings()
            except Exception as exc:  # noqa: BLE001 - 待办栏刷不出来不该拦住阶段角标
                import sys

                print(f"[main] 待办栏刷新出错：{type(exc).__name__}: {exc}", file=sys.stderr, flush=True)

    # ------------------------------------------------------------ 文件补传上云

    #: 开窗之后隔多久开始补传（毫秒）。让界面先画完，别跟启动抢 IO。
    _SWEEP_DELAY_MS = 4000

    def start_blob_sweep(self) -> None:
        """把还没上云的文件本体补传到 OSS。跑在工作线程，不打扰人。

        为什么要在这儿兜一道（2026-09-12 用户「所有的文件没有都上传到 oss，导致 AI 读不了」）
        ----------------------------------------------------------------------------
        ERPF 自己导入的文件，在 `importer._upload_to_cloud` 那一步就传了——实查 85 份里
        75 份有 `oss_key`，这条路是通的。**漏的是绕过 ERPF 写库的那些**：插件
        erp-assistant 用 Node + mysql2 直连 `erpf_files`，文件放在若依那个公共读桶上，
        `src_path` 记的是一条 URL；ERPF 这边既没有本体也没有 `oss_key`，
        `blobs.ensure_local` 就只能回答「本机没有、云端也没有备份」，AI 自然读不了。
        这类行永远不会经过 ERPF 的导入口，只能定期扫一遍补上。

        三条口径：
        - **静悄悄**：没有待传的就什么都不说；传成了只记日志。**只有传不上去才在底栏报警**。
        - **不拦启动**：延后几秒、在工作线程里跑，失败只记一笔，绝不弹窗。
        - **只有真正启动那条路会调它**（`main.py` 里 `window.show()` 之后），自检、截图、
          离屏测试都碰不到。
        """
        if getattr(self, "_sweep_worker", None) is not None:
            return                      # 上一轮还在跑，这一轮跳过（别叠着传同一批）
        self._sweep_worker = _BlobSweepWorker(self)
        self._sweep_worker.done.connect(self._on_blob_sweep_done)
        self._sweep_worker.finished.connect(self._clear_sweep_worker)
        self._sweep_worker.start()
        self._arm_sweep_timer()

    #: 隔多久再扫一遍（毫秒）。开机扫一次不够：插件是随时往 `erpf_files` 里写的。
    _SWEEP_INTERVAL_MS = 30 * 60 * 1000

    def _arm_sweep_timer(self) -> None:
        """装一个只装一次的周期计时器。**发起权仍在 main.py**。"""
        if getattr(self, "_sweep_timer", None) is not None:
            return
        from PySide6.QtCore import QTimer

        timer = QTimer(self)            # 父对象是窗口：窗口一析构它跟着走，不会打在野指针上
        timer.setInterval(self._SWEEP_INTERVAL_MS)
        timer.timeout.connect(self.start_blob_sweep)
        timer.start()
        self._sweep_timer = timer

    def _clear_sweep_worker(self) -> None:
        self._sweep_worker = None

    def _on_blob_sweep_done(self, ok: int, bad: int, said: str, failed: str = "") -> None:
        if bad:
            # 传不上去要让人看见：AI 读不到文件的根因就在这儿。`bad` 只数这台电脑本来能传、却没传成的
            # （别的电脑登记、本体不在这台上的不算，`blobs.upload_pending`，2026-11-23）
            self._footer.set_alarm(True, said)
        elif failed:
            # 这一轮没跑成（多半是没登录、连不上库）：**不清也不置**。别当「没有失败」把上一轮的红清掉
            # （2026-09-15）；也不为它变红（2026-11-23 用户「客户端底部一直标红」）——连不上库这件事底栏右边
            # 本来就写着「公司数据库未连接」、点了去设置页，再红一条是同一件事说两遍，而且登录之前一直红着
            print(f"[main] {failed}", file=__import__("sys").stderr, flush=True)
        elif ok:
            # **传成了要把红清掉**：原先只置不清，一次失败底栏红到重启（2026-09-15）
            self._footer.set_alarm(False)
            print(f"[main] {said}", file=__import__("sys").stderr, flush=True)
        else:
            self._footer.set_alarm(False)      # 没待传的也算「没有失败」

    # ------------------------------------------------------------ 身份与底栏

    # ---------------------------------------------------------------- 更新公告（2026-12-07）

    def _sync_notice(self) -> None:
        """标题栏「公告」的红点：这一版的公告这个人还没看过就挂上（`bll/release_notes.unseen`；AUTO 关着恒不挂）。"""
        btn = getattr(self, "_notice_btn", None)
        if btn is None:
            return
        try:
            from bll import release_notes
            from bll.onboarding.seen import current_user

            btn.set_unread(bool(release_notes.unseen(current_user())))
        except Exception as exc:  # noqa: BLE001 - 红点判不出不该拦住界面
            print(f"[release_notes] 判不出看过没有：{exc!r}", file=__import__("sys").stderr, flush=True)

    def show_release_notes(self, *, auto: bool = False) -> bool:
        """开公告窗。`auto`（启动时那一下）：这个人没看过的一节都没有、新手引导正在冒、窗口没露面就不开。
        关窗就记这个人看过这一版（`release_notes.mark_seen`），红点跟着拿掉。回开没开。"""
        from bll import release_notes
        from bll.onboarding.seen import current_user
        from ui.widgets.release_notes_dialog import ReleaseNotesDialog

        user = current_user()
        fresh = release_notes.unseen(user)
        if auto:
            tour = getattr(self, "_tour_ctl", None)
            if not fresh or self.isHidden() or (tour is not None and tour.busy()):
                return False
        dlg = ReleaseNotesDialog(release_notes.shown_sections(), parent=self)
        if self._exec_dialogs:
            dlg.exec()
        release_notes.mark_seen(user)
        dlg.deleteLater()
        self._sync_notice()
        return True

    def show_release_notes_if_new(self) -> None:
        """真正启动那条路首页摆出来之后调（`main._first_enter`）：升级之后第一次打开弹一次。"""
        try:
            self.show_release_notes(auto=True)
        except Exception as exc:  # noqa: BLE001 - 公告弹不出来不拦启动，红点照挂
            print(f"[release_notes] 弹不出公告：{exc!r}", file=__import__("sys").stderr, flush=True)

    def refresh_identity(self) -> None:
        """侧栏头像块刷一次。设置页登录/登出之后调它，免得人要重启才看得到变化。"""
        try:
            self._sidebar.refresh_identity()
        except Exception:  # noqa: BLE001 - 头像块刷不出来不该拦住主流程
            pass
        # 登录 / 刷新配置会换掉本厂资料（按公司下发）：ERP 地址可能刚到、也可能换了公司没了（2026-10-15）
        self._sync_links()
        # 换了人：「权限管理」只给管理员摆（2026-11-01）
        self._sync_admin_items()
        # 换了人 / 换了岗位：用不了的功能从壳层上拿掉、启动页重算（2026-11-02）
        try:
            self._sync_feature_items()
        except Exception as exc:  # noqa: BLE001 - 开门关门出错不该拦住换账号那一串
            print(f"[main] 按岗位开门关门出错：{exc}", file=__import__("sys").stderr, flush=True)
        # 新手引导的看过记录按账号记（2026-10-11）：没登录时看过的算到刚登录的账号头上
        tour = getattr(self, "_tour_ctl", None)
        if tour is not None:
            tour.on_identity_changed()
        # 更新公告看过没有也按账号记（2026-12-07）：换了人红点重算
        self._sync_notice()
        # 车间的定时同步记着「这个账号不是排单的人」（2026-12-02）：换了人重新判
        shop = getattr(self, "_shop_board", None)
        if shop is not None:
            shop.on_identity_changed()
        # 客户 / 会话记录两页的数据是按账号取的（2026-09-25 P8a）：换了人、登出了，
        # 手上那份是上一个人的，要清掉重取。有这个方法的页才调；一页出错不拦别的页
        for page in list(self._pages.values()):
            hook = getattr(page, "on_identity_changed", None)
            if callable(hook):
                try:
                    hook()
                except Exception as exc:  # noqa: BLE001
                    print(f"[main] {type(page).__name__}.on_identity_changed 出错：{exc}",
                          file=__import__("sys").stderr, flush=True)
        # 会后待办也是按账号取的：账号真换了才清掉重取（这条每次进设置页都会走，不许一律强制——
        # 那样进一次设置页就打一轮 1 + 30 次请求）；没登录时它只记一句
        feed = getattr(self, "_todo_feed", None)
        if feed is not None:
            try:
                feed.on_identity_changed()
            except Exception as exc:  # noqa: BLE001
                print(f"[main] 待办栏换账号重取出错：{type(exc).__name__}: {exc}",
                      file=__import__("sys").stderr, flush=True)

    def _say_db_unreachable(self, exc) -> None:
        # DbUnavailable 的中文原因已经是人话（未登录 / 口令被换 / 连不上），直接摆出来。
        # 只说连不上与原因，不接「（点这里去登录）」（铁律 12）；点一下照旧去设置页「账号」那一组
        said = str(exc).strip() or "连不上数据库"
        head = said.split("。", 1)[0].strip() or said
        self._footer.set_stats(f"公司数据库未连接：{head}", tooltip=said, problem=True)
        self._footer.set_status(_DB_DOWN_STATUS)

    def refresh_footer_stats(self, conn=None) -> None:
        """底栏统计。读不了库就**如实说为什么**，不弹窗、不保持原样。

        原先是 `except OSError: return`——连不上时底栏保持原样，于是开机那句写死的初始文字
        会一直挂着（2026-09-15 用户报「为什么一直显示数据库未连接」）。
        条上放 DbUnavailable 的**第一句**（句号前那截），全文进 tooltip，点一下直接去设置页；
        左边的状态句同步改成「公司数据库未连接」。连上了就把左边那句清空——**不写「系统运行正常」**
        （2026-09-28 铁律 12：那是没人查过的闲话，底栏只放数据与结果）。
        `conn` 给了就用给的（调用方开、调用方关），没给就自己开一条、自己关。
        """
        own = conn is None
        if own:
            try:
                from bll.store import db

                conn = db.connect()
            except OSError as exc:
                self._stats_applied_seq = _take_stage_seq(self)
                self._say_db_unreachable(exc)
                return
        seq = _take_stage_seq(self)
        try:
            from bll.store import stores

            text = stores.order_stats_text(conn)
            # 同步这一趟比还在后台跑的那趟新：那趟晚回来时按序号扔掉（W04）
            self._stats_applied_seq = max(seq, getattr(self, "_stats_applied_seq", 0))
            self._footer.set_stats(text)
            _clear_db_down_status(self)
        except Exception:  # noqa: BLE001 - 统计文案失败不该影响主流程
            pass
        finally:
            if own:
                conn.close()

    def _on_footer_stats_clicked(self) -> None:
        """底栏那句「公司数据库未连接」被点了：直接去设置页「账号」那一组（动作留着，条上不写「点这里」）。"""
        self._go("settings", {"focus": "account"})

    # ---------------------------------------------------------------- 后台运行（2026-11-23）

    def in_background(self) -> bool:
        """主窗口是不是转到了后台运行（收起来、任务栏上也没有，桌面上只留眼睛）。"""
        return bool(getattr(self, "_in_background", False))

    def background_unavailable(self) -> str:
        """转不了后台的原因（一句结果，铁律 12）；转得了回空串。

        眼睛设成了不显示（或者主窗口还没露过面、眼睛还没出来）时转过去，桌面上什么都不剩、任务栏上也没有它，
        人找不回这个程序——所以这时不转。
        """
        ctl = getattr(self, "_eye_ctl", None)
        if ctl is None or not ctl.eye_on_desktop():
            return "眼睛助手设成了不显示，没有转到后台。"
        return ""

    def go_background(self) -> str:
        """后台运行（2026-11-23 用户：「加上后台运行选项，只让小眼睛在桌面上」）：主窗口与开在单独窗口里的页面
        一起收起来（`hide`，任务栏上也没有），眼睛照常浮在桌面上——它的四个泡、双击开半屏对话都走「主窗口不在桌面上」
        那一套（`EyeController.main_window_is_up` 为假）。程序照常跑：后台的补传、收件箱核对、到点提醒都不停。

        回来：眼睛右键「显示主窗口」、泡里的「工作台」、提醒小窗「打开待办」、AI 要开页面——都经
        `leave_background`（或别处直接 `show()`，`showEvent` 里一样认得出来）。转不了回原因，转成了回空串。
        """
        why = self.background_unavailable()
        if why:
            return why
        if self.in_background() or self.isHidden():
            return ""              # 已经在后台；或者还没露过面（离屏自检、用例），别替谁把窗口藏了
        self._in_background = True
        # 开在单独窗口里的页面一起收（「只让小眼睛在桌面上」），记下是哪几扇、回来时照原样摆回去
        self._bg_windows = [key for key, win in getattr(self, "_windows", {}).items()
                            if not win.isHidden()]
        for key in self._bg_windows:
            try:
                self._windows[key].hide()
            except RuntimeError:
                pass
        self.hide()
        ctl = getattr(self, "_eye_ctl", None)
        if ctl is not None:
            ctl.eye.set_background_mode(True)
            ctl.on_main_window_state_changed()      # 泡收起来；之后的泡与双击照「主窗口不在」走
        tour = getattr(self, "_tour_ctl", None)
        if tour is not None:
            tour.on_window_state_changed()
        return ""

    def leave_background(self) -> bool:
        """从后台运行回来：主窗口照原样摆回桌面（原先最大化的还是最大化）、抬到眼前。返回回没回来。"""
        if not self.in_background():
            return False
        self.show()                 # showEvent 里收尾（`_back_from_background`）
        self._raise_window(self)
        return True

    def _back_from_background(self) -> None:
        """主窗口又显示出来了（`showEvent` 里调）：清掉后台的记号、把一起收起来的单独窗口摆回去。

        放在 showEvent 里而不只在 `leave_background` 里：眼睛右键「显示主窗口」原有的那条路是直接 `show()`，
        哪条路把窗口显示出来都算回来了。
        """
        self._in_background = False
        ctl = getattr(self, "_eye_ctl", None)
        if ctl is not None:
            try:
                ctl.eye.set_background_mode(False)
            except RuntimeError:
                pass
        keys, self._bg_windows = list(getattr(self, "_bg_windows", None) or []), []
        for key in keys:
            win = getattr(self, "_windows", {}).get(key)
            if win is None:
                continue
            try:
                win.show()
            except RuntimeError:
                pass

    def _close_goes_background(self) -> bool:
        """关主窗口（标题栏 ×、Alt+F4）时是转后台而不是退出（设置页「关闭主窗口时」，`eye.close_to_background`）。
        眼睛设成不显示时照旧退出（转过去桌面上什么都不剩）。"""
        try:
            from ui.widgets.eye_assistant import eye_setting

            wanted = bool(eye_setting("close_to_background"))
        except Exception:  # noqa: BLE001 - 读不出来照缺省：退出
            wanted = False
        return wanted and not self.background_unavailable()

    def _confirm_exit(self) -> None:
        """侧栏与头像菜单的「退出」：问一句，确认了才关。

        关窗会再进一次 `closeEvent`，那边看到 `_exit_confirmed` 就不再问第二遍（C9 / C35）。
        """
        if not self._ask_to_exit():
            return
        self._exit_confirmed = True
        try:
            self.close()
        finally:
            self._exit_confirmed = False

    def say_storage_moved(self) -> str:
        """换过存储位置之后第一次打开：底栏说一句换成了哪儿（`data_location.take_note`，只说一次）。

        只由 `main.py` 在真正启动那条路上调（自检与截图不碰 ProgramData 那一份）。返回说了什么（没有就是空串）。"""
        try:
            from bll import data_location

            note = data_location.take_note()
        except Exception:  # noqa: BLE001 - 读不出来就不说
            note = ""
        if note:
            self._footer.notice(note, ms=20000)
        return note

    def close_for_relaunch(self) -> bool:
        """关掉程序、重新打开（2026-11-19 设置页「更换存储位置」：新位置要重新打开才用上）。

        退出那道闸门由调用方先问过（`_ask_to_exit`，草稿、上传、后台任务那几句照问）；这里不再问第二遍。
        装出来的程序把重开的命令留在 `_pending_update` 上，由 `main._run_event_loop` 在线程都等完之后起（同装新版本那一条）；
        源码运行没有重开那一下（`launcher` 只在冻结包里用），只关掉。返回有没有排上重开。"""
        relaunch = False
        try:
            from bll.update import launcher, variant

            if variant.is_frozen():
                cmd, cwd = launcher.plan_restart()
                self._pending_update = (list(cmd), cwd)
                relaunch = True
        except Exception as exc:  # noqa: BLE001 - 排不上重开也照关：新位置已经记下了，下次打开就用它
            import sys

            print(f"[main] 准备重新打开出错：{exc!r}", file=sys.stderr, flush=True)
        self._exit_confirmed = True
        try:
            self.close()
        finally:
            self._exit_confirmed = False
        return relaunch

    def _unsaved_reasons(self) -> list:
        """各页攥着的没保存的改动（客户页的草稿），每条一句；没有就是空列表。"""
        out = []
        for page in list((getattr(self, "_pages", None) or {}).values()):
            probe = getattr(page, "unsaved_reason", None)
            if not callable(probe):
                continue
            try:
                said = str(probe() or "").strip()
            except Exception:  # noqa: BLE001 - 问不出来就不提，不拦退出
                said = ""
            if said:
                out.append(said)
        return out

    def _ask_to_exit(self, unsaved: list | None = None, *, title: str = "退出",
                     question: str | None = None, confirm_text: str = "退出") -> bool:
        """退出前问一句。菜单「退出」与标题栏 × / Alt+F4 **共用这一份问法**（C9 / C35）。

        QDialog 不是 QMessageBox（2026-09-24）：后者在 PySide2 + offscreen 上必段错误，
        退出确认从来没在 Win7 弹窗关里真 exec 过（doc 21 §4.4 第 8 处）。
        正文里有客户名（服务器来的、或人填的草稿），ConfirmDialog 的正文缺省按纯文字画（C29）。
        装新版本（2026-10-11 自动更新）走的也是这一道：`title="安装新版本"`、`question="下载好了。关闭程序、安装 X？"`、
        `confirm_text="安装"`——草稿、上传、后台任务那几句照问；三个关键字不给时与原来逐字一样。
        """
        from activity import brain_tasks
        from ui.widgets.confirm_dialog import ask

        warns = []
        # 正往明言大脑服务器写东西时（保存客户、改本场信息、上传录音…）要说出来（2026-09-25 P8a）。
        # 每个任务说自己那句（2026-09-27 第二轮 S7）：缺省是「会等它做完再关」（C34），上传录音退出会被
        # 中断并清理、自带一句——都由 `brain_tasks.busy_quit_note()` 拼好，这里不另写一份
        note = brain_tasks.busy_quit_note()
        if note:
            warns.append(note)
        # 有文件正往云端传时也要说（2026-09-27 #13b）：closeEvent 会等它传完再退（一次 PUT 打断不了，
        # 半份不记键），只是这一次的结果不再显示——照实说，别让人以为退出就把它取消了
        from activity import upload_tasks

        uploading = upload_tasks.busy_quit_note()
        if uploading:
            warns.append(uploading)
        # 整理页的转换、明言AI 的回答、设置页的 CAD 通道测试（2026-10-04）：退出会等它们停下来，
        # 有的要等一两分钟，窗口先收起来——不说一声人以为关了就会再开一份或去杀进程（同上传那条）
        warns.extend(self._work_quit_notes())
        # 有页面攥着没保存的改动（客户页的草稿）也要说（P8a 复核 R2#14）
        for said in (self._unsaved_reasons() if unsaved is None else unsaved):
            warns.append(f"{said}。")
        # 正文只有这两样（2026-09-28 铁律 12）：问题本身、在跑的 / 没保存的是什么（任务、草稿的名字）。
        # 2026-10-15 用户：界面上不留提醒——「退出就丢了」「退出会怎样、窗口先收起来」那半句也删了。
        # 标题就是这件事的名字「退出」（原先写「提示」）
        body = question if question else "是否确认退出软件？"
        if warns:
            body = "\n".join(warns) + "\n\n" + body
        return bool(ask(self, title, body, confirm_text=confirm_text))

    def _work_quit_notes(self) -> list:
        """退出要等、而人看不见的页面后台活，每样一句（只说正在做什么：铁律 12；2026-10-15 起
        「退出会怎样、窗口先收起来」那半句也删了）。"""
        pages = dict(getattr(self, "_pages", None) or {})
        notes = []
        if _page_workers_running(pages.get("format")):
            notes.append("整理页还在转换。")
        if _thread_running(getattr(getattr(self, "_chat", None), "_worker", None)):
            notes.append("明言AI 还在回答。")
        # 知识库「公司知识」在后台整理拖进来的文件（2026-10-13）：退出会请它停下，正在整理的那一份一页都不存
        importing = getattr(pages.get("dict"), "importing_files", None)
        if callable(importing) and importing():
            notes.append("知识库还在整理拖进来的文件。")
        settings = pages.get("settings")
        oda = getattr(settings, "oda_installing", None)
        if callable(oda) and oda():
            notes.append("ODA 转换器还在下载。")
        elif _page_workers_running(settings):
            notes.append("CAD 转换器测试还在跑。")
        # 新版本正在下载（2026-10-11 自动更新）：退出会先停掉这次下载（每一块之间看停止标志）
        update = getattr(self, "_update_ctl", None)
        if update is not None and update.downloading():
            from activity.update_controller import DOWNLOAD_QUIT_TEXT

            notes.append(DOWNLOAD_QUIT_TEXT)
        return notes

    def take_pending_update(self):
        """人在「安装新版本」上点了「安装」之后留下的 (命令, 工作目录)，取一次就清掉；没有给 None。
        只由 `main._run_event_loop` 在循环停了、线程都等完之后调——安装器在那儿才起。"""
        pending, self._pending_update = getattr(self, "_pending_update", None), None
        return pending

    def _clear_progress_if_idle(self) -> None:
        """底栏那枚进度圈只有一枚、几条上传共用：一条跑完时别的还在跑就不清（它下一次报进度会接着画）。

        `finished` 送到这里时那条线程已经 `isFinished()`，`upload_tasks.busy_reason()` 只数还在跑的，
        所以数的正是「别的」。
        """
        from activity import upload_tasks

        if upload_tasks.busy_reason():
            return
        self._footer.clear_progress()

    @staticmethod
    def _closing_from_window_system(event) -> bool:
        """这一下关窗是不是窗口系统发来的（标题栏 ×、Alt+F4、任务栏「关闭窗口」）。

        这几条在 Qt5 / Qt6 上都是 spontaneous 的关窗事件（WM_CLOSE → `handleClose(CloseWithSpontaneousEvent)`）；
        我们自己代码里调的 `close()` 不是——`_confirm_exit` 问过了才调它，另外就是用例、conftest 会话收尾
        挨个关窗、`QApplication.quit()`。后面这几条不许弹模态：没人点，进程就卡在那儿（2026-09-25 实测：
        conftest 收尾时关一扇带草稿的主窗口，整轮 pytest 挂死）。已知代价：Windows 注销 / 关机时 Qt 挨个
        关窗走的也是 `close()`，那一刻不问草稿，也不问在传的录音（它会被中断、那场作废）与在跑的重新生成
        复盘（照样等它做完）——与改之前一样，没有变差（2026-09-27 第二轮 S7 复核 #105 补全：× 为后两样
        也问了之后，这里原先只说了草稿那一半）。用例换掉这个函数模拟 ×。
        """
        try:
            return bool(event.spontaneous())
        except (AttributeError, RuntimeError):
            return False


    def closeEvent(self, event) -> None:  # noqa: N802
        """退出前把单独开着的窗口关掉、把在跑的工作线程收干净（快速跳转的查询、AI 请求、补传）。"""
        # 标题栏 ×、Alt+F4、任务栏关闭直接进这里（2026-09-25 P8a 第二轮复核 C9 / C35）：原先只有菜单
        # 「退出」那条路问过没保存的客户草稿，这几条一声不响就丢了。从 `_confirm_exit` 进来的已经问过，
        # 不问第二遍。× 历来不确认，别给每次关窗都加一道——**只在不问就会出事时问**：没保存的草稿，
        # 以及 `brain_tasks.asking_tasks()` 里的任务：退出会中断的（2026-09-27 第二轮 S7 复核：上传录音
        # 退出会被中断、那场作废。S7 之前退出从不毁掉任何活，写请求都等它做完，所以原先 × 只管草稿；
        # 人按过「停止」的上传不再算），与退出要等很久、人又看不见的（同日第二轮复核 #124：重新生成复盘
        # 最多等 `timeout.rerun_s`，窗口一藏人以为关了、马上重开，新进程里那颗键亮着，同一场会跑两轮）。
        # 导入 / 上传（`upload_tasks`）同理：退出要等它传完、没有总上限，窗口先藏起来——不问的话人以为关了
        # 马上重开、或者去任务管理器里杀掉「卡住的」进程，传到一半（0.9.0 放行审，原先只有菜单「退出」说这句）
        from activity import brain_tasks, upload_tasks

        # 自绘标题栏的关闭键 = ×（2026-09-28 真无边框）：真 Windows 上它发 SC_CLOSE，到这里本来就是
        # spontaneous 的；离屏 / 非 Windows 那条退路是窗框调 `close()`，那一刻 `closing_from_titlebar()`
        # 为真——两条都与 × / Alt+F4 同一道闸门，**只在不问就会出事时问**（不是菜单「退出」那种每次都问）
        chrome = getattr(self, "_chrome", None)
        from_caption = bool(chrome is not None and chrome.closing_from_titlebar())
        # 后台运行（2026-11-23）：设置里选了「关闭主窗口时：后台运行」，× / Alt+F4 不退出、转到后台只留眼睛。
        # 只认人关窗那几条路（× / Alt+F4 / 任务栏关闭）：菜单「退出」、注销关机时 Qt 挨个关窗（`close()`，不是
        # spontaneous 的）、用例与会话收尾都照旧真关——注销时拦下关窗就是把整个注销挡住
        if not getattr(self, "_exit_confirmed", False) and (
                from_caption or self._closing_from_window_system(event)) and self._close_goes_background():
            event.ignore()
            self.go_background()
            return
        # 在后台运行时退出（眼睛右键「退出」）：主窗口这时是藏着的，Qt 关一扇藏着的窗不会触发「最后一扇窗关了就退出」
        # （2026-11-23 离屏实测：进程留着、一扇窗都没有），下面收尾完要自己让事件循环停
        was_background = self.in_background()
        if not getattr(self, "_exit_confirmed", False) and (
                from_caption or self._closing_from_window_system(event)):
            unsaved = self._unsaved_reasons()
            if (unsaved or brain_tasks.asking_tasks() or upload_tasks.busy_reason()
                    or self._work_quit_notes()) and not self._ask_to_exit(unsaved):
                event.ignore()
                return

        # 新手引导的气泡收起、删掉（2026-10-11）：它是跟着主窗口的小窗，不收主窗口没了它还在
        tour = getattr(self, "_tour_ctl", None)
        if tour is not None:
            tour.dispose()
        # 「正在退出」开关（C32）：从这一刻起不再起新的明言大脑任务——下面等到全停之后，排队的 done
        # 还会在 closeEvent 返回后送到页面，页面照常收尾又起一个，进程退出时它还在跑就是 qFatal。
        # **只在事件循环转着的时候打开**：那才是「关完窗还会接着派发排队信号、然后退出进程」的情形；
        # 用例里直接调 close() / closeEvent 不在任何循环里，打开这个进程级开关只会让同一进程里
        # 后面的用例一个任务都起不了
        if QThread.currentThread().loopLevel() > 0:
            brain_tasks.begin_quit()
        # 各页都算「离开」了（C32）：读的代次作废、轮询与防抖停掉，「本页露着」的判据变假——
        # 客户页保存完不再重取列表、会话记录页写完不再重取。写的结果照样交代（brain_tasks 规矩 3）。
        # `__init__` 半路出错时（某一页建不起来）这里照样会被调到：那时连 `_pages` 都可能还没有，
        # 下面凡是建窗过程中才有的东西一律 getattr——关窗这一步再抛，错误就从一条变成两条、还传给下一个用例
        pages = dict(getattr(self, "_pages", None) or {})
        for page in list(pages.values()):
            leave = getattr(page, "on_leave", None)
            if callable(leave):
                try:
                    leave()
                except Exception as exc:  # noqa: BLE001 - 一页出错不拦退出
                    print(f"[main] {type(page).__name__}.on_leave 出错：{exc}",
                          file=__import__("sys").stderr, flush=True)
        # 单独开着的页面窗口一起关（2026-09-24 对抗式复核 #17）：它们是 parent=None 的顶层窗，
        # 只要还有一扇开着，「最后一扇窗关了就退出」永远等不到——人点了「退出」、确认了，主窗口没了，
        # 进程却还在，那几扇窗也还在。PageWindow 关的时候会把页面还回栈里（`_return_page`）。
        for win in list(getattr(self, "_windows", {}).values()):
            try:
                win.close()
            except RuntimeError:
                pass
        # 周期补传的计时器也停掉：窗口都要没了，别再起一轮补传
        timer = getattr(self, "_sweep_timer", None)
        if timer is not None:
            timer.stop()
            self._sweep_timer = None
        # 快速跳转收养来的查询线程：**不设短时限，等到它自己停**（复核 #29）。它们卡在一次连库上时
        # 不看中断标志，3 秒等不完就丢下不管的话，进程退出时 Qt 析构一条还在跑的 QThread 直接
        # qFatal（0xC0000409）。它们已经从快速跳转那扇窗上摘下来、不挂任何 Qt 父对象，Python 这边
        # 的引用在 `_adopted_workers` 里攥着；上限由连库超时兜着（connect 8 秒、读 30 秒），不会等到天荒。
        for worker in list(getattr(self, "_adopted_workers", [])):
            try:
                if worker.isRunning():
                    worker.requestInterruption()
                    worker.wait()
            except RuntimeError:
                pass          # 已经被 Qt 释放了
        # 客户 / 会话记录两页去明言大脑服务器的任务（2026-09-25 P8a，改版计划「closeEvent 顺序」：
        # 快速跳转 → brain_tasks.wait_all → 对话）。它们没有 Qt 父对象、由 `_LIVE` 攥着，进程退出时
        # 还在跑的 QThread 被析构就是 qFatal（0xC0000409）——**所以不设短时限，等到全停**：
        # 复核实测过，等 3 秒就放手、而那次请求卡在网络上（读超时 20 秒），退出必崩，两个绑定都一样。
        # 上限由请求自己的超时兜着。有任务在跑时先把窗口和眼睛藏起来，人看到的是「已经关了」。
        # **眼睛头上的小窗和四个泡也一起藏**（C33）：它们是桌面上的顶层窗，原先要等到下面 dispose 才藏，
        # 等待期间界面线程堵在 wait_all 里，小窗挂在桌面上一动不动、点不了。这里只藏；小窗借走的
        # 那几件仍由 dispose 在等完之后还回去（同「关窗必须交还」那条）
        from activity import upload_tasks

        # 返利明细里改了还没到点存的那几格（2026-12-07）：当场起一趟存，下面 `upload_tasks.wait_all` 等它存完
        rebate_tab = getattr(pages.get("orders"), "_rebate_tab", None)
        if rebate_tab is not None:
            try:
                rebate_tab.stop()
            except RuntimeError:
                pass          # 已经被 Qt 释放了
        check_page = pages.get("check")
        check_busy = bool(check_page is not None and check_page.workers_running())
        # 整理页的转换 / 识别 / 读图、设置页的 CAD 通道测试、对话那条流、文件补传（2026-10-04 卡顿排查
        # 实锤的闪退：它们一样是还在跑就被析构的 QThread）——有在跑的同样先把窗口藏起来再等
        # 判据与下面 `stop_child_threads` 等的是同一批（2026-10-04 复核：只列几页的话，别的页起的线程
        # 在跑时窗口不藏、界面线程却堵在 wait() 里，Windows 过 5 秒就标「未响应」）
        other_busy = (any(_page_workers_running(pages.get(key)) for key in ("format", "settings"))
                      or _thread_running(getattr(getattr(self, "_chat", None), "_worker", None))
                      or _thread_running(getattr(self, "_sweep_worker", None))
                      or child_threads_running(self))
        # AI 收件箱的后台核对（2026-09-28）：同一条理由，停下并等到它退出（模型调用走流式、每段都看停止标志）
        inbox = getattr(pages.get("orders"), "inbox_board", None)
        inbox_busy = bool(inbox is not None and inbox.is_busy())
        if (brain_tasks.live_tasks() or upload_tasks.live_tasks() or check_busy or inbox_busy
                or other_busy):
            self.hide()
            for name in ("_eye", "_dock", "_bubbles"):
                widget = getattr(self, name, None)
                if widget is None:
                    continue
                try:
                    widget.hide()
                except RuntimeError:
                    pass
        if inbox is not None:
            try:
                inbox.shutdown()
            except RuntimeError:
                pass          # 已经被 Qt 释放了
        # AI审单「审几个文件」那一轮（2026-11-08）：同一条理由，在读的停下、等它停
        audit_page = pages.get("audit")
        if audit_page is not None and hasattr(audit_page, "shutdown"):
            try:
                audit_page.shutdown()
            except RuntimeError:
                pass
        # 车间页（2026-12-02）：开着的任务单查看窗关掉、停轮询（不然下面等线程时计时器还会起新的一趟），等它的后台读写停
        shop_page = pages.get("shop")
        if shop_page is not None and hasattr(shop_page, "stop_workers"):
            try:
                shop_page.stop_workers()
            except RuntimeError:
                pass
        # 合同草稿（2026-10-21）：同一条理由——不再排，在转的那一单请它停、等它停
        drafts = getattr(pages.get("orders"), "contract_drafts", None)
        if drafts is not None:
            try:
                drafts.shutdown()
            except RuntimeError:
                pass
        # 「自动制图」（2026-12-09）：认图那一条与读图那一条，同一条理由——不再起，在跑的请它停、等它停
        redraw = getattr(pages.get("orders"), "redraw_folder", None)
        if redraw is not None:
            try:
                redraw.shutdown()
            except RuntimeError:
                pass
        brain_tasks.wait_all(None)
        # 上传 / 导入任务（2026-09-27 #13b）紧跟其后，同一条理由：进程退出时析构一条还在跑的 QThread
        # 就是 qFatal，所以等到全停；上传不可中途打断，而且没有总上限（60 秒超时只管单次读写停顿，
        # 一整批大文件在慢线路上要好几分钟——退出确认框照实这么说，0.9.0 放行审）
        upload_tasks.wait_all(None)
        # 核对页的两种工人（按框核对 / 按库里那一单核对）是页面的子 QThread（2026-09-27 S4 复核抓到的）：
        # 放进框就自动走 AI 之后，一次模型调用几十秒是常态，人这时关程序，页面随窗口析构、
        # 里面还在跑的 QThread 跟着被析构就是 0xC0000409。同上一条的理由等到它停（模型那头
        # 收到下一片就停，连接那一段由请求自己的超时兜着）
        if check_page is not None:
            check_page.stop_workers()
        # 知识库「AI 规矩」页签在后台让 AI 查规则冲突（2026-09-30），同一条理由等到它停
        dict_page = pages.get("dict")
        if dict_page is not None and hasattr(dict_page, "stop_workers"):
            dict_page.stop_workers()
        # 整理页、设置页、报价页（2026-10-21 原件预览的渲染线程）的后台活（2026-10-04）：同核对页那一条，请它停、等到停
        for key in ("format", "settings", "pricing"):
            page = pages.get(key)
            stop = getattr(page, "stop_workers", None)
            if callable(stop):
                try:
                    stop()
                except RuntimeError:
                    pass          # 已经被 Qt 释放了
        # 对话那条流与文件补传：原先各等 3 秒就放手——模型首字常要几十秒、补传一整批要几分钟，
        # 3 秒一过就放手的结果就是进程退出时析构一条还在跑的 QThread（0xC0000409，2026-10-04 实测
        # 「对话还在答时关窗」7 秒后崩）。**不设短时限，等到停**；窗口上面已经藏起来了
        for worker in (getattr(getattr(self, "_chat", None), "_worker", None),
                       getattr(self, "_sweep_worker", None)):
            try:
                if worker is not None and worker.isRunning():
                    worker.requestInterruption()
                    worker.wait()
            except RuntimeError:
                pass              # 已经被 Qt 释放了
        # 后台画像的定时器先停（2026-10-08）：关窗之后不再起新线程；在跑的那一条由下面 stop_child_threads 请停、等停
        sched = getattr(self, "_profile_sched", None)
        if sched is not None:
            sched.stop()
        # 每天分析已制合同的定时器同理（2026-10-19）：在跑的那一条由 stop_child_threads 请停、等停
        learn = getattr(self, "_learn_sched", None)
        if learn is not None:
            learn.stop()
        # 助手自己跑（2026-12-15）同理：不再看、不再起；在跑的那一轮由 stop_child_threads 请停、等停
        autorun = getattr(self, "_autorun_sched", None)
        if autorun is not None:
            autorun.stop()
        # 车间草稿本的同步（2026-12-02）：不再定时、不再排队；在跑的那一条请它停（顺手断掉等着的 ERP 请求），下面等它停
        shop = getattr(self, "_shop_board", None)
        if shop is not None:
            shop.stop()
        # 待办到点提醒（2026-10-12）：停计时器、收起提醒小窗（它是没有父窗口的顶层窗，不收就留在桌面上）
        reminder = getattr(self, "_todo_reminder", None)
        if reminder is not None:
            reminder.stop()
        # 自动更新（2026-10-11）：不再查；在跑的下载请它停、等到停
        update = getattr(self, "_update_ctl", None)
        if update is not None:
            update.stop()
        # 半屏预览窗（2026-12-16）：渲染线程不挂在窗底下（`doc_viewer._WORKERS` 攥着），同一条理由先请它停、等到停，
        # 再把那扇窗收掉——不然主窗口析构时连带删了它，线程还在跑就是 0xC0000409
        from ui.widgets import half_preview

        half_preview.close_all()
        # 兜底：窗口底下还有别的页面起的 QThread 在跑（会话记录、客户、Excel……任何一页的子线程），
        # 同一条理由请它停、等到停——漏一条就是退出时那一下闪退
        stop_child_threads(self)
        # 眼睛那几扇收干净（在等完工作线程之后，改版计划「closeEvent 顺序」）：小窗借着的那几件先还回
        # 它们自己那一页去（同「关窗必须交还」那条），摘掉泡装在 QApplication 上的过滤器，停眼睛的计时器，
        # 三扇窗都藏起来、眼睛交给 deleteLater。它们是桌面上的顶层窗，不收的话主窗口没了它们还在
        ctl = getattr(self, "_eye_ctl", None)
        if ctl is not None:
            ctl.dispose()
        super().closeEvent(event)
        # 后台运行时退出：自己让事件循环停（见上面 `was_background`）。只在循环转着时——用例里直接 close() 不在循环里
        if was_background and event.isAccepted() and QThread.currentThread().loopLevel() > 0:
            QTimer.singleShot(0, QCoreApplication.quit)
