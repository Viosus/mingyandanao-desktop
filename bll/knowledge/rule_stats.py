"""每条 AI 规则的效果账要记的那几样：这一次带了哪一版、复查查出哪几条没守住（2026-10-07）。

由来：用户给的那份「上下文过长」建议单里第 10 条（规则版本、能回溯是哪次改动让效果变差）与第 13 条
（记每条规则的命中率与违反率，长期无效或高冲突的给管理员一个清理的依据）。查下来回执早就记了
「这一次带了哪几条规则」，缺两样：① 记的只是规则的 id，规则被人改过之后，新旧两版的账混在一起；
② 复查（`bll/formats/rule_review.py`）查出哪条没守住，只说给人听、没记下来。两样都补在
`转格式记录.log`（`bll/formats/convert_log.py`）上，这里只负责**算出要记的那几样**（版本指纹、复查结果按规则 id 收好）。

口径：
- **版本 = 标题 + 正文的指纹**（`version_of`，sha1 前 8 位）。不用库里的 `updated_at`：随包规则没有它、
  本机文件的改动时间换机就变；指纹对同一段字恒同一个值，改一个字就换一个。
- **只数复查真跑过的那几次**算「查了几次」——没开复查的版式（订货明细、整理成文）只记「带了」，
  拿它当分母会把违反率算低。
- **不自动改规则的状态**：数字给人看，删不删、改不改由有权限的人定（铁律 2 的精神——程序不替人动规则库）。

2026-10-15 用户：界面上不说 AI 怎么干的活（铁律 12 延伸）——「AI 规矩」页签选中一条时那一句效果账（「这一版带了 N 次，
复查 N 次里查出没守住 N 次」，`said_for`）删了，只给它数账的 `load` / `Tally` / `RuleTally` 一起删了；
回执照记（`versions` / `review_ids`，`bll/formats/ai_form.py` 记进 `转格式记录.log`），公司库 `rule_usage` 照补传
（`bll/rules/usage.sync`）。

纯 bll、零 Qt、不联网、不落库。
"""

from __future__ import annotations

import hashlib


def version_of(page) -> str:
    """这一条规则这一版的指纹：标题 + 正文，sha1 前 8 位。"""
    text = f"{str(getattr(page, 'title', '') or '').strip()}\n{str(getattr(page, 'body', '') or '').strip()}"
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]


def versions(pages) -> dict[str, str]:
    """{规则 id: 这一版的指纹}，给回执记。"""
    return {str(p.id): version_of(p) for p in (pages or []) if getattr(p, "id", "")}


def review_ids(review, pages) -> dict | None:
    """把复查结果（`rule_review.ReviewResult`）换成按规则 id 记的一小段，给回执记。没复查返回 None。

    复查点名用的是规则标题；同一份提示词里标题撞名时记第一条（与复查交回来时认的那一条一致）。"""
    if review is None:
        return None
    by_title: dict[str, str] = {}
    for p in pages or []:
        by_title.setdefault(str(getattr(p, "title", "") or "").strip(), str(getattr(p, "id", "") or ""))

    def ids(breaches) -> list[str]:
        out: list[str] = []
        for b in breaches or []:
            rid = by_title.get(str(getattr(b, "rule", "") or "").strip())
            if rid and rid not in out:
                out.append(rid)
        return out

    row = {"跑了": bool(getattr(review, "ran", False)),
           "查了几条": int(getattr(review, "rules", 0) or 0)}
    if row["跑了"]:
        row["第一遍没守住"] = ids(getattr(review, "found", []))
        row["改完还剩"] = ids(getattr(review, "left", []))
        row["收下几处改动"] = len(getattr(review, "changed", []) or [])
        row["没收几处改动"] = len(getattr(review, "refused", []) or [])
    elif getattr(review, "error", ""):
        row["没跑成"] = str(review.error)
    return row
