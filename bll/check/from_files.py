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

1. **一律不落库、不归档、不上云**。`read_box` 只读文件，一个字节都不写；
   框里的比对结果是即时的，看完就没了。要留档仍走接单页/核对页的「订单云文件夹」
   导入口（`bll.sources.importer.import_paths`）——两件事分开，别混。
2. **零 AI**。认格式、选解析器、读图纸文字全是确定性模块（`parsers/registry`、
   `parsers/xls_*`、`parsers/pdf_*`、`bll/drawings.open_any_drawing`）。
   扫描件与图片没有可靠的自动读取路径（CLAUDE.md 实测：6 个字段最好只对 1 个），
   这里**如实说读不出**并指去格式页那条「识别 + 逐格人工核对」的路，绝不偷偷叫模型。
3. **判据一份**。判一份 xls 是合同还是料单用的是导入链路那同一个 `_sniff_xls`
   （看内容不看文件名）；PDF 分合同/任务单用的是 `pdf_contract.is_contract_pdf`。
   两处判据分家，就会出现「导进去认成合同、拖进框认成料单」这种鬼事。

规则怎么跑（见 `run_box_check`）：所有框的单据并成一个 `CheckContext` 照跑现有
十一条规则（面积公式、合同对料单、图号闭环……一条都不重写），**再**加上
`bll/check/cross_box.py` 的跨框比对——那才是「框 1 对框 2」这个动作本身要的东西。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from bll import readout
from bll.parsers.registry import detect_format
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

    def __post_init__(self) -> None:
        if not self.name:
            self.name = Path(self.path).name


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
    #: 同一批玻璃的另一种写法被合掉了几份（带价料单 vs 提料分单，见 read_box）
    dropped_views: int = 0

    def has_content(self) -> bool:
        """这个框里有没有读出任何可比对的东西。"""
        return bool(self.contracts or self.material_lists or self.task_sheets
                    or self.texts or any(getattr(d, "readable", False)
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
        if self.drawings:
            ok = sum(1 for d in self.drawings if getattr(d, "readable", False))
            bits.append(f"图纸 {len(self.drawings)} 张"
                        + (f"（其中 {len(self.drawings) - ok} 张读不出文字）"
                           if ok < len(self.drawings) else ""))
        unread = sum(1 for f in self.files if not f.read)
        if not bits:
            return f"{len(self.files)} 份文件都没读出可核对的内容"
        said = "、".join(bits)
        if self.dropped_views:
            said += (f"（其中 {self.dropped_views} 份是同一批玻璃的另一种写法，"
                     "只算一份）")
        if unread:
            said += f"；另有 {unread} 份没读出内容"
        return said


# ---------------------------------------------------------------- 拖进来的是什么

def expand_paths(paths) -> tuple[list[str], str]:
    """把拖进框里的东西摊平成文件清单。返回 (文件路径, 一句中文说明)。

    拖文件夹进来是常事（「订单云文件夹」整个拖过来）。文件夹按客户资料源那套口径扫
    （`bll.sources.scanner.scan_folder`：跳过临时文件、认不出格式的不收），
    **扫到的上限与跳过词表都在 config/sources.yaml**，不在这里写死（铁律 4）。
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
            notes.append(f"文件夹「{p.name}」里收进 {len(found)} 份单据"
                         + (f"（{result.truncated.strip()}）" if result.truncated else ""))
        else:
            out.append(str(p))
    return out, "；".join(notes)


# ---------------------------------------------------------------- 读一个框

def read_box(paths, *, label: str = "") -> Box:
    """把一批路径读成一个框。**只读不写**，任何一份文件读崩都不拖垮整框。"""
    box = Box(label=label)
    seen: set[str] = set()
    for raw in paths or []:
        path = Path(str(raw))
        key = str(path).lower()
        if key in seen:
            continue                     # 同一份文件拖两次只算一次
        seen.add(key)
        try:
            read_into(box, path)
        except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
            import sys

            print(f"[check.box] 读 {path} 出错: {exc!r}", file=sys.stderr, flush=True)
            box.files.append(BoxFile(
                path=str(path), fmt="", doc_kind="",
                note="读这份文件时出错了；请确认它没被别的程序占用、也没有损坏。"))

    # 同一个框里同时有「带价料单」和「提料分单」是常事——分单就是带价版删掉单价列
    # 做出来的，**同一批玻璃两种写法**。两份一起算，这一框的片数与面积直接翻倍。
    # 判据与去重口径与 `from_db.dedupe_material_views` 同一份（按玻璃编号集合判，
    # 不同楼栋的几份料单不会被误删）。
    from bll.check.from_db import dedupe_material_views

    box.material_lists, box.dropped_views = dedupe_material_views(box.material_lists)
    return box


def read_into(box: Box, path: Path) -> None:
    """读一份文件并挂进框里。认不出、读不出的照样登在 `box.files` 上并说清原因。"""
    if not path.is_file():
        box.files.append(BoxFile(path=str(path), note="找不到这个文件（是不是被移走了）。"))
        return

    fmt = detect_format(path)
    if path.suffix.lower() == ".dxf":
        fmt = "dxf"

    if fmt in ("xls", "xlsx"):
        _read_sheet(box, path, fmt)
    elif fmt == "pdf_text":
        _read_pdf_text(box, path, fmt)
    elif fmt in ("dwg", "dxf"):
        _read_drawing(box, path, fmt)
    elif fmt == "docx":
        _read_docx(box, path, fmt)
    elif fmt in ("pdf_scan", "image"):
        # 扫描件与手绘照片：只留一张预览，**不假装读出了内容**（CLAUDE.md 实测结论）。
        # 说辞与导入链路共用一份（readout.skip_reason），免得两处说法不一致。
        from bll.drawings import open_any_drawing

        box.drawings.append(open_any_drawing(path))
        box.files.append(BoxFile(
            path=str(path), fmt=fmt, doc_kind="drawing", read=False,
            note=readout.skip_reason(fmt, registered=False)
            + "要把上面的内容录进来，去格式页做「识别 + 逐格人工核对」。"))
    else:
        box.files.append(BoxFile(path=str(path), fmt=fmt,
                                 note=readout.skip_reason(fmt, registered=False)))


def _read_sheet(box: Box, path: Path, fmt: str) -> None:
    """xls / xlsx：合同还是料单**看内容判**，与导入链路同一个判据。"""
    from bll.sources.importer import _sniff_xls  # noqa: PLC2701 - 同仓，共用同一套判据

    kind, parsed = _sniff_xls(path, classify_doc_kind(path.name))
    if kind == "contract":
        box.contracts.append(parsed)
        note = (f"合同「{parsed.contract_no or '未提供合同号'}」，"
                f"客户 {parsed.customer or '未提供'}，价档 {len(parsed.price_rows)} 行")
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
            note += "　注意：" + "；".join(parsed.warnings)
        box.files.append(BoxFile(path=str(path), fmt=fmt, doc_kind="material_list",
                                 read=True, note=note))
        return
    box.files.append(BoxFile(
        path=str(path), fmt=fmt,
        note="这份表格里既没读出合同价档、也没读出料单明细，没法参与核对。"))


def _read_pdf_text(box: Box, path: Path, fmt: str) -> None:
    """文字版 PDF：先看是不是合同（看抬头不看文件名），再试任务单，都不是就当图纸读文字。"""
    from bll.parsers.pdf_contract import is_contract_pdf, parse_contract_pdf

    if is_contract_pdf(path):
        contract = parse_contract_pdf(path)
        box.contracts.append(contract)
        note = (f"合同「{contract.contract_no or '未提供合同号'}」，"
                f"客户 {contract.customer or '未提供'}，价档 {len(contract.price_rows)} 行")
        n = _attach_contract_pieces(box, path, fmt)
        if n:
            note += f"，逐片明细 {n} 行"
        box.files.append(BoxFile(path=str(path), fmt=fmt, doc_kind="contract",
                                 read=True, note=note + "。"))
        return

    from bll.parsers.pdf_task_sheet import parse_task_sheets

    sheets = parse_task_sheets(path)
    if sheets:
        box.task_sheets.extend(sheets)
        n = sum(len(t.lines) for t in sheets)
        box.files.append(BoxFile(
            path=str(path), fmt=fmt, doc_kind="task_sheet", read=True,
            note=f"生产任务单 {len(sheets)} 张，共 {n} 行明细。"))
        return

    # 既不是合同也不是任务单的文字版 PDF（图纸、说明、报价单…）：读文字，参与图号比对。
    # **不硬塞给某个解析器**——塞出来的是假数据，比读不出糟得多。
    _read_drawing(box, path, fmt)


def _read_drawing(box: Box, path: Path, fmt: str) -> None:
    from bll.drawings import open_any_drawing

    doc = open_any_drawing(path)
    box.drawings.append(doc)
    box.files.append(BoxFile(
        path=str(path), fmt=fmt, doc_kind="drawing",
        read=bool(getattr(doc, "readable", False)),
        note=str(getattr(doc, "note", "") or "")))


def _read_docx(box: Box, path: Path, fmt: str) -> None:
    from bll.parsers.docx_io import docx_full_text

    try:
        text = docx_full_text(path)
    except Exception:  # noqa: BLE001 - 读不了就按读不出处理，不抛
        text = ""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        box.files.append(BoxFile(
            path=str(path), fmt=fmt,
            note="这份 Word 里没读出文字（可能整页是图片），没法参与核对。"
                 "如果这是料单，请让对方给 Excel 版（.xls/.xlsx）。"))
        return
    box.texts.extend(lines)
    box.files.append(BoxFile(
        path=str(path), fmt=fmt, doc_kind="text", read=True,
        note=f"读出 {len(text)} 字文字（只参与图号与文字比对；"
             "Word 里的表格结构读不出明细，要对明细请要 Excel 版）。"))


def _attach_contract_pieces(box: Box, path: Path, fmt: str) -> int:
    """合同表体是**逐片明细**时，把明细也收成料单（口径同 `importer.save_contract_pieces`）。

    厂里自己开的加工承揽合同表体一行一片玻璃，明细就写在合同里；不收进来，
    「合同 × 料单」这一框就只剩几行价档，逐片比对一行都对不上。
    """
    try:
        if fmt.startswith("pdf"):
            from bll.parsers.pdf_contract import parse_material_list_pdf

            ml = parse_material_list_pdf(path)
        else:
            from bll.parsers.xls_material import parse_material_list

            ml = parse_material_list(path)
    except Exception:  # noqa: BLE001 - 合同本身已经读到了，明细读不出不该整份作废
        return 0
    n = sum(len(s.lines) for s in ml.sheets)
    if n:
        box.material_lists.append(ml)
    return n


# ---------------------------------------------------------------- 跑一次按框核对

def run_box_check(boxes: list[Box], rules_cfg: dict | None = None):
    """所有框一起跑一次核对。返回 `schemas.order.CheckReport`。

    两段并起来（**都不落库**）：
    - 现有十一条规则：把各框的单据并成一个 CheckContext 照跑，一条都不重写；
    - 跨框比对：框 1 对框 2 逐片、合计、图号、抬头（`bll/check/cross_box.py`）。
    """
    from bll.check.cross_box import compare_boxes
    from bll.check.engine import CheckContext, run_checks, summarize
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
    ctx = CheckContext(
        contract=contracts[0] if contracts else None,
        material_lists=merged,
        task_sheets=[ts for b in boxes for ts in b.task_sheets],
        drawings=[d for b in boxes for d in b.drawings])
    report = run_checks(ctx, cfg)
    findings = list(report.findings)
    checked = list(report.checked_rules)

    if len(contracts) > 1:
        # 现有合同规则一次只认一份合同。**如实说另外几份没参与**，
        # 别让人以为三份合同都按规则查过了（铁律 3）。
        from schemas.order import CheckFinding

        findings.append(CheckFinding(
            rule_id="contract-vs-material", severity="info",
            message=f"这几个框里一共有 {len(contracts)} 份合同，"
                    f"「合同与料单对账」这条规则一次只对一份（本次对的是"
                    f"「{contracts[0].contract_no or contracts[0].source_file or '第一份'}」），"
                    "其余几份只参与了框与框之间的比对。",
            actual="未提供", where="按框核对"))

    cross_findings, cross_checked = compare_boxes(boxes, cfg)
    findings.extend(cross_findings)
    checked.extend(cross_checked)

    # 错误排前面（口径同核对页读库那条 SQL 的 ORDER BY）：按框比对的发现接在引擎发现
    # 后面，不排一下的话「合计面积差 15000㎡」这种错误会排在一屏「未提供」说明之后。
    # 用 sorted 保持同级内的原顺序（规则注册表顺序，rescale-gate 置顶那条口径不破）。
    order = {"error": 0, "warning": 1, "info": 2}
    findings = sorted(findings, key=lambda f: order.get(f.severity, 3))

    summary, passed = summarize(findings, checked)
    return CheckReport(findings=findings, checked_rules=checked,
                       passed=passed, summary=summary)


def describe_boxes(boxes: list[Box]) -> str:
    """这一次拿哪几个框跑的。跟 `from_db.describe_inputs` 同一个用途：
    「没查出问题」很可能只是没喂进去，输入清单必须摆出来。"""
    bits = [f"{b.label or '框'}：{b.summary_text()}" for b in boxes if b.files]
    if not bits:
        return "所有核对框都是空的。"
    return "；".join(bits) + "。"
