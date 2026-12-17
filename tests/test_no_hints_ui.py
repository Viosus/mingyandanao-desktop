"""铁律 12 护栏：界面上不写提示（2026-09-28 立）。

用户原话：「你做设计的习惯太差，很喜欢在一个功能旁边加很多备注，我现在需要你系统性地排查所有的提示，
不管有没有用，全部都删掉，如果我需要我会让你加回来。把这一条写进铁律里面。」

界面上的字只许是三样：**名字**（页 / 键 / 字段 / 菜单项 / 表头；只有图标的键，悬停与读屏名就是名字
本身）、**数据**（库里、文件里、算出来的；含「未提供」、截短那一格的全文悬停、核对报告、AI 说的话）、
**结果**（刚做的那一下成没成、做到哪、做不成的原因——一句话说完就停，不接「请稍后再试」「联系管理员」
「到 X 页…」「点「X」」「也可以」「双击 / 右键 / 按 Enter」）。

两道扫描，外加证明扫描真能逮住东西的几条：

1. **源码扫描**（AST，不看注释与 docstring；不用 `ast.unparse`——Win7 那一版是 Python 3.8）：
   `activity/` 与 `ui/` 里
   - `setToolTip` / `setPlaceholderText` / `setStatusTip` / `setWhatsThis`（含页签、工具箱那几个同族）
     只许出现在 `ui/widgets/tips.py`（清空 `""` 不算）——别处一律走 `name_tip` / `data_tip` /
     `item_data_tip` / `bare_placeholder`，或者 `IconButton(label=…)`；
   - 不许 `setToolTipsVisible(True)`（菜单项的悬停会冒出来——菜单项只有名字）；
   - 不许碰 `ToolTipRole`（塞进格子 / 下拉项，或在模型的 `data()` 里按它回话，都是给一格配悬停）；
     自己接 `QEvent.ToolTip` 用 `QToolTip.showText` 当场弹一句的，同样算设悬停；
   - 模块 / 类一级不许有叫 `…_TIP / _HINT / _NOTE / _PURPOSE / _EXPLAIN / _WHY` 的常量
     （这几个名字本身就是「一句说明」的意思；真不是的——比如动作串——登记放行）；
   - `QLabel("…")` / `FlowLabel("…")` 的字面量要短（12 个字以内）、不带句读，
     除非那枚标签的 objectName 在 `DATA_LABELS` 里（装的是数据或结果）；
   - `IconButton` 给了 `label=` 就不许再给第二个参数（按位置给、按 `tooltip=` 给是同一个形参；
     那一句不上屏，留着就是死字）；没给 `label=` 时第二个参数就是名字，同样要短；
   - `name_tip(w, "…")` 的字面量要是个名字（它把悬停与读屏名设成同一句，运行时「悬停 = 读屏名」
     对一句说明照样成立，所以在源码里就拦）；
   - 不是 docstring、不是日志的中文字串里不许有「下一步」的记号（`_TAIL_MARKERS`）；
   - 也不许有「提醒」的记号（`_REMINDER_MARKERS`，2026-10-15 用户：「不要出现任何关于ai的工作状况的
     提醒文字，比如"ai读出..."，"复查多处没守住"，这些提醒文字系统性的全删」「检查所有页面上的提醒文字，
     全删」）：「AI 看出来的」「需人工核实」「（AI 读）」「AI 正在…」「复查…没守住」「数字回查」
     「删了找不回来」这一族。只给模型看的提示词里出现这些字样的，登记放行（`rule="reminder"`）。
   **bll 里会上屏的那几个消息模块**（`BLL_MESSAGE_MODULES`，第三波收过的）也扫，只查「下一步」与「提醒」
   这两条——那些话进底栏悬停、账号键悬停、整理页状态行，界面这边一个字面量都看不见。
   放行一律登记在 `tests/hint_allowlist.py`，而且每条放行都得还逮得到东西。
2. **运行时扫描**：把每一页（`test_plain_text_ui` 那份名单外加 Excel 与表单两页）单独建出来、
   `on_enter(None)` 走一遍（conftest 给的是空的沙箱库），再建一个真 MainWindow（十五页都进一遍、
   眼睛、四个泡、眼睛小窗借三种页面），外加现建现弹的那几扇窗：
   - 每个控件的悬停：空，或打了 `tipKind="data"`，或 = 读屏名 / 它自己的字**而且像个名字**
     （控件本身登记成数据标签的除外）；
   - 每个占位：8 个字以内、不带标点、没有下一步的记号（首页那一句用户点名要留，见 `PLACEHOLDERS`）；
   - 每页状态行 `_hint`：空，或者就是 `IDLE_FACTS` 里那一句空状态事实；提示条（HintBar）一律收着；
     阶段底栏（stageFooter）不许回来；
   - 每枚看得见的标签与按钮：短、不带句读，或者 objectName 在 `DATA_LABELS` 里；
   - 格子（表、列表、树）的悬停：空，或 = 格子里的字，或经 `item_data_tip` 标成数据；
     表头与下拉项里没有下一步的记号；
   - **「下一步」的记号每一句都查**：每一句悬停（数据悬停、格子上的数据悬停、页签悬停也算）、
     每枚标签与按钮上的字（数据标签也算、藏着的也算）。DATA_LABELS 与 `tipKind` 只放宽长短与句读，
     不放宽这一条——结果照样一句话说完就停；
   - `main.selftest_menu_targets` 里每个菜单真 exec 一遍：`toolTipsVisible()` 是 False、
     菜单项没有另配悬停、菜单项的名字里没有下一步的记号。
3. **护栏本身要能逮住东西**：造一段违规源码、一棵违规控件树、一个开着悬停的菜单，逐条逮给你看。

Win7 那一版（PySide2 / Qt5，没有 QtPdf）同样能跑：建不起来的那几扇（要 QtPdf 的）跳过，不判红。
"""

from __future__ import annotations

import ast
import importlib
import os
import re
import sys
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import Qt, QTimer  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QAbstractButton,
    QApplication,
    QComboBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QMenu,
    QPlainTextEdit,
    QTableWidget,
    QTabBar,
    QTextEdit,
    QTreeWidget,
    QWidget,
)

from tests import hint_allowlist as allow  # noqa: E402
from tests.every_row import every_row

_app = QApplication.instance() or QApplication([])

# ======================================================================= 判据（两道扫描共用）

#: 「下一步」的记号：结果句后面接的这些，就是提示（铁律 12）。
#: 「后重试」「请检查」「请联系」「请管理员」是 2026-09-28 复核补的：铁律 6 原先的例子
#: 「连不上模型服务，请检查网络后重试」一个旧记号都不含，护栏对着它是瞎的。
_TAIL_MARKERS = (
    "请稍后", "稍后再试", "请重试", "后重试", "联系管理员", "请联系", "请管理员", "请检查",
    "也可以", "也一样）", "按 Enter", "Enter）",
    "双击", "右键", "点「", "点一下", "点这里", "再点「", "到资源页", "去资源页", "到设置页",
    "去设置页", "先到", "先在", "拖到这里", "回车", "记得", "请到", "请先", "请在", "请核对",
)
#: 句读：名字里不会有，一句话里才有（冒号只算中间的——「客户：」这种字段名的尾巴不算）
_CLAUSE = "，。；：——！？…,;"
#: 占位里一个都不许有（占位只许是字段名本身）
_PLACEHOLDER_MARKS = "，。；：,.;:！？!?（）()「」—…、/／"
_NAME_MAX = 12
_PLACEHOLDER_MAX = 8
_CJK = re.compile(r"[\u4e00-\u9fff]")
_HINT_NAME = re.compile(r"(_TIP|_HINT|_NOTE|_PURPOSE|_EXPLAIN|_WHY)$")
_TAG = re.compile(r"<[^>]+>")


def _is_name(text: str) -> bool:
    """够短、不带句读——像个名字，不像一句话。"""
    text = _TAG.sub("", text or "").strip()
    text = text.rstrip("：:").strip()
    return len(text) <= _NAME_MAX and not any(c in text for c in _CLAUSE)


def _tail_marker(text: str) -> str:
    for marker in _TAIL_MARKERS:
        if marker in (text or ""):
            return marker
    return ""


#: 「提醒」的记号（2026-10-15 用户：「不要出现任何关于ai的工作状况的提醒文字，比如"ai读出..."，
#: "复查多处没守住"，这些提醒文字系统性的全删」「检查所有页面上的提醒文字，全删」）：
#: 讲 AI / 模型怎么干的活、靠不靠得住、做到哪了（署名、免责、过程报告、AI 当主语的进度），
#: 以及叫人小心的那几句（「找不回来」「要你来定」）。名字（「AI 核对」「让 AI 读」）不含这些字样。
_REMINDER_MARKERS = (
    "看出来的", "需人工核", "人工核实", "人工核对", "要人对着", "没守住", "复查",
    "AI 正在", "正在让 AI", "AI 体检", "（AI 读", "AI 没读", "交给 AI 读", "AI 读到", "AI 读过",
    "AI 按", "模型说明", "数字回查", "回查只查", "没用 AI", "由 AI 推断", "可能不准",
    "视觉模型抄", "视觉模型认", "视觉模型逐", "模型认的", "模型抄", "条规则填",
    "经过模型", "发给模型", "等它看图", "模型正在", "AI 这一步", "AI 那一步", "AI 这次",
    "签字盖章之前", "找不回来", "不可恢复", "要你来定", "需要人工",
)


def _reminder_marker(text: str) -> str:
    for marker in _REMINDER_MARKERS:
        if marker in (text or ""):
            return marker
    return ""


# ======================================================================= 1. 源码扫描

class Hit(NamedTuple):
    rule: str
    path: str
    scope: str
    line: int
    text: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line} [{self.rule}] {self.scope}：{self.text}"


#: 调了就是在设悬停 / 占位的那几个方法 → 规矩名
_TIP_CALLS = {
    "setToolTip": "tooltip-call", "setTabToolTip": "tooltip-call", "setItemToolTip": "tooltip-call",
    "setPlaceholderText": "placeholder-call",
    "setStatusTip": "statustip-call",
    "setWhatsThis": "whatsthis-call", "setTabWhatsThis": "whatsthis-call",
}
#: 同一件事的属性名写法（构造时的关键字参数、setProperty）
_TIP_PROPS = {"toolTip": "tooltip-call", "placeholderText": "placeholder-call",
              "statusTip": "statustip-call", "whatsThis": "whatsthis-call"}
#: 唯一可以直接调它们的文件
_TIPS_MODULE = "ui/widgets/tips.py"
#: 这些调用里的字只进日志 / 开发者，不上屏
_LOG_ROOTS = {"log", "_log", "logger", "_logger", "LOG", "_LOG", "logging", "warnings"}


def _dotted(node) -> str:
    """`self._x.y` 这种点号名（Python 3.8 没有 ast.unparse，自己拼；拼不出来回空串）。"""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _dotted(node.value)
        return f"{base}.{node.attr}" if base else ""
    return ""


def _call_name(node: ast.Call) -> str:
    f = node.func
    if isinstance(f, ast.Attribute):
        return f.attr
    if isinstance(f, ast.Name):
        return f.id
    return ""


def _str_const(node) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


class _Scanner(ast.NodeVisitor):
    def __init__(self, path: str) -> None:
        self.path = path
        self.hits: list[Hit] = []
        self._scope: list[str] = []
        self._docstrings: set[int] = set()
        self._quiet: set[int] = set()          # 日志、assert 里的字
        self._labels: list[dict] = [{}]        # 每个作用域：变量点号名 → (行, 字)
        self._names: list[dict] = [{}]         # 每个作用域：变量点号名 → objectName
        self._assigned_labels: set[int] = set()

    # ---------------------------------------------------------------- 作用域

    def _where(self) -> str:
        return ".".join(self._scope) or "<module>"

    def _hit(self, rule: str, line: int, text: str, scope: str = "") -> None:
        self.hits.append(Hit(rule, self.path, scope or self._where(), line, text))

    def _mark_docstring(self, body) -> None:
        if body and isinstance(body[0], ast.Expr) and _str_const(body[0].value) is not None:
            self._docstrings.add(id(body[0].value))

    def _open_frame(self) -> None:
        self._labels.append({})
        self._names.append({})

    def _close_frame(self) -> None:
        labels, names = self._labels.pop(), self._names.pop()
        for target, (line, text) in labels.items():
            name = names.get(target, "")
            if name and name in allow.DATA_LABELS:
                continue
            self._hit("label-literal", line, text)

    def _body_level(self, body, where: str) -> None:
        """模块 / 类一级的语句：常量名上的提示，与常量里的字（作用域记成常量名）。"""
        for st in body:
            targets = []
            if isinstance(st, ast.Assign):
                targets = st.targets
            elif isinstance(st, ast.AnnAssign) and st.value is not None:
                targets = [st.target]
            else:
                self.visit(st)
                continue
            names = [n.id for t in targets for n in ast.walk(t) if isinstance(n, ast.Name)]
            scope = ".".join(x for x in (where, names[0] if names else "") if x)
            for name in names:
                if _HINT_NAME.search(name):
                    self._hit("hint-name", st.lineno, name, scope=scope)
            self._scope.append(names[0] if names else "?")
            try:
                self.visit(st)
            finally:
                self._scope.pop()

    def visit_Module(self, node) -> None:  # noqa: N802
        self._mark_docstring(node.body)
        self._body_level(node.body, "")
        self._close_frame()

    def visit_ClassDef(self, node) -> None:  # noqa: N802
        self._mark_docstring(node.body)
        for d in node.decorator_list:
            self.visit(d)
        self._scope.append(node.name)
        self._open_frame()
        try:
            self._body_level(node.body, ".".join(self._scope))
        finally:
            self._close_frame()
            self._scope.pop()

    def visit_FunctionDef(self, node) -> None:  # noqa: N802
        self._mark_docstring(node.body)
        self._scope.append(node.name)
        self._open_frame()
        try:
            self.generic_visit(node)
        finally:
            self._close_frame()
            self._scope.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    # ---------------------------------------------------------------- 各条规矩

    def _quiet_all(self, node) -> None:
        for n in ast.walk(node):
            self._quiet.add(id(n))

    def visit_Assert(self, node) -> None:  # noqa: N802
        self._quiet_all(node)
        self.generic_visit(node)

    def visit_Assign(self, node) -> None:  # noqa: N802
        value = node.value
        if isinstance(value, ast.Call) and _call_name(value) in ("QLabel", "FlowLabel") and value.args:
            text = _str_const(value.args[0])
            if text and not _is_name(text):
                for t in node.targets:
                    key = _dotted(t)
                    if key:
                        self._labels[-1][key] = (node.lineno, text)
                        self._assigned_labels.add(id(value))
        self.generic_visit(node)

    def visit_Call(self, node) -> None:  # noqa: N802
        name = _call_name(node)
        root = _dotted(node.func).split(".")[0] if _dotted(node.func) else ""
        if name == "print" or root in _LOG_ROOTS:
            self._quiet_all(node)
        if name in _TIP_CALLS and self.path != _TIPS_MODULE:
            args = [a for a in node.args if not (isinstance(a, ast.Constant) and isinstance(a.value, int))]
            text = _str_const(args[0]) if args else None
            if text != "":
                shown = text if text is not None else "（算出来的字）"
                self._hit(_TIP_CALLS[name], node.lineno, f"{_dotted(node.func) or name}({shown[:60]})")
        if name == "showText" and _dotted(node.func).endswith("QToolTip.showText"):
            # 自己接 QEvent.ToolTip、当场弹一句的那种：同样是悬停，同样要登记
            self._hit("tooltip-call", node.lineno, "QToolTip.showText(…)")
        if self.path != _TIPS_MODULE:
            # 构造时按属性名顺手设的（`QPushButton("x", toolTip="…")`）与 `setProperty("toolTip", …)`
            props = [(k.arg, k.value) for k in node.keywords if k.arg in _TIP_PROPS]
            if name == "setProperty" and len(node.args) >= 2 and _str_const(node.args[0]) in _TIP_PROPS:
                props.append((_str_const(node.args[0]), node.args[1]))
            for prop, value in props:
                if _str_const(value) != "":
                    self._hit(_TIP_PROPS[prop], node.lineno, f"{prop}=…")
        if name == "setToolTipsVisible" and node.args:
            flag = node.args[0]
            if not (isinstance(flag, ast.Constant) and flag.value is False):
                self._hit("tooltips-visible", node.lineno, _dotted(node.func) or name)
        if name == "setObjectName" and node.args and isinstance(node.func, ast.Attribute):
            object_name = _str_const(node.args[0])
            target = _dotted(node.func.value)
            if object_name and target:
                self._names[-1][target] = object_name
        if name in ("QLabel", "FlowLabel") and node.args and id(node) not in self._assigned_labels:
            text = _str_const(node.args[0])
            if text and not _is_name(text):
                self._hit("label-literal", node.lineno, text)
        if name == "IconButton":
            self._icon_button(node)
        if name == "name_tip":
            self._name_tip(node)
        self.generic_visit(node)

    def _icon_button(self, node: ast.Call) -> None:
        label = next((k.value for k in node.keywords if k.arg == "label"), None)
        # 第二个参数按位置给、按关键字 `tooltip=` 给，是同一个形参（line_icons.IconButton）
        tip_node = node.args[1] if len(node.args) >= 2 else next(
            (k.value for k in node.keywords if k.arg == "tooltip"), None)
        second = _str_const(tip_node) if tip_node is not None else None
        if label is not None:
            if second:
                self._hit("iconbutton-name", node.lineno, f"给了 label= 还给第二个参数（不上屏的死字）：{second}")
            text = _str_const(label)
            if text and not _is_name(text):
                self._hit("iconbutton-name", node.lineno, text)
        elif second and not _is_name(second):
            self._hit("iconbutton-name", node.lineno, second)

    def _name_tip(self, node: ast.Call) -> None:
        """`name_tip(w, "…")`：悬停与读屏名同时设成这一句——它得是个名字。`name_tip` 把两样设成
        同一句，运行时「悬停 = 读屏名」那条对一句说明照样成立，所以字面量在这里就要拦住。"""
        name_node = node.args[1] if len(node.args) >= 2 else next(
            (k.value for k in node.keywords if k.arg == "name"), None)
        text = _str_const(name_node) if name_node is not None else None
        if text and not _is_name(text):
            self._hit("name-tip", node.lineno, text)

    def visit_Attribute(self, node) -> None:  # noqa: N802
        # 格子 / 下拉项 / 模型里的悬停角色：塞进去（setData / setItemData）或在 data() 里按它回话，
        # 都是在给一格配悬停——只许放数据，登记放行
        if node.attr == "ToolTipRole":
            self._hit("tooltip-role", node.lineno, _dotted(node) or "ToolTipRole")
        self.generic_visit(node)

    def visit_Constant(self, node) -> None:  # noqa: N802
        text = node.value
        if not isinstance(text, str) or id(node) in self._docstrings or id(node) in self._quiet:
            return
        if not _CJK.search(text):
            return
        marker = _tail_marker(text)
        if marker:
            self._hit("tail-marker", getattr(node, "lineno", 0), f"「{marker}」{text[:70]}")
        marker = _reminder_marker(text)
        if marker:
            self._hit("reminder", getattr(node, "lineno", 0), f"「{marker}」{text[:70]}")


def scan_source(source: str, path: str) -> list[Hit]:
    """一份源码里的全部命中（还没过放行名单）。"""
    tree = ast.parse(source, filename=path)
    scanner = _Scanner(path)
    scanner.visit(tree)
    return scanner.hits


#: bll 里会上屏的话（2026-09-28 删提示第三波 bll-a / bll-b 两路逐条收过「下一步」的那几个模块）。
#: 这些话多半**既上屏又回给模型**：`DbUnavailable` 的原因进底栏悬停、auth 的 `why_not` 进账号键悬停、
#: pdf_scale 的 `say` 进整理页的状态行……按铁律 12 只留结果与原因（模型从结果里照样读得懂）。
#: 界面那几条规矩（名字、标签、悬停调用）是 activity/ 与 ui/ 的事，bll 里没有控件，这里**只查「下一步」的
#: 记号**；只回给模型、从不上屏的字照样登记放行（`hint_allowlist.SITES`，理由写清）。
#: 没在名单上的 bll 模块还没收过，名单只许变长——收完一个加一个。
#: 唯一的例外是模块本身被删了：删文件的同一笔里把它的那一项一起拿掉（2026-10-04 删
#: `bll/store/sync.py` 时立的口径，不然 `test_bll_message_module_list_points_at_real_files` 那条会红）。
BLL_MESSAGE_MODULES: tuple[str, ...] = (
    # bll-a
    "bll/ai/availability.py", "bll/ai/chat_service.py", "bll/auth/maintenance.py",
    "bll/check/ai_review.py", "bll/check/cross_box.py", "bll/check/dismiss.py", "bll/check/engine.py",
    "bll/check/from_db.py", "bll/check/from_files.py", "bll/check/generic_diff.py", "bll/check/locate.py",
    "bll/check/report_text.py", "bll/check/rules.py", "bll/check/table_read.py", "bll/files_open.py",
    "bll/forms.py", "bll/readout.py", "bll/sources/importer.py", "bll/todos/local_store.py",
    "bll/archive.py",                                   # 2026-11-18 压缩包：解开了几份、为什么解不开
    "bll/check/progress.py",                            # 2026-12-14 核对进度：正在哪一步、已用多久、预计还要多久
    "bll/release_notes.py",                             # 2026-12-07 更新公告：键与窗上的名字、「没有公告。」
    "bll/workflow/pipeline.py", "bll/workflow/stages.py",
    # 2026-10-25 老格式（.doc / RTF / 网页表格 / Excel 2003 XML）：note 进整理页提示条与核对框
    "bll/parsers/doc_io.py", "bll/parsers/rtf_io.py", "bll/parsers/html_table.py", "bll/parsers/xml_sheet.py",
    # bll-b
    "bll/ai/llm_client.py", "bll/auth/auth_provision.py", "bll/auth/company_provision.py",
    "bll/auth/db_provision.py", "bll/auth/llm_provision.py", "bll/auth/oss_provision.py",
    "bll/auth/provision.py", "bll/auth/service.py", "bll/brain/errors.py", "bll/dwg/channels.py",
    "bll/dwg/pdf_scale.py", "bll/dwg/service.py", "bll/dwg/to_pdf.py",
    "bll/knowledge/store.py", "bll/store/blobs.py", "bll/store/db.py",
    "bll/store/dbapi.py", "bll/store/order_ops.py", "bll/store/oss.py",
    # 第五波（2026-09-28 收尾）
    "bll/ai/stream.py", "bll/brain/client.py", "bll/brain/present.py", "bll/brain/session.py",
    "bll/brain/upload.py", "bll/company.py", "bll/dwg/dxf_reader.py", "bll/dwg/pdf_classify.py",
    "bll/dwg/pdf_vector.py", "bll/dwg/raster_underlay.py", "bll/dwg/sketch_vector.py",
    "bll/exports_contract.py", "bll/exports_docx.py", "bll/exports_order.py",
    "bll/formats/ai_convert.py", "bll/formats/ai_form.py", "bll/formats/content.py",
    "bll/formats/pdf_cn.py", "bll/formats/to_order.py", "bll/knowledge/assemble.py",
    "bll/knowledge/sources.py", "bll/parsers/sheet_scan.py",
    "bll/search/quick.py", "bll/store/links.py", "bll/store/order_filter.py",
    # 2026-10-24 待录入单（整理页右键「录入 ERP…」的结果句）
    "bll/erp_entry.py",
    # 2026-11-18 ERP 直连录入：录完 / 没录成那一句、窗里的字进整理页提示条与「录进 ERP」那一窗
    "bll/erp_api/order_push.py", "bll/erp_api/approve.py", "bll/erp_api/sales_contract.py", "bll/erp_api/session.py",
    "bll/erp_api/masterdata.py", "bll/erp_api/fees.py", "bll/erp_api/new_product.py", "bll/erp_api/processes.py",
    "bll/widgets/erp_text.py",
    # 2026-11-21 已制合同读成待录入单：读不出 / 扫描件没读出逐片明细那一句进资源页提示条
    "bll/erp_api/from_contract.py",
    # 2026-11-21 扫描件录进 ERP 之前的「核对明细」：窗底下那一句（还有几行没勾、不是数）
    "bll/erp_api/scan_review.py",
    # 2026-12-13 ERP 里删了的单：「ERP 里已经没有 X 这张单了…」进资源页提示条与「录进 ERP」那一窗；返利汇总表那一句进工具条
    "bll/erp_api/gone.py", "bll/rebate_summary.py", "bll/ai/rebate_tools.py",
    # 2026-11-21 导入扫描件识别的料单草稿：读出几行那一句进导入回执与整理页提示条
    "bll/formats/scan_draft.py",
    # 2026-12-16 明言AI 加工 Excel / Word：每一步做了什么、哪一步为什么做不了进工具条
    "bll/docedit/excel_ops.py", "bll/docedit/word_ops.py", "bll/docedit/calc.py", "bll/ai/edit_tools.py",
    # 2026-11-24 客户说不做的那几块：「原文里说不做了，没列：…」随转格式的结果交出去
    "bll/formats/cancelled_pieces.py",
    # 2026-11-24 两框金额对账：「合计金额对不上：…」进核对报告
    "bll/check/box_money.py",
    # 2026-09-29 立面图玻璃尺寸统计：进度与结果进整理页状态行
    "bll/dwg/elevation.py", "bll/formats/glass_takeoff.py",
    # 2026-10-20 图上数孔与门夹：「按轮廓数出 N 片…」那一句进整理页的提示条
    "bll/dwg/features.py",
    # 2026-11-09 加工图「一片一张详图」：每一片要注意的那几句进核对报告与清单，玻璃尺寸表的结果句进整理页提示条
    "bll/dwg/detail_frames.py", "bll/formats/detail_takeoff.py",
    # 2026-10-22 模型服务一次能收多少：「这一次要交给模型的内容太长…」随 LlmError 上屏
    "bll/model_limits.py",
    # 2026-11-08 agent 层：程序拼的待办提议那一句进待办与底栏
    "bll/agent/proposals.py",
    # 2026-11-26 改密码、重置密码、改等级：设置页「修改密码」那一扇与权限管理页人员那一段的结果句
    "bll/auth/password.py", "bll/auth/access_admin.py",
    # 2026-11-22 外协单：没有逐片结论 / 没有判外协那一句、缺哪几格进合同预览那一格数据
    "bll/inbox/outsource_doc.py", "bll/exports_outsource_xls.py",
    # 2026-10-03 客户双端同步：写完的那句话进客户页的状态条
    "bll/brain/sync_customers.py",
    # 2026-10-26 网页版第 1 期：客户页、会话记录页的结果句与控件上的字挪进 bll（电脑版与网页版共用）
    "bll/brain/customer_flow.py", "bll/brain/meeting_flow.py", "bll/brain/meeting_view.py",
    # 2026-10-26 网页版第 2 期：双端同步的键、状态条与清单窗上的字，本机「客户资料」窗与导入客户资料表那几句挪进 bll
    "bll/brain/sync_view.py", "bll/widgets/customer_profile_text.py",
    # 2026-10-26 网页版第 2 期：出单据的前置、台账、交付页那几句，表单「生成」的结果与出错说法挪进 bll（电脑版与网页版共用）
    "bll/exports_flow.py", "bll/forms_render.py",
    # 2026-10-04 规则的几个版本 / 收件规则与「这一单不算缺」：二选一框与确认结果、收件箱说明组与悬停、
    # 驳回结果里「是从哪一单交的」都上屏（旧转换规则迁移与导入预检 2026-10-05 删了，它那一份随之出了名单）
    "bll/knowledge/versions.py", "bll/knowledge/pagefile.py",
    "bll/inbox/policy.py", "bll/inbox/service.py",
    "bll/inbox/answers.py", "bll/inbox/ai_read.py",
    # 2026-10-16 规则学习：按草稿试转、存样本、删样本的结果印在对话的确认卡上
    "bll/ai/rule_learn_tools.py", "bll/rules/trial.py", "bll/rules/drafts.py", "bll/rules/samples.py",
    # 2026-10-16 工作模式：存没存上、删没删成、切换成没成那一句进对话页提示条与「创建工作模式」窗底
    "bll/ai/work_modes.py",
    # 2026-11-01 优化转换规则：替人发出去的那一句上屏、超范围拦下来那一句进工具条
    "bll/rules/optimize.py",
    # 2026-10-14 收件检查项与读之前自动摆正：检查项窗与收件箱「说明」组、读后记录里那几句都上屏
    "bll/inbox/custom_items.py", "bll/formats/auto_orient.py",
    # 2026-10-18 一句话写收件规矩：程序读到的那一句、存没存成都上屏（页签那一行、对话确认卡）
    "bll/inbox/plain.py", "bll/ai/inbox_tools.py",
    # 2026-10-09 规则中心：确认 / 驳回 / 二选一 / 体检 / 合并稿 / 程序执行的规则那几句都上屏
    # （`bll/knowledge/conflicts.py` 随旧的查冲突删了，同一笔出了名单）
    "bll/rules/store.py", "bll/rules/audit.py", "bll/rules/merge.py", "bll/rules/program.py",
    # 2026-10-11 B1：转完 / 出完单据之后那几句说明只说结果（落地前逐格核对的 flags、出合同的缺项、
    # 产物「说明」页上的话）——新人不看那一大段，教人下一步的半句全删了
    "bll/formats/form_check.py", "bll/formats/any_export.py", "bll/exports_contract_xls.py",
    # 大合同（2026-11-01）：出完那一句与缺项（整理页提示条、对话里转出来的文件那一句）
    "bll/exports_big_contract.py",
    # 报价单（2026-11-28）：出完那一句（补了几种单价、几种空着、本厂资料缺哪几格）
    "bll/formats/quote_sheet.py", "bll/exports_quote_sheet.py",
    # 价格确认书（联动调价，2026-12-15）：整理页出完那一句与做不成的原因
    "bll/formats/wl_price_doc.py",
    # 应用内自动更新（2026-10-11）：弹窗、底栏、关于页那几句都出自这两个模块
    "bll/update/service.py", "bll/update/client.py",
    # 侧栏「ERP」（2026-10-15）：打开成没成那一句进底栏
    "bll/erp_web.py",
    # 资源页订单概况、更改记录、文件那一句（2026-10-26 从资源页挪进 bll，网页版资源页同一份）
    "bll/widgets/folder_text.py",
    # 资源页改单据类型、删除前问的那一句、放入已制合同、底栏上传那一句（2026-10-26 网页版第 2 期从资源页 / 底栏挪进 bll）
    "bll/store/folder_actions.py", "bll/widgets/progress_text.py",
    # 知识库归一词典 / 用户记忆那一句数、「AI 规矩」「公司知识」列表空着那一句（2026-10-26 从知识库页挪进 bll）
    "bll/widgets/knowledge_text.py", "bll/knowledge/listing.py",
    # 知识库维护的结果句（存、确认、驳回、关掉、删、导入、二选一，2026-10-28 网页版第 7 期挪进 bll；2026-12-02 收短时补进来，
    # 原先这一份没扫，而那几句大半在这里拼）
    "bll/knowledge/maintain.py",
    # 设置「模型」那一组（2026-10-27 网页版第 8 期从设置页挪进 bll，网页版设置页同一份）
    "bll/widgets/model_text.py",
    # 报价页与设置「价目表」的字、眼前这一份报价的判据（2026-10-27 网页版第 6 期从报价页挪进 bll，网页版同一份）
    "bll/widgets/quote_text.py", "bll/quote/session.py", "bll/pricing/books.py",
    # 约定价（2026-12-06）：每一条读成的那一句、小窗存不进去的原因摆在约定价页与小窗底下；试算那几行与那一句结果
    "bll/pricing/agreed.py", "bll/quote/trial.py",
    # 2026-10-25 收件箱认客户名（建档 / 记别名那一句进「说明」）、客户标准对国标（页签那一组、说明）、「N 天」当交期（说明）
    "bll/inbox/customer_link.py", "bll/store/customer_match.py", "bll/inbox/standards.py", "bll/inbox/delivery_days.py",
    # 2026-10-14 明言AI 接上应用里其余功能、删除放开：写操作的结果与预览那几行印在对话的确认卡上
    "bll/ai/library_tools.py", "bll/ai/biz_tools.py", "bll/ai/brain_tools.py", "bll/ai/convert_more.py",
    "bll/ai/kb_tools.py", "bll/ai/memory_tools.py", "bll/ai/file_tools.py",
    # PDF 照原样转 Excel（2026-10-13）：转完那句话与扫描页没认成的原因进整理页状态行
    "bll/formats/pdf_excel.py", "bll/formats/pdf_excel_scan.py",
    # 拖进「公司知识」（2026-10-13）：每一份导完那一句进知识库「公司知识」页签的状态行
    "bll/knowledge/doc_digest.py",
    # 2026-10-15 删提醒（AI 工作状况与提醒文字）：这几处的话进整理页结果、缺漏确认窗、收件箱页签、
    # 「AI 规矩」页签、记忆页签与产物「说明」页
    "bll/formats/rule_review.py", "bll/formats/drawing_brief.py", "bll/formats/custom_form.py",
    "bll/formats/sheet_facts.py", "bll/formats/column_map.py", "bll/formats/price_fill.py", "bll/formats/conversion_context.py",
    "bll/inbox/capability_ai.py", "bll/inbox/products.py", "bll/inbox/facts_store.py",
    "bll/knowledge/rule_stats.py", "bll/knowledge/profile.py", "bll/rules/usage.py",
    "bll/check/present.py", "bll/drawings.py",
    "bll/parsers/scan_material.py", "bll/parsers/scan_selfcheck.py", "bll/parsers/xls_material.py",
    # 2026-10-21 编号对照图：「编号对照图：X.pdf。」「编号对照图没出：原因」接在整理页结果句后面、印在产物说明页上
    "bll/dwg/bubbles.py",
    # 2026-10-21 合同草稿「没转成：原因」摆在收件箱页签上；依据表的「说明」页给人看；收件箱跳原件那一层（复核：原先没登记）
    "bll/formats/contract_draft.py", "bll/ai/evidence_table.py", "bll/inbox/source_locate.py",
    # 2026-10-26 网页版第 2 期：Excel 编辑页的结果句与确认框的字挪进 bll（电脑版与网页版共用）
    "bll/excel/page_text.py", "bll/excel/library.py",
    # 2026-10-26 网页版第 3 期：核对页那几句（框角色、结果句、报告悬停、库里那一次）挪进 bll（两边共用）
    "bll/check/orchestrate.py",
    # 2026-11-02 整理页「放进云文件夹」：结果那几句（建单没成、哪几份没挪）
    "bll/formats/to_folder.py",
    # 2026-11-08 知识库文件夹、标签与原件：分类动作的结果句、原件那一格与「原件没存上」、整理分类没成的原因
    "bll/knowledge/classify.py", "bll/knowledge/originals.py", "bll/knowledge/sorting.py",
    # 2026-11-15 填设备参数：记下回答那一句印在确认卡与工具条上
    "bll/inbox/plant_answers.py",
    # 2026-11-22 知识库引导：放没放成、记没记下那几句印在对话的工具条上（`kb_guide_put` / `kb_guide_mark` 的结果）
    "bll/knowledge/guide.py",
    # 2026-11-29 单据格式：读法写错存不进去的那几句、「同一批货只算一份」那一句
    "bll/knowledge/doc_formats.py", "bll/parsers/format_sheet.py",
    # 2026-12-02 车间草稿本：车间页状态行、查看窗最下面那一行、车间名单窗的结果、同步那一句与附带的几句
    "bll/shop/text.py", "bll/shop/service.py", "bll/shop/pins.py", "bll/shop/sync.py", "bll/shop/marks.py",
    "bll/shop/access.py", "bll/shop/find.py", "activity/shop_board.py",
    # 2026-12-02 手画图转绘：读草图没读成的那一句、确认窗里画不了的原因与改一格没收的原因、自检没过的那一句、
    # 绘图标准哪一格不对 / 存没存上——都写在确认窗、整理页提示条或设置页那一行上
    "bll/dwg/sketch_read.py", "bll/dwg/redraw_review.py", "bll/formats/redraw.py",
    "bll/dwg/draw/__init__.py", "bll/dwg/draw/resolve.py", "bll/dwg/draw/verify.py", "bll/dwg/draw/bent.py",
    "bll/dwg/draw/hardware.py", "bll/dwg/draw/standard.py", "bll/dwg/draw/standard_form.py", "bll/dwg/draw/company.py",
    "bll/dwg/draw/layout_check.py",     # 2026-12-13 出图那一句后面接的排版毛病（「A」和「B」叠在一起）
    "bll/dwg/public_cad.py",            # 2026-12-13 确认窗里「没读进来的线」那几行、没拆出来的那几处
    # 2026-12-06 确认卡与工具条上「要做的事」那一句与逐项「中文名：值」：句子、行名、工具的中文叫法、卡片上那几个字
    # 都由这几份出，印在确认卡与工具条上（`tools.py` 里是写给模型的工具描述，不在这份名单里）
    "bll/ai/tool_brief.py", "bll/ai/arg_labels.py", "bll/ai/tool_names.py", "bll/widgets/chat_text.py",
    "bll/ai/plant_tools.py", "bll/ai/kb_guide_tools.py",
    "bll/ai/core_briefs.py",            # 登记在 tools.py 的九个写工具的那一句（新建订单、改客户资料、改表格…）
    # 2026-12-06 价目表维护：六个工具的结果句、确认卡上那一句，流动价格表按名字改时每一步读成的一句与做不了的原因
    "bll/ai/price_tools.py", "bll/pricing/brand_ops.py",
    # 2026-12-09 订单助手：卡上的名字与结果句、卡上那几项与「要核一下的」几行、放进已制合同的结果、三个工具的结果句与卡上那一句
    "bll/order_assist/text.py", "bll/order_assist/card.py", "bll/order_assist/items.py",
    "bll/order_assist/finalize.py", "bll/ai/assist_tools.py",
    # 2026-12-12 订单助手「一次问一题」：题目、选项、记进对话的那一行
    "bll/order_assist/flow.py",
    # 2026-12-13 录进 ERP 在订单助手卡上一题一题问：题目、选项、合同上写的那一行、答了之后那一句结果
    "bll/order_assist/erp_ask.py",
    # 2026-12-13 一题点了没过去：卡上那一块的原因与几颗键、对话里「没过去」那一行
    "bll/order_assist/stuck.py",
    # 2026-12-12 联动调价台账与订单包规则挪进各厂自己的公司库：给台账加一版的结果句、台账读不出 / 没有的原因、结算清单那一句说明、
    # 出价格确认书草案算不出的原因印在工具条与确认卡上；几个工具只给库里有那一类数据的厂摆，被拦下时那半句原因
    # （「公司库里没有…」）出自 company_data
    "bll/pricing/price_adjust.py", "bll/parsers/wl_settle.py", "bll/ai/company_data.py", "bll/pricing/wl_draft.py",
)


def scan_tree(root: Path = ROOT) -> list[Hit]:
    hits: list[Hit] = []
    for base in ("activity", "ui"):
        for p in sorted((root / base).rglob("*.py")):
            rel = p.relative_to(root).as_posix()
            hits.extend(scan_source(p.read_text(encoding="utf-8-sig"), rel))
    for rel in BLL_MESSAGE_MODULES:
        p = root / rel
        if p.is_file():                     # 挪走 / 删掉了由下面那条用例说，这里不抛
            source = p.read_text(encoding="utf-8-sig")
            hits.extend(h for h in scan_source(source, rel) if h.rule in ("tail-marker", "reminder"))
    return hits


def _site_matches(site: allow.Site, hit: Hit) -> bool:
    return (site.rule == hit.rule and site.path == hit.path and site.scope == hit.scope
            and (not site.contains or site.contains in hit.text))


def unexcused(hits) -> list[Hit]:
    return [h for h in hits if not any(_site_matches(s, h) for s in allow.SITES)]


def test_sources_carry_no_hints() -> None:
    offenders = unexcused(scan_tree())
    assert not offenders, (
        "activity/ 与 ui/ 里又冒出提示（铁律 12）——改成名字 / 数据 / 结果，"
        "或者（真是数据、送给模型的字、用户点名要留的）在 tests/hint_allowlist.py 登一条写清为什么：\n"
        + "\n".join(str(h) for h in offenders))


def test_bll_message_module_list_points_at_real_files() -> None:
    """bll 那份名单里的模块真在：挪了名字、名单没跟，那个模块就悄悄出了射程。"""
    gone = [rel for rel in BLL_MESSAGE_MODULES if not (ROOT / rel).is_file()]
    assert not gone, f"BLL_MESSAGE_MODULES 里这几个模块不在了，改成新路径：{gone}"
    assert len(set(BLL_MESSAGE_MODULES)) == len(BLL_MESSAGE_MODULES)


def test_every_allowlist_site_still_matches_something() -> None:
    """放行名单不许攒死条目：代码改掉了、放行没删，护栏就当场说。"""
    hits = scan_tree()
    stale = [s for s in allow.SITES if not any(_site_matches(s, h) for h in hits)]
    assert not stale, "这几条放行已经逮不到东西了，删掉：\n" + "\n".join(
        f"{s.path} [{s.rule}] {s.scope}" for s in stale)
    for s in allow.SITES:
        assert s.why.strip(), f"放行要写清为什么：{s}"
        assert (ROOT / s.path).is_file(), f"放行指向的文件不在了：{s.path}"


def _source_literals() -> str:
    chunks = []
    for base in ("activity", "ui"):
        for p in (ROOT / base).rglob("*.py"):
            chunks.append(p.read_text(encoding="utf-8-sig"))
    return "\n".join(chunks)


def test_data_label_names_and_kept_texts_really_exist() -> None:
    """DATA_LABELS 的每个名字、PLACEHOLDERS / IDLE_FACTS 的每句原文，都得真在源码里——
    不然放行的是一个早就不存在的东西，名单只会越攒越长。"""
    src = _source_literals()
    missing = [n for n in allow.DATA_LABELS if not re.search(r"[\"']" + re.escape(n) + r"[\"']", src)]
    assert not missing, f"DATA_LABELS 里这几个名字源码里已经没有了：{missing}"
    for text, why in allow.PLACEHOLDERS.items():
        assert text in src and why.strip(), text
    for cls, (text, why) in allow.IDLE_FACTS.items():
        assert text in src and why.strip(), (cls, text)
    for name, why in allow.DATA_LABELS.items():
        assert why.strip(), name


# ======================================================================= 2. 运行时扫描

def _own_text(w) -> str:
    fn = getattr(w, "text", None)
    if not callable(fn):
        return ""
    try:
        text = fn()
    except TypeError:
        return ""
    return text if isinstance(text, str) else ""


def _label_kind(w) -> str:
    return str(w.property("class") or "")


def _data_labelled(w) -> bool:
    return w.objectName() in allow.DATA_LABELS or _label_kind(w) in allow.DATA_LABELS


def _tip_ok(w) -> bool:
    """悬停是名字或数据。「是名字」不能只看它与读屏名 / 自己的字相等：`name_tip` 把两样设成同一句，
    「删除文件：删档案记录，没保存之前按关闭就不算数」照样相等——所以相等之外它还得像个名字，
    除非这枚控件本身就登记成装数据 / 结果的（那时悬停 = 它自己那一整句数据）。
    「下一步」的记号不在这里判：`runtime_offenders` 对**每一句**悬停另查，数据悬停也不例外。"""
    tip = w.toolTip()
    if not tip:
        return True
    if w.property("tipKind") == "data":
        return True
    own = _own_text(w)
    if tip == w.accessibleName() or tip == own or tip == own.replace("&", ""):
        return _is_name(tip) or _data_labelled(w)
    return False


def _placeholder_ok(text: str) -> bool:
    if not text or text in allow.PLACEHOLDERS:
        return True
    return (len(text) <= _PLACEHOLDER_MAX and not any(c in text for c in _PLACEHOLDER_MARKS)
            and not _tail_marker(text))


def _item_tip_ok(item, column=None) -> bool:
    from tests.probes_shell import is_data_item

    if column is None:
        tip, text = item.toolTip(), item.text()
        return not tip or tip == text or is_data_item(item)
    tip, text = item.toolTip(column), item.text(column)
    return not tip or tip == text or is_data_item(item, column)


def _describe(w) -> str:
    name = w.objectName()
    return f"{type(w).__name__}{'#' + name if name else ''}"


def _said_tail(where: str, what: str, text: str) -> list[str]:
    """一句字里有没有「下一步」的记号。数据标签、数据悬停一样查：DATA_LABELS / tipKind 只放宽
    「长短与句读」那一条——结果照样要一句话说完就停（bll 回来的原因也是从这些格子上屏的）。"""
    marker = _tail_marker(text)
    return [f"{where} {what}「{text[:70]}」带下一步「{marker}」"] if marker else []


def runtime_offenders(root: QWidget, where: str) -> list[str]:
    """一棵控件树里违反铁律 12 的地方（逐条说清是哪个控件、哪句话）。"""
    out: list[str] = []
    widgets = [root] + list(root.findChildren(QWidget))
    for w in widgets:
        if not _tip_ok(w):
            out.append(f"{where} {_describe(w)} 悬停「{w.toolTip()[:60]}」不是名字 / 数据"
                       f"（读屏名「{w.accessibleName()}」）")
        out += _said_tail(where, f"{_describe(w)} 悬停", w.toolTip())
        if isinstance(w, (QLineEdit, QPlainTextEdit, QTextEdit)) and not _placeholder_ok(w.placeholderText()):
            out.append(f"{where} {_describe(w)} 占位「{w.placeholderText()}」不是字段名本身")
        if w.objectName() == "stageFooter":
            out.append(f"{where} 阶段底栏又回来了")
        if type(w).__name__ == "HintBar" and w.isVisibleTo(root):
            said = "　".join(x.text() for x in w.findChildren(QLabel) if x.text())
            out.append(f"{where} {_describe(w)} 提示条一进页就开着「{said[:60]}」")
        visible = w is root or w.isVisibleTo(root)
        if visible and isinstance(w, QLabel) and w.text() and not _is_name(w.text()) \
                and not _data_labelled(w):
            out.append(f"{where} {_describe(w)} 标签「{w.text()[:60]}」是一句话"
                       "（名字要短；数据 / 结果标签把 objectName 登进 DATA_LABELS）")
        if isinstance(w, QLabel):
            # 藏着的也查：结果行常是「先写好字、出事时再露出来」，露出来那一刻护栏早跑完了
            out += _said_tail(where, f"{_describe(w)} 标签", w.text())
        if visible and isinstance(w, QAbstractButton) and w.text() \
                and not _is_name(w.text().replace("&", "")) and not _data_labelled(w):
            out.append(f"{where} {_describe(w)} 键上写的「{w.text()[:60]}」是一句话")
        if isinstance(w, QAbstractButton):
            out += _said_tail(where, f"{_describe(w)} 键上写的", w.text())
        if isinstance(w, QTabBar):
            for i in range(w.count()):
                tip = w.tabToolTip(i)
                if tip and tip != w.tabText(i):
                    out.append(f"{where} {_describe(w)} 页签「{w.tabText(i)}」悬停「{tip[:60]}」")
                out += _said_tail(where, f"{_describe(w)} 页签「{w.tabText(i)}」悬停", tip)
        if isinstance(w, QComboBox):
            for i in range(w.count()):
                tip = w.itemData(i, Qt.ItemDataRole.ToolTipRole)
                if tip:
                    out.append(f"{where} {_describe(w)} 下拉项「{w.itemText(i)}」带悬停「{str(tip)[:60]}」")
                marker = _tail_marker(w.itemText(i))
                if marker:
                    out.append(f"{where} {_describe(w)} 下拉项「{w.itemText(i)}」带下一步「{marker}」")
        if isinstance(w, QTableWidget):
            for c in range(w.columnCount()):
                head = w.horizontalHeaderItem(c)
                if head is not None and (_tail_marker(head.text()) or not _item_tip_ok(head)):
                    out.append(f"{where} {_describe(w)} 表头「{head.text()}」带用法 / 悬停")
            for r in range(w.rowCount()):
                for c in range(w.columnCount()):
                    item = w.item(r, c)
                    if item is None:
                        continue
                    if not _item_tip_ok(item):
                        out.append(f"{where} {_describe(w)} 格子({r},{c}) 悬停「{item.toolTip()[:60]}」")
                    out += _said_tail(where, f"{_describe(w)} 格子({r},{c}) 悬停", item.toolTip())
        if isinstance(w, QListWidget):
            for i in range(w.count()):
                item = w.item(i)
                if not _item_tip_ok(item):
                    out.append(f"{where} {_describe(w)} 列表项「{item.text()}」悬停「{item.toolTip()[:60]}」")
                out += _said_tail(where, f"{_describe(w)} 列表项「{item.text()}」悬停", item.toolTip())
        if isinstance(w, QTreeWidget):
            head = w.headerItem()
            for c in range(w.columnCount()):
                if _tail_marker(head.text(c)):
                    out.append(f"{where} {_describe(w)} 表头「{head.text(c)}」带用法")
            for top in range(w.topLevelItemCount()):
                stack = [w.topLevelItem(top)]
                while stack:
                    item = stack.pop()
                    for c in range(w.columnCount()):
                        if not _item_tip_ok(item, c):
                            out.append(f"{where} {_describe(w)} 树格「{item.text(c)}」悬停「{item.toolTip(c)[:60]}」")
                        out += _said_tail(where, f"{_describe(w)} 树格「{item.text(c)}」悬停", item.toolTip(c))
                    stack.extend(item.child(k) for k in range(item.childCount()))
    return out


def page_status_offenders(page, where: str) -> list[str]:
    """页面状态行 `_hint`：一进页时是空的，或者就是那一句登记过的空状态事实。"""
    hint = getattr(page, "_hint", None)
    if not isinstance(hint, QLabel) or not hint.text():
        return []
    fact = allow.IDLE_FACTS.get(type(page).__name__)
    if fact is not None and hint.text() == fact[0]:
        return []
    return [f"{where} 状态行一进页就挂着「{hint.text()[:80]}」"]


# ---------------------------------------------------------------------- 页面名单

def _page_classes() -> tuple:
    from tests.test_plain_text_ui import _PAGE_CLASSES

    extra = (("activity.excel_activity", "ExcelActivity"), ("activity.form_activity", "FormActivity"))
    seen, out = set(), []
    for pair in tuple(_PAGE_CLASSES) + extra:
        if pair not in seen:
            seen.add(pair)
            out.append(pair)
    return tuple(out)


_PAGES = _page_classes()


def _build_or_skip(factory):
    """建不起来的（Win7 那一版没有 QtPdf）跳过，别的错照常抛。"""
    try:
        return factory()
    except ImportError as exc:
        if "QtPdf" in str(exc):
            pytest.skip(f"这个绑定没有 QtPdf：{exc}")
        raise


def _settle() -> None:
    """页面进页时起的后台取数（明言大脑两页）收一收，别把线程漏给下一条用例。"""
    try:
        from activity import brain_tasks, upload_tasks

        brain_tasks.wait_all(3000)
        upload_tasks.wait_all(3000)
    except ImportError:
        pass
    _app.processEvents()


@every_row(("module", "cls"), _PAGES, ids=[c for _m, c in _PAGES])
def test_page_carries_no_hints(module: str, cls: str) -> None:
    page = _build_or_skip(lambda: getattr(importlib.import_module(module), cls)())
    try:
        page.on_enter(None)
        _settle()
        offenders = runtime_offenders(page, cls) + page_status_offenders(page, cls)
    finally:
        page.close()
        page.deleteLater()
    assert not offenders, f"{cls} 违反铁律 12：\n" + "\n".join(offenders)


def test_main_window_eye_and_dock_carry_no_hints() -> None:
    """真 MainWindow：十五页都进一遍，外加侧栏、标题栏、底栏、眼睛、四个泡、眼睛小窗借的三种页面。"""
    from activity.main_window import MainWindow

    win = MainWindow()
    offenders: list[str] = []
    try:
        for key, page in win._pages.items():                      # noqa: SLF001
            page.on_enter(None)
        _settle()
        assert not win.findChildren(QWidget, "stageFooter")
        # 扫到的东西得够多，这条用例才证明了点什么（2026-09-28 量过：一千四百多个控件、
        # 八十多处悬停、一百四十多枚有字的标签）——哪天建窗口的方式变了、扫描扑了个空，这里先红
        everything = [win] + list(win.findChildren(QWidget))
        assert len(everything) > 700
        assert sum(1 for w in everything if w.toolTip()) > 40
        assert sum(1 for w in everything if isinstance(w, QLabel) and w.text()) > 70
        offenders += runtime_offenders(win, "主窗口")
        for key, page in win._pages.items():                      # noqa: SLF001
            offenders += page_status_offenders(page, f"主窗口·{key}")
        offenders += runtime_offenders(win._eye, "眼睛")            # noqa: SLF001
        offenders += runtime_offenders(win._bubbles, "四个泡")      # noqa: SLF001
        for key in ("format", "check", "chat", "new_folder"):
            win._dock.open_for(key, win._eye)                      # noqa: SLF001
            _app.processEvents()
            offenders += runtime_offenders(win._dock, f"眼睛小窗·{key}")  # noqa: SLF001
            win._dock.close_dock()                                 # noqa: SLF001
    finally:
        win.close()
    assert not offenders, "壳层违反铁律 12：\n" + "\n".join(offenders)


def test_stage_footer_module_is_gone() -> None:
    assert not (ROOT / "ui" / "widgets" / "stage_footer.py").exists(), \
        "阶段底栏（下一步 / 问 AI / 卡住了那一句）2026-09-28 整条删了，别再建回来"


# ---------------------------------------------------------------------- 现建现弹的几扇窗

def _extra_dialog_builders():
    def confirm(_tmp):
        from ui.widgets.confirm_dialog import ConfirmDialog

        return ConfirmDialog(None, "确认删除", "从列表中删除选中的 1 条订单？",
                             confirm_text="删除", danger=True)

    def missing(_tmp):
        from ui.widgets.missing_info_dialog import MissingInfoDialog

        return MissingInfoDialog("加工承揽合同（附明细表）",
                                 [("contract_no", "合同号：＿＿", ""), ("order_date", "订货时间：＿＿", "")])

    def order_picker(_tmp):
        from ui.widgets.order_picker_dialog import OrderPickerDialog

        return OrderPickerDialog([{"id": 1, "contract_no": "LS260920001", "doc_no": "",
                                   "project_name": "歇甲庄村 A 地块", "customer": "山东冠鲁"}],
                                 None, title="导出合同 · 挑一单", confirm_text="导出合同")

    def new_order(_tmp):
        # 「新建订单」那一扇（2026-11-02 抽出来：资源页「新建订单」、整理页「放进云文件夹」的「新建文件夹」共用）
        from ui.widgets.new_order_dialog import NewOrderDialog

        return NewOrderDialog(None, title="新建订单文件夹", confirm_text="新建并放进去",
                              customers=["山东冠鲁"], customer="山东冠鲁")

    def order_numbers(_tmp):
        # 资源页「填订单号 / 改订单号」那一窗（2026-12-12 一个文件夹几个订单号）
        from ui.widgets.order_numbers_dialog import OrderNumbersDialog

        return OrderNumbersDialog(["JX260920001", "JX260920002"], title="改订单号")

    def choice(_tmp):
        from ui.widgets.brain.choice_dialog import ChoiceDialog

        return ChoiceDialog(None, "目的", ["初次拜访", "需求洽谈", "报价跟进"],
                            current="需求洽谈", clear_text="清除")

    def customer_pick(_tmp):
        from bll.brain.models import Customer
        from ui.widgets.brain.customer_pick_dialog import CustomerPickDialog

        demo = Customer.from_api({"id": 1, "name": "示例幕墙工程有限公司", "short_name": "示例幕墙",
                                  "contacts": [{"id": 1, "name": "王总", "phone": "13800000000",
                                                "is_primary": True}]})
        return CustomerPickDialog(None, static_results=[demo], allow_clear=True)

    def visit_info(_tmp):
        from ui.widgets.brain.visit_info_dialog import VisitInfoDialog

        return VisitInfoDialog(None, {"id": 1, "status": "analyzed", "share_state": "private",
                                      "customer_id": 1, "customer_name": "示例幕墙工程有限公司",
                                      "has_audio": True})

    def inbox_answer(_tmp):
        from ui.widgets.inbox_panel import InboxAnswerDialog

        # can_excuse=True：「不算缺…」那颗键也摆出来一起扫（2026-10-04）
        return InboxAnswerDialog(None, label="是否均质", kind="choice", options=("是", "否"),
                                 inferred="否", can_clear=True, can_excuse=True)

    def customer(_tmp):
        from ui.widgets.customer_dialog import CustomerDialog

        return CustomerDialog(None, name="示例幕墙工程有限公司")

    def pdf_preview(tmp):
        from ui.widgets import pdf_viewer

        ok, _why = pdf_viewer.available()
        if not ok:
            pytest.skip("这台机器缺 PDF 渲染库（pdfium），PDF 预览窗建不起来")
        # 一份真能打开的一页 PDF：看的是「正常打开那一刻」窗上有什么，不是打不开时的原因（那是结果）
        from reportlab.pdfgen import canvas

        pdf = tmp / "一页.pdf"
        page = canvas.Canvas(str(pdf))
        page.drawString(72, 720, "BL-503 1654 x 2200")
        page.save()
        # 2026-12-16 起 PDF 预览是右半屏那扇不模态的窗（`ui/widgets/half_preview.py`）
        from ui.widgets.half_preview import HalfPreview

        dlg = HalfPreview(None)
        dlg.show_pdf(pdf, page=1)
        from tests import probes_viewer as pv

        pv.wait_for_pages(dlg, 3000)      # 渲好第一页再扫：画笔那一排、页码那一格都在
        return dlg

    def doc_preview(tmp):
        # 图片那一面（2026-10-12）：同一扇 DocPreviewDialog 开一张现画的图，画笔勾上让颜色片与粗细露出来一起扫
        from PySide6.QtGui import QImage

        from ui.widgets.doc_viewer import DocPreviewDialog

        png = tmp / "照片.png"
        QImage(320, 240, QImage.Format.Format_RGB32).save(str(png))
        dlg = DocPreviewDialog(None, title=f"预览：{png.name}")
        dlg.show_image(str(png))
        from tests import probes_viewer as pv

        pv.pen_button(dlg.viewer).setChecked(True)
        return dlg

    def compare(tmp):
        # 整理页「对照」窗（2026-10-21）：左边一份 txt 原件、右边一份带合并格的 xlsx 产物，读完摆上再扫
        from openpyxl import Workbook

        from ui.widgets.compare_dialog import CompareDialog

        src = tmp / "下单资料.txt"
        src.write_text("宽 1000，高 2000，2 片", encoding="utf-8")
        out = tmp / "合同.xlsx"
        book = Workbook()
        book.active["A1"] = "加工承揽合同"
        book.active.merge_cells("A1:C1")
        book.save(str(out))
        dlg = CompareDialog(None, originals=[(str(src), src.name)], products=[(str(out), out.name)],
                            notes="交货时间 10 月 30 日", title="下单资料.txt")
        from tests.probes_pages import wait_compare

        wait_compare(dlg, 5000)
        return dlg

    return (("ConfirmDialog", confirm), ("MissingInfoDialog", missing),
            ("OrderPickerDialog", order_picker),
            ("NewOrderDialog", new_order), ("OrderNumbersDialog", order_numbers),
            ("ChoiceDialog", choice), ("CustomerPickDialog", customer_pick),
            ("VisitInfoDialog", visit_info), ("InboxAnswerDialog", inbox_answer),
            ("CustomerDialog", customer), ("HalfPreview", pdf_preview),
            ("DocPreviewDialog", doc_preview), ("CompareDialog", compare))


def _dialog_builders() -> tuple:
    from tests.test_plain_text_ui import _DIALOG_BUILDERS

    return tuple(_DIALOG_BUILDERS) + _extra_dialog_builders()


_DIALOGS = _dialog_builders()


@every_row(("name", "build"), _DIALOGS, ids=[n for n, _b in _DIALOGS])
def test_dialog_carries_no_hints(name: str, build, tmp_path) -> None:
    dialog = _build_or_skip(lambda: build(tmp_path))
    try:
        offenders = runtime_offenders(dialog, name) + page_status_offenders(dialog, name)
    finally:
        dialog.close()
        dialog.deleteLater()
    assert not offenders, f"{name} 违反铁律 12：\n" + "\n".join(offenders)


# ---------------------------------------------------------------------- 菜单

def _norm_action_text(text: str) -> str:
    text = (text or "").replace("&", "").strip()
    for tail in ("…", "...", "……"):
        if text.endswith(tail):
            text = text[: -len(tail)].rstrip()
    return text


def menu_offenders(menu: QMenu, label: str) -> list[str]:
    """菜单项只有名字：不开 toolTipsVisible，菜单项不另配悬停（Qt 缺省的悬停就是去掉「…」的名字）。"""
    out = []
    if menu.toolTipsVisible():
        out.append(f"{label}：菜单开着 toolTipsVisible，菜单项的悬停会冒出来")
    for act in menu.actions():
        if act.isSeparator():
            continue
        if _norm_action_text(act.toolTip()) != _norm_action_text(act.text()):
            out.append(f"{label}：菜单项「{act.text()}」另配了悬停「{act.toolTip()[:60]}」")
        marker = _tail_marker(act.text())
        if marker:
            out.append(f"{label}：菜单项「{act.text()}」带下一步「{marker}」")
    return out


def _exec_and_grab(fn) -> list[QMenu]:
    """真 exec 一次，弹出来的那个菜单抓下来再关掉。计时器挂在这一次上，跑完就停——
    不会有上一次剩下的计时器去关下一个菜单、记错名字。"""
    caught: list[QMenu] = []
    ticks = [0]

    def grab() -> None:
        ticks[0] += 1
        popup = QApplication.activePopupWidget()
        if isinstance(popup, QMenu) and not any(m is popup for m in caught):
            caught.append(popup)
        for _ in range(6):
            w = QApplication.activePopupWidget() or QApplication.activeModalWidget()
            if w is None:
                break
            w.close()
        if ticks[0] > 40:                        # 兜底：怎么都抓不到也别把用例挂死
            for w in QApplication.topLevelWidgets():
                if isinstance(w, QMenu) and w.isVisible():
                    w.close()

    timer = QTimer()
    timer.setInterval(40)
    timer.timeout.connect(grab)
    timer.start()
    try:
        fn()
    finally:
        timer.stop()
    return caught


def test_selftest_menus_show_no_item_tooltips() -> None:
    """`main.selftest_menu_targets` 那一份菜单名单，逐个真 exec：菜单项只有名字。"""
    import main
    from activity.main_window import MainWindow

    win = MainWindow()
    offenders: list[str] = []
    try:
        for label, fn in main.selftest_menu_targets(win):
            caught = _exec_and_grab(fn)
            assert caught, f"「{label}」没弹出菜单，这一条什么都没验"
            for menu in caught:
                offenders += menu_offenders(menu, label)
    finally:
        win.close()
    assert not offenders, "菜单违反铁律 12：\n" + "\n".join(offenders)


# ======================================================================= 3. 护栏自己要逮得住东西

_BAD_SOURCE = '''
"""模块说明里写「双击打开」「请稍后再试」不算——docstring 不上屏。"""
import logging

log = logging.getLogger(__name__)
_IDLE_HINT = "把要转的文件放进左边那个框。"
ACTION_KIND = "kind"


class Page:
    _EMPTY_NOTE = "还没有记录，先到资源页导入。"

    def build(self):
        """方法说明里的「右键」也不算。"""
        self._send.setToolTip("发送：把这句话发给明言AI（Enter）")
        self._send.setToolTip("")
        QPushButton("发送", toolTip="把这句话发给明言AI")
        QToolTip.showText(pos, "停在这儿松手就分屏")
        self._edit.setPlaceholderText("输入客户名，回车检索")
        self._act.setStatusTip("一句说明")
        self._act.setWhatsThis("一句说明")
        self._tabs.setTabToolTip(0, "切到这一页")
        self._menu.setToolTipsVisible(True)
        self._combo.setItemData(0, "只出得了 Excel", Qt.ItemDataRole.ToolTipRole)
        self._intro = QLabel("这里是你名下的客户，和手机上是同一份。")
        self._data = QLabel("订单 0 个，任务单 0 张")
        self._data.setObjectName("ordersStats")
        layout.addWidget(QLabel("上下键选择，回车打开，Esc 关闭"))
        ok = QLabel("客户：")
        IconButton("trash", "删除文件：删档案记录", label="删除文件")
        IconButton("trash", "删除文件：删档案记录")
        IconButton("trash", label="删除文件")
        IconButton("trash", tooltip="删除文件：删档案记录，删了找不回来")
        IconButton("trash", tooltip="删除文件：删档案记录", label="删除文件")
        IconButton("trash", tooltip="删除文件")
        name_tip(self._del, "删除文件：删档案记录，没保存之前按关闭就不算数")
        tips.name_tip(self._up, name="上传文件：挑好就开始传")
        name_tip(self._ok, "删除文件")
        log.warning("连不上，请稍后再试")
        assert x, "双击那一行"
        self._say("连不上模型服务，请检查网络后重试")
        self._hint.setText(f"AI 复查还有 {n} 处说没守住规则")
        self._why.setText("AI 看出来的，需人工核实：两份不是同一笔业务")
        self._src.setText(f"《{name}》（AI 读）")
        self._ok.setText("已转成 合同.xlsx")
        return "没连上，请稍后再试"
'''


def test_the_source_scan_catches_every_rule() -> None:
    hits = scan_source(_BAD_SOURCE, "activity/fake.py")
    by_rule: dict[str, list[Hit]] = {}
    for h in hits:
        by_rule.setdefault(h.rule, []).append(h)
    for rule in ("tooltip-call", "placeholder-call", "statustip-call", "whatsthis-call",
                 "tooltips-visible", "tooltip-role", "hint-name", "label-literal",
                 "iconbutton-name", "name-tip", "tail-marker", "reminder"):
        assert rule in by_rule, f"护栏逮不住 {rule}：{hits}"
    # 提醒（2026-10-15）：AI 工作状况三句都逮住（f-string 里的字面量也算），结果句与名字放过
    reminders = "\n".join(h.text for h in by_rule["reminder"])
    assert "没守住" in reminders and "看出来的" in reminders and "（AI 读" in reminders
    assert "删了找不回来" in reminders
    assert "已转成" not in reminders
    texts = "\n".join(str(h) for h in hits)
    # 该放过的都放过了
    assert "docstring" not in texts and "方法说明" not in texts
    assert "连不上，请稍后再试" not in texts and "双击那一行" not in texts   # 日志、assert
    assert "ACTION_KIND" not in texts                                     # 名字不像说明的常量
    assert "setToolTip()" not in texts                                     # 清空不算
    assert "订单 0 个" not in texts                                        # 登记过的数据标签
    assert "客户：" not in texts                                           # 字段名的尾巴
    # 图标键：按位置给、按 tooltip= 给都算——死字两处、说明当名字两处，名字本身放过
    assert sum(1 for h in by_rule["iconbutton-name"]) == 4
    assert sum(1 for h in by_rule["iconbutton-name"] if "删了找不回来" in h.text) == 1
    # name_tip 的字面量：一句说明拦住（按位置、按 name= 都算），名字放过
    assert sorted(h.text for h in by_rule["name-tip"]) == [
        "上传文件：挑好就开始传", "删除文件：删档案记录，没保存之前按关闭就不算数"]
    # 铁律 6 原先那个例子：旧记号一个都不含，补上的「后重试 / 请检查」逮得住
    assert any("请检查网络后重试" in h.text for h in by_rule["tail-marker"])
    assert {h.text for h in by_rule["hint-name"]} == {"_IDLE_HINT", "_EMPTY_NOTE"}
    assert any(h.scope == "Page._EMPTY_NOTE" for h in by_rule["tail-marker"])
    assert any(h.scope == "Page.build" and "请稍后再试" in h.text for h in by_rule["tail-marker"])
    assert len(by_rule["tooltip-call"]) == 4     # setToolTip、setTabToolTip、toolTip=、QToolTip.showText
    # 放行名单对得上作用域才放
    site = allow.Site("tail-marker", "activity/fake.py", "Page.build", "测试")
    kept = [h for h in hits if h.rule == "tail-marker" and not _site_matches(site, h)]
    assert all(h.scope != "Page.build" for h in kept)
    # tips.py 自己可以直接调
    assert not [h for h in scan_source('w.setToolTip(name)\n', _TIPS_MODULE) if h.rule == "tooltip-call"]


def test_the_runtime_scan_catches_hints_on_a_real_widget_tree() -> None:
    from PySide6.QtWidgets import QPushButton, QVBoxLayout

    from ui.widgets.hint_bar import HintBar
    from ui.widgets.tips import bare_placeholder, data_tip, item_data_tip, name_tip

    root = QWidget()
    lay = QVBoxLayout(root)
    bad_btn = QPushButton("", root)
    bad_btn.setToolTip("删除文件：删档案记录，没保存之前按关闭就不算数")
    good_btn = QPushButton("", root)
    name_tip(good_btn, "删除文件")
    data_btn = QPushButton("", root)
    data_tip(data_btn, "云端：erpf/2026/09/料单.xls，3.2 MB，已核对")
    bad_edit = QLineEdit(root)
    bad_edit.setPlaceholderText("输入客户名，回车检索")
    good_edit = QLineEdit(root)
    bare_placeholder(good_edit, "搜索")
    kept_edit = QLineEdit(root)
    kept_edit.setPlaceholderText("有什么可以帮到你的吗？")
    bad_label = QLabel("这里是你名下的客户，和手机上是同一份。", root)
    data_label = QLabel("订单 0 个，任务单 0 张，文件 0 份", root)
    data_label.setObjectName("ordersStats")
    name_label = QLabel("客户：", root)
    hidden_label = QLabel("藏起来的那一句，不在眼前就不算。", root)
    hidden_label.hide()
    hidden_tail = QLabel("这一次没存上，请稍后再试。", root)   # 长短藏着不算，「下一步」藏着也算
    hidden_tail.setObjectName("settingsHint")
    hidden_tail.hide()
    bar = HintBar(root)
    bar.show_hint("还没有核对记录，先到资源页导入。", action="去资源页导入", page="orders")
    table = QTableWidget(2, 2, root)
    from PySide6.QtWidgets import QTableWidgetItem, QTreeWidgetItem

    cell = QTableWidgetItem("BL-503")
    cell.setToolTip("双击这一行，我把原件打开")
    table.setItem(0, 0, cell)
    ok_cell = QTableWidgetItem("BL-504")
    item_data_tip(ok_cell, "料单第 12 行：1654×2200，2 片")
    table.setItem(0, 1, ok_cell)
    tail_cell = QTableWidgetItem("BL-505")
    item_data_tip(tail_cell, "料单第 13 行：1654×2200；改数量请右键这一行")
    table.setItem(1, 0, tail_cell)
    # name_tip 把悬停与读屏名设成同一句：相等之外它还得像个名字（S2 那种「名字：一句说明」）
    sneaky_btn = QPushButton("", root)
    name_tip(sneaky_btn, "上传文件：挑好文件就开始传，传完自动登记")
    # 数据标签、数据悬停只放宽长短与句读，「下一步」照样要拦（bll 回来的话从这些格子上屏）
    tail_label = QLabel("客户列表没取到，请到设置页登录。", root)
    tail_label.setObjectName("customerHint")
    tail_data_btn = QPushButton("", root)
    data_tip(tail_data_btn, "灰着是因为还没锁定一单，请先到资源页点中那一行")
    tail_edit = QLineEdit(root)
    tail_edit.setPlaceholderText("回车搜索")         # 四个字、没标点，照样是用法
    tree = QTreeWidget(root)
    tree.setColumnCount(1)
    leaf = QTreeWidgetItem(["LS260920001"])
    leaf.setToolTip(0, "双击展开这一单的文件")
    tree.addTopLevelItem(leaf)
    for w in (bad_btn, good_btn, data_btn, bad_edit, good_edit, kept_edit, bad_label, data_label,
              name_label, bar, table, sneaky_btn, tail_label, tail_data_btn, tail_edit, tree):
        lay.addWidget(w)

    found = "\n".join(runtime_offenders(root, "合成"))
    assert "删档案记录" in found                       # 说明塞进悬停
    assert "回车检索" in found                         # 占位里写用法
    assert "和手机上是同一份" in found                 # 功能旁边的说明标签
    assert "提示条一进页就开着" in found               # 一进页就开着的提示条
    assert "先到资源页导入" in found                   # 提示条上那一句本身也是一句话
    assert "双击这一行" in found                       # 格子上的用法悬停
    assert "挑好文件就开始传" in found                 # name_tip 设的一句说明（悬停 = 读屏名也不行）
    assert "请到设置页登录" in found                   # 数据标签上的下一步
    assert "请先到资源页点中那一行" in found           # 数据悬停上的下一步
    assert "请右键这一行" in found                     # 格子上的数据悬停带下一步
    assert "回车搜索" in found                         # 短占位里的用法
    assert "双击展开这一单的文件" in found             # 树格的悬停
    assert "这一次没存上，请稍后再试" in found         # 藏着的结果行带下一步
    assert "删除文件」" not in found                   # 名字当悬停：放过
    assert "云端：erpf" not in found                   # 数据悬停：放过
    assert "有什么可以帮到你的吗" not in found          # 用户点名要留的占位
    assert "订单 0 个" not in found and "客户：」" not in found
    assert "藏起来的那一句" not in found
    assert "料单第 12 行" not in found

    class _Page(QWidget):
        pass

    page = _Page()
    page._hint = QLabel("核对框都是空的，请稍后再试", page)
    assert page_status_offenders(page, "合成页")
    page._hint.setText("")
    assert not page_status_offenders(page, "合成页")
    root.deleteLater()
    page.deleteLater()


def test_the_menu_scan_catches_item_tooltips_and_visible_tooltips() -> None:
    menu = QMenu()
    menu.addAction("打开")
    act = menu.addAction("删除文件…")
    menu.setToolTipsVisible(True)
    act.setToolTip("删除文件：删了找不回来")
    menu.addAction("双击也能打开")
    found = "\n".join(menu_offenders(menu, "合成菜单"))
    assert "toolTipsVisible" in found and "删了找不回来" in found and "「打开」" not in found
    assert "菜单项「双击也能打开」带下一步" in found

    clean = QMenu()
    clean.addAction("打开")
    clean.addAction("客户资料…")
    assert not menu_offenders(clean, "干净菜单")

    # 真 exec 抓得到、关得掉（计时器挂在这一次上）
    def pop() -> None:
        clean.exec(clean.mapToGlobal(clean.rect().center()))

    assert _exec_and_grab(pop) and not clean.isVisible()
    menu.deleteLater()
    clean.deleteLater()


def test_item_data_tip_marks_every_kind_of_item() -> None:
    """格子上的数据悬停：四种格子（表、列表、树、标准模型）都打得上标记、摘得掉。"""
    from PySide6.QtGui import QStandardItem
    from PySide6.QtWidgets import QListWidgetItem, QTableWidgetItem, QTreeWidgetItem

    from tests.probes_shell import is_data_item
    from ui.widgets.tips import bare_placeholder, item_data_tip

    for item in (QTableWidgetItem("x"), QListWidgetItem("x"), QStandardItem("x")):
        item_data_tip(item, "云端：erpf/料单.xls")
        assert item.toolTip() == "云端：erpf/料单.xls" and is_data_item(item)
        item_data_tip(item, "")
        assert item.toolTip() == "" and not is_data_item(item)
    tree = QTreeWidgetItem(["a", "b"])
    item_data_tip(tree, "第二列的全文", column=1)
    assert tree.toolTip(1) == "第二列的全文" and is_data_item(tree, 1) and not is_data_item(tree, 0)
    with pytest.raises(ValueError):
        bare_placeholder(QLineEdit(), "输入客户名，回车检索")
