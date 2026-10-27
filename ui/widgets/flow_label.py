"""自动换行的正文标签：高度恒按**当前实际宽度**计算。

为什么需要这个类（2026-08-27 离屏实测定位）：
QLabel 开了 wordWrap 之后，它的 `sizeHint()` / `minimumSizeHint()` 是按 Qt 内部的
「自然换行宽度」（约 560px 的黄金比例启发式）算高的，**不是按它实际被摆放的宽度**。
在对话页里列宽是 760px，于是每条消息报出来的高度比真实需要的多约 108px。

这个偏差会被放大：
    QLabel 偏大的 minimumSizeHint
      → 沿 MessageBlock → column → canvas 逐层累加
      → QScrollArea(widgetResizable=True) 内部取 `qMax(minimumSizeHint, heightForWidth(视口宽))`
        —— **偏大的那个胜出，正确的 heightForWidth 被丢掉**
      → canvas 被 resize 得比内容高出几百到上千像素
      → 消息列末尾的 addStretch() 把这段虚高全吸成「最后一条消息下方的空白」
      → setValue(maximum) 忠实地滚进那片空白，用户只看得到最后一两行

实测数据（12 条中等长度回答）：canvas 实际 2744px、真正需要 1448px、**虚高 1296px**，
滚到底后最后一条消息的可见高度为 **0px**（整屏空白）。

所以修法不在滚动时序（调 QTimer 延时/重试都治不好——maximum 本身就是错的），
而在这里：让高度口径与实际宽度一致。

配套的另外两处改动见 activity/chat_activity.py：
① 消息列末尾不再放 addStretch（移到外层 canvas）；② 滚动改「粘底」而非一次性定时器。

**高度记一笔（2026-10-04，卡顿排查 F9-1）**：`sizeHint` 与 `minimumSizeHint` 都走 heightForWidth，
一次布局里同一个宽度会被问四五遍，而开着「可选中」的 QLabel 每问一遍都要把整段字重新排一次版。
200 轮的对话开关 AI 栏、拖分栏、缩窗口，cProfile 里七成的时间都花在这上面。所以记住**上一次**
问的宽度、文字和答案，同样的再问就直接给——**给的数与 QLabel 自己算的一个像素不差**，
只是不再重复算。字体、样式、调色板、内容边距一变就清掉；换互动方式（可选中 / 不可选中，流式输出时
正文先不给选中）也清掉：两种情况下 QLabel 走的是两条排版路，高度可能差一两个像素。

**按宽度记几份，不只记上一次（2026-10-04 D12 复核）**：一次布局里同一个标签会被问 4～7 个**不同**的宽度
（640 / 610 / 642 / 1151 / 532…：滚动区、列、气泡各问一遍），只记上一次的话几乎每问都落空——
长对话点一次「更早的对话」实测真排版 5840 次、卡 1.3～3.5 秒且越点越慢。现在同一段文字下按宽度记最多
`_HFW_KEEP` 份（满了丢最早记的那份），文字一换整份重来；作废的时机与上面一样。
"""

from __future__ import annotations

import html

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtWidgets import QLabel, QSizePolicy, QWidget

#: 同一段文字下按宽度记几份高度（见文件头「按宽度记几份」）
_HFW_KEEP = 8

#: 正文里的网址（2026-10-12 联网查：回答里的来源网址要点得开）。先按「http(s):// 到下一个空白」抓，
#: 再把尾巴上黏着的标点还给正文——`sanitize` 把 `[字](网址)` 改成「字（网址）」，模型也常在网址后面直接接句号，
#: 不还回去点开的就是 `…/c1048）` 这种打不开的地址。
#: 网址认法只此一份（2026-10-27 挪进 `bll/widgets/chat_text.py`，网页版同一份）
from bll.widgets.chat_text import URL_RE as _URL_RE  # noqa: E402
from bll.widgets.chat_text import URL_TRAIL as _URL_TRAIL  # noqa: E402

#: 这几种变化之后记下的高度作废（字号、QSS、主题、内容边距都可能改排版）
_RESET_EVENTS = (QEvent.Type.FontChange, QEvent.Type.StyleChange, QEvent.Type.PaletteChange,
                 QEvent.Type.ContentsRectChange)


class FlowLabel(QLabel):
    """按实际宽度算高的自动换行标签。用于消息正文、工具结果、确认卡参数等长文本。"""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        #: heightForWidth 记下的高度：这段文字（`_hfw_text`）下 {宽: 高}；见文件头「高度记一笔」
        self._hfw_text: str | None = None
        self._hfw_memo: dict | None = None
        self.setWordWrap(True)
        self.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    # ---- 尺寸口径：一律按当前宽度算，不用 Qt 的自然换行宽度 ----

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(0, self._height_for(self.width()))

    def sizeHint(self) -> QSize:  # noqa: N802
        w = max(1, self.width())
        return QSize(w, self._height_for(w))

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        text = self.text()
        memo = getattr(self, "_hfw_memo", None)
        if memo is None or getattr(self, "_hfw_text", None) != text:
            memo = {}
            self._hfw_memo = memo
            self._hfw_text = text
        w = int(width)
        h = memo.get(w)
        if h is None:
            h = super().heightForWidth(width)
            if len(memo) >= _HFW_KEEP:
                memo.pop(next(iter(memo)))      # 满了丢最早记的那份
            memo[w] = h
        return h

    def changeEvent(self, event) -> None:  # noqa: N802
        if event.type() in _RESET_EVENTS:
            self._hfw_memo = None
        super().changeEvent(event)

    def setTextInteractionFlags(self, flags) -> None:  # noqa: N802
        super().setTextInteractionFlags(flags)
        self._hfw_memo = None
        self.updateGeometry()           # 两种互动方式排版路不同，高度要重报

    def _height_for(self, width: int) -> int:
        w = max(1, int(width))
        h = self.heightForWidth(w)
        if h <= 0:                      # 空文本或尚未布局：给一行的高度兜底
            h = self.fontMetrics().height()
        return h

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        # 宽度变了高度就得重算，否则父布局仍按旧宽度的高度摆放
        if event.oldSize().width() != event.size().width():
            self.updateGeometry()

    def setText(self, text: str) -> None:  # noqa: N802
        super().setText(text)
        self.updateGeometry()           # 流式追加时每次都要重报高度

    def set_text_with_links(self, text: str) -> None:
        """摆一段纯文字，其中的网址做成能点开的链接（2026-10-12 联网查）。

        没有网址的照纯文字摆（`PlainText`，不让 Qt 按 AutoText 猜）；有网址才转成 HTML：正文逐字转义、
        `\\n` 换 `<br>`、网址包成 `<a href>`，`RichText` + `setOpenExternalLinks(True)`，并补上
        `LinksAccessibleByMouse`（没有这一位 openExternalLinks 不起作用）。`text()` 交回的是摆上去的那份
        （有网址时是 HTML），原文由调用方（`MessageBlock.text()`）自己留着。
        """
        text = str(text or "")
        self._hfw_memo = None           # 换了排版格式，记下的高度作废
        if not _URL_RE.search(text):
            self.setTextFormat(Qt.TextFormat.PlainText)
            self.setText(text)
            return
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setOpenExternalLinks(True)
        self.setTextInteractionFlags(self.textInteractionFlags()
                                     | Qt.TextInteractionFlag.LinksAccessibleByMouse)
        self.setText(linkify_html(text))


def linkify_html(text: str) -> str:
    """纯文字 → 带 `<a href>` 的 HTML（只此一处；`set_text_with_links` 用，测试也拿它单独验）。"""
    parts: list[str] = []
    last = 0
    for m in _URL_RE.finditer(text):
        url = m.group(0)
        trail = ""
        while url and url[-1] in _URL_TRAIL:
            trail = url[-1] + trail
            url = url[:-1]
        parts.append(html.escape(text[last:m.start()], quote=False))
        if url:
            parts.append(f'<a href="{html.escape(url, quote=True)}">{html.escape(url, quote=False)}</a>')
        parts.append(html.escape(trail, quote=False))
        last = m.end()
    parts.append(html.escape(text[last:], quote=False))
    return "".join(parts).replace("\n", "<br>")
