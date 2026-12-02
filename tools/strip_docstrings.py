# -*- coding: utf-8 -*-
"""打包时剥掉我们自己代码里的说明文字（2026-11-08 安全评估：用户「担心网页版和网页上的下载包被解析」）。

**为什么**：安装包在免登录下载页上，PyInstaller 的包谁都能几行 Python 拆开。1.13.0 正式包里我们自己那几个包
（bll / activity / ui / schemas）的说明文字约 120 万字：设计理由、几家真客户的名字、共库的库名、应用账号名、
服务器私有目录——等于给想打进来的人画了一张地图。说明文字是写给维护的人看的，程序运行用不着它
（2026-11-08 查过：这几个包里没有一处读 `__doc__`），所以只在打包时剥，**源码树上一个字不动**。

**怎么剥**：按 ast 找到每一段说明文字（模块、类、函数第一句的字符串），把源码里那一段原地换成 `""`，
后面补上原来那么多个换行——**行号一行不差**，运行记录里的报错照旧指得到源码那一行。
换成 `""` 而不是删掉：模块说明后面可能紧跟 `from __future__ import …`，那一句前面只许是说明文字。
断言（assert）不动，所以不用 PyInstaller 的 `optimize=2`（它连断言一起去掉，第三方库也一起剥）。

**接在哪**：`ERPF.spec` 在 Analysis 之后调 `strip_code_cache`（PYZ 里的模块：PyInstaller 6 打 PYZ 时用分析阶段
编好的代码对象，按 `id(a.pure)` 挂在 `CONF['code_cache']` 上，这里把我们那几个包的换成剥过的）与
`strip_script`（入口 main.py 由 PKG 从源文件编译，写一份剥过的副本给它）。漏没漏由 `tools/verify_dist.py`
的「说明文字」那一项对着打出来的 exe 查——缓存没生效、PYZ 被沿用了旧的，都在那里拦下。

Win7 那份（ERPF_win7.spec）同样接着（2026-12-02 恢复 Win7 构建时跟上；11-08 到那天之间它停过）：它用 Python 3.8 打，
这份脚本只用 3.8 就有的东西。
只用标准库，Python 3.8 起都跑得了（`end_lineno` 3.8 才有）。
"""
from __future__ import annotations

import ast
from pathlib import Path

#: 我们自己的包（PYZ 里按模块名第一段认）
APP_PACKAGES = ("bll", "activity", "ui", "schemas")


def _line_starts(data: bytes) -> list:
    starts, pos = [0], 0
    for line in data.splitlines(keepends=True):
        pos += len(line)
        starts.append(pos)
    return starts


def docstring_nodes(tree: ast.AST) -> list:
    """每一段说明文字的那个表达式结点（模块 / 类 / 函数体的第一句字符串）。"""
    out = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", None) or []
            first = body[0] if body else None
            if (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                    and isinstance(first.value.value, str)):
                out.append(first.value)
    return out


def strip_source(data: bytes, filename: str = "<src>") -> bytes:
    """源码字节 → 说明文字换成 `""`、行数不变的源码字节。语法错的原样抛 SyntaxError。

    ast 的列号是 **UTF-8 字节偏移**，所以全程按字节算（中文说明按字符算会切错位置）。"""
    tree = ast.parse(data, filename)
    nodes = docstring_nodes(tree)
    if not nodes:
        return data
    starts = _line_starts(data)
    spans = []
    for n in nodes:
        a = starts[n.lineno - 1] + n.col_offset
        b = starts[n.end_lineno - 1] + n.end_col_offset
        spans.append((a, b, n.end_lineno - n.lineno))
    out = bytearray(data)
    for a, b, extra_lines in sorted(spans, reverse=True):
        out[a:b] = b'""' + b"\n" * extra_lines
    return bytes(out)


def is_app_module(name: str) -> bool:
    return str(name or "").split(".")[0] in APP_PACKAGES


def strip_code_cache(code_cache: dict, pure_toc) -> tuple:
    """把 `pure_toc` 里属于我们那几个包的模块，在 `code_cache` 里换成剥过说明文字的代码对象。

    返回 (换了几个模块, 剥掉多少字节)。编译用原来的源码路径当文件名——PYZ 写包时会再把它换成
    包内的相对路径（`bll\\version.py` 这种），与原先逐字相同。"""
    count = removed = 0
    for name, src_path, typecode in pure_toc:
        if not is_app_module(name) or not str(src_path or "").lower().endswith(".py"):
            continue
        data = Path(src_path).read_bytes()
        stripped = strip_source(data, str(src_path))
        code_cache[name] = compile(stripped, str(src_path), "exec", dont_inherit=True, optimize=0)
        count += 1
        removed += len(data) - len(stripped)
    return count, removed


def strip_script(src_path, out_dir) -> Path:
    """入口脚本写一份剥过说明文字的副本到 `out_dir`，返回副本路径（文件名不变：PKG 里的名字按它起）。"""
    src = Path(src_path)
    dest = Path(out_dir) / src.name
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(strip_source(src.read_bytes(), str(src)))
    return dest
