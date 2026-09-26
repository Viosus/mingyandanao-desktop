"""核对框：一个能拖文件进来、也能点开选文件的框（2026-09-11 用户改核对页逻辑）。

用户原话：「去掉跑核对按键，把文件拖进核对框1、核对框2进行自动核对，点击核对框可以
打开当前订单文件夹或者选择一个订单文件夹，以选择其中文件」。

本组件只管三件事，业务一件不碰（铁律 9）：
1. 收文件——拖进来的、页面塞进来的，文件夹在 `bll.check.from_files.expand_paths`
   里摊平成文件清单（口径与客户资料源扫描同一份）；
2. 报状态——框里装着什么、每份文件读出了什么或**为什么没读**，逐行如实列出；
3. 发信号——`changed`（框里的文件变了，页面据此自动重跑核对）、`clicked`
   （人点了这个框，页面据此弹「从哪儿选文件」的菜单）。

纯文字，无图标无 emoji（铁律 5）。拖放高亮靠 `dragOver` 属性 + qss，不画图形
（2026-09-15 加强：2px 描边 + 换底 + 标题变色，原先只换 1px 边框，两个框并排时看不出）。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from bll.widgets.theme import T
from ui.styles.loader import mark_card, refresh_style_tree

_EMPTY_HINT = ("把料单、合同、任务单、图纸拖到这里\n"
               "或者点一下这个框，从这一单的文件里选（含云端）")


class CheckDropBox(QFrame):
    """一个核对框。"""

    #: 框里的文件变了（拖进来、选进来、清空）——页面收到就重跑核对
    changed = Signal()
    #: 人点了这个框——页面收到就弹「从哪儿选文件」的菜单
    clicked = Signal()

    def __init__(self, title: str, parent: QWidget | None = None, *,
                 empty_hint: str = "", single: bool = False) -> None:
        """`empty_hint` / `single` 是 2026-09-15 给格式页加的两个可选项，缺省行为与核对页逐字不变。

        `single=True` = 这个框只装一份（再拖一份就换掉前一份）。格式页要的是这个：
        转格式的整条链从头到尾只认一份源文件（`_source_path`），框里摆两份却只转一份，
        是「界面说的和实际做的不一样」——那比只装一份难用得多。
        """
        super().__init__(parent)
        self._single = bool(single)
        #: 路径 → 给人看的名字。云端取回的文件在缓存里叫 <sha256>.xlsx（内容寻址），
        #: 框里要显示它在库里登记的原名，不然人看到的是一串哈希（2026-09-15 实测踩到）
        self._names: dict[str, str] = {}
        self.setObjectName("checkDropBox")
        mark_card(self)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumWidth(T.px(260))
        self._paths: list[str] = []

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(12), T.px(10), T.px(12), T.px(10))
        col.setSpacing(T.px(4))

        #: 框的名字本身（「核对框 1」）。`title()` 恒回它——页面拿它当框的标识
        #: （`describe_boxes`、跨框发现的 where、`_on_box_checked` 里按 label 找框），
        #: 标题标签上显示的是它加上角色词（见 `_render_title`），两者不能混。
        self._title_text = title
        # 这一框是干嘛的（2026-09-20 用户：「核对框 1 应该是正确的文件，核对框 2 才是
        # 需要核对的文件，这个逻辑要和用户理清楚，可以在框里的描述里简短说一下」）。
        # **这不是新规矩，是把已经在跑的规矩说出来**：`cross_box._piece_diff` 里
        # `expected` 取的是前一个框、`actual` 与 `spot`（双击打开的那一份）取的是后一个框
        # ——「框 1 当范本、错误记在框 2 上」2026-09-16 就落了代码，只是界面上一个字没写，
        # 人只能靠猜。原先是标题下面单独一行整句；2026-09-25 用户拍板「备注式的叙述全砍」，
        # 改成折进标题——「核对框 1 · 范本」，整句留在标题的 tooltip 里。
        # 空串 = 标题只有名字（格式页那两个框没有范本/被查之分）。
        self._role_text = ""
        self._title = QLabel(title)
        self._title.setObjectName("checkDropTitle")
        col.addWidget(self._title)

        self._state = QLabel("空的")
        self._state.setObjectName("checkDropState")
        self._state.setWordWrap(True)
        col.addWidget(self._state)

        self._hint = QLabel(empty_hint or _EMPTY_HINT)
        self._hint.setObjectName("checkDropHint")
        self._hint.setWordWrap(True)
        col.addWidget(self._hint)

        self._list = QListWidget()
        self._list.setObjectName("checkDropList")
        self._list.setWordWrap(True)
        self._list.setFrameShape(QFrame.Shape.NoFrame)
        self._list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        # 竖向 Ignored：文件多了让**列表自己滚**，别把框顶高、顶到被外面那条裁掉
        # （2026-09-11 截图实见：第 3 份文件的「为什么没读」正好被裁在半句上，
        #  而「为什么没读」恰恰是这一栏最要紧的一句）
        self._list.setSizePolicy(QSizePolicy.Policy.Expanding,
                                 QSizePolicy.Policy.Ignored)
        # 列表自己不收拖放（dragDropMode 默认 NoDragDrop）——Qt 会把拖放事件交给父级，
        # 也就是本框；点击则靠 viewport 的事件过滤器转成 clicked。
        self._list.viewport().installEventFilter(self)
        self._list.hide()
        col.addWidget(self._list, stretch=1)

        self._set_drag_over(False)

    # ------------------------------------------------------------ 对外

    def paths(self) -> list[str]:
        return list(self._paths)

    def display_name(self, path: str) -> str:
        """这份文件给人看的名字：登记过原名的用原名，否则用文件名。"""
        return self._names.get(path) or Path(path).name

    def add_paths(self, paths, *, names: dict | None = None) -> tuple[int, str]:
        """把这些路径加进框里。返回 (新增了几份, 中文说明)。文件夹会摊平成里面的单据。

        `names`：路径 → 原名（可选）。从云端取回的文件本机叫哈希名，调用方把库里的原名带过来。
        """
        from bll.check.from_files import expand_paths

        files, note = expand_paths(paths)
        if self._single and files:
            # 只装一份：换掉前一份，而不是往上堆。不走 clear_files（那会多发一次 changed，
            # 页面就会先按「空的」重刷一遍，界面闪一下）
            self._paths = []
            self._names = {}
            self._list.clear()
        for p, n in (names or {}).items():
            if n:
                self._names[str(p)] = str(n)
        known = {p.lower() for p in self._paths}
        added: list[str] = []
        for p in files:
            if p.lower() in known:
                continue                  # 同一份文件拖两次只算一次
            known.add(p.lower())
            added.append(p)
        if self._single and len(added) > 1:
            dropped = len(added) - 1
            added = added[-1:]
            note = ((note + " ") if note else "") + f"这个框一次只转一份，用最后那份；另外 {dropped} 份没收。"
        if not added:
            said = "这些文件框里已经有了。" if files else (note or "没有可以核对的文件。")
            return 0, said
        self._paths.extend(added)
        self._show_pending()
        self.changed.emit()
        said = f"「{self._title_text}」收进 {len(added)} 份文件。"
        return len(added), (f"{said}{note}" if note else said)

    def clear_files(self) -> None:
        if not self._paths:
            return
        self._paths = []
        self._names = {}
        self._list.clear()
        self._list.hide()
        self._hint.show()
        self._state.setText("空的")
        self.changed.emit()

    def set_title(self, text: str) -> None:
        self._title_text = str(text or "")
        self._render_title()

    def title(self) -> str:
        """框的名字（「核对框 1」），不带角色词——它是页面里这一框的标识。"""
        return self._title_text

    def set_role(self, text: str) -> None:
        """这一框在核对里是什么角色（范本 / 被查）。

        整句（「范本：放你确认没问题的那一份」）由页面给；标题上只摆第一个全角冒号
        之前那个词，整句进标题的 tooltip。空串 = 标题只有名字。
        """
        self._role_text = str(text or "")
        self._render_title()

    def role(self) -> str:
        """页面给的那整句角色说明（空串 = 没有角色）。"""
        return self._role_text

    @staticmethod
    def role_word(text: str) -> str:
        """整句角色说明里摆到标题上的那个词：第一个「：」之前的部分。"""
        return str(text or "").split("：", 1)[0].strip()

    def _render_title(self) -> None:
        word = self.role_word(self._role_text)
        self._title.setText(f"{self._title_text} · {word}" if word else self._title_text)
        self._title.setToolTip(self._role_text)

    def show_reading(self) -> None:
        """正在读这一框的文件（读一份 380 页的任务单要几秒，别让框看着像没反应）。"""
        if self._paths:
            self._state.setText(f"{len(self._paths)} 份文件，正在读…")

    def set_result(self, state_text: str, entries: list[tuple[str, str]]) -> None:
        """读完之后的样子。`entries` 是 (文件名, 读出了什么/为什么没读)。"""
        self._state.setText(state_text or "空的")
        self._list.clear()
        for name, note in entries:
            item = QListWidgetItem(f"{name}\n{note}" if note else name)
            item.setToolTip(note or name)
            self._list.addItem(item)
        self._list.setVisible(bool(entries))
        self._hint.setVisible(not entries)

    # ------------------------------------------------------------ 交互

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        """点在文件清单上也算点这个框。"""
        if (obj is self._list.viewport()
                and event.type() == QEvent.Type.MouseButtonRelease):
            self.clicked.emit()
            return True
        return super().eventFilter(obj, event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self._set_drag_over(True)

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        # 这里也置一次位：拖着在两个框之间来回移动时，离开 A 会触发 A 的
        # dragLeaveEvent，而 B 只在**首次**进入时收到 dragEnterEvent——
        # 从 B 移回 A 再移回 B，B 的高亮就不再亮了。
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self._set_drag_over(True)

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        self._set_drag_over(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802
        self._set_drag_over(False)
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if not paths:
            return
        event.acceptProposedAction()
        self.add_paths(paths)

    # ------------------------------------------------------------ 内部

    def _set_drag_over(self, on: bool) -> None:
        if self.property("dragOver") == ("true" if on else "false"):
            return                      # dragMoveEvent 每动一像素来一次，别白刷样式
        self.setProperty("dragOver", "true" if on else "false")
        # **必须刷整棵树**：标题与提示文字的高亮写成 `[dragOver=true] #checkDropTitle`
        # 这种后代选择器，Qt 不会因为祖先的动态属性变了就重算后代（见 loader 注释）。
        refresh_style_tree(self)

    def _show_pending(self) -> None:
        """还没读之前先把文件名摆出来——拖完一片空白，人会以为没收到。"""
        self.set_result(f"{len(self._paths)} 份文件，正在读…",
                        [(self.display_name(p), "") for p in self._paths])
