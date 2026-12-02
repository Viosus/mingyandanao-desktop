"""`bll/quote_core` 只许用标准库、只许包内相互引用（2026-10-21）。

这个包要原样带到销售服务端（`tools/sync_quote_core.py`）：引了 `bll.*`、Qt、yaml、库，搬过去就跑不起来，
或者更糟——在服务端悄悄换成另一份判据，电脑和手机报出两个价。
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / "bll" / "quote_core"

_ALLOWED = {"__future__", "dataclasses", "decimal", "datetime", "json", "math", "pathlib", "re", "typing", "types",
            "unicodedata"}


def _imports(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                yield a.name.split(".")[0], 0
        elif isinstance(node, ast.ImportFrom):
            yield (node.module or "").split(".")[0], node.level


def test_core_imports_only_stdlib_and_itself():
    bad = []
    for path in sorted(CORE.rglob("*.py")):
        for mod, level in _imports(path):
            if level > 0:
                continue                       # from .xxx import …
            if mod not in _ALLOWED:
                bad.append(f"{path.relative_to(ROOT)}: {mod}")
    assert not bad, bad


def test_allowed_modules_are_really_stdlib():
    names = getattr(sys, "stdlib_module_names", None)     # 3.10 起才有（Win7 那套是 3.8）
    if names is None:
        import pytest

        pytest.skip("这版 Python 没有 stdlib_module_names")
    for mod in _ALLOWED:
        assert mod in names, mod
