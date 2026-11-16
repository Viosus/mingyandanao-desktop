"""输出文件的名字（2026-11-14 用户：「现在合同的输出名字需要跟着锦绣前程的标准走，关于各种文件起名的规则可以单开一类」）。

由来：2026-11-05 把一位员工个人的 AI 规则「输出文件命名规则」（日期 + 客户 + 项目 + 合同 / 订单）写死进了程序
（`exports.doc_file_name`），于是**每一家厂**转出来的合同都照锦绣前程那位员工的写法起名——这个软件不只给一家厂用
（2026-09-28 那条边界）。锦绣前程员工自己改名时写的又是另一种（比对组组 1、7、8、9、10：「261031河北佰卓宏飞建筑材料有限公司」，
两位年月日 + 需方全称，没有项目、没有「合同」两个字）。用户拍板（2026-11-14）：锦绣前程的合同照「两位年月日 + 需方全称」起；
起名的规则单开一类，放进「AI 规矩」——程序执行的规则（`bll/rules/program.py` 的 `file_name`），**不发给模型**（文件名模型管不着）。

口径（别改松）：
- **一条规则管哪几种单据，看它的「版式」**（合同 / 订单 / 对账单 / 订货明细；勾几种就管几种，都适用 = 都管）；
  大合同（Word）、不附明细的合同算合同（`model.LAYOUT_ALIAS`）。挑法同别的规则：已确认、键对得上（`assemble.program_pages_for`）。
- 几条都管这一种时：**「我自己」的那一条先**（只管他自己的产物），再按勾的版式少的先（管得越具体的越先），再照列表的先后。
- 名字的样子是一串，里面只认这几块：〈年月日〉〈两位年月日〉〈客户〉〈项目〉〈单据〉〈订单号〉〈时分秒〉（`PIECES`），
  别的字照写（不许有文件名里放不了的那几个字符，最多 `MAX_TEXT` 个）。参数校验只此一份（`problems`），规则中心交规则时、
  起名时都过它；过不了的规则不用。
- **认不出的那一截不写**：值空着的那一块不写，紧挨在它前面的那几个字（「-〈项目〉」的「-」）跟着不写；
  客户、项目都认不出时客户那一块写来源文件名（`fallback`，同 2026-11-05 那条）；整串都写不出来就照缺省的样子。
- **撞名接「_2」**由调用方做（`exports.fresh_path`）：几份委外单拆开出、同一天同一家出两份，后一份绝不盖掉前一份。
- 没有这类规则的厂：合同、订单、订货明细照缺省的样子（`DEFAULT_PATTERN`，= 2026-11-05 写死的那一种，行为一字不变）；
  对账单、收件箱合同草稿与审单详情「存进本单」那几份照各自原来的名字（`rule_pattern` 回 None 时调用方走老路）。
- 取规则只读本机快照（`sources.load_pages(None)`），**不连库**：起名在导出那一刻，常常就在界面线程上。永不抛。

纯 bll、零 Qt。
"""

from __future__ import annotations

import re
import sys
from datetime import datetime
from pathlib import Path

#: 名字里认得的几块（只此一份；规则中心交规则时给模型的目录、界面上的那句话都从这里取）
PIECES = {
    "年月日": "四位年 + 月 + 日，如 20261031",
    "两位年月日": "两位年 + 月 + 日，如 261031",
    "客户": "需方（客户名称）",
    "项目": "项目名称",
    "单据": "这一份是什么单据：合同 / 订单 / 对账单 / 订货明细",
    "订单号": "这一单的订单号（JX 号）",
    "时分秒": "转出来那一刻的时分秒，如 102345",
}
#: 没有这类规则的厂合同、订单、订货明细照这个起（2026-11-05 写死的那一种）
DEFAULT_PATTERN = "〈年月日〉〈客户〉〈项目〉〈单据〉"
#: 单据的叫法 → 规则里的版式（`model.LAYOUT_ZH` 的那几种；起名的调用方只交叫法）
KIND_LAYOUT = {"合同": "contract", "订单": "order", "对账单": "statement", "订货明细": "detail"}
#: 名字里能照写的字最多几个（「-」「_」这几个分隔，或一两个词）
MAX_TEXT = 20
#: 一串最多多长
MAX_PATTERN = 80
#: 文件名里放不了的字符
BAD_CHARS = '\\/:*?"<>|\r\n\t'
#: 两头去掉的分隔（某一块空着之后留下的）
_EDGE = " -_.、，,·"
_PIECE_RE = re.compile(r"〈([^〈〉]*)〉")
#: 客户、项目、订单号各最多几个字（同 2026-11-05 `exports.doc_file_name`）
PART_LIMIT = 40
#: 规则中心那一类的名字（程序规则类型 `file_name`；「AI 规矩」页签「用在哪」那一格、「转换规则」小窗「哪一组」那一格）
CATEGORY_ZH = "文件起名"
TYPE_CODE = "file_name"


#: 「AI 规矩」页签「用在哪」筛子里这一类的键（不是存进库的「适用」：起名的规则存的是转格式，`listing.feature_hit` 认它）
FILTER_KEY = "naming"


def is_naming_rule(page) -> bool:
    """这一条是不是起名的规则（程序执行的规则、类型 `file_name`）。"""
    extra = getattr(page, "extra", None) or {}
    return (str(getattr(page, "kind", "") or "") == "rule" and str(extra.get("enforce") or "") == "program"
            and str(extra.get("type_code") or "") == TYPE_CODE)


def tokens(pattern: str) -> list[tuple[bool, str]]:
    """一串拆成 [(是不是一块, 字)]：「〈两位年月日〉〈客户〉-〈项目〉」→ [(True,两位年月日),(True,客户),(False,-),(True,项目)]。"""
    out: list[tuple[bool, str]] = []
    text = str(pattern or "")
    at = 0
    for m in _PIECE_RE.finditer(text):
        if m.start() > at:
            out.append((False, text[at:m.start()]))
        out.append((True, m.group(1).strip()))
        at = m.end()
    if at < len(text):
        out.append((False, text[at:]))
    return out


def problems(pattern) -> list[str]:
    """这一串能不能用。回「哪里不对」的几句；空 = 能用。"""
    text = str(pattern or "").strip()
    if not text:
        return ["要写文件名的样子"]
    if len(text) > MAX_PATTERN:
        return [f"文件名的样子最多 {MAX_PATTERN} 个字"]
    bad: list[str] = []
    parts = tokens(text)
    pieces = [t for is_piece, t in parts if is_piece]
    if not pieces:
        bad.append("文件名里至少要有一块：" + "".join(f"〈{k}〉" for k in PIECES))
    unknown = [p for p in pieces if p not in PIECES]
    if unknown:
        bad.append("认不出「" + "、".join(f"〈{p}〉" for p in unknown) + "」，只认：" + "".join(f"〈{k}〉" for k in PIECES))
    literal = "".join(t for is_piece, t in parts if not is_piece)
    if "〈" in literal or "〉" in literal:
        bad.append("「〈」「〉」要成对，里面写一块的名字")
    if any(ch in BAD_CHARS for ch in literal):
        bad.append("文件名里放不了 \\ / : * ? \" < > | 这几个字符")
    if len(literal) > MAX_TEXT:
        bad.append(f"照写的字最多 {MAX_TEXT} 个")
    if pieces and not unknown and not ({"客户", "项目", "订单号"} & set(pieces)):
        bad.append("至少要有〈客户〉〈项目〉〈订单号〉里的一块，不然一天里转出来的文件都叫一个名字")
    return bad


def _safe(text, limit: int = PART_LIMIT) -> str:
    from bll.exports_order import safe_part

    return safe_part(str(text or ""), limit)


def render(pattern: str, *, customer="", project="", kind: str = "", order_no="", fallback="",
           now: datetime | None = None) -> str:
    """照这一串写出名字（不带后缀）。认不出的那一块不写、紧挨在它前面的字跟着不写；写不出来回空串。"""
    from bll import clock

    when = now or clock.now()
    cust, proj = _safe(customer), _safe(project)
    pieces = {t for is_piece, t in tokens(pattern) if is_piece}
    if not cust and not proj:
        # 客户、项目都认不出：客户那一块写来源文件名（2026-11-05 同一条）；这一串没有客户那一块就写进项目那一块
        if "客户" in pieces:
            cust = _safe(fallback)
        elif "项目" in pieces:
            proj = _safe(fallback)
    values = {
        "年月日": when.strftime("%Y%m%d"),
        "两位年月日": when.strftime("%y%m%d"),
        "客户": cust,
        "项目": proj,
        "单据": _safe(kind, 10),
        "订单号": _safe(order_no),
        "时分秒": when.strftime("%H%M%S"),
    }
    out: list[str] = []
    pending = ""          # 还没落下的照写的字：跟着后面那一块走——后面那一块空着就不写
    for is_piece, text in tokens(pattern):
        if not is_piece:
            pending += text
            continue
        value = values.get(text, "")
        if value:
            out.append(pending + value)
        pending = ""
    if pending and out:
        out.append(pending)        # 最后那几个字（后面没有块）照写
    name = "".join(out).strip(_EDGE)
    return "".join("_" if ch in BAD_CHARS else ch for ch in name)


def layout_of(kind: str, layout: str = "") -> str:
    """起名用哪一种版式挑规则：调用方点名的优先，没点名照单据的叫法认。"""
    return str(layout or "").strip() or KIND_LAYOUT.get(str(kind or "").strip(), "")


def rule_pattern(layout: str, *, pages=None, owner: str | None = None) -> tuple[str, str] | None:
    """这一种版式有没有该照着起名的规则：回 (样子, 规则编号)；没有回 None。永不抛（取不到规则就当没有）。"""
    if not layout:
        return None
    try:
        from bll.knowledge.assemble import Context, program_pages_for
        from bll.knowledge.model import layout_set
        from bll.knowledge.sources import current_owner_name, load_pages

        who = current_owner_name() if owner is None else owner
        if pages is None:
            pages, _status = load_pages(None, owner=who)
        ctx = Context(feature="format", layout=layout, owner=who)
        found = []
        for index, page in enumerate(program_pages_for(pages, ctx, who)):
            extra = page.extra or {}
            if str(extra.get("type_code") or "") != TYPE_CODE:
                continue
            params = extra.get("params") if isinstance(extra.get("params"), dict) else {}
            pattern = str(params.get("pattern") or "").strip()
            if problems(pattern):
                continue
            picked = layout_set(page.layout)
            found.append(((0 if page.owner else 1), len(picked) if picked is not None else 99, index, pattern, page.id))
    except Exception as exc:  # noqa: BLE001 - 取不到规则就照缺省的样子起，绝不拦出单据
        print(f"[naming] 取起名规则出错: {exc!r}", file=sys.stderr, flush=True)
        return None
    if not found:
        return None
    found.sort(key=lambda f: f[:3])
    return found[0][3], found[0][4]


def doc_stem(kind: str, customer, project, *, fallback: str = "", layout: str = "", order_no="",
             pages=None, owner: str | None = None, now: datetime | None = None) -> str:
    """合同、订单、订货明细这几种缺省的名字（不带后缀）：照规则，没有规则照 `DEFAULT_PATTERN`；
    照规则写不出来（该写的那几块都认不出）退回缺省的样子；再写不出来写「日期 + 单据」。"""
    values = dict(customer=customer, project=project, kind=kind, order_no=order_no, fallback=fallback, now=now)
    got = rule_pattern(layout_of(kind, layout), pages=pages, owner=owner)
    name = render(got[0], **values) if got else ""
    if not name:
        name = render(DEFAULT_PATTERN, **values)
    return name or render("〈年月日〉〈单据〉", **values) or "转出来的文件"


def rule_stem(kind: str, customer, project, *, layout: str = "", order_no="", fallback: str = "",
              pages=None, owner: str | None = None, now: datetime | None = None) -> str | None:
    """只照规则起（对账单、合同草稿、审单详情「存进本单」那几份用）：没有规则、照规则写不出来都回 None，调用方照原来的名字。"""
    got = rule_pattern(layout_of(kind, layout), pages=pages, owner=owner)
    if not got:
        return None
    return render(got[0], customer=customer, project=project, kind=kind, order_no=order_no, fallback=fallback,
                  now=now) or None


#: 版式 → 单据的叫法（合同草稿、审单详情「存进本单」那几份只知道版式）
LAYOUT_KIND = {"contract": "合同", "contract_flat": "合同", "big_contract": "合同", "order": "订单",
               "statement": "对账单", "statement_plain": "对账单", "detail": "订货明细"}


def order_values(conn, order_id) -> dict:
    """这一单的客户、项目、订单号（起名用；读不出回空 dict，不抛）。"""
    if conn is None or order_id is None:
        return {}
    try:
        row = conn.execute("SELECT customer, project_name, order_no FROM orders WHERE id = ?",
                           (int(order_id),)).fetchone()
        if row is None:
            return {}
        return {"customer": str(row["customer"] or ""), "project": str(row["project_name"] or ""),
                "order_no": str(row["order_no"] or "")}
    except Exception as exc:  # noqa: BLE001 - 读不出就照原来的名字
        print(f"[naming] 读这一单的客户与项目出错 {order_id}: {exc!r}", file=sys.stderr, flush=True)
        return {}


def saved_stem(layout: str, *, values: dict | None = None, conn=None, order_id=None) -> str | None:
    """合同草稿、审单详情「存进本单」那几份照规则起的名字：值先取调用方交的（草稿上认出的需方、项目），
    空着的格从这一单补；没有管这一种单据的规则回 None（调用方照原来的名字）。"""
    kind = LAYOUT_KIND.get(str(layout or ""), "")
    if not kind or rule_pattern(layout) is None:
        return None
    got = dict(values or {})
    if conn is not None and order_id is not None and not all(got.get(k) for k in ("customer", "project", "order_no")):
        for key, value in order_values(conn, order_id).items():
            got.setdefault(key, "")
            if not str(got.get(key) or "").strip():
                got[key] = value
    return rule_stem(kind, got.get("customer") or "", got.get("project") or "", layout=layout,
                     order_no=got.get("order_no") or "")


def example(pattern: str) -> str:
    """规则正文里那个例子（固定的样例值：写进规则正文的字要每次都一样）。"""
    return render(pattern, customer="某某玻璃有限公司", project="某某工程", kind="合同", order_no="JX261031001",
                  now=datetime(2026, 10, 31, 10, 23, 45))


def file_in(folder: Path | str, stem: str, suffix: str) -> Path:
    """`<folder>/<stem><suffix>`，撞上已有的接「_2」（`exports.fresh_path`）。"""
    from bll.exports import fresh_path

    return fresh_path(Path(folder) / f"{stem}{suffix}")
