# -*- coding: utf-8 -*-
"""「会话记录」页（页面 key = meetings，2026-09-25 改版 P8a 第二波）。

数据在哪
--------
销售在手机上录的现场录音、导入的通话录音、记的笔记，连同服务器转写、整理出来的纪要与复盘，
都在明言大脑手机版的服务器上（服务器路由叫 meeting）。电脑版**不另存一份**：每次进页现取，
动作（关联客户、改目的、共享、删除、勾待办、生成复盘）都直接写回服务器，手机上同一时刻看得到。
服务器只给看**自己录的**（admin 也一样，契约 v0.10.5）。

这一版不做的三样（归 P8b），问到了要说实话
------------------------------------------
上传录音、管理员「团队共享」视图、「重新生成复盘」。所以标题行没有「上传录音」、没有
「我的 / 团队共享」切换，详情动作行没有「重新生成复盘」；`apply_params` 收到 `{"team": True}`
或 `{"focus": "upload"}` 回一句「这一版还没做」，不假装打开了。「生成复盘」照做——只对
「录音超时已停 + 云端有录音」的那种，调 `finish_meeting`。

页面结构
--------
页内一个 `QStackedWidget`：列表（`ui/widgets/brain/visit_list.VisitList`，得到那种录音笔记卡、
按月份分组、电话子记录缩进）与详情（`ui/widgets/brain/visit_detail.VisitDetail`）。
**状态文字只在一处说**：列表、详情各一个 `StatePanel`（正在取 / 没取回来 / 要先登录 / 空的 /
动作的结果），别处不另摆一句同样意思的话。「列不出」绝不说成「没有」——连不上、超时、401、
本进程断网时说原因，不说「还没有记录」。

后台任务（四条规矩见 `activity/brain_tasks.py` 文件头）
------------------------------------------------------
- 每次访问服务器都是一个 `BrainTask`（线程里建 client），`client_factory` 可注入（测试给假的）；
- **读取结果按代次丢弃**（列表、详情、转写、补充资料、挑联系人各一个 `ReadGeneration`），
  **写入结果不丢**（改关联、共享、删除、勾待办、生成复盘：成没成都要告诉人）；
- 收尾（放开「加载更多」、停转圈）挂在 `finished` 上。

轮询
----
页面看得见、并且已加载的记录里有「转写中」（或开着的那一场在转写中），就每隔
`meetings.poll_interval_s` 秒刷新一次（列表 + 开着的那一场）；`on_leave` 与 `hideEvent` 时停。
同一轮盯了 `meetings.poll_max_minutes` 分钟还没转完就停下并说清楚，人点「刷新」再接着盯；
离开再回来算新的一趟，重新计时接着盯（不一声不响地停着）。
取的时候碰上重试也没用的错（要登录、没权限、地址没配 / 不在授权名单、本进程断网）轮询当场停，
不再每隔几秒打一次；超时、连不上这类临时的照盯。下一次取成了再接着盯。
参数每次现读（铁律 4）。

复核之后补的几条口径（2026-09-25 P8a 复核，别退回去）
------------------------------------------------------
- **账号换没换看两样**：先比会话指纹，一样就什么都不做（设置页每次露面都会调一次
  `on_identity_changed`，照旧清空就是「进一次设置页，会话记录就被重置」）；指纹变了，也只有
  **新旧两个账号名都不为空并且不同**才清空。本机身份失效（账号名为空）不是换了人：数据留着，
  状态条上说原因、给「去设置登录」；同一个人登录回来接着刷新。
- **写操作的结果压过读取**：删除、改关联 / 目的 / 性质 / 联系人、共享、勾待办、生成复盘——
  发出去时这一场记一个写序号，回来的不是最新那一次就只说结果、不上屏；写的前后都作废之前发出去的
  读取，写完安静地重取一次（列表只在写成时重取）。写在路上时读回来的那一场按原样留着，等写回来再取。
  删掉的场记进本地的已删名单，读回来的结果里一律滤掉，直到删之后发出去的读取确认它也没了。
- **`notice` 参数**（客户页「建档并关联」之后跳过来带的那句话）：说在当前视图的状态条上；
  和 `meeting_id` 一起给时，打开那一场之后再说。它和「正在取」「没取回来」并排说，不互相吃掉。
- 服务器的文字（主题、客户名、文件名……）一律先过 `present.plain()`，标签一律按纯文字摆。

第二轮复核之后补的几条（2026-09-25，别退回去）
--------------------------------------------
- **服务器列表一次最多给 500 场**（`routers/meetings.py`：limit 1～500，超了回 400 并把参数名
  limit 原样说出来）。页面算出来的 limit 一律不超过 `MEETINGS_LIMIT_MAX`：手上超过 500 场时，
  安静重取只取头 500 场、按编号并进手上那份（排在它们后面的留着，没重读）；「加载更多」撞上
  顺序变了要整段重取、又超过 500 场时，分几段取（offset 0、500……）再拼（C1 / C20）。
  **只换头有个前提：后面那一截没动过**（第三轮核验者复现）。服务器总数的变化要正好等于头那一段里
  「新冒出来的 − 不见了的」；对不上（手机上删了没重读的那一截里的场）还只换头，手上的条数就和服务器
  对不上，下一次「加载更多」按错位的 offset 拼上、静默跳过真存在的场。对不上就在同一趟里把后面的也
  分段重读完（`_list_head_checked`）。
- **忙碌提示记着挂在哪一处、是谁挂的**（tag）：结果说在人此刻看的那一处，收尾挂在 `finished` 上
  只摘自己那一句——人中途从列表点进了那一场，列表上那句「正在……」也有人摘（C21）。
- **「录音超时已停」的场只在手机上补传完才该生成复盘**：电脑版不知道手机上还有没有没传完的块，
  所以「生成复盘」前先问一句（C3）；这种场与转写中的场也不给播放（C2，判据在
  `visit_list.play_block_reason`，列表与详情共用）。
- **人不在的时候说的话，下一趟接着说**：写的结果回来时页面已经离开（或者单独窗口关了），那句话
  留到下一次进页才摘（C8 / C37 / C38：壳层开窗补调 `on_enter`、关窗补调 `on_leave`）。删掉的正好是
  列表里最后一场、回来时手上一场都没有，进页那次取数不安静，也不许顺手把这句清掉（`keep_note`）。
- **「这一场已经不在了」只对手上有过这一场的说**（C25）：第一次打开就读回「记录不存在」的（编号带错了），
  照原来的说法「记录 #N 没取回来：记录不存在」并给「重试」。

播放录音：`download_audio` 下到本机缓存，再交给 `bll.files_open.open_file` 用电脑上的播放器开
——**不用 QtMultimedia**（Qt5 / Qt6 两套 API 不兼容、Qt6 的 FFmpeg 后端太重、播放器带不了令牌请求头）。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from PySide6.QtCore import QElapsedTimer, Qt, QTimer
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from activity._base import PageActivity
from activity.brain_tasks import BrainTask, ReadGeneration
from bll.brain import present
from bll.brain.errors import BrainError
from bll.brain.models import MeetingPage
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.arrow_marks import arrow_icon
from ui.widgets.brain.choice_chips import ChoiceChips
from ui.widgets.brain.choice_dialog import ChoiceDialog
from ui.widgets.brain.customer_pick_dialog import CustomerPickDialog
from ui.widgets.brain.state_panel import StatePanel
from ui.widgets.brain.visit_detail import TAB_LABELS, VisitDetail
from ui.widgets.brain.visit_info_dialog import (
    ACTION_CONTACT,
    ACTION_CUSTOMER,
    ACTION_DELETE,
    ACTION_KIND,
    ACTION_PURPOSE,
    ACTION_SHARE,
    VisitInfoDialog,
    share_block_reason,
)
from ui.widgets.brain.visit_list import VisitList, is_note, play_block_reason
from ui.widgets.line_icons import IconButton

# ── 页面上的字 ────────────────────────────────────────────────────────────

SEARCH_PLACEHOLDER = "搜索主题 / 标签 / 客户 / 联系人 / 目的"
LIST_LOADING = "正在从明言大脑取会话记录……"
LIST_FAILED = "会话记录没取回来："
STALE_FAILED = "刷新没成功（下面是上一次取回来的）："
EMPTY_TEXT = ("明言大脑里还没有你录的记录。在手机上录音、导入通话录音或记笔记，"
              "整理好就会出现在这里（和手机上是同一份）。")
NO_MATCH_TEXT = "没有符合筛选条件的记录，换个关键词或状态看看。"
BACK_TEXT = "返回会话记录"
TEAM_NOT_READY = ("团队共享这一版还没做：电脑版现在只列你自己录的记录（服务器也只给看自己的）。"
                  "销售共享出来的录音，先到运营后台网页的共享区看。")
UPLOAD_NOT_READY = "上传录音这一版还没做：录音请在手机上录和传，传上去整理好就会出现在会话记录里。"
DELETE_CONFIRM_TITLE = "删掉这场录音？"
DELETE_CONFIRM_BODY = "删掉这场录音？\n录音原件会被真删、找不回来；转写与复盘会留着。"
DELETED_TEXT = "已删除这场录音。"
KIND_OR_PURPOSE_NOTE = "改了之后复盘不会自动重算。"
PURPOSE_PROMPT = "这次是去做什么的？"
PURPOSE_NOTE = "标了目的，复盘就按场合来：前期接触不会再被按订单口径挑毛病。"
KIND_PROMPT = "这场对话是什么性质？"
CONTACT_PROMPT = "这场在和谁说？"
NO_CONTACTS_TEXT = "这个客户还没有联系人，先到「客户」页给它添加联系人。"
FINISH_DONE = "已提交生成复盘：AI 正在转写并整理，通常几分钟内完成，本页会自动刷新。"
#: 「生成复盘」前那一问（C3）：录音超时已停的场，块可能还在手机上没传完；一生成，服务器就不再收这一场的
#: 录音了，手机上剩下的块永远传不上来。电脑版看不见手机上还有没有块，只能照实问一句
FINISH_CONFIRM_TITLE = "现在就生成复盘？"
FINISH_CONFIRM_BODY = ("如果录音的那台手机上还有这场没传完的录音，生成之后就再也传不上来了。"
                       "先在手机上确认已经全部传完，或者直接在手机上点「补传本机录音并生成复盘」。")
FINISH_CONFIRM_OK = "仍然生成"
DELETE_CONFIRM_OK = "删除"
#: 开着的那一场读回来「记录不存在」（C25）
DETAIL_GONE_TEXT = "这一场已经不在了，可能在手机上删掉了。"
AUDIO_BUSY = "正在下载录音……"
ATTACHMENT_BUSY = "正在下载资料……"
#: 整页读取还在路上时点了「加载更多」：等它回来再接着取（C26）
MORE_WAIT_TIP = "正在刷新列表，刷新完接着加载更早的记录"
MORE_BUSY_TIP = "正在取更早的记录"
#: 共享成功那句：取 `present.SHARED_DONE` 那一份（手机端原话带「ERPF」，改名后在 present 里改了口，
#: 不在这里另抄一份——两处各写一份，改一处另一处就对不上）
SHARED_TEXT = present.SHARED_DONE
MENU_EMPTY_TIP = "列表里还没有记录可操作（先刷新，或等手机上录的记录传上来）"
#: 本机身份失效时状态条的开头（后面接 `current_session` 给的原因）
IDENTITY_LOST_PREFIX = "本机的登录状态失效了（下面仍是之前取回来的，没有清掉；重新登录后接着刷新）："
#: 同上，但手上本来就什么都没取到（不说「下面仍是之前取回来的」——下面什么都没有）
IDENTITY_LOST_BARE = "本机的登录状态失效了："
_IDENTITY_PREFIXES = (IDENTITY_LOST_PREFIX, IDENTITY_LOST_BARE)
CONTACTS_BUSY = "正在取这家客户的联系人……"

#: 这几类错重试也没用（要登录 / 没权限 / 没配地址 / 本进程断网 / 地址不在授权名单）：
#: 轮询当场停下，写失败后也不再重取
_FATAL_KINDS = ("no_session", "expired", "forbidden", "not_configured", "blocked", "bad_host")

#: 「盯满时限先停下」那句话的记号（C23）：轮询重开、那一场转完了，就按它把这句摘掉
_POLL_EXPIRED_TAG = "poll_expired"

#: 「···」菜单上的字
MENU_VIEW = "查看"
MENU_LINK = "关联客户…"
MENU_COPY = "复制纪要"
MENU_DELETE = "删除这场录音"

#: 列宽上限（与首页那一列同一个量级；得到的正文区也是居中一列）
_COLUMN_MAX = 1040


def _log(msg: str) -> None:
    print(f"[meetings] {msg}", file=sys.stderr, flush=True)


def _get(m: Any, key: str, default: Any = None) -> Any:
    if m is None:
        return default
    if isinstance(m, dict):
        return m.get(key, default)
    return getattr(m, key, default)


def _s(v: Any) -> str:
    return str(v).strip() if isinstance(v, str) else ""


def _int(v: Any) -> Optional[int]:
    """编号：整数、整数字符串（"12"）、整数值的浮点数（12.0，JSON 里常见）都认；别的认不出返回 None。"""
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float) and v.is_integer():
        return int(v)
    if isinstance(v, str) and v.strip().isdigit():
        try:
            return int(v.strip())
        except ValueError:                      # 个别 Unicode 数字 isdigit 为真、int 却不收
            return None
    return None


def _given(v: Any) -> bool:
    """参数里真给了这个值（不是没给、不是空串）。"""
    return v is not None and not (isinstance(v, str) and not v.strip())


def _echo(v: Any) -> str:
    """把认不出的参数原样说回去时的写法：字符串过 `plain()`、太长截断；别的类型不念（英文不上界面）。"""
    if isinstance(v, str):
        t = present.plain(v.strip())
        return t[:40] + ("……" if len(t) > 40 else "")
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return str(v)
    return ""


def _sentence(text: str) -> str:
    """一句话收尾：已经以句号、省略号、问号、叹号结尾的原样，其余补一个句号（几句拼在一起时不乱）。"""
    t = str(text or "").strip()
    return t if t.endswith(("。", "……", "？", "！")) else t + "。"


def _with_notice(notice: str, text: str) -> str:
    """`notice`（跳过来时带的那句话）放在前面，和状态条本来要说的并排说，谁也不吃掉谁。"""
    if not notice:
        return text
    return _sentence(notice) + str(text or "")


def _kind_parts(v: Any) -> Tuple[str, bool]:
    if isinstance(v, str):
        return v.strip(), False
    return _s(_get(v, "kind")), _get(v, "inferred") is True


def _settings():
    from bll.brain.settings import load_settings

    return load_settings()


def _limit_max() -> int:
    """服务器列表一次最多给几场（C1 / C20）。唯一真值在 `bll.brain.client.MEETINGS_LIMIT_MAX`，
    现取（不在模块顶上 import：client 会带进 httpx，页面建起来时用不着它）。"""
    from bll.brain.client import MEETINGS_LIMIT_MAX

    return max(1, int(MEETINGS_LIMIT_MAX))


def _list_in_segments(c: Any, cid: Optional[int], want: int, cap: int,
                      first: Any = None) -> MeetingPage:
    """整段重取要的比服务器一次给的多：分几段取完再拼（offset 0、cap、2cap……，C20）。
    在线程里跑、不碰控件。两段之间服务器上可能又多了一场，下一段开头就和上一段重了——按编号去重；
    某一段没取满（后面没有了）就停。总数取最后一段回的那个。`first`：头那一段已经取过了（安静重取
    先取的那一次，见 `_list_head_checked`），拿来当第一段，不再取一遍。"""
    items: List[Any] = []
    seen: Set[Any] = set()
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


def _head_explains(head_ids: List[Any], total: Any, base_total: Any, known: Tuple[Any, ...],
                   tomb: frozenset) -> bool:
    """只重读了头那一段：服务器总数的变化，头那一段看得见的变化解释得了吗（第三轮，核验者复现）。

    `known` 是手上那份的编号（按顺序），`base_total` 是手上那份对得上的那个服务器总数（`_server_total`）。
    头那一段里新冒出来的（不在手上、也不是本地刚删的）算「多了」，手上排在头那一段最后一场之前、头那一段里
    已经没有的算「少了」；总数的变化正好等于「多了 − 少了」，才算后面那一截没动过，只换头、后面的照原样接着。
    对不上（手机上删了没重读的那一截里的场、或者新录一场的同时删了一场）就不能只换头：只换头的话，手上的
    条数和服务器上排到同一场为止的条数对不上，人再点「加载更多」按错位的 offset 拼上，会跳过真存在的场、
    还挂着删掉的，而且条数恰好对得上（R1#2 那种静默跳行）。

    总数有一边不知道就判解释不了（宁可多重读一遍）。本地刚删的场服务器那边真删了，总数少的那一场这里也算
    解释不了、整段重读一次——只在删完那一次多两个请求，换来不用另记「总数是哪一次读的」。"""
    if total is None or base_total is None:
        return False
    try:
        delta = int(total) - int(base_total)
    except (TypeError, ValueError):
        return False
    in_head = set(head_ids)
    have = set(known)
    anchor = -1
    for i, mid in enumerate(known):
        if mid in in_head:
            anchor = i
    added = sum(1 for mid in head_ids if mid not in have and mid not in tomb)
    removed = sum(1 for mid in known[:anchor + 1] if mid not in in_head)
    return delta == added - removed


def _list_head_checked(c: Any, cid: Optional[int], want: int, cap: int, base_total: Any,
                       known: Tuple[Any, ...], tomb: frozenset) -> Tuple[Any, bool]:
    """安静重取、手上超过服务器一次给的上限（C1）：先取头 `cap` 场。头那一段解释得了总数的变化
    （`_head_explains`）就只换头；解释不了，在同一趟里接着把后面的分段重读完（`want` 场），整段换掉。
    在线程里跑、不碰控件。返回 (这一页, 是不是只取了头那一段)。"""
    head = c.list_meetings(customer_id=cid, limit=cap, offset=0)
    got = list(getattr(head, "items", None) or [])
    if len(got) < cap:
        return head, False                     # 头那一段就是全部：照常整个换掉
    if _head_explains([_get(m, "id") for m in got], getattr(head, "total", None), base_total,
                      known, tomb):
        return head, True
    return _list_in_segments(c, cid, want, cap, first=head), False


def _make_confirm(parent: Optional[QWidget], title: str, body: str, confirm_text: str):
    """本页的确认窗：危险动作那种（确认键走红、缺省焦点在「取消」），QDialog 不是 QMessageBox。"""
    from ui.widgets.confirm_dialog import ConfirmDialog

    return ConfirmDialog(parent, title, body, confirm_text=confirm_text, cancel_text="取消",
                         danger=True)


#: 本页问人的两句话（Win7 排查脚本从 `confirm_dialog()` 建，不联网、不用先取数）
_CONFIRMS = {
    "delete": (DELETE_CONFIRM_TITLE, DELETE_CONFIRM_BODY, DELETE_CONFIRM_OK),
    "finish": (FINISH_CONFIRM_TITLE, FINISH_CONFIRM_BODY, FINISH_CONFIRM_OK),
}


def confirm_dialog(parent: Optional[QWidget], which: str):
    """「删掉这场录音？」（`which="delete"`）或「现在就生成复盘？」（`"finish"`）那扇确认窗，
    与页面上真弹的是同一份字、同一种样子。给 `tools/win7_dialog_sweep.py` 真 exec 用。"""
    title, body, ok = _CONFIRMS[which]
    return _make_confirm(parent, title, body, ok)


class MeetingsActivity(PageActivity):
    page_key = "meetings"
    theme_key = "order"
    page_title = "会话记录"
    #: 建 client 的工厂（测试注入假的；None = BrainClient.from_login）。交给每一个 BrainTask
    client_factory: Optional[Callable[[], Any]] = None
    #: 测试置 False：弹窗与菜单只建不弹（按取消算）
    _exec_dialogs = True
    #: 测试置 False：删除不弹确认、直接放行（同资源页的 `_confirm_dialogs`）
    _confirm_dialogs = True

    # ================================================================== 建

    def _build(self) -> None:
        self._list_reads = ReadGeneration()
        self._detail_reads = ReadGeneration()
        self._tr_reads = ReadGeneration()
        self._att_reads = ReadGeneration()
        self._pick_reads = ReadGeneration()
        self._tasks: set = set()
        self._items: List[Any] = []
        self._total: Optional[int] = None
        self._maybe_more = False
        self._loaded_once = False
        self._list_error: Any = None
        self._list_note: Any = None
        self._list_inflight = 0
        self._more_inflight = False
        #: 服务器上一次整页 / 加载更多回的总数（原样，没减本地已删名单）；「加载更多」拿它判两次之间变没变
        self._server_total: Optional[int] = None
        #: 「加载更多」撞上顺序变了、正在从头整段重取的趟数（这期间「加载更多」灰着）
        self._resyncing = 0
        self._customer_filter: Optional[Tuple[int, str]] = None
        #: 数据是在哪个会话指纹、哪个账号名下取的（None = 还没比过）
        self._fp: Optional[str] = None
        self._user = ""
        #: 本机身份失效的原因（空 = 有身份）。失效时数据留着，只是说出来
        self._no_identity = ""
        #: 写序号：每一场最新那一次写的序号（全页一个计数器递增，换账号清空后也不会撞号）
        self._write_counter = 0
        self._write_seq: Dict[int, int] = {}
        #: 每一场还在路上的写（序号的集合）；有写在路上时读回来的那一场按原样留着
        self._pending_writes: Dict[int, Set[int]] = {}
        #: 本地的已删名单：场次 → 删成那一刻列表读取的代次；之后发出去的读取确认它没了才划掉
        self._tombstones: Dict[int, int] = {}
        #: 轮询被哪一类错停下（空 = 没停）；下一次取成了清掉
        self._poll_halted = ""
        #: 跳过来时带的那句话：列表那一句；详情那一句带着场次（打开那一场之后才说）
        self._list_notice = ""
        self._detail_notice: Optional[Tuple[int, str]] = None
        self._entered = False
        self._view = "list"
        self._detail_mid: Optional[int] = None
        self._wanted_tab = ""
        self._detail_error: Any = None
        self._detail_note: Any = None
        self._detail_inflight = 0
        #: 状态条上那一句（`_list_note` / `_detail_note`）三种形状：
        #: ("loading", 字, tag) / ("message", 字, 语气, tag, 人不在时说的) / ("error", 错, 前缀, 重试)
        self._playing: set = set()
        #: 正在下载的录音 / 资料 → 它挂的那句忙碌提示的 tag（再点一下只把那句挪到人眼前，不再发请求）
        self._play_tags: Dict[int, object] = {}
        self._opening: Dict[int, object] = {}
        #: 挂着忙碌提示、任务还没收尾的 tag
        self._busy_live: Set[object] = set()
        #: 待办：每张卡最新那一次写的序号（C22：回滚按卡判，不按场判）
        self._todo_seq: Dict[Tuple[int, int], int] = {}
        #: 开着的那一场读回来「记录不存在」（C25）：不再当它在转写，轮询不再取它
        self._detail_gone = False
        #: 整页读取还在路上时点了「加载更多」，等它回来再发（C26）
        self._more_queued = False
        self._poll_since: Optional[float] = None
        self._poll_expired = False
        self._last_confirm = None
        self._last_info = None
        self._last_menu = None

        self._poll_timer = QTimer(self)
        self._poll_timer.timeout.connect(self._poll_tick)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(T.px(24), T.px(16), T.px(24), T.px(12))
        outer.setSpacing(0)
        outer.addStretch()
        column = QWidget()
        column.setObjectName("meetingsColumn")
        column.setMaximumWidth(T.px(_COLUMN_MAX))
        col = QVBoxLayout(column)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        outer.addWidget(column, stretch=1)
        outer.addStretch()

        self._stack = QStackedWidget()
        col.addWidget(self._stack)
        self._stack.addWidget(self._build_list_view())
        self._stack.addWidget(self._build_detail_view())
        wire_button_cursors(self)
        self._render_list()

    def _build_list_view(self) -> QWidget:
        view = QWidget()
        v = QVBoxLayout(view)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(T.px(10))

        head = QHBoxLayout()
        head.setSpacing(T.px(8))
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        head.addWidget(title)
        self._count_badge = QLabel("")
        self._count_badge.setObjectName("visitCountBadge")
        self._count_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._count_badge.hide()
        head.addWidget(self._count_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        # 读屏名就叫「刷新」：轮询到点那句「稍后点「刷新」再看」指的就是它，名字得对得上
        self._refresh_btn = IconButton("refresh", "刷新：重新取会话记录", label="刷新")
        self._refresh_btn.clicked.connect(self._on_refresh_clicked)
        head.addWidget(self._refresh_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        head.addStretch(1)
        self._search = QLineEdit()
        self._search.setObjectName("visitSearch")
        self._search.setPlaceholderText(SEARCH_PLACEHOLDER)
        self._search.setClearButtonEnabled(True)
        self._search.setMinimumWidth(T.px(160))
        self._search.setMaximumWidth(T.px(300))
        self._search.textChanged.connect(lambda _t: self._render_list())
        head.addWidget(self._search, 1)
        v.addLayout(head)

        chips_row = QHBoxLayout()
        chips_row.setSpacing(T.px(8))
        self._chips = ChoiceChips(options=present.STATUS_FILTERS, current="", clearable=False)
        self._chips.changed.connect(lambda _v: self._render_list())
        chips_row.addWidget(self._chips, 1)
        self._filter_note = QLabel("")
        self._filter_note.setObjectName("visitFilterNote")
        self._filter_note.setTextFormat(Qt.TextFormat.PlainText)     # 客户名是服务器给的
        self._filter_note.hide()
        chips_row.addWidget(self._filter_note, 0, Qt.AlignmentFlag.AlignVCenter)
        # 「清除」2026-09-26 起是一枚叉的图标键（objectName 照旧叫 visitClearFilter），读屏名仍是「清除」
        self._clear_filter = IconButton("close", "清除：不再只看这一家，列出全部记录", label="清除")
        self._clear_filter.setObjectName("visitClearFilter")
        self._clear_filter.clicked.connect(self.clear_customer_filter)
        self._clear_filter.hide()
        chips_row.addWidget(self._clear_filter, 0, Qt.AlignmentFlag.AlignVCenter)
        v.addLayout(chips_row)

        self._hint = QLabel("")
        self._hint.setObjectName("visitSearchHint")
        self._hint.setTextFormat(Qt.TextFormat.PlainText)
        self._hint.setWordWrap(True)
        self._hint.hide()
        v.addWidget(self._hint)

        self._list_state = StatePanel()
        self._list_state.login_requested.connect(self._go_login)
        v.addWidget(self._list_state)

        self._list = VisitList()
        self._list.open_requested.connect(self.open_meeting)
        self._list.menu_requested.connect(lambda mid: self.show_card_menu(mid))
        self._list.play_requested.connect(self.play)
        self._list.more_requested.connect(self._load_more)
        v.addWidget(self._list, 1)
        return view

    def _build_detail_view(self) -> QWidget:
        view = QWidget()
        v = QVBoxLayout(view)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(T.px(10))
        row = QHBoxLayout()
        row.setSpacing(T.px(6))
        self._back_btn = QPushButton(BACK_TEXT)
        self._back_btn.setObjectName("visitBack")
        # 返回键不出按下的波纹（2026-09-26 用户点名的例外，判据在 ui/widgets/press_feedback.py）
        self._back_btn.setProperty("pressFeedback", "off")
        set_btn_role(self._back_btn, "muted")
        self._back_btn.setIcon(arrow_icon("left", token="text.secondary"))
        self._back_btn.clicked.connect(self.show_list)
        row.addWidget(self._back_btn)
        row.addStretch(1)
        self._detail_refresh = IconButton("refresh", "重新取这一场")
        self._detail_refresh.clicked.connect(self._on_detail_refresh)
        row.addWidget(self._detail_refresh)
        v.addLayout(row)

        self._detail_state = StatePanel()
        self._detail_state.login_requested.connect(self._go_login)
        v.addWidget(self._detail_state)

        d = VisitDetail()
        d.open_meeting.connect(lambda mid: self.open_meeting(mid))
        d.link_customer.connect(lambda: self._pick_customer(self._detail_mid))
        d.build_customer.connect(self._build_customer)
        d.info_requested.connect(self.open_info)
        d.play_requested.connect(lambda: self.play(self._detail_mid))
        d.copy_minutes_requested.connect(lambda: self.copy_minutes(self._detail_mid))
        d.finish_requested.connect(lambda: self.finish(self._detail_mid))
        d.delete_requested.connect(lambda: self.delete(self._detail_mid))
        d.todo_toggled.connect(self._on_todo)
        d.transcript_wanted.connect(self._load_transcript)
        d.attachments_wanted.connect(self._load_attachments)
        d.attachment_open.connect(self._open_attachment)
        self._detail = d
        v.addWidget(d, 1)
        return view

    # ================================================================== 生命周期

    def on_enter(self, params: Optional[dict] = None) -> str:
        """进页：真换了账号就清空重取（身份失效只说原因、不清）；参数交给 apply_params；参数没发起
        读取的，列表（与开着的那一场）安静地重取一遍——进页就是现取，和手机上保持同一份。"""
        self._entered = True
        self._check_identity()
        # 上一趟留下的动作结果（「已删除这场录音」之类）与跳过来时带的话不跟着人到下一趟；正在下载的那句留着。
        # 人不在的时候才回来的结果（C38：写完时页面已经离开 / 单独窗口已经关了）这一趟接着说，下一趟再摘
        note = self._list_note
        if note is not None and note[0] == "message":
            self._list_note = note[:4] + (False,) if len(note) > 4 and note[4] else None
        note = self._detail_note
        if note is not None and note[0] == "message" and len(note) > 4 and note[4]:
            self._detail_note = note[:4] + (False,)
        self._list_notice = ""
        self._detail_notice = None
        # 挂着的「正在……」已经没有任务在跑（收尾没送到）：摘掉，不让它一直转、压住后面的错（C21）
        for attr in ("_list_note", "_detail_note"):
            note = getattr(self, attr)
            if note is not None and note[0] == "loading" and note[2] not in self._busy_live:
                setattr(self, attr, None)
        # 新的一趟：上一趟盯满时限停下的轮询重新计时接着盯（C6：不一声不响地停着）；那句「先停下」摘掉（C23）
        self._poll_expired = False
        self._drop_poll_note()
        list_gen = self._list_reads.value
        detail_gen = self._detail_reads.value
        said = self.apply_params(params) if params else ""
        if self._list_reads.value == list_gen:
            # 手上一场都没有时这次取数不安静（说「正在取」），但状态条上那句留着：上面已经把上一趟的旧话
            # 摘过了，剩下的是人不在的时候才回来的结果——删掉的正好是最后一场时，原先在这里被一并清掉
            self._load_list(quiet=bool(self._items), keep_note=True)
        if self._view == "detail" and self._detail_reads.value == detail_gen:
            self._load_detail(quiet=self._detail.meeting() is not None)
        self._sync_poll()
        return said

    def on_leave(self) -> None:
        """离开：读的结果作废（回来会重取）、停轮询。写的结果照样交代（BrainTask 由模块握着）。"""
        self._entered = False
        self._more_queued = False
        self._list_reads.bump()
        self._detail_reads.bump()
        self._pick_reads.bump()
        self._stop_poll()
        self._render_more()

    def refresh(self) -> None:
        """重取：列表 + 开着的那一场。人点了刷新，停下的轮询重新盯。"""
        self._poll_expired = False
        self._drop_poll_note()
        self._load_list(quiet=bool(self._items))
        if self._view == "detail" and self._detail_mid is not None:
            self._load_detail(quiet=self._detail.meeting() is not None)

    def on_identity_changed(self) -> None:
        """设置页每次露面、登录 / 登出之后都会调（壳层 `refresh_identity`）。

        - 会话指纹没变：什么都不做（C1：原先照旧清空，进一次设置页会话记录就被重置）；
        - 真换了账号（新旧账号名都不为空并且不同）：清空全部数据，进过这一页的话马上按新账号重取；
        - 本机身份失效（账号名为空）：数据留着，状态条上说原因；
        - 同一个人重新登录回来：划掉那句原因，进过这一页的话接着安静地刷新。
        """
        state = self._check_identity()
        if state not in ("switched", "back") or not self._entered:
            return
        self._load_list(quiet=bool(self._items))
        if self._view == "detail" and self._detail_mid is not None:
            self._load_detail(quiet=self._detail.meeting() is not None)
        self._sync_poll()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._sync_poll()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._stop_poll()
        super().hideEvent(event)

    @staticmethod
    def _identity() -> Tuple[str, str, str]:
        """(会话指纹, 账号名, 没有身份的原因)。有身份时第三项是空串。"""
        from bll.brain.errors import NO_SESSION_MSG
        from bll.brain.session import READ_FAILED_MSG

        try:
            from bll.brain.session import current_session, fingerprint_of

            token, user, why = current_session()
            token, user = str(token or ""), str(user or "").strip()
            return fingerprint_of(token, user), user, ("" if token else (str(why or "").strip()
                                                                       or NO_SESSION_MSG))
        except Exception as exc:  # noqa: BLE001 - 取不到身份不该让页面起不来
            _log(f"取本机身份出错：{type(exc).__name__}")
            return "", "", READ_FAILED_MSG

    def _check_identity(self) -> str:
        """和「数据是在哪个身份下取的」比一下。返回 first / same / switched / lost / back。

        判据（C1，同客户页 B1 的口径）：指纹一样 = same，什么都不做；新旧账号名**都不为空并且不同**
        才算换了人（switched，清空）；现在没身份 = lost（数据留着、说原因、停轮询）；其余（同一个人
        重新登录、令牌换了）= back（划掉那句原因）。
        """
        fp, user, why = self._identity()
        if self._fp is None:
            self._fp, self._user, self._no_identity = fp, user, why
            return "first"
        if fp == self._fp:
            return "same"
        old_user = self._user
        self._fp = fp
        if old_user and user and user != old_user:
            self._reset_data()
            self._user, self._no_identity = user, why
            return "switched"
        if why:
            self._no_identity = why
            self._poll_halted = "no_session"          # 取也是同样的错：轮询停着，登录回来再盯
            self._stop_poll()
            err = BrainError("no_session", why)
            kept = bool(self._items) or self._detail.meeting() is not None
            prefix = IDENTITY_LOST_PREFIX if kept else IDENTITY_LOST_BARE
            self._list_note = ("error", err, prefix, None)
            self._list_notice = ""
            if self._view == "detail" and self._detail_mid is not None:
                self._detail_note = ("error", err, prefix, None)
                self._detail_notice = None
            self._render_list_state()
            self._render_detail_state()
            return "lost"
        if user:
            self._user = user
        self._no_identity = ""
        self._poll_halted = ""
        for attr in ("_list_note", "_detail_note"):
            note = getattr(self, attr)
            if note is not None and note[0] == "error" and len(note) > 2 \
                    and note[2] in _IDENTITY_PREFIXES:
                setattr(self, attr, None)
        self._render_list_state()
        self._render_detail_state()
        return "back"

    def _reset_data(self) -> None:
        for gen in (self._list_reads, self._detail_reads, self._tr_reads, self._att_reads,
                    self._pick_reads):
            gen.bump()
        self._items = []
        self._total = None
        self._server_total = None
        self._maybe_more = False
        self._loaded_once = False
        self._list_error = None
        self._list_note = None
        self._list_notice = ""
        self._customer_filter = None
        self._detail_mid = None
        self._detail_error = None
        self._detail_note = None
        self._detail_notice = None
        self._wanted_tab = ""
        self._write_seq = {}
        self._todo_seq = {}
        self._pending_writes = {}
        self._tombstones = {}
        self._poll_halted = ""
        self._detail_gone = False
        self._more_queued = False
        self._detail.clear()
        self._view = "list"
        self._stack.setCurrentIndex(0)
        self.back_state_changed.emit()
        self._stop_poll()
        self._poll_expired = False
        self._render_list()
        self._render_detail_state()

    # ================================================================== 动作契约

    def apply_params(self, params: dict) -> str:
        """认这几个键（都回中文实话）：

        - `meeting_id`（+ 可选 `tab`：review / outline / attachments / note 或它们的中文）→ 打开那一场；
        - `customer_id`（+ 可选 `customer_name` / `name`）→ 只列这家客户名下的记录（服务器端筛）；
        - `keyword` → 填进搜索框（只在已加载的里搜）；`status` → 状态筛选；
        - `notice` → 一句话（客户页建档并关联之后带过来的）：说在当前视图的状态条上、返回值里也带上；
          和 `meeting_id` 一起给时，打开那一场之后再说；
        - `team` / `focus: upload` → 这一版还没做，如实说。

        编号认得整数与整数字符串（"12"）；认不出的说出来（「记录编号「abc」认不出」），不静默丢掉。
        """
        if not isinstance(params, dict) or not params:
            return f"已打开「{self.page_title}」页"
        said: List[str] = []
        why = self._offline_reason()
        raw_notice = params.get("notice")
        notice = present.plain(raw_notice) if isinstance(raw_notice, str) else ""
        raw_mid = params.get("meeting_id")
        mid = _int(raw_mid)
        if notice:
            said.append(notice)
            if mid is None:
                self._show_notice(notice)
        if params.get("team"):
            said.append(TEAM_NOT_READY)
        if _s(params.get("focus")) == "upload":
            said.append(UPLOAD_NOT_READY)
        raw_cid = params.get("customer_id")
        cid = _int(raw_cid)
        if cid is not None:
            name = present.plain(_s(params.get("customer_name")) or _s(params.get("name")))
            self.set_customer_filter(cid, name)
            label = name or f"客户 #{cid}"
            said.append(f"列不出「{label}」名下的记录：{why}" if why
                        else f"正在列「{label}」名下的记录……")
        elif _given(raw_cid):
            shown = _echo(raw_cid)
            said.append((f"客户编号「{shown}」认不出" if shown else "客户编号认不出")
                        + "，没按客户筛")
        if isinstance(params.get("keyword"), str):
            kw = params["keyword"].strip()
            self._search.setText(kw)
            n = len(self._items)
            shown_kw = present.plain(kw)
            if not kw:
                said.append("已清空会话记录的搜索框")
            elif self._loaded_once:
                said.append(f"已在会话记录里搜「{shown_kw}」（只搜已加载的 {n} 场）")
            elif why:
                # C7：断网 / 没登录时列表根本取不回来，不说「还在取」
                said.append(f"列表没取回来：{why.rstrip('。')}；关键词「{shown_kw}」已填好，取回来后按它筛")
            else:
                said.append(f"已在会话记录里搜「{shown_kw}」（列表还在取，取回来就按它筛）")
        status = params.get("status")
        if isinstance(status, str):
            labels = dict(present.STATUS_FILTERS)
            if status.strip() in labels:
                self._chips.set_value(status.strip())
                self._render_list()
                said.append(f"状态筛选换成「{labels[status.strip()]}」")
            else:
                said.append(f"认不得状态「{status}」，可选："
                            + "、".join(lab for _v, lab in present.STATUS_FILTERS))
        tab = params.get("tab")
        if mid is not None:
            self.open_meeting(mid, _s(tab) if isinstance(tab, str) else "")
            if notice:
                self._detail_notice = (mid, notice)
                self._render_detail_state()
            said.append(f"打不开记录 #{mid}：{why}" if why else f"正在打开记录 #{mid}……")
        elif _given(raw_mid):
            shown = _echo(raw_mid)
            said.append(f"记录编号「{shown}」认不出" if shown else "记录编号认不出")
        elif isinstance(tab, str) and tab.strip():
            if self._view == "detail" and self._detail.set_tab(tab):
                said.append(f"已切到「{TAB_LABELS.get(self._detail.current_tab(), '')}」页签")
            else:
                said.append("现在没有打开哪一场，或者这一场没有那个页签")
        return "".join(_sentence(s) for s in said) if said else f"已打开「{self.page_title}」页"

    def _offline_reason(self) -> str:
        """现在去取一定取不到的原因（本进程断网 / 没登录）；取得到返回空串。注入了 client 工厂时不判。"""
        if self.client_factory is not None:
            return ""
        try:
            from bll.brain.client import network_blocked
            from bll.brain.session import current_session

            blocked = network_blocked()
            if blocked:
                return blocked
            token, _user, why = current_session()
            return "" if token else why
        except Exception as exc:  # noqa: BLE001
            _log(f"判登录状态出错：{type(exc).__name__}")
            return ""

    # ================================================================== 任务

    def _start(self, task: BrainTask) -> BrainTask:
        self._tasks.add(task)
        task.finished.connect(lambda t=task: self._tasks.discard(t))
        task.start()
        return task

    def _task(self, job: Callable[..., Any], label: str, *, writes: bool = False) -> BrainTask:
        return BrainTask(job, label=label, writes=writes, client_factory=self.client_factory)

    def wait_idle(self, ms: int = 3000) -> bool:
        """测试钩子：等本页发出去的任务都跑完、信号都送到（跑完又接着发的也等）。超时返回 False。"""
        app = QApplication.instance()
        timer = QElapsedTimer()
        timer.start()
        quiet_rounds = 0
        while quiet_rounds < 3:
            if app is not None:
                app.processEvents()
            live = [t for t in list(self._tasks) if not t.isFinished()]
            if live:
                quiet_rounds = 0
                for t in live:
                    t.wait(10)
            else:
                quiet_rounds += 1
            if timer.elapsed() > ms:
                return False
        if app is not None:
            for _ in range(3):
                app.processEvents()
        return not [t for t in list(self._tasks) if not t.isFinished()]

    # ================================================================== 列表

    def _load_list(self, *, quiet: bool = False, limit: Optional[int] = None,
                   resync: bool = False, keep_note: bool = False) -> None:
        """从头取一页。`quiet`：手上有东西时不说「正在取」、不清掉动作结果，limit 至少是已有条数。
        `limit` 指定取几场；`resync`：「加载更多」撞上顺序变了、从头整段重取（见 `_on_more_loaded`）。
        `keep_note`：不安静地取，但状态条上那句话留着（进页时用：该摘的 `on_enter` 已经摘过了，
        剩下的是人不在的时候才回来的结果，C38）。

        服务器一次最多给 `_limit_max()` 场（C1 / C20）：要的比它多时，整段重取分几段取完再拼；
        安静重取先取头那一段——头那一段解释得了总数的变化，就按编号并进手上那份（`_merge_head`），
        排在后面的留着；解释不了，同一趟里把后面的也分段重读完（`_list_head_checked`）。"""
        s = _settings()
        cap = _limit_max()
        page_size = min(int(s.meeting_page_size), cap)
        if limit is None:
            limit = max(page_size, len(self._items)) if quiet else page_size
        want = max(1, int(limit))
        cid = self._customer_filter[0] if self._customer_filter else None
        gen = self._list_reads.next()
        if not quiet:
            self._list_error = None
            if not keep_note:
                self._list_note = None
        self._list_inflight += 1
        n = want
        if want <= cap:
            job = lambda c, _cancel, _progress: c.list_meetings(customer_id=cid, limit=n, offset=0)  # noqa: E731
        elif resync:
            job = lambda c, _cancel, _progress: _list_in_segments(c, cid, n, cap)  # noqa: E731
        else:
            # 手上那份的样子在这一刻拍下来交给线程（线程里不碰页面的字段）
            known = tuple(_get(m, "id") for m in self._items)
            tomb = frozenset(self._tombstones)
            base = self._server_total
            job = lambda c, _cancel, _progress: _list_head_checked(  # noqa: E731
                c, cid, n, cap, base, known, tomb)
        task = self._task(job, "取会话记录")
        task.done.connect(lambda r, e, g=gen, n_=n, k=cap: self._on_list_result(g, r, e, n_, k))
        task.finished.connect(self._on_list_finished)
        if resync:
            self._resyncing += 1
            task.finished.connect(self._on_resync_finished)
            self._render_more()
        self._start(task)
        self._render_list_state()

    def _on_resync_finished(self) -> None:
        self._resyncing = max(0, self._resyncing - 1)
        self._render_more()

    def _on_list_result(self, gen: int, result: Any, err: Any, want: int, cap: int) -> None:
        """整页读取回来了。安静重取那条（`_list_head_checked`）回的是 (这一页, 是不是只取了头那一段)，
        别的两条回的就是这一页。只取了头那一段时，「取满没有」按头那一段的大小判。"""
        if isinstance(result, tuple):
            page, head_only = result
        else:
            page, head_only = result, False
        self._on_list_loaded(gen, page, err, cap if head_only else want, bool(head_only))

    def _on_list_loaded(self, gen: int, result: Any, err: Any, limit: int,
                        head_only: bool = False) -> None:
        if not self._list_reads.is_current(gen):
            return
        if err is not None:
            self._list_error = err
            self._halt_on_fatal(err)
            self._render_list()
            return
        self._list_error = None
        self._poll_halted = ""
        raw = list(getattr(result, "items", None) or [])
        # 只取了头那一段、而且取满了：服务器上后面还有，手上排在后面的接着摆（C1）。没取满 = 头那一段
        # 就是全部，照常整个换掉。只重读了头那一段时，已删名单不能拿「没列出来」当服务器确认删了
        head = head_only and len(raw) >= limit
        items, dropped = self._drop_tombstoned(raw, confirm_gen=None if head else gen)
        items = self._keep_pending(items)
        self._items = self._merge_head(items) if head else items
        total = getattr(result, "total", None)
        # 只换了头那一段时也照记新总数：能走到只换头，是头那一段已经解释得了总数的变化（线程里
        # `_head_explains` 判过），手上那份与这个总数对得上；解释不了的那种已经整段重读过了
        self._server_total = total
        self._total = None if total is None else max(0, int(total) - dropped)
        self._maybe_more = total is None and (self._maybe_more if head else len(raw) >= limit)
        self._loaded_once = True
        if not self._has_transcribing_items():
            self._drop_poll_note(detail=False)
        if self._customer_filter and not self._customer_filter[1]:
            name = next((present.plain(_get(m, "customer_name")) for m in self._items
                         if _get(m, "customer_id") == self._customer_filter[0]
                         and present.plain(_get(m, "customer_name"))), "")
            if name:
                self._customer_filter = (self._customer_filter[0], name)
        self._render_list()
        self._sync_poll()

    def _drop_tombstoned(self, items: List[Any], *, confirm_gen: Optional[int] = None
                         ) -> Tuple[List[Any], int]:
        """滤掉本地已删名单里的场（C2）。`confirm_gen`：这一次整页读取的代次——删成之后才发出去的
        整页读取里没有它了，就算服务器也确认它没了，从名单上划掉。返回 (留下的, 滤掉了几场)。"""
        if not self._tombstones:
            return items, 0
        if confirm_gen is not None:
            ids = {_get(m, "id") for m in items}
            for mid, tomb_gen in list(self._tombstones.items()):
                if confirm_gen > tomb_gen and mid not in ids:
                    del self._tombstones[mid]
        kept = [m for m in items if _get(m, "id") not in self._tombstones]
        return kept, len(items) - len(kept)

    def _keep_pending(self, items: List[Any]) -> List[Any]:
        """有写在路上的那几场，读回来的可能是写之前的样子：按手上现在的样子留着，等写回来再取（C3）。"""
        if not self._pending_writes:
            return items
        now = {_get(m, "id"): m for m in self._items}
        return [now.get(_get(m, "id"), m) if self._pending_writes.get(_get(m, "id")) else m
                for m in items]

    def _merge_head(self, head: List[Any]) -> List[Any]:
        """安静重取只取回了头那一段（手上超过服务器一次给的上限，C1）：按编号并进手上那份。

        手上那份里**最后一场也在头那一段里的**，它后面的原样接在后头（那些更早的没重读，按上一次的
        样子摆）；它前面、而头那一段里已经没有的，是服务器上删掉 / 挪走了的，不接。头那一段和手上
        一场都对不上（手机上一下子新录了一大批）：手上的整个接在后头。
        走到这里之前线程里已经判过「后面那一截没动过」（`_head_explains`），动过的整段重读了、不走这里。"""
        ids = {_get(m, "id") for m in head}
        anchor = -1
        for i, m in enumerate(self._items):
            if _get(m, "id") in ids:
                anchor = i
        tail = [m for m in self._items[anchor + 1:] if _get(m, "id") not in ids]
        return list(head) + tail

    def _on_list_finished(self) -> None:
        self._list_inflight = max(0, self._list_inflight - 1)
        if self._more_queued and self._list_inflight == 0 and not self._resyncing:
            # 人在整页读取回来之前点了「加载更多」（C26）：现在接着取；读取没成、或者已经没有更多了就不取
            self._more_queued = False
            if self._entered and self._list_error is None and self._loaded_once and self._has_more():
                self._load_more()
            else:
                self._render_more()
        self._render_list_state()

    def _load_more(self) -> None:
        if self._more_inflight or self._resyncing:
            return
        if self._list_inflight:
            # 整页读取（进页、刷新、写完后的重取）还在路上：这时候按已有条数算 offset，它回来就会把刚拼上的
            # 那一页整个换掉（C26）。等它回来再接着取
            self._more_queued = True
            self._render_more()
            return
        s = _settings()
        limit = min(int(s.meeting_page_size), _limit_max())
        offset = len(self._items)
        cid = self._customer_filter[0] if self._customer_filter else None
        gen = self._list_reads.value
        self._more_inflight = True
        self._render_more()
        task = self._task(lambda c, _cancel, _progress: c.list_meetings(customer_id=cid, limit=limit,
                                                                         offset=offset),
                          "取更多会话记录")
        task.done.connect(lambda r, e, g=gen, o=offset, n=limit: self._on_more_loaded(g, o, r, e, n))
        task.finished.connect(self._on_more_finished)
        self._start(task)

    def _on_more_loaded(self, gen: int, offset: int, result: Any, err: Any, limit: int) -> None:
        """「加载更多」回来了。按 offset 分页，两次请求之间服务器上多了 / 少了一场（手机上刚录的、刚删的），
        这一页就错了位：少了一场时会**跳过一场、被删的那场还挂着，而且条数恰好对得上**，看着像取全了
        （R1#2）。所以接不上就从头整段重取（offset 0、limit = 已有条数 + 一页），整段换掉，不再拼接。
        判「接不上」：这一页里有已经有的；服务器的总数和上一次不一样；已有 + 这一页 ≠ 按总数该有的条数。"""
        # 列表在这期间整页重取过（换筛选、刷新、离开），这一页接不上了，丢掉
        if not self._list_reads.is_current(gen):
            return
        if err is not None:
            self._list_note = ("error", err, "更早的记录没取回来：", self._load_more)
            self._list_notice = ""
            self._render_list_state()
            return
        raw = list(getattr(result, "items", None) or [])
        total = getattr(result, "total", None)
        have = {_get(m, "id") for m in self._items}
        fresh = [m for m in raw if _get(m, "id") not in have]
        why = ""
        if len(fresh) < len(raw):
            why = f"这一页 {len(raw)} 场里有 {len(raw) - len(fresh)} 场与已有的重了"
        elif total is not None and self._server_total is not None and total != self._server_total:
            why = f"服务器上的总数从 {self._server_total} 变成了 {total}"
        elif total is not None and offset + len(raw) != min(int(total), offset + int(limit)):
            why = f"已有 {offset} 场加这一页 {len(raw)} 场，和总数 {total} 对不上"
        if why:
            _log(f"加载更多：{why}，从头整段重取")
            self._load_list(quiet=True, limit=len(self._items) + int(limit), resync=True)
            return
        new, _dropped = self._drop_tombstoned(fresh)
        self._items.extend(new)
        if total is not None:
            self._server_total = total
            # 已删名单里还挂着的（服务器还列着、本地滤掉了）从总数里扣掉，角标才和列表对得上
            self._total = max(0, int(total) - len(self._tombstones))
        self._maybe_more = total is None and len(raw) >= limit
        self._render_list()
        self._sync_poll()

    def _on_more_finished(self) -> None:
        self._more_inflight = False
        self._render_more()

    def _filtered(self) -> List[Any]:
        q = self._search.text().strip()
        status = self._chips.value() or ""
        return [m for m in self._items if present.matches(m, q, status)]

    def _render_list(self) -> None:
        shown = self._filtered()
        self._list.set_items(shown)
        if self._total is not None:
            self._count_badge.setText(str(self._total))
            self._count_badge.setToolTip(f"服务器上一共 {self._total} 场（已加载 {len(self._items)} 场）")
            self._count_badge.show()
        elif self._loaded_once:
            self._count_badge.setText(str(len(self._items)))
            self._count_badge.setToolTip("服务器没给总数，这是已加载的场数")
            self._count_badge.show()
        else:
            self._count_badge.hide()
        if self._customer_filter:
            cid, name = self._customer_filter
            self._filter_note.setText(f"只看「{name or f'客户 #{cid}'}」")
            self._filter_note.show()
            self._clear_filter.show()
        else:
            self._filter_note.hide()
            self._clear_filter.hide()
        filtering = bool(self._search.text().strip() or (self._chips.value() or ""))
        more_on_server = self._has_more()
        if filtering and self._loaded_once and more_on_server:
            self._hint.setText(f"只在已加载的 {len(self._items)} 场里搜；更早的先点「加载更多」。")
            self._hint.show()
        else:
            self._hint.hide()
        self._render_more()
        self._render_list_state()

    def _has_more(self) -> bool:
        if self._total is not None:
            return self._total > len(self._items)
        return self._maybe_more

    def _render_more(self) -> None:
        if not self._loaded_once or not self._has_more():
            self._list.set_more(visible=False)
            return
        text = f"加载更多（共 {self._total} 场）" if self._total is not None else "加载更多"
        if self._more_queued:
            self._list.set_more("正在加载……", visible=True, enabled=False, tip=MORE_WAIT_TIP)
        elif self._more_inflight or self._resyncing:
            self._list.set_more("正在加载……", visible=True, enabled=False, tip=MORE_BUSY_TIP)
        else:
            self._list.set_more(text, visible=True)

    def _render_list_state(self) -> None:
        """列表那一条状态。跳过来时带的那句话（`_list_notice`）放在最前面，和本来要说的并排说。"""
        p = self._list_state
        notice = self._list_notice
        note = self._list_note
        if note is not None:
            if note[0] == "error":
                p.show_error(note[1], prefix=_with_notice(notice, note[2]),
                             retry=note[3] if len(note) > 3 else None)
            elif note[0] == "loading":
                p.show_loading(_with_notice(notice, note[1]))
            else:
                p.show_message(_with_notice(notice, note[1]), tone=note[2])
            return
        if self._list_error is not None:
            p.show_error(self._list_error,
                         prefix=_with_notice(notice, STALE_FAILED if self._items else LIST_FAILED),
                         retry=self._on_refresh_clicked)
            return
        if self._list_inflight and not self._items:
            p.show_loading(_with_notice(notice, LIST_LOADING))
            return
        if not self._loaded_once:
            if notice:
                p.show_message(_sentence(notice))
            else:
                p.clear()                              # 没查过的事不下结论
            return
        if not self._items:
            if self._customer_filter:
                cid, name = self._customer_filter
                p.show_message(_with_notice(notice, f"「{name or f'客户 #{cid}'}」名下还没有你录的记录。"))
            else:
                p.show_message(_with_notice(notice, EMPTY_TEXT))
            return
        if not self._filtered():
            p.show_message(_with_notice(notice, NO_MATCH_TEXT))
            return
        if notice:
            p.show_message(_sentence(notice))
            return
        p.clear()

    def _message(self, text: str, tone: str = "info", tag: Any = None) -> tuple:
        """一句动作结果（状态条上的 message）。最后一格记「是不是人不在的时候说的」：
        那种下一次进页接着说，不当成上一趟的旧话摘掉（C38）。"""
        return ("message", text, tone, tag, not self._entered)

    def _list_say(self, text: str, tone: str = "info", tag: Any = None) -> None:
        self._list_note = self._message(text, tone, tag)
        self._list_notice = ""                 # 新的动作结果接替跳过来时带的那句话
        self._render_list_state()

    def _show_notice(self, text: str) -> None:
        """`notice` 参数（没带 meeting_id）：说在当前视图的状态条上。"""
        if self._view == "detail" and self._detail_mid is not None:
            self._detail_notice = (self._detail_mid, text)
            self._render_detail_state()
        else:
            self._list_notice = text
            self._render_list_state()

    def _on_refresh_clicked(self) -> None:
        self._list_note = None
        self._list_notice = ""
        self.refresh()

    # ---- 客户筛选 ----

    def set_customer_filter(self, customer_id: int, name: str = "") -> None:
        """只列这家客户名下的记录（服务器端筛）。名字只拿来显示，先过 `plain()`。"""
        self._customer_filter = (int(customer_id), present.plain(_s(name)))
        self._more_queued = False
        self._items = []
        self._total = None
        self._server_total = None
        self._loaded_once = False
        self._maybe_more = False
        self.show_list()
        self._load_list()
        self._render_list()

    def clear_customer_filter(self) -> None:
        if self._customer_filter is None:
            return
        self._customer_filter = None
        self._more_queued = False
        self._items = []
        self._total = None
        self._server_total = None
        self._loaded_once = False
        self._load_list()
        self._render_list()

    def customer_filter(self) -> Optional[Tuple[int, str]]:
        return self._customer_filter

    # ================================================================== 详情

    def open_meeting(self, mid: Any, tab: str = "") -> None:
        """打开一场（异步：先切过去说「正在取」，取回来再摆）。"""
        mid = _int(mid)
        if mid is None:
            return
        if self._view == "detail" and self._detail_mid == mid and self._detail.meeting() is not None:
            if tab:
                self._detail.set_tab(tab)
            return
        self._detail_mid = mid
        self._wanted_tab = str(tab or "")
        for gen in (self._detail_reads, self._tr_reads, self._att_reads, self._pick_reads):
            gen.bump()
        self._detail_error = None
        self._detail_note = None
        self._detail_gone = False
        if self._detail_notice is not None and self._detail_notice[0] != mid:
            self._detail_notice = None
        self._detail.clear()
        self._view = "detail"
        self._stack.setCurrentIndex(1)
        self.back_state_changed.emit()
        self._load_detail()

    def handle_back(self) -> bool:
        """壳层的「返回」/ Alt+左（2026-09-25）：开着一场会话的详情时回会话列表（与「返回会话记录」
        那颗键同一条路）；列表层不接，壳层照常回上一页。"""
        if not self.can_handle_back():
            return False
        self.show_list()
        return True

    def can_handle_back(self) -> bool:
        """详情露着 = 有一层可回。变了在 `open_meeting` / `show_list` / `_reset_data` 里 emit。"""
        return self._view == "detail"

    def show_list(self) -> None:
        """回到列表（「返回会话记录」）。开着的那一场的读取作废。"""
        if self._view == "list":
            return
        self._view = "list"
        self._stack.setCurrentIndex(0)
        self.back_state_changed.emit()
        for gen in (self._detail_reads, self._tr_reads, self._att_reads, self._pick_reads):
            gen.bump()
        self._detail_mid = None
        self._detail_error = None
        self._detail_note = None
        self._detail_notice = None
        self._detail_gone = False
        self._detail.clear()
        self._render_detail_state()
        self._sync_poll()

    def _on_detail_refresh(self) -> None:
        """人点了「重新取这一场」：连转写与补充资料也在当前页签重取（C24）——手机上重新生成了、
        新传了资料，点刷新还摆着第一次取的，就是把「列不出」说成「没有」。轮询那条路不走这里，照旧不重取。"""
        self._detail_note = None
        self._detail_notice = None
        self._poll_expired = False
        self._detail.invalidate_aux()
        self._load_detail(quiet=self._detail.meeting() is not None)

    def _load_detail(self, *, quiet: bool = False) -> None:
        mid = self._detail_mid
        if mid is None:
            return
        gen = self._detail_reads.next()
        if not quiet:
            self._detail_error = None
        self._detail_inflight += 1
        task = self._task(lambda c, _cancel, _progress: c.get_meeting(mid), "取记录详情")
        task.done.connect(lambda r, e, g=gen, m=mid: self._on_detail_loaded(g, m, r, e))
        task.finished.connect(self._on_detail_finished)
        self._start(task)
        self._render_detail_state()

    def _on_detail_loaded(self, gen: int, mid: int, result: Any, err: Any) -> None:
        if not self._detail_reads.is_current(gen) or mid != self._detail_mid:
            return
        if self._pending_writes.get(mid) and self._detail.meeting() is not None:
            # 这一场有写在路上：读回来的可能是写之前的样子，别盖掉；写回来后会再取一次（C3）
            return
        if err is not None:
            if getattr(err, "kind", "") == "not_found" and self._detail.meeting() is not None:
                # 服务器说这一场没了（手机上删了）：手上那份旧数据不再当成在转写，轮询不再每隔几秒
                # 取它一次、盯满时限还说「转写还没完成」（C25）。旧数据留着给人看，状态条说清楚。
                # 只对手上有过这一场的这么说；第一次打开就读回「不存在」（编号带错了）照下面原来的说法
                # ——说一个从没取到过的编号「已经不在了」，不如「记录 #N 没取回来：记录不存在」准
                self._detail_gone = True
                self._detail_error = None
                self._detail_note = self._message(DETAIL_GONE_TEXT, "warn")
                self._detail_notice = None
                self._render_detail_state()
                self._sync_poll()
                return
            self._detail_error = err
            self._halt_on_fatal(err, detail=True)
            self._render_detail_state()
            return
        self._detail_error = None
        self._detail_gone = False
        self._poll_halted = ""
        tab, self._wanted_tab = self._wanted_tab, ""
        self._detail.set_meeting(result, tab=tab)
        self._merge_item(result)
        if _s(_get(result, "status")) != "transcribing":
            self._drop_poll_note(lst=False)          # 转完了：那句「转写还没完成」不再成立（C23）
        self._render_detail_state()
        self._sync_poll()

    def _on_detail_finished(self) -> None:
        self._detail_inflight = max(0, self._detail_inflight - 1)
        self._render_detail_state()

    def _render_detail_state(self) -> None:
        """详情那一条状态。跳过来时带的那句话（`_detail_notice`）**打开那一场之后**才说，
        和本来要说的并排说（「正在取记录 #N」那一刻不说——那时候那一场还没打开）。"""
        p = self._detail_state
        mid = self._detail_mid
        pending = self._detail_notice
        notice = pending[1] if pending is not None and mid is not None and pending[0] == mid else ""
        note = self._detail_note
        if note is not None:
            if note[0] == "error":
                p.show_error(note[1], prefix=_with_notice(notice, note[2]), retry=note[3])
            elif note[0] == "loading":
                p.show_loading(_with_notice(notice, note[1]))
            else:
                p.show_message(_with_notice(notice, note[1]), tone=note[2])
            return
        if mid is None:
            p.clear()
            return
        if self._detail_error is not None:
            has = self._detail.meeting() is not None
            p.show_error(self._detail_error,
                         prefix=_with_notice(notice, STALE_FAILED if has else f"记录 #{mid} 没取回来："),
                         retry=self._on_detail_refresh)
            return
        if self._detail_inflight and self._detail.meeting() is None:
            p.show_loading(f"正在取记录 #{mid}……")
            return
        if notice:
            p.show_message(_sentence(notice))
            return
        p.clear()

    def _detail_say(self, text: str, tone: str = "info", tag: Any = None) -> None:
        self._detail_note = self._message(text, tone, tag)
        self._detail_notice = None             # 新的动作结果接替跳过来时带的那句话
        self._render_detail_state()

    def _spot(self, mid: Optional[int]) -> str:
        """这一场的动作结果此刻该说在哪一处：开着这一场就是详情，否则是列表。"""
        if self._view == "detail" and mid is not None and mid == self._detail_mid:
            return "detail"
        return "list"

    def _panel_say(self, mid: Optional[int], text: str, tone: str = "info") -> None:
        """动作的结果说在它所在那一处：开着这一场就说在详情上，否则说在列表上。"""
        if self._spot(mid) == "detail":
            self._detail_say(text, tone)
        else:
            self._list_say(text, tone)

    def _panel_fail(self, mid: Optional[int], err: Any, prefix: str,
                    retry: Optional[Callable[[], Any]] = None) -> None:
        if self._spot(mid) == "detail":
            self._detail_note = ("error", err, prefix, retry)
            self._detail_notice = None
            self._render_detail_state()
        else:
            self._list_note = ("error", err, prefix, retry)
            self._list_notice = ""
            self._render_list_state()

    # ---- 忙碌提示（C21）：挂在哪一处按动作开始那一刻定，收尾挂在 finished 上只摘自己那一句 ----

    def _notes(self) -> Tuple[Tuple[str, Callable[[], None]], ...]:
        return (("_detail_note", self._render_detail_state), ("_list_note", self._render_list_state))

    def _panel_busy(self, mid: Optional[int], text: str, tag: Any = None) -> None:
        """挂一句「正在……」。`tag` 认的是「这一句是谁挂上的」：结果说在人此刻看的那一处（可能已经
        不是挂的那一处了），收尾时按 tag 把自己挂的那一句摘掉（`_drop_busy`）。"""
        if self._spot(mid) == "detail":
            self._detail_note = ("loading", text, tag)
            self._render_detail_state()
        else:
            self._list_note = ("loading", text, tag)
            self._render_list_state()

    def _busy_progress(self, text: str, tag: Any) -> None:
        """下载进度：只在自己那一句还挂着时原地换字。那一句已经被别的话换掉了（人点了刷新、碰上要登录的错），
        不拿进度盖回去——盖回去就把「去设置登录」又压住了。"""
        for attr, render in self._notes():
            note = getattr(self, attr)
            if note is not None and note[0] == "loading" and note[2] is tag:
                setattr(self, attr, ("loading", str(text or note[1]), tag))
                render()
                return

    def _announce_busy(self, mid: Optional[int], text: str, tag: Any) -> None:
        """同一件事还在路上时人又点了一下：不再发请求，只把那一句挪到人此刻看的那一处（已经在那儿就不动）。"""
        spot_attr = "_detail_note" if self._spot(mid) == "detail" else "_list_note"
        for attr, _render in self._notes():
            note = getattr(self, attr)
            if note is not None and note[0] == "loading" and note[2] is tag:
                if attr == spot_attr:
                    return
                text = note[1]
        self._drop_busy(tag)
        self._panel_busy(mid, text, tag)

    def _busy_until_finished(self, task: BrainTask, tag: Any) -> None:
        """这一句忙碌提示的收尾挂在任务的 finished 上（done 没发、结果作废也摘得掉）。"""
        self._busy_live.add(tag)
        task.finished.connect(lambda t=tag: self._busy_done(t))

    def _busy_done(self, tag: Any) -> None:
        self._busy_live.discard(tag)
        self._drop_busy(tag)

    def _drop_busy(self, tag: Any) -> None:
        """摘掉某一次挂上的忙碌提示（它的结果作废了、或者说在了另一处）。别人挂的、已经换成结果的不动。"""
        for attr, render in self._notes():
            note = getattr(self, attr)
            if note is not None and note[0] == "loading" and len(note) > 2 and note[2] is tag:
                setattr(self, attr, None)
                render()

    def _drop_poll_note(self, *, detail: bool = True, lst: bool = True) -> None:
        """摘掉「转写还没完成……先停下」那一句（C23）：轮询重开了、或者那一场已经不在转写了。"""
        for attr, render in self._notes():
            if (attr == "_detail_note" and not detail) or (attr == "_list_note" and not lst):
                continue
            note = getattr(self, attr)
            if note is not None and note[0] == "message" and len(note) > 3 \
                    and note[3] == _POLL_EXPIRED_TAG:
                setattr(self, attr, None)
                render()

    def _merge_item(self, m: Any) -> None:
        """一场的最新样子（详情、PATCH 回来的全量）换进列表里，列表跟着重摆。"""
        mid = _get(m, "id")
        for i, old in enumerate(self._items):
            if _get(old, "id") == mid:
                self._items[i] = m
                self._render_list()
                return

    def _apply_meeting(self, m: Any) -> None:
        """写请求回来的那一场：详情开着就换上（同一场，页签与滚动不动），列表里也换。"""
        if self._view == "detail" and _get(m, "id") == self._detail_mid:
            self._detail.set_meeting(m)
        self._merge_item(m)
        self._sync_poll()

    def _meeting_for(self, mid: Optional[int]) -> Any:
        if mid is None:
            return None
        d = self._detail.meeting()
        if d is not None and _get(d, "id") == mid:
            return d
        for m in self._items:
            if _get(m, "id") == mid:
                return m
        return None

    # ---- 转写 / 补充资料（第一次打开那个页签时才取） ----

    def _load_transcript(self, mid: int) -> None:
        gen = self._tr_reads.next()
        task = self._task(lambda c, _cancel, _progress: c.get_transcript(mid), "取转写")
        task.done.connect(lambda r, e, g=gen, m=mid: self._on_transcript(g, m, r, e))
        self._start(task)

    def _on_transcript(self, gen: int, mid: int, result: Any, err: Any) -> None:
        if not self._tr_reads.is_current(gen):
            return
        if err is not None:
            self._detail.set_transcript_error(mid, getattr(err, "message", "") or str(err))
            if getattr(err, "needs_login", False):
                self._detail_note = ("error", err, "转写没取回来：", None)
                self._render_detail_state()
            return
        self._detail.set_transcript(mid, list(result or []))

    def _load_attachments(self, mid: int) -> None:
        gen = self._att_reads.next()
        task = self._task(lambda c, _cancel, _progress: c.list_attachments("meeting", mid),
                          "取补充资料")
        task.done.connect(lambda r, e, g=gen, m=mid: self._on_attachments(g, m, r, e))
        self._start(task)

    def _on_attachments(self, gen: int, mid: int, result: Any, err: Any) -> None:
        if not self._att_reads.is_current(gen):
            return
        if err is not None:
            self._detail.set_attachments_error(mid, getattr(err, "message", "") or str(err))
            if getattr(err, "needs_login", False):
                self._detail_note = ("error", err, "补充资料没取回来：", None)
                self._render_detail_state()
            return
        self._detail.set_attachments(mid, list(result or []))

    def _open_attachment(self, att: Any) -> None:
        aid = _int(_get(att, "id"))
        if aid is None:
            return
        mid = self._detail_mid
        if aid in self._opening:
            # 这一份还在下（C27）：连点两下就是两个线程写同一份缓存，先下完的那个改名撞上另一个还开着的
            # 句柄，会报一句「存不进本机缓存目录」的假话。只说一句「正在下载」，不再发请求
            self._announce_busy(mid, ATTACHMENT_BUSY, self._opening[aid])
            return
        filename = _s(_get(att, "filename"))
        tag = object()
        self._opening[aid] = tag
        self._panel_busy(mid, ATTACHMENT_BUSY, tag)
        # 把列表里那一项整个交进去（`attachment=`）：落盘的后缀按白名单与它的 kind / mime 定，
        # 缓存命中与下载完成时按它登记的大小、sha256 核对（原文件名只拿来显示，R1#4 / R3#1）
        task = self._task(lambda c, cancel, progress: c.download_attachment(
            aid, filename=filename, attachment=att, cancel=cancel, progress=progress), "下载补充资料")
        task.progress.connect(lambda text, t=tag: self._busy_progress(text, t))
        task.done.connect(lambda r, e, m=mid, a=att: self._on_file_ready(
            m, r, e, "资料", "程序", retry=lambda a_=a: self._open_attachment(a_)))
        task.finished.connect(lambda a_=aid: self._opening.pop(a_, None))
        self._busy_until_finished(task, tag)
        self._start(task)

    # ================================================================== 播放 / 纪要 / 生成复盘

    def play(self, mid: Any = None) -> None:
        """下载这场录音到本机缓存，再交给电脑上的播放器（不在程序里放）。"""
        mid = _int(mid)
        m = self._meeting_for(mid)
        if m is None:
            return
        why = play_block_reason(m)
        if why:
            self._panel_say(mid, why + "。", "warn")
            return
        if mid in self._playing:
            self._announce_busy(mid, AUDIO_BUSY, self._play_tags.get(mid))
            return
        sha = _s(_get(m, "audio_sha256")) or None
        tag = object()
        self._playing.add(mid)
        self._play_tags[mid] = tag
        self._panel_busy(mid, AUDIO_BUSY, tag)
        task = self._task(lambda c, cancel, progress: c.download_audio(
            mid, audio_sha256=sha, cancel=cancel, progress=progress), "下载录音")
        task.progress.connect(lambda text, t=tag: self._busy_progress(text, t))
        task.done.connect(lambda r, e, m_=mid: self._on_file_ready(
            m_, r, e, "录音", "播放器", retry=lambda x=m_: self.play(x)))
        task.finished.connect(lambda m_=mid: (self._playing.discard(m_), self._play_tags.pop(m_, None)))
        self._busy_until_finished(task, tag)
        self._start(task)

    def _on_file_ready(self, mid: Optional[int], path: Any, err: Any, what: str, app: str, *,
                       retry: Optional[Callable[[], Any]] = None) -> None:
        if err is not None:
            # 「这种格式为了安全不下载」（unsupported）重试也还是不下：不摆重试键，只说原因
            if getattr(err, "kind", "") == "unsupported":
                retry = None
            self._panel_fail(mid, err, f"{what}没下载下来：", retry)
            return
        from bll import files_open

        p = Path(str(path))
        ok, _why = files_open.open_file(p)
        # 文件名是服务器给的（资料的原名）：上状态条之前先过 plain()（R3#5）。目录是本机缓存目录，
        # 不过 plain()——那一道会剥下划线之类的记号，路径就不对了
        name = present.plain(p.name) or what
        if ok:
            self._panel_say(mid, f"已用电脑上的{app}打开{what}（{name}）。")
        else:
            suffix = present.plain(p.suffix.lstrip(".")) or "这种"
            self._panel_say(mid, f"{what}下载好了，但电脑上没能打开它：可能没有装能打开 {suffix} 格式的{app}。"
                                 f"文件在：{p.parent}（{name}）", "warn")

    def copy_minutes(self, mid: Any = None) -> None:
        """取纪要原文、过 `present.plain()` 变纯文字，放进剪贴板（好贴进微信）。"""
        mid = _int(mid)
        m = self._meeting_for(mid)
        if m is None:
            return
        if _s(_get(m, "status")) != "analyzed":
            self._panel_say(mid, present.MINUTES_NOT_READY + "。", "warn")
            return
        tag = object()
        self._panel_busy(mid, "正在取纪要……", tag)
        task = self._task(lambda c, _cancel, _progress: c.minutes_text(mid), "取纪要")
        task.done.connect(lambda r, e, m_=mid: self._on_minutes(m_, r, e))
        self._busy_until_finished(task, tag)
        self._start(task)

    def _on_minutes(self, mid: Optional[int], text: Any, err: Any) -> None:
        if err is not None:
            self._panel_fail(mid, err, "纪要没取回来：", lambda m_=mid: self.copy_minutes(m_))
            return
        clean = present.plain(text)
        if not clean:
            self._panel_say(mid, "服务器返回的纪要是空的，请稍后重试。", "warn")
            return
        QGuiApplication.clipboard().setText(clean)
        self._panel_say(mid, present.MINUTES_COPIED)

    def finish(self, mid: Any = None) -> None:
        """「生成复盘」：只对录音超时已停、云端有录音的那种（`finish_meeting`）。"""
        mid = _int(mid)
        m = self._meeting_for(mid)
        if m is None:
            return
        if _s(_get(m, "status")) != "stopped" or is_note(m) \
                or _s(_get(m, "share_state")) == "local":
            self._panel_say(mid, "只有「录音超时已停」、录音已经传上来的那种能在这里生成复盘。", "warn")
            return
        if _get(m, "has_audio") is not True:
            self._panel_say(mid, "云端还没有这场的录音，要在手机上补传后才能生成复盘。", "warn")
            return
        # C3：一生成，服务器就不再收这一场的录音（transcribing 之后 upload_audio 回 409），手机上没传完的块
        # 永远传不上来、补传入口也跟着消失。电脑版看不见手机上还有没有块，只能先照实问一句
        if not self._confirm(FINISH_CONFIRM_TITLE, FINISH_CONFIRM_BODY, FINISH_CONFIRM_OK):
            return
        tag = object()
        self._panel_busy(mid, "正在提交生成复盘……", tag)
        self._start_write(mid, lambda c, _cancel, _progress: c.finish_meeting(mid), "正在提交生成复盘",
                          lambda seq, r, e, m_=mid: self._on_finished_meeting(m_, seq, r, e),
                          busy_tag=tag)

    def _on_finished_meeting(self, mid: int, seq: int, status: Any, err: Any) -> None:
        latest = self._write_done(mid, seq)
        if err is not None:
            self._panel_fail(mid, err, "没提交成：")
            self._after_write(mid, err)
            return
        new = _s(status) or "transcribing"
        if latest:
            for m in (self._detail.meeting(), *[x for x in self._items if _get(x, "id") == mid]):
                if m is not None and _get(m, "id") == mid and not isinstance(m, dict):
                    try:
                        m.status = new
                    except AttributeError:
                        pass
        self._poll_expired = False
        self._panel_say(mid, FINISH_DONE)
        self._render_list()
        if latest and self._view == "detail" and mid == self._detail_mid \
                and self._detail.meeting() is not None:
            self._detail.set_meeting(self._detail.meeting())
        self._after_write(mid, None)

    # ================================================================== 本场信息与改关联

    def open_info(self) -> str:
        """「本场信息」小窗：选了哪一项就接着开对应的挑选窗。返回选中的动作串（取消 = 空串）。"""
        m = self._detail.meeting()
        if m is None:
            return ""
        if not self._exec_dialogs:
            if self._last_info is not None:
                self._last_info.deleteLater()
            self._last_info = VisitInfoDialog(self.dialog_parent(), m)
            return ""
        action = VisitInfoDialog.ask(self.dialog_parent(), m)
        if action:
            self.run_info_action(action)
        return action

    def run_info_action(self, action: str, mid: Any = None) -> None:
        """执行「本场信息」里选中的那一项（测试与 Win7 排查也从这里进）。"""
        mid = _int(mid) if mid is not None else self._detail_mid
        if action == ACTION_CUSTOMER:
            self._pick_customer(mid)
        elif action == ACTION_CONTACT:
            self._pick_contact(mid)
        elif action == ACTION_PURPOSE:
            self._pick_purpose(mid)
        elif action == ACTION_KIND:
            self._pick_kind(mid)
        elif action == ACTION_SHARE:
            self._toggle_share(mid)
        elif action == ACTION_DELETE:
            self.delete(mid)

    def _pick_customer(self, mid: Any) -> None:
        mid = _int(mid)
        m = self._meeting_for(mid)
        if m is None:
            return
        current = _get(m, "customer_id")
        picked = CustomerPickDialog.choose(
            self.dialog_parent(), exec_dialog=self._exec_dialogs, on_login=self._go_login,
            title="关联客户", current_id=current if isinstance(current, int) else None,
            allow_clear=isinstance(current, int), clear_text="解除关联",
            client_factory=self.client_factory)
        if picked is None:
            return
        if picked is CustomerPickDialog.CLEAR:
            self._patch(mid, "客户", "已解除关联。", customer_id=None)
            return
        cid = _get(picked, "id")
        if not isinstance(cid, int) or isinstance(cid, bool):
            return
        name = present.plain(_get(picked, "name")) or f"客户 #{cid}"
        self._patch(mid, "客户", f"已关联到「{name}」。", customer_id=cid)

    def _pick_contact(self, mid: Any) -> None:
        mid = _int(mid)
        m = self._meeting_for(mid)
        if m is None:
            return
        cid = _get(m, "customer_id")
        if not isinstance(cid, int) or isinstance(cid, bool):
            self._panel_say(mid, "先关联客户，才能指定联系人。", "warn")
            return
        gen = self._pick_reads.next()
        tag = object()
        self._panel_busy(mid, CONTACTS_BUSY, tag)
        task = self._task(lambda c, _cancel, _progress: c.get_customer(cid), "取联系人")
        task.done.connect(lambda r, e, g=gen, m_=mid, t=tag: self._on_contacts(g, m_, r, e, t))
        # C4：结果因代次作废（人离开了页面 / 换了一场）时 done 那头什么都不说——忙碌提示的收尾挂在
        # finished 上：还挂着的是这一次那句，就摘掉；已经换成结果或别人的提示，不动
        self._busy_until_finished(task, tag)
        self._start(task)

    def _on_contacts(self, gen: int, mid: Optional[int], customer: Any, err: Any,
                     tag: Any = None) -> None:
        if not self._pick_reads.is_current(gen):
            return
        if err is not None:
            self._panel_fail(mid, err, "联系人没取回来：", lambda m_=mid: self._pick_contact(m_))
            return
        self._drop_busy(tag)                     # 只摘自己那一句，别人挂的「正在……」不动（C21）
        m = self._meeting_for(mid)
        contacts = [c for c in (_get(customer, "contacts") or []) if isinstance(_get(c, "id"), int)]
        if not contacts:
            self._panel_say(mid, NO_CONTACTS_TEXT, "warn")
            return
        labels = {}
        options = []
        for c in contacts:
            cname = present.plain(_get(c, "name"))
            parts = [cname or f"联系人 #{_get(c, 'id')}"]
            for extra in (present.plain(_get(c, "role")), present.plain(_get(c, "phone"))):
                if extra:
                    parts.append(extra)
            label = " · ".join(parts)
            labels[_get(c, "id")] = cname or label
            options.append((_get(c, "id"), label))
        current = _get(m, "contact_id")
        name = present.plain(_get(customer, "name"))
        picked = ChoiceDialog.choose(
            self.dialog_parent(), "联系人", options, current=current, prompt=CONTACT_PROMPT,
            note=f"客户：{name}" if name else "",
            clear_text="不指定联系人" if isinstance(current, int) else "",
            exec_dialog=self._exec_dialogs)
        if picked is None:
            return
        if picked is ChoiceDialog.CLEAR:
            self._patch(mid, "联系人", "已改成不指定联系人。", contact_id=None)
            return
        self._patch(mid, "联系人", f"联系人已改成「{labels.get(picked, picked)}」。", contact_id=picked)

    def _pick_purpose(self, mid: Any) -> None:
        mid = _int(mid)
        m = self._meeting_for(mid)
        if m is None:
            return
        current = _s(_get(m, "visit_purpose")) or None
        picked = ChoiceDialog.choose(
            self.dialog_parent(), "目的", list(_settings().visit_purposes), current=current,
            prompt=PURPOSE_PROMPT, note=PURPOSE_NOTE,
            clear_text="清除标注" if current else "", exec_dialog=self._exec_dialogs)
        if picked is None:
            return
        tail = KIND_OR_PURPOSE_NOTE if _s(_get(m, "status")) == "analyzed" else ""
        if picked is ChoiceDialog.CLEAR:
            self._patch(mid, "目的", "目的已清除。" + tail, visit_purpose=None)
            return
        # 服务器上存的目的不在清单里时，挑选窗多摆一项、选中返回的是原值（C30）：说给人听的那一句先过
        # plain()，发给服务器的仍是原值（一个字不动）
        shown = present.plain(str(picked)) or "清单外的值"
        self._patch(mid, "目的", f"目的已改成「{shown}」。" + tail, visit_purpose=picked)

    def _pick_kind(self, mid: Any) -> None:
        mid = _int(mid)
        m = self._meeting_for(mid)
        if m is None:
            return
        kind, inferred = _kind_parts(_get(m, "conversation_kind"))
        options = [(k, present.kind_label(k)) for k in _settings().conversation_kinds]
        picked = ChoiceDialog.choose(
            self.dialog_parent(), "对话性质", options, current=kind or None, prompt=KIND_PROMPT,
            note=present.KIND_PICK_NOTE_INFERRED if inferred else present.KIND_PICK_NOTE,
            clear_text=present.KIND_CLEAR_TEXT if kind else "", exec_dialog=self._exec_dialogs)
        if picked is None:
            return
        tail = KIND_OR_PURPOSE_NOTE if _s(_get(m, "status")) == "analyzed" else ""
        if picked is ChoiceDialog.CLEAR:
            self._patch(mid, "对话性质", "对话性质已交回 AI 判定。" + tail, conversation_kind=None)
            return
        self._patch(mid, "对话性质", f"对话性质已改成「{present.kind_label(picked)}」。" + tail,
                    conversation_kind=picked)

    def _patch(self, mid: Optional[int], what: str, done_text: str, **fields: Any) -> None:
        if mid is None:
            return
        tag = object()
        self._panel_busy(mid, f"正在保存{what}……", tag)
        self._start_write(mid, lambda c, _cancel, _progress: c.patch_meeting(mid, **fields),
                          f"正在改这场的{what}",
                          lambda seq, r, e, m_=mid, w=what, t=done_text:
                          self._on_patched(m_, seq, w, t, r, e), busy_tag=tag)

    def _on_patched(self, mid: int, seq: int, what: str, done_text: str, result: Any,
                    err: Any) -> None:
        latest = self._write_done(mid, seq)
        if err is not None:
            self._panel_fail(mid, err, f"{what}没改成：")
            self._after_write(mid, err)
            return
        # 不是最新那一次写的回应（后发的那次先回来了）：只说结果，不上屏——上屏就是拿旧样子盖新样子
        if result is not None and latest:
            self._apply_meeting(result)
        self._panel_say(mid, done_text)
        self._after_write(mid, None)

    def _toggle_share(self, mid: Any) -> None:
        mid = _int(mid)
        m = self._meeting_for(mid)
        if m is None:
            return
        state = _get(m, "share_state")
        why = share_block_reason(state)
        if why:
            self._panel_say(mid, why + "。", "warn")
            return
        want = _s(state) != "shared"
        tag = object()
        self._panel_busy(mid, "正在共享给运营……" if want else "正在撤回共享……", tag)
        self._start_write(mid, lambda c, _cancel, _progress: c.set_share(mid, want), "正在改共享",
                          lambda seq, r, e, m_=mid, w=want: self._on_shared(m_, seq, w, r, e),
                          busy_tag=tag)

    def _on_shared(self, mid: int, seq: int, want: bool, result: Any, err: Any) -> None:
        latest = self._write_done(mid, seq)
        if err is not None:
            self._panel_fail(mid, err, "共享没改成：")
            self._after_write(mid, err)
            return
        if result is not None and latest:
            self._apply_meeting(result)
        self._panel_say(mid, SHARED_TEXT if want else present.UNSHARED_DONE)
        self._after_write(mid, None)

    def _build_customer(self, name: str) -> None:
        """「建档并关联」：去客户页新建一家（名称预填录音里识别出的），建完那边把这场关联上。"""
        mid = self._detail_mid
        if mid is None:
            return
        self.go("customers", {"focus": "new", "name": str(name or ""), "link_meeting_id": mid})

    def _go_login(self) -> None:
        self.go("settings", {"focus": "account"})

    # ================================================================== 写（C2 / C3）

    def _start_write(self, mid: int, job: Callable[..., Any], label: str,
                     on_done: Callable[[int, Any, Any], Any], *, busy_tag: Any = None) -> int:
        """发一次写。这一场记一个新的写序号（回来时据此判「是不是最新那一次」），记为「在路上」，
        并作废写之前发出去的详情读取（它们读的是写之前的样子）。`on_done(序号, 结果, 错)`。
        `busy_tag`：这次写挂的那句「正在……」，收尾时摘掉（C21）。返回写序号。"""
        self._write_counter += 1
        seq = self._write_counter
        self._write_seq[mid] = seq
        self._pending_writes.setdefault(mid, set()).add(seq)
        if mid == self._detail_mid:
            self._detail_reads.bump()
        task = self._task(job, label, writes=True)
        task.done.connect(lambda r, e, s=seq: on_done(s, r, e))
        # 兜底：万一 done 没发（线程被杀），「在路上」也要划掉，不然这一场的读取永远被挡着
        task.finished.connect(lambda m=mid, s=seq: self._write_end(m, s))
        if busy_tag is not None:
            self._busy_until_finished(task, busy_tag)
        self._start(task)
        return seq

    def _write_end(self, mid: int, seq: int) -> None:
        live = self._pending_writes.get(mid)
        if live is not None:
            live.discard(seq)
            if not live:
                del self._pending_writes[mid]

    def _write_done(self, mid: int, seq: int) -> bool:
        """写回来了：划掉「在路上」，返回它是不是这一场最新那一次写。"""
        self._write_end(mid, seq)
        return self._write_seq.get(mid) == seq

    def _after_write(self, mid: Optional[int], err: Any) -> None:
        """写回来之后：写之前发出去的读取一律作废，再安静地重取——写成了重取列表；开着这一场就重取详情
        （写失败也取，看看服务器上到底是什么样；要登录 / 没权限这类重取也没用的不取）。"""
        fatal = getattr(err, "kind", "") in _FATAL_KINDS
        if err is None:
            self._list_reads.bump()
            if self._entered:
                self._load_list(quiet=True)
        if mid is not None and mid == self._detail_mid and self._view == "detail":
            self._detail_reads.bump()
            if self._entered and not fatal:
                self._load_detail(quiet=self._detail.meeting() is not None)
        self._sync_poll()

    # ================================================================== 删除 / 待办

    def delete(self, mid: Any = None) -> None:
        """删这场录音：先问一句（危险动作，缺省焦点在「取消」），再 DELETE。已共享的 409 原话照说。"""
        mid = _int(mid)
        if mid is None or self._meeting_for(mid) is None:
            return
        if not self._confirm(DELETE_CONFIRM_TITLE, DELETE_CONFIRM_BODY, DELETE_CONFIRM_OK):
            return
        tag = object()
        self._panel_busy(mid, "正在删除这场录音……", tag)
        self._start_write(mid, lambda c, _cancel, _progress: c.delete_meeting(mid), "正在删除这场录音",
                          lambda seq, r, e, m_=mid: self._on_deleted(m_, seq, e), busy_tag=tag)

    def _on_deleted(self, mid: int, seq: int, err: Any) -> None:
        self._write_done(mid, seq)
        if err is not None:
            self._panel_fail(mid, err, "没删成：")
            self._after_write(mid, err)
            return
        # C2：删之前发出去的列表读取（安静刷新、轮询）晚回来会把它摆回去——先作废它们，
        # 再记进本地的已删名单：之后读回来的结果里一律滤掉，直到删之后发出去的读取确认它也没了
        self._list_reads.bump()
        self._tombstones[mid] = self._list_reads.value
        before = len(self._items)
        self._items = [m for m in self._items if _get(m, "id") != mid]
        if self._total is not None and len(self._items) < before:
            self._total = max(0, self._total - 1)
        if self._view == "detail" and self._detail_mid == mid:
            self.show_list()
        self._list_note = self._message(DELETED_TEXT)
        self._list_notice = ""
        self._render_list()
        self._after_write(mid, None)

    def _confirm(self, title: str, body: str, confirm_text: str) -> bool:
        """问一句。`_confirm_dialogs=False` 直接放行（测试用）；`_exec_dialogs=False` 只建不弹、
        按没确认算——没人点「删除」就不该删。QDialog 不是 QMessageBox。"""
        if not self._confirm_dialogs:
            return True
        dlg = _make_confirm(self.dialog_parent(), title, body, confirm_text)
        if not self._exec_dialogs:
            if self._last_confirm is not None:
                self._last_confirm.deleteLater()
            self._last_confirm = dlg
            return False
        try:
            return int(dlg.exec()) == 1
        finally:
            dlg.deleteLater()

    def _on_todo(self, card_id: int, resolved: bool) -> None:
        mid = self._detail_mid
        if mid is None:
            return
        seq = self._start_write(mid, lambda c, _cancel, _progress: c.set_card(mid, card_id,
                                                                                resolved=resolved),
                                "正在改待办",
                                lambda s, r, e, m_=mid, c_=card_id: self._on_todo_done(m_, c_, s, r, e))
        self._todo_seq[(mid, card_id)] = seq

    def _on_todo_done(self, mid: int, card_id: int, seq: int, card: Any, err: Any) -> None:
        self._write_done(mid, seq)
        # 回滚与上屏按**这张卡**最新那一次判，不按这一场（C22）：先勾 A、再勾 B，A 没存上时它不是这一场
        # 最新的写，照「按场」判就不放回去，A 在界面上一直显示已勾，服务器上其实没改
        latest = self._todo_seq.get((mid, card_id)) == seq
        if latest:
            self._todo_seq.pop((mid, card_id), None)
        if self._detail.mid() != mid:
            if err is not None:
                self._list_note = ("error", err, "待办没改成：", None)
                self._list_notice = ""
                self._render_list_state()
            self._after_write(mid, err)
            return
        if err is not None:
            # 后面又勾过一次（还在路上或已经回来）：框上是人最后那一下，不拿这一次的失败去翻它
            if latest:
                self._detail.revert_todo(card_id)
            self._detail_note = ("error", err, "待办没改成：", None)
            self._detail_notice = None
            self._render_detail_state()
            self._after_write(mid, err)
            return
        if card is not None and latest:
            self._detail.apply_card(card)
        self._after_write(mid, None)

    # ================================================================== 「···」菜单

    def show_card_menu(self, mid: Any = None) -> QMenu:
        """一张卡片的「···」菜单：查看 / 关联客户… / 复制纪要 / 删除这场录音。

        `mid` 为空时对第一张卡片弹（给 Win7 排查脚本用）；一张卡片都没有时弹一个全置灰、
        每项都说为什么的菜单，不抛。菜单在 `QCursor.pos()` 弹（Qt5 没有 `globalPosition()`）。
        """
        mid = _int(mid)
        if mid is None:
            first = self._list.first_meeting()
            mid = _int(_get(first, "id")) if first is not None else None
        m = self._meeting_for(mid)
        menu = QMenu(self.dialog_parent())
        menu.setObjectName("visitCardMenu")
        menu.setToolTipsVisible(True)
        view = menu.addAction(MENU_VIEW)
        link = menu.addAction(MENU_LINK)
        copy = menu.addAction(MENU_COPY)
        menu.addSeparator()
        delete = menu.addAction(MENU_DELETE)
        if m is None:
            for act in (view, link, copy, delete):
                act.setEnabled(False)
                act.setToolTip(MENU_EMPTY_TIP)
        else:
            view.triggered.connect(lambda _c=False, x=mid: self.open_meeting(x))
            link.setToolTip("把这场挂到一家客户名下（或换一家、解除关联）")
            link.triggered.connect(lambda _c=False, x=mid: self._pick_customer(x))
            ready = _s(_get(m, "status")) == "analyzed"
            copy.setEnabled(ready)
            copy.setToolTip("" if ready else present.MINUTES_NOT_READY)
            copy.triggered.connect(lambda _c=False, x=mid: self.copy_minutes(x))
            delete.setToolTip("录音原件会被真删、找不回来；转写与复盘会留着")
            delete.triggered.connect(lambda _c=False, x=mid: self.delete(x))
        if self._last_menu is not None:
            try:
                self._last_menu.deleteLater()
            except RuntimeError:
                pass
        self._last_menu = menu
        if self._exec_dialogs:
            menu.exec(QCursor.pos())
        return menu

    # ================================================================== 轮询

    def _has_transcribing_items(self) -> bool:
        return any(_s(_get(m, "status")) == "transcribing" and _s(_get(m, "share_state")) != "local"
                   for m in self._items)

    def _has_transcribing(self) -> bool:
        if self._has_transcribing_items():
            return True
        d = self._detail.meeting()
        # 读回来「记录不存在」的那一场不算（C25）：手上那份旧数据还写着转写中，可它已经没了
        return (self._view == "detail" and d is not None and not self._detail_gone
                and _s(_get(d, "status")) == "transcribing")

    def _halt_on_fatal(self, err: Any, *, detail: bool = False) -> None:
        """读取碰上重试也没用的错（要登录、没权限、没配地址、断网、地址不在授权名单）：轮询当场停下（C5），
        不再每隔几秒打一次。那一处要是还挂着一句过时的动作结果、或者一句「正在……」，都让位给这个错
        ——它挡着「去设置登录」（C21：挂着的「正在下载」照样压住它）。"""
        if getattr(err, "kind", "") not in _FATAL_KINDS:
            return
        self._poll_halted = str(getattr(err, "kind", ""))
        self._stop_poll()
        attr = "_detail_note" if detail else "_list_note"
        note = getattr(self, attr)
        if note is not None and note[0] in ("message", "loading"):
            setattr(self, attr, None)

    def _sync_poll(self) -> None:
        want = (self._entered and self.isVisible() and not self._poll_expired
                and not self._poll_halted
                and self._has_transcribing())
        if want and not self._poll_timer.isActive():
            s = _settings()
            self._poll_timer.start(max(1000, int(float(s.poll_interval_s) * 1000)))
            if self._poll_since is None:
                self._poll_since = time.monotonic()
            self._drop_poll_note()               # 轮询重开了：「先停下」那句不再成立（C23）
        elif not want:
            self._stop_poll(keep_clock=self._has_transcribing())

    def _stop_poll(self, *, keep_clock: bool = False) -> None:
        if self._poll_timer.isActive():
            self._poll_timer.stop()
        if not keep_clock:
            self._poll_since = None

    def _poll_tick(self) -> None:
        if self._poll_halted:
            # 上一轮碰上了要登录 / 没权限这类错：再打也是同样的错，停着等人处理（C5）
            self._stop_poll()
            return
        s = _settings()
        if self._poll_since is not None \
                and time.monotonic() - self._poll_since > float(s.poll_max_minutes) * 60:
            self._stop_poll()
            self._poll_expired = True
            text = (f"转写还没完成：已经自动刷新了 {int(s.poll_max_minutes)} 分钟，先停下；"
                    "稍后点「刷新」再看。")
            # 带记号（C23）：轮询重开、那一场转完了，按它摘掉——不许轮询在跑、界面却说停了
            if self._view == "detail" and self._detail_mid is not None:
                self._detail_say(text, "warn", _POLL_EXPIRED_TAG)
            else:
                self._list_say(text, "warn", _POLL_EXPIRED_TAG)
            return
        if not self._has_transcribing():
            self._stop_poll()
            return
        # 人刚点了「加载更多」还没回来：这一轮不整页重取（重取会让那一页作废，人得再点一次）
        if self._list_inflight == 0 and not self._more_inflight:
            self._load_list(quiet=True)
        d = self._detail.meeting()
        if self._view == "detail" and d is not None and _s(_get(d, "status")) == "transcribing" \
                and not self._detail_gone \
                and self._detail_inflight == 0 and not self._pending_writes.get(self._detail_mid):
            self._load_detail(quiet=True)

    # ================================================================== 查（测试与截图用）

    def poll_active(self) -> bool:
        return self._poll_timer.isActive()

    def current_view(self) -> str:
        return self._view

    def list_widget(self) -> VisitList:
        return self._list

    def detail_widget(self) -> VisitDetail:
        return self._detail

    def list_state(self) -> StatePanel:
        return self._list_state

    def detail_state(self) -> StatePanel:
        return self._detail_state

    def search_box(self) -> QLineEdit:
        return self._search

    def status_chips(self) -> ChoiceChips:
        return self._chips

    def items(self) -> List[Any]:
        return list(self._items)

    def count_text(self) -> str:
        return self._count_badge.text() if not self._count_badge.isHidden() else ""

    def search_hint(self) -> str:
        return self._hint.text() if not self._hint.isHidden() else ""

