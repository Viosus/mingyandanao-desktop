# -*- coding: utf-8 -*-
"""「客户」页（page key = customers）：明言大脑手机版服务器上的客户档案，电脑上看、建、改、删（2026-09-25 P8a）。

数据在哪
--------
客户档案存在明言大脑手机版的服务器上（手机端和电脑版共用同一份），**电脑版不另存一份**，
每次进页现取（`bll/brain/` 的客户端层，线程在 `activity/brain_tasks.BrainTask`）。
销售只看得见自己名下的客户，管理员看得见全部（服务器的口径，这里照说、不自己放宽也不收紧）。
它和资源页那份「合同用的客户资料」（本机库 customers 表）是**两回事**：这里建的客户不会自动
进合同的甲方落款；标题行那颗「双端同步」（2026-09-25 拍板单向「同步到本机」、09-27 落地；
2026-10-03 改双向）点了才把两边对一遍——先在后台读两边、算出清单，人在清单窗
（`ui/widgets/brain/customer_sync_dialog.py`）里认「可能是同一家」、勾、选，点了「同步」才在后台写
（`bll/brain/sync_customers.py`，口径见它的文件头），不自动跑。读好的时候人不在这一页，回来时
状态条上说一句、摆一颗「看清单」；再点「双端同步」就丢掉那一份、重读一遍（隔久了的清单不拿来写）。

页面长什么样
------------
页内一个 `QStackedWidget`，两层：
- **列表**：标题行（客户 · 数目 · 搜索框 · 刷新 · 新建客户）→ 可见范围那一句 → `StatePanel` →
  卡片网格（`ui/widgets/card_grid.CardGridView`，得到那样的圆角卡片；双击 / 回车打开）
  → 「加载更多（共 N 家）」。卡片的右键、「···」、菜单键弹的是**同一份**菜单
  （`ui/widgets/table_menu.install_card_menu`，同资源页；本页往里加「在资源里找这家的合同」「删除客户…」）。
- **编辑区**：返回客户列表 · 客户名 · 在资源里找这家的合同 → `StatePanel` → 表单
  （`ui/widgets/brain/customer_editor.CustomerEditor`）+ 历史记录 + 上次这家（`RecapView`）→ 删除客户 / 保存。

几条口径（别退回去）
--------------------
1. **状态句只在一处说**（每个视图一个 `StatePanel`）；**「列不出」绝不说成「没有」**：连不上、超时、
   401、本进程断网时写「客户列表没取回来：原因」，绝不写「还没有客户」，数目角标也不写 0。
2. **搜索防抖**：打字停手 `customers.search_debounce_ms` 毫秒才问服务器，回车立刻问；读请求带代次
   （`ReadGeneration`），先发后到的旧结果丢掉。
3. **写请求的结果永远不丢**（保存、删除）：人点了，成没成都要交代；写的途中「保存 / 删除 / 返回 /
   新建客户」置灰（2026-09-28 铁律 12 起灰着不说为什么——原先每颗置灰的键都挂 tooltip 说原因，删掉）。
   写请求各带一个序号：一趟写的收尾（`finished`）只在它还是最新那一趟时才放开按钮——
   「仍然保存」是在上一趟的结果里发出去的，上一趟收尾时不许把正在跑的这一趟当成做完了。
   **新建超时 / 断连不给「重试」**：请求可能已经到了服务器，再发一次就多出一家同名客户；
   说「不确定存上没有」，给「刷新列表」去按名字查一次，草稿留着由人决定要不要重存。
   「刷新列表」**把匹配的翻页查完**，只认「自己名下、建档时间不早于点保存那一刻」的同名客户是
   刚才那一次（P8a 第二轮复核 C10：只看第一页会把刚存上的那家说成「没存上」，管理员看得到的别家
   同名老客户会被说成「刚才存上了」）；说不准就说说不准。这次没交代清楚的新建记在
   `_unsure_create`（C11）：被身份失效的锁顶掉的那句话解锁时重新说；人再点「保存」先去查、
   不直接再发一次新建；查过「已经有了」或「说不准」（看不出是不是刚才那一次 / 没查完）还点保存，
   先提醒一次、再点才真的新建（第二轮核验：说不准的那种原先每次点保存都只是再查一遍，永远建不了）；
   查清楚了或人放弃草稿才清掉。余量 `_CREATED_SLACK_S` 是代码层缺省，设置里有 `created_slack_s` 就听设置的。
   **改已有客户超时 / 断连同样说「不确定存上没有」**（C15），动作键是「重新读一遍」不是「重试」
   （重试会先重读，自己刚才那次改动被说成「手机上改过」）；重读回来已经是人要的样子就说「已经存上了」。
   发出去的那一份记在 `_unsure_update`：解锁时那句话重新说；人再点「保存」先重读一遍。**上一趟其实存上了、
   人之后又改了几格**，不许当成「别处改过」（第二轮核验对 C15 的延伸：原先弹冲突框，缺省的「重新载入」
   把之后改的丢了、还说「你刚才的改动没有保存」）——`CustomerDraft.rebase_after` 认出上一趟落地了，
   就以服务器现在那份为底、只留之后改的那几格（换底，`_rebase_on`），说清「那次存上了、之后的还没存」。
   建档后关联记录那一步超时，也说「不确定关联上没有」，不说「没能关联过去」。
4. **保存只发改了的**（`CustomerDraft.diff_patch`）；没改动就说「没有改动，不用保存。」、一个请求都不发。
   要带联系人清单（全量语义，缺席的会被删）时**先重读一次**：服务器上的改动时间变了（手机上刚改过），
   先问人「重新载入 / 仍然保存」——拿自己这份覆盖掉别人的改动，比没保存更糟。
   注意：确认框只有两颗键，按 Esc 关窗算「重新载入」（本机没存的改动丢掉，服务器上谁的都不覆盖）。
   **「仍然保存」不许照发旧的那份 PATCH**（P8a 复核 R1#3）：手机上删掉的联系人，旧 PATCH 里还带着它的 id，
   服务器回 400、人再点又 400，死循环。改成拿重读回来的那一份重新对齐（`overwrite_patch`）：
   id 已经不在的联系人去掉 id、当新建发（对话框承诺的就是「用你这份覆盖」，把对方删掉的人加回来）；
   标量字段只发**人这次改过的**、而且和重读回来那份还不一样的——人没碰过的字段不许拿旧值盖回去。
   **开户银行与银行账号在服务器上是同一格 `bank_info`（整格替换）**（P8a 第二轮复核 C4 / C17）：
   带它时同样先重读，人改过的子格用草稿的、没改过的用重读回来的，拼成整格再发——只改了开户行，
   手机上刚改的账号不许被打开时的旧值盖回去（只带它、不带联系人时不问人：标量字段本来就是
   「人碰过的以这一次为准」）。「仍然保存」那条路同样按子格合并。
   重读回来已经是人要的样子（上一趟超时其实存上了）就说「已经存上了」，不进冲突框（C15）。
   **人已经切去别的页时撞上冲突不当场弹框**（C19）：缺省键和 Esc 都是「重新载入」，他在别处按一下
   回车草稿就没了；记在 `_pending_conflict`、在编辑区写明，回到这一页再问（也可以点「现在决定」）。
   本机身份失效锁着时同样不问（选「仍然保存」就是没身份时发写请求）：解锁后在编辑区写明、点「现在决定」再问。
5. **本机身份失效 ≠ 换了账号**（P8a 复核 R2#1）：离线太久、令牌过期时本机取不到账号名（空串），
   而设置页每露面一次都会通知一遍身份变了。只有**新旧账号名都不为空而且不同**才清空（「账号换了」）；
   现在没身份时草稿与列表都留着，编辑区锁住（置灰）并在状态条上说出原因，
   登录回同一个账号就解锁接着编辑。401 / 没登录时同样保住草稿，只在编辑区说原因（2026-09-28 铁律 12 起
   不再摆「去设置登录」那颗只为指路的键）。锁着时卡片菜单里的「删除客户…」与编辑区那颗一样灰着（C18）。
6. **`refresh()` 在编辑区打开时绝不重建编辑区**（doc 21 §五.10）：只重取历史记录与「上次这家」；
   客户本身还没取回来（离开页面时那一趟被作废了）才重取客户。
7. **改动没保存就要走**（返回、打开另一家）先问「放弃改动 / 继续编辑」；切去别的页不问，草稿留在内存里。
   AI、首页卡片或「会话记录」要开另一家 / 新建时不弹窗，如实回一句，**同一句也写在编辑区的状态条上**
   （人点出来的跳转，壳层会把返回值丢掉，只回返回值等于一声不吭，P8a 复核 R2#5）；
   要新建（含「建档并关联」）的那一次请求记下来，草稿处理完回到列表时提醒「现在去新建？」。
8. **攒着的那句话只在本页露着时说出去**（「已保存「X」」「已删除……」）：点完保存马上切走，
   结果回来时列表是藏着的，说给藏着的列表听就等于被吃掉了（R2#13），留到下次进页再说。
   「建档并关联」成功时本页还露着就跳去「会话记录」那一场并把确认那句话带过去（`notice`）；
   人已经切走了就不拽他过去，那句话留在客户页。服务器没给回新客户的编号时不去关联、不说「已关联」。
   跳过去之前**不取走**被挡下的那一次新建（`_leave_detail(speak=False)`）：壳层切页当场 on_leave，
   取了就是说给马上藏起来的列表听，回来时列表一重取就清空了；留着，下次进页摆列表时再提醒。
   「本页露着」一律看 `on_enter` / `on_leave` 维护的 `_active`，不看 `isVisible()`
   （页面借给眼睛小窗、单独开窗、离屏测试时它都不可靠）。**单独开窗靠壳层补调这两个钩子**
   （P8a 第二轮复核 C8 / C37 / C38：从别页把本页拎进单独窗口时壳层补一次 `on_enter(None)`，
   关窗放回栈里、又不是当前页时补一次 `on_leave()`）；本页在这两个钩子下只取一次数、攒着的话不漏说。
   列表上删客户没删成、而人已经切走了，那句「没删掉」同样攒着（C16），写完收尾时提醒「去新建」
   也不许把列表上那句没做成的话盖掉，接在它后面说。攒话一律走 `_hold_notice`（接在后面），
   不许整句赋值——AI 带一个认不出的客户编号进页时原先就是整句赋值，把「没删掉」顶掉了。
9. **「加载更多」撞上排序变了就整段重取**（R1#2）：服务器按 `last_contact_at DESC` 排，两次请求之间
   有人录了一场，offset 就会错位——下一页回来与已有的重了（漏行）或一行都没新增（卡死在「加载更多」）。
   这时从 offset 0 用「已有条数 + 一页」整段重取、整段换掉，不再拼接。**总数变了也整段重取**（C14）：
   手机上删了一家，下一页回来全是新行、不重复，照拼就漏一家、还摆着删掉的那家。
10. 服务器来的文字（客户名、简称、归属、联系人……）上界面前一律过 `present.plain()`，标签一律
    `PlainText`（`<b>` 这类不许被当成富文本画出来）；**编辑框里保留原值**——框里的字要存回去，
    剥过的话一保存就把服务器上的客户数据改写了。悬停提示没有 `setTextFormat` 可设，一律走
    `ui.widgets.brain.plain_text.plain_tooltip`（C28：卡片提示与数目角标的提示）。
11. 叫法照契约 v0.12.1：客户详情里那一节叫「历史记录」，一场叫「记录 #N」；点一行去「会话记录」页
    （page key = meetings）那一场。原先管理员这一节空着时摆一颗「去团队共享看」（2026-09-27 第二轮 S7），
    2026-09-28 铁律 12 删掉（只为指路的跳转键）；会话记录页照样认 `{"team": True, "customer_id": N,
    "customer_name": 名字}`，AI 那条路还在用。
12. **界面上不写提示**（2026-09-28 铁律 12）：搜索框占位只写「搜索」；两颗图标键的悬停就是名字；
    标题行下面那句可见范围的说明删了；空列表只说「没有你名下的客户。」；卡片悬停只放客户的字段；
    结果只说成没成与原因，不接「点「X」」「到「会话记录」……」。**防重复建档的那几句事实照留**
    （「不确定存上没有」「再存就会多建一家」），闸（`_unsure_create` / `_unsure_update`）一道没动。
    回给 AI 的那几句（`apply_params` 的返回、`NEW_OPENED`）不上屏，照旧。

测试与排查的钩子
----------------
- `client_factory`（实例属性）：注入假 client，全程不联网；缺省 None = 按本机登录建真 client。
- `_confirm_dialogs = False` 时确认框不弹，按 `confirm_answers[kind]` 作答（kind：delete / conflict /
  discard；缺省 True）；最近一次问的是什么记在 `last_confirm`（kind, 标题, 正文）。
- `_exec_dialogs = False` 时卡片菜单只建不弹（记在 `_last_menu`）。
- `wait_idle(ms)`：等本页发出的任务都回来，再 `processEvents` 三次。
- `unsaved_reason()`：有没保存的改动时说一句（壳层的退出确认接它）。
- Win7 排查：`show_card_menu()`（菜单）、`confirm_delete()` / `confirm_discard()` / `confirm_overwrite()`
  （三扇确认框，不需要任何服务器数据就能弹）。
"""

from __future__ import annotations

import dataclasses
import re
import sys
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QElapsedTimer, QPoint, Qt, QTimer
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from activity._base import PageActivity
from activity.brain_tasks import BrainTask, ReadGeneration, discard_on_finish
from bll.brain import present
from bll.brain.drafts import NAME_REQUIRED, CustomerDraft, bank_info_of
from bll.brain.errors import BrainError
from bll.widgets.card_text import CardItem
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.brain.customer_editor import CustomerEditor, HistoryView
from ui.widgets.brain.plain_text import plain_tooltip
from ui.widgets.brain.recap_view import RecapView
from ui.widgets.brain.state_panel import StatePanel
from ui.widgets.card_grid import CardGridView
from ui.widgets.line_icons import IconButton, bind_icon
from ui.widgets.table_menu import install_card_menu
from ui.widgets.tips import bare_placeholder, data_tip

# ── 页面上的字（测试与排查共用一份） ─────────────────────────────────────────
#: 搜索框的占位只写名字（2026-09-28 铁律 12：原先列出搜哪几样）
SEARCH_PLACEHOLDER = "搜索"
NEW_TEXT = "新建客户"
#: 两颗只有图标的键：悬停与读屏名都是这几个字（铁律 12：不接「：一句说明」，灰着也不换）
REFRESH_LABEL = "刷新"
#: 「双端同步」图标键（2026-09-25 拍板「客户列表从明言大脑同步进本机表」；2026-10-03 改双向）
SYNC_LABEL = "双端同步"
SYNC_READING = "正在读两边的客户"
SYNCING = "正在同步客户"
SYNC_FAILED = "没同步成："
#: 同步正在跑时又叫了一次（那颗键此刻灰着）：结果
SYNC_RUNNING = "已经在同步客户了。"
#: 读好了、清单还没人看（人当时不在这一页）：结果 + 一颗打开清单的键（动作）
SYNC_READY = "两边的客户读好了，还没同步。"
SYNC_REVIEW_ACTION = "看清单"
#: 清单关掉、没点「同步」：结果
SYNC_DROPPED = "没同步：一个都没写。"
#: 读完一看两边已经一样（没有要人看的）：结果（与 bll 那一句同一句，`sync_customers.ALL_SAME`）
SYNC_NOTHING = "两边已经一样了。"
#: 读 / 写的时候状态条上那颗键（动作：读的时候停 = 一个都没写，写的时候停在手上这一家）
SYNC_STOP_ACTION = "停止"
#: 写的时候退出：退出确认框里那一句（事实：会停在手上这一家，后面的这次不同步）
SYNC_QUIT_TEXT = "正在双端同步客户，还没做完。退出会停在手上这一家（每次请求最多等它超时），后面的这次不同步。"
#: 本机库打不开（连不上库之外的错：SQLite 抛的是 sqlite3.OperationalError）：异常名只进日志，这句上界面
#: （结果 + 原因；2026-09-28 铁律 12 起不接「请检查数据盘后重试 / 联系管理员」）
SYNC_DB_OPEN_FAILED = "本机数据库打不开，这一次没同步。"
#: 写本机客户表时出错（一批一提交：出错之前那几批已经写进去了，别说成「一个都没存」）
SYNC_DB_FAILED = "本机客户表写到一半出错了：出错之前那几批已经写进本机，后面的没同步。"
LIST_LOADING = "正在从明言大脑取客户……"
LIST_FAILED = "客户列表没取回来："
MORE_FAILED = "下一页没取回来："
MORE_BUSY = "正在取下一页……"
#: 一家都没有：只说事实（铁律 12；原先接「点「新建客户」录入第一家……」）。管理员看得到全部销售的
NO_CUSTOMERS_SALES = "没有你名下的客户。"
NO_CUSTOMERS_ADMIN = "没有客户。"
UNNAMED = "未命名客户"

BACK_TEXT = "返回客户列表"
FIND_ORDERS_TEXT = "在资源里找这家的合同"
DELETE_MENU_TEXT = "删除客户…"
SAVE_TEXT = "保存"
DELETE_TEXT = "删除客户"
NEW_TITLE = "新建客户"
DETAIL_LOADING = "正在从明言大脑取这家客户……"
DETAIL_FAILED = "这家客户没取回来："
SAVING = "正在把改动存进明言大脑……"
SAVE_FAILED = "没存上："
DELETING = "正在从明言大脑删除……"
DELETE_FAILED = "没删掉："
NOTHING_TO_SAVE = "没有改动，不用保存。"
ALREADY_SAME = "服务器上那一份已经和你改的一样了，不用再存。"
RELOADED_TEXT = "已换成服务器上最新的一份（在别处改过的那一版），你刚才的改动没有保存。"
#: 正在写时键都灰着（不说为什么，铁律 12）；编辑区整块置灰时记下的原因（`CustomerEditor.disabled_reason`）
WRITING_REASON = "正在保存或删除"
#: 正在写时双击 / 菜单「打开」了一张卡片：结果 + 原因
BUSY_OPEN = "没打开：正在保存或删除。"
#: 回给 AI 的那句（`apply_params` 的返回，不上屏）
NEW_OPENED = "已打开新建客户，填好后点「保存」就存进明言大脑（手机端也看得到）。"
NO_ID_OPEN = "这家客户没有编号（服务器没给），打不开。"

#: 本机身份失效（离线太久、令牌过期……）时编辑区与列表上说的开头，后面接原因。
#: 「改动还留在这里」是事实（草稿没丢）；原先接的「重新登录同一个账号后接着改」是下一步，删掉
LOCKED_DETAIL = "暂时存不了（改动还留在这里）："
LOCKED_LIST = "列表是上一次取的，现在刷新不了："

#: 新建超时 / 断连：不确定存上没有，不给「重试」；「刷新列表」那颗键是动作（按名字把列表查一遍）
UNSURE_ACTION = "刷新列表"
_UNSURE_CAUSE = {"timeout": "明言大脑服务器太久没有回应", "offline": "和明言大脑服务器的连接断了"}
#: 新建那一趟没交代清楚时，人又点了「保存」：先按名字查一次，不直接再发一次新建（C11）。
#: 这句是查的时候转圈旁边那句的开头（原因）
UNSURE_SAVE_LEAD = "刚才那次新建不确定存上没有，"
#: 查过、列表里已经有了，人还点「保存」：先提醒一次，再点才真的再建一家（C11）。
#: 「再存会多建一家」是后果的事实（防重复建档，铁律 12 下照留），不再写成「再点一次「保存」……」
FOUND_SAVE_TEXT = "刚才查过：列表里已经有这家，多半是刚才那次存上的；再存就会多建一家同名的客户。"
#: 查过、说不准（看不出是不是刚才那一次 / 匹配太多没查完），人还点「保存」：先提醒一次，再点才真的
#: 新建（第二轮核验：原先每次点保存都只是再查一遍，永远建不了）
UNDECIDED_SAVE_TEXT = ("刚才查过，还是看不出刚才那次存上没有；再存就会新建一家，"
                       "要是刚才其实存上了，就多出一家同名的客户。")
#: 「刷新列表」认「刚才建的」时，服务器建档时间最多比点保存那一刻早多少秒还算（两台机器的钟
#: 对不齐的余量，C10）。宁可把一家早几分钟建的同名客户认成「多半刚才存上了」（最坏是人放弃了
#: 一份本来就重复的草稿），也不把刚存上的那家认成「没存上」（那样人再存就多出一家）。
#: 这是代码层缺省；`brain.yaml` 的 `customers.created_slack_s`（设置里有这一格时）说了算（铁律 4）
_CREATED_SLACK_S = 600

#: 保存（改已有客户）超时 / 断连：不确定存上没有，动作键是「重新读一遍」不是「重试」（C15）
REREAD_ACTION = "重新读一遍"
REREADING = "正在重新读一遍这家客户……"
REREAD_FAILED = "没读回来："
#: 重读回来的结论（结果；2026-09-28 铁律 12 起不接「可以再点「保存」」，旁边那颗「重试」就是再存一次）
UPDATE_NOT_SAVED = "重新读了一遍：服务器上还是原来的样子，刚才没存上。"
UPDATE_NOT_SAVED_CHANGED = "重新读了一遍：你改的那几格服务器上还不是你改的样子，刚才没存上。"
#: 上一趟其实存上了、人之后又改了几格（第二轮核验对 C15 的延伸）：不许当成「别处改过」
LANDED_THEN_EDITED = "重新读了一遍：刚才那次已经存上了；你之后又改的那几格还没存。"

#: 草稿处理完之后，提醒接着办刚才被挡下的新建（这颗键是动作：接着办那一次新建）
OFFER_ACTION = "去新建"

CONFLICT_TITLE = "这家客户在别处改过"
#: 确认框只留问题 + 不可逆那半句（铁律 12）：两颗键是「仍然保存 / 重新载入」，重新载入就丢掉这次的改动
CONFLICT_BODY = "用你这份联系人清单覆盖别处的改动？不覆盖就换成那边的最新一份，你这次的改动不保存。"
#: 人已经切去别的页时撞上冲突：不当场弹框（C19），在编辑区写明（事实）、回到这一页再问；
#: 「现在决定」那颗键是动作（当场问）
CONFLICT_DEFERRED = "还没存：这家客户在别处改过，要你决定用哪一份。"
CONFLICT_DECIDE_ACTION = "现在决定"
DISCARD_TITLE = "改动还没保存"
DELETE_TITLE = "删除客户"

#: 编辑区那一列最宽多少（表单太宽反而难填；列表那一层跟首页同宽，见 `_list_max_width`）
_EDITOR_MAX_W = 820

_DIGITS_RE = re.compile(r"[0-9]+")


def _log(msg: str) -> None:
    print(f"[customers] {msg}", file=sys.stderr, flush=True)


def empty_query_text(q: str) -> str:
    """搜不到：只说事实（铁律 12；原先接「换个关键词试试，或点「新建客户」建档」）。"""
    return f"没有找到和「{present.plain(q)}」匹配的客户。"


def delete_body(name: str) -> str:
    """删除确认框：问题 + 对象名 + 删了之后怎样（铁律 12：问题之外的解释删掉）。"""
    return f"删除客户「{name}」？删了手机和电脑上都不再显示。"


def discard_body(name: str) -> str:
    """放弃改动确认框：问题 + 对象名 + 不可逆那半句。"""
    return f"放弃「{name}」的改动？放弃了就不保存。"


def locked_reason(why: str) -> str:
    """本机登录失效时编辑区整块置灰记下的原因（`CustomerEditor.disabled_reason`，不上悬停）。"""
    return f"本机的登录状态失效了：{why}"


def _open_local_db() -> Any:
    """线程里开本机库（界面线程上的连接不许跨线程用）。失败一律变成 `BrainError`（中文一句话）：
    连不上库 / 没配好（`DbUnavailable`，消息已是人话）原样交出；别的（SQLite 的 OperationalError 这种）
    → `SYNC_DB_OPEN_FAILED`，异常名只进日志。"""
    from bll.store import db as _db
    from bll.store.dbapi import DbUnavailable

    try:
        return _db.connect()
    except DbUnavailable as exc:
        raise BrainError("server", str(exc)) from None
    except Exception as exc:  # noqa: BLE001 - SQLite 那条路抛的是 sqlite3.OperationalError，不是 OSError（复核 F9）
        _log(f"双端同步：开本机库出错：{type(exc).__name__}: {exc}")
        raise BrainError("server", SYNC_DB_OPEN_FAILED) from None


@dataclasses.dataclass
class SyncReview:
    """读好的两边与第一份清单（在线程里算好：认「像不像」要两两比，几百家乘几百家放在界面线程上会卡一下）。"""

    snapshot: Any
    plan: Any
    params: Any
    limits: Dict[str, int]


def sync_read_job(client: Any, cancel: Callable[[], bool], progress: Callable[[str], None]) -> SyncReview:
    """「双端同步」第一段（`BrainTask` 线程里）：读两边、算清单，**一个字不写**。
    服务器那边的 `BrainError` 原样往上抛（停下的是 `cancelled`）；本机库出错变成人话。"""
    from bll.brain.sync_customers import (
        CANCELLED_BEFORE_WRITE,
        build_plan,
        column_limits,
        load_params,
        read_snapshot,
    )
    from bll.store.dbapi import DbUnavailable

    conn = _open_local_db()
    try:
        def said(n: int, total: int) -> None:
            progress(f"{SYNC_READING}……手机端已读 {n}" + (f" / {total}" if total else "") + " 家")

        snapshot = read_snapshot(conn, client, cancel=cancel, progress=said)
        if cancel():
            raise BrainError("cancelled", CANCELLED_BEFORE_WRITE)
        progress(f"{SYNC_READING}……正在对两边")
        params, limits = load_params(), column_limits()
        plan = build_plan(snapshot, params=params, limits=limits, cancel=cancel)
        if cancel():
            raise BrainError("cancelled", CANCELLED_BEFORE_WRITE)
        return SyncReview(snapshot=snapshot, plan=plan, params=params, limits=limits)
    except BrainError:
        raise
    except DbUnavailable as exc:           # 共库中途断了：原因已是人话
        raise BrainError("server", str(exc)) from None
    except Exception as exc:  # noqa: BLE001 - 库错误：异常名只进日志
        _log(f"双端同步：读本机客户表出错：{type(exc).__name__}: {exc}")
        raise BrainError("server", SYNC_DB_OPEN_FAILED) from None
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


def sync_apply_job(plan: Any, choices: Any) -> Callable[..., Any]:
    """「双端同步」第二段：照人在清单上的决定写两边（`apply_plan`），回 `ApplyResult`。
    手机端出错不抛（记在结果里）；跑这一段的账号与读清单时不是同一个 → `BrainError`（一个字没写）；
    本机库写到一半出错 → `SYNC_DB_FAILED`（发请求之前都提交过，出错之前做的已经在库里，那句话得说对），
    手机端那一半已经做了的接在后面说（复核：原先只怪本机库，手机端真改了的一个字不提）。"""

    def job(client: Any, cancel: Callable[[], bool], progress: Callable[[str], None]) -> Any:
        from bll.brain.sync_customers import SyncAborted, apply_plan
        from bll.store.dbapi import DbUnavailable

        conn = _open_local_db()
        try:
            return apply_plan(conn, client, plan, choices, cancel=cancel,
                              progress=lambda done, total: progress(f"{SYNCING}……{done} / {total}"))
        except BrainError:
            raise
        except SyncAborted as ab:
            done = ab.result.server_done_text()
            if isinstance(ab.cause, DbUnavailable):     # 共库中途断了：原因已是人话
                raise BrainError("server", f"{ab.cause}{done}") from None
            _log(f"双端同步：写本机库出错：{type(ab.cause).__name__}: {ab.cause}")
            raise BrainError("server", f"{SYNC_DB_FAILED}{done}") from None
        except DbUnavailable as exc:
            raise BrainError("server", str(exc)) from None
        except Exception as exc:  # noqa: BLE001 - 库错误：异常名只进日志
            _log(f"双端同步：写本机库出错：{type(exc).__name__}: {exc}")
            raise BrainError("server", SYNC_DB_FAILED) from None
        finally:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass

    return job


def unsure_cause(err: Any) -> str:
    """超时 / 断连说成人话；认不出的说「请求没拿到回应」。"""
    return _UNSURE_CAUSE.get(getattr(err, "kind", ""), "请求没拿到回应")


def is_unsure(err: Any) -> bool:
    """请求可能已经到了服务器、只是回应没到（超时 / 断连）：成没成说不准。"""
    return getattr(err, "kind", "") in _UNSURE_CAUSE


def create_unsure_text(cause: str) -> str:
    """新建超时 / 断连：「不确定存上没有」是事实（防重复建档，铁律 12 下照留）；旁边那颗「刷新列表」是动作。
    原先接「先点「刷新列表」看看有没有这家，再决定要不要重存」，是下一步，删掉。"""
    return f"不确定存上没有：{cause}。"


def update_unsure_text(cause: str) -> str:
    """改已有客户超时 / 断连：同上，旁边那颗是「重新读一遍」。"""
    return f"不确定存上没有：{cause}。"


def as_id(value: Any) -> Optional[int]:
    """外面交来的编号（客户、记录）→ 正整数；认得 `"12"` 这种整数字符串，别的一律 None。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str) and _DIGITS_RE.fullmatch(value.strip()):
        n = int(value.strip())
        return n if n > 0 else None
    return None


def new_request_text(params: dict) -> str:
    """一次「新建」请求说成人话：「为记录 #7 建档（「新客户甲」）」/「新建客户「X」」/「新建客户」。"""
    name = present.plain(params.get("name"))
    link = as_id(params.get("link_meeting_id"))
    if link is not None:
        return f"为记录 #{link} 建档" + (f"（「{name}」）" if name else "")
    return f"新建客户「{name}」" if name else "新建客户"


def overwrite_patch(draft: CustomerDraft, original: Any, fresh: Any) -> Dict[str, Any]:
    """冲突时点了「仍然保存」要发的 PATCH：拿重读回来的那一份（fresh）重新对齐（P8a 复核 R1#3）。

    - 联系人：草稿里 id 在 fresh 里已经不存在的（手机上删掉了），去掉 id、当新建发——对话框承诺的
      是「用你这份联系人清单覆盖」，把对方删掉的人加回来正是这句话的意思；照发旧 id 服务器回 400。
    - 标量字段：只发**人这次改过的**（对打开时那一份 `original` 的差），而且和 fresh 还不一样的；
      人没碰过的字段，手机上改了就是改了，不拿打开时的旧值盖回去（对话框只说覆盖联系人清单）。
    - 开户行与账号（服务器上是同一格 `bank_info`，整格替换）：按子格算，人改过的那一格用草稿的，
      没改过的用 fresh 的（P8a 第二轮复核 C4）——只改了开户行，账号不许被打开时的旧值盖回去。
    返回空 dict = 服务器上已经是人要的样子了，不用再发。
    """
    mine = draft.diff_patch(original)
    alive = {c.id for c in (getattr(fresh, "contacts", None) or []) if c.id is not None}
    aligned = dataclasses.replace(draft, contacts=[
        dataclasses.replace(c, id=c.id if c.id in alive else None) for c in draft.contacts])
    again = aligned.diff_patch(fresh)
    out = {k: v for k, v in again.items() if k in mine and k != "bank_info"}
    if "bank_info" in mine:
        # 开户行与账号是同一格（C4）：人只改了其中一格，另一格用 fresh 的，不拿打开时的旧值盖回去
        merged = draft.merged_bank_info(original, fresh)
        if merged != bank_info_of(fresh):
            out["bank_info"] = merged
    return out


def _list_max_width() -> int:
    """列表那一层最宽多少：跟首页同一个配置（`ui.yaml` 的 `home.column_max_width`），两页一样宽。"""
    try:
        from activity.home_actions import home_int

        return int(home_int("column_max_width"))
    except Exception:  # noqa: BLE001 - 配置坏了按缺省摆，不拦页面
        return 1120


def _centered(inner: QWidget, max_width: int) -> QWidget:
    """把 inner 摆进一列、居中、最宽 max_width（得到那样的正文列）。"""
    wrap = QWidget()
    row = QHBoxLayout(wrap)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(0)
    row.addStretch()
    inner.setMaximumWidth(T.px(max_width))
    row.addWidget(inner, stretch=1)
    row.addStretch()
    return wrap


class CustomersActivity(PageActivity):
    """「客户」页。对外：`apply_params`、`open_customer`、`new_customer`、`show_card_menu`、
    `unsaved_reason`、`wait_idle`。"""

    page_key = "customers"
    theme_key = "order"
    page_title = "客户"

    #: 测试注入的假 client 工厂（**设成实例属性**）；None = 按本机登录建真 client
    client_factory = None
    #: 测试时置 False：确认框不弹，按 `confirm_answers` 作答
    _confirm_dialogs = True
    #: `_confirm_dialogs=False` 时的预设答案：kind → True/False（没给的按 True）。测试设成实例属性
    confirm_answers: Dict[str, bool] = {}
    #: 测试时置 False：卡片菜单只建不弹
    _exec_dialogs = True

    # ================================================================ 搭界面

    def _build(self) -> None:
        from bll.brain.settings import load_settings

        self._settings = load_settings()
        # 读请求各一条代次（一条代次同时管几路并行的读，后发的会把先发的作废）
        self._reads_list = ReadGeneration()
        self._reads_customer = ReadGeneration()
        self._reads_history = ReadGeneration()
        self._reads_recap = ReadGeneration()
        self._reads_lookup = ReadGeneration()
        #: 写没交代清楚之后去核实的那一趟（新建超时后「刷新列表」、保存超时后「重新读一遍」）。
        #: **离开页面不作废**：它挂在编辑区上、结果写在编辑区的状态条上，回来还看得到；
        #: 离开时作废的话，那条状态条就一直转着「正在查」、再也没人收（只在离开编辑区时作废）
        self._reads_unsure = ReadGeneration()
        #: 本页发出去还没回来的任务（wait_idle 等它们）
        self._tasks: set = set()
        #: 「双端同步」走到哪一段：空 = 没在同步；reading 读两边 / review 清单等人看 / writing 写两边
        #: （读与写的时候那颗键灰着）
        self._sync_phase = ""
        #: 读好的那一份（清单还没人看）；`sync_dialog` 是开着的那扇清单窗（测试不 exec 时留着它）
        self._sync_review: Optional[SyncReview] = None
        self.sync_dialog: Any = None
        #: 正在跑的那一段任务（「停止」叫它的 cancel）
        self._sync_task: Any = None
        #: 同步的代次：起一段任务、换了账号都加一；任务收尾只认自己那一代（复核：读完直接写的那条路上，
        #: 读的那一段收尾时把正在写的那一段当成做完了，键亮了、「停止」不管用了）
        self._sync_gen = 0
        #: 本页此刻是不是露在人眼前（on_enter / on_leave 维护；不看 isVisible，见文件头第 8 条）
        self._active = False
        # ---- 列表的状态 ----
        self._items: List[Any] = []
        self._total: Optional[int] = None
        self._last_page_full = False
        #: 屏幕上的卡片是按哪个关键词取的
        self._query = ""
        #: 真列出来过没有（列不出时为 False：数目角标不写数、「加载更多」不露）
        self._listed = False
        self._more_busy = False
        #: 「加载更多」/ 整段重取那一趟的序号：收尾只认最新那一趟
        self._more_token = 0
        #: 攒着的一句话（「已保存「X」。」），下一次本页露着、列表摆出来时一起说
        self._pending_notice = ""
        #: 攒着的那句里有没说成的事（「没删掉：…」，C16）：说的时候用警告色
        self._pending_warn = False
        #: 被挡下的那一次「新建」请求（有没保存的草稿 / 正在写时来的），草稿处理完提醒接着办
        self._pending_new: Optional[dict] = None
        self._admin = False
        #: 屏幕上的数据是哪个账号取的：(会话指纹, 账号名)；None = 还没取过
        self._account: Optional[Tuple[str, str]] = None
        #: 本机身份失效的原因（非空 = 编辑区锁着，见文件头第 5 条）
        self._locked_why = ""
        # ---- 编辑区的状态 ----
        self._editing = False
        self._is_new = False
        self._cid: Optional[int] = None
        self._original: Any = None
        self._pristine: Optional[CustomerDraft] = None
        self._link_meeting_id: Optional[int] = None
        self._writing = False
        #: 写请求的序号（收尾只认最新那一趟，见文件头第 3 条）
        self._write_seq = 0
        #: 正在写的那一趟说的话、说在哪一条状态条上（被挡下的请求要接着它说）
        self._busy_text = ""
        self._busy_panel: Optional[StatePanel] = None
        #: 没交代清楚的那一次新建（C11）：{name, since, state, note, act}。state：
        #: "unsure" = 超时 / 断连、还没查清；"found" = 查过、列表里已经有了；"undecided" = 查过、
        #: 说不准（看不出是不是刚才那一次 / 没查完）；"confirm" = 已经提醒过一次，再点保存就真的新建。
        #: 人放弃草稿或查清楚了才清掉
        self._unsure_create: Optional[dict] = None
        #: 没交代清楚的那一次改已有客户（C15）：{cid, draft, original, note}——发出去的是哪一份、
        #: 对着哪一份发的。在的时候人再点「保存」先重读一遍（上一趟可能已经落地），读回来就清掉
        self._unsure_update: Optional[dict] = None
        #: 人不在这一页时撞上的冲突（C19）：(cid, fresh, patch)，回到这一页再问
        self._pending_conflict: Optional[tuple] = None
        #: 最近一次确认框问的（kind, 标题, 正文）——测试与排查看它
        self.last_confirm: Optional[Tuple[str, str, str]] = None
        self._last_menu = None

        root = QVBoxLayout(self)
        root.setContentsMargins(T.px(24), T.px(16), T.px(24), T.px(12))
        root.setSpacing(0)
        self._stack = QStackedWidget()
        root.addWidget(self._stack)
        self._list_page = self._build_list_page()
        self._detail_page = self._build_detail_page()
        self._stack.addWidget(self._list_page)
        self._stack.addWidget(self._detail_page)

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(int(self._settings.search_debounce_ms))
        self._debounce.timeout.connect(self._search_now)
        wire_button_cursors(self)
        self._sync_detail_buttons()
        self._sync_sync_button()

    def _build_list_page(self) -> QWidget:
        col_w = QWidget()
        col = QVBoxLayout(col_w)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(T.px(8))

        head = QHBoxLayout()
        head.setSpacing(T.px(8))
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        head.addWidget(title)
        self._count = QLabel("")
        self._count.setObjectName("customersCount")
        self._count.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._count.hide()
        head.addWidget(self._count, 0, Qt.AlignmentFlag.AlignVCenter)
        head.addStretch()
        self._search = QLineEdit()
        self._search.setObjectName("customersSearch")
        bare_placeholder(self._search, SEARCH_PLACEHOLDER)
        self._search.setClearButtonEnabled(True)
        self._search.setMinimumWidth(T.px(140))
        self._search.setMaximumWidth(T.px(320))
        self._search.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._search.textEdited.connect(self._on_search_edited)
        self._search.returnPressed.connect(self._search_now)
        head.addWidget(self._search, 2)
        # 两颗只有图标的键：悬停与读屏名都是名字本身（铁律 12）
        self._refresh_btn = IconButton("refresh", label=REFRESH_LABEL)
        self._refresh_btn.clicked.connect(self.refresh)
        head.addWidget(self._refresh_btn)
        self._sync_btn = IconButton("sync", label=SYNC_LABEL)
        self._sync_btn.clicked.connect(lambda _c=False: self.sync_both())
        head.addWidget(self._sync_btn)
        self._new_btn = QPushButton(NEW_TEXT)
        set_btn_role(self._new_btn, "primary")
        self._new_btn.clicked.connect(lambda _c=False: self.new_customer())
        head.addWidget(self._new_btn)
        col.addLayout(head)
        # 原先标题行下面还有一句可见范围的说明（「这里是你名下的客户，和手机上是同一份。」/
        # 「管理员账号能看到全部销售的客户。」），2026-09-28 铁律 12 删掉

        self._list_state = StatePanel(self)
        col.addWidget(self._list_state)

        self._grid = CardGridView(kind="folder")
        self._grid.setObjectName("customerGrid")
        self._grid.open_requested.connect(self._on_card_open)
        # 右键、「···」、菜单键、Shift+F10 弹的是同一份菜单（table_menu 统一组织，同资源页）。
        # kind 借 "order"：这份菜单里「打开所属文件」那一族按本机库找文件，客户没有「所属文件」，
        # 那一族不该摆出来；"order" 正是「不摆所属文件、第一项叫『打开』」的那一档。
        self._grid_menu = install_card_menu(
            self._grid, kind="order", label="客户", row_getter=self._menu_row,
            on_open=self._menu_open, on_result=self._menu_said, extra=self._menu_extra)
        self._grid_menu.ask_ai.connect(self.ask_ai)
        col.addWidget(self._grid, stretch=1)

        more_row = QHBoxLayout()
        more_row.addStretch()
        self._more_btn = QPushButton("")
        self._more_btn.setObjectName("customersMore")
        set_btn_role(self._more_btn, "ghost")
        self._more_btn.clicked.connect(lambda _c=False: self.load_more())
        self._more_btn.hide()
        more_row.addWidget(self._more_btn)
        more_row.addStretch()
        col.addLayout(more_row)
        return _centered(col_w, _list_max_width())

    def _build_detail_page(self) -> QWidget:
        col_w = QWidget()
        col = QVBoxLayout(col_w)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(T.px(8))

        top = QHBoxLayout()
        top.setSpacing(T.px(8))
        self._back_btn = QPushButton(BACK_TEXT)
        set_btn_role(self._back_btn, "ghost")
        # 返回键不出按下的波纹（2026-09-26 用户点名的例外，判据在 ui/widgets/press_feedback.py）
        self._back_btn.setProperty("pressFeedback", "off")
        bind_icon(self._back_btn, "chevron-left")
        self._back_btn.clicked.connect(lambda _c=False: self._on_back())
        top.addWidget(self._back_btn)
        top.addStretch()
        self._orders_btn = QPushButton(FIND_ORDERS_TEXT)
        set_btn_role(self._orders_btn, "ghost")
        self._orders_btn.clicked.connect(lambda _c=False: self._find_orders())
        top.addWidget(self._orders_btn)
        col.addLayout(top)

        self._detail_title = QLabel("")
        self._detail_title.setObjectName("customerDetailTitle")
        self._detail_title.setWordWrap(True)
        # 客户名是服务器来的：按纯文字画，`<b>` 这类不许被当成富文本（文件头第 10 条）
        self._detail_title.setTextFormat(Qt.TextFormat.PlainText)
        self._detail_title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        col.addWidget(self._detail_title)

        self._detail_state = StatePanel(self)
        col.addWidget(self._detail_state)

        self._scroll = QScrollArea()
        self._scroll.setObjectName("customerScroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("customerScrollBody")
        bcol = QVBoxLayout(body)
        bcol.setContentsMargins(0, 0, T.px(6), T.px(12))
        bcol.setSpacing(T.px(12))
        s = self._settings
        self._editor = CustomerEditor(body, company_types=s.company_types,
                                      enterprise_natures=s.enterprise_natures,
                                      contact_roles=s.contact_roles)
        self._editor.phone_committed.connect(self._on_phone_committed)
        bcol.addWidget(self._editor)
        self._history = HistoryView(body)
        self._history.meeting_requested.connect(self._open_meeting)
        bcol.addWidget(self._history)
        self._recap = RecapView(body)
        self._recap.meeting_requested.connect(self._open_meeting)
        bcol.addWidget(self._recap)
        bcol.addStretch()
        self._scroll.setWidget(body)
        col.addWidget(self._scroll, stretch=1)

        bar = QHBoxLayout()
        bar.setContentsMargins(0, T.px(4), 0, 0)
        self._delete_btn = QPushButton(DELETE_TEXT)
        set_btn_role(self._delete_btn, "fail")
        self._delete_btn.clicked.connect(lambda _c=False: self.delete_customer())
        bar.addWidget(self._delete_btn)
        bar.addStretch()
        self._save_btn = QPushButton(SAVE_TEXT)
        set_btn_role(self._save_btn, "primary")
        self._save_btn.clicked.connect(lambda _c=False: self.save())
        bar.addWidget(self._save_btn)
        col.addLayout(bar)
        return _centered(col_w, _EDITOR_MAX_W)

    # ================================================================ 生命周期

    def on_enter(self, params: Optional[dict] = None) -> str:
        """进页：先看账号换没换，再按参数办；没参数就刷新（编辑区开着时只刷新历史记录与回看）。"""
        self._active = True
        self._check_account()
        if params and self._acts_on(params):
            said = self.apply_params(params)       # 它自己决定取什么（开编辑区的就不先取一遍列表）
        else:
            self.refresh()
            said = self.apply_params(params) if params else ""
        if self._pending_conflict is not None:
            # 人不在的时候撞上的冲突，现在人回来了再问（C19）。排队问：此刻还在壳层切页那一串里，
            # 当场弹模态框会把导航卡在半路
            QTimer.singleShot(0, self._resolve_conflict)
        return said

    @staticmethod
    def _acts_on(params: dict) -> bool:
        """参数里有没有本页认得、要去办的事（新建 / 打开某一家 / 搜某个词）。"""
        return (str(params.get("focus") or "").strip() == "new" or "customer_id" in params
                or bool(str(params.get("keyword") or "").strip()))

    def on_leave(self) -> None:
        """离开：在路上的读结果一律作废（核实写没写上的那一趟除外，见 `_reads_unsure`）、停掉防抖。
        草稿留在内存里（回来接着编辑）。"""
        self._active = False
        for reads in (self._reads_list, self._reads_customer, self._reads_history,
                      self._reads_recap, self._reads_lookup):
            reads.bump()
        self._debounce.stop()

    def on_identity_changed(self) -> None:
        """壳层登录或登出之后调（设置页每露面一次也调）：先看是不是真换了人（文件头第 5 条）；
        本页露着就刷新，没露着就等下次进页再取。"""
        self._check_account()
        if self._active:
            self.refresh()

    def refresh(self) -> None:
        """重新取。编辑区开着时**绝不重建编辑区**：只重取历史记录与「上次这家」。"""
        if self._still_locked():
            self._show_lock()
            return
        if self._stack.currentWidget() is self._detail_page and self._editing:
            if not self._is_new and self._cid is not None:
                if self._original is None:
                    self._load_customer()          # 客户本身还没回来（离开时被作废了）
                self._load_side()
            self._recheck_phones()
            return
        self._load()

    # ================================================================ 动作契约

    def apply_params(self, params: dict) -> str:
        """认三种键（都要登录了才办得成；没登录就回原因）：

        - `{"focus": "new", "name"?, "phone"?, "link_meeting_id"?}`：打开预填好的新建客户；
          带 `link_meeting_id` 时存好之后把那场记录关联到这家、再回「会话记录」；
        - `{"customer_id": N}`：去取第 N 号客户（异步，只说「正在打开」，不说「已打开」）；
          认得 `"12"` 这种整数字符串；认不出时照常列出客户并说一句；
        - `{"keyword": s}`：填进搜索框、按它取一遍。
        编辑区里有没保存的改动、或正在写时不弹窗、不丢草稿：停在那一页，如实回一句，
        **同一句也写在页面上**（文件头第 7 条）；要新建的那一次记下来，草稿处理完提醒接着办。
        """
        params = params or {}
        focus = str(params.get("focus") or "").strip()
        has_cid = "customer_id" in params
        keyword = str(params.get("keyword") or "").strip()
        if not self._acts_on(params):
            return f"已打开「{self.page_title}」页"
        reason = self._session_reason()
        if reason:
            self._say_unavailable(reason)
            return f"客户页现在用不了：{reason}"
        if self._writing or (self._editing and self._is_dirty()):
            return self._refuse(params)
        if focus == "new":
            return self._apply_new(params)
        if has_cid:
            raw = params.get("customer_id")
            cid = as_id(raw)
            if cid is None:
                return self._bad_customer_id(raw)
            self.open_customer(cid, ask=False)
            return f"正在打开客户 #{cid}……"
        if self._editing:
            self._leave_detail(reload=False)
        self._search.setText(keyword)
        self._load()
        return f"已在客户页搜「{present.plain(keyword)}」，结果以页面上列出来的为准。"

    def _refuse(self, params: dict) -> str:
        """有没保存的草稿 / 正在写：不办，原因写在页面上；要新建的那一次记下来（文件头第 7 条）。

        页面上那句只说结果 + 原因（「没有打开客户 #3：正在删除……」，2026-09-28 铁律 12：原先接
        「等这一趟做完；处理完之后这里会提醒你接着建」）；回给 AI 的那句（返回值，不上屏）照旧。"""
        focus = str(params.get("focus") or "").strip()
        is_new = focus == "new"
        if is_new:
            self._pending_new = dict(params)
            what = new_request_text(params)
        elif "customer_id" in params:
            cid = as_id(params.get("customer_id"))
            what = f"打开客户 #{cid}" if cid is not None else "打开另一家客户"
        else:
            what = f"搜「{present.plain(params.get('keyword'))}」"
        if self._writing:
            busy = self._busy_text or SAVING
            panel = self._busy_panel or self._detail_state
            # 照实说在做的是哪一件（正在删除时说「存改动」是假话，C16）
            panel.show_message(f"没有{what}：{busy.rstrip('…。')}。", tone="warn")
            said = f"客户页{busy}等它做完再说。"
        else:
            name = self._draft_name()
            self._stack.setCurrentWidget(self._detail_page)
            self._detail_state.show_message(f"没有{what}：「{name}」的改动还没保存。", tone="warn")
            said = (f"客户页上「{name}」的改动还没保存，已停在那一页；"
                    "先保存或放弃改动再说。")
        if is_new:
            said += "处理完之后页面会提醒接着建。"
        return said

    def _apply_new(self, params: dict) -> str:
        name = str(params.get("name") or "").strip()
        phone = str(params.get("phone") or "").strip()
        link = params.get("link_meeting_id")
        link_id = as_id(link)
        self._pending_new = None                   # 这一次就是在办它
        draft = CustomerDraft(name=name)
        if phone:
            draft.add_contact(phone=phone)
        self._begin_detail(cid=None, is_new=True, prefill=draft, link_meeting_id=link_id)
        out = NEW_OPENED
        if phone:
            out += "电话已填进联系人 1，记得补上姓名。"
        if link_id is not None:
            out += f"存好之后会把记录 #{link_id} 关联到这家客户，再回到「会话记录」。"
        elif link is not None:
            out += f"要关联的记录编号「{present.plain(str(link))}」认不出，存好之后不会去关联。"
        return out

    def _bad_customer_id(self, raw: Any) -> str:
        """客户编号认不出：不打开，但页面上要有内容（R2#17）——列表照常列出来并说一句。"""
        note = f"客户编号「{present.plain(str(raw))}」认不出，没有打开。"
        if self._editing and self._stack.currentWidget() is self._detail_page:
            self._detail_state.show_message(note, tone="warn")
        else:
            # 接在攒着的那句后面，不整句顶掉（攒着的可能是「没删掉「X」：…」，C16）
            self._hold_notice(note)
            self._load()
        return note

    def _say_unavailable(self, reason: str) -> None:
        """连不上明言大脑（没登录、断网、没配地址）时，把原因说在页面上。"""
        if self._locked_why:
            self._show_lock()
        elif self._stack.currentWidget() is self._list_page:
            self._load()                            # 让页面上也说出同一个原因
        else:
            self._detail_state.show_message(f"客户页现在用不了：{reason}", tone="warn")

    # ================================================================ 列表

    def _on_search_edited(self, _text: str) -> None:
        self._debounce.start()

    def _search_now(self) -> None:
        self._debounce.stop()
        self._load()

    def _load(self, *, more: bool = False, resync: int = 0) -> None:
        """取一页。`more=False` 从头取（按搜索框里的词），`more=True` 接着取下一页（按屏幕上那个词），
        `resync=N` 从头取 N 家、整段换掉（「加载更多」撞上排序变了，见文件头第 9 条）。"""
        if self._still_locked():
            self._show_lock()
            return
        if more and (self._more_busy or not self._listed):
            return
        tail = more or resync > 0
        q = self._query if tail else self._search.text().strip()
        offset = len(self._items) if more else 0
        limit = int(resync) if resync > 0 else int(self._settings.customer_page_size)
        gen = self._reads_list.next()
        self._refresh_admin()
        self._remember_account()
        self._sync_sync_button()
        token = 0
        if tail:
            self._more_token += 1
            token = self._more_token
            self._more_busy = True
        else:
            self._list_state.show_loading(LIST_LOADING)
        self._sync_more()

        def job(c, _cancel, _progress):
            return c.list_customers(q=q, limit=limit, offset=offset)

        def done(result, err, g=gen, qq=q, m=more, lim=limit, rs=resync > 0):
            self._on_list(g, qq, m, lim, result, err, resync=rs)

        def finished(tk=token):
            if tk and tk == self._more_token:
                self._more_busy = False
                self._sync_more()

        self._start(job, "取客户列表", done, finished=finished)

    def load_more(self) -> None:
        """「加载更多」：接着取下一页。"""
        self._load(more=True)

    def _on_list(self, gen: int, q: str, more: bool, limit: int, result: Any, err: Any, *,
                 resync: bool = False) -> None:
        if not self._reads_list.is_current(gen):
            return
        if err is not None:
            if more or resync:
                self._list_state.show_error(err, retry=self.load_more, prefix=MORE_FAILED)
                return
            # 列不出：清掉屏幕上的卡片（不拿上一个关键词的结果冒充这一个的），角标不写数
            self._items, self._total, self._listed, self._query = [], None, False, q
            self._grid.set_items([])
            self._sync_count()
            self._sync_more()
            self._list_state.show_error(err, retry=self.refresh, prefix=LIST_FAILED)
            return
        page_items = list(getattr(result, "items", None) or [])
        total = getattr(result, "total", None)
        if more:
            have = {c.id for c in self._items if c.id is not None}
            fresh = [c for c in page_items if c.id is None or c.id not in have]
            says_more = isinstance(total, int) and len(self._items) < total
            # 总数变了（C14）：两次请求之间删了一家（或改到别的销售名下）、又或多了一家，offset 整体
            # 错了一位——下一页回来全是新行、不重复，照拼就漏掉一家、还摆着删掉的那家
            shifted = (isinstance(total, int) and not isinstance(total, bool)
                       and isinstance(self._total, int) and not isinstance(self._total, bool)
                       and total != self._total)
            if len(fresh) < len(page_items) or (not fresh and says_more) or shifted:
                # 两次请求之间顺序变了：接着拼会漏行、或一行都拼不上卡死在「加载更多」
                _log(f"加载更多：这一页 {len(page_items)} 家里有 {len(page_items) - len(fresh)} 家"
                     f"与已有的重了（或一家都没新增，或总数 {self._total} 变成了 {total}），从头整段重取")
                self._load(resync=len(self._items) + int(limit))
                return
            self._items += fresh
        else:
            self._items = page_items
        self._total = total
        self._last_page_full = len(page_items) >= limit
        self._query = q
        self._listed = True
        self._render_list()

    def _card_for(self, c: Any, index: int) -> CardItem:
        # 服务器来的字一律过 plain()（卡片是 QPainter 画的，emoji 与 Markdown 记号会原样画出来）
        name = present.plain(c.name)
        lines = tuple(x for x in (present.plain(line) for line in present.customer_card_lines(c)) if x)
        footer = present.plain(present.last_contact_label(c.last_contact_at))
        if self._admin:
            footer += f" · 归属 {present.plain(c.owner_username) or present.UNKNOWN}"
        # 悬停提示按字面显示（C28）：Qt 会猜提示是不是富文本，客户名里一个 `<b>` 就整条按 HTML 画
        # （管理员看得到全部销售起的名字——跨账号的界面注入），换行也塌成一行。
        # 悬停里只放这家客户的字段（数据）；原先末尾还接一句「双击打开」，2026-09-28 铁律 12 删掉
        tip = plain_tooltip("\n".join([name or UNNAMED, *lines, footer]))
        key = c.id if isinstance(c.id, int) else f"noid:{index}"
        return CardItem(kind="customer", key=key, title=name or UNNAMED, title_missing=not name,
                        lines=lines, footer=footer, tooltip=tip,
                        copy_values=(name or UNNAMED, *lines, footer), row=c)

    def _render_list(self) -> None:
        self._grid.set_items([self._card_for(c, i) for i, c in enumerate(self._items)])
        notice, offer, tone = self._take_list_notice()
        empty = ""
        if not self._items:
            if self._query:
                empty = empty_query_text(self._query)
            else:
                empty = NO_CUSTOMERS_ADMIN if self._admin else NO_CUSTOMERS_SALES
        if offer is not None or notice or empty or self._sync_waiting():
            self._say_on_list(notice + empty, offer, tone=tone)
        else:
            self._list_state.clear()
        # 状态条先停转，「加载更多」才会露出来（它看状态条判「从头取的那一趟还在不在路上」）
        self._sync_count()
        self._sync_more()

    def _take_list_notice(self) -> Tuple[str, Optional[dict], str]:
        """攒着的那句话 + 被挡下的那一次「新建」+ 用什么色说。**只在本页露着时交出去**（交出去就清掉）：
        说给藏着的列表听等于被吃掉了（文件头第 8 条）。草稿还没处理完时新建的提醒先不说。"""
        if not self._active:
            return "", None, "info"
        notice, self._pending_notice = self._pending_notice, ""
        tone = "warn" if (notice and self._pending_warn) else "info"
        self._pending_warn = False
        offer = None
        if self._pending_new is not None and not (self._editing and self._is_dirty()):
            offer, self._pending_new = self._pending_new, None
        return notice, offer, tone

    def _hold_notice(self, text: str, *, warn: bool = False) -> None:
        """攒一句话，下一次本页露着、列表摆出来时说（已经攒着一句的接在后面，不顶掉）。"""
        self._pending_notice = f"{self._pending_notice}{text}" if self._pending_notice else text
        self._pending_warn = self._pending_warn or warn

    def _say_on_list(self, text: str, offer: Optional[dict], *, tone: str = "info") -> None:
        if offer is None:
            if self._sync_waiting():
                # 读好的清单还等着人看（人当时不在这一页）：说一句、摆「看清单」
                self._list_state.show_message(f"{text}{SYNC_READY}", action_text=SYNC_REVIEW_ACTION,
                                              on_action=self._open_sync_review, tone=tone)
                return
            self._list_state.show_message(text, tone=tone)
            return
        ask = f"刚才要{new_request_text(offer)}，现在去新建？"
        self._list_state.show_message(f"{text}{ask}" if text else ask, action_text=OFFER_ACTION,
                                      on_action=lambda req=offer: self._accept_offer(req), tone=tone)

    def _show_list_notice(self) -> None:
        """回到列表但不重取时，把攒着的话（与新建的提醒）说出来；什么都没攒就不动状态条。"""
        notice, offer, tone = self._take_list_notice()
        if offer is not None or notice or self._sync_waiting():
            self._say_on_list(notice, offer, tone=tone)

    def _offer_after_error(self) -> None:
        """写完了、被挡下的新建可以提醒了，而列表的状态条上正摆着一句没做成的话（「没删掉：…」）：
        **不许把它盖掉**（C16）。要登录的那种先不提醒（登录回来列表会重取，那时再说）；
        其余的把提醒接在那句话后面说。"""
        err = self._list_state.last_error()
        if getattr(err, "needs_login", False):
            return
        said = self._list_state.message()
        notice, offer, _tone = self._take_list_notice()
        if offer is None and not notice:
            return
        self._say_on_list(f"{said}{notice}", offer, tone="warn")

    def _accept_offer(self, req: dict) -> None:
        """「去新建」：接着办刚才被挡下的那一次新建（仍走 apply_params 那一套检查）。"""
        self._list_state.clear()
        said = self.apply_params(dict(req))
        _log(f"接着办被挡下的新建：{said}")

    def _count_value(self) -> Optional[int]:
        """角标写几：服务器给了总数就写总数；没给时只有取全了（最后一页没取满）才写已取的家数。"""
        if not self._listed:
            return None
        if self._total is not None:
            return int(self._total)
        return None if self._last_page_full else len(self._items)

    def _sync_count(self) -> None:
        n = self._count_value()
        if n is None:
            self._count.hide()
            self._count.setText("")
            return
        self._count.setText(str(n))
        # 悬停是数据（数目）。搜索词是人输的：按字面显示，搜「<b>冠鲁</b>」时不许画成加粗（C28）
        data_tip(self._count, plain_tooltip(f"和「{present.plain(self._query)}」匹配的一共 {n} 家"
                                            if self._query else f"一共 {n} 家"))
        self._count.show()

    def _has_more(self) -> bool:
        if not self._listed:
            return False
        if self._total is not None:
            return len(self._items) < int(self._total)
        return self._last_page_full

    def _sync_more(self) -> None:
        # 从头取的那一趟还在路上（状态条在转）：上一个关键词的「加载更多」不能再点
        if not self._has_more() or self._list_state.is_loading():
            self._more_btn.hide()
            return
        # 键上的字就是进度（「正在取下一页……」）；不挂悬停（铁律 12）
        if self._more_busy:
            self._more_btn.setText(MORE_BUSY)
            self._more_btn.setEnabled(False)
        else:
            total = self._total
            self._more_btn.setText(f"加载更多（共 {total} 家）" if total is not None else "加载更多")
            self._more_btn.setEnabled(True)
        self._more_btn.show()

    def _customer_by_key(self, key: Any) -> Any:
        for c in self._items:
            if c.id == key:
                return c
        return None

    def _on_card_open(self, item: Any) -> None:
        """双击 / 回车 / 菜单「打开」：打开那一家。写的途中打不开，要说一句（别静默不响应）。"""
        said = self._open_card(item)
        if said:
            self._list_state.show_message(said, tone="warn")

    def _open_card(self, item: Any) -> str:
        if self._writing:
            return BUSY_OPEN
        c = getattr(item, "row", None)
        cid = getattr(c, "id", None)
        if not isinstance(cid, int) or isinstance(cid, bool):
            return NO_ID_OPEN
        self.open_customer(cid)                  # 人选了「继续编辑」就不开，那是他自己的选择，不用再说
        return ""

    # ---- 卡片菜单（table_menu 的那一份 + 本页的两项） ----

    def _menu_row(self, n: int) -> Optional[dict]:
        """菜单眼里的第 n 张卡片：{id, name}（「问 AI」拼问句、「这一家」是哪一家都看它）。"""
        model = self._grid.card_model()
        item = model.item(n) if model is not None else None
        c = getattr(item, "row", None) if item is not None and item.is_card else None
        if c is None:
            return None
        return {"id": c.id, "name": present.plain(c.name)}

    def _menu_open(self, item: Any) -> str:
        """菜单第一项「打开」（交来的是整张卡片，与双击同一样东西）。"""
        said = self._open_card(item)
        if said:
            self._list_state.show_message(said, tone="warn")
        return ""

    def _menu_said(self, text: str) -> None:
        """菜单里那几项（复制……）的回话：说在列表的状态条上。"""
        if text:
            self._list_state.show_message(text)

    def _menu_extra(self, menu: Any, rows: list) -> None:
        """本页往那份菜单里加的两项：在资源里找这家的合同、删除客户…（打在右键 / 「···」点的那一张上）。
        灰着的项不说为什么（2026-09-28 铁律 12：原先挂悬停说原因、菜单开着 `setToolTipsVisible`）。"""
        anchor = getattr(menu, "anchor_row", None)
        c = self._customer_by_key(anchor.get("id")) if isinstance(anchor, dict) else None
        menu.addSeparator()
        # 槽一律写成 `lambda *_:`：triggered 会带一个 checked 参数，写成带缺省值的形参会被它顶掉
        find = menu.addAction(FIND_ORDERS_TEXT,
                              lambda *_: self._find_orders(getattr(c, "name", None)))
        find.setData("orders")
        # 没点中一家（或点了几家）、这家没有名称：灰着
        find.setEnabled(c is not None and bool(str(c.name or "").strip()))
        menu.addSeparator()
        cid = getattr(c, "id", None)
        # cid 是 None 时绝不能调 delete_customer(None)——那是「删编辑区里这一家」
        delete = menu.addAction(DELETE_MENU_TEXT, lambda *_: (
            self.delete_customer(cid) if isinstance(cid, int) else None))
        delete.setData("delete")
        # 没点中一家、没有编号、正在写、本机登录失效（与编辑区那颗「删除客户」同一个口径，C18：
        # 一处灰、一处亮是自相矛盾）：灰着
        delete.setEnabled(c is not None and isinstance(cid, int) and not self._writing
                          and not self._locked_why)

    def show_card_menu(self, cid: Any = None) -> List[str]:
        """卡片菜单（与右键、「···」同一份）。返回摆出来的几项（不含分隔线）。

        没给 cid 时指网格上当前那一张；一张都没有（没登录、没取到）时整份菜单也摆得出来、
        该灰的灰着——Win7 排查与自检（`main.selftest_menu_targets`）不联网也能真 exec 一遍。
        只讲这一张、**不动选中**（`build_menu(only=…)`）。
        """
        if cid is None:
            cur = self._grid.current_item()
            cid = getattr(cur, "key", None)
        model = self._grid.card_model()
        row = model.row_of_key(cid) if (model is not None and cid is not None
                                        and self._customer_by_key(cid) is not None) else -1
        menu = self._grid_menu.build_menu(QPoint(-10, -10), only=[row] if row >= 0 else [])
        texts = [a.text() for a in menu.actions() if not a.isSeparator()]
        if not self._exec_dialogs:
            if self._last_menu is not None:
                self._last_menu.deleteLater()
            self._last_menu = menu
            return texts
        try:
            menu.exec(QCursor.pos())
        finally:
            try:
                menu.deleteLater()
            except RuntimeError:
                pass                                # exec 期间菜单已被 Qt 收掉（PySide2 实见）
        return texts

    # ================================================================ 编辑区：进 / 出

    def new_customer(self) -> bool:
        """「新建客户」：开一张空白的编辑区。有没保存的改动先问。"""
        if self._writing:
            return False
        if self._editing and self._is_dirty() and not self.confirm_discard(self._draft_name()):
            return False
        self._begin_detail(cid=None, is_new=True)
        return True

    def open_customer(self, cid: int, *, ask: bool = True) -> bool:
        """打开第 cid 号客户（异步去取）。编辑区里有没保存的改动时先问（`ask=False` 由调用方先查过）。"""
        if self._writing:
            return False
        if ask and self._editing and self._is_dirty() \
                and not self.confirm_discard(self._draft_name()):
            return False
        self._begin_detail(cid=int(cid), is_new=False)
        return True

    def _begin_detail(self, *, cid: Optional[int], is_new: bool,
                      prefill: Optional[CustomerDraft] = None,
                      link_meeting_id: Optional[int] = None) -> None:
        self._bump_detail()
        self._editing = True
        self._is_new = is_new
        self._cid = cid
        self._original = None
        self._link_meeting_id = link_meeting_id
        # 换了一份草稿：上一份没交代清楚的新建 / 改动、没问的冲突都跟着那份草稿走了（C11 / C15 / C19）
        self._unsure_create = None
        self._unsure_update = None
        self._pending_conflict = None
        self._refresh_admin()
        if self._account is None:
            self._remember_account()
        self._detail_state.clear()
        self._history.clear()
        self._recap.clear()
        self._stack.setCurrentWidget(self._detail_page)
        if is_new:
            self._editor.load(prefill or CustomerDraft(), is_new=True)
            self._pristine = self._editor.draft()
            self._detail_title.setText(NEW_TITLE)
            self._show_form(True, side=False)
            self._editor.focus_name()
        else:
            self._pristine = None
            self._editor.load(CustomerDraft(), is_new=True)
            self._detail_title.setText(f"客户 #{cid}")
            self._show_form(False, side=False)
            self._load_customer()
            self._load_side()
        self._scroll.verticalScrollBar().setValue(0)
        self._sync_detail_buttons()
        if self._locked_why and is_new:
            self._show_lock()                        # 已有的那一家取回来时再说（_on_customer）

    def _show_form(self, on: bool, *, side: bool) -> None:
        """表单露不露（客户还没取回来时整块藏着：空表单上打的字会被取回来的那一份冲掉）。"""
        self._scroll.setVisible(on)
        self._history.setVisible(on and side)
        self._recap.setVisible(on and side)

    def _on_back(self) -> None:
        if self._writing:
            return
        if self._is_dirty() and not self.confirm_discard(self._draft_name()):
            return
        self._leave_detail(reload=not self._listed)

    def handle_back(self) -> bool:
        """壳层的「返回」/ Alt+左（2026-09-25）：编辑区露着时回客户列表——与页里那颗「返回客户列表」
        同一条路（没保存的改动照样先问；问了不放弃就留在编辑区，这一下也算本页接了）；
        列表层不接，壳层照常回上一页。"""
        if not self.can_handle_back():
            return False
        self._on_back()
        return True

    def can_handle_back(self) -> bool:
        """编辑区露着、且没有在存 / 删。正在写的时候页里那颗「返回」本来就灰着（等它回来），
        壳层那颗不替它挡、也不假装接了：照旧只管回上一页——离开本页不碰编辑区，
        写完那句话攒着下次进页再说（文件头第 8 条）。变了在 `_sync_detail_buttons` 里 emit。"""
        return self.showing_detail() and not self._writing

    def _leave_detail(self, *, reload: bool, speak: bool = True) -> None:
        """回列表。`speak=False`：回列表之后马上就要跳去别的页（「建档并关联」成功），
        攒着的话与被挡下的新建**一概不取**——取了就是说给马上要离开的列表听，回来时列表一重取
        状态条就清空了（B4 复核缺口）；留着等下次本页露着时再说（`_render_list` / 写完的收尾）。"""
        self._bump_detail()
        self._editing = False
        self._is_new = False
        self._cid = None
        self._original = None
        self._pristine = None
        self._link_meeting_id = None
        # 人放弃了这份草稿（或存好了）：没交代清楚的那次新建 / 改动、没问的冲突一并清掉（C11 / C15 / C19）
        self._unsure_create = None
        self._unsure_update = None
        self._pending_conflict = None
        self._detail_state.clear()
        self._history.clear()
        self._recap.clear()
        self._editor.load(CustomerDraft(), is_new=True)
        self._stack.setCurrentWidget(self._list_page)
        self._sync_detail_buttons()
        if reload:
            self._load()
        elif speak:
            self._show_list_notice()

    def _finish_detail(self, notice: str) -> None:
        """存好 / 删好之后：回列表、重取一遍，那句话跟着列表一起说。
        本页没露着就先不取（下次进页会取），那句话攒着等进页再说（文件头第 8 条）。
        已经攒着一句（比如「没删掉「X」：…」）的接在后面，不顶掉（C16）。"""
        self._hold_notice(notice)
        self._leave_detail(reload=self._active)

    def _bump_detail(self) -> None:
        for reads in (self._reads_customer, self._reads_history, self._reads_recap,
                      self._reads_lookup, self._reads_unsure):
            reads.bump()

    def _is_dirty(self) -> bool:
        """编辑区里有没有没保存的改动（新建：比打开那一刻；已有：比服务器那一份）。"""
        if not self._editing or self._pristine is None:
            return False
        draft = self._editor.draft()
        if self._is_new:
            return draft.to_create_payload() != self._pristine.to_create_payload()
        if self._original is None:
            return False
        return draft.is_dirty(self._original)

    def is_dirty(self) -> bool:
        return self._is_dirty()

    def unsaved_reason(self) -> str:
        """有没保存的改动时说一句（壳层退出确认接它，R2#14）；没有返回空串。"""
        if not self._is_dirty():
            return ""
        name = present.plain(self._editor.draft().name)
        if not name and self._original is not None:
            name = present.plain(self._original.name)
        if not name:
            return "新建的客户还没保存" if self._is_new else "客户的改动还没保存"
        return f"客户「{name}」的改动还没保存"

    def _draft_name(self) -> str:
        name = present.plain(self._editor.draft().name)
        if not name and self._original is not None:
            name = present.plain(self._original.name)
        return name or (NEW_TITLE if self._is_new else UNNAMED)

    def _sync_detail_buttons(self) -> None:
        loaded = self._is_new or self._original is not None
        busy = self._writing
        # 灰着的原因：正在写 > 本机登录失效（写的途中两者都成立时先记正在写，那一趟回来就放开）。
        # 2026-09-28 铁律 12：灰着的键不说为什么——原先每颗键的悬停都换成这句原因（B9），删掉；
        # 原因只交给编辑区记着（`disabled_reason()`），登录失效那句由状态条当结果说一次（`_show_lock`）
        off = WRITING_REASON if busy else (locked_reason(self._locked_why) if self._locked_why else "")
        self._save_btn.setEnabled(self._editing and loaded and not off)
        self._delete_btn.setVisible(not self._is_new)
        self._delete_btn.setEnabled(self._original is not None and not off)
        self._orders_btn.setVisible(not self._is_new)
        has_name = self._original is not None and bool(str(self._original.name or "").strip())
        self._orders_btn.setEnabled(has_name)
        self._back_btn.setEnabled(not busy)
        self._editor.set_disabled_reason(off)
        self._new_btn.setEnabled(not busy)
        # 编辑区露没露、写没写完变了：壳层「返回」键亮不亮跟着重算（接不接由 can_handle_back 说）
        self.back_state_changed.emit()

    # ================================================================ 编辑区：取数

    def _load_customer(self) -> None:
        cid = self._cid
        if cid is None:
            return
        gen = self._reads_customer.next()
        self._detail_state.show_loading(DETAIL_LOADING)

        def job(c, _cancel, _progress):
            return c.get_customer(cid)

        def done(result, err, g=gen):
            self._on_customer(g, result, err)

        self._start(job, "取客户", done)

    def _on_customer(self, gen: int, result: Any, err: Any) -> None:
        if not self._reads_customer.is_current(gen):
            return
        if err is not None:
            self._detail_state.show_error(err, retry=self._load_customer, prefix=DETAIL_FAILED)
            self._sync_detail_buttons()
            return
        self._put_original(result)
        self._show_form(True, side=True)
        if self._locked_why:
            self._show_lock()                        # 取回来了也改不了：原因接着说
        else:
            self._detail_state.clear()
        self._sync_detail_buttons()

    def _put_original(self, c: Any) -> None:
        self._original = c
        self._unsure_update = None                   # 换了底（取回来 / 重新载入）：上一趟对的是旧底
        # 编辑框里放原值（文件头第 10 条）；标题是显示用的，过 plain()
        self._editor.load(CustomerDraft.from_customer(c), last_contact=c.last_contact_at,
                          is_new=False)
        self._pristine = self._editor.draft()
        self._detail_title.setText(present.plain(c.name) or UNNAMED)

    def _load_side(self) -> None:
        self._load_history()
        self._load_recap()

    def _load_history(self) -> None:
        cid = self._cid
        if cid is None or self._is_new:
            return
        gen = self._reads_history.next()
        limit = int(self._settings.timeline_limit)
        self._history.show_loading()

        def job(c, _cancel, _progress):
            return c.list_meetings(customer_id=cid, limit=limit)

        def done(result, err, g=gen):
            if not self._reads_history.is_current(g):
                return
            if err is not None:
                self._history.show_error(err, retry=self._load_history)
                return
            self._history.set_meetings(list(getattr(result, "items", None) or []),
                                       total=getattr(result, "total", None))

        self._start(job, "取历史记录", done)

    def _load_recap(self) -> None:
        cid = self._cid
        if cid is None or self._is_new:
            return
        gen = self._reads_recap.next()
        self._recap.show_loading()

        def job(c, _cancel, _progress):
            return c.customer_recap(cid)

        def done(result, err, g=gen):
            if not self._reads_recap.is_current(g):
                return
            if err is not None:
                self._recap.show_error(err, retry=self._load_recap)
                return
            self._recap.set_recap(result)

        self._start(job, "取「上次这家」", done)

    def _on_phone_committed(self, row: Any, phone: str) -> None:
        """电话改过、离开焦点：去服务器查这个号码是不是已挂在别家名下。只提醒、不拦保存。"""
        from bll.brain.client import PHONE_MIN_DIGITS, normalize_phone

        if not self._editing or row not in self._editor.contact_rows():
            return                                  # 离开编辑区时焦点移走也会触发，那时不查
        row.lookup_gen += 1
        row_gen = row.lookup_gen
        norm = normalize_phone(phone)
        if len(norm) < PHONE_MIN_DIGITS:
            row.set_phone_note("")
            return
        gen = self._reads_lookup.value
        cid = self._cid

        def job(c, _cancel, _progress):
            return c.lookup_by_phone(norm)

        def done(result, err, r=row, rg=row_gen, g=gen, own=cid, nm=norm):
            if r not in self._editor.contact_rows():
                return                              # 那一行已经没了（删掉了 / 换了一家）
            # 旧号码的结果不许写在新号码下面（C12）：人动过框（代次对不上），或框里现在已经不是这个号了
            if rg != r.lookup_gen or normalize_phone(r.edit("phone").text()) != nm:
                return
            if g != self._reads_lookup.value:
                # 查的途中切走了页面、结果被作废（C13）：这个号码退回「没查过」。人已经回来了就当场
                # 补查，还没回来就等回到页面（refresh）或下次失焦再查——不然那句提醒静默没了
                r.mark_phone_unchecked()
                if self._active and self._editing:
                    r.recheck_phone()
                return
            if err is not None:
                r.set_phone_note(f"没查成这个号码登记过没有：{err.message}")
                return
            hits = [h for h in (result or []) if own is None or h.customer_id != own]
            notes = []
            for h in hits[:3]:
                who = present.plain(h.customer_name) or (
                    f"客户 #{h.customer_id}" if h.customer_id else "别的客户")
                contact = present.plain(h.contact_name) or present.UNKNOWN
                notes.append(f"这个号码已是「{who}」的联系人 {contact}")
            r.set_phone_note("；".join(notes))

        self._start(job, "按电话查重", done)

    def _recheck_phones(self) -> None:
        """回到页面：查重结果被作废过的那几行补查一遍（C13）。"""
        if not self._editing:
            return
        for row in self._editor.contact_rows():
            row.recheck_phone()

    # ================================================================ 编辑区：写

    def save(self) -> None:
        """「保存」：先校验；新建走 POST，已有的只发改了的字段（带联系人时先重读、防覆盖手机上的改动）。"""
        if not self._editing or self._writing:
            return
        if self._still_locked():
            self._show_lock()
            return
        if not self._is_new and self._original is None:
            return
        # 人自己点了保存：没问的那次冲突作废，按现在的草稿重新走一遍（重读时再撞上就当场问，C19）
        self._pending_conflict = None
        draft = self._editor.draft()
        problem = draft.validate()
        if problem:
            self._detail_state.show_message(problem, tone="warn")
            if problem == NAME_REQUIRED:
                self._editor.focus_name()
            return
        if self._is_new:
            unsure = self._unsure_create
            state = unsure.get("state") if unsure is not None else ""
            if state == "confirm":
                # 查过、也提醒过了，人还是要存：照常新建（人自己定的）
                self._unsure_create = None
            elif state in ("found", "undecided"):
                # 查过（已经有了 / 说不准）：提醒一次，再点才真的新建（C11）。说不准的那种原先每次
                # 点保存都只是再查一遍，永远建不了，而那句话写的是「再决定要不要重存」
                unsure.update(state="confirm",
                              note=FOUND_SAVE_TEXT if state == "found" else UNDECIDED_SAVE_TEXT)
                self._say_unsure_note()
                return
            elif unsure is not None:
                # 上一次新建没交代清楚：不直接再发一次 POST（多半会多出一家），先去查（C11）
                self._check_created(lead=UNSURE_SAVE_LEAD)
                return
            self._send_create(draft)
            return
        if self._unsure_update is not None:
            # 上一趟改动没交代清楚（超时 / 断连，C15）：它可能已经落地了，先重读一遍再说——
            # 照发的话，自己上一趟改的会被当成「手机上改过」，或者同一份改动再发一遍
            self._recheck_update(then_save=True)
            return
        patch = draft.diff_patch(self._original)
        if not patch:
            self._detail_state.show_message(NOTHING_TO_SAVE)
            return
        # 联系人（全量语义）与开户行账号（同一格整格替换，C4）都要先重读一次再发
        self._send_update(patch, draft=draft,
                          reread="contacts" in patch or "bank_info" in patch)

    def _send_create(self, draft: CustomerDraft) -> None:
        from bll import clock

        payload = draft.to_create_payload()
        link = self._link_meeting_id
        # 点保存那一刻（北京时间，与服务器的建档时间同一口径）：超时之后按它认「刚才建的」（C10）
        sent_at = clock.now()
        sent_name = str(payload.get("name") or "")

        def job(c, _cancel, _progress):
            created = c.create_customer(payload)
            link_err = None
            cid = created.id
            # 服务器没给回新客户的编号就不去关联（R2#12）：拿 None 去 PATCH 等于解除关联
            if link is not None and isinstance(cid, int) and not isinstance(cid, bool):
                try:
                    c.patch_meeting(link, customer_id=cid)
                except BrainError as exc:
                    link_err = exc
            return ("created", created, link_err)

        self._run_write(job, "正在新建客户", SAVING,
                        lambda result, err, n=sent_name, t=sent_at:
                        self._on_saved(result, err, creating=True, sent=(n, t)))

    def _send_update(self, patch: dict, *, draft: Optional[CustomerDraft] = None,
                     reread: bool = False) -> None:
        """PATCH 一家已有的客户。`reread=True` 先重读一次（带联系人、或开户行账号时）：

        - 服务器上的改动时间没变：照发（开户行账号按子格与重读的那份合并，C4）；
        - 变了、而服务器上那份**已经是人要改成的样子**（上一趟超时其实存上了）：说「已经存上了」，
          不进冲突框（C15）——不然自己刚才那次保存会被说成「手机上改过」；
        - 变了、带着联系人：回去问人（冲突）；只带开户行账号：按子格合并好照发，
          标量字段本来就不问（人没碰的字段不发，碰了的以这一次为准）。
        """
        cid = self._cid
        original = self._original
        expected = original.updated_at if original is not None else None
        snap = draft
        # 发出去的是哪一份、对着哪一份发的：超时 / 断连时记下来，人再点保存时认得出上一趟落没落地（C15）
        self._unsure_update = None
        sent = {"cid": cid, "draft": snap if snap is not None else self._editor.draft(),
                "original": original, "note": ""}

        def job(c, _cancel, _progress):
            send = dict(patch)
            if reread and snap is not None and original is not None:
                fresh = c.get_customer(cid)
                if (fresh.updated_at or "") != (expected or ""):
                    if snap.settled_on(original, fresh):
                        return ("already", fresh, None)
                    if "contacts" in send:
                        return ("conflict", fresh, send)
                send = snap.diff_patch(original, fresh=fresh)
            return ("saved", c.update_customer(cid, send), None)

        self._run_write(job, "正在保存客户", SAVING,
                        lambda result, err, s=sent: self._on_saved(result, err, update=s))

    def _on_saved(self, result: Any, err: Any, *, creating: bool = False,
                  sent: Optional[tuple] = None, update: Optional[dict] = None) -> None:
        if err is not None:
            if creating and is_unsure(err):
                self._say_create_unsure(err, sent)
            elif is_unsure(err):
                self._say_update_unsure(err, update)
            elif getattr(err, "needs_login", False):
                # 草稿留着：登录回来（同一个账号）接着存
                self._detail_state.show_error(err, prefix=SAVE_FAILED)
            else:
                self._detail_state.show_error(err, retry=self.save, prefix=SAVE_FAILED)
            return
        kind = result[0] if isinstance(result, tuple) and result else ""
        if kind == "conflict":
            self._on_conflict(result[1], result[2])
        elif kind == "saved":
            saved = result[1]
            name = present.plain(getattr(saved, "name", "")) or self._draft_name()
            self._finish_detail(f"已保存「{name}」。")
        elif kind == "already":
            self._say_already_saved(result[1])
        elif kind == "created":
            self._on_created(result[1], result[2])

    def _say_already_saved(self, fresh: Any) -> None:
        """重读回来的那份已经是人要改成的样子（C15）：说「已经存上了」，回列表（同一次正常的保存）。"""
        name = present.plain(getattr(fresh, "name", "")) or self._draft_name()
        self._finish_detail(f"已经存上了「{name}」：重新读了一遍，服务器上已经是你改的样子。")

    def _say_update_unsure(self, err: Any, sent: Optional[dict] = None) -> None:
        """保存（改已有客户）超时 / 断连（C15）：请求可能已经到了服务器，**不说「没存上」、不给「重试」**
        （重试会先重读，自己刚才那次改动会被当成「手机上改过」弹冲突框）；给「重新读一遍」去核实。

        记下 `_unsure_update`（发出去的是哪一份、对着哪一份）：被身份失效的锁顶掉之后解锁时重新说；
        人再点「保存」先重读一遍，认得出上一趟落没落地（同新建那一条，C11）。
        只记给还开着的这一份草稿——写的途中换了账号、编辑区已经清掉了，就不许再挂回去。"""
        note = update_unsure_text(unsure_cause(err))
        if (sent is not None and self._editing and not self._is_new
                and sent.get("cid") == self._cid and sent.get("original") is self._original):
            self._unsure_update = dict(sent, note=note)
        self._detail_state.show_message(note, action_text=REREAD_ACTION,
                                        on_action=self._recheck_update, tone="warn")

    def _say_update_unsure_note(self) -> None:
        """解锁时把那句「不确定存上没有」（改已有客户）重新说出来（锁的原因顶掉过它）。"""
        u = self._unsure_update
        if u is None or not self._editing or not u.get("note"):
            return
        self._detail_state.show_message(u["note"], action_text=REREAD_ACTION,
                                        on_action=self._recheck_update, tone="warn")

    def _recheck_update(self, then_save: bool = False) -> None:
        """「重新读一遍」：取服务器上现在那一份，说清存上没有（草稿不丢，见 `_on_rechecked`）。
        `then_save=True`：人点的是「保存」（上一趟没交代清楚），读回来说清之后接着存。"""
        cid, original = self._cid, self._original
        if not self._editing or self._is_new or cid is None or original is None:
            return
        gen = self._reads_unsure.next()
        self._detail_state.show_loading(REREADING)

        def job(c, _cancel, _progress):
            return c.get_customer(cid)

        def done(fresh, err, g=gen, o=original, ts=then_save):
            if not self._reads_unsure.is_current(g) or self._original is not o:
                return
            if err is not None:
                # 还是没读回来：仍然说不准，重试的是「读」不是「存」，不会多存一遍
                self._detail_state.show_error(err, retry=lambda: self._recheck_update(ts),
                                              prefix=REREAD_FAILED)
                return
            self._on_rechecked(o, fresh, ts)

        self._start(job, "重新读一遍客户", done)

    def _on_rechecked(self, o: Any, fresh: Any, then_save: bool) -> None:
        """重读回来下结论（C15）。拿**人现在这份**草稿比（读的途中人还可能在改）：

        - 上一趟（`_unsure_update`）其实落地了（`rebase_after` 认得出）：人之后没再改就说「已经存上了」；
          之后又改了几格就**换底**——以服务器现在那份为底、只留之后改的那几格——说清「那次存上了、
          之后的还没存」（第二轮核验：原先把自己那一趟的落地当成「别处改过」弹框，「重新载入」把之后
          改的丢了、还说「你刚才的改动没有保存」）；
        - 服务器上已经是人要的样子：「已经存上了」；
        - 服务器上动过、又不是人要的样子，而这次要带联系人清单（全量）：别处改过，回去问人；
        - 其余是没存上：服务器上一个字没动过；或者动过，但这次只改标量 / 开户行账号（本来就不问，
          重存时开户行账号按子格与服务器那份合并）。
        `then_save`：说清之后接着存（人点的是「保存」）。"""
        cur = self._editor.draft()
        sent = self._unsure_update
        self._unsure_update = None                   # 读回来了：上一趟怎么样，这里都交代清楚
        if sent is not None and sent.get("cid") == self._cid and sent.get("original") is o:
            rebased = cur.rebase_after(sent["draft"], o, fresh)
            if rebased is not None:
                if not rebased.diff_patch(fresh):
                    self._say_already_saved(fresh)
                    return
                self._rebase_on(fresh, rebased)
                if then_save:
                    self.save()
                    return
                self._detail_state.show_message(LANDED_THEN_EDITED, action_text=SAVE_TEXT,
                                                on_action=self.save, tone="warn")
                return
        if cur.settled_on(o, fresh):
            self._say_already_saved(fresh)
            return
        patch = cur.diff_patch(o)
        untouched = (getattr(fresh, "updated_at", None) or "") == (o.updated_at or "")
        if not untouched and "contacts" in patch:
            self._on_conflict(fresh, patch)
            return
        if then_save:
            self.save()
            return
        self._detail_state.show_message(
            UPDATE_NOT_SAVED if untouched else UPDATE_NOT_SAVED_CHANGED,
            action_text="重试", on_action=self.save, tone="warn")

    def _rebase_on(self, fresh: Any, draft: CustomerDraft) -> None:
        """换底：服务器上现在那份当成「打开时那一份」，编辑区只改和框里不一样的格子（`CustomerEditor.rebase`）。"""
        self._original = fresh
        self._editor.rebase(draft, last_contact=fresh.last_contact_at)
        self._pristine = CustomerDraft.from_customer(fresh)
        self._detail_title.setText(present.plain(fresh.name) or UNNAMED)
        self._sync_detail_buttons()

    def _on_created(self, created: Any, link_err: Any) -> None:
        name = present.plain(getattr(created, "name", "")) or self._draft_name()
        link = self._link_meeting_id
        new_id = getattr(created, "id", None)
        # 结果 + 原因，不接「请到「会话记录」那一场……」这类下一步（2026-09-28 铁律 12）
        if link is None:
            self._finish_detail(f"已新建客户「{name}」。")
        elif not isinstance(new_id, int) or isinstance(new_id, bool):
            # 服务器没给回编号：没去关联，也不说「已关联」（R2#12）
            self._finish_detail(f"已新建客户「{name}」，但服务器没给回这家客户的编号，没能把记录 #{link} "
                                "关联过去。")
        elif link_err is None:
            notice = f"已新建客户「{name}」并把记录 #{link} 关联到这家"
            if self._active:
                # 本页还露着：跳过去，确认那句话带到「会话记录」那边说（R2#8）；这边不留一份。
                # 跳之前不许取走被挡下的那一次新建（speak=False）：壳层切页会当场 on_leave，
                # 说给这张马上藏起来的列表听就丢了；留着，下次进页摆列表时再提醒。
                # 跳转没把本页撤下来（本页拎在单独窗口里）时，这一趟写的收尾会在列表上提醒
                self._leave_detail(reload=False, speak=False)
                self.go("meetings", {"meeting_id": link, "notice": notice})
            else:
                # 人点完保存就切走了：不拽他过去，那句话留在客户页
                self._finish_detail(notice + "。")
        elif is_unsure(link_err):
            # 关联那一趟超时 / 断连（C15）：服务器可能已经改上了，不说「没能关联过去」
            self._finish_detail(f"已新建客户「{name}」；不确定记录 #{link} 关联上没有"
                                f"（{unsure_cause(link_err)}）。")
        else:
            self._finish_detail(f"已新建客户「{name}」，但没能把记录 #{link} 关联过去："
                                f"{link_err.message}")

    def _say_create_unsure(self, err: Any, sent: Optional[tuple] = None) -> None:
        """新建时超时 / 断连（R2#11）：请求可能已经到了服务器，**不给「重试」**（再发一次就多一家）；
        说不确定、给「刷新列表」按名字查一次，草稿留着由人决定要不要重存。

        记下 `_unsure_create`（C11）：被身份失效的锁顶掉之后解锁时重新说出来；在的时候人再点
        「保存」先去查、不直接再发一次新建。"""
        name, since = (sent if sent else (self._editor.draft().name.strip(), None))
        self._listed = False                        # 回列表时重取：可能刚多了一家
        self._unsure_create = {"name": str(name or "").strip(), "since": since, "state": "unsure",
                               "note": create_unsure_text(unsure_cause(err)), "act": True}
        self._say_unsure_note()

    def _say_unsure_note(self) -> None:
        """把没交代清楚的那次新建现在是什么情况，说在编辑区的状态条上（C11）。"""
        u = self._unsure_create
        if u is None or not self._editing:
            return
        if u.get("act"):
            self._detail_state.show_message(u["note"], action_text=UNSURE_ACTION,
                                            on_action=lambda: self._check_created(), tone="warn")
        else:
            self._detail_state.show_message(u["note"], tone="warn")

    def _check_created(self, lead: str = "") -> None:
        """「刷新列表」：按名字把列表**查完**，说清刚才那次存上没有（草稿一个字不动，C10）。

        - 翻页查完：服务器按最近联系倒序，刚建的那家从没联系过，必然排在最后；只看第一页，
          被同名的、联系过的别家占满时就会把「存上了」说成「没存上」，人再存就多出一家；
        - 只认**自己名下、建档时间不早于点保存那一刻**（北京时间，留 `_CREATED_SLACK_S` 的余量）的
          同名客户是「刚才那一次」：管理员看得到别的销售的同名老客户，那些不许被说成「刚才存上了」；
        - 说不准（服务器没给建档时间、没查完）就如实说说不准，不下结论。
        """
        u = self._unsure_create
        if u is None:
            return
        name, since = u.get("name") or "", u.get("since")
        gen = self._reads_unsure.next()
        shown = present.plain(name) or NEW_TITLE
        limit = int(self._settings.customer_page_size)
        self._detail_state.show_loading(f"{lead}正在按「{shown}」查客户列表……")

        def job(c, cancel, _progress):
            items: List[Any] = []
            offset = 0
            complete = False
            while True:
                page = c.list_customers(q=name, limit=limit, offset=offset)
                got = list(getattr(page, "items", None) or [])
                total = getattr(page, "total", None)
                items += got
                offset += len(got)
                if isinstance(total, int) and not isinstance(total, bool):
                    if offset >= total:
                        complete = True
                        break
                    if not got:
                        break                       # 服务器说还有、却一行都不给：没查完
                elif len(got) < limit:
                    complete = True
                    break
                if cancel():
                    break
            return items, complete, str(getattr(c, "username", "") or "")

        def done(result, err, g=gen, nm=name, t=since):
            if not self._reads_unsure.is_current(g) or self._unsure_create is None:
                return
            if err is not None:
                self._detail_state.show_error(err, retry=lambda: self._check_created(),
                                              prefix="列表没查成：")
                return
            items, complete, user = result
            self._on_created_checked(nm, t, items, complete, user)

        self._start(job, "按名字查客户", done)

    def _on_created_checked(self, name: str, since: Any, items: list, complete: bool,
                            user: str) -> None:
        """「刷新列表」查回来之后下结论（C10）。说法与结论一致：查清了才清掉 `_unsure_create`。"""
        from datetime import timedelta

        shown = present.plain(name) or NEW_TITLE
        me = user or (self._account[1] if self._account else "")
        same = [c for c in items if str(c.name or "").strip() == name]
        # 自己名下的（服务器没给归属的也算——判不出来就别排除）
        mine = [c for c in same if not me or not c.owner_username or c.owner_username == me]
        floor = since - timedelta(seconds=self._created_slack_s()) if since is not None else None
        recent, unknown, older = [], [], []
        for c in mine:
            ts = present.parse_ts(c.created_at)
            if ts is None or floor is None:
                unknown.append(c)
            elif ts >= floor:
                recent.append(c)
            else:
                older.append(c)
        u = self._unsure_create
        if recent:
            when = present.when_label(max(recent, key=lambda c: present.parse_ts(c.created_at)).created_at)
        # 几句结论只说查到了什么、存上没有、再存会怎样（防重复建档的后果照留）；原先接的
        # 「确认是这家就点「返回客户列表」……」「先在列表里看一眼……」「可以再点「保存」」是下一步，
        # 2026-09-28 铁律 12 删掉
        if recent:
            when = present.when_label(max(recent, key=lambda c: present.parse_ts(c.created_at)).created_at)
            msg = (f"列表里已经有 {len(recent)} 家叫「{shown}」、{when} 刚建的客户，"
                   "多半就是刚才那一次，已经存上了；再存会多建一家。")
            if self._link_meeting_id is not None:
                msg += f"记录 #{self._link_meeting_id} 还没关联。"
            u.update(state="found", note=msg, act=False)
            self._say_unsure_note()
            return
        # 说不准的两种：记成「查过、说不准」——再点保存先提醒一次、再点才新建，不再每次都去查
        # （第二轮核验：原先停在「不确定」，每次点保存都只是再查一遍，永远建不了）
        if unknown:
            u.update(state="undecided",
                     note=(f"列表里有 {len(unknown)} 家叫「{shown}」的客户，但服务器没给建档时间，"
                           "看不出是不是刚才那一次；再存可能多建一家。"), act=True)
            self._say_unsure_note()
            return
        if not complete:
            u.update(state="undecided",
                     note=(f"和「{shown}」匹配的客户太多，只查了 {len(items)} 家，没能确认刚才存上没有；"
                           "再存可能多建一家。"), act=True)
            self._say_unsure_note()
            return
        # 查完了、没有刚才那一次：确定没存上，标志清掉（再点保存就照常新建）
        self._unsure_create = None
        if same:
            parts = []
            if older:
                last = max(older, key=lambda c: present.parse_ts(c.created_at))
                parts.append(f"最近的一家是 {present.when_label(last.created_at)} 建的")
            if len(same) > len(mine):
                parts.append(f"{len(same) - len(mine)} 家不在你名下")
            self._detail_state.show_message(
                f"列表里叫「{shown}」的 {len(same)} 家都不是刚才建的（{'，'.join(parts)}），"
                "刚才没存上。", tone="warn")
        else:
            self._detail_state.show_message(
                f"列表里没有叫「{shown}」的客户，刚才没存上。")

    def _created_slack_s(self) -> int:
        """认「刚才建的」的余量（秒）：设置里有 `created_slack_s` 这一格就用它（铁律 4），没有（这一格
        还没加进 `bll/brain/settings.py` / 升级上来的机器读不到新增的配置段）用代码层缺省。"""
        raw = getattr(self._settings, "created_slack_s", None)
        if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 0:
            return raw
        return _CREATED_SLACK_S

    def _on_conflict(self, fresh: Any, patch: dict) -> None:
        """重读发现服务器上那份在别处改过：问人「仍然保存 / 重新载入」。

        **人已经切去别的页了就不当场弹**（C19）：一个「在别处改过」的框突然弹在他正在操作的页面上，
        缺省键和 Esc 都是「重新载入」，他在别处按一下回车草稿就没了。记下来、在编辑区上写明，
        回到这一页（`on_enter`）再问；也可以点「现在决定」。"""
        locked = self._still_locked()
        if not self._editing:
            return                                   # 写的途中换了账号：编辑区已经清掉了，不问
        if not self._active or locked:
            # 本机身份失效锁着时同样不问：选「仍然保存」就是在没身份的时候发写请求。
            # 锁的原因占着状态条，解锁时（`_check_account`）再把这句说出来
            self._pending_conflict = (self._cid, fresh, patch)
            if locked:
                self._show_lock()
            else:
                self._say_conflict_deferred()
            return
        self._ask_conflict(fresh)

    def _say_conflict_deferred(self) -> None:
        """攒着的冲突说在编辑区上（人不在时撞上、或锁着时撞上解锁之后），点「现在决定」再问。"""
        if self._pending_conflict is None or not self._editing:
            return
        self._detail_state.show_message(CONFLICT_DEFERRED, action_text=CONFLICT_DECIDE_ACTION,
                                        on_action=self._resolve_conflict, tone="warn")

    def _resolve_conflict(self) -> None:
        """回到这一页（或点了「现在决定」）：把人不在时撞上的那次冲突问出来。
        已经不是那一家了、人又走了、或者人已经自己点了保存（重新走了一遍），就不问。
        本机身份失效锁着时也不问（核验对 C19 记下的那一条）：攒着，解锁后在编辑区上说明、再点「现在决定」。"""
        pending = self._pending_conflict
        if pending is None or not self._active or not self._editing or pending[0] != self._cid:
            return
        if self._still_locked():
            self._show_lock()
            return
        self._pending_conflict = None
        self._ask_conflict(pending[1])

    def _ask_conflict(self, fresh: Any) -> None:
        # 问的时候状态条只说事实（问题本身在确认框里，同一句不在页面上再写一遍）
        self._detail_state.show_message(f"{CONFLICT_TITLE}。", tone="warn")
        if self.confirm_overwrite():
            # 不照发旧的那份：手机上删掉的联系人旧 id 还在里面，服务器回 400、再点再 400（R1#3）
            again = overwrite_patch(self._editor.draft(), self._original, fresh)
            if again:
                self._send_update(again)
                return
            self._put_original(fresh)
            self._show_form(True, side=True)
            self._detail_state.show_message(ALREADY_SAME)
            self._sync_detail_buttons()
            return
        self._put_original(fresh)
        self._show_form(True, side=True)
        self._detail_state.show_message(RELOADED_TEXT, tone="warn")
        self._sync_detail_buttons()

    def delete_customer(self, cid: Optional[int] = None) -> None:
        """删一家客户（先确认）。不给 cid = 编辑区里这一家。"""
        if self._writing:
            return
        if self._still_locked():
            self._show_lock()                       # 本机登录失效：两处删除键都灰着（C18），这里再兜一层
            return
        from_detail = cid is None or (self._editing and cid == self._cid)
        if from_detail:
            c = self._original
        else:
            c = self._customer_by_key(cid)
        if c is None or not isinstance(getattr(c, "id", None), int):
            return
        cid = c.id
        name = present.plain(c.name) or f"客户 #{cid}"
        if not self.confirm_delete(name):
            return
        panel = self._detail_state if from_detail else self._list_state

        def job(cl, _cancel, _progress):
            cl.delete_customer(cid)
            return True

        def done(_result, err, fd=from_detail, nm=name, p=panel):
            if err is not None:
                if fd or self._active:
                    p.show_error(err, prefix=DELETE_FAILED)
                else:
                    # 从列表上删、人已经切走了（C16）：说给藏着的列表听，回来一重取就被清空了；
                    # 攒着，下次本页露着、列表摆出来时说。没带原因就只说没删掉（不接「请稍后再试」）
                    msg = str(getattr(err, "message", "") or "").strip()
                    self._hold_notice(f"没删掉「{nm}」：{msg}" if msg else f"没删掉「{nm}」。", warn=True)
                return
            notice = f"已删除「{nm}」。"
            if fd and self._editing and self._cid == cid:
                self._finish_detail(notice)
            else:
                self._hold_notice(notice)
                if self._active:
                    self._load()

        self._run_write(job, "正在删除客户", DELETING, done, panel=panel)

    def _run_write(self, job: Callable, label: str, busy_text: str,
                   on_done: Callable[[Any, Any], None], *, panel: Optional[StatePanel] = None) -> None:
        """写请求：置灰保存 / 删除 / 返回 / 新建，结果永远交代（不看代次）。收尾挂在 finished 上，
        而且只认最新那一趟（文件头第 3 条）。"""
        self._write_seq += 1
        seq = self._write_seq
        self._writing = True
        self._busy_text = busy_text
        self._busy_panel = panel or self._detail_state
        self._busy_panel.show_loading(busy_text)
        self._sync_detail_buttons()

        def finished(s=seq):
            if s != self._write_seq:
                return                               # 后面又发了一趟（「仍然保存」），等那一趟收尾
            self._writing = False
            self._sync_detail_buttons()
            # 写完了：被挡下的那一次新建现在可以提醒了。列表正在重取时不抢话——
            # 摆列表那一刻会连同「已保存 / 已删除」那句一起说，这里先说就把那句顶掉了；
            # 列表上正摆着一句没做成的话（「没删掉：…」）时也不许顶掉它，提醒接在它后面（C16）
            if self._pending_new is not None and self._active \
                    and self._stack.currentWidget() is self._list_page \
                    and not self._list_state.is_loading():
                if self._list_state.last_error() is not None:
                    self._offer_after_error()
                else:
                    self._show_list_notice()

        self._start(job, label, on_done, finished=finished, writes=True)

    # ================================================================ 跳转

    def _find_orders(self, name: Optional[str] = None) -> None:
        text = str(name if name is not None else getattr(self._original, "name", "") or "").strip()
        if text:
            self.go("orders", {"customer": text})

    def _open_meeting(self, mid: int) -> None:
        self.go("meetings", {"meeting_id": int(mid)})

    # 2026-09-28 铁律 12：原先还有 `_open_team_history`（管理员在「历史记录」空态上点「去团队共享看」）
    # 与 `_go_login`（状态条上「去设置登录」）两条只为指路的跳转，连同那两颗键一起删掉

    # ================================================================ 确认框

    def _ask(self, kind: str, title: str, body: str, *, confirm_text: str,
             cancel_text: str) -> bool:
        """问一句（全是危险动作：确认键红、缺省焦点在「取消」那一边）。测试开关见文件头。

        正文里有客户名（服务器来的），正文那一格按纯文字画——`<b>` 不许被当成富文本。"""
        self.last_confirm = (kind, title, body)
        if not self._confirm_dialogs:
            return bool(self.confirm_answers.get(kind, True))
        from ui.widgets.confirm_dialog import ConfirmDialog

        dlg = ConfirmDialog(self.dialog_parent(), title, body, confirm_text=confirm_text,
                            cancel_text=cancel_text, danger=True)
        label = dlg.findChild(QLabel, "confirmBody")
        if label is not None:
            label.setTextFormat(Qt.TextFormat.PlainText)
        try:
            # 直接比 1（= Accepted）：枚举转 int 在 PySide2 / PySide6 上口径不一，数字两边都认
            return int(dlg.exec()) == 1
        finally:
            dlg.deleteLater()

    def confirm_delete(self, name: str = "") -> bool:
        """「删除客户」确认框：删除 / 取消。"""
        return self._ask("delete", DELETE_TITLE, delete_body(present.plain(name) or UNNAMED),
                         confirm_text="删除", cancel_text="取消")

    def confirm_discard(self, name: str = "") -> bool:
        """「改动还没保存」确认框：放弃改动（True）/ 继续编辑（False）。"""
        return self._ask("discard", DISCARD_TITLE, discard_body(present.plain(name) or NEW_TITLE),
                         confirm_text="放弃改动", cancel_text="继续编辑")

    def confirm_overwrite(self) -> bool:
        """「这家客户在别处改过」确认框：仍然保存（True）/ 重新载入（False，Esc 同此）。"""
        return self._ask("conflict", CONFLICT_TITLE, CONFLICT_BODY,
                         confirm_text="仍然保存", cancel_text="重新载入")

    # ================================================================ 账号与会话

    def _session_now(self) -> Tuple[str, str, str]:
        """(会话指纹, 账号名, 为什么没身份)。有身份时第三项是空串。"""
        from bll.brain.errors import NO_SESSION_MSG
        from bll.brain.session import READ_FAILED_MSG, current_session, fingerprint_of

        try:
            token, username, why = current_session()
        except Exception as exc:  # noqa: BLE001 - current_session 自己不抛，这里再兜一层
            _log(f"读本机会话出错：{type(exc).__name__}")
            token, username, why = "", "", READ_FAILED_MSG
        why = "" if token else (str(why or "").strip() or NO_SESSION_MSG)
        return fingerprint_of(token, username), str(username or ""), why

    def _current_account(self) -> Tuple[str, str]:
        """(会话指纹, 账号名)。读不出来当没登录（指纹是空令牌的那一个）。"""
        fp, user, _why = self._session_now()
        return fp, user

    def _remember_account(self) -> None:
        """记下「屏幕上的数据是哪个账号取的」。现在没身份（账号名空）时不覆盖已记的那个——
        否则身份失效一下再换人登录，就认不出换了人（文件头第 5 条）。"""
        now = self._current_account()
        if self._account is None or now[1]:
            self._account = now

    def _check_account(self) -> None:
        """屏幕上的数据是不是这个账号的（文件头第 5 条）：
        - 新旧账号名都不为空而且不同：换了人，清空（草稿不许留给下一个账号）；
        - 现在没身份（本机身份失效）：草稿与列表都留着，编辑区锁住、说原因；
        - 同一个人（令牌换了）/ 之前没身份现在有了：记下新指纹，解锁，之前那句「登录过期」收回。
        """
        if self._account is None:
            return
        fp, user, why = self._session_now()
        old_fp, old_user = self._account
        if old_user and user and user != old_user:
            self._drop_other_account()
            return
        if why and old_user:
            self._locked_why = why
            self._show_lock()
            return
        changed = (fp, user) != (old_fp, old_user)
        was_locked = bool(self._locked_why)
        if user:
            self._account = (fp, user)
        self._locked_why = ""
        if changed or was_locked:
            for panel in (self._detail_state, self._list_state):
                if getattr(panel.last_error(), "needs_login", False):
                    panel.clear()
            # 身份换过（重新登录）：是不是管理员可能也变了（卡片上的「归属」、空列表那句跟着换）
            self._refresh_admin()
            # 锁住（或 401 要重新登录）时那句「不确定存上没有」被顶掉了，解锁时重新说出来（C11 / C15）；
            # 锁着时攒下的冲突也在这里说明，点「现在决定」再问（不在解锁这一刻弹框，C19）
            if self._detail_state.isHidden():
                if self._unsure_create is not None:
                    self._say_unsure_note()
                elif self._unsure_update is not None:
                    self._say_update_unsure_note()
                elif self._pending_conflict is not None:
                    self._say_conflict_deferred()
        self._sync_detail_buttons()
        self._sync_sync_button()

    def _drop_other_account(self) -> None:
        """换了人：清空列表与编辑区，丢了草稿要说一句。"""
        had_draft = self._editing and self._is_dirty()
        self._account = None
        self._locked_why = ""
        self._pending_new = None
        # 上一个账号读的两边（还在读的、没人看的那份清单）不留给下一个账号：手机端那一半是按他的权限读的。
        # 代次加一，还在路上的那一趟读回来也不认（复核：原先只丢等人看的那一份，读到一半换账号照样弹给下一个人）。
        # 正在写的那一段不拦：写之前它自己问一次 /api/me，账号不是读清单时那个就整份作废
        if self._sync_phase in ("reading", "review") and self.sync_dialog is None:
            task = self._sync_task
            if task is not None and callable(getattr(task, "cancel", None)):
                task.cancel()
            self._sync_gen += 1
            self._sync_phase = ""
            self._sync_review = None
            self._sync_task = None
            self._sync_sync_button()
        self._items, self._total, self._listed, self._query = [], None, False, ""
        self._grid.set_items([])
        self._sync_count()
        self._sync_more()
        self._list_state.clear()
        if self._editing:
            self._leave_detail(reload=False)
        self._search.clear()
        # 上一个账号攒着的话一律不说给下一个账号（整句换掉，不接在后面）
        self._pending_notice = ("账号换了，上一个账号没保存的改动已经清掉。" if had_draft
                                else "")
        self._pending_warn = False
        self._sync_detail_buttons()

    def _still_locked(self) -> bool:
        """锁着的话先再看一眼身份（可能已经好了）；还锁着返回 True。"""
        if not self._locked_why:
            return False
        self._check_account()
        return bool(self._locked_why)

    def _show_lock(self) -> None:
        """本机身份失效：编辑区与列表各说一句原因（不摆键），数据都留着。"""
        err = BrainError("no_session", self._locked_why)
        if self._editing:
            self._detail_state.show_error(err, prefix=LOCKED_DETAIL)
        self._list_state.show_error(err, prefix=LOCKED_LIST if self._listed else LIST_FAILED)
        self._sync_more()
        self._sync_detail_buttons()

    def _refresh_admin(self) -> None:
        """重看一眼是不是管理员（卡片上多一行「归属」、空列表那句按它说）。原先还告诉「上次这家」
        一场都没扫到时管理员多说半句（A6 / B14），那半句是说明，2026-09-28 铁律 12 删掉。"""
        self._admin = self._detect_admin()

    def _detect_admin(self) -> bool:
        """这台机器上登录的是不是管理员（以本机令牌为准，同顶栏与价格可见性）。"""
        try:
            from bll.auth.service import current_identity

            ident = current_identity()
            return getattr(ident, "via", "") == "cloud" and bool(ident.can("admin"))
        except Exception as exc:  # noqa: BLE001
            _log(f"读本机身份出错：{type(exc).__name__}")
            return False

    def _session_reason(self) -> str:
        """现在连不连得上明言大脑（不发请求）：连得上返回空串，连不上返回中文原因。

        判据借 `BrainClient.from_login()` 那一份（断网 → 地址没配 → 不在授权名单 → 没会话），
        建出来的 client 当场关掉，一个请求都不发。注入了 client 工厂（测试）时由它说了算。
        """
        if self.client_factory is not None:
            return ""
        try:
            from bll.brain.client import BrainClient

            client = BrainClient.from_login()
        except BrainError as err:
            return err.message
        except Exception as exc:  # noqa: BLE001 - 判不出来就让真去取的那一趟说
            _log(f"判会话出错：{type(exc).__name__}")
            return ""
        client.close()
        return ""

    # ================================================================ 双端同步

    @property
    def _syncing(self) -> bool:
        """读或写正在跑（清单等人看的时候不算：那颗键亮着，再点就丢掉那一份重读）。"""
        return self._sync_phase in ("reading", "writing")

    def _sync_button_reason(self) -> str:
        """「双端同步」现在为什么点不了：正在读 / 写 > 连不上明言大脑（断网 / 没配地址 / 没会话）。
        空串 = 能点。判据借 `_session_reason`（注入了 client 工厂时由它说了算）。"""
        if self._syncing:
            return SYNC_RUNNING
        return self._session_reason()

    def _sync_sync_button(self) -> None:
        """按此刻能不能同步，把那颗键亮起来或灰掉。灰着不说为什么（2026-09-28 铁律 12，取代 B9 那条
        「灰着一律说为什么」）：悬停恒是名字「双端同步」。"""
        self._sync_btn.setEnabled(not self._sync_button_reason())

    def sync_both(self) -> str:
        """「双端同步」第一段：后台读两边、算清单（`sync_read_job`），一个字不写。返回一句话（测试看它）。
        **不自动跑**：只有人点了才同步。键灰着还被叫到：正在读 / 写就只回一句、不动状态条；
        连不上就把原因当结果说在状态条上（「没同步成：原因」）。清单还等着人看时再点 = 丢掉那一份、重读。"""
        why = self._sync_button_reason()
        if why:
            self._sync_sync_button()
            if self._syncing:
                return SYNC_RUNNING
            said = f"{SYNC_FAILED}{why}"
            self._list_state.show_message(said, tone="warn")
            return said
        self._sync_review = None
        self._sync_phase = "reading"
        self._sync_gen += 1
        gen = self._sync_gen
        self._sync_sync_button()
        self._show_sync_progress(f"{SYNC_READING}……")
        task = self._start(sync_read_job, SYNC_READING,
                           lambda result, err, g=gen: self._on_sync_read(g, result, err),
                           finished=lambda g=gen: self._on_sync_task_finished(g))
        task.progress.connect(self._on_sync_progress)
        self._sync_task = task
        return f"{SYNC_READING}……"

    def _show_sync_progress(self, text: str) -> None:
        self._list_state.show_loading(text, action_text=SYNC_STOP_ACTION, on_action=self._stop_sync)

    def _stop_sync(self) -> None:
        """「停止」：读的时候停 = 一个都没写；写的时候停在手上这一家（`apply_plan` 每一项之前问一次）。"""
        task = self._sync_task
        if task is not None and callable(getattr(task, "cancel", None)):
            task.cancel()

    def _on_sync_progress(self, text: str) -> None:
        if self._syncing and self._list_state.is_loading():
            self._show_sync_progress(text)

    def _on_sync_task_finished(self, gen: int) -> None:
        """一段任务收尾（挂在 finished 上）：读完没进清单、写完了，都回到「没在同步」。
        不是这一代的不管（读完紧接着写的那条路上，读的那一段收尾时写的那一段正在跑）。"""
        if gen != self._sync_gen:
            return
        self._sync_task = None
        if self._sync_phase in ("reading", "writing"):
            self._sync_phase = ""
        self._sync_sync_button()

    def _say_sync(self, text: str, *, warn: bool = False) -> None:
        """同步的结果：本页露着写在列表的状态条上，切走了攒着下次说（写操作的结果永远不丢）。"""
        if self._active:
            self._list_state.show_message(text, tone="warn" if warn else "info")
        else:
            self._hold_notice(text, warn=warn)

    def _on_sync_read(self, gen: int, result: Any, err: Any) -> None:
        if gen != self._sync_gen:
            return                                             # 换过账号（或丢掉了这一份）：这一趟读的不要了
        if err is not None:
            self._sync_phase = ""
            if getattr(err, "kind", "") == "cancelled":
                self._say_sync(str(getattr(err, "message", "") or SYNC_DROPPED))
            elif self._active:
                self._list_state.show_error(err, prefix=SYNC_FAILED)
            else:
                self._hold_notice(f"{SYNC_FAILED}{getattr(err, 'message', '') or err}", warn=True)
            return
        review: SyncReview = result
        if not review.plan.has_work():
            # 没有要人看的：照缺省写一趟（只会补记对应关系，不改任何一格）；人没看过清单，没勾的不记成「人没勾」
            self._start_sync_apply(review.plan, None)
            return
        self._sync_phase = "review"
        self._sync_review = review
        if self._active:
            QTimer.singleShot(0, self._open_sync_review)       # 排队开：此刻还在任务收尾的信号里
        # 人不在这一页：不当场弹窗，回来时列表摆出来那一刻说一句、摆「看清单」（`_say_on_list`）

    def _sync_waiting(self) -> bool:
        """读好的清单还等着人看（窗没开着）。"""
        return self._sync_phase == "review" and self._sync_review is not None and self.sync_dialog is None

    def _open_sync_review(self) -> None:
        """开清单窗。人点「同步」才起写的那一段；关掉就什么都不写。"""
        review = self._sync_review
        if review is None or self.sync_dialog is not None:
            return
        from ui.widgets.brain.customer_sync_dialog import CustomerSyncDialog

        dlg = CustomerSyncDialog(self, review.snapshot, params=review.params, limits=review.limits,
                                 plan=review.plan)
        self.sync_dialog = dlg
        if not self._exec_dialogs:
            return                                             # 测试：由 finish_sync_review 作答
        self.finish_sync_review(int(dlg.exec()) == 1)

    def finish_sync_review(self, ok: bool) -> str:
        """清单窗关了：点了「同步」就起写的那一段，没点就什么都不写。返回一句话（测试看它）。"""
        dlg, self.sync_dialog = self.sync_dialog, None
        self._sync_review = None
        if not ok or dlg is None:
            self._sync_phase = ""
            self._sync_sync_button()
            if dlg is not None:
                dlg.deleteLater()
            self._list_state.show_message(SYNC_DROPPED)
            return SYNC_DROPPED
        plan, choices = dlg.outcome()
        dlg.deleteLater()
        self._start_sync_apply(plan, choices)
        return f"{SYNCING}……"

    def _start_sync_apply(self, plan: Any, choices: Any) -> None:
        self._sync_phase = "writing"
        self._sync_gen += 1
        gen = self._sync_gen
        self._sync_sync_button()
        self._show_sync_progress(f"{SYNCING}……")
        task = self._start(sync_apply_job(plan, choices), SYNCING, self._on_synced,
                           finished=lambda g=gen: self._on_sync_task_finished(g), writes=True,
                           quit_note=SYNC_QUIT_TEXT)
        task.progress.connect(self._on_sync_progress)
        self._sync_task = task

    def _on_synced(self, result: Any, err: Any) -> None:
        """写的收尾：成没成都要交代（换过账号也说：写的结果永远不丢）。写过东西就通知壳层阶段可能变了。
        什么都没写时那一句由 bll 定（`ALL_SAME` 只在两边真没留着不一样的时候说，复核）。"""
        self._sync_phase = ""
        if err is not None:
            self._say_sync(f"{SYNC_FAILED}{getattr(err, 'message', '') or err}", warn=True)
            return
        message = str(getattr(result, "message", "") or "").strip() or SYNC_NOTHING
        warn = bool(getattr(result, "server_error", "") or getattr(result, "cancelled", False))
        self._say_sync(message, warn=warn)
        self.notify_stage_changed()

    # ================================================================ 任务

    def _start(self, job: Callable, label: str, on_done: Callable[[Any, Any], None], *,
               finished: Optional[Callable[[], None]] = None, writes: bool = False,
               quit_note: str = "") -> BrainTask:
        task = BrainTask(job, client_factory=self.client_factory, label=label, writes=writes,
                         quit_note=quit_note)
        self._tasks.add(task)
        task.done.connect(on_done)
        if finished is not None:
            task.finished.connect(finished)
        discard_on_finish(task, self._tasks)   # 弱引用：lambda 攥着任务本身，跑完的一个都放不掉（2026-10-04）
        task.start()
        return task

    def wait_idle(self, ms: int = 3000) -> bool:
        """等本页发出去的任务都回来（回来之后又发的也等），再 processEvents 三次。都回来了返回 True。"""
        app = QApplication.instance()
        timer = QElapsedTimer()
        timer.start()
        while True:
            pending = list(self._tasks)
            if not pending:
                break
            left = int(ms) - int(timer.elapsed())
            if left <= 0:
                break
            for task in pending:
                task.wait(max(0, left))
            if app is not None:
                for _ in range(3):
                    app.processEvents()
        if app is not None:
            for _ in range(3):
                app.processEvents()
        return not self._tasks

    # ================================================================ 查（测试与排查用）

    def list_state(self) -> StatePanel:
        return self._list_state

    def detail_state(self) -> StatePanel:
        return self._detail_state

    def grid(self) -> CardGridView:
        return self._grid

    def editor(self) -> CustomerEditor:
        return self._editor

    def history_view(self) -> HistoryView:
        return self._history

    def recap_view(self) -> RecapView:
        return self._recap

    def search_box(self) -> QLineEdit:
        return self._search

    def showing_detail(self) -> bool:
        return self._stack.currentWidget() is self._detail_page

    def count_text(self) -> str:
        return "" if self._count.isHidden() else self._count.text()

    def more_text(self) -> str:
        return "" if self._more_btn.isHidden() else self._more_btn.text()

    def detail_title(self) -> str:
        return self._detail_title.text()

    def is_locked(self) -> bool:
        """本机身份失效、编辑区锁着没有（测试看它）。"""
        return bool(self._locked_why)

    def buttons(self) -> Dict[str, QPushButton]:
        """几颗键（测试看它们置没置灰、说没说为什么）。"""
        return {"new": self._new_btn, "save": self._save_btn, "delete": self._delete_btn,
                "back": self._back_btn, "orders": self._orders_btn, "more": self._more_btn,
                "sync": self._sync_btn}
