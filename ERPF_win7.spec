# -*- mode: python ; coding: utf-8 -*-
r"""Win7 版打包配置（2026-09-09 用户：「做一个 win7 能用的版本发布网上，win10 版本不变」）。

与 ERPF.spec 的差别只有三处（外加 2026-10-04 瘦身那段的 Qt5 / Python 3.8 清单），
别的一律照抄——两个版本出的是**同一份源码**：
1. `pathex` 加上 `packaging/win7`，让 `import PySide6` 落到那个转发给 PySide2 的垫片上
   （为什么用垫片而不分叉代码库，见 packaging/win7/PySide6/__init__.py 的文件头）；
2. 收集 PySide2 而不是 PySide6；
3. 产物目录叫 ERPF-win7，免得和 Win10 版的 dist/ERPF 互相覆盖。
另外只有这一份带 LibreDWG 读图通道（Win7 上装不了官网的 ODA 转换器）。

**ERPF.spec 加了一步，这一份同一笔跟上。** 2026-11-08 起这一份停过一阵（当时拍板「Win7 包不再更新」），随包的 7-Zip、
打包时剥说明文字、应用图标三样都落下了；2026-12-02 用户改回（「我们之后还是要根据win7进行更新的」——有只装着 Win7
电脑的厂），这三样在那一天补齐，`tools/verify_dist.py` 对两个变体查的也是同一套。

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

import fnmatch as _fnmatch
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
    "variant": "win7",
}, ensure_ascii=False, indent=2), encoding="utf-8")

# ---------------------------------------------------------------- 安装包瘦身（2026-10-04）
# 与 ERPF.spec 同一套做法与理由（那边逐条写着）；这里只写 Win7 / PySide2 / Qt5 不一样的地方。
# **这一半没在 Win7 上打过包、没跑过三关**：每一条都是对着 0.12.0 的 dist/ERPF-win7 清单与 PE 导入表
# 静态推的，下次跑 tools/build_win7.ps1 时，构建会按下面的断言当场报出哪条对不上。
# **别排 html、lxml、lxml.etree，也别排 cffi**（cffi / _cffi_backend 要原样留在 Win7 包里；
# 只排它那个编译扩展才用的 distutils 垫片）。
_EXCLUDES = [
    "tkinter",
    "setuptools", "_distutils_hack", "pkg_resources", "distutils", "tomli",
    "pydantic.mypy", "pydantic.v1.mypy",
    # Win7 这边 setuptools 是从这里进来的：cffi 编译扩展才用的 distutils 垫片，运行时从不 import；
    # 它带进 setuptools 56 + pkg_resources 和**两个**每次启动都跑的运行时 hook（合计约 0.13 秒）
    "cffi._shimmed_dist_utils",
    "httpx._main", "pygments",
    "_pytest", "pytest", "pluggy", "iniconfig",
    # Qt 网络的 Python 绑定（QtNetwork.pyd）：PySide2/__init__ 只在 PySide2\openssl 目录存在时才试着
    # import 它（try 包着），包里没有那个目录。**Qt5Network.dll 留着**：pyside2.abi3.dll → Qt5Qml.dll
    # → Qt5Network.dll 是链接期依赖（下面有断言）
    "PySide2.QtNetwork",
    # Pillow 10.4 没有 AVIF，排了也无妨；Tk 桥用不上
    "PIL._avif", "PIL._imagingtk", "PIL.ImageTk",
    "lxml.objectify", "lxml.html", "lxml.isoschematron",
]

# ---------------------------------------------------------------- LibreDWG 读图通道（2026-10-22）
# Win7 上装不了官网的 ODA 转换器（只发 Qt6 版），旧版又下不到——随包带 GNU LibreDWG 的 dwg2dxf 当只读通道
# （为什么、实测对照见 bll/dwg/libredwg.py 文件头）。二进制与源码包不进 git，构建前由 tools/fetch_libredwg.py
# 按钉死的 sha256 取回（tools/build_win7.ps1 自动跑）；这里再核一遍，缺一样、哪一份哈希不对都不许打包。
# 写在 datas 里，但 PyInstaller 认出是 PE 会自己挪进 binaries、再做依赖分析，把 dwg2dxf.exe 要的两个 DLL
# 又往包根收一份（2026-10-22 第一次打包实见 _internal/libredwg-0.dll 31MB）——Analysis 之后删掉，见 `_LRD_ROOT_DUPES`。
import importlib.util as _ilu

_spec_fl = _ilu.spec_from_file_location("_fetch_libredwg", str(_ROOT / "tools" / "fetch_libredwg.py"))
_fetch_libredwg = _ilu.module_from_spec(_spec_fl)
_spec_fl.loader.exec_module(_fetch_libredwg)
_LIBREDWG = _ROOT / "packaging" / "win7" / "libredwg"
_lrd_problems = _fetch_libredwg.check(_LIBREDWG)
if _lrd_problems:
    raise SystemExit("[ERPF_win7.spec] LibreDWG 读图通道不齐：" + "；".join(_lrd_problems)
                     + "。先跑 python tools/fetch_libredwg.py（build_win7.ps1 会自动跑）。")
_LIBREDWG_DATAS = [(str(_LIBREDWG / _n), "toolchain/libredwg")
                   for _n in (*_fetch_libredwg.MEMBERS, *_fetch_libredwg.COMMITTED)]
_LIBREDWG_DATAS += [(str(_LIBREDWG / "source" / _s["name"]), "toolchain/libredwg/source")
                    for _s in _fetch_libredwg.SOURCES]

# ---- 随包带的 7-Zip（Win10 那份 2026-11-18 加的，这一份 2026-12-02 跟上）----
# 解 rar / 7z 交给它（为什么、怎么调见 bll/archive.py 文件头；Win7 上没有 System32\tar.exe 这条退路，不带它
# 客户发来的 rar 就只能说「这台电脑上没有能解 rar 的程序」）。做法与 ERPF.spec 同一处一样：构建前由
# tools/fetch_7zip.py 按钉死的 sha256 取回（build_win7.ps1 自动跑），这里再核一遍，缺一样、哪一份哈希不对都不许打包。
# 26.06 的 7z.exe / 7z.dll 只导入 kernel32 / msvcrt / user32 / advapi32 / oleaut32（子系统版本 5.2），Win7 上起得来；
# 换版本之后还起不起得来由 tools/verify_dist.py 的 DLL 闭包那一项对着 Win7 SP1 的清单查。
_spec_7z = _ilu.spec_from_file_location("_fetch_7zip", str(_ROOT / "tools" / "fetch_7zip.py"))
_fetch_7zip = _ilu.module_from_spec(_spec_7z)
_spec_7z.loader.exec_module(_fetch_7zip)
_SEVENZIP = _ROOT / "packaging" / "7zip"
_7z_problems = _fetch_7zip.check(_SEVENZIP)
if _7z_problems:
    raise SystemExit("[ERPF_win7.spec] 随包的 7-Zip 不齐：" + "；".join(_7z_problems)
                     + "。先跑 python tools/fetch_7zip.py（build_win7.ps1 会自动跑）。")
_SEVENZIP_DATAS = [(str(_SEVENZIP / _n), "toolchain/7zip")
                   for _n in (*_fetch_7zip.MEMBERS, *_fetch_7zip.COMMITTED)]
_SEVENZIP_DATAS += [(str(_SEVENZIP / "source" / _s["name"]), "toolchain/7zip/source")
                    for _s in _fetch_7zip.SOURCES]

a = Analysis(
    ["main.py"],
    # 让 `import PySide6` 落到转发给 PySide2 的垫片上
    pathex=[str(_ROOT / "packaging" / "win7")],
    binaries=[],
    datas=_LIBREDWG_DATAS + _SEVENZIP_DATAS + [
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
                   "PySide2.QtCore", "PySide2.QtGui", "PySide2.QtWidgets",
                   # 按字符串挑的文书渲染器，理由见 ERPF.spec 同一处（2026-10-04 F1-5）
                   "bll.exports_contract_xls", "bll.exports_order_xls", "bll.exports_statement_xls",
                   "bll.exports_big_contract"],
    # 空 hook 盖掉内置的 PySide6 hook，否则 PyInstaller 会以为要收两套 Qt 而中止
    hookspath=[str(_ROOT / "packaging" / "win7" / "hooks")],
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

# PyInstaller 除了分析期 hook，还会按收集到的模块注入**运行时** hook。
# `hookspath` 盖不住运行时 hook，于是打出来的包一启动就抛：
#   RuntimeError: Cannot execute run-time hook for 'PySide6' because run-time hook
#   for 'PySide2' has been run before ...
# 这里把 PySide6 那个运行时 hook 摘掉——包里根本没有 Qt6，该跑的是 PySide2 那个。
_before = len(a.scripts)
a.scripts = [_s for _s in a.scripts if "pyi_rth_pyside6" not in str(_s[0]).lower()]
print(f"[ERPF_win7.spec] 摘掉 PySide6 运行时 hook：{_before} -> {len(a.scripts)} 个启动脚本")

# ---- 瘦身第二层：按包内路径删（2026-10-04，未在 Win7 上验证，见上面 _EXCLUDES 那段） ----
# 每组：(说明, 是否必须删到, [模式…])，口径同 ERPF.spec。
_SLIM_BINARIES = [
    ("OpenCV 视频插件", True, ["cv2/opencv_videoio_ffmpeg*.dll"]),
    # GL / ANGLE 整套：qwindows 只在有人建 OpenGL 上下文时才动态加载它们，应用从不建
    ("OpenGL / ANGLE", True, ["pyside2/opengl32sw.dll", "pyside2/d3dcompiler_47.dll",
                              "pyside2/libegl.dll", "pyside2/libglesv2.dll"]),
    # 虚拟键盘 → Quick 这一串。**Qt5Qml.dll 不在里面**：pyside2.abi3.dll 链接它
    ("虚拟键盘与 Quick", True, ["pyside2/plugins/platforminputcontexts/*", "pyside2/qt5virtualkeyboard.dll",
                              "pyside2/qt5quick.dll", "pyside2/qt5qmlmodels.dll"]),
    # Qt5Pdf 只被「把 PDF 当图片读」的插件引用；垫片故意不提供 QtPdf，Win7 版的 PDF 预览走降级那条路
    ("Qt5Pdf", True, ["pyside2/qt5pdf.dll", "pyside2/plugins/imageformats/qpdf.dll"]),
    # 浏览器里远程显示的平台插件与它的 WebSockets
    ("WebGL 平台插件", True, ["pyside2/plugins/platforms/qwebgl.dll", "pyside2/qt5websockets.dll"]),
    # Linux 桌面门户主题与它的 DBus
    ("DBus 与门户主题", True, ["pyside2/qt5dbus.dll", "pyside2/plugins/platformthemes/*"]),
    ("SVG", True, ["pyside2/qt5svg.dll", "pyside2/plugins/iconengines/*",
                   "pyside2/plugins/imageformats/qsvg.dll"]),
    ("用不上的图片格式插件", True, ["pyside2/plugins/imageformats/qicns.dll",
                               "pyside2/plugins/imageformats/qtga.dll",
                               "pyside2/plugins/imageformats/qwbmp.dll"]),
    ("备用平台插件", True, ["pyside2/plugins/platforms/qdirect2d.dll", "pyside2/plugins/platforms/qminimal.dll"]),
    ("TUIO 触摸插件", True, ["pyside2/plugins/generic/*"]),
    # 样式插件 qwindowsvistastyle **留着**：Win10 那边删了（加载了就被 Fusion 换掉），
    # 这边要等在 Win7 上看过一眼界面再说
    # 以下「本来可能就没有」：
    # bearer 是 QtNetwork 的插件，绑定排除后正常不会再被收进来
    ("QtNetwork 的 bearer 插件", False, ["pyside2/plugins/bearer/*"]),
    # Python 3.8 自己的 OpenSSL 叫 libssl-1_1 / libcrypto-1_1，不受影响
    ("PATH 上捡来的 Git OpenSSL", False, ["libssl-3-x64.dll", "libcrypto-3-x64.dll"]),
    # **UCRT 转发库（api-ms-win-*、ucrtbase）这边一个都不删**：没装 KB2999226 的 Win7 靠它们
]
_SLIM_DATAS = [
    ("Qt 翻译", True, ["pyside2/translations/*"]),
]
_MUST_KEEP = [
    "pyside2/qt5qml.dll", "pyside2/qt5network.dll",   # pyside2.abi3 → Qt5Qml → Qt5Network
    "pyside2/plugins/platforms/qwindows.dll", "pyside2/plugins/platforms/qoffscreen.dll",
    "pyside2/plugins/imageformats/qjpeg.dll", "pyside2/plugins/imageformats/qgif.dll",
    "pyside2/plugins/imageformats/qico.dll", "pyside2/plugins/imageformats/qwebp.dll",
    "pyside2/plugins/imageformats/qtiff.dll",
    "pyside2/plugins/styles/qwindowsvistastyle.dll",
    "cv2/cv2.pyd",
    "libssl-1_1.dll", "libcrypto-1_1.dll",
    # 打印（2026-12-07「返利明细」那张表）：Qt5 的 Windows 打印后端是单独一个插件，少了它打印窗里一台打印机都列不出
    "pyside2/qt5printsupport.dll", "pyside2/plugins/printsupport/windowsprintersupport.dll",
]
# UCRT 单独一张：python38.dll / Qt5Core / pyside2.abi3 导入的 api-ms-win-crt-* 转发库加 ucrtbase。
# 没装 KB2999226 的 Win7 缺了它们就起不来。它们不在 Python 3.8 安装目录里，是 PyInstaller
# 从 PATH 上捡的（Windows Kits\10\Redist\ucrt 或 Windows Performance Toolkit）——缺了多半是
# 打包那个 shell 的 PATH 不对，不是瘦身删多了，所以报错另说一句（2026-10-04 复核）。
_MUST_KEEP_UCRT = [
    "ucrtbase.dll",
    "api-ms-win-crt-conio-l1-1-0.dll", "api-ms-win-crt-convert-l1-1-0.dll",
    "api-ms-win-crt-environment-l1-1-0.dll", "api-ms-win-crt-filesystem-l1-1-0.dll",
    "api-ms-win-crt-heap-l1-1-0.dll", "api-ms-win-crt-locale-l1-1-0.dll",
    "api-ms-win-crt-math-l1-1-0.dll", "api-ms-win-crt-process-l1-1-0.dll",
    "api-ms-win-crt-runtime-l1-1-0.dll", "api-ms-win-crt-stdio-l1-1-0.dll",
    "api-ms-win-crt-string-l1-1-0.dll", "api-ms-win-crt-time-l1-1-0.dll",
    "api-ms-win-crt-utility-l1-1-0.dll",
]


def _check_ucrt(left) -> None:
    """包里缺 Win7 要的 UCRT 就让构建失败，并说清是从哪儿来的。"""
    missing = [p for p in _MUST_KEEP_UCRT if p not in left]
    if missing:
        raise SystemExit(f"[ERPF_win7.spec] 包里缺 Win7 要的 UCRT：{missing}。这些不是瘦身删掉的："
                         f"PyInstaller 从 PATH 上收它们（Windows Kits\\10\\Redist\\ucrt 或 "
                         f"Windows Performance Toolkit 目录），这次打包的 PATH 里没有那个目录。"
                         f"没装 KB2999226 的 Win7 缺了它们打不开，别删掉这道检查。")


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
        print(f"[ERPF_win7.spec] 瘦身 {label}：{why} 删掉 {n} 条")
        if must:
            missed += [p for p in pats if not hits.get(p)]
    if missed:
        raise SystemExit(f"[ERPF_win7.spec] 瘦身过滤器有 {len(missed)} 条模式一条都没删到（{label}）："
                         f"{missed}。多半是 PyInstaller / Qt 升级后文件改了名或换了位置，"
                         f"先查清再改模式，别删掉这道检查。")
    return kept


# LibreDWG 那两个 DLL 在包根上多出来的一份（见文件前面「LibreDWG 读图通道」那段）：dwg2dxf.exe 按自己所在的目录
# 找 DLL，包根那份没人用。删掉；toolchain/libredwg/ 下那三个程序文件一个都不许少
_LRD_ROOT_DUPES = {"libredwg-0.dll", "libiconv-2.dll"}
_n_lrd = len(a.binaries)
a.binaries = [_b for _b in a.binaries if _slim_norm(_b[0]) not in _LRD_ROOT_DUPES]
print(f"[ERPF_win7.spec] 删掉包根上多收的 LibreDWG DLL：{_n_lrd - len(a.binaries)} 个")
_lrd_kept = {_slim_norm(_e[0]) for _e in list(a.binaries) + list(a.datas)}
_lrd_gone = [f"toolchain/libredwg/{_m}" for _m in _fetch_libredwg.MEMBERS
             if f"toolchain/libredwg/{_m}".lower() not in _lrd_kept]
if _lrd_gone:
    raise SystemExit(f"[ERPF_win7.spec] LibreDWG 读图通道没进包：{_lrd_gone}")
_7z_gone = [f"toolchain/7zip/{_m}" for _m in _fetch_7zip.MEMBERS
            if f"toolchain/7zip/{_m}".lower() not in _lrd_kept]
if _7z_gone:
    raise SystemExit(f"[ERPF_win7.spec] 随包的 7-Zip 没进包：{_7z_gone}")

_n_bin, _n_dat = len(a.binaries), len(a.datas)
a.binaries = _slim(a.binaries, _SLIM_BINARIES, "binaries")
a.datas = _slim(a.datas, _SLIM_DATAS, "datas")
print(f"[ERPF_win7.spec] 瘦身：binaries {_n_bin} -> {len(a.binaries)}，datas {_n_dat} -> {len(a.datas)}")

_left = {_slim_norm(_e[0]) for _e in a.binaries}
_gone = [_p for _p in _MUST_KEEP if _p not in _left]
if _gone:
    raise SystemExit(f"[ERPF_win7.spec] 瘦身删多了，这些必须留在包里：{_gone}")
_check_ucrt(_left)
_rth = [str(_s[0]) for _s in a.scripts if str(_s[0]).lower() in ("pyi_rth_setuptools", "pyi_rth_pkgres")]
if _rth:
    raise SystemExit(f"[ERPF_win7.spec] setuptools / pkg_resources 的运行时 hook 又被带进来了：{_rth}")

# ---- 剥掉我们自己代码里的说明文字（Win10 那份 2026-11-08 加的，这一份 2026-12-02 跟上）----
# 做法与理由见 tools/strip_docstrings.py 文件头与 ERPF.spec 同一处：只剥 bll / activity / ui / schemas 与入口 main.py，
# 行号不变、断言不动、第三方库不碰。漏没漏由 tools/verify_dist.py 的「说明文字」那一项对着打出来的 exe 查。
from PyInstaller.config import CONF as _CONF

_sd_spec = _ilu.spec_from_file_location("_erpf_strip_docstrings", str(_ROOT / "tools" / "strip_docstrings.py"))
_sd = _ilu.module_from_spec(_sd_spec)
_sd_spec.loader.exec_module(_sd)
# Analysis 沿用了上一次的结果时 CONF 里没有这一份缓存：setdefault 一份，PYZ 照样先用这里剥过的
_n_mod, _n_bytes = _sd.strip_code_cache(_CONF["code_cache"].setdefault(id(a.pure), {}), a.pure)
if _n_mod < 100:
    raise SystemExit(f"[ERPF_win7.spec] 只剥到 {_n_mod} 个模块的说明文字，bll / activity / ui 没收进来？")
_main_hit = 0
_scripts = []
for _s_name, _s_path, _s_type in a.scripts:
    if _s_name == "main" and str(_s_path).lower().endswith("main.py"):
        _s_path = str(_sd.strip_script(_s_path, _Path(_CONF["workpath"]) / "stripped"))
        _main_hit += 1
    _scripts.append((_s_name, _s_path, _s_type))
if _main_hit != 1:
    raise SystemExit(f"[ERPF_win7.spec] 入口脚本 main.py 在 a.scripts 里认到 {_main_hit} 处，没法剥它的说明文字")
a.scripts = _scripts
print(f"[ERPF_win7.spec] 说明文字：剥了 {_n_mod} 个模块与 main.py，共 {_n_bytes // 1024} KB")

pyz = PYZ(a.pure)

# 应用图标（Win10 那份 2026-11-23 加的，这一份 2026-12-02 跟上）：少了它不许打包，理由见 ERPF.spec 同一处
_APP_ICON = _ROOT / "ui" / "assets" / "app_icon.ico"
if not _APP_ICON.is_file():
    raise SystemExit(f"[ERPF_win7.spec] 找不到应用图标 {_APP_ICON}：先跑 tools/make_app_icon.py")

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
    name="ERPF-win7",
)
