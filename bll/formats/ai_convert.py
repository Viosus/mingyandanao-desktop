"""qwen 主线：把读出来的内容整理成目标结构（全文文字 / 一张表），外加防幻觉的数字回查。

定位（2026-09-16 用户拍板）：格式功能「必须是 AI（qwen）的工作为主线，其他都是辅助」。
上一层 `content.read_content` 已把文件读成文字 / 表 / 图（省 token 那一层），这一层让 qwen
干真正需要理解的活。三条辅助口径，都是「计算防幻觉」那一类：

- **本来就是表的，不叫模型**：Excel / CSV 逐格读出来就是表，让模型再抄一遍只会多花 token
  且多一个编数的机会；这种直接摆（`AiTable.method = "直接摆表"`），也只有这种 needs_review=False。
- **数字回查（`check_numbers`）**：文字来源整理出的表，每个数字回源文查一遍，源文里没有的逐条标出来。
  **它只能证明「这个数在原文里出现过」，证明不了「它落在对的列、对的行」**——2026-09-16 实测
  真模型就犯过后一种（行—产品分组错配），而回查零条发现。所以：回查全过**不等于**这张表对了，
  凡是模型整理出来的表**一律 needs_review=True**，产物里的措辞也照这个口径写，不许越权。
  这与 CLAUDE.md「零条发现不等于对上了」是同一族教训。
- **版式钉死（`excel_layouts`）**：用户在「导出 Excel 的格式」里选了厂里哪种单据，就把那套
  真实表头交给模型（2026-09-16 用户：「可以选择性的喂给 ai」）。表头钉死 = 模型没法自己发明列结构，
  返回的表头也不采信模型回的，一律用版式那一份。

模型调用一律**流式**（同料单识别那条路：非流式会被 120 秒盖死）、JSON 模式、温度 0；
超时 / 拒答 / 返回不是 JSON 都如实回 note，不抛。所有上限与模型名在 `config/formats.yaml`。
**这个文件生成的话会原样印到界面提示条与发出去的产物里，所以一律纯文字**——不许有星号这类
记号（铁律 5；2026-09-16 审出来过一次，`tests/test_plain_text_ui.py` 现在盯着）。

2026-10-05 规则接全（格式页「转换规则」小窗要说得准「这一条转换会带哪几条」）：`to_table`（订货明细那条路）原先
**一次都不经过 `assemble`**，明细自己的规则、「都适用」的、图纸那一族从没发给模型——现在照别的几条模型路一样挑
（版式 = 那一种、CAD 图纸带图纸那一族、客户专用按原文命中），文字 / 整份 PDF / 看图三支都带（`_rules_for_prompt`）；
`to_document` 整份 PDF 直发与看图那两支也补上（文字那一支一个字不动）。挑不到任何东西时提示词与以前逐字相同。
同日用户拍板**明细不带「各种单据」那几条**（讲的是需方 / 项目名称 / 加工要求 / 提货方式，明细表上没有这几格）：
判据在装配那一份词表（`knowledge.model.DOC_LAYOUTS`），这里一个字不用改。用随包规则时，非图纸的明细一条都挑不到
（提示词与以前逐字相同），图纸来的明细只多图纸那几条。

2026-10-05 整理页「临时信息」复核改的两处（都是「有了一段字，图 / 扫描件就被静默丢掉」）：
- **`to_table` 也先抄字**：它原先先看 `content.text`、有字就只发字，而且从不调 `transcribe_first`。
  写了临时信息之后正文就不是空的了，于是「一份扫描件 / 图片 + 一句临时信息 → 订货明细」模型只看到
  那一句，原件整份丢掉，提示条还写着「1 页只能靠视觉模型认」——视觉模型根本没被叫过
  （同 2026-09-20「照片被静默丢掉」那一族；文字版 PDF + 照片并起来老早就有这个洞）。
  现在「有字又有要抄的」先抄再整理；只有图、没有字的仍走看图整理那条（行为不变）。
- **「一份整页扫描的 PDF + 临时信息」保留整份直发**（`content._direct_with_notes`）：这种内容
  `raw_pdf` 挂着、正文只有临时信息。判据 `needs_transcribe`（有图，或者 PDF 挂着而正文另有字）；
  `transcribe_first` 让 qwen 整份读那份 PDF 抄成字，接在临时信息**前面**，之后与别的并法一样按字整理。
  凡是先看 `content.text` 的地方都要先过这道判据，否则 PDF 就在「有字」那一支里被静默丢掉。

2026-10-05 用户拍板「临时信息与原件冲突时以临时信息为准，结果里说清哪几格按它填的」：`to_document` /
`to_table` 发给模型的那段话在临时信息旁边有文件的字时多一句 `_NOTES_HINT`（不写临时信息时一个字节不变）；
`to_document` 读出字段之后由程序回原文比出哪几个字段是按临时信息填的（`content.notes_filled_line`，
不问模型），写进 flags。`to_table` 只出行、没有一格一个值的字段，不数。

2026-10-15 用户：界面上不说 AI 怎么干的活、不留提醒（铁律 12 延伸）——note 里「没有经过模型」「数字回查：…」
「回查只查了…」「每个字都要人对着原件核」「模型说明」、抄字那一步的说明与 flags、读法里的「qwen / 视觉模型」都删了，
知识层那句改进日志；`transcribe_first` 的第二格从此恒为空串。逐格查出的「第 N 行…在原文里找不到」照旧进 flags（数据），
回查本身、needs_review 一条没松。

2026-11-13 用户「整理功能只有转 excel-合同的工作流最完整」：订货明细跑两遍（`any_export._plan_table`）——
`to_table` 与 `_ask_text` / `_ask_text_x` 新加 `model=`（换第二遍的模型，空串 = 照配置），`_ask_vision_x` 本来就有；
整份 PDF 直发那一支调用方不换模型（kimi 不收 file 段）。
"""

from __future__ import annotations

import hashlib
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field

from bll.config import load_formats_config
from bll.formats.content import Content, notes_beside_files, notes_decided, notes_filled_line
from bll.formats.excel_layouts import ExcelLayout, prompt_block

_NUM_RE = re.compile(r"\d+(?:[.,]\d+)*")

#: 用户按了停止时统一的那句话。**说清没有写出任何文件**——半截产物比没有产物糟
_STOPPED = "已停下来了，这一次没有出文件。"

#: 读法（`method`，产物「读取方式 / 整理方式」那一行印的就是它）。2026-10-15 起只说怎么读的，
#: 不写谁读的（原先是「qwen 直接读 PDF」「qwen 视觉逐字抄录」「qwen 整理文字」…）
_METHOD_WHOLE_PDF = "整份读 PDF"
_METHOD_IMAGE_TEXT = "读图上的字"
_METHOD_ORGANIZE_TEXT = "按文字整理"
_METHOD_ORGANIZE_PDF = "整份读 PDF 整理"
_METHOD_ORGANIZE_IMAGE = "按图整理"


@dataclass
class AiTable:
    headers: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    note: str = ""
    method: str = ""              # 直接摆表 / 按文字整理 / 按图整理（`_METHOD_*`）
    needs_review: bool = True
    #: 防幻觉与截断提示，每条一句人话（产物的「说明」页逐条印出来）
    flags: list[str] = field(default_factory=list)
    ok: bool = False
    #: 用了哪种版式（没选就是空串）
    layout: str = ""


@dataclass
class AiText:
    text: str = ""
    note: str = ""
    method: str = ""              # 读法（文字层直接抽 / 读图上的字 / 整份读 PDF）
    needs_review: bool = False
    flags: list[str] = field(default_factory=list)
    ok: bool = False
    #: 没成是一时的：连不上模型、按了停止、限流、key / 额度这类（`LlmError.retryable`）；
    #: 截断、没按格式回答、内容审核没过、文件太大 / 格式不认、图片本身坏了不算——重来多半一样。
    #: 收件箱读文件要分这两种（2026-10-04）：一时的不许记进公司共享的读后记录，记了哪台机器都不再自动读它。
    transient: bool = False


def _cfg() -> dict:
    return load_formats_config() or {}


def _norm_num(s: str) -> str:
    return s.replace(",", "").replace("，", "")


#: **占位话当成没填**（铁律 3：缺值如实说，绝不摆「无」「未提供」放行）。
#: 2026-09-23 收成一份：此前 `ai_form._s` 只剥 none/null/n/a，`ai_convert._s` 剥得多几个，
#: 而弱的那一份正好在往签章合同的抬头写字的路上——实跑 `_build({"customer": "未提供"})`
#: 拿到的 values 里 customer 就是「未提供」，`any_export._plan_asks` 判它「填过了」、
#: 缺漏确认窗不问、提示条不说，那四个字会原样印上合同。两边现在 import 同一份。
#: 判据是**整格逐字相等**（不是包含）：一份配置叫「无」是荒唐的，而「无框」不该被剥掉。
PLACEHOLDERS = frozenset({
    "none", "null", "nil", "n/a", "na", "nan", "undefined",
    "无", "無", "没有", "未提供", "未填写", "未填", "未知", "未注明", "不详",
    "暂无", "暫無", "待定", "空", "缺", "略",
    "-", "--", "---", "—", "——", "/", "／", "\\", "、", "。",
})


def is_placeholder(text: str) -> bool:
    """这一格填的是不是占位话（整格逐字比，先 casefold）。"""
    return str(text or "").strip().casefold() in PLACEHOLDERS


#: 一个数在原文里找不找得到。`form_check` 与 `drawing_brief._num_in_text` 直接用它；
#: **`check_numbers` 没有换成它，而是与它取并集**（2026-09-23 复核订正：原先这行注释写着
#: 「判据只此一处」，而四行之后自己又说 `check_numbers` 的裸 `in` 是「已知宽松」
#: ——同一段注释自相矛盾，读到上半句的人不会再去看下半句）。两条各有各的宽处：
#: 这一份认「模型规范化成两位小数」，裸 `in` 认「短数出现在长数里」（日期分量靠它）。口径与 `check_numbers` 一致：去千分位逗号之后
#: 比数字串，宽松匹配——目的是抓「原文里根本没有这个数」的编造，不是对账。
#: 比 `check_numbers` 多一层：`1000` 要能匹配原文里的 `1000.0` / `1000.00`，
#: 反过来 `100` 不许匹配 `1000` 的前三位（`check_numbers` 的裸 `in` 会，那是它的已知宽松）。
#: 「4万」「1.5万」「3千」：聊天里说钱常这么写（2026-10-19 比对组组5「4万定金」）。只认紧跟在数字后面的万 / 千
_CN_UNIT_RE = re.compile(r"(\d+(?:\.\d+)?)(万|千)")


def _expand_cn_units(text: str) -> str:
    """原文里「4万」后面补一份「40000」（原样留着，只是多一份写法让 `num_in_text` 找得到）。"""
    def put(m: re.Match) -> str:
        try:
            value = float(m.group(1)) * (10000 if m.group(2) == "万" else 1000)
        except ValueError:
            return m.group(0)
        plain = str(int(value)) if value.is_integer() else f"{value:.2f}".rstrip("0").rstrip(".")
        return f"{m.group(0)} {plain} "

    return _CN_UNIT_RE.sub(put, text)


def cn_money(value) -> float | None:
    """「4万」「1.5万」「3千」读成数；别的写法交给 `bll/numfmt.parse_num`。读不出 None。"""
    from bll.numfmt import parse_num

    text = str(value or "").strip()
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(万|千)\s*(?:元)?\s*", text)
    if m:
        return float(m.group(1)) * (10000 if m.group(2) == "万" else 1000)
    return parse_num(text)


def num_in_text(num: str, source_text: str) -> bool:
    """`num` 这个数字串在 `source_text` 里出现过吗。两边都先去千分位逗号、做 NFKC 归一。

    **NFKC 那一步是给扫描件与 OCR 准备的**：真实单据上「６４５１」「１，７８２」这种全角数字
    很常见，不归一就会把模型正确读出来的数判成「原文里没有」——而这条判据的下游是
    「清空那一格」，误判的代价是把对的值抹掉。归一用 Unicode 自己的兼容等价，
    不是我们手写的对照表（同 2026-09-15 客户/项目那两格的口径）。

    **尾零两个方向都要认**（2026-09-23 复核当场改出来的）：第一版只处理「模型多写了尾零」
    （`1000.00` 对原文 `1000`），漏了反过来的「原文里带尾零」——真实表格与文本抽取给出
    `22.99140` 而模型规规矩矩回 `22.9914` 时，第一版判「找不到」，于是**把一个正确的面积
    清空**。280 组输入的差分实测见 `tests/test_form_check.py` 末两条。
    代价是退化输入上更松（`0.00` 会在含 `0.5` 的原文里算找到），那一族由算术那道闸门兜着。

    **逗号两种读法都认**（2026-11-17 真跑）：原文的逗号可能是千分位（「1,782」），也可能只是隔开两个数
    （临时信息「高 2400，380 元一平方」）。原先一律当千分位去掉，后一种并成「2400380」，单价 380 被判成原文里没有、
    清掉了。现在去掉逗号的那一份里找不到，再照「逗号就是分隔」的那一份找一遍——只会多认、不会少认。
    """
    import unicodedata

    n = _norm_num(unicodedata.normalize("NFKC", str(num or "")).strip())
    if not n:
        return False
    trimmed = n.rstrip("0").rstrip(".") if "." in n else n
    if not trimmed:
        trimmed = "0"
    tail = r"0*(?![\d])" if "." in trimmed else r"(?:\.0+)?(?![\d])"
    raw = unicodedata.normalize("NFKC", source_text or "")
    for src in (_expand_cn_units(_norm_num(raw)), _expand_cn_units(raw.replace(",", " "))):
        if re.search(r"(?<![\d.])" + re.escape(n) + r"(?![\d])", src):
            return True
        if re.search(r"(?<![\d.])" + re.escape(trimmed) + tail, src):
            return True
    return False


def check_numbers(rows: list[list[str]], source_text: str) -> list[str]:
    """表里每个数字回源文查一遍。返回查不到的提示（每条一句），空列表 = 全查到。

    比的是「去掉千分位逗号之后的数字串」是否出现在源文里（源文也去逗号）。
    这是宽松匹配：源文里有 1626 就算过，哪怕它出现在别的行——**目的是抓「源文里根本
    没有这个数」的编造，不是对账，更不是查行列对不对**。行列错位它一条都查不出来。
    """
    src = _norm_num(source_text)
    out: list[str] = []
    for i, row in enumerate(rows, start=1):
        bad = []
        for cell in row:
            for m in _NUM_RE.findall(str(cell)):
                n = _norm_num(m)
                # **两边都认的并集**（2026-09-23 复核抓出来的）：裸子串只认「原文里带尾零」
                # 那一个方向，反过来「模型把 700 规范成 700.00」必判找不到，而这一条的下游
                # （`custom_form`）是**整格丢掉**——人看到的是一张莫名其妙缺格的送货单，
                # 而给的理由是假的。并集是单调放松：旧版放行的一个都不会变成拦下。
                # **别改成直接换成 `num_in_text`**：那会把日期分量（「9」对原文「2026.09.16」）
                # 判成找不到，于是月和日整格被丢掉。两条各有各的宽处，取并集。
                if n and n not in src and not num_in_text(n, source_text):
                    bad.append(m)
        if bad:
            # 2026-09-28 铁律 12：只说结果与原因，「请对着原件核」那半句删了；
            # 2026-10-15「可能是模型算出来或编出来的」那半句也删了（不讲 AI 怎么干的活）
            out.append(f"第 {i} 行的数字 {' / '.join(sorted(set(bad)))} 在原文里找不到")
    return out


# ---------------------------------------------------------------- 提取文字

#: 抄字时表格怎么写（2026-12-16 用户「表格抄成 HTML」）：原先让模型写成「|」隔开的一行行字，一格横跨几列的（表头「规 格」下面分
#: 「高度 / 宽度」）只能写成一段，表头比数据行少一格，程序按位置对列整体错一位（订单组1 两张截图次次如此：数量对到空处、行金额
#: 读成单价）。HTML 的 colspan / rowspan 写得出合并格，抄回来当场照 `parsex.html_table_rows` 展开成对齐好的「|」行
#: （`_tables_as_rows`），下游（核对框、整理补行、宽高先后、收件箱、整理页填表）照旧拿「|」行。
TABLE_AS_HTML = ("一格横跨几列、几行的写 colspan / rowspan（表头「规格」下面分「高度」「宽度」两小列，「规格」那一格就写 colspan=\"2\"），"
                 "空着的格也写一个空的 <td></td>；表格外面的字照常一行一行写；")
_HTML_TABLE_RE = re.compile(r"<table\b.*?</table\s*>", re.I | re.S)


def _tables_as_rows(text: str) -> str:
    """抄回来的字里的 HTML 表格 → 一行一行「|」隔开的格（合并格的字记在左上那一格，被它盖住的格留空，同 ParseX 那条路）。
    没有 HTML 表格的（模型照老写法写了「|」）原样交回。"""
    if "<table" not in str(text or "").lower():
        return str(text or "")
    from bll.formats.parsex import html_table_rows

    return _HTML_TABLE_RE.sub(lambda m: "\n" + "\n".join(html_table_rows(m.group(0), keep_width=True)) + "\n",
                              str(text)).strip()


#: 抄字时手写的记号也要抄出来（2026-10-16 比对组组4：订货明细上客户手画了三角，聊天里说「画三角是15厘，其余是10厘」，
#: 员工照三角改了厚度；而视觉模型逐字抄录时把三角当成墨迹丢掉了，连压在三角底下的高度数字也一起丢了）。
#: 记号写成字、跟在那一格后面，下一步填表的模型才看得见；记号本身是什么意思由聊天、临时信息、规则说，这里只管抄。
#: **字的颜色不是记号**（2026-11-03 井字峪S8：料单截图上 B02 那一行是红字，一道线都没有，抄成了「1727（划掉）」，
#: 填表的模型照着把整行去掉；两遍抄字对不上的「划掉」由 `row_guard.reconcile_marks` 去掉）
HANDWRITTEN_MARKS = ("手写或画上去的记号也要抄：三角、圆圈、勾、叉、星号、箭头、划掉的字，"
                     "用括号写在它挨着的那个字或那一格后面（如「2684（画了三角）」「（这一行被划掉）」），"
                     "记号压着的数字照样抄出来；一个数被划掉或涂黑、旁边另写了一个数的，"
                     "就在原来那个位置抄成另写的那个数，后面括号写「（改过）」；"
                     "字是红色、蓝色或别的颜色、加粗、底色不一样，都不是记号，照常抄、不写括号；"
                     "只有一道线从字上穿过去才算划掉；")

#: 抄字时每一条前面的编号（2026-12-14 用户：「pdf 上的编号，比如 1.、a. 抄出来会有千奇百怪的格式，或者自己占一行」）。
#: 回放库里看得到的样子：同一份资质页几次抄出来分别是「（1）」「(1)」，单独占一行。编号怎么写是抄字这一步定的，就在这里说；
#: 编号是什么意思、要不要改成本厂的写法，是后面几步（规则、写法整理）的事，这里只管照抄。
#: 只写在抄字的两份提示词里（整份 PDF 直发、看图），同 `HANDWRITTEN_MARKS`。
LIST_NUMBERS = ("每一条前面的编号（「1.」「a.」「(1)」「①」「一、」这类）照原件上的样子抄：数字、字母、点、括号、顿号都不改写，"
                "原件上没有编号的不要自己加；编号和它后面那句写在同一行，不要单独占一行；")


#: 抄出来的字少到「每页这么多个（去掉空白）」以下就当没抄好（2026-11-08）：先换强一档的千问重抄，还短再交给文档解析服务，
#: 都短就照最长那份（有的图本来就只有几个字，不判成没读出）。锦绣前程桶里一张手写草图，flash 一次只交回「1.2.TI」6 个字
#: 还算读成了，同一张图再抄就是七十多字。要调走 `config/formats.yaml` 的 `transcribe.min_chars` / `transcribe.retry_strong`
TRANSCRIPT_MIN_CHARS = 12


def _transcribe_opts() -> dict:
    """`transcribe` 段（代码层同缺省：升级上来的机器读不到新增的配置段）。"""
    raw = _cfg().get("transcribe") or {}
    try:
        floor = max(0, int(raw.get("min_chars", TRANSCRIPT_MIN_CHARS)))
    except (TypeError, ValueError, AttributeError):
        floor = TRANSCRIPT_MIN_CHARS
    retry = raw.get("retry_strong", True) if isinstance(raw, dict) else True
    if not isinstance(retry, bool):
        retry = str(retry).strip().casefold() not in ("false", "no", "off", "0")
    return {"min_chars": floor, "retry_strong": retry}


def _ink(text: str) -> int:
    """去掉空白之后有几个字。"""
    return len(re.sub(r"\s+", "", str(text or "")))


def _too_short(text: str, pages: int, opts: dict) -> bool:
    return _ink(text) < int(opts["min_chars"]) * max(1, int(pages or 1))


def _picture_flags(got, *, unit: str = "页") -> list[str]:
    """文档解析服务交回的那份里只认出是图的那几页（`parsex.ParseText.picture_pages`）：照实说上面的字没有进来——
    图纸页、照片页它只交一张图（2026-11-08 真跑 25 页外协订单，后 16 页加工图全是这样），别当成整份都读全了。"""
    pages = list(getattr(got, "picture_pages", ()) or ())
    if not pages:
        return []
    from bll.formats.content import _page_list  # noqa: PLC2701 - 同仓，页码怎么列只此一份

    if unit == "页":
        return [f"第 {_page_list(pages)} 页只有图，上面的字没有进来"]
    return [f"第 {_page_list(pages)} {unit}上的字没有读出来"]


def _strong_for(model: str) -> str:
    """抄得太短时换的那一档（`pdf_excel_scan.strong_model`：同一家、文本那一段的模型名）。已经是它、换不了就是空串。"""
    try:
        from bll.formats.pdf_excel_scan import strong_model

        strong = strong_model()
    except Exception:  # noqa: BLE001 - 判不出就不换
        return ""
    return "" if not strong or strong == str(model or "") else strong


def _model_in_use(model: str, *, vision: bool, cfg: dict | None) -> str:
    """这一问实际用的模型名（`model` 空串 = llm.yaml 对应那一段的）：抄字答案缓存的键里要有它。"""
    if str(model or "").strip():
        return str(model).strip()
    try:
        from bll.ai import llm_client

        conf = cfg if cfg is not None else llm_client.load_llm_config()
        return str(((conf or {}).get("vision" if vision else "text") or {}).get("model") or "")
    except Exception:  # noqa: BLE001 - 取不到就当空：键里少一段，照样不会和别的模型混
        return ""


def _cached_transcribe(prompt: str, blobs: list[bytes], model_name: str, ask) -> tuple[dict | None, str, bool]:
    """抄字那一问先看答案缓存（`bll/ai/answer_cache`，跨功能、跨电脑共用）：提示词 + 实际用的模型 + 每张图 / 整份 PDF 的字节
    一字不差才命中。没命中就问（`ask()` 交 `_ask_*_x` 的三格），问成了、抄出来的字不空才存；没成、被截断、被停的不存。"""
    from bll.ai import answer_cache

    icfg = _cfg().get("image") or {}
    key = answer_cache.digest(prompt, model_name, f"{icfg.get('max_edge', 2560)}/{icfg.get('jpeg_quality', 90)}",
                              *(hashlib.sha256(b).hexdigest() for b in blobs))
    hit = answer_cache.get("ocr", key)
    if hit is not None and str(hit.get("text") or "").strip():
        return hit, "", False
    obj, err, transient = ask()
    if not err and isinstance(obj, dict) and str(obj.get("text") or "").strip():
        answer_cache.put("ocr", key, {"text": str(obj["text"])})
    return obj, err, transient


def _vision_text(head: str, images: list[bytes], *, cfg: dict | None, progress, should_stop,
                 model: str = "") -> tuple[str, str, bool]:
    """看图逐字抄：交回 (抄出来的字, 没成的原因, 没成是不是一时的)。
    一次最多交几张图（2026-10-22 实测：平台一次只收 250 个 data URI，`bll/model_limits.py`）：超了分几次问，
    每次说清这是第几页到第几页，抄出来的按页接起来；有一次没成整份算没成（少了几页没人发现比没抄出来糟）。"""
    from bll import model_limits

    step = max(1, model_limits.max_data_uris())
    texts: list[str] = []
    for start in range(0, len(images), step):
        batch = images[start:start + step]
        if len(images) <= step:
            prompt = head + ("。这是多页文件，按页顺序抄，每页开头写「【第 N 页】」。" if len(images) > 1 else "")
        else:
            prompt = head + (f"。这是一份多页文件里的第 {start + 1}～{start + len(batch)} 页，按页顺序抄，"
                             f"每页开头写「【第 N 页】」，N 从 {start + 1} 起。")
        obj, err, transient = _cached_transcribe(
            prompt, batch, _model_in_use(model, vision=True, cfg=cfg),
            lambda: _ask_vision_x(prompt, batch, cfg=cfg, progress=progress, should_stop=should_stop, model=model))
        if err:
            return "", err, transient
        texts.append(_tables_as_rows(str((obj or {}).get("text") or "").strip()))
    return "\n".join(t for t in texts if t).strip(), "", False


def rescue_raw_pdf(content: Content, err: str, *, should_stop=None) -> Content | None:
    """整份直发给千问的那一次没成（填表、整理成文、整理成表）时，把那份 PDF 交给文档解析服务抄成字（2026-11-08）。

    交回一份「正文是抄出来的字、不再挂 PDF」的内容，调用方照有字那一支重来一遍；不该兜（没出错、按了停止、
    没挂 PDF、正文另有字、它用不上或也没读成）回 None，调用方照旧把千问那边的原因交出去。"""
    if not err or err == _STOPPED or content.raw_pdf is None or (content.text or "").strip():
        return None
    import copy

    from bll.formats import parsex

    got = parsex.transcribe(*content.raw_pdf, should_stop=should_stop, why=f"整份直发没成：{err}")
    if not got.ok or not got.text.strip():
        return None
    out = copy.copy(content)
    out.text = got.text
    out.raw_pdf = None
    out.flags = list(content.flags) + _picture_flags(got)
    out.method = (content.method + "；" if content.method else "") + _METHOD_WHOLE_PDF
    out.parts = _parts_with_transcript(content, got.text)
    return out


def extract_text(content: Content, *, cfg: dict | None = None,
                 progress: Callable[[int], None] | None = None,
                 should_stop=None, model: str = "") -> AiText:
    """全文文字。文字版直接给（零 token）；图片 / 没有文字层的页让视觉模型逐字抄录。

    `model`：看图抄字那一支换用的模型名（跑两遍的第二遍，`twice.second_model`）；整份 PDF 直发那一支不用它
    （kimi-k3 不收 file 段）。空串 = 配置里的模型。"""
    out = AiText()
    if not content.ok:
        out.note = content.note
        return out
    out.flags = list(content.flags)
    if content.text.strip() and not needs_transcribe(content):
        # **只有「有文字、而且没有图」才走这条零 token 的近路**（2026-09-20 修）：
        # 原先只判有没有文字，于是「一份文字版 PDF + 一张照片」并起来时，
        # 照片上的字一个都不抄，而这里还照样报「文字是从文件里直接抽出来的」——
        # 交出去的那份文字缺了一整张图的内容，且没有一句话说过（本仓最忌的那种假话）。
        # 有图的一律往下走，抄完再把两半接起来。
        out.text = content.text
        out.method = content.method
        out.ok = True
        out.note = content.note
        if content.has_visual_pages:
            out.needs_review = True
            out.flags.append("有几页没有文字层，那几页的内容不在这份文字里")
        return out
    if content.text.strip() and needs_transcribe(content):
        # 两半都要：文件里本来就有的电子文字 + 图上抄下来的字，接起来一并交出去
        # （2026-10-05 起也含「整份扫描 PDF + 临时信息」：PDF 那一半由 qwen 整份读出来）
        got, _said = transcribe_first(content, cfg=cfg, progress=progress,
                                      should_stop=should_stop, model=model)
        out.text = got.text
        out.method = (got.method or content.method)
        out.needs_review = True
        out.flags = list(got.flags)
        out.ok = bool(out.text.strip())
        out.note = content.note
        return out
    opts = _transcribe_opts()
    if content.raw_pdf is not None:
        # 整份 PDF 直发：平台自己 OCR，比我们渲染成图再打视觉准（2026-09-16 实测：
        # 同一份扫描合同，直发读对合同号，渲染成图那条把年份抄错了一年）
        pdf_prompt = ("请把这份 PDF 里能看到的全部文字逐字抄录下来，按阅读顺序一行一行写；"
                      "表格写成 HTML 表格（<table><tr><td>…</td></tr></table>）：" + TABLE_AS_HTML + "看不清的字写「？」，"
                      + HANDWRITTEN_MARKS + LIST_NUMBERS +
                      "不要补全、不要翻译、不要解释、不要加任何原件上没有的内容。"
                      "只输出一个 JSON 对象：" + _TEXT_REPLY)
        obj, err, transient = _cached_transcribe(
            pdf_prompt, [content.raw_pdf[1]], _model_in_use(_text_model(), vision=False, cfg=cfg),
            lambda: _ask_text_x(pdf_prompt, cfg=cfg, progress=progress, pdf=content.raw_pdf,
                                should_stop=should_stop))
        if err == _STOPPED:
            out.note, out.transient = err, True
            return out
        text = "" if err else _tables_as_rows(str((obj or {}).get("text") or "").strip())
        if err or _too_short(text, content.pages, opts):
            # 千问这一次没成、或者只抄出几个字：整份交给文档解析服务再读一遍（2026-11-08，`parsex` 文件头）
            from bll.formats import parsex

            got = parsex.transcribe(*content.raw_pdf, should_stop=should_stop,
                                    why=err or f"整份读只抄出 {_ink(text)} 个字")
            if got.note == parsex.STOPPED:
                out.note, out.transient = _STOPPED, True
                return out
            if got.ok and _ink(got.text) > _ink(text):
                text, err = got.text, ""
                out.flags.extend(_picture_flags(got))
        if err:
            out.note, out.transient = err, transient
            return out
        if not text:
            out.note = "模型没从这份 PDF 里抄出文字（可能它是空白的，或者扫得太糊）。"
            return out
        out.text, out.method, out.needs_review, out.ok = text, _METHOD_WHOLE_PDF, True, True
        out.note = content.note
        return out
    if content.remote_pdf is not None:
        # 大到整份直发不了、页数又多过渲染上限的扫描件（2026-11-08，`content.Content.remote_pdf`）：先整份交给文档解析服务，
        # 读不成才读渲好的那几页。「后面几页没进来」那几句 `content._read_pdf` 已经写进 flags（原文在 `remote_cut`）：
        # 读成了才拿掉，没读成照留
        from bll.formats import parsex

        got = parsex.transcribe(*content.remote_pdf, should_stop=should_stop, why="整份直发不了、页数超过渲染上限")
        if got.note == parsex.STOPPED:
            out.note, out.transient = _STOPPED, True
            return out
        if got.ok and got.text.strip():
            out.text, out.method, out.needs_review, out.ok = got.text, _METHOD_WHOLE_PDF, True, True
            out.flags = [f for f in out.flags if f not in set(content.remote_cut)] + _picture_flags(got)
            out.note = content.note
            return out
    if not content.images:
        out.note = content.note or "这份文件里既没有文字也没有图。"
        return out

    head = ("请把图上能看到的全部文字逐字抄录下来，按图上的阅读顺序、一行一行写；"
            "表格写成 HTML 表格（<table><tr><td>…</td></tr></table>）：" + TABLE_AS_HTML + "看不清的字写「？」，"
            + HANDWRITTEN_MARKS + LIST_NUMBERS +
            "不要补全、不要翻译、不要解释、不要加任何图上没有的内容。"
            "只输出一个 JSON 对象：" + _TEXT_REPLY)
    images = list(content.images)
    text, err, transient = _vision_text(head, images, cfg=cfg, progress=progress,
                                        should_stop=should_stop, model=model)
    if err == _STOPPED:
        out.note, out.transient = err, True
        return out
    if ((err and not transient) or (not err and _too_short(text, len(images), opts))) and opts["retry_strong"]:
        # **抄出来太短、或者没按格式回答，先换强一档再抄一遍**（2026-11-08）：锦绣前程桶里一张手写草图，flash 一次只交回
        # 「1.2.TI」6 个字还算读成了，同一张图再抄就是七十多字；强一档的 max 两遍都稳。只换模型名、不换家
        # （同 `pdf_excel_scan.strong_model`）。网断了、限流这种一时的不换（换了也一样），直接往下兜底
        strong = _strong_for(model)
        if strong:
            again, err2, _t2 = _vision_text(head, images, cfg=cfg, progress=progress,
                                            should_stop=should_stop, model=strong)
            if err2 == _STOPPED:
                out.note, out.transient = err2, True
                return out
            if not err2 and _ink(again) > _ink(text):
                text, err = again, ""
    if err or _too_short(text, len(images), opts):
        # 千问没成、或者两档都只抄出几个字：交给文档解析服务再读一遍（2026-11-08，`parsex` 文件头）。
        # 它读出来的比千问那份长才用；它也读不成就照千问那份（没成照旧说千问那边的原因）
        from bll.formats import parsex

        got = parsex.transcribe_images(images, should_stop=should_stop,
                                       why=err or f"抄出来只有 {_ink(text)} 个字")
        if got.note == parsex.STOPPED:
            out.note, out.transient = _STOPPED, True
            return out
        if got.ok and _ink(got.text) > _ink(text):
            text, err = got.text, ""
            out.flags.extend(_picture_flags(got, unit="张图"))
    if err:
        out.note, out.transient = err, transient
        return out
    if not text:
        out.note = "模型没抄出文字（图太糊、太斜，或者图上本来没有字）。"
        return out
    out.text = text
    out.method = _METHOD_IMAGE_TEXT
    out.needs_review = True
    out.ok = True
    out.note = content.note
    return out


# ---------------------------------------------------------------- 读出全部有用信息

@dataclass
class AiDoc:
    """一份文件里**所有有用的信息**：一格一值的字段 + 几张表 + 成段的文字。

    2026-09-16 用户：「现在对于转 excel 的定义可能有歧义，我不仅仅需要数字内容，
    更需要加工要求等文字信息，这些 qwen3.8 的网页版也没有给我提取，
    想办法让它提取所有有用的信息。」

    **病根是结构，不是模型**：`to_table` 给模型的是一张平表 {headers, rows}，
    而单据上最要紧的那几样根本装不进表格——加工要求是整段话、合同号与订货时间是一格一值、
    提货方式是两个勾。结构里没有它们的位置，模型就必然不给。同一份金昌达合同，
    平表那条抄回来的 8 个表头里一个字段都没有，用户原话「这次是文字一点都没提取出来」。
    换成这份结构之后实测（qwen3.8-flash，真合同）一次抄全：12 个字段 + 整段加工要求 +
    备注条款 + 供方账户。

    `needs_review` 恒 True：数字回查只证明「这个数在原文里出现过」，证明不了它落在对的格
    （同 `AiTable` 的口径，见 `check_numbers`）。
    """

    doc_type: str = ""
    #: [(字段名, 值)]，一格一值的那些
    fields: list[tuple[str, str]] = field(default_factory=list)
    #: [(这张表是什么, 表头, 行)]
    tables: list[tuple[str, list[str], list[list[str]]]] = field(default_factory=list)
    #: [(这段文字是什么, 整段原文)]
    texts: list[tuple[str, str]] = field(default_factory=list)
    note: str = ""
    method: str = ""
    needs_review: bool = True
    flags: list[str] = field(default_factory=list)
    ok: bool = False

    @property
    def main_table(self) -> tuple[str, list[str], list[list[str]]] | None:
        """行最多的那张表（产物里「内容」那一页摆的就是它）。"""
        return max(self.tables, key=lambda t: len(t[2]), default=None)


#: 问法。**texts 那一条要专门催**——实测不催就只回数字表（用户报的正是这个）
_DOC_TEMPLATE = (
    '只输出一个 JSON 对象：'
    '{"doc_type": "这是什么（合同 / 订单 / 料单 / 报价单 / 报表 / 其他）", '
    '"fields": [{"name": "字段名，照单据上的叫法", "value": "值"}], '
    '"tables": [{"title": "这张表是什么", "headers": ["列名", ...], "rows": [["格", ...], ...]}], '
    '"texts": [{"title": "这段文字是什么（加工要求 / 付款方式 / 备注 / 条款 / 说明）", '
    '"body": "整段原文"}], '
    '"note": "一句话说明"}。'
    '规则：'
    '1. 值逐字照抄原文，不换算、不补全、不润色；原文里没有的一律不写，'
    '也不要写「无」「未提供」这类占位话。'
    '2. fields 放一格一值的信息：需方、供方、项目名称、订货时间、交货时间、'
    '提货方式、合计金额、预付定金、应结算货款、联系人、电话、地址、开户行，'
    '单据上有什么就抄什么。'
    '3. texts 放成段的文字：加工要求、技术要求、付款方式、条款、备注、说明。'
    '这一项最容易漏，务必找全——它们常在表格右边的一整栏里，或者表格下方。'
    '4. tables 放表格，一份单据上有几张就写几张。'
    '5. 宁可多抄，不要漏抄；但绝不许编。'
)


#: 原文来自 CAD 图纸时给 `to_document` 的提示（2026-09-22）。图纸的正文是「模块整理的玻璃清单」+
#: 「每张小图」+ 散着的标注文字，和一份单据长得完全不一样；不说清骨架，模型会把散句当成内容乱摆。
_DRAWING_HINT = (
    "这份原文来自 CAD 图纸。开头「模块从图上读出的玻璃清单」那几行是程序按块属性 / 轮廓整理的"
    "逐片明细（玻璃编号 | 数量 | 宽 | 高 | 玻璃配置 | 加工图号 | 备注 | 在哪几张小图上 | 要注意的），"
    "照它出一张表、一片一行；「每张小图」那几行每行是一张小图（序号 | 图号 | 图名 | 比例 | 日期 | 项目 | "
    "玻璃配置 | 技术要求），也出一张表、一张小图一行。后面「图上的文字」是散着的标注：图签里的"
    "项目名称、图号、日期、单位放进 fields；技术要求、加工要求、说明这类成段的话按它属于哪张小图归好、"
    "放进 texts（title 写清是哪张小图的什么）；纯尺寸数字和「W」「H」这种字面标注不要单独列。"
    "写着「-」的格子就是图上没有，别补。"
)


#: 图纸先单独过了一层、这一层拿到的是「别的文件 + 图纸信息」时的提示（2026-09-23）
_MIXED_HINT = (
    "原文末尾那段「图纸信息」是图纸先单独按图纸规矩整理出来的（不是原件）：逐片、尺寸、"
    "数量以料单 / 单据那几份为准，图纸信息只用来补加工要求、玻璃配置、项目名称，对不上的写进 texts 说明；"
    "「图纸上由程序整理的清单」那一段是确定性读出来的骨架，可以照它出一张表。"
)


#: 整理页「临时信息」和文件一起交进来时多给的那一句（2026-10-05 用户拍板：冲突时以临时信息为准）。
#: 只有临时信息旁边真有文件的字时才给（`content.notes_beside_files`）；不写临时信息时提示词一个字节不变。
#: 同 `ai_form._NOTES_RULES` 那两条一个意思（那边是编号的规则块，这边整理成文 / 成表没有编号，写成一段）。
_NOTES_HINT = (
    "原文里标着「第 N 份 / 共 M 份：临时信息」的那一份不是单据原件，是用户自己在整理页上手写的更正或补充："
    "它和别的文件对不上时以临时信息为准——一格一个值的（交货时间、需方、电话这类）取临时信息里写的那个，"
    "它明确改了哪一行明细（点名了编号，或者说清了是哪一行），那一行就按它改；它没提到的，照文件抄。"
)


#: 原文之后再说一遍（2026-10-06，同 `ai_form._TAIL_NOTES`）：这两条路原先在原文之后什么都不复述，
#: 那句「以临时信息为准」隔着整份原文，长件里模型动笔前最后看到的是原件落款。只在有临时信息旁边有文件时接
_NOTES_TAIL = "\n（再说一遍：标着「临时信息」的那一段是用户手写的更正，它和文件对不上时以临时信息为准。）"

#: 临时信息里另有「审单详情里人定的」那一段时多给的那一句（2026-12-12，同 `ai_form._DECIDED_RULE` 一个意思）。
#: 只在那一段在场时给（`content.notes_decided`）；没有时提示词逐字节不变
_DECIDED_HINT = (
    "临时信息里「审单详情里人定的」那几行，是人看过几份文件的不同说法之后定下的：这一项照它写；"
    "文件里写着括号里那种说法的地方一律按定下的改写，不照抄；定的是「否」「无」的，文件里关于这一项的那句不写进去。"
)
_DECIDED_TAIL = "\n（「审单详情里人定的」那几项照定下的写，文件里括号里那种说法不照抄。）"


def _notes_hint(content: Content) -> str:
    """`_NOTES_HINT`（临时信息旁边有文件的字时），另有人定的那一段时再接 `_DECIDED_HINT`；都没有回空串。"""
    if not notes_beside_files(content):
        return ""
    return _NOTES_HINT + (_DECIDED_HINT if notes_decided(content) else "")


def _notes_tail(content: Content) -> str:
    if not notes_beside_files(content):
        return ""
    return _NOTES_TAIL + (_DECIDED_TAIL if notes_decided(content) else "")


def _probe(content: Content) -> str:
    """按客户挑规则时找客户名的那段字（`conversion_context.probe_text`，与填单据那条同一份）。"""
    from bll.formats.conversion_context import probe_text

    return probe_text(content)


def from_drawing(content: Content) -> bool:
    """这份内容是不是从 CAD 图纸读出来的（几份并在一起时看正文里有没有那段清单的标题）。"""
    from bll.formats.drawing_sheets import LIST_TITLE

    return content.fmt == "drawing" or LIST_TITLE in (content.text or "")


def _rules_for_prompt(layout_key: str, *, drawing: bool, probe: str) -> str:
    """规则与公司知识那一段（`assemble`，与别的几条模型路同一个挑法）：返回接进提示词的那一段。
    什么都没挑到时那一段是空串——提示词与以前逐字相同。2026-10-05 起 `to_table`（订货明细）与 `to_document`
    整份 PDF / 看图那两支用它；`to_document` 文字那一支照旧在原处自己挑（那一支的提示词一个字不动）。
    2026-10-15：知识层那句（略去了几页之类）只进日志，不再说给人听（不讲 AI 怎么干的活）。"""
    from bll.knowledge.assemble import Context as _KnowledgeContext, assemble as _assemble_knowledge

    knowledge = _assemble_knowledge(_KnowledgeContext(feature="format", layout=layout_key,
                                                      drawing=drawing, text_probe=probe))
    _log_knowledge(knowledge.note)
    return ("\n" + knowledge.text + "\n") if knowledge.text else ""


def _log_knowledge(note: str) -> None:
    """知识层的那句说明（略去了几页、快照过旧…）只进日志（2026-10-15）。"""
    if note:
        print(f"[ai_convert] {note}", file=sys.stderr, flush=True)


def _parts_with_transcript(content: Content, text: str) -> list:
    """抄出来的字也要进 `parts`，不只进 `text`（2026-10-06 修）。

    `parts` 是几份并起来时每份各自的内容；图纸先单独过一层（`drawing_brief.prepare_mixed`）时
    第二层的正文是**按 parts 重拼的**。原先抄出来的字只接在 `text` 上，那一份照片在 parts 里仍是
    「没有字、只有图」，重拼时只剩一行标题——照片上的内容整段不见，而且一句话都不说。
    只有一份是图时就把字写回那一份（标题还是它的文件名）；几份图一起抄的，抄出来的是一整段，
    另起一份「视觉抄录」排在临时信息前面。图仍留在原处（别的地方要用它们画预览）。"""
    import copy

    from bll.formats.content import NOTES_METHOD

    parts = list(getattr(content, "parts", None) or [])
    if not parts:
        return parts
    visual = [i for i, p in enumerate(parts)
              if (p.images or getattr(p, "raw_pdf", None) is not None) and not (p.text or "").strip()]
    if len(visual) == 1:
        one = copy.copy(parts[visual[0]])
        one.text = text
        parts[visual[0]] = one
        return parts
    extra = Content(path="视觉抄录", kind="text", fmt="txt", text=text, ok=True,
                    method=_METHOD_IMAGE_TEXT)
    at = len(parts) - 1 if getattr(parts[-1], "method", "") == NOTES_METHOD else len(parts)
    parts.insert(at, extra)
    return parts


def transcribe_first(content: Content, *, cfg: dict | None = None,
                     progress: Callable[[int], None] | None = None,
                     should_stop=None, model: str = "", why: list | None = None) -> tuple[Content, str]:
    """**只有图的内容，先让视觉模型逐字抄一道**，再把抄出来的文字当正文用。

    返回 `(带上文字的 Content, "")`；不是纯图、或抄不出来时原样返回。第二格 2026-10-15 起恒为空串
    （「先让视觉模型把图上的字抄了一道」那句与抄不出来的说明都不再说给人听，用户：不讲 AI 怎么干的活）；
    形状留着，调用方照旧拆两格。`why`：给了一个列表，抄不出来时把原因（只给程序看）追加进去——跑两遍的第二遍
    据此认「模型服务说这个模型没开通」（`twice.mark_unavailable`），不是给人看的。

    2026-09-18 用户：「图片直接转化为 excel，中间没有自动提取文字。」
    **这不是省事，是准确度**——本仓 2026-08-27 的实测口径写着：视觉模型**抽结构化业务
    数据不可靠**（对真实回传合同两轮实测，6 个字段最好只对 1 个，还编造过不存在的公司名），
    而**逐字抄录是准的**（2026-09-16：一张 12 行合成表 → 文字 14.0 秒 214 字全对）。
    所以「看图直接吐 JSON」是把模型摆在它最不擅长的位置上；拆成两步——
    视觉只管抄字、文字模型只管把字排进结构——每一步都落在各自擅长的那一格。

    **抄出来的东西恒 `needs_review`**：它毕竟是模型认的，不是文件里本来就有的电子文字
    （8-27 那条护栏不放宽；2026-10-15 起只是标志，不再写成一句话进产物）。

    2026-10-05：「一份整页扫描的 PDF + 临时信息」那种内容（`raw_pdf` 挂着、正文只有临时信息）
    也在这里抄——让 qwen 整份读那份 PDF（平台自己 OCR，比渲染成图再看准），抄出来的接在
    临时信息**前面**、标题照「第 1 份」写，抄完把 `raw_pdf` 摘掉（内容已经在正文里了）。
    图上抄出来的字遇到临时信息时同样插在它前面：临时信息永远是最后那一段。
    """
    pdf_beside = _pdf_beside_text(content)
    if not content.images and not pdf_beside:
        return content, ""
    # **有图就抄，别因为「已经有文字」就早退**（2026-09-20）：几份并在一起时，
    # 一份文字版 PDF + 一张照片这种组合里，正文是那份 PDF 的，照片的内容**一个字都没进来**，
    # 而 `to_document` 看到有文字就走文字那条、图整个被无视——照片就此静默消失。
    # 现在：图上的字照抄，抄出来的**接在已有正文后面**（原有的一个字不动）。
    import copy
    from pathlib import Path

    from bll.formats.content import notes_block_at

    shot = copy.copy(content)
    shot.text = ""                       # 让 extract_text 走「看图抄录」/「整份读 PDF」那一支
    said = extract_text(shot, cfg=cfg, progress=progress, should_stop=should_stop, model=model)
    if not said.ok or not said.text.strip():
        # 抄不出来就照旧往下走（总比什么都不出强）；为什么没抄出来只进日志（2026-10-15 不再说给人听）
        print(f"[ai_convert] 图上的字没抄出来：{said.note or '没回字'}", file=sys.stderr, flush=True)
        if why is not None:
            why.append(str(said.note or ""))
        return content, ""

    got = copy.copy(content)
    if pdf_beside:
        parts = list(content.parts or [])
        first = Path(parts[0].path).name if parts and parts[0].path else content.raw_pdf[0]
        head = (f"【第 1 份 / 共 {max(2, len(parts))} 份：{first}】\n"
                "【以下是这份扫描件上的字】\n")
        got.raw_pdf = None               # 内容已经在正文里了，别再挂一遍
    else:
        head = "【以下是图片 / 扫描页上的字】\n"
    cut = notes_block_at(content)
    if cut >= 0:
        # 临时信息永远是最后一段：抄出来的插在它前面（它前面那些原有的字一个不动）
        before = content.text[:cut].rstrip()
        got.text = (before + "\n\n" if before else "") + head + said.text + "\n\n" + content.text[cut:]
    elif content.text.strip():
        got.text = content.text.rstrip() + "\n\n" + head + said.text
    else:
        got.text = said.text
    got.parts = _parts_with_transcript(content, head + said.text)
    # `said.flags` 本来就从 `content.flags` 起头（`extract_text` 第一步抄了一份）：原先两份直接相加，每一句都说两遍
    #（2026-11-08 顺手去重）。整份交给文档解析服务读成了（`remote_pdf`），「后面几页没进来」那几句不成立，拿掉
    drop = set(content.remote_cut) if (content.remote_pdf is not None and said.method == _METHOD_WHOLE_PDF) else set()
    got.flags = [f for f in dict.fromkeys(list(content.flags) + list(said.flags)) if f not in drop]
    if drop:
        got.remote_pdf, got.remote_cut = None, []    # 整份已经在正文里了，别再交一遍
    # 2026-10-15：「这份的文字是视觉模型逐字抄出来的…数字回查查的是抄出来的这份文字」那句删了——
    # 当初它是为了不让「数字回查：每个数字都找得到」被读成「和原图对过了」；那句回查的话现在也不说了
    got.method = (content.method or "") + "；" + (said.method or _METHOD_IMAGE_TEXT)
    return got, ""


def _pdf_beside_text(content: Content) -> bool:
    """整份 PDF 挂着、正文里**另有字**（临时信息）——PDF 的内容还不在正文里，要先抄。"""
    return content.raw_pdf is not None and not content.images and bool((content.text or "").strip())


def needs_transcribe(content: Content) -> bool:
    """这份内容里有没有「还不在正文里、要先抄成字」的东西（2026-10-05）：图，或者正文另有字时挂着的整份 PDF。

    凡是「正文有字就只发字」的地方，都要先过这道判据、过了就先 `transcribe_first`——否则图 /
    扫描件就在有字那一支里被静默丢掉（复核实跑抓到的：一份扫描件 + 一句临时信息，模型只看到那一句）。
    只有整份 PDF、正文空着的（单份扫描件老路）不算：那条路本来就把 PDF 交给模型，不必先抄。
    """
    return bool(content.images) or _pdf_beside_text(content)


def to_document(content: Content, *, cfg: dict | None = None,
                progress: Callable[[int], None] | None = None,
                should_stop=None) -> AiDoc:
    """把一份文件读成 `AiDoc`——字段 + 表 + 成段文字，不只是一张数字表。

    没有钉死版式（用户在第二个框里选「不指定」）时走这条。选了厂里版式的走 `ai_form`
    那条：那边是往真模板的格子里填，结构由模板说了算。
    """
    out = AiDoc()
    if not content.ok:
        out.note = content.note
        return out
    # **只有图的先抄一道文字**（2026-09-18 用户点名）：看图直接吐结构化 JSON 是视觉模型
    # 最不擅长的活（8-27 实测 6 个字段最好只对 1 个），逐字抄录才是它准的那一格。
    content, _said = transcribe_first(content, cfg=cfg, progress=progress,
                                      should_stop=should_stop)
    out.flags = list(content.flags)
    # 图纸和别的文件一起时，图纸先单独过一层图纸规矩（2026-09-23，同 ai_form.fill_doc_form）
    from bll.formats.drawing_brief import prepare_mixed

    content, brief, said_mixed = prepare_mixed(content, cfg=cfg, progress=progress,
                                               should_stop=should_stop)
    out.flags.extend(f for f in said_mixed if f not in out.flags)
    mixed = brief is not None and brief.ok
    from bll.formats.content import recap

    content = recap(content)        # 抄录与图纸拼接之后再控一次字数（2026-10-06，同 fill_doc_form）
    out.flags.extend(f for f in content.flags if f not in out.flags)

    if content.kind in ("sheet", "csv") and content.grids:
        # 本来就是表：逐格照搬，**不叫模型**（省 token、也不可能编）。
        # 比老的 `to_table` 还多一样：那边只摆第一张工作表，这边几张摆几张。
        for name, grid in content.grids:
            if not grid:
                continue
            heads = [c or f"列{i + 1}" for i, c in enumerate(grid[0])]
            rows = [list(r) for r in grid[1:]]
            if heads and rows:
                out.tables.append((name or "表格", heads, rows))
        if not out.tables:
            out.note = content.note or "这份表里一行内容都没有。"
            return out
        out.ok, out.method, out.needs_review = True, "直接摆表", False
        out.note = content.note
        return out

    if content.text.strip():
        hint = ""
        if content.grids:
            hint = ("原文里有几段标着「表 N（列已经按版面对齐，以这一份为准）」，"
                    "那是按页面版面划出来的表格，列与行是准的，以它们为准。")
        if from_drawing(content) and not mixed:
            # 2026-09-22 用户「提取文字这个功能也要过模型……信息的对应是需要自动切割和语义理解的」：
            # 图上的文字是散着的标注，得告诉模型开头那两段是程序整理的骨架、散文字要按语义归位
            hint += _DRAWING_HINT
        if mixed:
            hint += _MIXED_HINT
        hint += _notes_hint(content)     # 2026-10-05：临时信息与文件冲突时以临时信息为准（2026-12-12 另有人定的那一段）
        # 规则与公司知识（2026-09-26 知识层，2026-09-30 规则并进来）：整理成文没有版式，只带「都适用」的
        # 规则与页；原文来自 CAD 图纸时图纸那一族规则也带（2026-09-23「只要是 CAD 格式的都要走图纸规则」）
        from bll.knowledge.assemble import Context as _KnowledgeContext, assemble as _assemble_knowledge

        knowledge = _assemble_knowledge(_KnowledgeContext(
            feature="format", layout="", drawing=from_drawing(content) and not mixed,
            text_probe=_probe(content)))
        if knowledge.text:
            hint += "\n" + knowledge.text + "\n"
        _log_knowledge(knowledge.note)
        obj, err = _ask_text("下面是从一份文件里抽出来的文字。请把其中所有有用的信息整理出来，"
                             "不要只挑数字。" + hint + _DOC_TEMPLATE
                             + "\n\n【原文开始】\n" + content.text + "\n【原文结束】"
                             + _notes_tail(content),
                             cfg=cfg, progress=progress, should_stop=should_stop)
        method = _METHOD_ORGANIZE_TEXT
    elif content.raw_pdf is not None:
        # 整份 PDF 直发、看图那两支也带规则（2026-10-05）：原先只有文字那一支带，格式页「转换规则」小窗
        # 说「下一次会带 N 条」，对扫描件就成了假话。没有原文可查命中词，客户专用的不带
        rules = _rules_for_prompt("", drawing=False, probe="")
        obj, err = _ask_text("请把这份 PDF 里所有有用的信息整理出来，不要只挑数字。"
                             + rules + _DOC_TEMPLATE, cfg=cfg, progress=progress,
                             pdf=content.raw_pdf, should_stop=should_stop)
        method = _METHOD_WHOLE_PDF
        rescued = rescue_raw_pdf(content, err, should_stop=should_stop) if err else None
        if rescued is not None:
            # 整份直发没成：文档解析服务抄成了字，照有字那一支整理（2026-11-08）
            return to_document(rescued, cfg=cfg, progress=progress, should_stop=should_stop)
    elif content.images:
        rules = _rules_for_prompt("", drawing=False, probe="")
        obj, err = _ask_vision("请把图上所有有用的信息整理出来，不要只挑数字。" + rules + _DOC_TEMPLATE,
                               content.images, cfg=cfg, progress=progress,
                               should_stop=should_stop)
        method = _METHOD_ORGANIZE_IMAGE
    else:
        out.note = content.note or "这份文件里既没有文字也没有图。"
        return out
    if err:
        out.note = err
        return out

    obj = obj or {}
    out.doc_type = _s(obj.get("doc_type"))
    # fields 要得住两种形状：[{name, value}, ...] 与 {名: 值}。**模型时不时回后一种**，
    # 只认前一种就会把整份字段静默丢光（而它长得和「这份单据上没有字段」一模一样）
    raw_fields = obj.get("fields")
    if isinstance(raw_fields, dict):
        out.fields = [(_s(k), _s(v)) for k, v in raw_fields.items() if _s(k) and _s(v)]
    else:
        out.fields = [(_s(f.get("name")), _s(f.get("value")))
                      for f in (raw_fields or [])
                      if isinstance(f, dict) and _s(f.get("name")) and _s(f.get("value"))]
    raw_texts = obj.get("texts")
    if isinstance(raw_texts, dict):
        out.texts = [(_s(k) or "一段文字", _s(v)) for k, v in raw_texts.items() if _s(v)]
    else:
        out.texts = [(_s(t.get("title")) or "一段文字", _s(t.get("body")))
                     for t in (raw_texts or []) if isinstance(t, dict) and _s(t.get("body"))]
    raw_tables = list(obj.get("tables") or [])
    if not raw_tables and (obj.get("headers") or obj.get("rows")):
        # 回成了平表 {headers, rows}（旧形状）：收下当成一张表，别整份丢掉
        raw_tables = [{"title": _s(obj.get("note")) or "内容", "headers": obj.get("headers"),
                       "rows": obj.get("rows")}]
    for raw in raw_tables:
        if not isinstance(raw, dict):
            continue
        heads = [_s(h) for h in (raw.get("headers") or [])]
        rows: list[list[str]] = []
        for r in (raw.get("rows") or []):
            if isinstance(r, list):
                cells = [_s(c) for c in r][:len(heads)]
                rows.append(cells + [""] * (len(heads) - len(cells)))
            elif isinstance(r, dict):
                rows.append([_s(r.get(h)) for h in heads])
        if heads and rows:
            out.tables.append((_s(raw.get("title")) or "表格", heads, rows))
    if not (out.fields or out.tables or out.texts):
        out.note = "模型没从这份文件里读出内容（原文可能是空的；或者模型这次没答好）。"
        return out

    out.ok, out.method, out.needs_review = True, method, True
    # 哪几个字段是按整理页的临时信息填的（2026-10-05）：程序回原文比，不问模型（判据见 content.py）；
    # 叫法用模型给这个字段起的名字——整理成文没有模板，产物上那一格就叫这个
    said_notes = notes_filled_line(content, out.fields)
    if said_notes:
        out.flags.append(said_notes)
    bits = [content.note]
    if out.doc_type:
        bits.append(f"看着是{out.doc_type}")
    bits.append(f"读出 {len(out.fields)} 个字段、{len(out.tables)} 张表、{len(out.texts)} 段文字")
    if content.text.strip():
        # 数字回查照跑（查不到的逐行进 flags，那是数据）；「数字回查：…」那句话不说了（2026-10-15）
        for _title, _heads, rows in out.tables:
            out.flags.extend(check_numbers(rows, content.text))
    out.note = "。".join(b for b in bits if b)
    return out


def _s(value) -> str:
    """模型回的一格 → 干净字符串。**占位话当成没有**（铁律 3：缺值如实说，不摆「无」）。

    词表是 `PLACEHOLDERS` 一份（2026-09-23 与 `ai_form._s` 收口，见那份的说明）。
    """
    if value is None:
        return ""
    text = str(value).strip()
    return "" if is_placeholder(text) else text


# ---------------------------------------------------------------- 整理成表

#: 一格里拿来分段的记号：只去掉写着本厂资料的那一截，别的照留
_SEGMENT_SPLIT_RE = re.compile(r"(?<=[；;。\n])")
#: 厂里版式的表体里不该出现的本厂资料（厂名不算：备注里写「本厂」「我司」的说法也会撞上）
_OWN_IN_ROWS = ("tax_id", "address", "phone", "bank_name", "bank_account")


def strip_own_marks(rows: list[list[str]]) -> int:
    """厂里版式的表体（订货明细这类）：格子里抄进了本厂自己的账号、税号、电话、地址，那一截去掉，返回动了几格。

    2026-10-14 真跑：一份合同 PDF 转订货明细两遍，前两行的「备注」都抄进了整段加工要求和供方的开户行与账号
    ——数字回查拦不住（那串数本来就在原文里，是落款上我方的账号）。规则写了「不写进备注」，这里是程序那一道。"""
    from bll import company

    marks = company.own_marks(_OWN_IN_ROWS)
    if not marks:
        return 0
    changed = 0
    for row in rows:
        for i, cell in enumerate(row):
            text = str(cell or "")
            if not text or not any(m in company.bare(text) for m in marks):
                continue
            parts = [p for p in _SEGMENT_SPLIT_RE.split(text) if p]
            kept = [p for p in parts if not any(m in company.bare(p) for m in marks)]
            row[i] = "".join(kept).strip()
            changed += 1
    return changed


def to_table(content: Content, *, cfg: dict | None = None,
             layout: ExcelLayout | None = None,
             progress: Callable[[int], None] | None = None,
             should_stop=None, model: str = "") -> AiTable:
    """把内容整理成一张表。Excel / CSV 直接摆；文字与图片交给 qwen。

    `layout`：用户在「导出 Excel 的格式」里选的厂里单据版式；给了就把那套表头钉死。
    `model`（2026-11-13 订货明细跑两遍）：换用的模型名，空串 = 照配置（`_text_model()` / vision 段）。
    """
    out = AiTable()
    if not content.ok:
        out.note = content.note
        return out
    out.flags = list(content.flags)
    if layout is not None and layout.key:
        out.layout = layout.key
        if not layout.ok:
            out.flags.append(layout.why or f"版式「{layout.key}」用不了，这一次按不指定整理")
    fcfg = cfg if cfg is not None else _cfg()
    tcfg = fcfg.get("table") or {}
    max_rows = int(tcfg.get("max_rows", 2000))
    max_cols = int(tcfg.get("max_cols", 60))
    pinned = layout.columns if (layout is not None and layout.ok) else []

    if content.kind in ("sheet", "csv") and content.grids and not pinned:
        # 本来就是表：直接摆（第一张表的第一行当表头），不叫模型、零 token、不可能编。
        # 后面几张表头逐格一样的接在一起摆（一张表跨了几张工作表，2026-12-07 用户第 10 条）
        from bll.check.table_read import join_sheets

        joined = join_sheets(content.grids)
        names, grid = joined[0]
        headers = [c or f"列{i + 1}" for i, c in enumerate(grid[0])] if grid else []
        _fit(out, headers, [list(r) for r in grid[1:]], max_rows, max_cols)
        out.method = "直接摆表"
        out.needs_review = False
        out.ok = bool(out.headers)
        out.note = ("工作表" + "".join(f"「{n}」" for n in names)
                    + (f"；另有 {len(joined) - 1} 张工作表没有一起摆" if len(joined) > 1 else ""))
        return out

    if content.text.strip() and needs_transcribe(content):
        # **有字、又有还不在正文里的图 / 扫描件：先抄成字再整理**（2026-10-05 复核改，见文件头）。
        # 下面那一支看到有字就只发字——不先抄，图与扫描件就被静默丢掉。
        # 只有图、没有字的不进这里：那条照旧走看图整理（行为不变）。
        content, _said = transcribe_first(content, cfg=cfg, progress=progress,
                                          should_stop=should_stop)
        from bll.formats.content import recap

        content = recap(content)    # 抄出来的字接进来之后再控一次字数（2026-10-06）
        out.flags.extend(f for f in content.flags if f not in out.flags)

    layout_block = prompt_block(layout) if (layout is not None and layout.ok) else ""
    if layout_block:
        template = layout_block + "\n只输出一个 JSON 对象：" \
                   '{"headers": [...], "rows": [["格", ...], ...], "note": "一句话说明这张表是什么"}。' \
                   "headers 原样照抄上面那几列。"
    else:
        template = ('只输出一个 JSON 对象：{"headers": ["列名", ...], "rows": [["格", ...], ...], '
                    '"note": "一句话说明这张表是什么"}。规则：1. 数字与文字逐字照抄原文，不换算、不补全；'
                    '2. 原文里没有的格填 null，绝不编一个数；3. 每行的格数与表头一致；'
                    '4. 若内容不是表，就按「项目 / 内容」两列整理成键值表。')
    # 规则与公司知识（2026-10-05 接上装配）：订货明细（`layout_key="detail"`）走这一条，此前**一次都不经过
    # `assemble`**——「都适用」的、明细自己的、图纸那一族一条都没发过。照别的几条模型路一样挑：
    # 版式就是这一种、原文来自 CAD 图纸时图纸那一族也带、客户专用的按原文命中。三个分支（文字 / 整份 PDF / 看图）都带，
    # 接在版式那一段之前；挑不到任何东西时提示词与以前逐字相同。「各种单据」那几条（需方 / 项目名称 / 加工要求 /
    # 提货方式，明细表上没有这几格）同日用户拍板**不带**，判据在装配那一份词表（`knowledge.model.DOC_LAYOUTS`）。
    # 不给版式时不挑（应用里走到这儿的一律带着版式，`any_export._organize`；不指定版式的走 `to_document`）
    if layout is not None:
        template = _rules_for_prompt(layout.key, drawing=from_drawing(content), probe=_probe(content)) + template

    if content.text.strip():
        hint = ""
        if content.grids:
            hint = ("原文里有几段标着「表 N（列已经按版面对齐，以这一份为准）」，"
                    "那是按页面版面划出来的表格，列与行是准的——整理时以它们为准，"
                    "别照没对齐的那段纯文字重排。")
        hint += _notes_hint(content)     # 2026-10-05：临时信息与文件冲突时以临时信息为准（2026-12-12 另有人定的那一段）
        prompt = ("下面是从一份文件里抽出来的文字，请把其中的内容整理成一张表。"
                  + hint + template + "\n\n【原文开始】\n" + content.text + "\n【原文结束】"
                  + _notes_tail(content))
        obj, err = _ask_text(prompt, cfg=cfg, progress=progress, should_stop=should_stop, model=model)
        method = _METHOD_ORGANIZE_TEXT
    elif content.raw_pdf is not None:
        obj, err = _ask_text("请把这份 PDF 里的内容整理成一张表。" + template,
                             cfg=cfg, progress=progress, pdf=content.raw_pdf,
                             should_stop=should_stop, model=model)
        method = _METHOD_ORGANIZE_PDF
        rescued = rescue_raw_pdf(content, err, should_stop=should_stop) if err else None
        if rescued is not None:
            # 整份直发没成：文档解析服务抄成了字，照有字那一支整理（2026-11-08）
            return to_table(rescued, cfg=cfg, layout=layout, progress=progress, should_stop=should_stop,
                            model=model)
    elif content.images:
        prompt = ("请把图上的内容整理成一张表。" + template
                  + ("这是多页文件，各页的行按顺序接在同一张表里。"
                     if len(content.images) > 1 else ""))
        obj, err, _transient = _ask_vision_x(prompt, content.images, cfg=cfg, progress=progress,
                                             should_stop=should_stop, model=model)
        method = _METHOD_ORGANIZE_IMAGE
    else:
        out.note = content.note or "这份文件里既没有文字也没有图。"
        return out
    if err:
        out.note = err
        return out

    said_heads = [str(h) if h is not None else "" for h in ((obj or {}).get("headers") or [])]
    headers = list(pinned) if pinned else said_heads
    raw_rows = (obj or {}).get("rows") or []
    rows: list[list[str]] = []
    # **钉死版式时按列名对位，不按位置贴**（2026-09-16 对抗式复核查出）：
    # 原先把模型回的表头整份丢弃、行却仍按原位置贴，于是模型少回一列就整行系统性错位
    # （宽度落进「高度」、数量落进「宽度」、金额落进「单价」…），而唯一的提示是
    # 「已经按版式那一份摆正」——代码只换了表头文字，**没有做任何摆正**，这句话本身
    # 说的是一件没发生的事。模型自己回的列名明明在手上，按名字对位是确定性的活（铁律 1）。
    # **判据是「对得上的那几列还在不在原来的位置」**，不是列数、也不是名字像不像：
    # 提示词钉的就是这个列序，模型多半只是把列名简写了（「高」= 「高度H（mm）」），
    # 这时守着位置是对的；一旦有一列被认出来却挪了位，就说明整片是串的，
    # 那才按列名搬（搬不到的列留空并点名）。
    order: list[int] = []
    if pinned and said_heads:
        matched = [_find_head(h, said_heads) for h in pinned]
        lost = [pinned[i] for i, j in enumerate(matched) if j < 0]
        moved = [i for i, j in enumerate(matched) if j >= 0 and j != i]
        if [_norm_head(h) for h in said_heads] == [_norm_head(h) for h in pinned]:
            pass                                    # 逐字一样，按位置就是按列名
        elif moved:
            order = matched
            # 铁律 12：只说做了什么，「请逐列核对」「逐列核对一眼」删了；2026-10-15 不以模型为主语，
            # 「表头与版式一样按原序对位」那一句（什么都没挪）整句删了
            if lost:
                out.flags.append(f"《{layout.title}》的这几列没对上、留空了：{'、'.join(lost)}")
    for r in raw_rows:
        if isinstance(r, list):
            cells = ["" if c is None else str(c) for c in r]
            if order:
                rows.append([cells[j] if 0 <= j < len(cells) else "" for j in order])
            else:
                rows.append(cells)
        elif isinstance(r, dict):
            got = {_norm_head(str(k)): ("" if v is None else str(v)) for k, v in r.items()}
            rows.append([got.get(_norm_head(h), "") for h in headers])
    if not headers or not rows:
        out.note = "模型没整理出表格内容（原文里可能没有表；或者模型这次没答好）。"
        return out
    if layout is not None and layout.ok:
        stripped = strip_own_marks(rows)
        if stripped:
            out.flags.append(f"有 {stripped} 格里写着本厂自己的账号、税号、电话或地址，那一截没印")
    _fit(out, headers, rows, max_rows, max_cols)
    out.method = method
    out.ok = True
    # 模型整理出来的表**恒待核**：数字回查证明不了行列对不对（见 check_numbers 的说明）
    out.needs_review = True
    bits = [content.note, f"整理成 {len(out.rows)} 行 {len(out.headers)} 列"]
    if layout is not None and layout.ok:
        bits.append(f"按《{layout.title}》的表体版式摆")
    if content.text.strip():
        # 数字回查照跑（查不到的逐行进 flags，那是数据）；「数字回查：…」那句话不说了（2026-10-15）
        out.flags.extend(check_numbers(out.rows, content.text))
    if layout is not None and layout.ok and layout.roles:
        # 原件给了价格就由程序算价（2026-10-12，程序规则，`price_fill`）：放在数字回查**之后**——
        # 算出来的面积、金额本来就不在原文里，拿去回查只会被当成「原文找不到的数」
        from bll.formats import price_fill

        out.flags.extend(price_fill.fill_table(out.rows, list(layout.roles)).said())
        # 编号那一列后面的记号照「形状、孔夹、图号、飞边、粘附框」排、用「/」，弯钢半径写在下一行（2026-12-08 规则 26 / 33 写死；
        # 合同、订单那条路在 `ai_form._build` 里同一份 `glass_no_marks.tidy`）。没带记号的一个字不动
        if "glass_no" in layout.roles:
            from bll.formats import glass_no_marks

            at = list(layout.roles).index("glass_no")
            for row in out.rows:
                if at < len(row) and row[at]:
                    row[at] = glass_no_marks.tidy(row[at])
    out.note = "。".join(b for b in bits if b)
    return out


def _norm_head(text: str) -> str:
    """列名归一：NFKC（全角括号 → 半角）+ 去掉空白。**只用来对位，不改产物里的字**。

    版式那三张表的列名全角半角括号各不相同（`excel_layouts` 文件头有留档），
    模型照抄时最容易在这里差一个字符。
    """
    import unicodedata

    return "".join(unicodedata.normalize("NFKC", str(text)).split())


def _find_head(want: str, said: list[str]) -> int:
    """钉死的这一列，在模型回的表头里排第几。找不到返回 -1（那一列留空，如实说）。"""
    key = _norm_head(want)
    for i, h in enumerate(said):
        if _norm_head(h) == key:
            return i
    return -1


def _fit(out: AiTable, headers: list[str], rows: list[list[str]],
         max_rows: int, max_cols: int) -> None:
    if len(headers) > max_cols:
        out.flags.append(f"列数 {len(headers)} 超过上限 {max_cols}，只留了前 {max_cols} 列")
        headers = headers[:max_cols]
    if len(rows) > max_rows:
        out.flags.append(f"行数 {len(rows)} 超过上限 {max_rows}，只留了前 {max_rows} 行")
        rows = rows[:max_rows]
    n = len(headers)
    fixed: list[list[str]] = []
    for r in rows:
        r = list(r)[:n]
        r += [""] * (n - len(r))
        fixed.append(r)
    out.headers = headers
    out.rows = fixed


# ---------------------------------------------------------------- 调模型

def _thinking() -> bool | None:
    """要不要让模型「想」一遍（`config/formats.yaml` 的 `model.thinking`，铁律 4）。

    抽取这类活是照抄原文，不需要思考链——2026-09-16 实测同一份合同 216.9 秒 → 9.5 秒，
    结果逐格相同。写成 null = 不传这个参数 = 平台缺省。

    **「配置里没有这一格」判成 False，不是 None**（2026-09-16 对抗式复核查出）：
    装机时铺过 formats.yaml 的机器升级后读不到新加的这一行，思考链就一直开着，
    人还是等三分半，而界面上一个字都不说。缺省只写在 YAML 里 = 升级机器上不存在。
    """
    model = _cfg().get("model") or {}
    if "thinking" not in model:
        return False        # 老配置里没有这一格：按关的算，别把 211 秒还给人
    got = model.get("thinking")
    return None if got is None else bool(got)


def _text_model() -> str:
    """文字整理用哪个模型（`config/formats.yaml` 的 `model.text`，铁律 4）。

    2026-09-16 用户拍板走 flash：同一份 docx，max 146.7 秒 20 行、flash 75.6 秒 16 行。
    留空 = 用 llm.yaml 的 text 段。**只换模型名，base_url / api_key 不动**（同 bll/ai/router 口径）。
    """
    return str((_cfg().get("model") or {}).get("text") or "").strip()


def _ask_text(prompt: str, *, cfg: dict | None, progress,
              pdf: tuple[str, bytes] | None = None,
              should_stop=None, model: str = "") -> tuple[dict | None, str]:
    """问文本模型。`pdf` 非空时把**整份 PDF** 挂上去（走 text 段——vision 段拒收 PDF）。
    `model`：换用的模型名（订货明细跑两遍的第二遍，2026-11-13），空串 = `_text_model()`。"""
    obj, err, _transient = _ask_text_x(prompt, cfg=cfg, progress=progress, pdf=pdf,
                                       should_stop=should_stop, model=model)
    return obj, err


def _ask_text_x(prompt: str, *, cfg: dict | None, progress,
                pdf: tuple[str, bytes] | None = None,
                should_stop=None, model: str = "") -> tuple[dict | None, str, bool]:
    """同 `_ask_text`，多交一格「没成是不是一时的」（见 `AiText.transient`）。`model` 同 `_ask_text`。"""
    from bll.ai.llm_client import LlmError, attach_pdf, chat, extract_json_object

    received: list[str] = []

    def _cb(piece: str) -> None:
        received.append(piece)
        if progress is not None:
            progress(sum(len(x) for x in received))

    messages = [{"role": "user", "content": prompt}]
    if pdf is not None:
        messages = attach_pdf(messages, pdf[0], pdf[1])
    try:
        result = chat(messages, cfg=cfg, json_mode=True,
                      temperature=0.0, stream_cb=_cb, model=model or _text_model(),
                      thinking=_thinking(), should_stop=should_stop)
    except LlmError as exc:
        return None, str(exc), getattr(exc, "retryable", True)
    if result.stopped:
        return None, _STOPPED, True
    if result.truncated:
        print(f"[ai_convert] 输出被截断: {len(result.content)} 字", file=sys.stderr, flush=True)
        return None, result.truncated_note, False
    obj = extract_json_object(result.content)
    if not isinstance(obj, dict):
        obj = _salvage_text_reply(prompt, result.content)
    if not isinstance(obj, dict):
        print(f"[ai_convert] 模型输出不是 JSON: {result.content[:300]!r}", file=sys.stderr, flush=True)
        return None, "模型这次没有按格式回答。", False   # 铁律 12：不接「请再试一次」
    return obj, "", False


def _ask_vision(prompt: str, images: list[bytes], *, cfg: dict | None,
                progress, should_stop=None) -> tuple[dict | None, str]:
    obj, err, _transient = _ask_vision_x(prompt, images, cfg=cfg, progress=progress, should_stop=should_stop)
    return obj, err


def _ask_vision_x(prompt: str, images: list[bytes], *, cfg: dict | None,
                  progress, should_stop=None, model: str = "") -> tuple[dict | None, str, bool]:
    """同 `_ask_vision`，多交一格「没成是不是一时的」（见 `AiText.transient`）。`model`：换用的模型名，空串 = vision 段的。"""
    from bll.ai.llm_client import (
        LlmError,
        attach_images,
        bytes_image_data_uri,
        chat,
        extract_json_object,
    )

    icfg = _cfg().get("image") or {}
    edge = int(icfg.get("max_edge", 2560))
    quality = int(icfg.get("jpeg_quality", 90))
    received: list[str] = []

    def _cb(piece: str) -> None:
        received.append(piece)
        if progress is not None:
            progress(sum(len(x) for x in received))

    try:
        uris = [bytes_image_data_uri(b, max_edge=edge, quality=quality) for b in images]
        messages = attach_images([{"role": "user", "content": prompt}], uris)
        result = chat(messages, cfg=cfg, use_vision=True, json_mode=True, temperature=0.0,
                      stream_cb=_cb, thinking=_thinking(), should_stop=should_stop, model=model)
    except LlmError as exc:
        return None, str(exc), getattr(exc, "retryable", True)
    if result.stopped:
        return None, _STOPPED, True
    if result.truncated:
        print(f"[ai_convert] 视觉输出被截断: {len(result.content)} 字", file=sys.stderr, flush=True)
        return None, result.truncated_note, False
    obj = extract_json_object(result.content)
    if not isinstance(obj, dict):
        obj = _salvage_text_reply(prompt, result.content)
    if not isinstance(obj, dict):
        print(f"[ai_convert] 视觉输出不是 JSON: {result.content[:300]!r}", file=sys.stderr, flush=True)
        return None, "模型这次没有按格式回答。", False   # 铁律 12：不接「请再试一次」
    return obj, "", False


#: 抄字那几问要的回答样子（`extract_text` 的两句提示词都以它收尾）；`_salvage_text_reply` 只认带着它的问法
_TEXT_REPLY = "{\"text\": \"抄录的全文\"}"


def _salvage_text_reply(prompt: str, content: str) -> dict | None:
    """抄字那几问要的是 `{"text": "…"}`；模型偶尔交回一串字的列表（`["1.2.TI", "10mm厚超白钢化", …]`）或一个裸字串——
    抄的字是对的，只是没包那一层（2026-11-08 真跑一张手写草图：flash 交回 12 行的列表，被当成「没按格式回答」，
    原先就这么丢了）。**只认这几问**（提示词里带着 `_TEXT_REPLY`）：别的问法要的是字段与表，交回列表照旧算没按格式回答。"""
    if _TEXT_REPLY not in str(prompt or ""):
        return None
    import json

    cleaned = str(content or "").replace("```json", "").replace("```", "").strip()
    try:
        got = json.loads(cleaned, strict=False)
    except ValueError:
        return None
    if isinstance(got, str):
        return {"text": got.strip()} if got.strip() else None
    if not isinstance(got, list) or not got:
        return None
    lines: list[str] = []
    for item in got:
        if isinstance(item, dict) and isinstance(item.get("text"), str):
            item = item["text"]
        if not isinstance(item, (str, int, float)) or isinstance(item, bool):
            return None
        if str(item).strip():
            lines.append(str(item).strip())
    return {"text": "\n".join(lines)} if lines else None
