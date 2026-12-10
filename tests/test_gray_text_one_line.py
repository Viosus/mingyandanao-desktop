"""灰字最多一行（2026-11-19）。

用户先报「知识库界面点开一条ai规矩的时候会有大量无效文字在“保存这一条”按键下面，挤掉了规则的文本框。这些灰色提示文字其实
可以完全不显示」，改完之后说「此类问题系统性的改善一下」。病根：灰色的数据行（`class="infoText"` 的 QLabel）会自动换行，字一长
就长成两三行，把正文框、表格、预览往下挤；不换行的那种字一长又把窗口最小宽度撑大。

规矩：灰色数据行一律用 `ui/widgets/note_line.NoteLine`（一行、放不下末尾省略、全文在悬停）。直接 `QLabel(...)` 再打上
`infoText` 的，只许是下面登记过的三种——
- **结果行**：人刚做的那一下成没成、正在做到哪、为什么没成（闲着是空的，铁律 12）；长了照样折行，不能省略掉原因；
- **一页 / 一扇窗的主体内容本身**：订单概况那一段、关于与设置那几格的值、对话框里要人看的那一条数据；
- **点下一步之前必须读过的内容**：合并稿、一句话写规矩程序读到的那一句、收件规则程序读到的那一行；
外加字面就是名字的短标题（「客户」「条目」「转成什么格式」，建的时候就写死、不超过 10 个字）。

源码 AST 扫 `activity/` 与 `ui/`：在同一个函数里 `X = QLabel(...)`（或 `FlowLabel(...)`）又 `X.setProperty("class", "infoText")`
的，按 `setObjectName` 的名字或「文件::变量」查下面的名单；没登记的当场红。名单只许写理由，新加一行要说清是哪一种。
"""

from __future__ import annotations

import ast
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

#: 登记过的灰字（名字或「文件::变量」→ 哪一种）
ALLOWED = {
    # ---- 结果行（闲着是空的）
    "ordersHint": "结果", "settingsHint": "结果", "pricingHint": "结果", "excelHint": "结果", "deliverHint": "结果",
    "dictRulesHint": "结果", "dictPagesHint": "结果", "dictNormalizeHint": "结果", "todosHint": "结果", "docHint": "结果",
    "dictEditorNote": "结果（编辑小窗里没存成的原因）", "kbSortSaid": "结果", "ruleConflictResult": "结果",
    "accountHint": "结果", "erpAccountHint": "结果", "provisionHint": "结果", "fillModeHint": "结果", "assistModeHint": "结果",
    "accessState": "结果（不是管理员 / 读名单没成的原因）", "accessPeopleHint": "结果", "accessRolesHint": "结果",
    "accessFolderHint": "结果", "outsourceState": "结果", "auditNote": "结果",
    "shopHint": "结果（车间页状态行；车间用不了时那一句原因）", "shopCrewSaid": "结果（车间名单保存之后一人一句）",
    "cacheState": "结果（清缓存之后那一句；平时是占用多少）", "cadState": "结果（测试转换之后那一句；平时是可用没有）",
    "todosNote": "空状态的事实（「没有待办」，IDLE_FACTS）",
    "activity/format_activity.py::self._hint": "结果（整理页提示条）",
    "activity/check_activity.py::self._hint": "结果（核对页提示条）",
    "activity/form_activity.py::self._hint": "结果（表单页提示条）",
    "ui/widgets/customer_dialog.py::self._problem": "结果（客户资料没存成的原因）",
    # ---- 主体内容
    "summaryText": "主体（订单概况那一段）",
    "aboutValue": "主体（关于那几格的值）", "settingsValue": "主体（设置那几格的值）",
    "ui/widgets/customer_dialog.py::lab": "主体（客户资料窗里只读的那几格）",
    "ui/widgets/inbox_excuse_dialog.py::label": "主体（不算缺小窗里那条规则、那家客户）",
    "ui/widgets/inbox_items_dialog.py::label": "主体（检查项窗里那一项的数据）",
    "compareEmpty": "主体（对照窗那一边摆不出来时的那一句，整块只有它）",
    # ---- 点下一步之前必须读过的内容
    "dictRuleConflict": "必读（合并稿，点「用合并稿」之前要看过）",
    "dictRuleReadout": "必读（收件规则程序读到的那一行，存之前要对得上）",
    "inboxSayReadout": "必读（一句话写规矩程序读到的那一句，点「存」之前要看过）",
}

#: 短标题（字面写死的名字）最长几个字
_CAPTION_MAX = 10
_LABEL_CLASSES = {"QLabel", "FlowLabel"}


def _call_name(node) -> str:
    f = node.func if isinstance(node, ast.Call) else None
    if isinstance(f, ast.Name):
        return f.id
    if isinstance(f, ast.Attribute):
        return f.attr
    return ""


def _target_text(node) -> str:
    return ast.unparse(node)


def scan_source(src: str, rel: str) -> list[str]:
    """一份源码里没登记的灰字（「文件::变量 [名字]」）。"""
    tree = ast.parse(src)
    out: list[str] = []
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        created: dict[str, ast.Call] = {}
        gray: set[str] = set()
        names: dict[str, str] = {}
        for node in ast.walk(fn):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) \
                    and _call_name(node.value) in _LABEL_CLASSES and len(node.targets) == 1:
                created[_target_text(node.targets[0])] = node.value
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                owner = _target_text(node.func.value)
                args = [a.value for a in node.args if isinstance(a, ast.Constant)]
                if node.func.attr == "setProperty" and args[:2] == ["class", "infoText"]:
                    gray.add(owner)
                if node.func.attr == "setObjectName" and args and isinstance(args[0], str):
                    names[owner] = args[0]
        for var in sorted(gray & set(created)):
            call = created[var]
            first = call.args[0] if call.args else None
            if isinstance(first, ast.Constant) and isinstance(first.value, str) and 0 < len(first.value) <= _CAPTION_MAX:
                continue                     # 字面写死的短标题（名字）
            key_name = names.get(var, "")
            key_var = f"{rel}::{var}"
            if key_name in ALLOWED or key_var in ALLOWED:
                continue
            out.append(f"{key_var} [{key_name}]")
    return out


def test_gray_data_rows_are_one_line() -> None:
    bad: list[str] = []
    for top in ("activity", "ui"):
        for path in sorted((ROOT / top).rglob("*.py")):
            rel = path.relative_to(ROOT).as_posix()
            bad += scan_source(path.read_text(encoding="utf-8"), rel)
    assert not bad, ("灰色数据行用 ui/widgets/note_line.NoteLine（一行、放不下省略、全文在悬停）；真是结果行 / 主体 / 必读的，"
                     "登记进 ALLOWED 并写明是哪一种：\n" + "\n".join(bad))


def test_every_allowed_name_still_exists() -> None:
    """名单别烂：登记的名字 / 变量在源码里还找得到（删掉的控件同一笔从名单里拿掉）。"""
    texts = {p.relative_to(ROOT).as_posix(): p.read_text(encoding="utf-8")
             for top in ("activity", "ui") for p in (ROOT / top).rglob("*.py")}
    everything = "\n".join(texts.values())
    gone = []
    for key in ALLOWED:
        if "::" in key:
            rel, var = key.split("::", 1)
            if var not in texts.get(rel, ""):
                gone.append(key)
        elif f'"{key}"' not in everything:
            gone.append(key)
    assert not gone, gone


def test_the_scan_catches_a_wrapping_gray_data_row() -> None:
    src = (
        "class P:\n"
        "    def build(self):\n"
        "        self.meta = QLabel('')\n"
        "        self.meta.setObjectName('someMeta')\n"
        "        self.meta.setProperty('class', 'infoText')\n"
        "        self.meta.setWordWrap(True)\n"
        "        self.cap = QLabel('客户')\n"
        "        self.cap.setProperty('class', 'infoText')\n"
        "        self.hint = QLabel('')\n"
        "        self.hint.setObjectName('ordersHint')\n"
        "        self.hint.setProperty('class', 'infoText')\n"
    )
    assert scan_source(src, "activity/x.py") == ["activity/x.py::self.meta [someMeta]"]


# ---------------------------------------------------------------- NoteLine 本身


def test_note_line_elides_and_keeps_the_full_text() -> None:
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from ui.widgets.note_line import NoteLine

    full = "按 客户「山东冠鲁玻璃」项目「冠鲁（A地块）」筛选，筛出 12 单，其中 3 单已有任务单，" * 3
    line = NoteLine(full)
    assert line.property("class") == "infoText" and not line.wordWrap()
    line.resize(200, line.sizeHint().height())
    line.show()
    QApplication.processEvents()
    assert line.text() == full, "text() 是全文"
    assert line.shown_text() != full and line.shown_text().endswith("…")
    assert line.toolTip() == full and line.property("tipKind") == "data", "被省略了：全文在数据悬停里"
    assert line.minimumSizeHint().width() < 200, "不把一排键顶宽"
    line.setText("共 3 份")
    QApplication.processEvents()
    assert line.shown_text() == "共 3 份" and line.toolTip() == "", "没省略不摆悬停"
    line.set_tip("比的是：核对框 1 料单 1 份")
    assert line.toolTip() == "比的是：核对框 1 料单 1 份"
    line.setText("第一行\n第二行")
    assert "\n" not in line.shown_text() and line.text() == "第一行\n第二行", "换行折成一行摆"
    line.deleteLater()
