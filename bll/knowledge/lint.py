"""知识页保存那一刻的提醒。只提醒，不拦、不改一个字（同 `bll/formats/rules_lint.py` 的口径）。

四件可判定的事：
① 页里写「第 X 条」——知识页没有序号，模型找不到你指的那一条；
② 提到了**程序总是覆盖**的格子（合计、定金余款、固定话术；名单复用 `rules_lint.taken()`）；
③ 转格式的页里写着像金额 / 面积的数——知识页只管写法与取舍，数字由程序算与查，
   写在这里不会被采用，还可能被模型抄进单据（铁律 2 / 3）；
④ 一页比它那个功能的预算还长——除了「必带」永远装不下。
"""

from __future__ import annotations

import re

from bll.formats.rules_lint import _REF_RE, _SAFE_WORDS, LintNote, taken
from bll.knowledge.config import budget_for
from bll.knowledge.model import FEATURE_ZH, Page

#: 像金额 / 面积的数：「93395.15 元」「1283.86㎡」「19000 块」
_MONEY_RE = re.compile(r"\d[\d,]*(?:\.\d+)?\s*(?:元|块|万元|㎡|平方米|平米|平方)")


def lint_pages(pages: list[Page], *, cfg: dict | None = None) -> list[LintNote]:
    notes: list[LintNote] = []
    taken_now = taken()
    for page in pages:
        where = f"「{page.label}」"
        body = f"{page.title}\n{page.body}"
        if _REF_RE.search(body):
            got = _REF_RE.search(body).group(0)
            notes.append(LintNote(where, (
                f"写着「{got}」，可是知识页没有序号，模型找不到你指的那一条"
                "——把那条的内容直接写进来")))
        formatish = page.feature in ("format", "any")
        if formatish and not any(w in body for w in _SAFE_WORDS):
            for words, who in taken_now:
                hit = next((w for w in words if w in body), "")
                if hit:
                    notes.append(LintNote(where, (
                        f"提到了「{hit}」，而这一格由程序算，写在这里不会生效：{who}。确认一下是不是你要的")))
                    break
        if formatish:
            money = _MONEY_RE.search(page.body)
            if money:
                notes.append(LintNote(where, (
                    f"写着「{money.group(0).strip()}」这样一个像金额或面积的数——知识页只管写法与取舍，"
                    "数字由程序算与查，这个数不会被采用，还可能被模型抄进单据")))
        if page.feature != "any":
            budget = budget_for(page.feature, cfg)
            if budget and page.chars > budget and int(page.priority or 0) < 3:
                notes.append(LintNote(where, (
                    f"这一页 {page.chars} 字，比{FEATURE_ZH.get(page.feature, page.feature)}的预算"
                    f" {budget} 字还长，除了改成「必带」否则永远装不下——拆短一点")))
    return notes


def say(notes: list[LintNote], limit: int = 3) -> str:
    """几条提醒 → 一句中文。空列表返回空串。"""
    if not notes:
        return ""
    head = f"　要注意的：有 {len(notes)} 处可能不生效或指不明白——"
    shown = "；".join(f"{n.where}：{n.what}" for n in notes[:limit])
    more = f"；另有 {len(notes) - limit} 处" if len(notes) > limit else ""
    return head + shown + more + "。这只是提醒，照样可以保存。"
