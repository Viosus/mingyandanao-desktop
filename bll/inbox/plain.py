"""收件核对的规矩用一句话写、用大白话看（2026-10-18 用户：「现在这个太难理解了，能否做成用户可以直接写自然语言进行维护」）。

由来
----
收件规则（`bll/inbox/policy`）与收件检查项（`bll/inbox/custom_items`）都是固定句式的六行正文，营运部的人反映不知道
每一栏填什么。用户拍板四条（问过，别再问）：
① 入口两处——资源页 AI收件箱页签上一个「一句话写规则」的框，明言AI 对话里也能说；两边同一套翻译与核对；
② 一句话能管全部：某一项没收到算不算缺、只这一单不算缺、清单上加一项、停一项、改级别、撤掉某一条；
③ 有「审核确认」的人交了当场生效，没有的交成待确认（同检查项窗、整理页转换规则小窗）；
④ 六行句式与点选的窗照留，表格与「程序读到的」那一行改成大白话。

分工（铁律 1）
--------------
- **模型只做翻译**：把一句话翻成一个 JSON（哪一种改动、哪一项、处理、客户、条件……），词只能从交给它的清单里挑；
  说不清、项不在清单上就回「unclear」+ 一句要问的话，不猜一个相近的项。
- **程序认、程序存**：翻出来的东西拼成原来那六行句式再走**同一个解析器**（`policy.parse_body` / `custom_items.parse_body`），
  选项、客户、闸门（判不得的项、依赖数、图纸项要带范围）一道不少；存走原来那几条路（`rules.store.add_page`、
  `custom_items.save_item / stop_items / save_levels`、`store.delete`、`answers.waive`）。
- **人点了才存**（铁律 2）：页签上先摆「程序读到的」那一句大白话（与试跑结果、存不进去的原因），人点「存」才写库；
  对话里是 `inbox_rule_draft`（只读、翻译）→ `inbox_rule_save`（写操作、过确认卡片，卡上摆的就是这一句）。
- **同一句话在页签与对话里得出的是同一个结果**：翻译、核对、存都在这一个模块里，两边只是接线。

大白话（`explain`）
-------------------
    所有单子，「封胶」没收到不算缺。
    某某门窗的单子，加工是中空时，「胶深」只收到一部分也不算缺。
    清单上多一项「付款方式」：单选（现金、转账），必答，每一单都问。
    清单上不再问「封胶」。
    「充气」定为必答。
解释只读句式、不改句式；读不出回空串，调用方退回原来的标题。

纯 bll、零 Qt。模型只在 `draft` 里调一次（`_ask_model`，测试把它钉掉）。
"""

from __future__ import annotations

import json
import logging
import sys
from dataclasses import dataclass, field, replace

from bll.inbox import checklist, custom_items, policy
from bll.inbox.checklist import MISSING, PARTIAL, norm_text
from bll.inbox.custom_items import CustomItem, LevelItem, StopItem
from bll.knowledge.model import Page

_LOG = logging.getLogger(__name__)

#: 七种改动
RULE, ONCE, ITEM_ADD, ITEM_STOP, ITEM_LEVEL, WITHDRAW, UNCLEAR = (
    "rule", "once", "item_add", "item_stop", "item_level", "withdraw", "unclear")
KINDS = (RULE, ONCE, ITEM_ADD, ITEM_STOP, ITEM_LEVEL, WITHDRAW, UNCLEAR)
KIND_ZH = {RULE: "收件规则", ONCE: "只这一单不算缺", ITEM_ADD: "清单上加一项", ITEM_STOP: "停掉一项",
           ITEM_LEVEL: "改级别", WITHDRAW: "撤掉一条", UNCLEAR: "没听懂"}
_KIND_WORDS = {
    RULE: RULE, "excuse": RULE, "收件规则": RULE,
    ONCE: ONCE, "this_order": ONCE, "只这一单": ONCE,
    ITEM_ADD: ITEM_ADD, "add_item": ITEM_ADD, "add": ITEM_ADD,
    ITEM_STOP: ITEM_STOP, "stop_item": ITEM_STOP, "stop": ITEM_STOP,
    ITEM_LEVEL: ITEM_LEVEL, "level": ITEM_LEVEL,
    WITHDRAW: WITHDRAW, "delete": WITHDRAW, "remove": WITHDRAW,
    UNCLEAR: UNCLEAR, "ask": UNCLEAR,
}
_ACTION_ZH = {policy.EXCUSE: "没收到不算缺", policy.PARTIAL_OK: "只收到一部分也不算缺（一点没收到照旧算缺）",
              policy.REQUIRE: "一定要有，没收到算缺"}
_LEVEL_ZH = {custom_items.LEVEL_IMPORTANT: "重要（没收到时卡片标红）", custom_items.LEVEL_REQUIRED: "必答",
             custom_items.LEVEL_OPTIONAL: "可不填"}

NO_MODEL_SAID = "这一句没整理成：模型这会儿用不上"
EMPTY_SAID = "没写内容"


# ---------------------------------------------------------------- 大白话

def _plex(settings=None):
    return policy.lexicon(None, settings)


def _clex(settings=None, layer=None):
    return custom_items.lexicon(settings, layer)


def _label_of(key: str, plex) -> str:
    spec = plex.tmpl.get(key) or plex.specs.get(key)
    return spec.label if spec is not None else key


def _conds_text(conds, plex, sep: str = "并且") -> str:
    return sep.join(f"{_label_of(c, plex)}是{'、'.join(o)}" for c, o in conds or ())


def _scope_text(rule: policy.InboxRule, plex) -> str:
    who = "、".join(rule.customers)
    conds = _conds_text(rule.conds, plex)
    if who and conds:
        return f"{who}的单子，{conds}时"
    if who:
        return f"{who}的单子"
    if conds:
        return f"{conds}的单子"
    return "所有单子"


def _explain_rule(rule: policy.InboxRule, plex) -> str:
    return f"{_scope_text(rule, plex)}，「{_label_of(rule.item, plex)}」{_ACTION_ZH.get(rule.action, rule.action)}。"


def _explain_item(it: CustomItem, clex) -> str:
    kind = custom_items.KIND_ZH.get(it.kind, it.kind)
    if it.kind == "choice" and it.options:
        kind += f"（{'、'.join(it.options)}）"
    when = custom_items._cond_text(it.conds, clex)  # noqa: SLF001 - 同一份写法
    bits = [kind, "必答" if it.required else "可不填", f"{when}时才问" if when else "每一单都问"]
    tail = f"；怎么认：{it.hint.strip()}" if str(it.hint or "").strip() else ""
    return f"清单上多一项「{it.label}」：{'，'.join(bits)}{tail}。"


def explain(obj, *, settings=None, layer=None, plex=None, clex=None) -> str:
    """一条收件那一类的东西 → 一句大白话。收：库里的一页（收件规则 / 检查项）、`policy.InboxRule`、
    `CustomItem` / `StopItem` / `LevelItem`。读不出回空串（调用方退回原来的标题）。"""
    try:
        if isinstance(obj, policy.InboxRule):
            return _explain_rule(obj, plex if plex is not None else _plex(settings))
        if isinstance(obj, StopItem):
            return f"清单上不再问「{obj.label or obj.key}」。"
        if isinstance(obj, LevelItem):
            return f"「{obj.label or obj.key}」定为{_LEVEL_ZH.get(obj.level, obj.level)}。"
        if isinstance(obj, CustomItem):
            return _explain_item(obj, clex if clex is not None else _clex(settings, layer))
        body = getattr(obj, "body", "")
        if custom_items.is_item_body(body):
            lex = clex if clex is not None else _clex(settings, layer)
            pid = getattr(obj, "db_id", None)
            got, _bad = custom_items.parse_body(body, lex, own_key=custom_items.item_key(pid) if pid is not None else "")
            return explain(got, clex=lex) if got is not None else ""
        lex = plex if plex is not None else _plex(settings)
        rule, _bad = policy.parse_body(body, lex=lex)
        return _explain_rule(rule, lex) if rule is not None else ""
    except Exception:  # noqa: BLE001 - 解释不出只是退回标题
        _LOG.exception("收件规则没解释成")
        return ""


# ---------------------------------------------------------------- 草稿

@dataclass
class Draft:
    """一句话翻出来、程序核过的那一份。`ok` 才能存；`readout` 是摆给人看的那一句（数据）。"""

    kind: str = ""
    text: str = ""
    item: str = ""                    # 项的键
    label: str = ""
    action: str = ""                  # rule：policy.EXCUSE / PARTIAL_OK / REQUIRE
    customers: tuple = ()
    conds: tuple = ()                 # ((控制项的键, (选项, …)), …)
    conds_text: str = ""              # 拼给解析器的那一行「加工是中空；运输是客户自提」
    reason: str = ""
    name: str = ""                    # item_add
    item_kind: str = "text"
    options: tuple = ()
    required: bool = True
    hint: str = ""
    level: str = ""                   # item_level
    ref: str = ""                     # withdraw：rule:N
    base_ref: str = ""                # item_level：这一项已有的定级别那一条
    question: str = ""                # unclear
    problems: list = field(default_factory=list)
    readout: str = ""
    trial: list = field(default_factory=list)
    half: bool = False                # once：只放过没收齐那一半
    also_waive: bool = False          # rule：从哪一单写的、那一单套得上时顺手标这一单不算缺
    rule: object = None               # policy.InboxRule
    obj: object = None                # CustomItem / StopItem / LevelItem
    page: object = None               # 要交的那一页

    @property
    def ok(self) -> bool:
        return self.kind in KINDS and self.kind != UNCLEAR and not self.problems

    def lines(self) -> list:
        """摆给人看的几行：读到的那一句、试跑、要问的、存不进去的原因。"""
        out = [self.readout] if self.readout else []
        out += [str(x) for x in self.trial if str(x)]
        if self.question:
            out.append(self.question)
        out += [str(p).rstrip("。") + "。" for p in self.problems]
        return out

    def to_args(self) -> dict:
        """交给对话那一侧回传的那一份（`inbox_rule_save` 的参数）。"""
        out: dict = {"kind": self.kind}
        if self.kind == RULE:
            out.update(item=self.item, action=policy.ACTION_ZH.get(self.action, self.action),
                       customers=list(self.customers), conds=[{"item": c, "options": list(o)} for c, o in self.conds],
                       reason=self.reason, also_waive=self.also_waive)
        elif self.kind == ONCE:
            out.update(item=self.item, reason=self.reason)
        elif self.kind == ITEM_ADD:
            out.update(name=self.name, type=custom_items.KIND_ZH.get(self.item_kind, self.item_kind),
                       options=list(self.options), required=self.required,
                       when=({"item": self.conds[0][0], "options": list(self.conds[0][1])} if self.conds else None),
                       hint=self.hint, reason=self.reason)
        elif self.kind == ITEM_STOP:
            out.update(item=self.item, reason=self.reason)
        elif self.kind == ITEM_LEVEL:
            out.update(item=self.item, level=self.level, reason=self.reason)
        elif self.kind == WITHDRAW:
            out.update(ref=self.ref)
        else:
            out.update(question=self.question)
        return out


# ---------------------------------------------------------------- 清单与已有的规则（交给模型看、也用来认）

def _rule_refs(pol) -> dict:
    """能撤的那几条：rule:N → 一句大白话（规则与改动都在）。"""
    out: dict = {}
    plex = _plex(pol.settings)
    layer = pol.layer if pol.layer is not None else custom_items.Layer()
    clex = _clex(pol.settings, layer)
    for r in list(pol.rules) + list(pol.pending):
        if r.page_id is not None:
            tag = "" if r.status == "confirmed" else "（待确认）"
            out[f"rule:{r.page_id}"] = _explain_rule(r, plex) + tag
    for it in list(layer.items) + list(layer.pending_items):
        if it.page_id is not None:
            out[f"rule:{it.page_id}"] = _explain_item(it, clex)
    for st in list(layer.stops) + list(layer.pending_stops):
        if st.page_id is not None:
            out[f"rule:{st.page_id}"] = explain(st)
    for lv in list(layer.levels) + list(layer.pending_levels):
        if lv.page_id is not None:
            out[f"rule:{lv.page_id}"] = explain(lv)
    return out


def _items_block(settings: dict, clex) -> str:
    rows = []
    for s in checklist.load_specs(settings):
        when = custom_items._cond_text(tuple((c, tuple(v)) for c, v in (s.when or {}).items()), clex)  # noqa: SLF001
        rows.append(" | ".join([s.key, s.label, custom_items.KIND_ZH.get(s.kind, s.kind),
                                "、".join(s.options) or "-", custom_items.level_of(s),
                                when or "每单都问", "本厂加的" if s.custom else "随程序发"]))
    return "\n".join(rows) or "（清单是空的）"


def _order_block(order: dict | None) -> str:
    if not order:
        return ""
    lines = [f"这一句是在合同号 {order.get('order_no') or '（没有）'} 的文件夹里说的"
             + (f"（客户：{order.get('customer')}）" if order.get("customer") else "") + "。"]
    classes = order.get("class_values") or {}
    if classes:
        lines.append("这一单已经定下的：" + "；".join(f"{k}是{'、'.join(v)}" for k, v in classes.items() if v))
    missing = [r.spec.label for r in (order.get("items") or []) if getattr(r, "status", "") in (MISSING, PARTIAL)]
    if missing:
        lines.append("这一单没收到 / 没收齐的：" + "、".join(missing))
    return "\n".join(lines) + "\n"


_PROMPT = """你在替一家工厂的 AI收件箱整理「收件核对」的规矩。用户用一句话说了想改什么，你把它翻成一个 JSON。
只输出一个 JSON 对象，不要别的字。

收件清单上现在有这些项（键 | 名字 | 类型 | 选项 | 级别 | 什么时候问 | 来历）：
{items}

已经有的收件规则与改动（编号 | 意思）：
{rules}

{order}用户这一句：
{text}

JSON 的写法（kind 只能是下面七种之一；别的格只在用得着时写）：
- "rule"：某一项没收到算不算缺。格：item（清单里的键或名字）、action（只能写 不算缺 / 没收齐不算缺 / 算缺）、
  customers（只管哪几家客户：客户名的列表，所有客户写 []）、conds（条件：列表，每条 {{"item": 单选题的键或名字, "options": [选项…]}}，
  不限写 []）、reason（为什么；用户说了就照抄，没说写 ""）。
  「不用追 / 不用催 / 没有也行 / 不算缺」是 不算缺；「给一部分就行 / 不齐也行」是 没收齐不算缺；「一定要有 / 必须给 / 要追」是 算缺。
  「中空单」「中空的单子」这类说的是条件 加工是中空；点名了客户（「某某门窗的单子」）就写进 customers。
- "once"：只这一单不算缺（用户说「这单 / 这一单 / 这次」）。格：item、reason。
- "item_add"：清单上加一项。格：name（名字，20 字以内）、type（填空 / 单选 / 附件）、options（单选的选项）、
  required（true / false，没说按 true）、when（{{"item": …, "options": […]}}，每单都问写 null）、hint（在文件里怎么认，没说写 ""）、reason。
- "item_stop"：清单上停掉随程序发的一项（以后不问、不读）。格：item、reason。
- "item_level"：改一项的级别。格：item、level（重要 / 必答 / 可不填）、reason。
- "withdraw"：撤掉上面列着的某一条。格：ref（那一条的编号，写成 "rule:编号"）。
- "unclear"：这句话说的不是上面这些事、说的项不在清单上、或者有歧义。格：question（用一句中文问清楚）。

规矩：
1. 只认清单上有的项，名字照清单里的写；清单上没有的就写 unclear 问清楚，不要猜一个相近的项。
2. 用户没说的不要替他补：没说条件就 []，没说客户就 []，没说理由就 ""。
3. 一句话只做一件事；说了两件就 unclear，让他分开说。
4. 「不查 / 不要查 / 不问了 / 去掉这一项」说的是停掉这一项（item_stop）；「不算缺 / 不用追」说的是没收到也不催（rule）。拿不准就 unclear。"""


def prompt_for(text: str, pol, settings: dict | None = None, order: dict | None = None) -> str:
    settings = settings if settings is not None else (pol.settings or policy._settings(None))  # noqa: SLF001
    clex = _clex(settings, pol.layer)
    refs = _rule_refs(pol)
    rules = "\n".join(f"{k} | {v}" for k, v in refs.items()) or "（还没有）"
    return _PROMPT.format(items=_items_block(settings, clex), rules=rules, order=_order_block(order),
                          text=str(text or "").strip())


def _ask_model(prompt: str, settings: dict, *, cfg: dict | None = None, should_stop=None) -> tuple:
    """问一次模型：(回的 JSON 对象或 None, 没成时那一句)。模型用读文件那一路配的那一个（inbox.yaml 的 `ai.model`）。"""
    from bll.ai.llm_client import LlmError, chat, extract_json_object
    from bll.knowledge.rule_keys import model_ready

    ok, why = model_ready(cfg)
    if not ok:
        return None, f"{NO_MODEL_SAID}（{why}）"
    ai = (settings or {}).get("ai") or {}
    try:
        result = chat([{"role": "user", "content": prompt}], cfg=cfg, json_mode=True, temperature=0.0,
                      model=str(ai.get("model") or ""), thinking=False, should_stop=should_stop,
                      stream_cb=lambda _piece: None)
    except LlmError as exc:
        return None, f"这一句没整理成：{exc}"
    if getattr(result, "stopped", False):
        return None, "已停下来了"
    obj = extract_json_object(str(getattr(result, "content", "") or ""))
    if not isinstance(obj, dict):
        print(f"[inbox.plain] 模型输出不是约定的 JSON: {str(getattr(result, 'content', ''))[:200]!r}",
              file=sys.stderr, flush=True)
        return None, "这一句没整理成：模型这次没有按格式回答"
    return obj, ""


def draft(text: str, *, pol, settings: dict | None = None, order: dict | None = None, cfg: dict | None = None,
          should_stop=None, who: str = "", switch: bool | None = None) -> Draft:
    """一句话 → 草稿（问一次模型，再由程序认）。`pol`：`policy.load` 读到的那一份（规则、检查项、清单）。
    `order`：从哪一单说的（`order_ctx` 拼的那一份）；没有就只管公司规矩。"""
    text = str(text or "").strip()
    if not text:
        return Draft(kind=UNCLEAR, text=text, problems=[EMPTY_SAID])
    settings = settings if settings is not None else (pol.settings or policy._settings(None))  # noqa: SLF001
    raw, why = _ask_model(prompt_for(text, pol, settings, order), settings, cfg=cfg, should_stop=should_stop)
    if raw is None:
        return Draft(kind=UNCLEAR, text=text, problems=[why])
    return build(raw, pol, settings=settings, order=order, text=text, who=who, switch=switch)


# ---------------------------------------------------------------- 认（程序，零模型）

def _as_list(value) -> list:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(x).strip() for x in value if str(x or "").strip()]
    text = str(value).strip()
    return [t.strip() for t in policy._NAME_SPLIT.split(text) if t.strip()] if text else []  # noqa: SLF001


def _resolve_item(text: str, plex) -> tuple:
    """「封胶」/「sealant」/「封胶（sealant）」→ (键, 问题)。只认这台电脑的清单里在用的项。"""
    t = str(text or "").strip()
    if not t:
        return "", "没说是哪一项"
    m = policy._KEYED.match(t)  # noqa: SLF001
    if m:
        t = m.group(2)
    if t in plex.specs:
        return t, ""
    want = norm_text(t)
    for spec in list(plex.specs.values()) + list(plex.tmpl.values()):
        if norm_text(spec.label) == want:
            if spec.key in plex.specs:
                return spec.key, ""
            return "", f"清单上现在没有「{t}」这一项"
    return "", f"清单上没有「{t}」这一项"


def _conds_lines(raw_conds, plex) -> tuple:
    """模型交的条件 → (「加工是中空、夹层中空；运输是客户自提」那一行, [问题])。项认键或名字，选项原样交给解析器认。"""
    pieces: list = []
    problems: list = []
    for c in raw_conds or []:
        if isinstance(c, dict):
            item, opts = c.get("item"), _as_list(c.get("options"))
        elif isinstance(c, (list, tuple)) and len(c) == 2:
            item, opts = c[0], _as_list(c[1])
        else:
            problems.append(f"条件「{c}」认不出")
            continue
        key, bad = _resolve_item(item, plex)
        if bad:
            problems.append(f"条件里{bad}")
            continue
        if not opts:
            problems.append(f"条件「{_label_of(key, plex)}」后面没写选项")
            continue
        pieces.append(f"{_label_of(key, plex)}是{'、'.join(opts)}")
    return "；".join(pieces), problems


def _rule_page(d: Draft, pol, settings, plex, *, who: str, order_no: str, switch) -> None:
    body = "\n".join([policy.HEADER, f"{policy.F_ITEM}：{_label_of(d.item, plex)}（{d.item}）",
                      f"{policy.F_ACTION}：{policy.ACTION_ZH.get(d.action, d.action)}",
                      f"{policy.F_CUSTOMER}：{'、'.join(d.customers) or policy.ALL_CUSTOMERS}",
                      f"{policy.F_COND}：{d.conds_text or policy.NO_CONDITION}",
                      f"{policy.F_REASON}：{d.reason}"])
    rule, bad = policy.parse_body(body, lex=plex)
    if rule is None:
        d.problems.extend(bad)
        return
    d.rule = rule
    d.conds = rule.conds
    d.customers = rule.customers
    page = policy.make_page(rule, updated_by=who, order=order_no, lex=plex)
    d.page = page
    d.problems.extend(policy.write_problems(page, settings=settings, switch=switch))
    same, _opposite = policy.find_same(pol, rule)
    if same:
        hit = same[0]
        from bll.knowledge.model import STATUS_ZH

        d.problems.append(f"同一项、同一个范围、同样处理的「{hit.name}」（编号 {hit.page_id}，"
                          f"{STATUS_ZH.get(hit.status, hit.status)}）已经有了")
    d.readout = _explain_rule(rule, plex)


def _trial(d: Draft, order: dict, settings) -> None:
    items = list(order.get("items") or [])
    if not items or d.rule is None:
        return
    mine = (items, order.get("names") or ())
    others = list(order.get("others") or [])
    d.trial = policy.trial_lines(d.rule, mine, others, settings)
    got, _why = policy.trial(d.rule, items, order.get("names") or (), settings)
    d.also_waive = bool(got) and d.action in (policy.EXCUSE, policy.PARTIAL_OK)


def build(raw: dict, pol, *, settings: dict | None = None, order: dict | None = None, text: str = "",
          who: str = "", switch: bool | None = None) -> Draft:
    """模型（或对话那一侧）交来的一份 → 核过的草稿。零模型、零查库：清单与已有的规则都在 `pol` 里。
    认不出的、存不进去的都写进 `problems`，一个字不猜。"""
    settings = settings if settings is not None else (pol.settings or policy._settings(None))  # noqa: SLF001
    raw = raw if isinstance(raw, dict) else {}
    kind = _KIND_WORDS.get(str(raw.get("kind") or "").strip().lower(), "")
    d = Draft(kind=kind or UNCLEAR, text=text, reason=str(raw.get("reason") or "").strip())
    plex = _plex(settings)
    layer = pol.layer if pol.layer is not None else custom_items.Layer()
    clex = _clex(settings, layer)
    order_no = str((order or {}).get("order_no") or "")
    if not kind:
        d.problems.append("没听懂这一句要改什么" if not raw else f"认不出要做的是哪一种改动（{raw.get('kind')}）")
        return d
    if kind == UNCLEAR:
        d.question = str(raw.get("question") or "").strip() or "没听懂这一句，换个说法再写一遍"
        return d
    if kind in (RULE, ONCE):
        d.item, bad = _resolve_item(raw.get("item"), plex)
        if bad:
            d.problems.append(bad)
            return d
        d.label = _label_of(d.item, plex)
    if kind == RULE:
        d.action = policy._ACTION_WORDS.get(policy._squash(raw.get("action")), "")  # noqa: SLF001
        if not d.action:
            d.problems.append(f"处理只认 {' / '.join(policy.ACTION_ZH.values())}，这一句认不出是哪一种")
            return d
        d.customers = tuple(_as_list(raw.get("customers")))
        d.conds_text, bad = _conds_lines(raw.get("conds"), plex)
        if bad:
            d.problems.extend(bad)
            return d
        _rule_page(d, pol, settings, plex, who=who, order_no=order_no, switch=switch)
        if d.rule is not None and order:
            _trial(d, order, settings)
        return d
    if kind == ONCE:
        if not order:
            d.problems.append("「只这一单」要在一单的文件夹里说")
            return d
        row = next((r for r in (order.get("items") or []) if r.spec.key == d.item), None)
        if row is None:
            d.problems.append(f"这一单的页签上没有「{d.label}」这一项")
            return d
        ok, half, why = policy.waivable(row, [r.spec for r in order.get("items") or []], settings)
        if not ok:
            d.problems.append(why)
            return d
        if row.status not in (MISSING, PARTIAL):
            d.problems.append(f"这一单「{d.label}」{checklist.STATUS_ZH.get(row.status, row.status)}，不用标")
            return d
        d.half = half
        d.readout = f"这一单「{d.label}」{'没收齐' if half else '没收到'}不算缺（只这一单）。"
        return d
    if kind == ITEM_ADD:
        when_text, bad = "", []
        when = raw.get("when")
        if when:
            when_text, bad = _conds_lines([when] if isinstance(when, dict) else when, plex)
        if bad:
            d.problems.extend(bad)
            return d
        d.name = str(raw.get("name") or "").strip()
        kind_word = str(raw.get("type") or raw.get("item_kind") or "填空").strip()
        lines = [custom_items.HEADER, f"{custom_items.F_NAME}：{d.name}", f"{custom_items.F_KIND}：{kind_word}"]
        opts = _as_list(raw.get("options"))
        if opts:
            lines.append(f"{custom_items.F_OPTIONS}：{'、'.join(opts)}")
        req = raw.get("required", True)
        d.required = bool(req) if not isinstance(req, str) else req.strip().lower() not in ("false", "否", "no", "0")
        lines += [f"{custom_items.F_REQUIRED}：{'是' if d.required else '否'}",
                  f"{custom_items.F_WHEN}：{when_text or custom_items.NO_CONDITION}"]
        d.hint = str(raw.get("hint") or "").strip()
        if d.hint:
            lines.append(f"{custom_items.F_HINT}：{d.hint}")
        lines.append(f"{custom_items.F_REASON}：{d.reason}")
        obj, bad = custom_items.parse_body("\n".join(lines), clex)
        if obj is None:
            d.problems.extend(bad)
            return d
        d.obj, d.item_kind, d.options, d.conds = obj, obj.kind, tuple(obj.options), tuple(obj.conds)
        d.page = custom_items.make_page(obj, updated_by=who, lex=clex)
        d.problems.extend(policy.write_problems(d.page, settings=settings, switch=switch))
        d.readout = _explain_item(obj, clex)
        return d
    if kind in (ITEM_STOP, ITEM_LEVEL):
        want = str(raw.get("item") or "").strip()
        pool = dict(clex.tmpl)
        pool.update(clex.builtins)
        pool.update(clex.customs)
        if want in pool:
            want = f"{pool[want].label}（{want}）"        # 交来的是键：写成解析器认的「名字（键）」
        if kind == ITEM_STOP:
            body = "\n".join([custom_items.HEADER, f"{custom_items.F_STOP}：{want}", f"{custom_items.F_REASON}：{d.reason}"])
        else:
            d.level = policy._squash(raw.get("level"))  # noqa: SLF001
            body = "\n".join([custom_items.HEADER, f"{custom_items.F_ADJUST}：{want}",
                              f"{custom_items.F_LEVEL}：{d.level}", f"{custom_items.F_REASON}：{d.reason}"])
        obj, bad = custom_items.parse_body(body, clex)
        if obj is None:
            d.problems.extend(bad)
            return d
        d.obj, d.item, d.label = obj, obj.key, obj.label or obj.key
        d.page = custom_items.make_page(obj, updated_by=who, lex=clex)
        d.problems.extend(policy.write_problems(d.page, settings=settings, switch=switch))
        if kind == ITEM_STOP and d.item in {s.key for s in layer.stops}:
            d.problems.append(f"「{d.label}」已经停用了")
        if kind == ITEM_LEVEL:
            got = next((lv for lv in list(layer.pending_levels) + list(layer.levels) if lv.key == d.item), None)
            d.base_ref = f"rule:{got.page_id}" if got is not None and got.page_id is not None else ""
        d.readout = explain(obj, clex=clex)
        return d
    # withdraw
    ref = str(raw.get("ref") or "").strip()
    if ref.isdigit():
        ref = f"rule:{ref}"
    refs = _rule_refs(pol)
    if ref not in refs:
        d.problems.append(f"没有编号为「{ref}」的收件规则或改动" if ref else "没说要撤哪一条")
        return d
    d.ref = ref
    d.readout = f"撤掉编号 {ref.split(':', 1)[1]}：{refs[ref]}"
    return d


def from_args(args: dict, pol, *, settings: dict | None = None, order: dict | None = None, who: str = "",
              switch: bool | None = None) -> Draft:
    """对话那一侧回传的那一份（`Draft.to_args` 的形状，或模型自己填的）→ 草稿。同 `build`。"""
    args = dict(args or {})
    d = build(args, pol, settings=settings, order=order, text=str(args.get("text") or ""), who=who, switch=switch)
    if d.kind == RULE and d.rule is not None and not order:
        d.also_waive = False
    if d.kind == RULE and args.get("also_waive") is False:
        d.also_waive = False
    return d


# ---------------------------------------------------------------- 存

def _who() -> str:
    try:
        from bll.knowledge.sources import current_proposer_label

        return current_proposer_label()
    except Exception:  # noqa: BLE001
        return ""


def commit(conn, d: Draft, *, who: str = "", order_id: int | None = None) -> tuple:
    """把草稿存进去。返回 (成没成, 那一句)。走的都是原来那几条路（权限、审核、句式闸门一道不少）。"""
    if not d.ok:
        return False, "；".join(str(p) for p in d.problems) or d.question or "这一份存不了"
    who = who or _who()
    try:
        if d.kind == RULE:
            return _commit_rule(conn, d, who=who, order_id=order_id)
        if d.kind == ONCE:
            return commit_once(conn, d, order_id=order_id, who=who)
        if d.kind == ITEM_ADD:
            return custom_items.save_item(conn, d.obj)
        if d.kind == ITEM_STOP:
            done, said = custom_items.stop_items(conn, [d.item], reason=d.reason)
            return bool(done), said
        if d.kind == ITEM_LEVEL:
            done, said = custom_items.save_levels(conn, [(d.item, d.base_ref)], d.level, reason=d.reason)
            return bool(done), said
        if d.kind == WITHDRAW:
            from bll.rules import store

            said = store.delete(conn, [d.ref], updated_by=who)
            return said.startswith(("已删掉", "撤回了")), said
    except Exception:  # noqa: BLE001 - 堆栈只进日志，界面给人话（铁律 6）
        _LOG.exception("一句话写规则：存的时候出错")
        return False, "没存成：写库出错了"
    return False, "这一份存不了"


def _commit_rule(conn, d: Draft, *, who: str, order_id) -> tuple:
    from bll.inbox import answers
    from bll.knowledge.model import STATUS_ZH
    from bll.rules import store

    pol = policy.load(conn)
    same, _opp = policy.find_same(pol, d.rule)
    if same:
        hit = same[0]
        return False, (f"没再交：同一项、同一个范围、同样处理的「{hit.name}」（编号 {hit.page_id}，"
                       f"{STATUS_ZH.get(hit.status, hit.status)}）已经有了")
    page = replace(d.page, updated_by=who or d.page.updated_by)
    ok, said = store.add_page(conn, page, updated_by=who, order_id=int(order_id) if order_id is not None else None)
    if not ok:
        return False, said
    live, said = custom_items.confirm_if_reviewer(conn, str(page.id or ""), said)
    if d.also_waive and order_id is not None and d.item:
        try:
            answers.waive(conn, int(order_id), d.item, d.reason, label=d.label, rule_id=page.db_id)
            said = f"{said} 这一单已标「{d.label}」不算缺。"
        except Exception:  # noqa: BLE001 - 规则已经交进去了，只说这一单没标成
            _LOG.exception("一句话写规则：标这一单不算缺出错")
            said = f"{said} 这一单没标成不算缺：写库出错了。"
    return True, said


def commit_once(conn, d: Draft, *, order_id, who: str = "") -> tuple:
    """「只这一单不算缺」：对话那一侧用（页签那一侧走资源页自己的 `_inbox_write`，当场重算）。"""
    from bll.inbox import answers

    if order_id is None:
        return False, "「只这一单」要在一单的文件夹里说"
    answers.waive(conn, int(order_id), d.item, d.reason, label=d.label, actor=who)
    return True, f"已标「{d.label}」这一单{'没收齐' if d.half else ''}不算缺"


# ---------------------------------------------------------------- 这一单的数据（页签与对话两侧共用）

def order_ctx(res, others=()) -> dict | None:
    """`service.evaluate` 的结果 → `draft` / `build` 要的 `order`：合同号、客户、已定下的那几项、每一项的状态、
    试跑要的另外几单。`others` = 这次核对过的另外几单的结果。"""
    if res is None:
        return None
    return dict(order_id=int(res.order_id), order_no=str((res.order or {}).get("contract_no") or ""),
                customer=str(getattr(res, "customer_label", "") or ""), items=list(res.items),
                names=policy.customer_names(res, res.items),
                class_values={_label_for(res, k): tuple(v) for k, v in (res.class_values or {}).items() if v},
                others=[(list(o.items), policy.customer_names(o, o.items)) for o in others or () if o is not None])


def _label_for(res, key: str) -> str:
    return next((r.spec.label for r in res.items if r.spec.key == key), key)


__all__ = ["KINDS", "KIND_ZH", "RULE", "ONCE", "ITEM_ADD", "ITEM_STOP", "ITEM_LEVEL", "WITHDRAW", "UNCLEAR",
           "Draft", "explain", "prompt_for", "draft", "build", "from_args", "commit", "commit_once", "order_ctx"]
