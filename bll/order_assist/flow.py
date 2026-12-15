"""订单助手的「一次问一题」（2026-12-12 用户第 3 条）。

用户原话：订单助手要有一种工作模式，「像 Claude Code 那样」——**程序定步骤的先后**（查缺补漏 → 定冲突 / 疑惑项 → 信息收集完全
→ 出合同 → 已制合同 → 录 ERP），对话**一次只问一题**：几个选项，**最多一个标「推荐」**（只用程序核过的推荐，`advise`），
外加「其他」自己写；进订单文件夹就自动进这个模式。同一天的第 2 条：审单出了冲突、明言助手自己弹出来，摆出几份资料各写的
每一个说法再加「其他」。

这里只拼题、不写库、零 Qt（电脑版卡片 `ui/widgets/question_card.py`、环境快照、以后的网页版都读这一份）：

- `questions(card, facts, state, front=)`：照一张订单助手卡（`card.build` 拼好的）排出这一单眼下要问的全部题，按步骤先后：
  1. 查缺补漏：要向客户要的那几项先合成一题（「复制追问」/「一项一项填」）；选了一项一项填（`state["each"]`）才把它们逐项摆出来；
     可以补的那几项一项一题；
  2. 定疑惑项：有冲突的一项一题（选项 = 几份资料各写的每一种说法、带出处，再加清单上其余的选项，`items.item_of`）；
     可推断还没确认的一项一题（选项 = 推断出来的那个值 + 清单选项）；
  3. 信息收集完全、4. 填写合同、5. 放进已制合同（或重新填写）、6. 录进 ERP：照 `stage.actions` 交来的下一步各一题，动作题没有推荐。
  `front`：新冒出来的冲突那几项（第 2 条：弹出来就该先问它们）排到最前面。
- 每题一个 `qid` = 步骤 + 项 + 这一项此刻材料的指纹：材料变了（新文件写了别的）就是一道新题，跳过的那一道不再算跳过。
- 推荐：只认卡上那几项里 `advise.apply` 标过的那一个（模型交的、程序核过的），一题最多一个；动作题一个都没有。
- 状态（`state`，存在这个对话的任务里，`bll/agent/tasks` kind = order_flow）：`order_id`、`skipped` {题: 标题}、
  `done` {题: 标题}（复制过追问清单那一题）、`each`（要向客户要的那几项一项一项填）。
- `answer_plan` / `answer_line`：人点了哪一个 → 交给资源页哪一条路写、记进对话的那一行（「订单助手：磨边：精磨四边」，
  `LINE_HEAD` 开头，模型看得见，那是他自己点的）。写不写、写成没有都由调用方（`activity/order_assist_controller.py`）照
  资源页现成的那几条路走：人点的那一下就是确认（铁律 2），AI 改已有的答案照旧过确认卡（`assist_tools.asks_inbox_answer`）。

界面上的字只在 `text.py`（铁律 12：标题是问话、选项是值或动作的名字、出处是数据）。
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from bll.order_assist import stage as st
from bll.order_assist import text as T

#: 六步（键, 名字）：与阶段条 `text.STEPS` 一一对应
STEP_GAPS = "gaps"
STEP_DECIDE = "decide"
STEP_COMPLETE = "complete"
STEP_CONTRACT = "contract"
STEP_FINAL = "final"
STEP_ERP = "erp"
STEPS = ((STEP_GAPS, T.STEPS[0]), (STEP_DECIDE, T.STEPS[1]), (STEP_COMPLETE, T.STEPS[2]),
         (STEP_CONTRACT, T.STEPS[3]), (STEP_FINAL, T.STEPS[4]), (STEP_ERP, T.STEPS[5]))

#: 记进对话的那一行的开头（chat_turns 里 role = user；对话页摆成一行一行的，模型看得见）
LINE_HEAD = "订单助手："
#: 「其他」那一项的键（自己写）
OTHER = "__other__"

#: 选项做什么
DO_VALUE = "value"          # 把这个值写进审单详情这一项（同卡上点值：`items.plan_choice`）
DO_EXCUSE = "excuse"        # 这一单不算缺（弹审单详情那扇「不算缺」小窗）
DO_COPY = "copy_ask"        # 复制追问清单
DO_EACH = "each"            # 要向客户要的那几项一项一项填
DO_COMPLETE = "complete"    # 标「信息收集完全」
DO_FILL = "fill"            # 填写合同
DO_REFILL = "refill"        # 重新填写
DO_FINAL = "final"          # 放进已制合同（人点了就放，不再问一句）
DO_ERP = "erp"              # 录进 ERP（读 ERP；对不上的一项一题问，`erp_ask.py`，2026-12-13）
DO_ERP_ANSWER = "erp_answer"  # 录进 ERP 那一步里的一题（挑客户、项目、产品…、最后那一题「录进 ERP」，`erp_ask.apply`）

#: 记进对话的那一行后面接的结果最多几个字
SAID_MAX = 60


@dataclass
class Option:
    key: str
    label: str
    note: str = ""              # 出处（数据）：某份资料 / 「按〈规则〉」/ 「上一单 JX…」
    do: str = DO_VALUE
    value: str = ""             # DO_VALUE 时写进去的值（单选题是选项原文）
    recommended: bool = False
    why: str = ""               # 推荐的理由（AI 说的话，程序核过 = 数据）
    quote: str = ""             # 原文片段（悬停里摆）


@dataclass
class Question:
    qid: str
    step: str
    title: str
    head: str = ""              # 这一项此刻的样子（数据）
    item_key: str = ""          # 问的是审单详情哪一项；动作题空
    item_label: str = ""
    item_kind: str = ""         # text / choice / file；动作题空
    item_options: tuple = ()    # 单选题清单上的选项（「其他」那一句怎么写要看有没有「其他」这一项）
    options: list = field(default_factory=list)
    other: bool = False         # 摆不摆「其他」（自己写）
    #: 题自己带的参数（2026-12-14 项目里的一批，`project_flow`：「其他」写的那一句改哪几行、哪个文件）
    data: dict = field(default_factory=dict)

    @property
    def step_name(self) -> str:
        from bll.order_assist import project_flow

        return dict(STEPS + project_flow.STEPS).get(self.step, "")

    @property
    def recommended(self) -> Option | None:
        return next((o for o in self.options if o.recommended), None)

    def option(self, key: str) -> Option | None:
        return next((o for o in self.options if o.key == key), None)


@dataclass
class View:
    """卡片此刻摆什么：这个对话是不是这一单的订单助手对话、眼前这一题、还有几题、跳过了几题。"""

    in_flow: bool = False
    question: Question | None = None
    left: int = 0
    skipped: int = 0


def _digest(*parts) -> str:
    text = "\x1f".join(str(p or "") for p in parts)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:10]


def _clean(text) -> str:
    return " ".join(str(text or "").split())


def _said_values(it) -> list[str]:
    """这一项几份资料各写的什么（卡上那几项的 said 选项），按值排好——冲突记号与题号都按它算。"""
    return sorted({_clean(c.value) for c in (it.choices or []) if getattr(c, "kind", "") in ("said", "inferred")})


def conflict_marks(card) -> set:
    """这张卡上有冲突的那几项的记号（项的键 + 几份资料各写的什么）：新冒出来的冲突（`settings.new_conflicts`）按它认——
    同一项又来了一份写着别的说法的资料，记号就变了，算新冒出来的。"""
    if card is None:
        return set()
    return {f"{it.key}#{_digest(*_said_values(it))}" for it in (card.items or []) if it.status == "conflict"}


def mark_key(mark: str) -> str:
    """冲突记号 → 项的键。"""
    return str(mark or "").split("#", 1)[0]


def _item_title(it) -> str:
    if it.status == "conflict":
        return T.Q_CONFLICT.format(label=it.label)
    if it.status == "inferred" and str(it.value or "").strip():
        return T.Q_INFERRED.format(label=it.label, value=it.value)
    if it.kind == "file":
        return T.Q_FILE.format(label=it.label)
    if it.kind == "choice" and it.options:
        return T.Q_CHOICE.format(label=it.label)
    return T.Q_TEXT.format(label=it.label)


def _item_head(it) -> str:
    """这一项此刻的样子（数据）：状态：现值（缺什么）。"""
    from bll.inbox.checklist import STATUS_ZH

    status = STATUS_ZH.get(it.status, it.status)
    value = str(it.value or "").strip() if it.status != "missing" else ""
    head = f"{status}：{value}" if value else status
    note = _clean(it.note)
    return f"{head}（{note}）" if note else head


def item_question(it, step: str) -> Question | None:
    """卡上的一项 → 一题。附件那种（图纸这类）没有值可点：能「不算缺」才问，不能就不问（追问清单里有它）。"""
    options: list[Option] = []
    if it.kind != "file":
        seen_rec = False
        for i, c in enumerate(it.choices or []):
            rec = bool(getattr(c, "recommended", False)) and not seen_rec
            seen_rec = seen_rec or rec
            options.append(Option(key=f"c{i}", label=str(c.label or c.value), note=str(c.source or ""),
                                  value=str(c.value), recommended=rec, why=str(c.why or "") if rec else "",
                                  quote=str(c.quote or "")))
    if getattr(it, "excusable", False):
        options.append(Option(key="excuse", label=T.EXCUSE_OPTION, do=DO_EXCUSE))
    other = it.kind != "file"
    if not options and not other:
        return None
    qid = f"{step}:{it.key}:{_digest(it.status, it.value, *_said_values(it))}"
    return Question(qid=qid, step=step, title=_item_title(it), head=_item_head(it), item_key=it.key,
                    item_label=it.label, item_kind=it.kind, item_options=tuple(it.options or ()),
                    options=options, other=other)


def _ask_question(card) -> Question | None:
    asks = [it for it in card.items if it.group == T.GROUP_ASK]
    glass = list(card.glass or ())
    if not asks and not glass:
        return None
    names = [it.label for it in asks]
    bits = ["、".join(names)] if names else []
    if glass:
        bits.append(T.GLASS_COUNT.format(n=len(glass)))
    qid = f"{STEP_GAPS}:ask:{_digest(*sorted(it.key for it in asks), *glass)}"
    return Question(qid=qid, step=STEP_GAPS, title=T.Q_ASK.format(n=len(asks) + len(glass)), head="；".join(bits),
                    options=[Option(key="copy", label=T.COPY_ASK, do=DO_COPY),
                             Option(key="each", label=T.EACH, do=DO_EACH)])


def _action_questions(card, facts) -> list[Question]:
    out: list[Question] = []
    acts = tuple(card.actions or ())
    state_line = str(card.state_line or "")
    if "complete" in acts:
        out.append(Question(qid=f"{STEP_COMPLETE}:{card.stage}", step=STEP_COMPLETE, title=T.Q_COMPLETE,
                            head=state_line, options=[Option(key="complete", label=T.MARK_COMPLETE, do=DO_COMPLETE)]))
    if "fill" in acts:
        draft = getattr(facts, "draft", "") if facts is not None else ""
        why = getattr(facts, "draft_why", "") if facts is not None else ""
        out.append(Question(qid=f"{STEP_CONTRACT}:{_digest(draft, why)}", step=STEP_CONTRACT, title=T.Q_CONTRACT,
                            head=state_line, options=[Option(key="fill", label=T.FILL_CONTRACT, do=DO_FILL)]))
    if "final" in acts:
        name = str(getattr(facts, "final_name", "") or "") if facts is not None else ""
        blanks = tuple(getattr(facts, "preview_blanks", ()) or ()) if facts is not None else ()
        out.append(Question(qid=f"{STEP_FINAL}:{_digest(name, *blanks)}", step=STEP_FINAL,
                            title=T.FINAL_ASK.format(name=name or T.PREVIEW_NAME), head=state_line,
                            options=[Option(key="final", label=T.TO_FINAL, do=DO_FINAL),
                                     Option(key="refill", label=T.REFILL_CONTRACT, do=DO_REFILL)]))
    if "erp" in acts:
        out.append(Question(qid=f"{STEP_ERP}:{_digest(state_line)}", step=STEP_ERP, title=T.Q_ERP, head=state_line,
                            options=[Option(key="erp", label=T.PUSH_ERP, do=DO_ERP)]))
    return out


def _done(state) -> dict:
    got = (state or {}).get("done")
    return got if isinstance(got, dict) else {}


def _skipped(state) -> dict:
    got = (state or {}).get("skipped")
    return got if isinstance(got, dict) else {}


def _erp_questions(card) -> list[Question] | None:
    """这一单「录进 ERP」读完 ERP、等着一项一项问的那几题（`erp_ask`，2026-12-13）；正在读 ERP 摆「正在读 ERP」一题；
    都没有回 None（照原先那一题「录进 ERP？」）。"""
    from bll.order_assist import erp_ask

    ask = erp_ask.active(card.order_id)
    if ask is not None:
        return erp_ask.questions(ask)
    if erp_ask.reading(card.order_id):
        return [erp_ask.reading_question(card.order_id)]
    return None


def questions(card, facts=None, state: dict | None = None, *, front=()) -> list[Question]:
    """这一单眼下要问的全部题（按步骤先后；`front` 里那几项排最前面）。没有卡、还在读、没文件、做完了回空表。
    做过的（`state["done"]`）不交；跳过的照交（`view` 里不摆、「跳过的 N 题」数它们）。
    「录进 ERP」读完 ERP 等着问的那几题（2026-12-13，`erp_ask`）排最前面、换掉「录进 ERP？」那一题：人点了「录进 ERP」就是要现在录。"""
    if card is None:
        return []
    erp = _erp_questions(card)
    if card.stage in (st.READING, st.NO_FILES, st.DONE):
        return list(erp or [])
    state = state or {}
    out: list[Question] = []
    if card.stage == st.GAPS:
        each = bool(state.get("each"))
        if not each:
            ask = _ask_question(card)
            if ask is not None:
                out.append(ask)
        for it in card.items:
            if it.group == T.GROUP_DECIDE or (it.group == T.GROUP_ASK and not each):
                continue
            q = item_question(it, STEP_GAPS)
            if q is not None:
                out.append(q)
        for it in card.items:
            if it.group == T.GROUP_DECIDE:
                q = item_question(it, STEP_DECIDE)
                if q is not None:
                    out.append(q)
    acts = _action_questions(card, facts)
    if erp is not None:
        out = erp + out + [q for q in acts if q.step != STEP_ERP]
    else:
        out += acts
    done = _done(state)
    out = [q for q in out if q.qid not in done]
    first = {str(k) for k in (front or ())}
    if first:
        out = [q for q in out if q.item_key in first] + [q for q in out if q.item_key not in first]
    return out


def slot_of(q: Question | None) -> tuple:
    """一题问的是「哪一样」（不管材料变没变）：审单详情的项 ("item", 步, 项)；录进 ERP 那一步里的一题 ("erp", 种类, 第几样)；
    「要向客户要的」那一题 ("ask",)；动作题 ("act", 步)。题号（`qid`）带着材料的指纹、答了一回就换，这个不换——
    「点了还停在这一样上」（`stuck`）、卡上「其他」里写的字跟不跟到下一题都按它认。"""
    if q is None:
        return ()
    if q.step == STEP_ERP:
        parts = str(q.qid or "").split(":", 3)
        if len(parts) == 4:
            return ("erp", parts[1], parts[2])
        return ("act", STEP_ERP)
    if q.item_key:
        return ("item", q.step, q.item_key)
    if str(q.qid or "").startswith(f"{STEP_GAPS}:ask:"):
        return ("ask",)
    return ("act", q.step)


def is_busy(q: Question | None) -> bool:
    """这一题只是一句「正在读 ERP / 正在录进 ERP / 正在记下」（没得点）。"""
    s = slot_of(q)
    return len(s) == 3 and s[0] == "erp" and s[1] == "busy"


def open_questions(qs, state: dict | None = None) -> list[Question]:
    skipped = _skipped(state)
    return [q for q in (qs or []) if q.qid not in skipped]


def skipped_questions(qs, state: dict | None = None) -> list[Question]:
    skipped = _skipped(state)
    return [q for q in (qs or []) if q.qid in skipped]


def view(qs, state: dict | None = None, *, in_flow: bool = False) -> View:
    """卡片此刻摆什么。不在这一单的订单助手对话里时不摆题（只摆回到它的那颗键）。"""
    if not in_flow:
        return View(in_flow=False)
    left = open_questions(qs, state)
    return View(in_flow=True, question=left[0] if left else None, left=len(left),
                skipped=len(skipped_questions(qs, state)))


def skip(state: dict | None, q: Question) -> dict:
    """跳过这一题（交回改好的那一份状态，不改传进来的）。"""
    out = dict(state or {})
    skipped = dict(_skipped(out))
    skipped[q.qid] = q.title
    out["skipped"] = skipped
    return out


def bring_back(state: dict | None) -> dict:
    """跳过的那几题拿回来。"""
    out = dict(state or {})
    out["skipped"] = {}
    return out


def mark_done(state: dict | None, q: Question) -> dict:
    out = dict(state or {})
    done = dict(_done(out))
    done[q.qid] = q.title
    out["done"] = done
    return out


def _other_value(q: Question, text: str) -> str:
    """「其他」写的那一句写进去是什么：单选题清单上有「其他」那一项就写「其他：…」（具体那一句进那一格），没有就照原话。"""
    if q.item_kind == "choice":
        from bll.inbox import view as inbox_view

        named = next((o for o in q.item_options if inbox_view.option_name(o).strip() in ("其他", "其它")), None)
        if named is not None:
            return f"{inbox_view.option_name(named)}：{text}"
    return text


def answer_plan(q: Question | None, key: str, text: str = "") -> dict | None:
    """人在这一题上点了哪一个 → 怎么办：{"do", "key"（审单详情哪一项）, "value", "shown"（记进对话那一行写的）}。
    点的不是这一题的选项、「其他」没写字回 None。"""
    if q is None:
        return None
    if key == OTHER and q.step == STEP_ERP:
        # 录进 ERP 那一步的「其他」（2026-12-13）：写的字交给 `erp_ask.apply` 去对 ERP 里的那一项
        text = _clean(text)
        if not text or not q.other:
            return None
        return {"do": DO_ERP_ANSWER, "key": OTHER, "text": text, "shown": text}
    if key == OTHER:
        # 人写的那一句整句写进去（2026-12-12 复核：原先超过 200 字悄悄截掉，写进去的不是人写的那一句，哪儿都没说）
        text = _clean(text)
        if not text or not q.other or not q.item_key:
            return None
        return {"do": DO_VALUE, "key": q.item_key, "value": _other_value(q, text), "shown": text}
    opt = q.option(key)
    if opt is None:
        return None
    if opt.do == DO_VALUE:
        return {"do": DO_VALUE, "key": q.item_key, "value": opt.value, "shown": opt.label}
    if opt.do == DO_EXCUSE:
        return {"do": DO_EXCUSE, "key": q.item_key, "shown": T.EXCUSED_LINE}
    if opt.do == DO_ERP_ANSWER:
        return {"do": DO_ERP_ANSWER, "key": opt.key, "shown": opt.label}
    return {"do": opt.do, "shown": opt.label}


def answer_line(q: Question, plan: dict, said: str = "") -> str:
    """记进对话的那一行（不带 `LINE_HEAD`，记的时候加）：项的题写「名字：值」，动作题写动作的名字，后面接结果（动作才接）。"""
    shown = _clean(plan.get("shown") or "")
    if q.item_key:
        return f"{q.item_label}：{shown}"
    if q.step == STEP_ERP and q.item_label:          # 录进 ERP 那一步的一题（2026-12-13）：「客户：某某」
        shown = f"{q.item_label}：{shown}"
    return with_said(shown, said)


def with_said(shown: str, said: str = "") -> str:
    """「点的那一样（结果）」：结果去掉句号、超过 `SAID_MAX` 截短。后台做完才有结果的（录进 ERP）也照这个样子记。"""
    said = _clean(said).rstrip("。")
    if said and len(said) > SAID_MAX:
        said = said[:SAID_MAX - 1] + "…"
    return f"{shown}（{said}）" if said else shown


def split_lines(content: str) -> list[str]:
    """一条记录里的几行「订单助手：…」（连着点了几下记成同一条，一行一下）。"""
    return [line for line in str(content or "").split("\n") if line.strip()]


def is_flow_line(content) -> bool:
    return str(content or "").startswith(LINE_HEAD)


def task_title(order_id) -> str:
    """这一单的订单助手对话那件任务叫什么（按它找回这个人这一单的那个对话，`ChatService.order_flow_session`）。"""
    return f"{T.CARD_NAME} · order_id {int(order_id)}"


def env_part(v: View) -> dict:
    """给环境快照的那一份：眼前这一题、选项（推荐那个标出来）、还有几题、跳过了几题。没在问回 {}。"""
    if v is None or not v.in_flow or v.question is None:
        return {}
    q = v.question
    opts = [o.label + (f"（{T.RECOMMENDED}）" if o.recommended else "") for o in q.options]
    if q.other:
        opts.append(T.OTHER_OPTION)
    return {"step": q.step_name, "title": q.title, "head": q.head, "item_key": q.item_key, "options": opts,
            "left": v.left, "skipped": v.skipped}


def skipped_note(state: dict | None) -> str:
    """任务那一段（`tasks.note`，只给模型看）：他跳过了哪几题。没跳过回空串。"""
    skipped = _skipped(state)
    if not skipped:
        return ""
    titles = [str(t) for t in skipped.values() if str(t or "").strip()][:8]
    return (f"【{T.CARD_NAME} · 跳过的 {len(skipped)} 题】" + "；".join(titles)
            + "\n这几题他在卡上点了跳过：他没提起就别追着问；他问起时照卡上的选项说。")
