"""玻璃配置的收件箱读法（2026-09-28）。

拆层**不重写**：包一层 `bll/pricing/cost_model.parse_layers`（`+` 拆段、开头数字是厚度、PVB/SGP 是胶片、
`12A` / `16Ar` 是间隔层），它本身一个字不改——报价的测试锁着它。这里只补报价用不上、收件箱要的几样：

- **每片钢不钢**：「钢 / 钢化」= 全钢、「半钢」= 半钢、「不钢」= 不钢化，都没写 = 空（不猜）。
  写在整条末尾的描述词（「…钢化中空玻璃」）对每片都适用；末尾只写「6钢」就只是那一片。
- **`Ar` 与 `A` 之分**：`parse_layers` 的 `_SPACER_RE` 把两者当一样（报价不关心），而工艺文档写明
  「R 代表充氩气，不充则不写」——所以 `12A` 是「没写充氩」，由 `infer` 按这条推「不充气」。
- **三银**：`parse_layers` 只认单银 / 双银，三银会被当成「写了 Low-E 没写几银」。
- **胶片是国产还是进口**：**不采用 `parse_layers` 的 `origin="国产"` 缺省**——那是报价的缺省，
  收件箱里没写就是「国产还是进口没写」。胶片颜色同理，只认原文写了的。

读不出的配置（空、没有一片玻璃）如实交 `unreadable`，调用方说「这几行的配置读不出」，不猜加工方式。

2026-10-20（用户报两单工艺审核错审）补两处：
- **「/」也是分层的记号**：委外单 / 家装单上写「12mm超白(平钢.均质)/3.04PVB/12mm超白(平钢.均质)」，原先整条读不出、
  每一片都「判断不了」。后面紧跟数字的「/」当「+」（「QDE11-58」「1/2」这种不跟在段尾、不受影响的写法照旧）。
- **读出来的厚度超过 60mm 就不是玻璃配置**：AI 读图纸文字时把整行「926*3332*15mm=2件」当成了规格，`parse_layers`
  照「段首数字是厚度」读出一片 926mm 的玻璃，工艺审核就报「原片厚度 926mm 不在常用厚度里」。哪一片都没有这么厚的玻璃，
  如实交 `unreadable`（多半是把尺寸当成了配置），不拿它判。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from bll.pricing.cost_model import parse_layers

TEMPER_FULL = "全钢"
TEMPER_HALF = "半钢"
TEMPER_NONE = "不钢化"

_ARGON_RE = re.compile(r"\d(?:\.\d+)?\s*(?:mm)?\s*A\s*r", re.IGNORECASE)
_FILM_COLOR_RE = re.compile(r"(透明|白色|黑色|茶色|瓷白|浅灰|灰色|蓝色|绿色|乳白)")
# 整条末尾那种描述词：「钢化中空玻璃」「钢化夹层」「钢化夹胶玻璃」
_TAIL_TEMPER_RE = re.compile(r"(半钢化|钢化)\s*(?:夹层|夹胶|中空|双中空|玻璃)")
#: 「…)/3.04PVB/12mm…」：后面紧跟数字的「/」是分层记号，当「+」
_SLASH_LAYER_RE = re.compile(r"\s*/\s*(?=\d)")
#: 一片玻璃最厚也到不了这个数（毫米）；读出来超过它，读的就不是配置（多半是尺寸）
MAX_PANE_MM = 60.0


@dataclass
class PaneSpec:
    thickness_mm: float
    glass: str = "白玻"          # 白玻 / 超白
    coat: str = ""               # "" / 单银 / 双银 / 三银 / ?（写了 Low-E 没写几银）
    temper: str = ""             # "" / 全钢 / 半钢 / 不钢化
    homogenized: bool = False
    bend: str = ""
    raw: str = ""


@dataclass
class FilmSpec:
    thickness_mm: float
    kind: str                    # PVB / SGP
    origin: str = ""             # "" / 国产 / 进口（没写就是空）
    color: str = ""
    raw: str = ""


@dataclass
class SpacerSpec:
    mm: float
    argon: bool = False          # True = 写了 Ar；False = 只写了 A
    raw: str = ""


@dataclass
class GlassSpec:
    config: str
    panes: list[PaneSpec] = field(default_factory=list)
    films: list[FilmSpec] = field(default_factory=list)
    spacers: list[SpacerSpec] = field(default_factory=list)
    #: 读不出时的原因（空串 = 读得出）
    unreadable: str = ""

    @property
    def process(self) -> str:
        """问卷第 8 题那五个选项之一；读不出返回空串。"""
        if self.unreadable or not self.panes:
            return ""
        if self.films and self.spacers:
            return "夹层中空"
        if self.films:
            return "夹层"
        if self.spacers:
            return "中空"
        if len(self.panes) == 1:
            return "钢化单片" if self.panes[0].temper in (TEMPER_FULL, TEMPER_HALF) else "普通单片"
        return ""

    @property
    def has_coating(self) -> bool:
        return any(p.coat for p in self.panes)


_NOT_TEMPERED_RE = re.compile(r"(?:不|非|未)\s*钢")
_LOWE_WORD_RE = re.compile(r"low-?e|[单双三]银", re.IGNORECASE)


def _temper_of(seg: str) -> str:
    if "半钢" in seg:
        return TEMPER_HALF
    if _NOT_TEMPERED_RE.search(seg):                  # 不钢 / 非钢化 / 未钢化（2026-09-28 复核：原先都读成全钢）
        return TEMPER_NONE
    if "钢" in seg:
        return TEMPER_FULL
    return ""


def read(config: str) -> GlassSpec:
    """读一条玻璃配置。"""
    # 全角「＋」「Ａ」先归一（NFKC）：原先 `6钢＋12A＋6钢` 读成一片、`12Ａ` 读成第三片玻璃，一句「读不出」都没有
    text = unicodedata.normalize("NFKC", str(config or "")).strip()
    out = GlassSpec(config=text)
    if not text:
        out.unreadable = "没写玻璃配置"
        return out
    layers = parse_layers(_SLASH_LAYER_RE.sub("+", text))
    if not layers.panes:
        out.unreadable = "读不出这条配置里的玻璃"
        return out
    thick = [p.thickness_mm for p in layers.panes if p.thickness_mm and p.thickness_mm > MAX_PANE_MM]
    if thick:
        out.unreadable = f"读出来的厚度 {fmt_mm(thick[0])}mm 不像玻璃厚度"
        return out
    for p in layers.panes:
        coat = p.coat
        if "三银" in p.raw_text:
            coat = "三银"
        elif coat == "?" and not _LOWE_WORD_RE.search(p.raw_text):
            coat = "镀膜"                               # 「热反射镀膜」不是 Low-E，不推单银
        out.panes.append(PaneSpec(
            thickness_mm=p.thickness_mm, glass=p.glass, coat=coat,
            temper=_temper_of(p.raw_text), homogenized=p.homogenized,
            bend=p.bend, raw=p.raw_text))
    for f in layers.films:
        origin = "进口" if "进口" in f.raw_text else ("国产" if "国产" in f.raw_text else "")
        m = _FILM_COLOR_RE.search(f.raw_text)
        out.films.append(FilmSpec(thickness_mm=f.thickness_mm, kind=f.kind, origin=origin,
                                  color=m.group(1) if m else "", raw=f.raw_text))
    # 配置里别处写了「充氩」（`12A充氩气`、`…（充氩）`、`中空充氩`）就是充了：不能照 `12A` 推「不充气」
    argon_said = "氩" in text
    for s in layers.spacers:
        out.spacers.append(SpacerSpec(mm=s.mm, argon=bool(_ARGON_RE.search(s.raw_text)) or argon_said,
                                      raw=s.raw_text))
    # 末尾的描述词对每片都适用——只在前面没有哪一片单独写了钢不钢时（同 parse_layers 的均质口径）
    tail = _TAIL_TEMPER_RE.search(out.panes[-1].raw)
    if tail and not any(p.temper for p in out.panes[:-1]):
        word = TEMPER_HALF if tail.group(1).startswith("半") else TEMPER_FULL
        for p in out.panes:
            p.temper = word
    return out


TEMPER_BENT = "弯钢"


def temper_label(pane: PaneSpec) -> str:
    """收件箱「钢化」那一项的说法（2026-10-21 下单信息表（新）：全钢 / 半钢 / 弯钢 / 不钢）：钢化（全钢、半钢）的一片又写了
    正弯 / 反弯 / 弯钢就是「弯钢」；其余照 `temper`（没写是空串）。"""
    if pane.bend and pane.temper in (TEMPER_FULL, TEMPER_HALF):
        return TEMPER_BENT
    return pane.temper


def fmt_mm(value: float) -> str:
    """厚度 / 宽度的显示：整数不带小数点，其余去掉尾零。"""
    return str(int(value)) if float(value).is_integer() else f"{value:g}"
