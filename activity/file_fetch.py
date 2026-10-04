# -*- coding: utf-8 -*-
"""打开 / 预览 / 右键打开一份文件：取件挪到后台线程，取回来再回到界面线程打开（2026-10-04 卡顿与瘦身 W05）。

为什么要有这个模块
------------------
审计实测（40 ms / 语句、400 ms / 新连接）：资源页双击一份文件、右键「打开所属文件」、交付页双击
导出记录，全都在**界面线程**上 `db.connect()` + `blobs.materialize`——缓存命中也要僵 0.44～0.65 秒，
库连不上僵 8 秒，缓存没命中时整份文件在界面线程上从 OSS 下载（13 MB 图纸在 2～10 MB/s 的线路上
就是 1.3～7 秒「点了没反应」）。格式页「从这一单的文件里选」早就照 `activity/upload_tasks.run_task`
挪到了后台（`format_activity._fetch_order_file`），资源页、交付页、表格右键一直没跟上。
这里把那一套收成一个公共件，三处共用，**别各写一份**（同 `pdf_scale.is_scale_pair` 那条教训）。

用法
----
::

    from activity.file_fetch import fetch_then

    def ready(path, note, extra):          # 界面线程上调；path 一定是本机一个能打开的路径
        ok, said = open_file(path)
        return f"{note} {said}".strip() if note else said

    fetch_then(self, row, ready, say=self._hint.setText, name="合同.pdf")

- `target`：一条 files 行（要带 `id`）、一个 file_id，或一个 `resolve(conn) -> (行或 None, 原因)`
  （右键菜单那几种表：按任务单 / 核对发现……找它所属的文件，**查库也放在后台**）；
- 取件口径仍只有 `blobs.materialize` 那一处（云端为真、缓存按对象键、读取路径零写库）。
  **不在调用方先拿行里的列去看缓存**（计划里否掉了：行里的 `sha256 / oss_key` 可能是旧的，
  `_full_row` 以库为准的那道合并就是为这个写的）；
- `prepare(path)`：取回来之后、回到界面线程之前在**工作线程**上做的事（Word 预览先抽文字）；
- `on_ready(path, note, extra) -> 一句话`：界面线程上打开（弹预览窗、跳 Excel 页、交给系统程序）。
  返回的那句话由这里交给 `say`；取不回来时 `on_ready` 不被调，`say` 拿到的是原因
  （materialize 的说明、`DbUnavailable` 的中文原因原样到这里，铁律 6 与「诚实闸门」）。

三条规矩
--------
1. **同一份文件正在取，再双击一次不另起一趟**（`_IN_FLIGHT`，按 file_id；右键那种按调用方给的 `key`）：
   两次取件同时往同一个缓存 `.part` 里写，是把一份好文件写坏的最短路径。取件结束（成没成）一律清掉，
   挂在 `done / failed` 收尾处，另在 `finished` 上兜一次。它这一趟还是最新的那一次就什么都不做；
   中间被别的打开顶掉过（先 A、再 B、再 A），就把这一趟认回来——取回来打开的是最后要的那一份
   （2026-10-04 复核：原先第三下直接丢掉，A 取回来又因为被 B 顶掉而不打开，人点了等于没点）。
2. **被后来的打开顶掉的那一次，取回来也不再弹窗**（每个页面一个代号 `_file_fetch_gen`）：先双击了一份
   大图纸、等不及又双击了另一份，第一份几秒后才取回——这时再弹一个预览窗盖在第二份上，人只会更糊涂。
   被顶掉的那一次缓存照样落盘（下次秒开），只是不打开、不说话。**离开那一页也算顶掉**
   （资源页、交付页的 `on_leave` 调 `supersede`）：人已经切去对话页了，几秒后取回的 Excel 不该把他
   拽去编辑页、PDF 不该弹在别的页上。**程序正在退出时**（`brain_tasks.quitting()`）取回来的一律
   不打开、不说话——关完窗还弹一个模态预览窗，进程就退不掉了（2026-10-04 复核）。
3. **测试缝只有 `upload_tasks.SYNC` 一个**：为 True 时任务在调用它的线程上当场跑完，`fetch_then` 返回的
   就是打开之后那句话（既有用例读的正是它）；真在线程上跑时返回「正在取回…」并写进提示条——那是状态，
   不是提示（铁律 12）；进度画在底栏那枚环上（`progress_sink`，与上传共用）。

弹出来的预览窗、菜单用完要 `deleteLater`（同一轮 F6-5：每看一张手机照片就留下约 48 MB 不还），
那是各个 `on_ready` 自己的事，这里只管取件。
"""

from __future__ import annotations

import sys
import traceback
from pathlib import Path
from typing import Any, Callable, Optional

#: 底栏那枚环旁边写的动词（`UploadTask.progress` 第四格），与格式页取件同一个说法
LABEL = "正在取回文件"

#: 正在取的那几份（file_id，或右键那种调用方给的 key）→ 这一趟取回来交给谁：
#: `{"owner", "gen", "on_ready", "speak"}`。只在界面线程上读写。同一份正在取时又被要了一次
#: （先 A、再 B、再 A），这里换成最后那一次的代号与打开动作——取回来按最后要的那一次打开（规矩 2）
_IN_FLIGHT: dict = {}

#: 没带库里编号的行（同 `files_open.local_path_for` 那句）
NO_ID = "这条记录没有带库里的编号，没法按云端取件。"


def _log(msg: str) -> None:
    print(f"[file_fetch] {msg}", file=sys.stderr, flush=True)


def busy_keys() -> frozenset:
    """正在取的那几份（测试与自检用）。"""
    return frozenset(_IN_FLIGHT)


def plain_failure(said: str, label: str, subject: str) -> str:
    """把 `UploadTask.failed` 那句（「{label}没做成：原因」/「{label}时出错了。」）换成以 `subject` 开头的说法。

    `label` 是底栏环旁边的动词（「正在取回文件」），直接拼成「正在取回文件没做成」读不通；
    原因那半句（`DbUnavailable` 的中文原因）一个字不动。认不出的原样返回。
    """
    said = str(said or "")
    head = f"{label}没做成："
    if said.startswith(head):
        return f"{subject}没做成：{said[len(head):]}"
    if said == f"{label}时出错了。":
        return f"{subject}时出错了。"
    return said


def _name_of(row: Optional[dict]) -> str:
    if not isinstance(row, dict):
        return ""
    for key in ("file_name", "name"):
        value = str(row.get(key) or "").strip()
        if value and value != "未提供":
            return value
    for key in ("archive_path", "src_path"):
        raw = str(row.get(key) or "").strip()
        if raw:
            return Path(raw.replace("\\", "/")).name
    return ""


def _next_generation(owner: Any) -> int:
    try:
        gen = int(getattr(owner, "_file_fetch_gen", 0) or 0) + 1
        setattr(owner, "_file_fetch_gen", gen)
        return gen
    except (AttributeError, TypeError, RuntimeError):
        return 0


def supersede(owner: Any) -> None:
    """这一页上还在取的那几份，取回来都不再打开（页面 `on_leave` 调，见规矩 2）。缓存照样落盘。"""
    _next_generation(owner)


def quitting() -> bool:
    """程序是不是正在退出（`MainWindow.closeEvent` 打开的那面旗）。取回来、导完了都别再弹窗、别再连库刷新。"""
    try:
        from activity import brain_tasks

        return bool(brain_tasks.quitting())
    except Exception:  # noqa: BLE001 - 查不了就当没在退出（照旧打开），不能因为这一句把打开拦掉
        return False


def _current_generation(owner: Any) -> int:
    try:
        return int(getattr(owner, "_file_fetch_gen", 0) or 0)
    except (AttributeError, TypeError, RuntimeError):
        return 0


def page_of(widget: Any) -> Any:
    """沿父控件往上找挂着 `progress_sink` 的那一页（壳层注进来的）；找不到就用它自己。

    表格右键菜单只认得那张表，进度圈与「被顶掉」的代号要记在页面上，几张表才是同一套。"""
    w = widget
    for _ in range(64):
        if w is None:
            break
        if callable(getattr(w, "progress_sink", None)):
            return w
        try:
            w = w.parent()
        except (AttributeError, RuntimeError):
            break
    return widget


def fetch_then(owner: Any, target: Any,
               on_ready: Callable[[str, str, Any], Optional[str]], *,
               say: Optional[Callable[[str], Any]] = None,
               name: str = "",
               label: str = LABEL,
               prepare: Optional[Callable[[str], Any]] = None,
               key: Any = None,
               resolve_progress: bool = False) -> str:
    """后台取件，取回来在界面线程上调 `on_ready(path, note, extra)`。返回一句中文（见文件头规矩 3）。

    `owner`：页面（进度圈、代号记在它身上）；`say`：把话写到哪儿（一般是提示条的 `setText`）。
    同一份正在取、而且这一趟还是最新要的那一次时返回空串、什么都不做（规矩 1）。
    `resolve_progress=True`（2026-10-04 W11，核对页双击一条发现）：`resolve` 自己在工作线程上取件
    （它还要用同一条连接查页码、重扫表格），这时按 `resolve(conn, progress)` 调，`progress(已传, 总)`
    画底栏那枚环；缺省 False，既有调用方仍按 `resolve(conn)` 调，一个字不变。
    """
    from activity import upload_tasks

    def speak(text: str) -> None:
        if not callable(say):
            return
        try:
            say(text)
        except RuntimeError:
            # 取回来时那张表 / 那一页已经被 Qt 收了（关窗、换页重建）：话没处说就算了
            pass

    resolver: Optional[Callable[[Any], tuple]] = None
    row: Optional[dict] = None
    if callable(target) and not isinstance(target, dict):
        resolver = target
        flight = key if key is not None else ("resolve", id(target))
    else:
        if isinstance(target, dict):
            row = dict(target)
        elif target is not None:
            try:
                row = {"id": int(target)}
            except (TypeError, ValueError):
                row = None
        if row is None or row.get("id") is None:
            # 回不了库就取不了件；同 files_open.local_path_for，不退回看本机那两列
            speak(NO_ID)
            return NO_ID
        try:
            fid = int(row["id"])
        except (TypeError, ValueError):
            speak(NO_ID)
            return NO_ID
        flight = key if key is not None else fid
    shown = str(name or _name_of(row) or "")

    status = f"正在取回「{shown}」……" if shown else "正在取回文件……"
    running = _IN_FLIGHT.get(flight)
    if running is not None:
        # 规矩 1：同一份正在取，不另起一趟
        if running["owner"] is owner and running["gen"] == _current_generation(owner):
            return ""                              # 这一趟本来就是最新要的那一次：这一下不算
        # 中间被别的打开顶掉过（先 A、再 B、再 A）：把这一趟认回来，取回来按这一次的打开动作打开
        running.update(owner=owner, gen=_next_generation(owner), on_ready=on_ready, speak=speak)
        speak(status)
        return status
    state: dict = {"owner": owner, "gen": _next_generation(owner), "on_ready": on_ready, "speak": speak}
    _IN_FLIGHT[flight] = state

    def _release() -> None:
        if _IN_FLIGHT.get(flight) is state:
            del _IN_FLIGHT[flight]

    def job(conn, report):
        from bll.store import blobs

        the_row = row
        if resolver is not None:
            if resolve_progress:
                got = resolver(conn, lambda sent, total: report(sent, total, shown))
            else:
                got = resolver(conn)
            the_row, why = (got if isinstance(got, tuple) and len(got) == 2 else (got, ""))
            if not isinstance(the_row, dict):
                return None, str(why or "这一条没有关联到任何文件。"), False
            if the_row.get("id") is None:
                # 不落库的那种（按框核对的发现）：行里那条就是磁盘上的实路径，不取件
                path = str(the_row.get("src_path") or "")
                if not path or not Path(path).is_file():
                    return None, "文件已经不在了。", False
                extra = _prepared(path)
                return (path, extra), "", True
        fn = blobs.materialize                     # 调用那一刻才取，用例 monkeypatch 得进来
        label_name = shown or _name_of(the_row)
        path, note = fn(conn, the_row, **upload_tasks.progress_kwargs(fn, report, label_name))
        path = str(path or "")
        if not path:
            return None, str(note or ""), False
        return (path, _prepared(path)), str(note or ""), True

    def _prepared(path: str) -> Any:
        if prepare is None:
            return None
        try:
            return prepare(path)
        except Exception as exc:  # noqa: BLE001 - 预处理失败只当没做，打开那一步自己会如实说
            _log(f"预处理失败 {path}: {exc!r}")
            return None

    outcome: list = []

    def on_done(payload, note, _ok):
        _release()
        if quitting():
            return                                 # 规矩 2：程序正在退出，取回来也不打开、不说话
        if _current_generation(state["owner"]) != state["gen"]:
            return                                 # 规矩 2：被后来的那一次顶掉了 / 人离开了那一页
        say_now = state["speak"]
        if not isinstance(payload, tuple) or not payload or not payload[0]:
            # 没跑成时 payload 是 []（run_task 的口径），note 是 UploadTask.failed 的那句
            said = plain_failure(note, label, "取文件") if isinstance(payload, list) else str(note or "")
            said = said or "这份文件已经不在了。"
            say_now(said)
            outcome.append(said)
            return
        path, extra = payload
        try:
            said = str(state["on_ready"](path, str(note or ""), extra) or "")
        except Exception as exc:  # noqa: BLE001 - 堆栈只进日志，界面给人话（铁律 6）
            _log(f"打开失败 {path}: {exc!r}")
            traceback.print_exc(file=sys.stderr)
            said = "打开这份文件时出错了。"
        if said:
            say_now(said)
        outcome.append(said)

    try:
        task = upload_tasks.run_task(owner, job, label=label, on_done=on_done)
    except Exception as exc:  # noqa: BLE001 - 起不了任务也不能把这份文件永远卡在「正在取」
        _release()
        _log(f"起不了取件任务: {exc!r}")
        said = "取文件时出错了。"
        speak(said)
        return said
    try:
        task.finished.connect(lambda *_a: _release())   # 兜底：done / failed 都没来时
    except (AttributeError, RuntimeError):
        pass
    if outcome:                                    # 当场跑完了（SYNC）
        return outcome[0]
    speak(status)
    return status


def export_in_cloud(conn: Any, path: Any) -> bool:
    """刚导出、刚登记的那份产物上没上成云（`stores.register_export` 上云失败只进日志、不抛）。

    在**工作线程**上、用任务手上那条连接查：`files` 里按这条路径登记的最新一行有没有 `oss_key`。
    原先导出台账一律说「已登记并上云」——上云没成时那是一句假话（2026-10-04 W05）。查不出按没上云说。"""
    try:
        row = conn.execute("SELECT oss_key FROM files WHERE src_path = ? ORDER BY id DESC LIMIT 1",
                           (str(path),)).fetchone()
    except Exception as exc:  # noqa: BLE001 - 只是为了说准一句话，查不出不该拖黄导出
        _log(f"查导出产物有没有上云失败 {path}: {exc!r}")
        return False
    if row is None:
        return False
    try:
        key = row["oss_key"]
    except (IndexError, KeyError, TypeError):
        key = row[0]
    return bool(str(key or "").strip())


def dispose(dialog: Any) -> None:
    """用完的弹窗 / 菜单交给 Qt 收（`deleteLater`）；exec 期间已经被 Qt 收掉的不报错（PySide2 实见）。"""
    if dialog is None:
        return
    try:
        dialog.deleteLater()
    except RuntimeError:
        pass
