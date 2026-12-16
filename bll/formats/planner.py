"""整理页的判据：第二个框能选哪几条、这一条为什么转不了、「确认转换」走哪条出口、「转换规则」小窗带哪一类
（2026-10-27，网页版第 5 期）。

在此之前这几样全写在 `activity/format_activity.py` 里（`_options_for` / `_text_options` / `_convert_blocked` /
`_notes_only_blocked` / `_on_confirm` 的分路 / `_rules_scope`），读的是页面上的控件。网页版的整理页要同一份判据，
抄一份就是两份迟早走样（`pdf_scale.is_scale_pair` 与 `sheets` 那一对的教训），所以挪到这里：
**输入是一个 `Box`（框里此刻装着什么），输出是名单、一句话或一条路线**，零 Qt、不连库。
电脑版那几个方法改成「把页面上的状态装进 `Box`、交给这里」，方法名留着（用例拿它们打桩）；网页版服务端照样装一个
`Box` 交给这里。**改判据改这一份**，两边一起变；`tests/test_format_rules_window.py` 那条交叉核对（小窗的分路 =
「确认转换」真走的分路）照旧盯着电脑版，`tests/test_format_planner.py` 盯着这一份本身。

几条从原处搬过来的口径（每条的来历留在 `format_activity.py` 原来那几段的说明里，这里不再抄一遍）：
- 一律按内容判档（`sniff`），不看后缀；
- 框里不止一份时，一次只对一份的那几条（转 DXF、转图片、照原样排版、几份图纸混着别的文件转 PDF）说清、拦下，
  不静默挑一份就转；
- 手上有核对过的料单表、框里只有一份时，转 Excel / PDF / Word 一律用那张表（不再问一遍模型）；
  合同 / 订单 / 对账单 / 「其他」与「原始表 → 最终表」例外，回原文件交给模型填；
- 框里只有临时信息时，要模型整理的那几条照转，只认文件的那几条说一句原因；
- 原因只说原因（铁律 12），不接下一步。

模块级只 import 标准库：电脑版的整理页在启动路上建，`any_export` 一进来就拖着 openpyxl 一大串，用到时再现导。

2026-11-13 用户「整理功能只有转 excel-合同的工作流最完整」：`Box` 多一格 `custom_kind`（「其他」那条的空白表
是什么单据，人放表后的小窗定的版式 key；空 = 没定）——`rules_scope` 对「其他」照它列那一类的规则（没定只带
「都适用」的，老行为），转换真带的那一份同 `custom_form.fill_blank_form(kind=)`。订货明细与「其他」的跑两遍 /
缺漏确认在 `any_export` 那一侧（`_plan_table` / `_plan_custom`），这里的分路（`route` 的 kind 还是 content、
`is_doc_plan` 不认 detail）不动。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional, Sequence

#: 「转成什么格式」那个下拉：六条（值, 名字）
TARGETS = (
    ("xlsx", "转 Excel"),
    ("pdf", "转 PDF"),
    ("docx", "转 Word"),
    ("dxf", "转 DXF"),
    ("image", "转图片"),
    ("text", "提取文字"),
)


def targets_for(ident=None) -> tuple:
    """「转成什么格式」里这个岗位能用的那几条（2026-11-02 按岗位管功能，`bll/auth/features.py` 的 `format.<值>`）。
    单机 / 没登录 / 没岗位 = `TARGETS` 整份；电脑版的整理页与网页版都照它摆第一个框。顺序照 `TARGETS`。"""
    from bll.auth import features

    return tuple((key, text) for key, text in TARGETS if features.allowed(f"format.{key}", ident))


#: 「提取文字」下面那三条 qwen 整理：值 → (落地格式, 转出来的文件那一栏摆的名字)。空串 = 原样纯文字（不经过模型）
TEXT_OPTIONS = {
    "ai_txt": ("txt", "文字（qwen 整理）"),
    "ai_xlsx": ("xlsx", "Excel（qwen 整理）"),
    "ai_docx": ("docx", "Word（qwen 整理）"),
}

#: 图纸转 PDF / 图片时怎么分页（值对上 `bll/dwg/to_pdf.PAGE_MODES`）
PAGE_MODES = (
    ("auto", "自动分页"),
    ("tile", "按 A4 平铺切页"),
    ("layout", "按图纸的布局"),
    ("whole", "整张图挤成一页"),
)

#: 三种「整理成一张表」的目标（厂里的版式对这三种都管用）
TABLE_TARGETS = ("xlsx", "pdf", "docx")

#: 「其他」：人自己放一张空白表当版式。与 `bll.formats.any_export.CUSTOM_LAYOUT` 必须一样（用例钉着）
CUSTOM_LAYOUT = "other"
#: 图纸转 Excel 的「玻璃尺寸统计（立面图）」
TAKEOFF = "glass_takeoff"
#: 图纸转 Excel 的「玻璃尺寸表（加工图）」（2026-11-09 武清：加工图插件那种「一片一张详图」直接出员工那张尺寸表，零模型，
#: `bll/formats/detail_takeoff`）
DETAIL_TAKEOFF = "detail_takeoff"
DETAIL_TAKEOFF_NAME = "玻璃尺寸表（加工图）"
#: 只读图纸的那两条（立面图统计 / 加工图尺寸表）框里混着别的文件时那一句
ONLY_DRAWINGS_SAID = "这一条只读图纸，框里还放着别的文件。"
#: 只读图纸的那两条、框里一份图纸都没有时那一句（`convert_blocked` / `notes_only_blocked` / `route` 同一句）
NO_DRAWING_SAID = "框里还没有图纸。"
#: PDF 转 Excel 的「照原样排版」
PDF_SAME = "pdf_same"
#: 「外协单」（2026-11-23 用户：「整理功能的转excel里面要加上外协单选项」）：照加工承揽合同那一条填一遍，落文件之前弹确认窗
#: 让人勾哪几片外协、补外协厂家与单价，再派生成《外协加工单》（`any_export.OUTSOURCE_LAYOUT`，两处的键与名字用例钉着一样）
OUTSOURCE = "outsource"
OUTSOURCE_NAME = "外协单"


def outsource_name() -> str:
    """第二个框里外协单那一条的名字：这家厂换过外协单就写它起的名字（2026-12-03 出单格式），否则 `OUTSOURCE_NAME`。"""
    try:
        from bll.formats import company_templates as ct

        rec = ct.record_for(OUTSOURCE)
        if rec is not None and rec.replaced and rec.name:
            return rec.name
    except Exception:  # noqa: BLE001
        pass
    return OUTSOURCE_NAME


def outsource_hidden() -> bool:
    """这家厂把外协单停用了（第二个框不列）。"""
    try:
        from bll.formats import company_templates as ct

        return OUTSOURCE in ct.hidden_keys()
    except Exception:  # noqa: BLE001
        return False
#: 「报价单」（2026-11-28 用户：「现在整理功能需要保证两个格式能转：一个是外协单，一个是报价单。需要保证双端都能做。」）：
#: 照加工承揽合同那一条填一遍，落文件时由程序并成一种产品一行、没写价的照价目表补（`bll/formats/quote_sheet`）。
#: Word 与 Excel 两种都出（用户拍板），「转 Excel」下面是 `QUOTE`、「转 Word」下面是 `QUOTE_WORD`（转换那一条只交版式键，
#: 出什么文件由键定）；键与 `any_export.QUOTE_LAYOUT` / `QUOTE_WORD_LAYOUT` 一样（用例钉着）
QUOTE = "quote"
QUOTE_WORD = "quote_word"
QUOTE_NAME = "报价单"
#: 「价格确认书（联动调价）」（2026-12-15 用户：「调价通知书」「转excel和ai里有就行」）：框里的东西读出下单日期与原片价 B，
#: 照公司库里的联动调价台账算、出草案（`bll/formats/wl_price_doc`）。只给库里有台账的厂摆（`Box.wl_price`）
WL_PRICE = "wl_price"
WL_PRICE_NAME = "价格确认书（联动调价）"
WL_PRICE_SAID = "价格确认书不带规则。"
#: 整理页自己派生的几种整份文书（不是厂里版式清单里的那几种）→ 只出哪一种文件
_DERIVED = {OUTSOURCE: "xlsx", QUOTE: "xlsx", QUOTE_WORD: "docx", WL_PRICE: "xlsx"}

#: 对内绘图（2026-12-02 手画图转绘，2026-12-10 改名升级）：照公司库里**对内**那份绘图标准重画一张 DXF。
#: 框里是图片 / 扫描件 / PDF 图纸 / CAD 图纸（DWG、DXF），或者空着（空白起步）时摆；这家公司没配对内绘图标准时灰着
REDRAW = "redraw"
REDRAW_NAME = "对内绘图"
NO_STANDARD_SAID = "这家公司还没有配对内绘图标准。"

#: 对外绘图（2026-12-10）：照公司库里**对外**那份绘图标准重画一张 DXF。输入同对内绘图；没配对外绘图标准时灰着
REDRAW_OUT = "redraw_out"
REDRAW_OUT_NAME = "对外绘图"
NO_OUT_STANDARD_SAID = "这家公司还没有配对外绘图标准。"

#: 转 DXF 那几种做法（值, 名字）的先后照第二个框里摆的先后
DXF_OPTIONS = (REDRAW, REDRAW_OUT, "numbering", "underlay", "sketch", "pdf_scaled", "pdf_raw")

#: 「转换规则」小窗里不带规则的那几条转换各摆的那一句事实
NO_MODEL_SAID = "这一条转换不带规则。"
SHEET_SAID = "Excel 与 CSV 逐格照搬，不带规则。"
RAW_TEXT_SAID = "原样纯文字不带规则。"
TAKEOFF_SAID = "玻璃尺寸统计不带规则。"
DETAIL_TAKEOFF_SAID = "玻璃尺寸表不带规则。"
PDF_SAME_SAID = "照原样排版不带规则。"

#: 第二个框的标题，跟着目标变
OPTION_LABEL = {
    "xlsx": "导出 Excel 的格式",
    "pdf": "导出 PDF 的格式",
    "docx": "导出 Word 的格式",
    "dxf": "转 DXF 的做法",
    "image": "怎么分页",
    "text": "输出文本的格式",
}

#: 框里一份都没有、也没写临时信息时那一句
EMPTY_SAID = "框里还没有文件。"
#: 「按图上的比例」正在找比例时那一句
FINDING_SCALE_SAID = "正在找图上的比例。"


def one_at_a_time(n: int) -> str:
    """一次只转一份的那几条、框里却放着几份时那一句。"""
    return f"框里放着 {n} 份文件，这一条一次只转一份。"


@dataclass
class Box:
    """「要转的文件」框此刻装着什么（判据的全部输入）。

    - `primary`：主文件（最后放进来的那份）的路径，空串 = 框里没有文件；
    - `name`：主文件显示的名字（框里登记的原名；空着就用路径的文件名）；
    - `sniff`：主文件判档的结果（`bll.formats.sniff.Sniff`，判不出 / 没有是 None）；
    - `kinds`：框里**每一份**的档（含主文件，先后同框里；判不出写空串）；
    - `notes`：框底下那段临时信息（已剥首尾空白）；
    - `table`：手上有没有逐格读出来的料单表（有几行）——几份文件时判据自己不用它；
    - `scale_busy`：「按图上的比例」正在找比例；
    - `layouts`：厂里那几种版式（`excel_layouts.available()` 的结果）；None = 用到时现取；
    - `final_sheet`：主文件是不是带「原始表」的工作簿（True / False，或零参数的函数——判它要打开文件，用到才问）；
    - `can_convert_pdf`：矢量 PDF 转 DXF 那两条转不转得了（`exporters.can_convert_pdf` 那样的函数，回 (能不能, 为什么)）；
      None = 用到时现调 `exporters.can_convert_pdf`。
    - `custom_kind`（2026-11-13）：「其他」那条的空白表是什么单据（人放表后的小窗定的版式 key）；
      空 = 没定（只带「都适用」的规则）。
    - `draw_standards`（2026-12-02 起，2026-12-10 改成两份）：这家公司配了哪几份绘图标准（`bll/dwg/draw/company.ready`，
      frozenset of "in"/"out"）——「对内绘图」「对外绘图」亮不亮看它。
    - `wl_price`（2026-12-15）：这家公司的库里有联动调价台账（`company_data` 的 `price_adjust`）——
      「价格确认书（联动调价）」那一条摆不摆看它。
    """

    primary: str = ""
    name: str = ""
    sniff: object = None
    kinds: Sequence[str] = field(default_factory=tuple)
    notes: str = ""
    table: bool = False
    scale_busy: bool = False
    layouts: Optional[Sequence] = None
    final_sheet: object = False
    can_convert_pdf: Optional[Callable[[str], tuple]] = None
    custom_kind: str = ""
    draw_standards: frozenset = frozenset()
    wl_price: bool = False

    @property
    def kind(self) -> str:
        return getattr(self.sniff, "kind", "") if self.sniff is not None else ""

    @property
    def zh(self) -> str:
        return getattr(self.sniff, "zh", "") if self.sniff is not None else ""

    @property
    def is_pdf(self) -> bool:
        return bool(self.sniff is not None and self.sniff.is_pdf)

    @property
    def is_image_like(self) -> bool:
        return bool(self.sniff is not None and self.sniff.is_image_like)

    @property
    def count(self) -> int:
        """框里几份文件（不算临时信息）。"""
        return len(self.kinds) if self.kinds else (1 if self.primary else 0)

    @property
    def one(self) -> bool:
        return self.count <= 1

    @property
    def has_cad(self) -> bool:
        return any(k == "drawing" for k in self.kinds)

    @property
    def all_cad(self) -> bool:
        """框里**全部**文件都是图纸（加工图 + 编号图一起出一份清单、几份图纸并成一份 PDF 靠它）。"""
        return bool(self.kinds) and all(k == "drawing" for k in self.kinds)

    @property
    def shown_name(self) -> str:
        return (self.name or Path(self.primary).name) if self.primary else ""

    def single_table(self) -> bool:
        """手上的料单表这一次用不用得上：只有一份文件时才用（几份时拿它去摆表等于把另外几份整份丢掉）。"""
        return bool(self.table) and self.one

    def layout_list(self) -> list:
        if self.layouts is None:
            from bll.formats.excel_layouts import available

            self.layouts = list(available())
        elif callable(self.layouts):
            self.layouts = list(self.layouts())
        return list(self.layouts)

    def is_final_sheet(self) -> bool:
        got = self.final_sheet
        if callable(got):
            try:
                got = got()
            except Exception:  # noqa: BLE001 - 判不出就当不是，照常走
                got = False
            self.final_sheet = bool(got)
        return bool(got)

    def pdf_ok(self) -> tuple:
        fn = self.can_convert_pdf
        if fn is None:
            from bll.formats.exporters import can_convert_pdf as fn
        return fn(self.primary)


# ---------------------------------------------------------------- 第二个框

def text_options(kind: str) -> list:
    """「提取文字」下面那个框：(值, 名字, 能不能选)。图纸缺省走 qwen 整理那条（图上的字是散着的标注），
    别的文件缺省仍是原样纯文字（文字版直接抽是准的、不花 token）。"""
    raw = ("", "原样纯文字 txt", True)
    ai = [
        ("ai_txt", "整理成文字 txt（qwen）", True),
        ("ai_xlsx", "整理成表格 Excel（qwen）", True),
        ("ai_docx", "整理成 Word（qwen）", True),
    ]
    return ai + [raw] if kind == "drawing" else [raw] + ai


def options_for(box: Box, target: str) -> list:
    """第二个框里该摆哪几条：(值, 名字, 能不能选)。由目标 + 这份文件是什么一起决定；
    空表或只有一条时调用方把这个框连标题一起藏起来。灰着的那几条就是灰着（铁律 12）。"""
    from bll.formats.any_export import is_doc_layout

    kind = box.kind
    if target == "text":
        opts = text_options(kind)
        if not box.primary and box.notes:
            # 框里只有临时信息：原样纯文字只抽文件里的字，灰着排到最后，qwen 整理那三条排前面
            return ([o for o in opts if o[0]]
                    + [(key, zh, False) for key, zh, _ok in opts if not key])
        return opts
    if kind == "drawing" and target in ("pdf", "image"):
        return [(key, zh, True) for key, zh in PAGE_MODES]
    if target == "image":
        return []
    if target in TABLE_TARGETS:
        # 第 0 条只在真会出图纸清单时才叫「图纸清单」（`route` 那一条：转 Excel、主文件是图纸、框里只有它或全是图纸），
        # 混着别的文件时它走的是交给模型整理那一条，叫「不指定」
        sheet_list = target == "xlsx" and kind == "drawing" and (box.one or box.all_cad)
        out = [("", "图纸清单（玻璃 / 小图 / 图号对照）", True) if sheet_list else ("", "不指定", True)]
        if target == "xlsx" and box.is_pdf:
            out.append((PDF_SAME, "照原样排版", True))
        if target == "xlsx":
            # 只读图纸的那两条在「转 Excel」下面**恒摆着**（2026-11-09 第二轮复核 takeoff-8 剩下那一半）：框里还空着、只写了临时信息、
            # 放着一份不是图纸的文件、混着别的文件时都在，选着的那一条不被悄悄换成「不指定」——原先放进一份说明 / PDF / 图片，
            # 这两条从第二个框里消失、落回「不指定」，点确认就交给模型整理（花一次调用，出来的不是员工那张表）。
            # 框里没有图纸时由 `convert_blocked` / `notes_only_blocked` 说「框里还没有图纸。」，`route` 也不交给模型
            out += [(TAKEOFF, "玻璃尺寸统计（立面图）", True), (DETAIL_TAKEOFF, DETAIL_TAKEOFF_NAME, True)]
        for lay in box.layout_list():
            if not lay.ok:
                out.append(("", lay.title, False))       # 摆出来但点不中，别悄悄少一项
                continue
            if is_doc_layout(lay.key) and target != getattr(lay, "fmt", "xlsx"):
                continue                                  # 整份文书只出得了模板那一种（合同订单对账单是 Excel、大合同是 Word）
            out.append((lay.key, lay.title, True))
        if target == "xlsx":
            if not outsource_hidden():
                out.append((OUTSOURCE, outsource_name(), True))
            out.append((QUOTE, QUOTE_NAME, True))
            if box.wl_price:
                out.append((WL_PRICE, WL_PRICE_NAME, True))
            out.append((CUSTOM_LAYOUT, "其他", True))
        elif target == "docx":
            out.append((QUOTE_WORD, QUOTE_NAME, True))
        return out
    if target == "dxf":
        out = []
        if box.is_image_like or box.is_pdf or kind == "drawing" or not box.primary:
            # 对内绘图 / 对外绘图：框里是一张图（手画图 / PDF 图纸 / CAD 图纸，读成参数再画），
            # 或者框空着（不放图、直接填尺寸出图）
            out.append((REDRAW, REDRAW_NAME, "in" in box.draw_standards))
            out.append((REDRAW_OUT, REDRAW_OUT_NAME, "out" in box.draw_standards))
        if box.table:
            out.append(("numbering", "编号图", True))
        if box.is_image_like:
            out.append(("underlay", "描图底", True))
            out.append(("sketch", "自动描线（参考稿）", True))
        if kind == "pdf_vector":
            out.append(("pdf_scaled", "按图上的比例换算成毫米", True))
            out.append(("pdf_raw", "不定比例", True))
        return out
    return []


def option_label(target: str, opts: Sequence) -> str:
    """第二个框的标题：只有一条或一条都没有时整个藏起来（返回空串）。"""
    return OPTION_LABEL.get(target, "") if len(opts) > 1 else ""


def pick_index(opts: Sequence, keep: str = "") -> int:
    """重建第二个框之后选第几条：人选过、这一回还在而且能选的那一条接着选上；
    否则第 0 条（它灰着就挑第一条能选的）。一条都没有回 -1。"""
    if not opts:
        return -1
    if keep:
        for i, opt in enumerate(opts):
            if opt[0] == keep and opt[2]:
                return i
    if not opts[0][2]:
        for i, opt in enumerate(opts):
            if opt[2]:
                return i
    return 0


def pick_option(opts: Sequence, keep: str = "") -> str:
    i = pick_index(opts, keep)
    return str(opts[i][0]) if i >= 0 else ""


# ---------------------------------------------------------------- 为什么转不了

def notes_only_blocked(box: Box, target: str, option: str) -> str:
    """框里一份文件都没有、只写了临时信息时，这个目标能不能转。"""
    if box.scale_busy:
        return FINDING_SCALE_SAID
    if target == "dxf":
        if option in (REDRAW, REDRAW_OUT):
            has = ("in" in box.draw_standards) if option == REDRAW else ("out" in box.draw_standards)
            if has:
                return ""            # 对内 / 对外绘图从空白填起：框里有没有文件都行
        return "框里只有临时信息，转不了 DXF。"
    if target == "image":
        return "框里只有临时信息，出不了图片。"
    if target == "text":
        if option in TEXT_OPTIONS:
            return ""
        return "框里只有临时信息，原样纯文字只抽文件里的字。"
    if target == "xlsx" and option in (TAKEOFF, DETAIL_TAKEOFF):
        # 只读图纸的那两条（2026-11-09 第二轮复核 takeoff-8）：临时信息里没有图纸，同 `convert_blocked` 那一句
        return NO_DRAWING_SAID
    if target in TABLE_TARGETS:
        return ""
    return f"还不会转成「{target}」。"


#: 框里摆着一个解不开的压缩包（解得开的放进来时已经换成了里面的文件）。原因放进框那一刻已经说过
ARCHIVE_NOT_OPENED = "「{name}」是压缩包，没解开。"


def convert_blocked(box: Box, target: str, option: str) -> str:
    """这个目标现在能不能转：能转回空串，不能转回中文原因（铁律 6）。一律按内容判，不看后缀。
    转着的时候不拦（再点一次就排进队），只有找比例那一下要等。"""
    from bll.formats.content import READABLE_KINDS

    if not box.primary:
        if box.notes:
            return notes_only_blocked(box, target, option)
        if target == "dxf" and option in (REDRAW, REDRAW_OUT):
            has = ("in" in box.draw_standards) if option == REDRAW else ("out" in box.draw_standards)
            if has:
                return ""            # 对内 / 对外绘图从空白填起（2026-12-02）：不放图也能直接填尺寸出图
        return EMPTY_SAID
    name = box.shown_name
    kind, zh = box.kind, box.zh
    if box.scale_busy:
        return FINDING_SCALE_SAID
    n = box.count
    if n > 1 and target in ("dxf", "image"):
        return one_at_a_time(n)
    if target == "dxf":
        if not options_for(box, "dxf"):
            return f"「{name}」是{zh}，转不了 DXF。"
        if option in (REDRAW, REDRAW_OUT):
            label = REDRAW_NAME if option == REDRAW else REDRAW_OUT_NAME
            if not (box.is_image_like or box.is_pdf or kind == "drawing"):
                return f"「{name}」是{zh}，{label}要的是一张图。"
            if option == REDRAW:
                return "" if "in" in box.draw_standards else NO_STANDARD_SAID
            return "" if "out" in box.draw_standards else NO_OUT_STANDARD_SAID
        if option in ("pdf_raw", "pdf_scaled"):
            ok, why = box.pdf_ok()
            return "" if ok else why
        return ""
    if target == "xlsx" and option in (TAKEOFF, DETAIL_TAKEOFF):
        # 只读图纸的那两条：看框里**有没有**图纸、不看主文件（2026-11-09 复核 takeoff-8）——最后放进去的是一份说明（或一份认不出的
        # 文件）时，框里明明有图纸却说「还没有」「这种文件还不会读」是假话；混着别的文件说「只读图纸」
        if not box.has_cad:
            return NO_DRAWING_SAID
        if n > 1 and not box.all_cad:
            return ONLY_DRAWINGS_SAID
        return ""
    if kind == "archive":
        # 框里还摆着的压缩包都是解不开的（解得开的放进框时就换成了里面的文件，2026-11-18 `bll/archive`）
        return ARCHIVE_NOT_OPENED.format(name=name)
    if kind not in READABLE_KINDS:
        why = getattr(box.sniff, "why", "") if box.sniff is not None else ""
        return f"「{name}」{(why or '这种文件还不会读').rstrip('。')}。"
    if target == "text":
        return ""
    if target == "image":
        if kind == "drawing" or box.is_pdf:
            return ""
        return f"「{name}」是{zh}，出不了图片。"
    if target in TABLE_TARGETS:
        if target == "xlsx" and option == PDF_SAME:
            if not box.is_pdf:
                return f"「{name}」是{zh}，照原样排版只转 PDF。"
            if n > 1:
                return one_at_a_time(n)
            return ""
        if kind == "drawing":
            if target == "pdf" and n > 1 and not box.all_cad:
                return one_at_a_time(n)
            if target in ("xlsx", "pdf") or is_doc_plan(target, option):
                return ""
            from bll.formats.any_export import TABLE_FORMATS

            return f"「{name}」是 CAD 图纸，出不了 {TABLE_FORMATS.get(target, target)}。"
        return ""
    return f"还不会转成「{target}」。"


# ---------------------------------------------------------------- 「确认转换」走哪条出口

@dataclass
class Route:
    """「确认转换」这一下走哪条出口。

    `kind` 是下面这几种之一，`args` 是那条出口要的东西：
    - `text_ai`：qwen 整理文字（fmt, label）——`any_export.export_content_as(multi, notes, fmt=, layout_key="")`；
    - `text_raw`：原样纯文字（零模型）；
    - `dxf`：转 DXF 的那一种做法（how ∈ DXF_OPTIONS；编号图先过逐格核对窗）；
    - `drawing_render`：一份图纸画成 PDF / 图片（target, page_mode）；
    - `drawings_pdf`：框里几份全是图纸转 PDF，要先问分开转还是并成一份（page_mode）；
    - `pdf_images`：PDF 逐页渲成图片；
    - `takeoff`：玻璃尺寸统计（立面图）；
    - `detail_takeoff`：玻璃尺寸表（加工图，一片一张的详图，零模型；框里一份或几份图纸）；
    - `sheet_index`：图纸清单（玻璃 / 小图 / 图号对照）；
    - `pdf_same`：PDF 照原样排版成 Excel；
    - `content`：交给模型整理 / 填厂里的版式（target, option）——合同 / 订单 / 对账单 / 「其他」走填表 → 问缺漏 → 落文件；
      「外协单」照合同填、落文件之前另弹确认窗（勾哪几片外协、补外协厂家与单价）；
    - `table`：手上核对过的料单表摆表（target, option），先过逐格核对窗；
    - `say`：哪儿都不去，只说一句（`said`）。
    """

    kind: str
    args: tuple = ()
    said: str = ""


def route(box: Box, target: str, option: str) -> Route:
    """「确认转换」（闸门已经过了）走哪条出口。照电脑版 `_on_confirm` 原来的先后一条一条判。"""
    from bll.formats.any_export import is_doc_layout

    kind = box.kind
    one = box.one
    if target == "text":
        if option in TEXT_OPTIONS:
            return Route("text_ai", TEXT_OPTIONS[option])
        return Route("text_raw")
    if target == "dxf":
        if option in DXF_OPTIONS:
            return Route("dxf", (option,))
        return Route("say", said=f"「{box.name or '这份文件'}」没有可用的转 DXF 做法。")
    if kind == "drawing" and target in ("pdf", "image") and one:
        return Route("drawing_render", (target, option or "auto"))
    if kind == "drawing" and target == "pdf":
        if not box.all_cad:
            return Route("say", said=one_at_a_time(box.count))
        return Route("drawings_pdf", (option or "auto",))
    if target == "image" and one:
        return Route("pdf_images")
    if target == "xlsx" and option in (TAKEOFF, DETAIL_TAKEOFF):
        # 两条都按「框里有没有图纸」判（同 `convert_blocked`，2026-11-09 复核 takeoff-8）：框里只有一份就是那份图纸，几份就得全是图纸
        if not box.has_cad:
            return Route("say", said=NO_DRAWING_SAID)
        if not (one or box.all_cad):
            return Route("say", said=ONLY_DRAWINGS_SAID)
        return Route("takeoff" if option == TAKEOFF else "detail_takeoff")
    if target == "xlsx" and kind == "drawing" and not option and (one or box.all_cad):
        return Route("sheet_index")
    if target == "xlsx" and option == PDF_SAME:
        return Route("pdf_same")
    if is_doc_layout(option) or option in (CUSTOM_LAYOUT, *_DERIVED):
        return Route("content", (target, option))
    if target == "xlsx" and option == "detail" and one and box.is_final_sheet():
        return Route("content", (target, option))
    if box.single_table():
        return Route("table", (target, option))
    return Route("content", (target, option))


def is_doc_plan(target: str, option: str) -> bool:
    """`content` 那条里走「填 → 问缺漏 → 落文件」的那几种：厂里的整份文书（只出它模板那一种文件：合同订单对账单是 Excel、
    大合同是 Word，`any_export.doc_format`）、「其他」与「外协单」（都只出 Excel）、「报价单」（Excel 与 Word 各一个键）。"""
    from bll.formats.any_export import doc_format, is_doc_layout

    if not option:
        return False
    if option == CUSTOM_LAYOUT:
        return target == "xlsx"
    if option in _DERIVED:
        return target == _DERIVED[option]
    return is_doc_layout(option) and target == doc_format(option)


def doc_label(option: str) -> str:
    """整份文书那几种在转换队列里摆的名字：「Excel（订单）」「Word（工程玻璃定作加工合同（大合同））」。"""
    from bll.formats.any_export import doc_format, layout_title

    if option == CUSTOM_LAYOUT:
        return "Excel（其他（自己放的版式））"
    if option == OUTSOURCE:
        return f"Excel（{outsource_name()}）"
    if option in (QUOTE, QUOTE_WORD):
        return f"{'Word' if _DERIVED[option] == 'docx' else 'Excel'}（{QUOTE_NAME}）"
    if option == WL_PRICE:
        return f"Excel（{WL_PRICE_NAME}）"
    what = "Word" if doc_format(option) == "docx" else "Excel"
    return f"{what}（{layout_title(option)}）"


# ---------------------------------------------------------------- 「转换规则」小窗带哪一类

@dataclass
class RuleScope:
    """小窗摆哪一类：带规则时 `layout`（装配现场的版式）与 `drawing`（带不带图纸那一族）；
    不带规则时 `layout` 是 None、`said` 是那一句事实或原因。"""

    layout: Optional[str]
    drawing: bool = False
    said: str = ""

    @property
    def carries(self) -> bool:
        return self.layout is not None


def rules_scope(box: Box, target: str, option: str, *, busy: bool = False,
                blocked: object = None) -> RuleScope:
    """「转换规则」小窗摆哪一类。**照 `route` 的分路一条一条写**（用例拿两边交叉核对，别只改一边）。

    `busy`：上一份还在转（这时文件那一头的原因是一时的，照常列规则）；
    `blocked`：「确认转换」那道闸给的原因（字符串，或零参数函数；None = 这里现算 `convert_blocked`）。
    这一条本身转不了（比如图纸出不了 Word）就不列规则、摆那一句原因；框里空着照常分（人常先想改合同的规矩）。"""
    from bll.formats.any_export import is_doc_layout

    kind = box.kind
    one = box.one
    has_cad = box.has_cad

    def uses(layout: str, drawing: bool = has_cad) -> RuleScope:
        return RuleScope(layout, drawing)

    def none(said: str) -> RuleScope:
        return RuleScope(None, False, said)

    if box.primary and target not in ("dxf", "image") and not busy:
        if blocked is None:
            why = convert_blocked(box, target, option)
        elif callable(blocked):
            why = blocked()
        else:
            why = str(blocked)
        if why:
            return none(why)
    if target == "text":
        if option not in TEXT_OPTIONS:
            return none(RAW_TEXT_SAID)
        # 一份 Excel / CSV 交给 qwen 整理：第一步就逐格照搬、不叫模型；写了临时信息时并成几份、交给模型
        if kind in ("sheet", "csv") and one and not box.notes:
            return none(SHEET_SAID)
        return uses("")
    if target in ("dxf", "image"):
        return none(NO_MODEL_SAID)
    if kind == "drawing" and target == "pdf":
        return none(NO_MODEL_SAID)
    if target == "xlsx" and option == TAKEOFF:
        # 立面图统计从不交给模型（`route` 那一条只有 takeoff / say 两种），框里混着别的文件、上一份还在转时也不列规则
        return none(TAKEOFF_SAID)
    if target == "xlsx" and option == DETAIL_TAKEOFF:
        return none(DETAIL_TAKEOFF_SAID)
    if target == "xlsx" and kind == "drawing" and not option and (one or box.all_cad):
        return none(NO_MODEL_SAID)
    if target == "xlsx" and option == PDF_SAME:
        return none(PDF_SAME_SAID)
    if is_doc_layout(option):
        return uses(option)
    if option == WL_PRICE:
        # 只读下单日期与原片价 B，数全由程序照台账算：不带 AI 规则
        return none(WL_PRICE_SAID)
    if option in _DERIVED:
        # 外协单、报价单照加工承揽合同那一条填（同一份规则），之后的挑片、并行、补价与派生不经过模型
        return uses("contract")
    if option == CUSTOM_LAYOUT:
        # 「其他」那张空白表是什么单据由人放表后的小窗定（2026-11-13，`Box.custom_kind`）：
        # 定了就照那一种版式列规则（转换真带的那一份同 `custom_form.fill_blank_form`），没定只带「都适用」的
        return uses(box.custom_kind or "", drawing=bool(box.custom_kind) and box.has_cad)
    if target == "xlsx" and option == "detail" and one and box.is_final_sheet():
        return uses("detail")
    if box.single_table():
        return none(NO_MODEL_SAID)
    if not option and kind in ("sheet", "csv") and one and not box.notes:
        return none(SHEET_SAID)
    return uses(option)


def notes_used(route_: Route) -> bool:
    """这一条出口收不收临时信息（不收的、框里又写着人自己的字时，结果后面接一句「临时信息这一次没用上。」）。"""
    if route_.kind == "text_ai":
        return True
    return route_.kind == "content"
