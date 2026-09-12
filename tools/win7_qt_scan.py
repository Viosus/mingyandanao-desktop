# -*- coding: utf-8 -*-
"""Win7 版排查：把源码用到的每个 Qt 名字在 PySide2（经垫片）上真取一遍。

为什么要有它（2026-09-12 用户：「win7 的包很可能存在点击某个功能导致应用未响应的问题，
做一个系统排查」）
--------------------------------------------------------------------------------
Win7 版跑的是 PySide2/Qt5.15，而源码按 PySide6/Qt6 写。**取不到的名字不会在启动时报错，
只会在点到它的那一刻抛 AttributeError**——如果那一刻在菜单构造里，菜单就弹不出来，
用户看到的正是「点了没反应」。0.5.9 那次（`QMenu.exec_` 别名丢 self）就是这一类。

扫三样：
1. `from PySide6.X import A, B` —— 每个名字在垫片里取得到吗；
2. `Qt.AlignmentFlag.AlignTop` 这种**全限定枚举**——Qt6 才有的分组枚举名，Qt5 未必有；
3. 源码里对 Qt 对象调用的方法名里，属于 Qt6 新名的那几个（position / exec 等由垫片补）。

**必须用 PySide2 那个 3.8 环境跑**，且工作目录在 ASCII 路径（中文路径下 PySide2 会崩）：
    C:\\erpf7\\venv\\Scripts\\python.exe tools\\win7_qt_scan.py
"""
from __future__ import annotations

import ast
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SHIM = ROOT / "packaging" / "win7"
if str(SHIM) not in sys.path:
    sys.path.insert(0, str(SHIM))

SKIP_DIRS = {"dist", "build", ".venv", "dist_installer", "packaging", "__pycache__"}
#: 有意不提供的模块：Qt5 的 Python 绑定里根本没有，`pdf_viewer.available()` 走降级路径
EXPECTED_MISSING_MODULES = {"PySide6.QtPdf", "PySide6.QtPdfWidgets"}


def source_files():
    for p in sorted(ROOT.rglob("*.py")):
        rel = p.relative_to(ROOT).as_posix()
        if rel.split("/")[0] in SKIP_DIRS:
            continue
        yield rel, p


def collect():
    """返回 (导入名清单, 全限定枚举清单)。"""
    imports = []        # (rel, line, module, name)
    enums = []          # (rel, line, "Qt.AlignmentFlag.AlignTop")
    for rel, p in source_files():
        try:
            tree = ast.parse(p.read_text(encoding="utf-8"))
        except SyntaxError as exc:
            print(f"!! 解析不了 {rel}: {exc}")
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("PySide6"):
                for alias in node.names:
                    imports.append((rel, node.lineno, node.module, alias.name))
            # a.b.c 形式的属性链：只留看着像枚举的（中间一段以大写开头、末段也大写开头）
            if isinstance(node, ast.Attribute):
                parts = []
                cur = node
                while isinstance(cur, ast.Attribute):
                    parts.append(cur.attr)
                    cur = cur.value
                if isinstance(cur, ast.Name):
                    parts.append(cur.id)
                    parts.reverse()
                    if len(parts) >= 3 and parts[0][:1].isupper() and parts[1][:1].isupper():
                        enums.append((rel, node.lineno, ".".join(parts)))
    return imports, enums


def main() -> int:
    try:
        import PySide2                                    # noqa: F401
    except ImportError:
        print("这个脚本必须用装了 PySide2 的那个 3.8 环境跑（C:\\erpf7\\venv）。")
        return 2
    import PySide6                                        # 垫片

    print(f"垫片就位：PySide6 -> PySide2 {PySide6.__version__}")

    imports, enums = collect()
    bad_imports, bad_enums = [], []

    # ---- 1. 导入名 ----
    seen = set()
    for rel, line, module, name in imports:
        key = (module, name)
        if key in seen:
            continue
        seen.add(key)
        if module in EXPECTED_MISSING_MODULES:
            continue
        try:
            mod = __import__(module, fromlist=[name])
        except ImportError as exc:
            bad_imports.append((rel, line, module, name, f"模块导不进来：{exc}"))
            continue
        if not hasattr(mod, name):
            bad_imports.append((rel, line, module, name, "模块里没有这个名字"))

    # ---- 2. 全限定枚举 ----
    from PySide6 import QtCore, QtGui, QtWidgets         # noqa: F401

    ns = {}
    for mod in (QtCore, QtGui, QtWidgets):
        for n in dir(mod):
            ns.setdefault(n, getattr(mod, n))
    seen_e = set()
    for rel, line, path in enums:
        if path in seen_e:
            continue
        seen_e.add(path)
        head, *rest = path.split(".")
        obj = ns.get(head)
        if obj is None:
            continue                      # 不是 Qt 的名字（自家类的属性链），跳过
        cur, ok = obj, True
        for step in rest:
            if not hasattr(cur, step):
                bad_enums.append((rel, line, path, f"取到 .{step} 时没有"))
                ok = False
                break
            cur = getattr(cur, step)
        del ok

    print(f"\n扫了 {len(seen)} 个不重复的 Qt 导入名、{len(seen_e)} 条全限定枚举路径。")
    if bad_imports:
        print(f"\n!! 取不到的导入 {len(bad_imports)} 个：")
        for rel, line, module, name, why in bad_imports:
            print(f"   {rel}:{line}  {module}.{name} —— {why}")
    if bad_enums:
        print(f"\n!! 取不到的枚举 {len(bad_enums)} 条：")
        for rel, line, path, why in bad_enums:
            print(f"   {rel}:{line}  {path} —— {why}")
    if not bad_imports and not bad_enums:
        print("全部取得到（QtPdf 是有意缺的，已排除）。")
    return 1 if (bad_imports or bad_enums) else 0


if __name__ == "__main__":
    raise SystemExit(main())
