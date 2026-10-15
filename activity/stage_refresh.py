# -*- coding: utf-8 -*-
"""阶段角标、首页待办栏的阶段那几条、底栏统计：一阵子只在后台算一趟（2026-10-04 卡顿与瘦身 W04）。

为什么要有这个模块
------------------
2026-10-04 卡顿排查（F8-1 / F5-10 / F10-5）：每一次写库（导入、导出、删单、换号、AI 的写工具……
`notify_stage_changed` 全仓 28 处）之后，壳层 `_on_stage_changed` 都在**界面线程上**新连一次库、
跑 14 条语句（阶段 11 条 + 底栏统计 3 条）。公司云库一次连接 0.4～0.75 秒、一条语句 40～60 毫秒，
沙箱按 40/400 仿真量出来：**每写一次库，窗口僵 0.97 秒**；连着报五次就是 4.9 秒。
开机那一下更重：首页列文件夹之后紧跟着 `_refresh_stages()` 再连一次，300 毫秒后
`refresh_footer_stats` 又连第三次、把同样三条 COUNT 再跑一遍——窗口一出来就僵 2.3 秒。

做法
----
- 壳层 `_request_stage_refresh()` 收下所有「阶段变了」：一次只跑**一个**后台活（`StageRefreshWorker`），
  它跑着的时候又来了请求就记一笔「跑完再来一趟」——一阵子报多少次，最多两趟。
- 后台那一趟**一条连接**算完阶段与底栏统计，交回的是纯数据（`StageSnapshot`），控件一律在界面线程上改。
- **比已经摆上去的那份旧的结果直接扔掉**（序号比较）：同步调用（`_refresh_stages` / `refresh_footer_stats`，
  用例与设置页还在直接调）摆上去的数比后台那趟新，后台那趟晚回来也不许把它盖回去。
- 连不上库的中文原因（`DbUnavailable`）**原样带回来**，壳层照旧写到底栏上（诚实闸门不许丢）。

三条口径
--------
1. **线程以窗口为父**：关窗时 `closeEvent` 的 `child_threads_running` / `stop_child_threads` 已经覆盖它，
   `main._run_event_loop` 退出前再兜一次——不另进 `upload_tasks._LIVE`（那里的任务会被退出确认框说成
   「还没传完」，而这一趟只是几条 COUNT，不值得问人）。
2. **测试缝与上传任务同一个**（`upload_tasks.SYNC`）：为 True 时当场在调用线程上算完、照样摆上去，
   既有的同步用例一字不改；`--selftest` / `--shots` 同样当场算（自检逐页切完就退出，
   不许留一条还在跑的线程被析构）。
3. **不说话**：后台这一趟没有任何提示文字（铁律 12），连不上时说的话与原来同步那条一字不差。
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import Any, Optional

from PySide6.QtCore import QThread, Signal

from bll import errtext


@dataclass
class StageSnapshot:
    """后台那一趟交回来的纯数据（不含任何控件）。

    - `states`：`stage_states(conn)` 的结果；算不出来是 None（保持原样，不拿空状态去刷）。
    - `stats`：`order_stats_text(conn)`；算不出来是 None。
    - `unreachable`：连库时抛了 OSError（`DbUnavailable` 是它的子类）——`reason` 是原因原文。
    """

    states: Optional[list] = None
    stats: Optional[str] = None
    unreachable: bool = False
    reason: str = ""


def compute() -> StageSnapshot:
    """开一条连接，算阶段状态与底栏统计。**不碰任何控件**，哪个线程上都能调。

    出错口径与原先同步那条（`MainWindow._on_stage_changed`）一致：连库抛 OSError → 带回原因；
    连库抛别的 → 什么都不带（导航辅助不打断主流程，堆栈只进日志）；某一项算不出来 → 那一项是 None。
    """
    from bll.store import db

    try:
        conn = db.connect()
    except OSError as exc:
        return StageSnapshot(unreachable=True, reason=errtext.said(exc))
    except Exception as exc:  # noqa: BLE001 - 导航辅助失败不打断主流程
        print(f"[stage_refresh] 连库出错：{type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
        return StageSnapshot()
    snap = StageSnapshot()
    try:
        try:
            from bll.workflow.stages import stage_states

            snap.states = stage_states(conn)
        except Exception as exc:  # noqa: BLE001
            print(f"[stage_refresh] 阶段状态算不出：{type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
        try:
            from bll.store import stores

            snap.stats = stores.order_stats_text(conn)
        except Exception as exc:  # noqa: BLE001
            print(f"[stage_refresh] 底栏统计算不出：{type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001 - 关不上也不该把结果吞掉
            pass
    return snap


class StageRefreshWorker(QThread):
    """在后台跑一次 `compute()`，把 `(序号, StageSnapshot)` 交回界面线程。"""

    #: (这一趟的序号, StageSnapshot)
    done = Signal(int, object)

    def __init__(self, seq: int, parent: Any = None) -> None:
        super().__init__(parent)
        self.seq = int(seq)

    def run(self) -> None:  # noqa: D102
        try:
            snap = compute()
        except Exception as exc:  # noqa: BLE001 - 一条都不许让线程带着异常死掉
            print(f"[stage_refresh] 出错：{type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
            snap = StageSnapshot()
        self.done.emit(self.seq, snap)


def run_inline() -> bool:
    """这一趟要不要当场在调用线程上算（测试缝 / 自检 / 截图，见文件头口径 2）。"""
    if "--selftest" in sys.argv or "--shots" in sys.argv:
        return True
    try:
        from activity import upload_tasks
    except Exception:  # noqa: BLE001
        return False
    return bool(getattr(upload_tasks, "SYNC", False))
