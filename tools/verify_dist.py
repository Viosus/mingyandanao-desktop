# -*- coding: utf-8 -*-
"""打完包、出安装包之前的那一道检查：程序包本身能不能发（2026-10-04 卡顿与瘦身第二波 W19）。

用法（仓库根目录里跑；Win7 那份由 tools/build_win7.ps1 在构建树里用 Python 3.8 跑）：
    python tools/verify_dist.py                    # 查 dist/ERPF（Win10）
    python tools/verify_dist.py --variant win7     # 查 dist/ERPF-win7
    python tools/verify_dist.py --dist <目录> --repo <打它的源码树>

查五样，缺一样就不放行：
1. **构建信息**：`_internal/build_info.json` 在、读得出，记的提交就是这棵源码树此刻的 HEAD
   （不是同一个提交，下面拿模板去比就没有意义）。
2. **模板与提示词齐全**（两个变体都查）：源码树 `config/*.example.yaml`、`config/prompt_*.md`、
   `templates/*.docx|*.xlsx` 包里一份不少。原先这条只在 `tests/test_packaging.py` 里、只查 Win10，
   而且对着磁盘上随便哪一份旧 dist 比——每加一份模板全套测试就红一次（0.6.12 / 0.10.0 / 0.11.0
   三次发版记录里都记着这条「红是预期的」），红成了常态，人就学会了不看红。挪到这里，对着刚打的包查。
3. **真配置与密钥**（2026-08-27 那次事故：带 API Key 的 config/llm.yaml 被整目录打进了包）：
   包里 `config/` 下不许有非模板的 yaml，整个包里的文本不许出现 key 的形态。判据**只此一份**，
   `tests/test_packaging.py` 也从这里取，别在别处再写一份。
4. **冻结的程序真能起来**：离屏跑 `ERPF.exe --selftest`，退出码 0 且打出 `selftest ok`。
   `--selftest` 自己会把库、界面配置、导出目录、明言大脑服务器都隔离掉（main._isolate_db_for_selftest，
   2026-09-11 一次自检改了 84 张生产单之后立的）；这里再把 data_root 指到一个临时目录——
   自检照样会往 data_root 里写东西（知识库迁移标记等），发版机上的真数据盘一个字节都不该动。
   临时的 app.yaml 跑完就删，并核对跑完之后包里没有多出任何文件（多出来的会跟着进安装包）。
5. **DLL 闭包**：包里每个 exe / dll / pyd 导入的 DLL 都得找得到。
   - Win10：在包里，或者在本机 System32（API set 由系统解析，不查）。
   - Win7：**不能拿这台 Win11 的 System32 当判据**（那正是 Win7 出事的那一类缺口）。
     `api-ms-win-crt-*` 与 `ucrtbase.dll` 必须打在包里（没装 KB2999226 的 Win7 靠它们）；
     别的 API set 要么在包里、要么在 Win7 SP1 自带的那几个里；普通系统 DLL 对照一张
     Win7 SP1 自带清单（`WIN7_SYSTEM_DLLS`）。延迟导入的缺口只记提醒（用到才加载）。
     Win7 另按**函数名**查一遍（`WIN8_ONLY_FUNCTIONS`）：DLL 在、函数是 Win8 以后才有的，
     静态导入判没过、延迟导入记提醒——光看 DLL 名会放过 cryptography 45 那一类（0.13.0 放行审查出）。
6. **Win7：LibreDWG 读图通道**（2026-10-22）：`_internal/toolchain/libredwg/` 里三个程序文件与两份源码包的
   sha256 对、许可证全文与测试图纸在（判据是 `tools/fetch_libredwg.check` 那一份）。它们在 Win7 上起不起得来，
   上一项 DLL 闭包已经一起扫过。
7. **随包的 7-Zip**（2026-11-18，解 rar / 7z；两个变体都带，Win7 那份 2026-12-02 跟上）：`_internal/toolchain/7zip/` 里 7z.exe、7z.dll、官方 License.txt
   与源码包的 sha256 对、README 在（判据是 `tools/fetch_7zip.check` 那一份）。

查完往包里写一份 `_internal/verify_stamp.json`（结果、提交、build_info 与 ERPF.exe 的 SHA-256）。
`tools/publish_release.py` 的放行审要求这份戳在、结果是通过、而且和眼前这个包对得上
（`stamp_problems`）——**只在 build_installer.bat 里调一次的检查，会被手工 / 并行发版绕过去**，
所以闸门放在发布那一侧。这份戳会随安装包发到客户机器上，所以只写事实，不写路径与用户名。

必须能在 Python 3.8 上跑（Win7 构建机用的就是 3.8）：不用 3.9 以后的写法。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

STAMP_NAME = "verify_stamp.json"
#: 变体 → dist 下的目录名（与 publish_release.VARIANTS 的 dist_name 一致，测试盯着）
VARIANT_DIST = {"win10": "ERPF", "win7": "ERPF-win7"}

#: 真实 key 的形态：百炼 sk-ws-… 或 sk-+32 位十六进制（2026-08-27 事故里抓到的就是这种）
#: 2026-10-11 自动更新：发版签名的私钥（PEM）也算密钥——`.pem` 一起扫，整段「PRIVATE KEY」头就算泄漏
#: 2026-11-08 安全评估：再加阿里云 AccessKey ID 的形态（LTAI 开头），以及配置里口令 / 密钥那几格写了**真值**
#: （模板里这几格只许是 "TODO(plant)" 或空着）——OSS 密钥、数据库口令、签令牌的 cloud_secret 都没有固定形态，
#: 只能按「这一格不是占位」认
KEY_RE = re.compile(r"sk-ws-|sk-[a-f0-9]{32}|-----BEGIN (?:ENCRYPTED |EC |RSA |OPENSSH )?PRIVATE KEY"
                    r"|\bLTAI[0-9A-Za-z]{12,}"
                    r"|^[ \t]*(?:password|cloud_secret|access_key_secret|access_key_id|api_key)[ \t]*:[ \t]*"
                    r"(?![\"']?TODO)(?![\"']{2})[\"']?[^\s\"'#]{6,}", re.M | re.I)
#: 我们自己的包（PYZ 里按模块名第一段认）；与 tools/strip_docstrings.APP_PACKAGES 是同一份名单，测试钉着两份相等
APP_PACKAGES = ("bll", "activity", "ui", "schemas")
#: 扫 key 的文本类型
SCAN_SUFFIXES = (".yaml", ".yml", ".json", ".md", ".txt", ".pem")
#: 自检最多等多久（冷启动约 4 秒，平时 2.5～3.3 秒；给足余量，卡死不会无限等）
SELFTEST_TIMEOUT_S = 600

#: Win7 SP1 自带的系统 DLL（小写）。只收确定在 Win7 SP1 上有的；没把握的（d3d12、shcore、
#: icuuc、combase、api-ms-win-core-path…）一律不收——收错一个，这道检查就在 Win7 最容易出事的
#: 地方给出「放心」。注意 mf / mfplat / mfreadwrite（cv2 导入）在 Win7「N / KN」版上没有，
#: 要装媒体功能包；这里按标准版算。
WIN7_SYSTEM_DLLS = frozenset("""
advapi32.dll authz.dll avrt.dll bcrypt.dll bcryptprimitives.dll cfgmgr32.dll comctl32.dll
comdlg32.dll credui.dll crypt32.dll d2d1.dll d3d10.dll d3d10_1.dll d3d11.dll d3d9.dll dbghelp.dll
dhcpcsvc.dll dnsapi.dll dwmapi.dll dwrite.dll dxgi.dll gdi32.dll glu32.dll hid.dll imagehlp.dll
imm32.dll iphlpapi.dll kernel32.dll kernelbase.dll mf.dll mfplat.dll mfreadwrite.dll mpr.dll
msacm32.dll msimg32.dll msvcrt.dll mswsock.dll ncrypt.dll netapi32.dll normaliz.dll ntdll.dll
ole32.dll oleacc.dll oleaut32.dll opengl32.dll powrprof.dll propsys.dll psapi.dll rpcrt4.dll
secur32.dll setupapi.dll shell32.dll shfolder.dll shlwapi.dll uiautomationcore.dll user32.dll
userenv.dll usp10.dll uxtheme.dll version.dll winhttp.dll wininet.dll winmm.dll winspool.drv
wintrust.dll ws2_32.dll wsock32.dll wtsapi32.dll
""".split())

#: Win7 SP1 的 apisetschema 里有的 API set（小写）。不在这里、也没打在包里的 API set 导入，
#: Win7 上就是「无法定位程序输入点 / 丢失 api-ms-win-…」——python314.dll 要的
#: api-ms-win-core-path-l1-1-0 就是这么来的。
WIN7_API_SETS = frozenset("api-ms-win-" + n + ".dll" for n in """
core-console-l1-1-0 core-datetime-l1-1-0 core-debug-l1-1-0 core-delayload-l1-1-0
core-errorhandling-l1-1-0 core-fibers-l1-1-0 core-file-l1-1-0 core-handle-l1-1-0 core-heap-l1-1-0
core-interlocked-l1-1-0 core-io-l1-1-0 core-libraryloader-l1-1-0 core-localization-l1-1-0
core-localregistry-l1-1-0 core-memory-l1-1-0 core-misc-l1-1-0 core-namedpipe-l1-1-0
core-processenvironment-l1-1-0 core-processthreads-l1-1-0 core-profile-l1-1-0
core-rtlsupport-l1-1-0 core-string-l1-1-0 core-synch-l1-1-0 core-sysinfo-l1-1-0
core-threadpool-l1-1-0 core-ums-l1-1-0 core-util-l1-1-0 core-xstate-l1-1-0
security-base-l1-1-0 security-lsalookup-l1-1-0 security-sddl-l1-1-0 service-core-l1-1-0
service-management-l1-1-0 service-management-l2-1-0 service-winsvc-l1-1-0
""".split())

#: Win8 及以后才有的导出函数（区分大小写）。Win7 那一半**按函数名查，不按 DLL 名查**
#: （2026-10-04 发 0.13.0 前的放行审查出来的）：Win7 构建环境里的 cryptography 45.0.7，它的
#: `_rust.pyd` 静态导入 WaitOnAddress / WakeByAddress*（api-ms-win-core-synch-l1-2-0）与
#: bcryptprimitives!ProcessPrng——bcryptprimitives.dll Win7 SP1 上本来就有、只是没有这个导出，
#: 那份 synch 转发库我们自己打在包里，所以 DLL 闭包照样判「都找得到」，而真 Win7 上 pdfminer
#: 一 import cryptography 就失败，合同 / 任务单 PDF 全读不了（09-11 起每个 Win7 包都这样）。
#: 不收 SetDefaultDllDirectories / AddDllDirectory / RemoveDllDirectory：Win7 装了 KB2533623 就有，
#: Python 3.8 自己就在用。
WIN8_ONLY_FUNCTIONS = frozenset("""
WaitOnAddress WakeByAddressAll WakeByAddressSingle ProcessPrng
GetSystemTimePreciseAsFileTime CreateFile2 CopyFile2
PathCchAppend PathCchAppendEx PathCchCanonicalize PathCchCanonicalizeEx PathCchCombine PathCchCombineEx
PathCchRemoveFileSpec PathCchSkipRoot PathCchStripToRoot PathAllocCanonicalize PathAllocCombine
GetCurrentThreadStackLimits PrefetchVirtualMemory DiscardVirtualMemory OfferVirtualMemory ReclaimVirtualMemory
GetProcessMitigationPolicy SetProcessMitigationPolicy GetFirmwareType
SetThreadDescription GetThreadDescription
InitializeSynchronizationBarrier EnterSynchronizationBarrier DeleteSynchronizationBarrier
RoInitialize RoUninitialize RoGetActivationFactory RoActivateInstance WindowsCreateString WindowsDeleteString
GetPackageFamilyName GetCurrentPackageFullName GetCurrentPackageId
""".split())


# ------------------------------------------------------------------ 小工具

def _internal(dist: Path) -> Path:
    return Path(dist) / "_internal"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _git(repo: Path, *args: str) -> str:
    """只读 git。`--no-optional-locks`：别的会话正在提交时不去抢 .git/index.lock。"""
    out = subprocess.run(["git", "--no-optional-locks", "-c", "core.quotepath=false", *args],
                         cwd=str(repo), capture_output=True, text=True, encoding="utf-8",
                         timeout=30, check=True)
    return out.stdout.strip()


def same_commit(a: str, b: str) -> bool:
    """两个（可能长短不一的）提交哈希是不是同一个。空串一律不算。"""
    a, b = (a or "").strip().lower(), (b or "").strip().lower()
    return bool(a and b) and (a.startswith(b) or b.startswith(a))


def read_build_info(dist: Path) -> dict:
    """读包里的 build_info.json；读不到抛 OSError / ValueError，由调用方说人话。"""
    return json.loads((_internal(dist) / "build_info.json").read_text(encoding="utf-8"))


# ------------------------------------------------------------------ 判据（tests/test_packaging.py 也用这几个）

def real_config_leaks(dist: Path) -> list:
    """包里 config/ 下的真配置（不是 *.example.yaml 的 yaml）。"""
    cfg = _internal(dist) / "config"
    if not cfg.is_dir():
        return []
    return sorted(p.name for p in cfg.iterdir()
                  if p.name.lower().endswith((".yaml", ".yml"))
                  and not p.name.lower().endswith(".example.yaml"))


def key_leaks(dist: Path) -> list:
    """整个包里带 key 形态的文本文件（相对路径，正斜杠）。"""
    out = []
    for path in sorted(Path(dist).rglob("*")):
        if not path.is_file() or path.suffix.lower() not in SCAN_SUFFIXES:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if KEY_RE.search(text):
            out.append(path.relative_to(dist).as_posix())
    return out


def _docstrings_in(code) -> int:
    """一个代码对象（连同嵌在里面的）带着几段非空的说明文字。

    模块与类的说明文字编译成「LOAD_CONST <字符串>」紧跟「STORE_NAME __doc__」；函数的在 Python 3.14 起
    由 `CO_HAS_DOCSTRING` 标着、放在 co_consts[0]。Python 3.10 及以前（Win7 那份用 3.8 打、用 3.8 查，2026-12-02）
    没有这个标志，但 `def` 出来的函数 co_consts[0] 恒是它的说明文字、没有就是 None——lambda 也是 None 打头，
    推导式与类体不保证，所以只认「带 CO_OPTIMIZED、名字不是 <…>」的那一种（类体与模块没有 CO_OPTIMIZED）。
    3.11～3.13 两样都靠不住，只查模块与类。剥过的写成 `""`，不算。"""
    import dis
    import inspect
    import sys
    import types

    n = 0
    flag = getattr(inspect, "CO_HAS_DOCSTRING", 0)
    first = code.co_consts[0] if code.co_consts else None
    if flag:
        if code.co_flags & flag and isinstance(first, str) and first:
            n += 1
    elif (sys.version_info < (3, 11) and code.co_flags & inspect.CO_OPTIMIZED
          and not code.co_name.startswith("<") and isinstance(first, str) and first):
        n += 1
    if "__doc__" in code.co_names:
        prev = None
        for ins in dis.get_instructions(code):
            if (ins.opname == "STORE_NAME" and ins.argval == "__doc__" and prev is not None
                    and isinstance(prev.argval, str) and prev.argval):
                n += 1
            prev = ins
    for const in code.co_consts:
        if isinstance(const, types.CodeType):
            n += _docstrings_in(const)
    return n


def _strings_in(code):
    import types

    for const in code.co_consts:
        if isinstance(const, str):
            yield const
        elif isinstance(const, types.CodeType):
            yield from _strings_in(const)


def code_leaks(dist: Path) -> tuple:
    """拆开 ERPF.exe，查我们自己那几个包与入口 main.py：(带说明文字的模块, 字符串里带 key 形态的模块, 查了几个)。

    2026-11-08 安全评估：安装包在免登录下载页上，PYZ 谁都拆得开。说明文字由 `tools/strip_docstrings.py`
    在打包时剥掉，这里对着打出来的 exe 核一遍——spec 里那一步没生效（PYZ 沿用了旧的、缓存没挂上）只有这里看得见。
    拆不开（不是 PyInstaller 打的、PyInstaller 不在）照原样抛，由调用方说「没法查」。"""
    import marshal

    from PyInstaller.archive.readers import CArchiveReader

    pkg = CArchiveReader(str(Path(dist) / "ERPF.exe"))
    pyz = pkg.open_embedded_archive("PYZ.pyz")
    docs, keys, checked = [], [], 0
    items = [(name, pyz.extract(name)) for name in sorted(pyz.toc) if str(name).split(".")[0] in APP_PACKAGES]
    items.append(("main", marshal.loads(pkg.extract("main"))))
    for name, code in items:
        if code is None or isinstance(code, (bytes, bytearray)):
            continue
        checked += 1
        if _docstrings_in(code):
            docs.append(name)
        if any(KEY_RE.search(s) for s in _strings_in(code)):
            keys.append(name)
    return docs, keys, checked


def expected_packed_files(repo: Path) -> list:
    """源码树上应当进包的模板 / 提示词 / 单据原版：(包内相对路径) 清单。

    与 spec 的 datas 同一口径：config/*.example.yaml、config/prompt_*.md → config/；
    templates/*.docx、templates/*.xlsx → templates/。"""
    repo = Path(repo)
    out = ["config/" + p.name for p in sorted((repo / "config").glob("*.example.yaml"))]
    out += ["config/" + p.name for p in sorted((repo / "config").glob("prompt_*.md"))]
    for pattern in ("*.docx", "*.xlsx"):
        out += ["templates/" + p.name for p in sorted((repo / "templates").glob(pattern))]
    return out


def missing_templates(dist: Path, repo: Path) -> list:
    """源码树上有、包里没有的模板 / 提示词 / 单据原版。"""
    base = _internal(dist)
    return [rel for rel in expected_packed_files(repo) if not (base / rel).is_file()]


# ------------------------------------------------------------------ DLL 闭包

def _pe_import_table(path: Path, pefile) -> tuple:
    """(普通导入的 DLL, 延迟导入的 DLL, 普通导入的 (DLL, 函数), 延迟导入的 (DLL, 函数))。
    DLL 名小写；函数名照原样（按序号导入的没有名字，不收）。"""
    pe = pefile.PE(str(path), fast_load=True)
    try:
        pe.parse_data_directories(directories=[
            pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"],
            pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT"]])
        out = []
        for attr in ("DIRECTORY_ENTRY_IMPORT", "DIRECTORY_ENTRY_DELAY_IMPORT"):
            dlls, funcs = [], []
            for e in getattr(pe, attr, []) or []:
                dll = e.dll.decode("ascii", "replace").lower()
                dlls.append(dll)
                funcs += [(dll, i.name.decode("ascii", "replace")) for i in (e.imports or []) if i.name]
            out.append((dlls, funcs))
    finally:
        pe.close()
    (imps, funcs), (dimps, dfuncs) = out
    return imps, dimps, funcs, dfuncs


def _resolvable(name: str, variant: str, have: set, sysdir: Path) -> bool:
    """这个 DLL 名在目标系统上找不找得到（不管普通还是延迟导入）。"""
    if name in have:
        return True
    is_api_set = name.startswith(("api-ms-win-", "ext-ms-"))
    if variant == "win7":
        if name.startswith("api-ms-win-crt-") or name == "ucrtbase.dll":
            return False                       # Win7 上必须打在包里
        if is_api_set:
            return name in WIN7_API_SETS
        return name in WIN7_SYSTEM_DLLS
    if is_api_set:
        return True                            # Win10 起由系统解析
    return (sysdir / name).exists()


def dll_closure(dist: Path, variant: str) -> tuple:
    """(错误清单, 提醒清单, 查了几个 PE)。错误 = 普通导入找不到；提醒 = 延迟导入找不到。"""
    try:
        import pefile  # PyInstaller 在 Windows 上的依赖，两个构建环境里都有
    except ImportError:
        return (["这个 Python 里没有 pefile，DLL 闭包查不了（装 PyInstaller 的环境里都有它）。"], [], 0)
    dist = Path(dist)
    have = set()
    pes = []
    for dirpath, _dirs, files in os.walk(dist):
        for f in files:
            have.add(f.lower())
            if f.lower().endswith((".dll", ".pyd", ".exe")):
                pes.append(Path(dirpath) / f)
    sysdir = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    missing, delayed, unreadable = {}, {}, []
    newer, newer_delayed = {}, {}           # Win7：导入了 Win8 以后才有的函数（按函数名，见 WIN8_ONLY_FUNCTIONS）
    for path in pes:
        rel = path.relative_to(dist).as_posix()
        try:
            imps, dimps, funcs, dfuncs = _pe_import_table(path, pefile)
        except Exception as exc:  # noqa: BLE001 - 读不了的 PE 照实记下，不当它没问题
            unreadable.append(f"{rel}（{exc.__class__.__name__}）")
            continue
        for name in imps:
            if not _resolvable(name, variant, have, sysdir):
                missing.setdefault(name, []).append(rel)
        for name in dimps:
            if not _resolvable(name, variant, have, sysdir):
                delayed.setdefault(name, []).append(rel)
        if variant == "win7":
            for found, bucket in ((funcs, newer), (dfuncs, newer_delayed)):
                for dll, func in found:
                    if func in WIN8_ONLY_FUNCTIONS:
                        bucket.setdefault(rel, []).append(f"{dll}!{func}")
    where = "Win7 SP1 自带的系统 DLL 与包" if variant == "win7" else "包与本机 System32"
    errors = [f"{name} 在{where}里都找不到，用它的：{'、'.join(users[:4])}"
              + (f" 等 {len(users)} 个" if len(users) > 4 else "")
              for name, users in sorted(missing.items())]
    errors += [f"这个文件读不出导入表：{u}" for u in unreadable]
    if variant == "win7" and "ucrtbase.dll" not in have:
        errors.append("包里没有 ucrtbase.dll：没装 KB2999226 的 Win7 打不开（它是从构建那个 shell 的 PATH 上收的）。")
    errors += [f"{rel} 导入了 Win8 以后才有的函数（{'、'.join(sorted(set(fs)))}）：Win7 上这个文件一加载就失败——"
               "多半是这个包的构建环境里装了新版的第三方库，换成还支持 Win7 的版本"
               for rel, fs in sorted(newer.items())]
    warnings = [f"延迟导入的 {name} 找不到（用到才加载）：{'、'.join(users[:4])}"
                for name, users in sorted(delayed.items())]
    warnings += [f"{rel} 延迟导入了 Win8 以后才有的函数（{'、'.join(sorted(set(fs)))}）：用到那一处才会在 Win7 上出错"
                 for rel, fs in sorted(newer_delayed.items())]
    return errors, warnings, len(pes)


# ------------------------------------------------------------------ 冻结自检

def _tree(dist: Path) -> set:
    return {p.relative_to(dist).as_posix() for p in Path(dist).rglob("*") if p.is_file()}


def manifest_sha256(dist: Path) -> str:
    """包里每个文件的（相对路径, 大小）排好序再取哈希；检查戳自己不算。

    戳只绑 ERPF.exe 与 build_info 的话，检查之后往包里多放一份文件（手工拷进去的真配置、
    自检被中途关掉留下的 app.yaml）照样过闸门，而 ISCC 会把它打进安装包（2026-10-04 复核）。"""
    h = hashlib.sha256()
    for rel in sorted(_tree(dist)):
        if rel == "_internal/" + STAMP_NAME:
            continue
        try:
            size = (Path(dist) / rel).stat().st_size
        except OSError:
            size = -1
        h.update(f"{rel}\t{size}\n".encode("utf-8"))
    return h.hexdigest()


def _tail(raw: bytes, n: int = 12) -> str:
    text = raw.decode("utf-8", "replace") if raw else ""
    if "\ufffd" in text and raw:
        try:
            text = raw.decode("gbk")
        except UnicodeDecodeError:
            pass
    return "\n".join(text.strip().splitlines()[-n:])


def run_frozen_selftest(dist: Path, timeout_s: int = SELFTEST_TIMEOUT_S, platform: str = "offscreen") -> tuple:
    """离屏跑 ERPF.exe --selftest。返回 (通过, 说明, 秒数)。

    `platform="windows"` 换成真窗口平台插件跑同一套自检（隔离照旧，main 里是 setdefault）：
    离屏验不到 qwindows / 样式插件加载得上加载不上，瘦身删插件之后用它看一眼。

    data_root 指到临时目录（临时写一份 app.yaml 进包，跑完删掉）；临时文件也落那里。
    跑完核对包里没有多出文件——多出来的会跟着 ISCC 进安装包。"""
    dist = Path(dist)
    exe = dist / "ERPF.exe"
    if not exe.is_file():
        return False, f"包里没有 {exe.name}", 0.0
    cfg_dir = _internal(dist) / "config"
    app_yaml = cfg_dir / "app.yaml"
    if app_yaml.exists():
        return False, "包里已经有一份 config/app.yaml（真配置），不能拿它跑自检，也不能发", 0.0
    before = _tree(dist)
    box = Path(tempfile.mkdtemp(prefix="erpf-verify-"))
    data = box / "data_root"
    tmp = box / "tmp"
    data.mkdir()
    tmp.mkdir()
    env = dict(os.environ)
    for k in ("PYTHONPATH", "PYTHONHOME", "QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH"):
        env.pop(k, None)
    env.update({"QT_QPA_PLATFORM": platform, "TEMP": str(tmp), "TMP": str(tmp)})
    t0 = time.perf_counter()
    try:
        cfg_dir.mkdir(parents=True, exist_ok=True)
        app_yaml.write_text(f'data_root: "{data.as_posix()}"\ndatabase:\n  engine: sqlite\n',
                            encoding="utf-8")
        try:
            r = subprocess.run([str(exe), "--selftest"], cwd=str(dist), env=env,
                               capture_output=True, timeout=timeout_s)
        except subprocess.TimeoutExpired:
            return False, f"自检 {timeout_s} 秒没跑完（卡住了）", time.perf_counter() - t0
        except OSError as exc:
            return False, f"自检起不来：{exc}", time.perf_counter() - t0
    finally:
        try:
            app_yaml.unlink()
        except OSError:
            pass
        shutil.rmtree(box, ignore_errors=True)
    secs = time.perf_counter() - t0
    extra = sorted(_tree(dist) - before)
    out = (r.stdout or b"").decode("utf-8", "replace")
    if r.returncode != 0 or "selftest ok" not in out:
        return (False, f"自检退出码 {r.returncode}，输出末尾：\n{_tail(r.stdout)}\n{_tail(r.stderr)}".rstrip(),
                secs)
    if extra:
        return False, f"自检跑完包里多出了 {len(extra)} 个文件（会进安装包）：{'、'.join(extra[:10])}", secs
    line = next((x for x in out.splitlines() if "selftest ok" in x), "").strip()
    return True, line, secs


# ------------------------------------------------------------------ 戳

def make_stamp(dist: Path, variant: str, failed: list, checks: dict) -> dict:
    """要写进包里的那份戳。只写事实：没有路径、没有用户名（这份会随安装包发出去）。"""
    dist = Path(dist)
    info_path = _internal(dist) / "build_info.json"
    exe = dist / "ERPF.exe"
    try:
        head = str(read_build_info(dist).get("git_head") or "")
    except (OSError, ValueError):
        head = ""
    incomplete = any(v == "skipped" for v in checks.values())
    return {
        "variant": variant,
        "git_head": head,
        "build_info_sha256": _sha256(info_path) if info_path.is_file() else "",
        "exe_sha256": _sha256(exe) if exe.is_file() else "",
        "manifest_sha256": manifest_sha256(dist),
        "result": "fail" if failed else ("incomplete" if incomplete else "pass"),
        "failed": list(failed),
        "checks": dict(checks),
        "verified_at": datetime.now().isoformat(timespec="seconds"),
    }


def write_stamp(dist: Path, stamp: dict) -> Path:
    path = _internal(dist) / STAMP_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(stamp, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def stamp_problems(dist: Path) -> list:
    """发布那一侧用：这个包的检查戳在不在、通没通过、还是不是眼前这个包。返回中文理由（空 = 放行）。"""
    dist = Path(dist)
    path = _internal(dist) / STAMP_NAME
    if not path.is_file():
        return [f"这个包没有过发布前检查（找不到 {STAMP_NAME}）：先跑 tools/verify_dist.py"
                "（build_installer.bat / build_win7.ps1 会自己跑）。"]
    try:
        stamp = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"发布前检查的记录读不出来（{exc.__class__.__name__}），重新跑一次 tools/verify_dist.py。"]
    reasons = []
    result = str(stamp.get("result") or "")
    if result != "pass":
        failed = "、".join(str(x) for x in (stamp.get("failed") or [])) or "有检查项没跑"
        reasons.append(f"发布前检查没通过（{result or '结果缺失'}：{failed}）。")
    info_path = _internal(dist) / "build_info.json"
    if not info_path.is_file() or stamp.get("build_info_sha256") != _sha256(info_path):
        reasons.append("发布前检查之后这个包又被重新构建过（构建信息对不上），请重新跑 tools/verify_dist.py。")
    exe = dist / "ERPF.exe"
    if not exe.is_file() or stamp.get("exe_sha256") != _sha256(exe):
        reasons.append("发布前检查之后 ERPF.exe 换过了，请重新跑 tools/verify_dist.py。")
    try:
        head = str(read_build_info(dist).get("git_head") or "")
    except (OSError, ValueError):
        head = ""
    if not same_commit(str(stamp.get("git_head") or ""), head):
        reasons.append("发布前检查记的提交与包里的构建信息对不上，请重新跑 tools/verify_dist.py。")
    if stamp.get("manifest_sha256") != manifest_sha256(dist):
        reasons.append("发布前检查之后包里的文件增减或改动过（文件清单对不上），请重新跑 tools/verify_dist.py。")
    # 真配置与 key 形态发布时再扫一遍：整包只要零点几秒，而这正是 2026-08-27 那类事故，
    # 不能只信检查那一刻的结论（2026-10-04 复核）。
    leaked = real_config_leaks(dist)
    if leaked:
        reasons.append(f"包里有真配置：{'、'.join(leaked)}。")
    keys = key_leaks(dist)
    if keys:
        reasons.append(f"包里有带 key 形态的文件：{'、'.join(keys[:10])}。")
    return reasons


# ------------------------------------------------------------------ 主流程

def verify(dist: Path, variant: str, repo: Path, selftest: bool = True) -> tuple:
    """跑全部检查。返回 (stamp, 逐条说明)。stamp 已写进包里。"""
    dist, repo = Path(dist), Path(repo)
    lines, failed, checks = [], [], {}

    def record(name: str, ok: bool, msg: str) -> None:
        checks[name] = "ok" if ok else "fail"
        if not ok:
            failed.append(name)
        lines.append(f"[{'通过' if ok else '没过'}] {msg}")

    # 1 构建信息
    try:
        info = read_build_info(dist)
    except (OSError, ValueError) as exc:
        info = {}
        record("build_info", False, f"构建信息读不出来（{exc.__class__.__name__}）：这个包不是当前 spec 打的？")
    else:
        built = str(info.get("git_head") or "")
        try:
            head = _git(repo, "rev-parse", "HEAD")
        except Exception as exc:  # noqa: BLE001 - git 不在 / 不是仓库：查不了就不放行
            record("build_info", False, f"查不到源码树的 HEAD（{exc.__class__.__name__}），没法确认包是从它打的")
        else:
            ok = same_commit(built, head)
            record("build_info", ok,
                   f"构建信息：版本 {info.get('version') or '未知'}，提交 {built or '未记'}"
                   f"{'' if info.get('clean') else '（构建那一刻工作树不干净）'}"
                   + ("" if ok else f"，而源码树 HEAD 是 {head[:10]}——拿这棵树的模板去比没有意义"))

    # 2 模板与提示词
    miss = missing_templates(dist, repo)
    n_expected = len(expected_packed_files(repo))
    record("templates", not miss and n_expected > 0,
           f"模板与提示词 {n_expected - len(miss)}/{n_expected} 份在包里"
           + (f"，缺：{'、'.join(miss)}" if miss else "") + ("" if n_expected else "（源码树上一份都没找到？）"))

    # 3 真配置与密钥
    leaked = real_config_leaks(dist)
    keys = key_leaks(dist)
    record("secrets", not leaked and not keys,
           "包里没有真配置、没有 key 的形态" if not (leaked or keys) else
           f"包里混进了真配置 {leaked or '无'}，带 key 形态的文件 {keys or '无'}")

    # 3b 代码里的说明文字与 key 形态。两个变体都查（2026-12-02：Win7 那份恢复更新，ERPF_win7.spec 同样剥说明文字；
    # 它由 Python 3.8 打、也由 3.8 查——PYZ 里的代码对象别的版本拆不开）
    try:
        docs, code_keys, n_code = code_leaks(dist)
    except Exception as exc:  # noqa: BLE001 - 拆不开就不放行
        record("code_strings", False, f"拆不开 ERPF.exe 查代码里的说明文字（{exc.__class__.__name__}）")
    else:
        ok = not docs and not code_keys and n_code >= 100
        record("code_strings", ok,
               f"代码里的说明文字：查了 {n_code} 个模块"
               + ("，都剥掉了，字符串里没有 key 的形态" if ok else
                  (f"，{len(docs)} 个还带着说明文字（{'、'.join(docs[:5])}…）：spec 里剥说明文字那一步没生效"
                   if docs else "")
                  + (f"，字符串里带 key 形态：{'、'.join(code_keys[:5])}" if code_keys else "")
                  + ("" if n_code >= 100 else "（模块少得不对）")))

    # 4 冻结自检
    if selftest:
        ok, msg, secs = run_frozen_selftest(dist)
        record("selftest", ok, f"离屏自检（{secs:.1f} 秒）：{msg}")
    else:
        checks["selftest"] = "skipped"
        lines.append("[没跑] 离屏自检这次跳过了（--no-selftest）：检查戳记成「不完整」，发布那一侧不放行")

    # 5 DLL 闭包
    errors, warnings, n_pe = dll_closure(dist, variant)
    record("dll_closure", not errors,
           f"DLL 闭包：查了 {n_pe} 个 PE" + ("，都找得到" if not errors else "，缺：\n    " + "\n    ".join(errors)))
    for w in warnings:
        lines.append(f"[提醒] {w}")

    # 6 Win7：随包带的 LibreDWG 读图通道（2026-10-22，Win7 上装不了官网的 ODA）——三个程序文件与两份源码包的
    # sha256、许可证全文与测试图纸都得在；DLL 闭包上面那一项已经顺手查过它们在 Win7 上起不起得来
    if variant == "win7":
        problems = libredwg_problems(dist)
        record("libredwg", not problems,
               "LibreDWG 读图通道齐了" if not problems else "LibreDWG 读图通道：" + "；".join(problems))

    # 7 随包带的 7-Zip（2026-11-18，解 rar / 7z；Win7 那份 2026-12-02 跟上）——程序文件、官方许可证、LGPL 要的源码包
    # 都得在、哈希都得对。它在 Win7 上起不起得来由上面 DLL 闭包那一项顺手查了
    problems = sevenzip_problems(dist)
    record("sevenzip", not problems,
           "随包的 7-Zip 齐了" if not problems else "随包的 7-Zip：" + "；".join(problems))

    stamp = make_stamp(dist, variant, failed, checks)
    write_stamp(dist, stamp)
    return stamp, lines


def libredwg_problems(dist: Path) -> list:
    """包里 `toolchain/libredwg/` 缺什么、哪份哈希不对（空表 = 齐了）。判据就是 `fetch_libredwg.check` 那一份。"""
    import importlib.util

    spec = importlib.util.spec_from_file_location("_fetch_libredwg", str(Path(__file__).with_name("fetch_libredwg.py")))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.check(_internal(Path(dist)) / "toolchain" / "libredwg")


def sevenzip_problems(dist: Path) -> list:
    """包里 `toolchain/7zip/` 缺什么、哪份哈希不对（空表 = 齐了）。判据就是 `fetch_7zip.check` 那一份。"""
    import importlib.util

    spec = importlib.util.spec_from_file_location("_fetch_7zip", str(Path(__file__).with_name("fetch_7zip.py")))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.check(_internal(Path(dist)) / "toolchain" / "7zip")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="verify_dist.py",
        allow_abbrev=False,
        description="发布前检查程序包：模板齐不齐、有没有真配置与密钥、离屏自检、DLL 闭包；"
                    "查完往包里写检查戳，publish_release.py 认它。")
    p.add_argument("--variant", choices=sorted(VARIANT_DIST), default="win10", help="哪个变体（缺省 win10）")
    p.add_argument("--dist", help="程序包目录（缺省 dist/ERPF 或 dist/ERPF-win7）")
    p.add_argument("--repo", help="打这个包的源码树（缺省本脚本所在的仓库）")
    p.add_argument("--no-selftest", action="store_true", help="不跑离屏自检（戳记成不完整，发布不放行）")
    return p


def main(argv: "list | None" = None) -> int:
    try:
        sys.stdout.reconfigure(errors="replace")
    except (AttributeError, ValueError):
        pass
    args = build_parser().parse_args(argv)
    repo = Path(args.repo).resolve() if args.repo else ROOT
    dist = Path(args.dist).resolve() if args.dist else repo / "dist" / VARIANT_DIST[args.variant]
    if not (dist / "ERPF.exe").is_file():
        print(f"[检查] 找不到程序包：{dist}\\ERPF.exe")
        return 1
    print(f"[检查] {args.variant} 程序包：{dist}")
    stamp, lines = verify(dist, args.variant, repo, selftest=not args.no_selftest)
    for line in lines:
        print("[检查] " + line)
    if stamp["result"] == "pass":
        print(f"[检查] 全部通过，检查戳已写进包里（{STAMP_NAME}）。")
        return 0
    print(f"[检查] 没有放行（{stamp['result']}）：{'、'.join(stamp['failed']) or '有检查项没跑'}。"
          "这个包不能出安装包、也不能发。")
    return 1


if __name__ == "__main__":
    sys.exit(main())
