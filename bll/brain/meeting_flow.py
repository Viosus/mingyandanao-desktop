# -*- coding: utf-8 -*-
"""「会话记录」页的说法与几道闸（2026-10-26 网页版第 1 期从 `activity/meetings_activity.py` 挪出来）。

电脑版会话记录页与网页版（`web/server/routers/brain_pages.py`）共用这一份：页面上的结果句、上传录音没成那句的开头怎么挑、
「重新生成复盘」不确定成没成之后按住多久、哪些场能生成 / 重新生成复盘。逐字照电脑版原来那几句，**改一句两边一起变**；
电脑版 `activity/meetings_activity.py` 里同名的常量与函数都从这里转引。口径（为什么这么判）写在那份文件里各处的注释与
`CLAUDE.md`「第二轮 S7 = P8b」那条，这里不抄第二份。

另有一样只给网页版的：`RerunHolds`——「不确定成没成」按住的那几场按 (账号, 记录) 记在服务端内存里（电脑版记在页面上）。

纯 bll：零 Qt。
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from bll.brain import present

LIST_LOADING = "正在从明言大脑取会话记录……"
LIST_FAILED = "会话记录没取回来："
STALE_FAILED = "刷新没成功（下面是上一次取回来的）："
#: 一场都没有：只说事实（原先接「在手机上录音……整理好就会出现在这里」）
NO_MEETINGS_TEXT = "没有你录的记录。"
NO_MATCH_TEXT = "没有符合筛选条件的记录。"
BACK_TEXT = "返回会话记录"
#: 确认框只留问题（铁律 12；2026-10-15 不可逆那半句也删了）
DELETE_CONFIRM_TITLE = "删掉这场录音？"
DELETE_CONFIRM_BODY = "删掉这场录音？"
DELETE_CONFIRM_OK = "删除"
DELETED_TEXT = "已删除这场录音。"
DELETING = "正在删除这场录音……"
DELETE_FAILED = "没删成："
PURPOSE_PROMPT = "这次是去做什么的？"
KIND_PROMPT = "这场对话是什么性质？"
#: 性质窗「清除」那颗键：只是名字（铁律 12）
KIND_CLEAR_LABEL = "清除"
CONTACT_PROMPT = "这场在和谁说？"
NO_CONTACTS_TEXT = "这个客户没有联系人。"
NO_CUSTOMER_FOR_CONTACT = "没有关联客户，指定不了联系人。"
CONTACTS_BUSY = "正在取这家客户的联系人……"
#: 挑客户 / 联系人 / 目的那几扇窗上「清掉」那颗键的名字（有值时才摆）
CLEAR_CUSTOMER_TEXT = "解除关联"
CLEAR_CONTACT_TEXT = "不指定联系人"
CLEAR_PURPOSE_TEXT = "清除标注"
CONTACTS_FAILED = "联系人没取回来："
FINISH_DONE = "已提交生成复盘。"
FINISH_BUSY = "正在提交生成复盘……"
FINISH_FAILED = "没提交成："
#: 「生成复盘」前那一问（C3）：录音超时已停的场，块可能还在手机上没传完（2026-10-15 只留问题）
FINISH_CONFIRM_TITLE = "现在就生成复盘？"
FINISH_CONFIRM_BODY = "现在就生成复盘？"
FINISH_CONFIRM_OK = "仍然生成"
#: 别的场点到（AI 那条路）只说结果（铁律 12）
FINISH_BLOCKED = "这一场现在生成不了复盘。"
#: 云端没有录音、生成不了（原因）
FINISH_NO_AUDIO_TEXT = "云端还没有这场的录音，生成不了复盘。"
#: 开着的那一场读回来「记录不存在」（C25）
DETAIL_GONE_TEXT = "这一场已经不在了。"
DETAIL_FAILED = "这一场没取回来："
#: 打开一场、还没取回来时那一句的样子（`{mid}` 是空位；网页版拿样子在浏览器上填）
DETAIL_LOADING = "正在取记录 #{mid}……"
AUDIO_BUSY = "正在下载录音……"
AUDIO_FAILED = "录音没下载下来："
ATTACHMENT_BUSY = "正在下载资料……"
ATTACHMENT_FAILED = "资料没下载下来："
#: 「加载更多」没取回来那句的开头
MORE_FAILED = "更早的记录没取回来："
#: 「加载更多」正在取的时候那颗键上的字（「我的」与团队共享两边同一句）
MORE_BUSY = "正在加载……"
#: 共享成功 / 撤回那句（结果）
SHARED_TEXT = "已共享给运营。"
SHARING = "正在共享给运营……"
UNSHARING = "正在撤回共享……"
SHARE_FAILED = "共享没改成："
#: 纪要：还没有 / 复制成了
MINUTES_NOT_READY_TEXT = "复盘还没生成，没有纪要。"
MINUTES_COPIED_TEXT = "纪要已复制。"
MINUTES_BUSY = "正在取纪要……"
MINUTES_FAILED = "纪要没取回来："
MINUTES_EMPTY_TEXT = "服务器返回的纪要是空的。"
TODO_FAILED = "待办没改成："

# ── 上传录音（2026-09-27 第二轮 S7）──
UPLOAD_LABEL = "上传录音"
UPLOAD_CANT_PREFIX = "上传不了录音："
UPLOAD_NO_FILE = "没有选录音文件，没上传。"
UPLOAD_NO_KIND = "没选录音类型，没上传。"
UPLOAD_ONE_AT_A_TIME = "已有一段录音在上传。"
UPLOAD_BUSY = "正在上传录音……"
UPLOAD_STOPPING = "正在停止上传……"
UPLOAD_STOP_ACTION = "停止"
UPLOAD_PICK_TITLE = "选一段录音文件"
UPLOAD_KIND_TITLE = "录音类型"
UPLOAD_KIND_PROMPT = "这段录音是："
UPLOAD_KIND_OPTIONS = (("in_person", "当面谈话"), ("phone", "电话录音"))
UPLOAD_DONE = "录音已上传并提交生成复盘。"
UPLOAD_FAILED_PREFIX = "录音没传成："
#: 录音已经在服务器上、只是提交生成复盘那一下没成（`cleanup == "kept"`）时说「没传成」是假话
UPLOAD_KEPT_PREFIX = "录音提交生成复盘没成："
UPLOAD_KEPT_UNSURE_PREFIX = "录音提交生成复盘成没成说不准："
#: 上传失败、重读那一场也没成（`unsure`）：录音到没到服务器说不准
UPLOAD_UNSURE_PREFIX = "录音传没传上去说不准："
UPLOAD_STOPPED_PREFIX = "已停止上传。"
UPLOAD_STARTED = "已开始上传录音"
#: 上传在跑时退出：只说正在做什么（2026-10-15）
UPLOAD_QUIT_TEXT = "正在上传录音，还没传完。"
UPLOAD_STOPPING_QUIT_TEXT = "正在停止上传录音。"
#: 网页版：浏览器把文件交到服务端那一段（整份收下之后才开始往明言大脑传）
UPLOAD_RECEIVING = "正在把录音交给网页版服务器……"

# ── 重新生成复盘（2026-09-27 第二轮 S7）──
#: 「不确定成没成」之后按住的下限（秒，**从发出去那一刻算**，2026-09-27 复核 #128）
RERUN_HOLD_MIN_S = 360.0
#: 确认框只留问题（2026-10-15：会重写 / 会重建那半句也删了）
RERUN_CONFIRM_TITLE = "重新生成复盘？"
RERUN_CONFIRM_BODY = "重新生成复盘？"
RERUN_CONFIRM_OK = "重新生成"
RERUN_BUSY = "正在重新生成复盘……"
RERUN_DONE = "复盘已重新生成。"
RERUN_FAILED_PREFIX = "复盘没生成成："
#: 超时 / 断连：服务器可能还在跑，不说失败、不给重试键；那一场的那颗键先按住几分钟（闸在代码里）
RERUN_UNSURE = "服务器太久没回应，不确定重新生成成没成，它可能还在跑。"
RERUN_OTHER_UNSURE = "重新生成时服务器太久没回应，不确定成没成，它可能还在跑。"
#: 按住的那几分钟里又点了「重新生成复盘」（不发：再发就是两轮一起跑同一场）
RERUN_MAYBE_RUNNING = "没有重新生成：上一次重新生成服务器没回话，可能还在跑。"
RERUN_LEFT = "没有接着重新生成复盘：查转写的时候你离开了这一场。"
RERUN_BLOCKED = "这一场现在重新生成不了复盘。"
RERUN_NOTE_NOT_READY = "电脑版重新整理不了笔记。"
#: 转写那一步就失败的场（复核 #213）：服务器上一段转写都没有就不发
RERUN_NO_TRANSCRIPT = "没有重新生成：转写那一步就失败了，服务器上没有这场的转写。"
RERUN_CHECKING = "正在看这场有没有转写……"
RERUN_WAIT_SAVE = "没有重新生成：这场有改动还在保存。"
RERUN_CHECK_FAILED = "没法判断能不能重新生成："

# ── 团队共享（2026-09-27 第二轮 S7；只有运营管理账号摆出来）──
SCOPE_MINE = "我的"
SCOPE_TEAM = "团队共享"
TEAM_NOT_ADMIN = "团队共享只有运营管理账号能看；这个账号不是管理员，这里只列你自己录的记录。"
TEAM_LOADING = "正在从明言大脑取团队共享的记录……"
TEAM_FAILED = "团队共享没取回来："
TEAM_EMPTY = "还没有销售共享出来的记录。"
TEAM_NO_MATCH = "没有符合关键词的共享记录。"
TEAM_MORE_FAILED = "更早的共享记录没取回来："
TEAM_DETAIL_FAILED = "这场共享记录没取回来："
#: 打开一场共享记录、还没取回来时那一句的样子（`{mid}` 是空位）
TEAM_DETAIL_LOADING = "正在取共享记录 #{mid}……"
TEAM_COPIED = "总结已复制。"
TEAM_COPY_EMPTY = "服务器返回的总结是空的，没有可复制的。"
BACK_TO_TEAM = "返回团队共享"

#: 「···」菜单上的字
MENU_VIEW = "查看"
MENU_LINK = "关联客户…"
MENU_COPY = "复制纪要"
MENU_DELETE = "删除这场录音"


def _get(m: Any, key: str, default: Any = None) -> Any:
    if m is None:
        return default
    if isinstance(m, dict):
        return m.get(key, default)
    return getattr(m, key, default)


def _s(v: Any) -> str:
    return str(v).strip() if isinstance(v, str) else ""


def rerun_quit_note() -> str:
    """重新生成复盘在跑时退出，确认框说的那句（只说正在做什么，2026-10-15）。"""
    return "正在重新生成复盘，还没做完。"


def rerun_hold_s(settings: Any = None) -> float:
    """重新生成「不确定成没成」之后，这一场的那颗键按住多少秒，**从发出去那一刻算**：
    `max(RERUN_HOLD_MIN_S, 2 × timeout.rerun_s)`（现读配置；读不出按下限——读不出也要按住，不能因此放开盲重试）。"""
    try:
        if settings is None:
            from bll.brain.settings import load_settings

            settings = load_settings()
        return max(RERUN_HOLD_MIN_S, 2.0 * float(settings.rerun_s))
    except Exception:  # noqa: BLE001 - 见上
        return RERUN_HOLD_MIN_S


def rerun_maybe_ran(err: Any) -> bool:
    """重新生成回来的这个错说明不了「没跑」：超时、断连里请求可能已经到了服务器的那种（`maybe_sent`），
    外加网关超时 504（nginx 先切断，服务器照样跑完提交）。这几种一律说「不确定」、按住，不说失败、不给重试。"""
    if getattr(err, "status", 0) == 504:
        return True
    return getattr(err, "kind", "") in ("timeout", "offline") and bool(getattr(err, "maybe_sent", True))


def upload_failed_lead(err: Any) -> str:
    """上传没成那句的开头：录音已经在服务器上的（kept）说提交没成 / 说不准，到没到说不准的（unsure）说说不准，
    其余才说「录音没传成」——照「没传成」再传一遍就是两场同样的录音。"""
    if getattr(err, "cleanup", "") == "kept":
        return UPLOAD_KEPT_UNSURE_PREFIX if getattr(err, "maybe_sent", False) else UPLOAD_KEPT_PREFIX
    if getattr(err, "unsure", False):
        return UPLOAD_UNSURE_PREFIX
    return UPLOAD_FAILED_PREFIX


#: 选录音类型那扇窗上那一行的样子（`{name}` 是空位；网页版拿样子在浏览器上填）
UPLOAD_KIND_NOTE = "文件：{name}"


def more_text(total: Optional[int]) -> str:
    """「加载更多」那颗键上的字（知道一共几场就带上；「我的」与团队共享两边同一句）。"""
    return f"加载更多（共 {total} 场）" if total is not None else "加载更多"


def upload_kind_note(filename: Any) -> str:
    """选录音类型那扇窗上的一行：传的是哪个文件（对象名；文件名过 `plain()`，路径不摆）。"""
    name = present.plain(Path(str(filename or "")).name)
    return UPLOAD_KIND_NOTE.format(name=name) if name else ""


def finish_block_reason(m: Any) -> str:
    """「生成复盘」这一下为什么做不了；做得了返回空串（闸在发请求之前，服务器不拦「录音超时已停」）。"""
    from bll.brain.meeting_view import can_finish

    if not can_finish(m):
        return FINISH_BLOCKED
    if _get(m, "has_audio") is not True:
        return FINISH_NO_AUDIO_TEXT
    return ""


def finish_needs_confirm(m: Any) -> bool:
    """生成之前要不要问一句（C3）：导入的场整份一次传上来、没有手机上的块，不问；别的问。"""
    from bll.brain.meeting_view import is_imported

    return not is_imported(m)


def rerun_block_reason(m: Any) -> str:
    """「重新生成复盘」先看这一场本身（笔记、只存手机、状态不对）；按住 / 正在跑 / 改动在保存由页面另判。"""
    from bll.brain.meeting_view import is_note

    if is_note(m):
        return RERUN_NOTE_NOT_READY
    if _s(_get(m, "share_state")) == "local" or _s(_get(m, "status")) not in ("analyzed", "failed"):
        return RERUN_BLOCKED
    return ""


def rerun_result(result: Any) -> Tuple[str, str]:
    """重新生成回了全量：status=failed 也是 200，那是失败（原因照服务器说）；其余成了。回 (话, 语气)。"""
    if _s(_get(result, "status")) == "failed":
        from bll.brain.meeting_view import FAILED_NO_REASON_TEXT

        return RERUN_FAILED_PREFIX + (present.plain(_get(result, "fail_reason")) or FAILED_NO_REASON_TEXT), "warn"
    return RERUN_DONE, "info"


def contact_options(customer: Any) -> Tuple[list, Dict[int, str]]:
    """挑联系人那扇窗的选项：[(编号, 「姓名 · 职务 · 电话」)]，外加 编号 → 结果句里用的名字。"""
    options = []
    labels: Dict[int, str] = {}
    for c in _get(customer, "contacts") or []:
        cid = _get(c, "id")
        if not isinstance(cid, int) or isinstance(cid, bool):
            continue
        cname = present.plain(_get(c, "name"))
        parts = [cname or f"联系人 #{cid}"]
        for extra in (present.plain(_get(c, "role")), present.plain(_get(c, "phone"))):
            if extra:
                parts.append(extra)
        label = " · ".join(parts)
        labels[cid] = cname or label
        options.append((cid, label))
    return options, labels


#: 本场信息里改了一样之后那一句（结果）。键 = 改的是哪一样；值：(清掉时那句, 改成某个值时那句的模板)
_PATCH_SAID = {
    "customer": ("已解除关联。", "已关联到「{v}」。"),
    "contact": ("已改成不指定联系人。", "联系人已改成「{v}」。"),
    "purpose": ("目的已清除。", "目的已改成「{v}」。"),
    "kind": ("对话性质已清除。", "对话性质已改成「{v}」。"),
}
PATCH_WHAT = {"customer": "客户", "contact": "联系人", "purpose": "目的", "kind": "对话性质"}


def patch_said(field: str, shown: Optional[str]) -> str:
    """改好了那一句：`shown` 是 None = 清掉了，否则是给人看的那个值（已过 plain）。"""
    cleared, tmpl = _PATCH_SAID[field]
    return cleared if shown is None else tmpl.format(v=shown)


def patch_busy(field: str) -> str:
    return f"正在保存{PATCH_WHAT[field]}……"


def patch_failed(field: str) -> str:
    return f"{PATCH_WHAT[field]}没改成："


def filter_note(cid: Any, name: Any) -> str:
    """列表头上「只看某家」那一行（客户名过 plain）。"""
    shown = present.plain(name) or f"客户 #{cid}"
    return f"只看「{shown}」"


def filter_empty(cid: Any, name: Any) -> str:
    """只看某家、这家名下一场都没有时那一句（事实）。"""
    shown = present.plain(name) or f"客户 #{cid}"
    return f"「{shown}」名下还没有你录的记录。"


def list_in_segments(c: Any, cid: Optional[int], want: int, cap: int, first: Any = None) -> Any:
    """会话记录要的比服务器一次给的多：分几段取完再拼（offset 0、cap、2cap……，C20）。两段之间服务器上可能又多了一场，
    下一段开头就和上一段重了——按编号去重；某一段没取满（后面没有了）就停。总数取最后一段回的那个。
    `first`：头那一段已经取过了，拿来当第一段，不再取一遍。电脑版（`_list_in_segments`）与网页版共用。"""
    from bll.brain.models import MeetingPage

    items: list = []
    seen: set = set()
    total: Optional[int] = None
    offset = 0
    while offset < want:
        n = min(cap, want - offset)
        if first is not None and offset == 0:
            page = first
        else:
            page = c.list_meetings(customer_id=cid, limit=n, offset=offset)
        got = list(getattr(page, "items", None) or [])
        total = getattr(page, "total", None)
        for m in got:
            key = _get(m, "id")
            if key in seen:
                continue
            seen.add(key)
            items.append(m)
        if len(got) < n:
            break
        offset += n
        if total is not None and offset >= int(total):
            break
    return MeetingPage(items=items, total=total)


def archive_in_segments(c: Any, cid: Optional[int], want: int, cap: int) -> Any:
    """团队共享要的比服务器一次给的多（200 一段）：同 `list_in_segments`，键是 `meeting_id`。"""
    from bll.brain.models import ArchivePage

    items: list = []
    seen: set = set()
    total: Optional[int] = None
    offset = 0
    while offset < want:
        n = min(cap, want - offset)
        page = c.list_archive(customer_id=cid, limit=n, offset=offset)
        got = list(getattr(page, "items", None) or [])
        total = getattr(page, "total", None)
        for m in got:
            key = _get(m, "meeting_id")
            if key in seen:
                continue
            seen.add(key)
            items.append(m)
        if len(got) < n:
            break
        offset += n
        if total is not None and offset >= int(total):
            break
    return ArchivePage(items=items, total=total)


class RerunHolds:
    """「不确定成没成」按住的那几场（网页版：按 (账号, 记录) 记在服务端内存里，进程重启就没了）。

    电脑版 `MeetingsActivity._hold_rerun` 那一套的同一套口径：从发出去那一刻按住 `rerun_hold_s()` 秒；到点、
    或者读回来的状态和发出去那一刻不一样了（服务器那一轮跑完了）才放开；发的时候不知道状态（空串）的只等到点。
    """

    def __init__(self, clock=time.monotonic) -> None:
        self._held: Dict[Tuple[str, int], Tuple[float, str]] = {}
        self._lock = threading.Lock()
        self._clock = clock

    def hold(self, account: str, mid: int, started: float, status0: str) -> None:
        with self._lock:
            self._held[(account, int(mid))] = (float(started), str(status0 or ""))

    def held(self, account: str, mid: Optional[int], hold_s: Optional[float] = None) -> bool:
        if mid is None:
            return False
        key = (account, int(mid))
        hold = rerun_hold_s() if hold_s is None else float(hold_s)
        with self._lock:
            got = self._held.get(key)
            if got is None:
                return False
            if self._clock() - got[0] >= hold:
                self._held.pop(key, None)
                return False
            return True

    def release_if_changed(self, account: str, items: Any) -> None:
        """读回来的那几场里，状态和发出去那一刻不一样了的放开。"""
        with self._lock:
            if not self._held:
                return
            for m in items or []:
                mid = _get(m, "id")
                if not isinstance(mid, int) or isinstance(mid, bool):
                    continue
                got = self._held.get((account, mid))
                if got is not None and got[1] and _s(_get(m, "status")) != got[1]:
                    self._held.pop((account, mid), None)

    def release(self, account: str, mid: int) -> None:
        with self._lock:
            self._held.pop((account, int(mid)), None)
