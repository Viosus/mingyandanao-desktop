"""订单助手：一题点了没过去时，说清问题在哪、给出解决办法（2026-12-13）。

由来
----
用户 2026-12-13 报：「订单助手在产品的页面点了确定但是陷入了轮回，同一个界面出不去了，怀疑有好几个页面都有相同问题」；又说
「所有的页面轮回问题无非是程序本身bug或者是信息缺少，会话有义务让用户知道问题在哪里，并且给出解决方案」。

查下来「轮回」有两种：程序的毛病（录进 ERP 那一步新建产品建不成又回到产品那一题、照旧摆「新建产品」；点了「录进 ERP」后台还在录，
卡上马上又摆回「录进 ERP？」）——那几处在 `erp_ask.py` / `ErpPushFlow` 里改掉了；另一种是**这一下确实没做成**（「其他」写的名字
ERP 里没有、录进 ERP 没录成、合同没填成、写库出错），原先原因只写在输入框下面那一行提示里，卡上那一题原样摆着，看着就是点了没反应。

现在：控制器（`activity/order_assist_controller.py`）每点一下记一笔 `Attempt`（点的是哪一题、点了什么、那一下交回的那一句、
改没改、在不在后台做）；卡上摆的那一题若还是**同一样**（`flow.slot_of`：同一项 / 录进 ERP 的同一题 / 同一个动作），就照这一笔
`explain` 出一块 `Stuck`：题头「这一题没过去」、问题在哪（一句原因）、问题出在哪一头（写的对不上 / 缺资料 / 程序没做成，说得出才摆）、
几颗能接着点的键（`Fix`）——卡上那一题下面摆这一块，对话里也记一行（`line`）。这一样不再出现了（答成了）那一笔就扔掉。

几样口径：
- **原因只取程序手上的事实**：那一下交回的那一句（`said`）、写进去之后这一项此刻的状态（审单详情那一行）、合同没填成的原因；
  都没有才说「点了「X」，这一题照旧在这儿。」并标「程序没做成」（写进去了、题却没动，那就是程序的事）。不问模型。
- **办法都是真干活的键**：换成 ERP 里名字相近的那一项（那一下交回的 `fixes`）、新建、打开录进 ERP 窗、看审单详情、这一单不算缺、
  再试一次、存 ERP 账号、看合同预览、重新写、问明言AI（替人把这一题与原因发给明言AI）；「跳过」卡上本来就有，不再摆一颗，对话那一行里说。
- 在后台做的（读 ERP、录进 ERP、填写合同）**做着的时候不算没过去**（卡上摆着「正在…」那一句）；做完了回到同一题才算。

零 Qt、不连库；字都在 `text.py`。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from bll.order_assist import flow as F
from bll.order_assist import text as T

#: 问题出在哪一头
CAUSE_INPUT = "input"         # 写的 / 挑的对不上（ERP 里没有这个名字、不是一个数）
CAUSE_INFO = "info"           # 缺资料（合同上没写、ERP 里没有能照着建的、这台电脑没存 ERP 账号）
CAUSE_PROGRAM = "program"     # 程序没做成（写库出错、读 ERP 出错、写进去了题却没动）

#: 办法做什么
DO_ANSWER = "answer"          # 照 `key` 再答这一题（换成相近的那一项、新建）
DO_OTHER = "other"            # 打开「其他」那一格重新写（只在卡上）
DO_WINDOW = "window"          # 打开录进 ERP 窗（人在卡上答过的都带过去）
DO_INBOX = "inbox"            # 资源页切到「审单详情」、选中这一项
DO_EXCUSE = "excuse"          # 这一单不算缺…
DO_RETRY = "retry"            # 照上一次点的再来一次
DO_ERP_ACCOUNT = "erp_account"  # 设置页「账号」那一组（存 ERP 账号）
DO_PREVIEW = "preview"        # 资源页切到「文件」页签看合同预览
DO_ASK_AI = "ask_ai"          # 替人把这一题与原因发给明言AI


@dataclass
class Fix:
    do: str
    label: str
    key: str = ""


@dataclass
class Attempt:
    """人在卡上点过的一下（控制器记，按 `slot` 一样一笔）。"""
    qid: str
    slot: tuple
    title: str
    shown: str                 # 人点的那一个（选项名 / 写的字 / 动作名）
    key: str = ""
    text: str = ""
    said: str = ""             # 那一下交回的那一句（结果或原因）；在后台做的由做完那一句换上
    changed: bool = False      # 写进去了没有（审单详情那一行变了、ERP 那一份改了）
    pending: bool = False      # 在后台做（读 ERP、录进 ERP、填写合同）
    cause: str = ""
    fixes: list = field(default_factory=list)     # [(选项键, 名字)]：那一下交回的几样（录进 ERP 那一步）
    recorded: bool = False     # 「没过去」那一行记进对话没有（一笔只记一次）


@dataclass
class Stuck:
    slot: tuple
    why: str
    cause: str = ""
    fixes: list = field(default_factory=list)      # list[Fix]

    @property
    def cause_name(self) -> str:
        return T.CAUSE_NAMES.get(self.cause, "")


def _clean(text) -> str:
    return " ".join(str(text or "").split())


def _sentence(text) -> str:
    """一句话收尾带句号（原因那一句、对话那一行里接得上）。"""
    t = _clean(text).rstrip("。；;，,")
    return f"{t}。" if t else ""


def _failed(said: str) -> bool:
    """那一下交回的那一句是不是「没做成」：成了的那几句以「已」开头（已记下 / 已确认 / 已标 / 已复制…）或是正在做。"""
    s = _clean(said)
    return bool(s) and not s.startswith(("已", "正在", "追问清单已"))


def explain(att: Attempt, q: F.Question, *, row=None, facts=None, erp_open: bool = False) -> Stuck:
    """这一笔点过的、而卡上摆的还是同一样（`flow.slot_of(q) == att.slot`）：问题在哪、出在哪一头、能接着点哪几样。
    `row`：审单详情这一项此刻那一行（项的题）；`facts`：资源页交来的文件夹事实（填写合同没成的原因）；
    `erp_open`：这一单录进 ERP 那一份还等着问（能「打开录进 ERP 窗」）。"""
    kind = att.slot[0] if att.slot else ""
    said = _clean(att.said)
    why, cause = "", att.cause
    if kind == "item":
        if att.changed and row is not None:
            from bll.inbox.checklist import STATUS_ZH

            status = STATUS_ZH.get(row.status, row.status)
            note = _clean(getattr(row, "note", ""))
            why = T.STUCK_STILL.format(shown=att.shown, label=q.item_label or att.title,
                                       status=f"{status}：{note}" if note else status)
            cause = cause or (CAUSE_INFO if row.status == "conflict" else CAUSE_PROGRAM)
        elif _failed(said):
            why, cause = said, cause or CAUSE_PROGRAM
    elif kind == "act" and att.slot[1:] == (F.STEP_CONTRACT,) and facts is not None \
            and str(getattr(facts, "draft", "")) == "failed":
        why = T.FILL_FAILED.format(why=_clean(getattr(facts, "draft_why", "")) or T.NOT_PROVIDED)
    elif _failed(said):
        why = said
        if not cause and kind == "act" and "ERP 账号" in said:
            cause = CAUSE_INFO
    if not why:
        why = T.STUCK_LOST.format(shown=att.shown) if att.pending else T.STUCK_SAME.format(shown=att.shown)
        cause = CAUSE_PROGRAM
    return Stuck(slot=att.slot, why=_sentence(why), cause=cause, fixes=_fixes(att, q, kind, why, erp_open))


def _fixes(att: Attempt, q: F.Question, kind: str, why: str, erp_open: bool) -> list:
    out: list[Fix] = []
    if kind == "erp":
        own = {o.key for o in q.options}
        for key, label in att.fixes or ():
            # 那一下交回的几样（ERP 里名字相近的、新建一个）：这一题还认得的才摆
            if key in own or key.startswith(("it:", "c:", "v:", "ly:")):
                out.append(Fix(DO_ANSWER, str(label), key=str(key)))
        if att.cause == CAUSE_INPUT and q.other:
            out.append(Fix(DO_OTHER, T.FIX_OTHER))
        if erp_open:
            out.append(Fix(DO_WINDOW, T.FIX_WINDOW))
    elif kind == "item":
        out.append(Fix(DO_INBOX, T.FIX_INBOX))
        if any(o.do == F.DO_EXCUSE for o in q.options):
            out.append(Fix(DO_EXCUSE, T.FIX_EXCUSE))
    elif kind in ("act", "ask"):
        if "ERP 账号" in why:
            out.append(Fix(DO_ERP_ACCOUNT, T.FIX_ERP_ACCOUNT))
        if att.slot[1:] == (F.STEP_CONTRACT,):
            out.append(Fix(DO_PREVIEW, T.FIX_PREVIEW))
        out.append(Fix(DO_RETRY, T.FIX_RETRY))
    out.append(Fix(DO_ASK_AI, T.FIX_ASK_AI))
    seen, uniq = set(), []
    for f in out:
        k = (f.do, f.key, f.label)
        if k not in seen:
            seen.add(k)
            uniq.append(f)
    return uniq


def line(stuck: Stuck, title: str) -> str:
    """对话里记的那一行（不带「订单助手：」）：「〈题〉」没过去：原因；可以：几样（最后一样是跳过这一题）。"""
    labels = [f.label for f in stuck.fixes if f.do not in (DO_OTHER,)] + [T.FIX_SKIP]
    head = T.STUCK_LINE.format(title=_clean(title).rstrip("？?"), why=stuck.why)
    return f"{head}{T.STUCK_LINE_FIXES.format(fixes='、'.join(dict.fromkeys(labels)))}"


def is_stuck_line(text) -> bool:
    """对话里这一行是不是「没过去」那一行（摆成另一种字色）。"""
    return T.STUCK_MARK in str(text or "")


def ask_ai_text(att: Attempt, stuck: Stuck, title: str = "") -> str:
    """「问明言AI」替人发出去的那一句：哪一题（缺省是点的那一题；卡上此刻摆的那一题给了就用它）、点了什么、程序说的原因。"""
    return T.ASK_AI_LINE.format(title=_clean(title or att.title).rstrip("？?"), shown=att.shown, why=stuck.why)
