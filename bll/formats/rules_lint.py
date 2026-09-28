"""在规则窗保存那一刻，把两件**可判定**的毛病说给人听。只提醒，不拦、不改一个字。

由来（2026-09-23 用户：「现在转格式功能会存在规则太多，qwen3.8 忘记规则的情况」）。
查下来「忘记」里有一部分其实是「规矩互相打架，模型挑了另一条」——生效那份文件里
`contract` 三 写「预付定金、应结算货款、合计那三个数照抄原文就行，不要自己加减」，
紧接着 `contract` 四 写「当提到了面积单价的信息的时候，如果信息充分，先计算好价格再填表」，
两条相隔 66 个字。规矩是厂里的人在这扇窗里一条条长出来的，**闸门就该架在源头**：
那条规矩在敲下去的当天被提醒一句，胜过等一份算错价格的合同印出来。

只查两件事，两件都不需要理解语义
--------------------------------
① **「第 X 条」指不到唯一目标**。正文里有「按上面第四条排好」「照 common 第四条排」
   这类互指，而每一节的中文序号**各自从「一」重新开始**（common 一..七、contract 一..九、
   drawing 一..五）。一句不带节名的「第四条」，在拼给模型的提示词里同时命中 common 四
   与本节四——实测那两条讲的正好是相反的事。带节名的写法（「照 common 第四条排」，
   生效文件的 order 节就是这么写的）是对的，不报。
② **这一条提到的格子，程序已经接管了**。写在规矩里不会生效——模型照做了，程序也会用
   自己算的那份覆盖或清空。名单与真正执行它的那几处共用一份常量（`_TAKEN`），
   不另起一张表；固定话术那一条按这家厂在本厂资料里配的话术认（`taken()`，2026-09-28）。

**明确不做的**：「同一条里同时出现钱字样与算字样」那种启发式。在生效文件上实测命中 2 条，
其中 `contract` 三（完全正确的那一条）是误报，精度只有一半——误报会让人学会忽略提醒。

纯 bll、零 Qt、不联网、不落库、**不改正文一个字符**。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: 中文数字 → 值。只到 99，一节几十条已经很多了（同 `rules_doc._cn_number` 的射程）
_CN_DIGITS = {c: i for i, c in enumerate("零一二三四五六七八九")}

#: 正文里的互指：「第四条」「第 4 条」。**带不带节名由前面那几个字决定**（见 `_qualified`）
_REF_RE = re.compile(r"第\s*([一二三四五六七八九十百零〇]+|\d{1,3})\s*条")

#: 一条规矩自己的中文序号（顶格的那个，同 `rules_doc._ORDINAL_RE`）
_ORDINAL_RE = re.compile(r"^([一二三四五六七八九十百零〇]+(?:之[一二三四五六七八九十]+)?)[、.]")

#: 互指前面出现这几个词之一 = 带了节名，指得明确，不报
_SECTION_WORDS = ("common", "contract", "order", "detail", "statement", "drawing",
                  "通用", "本节", "这一节")


@dataclass
class LintNote:
    """一条提醒。`where` 是「哪一节第几条」，说给人听用。"""

    where: str
    what: str


def cn_to_int(text: str) -> int | None:
    """「四」→ 4、「十一」→ 11、「4」→ 4。认不出返回 None（认不出就不报，别误伤）。"""
    s = str(text or "").strip()
    if not s:
        return None
    if s.isdigit():
        return int(s)
    if "之" in s:                      # 「一之二」是这个文件里的加条写法，不参与编号
        return None
    if s == "十":
        return 10
    if s.startswith("十"):
        rest = _CN_DIGITS.get(s[1:])
        return None if rest is None else 10 + rest
    if "十" in s:
        head, _, tail = s.partition("十")
        h = _CN_DIGITS.get(head)
        if h is None:
            return None
        t = _CN_DIGITS.get(tail) if tail else 0
        return None if t is None else h * 10 + t
    return _CN_DIGITS.get(s)


def _ordinals_of(section) -> set[int]:
    """这一节里实际存在的序号。"""
    out: set[int] = set()
    for entry in getattr(section, "entries", []) or []:
        for line in entry.lines:
            got = _ORDINAL_RE.match(line)
            if got:
                n = cn_to_int(got.group(1))
                if n is not None:
                    out.add(n)
                break
    return out


def _qualified(text: str, at: int) -> bool:
    """这一处互指前面 12 个字里有没有节名。有 = 指得明确。"""
    return any(w in text[max(0, at - 12):at] for w in _SECTION_WORDS)


#: **程序总是覆盖的那几格**：模型给什么都不采用，所以写进规矩也不会生效。
#: 每一项配一句「谁在做这件事」，提醒里原样说出来——只说「不生效」而不说谁在做，
#: 人没法判断这是不是他要的（铁律 6）。
#:
#: **这张表收得很窄，是量出来的**：第一版把提货方式与每行面积也列进来，在生效文件上
#: 命中 5 条而只有 2 条是真的（精度 40%）——误报会让人学会忽略提醒，那比没有提醒还糟。
#: 提货方式与每行面积**都不属于这一类**：模型的答案会被采用（提货方式经词表映射、
#: 面积算得平就放行），只有查不过才清。真正「模型给什么都不采用」的只有合计与定金余款
#: （`ai_form._totals` 恒拿明细自己加一遍、余款恒 = 合计 − 定金）与那段固定话术
#: （`_apply_wording` 恒贴）。
_TAKEN = (
    (("合计", "总计", "总金额", "合计金额"),
     "合计由程序拿明细自己加一遍（ai_form._totals 恒重算），模型给的那个只当参考、"
     "对不上两个都不印并说清差多少"),
    (("定金", "订金", "预付定金", "余款", "应结算", "应付余额"),
     "预付定金与应结算货款由程序算（余款恒 = 合计 − 定金），模型给的不采用"),
)

_WORDING_WHO = ("加工要求末尾那几句固定话术由程序贴（ai_form._apply_wording，话术在本厂资料的 "
                "contract_wording），模型抄回来的那几句会被去掉、不会印两遍")


def taken() -> tuple:
    """程序接管的那几样：`_TAKEN` 再加上**这家厂自己配的**固定话术（2026-09-28 起按公司下发，
    各家不一样——原先这里写死的是一家厂的那三句）。没配话术就不查那一条。
    只看本机那份本厂资料，不去服务器取：这是规则窗保存那一刻的提醒，不该等网络。"""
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

#: 这几个词出现时**不报**——它们是在说「照抄就行 / 别自己算 / 填 null」，
#: 正是我们要的写法。`null` 那一族是实测补的：图纸那一节第三条写着
#: 「合同号、单价、金额、定金、提货方式一律 null」，那是对的写法，报它是误伤。
_SAFE_WORDS = ("照抄", "原样", "不要自己", "不用自己", "别自己", "由程序", "程序会",
               "不要算", "不必", "程序自己", "不要写", "不要自己写",
               "null", "不许填", "不要填", "空着", "留空")


def lint(doc) -> list[LintNote]:
    """查一份 `rules_doc.RulesDoc`。返回要说给人听的几条；干净就返回空列表。"""
    notes: list[LintNote] = []
    taken_now = taken()
    per_section = {s.key: _ordinals_of(s) for s in getattr(doc, "sections", []) or []}
    common = per_section.get("common", set())
    for sec in getattr(doc, "sections", []) or []:
        mine = per_section.get(sec.key, set())
        for i, entry in enumerate(sec.entries, start=1):
            body = entry.text
            where = f"{sec.key} 第 {i} 条"
            # ① 互指
            for m in _REF_RE.finditer(body):
                if _qualified(body, m.start()):
                    continue
                n = cn_to_int(m.group(1))
                if n is None:
                    continue
                hits = [k for k, got in (("common", common), (sec.key, mine)) if n in got]
                hits = list(dict.fromkeys(hits))
                if len(hits) > 1:
                    notes.append(LintNote(where, (
                        f"这里写着「{m.group(0)}」，但 common 和 {sec.key} 各有一条「{m.group(0)}」"
                        f"——发给模型时两节是接在一起的，它分不出你指的是哪一条。"
                        f"写成「照 common {m.group(0)}」或「照本节{m.group(0)}」就清楚了")))
                elif not hits:
                    notes.append(LintNote(where, (
                        f"这里写着「{m.group(0)}」，而 common 和 {sec.key} 里都没有这一条"
                        "（序号可能删掉过或跳号了），模型找不到你指的东西")))
            # ② 程序已经接管的格子
            if any(w in body for w in _SAFE_WORDS):
                continue
            for words, who in taken_now:
                if any(w in body for w in words):
                    hit = next(w for w in words if w in body)
                    notes.append(LintNote(where, (
                        f"这一条提到了「{hit}」，而这一格由程序算，写在这里不会生效："
                        f"{who}。确认一下是不是你要的")))
                    break
    return notes


def lint_text(text: str) -> list[LintNote]:
    """从整份 md 直接查（导入 / 云同步拉下来的那一份还没进窗时用）。"""
    from bll.formats import rules_doc

    return lint(rules_doc.parse(text or ""))


def say(notes: list[LintNote], limit: int = 3) -> str:
    """几条提醒 → 一句中文。空列表返回空串（干净就一个字都不说）。"""
    if not notes:
        return ""
    head = f"　要注意的：这份规矩里有 {len(notes)} 处可能不生效或指不明白——"
    shown = "；".join(f"{n.where}：{n.what}" for n in notes[:limit])
    more = f"；另有 {len(notes) - limit} 处（改完再看这句）" if len(notes) > limit else ""
    return head + shown + more + "。这只是提醒，你照样可以保存。"
