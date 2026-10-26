"""资料里提到的「N 天」就是交货期：交货日期 = 下单日期往后 N 天（2026-10-25 用户：「现在假如提到天数，一定是交货日期的
相关信息。直接累加到订货日期就是交货日期了。」）。

收件箱这一侧（整理页转合同那一侧在 `bll/formats/ai_form._lead_days_in`，同一天一起放宽）：「交货日期」那一项的证据里值写成
「7天」「约 15 天」「10个天」这种只有天数、没有日子的（文件里 AI 读到的、零模型按 `text_patterns` 扫到的、人填的都算），
由程序按这一单的下单日期加上去，值换成算出来的日子，`rule` 里写明是按哪一天往后几天算的（悬停里看得见）；证据的状态不变
（已收到的照旧已收到——用户说「直接累加」，不另要人确认）。

下单日期取这一单「下单日期」那一项的证据：有合同 / 任务单 / 人填的（已收到、人工）就用它们——几处写的日子不一样时不算
（不猜哪一天）；都没有才用订单信息里登记的那一天（建单时填的，兜底）。算不出的（没有下单日期、天数不止一个）值原样留着
「7天」，并在「说明」里说一句为什么没算成（铁律 3：不硬凑）。
纯函数、零模型、零 Qt。
"""

from __future__ import annotations

import dataclasses
import re
from datetime import timedelta

from bll.inbox.checklist import MANUAL, RECEIVED

#: 「7天」「约 15 天」「10个天」「7天内」「7天左右」；「3天前」里带「前」的不算（那是过去）；
#: 数字前面紧挨着别的数字、小数点或范围号的不算（「2026.10.7天」不是天数，「7～10 天」是一段范围、不猜哪一头）；
#: 「工作日」不算（算不准是哪几天）
DAYS_RE = re.compile(r"(?<![0-9.～~至到\-—])(?:约|大约|大概)?(\d{1,3})\s*(?:个)?\s*天(?![前气])")
#: 值里已经写着日子（年月日）的不是天数
_DATE_RE = re.compile(r"\d{2,4}\s*[-./年]\s*\d{1,2}\s*([-./月]\s*\d{1,2})?|\d{1,2}\s*月\s*\d{1,2}\s*日?")
#: 下单日期那一项的键
ORDER_KEY = "order_date"
DELIVERY_KEY = "delivery_date"


def days_in(value) -> int | None:
    """值里写的天数：恰好一个数才算（「7天」→ 7；「7～10 天」两个数、写着日子的、没有「天」的回 None）。"""
    text = str(value or "")
    if not text.strip() or _DATE_RE.search(text):
        return None
    found = {int(m.group(1)) for m in DAYS_RE.finditer(text)}
    if len(found) != 1:
        return None
    n = found.pop()
    return n if n > 0 else None


def order_date_of(found, data=None):
    """这一单的下单日期（`datetime.date`）：有着落的证据（已收到 / 人工）里的日子只有一个就用它；没有才用订单信息登记的那一天。
    几处写的日子不一样回 None（不猜）。"""
    from bll import dates

    strong = []
    fallback = []
    for ev in found or []:
        if ev.key != ORDER_KEY or not str(ev.value or "").strip():
            continue
        got = dates.parse(str(ev.value), two_digit_year=True)
        if got is None:
            continue
        if ev.kind in (RECEIVED, MANUAL) and not ev.partial:
            strong.append(got)
        else:
            fallback.append(got)
    for pool in (strong, fallback):
        distinct = sorted(set(pool))
        if len(distinct) == 1:
            return distinct[0]
        if len(distinct) > 1:
            return None
    raw = str(((data.order if data is not None else {}) or {}).get(ORDER_KEY) or "")
    return dates.parse(raw, two_digit_year=True) if raw else None


def apply(found: list, data=None) -> tuple[list, list[str]]:
    """「交货日期」里写成天数的证据换成算出来的日子。返回 (证据, 说明几句)。证据列表不改原件、改的那几条换成新对象。"""
    from bll import dates
    from bll.inbox.evidence import norm_date

    out: list = []
    notes: list[str] = []
    base = None
    looked = False
    for ev in found or []:
        if ev.key != DELIVERY_KEY:
            out.append(ev)
            continue
        n = days_in(ev.value)
        if n is None:
            out.append(ev)
            continue
        if not looked:
            base = order_date_of(found, data)
            looked = True
        if base is None:
            out.append(ev)
            said = f"交货日期写的是「{str(ev.value).strip()}」，这一单的下单日期不止一个或者没有，没算出日子"
            if said not in notes:
                notes.append(said)
            continue
        try:
            when = base + timedelta(days=n)
        except OverflowError:
            out.append(ev)
            continue
        iso = dates.iso(when)
        rule = f"原文写「{str(ev.value).strip()}」，按下单日期 {dates.iso(base)} 往后 {n} 天"
        out.append(dataclasses.replace(ev, value=iso, norm=norm_date(iso), rule=rule,
                                       quote=ev.quote or str(ev.value).strip()))
    return out, notes


__all__ = ["DAYS_RE", "days_in", "order_date_of", "apply"]
