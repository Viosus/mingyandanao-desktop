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
#: PDF 转 Excel 的「照原样排版」
PDF_SAME = "pdf_same"

#: 转 DXF 那几种做法（值, 名字）的先后照第二个框里摆的先后
DXF_OPTIONS = ("numbering", "underlay", "sketch", "pdf_scaled", "pdf_raw")

#: 「转换规则」小窗里不带规则的那几条转换各摆的那一句事实
NO_MODEL_SAID = "这一条转换不带规则。"
SHEET_SAID = "Excel 与 CSV 逐格照搬，不带规则。"
RAW_TEXT_SAID = "原样纯文字不带规则。"
TAKEOFF_SAID = "玻璃尺寸统计不带规则。"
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
    from bll.formats.any_export import DOC_LAYOUTS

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
        if not box.primary and target == "xlsx" and not box.notes:
            # 框里还空着：「玻璃尺寸统计」也摆出来，放进图纸之前就看得见选的是它
            out = [("", "不指定", True), (TAKEOFF, "玻璃尺寸统计（立面图）", True)]
        elif kind == "drawing" and target == "xlsx":
            out = [("", "图纸清单（玻璃 / 小图 / 图号对照）", True),
                   (TAKEOFF, "玻璃尺寸统计（立面图）", True)]
        else:
            out = [("", "不指定", True)]
            if target == "xlsx" and box.is_pdf:
                out.append((PDF_SAME, "照原样排版", True))
        for lay in box.layout_list():
            if not lay.ok:
                out.append(("", lay.title, False))       # 摆出来但点不中，别悄悄少一项
                continue
            if lay.key in DOC_LAYOUTS and target != getattr(lay, "fmt", "xlsx"):
                continue                                  # 整份文书只出得了模板那一种（合同订单对账单是 Excel、大合同是 Word）
            out.append((lay.key, lay.title, True))
        if target == "xlsx":
            out.append((CUSTOM_LAYOUT, "其他", True))
        return out
    if target == "dxf":
        out = []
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
        return "框里只有临时信息，转不了 DXF。"
    if target == "image":
        return "框里只有临时信息，出不了图片。"
    if target == "text":
        if option in TEXT_OPTIONS:
            return ""
        return "框里只有临时信息，原样纯文字只抽文件里的字。"
    if target in TABLE_TARGETS:
        return ""
    return f"还不会转成「{target}」。"


def convert_blocked(box: Box, target: str, option: str) -> str:
    """这个目标现在能不能转：能转回空串，不能转回中文原因（铁律 6）。一律按内容判，不看后缀。
    转着的时候不拦（再点一次就排进队），只有找比例那一下要等。"""
    from bll.formats.content import READABLE_KINDS

    if not box.primary:
        if box.notes:
            return notes_only_blocked(box, target, option)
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
        if option in ("pdf_raw", "pdf_scaled"):
            ok, why = box.pdf_ok()
            return "" if ok else why
        return ""
    if kind not in READABLE_KINDS:
        why = getattr(box.sniff, "why", "") if box.sniff is not None else ""
        return f"「{name}」{why or '这种文件还不会读'}。"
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
            if target in ("xlsx", "pdf"):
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
    - `sheet_index`：图纸清单（玻璃 / 小图 / 图号对照）；
    - `pdf_same`：PDF 照原样排版成 Excel；
    - `content`：交给模型整理 / 填厂里的版式（target, option）——合同 / 订单 / 对账单 / 「其他」走填表 → 问缺漏 → 落文件；
    - `table`：手上核对过的料单表摆表（target, option），先过逐格核对窗；
    - `say`：哪儿都不去，只说一句（`said`）。
    """

    kind: str
    args: tuple = ()
    said: str = ""


def route(box: Box, target: str, option: str) -> Route:
    """「确认转换」（闸门已经过了）走哪条出口。照电脑版 `_on_confirm` 原来的先后一条一条判。"""
    from bll.formats.any_export import DOC_LAYOUTS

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
    if target == "xlsx" and kind == "drawing" and option == TAKEOFF and (one or box.all_cad):
        return Route("takeoff")
    if target == "xlsx" and option == TAKEOFF and kind != "drawing":
        return Route("say", said="框里还没有图纸。")
    if target == "xlsx" and kind == "drawing" and not option and (one or box.all_cad):
        return Route("sheet_index")
    if target == "xlsx" and option == PDF_SAME:
        return Route("pdf_same")
    if option in DOC_LAYOUTS or option == CUSTOM_LAYOUT:
        return Route("content", (target, option))
    if target == "xlsx" and option == "detail" and one and box.is_final_sheet():
        return Route("content", (target, option))
    if box.single_table():
        return Route("table", (target, option))
    return Route("content", (target, option))


def is_doc_plan(target: str, option: str) -> bool:
    """`content` 那条里走「填 → 问缺漏 → 落文件」的那几种：厂里的整份文书（只出它模板那一种文件：合同订单对账单是 Excel、
    大合同是 Word，`any_export.doc_format`）与「其他」（只出 Excel）。"""
    from bll.formats.any_export import DOC_LAYOUTS, doc_format

    if not option:
        return False
    if option == CUSTOM_LAYOUT:
        return target == "xlsx"
    return option in DOC_LAYOUTS and target == doc_format(option)


def doc_label(option: str) -> str:
    """整份文书那几种在转换队列里摆的名字：「Excel（订单）」「Word（工程玻璃定作加工合同（大合同））」。"""
    from bll.formats.any_export import _LAYOUT_ZH, doc_format

    if option == CUSTOM_LAYOUT:
        return "Excel（其他（自己放的版式））"
    what = "Word" if doc_format(option) == "docx" else "Excel"
    return f"{what}（{_LAYOUT_ZH.get(option, option)}）"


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
    from bll.formats.any_export import DOC_LAYOUTS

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
    if target == "xlsx" and option == TAKEOFF and (box.count == 0
                                                   or (kind == "drawing" and (one or box.all_cad))):
        return none(TAKEOFF_SAID)
    if target == "xlsx" and kind == "drawing" and not option and (one or box.all_cad):
        return none(NO_MODEL_SAID)
    if target == "xlsx" and option == PDF_SAME:
        return none(PDF_SAME_SAID)
    if option in DOC_LAYOUTS:
        return uses(option)
    if option == CUSTOM_LAYOUT:
        return uses("", drawing=False)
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
