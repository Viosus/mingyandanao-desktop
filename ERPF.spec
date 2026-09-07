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

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=[
        ("ui/styles", "ui/styles"),
        ("ui/assets", "ui/assets"),
        ("config/*.example.yaml", "config"),
        ("config/prompt_chat.md", "config"),
        # 客户的合同原版（带占位符，tools/make_contract_template.py 生成）：「导出订单」按它出文书（2026-09-05）
        ("templates/*.docx", "templates"),
        ("CLAUDE.md", "."),
        ("CONVENTIONS.md", "."),
    ],
    # pymysql 是纯 Python，正常会被自动收集；显式列出以防它内部的按需 import 被漏掉（2026-09-05 共库）
    hiddenimports=["pymysql", "pymysql.cursors", "pymysql.constants.CLIENT"],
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
