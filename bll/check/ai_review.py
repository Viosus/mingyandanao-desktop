"""AI 先看文件、理解语义，遇到数字交给模块算（2026-09-16 用户拍板）。

用户原话：「ai 先看文件、理解语义，遇到数字内容分配给模块去做。」
在此之前核对页是零 AI（2026-09-11「能用模块用模块」）——十一条业务规则 + 五条跨框
规则 + 通用表格比对，全是确定性的。它们算数算得准，但**认不出内容**：列叫「高度」
还是「玻璃高」、这份表是料单还是报价单、「钢化打 3C 标」和「3C 认证钢化」是不是一回事，
规则只会按字面比，认不出就报「对不上」或「读不出」。这一层补的就是这件事。

分工（这是本模块的全部要点）
--------------------------
1. **模块先把文件摊成文字**（`render_boxes`）：表格给原始格子（截前若干行）、PDF 与
   Word 给正文、图纸给图上的文字。扫描件与图片**不给模型看**（2026-08-27 实测视觉识别
   不可用，口径不动），如实写「模块读不出、AI 也没看」。
2. **AI 看文字、只做语义判断**（`understand`）：这份是什么单据、哪张表是逐片明细、
   哪一列是编号 / 宽 / 高 / 数量 / 单价，两份单据的文字字段（加工要求、配置、备注）
   是不是一个意思。它**一个数都不算**：提示词禁算，代码层再守一道——它的意见里出现的
   数字必须能在给它看的原文里逐字找到，找不到整条丢掉并说明（铁律 2 / 3）。
   **2026-12-14 起它可以算**（用户：「核对ai如果算数的准确率高，那就可以算，模型自己算的数更能进入整体理解」；
   同日量过：这一档模型、不开思考，120 道核对里常见的算术题全对）：用到自己算的数的那一条要带算式（notes 里
   `{"text", "calc"}`），程序把每个算式重算一遍、算式里的数要是原文里有的（`_check_calcs`），对不上整条丢掉——
   算得准不等于挑对了数，程序核的是这一半。面积、金额、单价、价档、片数照旧由模块按厂里的口径核，提示词里不许它核。
5. **核对员再查一趟**（2026-12-14 起试，`bll/check/agent.py`）：上面几步做完，把程序写进报告的、初看写下的意见、
   用户的核对要求交给模型，让它自己用工具（放大看图、读全表、找字、算数）去查，查什么、查多深、最后说什么由它定
   （用户：「我觉得死板是明言大脑最大的问题，其实稍微贵一点没问题，能每次解决不一样的问题更重要」）。
   它交的结论代替初看那一步的 notes；它没成时退回 notes。数字闸门照旧。开关与上限在 `ai_review` 段的 `agent*` 那几格。
3. **模块按 AI 的认法算数**（`apply_mapping` → `from_files.run_box_check`）：AI 说
   「这张表是料单、编号在『编号』列、宽在『玻璃宽』列」，模块就照这个映射把格子读成
   料单行，然后**现有的规则原样跑**——面积、价档、片数、重复编号全由规则算。映射先过
   确定性校验（列名要真的在表头里、数字列要真的是数字），过不了就不照做并说为什么。
4. **AI 不能推翻模块读出来的东西**：模块自己认出的料单 / 合同 / 任务单一行不动；AI 只能
   给模块**没认出来**的表补认法，认法不一致时**说一句**（info 级）。规则 > AI（铁律 1）：
   AI 判错一次是报告里多一条发现，规则判错一次是放错单。

产出
----
AI 的语义意见成为 `CheckFinding`（rule_id `ai-semantic` / `ai-mapping`），级别缺省
differ → 提醒、其余 → 说明（`config/check_rules.yaml` 的 `ai_review` 段，铁律 4；代码层有
同样的缺省——升级机器读不到那一段也不会变成错误）。报告与分区认 AI 的发现**按 rule_id 的
`ai-` 前缀**（`present.bucket_of`），不靠正文里的字。
AI 认表的经过（照做了哪些、拒了哪些、模型是哪个）以中文写进 `AiCheckResult.notes`，
只交给对话里的模型（`bll/ai/file_tools.check_files`）；AI 这一步没成（没配模型、mock、超时）
时规则照跑，`error` 里是原因。
2026-10-15 用户：界面上不说 AI 怎么干的活、不留提醒（铁律 12 延伸）——每条发现开头的
「AI 看出来的，需人工核实：」、计数后面的「AI 的判断，需人工核实」、核对页那块
「AI 核对（模型 X）：AI 看了…」（`describe_lines`）都删了，发现正文照留。

不做的
------
- 不落库、不上云、不归档（同按框核对）；不写词典（词条提议留给下一步）。
- 不给模型看整表：默认每张表前 120 行——它要理解的是「这是什么、哪列是哪列」，
  算数的是模块，模块读的是全表。
- 不叫视觉模型。
- 纯 bll 零 Qt。`from_files.py` / `cross_box.py` **不许反过来 import 本模块**
  ——那两份有「零 AI」的源码扫描测试锁着：模块层仍零 AI。拖进框自动跑那条路 2026-09-27 起由核对页
  按 `bll/ai/availability.llm_available()` 选路，模型可用就走本模块（用户拍板「放进框就自动跑 AI」），
  不可用退回纯模块（2026-10-15 起界面上不再说走没走 AI）——选路在页面，不在这两份模块里。
"""

from __future__ import annotations

import copy
import json
import os
import re
import sys
import unicodedata
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

from bll.parsers.extra_rows import fee_like
from schemas.order import (
    CheckFinding,
    CheckReport,
    CheckTally,
    MaterialLine,
    MaterialList,
    MaterialSheet,
)

RULE_AI_SEMANTIC = "ai-semantic"
RULE_AI_MAPPING = "ai-mapping"

#: `config/check_rules.yaml` 的 `ai_review` 段读不到时的缺省（升级机器上那份 YAML
#: 是装机那天铺的，新增的段一行都读不到——2026-09-15 放行前审那条教训）。
_DEFAULTS: dict = {
    "enabled": True,
    "max_rows_per_table": 120,
    "max_cols_per_table": 30,
    "max_chars_per_file": 12000,
    "severity_differ": "warning",
    "severity_other": "info",
    # **思考链缺省关掉**（2026-09-17 用户报「ai核对功能没有正常运作」的根因之一）。
    # 实跑取证：冠鲁「合同 + 带价料单」摊出来约 1.5 万字，走 qwen3.8-max 带思考链，
    # **每一次都是 120.1 秒 ReadTimeout**，界面只留一句「模型响应超时」、
    # ai-* 发现 0 条。CLAUDE.md 2026-09-16 已经量过同一件事：同一份合同
    # 216.9 秒 → 关掉之后 9.5 秒，三行明细逐格相同。格式页那一批当天就改了
    # （`config/formats.yaml` 的 `model.thinking`），**AI 核对这条路漏了**。
    # 这一步做的是「这是什么单据、哪一列是哪一列、两句话是不是一个意思」，
    # 照着文本认，不需要它想。真要开就在 YAML 里写 true。
    "thinking": False,
    # 核对员（`bll/check/agent.py`，2026-12-14 起试）：初看、模块算完之后让模型自己用工具再查一趟。
    # 到了轮数 / 看图次数 / 秒数的上限不硬断，让它照已经查到的下结论。这一趟要它想，思考缺省开
    "agent": True,
    "agent_max_rounds": 16,
    "agent_max_looks": 12,
    "agent_max_seconds": 300,
    "agent_thinking": True,
}

DOC_KINDS = ("contract", "material_list", "task_sheet", "order", "quote", "drawing", "other")
DOC_KIND_ZH = {
    "contract": "合同", "material_list": "料单", "task_sheet": "生产任务单", "order": "订单",
    "quote": "报价单", "drawing": "图纸", "other": "其他", "table": "普通表格",
    "text": "文字稿", "": "认不出",
    # 五局订单包（2026-12，zr 接单侧）
    "procure_plan": "批次采购计划表", "glass_takeoff": "玻璃提料单",
}
TABLE_ROLES = ("piece_list", "price_tiers", "other")
COLUMN_ROLES = ("glass_no", "width_mm", "height_mm", "qty", "piece_area_m2", "total_area_m2",
                "unit_price", "amount", "product_config", "drawing_no", "frame_drawing_no",
                "remark")
NUMERIC_ROLES = frozenset({"width_mm", "height_mm", "qty", "piece_area_m2", "total_area_m2",
                           "unit_price", "amount"})
_REQUIRED_ROLES = ("glass_no", "width_mm", "height_mm")
ROLE_ZH = {
    "glass_no": "玻璃编号", "width_mm": "宽", "height_mm": "高", "qty": "数量",
    "piece_area_m2": "单件面积", "total_area_m2": "总面积", "unit_price": "单价",
    "amount": "金额", "product_config": "玻璃配置", "drawing_no": "加工图编号",
    "frame_drawing_no": "副框图编号", "remark": "备注",
}
VERDICTS = ("same", "broader", "narrower", "differ")
VERDICT_ZH = {
    "same": "是一个意思", "broader": "更笼统", "narrower": "更具体", "differ": "不是一回事",
}

#: 数字列校验：非空格子里至少这么大比例能解析成数字，才信 AI 说的「这一列是宽/高/数量」
_MIN_NUMERIC_SHARE = 0.6
#: 找表头最多往下看几行
_HEADER_SCAN = 40
_TOTAL_WORDS = ("合计", "总计", "小计")
#: 表体到这儿就完了（原料单读取器 `xls_material._parse_sheet`「见技术要求即停」；Excel 那条路 2026-12-15 起由模型说「表到这里结束」）：下面是设计 / 校对 / 日期那几行，
#: 日期「2026.07.27」落在宽那一列，四行的小表就过不了「六成是数」（2026-12-15 冠鲁料单第 4 张）
_END_WORDS = ("技术要求",)
_GROUP_PREFIX = "产品名称"
_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
_CELL_NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")
_WS_RE = re.compile(r"[\s　]+")

_PROMPT_PATH = Path(__file__).resolve().parents[2] / "config" / "prompt_check_ai.md"
_FALLBACK_PROMPT = (
    "你只做语义判断：认出每份文件是什么单据、表格里哪一列是哪一样、两份单据的文字是不是"
    "一个意思。输出里的数字要么是原文里逐字有的，要么在 notes 那一条的 calc 里写出算式（系统重算）；"
    "面积、金额、单价、片数不核。只输出一个 JSON 对象，"
    "键为 files / pairs / tasks / notes。认不出就写认不出，不要猜。"
)


# ---------------------------------------------------------------- 给模型看的东西

@dataclass
class TableView:
    """一张工作表给模型看的样子：原始格子（截过），以及原表有多大。"""

    sheet: str = ""
    grid: list[list[str]] = field(default_factory=list)
    total_rows: int = 0
    total_cols: int = 0
    note: str = ""


@dataclass
class FileView:
    """框里一份文件给模型看的样子。`index` 从 1 起，模型就用它指代文件。"""

    index: int
    box: str
    path: str
    name: str
    module_kind: str = ""          # 模块判成什么（BoxFile.doc_kind）
    module_note: str = ""
    tables: list[TableView] = field(default_factory=list)
    text: str = ""
    note: str = ""                 # 截了多少、为什么没给模型看
    #: 叠图比过的两张图纸之一（`render_boxes`）：知识层按「单据：图纸」挑规则时算上它（抄出来的图片模块判成文字或表格）
    drawing_pair: bool = False
    #: 被查那一张身上挂的叠图事实（`picture_diff._facts_of`），「改了图版本没跟着换」照它判（`_revision_findings`）
    pair_facts: list = field(default_factory=list)

    def all_text(self) -> str:
        """给模型看过的全部文字（数字闸门拿它查「这个数原文里有没有」）。"""
        parts = [self.text]
        for t in self.tables:
            parts.extend("\t".join(str(c) for c in row) for row in t.grid)
        return "\n".join(p for p in parts if p)


@dataclass
class AiCheckResult:
    """一次 AI 核对的产出。`report` 永远有（AI 没成时是模块自己跑的那份）。"""

    boxes: list
    report: CheckReport | None
    views: list[FileView] = field(default_factory=list)
    understanding: dict = field(default_factory=dict)
    ai_findings: list[CheckFinding] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    model: str = ""
    ok: bool = False
    error: str = ""
    # 原先这里有个 `describe_lines()`：给核对页那块「AI 核对（模型 X）：AI 看了 N 份文件…」
    # 拼几行话。2026-10-15 那块整个撤了（界面上不说 AI 怎么干的活），方法随之删了。


def dedupe_notes(notes) -> list[str]:
    """同一句话说了几遍就收成一句，后面缀上「（N 处）」。**保持原序，一句都不丢。**

    2026-09-17 真跑冠鲁那一对文件取证：12 条 notes 里，
    「文件 2…模块已经按料单读出，AI 给的列映射没用上」重复 **5 遍**（料单 5 张分表各一次）、
    「AI 要求把文件 1 与文件 2 按列对齐再比…没做」也重复 **5 遍**——
    真正要看的那句「AI 语义比对：比了 4 处文字…」被顶到最后一行。
    AI 的输出这一轮刚有了自己的地方（用户「没有一个地方专门贴 ai 的输出」），
    第一眼就是同一句话刷十行，等于白给。

    **只按逐字相同收**，不做归并、不改措辞——两句话像不像是一回事不由这里判（铁律 3）。
    """
    seen: dict[str, int] = {}
    order: list[str] = []
    for n in notes or []:
        text = str(n or "").strip()
        if not text:
            continue
        if text not in seen:
            order.append(text)
        seen[text] = seen.get(text, 0) + 1
    return [t if seen[t] == 1 else f"{t}（{seen[t]} 处）" for t in order]


def agent_settings(cfg: dict | None) -> tuple[bool, float]:
    """核对员开没开、最长几秒（核对进度估时间用，`orchestrate._tracker`）。"""
    p = _params(cfg)
    return bool(p.get("enabled", True)) and bool(p.get("agent")), float(p.get("agent_max_seconds") or 0)


def _params(cfg: dict | None) -> dict:
    section = ((cfg or {}).get("ai_review") or {})
    out = dict(_DEFAULTS)
    for k in _DEFAULTS:
        if isinstance(section, dict) and section.get(k) is not None:
            out[k] = section[k]
    return out


def render_boxes(boxes, cfg: dict | None = None, *, should_stop=None) -> list[FileView]:
    """把各框里的文件摊成模型能看的文字。**只读，不改框里的任何东西。**

    两个框里叠得上的两张图纸（2026-12-14，`bll/check/picture_diff`）：哪儿不一样由程序叠图逐处比，模型**不拿两份抄字比**
    ——同一张图抄两遍就有出入（两张图那里都写着「背侧」，一张抄成「丝印」一张抄成「单面」，模型报「措辞对不上」，同日真跑）。
    模型看的是程序比出来的事实（`from_files.picture_facts`）+ 被查那一张抄出来的字，照随包规则
    （`config/prompt_knowledge_check.md`）写要留意的事：只改了数字图没动、改了图版本没换、图上本来就缺的。
    范本那一张的抄字不给（除了程序列出的那几处两张一样，给两份只多一份抄错的机会）。"""
    p = _params(cfg)
    shown, hidden = _picture_sides(boxes, cfg, should_stop)
    views: list[FileView] = []
    for box in boxes:
        for bf in getattr(box, "files", []) or []:
            v = FileView(index=len(views) + 1, box=str(getattr(box, "label", "") or "核对框"),
                         path=str(bf.path), name=str(bf.name or Path(str(bf.path)).name),
                         module_kind=str(bf.doc_kind or ""), module_note=str(bf.note or ""))
            key = os.path.normcase(os.path.abspath(str(bf.path)))
            if key in hidden and key not in shown:
                # 只进提示词（「注意：」那一行），不上屏
                v.note = hidden[key]
                v.drawing_pair = True
            else:
                _fill_view(v, box, bf, p)
                if key in shown:
                    v.drawing_pair = True
                    v.pair_facts = shown[key]
                    lines = [str(x) for f in shown[key] for x in f.get("lines") or []]
                    if lines:
                        v.text = (v.text + "\n\n" if v.text else "") + "\n".join(lines)
            views.append(v)
    return views


def _picture_sides(boxes, cfg: dict | None, should_stop) -> tuple[dict, dict]:
    """叠图比过的那几对 → (被查那一张: 接在它抄字后面的事实, 范本那一张: 为什么不给它的抄字)。键是归一过的路径。
    不像同一张图的那一对（`spotwise` 假）两张都照旧给抄字，事实接在被查那一张后面。比不出来照旧两张都给。"""
    try:
        from bll.check.from_files import picture_facts

        facts = picture_facts(boxes, cfg, should_stop=should_stop)
    except Exception as exc:  # noqa: BLE001 - 比不出来照旧把抄字给模型看
        print(f"[ai_review] 图纸叠图比对出错: {exc!r}", file=sys.stderr, flush=True)
        facts = []
    shown: dict[str, list[dict]] = {}
    hidden: dict[str, str] = {}
    for f in facts:
        a = os.path.normcase(os.path.abspath(str(f.get("a") or "")))
        b = os.path.normcase(os.path.abspath(str(f.get("b") or "")))
        shown.setdefault(b, []).append(f)
        if f.get("spotwise"):
            hidden.setdefault(a, f"与{f.get('b_label') or '另一个框里的图'}是同一张图，程序已经叠起来逐处比过"
                                 "（比出来的写在那一份下面）；这一份抄出来的字不给你看。")
        else:
            shown.setdefault(a, [])
    return shown, hidden


#: 核对框登记的档名 → 交给 `read_grids` 的读法（网页表格改名的假 xls、Excel 2003 XML 表格，2026-11-04：
#: 原先按后缀交，假 xls 交给 xlrd 当场读不出，AI 核对看到的是「这份表格没读出格子」）
_GRID_FMT = {"xls": "xls", "xlsx": "xlsx", "csv": "csv", "xls_html": "html", "xml_sheet": "xmlss"}


def _fill_view(v: FileView, box, bf, p: dict) -> None:
    fmt = str(getattr(bf, "fmt", "") or "")
    max_rows = int(p["max_rows_per_table"])
    max_cols = int(p["max_cols_per_table"])
    max_chars = int(p["max_chars_per_file"])
    suffix = Path(v.path).suffix.lower()
    if fmt in _GRID_FMT or (not fmt and suffix in (".xls", ".xlsx", ".xlsm", ".csv")):
        from bll.check.table_read import read_grids

        for name, grid, n_rows, n_cols in read_grids(v.path, max_rows=max_rows,
                                                     max_cols=max_cols, fmt=_GRID_FMT.get(fmt, "")):
            note = ""
            if n_rows > max_rows or n_cols > max_cols:
                note = (f"原表 {n_rows} 行 {n_cols} 列，只给模型看了前 {min(n_rows, max_rows)} 行"
                        f" {min(n_cols, max_cols)} 列（模块读的是全表）")
            v.tables.append(TableView(sheet=str(name), grid=grid, total_rows=n_rows,
                                      total_cols=n_cols, note=note))
        if not v.tables:
            v.note = "这份表格没读出格子。"
        return
    if fmt in ("pdf_scan", "image"):
        # 2026-09-23 起扫描件与图片由 `from_files._read_visual` 先让视觉模型逐字抄成文字
        # （用户「什么格式都要读内容，至于是图还是文字，都要读」），抄出来的字挂在
        # `BoxFile.text` 上，这里给模型看的就是那一份；没抄出来的照旧说 AI 也没看。
        text = str(getattr(bf, "text", "") or "")
        if not text.strip():
            v.note = "扫描件或图片：视觉模型没抄出文字，AI 也没看。"
            return
        # 只进提示词（`render_prompt_text` 的「注意：」那一行），不上屏
        v.note = "扫描件或图片：下面的文字是从图上抄下来的，不是原件里的电子文字。"
        if len(text) > max_chars:
            v.note += f"　正文 {len(text)} 字，只给模型看了前 {max_chars} 字"
            text = text[:max_chars]
        v.text = text
        _grid_views(v, getattr(bf, "grids", None), max_rows, max_cols)
        return
    drawing = next((d for d in (getattr(box, "drawings", []) or [])
                    if str(getattr(d, "path", "")) == v.path), None)
    own = str(getattr(bf, "text", "") or "")
    if not own.strip() and drawing is not None and getattr(drawing, "digest", None):
        # 图纸：程序整理的玻璃清单在前、图上散着的文字在后（同整理页 `content._read_drawing` 的排法：
        # 文字超长被截的是尾巴，而比对最要紧的正是清单那几行）
        texts = [str(t) for t in (getattr(drawing, "texts", []) or []) if str(t).strip()]
        own = "\n".join(drawing.digest)
        if texts:
            own += "\n\n【图上的文字（散着的标注，按读到的顺序）】\n" + "\n".join(texts)
    if own.strip() or getattr(bf, "grids", None):
        # 2026-11-04 起读文件那一步把整理页读出来的那一份挂在 `BoxFile` 上（Word 的段落与表、PDF 的文字层与按版面划的表、
        # txt / json / RTF 的全文、图纸整理好的清单）：给模型看的就是它，不再各格式另读一遍——原先 .doc、txt、json、RTF
        # 走到下面那一支，什么都读不到，AI 核对对它们一片空白
        if len(own) > max_chars:
            v.note = f"正文 {len(own)} 字，只给模型看了前 {max_chars} 字"
            own = own[:max_chars]
        v.text = own
        _grid_views(v, getattr(bf, "grids", None), max_rows, max_cols)
        if not v.text.strip() and not v.tables:
            v.note = v.note or "这份文件没读出可给模型看的文字。"
        return
    text = ""
    head_of = None
    if fmt == "docx" or suffix == ".docx":
        try:
            from bll.parsers.docx_io import docx_full_text

            text = docx_full_text(Path(v.path))
        except Exception:       # noqa: BLE001 - 读不出就按没文字处理
            text = ""
    else:
        # 框里读图那一步读过的（图纸、图纸 PDF、说明类 PDF）**直接用它读出的文字**，不再打开一遍
        doc = next((d for d in (getattr(box, "drawings", []) or [])
                    if str(getattr(d, "path", "")) == v.path), None)
        if doc is None and (fmt.startswith("pdf") or suffix == ".pdf"):
            # 合同 / 任务单 PDF：框里只留了解析出的单据，没留正文。用 pdfium 抽、**抽够
            # max_chars 就停**（2026-10-04 实测：原先整份交给 pdfplumber 逐页抽，380 页的任务单
            # 35 秒、+0.9GB，而模型只看前 1.2 万字）。
            text, total, read_pages = _pdf_head_text(v.path, max_chars)
            if read_pages < total:
                head_of = (total, read_pages)
        else:
            text = "\n".join(str(t) for t in (getattr(doc, "texts", []) or []) if str(t).strip())
    if not text.strip():
        v.note = v.note or "这份文件没读出可给模型看的文字。"
        return
    if head_of is not None:
        # 后面几页根本没抽，说不出全文多少字——按页数说
        text = text[:max_chars]
        v.note = f"共 {head_of[0]} 页，只给模型看了前 {head_of[1]} 页里的 {len(text)} 字"
    elif len(text) > max_chars:
        v.note = f"正文 {len(text)} 字，只给模型看了前 {max_chars} 字"
        text = text[:max_chars]
    v.text = text


def _grid_views(v: FileView, grids, max_rows: int, max_cols: int) -> None:
    """读文件那一步读出来的表（`BoxFile.grids`）→ 给模型看的几张表，截到行列上限（模块读的仍是整张，见 `apply_mapping`）。"""
    for name, grid in grids or []:
        rows = [list(r) for r in grid or []]
        n_rows = len(rows)
        n_cols = max((len(r) for r in rows), default=0)
        note = ""
        if n_rows > max_rows or n_cols > max_cols:
            note = (f"原表 {n_rows} 行 {n_cols} 列，只给模型看了前 {min(n_rows, max_rows)} 行"
                    f" {min(n_cols, max_cols)} 列（模块读的是全表）")
        v.tables.append(TableView(sheet=str(name), grid=[r[:max_cols] for r in rows[:max_rows]],
                                  total_rows=n_rows, total_cols=n_cols, note=note))


def _pdf_head_text(path: str, max_chars: int) -> tuple[str, int, int]:
    """PDF 正文的前 `max_chars` 字（pdfium，抽够就停）。返回 (文字, 总页数, 抽了几页)。读不了返回空文字。

    行的整理与读图那条（`drawings._open_pdf_text`）一样：去空行；行尾断字记号 U+FFFE 在 `_pdf_text_pages` 里已经换回「-」
    （`content.page_text`，2026-12-14 收成一处）。
    """
    try:
        from bll.drawings import _drawing_text_max_pages  # noqa: PLC2701 - 同仓，共用同一个页数上限
        from bll.formats.content import _pdf_text_pages  # noqa: PLC2701

        pages, total, why = _pdf_text_pages(Path(path), _drawing_text_max_pages(),
                                            max_chars=max(1, int(max_chars)) + 1)
    except Exception as exc:  # noqa: BLE001 - 读不出就按没文字处理
        print(f"[ai_review] 读 PDF 正文失败 {Path(path).name}: {exc!r}", file=sys.stderr, flush=True)
        return "", 0, 0
    if why:
        return "", total, 0
    lines = [ln.strip() for _i, t in pages for ln in t.splitlines() if ln.strip()]
    return "\n".join(lines), total, len(pages)


def render_prompt_text(views: list[FileView]) -> str:
    """模型收到的那段用户消息。行号 `r3:` 是格子的物理行号，模型用它指表头在哪一行。"""
    out: list[str] = []
    for v in views:
        out.append(f"【文件 {v.index}】{v.box} / {v.name}")
        out.append(f"模块判成：{DOC_KIND_ZH.get(v.module_kind, v.module_kind or '认不出')}。"
                   f"模块说明：{v.module_note or '无'}")
        if v.note:
            out.append(f"注意：{v.note}")
        for t in v.tables:
            head = f"表「{t.sheet or '（无名）'}」（原表 {t.total_rows} 行 {t.total_cols} 列"
            head += f"；{t.note}）" if t.note else "）"
            out.append(head)
            for i, row in enumerate(t.grid, start=1):
                cells = [str(c) for c in row]
                while cells and not cells[-1].strip():
                    cells.pop()
                if not any(c.strip() for c in cells):
                    continue
                out.append(f"r{i}: " + "\t".join(cells))
        if v.text:
            out.append("正文：")
            out.append(v.text)
        out.append("")
    return "\n".join(out)


# ---------------------------------------------------------------- 让模型看

def _prompt() -> str:
    """提示词三级回落：用户配置目录 → 仓库 config → 内置一句话（同 chat_service）。

    2026-09-26 起查找顺序走 `bll.config.load_prompt_text`（只此一处），不再自己抄一份候选表。
    """
    try:
        from bll.config import load_prompt_text

        text, _where = load_prompt_text("prompt_check_ai.md")
        if text.strip():
            return text
    except Exception:           # noqa: BLE001 - data_root 读不到也不该让核对崩
        pass
    try:
        if _PROMPT_PATH.is_file():
            return _PROMPT_PATH.read_text(encoding="utf-8")
    except OSError:
        pass
    return _FALLBACK_PROMPT


def _knowledge_block(views: list[FileView]) -> tuple[str, str]:
    """规则与公司知识（2026-09-26 知识层，2026-09-30 规则并进来）：按框里认出的单据种类与原文里
    出现的客户词挑。返回 (接进 system 的那一段, 要说给人听的一句)。这条路没有数据库连接，读的是本机快照。"""
    try:
        from bll.knowledge.assemble import Context, assemble
        from bll.knowledge.knowledge_log import record

        kinds = tuple(dict.fromkeys([v.module_kind for v in views if v.module_kind]
                                    + (["drawing"] if any(v.drawing_pair for v in views) else [])))
        probe = "\n".join(v.all_text() for v in views)
        got = assemble(Context(feature="check", doc_kinds=kinds, text_probe=probe))
        record(feature="check", included=got.included, omitted=got.omitted, chars=got.chars,
               budget=got.budget, rules=got.rules, note=got.note, probe_hits=got.probe_hits)
        return got.text, got.note
    except Exception as exc:    # noqa: BLE001 - 知识层出错不该拦住核对
        print(f"[ai_check] 公司知识没接上: {exc!r}", file=sys.stderr, flush=True)
        return "", ""


#: 同样的文件、同样的提示词、同一个模型，这个程序这一趟开着时只问一次（2026-11-04）。
#: 核对要求（`bll/check/focus`）一改就重跑一趟，而 AI 看文件那一步与要求无关——不记的话每改一次要求都要多等十几秒到
#: 一分钟、多花一次钱。只记**成了的**（没成的下次照问）、只记真模型（测试塞假模型时不记）、最多 8 份；给出去的是复制件。
_UNDERSTAND_MEMO: "OrderedDict[str, tuple]" = OrderedDict()
_UNDERSTAND_MEMO_MAX = 8


def clear_understand_memo() -> None:
    """连核对员那一趟的备忘（`bll/check/agent`，同一个口径）、CAD 画成图的备忘（`cad_pages`，磁盘上那份不动）一起清。"""
    _UNDERSTAND_MEMO.clear()
    from bll.check import agent, cad_pages

    agent.clear_memo()
    cad_pages.clear_memo()


def understand(views: list[FileView], *, cfg: dict | None = None,
               llm_cfg: dict | None = None, chat_fn=None,
               progress=None, should_stop=None) -> tuple[dict | None, str, str]:
    """让模型看一遍。返回 (校验过的理解 | None, 用的模型名, 没成的中文原因)。

    `chat_fn` 留给测试塞假模型；缺省是 `bll.ai.llm_client.chat`。
    走对话分流的强模型档（核对是长难活，`bll/ai/router.py`）；分流配置读不到就用
    llm.yaml 的缺省模型。**不用 json_mode**：两家服务商对它的支持不一致，一旦拒收就是
    整次作废；靠提示词 + `extract_json_object`（能剥代码围栏）够用。
    """
    p = _params(cfg)
    if not p.get("enabled", True):
        return None, "", "AI 核对在 config/check_rules.yaml 的 ai_review 段被关掉了。"
    if llm_cfg is None:
        try:
            # **从 `llm_client` 模块上取，不直接 import `bll.config.load_llm_config`**（2026-09-27）：
            # tests/conftest.py 把 `llm_client.load_llm_config` 钉成带 mock 旗的真配置，
            # 直接走 bll.config 会绕过那面旗——离屏用例真的打到过模型。
            from bll.ai import llm_client

            llm_cfg = llm_client.load_llm_config()
        except Exception as exc:    # noqa: BLE001 - 配置坏了如实说
            print(f"[ai_check] 读模型配置失败: {exc!r}", file=sys.stderr, flush=True)
            return None, "", "读不到模型配置。"
    if llm_cfg.get("mock"):
        return None, "", "模型是演示（mock）模式，没有真的看文件。"

    from bll.ai.llm_client import LlmError, chat, extract_json_object

    fn = chat_fn or chat
    model = ""
    try:
        from bll.ai.router import pick_route

        model = pick_route("核对这几份单据", rounds=1, tools_used=("run_check",)).model
    except Exception:           # noqa: BLE001 - 分流读不到就用缺省模型
        model = ""
    shown = model or str(((llm_cfg.get("text") or {}).get("model")) or "")
    knowledge, knowledge_note = _knowledge_block(views)
    if knowledge_note:
        print(f"[ai_check] {knowledge_note}", file=sys.stderr, flush=True)
    system = _prompt() + (("\n\n" + knowledge) if knowledge else "")
    messages = [{"role": "system", "content": system},
                {"role": "user", "content": render_prompt_text(views)}]
    # **一律流式**（2026-09-17）。非流式时 `request.timeout_s` 的 120 秒是**整次生成的
    # 上限**，流式时它只是「两段回传之间最长多久没有回音」——同 CLAUDE.md 2026-09-16
    # 给看图那条记的机制。这一步的输入是整份单据摊平的一两万字，非流式必撞墙。
    # `progress` 是可选的进度回调（界面拿它往提示条上写字数），给了才走流式；
    # 没给也走流式，只是没人接那些增量。
    memo_key = ""
    if chat_fn is None:
        import hashlib

        memo_key = hashlib.sha256(json.dumps([messages, model, p.get("thinking"),
                                              str(((llm_cfg.get("text") or {}).get("base_url")) or "")],
                                             ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()
        hit = _UNDERSTAND_MEMO.get(memo_key)
        if hit is not None:
            _UNDERSTAND_MEMO.move_to_end(memo_key)
            return copy.deepcopy(hit[0]), hit[1], ""

    def _sink(chunk: str) -> None:
        if progress is not None:
            try:
                progress(str(chunk or ""))
            except Exception:       # noqa: BLE001 - 进度回调出错不该拖垮整次核对
                pass

    try:
        result = fn(messages, cfg=llm_cfg, temperature=0.0, model=model,
                    stream_cb=_sink, thinking=p.get("thinking"),
                    should_stop=should_stop)
    except LlmError as e:
        return None, shown, f"连模型没成：{e}"
    except Exception as e:      # noqa: BLE001 - 细节进日志，界面给人话（铁律 6）
        print(f"[ai_check] 调模型异常: {e!r}", file=sys.stderr, flush=True)
        return None, shown, "调模型时出错了。"
    raw = extract_json_object(str(getattr(result, "content", "") or ""))
    if raw is None:
        return None, shown, "模型返回的不是可解析的结构。"
    u, dropped = validate_understanding(raw, views)
    u["_dropped"] = dropped
    if memo_key and not (should_stop is not None and _asked(should_stop)):
        _UNDERSTAND_MEMO[memo_key] = (copy.deepcopy(u), shown)
        while len(_UNDERSTAND_MEMO) > _UNDERSTAND_MEMO_MAX:
            _UNDERSTAND_MEMO.popitem(last=False)
    return u, shown, ""


def _asked(should_stop) -> bool:
    try:
        return bool(should_stop())
    except Exception:       # noqa: BLE001 - 问不出就当没按停止
        return False


def _s(value) -> str:
    return str(value or "").strip() if not isinstance(value, (dict, list)) else ""


def _as_int(value) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _as_list(value) -> list:
    return value if isinstance(value, list) else []


def validate_understanding(raw: dict, views: list[FileView]) -> tuple[dict, list[str]]:
    """把模型的 JSON 收成固定形状。认不得的字段丢掉并记一句为什么，**不猜**。"""
    by_index = {v.index: v for v in views}
    u: dict = {"files": [], "pairs": [], "tasks": [], "notes": []}
    dropped: list[str] = []

    for f in _as_list(raw.get("files")):
        if not isinstance(f, dict):
            continue
        idx = _as_int(f.get("file"))
        if idx not in by_index:
            dropped.append(f"AI 提到了不存在的文件 {f.get('file')!r}，这一段没用")
            continue
        kind = _s(f.get("doc_kind"))
        if kind not in DOC_KINDS:
            if kind:
                dropped.append(f"文件 {idx}：AI 写的单据类型「{kind}」不在名册里，按「其他」算")
            kind = "other"
        # **只留下游真读的那几样**（2026-09-16 排查）：`why` 进「AI 认表」那条发现，
        # `tables` 给 `apply_mapping` 认列。原先还收 `customer` / `supplier` / `project`
        # 与 `text_fields`（提示词里要求「逐字抄的原文」，冠鲁那份加工要求 374 字），
        # 收下来之后**全仓没有一处读过**——白烧模型的输出 token，还让它在抄原文上
        # 分心；抬头那几格本来就由 `cross_box._head_diff` 确定性地比（铁律 1），
        # 文字原文由 `pairs` 的 `a_text` / `b_text` 带着，两处都不缺它。
        # 提示词里同批删掉了这四项，两边要一起改，别只改一边。
        # `revision`：图纸上版本、版次、修改记录、日期那几格照抄的字（2026-12-14，随包规则 check-drawing-pair 让它抄，
        # `_revision_findings` 读）
        entry = {"file": idx, "doc_kind": kind, "why": _s(f.get("why")), "tables": [],
                 "revision": _s(f.get("revision"))}
        for t in _as_list(f.get("tables")):
            if not isinstance(t, dict):
                continue
            role = _s(t.get("role")) or "other"
            if role not in TABLE_ROLES:
                role = "other"
            cols_raw = t.get("columns") if isinstance(t.get("columns"), dict) else {}
            cols = {k: _s(val) for k, val in cols_raw.items() if k in COLUMN_ROLES and _s(val)}
            entry["tables"].append({"sheet": _s(t.get("sheet")), "role": role,
                                    "header_row": _as_int(t.get("header_row")) or 0,
                                    "columns": cols})
        u["files"].append(entry)

    for pr in _as_list(raw.get("pairs")):
        if not isinstance(pr, dict):
            continue
        a, b = pr.get("a"), pr.get("b")
        if not (isinstance(a, dict) and isinstance(b, dict)):
            dropped.append("AI 的一条语义比对缺少两边的出处，丢掉")
            continue
        ia, ib = _as_int(a.get("file")), _as_int(b.get("file"))
        if ia not in by_index or ib not in by_index:
            dropped.append("AI 的一条语义比对指向不存在的文件，丢掉")
            continue
        if not (_s(pr.get("a_text")) and _s(pr.get("b_text"))):
            # 提示词写着「只有一边写了就不比」，模型照样交（2026-10-14 真 qwen 两轮都交了 2 条，
            # why 里自己写着「只有一边写了不比」）——不丢就成了第一节里两条「要核实」
            dropped.append("AI 的一条语义比对只有一边有原文，没比")
            continue
        verdict = _s(pr.get("verdict"))
        if verdict not in VERDICTS:
            dropped.append(f"AI 的一条语义比对结论「{verdict or '空'}」不在四种之内，按「认不出关系」算")
            verdict = "differ"
        u["pairs"].append({"a": {"file": ia, "field": _s(a.get("field"))},
                           "b": {"file": ib, "field": _s(b.get("field"))},
                           "a_text": _s(pr.get("a_text")), "b_text": _s(pr.get("b_text")),
                           "verdict": verdict, "why": _s(pr.get("why"))})

    for t in _as_list(raw.get("tasks")):
        if not isinstance(t, dict):
            continue
        if _s(t.get("task")) != "compare_tables":
            dropped.append(f"AI 要求的算法「{_s(t.get('task')) or '空'}」模块没有，没做")
            continue
        a, b = t.get("a"), t.get("b")
        if not (isinstance(a, dict) and isinstance(b, dict)):
            continue
        ia, ib = _as_int(a.get("file")), _as_int(b.get("file"))
        if ia not in by_index or ib not in by_index or not (_s(a.get("key")) and _s(b.get("key"))):
            dropped.append("AI 的一条对表任务缺文件或缺对齐列，没做")
            continue
        u["tasks"].append({"task": "compare_tables",
                           "a": {"file": ia, "sheet": _s(a.get("sheet")), "key": _s(a.get("key"))},
                           "b": {"file": ib, "sheet": _s(b.get("sheet")), "key": _s(b.get("key"))}})

    for n in _as_list(raw.get("notes")):
        if isinstance(n, dict):
            # 用到自己算的数的那一条带算式（2026-12-14 起许它算，见文件头第 2 条）
            text = _s(n.get("text"))
            calc = [_s(c) for c in _as_list(n.get("calc")) if _s(c)]
            if text:
                u["notes"].append({"text": text, "calc": calc} if calc else text)
        elif _s(n):
            u["notes"].append(_s(n))
    return u, dropped


# ---------------------------------------------------------------- 模块照 AI 的认法读表

def _compact(text) -> str:
    return _WS_RE.sub("", str(text or ""))


def _num(text) -> float | None:
    s = str(text or "").strip().replace(",", "").replace("，", "")
    if not s or not _CELL_NUM_RE.fullmatch(s):
        return None
    return float(s)


def _cell(row: list, ci: int | None) -> str:
    if ci is None or ci < 0 or ci >= len(row):
        return ""
    return str(row[ci] or "").strip()


def _header_cells(grid: list[list[str]], r: int, span: int) -> list[str]:
    """表头那一（两）行合成一行：两行表头时下一行有字取下一行、没字取上一行（「规格尺寸」下面分「宽度 W / 高度 H」）。"""
    top = [_compact(c) for c in grid[r]]
    if span == 1 or r + 1 >= len(grid):
        return top
    bottom = [_compact(c) for c in grid[r + 1]]
    n = max(len(top), len(bottom))
    return [(bottom[i] if i < len(bottom) and bottom[i] else (top[i] if i < len(top) else "")) for i in range(n)]


def _find_header_row(grid: list[list[str]], cols: dict, preferred: int) -> tuple[int, int] | None:
    """表头在第几行（0 起）、占几行：AI 说的那一行先看，不对就往下扫。判据只有一条：
    编号、宽、高三个列名都得逐字在那一行里；一行凑不齐再看「这一行 + 下一行」合成的两行表头。
    一行就凑齐了、下一行在这几列上又写了一遍表头（「宽度W」下面一行「宽度 W」）的，也是两行表头——
    不然那一行当成了明细，一行的小表就过不了「六成是数」（2026-12-15）。"""
    wanted = [_compact(cols[r]) for r in _REQUIRED_ROLES if cols.get(r)]

    def ok(r: int, span: int) -> bool:
        cells = _header_cells(grid, r, span)
        return all(w in cells for w in wanted)

    def repeated_below(r: int) -> bool:
        top = _header_cells(grid, r, 1)
        below = grid[r + 1] if r + 1 < len(grid) else []
        return ok(r, 2) and any(_cell(below, top.index(w)) for w in wanted)

    order: list[int] = []
    if 1 <= preferred <= len(grid):
        order.append(preferred - 1)
    order.extend(r for r in range(min(len(grid), _HEADER_SCAN)) if r not in order)
    for span in (1, 2):
        for r in order:
            if span == 2 and r + 1 >= len(grid):
                continue
            if ok(r, span):
                return (r, 2) if span == 1 and repeated_below(r) else (r, span)
    return None


def locate_columns(grid: list[list[str]], cols: dict, preferred: int = 0) -> tuple[int, int, dict[str, int]] | None:
    """照列名定表头：(表头在第几行（0 起）, 占几行, 每一样在第几列)；编号、宽、高三个列名凑不齐回 None。
    列名要逐字在表头里（去空白比）；选填的那几样对不上就当没有。`build_material_list` 与整理 / 解析入库的
    `bll/formats/column_map`（2026-12-15）共用这一份。"""
    found = _find_header_row(grid, cols, preferred=preferred)
    if found is None:
        return None
    header_idx, span = found
    header = _header_cells(grid, header_idx, span)
    col_at: dict[str, int] = {}
    for role, name in cols.items():
        try:
            col_at[role] = header.index(_compact(name))
        except ValueError:
            continue            # 选填的列名对不上就当没映射，不算错
    return header_idx, span, col_at


def build_material_list(grid: list[list[str]], mapping: dict, *, sheet: str = "",
                        source: str = "") -> tuple[MaterialList | None, str]:
    """按 AI 给的列映射把格子读成料单。返回 (料单 | None, 用了什么映射 / 为什么没照做)。

    **每一步都是确定性校验，不信任映射本身**：列名要逐字在表头里、宽高数量单价这些
    列非空格子里至少六成得是数字。任一条不过就不读——按错的列算出来的「面积不平」
    比不算糟得多。合计 / 小计行与「产品名称：」分组行按料单读取器同一套口径认。
    """
    cols = dict(mapping.get("columns") or {})
    for need in _REQUIRED_ROLES:
        if not cols.get(need):
            return None, f"缺「{ROLE_ZH[need]}」这一列的映射，至少要有编号、宽、高三列才算逐片明细"
    found = locate_columns(grid, cols, preferred=int(mapping.get("header_row") or 0))
    if found is None:
        names = "、".join(f"「{cols[r]}」" for r in _REQUIRED_ROLES)
        return None, f"表头里找不到 AI 说的列名（{names}）"
    header_idx, span, col_at = found
    body = grid[header_idx + span:]
    for at, row in enumerate(body):
        first = next((_compact(c) for c in row if str(c or "").strip()), "")
        if first.startswith(_END_WORDS):
            body = body[:at]
            break
    for role in [r for r in col_at if r in NUMERIC_ROLES]:
        filled = [x for x in (_cell(row, col_at[role]) for row in body) if x]
        nums = [x for x in filled if _num(x) is not None]
        if not filled:
            if role in _REQUIRED_ROLES:
                return None, f"「{cols[role]}」列整列是空的，不像{ROLE_ZH[role]}"
            col_at.pop(role)
            continue
        if len(nums) < _MIN_NUMERIC_SHARE * len(filled):
            return None, (f"「{cols[role]}」列 {len(filled)} 格里只有 {len(nums)} 格是数字，"
                          f"不像{ROLE_ZH[role]}")

    lines: list[MaterialLine] = []
    group_config = ""
    for offset, row in enumerate(body):
        cells = [str(c or "").strip() for c in row]
        if not any(cells):
            continue
        if any(c.startswith(_TOTAL_WORDS) for c in cells):
            continue
        group = next((c for c in cells if c.startswith(_GROUP_PREFIX)), "")
        if group:
            group_config = group.split("：", 1)[-1].split(":", 1)[-1].strip()
            continue
        glass_no = _cell(row, col_at.get("glass_no"))
        w = _num(_cell(row, col_at.get("width_mm")))
        h = _num(_cell(row, col_at.get("height_mm")))
        if not glass_no and w is None and h is None:
            continue
        if w is None and h is None and fee_like(glass_no):
            continue            # 「木箱2个」「运费」是附加计费，不是一片玻璃（2026-11-24，`extra_rows.fee_like`）
        qty_f = _num(_cell(row, col_at.get("qty")))
        qty = int(qty_f) if qty_f is not None and float(qty_f).is_integer() else None
        lines.append(MaterialLine(
            seq=header_idx + span + 1 + offset, glass_no=glass_no, width_mm=w, height_mm=h, qty=qty,
            piece_area_m2=_num(_cell(row, col_at.get("piece_area_m2"))),
            total_area_m2=_num(_cell(row, col_at.get("total_area_m2"))),
            unit_price=_num(_cell(row, col_at.get("unit_price"))),
            product_config=_cell(row, col_at.get("product_config")) or group_config,
            drawing_no=_cell(row, col_at.get("drawing_no")),
            frame_drawing_no=_cell(row, col_at.get("frame_drawing_no")),
            remark=_cell(row, col_at.get("remark"))))
    if not lines:
        return None, "按这个映射一行明细都读不出来"
    has_price = "unit_price" in col_at and any(ln.unit_price is not None for ln in lines)
    ml = MaterialList(source_file=source, project_name="", has_price=has_price,
                      sheets=[MaterialSheet(sheet_name=sheet, lines=lines)])
    used = "、".join(f"{ROLE_ZH[r]}=「{cols[r]}」" for r in col_at)
    return ml, used


def _locate(boxes, path: str):
    for box in boxes:
        for bf in getattr(box, "files", []) or []:
            if str(bf.path) == path:
                return box, bf
    return None


def apply_mapping(boxes, views: list[FileView], u: dict, cfg: dict | None = None) -> list[str]:
    """AI 认成逐片明细、而模块没认出来的表 → 按映射读成料单挂进框里，规则随后照跑。

    **模块已经按料单 / 合同 / 任务单读出的文件一律不动**（铁律 1）。
    读成料单的那张表从 `box.tables`（通用表格）里摘掉，免得同一张表两条路各比一遍。
    返回中文说明（照做了哪些、拒了哪些、为什么）。
    """
    notes: list[str] = []
    by_index = {v.index: v for v in views}
    for f in u.get("files") or []:
        v = by_index.get(f.get("file"))
        hit = _locate(boxes, v.path) if v is not None else None
        if v is None or hit is None:
            continue
        box, bf = hit
        for t in f.get("tables") or []:
            if t.get("role") != "piece_list":
                continue
            if bf.doc_kind in ("material_list", "contract", "task_sheet"):
                notes.append(f"文件 {v.index}「{v.name}」模块已经按{DOC_KIND_ZH[bf.doc_kind]}读出，"
                             "AI 给的列映射没用上——以模块读出的为准。")
                continue
            tv = next((x for x in v.tables if x.sheet == t.get("sheet")), None)
            if tv is None:
                notes.append(f"AI 说文件 {v.index}「{v.name}」里有一张表「{t.get('sheet')}」，"
                             "模块没读到这张表，没照做。")
                continue
            from bll.check.table_read import MAX_COLS, MAX_ROWS, read_grids

            # 模型看的是截过的前几行；模块读的是**全表**。Word / PDF / 扫描件抄出来的表在读文件那一步就整张挂在
            # `BoxFile.grids` 上了（2026-11-04），先用它；表格文件照旧按格子重读一遍
            own = next((g for n, g in (getattr(bf, "grids", None) or []) if str(n) == tv.sheet), None)
            full = None if own is not None else next(
                (g for g in read_grids(v.path, max_rows=MAX_ROWS, max_cols=MAX_COLS,
                                       fmt=_GRID_FMT.get(str(getattr(bf, "fmt", "") or ""), ""))
                 if g[0] == tv.sheet), None)
            grid = own if own is not None else (full[1] if full is not None else tv.grid)
            ml, said = build_material_list(grid, t, sheet=tv.sheet, source=v.path)
            if ml is None:
                notes.append(f"文件 {v.index}「{v.name}」表「{tv.sheet}」：AI 给的列映射没过校验"
                             f"（{said}），没照做。")
                continue
            n = sum(len(s.lines) for s in ml.sheets)
            box.material_lists.append(ml)
            box.tables = [x for x in (getattr(box, "tables", []) or [])
                          if not (str(getattr(x, "source", "")) == v.path
                                  and str(getattr(x, "sheet_name", "")) == tv.sheet)]
            bf.doc_kind = "material_list"
            bf.read = True
            # 这一句摆在核对框那一行上（数据）：只说读成了什么，不说谁认的（2026-10-15）
            where = f"表「{tv.sheet}」" if tv.sheet else ""
            bf.note = ((bf.note + " ") if bf.note else "") + f"{where}读成料单 {n} 行。"
            notes.append(f"文件 {v.index}「{v.name}」表「{tv.sheet}」：AI 认成逐片明细（{said}），"
                         f"模块照这个映射读出 {n} 行，规则照跑。")
    return notes


def _find_table(boxes, view: FileView | None, sheet: str):
    if view is None:
        return None
    hit = _locate(boxes, view.path)
    if hit is None:
        return None
    box, _bf = hit
    for t in getattr(box, "tables", []) or []:
        if str(getattr(t, "source", "")) == view.path and \
                (not sheet or str(getattr(t, "sheet_name", "")) == sheet):
            return box, t
    return None


def _run_compare_tasks(boxes, views: list[FileView], u: dict, *, vocab,
                       cfg: dict | None) -> tuple[list[CheckFinding], list[str]]:
    """AI 说「这两张普通表按『编号』↔『玻璃编号』对齐再比」→ 模块拿 generic_diff 比。
    与模块自动猜的对齐列一致时不重复比（自动那趟已经在 run_box_check 里跑过）。"""
    out: list[CheckFinding] = []
    notes: list[str] = []
    tasks = u.get("tasks") or []
    if not tasks:
        return out, notes
    from bll.check.generic_diff import compare_tables, guess_key_column

    by_index = {v.index: v for v in views}
    for t in tasks:
        a, b = t["a"], t["b"]
        ha = _find_table(boxes, by_index.get(a["file"]), a["sheet"])
        hb = _find_table(boxes, by_index.get(b["file"]), b["sheet"])
        if ha is None or hb is None:
            notes.append(f"AI 要求把文件 {a['file']} 与文件 {b['file']} 按列对齐再比，"
                         "但其中一张不是模块读出的普通表格，没做。")
            continue
        (box_a, ta), (box_b, tb) = ha, hb
        try:
            guessed = guess_key_column(ta, tb)[:2]
        except Exception:       # noqa: BLE001 - 猜不出就当没猜
            guessed = ("", "")
        if tuple(guessed) == (a["key"], b["key"]):
            notes.append(f"AI 指定的对齐列「{a['key']}」对「{b['key']}」与模块自动猜的一致，没有重复比。")
            continue
        found, how = compare_tables(ta, tb, left_label=str(box_a.label), right_label=str(box_b.label),
                                    key_left=a["key"], key_right=b["key"], vocab=vocab, cfg=cfg)
        out.extend(found)
        notes.append(f"按 AI 指定的对齐列「{a['key']}」对「{b['key']}」模块又比了一遍：{how}"
                     f"{len(found)} 条发现。")
    return out, notes


# ---------------------------------------------------------------- AI 的意见 → 发现

def _in_corpus(tok: str, corpus: str) -> bool:
    """这个数在原文里**作为一个数**出现过：前后不能紧挨着别的数字（2026-10-14 真跑复核：按子串找，「第 9 行」的 9
    在任何带 9 的长数里都「找得到」，短数等于不查）；或者按 `num_in_text` 认得出（700 对 700.00）。"""
    from bll.formats.ai_convert import num_in_text

    if re.search(rf"(?<![\d.]){re.escape(tok)}(?!\d)", corpus):
        return True
    return num_in_text(tok, corpus)


#: 算式里认的几种写法：全角、乘除号换成 Python 的；关系只认等于、约等于、不等于
_CALC_SIGNS = str.maketrans({"×": "*", "·": "*", "÷": "/", "−": "-", "–": "-"})
_CALC_RE = re.compile(r"^(.+?)(==|=|≈|≠)(.+)$")
#: 算式里不必在原文里找得到的数：几等分、几片（1～12），换单位（毫米换米、平方毫米换平方米、换成百分数）
_CALC_CONSTANTS = frozenset({str(i) for i in range(1, 13)} | {"100", "1000", "10000", "1000000"})


def _eval_arith(expr: str) -> float | None:
    """只有数、加减乘除、括号、正负号的算式求值；别的一律算不了（回 None）。"""
    import ast

    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError:
        return None

    def ev(node) -> float:
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return float(node.value)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            v = ev(node.operand)
            return -v if isinstance(node.op, ast.USub) else v
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
            a, b = ev(node.left), ev(node.right)
            if isinstance(node.op, ast.Add):
                return a + b
            if isinstance(node.op, ast.Sub):
                return a - b
            if isinstance(node.op, ast.Mult):
                return a * b
            if b == 0:
                raise ZeroDivisionError
            return a / b
        raise ValueError(type(node).__name__)

    try:
        return ev(tree)
    except (ValueError, ZeroDivisionError, RecursionError):
        return None


def _check_calcs(calcs, corpus: str) -> tuple[list[str], str]:
    """模型写的算式逐个重算（2026-12-14 起许它算）。回 (每个算式的结果，没过的那一个算式——都过了回空串)。

    过的条件：写法认得（「算式 = 结果」，也认 ≈ ≠）；算式里每个数都是原文里有的数、或前面某个算式的结果；
    重算出来与它写的结果按它写的小数位对得上（≈ 同样按小数位，≠ 要对不上）。结果写成百分数的按百分数认。"""
    results: list[str] = []
    known = corpus
    for c in calcs or []:
        s = unicodedata.normalize("NFKC", str(c or "")).translate(_CALC_SIGNS).replace(",", "")
        m = _CALC_RE.match(s.strip())
        if not m:
            return results, str(c)
        left, op, right = m.group(1).strip(), m.group(2), m.group(3).strip()
        pct = right.endswith("%")
        got = _num(right[:-1] if pct else right)
        val = _eval_arith(left)
        if got is None or val is None:
            return results, str(c)
        if any(not (_in_corpus(tok, known) or tok in _CALC_CONSTANTS) for tok in _NUM_RE.findall(left)):
            return results, str(c)
        digits = len(right.rstrip("%").split(".", 1)[1]) if "." in right else 0
        if pct:
            got, digits = got / 100.0, digits + 2
        close = abs(val - got) <= 0.5 * 10 ** -digits + 1e-9
        if close != (op != "≠"):
            return results, str(c)
        results.append(right.rstrip("%"))
        known += "\n" + right.rstrip("%")
    return results, ""


def _foreign_numbers(text: str, corpus: str) -> list[str]:
    """AI 文字里哪些数字在给它看的原文里找不到。找得到 = 它在引用，找不到 = 它在算或编。"""
    return [tok for tok in _NUM_RE.findall(text or "") if not _in_corpus(tok, corpus)]


def _aspects_of_fields(*fields) -> set:
    """AI 比的那两格说的是哪几样（按 `focus` 的词表认，认不出就只算「文字」）。"""
    from bll.check.focus import aspects_in

    return aspects_in(" ".join(str(f or "") for f in fields))


def ai_findings(u: dict, views: list[FileView], cfg: dict | None = None, *,
                with_notes: bool = True) -> tuple[list[CheckFinding], list[str], CheckTally | None]:
    """语义比对与 AI 的其它意见 → 发现（rule_id 以 `ai-` 开头，正文不带署名）；数字闸门在这里。
    `with_notes` 假：初看写的 notes 不进报告（核对员接手，它们交给它当草稿，见 `run_ai_check`）。"""
    from bll.ai.sanitize import sanitize_reply

    p = _params(cfg)
    sev_differ = str(p["severity_differ"] or "warning")
    sev_other = str(p["severity_other"] or "info")
    corpus = "\n".join(v.all_text() for v in views)
    by_index = {v.index: v for v in views}
    out: list[CheckFinding] = []
    notes: list[str] = []
    n_dropped = n_same = n_listed = n_differ = 0

    for pr in u.get("pairs") or []:
        va, vb = by_index.get(pr["a"]["file"]), by_index.get(pr["b"]["file"])
        if va is None or vb is None:
            continue
        why = sanitize_reply(pr["why"])
        a_text, b_text = sanitize_reply(pr["a_text"]), sanitize_reply(pr["b_text"])
        if _foreign_numbers(" ".join((why, a_text, b_text)), corpus):
            n_dropped += 1
            continue
        if pr["verdict"] == "same":
            n_same += 1
            continue
        n_listed += 1
        if pr["verdict"] == "differ":
            n_differ += 1
        # 2026-12-02 用户「核对也要越简洁越好」：一句话说两边各写了什么、AI 怎么判；文件名在出处那一行，不再「文件 1 / 前者」；
        # 两边原文都摆出来了就不再接「理由：」，没摆原文时理由就是那半句
        a = f"{va.box}「{pr['a']['field'] or '文字'}」"
        b = f"{vb.box}「{pr['b']['field'] or '文字'}」"
        if a_text or b_text:
            msg = (f"{a}写「{a_text or '未提供'}」，{b}写「{b_text or '未提供'}」："
                   + ("不是一回事" if pr["verdict"] == "differ" else f"前一个{VERDICT_ZH[pr['verdict']]}"))
        else:
            msg = (f"{a}与{b}不是一回事" if pr["verdict"] == "differ" else f"{a}比{b}{VERDICT_ZH[pr['verdict']]}") \
                + (f"：{why}" if why else "")
        out.append(CheckFinding(
            rule_id=RULE_AI_SEMANTIC,
            severity=sev_differ if pr["verdict"] == "differ" else sev_other,
            message=msg, expected=a_text, actual=b_text,
            where=f"{va.box} / {va.name} / {pr['a']['field'] or '文字'}",
            source_file=va.path,
            # 核对要求按样子筛时（`bll/check/focus`）：说的是哪一格就归哪一样，恒带「文字」
            aspects=sorted({"text"} | _aspects_of_fields(pr['a']['field'], pr['b']['field']))))

    n_miscalc = 0
    if with_notes:
        got, dropped, n_miscalc = note_findings(u, views, cfg)
        out.extend(got)
        n_dropped += dropped
    out.extend(_revision_findings(u, views, sev_other))

    for f in u.get("files") or []:
        v = by_index.get(f.get("file"))
        if v is None:
            continue
        mk, ak = v.module_kind, f.get("doc_kind", "")
        if mk in ("contract", "material_list", "task_sheet", "drawing") and ak not in ("other", mk):
            out.append(CheckFinding(
                rule_id=RULE_AI_MAPPING, severity=sev_other,
                # 2026-12-02 收短：不写「文件 N」（出处那一行有文件名），不接 AI 的理由
                message=f"「{v.name}」是{DOC_KIND_ZH.get(ak, '其他')}，按{DOC_KIND_ZH.get(mk, mk)}读的",
                where=f"{v.box} / {v.name}", source_file=v.path))

    n_pairs = len(u.get("pairs") or [])
    tally = None
    if n_pairs:
        kept = n_same + n_listed
        # 2026-09-28 铁律 12：这句上 AI 那一块的正文，「列在下面」是指路，改成只说数。
        # 数要按 AI 真正的判断分开说：broader / narrower 是「一个笼统一个具体」，
        # 不是「不是一个意思」——并成一个数说成后者，就把 AI 的判断报错了（复核指出）
        bits = [f"{n_same} 处认为是一个意思"]
        if n_differ:
            bits.append(f"{n_differ} 处认为不是一回事")
        if n_listed - n_differ:
            bits.append(f"{n_listed - n_differ} 处认为一个笼统一个具体")
        # 2026-10-15：原先接「（这 N 处都标「需人工核实」）」、计数挂 note「AI 的判断，需人工核实」，
        # 那是署名与免责（界面上不说 AI 怎么干的活），删了；比了几处、各怎么判的是数据，留
        notes.append(f"AI 语义比对：比了 {n_pairs} 处文字，" + "，".join(bits) + "。")
        tally = CheckTally(rule_id=RULE_AI_SEMANTIC, compared=kept, unit="处文字")
    notes.extend(_gate_said(n_dropped, n_miscalc))
    for d in u.get("_dropped") or []:
        notes.append(d)
    return out, notes, tally


def note_findings(u: dict, views: list[FileView], cfg: dict | None = None) -> tuple[list[CheckFinding], int, int]:
    """初看写的 notes → 发现，过数字闸门与算式重算。回 (发现, 因数字丢了几条, 因算式丢了几条)。"""
    from bll.ai.sanitize import sanitize_reply

    sev_other = str(_params(cfg)["severity_other"] or "info")
    corpus = "\n".join(v.all_text() for v in views)
    out: list[CheckFinding] = []
    n_dropped = n_miscalc = 0
    for n in u.get("notes") or []:
        text = sanitize_reply(n.get("text") if isinstance(n, dict) else n)
        if not text:
            continue
        results, bad = _check_calcs(n.get("calc") if isinstance(n, dict) else [], corpus)
        if bad:
            n_miscalc += 1
            continue
        if _foreign_numbers(text, corpus + "\n" + "\n".join(results)):
            n_dropped += 1
            continue
        out.append(CheckFinding(rule_id=RULE_AI_SEMANTIC, severity=sev_other,
                                message=text, where="AI 核对", aspects=["text"]))
    return out, n_dropped, n_miscalc


def _gate_said(n_dropped: int, n_miscalc: int) -> list[str]:
    out = []
    if n_dropped:
        out.append(f"AI 有 {n_dropped} 条意见里写了原文里没有、也不是它算式算出来的数字，已整条丢掉。")
    if n_miscalc:
        out.append(f"AI 有 {n_miscalc} 条意见里的算式重算对不上（或用了原文里没有的数），已整条丢掉。")
    return out


def _revision_findings(u: dict, views: list[FileView], severity: str) -> list[CheckFinding]:
    """两张图纸：程序报了改了哪几处，而改了的那几处两边读出来的字都不在图上的版本 / 版次 / 修改记录 / 日期那几格里
    →「改了图，版本和日期没跟着改」（2026-12-14）。

    分工：模型只照抄那几格的字（`files[].revision`，随包规则 check-drawing-pair 让它抄；抄的每一段要在这一张抄出来的字里
    找得到，编的不算）；「改没改到版本栏」由程序判——不认版本栏长什么样、在图上哪儿，只看改了的字是不是那几格里的字。
    用户同日：「改图这个问题你可以自由裁定，注意不要变成只能识别某一类图就行，图的画法和格式是很多样的。」
    原先这一条整个交给模型判（要它看改了的那一处在不在标题栏，它看不见位置），七趟报六趟。
    看不全的那一对（`blind`：有图形不一样、没读成字的几处，或范本那张少了一截）不下结论——那几处可能正是版本栏。"""
    rev_of = {f.get("file"): str(f.get("revision") or "") for f in u.get("files") or []}
    out: list[CheckFinding] = []
    for v in views:
        rev = rev_of.get(v.index, "").strip()
        if not rev or not v.pair_facts or not _quoted(rev, v.text):
            continue
        for fact in v.pair_facts:
            if not fact.get("spotwise") or fact.get("blind") or not fact.get("changed"):
                continue
            if any(_in_revision(t, rev) for pair in fact["changed"] for t in pair if t):
                continue
            out.append(CheckFinding(rule_id=RULE_AI_SEMANTIC, severity=severity,
                                    message=f"改了图，版本和日期没跟着改：图上写着「{rev}」",
                                    where=f"{v.box} / {v.name}", source_file=v.path, aspects=["drawing"]))
            break
    return out


_REV_SPLIT = re.compile(r"[\s:：|,，;；、]+")


def _fold(text: str) -> str:
    return _compact(unicodedata.normalize("NFKC", str(text or "")))


def _quoted(rev: str, text: str) -> bool:
    """模型抄的那几段在这一张抄出来的字里都找得到（逐字，不计空白与全半角）。"""
    hay = _fold(text)
    parts = [p for p in (_fold(x) for x in re.split(r"\s+", rev)) if p]
    return bool(parts) and all(p in hay for p in parts)


def _in_revision(changed: str, rev: str) -> bool:
    """改了的那一处读出来的字是不是版本那几格里的字：整段对上一格，或三个字以上连着出现在里面。"""
    t = _fold(changed)
    if not t:
        return False
    cells = {_fold(x) for x in _REV_SPLIT.split(unicodedata.normalize("NFKC", rev)) if x.strip()}
    return t in cells or (len(t) >= 3 and t in _fold(rev))


# ---------------------------------------------------------------- 入口

def run_ai_check(boxes, *, rules_cfg: dict | None = None, vocab=None, key_column: str = "",
                 llm_cfg: dict | None = None, chat_fn=None, agent_chat_fn=None, focus_text: str = "",
                 progress=None, should_stop=None, tracker=None, on_partial=None) -> AiCheckResult:
    """AI 核对一次：摊文字 → AI 看 → 模块照它的认法读表 → 规则照跑 → 核对员再查一趟 → 并上 AI 的意见。

    `focus_text`：用户打的核对要求，原话交给核对员（`bll/check/agent.py`）。`agent_chat_fn` 留给测试塞核对员的假模型；
    塞了 `chat_fn`（初看那一步的假模型）而没塞它时不跑核对员——假模型回的是初看那份 JSON，不是核对员会回的。
    `tracker`：核对进度（`bll/check/progress.Tracker`），每换一步报一声；`progress` 是另一回事（模型吐字的增量）。
    `on_partial(报告)`：核对员开查之前，规则与初看的结果先交一份出去摆上（2026-12-14 用户「可以先摆常规检查结果」；
    核对员要查几分钟）。那一份的规则名单里没有「AI 语义」——它还没查完，报告里不能算成「没报问题」。
    在跑核对的那个线程里调；它抛的错只进日志，不拦核对。

    调用方（核对页的工作线程）先 `read_box` 好各框再传进来；本函数**会改框**
    （给模块没认出的表补上料单），所以别拿同一批 Box 再跑一次自动核对。
    AI 那一步没成时 `ok=False`、`error` 是中文原因，`report` 仍是模块跑出来的那份。
    """
    from bll.check.engine import summarize
    from bll.check.from_files import run_box_check

    if rules_cfg is None:
        from bll.config import load_check_rules

        rules_cfg = load_check_rules() or {}
    from bll.check import progress as prog

    if tracker is not None and _picture_boxes(boxes) >= 2:
        tracker.step("pictures", prog.STEP_PICTURES)
    views = render_boxes(boxes, rules_cfg, should_stop=should_stop)
    notes: list[str] = []
    if not views:
        u, model, err = None, "", "核对框里没有文件，AI 没有东西可看。"
    elif not any(v.tables or v.text for v in views):
        u, model, err = None, "", "这些文件里没有一份读得出文字或表格，AI 没有东西可看。"
    else:
        if tracker is not None:
            tracker.step("understand", prog.STEP_UNDERSTAND)
        u, model, err = understand(views, cfg=rules_cfg, llm_cfg=llm_cfg, chat_fn=chat_fn,
                                   progress=progress, should_stop=should_stop)

    if u is not None:
        notes.extend(apply_mapping(boxes, views, u, rules_cfg))
    if tracker is not None:
        tracker.step("rules", prog.STEP_RULES)
    report = run_box_check(boxes, rules_cfg, vocab=vocab, key_column=key_column)
    ai_f: list[CheckFinding] = []
    if u is not None:
        extra, n2 = _run_compare_tasks(boxes, views, u, vocab=vocab, cfg=rules_cfg)
        notes.extend(n2)
        use_agent = bool(_params(rules_cfg).get("agent")) and (chat_fn is None or agent_chat_fn is not None)
        ai_f, n3, tally = ai_findings(u, views, rules_cfg, with_notes=not use_agent)
        notes.extend(n3)
        if use_agent:
            from bll.check.agent import investigate

            if on_partial is not None:
                try:
                    on_partial(_assembled(report, extra + ai_f, ai_rule=False))
                except Exception as exc:  # noqa: BLE001 - 先摆那一份没摆成，核对照跑
                    print(f"[ai_check] 先摆的那一份没交出去：{exc!r}", file=sys.stderr, flush=True)
            got = investigate(boxes, views, u, list(report.findings) + extra + ai_f, cfg=rules_cfg,
                              llm_cfg=llm_cfg, focus_text=focus_text, chat_fn=agent_chat_fn,
                              should_stop=should_stop, progress=progress, tracker=tracker)
            if got.ok:
                ai_f = ai_f + got.findings
                notes.extend(got.notes)
            else:
                # 核对员没成：初看写的意见照旧进报告（同这一步之前的样子）
                print(f"[ai_check] 核对员没成：{got.error}", file=sys.stderr, flush=True)
                kept, dropped, miscalc = note_findings(u, views, rules_cfg)
                ai_f = ai_f + kept
                notes.extend(_gate_said(dropped, miscalc))
        report = _assembled(report, extra + ai_f, tally=tally)
    return AiCheckResult(boxes=boxes, report=report, views=views, understanding=u or {},
                         ai_findings=ai_f, notes=notes, model=model, ok=u is not None, error=err)


def _assembled(report: CheckReport, more: list, *, tally=None, ai_rule: bool = True) -> CheckReport:
    """模块那份报告并上 AI 这边的几条：按要紧程度排、规则名单接上「AI 语义」（`ai_rule`）、重算结论。
    核对员还在查时先摆的那一份 `ai_rule=False`：没查完的不在名单里，报告不把它说成「没报问题」。"""
    from bll.check.engine import summarize

    order = {"error": 0, "warning": 1, "info": 2}
    findings = sorted(list(report.findings) + list(more), key=lambda f: order.get(f.severity, 3))
    checked = list(report.checked_rules) + ([RULE_AI_SEMANTIC] if ai_rule else [])
    tallies = list(report.tallies) + ([tally] if tally is not None else [])
    summary, passed = summarize(findings, checked)
    return CheckReport(findings=findings, checked_rules=checked, passed=passed, summary=summary, tallies=tallies)


def _picture_boxes(boxes) -> int:
    """几个框里有能叠起来比的图（两个以上才比，进度那一句才说「叠起来比」）。"""
    from bll.check.picture_diff import picture_files

    return sum(1 for b in boxes or [] if picture_files(b))
