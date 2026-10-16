"""体检判成「重复」的两条规则：让模型写一份合并稿，人点头才换（2026-10-09 规则中心第 ③ 件）。

为什么要有它：重复的两条一起发给模型，等于同一件事说两遍、写法还不一样；二选一又会丢掉另一条里多写的那几句。
合并稿是 DeepSeek 方案里「编译」那一步唯一能留下来的内核——**但发给模型的仍是人看过的那段字**：
合并稿摆在二选一框里当第三个选项，审核的人读过、点了才换上去，换上去的就是他读过的那一段，不存第二份「编译产物」。

程序那一道闸（铁律 1）：
- 两条原文里的**每个数字**、**每段引号里的字**（「…」“…”`…`），合并稿里都得原样在——丢一个就不给这个选项，并点名丢了什么；
- 合并稿里**多出来的数字**（两条原文里都没有的）一样不给——那是编的；
- 两条用在的地方（功能 / 单据 / 阶段）不一样时不给合并稿：合到哪边是人的决定，不是模型的。
只给「重复」的那一种：矛盾的两条合并，等于让模型替人决定照哪边——那是审核的事。
2026-10-15 用户：界面上不说 AI 怎么干的活（铁律 12 延伸）——没写成的那几句改成「合并稿没写成：原因」，不再拿 AI 当主语。

纯 bll、零 Qt。
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field

from bll.knowledge.model import Page

_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
_QUOTE_RES = (re.compile(r"「([^」]+)」"), re.compile(r"“([^”]+)”"), re.compile(r"`([^`]+)`"))


@dataclass
class Merged:
    ok: bool = False
    title: str = ""
    body: str = ""
    note: str = ""                                  # 没给合并稿时说给人听的一句
    missing: list[str] = field(default_factory=list)


def _numbers(text: str) -> set[str]:
    return set(_NUM_RE.findall(str(text or "")))


def _quoted(text: str) -> set[str]:
    out: set[str] = set()
    for rx in _QUOTE_RES:
        out.update(m.strip() for m in rx.findall(str(text or "")) if m.strip())
    return out


def gate(a: Page, b: Page, title: str, body: str) -> list[str]:
    """合并稿过不过得了程序那一道：回「为什么不给」的几句；空 = 给。"""
    merged = f"{title}\n{body}"
    bodies = f"{a.body}\n{b.body}"
    src = f"{a.title}\n{a.body}\n{b.title}\n{b.body}"
    problems: list[str] = []
    # 丢没丢只看两条的正文（标题里的「2」这类编号不算规则内容）；多没多出来连标题一起算（标题里有的不算编的）
    lost_num = sorted(n for n in _numbers(bodies) if n not in _numbers(merged))
    if lost_num:
        problems.append("丢了数字 " + "、".join(lost_num))
    lost_q = sorted(q for q in _quoted(f"{a.body}\n{b.body}") if q not in merged)
    if lost_q:
        problems.append("丢了原文 " + "、".join(f"「{q}」" for q in lost_q))
    extra = sorted(n for n in _numbers(merged) if n not in _numbers(src))
    if extra:
        problems.append("多出了原文里没有的数字 " + "、".join(extra))
    return problems


def same_scope(a: Page, b: Page) -> bool:
    return (a.feature, a.layout, a.stage, a.doc_kind) == (b.feature, b.layout, b.stage, b.doc_kind)


_PROMPT = """下面两条 AI 规则说的是同一件事（审核的人要把它们合成一条）。请写一条合并后的规则：
1. 两条里说到的每一点都要在，一点都不许丢；数字、引号里的字一个字不改照抄；
2. 不要加两条里都没有的内容，不要替任何一边补理由；
3. 两条说法有出入的地方，原样两种都写上（别替人挑一边）；
4. 标题一句话；正文可以分几行。

只输出一个 JSON 对象：{{"title": "…", "body": "…"}}

【第一条】【{ta}】
{ba}

【第二条】【{tb}】
{bb}
"""


def draft(a: Page, b: Page, *, cfg: dict | None = None, llm_cfg: dict | None = None, chat_fn=None,
          should_stop=None) -> Merged:
    """让模型写合并稿，过程序那一道。永不抛。"""
    if not same_scope(a, b):
        return Merged(note="两条用在的地方不一样，没给合并稿。")
    try:
        from bll.rules.audit import _model_of  # noqa: PLC0415 - 同体检一个模型

        model, llm_cfg, _shown = _model_of(cfg, llm_cfg)
    except Exception:  # noqa: BLE001
        model, llm_cfg = "", llm_cfg or {}
    if (llm_cfg or {}).get("mock"):
        return Merged(note="合并稿没写成：演示模式不调用模型。")
    prompt = _PROMPT.format(ta=a.title, ba=a.body.strip(), tb=b.title, bb=b.body.strip())
    fn = chat_fn
    if fn is None:
        from bll.ai.llm_client import chat as fn
    try:
        result = fn([{"role": "user", "content": prompt}], cfg=llm_cfg, temperature=0.0, model=model,
                    thinking=False, should_stop=should_stop)
    except Exception as exc:  # noqa: BLE001
        print(f"[rule-merge] 让 AI 写合并稿没成: {exc!r}", file=sys.stderr, flush=True)
        return Merged(note="合并稿没写成：连不上模型服务或超时了。")
    if getattr(result, "stopped", False) or getattr(result, "truncated", False):
        return Merged(note="合并稿没写完。")
    from bll.ai.llm_client import extract_json_object

    obj = extract_json_object(str(getattr(result, "content", "") or ""))
    title = str((obj or {}).get("title") or "").strip()
    body = str((obj or {}).get("body") or "").strip()
    if not title or not body:
        return Merged(note="合并稿没写成：模型回的不是能读的合并稿。")
    try:
        from bll.ai.sanitize import sanitize_reply

        body = sanitize_reply(body).strip() or body
    except Exception:  # noqa: BLE001
        pass
    problems = gate(a, b, title, body)
    if problems:
        return Merged(title=title, body=body, note="合并稿没过程序那一道：" + "；".join(problems) + "。",
                      missing=problems)
    return Merged(ok=True, title=title, body=body)
