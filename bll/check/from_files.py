"""按「核对框」核对：把人拖进框里的文件**当场读成单据**，框与框之间逐项对。

为什么另开一条路（2026-09-11 用户拍板改核对页的使用逻辑）
--------------------------------------------------------
原话：「去掉跑核对按键，把文件拖进核对框1、核对框2进行自动核对……这部分最好少用
AI 辅助，能用模块用模块」。

在此之前核对只有一条路：`bll/check/from_db.py` —— 先把文件导进库、归到某一单，
再拿这一单库里的单据跑规则。可现场最常见的动作是「手上这两份单子对一对」：
客户发来的料单 × 厂里打出来的任务单、旧版合同 × 新版合同、料单 × 图纸。
为这个动作先建单、再导入、再归属，既慢又会往库里留下一堆临时单
（CLAUDE.md 记的 340 张空壳单就是这么来的）。

所以这条路的三条硬口径：

1. **一律不落库、不归档、不上云**。`read_box` 只读文件，单据一个字节都不写（唯一写的是认过的客户表头，见下面第 2 条）；
   框里的比对结果是即时的，看完就没了。要留档仍走资源页「导入资料」/ 核对页右上角
   「···」里的「导入文件到这一单」（`bll.sources.importer.import_paths`）——两件事分开，别混。
2. **这一层对电子文字零 AI**（客户 Excel 的表头除外，见下）。认格式、选解析器、读图纸文字全是确定性模块（`parsers/registry`、
   `parsers/xls_*`、`parsers/pdf_*`、`bll/drawings.open_any_drawing`）。
   **「零 AI」说的是模块这一层，不是核对页**（2026-09-27 用户：「所有核对功能只要能有 ai 参与
   就默认用 ai 而非模块，模块只是辅助 ai」）：文件拖进框，核对页先问模型可不可用
   （`activity/check_activity.py` 挑工作线程），可用就走 `bll/check/ai_review`——AI 先认单据、
   认列、比文字的意思，再回到本模块的 `run_box_check` 算数；不可用才是纯模块那一趟。
   本模块与 `cross_box.py` 自己一行模型代码都没有，源码扫描测试钉着。
   **客户 Excel 的表头**（2026-12-15 用户「宽和高的这些表头……模型一定是读的明白语义的，就不用管词语对应了」）：
   料单、合同逐片经 `bll/formats/column_map`（与导入、整理同一份）——表头照记下的读、没记过的问一次模型认列，哪一行是什么
   也问模型（2026-12-15 第三笔），数由程序照列取；认过的表头记进公司库 `form_drafts`（`colmap:` 一种表头一行，不是单据、
   不挂单），同一种只问一次。
   没问成模型又没记过的那份退到通用表格比、`BoxFile.retry` 标着（读取备忘不记，下一次重读）。
   **另一个例外是扫描件与图片**（2026-09-23 用户：「核对功能不应该受到文件本身的 tag 的
   影响……不能因为给的是 pdf 或者 png 文件就不读其中文字了，而是什么格式都要读内容，
   至于是图还是文字，都要读」）：它们没有电子文字，`_read_visual` 先让视觉模型把图上的字
   逐字抄下来（与格式页「提取文字」同一条路 `bll/formats/ai_convert.extract_text`），
   抄出来的字像逐片明细时再按料单识别一遍读成料单行；**两步的产物都是模型认的**，
   `BoxFile.by_model` 标着。2026-08-27「视觉识别不可用于自动抽取业务
   数据」的口径没有推翻：这里不入库、不落档，只是把它们摆进核对里让规则去比。
   开关与阈值在 `config/check_rules.yaml` 的 `visual` 段（代码层同样缺省）。
3. **判据一份**。判一份 xls 是合同还是料单用的是导入链路那同一个 `_sniff_xls`
   （看内容不看文件名）；PDF 分合同/任务单用的是 `pdf_contract.is_contract_pdf`。
   两处判据分家，就会出现「导进去认成合同、拖进框认成料单」这种鬼事。

规则怎么跑（见 `run_box_check`）：所有框的单据并成一个 `CheckContext` 照跑现有
十一条规则（面积公式、合同对料单、图号闭环……一条都不重写），**再**加上
`bll/check/cross_box.py` 的跨框比对——那才是「框 1 对框 2」这个动作本身要的东西。

2026-10-11 铁律 12：视觉模型抄出来的那份文件说明只标「需人工核对」（数据状态），不再写「每个字都要人对着原件核」。
2026-10-15 用户：界面上不说 AI 怎么干的活、不留提醒（铁律 12 延伸）——框里那一行只说读出了什么
（「扫描件：1069 字」「料单 N 行」），「视觉模型逐字抄出」「需人工核对」「这些数都是模型认的」、
框的小结里「内容由视觉模型抄录、需人工核对」、Excel 料单那一行解析器事实前面的「注意：」标签都删了。

2026-11-04 用户：「关于核对功能，有很多读文件和图方面的问题，可以系统性的借鉴整理功能里面的读取方法」。
读一份文件改走整理页与收件箱那一套（`bll/check/box_content.py` 文件头逐条列了原先差在哪儿）：
Word 的表照样读（认得出逐片的读成料单行、认不出的当普通表格）；扫描件与照片抄之前先摆正、抄出来的表由程序认
（每一页都算，认不出表头、字又像料单的才再问一次模型）；文字版 PDF 读之前先摆正（零模型），不是合同 / 任务单的
按版面划表、夹着的扫描页抄成字接上；图纸一次读全（`open_any_drawing(full=True)`），图上读出的玻璃参与跨框逐片比对；
每份文件给 AI 核对看的正文与表挂在 `BoxFile.text` / `BoxFile.grids` 上。摆正写的副本落 `<data_root>/cache/rotated/`
（同收件箱，原件一个字节不动）——第 1 条「一个字节都不写」说的是库、归档与云，缓存不在其中。
"""

from __future__ import annotations

import copy
import os
import re
import sys
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

from bll import readout
from bll.formats.sniff import sniff
from bll.parsers.registry import legacy_kind
from bll.sources.scanner import classify_doc_kind
from schemas.order import Contract, MaterialList, TaskSheet


@dataclass
class BoxFile:
    """框里的一份文件：读出了什么，或者**为什么没读出来**。"""

    path: str
    name: str = ""
    fmt: str = ""
    #: contract / material_list / task_sheet / drawing / text / ""（没读出来）
    doc_kind: str = ""
    #: 有没有读出可核对的内容。False 的照样列在界面上，配 note 说清原因（铁律 3）
    read: bool = False
    note: str = ""
    #: 内容是**模型认的**（扫描件 / 图片让视觉模型抄的），不是文件里的电子文字——恒需人工核对
    by_model: bool = False
    #: 给 AI 核对看的正文（2026-11-04 起每份读得出的文件都有：整理页读出来的那一份——Word 的段落与表、
    #: PDF 的文字层与按版面划出来的表、图纸上整理好的玻璃清单；扫描件 / 图片是视觉模型抄出来的全文）。
    #: 空着的那几种（Excel、CSV）AI 核对照旧自己按格子读
    text: str = ""
    #: 这份文件里读出来的几张表 [(表名, 格子)]（Word 的表、PDF 上划出来的表、扫描件抄出来的「|」表），
    #: 给 AI 核对看、AI 认成逐片明细时按它整张读
    grids: list = field(default_factory=list)
    #: 这一次有一步没做成、原因下一次可能就没了（视觉模型这次用不上、图上的尺寸这次没认成）：不记进读取备忘
    retry: bool = False

    def __post_init__(self) -> None:
        if not self.name:
            self.name = Path(self.path).name


@dataclass
class TextDoc:
    """一份**整个文件就是文字**的东西：txt / json / md / log / html / 聊天记录导出……

    2026-09-23 用户：「所有的文件类型（不管是图纸、聊天记录还是一个 json 文件等等等等）
    都要能核对」。在此之前这类文件**读是读了**（`_read_text` 把行摊进 `box.texts`），
    但 `texts` 只喂给图号比对——两份聊天记录放进两个框，跑完一条发现都没有，
    而 `_read_text` 的说明里还写着「参与图号与文字比对」，**那个「文字比对」当时并不存在**。

    **为什么另起一个字段、不直接拿 `box.texts` 比**：`texts` 里还混着从合同 / Word /
    料单表尾抽出来的**说明文字**（加工要求、备注），而 2026-09-16 用户拍板那些
    **只列不判**——「精磨四边」对「磨边」逐字比会刷屏误报，要判得先攒词典（铁律 1）。
    整份文本文件不一样：它没有上下文歧义，人放两份进来就是要看哪几行不一样。
    所以**逐行比只比这里的**，`texts` 那一半的口径一个字没动。

    `structured=True` = 这份已经另外摊成表按字段比过了（JSON），逐行比对跳过它，
    免得同一份文件报两遍。
    """

    name: str = ""
    path: str = ""
    text: str = ""
    structured: bool = False


@dataclass
class Box:
    """一个核对框读完之后的样子。"""

    label: str = ""
    files: list[BoxFile] = field(default_factory=list)
    contracts: list[Contract] = field(default_factory=list)
    material_lists: list[MaterialList] = field(default_factory=list)
    task_sheets: list[TaskSheet] = field(default_factory=list)
    #: `bll.drawings.AnyDrawing`（DWG/DXF/PDF/图片都认；读不出的也留着，如实说）
    drawings: list = field(default_factory=list)
    #: 读出来的零散文字（文字版 PDF、Word）：只参与图号比对，不当明细用
    texts: list[str] = field(default_factory=list)
    #: **认不出是什么单据时**读成的通用表格（`bll/check/table_read.GenericTable`）。
    #: 2026-09-14 用户「核对功能并不是和玻璃行业强绑定的」——业务读取器认不出的表
    #: 不再是死胡同，退到「按某一列对齐、逐列比」那条路（`bll/check/generic_diff`）。
    tables: list = field(default_factory=list)
    #: 整份就是文字的那些文件（txt / json / md / log / 聊天记录…），逐行比（见 TextDoc）
    documents: list[TextDoc] = field(default_factory=list)
    #: 同一批玻璃的另一种写法被合掉了几份（带价料单 vs 提料分单，见 read_box）
    dropped_views: int = 0

    def drawings_as_read(self) -> list:
        """按图纸读的那几份（2026-11-05）：扫描件、照片抄成字之后，`drawings` 里留着的那份只是预览，不再当一张「读不出文字的图纸」
        交给规则——原先真跑时核对报告「没核」那一行写「图纸「X.pdf」读不出文字内容（这份 PDF 是扫描件）」，而它的字明明抄出来了。
        没抄成的那几份照旧交（框里说没读出、规则那边也说读不出，两边一致）。"""
        other = {_norm_path(f.path) for f in self.files if f.doc_kind != "drawing"}
        return [d for d in self.drawings if _norm_path(getattr(d, "path", "")) not in other]

    def has_content(self) -> bool:
        """这个框里有没有读出任何可比对的东西。"""
        return bool(self.contracts or self.material_lists or self.task_sheets
                    or self.texts or self.tables or self.documents
                    or any(getattr(d, "readable", False) or getattr(d, "features", None)
                           for d in self.drawings))

    def summary_text(self) -> str:
        """一句中文人话：这个框里现在装着什么。"""
        if not self.files:
            return "空的"
        bits: list[str] = []
        if self.contracts:
            bits.append(f"合同 {len(self.contracts)} 份")
        if self.material_lists:
            n = sum(len(s.lines) for ml in self.material_lists for s in ml.sheets)
            bits.append(f"料单 {len(self.material_lists)} 份（{n} 行）")
        if self.task_sheets:
            n = sum(len(t.lines) for t in self.task_sheets)
            bits.append(f"任务单 {len(self.task_sheets)} 张（{n} 行）")
        # 「图纸」只数**按图纸读的**那几份（2026-11-04）：读文字层找图号时，说明书、报价单这类文字版 PDF 也挂一份在
        # `drawings` 上，扫描件与照片也留着一份预览——原先它们都被数成「图纸 N 张（其中 N 张读不出文字）」，
        # 而那份扫描件的字明明抄出来了
        as_drawing = {_norm_path(f.path) for f in self.files
                      if f.doc_kind == "drawing" and f.fmt not in ("pdf_scan", "image")}
        drawings = [d for d in self.drawings if _norm_path(getattr(d, "path", "")) in as_drawing]
        #: 已经数成「其中 N 张读不出文字」的那几张（下面「另有 N 份没读出内容」不再数它们，2026-11-09 复核 checkui-9：
        #: 只放了两份，原先写「图纸 2 张（其中 1 张读不出文字）；另有 1 份没读出内容」，读着像有第三份）
        counted_unread = {_norm_path(getattr(d, "path", "")) for d in drawings
                          if not (getattr(d, "readable", False) or getattr(d, "features", None))}
        # 判成文字版的 PDF（员工尺寸表打印成的那种，没认出合同、任务单、逐片明细）不叫「图纸」，照它是什么说
        # （2026-11-09 第二轮：同 `cross_box._kind_noun`，那条提醒里也这么叫）
        text_pdfs = {_norm_path(f.path) for f in self.files if f.doc_kind == "drawing" and f.fmt == "pdf_text"}
        for noun, measure, group in (
                ("图纸", "张", [d for d in drawings if _norm_path(getattr(d, "path", "")) not in text_pdfs]),
                ("PDF", "份", [d for d in drawings if _norm_path(getattr(d, "path", "")) in text_pdfs])):
            if not group:
                continue
            ok = sum(1 for d in group if getattr(d, "readable", False) or getattr(d, "features", None))
            bits.append(f"{noun} {len(group)} {measure}"
                        + (f"（其中 {len(group) - ok} {measure}读不出文字）" if ok < len(group) else ""))
        # JSON 摊出来的那张「字段 | 值」表不算「普通表格」——它在下面按 JSON 报，
        # 两处都数就成了「普通表格 1 张 + JSON 文件 1 份」，一份文件被说成两份。
        plain_tables = [t for t in self.tables
                        if getattr(t, "sheet_name", "") != JSON_SHEET]
        if plain_tables:
            n = sum(len(t.rows) for t in plain_tables)
            bits.append(f"普通表格 {len(plain_tables)} 张（{n} 行）")
        if self.documents:
            # **这一句是 2026-09-23 补的**：在此之前放两份 txt 进来，这里一个字都不写，
            # 于是核对报告的「比的是」那一行写着「1 份文件，都没读出可核对的内容」
            # ——而同一跑里逐行对账正报着差异，两句话自相矛盾。
            flat = [d for d in self.documents if not d.structured]
            structured = [d for d in self.documents if d.structured]
            if flat:
                n = sum(len(d.text.splitlines()) for d in flat)
                bits.append(f"文本文件 {len(flat)} 份（{n} 行）")
            if structured:
                fields = sum(len(t.rows) for t in self.tables
                             if getattr(t, "sheet_name", "") == JSON_SHEET)
                bits.append(f"JSON 文件 {len(structured)} 份（{fields} 个字段）")
        # 只读出了文字的那几份（Word、抄成字的扫描件与照片……）：原先一个字都不写，于是放一份 Word 进来，
        # 那一行写着「读出 465 字文字」、框的小结却说「1 份文件都没读出可核对的内容」（2026-11-04）
        docs = {_norm_path(d.path) for d in self.documents}
        wordy = [f for f in self.files if f.read and f.doc_kind == "text" and _norm_path(f.path) not in docs]
        if wordy:
            bits.append(f"文字稿 {len(wordy)} 份")
        unread = sum(1 for f in self.files if not f.read and _norm_path(f.path) not in counted_unread)
        if not bits:
            return f"{len(self.files)} 份文件都没读出可核对的内容"
        said = "、".join(bits)
        # 2026-10-15：原先这里接「（其中 N 份是扫描件或图片，内容由视觉模型抄录、需人工核对）」，
        # 界面上不说 AI 怎么干的活（铁律 12 延伸），删了；`BoxFile.by_model` 那面旗照留
        if self.dropped_views:
            said += (f"（其中 {self.dropped_views} 份是同一批玻璃的另一种写法，"
                     "只算一份）")
        if unread:
            said += f"；另有 {unread} 份没读出内容"
        return said


# ---------------------------------------------------------------- 拖进来的是什么

def folder_note(name: str, n: int, truncated: str = "") -> str:
    """整个文件夹放进框时那一句（网页版「整个文件夹都放进来…」同一句）。"""
    return f"文件夹「{name}」里收进 {int(n)} 份单据" + (f"（{truncated.strip()}）" if truncated else "")


def expand_paths(paths, *, names: dict | None = None) -> tuple[list[str], str]:
    """把拖进框里的东西摊平成文件清单。返回 (文件路径, 一句中文说明)。

    拖文件夹进来是常事（「订单云文件夹」整个拖过来）。文件夹按客户资料源那套口径扫
    （`bll.sources.scanner.scan_folder`：跳过临时文件、认不出格式的不收），
    **扫到的上限与跳过词表都在 config/sources.yaml**，不在这里写死（铁律 4）。

    压缩包（2026-11-18，直接放进来的、文件夹里扫到的都算）换成里面的文件（`bll.archive.expand_paths`：
    解到缓存，包里套的接着解）；解不开的照原样留在清单里、原因进那一句。整理页、核对框、报价框、眼睛小窗的框
    都走这里，下游看到的就是一份份普通文件。`names`：路径 → 原名（云端取回的压缩包本机叫哈希名，说的时候用原名）。
    """
    out: list[str] = []
    notes: list[str] = []
    for raw in paths or []:
        p = Path(str(raw))
        if p.is_dir():
            from bll.sources.scanner import scan_folder

            result = scan_folder(p)
            found = [item.path for item in result.items]
            out.extend(found)
            notes.append(folder_note(p.name, len(found), result.truncated))
        else:
            out.append(str(p))
    from bll import archive

    exp = archive.expand_paths(out, names=names)
    if exp.any_archive:
        out = exp.files
        notes.append(exp.said.rstrip("。"))
    return out, "；".join(n for n in notes if n)


# ---------------------------------------------------------------- 读一个框

# ---- 逐份文件的读取备忘（2026-10-04 卡顿排查）
#
# 核对框里任何一个框一变（放进 / 拿掉一份），核对页就把**所有框里的所有文件**从头再读一遍：
# 框 1 躺着一张 122MB 的编号图，往框 2 每放一份文件就再付一次 15 秒、+1GB。
# 现在按「路径 + 大小 + 改动时间（纳秒）」记住每份文件读出来的那几样东西，文件没动就直接用；
# 文件在原地被改过（大小或改动时间变了）就重读。只记读出来的单据对象，不记 ezdxf / pdfplumber 的文档。
# 存进去与取出来**各深拷贝一次**：框里的东西之后会被改（AI 核对会改 BoxFile 的说明与类型），
# 改的必须是这一趟自己那一份，不能改到备忘里那份。
# 不记的：读崩了的、要模型的那几份没读出来的（模型这次不可用，下次可能就可用了）、
# DWG 没转成的（通道这次不通，配好了就该重读）。

_MEMO_MAX = 24
_MEMO: "OrderedDict[tuple, dict]" = OrderedDict()
_MEMO_LOCK = threading.Lock()
_PARTS = ("files", "contracts", "material_lists", "task_sheets", "drawings", "texts",
          "tables", "documents")


def clear_read_memo() -> None:
    """把读取备忘清空（核对页清空所有框时调）。两框图纸逐处比对记下的那几对一并清掉。"""
    with _MEMO_LOCK:
        _MEMO.clear()
    from bll.check import picture_diff

    picture_diff.clear_memo()


def _memo_key(path: Path, sig: tuple = ()):
    """「路径 + 大小 + 改动时间」再加上影响读法的那几项配置（`sig`，见 `_memo_config_sig`）：
    改了自动读取的上限或视觉抄录的开关，没动过的文件也要按新配置重读（复核 2026-10-04）。"""
    try:
        st = path.stat()
    except OSError:
        return None
    return (os.path.normcase(os.path.abspath(str(path))), int(st.st_size), int(st.st_mtime_ns),
            tuple(sig))


def _memo_config_sig() -> tuple:
    """影响「一份文件读出什么」的配置：自动读取上限 + visual 段。读不出就给空（不影响读）。"""
    try:
        from bll.config import load_check_rules
        from bll.drawings import auto_read_limits

        cfg = load_check_rules() or {}
        lim = auto_read_limits(cfg)
        vis = visual_params(cfg)
        return (lim.get("max_dxf_mb"), lim.get("max_pdf_pages"),
                vis.get("enabled"), vis.get("material_table"), vis.get("min_piece_lines"),
                vis.get("auto_orient"))
    except Exception:  # noqa: BLE001 - 配置坏了照样读，只是备忘不区分配置
        return ()


def _memo_get(key) -> dict | None:
    if key is None:
        return None
    with _MEMO_LOCK:
        parts = _MEMO.get(key)
        if parts is None:
            return None
        _MEMO.move_to_end(key)
    return copy.deepcopy(parts)


def _memo_put(key, parts: dict) -> None:
    if key is None:
        return
    for bf in parts.get("files") or []:
        if (not bf.read and bf.fmt in ("pdf_scan", "image", "dwg")) or bf.retry:
            return                       # 这次没成的原因可能下次就没了（模型 / CAD 通道），不记
    frozen = copy.deepcopy(parts)
    with _MEMO_LOCK:
        _MEMO[key] = frozen
        _MEMO.move_to_end(key)
        while len(_MEMO) > _MEMO_MAX:
            _MEMO.popitem(last=False)


def _read_one(box: Box, path: Path, sig: tuple = ()) -> bool:
    """读一份文件挂进框里；文件没动过就用上次读出来的（见上面「读取备忘」）。

    返回这一次是不是真解析了（False = 用的备忘）——收垃圾只为真解析过的大图纸收。
    """
    from bll.formats.sheet_pick import picked

    # 勾了哪几张表也算进备忘的键（2026-10-21）：同一份文件换一种勾法要重读
    key = _memo_key(path, tuple(sig) + (picked(path) or (),))
    cached = _memo_get(key)
    if cached is not None:
        for name in _PARTS:
            getattr(box, name).extend(cached.get(name) or [])
        return False
    part = Box(label=box.label)
    read_into(part, path)
    parts = {name: list(getattr(part, name)) for name in _PARTS}
    for name in _PARTS:
        getattr(box, name).extend(parts[name])
    try:
        _memo_put(key, parts)
    except Exception as exc:  # noqa: BLE001 - 记不住只是下次再读一遍，不影响这一次
        import sys

        print(f"[check.box] 记读取备忘失败 {path}: {exc!r}", file=sys.stderr, flush=True)
    return True


#: 这一趟解析过的 DXF 加起来超过这么多 MB，读完就在工作线程里收一次垃圾（见 read_box）
_GC_AFTER_DXF_MB = 20.0


def read_box(paths, *, label: str = "", should_stop=None, sheets: dict | None = None, on_file=None) -> Box:
    """把一批路径读成一个框。**只读不写**，任何一份文件读崩都不拖垮整框。

    `sheets`：{路径: [表名]}，框里每份 Excel 只读勾上的那几张（2026-10-21，`bll/formats/sheet_pick`）；
    读取备忘按勾的那几张分开记（同一份文件换一种勾法要重读）。
    `should_stop`：按下之后没读的文件不再读（各登一句「已停下」），正在转的 DWG 当场杀掉转换器。
    `on_file(文件名)`：开始读下一份之前调一次（核对进度那一句「读第 i / n 份」，`bll/check/progress`）。
    不给就问**当前 QThread** 有没有被请停（核对页的工作线程、关窗时 `stop_child_threads` 都是
    `requestInterruption()`）——复核 2026-10-04：核对框里的 DWG 转换原先停不下来，关窗要干等几分钟。
    """
    stop = should_stop if should_stop is not None else _qthread_interruption()
    box = Box(label=label)
    # 压缩包换成里面的文件（2026-11-18）：框里放进来时已经拆过（`expand_paths`），明言AI 的 check_files 与网页版交进来的
    # 是库里的文件、在这里拆；解不开的那一个照样列在框里，原因就是那一句
    from bll import archive

    # 框里放进来时套得太深、没再解的那一个（它本身就在压缩包缓存里）照原样读成一行「没再解」（2026-11-24）
    exp = archive.expand_paths(list(paths or []), keep_members=True)
    if exp.any_archive:
        paths = exp.files
    seen: set[str] = set()
    parsed: set[str] = set()             # 这一趟真解析过的（不含从备忘取的）
    sig = _memo_config_sig()             # 一个框读一次配置，不逐份读
    prev = getattr(_STOP_TLS, "fn", None)
    _STOP_TLS.fn = stop
    from bll.formats import sheet_pick

    try:
        with sheet_pick.only(sheets):           # 框里每份 Excel 只读勾上的那几张（2026-10-21）
            for raw in paths or []:
                path = Path(str(raw))
                key = str(path).lower()
                if key in seen:
                    continue                 # 同一份文件拖两次只算一次
                seen.add(key)
                if stop is not None and _asked_to_stop(stop):
                    box.files.append(BoxFile(path=str(path), note="已停下，这一次没有读。"))
                    continue
                if str(raw) in exp.failed:
                    box.files.append(BoxFile(path=str(path), fmt="archive", note=exp.failed[str(raw)]))
                    continue
                if on_file is not None:
                    on_file(path.name)
                _read_guarded(box, path, parsed, sig)
    finally:
        _STOP_TLS.fn = prev

    # 同一个框里同时有「带价料单」和「提料分单」是常事——分单就是带价版删掉单价列
    # 做出来的，**同一批玻璃两种写法**。两份一起算，这一框的片数与面积直接翻倍。
    # 判据与去重口径与 `from_db.dedupe_material_views` 同一份（按逐行「编号 + 宽 + 高 +
    # 数量」的集合判——不同楼栋的几份料单、编号相同但尺寸不同的两批玻璃都不会被误删）。
    from bll.check.from_db import dedupe_material_views

    box.material_lists, box.dropped_views = dedupe_material_views(box.material_lists)
    _collect_after_big_drawings(box, parsed)
    return box


#: read_box 这一趟的「停止」（只管当前线程；_read_drawing 取它交给转换器）
_STOP_TLS = threading.local()


def _file_name(path) -> str:
    """路径只取文件名（给人看）；空路径回空串。"""
    text = str(path or "").replace("\\", "/").strip()
    return Path(text).name if text else ""


def _asked_to_stop(stop) -> bool:
    try:
        return bool(stop())
    except Exception:  # noqa: BLE001 - 问不出就当没停
        return False


def _qthread_interruption():
    """当前线程是 QThread 就返回「它被请停了没有」；不在 Qt 里（没导入过 Qt）返回 None。

    只看 sys.modules 里**已经**导入的 QtCore，bll 不为这个去导入 Qt（命令行、测试里不带 Qt 照常跑）。
    界面线程上问到的是主线程，永远不会被请停，等于没设。
    """
    import sys

    qtcore = sys.modules.get("PySide6.QtCore")
    if qtcore is None:
        return None
    try:
        thread = qtcore.QThread.currentThread()
    except Exception:  # noqa: BLE001
        return None
    if thread is None:
        return None
    return lambda: bool(thread.isInterruptionRequested())


def _read_guarded(box: Box, path: Path, parsed: set, sig: tuple = ()) -> None:
    try:
        if _read_one(box, path, sig):
            parsed.add(_norm_path(path))
    except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
        import sys

        print(f"[check.box] 读 {path} 出错: {exc!r}", file=sys.stderr, flush=True)
        box.files.append(BoxFile(
            path=str(path), fmt="", doc_kind="",
            # 2026-09-28 铁律 12：只说出错与可能的原因，「请确认…」删
            note="读这份文件时出错了（可能被别的程序占着，或者文件已损坏）。"))


def _norm_path(path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def _collect_after_big_drawings(box: Box, parsed: set | None = None) -> None:
    """解析过大图纸就在**这条工作线程上**收一次垃圾（2026-10-04 实测）。

    ezdxf 的文档是一张互相引用的大图，读完之后 0.6～0.9GB 要等循环垃圾回收才还给系统，
    而那一次全量回收要 1.5 秒；落在界面线程上就是一次卡顿（Python 3.8 的 Win7 版上更明显）。
    在这里收掉，内存早还。没读大图就不收（收一次也要时间）。
    """
    total = 0.0
    for d in box.drawings:
        if getattr(d, "fmt", "") not in ("dxf", "dwg") or not getattr(d, "readable", False):
            continue
        if parsed is not None and _norm_path(d.path) not in parsed:
            continue                     # 从备忘取的：这一趟没解析，没有垃圾可收（复核 2026-10-04）
        try:
            mb = Path(str(d.path)).stat().st_size / (1024 * 1024)
        except OSError:
            continue
        # DWG 是压缩过的：转成 DXF 一般大 6～7 倍（实测 5.9～7.0），解析的是那份 DXF
        total += mb * 6 if getattr(d, "fmt", "") == "dwg" else mb
    if total >= _GC_AFTER_DXF_MB:
        import gc

        gc.collect()


def read_into(box: Box, path: Path) -> None:
    """读一份文件并挂进框里。认不出、读不出的照样登在 `box.files` 上并说清原因。

    **判档只看内容，后缀一个字都不看**（2026-09-17 拍板，与格式页同一套判据）。
    在此之前这里走 `registry.detect_format` 再用 `path.suffix` 给 `.dxf` / `.csv` 兜底，
    两处都要命：
    - 后缀那半截——核对框菜单第一条就是「从这一单的文件里选（含云端）」，而**云端取回的
      文件按 oss_key 命名、天然可能没有原后缀**（插件写的那批是 UUID），于是一份 DXF 图纸
      或 CSV 会掉进「认不出」，界面说一句读不出，人以为是文件坏了；
    - `detect_format` 那半截——它判 PDF 用 pdfplumber 抽文字，CLAUDE.md 记的真实矢量图纸上
      **89 秒**（`sniff` 转交 pdfium 的 `classify_pdf`，实测 0.01~0.06 秒），而且它对 OLE2/ZIP
      两种容器仍然看后缀分 xls/doc、xlsx/docx。
    格式页 2026-09-16 已经这么改过一轮，核对框是同一个病的第二处（同 `is_scale_pair`
    那对：判据只该有一份）。
    """
    if not path.is_file():
        box.files.append(BoxFile(path=str(path), note="找不到这个文件（是不是被移走了）。"))
        return

    got = sniff(path)
    # 下面这几个 `fmt` 字串是**给人看的与给读表那一侧用的**，沿用老名字
    # （`readout.skip_reason` 与 BoxFile.fmt 都按这套词写着，别改词）。
    # sniff 的档 → 老名字只换一处：`registry.legacy_kind`（2026-10-04 W09，这里原先自己抄了一份：
    # sheet 看容器魔数分 xls / xlsx、CAD 图纸看 DWG 魔数分 dwg / dxf，后缀叫 .xls 的网页才算 xls_html）
    kind = legacy_kind(got, path)
    if kind == "csv":
        _read_generic_table(box, path, "csv")
    elif kind in ("xls", "xlsx"):
        # 老 xls 与 xlsx 的读法不同
        _read_sheet(box, path, kind)
    elif kind == "pdf_text":
        _read_pdf_text(box, path, "pdf_text", got)
    elif kind == "pdf_vector":
        # 矢量图纸 PDF 也走读图那条路（`open_any_drawing` 读得出图上文字与图号），
        # 别再丢给任务单解析器——那正是 CLAUDE.md 记的「存成 0 行明细的空壳任务单」。
        # 读法是 pdfium 抽文字层（2026-10-04：原先交给 pdfplumber 逐页抽，59 页 46 秒、+2GB）。
        _read_drawing(box, path, "pdf_vector")
    elif kind in ("dwg", "dxf"):
        # DWG 与 DXF 分开交：原先一律当 DXF 交，DWG 一份都读不出来（读 DXF 那一侧当场拒）。
        # DWG 现在照常转成 DXF 再读，转出来的超过自动读取的上限就不解析（见 _read_drawing）。
        _read_drawing(box, path, kind)
    elif kind in ("docx", "doc", "pptx"):
        # PowerPoint 2026-12-02 起也读得了（逐页文字与表，`bll/parsers/pptx_io`），走同一条路。
        # 老版 .doc 2026-10-25 起也读得了（bll/parsers/doc_io），与 docx 同一条路：全文进文字比对，
        # 2026-11-04 起里面的表也读（整理页那一份读法，`box_content`）
        _read_docx(box, path, kind, got)
    elif kind == "rtf":
        _read_text(box, path, text=_rtf_text(path), fmt="rtf")
    elif kind in ("xls_html", "xml_sheet"):
        # 网页表格改名的假 xls / Excel 2003 XML 表格：本来就是表，按通用表格读（2026-10-25）
        _read_generic_table(box, path, "html" if kind == "xls_html" else "xmlss", shown=kind,
                            prefix="这份文件内容其实是网页表格，" if kind == "xls_html" else "")
    elif kind in ("pdf_scan", "pdf_scan_marked", "image"):
        # 扫描件与照片：先让视觉模型把字抄下来再比（2026-09-23，见文件头第 2 条）
        _read_visual(box, path, "image" if kind == "image" else "pdf_scan")
    elif kind == "text":
        # 纯文本（含改了名的 txt）：当文字读，参与图号与文字比对
        _read_text(box, path)
    else:
        # unknown（含说得出原因的那几种：加了密的 Office 文件、.xlsb、PowerPoint）：读不了就如实说。
        # `skip_reason` 认得 unknown 这个词，别的照「这种格式还不能解析」说；
        # **判出来是什么就说是什么**（`got.zh` 是中文档名），不许把「认得出但读不了」
        # 说成「认不出这是什么格式」。
        if kind in ("xls_html", "unknown"):
            why = readout.skip_reason(kind, registered=False)
            if kind == "unknown" and got.why:
                why = f"{why}（{got.why}）"
        else:
            why = f"这是{got.zh}，还不能在核对里解析，这一次没有读它的内容。"
        box.files.append(BoxFile(path=str(path), fmt=kind, note=why))


#: `config/check_rules.yaml` 的 `visual` 段读不到时的缺省（升级机器上那份 YAML 是装机那天
#: 铺的，新增的段一行都读不到——放行前审那条教训）。
#: `auto_orient`（2026-11-04）：抄字之前先把扫描件 / 照片摆正（同收件箱 `ai.auto_orient`，`bll/formats/auto_orient`）——
#: 有文字层的页按字的方向判（零模型），扫描页、照片四个方向各一张问视觉模型（一份最多问 5 页）。
_VISUAL_DEFAULTS: dict = {"enabled": True, "material_table": True, "min_piece_lines": 3, "auto_orient": True}

#: 一行里「数字 × 数字」这样的尺寸（宽高都是三四位毫米数，中间是 × x * | 或空白）
_SIZE_PAIR_RE = re.compile(r"(?<!\d)\d{3,4}(?:\.\d+)?\s*(?:[×xX*|]|\s)\s*\d{3,4}(?:\.\d+)?(?!\d)")


def visual_params(cfg: dict | None = None) -> dict:
    """`visual` 段逐项覆盖缺省；不传 cfg 就现读 check_rules.yaml（铁律 4）。"""
    if cfg is None:
        try:
            from bll.config import load_check_rules

            cfg = load_check_rules() or {}
        except Exception:  # noqa: BLE001 - 配置坏了按缺省走，别让核对整个跑不起来
            cfg = {}
    section = (cfg or {}).get("visual") or {}
    out = dict(_VISUAL_DEFAULTS)
    for key in _VISUAL_DEFAULTS:
        if isinstance(section, dict) and section.get(key) is not None:
            out[key] = section[key]
    out["enabled"] = bool(out["enabled"])
    out["material_table"] = bool(out["material_table"])
    out["auto_orient"] = bool(out["auto_orient"])
    try:
        out["min_piece_lines"] = max(1, int(out["min_piece_lines"]))
    except (TypeError, ValueError):
        out["min_piece_lines"] = _VISUAL_DEFAULTS["min_piece_lines"]
    return out


def looks_like_piece_list(text: str, min_lines: int = 3) -> bool:
    """抄出来的字像不像逐片明细：至少 `min_lines` 行里各有一对「数字 × 数字」的尺寸。
    像才叫第二次模型按料单识别（一次几十秒），合同 / 说明 / 照片上的几行字不叫。"""
    n = sum(1 for line in (text or "").splitlines() if _SIZE_PAIR_RE.search(line))
    return n >= max(1, int(min_lines))


def _transcribe(path: Path) -> tuple[str, str, str]:
    """让视觉模型把这份扫描件 / 图片上的字逐字抄下来。返回 (全文, 用的什么法子, 没成的原因)。

    走的是格式页「提取文字」那条路（`content.read_content` → `ai_convert.extract_text`）：
    整份扫描 PDF 直发文字模型自己 OCR、图片交给视觉模型，判据与上限都在那边，这里不另写一份。
    **用例靠打桩这个函数**，别把它内联进 `_read_visual`。

    抄之前先摆正（2026-11-04，同收件箱 `inbox/ai_read._source`，`visual.auto_orient` 开着时）：横着、倒着的扫描页与照片
    原先照原样交出去，表一歪、行就对不齐。PDF 写一份转正的副本去读（`auto_orient.upright_pdf`，原件一个字节不动）；
    照片照 EXIF 摆正之后再问一次视觉模型（`upright_image`）。按了停止就不抄。
    """
    from bll.formats import auto_orient
    from bll.formats.ai_convert import extract_text
    from bll.formats.content import read_content

    stop = getattr(_STOP_TLS, "fn", None)
    orient = bool(visual_params().get("auto_orient", True))
    src = path
    if orient and str(sniff(path).kind or "").startswith("pdf"):
        fixed = auto_orient.upright_pdf(path, vision=True, should_stop=stop)
        if fixed.stopped:
            return "", "", "已停下，这一次没有读。"
        src = Path(str(fixed.path))
    content = read_content(src)
    if not content.ok:
        return "", "", content.note or "这份文件打不开。"
    if orient and content.fmt == "image" and content.images:
        turned, _note, stopped = auto_orient.upright_image(content.images[0], should_stop=stop)
        if stopped:
            return "", "", "已停下，这一次没有读。"
        content.images[0] = turned
    got = extract_text(content, should_stop=stop) if stop is not None else extract_text(content)
    if not got.ok or not (got.text or "").strip():
        return "", "", got.note or "没读出文字。"
    return got.text, got.method or "", ""


def _recognize_table(path: Path):
    """抄出来的字像料单时，再按料单识别一遍（`scan_material.recognize_material_photo`，
    只看第 1 页），读成 MaterialList 交给规则算。返回 (料单 | None, 一句中文说明)。

    每一行都勾上（`selected=True`）：核对要看全表，自检有疑问的行也要进规则去比，
    而不是像入库那条路那样先剔掉——这里一个字都不入库。
    """
    from bll.formats.content import first_page_png
    from bll.formats.to_order import scan_to_material_list
    from bll.parsers.scan_material import recognize_material_photo
    from bll.parsers.scan_selfcheck import selfcheck

    png, why = first_page_png(path)
    if not png:
        return None, why
    table = recognize_material_photo(png, source_file=str(path))
    if not table.detail_rows:
        return None, table.note or "模型没认出料单表格。"
    selfcheck(table)                 # 不带 conn：不做库内比对（这条路一个字节都不碰库）
    for row in table.detail_rows:
        row.selected = True
    ml, _skipped = scan_to_material_list(table, source_file=str(path))
    if not ml.sheets:
        return None, "识别出来的行一行都没有编号与尺寸。"
    n = sum(len(sh.lines) for sh in ml.sheets)
    bad = len(table.problem_rows)
    # 2026-10-15：原先往 `ml.warnings` 里塞一句「视觉模型从扫描件上认出来的……每一格都要人对着原件核」、
    # 这句话尾巴上接「这些数都是模型认的」——都是署名与免责（界面上不说 AI 怎么干的活），删了。
    # 不入库这道闸不靠这句话：本模块一个字节都不写（源码扫描测试钉着）
    said = (f"料单 {n} 行（第 1 页）"
            + (f"，其中 {bad} 行自检有疑问" if bad else "")
            + (f"，整表 {len(table.issues)} 处对不上" if table.issues else ""))
    return ml, said


def _read_visual(box: Box, path: Path, fmt: str) -> None:
    """扫描件 / 图片：先让视觉模型抄成文字，像料单再识别成料单行。开关在 `visual` 段。"""
    from bll.drawings import open_any_drawing

    box.drawings.append(open_any_drawing(path, fmt=fmt))       # 预览照旧留着（双击能打开）
    cfg = visual_params()
    what = "图片" if fmt == "image" else "扫描件"
    if not cfg["enabled"]:
        box.files.append(BoxFile(
            path=str(path), fmt=fmt, doc_kind="drawing", read=False,
            note=f"{what}，这一次没有读它的内容：check_rules.yaml 的 visual 段关着。"))
        return
    text, _how, why = _transcribe(path)
    if not text.strip():
        box.files.append(BoxFile(
            path=str(path), fmt=fmt, doc_kind="drawing", read=False,
            note=f"{what}，没读出内容：{why}"))
        return
    box.texts.append(text)
    # 2026-10-15：框里这一行只说读出了什么（数据），「视觉模型逐字抄出…（法子），需人工核对」删了
    note = f"{what}：{len(text)} 字。"
    doc_kind = "text"
    # 抄出来的表由程序认（2026-11-04，借整理页的读法）：抄字本来就把表按「|」隔开交回来，表头认得出编号、宽、高、数量的
    # 读成料单行（每一页都算，原先那一道只看第 1 页），认不出的当普通表格；同一张表只走一条路
    from bll.check import box_content

    grids = box_content.text_grids(text)
    unread: list[str] = []
    ml, tables, said = box_content.split_grids(grids, source=str(path), unread=unread)
    if ml is not None:
        box.material_lists.append(ml)
        doc_kind = "material_list"
    elif cfg["material_table"] and looks_like_piece_list(text, cfg["min_piece_lines"]):
        # 程序没认出表头、字又像逐片明细（手写清单、表头抄丢了）：照旧再按料单认一遍
        ml, said_ml = _recognize_table(path)
        if ml is not None:
            box.material_lists.append(ml)
            doc_kind = "material_list"
            said = "，".join(b for b in (said_ml, said) if b)
        # 没读成料单不说（2026-10-15：这份的字照样读出来了，AI 那一步没成而这一趟照样有结果，不报 AI 的工作状况）
    if tables:
        box.tables.extend(tables)
        if doc_kind == "text":
            doc_kind = "table"
    if said:
        note += "　" + said + "。"
    box.files.append(BoxFile(path=str(path), fmt=fmt, doc_kind=doc_kind, read=True,
                             by_model=True, text=text, grids=grids, note=note, retry=bool(unread)))


def _read_sheet(box: Box, path: Path, fmt: str) -> None:
    """xls / xlsx：合同还是料单**看内容判**，与导入链路同一个判据。"""
    from bll.sources.importer import _sniff_xls  # noqa: PLC2701 - 同仓，共用同一套判据

    # 附加计费照新认法读（2026-11-24，`bll/parsers/extra_rows`）：合同合计、两框金额对账要把运费、木箱算进去。
    # 料单连「宽高空着、写了编号和数量」的行一起收（2026-11-09 复核约定 A / sheets-1）：员工尺寸表把 S 弧排在
    # 「合计」下面、宽高空着，不收的话图纸上那几片在报告里就成了「料单里没有」；员工漏填一片的宽高也要报得出来
    # （判自检照不收这种行的读法，`column_map._fixed`）
    unread: list[str] = []
    kind, parsed = _sniff_xls(path, classify_doc_kind(path.name), all_fees=True, with_unsized=True, fmt=fmt,
                              said=unread)
    if kind == "contract":
        box.contracts.append(parsed)
        # 2026-10-23：纸面合同号不再读，这一行只说读到了什么（文件名就在这一行的开头）
        note = f"合同，客户 {parsed.customer or '未提供'}，价档 {len(parsed.price_rows)} 行"
        n = _attach_contract_pieces(box, path, fmt)
        if n:
            note += f"，逐片明细 {n} 行"
        box.files.append(BoxFile(path=str(path), fmt=fmt, doc_kind="contract",
                                 read=True, note=note + "。"))
        return
    if kind == "material_list":
        box.material_lists.append(parsed)
        n = sum(len(s.lines) for s in parsed.sheets)
        note = (f"料单，{len(parsed.sheets)} 张分表共 {n} 行，"
                f"{'带单价' if parsed.has_price else '无单价（下车间版）'}。")
        if parsed.warnings:
            # 解析器说的事实（数字读成空、合计对不上）照说，前面的「注意：」标签 2026-10-15 删了（不留提醒）
            # 每条提醒自己已经以「。」收尾：拼之前去掉、最后补一个（2026-11-09：原先两条拼出「…缺失）。；」，同 sheet_scan 那一处）
            note += "　" + "；".join(str(w).rstrip("。") for w in parsed.warnings) + "。"
        box.files.append(BoxFile(path=str(path), fmt=fmt, doc_kind="material_list",
                                 read=True, note=note))
        return
    # 2026-09-14：认不出是合同还是料单**不再是死胡同**。退到通用表格那条路，
    # 按某一列对齐逐列比——用户要的「能核对任意两份文件」就落在这里。
    n_before = len(box.files)
    _read_generic_table(box, path, fmt,
                        prefix="这份表格里没读出合同价档、也没读出料单明细，"
                               "改按普通表格比对：")
    if unread:
        # 表头没问成模型（连不上、没配）：这一趟照普通表格比，读取备忘不记这一份，下一次重读（不说 AI 那一步没成，铁律 12）
        for bf in box.files[n_before:]:
            bf.retry = True


def _read_generic_table(box: Box, path: Path, fmt: str, *, prefix: str = "",
                        shown: str = "") -> None:
    """把一份表读成通用表格（不认业务，只认表头与行）。读不出就如实说。

    `shown`：登在 `BoxFile.fmt` 上的档名（给人看、给 `readout.skip_reason` 认的那套词），不给就用 `fmt`——
    网页表格改名的假 xls 读的时候是 "html"，登记的仍是 "xls_html"（2026-10-25）。"""
    from bll.check.table_read import read_tables

    # `fmt` 是按内容判出来的（"csv" / "xls" / "xlsx" / "html" / "xmlss"），交给读表那一侧当判据——
    # 不交的话它仍按后缀走，一份改过名或云端取回的没后缀的表就「判得出、读不了」。
    label = shown or fmt
    tables = [t for t in read_tables(path, fmt=fmt) if t.ok]
    if not tables:
        why = next((t.note for t in read_tables(path, fmt=fmt) if t.note), "没读出表格内容。")
        box.files.append(BoxFile(path=str(path), fmt=label, note=(prefix + why).strip()))
        return
    box.tables.extend(tables)
    head = tables[0]
    more = f"（共 {len(tables)} 张工作表）" if len(tables) > 1 else ""
    box.files.append(BoxFile(
        path=str(path), fmt=label, doc_kind="table", read=True,
        note=(prefix + f"普通表格{more}：表头在第 {head.header_row} 行，"
                       f"{len(head.headers)} 列 {len(head.rows)} 行。{head.note}").strip()))


def _upright_text_pdf(path: Path) -> Path:
    """有文字层的 PDF 读之前先摆正（2026-11-04，同收件箱）：按每个字的方向判（零模型，`auto_orient.upright_pdf(vision=False)`），
    倒着、横着的页写进一份转正的副本（落 `<data_root>/cache/rotated/`，原件一个字节不动）。

    倒着的页 pdfplumber 读出来每一格逐字倒着（「93395.15」→「51.59339」），横着的页划出来的表整张转置——合同、任务单的解析
    走的正是 pdfplumber。不用转、判不出、写不了副本的一律交回原件。"""
    if not bool(visual_params().get("auto_orient", True)):
        return path
    try:
        from bll.formats import auto_orient

        fixed = auto_orient.upright_pdf(path, vision=False)
        return Path(str(fixed.path))
    except Exception as exc:  # noqa: BLE001 - 摆不正就照原件读
        print(f"[check.box] 摆正 {path.name} 没成: {exc!r}", file=sys.stderr, flush=True)
        return path


def _read_pdf_text(box: Box, path: Path, fmt: str, got=None) -> None:
    """文字版 PDF：先看是不是合同（看抬头不看文件名），再试任务单，都不是就当一份文件读（文字、表、扫描页）。

    解析读的是摆正过的那一份（`_upright_text_pdf`），读出来的单据照旧记原件的路径（双击打开的是原件，页码一样）。
    """
    from bll.parsers.pdf_contract import is_contract_pdf, parse_contract_pdf

    src = _upright_text_pdf(path)
    if is_contract_pdf(src):
        contract = parse_contract_pdf(src, all_fees=True)
        contract.source_file = str(path)
        box.contracts.append(contract)
        note = f"合同，客户 {contract.customer or '未提供'}，价档 {len(contract.price_rows)} 行"
        n = _attach_contract_pieces(box, path, fmt, read_from=src)
        if n:
            note += f"，逐片明细 {n} 行"
        from bll.check import box_content

        c = box_content.read_content(src)
        box.files.append(BoxFile(path=str(path), fmt=fmt, doc_kind="contract", read=True, note=note + "。",
                                 text=c.text if c is not None and c.ok else "",
                                 grids=box_content.usable_grids(c.grids) if c is not None else []))
        return

    from bll.parsers.pdf_task_sheet import parse_task_sheets

    # 页数过了自动读取的上限、第 1 页又不像任务单的，**不整份按任务单解析**（2026-10-04 复核）：
    # 任务单解析走 pdfplumber 逐页，150 页的说明书 / 报价单在这里先付 6 秒（380 页 30 秒、+0.9GB），
    # 付完才在下面被页数上限拒掉——上限等于没设。真任务单第 1 页就认得出单号或明细，照旧整份读、不设限。
    if _skip_task_sheet_parse(src):
        _read_drawing(box, path, fmt)
        return

    from bll.parsers.pdf_task_sheet import finished_only

    sheets, semi = finished_only(parse_task_sheets(src))
    if semi and not sheets:
        # 半成品单片明细（A片 / B片）：宽高是单片的、几片各一页，拿去和料单逐片比全是假差异；只读文字参与图号比对
        _read_document_pdf(box, path, src, fmt, lead="半成品单片明细（A片 / B片），不当任务单用；")
        return
    n = sum(len(t.lines) for t in sheets)
    if sheets and n:
        for s in sheets:
            s.source_file = str(path)
        box.task_sheets.extend(sheets)
        box.files.append(BoxFile(
            path=str(path), fmt=fmt, doc_kind="task_sheet", read=True,
            note=f"生产任务单 {len(sheets)} 张，共 {n} 行明细。"))
        return

    # 既不是合同也不是任务单的文字版 PDF（图纸、说明、报价单、订货明细…）：读文字，参与图号比对。
    # **不硬塞给某个解析器**——塞出来的是假数据，比读不出糟得多。
    # 按任务单读出来几张、却一行明细都没有的，**不当任务单收**（2026-10-04）：原先照收，
    # 框里说一句「生产任务单 N 张，共 0 行明细」，规则再拿这些空壳去比——CLAUDE.md 记的
    # 「空壳任务单」那句假话。改按文字读，并把为什么不当任务单写在说明最前面。
    # 那句「不当任务单用」只给**看着就是任务单**（认出了单号）的空壳说——parse_task_sheets
    # 对任何 PDF 都每页交一张，说明书、报价单前面都挂这句就是把它们说成了任务单（复核 2026-10-04）。
    _read_document_pdf(box, path, src, fmt,
                       lead=(f"按生产任务单读出 {len(sheets)} 张，但一行明细都没有，不当任务单用；"
                             if any(getattr(s, "task_no", "") for s in sheets) else ""))


def _read_document_pdf(box: Box, path: Path, src: Path, fmt: str, *, lead: str = "") -> None:
    """不是合同、不是任务单的文字版 PDF，照整理页那样读（2026-11-04）：文字层照旧进图号比对（`_read_drawing`），
    按版面划出来的表认得出逐片明细的读成料单、认不出的当普通表格；**没有文字层的那几页**（文字版 PDF 里夹着几页扫描件）
    交给视觉模型抄成字接上（原先那几页一个字都没进来）。"""
    from bll.check import box_content

    _read_drawing(box, path, fmt, lead=lead)
    bf = box.files[-1]
    c = box_content.read_content(src)
    if c is None or not c.ok:
        return
    grids = box_content.usable_grids(c.grids)
    text = c.text
    said = []
    if c.images and visual_params().get("enabled", True):
        extra, why = _transcribe_pages(c)
        if extra:
            text = (text + "\n\n" if text else "") + extra
            box.texts.append(extra)
            grids += box_content.text_grids(extra)
            bf.by_model = True
            said.append(f"没有文字层的 {len(c.images)} 页：{len(extra)} 字")
        elif why:
            bf.retry = True
            said.append(f"没有文字层的 {len(c.images)} 页没读出内容：{why}")
    unread: list[str] = []
    ml, tables, got = box_content.split_grids(grids, source=str(path), unread=unread)
    bf.retry = bool(bf.retry or unread)
    if ml is not None:
        box.material_lists.append(ml)
        bf.doc_kind = "material_list"
    if tables:
        box.tables.extend(tables)
        if bf.doc_kind == "drawing":
            bf.doc_kind = "table"
    if got:
        said.append(got)
    bf.read = bool(bf.read or ml is not None or tables or (text or "").strip())
    bf.text, bf.grids = text, grids
    if ml is not None:
        # 读成了料单：不接图纸读法那半句（2026-11-09 第三轮：员工尺寸表打印成的 PDF 写成「这份 PDF 有文字层，读出 2 行、2 页；
        # 料单 70 行」，「2 行」是 pdfium 数的文字行，和「70 行」放在一起读着矛盾）。前面那句「不当任务单用」照留；
        # 文字里认出的图号照旧参与图号核对，有就说个数
        doc = box.drawings[-1] if box.drawings else None
        nos = [n for n in (getattr(doc, "drawing_nos", None) or []) if str(n).strip()]
        if nos:
            said.append(f"文字里有 {len(nos)} 个图号")
        bf.note = lead + "；".join(said) + "。"
    elif said:
        bf.note = (bf.note.rstrip("。") + "；" if bf.note else "") + "；".join(said) + "。"


def _transcribe_pages(content) -> tuple[str, str]:
    """一份文字版 PDF 里没有文字层的那几页（`content.images`，渲染好的图）交给视觉模型抄成字。返回 (抄出来的字, 没成的原因)。
    只抄图那一半（文字层那一半已经有了），同整理页 `ai_convert.extract_text` 那一条。"""
    from bll.formats.ai_convert import extract_text
    from bll.formats.content import Content

    only = Content(path=content.path, kind="pdf_scan", fmt="pdf_scan", images=list(content.images),
                   pages=content.pages, ok=True)
    stop = getattr(_STOP_TLS, "fn", None)
    got = extract_text(only, should_stop=stop) if stop is not None else extract_text(only)
    if not got.ok or not (got.text or "").strip():
        return "", got.note or "没读出文字。"
    return got.text, ""


def _pdf_page_count(path: Path) -> int:
    """pdfium 数页数（毫秒级，不抽字）。数不出返回 0。"""
    try:
        from bll.formats.content import _pdf_text_pages

        _pages, total, _why = _pdf_text_pages(path, 0)
        return int(total or 0)
    except Exception:  # noqa: BLE001 - 数不出就当没超限，走老路
        return 0


def _first_page_looks_like_task_sheet(path: Path) -> bool:
    """只解析第 1 页：认出了任务单号或明细行就算像。打不开当不像（后面读文字那条会如实说）。"""
    try:
        import pdfplumber

        from bll.parsers.pdf_task_sheet import parse_task_sheet_page

        with pdfplumber.open(str(path)) as pdf:
            if not pdf.pages:
                return False
            sheet = parse_task_sheet_page(pdf.pages[0], 1)
        return bool(sheet.task_no or sheet.lines)
    except Exception as exc:  # noqa: BLE001 - 细节进日志
        import sys

        print(f"[check.box] 试读第 1 页 {path}: {exc!r}", file=sys.stderr, flush=True)
        return False


def _skip_task_sheet_parse(path: Path) -> bool:
    """页数超过自动读取上限、且第 1 页不像任务单 → 不整份按任务单解析。"""
    from bll.drawings import auto_read_limits

    cap = int(auto_read_limits().get("max_pdf_pages") or 0)
    if cap <= 0:
        return False
    total = _pdf_page_count(path)
    if total <= cap:
        return False
    return not _first_page_looks_like_task_sheet(path)


def _read_drawing(box: Box, path: Path, fmt: str, *, lead: str = "") -> None:
    from bll import drawings as _drawings

    open_any_drawing = _drawings.open_any_drawing   # 每次现取：用例按 `drawings.open_any_drawing` 打桩

    # 判档已经按内容做过了，把结论交给它——不交就又退回按后缀（没后缀的 DXF 读不了）。
    # `automatic=True`：拖进框就自动读的这条路按 2026-10-04 用户拍板设上限
    # （DXF 超过 80MB 不解析、图纸 / 附带的 PDF 超过 120 页不读，各说一句；数值在 check_rules.yaml）。
    # `full=True`（2026-11-04，借整理页的读法）：DWG / DXF 一次读全，程序从图上整理出的玻璃（编号、宽高、片数）挂在图纸上，
    # 跨框比对拿它与料单逐片对（`cross_box.index_box`，这一框没有别的逐片单据时）；矢量图纸 PDF 再按轮廓读每一片，
    # 线条描出来的尺寸数字交给视觉模型认（`read_dims`，同整理页与收件箱；认过的按文件内容记在本机，同一份不再问）。
    stop = getattr(_STOP_TLS, "fn", None)
    dims = fmt == "pdf_vector" and bool(visual_params().get("enabled", True))
    kw = {"fmt": fmt, "automatic": True, "full": True, "read_dims": dims}
    if stop is not None:
        kw["should_stop"] = stop
    doc = open_any_drawing(path, **kw)
    box.drawings.append(doc)
    fx = getattr(doc, "features", None)
    box.files.append(BoxFile(
        path=str(path), fmt=fmt, doc_kind="drawing",
        read=bool(getattr(doc, "readable", False)) or bool(getattr(fx, "figures", None)),
        note=lead + str(getattr(doc, "note", "") or ""),
        # 认图上描出来的尺寸这一次没认成（视觉模型用不上、没认全）：下一次再认，不记进读取备忘
        retry=bool(dims and fx is not None and getattr(fx, "dims_unread", 0))))


def _rtf_text(path: Path) -> str:
    """RTF 解成纯文字（2026-10-25）；读不出返回空串，`_read_text` 照「没有可读的文字」说。"""
    from bll.parsers.rtf_io import read_rtf

    text, _flags = read_rtf(path)
    return text


def _read_text(box: Box, path: Path, *, text: str | None = None, fmt: str = "text") -> None:
    """纯文本：整份留下来逐行比，行里的图号照旧参与图号比对。

    `text`（2026-10-25）：已经解好的字（RTF 那条路），不给就按文本文件读；`fmt` 是登在 `BoxFile` 上的档名。

    2026-09-17 随「按内容判档」补上这条时，读法照 `_read_docx` 抄的——只把行摊进
    `box.texts`（不冒充明细：一份自由格式的文本里没有可靠的逐片结构，硬解就是编）。
    **但 `texts` 只喂给图号比对**，于是两份聊天记录 / 两份 json 放进两个框，
    跑完一条发现都没有，而这里的说明还写着「参与图号与文字比对」——那句话当时是假的。
    2026-09-23 用户点名要「所有文件类型都要能核对」，现在整份文本也进 `box.documents`
    逐行比（`cross_box.compare_documents`），这句话才算数。

    JSON 另外摊成「字段 | 值」一张表（`_json_table`）走通用表格那条按字段比——
    对 JSON 来说逐行比是下策：格式化换一下、键序动一动，逐行比会满篇飘红，
    而按字段比只报真正变了的那几个键。两条都挂上，逐行那条**对 JSON 自动跳过**
    （`TextDoc.structured`），免得同一份文件报两遍。
    """
    text = _decode_text_file(path) if text is None else text
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        box.files.append(BoxFile(path=str(path), fmt=fmt,
                                 note="这份文本里没有可读的文字，没法参与核对。"))
        return

    table, json_note = _json_table(path, text)
    box.texts.extend(lines)
    box.documents.append(TextDoc(name=path.name, path=str(path), text=text,
                                 structured=table is not None))
    if table is not None:
        box.tables.append(table)
    how = json_note or f"{len(lines)} 行逐行比对（行里的图号也参与图号比对）"
    # `text`：给 AI 核对看的正文（2026-11-04：原先 txt / json / RTF 的字 AI 核对一个都看不到，`_fill_view` 只认 docx 与 PDF）
    box.files.append(BoxFile(
        path=str(path), fmt=fmt, doc_kind="text", read=True, text=text[:_VIEW_TEXT_MAX],
        note=f"读出 {len(text)} 字文字：{how}。"))


def _decode_text_file(path: Path) -> str:
    """把一份文本文件读成字符串。两种编码都不成就返回空串，**不抛**。

    `utf-8-sig` 而不是 `utf-8`：记事本另存的 UTF-8 带 BOM，带着它第一行会多一个看不见的
    字符，逐行比时那一行永远「对不上」而肉眼看一模一样。
    """
    for enc in ("utf-8-sig", "gbk"):
        try:
            return path.read_text(encoding=enc)
        except (UnicodeDecodeError, LookupError):
            continue
        except OSError:
            return ""
    return ""


#: 一份 JSON 摊平之后最多取多少个字段（防一份几万行的导出把核对拖垮）
_JSON_MAX_FIELDS = 3000

#: 一份文本文件给 AI 核对留多少字（AI 那一侧每份最多看 `ai_review.max_chars_per_file`，缺省 1.2 万；
#: 这里留够它、又不让一份几十 MB 的日志整份进读取备忘）。同整理页 `formats.yaml` 的 `text.max_chars` 缺省
_VIEW_TEXT_MAX = 60000

#: JSON 摊出来那张表的表名。**判据只此一处**：`summary_text` 靠它把 JSON 从
#: 「普通表格」里摘出来单独说，两处各写一份字面量的下场就是改了一处另一处还数着。
JSON_SHEET = "JSON 字段"


def _json_table(path: Path, text: str):
    """这份文本要是 JSON，就摊成「字段 | 值」一张表。不是 JSON 返回 (None, "")。

    返回 (GenericTable | None, 给人看的一句话)。**只认真正解析得动的**——
    「看着像 JSON」不算数（以 `{` 开头的日志多得是），解析不动就当普通文本走。
    """
    import json

    head = (text or "").lstrip()[:1]
    if head not in ("{", "["):
        return None, ""
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return None, ""

    from bll.check.table_read import GenericRow, GenericTable

    pairs: list[tuple[str, str]] = []
    _flatten_json(data, "", pairs)
    if not pairs:
        return None, ""
    cut = len(pairs) > _JSON_MAX_FIELDS
    pairs = pairs[:_JSON_MAX_FIELDS]
    table = GenericTable(
        source=str(path), sheet_name=JSON_SHEET, header_row=1,
        headers=["字段", "值"],
        rows=[GenericRow(row_no=i, cells={"字段": k, "值": v})
              for i, (k, v) in enumerate(pairs, start=1)],
        note=(f"字段太多，只取了前 {_JSON_MAX_FIELDS} 个。" if cut else ""))
    return table, (f"JSON，摊成 {len(pairs)} 个字段按字段比对"
                   + ("（字段太多，只取了前 %d 个）" % _JSON_MAX_FIELDS if cut else ""))


def _flatten_json(node, prefix: str, out: list[tuple[str, str]]) -> None:
    """把嵌套的 JSON 摊成「字段路径 → 值」。

    路径写成 `明细[0].编号` 这种人看得懂的样子——比对报告要把它端给人看，
    写成内部记号（`$.a.b`）人对不上原文件。空对象 / 空数组**也要落一行**：
    「这个键存在但是空的」与「这个键没有」是两件事，后者才该报「这边有那边没有」。
    """
    if len(out) >= _JSON_MAX_FIELDS:
        return
    if isinstance(node, dict):
        if not node and prefix:
            out.append((prefix, "（空对象）"))
        for key, value in node.items():
            _flatten_json(value, f"{prefix}.{key}" if prefix else str(key), out)
    elif isinstance(node, list):
        if not node and prefix:
            out.append((prefix, "（空数组）"))
        for i, value in enumerate(node):
            _flatten_json(value, f"{prefix}[{i}]", out)
    else:
        out.append((prefix or "（整份）", _json_value(node)))


def _json_value(node) -> str:
    """一个 JSON 标量写成什么字样。

    两处**有意不用 Python 的写法**：`True` 要写成 JSON 里的 `true`（原文件里就是这么写的，
    比对报告端给人看时得对得上原文）；`null` 写成「（null）」而不是空串——`null` 与
    `""`（真的空字符串）是两个不同的值，都渲染成空串就会把一处真差异说成「两边一样」。
    """
    if node is None:
        return "（null）"
    if isinstance(node, bool):
        return "true" if node else "false"
    return str(node)


def _read_docx(box: Box, path: Path, fmt: str, got=None) -> None:
    """Word（docx / 老版 doc）：照整理页那样段落与表分开读（2026-11-04，`content._read_docx` / `_read_doc`）。

    全文照旧进图号与文字比对；表认得出编号、宽、高、数量的读成料单行（下单资料、订货明细常是 Word 表），
    认不出的当普通表格按列比。原先只抽全文，说明里写着「Word 里的表格结构读不出明细」。"""
    from bll.check import box_content

    c = box_content.read_content(path, got)
    text = c.text if c is not None and c.ok else ""
    picked, why_not = "", ""
    if c is not None and c.images and visual_params().get("enabled", True):
        # Word 里贴的截图（2026-11-08，`content._take_word_images`）：同文字版 PDF 夹着的扫描页那样抄成字接上
        picked, why_not = _transcribe_pages(c)
        if picked:
            text = (text + "\n\n" if text else "") + picked
    lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("【表格")]
    if not lines:
        what = "PowerPoint" if fmt == "pptx" else "Word"
        bf = BoxFile(path=str(path), fmt=fmt,
                     note=(f"这份 {what} 里只有 {len(c.images)} 张图片，没读出内容：{why_not}"
                           if c is not None and c.images and why_not
                           else f"这份 {what} 里没读出文字（可能整页是图片），没法参与核对。"))
        bf.retry = bool(why_not)
        box.files.append(bf)
        return
    box.texts.extend(lines)
    grids = box_content.usable_grids(c.grids)
    if picked:
        grids += box_content.text_grids(picked)
    unread: list[str] = []
    ml, tables, said = box_content.split_grids(grids, source=str(path), unread=unread)
    doc_kind = "text"
    if ml is not None:
        box.material_lists.append(ml)
        doc_kind = "material_list"
    if tables:
        box.tables.extend(tables)
        if doc_kind == "text":
            doc_kind = "table"
    bf = BoxFile(
        path=str(path), fmt=fmt, doc_kind=doc_kind, read=True, text=text, grids=grids,
        note=f"读出 {len(text)} 字文字" + (f"，{said}" if said else "")
        + (f"；{len(c.images)} 张图片：{len(picked)} 字" if picked else "")
        + (f"；{len(c.images)} 张图片没读出内容：{why_not}" if c.images and why_not else "") + "。")
    bf.by_model = bool(picked)
    bf.retry = bool(why_not or unread)
    box.files.append(bf)


def _attach_contract_pieces(box: Box, path: Path, fmt: str, *, read_from: Path | None = None) -> int:
    """合同表体是**逐片明细**时，把明细也收成料单（口径同 `importer.save_contract_pieces`）。

    厂里自己开的加工承揽合同表体一行一片玻璃，明细就写在合同里；不收进来，
    「合同 × 料单」这一框就只剩几行价档，逐片比对一行都对不上。
    `read_from`：PDF 读摆正过的那一份（`_upright_text_pdf`），料单照旧记原件的路径。
    """
    try:
        if fmt.startswith("pdf"):
            from bll.parsers.pdf_contract import parse_material_list_pdf

            ml = parse_material_list_pdf(read_from or path)
        else:
            from bll.formats import column_map

            # 核对框读 Excel 一律连宽高空着的行一起收（2026-11-09 复核约定 A）；没记过的表头也问一次（2026-12-15 第三笔）
            ml = column_map.read_material(path, fmt=fmt, all_fees=True, with_unsized=True).ml
    except Exception:  # noqa: BLE001 - 合同本身已经读到了，明细读不出不该整份作废
        return 0
    if ml is None:
        return 0
    ml.source_file = str(path)
    n = sum(len(s.lines) for s in ml.sheets)
    if n:
        box.material_lists.append(ml)
    return n


# ---------------------------------------------------------------- 跑一次按框核对

def run_box_check(boxes: list[Box], rules_cfg: dict | None = None, *,
                  vocab=None, key_column: str = "", money_ok: bool | None = None):
    """所有框一起跑一次核对。返回 `schemas.order.CheckReport`。

    三段并起来（**都不落库**）：
    - 现有十一条规则：把各框的单据并成一个 CheckContext 照跑，一条都不重写；
    - 跨框比对：框 1 对框 2 逐片、合计、图号、抬头（`bll/check/cross_box.py`）；
    - **通用表格比对**（2026-09-14）：认不出是什么单据的表，按某一列对齐逐列比
      （`bll/check/generic_diff.py`）。用户「核对功能并不是和玻璃行业强绑定的」。

    `vocab` 是语义词表（`bll/check/semantics.Vocabulary`）。**本模块不连库**
    （有源码扫描测试锁着），所以词表由调用方装好传进来；不传就退回纯字面比对。

    `key_column` 是界面上那个「按哪一列对」选的列名；留空 = 自动猜。

    `money_ok`（2026-11-24）：看报告的人看不看得到单价与金额。不给就问账号（`_money_allowed`，判不出按看不到）：
    看不到的人合同与料单对账那一条的价档、金额不核，两框金额对账（`box_money`）不跑、不算跑过。
    """
    from bll.check.cross_box import compare_boxes
    from bll.check.engine import (CheckContext, collect_tallies, run_checks,
                                  summarize)
    from bll.check.from_db import dedupe_material_views
    from bll.config import load_check_rules
    from schemas.order import CheckReport

    cfg = rules_cfg if rules_cfg is not None else load_check_rules()
    contracts = [c for b in boxes for c in b.contracts]
    # **跨框也要去重**：框 1 放带价料单、框 2 放同一批玻璃的提料分单是最常见的用法，
    # 两份一起喂进引擎，每片玻璃会被查两遍、合同价档面积直接翻倍
    # （与 v0.2 报价翻倍、v0.3 编号图画两遍同一族根因）。
    # 跨框比对那一半**照样拿两份原件比**——那正是用户要的「框 1 对框 2」。
    merged, _dropped = dedupe_material_views(
        [ml for b in boxes for ml in b.material_lists])
    money = _money_allowed() if money_ok is None else bool(money_ok)
    ctx = CheckContext(
        contract=contracts[0] if contracts else None,
        material_lists=merged,
        task_sheets=[ts for b in boxes for ts in b.task_sheets],
        drawings=[d for b in boxes for d in b.drawings_as_read()],
        money_ok=money)

    # 2026-09-14：**认业务那 11 条规则只在真有业务单据时才跑。**
    # 在此之前无条件跑，于是拿两份跟玻璃毫无关系的表来对（用户要的「任意两份文件」），
    # 界面上会列出 11 条「料单未提供」「任务单未提供」——每一条都是实话，
    # 合起来却是句假话：它让人以为系统在等这些玻璃单据，而人压根不在做玻璃。
    # 现在收成一句，**仍然说明白这套规则没跑**（铁律 3，不许静默）。
    # 两框图纸逐处比对（2026-12-14 用户「核对功能不能核对两张图纸」）：照片、扫描件、PDF 图纸叠起来找哪几处不一样
    # （`bll/check/picture_diff.py`，零模型）；那几处的字交给 `_read_spots` 读（模型那一步只在本模块函数体里）。
    # 跟业务单据有没有无关：两张图上一片玻璃都没读出来也照样要比——用户那两张 JPG 进框后正是这样，
    # 原先报告写「没发现问题」，而它一项都没比。先跑它：叠起来比过的那几份图，抄字抄出来的表（标题栏）
    # 不再按普通表格比一遍（同一张表只走一条路；抄字两遍就有出入，标题栏会被报成「多了 2 列」，2026-12-14 真跑实见）
    from bll.check.picture_diff import compare_pictures

    overlaid: set = set()
    pic_findings, pic_checked = compare_pictures(boxes, cfg, tally=ctx.tally, read=_read_spots,
                                                 should_stop=_qthread_interruption(), compared_paths=overlaid)
    overlaid = {_norm_path(x) for x in overlaid}

    has_domain = bool(ctx.contract or ctx.material_lists or ctx.task_sheets or ctx.drawings)
    if has_domain:
        report = run_checks(ctx, cfg)
        findings = list(report.findings)
        checked = list(report.checked_rules)
    else:
        from schemas.order import CheckFinding

        findings, checked = [], []
        if any(_tables_left(b, overlaid) for b in boxes):
            findings.append(CheckFinding(
                rule_id="table-row-missing", severity="info",
                message="这几份不是本系统认识的单据（料单 / 合同 / 生产任务单 / 图纸），"
                        "所以那一套按业务查的规则这次没跑，只按普通表格比。",
                actual="未提供", where="按框核对"))

    if len(contracts) > 1:
        # 现有合同规则一次只认一份合同。**如实说另外几份没参与**，
        # 别让人以为三份合同都按规则查过了（铁律 3）。
        from schemas.order import CheckFinding

        findings.append(CheckFinding(
            rule_id="contract-vs-material", severity="info",
            message=f"这几个框里一共有 {len(contracts)} 份合同，"
                    f"「合同与料单对账」这条规则一次只对一份（本次对的是"
                    f"「{_file_name(contracts[0].source_file) or '第一份'}」），"
                    "其余几份只参与了框与框之间的比对。",
            actual="未提供", where="按框核对"))

    if has_domain:
        # 跨框那 5 条也是**按玻璃对的**（键是玻璃编号、比的是尺寸片数图号）。
        # 一份业务单据都没有时别让它们开口——否则拿两份汽车台账来对，
        # 界面会冒出一句「两边都没有带玻璃编号的明细」，人只会觉得莫名其妙。
        cross_findings, cross_checked = compare_boxes(boxes, cfg, tally=ctx.tally)
        findings.extend(cross_findings)
        checked.extend(cross_checked)
        # 两框金额对账（2026-11-24）：合同、订单、对账单上的钱连附加计费一起比；看不到价的人不跑
        from bll.check.box_money import compare_money

        money_findings, money_checked = compare_money(boxes, cfg, tally=ctx.tally, money_ok=money)
        findings.extend(money_findings)
        checked.extend(money_checked)

    gen_findings, gen_checked = _compare_generic_tables(boxes, cfg, vocab, key_column, skip=overlaid)
    findings.extend(gen_findings)
    checked.extend(gen_checked)

    # 整份文本逐行对账（2026-09-23 用户「所有的文件类型都要能核对」）。
    # **放在 `has_domain` 外面**：两份聊天记录、两份 json 之间一片玻璃都没有，
    # 而那正是这条规则存在的场合——挪进上面那个 if 里它就永远不会跑。
    from bll.check.cross_box import compare_documents

    doc_findings, doc_checked = compare_documents(boxes, cfg, tally=ctx.tally)
    findings.extend(doc_findings)
    checked.extend(doc_checked)

    findings.extend(pic_findings)
    checked.extend(pic_checked)

    # 错误排前面（口径同核对页读库那条 SQL 的 ORDER BY）：按框比对的发现接在引擎发现
    # 后面，不排一下的话「合计面积差 15000㎡」这种错误会排在一屏「未提供」说明之后。
    # 用 sorted 保持同级内的原顺序（= 规则注册表顺序）。
    order = {"error": 0, "warning": 1, "info": 2}
    findings = sorted(findings, key=lambda f: order.get(f.severity, 3))

    summary, passed = summarize(findings, checked)
    # 记账口袋是同一个 `ctx.tally`（引擎那 10 条 + 跨框那几条都往里写），
    # 所以这里收一次就是全的。`collect_tallies` 只认注册表里的规则 id，
    # 跨框那几条要另收——它们不在 `rules.RULES` 里。
    from bll.check.cross_box import RULE_IDS as _CROSS_IDS
    from schemas.order import CheckTally

    tallies = collect_tallies(ctx)
    for rid in _CROSS_IDS:
        got = ctx.tally.get(rid)
        if isinstance(got, dict):
            tallies.append(CheckTally(rule_id=rid, compared=int(got.get("compared") or 0),
                                      skipped=int(got.get("skipped") or 0),
                                      unit=str(got.get("unit") or "项"),
                                      note=str(got.get("note") or "")))
    return CheckReport(findings=findings, checked_rules=checked,
                       passed=passed, summary=summary, tallies=tallies)


#: 两框图纸逐处比对读字：清单图上每一块缩放到多高（像素）、一张清单图排几块
_SPOT_LINE_H = 48
_SPOT_BATCH = 24


def _read_spots(rgb, boxes, turns) -> tuple[dict, str]:
    """两框图纸逐处比对（`picture_diff.read_spots` 调）：不一样的那几处两边各一块，交给看图模型逐块照抄。
    回 ({第几块: 字}, 没读成的原因)。走整理页认扫描件那一份（`pdf_excel_scan.read_lines`：裁下来排成带编号的
    清单图、模型只抄字），开关同扫描件与图片抄字（`visual.enabled`）；看图模型用不上就不读，按了停止就停。
    **用例靠打桩这个函数**，别把它内联进 `run_box_check`。"""
    if not visual_params().get("enabled", True):
        return {}, "check_rules.yaml 的 visual 段关着"
    from bll.formats import pdf_excel_scan as scan

    why = scan.vision_unready()
    if why:
        return {}, why
    stop = getattr(_STOP_TLS, "fn", None) or _qthread_interruption()
    return scan.read_lines(rgb, list(boxes), _SPOT_BATCH, stop, turns=list(turns), line_h=_SPOT_LINE_H)


def picture_facts(boxes, cfg: dict | None = None, *, should_stop=None) -> list[dict]:
    """各框之间叠起来比过的每一对图比出了什么（`picture_diff._facts_of`）：AI 核对在让模型看文件之前先问一次
    （`ai_review.render_boxes`），模型照随包规则看这些事实写要留意的事。比法与读字同 `run_box_check` 那一趟，
    结果记在 `picture_diff` 的备忘里——随后 `run_box_check` 再比同一对图不再对齐、不再读字。"""
    from bll.check.picture_diff import compare_pictures

    out: list[dict] = []
    compare_pictures(boxes, cfg, read=_read_spots, should_stop=should_stop or _qthread_interruption(), facts=out)
    return out


def _money_allowed() -> bool:
    """看这份报告的人看不看得到单价与金额（账号那一维，`bll.auth.service.can_see_price`；单机模式恒为真）。
    判不出（账号模块读不出）按看不到——同 `bll.pricing.books.can_see_price` 的 fail closed。"""
    try:
        from bll.auth.service import can_see_price

        return bool(can_see_price())
    except Exception as exc:  # noqa: BLE001 - 判不出就按看不到
        print(f"[check.box] 判看价权限出错，按看不到处理: {exc!r}", file=sys.stderr, flush=True)
        return False


def _tables_left(box: Box, skip: set) -> list:
    """框里还要按普通表格比的那几张：叠图比过的图（`skip`，归一过的路径）上抄出来的不算。"""
    return [t for t in getattr(box, "tables", None) or []
            if not skip or _norm_path(getattr(t, "source", "") or "") not in skip]


def _compare_generic_tables(boxes: list[Box], cfg: dict, vocab, key_column: str = "", *, skip: set = frozenset()):
    """两两比框里的通用表格。没有通用表格就什么都不做（不刷一条无用的说明）。
    `skip`：叠图比过的那几份图（归一过的路径），它们抄出来的表不在这里再比一遍（见 `run_box_check`）。"""
    section = (cfg or {}).get("generic") or {}
    if not bool(section.get("enabled", True)):
        return [], []
    withs = [(b, _tables_left(b, skip)) for b in boxes]
    withs = [(b, ts) for b, ts in withs if ts]
    if len(withs) < 2:
        return [], []

    from bll.check.generic_diff import compare_tables

    out = []
    #: 这一趟**真正评过**的规则 id。原先一律照 `RULE_IDS` 全报，于是两张表压根没
    #: 对齐成时，报告照样写「另有 3 条规则跑完没报问题」——那三条一行都没跑过
    #: （2026-09-15 放行前审实测复现）。判据在 compare_tables 里，它才知道走到了哪一步。
    ran: list[str] = []
    for i in range(len(withs)):
        for j in range(i + 1, len(withs)):
            (a, a_tables), (b, b_tables) = withs[i], withs[j]
            # 一个框里可能有多张工作表，只拿**第一张读得出来的**比——
            # 全组合会 N×M 爆开，而人拖进来的通常就是一张表。多的如实说一句。
            found, _how = compare_tables(
                a_tables[0], b_tables[0], left_label=a.label, right_label=b.label,
                key_column=key_column, vocab=vocab, cfg=cfg, ran=ran)
            # 「这一次按哪一列对的」**不做成一条发现**：它不是发现，是口径说明。
            # 挂在哪条规则名下都是错的（试过挂 table-key-dup，界面上就成了
            # 「对齐用的那一列有重复」——规则名又替结论说话了，同 box-nothing-to-compare
            # 那次的教训）。界面上由「按哪一列对」那个选择器常显，人随时看得见。
            # 猜不出对齐列那一种情形 `compare_tables` 自己会出一条 info，那是真发现。
            out.extend(found)
            extra = (len(a_tables) - 1) + (len(b_tables) - 1)
            if extra:
                from schemas.order import CheckFinding

                out.append(CheckFinding(
                    rule_id="table-column-diff", severity="info",
                    message=f"「{a.label}」与「{b.label}」里还有 {extra} 张工作表没参与比对"
                            "——一次只比每个框里的第一张表。",
                    actual="未提供", where=f"{a.label} × {b.label}"))
                if "table-column-diff" not in ran:
                    ran.append("table-column-diff")   # 这一条是本函数自己评的
    return out, ran


def describe_boxes(boxes: list[Box]) -> str:
    """这一次拿哪几个框跑的。跟 `from_db.describe_inputs` 同一个用途：
    「没查出问题」很可能只是没喂进去，输入清单必须摆出来。"""
    bits = [f"{b.label or '框'}：{b.summary_text()}" for b in boxes if b.files]
    if not bits:
        return "所有核对框都是空的。"
    return "；".join(bits) + "。"
