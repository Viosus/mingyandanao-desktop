"""规则 / 知识页保存那一刻的提醒。只提醒，不拦、不改一个字。

四件可判定的事：
① 写「第 X 条」——规则与知识页都没有固定序号（每次按标签挑中的条数不一样，编号每次都会变），
   模型找不到你指的那一条；要指就说标题；
② 提到了**程序总是覆盖**的格子（合计、定金余款、固定话术）——写在这里不会生效；
③ 转格式的条目里写着像金额 / 面积的数——这里只管写法与取舍，数字由程序算与查，
   写在这里不会被采用，还可能被模型抄进单据（铁律 2 / 3）；
④ 一页知识比它那个功能的预算还长——除了「必带」永远装不下（规则一条不裁，不查这一条）。

**收件规则另算**（2026-10-04，`model.is_inbox_page`）：它不进提示词，上面四件说的都是模型那一边（序号模型找不到、
格子由程序接管、数会被模型抄进单据、预算装不下），对它一条都不成立，一条都不查——被老版编辑器强转成「都适用」的
那种原先会白白挨「转格式」那几条提醒。它只提醒一件：⑤ **没写理由**（收件箱里交规则的小窗必填，手写时空着也能存）
——审核的人看不出这一项为什么不算缺。理由按 `bll/inbox/policy.parse_body` 解析出来的算，判据不另写一份。

②③ 的名单与判据原先在 `bll/formats/rules_lint.py`（规则窗保存时的提醒，2026-09-23），
2026-09-30 规则窗随「个人转换规则」一起撤掉，搬到这里。**名单收得很窄是量出来的**：
第一版把提货方式与每行面积也列进「程序接管」，在真文件上命中 5 条而只有 2 条是真的（精度 40%）
——误报会让人学会忽略提醒，那比没有提醒还糟。真正「模型给什么都不采用」的只有合计与定金余款
（`ai_form._totals` 恒拿明细自己加一遍、余款恒 = 合计 − 定金）与那段固定话术（`_apply_wording` 恒贴）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from bll.knowledge.config import budget_for
from bll.knowledge.model import FEATURE_ZH, Page, is_inbox_page, is_rule

#: 像金额 / 面积的数：「93395.15 元」「1283.86㎡」「19000 块」
_MONEY_RE = re.compile(r"\d[\d,]*(?:\.\d+)?\s*(?:元|块|万元|㎡|平方米|平米|平方)")

#: 正文里按序号互指：「第四条」「第 4 条」
_REF_RE = re.compile(r"第\s*([一二三四五六七八九十百零〇]+|\d{1,3})\s*条")


@dataclass
class LintNote:
    """一条提醒。`where` 是哪一条 / 哪一页，说给人听用。"""

    where: str
    what: str


#: **程序总是覆盖的那几格**：模型给什么都不采用，所以写进规则也不会生效。
#: 每一项配一句「谁在做这件事」，提醒里原样说出来——只说「不生效」而不说谁在做，
#: 人没法判断这是不是他要的（铁律 6）。
_TAKEN = (
    (("合计", "总计", "总金额", "合计金额"),
     "合计由程序拿明细自己加一遍（ai_form._totals 恒重算），模型给的那个只当参考、"
     "对不上两个都不印并说清差多少"),
    (("定金", "订金", "预付定金", "余款", "应结算", "应付余额"),
     "预付定金与应结算货款由程序算（余款恒 = 合计 − 定金），模型给的不采用"),
)

_WORDING_WHO = ("加工要求末尾那几句固定话术由程序贴（ai_form._apply_wording，话术在本厂资料的 "
                "contract_wording），模型抄回来的那几句会被去掉、不会印两遍")

#: 这几个词出现时**不报**——它们是在说「照抄就行 / 别自己算 / 填 null」，正是我们要的写法。
#: `null` 那一族是实测补的：图纸规则里写着「合同号、单价、金额、定金、提货方式一律 null」，
#: 那是对的写法，报它是误伤。
_SAFE_WORDS = ("照抄", "原样", "不要自己", "不用自己", "别自己", "由程序", "程序会",
               "不要算", "不必", "程序自己", "不要写", "不要自己写",
               "null", "不许填", "不要填", "空着", "留空")


def taken() -> tuple:
    """程序接管的那几样：`_TAKEN` 再加上**这家厂自己配的**固定话术（2026-09-28 起按公司下发，
    各家不一样）。没配话术就不查那一条。只看本机那份本厂资料，不去服务器取：这是保存那一刻的提醒，
    不该等网络。"""
    try:
        from bll import company
        from bll.config import load_formats_config

        wording = company.contract_wording((load_formats_config() or {}).get("contract_wording"),
                                           fetch=False)
    except Exception:  # noqa: BLE001 - 读不出话术就只查钱那两条
        return _TAKEN
    words: list[str] = []
    for text in [wording.get("price_note")] + list(wording.get("tail") or []):
        text = str(text or "").strip().rstrip("。")
        if text:
            words.append(text)
    if not words:
        return _TAKEN
    return _TAKEN + ((tuple(dict.fromkeys(words)), _WORDING_WHO),)


def _inbox_notes(page: Page, where: str) -> list[LintNote]:
    """收件规则那一件提醒（文件头 ⑤）：解析得出、理由却是空的（程序接在理由末尾的「提议：谁 时间」那一行不算理由）。
    解析不出来不提醒——句式坏了存的时候那道闸（`store` 写入口）已经拦过，强转过的那种由收件箱「说明」组说它没用上。"""
    try:
        from bll.inbox import policy

        rule, _bad = policy.parse_body(page.body)
    except Exception:  # noqa: BLE001 - 读不出这台电脑的收件清单就不提醒，提醒不该让保存出错
        return []
    if rule is None:
        return []
    said = [ln for ln in str(rule.reason or "").splitlines()
            if ln.strip() and not ln.strip().startswith(policy.PROPOSAL_HEAD + "：")]
    return [] if said else [LintNote(where, "没写理由，审核的人看不出这一项为什么这样判")]


def lint_pages(pages: list[Page], *, cfg: dict | None = None) -> list[LintNote]:
    notes: list[LintNote] = []
    taken_now = taken()
    for page in pages:
        where = f"「{page.label}」"
        if is_inbox_page(page):
            notes.extend(_inbox_notes(page, where))
            continue
        body = f"{page.title}\n{page.body}"
        unit = "规则" if is_rule(page) else "知识页"
        if _REF_RE.search(body):
            got = _REF_RE.search(body).group(0)
            notes.append(LintNote(where, (
                f"写着「{got}」，可是{unit}没有固定序号（每次挑中的条数不一样），"
                "模型找不到你指的那一条——要指就写那一条的标题")))
        formatish = page.feature in ("format", "any")
        if formatish and not any(w in body for w in _SAFE_WORDS):
            for words, who in taken_now:
                hit = next((w for w in words if w in body), "")
                if hit:
                    notes.append(LintNote(where, (
                        f"提到了「{hit}」，而这一格由程序算，写在这里不会生效：{who}")))
                    break
        if formatish:
            money = _MONEY_RE.search(page.body)
            if money:
                notes.append(LintNote(where, (
                    f"写着「{money.group(0).strip()}」这样一个像金额或面积的数——{unit}只管写法与取舍，"
                    "数字由程序算与查，这个数不会被采用，还可能被模型抄进单据")))
        if page.feature != "any" and not is_rule(page):
            budget = budget_for(page.feature, cfg)
            if budget and page.chars > budget and int(page.priority or 0) < 3:
                notes.append(LintNote(where, (
                    f"这一页 {page.chars} 字，比{FEATURE_ZH.get(page.feature, page.feature)}的预算"
                    f" {budget} 字还长，不是「必带」就永远装不下")))
    return notes


def say(notes: list[LintNote], limit: int = 3) -> str:
    """几条提醒 → 一句中文。空列表返回空串（干净就一个字都不说）。"""
    if not notes:
        return ""
    head = f"　要注意的：有 {len(notes)} 处可能不生效或指不明白——"
    shown = "；".join(f"{n.where}：{n.what}" for n in notes[:limit])
    more = f"；另有 {len(notes) - limit} 处" if len(notes) > limit else ""
    return head + shown + more + "。"          # 2026-09-28 铁律 12：不接「照样可以保存」
