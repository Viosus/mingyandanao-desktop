"""单据格式：知识库里的一类页（`model.FORMAT_KIND`），一页写一家公司的一种单据怎么认、哪一格是什么（2026-11-29）。

由来
----
用户：「从南玻信义等大公司来的单子很多都有自己的表达方式，从编号到长宽的表达到其他都会不一样。现在设想在知识库中
单开一个类，专门存储大公司相关的格式，帮助整理和审单等功能做识别和核对……有用户已经反映南玻的单子尺寸识别不到了。」

查下来的病根（`docs/大公司/` 里那几份真单据，2026-11-29 沙箱真跑）：南玻的「生产加工单」没有「编号 / 宽度 / 高度」这几列——
编号写在「标签」、尺寸在「产品规格」一格里写成 `1169*4044`、数量是「片数」、产品是表头上面那一段的代号与描述，
而且一张工作表里一张接一张摞着好几张加工单。程序的料单读法一行都读不出，审单全靠模型；模型读到了尺寸，可那一行太长
（尺寸和片数中间隔着一长格分层尺寸），引用的片段里没有数量，被核对闸门整条丢掉，页签上就成了「尺寸：没收到」。

一页长什么样
------------
正文里一段「读法：」，一行一条「名字：值」，到「说明：」那一行（或正文结束）为止；别的字都是给模型看的说明::

    读法：
    - 认这种单据：南玻；生产加工单
    - 编号：标签
    - 宽×高：产品规格
    - 数量：片数
    - 产品名称：产品描述、产品名称
    - 需方：公司名称
    说明：
    「产品名称」那一格是代号……

- 「认这种单据」：分号隔开的几组**都要**在单据里出现，一组里顿号隔开的几个词出现**任一个**就算（「南玻」和「生产加工单」都在）。
- 别的每一条的值是单据上那一格的名字（表头的字，或者「公司名称：」这种左边的标签），顿号隔开几个 = 按先后找、先找到的算。
  是表头上的一列就每行各读各的；不是列、而是表头上面那一段里「标签在左、值在右」的一格，就整张加工单用同一个值。
- 表头上面那一段的值没有自己的标签、挨在别的标签后面第几格的，写「标签右边第N格」（2026-12-08 旗滨：发单的那家公司
  写在「订单编号：| M2611… | 天津某某有限公司」第二格，没有标签，写「需方：订单编号右边第2格」）。数的是那个标签右边
  有字的格（空格子不算），碰到下一个标签就停；只有表头上面那一段的几条（`BLOCK_KEYS`）能这么写。
- 能写哪几条只此一份（`FIELDS`）：类型目录由开发者写，厂里的人只填值（铁律 1，同程序执行的规则）。

口径（别改松）
--------------
1. **程序照着读表**（`bll/parsers/format_sheet.py`）：读出来的编号、宽、高、数量是单据上那一格的原值，一个数不猜；
   这一页的认法对不上、表头找不到就不读，照旧交给原来的读法与模型。
2. **认上了才带给模型**：`assemble` 对这一类页只看原文对不对得上「认这种单据」，不按适用 / 版式 / 客户 / 命中词挑；
   收件箱读文件的提示词同样只接认上了的那几页（`notes_for`）。没认上的一个字不发。
3. **只认公司共享、已确认的页**（随程序发的也算）；读法写错的页存不进去（`model.validate_keys` 调 `problems`）——
   存了不生效而一个字不说，比存不进去糟。
4. 随程序发的那几页（`config/prompt_knowledge_formats.md`）只写这家公司对每一家加工厂都一样的单据样子（表头叫什么、
   尺寸怎么写）；哪一家厂和它之间的价格、交期、联系人不写在那里。代号的意思只写单据上自己对照得出来的，不猜。

纯 bll、零 Qt、零模型。
"""

from __future__ import annotations

import re
import sys
import unicodedata
from dataclasses import dataclass, field

READING_HEAD = "读法"
NOTES_HEAD = "说明"

#: 能写哪几条：名字 → 程序里的键。**名字只此一份**；加一条 = 这里登记、读表那边（`format_sheet`）用上、文件头那张样例补一行。
FIELDS = {
    "认这种单据": "match",
    "编号": "glass_no",
    "宽×高": "width_height",      # 一格里写两个数：前一个是宽、后一个是高（「1169*4044」）
    "高×宽": "height_width",      # 一格里写两个数：前一个是高、后一个是宽
    "宽": "width",
    "高": "height",
    "数量": "qty",
    "面积": "area",
    "产品名称": "config",
    "图号": "drawing_no",
    "箱号": "box_no",
    "弯钢半径": "radius",
    "备注": "remark",
    # 2026-12-07 旗滨「汇总」那张表上逐行写着单价、总价（用户第 10 条：多工作表的单据要读全）
    "单价": "unit_price",
    "金额": "amount",
    "需方": "customer",
    "项目名称": "project",
    "客户单号": "order_ref",
    "下单日期": "order_date",
    "交货日期": "delivery_date",
    # 2026-12-08 旗滨 / 南玻表头上面那一段的「订单说明」：这一张加工单的加工与质量要求（录进 ERP 时当加工要求的底子）
    "加工要求": "requirements",
}
#: 每行各读各的那几条（得是表头上的一列才算数；「产品名称」两可：是列就逐行读，不是就整张单用表头上面那一格）
ROW_KEYS = ("glass_no", "width_height", "height_width", "width", "height", "qty", "area", "config", "drawing_no",
            "box_no", "radius", "remark", "unit_price", "amount")
#: 整张加工单一个值的那几条（表头上面那一段里「标签在左、值在右」）
BLOCK_KEYS = ("config", "customer", "project", "order_ref", "order_date", "delivery_date", "requirements")
#: 认法里一个词至少几个字（一个字的词哪份单据里都有，等于没写）
MIN_WORD = 2
#: 「标签右边第N格」最多数到第几格（再远多半是数错了，不如说清楚）
MAX_NTH = 9

_LINE_RE = re.compile(r"^\s*(?:[-*•·]\s*)?([^：:]{1,12}?)\s*[：:]\s*(.*?)\s*$")
_HEAD_RE = re.compile(r"^\s*(?:[-*•·#]\s*)*(读法|说明)\s*[：:]?\s*$")
_TIMES_RE = re.compile(r"[xX*＊]")
_GROUP_SPLIT = re.compile(r"[；;]")
_WORD_SPLIT = re.compile(r"[、,，]")
#: 「订单编号右边第2格」：标签 + 第几格（第二格、第 2 格都认）
_NTH_RE = re.compile(r"^(.+?)\s*右边\s*第\s*([0-9]+|[一二三四五六七八九])\s*格$")
_CN_DIGITS = "一二三四五六七八九"


def fold(text) -> str:
    """比字用：全角转半角、大小写折叠、去掉全部空白（单据上的字常被折行、对齐的空格劈开）。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or "")).casefold())


def label_key(text) -> str:
    """一格表头 / 标签的字归一成比对用的样子：`fold` 之后去掉结尾的冒号（「订单编号：」与「订单编号」是同一格）。"""
    return fold(text).rstrip(":：")


def _field_name(raw: str) -> str:
    return _TIMES_RE.sub("×", unicodedata.normalize("NFKC", str(raw or "")).strip()).replace(" ", "")


@dataclass
class Format:
    """一页单据格式解析出来的样子。`labels`：键 → 单据上那一格的几种叫法（已归一，`label_key`）。"""

    title: str = ""
    page_id: str = ""
    #: 几组词都要出现、每组里任一个出现就算（已 `fold`）
    match: tuple = ()
    labels: dict = field(default_factory=dict)
    #: 读法之外的字（给模型看的说明）
    notes: str = ""
    #: 这一页的正文原样（带给模型的就是它）
    body: str = ""
    #: 「标签右边第N格」那几条：(键, 标签) → N（≥ 2；没写就是第 1 格）
    nth: dict = field(default_factory=dict)

    def of(self, key: str) -> tuple:
        return tuple(self.labels.get(key) or ())

    def nth_of(self, key: str, label: str) -> int:
        """这一条读法里这个标签取右边第几格（没写是 1）。"""
        return int(self.nth.get((key, label)) or 1)

    @property
    def reads_rows(self) -> bool:
        """写没写逐片那张表怎么读：编号与尺寸都有才读表（只写了认法与说明的页只带给模型）。"""
        return bool(self.of("glass_no")) and self.has_size

    @property
    def has_size(self) -> bool:
        return bool(self.of("width_height") or self.of("height_width") or (self.of("width") and self.of("height")))

    def matches(self, folded_text: str) -> bool:
        """这份单据是不是这一种：`folded_text` 是 `fold` 过的原文。认法空着恒不算。"""
        if not self.match or not folded_text:
            return False
        return all(any(w in folded_text for w in group) for group in self.match)


def _split(body: str) -> tuple[list[str], list[str], bool]:
    """正文 → (读法那几行, 别的行, 有没有「读法：」那一行)。"""
    reading: list[str] = []
    rest: list[str] = []
    mode = ""
    found = False
    for line in str(body or "").splitlines():
        m = _HEAD_RE.match(line)
        if m:
            mode = m.group(1)
            found = found or mode == READING_HEAD
            continue
        (reading if mode == READING_HEAD else rest).append(line)
    return reading, rest, found


def _label_and_nth(word: str) -> tuple[str, int]:
    """读法里一个标签词 → (归一的标签, 右边第几格)。「订单编号右边第2格」→ ("订单编号", 2)；没写第几格是 1。"""
    text = unicodedata.normalize("NFKC", str(word or "")).strip()
    m = _NTH_RE.match(text)
    if not m:
        return label_key(text), 1
    raw = m.group(2)
    nth = int(raw) if raw.isdigit() else _CN_DIGITS.index(raw) + 1
    return label_key(m.group(1)), max(1, nth)


def parse(body: str, *, title: str = "", page_id: str = "") -> tuple[Format, list[str]]:
    """正文 → (格式, 要说给人听的问题)。问题非空 = 这一页的读法不能用（`problems` 给保存那道闸、`load` 跳过它）。"""
    reading, rest, found = _split(body)
    fmt = Format(title=str(title or ""), page_id=str(page_id or ""), body=str(body or "").strip(),
                 notes="\n".join(rest).strip())
    bad: list[str] = []
    if not found:
        return fmt, [f"正文里没有「{READING_HEAD}：」那一段"]
    labels: dict = {}
    for line in reading:
        if not line.strip():
            continue
        m = _LINE_RE.match(line)
        name = _field_name(m.group(1)) if m else ""
        if not m or name not in FIELDS:
            shown = line.strip()[:20]
            bad.append(f"读法里「{shown}」这一行认不出，能写的是：{'、'.join(FIELDS)}")
            continue
        key, value = FIELDS[name], m.group(2)
        if key == "match":
            groups = []
            for part in _GROUP_SPLIT.split(value):
                words = tuple(w for w in (fold(x) for x in _WORD_SPLIT.split(part)) if w)
                if not words:
                    continue
                short = [w for w in words if len(w) < MIN_WORD]
                if short:
                    bad.append(f"「认这种单据」里的词至少 {MIN_WORD} 个字，「{short[0]}」太短")
                groups.append(words)
            fmt.match = tuple(groups)
            continue
        names: list[str] = []
        for word in _WORD_SPLIT.split(value):
            label, nth = _label_and_nth(word)
            if not label:
                continue
            if nth > 1:
                if key not in BLOCK_KEYS:
                    bad.append(f"读法里「{name}」是表里的一列，不能写「右边第几格」")
                    continue
                if nth > MAX_NTH:
                    bad.append(f"读法里「{name}」写的是右边第 {nth} 格，最多数到第 {MAX_NTH} 格")
                    continue
                fmt.nth[(key, label)] = nth
            if label not in names:
                names.append(label)
        if not names:
            bad.append(f"读法里「{name}」后面没写是单据上的哪一格")
            continue
        labels[key] = tuple(names)
    fmt.labels = labels
    if not fmt.match:
        bad.append("读法里没写「认这种单据」")
    # 「宽×高」一条与「宽」「高」两条可以都写：同一家的单据有两种摆法时（表单式只有「产品规格」，平铺那张另有「宽度」「高度」）
    # 分开的两格先认、读不全再认合在一格的（`format_sheet._size`）
    if any(labels.get(k) for k in ("glass_no", "qty", "width", "height", "width_height", "height_width")):
        if not labels.get("glass_no"):
            bad.append("读法里没写「编号」是哪一格")
        if not fmt.has_size:
            bad.append("读法里没写尺寸在哪一格（「宽×高」一条，或「宽」「高」两条）")
    return fmt, bad


def problems(body: str) -> list[str]:
    """这一页的读法有什么写得不对（空 = 能用）。保存那道闸用（`model.validate_keys`）。"""
    return parse(body)[1]


# ---------------------------------------------------------------- 取这家厂现在有哪几页

_CACHE: dict = {"sig": None, "formats": []}


def _signature():
    """随程序发的知识文件与本机快照的样子（路径、改动时间、大小）：没变就不重读。取不出回 None（不缓存）。"""
    try:
        from bll.knowledge import snapshot, sources

        parts = []
        for p, _source in sources.knowledge_files():
            st = p.stat()
            parts.append((str(p), st.st_mtime_ns, st.st_size))
        snap = snapshot.path()
        if snap is not None and snap.is_file():
            st = snap.stat()
            parts.append((str(snap), st.st_mtime_ns, st.st_size))
        return tuple(parts)
    except Exception:  # noqa: BLE001 - 取不出就每次现读
        return None


def from_pages(pages) -> list[Format]:
    """几页里能用的单据格式：单据格式那一类、公司共享、已确认、读法写对了的。读法写错的那一页跳过并记进运行记录。"""
    from bll.knowledge.model import is_doc_format

    out: list[Format] = []
    for p in pages or []:
        if not is_doc_format(p) or str(getattr(p, "owner", "") or "") or getattr(p, "status", "") != "confirmed":
            continue
        fmt, bad = parse(getattr(p, "body", ""), title=getattr(p, "title", ""), page_id=getattr(p, "id", ""))
        if bad:
            print(f"[doc_formats] 「{fmt.title}」的读法没用上：{'；'.join(bad)}", file=sys.stderr, flush=True)
            continue
        out.append(fmt)
    return out


def with_shipped_fallback(merged, shipped) -> list:
    """厂里改了随程序发的那一页、还没确认的这段时间，照旧用随程序发的那一份。

    合页时库里同名的页不管什么状态都顶掉随程序发的（`sources.merge`）——别的知识页顶掉了只是模型少看一页，
    这一类页顶掉了程序就不再照它读表，南玻的尺寸又读不出来，而人只是点开改了一个字、还没等到审核。
    厂里**关掉**的（合好的页里没有这个名字了）不放回来：那是明说不用。"""
    from bll.knowledge.model import is_doc_format

    waiting = {str(getattr(p, "slug", "") or "") for p in merged or []
               if is_doc_format(p) and not str(getattr(p, "owner", "") or "")
               and getattr(p, "status", "") != "confirmed"}
    back = [p for p in shipped or []
            if is_doc_format(p) and not str(getattr(p, "owner", "") or "")
            and getattr(p, "status", "") == "confirmed" and str(getattr(p, "slug", "") or "") in waiting]
    return list(merged or []) + back


def load() -> list[Format]:
    """这家厂现在能用的单据格式（随程序发的 + 本机快照里公司库的；**不连库**，同转格式那条路）。永不抛。"""
    sig = _signature()
    if sig is not None and _CACHE["sig"] == sig:
        return list(_CACHE["formats"])
    try:
        from bll.knowledge import sources

        pages, _status = sources.load_pages(None, owner="")
        shipped, _problems = sources.load_shipped()
        formats = from_pages(with_shipped_fallback(pages, shipped))
    except Exception as exc:  # noqa: BLE001 - 知识读不出只是少一种读法，照旧交给原来的读法
        print(f"[doc_formats] 单据格式没读出来：{exc!r}", file=sys.stderr, flush=True)
        return []
    if sig is not None:
        _CACHE["sig"], _CACHE["formats"] = sig, list(formats)
    return formats


def clear_cache() -> None:
    _CACHE["sig"], _CACHE["formats"] = None, []


def matching(text: str, formats=None) -> list[Format]:
    """这段原文认得上哪几种单据（照页的先后）。"""
    folded = fold(text)
    if not folded:
        return []
    return [f for f in (load() if formats is None else formats) if f.matches(folded)]


#: 给模型看的那一段的抬头（收件箱读文件用；转格式、AI 核对走 `assemble` 的公司知识段）
NOTES_HEAD_LINE = "〔这份单据的格式 · {title}〕"


def notes_for(text: str, formats=None) -> str:
    """原文认上了的那几页，摆成接进提示词的一段；一页都没认上回空串（一个字不发）。"""
    hit = matching(text, formats)
    if not hit:
        return ""
    return "\n\n".join(f"{NOTES_HEAD_LINE.format(title=f.title)}\n{f.body}" for f in hit)


__all__ = ["READING_HEAD", "NOTES_HEAD", "FIELDS", "ROW_KEYS", "BLOCK_KEYS", "Format", "fold", "label_key", "parse",
           "problems", "from_pages", "load", "clear_cache", "matching", "notes_for", "NOTES_HEAD_LINE"]
