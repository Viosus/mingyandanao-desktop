"""页面基类：统一的生命周期、导航通道与动作契约。

为什么需要这些（2026-08-28）：
原先各页之间**零跳转**——想从核对页去订单页只能靠一句「请去订单页…」的死文案，
用户得自己在侧栏点。而 AI 要能「打开核对页并定位到这 8 条错误」，也需要一条
从页面回到壳层的通道。

三条约定：
1. **navigate 信号**：页面 → 壳层的唯一反向通道。任何页想跳转都 emit 它，
   由 MainWindow 统一接管（页面之间不许互相持有引用）。
2. **on_enter / on_leave 生命周期**：切页时由壳层调用。`on_enter(params)` 收到的
   参数就是跳转时带的上下文（如 `{"focus": "errors", "severity": "error"}`）。
3. **apply_params 返回中文结果**：这是给 AI 回灌用的——AI 发起跳转后，
   壳层把这句话当作工具结果喂回模型，模型才知道自己干成了什么。

**线程约束**：这些方法一律在 GUI 主线程执行。AI 的工具处理器跑在工作线程里，
Qt 禁止非 GUI 线程碰控件，所以 AI 的跳转必须经由信号排队到主线程（Qt 跨线程
信号是自动排队的，天然安全），绝不能让工具处理器直接调页面方法。
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from ui.styles.loader import mark_page_key
from ui.widgets.grid_backdrop import grid_enabled, paint_grid

#: `#pageRoot` 在 base.qss 里留着的那圈描边有多宽（常态透明、拖放时换强调色）。网格从它里面画起：
#: QSS 的边是 Qt 在 paintEvent 之前随背景一起画的，`contentsRect()` 不会因为它往里缩（QSS 的 border 不挤
#: 子控件、也不改 contentsMargins，2026-09-28 真无边框那一笔实测过），所以这里自己让开。
#: 改 base.qss 那条 `border: 2px` 要一起改这里（`tests/test_grid_backdrop_offscreen.py` 两边比着钉住）。
PAGE_BORDER_PX = 2


class PageActivity(QWidget):
    """带 pageKey 标记与导航能力的页面基类。

    原先还有一个 `theme_key` 类属性（四维度配色那一套：每页挂一个 themeKey 给 QSS 认）。
    2026-10-04 先是不再设 themeKey 属性、不再多抛光一遍（没有一条 QSS 认它）；同日第五波连这个属性
    和 13 页的那一行 `theme_key = "..."` 一起删了——全仓没有一处读它。资源页（orders_activity）与
    会议页（meetings_activity）那两行不归第五波那一路改，交给各自的作者，2026-10-05 收尾时删完
    （`tests/test_single_accent.py` 的 `_THEME_KEY_LEFT` 随之清空，那条用例照旧要求没有一页再挂它）。
    """

    #: 页面 → 壳层：请求跳到 page_key，带 params（dict 或 None）
    navigate = Signal(str, object)
    #: 页面 → 壳层：本页做了会影响阶段完成度的事，请重算
    stage_changed = Signal()
    #: 页面 → 壳层：把一句话填进对话输入框（**不自动发送**，发不发由用户决定）。
    #: 表格右键菜单的「问 AI」走这条（用户反馈第 7 条）。
    ask_ai = Signal(str)
    #: 页面 → 壳层：本页「里面那一层」变了（进了文件夹 / 开了编辑区 / 回到列表），壳层的「返回」键
    #: 该亮该灰要重算一遍（2026-09-25，见 `can_handle_back`）。
    back_state_changed = Signal()

    page_key: str = ""
    page_title: str = ""
    #: 页根（`bg.work` 那一层）上要不要铺网格底（2026-10-12 第 10 条，`ui/widgets/grid_backdrop.py`）。
    #: 缺省铺；明言AI 那一页置 False（大段文字的阅读面要干净）。配置 `ui.yaml` 的 `backdrop.grid` 关着时
    #: 一页都不画。
    backdrop_grid: bool = True
    #: 这一页的几件控件正被眼睛那扇小窗借着时，小窗把自己挂在这儿（2026-09-25，P7）。
    #: 页面本身还在主窗口里，只有几件被借过去——从小窗里点出来的对话框与菜单要挂在小窗名下，
    #: 不然主窗口最小化着时它们可能压根不露面、或者被小窗盖住。弹窗一律取 `dialog_parent()`。
    dialog_host = None

    def dialog_parent(self) -> QWidget:
        """这一页的对话框与菜单该挂在谁名下：借给小窗时是小窗，平时是页面自己。"""
        host = self.dialog_host
        return host if host is not None else self

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        mark_page_key(self, self.page_key)
        #: 壳层注入的「当前单」提供者（页面之间不互相持有引用）：格式页要知道识别出来的料单
        #: 归哪一单，就问它；没注入（离屏测试、单页跑）时返回空 dict。
        self.context_provider = None
        self._build()

    def order_context(self) -> dict:
        """当前单：{order_id, order_no, customer, project}（order_no = 订单号，没有是空串）。没有当前单时各键为空。"""
        provider = getattr(self, "context_provider", None)
        if provider is None:
            return {}
        try:
            ctx = provider()
        except Exception:  # noqa: BLE001 - 上下文拿不到不该让页面崩
            return {}
        return dict(ctx or {})

    def paintEvent(self, event) -> None:  # noqa: N802
        """先让 Qt 照常画（QSS 的 `bg.work` 底与那圈 2 像素描边在 paintEvent 之前就画好了，这里的 super 对
        QWidget 是空操作，留着给混进来的 mixin），再在描边里面铺网格底（`backdrop_grid` 且配置开着）。
        颜色画的那一刻现取，换主题跟着变。"""
        super().paintEvent(event)
        if not self.backdrop_grid or not grid_enabled():
            return
        inner = self.rect().adjusted(PAGE_BORDER_PX, PAGE_BORDER_PX, -PAGE_BORDER_PX, -PAGE_BORDER_PX)
        if inner.isEmpty():
            return
        painter = QPainter(self)
        try:
            paint_grid(painter, inner, dpr=self.devicePixelRatioF())
        finally:
            painter.end()

    def _build(self) -> None:
        """占位实现：只摆页标题。子类覆盖此方法搭真实界面。

        原先标题下面还有一句「本页功能建设中。」——2026-09-28 铁律 12（界面上不写提示）删了。"""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(8)
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        layout.addWidget(title)
        layout.addStretch()

    # ---- 生命周期（由 MainWindow 调用） ----

    def on_enter(self, params: dict | None = None) -> str:
        """进入本页。缺省行为：刷新数据；带参数时交给 apply_params。

        **返回值就是 apply_params 的中文结果**（无参数时返回空串）。壳层只认这一份
        返回值，绝不自己再调一次 apply_params——2026-08-28 踩过：`_go` 与 `on_enter`
        各调一次，「定位某行」这种只读动作看不出来，但换成有副作用的动作（开始导入、
        重跑核对）就会执行两遍。**覆盖本方法的子类若带参数分支，必须把结果 return
        出来**，否则壳层只会回给 AI 一句笼统的「已打开某页」。
        """
        self.refresh()
        return self.apply_params(params) if params else ""

    def on_leave(self) -> None:
        """离开本页。缺省什么都不做；有后台任务的页面可覆盖来暂停。"""

    def refresh(self) -> None:
        """重新读数据。缺省什么都不做——静态页不需要。"""

    # ---- 动作契约 ----

    def apply_params(self, params: dict) -> str:
        """按参数调整本页状态（定位某行、预填某字段、展开某面板…）。

        返回**中文人话**描述做了什么——AI 发起跳转时这句会回灌给模型。
        子类应覆盖；缺省只报告已打开。
        """
        return f"已打开「{self.page_title or self.page_key}」页"

    # ---- 便捷方法 ----

    def go(self, page_key: str, params: dict | None = None) -> None:
        """请求跳到另一页（页面内部调用，不直接碰 MainWindow）。"""
        self.navigate.emit(page_key, params)

    def notify_stage_changed(self) -> None:
        self.stage_changed.emit()

    # ---- 页内的「返回」（2026-09-25 拍板：有里面那一层的页先答） ----

    def handle_back(self) -> bool:
        """壳层的「返回」/ Alt+左 按下来**先问本页**：本页有「里面那一层」（某一单的文件夹、
        客户编辑区、一场会话的详情）就自己回到列表并返回 True，壳层这一下不再翻跳转历史；
        返回 False = 本页没什么可回的，壳层照常回上一页。缺省不接。

        为什么要这一层（2026-09-25）：在一单的文件夹里看文件，按「返回」本该回到资源列表——
        原先直接弹跳转历史，人被送回了首页，文件夹那一层被跳过去了。
        """
        return False

    def back_fab_lift(self) -> int:
        """工作区右下角那枚返回圆钮要往上让多少像素（2026-10-12）：本页右下角有自己的控件（对话页的输入框与发送键）时
        覆盖它，别让圆钮压在上面。缺省不让。"""
        return 0

    # ---- 明言AI 看得见这一页（2026-12-12 用户第 8 条） ----

    def env_screen(self) -> dict:
        """这一页此刻屏幕上写着什么：`{"lines": [几行摘要], "detail": "看得见的全部字"}`（`activity/env_screen.py`）。
        壳层只问摆在屏幕上的页（`MainWindow.agent_env`），摘要每一轮摆进【应用此刻的样子】、全的只在模型调
        `screen_read` 时交。**界面线程上、不连库、不问模型、只摘看得见的、口令框不取**；缺省照阅读先后整页摘，
        有要紧东西的页（整理、核对、资源、报价…）覆盖它、把要紧的排在前面，设置这类页只交组名。"""
        from activity.env_screen import default_screen

        return default_screen(self)

    def can_handle_back(self) -> bool:
        """此刻按「返回」本页会不会自己接（`handle_back` 会不会返回 True）。壳层拿它决定「返回」键
        亮不亮：没有跳转历史时，只要本页有里面那一层可回，键也要亮。**答案变了要 emit
        `back_state_changed`**，壳层才会重算。缺省不接。"""
        return False
