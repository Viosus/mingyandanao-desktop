"""项目卡片悬停时摆的那条时间线（2026-12-13 用户：「关于同项目的多阶段问题，能不能做成资源界面里面卡片显示蓝边框，
且有卡片虚影堆叠的效果，指针放上去以后会横向展开成一条时间线，每一张子卡片之间的箭头简单概括后一期的作用。
然后可以在最新的子卡片后面有箭头和卡片的虚影，点击就能增加新卡片（子文件夹）。」）。

纯函数、零 Qt、**不连库**：资源页列文件夹那一趟已经读回了每个项目挂着哪几批（`store.strip_rows` 的 `members`）和每个
文件夹那一行（订单表那一行：项目名称、下单日期、录入时间），这里只把它们排成一条——悬停那一下不碰库、不问模型。

一步 = 一个批次文件夹：
- **先后**：下单日期——人填的 > 文件夹名里写着的日子（包名日期，同 `batches.load_batch` 的口径）> 订单上的下单日期 >
  录入那天；没日子的排最后，同一天按文件夹编号；
- **箭头上那几个字**（`purpose`，「后一期的作用」）：由程序从文件夹名里摘，不问模型——去掉开头的单据编号
  （字母开头、可带一段数字与「~ 区间」的那一截，如「XX-AB509-」「XX-AB302~305 」）、去掉日子、去掉「玻璃」与
  「提料单 / 提料表 / 料单」这些单据叫法，括号里的字留着；人定过类别是补单 / 送检而名字里没说的，前面接上类别；
  和前面某一批摘出来的一样（或是它后面多接了几个字）的，写「重发」（后面接多出来的那几个字）；
  什么都摘不出来写「第 N 批」；
- 文件夹看不见（`limits` 筛掉的）的那几批不在里面——调用方只交看得见的那几行。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date

from bll.projects import batches as bt

#: 来源（卡片上那一行日子后面不写来源，只给悬停的数据用）
FROM_PERSON = "人填"
FROM_NAME = "包名"
FROM_ORDER = "订单"
FROM_CREATED = "录入"

#: 开头那一截单据编号：字母开头的几段（「XX-AB」「XX-AB-YT」）+ 可选的一段数字（可带一个小写字母）+ 可选的「~ 区间」
_CODE_HEAD_RE = re.compile(r"^\s*[A-Za-z]{2,}(?:[-_][A-Za-z]{2,})*")
_CODE_NUM_RE = re.compile(r"^[-_]?(\d+)([a-z]?)")
_CODE_RANGE_RE = re.compile(r"^[~～](\d+)")
_DATE_RES = (bt._DATE_COMPACT_RE, bt._DATE_SEP_RE)          # noqa: SLF001 - 同一份日子写法
#: 单据叫法（整理成「作用」时拿掉）
_DOC_WORD_RE = re.compile(r"提料(?:单|表)?(?:头)?|料单|料表")
_TRIM = " \t-_~、,，.。;；:：/"


@dataclass(frozen=True)
class Step:
    order_id: int
    title: str              # 文件夹名（订单上的项目名称）；没写写订单号 / 「文件夹 N」
    order_no: str
    when: date | None
    when_from: str
    purpose: str            # 箭头上那几个字
    category: str = ""      # 人定的类别（常规 / 补单 / 送检；空 = 没定）

    @property
    def when_text(self) -> str:
        return self.when.isoformat() if self.when else ""


def _nfkc(text) -> str:
    return unicodedata.normalize("NFKC", str(text or ""))


def strip_code(text: str) -> str:
    """去掉开头那一截单据编号（见文件头）；开头不是字母的照原样交回。区间的后一个数最多和前一个一样长
    （「502~5031A」是「502~503」接「1A」）。"""
    m = _CODE_HEAD_RE.match(text)
    if not m:
        return text
    rest = text[m.end():]
    num = _CODE_NUM_RE.match(rest)
    if num:
        width = len(num.group(1))
        rest = rest[num.end():]
        rng = _CODE_RANGE_RE.match(rest)
        if rng:
            digits = rng.group(1)
            take = digits[:width] if len(digits) > width else digits
            rest = rest[1 + len(take):]
    return rest


def code_of(title: str) -> str:
    """开头那一截单据编号（归一：去空白、大写、去掉两头的分隔）；里面没有数字的不算（交空串）。"""
    text = _nfkc(title)
    head = text[:len(text) - len(strip_code(text))]
    head = re.sub(r"\s+", "", head).strip(_TRIM).upper()
    return head if any(ch.isdigit() for ch in head) else ""


def purpose_core(title: str) -> str:
    """一个文件夹名摘出来的「作用」（不管类别、不管重发）。摘不出来是空串。"""
    text = strip_code(_nfkc(title))
    for rx in _DATE_RES:
        text = rx.sub(" ", text)
    text = text.replace("玻璃", "")
    text = _DOC_WORD_RE.sub(" ", text)
    text = re.sub(r"[()（）\[\]【】]", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip(_TRIM).strip()


def _when(state: dict, order: dict) -> tuple[date | None, str]:
    from bll.projects.model import iso_date

    person = iso_date(state.get("order_date"))
    if person:
        return person, FROM_PERSON
    named = bt.dates_in(order.get("project_name") or "")
    if named:
        return min(named), FROM_NAME
    own = iso_date(str(order.get("order_date") or "")[:10])
    if own:
        return own, FROM_ORDER
    made = bt._created_day(order.get("created_at"))         # noqa: SLF001 - 同一份「录入那天」读法
    if made:
        return made, FROM_CREATED
    return None, ""


def steps(members: list[dict], orders: dict) -> list[Step]:
    """一个项目的时间线：`members` 是 `store.strip_rows` 交的那几批（{order_id, order_date, category}），
    `orders` 是 {订单 id: 订单表那一行}（看得见的才在里面）。"""
    raw: list[tuple] = []
    for m in members or ():
        try:
            oid = int(m.get("order_id"))
        except (TypeError, ValueError, AttributeError):
            continue
        order = orders.get(oid)
        if not isinstance(order, dict):
            continue                    # 看不见（或已经不在）的那一批不摆
        when, src = _when(m, order)
        no = str(order.get("order_no") or "").strip()
        title = str(order.get("project_name") or "").strip() or no or f"文件夹 {oid}"
        raw.append((when or date.max, oid, when, src, title, no, str(m.get("category") or "").strip()))
    raw.sort(key=lambda r: (r[0], r[1]))
    out: list[Step] = []
    seen: list[tuple[str, str]] = []
    for n, (_k, oid, when, src, title, no, cat) in enumerate(raw, start=1):
        core = purpose_core(title)
        code = code_of(title)
        said = core
        # 重发：开头那一截单据编号一样（编号里得有数字——「破损」那几批开头只有字母，几批之间不是重发）、
        # 摘出来的字是前面那一批的，或在它后面多接了几个字
        earlier = next((p for c, p in reversed(seen) if code and c == code and core.startswith(p)), None)
        if earlier is not None:
            extra = core[len(earlier):].strip(_TRIM).strip()
            said = f"重发 {extra}" if extra else "重发"
        if cat in ("补单", "送检") and cat not in said and not (cat == "补单" and "破损" in said):
            said = f"{cat} {said}".strip()
        seen.append((code, core))
        out.append(Step(order_id=oid, title=title, order_no=no, when=when, when_from=src,
                        purpose=said or f"第 {n} 批", category=cat))
    return out


#: 看的人建不了新文件夹（只看标过「信息收集完全」的账号、外协人员）时硬点到「+」那一句
CANNOT_ADD_SAID = "这个账号不能新建文件夹。"


def can_add(ident=None) -> bool:
    """时间线最后摆不摆「+」那一截（新建一批）：能新建文件夹（`to_folder.can_new_folder`：岗位用得了「新建订单」、
    不是只看标过「信息收集完全」的账号）、岗位用得了项目文件夹、不是外协人员。判不出按不能。"""
    try:
        from bll.auth import features, limits
        from bll.formats.to_folder import can_new_folder

        return bool(can_new_folder(ident) and features.allowed("orders.projects", ident)
                    and not limits.read_only(ident))
    except Exception:  # noqa: BLE001 - 判不出按不能（「+」不摆）
        return False


def data_text(step: Step) -> str:
    """悬停在一张子卡片上时那几格数据（文件夹名、订单号、下单日期与来源、箭头上那几个字）。"""
    parts = [step.title]
    if step.order_no:
        parts.append(f"订单号 {step.order_no}")
    if step.when:
        parts.append(f"下单 {step.when_text}（{step.when_from}）")
    parts.append(step.purpose)
    return "\n".join(parts)
