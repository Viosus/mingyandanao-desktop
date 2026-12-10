# -*- coding: utf-8 -*-
"""代码里会上屏的字符串不许带服务器私有目录（0.9.0 放行审）。

`tests/test_packaging.py` 管的是**随包发出去的文本文件**（yaml / md），射程到不了代码里的字符串；
而设置页登录那句「请联系管理员（/opt/erpf/private/<公司>/auth.yaml）」从 2026-09-13 起一直上屏，
直到 0.9.0 放行审才被捞出来。这里用 ast 扫 bll / activity / ui 下每个字符串常量，
**跳过 docstring**（那是给维护的人看的，不上屏）。只扫服务器私有目录这一种写法。
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

_TOKENS = ("/opt/erpf",)


def _docstring_nodes(tree: ast.AST) -> set:
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", None) or []
            if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) \
                    and isinstance(body[0].value.value, str):
                out.add(id(body[0].value))
    return out


def test_no_user_visible_string_names_the_server_private_directory() -> None:
    hits = []
    for top in ("bll", "activity", "ui"):
        for path in sorted((ROOT / top).rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            docs = _docstring_nodes(tree)
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
                    if any(t in node.value for t in _TOKENS):
                        hits.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert hits == [], "这些字符串会上屏，却写着服务器私有目录：" + "、".join(hits)


def test_no_user_visible_string_points_to_a_log_that_does_not_exist() -> None:
    """装出来的程序没有配日志文件（exe 是 console=False，`logging` 的记录与 stderr 都丢了），
    所以界面上不许说「详情记在日志里」——那是把人指向一个不存在的东西（0.9.0 放行审，原先 11 处）。"""
    hits = []
    for top in ("bll", "activity", "ui"):
        for path in sorted((ROOT / top).rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            docs = _docstring_nodes(tree)
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
                    if "详情记在日志" in node.value:
                        hits.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert hits == [], "这些字符串会上屏，却指向不存在的日志：" + "、".join(hits)
