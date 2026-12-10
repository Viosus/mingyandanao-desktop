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

2026-11-29（大公司的单据把配置写成全称，南玻生产加工单的「产品描述」：
「10mm超白半弯钢化/3.04mm透明/10mm超白半弯钢化镀膜(BJ42N9/TB)#2+12mm暖边条氩气(国产结构胶)+10mm超白弯钢化」）补四处——
原先这一条读成五片玻璃、没有胶片、没有中空层，审单于是报「夹层：否」「中空：否」，和单据上写的打架：
- **中空层写成字的**（「12mm暖边条氩气(国产结构胶)」「12铝条」）：段首数字后面紧跟暖边 / 铝条 / 铝框 / 间隔条的是间隔层，
  这一段里有「氩」字就是充氩。只在交给 `parse_layers` 之前把这一段的开头换成它认得的「12Ar」「12A」，那一份一个字不改。
- **没写名字的胶片**（「/3.04mm透明/」）：厚度是 0.38 或 0.89 的整数倍（胶片的规格）、不是整数、这一段里又没有玻璃的字，
  是胶片不是一片玻璃；类别（PVB / SGP）单据上没写就空着，不猜。
- **「半弯钢化」「弯半钢化」是半钢**（原先只认连着写的「半钢」，「半弯钢化」读成了全钢）。
- **膜系号与膜面写在配置里的**（镀膜那一片后面括号里字母加数字的一串、「#2」）：交给 `coating_marks`，审单「膜系、膜面」
  那一项不再说「膜系号、膜面没写」。

2026-12-08（CLAUDE.md 铁律 14）：切层、认层、读每一片改由 `bll/quote_core/glass_name` 做，报价、转合同、工艺审核同一份；
上面那几样补丁（「/」分层、中空层写成字、没写名字的胶片、60mm 上限）都搬进了那一份，这里不再各补一遍，只把结果换成收件箱
要的样子。新认得的：层间「＋」「-」、`超白12mm钢化`、开头的「中空玻璃：」、`PVB1.52` `1.52胶片`、`12ar` `12mmA` `12mm氩气`、
`（全超白）`、`L0W-E`、`HS8` `TP15` 钢化代号。**不是玻璃的**（`3mm铝单板`、`20mm石材`、`副框`）交 `not_glass`（同时 `unreadable`
写明不是玻璃），调用方不拿它判加工、钢化。胶片、中空层没写厚度的（「15+pvb+15」）照记一层、厚度是 None，原先整层丢掉、
说成「夹层：否」。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from bll.quote_core.glass_name import MAX_PANE_MM, layers_of
from bll.quote_core.glass_name import parse as parse_name

TEMPER_FULL = "全钢"
TEMPER_HALF = "半钢"
TEMPER_NONE = "不钢化"

#: 镀膜那一片后面括号里的膜系号（字母开头、带数字，「BJ42N9/TB」「XD68118-00-T」「TMSE174@」）与膜面记号「#2」
_SERIES_RE = re.compile(r"[（(]\s*([A-Za-z]{2,}[A-Za-z0-9]*\d[A-Za-z0-9/@\-]*)\s*[)）]")
_SURFACE_RE = re.compile(r"#\s*([1-8])(?!\d)")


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
    thickness_mm: float | None   # 没写厚度（「15+pvb+15」）是 None
    kind: str                    # PVB / SGP / EVA / ""（没写名字）
    origin: str = ""             # "" / 国产 / 进口（没写就是空）
    color: str = ""
    raw: str = ""


@dataclass
class SpacerSpec:
    mm: float | None             # 没写宽度是 None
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
    #: 这一行不是玻璃时写着的东西（「铝单板」「副框」）；是玻璃回空串。不是玻璃时 `unreadable` 也写明，调用方不拿它判加工
    not_glass: str = ""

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


_TEMPER = {"钢化": TEMPER_FULL, "半钢化": TEMPER_HALF, "不钢化": TEMPER_NONE}
#: 收件箱「膜系」那一项分得出的几种；Low-E 没写几银、无银都当「写了 Low-E 没写几银」（`?`），不是 Low-E 的镀膜写「镀膜」
_COAT = {"三银": "三银", "双银": "双银", "单银": "单银", "无银": "?", "Low-E": "?", "镀膜": "镀膜"}


def read(config: str) -> GlassSpec:
    """读一条玻璃配置（`glass_name.parse` 读，这里换成收件箱的样子）。"""
    text = unicodedata.normalize("NFKC", str(config or "")).strip()
    out = GlassSpec(config=text)
    if not text:
        out.unreadable = "没写玻璃配置"
        return out
    # 术语库认得的代号先写成标准写法再读（2026-12-05，`bll/terms/library.expand_config`）：膜系号写成几银、
    # 厚度后面的代号写成颜色（「6CH XETN0080-T#2+12A+6CH」读成超白单银 Low-E）。`out.config` 照旧是原样那一串
    # （膜系号、膜面记号要从原样里取）；没有认得的代号时一个字不变
    from bll.terms.library import expand_config

    name = parse_name(expand_config(text))
    if name.not_glass:
        out.not_glass = name.not_glass
        out.unreadable = f"不是玻璃（{name.not_glass}）"
        return out
    if not name.panes:
        big = next((float(m.group(1)) for x in name.layers if x.kind == "unknown"
                    for m in [re.match(r"\s*(\d+(?:\.\d+)?)", unicodedata.normalize("NFKC", x.raw))] if m), None)
        out.unreadable = (f"读出来的厚度 {fmt_mm(big)}mm 不像玻璃厚度" if big is not None and big > MAX_PANE_MM
                          else "读不出这条配置里的玻璃")
        return out
    if name.unknown:
        out.unreadable = f"认不出「{name.unknown[0].raw}」是哪一层"
        return out
    for p in name.panes:
        out.panes.append(PaneSpec(
            thickness_mm=float(p.thickness), glass="超白" if p.color == "超白" else "白玻",
            coat=_COAT.get(p.coat, ""), temper=_TEMPER.get(p.temper, ""), homogenized=p.soak,
            bend=p.bend, raw=p.raw))
    for f in name.films:
        out.films.append(FilmSpec(thickness_mm=f.thickness, kind=f.film, origin=f.origin, color=f.film_color,
                                  raw=f.raw))
    for sp in name.spacers:
        out.spacers.append(SpacerSpec(mm=sp.thickness, argon=sp.gas == "Ar", raw=sp.raw))
    return out


def coating_marks(config: str) -> tuple[list[str], list[str]]:
    """配置里写着的 (膜系号, 膜面记号)：镀膜 / Low-E 那一片后面括号里字母加数字的一串、「#2」。没写是空表。
    只在这一片写了镀膜或 Low-E 时才认（「(XD…)」跟在别的字后面的不算）。"""
    text = unicodedata.normalize("NFKC", str(config or ""))
    series: list[str] = []
    faces: list[str] = []
    for seg in layers_of(text):
        if not re.search(r"镀膜|low-?e|[单双三]银", seg, re.IGNORECASE):
            continue
        for m in _SERIES_RE.finditer(seg):
            if m.group(1) not in series:
                series.append(m.group(1))
        for m in _SURFACE_RE.finditer(seg):
            mark = f"#{m.group(1)}"
            if mark not in faces:
                faces.append(mark)
    return series, faces


TEMPER_BENT = "弯钢"


def temper_label(pane: PaneSpec) -> str:
    """收件箱「钢化」那一项的说法（2026-10-21 下单信息表（新）：全钢 / 半钢 / 弯钢 / 不钢）：钢化（全钢、半钢）的一片又写了
    正弯 / 反弯 / 弯钢就是「弯钢」；其余照 `temper`（没写是空串）。"""
    if pane.bend and pane.temper in (TEMPER_FULL, TEMPER_HALF):
        return TEMPER_BENT
    return pane.temper


def fmt_mm(value: float | None) -> str:
    """厚度 / 宽度的显示：整数不带小数点，其余去掉尾零；没写（None）回「未提供」。"""
    if value is None:
        return "未提供"
    return str(int(value)) if float(value).is_integer() else f"{value:g}"
