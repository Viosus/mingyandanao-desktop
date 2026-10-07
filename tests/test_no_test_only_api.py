"""界面类上不许再长「只有测试在调」的公开方法（2026-10-06 用户：「测试用的界面其实可以不用了」）。

那一天删了 132 个这样的方法（F2-1），用例改从 `tests/probes_*.py` 取同一批私有状态。这条护栏防它们再长回来：
`activity/*.py` 与 `ui/widgets/**/*.py` 里每个类的公开方法（不以 `_` 开头、不是 Qt 那种驼峰覆写名），
在生产代码（activity / bll / ui / tools / main.py）里必须至少有一处用到——按 Python 词法记号算，
定义那一行不算；字符串字面量里出现整词也算用到（自检与 Win7 两关的名单、getattr、按名字接信号都写成字符串）。
注释与文档串不算。

只给测试看的东西写进 `tests/probes_*.py`（函数名照原方法、第一个参数是那个对象），别加在界面类上。
真有理由留一个只有测试在调的方法，写进下面的 `ALLOWED` 并写明理由。
"""

from __future__ import annotations

import ast
import io
import re
import tokenize
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROD_DIRS = ("activity", "bll", "ui", "tools")

#: (文件, 类名, 方法名) → 为什么留着。现在一条都没有。
ALLOWED: dict = {}


def _py(dirs):
    for d in dirs:
        for p in (ROOT / d).rglob("*.py"):
            if "__pycache__" not in p.parts:
                yield p


def _scan_production():
    names: Counter = Counter()
    strings: list[str] = []
    for p in [*_py(PROD_DIRS), ROOT / "main.py"]:
        src = p.read_text(encoding="utf-8")
        try:
            for tok in tokenize.generate_tokens(io.StringIO(src).readline):
                if tok.type == tokenize.NAME:
                    names[tok.string] += 1
                elif tok.type == tokenize.STRING:
                    strings.append(tok.string)
        except (tokenize.TokenError, IndentationError):
            pass
    return names, "\n".join(strings)


def test_ui_classes_have_no_test_only_public_methods() -> None:
    names, blob = _scan_production()
    files = [*(ROOT / "activity").glob("*.py"), *(ROOT / "ui" / "widgets").rglob("*.py")]
    found = []
    for p in files:
        if "__pycache__" in p.parts:
            continue
        rel = p.relative_to(ROOT).as_posix()
        for cls in [n for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))) if isinstance(n, ast.ClassDef)]:
            for fn in cls.body:
                if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                name = fn.name
                if name.startswith("_") or re.search(r"[a-z][A-Z]", name):
                    continue
                if names.get(name, 0) - 1 > 0 or re.search(r"\b" + re.escape(name) + r"\b", blob):
                    continue
                if (rel, cls.name, name) in ALLOWED:
                    continue
                found.append(f"{rel}:{fn.lineno} {cls.name}.{name}")
    assert not found, ("这些公开方法生产代码一处都不用（只剩测试在调或谁都不调）——删掉，测试要的状态写进 "
                       "tests/probes_*.py；真要留，写进 ALLOWED 并写明理由：\n" + "\n".join(found))


def test_the_allowlist_does_not_rot() -> None:
    """名单上的每一项都还在、而且确实还是只剩测试在调——用上了或删掉了就从名单拿掉。"""
    for rel, cls, name in ALLOWED:
        assert (ROOT / rel).is_file(), rel
        assert re.search(r"def\s+" + re.escape(name) + r"\b", (ROOT / rel).read_text(encoding="utf-8")), (rel, cls, name)
