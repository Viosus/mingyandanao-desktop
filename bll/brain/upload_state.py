"""「这台电脑正在上传哪一场录音」（2026-10-14，会话记录页与明言AI 共用）。

由来：用户 2026-10-14「这台电脑正在上传的状态还是要显示的」。明言AI 能删会话记录之后（`bll/ai/brain_tools.py`），
它看不到会话记录页上「这一场正从这台电脑上传」那个状态——那在页面对象的内存里（`activity/meetings_activity._uploading`），
而 AI 的工具在工作线程上跑、bll 不许 import ui / activity（铁律 9）。于是页面每次那个状态一变就交到这里一份，
AI 那一侧读这里：列会话记录、看一场时照实写「录音正在从这台电脑上传」，删那一场时照页面的规矩拦下（服务器上它这会儿
还没有录音，删了只会把一段正在传的录音弄坏，`meetings_activity._refuse_uploading` 同一个口径）。

口径：
- 只记「这台电脑上这个程序此刻正在传的那几场」（编号 + 是不是按了停止）；不落盘，程序退出就没了——本来就只对这一刻成立。
- 两句话（`UPLOADING_LINE` / `STOPPING_LINE`）只此一份：会话记录页的卡片、详情、拒动作那一句与明言AI 说的是同一句
  （原先写在 `ui/widgets/brain/visit_list.py`，同日挪来，那边转引）。
- 线程安全：页面在界面线程上写，AI 工具在工作线程上读。
"""

from __future__ import annotations

import threading

#: 正在从这台电脑上传的那一场（卡片、详情、拒动作、明言AI 同一句）
UPLOADING_LINE = "录音正在从这台电脑上传"
#: 按了「停止」、还没收完的那一场（会被删掉）
STOPPING_LINE = "正在停止上传，这场会被删掉"

_lock = threading.Lock()
_ids: frozenset = frozenset()
_stopping: frozenset = frozenset()


def publish(ids, *, stopping=()) -> None:
    """会话记录页交来「此刻正在传哪几场、其中哪几场按了停止」（整份替换）。"""
    global _ids, _stopping
    clean = frozenset(int(i) for i in (ids or ()) if isinstance(i, int) or str(i).isdigit())
    stop = frozenset(int(i) for i in (stopping or ()) if isinstance(i, int) or str(i).isdigit()) & clean
    with _lock:
        _ids, _stopping = clean, stop


def is_uploading(meeting_id) -> bool:
    try:
        mid = int(meeting_id)
    except (TypeError, ValueError):
        return False
    with _lock:
        return mid in _ids


def line_for(meeting_id) -> str:
    """这一场此刻的上传状态那一句；没在传返回空串。"""
    try:
        mid = int(meeting_id)
    except (TypeError, ValueError):
        return ""
    with _lock:
        if mid not in _ids:
            return ""
        return STOPPING_LINE if mid in _stopping else UPLOADING_LINE
