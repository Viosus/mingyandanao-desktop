# -*- mode: python ; coding: utf-8 -*-
# PyInstaller 打包配置。照抄 D:\GlassApp\GlassApp.spec 的 datas 写法：
# QSS/资产/配置模板/文档都打进包；真配置(config/*.yaml)不打包，装机后现场生成。
#
# config 整目录打包（2026-08-27 修）：原先逐个列 *.example.yaml，新增模板时容易漏。
# 漏 config/prompt_chat.md 尤其危险——bll/ai/chat_service.py 找不到它会静默回落到
# 一句极简 system prompt，不报错但对话质量无声劣化。整目录打包杜绝这类遗漏；
# 真配置 *.yaml 本就 gitignore、构建机上不存在，不会被打进包（装机后现场生成）。

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=[
        ("ui/styles", "ui/styles"),
        ("ui/assets", "ui/assets"),
        ("config", "config"),
        ("CLAUDE.md", "."),
        ("CONVENTIONS.md", "."),
    ],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter"],
    noarchive=False,
)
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
