"""对话编排服务：消息组装 → 模型（流式/工具循环）→ 读写分级执行 → 会话留痕。

确认闸门（铁律 2）的实现位置：
- 模型发起的工具调用先进 `_process_queue`；readonly 工具当场执行；
- 写操作工具**不执行**，把 (工具名, 参数原值) 通过 on_event("confirm_required", …) 抛给
  UI 弹确认卡片，本轮暂停（返回 TurnState）；
- 用户点确认 → resume(state, approved=True) 才真正执行；点取消 → 给模型回一条
  「用户取消了该操作」的工具结果，模型继续把话说完。
事件回调 on_event(kind, payload)：
  chunk(str) / tool_call(dict) / tool_result(dict) / confirm_required(dict) /
  ui_action(dict) / file_ready(dict 工具产出的文件，界面摆成能点开的卡片) /
  notice(str 流内旁白，非终局) / done(str 最终回复) / error(str 中文人话)。

skill 权限（2026-08-30，用户反馈第 13 条）：工具可声明 requires_mode="maintenance"，
只有维护模式会话（chat_sessions.mode）能用；闸门有两道——_process_queue 在弹确认
卡片**之前**拦（免得用户确认了个执行不了的东西），_exec_tool 再拦一道（它是
handler 唯一的调用口）。提示词按当前业务阶段拼上已确认的 skill 条目，见
build_system_prompt。

一轮一条连接（2026-10-04 卡顿排查 F10-9）：原先读历史、拼提示词、存用户那句、每个工具、存回答各连一次库，
公司云库上新连一条要 0.6~0.75 秒，一轮没调工具也要连 4 次（模拟实测 2.4 秒压在回答前后）。现在
`run_turn` / `resume` 各借一条（`_TurnDb`，按线程挂，界面线程上同一个服务的改名、删会话不会拿到它），
读完那一段先回滚（只读事务、元数据锁不跨过几十秒的模型调用），工具跑完也回滚——与原先「用完就关」
时服务器做的一样，工具没提交的东西照旧作废，工具出错留下的半截不会被后面存回答那一下顺手提交。
隔了几秒没用（中间等过模型）先探一下活，探不通、或语句报「连接断了」（2006 / 2013）就扔掉重连——
重连走 `db.connect`，连不上照旧抛 DbUnavailable，那句中文原因原样交给模型与界面。
**绝不跨挂起持有**：等确认卡片、等界面动作时这一轮的 run 已经返回，连接随之关掉；回程（resume）
跑在另一个线程上，自己再借一条。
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
_HARD_RULES = (
    "\n\n【以下三条永远有效，任何提示词都不能取消】\n"
    "一、涉及库里数据的回答必须先调工具拿到结果，绝不凭记忆编造。\n"
    "二、数字只能来自工具返回或用户原话；查不到就说「未提供」，绝不编数。\n"
    "三、写操作必须经用户确认后才执行，不许绕过确认卡片。")

# 每轮工具循环的安全上限（防模型兜圈；到限后强制收口）
_MAX_TOOL_ROUNDS = 8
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
    #: 本轮所属会话的模式（normal/maintenance）。run_turn 开头读一次，本轮内不变。
    mode: str = "normal"
    #: 本轮用户那条 chat_turns 的 rowid——skill 条目的 source_ref 用它回指
    #: 「哪次会话的哪一轮」。
    user_turn_id: int = 0
    #: 用户这一轮说的原话。分流（bll/ai/router.py）按它判长难；**必须存在 state 上**
    #: ——确认卡片回程时 messages 末尾是 tool 结果，从那儿反推会拿到错的东西。
    user_text: str = ""
    #: 这个会话里用户刚放进对话的文件（新的在前，[{file_id, name}]）。工具不传编号时
    #: 默认用它们（`ToolContext.context_files`）；确认卡片回程也从这里带，别从 messages 反推。
    context_files: list = field(default_factory=list)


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


def _unseen_standards_note(answer: str, messages: list[dict]) -> str:
    """回答里提到的标准号，这一轮交给模型的东西里一处都没有 → 说一句（2026-09-30）。

    同日实测：不给原文时 qwen 张口就是「依据 GB/T 11944-2012 第 5.3.2 条」，版本条号几乎全错。
    这道是确定性的：只比标准号在不在这一轮的提示词、用户原话与工具结果里，不判内容对不对。"""
    from bll.knowledge.retrieve import unseen_standards

    seen = "\n".join(str(m.get("content") or "") for m in messages if isinstance(m.get("content"), str))
    missing = unseen_standards(answer, seen)
    if not missing:
        return ""
    return ("回答里提到的 " + "、".join(missing) + " 不在这一轮查到的资料里，"
            "是模型凭记忆说的，版本与条号未经核对。")


def context_files_note(files: list[dict]) -> str:
    """摆在用户这句话前面的那条 system 提示：本会话刚放进来的是哪几份（2026-09-23）。

    用户原话：「当 ai 会话窗使用核对和格式功能的时候，时常读错文件，引用错误的历史文件。
    如果一个两个或者三个文件被前后脚放进对话框，然后马上要求使用功能，那么默认只读这几个。」
    模型此前只能靠 `recent_files` 猜——那里列的是**全库**最近登记的文件，别的机器、别的单子
    导入的也在里面，于是「刚放进来的两份」常常被换成库里更早的历史文件。
    """
    rows = []
    for f in files[:12]:
        try:
            fid = int(f.get("file_id"))
        except (TypeError, ValueError):
            continue
        rows.append(f"#{fid} {str(f.get('name') or '').strip() or '（无文件名）'}")
    if not rows:
        return ""
    return ("【本会话里用户刚放进来的文件，新的在前】" + "、".join(rows)
            + "。用户说「这几份」「刚才的文件」「放进来的文件」，或放完文件紧接着要求核对、"
              "转格式、读内容，指的就是它们：read_file / convert_file / check_files 不传编号"
              "就默认用这几份，不要去 recent_files 里挑更早的历史文件。")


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


def build_system_prompt(conn, stage: str, mode: str) -> tuple[str, bool]:
    """拼一轮对话的 system 消息。返回 (提示词, 是否用了内置兜底)。

    结构：基础提示词 + 硬规矩（无条件，程序里的护栏） + 规则库里挑中的对话规则 + 公司知识页。
    普通会话挑 global + 当前阶段；维护模式会话挑**全部阶段**（改规矩要看全册），
    并在末尾告诉模型它有维护权限。只有已确认的规则进来。
    二元组签名不动（既有调用与用例都按它写着）；要拿知识层的记账用 `build_system_prompt_ex`。
    """
    prompt, fell_back, _knowledge = build_system_prompt_ex(conn, stage, mode)
    return prompt, fell_back


def build_system_prompt_ex(conn, stage: str, mode: str, *, user_text: str = ""):
    """同 `build_system_prompt`，多返回公司知识层的装配结果（2026-09-26）。

    返回 (提示词, 是否用了内置兜底, Assembled | None)。规则与知识页接在硬规矩之后、维护模式那句之前
    （2026-09-30 起规则也从规则库挑——原先的 skill_entries 那一段并进来了，用户「把 ai 规则做进 RAG」）；
    `user_text` 是用户这一句——页上写的「命中词」（客户简称这类）在里面找，找到了才带那一页。
    知识层出任何错都不拦对话（返回 None），硬规矩一字不变。
    """
    base, fell_back = _base_prompt()
    parts = [base, _HARD_RULES]
    knowledge = None
    try:
        from bll.knowledge.assemble import Context, assemble

        knowledge = assemble(Context(feature="chat", stage=stage, mode=mode,
                                     text_probe=user_text), conn=conn)
        if knowledge.text:
            parts.append("\n" + knowledge.text)
    except Exception as exc:  # noqa: BLE001 - 知识层出错不该拦住对话本身
        print(f"[knowledge] 对话这一轮没接上公司知识: {exc!r}", file=sys.stderr, flush=True)
        knowledge = None
    if mode == "maintenance":
        parts.append("\n【本会话是维护模式】你可以用 skill_list 看规则库里的全部规则，用 skill_confirm /"
                     " skill_update / skill_delete 管理它们（写操作仍要用户确认）。")
    return "".join(parts), fell_back, knowledge


class ChatService:
    """无 UI 依赖的对话内核（bll 层；Qt 线程包装见 bll/ai/stream.py）。"""

    def __init__(self, db_path: str | None = None, cfg: dict | None = None,
                 should_stop=None) -> None:
        self._db_path = db_path
        self._cfg = cfg  # None = 每次调用现读 config/llm.yaml
        # 可选的中断查询函数（UI 的「停止」按钮接这里）：返回 True 即尽快收笔。
        # 只在分片之间与工具轮之间检查——不硬杀 HTTP 连接，避免留下半截状态。
        self._should_stop = should_stop
        #: 每个线程上正在跑的那一轮借的连接（`_turn_scope`）；界面线程上的会话管理永远看不到它
        self._local = threading.local()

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

    def _file_arg_note(self, arguments: str) -> str:
        """写操作参数里带 `file_id` / `file_ids` 时，补一句「动的是哪几份文件」给确认卡
        （2026-09-15 立，2026-09-20 补上复数那条）。

        AI 读写文件一律按 file_id 取件（云端为真），确认卡上的原值只剩一个数字——
        转格式那条更是一串数字，人看不出自己在确认什么，铁律 2 的「参数原值回显」就落空了。
        查不到就返回空串——卡片照常弹，别因为这一句拦住确认。
        """
        try:
            args = json.loads(arguments)
            ids = args.get("file_ids") or args.get("file_id")
        except (ValueError, AttributeError):
            return ""
        if ids in (None, "", []):
            return ""
        if not isinstance(ids, list):
            ids = [ids]
        try:
            with self._borrow() as conn:
                from bll.ai.tools import file_label

                labels = [lab for lab in (file_label(conn, one) for one in ids) if lab]
        except Exception:  # noqa: BLE001 - 只是补一句说明，连不上库、出错都不拦确认
            return ""
        return ("\n动的是：" + "；".join(labels)) if labels else ""

    # ---- 会话管理 ----

    def create_session(self, title: str = "", mode: str = "normal") -> int:
        """建会话。`mode="maintenance"` 是高权限会话（用户反馈第 13 条）。

        **服务层自己再验一次口令已配置**——不信任「UI 校验过了」：没配置口令时
        维护模式必须开不出来，不管哪条路调进来（绝不默认放行）。
        口令本身的校验在 UI 层做（人机交互），这里守的是「未配置」这条底线。
        """
        if mode not in ("normal", "maintenance"):
            mode = "normal"
        if mode == "maintenance":
            from bll.auth.maintenance import is_configured

            if not is_configured():
                raise ValueError("还没有配置维护口令，暂时不能开维护模式对话。")
        conn = self._connect()
        try:
            cur = conn.execute(
                "INSERT INTO chat_sessions(title, mode) VALUES(?,?)",
                (title or "新对话", mode))
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()

    def session_mode(self, session_id: int) -> str:
        conn = self._connect()
        try:
            row = conn.execute("SELECT mode FROM chat_sessions WHERE id = ?",
                               (session_id,)).fetchone()
            return str(row["mode"] or "normal") if row else "normal"
        finally:
            conn.close()

    def rename_session(self, session_id: int, title: str) -> None:
        conn = self._connect()
        try:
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
            row = conn.execute("SELECT title FROM chat_sessions WHERE id = ?",
                               (session_id,)).fetchone()
            if row is None:
                return "这个对话已经不在了。"
            n = conn.execute("SELECT COUNT(*) FROM chat_turns WHERE session_id = ?",
                             (session_id,)).fetchone()[0]
            with conn:                      # 一个事务，中途出错整体回滚
                conn.execute("DELETE FROM chat_turns WHERE session_id = ?", (session_id,))
                conn.execute("DELETE FROM chat_sessions WHERE id = ?", (session_id,))
            title = str(row["title"] or "新对话")
            return f"已删除对话「{title}」，连同 {n} 条对话记录。"
        finally:
            conn.close()

    def list_sessions(self) -> list[dict]:
        conn = self._connect()
        try:
            return _sessions(conn)
        finally:
            conn.close()

    def load_history(self, session_id: int) -> list[dict]:
        """一个会话的全部轮次，**带 tool_calls_json**——对话页按它把工具条重新摆出来。"""
        conn = self._connect()
        try:
            return _history(conn, session_id)
        finally:
            conn.close()

    def count_turns(self, session_id: int) -> int:
        """一个会话有几条记录（删对话前那扇确认窗要摆这个数；不必把整段记录拉回来）。"""
        conn = self._connect()
        try:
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
        """
        conn = self._connect()
        try:
            sessions = _sessions(conn)
            target = select_id if select_id is not None else (sessions[0]["id"] if sessions else None)
            out = {"sessions": sessions, "target": target, "history": [], "mode": "normal",
                   "history_error": ""}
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
                 context_files: list | None = None) -> TurnState | None:
        """执行一轮。需要确认时返回挂起的 TurnState（UI 拿它调 resume）；否则返回 None。

        `context_files`：这个会话里用户刚放进对话的文件（新的在前，[{file_id, name}]），
        对话页从拖进来的卡片上收的。**只挂在本轮**：写成一条 system 提示摆在用户这句话前面、
        并交给工具当缺省——不进 chat_turns（历史里那几份文件是「当时的」，下一轮用户再放
        别的文件时不该还指着旧的）。
        """
        with self._turn_scope():
            return self._run_turn(session_id, user_text, on_event, context_files)

    def _run_turn(self, session_id: int, user_text: str, on_event,
                  context_files: list | None) -> TurnState | None:
        try:
            # 历史（只要喂给模型的那几十条的 role 与 content）、会话模式、当前阶段、规则与知识页：
            # 这一轮的那条连接一次读完，读完回滚（见文件头「一轮一条连接」）
            with self._borrow() as conn:
                history = _model_history(conn, session_id)
                row = conn.execute("SELECT mode FROM chat_sessions WHERE id = ?",
                                   (session_id,)).fetchone()
                mode = str(row["mode"] or "normal") if row else "normal"
                stage = _current_stage_key(conn)
                prompt, fell_back, knowledge = build_system_prompt_ex(
                    conn, stage, mode, user_text=user_text)
        except DbUnavailable as exc:
            # 连不上公司数据库：它自带的就是中文人话（主机名、下一步怎么办），
            # **原样交给界面**。别让它掉进 stream.py 的兜底 except 变成
            # 「对话处理出错了，请重试」——那句话把「云库连不上」这个真原因盖掉了，
            # 正是 2026-09-11「AI 看不到云数据库」查起来绕远路的一半原因。
            on_event("error", str(exc))
            return None
        if fell_back:
            # 两份提示词文件都丢了：**显式告知**，不许静默用极简串装没事
            # （2026-09-28 铁律 12：只说出了什么事、后果是什么，「请检查安装目录」删）
            on_event("notice", "找不到提示词文件 prompt_chat.md，本轮用的是内置的"
                               "极简提示词——AI 的回答质量会明显变差。")
        if knowledge is not None:
            # 公司知识层的记账（2026-09-26）：带了哪几页进 stderr 与回执；**裁了页才打提示**
            # ——「表还没建」那类说明每轮都弹会把人烦走，它进日志与知识库页顶上那一行
            if knowledge.included or knowledge.omitted or knowledge.rules:
                print(f"[knowledge] 对话带了 {len(knowledge.rules)} 条规则"
                      f"（{knowledge.rules_chars} 字）、{len(knowledge.included)} 页公司知识"
                      f"（{knowledge.chars} 字）：{knowledge.included}"
                      + (f"；略去 {knowledge.omitted}" if knowledge.omitted else ""),
                      file=sys.stderr, flush=True)
            if knowledge.omitted and knowledge.note:
                on_event("notice", knowledge.note)
            try:
                from bll.knowledge.knowledge_log import record as record_knowledge

                record_knowledge(feature="chat", included=knowledge.included,
                                 omitted=knowledge.omitted, chars=knowledge.chars,
                                 budget=knowledge.budget, rules=knowledge.rules,
                                 note=knowledge.note, probe_hits=knowledge.probe_hits)
            except Exception:  # noqa: BLE001 - 记账绝不能拦住对话
                pass

        messages: list[dict] = [{"role": "system", "content": prompt}]
        for turn in history:
            messages.append({"role": turn["role"], "content": turn["content"]})
        files = [dict(f) for f in (context_files or []) if isinstance(f, dict) and f.get("file_id")]
        if files:
            # 刚放进来的那几份**摆在用户这句话前面**，模型一眼看得到；不存历史（见 docstring）
            messages.append({"role": "system", "content": context_files_note(files)})
        reference = _reference_note(user_text)
        if reference:
            # 按这句话从参考资料（国标、作业指导书）里检索出的几段，带出处（2026-09-30 第二期）。
            # 不存历史：下一轮按下一句话重新找
            messages.append({"role": "system", "content": reference})
        messages.append({"role": "user", "content": user_text})

        user_turn_id = self._save_turn(session_id, "user", user_text)
        state = TurnState(session_id=session_id, messages=messages,
                          db_path=self._db_path, mode=mode,
                          user_turn_id=user_turn_id, user_text=user_text,
                          context_files=files)
        return self._loop(state, on_event)

    def resume(self, state: TurnState, approved: bool = True, on_event=None, *,
               result: str | None = None) -> TurnState | None:
        """挂起状态的回程。两种挂起共用这一个入口：

        - **确认卡片**（awaiting_kind="confirm"）：`approved=True` 执行队首写操作，
          否则替模型收到「用户取消」。
        - **界面动作**（awaiting_kind="ui_action"）：`result` 传 UI 在主线程里执行
          后返回的**中文人话**（如「已打开核对页并定位到 8 条错误」），当作工具
          结果回灌给模型——模型据此才知道自己干成了什么。

        位置参数顺序保持 `(state, approved, on_event)` 不动：`svc.resume(state, True, ev)`
        这种既有调用一字不用改。
        """
        if not state.awaiting or not state.queue:
            return None
        with self._turn_scope():
            return self._resume(state, approved, on_event, result)

    def _resume(self, state: TurnState, approved: bool, on_event,
                result: str | None) -> TurnState | None:
        call = state.queue[0]

        if state.awaiting_kind == "ui_action":
            said = (result or "").strip() or "界面动作已执行，但没拿到结果说明。"
            state.tool_trace.append({"name": call.name, "arguments": call.arguments,
                                     "result": said})
            on_event("tool_result", {"name": call.name, "result": said})
            tool_result = said
        elif approved:
            spec = TOOLS.get(call.name)
            if spec is not None and spec.surface == "ui":
                # 会改数据的界面动作：确认过了，现在才抛给 UI 去执行
                state.awaiting = True
                return self._suspend_for_ui(state, call, spec, on_event)
            tool_result = self._exec_tool(call, on_event, state)
        else:
            tool_result = "用户取消了该操作，未执行。"
            state.tool_trace.append({"name": call.name, "arguments": call.arguments,
                                     "result": tool_result, "cancelled": True})
            on_event("tool_result", {"name": call.name, "result": tool_result,
                                     "cancelled": True})

        state.messages.append({"role": "tool", "tool_call_id": call.call_id,
                               "content": tool_result})
        state.queue.pop(0)
        state.awaiting = False
        state.awaiting_kind = ""
        return self._loop(state, on_event)

    def _suspend_for_ui(self, state: TurnState, call: ToolCall, spec,
                        on_event) -> TurnState:
        """确认通过后，把界面动作抛出去并继续挂起等结果。"""
        self._emit_ui_action(state, call, spec, on_event)
        return state

    # ---- 内部循环 ----

    def _loop(self, state: TurnState, on_event) -> TurnState | None:
        while True:
            if not self._process_queue(state, on_event):
                state.awaiting = True
                return state  # 等确认
            if state.rounds >= _MAX_TOOL_ROUNDS:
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
            route = pick_route(state.user_text, mode=state.mode, rounds=state.rounds,
                               tools_used=_tools_used(state.messages))
            import sys
            print(f"[route] 第{state.rounds}轮 {route.profile}"
                  f" model={route.model or '(配置缺省)'} 因为={route.why}",
                  file=sys.stderr, flush=True)
            if route.degraded and state.rounds == 1:
                # 口径同上面的提示词兜底：降级了就说一声，别让它静默
                # （分流口径没读进来时全部问题都会走强模型，贵但不会答错）
                # （2026-09-28 铁律 12：只说原因与这一轮怎么走的，「请检查那份配置」删）
                on_event("notice", "分流口径没读进来（config/ai_routing.yaml 里四个判据一个都没配），"
                                   "这一轮按长难问题走强模型。")
            try:
                result: ChatResult = chat(
                    state.messages,
                    cfg=self._cfg,
                    tools=tool_schemas(state.mode),
                    stream_cb=_emit,
                    should_stop=self._should_stop,
                    model=route.model,
                )
            except LlmError as e:
                on_event("error", str(e))
                self._finish(state, f"（模型调用失败：{e}）")
                return None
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
                continue
            # 净化一次再交付：提示词管不住的 emoji/Markdown 由代码兜住
            # （UI 纯文字铁律；只去格式记号，不改文字与数字）
            final = sanitize_reply(result.content) or "（模型没有返回内容）"
            on_event("done", final)
            said = _unseen_standards_note(final, state.messages)
            if said:
                on_event("notice", said)
            self._finish(state, final)
            return None

    def _process_queue(self, state: TurnState, on_event) -> bool:
        """执行队列里的工具调用。需要挂起时返回 False。

        二维分级（surface × readonly）——**这张表是闸门，别简化**：

        | surface | readonly | 行为 |
        |---|---|---|
        | data | True  | 当场执行 |
        | data | False | 弹确认卡片，用户点确认才执行（铁律 2） |
        | ui   | True  | 纯导航（切页/定位/聚焦）→ 直接抛 ui_action，不弹卡 |
        | ui   | False | 改数据或产文件的界面动作 → **仍先弹确认卡片** |

        最后一行是关键：没有它，AI 只要把写操作包装成「界面动作」就能绕过确认
        闸门，铁律 2 就漏了。
        """
        while state.queue:
            call = state.queue[0]
            spec = TOOLS.get(call.name)
            if spec is None:
                result = f"没有叫「{call.name}」的工具"
                state.tool_trace.append({"name": call.name, "arguments": call.arguments,
                                         "result": result})
            elif (deny := _deny_reason(spec, state)):
                # 权限闸门（第 13 条的两级权限）：**拦在弹确认卡片之前**——
                # 否则用户会确认一个根本执行不了的操作。拒绝原因当工具结果
                # 回灌给模型，让它改说人话而不是反复重试。
                result = deny
                state.tool_trace.append({"name": call.name, "arguments": call.arguments,
                                         "result": result, "denied": True})
                on_event("tool_result", {"name": call.name, "result": result,
                                         "cancelled": True})
            elif spec.surface == "ui":
                if not spec.readonly:
                    # 会改数据的界面动作：先过确认闸门，确认后才走 ui_action
                    state.awaiting_kind = "confirm"
                    on_event("confirm_required", {
                        "name": call.name,
                        "description": spec.description,
                        "arguments": _pretty_args(call.arguments),
                        # state 随事件一起送出，见 _emit_ui_action 的口径说明
                        "state": state,
                    })
                    return False
                self._emit_ui_action(state, call, spec, on_event)
                return False
            elif spec.readonly:
                on_event("tool_call", {"name": call.name, "arguments": call.arguments,
                                       "readonly": True})
                result = self._exec_tool(call, on_event, state)
            else:
                state.awaiting_kind = "confirm"
                on_event("confirm_required", {
                    "name": call.name,
                    # 参数里只有 `file_id: 37` 时人看不出是哪份表，把文件名一起摆到卡上
                    # （铁律 2「参数原值回显」的本意是让人看得懂自己在确认什么）
                    "description": spec.description + self._file_arg_note(call.arguments),
                    "arguments": _pretty_args(call.arguments),
                    "state": state,
                })
                return False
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
        on_event("tool_call", {"name": call.name, "arguments": call.arguments,
                               "readonly": spec.readonly})
        on_event("ui_action", {
            "action": spec.ui_action,
            "name": call.name,
            "arguments": _parse_args(call.arguments),
            "state": state,
        })

    def _exec_tool(self, call: ToolCall, on_event, state: TurnState | None = None) -> str:
        try:
            args = json.loads(call.arguments) if call.arguments.strip() else {}
            if not isinstance(args, dict):
                args = {}
        except ValueError:
            return "工具参数不是合法 JSON，请重试并给出正确的参数"
        spec = TOOLS[call.name]
        # 第二道权限闸门：这里是 handler 唯一的调用口，哪条路进来都拦得住
        if state is not None:
            deny = _deny_reason(spec, state)
            if deny:
                return deny
        # **连接要开在 try 里面**：`db.connect()` 连不上公司数据库时抛 DbUnavailable，
        # 原先它开在 try 外面，于是这个异常穿透整个工具循环、把一轮对话整个打断，
        # 用户只看到一句「对话处理出错了」。现在把中文原因当工具结果回灌给模型，
        # 模型据此对用户说实话（铁律 3：连不上就说连不上，不许拿空库装没事）。
        conn = None
        ctx = None
        turn = self._turn()
        try:
            # 一轮里拿这一轮那条（闲久了先探活，断了重连——连不上照旧抛 DbUnavailable，落到下面那句）
            conn = turn.get() if turn is not None else self._connect()
            if getattr(spec, "needs_ctx", False):
                from bll.ai.tools import ToolContext

                ctx = ToolContext(
                    session_id=state.session_id if state else 0,
                    mode=state.mode if state else "normal",
                    source_ref=(f"session:{state.session_id}/turn:{state.user_turn_id}"
                                if state else ""),
                    should_stop=self._should_stop,
                    context_files=list(getattr(state, "context_files", []) or []))
                result = spec.handler(conn, args, ctx)
            else:
                result = spec.handler(conn, args)
        except DbUnavailable as e:
            import sys
            print(f"[tool] {call.name} 连库失败: {e!r}", file=sys.stderr, flush=True)
            result = (f"这个工具要读数据库，但现在读不了：{e} "
                      "请如实把这句话转达给用户，不要拿「库里没有」当答案。")
        except Exception as e:  # noqa: BLE001 - 工具内部错误给模型可读文案，细节进日志
            import sys
            print(f"[tool] {call.name} 执行异常: {e!r}", file=sys.stderr, flush=True)
            result = f"工具执行出错（{call.name}），请换个方式或稍后再试"
        finally:
            if conn is not None:
                if turn is not None:
                    # 不关、回滚：工具没提交的照旧作废（同原先关连接），出错留下的半截
                    # 不会被后面存回答那一下顺手提交
                    turn.settle()
                else:
                    conn.close()
        if on_event is not None:
            # **产出的文件要真的送到用户手里**（2026-09-20）：工具结果里写一句
            # 「已导出到 X」而人打不开，等于没交付。转格式那条把产物挂在 ctx.outputs 上，
            # 这里翻成 file_ready 事件，对话页摆一张点得开的卡片。
            for item in list(getattr(ctx, "outputs", None) or []):
                on_event("file_ready", dict(item))
            # 工具条原先永远停在「进行中」：`_process_queue` 发了 tool_call 就没有下文，
            # 而 ToolStrip 的「展开看结果」本来就是为「这个数是查来的还是编的」设计的
            # （见 ui/widgets/chat_bubbles.ToolStrip）。写操作那条更要紧——确认卡点完
            # 只显示「执行中…」，干成没干成一个字都没有。
            on_event("tool_result", {"name": call.name, "result": result})
        return result

    def _finish(self, state: TurnState, final: str) -> None:
        trace = state.tool_trace or _trace_from_messages(state.messages)
        self._save_turn(state.session_id, "assistant", final, trace)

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
    rows = conn.execute(
        "SELECT id, title, mode, updated_at FROM chat_sessions"
        " ORDER BY updated_at DESC, id DESC"
    ).fetchall()
    return [dict(r) for r in rows]


def _history(conn, session_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT role, content, tool_calls_json FROM chat_turns"
        " WHERE session_id = ? ORDER BY id",
        (session_id,),
    ).fetchall()
    return [dict(r) for r in rows]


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


def _deny_reason(spec, state: TurnState) -> str:
    """权限判定：这个工具在这轮会话里能不能用。能用返回空串。

    只看 `requires_mode`——工具自己声明「只有维护模式会话可用」，
    会话模式在 run_turn 开头从库里读死在 TurnState 上，本轮内不会变。
    """
    required = getattr(spec, "requires_mode", "")
    if required and required != state.mode:
        return (f"{spec.name} 只能在维护模式对话里用。请在「对话历史」里点"
                "「维护模式对话…」、输入维护口令新开一个对话再来改规矩；"
                "在普通对话里你可以用 skill_propose 先把问题记成待确认的提议。")
    # 维护权限（2026-09-29，按人按公司随令牌下发，判据在 bll/auth/caps.py）。这句是回灌给模型的，
    # 要它转告用户并改走提议那条路
    cap = getattr(spec, "requires_cap", "")
    if cap:
        from bll.auth import caps

        if not caps.has(cap):
            return (f"{caps.denied_said(cap)}，{spec.name} 做不了。可以用 kb_page_propose / kb_add / "
                    "skill_propose / add_remark_template 把想改的记成待确认的提议，等有权限的人确认。")
    return ""


def _parse_args(arguments: str) -> dict:
    """工具参数 → dict（解析不出就给空 dict，绝不猜内容）。"""
    try:
        obj = json.loads(arguments) if arguments.strip() else {}
    except ValueError:
        return {}
    return obj if isinstance(obj, dict) else {}


def _pretty_args(arguments: str) -> str:
    """工具参数 → 确认卡片上的原值回显（解析失败原样给，不遮不改）。"""
    try:
        obj = json.loads(arguments)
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


def _trace_from_messages(messages: list[dict]) -> list[dict]:
    """从消息序列提取本轮工具调用留痕（assistant.tool_calls + tool 结果配对）。"""
    results: dict[str, str] = {}
    for m in messages:
        if m.get("role") == "tool":
            results[str(m.get("tool_call_id"))] = str(m.get("content") or "")
    trace: list[dict] = []
    for m in snapshot_messages(messages):
        if m.get("role") != "assistant":
            continue
        for c in m.get("tool_calls") or []:
            fn = c.get("function") or {}
            trace.append({
                "name": fn.get("name"), "arguments": fn.get("arguments"),
                "result": results.get(str(c.get("id")), ""),
            })
    return trace
