# -*- coding: utf-8 -*-
"""打包时剥说明文字（tools/strip_docstrings.py）与打包检查认说明文字、认 key（tools/verify_dist.py）。

2026-11-08 安全评估：安装包在免登录下载页上，谁都拆得开。剥的那一步要保证三件事：行号一行不差
（运行记录里的报错要指得到源码）、语义不变（断言、`from __future__` 照旧）、我们那几个包一段说明文字都不剩。
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

from tools import strip_docstrings as sd
from tools import verify_dist as vd
from tests.every_row import every_row

ROOT = Path(__file__).resolve().parents[1]


def _sources():
    for pkg in sd.APP_PACKAGES:
        yield from sorted((ROOT / pkg).rglob("*.py"))
    yield ROOT / "main.py"


def _stmts(tree):
    return [(type(n).__name__, n.lineno) for n in ast.walk(tree) if isinstance(n, ast.stmt)]


def test_the_two_package_lists_are_the_same():
    assert vd.APP_PACKAGES == sd.APP_PACKAGES


def test_every_shipped_source_keeps_its_line_numbers_and_loses_its_docstrings():
    """全仓我们那几个包逐份剥一遍：每一句还在原来那一行，说明文字一段不剩，剥完照样编得过。"""
    files = list(_sources())
    assert len(files) > 300
    for path in files:
        data = path.read_bytes()
        out = sd.strip_source(data, str(path))
        before, after = ast.parse(data), ast.parse(out)
        assert _stmts(before) == _stmts(after), path
        assert data.count(b"\n") == out.count(b"\n"), path
        assert all(n.value == "" for n in sd.docstring_nodes(after)), path
        code = compile(out, str(path), "exec", dont_inherit=True)
        assert vd._docstrings_in(code) == 0, path


def test_chinese_docstrings_mid_line_and_future_imports():
    src = ('"""模块说明：服务器目录 /opt/x"""\n'
           "from __future__ import annotations\n"
           "class C:\n"
           '    """类的说明\n    第二行"""\n'
           "    def f(self):  # 注释\n"
           '        """函数说明"""; x = 1\n'
           "        assert x == 1\n"
           "        return x\n"
           'def g(): """一行里的说明"""\n').encode("utf-8")
    out = sd.strip_source(src)
    text = out.decode("utf-8")
    assert "说明" not in text and "/opt/x" not in text
    assert "assert x == 1" in text and "from __future__ import annotations" in text
    ns: dict = {}
    exec(compile(out, "<t>", "exec", dont_inherit=True), ns)
    assert ns["C"]().f() == 1 and ns["g"]() is None
    assert not ns["C"].__doc__ and not ns["C"].f.__doc__
    # 第 9 行的 return 剥完还在第 9 行
    assert [n.lineno for n in ast.walk(ast.parse(out)) if isinstance(n, ast.Return)] == [9]


def test_strings_that_are_not_docstrings_stay():
    src = 'def f():\n    x = "不是说明文字"\n    return x\n'.encode("utf-8")
    assert sd.strip_source(src) == src


def test_verify_counts_module_class_and_function_docstrings():
    code = compile('"""m"""\nclass C:\n    """c"""\n    def f(self):\n        """f"""\n', "<t>", "exec")
    assert vd._docstrings_in(code) == 3
    stripped = compile(sd.strip_source(b'"""m"""\nclass C:\n    """c"""\n    def f(self):\n        """f"""\n'),
                       "<t>", "exec")
    assert vd._docstrings_in(stripped) == 0


def test_strip_code_cache_only_touches_our_packages(tmp_path):
    ours = tmp_path / "bll" / "x.py"
    theirs = tmp_path / "httpx" / "y.py"
    for p in (ours, theirs):
        p.parent.mkdir(parents=True)
        p.write_text('"""说明"""\nA = 1\n', encoding="utf-8")
    cache = {"httpx.y": "原样"}
    n, removed = sd.strip_code_cache(cache, [("bll.x", str(ours), "PYMODULE"), ("httpx.y", str(theirs), "PYMODULE")])
    assert n == 1 and removed > 0
    assert cache["httpx.y"] == "原样"
    assert vd._docstrings_in(cache["bll.x"]) == 0


@every_row("text", [
    "LTAI5tFakeFakeFake1234",
    'password: "s3cretValue"',
    "  access_key_secret: abcdEFGH1234",
    "cloud_secret: 'k9k9k9k9k9'",
])
def test_key_shapes_are_caught(text):
    assert vd.KEY_RE.search(text)


@every_row("text", [
    'password: "TODO(plant)"',
    "cloud_secret: TODO(plant)",
    'api_key: ""',
    "access_key_id:",
    "password:   # 登录后下发",
    "口令写在 password 那一格",
])
def test_placeholders_are_not_keys(text):
    assert not vd.KEY_RE.search(text)


def test_shipped_templates_pass_the_key_scan():
    """随包的配置模板与提示词过得了新的 key 判据（口令那几格都是 TODO(plant)）。"""
    for path in sorted((ROOT / "config").glob("*.example.yaml")) + sorted((ROOT / "config").glob("prompt_*.md")):
        assert not vd.KEY_RE.search(path.read_text(encoding="utf-8")), path.name
