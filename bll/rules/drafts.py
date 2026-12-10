"""草稿规则只在这一次试转里生效（2026-10-16「规则学习」第 ② 件）。

为什么要有：照 ALA 那一单审规则时，最值钱的一步是**按新规则把原件重转一遍、再拿另一单回归**——
青岛沐鑫那一单回归时转出了原件没有的「信义原片」，是规则示例里 ALA 的原话被抄了过去。
明言AI 原先只能用已经生效的规则转格式，草稿想试就得先交上去生效，等于拿公司规则当试验田。

做法：一个 `ContextVar` 装着这一次的草稿改动（替换某一条 / 新加一条 / 关掉某一条），
`bll/knowledge/sources.load_pages` 合完页之后照它改一遍（`apply`）——装配、复查、程序执行的规则读的都是这一份，
草稿就在这一次转换里真的生效，**库里、快照里一个字节都不动**，出了 `with drafted(...)` 就没了。
`ContextVar` 只在当前线程（与它派生的上下文）里有效：后台另起的线程要自己再 `with drafted(...)` 一次（`trial` 就是这么做的）。
**试转不进回执**：`with drafted(...)` 里转的（草稿前照现有规则那一次也算）不记 `转格式记录.log` 与知识引用回执
（`in_trial`）——那两份是规则效果账的真身，会补传进公司库。

草稿怎么来：模型交的参数与 `skill_propose` 同一套（标题、正文、用在哪、改哪一条、程序执行的类型与参数），
`build` 照 `bll/rules/assistant.draft_page` 摆成页；改已有的那一条时没给的「用在哪」照那一条原来的（`with_base_scope`）。
随程序发的程序规则（`shipped:…`）不能替换、不能关（同 `skill_propose` 那道闸：本厂要另一种写法就另提一条）。
纯 bll、零 Qt、不写库。
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace

from bll.knowledge.model import Page, is_rule

#: 这一次转换的草稿改动（见文件头）
_ACTIVE: ContextVar[tuple] = ContextVar("rule_draft_edits", default=())
#: 这一段是试转（草稿前那一次照现有规则转的也算）：回执不记、效果账不算（`in_trial`）
_TRIAL: ContextVar[bool] = ContextVar("rule_trial_run", default=False)

ADD, REPLACE, CLOSE = "add", "replace", "close"


@dataclass(frozen=True)
class Edit:
    """一处草稿改动：`action` 是 add / replace / close；`target` 是被替换 / 关掉的那一条的编号（rule:N / local:…）。"""

    action: str
    target: str = ""
    page: Page | None = None
    label: str = ""          # 说给人听的：「改 rule:9『加工要求规则按此顺序』」「新加『弯钢玻璃的半径写在编号下面』」


@contextmanager
def drafted(edits):
    """这一段里 `load_pages` 交出的规则按 `edits` 改过（`edits` 空着 = 照现有规则，回归时「草稿前」那一次）。
    这一段里的转换都算试转（`in_trial`）。出了这一段原样。"""
    token = _ACTIVE.set(tuple(edits or ()))
    flag = _TRIAL.set(True)
    try:
        yield
    finally:
        _TRIAL.reset(flag)
        _ACTIVE.reset(token)


def active() -> tuple:
    return _ACTIVE.get()


def in_trial() -> bool:
    """现在是不是在试转里。转格式的回执（`转格式记录.log`）与知识引用回执看它：试转不记——
    回执是规则效果账（`rule_stats` / `bll/rules/usage` 补传进公司库）的真身，草稿的版本记进去就成了一条不存在的规则在被用，
    草稿前那一次照现有规则转的也是试出来的，不是真用了一次。"""
    return _TRIAL.get()


def _hits(page: Page, target: str) -> bool:
    if page.id == target:
        return True
    if target.startswith("rule:") and is_rule(page) and page.source == "db":
        try:
            return page.db_id == int(target.split(":", 1)[1])
        except (TypeError, ValueError):
            return False
    return False


def apply(pages: list) -> list:
    """把这一次的草稿改动套到合好的页上（`sources.load_pages` 最后调）。没有草稿时原样交回、不复制。"""
    edits = active()
    if not edits:
        return pages
    out = list(pages)
    for edit in edits:
        if edit.action == ADD and edit.page is not None:
            out.append(edit.page)
            continue
        at = [i for i, p in enumerate(out) if _hits(p, edit.target)]
        for i in reversed(at):
            del out[i]
        if edit.action == REPLACE and edit.page is not None:
            out.insert(at[0] if at else len(out), edit.page)
    return out


def base_of(conn, raw) -> tuple[Page | None, str]:
    """改 / 关的是哪一条 → (那一条现在的页, 认不出时那一句)。"""
    from bll.knowledge.sources import load_shipped
    from bll.rules import store as rules_store

    ref = str(raw or "").strip()
    if ref.isdigit():
        ref = f"rule:{ref}"
    if ref.startswith("shipped:"):
        # 只说原因（试转的结果印在确认卡上，铁律 12）；「本厂另写一条」写在工具说明里
        return None, f"{ref} 是随程序发的程序规则，草稿里不能替换也不能关。"
    if ref.startswith("local:"):
        files, _problems = load_shipped()
        hit = next((p for p in files if p.id == ref), None)
        return (hit, "") if hit is not None else (None, f"规则库里没有「{ref}」这一条。")
    try:
        page = rules_store.page_of(conn, ref)
    except Exception as exc:  # noqa: BLE001
        from bll import errtext

        return None, f"读不出 {ref}（{errtext.said(exc)}）。"
    if page is None:
        return None, f"没有编号为 {ref} 的规则。"
    return page, ""


def build(conn, drafts: list, *, owner: str = "") -> tuple[list[Edit], list[str]]:
    """模型交来的几份草稿 → 改动。回 (改动, 交不上的那几句)。一份都没问题才算能试（调用方看第二格是不是空的）。

    每份草稿：`{rule_id?, close?, title, body, feature?, layout?, stage?, enforce?, type?, params?, mine?}`
    ——给了 rule_id 是替换那一条（`close: true` 是关掉它，这一次不带）；没给就是新加一条。"""
    from bll.rules import assistant

    edits: list[Edit] = []
    problems: list[str] = []
    for n, raw in enumerate(drafts or [], start=1):
        if not isinstance(raw, dict):
            problems.append(f"第 {n} 份草稿不是一份参数（要 title / body 这样的几格）。")
            continue
        base = None
        if str(raw.get("rule_id") or "").strip():
            base, why = base_of(conn, raw.get("rule_id"))
            if why:
                problems.append(f"第 {n} 份：{why}")
                continue
        if raw.get("close") in (True, "true", "是", 1) and base is not None:
            edits.append(Edit(CLOSE, base.id, None, f"关掉 {base.id}「{base.title}」"))
            continue
        args = assistant.with_base_scope(dict(raw), base)
        page, bad = assistant.draft_page(args)
        if bad:
            problems.append(f"第 {n} 份：程序规则的参数对不上：" + "；".join(bad))
            continue
        if not page.title or not page.body:
            problems.append(f"第 {n} 份：草稿要有标题和正文。")
            continue
        page.status = "confirmed"
        if base is not None:
            page = replace(page, id=base.id, slug=base.slug, owner=base.owner, source=base.source,
                           db_id=base.db_id, priority=int(raw.get("priority") or base.priority or 2))
            edits.append(Edit(REPLACE, base.id, page, f"改 {base.id}「{base.title}」"))
        else:
            mine = raw.get("mine") in (True, "true", "是", 1)
            page = replace(page, id=f"draft:{n}", owner=owner if mine and owner else "")
            edits.append(Edit(ADD, "", page, f"新加「{page.title}」"))
    return edits, problems
