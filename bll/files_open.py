"""用系统程序打开文件 / 在 CAD 里打开；**按 file_id 从云端取件**是唯一的取件正路。

定位（2026-08-29 用户反馈第 4、7、12 条）：核对页要能点开出问题的那份文件、
表格右键要能「打开所属文件」、接单页「文件」里的图纸要能「在 CAD 里打开」。

三条口径：

1. **纯 bll 零 Qt**（铁律 9）。用 `os.startfile`（Windows 文件关联）而不是
   `QDesktopServices` —— 这样核对引擎、AI 工具、CLI 都能调，不必拖进 Qt。
2. **打不开就说人话**（铁律 6）。文件不在了、没有关联程序、路径是空的，
   每种都给一句中文；异常类名与堆栈只进日志。
3. **云端为真；本机盘不再是任何一条读取的路**（2026-09-12「绝对不能把读取本地文件变成
   主要读取方法」→ 2026-09-15「把整个应用里面所有链接本地盘的接口全都弃用，这些带来的遗留
   问题太多了」）。带 `id` 的行一律 `local_path_for` → `bll.store.blobs.materialize`，取件顺序
   与说辞都在那一处。**2026-09-15 删掉的**：`_local_only_path` / `file_paths`（不带 id 的行退回
   看本机两列）、`local_path_for` 连不上库时「打开的是本机那份」的退路、`order_folder_of` /
   `open_order_folder` / `reveal_in_explorer` / `open_folder`（「打开所在订单文件夹」那一族
   五个界面入口的后端，按 `files.archive_path` 在本机找目录——真库 79 份文件 78 份本机没有实体，
   那个目录多半是空的或不存在，函数里堆了四层「目录对不上是常态」的兜底文案）。
   没有 id 的行现在**如实说没法定位**，不猜、不翻本机盘。

`open_in_cad` 的三级降级见该函数 docstring。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from bll import errtext
from bll.config import load_dwg_config

#: 能交给 CAD 打开的扩展名
CAD_SUFFIXES = (".dwg", ".dxf")

#: 不交给系统打开的后缀（2026-11-04 安全评估 A7）。交给 Windows 文件关联就等于执行的那几族：
#: 程序与安装包、脚本、快捷方式与网址、注册表与控制面板项、帮助与网页应用、镜像（挂载之后里面的文件
#: 没有「来自网络」标记）、能带宏的新版 Office、Office 加载项。文件来自云端——`erpf_files` 谁都能写，
#: 库里一行字的后缀就是双击时 Windows 交给谁去跑。**名单只许变长**：`config/app.yaml` 的
#: `open_file.extra_blocked_suffixes` 只能往里加，减不掉这里的任何一个。
BLOCKED_SUFFIXES = frozenset({
    # 程序、安装包
    ".exe", ".com", ".scr", ".pif", ".msi", ".msp", ".mst", ".msix", ".msixbundle", ".appx", ".appxbundle",
    ".application", ".appref-ms", ".gadget", ".cpl", ".dll", ".ocx", ".sys", ".drv", ".jar", ".xbap",
    # 脚本
    ".bat", ".cmd", ".vb", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".wsc", ".ws", ".sct",
    ".ps1", ".ps1xml", ".ps2", ".psc1", ".psm1", ".psd1", ".msc", ".msh", ".py", ".pyw",
    # 快捷方式、网址、外壳命令
    ".lnk", ".url", ".scf", ".inf", ".reg", ".settingcontent-ms", ".library-ms", ".search-ms",
    # 帮助与网页应用、能跑脚本的网页
    ".hta", ".chm", ".hlp", ".htm", ".html", ".mht", ".mhtml", ".xht", ".xhtml", ".svg",
    # 镜像
    ".iso", ".img", ".vhd", ".vhdx",
    # 能带宏的新版 Office 与加载项
    ".docm", ".dotm", ".xlsm", ".xltm", ".xlsb", ".xlam", ".xll", ".pptm", ".potm", ".ppsm", ".ppam",
    ".sldm", ".one",
})


def _blocked_suffixes() -> frozenset:
    """代码里那一份，加上 `config/app.yaml` 的 `open_file.extra_blocked_suffixes`（只许往里加）。"""
    try:
        from bll.config import load_app_config

        extra = ((load_app_config() or {}).get("open_file") or {}).get("extra_blocked_suffixes") or []
    except Exception:  # noqa: BLE001 - 配置读不到就只用代码里那一份
        extra = []
    added = set()
    for item in extra if isinstance(extra, (list, tuple)) else []:
        s = str(item or "").strip().lower()
        if s:
            added.add(s if s.startswith(".") else "." + s)
    return BLOCKED_SUFFIXES | added


def blocked_reason(path: str | Path) -> str:
    """这份文件不交给系统打开的话，交回一句原因；能打开交空串。"""
    p = Path(str(path or "").strip())
    suffix = p.suffix.lower()
    if suffix in _blocked_suffixes():
        return f"这种文件不直接打开：{suffix}。"
    return ""


def _log(msg: str) -> None:
    print(f"[open] {msg}", file=sys.stderr, flush=True)


def open_file(path: str | Path) -> tuple[bool, str]:
    """用系统默认程序打开一个文件。返回 (成功与否, 中文说明)。

    传进来的应当是 `local_path_for` 取回来的本机缓存路径（或人当场拖进来的文件），
    不是库里那两列本机路径——那两列 2026-09-15 起不再当读取来源。
    """
    p = Path(str(path or "").strip())
    if not str(p).strip():
        return False, "没有记录这条对应的文件路径。"
    blocked = blocked_reason(p)
    if blocked:
        return False, blocked
    if not p.exists():
        return False, f"文件已经不在了：{p}"
    try:
        os.startfile(str(p))            # noqa: S606 - Windows 文件关联，非 shell 注入
    except OSError as exc:
        _log(f"startfile 失败 {p}: {exc!r}，退回 ShellExecute")
        # 第二级：直接走 ShellExecuteW（2026-09-07 用户反馈「Excel 无法用电脑内程序打开」；
        # os.startfile 在个别机器上对 .xls 报关联错误，而资源管理器里双击能开——两条路不完全等价）
        ok, why = _shell_execute(p)
        if ok:
            return True, f"已用电脑上的程序打开 {p.name}"
        _log(f"ShellExecute 也失败 {p}: {why}")
        # 2026-09-28 铁律 12：只说打不开与可能的原因；「可以到…点「预览」…或换一台…」是下一步，删
        return False, (f"打不开这个文件（{why}）——电脑上可能没有装能打开 {p.suffix} 的程序，"
                       f"或者文件关联坏了。")
    return True, f"已用电脑上的程序打开 {p.name}"


def _shell_execute(p: Path) -> tuple[bool, str]:
    """ctypes 调 ShellExecuteW(open)。返回 (成功, 失败原因文字)。非 Windows 直接说不支持。"""
    if sys.platform != "win32":
        return False, "非 Windows 系统"
    try:
        import ctypes

        rc = ctypes.windll.shell32.ShellExecuteW(None, "open", str(p), None, str(p.parent), 1)
    except Exception as exc:  # noqa: BLE001
        return False, repr(exc)
    if rc > 32:
        return True, ""
    reasons = {2: "找不到文件", 3: "找不到路径", 5: "被拒绝访问", 8: "内存不足",
               26: "文件正被别的程序占用", 31: "没有程序与这个扩展名关联", 32: "关联的程序不完整"}
    return False, reasons.get(int(rc), f"ShellExecute 返回 {rc}")


def open_in_cad(path: str | Path, *, mode: str = "") -> tuple[bool, str]:
    """在 CAD 里打开一张图纸（用户反馈第 12 条）。

    三级降级，每一级失败都往下走，全失败才如实报：

    1. `mode="com"` 时用 COM **蹭已经开着的那个 CAD 实例**（用户往往已经开着 CAD，
       再拉一个新进程很烦）。复用 `ComChannel._open_app` 的 GetActiveObject 逻辑，
       但**绝不能走它的 `_release`**——那个方法无条件 `doc.Close(False)`，
       会把刚打开的图立刻关掉。
    2. 退回 `os.startfile`：走 Windows 文件关联。装了中望/浩辰/AutoCAD 的机器上
       这就是对的行为，且不需要 pywin32。
    3. 都不行 → 说清「没找到能打开 DWG 的程序」。

    `mode` 缺省读 `config/dwg.yaml` 的 `open_with`（auto|com|shell），改配置即生效。
    **注意**：本机 venv 只有 pywin32-ctypes 没有 pywin32，COM 通道当前必然不可用，
    所以缺省是 shell。
    """
    p = Path(str(path or "").strip())
    if not p.exists():
        return False, f"图纸文件已经不在了：{p}"
    if p.suffix.lower() not in CAD_SUFFIXES:
        return False, f"{p.suffix} 不是 CAD 图纸。"

    if not mode:
        try:
            mode = str((load_dwg_config() or {}).get("open_with") or "auto")
        except Exception:  # noqa: BLE001 - 配置坏了不该拦住打开文件
            mode = "auto"

    if mode in ("com", "auto"):
        ok, said = _open_via_com(p)
        if ok:
            return True, said
        if mode == "com":
            # 明确要求走 COM 却失败了：如实说原因（2026-09-28 铁律 12：不再接「你可以把…改成 shell」）
            return False, said
        _log(f"COM 打开不可用，退回文件关联：{said}")

    ok, said = open_file(p)
    if ok:
        return True, f"已用系统关联的 CAD 打开 {p.name}"
    # 2026-09-28 铁律 12：只说没找到程序；原先接的「请确认本机装了…，或者到整理页用
    # 「转 PDF」或「转图片」…」是下一步，删
    return False, "没找到能打开这张图的程序。"


def _open_via_com(p: Path) -> tuple[bool, str]:
    """用 COM 蹭已开着的 CAD 打开图纸。**不关闭文档**（与转换通道的用法相反）。"""
    try:
        from bll.dwg.channels import ComChannel
    except ImportError as exc:
        return False, f"CAD 通道模块加载不了（{errtext.said(exc)}）。"

    try:
        channel = ComChannel()
        ok, why = channel.available()
        if not ok:
            return False, f"COM 通道不可用：{why}"
        app = channel._open_app()          # noqa: SLF001 - 复用它的 GetActiveObject 逻辑
        app.Documents.Open(str(p))
        app.Visible = True
        # 刻意不调 channel._release() —— 它会 doc.Close(False) 把刚开的图关掉
        return True, f"已在 CAD 里打开 {p.name}"
    except Exception as exc:  # noqa: BLE001 - COM 异常五花八门，细节进日志
        _log(f"COM 打开失败 {p}: {exc!r}")
        try:
            from bll.dwg.channels import _com_error_text

            return False, _com_error_text(exc)
        except Exception:  # noqa: BLE001
            return False, "CAD 没有响应（可能正忙着弹对话框）。"


def open_at_page(path: str | Path, page: int | None = None) -> tuple[bool, str]:
    """打开一个文件并尽量**定位到第几页**（v0.4.1：一份 PDF 里放着几百张任务单，
    双击哪张就要跳到哪张——`task_sheets.page_no` 就是为这个存的）。

    只有 PDF 有「页」的概念。定位手段按序降级，每级失败都如实往下走：
    1. Edge 的协议（`microsoft-edge:file:///…#page=N`）——Win10/11 恒有 Edge，
       它的内置 PDF 查看器认 #page 片段。不猜默认 PDF 程序认不认页码参数，
       直接点名一个确定认的。
    2. Edge 打不开（协议被删/被组策略禁）→ 退回系统默认程序打开整份文件，
       并**把页码告诉用户**让他手动翻——比假装定位了强（铁律 3）。
    """
    p = Path(str(path or "").strip())
    if not p.is_file():
        return False, f"文件已经不在了：{p}"
    if page is None or page <= 0 or p.suffix.lower() != ".pdf":
        return open_file(p)

    uri = p.resolve().as_uri()          # 中文路径 as_uri 会正确转义（铁律 7）
    try:
        os.startfile(f"microsoft-edge:{uri}#page={page}")   # noqa: S606
        return True, f"已打开 {p.name} 并定位到第 {page} 页（这张任务单所在的页）"
    except OSError as exc:
        _log(f"Edge 定位打开失败 {p}: {exc!r}")
    ok, said = open_file(p)
    if ok:
        # 2026-09-28 铁律 12：页码是数据照说，「请手动翻到…」这个下一步删
        return True, (f"{said}。这台机器上打不开带页码定位的方式，"
                      f"这张任务单在第 {page} 页。")
    return ok, said


# ---------------------------------------------------------------- 从库里找文件

def local_path_for(file_id_or_row) -> tuple[str, str]:
    """把一条 files 记录变成本机一个能打开的路径，**需要时从云端取回**。
    返回 (路径, 中文说明)；拿不到时路径为空串。

    这是 2026-09-12「去本地化」之后打开文件的**正路**（用户：「绝对不能把读取本地文件
    变成主要读取方法」）。取件口径与顺序全在 `bll.store.blobs.materialize` 那一处，
    本函数只负责开库、收尾——界面各处不必各自拼一套「先看本机、再看云端」的分支
    （在此之前接单页就自己拼了一套，而且分支顺序是错的：URL 行有了 `oss_key` 仍去
    公共读桶拉一遍）。

    传 file_id 或一条 files 行都行；行里带 `id` 就够，其余列会自己补齐。
    **没有 `id` 的行没法回库、也就没法取件**——如实说，不再退回看本机那两列
    （2026-09-15 用户「所有链接本地盘的接口全都弃用」；原先那条退路正是「本机为真」）。
    **连不上库也一样**：原先退回本机那份并说「可能不是最新的」，现在把连不上的原因
    原样交出去——2026-09-15 起公司库要登录才连，这句多半是「还没登录」，人得看到它。
    """
    row = dict(file_id_or_row) if isinstance(file_id_or_row, dict) else {"id": int(file_id_or_row)}
    if row.get("id") is None:
        # 2026-09-28 铁律 12：只说原因，「到「文件」页签从列表里打开它」删
        return "", "这条记录没有带库里的编号，没法按云端取件。"
    from bll.store import blobs, db

    try:
        conn = db.connect()
    except OSError as exc:                      # DbUnavailable 是 OSError 子类
        _log(f"取件时连不上库 {row.get('id')}: {exc!r}")
        return "", errtext.said(exc)
    try:
        return blobs.materialize(conn, row)
    finally:
        conn.close()


def best_path(row: dict) -> tuple[str, str]:
    """挑一条能用的路径。返回 (路径, 中文说明)；都不可用时路径为空串。

    2026-09-15 起**只有一条路**：行里带 `id` 走 `local_path_for`（云端为真，需要时取回本机缓存）；
    不带 `id` 的行没法回库里查，如实说，不看本机。名字留给既有调用方。
    """
    return local_path_for(row)
