"""对话编排服务：消息组装 → 模型（流式/工具循环）→ 读写分级执行 → 会话留痕。

确认闸门（铁律 2）的实现位置：
- 模型发起的工具调用先进 `_process_queue`；readonly 工具当场执行；
- 写操作工具**不执行**，把 (工具名, 参数原值) 通过 on_event("confirm_required", …) 抛给
  UI 弹确认卡片，本轮暂停（返回 TurnState）；
- 用户点确认 → resume(state, approved=True) 才真正执行；点取消 → 给模型回一条
  「用户取消了该操作」的工具结果，模型继续把话说完。
- 2026-11-05 用户「会话中对于指令的放行过于繁琐，最好让用户尽量少点按钮」，拍板「只新增的直接做」：
  只新增一条、只产一份文件的写操作（`ToolSpec.asks` 为假：记待办、记忆、沟通记录、新建订单与客户、提议规则、转格式、
  跑核对、导出……）当场执行，工具条照摆参数原值与结果；改已有的、删除、让规则生效的照旧弹卡，而且模型一次交来的
  几项合成一张卡（payload 的 `items`，`card_ids` / `decisions`），点一次，卡上能逐项勾掉（`resume(skip=)`）。
事件回调 on_event(kind, payload)：
  chunk(str) / tool_call(dict) / tool_result(dict) / confirm_required(dict) /
  ui_action(dict) / file_ready(dict 工具产出的文件，界面摆成能点开的卡片) /
  notice(str 流内旁白，非终局) / done(str 最终回复) / error(str 中文人话)。

skill 权限（2026-08-30，用户反馈第 13 条）：工具可声明 requires_mode="maintenance"，
只有维护模式会话（chat_sessions.mode）能用；闸门有两道——_process_queue 在弹确认
卡片**之前**拦（免得用户确认了个执行不了的东西），_exec_tool 再拦一道（它是
handler 唯一的调用口）。提示词按当前业务阶段拼上已确认的 skill 条目，见
build_system_prompt_ex（原先另有一个只回二元组的 `build_system_prompt` 包一层，生产代码早就不调它、
只剩用例在用，2026-10-04 卡顿与瘦身第五波删了）。

一轮一条连接（2026-10-04 卡顿排查 F10-9）：原先读历史、拼提示词、存用户那句、每个工具、存回答各连一次库，
公司云库上新连一条要 0.6~0.75 秒，一轮没调工具也要连 4 次（模拟实测 2.4 秒压在回答前后）。现在
`run_turn` / `resume` 各借一条（`_TurnDb`，按线程挂，界面线程上同一个服务的改名、删会话不会拿到它），
读完那一段先回滚（只读事务、元数据锁不跨过几十秒的模型调用），工具跑完也回滚——与原先「用完就关」
时服务器做的一样，工具没提交的东西照旧作废，工具出错留下的半截不会被后面存回答那一下顺手提交。
隔了几秒没用（中间等过模型）先探一下活，探不通、或语句报「连接断了」（2006 / 2013）就扔掉重连——
重连走 `db.connect`，连不上照旧抛 DbUnavailable，那句中文原因原样交给模型与界面。
**绝不跨挂起持有**：等确认卡片、等界面动作时这一轮的 run 已经返回，连接随之关掉；回程（resume）
跑在另一个线程上，自己再借一条。

2026-10-15 用户：「不要出现任何关于ai的工作状况的提醒文字」（铁律 12 延伸）——`notice` 旁白删了三句：
知识页裁掉了几页（只进 stderr 与回执）、分流口径没读进来（只进 [route] 日志）、回答里的标准号是凭记忆说的
（`_unseen_standards_note` 整个删了）；提示词文件找不到那句只剩「找不到提示词文件 prompt_chat.md。」。

「优化转换规则」那种对话（2026-11-01，`bll/rules/optimize.py`）：每一轮开头读这个对话的任务（改哪几类规则、临时信息），
摆一条 system 说清哪份是人工做的、只许改哪几类；模型交来的参数先按任务补缺省（`_with_task_defaults`，确认卡上摆的是补过的），
碰到这几类以外的规则就拦（`_out_of_task`，弹卡之前与执行之前各一次）；`optimize.CONSENTED` 里的写操作（试转）不弹卡、直接跑
——用户拍板「开始那一下就算同意」，交规则照旧弹卡（2026-11-05 起试转本来就是只产文件的写操作、哪儿都直接跑，这一条只剩给以后别的同意项用）。

依据表（2026-10-21，用户调研黑湖科技的数据 Agent 之后拍板「可以全做」）：模型正常答完、这一轮只读工具交回了成列记录时，
`_offer_evidence` 在 done 之后发一个 `file_ready`，把那些记录原样摆成一份 xlsx（`bll/ai/evidence_table.py`），
对话页在回答下面摆一张文件卡。读的是这一轮交给模型的工具结果，模型那一侧一个字不变（不说附了表，前缀缓存不动）。

agent 层（2026-11-08，`bll/agent/`）：① **任务**——工作模式要记任务的对话（`tasks.tasked`：总结规则 / 优化转换规则）在
`_run_turn` 开头读 / 建一件 `Task`（存公司库 `form_drafts`，`agent-task:s<会话>`），查过的草稿指纹灌回 `_checked_for`，
每一次工具调用之后 `_task_record`（对上哪一步、做成没有），答完 `_finish` 标步骤；每一轮摆 `tasks.note` 那一段（不存历史）。
「优化转换规则」的改哪几类 / 临时信息从此记在任务的 `state["optimize"]` 里（`_rule_task_of`），本机 `session_files` 那一份只剩老对话的退路。
② **环境快照**——`run_turn(env=)` 收壳层拼的「应用此刻的样子」，`_env_note` 摆成一条 system 在用户那句话前面（不存历史）。
2026-12-12 起快照里还有此刻摆在屏幕上的每一页上的字（`screens`）：「看屏幕上的页面」（`screen_read`）读全的，这一轮没交屏幕
就不摆它（`_env_screens`）；点卡 / 界面动作回程时 `resume(env=)` 换成那一刻的快照，**一条 message 都不插**。
"""

from __future__ import annotations

import json
import sqlite3
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from bll.ai import company_data
from bll.ai.llm_client import ChatResult, LlmError, ToolCall, chat, snapshot_messages
from bll.ai.router import pick_route
from bll.ai.sanitize import sanitize_reply
from bll.ai.tools import TOOLS, tool_schemas
from bll.store import db
from bll.store.dbapi import DbUnavailable
from bll.version import AI_NAME, APP_NAME

_ROOT = Path(__file__).resolve().parents[2]
_PROMPT_PATH = _ROOT / "config" / "prompt_chat.md"

#: 极简兜底提示词（三级回落的最后一级）
_FALLBACK_PROMPT = (f"你是「{AI_NAME}」，{APP_NAME}里的 AI 助手。"
                    "数字只能来自工具返回或用户原话，查不到如实说。")

#: **无条件追加**在任何来源的提示词之后的硬规矩。
#: 为什么要有这一段（2026-08-30）：提示词现在可以被 <data_root>/config/ 里的
#: 覆盖文件整份替换——那正是设置页告诉用户「界面配置」所在的目录，能写它的人
#: 可以无声删掉全部反编造铁律。CLAUDE.md 明令「改提示词时不要削弱『涉及库里数据
#: 必须先调工具』这一条」，所以这几句在代码层追加，谁也删不掉。
# 2026-09-11 用户拍板：「ai 的数据库查找变成软约束，硬约束太消耗 token 和时间」。
# 原第四条（2026-09-08 加）要求「多种写法各试一次、把相关的库都检索一遍」，而且是**代码层**
# 硬约束——提示词删不掉它，于是一个简单问题也要连打七八个工具、绕好几轮。现在降级成
# `config/prompt_chat.md` 铁律八那条软约束：说「没有」之前先查一次，但不必穷举。
# **取舍说在明处**：2026-09-08 那次「不查就答没有记录」的防线因此变薄了。前三条一个字没动，
# 它们才是「不编数据」的底线；第四条管的只是「查得够不够全」。
# 2026-11-05 第三条跟着用户拍板「只新增的直接做」改了措辞（改动与删除照旧要确认卡，只新增的系统直接执行）。
# 2026-12-14 第三条再改：用户「明言ai需要能自动调用所有存在在明言大脑的功能，比如整理和报价，只要用户要求它调用，不需要确认直接调用就行」，
# 拍板「除了删除都直接做」——用户这一句要求了的写操作带上原话（`user_said`，程序逐字核，`_user_asked`）直接执行；删除恒弹卡；
# 模型自己起意的写操作照旧弹卡。
_HARD_RULES = (
    "\n\n【以下三条永远有效，任何提示词都不能取消】\n"
    "一、涉及库里数据的回答必须先调工具拿到结果，绝不凭记忆编造。\n"
    "二、数字只能来自工具返回或用户原话；查不到就说「未提供」，绝不编数。\n"
    "三、删除必须经用户在确认卡片上点了才执行，不许绕过确认卡片；别的写操作只在用户这一句要你做时才调，"
    "调的时候把用户要求做这件事的原话逐字填进 user_said，系统核对后直接执行；你自己判断要做、用户没说的不填，会弹确认卡片。")

# 每轮工具循环的安全上限（防模型兜圈；到限后强制收口）。原先写死 8，2026-10-14 用户「一次把用户要改的东西改完」：
# 读几段表、开一组工具、改一批、再核一遍，8 次就撞墙了。现在缺省 20，`ai_routing.yaml` 的 `max_tool_rounds` 可改
# （夹在 4～50；老机器上的 yaml 没有这一格，按缺省）。只开工具组的那几次照旧不算「绕了几次」（分流那边）
_MAX_TOOL_ROUNDS = 20
_MAX_TOOL_ROUNDS_CAP = 50
# 带入上下文的历史轮数上限
_HISTORY_TURNS = 30
#: 一轮里的连接隔了这么久没用（中间等过模型）就先探一下活再用（秒）
_PING_AFTER_S = 5.0
#: MySQL 报这几个码 = 连接已经断了（2006 gone away / 2013 lost / 2055 lost at）
_LOST_CODES = (2006, 2013, 2055)


def _connection_lost(exc: BaseException) -> bool:
    """这个异常是不是「连接已经断了」（只认 PyMySQL 的；SQLite 没有这回事）。"""
    from bll.store import dbapi

    pm = getattr(dbapi, "pymysql", None)
    if pm is None:
        return False
    if isinstance(exc, pm.err.InterfaceError):
        return True
    return (isinstance(exc, pm.err.OperationalError) and bool(exc.args)
            and exc.args[0] in _LOST_CODES)


def _still_alive(conn) -> bool:
    """公司云库那条探一下活（一次往返）；SQLite 恒为活的。"""
    from bll.store import dbapi

    if not dbapi.is_mysql(conn):
        return True
    from bll.store import conn_reuse

    try:
        raw = conn._live()                                  # noqa: SLF001
    except Exception:  # noqa: BLE001 - 包装已经作废
        return False
    return conn_reuse._alive(raw)                           # noqa: SLF001 - 同一份探活写法


class _TurnDb:
    """一轮对话（一次 run_turn 或 resume）借的那一条连接。见文件头「一轮一条连接」。"""

    def __init__(self, opener) -> None:
        self._open = opener
        self.conn = None
        self._last = 0.0

    def get(self):
        """拿这一轮的连接：还没连就连（连不上抛 DbUnavailable），闲久了先探活、探不通就重连。"""
        conn = self.conn
        if conn is not None and time.monotonic() - self._last > _PING_AFTER_S and not _still_alive(conn):
            self.drop()
            conn = None
        if conn is None:
            conn = self._open()
            self.conn = conn
        self._last = time.monotonic()
        return conn

    def settle(self) -> None:
        """用完一段：没提交的一律回滚（= 原先关连接时服务器做的事）。回滚不成就扔掉，下一次重连。"""
        conn = self.conn
        if conn is None:
            return
        if getattr(conn, "_dirty", True) is False:
            # 公司云库那条自己记着「提交之后跑过语句没有」（dbapi.MySqlConn）：刚提交过就不必再白跑一个来回
            self._last = time.monotonic()
            return
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001 - 连接已经断了：扔掉，下一次 get() 重连
            self.drop()
            return
        self._last = time.monotonic()

    def drop(self) -> None:
        conn, self.conn = self.conn, None
        if conn is not None:
            try:
                conn.close()
            except Exception:  # noqa: BLE001 - 已经断了
                pass


@dataclass
class TurnState:
    """一轮对话的可暂停状态（等确认时挂起在这里）。"""

    session_id: int
    messages: list[dict]
    queue: list[ToolCall] = field(default_factory=list)
    tool_trace: list[dict] = field(default_factory=list)
    rounds: int = 0
    db_path: str | None = None
    awaiting: bool = False
    #: 在等什么：
    #: - ""          没在等
    #: - "confirm"   等用户点确认卡片（写操作）
    #: - "ui_action" 等 UI 在主线程里执行完界面动作并回灌中文结果
    awaiting_kind: str = ""
    #: 本轮所属会话的模式（normal / maintenance / rule_learn / custom:<编号>，`bll/ai/work_modes.py`）。
    #: run_turn 开头读一次，本轮内不变。
    mode: str = "normal"
    #: 这个工作模式要全程用强模型时分流写的原因（`work_modes.strong_reason`）；空 = 照平常的四个信号判
    strong_reason: str = ""
    #: 本轮用户那条 chat_turns 的 rowid——skill 条目的 source_ref 用它回指
    #: 「哪次会话的哪一轮」。
    user_turn_id: int = 0
    #: 用户这一轮说的原话。分流（bll/ai/router.py）按它判长难；**必须存在 state 上**
    #: ——确认卡片回程时 messages 末尾是 tool 结果，从那儿反推会拿到错的东西。
    user_text: str = ""
    #: 这个会话里用户刚放进对话的文件（新的在前，[{file_id, name}]）。工具不传编号时
    #: 默认用它们（`ToolContext.context_files`）；确认卡片回程也从这里带，别从 messages 反推。
    context_files: list = field(default_factory=list)
    #: 这一轮开着的工具组（`bll/ai/tools.TOOL_GROUPS` 的 key，2026-10-06 按需分组）。
    #: run_turn 开头按「这个对话前几轮用过的组」与维护模式摆好，模型调 open_tools 往里加；只加不减。
    open_groups: list = field(default_factory=list)
    #: 这一轮真用到的组（模型打开的、或调了组里的工具的）——收尾时记进会话的组记忆
    used_groups: list = field(default_factory=list)
    #: 只调了 open_tools 的那几次模型调用。分流的「绕了几次」信号不算它们：
    #: 打开工具是分组带来的额外一步，不说明问题变难了
    open_only_rounds: int = 0
    #: 这个对话的「优化转换规则」任务（`bll/rules/optimize.Task`）；不是那种对话是 None。run_turn 开头读一次，
    #: 确认卡片回程照它（回程里不重读：这一轮按开轮时定的范围走完）
    rule_task: object = None
    #: 眼前这张确认卡上摆着的那几项（工具调用编号，按队列先后）。2026-11-05 用户「放行过于繁琐」：
    #: 模型一次交来的几项要确认的写操作合成一张卡，点一次（`_card_batch`）
    card_ids: list = field(default_factory=list)
    #: 点了卡之后每一项的定夺：工具调用编号 → True 执行 / False 不做。轮到那一项时取走（`_process_queue`）
    decisions: dict = field(default_factory=dict)
    #: 这个对话的任务（`bll/agent/tasks.Task`，2026-11-08 agent 层）；工作模式不记任务的对话是 None。
    #: run_turn 开头读 / 建一次，每次工具调用之后记账（`_task_record`），答完标步骤（`_finish`）
    agent_task: object = None
    #: 这一轮壳层交来的环境快照（`bll/agent/env.Snapshot` 的字典形：人在哪一页、当前单、审单详情、整理框里的文件）；没交是空
    env: dict = field(default_factory=dict)
    #: 写操作带来的用户原话（2026-12-14，`tools.USER_SAID`）：工具调用编号 → 那几个字。轮到它时从参数里拿走记在这里，
    #: 核得上用户这一句就不弹卡（`_user_asked`）；确认卡回程沿用这一份
    asked: dict = field(default_factory=dict)
    #: 这一轮每个写操作「要做的事」那一句与逐项几行（2026-12-06）：工具调用编号 → `bll/ai/tool_brief.payload` 的字典。
    #: 弹卡前 / 直接执行前算一遍记在这里，卡片、工具条、存档都取这一份（执行之后对象可能已经改了、删了，不重算）
    briefs: dict = field(default_factory=dict)
    #: 这一轮没做成（被拦、参数读不出、连不上库、程序出错）的那几次工具调用**给人看的**那一句：工具调用编号 → 文字
    #: （2026-12-06）。回给模型的那一份后面还接着只给它的半句（英文工具名、改走哪条路），那半句不上屏、不进存档：
    #: 工具条的结果与 `_archive_trace` 都取这里的（`_denial` / `_held` / `_exec_tool`）
    shown: dict = field(default_factory=dict)
    #: 没人看着的一轮（2026-12-15 助手自己跑，`bll/agent/autorun`）：界面动作、启用卡、选项卡、看屏幕都不做（`_no_screen`）
    unattended: bool = False
    #: 用户这一句是程序写的（自己跑的头一句，不是人说的）：`user_said` 一律不认（`_user_asked`）——**硬闸**；
    #: 人回来点卡接着跑这一轮时照旧
    auto_text: bool = False
    #: 从后台挂起处接回来的这一轮（`ChatService.parked`）：存着的那一份原文。点卡回程先抢着把它清掉（`_claim_parked`），
    #: 同一个人两台电脑都打开了，只有一台做得成
    parked_raw: str = ""
    #: 这一轮摆出的选项（`ask_choices`，2026-12-15）：摆了就在这一次工具调用之后收尾（`_end_on_choices`）——
    #: 回答取调它的那一条的正文（念给他听的那几句），选项排在回答下面，不再多调一次模型
    choices: dict | None = None


def _reference_note(user_text: str) -> str:
    """按用户这句话从参考资料里自动查一次（`bll/knowledge/retrieve.auto_context`）。

    分数够不着门槛（`search.auto_min_coverage`）就返回空串——日常的「把这单转成合同」不带任何条文。
    查到了就记一笔回执（交给模型的是哪几段）。永不抛：检索出任何错都不该拦住对话。"""
    try:
        from bll.knowledge import retrieve

        text, found = retrieve.auto_context(user_text)
    except Exception as exc:  # noqa: BLE001
        print(f"[knowledge] 自动检索出错: {exc!r}", file=sys.stderr, flush=True)
        return ""
    if text:
        cites = [h.chunk.cite for h in found.hits]
        print(f"[knowledge] 对话自动检索带了 {len(cites)} 段：{cites}", file=sys.stderr, flush=True)
        try:
            from bll.knowledge.knowledge_log import record as record_knowledge

            record_knowledge(feature="chat", included=[], omitted=[], chars=len(text), budget=0,
                             retrieved=cites, note="按用户这句话自动检索参考资料")
        except Exception:  # noqa: BLE001
            pass
    return text


# 原先这里有 `_unseen_standards_note`（2026-09-30）：回答里提到的标准号这一轮的资料里没有时，回答后面接一行
# 「……是模型凭记忆说的，版本与条号未经核对。」——2026-10-15 用户「不要出现任何关于ai的工作状况的提醒文字」，
# 那一行与这个函数删了。不许凭记忆说标准条文这件事仍由提示词管（`config/prompt_chat.md`「不许凭记忆说标准里怎么规定」）。


_WEEKDAYS = "一二三四五六日"


def now_note() -> str:
    """这一轮的北京时间，只给模型看（2026-10-14 真 qwen 实测：「提醒我明天上午 9 点…」它不知道今天几号，
    绕了 8 轮去查库、翻文件、看核对记录，最后照「库里最新登记时间」推明天）。摆在用户这句话前面、不存历史，
    不进第一条（那一条要整段命中缓存）。"""
    from bll import clock

    t = clock.now()
    return (f"现在是北京时间 {t:%Y-%m-%d} 星期{_WEEKDAYS[t.weekday()]} {t:%H:%M}。"
            "用户说的「今天」「明天」「下周一」「月底」都按这个算，不用去库里推日子。")


def context_files_note(files: list[dict]) -> str:
    """摆在用户这句话前面的那条 system 提示：本会话刚放进来的是哪几份（2026-09-23）。

    用户原话：「当 ai 会话窗使用核对和格式功能的时候，时常读错文件，引用错误的历史文件。
    如果一个两个或者三个文件被前后脚放进对话框，然后马上要求使用功能，那么默认只读这几个。」
    模型此前只能靠 `recent_files` 猜——那里列的是**全库**最近登记的文件，别的机器、别的单子
    导入的也在里面，于是「刚放进来的两份」常常被换成库里更早的历史文件。
    """
    batch, earlier = [], []
    has_batch = any(isinstance(f, dict) and "batch" in f for f in files)
    picked_any = False
    for f in files[:12]:
        try:
            fid = int(f.get("file_id"))
        except (TypeError, ValueError):
            continue
        one = f"#{fid} {str(f.get('name') or '').strip() or '（无文件名）'}"
        pages = f.get("pages") if isinstance(f.get("pages"), (list, tuple)) else None
        if pages:
            # 卡片上选了页（2026-10-24）：说给模型听，不然它以为手上是整份
            from bll.formats.sheet_pick import pages_text

            try:
                total = int(f.get("page_total") or 0)
            except (TypeError, ValueError):
                total = 0
            shown = pages_text(pages, total)
            if shown:
                one += f"（用户只选了第 {shown} 页" + (f"，共 {total} 页）" if total else "）")
                picked_any = True
        check = f.get("check") if isinstance(f.get("check"), dict) else None
        if check and any(check.get(k) for k in ("items", "aspects", "columns")):
            # 卡片上「核对项」勾过（2026-11-04）：check_files 会自己只核那几样，模型别再拿 items 盖掉。
            # 只给模型看，所以点名是哪几片（前 20 个），不只说「N 个编号」
            from bll.check.focus import ASPECT_ZH

            items = [str(x) for x in check.get("items") or []]
            bits = []
            if items:
                bits.append("编号 " + "、".join(items[:20]) + (f" 等 {len(items)} 个" if len(items) > 20 else ""))
            names = [ASPECT_ZH[a] for a in check.get("aspects") or [] if a in ASPECT_ZH]
            names += [f"《{c}》" for c in check.get("columns") or []]
            if names:
                bits.append("、".join(names))
            if bits:
                one += "（核对时只核" + "；".join(bits) + "）"
        (batch if (not has_batch or f.get("batch")) else earlier).append(one)
    if not batch and not earlier:
        return ""
    # 2026-10-14 分成「最近那一批」与「早先放的」（用户「不错误读取会话历史中的文件，而是正确读取用户最近发的文件」）：
    # 原先整个会话放过的都算「刚放进来的」，第 1 轮的 A 与第 10 轮的 B 在「核对这几份」时被一起用上
    text = ""
    if batch:
        text = ("【用户最近放进来的文件，新的在前】" + "、".join(batch)
                + "。用户说「这几份」「刚才的文件」「放进来的文件」，或放完文件紧接着要求核对、"
                  "转格式、读内容，指的就是这几份：read_file / convert_file / check_files 不传编号"
                  "就默认用它们，不要去 recent_files 里挑更早的历史文件，也不要拿对话历史里提到过的旧编号。")
    if earlier:
        text += (("\n" if text else "") + "【这个会话早先放进来的文件】" + "、".join(earlier)
                 + "。只有用户点名（说出文件名、编号，或说「之前那份」）才用它们。")
    if picked_any:
        text += ("\n带「用户只选了第 N 页」的那几份，read_file / convert_file / check_files 不传 pages 就只用那几页；"
                 "用户在话里另说了要哪几页，就照他说的填 pages（从 1 数）。")
    return text


def _current_stage_key(conn) -> str:
    """当前业务阶段的 key（第一个没做完的阶段）。算不出来就 "global"，不猜。"""
    try:
        from bll.workflow.stages import stage_states

        for st in stage_states(conn):
            if st.state not in ("done", "skipped"):
                return st.key
        return "deliver"       # 全做完了就停在交付
    except Exception:  # noqa: BLE001 - 阶段算不出不该拦住对话
        return "global"


def _base_prompt() -> tuple[str, bool]:
    """基础提示词。三级回落：用户配置目录 → 仓库 config → 内置极简串。

    返回 (提示词, 是否落到了内置兜底)。打包后仓库 config 在 _internal/ 里是只读的
    但**读得到**；用户配置目录那份是给现场改提示词用的覆盖层。
    落到第 3 级说明两份文件都丢了——调用方要把这事告诉界面，不许静默。
    """
    from bll import config as _cfg   # 延迟属性查找，conftest 的 monkeypatch 才拦得住

    for candidate in (_cfg.user_config_dir() / "prompt_chat.md", _PROMPT_PATH):
        try:
            if candidate.is_file():
                return candidate.read_text(encoding="utf-8"), False
        except OSError:
            continue
    return _FALLBACK_PROMPT, True


#: 提示词里「某一组工具怎么用」那几节的标题（2026-10-06 按需分组）：`## 工具组：check`
_GUIDE_HEAD = "## 工具组："
#: 提示词里「某一种工作模式怎么干活」那几节的标题（2026-10-16 工作模式，`bll/ai/work_modes.py`）：
#: `## 工作模式：rule_learn`。只在那个模式的对话里接进第一条 system，别的时候哪儿都不发
_MODE_HEAD = "## 工作模式："


def split_prompt(text: str) -> tuple[str, dict[str, str], dict[str, str]]:
    """把提示词拆成三份：每次都发的那段、每组工具的用法（key → 正文）、每种工作模式的指令（key → 正文）。"""
    lines = str(text or "").splitlines(keepends=True)
    head: list[str] = []
    guides: dict[str, list[str]] = {}
    modes: dict[str, list[str]] = {}
    into: list[str] | None = None
    for line in lines:
        if line.startswith(_GUIDE_HEAD):
            into = guides.setdefault(line[len(_GUIDE_HEAD):].strip(), [])
            continue
        if line.startswith(_MODE_HEAD):
            into = modes.setdefault(line[len(_MODE_HEAD):].strip(), [])
            continue
        (into if into is not None else head).append(line)
    return ("".join(head).rstrip() + "\n", {k: "".join(v).strip() for k, v in guides.items()},
            {k: "".join(v).strip() for k, v in modes.items()})


def split_tool_guides(text: str) -> tuple[str, dict[str, str]]:
    """把提示词拆成「每次都发的那段」与「每组工具的用法」（key → 正文）。

    `config/prompt_chat.md` 末尾那几节「## 工具组：<key>」只在那一组打开时随 open_tools 的结果
    交给模型（固定开销瘦身，2026-10-06）。**用法仍写在提示词文件里**，现场照旧能改；
    老机器上没有这几节的覆盖文件整份当常驻段，行为与以前相同。
    「## 工作模式：<key>」那几节两边都不进（2026-10-16，见 `split_prompt`）。"""
    head, guides, _modes = split_prompt(text)
    return head, guides


def _group_guides() -> dict[str, str]:
    """现读提示词里每组工具的用法（同 `_base_prompt` 的三级回落）。"""
    text, _fell_back = _base_prompt()
    return split_tool_guides(text)[1]


def build_system_prompt_ex(conn, stage: str, mode: str, *, user_text: str = "",
                          split_knowledge: bool = False, work=None):
    """拼一轮对话的 system 消息，连同公司知识层的装配结果（2026-09-26）。

    结构：基础提示词 + 硬规矩（无条件，程序里的护栏） + 规则库里挑中的对话规则 + 公司知识页。
    普通会话挑 global + 当前阶段；维护模式会话挑**全部阶段**（改规矩要看全册），
    并在末尾告诉模型它有维护权限。只有已确认的规则进来。
    原先另有一个只回 (提示词, 是否兜底) 的 `build_system_prompt` 包着它（「二元组签名不动，既有调用与
    用例都按它写着」）；`run_turn` 早就直接调本函数，那一层只剩用例在用，2026-10-04 删了。

    返回 (提示词, 是否用了内置兜底, Assembled | None)。规则与知识页接在硬规矩之后、维护模式那句之前
    （2026-09-30 起规则也从规则库挑——原先的 skill_entries 那一段并进来了，用户「把 ai 规则做进 RAG」）；
    `user_text` 是用户这一句——页上写的「命中词」（客户简称这类）在里面找，找到了才带那一页。
    知识层出任何错都不拦对话（返回 None），硬规矩一字不变。

    `split_knowledge=True`（run_turn 用，2026-10-06）：规则与知识页**不拼进**返回的提示词，由调用方
    另起一条 system 消息摆在用户这句话前面——它们随这句话的命中词变，留在第一条里会把后面整段
    （工具表、历史）的平台前缀缓存打断。提示词末尾的「## 工具组」几节一律不在这里（见 split_tool_guides）。

    `work`（2026-10-16 工作模式，`bll/ai/work_modes.py`）：这个对话照哪个工作模式答，不给就按 `mode` 现认。
    不是普通对话、维护模式的，把那个模式的指令接在最后（「## 工作模式：<key>」那一节或人写的指令）——
    同一个对话里不变，接在第一条里不打断前缀缓存；换了模式那一轮才变。
    """
    base, fell_back = _base_prompt()
    base, _guides, mode_texts = split_prompt(base)
    parts = [base, _HARD_RULES]
    knowledge = None
    try:
        from bll.knowledge.assemble import Context, assemble

        knowledge = assemble(Context(feature="chat", stage=stage, mode=mode,
                                     text_probe=user_text), conn=conn)
        if knowledge.text and not split_knowledge:
            parts.append("\n" + knowledge.text)
    except Exception as exc:  # noqa: BLE001 - 知识层出错不该拦住对话本身
        print(f"[knowledge] 对话这一轮没接上公司知识: {exc!r}", file=sys.stderr, flush=True)
        knowledge = None
    if mode == "maintenance":
        parts.append("\n【本会话是维护模式】你可以用 skill_list 看规则库里的全部规则，用 skill_confirm /"
                     " skill_update / skill_delete 管理它们（写操作仍要用户确认）。")
    from bll.ai import work_modes

    if work is None:
        work = work_modes.resolve(conn, mode)
    block = work_modes.prompt_block(work, mode_texts)
    if block:
        parts.append("\n\n" + block)
    return "".join(parts), fell_back, knowledge


def _require_maintenance_configured() -> None:
    """维护模式的底线：没配置维护口令就开不出来、也切不过去（不信任「界面验过了」，见 `create_session`）。"""
    from bll.auth.maintenance import is_configured

    if not is_configured():
        raise ValueError("还没有配置维护口令，暂时不能开维护模式对话。")


class ChatService:
    """无 UI 依赖的对话内核（bll 层；Qt 线程包装见 bll/ai/stream.py）。"""

    def __init__(self, db_path: str | None = None, cfg: dict | None = None,
                 should_stop=None, tool_names: dict | None = None) -> None:
        self._db_path = db_path
        self._cfg = cfg  # None = 每次调用现读 config/llm.yaml
        #: 工具的中文名（对话页工具条那一份 `ToolStrip._NAME_ZH`，由界面层交进来——bll 不许 import ui，铁律 9）。
        #: 只给「依据」表（`bll/ai/evidence_table.py`）的「说明」页用；没给就照工具码写
        self.tool_names = dict(tool_names or {})
        # 可选的中断查询函数（UI 的「停止」按钮接这里）：返回 True 即尽快收笔。
        # 只在分片之间与工具轮之间检查——不硬杀 HTTP 连接，避免留下半截状态。
        self._should_stop = should_stop
        #: 每个线程上正在跑的那一轮借的连接（`_turn_scope`）；界面线程上的会话管理永远看不到它
        self._local = threading.local()
        #: 工具组记忆（2026-10-06）：会话 id → {组 key: 最近一次用到它的是这个会话的第几轮}；
        #: 以及会话 id → 这个服务里已经跑了几轮。只在内存里——重启之后模型再打开一次就是了
        self._group_memory: dict[int, dict[str, int]] = {}
        self._turn_counter: dict[int, int] = {}
        self._group_lock = threading.Lock()
        #: 「我的记忆」第一轮冻下来的那一段：会话 id → (文字, {页 id: 标题})（2026-10-06）
        self._memory_frozen: dict[int, tuple[str, dict]] = {}
        #: 规则助手：会话 id → 这个会话里 skill_check 查过的草稿（`assistant.draft_key`）。只在内存里，跨轮留着
        self._checked_drafts: dict[int, set] = {}

    def _checked_for(self, session_id) -> set:
        """这个会话里查过的草稿那一份（`ChatService.__new__` 出来、没走 __init__ 的用例也拿得到）。"""
        table = self.__dict__.setdefault("_checked_drafts", {})
        return table.setdefault(int(session_id or 0), set())

    # ---- 任务（2026-11-08 agent 层，`bll/agent/tasks`） ----

    def _load_or_start_task(self, conn, session_id: int, work, user_text: str, title: str):
        """这个对话的任务：有就读出来；没有而这个工作模式要记任务（`tasks.tasked`）就建一件（目标 = 用户这句话）。
        读 / 建完把查过的草稿指纹灌回内存那一份、轮数加一存回去。读写出错一律回 None（任务没有不拦对话）。"""
        from bll.agent import tasks as agent_tasks

        try:
            task = agent_tasks.load(conn, session_id)
            if task is None and agent_tasks.tasked(getattr(work, "key", "")):
                from bll.knowledge.sources import current_owner_name
                from bll.rules import optimize

                state: dict = {}
                old = optimize.load(session_id)          # 老对话：本机 session_files 里那一份「优化转换规则」任务跟过来
                if old is not None:
                    state["optimize"] = old.to_dict()
                task = agent_tasks.make(session_id, work.key, title=title or getattr(work, "name", ""), goal=user_text,
                                        owner=current_owner_name(), state=state)
            if task is None:
                return None
            # 后台跑停在确认卡上的那一轮（2026-12-15，`park`）：人没点卡、接着说了一句——那张卡作废，同对话里卡摆着时人另说一句
            task.state.pop("parked", None)
            self._checked_for(session_id).update(task.checked())
            agent_tasks.record_turn(task, user_text)
            return agent_tasks.save(conn, task)
        except DbUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001 - 任务读不出 / 存不下只进 stderr
            agent_tasks.log_error(exc, "读写")
            return None

    def start_task(self, session_id: int, kind: str, *, title: str = "", goal: str = "", state: dict | None = None):
        """界面 / 网页版替人开一件任务（「开始优化」那一下）：现在就建、带着这一种活自己的状态（比如「优化转换规则」的
        改哪几类与临时信息），第一轮开轮时就读得到。返回那件任务；连不上库原样抛 DbUnavailable。"""
        from bll.agent import tasks as agent_tasks
        from bll.knowledge.sources import current_owner_name

        conn = self._connect()
        try:
            return agent_tasks.ensure(conn, session_id, kind, title=title, goal=goal, owner=current_owner_name(),
                                      state=state)
        finally:
            conn.close()

    # ---- 后台跑停在确认卡上（2026-12-15 助手自己跑，`bll/agent/autorun`） ----

    def park(self, state: TurnState) -> int:
        """没人看着的一轮停在确认卡上：整轮挂起存进这个对话的任务（`autorun` 那一种的 `state["parked"]`），人打开这个对话时
        照原样摆那张卡（`parked`），点了从挂起处接着跑（`resume`）。**后台一项都不做**。回卡上几项；存不下回 0
        （这一轮就停在这儿，卡上那几项没做）。永不抛。"""
        from bll.agent import tasks as agent_tasks

        if not state.awaiting or state.awaiting_kind != "confirm" or not state.queue:
            return 0
        try:
            items = [self._card_item(c, TOOLS[c.name], state) for c in state.queue
                     if c.call_id in set(state.card_ids) and c.name in TOOLS]
            if not items:
                return 0
            payload = {
                "messages": state.messages,
                "queue": [{"call_id": c.call_id, "name": c.name, "arguments": c.arguments} for c in state.queue],
                "tool_trace": state.tool_trace, "rounds": state.rounds, "mode": state.mode,
                "strong_reason": state.strong_reason, "user_turn_id": state.user_turn_id, "user_text": state.user_text,
                "context_files": state.context_files, "open_groups": state.open_groups, "used_groups": state.used_groups,
                "open_only_rounds": state.open_only_rounds, "card_ids": state.card_ids, "decisions": state.decisions,
                "asked": state.asked, "briefs": state.briefs, "shown": state.shown, "items": items,
            }
            if len(json.dumps(payload, ensure_ascii=False, default=str)) > PARK_MAX_CHARS:
                print(f"[autorun] 对话 {state.session_id} 挂起的那一轮太长，没存", file=sys.stderr, flush=True)
                return 0
            conn = self._connect()
            try:
                task = agent_tasks.load(conn, state.session_id)
                if task is None or task.kind != agent_tasks.AUTORUN:
                    return 0
                task.state["parked"] = json.loads(json.dumps(payload, ensure_ascii=False, default=str))
                agent_tasks.save(conn, task)
            finally:
                conn.close()
            return len(items)
        except Exception as exc:  # noqa: BLE001 - 存不下：这一轮停在这儿，卡上那几项没做
            agent_tasks.log_error(exc, "挂起")
            return 0

    def parked(self, session_id) -> tuple[TurnState | None, list[dict]]:
        """这个对话里后台跑停下等确认的那一轮（`park` 存的）：(接得回来的 TurnState, 卡上那几项)；没有回 (None, [])。
        接回来的这一轮有人看着了（`unattended` 关），这一句仍是程序写的（`auto_text` 开：`user_said` 照旧不认）。
        存着的那一份读不出当没有；连不上库原样抛 DbUnavailable。"""
        from bll.agent import tasks as agent_tasks

        try:
            sid = int(session_id)
        except (TypeError, ValueError):
            return None, []
        conn = self._connect()
        try:
            if not _mine(conn, sid):
                return None, []
            row = conn.execute("SELECT id, title, values_json FROM form_drafts WHERE form_key = ? AND order_id IS NULL",
                               (agent_tasks.form_key(sid),)).fetchone()
        finally:
            conn.close()
        task = agent_tasks.from_row(sid, row) if row is not None else None
        data = task.state.pop("parked", None) if task is not None and task.kind == agent_tasks.AUTORUN else None
        if not isinstance(data, dict):
            return None, []
        try:
            queue = [ToolCall(call_id=str(q["call_id"]), name=str(q["name"]), arguments=str(q.get("arguments") or ""))
                     for q in data.get("queue") or []]
            state = TurnState(
                session_id=sid, messages=[dict(m) for m in data["messages"]], queue=queue,
                tool_trace=[dict(t) for t in data.get("tool_trace") or []], rounds=int(data.get("rounds") or 0),
                db_path=self._db_path, awaiting=True, awaiting_kind="confirm", mode=str(data.get("mode") or "normal"),
                strong_reason=str(data.get("strong_reason") or ""), user_turn_id=int(data.get("user_turn_id") or 0),
                user_text=str(data.get("user_text") or ""), context_files=list(data.get("context_files") or []),
                open_groups=list(data.get("open_groups") or []), used_groups=list(data.get("used_groups") or []),
                open_only_rounds=int(data.get("open_only_rounds") or 0),
                card_ids=[str(x) for x in data.get("card_ids") or []],
                decisions={str(k): bool(v) for k, v in dict(data.get("decisions") or {}).items()},
                agent_task=task, asked=dict(data.get("asked") or {}), briefs=dict(data.get("briefs") or {}),
                shown=dict(data.get("shown") or {}), auto_text=True, parked_raw=str(row["values_json"] or ""))
        except (KeyError, TypeError, ValueError) as exc:
            agent_tasks.log_error(exc, "接回挂起的那一轮")
            return None, []
        items = [dict(x) for x in data.get("items") or [] if isinstance(x, dict)]
        if not state.queue or not state.card_ids or not items:
            return None, []
        return state, items

    def _claim_parked(self, state: TurnState) -> bool:
        """点了卡：先把存着的那一轮清掉再接着跑——库里那一份还是打开时读到的那一份才清得掉（另一台电脑先点了就清不掉，
        这一台不做）。清掉了回 True。连不上库原样抛 DbUnavailable。"""
        from bll import clock
        from bll.agent import tasks as agent_tasks

        task = state.agent_task
        if task is None:
            return False
        task.updated_at = clock.now_str()
        conn = self._connect()
        try:
            cur = conn.execute(
                "UPDATE form_drafts SET values_json = ?, updated_at = ? WHERE form_key = ? AND order_id IS NULL"
                " AND values_json = ?",
                (json.dumps(task.to_dict(), ensure_ascii=False), task.updated_at,
                 agent_tasks.form_key(state.session_id), state.parked_raw))
            won = bool(int(cur.rowcount or 0))
            conn.commit()
        finally:
            conn.close()
        if won:
            state.parked_raw = ""
        return won

    # ---- 订单助手的「一次问一题」（2026-12-12 用户第 3 条，`bll/order_assist/flow.py`） ----

    def order_flow_session(self, order_id) -> tuple[int | None, dict]:
        """这个人这一单的订单助手对话：(对话编号, 任务里记着的状态)；没有回 (None, {})。按任务的标题
        （`flow.task_title`）找，只认这个人自己的、还是订单助手模式的那个（新的在前）。连不上库原样抛 DbUnavailable。"""
        from bll.agent import tasks as agent_tasks
        from bll.ai import work_modes
        from bll.order_assist import flow

        try:
            oid = int(order_id)
        except (TypeError, ValueError):
            return None, {}
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT id, form_key, title, values_json FROM form_drafts WHERE form_key LIKE ? AND order_id IS NULL"
                " AND title = ? ORDER BY id DESC", (agent_tasks.FORM_PREFIX + "s%", flow.task_title(oid))).fetchall()
            for row in rows:
                try:
                    sid = int(str(row["form_key"])[len(agent_tasks.FORM_PREFIX) + 1:])
                except ValueError:
                    continue
                if not _mine(conn, sid):
                    continue
                srow = conn.execute("SELECT mode FROM chat_sessions WHERE id = ?", (sid,)).fetchone()
                if srow is None or str(srow["mode"] or "") != work_modes.ORDER_FLOW:
                    continue
                task = agent_tasks.from_row(sid, row)
                if task is not None and task.kind == agent_tasks.ORDER_FLOW and _flow_order_of(task) == oid:
                    return sid, dict(task.state)
            return None, {}
        finally:
            conn.close()

    def flow_state(self, session_id) -> tuple[int | None, dict]:
        """这个对话是哪一单的订单助手对话、任务里记着的状态；不是回 (None, {})。连不上库原样抛 DbUnavailable。"""
        from bll.agent import tasks as agent_tasks

        conn = self._connect()
        try:
            if not _mine(conn, session_id):
                return None, {}
            task = agent_tasks.load(conn, session_id)
        finally:
            conn.close()
        if task is None or task.kind != agent_tasks.ORDER_FLOW:
            return None, {}
        return _flow_order_of(task), dict(task.state)

    def save_flow_state(self, session_id, state: dict) -> None:
        """订单助手那一题跳过了 / 复制过追问 / 一项一项填：存进这个对话的任务（只这几格，订单不变）。"""
        from bll.agent import tasks as agent_tasks

        conn = self._connect()
        try:
            if not _mine(conn, session_id):
                return
            task = agent_tasks.load(conn, session_id)
            if task is None or task.kind != agent_tasks.ORDER_FLOW:
                return
            keep = task.state.get("order_id")
            task.state.update({k: v for k, v in dict(state or {}).items() if k in ("skipped", "done", "each")})
            task.state["order_id"] = keep
            agent_tasks.save(conn, task)
        finally:
            conn.close()

    def record_flow_line(self, session_id, line: str) -> str:
        """人在订单助手卡上点了一下：记一行「订单助手：…」进这个对话（role = user，模型看得见；**不问模型**）。
        上一条也是这样一行、后面还没有回答时并进它（连着点了几下记成同一条）。回空串 = 记上了，否则是为什么没记（结果）。"""
        from bll.order_assist import flow

        text = " ".join(str(line or "").split())
        if not text:
            return "没有要记的。"
        content = flow.LINE_HEAD + text
        conn = self._connect()
        try:
            if not _mine(conn, session_id):
                return NOT_YOURS
            row = conn.execute("SELECT id, role, content FROM chat_turns WHERE session_id = ? ORDER BY id DESC LIMIT 1",
                               (int(session_id),)).fetchone()
            if row is not None and row["role"] == "user" and flow.is_flow_line(row["content"]):
                conn.execute("UPDATE chat_turns SET content = ? WHERE id = ?",
                             (str(row["content"]) + "\n" + content, int(row["id"])))
                conn.execute("UPDATE chat_sessions SET updated_at = datetime('now', '+8 hours') WHERE id = ?",
                             (int(session_id),))
            else:
                _write_turn(conn, int(session_id), "user", content, "[]")
            conn.commit()
        except Exception:
            try:
                conn.rollback()
            except Exception:  # noqa: BLE001
                pass
            raise
        finally:
            conn.close()
        return ""

    def _task_record(self, state, name: str, result: str, ok: bool) -> None:
        """一次工具调用之后记账：对上哪一步、做成没有；`skill_check` 之后把查过的草稿指纹一起存。存不下只进 stderr。"""
        task = getattr(state, "agent_task", None)
        if task is None or name == "open_tools":
            return
        from bll.agent import tasks as agent_tasks

        try:
            agent_tasks.record_tool(task, name, result, ok=ok)
            if name == "skill_check":
                agent_tasks.record_checked(task, self._checked_for(state.session_id))
            self._task_save(task)
        except Exception as exc:  # noqa: BLE001
            agent_tasks.log_error(exc, "记账")

    def _task_save(self, task) -> None:
        """在这一轮那条连接上存任务（没在一轮里就现开现关）。订单助手那一种存之前照库里那一份换上跳过 / 做过 / 一项一项填
        那几格（`_keep_flow_marks`）。"""
        from bll.agent import tasks as agent_tasks

        turn = self._turn()
        if turn is not None:
            conn = turn.get()
            _keep_flow_marks(conn, task)
            agent_tasks.save(conn, task)
            turn.settle()
            return
        conn = self._connect()
        try:
            _keep_flow_marks(conn, task)
            agent_tasks.save(conn, task)
        finally:
            conn.close()

    def _with_task_defaults(self, call, state) -> None:
        """「优化转换规则」对话：模型交来的参数按任务补缺省（新规则的「用在哪」、试转转成哪种单据），
        就地改 `call.arguments`——确认卡、工具条、查没查过（`_unchecked_rule`）看的都是补过之后的那一份。"""
        task = getattr(state, "rule_task", None)
        if task is None:
            return
        from bll.rules import optimize

        args = _parse_args(call.arguments)
        filled = optimize.fill_defaults(task, call.name, args)
        if filled != args:
            call.arguments = json.dumps(filled, ensure_ascii=False)

    def _out_of_task(self, call, state) -> str:
        """「优化转换规则」对话：碰到这几类以外的规则就拦，回一句给模型的话（拦在弹卡之前，执行之前再拦一次）。
        判据只在 `bll/rules/optimize.deny`；读不出库当放行（工具自己会说读不出）。"""
        task = getattr(state, "rule_task", None)
        if task is None:
            return ""
        from bll.rules import optimize

        try:
            with self._borrow() as conn:
                return optimize.deny(conn, task, call.name, _parse_args(call.arguments))
        except Exception as exc:  # noqa: BLE001
            print(f"[tool] {call.name} 查优化范围出错: {exc!r}", file=sys.stderr, flush=True)
            return ""

    def _unchecked_rule(self, call, state) -> str:
        """交规则（skill_propose）之前没用 skill_check 查过同一份草稿：回一句**只给模型的**话，拦在弹确认卡之前
        （给人看的那一句在 `_held` 里，只说没查过、没有交）。
        2026-10-10 真 qwen 实测：「不得改写」那一场 3 次里 2 次没查就交了，交上去的那一版把用户没说过的范围写了进去。"""
        if call.name != "skill_propose":
            return ""
        from bll.rules import assistant

        if assistant.draft_key(_parse_args(call.arguments)) in self._checked_for(state.session_id):
            return ""
        return ("这一份还没用 skill_check 查过（标题、正文、用在哪、程序参数、改的是哪一条要和要交的一模一样，"
                "改过一个字就要再查）：先用同样的参数查一遍，把和它矛盾、重复、与护栏相反的照实告诉用户，"
                "他定了再交。")

    def _gate(self, call, spec, state) -> tuple[str, str]:
        """权限与「优化转换规则」的范围这两道闸（弹卡之前拦一次，执行之前再拦一次）：没被拦回 ("", "")，
        被拦回 (给人看的那一句, 回给模型的那一份)。给人看的只说原因、工具写中文名；回给模型的后面多半句只给它的路。"""
        shown, advice = _denial(spec, state)
        if shown:
            return shown, shown + advice
        told = self._out_of_task(call, state)
        if told:
            from bll.rules import optimize

            return optimize.shown_part(told), told
        return "", ""

    def _held(self, call, spec, state) -> tuple[str, str]:
        """这一次调用被拦没有（拦在弹确认卡之前）：没被拦回 ("", "")，被拦回 (给人看的那一句, 回给模型的那一份)。

        四道按先后：权限、「优化转换规则」的范围（`_gate`）、交规则前查没查过（`_unchecked_rule`）、此刻做不做得了
        （`_precheck`，它那一句本来就是说给人的原因，两份一样）。2026-12-06 拆成两份：工具条的结果与存档只用给人看的
        那一句（铁律 12：只说原因、不带下一步、不出现英文工具名），怎么再调一次、改走哪个工具只回给模型。"""
        shown, told = self._gate(call, spec, state)
        if shown:
            return shown, told
        told = self._unchecked_rule(call, state)
        if told:
            return "这一条规矩还没查过和别的规矩有没有矛盾、重复，没有交。", told
        told = self._precheck(spec, call)
        return told, told

    def _not_done(self, call, state, on_event, shown: str, told: str, *, cancelled: bool = False) -> str:
        """一次工具调用没做成：`shown` 上屏（工具条的结果）并记进 `state.shown`（存档用它），交回 `told`（给模型的那一份）。"""
        if state is not None:
            state.shown[call.call_id] = shown
        if on_event is not None:
            payload = {"name": call.name, "result": shown}
            if cancelled:
                payload["cancelled"] = True
            on_event("tool_result", payload)
        return told

    def _stopped(self) -> bool:
        return bool(self._should_stop and self._should_stop())

    def _connect(self) -> sqlite3.Connection:
        return db.connect(self._db_path)

    # ---- 一轮一条连接（见文件头） ----

    def _turn(self) -> _TurnDb | None:
        """当前线程上正在跑的那一轮的连接；不在一轮里（界面线程上的会话管理）返回 None。"""
        local = self.__dict__.get("_local")      # 用例里有 `ChatService.__new__` 出来、没走 __init__ 的
        return getattr(local, "turn", None) if local is not None else None

    @contextmanager
    def _turn_scope(self):
        """包住一次 run_turn / resume：这期间 `_borrow` 都拿同一条连接，出来就关。"""
        local = self.__dict__.setdefault("_local", threading.local())
        if getattr(local, "turn", None) is not None:     # 嵌套（不该有）：沿用外层那一条
            yield local.turn
            return
        turn = _TurnDb(self._connect)
        local.turn = turn
        try:
            yield turn
        finally:
            local.turn = None
            turn.drop()

    @contextmanager
    def _borrow(self):
        """借一条连接用一段：在一轮里就是这一轮那条（用完回滚、不关），不在就现开现关。"""
        turn = self._turn()
        if turn is None:
            conn = self._connect()
            try:
                yield conn
            finally:
                conn.close()
            return
        conn = turn.get()
        try:
            yield conn
        finally:
            turn.settle()

    def _precheck(self, spec, call) -> str:
        """`ToolSpec.precheck`（2026-10-14）：写操作弹卡之前问一句「此刻做得了吗」，做不了回原因（拦在卡片之前）。
        只读工具不问；检查自己出错当放行（handler 那一步还会再判一次）。"""
        fn = getattr(spec, "precheck", None)
        if fn is None or getattr(spec, "readonly", True):
            return ""
        args = _parse_args(call.arguments)
        try:
            if getattr(spec, "needs_db", True):
                with self._borrow() as conn:
                    return str(fn(conn, args) or "")
            return str(fn(None, args) or "")
        except Exception as exc:  # noqa: BLE001
            print(f"[tool] {spec.name} 弹卡前检查出错: {exc!r}", file=sys.stderr, flush=True)
            return ""

    def _preview_lines(self, spec, args: dict) -> list[str]:
        """**过渡件**：还没写 `brief` 的写工具老的确认卡几行（`ToolSpec.preview`）。只剩 `normalize_add` 一个还走这条路
        （它的登记行夹着术语库那批没提交的改动，这一次没迁）——等术语库那批落库后迁成 brief 再删，连同
        `ToolSpec.preview` 与 `tool_brief.from_card_lines`。查不到、出错都回空表：卡照常弹，那一句退成照参数逐项摆。"""
        fn = getattr(spec, "preview", None)
        if fn is None:
            return []
        try:
            if getattr(spec, "needs_db", True):
                with self._borrow() as conn:
                    lines = fn(conn, args)
            else:
                lines = fn(None, args)
        except Exception as exc:  # noqa: BLE001 - 只是少一句话，连不上库、出错都不拦确认
            print(f"[tool] {spec.name} 预览出错: {exc!r}", file=sys.stderr, flush=True)
            return []
        return [str(ln) for ln in (lines or []) if str(ln).strip()]

    def _tool_ctx(self, state: TurnState | None):
        """执行一次工具时的会话上下文（`bll/ai/tools.ToolContext`）：`needs_ctx` 的 handler 的第三参，也是 `ToolSpec.brief` 的第三参。"""
        from bll.ai.tools import ToolContext

        return ToolContext(
            session_id=state.session_id if state else 0,
            mode=state.mode if state else "normal",
            source_ref=(f"session:{state.session_id}/turn:{state.user_turn_id}" if state else ""),
            should_stop=self._should_stop,
            context_files=list(getattr(state, "context_files", []) or []),
            checked=self._checked_for(state.session_id if state else 0),
            rule_task=getattr(state, "rule_task", None),
            env=dict(getattr(state, "env", None) or {}))

    def _brief(self, call: ToolCall, spec, state: TurnState | None) -> dict:
        """这一次写操作「要做的事」那一句与逐项几行（`bll/ai/tool_brief.payload` 交的字典：title / said / rows / lines / unit）。

        2026-12-06 用户：确认卡上「每次都不用自然语言告诉用户执行的指令和代码是什么意思」。工具写了 `ToolSpec.brief` 就调它；
        没写的（过渡件，只剩 `normalize_add`）从老的 `preview` 那几行读（`_preview_lines`）；都出不来就照参数逐项摆。
        **一次调用只算一遍**，记在 `state.briefs`：卡片、工具条、存档取同一份（执行之后对象可能已经变了）。
        **永不抛**：工具的 `brief` 抛了、库连不上，都落进通用渲染——说不出这一句不许拦住弹卡与执行。"""
        from bll.ai import tool_brief

        if state is not None and call.call_id in state.briefs:
            return state.briefs[call.call_id]
        args = _parse_args(call.arguments)
        fn = getattr(spec, "brief", None)
        from_lines = None
        if fn is None:
            try:
                from_lines = tool_brief.from_card_lines(self._preview_lines(spec, args))
            except Exception as exc:  # noqa: BLE001 - 只是少一句话
                print(f"[tool] {call.name} 老的确认卡几行没读成: {exc!r}", file=sys.stderr, flush=True)

        def build(conn) -> dict:
            brief = from_lines
            if fn is not None:
                try:
                    brief = fn(conn, args, self._tool_ctx(state))
                except Exception as exc:  # noqa: BLE001 - 这一句出不来就照参数逐项摆，卡照常弹
                    print(f"[tool] {call.name} 的那一句出错: {exc!r}", file=sys.stderr, flush=True)
                    brief = None
            return tool_brief.payload(brief, call.name, args, conn)

        try:
            if getattr(spec, "needs_db", True):
                with self._borrow() as conn:
                    got = build(conn)
            else:
                got = build(None)
        except Exception as exc:  # noqa: BLE001 - 连不上库：不点名、照参数摆
            print(f"[tool] {call.name} 算那一句时连不上库: {exc!r}", file=sys.stderr, flush=True)
            got = tool_brief.payload(from_lines, call.name, args, None)
        if state is not None:
            state.briefs[call.call_id] = got
        return got

    # ---- 会话管理 ----

    def create_session(self, title: str = "", mode: str = "normal") -> int:
        """建会话。`mode="maintenance"` 是高权限会话（用户反馈第 13 条）。

        **服务层自己再验一次口令已配置**——不信任「UI 校验过了」：没配置口令时
        维护模式必须开不出来，不管哪条路调进来（绝不默认放行）。
        口令本身的校验在 UI 层做（人机交互），这里守的是「未配置」这条底线。
        2026-10-16 起 `mode` 也可以是别的工作模式（`bll/ai/work_modes.py`）；认不得的一律当普通对话。
        """
        from bll.ai import work_modes

        mode = work_modes.normalize_key(mode)
        if mode == "maintenance":
            _require_maintenance_configured()
        from bll.ai import chat_owner

        conn = self._connect()
        try:
            cur = conn.execute(
                "INSERT INTO chat_sessions(title, mode) VALUES(?,?)",
                (title or "新对话", mode))
            sid = int(cur.lastrowid)
            # 记在建它的那个人名下（2026-12-08，`chat_owner`）：与建对话同一个事务，记不下来对话也不建
            chat_owner.claim(conn, sid)
            conn.commit()
        except Exception:
            try:
                conn.rollback()
            except Exception:  # noqa: BLE001
                pass
            raise
        finally:
            conn.close()
        return sid

    def set_session_mode(self, session_id: int, mode: str) -> str:
        """「模式切换」：这个对话从下一句起照哪个工作模式答（2026-10-16）。回写进去的那个键。

        维护模式同 `create_session` 那道底线：没配置口令就开不出来（口令本身在界面上验）。
        不动 `updated_at`——换个模式不算这个对话有了新内容，列表里不该因此排到最前。"""
        from bll.ai import work_modes

        mode = work_modes.normalize_key(mode)
        if mode == "maintenance":
            _require_maintenance_configured()
        conn = self._connect()
        try:
            if not _mine(conn, session_id):
                raise ValueError(NOT_YOURS)
            conn.execute("UPDATE chat_sessions SET mode = ? WHERE id = ?", (mode, int(session_id)))
            conn.commit()
        finally:
            conn.close()
        return mode

    def work_modes(self) -> tuple[list, str]:
        """「模式切换」里摆的：随程序发的三个 + 这个人看得见的人建模式。回 (模式, 人建的读不出来时那一句)。"""
        from bll.ai import work_modes

        conn = self._connect()
        try:
            return work_modes.available(conn)
        finally:
            conn.close()

    def save_work_mode(self, **draft) -> tuple[bool, str, object]:
        """建 / 改一个人建的工作模式（参数同 `work_modes.save`）。"""
        from bll.ai import work_modes

        conn = self._connect()
        try:
            return work_modes.save(conn, **draft)
        finally:
            conn.close()

    def delete_work_mode(self, key) -> str:
        from bll.ai import work_modes

        conn = self._connect()
        try:
            return work_modes.delete(conn, key)
        finally:
            conn.close()

    def session_mode(self, session_id: int) -> str:
        conn = self._connect()
        try:
            row = conn.execute("SELECT mode FROM chat_sessions WHERE id = ?",
                               (session_id,)).fetchone() if _mine(conn, session_id) else None
            return str(row["mode"] or "normal") if row else "normal"
        finally:
            conn.close()

    def rename_session(self, session_id: int, title: str) -> None:
        conn = self._connect()
        try:
            if not _mine(conn, session_id):
                return                    # 不是这个人的对话：不改（调用方只接 OSError，起名不许拦住发送）
            conn.execute("UPDATE chat_sessions SET title = ? WHERE id = ?",
                         (title.strip()[:40] or "新对话", session_id))
            conn.commit()
        finally:
            conn.close()

    def delete_session(self, session_id: int) -> str:
        """删一个会话，连它的全部对话轮次一起（用户反馈第 2 条）。返回中文人话。

        **必须同事务删两张表**：`chat_turns.session_id` 上既没有外键也没有
        ON DELETE CASCADE（见 `bll/store/db.py`，全库都是靠列名约定连的），
        只删 `chat_sessions` 会留下一堆永远读不到的孤儿轮次，越攒越多。
        """
        conn = self._connect()
        try:
            return delete_session_rows(conn, session_id)
        finally:
            conn.close()

    def load_history(self, session_id: int) -> list[dict]:
        """一个会话的全部轮次，**带 tool_calls_json**——对话页按它把工具条重新摆出来。"""
        conn = self._connect()
        try:
            return _history(conn, session_id) if _mine(conn, session_id) else []
        finally:
            conn.close()

    def count_turns(self, session_id: int) -> int:
        """一个会话有几条记录（删对话前那扇确认窗要摆这个数；不必把整段记录拉回来）。"""
        conn = self._connect()
        try:
            if not _mine(conn, session_id):
                return 0
            row = conn.execute("SELECT COUNT(*) FROM chat_turns WHERE session_id = ?",
                               (session_id,)).fetchone()
            return int(row[0]) if row else 0
        finally:
            conn.close()

    def sessions_with_history(self, select_id: int | None = None, *,
                              with_history: bool = True) -> dict:
        """进对话页、重列会话时用：会话列表 + 要打开的那个会话的记录，一条连接读完（2026-10-04，F10-13）。

        原先列会话、读记录、（空会话时）再查一次模式各连一次库，第一次进对话页要连 2~3 次。
        返回 {sessions, target, history, mode, history_error}：`target` = `select_id`，没给就是最新的那个，
        一个会话都没有时为 None。**连不上库照旧抛**（调用方当「列不出会话」说）；连上了而记录那一句读不出来
        **不抛**，中文原因放在 `history_error`——列表已经出来了，记录读不出要单独说一句，不许让人以为是空会话。
        `with_history=False`：只要列表（正在回答时重列会话用不上那份记录，别在界面线程上白读一整段长会话）。
        另带 `modes` / `modes_why`（2026-10-16）：「模式切换」里摆的工作模式，同一条连接读（`work_modes.available`）
        ——列表上「总结规则 · …」这种前缀要模式的名字，弹菜单之前也不再连库。
        """
        from bll.ai import work_modes

        conn = self._connect()
        try:
            sessions = _sessions(conn)
            # 只认我自己的对话（2026-12-08）：点名的那个不是我的（换了人登录、别人的编号）就当没点名
            if select_id is not None and not any(s["id"] == select_id for s in sessions):
                select_id = None
            target = select_id if select_id is not None else (sessions[0]["id"] if sessions else None)
            modes, modes_why = work_modes.available(conn)
            out = {"sessions": sessions, "target": target, "history": [], "mode": "normal",
                   "history_error": "", "modes": modes, "modes_why": modes_why}
            if target is None or not with_history:
                return out
            mode = next((str(s.get("mode") or "normal") for s in sessions if s["id"] == target), None)
            try:
                out["history"] = _history(conn, target)
                if mode is None:
                    row = conn.execute("SELECT mode FROM chat_sessions WHERE id = ?",
                                       (target,)).fetchone()
                    mode = str(row["mode"] or "normal") if row else "normal"
            except Exception as exc:  # noqa: BLE001 - 记录读不出单独报，列表照常给
                print(f"[chat] 读对话记录出错: {exc!r}", file=sys.stderr, flush=True)
                out["history_error"] = str(exc) if isinstance(exc, OSError) else "读数据库时出错了。"
            out["mode"] = mode or "normal"
            return out
        finally:
            conn.close()

    # ---- 一轮对话 ----

    def run_turn(self, session_id: int, user_text: str, on_event, *,
                 context_files: list | None = None, env: dict | None = None,
                 unattended: bool = False) -> TurnState | None:
        """执行一轮。需要确认时返回挂起的 TurnState（UI 拿它调 resume）；否则返回 None。

        `context_files`：这个会话里用户刚放进对话的文件（新的在前，[{file_id, name}]），
        对话页从拖进来的卡片上收的。**只挂在本轮**：写成一条 system 提示摆在用户这句话前面、
        并交给工具当缺省——不进 chat_turns（历史里那几份文件是「当时的」，下一轮用户再放
        别的文件时不该还指着旧的）。
        `env`：壳层拼的环境快照（`bll/agent/env`，2026-11-08：人在哪一页、当前单、审单详情、整理框里的文件），
        同样只挂在本轮、写成一条 system 摆在用户这句话前面；没交就一个字不多发。
        `unattended`（2026-12-15 助手自己跑，`bll/agent/autorun.run_once`）：没人看着的一轮——`user_text` 是程序写的
        （`user_said` 一律不认），界面动作、启用卡、选项卡、看屏幕不做；要确认的写操作照常挂起，由调用方 `park` 存起来。
        """
        from bll.auth import limits

        if limits.is_outsourcer():
            # 外协人员没有明言AI（2026-11-02 用户：「也只能使用这一个功能」）：界面上不摆，硬走到只说一句、不调模型
            on_event("error", limits.NO_AI_SAID + "。")
            return None
        with self._turn_scope():
            return self._run_turn(session_id, user_text, on_event, context_files, env, unattended=unattended)

    def _run_turn(self, session_id: int, user_text: str, on_event,
                  context_files: list | None, env: dict | None = None, *,
                  unattended: bool = False) -> TurnState | None:
        try:
            # 历史（只要喂给模型的那几十条的 role 与 content）、会话模式、当前阶段、规则与知识页：
            # 这一轮的那条连接一次读完，读完回滚（见文件头「一轮一条连接」）
            with self._borrow() as conn:
                # 只往我自己的对话里答（2026-12-08，`chat_owner`）：换了人登录、别人的编号，一个字都不发给模型
                if not _mine(conn, session_id):
                    on_event("error", NOT_YOURS)
                    return None
                # 这家厂的公司库里有哪几类数据（2026-12-12，`bll/ai/company_data`）：联动调价台账、订单包规则，有才摆那几个工具。
                # 记下的过期了才查（一类一条 SELECT），这一轮的工具表就照它摆；查不成照上一次记下的算，永不抛
                company_data.refresh(conn)
                history = _model_history(conn, session_id)
                row = conn.execute("SELECT mode, title FROM chat_sessions WHERE id = ?",
                                   (session_id,)).fetchone()
                mode = str(row["mode"] or "normal") if row else "normal"
                title = str(row["title"] or "") if row else ""
                stage = _current_stage_key(conn)
                # 这个对话的工作模式（2026-10-16，`bll/ai/work_modes.py`）：指令进第一条 system、
                # 一开始就开着的组、要不要全程用强模型，三样都从它来
                from bll.ai import work_modes

                work = work_modes.resolve(conn, mode)
                prompt, fell_back, knowledge = build_system_prompt_ex(
                    conn, stage, mode, user_text=user_text, split_knowledge=True, work=work)
                frozen, delta = self._memory_blocks(conn, session_id)
                # 这个对话的任务（2026-11-08 agent 层，`bll/agent/tasks`）：有就读、工作模式要记任务的没有就建；
                # 查过的草稿指纹灌回内存那一份，「交的是不是查过的那一份」那道闸从此跨重启成立
                agent_task = self._load_or_start_task(conn, session_id, work, user_text, title)
                # 他自己建的助手（2026-12-15）：一行一个「名字（键）：什么时候用」，模型照它提议启用。只在电脑版
                # （启用卡只在电脑版，`assistant_offer` 的 `needs_data="desktop"`）；没人看着的一轮不摆（摆不了卡）
                from bll import context as web_context

                offers = "" if unattended or web_context.current() is not None else work_modes.offer_note(conn)
        except DbUnavailable as exc:
            # 连不上公司数据库：它自带的就是中文人话（主机名、下一步怎么办），
            # **原样交给界面**。别让它掉进 stream.py 的兜底 except 变成
            # 「对话处理出错了，请重试」——那句话把「云库连不上」这个真原因盖掉了，
            # 正是 2026-09-11「AI 看不到云数据库」查起来绕远路的一半原因。
            on_event("error", str(exc))
            return None
        if fell_back:
            # 两份提示词文件都丢了：**显式告知**，不许静默用极简串装没事
            # （2026-09-28 铁律 12：只说出了什么事，「请检查安装目录」删；2026-10-15 用户「不要出现任何关于ai的
            # 工作状况的提醒文字」：后半句「本轮用的是内置的极简提示词——AI 的回答质量会明显变差」也删，只说文件找不到）
            on_event("notice", "找不到提示词文件 prompt_chat.md。")
        if knowledge is not None:
            # 公司知识层的记账（2026-09-26）：带了哪几页进 stderr 与回执。原先**裁了页**还在对话里打一行提示
            # （`knowledge.note`），2026-10-15 用户「不要出现任何关于ai的工作状况的提醒文字」，那一行删了，
            # 只进 stderr 与回执
            if knowledge.included or knowledge.omitted or knowledge.rules:
                print(f"[knowledge] 对话带了 {len(knowledge.rules)} 条规则"
                      f"（{knowledge.rules_chars} 字）、{len(knowledge.included)} 页公司知识"
                      f"（{knowledge.chars} 字）：{knowledge.included}"
                      + (f"；略去 {knowledge.omitted}" if knowledge.omitted else ""),
                      file=sys.stderr, flush=True)
            if knowledge.omitted and knowledge.note:
                print(f"[knowledge] {knowledge.note}", file=sys.stderr, flush=True)
            try:
                from bll.knowledge.knowledge_log import record as record_knowledge

                record_knowledge(feature="chat", included=knowledge.included,
                                 omitted=knowledge.omitted, chars=knowledge.chars,
                                 budget=knowledge.budget, rules=knowledge.rules,
                                 note=knowledge.note, probe_hits=knowledge.probe_hits)
            except Exception:  # noqa: BLE001 - 记账绝不能拦住对话
                pass

        # 「我的记忆」接在第一条 system 末尾：这个对话第一轮算好就不变（整段对话前缀不动，缓存接得上）；
        # 对话中途新记 / 删掉的摆在用户这句话前面（2026-10-06）
        messages: list[dict] = [{"role": "system",
                                 "content": prompt + ("\n\n" + frozen if frozen else "")}]
        # 订单助手卡上点过的那几下（2026-12-12，「订单助手：…」那几行，role = user）：紧跟着人打的那一句的并进那一句，
        # 最后还没人打字的并进这一句——交给模型的永远是一问一答，不出现两条 user 挨着（`fold_flow_lines`）
        history, flow_lead = fold_flow_lines(history)
        for turn in history:
            messages.append({"role": turn["role"], "content": turn["content"]})
        # 随这一句变的东西一律摆在历史之后、用户这句话之前（2026-10-06）：前面那段
        # （提示词 + 工具表 + 历史）一轮轮只往后长，平台的前缀缓存才接得上
        messages.append({"role": "system", "content": now_note()})
        if offers:
            messages.append({"role": "system", "content": offers})
        if knowledge is not None and knowledge.text:
            messages.append({"role": "system", "content": knowledge.text})
        # 订单助手卡正摆着（2026-12-09，环境快照里有 `order_assist`）：「订单与出单」那一组这一轮就开着——他说「照推荐来」
        # 就要用 inbox_answer。按界面状态开、不按关键词（2026-10-06「程序不按关键词预选」管的是猜他要干什么）
        open_groups = self._groups_to_carry(session_id, mode, tuple(work.groups) + _assist_groups(env))
        carried = _guides_note(open_groups)
        if carried:
            messages.append({"role": "system", "content": carried})
        if delta:
            messages.append({"role": "system", "content": delta})
        files = [dict(f) for f in (context_files or []) if isinstance(f, dict) and f.get("file_id")]
        if files:
            # 刚放进来的那几份**摆在用户这句话前面**，模型一眼看得到；不存历史（见 docstring）
            messages.append({"role": "system", "content": context_files_note(files)})
        env_text = _env_note(env)
        if env_text:
            # 环境快照（2026-11-08 agent 层，`bll/agent/env`）：人在哪一页、当前单、审单详情、整理框里的文件。
            # 程序照界面状态写的，随这一句变，所以摆在历史之后、不存历史
            messages.append({"role": "system", "content": env_text})
        if agent_task is not None:
            # 任务到哪儿了（2026-11-08，`bll/agent/tasks.note`）：哪几步做了、结果是什么、哪几步还没；断线重开接着跑
            from bll.agent import tasks as agent_tasks

            task_text = agent_tasks.note(agent_task)
            if task_text:                       # 订单助手那一种没跳过的题时是空的（2026-12-12），一个字不多发
                messages.append({"role": "system", "content": task_text})
        rule_task = _rule_task_of(agent_task) or _load_rule_task(session_id, mode)
        if rule_task is not None:
            # 「优化转换规则」（2026-11-01）：哪份是人工做的、只许改哪几类，每一轮都摆（不存历史）
            from bll.rules import optimize

            messages.append({"role": "system", "content": optimize.note(rule_task, files)})
        reference = _reference_note(user_text)
        if reference:
            # 按这句话从参考资料（国标、作业指导书）里检索出的几段，带出处（2026-09-30 第二期）。
            # 不存历史：下一轮按下一句话重新找
            messages.append({"role": "system", "content": reference})
        messages.append({"role": "user", "content": (flow_lead + "\n\n" + user_text) if flow_lead else user_text})

        user_turn_id = self._save_turn(session_id, "user", user_text)
        state = TurnState(session_id=session_id, messages=messages,
                          db_path=self._db_path, mode=mode,
                          user_turn_id=user_turn_id, user_text=user_text,
                          context_files=files, open_groups=list(open_groups),
                          strong_reason=work_modes.strong_reason(work), rule_task=rule_task,
                          agent_task=agent_task, env=_turn_env(env),
                          unattended=bool(unattended), auto_text=bool(unattended))
        return self._loop(state, on_event)

    # ---- 工具组（2026-10-06 按需分组） ----

    def _groups_to_carry(self, session_id: int, mode: str, extra=()) -> list[str]:
        """这一轮开轮就开着的组：这个对话最近几轮用过的（模型自己打开过的），外加维护模式那一组、
        这个对话的工作模式一开始就开着的那几组（`extra`，2026-10-16 `bll/ai/work_modes.py`；不认得的组名不开）。

        「最近几轮」= `ai_routing.yaml` 的 `tool_groups.carry_turns`（缺省 30，等于整段对话）。追问「那里面 BL-503 几片」
        时上一轮刚开的「文件」组还在，不用再绕一次 open_tools。顺带把这个会话的轮数往前数一。"""
        from bll.ai import tools as tools_mod

        carry = _carry_turns()
        self._ensure_group_state()
        with self._group_lock:
            n = self._turn_counter.get(session_id, 0) + 1
            self._turn_counter[session_id] = n
            memory = self._group_memory.get(session_id, {})
            keep = {g for g, last in memory.items() if n - last <= carry}
        if mode == "maintenance":
            keep.update(tools_mod.MAINTENANCE_GROUPS)
        keep.update(str(g) for g in (extra or ()))
        # 岗位用不了的组不开（2026-11-02 按岗位管功能）：前几轮开过的也不带——换了人、换了岗位就收
        return [g for g in tools_mod.allowed_groups() if g in keep]

    def _memory_blocks(self, conn, session_id: int) -> tuple[str, str]:
        """这个人的「我的记忆」：(冻在第一条 system 里的那段, 这一轮要另说的增删)。永不抛。

        第一轮算一次、按会话记住（只在内存里；重启之后第一轮重算，那一轮前缀本来就是新的）。之后每轮重读一遍：
        新记下的、删掉的摆成一条 system 提示放在用户这句话前面——不改第一条，前缀缓存不断（同工具组那条实测）。"""
        try:
            from bll.knowledge import memory

            owner = memory.who()
            if not owner:
                return "", ""
            pages, _why = memory.load_mine(conn)
            picked = memory.select(pages, owner=owner, feature="chat")
        except Exception as exc:  # noqa: BLE001 - 记忆取不到不该拦住对话
            print(f"[memory] 对话这一轮没接上我的记忆: {exc!r}", file=sys.stderr, flush=True)
            return "", ""
        self._ensure_group_state()
        with self._group_lock:
            first = self._memory_frozen.get(session_id)
            if first is None:
                first = (memory.render(picked.prefs, memory.CHAT_HEAD),
                         {p.id: p.title for p in picked.prefs})
                self._memory_frozen[session_id] = first
        text, frozen_titles = first
        now = {p.id for p in picked.prefs}
        added = [p for p in picked.prefs if p.id not in frozen_titles]
        gone = [t for i, t in frozen_titles.items() if i not in now]
        lines = []
        if added:
            lines.append(memory.render(added, "新记下的："))
        if gone:
            lines.append("已删掉、不再算数的：" + "、".join(f"「{t}」" for t in gone))
        return text, (memory.DELTA_HEAD + "\n" + "\n".join(lines)) if lines else ""

    def _ensure_group_state(self) -> None:
        """组记忆的三格在 __init__ 里建；绕过 __init__ 造出来的服务（用例里有）在这里补上。"""
        if not hasattr(self, "_group_lock"):
            self._group_memory = {}
            self._turn_counter = {}
            self._group_lock = threading.Lock()
        if not hasattr(self, "_memory_frozen"):
            self._memory_frozen = {}

    def _remember_groups(self, state: TurnState) -> None:
        if not state.used_groups:
            return
        self._ensure_group_state()
        with self._group_lock:
            n = self._turn_counter.get(state.session_id, 0)
            memory = self._group_memory.setdefault(state.session_id, {})
            for g in state.used_groups:
                memory[g] = n

    def _open_groups(self, state: TurnState, keys) -> tuple[list[str], list[str], list[str], list[str]]:
        """把这几组打开。回 (新打开的, 本来就开着的, 不认得的, 岗位用不了的)。打开的与用到的都记在 state 上。
        岗位用不了的组（2026-11-02，`features.group_allowed`）不开、不记——那一页在界面上根本不摆，AI 也不替他干那一页的活。"""
        from bll.ai import tools as tools_mod
        from bll.auth import features

        opened, already, unknown, denied = [], [], [], []
        for key in keys:
            key = str(key or "").strip()
            if key not in tools_mod.TOOL_GROUPS:
                unknown.append(key)
                continue
            if not features.group_allowed(key):
                denied.append(key)
                continue
            if key in state.open_groups:
                already.append(key)
            else:
                state.open_groups.append(key)
                opened.append(key)
            if key not in state.used_groups:
                state.used_groups.append(key)
        return opened, already, unknown, denied

    def _open_tools_result(self, state: TurnState, call: ToolCall) -> str:
        """模型调 open_tools：打开那几组，回「打开了哪几组、组里有哪些工具、怎么用」。"""
        from bll.ai import tools as tools_mod

        args = _parse_args(call.arguments)
        keys = args.get("groups")
        if isinstance(keys, str):
            keys = [keys]
        if not isinstance(keys, list) or not keys:
            return "没说要打开哪一组。可打开的组：" + "、".join(
                f"{k}「{tools_mod.group_label(k)}」" for k in tools_mod.allowed_groups())
        opened, already, unknown, denied = self._open_groups(state, keys)
        return _describe_opened(state, opened, already, unknown, denied)

    def resume(self, state: TurnState, approved: bool = True, on_event=None, *,
               result: str | None = None, skip=(), env: dict | None = None) -> TurnState | None:
        """挂起状态的回程。两种挂起共用这一个入口：

        - **确认卡片**（awaiting_kind="confirm"）：`approved=True` 执行这张卡上的那几项
          （`skip` 里的工具调用编号除外——人在卡上把那几项勾掉了），否则替模型收到「用户取消」。
          执行仍按队列先后、轮到哪一项做哪一项（`_process_queue`），夹在中间的只读与新增类照常跑。
        - **界面动作**（awaiting_kind="ui_action"）：`result` 传 UI 在主线程里执行
          后返回的**中文人话**（如「已打开核对页并定位到 8 条错误」），当作工具
          结果回灌给模型——模型据此才知道自己干成了什么。

        位置参数顺序保持 `(state, approved, on_event)` 不动：`svc.resume(state, True, ev)`
        这种既有调用一字不用改。

        `env`（2026-12-12）：点卡 / 界面动作做完那一刻壳层重新拼的环境快照，换掉这一轮开头那一份——之后 `screen_read`
        读到的是此刻的屏幕（`open_page` 之后换了页也看得到）。**不往 messages 里插任何一条**：一批 tool_calls 的结果之间
        夹一条 system 会把配对弄断（模型服务拒收）；模型要看新的屏幕就调 `screen_read`。
        """
        if not state.awaiting or not state.queue:
            return None
        if env is not None:
            state.env = _turn_env(env)
        if state.parked_raw:
            # 后台跑挂起的那一轮（2026-12-15，`parked`）：先抢着清掉存着的那一份，抢不到 = 别处已经定过了，这里不做
            try:
                won = self._claim_parked(state)
            except DbUnavailable as exc:
                if on_event is not None:
                    on_event("error", str(exc))
                return None
            if not won:
                if on_event is not None:
                    on_event("error", PARKED_GONE)
                return None
        with self._turn_scope():
            return self._resume(state, approved, on_event, result, skip)

    def _resume(self, state: TurnState, approved: bool, on_event,
                result: str | None, skip=()) -> TurnState | None:
        call = state.queue[0]

        if state.awaiting_kind == "ui_action":
            said = (result or "").strip() or "界面动作已执行，但没拿到结果说明。"
            state.tool_trace.append({"call_id": call.call_id, "name": call.name, "arguments": call.arguments,
                                     "result": said})
            on_event("tool_result", {"name": call.name, "result": said})
            state.messages.append({"role": "tool", "tool_call_id": call.call_id,
                                   "content": said})
            state.queue.pop(0)
        else:
            # 确认卡回程：卡上每一项记下定夺，轮到它时再做（2026-11-05 几项合成一张卡）
            skipped = {str(x) for x in (skip or ())}
            for cid in (list(state.card_ids) or [call.call_id]):
                state.decisions[cid] = bool(approved) and cid not in skipped
            state.card_ids = []
        state.awaiting = False
        state.awaiting_kind = ""
        return self._loop(state, on_event)

    def _asks(self, spec, call: ToolCall) -> bool:
        """这一次写操作要不要弹确认卡（`ToolSpec.asks`，判据在 `bll/ai/tools.asks_card`）。界面动作一律弹。"""
        if getattr(spec, "surface", "data") == "ui":
            return True
        rule = getattr(spec, "asks", True)
        if rule is True or rule is False:
            return rule
        from bll.ai.tools import asks_card

        args = _parse_args(call.arguments)
        if not getattr(spec, "needs_db", True):
            return asks_card(spec, lambda: None, args)
        try:
            with self._borrow() as conn:
                return asks_card(spec, lambda: conn, args)
        except Exception as exc:  # noqa: BLE001 - 连不上库判不出：问人
            print(f"[tool] {spec.name} 判要不要弹卡时连不上库: {exc!r}", file=sys.stderr, flush=True)
            return True

    def _card_item(self, call: ToolCall, spec, state: TurnState | None = None) -> dict:
        """确认卡上的一项：工具名、这一次动作的名字与「要做的事」那一句（`title` / `brief`，见 `_brief`）、参数原值（铁律 2）。
        写给模型的工具说明（`spec.description`）不随卡走：两端界面只读 `brief`（2026-12-06 起，原先带一格 `description`）。"""
        brief = self._brief(call, spec, state)
        return {
            "call_id": call.call_id,
            "name": call.name,
            "arguments": _pretty_args(call.arguments),
            "title": brief.get("title") or "",
            "brief": brief,
        }

    def _card_batch(self, state: TurnState) -> list[dict]:
        """队首那一项要确认时，把队列里**后面也要确认的**几项一起摆上同一张卡（2026-11-05 用户「最好让用户尽量少点按钮」）。
        后面那几项先过一遍拦截（权限、优化任务的范围、交规则前查没查过、此刻做不做得了）：被拦的不上卡（轮到它时照常说原因），
        不弹卡的（只读、新增类、优化对话里已同意的）不上卡（轮到它时照常跑）。执行顺序不变，只是一次问完。"""
        items: list[dict] = []
        for index, call in enumerate(state.queue):
            spec = TOOLS.get(call.name)
            if spec is None or spec.readonly or call.name == "open_tools" or call.call_id in state.decisions:
                continue
            if index > 0:
                _take_user_said(call, state)
                self._with_task_defaults(call, state)
                if self._held(call, spec, state)[0]:
                    continue
                if spec.surface != "ui" and (_consented(call.name, state) or not self._asks(spec, call)):
                    continue
                if _user_asked(call, spec, state):
                    continue                     # 用户这一句要求了的（2026-12-14）：轮到它时直接做，不上这张卡
            items.append(self._card_item(call, spec, state))
        return items

    # ---- 内部循环 ----

    def _loop(self, state: TurnState, on_event) -> TurnState | None:
        while True:
            if not self._process_queue(state, on_event):
                state.awaiting = True
                return state  # 等确认
            if state.choices is not None:
                self._end_on_choices(state, on_event)
                return None
            if state.rounds >= _max_tool_rounds():
                # 2026-09-28 铁律 12：这句是程序替模型说的收尾，上屏；只说停在哪儿，
                # 「请把需求拆小一点再问我」是下一步，删
                final = "工具调用次数达到本轮上限，先说到这里。"
                on_event("done", final)
                self._finish(state, final)
                return None
            if self._stopped():
                final = "（已按你的要求停止）"
                on_event("done", final)
                self._finish(state, final)
                return None
            state.rounds += 1
            partial: list[str] = []

            def _emit(piece: str) -> None:
                partial.append(piece)
                on_event("chunk", piece)

            # 分流（2026-09-11）：长难活用强模型、简单问题用快模型。
            # **每轮重算**——本轮已经调过的工具与轮次都是升级信号，
            # 一道简单问题一旦滚成了跑核对，从第二轮起就该换成强模型。
            # 只开了工具组的那几次不算「绕了几次」（2026-10-06：那是分组带来的额外一步）
            route = pick_route(state.user_text, mode=state.mode,
                               rounds=state.rounds - state.open_only_rounds,
                               tools_used=_tools_used(state.messages),
                               strong=getattr(state, "strong_reason", ""))
            import sys
            print(f"[route] 第{state.rounds}轮 {route.profile}"
                  f" model={route.model or '(配置缺省)'} 因为={route.why}",
                  file=sys.stderr, flush=True)
            # 分流口径没读进来（`route.degraded`）时全部问题都会走强模型，贵但不会答错。原先第一轮在对话里
            # 打一行「分流口径没读进来……这一轮按长难问题走强模型」，2026-10-15 用户「不要出现任何关于ai的
            # 工作状况的提醒文字」，删了；上面那行 [route] 日志照记（`因为=` 后面写着降级的原因）
            tools = tool_schemas(state.mode, state.open_groups)
            if not _env_screens(state):
                # 这一轮壳层没交屏幕上的页（网页版、对话页单独跑、`agent.env_note` 关着）：「看屏幕上的页面」不摆
                # （2026-12-12）。电脑版每一轮都交，所以工具表的前缀照旧不变、前缀缓存接得上
                tools = [t for t in tools if t.get("function", {}).get("name") != "screen_read"]
            # 一轮里调了很多次工具、攒下的工具结果把输入推过模型一次能收的预算时，更早的那几条收起
            # （2026-10-22，`bll/model_limits.fit_messages`；只动交给模型的这一份，存档不动）
            from bll import model_limits

            folded = model_limits.fit_messages(state.messages, tools)
            if folded:
                print(f"[chat] 第{state.rounds}轮：攒下的工具结果太长，收起了最早的 {folded} 条", file=sys.stderr, flush=True)
            try:
                result: ChatResult = chat(
                    state.messages,
                    cfg=self._cfg,
                    tools=tools,
                    stream_cb=_emit,
                    should_stop=self._should_stop,
                    model=route.model,
                )
            except LlmError as e:
                on_event("error", str(e))
                self._finish(state, f"（模型调用失败：{e}）")
                return None
            _record_usage(state, route, result, tools)
            if self._stopped():
                # 停在半路：把已经吐出来的话留档，标明是中断的，不装作说完了
                text = sanitize_reply("".join(partial))
                final = (text + "\n（已停止）") if text else "（已按你的要求停止）"
                on_event("done", final)
                self._finish(state, final)
                return None
            if result.tool_calls:
                state.messages.append({
                    "role": "assistant",
                    "content": result.content or "",
                    "tool_calls": [
                        {"id": c.call_id, "type": "function",
                         "function": {"name": c.name, "arguments": c.arguments}}
                        for c in result.tool_calls
                    ],
                })
                state.queue.extend(result.tool_calls)
                if all(c.name == "open_tools" for c in result.tool_calls):
                    state.open_only_rounds += 1
                continue
            # 净化一次再交付：提示词管不住的 emoji/Markdown 由代码兜住
            # （UI 纯文字铁律；只去格式记号，不改文字与数字）
            final = sanitize_reply(result.content) or "（模型没有返回内容）"
            on_event("done", final)
            self._finish(state, final)
            self._offer_evidence(state, final, on_event)
            return None

    def _process_queue(self, state: TurnState, on_event) -> bool:
        """执行队列里的工具调用。需要挂起时返回 False。

        二维分级（surface × readonly）——**这张表是闸门，别简化**：

        | surface | readonly | 行为 |
        |---|---|---|
        | data | True  | 当场执行 |
        | data | False | `ToolSpec.asks` 为假（只新增一条 / 只产一份文件）→ 当场执行，工具条摆参数与结果；
        |      |       | 否则弹确认卡片，用户点确认才执行（铁律 2）；队列里后面也要确认的几项合成同一张卡 |
        | ui   | True  | 纯导航（切页/定位/聚焦）→ 直接抛 ui_action，不弹卡 |
        | ui   | False | 改数据或产文件的界面动作 → **仍先弹确认卡片**（不看 asks） |

        最后一行是关键：没有它，AI 只要把写操作包装成「界面动作」就能绕过确认
        闸门，铁律 2 就漏了。

        没人看着的一轮（`state.unattended`，2026-12-15 助手自己跑）：界面动作与 `_NO_SCREEN_TOOLS` 一律不做；
        要确认的写操作照上表挂起（由 `bll/agent/autorun.run_once` 交 `park` 存起来，人回来点卡）；`user_said` 不认。
        """
        while state.queue:
            call = state.queue[0]
            spec = TOOLS.get(call.name)
            ok = True                   # 这一次算不算做成（被拦、取消、没有这个工具都不算；任务记账用）
            _take_user_said(call, state)
            self._with_task_defaults(call, state)
            if spec is not None and not _tool_visible(call.name, state):
                # 模型直接调了一个没打开的组里的工具（名字多半是在历史或提示词里见过）：
                # 替它把那一组打开（下一次调用就带上参数说明），这一次**照常走**——
                # 参数由 handler 逐项校验、不对就如实报错，写操作照样过确认卡片、原值回显；
                # 打回去让它重调一次只是白绕一轮（2026-10-06）
                from bll.ai import tools as tools_mod

                self._open_groups(state, [tools_mod.group_of(call.name)])
            _mark_group_used(call.name, state)
            if spec is None:
                # 给人看的写中文名（退役的工具名册里还留着中文名；认不出照原样），英文名只回给模型
                from bll.ai.tool_names import tool_name_zh

                ok = False
                zh = tool_name_zh(call.name)
                shown = f"没有叫「{zh}」的工具"
                result = shown if zh == call.name else f"{shown}（工具 {call.name}）"
                state.shown[call.call_id] = shown
                state.tool_trace.append({"call_id": call.call_id, "name": call.name, "arguments": call.arguments,
                                         "result": shown})
            elif call.name == "open_tools":
                # 打开工具组（2026-10-06）：不碰库、不弹卡，当场回「开了什么、怎么用」
                on_event("tool_call", {"name": call.name, "arguments": call.arguments,
                                       "readonly": True})
                result = self._open_tools_result(state, call)
                on_event("tool_result", {"name": call.name, "result": result})
            elif (held := self._held(call, spec, state))[0]:
                # 权限闸门（第 13 条的两级权限）：**拦在弹确认卡片之前**——
                # 否则用户会确认一个根本执行不了的操作。拒绝原因当工具结果
                # 回灌给模型，让它改说人话而不是反复重试。
                # 两份话（2026-12-06）：上屏与存档只用给人看的那一句；回给模型的那一份后面多半句只给它的路
                ok = False
                shown, result = held
                state.shown[call.call_id] = shown
                state.tool_trace.append({"call_id": call.call_id, "name": call.name, "arguments": call.arguments,
                                         "result": shown, "denied": True})
                on_event("tool_result", {"name": call.name, "result": shown,
                                         "cancelled": True})
            elif state.unattended and (spec.surface == "ui" or call.name in _NO_SCREEN_TOOLS):
                # 没人看着的一轮（2026-12-15 助手自己跑）：界面动作、启用卡、选项卡、看屏幕都没有人看——不做，照实回给模型
                ok = False
                result = shown = UNATTENDED_SAID
                state.shown[call.call_id] = shown
                state.tool_trace.append({"call_id": call.call_id, "name": call.name, "arguments": call.arguments,
                                         "result": shown, "cancelled": True})
                on_event("tool_result", {"name": call.name, "result": shown, "cancelled": True})
            elif spec.surface == "ui" and spec.readonly:
                self._emit_ui_action(state, call, spec, on_event)
                return False
            elif spec.readonly:
                on_event("tool_call", {"name": call.name, "arguments": call.arguments,
                                       "readonly": True})
                result = self._exec_tool(call, on_event, state)
            elif (spec.surface == "ui" and call.call_id not in state.decisions and _user_asked(call, spec, state)):
                # 会改数据的界面动作、用户这一句要求了（2026-12-14 拍板「除了删除都直接做」）：不弹卡，工具条照摆那一句
                self._brief(call, spec, state)
                self._emit_ui_action(state, call, spec, on_event)
                return False
            elif spec.surface != "ui" and (_consented(call.name, state) or not self._asks(spec, call)
                                           or _user_asked(call, spec, state)):
                # 不弹卡、直接跑的三种写操作，工具条照常摆出参数原值与结果：
                # - 「优化转换规则」里点「开始优化」就算同意了的那几个（试转，2026-11-01 用户拍板）；
                # - 只新增一条、只产一份文件的（`ToolSpec.asks`，2026-11-05 用户拍板「只新增的直接做」）；
                # - 用户这一句要求了的（`user_said` 逐字核得上，删除类除外，2026-12-14 用户拍板「除了删除都直接做」）
                # 那一句在**执行之前**算好（执行之后对象可能已经改了、建了，读出来的「现在」就不是执行前的了）
                brief = self._brief(call, spec, state)
                on_event("tool_call", {"name": call.name, "arguments": call.arguments,
                                       "readonly": False, "title": brief.get("title") or "", "brief": brief})
                result = self._exec_tool(call, on_event, state)
            elif call.call_id in state.decisions:
                # 卡上点过了：确认的照做（会改数据的界面动作这时才抛给 UI），勾掉的 / 取消的不做
                if state.decisions.pop(call.call_id):
                    if spec.surface == "ui":
                        self._emit_ui_action(state, call, spec, on_event)
                        return False
                    result = self._exec_tool(call, on_event, state)
                else:
                    ok = False
                    result = "用户取消了该操作，未执行。"
                    state.tool_trace.append({"call_id": call.call_id, "name": call.name,
                                             "arguments": call.arguments, "result": result, "cancelled": True})
                    on_event("tool_result", {"name": call.name, "result": result,
                                             "cancelled": True})
            else:
                # 要确认的写操作（含会改数据的界面动作）：这一项连同队列里后面也要确认的几项摆成一张卡
                items = self._card_batch(state)
                state.card_ids = [it["call_id"] for it in items]
                state.awaiting_kind = "confirm"
                first = items[0]
                on_event("confirm_required", {
                    "name": first["name"],
                    "arguments": first["arguments"],
                    "title": first["title"],
                    "brief": first["brief"],
                    "items": items,
                    # state 随事件一起送出，见 _emit_ui_action 的口径说明
                    "state": state,
                })
                return False
            self._task_record(state, call.name, result, ok)
            state.messages.append({"role": "tool", "tool_call_id": call.call_id,
                                   "content": result})
            state.queue.pop(0)
        return True

    def _emit_ui_action(self, state: TurnState, call: ToolCall, spec, on_event) -> None:
        """把界面动作抛给 UI（主线程执行），本轮挂起等结果回灌。

        **payload 里必须带上 `state`**（2026-08-29 修的 bug）：这个事件是在工作线程
        **还在跑**的时候发出的，比 QThread 的 `finished` 先到主线程。UI 侧原先靠
        `finished` 才拿得到 TurnState，于是回灌那一步撞上空值守卫**静默返回**——
        表现是「页面跳过去了，然后 AI 再也不说话」。
        state 挂在 payload 上，UI 就不必对信号顺序做任何假设。
        confirm_required 同理（它有同一个坑，只是要用户手快才踩得到）。
        """
        state.awaiting_kind = "ui_action"
        shown = {"name": call.name, "arguments": call.arguments, "readonly": spec.readonly}
        brief = state.briefs.get(call.call_id)
        if brief is not None:               # 会改数据的界面动作过了卡才走到这里：工具条上摆卡上那一句
            shown.update(title=brief.get("title") or "", brief=brief)
        on_event("tool_call", shown)
        on_event("ui_action", {
            "action": spec.ui_action,
            "name": call.name,
            "arguments": _parse_args(call.arguments),
            "state": state,
        })

    def _exec_tool(self, call: ToolCall, on_event, state: TurnState | None = None) -> str:
        """执行一次工具，交回**给模型的那一份**结果。

        没做成的三种（参数读不出、连不上库、程序出错）与第二道闸门拦下的，话是两份（2026-12-06）：给人看的那一句
        上屏（`tool_result` 事件）并记进 `state.shown`（存档用），只说结果与原因；回给模型的那一份后面多半句只给它的
        （英文工具名、换个调法）。那半句的字面量留在这个函数里——`tests/hint_allowlist.py` 按这个函数名放行它们。"""
        from bll.ai.tool_names import tool_name_zh

        try:
            args = json.loads(call.arguments, strict=False) if call.arguments.strip() else {}
            if not isinstance(args, dict):
                args = {}
        except ValueError:
            shown = "参数读不出来，没有做。"
            return self._not_done(call, state, on_event, shown,
                                  shown + f"（工具 {call.name} 的参数不是合法 JSON）请重试并给出正确的参数")
        spec = TOOLS[call.name]
        # 第二道权限闸门：这里是 handler 唯一的调用口，哪条路进来都拦得住
        if state is not None:
            shown, told = self._gate(call, spec, state)
            if shown:
                return self._not_done(call, state, on_event, shown, told, cancelled=True)
        # **连接要开在 try 里面**：`db.connect()` 连不上公司数据库时抛 DbUnavailable，
        # 原先它开在 try 外面，于是这个异常穿透整个工具循环、把一轮对话整个打断，
        # 用户只看到一句「对话处理出错了」。现在把中文原因当工具结果回灌给模型，
        # 模型据此对用户说实话（铁律 3：连不上就说连不上，不许拿空库装没事）。
        conn = None
        ctx = None
        shown = None                    # 没做成时给人看的那一句；做成了是 None（工具自己的结果原样上屏）
        turn = self._turn()
        try:
            # 一轮里拿这一轮那条（闲久了先探活，断了重连——连不上照旧抛 DbUnavailable，落到下面那句）。
            # `needs_db=False` 的工具（联网查，2026-10-12）不开连接：它不碰库，库连不上也不该被挡住
            if getattr(spec, "needs_db", True):
                conn = turn.get() if turn is not None else self._connect()
            if getattr(spec, "needs_ctx", False):
                ctx = self._tool_ctx(state)
                result = spec.handler(conn, args, ctx)
            else:
                result = spec.handler(conn, args)
        except DbUnavailable as e:
            import sys
            print(f"[tool] {call.name} 连库失败: {e!r}", file=sys.stderr, flush=True)
            shown = f"现在读不了数据库：{e}"
            result = shown + f" （工具 {call.name} 要读数据库）请如实把这句话转达给用户，不要拿「库里没有」当答案。"
        except Exception as e:  # noqa: BLE001 - 工具内部错误给模型可读文案，细节进日志
            import sys
            print(f"[tool] {call.name} 执行异常: {e!r}", file=sys.stderr, flush=True)
            shown = f"{tool_name_zh(call.name)}没做成：程序出错了。"
            result = shown + f"（工具 {call.name} 执行出错）请换个方式或稍后再试"
        finally:
            if conn is not None:
                if turn is not None:
                    # 不关、回滚：工具没提交的照旧作废（同原先关连接），出错留下的半截
                    # 不会被后面存回答那一下顺手提交
                    turn.settle()
                else:
                    conn.close()
        if shown is not None and state is not None:
            state.shown[call.call_id] = shown
        if on_event is not None:
            # **产出的文件要真的送到用户手里**（2026-09-20）：工具结果里写一句
            # 「已导出到 X」而人打不开，等于没交付。转格式那条把产物挂在 ctx.outputs 上，
            # 这里翻成 file_ready 事件，对话页摆一张点得开的卡片。
            for item in list(getattr(ctx, "outputs", None) or []):
                if state is not None and isinstance(item.get("choices"), dict):
                    state.choices = dict(item["choices"])     # 摆在回答下面：收尾时发（`_end_on_choices`）
                    continue
                on_event("file_ready", dict(item))
            # 工具条原先永远停在「进行中」：`_process_queue` 发了 tool_call 就没有下文，
            # 而 ToolStrip 的「展开看结果」本来就是为「这个数是查来的还是编的」设计的
            # （见 ui/widgets/chat_bubbles.ToolStrip）。写操作那条更要紧——确认卡点完
            # 只显示「执行中…」，干成没干成一个字都没有。
            on_event("tool_result", {"name": call.name, "result": result if shown is None else shown})
        return result

    def _end_on_choices(self, state: TurnState, on_event) -> None:
        """摆了选项的这一轮到此为止（2026-12-15 真跑查出来的）：回答 = 调 `ask_choices` 的那一条的正文。

        原先摆完还要再调一次模型收尾：念给他听的那几句（「这样做对不对？」之前那段做法）跟着工具调用流过屏幕，
        答完被最后那一次的一句客套话整段换掉、存档里也没有，人看不到要他点「对」的到底是什么；还多花一次调用。
        正文是空的拿问题当回答；问题已经在回答里了，选项上就不再摆一遍。"""
        choices = dict(state.choices or {})
        state.choices = None
        said = ""
        for msg in reversed(state.messages):
            if msg.get("role") == "assistant" and msg.get("tool_calls"):
                said = str(msg.get("content") or "")
                break
        question = " ".join(str(choices.get("question") or "").split())
        final = sanitize_reply(said) or question or "（模型没有返回内容）"
        if question and "".join(question.split()) in "".join(final.split()):
            choices["question"] = ""
        if on_event is not None:
            on_event("done", final)
        self._finish(state, final)
        if on_event is not None:
            on_event("file_ready", {"choices": choices})
            self._offer_evidence(state, final, on_event)

    def _offer_evidence(self, state: TurnState, final: str, on_event) -> None:
        """这一轮查库得来的成列记录原样摆成一份 xlsx，在回答下面附一张文件卡（2026-10-21，`bll/ai/evidence_table.py`）。

        只在模型正常答完时附（停了、出错、撞上调用上限都不附），**排在 done 之后**：卡片摆在回答下面。
        读的是这一轮交给模型的那些工具结果，模型那一侧一个字不变。永不抛：附不上不该把一轮答完的对话说成出错。"""
        if on_event is None:
            return
        try:
            from bll.ai import evidence_table

            item = evidence_table.offer(state.messages, user_text=state.user_text, final=final,
                                        mode=state.mode,
                                        tool_names=getattr(self, "tool_names", None))
        except Exception as exc:  # noqa: BLE001 - 依据表是旁路
            print(f"[evidence] 这一轮的依据表没写成: {exc!r}", file=sys.stderr, flush=True)
            return
        if item:
            on_event("file_ready", item)

    def _finish(self, state: TurnState, final: str) -> None:
        self._remember_groups(state)
        self._save_turn(state.session_id, "assistant", final, _archive_trace(state))
        task = getattr(state, "agent_task", None)
        if task is not None:
            # 任务记账（2026-11-08）：答完这一轮；步骤都做了就标做完。存不下只进 stderr
            from bll.agent import tasks as agent_tasks

            try:
                agent_tasks.record_answer(task, final)
                self._task_save(task)
            except Exception as exc:  # noqa: BLE001
                agent_tasks.log_error(exc, "收尾")

    def _save_turn(self, session_id: int, role: str, content: str,
                   tool_trace: list[dict] | None = None) -> int:
        """存一轮。返回这条 chat_turns 的 rowid（skill 的 source_ref 要用）。

        在一轮里用这一轮那条连接；语句报「连接断了」就扔掉、经 `db.connect` 重连再存一次
        （连不上照旧抛 DbUnavailable，原因交给界面）。"""
        trace = json.dumps(tool_trace or [], ensure_ascii=False)
        turn = self._turn()
        if turn is None:
            conn = self._connect()
            try:
                return _insert_turn(conn, session_id, role, content, trace)
            finally:
                conn.close()
        lost_once = False
        while True:
            conn = turn.get()
            try:
                rowid = _write_turn(conn, session_id, role, content, trace)
            except Exception as exc:
                if not lost_once and _connection_lost(exc):
                    lost_once = True
                    turn.drop()
                    continue
                turn.settle()            # 存了半截的不许留着被后面的提交带走
                raise
            break
        # 提交不在重试圈里（2026-10-04 复核）：服务器可能已经提交、只是回执丢了（2013），
        # 这时重连再插一遍，同一句话就在 chat_turns 里存了两行、之后还会被喂回模型两遍。
        # 提交那一下断了照旧抛，连接扔掉，下一次重连
        try:
            conn.commit()
        except Exception:
            turn.drop()
            raise
        turn.settle()
        return rowid


def delete_session_rows(conn, session_id: int) -> str:
    """删一个对话连同它的全部轮次，一个事务（对话页右键「删除」与 AI 的 chat_session_delete 共用这一份，2026-10-14）。
    返回中文人话。`chat_turns.session_id` 上没有外键级联，只删 `chat_sessions` 会留下读不到的孤儿轮次。"""
    from bll.ai import chat_owner

    # 别人的对话当不在（2026-12-08 起电脑版、网页版同一份；单机模式 `allows` 恒真）
    row = (conn.execute("SELECT title FROM chat_sessions WHERE id = ?", (session_id,)).fetchone()
           if chat_owner.allows(session_id, conn) else None)
    if row is None:
        return "这个对话已经不在了。"
    n = conn.execute("SELECT COUNT(*) FROM chat_turns WHERE session_id = ?", (session_id,)).fetchone()[0]
    from bll.agent import tasks as agent_tasks

    with conn:                      # 一个事务，中途出错整体回滚
        conn.execute("DELETE FROM chat_turns WHERE session_id = ?", (session_id,))
        conn.execute("DELETE FROM chat_sessions WHERE id = ?", (session_id,))
        agent_tasks.forget(conn, session_id)      # 这个对话的任务（2026-11-08）一起删
        chat_owner.forget(conn, session_id)       # 主人那一行（2026-12-08）一起删
    from bll.ai import session_files

    session_files.forget(session_id)       # 本机记的「这个对话里放过哪些文件」一起丢
    title = str(row["title"] or "新对话")
    return f"已删除对话「{title}」，连同 {n} 条对话记录。"


def _insert_turn(conn, session_id: int, role: str, content: str, trace_json: str) -> int:
    rowid = _write_turn(conn, session_id, role, content, trace_json)
    conn.commit()
    return rowid


def _write_turn(conn, session_id: int, role: str, content: str, trace_json: str) -> int:
    """写一轮（不提交）。"""
    cur = conn.execute(
        "INSERT INTO chat_turns(session_id, role, content, tool_calls_json)"
        " VALUES(?,?,?,?)",
        (session_id, role, content, trace_json),
    )
    conn.execute(
        "UPDATE chat_sessions SET updated_at = datetime('now', '+8 hours')"
        " WHERE id = ?", (session_id,))
    return int(cur.lastrowid)


def _sessions(conn) -> list[dict]:
    """对话列表（新的在前）：只列我自己的（2026-12-08 起电脑版、网页版同一份，`chat_owner`；单机模式列全部）。"""
    from bll.ai import chat_owner

    return chat_owner.my_sessions(conn)


#: 对话不是这个人的（换了人登录、点了别人的编号）时那一句：同删掉了一样，不说是谁的
NOT_YOURS = "这个对话不在了。"

#: 没人看着的一轮里不做的几个（2026-12-15 助手自己跑）：启用卡、选项卡要人点，看屏幕没有屏幕；界面动作（surface="ui"）另判
_NO_SCREEN_TOOLS = frozenset({"assistant_offer", "ask_choices", "screen_read"})
#: 那几个被跳过时上工具条、回给模型的那一句（结果）
UNATTENDED_SAID = "后台自己跑，没有人看着界面，这一步没做。"
#: 后台挂起的那一轮在别处（另一台电脑）已经定过了
PARKED_GONE = "这几项已经在别处定过了。"
#: 挂起的那一轮存下来最多多少字（MySQL 那一格 MEDIUMTEXT 16 MB；超了不存，这一轮就停在那儿）
PARK_MAX_CHARS = 4_000_000


def _mine(conn, session_id) -> bool:
    """这个对话是不是现在这个人的（`chat_owner.allows`，单机模式恒真）。"""
    from bll.ai import chat_owner

    return chat_owner.allows(session_id, conn)


def _history(conn, session_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT role, content, tool_calls_json FROM chat_turns"
        " WHERE session_id = ? ORDER BY id",
        (session_id,),
    ).fetchall()
    return [dict(r) for r in rows]


#: 一组工具用过之后在这个对话里接着开几轮（`ai_routing.yaml` 的 `tool_groups.carry_turns`）。
#: **代码层同一份缺省**：升级上来的机器上那份 yaml 没有这一段（覆盖安装不合并配置）。
#: 缺省 30（= 上限，带进上下文的历史也是 30 条，等于整段对话一直开着）——2026-10-06 实测百炼把
#: 工具表排在系统提示**前面**：工具表一变（开一组、**收一组也一样**），后面的系统提示与历史那一次
#: 就整段不命中缓存（5120 → 2048 token）。开着的组每次多带的那几千字绝大多数命中缓存，
#: 比「三轮没用就收、再用再开」各丢一次缓存划算。
CARRY_TURNS_DEFAULT = 30


def _max_tool_rounds() -> int:
    """一句话里最多调几次模型（`ai_routing.yaml` 的 `max_tool_rounds`，缺省 `_MAX_TOOL_ROUNDS`）。"""
    try:
        from bll.config import load_ai_routing_config

        raw = (load_ai_routing_config() or {}).get("max_tool_rounds")
        if raw is None or isinstance(raw, bool):
            return _MAX_TOOL_ROUNDS
        value = int(raw)
    except Exception:  # noqa: BLE001 - 配置坏了按缺省
        return _MAX_TOOL_ROUNDS
    return max(4, min(value, _MAX_TOOL_ROUNDS_CAP))


def _carry_turns() -> int:
    try:
        from bll.config import load_ai_routing_config

        conf = (load_ai_routing_config() or {}).get("tool_groups") or {}
        value = int(conf.get("carry_turns", CARRY_TURNS_DEFAULT))
    except Exception:  # noqa: BLE001 - 配置坏了按缺省
        return CARRY_TURNS_DEFAULT
    return max(0, min(value, 30))


def _tool_visible(name: str, state: TurnState) -> bool:
    from bll.ai import tools as tools_mod

    return name == "open_tools" or tools_mod.visible(name, state.open_groups)


def _mark_group_used(name: str, state: TurnState) -> None:
    """调了某一组里看得见的工具 = 这一组这一轮用到了（收尾时记进组记忆）。"""
    from bll.ai import tools as tools_mod

    key = tools_mod.group_of(name)
    if key and key in state.open_groups and key not in state.used_groups:
        state.used_groups.append(key)


def _group_tool_names(key: str, mode: str) -> list[str]:
    """一组里这个人这个模式下真看得见的工具名（权限另算，同 tool_schemas）。"""
    from bll.ai import tools as tools_mod

    shown = {t["function"]["name"] for t in tools_mod.tool_schemas(mode, [key])}
    return [n for n in tools_mod.TOOL_GROUPS[key][2] if n in shown]


def _describe_opened(state: TurnState, opened, already, unknown, denied=()) -> str:
    """open_tools 的结果：打开了哪几组、组里有哪些工具、提示词里那一组的用法。
    `denied`（2026-11-02）：岗位用不了的组——说一句原因（`features.hidden_said`），要模型照实告诉用户、别再试。"""
    from bll.ai import tools as tools_mod
    from bll.auth import features

    guides = _group_guides()
    parts: list[str] = []
    for key in opened:
        names = _group_tool_names(key, state.mode)
        parts.append(f"已打开「{tools_mod.group_label(key)}」：" + ("、".join(names) or "（这一组你都没有权限用）"))
        if guides.get(key):
            parts.append(guides[key])
    if already:
        parts.append("本来就开着：" + "、".join(f"「{tools_mod.group_label(k)}」" for k in already))
    for key in denied:
        feat = features.GROUP_FEATURES.get(key, key)
        parts.append(f"「{tools_mod.group_label(key)}」这一组没有打开：{features.hidden_said(feat)}，这一组的活不能替他做。")
    if unknown:
        parts.append("没有这几组：" + "、".join(unknown) + "。可打开的组："
                     + "、".join(f"{k}「{tools_mod.group_label(k)}」" for k in tools_mod.allowed_groups()))
    return "\n".join(parts)


def _guides_note(groups: list[str]) -> str:
    """开轮就开着的那几组（前几轮用过的）：组名与用法摆成一条 system 提示。

    open_tools 当初回的那段用法是工具结果，不进历史；不重新交一遍，模型手上就只有工具表、没有用法。"""
    if not groups:
        return ""
    from bll.ai import tools as tools_mod

    guides = _group_guides()
    parts = ["【这个对话里已经打开的工具组】" + "、".join(f"「{tools_mod.group_label(g)}」" for g in groups)]
    for g in groups:
        if guides.get(g):
            parts.append(f"「{tools_mod.group_label(g)}」的用法：\n{guides[g]}")
    return "\n".join(parts)


def _record_usage(state: TurnState, route, result: ChatResult, tools: list[dict]) -> None:
    """这一次模型调用花了多少、带了什么，记进 `<data_root>/对话用量记录.log`（2026-10-06）。

    只记长度、名字与数（`bll/ai/usage_log.py` 文件头）。绝不抛。"""
    try:
        from bll.ai import usage_log

        system_chars = sum(len(m.get("content") or "") for m in state.messages
                           if m.get("role") == "system" and isinstance(m.get("content"), str))
        usage_log.record(
            session_id=state.session_id, round_no=state.rounds,
            model=str(getattr(route, "model", "") or ""), profile=str(getattr(route, "profile", "")),
            usage=result.usage, system_chars=system_chars, tools_sent=len(tools),
            tool_chars=len(json.dumps(tools, ensure_ascii=False)),
            groups=list(getattr(state, "open_groups", []) or []),
            called=[c.name for c in result.tool_calls], finish=result.finish_reason)
    except Exception as exc:  # noqa: BLE001 - 记账绝不能拦住对话
        print(f"[usage_log] {exc!r}", file=sys.stderr, flush=True)


def _model_history(conn, session_id: int) -> list[dict]:
    """喂给模型的历史：最近 `_HISTORY_TURNS` 条的 role 与 content（2026-10-04，F10-3）。

    原先把整个会话连同每一轮的工具结果（tool_calls_json，一轮可能几十 KB）全拉回来、再只取末尾 30 条的
    两列；60 轮带工具的会话一轮要多搬约 200 KB。条目与顺序与原先 `load_history(...)[-30:]` 一样。"""
    rows = conn.execute(
        "SELECT role, content FROM chat_turns WHERE session_id = ?"
        f" ORDER BY id DESC LIMIT {int(_HISTORY_TURNS)}",
        (session_id,),
    ).fetchall()
    return [dict(r) for r in reversed(rows)]


def _flow_order_of(task) -> int | None:
    """订单助手那件任务记着的是哪一单。"""
    try:
        return int((getattr(task, "state", None) or {}).get("order_id"))
    except (TypeError, ValueError):
        return None


#: 订单助手那件任务里人在卡上点出来的那几格（跳过了哪几题、做过哪几题、一项一项填）：只由 `save_flow_state` 改
_FLOW_MARKS = ("skipped", "done", "each")


def _keep_flow_marks(conn, task) -> None:
    """订单助手那件任务存之前，跳过 / 做过 / 一项一项填那几格照库里此刻那一份换上（2026-12-12 复核）：这一轮开头读的那一份
    可能已经旧了——人在回答途中、确认卡等着点的时候点了「跳过」（`save_flow_state` 当场存了），这一轮记账时整份写回去就把它盖掉了，
    重开程序跳过的题又回来。别的任务一个字不动；读不出就照这一份存。"""
    from bll.agent import tasks as agent_tasks

    if getattr(task, "kind", "") != agent_tasks.ORDER_FLOW:
        return
    try:
        fresh = agent_tasks.load(conn, task.session_id)
    except Exception:  # noqa: BLE001 - 读不出：照这一份存（最多盖掉一次跳过）
        return
    if fresh is None:
        return
    for key in _FLOW_MARKS:
        if key in fresh.state:
            task.state[key] = fresh.state[key]
        else:
            task.state.pop(key, None)


def fold_flow_lines(history: list[dict]) -> tuple[list[dict], str]:
    """喂给模型之前把订单助手卡上点过的那几行（`flow.LINE_HEAD` 开头的 user 记录）并好（2026-12-12）：
    紧跟着一条人打的 user 的，并进那一条的开头；后面跟的是回答的，并进它前面那一条 user 的末尾（确认卡等着点时人在卡上点了一下：
    记录是「人打的那一句、订单助手那一行、回答」，2026-12-12 复核），前面不是 user 才自成一条 user；最后那几行还没人打字的单独交回
    （调用方并进这一轮那一句）。别的记录一条不动。返回 (并好的历史, 最后那几行)——交给模型的永远不出现两条 user 挨着。"""
    from bll.order_assist.flow import is_flow_line

    out: list[dict] = []
    pending: list[str] = []
    for turn in history or []:
        content = str(turn.get("content") or "")
        if turn.get("role") == "user" and is_flow_line(content):
            pending.append(content)
            continue
        if pending:
            lead = "\n".join(pending)
            pending = []
            if turn.get("role") == "user":
                turn = dict(turn, content=lead + "\n\n" + content)
            elif out and out[-1].get("role") == "user":
                out[-1] = dict(out[-1], content=str(out[-1].get("content") or "") + "\n\n" + lead)
            else:
                out.append({"role": "user", "content": lead})
        out.append(turn)
    return out, "\n".join(pending)


def _assist_groups(env) -> tuple:
    """环境快照里订单助手卡正摆着要办的事时，这一轮要开着的组（`orders`）；没有回空。永不抛。"""
    try:
        got = (env or {}).get("order_assist") if isinstance(env, dict) else None
    except Exception:  # noqa: BLE001
        return ()
    if isinstance(got, dict) and (got.get("items") or got.get("next")):
        return ("orders",)
    return ()


def _turn_env(env) -> dict:
    """这一轮留着的环境快照：开关 `agent.env_note` 关着时把屏幕上的页（`screens`）整个拿掉——那一段与
    「看屏幕上的页面」都不发，界面上的字一个都不该到模型那儿（复核 2026-12-12：原先只是不摆那个工具，模型照名字调它
    照样拿得到）。闸门在数据这一头，`screen_read` 自己也再判一次。永不抛。"""
    out = dict(env or {}) if isinstance(env, dict) else {}
    if "screens" in out:
        try:
            from bll.agent import env as env_mod

            on = bool(env_mod.enabled())
        except Exception:  # noqa: BLE001
            on = False
        if not on:
            out.pop("screens", None)
    return out


def _env_screens(state) -> bool:
    """这一轮壳层交来的快照里有没有屏幕上的页（2026-12-12）：没有就不摆「看屏幕上的页面」。开关关着也算没有
    （那一段都不发，模型不知道屏幕上有什么，摆着这个工具只会让它去读一份它不知道从哪来的东西）。永不抛。"""
    env = getattr(state, "env", None)
    screens = env.get("screens") if isinstance(env, dict) else None
    if not isinstance(screens, list) or not screens:
        return False
    try:
        from bll.agent import env as env_mod

        return bool(env_mod.enabled())
    except Exception:  # noqa: BLE001
        return False


def _env_note(env) -> str:
    """壳层交来的环境快照 → 那一条 system 的正文（`bll/agent/env.note`）；没交、开关关着、一样都没有回空串。永不抛。"""
    if not env:
        return ""
    try:
        from bll.agent import env as env_mod

        if not env_mod.enabled():
            return ""
        return env_mod.note(env)
    except Exception as exc:  # noqa: BLE001 - 快照拼不出不该拦住对话
        print(f"[agent] 环境快照没拼出来: {exc!r}", file=sys.stderr, flush=True)
        return ""


def _rule_task_of(agent_task):
    """任务里记着的「优化转换规则」那一半（`state["optimize"]`，2026-11-08 起存公司库、跨机器）；没有回 None。"""
    if agent_task is None:
        return None
    raw = getattr(agent_task, "state", {}).get("optimize")
    if not raw:
        return None
    from bll.rules import optimize

    return optimize.from_dict(raw)


def _load_rule_task(session_id, mode: str):
    """这个对话的「优化转换规则」任务（`bll/rules/optimize.py`）。只认「总结规则」模式下的那种对话：
    人在「模式切换」里换走了，这个对话就不再算优化对话（试转照旧弹卡、不限分类）。读不出当没有。"""
    from bll.ai import work_modes

    if mode != work_modes.RULE_LEARN:
        return None
    try:
        from bll.rules import optimize

        return optimize.load(session_id)
    except Exception as exc:  # noqa: BLE001
        print(f"[chat] 读这个对话的任务出错: {exc!r}", file=sys.stderr, flush=True)
        return None


def _take_user_said(call, state: TurnState) -> None:
    """写操作带来的 `user_said`（用户原话）从参数里拿走、记在这一轮上（`state.asked`）：handler、确认卡、工具条、存档都看不见它。
    参数读不出、没带都不动。"""
    from bll.ai.tools import USER_SAID

    if USER_SAID not in str(call.arguments or ""):
        return
    args = _parse_args(call.arguments)
    if not isinstance(args, dict) or USER_SAID not in args:
        return
    said = args.pop(USER_SAID)
    if isinstance(said, str) and said.strip():
        state.asked[call.call_id] = said.strip()
    call.arguments = json.dumps(args, ensure_ascii=False)


def _squash(text: str) -> str:
    import unicodedata

    return "".join(unicodedata.normalize("NFKC", str(text or "")).split())


#: 原话最少几个字才算数（一两个字到处都对得上）
_USER_SAID_MIN = 2


def _user_asked(call, spec, state: TurnState) -> bool:
    """这个写操作是不是用户这一句要求的（2026-12-14 拍板「除了删除都直接做」）：模型交来的原话（`state.asked`）去掉空白、
    NFKC 之后逐字在用户这一句里，而且不是删除类（`tools.DELETERS`）。判不出一律当没要求（照旧弹卡）。"""
    from bll.ai.tools import offers_user_said

    if getattr(state, "auto_text", False):
        return False                     # 这一句是程序写的（助手自己跑，2026-12-15）：没有人说过什么，硬闸
    said = _squash(state.asked.get(call.call_id, ""))
    if len(said) < _USER_SAID_MIN or not offers_user_said(spec):
        return False
    return said in _squash(state.user_text)


def _consented(name: str, state: TurnState) -> bool:
    """这个写操作在这一轮里不用弹卡（「优化转换规则」里点「开始优化」那一下就算同意了，`optimize.CONSENTED`）。"""
    task = getattr(state, "rule_task", None)
    if task is None:
        return False
    from bll.rules import optimize

    return optimize.consents(task, name)


def _denial(spec, state: TurnState) -> tuple[str, str]:
    """权限判定：这个工具在这轮会话里能不能用。能用回 ("", "")；不能用回 (给人看的那一句, 只给模型的那半句)。

    2026-12-06 拆成两段（确认卡说人话那一批；原先是一句 `_deny_reason`，英文工具名与「改用 skill_propose」直接上了工具条）：
    - **给人看的那一句**只说原因，工具写中文名（`bll/ai/tool_names`）——工具条的结果与存档只用它（铁律 12：不带下一步）；
    - **只给模型的那半句**带英文工具名与改走哪条路（换到维护模式、改用提议那两个工具），接在后面回灌给模型
      （`ChatService._gate`），不上屏、不进存档。
    会话模式在 run_turn 开头从库里读死在 TurnState 上，本轮内不会变。
    """
    from bll.ai.tool_names import tool_name_zh

    zh = tool_name_zh(spec.name)
    tool = f"（工具 {spec.name}）"
    required = getattr(spec, "requires_mode", "")
    if required and required != state.mode:
        # 2026-10-16 维护模式挪进了输入框旁边「模式切换」的列表（原先是对话历史那一栏的「维护模式对话…」）
        return (f"「{zh}」只能在维护模式的对话里用。",
                f"{tool}用户可以在输入框旁边「模式切换」的列表里换到「维护模式」（要维护口令）再来改规矩；"
                "在普通对话里你可以用 skill_propose 先把问题记成待确认的提议。")
    # 这家厂的公司库里没有这个工具要的那一类数据（2026-12-12，`bll/ai/company_data`：联动调价台账、订单包规则）：
    # 工具表里本来就不摆，硬调到这里也拦。原因只说有没有、查没查成（铁律 3：没查成不说成没有）
    missing = company_data.why_not(getattr(spec, "needs_data", ""))
    if missing:
        return f"{missing}，「{zh}」用不了。", tool
    # 维护权限（2026-09-29，按人按公司随令牌下发，判据在 bll/auth/caps.py）。只给模型的那半句要它改走提议那条路
    cap = getattr(spec, "requires_cap", "")
    if cap:
        from bll.auth import caps

        from bll.ai.tools import cap_allowed

        if not cap_allowed(cap):
            if cap == caps.PRICE_EDIT:
                return f"这个账号{caps.denied_said(cap)}，「{zh}」做不了，价钱没有动。", tool
            return (f"这个账号{caps.denied_said(cap)}，「{zh}」做不了。",
                    f"{tool}可以用 kb_page_propose / skill_propose 把想改的记成待确认的提议，等有权限的人确认。")
    if getattr(spec, "requires_admin", False):
        from bll.ai.tools import admin_allowed

        if not admin_allowed():
            return f"只有管理员能用「{zh}」，这个账号不是管理员，没有做。", tool
    # 看不到公司知识库 / AI 规则（2026-11-01 权限管理，`bll/ai/tools.TOOL_VIEW`）
    from bll.ai.tools import TOOL_VIEW, feature_allowed, feature_of, view_allowed

    if not view_allowed(spec.name):
        from bll.auth import limits

        return f"{limits.VIEW_HIDDEN_SAID.get(TOOL_VIEW[spec.name], '')}，「{zh}」不能用，没有做。", tool
    # 岗位用不了那一页（2026-11-02 按岗位管功能，`bll/auth/features`）：那一页在界面上根本不摆，AI 也不替他干那一页的活
    if not feature_allowed(spec.name):
        from bll.auth import features

        return f"{features.hidden_said(feature_of(spec.name))}，「{zh}」不能用，没有做。", tool
    return "", ""


def _parse_args(arguments: str) -> dict:
    """工具参数 → dict（解析不出就给空 dict，绝不猜内容）。"""
    try:
        obj = json.loads(arguments, strict=False) if arguments.strip() else {}
    except ValueError:
        return {}
    return obj if isinstance(obj, dict) else {}


def _pretty_args(arguments: str) -> str:
    """工具参数 → 确认卡片上的原值回显（解析失败原样给，不遮不改）。"""
    try:
        obj = json.loads(arguments, strict=False)
        return json.dumps(obj, ensure_ascii=False, indent=1)
    except ValueError:
        return arguments


def _tools_used(messages: list[dict]) -> list[str]:
    """本轮已经调过的工具名（分流的升级信号之一）。

    **从 messages 里取，不从 state.tool_trace 取**：只读工具走 `_process_queue`
    那条路时不往 tool_trace 写（那张表只记需要留痕的几类），拿它当信号会漏掉
    「已经查过一堆数据」这种最该升级的情况。
    """
    names: list[str] = []
    for m in messages:
        if m.get("role") != "assistant":
            continue
        for c in m.get("tool_calls") or []:
            name = str((c.get("function") or {}).get("name") or "")
            if name:
                names.append(name)
    return names


def _trace_from_messages(messages: list[dict]) -> list[tuple[str, dict]]:
    """从消息序列提取本轮工具调用留痕（assistant.tool_calls + tool 结果配对）：[(工具调用编号, {name, arguments, result})]。"""
    results: dict[str, str] = {}
    for m in messages:
        if m.get("role") == "tool":
            results[str(m.get("tool_call_id"))] = str(m.get("content") or "")
    trace: list[tuple[str, dict]] = []
    for m in snapshot_messages(messages):
        if m.get("role") != "assistant":
            continue
        for c in m.get("tool_calls") or []:
            fn = c.get("function") or {}
            trace.append((str(c.get("id")), {
                "name": fn.get("name"), "arguments": fn.get("arguments"),
                "result": results.get(str(c.get("id")), ""),
            }))
    return trace


def _archive_trace(state: TurnState) -> list[dict]:
    """这一轮存进 `chat_turns.tool_calls_json` 的工具记录：[{name, arguments, result, denied?, cancelled?, brief?}]。

    **恒从消息序列重建全部工具调用**，再按工具调用编号并上「被拦 / 取消」的标记与写操作那一句（`state.briefs`，
    存的是 `tool_brief.archived` 那一份：逐件行只留前几条）；没做成的那几项结果换成给人看的那一句（`state.shown`，2026-12-06）。2026-12-06 以前是
    `state.tool_trace or _trace_from_messages(...)`——`tool_trace` 只记被拦、取消、界面动作、不认识的工具这几类，
    一轮里只要有一项落进去，别的工具（查了什么、改了什么）就全没存，重开对话那几条工具条整个不见。
    消息里没有的那几项（不该有；兜底）照 `tool_trace` 里记的补在后面。"""
    from bll.ai import tool_brief

    marks: dict[str, dict] = {}
    for entry in state.tool_trace:
        cid = str(entry.get("call_id") or "")
        if cid:
            marks[cid] = entry
    out: list[dict] = []
    seen: set[str] = set()
    for cid, item in _trace_from_messages(state.messages):
        seen.add(cid)
        mark = marks.get(cid) or {}
        for flag in ("denied", "cancelled"):
            if mark.get(flag):
                item[flag] = True
        said = state.shown.get(cid)
        if said:                        # 没做成的那几项：消息里是回给模型的那一份（后面多半句只给它的），存档只存给人看的
            item["result"] = said
        elif not item.get("result") and mark.get("result"):
            item["result"] = mark["result"]
        brief = tool_brief.archived(state.briefs.get(cid))
        if brief is not None:
            item["brief"] = brief
        out.append(item)
    for entry in state.tool_trace:
        cid = str(entry.get("call_id") or "")
        if cid and cid in seen:
            continue
        out.append({k: v for k, v in entry.items() if k != "call_id"})
    return out
