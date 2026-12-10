"""明言AI「优化转换规则」：给它人工做的那份和全部输入，它自己把转换规则改好（2026-11-01）。

用户原话：「在客户端版做一个功能：只要把人工做的正确格式的文件和所有的输入给到ai会话窗口，会话就会自行对转换规则进行优化。
这个功能带来的还有ai会话窗口的常用工具栏，平常收起为一个图标，点击可以展开。用户需要可以自行选择修改的规则的分类。」
问过的三条（都按推荐，别再问）：
- **规则的分类按单据分**：同「AI 规矩」里「版式」那一排勾选（都适用 / 加工承揽合同 / 订单 / 对账单 / 订货明细 / 图纸）。
  只勾了合同，AI 就不许改管着订单的规则，新规则也只管合同；勾了「都适用」= 转换规则哪一类都能改。
- **点「开始优化」那一下就算同意试转**：这个对话里照现有规则转一份、按草稿试转、样本回归（`rule_trial`）都不再弹确认卡片，
  AI 一路跑到交规则那一步；**交规则进规则库（`skill_propose` 等）、存样本照旧弹卡片**（铁律 2：进库的东西点了才算）。
  这是「AI 发起的写操作必须弹确认卡片」唯一的一处放行，只放 `CONSENTED` 里那几个工具、只在这种对话里。
- 常用工具栏先只放「优化转换规则」这一样（界面在 `ui/widgets/chat_tools_bar.py`）。

做法（**能判的程序判、判断交给模型、决定交给人**，铁律 1）——这里只放判据，一件业务逻辑都不重写：
- 对话照旧是「总结规则」那个工作模式（`work_modes.RULE_LEARN`：规则学习 / 知识库与规则 / 文件转换与表格三组开着、全程强模型），
  另外记一份**任务**（`Task`：改哪几类、临时信息），存在 `bll/ai/session_files` 那个对话那一条的 `task` 里（本机）；
  哪份是人工做的、哪几份是输入，记在文件名单那一行的 `role`（`ROLE_HUMAN` / `ROLE_INPUT`）。
  换一台电脑打开这个对话，任务不在——那就是一个普通的「总结规则」对话（试转照旧弹卡、不限分类），不会多出任何权限。
- `deny`：改规则的几个工具与 `rule_trial` 交来的参数，碰到这几类以外的规则就拦下（在 `chat_service` 弹卡之前与执行之前各一次）。
  改已有的那一条：它的「适用」要是转格式（勾了「都适用」时「都适用」的也算）、「版式」管的单据全在勾的这几类里；
  管着别的单据的（比如「各种单据」连订单对账单一起管）不许动——要改这几类的写法，另提一条只管这几类的。
- `fill_defaults`：新提的规则没写「用在哪」时按这个任务记（`feature=format`、`layout=勾的那几类`）；`rule_trial` 没写转成哪种单据时
  按勾的那几类里排在最前的那一种。**确认卡上摆的就是补过之后的参数**（参数原值回显，铁律 2）。
- `note`：每一轮摆在用户那句话前面的一条 system（只给模型看，不存历史）：哪份是人工做的、输入是哪几份、只许改哪几类、临时信息。
- `request_text`：点「开始优化」时替人发出去的那一句（上屏：人选的文件与分类，是数据）。

纯 bll、零 Qt；`deny` 读库只为认「改的是哪一条」。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: 任务的种类（`session_files` 里那一条 `task` 的 `kind`）
KIND = "rule_optimize"
#: 文件名单里那一行的角色：人工做的（员工开的、格式正确的那份）/ 输入（原件、料单、聊天截图…）
ROLE_HUMAN = "human"
ROLE_INPUT = "input"
#: 「开始优化」那一下就算同意了的写操作（见文件头第二条）：这种对话里不弹卡、直接跑
CONSENTED = ("rule_trial",)
#: 动规则的那几个工具：碰到这几类以外的规则就拦（`deny`）
_BY_IDS = ("skill_close", "skill_delete", "skill_reopen", "skill_confirm", "skill_reject")
#: 转换规则的「适用」
_FORMAT = "format"
#: 试转能转成的单据（同 `bll/rules/trial.LAYOUTS`）→ 规则版式里的那个词
_TRIAL_TO_LAYOUT = {"contract": "contract", "contract_flat": "contract", "order": "order",
                    "statement": "statement", "statement_plain": "statement", "detail": "detail"}
#: 勾的那几类 → 试转缺省转成哪种（按 `PICK_LAYOUTS` 的先后取第一种能转的）
_LAYOUT_TO_TRIAL = {"contract": "contract", "order": "order", "statement": "statement", "detail": "detail"}
#: 临时信息最多存多少字（多了截掉；它会随每一轮交给模型）
NOTES_MAX = 2000


@dataclass(frozen=True)
class Task:
    """一个「优化转换规则」对话的任务。`layouts` 是规则版式的写法（`model.norm_layout`）：`any` = 都适用。"""

    layouts: str = "contract"
    notes: str = ""

    def to_dict(self) -> dict:
        return {"kind": KIND, "layouts": self.layouts, "notes": self.notes}


def make(layouts, notes: str = "") -> Task:
    from bll.knowledge.model import norm_layout

    return Task(layouts=norm_layout(layouts or "any"), notes=str(notes or "").strip()[:NOTES_MAX])


def from_dict(raw) -> Task | None:
    """`session_files` 里存的那一条 → Task；不是这种任务、坏了都回 None（坏了 = 普通的「总结规则」对话）。"""
    if not isinstance(raw, dict) or raw.get("kind") != KIND:
        return None
    try:
        return make(raw.get("layouts"), str(raw.get("notes") or ""))
    except Exception:  # noqa: BLE001
        return None


def load(session_id) -> Task | None:
    from bll.ai import session_files

    return from_dict(session_files.load_task(session_id))


def save(session_id, task: Task) -> None:
    from bll.ai import session_files

    session_files.save_task(session_id, task.to_dict())


# ---------------------------------------------------------------- 可以改哪几类

def scope(task: Task) -> frozenset | None:
    """勾的那几类（规则版式的词）；None = 都适用（哪一类都能改）。"""
    from bll.knowledge.model import layout_set

    return layout_set(task.layouts)


def scope_zh(task: Task) -> str:
    from bll.knowledge.model import layout_zh

    return layout_zh(task.layouts)


#: 「开始优化」没开始的两种原因（电脑版对话页与网页版同一句，2026-11-02）
NO_HUMAN = "没有人工做的文件，没开始优化。"
NO_INPUT = "没有输入的文件，没开始优化。"


def session_title(task: Task) -> str:
    """开出来的那个对话叫什么（对话名最多 20 个字）。"""
    return f"优化转换规则（{scope_zh(task)}）"[:20]


def _features(task: Task) -> tuple[str, ...]:
    """这种对话里能改的规则的「适用」：转格式；勾了「都适用」时连「都适用」的规则也算（它也管着转格式）。"""
    return (_FORMAT, "any") if scope(task) is None else (_FORMAT,)


def _scope_problem(task: Task, feature: str, layout: str) -> str:
    """一条规则（或一份草稿）的「适用」「版式」落不落在这个任务里：落在里面回空串，否则回说明。"""
    from bll.knowledge.model import FEATURE_ZH, LAYOUT_ZH, PICK_LAYOUTS, layout_set

    feature = str(feature or "").strip() or "chat"
    if feature not in _features(task):
        return f"「适用」是{FEATURE_ZH.get(feature, feature)}，不是转格式"
    want = scope(task)
    if want is None:
        return ""
    got = layout_set(layout)
    if got is None:
        return "「版式」是都适用（连别的单据一起管）"
    if not got <= want:
        # 摊开说（「各种单据」= 合同、订单、对账单），人才看得出超在哪
        shown = "、".join(LAYOUT_ZH.get(k, k) for k in [*PICK_LAYOUTS, *sorted(got - set(PICK_LAYOUTS))] if k in got)
        return f"「版式」管着{shown}，超出了这几类"
    return ""


def page_problem(task: Task, page) -> str:
    """改 / 关 / 删 / 确认已有的这一条，落不落在这个任务里。"""
    from bll.knowledge.model import is_inbox_rule

    if is_inbox_rule(page):
        return "是收件规则，不是转换规则"
    return _scope_problem(task, getattr(page, "feature", ""), getattr(page, "layout", ""))


def trial_layout_problem(task: Task, layout: str) -> str:
    """试转转成的那种单据在不在勾的这几类里（只勾了图纸的：图纸规则在任何单据上都用得上，不拦）。"""
    want = scope(task)
    if want is None:
        return ""
    word = _TRIAL_TO_LAYOUT.get(str(layout or "").strip())
    if word is None:
        return ""                       # 认不出的版式交给 rule_trial 自己说
    if word in want or want <= frozenset({"drawing"}):
        return ""
    from bll.knowledge.model import LAYOUT_ZH

    return f"转成{LAYOUT_ZH.get(word, word)}不在这几类里"


def trial_layout(task: Task) -> str:
    """`rule_trial` 没写转成哪种单据时的缺省：勾的那几类里按「AI 规矩」那一排的先后第一种能转的；都适用 / 只有图纸 = 合同。"""
    from bll.knowledge.model import PICK_LAYOUTS

    want = scope(task)
    if want is None:
        return "contract"
    for key in PICK_LAYOUTS:
        if key in want and key in _LAYOUT_TO_TRIAL:
            return _LAYOUT_TO_TRIAL[key]
    return "contract"


#: 交规则、试转被拦时接在事实后面、**只给模型的**那半句（另提一条只管这几类的）。给人看的那一句不带它（`shown_part`）
_REFUSED_ADVICE = "要改这几类的写法，另提一条只管这几类的（不给 rule_id，feature 填 format）。"
#: 那一句里规则的内部写法（`rule:12「标题」` 的 `rule:12`）：给人看时去掉，只留标题
_REF_RE = re.compile(" ?[A-Za-z]+:[^ 「」，。：]*(?=「)")


def _refused(task: Task, what: str, why: str, *, verb: str = "交") -> str:
    """拦下来时回给模型的那一句：没做成什么、为什么（`verb`：交 / 动 / 试转）。交规则、试转被拦时多半句给模型的路：
    另提一条只管这几类的；关、删、确认已有的那一条被拦就只说不动它。"""
    head = f"没有{verb}：这个对话只许改「{scope_zh(task)}」这几类转换规则，{what}{why}。"
    if verb == "动":
        return head
    return head + _REFUSED_ADVICE


def shown_part(text: str) -> str:
    """`deny` 那一句里**给人看的**前半句（2026-12-06 对话服务把拒绝的话拆成两份）：只留事实——没做成什么、为什么；
    只给模型的那半句（另提一条怎么提、填哪几个参数）与规则的内部写法（`rule:12`）不上屏、不进存档。
    回给模型的那一份照旧是 `deny` 交的全文。"""
    text = str(text or "")
    if text.endswith(_REFUSED_ADVICE):
        text = text[:-len(_REFUSED_ADVICE)]
    return _REF_RE.sub("", text).strip()


# ---------------------------------------------------------------- 补缺省、拦范围

def _new_rule_defaults(task: Task, args: dict) -> dict:
    """新提的规则（没给 rule_id）没写「用在哪」时按这个任务补。改已有那一条的不补（`with_base_scope` 照那一条原来的）。"""
    out = dict(args)
    if str(out.get("rule_id") or "").strip():
        return out
    if not str(out.get("feature") or "").strip():
        out["feature"] = _FORMAT
    if not str(out.get("layout") or "").strip() and not (isinstance(out.get("layout"), list) and out["layout"]):
        out["layout"] = task.layouts
    return out


def fill_defaults(task: Task | None, name: str, args: dict) -> dict:
    """模型交来的参数按这个任务补上缺省（不改调用方那一份）。没有任务、不是这几个工具原样交回。"""
    if task is None or not isinstance(args, dict):
        return args
    if name in ("skill_check", "skill_propose"):
        return _new_rule_defaults(task, args)
    if name == "rule_trial":
        out = dict(args)
        if not str(out.get("layout") or "").strip():
            out["layout"] = trial_layout(task)
        drafts = out.get("drafts")
        if isinstance(drafts, dict):
            drafts = [drafts]
        if isinstance(drafts, list):
            out["drafts"] = [_new_rule_defaults(task, d) if isinstance(d, dict) else d for d in drafts]
        return out
    return args


def _page_by_ref(conn, ref: str):
    """规则编号 → (那一条, 认不出时那一句)。认法同 `kb_tools`（rule:N / ver:N / local:…）。"""
    from bll.ai.kb_tools import _base_page                        # noqa: PLC2701 - 编号怎么认只此一份

    if not str(ref or "").strip():
        return None, ""
    return _base_page(conn, ref)


def deny(conn, task: Task | None, name: str, args: dict) -> str:
    """这一次调用碰没碰到这几类以外的规则：碰到了回一句给模型的话（拦在弹卡之前与执行之前），没碰到回空串。

    编号认不出、读不出的**不拦**——那是工具自己要说的（拦了反倒盖掉真原因）。"""
    if task is None or not isinstance(args, dict):
        return ""
    from bll.rules import assistant

    if name == "skill_propose":
        base, why = _page_by_ref(conn, args.get("rule_id"))
        if why:
            return ""
        if base is not None:
            bad = page_problem(task, base)
            if bad:
                return _refused(task, f"{args.get('rule_id')}「{base.title}」", bad)
        scoped = assistant.with_base_scope(dict(args), base)
        bad = _scope_problem(task, scoped.get("feature") or assistant.DEFAULT_FEATURE, scoped.get("layout") or "any")
        return _refused(task, f"这一条「{str(args.get('title') or '').strip() or '程序执行的规则'}」", bad) if bad else ""
    if name == "skill_update":
        page, why = _page_by_ref(conn, args.get("id"))
        if why or page is None:
            return ""
        bad = page_problem(task, page)
        if bad:
            return _refused(task, f"{args.get('id')}「{page.title}」", bad)
        feature = str(args.get("feature") or "").strip() or page.feature
        layout = args.get("layout")
        if isinstance(layout, (list, tuple)):
            layout = ",".join(str(x) for x in layout)
        layout = str(layout or "").strip() or page.layout
        bad = _scope_problem(task, feature, layout)
        return _refused(task, f"改过之后的「{page.title}」", bad) if bad else ""
    if name in _BY_IDS:
        from bll.ai.kb_tools import _refs                           # noqa: PLC2701

        for ref in _refs(args):
            page, why = _page_by_ref(conn, ref)
            if why or page is None:
                continue
            bad = page_problem(task, page)
            if bad:
                return _refused(task, f"{ref}「{page.title}」", bad, verb="动")
        return ""
    if name == "rule_trial":
        bad = trial_layout_problem(task, str(args.get("layout") or ""))
        if bad:
            return _refused(task, "这一次试转", bad, verb="试转")
        drafts = args.get("drafts")
        if isinstance(drafts, dict):
            drafts = [drafts]
        for n, raw in enumerate(drafts if isinstance(drafts, list) else [], start=1):
            if not isinstance(raw, dict):
                continue
            from bll.rules import drafts as drafts_mod

            base = None
            if str(raw.get("rule_id") or "").strip():
                base, why = drafts_mod.base_of(conn, raw.get("rule_id"))
                if why or base is None:
                    continue
                bad = page_problem(task, base)
                if bad:
                    return _refused(task, f"第 {n} 份草稿改的 {raw.get('rule_id')}「{base.title}」", bad,
                                    verb="试转")
            if raw.get("close") in (True, "true", "是", 1):
                continue
            scoped = assistant.with_base_scope(dict(raw), base)
            bad = _scope_problem(task, scoped.get("feature") or assistant.DEFAULT_FEATURE,
                                 scoped.get("layout") or "any")
            if bad:
                return _refused(task, f"第 {n} 份草稿", bad, verb="试转")
        return ""
    return ""


def consents(task: Task | None, name: str) -> bool:
    """这个写操作在这种对话里不弹卡（见文件头第二条）。"""
    return task is not None and name in CONSENTED


# ---------------------------------------------------------------- 文件的角色

def roles(files) -> tuple[list[dict], list[dict]]:
    """这个对话的文件（`context_files` 那一份）→ (人工做的, 输入)。没标角色的不算进来。"""
    human, inputs = [], []
    for f in files or []:
        if not isinstance(f, dict) or not f.get("file_id"):
            continue
        if f.get("role") == ROLE_HUMAN:
            human.append(f)
        elif f.get("role") == ROLE_INPUT:
            inputs.append(f)
    return human, inputs


def _ids(files: list[dict]) -> list[int]:
    out = []
    for f in files:
        try:
            out.append(int(f["file_id"]))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def human_id(files) -> int | None:
    human, _inputs = roles(files)
    ids = _ids(human)
    return ids[0] if ids else None


def input_ids(files) -> list[int]:
    _human, inputs = roles(files)
    return _ids(inputs)


def _named(files: list[dict]) -> str:
    return "、".join(f"#{f['file_id']}「{str(f.get('name') or '').strip() or '无文件名'}」" for f in files)


# ---------------------------------------------------------------- 给模型的那段话、替人发出去的那一句

def note(task: Task, files) -> str:
    """每一轮摆在用户那句话前面的 system（只给模型看、不存历史）：这个对话的任务已经定了的那几样。"""
    human, inputs = roles(files)
    lines = ["【优化转换规则：用户开始优化时已经定了的】"]
    lines.append("人工做的（员工开的、格式正确的那份）：" + (_named(human) if human else "（还没拿到编号）"))
    lines.append("输入：" + (_named(inputs) if inputs else "（没有文件）"))
    lines.append(f"只许改这几类转换规则：{scope_zh(task)}"
                 + ("（勾了都适用：转换规则哪一类都能改）" if scope(task) is None else "") + "。")
    lines.append("新提的规则不写 feature / layout 时程序按这几类补；改已有的那一条，它管的单据要全在这几类里，"
                 "管着别的单据的（「各种单据」那种）程序不收，要改这几类的写法另提一条只管这几类的。")
    lines.append(f"rule_trial 不弹确认卡片、直接跑；不写 layout 时转成{_TRIAL_ZH.get(trial_layout(task), '')}，"
                 "不写 human_file_id / file_ids 时用上面那两样。")
    if task.notes:
        lines.append(f"临时信息（rule_trial 不写 notes 时程序带上它）：{task.notes}")
    return "\n".join(lines)


_TRIAL_ZH = {"contract": "加工承揽合同（附明细）", "contract_flat": "加工承揽合同（不附明细）", "order": "订单",
             "statement": "对账单", "statement_plain": "对账单（不带序号）", "detail": "订货明细"}


def request_text(task: Task, human_names: list[str], input_names: list[str]) -> str:
    """点「开始优化」时替人发出去的那一句（上屏）：人选的文件与分类，是数据（铁律 12 的「数据」那一档）。"""
    def names(xs: list[str]) -> str:
        return "、".join(f"「{x}」" for x in xs if str(x).strip()) or "（没有文件）"

    text = (f"优化转换规则：人工做的是{names(human_names)}，输入是{names(input_names)}；"
            f"只改这几类规则：{scope_zh(task)}。")
    if task.notes:
        text += f"\n临时信息：{task.notes}"
    return text
