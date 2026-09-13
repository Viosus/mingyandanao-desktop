"""用系统程序打开文件 / 定位到文件夹 / 在 CAD 里打开。

定位（2026-08-29 用户反馈第 4、7、12 条）：核对页要能点开出问题的那份文件、
表格右键要能「打开所属文件」、接单页「文件」里的图纸要能「在 CAD 里打开」。
在此之前**全项目零实现**（`QDesktopServices` / `os.startfile` / `ShellExecute` 全部零命中）。

三条口径：

1. **纯 bll 零 Qt**（铁律 9）。用 `os.startfile`（Windows 文件关联）而不是
   `QDesktopServices` —— 这样核对引擎、AI 工具、CLI 都能调，不必拖进 Qt。
2. **打不开就说人话**（铁律 6）。文件不在了、没有关联程序、路径是空的，
   每种都给一句中文；异常类名与堆栈只进日志。
3. **云端为真，本机是缓存 / 备份**（2026-09-12 用户「绝对不能把读取本地文件变成主要
   读取方法」）。带 `id` 的行一律走 `local_path_for` → `bll.store.blobs.materialize`，
   取件顺序与说辞都在那一处；`archive_path` 从此只是本机备份。
   不带 `id` 的行（测试造的裸 dict、AI 工具拼的行）回不了库，只能走 `_local_only_path`：
   原件优先、备份兜底，并**如实告诉用户看的是备份**。

`open_in_cad` 的三级降级见该函数 docstring。
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from bll.config import load_dwg_config

#: 能交给 CAD 打开的扩展名
CAD_SUFFIXES = (".dwg", ".dxf")


def _log(msg: str) -> None:
    print(f"[open] {msg}", file=sys.stderr, flush=True)


def open_file(path: str | Path) -> tuple[bool, str]:
    """用系统默认程序打开一个文件。返回 (成功与否, 中文说明)。"""
    p = Path(str(path or "").strip())
    if not str(p).strip():
        return False, "没有记录这条对应的文件路径。"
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
        return False, (f"打不开这个文件（{why}）——电脑上可能没有装能打开 {p.suffix} 的程序，"
                       f"或者文件关联坏了。你可以先「打开所在订单文件夹」，在资源管理器里双击试试。")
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


def open_folder(path: str | Path) -> tuple[bool, str]:
    """打开文件所在的文件夹。给的是文件就打开它的父目录。"""
    p = Path(str(path or "").strip())
    if not str(p).strip():
        return False, "没有记录这条对应的文件路径。"
    target = p if p.is_dir() else p.parent
    if not target.is_dir():
        return False, f"文件夹已经不在了：{target}"
    try:
        os.startfile(str(target))       # noqa: S606
    except OSError as exc:
        _log(f"打开文件夹失败 {target}: {exc!r}")
        return False, f"打不开这个文件夹：{target}"
    return True, f"已打开文件夹 {target}"


def reveal_in_explorer(path: str | Path) -> tuple[bool, str]:
    """在资源管理器里打开文件夹并**选中**这个文件。

    比 `open_folder` 好用——文件夹里几十份单据时不用自己找。
    `explorer /select,` 的退出码不可靠（选中成功也常返回 1），所以不看退出码。
    """
    p = Path(str(path or "").strip())
    if not p.exists():
        return open_folder(p)           # 文件没了就退而打开目录
    try:
        subprocess.Popen(["explorer", f"/select,{p}"])   # noqa: S603,S607
    except OSError as exc:
        _log(f"定位失败 {p}: {exc!r}")
        return open_folder(p)
    return True, f"已在资源管理器里定位到 {p.name}"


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
        return False, f"{p.suffix} 不是 CAD 图纸，用「打开文件」就行。"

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
            # 明确要求走 COM 却失败了：如实说，并告诉他还能怎么办
            return False, f"{said} 你可以把 config/dwg.yaml 的 open_with 改成 shell。"
        _log(f"COM 打开不可用，退回文件关联：{said}")

    ok, said = open_file(p)
    if ok:
        return True, f"已用系统关联的 CAD 打开 {p.name}"
    return False, ("没找到能打开这张图的程序。请确认本机装了 AutoCAD / 中望 / 浩辰，"
                   "或者先「打开所在文件夹」再手动打开。")


def _open_via_com(p: Path) -> tuple[bool, str]:
    """用 COM 蹭已开着的 CAD 打开图纸。**不关闭文档**（与转换通道的用法相反）。"""
    try:
        from bll.dwg.channels import ComChannel
    except ImportError as exc:
        return False, f"CAD 通道模块加载不了（{exc}）。"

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
        return True, (f"{said}。这台机器上打不开带页码定位的方式，"
                      f"请手动翻到第 {page} 页——那就是这张任务单。")
    return ok, said


# ---------------------------------------------------------------- 从库里找文件

def file_paths(row: dict) -> tuple[str, str]:
    """从一条 files 记录取 (原件路径, 归档路径)。"""
    return (str(row.get("src_path") or ""), str(row.get("archive_path") or ""))


def local_path_for(file_id_or_row) -> tuple[str, str]:
    """把一条 files 记录变成本机一个能打开的路径，**需要时从云端取回**。
    返回 (路径, 中文说明)；拿不到时路径为空串。

    这是 2026-09-12「去本地化」之后打开文件的**正路**（用户：「绝对不能把读取本地文件
    变成主要读取方法」）。取件口径与顺序全在 `bll.store.blobs.materialize` 那一处，
    本函数只负责开库、收尾——界面各处不必各自拼一套「先看本机、再看云端」的分支
    （在此之前接单页就自己拼了一套，而且分支顺序是错的：URL 行有了 `oss_key` 仍去
    公共读桶拉一遍）。

    传 file_id 或一条 files 行都行；行里带 `id` 就够，其余列会自己补齐。
    没有 `id`（测试造的裸 dict、AI 工具拼的行）时退回只看本机的老逻辑。
    """
    row = dict(file_id_or_row) if isinstance(file_id_or_row, dict) else {"id": int(file_id_or_row)}
    if row.get("id") is None:
        return _local_only_path(row)
    from bll.store import blobs, db

    try:
        conn = db.connect()
    except OSError as exc:                      # DbUnavailable 是 OSError 子类
        _log(f"取件时连不上库 {row.get('id')}: {exc!r}")
        path, note = _local_only_path(row)
        if path:
            return path, "连不上数据库，打开的是本机那份，可能不是最新的。"
        return "", str(exc)
    try:
        return blobs.materialize(conn, row)
    finally:
        conn.close()


def best_path(row: dict) -> tuple[str, str]:
    """挑一条能用的路径。返回 (路径, 中文说明)；都不可用时路径为空串。

    行里带 `id` 就走 `local_path_for`（云端为真，需要时取回本机缓存）；
    不带 `id` 的行没法回库里查，只能看本机有什么。
    """
    if row.get("id") is not None:
        return local_path_for(row)
    return _local_only_path(row)


def _local_only_path(row: dict) -> tuple[str, str]:
    """只看本机有什么，不联网、不开库。

    原件优先；原件不在了就用归档副本，**并说清看的是副本**——
    副本是导入那一刻的样子，客户后来改过的话对不上。
    """
    src, archive = file_paths(row)
    has_cloud = bool(str(row.get("oss_key") or "").strip())
    if src.lower().startswith(("http://", "https://")):
        # 云端图纸（综合管理系统同步来的 URL，2026-09-05）：本机留过副本就用，否则如实说还没取回
        if archive and Path(archive).exists():
            return archive, ""
        return "", "这份图纸在云端，还没取到本机；点「预览」会先取到本机缓存。"
    if src and Path(src).exists():
        return src, ""
    if archive and Path(archive).exists():
        return archive, ("原文件已经不在原处了，打开的是导入时留的本机备份——"
                         "客户后来改过的话，备份对不上。")
    # 本机两份都没有，但云端有备份（2026-09-06 所有文件上云）：如实说能取回，别报「文件没了」
    if has_cloud:
        return "", "这份文件本机没有，云端有备份；点「预览」会先从云端取到本机缓存。"
    if src:
        return "", f"文件已经不在了：{src}"
    return "", "这条记录没有关联到任何文件。"


def order_folder_of(row: dict) -> tuple[str, str]:
    """一条记录所属订单的归档文件夹 `<data_root>/archive/<客户>/<项目>/<单号>/`（2026-09-07 用户
    第 9 条「打开所在文件夹」应是「打开所在订单文件夹」）。返回 (目录, 中文说明)；没挂单号或
    目录还没建时目录为空串，调用方退回文件自己的目录。"""
    oid = row.get("order_id")
    if oid is None:
        return "", "这条记录没有挂在任何合同号下，退回它自己所在的文件夹。"
    try:
        from bll.sources.importer import archive_dir_for
        from bll.store import db

        conn = db.connect()
        try:
            o = conn.execute("SELECT customer, project_name, contract_no FROM orders WHERE id = ?",
                             (int(oid),)).fetchone()
            existing = conn.execute(
                "SELECT archive_path FROM files WHERE order_id = ? AND archive_path <> ''"
                " ORDER BY id DESC LIMIT 20", (int(oid),)).fetchall()
        finally:
            conn.close()
    except OSError as exc:
        _log(f"查订单目录失败 {oid}: {exc!r}")
        return "", "打不开数据库，退回文件自己所在的文件夹。"
    if o is None:
        return "", "这条记录挂的合同号已经不在了，退回它自己所在的文件夹。"
    folder = archive_dir_for(str(o["customer"] or ""), str(o["project_name"] or ""),
                             str(o["contract_no"] or ""))
    # 这一单名下的文件实际散在哪几个目录里（去掉算出来的那个）。**目录会对不上是常态**，
    # 不是异常：改过客户名/项目名、换号时目录没搬成、数据盘换了位置（2026-09-11 从 D 盘搬到
    # E 盘）、以及给没有合同号的单补 LS 号（补号只写号、不搬目录，见 order_ops.assign_order_no）。
    # 铁律 3：有文件就绝不能说「没有文件」，散在哪儿要如实报出来，别让人以为文件丢了。
    strays = []
    for r in existing:
        parent = Path(str(r["archive_path"] or "")).parent
        if str(parent) != str(folder) and parent not in strays:
            strays.append(parent)
    on_disk = [d for d in strays if d.is_dir()]
    if folder.is_dir():
        if on_disk:
            where = "、".join(str(d) for d in on_disk[:3])
            return str(folder), f"（这一单还有文件在别的目录：{where}）"
        return str(folder), ""
    # 算出来的目录还没建：退回这一单已有文件实际所在的文件夹（2026-09-07 审计）
    if on_disk:
        return str(on_disk[0]), "（目录名与当前合同号不一致，打开的是这一单已有文件所在的文件夹）"
    if existing:
        # 有归档记录，但那些目录在这台机器上都找不到了——多半是数据盘换过位置。
        # 这种时候**绝不能**说「没有文件归到它名下」：文件是在的，只是这台机器够不着。
        gone = "、".join(str(d) for d in strays[:2]) or "未提供"
        # 「用『同步到云端』把文件重新取下来」是错的——那个按钮只往上传，不往下取；
        # 而 2026-09-12 起本机备份目录本来就不是打开文件的必经之路了（blobs.materialize）。
        return "", (f"这一单有 {len(existing)} 份文件登记在案，但它们的本机备份目录在这台机器上找不到"
                    f"（记录里写的是 {gone}）。文件本体在云端，不影响打开：到「文件」页签点预览或打开，"
                    f"会按需取到本机。想让备份目录也回来，核对 config/app.yaml 的 data_root。")
    return "", f"合同号「{o['contract_no']}」的归档文件夹还没建（还没有文件归到它名下）。"


def open_order_folder(row: dict) -> tuple[bool, str]:
    """打开所在订单文件夹；订单行没有文件字段时如实报原因；文件行则退回定位到文件本身。"""
    folder, why = order_folder_of(row)
    if folder:
        ok, said = open_folder(folder)
        return ok, said.replace("已打开文件夹", "已打开订单文件夹") + why
    if not any(row.get(k) for k in ("src_path", "archive_path", "oss_key")):
        return False, why                       # 订单行：没有文件可退，直接说原因
    path, note = best_path(row)
    if not path:
        return False, note or why
    ok, said = reveal_in_explorer(path)
    return ok, f"{why} {said}".strip()
