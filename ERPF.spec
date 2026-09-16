# -*- mode: python ; coding: utf-8 -*-
# PyInstaller 打包配置。照抄 D:\GlassApp\GlassApp.spec 的 datas 写法：
# QSS/资产/配置模板/文档都打进包；真配置(config/*.yaml)不打包，装机后现场生成。
#
# config 用通配符打包（2026-08-27 两次修正，两个坑都别再踩）：
#   坑一：最初逐个列 example 文件名，新增模板时漏掉。漏 config/prompt_chat.md 尤其危险——
#         bll/ai/chat_service.py 找不到它会静默回落到一句极简 system prompt，
#         不报错但对话质量无声劣化。用 *.example.yaml 通配符杜绝这类遗漏。
#   坑二：改成整目录 ("config", "config") 后，把**开发机上的真配置 config/llm.yaml
#         连同里面的 API Key 一起打进了安装包**（当场在产物里抓到）。构建机上有没有真配置
#         不由我们决定——开发者自己要跑通功能就会建。所以**绝不能整目录打包 config**，
#         必须显式只取模板与提示词。真配置一律装机后由 tools/first_run_setup.py 现场生成。
#
# 2026-09-08 两处收紧（三条会话共用一个工作树期间踩出来的）：
#   1. **不再打包 CLAUDE.md / CONVENTIONS.md**。那是工程口径（库账号、共库名、授权范围、
#      财务数据外发的拍板留档、成本模型内部口径），装到厂里机器上没有任何用途，纯增暴露面。
#      运行时从来没有按路径读过这两份（全仓 grep 过），删掉无副作用。
#   2. **写 build_info.json 进包**：记下这次构建用的版本号、git 短哈希、工作树干不干净。
#      因为**打包读的是工作树不是 commit**——谁的改动没提交，只要构建那一刻躺在磁盘上就进包，
#      事后 git 历史里查不出来。tools/publish_release.py 上传前会读它，脏就拒发。
#      查不到 git 时**一律记 clean=false**（fail-closed）：失败时默认放行的闸门比没有闸门更糟。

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
    pathex=[],
    binaries=[],
    datas=[
        ("ui/styles", "ui/styles"),
        ("ui/assets", "ui/assets"),
        ("config/*.example.yaml", "config"),
        # 提示词也按通配（2026-09-16 发 0.6.11 前审出：新加的 prompt_check_ai.md 按名单列时漏了，
        # 装出来的 AI 核对只剩内置的一句话兜底——与上面坑一是同一个教训，只是 md 那一行当时没跟着改）
        ("config/prompt_*.md", "config"),
        # 客户的合同原版（带占位符，tools/make_contract_template.py 生成）：「导出订单」按它出文书（2026-09-05）
        ("templates/*.docx", "templates"),
        # 厂里的加工承揽合同与订单原版（tools/make_xls_templates.py 生成）：
        # 「导出合同」的 Excel 版式与「导出订单」（2026-09-14）
        ("templates/*.xlsx", "templates"),
        ("build/build_info.json", "."),
    ],
    # pymysql 是纯 Python，正常会被自动收集；显式列出以防它内部的按需 import 被漏掉（2026-09-05 共库）
    hiddenimports=["pymysql", "pymysql.cursors", "pymysql.constants.CLIENT"],
    hookspath=[],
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
    name="ERPF",
)
