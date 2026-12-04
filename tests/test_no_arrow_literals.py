"""代码里写死的字符串不许带箭头与象形字符（铁律 5，2026-10-14 1.0 前查缺补漏补的一道）。

`test_plain_text_ui` 扫的是建出来的控件上的字，摸不到「运行时才拼出来」的那几句：确认卡上「改的是：B2「1」→「2」」、
更改记录里「旧 → 新」、核对页 AI 那一栏「对齐列「编号」↔「玻璃编号」」——这一天查出来七处，全是这么漏的。
这里直接扫 bll / activity / ui 的字符串字面量（文档串不算）。放行的只有下面这几种，每条写明为什么。
"""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_PICTO = re.compile(r"[←-⇿■-◿☀-➿\U0001F300-\U0001FAFF]")

#: (文件, 字面量里的一截) → 为什么放行
ALLOWED = {
    ("bll/ai/sanitize.py", ""): "净化本身：认这些字符的正则",
    ("bll/brain/present.py", ""): "净化服务器回来的字：认这些字符的正则",
    ("bll/knowledge/doc_import.py", "√○"): "认国标表格行的正则（原件里的勾与圈）",
    ("bll/inbox/ai_read.py", "✕"): "乘号的几种写法，归一用的翻译表",
    ("bll/ai/tools.py", "键 → 值"): "工具参数说明，只给模型看",
    ("bll/ai/tools.py", "→ 标准写法"): "工具描述，只给模型看（确认卡不摆工具描述）",
    ("bll/exports.py", "→"): "导出到台账 Excel 里的工序先后（交付件，不是界面上的字）",
    ("bll/formats/drawing_sheets.py", "→"): "图纸清单 Excel 里那一张表的标题（交付件）",
    ("bll/formats/glass_takeoff.py", "→"): "玻璃尺寸统计 Excel 里的图例说明（交付件）",
    ("bll/exports_template.py", "☑"): "出单格式填出来的单据上打勾格写的勾（交付件；公司自己的表上原来就是「□送货」）",
    ("bll/exports_template.py", "□"): "出单格式填出来的单据上没勾的那个框（交付件，同上）",
    ("bll/formats/template_mark.py", "□"): "认公司空白原件上印着的打勾框（「□送货 □自提」）的正则，不上屏",
    ("bll/formats/template_mark.py", "☐"): "同上（原件上另一种框字）",
}


def _hits() -> list[str]:
    out = []
    for d in ("bll", "activity", "ui"):
        for p in sorted((ROOT / d).rglob("*.py")):
            rel = p.relative_to(ROOT).as_posix()
            tree = ast.parse(p.read_text(encoding="utf-8"))
            docs = {id(n.body[0].value) for n in ast.walk(tree)
                    if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                    and n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
            for n in ast.walk(tree):
                if not (isinstance(n, ast.Constant) and isinstance(n.value, str)) or id(n) in docs:
                    continue
                if not _PICTO.search(n.value):
                    continue
                if any(f == rel and piece in n.value for (f, piece) in ALLOWED):
                    continue
                out.append(f"{rel}:{n.lineno} {n.value[:40]!r}")
    return out


def test_no_arrows_or_pictographs_in_string_literals() -> None:
    hits = _hits()
    assert not hits, "换成字（改成 / 对 / 到）：" + "; ".join(hits)
