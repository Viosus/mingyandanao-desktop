"""明言AI 的任务：一件要跑到底的活，有身份、有步骤、断了能接上（2026-11-08，agent 层第 1 步）。

由来：用户问「我们现在的项目可以定义为 agent 嘛？」，答复里点名的第一样缺的东西——「优化转换规则」一跑十几分钟，
断线那一轮查过的草稿就得重写，因为任务只活在一次对话里（`bll/rules/optimize.Task` 存在本机 `session_files`，
查过的草稿只在 `ChatService._checked_drafts` 内存里），没有自己的状态。用户拍板「你直接做吧」。

一件任务是什么
--------------
`Task`：这个对话（`session_id`）在跑哪一种活（`kind` = 工作模式的 key）、目标（用户开头那句话）、步骤清单
（`Step`：名字 + 「调了这几个工具就算做了这一步」）、每一步做成没有与最后一次的结果摘要、最近几次工具调用的账（`log`）、
这一种活自己的状态（`state`：`optimize` = 改哪几类 / 临时信息；`checked` = `skill_check` 查过的草稿指纹）、跑了几轮。
**步骤由程序预设**（`PLANS`，按工作模式），不让模型自己拟计划——用户那一步的原话是「顺序写死在提示词里，模型只填空」；
模型每一轮看到的是 `note()` 拼的那一段：哪几步做了、结果是什么、哪几步还没，做成的别重做。

存哪
----
`form_drafts` 一个对话一行：`form_key = "agent-task:s<session_id>"`、`order_id` 空、`title` = 任务名、`values_json` = 整件任务。
零 DDL（同人建的工作模式 `chat-mode:`、外协 `outsource-share:` 那几样的办法）：老版本按自己认得的 form_key 读，看不见这几行；
公司库上 `erpf_app` 没有建表权，另建一张表就得等管理员、全体同一天升级（规则中心那次的代价）。前缀里不用下划线（MySQL 的 LIKE）。
对话删了任务一起删（`forget`，`chat_service.delete_session_rows` 调）。

怎么接上（`bll/ai/chat_service.py`）
----------------------------------
- `_run_turn` 开头：这个对话有任务就读出来；没有而工作模式要记任务（`tasked`）就建一件（目标 = 用户这句话）。
  读出来之后把 `state["checked"]` 灌回 `_checked_for(session)`——「交的是不是查过的那一份」那道闸从此跨重启、跨机器成立；
  `state["optimize"]` 里有的就是这个对话的「优化转换规则」任务（本机 `session_files` 那一份只剩老对话的退路）。
- 每一次工具调用之后 `record_tool`：对上哪一步、做成没有（被拦 / 取消的不算）、结果前几十个字；`skill_check` 之后把查过的草稿指纹
  存进 `state["checked"]`。
- 答完 `record_answer`：步骤都做了就标 done。
- 每一轮摆 `note()` 那一段在用户那句话前面（不存历史）。

纯 bll、只用标准库；连接由调用方给。存不进去只进 stderr——任务没存下最多回到「模型自己从历史里推」，不拦对话。
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field

#: `form_drafts.form_key` 的前缀（见文件头：不许有下划线）
FORM_PREFIX = "agent-task:"
STATUS_RUNNING = "running"
STATUS_DONE = "done"
#: 账最多留几条（新的留着）
LOG_KEEP = 40
#: 结果摘要最多几个字
SAID_MAX = 160
#: 目标最多几个字
GOAL_MAX = 400

#: 哪几种工作模式要记任务（`bll/ai/work_modes` 的 key）。2026-12-15 加「创建助手」：问到哪一步了，断了接着问
TASKED_MODES = ("rule_learn", "plant", "kb_guide", "agent_build")
#: 助手自己跑出来的对话（2026-12-15，`bll/agent/autorun.py`）：任务由跑之前那一下建（`ChatService.start_task`），
#: state 记着是哪个触发、哪一次、交了哪几份文件；停在确认卡上时整轮挂起存在 `state["parked"]`（`ChatService.park`）
AUTORUN = "autorun"
#: 订单助手（2026-12-12 用户第 3 条，`bll/order_assist/flow.py`）：任务由进订单助手那一下建（`ChatService.start_task`，
#: state 记着哪一单、跳过了哪几题、复制过追问没有），**不在第一轮里自动建**（不在 `TASKED_MODES` 里：没有那一单就没有这件任务）；
#: 步骤是程序照这一单的阶段现排的，不在 `PLANS` 里——`note()` 只交他跳过了哪几题，别的在环境快照那一段里
ORDER_FLOW = "order_flow"

#: 预设的步骤：工作模式 → ((键, 名字, 调了哪几个工具算做了), …)。tools 空 = 模型自己动脑子那一步（起草），
#: 后面有一步做了它就算做了（起草完才试得了转）
PLANS: dict[str, tuple[tuple[str, str, tuple[str, ...]], ...]] = {
    "rule_learn": (
        ("files", "分清几份文件各是哪一份、要读的先读出来",
         ("read_file", "convert_file", "excel_read", "recent_files", "order_files")),
        ("diff", "contract_diff 逐格对照员工那份与转出的那份（没有转出的先 rule_trial 照现有规则转一份）",
         ("contract_diff",)),
        ("draft", "差异分四类摆给用户，照员工的写法起草规则（示例写空位）", ()),
        ("trial", "rule_trial 按草稿试转、拿样本回归", ("rule_trial",)),
        ("check", "skill_check 体检草稿", ("skill_check",)),
        ("propose", "skill_propose 交规则", ("skill_propose",)),
        ("sample", "问用户要不要把这一单存成规则样本", ("rule_sample_add",)),
    ),
    # 2026-11-15「填设备参数」：答案记在公司知识那一页里，任务只记问到了哪一步（今天答几题、明天接着答）
    "plant": (
        ("read", "plant_params 看哪几格还没填（知识库里写了的不再问）", ("plant_params",)),
        ("ask", "先问第一批（设备清单、平钢化炉、夹胶、中空、Low-E、单片最重、3C 证书），回答攒几题用 plant_answer 记",
         ("plant_answer",)),
        ("confirm", "把记下的数念一遍请用户确认（plant_params only_missing=false；只念一遍，他说对就接着回测）", ()),
        ("backtest", "plant_backtest 拿做完的单子回测，判成外协、要确认的逐条问是填错了还是本来就外协", ("plant_backtest",)),
    ),
    # 2026-12-15「创建助手」：先后只是给断了接着问用的，不限死——他一开始就把事说清了、拖了文件进来，直接跳到起草
    "agent_build": (
        ("job", "问清要它干什么：哪一件活、什么时候干、交出什么、哪几处必须问他（一次问一件，能列答案的用 ask_choices）",
         ("agent_catalog",)),
        ("sample", "看一份他平常处理的文件或做过的例子（没有就跳过）", ("read_file", "convert_file", "excel_read")),
        ("save", "照他的话写好指令、挑好组、起名，念给他听，他说对了 agent_save 存下", ("agent_save",)),
        ("run", "问要不要它自己跑（agent_trigger_set），再用 assistant_offer 摆启用卡请他拿真文件试",
         ("agent_trigger_set", "assistant_offer")),
    ),
    # 2026-11-22「知识库引导」：哪一类有了、哪一类厂里说没有，记在知识库与引导自己那一行里（公司共享），
    # 任务只记这个对话走到了哪一步（今天放几类、明天接着放）
    "kb_guide": (
        ("status", "kb_guide_status 看哪几类已经有了、哪几类还没有", ("kb_guide_status",)),
        ("first", "先问第一批：一次问一两类，有文件的请他拖进对话、kb_guide_put 放进那一类；没有成文的问几句记成一页；"
                  "厂里没有或以后再说的 kb_guide_mark 记",
         ("kb_guide_put", "kb_guide_mark")),
        ("second", "第一批问完再问第二批（他说先到这儿就停）", ()),
        ("wrap", "kb_guide_status 再看一遍，把这次放了什么、还缺什么念给他", ()),
    ),
}


@dataclass
class Step:
    key: str
    name: str
    tools: tuple = ()
    done: bool = False
    #: 最后一次做这一步的结果摘要（工具结果的前几十个字）
    said: str = ""

    def to_dict(self) -> dict:
        return {"key": self.key, "name": self.name, "tools": list(self.tools), "done": self.done, "said": self.said}


@dataclass
class Task:
    session_id: int
    kind: str
    title: str = ""
    goal: str = ""
    owner: str = ""
    status: str = STATUS_RUNNING
    steps: list = field(default_factory=list)      # list[Step]
    log: list = field(default_factory=list)        # [{"at", "tool", "ok", "said"}]
    state: dict = field(default_factory=dict)
    turns: int = 0
    created_at: str = ""
    updated_at: str = ""
    db_id: int | None = None

    # ---- 读法
    @property
    def done(self) -> bool:
        return self.status == STATUS_DONE

    def step(self, key: str) -> Step | None:
        return next((s for s in self.steps if s.key == key), None)

    def checked(self) -> set:
        """这个对话里 `skill_check` 查过的草稿指纹（`bll/rules/assistant.draft_key`）。"""
        raw = self.state.get("checked")
        return {str(x) for x in raw} if isinstance(raw, (list, tuple, set)) else set()

    def to_dict(self) -> dict:
        return {"kind": self.kind, "title": self.title, "goal": self.goal, "owner": self.owner,
                "status": self.status, "steps": [s.to_dict() for s in self.steps], "log": list(self.log),
                "state": dict(self.state), "turns": int(self.turns),
                "created_at": self.created_at, "updated_at": self.updated_at}


# ---------------------------------------------------------------- 造 / 读 / 存

def tasked(kind: str) -> bool:
    """这种工作模式要不要记任务。"""
    return str(kind or "") in TASKED_MODES


def form_key(session_id) -> str:
    return f"{FORM_PREFIX}s{int(session_id)}"


def plan_for(kind: str) -> list[Step]:
    return [Step(key=k, name=n, tools=tuple(t)) for k, n, t in PLANS.get(str(kind or ""), ())]


def make(session_id, kind: str, *, title: str = "", goal: str = "", owner: str = "", state: dict | None = None) -> Task:
    from bll import clock

    now = clock.now_str()
    return Task(session_id=int(session_id), kind=str(kind or ""), title=str(title or "").strip()[:60],
                goal=str(goal or "").strip()[:GOAL_MAX], owner=str(owner or ""), steps=plan_for(kind),
                state=dict(state or {}), created_at=now, updated_at=now)


def from_row(session_id, row) -> Task | None:
    """`form_drafts` 那一行 → Task；坏了回 None（坏了 = 这个对话没有任务，别让一行坏数据拦住对话）。"""
    try:
        raw = json.loads(row["values_json"] or "{}")
    except (TypeError, ValueError, KeyError):
        return None
    if not isinstance(raw, dict) or not raw.get("kind"):
        return None
    steps = []
    for s in raw.get("steps") or []:
        if not isinstance(s, dict) or not s.get("key"):
            continue
        steps.append(Step(key=str(s["key"]), name=str(s.get("name") or ""), tools=tuple(str(t) for t in s.get("tools") or ()),
                          done=bool(s.get("done")), said=str(s.get("said") or "")))
    try:
        turns = int(raw.get("turns") or 0)
    except (TypeError, ValueError):
        turns = 0
    return Task(session_id=int(session_id), kind=str(raw["kind"]), title=str(raw.get("title") or row["title"] or ""),
                goal=str(raw.get("goal") or ""), owner=str(raw.get("owner") or ""),
                status=str(raw.get("status") or STATUS_RUNNING), steps=steps,
                log=[dict(x) for x in raw.get("log") or [] if isinstance(x, dict)],
                state=dict(raw.get("state") or {}) if isinstance(raw.get("state"), dict) else {}, turns=turns,
                created_at=str(raw.get("created_at") or ""), updated_at=str(raw.get("updated_at") or ""),
                db_id=int(row["id"]))


def load(conn, session_id) -> Task | None:
    """这个对话的任务；没有回 None。"""
    try:
        sid = int(session_id)
    except (TypeError, ValueError):
        return None
    row = conn.execute("SELECT id, title, values_json FROM form_drafts WHERE form_key = ? AND order_id IS NULL",
                       (form_key(sid),)).fetchone()
    return from_row(sid, row) if row is not None else None


def save(conn, task: Task) -> Task:
    """存（没有就插、有就改），自己提交。"""
    from bll import clock

    task.updated_at = clock.now_str()
    payload = json.dumps(task.to_dict(), ensure_ascii=False)
    key = form_key(task.session_id)
    if task.db_id is None:
        row = conn.execute("SELECT id FROM form_drafts WHERE form_key = ? AND order_id IS NULL", (key,)).fetchone()
        if row is not None:
            task.db_id = int(row["id"])
    if task.db_id is None:
        cur = conn.execute("INSERT INTO form_drafts(form_key, order_id, title, values_json, updated_at) VALUES(?,?,?,?,?)",
                           (key, None, task.title, payload, task.updated_at))
        task.db_id = int(cur.lastrowid)
    else:
        conn.execute("UPDATE form_drafts SET title = ?, values_json = ?, updated_at = ? WHERE id = ?",
                     (task.title, payload, task.updated_at, int(task.db_id)))
    conn.commit()
    return task


def ensure(conn, session_id, kind: str, *, title: str = "", goal: str = "", owner: str = "",
           state: dict | None = None) -> Task:
    """有就回那一件（给了新的 state 并进去并存），没有就建一件存下。"""
    task = load(conn, session_id)
    if task is None:
        return save(conn, make(session_id, kind, title=title, goal=goal, owner=owner, state=state))
    changed = False
    if state:
        task.state.update(state)
        changed = True
    if title and not task.title:
        task.title = str(title).strip()[:60]
        changed = True
    if goal and not task.goal:
        task.goal = str(goal).strip()[:GOAL_MAX]
        changed = True
    return save(conn, task) if changed else task


def forget(conn, session_id) -> None:
    """对话删了：任务一起删。**不提交**——调用方在自己的事务里（`delete_session_rows` 的 `with conn`）。"""
    try:
        conn.execute("DELETE FROM form_drafts WHERE form_key = ? AND order_id IS NULL", (form_key(int(session_id)),))
    except (TypeError, ValueError):
        return


# ---------------------------------------------------------------- 记账

def _short(text, limit: int = SAID_MAX) -> str:
    one = " ".join(str(text or "").split())
    return one if len(one) <= limit else one[:limit - 1] + "…"


def record_turn(task: Task, user_text: str) -> Task:
    """又来了一轮：轮数加一，目标空着的补上这一句。"""
    task.turns = int(task.turns or 0) + 1
    if not task.goal and str(user_text or "").strip():
        task.goal = str(user_text).strip()[:GOAL_MAX]
    if task.status == STATUS_DONE:
        task.status = STATUS_RUNNING          # 做完了人又接着说：任务接着跑
    return task


def record_tool(task: Task, name: str, result: str, *, ok: bool = True) -> Task:
    """一次工具调用：记进账；做成了就把对上的那一步（以及它前面模型自己动脑子的那几步）标成做了。"""
    from bll import clock

    said = _short(result)
    task.log.append({"at": clock.now_str(), "tool": str(name or ""), "ok": bool(ok), "said": said})
    if len(task.log) > LOG_KEEP:
        del task.log[:len(task.log) - LOG_KEEP]
    if not ok:
        return task
    for i, step in enumerate(task.steps):
        if name in step.tools:
            step.done = True
            step.said = said
            for earlier in task.steps[:i]:
                if not earlier.tools and not earlier.done:
                    earlier.done = True
            break
    return task


def record_checked(task: Task, checked) -> Task:
    """`skill_check` 查过的草稿指纹整份记下（跨重启、跨机器）。"""
    task.state["checked"] = sorted(str(x) for x in (checked or ()))[:200]
    return task


def record_answer(task: Task, final: str) -> Task:
    """模型答完一轮：账上记一句；步骤都做了就算任务做完。"""
    from bll import clock

    task.log.append({"at": clock.now_str(), "tool": "", "ok": True, "said": _short(final, 80)})
    if len(task.log) > LOG_KEEP:
        del task.log[:len(task.log) - LOG_KEEP]
    if task.steps and all(s.done for s in task.steps):
        task.status = STATUS_DONE
    return task


# ---------------------------------------------------------------- 给模型看的那一段

def note(task: Task) -> str:
    """每一轮摆在用户那句话前面的那条 system（只给模型看，不存历史）：这件任务到哪儿了。
    订单助手那一种只交他跳过了哪几题（没跳过回空串，调用方不摆）：步骤与眼前这一题在环境快照里。"""
    if task.kind == ORDER_FLOW:
        from bll.order_assist.flow import skipped_note

        return skipped_note(task.state)
    if task.kind == AUTORUN:
        return ""                    # 助手自己跑出来的对话（2026-12-15）：任务只记着是哪个触发、挂起的那一轮，不给模型看
    head = f"【任务 · {task.title or task.kind} · 第 {task.turns} 轮" + ("，上一轮已经做完" if task.done else "") + "】"
    lines = [head]
    if task.goal:
        lines.append("目标：" + _short(task.goal, 200))
    if task.steps:
        lines.append("步骤（照这个先后做；写着「做了」的别重做，接着做还没做的那一步）：")
        for i, s in enumerate(task.steps, 1):
            tail = f"：做了（{s.said}）" if s.done and s.said else ("：做了" if s.done else "：还没")
            lines.append(f"{i}. {s.name}{tail}")
    n = len(task.checked())
    if n:
        lines.append(f"skill_check 查过的草稿 {n} 份（一个字没改的直接 skill_propose 交，不用再查）。")
    recent = [x for x in task.log[-6:] if x.get("tool")]
    if recent:
        lines.append("最近几次工具调用：" + "；".join(
            f"{x['tool']}{'' if x.get('ok') else '（没成）'}：{_short(x.get('said'), 60)}" for x in recent))
    lines.append("这一段是系统照任务的记录写的，断线、重开对话之后照它接着跑，别从头再来一遍。")
    return "\n".join(lines)


def log_error(exc: BaseException, what: str) -> None:
    print(f"[agent] 任务{what}没成: {exc!r}", file=sys.stderr, flush=True)
