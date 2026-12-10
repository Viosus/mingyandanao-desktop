"""订单助手：问一次模型要推荐（2026-12-09 用户拍板「每次弹出先问模型」）。

什么时候问：卡片要摆出来那一刻（自动打开、或人点开挂着红点的 AI 栏），这一单还有要人办的项（`stage.GAPS`），
而这几项里有缓存里没有推荐的。后台线程上问（调用方给 `should_stop`），界面先摆程序那一份。

交给模型的材料：订单抬头、卡上每一项（名字、状态、选项、现值）、每项的证据（出处、值、原句、推断依据）、这家客户
以前几单的值（`history`）、世上没有的玻璃与「要核一下的」那几行。**不交整份原件**——审单详情已经读过，证据原句就是它。

模型交回 `{"opening", "items": [{"key", "pick", "why", "quote"}]}`。**程序逐条核（铁律 1/2/3，别放松）**：
- 键要是卡上那几项；`pick` 空 = 这一项不推荐；
- 单选题：`pick` 要是清单上的一个选项（「其他：…」后面那句具体的要逐字在材料里）；
- 有冲突的：`pick` 只许是几份资料里写过的那几个说法之一（不许另编第三种）；
- 填空题：`pick` 要逐字出现在材料里（证据、以前几单的值）——**模型不许编数**；
- `quote` 要逐字在材料里，对不上只丢它；`why` 不超过 `WHY_MAX` 字、里面的数要在材料里，对不上只丢它；
- `opening` 不超过 `OPENING_MAX` 字、过 `sanitize`、数要在材料里、不说「AI」「模型」（2026-10-15 不说 AI 怎么干的活）。
核掉的条数只进运行记录，卡上不说。

缓存（公司共享，复用收件箱读后记录那张表 `facts_store`，键 `assist-<库>-<单>`）：一项一份推荐，按这一项材料的指纹认——
人答了一项，别的几项材料没变就不再问；开场那一句按「这一次摆的是哪几项」认，摆的项变了就不摆旧的那一句。
模型没推荐的（`pick` 空）也存，同样的材料不再问。演示模式 / 没配齐（`llm_available`）不问，卡上只有程序那一份。
"""

from __future__ import annotations

import hashlib
import logging
import re
import sys
from dataclasses import dataclass, field

from bll.order_assist.items import Choice, Item, norm

_log = logging.getLogger(__name__)

#: 测试与自检关（conftest 会话级）：关着时一次模型都不问，只用缓存里有的
ENABLED = True
#: 缓存那一行的格式版本（改了交给模型的材料或核法就加一，老的作废）
SPEC_VERSION = 1
KEY_PREFIX = "assist-"
WHY_MAX = 60
OPENING_MAX = 80
_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
#: 开场那一句里不许出现的字样（2026-10-15：不说 AI 怎么干的活）
_SELF_WORDS = ("AI", "ＡＩ", "模型", "人工智能")


@dataclass
class Advice:
    opening: str = ""
    picks: dict = field(default_factory=dict)      # {项的键: {"pick", "why", "quote"}}
    #: 这一份是照哪几项、哪一份材料问的（{项的键: 材料指纹}）：卡片重拼时只用材料没变的那几条（`current`）
    hashes: dict = field(default_factory=dict)

    def empty(self) -> bool:
        return not self.opening and not any(p.get("pick") for p in self.picks.values())


def cache_key(order_id) -> str:
    from bll.store.db_identity import db_key

    return f"{KEY_PREFIX}{db_key()}-{int(order_id)}"


def item_block(it: Item, history: dict | None = None) -> str:
    """一项交给模型的那一段（也是这一项材料的指纹来源）。"""
    from bll.inbox.checklist import STATUS_ZH

    kind = "单选" if (it.kind == "choice" and it.options) else "填空"
    bits = [STATUS_ZH.get(it.status, it.status)] + (["重要"] if it.important else []) + [kind]
    lines = [f"[{it.key}] {it.label}（{'；'.join(bits)}）"]
    if it.kind == "choice" and it.options:
        lines.append("  选项：" + " / ".join(it.options))
    if it.value and it.status != "missing":
        lines.append(f"  现在写的：{it.value}")
    if it.note:
        lines.append(f"  说明：{it.note}")
    for m in it.material:
        lines.append(f"  资料：{m}")
    for value, where in (history or {}).get(it.key, ()):
        lines.append(f"  这家客户{where}：{value}")
    return "\n".join(lines)


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def item_hashes(items, history: dict | None = None, sentences=()) -> dict:
    """每一项材料的指纹。资料里的原句（`items.doc_sentences`）算进每一项：缺的项只能照它们推荐，原句变了要重问。"""
    tail = ("\n" + _digest("\n".join(sentences))) if sentences else ""
    return {it.key: _digest(item_block(it, history) + tail) for it in items}


def set_hash(hashes: dict) -> str:
    return _digest("|".join(f"{k}:{v}" for k, v in sorted(hashes.items())))


def material(res, items, history: dict | None = None, *, glass=(), checks=(), sentences=()) -> str:
    """交给模型的整段材料（订单抬头、各组几项、每项一段、这一单资料里的原句、世上没有的玻璃、要核一下的）。"""
    from bll.order_assist import text as T

    o = res.order or {}
    head = " · ".join(x for x in (str(o.get("customer") or "").strip(), str(o.get("project_name") or "").strip(),
                                  str(o.get("order_no") or "").strip()) if x) or "客户与项目未提供"
    counts = {g: sum(1 for it in items if it.group == g) for g in T.GROUPS}
    lines = [f"【这一单】{head}",
             "【还要办的】" + "、".join(f"{g} {n} 项" for g, n in counts.items() if n)]
    for it in items:
        lines.append(item_block(it, history))
    if sentences:
        lines.append("【这一单资料里的原句】")
        lines += [f"  {s}" for s in sentences]
    if glass:
        lines.append("【世上没有的玻璃】" + "；".join(glass))
    if checks:
        lines.append("【要核一下的】" + "；".join(checks))
    return "\n".join(lines)


def _corpus(items, history: dict | None, sentences=()) -> str:
    """推荐的值、原句、理由里的数要在这里逐字找得到：证据、现值、以前几单的值、选项、这一单资料里的原句。"""
    parts = list(sentences)
    for it in items:
        parts += list(it.material) + [it.value or ""] + list(it.options)
        parts += [c.value for c in it.choices]
        parts += [v for v, _w in (history or {}).get(it.key, ())]
    return norm("\n".join(parts))


def _numbers_ok(text: str, corpus: str) -> bool:
    return all(n in corpus for n in _NUM_RE.findall(text))


def _allowed_pick(it: Item, pick: str, corpus: str) -> str:
    """核一项的推荐值：过了回要写进去的值（单选题是选项原文），过不了回空串。"""
    from bll.inbox import view

    k = norm(pick)
    if not k:
        return ""
    if it.status == "conflict":
        said = [c for c in it.choices if c.kind == "said"]
        hit = next((c for c in said if norm(c.value) == k), None)
        return hit.value if hit is not None else ""
    if it.kind == "choice" and it.options:
        option = next((o for o in it.options if norm(o) == k or norm(view.option_name(o)) == k), None)
        if option is not None:
            return option
        # 「其他：倒棱」：选项那半截要是清单上的，后面那句具体的要逐字在材料里
        head, sep, detail = str(pick).partition("：")
        if sep and detail.strip() and norm(detail) in corpus:
            option = next((o for o in it.options if norm(view.option_name(o)) == norm(head) or norm(o) == norm(head)),
                          None)
            if option is not None:
                return f"{option}：{detail.strip()}"
        return ""
    hit = next((c for c in it.choices if norm(c.value) == k), None)
    if hit is not None:
        return hit.value
    return str(pick).strip() if k in corpus else ""


def gate(raw, items, history: dict | None = None, sentences=()) -> tuple[Advice, int]:
    """核模型交回的那一份。返回 (留下的, 核掉了几条)。"""
    from bll.ai.sanitize import sanitize_reply

    corpus = _corpus(items, history, sentences)
    by_key = {it.key: it for it in items}
    picks: dict = {}
    dropped = 0
    rows = raw.get("items") if isinstance(raw, dict) else None
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict):
            dropped += 1
            continue
        it = by_key.get(str(r.get("key") or "").strip())
        if it is None:
            dropped += 1
            continue
        pick = _allowed_pick(it, str(r.get("pick") or ""), corpus)
        if str(r.get("pick") or "").strip() and not pick:
            dropped += 1
        why = " ".join(sanitize_reply(str(r.get("why") or "")).split())
        if why and (len(why) > WHY_MAX or not _numbers_ok(why, corpus)):
            why = ""
        quote = str(r.get("quote") or "").strip()
        if quote and norm(quote) not in corpus:
            quote = ""
        picks[it.key] = {"pick": pick, "why": why if pick else "", "quote": quote if pick else ""}
    opening = " ".join(sanitize_reply(str((raw or {}).get("opening") or "")).split()) if isinstance(raw, dict) else ""
    if opening and (len(opening) > OPENING_MAX or any(w in opening for w in _SELF_WORDS)
                    or not _numbers_ok(opening, corpus + norm(material_counts(items)))):
        opening = ""
    return Advice(opening=opening, picks=picks), dropped


def material_counts(items) -> str:
    from bll.order_assist import text as T

    return "".join(f"{g}{sum(1 for it in items if it.group == g)}项" for g in T.GROUPS)


# ---------------------------------------------------------------- 缓存

def stored(conn, order_id) -> dict:
    """这一单存着的推荐（没有回 {}）。永不抛。"""
    try:
        from bll.inbox import facts_store

        got = facts_store.get(conn, cache_key(order_id), SPEC_VERSION)
    except Exception:  # noqa: BLE001
        _log.exception("订单助手取推荐出错")
        return {}
    return got if isinstance(got, dict) else {}


def from_record(record: dict, items, history: dict | None = None, sentences=()) -> Advice:
    """缓存里这几项还作数的那几条（材料指纹对得上的）；开场那一句只在「摆的这几项」一模一样时才用。"""
    hashes = item_hashes(items, history, sentences)
    cached = record.get("items") if isinstance(record.get("items"), dict) else {}
    picks = {k: dict(v) for k, v in cached.items()
             if isinstance(v, dict) and k in hashes and v.get("h") == hashes[k]}
    opening = str(record.get("opening") or "") if record.get("set") == set_hash(hashes) else ""
    return Advice(opening=opening, picks=picks, hashes=dict(hashes))


def current(advice: Advice | None, items, history: dict | None = None, sentences=()) -> Advice | None:
    """卡片重拼时（人答了一项、审单详情重算了）：只留材料没变的那几条推荐；摆的项变了就不摆开场那一句。"""
    if advice is None:
        return None
    hashes = item_hashes(items, history, sentences)
    picks = {k: v for k, v in advice.picks.items() if k in hashes and advice.hashes.get(k) == hashes[k]}
    opening = advice.opening if set_hash(hashes) == set_hash(advice.hashes) else ""
    return Advice(opening=opening, picks=picks, hashes=dict(hashes))


def needs_model(record: dict, items, history: dict | None = None, sentences=()) -> bool:
    """这几项里有没有缓存里没推荐过的（材料变了的也算）。"""
    if not items:
        return False
    hashes = item_hashes(items, history, sentences)
    cached = record.get("items") if isinstance(record.get("items"), dict) else {}
    return any(not isinstance(cached.get(k), dict) or cached[k].get("h") != h for k, h in hashes.items())


def _merge_record(record: dict, advice: Advice, items, history: dict | None, sentences=()) -> dict:
    hashes = item_hashes(items, history, sentences)
    cached = dict(record.get("items") or {}) if isinstance(record.get("items"), dict) else {}
    for k, h in hashes.items():
        got = advice.picks.get(k) or {"pick": "", "why": "", "quote": ""}
        cached[k] = {**got, "h": h}
    return {"items": cached, "opening": advice.opening, "set": set_hash(hashes)}


def save(conn, order_id, record: dict, model: str = "") -> str:
    try:
        from bll.inbox import facts_store

        return facts_store.put(conn, cache_key(order_id), record, model=model, spec_version=SPEC_VERSION)
    except Exception:  # noqa: BLE001
        _log.exception("订单助手存推荐出错")
        return ""


# ---------------------------------------------------------------- 问模型

def _rules() -> str:
    from bll.config import load_prompt_text

    text, _where = load_prompt_text("prompt_order_assist.md")
    if text.strip():
        return text.strip()
    return ("帮营运的人把这一单还没办的几项定下来：每一项从它自己的选项或资料里挑一个最可能对的值，挑不准就空着；"
            "理由一句话、不超过 40 字；原句照资料逐字抄。开场一句不超过 60 字，说这一单还要办什么。"
            '只输出 {"opening": "…", "items": [{"key", "pick", "why", "quote"}]}。')


def ask(res, items, history: dict | None = None, *, glass=(), checks=(), should_stop=None,
        cfg: dict | None = None, sentences=()) -> tuple[Advice | None, str, bool]:
    """问一次模型、过闸门。返回 (留下的推荐, 没成时的原因, 没成是不是一时的)。"""
    from bll.ai.llm_client import LlmError, chat, extract_json_object

    prompt = (f"{_rules()}\n\n{material(res, items, history, glass=glass, checks=checks, sentences=sentences)}\n\n"
              "再说一遍：值只从这一项的选项或上面的资料里挑，挑不准就空着；只输出那一个 JSON。")
    try:
        result = chat([{"role": "user", "content": prompt}], cfg=cfg, json_mode=True, temperature=0.0,
                      thinking=False, should_stop=should_stop, stream_cb=lambda _piece: None)
    except LlmError as exc:
        return None, str(exc), getattr(exc, "retryable", True)
    if result.stopped:
        return None, "已停下来了", True
    if result.truncated:
        return None, result.truncated_note, False
    obj = extract_json_object(result.content)
    if not isinstance(obj, dict):
        print(f"[order_assist] 推荐不是约定的 JSON: {result.content[:200]!r}", file=sys.stderr, flush=True)
        return None, "模型这次没有按格式回答", False
    advice, dropped = gate(obj, items, history, sentences)
    if dropped:
        print(f"[order_assist] 核掉 {dropped} 条推荐", file=sys.stderr, flush=True)
    return advice, "", False


def advise_order(conn, res, items, history: dict | None = None, *, glass=(), checks=(), should_stop=None,
                 cfg: dict | None = None, sentences=None) -> Advice:
    """卡片要摆出来那一刻：缓存够用就用缓存，不够就问一次模型（开着、配齐了才问）、存起来。永不抛。
    `sentences` 不给就照 `res` 现取这一单资料里的原句（`items.doc_sentences`）。"""
    try:
        oid = int(res.order_id)
    except (TypeError, ValueError, AttributeError):
        return Advice()
    if sentences is None:
        from bll.order_assist.items import doc_sentences

        sentences = doc_sentences(res)
    sentences = tuple(sentences or ())
    record = stored(conn, oid)
    if not needs_model(record, items, history, sentences):
        return from_record(record, items, history, sentences)
    if not ENABLED:
        return from_record(record, items, history, sentences)
    from bll.ai.availability import llm_available

    ok, _why = llm_available(rules_cfg={})
    if not ok:
        return from_record(record, items, history, sentences)
    advice, why, transient = ask(res, items, history, glass=glass, checks=checks, should_stop=should_stop, cfg=cfg,
                                 sentences=sentences)
    if advice is None:
        if why:
            print(f"[order_assist] 推荐没问成：{why}", file=sys.stderr, flush=True)
        return from_record(record, items, history, sentences)
    save(conn, oid, _merge_record(record, advice, items, history, sentences))
    advice.hashes = item_hashes(items, history, sentences)
    return advice


def apply(items, advice: Advice | None) -> list[Item]:
    """把核过的推荐标到卡上那几项的选项上（就地改，也交回）。推荐的值不在选项里（填空题、资料里找得到的）另接一个。"""
    if advice is None:
        return list(items)
    for it in items:
        got = advice.picks.get(it.key) or {}
        pick = str(got.get("pick") or "").strip()
        if not pick:
            continue
        hit = next((c for c in it.choices if norm(c.value) == norm(pick)), None)
        if hit is None:
            hit = Choice(value=pick, label=pick, kind="advice")
            it.choices.insert(0, hit)
        hit.recommended = True
        hit.why = str(got.get("why") or "")
        if got.get("quote") and not hit.quote:
            hit.quote = str(got["quote"])
    return list(items)
