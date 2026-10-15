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
"""

from __future__ import annotations

import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field

from bll.config import load_formats_config
from bll.formats.content import Content, notes_beside_files, notes_filled_line
from bll.formats.excel_layouts import ExcelLayout, prompt_block

_NUM_RE = re.compile(r"\d+(?:[.,]\d+)*")

#: 用户按了停止时统一的那句话。**说清没有写出任何文件**——半截产物比没有产物糟
_STOPPED = "已停下来了，这一次没有出文件。"


@dataclass
class AiTable:
    headers: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    note: str = ""
    method: str = ""              # 直接摆表 / qwen 整理文字 / qwen 看图整理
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
    method: str = ""              # 直接抽文字 / qwen 看图抄录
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
    """
    import unicodedata

    n = _norm_num(unicodedata.normalize("NFKC", str(num or "")).strip())
    if not n:
        return False
    src = _norm_num(unicodedata.normalize("NFKC", source_text or ""))
    if re.search(r"(?<![\d.])" + re.escape(n) + r"(?![\d])", src):
        return True
    trimmed = n.rstrip("0").rstrip(".") if "." in n else n
    if not trimmed:
        trimmed = "0"
    tail = r"0*(?![\d])" if "." in trimmed else r"(?:\.0+)?(?![\d])"
    return bool(re.search(r"(?<![\d.])" + re.escape(trimmed) + tail, src))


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
            # 2026-09-28 铁律 12：只说结果与原因，「请对着原件核」那半句删了
            out.append(f"第 {i} 行的数字 {' / '.join(sorted(set(bad)))} 在原文里找不到，"
                       "可能是模型算出来或编出来的")
    return out


# ---------------------------------------------------------------- 提取文字

def extract_text(content: Content, *, cfg: dict | None = None,
                 progress: Callable[[int], None] | None = None,
                 should_stop=None) -> AiText:
    """全文文字。文字版直接给（零 token）；图片 / 没有文字层的页让视觉模型逐字抄录。"""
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
        out.note = content.note + "。文字是从文件里直接抽出来的，没有经过模型。"
        if content.has_visual_pages:
            out.needs_review = True
            out.flags.append("有几页没有文字层，那几页的内容不在这份文字里——"
                             "它们只能靠视觉模型认")      # 铁律 12：不接「要的话把那几页单独放进来」
        return out
    if content.text.strip() and needs_transcribe(content):
        # 两半都要：文件里本来就有的电子文字 + 图上抄下来的字，接起来一并交出去
        # （2026-10-05 起也含「整份扫描 PDF + 临时信息」：PDF 那一半由 qwen 整份读出来）
        got, said = transcribe_first(content, cfg=cfg, progress=progress,
                                     should_stop=should_stop)
        out.text = got.text
        out.method = (got.method or content.method)
        out.needs_review = True
        out.flags = list(got.flags)
        out.ok = bool(out.text.strip())
        out.note = content.note + "。" + (said or "图上的字没能抄下来，只交出了电子文字那一半。")
        return out
    if content.raw_pdf is not None:
        # 整份 PDF 直发：平台自己 OCR，比我们渲染成图再打视觉准（2026-09-16 实测：
        # 同一份扫描合同，直发读对合同号，渲染成图那条把年份抄错了一年）
        obj, err, transient = _ask_text_x(
            "请把这份 PDF 里能看到的全部文字逐字抄录下来，按阅读顺序一行一行写；"
            "表格按行写、格与格之间用竖线「|」隔开；看不清的字写「？」，"
            "不要补全、不要翻译、不要解释、不要加任何原件上没有的内容。"
            "只输出一个 JSON 对象：{\"text\": \"抄录的全文\"}",
            cfg=cfg, progress=progress, pdf=content.raw_pdf, should_stop=should_stop)
        if err:
            out.note, out.transient = err, transient
            return out
        text = str((obj or {}).get("text") or "").strip()
        if not text:
            out.note = "模型没从这份 PDF 里抄出文字（可能它是空白的，或者扫得太糊）。"
            return out
        out.text, out.method, out.needs_review, out.ok = text, "qwen 直接读 PDF（平台自己 OCR）", True, True
        out.note = (f"{content.note}。文字是模型认的，每个字都要人对着原件核"
                    "（2026-08-27 实测：视觉识别会认错、会编造）。")
        return out
    if not content.images:
        out.note = content.note or "这份文件里既没有文字也没有图。"
        return out

    prompt = ("请把图上能看到的全部文字逐字抄录下来，按图上的阅读顺序、一行一行写；"
              "表格按行写、格与格之间用竖线「|」隔开；看不清的字写「？」，"
              "不要补全、不要翻译、不要解释、不要加任何图上没有的内容。"
              "只输出一个 JSON 对象：{\"text\": \"抄录的全文\"}"
              + ("。这是多页文件，按页顺序抄，每页开头写「【第 N 页】」。"
                 if len(content.images) > 1 else ""))
    obj, err, transient = _ask_vision_x(prompt, content.images, cfg=cfg, progress=progress,
                                        should_stop=should_stop)
    if err:
        out.note, out.transient = err, transient
        return out
    text = str((obj or {}).get("text") or "").strip()
    if not text:
        out.note = "模型没抄出文字（图太糊、太斜，或者图上本来没有字）。"
        return out
    out.text = text
    out.method = "qwen 视觉逐字抄录"
    out.needs_review = True
    out.ok = True
    out.note = (f"{content.note}。文字是视觉模型抄的，每个字都要人对着原图核"
                "（2026-08-27 实测：视觉模型会认错、会编造）。")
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
    '2. fields 放一格一值的信息：合同号、需方、供方、项目名称、订货时间、交货时间、'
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
    "原文末尾那段「图纸信息」是图纸先单独按图纸规矩整理出来的（模型认的，不是原件）：逐片、尺寸、"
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


def _notes_tail(content: Content) -> str:
    return _NOTES_TAIL if notes_beside_files(content) else ""


def _probe(content: Content) -> str:
    """按客户挑规则时找客户名的那段字（`conversion_context.probe_text`，与填单据那条同一份）。"""
    from bll.formats.conversion_context import probe_text

    return probe_text(content)


def from_drawing(content: Content) -> bool:
    """这份内容是不是从 CAD 图纸读出来的（几份并在一起时看正文里有没有那段清单的标题）。"""
    from bll.formats.drawing_sheets import LIST_TITLE

    return content.fmt == "drawing" or LIST_TITLE in (content.text or "")


def _rules_for_prompt(layout_key: str, *, drawing: bool, probe: str) -> tuple[str, str]:
    """规则与公司知识那一段（`assemble`，与别的几条模型路同一个挑法）：返回 (接进提示词的那一段, 要说给人听的那一句)。
    什么都没挑到时那一段是空串——提示词与以前逐字相同。2026-10-05 起 `to_table`（订货明细）与 `to_document`
    整份 PDF / 看图那两支用它；`to_document` 文字那一支照旧在原处自己挑（那一支的提示词一个字不动）。"""
    from bll.knowledge.assemble import Context as _KnowledgeContext, assemble as _assemble_knowledge

    knowledge = _assemble_knowledge(_KnowledgeContext(feature="format", layout=layout_key,
                                                      drawing=drawing, text_probe=probe))
    return (("\n" + knowledge.text + "\n") if knowledge.text else ""), (knowledge.note or "")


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
                    method="视觉模型逐字抄录")
    at = len(parts) - 1 if getattr(parts[-1], "method", "") == NOTES_METHOD else len(parts)
    parts.insert(at, extra)
    return parts


def transcribe_first(content: Content, *, cfg: dict | None = None,
                     progress: Callable[[int], None] | None = None,
                     should_stop=None) -> tuple[Content, str]:
    """**只有图的内容，先让视觉模型逐字抄一道**，再把抄出来的文字当正文用。

    返回 `(带上文字的 Content, 中文说明)`；不是纯图、或抄不出来时原样返回、说明为空串。

    2026-09-18 用户：「图片直接转化为 excel，中间没有自动提取文字。」
    **这不是省事，是准确度**——本仓 2026-08-27 的实测口径写着：视觉模型**抽结构化业务
    数据不可靠**（对真实回传合同两轮实测，6 个字段最好只对 1 个，还编造过不存在的公司名），
    而**逐字抄录是准的**（2026-09-16：一张 12 行合成表 → 文字 14.0 秒 214 字全对）。
    所以「看图直接吐 JSON」是把模型摆在它最不擅长的位置上；拆成两步——
    视觉只管抄字、文字模型只管把字排进结构——每一步都落在各自擅长的那一格。

    **抄出来的东西恒 `needs_review`**：它毕竟是模型认的，不是文件里本来就有的电子文字
    （8-27 那条护栏不放宽）。调用方要把这一点原样写进产物。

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

    from bll.formats.content import NOTES_NAME, notes_block_at

    shot = copy.copy(content)
    shot.text = ""                       # 让 extract_text 走「看图抄录」/「整份读 PDF」那一支
    said = extract_text(shot, cfg=cfg, progress=progress, should_stop=should_stop)
    if not said.ok or not said.text.strip():
        # 抄不出来就照旧往下走（总比什么都不出强），但要说清这一步没成
        if pdf_beside:
            name = content.raw_pdf[0] if content.raw_pdf else "这份扫描件"
            why = (said.note or "模型没回字").rstrip("。")
            return content, f"{name} 没抄出字来（{why}），这一次只按{NOTES_NAME}整理。"
        return content, (said.note or "图上的文字没抄出来。")

    got = copy.copy(content)
    if pdf_beside:
        parts = list(content.parts or [])
        first = Path(parts[0].path).name if parts and parts[0].path else content.raw_pdf[0]
        head = (f"【第 1 份 / 共 {max(2, len(parts))} 份：{first}】\n"
                "【以下是这份扫描件上的字，由 qwen 整份读 PDF 逐字抄录】\n")
        got.raw_pdf = None               # 内容已经在正文里了，别再挂一遍
    else:
        head = "【以下是图片 / 扫描页上的字，由视觉模型逐字抄录】\n"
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
    got.flags = list(content.flags) + list(said.flags)
    if pdf_beside:
        got.flags.append(
            "这份扫描件的文字是 qwen 整份读 PDF 抄出来的，不是文件里本来就有的电子文字"
            "——下面的每一格都要对着原件核一遍。"
            "所以产物里那句「数字回查」查的是抄出来的这份文字，不是原件：抄错了的数，回查照样说找得到。")
        got.method = (content.method or "") + "；" + (said.method or "qwen 直接读 PDF")
        return got, (f"先让 qwen 把整份扫描件上的字抄了一道（{len(said.text)} 字），"
                     f"再按这些字和{NOTES_NAME}整理。")
    got.flags.append(
        "这份的文字是视觉模型逐字抄出来的，不是文件里本来就有的电子文字"
        "——下面的每一格都要对着原图核一遍。"
        # **这一句非说不可**：`check_numbers` 的「原文」从这一刻起指的是抄出来的那份文字，
        # 不是那张图。不说的话，产物上「每个数字都在原文里找得到」会被读成「和原图对过了」
        # ——那是这条链上最像真话的一句假话（同本仓「数字回查证明不了行列对不对」那族）。
        "所以产物里那句「数字回查」查的是抄出来的这份文字，不是原图：抄错了的数，回查照样说找得到。")
    got.method = (content.method or "") + "；" + (said.method or "视觉模型抄录")
    return got, f"先让视觉模型把图上的字抄了一道（{len(said.text)} 字），再按这些字整理。"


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
    content, said_first = transcribe_first(content, cfg=cfg, progress=progress,
                                           should_stop=should_stop)
    out.flags = list(content.flags)
    if said_first:
        out.flags.append(said_first)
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
        out.note = (f"{content.note}。Excel / CSV 本来就是表，逐格照搬"
                    f"（共 {len(out.tables)} 张工作表），没有经过模型")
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
        if notes_beside_files(content):
            hint += _NOTES_HINT          # 2026-10-05：临时信息与文件冲突时以临时信息为准
        # 规则与公司知识（2026-09-26 知识层，2026-09-30 规则并进来）：整理成文没有版式，只带「都适用」的
        # 规则与页；原文来自 CAD 图纸时图纸那一族规则也带（2026-09-23「只要是 CAD 格式的都要走图纸规则」）
        from bll.knowledge.assemble import Context as _KnowledgeContext, assemble as _assemble_knowledge

        knowledge = _assemble_knowledge(_KnowledgeContext(
            feature="format", layout="", drawing=from_drawing(content) and not mixed,
            text_probe=_probe(content)))
        if knowledge.text:
            hint += "\n" + knowledge.text + "\n"
        if knowledge.note:
            out.flags.append(knowledge.note)
        obj, err = _ask_text("下面是从一份文件里抽出来的文字。请把其中所有有用的信息整理出来，"
                             "不要只挑数字。" + hint + _DOC_TEMPLATE
                             + "\n\n【原文开始】\n" + content.text + "\n【原文结束】"
                             + _notes_tail(content),
                             cfg=cfg, progress=progress, should_stop=should_stop)
        method = "qwen 整理文字"
    elif content.raw_pdf is not None:
        # 整份 PDF 直发、看图那两支也带规则（2026-10-05）：原先只有文字那一支带，格式页「转换规则」小窗
        # 说「下一次会带 N 条」，对扫描件就成了假话。没有原文可查命中词，客户专用的不带
        rules, said = _rules_for_prompt("", drawing=False, probe="")
        if said:
            out.flags.append(said)
        obj, err = _ask_text("请把这份 PDF 里所有有用的信息整理出来，不要只挑数字。"
                             + rules + _DOC_TEMPLATE, cfg=cfg, progress=progress,
                             pdf=content.raw_pdf, should_stop=should_stop)
        method = "qwen 直接读 PDF"
    elif content.images:
        rules, said = _rules_for_prompt("", drawing=False, probe="")
        if said:
            out.flags.append(said)
        obj, err = _ask_vision("请把图上所有有用的信息整理出来，不要只挑数字。" + rules + _DOC_TEMPLATE,
                               content.images, cfg=cfg, progress=progress,
                               should_stop=should_stop)
        method = "qwen 看图整理"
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
        bad: list[str] = []
        for _title, _heads, rows in out.tables:
            bad.extend(check_numbers(rows, content.text))
        out.flags.extend(bad)
        bits.append(_recheck_said(bad, [r for _t, _h, rs in out.tables for r in rs]))
        bits.append("回查只查了数字在不在原文里，没查它落在哪一列哪一行")
    else:
        bits.append("没有原文可回查，每一格都要人对着原件核")
    said = _s(obj.get("note"))
    if said:
        bits.append(f"模型说明：{said}")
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
             should_stop=None) -> AiTable:
    """把内容整理成一张表。Excel / CSV 直接摆；文字与图片交给 qwen。

    `layout`：用户在「导出 Excel 的格式」里选的厂里单据版式；给了就把那套表头钉死。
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
        # 本来就是表：直接摆（第一张表的第一行当表头），不叫模型、零 token、不可能编
        name, grid = content.grids[0]
        headers = [c or f"列{i + 1}" for i, c in enumerate(grid[0])] if grid else []
        _fit(out, headers, [list(r) for r in grid[1:]], max_rows, max_cols)
        out.method = "直接摆表"
        out.needs_review = False
        out.ok = bool(out.headers)
        out.note = (f"Excel / CSV 本来就是表，逐格照搬（工作表「{name}」），没有经过模型"
                    + (f"；另有 {len(content.grids) - 1} 张工作表没有一起摆"
                       if len(content.grids) > 1 else ""))
        return out

    if content.text.strip() and needs_transcribe(content):
        # **有字、又有还不在正文里的图 / 扫描件：先抄成字再整理**（2026-10-05 复核改，见文件头）。
        # 下面那一支看到有字就只发字——不先抄，图与扫描件就被静默丢掉。
        # 只有图、没有字的不进这里：那条照旧走看图整理（行为不变）。
        content, said_first = transcribe_first(content, cfg=cfg, progress=progress,
                                               should_stop=should_stop)
        from bll.formats.content import recap

        content = recap(content)    # 抄出来的字接进来之后再控一次字数（2026-10-06）
        out.flags.extend(f for f in content.flags if f not in out.flags)
        if said_first:
            out.flags.append(said_first)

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
        rules, said = _rules_for_prompt(layout.key, drawing=from_drawing(content), probe=_probe(content))
        template = rules + template
        if said:
            out.flags.append(said)

    if content.text.strip():
        hint = ""
        if content.grids:
            hint = ("原文里有几段标着「表 N（列已经按版面对齐，以这一份为准）」，"
                    "那是按页面版面划出来的表格，列与行是准的——整理时以它们为准，"
                    "别照没对齐的那段纯文字重排。")
        if notes_beside_files(content):
            hint += _NOTES_HINT          # 2026-10-05：临时信息与文件冲突时以临时信息为准
        prompt = ("下面是从一份文件里抽出来的文字，请把其中的内容整理成一张表。"
                  + hint + template + "\n\n【原文开始】\n" + content.text + "\n【原文结束】"
                  + _notes_tail(content))
        obj, err = _ask_text(prompt, cfg=cfg, progress=progress, should_stop=should_stop)
        method = "qwen 整理文字"
    elif content.raw_pdf is not None:
        obj, err = _ask_text("请把这份 PDF 里的内容整理成一张表。" + template,
                             cfg=cfg, progress=progress, pdf=content.raw_pdf,
                             should_stop=should_stop)
        method = "qwen 直接读 PDF 整理"
    elif content.images:
        prompt = ("请把图上的内容整理成一张表。" + template
                  + ("这是多页文件，各页的行按顺序接在同一张表里。"
                     if len(content.images) > 1 else ""))
        obj, err = _ask_vision(prompt, content.images, cfg=cfg, progress=progress,
                               should_stop=should_stop)
        method = "qwen 看图整理"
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
            said_lost = (f"，这几列没对上、留空了：{'、'.join(lost)}" if lost else "")
            # 铁律 12：只说做了什么，「请逐列核对」「逐列核对一眼」删了
            out.flags.append(f"模型回的表头与《{layout.title}》的列序对不上，"
                             f"已经按列名把每一格挪到对应的列上{said_lost}")
        else:
            out.flags.append(f"模型回的表头与《{layout.title}》的不一样，已经按版式那一份摆正"
                             "（认得出的列都还在原来的位置，值按原序对位）")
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
    said = str((obj or {}).get("note") or "").strip()
    bits = [content.note, f"qwen 整理成 {len(out.rows)} 行 {len(out.headers)} 列"]
    if layout is not None and layout.ok:
        bits.append(f"按《{layout.title}》的表体版式摆")
    if said:
        bits.append(f"模型说明：{said}")
    if content.text.strip():
        bad = check_numbers(out.rows, content.text)
        out.flags.extend(bad)
        bits.append(_recheck_said(bad, out.rows))
        bits.append("回查只查了数字在不在原文里，没查它落在哪一列哪一行")
    else:
        bits.append("图片没有原文可回查，每一格都要人对着原图核")
    if layout is not None and layout.ok and layout.roles:
        # 原件给了价格就由程序算价（2026-10-12，程序规则，`price_fill`）：放在数字回查**之后**——
        # 算出来的面积、金额本来就不在原文里，拿去回查只会被当成「原文找不到的数」
        from bll.formats import price_fill

        out.flags.extend(price_fill.fill_table(out.rows, list(layout.roles)).said())
    out.note = "。".join(b for b in bits if b)
    return out


def _recheck_said(bad: list[str], rows: list[list[str]]) -> str:
    """回查那句话。**表里一个数字都没有时不许说「每个数字都找得到」**
    （2026-09-16 对抗式复核：零条发现不等于对上了，那是空过）。"""
    if bad:
        return f"数字回查：{len(bad)} 行里有原文找不到的数，已经标出来"
    if not any(_NUM_RE.search(str(c)) for row in rows for c in row):
        return "数字回查：这张表里一个数字都没有，没什么可回查的"
    return "数字回查：表里每个数字都在原文里找得到"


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
              should_stop=None) -> tuple[dict | None, str]:
    """问文本模型。`pdf` 非空时把**整份 PDF** 挂上去（走 text 段——vision 段拒收 PDF）。"""
    obj, err, _transient = _ask_text_x(prompt, cfg=cfg, progress=progress, pdf=pdf, should_stop=should_stop)
    return obj, err


def _ask_text_x(prompt: str, *, cfg: dict | None, progress,
                pdf: tuple[str, bytes] | None = None,
                should_stop=None) -> tuple[dict | None, str, bool]:
    """同 `_ask_text`，多交一格「没成是不是一时的」（见 `AiText.transient`）。"""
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
                      temperature=0.0, stream_cb=_cb, model=_text_model(),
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
        print(f"[ai_convert] 模型输出不是 JSON: {result.content[:300]!r}", file=sys.stderr, flush=True)
        return None, "模型这次没有按格式回答。", False   # 铁律 12：不接「请再试一次」
    return obj, "", False


def _ask_vision(prompt: str, images: list[bytes], *, cfg: dict | None,
                progress, should_stop=None) -> tuple[dict | None, str]:
    obj, err, _transient = _ask_vision_x(prompt, images, cfg=cfg, progress=progress, should_stop=should_stop)
    return obj, err


def _ask_vision_x(prompt: str, images: list[bytes], *, cfg: dict | None,
                  progress, should_stop=None) -> tuple[dict | None, str, bool]:
    """同 `_ask_vision`，多交一格「没成是不是一时的」（见 `AiText.transient`）。"""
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
                      stream_cb=_cb, thinking=_thinking(), should_stop=should_stop)
    except LlmError as exc:
        return None, str(exc), getattr(exc, "retryable", True)
    if result.stopped:
        return None, _STOPPED, True
    if result.truncated:
        print(f"[ai_convert] 视觉输出被截断: {len(result.content)} 字", file=sys.stderr, flush=True)
        return None, result.truncated_note, False
    obj = extract_json_object(result.content)
    if not isinstance(obj, dict):
        print(f"[ai_convert] 视觉输出不是 JSON: {result.content[:300]!r}", file=sys.stderr, flush=True)
        return None, "模型这次没有按格式回答。", False   # 铁律 12：不接「请再试一次」
    return obj, "", False
