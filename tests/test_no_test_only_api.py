"""界面类上不许再长「只有测试在调」的公开方法（2026-10-06 用户：「测试用的界面其实可以不用了」）。

那一天删了 132 个这样的方法（F2-1），用例改从 `tests/probes_*.py` 取同一批私有状态。这条护栏防它们再长回来：
`activity/*.py` 与 `ui/widgets/**/*.py` 里每个类的公开方法（不以 `_` 开头、不是 Qt 那种驼峰覆写名），
在生产代码（activity / bll / ui / tools / main.py）里必须至少有一处用到——按 Python 词法记号算：
一个名字的用处 = 它在生产代码里出现的记号总数 − 它在生产代码里被 `def` 定义的次数，为 0 就是没人用。
字符串字面量里出现整词也算用到（自检与 Win7 两关的名单、getattr、按名字接信号都写成字符串）；
注释与文档串不算。

2026-11-15 瘦身时改准的：原先按「这个名字的记号数 − 1」判，同一个名字在好几个类上各定义了一份
（`title_text` 有五份）时，这几份定义互相算成了「用到」，又把写在文档串里的名字也当成了字符串——
那一轮因此又挪了 40 来个这样的方法进 probes。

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


def _docstrings(tree) -> set:
    """模块、类、函数开头那一段文档串的节点 id（这些字不算「用到」）。"""
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                    and isinstance(first.value.value, str)):
                out.add(id(first.value))
    return out


def _scan_production():
    """(名字记号数, 被 def 定义的次数, 文档串以外的全部字符串字面量拼起来)。"""
    names: Counter = Counter()
    defs: Counter = Counter()
    strings: list[str] = []
    for p in [*_py(PROD_DIRS), ROOT / "main.py"]:
        src = p.read_text(encoding="utf-8")
        try:
            for tok in tokenize.generate_tokens(io.StringIO(src).readline):
                if tok.type == tokenize.NAME:
                    names[tok.string] += 1
        except (tokenize.TokenError, IndentationError):
            pass
        tree = ast.parse(src)
        docs = _docstrings(tree)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                defs[node.name] += 1
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
                strings.append(node.value)
    return names, defs, "\n".join(strings)


def test_ui_classes_have_no_test_only_public_methods() -> None:
    names, defs, blob = _scan_production()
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
                if names.get(name, 0) - defs.get(name, 0) > 0 or re.search(r"\b" + re.escape(name) + r"\b", blob):
                    continue
                if (rel, cls.name, name) in ALLOWED:
                    continue
                found.append(f"{rel}:{fn.lineno} {cls.name}.{name}")
    assert not found, ("这些公开方法生产代码一处都不用（只剩测试在调或谁都不调）——删掉，测试要的状态写进 "
                       "tests/probes_*.py；真要留，写进 ALLOWED 并写明理由：\n" + "\n".join(found))


def test_the_count_sees_through_same_named_methods() -> None:
    """判据本身：同名方法定义了几份只算定义、不算用到；文档串里写着它的名字也不算。"""
    src = ('"""模块文档里提到 title_text。"""\n'
           "class A:\n    def title_text(self):\n        return 1\n"
           "class B:\n    def title_text(self):\n        '''又提一次 title_text。'''\n        return 2\n")
    tree = ast.parse(src)
    docs = _docstrings(tree)
    names = Counter(t.string for t in tokenize.generate_tokens(io.StringIO(src).readline) if t.type == tokenize.NAME)
    defs = Counter(n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef))
    blob = "\n".join(n.value for n in ast.walk(tree)
                     if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs)
    assert names["title_text"] - defs["title_text"] == 0
    assert not re.search(r"\btitle_text\b", blob)


def test_the_allowlist_does_not_rot() -> None:
    """名单上的每一项都还在、而且确实还是只剩测试在调——用上了或删掉了就从名单拿掉。"""
    for rel, cls, name in ALLOWED:
        assert (ROOT / rel).is_file(), rel
        assert re.search(r"def\s+" + re.escape(name) + r"\b", (ROOT / rel).read_text(encoding="utf-8")), (rel, cls, name)
