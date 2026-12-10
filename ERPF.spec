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

import fnmatch as _fnmatch
import json as _json
import re as _re
import subprocess as _subprocess
import sys as _sys
from datetime import datetime as _datetime
from pathlib import Path as _Path

_ROOT = _Path(SPECPATH).resolve()


def _git_state() -> tuple[str, bool, str]:
    """(短哈希, 树是否干净, 脏文件清单)。任何异常都算「不干净」，绝不 fail-open。"""
    def run(*args: str) -> str:
        # core.quotepath=false：不加的话中文文件名会被 git 转义成 \350\243... 的八进制串，
        # 警告里列出来人看不懂是哪个文件（铁律 6，2026-09-08 实际打出来才发现）
        # --no-optional-locks：别的会话正在提交时，`git status` 不去抢 .git/index.lock（2026-10-04 F4-13）
        out = _subprocess.run(["git", "--no-optional-locks", "-c", "core.quotepath=false", *args],
                              cwd=str(_ROOT),
                              capture_output=True, text=True, encoding="utf-8",
                              timeout=30, check=True)
        return out.stdout.strip()

    try:
        _dirty_now = run("status", "--porcelain")          # 只查一次：两次之间树还可能变
        return run("rev-parse", "--short", "HEAD"), not _dirty_now, _dirty_now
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
    # 2026-10-11 应用内自动更新：客户端按它取自己那一种包的清单（bll/update/variant.py）；发版脚本核它与要发的变体一致
    "variant": "win10",
}, ensure_ascii=False, indent=2), encoding="utf-8")

# ---------------------------------------------------------------- 安装包瘦身（2026-10-04）
# 用户「现在重点关注桌面端应用瘦身问题」。只发应用真会加载的东西；逐项的证据（谁 import 谁、
# PE 导入表、真窗口与离屏都试过删掉后照常跑）在 CLAUDE.md「卡顿与瘦身」。分两层：
#   1. 这里的 excludes：Python 层面不收的模块；
#   2. Analysis 之后的 _SLIM_*：按包内路径删掉的 DLL / 插件 / 数据，**每一条模式都要真删到东西**，
#      删不到就当场让构建失败——PyInstaller 或 Qt 一升级、文件改了名，过滤器会静默失效、
#      包悄悄胖回去，没人会发现。
# **别排 html、lxml、lxml.etree**：标准库 html 界面上在用（brain/plain_text、visit_list、excel/session），
# docx / openpyxl / xlrd 都靠 lxml.etree。测试盯着。
_EXCLUDES = [
    "tkinter",
    # 开发 / 测试包。构建用的是开发 venv（装着 pytest、Pygments、setuptools）：
    # setuptools 是 pydantic 的 hook 带进来的（pydantic.mypy → tomli → PyInstaller 把 tomli 映射到
    # setuptools._vendor.tomli），连带一个运行时 hook pyi_rth_setuptools——**每次启动**先 import
    # setuptools 再装 distutils 垫片，约 0.1 秒、+239 个模块，源码跑时看不见这笔账。
    "setuptools", "_distutils_hack", "pkg_resources", "distutils", "tomli",
    "pydantic.mypy", "pydantic.v1.mypy",
    # httpx 的命令行入口：第一句 import click（没装），运行时从来导不进来（httpx/__init__ 用 try 包着）；
    # 它把 pytest 带来的 pygments（340 个模块）一起拖进了包
    "httpx._main", "pygments",
    "_pytest", "pytest", "pluggy", "iniconfig",
    # Qt 网络的 Python 绑定：应用一处不用。**Qt6Network.dll 本身留着——Qt6Pdf.dll 链接它**（下面有断言）。
    # 不收这个绑定，QtNetwork 的 hook 也就不收 tls / networkinformation 插件、不再去 PATH 上找 OpenSSL
    # （包里那对 Git for Windows 的 libssl-3-x64 / libcrypto-3-x64 就是这么进来的，换个 shell 打就没有）
    "PySide6.QtNetwork",
    # Pillow 的 AVIF 编解码（7.9MB；判档 sniff.py 本来就不认 AVIF，插件缺了自己降级为不支持）与 Tk 桥
    "PIL._avif", "PIL._imagingtk", "PIL.ImageTk",
    # lxml 的 hook 收全部子模块；python-docx / openpyxl / xlrd / fontTools 只用 lxml.etree
    "lxml.objectify", "lxml.html", "lxml.isoschematron",
]

# ---- 随包带的 7-Zip（2026-11-18 用户：「.rar需要能解，安装包可以带」）----
# 解 rar / 7z 交给它（为什么、怎么调见 bll/archive.py 文件头）。二进制与源码包不进 git，构建前由 tools/fetch_7zip.py
# 按钉死的 sha256 取回（build_installer.bat 自动跑）；这里再核一遍，缺一样、哪一份哈希不对都不许打包。
# LGPL 要的 License.txt 与对应源码一起进包（同 Win7 那份 LibreDWG 的做法）。
import importlib.util as _ilu

_spec_7z = _ilu.spec_from_file_location("_fetch_7zip", str(_ROOT / "tools" / "fetch_7zip.py"))
_fetch_7zip = _ilu.module_from_spec(_spec_7z)
_spec_7z.loader.exec_module(_fetch_7zip)
_SEVENZIP = _ROOT / "packaging" / "7zip"
_7z_problems = _fetch_7zip.check(_SEVENZIP)
if _7z_problems:
    raise SystemExit("[ERPF.spec] 随包的 7-Zip 不齐：" + "；".join(_7z_problems)
                     + "。先跑 python tools/fetch_7zip.py（build_installer.bat 会自动跑）。")
_SEVENZIP_DATAS = [(str(_SEVENZIP / _n), "toolchain/7zip")
                   for _n in (*_fetch_7zip.MEMBERS, *_fetch_7zip.COMMITTED)]
_SEVENZIP_DATAS += [(str(_SEVENZIP / "source" / _s["name"]), "toolchain/7zip/source")
                    for _s in _fetch_7zip.SOURCES]

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=_SEVENZIP_DATAS + [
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
    hiddenimports=["pymysql", "pymysql.cursors", "pymysql.constants.CLIENT",
                   # 整理页出整份文书按字符串挑渲染器（bll/formats/any_export.py 的 _SHEET_RENDERERS，
                   # importlib.import_module），PyInstaller 看不见。对账单那份原先只是碰巧被
                   # form_check 在 try 里 import 了一下才进包——那一句一删，打出来的包就出不了对账单，
                   # 而源码跑与测试全绿（2026-10-04 F1-5）。tests/test_packaging.py 盯着这张表与这里对得上。
                   "bll.exports_contract_xls", "bll.exports_order_xls", "bll.exports_statement_xls",
                   "bll.exports_big_contract"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=_EXCLUDES,
    noarchive=False,
)
# __pycache__ 一律不进包（2026-09-09 审出来的）：`datas` 里 ui/styles 与 ui/assets 是
# **整目录**收，而仓库里只要有人拿别的解释器跑过一次（做 Win7 版时用 Python 3.8 在仓库
# 根跑过自检），就会留下 `__pycache__/*.cpython-38.pyc`，跟着进 Win10 安装包。
# 打包读的是工作树不是 commit，.gitignore 挡不住它——只能在这里滤。
a.datas = [_d for _d in a.datas if "__pycache__" not in str(_d[0]).replace("\\", "/")]

# ---- 瘦身第二层：按包内路径删（2026-10-04）。模式写正斜杠小写，比对前先把 TOC 名归一 ----
# 每组：(说明, 是否必须删到, [模式…])。「必须删到」的组里**每一条**模式都得至少删掉一条，否则构建失败；
# 不必须的那几组是「换台机器 / 换个 shell 打就可能本来没有」的东西，删到几条照实打印。
_SLIM_BINARIES = [
    # OpenCV 的视频插件：只有 VideoCapture / VideoWriter 才加载，应用从不用；自动描线（cv2.pyd）留着
    # （用户 2026-10-04 拍板：先只砍这个插件，功能不动）
    ("OpenCV 视频插件", True, ["cv2/opencv_videoio_ffmpeg*.dll"]),
    # 软件 OpenGL：纯 Widgets 应用从不建 GL 上下文
    ("软件 OpenGL", True, ["pyside6/opengl32sw.dll"]),
    # 虚拟键盘输入法插件 → Qt6VirtualKeyboard → Quick / QML 这一串（PE 导入表：别的都不引用它们）。
    # 中文输入法走的是 qwindows 平台插件，不靠这个
    ("虚拟键盘与 Quick/QML", True, [
        "pyside6/plugins/platforminputcontexts/*", "pyside6/qt6virtualkeyboard.dll",
        "pyside6/qt6quick.dll", "pyside6/qt6qml.dll", "pyside6/qt6qmlmodels.dll",
        "pyside6/qt6qmlmeta.dll", "pyside6/qt6qmlworkerscript.dll", "pyside6/qt6opengl.dll"]),
    # SVG：全应用没有 SVG（ui/widgets/line_icons.py 写着不用 QtSvg）
    ("SVG", True, ["pyside6/plugins/iconengines/*", "pyside6/plugins/imageformats/qsvg.dll",
                   "pyside6/qt6svg.dll"]),
    # 没人打开的图片格式（mac 图标 / tga / wbmp）与「把 PDF 当图片读」的插件；
    # 预览与判档要的 jpeg / png / gif / ico / webp / tiff 都留着（下面有断言）
    ("用不上的图片格式插件", True, [
        "pyside6/plugins/imageformats/qicns.dll", "pyside6/plugins/imageformats/qtga.dll",
        "pyside6/plugins/imageformats/qwbmp.dll", "pyside6/plugins/imageformats/qpdf.dll"]),
    # 备用平台插件；qwindows（真窗口、中文输入法）与 qoffscreen（--selftest / --shots）留着
    ("备用平台插件", True, ["pyside6/plugins/platforms/qdirect2d.dll",
                         "pyside6/plugins/platforms/qminimal.dll"]),
    # TUIO 触摸（走 UDP）
    ("TUIO 触摸插件", True, ["pyside6/plugins/generic/*"]),
    # 样式插件：QApplication 构造时会加载它、建一个 windows11 样式，紧接着 main.py 的
    # app.setStyle("Fusion") 就把它换掉——**加载了就扔**。删掉后 Qt 退回内置样式再被 Fusion 换掉，
    # 界面一样。**这一条只在 main.py 一直 setStyle("Fusion") 时成立**（测试盯着那一行）。
    ("样式插件", True, ["pyside6/plugins/styles/*"]),
    # 以下几组「本来可能就没有」：
    # QtNetwork 的插件——绑定已排除，正常不会再被收进来；万一哪个 hook 又带进来，在这儿兜住
    ("QtNetwork 插件", False, ["pyside6/plugins/tls/*", "pyside6/plugins/networkinformation/*"]),
    # Git for Windows 的 OpenSSL：只有从 Git Bash 打包时才会从 PATH 上捡到。
    # Python 自己的 libssl-3.dll / libcrypto-3.dll 名字不同，不受影响（_ssl / _hashlib 要用，下面有断言）
    ("PATH 上捡来的 Git OpenSSL", False, ["libssl-3-x64.dll", "libcrypto-3-x64.dll"]),
    # UCRT 转发库：从 Windows Performance Toolkit 的 PATH 上捡来的；Win10 起系统自带 UCRT，一个都用不上。
    # **只在 Win10 这份 spec 删**——Win7 那份要留（老 Win7 没装 KB2999226 就靠它们）
    ("PATH 上捡来的 UCRT 转发库", False, ["api-ms-win-*.dll", "ucrtbase.dll"]),
]
_SLIM_DATAS = [
    # Qt 翻译：全应用没有 QTranslator
    ("Qt 翻译", True, ["pyside6/translations/*"]),
]
# 删完必须还在的：删多了比删少了糟（包装出来能装能开，点到某处才炸）
_MUST_KEEP = [
    "pyside6/qt6network.dll",                       # Qt6Pdf.dll 链接它
    # Qt6Pdf.dll 仍要留：「把 PDF 当图片读」的图片格式插件链接它。QtPdf / QtPdfWidgets 的 Python 绑定与
    # Qt6PdfWidgets.dll 2026-10-12 随预览换成 pdfium（ui/widgets/doc_viewer.py）退役，应用一处不 import，不再进包
    "pyside6/qt6pdf.dll",
    "pyside6/plugins/platforms/qwindows.dll", "pyside6/plugins/platforms/qoffscreen.dll",
    "pyside6/plugins/imageformats/qjpeg.dll", "pyside6/plugins/imageformats/qgif.dll",
    "pyside6/plugins/imageformats/qico.dll", "pyside6/plugins/imageformats/qwebp.dll",
    "pyside6/plugins/imageformats/qtiff.dll",
    "cv2/cv2.pyd",                                  # 自动描线（用户拍板留着）
    "libssl-3.dll", "libcrypto-3.dll",              # Python 自己的 OpenSSL
    # 打印（2026-12-07「返利明细」那张表）：Qt6 的 Windows 打印后端就在这个库里（没有 printsupport 插件目录）
    "pyside6/qt6printsupport.dll",
]


def _slim_norm(name) -> str:
    return str(name).replace("\\", "/").lower()


def _slim(entries, groups, label):
    """按组删条目，返回留下的；必须删到的模式一条没删到就让构建失败。"""
    hits = {}
    kept = []
    for entry in entries:
        name = _slim_norm(entry[0])
        pat = next((p for _why, _must, pats in groups for p in pats if _fnmatch.fnmatchcase(name, p)), None)
        if pat is None:
            kept.append(entry)
        else:
            hits[pat] = hits.get(pat, 0) + 1
    missed = []
    for why, must, pats in groups:
        n = sum(hits.get(p, 0) for p in pats)
        print(f"[ERPF.spec] 瘦身 {label}：{why} 删掉 {n} 条")
        if must:
            missed += [p for p in pats if not hits.get(p)]
    if missed:
        raise SystemExit(f"[ERPF.spec] 瘦身过滤器有 {len(missed)} 条模式一条都没删到（{label}）："
                         f"{missed}。多半是 PyInstaller / Qt 升级后文件改了名或换了位置，"
                         f"先查清再改模式，别删掉这道检查。")
    return kept


_n_bin, _n_dat = len(a.binaries), len(a.datas)
a.binaries = _slim(a.binaries, _SLIM_BINARIES, "binaries")
a.datas = _slim(a.datas, _SLIM_DATAS, "datas")
print(f"[ERPF.spec] 瘦身：binaries {_n_bin} -> {len(a.binaries)}，datas {_n_dat} -> {len(a.datas)}")

_left = {_slim_norm(_e[0]) for _e in a.binaries}
_gone = [_p for _p in _MUST_KEEP if _p not in _left]
if _gone:
    raise SystemExit(f"[ERPF.spec] 瘦身删多了，这些必须留在包里：{_gone}")
# 排掉的模块不许以运行时 hook 的形式回来（setuptools 那个每次启动都要跑）
_rth = [str(_s[0]) for _s in a.scripts if str(_s[0]).lower() in ("pyi_rth_setuptools", "pyi_rth_pkgres")]
if _rth:
    raise SystemExit(f"[ERPF.spec] setuptools 的运行时 hook 又被带进来了：{_rth}")
# 包里的 DLL / pyd 只能来自这个 venv 或它底下那份 Python——别的目录（Git、Windows Kits……）都是
# PyInstaller 顺着 PATH 捡来的，换台机器、换个 shell 打出来的包就不一样（2026-10-04 F4-4）
_homes = tuple(_slim_norm(_Path(_p).resolve()).rstrip("/") + "/" for _p in {_sys.prefix, _sys.base_prefix})
# 随包的 7-Zip 是我们自己点名放进来的（datas 里的 PE 会被 PyInstaller 挪进 binaries），来源是 packaging/7zip/
_homes += (_slim_norm(_SEVENZIP.resolve()).rstrip("/") + "/",)
_stray = [str(_e[1]) for _e in a.binaries if not _slim_norm(_Path(_e[1]).resolve()).startswith(_homes)]
if _stray:
    raise SystemExit(f"[ERPF.spec] 有 DLL 不是从 venv / Python 安装目录收的（顺着 PATH 捡来的）：{_stray[:10]}")
_7z_kept = {_slim_norm(_e[0]) for _e in list(a.binaries) + list(a.datas)}
_7z_gone = [f"toolchain/7zip/{_m}" for _m in _fetch_7zip.MEMBERS
            if f"toolchain/7zip/{_m}".lower() not in _7z_kept]
if _7z_gone:
    raise SystemExit(f"[ERPF.spec] 随包的 7-Zip 没进包：{_7z_gone}")

# ---- 剥掉我们自己代码里的说明文字（2026-11-08 安全评估：安装包在免登录下载页上，谁都拆得开）----
# 做法与理由见 tools/strip_docstrings.py 文件头：只剥 bll / activity / ui / schemas 与入口 main.py，
# 行号不变、断言不动、第三方库不碰。漏没漏由 tools/verify_dist.py 的「说明文字」那一项对着打出来的 exe 查。
import importlib.util as _ilu
from PyInstaller.config import CONF as _CONF

_sd_spec = _ilu.spec_from_file_location("_erpf_strip_docstrings", str(_ROOT / "tools" / "strip_docstrings.py"))
_sd = _ilu.module_from_spec(_sd_spec)
_sd_spec.loader.exec_module(_sd)
# Analysis 沿用了上一次的结果时 CONF 里没有这一份缓存：setdefault 一份，PYZ 照样先用这里剥过的
_n_mod, _n_bytes = _sd.strip_code_cache(_CONF["code_cache"].setdefault(id(a.pure), {}), a.pure)
if _n_mod < 100:
    raise SystemExit(f"[ERPF.spec] 只剥到 {_n_mod} 个模块的说明文字，bll / activity / ui 没收进来？")
_main_hit = 0
_scripts = []
for _s_name, _s_path, _s_type in a.scripts:
    if _s_name == "main" and str(_s_path).lower().endswith("main.py"):
        _s_path = str(_sd.strip_script(_s_path, _Path(_CONF["workpath"]) / "stripped"))
        _main_hit += 1
    _scripts.append((_s_name, _s_path, _s_type))
if _main_hit != 1:
    raise SystemExit(f"[ERPF.spec] 入口脚本 main.py 在 a.scripts 里认到 {_main_hit} 处，没法剥它的说明文字")
a.scripts = _scripts
print(f"[ERPF.spec] 说明文字：剥了 {_n_mod} 个模块与 main.py，共 {_n_bytes // 1024} KB")

pyz = PYZ(a.pure)

# 应用图标（2026-11-23）：tools/make_app_icon.py 照公司 logo 里那只眼睛画的。原先 EXE 没写 icon=，exe、快捷方式、任务栏
# 都是 PyInstaller 那条蛇。少了它不许打包（同 _MUST_KEEP 那一族：打出来照样能装能开，只是图标又变回去，没人会去查）
_APP_ICON = _ROOT / "ui" / "assets" / "app_icon.ico"
if not _APP_ICON.is_file():
    raise SystemExit(f"[ERPF.spec] 找不到应用图标 {_APP_ICON}：先跑 tools/make_app_icon.py")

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
    icon=str(_APP_ICON),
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
