"""底部状态条：左=状态色块 + 状态文案，右=数据统计 / 连库状态。

改造自 D:/GlassApp正式版/ui/widgets/footer_bar.py（统计文案换成订单口径）。

2026-09-15 第二轮改版（用户报「页底一直有红色的数据库链接提示，这个提示一直没正确显示」）
--------------------------------------------------------------------------------
查实是三件事叠在一起，不是一个 bug：
① **常态底色是满宽的 brand.accent #9A4A10**，深褐橙压在深色界面上读作暗红——用户眼里
   的「红色提示」就是这条常态色带，而真正的 alarm 红底（补传上云失败才亮）在他那台机器上
   从没出现过。现在常态是壳层灰（同顶栏），只有 alarm 才红。
② **右边那句被截成 38 字加「…」**（`main_window.refresh_footer_stats` 的老写法）：
   「这台机器还没登录过公司账号。公司数据库要登录之后才能连——到设置页「账号与权…」
   ——半句话，指路的那半截正好被切掉。现在**不截断**：短句放在条上、全文放 tooltip、
   点一下直接去设置页。半句话比啰嗦严重得多，这条口径全仓通用。
③ **左边那句「系统运行正常」是没查过的话**，而右边同时写着连不上库——同屏自相矛盾。
   现在左边跟着真实状态走（`set_status`）。**2026-09-28 铁律 12 起左边闲着时是空的**：
   「系统运行正常」一次都不写（它是闲话，不是数据）；右边统计在读出来之前也是空的
   （原先挂着「正在读取统计…」）；时钟不配悬停说明（原先那句「厂里的时间……」是说明）。
   底栏只放数据（统计、时钟、上传进度）与结果（刚做的那一下成没成、为什么）。

三个写入者、三条通道，**互不覆盖**（原先「返回上一页」那句会把补传报警的文字整个盖掉）：
- `set_status(text)`：常驻状态（公司数据库未连接；空串 = 没什么要说）；
- `set_alarm(active, message)`：报警（补传上云失败），红底白字，压过状态；**传成了要清**；
- `notice(text, ms)`：几秒钟的一句话（「没有可返回的上一页」），过时自动回到原来那句，
  报警亮着时只在报警文字上短暂替换、不改报警状态。
条上显示的永远是 `_compose()` 算出来的那一句，谁都不直接 setText。

上传进度（2026-09-27 #13b，用户「上传的文件如果在上传中，给一个小的环形的进度条说明进度」）
---------------------------------------------------------------------------------------
右半边、统计那句左边，一枚 `RingProgress` 环 + 一句短字（「正在上传 料单.xls　35%」），全文进 tooltip
（数据：`tips.data_tip`）。
壳层把 `set_progress` / `clear_progress` 注到每一页的 `progress_sink` / `progress_done` 上，
上传线程的进度信号排队送到这里（本方法只在主线程被调）。没在传时两件都藏着，不占地方。
"""

from __future__ import annotations

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QWidget

from bll.widgets.theme import T
from ui.styles.loader import refresh_style
from ui.widgets.ring_progress import RingProgress
from ui.widgets.tips import data_tip

#: 底栏上文件名最多露几个字，再长从中间省略（全名在 tooltip 里）
_LABEL_MAX = 18

#: 「没有可返回的上一页」这类一句话在条上停多久（毫秒）
_NOTICE_MS = 4000


class FooterBar(QFrame):
    #: 右边那句连库状态被点了（只在它是「有问题」状态时才发）——壳层接去设置页
    stats_clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("footerBar")
        # 2026-09-24 改版：36 → 30，得到式外壳里它是内容区底下一条细状态条
        self.setFixedHeight(T.px(30))
        self.setProperty("alarm", "false")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 0, 24, 0)
        layout.setSpacing(10)

        self._alarm_strip = QFrame()
        self._alarm_strip.setObjectName("alarmStrip")
        layout.addWidget(self._alarm_strip, alignment=Qt.AlignmentFlag.AlignVCenter)

        self._alarm_text = QLabel("")
        self._alarm_text.setObjectName("alarmText")
        layout.addWidget(self._alarm_text)
        layout.addStretch()

        # 上传进度（见文件头）：环 + 短字，没在传时藏着
        self._ring = RingProgress(size=T.px(16))
        layout.addWidget(self._ring, alignment=Qt.AlignmentFlag.AlignVCenter)
        self._ring_text = QLabel("")
        self._ring_text.setObjectName("footerRingText")
        self._ring_text.hide()
        layout.addWidget(self._ring_text)

        # **初始文字不能是一句结论**（2026-09-15 用户报「为什么一直显示数据库未连接」的根因）：
        # 原先写死「数据库未连接」，而 `refresh_footer_stats` 只在「某页改了影响阶段的数据」时才被调用
        # ——开机后没人调过它，于是库明明连得好好的，底栏一直挂着那句假话。2026-09-28 起开机时是空的
        # （原先「正在读取统计…」是一句闲着就挂上的话，铁律 12）：读出来才有字，连不上就说连不上
        self._stats = QLabel("")
        self._stats.setObjectName("footerStats")
        self._stats.setProperty("problem", "false")
        layout.addWidget(self._stats)

        # 时钟（2026-09-24 改版从退休的顶栏搬来，**不是删掉**）：显示的是厂里的时间（北京时间，
        # 与公司库一致），不跟这台电脑的时区走——开发机在美东时差 12 小时，看错过不止一次。
        # 不配悬停说明（铁律 12）
        self._clock = QLabel("")
        self._clock.setObjectName("footerClock")
        layout.addWidget(self._clock)
        self._clock_timer = QTimer(self)
        self._clock_timer.timeout.connect(self._tick)
        self._clock_timer.start(1000)
        self._tick()

        # 三条通道各自的当前值；条上显示的是它们合成出来的那一句（闲着时三样都空，条上就是空的）
        self._status = ""
        self._alarm_msg = ""
        self._notice_text = ""
        self._notice_timer = QTimer(self)
        self._notice_timer.setSingleShot(True)
        self._notice_timer.timeout.connect(self._end_notice)
        self._stats_problem = False
        self._compose()

    # ---- 右边：统计 / 连库状态 ----

    def set_stats(self, text: str, *, tooltip: str = "", problem: bool = False) -> None:
        """右边那句。`problem=True` 表示这是「连不上库」一类的状态：字色提一档、可点、
        鼠标变手型。**全文放 tooltip，条上那句不许截成半句**（见文件头 ②）。"""
        self._stats.setText(text)
        # 悬停里是那句原因的**全文**（条上只放第一句）：数据，不是说明
        data_tip(self._stats, tooltip or "")
        self._stats_problem = bool(problem)
        self._stats.setProperty("problem", "true" if problem else "false")
        self._stats.setCursor(Qt.CursorShape.PointingHandCursor if problem
                              else Qt.CursorShape.ArrowCursor)
        refresh_style(self._stats)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if self._stats_problem and self._stats.geometry().contains(event.pos()):
            self.stats_clicked.emit()
            return
        super().mousePressEvent(event)

    # ---- 右边：上传进度 ----

    def set_progress(self, done: int, total: int, label: str = "", verb: str = "") -> None:
        """上传走到 `done / total`（字节）。`total == 0` 等于没东西可显示，环与字都藏起来；
        `total < 0` = 不知道总量（2026-10-04：明言AI 解析入库之后的自动核对没有字节数可报），
        环像转圈一样转、字里不写百分比。
        `verb` 是这一趟在干什么（`UploadTask.progress` 第四格）：取回云端文件时不许写「正在上传」。"""
        if total < 0:
            self._ring.set_indeterminate(label)
            name = _shorten(str(label or ""))
            verb = str(verb or "正在处理")
            self._ring_text.setText(f"{verb} {name}" if name else verb)
            data_tip(self._ring_text, self._ring.tooltip_text())
            self._ring_text.show()
            return
        self._ring.set_progress(done, total, label, verb)
        if self._ring.isHidden():
            self._ring_text.setText("")
            data_tip(self._ring_text, "")
            self._ring_text.hide()
            return
        pct = int(round(self._ring.fraction * 100))
        name = _shorten(str(label or ""))
        verb = str(verb or "正在上传")
        self._ring_text.setText(f"{verb} {name}　{pct}%" if name else f"{verb}　{pct}%")
        # 全名与字节数（条上的文件名从中间省略了）：数据
        data_tip(self._ring_text, self._ring.tooltip_text())
        self._ring_text.show()

    def clear_progress(self) -> None:
        """传完了 / 没在传：环与字都藏起来（上传任务的 `finished` 接这里）。"""
        self._ring.clear()
        self._ring_text.setText("")
        data_tip(self._ring_text, "")
        self._ring_text.hide()

    @property
    def progress_showing(self) -> bool:
        return not self._ring.isHidden()

    @property
    def progress_text(self) -> str:
        return self._ring_text.text()

    # ---- 左边：状态 / 报警 / 一句话 ----

    def set_status(self, text: str) -> None:
        """常驻状态那句（公司数据库未连接、刚做完那一下的结果）；空串 = 没什么要说，条上就空着
        （**不补「系统运行正常」**，铁律 12）。报警亮着时先记着，报警清了再露出来。"""
        self._status = (text or "").strip()
        self._compose()

    def set_alarm(self, active: bool, message: str = "") -> None:
        text = (message or "").strip()
        if active:
            self._alarm_msg = text or "系统故障"
        else:
            self._alarm_msg = ""
            if text:
                # 老调用方（「返回上一页」）拿 set_alarm(False, 一句话) 当提示用——
                # 照旧显示那句，但走 notice 通道，几秒后回到状态句，不再永久盖住
                self.notice(text)
                return
        self._compose()

    def notice(self, text: str, ms: int = _NOTICE_MS) -> None:
        """在条上说一句几秒钟的话，过时自动回到原来那句。不改报警状态。"""
        self._notice_text = (text or "").strip()
        if not self._notice_text:
            return
        self._notice_timer.start(max(500, int(ms)))
        self._compose()

    def _end_notice(self) -> None:
        self._notice_text = ""
        self._compose()

    def _compose(self) -> None:
        alarm = bool(self._alarm_msg)
        self.setProperty("alarm", "true" if alarm else "false")
        self._alarm_text.setText(self._notice_text or self._alarm_msg or self._status)
        refresh_style(self)
        refresh_style(self._alarm_strip)
        refresh_style(self._alarm_text)
        refresh_style(self._stats)

    def _tick(self) -> None:
        from bll import clock

        text = clock.now().strftime("%Y/%m/%d %H:%M")
        if text != self._clock.text():          # 一分钟才变一次，别每秒重排一遍
            self._clock.setText(text)

    # ---- 测试与壳层要看的 ----

    @property
    def alarm_active(self) -> bool:
        return bool(self._alarm_msg)

    @property
    def status_text(self) -> str:
        return self._status


def _shorten(name: str) -> str:
    """文件名太长从中间省略；全名在 tooltip 里，条上那句不许把整条底栏撑爆。"""
    if len(name) <= _LABEL_MAX:
        return name
    head = _LABEL_MAX // 2
    tail = _LABEL_MAX - head - 1
    return name[:head] + "…" + name[-tail:]
