# -*- coding: utf-8 -*-
"""右键一份文件「另存为…」（2026-10-26 用户：「右键任何文件都可以跳出另存为功能」）。

哪儿有文件，右键那一份就有一项「另存为…」：资源页文件夹里的文件（卡片与「详细信息」）、各张表右键里
「打开所属文件」指着的那一份（任务单、核对发现、料单行……，`ui/widgets/table_menu.py`）、交付页与已制合同、
整理 / 核对页文件框里放着的那几份（`ui/widgets/check_drop_box.py`）、明言AI 里放进来的与给你做好的文件卡片、
首页提问框挂着的附件。**判据与做法只在这一处**，那几处只交「哪几份」与「话写到哪儿」。

怎么做
------
- 一份：弹系统的「另存为」窗，文件名缺省是库里登记的原名（云端缓存本机叫 <sha256>.xlsx，原名才是人认得的），
  选了哪儿就存到哪儿（同名时系统那扇窗自己问要不要替换）；
- 几份（文件列表里多选了几张）：弹一次「选文件夹」，全存进那个文件夹，**同名不覆盖**、接「_2」「_3」
  （`bll.exports.fresh_path`，与产物缺省名同一个办法）；
- 在本机的（文件框里放着的、刚做好的产物）直接拷；只在云上的先取回（`blobs.materialize`，云端为真、缓存按对象键，
  与「打开」同一条取件口径），**取件与拷贝都在后台线程上**（`upload_tasks.run_task`，底栏那枚环画进度）——
  十几兆的图纸在界面线程上下载就是「点了没反应」（2026-10-04 W05 那一族）；右键那几种表要先查这一行属于哪份文件，
  那一句库也在后台查（`SaveItem.resolve`，同 `table_menu._open`）；
- 存的是原件本身的一份拷贝：不改名、不转格式、不登记进库、不上云（这是「拿一份到电脑上」，不是「存进系统」）；
- 话只说结果：「已另存为：路径」「已另存 N 份到：文件夹」，没存成的点名并说原因（铁律 6：异常原文只进日志）；
  取消了什么都不说（人自己点的取消）。

上次存到哪个文件夹记在这个进程里（`_LAST_DIR`），下次弹窗从那儿开；第一次从桌面开。不写配置、不落盘。

测试缝：`ask_file` / `ask_dir` 两个模块级函数（用例 monkeypatch 它们，不弹真窗）；后台那一段照 `upload_tasks.SYNC`。
"""

from __future__ import annotations

import os
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

from bll import errtext

#: 菜单上那一项的名字（一份 / 几份）
ACTION = "另存为…"
#: 底栏那枚环旁边写的动词（`UploadTask.progress` 第四格）
LABEL = "正在另存"

#: 上一次存到的文件夹（只在这个进程里记着）
_LAST_DIR = ""

#: Windows 文件名里不许出现的字符
_BAD_CHARS = re.compile(r'[\\/:*?"<>|\r\n\t]+')


@dataclass
class SaveItem:
    """要另存的一份。`name` 是给人看的原名（缺省文件名）；有 `path` 且在本机就直接拷，
    否则按 `file_id` 从库里取件；右键那几种表交 `resolve(conn) -> (files 行或 None, 原因)`，在后台查。"""

    name: str = ""
    file_id: Optional[int] = None
    path: str = ""
    resolve: Optional[Callable[[Any], tuple]] = None

    def local(self) -> str:
        """在本机、能直接拷的那条路径；没有给空串。"""
        raw = str(self.path or "").strip()
        return raw if raw and Path(raw).is_file() else ""

    def usable(self) -> bool:
        return bool(self.local() or self.file_id is not None or self.resolve is not None)


def _log(msg: str) -> None:
    print(f"[save_as] {msg}", file=sys.stderr, flush=True)


def row_name(row: Optional[dict]) -> str:
    """一条行缓存给人看的文件名：登记的原名（`file_name` / `name`）优先，没有就取行里那条路径的文件名。"""
    if not isinstance(row, dict):
        return ""
    for key in ("file_name", "name"):
        value = str(row.get(key) or "").strip()
        if value and value != "未提供":
            return value
    for key in ("source_ref", "source_file", "archive_path", "src_path"):
        raw = str(row.get(key) or "").strip()
        if raw:
            return Path(raw.replace("\\", "/")).name
    return ""


def clean_name(name: str, fallback: str = "文件") -> str:
    """能当文件名用的样子：去掉路径与 Windows 不认的字符，空了用 `fallback`。"""
    raw = str(name or "").strip().replace("\\", "/").split("/")[-1]
    raw = _BAD_CHARS.sub("_", raw).strip(" .")
    return raw or fallback


def suggested_name(item: SaveItem) -> str:
    """另存为窗里缺省的文件名：原名；原名没写后缀而本机那份有，补上后缀。"""
    name = clean_name(item.name or Path(str(item.path or "")).name)
    local = item.local()
    if local and not Path(name).suffix and Path(local).suffix:
        name += Path(local).suffix
    return name


def start_dir() -> str:
    """弹窗从哪个文件夹开：上次存到的那个；没有就桌面；桌面也没有就用户目录。"""
    if _LAST_DIR and Path(_LAST_DIR).is_dir():
        return _LAST_DIR
    home = Path.home()
    for cand in (home / "Desktop", home / "桌面"):
        if cand.is_dir():
            return str(cand)
    return str(home)


def ask_file(parent, name: str) -> str:
    """系统的「另存为」窗，回选中的完整路径；取消回空串。"""
    from PySide6.QtWidgets import QFileDialog

    suffix = Path(name).suffix.lower().lstrip(".")
    filters = (f"{suffix.upper()} 文件 (*.{suffix});;所有文件 (*)" if suffix else "所有文件 (*)")
    path, _flt = QFileDialog.getSaveFileName(parent, "另存为", str(Path(start_dir()) / name), filters)
    return str(path or "")


def ask_dir(parent, count: int) -> str:
    """选一个文件夹（几份一起存）；取消回空串。"""
    from PySide6.QtWidgets import QFileDialog

    return str(QFileDialog.getExistingDirectory(parent, f"把这 {count} 份文件另存到", start_dir()) or "")


def _remember(folder: str) -> None:
    global _LAST_DIR
    if folder:
        _LAST_DIR = str(folder)


def _with_suffix(dest: Path, source: str) -> Path:
    """人在窗里把后缀删了：照原件补上（存成一份没有后缀的文件，双击就打不开了）。"""
    if not dest.suffix and Path(source).suffix:
        return dest.with_name(dest.name + Path(source).suffix)
    return dest


def _copy(source: str, dest: Path) -> Path:
    """拷一份过去。目标就是原件本身时不拷（拷到自己身上会把它截成零字节）。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        if dest.exists() and os.path.samefile(source, dest):
            return dest
    except OSError:
        pass
    tmp = dest.with_name(dest.name + ".part")
    try:
        shutil.copyfile(source, tmp)
        os.replace(tmp, dest)
    except OSError:
        # 拷到一半（盘满了、被占用）：别在人选的文件夹里留一份半截的 .part
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    return dest


def _fetch(conn, item: SaveItem, report) -> tuple:
    """在工作线程上：把这一份变成本机一条能拷的路径。回 (路径, 原因)。"""
    local = item.local()
    if local:
        return local, ""
    row: Optional[dict] = None
    if item.resolve is not None:
        got = item.resolve(conn)
        row, why = (got if isinstance(got, tuple) and len(got) == 2 else (got, ""))
        if not isinstance(row, dict):
            return "", str(why or "这一条没有关联到任何文件。")
        if row.get("id") is None:
            path = str(row.get("src_path") or "")
            return (path, "") if path and Path(path).is_file() else ("", "文件已经不在了。")
    elif item.file_id is not None:
        row = {"id": int(item.file_id)}
    if row is None:
        return "", "这份文件已经不在了。"
    from activity import upload_tasks
    from bll.store import blobs

    fn = blobs.materialize
    path, note = fn(conn, row, **upload_tasks.progress_kwargs(fn, report, item.name or ""))
    path = str(path or "")
    if not path or not Path(path).is_file():
        return "", str(note or "取不回这份文件。")
    return path, ""


def _run(items: list, plan: Callable[[SaveItem, str], Path], conn, report) -> tuple:
    """一份一份取件、拷过去。回 (存成的路径列表, [(名字, 原因)])。"""
    done: list = []
    failed: list = []
    for item in items:
        shown = item.name or Path(str(item.path or "")).name or "这份文件"
        try:
            source, why = _fetch(conn, item, report)
            if not source:
                failed.append((shown, why))
                continue
            done.append(str(_copy(source, plan(item, source))))
        except OSError as exc:
            _log(f"另存失败 {shown}: {exc!r}")
            failed.append((shown, errtext.said(exc) or "写不进那个位置"))
        except Exception as exc:  # noqa: BLE001 - 堆栈只进日志，界面给人话（铁律 6）
            _log(f"另存出错 {shown}: {exc!r}")
            failed.append((shown, "另存时出错了"))
    return done, failed


def result_text(done: list, failed: list, folder: str = "") -> str:
    """那一句结果。"""
    bits = []
    if len(done) == 1 and not folder:
        bits.append(f"已另存为：{done[0]}")
    elif done:
        bits.append(f"已另存 {len(done)} 份到：{folder or str(Path(done[0]).parent)}")
    if failed:
        names = "、".join(f"「{n}」（{why}）" if why else f"「{n}」" for n, why in failed[:3])
        more = f"等 {len(failed)} 份" if len(failed) > 3 else ""
        bits.append(f"没存成：{names}{more}")
    return "；".join(bits)


def save_as(parent, items, *, say: Optional[Callable[[str], Any]] = None) -> str:
    """右键「另存为…」点下去那一下：问存到哪儿 → 取件拷贝 → 说结果。返回那一句（SYNC / 本机直接拷时是结果）。"""
    items = [it for it in (items or []) if isinstance(it, SaveItem) and it.usable()]

    def speak(text: str) -> None:
        if callable(say) and text:
            try:
                say(text)
            except RuntimeError:
                pass                       # 那一页 / 那张卡片已经被 Qt 收了

    if not items:
        said = "这一条没有可另存的文件。"
        speak(said)
        return said
    if len(items) == 1:
        target = ask_file(parent, suggested_name(items[0]))
        if not target:
            return ""
        dest = Path(target)
        _remember(str(dest.parent))

        def plan(item: SaveItem, source: str) -> Path:
            return _with_suffix(dest, source)
        folder = ""
    else:
        folder = ask_dir(parent, len(items))
        if not folder:
            return ""
        _remember(folder)
        taken: set = set()

        def plan(item: SaveItem, source: str) -> Path:
            from bll.exports import fresh_path

            base = Path(folder) / _with_suffix(Path(clean_name(item.name or Path(source).name)), source).name
            out = fresh_path(base)
            n = 2
            while str(out).lower() in taken:       # 这一批里两份同名：别让后一份盖掉前一份
                out = fresh_path(base.with_name(f"{base.stem}_{n}{base.suffix}"))
                n += 1
            taken.add(str(out).lower())
            return out

    if all(it.local() for it in items):
        # 全在本机：直接拷，不开库连接（库连不上也照样存得了）
        done, failed = _run(items, plan, None, lambda *_a: None)
        said = result_text(done, failed, folder)
        speak(said)
        return said

    from activity import upload_tasks
    from activity.file_fetch import page_of

    outcome: list = []

    def job(conn, report):
        done, failed = _run(items, plan, conn, report)
        return (done, failed), "", bool(done)

    def on_done(payload, note, _ok):
        if isinstance(payload, tuple) and len(payload) == 2:
            said = result_text(payload[0], payload[1], folder)
        else:
            # 没跑成（打不开数据库 / job 抛了）：UploadTask 那句「正在另存没做成：原因」换成「另存没做成：原因」
            from activity.file_fetch import plain_failure

            said = plain_failure(note, LABEL, "另存") or "另存没做成。"
        speak(said)
        outcome.append(said)

    try:
        upload_tasks.run_task(page_of(parent), job, label=LABEL, on_done=on_done)
    except Exception as exc:  # noqa: BLE001 - 起不了任务也要说一声
        _log(f"起不了另存任务: {exc!r}")
        said = "另存时出错了。"
        speak(said)
        return said
    if outcome:                                    # 当场跑完了（SYNC）
        return outcome[0]
    said = f"正在另存「{items[0].name}」……" if len(items) == 1 else f"正在另存 {len(items)} 份文件……"
    speak(said)
    return said


def add_entries(menu, entries) -> None:
    """往菜单里加几项 [(名字, 点不点得动, 点了做什么)]；「点了做什么」是一串同样的几项时摆成子菜单
    （整理页文件框的「发送到」，2026-12-07 第 9 条）。名字是空串的一项是分隔线。"""
    for name, enabled, run in entries or ():
        if not name:
            menu.addSeparator()
            continue
        if isinstance(run, (list, tuple)):
            sub = menu.addMenu(str(name))
            add_entries(sub, run)
            sub.setEnabled(bool(enabled) and bool(run))
            continue
        more = menu.addAction(str(name))
        more.setEnabled(bool(enabled))
        more.triggered.connect(lambda _c=False, fn=run: fn())


def popup(widget, global_pos, items, *, say: Optional[Callable[[str], Any]] = None, extra=(), before=()) -> None:
    """「另存为…」的右键菜单（文件框里的一行、对话里的文件卡片、附件）。没有可存的就灰着。
    `before`：摆在「另存为…」前面的几项（文件框的「预览」「发送到」，2026-12-07）；`extra`：接在后面的几项
    （文件框的「拿掉」「粘贴」，2026-11-24）。每一项都是 (名字, 点不点得动, 点了做什么)，写法见 `add_entries`。"""
    from PySide6.QtWidgets import QMenu

    items = [it for it in (items or []) if isinstance(it, SaveItem)]
    menu = QMenu(widget)
    menu.setObjectName("saveAsMenu")
    add_entries(menu, before)
    act = menu.addAction(ACTION if len(items) <= 1 else f"{ACTION}（{len(items)} 份）")
    act.setEnabled(any(it.usable() for it in items))
    act.triggered.connect(lambda _c=False: save_as(widget, items, say=say))
    add_entries(menu, extra)
    if not getattr(widget, "exec_menus", True):      # 离屏用例：建出来不 exec，记下给用例看
        widget.last_menu = menu
        return
    try:
        menu.exec(global_pos)
    finally:
        try:
            menu.deleteLater()
        except RuntimeError:
            pass
