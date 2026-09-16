# -*- mode: python ; coding: utf-8 -*-
"""Win7 版打包配置（2026-09-09 用户：「做一个 win7 能用的版本发布网上，win10 版本不变」）。

与 ERPF.spec 的差别只有三处，别的一律照抄——两个版本出的是**同一份源码**：
1. `pathex` 加上 `packaging/win7`，让 `import PySide6` 落到那个转发给 PySide2 的垫片上
   （为什么用垫片而不分叉代码库，见 packaging/win7/PySide6/__init__.py 的文件头）；
2. 收集 PySide2 而不是 PySide6；
3. 产物目录叫 ERPF-win7，免得和 Win10 版的 dist/ERPF 互相覆盖。

**Win7 上不去的两道坎**（2026-09-09 实测，别再重复排查）：
  ① `python314.dll` 要 `api-ms-win-core-path-l1-1-0.dll`（PathCch*，Win8 才引入）；
  ② **Qt6 的 `qwindows.dll` 平台插件要 WinRT**——这条绕不过，没有平台插件连窗口都开不出来。
所以 Win7 版必须是 Python 3.8 + PySide2/Qt5.15，两样缺一不可。

**构建机必须用纯 ASCII 路径**（同样是当天实测）：PySide2/Qt5.15 装在中文路径下，
`QApplication` 一构造就 0xC0000409 崩溃，Qt 连一行日志都来不及打；Python 3.8 的
pathlib 解析中文路径也会抛 WinError 123。Qt6 没这个毛病，所以 Win10 版一直没暴露。
本仓库路径含中文，构建前请把源码复制到 `C:\erpf7\src` 之类的 ASCII 目录再跑。
"""

# spec 本身也要跑在 Python 3.8 上：`tuple[str, bool, str]` 这类注解在 3.9 以前会
# 在运行时求值并抛 TypeError（2026-09-09 首次构建就撞上）。
from __future__ import annotations

import json as _json
import re as _re
import subprocess as _subprocess
from datetime import datetime as _datetime
from pathlib import Path as _Path

_ROOT = _Path(SPECPATH).resolve()


def _git_state() -> tuple[str, bool, str]:
    """(短哈希, 树是否干净, 脏文件清单)。任何异常都算「不干净」，绝不 fail-open。"""
    def run(*args: str) -> str:
        # core.quotepath=false：不加的话中文文件名会被 git 转义成 \350\243... 的八进制串，
        # 警告里列出来人看不懂是哪个文件（铁律 6，2026-09-08 实际打出来才发现）
        out = _subprocess.run(["git", "-c", "core.quotepath=false", *args], cwd=str(_ROOT),
                              capture_output=True, text=True, encoding="utf-8",
                              timeout=30, check=True)
        return out.stdout.strip()

    try:
        return run("rev-parse", "--short", "HEAD"), not run("status", "--porcelain"), run("status", "--porcelain")
    except Exception as exc:  # noqa: BLE001 - git 不在 PATH / 不是仓库 / 超时，一律按脏处理
        return "", False, f"(git 状态查不到：{exc.__class__.__name__}: {exc})"


_head, _clean, _dirty = _git_state()
_version = ""
_m = _re.search(r'VERSION\s*=\s*"([^"]+)"', (_ROOT / "bll" / "version.py").read_text(encoding="utf-8"))
if _m:
    _version = _m.group(1)

if not _clean:
    print("=" * 78)
    print("[ERPF.spec] 警告：工作树不干净，这次构建会把**未提交的改动**打进安装包。")
    print("[ERPF.spec] 多会话共用一个工作树时尤其危险：别人没写完的代码会被你打包发出去。")
    for _line in _dirty.splitlines()[:20]:
        print("[ERPF.spec]   " + _line)
    print("[ERPF.spec] publish_release.py 会拒绝上传这个包（要强发得显式加 --allow-dirty）。")
    print("=" * 78)

_build_info = _ROOT / "build" / "build_info.json"
_build_info.parent.mkdir(parents=True, exist_ok=True)
# 这份**会随包发到客户机器**，所以只写这四项：版本、构建时间、git 短哈希、干不干净。
# 分支名、完整哈希、构建机用户名一律不写。
_build_info.write_text(_json.dumps({
    "version": _version,
    "built_at": _datetime.now().isoformat(timespec="seconds"),
    "git_head": _head,
    "clean": _clean,
}, ensure_ascii=False, indent=2), encoding="utf-8")

a = Analysis(
    ["main.py"],
    # 让 `import PySide6` 落到转发给 PySide2 的垫片上
    pathex=[str(_ROOT / "packaging" / "win7")],
    binaries=[],
    datas=[
        ("ui/styles", "ui/styles"),
        ("ui/assets", "ui/assets"),
        ("config/*.example.yaml", "config"),
        ("config/prompt_*.md", "config"),      # 通配，理由见 ERPF.spec 同一行（2026-09-16）
        # 客户的合同原版（带占位符，tools/make_contract_template.py 生成）：「导出订单」按它出文书（2026-09-05）
        ("templates/*.docx", "templates"),
        # 厂里的加工承揽合同与订单原版（tools/make_xls_templates.py 生成）：
        # 「导出合同」的 Excel 版式与「导出订单」（2026-09-14）
        ("templates/*.xlsx", "templates"),
        ("build/build_info.json", "."),
    ],
    # pymysql 是纯 Python，正常会被自动收集；显式列出以防它内部的按需 import 被漏掉（2026-09-05 共库）
    hiddenimports=["pymysql", "pymysql.cursors", "pymysql.constants.CLIENT",
                   # 垫片是 `from PySide2.X import *`，PyInstaller 的静态分析看不透 *，
                   # 显式点名这三个模块（源码真正用到的只有它们）
                   "PySide2.QtCore", "PySide2.QtGui", "PySide2.QtWidgets"],
    # 空 hook 盖掉内置的 PySide6 hook，否则 PyInstaller 会以为要收两套 Qt 而中止
    hookspath=[str(_ROOT / "packaging" / "win7" / "hooks")],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter"],
    noarchive=False,
)
# __pycache__ 一律不进包（2026-09-09 审出来的）：`datas` 里 ui/styles 与 ui/assets 是
# **整目录**收，而仓库里只要有人拿别的解释器跑过一次（做 Win7 版时用 Python 3.8 在仓库
# 根跑过自检），就会留下 `__pycache__/*.cpython-38.pyc`，跟着进 Win10 安装包。
# 打包读的是工作树不是 commit，.gitignore 挡不住它——只能在这里滤。
a.datas = [_d for _d in a.datas if "__pycache__" not in str(_d[0]).replace("\\", "/")]

# PyInstaller 除了分析期 hook，还会按收集到的模块注入**运行时** hook。
# `hookspath` 盖不住运行时 hook，于是打出来的包一启动就抛：
#   RuntimeError: Cannot execute run-time hook for 'PySide6' because run-time hook
#   for 'PySide2' has been run before ...
# 这里把 PySide6 那个运行时 hook 摘掉——包里根本没有 Qt6，该跑的是 PySide2 那个。
_before = len(a.scripts)
a.scripts = [_s for _s in a.scripts if "pyi_rth_pyside6" not in str(_s[0]).lower()]
print(f"[ERPF_win7.spec] 摘掉 PySide6 运行时 hook：{_before} -> {len(a.scripts)} 个启动脚本")

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ERPF",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="ERPF-win7",
)
