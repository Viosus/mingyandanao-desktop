"""让 qwen **填表单**，不是让它「整理成一张表」（2026-09-16 用户两条拍出来的）。

用户原话：
  「转化出的 excel 的合同格式完全不对，导出这一步的填表你必须让 ai 来，模块理解不了内容。」
  「现在对于转 excel 的定义可能有歧义，我不仅仅需要数字内容，更需要加工要求等文字信息，
    这些 qwen3.8 的网页版也没有给我提取，想办法让它提取所有有用的信息。」

**为什么非改不可**：上一版给模型的结构是 `{headers, rows}`——一张平表。
一张平表**装不下**合同上那些东西：加工要求是一整段文字、合同号与订货时间是一格一值、
提货方式是两个勾、预付定金与应结算货款在表尾标签的右边。结构里没有它们的位置，
所以它们必然丢——**不是模型不会，是我们没问**。实测（qwen3.8-flash，真单据）换成这份
表单式结构之后，12 个字段 + 整段加工要求 + 备注条款 + 供方账户一次全抄出来了。

**分工（铁律 1：规则 > AI）**：
- qwen 只做它擅长的——**把原文读成一份字段字典**，逐字照抄，没有的填 null；
- 版式、算术、打勾、缺项如实报，一律归模块：出来的 `data` / `values` 直接喂给
  `bll/exports_contract_xls.render_contract_sheet`（与接单页「导出合同」**同一份渲染代码**），
  所以格式页出的合同和厂里天天开的那份是同一种版式。
- **合计不采信模型**：模型回的合计只当参考，模块拿明细自己加一遍；对不上就两个都不印，
  并在缺项里说清差在哪（铁律 2/3：数字不由 LLM 静默落地，算不出就空着，绝不写 0）。

零 Qt、不落库。模型调用一律流式 + JSON 模式（非流式会被 120 秒盖死）。

2026-10-05（整理页「临时信息」复核）：先抄字的判据从「有没有图」换成 `ai_convert.needs_transcribe`
——「一份整页扫描的 PDF + 临时信息」挂着整份 PDF、正文里只有临时信息，只认图的话 PDF 在「有字就只发字」
那一支被静默丢掉。

2026-10-05 用户拍板「临时信息与原件冲突时以临时信息为准，结果里说清哪几格是按它填的」：
- 提示词：临时信息旁边有文件的字时，所有规则块最后多两条 `_NOTES_RULES`（逐片明细由程序读的那种换
  `_NOTES_RULES_PROGRAM`）——冲突时一格一个值的填临时信息的、它点名改的那一行按它改。
  不写临时信息（或只有临时信息）时提示词一个字节不变（用例与 af3067e 逐字节比过）。
- 结果：填完由程序回原文比（`_notes_said` → `content.notes_filled_line`），**不问模型它从哪儿取的**
  （铁律 1），在 flags 里加一句「这几格按临时信息填的：交货时间、需方。」，叫法用模板上那一格的标签；
  值一个字不改。逐片明细与钱是程序照 Excel 原件读的那一种，临时信息改不动它们——临时信息点名了哪一片、
  写了定金合计，就说一句没按它改（`_program_ignores_notes`）。

2026-10-23 只用订单号（用户「把合同号和任务单号都弃用，只用订单号」；纸面合同上的合同号彻底不读）：**不再问模型合同号**。
模板上「合同号」那一格（`{{contract_no}}`）由程序填这一单的订单号（`fill_doc_form(order_no=)`，调用方知道是哪一单时给；
不知道就空着），不进提示词、不进缺漏确认窗（`excel_layouts._MODULE_FILLS`）；模型交回的 `contract_no` 一律不用。
原先只为清掉「合同号写成了客户自己的单号」而问的 `customer_order_no` 与 `_drop_outsourcing_no` 一起删了。

2026-10-15 用户：界面上不说 AI 怎么干的活、不留提醒（铁律 12 延伸）——`FormResult.flags` 里讲模型怎么干的活的
那几句（复查结论、「先让视觉模型抄了一道」、「没经过模型」、「模型说明：…」）在源头删了；`say`（复查那几步的进度）
随复查的进度一起删了。flags 本身照旧生成，界面上不摆（`any_export.render_plan` 只说一句结果）。
"""

from __future__ import annotations

import json
import re
import sys
import unicodedata
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field

from bll.config import load_formats_config
from bll.formats.ai_convert import is_placeholder, needs_transcribe, num_in_text, transcribe_first
from bll.formats import glass_no_marks as gnm
from bll.formats.content import Content

#: 版式 key → 这种单据在提示词里叫什么
#: **不写某一家厂的名字**（2026-09-28 用户：软件不只给一家厂用）：原先订单写的是
#: 「锦绣前程玻璃有限责任公司订单」，别的厂用也是这句。表上的抬头模型从空白原版里看得见。
_DOC_ZH = {
    "contract": "加工承揽合同",
    "contract_flat": "加工承揽合同",
    "order": "订单",
    "detail": "订货明细",
    "statement": "对账单",
    "statement_plain": "对账单",
    "big_contract": "工程玻璃定作加工合同",
}


@dataclass
class FormResult:
    """填出来的表单。`data` / `values` 直接喂渲染件；`flags` 是要如实说给人听的话。"""

    data: dict = field(default_factory=dict)
    values: dict = field(default_factory=dict)
    flags: list[str] = field(default_factory=list)
    ok: bool = False
    note: str = ""
    #: 模型原样回的那份 JSON（落档用，出问题时能回查）
    raw: dict = field(default_factory=dict)
    #: 逐片明细是谁读的：`program` 程序直接从 Excel 料单读 / `model` 模型读 / 空 = 没有明细
    #: （2026-09-28 起能直接读的料单不再经模型，见 `bll/formats/sheet_facts.py`）
    rows_from: str = ""
    #: 这一次带了哪几条规则（标题，按发给模型的顺序）——给人看「这次按什么规矩填的」（2026-09-30）
    rule_titles: list[str] = field(default_factory=list)
    #: 逐条复查的结果（`bll/formats/rule_review.ReviewResult`，只进回执）；这种单据不复查时是 None
    review: object = None
    #: 这一次转换的上下文（`conversion_context.ConversionContext`，2026-10-06）；人答完缺漏确认窗后重算要用
    context: object = None
    #: 程序执行的规则要问人的那几项（`bll/rules/program.Ask`，2026-10-09）：缺漏确认窗里多几问，
    #: 键是 `PROGRAM_ASK` + 工序名，人填的由 `apply_answers` 写成加工要求的一行
    program_asks: list = field(default_factory=list)
    #: 程序规则「合同上的格子没写时」（2026-11-01 大合同，`program.field_defaults`）：模板上的键 → 本厂的写法，
    #: 缺漏确认窗里那几格预填它（`any_export._plan_asks`）
    field_defaults: dict = field(default_factory=dict)
    #: 底单上的记号说明了分组时那一步做了什么（`bll/formats/mark_regroup.Regroup`，2026-10-17，只进回执）
    regroup: object = None
    #: 写法整理那一步做了什么（`bll/formats/wording_pass.Result`，2026-10-19，只进回执）；这一次没跑是 None
    wording: object = None
    #: 跑两遍比一比（`bll/formats/twice.Result`，2026-10-23）：两遍不一样、最后还空着的那几格交给缺漏确认窗；没跑是 None
    twice: object = None
    #: 落地前核对要**多问**的几格（2026-10-25，`form_check.VerifyReport.asks`）：[(键, 中文名, [可选的值…])]——值照样填着，
    #: 缺漏确认窗里那一格摆出来、值在下拉里让人认一下（需方像「地区 + 姓名」的散户写法）
    soft_asks: list = field(default_factory=list)
    #: 人在确认窗里答了两遍不一样的那几格之后重算用的：`_build` 之前那一份 JSON 与 `_build` 的参数（`rebuild`）
    prebuild: dict = field(default_factory=dict)
    #: 副框米数要问人（2026-10-27，`_ensure_frame_extras`）：(键 `FRAME_ASK`, 中文名, [下拉里的几个数…])；不问是 None
    frame_ask: object = None
    #: 产品名称里有程序认不出的那一层（2026-11-01 比对组组10「…+125R+…」）：[(键 `CONFIG_ASK` + 序号, 中文名, [印出来的那一份])]，
    #: 缺漏确认窗里问一句、编辑框空着开（`_config_asks`）；`config_ask_sources` 是每一问管的是填表那一份 JSON 里哪几种写法
    config_asks: list = field(default_factory=list)
    config_ask_sources: dict = field(default_factory=dict)
    #: 附加计费按个收、原文没写几个（2026-11-05 比对组组11「木箱包装300元/个」）：[(键 `EXTRA_ASK` + 序号, 中文名, [])]，
    #: 缺漏确认窗里问、空着开（`_extra_qty_asks`）；人答了由 `rebuild` 写进那一行的数量、整个 `_build` 重跑
    extra_asks: list = field(default_factory=list)
    #: 原文有一张按尺寸分档的价目表、有几种玻璃的几行落不进任何一档（2026-11-14 武清，`_fill_tier_prices`）：
    #: [(键 `PRICE_ASK` + 序号, 「单价（产品名称）」, [])]，`_build` 之后并进 `extra_asks`（借它进确认窗、答了整个重算）；
    #: `price_ask_sources` 是每一问管的是填表那一份 JSON 里哪几种写法
    price_asks: list = field(default_factory=list)
    price_ask_sources: dict = field(default_factory=dict)


#: 缺漏确认窗里「程序规则要问人」那几格的键前缀（模板上的键都是英文小写，撞不上）
PROGRAM_ASK = "program:"
#: 缺漏确认窗里「产品名称有一层认不出」那几问的键前缀（2026-11-01，`_config_asks`）
CONFIG_ASK = "config:"
#: 缺漏确认窗里「附加计费按个收、没写几个」那几问的键前缀（2026-11-05，`_extra_qty_asks`）；后面接填表那一份 JSON 里
#: `extras` 的第几行（只数是字典的行）
EXTRA_ASK = "extra:"
#: 缺漏确认窗里「价目表上落不进任何一档、单价问人」那几问的键前缀（2026-11-14，`_fill_tier_prices`）。**故意接在 `EXTRA_ASK` 后面**：
#: 确认窗收问法、答完整个重算、不把答案当模板上的格子并进来，这几处都认 `EXTRA_ASK` 打头的键（`any_export._plan_asks` /
#: `render_plan`、`apply_answers`），不用另开一条路；`rebuild` 里先认它
PRICE_ASK = EXTRA_ASK + "price:"
#: 缺漏确认窗里「原件写的面积和宽 × 高 × 数量对不上」那几问的键前缀（2026-12-03，`_area_asks`）；后面接逐片第几行
#: （填表那一份 JSON 里只数是字典的行）。同 `PRICE_ASK` 接在 `EXTRA_ASK` 后面：确认窗收问法、答完整个重算都现成
AREA_ASK = EXTRA_ASK + "area:"
#: 人在确认窗里定的面积，`rebuild` 写进填表那一份 JSON 的这个键：{行号: 面积}。没答的那几行重算时照旧空着
_AREA_ANSWERS = "_area_answers"
#: 同上，原件写的金额和面积 × 单价对不上的那几问（2026-12-03，`_area_asks`）与人定的金额
AMOUNT_ASK = EXTRA_ASK + "amount:"
_AMOUNT_ANSWERS = "_amount_answers"
#: 原件里写着两个不一样的定金（2026-12-04，`_deposit_asks`）：确认窗里问「预付定金」；人定的那个记在 `_DEPOSIT_ANSWER`。
#: `DEPOSIT_ASKED` 记在 data 上：问过人、人留空的，渲染那边不按本厂缺省补 30%（`exports_contract_xls.default_deposit`）
DEPOSIT_ASK = EXTRA_ASK + "deposit"
_DEPOSIT_ANSWER = "_deposit_answer"
DEPOSIT_ASKED = "_deposit_asked"
#: data 上记着「定金是按临时信息 / 人在确认窗里定的」：合同原件的钱那条路（`_totals_from_contract`）也照它，不照合同上的
_NOTES_DEPOSIT = "_deposit_from_notes"
_PICKED_DEPOSIT = "_deposit_picked"
#: 原件写的合计和逐行加出来的对不上（2026-12-04，`_totals`）：确认窗里问「合计金额 / 合计面积 / 合计数量」，键后面接
#: `total_amount` 这类；人定的记在 `_TOTAL_ANSWERS`：{键: 数}
TOTAL_ASK = EXTRA_ASK + "total:"
_TOTAL_ANSWERS = "_total_answers"
#: 宽 / 高 / 数量 / 单价在原文里找不到、落地前核对清掉了的那几格（2026-12-04，`form_check` 记在行上、`_cleared_asks` 问）：
#: 键后面接「行号.格名」；人填的由 `rebuild` 写回那一行
CELL_ASK = EXTRA_ASK + "cell:"
#: 逐片行上记着它是填表那一份 JSON 里第几行（只数是字典的行，2026-12-04）：面积、金额、清掉的格那几问都按它认行，
#: 两遍里只在一遍有的行人选了「不列」之后（`_DROPPED`）后面的行不跟着挪
ROW_KEY = "_row"
_DROPPED = "_dropped"
#: 落地前核对清掉了、要问人的那几格（`form_check._MUST_BE_IN_SOURCE`）与中文名
_CLEARED_FIELDS = {"width_mm": "宽", "height_mm": "高", "qty": "数量", "unit_price": "单价"}
#: 人在确认窗里答的附加计费数量，`rebuild` 写进填表那一份 JSON 的这个键：{行号: 数量}（模型交回的 JSON 里不会有下划线打头的键）
_EXTRA_ANSWERS = "_extra_qty"
#: 人在确认窗里写 / 挑的产品名称，`rebuild` 记进填表那一份 JSON 的这个键：[名称…]。人定过的那几行，程序不再照图纸换钢化程度
#: （`_temper_conflicts`，2026-11-24）
_CONFIG_ANSWERED = "_config_answered"


def _cfg() -> dict:
    return load_formats_config() or {}


def _text_model() -> str:
    """填厂里的单据（合同、订单、对账单，及「其他」版式）用哪个模型：`config/formats.yaml` 的 `model.form`。

    2026-10-16 用户拍板改用强模型（比对组：flash 两遍里有一遍漏行、宽高填反、照抄图纸标注、乱写项目名称）。
    **留空或没有这一格 = llm.yaml text 段的模型（max）**——升级上来的机器上，装机那天铺下的 formats.yaml
    没有这一格，照样走 max；那份里写着的 `model.text: qwen3.8-flash` 只管整理成文、订货明细那几条（`ai_convert`）。"""
    return str((_cfg().get("model") or {}).get("form") or "").strip()


def _model_name() -> str:
    """回执里记的模型名：`model.form` 留空时记 llm.yaml text 段那个（记成空串就看不出这一次用的是谁）。"""
    name = _text_model()
    if name:
        return name
    try:
        from bll.ai.llm_client import load_llm_config

        return str(((load_llm_config() or {}).get("text") or {}).get("model") or "").strip()
    except Exception:  # noqa: BLE001 - 只是回执里的一格，读不出就空着
        return ""


def _thinking() -> bool | None:
    """填表单是照抄原文，不需要思考链（实测快 20 倍以上）。判据只此一份：`ai_convert._thinking`。"""
    from bll.formats.ai_convert import _thinking as _formats_thinking

    return _formats_thinking()


# ---------------------------------------------------------------- 格式上的写法（规则）

# 版式上的写法原先写在 `config/prompt_doc_format.md`（每人一份的「个人转换规则」），按 `common` +
# 这种单据那一节**整节**接进提示词。2026-09-30 用户：「我本意是想把 ai 规则做进 RAG 里面，这样就可以
# 避免 ai 规则没读全的问题」「个人转换规则是完全弃用的，这个东西不应该独立于 ai 规则存在」——
# 现在它们是一条一条的 AI 规则（公司知识表里「类型 = 规矩」的页；随程序发的那几条在
# `config/prompt_knowledge_rules.md`），由 `bll/knowledge/assemble` 按版式 / 图纸 / 客户挑，
# 挑中的一条不裁。这里不再读任何规则文件。


# ---------------------------------------------------------------- 固定话术与交期

#: 有「加工要求」那一栏、由程序贴固定话术与开单当天的版式：加工承揽合同（附 / 不附明细）与订单
#: （2026-10-19 比对组组7：员工开的订单同样写「成品质量符合国标。」「此单价含税。」「…发货前付清余款」、
#: 订货日期填开单当天）。对账单不在——它填对账那天、也没有加工要求栏
_REQ_BLOCK_LAYOUTS = ("contract", "order")


def _fam(layout_key: str) -> str:
    """这一种版式归哪一族（同族版式、本厂新建的出单格式照它的 base；判据只在 `knowledge.model.family`）。"""
    from bll.knowledge.model import family

    return family(layout_key)


def _doc_zh(layout_key: str) -> str:
    """这种单据在提示词里叫什么：厂里那几种照 `_DOC_ZH`；本厂新建的出单格式写它的名字（2026-12-03）。"""
    if layout_key in _DOC_ZH:
        return _DOC_ZH[layout_key]
    from bll.knowledge.model import is_format_key

    if is_format_key(layout_key):
        from bll.formats import company_templates

        return company_templates.display_name(layout_key)
    return "单据"


def _has_requirements_block(layout_key: str) -> bool:
    return _fam(layout_key) in _REQ_BLOCK_LAYOUTS

#: 固定话术与「中空玻璃默认交期」的**代码缺省是空的**（2026-09-28 用户：软件不只给一家厂用，
#: 写死的内容不能影响别的公司）。原先这里写着一家厂的那几句话与「12 天」，别的厂不改配置就照它
#: 出合同。现在按公司下发：本厂资料的 `contract_wording` > formats.yaml 里的老位置 > 这里
#: （`bll/company.contract_wording`）。只有「凭什么认中空」那几个词是行业通用的，留在代码里。
#: 凭什么认中空（行业通用，代码里垫底）。本厂资料或 formats.yaml 里配的词**并进来，不替换**（`_is_insulated`）：
#: 老机器装机那天抄出来的那份配置只有前五个词。2026-10-16 补后四个：ALA 那一单的配置写的是
#: 「16A黑色铝条(结)」，前五个词一个都不在里面，这一单没被认成中空。
_INSULATED_MARKS = ("中空", "暖边", "空气层", "Ar", "氩", "铝条", "隔条", "(结)", "（结）")

_WORDING_DEFAULTS = {
    "price_note": "",
    "before_price": [],
    "tail": [],
    "drop_when_ship": [],
    "insulated_lead_days": 0,
    "insulated_marks": list(_INSULATED_MARKS),
    # 加工承揽合同的订货时间填开单当天（2026-10-16 用户拍板「开单当天」：员工两次都这么填，ALA 那单下单资料写 10-12、
    # 合同写 10-13）。代码缺省不开——别的厂照原件上的日期；开不开按本厂资料（`contract_wording.order_date_today`）
    "order_date_today": False,
    # 订单「备注」栏里的加工要求编号写（「1、精磨四边。2、…」，2026-10-19 比对组组7：员工开的订单与空白订单模板预印的
    # 都编着号；加工承揽合同按 10-16 拍板不编号）。代码缺省不开，按本厂资料 `contract_wording.order_numbered`；
    # 编号在出表那一步（`exports_order_xls`），确认窗里答的那几行也编得上
    "order_numbered": False,
    # 合同原件没写预付定金时按合计的百分之几补一笔、四舍五入取整到多少元（2026-10-20 用户「合同默认收30%定金，并取整」，
    # 追问拍板取整到千元——那是锦绣前程的做法，写在它的本厂资料里：30 / 1000）。代码缺省 0 = 不补、两格照 09-18 拍板空着；
    # 只管加工承揽合同与 Word 大合同，订单（10-20 拍板只填应付余额 = 合计）与对账单不补。算在 `exports_contract_xls.default_deposit`
    "deposit_percent": 0,
    "deposit_round_to": 1,
}


def _wording() -> dict:
    """逐项覆盖，不整段替换：本厂资料或配置里只写了一格，别的仍按缺省。"""
    from bll import company

    out = dict(_WORDING_DEFAULTS)
    for key, value in company.contract_wording(_cfg().get("contract_wording")).items():
        if key in out and value is not None:
            out[key] = value
    return out


#: 加工要求里「这一项没有」的填空话：「原片品牌未提供」「膜系：无」（比对组真跑里出现过；人工合同从来不写，没有的那一项整行不写）
_FILLER_RE = re.compile(r"^[^：:，,。；;]{0,8}(未提供|未指定|未写|未注明|不详|无)$")


def _tidy_requirements(requirements: str) -> str:
    """加工要求的两样机械毛病收一下（2026-10-16 比对组真跑，flash 时有时无）：
    几句用「。；」粘成一行的拆回几行；「原片品牌未提供；」「膜系：无」这种填空的那一截拿掉（整行都是就整行拿掉）。
    别的一个字不动。"""
    out: list[str] = []
    for line in str(requirements or "").splitlines():
        for piece in re.split(r"(?<=。)\s*[；;]\s*", line):
            parts = re.split(r"(?<=[；;])", piece)
            kept = [p for p in parts if not (p.strip() and _FILLER_RE.match(_wording_core(p)))]
            text = "".join(kept).strip()
            if text or not piece.strip():
                out.append(text if text else piece)
    return "\n".join(out)


#: 「原片」前面只有厚度、颜色这类字的那一截（「19mm超白钢化原片」「15mm超白原片」）：那不是原片品牌
_SPEC_SHEET = re.compile(r"^\s*(\d+(\.\d+)?\s*(mm|MM|厘|毫米)?)?\s*(超白玻|超白|白玻|普白|浮法|钢化|半钢化|玻璃)*\s*原片\s*[；;，,。]?\s*")


def _drop_spec_sheet(requirements: str) -> str:
    """加工要求里「〈厚度颜色〉原片；」那一截拿掉（2026-10-16 比对组第二轮：强模型照规则里「〈原片品牌〉原片；精磨四边。」
    那一行的样子填，原件没写品牌就拿厚度和颜色顶上，「19mm超白钢化原片；精磨四边。」）。原片那半句只写品牌，
    前面只有厚度、颜色的就不是品牌。「信义原片」「信义超白原片」这种带着别的字的照留。别的一个字不动。"""
    out = []
    for line in str(requirements or "").splitlines():
        got = _SPEC_SHEET.match(line)
        if got and got.group(0).strip() and got.end() < len(line.rstrip()):
            line = line[got.end():]
        elif got and got.end() >= len(line.rstrip()) and line.strip():
            continue                    # 整行就是「15mm超白原片。」
        out.append(line)
    return "\n".join(out)


def _drop_product_lines(requirements: str, items: list[dict]) -> str:
    """加工要求里**整行就是某一种产品名称**的那几行拿掉（2026-10-16 比对组：临时信息写「19mm超白钢化，180/平方米…」，
    模型把「19mm超白钢化」单独抄成了加工要求的一行）。只拿掉和逐片明细里某个产品名称一字不差的行（去掉空白与句末标点），
    别的一个字不动——产品名称有自己的那一行，加工要求里再印一遍就是印了两遍。"""
    names = {_wording_core(str(it.get("product_config") or "")) for it in items or [] if isinstance(it, dict)}
    names.discard("")
    if not names or not requirements:
        return requirements
    kept: list[str] = []
    for line in requirements.splitlines():
        if _wording_core(line) in names:
            continue
        # 「19mm超白钢化；精磨四边。」：分号前那一截就是产品名称，拿掉那一截、后半句留着（同一天第二遍真跑看到的）
        parts = re.split(r"(?<=[；;])", line)
        if len(parts) > 1 and any(_wording_core(p) in names for p in parts):
            line = "".join(p for p in parts if _wording_core(p) not in names).strip()
            if not line:
                continue
        kept.append(line)
    return "\n".join(kept)


_FREIGHT_IN_RE = re.compile(r"(?<!不)含(?:税)?运(?:费|送)")


def _source_says_freight(source: str | None) -> bool:
    """原文自己写明了单价含运费（「含运费」「含税含运费」「含运送至某地」）；「不含运费」不算。原文空着回 False。"""
    src = re.sub(r"\s+", "", str(source or ""))
    return bool(src) and bool(_FREIGHT_IN_RE.search(src))


def _said_in(extra: str, source: str | None) -> bool:
    """「此单价含X」的 X 原文里写过没有（见 `_apply_wording`）。原文是空的查不了，当写过。"""
    src = re.sub(r"\s+", "", str(source or ""))
    if not src:
        return True
    return f"含{extra}" in src or (bool(extra) and f"含{extra[0]}" in src)


_CORE_NO_RE = re.compile(r"^\s*\d{1,2}\s*[、.．]\s*")
#: 加工要求末尾那一行「〈包装〉，〈提货〉。」长什么样（同 `wording_pass._PACK_LINE_RE`）：固定话术要贴在它前面。
#: 「双面贴膜。」「木箱包装。」这种没写提货的也认（2026-10-26 贴膜一律写进包装、箱子写「〈箱〉包装」）
_PACK_LINE_RE = re.compile(r"珍珠棉|木箱|纸箱|铁箱|铁架|裸片|包装|贴膜|保护膜|装柜|自提|送至|送货")
_CORE_LABEL_RE = re.compile(r"^[^：:，。；]{1,6}[：:]")


def _wording_core(line: str) -> str:
    """一行话去掉编号、「质量要求：」这种短前缀、句末标点之后的样子——认「模型写的就是那一句固定话术」用。"""
    s = _CORE_NO_RE.sub("", str(line or "").strip())
    s = _CORE_LABEL_RE.sub("", s)
    return s.strip().rstrip("。；;.，, ").strip()


def _apply_wording(text: str, mode: str, *, source: str | None = None) -> str:
    """加工要求栏尾部的固定段（2026-09-18 用户「此段为固定格式」）。

    **这几句由模块贴，不问模型**（铁律 1）：它是每份合同都一样的商务话术，
    交给模型每次都可能被改写一遍，而这是要签字盖章的文书。模型只管把原件上
    真写了的抄回来——写了「此单价含自爆。」就并成「此单价含税含自爆。」。

    `如需代办运输运费另计。` 在提货方式已经是代办运输时去掉（用户原话：
    「如订单为代办运输则删掉这句」）。

    订单同样贴这几句（2026-10-19 比对组组7：员工开的订单写「成品质量符合国标。」「此单价含税。」
    「裸片，自提，如需代办运输，运费另计，发货前付清余款。」，与合同一样的话术）。

    「此单价含税…」那一句**模型写在哪儿就贴在哪儿**（2026-10-16 比对组：四份人工合同里三份是
    「成品质量符合国标。／此单价含税。／裸片，自提。／发货前付清余款」，价格那句在包装那一行前面；
    原先一律排到最后）。位置由本厂的规则定（加工要求怎么排那一条），程序只照着放、并上「含运费」这类；
    模型没写这一句就照旧接在最后。

    `before_price`（2026-10-16）：每份合同都要有、贴在价格那一句**前面**的几句——锦绣前程是「成品质量符合国标。」：
    四份人工合同一字不差，原件写没写质量要求、写的是客户自己的标准，都照写这一句。原先交给模型（规则写「底单没写质量要求
    就不写」），比对组两单原件没提质量、人工照写了、转出来的没有。模型自己写了一样的（含「质量要求：」这种前缀、
    带不带句号）就只印一遍。

    `source`（原文）给了、又不是空的：模型那句「此单价含…」里**原文没写过的「含…」不并**（2026-10-16 比对组：
    原文写「含税出厂价」——出厂价正是不含运费——模型写成「此单价含运费。」，合同上就印成了含运费）。
    认法：原文里有「含X」或「含」+ X 的头一个字（「含运送至天津」认「运费」）。原文是空的（整份扫描件直接交给模型）
    查不了，照模型写的并。
    """
    w = _wording()
    base = str(w.get("price_note") or "").strip()
    before = [str(x).strip() for x in (w.get("before_price") or []) if str(x).strip()]
    before_cores = {_wording_core(x) for x in before}
    tail = [str(x).strip() for x in (w.get("tail") or []) if str(x).strip()]
    drop = {str(x).strip() for x in (w.get("drop_when_ship") or [])}

    kept: list[str] = []
    extras: list[str] = []
    price_at: int | None = None
    for line in (text or "").splitlines():
        s = line.strip()
        if s in tail:
            continue                    # 模型自己抄了一遍，别印两遍
        if s and _wording_core(s) in before_cores:
            continue                    # 固定那几句由程序贴在价格那一句前面
        if base and s.startswith("此单价"):
            # 「此单价含自爆。」→ 记下「自爆」，「含税」由固定话术出
            extras.extend(x for x in re.findall(r"含([^含。；，、\s]+)", s) if x != "税" and _said_in(x, source))
            if price_at is None:
                price_at = len(kept)
            continue
        kept.append(line.rstrip())
    while kept and not kept[-1]:
        kept.pop()
    if base and _source_says_freight(source) and "运费" not in extras:
        # 原文明说单价含运费（「含税含运费到货价格」「含运送至天津」），模型漏写也并上（2026-10-19 组5 真跑漏了）。
        # 「不含运费」「出厂价」不算；原文是空的（整份扫描件直发）查不了，照旧只看模型写的
        extras.append("运费")
    block = list(before)
    if base:
        block.append(base + "".join(f"含{x}" for x in dict.fromkeys(extras)) + "。")
    at = price_at if price_at is not None and price_at < len(kept) else len(kept)
    if price_at is None and kept and _PACK_LINE_RE.search(kept[-1]):
        # 模型没写价格那一句（写法整理那一步本来就把固定的几句拿掉了）：固定那几句贴在包装与提货那一行**前面**
        # （2026-10-16 四份人工合同与 2026-10-19 组7 的员工订单都是「成品质量符合国标。／此单价含税。／裸片，自提。／发货前付清余款」）
        at = len(kept) - 1
    kept[at:at] = block
    for line in tail:
        if mode == "乙方送货" and line in drop:
            continue
        kept.append(line)
    return "\n".join(kept)


def _norm_date(text: str) -> str:
    """日期写成厂里那三种单据上的样子：`2026 年 09月 18日`。

    **只改写法，不改日期本身**；认不出来的原样返回（认不出就别动，乱改比不改糟）。
    认法只认 `bll/dates.parse` 一份（2026-10-04 第五波 W21）；这里认两位年份（模型抄回来的写法
    五花八门，「26年9月16日」也要认），但数字两边不许紧挨着别的数字——原先这条正则会把
    「13.5.2026」读成 2013 年 05 月 20 日；不存在的日子（2 月 30 日）原样返回。
    """
    from bll import dates

    got = dates.parse(text or "", two_digit_year=True)
    return dates.zh(got) if got is not None else text


def _is_insulated(items: list[dict]) -> bool:
    """产品名称里有中空：认得出那几个字（`_INSULATED_MARKS` + 配置里加的），或者有一层是中空层「16A」「12Ar」
    （2026-11-01 比对组组9 回归：图纸那一单产品名称是「…+16A+15mm超白钢化」、一个「中空」都没有，程序规则「原件没写铝条 /
    结构胶就补」一条都没跑，员工合同照写「中空：折弯铝条，黑色结构胶；」；规则 38 本来就把 A 算作中空层）。"""
    from bll.formats.sheet_facts import has_gap_layer

    configured = [str(x) for x in (_wording().get("insulated_marks") or []) if str(x).strip()]
    marks = list(dict.fromkeys([*_INSULATED_MARKS, *configured]))
    for it in items:
        config = str(it.get("product_config") or "")
        if any(m in config for m in marks) or has_gap_layer(config):
            return True
    return False


#: 人在缺漏确认窗里补的、程序要照样归一写法的日期格（同 `_build` 对模型那一份做的）
_DATE_KEYS = ("order_date", "delivery_date")


def apply_answers(values: dict, data: dict, filled: dict) -> tuple[dict, dict, list[str]]:
    """人在缺漏确认窗里补的那几格并进来，**再跑一遍程序自己那几道确定性的处理**（2026-10-06）。

    原先人补的值原样写进格子，程序对模型那一份做的事一样都不做：日期写法不归一（单据上一格
    「2026 年 10月 08日」一格「10.8」）、补了订货日期也不按中空玻璃的规矩推交期。不重跑落地前逐格核对——
    人填的值本来就不在原件里，跑了就会被当成编数清掉。不问模型（铁律 1）。
    返回 (values, data, 要说给人听的几句)；人填的值一个字不改，只改写法。"""
    values, data = dict(values or {}), dict(data or {})
    from bll.formats.twice import TWICE_ASK

    # 两遍不一样的那几格（`twice:` 打头）由 `rebuild` 并进来，不在这里（2026-10-23）
    got = {k: str(v).strip() for k, v in (filled or {}).items()
           if str(v or "").strip() and not str(k).startswith((TWICE_ASK, CONFIG_ASK, EXTRA_ASK)) and str(k) != FRAME_ASK}
    said: list[str] = []
    # 程序规则问人的那几项（2026-10-09）：人填的写成加工要求的一行（接在编号条目末尾，原有的行一个字不动）
    asked = {k[len(PROGRAM_ASK):]: v for k, v in got.items() if k.startswith(PROGRAM_ASK)}
    got = {k: v for k, v in got.items() if not k.startswith(PROGRAM_ASK)}
    if asked:
        from bll.rules import program

        req = str(data.get("requirements") or values.get("requirements") or "")
        for name, value in asked.items():
            req = program.insert_line(req, name, value, bare=name in set(data.get("program_bare") or ()))
        values["requirements"] = data["requirements"] = req
        # 「确认窗里定的」：人填的、或预填的本厂写法人看过点了，两样都算（`any_export.render_plan` 不把后者数成手填）
        said.append("这几项按确认窗里定的补进了加工要求：" + "、".join(f"{n}（{v}）" for n, v in asked.items()) + "。")
    for key in _DATE_KEYS:
        if key in got:
            norm = _norm_date(got[key])
            got[key] = norm or got[key]
    values.update(got)
    # `data` 与 `values` 有几格是同一件事（渲染件两边都读），人补了就一起补上
    # 「合同号」那一格（`contract_no`）是程序填的订单号，人补的值不并进来（2026-10-23；缺漏确认窗本来也不问它）
    if "contract_no" in got:
        values["contract_no"] = str(data.get("contract_no") or "")
    for key in ("customer", "order_date", "delivery_date",
                "requirements", "project_name"):
        if key in got:
            data[key] = got[key]
    if "order_date" in got and not str(values.get("delivery_date") or "").strip():
        when, why = _lead_delivery(got["order_date"], data.get("items") or [])
        if when:
            values["delivery_date"] = data["delivery_date"] = when
            said.append(why)
    return values, data, said


def rebuild(form: FormResult, answers: dict) -> tuple[dict, dict] | None:
    """人在缺漏确认窗里答了「两遍不一样」的那几格（`twice.TWICE_ASK` 打头，2026-10-23）、副框米数（`FRAME_ASK`，2026-10-27）
    或产品名称（`CONFIG_ASK` 打头，2026-11-01：这一种的每一行都换成人写的，`_build` 照常补 mm、(结)）：
    写进 `_build` 之前那一份 JSON，
    **整个 `_build` 再跑一遍**——面积、金额、合计、定金余款、交期、加工要求那几道程序的处理跟着重算，不在渲染那头另算一份。
    不问模型。逐片那几格的行号是最后那份明细里的行号（`twice.asks_after_build` 给的），这里换回那一份 JSON 里的行号。
    一格都没写进去回 None（照原来那一份出）。"""
    import copy

    from bll.formats import twice

    pre = getattr(form, "prebuild", None) or {}
    obj = pre.get("obj")
    if not isinstance(obj, dict) or not answers:
        return None
    obj = copy.deepcopy(obj)
    dict_rows = [i for i, r in enumerate(obj.get("items") or []) if isinstance(r, dict)]
    changed = False
    for key, value in answers.items():
        text = str(value or "").strip()
        if str(key) == DEPOSIT_ASK or str(key).startswith(TOTAL_ASK):
            # 定金 / 合计（2026-12-04）：人挑的那一个记进填表那一份，`_build` 照它填、余款跟着算
            got = _num(re.split(r"[（(]", text, maxsplit=1)[0])
            if got is not None and got >= 0:
                if str(key) == DEPOSIT_ASK:
                    obj[_DEPOSIT_ANSWER] = got
                else:
                    obj.setdefault(_TOTAL_ANSWERS, {})[str(key)[len(TOTAL_ASK):]] = got
                changed = True
            continue
        if str(key).startswith(CELL_ASK):
            # 原文里找不到、清掉了的宽 / 高 / 数量 / 单价（2026-12-04）：人填的写回那一行（行号是填表那一份里只数字典的第几行）
            got = _num(re.split(r"[（(]", text, maxsplit=1)[0])
            row, _, field_name = str(key)[len(CELL_ASK):].partition(".")
            if got is not None and row.isdigit() and field_name in _CLEARED_FIELDS \
                    and 0 <= int(row) < len(dict_rows):
                target = obj["items"][dict_rows[int(row)]]
                target[field_name] = got
                target["amount"] = None
                if field_name != "unit_price":
                    target["area_m2"] = None
                changed = True
            continue
        if str(key).startswith((AREA_ASK, AMOUNT_ASK)):
            # 面积 / 金额（2026-12-03）：人挑的那一个写进填表那一份，`_build` 里 `_area_asks` 照它填、合计跟着算。
            # 下拉里那一项是「7.65（原件写的）」，人自己写的可能带千分位逗号（「4,160.94」）：括号前那一截按数读
            got = _num(re.split(r"[（(]", text, maxsplit=1)[0])
            got = got if got is not None and got > 0 else None
            area = str(key).startswith(AREA_ASK)
            row = str(key)[len(AREA_ASK if area else AMOUNT_ASK):]
            if got is not None and row.isdigit():
                obj.setdefault(_AREA_ANSWERS if area else _AMOUNT_ANSWERS, {})[row] = got
                changed = True
            continue
        if str(key) == FRAME_ASK:
            # 副框米数（2026-10-27）：写进填表那一份，`_build` 里 `_ensure_frame_extras` 照它填米数
            if _frame_answer(text) is not None:
                obj[_FRAME_ANSWER] = text
                changed = True
            continue
        if str(key).startswith(PRICE_ASK):
            # 价目表上落不进任何一档的那一种玻璃的单价（2026-11-14）：这一问管的那几种写法、单价空着的每一行都写上，
            # `_build` 里 `price_fill` 照它算金额、合计跟着算
            got = _frame_answer(text)
            srcs = set((getattr(form, "price_ask_sources", None) or {}).get(str(key)) or ())
            if got is not None and srcs:
                for row in obj.get("items") or []:
                    if isinstance(row, dict) and _s(row.get("product_config")) in srcs and _num(row.get("unit_price")) is None:
                        row["unit_price"] = _fmt(got)
                        row["amount"] = None
                        changed = True
            continue
        if str(key).startswith(EXTRA_ASK):
            # 附加计费的数量（2026-11-05）：记进填表那一份（`_EXTRA_ANSWERS`，按问的那一格的行号），`_build` 里照它填那一行的数量、
            # `price_fill.fill_items` 照它算金额、合计跟着算。程序照原件补的那一行（`_ensure_box_extras`）不在模型那一份里，所以不改那一行
            got = _frame_answer(text)
            row = str(key)[len(EXTRA_ASK):]
            if got is not None and row.isdigit():
                obj.setdefault(_EXTRA_ANSWERS, {})[row] = _fmt(got)
                changed = True
            continue
        if str(key).startswith(CONFIG_ASK):
            # 产品名称（2026-11-01）：这一问管的那几种写法，每一行都换成人写的
            srcs = set((getattr(form, "config_ask_sources", None) or {}).get(str(key)) or ())
            if text and srcs:
                for row in obj.get("items") or []:
                    if isinstance(row, dict) and _s(row.get("product_config")) in srcs:
                        row["product_config"] = text
                        changed = True
                answered = obj.setdefault(_CONFIG_ANSWERED, [])
                if text not in answered:
                    answered.append(text)
            continue
        path = str(key)[len(twice.TWICE_ASK):] if str(key).startswith(twice.TWICE_ASK) else ""
        if not path or not text:
            continue
        if path.startswith("rows."):
            # 两遍里只在一遍有的行（2026-12-04，`twice.asks_after_build`）：第一遍有的选「不列」就去掉（只做记号，后面的行号不挪），
            # 第二遍有的选「列上」就加在最后；选的是照原样的那一项什么都不改
            kind, _, n = path[len("rows."):].partition(".")
            if not n.isdigit():
                continue
            if kind == "drop" and text.startswith(twice.ROW_SKIP[0]) and int(n) < len(dict_rows):
                obj["items"][dict_rows[int(n)]][_DROPPED] = True
                changed = True
            adds = list(getattr(getattr(form, "twice", None), "add_rows", None) or [])
            if kind == "add" and text.startswith(twice.ROW_KEEP[0]) and int(n) < len(adds):
                obj.setdefault("items", []).append(copy.deepcopy(adds[int(n)]))
                changed = True
            continue
        if path.startswith("items."):
            parts = path.split(".", 2)
            try:
                idx = int(parts[1])
            except (IndexError, ValueError):
                continue
            if len(parts) != 3 or not 0 <= idx < len(dict_rows):
                continue
            path = f"items.{dict_rows[idx]}.{parts[2]}"
        changed = twice.set_cell(obj, path, text) or changed
    if not changed:
        return None
    again = FormResult()
    _build(again, obj, **dict(pre.get("kwargs") or {}))
    return again.values, again.data


def _issue_day() -> str:
    """开单当天（北京时间，`bll/clock`），写成单据上那个样子（`2026 年 10月 16日`）。"""
    from bll import clock, dates

    return dates.zh(clock.now().date())


def _lead_delivery(order_date: str, items: list[dict]) -> tuple[str, str]:
    """原件没写交货时间、这一单又是中空玻璃：按订货日期往后 N 天补。

    返回 (日期, 要说给人听的那句话)。补不出来就两个都是空串——**日子不许硬凑**：
    订货日期没读出来、或者看不出是不是中空，都如实空着（铁律 3）。

    依据：2026-09-18 用户「交期中空玻璃无要求默认12天」。真实那一单 09-18 订货、
    09-30 交货，正好 12 天。天数是那家厂的规矩，2026-09-28 起在本厂资料里配，代码缺省是 0（不补）。
    """
    days = _wording().get("insulated_lead_days")
    try:
        days = int(days)
    except (TypeError, ValueError):
        return "", ""
    if days <= 0 or not _is_insulated(items):
        return "", ""
    from datetime import timedelta

    from bll import dates

    got = dates.parse(order_date or "", two_digit_year=True)   # 与 `_norm_date` 同一个认法
    if got is None:
        return "", ""
    try:
        when = got + timedelta(days=days)
    except OverflowError:
        return "", ""
    text = dates.zh(when)
    return text, (f"原件没写交货时间，这一单是中空玻璃，按订货日期往后 {days} 天"
                  f"填的「{text}」——不对就在单据上改掉")


#: 原件里的「工期 30 天」（2026-10-19 比对组组5，用户拍板 7A）：只认「工期 / 交期 / 交货期 / 货期 / 生产周期」后面紧跟的一个数。
#: 「25-30 天」这种范围对不上（数后面不是「天」），不算；「工作日」不算（算不准是哪几天）
_LEAD_DAYS_RE = re.compile(r"(?:工期|交期|交货期|货期|生产周期|交货周期)\s*[为是:：]?\s*(?:约|大约|大概)?\s*(\d{1,3})\s*(?:个)?\s*(?:天|日(?!期))")
#: 原件里写着的定金（「定金：4万」「4万定金」「预付款 10000 元」）
#: 「定金改成15000」（临时信息里常这么写，2026-12-04）也认
_DEPOSIT_RES = (
    re.compile(r"(?:定金|订金|预付款)\s*(?:改成|改为|换成|调成)?\s*[:：为是]?\s*(?:人民币|RMB)?\s*[¥￥]?\s*(\d+(?:\.\d+)?\s*(?:万|千)?)\s*(?:元)?"),
    re.compile(r"[¥￥]?\s*(\d+(?:\.\d+)?\s*(?:万|千)?)\s*(?:元)?\s*(?:的)?\s*(?:定金|订金)"),
)
_MONEY_KEYS = ("deposit", "balance", "total_amount")


#: 聊天 / 短信里光写「，7天。」的交期（2026-10-19 比对组组7：「…保定代丽 〈手机号〉,7天。」）：
#: 一行末尾、前面是逗号或空白的「N天」才算；「7天内」「15 天左右」这种带着一两个字的尾巴也算，别的不算
_LEAD_BARE_RE = re.compile(
    r"(?:^|[，,;；、\s])(?:约|大约|大概)?(\d{1,3})\s*(?:个)?天(?:交货|出货|发货|完成|左右|内)?[。.!！]?\s*$", re.M)
#: 第一遍把「7天」抄进 texts 时起的标题（「工期」「交期」）与那一段的样子（「7天」「约 10 天」）
_LEAD_TITLE_RE = re.compile(r"工期|交期|交货|货期|周期|交付")
_LEAD_BODY_RE = re.compile(r"^\s*(?:约|大约|大概)?(\d{1,3})\s*(?:个)?\s*天")
#: 原件里**任何地方**提到的「N 天」（2026-10-25 用户：「现在假如提到天数，一定是交货日期的相关信息。直接累加到订货日期就是
#: 交货日期了」）：不再只认「工期 / 交期」后面的、行末的。数字前面紧挨着数字或小数点的不算（「2026.10.7天」），「N天前」不算，
#: 「工作日」不算（没有「天」字）。几处写的天数不一样时照旧不填（`_delivery_from_lead` 只认恰好一个数）
_ANY_DAYS_RE = re.compile(r"(?<![0-9.～~至到\-—])(?:约|大约|大概)?(\d{1,3})\s*(?:个)?\s*天(?![前气])")


def _lead_days_in(source_text: str, texts=None) -> set[int]:
    """原件（与第一遍交回的说明段）里写着的工期天数，几种写法都认。

    先认写明了「工期 / 交期」的与行末光写「，7天。」的（2026-10-19）；一个都没有才认原件里任何地方提到的「N 天」
    （2026-10-25 用户「提到天数一定是交货日期」）——写明了的那一处比散落的更算数。"""
    text = str(source_text or "")
    found = {int(m.group(1)) for m in _LEAD_DAYS_RE.finditer(text)}
    found.update(int(m.group(1)) for m in _LEAD_BARE_RE.finditer(text))
    for t in texts or []:
        if not isinstance(t, dict) or not _LEAD_TITLE_RE.search(str(t.get("title") or "")):
            continue
        body = str(t.get("body") or "")
        m = _LEAD_BODY_RE.match(body)
        if m:
            found.add(int(m.group(1)))
        found.update(int(x.group(1)) for x in _LEAD_BARE_RE.finditer(body))
    if not found:
        found = {int(m.group(1)) for m in _ANY_DAYS_RE.finditer(text)}
        for t in texts or []:
            if isinstance(t, dict):
                found.update(int(m.group(1)) for m in _ANY_DAYS_RE.finditer(str(t.get("body") or "")))
    return {n for n in found if n > 0}


def _delivery_from_lead(order_date: str, source_text: str, texts=None) -> tuple[str, str]:
    """原件写着工期 N 天、又没写交货时间：交货时间 = 订货时间往后 N 天。返回 (日期, 说给人听的那句)；
    算不出两个都空：原件里的工期不止一个数（两份文件各写一个）、订货时间读不出，都不硬凑（铁律 3）。
    `texts`：第一遍交回的说明段——聊天里光写「7天」的，模型常把它抄成标题「工期」的一段（2026-10-19 比对组组7）。"""
    days = sorted(_lead_days_in(source_text, texts))
    if len(days) != 1 or days[0] <= 0:
        return "", ""
    from datetime import timedelta

    from bll import dates

    got = dates.parse(order_date or "", two_digit_year=True)
    if got is None:
        return "", ""
    try:
        when = got + timedelta(days=days[0])
    except OverflowError:
        return "", ""
    text = dates.zh(when)
    return text, f"原件写着工期 {days[0]} 天，交货时间按订货时间往后 {days[0]} 天填的「{text}」。"


def _money_in_plain(obj: dict) -> None:
    """模型照抄回「4万」「1.5万」这种钱（`_num` 读不成数）：就地读成数字（`ai_convert.cn_money`）。别的值一个不动。"""
    from bll.formats.ai_convert import cn_money

    for key in _MONEY_KEYS:
        value = obj.get(key)
        if isinstance(value, str) and value.strip() and _num(value) is None:
            got = cn_money(value)
            if got is not None:
                obj[key] = _fmt(got)


#: 一张单据合计那一行上的合计（「合计金额：38551.40 | 预付定金：15000.00 | 应付余额：23551.40」）
_SUMMARY_TOTAL_RE = re.compile(r"(?:合计金额|合计|总计|总金额)\s*[:：]?\s*(?:人民币|RMB)?\s*[¥￥]?\s*(\d[\d,]*(?:\.\d+)?)")


def _rows_total(items: list[dict] | None, extras: list[dict] | None = None) -> float | None:
    """逐片（加附加计费）照原件写着的金额、或面积 × 单价加起来；有一行算不出就回 None。"""
    rows = [it for it in (items or []) if isinstance(it, dict)]
    if not rows:
        return None
    total = 0.0
    for it in rows + [x for x in (extras or []) if isinstance(x, dict)]:
        amount = _num(it.get("amount"))
        if amount is None:
            area, price = _num(it.get("area_m2")), _num(it.get("unit_price"))
            w, h, q = _num(it.get("width_mm")), _num(it.get("height_mm")), _num(it.get("qty"))
            if area is None and None not in (w, h, q):
                area = w * h * q / 1_000_000
            if area is None or price is None:
                return None
            amount = area * price
        total += amount
    return total


def _deposit_in_source(source_text: str, items: list[dict] | None = None,
                       extras: list[dict] | None = None) -> tuple[float | None, str]:
    """原件里写着的定金只有一处（一个数）时拿它。两处写了两个数、一处都没有，都回 None（不替人挑）。

    **一张单据合计那一行上的定金，那张单据的合计与这一单对不上就不拿**（2026-10-23 比对组组4 星创：底单是改之前开出去的
    那份订货明细，「合计金额：38551.40 | 预付定金：15000.00」，这一单按改后的明细是 30481.96——规则与护栏都要求旧定金空着，
    模型也空着，这里原先照样填回了 15000）。这一单的合计算不出时也不拿那一行的定金；不在合计那一行上的（聊天里
    「定金4万」，2026-10-19 组5）照旧拿。"""
    found = _deposits_in_source(source_text, items, extras)
    if len(found) != 1:
        return None, ""
    value, raw = next(iter(found.items()))
    return value, f"原件里写着「{raw}」，预付定金按它填的 {_fmt(value)}。"


def _deposits_in_source(source_text: str, items: list[dict] | None = None,
                        extras: list[dict] | None = None) -> dict[float, str]:
    """原件里写着的定金：{数: 原话}（合计那一行上、合计和这一单对不上的不算，见 `_deposit_in_source`）。
    两个以上就是两处说法不一样（2026-12-04，`_deposit_asks`）。"""
    from bll.formats.ai_convert import cn_money

    text = str(source_text or "")
    found: dict[float, str] = {}
    for rx in _DEPOSIT_RES:
        for m in rx.finditer(text):
            got = cn_money(m.group(1).replace(" ", ""))
            if got is None or got <= 0:
                continue
            start = text.rfind("\n", 0, m.start()) + 1
            end = text.find("\n", m.end())
            line = text[start:(end if end >= 0 else len(text))]
            summary = _SUMMARY_TOTAL_RE.search(line)
            if summary:
                theirs = _num(summary.group(1).replace(",", ""))
                ours = _rows_total(items, extras)
                if theirs is None or ours is None or abs(theirs - ours) > max(1.0, ours * 0.01):
                    continue
            found.setdefault(got, m.group(0).strip())
    return found


def _num(value):
    """读成数。读不出返回 None——**不猜、不用 0 顶替**（铁律 3）。

    2026-10-04 起判据收进 `bll/numfmt.parse_num`（这一波收成的那一份）：去千分位逗号（全角半角都去）
    照旧（全角数字 float() 本来就认），多认了全角小数点、全角负号，另加「nan / inf / 1_000 不算数」
    ——模型回的 "nan" 原先读成 NaN、当成一个数往下传。上标、圈码（「12²」「⑫」）照旧不算数。"""
    from bll.numfmt import parse_num

    return parse_num(value)


#: 逐片明细里只该是数的那几格
_ITEM_NUMBER_KEYS = ("height_mm", "width_mm", "qty", "area_m2", "unit_price", "amount")
#: 数字后面跟着的一截括号说明（「2684（画了三角）」「1（打勾）」）
_MARK_TAIL = re.compile(r"\s*[（(][^（）()]{0,24}[)）]\s*$")
#: 数字后面跟着的单位（「7块」「2片」「180元」）：原件手写清单就这么写，模型照抄进了数字格
_UNIT_TAIL = re.compile(r"(?<=\d)\s*(块|片|件|个|套|樘|张|元|平方米|平方|平米|㎡|m²|mm|毫米)\s*$")


def _strip_cell_marks(obj):
    """逐片明细的数字格后面跟着括号里的记号、单位时去掉那一截（2026-10-16 比对组组4、组1）：抄字时手画的记号照写在
    挨着的那一格后面（「2684（画了三角）」），手写清单写「=7块」，模型连记号、单位一起抄进了数字格，读不成数，
    那几片的高度、数量就空了（面积、金额、合计跟着全空）。
    只动那几格数字，去掉之后还得读得成一个数才换，否则照原样；回一份新的，模型交回的那一份不动。"""
    items = obj.get("items") if isinstance(obj, dict) else None
    if not isinstance(items, list):
        return obj
    cleaned = []
    for item in items:
        if not isinstance(item, dict):
            cleaned.append(item)
            continue
        row = dict(item)
        for key in _ITEM_NUMBER_KEYS:
            value = row.get(key)
            if isinstance(value, str) and _num(value) is None:
                cut = _UNIT_TAIL.sub("", _MARK_TAIL.sub("", value))
                if _num(cut) is not None:
                    row[key] = cut
        cleaned.append(row)
    return {**obj, "items": cleaned}


#: 模板读不出来时的兜底字段表（老写法，逐字保留）。**只在读不到空白原版时用**
_FALLBACK_FIELDS = (
    '  "customer": "需方（客户）公司全称",\n'
    '  "order_date": "订货日期，原样照抄",\n'
    '  "delivery_date": "交货日期本身，只要日期；后面括号里的说明不要抄",\n'
    '  "requirements": "加工要求整段原文，一行一条，换行分隔",\n'
    '  "customer_address": "需方地址", "customer_rep": "需方代表人",\n'
    '  "customer_tel": "需方电话", "customer_bank": "需方开户行",\n'
    '  "customer_bank_account": "需方账号",\n'
)

#: 表体与钱那几项：**它们不是模板上的空格**（表体是逐行摆进去的，合计与定金余款由模块算），
#: 所以不随模板走，固定问。拆成「逐片那一项」与「其余」两段：逐片明细由程序直接读的时候
#: （2026-09-28，`sheet_facts`），前一段换成 `_program_items_field`，后一段照旧。
_ITEMS_FIELD = (
    '  "items": [{"product_config": "玻璃配置（产品名称那一行写的）",\n'
    '             "glass_no": "编号", "height_mm": "高", "width_mm": "宽",\n'
    '             "qty": "数量", "area_m2": "面积", "unit_price": "单价", "amount": "金额"}],\n'
)
_BODY_REST = (
    '  "extras": [{"name": "附加计费项（粘附框 / 切边 / 调弧这类）", "qty": "数量",\n'
    '              "unit": "米 或 个", "unit_price": "单价", "amount": "金额"}],\n'
    '  "total_qty": "合计数量", "total_area": "合计面积", "total_amount": "合计金额",\n'
    '  "deposit": "预付定金", "balance": "应结算货款 / 应付余额",\n'
    '  "delivery_place": "交货地点 / 送货地点，送到哪儿（「送三水」「送货某某工厂」「山东省烟台市…」这类，照原件抄；'
    '几份文件说法不一致时以聊天记录、临时信息里最后说的为准；只写了自提、看不出送哪儿的填 null）",\n'
    '  "not_made": [{"glass_no": "原文写的编号，没写就空串", "width": "宽", "height": "高", "qty": "块数",\n'
    '                "said": "说这几片不做的那一句原话，一字不改照抄"}]'
    '（原件、聊天、说明里**明说这几片玻璃不做了 / 不要了 / 取消**的，每一种列一项，这几片不要写进 items；'
    '只是某一道工序不做（不均质、不打孔、不磨边）的不算；没有这样的话就写空数组）,\n'
    '  "texts": [{"title": "这段文字是什么", "body": "整段原文"}],\n'
    '  "note": "一句话说明这是什么单据"\n'
)
# 原先这里还有一个把两段拼起来的 `_BODY_FIELDS`：`_prompt` 一直是分两段拼的，它只剩一条用例在读，
# 2026-10-04 第五波合并删了（用例改成直接查两段）。


def _program_items_field(facts, *, ask_configs: bool = True, notes: bool = False) -> str:
    """逐片明细由程序直接从 Excel 读了的时候，问模型的那一项换成这个：
    items 留空，只要它把料单里出现的玻璃配置写成全称（规矩 common 三），程序再逐行换上。
    `notes`（2026-12-04 用户「临时信息更高权重」）：旁边有临时信息时 items 只写临时信息明确改了的那几行（改过之后的样子），
    程序照它改 Excel 读出的那几行（`_apply_notes_edits`，改的数要在临时信息里找得到）。
    `ask_configs=False`（2026-10-19，写法整理那一步 `wording_pass` 接管了配置的改写）：只说 items 留空、不问 configs。
    带 `CURVED_MARK` 的那一种是弯玻璃（半径列有数，用户拍板 4A），问的时候要说清记号的意思。"""
    from bll.formats.sheet_facts import CURVED_MARK

    head = (f'  "items": [] （留空：逐片明细共 {len(facts.rows)} 行，程序已经直接从 Excel 料单里'
            '读出来了，一行不删一行不改，你不用抄）,\n')
    if notes:
        head = (f'  "items": [] （逐片明细共 {len(facts.rows)} 行，程序已经直接从 Excel 料单里读出来了，你不用抄；'
                '**只把临时信息里明确改了的那几行**按改过之后的样子写进来（编号照写，改了的格子照临时信息写，'
                '没改的格子照料单写），临时信息没改明细就留空）,\n')
    if not ask_configs:
        return head
    shown = facts.configs[:40]
    listed = "、".join(f"「{c}」" for c in shown)
    more = f" 等 {len(facts.configs)} 种" if len(facts.configs) > len(shown) else ""
    curved = (f"；后面带着「{CURVED_MARK}」的那一种是弯玻璃（半径列有数），每一片写上「弯」、记号本身不写进去"
              if any(str(c).endswith(CURVED_MARK) for c in facts.configs) else "")
    return (
        head
        + '  "configs": [{"原文": "料单上的玻璃配置原文", "写成": "照下面格式规矩里写玻璃配置的那一条'
        '写成的全称；不用改就原样写"}] （料单上的玻璃配置原文就是这几种，逐种写一条：'
        f'{listed}{more}{curved}）,\n'
    )


#: 逐片明细由程序读了的时候替掉 `_MULTI_RULES` 的那一块（2026-09-28）：items 已经不用模型给，
#: 讲「items 该取哪一份」的那几条就不该再出现——留着只会让模型又去抄一遍明细。
_PROGRAM_RULES = (
    "这一次**逐片明细由程序直接从 Excel 料单读**，不用你抄。再加两条：",
    (
        "items 留空数组；configs 里把列出来的每一种玻璃配置都写一条，照格式规矩里写玻璃配置的那一条写成全称；"
        "厚度和别的数字、几层几片、超白还是白玻、钢化还是半钢化、弯、均质、镀膜、间隔条一样都不许改，"
        "不用改就原样写；",
        "几份文件时，抬头、日期、定金这类一格一个值的，取合同 / 订单那一份。",
    ),
)

#: 写法整理那一步接管了配置的改写时（2026-10-19，`wording_pass`）替掉 `_PROGRAM_RULES`：不再问 configs
_PROGRAM_RULES_NO_CONFIGS = (
    "这一次**逐片明细由程序直接从 Excel 料单读**，不用你抄（items 留空数组；玻璃配置的写法程序另外处理，你不用管）。"
    "再加一条：",
    (
        "几份文件时，抬头、日期、定金这类一格一个值的，取合同 / 订单那一份。",
    ),
)


def _fields_block(layout) -> tuple[str, list[str]]:
    """要问模型的那几格，**由空白原版说了算**。返回 (JSON 片段, 空格 key 列表)。

    2026-09-16 用户：「没有把 samples 里的合同.xls 喂给 ai，让它用提取到的信息去填这个模板。」
    在此之前问的是一份**写死在代码里**的字段清单，模板长什么样、上面有几个空、
    每个空的标签写的是什么，模型从头到尾没见过。实测的代价：订单模板上的
    `salesman`（业务经理）与 `preparer`（制单人）两个空**从来没被问过**，出来的单子那两格恒空。
    现在逐格扫模板里的 `{{key}}`，把 key 与它在表上的那句话一起交给模型。
    """
    from bll.formats.excel_layouts import _ASK_EXTRA, template_blanks  # noqa: PLC2701

    blanks = template_blanks(layout) if layout is not None else []
    if not blanks:
        return _FALLBACK_FIELDS, []
    lines = [f'  "{b.key}": "{b.ask}",\n' for b in blanks]
    # 模板上本来就有这一格的不再另问一遍（2026-11-01 大合同的「项目名称」是模板上的空）
    on_template = {b.key for b in blanks}
    lines += [f'  "{k}": "{ask}",\n' for k, ask in _ASK_EXTRA.items() if k not in on_template]
    return "".join(lines), [b.key for b in blanks]


#: 规则就近挂到字段上（2026-10-07，建议单第 3 条「规则下沉到字段描述」）：规则仍整条摆在「规则」那一段里
#: （一条不裁），这里只在 JSON 的每一项后面补一句「另照规则N」——模型写到这一格时就近看到要照哪几条，
#: 不用回头在几十条里找。**判据全是看得见的字**（铁律 1）：规则正文里用反引号写了这个键（`customer`），
#: 或者规则标题里写着这一格的中文名（表上那句话冒号前面那几个字）。没有规则对得上的项一个字不加，
#: 没有规则时提示词与以前逐字节相同。编号与规则段里的「规则N」同号（同一份 `rule_pages`、同一个顺序）。
_NAME_SPLIT = re.compile(r"[：:＿（(，,；;/、\s]")
_LINE_RE = re.compile(r'"([a-z_][a-z0-9_]*)": "([^"]*)"')


def _field_name(desc: str) -> str:
    """一项的问法 → 它的中文名（「表上写着「需方：＿＿」」→「需方」）。"""
    text = str(desc or "")
    got = re.search(r"表上写着「([^」]*)」", text)
    if got:
        text = got.group(1)
    return _NAME_SPLIT.split(text.strip(), maxsplit=1)[0].strip()


def field_rule_refs(rule_pages, names: dict) -> dict:
    """{字段键: [对得上的规则编号（从 1 起，与规则段里「规则N」同号）]}。"""
    out: dict = {}
    for n, page in enumerate(rule_pages or [], start=1):
        body = str(getattr(page, "body", "") or "")
        title = str(getattr(page, "title", "") or "")
        for key, name in names.items():
            if f"`{key}`" in body or (len(name) >= 2 and name in title):
                out.setdefault(key, []).append(n)
    return out


def _with_rule_refs(block: str, rule_pages) -> str:
    """JSON 片段里每一项的说明后面补「；另照规则N」。没有规则、或一条都对不上就原样返回。"""
    if not rule_pages:
        return block
    names: dict = {}
    for key, desc in _LINE_RE.findall(block):
        names.setdefault(key, _field_name(desc))
    refs = field_rule_refs(rule_pages, names)
    if not refs:
        return block

    def put(m: re.Match) -> str:
        nums = refs.get(m.group(1))
        if not nums:
            return m.group(0)
        said = "、".join(f"规则{n}" for n in nums)
        return f'"{m.group(1)}": "{m.group(2)}；另照{said}"'

    return _LINE_RE.sub(put, block)


#: 几份文件并在一起时补的那一段。**2026-09-18 真跑逼出来的**：把冠鲁那一单的
#: 「合同 + 带价料单」两份一起转成对账单，模型挑了**合同上那 8 档价表**当逐片明细
#: （一档一行、只有面积和单价，没有编号与高宽），于是公式写不了、合计给不出。
#: 不是模型不会，是我们没说该拿哪一份当明细。
#: 最后一句是钱上的要害：两份都列进去就是把同一批玻璃算两遍。
#: **序号不写死**（2026-09-23）：多份那组与图纸那组原先都从「7.」起编，两份图纸一起转时
#: 两块会同时进提示词，于是同一份提示词里真的有两条「7.」、两条「8.」、两条「9.」，
#: 讲的还都是 items 该怎么取——「第 7 条」这个最省 token 的引用手段就此失效。
#: 现在每块只写引子与条目本身，序号由 `_numbered` 在渲染时连号算。
_MULTI_RULES = (
    "这一次给了你**几份文件**，每份前面都有「第 N 份 / 共 M 份：文件名」。再加三条：",
    (
        "items 取**最细的那一份**——料单那种一片一行、带编号与高宽的才是逐片明细；",
        "合同上那种「一档一行、只有面积和单价」的价表**不要当成 items**，它是同一批货的汇总；",
        # 2026-09-28 改：原先写「同一片玻璃只列一次」，真跑三遍模型都把它用到了单份料单**内部**，
        # 删掉了料单里真写了两遍的 BL-503 / BL-504（合同的钱正是按两遍算的），合计因此印不出来。
        # 要说死的是「跨文件别重复列」，同一份料单里写了几行就是几行——重不重复由核对去查。
        "**同一批货不要从两份文件里各列一遍**：合同价表和料单说的是同一批货时，只列料单那一份；"
        "但**同一份料单里自己写了两行的（编号、尺寸都一样），照原样两行都列**，"
        "那是不是写重了由核对去查，不由你删。"
        "抬头、日期、定金这类一格一个值的，取合同 / 订单那一份。",
    ),
)


#: 原文来自 CAD 图纸时多给的几条（2026-09-22 用户「CAD 里面的信息很多是要写进合同的」）。
#: 图纸的正文是「模块整理的玻璃清单」+ 散着的标注文字，和一份单据长得完全不一样，
#: 不说清哪几行是逐片明细，模型会拿散文字去凑。
_DRAWING_RULES = (
    "这份原文来自 **CAD 图纸**（不是一份单据），再加三条：",
    (
        "逐片明细（items）优先从开头那段「模块从图上读出的玻璃清单」取：那几行是"
        "「玻璃编号 | 数量 | 宽 | 高 | 玻璃配置 | 加工图号 | 备注 | 在哪几张小图上 | 要注意的」，"
        "对应 glass_no / qty / width_mm / height_mm / product_config，加工图号与备注写进该行的备注；"
        "写着「-」的格子就是图上没有，填 null；",
        "「每张小图」里的技术要求、以及「图上的文字」里成段的说明（玻璃配置为…、加工要求、"
        "3C 标识、均质、磨边这类）进 texts，图签里的项目名称 / 图号填对应的格；",
        "需方只在图签里明确写着单位名称时才填（图签上的单位多半就是需方）；单价、金额、"
        "定金、提货方式一律 null——图纸上本来就没有这些，别从散文字里凑。",
    ),
)


#: 图纸先单独过了一层、这一层拿到的是「料单 + 图纸信息」时多给的几条（2026-09-23）。
#: 谁是明细、谁是补充要说死：图纸信息是模型整理的、料单是人开的，尺寸数量以料单为准。
_MIXED_RULES = (
    "原文末尾那段「图纸信息」是图纸**先单独按图纸规矩整理出来的**（模型认的，不是原件）。再加三条：",
    (
        "逐片明细、尺寸、数量、编号一律以料单 / 合同那几份为准；图纸信息里的逐片只用来"
        "对照，对不上的写进 texts 说明，**不要**拿图纸上的数顶掉料单上的数；",
        "图纸信息里的加工要求 / 技术要求、玻璃配置、项目名称，料单里没有的就补进 requirements / "
        "product_config / project_name，有的以料单为准；",
        "单价、金额、定金、提货方式仍然只取合同 / 订单那几份，图纸信息里不会有。",
    ),
)


#: 整理页「临时信息」和文件一起交进来时多给的两条（2026-10-05 用户拍板：临时信息与原件冲突时以临时信息为准）。
#: 摆在所有规则块的**最后**：上面「取合同 / 订单那一份」「以料单 / 合同为准」那几条讲的是文件之间谁说了算，
#: 这两条讲的是人手写的更正压过所有文件——放在后面并点名，免得模型照前面那几条把更正抹掉。
#: 只有临时信息旁边真有文件的字时才给（`content.notes_beside_files`）；不写临时信息时提示词一个字节不变。
#: 哪几格最后是按它填的，由程序回原文比出来说给人听（`_notes_said`），不问模型。
_NOTES_RULES = (
    "原文里标着「第 N 份 / 共 M 份：临时信息」的那一份**不是单据原件**，是用户自己在整理页上手写的"
    "更正或补充。再加两条：",
    (
        "临时信息和别的文件对不上时**以临时信息为准**：一格一个值的（交货时间、需方、电话这类）"
        "填临时信息里写的那个——上面说「取合同 / 订单那一份」「以料单 / 合同为准」的地方，"
        "临时信息另有写法时也一样；",
        "临时信息明确改了哪一行明细（点名了编号，或者说清了是哪一行），那一行就按它改；"
        "临时信息没提到的格子和行，照文件抄。",
    ),
)

#: 临时信息里另有「审单详情里人定的」那一段时多给的第三条（2026-12-12 用户：审单里发现冲突的值，人挑了对的那一个，
#: 整理转换要照人挑的，不能两份打架的文件一起交进去转错）。那一段由程序接在临时信息最后（`bll/inbox/handoff.DECIDED_HEAD`），
#: 一行一项「磨边：精磨四边（文件上另写着：粗磨四边）」。只在那一段在场时给（`content.notes_decided`），没有时提示词逐字节不变
_DECIDED_RULE = (
    "临时信息里「审单详情里人定的」那几行，是人看过几份文件的不同说法之后定下的：这一项照它写；"
    "文件里（含加工要求、技术要求那几句）写着括号里那种说法的地方一律按定下的改写，不照抄；"
    "定的是「否」「无」的，文件里关于这一项的那句不写进去，也不另写一句「无」。"
)
_NOTES_RULES_DECIDED = (
    _NOTES_RULES[0].replace("再加两条：", "再加三条："),
    _NOTES_RULES[1] + (_DECIDED_RULE,),
)


def _scope_rules(order_no: str):
    """几份委外单一起转、一份委外单出一份单据时，这一份只管哪一张（2026-10-16 用户拍板，`order_split`）。
    同一批里共用的扫描件常常把几张委外单都印着，不说清楚，这一份就会抄到另一张的交期、项目、送货地点。"""
    return (
        f"这一次几份委外单是分开出单据的，这一份**只开委外单号 {order_no} 那一张**：",
        (
            f"原文里写着别的委外单号的那几页、那几份（同一批的另一张委外单）是另一份单据的，"
            f"那里面的交货时间、项目、送货地点、加工要求、明细都不要用；只用委外单号 {order_no} 那一张上的。",
        ),
    )


#: 同上，逐片明细由程序直接从 Excel 读的那一种（`_PROGRAM_RULES` 在场时）：items 不归模型，
#: 第二条换成「明细的改动不用写进 items」——程序在结果里点名临时信息提到了哪几片（`_program_ignores_notes`）。
_NOTES_RULES_PROGRAM = (
    _NOTES_RULES[0],
    (
        _NOTES_RULES[1][0],
        "逐片明细这一次由程序直接从 Excel 读、不用你抄；临时信息明确改了哪几行明细（点名了编号），"
        "只把那几行按改过之后的样子写进 items，程序照它改；临时信息没提到的格子照文件抄。",
    ),
)
#: 同上，临时信息里另有「审单详情里人定的」那一段时（2026-12-12，`_DECIDED_RULE`）
_NOTES_RULES_PROGRAM_DECIDED = (
    _NOTES_RULES_PROGRAM[0].replace("再加两条：", "再加三条："),
    _NOTES_RULES_PROGRAM[1] + (_DECIDED_RULE,),
)


def notes_rules(*, by_program: bool = False, decided: bool = False):
    """临时信息那几条规矩挑哪一块（填表那一步、复查看的先后同一份，`conversion_context.precedence_lines`）。"""
    if by_program:
        return _NOTES_RULES_PROGRAM_DECIDED if decided else _NOTES_RULES_PROGRAM
    return _NOTES_RULES_DECIDED if decided else _NOTES_RULES


#: 每次都发的那六条（程序里的护栏，不进规则库——2026-09-30 用户拍板「护栏留在程序里」）。
#: **第 1 条与第 5 条是规则库里的规则不许推翻的**（见 `_RULES_PREAMBLE`）。
#: **改单那一种是第 1、5 条自己带着的例外**（2026-10-16 比对组第二轮，用户拍板「放开护栏」）：组4 聊天里客户说「画三角是15厘，
#: 其余是10厘」「再给改一下单子」，底单是改之前开出去的订货明细；规则里写了按记号重新分组、旧定金不抄，强模型五遍都照底单抄——
#: 前言说规则只许改写法、第 5 条说定金只照抄原文，规则推不翻它们。例外写进护栏本身，体检拿规则对着查的也是这两句（`guardrails`）。
#: 数照旧要在原文里找得到（落地前那道闸一道没松），金额与合计由程序按明细重算。
_BASE_RULES = (
    "每一格都逐字照抄原文，不换算、不补全、不润色；**同一批原文里后来写明了改动的**（聊天记录、临时信息里明确说了"
    "这一单改过、哪几片改成什么、手写记号代表什么），受改动影响的那几格（产品名称、单价这类）照改后的说法填，"
    "改动没说到的照旧逐字照抄；",
    "**原文里没有提供信息的一律填 null**，绝不编、绝不算、也不要写「无」「未提供」这类占位话；",
    "表上印好的固定文字（供方的名称地址电话、条款、括号里的说明）**不要抄进来**，"
    "它们本来就在表上；",
    "items 里**每一行都要带 product_config**（「产品名称：」那一行管到下一个同类行为止，"
    "这中间的每一片都属于它）；",
    "合计、定金、余款、每一行的面积与金额**照抄原文，一个都不要自己算**——"
    "加法与面积由程序做，你算出来的数程序会当场查出来并把那一格清空；"
    "原文里写明改了单的（见第 1 条），改之前开出去的那份底单上的定金、余款、合计，和受改动影响的那几片的金额，"
    "都是旧的，填 null（程序按明细重算）；",
    "texts 放剩下那些成段的文字（付款方式、备注条款、账户信息…），别丢。",
)

#: 接 md 规矩之前那段话。**冲突时谁说了算，要逐条说死**（2026-09-23）：
#: 原先只写「和上面第 1 条冲突时以下面为准」，于是厂里的人在规则窗里写下
#: 「当提到了面积单价的信息的时候，如果信息充分，先计算好价格再填表」之后，
#: 它与第 5 条（合计不要自己算）正面打架而提示词没裁决——模型照哪条做都算守规矩。
#: 现在：第 5 条那一族（钱与面积）md 推不翻，并说明为什么（程序会算、会查、会清）。
_RULES_PREAMBLE = (
    "\n【这种单据在格式上的细节】\n"
    "下面这几条讲的是**写法**。它们和上面第 1 条「逐字照抄」冲突的时候以下面为准，"
    "但**只在下面点名的那几格上改写法**，别的一律仍然逐字照抄；"
    "下面提到过的东西，原文里没有提供信息的照样填 null；下面写明了「原文没写就按某某」的，"
    "原文没写也算提供了信息，照它填。\n"
    "**例外：第 5 条（钱与面积不要自己算）下面这些规矩推不翻。**"
    "无论下面怎么说，合计、定金、余款、每一行的面积与金额都只照抄原文（第 5 条里写着的改了单那一种填 null）——"
    "程序会拿明细自己算一遍并逐格回原文核对，你算出来的数会被清空，于是那一格反而空着。\n"
)


#: **原文之后重述的那几条**（2026-09-23）。实测一次真单据（冠鲁合同 + 带价料单）整份输入
#: 20073 字，指令全在前 5617 字，之后 14456 字全是原文——模型开始生成之前读到的最后一行
#: 是「审核　日期　批准　日期」。这里在原文后面把**最硬的那几条**再说一遍。
#:
#: **只放 md 规矩推不翻的那几条**：原文没有的填 null（第 2 条）、表上印好的不抄（第 3 条）、
#: 钱与面积不要自己算（第 5 条，`_RULES_PREAMBLE` 里已声明 md 推不翻）。
#: **有意不放第 1 条「逐字照抄」**——那一条正是厂里的人在规则窗里写的写法规矩要覆盖的
#: （配置写全称、日期归一都是改写法），按近因摆在最后会把他维护的东西压掉而一句话不说。
#: 下标取自 `_BASE_RULES`，与前面同源——两处各写一份的下场是改了一处另一处还旧着。
_TAIL_RULES = (1, 2, 4)

#: 规则库里的规则**推不翻**的那几条护栏（2026-10-09 规则中心体检用，`bll/rules/audit.py`）：原文没有的留空
#: （第 2 条；前言里那句「下面提到过的东西，原文里没有提供信息的照样填 null」把它压在规则之上）、钱与面积不要自己算（第 5 条）。
#: 2026-10-15 用户把第 2 条的「原文里没有的」改成「原文里没有提供信息的」：「有些项原文没写也等于提供了信息，就是『默认』的意思」
#: ——厂里的规则写明「原文没写就按某某」时，没写就是信息（前言那一句说的就是这个），不算「与护栏相反」。
#: 前言、原文之后的复述（`_TAIL_HEAD`）、复查改错那一句（`rule_review._FIX_HEAD`）同一天跟着改了同样的说法。
#: 下标取自 `_BASE_RULES`，与提示词同源——体检拿规则对着查的，就是模型真收到的那两句。
_UNOVERRIDABLE = (1, 4)


#: 体检看到的第一条护栏：第 2 条「原文里没有提供信息的一律填 null」**并上**前言里那句例外（`_RULES_PREAMBLE` 的
#: 「下面写明了『原文没写就按某某』的，原文没写也算提供了信息，照它填」）——模型转单据时拿到的就是挨着的这两句。
#: 2026-10-16 真千问跑「总结规则」：体检只拿到前一句，用户点名的「质量要求一律写『成品质量符合国标。』」被判与护栏相反、
#: 交不上去；把例外接成括号里一句挂在后面也不管用（qwen3.8-max 揪着「绝不编」两遍照判），所以例外写进主句。
#: **改第 2 条或前言那一句就得一起改这里**（同一个意思两处写，`test_rules_audit` 盯着关键的几个词）
_NULL_GUARD = ("原文里没有提供信息、规则里也没写好固定写法的，一律填 null，绝不编、绝不算、也不要写「无」「未提供」这类占位话"
               "（规则写好的固定写法照规则填，比如「质量要求一律写『成品质量符合国标。』」「原文没写磨边就写『精磨四边』」；"
               "规则要 AI 自己算、自己推、自己编的值，不算写好的固定写法）")


def guardrails() -> list[str]:
    """转格式这条路上规则推不翻的护栏（去掉格式记号与句末标点），体检拿规则对着它们查「与护栏相反」。
    第一条是第 2 条并上前言里那句例外（`_NULL_GUARD`），同模型真收到的意思一样；第二条照原文。"""
    out = [_BASE_RULES[i].replace("**", "").rstrip("；;。") for i in _UNOVERRIDABLE]
    out[0] = _NULL_GUARD
    return out

#: 这一段与前面同源渲染。`prompt.restate_after_text` 关掉 = 回到只在前面说一遍。
_TAIL_HEAD = "\n【再说一遍，上面那份原文里没有提供信息的东西一个都不许填】\n"


#: 规则库里标了「必守」的规则，原文之后只复述**标题**（正文前面已经给过；2026-09-30 用户「避免 ai 规则
#: 没读全」——必守的那几条摆在最近处，模型动笔前最后看到的是它们的名字）
_TAIL_MUST_HEAD = "上面「这种单据在格式上的细节」里标了（必守）的几条，动笔前再对一遍："

#: 有临时信息时原文之后多复述的一句（2026-10-06）：那条规矩原先只在所有规则块最后说一次，
#: 隔着几万字原文；长件里模型动笔前最后看到的是原件落款，人写的更正就被前面那几条「照抄原件」压过去了
_TAIL_NOTES = "标着「临时信息」的那一段是用户手写的更正：它和文件对不上时，以临时信息为准。"
#: 临时信息里另有「审单详情里人定的」那一段时接着复述的一句（2026-12-12，`_DECIDED_RULE`）；没有那一段时一个字不加
_TAIL_DECIDED = "临时信息里「审单详情里人定的」那几项照定下的写，文件里括号里那种说法不照抄。"


#: 抄字时记下的手写记号（`ai_convert.HANDWRITTEN_MARKS` 让视觉模型写成「（画了三角）」这样）
_MARK_SEEN = re.compile(r"（(画了|圈了|打了叉|划掉|这一行被划掉)")


def marks_tail(text: str) -> str:
    """原文里抄到了手写记号时，原文之后再交代一句怎么用它（2026-10-16 比对组组4）：聊天里说「画三角是15厘，其余是10厘」，
    订货明细上那几行抄成了「2684（画了三角）」，规则里也写了按记号重新分组，强模型四遍都照底单上印的分组抄——规则在两万多字的
    提示词中间，模型动笔前读到的最后一段是原件。没有记号时一个字不加（提示词逐字节不变）。"""
    if not _MARK_SEEN.search(str(text or "")):
        return ""
    return ("\n（原文里抄到了手写记号，写成「（画了…）」这样跟在那一格后面。聊天记录、临时信息里说明了记号意思的"
            "（画了这种记号的是哪种玻璃、其余是哪种），**先按记号定每一行是哪一种**，产品名称、单价跟着改——"
            "底单上印的产品名称分组是改之前的；记号本身不写进单据，数字格里只填数字。）")


def restate_tail(cfg: dict | None = None, *, must_titles=(), notes: bool = False, decided: bool = False) -> str:
    """原文之后重述的那一小段。关掉或取不到就返回空串。`must_titles`：这一次挑中的必守规则的标题。
    `notes`：原文里有临时信息、旁边还有文件的字（`content.notes_beside_files`）；缺省 False 时逐字节不变。
    `decided`：临时信息里另有「审单详情里人定的」那一段（2026-12-12，`content.notes_decided`）；缺省 False 时逐字节不变。"""
    section = ((cfg if cfg is not None else _cfg()) or {}).get("prompt")
    if isinstance(section, dict) and section.get("restate_after_text") is not None:
        if not section.get("restate_after_text"):
            return ""
    lines = [f"{i + 1}. {_BASE_RULES[i]}" for i in _TAIL_RULES]
    must = [str(t).strip() for t in must_titles if str(t).strip()]
    if must:
        lines.append(_TAIL_MUST_HEAD + "、".join(f"【{t}】" for t in must) + "。")
    if notes:
        lines.append(_TAIL_NOTES)
        if decided:
            lines.append(_TAIL_DECIDED)
    return (_TAIL_HEAD + "\n".join(lines)
            + "\n" + _ONLY_JSON + "\n")


_SOURCE_OPEN = "【原文开始】"
_SOURCE_CLOSE = "【原文结束】"
_ONLY_JSON = "只输出那一个 JSON 对象，不要写别的话。"


def source_first(cfg: dict | None = None) -> bool:
    """填表的提示词要不要把**原文摆在指令前面**（`config/formats.yaml` 的 `prompt.source_first`，2026-10-24）。

    老排法是「空白原版 + JSON 骨架 + 护栏 + 规则 + 知识 + 原文」，原文之后只重述三条（`restate_tail`）：
    一份真单据指令全在前 28%，模型动笔前读到的最后一行是原件的落款。开了就是「开头那一句 + 原文 + 空白原版 +
    JSON 骨架 + 护栏 + 规则 + 知识」——指令整段都在原文之后、离动笔最近，`restate_tail` 那一段不再接
    （它要补的正是这个位置）。扫描件整份直发那一支本来就是内容在前，不受这一格管。
    **缺省关**（A/B 量过之前照老排法）；老配置没有这一格 = 关。传进来的 `cfg` 不是 formats.yaml（没有 `prompt` 段）
    就现读 formats.yaml——`fill_doc_form` 手上的 `cfg` 是模型配置，同 `twice.settings` 的口径。"""
    source = cfg if (isinstance(cfg, dict) and "prompt" in cfg) else _cfg()
    section = (source or {}).get("prompt")
    return bool(isinstance(section, dict) and section.get("source_first"))


def compose_fill_prompt(head: str, text: str, *, cfg: dict | None = None,
                        must_titles=(), notes: bool = False, decided: bool = False) -> str:
    """把 `_prompt` 给的指令段（末尾是「【原文开始】」）和原文拼成填表那一次的提示词。
    老排法（缺省）：指令 + 原文 + 「【原文结束】」 + 重述那几条 + 记号那一句，**与以前逐字节相同**；
    `source_first` 开着：开头那一句 + 原文 + 指令（去掉末尾的「【原文开始】」）+ 记号那一句 + 只输出 JSON。"""
    if not source_first(cfg):
        return (head + text + "\n" + _SOURCE_CLOSE
                + restate_tail(cfg, must_titles=must_titles, notes=notes, decided=decided) + marks_tail(text))
    intro, _, rest = head.partition("\n")
    rest = rest.rstrip()
    if rest.endswith(_SOURCE_OPEN):
        rest = rest[: -len(_SOURCE_OPEN)].rstrip()
    return (intro + "\n\n" + _SOURCE_OPEN + "\n" + text + "\n" + _SOURCE_CLOSE + "\n\n"
            + rest + "\n" + marks_tail(text) + "\n" + _ONLY_JSON + "\n")


def _numbered(*blocks) -> str:
    """把「引子 + 条目」的几块拼成**连号**的规则段。

    2026-09-23 立：序号写死在字符串里的下场是同一份提示词里出现两个「7.」
    （多份那组与图纸那组都从 7 起编，两份图纸一起转时同时在场）。
    序号在这里统一算，加一块规则不用再去数上一块编到几。
    """
    lines: list[str] = []
    n = 0
    for intro, rules in blocks:
        if intro:
            lines.append(intro)
        for rule in rules:
            n += 1
            lines.append(f"{n}. {rule}")
    return "\n".join(lines) + "\n"


def _from_drawing(content: Content) -> bool:
    """这份内容是不是从 CAD 图纸读出来的。判据只此一份：`ai_convert.from_drawing`。"""
    from bll.formats.ai_convert import from_drawing

    return from_drawing(content)


def _file_count(content: Content) -> int:
    """这份内容是几份文件并出来的。

    `read_contents` 并多份时把 kind 记成 `multi`，并在正文里给每份加一行
    「第 N 份 / 共 M 份：文件名」——份数就从那行里数，不另存一个字段
    （另存一个字段就会有「两处说法不一致」的那一天）。
    """
    if content.kind != "multi":
        return 1
    import re

    got = re.search(r"共 (\d+) 份", content.text or "")
    return int(got.group(1)) if got else 2


def _prompt(kind_zh: str, layout=None, *, files: int = 1, rules: str = "",
            drawing: bool = False, mixed: bool = False,
            knowledge: str = "", program=None, notes: bool = False,
            rule_pages=(), scope: str = "", ask_configs: bool = True,
            decided: bool = False) -> tuple[str, list[str]]:
    """问法。返回 (提示词, 这份模板上的空格 key)。

    `files`：这一次并了几份文件（>1 时多给三条「怎么合」的规矩，见 `_MULTI_RULES`）。
    `rules`：规则库里挑中的这种单据的写法规则（`assemble(...).rules_text`，一条不裁），接在程序护栏后面。
    `drawing`：原文来自 CAD 图纸（多给 `_DRAWING_RULES` 那三条）。
    `mixed`：图纸先单独过了一层，这一层拿到的是「料单 + 图纸信息」（多给 `_MIXED_RULES`）。
    `knowledge`：公司知识层按键挑出来的那几页（`bll/knowledge/assemble.py`，2026-09-26），
    接在规矩之后、原文之前；空串 = 这一次没有相关的页，提示词与以前逐字相同。
    `program`：程序直接从 Excel 料单读出的逐片明细（`sheet_facts.SheetFacts`，2026-09-28）。
    给了且有行时，items 那一项换成「留空 + 把玻璃配置写成全称」，讲 items 怎么取的
    `_MULTI_RULES` 换成 `_PROGRAM_RULES`；不给（或没有行）时提示词与以前逐字相同。
    `notes`：原文里有整理页的「临时信息」、旁边还有文件的字（2026-10-05，`content.notes_beside_files`）。
    为真时在所有规则块最后多给 `_NOTES_RULES` 那两条（临时信息与文件冲突时以临时信息为准）；
    缺省 False，提示词与以前逐字相同。
    `rule_pages`：`rules` 那一段里的规则页（同序）。给了就在 JSON 每一项后面补「另照规则N」
    （`_with_rule_refs`，2026-10-07）；不给时提示词与以前逐字相同。
    `scope`：几份委外单分开出单据时这一份的委外单号（2026-10-16，`_scope_rules`）；空 = 提示词与以前逐字相同。
    `ask_configs`（2026-10-19）：逐片由程序读时要不要让这一次把玻璃配置写成全称；写法整理那一步接管时传 False
    （`_program_items_field` 不问 configs、规则块换 `_PROGRAM_RULES_NO_CONFIGS`）。缺省 True，提示词与以前逐字相同。
    `decided`（2026-12-12）：临时信息里另有「审单详情里人定的」那一段（`content.notes_decided`）；`notes` 也为真时
    临时信息那几条多一条 `_DECIDED_RULE`。缺省 False，提示词与以前逐字相同。
    """
    from bll.formats.excel_layouts import template_picture

    by_program = program is not None and program.has_rows
    fields, keys = _fields_block(layout)
    picture = template_picture(layout) if layout is not None else ""
    where = f"{files} 份单据" if files > 1 else "一份单据"
    head = f"下面是从{where}里读出来的全部内容。请把它填成厂里那份《{kind_zh}》。\n"
    if picture:
        # **把空白原版本身摆给模型看**：光给一串字段名，模型不知道这张表长什么样、
        # 自己抄回来的东西该是什么粒度。「＿＿」就是要它填的空。
        head += (f"\n【这份《{kind_zh}》的空白原版长这样，「＿＿」是要填的空】\n"
                 f"{picture}\n【原版到此为止】\n\n")
    if by_program:
        items_field = _program_items_field(program, ask_configs=ask_configs, notes=notes)
        rule_blocks = [_PROGRAM_RULES if ask_configs else _PROGRAM_RULES_NO_CONFIGS]
    else:
        items_field, rule_blocks = _ITEMS_FIELD, ([_MULTI_RULES] if files > 1 else [])
    return (
        head
        + "只输出一个 JSON 对象（每一项后面那句话是它在表上的位置与填法）：\n{\n"
        + _with_rule_refs(fields + items_field + _BODY_REST, rule_pages)
        + "}\n"
        "规则：\n"
        + _numbered(("", _BASE_RULES),
                    *rule_blocks,
                    *([_DRAWING_RULES] if drawing else []),
                    *([_MIXED_RULES] if mixed else []),
                    *([_scope_rules(scope)] if scope else []),
                    *([notes_rules(by_program=by_program, decided=decided)] if notes else []))
        + ((_RULES_PREAMBLE + f"{rules}\n") if rules.strip() else "")
        + (("\n" + knowledge.strip() + "\n") if knowledge.strip() else "")
        + "\n【原文开始】\n"
    ), keys


def _notes_view(content: Content) -> tuple[bool, bool, frozenset, str]:
    """临时信息那一段怎么用（填表一开头算一次）：(旁边有没有文件的字, 有没有「审单详情里人定的」那一段, 定成「否」的项的键, 交给程序扫词的原文)。

    - 旁边有文件的字（2026-10-05，`content.notes_beside_files`）：提示词说清冲突时以临时信息为准，填完再数哪几格按它填的；
    - 人定的那一段（2026-12-12，`bll/inbox/handoff`，只在旁边有文件的字时才认）：照人定的写、多一条规矩；没有时逐字节不变；
    - 程序那几步也认那一段（2026-12-12 复核）：定成「否」的粘附框、飞边、装U槽，程序不再照文件补编号上的记号、副框计费、中空那一行的半句
      （`_build` 的 `decided_no`）；交给程序扫词的那一份原文去掉人定的那几行里括号中被否掉的说法（`handoff.strip_overridden`）。"""
    from bll.formats.content import notes_beside_files, notes_decided, split_notes

    beside = notes_beside_files(content)
    decided = beside and notes_decided(content)
    if not decided:
        return beside, False, frozenset(), content.text
    from bll.inbox import handoff as _handoff

    no = frozenset(k for k, d in _handoff.parse_decided(split_notes(content)[1]).items() if d.no)
    return beside, True, no, _handoff.strip_overridden(content.text)


def fill_doc_form(content: Content, layout_key: str, *, cfg: dict | None = None,
                  progress: Callable[[int], None] | None = None,
                  should_stop=None, reviewed=None, scope: str = "",
                  order_no: str = "") -> FormResult:
    """让 qwen 把一份文件的内容填成单据表单。返回可直接渲染的 data / values。

    `progress` 只报收到了多少字（2026-10-15 起复查那几步不报进度，`say` 删了）。
    `reviewed`（2026-10-06）：人在逐格核对窗里核过的料单表（`ScanTable`）。给了且勾上了行，逐片明细就用它
    （同 Excel 料单由程序直接读那一支），不再让模型重读同一张图。
    `scope`：几份委外单分开出单据时这一份的委外单号（2026-10-16，见 `bll/formats/order_split.py`）。
    `order_no`（2026-10-23 只用订单号）：这份单据是给哪一单开的，那一单的订单号——印进模板上「合同号」那一格
    （`{{contract_no}}`），程序填、不问模型；不知道是哪一单（或那一单还没有订单号）就空着。"""
    out = FormResult()
    if not content.ok:
        out.note = content.note
        return out
    # **跑两遍比一比**（2026-10-23 用户拍板「现在做」，`bll/formats/twice.py` 文件头）：同一份原件读两遍、填两遍，
    # 两遍不一样的那几格清空、交给缺漏确认窗问人。试转不跑
    from bll.formats import twice

    twice_on = twice.enabled_for(layout_key, cfg)
    content_b = None              # 另一遍自己抄的那一份（图片、扫描件）；电子文字两遍读到的本来就一样
    # 判据 `needs_transcribe`（2026-10-05）：图，或者「一份整页扫描的 PDF + 临时信息」里挂着的那份 PDF
    # ——正文已经有临时信息那一段，不先抄，下面「有字就只发字」那一支会把 PDF 静默丢掉
    if needs_transcribe(content):
        # **自己先抄一道，别让人去手动点「提取文字」**（2026-09-18 用户：「图片直接转化为
        # excel，中间没有自动提取文字」）。原先这里直接回一句「先用『提取文字』…」，
        # 于是一张料单照片想套厂里的版式，人得自己跑两趟——而那两趟我们完全做得了。
        # **判据是「有没有图」不是「有没有文字」**（2026-09-20 修）：几份并在一起时，
        # 一份文字版 PDF + 一张照片这种组合里，正文是 PDF 的、照片的内容一个字都没进来，
        # 而下面只看 `content.text` ——照片就此静默消失。
        # 「先抄了一道」那句不进 flags（2026-10-15：不说 AI 怎么干的活）
        if twice_on:
            # 两遍各自看图抄一遍（并着跑）：真跑量出来，两次转换之间不一样的格子（宽高写反、OCR 认错一个字）
            # 多半出在抄字这一步，两遍共用一份抄出来的字就比不出来（2026-10-23 比对组十组）
            content, content_b = _transcribe_both(content, cfg=cfg, progress=progress, should_stop=should_stop)
        else:
            content, _said = transcribe_first(content, cfg=cfg, should_stop=should_stop,
                                              progress=(lambda n: progress(n))
                                              if progress is not None else None)
    if not content.text.strip() and content.raw_pdf is None:
        # 2026-09-28 铁律 12：只说结果，「换一张更清楚的照片，或者先用「提取文字」…」删了
        out.note = "这份文件里没读出文字。"
        return out

    from bll.formats.drawing_brief import prepare_mixed
    from bll.formats.excel_layouts import load_layout, template_has

    # **能直接读的 Excel 料单，逐片明细由程序读、不经模型**（2026-09-28 用户「都修，怎么稳妥怎么来」）。
    # 真跑量出来的：冠鲁那份料单里 BL-503 / BL-504 各写两遍，模型三遍都删掉一遍，合计因此印不出。
    # 合同原件（按价档签的 Excel）里的钱也一并由程序读，加得平才用（`sheet_facts` 文件头）。
    # 读不了的（PDF、扫描件、图片、Word）照旧交给模型；PDF 表体只读个行数给下面那道提醒当参照。
    # 排在图纸那一层之前（2026-10-14）：读的是这一批文件本身（`parts` 里的路径），图纸那一层不改它们；
    # 程序已经读出逐片时图纸那一层不必再让模型把清单逐行抄一遍（真跑 73 行抄了 95 秒，第二层又用不上）
    from bll.formats import sheet_facts

    facts = sheet_facts.from_scan_table(reviewed) if reviewed is not None else sheet_facts.SheetFacts()
    if not facts.has_rows:
        # 客户 Excel 的表头交给模型认、程序照它读（`column_map`，2026-12-15；同一种表头记下来只问一次）
        facts = sheet_facts.collect(content)

    # **图纸和别的文件一起转时，图纸先单独过一层图纸规矩**（2026-09-23 用户拍板）：
    # 第二层拿到的是「料单 + 一小段图纸信息」，不再是「料单 + 几百条散着的标注」。
    content, brief, said_mixed = prepare_mixed(content, cfg=cfg, progress=progress,
                                               should_stop=should_stop, with_items=not facts.has_rows)
    out.flags.extend(said_mixed)
    # 抄出来的字、图纸清单与图纸信息接进来之后再按上限控一次（2026-10-06）：后面复查与逐格核对
    # 看的都是这一份，不再各截各的
    from bll.formats.content import recap

    content = recap(content)
    mixed = brief is not None and brief.ok
    if content_b is not None:
        # 图纸那一层只按第一遍抄的字整理过：混着图纸时另一遍照第一遍的原文填（只比填表那一步）
        content_b = None if (mixed or not content_b.text.strip()) else recap(content_b)
    from_drawing = _from_drawing(content) and not mixed
    # 整理页的临时信息旁边有文件的字（2026-10-05）：提示词说清冲突时以它为准，填完再数哪几格按它填的；
    # 临时信息里另有「审单详情里人定的」那一段（2026-12-12）：照人定的写，多一条规矩，程序那几步也认（`_notes_view`）
    beside_notes, decided_notes, decided_no, program_text = _notes_view(content)

    row_reference = None if facts.has_rows else sheet_facts.pdf_row_reference(content)

    layout = load_layout(layout_key)
    needs_pickup = layout.ok and template_has(layout, "pickup_ship")
    # 规则与公司知识（2026-09-30 规则并进规则库）：按版式 / 是否图纸 / 原文里出现的客户词挑，
    # 规则一条不裁、接在程序护栏之后；知识页按预算裁、接在规则之后。原文来自 CAD 图纸时图纸那一族
    # 规则也带（2026-09-23「只要是 CAD 格式的都要走图纸规则」）。
    # **只读本机快照、不连库**（转一份文书不走 RDS 往返，09-20 口径）；裁掉的页在 flags 里点名。
    from bll.knowledge.assemble import Context as _KnowledgeContext, assemble as _assemble_knowledge

    # 这一次转换里跨步骤必须一致的那几样（2026-10-06，`conversion_context` 文件头）：
    # 按客户挑规则用它的 probe（临时信息与每份文件的开头都看得到），复查用它给的先后与护着的格
    from bll.formats.conversion_context import ConversionContext

    ctx = ConversionContext(content, layout_key, beside_notes=beside_notes, drawing=from_drawing,
                            mixed=mixed, by_program=facts.has_rows, decided=decided_notes)
    out.context = ctx
    knowledge = _assemble_knowledge(_KnowledgeContext(feature="format", layout=layout_key,
                                                      drawing=from_drawing, text_probe=ctx.probe()))
    # 程序规则「合同上的格子没写时」：缺漏确认窗里预填的本厂写法（2026-11-01 大合同）
    from bll.rules.program import field_defaults as _field_defaults

    out.field_defaults = _field_defaults(knowledge.program_rules)
    kind_zh = _doc_zh(layout_key)
    # **规则拆成两组**（2026-10-19 比对组组5，用户拍板 14A，见 `wording_pass` 文件头）：填表这一次只带「填什么」的规则，
    # 「怎么写」的（标题带「配置」「加工要求」）挪到后面那一步小上下文整理——同一份一万字的提示词里写法规则每次只守一半，
    # 复查改法又一律被拒收。这一步关着（或一条写法规则都没有）时提示词与以前逐字节相同
    from bll.formats import wording_pass

    pass_on = wording_pass.enabled_for(layout_key, cfg)
    fill_pages, config_pages, req_pages = (wording_pass.split_rules(knowledge.rule_pages) if pass_on
                                           else (list(knowledge.rule_pages), [], []))
    split = pass_on and bool(config_pages or req_pages)
    if split:
        from bll.knowledge.assemble import render_rules

        rules_text, rule_pages = render_rules(fill_pages), fill_pages
        fill_titles = {p.title for p in fill_pages}
        must_titles = [t for t in knowledge.must_titles if t in fill_titles]
    else:
        rules_text, rule_pages, must_titles = knowledge.rules_text, knowledge.rule_pages, knowledge.must_titles
    # 一条规则都没挑到要如实说：出来的单据和厂里开的那份差在哪，人是看不出来的
    why_no_rules = "" if knowledge.rules else (
        f"规则库里没有适用于《{kind_zh}》的规则，这一次只按程序里的通用规矩转"
        "——版式细节可能和厂里开出去的那份不一样。")
    # 「我的记忆」里这个人对这种单据的写法意见（2026-10-06，第 3 段）：接在公司知识后面，标明
    # 「临时信息 > 原件 > 记忆、记忆只管怎么写」。没有就一个字不加（提示词与以前逐字节相同）
    ctx.memory = _memory_for(layout_key, ctx.probe())
    memory_text = ctx.memory_text()
    head, blank_keys = _prompt(kind_zh, layout if layout.ok else None,
                               files=_file_count(content), rules=rules_text,
                               drawing=from_drawing, mixed=mixed,
                               knowledge=(knowledge.knowledge_text + "\n\n" + memory_text).strip()
                               if memory_text else knowledge.knowledge_text,
                               program=facts, notes=beside_notes,
                               rule_pages=rule_pages, scope=scope,
                               ask_configs=not (split and bool(config_pages)),
                               decided=decided_notes)
    out.rule_titles = [p.title for p in knowledge.rule_pages]
    if content.text.strip():
        # **原文之后再说一遍最硬的那几条**（2026-09-23）：指令全在前面、原文一万多字在后面，
        # 模型动笔前读到的最后一行是原件的落款行。扫描件直发那一支不接（见下面那支的说明）。
        # 规则库里标了必守的那几条，这里再点一次名（2026-09-30）。
        # 排法由 `compose_fill_prompt` 定（2026-10-24 `prompt.source_first`）：缺省与以前逐字节相同
        asked = compose_fill_prompt(head, content.text, cfg=cfg, must_titles=must_titles, notes=beside_notes,
                                    decided=decided_notes)
        asked_b = None
        if twice_on and content_b is not None:
            asked_b = compose_fill_prompt(head, content_b.text, cfg=cfg, must_titles=must_titles, notes=beside_notes,
                                          decided=decided_notes)
        obj, err, second, second_model = _ask_both(asked, twice_on, cfg=cfg, progress=progress,
                                                   should_stop=should_stop, prompt_b=asked_b)
        fill_messages = _messages(asked, None)
    else:
        # 扫描件：**整份 PDF 交给模型自己 OCR 再填**（2026-09-16 实测比渲染成图 + 视觉准：
        # 同一份扫描合同，直发读对了合同号，渲染那条把年份抄错了一年）。
        # **这一支不接 `restate_tail`**：`attach_pdf` 把 file 段插在这条消息的最前面，
        # 所以这条路上指令本来就在内容之后，近因已经在指令这一边，再重述一遍是白花 token。
        head = head.replace("下面是从一份单据里读出来的全部内容。", "这是一份单据的扫描件。")
        head = head.replace("\n【原文开始】\n", "")
        obj, err, second, second_model = _ask_both(head, twice_on, cfg=cfg, progress=progress,
                                                   pdf=content.raw_pdf, should_stop=should_stop)
        fill_messages = _messages(head, content.raw_pdf)
    if err and second is not None and not second[1] and not (should_stop is not None and should_stop()):
        # 第一遍没成、另一遍成了：照另一遍往下走（没得比）
        (obj, err), second = second, None
    if err and not content.text.strip() and content.raw_pdf is not None:
        # 整份直发给千问填表没成（2026-11-08）：交给文档解析服务抄成字，照有字那一支从头再填一遍；它也没读成就照旧交千问那边的原因
        from bll.formats.ai_convert import rescue_raw_pdf

        rescued = rescue_raw_pdf(content, err, should_stop=should_stop)
        if rescued is not None:
            return fill_doc_form(rescued, layout_key, cfg=cfg, progress=progress, should_stop=should_stop,
                                 reviewed=reviewed, scope=scope, order_no=order_no)
    if err:
        out.note = err
        return out
    # **原件表上有、交回的逐片里一行都没有的编号，照原件补回**（2026-11-03，`row_guard` 文件头）：井字峪S8 那一单 B02 是红字、
    # 抄字抄成了「划掉」，两个模型三次都把它整行丢了。两遍各自补（另一遍对着它自己抄的字），排在摆正宽高与比两遍之前，行号对得上。
    # 几份委外单分开出单据（`scope`）时不补：共用的截图里有别的委外单的行
    # **客户说不做的那几块，程序认出是哪几块、两遍都拿掉，补行时也不补回**（2026-11-24 比对组3，`cancelled_pieces` 文件头）：
    # 原先只靠模型照规则去删，模型把 FX-40 两种尺寸一起丢了、补行又只按编号补，客户说不做的 926×3332 ×2 跟着补了回来（7 片）
    from bll.formats import cancelled_pieces, row_guard

    restored_said: list[str] = []
    cancels = cancelled_pieces.Found()
    if isinstance(obj, dict) and not facts.has_rows and content.text.strip() and not scope:
        cancels = _find_cancels(content, content_b, obj, second[0] if second is not None else None)
        cancelled_pieces.drop(obj, cancels.cancels)
        if second is not None and isinstance(second[0], dict):
            cancelled_pieces.drop(second[0], cancels.cancels)
        restored_said = row_guard.restore_rows(obj, content, skip=cancels.cancels)
        if second is not None and isinstance(second[0], dict):
            row_guard.restore_rows(second[0], content_b if content_b is not None else content, skip=cancels.cancels)
    # **原件表头写明了哪一列是高、哪一列是宽，宽高就照表头摆**（2026-10-24，`size_orient` 文件头）：两遍各自摆正，
    # 写反了的不再算「两遍不一样」；认准了的那几行复查改不回
    from bll.formats import size_orient

    oriented: set[int] = set()
    oriented_b: set[int] = set()
    text_b = str(getattr(content_b if content_b is not None else content, "text", "") or "")
    if isinstance(obj, dict) and not facts.has_rows and (content.grids or "|" in str(content.text or "")):
        oriented = size_orient.orient(obj, content.grids, cfg, text=str(content.text or ""))
        if second is not None and isinstance(second[0], dict):
            oriented_b = size_orient.orient(second[0], content.grids, cfg, text=text_b)
    # **没标宽高、只写了两个数的尺寸照书写先后摆**（2026-11-24 用户拍板，本厂「AI 规矩」里「没标宽高的尺寸照书写先后」那一条程序规则；
    # 没有这一条照旧由模型填）：手写清单「1620×6810=7块」这类，两遍各自摆；表头认准了的那几行不再动
    from bll.rules import program_more

    writing_first = program_more.size_order(knowledge.program_rules)
    writing_flipped = 0
    if writing_first and isinstance(obj, dict) and not facts.has_rows and str(content.text or "").strip():
        by_writing, writing_flipped = size_orient.orient_by_writing(obj, str(content.text or ""), first=writing_first,
                                                                    skip=oriented, grids=content.grids, cfg=cfg)
        oriented = oriented | by_writing
        if second is not None and isinstance(second[0], dict):
            size_orient.orient_by_writing(second[0], text_b, first=writing_first, skip=oriented_b,
                                          grids=content.grids, cfg=cfg)
    # **加工图上认出了配置的那几片，产品名称照图上那一套写**（2026-11-14 武清合同，`_drawing_configs`）：两遍各自改，
    # 配错了的不再算「两遍不一样」；排在写法整理之前，图上那一套的写法照样由它与配置名那道闸写成全称
    drawing_fixed: list[str] = []
    if isinstance(obj, dict) and not facts.has_rows:
        drawing_fixed = _drawing_configs(obj, content)
        if second is not None and isinstance(second[0], dict):
            _drawing_configs(second[0], content_b if content_b is not None else content)
    # **编号下面的半径正是这一片平板玻璃轮廓上一条弧边的半径：它不是弯钢半径，拿掉**（2026-11-17 真跑，`_drop_edge_radius`）：
    # 两遍各自拿，排在写法整理之前（那一步按编号下面有没有半径认弯玻璃）
    edge_radius_dropped: list[str] = []
    if isinstance(obj, dict) and not facts.has_rows:
        edge_radius_dropped = _drop_edge_radius(obj, content)
        if second is not None and isinstance(second[0], dict):
            _drop_edge_radius(second[0], content_b if content_b is not None else content)
    out.raw = obj
    twice_res = None
    if second is not None and isinstance(obj, dict):
        if second[1] or not isinstance(second[0], dict):
            twice_res = twice.Result(why="第二遍没成：" + str(second[1] or "没交回 JSON"))
            twice_res.model_b, twice_res.model_b_fallback = second_model
        else:
            # 两遍各自先过一遍落地前核对（只要结果、话不要）：核对本来就会清掉的值（项目名称「天津工地」、原文里没有的数）
            # 不算「不一样」、也不摆成选项（2026-10-23 真跑：组1 把「天津工地」摆进了项目名称的下拉）
            a_cmp = _gate_quietly(obj, content.text, layout=layout, layout_key=layout_key, cfg=cfg,
                                  rows_by_program=facts.has_rows)
            b_cmp = _gate_quietly(second[0], content_b.text if content_b is not None else content.text,
                                  layout=layout, layout_key=layout_key, cfg=cfg, rows_by_program=facts.has_rows)
            twice_res = twice.compare(_strip_cell_marks(obj), _strip_cell_marks(second[0]),
                                      a_kept=a_cmp, b_kept=b_cmp,
                                      header=_twice_header(layout, blank_keys, layout_key,
                                                           from_drawing=from_drawing, needs_pickup=needs_pickup),
                                      source_text=content.text + ("\n" + content_b.text if content_b is not None else ""),
                                      items=not facts.has_rows, cfg=cfg)
            twice_res.model_b, twice_res.model_b_fallback = second_model
            if content.text.strip():
                # **合议**（2026-10-24，`twice_vote.py`）：不一样又没直接定掉的格，两个模型各看一次对方的答案再挑、
                # 抄一段原文当依据；两边一致、依据核得上才用，别的照旧问人。整份扫描件直发时没有原文可核，不合议
                from bll.formats import twice_vote

                twice_vote.run(twice_res, source_a=content.text,
                               source_b=content_b.text if content_b is not None else "",
                               rules_text=rules_text, kind_zh=kind_zh, notes=bool(beside_notes), llm_cfg=cfg,
                               model=_text_model(), model_b=twice.second_models(cfg), thinking=_thinking(),
                               should_stop=should_stop, cfg=cfg)
            twice.settle(obj, twice_res)
        out.raw = obj
    out.twice = twice_res
    twice_guard = twice_res.protected() if twice_res is not None else set()
    # **append，不是整份重新赋值**（2026-09-23 修）：原先这里写 `out.flags = list(...)`，
    # 把前面已经 append 的几句静默吞掉
    out.flags.extend(f for f in content.flags if f not in out.flags)
    out.flags.extend(f for f in said_mixed if f not in out.flags)
    out.flags.extend(f for f in cancels.said() if f not in out.flags)
    out.flags.extend(f for f in restored_said if f not in out.flags)
    if writing_flipped:
        side = "高" if writing_first == "height" else "宽"
        out.flags.append(f"{writing_flipped} 行的高和宽照书写先后对调了（本厂规则：没标宽高的两个数，前一个是{side}）")
    if drawing_fixed:
        out.flags.append(f"{len(drawing_fixed)} 片的产品名称照加工图上认出的配置写：" + "、".join(drawing_fixed[:6])
                         + ("等" if len(drawing_fixed) > 6 else ""))
    if edge_radius_dropped:
        out.flags.append("这几片编号下面的半径是图上那一片弧边的半径、不是弯钢半径，没有印："
                         + "、".join(edge_radius_dropped[:6]) + ("等" if len(edge_radius_dropped) > 6 else ""))
    if why_no_rules:
        out.flags.append(why_no_rules)
    if knowledge.note:
        out.flags.append(knowledge.note)
    if from_drawing and isinstance(obj, dict) and _s(obj.get("delivery_mode")):
        # **图纸上不会写提货方式，模型给的那一个没有依据**（2026-09-22 真跑：客户的窗型图填成合同，
        # 「自提」被打了勾，图上一个字都没提过）。正式合同上印错运输责任比空着严重得多——
        # 规则 > AI（铁律 1）：不采信，两个框都空着，签之前人手工勾。
        obj["delivery_mode"] = None
        out.flags.append("提货方式图纸上不会写，不采信——合同上两个框都空着")
    wording = None
    if isinstance(obj, dict) and split:
        # **写法整理**（2026-10-19）：只拿「怎么写」那几条规则、小上下文改玻璃配置与加工要求，程序逐句核。
        # 跑在复查、落地前核对之前（改过的配置照样过 `apply_config_names` 那道闸）；跑成了就不再跑复查改错那一轮
        # （`wording.replace_review`，缺省开）。没成只进回执、不上屏（2026-10-15：不说 AI 怎么干的活），照旧往下走
        wording = wording_pass.run(obj, source_text=content.text,
                                   pdf=content.raw_pdf if not content.text.strip() else None,
                                   rule_pages=knowledge.rule_pages, facts=facts,
                                   program_rules=knowledge.program_rules, layout_key=layout_key,
                                   llm_cfg=cfg, should_stop=should_stop, progress=progress, cfg=cfg)
        out.wording = wording
        if not facts.has_rows:
            # 程序读逐片的那条路上这几句由 `_use_program_rows` 说（同一道闸再过一遍），这里不说两遍
            out.flags.extend(n for n in wording.config_notes if n not in out.flags)
        out.raw = obj
    skip_review = (wording is not None and wording.ran
                   and wording_pass.settings(cfg).get("replace_review") is not False)
    if isinstance(obj, dict) and knowledge.rule_pages:
        from bll.formats import rule_review

        if rule_review.enabled_for(layout_key) and not skip_review:
            # **AI 逐条复查规则，没守住的让填表的模型改，改完再查一遍**（2026-09-30 用户：
            # 「既然能查出 qwen 漏了什么规则，为什么不查出之后直接让他补上呢」）。
            # 跑在落地前逐格核对**之前**：改过的那几格照样要过那道确定性闸门（铁律 1）。
            obj, reviewed = rule_review.run(
                obj, knowledge.rule_pages, kind_zh=kind_zh, source_text=content.text,
                pdf=content.raw_pdf if not content.text.strip() else None,
                knowledge_text=knowledge.knowledge_text, rows_by_program=facts.has_rows,
                fill_messages=fill_messages, fill_model=_text_model(), fill_thinking=_thinking(),
                locked=("delivery_mode",) if from_drawing else (),
                llm_cfg=cfg, should_stop=should_stop,
                precedence=ctx.precedence_lines(),
                protected=ctx.notes_cells(obj) | twice_guard | size_orient.guard(oriented))
            out.review = reviewed       # 只进回执（2026-10-15：复查的结论不上屏）
            out.raw = obj
    if isinstance(obj, dict) and not facts.has_rows and content.text.strip():
        # **底单上的手写记号说明了分组、填出来的却照底单上印的分组**（2026-10-17 比对组组4，1A 之后）：
        # 程序认出来，单拎出来交给模型只改每一行的产品名称与单价，程序核过才收（`mark_regroup` 文件头）。
        # 排在复查之后：复查看不到这一步改的，也就改不回去。
        # **跑两遍清掉的格不挡这一步**（2026-10-24 第二遍换 kimi-k3 真跑组4 撞到）：两遍正是在带记号的几行上
        # 分组不一样，清空的产品名称让「带记号的与其余的各是一种」判不成立、整步不做，连两遍都错的那一行也
        # 没改过来。这一步是程序按原文的记号与报价定的，它填上了的格 `twice.asks_after_build` 就不再问
        from bll.formats import mark_regroup

        obj, regrouped = mark_regroup.run(
            obj, source_text=content.text, rules_text=knowledge.rules_text,
            protected=ctx.notes_cells(obj), model=_text_model(), thinking=_thinking(),
            llm_cfg=cfg, should_stop=should_stop)
        out.regroup = regrouped
        out.flags.extend(f for f in regrouped.flags if f not in out.flags)
        if regrouped.done:
            out.raw = obj
    obj = _strip_cell_marks(obj)
    # **落地前逐格核对**（2026-09-23 用户「规则太多，qwen3.8 忘记规则」查出来的真问题）：
    # 这条出签章单据的路此前一道确定性校验都没有——`check_numbers` 的调用方在
    # ai_convert / custom_form / drawing_brief 都有，唯独这里零命中，而唯一的算术闸门
    # `_totals` 比的是「逐行之和 vs 模型给的合计」，两边出自同一次生成，自洽的编造必然放行。
    # 跑在 `_build` 之前、只看模型原样回的 obj：程序自己补的东西（固定话术、归一后的日期、
    # 中空默认交期）天然在射程之外，不用维护白名单。**只清格、不改数**（铁律 2）。
    receipt = None        # 回执等 `_build` 之后再写（跑两遍那一段要带上最后问人的几格）
    if isinstance(obj, dict):
        from bll.formats.excel_layouts import template_picture
        from bll.formats.form_check import verify

        try:
            picture = template_picture(layout) if layout.ok else ""
        except Exception:      # noqa: BLE001 - 读不出空白原版只少一条检查，不该让转换崩
            picture = ""
        checked = verify(obj, content.text, layout_key=layout_key, template=picture,
                         cfg=cfg, rows_by_program=facts.has_rows, row_reference=row_reference)
        out.flags.extend(checked.flags)
        out.soft_asks = list(getattr(checked, "asks", None) or [])      # 需方像散户写法：确认窗里问一句（2026-10-25）
        # 留一条回执（**只记长度与字段名，不记原文与值**）：「这一次忘了哪条」在此之前
        # 是量不出来的——`out.raw` 全仓没有一处读它，改动的收益只能凭感觉。
        from bll.formats.convert_log import record
        from bll.knowledge import rule_stats

        said_rows = f"逐片明细 {len(facts.rows)} 行由程序直接从 Excel 读" if facts.has_rows else ""
        receipt = dict(layout_key=layout_key, model=_model_name(),
               prompt_chars=len(head), source_chars=len(content.text),
               reply_chars=len(json.dumps(obj, ensure_ascii=False)) if obj else 0,
               obj=dict(obj, items=list(obj.get("items") or [])), rules=knowledge.rules, verify=checked,
               note="；".join(x for x in (why_no_rules, said_rows) if x),
               pages=knowledge.included, omitted=knowledge.omitted,
               rule_versions=rule_stats.versions(knowledge.rule_pages),
               review=rule_stats.review_ids(out.review, knowledge.rule_pages),
               wording=wording.receipt() if wording is not None else None)
        from bll.knowledge.knowledge_log import record as record_knowledge

        record_knowledge(feature="format", included=knowledge.included,
                         omitted=knowledge.omitted, chars=knowledge.chars,
                         budget=knowledge.budget, rules=knowledge.rules,
                         note=knowledge.note, probe_hits=knowledge.probe_hits)
    notes_edited: list[str] = []
    if facts.has_rows and isinstance(obj, dict):
        # **跑在落地前核对之后**：那道闸门只查模型交回的东西；程序读的是原件原样，
        # 不该被当成模型的数去回查（误清一格比漏拦更糟）
        from bll.formats.content import split_notes as _split_notes

        notes_edited = _use_program_rows(out, obj, facts, context=content.text,
                                         program_rules=knowledge.program_rules,
                                         notes_text=_split_notes(content)[1] if beside_notes else "")
        if content.text.strip() and not scope and not facts.money:
            # 程序从 Excel 读的逐片也照客户说的拿掉（客户说不做的，哪种原件读出来的都不印）；合同原件的钱加得平那条路不动——
            # 那一份的合计、价档取原件，拿掉几片就和原件对不上了
            program_cancels = _find_cancels(content, content_b, obj, second[0] if second is not None else None)
            if cancelled_pieces.drop(obj, program_cancels.cancels) or program_cancels.unresolved or program_cancels.unsaid:
                out.flags.extend(f for f in program_cancels.said() if f not in out.flags)
    # 原文只报了一个价而模型一行都没填：程序填（2026-10-20 电动门第二次真跑）；跑在程序读的行换进来之后
    _fill_flat_unit_price(out, obj, content, facts=facts)
    # 图纸上数出来的孔、门夹、外形并进逐片行（2026-10-20 电动门）：跑在程序读的行换进来之后、_build 之前
    _apply_drawing_features(out, obj, content, facts=facts)
    # 原文按尺寸分档报的价（「5米内570元」「5-7米770元」），每一行按最长边落档：程序做（2026-10-28 比对组组9），
    # 跑在图纸的高宽填进来之后
    _fill_tier_prices(out, obj, content, facts=facts)
    if _has_requirements_block(layout_key):
        # 料单表格里这一片那一行写着副框粘接 / 飞边的，编号照规则 26 接上（2026-10-27 比对组组8）
        _mark_rows_from_grids(obj, content)
    # 原件一个「飞边」都没提过，编号后面的「/飞边」不印（2026-11-17 真跑照出来的；2026-12-07 起记号一律用「/」）
    _drop_unsaid_fly(out, obj, content)
    from bll.formats import frame_text

    frame_hints = frame_text.hints_of(content)
    from bll.formats.content import split_notes

    build_kwargs = dict(layout_key=layout_key, blank_keys=blank_keys, needs_pickup=needs_pickup, facts=facts,
                        program_rules=knowledge.program_rules, source_text=program_text,
                        extra_asks=wording.asks if wording is not None else (), order_no=order_no,
                        frame_edges=frame_hints.edges, frame_hints=frame_hints, scoped=bool(scope),
                        notes_text=split_notes(content)[1] if beside_notes else "")
    if decided_no:
        build_kwargs["decided_no"] = decided_no
    if isinstance(obj, dict):
        # 人在确认窗里答了两遍不一样的格、或副框米数（2026-10-27）之后整个 `_build` 重跑要用的那一份
        import copy

        out.prebuild = {"obj": copy.deepcopy(obj), "kwargs": build_kwargs}
    _build(out, obj, **build_kwargs)
    # 价目表上落不进任何一档的那几种玻璃，单价在确认窗里问（`_fill_tier_prices`，2026-11-14）：接在 `_build` 之后——
    # `_build` 里 `_extra_qty_asks` 会把这份清单重开一遍
    out.extra_asks.extend(_price_ask_labels(out))
    if twice_res is not None and out.ok:
        twice.asks_after_build(twice_res, out.data, out.values, blank_keys)
        if out.price_asks:
            # 单价空着的每一行都已经按玻璃种类问了一句（`_price_asks`）：两遍不一样的单价不再逐行另问（2026-11-14 武清真跑：
            # 弯的三层夹胶一遍空着一遍填了表上别种玻璃的价，确认窗里冒出 16 问）
            twice_res.asks = [(k, lab) for k, lab in twice_res.asks if not str(k).endswith(".unit_price")]
            twice_res.choices = {k: v for k, v in twice_res.choices.items() if not str(k).endswith(".unit_price")}
    if out.ok:
        # 落地前核对清掉了、最后还空着的宽 / 高 / 数量 / 单价，确认窗里问（2026-12-04）；跑在两遍那几问之后，同一格不问两次
        _cleared_asks(out)
    if (not (twice_res is not None and (twice_res.cells or twice_res.asks)) and out.frame_ask is None
            and not out.config_asks and not out.extra_asks):
        out.prebuild = {}               # 确认窗里没有要整个重算的那几问：不留这一份
    if receipt is not None:
        record(**receipt, twice=twice_res.receipt() if twice_res is not None else None)
    if not out.rows_from and out.data.get("items"):
        out.rows_from = "model"
    if beside_notes and out.ok and isinstance(obj, dict):
        # **哪几格是按临时信息填的，程序回原文比，不问模型**（2026-10-05，铁律 1）。值一个字不改。
        for said in (_notes_said(content, out, obj, layout if layout.ok else None, blank_keys,
                                 needs_pickup=needs_pickup),
                     _program_ignores_notes(content, facts, edited=notes_edited, data=out.data)):
            if said:
                out.flags.append(said)
    if memory_text and out.ok:
        said = _memory_said(content, out, layout if layout.ok else None, blank_keys, memory_text)
        if said:
            out.flags.append(said)
    return out


def _memory_for(layout_key: str, probe: str):
    """这个人对这种单据的记忆（`bll/knowledge/memory.select`）。整理只读本机快照、不连库（09-20 口径）。
    没登录、没有、读不出一律当没有——记忆取不到不该拦住转换。"""
    try:
        from bll.knowledge import memory

        owner = memory.who()
        if not owner:
            return None
        pages, _why = memory.load_mine(None)
        return memory.select(pages, owner=owner, feature="format", layout=layout_key, probe=probe)
    except Exception as exc:  # noqa: BLE001
        print(f"[memory] 整理这一次没接上我的记忆: {exc!r}", file=sys.stderr, flush=True)
        return None


def _memory_said(content: Content, out: FormResult, layout, blank_keys, memory_text: str) -> str:
    """哪几格是按记忆填的：值在记忆里有、原文里没有（判据同临时信息那一句，`content._notes_judge`）。值一个字不改。"""
    from bll.formats.content import _notes_judge
    from bll.formats.excel_layouts import template_blanks

    judge = _notes_judge(content.text or "", memory_text)
    labels = {b.key: _short_label(b.label) for b in (template_blanks(layout) if layout is not None else [])}
    keys = [k for k in (blank_keys or out.values) if k != "requirements"]
    hit = [labels.get(k) or _KEY_ZH.get(k) or k for k in keys
           if isinstance(out.values.get(k), str) and out.values[k].strip() and judge(out.values[k])]
    return ("这几格按你的记忆填的（原件上没有）：" + "、".join(dict.fromkeys(hit)) + "。") if hit else ""


#: 表上叫法取不到时（模板上没有这一格、或者那一格前面没写标签）用的叫法。
#: **先用模板自己的标签**（「需方：＿＿」→「需方」），这张表只是兜底；叫法与渲染件报缺项那张
#: （`exports_statement_xls` 的「供方名称 / 客户名称 / 对账日期」）一致。
_KEY_ZH = {
    "customer": "需方", "contract_no": "订单号", "order_date": "订货时间",
    "delivery_date": "交货时间", "project_name": "项目名称", "delivery_mode": "提货方式",
    "supplier": "供方名称", "statement_date": "对账日期",
    "customer_address": "地址", "customer_rep": "代表人", "customer_tel": "电话",
    "customer_bank": "开户行", "customer_bank_account": "账号", "customer_tax_no": "需方税号",
    "salesman": "业务经理", "preparer": "制单人",
}


def _short_label(label: str) -> str:
    """模板上那一格的整句（「交货时间: ＿＿ （自收到定金之日起）…」）→ 叫法（「交货时间」）。
    取「＿＿」前面那一截、去掉冒号与空白；空格前面没写字的（「＿＿ 对账单」）回空串。"""
    head = str(label or "").split("＿＿", 1)[0]
    return "".join(head.split()).rstrip("：:")


def _notes_said(content: Content, out: FormResult, obj: dict, layout, blank_keys,
                *, needs_pickup: bool) -> str:
    """「这几格按临时信息填的：交货时间、需方。」——判据在 `content.notes_filled_line`（2026-10-05）。

    只看**一格一个值、而且这张表上真印得出来**的那几格：模板上的空格（加工要求那一整栏不算，
    它是一段话、程序还往后接固定话术）+ 项目名称（印在加工要求栏第一行，模板有那一栏才算）
    + 提货方式（模板上有那两个框才算）。比的是**模型原样回的那个值**：日期那几格程序会归一写法，
    落到单据上的字与原文对不上；落到单据上是空着的（被落地前核对清掉、或者本来没填）不算。
    程序自己补的（中空玻璃默认交期）模型那一格是空的，天然不算。供方那一格本厂资料配了厂名时
    印的是厂名，不算。
    """
    from bll.formats.content import notes_filled_line
    from bll.formats.excel_layouts import template_blanks

    blanks = template_blanks(layout) if layout is not None else []
    labels = {b.key: _short_label(b.label) for b in blanks}
    keys = [k for k in (blank_keys or []) if k != "requirements"]
    if not keys:
        # 读不出空白原版（老问法那条）：按 values 里那几格算
        keys = [k for k in out.values if k != "requirements"] + ["project_name"]
    elif "requirements" in blank_keys:
        keys.append("project_name")
    if needs_pickup:
        keys.append("delivery_mode")
    if "supplier" in keys:
        from bll import company

        if company.display_name():
            keys.remove("supplier")
    pairs = []
    for key in dict.fromkeys(keys):
        final = out.values.get(key) if key in out.values else out.data.get(key)
        raw = _s(obj.get(key))
        if not str(final or "").strip() or not raw:
            continue
        pairs.append((labels.get(key) or _KEY_ZH.get(key) or "没写标签的一格", raw))
    return notes_filled_line(content, pairs)


def _program_ignores_notes(content: Content, facts, *, edited=(), data: dict | None = None) -> str:
    """逐片明细（与合同上的钱）由程序照 Excel 原件读的那一种：临时信息点了名、程序却没照它改的那几样，说一句（2026-10-05）。

    用户拍板临时信息与原件冲突时以临时信息为准；2026-12-04 起程序照临时信息改那几行（`_apply_notes_edits`，`edited`
    是改了的编号）、定金照临时信息填（`_deposit_asks`）——改了的不再说。剩下的（临时信息点了名、改的数在临时信息里找不到，
    或者 Excel 里这个编号不止一行；合同原件的合计 / 货款）照旧说一句，不说人会以为临时信息生效了。
    判据是确定性的：程序读出的编号逐个在临时信息里找；钱字样只在钱也取自原件时才看。
    """
    if facts is None or not getattr(facts, "has_rows", False):
        return ""
    from bll.formats.content import split_notes

    _files, notes = split_notes(content)
    if not notes.strip():
        return ""
    done = set(edited or ())
    # 编号两边不许紧挨着字母数字：「BL-1」不算在「BL-10」里出现过
    named = [no for no in dict.fromkeys(str(r.get("glass_no") or "").strip() for r in facts.rows)
             if no and no not in done
             and re.search(r"(?<![A-Za-z0-9])" + re.escape(no) + r"(?![A-Za-z0-9])", notes)]
    money_on = facts.money and not done        # 临时信息改了明细，合同原件的钱这一次本来就不照（`_NOTES_EDITED`）
    deposit_done = isinstance(data, dict) and _NOTES_DEPOSIT in data
    money = [w for w in ("合计", "定金", "货款", "余款") if w in notes
             and not (w == "定金" and deposit_done)] if money_on else []
    if not named and not money:
        return ""
    said = "、".join(named[:5]) + (f" 等 {len(named)} 个编号" if len(named) > 5 else "")
    if money:
        said = "、".join(x for x in (said, "、".join(money)) if x)
    what = "逐片明细" + ("与合计定金" if money_on else "")
    return (f"临时信息里提到了{said}，但这一次{what}是程序照 Excel 原件读的，"
            "没按临时信息改。")


def _use_program_rows(out: FormResult, obj: dict, facts, *, context: str = "", program_rules=None,
                      notes_text: str = "") -> list[str]:
    """把程序从 Excel 料单读出的逐片行换进模型那份 JSON，玻璃配置按模型给的全称改写（有护栏）。
    `notes_text`（2026-12-04 用户「临时信息更高权重」）：临时信息明确改了的那几行照它改（`_apply_notes_edits`）；
    改了就不再照合同原件的钱（`_NOTES_EDITED`，那份钱是按改之前的明细签的）。回改了的那几个编号。"""
    from bll.formats.sheet_facts import _defaults, apply_config_names

    model_items = [r for r in (obj.get("items") or []) if isinstance(r, dict)]
    rows = [dict(r) for r in facts.rows]
    renamed, rejected = apply_config_names(rows, obj.get("configs"), context=context,
                                           defaults=_defaults(program_rules, context))
    obj["items"] = rows
    out.rows_from = "program"
    said = (f"逐片明细 {len(rows)} 行是程序直接从 Excel 料单读的（{'、'.join(facts.row_files)}），"
            "一行不删、一行不改")
    if renamed:
        said += f"；玻璃配置按格式规矩改写了 {renamed} 种写法"
    edits, edited = _apply_notes_edits(model_items, rows, notes_text)
    if edited:
        said = said.replace("，一行不删、一行不改", "")
    out.flags.append(said)
    out.flags.extend(edits)
    out.flags.extend(rejected)
    out.flags.extend(n for n in facts.notes if n not in out.flags)
    if facts.money:
        # 合同原件上的附加计费（粘附框按米、切边按个）也由程序读——它们是合计的一部分
        obj["extras"] = [dict(e) for e in facts.extras]
    if edited:
        obj[_NOTES_EDITED] = True
    return edited


#: 填表那一份上记着「临时信息改了程序读的那几行」（2026-12-04）：合同原件的钱是按改之前的明细签的，这一次不照它
_NOTES_EDITED = "_notes_edited_rows"
#: 临时信息能改的那几格（数要在临时信息里找得到）
_NOTE_EDIT_FIELDS = {"height_mm": "高", "width_mm": "宽", "qty": "数量", "unit_price": "单价"}


def _apply_notes_edits(model_items: list[dict], rows: list[dict], notes_text: str) -> tuple[list[str], list[str]]:
    """临时信息明确改了的那几行（2026-12-04 用户：「7应该是要给临时信息更高权重」——原先逐片由程序照 Excel 读的那一种，
    临时信息改不动，只说一句「没按临时信息改」）：模型把那几行改过之后的样子交在 items 里，程序照它改 Excel 读出的那几行
    （就地改 `rows`）。三道闸，都是程序判（铁律 1）：编号要在临时信息里写着（点了名）；Excel 里这个编号恰好一行；
    改成的数 / 玻璃配置要在临时信息里找得到——模型从文件里抄来的数改不动 Excel。临时信息里加的一片（Excel 里没有这个编号）、
    宽高数量都在临时信息里的，加在最后。改了宽高数量的那一行面积、金额清掉由程序重算。回 (说给人听的, 改了的编号)。"""
    notes = str(notes_text or "")
    if not notes.strip() or not model_items:
        return [], []
    from bll.formats.ai_convert import num_in_text
    from bll.formats.twice import _norm_no

    folded = re.sub(r"\s+", "", unicodedata.normalize("NFKC", notes)).casefold()
    index: dict[str, list[dict]] = {}
    for row in rows:
        index.setdefault(_norm_no(row.get("glass_no")), []).append(row)
    changed, added, edited = [], [], []
    for m in model_items:
        shown_no = _s(m.get("glass_no"))
        no = _norm_no(shown_no)
        if not no or not re.search(r"(?<![A-Za-z0-9])" + re.escape(shown_no) + r"(?![A-Za-z0-9])", notes):
            continue
        targets = index.get(no, [])
        if not targets:
            nums = [_num(m.get(k)) for k in ("height_mm", "width_mm", "qty")]
            if all(n is not None and num_in_text(_fmt(n), notes) for n in nums):
                row = {"glass_no": shown_no, "product_config": _s(m.get("product_config")),
                       "height_mm": nums[0], "width_mm": nums[1], "qty": nums[2], "area_m2": None,
                       "unit_price": _num(m.get("unit_price")), "amount": None}
                rows.append(row)
                index.setdefault(no, []).append(row)
                added.append(f"{shown_no}（{_fmt(nums[0])}×{_fmt(nums[1])}，{_fmt(nums[2])} 片）")
                edited.append(shown_no)
            continue
        if len(targets) != 1:
            continue        # Excel 里这个编号不止一行：分不清改的是哪一行，不改
        target, bits = targets[0], []
        for field_name, zh in _NOTE_EDIT_FIELDS.items():
            new, old = _num(m.get(field_name)), _num(target.get(field_name))
            if new is None or (old is not None and abs(new - old) < 1e-9) or not num_in_text(_fmt(new), notes):
                continue
            target[field_name] = new
            target["amount"] = None
            if field_name != "unit_price":
                target["area_m2"] = None
            bits.append(f"{zh}改成 {_fmt(new)}")
        cfg = _s(m.get("product_config"))
        if cfg and cfg != _s(target.get("product_config")) \
                and re.sub(r"\s+", "", unicodedata.normalize("NFKC", cfg)).casefold() in folded:
            target["product_config"] = cfg
            bits.append(f"玻璃配置改成「{cfg}」")
        if bits:
            changed.append(f"{shown_no}{'、'.join(bits)}")
            edited.append(shown_no)
    said = []
    if changed:
        said.append("这几片照临时信息改了：" + "；".join(changed) + "。")
    if added:
        said.append("照临时信息加了：" + "、".join(added) + "。")
    return said, edited


#: 原文里「孔 5 元一个」「门夹 10 元一个」这种单价（2026-10-20 电动门那一单的聊天记录）
_HOLE_PRICE_RE = re.compile(r"(?:开|打|钻)?孔[^，。；,;\n]{0,4}?(\d+(?:\.\d+)?)\s*元")
_CLAMP_PRICE_RE = re.compile(r"(?:门)?夹[^，。；,;\n]{0,4}?(\d+(?:\.\d+)?)\s*元")
#: 副框 / 附框 / 粘附框（2026-10-26，`_ensure_frame_extras`）：编号里写着它的那几片带副框。
#: 原文里按米报的价、粘哪几条边 2026-11-03 起由 `bll/formats/frame_text.py` 认（中文数字、价在下一条消息里、图纸上画的边）
_FRAME_WORD_RE = re.compile(r"粘附框|附框|副框|付框")
#: 按米收的单位写法（模型交回的 `unit`）；空着也算——「副框 45元/米」交回来常常只有单价
_METER_UNITS = {"", "米", "延米", "m", "M", "延长米"}


def _find_cancels(content, content_b, obj, obj_b=None):
    """客户说不做的那几块（`cancelled_pieces`）：用两遍各自交回的 `not_made`（哪几片、原话），程序核原话在资料里、对得上哪几片；
    图上读出了每一片就拿图上的当候选，没有就拿交回的逐片；两遍各认一回、并起来（两遍都按同一份拿掉，比两遍时不多出不一样的行）。"""
    from bll.formats import cancelled_pieces

    figs = _figures_of(content)
    items = None if figs else (obj.get("items") if isinstance(obj, dict) else None)
    found = cancelled_pieces.from_answer(obj, str(getattr(content, "text", "") or ""), figs, items)
    other = None
    if isinstance(obj_b, dict):
        text_b = content_b if content_b is not None else content
        other = cancelled_pieces.from_answer(obj_b, str(getattr(text_b, "text", "") or ""), figs, items)
    return cancelled_pieces.merge(found, other)


def _figures_of(content) -> list:
    """原文（几份并在一起时逐份）里图纸上程序读出的每一片（`bll/dwg/features.Figure`）。"""
    figs = []
    for part in (list(getattr(content, "parts", None) or []) or [content]):
        fx = getattr(part, "features", None)
        if fx is not None and getattr(fx, "figures", None):
            figs.extend(fx.figures)
    return figs


#: 产品名称里的胶片字母（夹的是哪种胶片：同一串厚度的夹胶与中空靠它分得开）
_FILM_KIND_RE = re.compile(r"SGP|PVB|EVA", re.I)


def _config_kind(config: str) -> tuple | None:
    """「是不是同一种玻璃」的判据：那串数（厚度、胶片、中空层）、弯不弯、镀没镀膜、夹的哪种胶片。写法（mm、超白、全称）不算。
    一个数都没有回 None（认不出就不比）。"""
    s = str(config or "")
    sig = _config_sig(s)
    if not sig:
        return None
    from bll.formats.sheet_facts import _COATING_TOKEN_RE  # noqa: PLC2701 - 同仓，判据只此一份

    return (sig, "弯" in s, bool(_COATING_TOKEN_RE.search(s)),
            frozenset(m.upper() for m in _FILM_KIND_RE.findall(s)))


def _drawing_configs(obj, content) -> list[str]:
    """加工图上「一片一张详图」认出了配置的那几片（`Figure.config`，「玻璃尺寸表（加工图）」那一份认法）：按编号对上的逐片行，
    产品名称空着、或和图上认出的那一套不是同一种玻璃（`_config_kind`：厚度那串数、弯、镀膜、胶片）的，照图上那一套写（就地改），
    写法交给后面的写法整理与配置名那道闸。回改了的编号。
    2026-11-14 武清合同：只给加工图与单价图时，模型把下沉电梯那批夹胶玻璃配成了中空 Low-E、东立面的中空配成了夹胶，
    名称还照单价表的写法——尺寸与编号程序读得一格不差，配置却交给模型照散着的字猜。同一个编号图上认出两套不一样的不动。"""
    figs = [f for f in _figures_of(content) if getattr(f, "config", "") and getattr(f, "glass_no", "")]
    if not figs or not isinstance(obj, dict):
        return []
    from bll.dwg.features import norm_no

    by_no: dict = defaultdict(set)
    for f in figs:
        by_no[norm_no(f.glass_no)].add(f.config)
    changed: list[str] = []
    for raw in (r for r in (obj.get("items") or []) if isinstance(r, dict)):
        no = _s(raw.get("glass_no"))
        key = norm_no(gnm.base_of(no)) if no else ""
        got = by_no.get(key) or set()
        if len(got) != 1:
            continue
        want = next(iter(got))
        have = _s(raw.get("product_config"))
        if have and _config_kind(have) == _config_kind(want):
            continue
        raw["product_config"] = want
        changed.append(no.split("\n")[0])
    _group_drawing_rows(obj, set(by_no))
    return changed


#: 编号那一格里单独一截的半径：「R3340」「R=3340」「R 3340mm」
_R_ONLY_RE = re.compile(r"^\s*R\s*[=＝]?\s*(\d+(?:\.\d+)?)\s*(?:mm|毫米)?\s*$", re.IGNORECASE)


def _drop_edge_radius(obj, content) -> list[str]:
    """编号下面单独一行的半径（「R3340」）照规则是**弯钢半径**。图上这一片是平板玻璃、那个数正是它轮廓上一条弧边的半径
    （拱形的弧顶、圆形玻璃的半径、圆角）时，它说的是外形、不是弯钢——从编号那一格拿掉（就地改），回「编号 R数」。

    2026-11-17 真跑（锦绣前程的规则）：现画的拱形玻璃旁边写着「R3340」，三遍里两遍模型把它写进了编号下面，这一行跟着被当成
    弯玻璃、产品名称成了「弯」。图上读出弯钢半径的那几片（弯玻璃的平面、加工图详图）不动；同一个编号图上画了几处的，
    处处是平板、处处有这条弧边才拿；轮廓上没有这条弧边的（立面上一个矩形、旁边写着弯钢的 R）不动——那多半真是弯钢半径。
    排在写法整理之前：那一步按「编号下面有没有半径」认弯玻璃。"""
    figs = [f for f in _figures_of(content) if getattr(f, "glass_no", "") and hasattr(f, "edge_radii")]
    if not figs or not isinstance(obj, dict):
        return []
    from bll.dwg.features import norm_no

    by_no: dict = defaultdict(list)
    for f in figs:
        by_no[norm_no(f.glass_no)].append(f)

    def edge(value: float, key: str) -> bool:
        got = by_no.get(key) or []
        if not got or any(getattr(f, "curved", False) or _figure_radius(f) for f in got):
            return False
        tol = max(2.0, 0.01 * value)
        return all(any(abs(r - value) <= tol for r in f.edge_radii()) for f in got)

    dropped: list[str] = []
    for raw in (r for r in (obj.get("items") or []) if isinstance(r, dict)):
        # 第一行末尾的「/R3340」先挪到下一行（`glass_no_marks.tidy`），再一行一行看
        no = gnm.tidy(str(raw.get("glass_no") or ""))
        base = gnm.base_of(no)
        key = norm_no(base) if base else ""
        if not key or key not in by_no:
            continue
        lines = no.split("\n")
        gone: list[str] = []

        def keep(piece: str) -> bool:
            m = _R_ONLY_RE.match(piece)
            if m and edge(float(m.group(1)), key):
                gone.append(re.sub(r"\s+", "", piece))
                return False
            return True

        tail = [ln for ln in lines[1:] if keep(ln)]
        if gone:
            raw["glass_no"] = "\n".join([lines[0]] + tail)
            dropped.append(f"{base} {'、'.join(gone)}")
    return dropped


def _group_drawing_rows(obj: dict, drawing_nos: set) -> None:
    """逐片行**全是加工图上的那几片**时，同一种玻璃（`_config_kind`）排在一起，照每一种第一次出现的先后（就地改，行一行不删不改）。
    加工图那份清单按编号排，弯的和平的交替（「下沉电梯玻璃-01」平、「-02」弯…），明细表按连着的同一种分组，原先一种玻璃切成十几组、
    每组一行小计（2026-11-14 武清；员工那份是同一种排在一起）。有一行不是图上的（料单、聊天里来的）就照原件的先后，一行不挪。"""
    from bll.dwg.features import norm_no

    items = [r for r in (obj.get("items") or []) if isinstance(r, dict)]
    if len(items) < 2 or len(items) != len(obj.get("items") or []):
        return
    keys = []
    for raw in items:
        no = _s(raw.get("glass_no"))
        key = norm_no(gnm.base_of(no)) if no else ""
        if not key or key not in drawing_nos:
            return
        kind = _config_kind(_s(raw.get("product_config"))) or ("", _s(raw.get("product_config")))
        keys.append(kind)
    first: dict = {}
    for k in keys:
        first.setdefault(k, len(first))
    order = sorted(range(len(items)), key=lambda i: first[keys[i]])
    if order != list(range(len(items))):
        obj["items"] = [items[i] for i in order]


def _apply_drawing_features(out: FormResult, obj, content, facts=None) -> None:
    """图纸上程序按几何数出来的孔、门夹、外形（`bll/dwg/features.py`）并进逐片行（2026-10-20 电动门那一单：
    员工合同的编号写「py-7A/3孔2夹/图4」、另加「成品打孔共计36个 5元/个」「成品开夹共计8个 10元/个」，
    py-4 / py-8A 的高按图纸标注 4245 / 3553 而不是料单的 4265 / 3590——料单自己写着「图4-图7不清楚看cad图纸尺寸」）。
    判据全是确定性的：按编号对上（`features.norm_no`）；轮廓的两边与行里的两边对不上、**原文说了尺寸看图纸**（`dwg.yaml` features 段
    `size_from_drawing_words`，没说就一律照料单、孔与门夹照用）而且**差得少**才按图纸（长对长、短对短，
    高宽两列不换位）、面积与金额清掉由 `price_fill` 重算并说出来——差得多（`dwg.yaml` features 段 `size_tolerance_mm` /
    `size_tolerance_ratio`，2026-10-23 比对组组4 星创把整面幕墙的框认成了一片）就不认这一个轮廓，尺寸照料单、孔与门夹不用；编号后面接「N孔M夹」与「图N」（已经写了孔 / 夹的不动）；
    孔、门夹按每行的数量乘出来做附加计费行，单价只认原文里写着的，没写就空着并说出来。
    合同原件上的钱加得平那条路（`facts.money`）附加计费由程序照原件读，这里不另加。
    **弯玻璃**（2026-11-16）：图上读出了弯钢半径的那几片（加工图详图那一层、图上那一圈是弯玻璃平面的），半径写在编号下一行
    「R1500」（同 Excel 料单半径列那一条 `sheet_facts._line_row` 的写法；模型已经在这一格里写了的不动）；弯玻璃平面那几片
    行里没写宽的，宽照图上外面那一面的弧长填（高在平面上看不出，不填）。"""
    figs = _figures_of(content)
    if not figs or not isinstance(obj, dict):
        return
    from bll.dwg.features import load_params, norm_no

    params = load_params()
    tol_mm = float(params.get("size_tolerance_mm") or 0.0)
    tol_ratio = float(params.get("size_tolerance_ratio") or 0.0)

    def close(fig: float, row: float) -> bool:
        """图上量的与料单写的差得少（差得少才照图纸，2026-10-23 用户拍板）。"""
        return abs(fig - row) <= max(tol_mm, tol_ratio * row)

    # 原文说了尺寸看图纸，差得少的才照图纸改（2026-10-23 用户拍板「原件说了看图纸才照图纸」）
    words = [re.sub(r"\s+", "", str(w)).casefold() for w in (params.get("size_from_drawing_words") or [])
             if str(w).strip()]
    said = re.sub(r"\s+", "", str(getattr(content, "text", "") or "")).casefold()
    by_drawing = any(w in said for w in words)

    # 同一个编号下图上可能画着几片（2026-10-28 组3：标题「FX-40:439*3334*15mm=2件」下面紧接一行「926*3332*15mm=2件」）：
    # 按这一行的高宽挑最近的那一片，行里没有高宽的取还没用过的第一片
    by_no: dict = defaultdict(list)
    for f in figs:
        key = norm_no(f.glass_no) if f.glass_no else ""
        if key:
            by_no[key].append(f)
    taken: set = set()

    def pick(key: str, h, w):
        group = by_no.get(key) or []
        if not group:
            return None
        if h is not None and w is not None:
            def off(f) -> float:
                if not (f.width and f.height):
                    return float("inf")
                return abs(max(f.width, f.height) - max(h, w)) + abs(min(f.width, f.height) - min(h, w))
            best = min(group, key=off)
            if off(best) != float("inf"):
                taken.add(id(best))
                return best
        best = next((f for f in group if id(f) not in taken), group[0])
        taken.add(id(best))
        return best

    items = [r for r in (obj.get("items") or []) if isinstance(r, dict)]
    seen: set = set()
    resized: list[str] = []
    far: list[str] = []
    kept: list[str] = []
    filled: list[str] = []
    bent_w: list[str] = []
    radii = 0
    tagged = 0
    holes = clamps = 0
    qty_unknown = False
    # 有一片是异形，每一片都标上形状（员工合同「B-1；异形」「N-1；矩形」，2026-10-28 比对组组9；2026-12-07 起写「B-1/异形」）；一片异形都没有就都不标
    # （电动门那单全是矩形带门夹，员工编号里没写「矩形」）。**只看这一单对上了的那几片**：图上别的片（示例、别的单的）
    # 是异形不算（2026-10-28 组8 那张副框粘接图上画着三片示例）
    shaped: list = []
    for raw in items:
        no = _s(raw.get("glass_no"))
        key = norm_no(gnm.base_of(no)) if no else ""
        h, w = _num(raw.get("height_mm")), _num(raw.get("width_mm"))
        f = pick(key, h, w)
        if f is None:
            continue
        seen.add(key)
        if f.width and f.height and (h is None or w is None):
            # 逐片行里没有高宽（尺寸只在图纸的标注里，2026-10-28 比对组组9）：照图纸填，高是图上竖的那一向。
            # 只缺一边的：缺的那一边取图上与已有那一边不同的那一个，别把同一个数填两遍
            if h is None and w is None:
                nh, nw = f.height, f.width
            elif h is None:
                nh, nw = (f.height if abs(f.width - w) <= abs(f.height - w) else f.width), w
            else:
                nh, nw = h, (f.width if abs(f.height - h) <= abs(f.width - h) else f.height)
            raw["height_mm"], raw["width_mm"] = nh, nw
            raw["area_m2"] = None
            raw["amount"] = None
            filled.append(f"{no} {_fmt(nh)}×{_fmt(nw)}")
            h, w = nh, nw
        elif getattr(f, "curved", False) and f.width and not f.height and w is None:
            # 弯玻璃的平面：宽 = 外面那一面的弧长（`features.settle_bent_plan`），高在这一圈上看不出
            raw["width_mm"] = f.width
            raw["area_m2"] = None
            raw["amount"] = None
            bent_w.append(f"{no} {_fmt(f.width)}")
            w = f.width
        if f.width and f.height and h is not None and w is not None:
            fl, fs = max(f.width, f.height), min(f.width, f.height)
            if not (close(fl, max(h, w)) and close(fs, min(h, w))):
                # **差得多就不认这一个轮廓**（2026-10-23 比对组组4 星创）：编号文字落进了整面幕墙的框里，量出来的是
                # 9372×12620 而不是一片玻璃——尺寸照料单，它数出来的孔与门夹也不用、编号后面不接
                far.append(f"{no} 图纸 {_fmt(fl)}×{_fmt(fs)}、料单 {_fmt(h)}×{_fmt(w)}")
                continue
        q = _num(raw.get("qty"))
        if q is None:
            q = f.qty if f.qty is not None else 1
            qty_unknown = qty_unknown or (f.qty is None and bool(f.holes or f.clamps))
        holes += f.holes * int(q)
        clamps += f.clamps * int(q)
        if f.width and f.height and h is not None and w is not None:
            fl, fs = max(f.width, f.height), min(f.width, f.height)
            rl, rs = max(h, w), min(h, w)
            if (abs(fl - rl) > 1.0 or abs(fs - rs) > 1.0) and not by_drawing:
                kept.append(f"{no} 图纸 {_fmt(fl)}×{_fmt(fs)}、料单 {_fmt(h)}×{_fmt(w)}")
            elif abs(fl - rl) > 1.0 or abs(fs - rs) > 1.0:
                nh, nw = (fl, fs) if h >= w else (fs, fl)
                raw["height_mm"], raw["width_mm"] = nh, nw
                raw["area_m2"] = None
                raw["amount"] = None
                resized.append(f"{no} 按图纸 {_fmt(nh)}×{_fmt(nw)}（料单写 {_fmt(h)}×{_fmt(w)}）")
        if no and not gnm.has(no, "holes"):
            # 孔夹个数与图号接在编号后面（「py-7A/3孔2夹/图4」，2026-12-07 起和形状、飞边一样都用「/」，见 `glass_no_marks`）
            bits = []
            if f.feature_tag:
                bits.append(f.feature_tag)
            if f.drawing_no and not gnm.has(no, f"图{f.drawing_no}"):
                bits.append(f"图{f.drawing_no}")
            if bits:
                raw["glass_no"] = gnm.tidy(no, add=bits)
                tagged += 1
        r_line = _figure_radius(f)
        cur = str(raw.get("glass_no") or "").strip()
        if r_line and cur and not _radius_said(cur, r_line):
            raw["glass_no"] = cur + "\n" + r_line
            radii += 1
        shape = getattr(f, "shape", "")
        if shape:
            shaped.append((raw, shape))
    if any(shape == "异形" for _raw, shape in shaped):
        for raw, shape in shaped:
            raw["glass_no"] = gnm.tidy(_s(raw.get("glass_no")), add=[shape])
    missing = []
    counted_missing = False
    for f in figs:
        key = norm_no(f.glass_no) if f.glass_no else ""
        if key and key in seen:
            continue
        if f.glass_no:
            missing.append(f.glass_no)
            counted_missing = counted_missing or bool(f.holes or f.clamps)
        q = f.qty if f.qty is not None else 1
        if f.qty is None and (f.holes or f.clamps):
            qty_unknown = True
        holes += f.holes * q
        clamps += f.clamps * q
    if filled:
        out.flags.append(f"{len(filled)} 行的高宽是按图纸上的标注填的")
    if bent_w:
        out.flags.append("弯玻璃的宽按图上外面那一面的弧长填的：" + "；".join(bent_w))
    if radii:
        out.flags.append(f"{radii} 行的弯钢半径照图纸写在编号下面")
    if resized:
        out.flags.append("尺寸照图纸：" + "；".join(resized) + "（面积、金额按图纸尺寸算）")
        # 料单上的合计是按旧尺寸写的（电动门那份 83.2049 对改完的 83.114）：不再采信模型抄回的那两个数，
        # `_totals` 见 None 就按逐行加出来的填（员工合同的 83.11422 正是这么加的）
        for key in ("total_area", "total_amount"):
            if obj.get(key) not in (None, ""):
                obj[key] = None
        out.flags.append("合计面积、合计金额按图纸尺寸重算，不用料单上的合计")
    if far:
        out.flags.append("这几片图纸上量的与料单差得多，照料单：" + "；".join(far))
    if kept:
        out.flags.append("这几片图纸上量的与料单不一样，原文没说尺寸看图纸，照料单：" + "；".join(kept))
    if tagged:
        out.flags.append(f"{tagged} 行编号后面带上了图上数出来的孔、门夹与图号")
    if missing:
        # 「孔与门夹也数进了合计」只在它们真有孔或门夹时说（2026-10-28 组4：图上两张加工图 JG-BL-001 / 002 一个孔都没数，原先也这么说）
        out.flags.append("图上有、逐片明细里没有的编号：" + "、".join(missing)
                         + ("（它们的孔与门夹也数进了合计）" if counted_missing else ""))
    if qty_unknown:
        out.flags.append("有的片数量没认出来，孔与门夹按 1 片算的")
    # 图上数出来的孔、门夹记进填表那一份（`_build` 照它写「打孔、开夹见图纸。」那一行，2026-11-14 用户拍板写死；
    # `rebuild` 再跑 `_build` 时照样在）
    obj[_DRAWING_COUNTS] = [holes, clamps]
    if not (holes or clamps):
        return
    if facts is not None and getattr(facts, "money", None):
        return
    _ensure_feature_extras(out, obj, holes, clamps, str(getattr(content, "text", "") or ""))


def _figure_radius(f) -> str:
    """图上读出的这一片的弯钢半径写成「R1500」：加工图详图那一层照图上印的字（`radius_text`，「R1578.0」），
    别的照数（同 `sheet_facts._r_text`）。没有弯钢半径回空串。"""
    d = getattr(f, "detail", None)
    text = re.sub(r"\s+", "", str(getattr(d, "radius_text", "") or "")) if d is not None else ""
    if re.fullmatch(r"R\d+(?:\.\d+)?", text):
        return text
    r = getattr(f, "radius", None)
    if not r:
        return ""
    from bll.formats.sheet_facts import _r_text  # noqa: PLC2701 - 同仓，半径怎么写只此一份

    return _r_text(r)


def _radius_said(no: str, r_line: str) -> bool:
    """编号这一格里是不是已经写了半径：下面哪一行以「R+数」开头，或哪儿写着同一个数的「R…」（模型照规则写进去的）。"""
    lines = no.split("\n")
    if any(re.match(r"\s*R\s*[=＝]?\s*\d", ln) for ln in lines[1:]):
        return True
    num = r_line[1:]
    whole = num.split(".")[0]
    return bool(re.search(r"R\s*[=＝]?\s*" + re.escape(whole) + r"(?!\d)", no))


# 原文里像玻璃单价的「N元」「N/平」：后面紧跟「一个 / 个 / 片 / 块 / 米」的是按个按米计的附加费，前面是合计、定金、孔、夹、
# 磨边这类的不算。真样本：电动门聊天「165元，孔5元一个，门夹10元一个，税金运费」（165 是每平方米的玻璃价）
#: 「N元」「N/平」，以及数后面没写「元」、直接跟着含不含税 / 出厂 / 一平方的（「530不含税」，2026-10-21 比对组订单组1：
#: 原先认不出，那一单三遍单价都空着）
_GLASS_PRICE_RE = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(?:元|(?=\s*/\s*(?:㎡|平方米|平米|平方|平))"
                             r"|(?=\s*(?:不含税|含税|出厂|一平方|一个平方|每平)))")
_PER_PIECE_AFTER_RE = re.compile(r"^[^\d，,。；;、\n]{0,4}?(?:一个|每个|/个|个|一片|每片|/片|片|一块|每块|/块|块|樘|一米|每米|/米|延米|/m\b)")
_NOT_GLASS_BEFORE_RE = re.compile(r"(?:合计|总计|总价|总额|共计|定金|订金|余款|尾款|运费|税|孔|夹|打|钻|开|磨|胶|条|框|费|共)\s*[:：]?\s*$")
FLAT_PRICE_MIN, FLAT_PRICE_MAX = 10.0, 5000.0


def flat_glass_price(text: str) -> tuple[float | None, str]:
    """原文里只报了一个玻璃单价时交回 (那个价, 它所在的那一句)；报了几个不一样的、一个都没有，回 (None, "")。
    判据只看字面：「N元」或「N/平」，排除按个按米的附加费与合计定金这类（`_NOT_GLASS_BEFORE_RE` / `_PER_PIECE_AFTER_RE`）。"""
    found: dict[float, str] = {}
    for m in _GLASS_PRICE_RE.finditer(text or ""):
        before = text[max(0, m.start() - 6):m.start()]
        after = text[m.end():m.end() + 8]
        if _NOT_GLASS_BEFORE_RE.search(before) or _PER_PIECE_AFTER_RE.match(after):
            continue
        v = _num(m.group(1))
        if v is None or not FLAT_PRICE_MIN <= v <= FLAT_PRICE_MAX:
            continue
        line_start = text.rfind("\n", 0, m.start()) + 1
        line_end = text.find("\n", m.end())
        line = text[line_start:(line_end if line_end >= 0 else len(text))].strip()
        found.setdefault(v, line[:40])
    if len(found) != 1:
        return None, ""
    (v, line), = found.items()
    return v, line


def _fill_flat_unit_price(out: FormResult, obj: dict, content, facts=None) -> None:
    """模型一行单价都没填、原文只报了一个玻璃单价、整单一种配置时，把那个价填进每一行（2026-10-20 电动门第二次真跑：
    聊天里「165元，孔5元一个，门夹10元一个」，第一次模型给每行填了 165，第二次一行都没填，整份合同没有钱）。
    价是原文里写着的、不是算的；填了就说一句。合同原件的钱加得平那条路（`facts.money`）不动。"""
    if not isinstance(obj, dict) or getattr(facts, "money", None):
        return
    items = [it for it in (obj.get("items") or []) if isinstance(it, dict)]
    if not items or any(_num(it.get("unit_price")) is not None for it in items):
        return
    configs = {_s(it.get("product_config")) for it in items} - {""}
    if len(configs) > 1:
        return
    price, line = flat_glass_price(getattr(content, "text", "") or "")
    if price is None:
        return
    for it in items:
        it["unit_price"] = price
    out.flags.append(f"单价 {_fmt(price)} 元/㎡按原文「{line}」填的：原文只报了这一个价、整单一种配置，每一行都填了")


#: 原文里按尺寸分档的报价：「5米内570元」「5-7米770元一平方」「7米以上 900元」（档的认法照 `mark_regroup.tier_bounds`）
_TIER_QUOTE_RE = re.compile(
    r"(?P<label>\d+(?:\.\d+)?\s*(?:米|m|M)?\s*[-~～—至到]\s*\d+(?:\.\d+)?\s*(?:米|m|M)"
    r"|\d+(?:\.\d+)?\s*(?:米|m|M)\s*(?:以内|以下|之内|内|以上|之外|外))"
    r"\s*(?:的)?\s*(?:单价|价格|价)?\s*[:：]?\s*(?P<price>\d+(?:\.\d+)?)\s*(?:元|块)")


#: 一档前面写着是哪种玻璃：那一截里最后一个空白 / 标点隔开的词（「15超白钢化」「8+1.9pvb+8双银高透+16A+15全超白钢化夹胶中空」）
_TIER_PRODUCT_SPLIT_RE = re.compile(r"[\s，,：:、]+")
_TIER_SENTENCE_RE = re.compile(r"[\n。；;]")
_SIG_NUM_RE = re.compile(r"\d+(?:\.\d+)?")


def _config_sig(text: str) -> tuple:
    """一种玻璃写法里的那串数（厚度、胶片、中空层：「8+1.9pvb+8…+16A+15」→ (8, 1.9, 8, 16, 15)）。"""
    return tuple(float(x) for x in _SIG_NUM_RE.findall(str(text or "")))


def tier_quotes(text: str) -> list:
    """原文里按尺寸分档报的价 → [(下限, 上限, 单价, 哪种玻璃)]（毫米、元；哪种玻璃是那一档前面写着的那串数，没写是 None）。

    只认「档 + 价」紧挨着写的（「5米内570元」）；一档前面写了是哪种玻璃（「15超白钢化4米以内130元」）就只给这种玻璃用，
    同一句里后面没写的跟前一档（「…，4-7米170元」）。两档以上、价不一样才算分档（一档的是 `flat_glass_price` 那条）；
    同一种玻璃的几档压在一起、同一档报了两个价的，那一种整个不用。"""
    from bll.formats.mark_regroup import tier_bounds

    raw: list = []
    prev_end, prev_sig = 0, None
    for m in _TIER_QUOTE_RE.finditer(text or ""):
        between = text[prev_end:m.start()]
        new_sentence = prev_end == 0 or bool(_TIER_SENTENCE_RE.search(between))
        clause = _TIER_SENTENCE_RE.split(between)[-1]
        words = [w for w in _TIER_PRODUCT_SPLIT_RE.split(clause) if w]
        sig = _config_sig(words[-1]) if words else ()
        if not sig:
            sig = None if new_sentence else prev_sig
        prev_end, prev_sig = m.end(), sig
        bounds = tier_bounds(m.group("label"))
        price = _num(m.group("price"))
        if bounds is None or price is None or not FLAT_PRICE_MIN <= price <= FLAT_PRICE_MAX:
            continue
        raw.append((bounds[0], bounds[1], price, sig))
    if len(raw) < 2 or len({t[2] for t in raw}) < 2:
        return []
    out: list = []
    for sig in dict.fromkeys(t[3] for t in raw):
        group: dict = {}
        bad = False
        for lo, hi, price, s in raw:
            if s != sig:
                continue
            if (lo, hi) in group and group[(lo, hi)] != price:
                bad = True                  # 同一种玻璃同一档报了两个价
            group[(lo, hi)] = price
        ordered = sorted(group.items())
        for ((lo1, hi1), _p1), ((lo2, _hi2), _p2) in zip(ordered, ordered[1:]):
            if hi1 > lo2 + 1.0:
                bad = True                  # 几档压在一起
        if not bad:
            out.extend((lo, hi, price, sig) for (lo, hi), price in ordered)
    return out


#: 价目表表头里认「哪一列是什么」的字（`table_tier_quotes`）
_TABLE_CFG_HEADS = ("配置", "产品", "品名", "名称", "玻璃")
_TABLE_SPEC_HEADS = ("规格", "尺寸", "档", "长度")
_TABLE_PRICE_HEADS = ("单价", "价格", "报价")
#: 价目表「规格」那一格写这几样 = 不分尺寸（这种玻璃多长都是这个价）
_TABLE_ANY_SIZE = ("常规", "不限", "通用")


def table_tier_quotes(text: str) -> list:
    """原文里一张「配置｜规格｜单价」写法的价目表（看图抄成竖线隔开的表、或表格本来就是这样）→ [(下限, 上限, 单价, 哪种玻璃, 弯不弯)]
    （毫米、元；哪种玻璃是那一行配置里的那串数，弯不弯看配置里有没有「弯」——同一串厚度的平钢与弯钢价差好几倍）。
    规格写「4-5米」「4米内」「6米以上」的照 `mark_regroup.tier_bounds` 认；写「常规」「不限」或空着的不分尺寸；别的认不出的那一行不用。
    2026-11-14 武清：单价图是这种表，`tier_quotes`（只认「5米内570元」这种档与价挨着写的）一档都认不出，尺寸表那条路一个价都没填，
    加工图那条路由模型照表填，把「10-11米」那一档套在 6 米以内的夹胶上。同一种玻璃（同一串数、同样弯不弯）同一档两个价、几档压在一起的，
    那一种整个不用；不到两行价的不算一张价目表。"""
    from bll.formats.mark_regroup import tier_bounds

    lines = str(text or "").splitlines()
    raw: list = []
    i = 0
    while i < len(lines):
        cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
        i += 1
        if len(cells) < 3:
            continue
        # 看图抄出来的表头常带着表名（「报价单：配置|规格|单价」）：配置那一列先认，单价从别的列里找
        cfg_i = next((k for k, c in enumerate(cells) if any(w in c for w in _TABLE_CFG_HEADS)), None)
        price_i = next((k for k, c in enumerate(cells)
                        if k != cfg_i and any(w in c for w in _TABLE_PRICE_HEADS)), None)
        spec_i = next((k for k, c in enumerate(cells)
                       if k not in (cfg_i, price_i) and any(w in c for w in _TABLE_SPEC_HEADS)), None)
        if None in (cfg_i, price_i, spec_i) or len({cfg_i, price_i, spec_i}) < 3:
            continue
        while i < len(lines) and "|" in lines[i]:
            row = [c.strip() for c in lines[i].strip().strip("|").split("|")]
            i += 1
            if len(row) <= max(cfg_i, price_i, spec_i):
                continue
            sig = _config_sig(row[cfg_i])
            price = _num(row[price_i])
            if not sig or price is None or not FLAT_PRICE_MIN <= price <= FLAT_PRICE_MAX:
                continue
            spec = row[spec_i]
            bounds = (0.0, float("inf")) if spec in _TABLE_ANY_SIZE else tier_bounds(spec)
            if bounds is None:
                continue
            raw.append((bounds[0], bounds[1], price, sig, "弯" in row[cfg_i]))
    if len(raw) < 2:
        return []
    out: list = []
    for kind in dict.fromkeys((t[3], t[4]) for t in raw):
        group: dict = {}
        bad = False
        for lo, hi, price, sig, curved in raw:
            if (sig, curved) != kind:
                continue
            if (lo, hi) in group and group[(lo, hi)] != price:
                bad = True
            group[(lo, hi)] = price
        ordered = sorted(group.items())
        for ((_lo1, hi1), _p1), ((lo2, _hi2), _p2) in zip(ordered, ordered[1:]):
            if hi1 > lo2 + 1.0:
                bad = True
        if not bad:
            out.extend((lo, hi, price, kind[0], kind[1]) for (lo, hi), price in ordered)
    return out


def _fill_tier_prices(out: FormResult, obj, content, facts=None) -> None:
    """原文按尺寸分档报的价（`tier_quotes`）：每一行按它的最长边落档（`mark_regroup.price_for`，同记号重新分组那一步的落档），
    单价空着的填上、填的是另一档的价的改过来；填的不是哪一档的价（原文别处来的）不动。改了的那一行金额清掉由程序重算。
    **一档写了是哪种玻璃，只给那串数（厚度、胶片、中空层）对得上的行用**——组4 聊天「15超白钢化4米以内130元，4-7米170元」
    是 15 厘的报价，10 厘那几行不许拿它落档（第一版拿了，员工那几行是 80）。
    2026-10-28 比对组组9：聊天「8+1.9pvb+8…5米内570元一平方出厂 10+1.9pvb+10…5-7米770元一平方」，跑两遍时两边在 B-4（2771）上
    一边 570 一边 770，原先交给确认窗问；8 厘这一单 5 米以内的落 570。5～7 米那一档写的是 10 厘，程序不拿它给 8 厘的落档（员工照 770 写了，
    那是开单的人定的）：**这几行单价空着、确认窗里问**（2026-11-24 用户拍板，原先照模型填的）。落档是比大小，不交给模型（铁律 1）。
    合同原件的钱加得平那条路（`facts.money`）不动。"""
    if not isinstance(obj, dict) or getattr(facts, "money", None):
        return
    text = str(getattr(content, "text", "") or "")
    # 话里报的档（「5米内570元」，不分弯不弯）与价目表上的档（`table_tier_quotes`，分弯不弯）并在一起用
    tiers = [(lo, hi, p, s, None) for lo, hi, p, s in tier_quotes(text)]
    table = table_tier_quotes(text)
    tiers += table
    if not tiers:
        return
    from bll.formats.mark_regroup import longest_edge, price_for

    quoted = {t[2] for t in tiers}              # 原文报的每一档的价：填成其中别的一档（含别种玻璃的）算落错档
    table_quoted = {t[2] for t in table}
    starts = {lo for lo, _hi, _p, _s, _c in tiers if lo > 0}
    filled, fixed, cleared, overlong, unsure = 0, 0, 0, 0, 0
    for it in (r for r in (obj.get("items") or []) if isinstance(r, dict)):
        cfg = _s(it.get("product_config"))
        sig = _config_sig(cfg)
        curved = "弯" in cfg
        mine = [(lo, hi, p) for lo, hi, p, s, c in tiers
                if s is None or (sig and s == sig and (c is None or c == curved))]
        have = _num(it.get("unit_price"))
        if not mine:
            if have is not None and have in table_quoted:
                # 价目表上没有这种玻璃，填的却是表上别种玻璃的价（2026-11-14 武清：弯的三层夹胶表上没有）：清掉，确认窗里问
                it["unit_price"], it["amount"] = None, None
                cleared += 1
            continue
        longest = longest_edge(it)
        top = max(hi for _lo, hi, _p in mine)
        if longest is not None and longest > top + 1.0 and any(abs(top - s) <= 1.0 for s in starts):
            # 比这种玻璃最高一档长，而别的档正从这个数起：那是真边界，不给宽限（N-1 5070 不落「5米内」）。
            # **报价里没有「这种玻璃、这么长」这一档：单价空着、确认窗里问，模型填的哪一档的价都不采用**（2026-11-24 用户拍板
            # 「空着问人」）。组9：聊天「8 厘 5 米内 570；10 厘 5-7 米 770」，这一单全是 8 厘，超过 5 米的片员工照 770 写了——
            # 那是开单的人定的；交给模型时 16 遍里 1 遍填成「5 米内」的 570、照旧印了出来。填的不是哪一档的价（原文别处
            # 逐行写着的价）照旧不动
            if have is None or have in quoted:
                it["unit_price"], it["amount"] = None, None
                overlong += 1
            continue
        want = price_for(mine, longest)
        if want is None:
            if have is not None and have in quoted:
                # 落不进这种玻璃的任何一档（空档、比最高一档长一点、比最低一档短），填的却是报价里的一档：清掉，确认窗里问
                # （2026-11-14 武清价目表：用户拍板「落进哪档填哪档，落不进的空着问人」；2026-12-04 话里报的档同样——
                # 原先空档取上面那一档、比最高一档长出 5% 以内照最高那一档，用户「所有对不上的不确定的都要问人」）
                it["unit_price"], it["amount"] = None, None
                cleared += 1
            elif have is None and longest is not None:
                unsure += 1     # 单价本来就空着、又落不进哪一档：照样问（不是只有填错的那几行才问）
            continue
        if have is not None and (abs(have - want) < 1e-6 or have not in quoted):
            continue
        it["unit_price"] = want
        it["amount"] = None
        if have is None:
            filled += 1
        else:
            fixed += 1
    if filled or fixed:
        bits = []
        if filled:
            bits.append(f"填了 {filled} 行")
        if fixed:
            bits.append(f"改了 {fixed} 行")
        out.flags.append("单价按原文报的尺寸分档、每一行的最长边落档：" + "、".join(bits))
    if table or overlong or cleared or unsure:
        _price_asks(out, obj, cleared + overlong, where="价目表上的" if table else "原文报的")


def _price_asks(out: FormResult, obj: dict, cleared: int, where: str = "价目表上的") -> None:
    """原文有一张价目表（或者话里报的档有一行落错了、清掉了）、逐片里还有单价空着的行（落不进任何一档、表上没有这种玻璃）：
    每一种玻璃在确认窗里问一句「单价（产品名称）」，
    空着开（铁律 3，不拿相近的档顶上），人答了由 `rebuild` 写进这一种单价空着的每一行、整个 `_build` 重算（2026-11-14 武清，用户拍板
    「落进哪档填哪档，落不进的空着问人」）。键是 `PRICE_ASK` + 序号，`_build` 之后并进 `extra_asks`。"""
    out.price_asks, out.price_ask_sources = [], {}
    groups: dict[str, int] = {}
    for it in (r for r in (obj.get("items") or []) if isinstance(r, dict)):
        cfg = _s(it.get("product_config"))
        if cfg and _num(it.get("unit_price")) is None:
            groups[cfg] = groups.get(cfg, 0) + 1
    if not groups:
        return
    from bll.formats.sheet_facts import CURVED_MARK

    for n, cfg in enumerate(groups):
        key = f"{PRICE_ASK}{n}"
        out.price_asks.append((key, f"单价（{cfg.replace(CURVED_MARK, '')}）", []))
        out.price_ask_sources[key] = [cfg]
    said = f"{sum(groups.values())} 行落不进{where}任何一档，单价空着"
    if cleared:
        said += f"（其中 {cleared} 行填的是别的档或别种玻璃的价，清掉了）"
    out.flags.append(said)


def _price_ask_labels(out: FormResult) -> list:
    """单价那几问的名字换成合同上印出去的产品名称（`_build` 补了 mm、(结) 之后的那一份）：按填表那一份与印出去那一份逐行对上
    （两份行数一样才换，对不上照问的时候那一份）。"""
    asks = list(out.price_asks)
    pre = [r for r in ((out.prebuild or {}).get("obj") or {}).get("items") or [] if isinstance(r, dict)]
    post = [r for r in (out.data or {}).get("items") or [] if isinstance(r, dict)]
    if not asks or len(pre) != len(post):
        return asks
    renamed = []
    for key, label, choices in asks:
        srcs = set(out.price_ask_sources.get(key) or ())
        idx = next((i for i, r in enumerate(pre) if _s(r.get("product_config")) in srcs), -1)
        final = _s(post[idx].get("product_config")) if idx >= 0 else ""
        renamed.append((key, f"单价（{final}）" if final else label, choices))
    return renamed


def _ensure_feature_extras(out: FormResult, obj: dict, holes: int, clamps: int, text: str) -> None:
    """附加计费里孔与门夹那两行：数量按图纸数的，单价只认原文写着的。模型已经写了同名的行就只换数量。"""
    extras = obj.get("extras") if isinstance(obj.get("extras"), list) else []
    obj["extras"] = extras

    def take(words: tuple[str, ...], name: str, count: int, price_re, zh: str) -> None:
        if not count:
            return
        m = price_re.search(text)
        price = _num(m.group(1)) if m else None
        for ex in extras:
            if isinstance(ex, dict) and any(w in str(ex.get("name") or "") for w in words):
                if len(str(ex.get("name") or "").strip()) <= 4:        # 「孔」「门夹」「打孔费」这类改成本厂写法
                    ex["name"] = name
                ex["qty"] = count
                ex["unit"] = "个"
                if _num(ex.get("unit_price")) is None and price is not None:
                    ex["unit_price"] = price
                ex["amount"] = None
                break
        else:
            extras.append({"name": name, "qty": count, "unit": "个", "unit_price": price, "amount": None})
        out.flags.append(f"{zh}共 {count} 个按图纸数的" + (f"，单价 {_fmt(price)} 元/个取自原文" if price is not None
                                                     else "，原文没写单价、金额空着"))

    take(("孔",), "成品打孔", holes, _HOLE_PRICE_RE, "打孔")
    take(("夹",), "成品开夹", clamps, _CLAMP_PRICE_RE, "开夹")


#: 缺漏确认窗里问副框米数的那一格（2026-10-27）：人答了由 `rebuild` 写进填表那一份、整个 `_build` 重跑（金额、合计、定金跟着算）
FRAME_ASK = "frame:meters"
#: 人在确认窗里答的副框米数，`rebuild` 写进填表那一份 JSON 的这个键（模型交回的 JSON 里不会有下划线打头的键）
_FRAME_ANSWER = "_frame_meters"
def _frame_answer(value) -> float | None:
    """人在确认窗里填的 / 挑的那一格（「38.17（一条宽）」「36.313」）里的米数。"""
    m = re.search(r"\d+(?:\.\d+)?", str(value or ""))
    if not m:
        return None
    got = float(m.group(0))
    return got if got > 0 else None


def _ensure_frame_extras(out: FormResult, items: list[dict], extras: list[dict], text: str, *,
                         edges: str = "", answered=None, hints=None) -> None:
    """副框 / 附框 / 粘附框按米收、原文没写多少米：米数由程序按带副框那几片粘副框的那几条边算（`price_fill.frame_meters`），
    金额照旧由 `price_fill.fill_items` 按米数 × 单价算。2026-10-26 用户：「虽然有了副框的明细，但是依旧算不出来有多少米」
    ——那一单转出来的合同只有「副框 | 45元/米」一行，米数、金额、合计全空着。
    - 哪几片：编号里写着副框 / 附框 / 粘附框的、料单「副框加工图编号」那一列有图号的（`_frame`）；一片都没标就按全部玻璃算
      （用户拍板「按全部玻璃算」）；
    - **粘哪几条边要原文写明**（`edges`，`frame_text.hints_of` 的 `edges`；2026-10-27 用户拍板「写明了才算，没写问人」）：比对组组8 图纸上
      副框只粘顶上一条宽边，10-26 那版一律按周长算多出 9 倍。没写（或说了几种）就不算，在缺漏确认窗里问米数
      （`out.frame_ask`），下拉摆一条宽 / 两条宽 / 周长三个数、不预填；人答了（`answered`）照人填的；
    - **原文没写、图纸上画了**（2026-11-03 用户：「提到了粘附框和价格时就应该自动计算」）：料单那一行点名的图（「粘附框见图BL-Z101」）
      上副框画在哪几条边就按哪几条边算，每一片照它自己那张图（`hints.figures`，`frame_text.drawing_edges`）；有一片定不了照旧问人。
      原文的字压过图纸（人明说的粘法）；
    - 模型没交这一行、原文里却按米报了副框的价（「副框45元/米」「四十五一米」、价在下一条消息里，`frame_text.frame_price`）：
      补一行，名字用原文的叫法；
    - 原文写了多少米（模型交回了数量）的照原文，不重算；按个、按项收的不算；有一片缺尺寸就不算、说一句。"""
    from bll.formats import frame_text, price_fill

    rows = [ex for ex in extras if _FRAME_WORD_RE.search(str(ex.get("name") or ""))
            and str(ex.get("unit") or "").strip() in _METER_UNITS]
    if not rows and not any(_FRAME_WORD_RE.search(str(ex.get("name") or "")) for ex in extras):
        said = hints.price if hints is not None else frame_text.frame_price(text)
        if said.value is not None and items:
            row = {"name": said.name or "粘附框", "qty": None, "unit": "米", "unit_price": said.value, "amount": None}
            extras.append(row)
            rows = [row]
    rows = [ex for ex in rows if _num(ex.get("qty")) is None and _num(ex.get("amount")) is None]
    if not rows:
        return
    name = _s(rows[0].get("name")) or "副框"
    told = _frame_answer(answered)
    if told is not None:
        for ex in rows:
            ex["qty"] = told
            ex["unit"] = str(ex.get("unit") or "").strip() or "米"
        out.flags.append(f"{name}共 {_fmt(told)} 米，确认窗里填的。")
        return
    marked = [it for it in items if _FRAME_WORD_RE.search(str(it.get("glass_no") or "")) or it.get("_frame")]
    pieces = marked or items
    who = f"标了副框的 {len(pieces)} 种玻璃" if marked else f"全部 {len(pieces)} 种玻璃"
    if not price_fill.is_frame_edges(edges) and hints is not None and hints.figures:
        per, figs = frame_text.drawing_edges(pieces, hints)
        if per is not None:
            drawn = [dict(it, **{price_fill.PIECE_EDGES_KEY: per[i]}) for i, it in enumerate(pieces)]
            meters, missing = price_fill.frame_meters(drawn, "")
            if meters is None:
                if missing:
                    out.flags.append(f"{name}的米数没算：{who}里有 {missing} 种缺高、宽或片数。")
                return
            for ex in rows:
                ex["qty"] = meters
                ex["unit"] = str(ex.get("unit") or "").strip() or "米"
            out.flags.append(f"{name}共 {_fmt(meters)} 米，按图纸上画的粘法算的（{'、'.join(figs)}）。")
            return
    if not price_fill.is_frame_edges(edges):
        # 原文没写粘哪几条边：不替人挑，确认窗里问；下拉摆三种粘法各算出来的数（算不出就空着问）
        choices = []
        for key in ("w1", "w2", "perimeter"):
            got, _missing = price_fill.frame_meters(pieces, key)
            if got is not None:
                choices.append(f"{_fmt(got)}（{price_fill.FRAME_EDGES_ZH[key]}）")
        out.frame_ask = (FRAME_ASK, f"{name}米数", choices)
        why = "原文说了几种粘法" if edges == "mixed" else "原文没写粘哪几条边"
        out.flags.append(f"{name}的米数没算：{why}。")
        return
    meters, missing = price_fill.frame_meters(pieces, edges)
    if meters is None:
        if missing:
            out.flags.append(f"{name}的米数没算：{who}里有 {missing} 种缺高、宽或片数。")
        return
    for ex in rows:
        ex["qty"] = meters
        ex["unit"] = str(ex.get("unit") or "").strip() or "米"
    out.flags.append(f"{name}共 {_fmt(meters)} 米，按{who}的{price_fill.FRAME_EDGES_ZH[edges]}算的。")


#: 原文里写成「N 米」的米数（「粘附框共计156.55米」「156.55m」「30延米」）；「5990毫米」「12平方米」「mm」「m²」不算
_METERS_SAID_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:延长米|延米|米|[mM](?![mM²2]))")


def _meters_said(value, text: str) -> bool:
    """这个数在原文里是写成「N 米」的（副框米数要这样写着才算原文给了米数）。"""
    n = _num(value)
    if n is None:
        return False
    return any(abs(float(m.group(1)) - n) < 1e-6 for m in _METERS_SAID_RE.finditer(str(text or "")))


#: 按件数收的附加计费的单位（木箱几个、U 槽几根）：没写几件的在缺漏确认窗里问（米、平方这种按量收的另有算法，不在这里）
_COUNT_UNITS = ("个", "只", "件", "套", "根", "块", "箱", "樘")
#: 「木箱包装」「纸箱包装」这种名字：附加计费那一行写成「木箱共计1个」（员工合同的写法），「包装」两个字不要
_BOX_PACK_NAME_RE = re.compile(r"^(.{0,6}箱)包装(?:费)?$")


#: 原件里按个报的箱子价：「木箱包装300元/个」「木箱 300/个」「包装箱每个200元」
_BOX_PRICE_RE = re.compile(r"(木箱|纸箱|铁箱|包装箱)(?:包装)?\s*(?:费)?\s*(?:每[个只套])?\s*(\d+(?:\.\d+)?)\s*元?\s*/?\s*(个|只|套)")
_BOX_NEG_RE = re.compile(r"(?:不|无|免|没|无需|不需要|不用)\s*(?:要|用)?\s*$")


def _ensure_box_extras(out: FormResult, extras: list[dict], text: str) -> None:
    """原件按个报了箱子的价（「木箱包装300元/个」）而附加计费里没有箱子那一行：照原件补一行（名字、单位、单价取原件，
    数量空着、交给 `_extra_qty_asks` 在确认窗里问）。原件里报了几个不一样的价、或者已经有箱子那一行的不动。"""
    if any(re.search(r"箱", str(ex.get("name") or "")) for ex in extras):
        return
    src = str(text or "")
    found = []
    for m in _BOX_PRICE_RE.finditer(src):
        if _BOX_NEG_RE.search(src[max(0, m.start() - 4):m.start()]):
            continue
        found.append((m.group(1), float(m.group(2)), m.group(3)))
    if len({(n, p, u) for n, p, u in found}) != 1:
        return
    name, price, unit = found[0]
    extras.append({"name": name, "qty": None, "unit": unit, "unit_price": price, "amount": None})
    out.flags.append(f"原件写着{name}按{unit}收、每{unit} {_fmt(price)} 元，附加计费补了一行「{name}」。")


def _count_said(name: str, qty, text: str) -> bool:
    """原文里写没写这一样东西有几个（「木箱2个」「2个木箱」「木箱共计2个」「木箱×2」）。「木箱900元/个」是价、不是个数。"""
    core = re.split(r"共计?", str(name or "").strip(), maxsplit=1)[0].strip()
    n = _num(qty)
    if not core or n is None:
        return False
    num = re.escape(_fmt(n))
    units = "|".join(_COUNT_UNITS)
    src = str(text or "")
    core = re.escape(core)
    return bool(re.search(rf"{core}[^\d\n]{{0,8}}(?<![\d.]){num}\s*(?:{units})(?!\s*/)", src)
                or re.search(rf"{core}\s*[×xX*]\s*{num}(?![\d.])", src)
                or re.search(rf"(?<![\d./]){num}\s*(?:{units})[^\d\n]{{0,3}}{core}", src))


def _vet_count_extras(obj: dict, extras: list[dict], text: str) -> None:
    """按个收的附加计费（木箱 900 元/个），个数只认原文写着的（就地改 `extras`，跑在 `_extra_qty_asks` 之前）。

    2026-11-24 翻 11 月以来的存档：比对组组2 两份委外单都只写「附加费：木箱900元/个」，20 份产物里 16 份模型替人填了——
    13 份数量空着、金额直接写 900，3 份写成「木箱共计1个」——合计、定金跟着印了出来；只有 1 份照 2026-11-05 的拍板空着问人。
    同一份原件，问不问人全看模型那一遍怎么答。现在由程序定：
    - 数量原文里没写（`_count_said`）：数量清掉；
    - 数量空着而金额填了：那是模型按 1 个算的，金额清掉；
    - 单价空着、金额正好是原文「N 元/个」那个价：那是单价，挪过去。
    之后 `_extra_qty_asks` 在确认窗里问个数，人答了由程序乘。图上数出来的孔与门夹（`_ensure_feature_extras`）、
    副框那几行（有自己的算法）、整笔收的（运费 1000）不动。"""
    counted = bool(obj.get(_DRAWING_COUNTS))
    units = "|".join(_COUNT_UNITS)
    for ex in extras:
        if not isinstance(ex, dict):
            continue
        name = str(ex.get("name") or "").strip()
        unit = str(ex.get("unit") or "").strip()
        if not name or _FRAME_WORD_RE.search(name) or (counted and re.search(r"孔|夹", name)):
            continue
        core = re.escape(re.split(r"共计?", name, maxsplit=1)[0].strip() or name)
        price, amount = _num(ex.get("unit_price")), _num(ex.get("amount"))
        if price is None and amount is not None and unit in _COUNT_UNITS + ("",):
            m = re.search(rf"{core}[^\d\n]{{0,6}}(?<![\d.]){re.escape(_fmt(amount))}\s*元?\s*/\s*({units})", str(text or ""))
            if m:                                     # 「木箱900元/个」被交成了金额 900：那是单价
                ex["unit_price"], ex["unit"], ex["amount"] = _fmt(amount), m.group(1), None
                price, amount, unit = amount, None, m.group(1)
        if price is None or unit not in _COUNT_UNITS:
            continue
        if ex.get("qty") is not None and not _count_said(name, ex.get("qty"), text):
            ex["qty"] = None
            ex["amount"] = None
            ex["name"] = re.split(r"共计?\s*\d", name, maxsplit=1)[0].strip() or name     # 「木箱共计1个」写回「木箱」
        elif ex.get("qty") is None and ex.get("amount") is not None:
            ex["amount"] = None


def _extra_qty_asks(out: FormResult, extras: list[dict], rows: dict | None = None, answered=None) -> None:
    """附加计费里**按个收、原文没写几个**的那几行（就地改 `extras`、记进 `out.extra_asks`）。
    2026-11-05 比对组组11：聊天截图「木箱包装300元/个」，没说几个箱子；转出来只印「木箱包装 | 300元/个」，金额、合计、
    应付余额全空着，员工合同写「木箱共计1个 | 300元/个 | 300」——几个箱子是员工自己知道的。**程序不猜个数**（铁律 3），
    缺漏确认窗里问「木箱数量（个）」、空着开，人答了由 `rebuild` 写进这一行的数量、整个 `_build` 重跑。
    副框那几行有自己的算法（`_ensure_frame_extras`），整笔收的（运费 1 项）不问。
    顺带：名字「木箱包装」写成「木箱」（附加计费那一行印成「木箱共计1个」）。"""
    out.extra_asks = []
    for i, ex in enumerate(extras):
        name = str(ex.get("name") or "").strip()
        m = _BOX_PACK_NAME_RE.match(name)
        if m:
            ex["name"] = name = m.group(1)
        unit = str(ex.get("unit") or "").strip()
        if (ex.get("qty") is not None or ex.get("amount") is not None or ex.get("unit_price") is None
                or unit not in _COUNT_UNITS or _FRAME_WORD_RE.search(name) or not name):
            continue
        # 行号：模型交回的那几行按它在填表那一份里的位置，程序补的那一行按它在这一份里的位置（同一份 JSON 每次算出来一样）
        row = (rows or {}).get(id(ex), i)
        got = _num((answered or {}).get(str(row))) if isinstance(answered, dict) else None
        if got is not None:
            ex["qty"] = got             # 人在确认窗里答了（`rebuild`）
            continue
        out.extra_asks.append((f"{EXTRA_ASK}{row}", f"{name}数量（{unit}）", []))


def _cleared_asks(out: FormResult) -> None:
    """落地前核对清掉了、到最后还空着的宽 / 高 / 数量 / 单价（`form_check.CLEARED` 记在行上）：缺漏确认窗里问
    「〈编号〉 宽」这类，下拉里摆模型原来写的那个（「1500（原件里没找到）」）、不预选（2026-12-04 用户「1-6都可以改」——
    原先清掉就只在提示条上说一句，逐行的格子不进确认窗）。跑两遍那一步已经在问这一格的、单价已经按玻璃种类问了的不再问。
    人填的由 `rebuild` 写回那一行（`CELL_ASK`）。"""
    from bll.formats.twice import TWICE_ASK

    asked = {k for k, _label in (getattr(out.twice, "asks", None) or [])}
    # 单价按玻璃种类问过了（`_price_asks` 跑在落地前核对之后，那时清掉的单价都空着、都在那几问里）
    priced = bool(out.price_asks)
    for i, it in enumerate(it for it in (out.data or {}).get("items") or [] if isinstance(it, dict)):
        cleared = it.get("_cleared") or {}
        if not cleared:
            continue
        row = it.get(ROW_KEY, i)
        where = _s(it.get("glass_no")) or f"第 {i + 1} 行"
        for field_name, zh in _CLEARED_FIELDS.items():
            if field_name not in cleared or it.get(field_name) is not None:
                continue
            twice_key = f"{TWICE_ASK}items.{i}." + ("size" if field_name in ("width_mm", "height_mm") else field_name)
            if twice_key in asked or (field_name == "unit_price" and priced):
                continue
            out.extra_asks.append((f"{CELL_ASK}{row}.{field_name}", f"{where} {zh}",
                                   [f"{cleared[field_name]}（原件里没找到）"]))


def _deposit_asks(out: FormResult, obj: dict, data: dict, source_text: str, items: list[dict],
                  extras: list[dict], *, notes_text: str = "") -> list:
    """定金两处说法不一样（2026-12-04 用户：「1-6都可以改」——原先两个都不用，渲染那边接着按本厂缺省 30% 印上去了）：
    确认窗里问「预付定金」，下拉摆原件里写着的那几个、一个都不预选，`data[DEPOSIT_ASKED]` 记上（人留空就空着，不补 30%）。
    回要问的那一问（`[]` = 不问；`_build` 在 `_extra_qty_asks` 之后接进 `out.extra_asks`）。
    **临时信息里写着一个定金就按它，不问**（同日：「临时信息更高权重」）；人在确认窗里答过的照答的填。
    模型自己挑了其中一个也问——两处写着不一样，挑哪个不该由模型定。"""
    answered = _num(obj.get(_DEPOSIT_ANSWER))
    if answered is not None:
        obj["deposit"] = data[_PICKED_DEPOSIT] = answered
        return []
    if str(notes_text or "").strip():
        noted = _deposits_in_source(notes_text, items, extras)
        if len(noted) == 1:
            value, raw = next(iter(noted.items()))
            if _num(obj.get("deposit")) != value:
                out.flags.append(f"预付定金按临时信息「{raw}」填的 {_fmt(value)}。")
            obj["deposit"] = data[_NOTES_DEPOSIT] = value
            return []
    found = _deposits_in_source(source_text, items, extras)
    if len(found) < 2:
        return []
    obj["deposit"] = None
    data[DEPOSIT_ASKED] = True
    out.flags.append("原件里写着几个不一样的预付定金，空着：" + "、".join(f"「{raw}」" for raw in found.values()) + "。")
    return [(DEPOSIT_ASK, "预付定金", [f"{_fmt(v)}（原件写着「{raw}」）" for v, raw in found.items()])]


def _area_asks(out: FormResult, items: list[dict], obj: dict, *, min_area: float = 0.0) -> None:
    """原件写的这一行面积和宽 × 高 × 数量对不上（`price_fill.area_agrees`）：**不替人挑**，那一行面积、金额空着，
    缺漏确认窗里问「〈编号〉 面积」、下拉里摆原件写的与按宽 × 高 × 数量算的两个数（就地改 `items`、记进 `out.extra_asks`）。

    2026-12-03 用户：「面积和宽高对不上就问人是必须的，应该说，所有对不上的不确定的都要问人。」起因是订单组1 真跑：
    看图把原件上的 7.85 抄成了 7.65，`price_fill` 照「原件写着的面积一个不动」乘了单价，合计 4054.5，员工写 4160.94——
    7.65 在抄出来的字里找得到，落地前那道闸放行；而原件写着 2957 × 2655 × 1 = 7.8508。分不清是面积抄错了还是宽高抄错了，
    两个都摆出来让人定（铁律 3）。只是取整、按一片多少起算这类写法不一样的不问（见 `area_agrees`）。
    人答了由 `rebuild` 写进填表那一份（`_AREA_ANSWERS`）、整个 `_build` 重跑：挑的就是原件写的那个，原件写的金额照留；
    挑了另一个，金额按它重算。没答的照旧空着（合计跟着空着）。"""
    from bll.formats import price_fill
    from bll.numfmt import fmt_num

    def sq(value) -> str:           # 面积照 4 位写（`_fmt` 只留 3 位，22.9914 会写成 22.991）
        return fmt_num(value, price_fill.AREA_PLACES)

    def yuan(value) -> str:
        return fmt_num(value, price_fill.MONEY_PLACES)

    answers = obj.get(_AREA_ANSWERS) if isinstance(obj.get(_AREA_ANSWERS), dict) else {}
    amounts = obj.get(_AMOUNT_ANSWERS) if isinstance(obj.get(_AMOUNT_ANSWERS), dict) else {}
    said: list[str] = []
    money_said: list[str] = []
    for i, it in enumerate(items):
        dims = (it.get("height_mm"), it.get("width_mm"), it.get("qty"))
        where = _s(it.get("glass_no")) or f"第 {i + 1} 行"
        row = it.get(ROW_KEY, i)        # 按填表那一份里的第几行认（人选了「不列」的行不算进 items，后面的行号不挪）
        if price_fill.area_agrees(it.get("area_m2"), *dims, min_area) is False:
            shown = it.get("area_m2")
            got = _num(answers.get(str(row)))
            if got is None:
                calc_text = sq(float(price_fill.billing_area(*dims, min_area)))
                it["area_m2"], it["amount"], it[price_fill.ASKED] = None, None, True
                out.extra_asks.append((f"{AREA_ASK}{row}", f"{where} 面积",
                                       [f"{sq(shown)}（原件写的）", f"{calc_text}（宽×高×数量）"]))
                said.append(f"{where}（原件写 {sq(shown)}，宽×高×数量是 {calc_text}）")
                continue
            if abs(got - float(shown)) > 1e-9:
                it["amount"] = None         # 原件写的金额是照另一个面积算的，按人定的这一个重算
            it["area_m2"] = got
        # 面积定了，再看原件写的金额和面积 × 单价对不对得上（金额抄错一位，合计跟着错）
        if price_fill.amount_agrees(it.get("amount"), it.get("area_m2"), it.get("unit_price"),
                                    *dims, min_area) is not False:
            continue
        written = it.get("amount")
        got = _num(amounts.get(str(row)))
        if got is not None:
            it["amount"] = got
            continue
        calc, _raw = price_fill.amount_of(it.get("area_m2"), it.get("unit_price"), *dims)
        if calc is None:
            continue
        it["amount"], it[price_fill.ASKED] = None, True
        out.extra_asks.append((f"{AMOUNT_ASK}{row}", f"{where} 金额",
                               [f"{yuan(written)}（原件写的）", f"{yuan(calc)}（面积×单价）"]))
        money_said.append(f"{where}（原件写 {yuan(written)}，面积×单价是 {yuan(calc)}）")
    if said:
        out.flags.append("面积和宽×高×数量对不上，空着：" + "、".join(said) + "。")
    if money_said:
        out.flags.append("金额和面积×单价对不上，空着：" + "、".join(money_said) + "。")


def _vet_frame_extras(out: FormResult, extras: list[dict], text: str, hints=None) -> None:
    """模型交回的副框按米收那几行先过一道（2026-11-02 用户「副框问题要修」；比对组组10「优化转换规则」真跑：料单 Sheet2 只列了
    副框编号 / 长度 / 数量、一个价钱都没有，模型照它写了五行「副框共计8米」——**数量当成了米数**、没有单价也没有金额，合计、
    定金、余款跟着全空；员工合同一行副框都不写）。就地改 `extras`：
    - 模型没交单价、也没交金额：原文按米报了副框的价（「副框45元/米」）就填上那个价；原文一个价钱都没写，这一行**不列**
      ——附加计费是要收的钱，没价钱的一行收不了，印出来只会让合计、定金空着；
    - 单价原文里找不到的不采用（附加计费的数原先一个都不回原文查）；
    - 米数要原文里写成「N 米」才采用（`_meters_said`）：不是的（多半是副框的根数）清掉，交给 `_ensure_frame_extras` 按边算或问人；
    - 米数都清掉了、单价又一样的几行是同一笔钱（模型按副框编号拆开写的）：并成一行，不然每一行都按全单的米数收一遍。
    **单位写成什么都算副框行**（同日第二遍真跑：模型把单位写成「个」——「副框共计8个」，只认「米」的话又绕过去了）；
    按米收的那一种原文里得写着按米的价（「副框45元/米」）才拿来补，米数那一条也只管按米收的。
    程序从合同原件读的附加计费（`facts.money`）不走这里。"""
    rows = [ex for ex in extras if _FRAME_WORD_RE.search(str(ex.get("name") or ""))]
    if not rows:
        return
    from bll.formats import frame_text

    price = (hints.price if hints is not None else frame_text.frame_price(text)).value
    # 原文空着（整份扫描 PDF 直发给模型）：没有原文可查，单价与米数照模型交的，只管「一个价钱都没有」那一条
    has_text = bool(str(text or "").strip())
    dropped, cleared = [], []
    for ex in rows:
        name = _s(ex.get("name")) or "副框"
        by_meter = str(ex.get("unit") or "").strip() in _METER_UNITS
        # 原文写的是「四十五一米」：模型交 45 照收（2026-11-03，`frame_text.frame_price` 认得出中文数字）
        given = _num(ex.get("unit_price"))
        if ex.get("unit_price") is not None and has_text and not num_in_text(_fmt(ex["unit_price"]), str(text)) \
                and not (price is not None and given is not None and abs(given - price) < 1e-6):
            ex["unit_price"] = None
        if ex.get("unit_price") is None and ex.get("amount") is None:
            if price is None or not by_meter:
                extras.remove(ex)
                dropped.append(re.sub(r"共计.*$", "", name) or name)
                continue
            ex["unit_price"] = price
        if has_text and by_meter and ex.get("qty") is not None and ex.get("amount") is None \
                and not _meters_said(ex["qty"], text):
            cleared.append(f"{name}「{_fmt(ex['qty'])}」")
            ex["qty"] = None
    if dropped:
        out.flags.append(f"附加计费「{'」「'.join(dict.fromkeys(dropped))}」原文没写价钱，没列。")
    if cleared:
        out.flags.append("副框米数原文里没写成「N 米」，没采用：" + "、".join(cleared) + "。")
    open_rows = [ex for ex in extras if ex in rows and ex.get("qty") is None and ex.get("amount") is None]
    for ex in open_rows[1:]:
        if ex.get("unit_price") == open_rows[0].get("unit_price"):
            extras.remove(ex)
    if len(open_rows) > 1 and len([ex for ex in extras if ex in open_rows]) == 1:
        out.flags.append(f"「{_s(open_rows[0].get('name')) or '副框'}」{len(open_rows)} 行是同一笔按米收的钱，并成一行。")


def _build(out: FormResult, obj: dict, layout_key: str,
           blank_keys: list[str] | None = None, *, needs_pickup: bool = True,
           facts=None, program_rules=None, source_text: str = "", extra_asks=(),
           order_no: str = "", frame_edges: str = "", frame_hints=None, scoped: bool = False,
           notes_text: str = "", decided_no=frozenset()) -> None:
    """`extra_asks`（2026-10-19）：写法整理那一步要交给缺漏确认窗问人的那几项（`program.Ask`，眼下只有原件提到异形时的磨边）；
    同名的程序规则这一次不跑（不然它先补一行、人再答一行，就成两行磨边）。
    `order_no`（2026-10-23）：「合同号」那一格印的订单号，见 `fill_doc_form`；模型交回的 `contract_no` 不用。
    `frame_edges`（2026-10-27）：原文说副框粘在哪几条边（`frame_text.hints_of` 的 `edges`），见 `_ensure_frame_extras`。
    `frame_hints`（2026-11-03）：`frame_text.hints_of` 那一份（原文里副框的价、图纸上画的粘法），见 `_ensure_frame_extras`。
    `scoped`（2026-11-24）：这一份是几份委外单分开出的其中一份（`fill_doc_form(scope=)`）——原文里还有别的委外单的玻璃，
    「同一种玻璃两处说法不一样」那一问不问（`_temper_conflicts`）。
    `notes_text`（2026-12-04）：整理页「临时信息」那一段（`content.split_notes`，只有它旁边还有文件时才给）——
    定金、合同原件的钱照它压过文件（用户：「临时信息更高权重」，`_deposit_asks` / `_totals_from_contract`）。
    `decided_no`（2026-12-12 复核）：审单详情里人定成「否」的几项的键（`handoff.parse_decided`）——粘附框定了否：编号上不接
    「/粘附框」、不算副框计费、中空那一行不补「粘附框由客户提供」；飞边定了否：编号上不接「/飞边」；装U槽定了否：不补
    「装U槽见图纸」。程序照文件补的那几样不再压过人定的。"""
    frame_off = "adhesive_frame" in decided_no
    items = []
    dict_n = -1
    for raw in (obj.get("items") or []):
        if not isinstance(raw, dict):
            continue
        dict_n += 1
        if raw.get(_DROPPED):
            continue            # 两遍里只在一遍有、人在确认窗里选了「不列」的那一行（2026-12-04，`rebuild`）
        items.append({
            # 填表那一份 JSON 里只数字典的第几行：确认窗里按行问的那几问认它（2026-12-04，`ROW_KEY`）；不印
            ROW_KEY: dict_n,
            # 落地前核对清掉了的宽 / 高 / 数量 / 单价与模型原来写的值（`form_check.CLEARED`）：`_cleared_asks` 问人；不印
            "_cleared": dict(raw.get("_cleared") or {}) if isinstance(raw.get("_cleared"), dict) else {},
            "product_config": _s(raw.get("product_config")),
            "glass_no": _s(raw.get("glass_no")),
            "height_mm": _num(raw.get("height_mm")),
            "width_mm": _num(raw.get("width_mm")),
            "qty": _num(raw.get("qty")),
            "area_m2": _num(raw.get("area_m2")),
            "unit_price": _num(raw.get("unit_price")),
            "amount": _num(raw.get("amount")),
            # 料单「副框加工图编号」那一列有图号 = 这一片带副框（程序从 Excel 读的才有，`sheet_facts._row_of`）；不印。
            # 审单里人定了不粘附框的（2026-12-12 复核）不算
            "_frame": bool(raw.get("_frame")) and not frame_off,
        })
    # 配置里只有一个数字逐行加一的那几行是表格拖出来的（2026-10-19 比对组组5，用户拍板 13A）：按第一行统一并说出来。
    # 程序读的逐片在 `sheet_facts._take_rows` 里已经统一过，再跑一遍什么都不改
    from bll.formats.sheet_facts import unify_autofill

    out.flags.extend(s for s in unify_autofill(items) if s not in out.flags)
    if _has_requirements_block(layout_key):
        # 编号后面的记号照「形状、孔夹、图号、飞边、粘附框」排、一律用「/」（2026-12-07），带副框的那几片（料单副框那一列有图号）接上「/粘附框」（2026-10-27）；
        # 审单里人定了没有的那一种记号拿掉（2026-12-12 复核）
        dropped_marks = _tidy_glass_nos(items, decided_no)
        if dropped_marks:
            out.flags.append(dropped_marks)
    extras = []
    for raw in (obj.get("extras") or []):
        if not isinstance(raw, dict):
            continue
        extras.append({
            "name": _s(raw.get("name")), "qty": _num(raw.get("qty")),
            "unit": _s(raw.get("unit")), "unit_price": _num(raw.get("unit_price")),
            "amount": _num(raw.get("amount")),
        })
    # 每一行附加计费是填表那一份 `extras` 里的第几行（副框那几行会被并、被拿掉，问数量那一格按这个回写，`_extra_qty_asks`）
    extra_rows = {id(ex): i for i, ex in enumerate(extras)}
    if not items:
        # **照样往下走，出一份表体空着的单据**（2026-09-18 用户「转格式的时候信息不全
        # 也需要能出一张填了一点但是没填完的表，不要直接不出了」）。在此之前这里直接
        # return，于是抬头、合同号、加工要求这些**模型已经抄回来的东西一并作废**，
        # 人手里什么都没有。空着的格子仍然空着——这里一个数都不补（铁律 3 禁的是编数，
        # 不是少填）。
        # 2026-09-28 铁律 12：只说结果与原因，「要一张通用的表，把「导出格式」改成…再转一次」删了
        out.flags.append("没从原文里读出逐片明细，这份单据的表体是空的"
                         "（可能它本来就不是一份带明细的单据）。")

    raw_mode = _s(obj.get("delivery_mode"))
    if not raw_mode and source_text:
        from bll.formats import form_check

        if form_check.says_back_to_factory(source_text) and not form_check.pickup_said(source_text):
            # 原文写「回厂」：送回下单那一家的工厂，提货方式是代办运输（2026-12-08 照用户拍板写死，原是本厂规则
            # 「送货地点与提货方式」里的一句——那一句交给模型、它常漏；写了自提的不动）
            raw_mode = "代办运输"
            out.flags.append("原文写的是「回厂」，提货方式填的是代办运输。")
    mode = _delivery_mode(raw_mode)
    # 2026-11-21 用户「合同转出来如果没有客户和项目就空着就行了，不要自己脑补公司名字」：
    # 需方照模型抄回来的原样写，读到「…有限」就照「…有限」写，不补「公司」（原先 `complete_company_name` 会补）
    customer = _s(obj.get("customer"))
    data: dict = {
        "customer": customer,
        # 「合同号」那一格 = 这一单的订单号，程序填（2026-10-23 只用订单号）；模型交回的同名键不用
        "contract_no": str(order_no or "").strip(),
        "project_name": _s(obj.get("project_name")),
        "order_date": _date(obj.get("order_date")),
        "delivery_date": _date(obj.get("delivery_date")),
        "items": items,
        "contract_extras": extras,
        "requirements": _drop_spec_sheet(_drop_product_lines(_tidy_requirements(_s(obj.get("requirements"))),
                                                             items)),
    }
    if _has_requirements_block(layout_key) and _wording().get("order_date_today") is True:
        # 合同的订货时间填开单当天（2026-10-16 用户拍板，本厂资料 `contract_wording.order_date_today`）；
        # 订单同样（2026-10-19 比对组组7：员工开的订单订货日期是开单那天）。
        # 跑在复查与落地前核对**之后**：模型抄回原件上的日期、复查要它照原件，都改不回这一格
        today = _issue_day()
        if data["order_date"] != today:
            data["order_date"] = today
            out.flags.append(f"订货时间填的是开单当天「{today}」。")
    if not data["delivery_date"]:
        # 原件写着「工期 N 天」（2026-10-19 比对组组5，用户拍板 7A）：交货时间 = 订货时间往后 N 天，并说出来。
        # 排在本厂中空缺省交期之前——原件自己写的工期比本厂缺省更算数
        when, said = _delivery_from_lead(data["order_date"], source_text, texts=obj.get("texts"))
        if when:
            data["delivery_date"] = when
            out.flags.append(said)
    if not data["delivery_date"]:
        # 中空玻璃、原件又没写交期：按厂里的缺省天数补，**并且说出来**
        when, said = _lead_delivery(data["order_date"], items)
        if when:
            data["delivery_date"] = when
            out.flags.append(said)
    # 钱写成「4万」这种的读成数（2026-10-19 比对组组5：聊天里「定金4万」）；模型没抄定金、原件只有一处写着定金的，按原件填并说出来
    _money_in_plain(obj)
    # 定金：临时信息里写了一个就按它（临时信息 > 原件）；原件里写着两个不一样的，确认窗里问（2026-12-04，`_deposit_asks`）
    pending_asks = _deposit_asks(out, obj, data, source_text, items, extras, notes_text=notes_text)
    if not pending_asks and _num(obj.get("deposit")) is None and str(source_text or "").strip():
        got, said = _deposit_in_source(source_text, items, extras)
        if got is not None:
            obj["deposit"] = _fmt(got)
            out.flags.append(said)
    raw_configs = [it["product_config"] for it in items]
    if _fam(layout_key) in _CONFIG_NAME_LAYOUTS:
        # 产品名称里程序写得准的那几样（补「mm」、「（全超白）」写进每一片、本厂规则里配了的钢化程度与胶片颜色）由程序写，
        # 写法整理那一步没跑、没成、模型的改写被拒了都一样（2026-10-23 比对组组7，`sheet_facts.canonical_config`）。
        # 跑在 `_drop_product_lines` 之后（那一步拿原文的产品名称去认加工要求里照抄的那一行）
        _canonical_items(out, items, source_text, program_rules)
        # 审单详情里逐片、逐层选的钢化（2026-12-07 用户第 12 条）：临时信息里「钢化逐片选：」那一段照改每一行产品名称里
        # 各片的钢化程度（`temper_said.apply_picks`，那一段由 `inbox/handoff` 写）；照它改过的行，下面「两处说法不一样」那一问不问
        from bll.formats.temper_said import apply_picks

        picked_rows, picked_flags = apply_picks(items, notes_text or source_text)
        out.flags.extend(f for f in picked_flags if f not in out.flags)
        # 同一种玻璃，原文两处对钢化程度的说法不一样（图纸写 HS 半钢化、聊天写钢化）：先照图纸印、确认窗里问一句
        # （2026-11-24 用户拍板「不一样就问」，比对组组9；`temper_said`）。排在按膜面倒之前——比的是原件写的先后
        # 几份委外单分开出时不看：原文里另一处写的多半是另一份委外单的玻璃（比对组组2：一份平钢、一份半钢，同一串数）
        temper_conflicts = ([] if scoped else
                            _temper_conflicts(out, items, raw_configs, source_text, obj.get(_CONFIG_ANSWERED),
                                              skip_rows=picked_rows))
        # 产品名称从室外往室内写：膜面写明了从室外数第几面、原件把镀膜片排反了的整串倒过来（2026-10-27 比对组组8，
        # 用户拍板「程序按膜面倒」，`sheet_facts.orient_by_faces`）
        _orient_items(out, items, data["requirements"])
        # 膜面原件没写、模型照规则缺省写了「第二面」的：镀膜那一片朝中空层的那一面不是第二面就照产品名称算的写
        # （2026-10-28 比对组组9，`sheet_facts.lowe_face`）
        if _has_requirements_block(layout_key):
            data["requirements"] = _lowe_face_line(out, items, data["requirements"], source_text)
        # 产品名称里有一层程序认不出的（「125R」）：缺漏确认窗里问一句（2026-11-01 比对组组10）
        out.config_asks, out.config_ask_sources = _config_asks(items, raw_configs)
        _temper_asks(out, temper_conflicts, items, raw_configs, data["requirements"])
    if _has_requirements_block(layout_key):
        # 中空那一行里的中空层宽度拿掉（「15Ar铝条」→「铝条」，2026-11-02），跑在程序规则之前：剩下的「铝条」由本厂写法补
        data["requirements"] = _strip_gap_widths(data["requirements"])
    if program_rules or extra_asks:
        # 程序执行的规则（2026-10-09 规则中心，用户拍板「缺省值这类由程序执行」）：原件没写的那几项按本厂写法补并点名，
        # 或者留给缺漏确认窗问人。**跑在固定话术之前**——补的行要落在编号条目末尾，不能排到「此单价含税」后面。
        # 写法整理那一步已经要问人的工序（`extra_asks`）：同名的程序规则这一次不跑、那一问接在后面
        from bll.rules import program

        pre_asked = {str(getattr(a, "name", "") or "").strip() for a in extra_asks}
        rules = [r for r in (program_rules or [])
                 if not (r[1] == "when_missing" and isinstance(r[2], dict)
                         and str(r[2].get("name") or "").strip() in pre_asked)]
        applied = program.apply(rules, data["requirements"], source_text, items, layout_key)
        data["requirements"] = applied.requirements
        out.flags.extend(applied.flags)
        asks = list(applied.asks)
        names = {a.name for a in asks}
        asks.extend(a for a in extra_asks if a.name not in names)
        out.program_asks = asks
        # 问人的那几项里「整行照写」的（参数 `bare`）：人答了之后 `apply_answers` 照它写那一行（它手上只有 data）
        data["program_bare"] = [a.name for a in asks if getattr(a, "bare", False)]
    if _has_requirements_block(layout_key):
        # 中空那一行里程序写得准的两样（2026-10-27 比对组组8）：暖边写「暖边条」、配置里有 Ar 的写「充氩气」
        data["requirements"] = _tidy_insulating(data["requirements"], items, source_text)
        # 中空那一行写了结构胶（原件写的，或者本厂缺省补的「黑色结构胶」）：产品名称的中空层写「(结)」（2026-11-05 用户：
        # 「(结)的规则和员工一样」——比对组组9、组11 员工都照本厂缺省加了；取代 2026-11-01「原件提到结构胶或胶深才写」）
        if _struct_mark_items(items, data["requirements"]):
            # 配置名那道闸先前把模型写的「(结)」当原件没有的去掉了、在说明里记过一句，现在照中空那一行写回去了：那一句不再是真的
            out.flags = _unflag_struct(out.flags)
        # 2026-12-08 照用户拍板写死的两样（原是本厂规则 75 / 76 交给模型的几句，模型常漏）：
        # 原件写了的胶深、U 槽、粘附框由客户提供补进中空那一行；客户自带标只写「打客户自带标」
        data["requirements"] = _insulating_from_source(out, data["requirements"], items, source_text,
                                                       decided_no=decided_no)
        data["requirements"] = _own_mark_line(out, data["requirements"], source_text)
        # 一片夹胶都没有的单子不写「夹层：」那一行（2026-11-02 比对组组10 真跑：模型照规则写了「夹层：PVB透明胶片；」）；
        # 有夹胶的照产品名称写（2026-11-14 用户拍板写死，`_laminate_line`）
        data["requirements"] = _drop_laminate_line(data["requirements"], items, source_text)
        data["requirements"] = _laminate_line(data["requirements"], items, source_text)
        # 图上数出来孔、门夹的：「打孔、开夹见图纸。」那一行由程序写（2026-11-14 用户拍板写死，`_hole_line`）
        data["requirements"] = _hole_line(data["requirements"], obj.get(_DRAWING_COUNTS))
        # 均质那一行照产品名称写（2026-11-01 比对组组10：模型一遍没写、一遍写成「12mm全钢化做均质处理」，8mm 那片漏了）
        data["requirements"] = _heat_soak_line(data["requirements"], items)
        data["requirements"] = _apply_wording(data["requirements"], mode, source=source_text)
        # 同一样不写两遍（2026-11-05 比对组组11，用户：「把程序的逻辑相关的部分写死，比如“不要在加工要求中重复某一要求”」）：
        # 一字不差的行只留一行，同一道工序几行并成一行（`req_assemble.merge_lines`）。跑在最后——程序规则补的、固定话术贴的都算进来
        from bll.formats.req_assemble import merge_lines

        data["requirements"] = "\n".join(merge_lines(str(data["requirements"] or "").splitlines()))
        # 编不编号照本厂「AI 规矩」里「加工要求编不编号」那一条（2026-11-14，`program_more.numbering`；没有那一条照模型写的）
        from bll.rules import program_more

        how = program_more.numbering(program_rules)
        if how:
            data["requirements"] = program_more.apply_numbering(data["requirements"], how)
    # 原件给了价格就由程序算价（2026-10-12，程序规则）：面积、金额只补原件没写的那几格，原件写着的一个不动。
    # 对账单不走这里：它在表里按本厂的最低计费面积写面积与金额的公式，自己就会算（`exports_statement_xls`）
    from bll.formats import price_fill

    by_program = facts is not None and getattr(facts, "has_rows", False)
    if frame_off and not (facts is not None and getattr(facts, "money", None)):
        # 审单里人定了不粘附框（2026-12-12 复核）：副框那几行计费不写、也不照原文按米补（合同原件的钱照原件，不动）
        kept = [ex for ex in extras if not _FRAME_WORD_RE.search(str(ex.get("name") or ""))]
        if len(kept) != len(extras):
            extras[:] = kept
            out.flags.append(FRAME_OFF_SAID)
    elif not (facts is not None and getattr(facts, "money", None)):
        # 模型交的副框行先过一道：没价钱的不列、原文没写成「N 米」的米数不采用、拆开的同一笔钱并成一行（2026-11-02）
        _vet_frame_extras(out, extras, source_text, hints=frame_hints)
    if not frame_off:
        # 副框按米收、原文没写多少米：米数按原文说的 / 图纸上画的那几条边算（2026-10-27 / 11-03），金额接着由 `fill_items` 按米数 × 单价算
        _ensure_frame_extras(out, items, extras, source_text, edges=frame_edges, answered=obj.get(_FRAME_ANSWER),
                             hints=frame_hints)
    if not (facts is not None and getattr(facts, "money", None)):
        # 原件写着「木箱包装300元/个」、模型没交那一行（2026-11-05 比对组组11 真跑三遍里一遍）：照原件补一行，个数留给下面问
        _ensure_box_extras(out, extras, source_text)
        # 个数只认原文写着的：模型替人填的「1 个」、按 1 个算出来的金额清掉，交给下面问（2026-11-24，`_vet_count_extras`）
        _vet_count_extras(obj, extras, source_text)
    # 按个收、没写几个的附加计费（木箱 300 元/个）：名字写成「木箱」，数量在缺漏确认窗里问（2026-11-05 比对组组11）
    _extra_qty_asks(out, extras, extra_rows, answered=obj.get(_EXTRA_ANSWERS))
    out.extra_asks.extend(pending_asks)         # `_extra_qty_asks` 把这份清单重开了一遍：定金那一问接在它后面
    priced_here = _fam(layout_key) not in _PRICED_BY_SHEET
    if priced_here:
        # 原件写的面积和宽 × 高 × 数量对不上：那一行面积、金额空着，缺漏确认窗里问（2026-12-03，`_area_asks`）
        _area_asks(out, items, obj, min_area=_contract_min_area(layout_key))
    priced = (price_fill.fill_items(items, extras, fix_rounded_area=not by_program,
                                    min_area=_contract_min_area(layout_key))
              if priced_here else price_fill.Priced())
    at = len(out.flags)
    if facts is not None and facts.has_rows and facts.money and not obj.get(_NOTES_EDITED):
        # 合同原件上的钱加得平（`sheet_facts._take_money`）：合计、定金取原件，不拿逐片重算。
        # 临时信息改了明细（2026-12-04，`_apply_notes_edits`）就不照它——那份钱是按改之前的明细签的，照逐片算、对不上的问人
        _totals_from_contract(out, data, items, facts)
        _keep_prices_if_they_add_up(out, items, extras, facts, priced)
        if any(it.get("amount") is None for it in items):
            # 逐片没有金额（客户料单本来就不写）：合同那一张照合同原件的价档摆，
            # 逐片挂到明细那一张（`exports_piece_sheet.build_summary_rows`）
            data["contract_items"] = [dict(t) for t in facts.tiers]
    else:
        _totals(out, data, obj, items, extras, source_text=source_text)
    # 算了哪几格说在合计那几句前面（「合计对不上」说的正是这几行加出来的数）
    out.flags[at:at] = priced.said()

    values = {
        "customer": data["customer"],
        "contract_no": data["contract_no"],
        "order_date": data["order_date"],
        "delivery_date": data["delivery_date"],
        "requirements": data["requirements"],
    }
    for key in ("customer_address", "customer_rep", "customer_tel",
                "customer_bank", "customer_bank_account", "customer_tax_no"):
        values[key] = _s(obj.get(key))
    # **空白原版上有几个空就收几个**（2026-09-16）：模板里新加一格、或者这一种单据本来就有
    # 我们没写进代码的格子（订单的「业务经理 / 制单人」就是），照样接得住——
    # 日期那两格仍走 `_date`（切掉模型顺手抄回来的那段表上印好的说明）。
    for key in blank_keys or ():
        if key in values:
            continue
        values[key] = _date(obj.get(key)) if key.endswith("_date") else _s(obj.get(key))
    if mode:
        values["delivery_mode"] = mode
    elif needs_pickup:
        # **这份单据上真有那两个框才说**：对账单上压根没有提货方式，照说一句
        # 「两个框都空着」是对着一份没有那两个框的单据说瞎话（铁律 6）
        # 铁律 12：只说结果（两个框都空着）与原因，「签之前手工勾一个」删了
        out.flags.append("提货方式认不出来（原文写的不是「代办运输」也不是「自提」），"
                         "合同上两个框都空着")

    out.data, out.values, out.ok = data, values, True
    texts = [t for t in (obj.get("texts") or []) if isinstance(t, dict) and t.get("body")]
    # 模型自己写的「说明」（obj["note"]）不上屏（2026-10-15：不说 AI 怎么干的活）
    bits = [f"读出 {len(items)} 行明细"]
    if extras:
        bits.append(f"{len(extras)} 行附加计费")
    if data["requirements"]:
        bits.append(f"加工要求 {len(data['requirements'].splitlines())} 条")
    if texts:
        bits.append(f"另有 {len(texts)} 段文字（付款方式 / 备注这类）随产物附出")
        out.flags.extend(f"{_s(t.get('title')) or '一段文字'}：{_s(t.get('body'))[:60]}" for t in texts[:5])
    out.note = "。".join(bits)


#: 公司名写到「有限」「有限责任」就断了的（2026-11-05 比对组组11：聊天里写「河北佰卓宏飞建筑材料有限 做个订单就行」，
#: 员工合同写「河北佰卓宏飞建筑材料有限公司」）
def _contract_min_area(layout_key: str) -> float:
    """加工承揽合同的最低计费面积（2026-10-23 用户拍板「写公式，照员工的不足 0.5 按 0.5」）：员工合同的面积公式是
    `=MAX(高*宽/1000000,0.5)*数量`，程序算的面积、金额、合计、定金跟它同一个口径（合同上写的就是这条公式，
    `exports_contract_xls`）。数在本厂资料 `statement.min_area_m2`（对账单本来就这么算）；没配就是 0 = 实际面积。
    订单不在射程里（2026-10-12 拍板的「面积按实际面积」照旧）。大合同同一个口径（它的说明第 4 条：产品面积（片）＜0.5㎡按0.5㎡计算）。"""
    if _fam(layout_key) != "contract":
        return 0.0
    try:
        from bll.company import statement_min_area

        return statement_min_area()
    except Exception:  # noqa: BLE001 - 读不出本厂资料就按实际面积
        return 0.0


#: 产品名称照「玻璃配置写全称」那条规则写的版式（规则的版式是「各种单据」：合同、订单、对账单）
_CONFIG_NAME_LAYOUTS = ("contract", "contract_flat", "order", "statement", "statement_plain", "big_contract")


def _canonical_items(out: FormResult, items: list[dict], source_text: str, program_rules=None) -> None:
    """逐片行的产品名称过一遍 `sheet_facts.canonical_config`（就地改）；按本厂缺省补了的说一句。
    本厂缺省 = 这一次挑上的「产品名称没写时」那几条程序规则（`program.config_defaults`）。"""
    from bll.formats.sheet_facts import _defaults, _words_for, canonical_config, source_marks

    defaults = _defaults(program_rules, source_text)
    cache: dict[str, str] = {}
    for it in items:
        cur = str(it.get("product_config") or "")
        if not cur:
            continue
        if cur not in cache:
            got, notes = canonical_config(cur, source_text, temper=defaults.get("temper", ""),
                                          film_color=defaults.get("film_color", ""),
                                          glass_color=defaults.get("glass_color", ""),
                                          words=_words_for(defaults, cur), spell=defaults.get("spell"))
            # 原件写了结构胶 / 透明胶片的 (结) / (透明)（同 `apply_config_names` 那一处；写法整理没跑时这里补上）
            got, _added = source_marks(got, source_text)
            cache[cur] = got
            out.flags.extend(n for n in notes if n not in out.flags)
        it["product_config"] = cache[cur]


#: 审单里人定成「否」的项 → 编号上那一种记号（`glass_no_marks` 的种类）：定了否就拿掉（2026-12-12 复核，`_tidy_glass_nos`）
_DECIDED_NO_MARKS = {"adhesive_frame": "frame", "fly_edge": "fly"}
#: 审单里人定了不粘附框、副框那几行计费拿掉时那一句（结果）
FRAME_OFF_SAID = "审单详情里定了不粘附框，副框那几行计费没写。"


def _tidy_glass_nos(items: list[dict], decided_no) -> str:
    """逐片重拼编号一格（`tidy_glass_no`，带副框的那几片接「/粘附框」），再把审单里人定了不粘附框 / 没有飞边的那一种记号拿掉
    （料单表格、图纸、模型照文件接上的）。回说一句的结果，没拿掉回空串。"""
    for it in items:
        it["glass_no"] = tidy_glass_no(it["glass_no"], frame=bool(it.get("_frame")))
    kinds = [kind for key, kind in _DECIDED_NO_MARKS.items() if key in (decided_no or ())]
    if not kinds:
        return ""
    names = []
    for it in items:
        no = str(it.get("glass_no") or "")
        new = gnm.tidy(no, drop=kinds)
        if new != no:
            it["glass_no"] = new
            names.append(gnm.base_of(new) or no)
    if not names:
        return ""
    shown = "、".join(dict.fromkeys(names[:5])) + ("等" if len(names) > 5 else "")
    marks = "、".join({"frame": "粘附框", "fly": "飞边"}[k] for k in kinds)
    return f"审单详情里定的是没有{marks}，这几片编号上没写：{shown}。"


def tidy_glass_no(no: str, frame: bool = False) -> str:
    """编号一格照规矩重拼：「编号/形状/孔夹/图号/飞边/粘附框」（2026-12-07 用户拍板全部用「/」，判据在 `glass_no_marks`）。
    `frame`：这一片带副框（料单副框那一列有图号），原件没在编号里写也接上「粘附框」。编号下一行的半径（「R1500」）留在最后；
    一样记号都没有的原样回。"""
    return gnm.tidy(no, frame=frame)


def _mark_rows_from_grids(obj, content) -> None:
    """逐片行（模型交回的）对着原件里的表格认（就地改 `obj`）：同一行里有一格正是这一片的编号，这一行别的格子里写着的记号
    由程序接在编号后面（`glass_no_marks.marks_from_text`：异形、几个孔、几个门夹、飞边），写着副框粘接的记成带副框
    （`_frame`，填表那一步接「/粘附框」、算副框米数用）。表格里一格一格是原件原样，不靠模型抄；编号对不上的行不管。

    - 2026-10-27 比对组组8：料单「加工图」那一列每一片都写「副框粘接加工图三 / 七」、三片备注「玻璃带飞边」，模型接上了飞边、没接粘附框。
    - **截图里的表也认**（2026-11-24 翻存档）：比对组组7 的下料单是截图，抄成字之后是一行行「DBL-03|9262|3230|1|29.92|右侧竖向
      单边飞边加涂黑（精磨边）|…」——不在 `content.grids` 里，原先只能靠模型接「飞边」，12 遍里 2 遍没接。抄出来的「|」行同样拆成格子认；
      副框那一样不从抄出来的字里认（图纸清单的图名也常带「副框」两个字）。
    - 2026-12-07 用户：「编号中要加异形、打孔等信息，用/放在编号后面」——原先这里只认飞边与副框，异形、孔、门夹全靠模型，
      而那一条规则在整理里失守了。编号里已经写了孔数的不再接第二份。"""
    if not isinstance(obj, dict):
        return
    items = [r for r in (obj.get("items") or []) if isinstance(r, dict)]
    by_no: dict[str, list[dict]] = {}
    for it in items:
        base = gnm.base_of(str(it.get("glass_no") or ""))
        key = re.sub(r"\s+", "", base).upper()
        if key:
            by_no.setdefault(key, []).append(it)
    if not by_no:
        return

    def size_fits(it: dict, nums: list[float]) -> bool:
        """同一个编号下有几种尺寸时（比对组组3 的 FX-40：带缺口的 926×3332 与 3334×439），这一行的数里得有这一片的高和宽，
        不然把带缺口那一片的「异形」接到了另一片上。这一片没写尺寸、这一行没有数的不比。"""
        h, w = _num(it.get("height_mm")), _num(it.get("width_mm"))
        if h is None or w is None or not nums:
            return True
        return any(abs(n - h) <= 1 for n in nums) and any(abs(n - w) <= 1 for n in nums)

    def apply(cells: list[str], *, frame_ok: bool, radius_col: int | None = None) -> None:
        keys = [re.sub(r"\s+", "", c).upper() for c in cells]
        at = next((j for j, k in enumerate(keys) if k in by_no), None)
        if at is None:
            return
        hit = by_no[keys[at]]
        marks = gnm.marks_from_text(" ".join(cells))
        frame = "粘附框" in marks
        marks = [m for m in marks if m != "粘附框"]
        nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", " ".join(cells))]
        # 这一行写着的弯钢半径（「半径」那一列、备注里的「R=3256」）：接在编号下一行写「R3256」（2026-12-08 规则 33 写死）
        radius = _row_radius([c if j != at else "" for j, c in enumerate(cells)], radius_col)
        for it in hit:
            if not size_fits(it, nums):
                continue
            if frame and frame_ok:
                it["_frame"] = True
            no = str(it.get("glass_no") or "")
            add = [m for m in marks if not gnm.has(no, m)]
            if gnm.has(no, "holes"):
                add = [m for m in add if (gnm.kind_of(m) or ("", ""))[0] != "holes"]
            if radius and not gnm.has(no, "radius") and not _RADIUS_LINE_RE.search(gnm.split(no)[2]):
                add.append(gnm.radius_text(radius))
            if add:
                it["glass_no"] = gnm.tidy(no, add=add)

    for grid in getattr(content, "grids", None) or []:
        rows = grid[1] if isinstance(grid, tuple) and len(grid) == 2 else grid
        col = None
        for row in rows if isinstance(rows, list) else []:
            if isinstance(row, (list, tuple)):
                cells = [str(c or "") for c in row]
                col = _radius_col(cells, col)
                apply(cells, frame_ok=True, radius_col=col)
    col = None
    for line in str(getattr(content, "text", "") or "").splitlines():
        if line.count("|") >= 2:
            cells = [c.strip() for c in line.split("|")]
            col = _radius_col(cells, col)
            apply(cells, frame_ok=False, radius_col=col)


#: 表头上写半径的那一格（「半径」「弯弧半径」「半径(mm)」）
_RADIUS_HEADS = ("半径", "弯弧半径", "弯钢半径", "弯曲半径", "钢化半径")
#: 认表头那一行：写着这几样里的一样就是表头（换了一张表，上一张的半径列作废）
_HEAD_WORDS = ("编号", "玻璃编号", "位置", "标识", "宽", "宽度", "高", "高度", "数量", "片数")
#: 一格里写着的半径（「R=3256」「R3256」；三位数起）、半径那一列里的数（「1500」「R1500」）
_RADIUS_IN_CELL_RE = re.compile(r"(?<![A-Za-z0-9])[Rr]\s*[=＝]\s*(\d{3,}(?:\.\d+)?)|(?<![A-Za-z0-9])R(\d{3,}(?:\.\d+)?)(?![\d.])")
_RADIUS_COL_VALUE_RE = re.compile(r"[Rr]?\s*[=＝]?\s*(\d{3,}(?:\.\d+)?)\s*(?:mm|MM)?")
#: 编号下一行已经写着半径
_RADIUS_LINE_RE = re.compile(r"(?mi)^\s*R\s*[=＝]?\s*\d")


def _radius_col(cells: list[str], col: int | None) -> int | None:
    """这一行是不是表头：有一格写着半径的回那一格的位置；别的表头（编号、宽、高…）回 None（换了一张表）；不是表头回原来的。"""
    names = [re.sub(r"[（(]?(?:mm|MM|毫米)[)）]?$", "", re.sub(r"\s+", "", str(c or ""))) for c in cells]
    for j, name in enumerate(names):
        if name in _RADIUS_HEADS:
            return j
    if any(name in _HEAD_WORDS for name in names):
        return None
    return col


def _row_radius(cells: list[str], col: int | None) -> str:
    """原件表格一行里写着的弯钢半径（只认一个数；几个不一样的不认）：半径那一列的数，或哪一格里写着「R=3256」「R3256」——
    后一种要这一行写着「弯」（正弯、弯钢…）才算：2026-12-08 真跑比对组组9，图纸清单里拱形平板玻璃那一行写着弧边「R3616」，
    被当成弯钢半径接到了编号下面（平板玻璃弧边的半径不是弯钢半径，2026-11-17 那一条）。"""
    found: set[str] = set()
    if col is not None and col < len(cells):
        m = _RADIUS_COL_VALUE_RE.fullmatch(str(cells[col] or "").strip())
        if m:
            found.add(m.group(1))
    if any("弯" in str(c or "") for c in cells):
        for c in cells:
            for m in _RADIUS_IN_CELL_RE.finditer(str(c or "")):
                found.add(m.group(1) or m.group(2))
    return found.pop() if len(found) == 1 else ""


def _drop_unsaid_fly(out: "FormResult", obj, content) -> None:
    """编号后面的「/飞边」原件里得提过飞边（就地改 `obj`）。2026-11-17 真跑：一张现画的异形图，原件一个「飞边」都没写，
    模型照规则里编号的写法给三片异形玻璃各接了「；飞边」（当时的写法）。交给模型的原文（各份文件的字、临时信息、抄出来的字）、并起来之前
    每一份的字、原件的表格里一个「飞边」都没有，就把编号里的拿掉、说一句。只管「提没提过」这一道——提过了，接在哪一片上
    照旧由模型与 `_mark_rows_from_grids` 定；没有原文可查的（整份扫描 PDF 直发、正文空着）不动。"""
    if not isinstance(obj, dict):
        return
    marked = []
    for it in obj.get("items") or []:
        if isinstance(it, dict) and gnm.has(str(it.get("glass_no") or ""), "飞边"):
            marked.append(it)
    if not marked:
        return
    text = str(getattr(content, "text", "") or "")
    if getattr(content, "raw_pdf", None) or not text.strip():
        return
    seen = [text] + [str(getattr(p, "text", "") or "") for p in (getattr(content, "parts", None) or [])]
    for grid in getattr(content, "grids", None) or []:
        rows = grid[1] if isinstance(grid, tuple) and len(grid) == 2 else grid
        for row in rows if isinstance(rows, list) else []:
            if isinstance(row, (list, tuple)):
                seen.extend(str(c or "") for c in row)
    # 抄出来的字常把一个词断在两行里（2026-12-08 真跑比对组组7：截图上「飞」「边」分在两行），去掉空白再找
    if any("飞边" in re.sub(r"\s+", "", s) for s in seen):
        return
    for it in marked:
        it["glass_no"] = gnm.tidy(str(it.get("glass_no") or ""), drop={"飞边"})
    note = f"原件里没有提到飞边，{len(marked)} 行编号后面的「飞边」没有印。"
    if note not in out.flags:
        out.flags.append(note)


_CN_FACE = {1: "一", 2: "二", 3: "三", 4: "四", 5: "五", 6: "六", 7: "七", 8: "八"}
_FACE_WORD_RE = re.compile(r"第\s*([一二三四五六七八]|\d)\s*面")


def _lowe_face_line(out: FormResult, items: list[dict], requirements: str, source_text: str) -> str:
    """加工要求「膜面在室外看第〈几〉面」那一行：原件一个面都没写（模型照规则的缺省写的）、产品名称只有一片镀膜而那一片
    朝中空层的面能算出来（`sheet_facts.lowe_face`）、与行里写的不一样，就换成算出来的那一面并说一句。几种产品算出来
    不一样、原件写了第几面的，一个字不动。写的是「每个单片的外视第2面」（几片都镀膜时的写法）而每种产品都只有一片镀膜的，
    同样换成算出来的那一面（2026-11-17 qwen4-max 照规则缺省套用）。
    **加工要求里一句膜面都没写的，照算出来的那一面补上**（2026-11-14 武清合同：原件只在配置里写了「Low-e」、没有膜系号，模型连
    膜系膜面那一行都没写；规则写明「底单没写才用默认」，三份有 Low-E 的员工合同都写了「膜面在室外看第二面」这一句）：
    已有「膜系…」那一行的接在它后面，没有的另起一行排在开头。只看镀了膜的那几种产品（同一单里的夹胶、白玻不算进来）。"""
    text = str(requirements or "")
    if _FACE_WORD_RE.search(str(source_text or "")):
        return text
    from bll.formats.sheet_facts import _COATING_TOKEN_RE, lowe_face  # noqa: PLC2701 - 同仓，判据只此一份

    coated = [str(it.get("product_config") or "") for it in items
              if _COATING_TOKEN_RE.search(str(it.get("product_config") or ""))]
    faces = {lowe_face(c) for c in coated}
    if len(faces) != 1 or None in faces:
        return text
    want = faces.pop()
    if want not in _CN_FACE:
        return text
    if "膜面" not in text:
        return _add_face_line(out, text, want)
    lines = text.split("\n")
    for k, line in enumerate(lines):
        if "膜面" not in line or "室外" not in line:
            continue
        if "单片" in line or "每片" in line:
            # 「每个单片的外视第2面」是几片都镀膜时的写法；走到这儿说明镀了膜的每种产品都只有一片镀膜、面算得出来（`lowe_face`
            # 几片都镀膜回 None，上面早退了）——这句就是照规则缺省套错了（2026-11-17 换 qwen4-max 真跑：组9 员工写「第四面」、
            # 武清写「第二面」，qwen4-max 两组都写成「每个单片的外视第2面」；qwen3.8-max 不写、由程序补对的那一面）
            m = re.search(r"膜面[^，,；;。]*", line)
            if not m:
                return text
            lines[k] = line[:m.start()] + f"膜面在室外看第{_CN_FACE[want]}面" + line[m.end():]
            out.flags.append(f"膜面写成在室外看第{_CN_FACE[want]}面：原件没写，镀膜那一片朝中空层的是这一面")
            return "\n".join(lines)
        tail = line.split("膜面", 1)[1]
        found = _FACE_WORD_RE.findall(tail)
        if len(found) != 1:
            return text
        raw = found[0]
        have = int(raw) if raw.isdigit() else next((n for n, c in _CN_FACE.items() if c == raw), 0)
        if have == want:
            return text
        new_tail = _FACE_WORD_RE.sub(f"第{_CN_FACE[want]}面", tail, count=1)
        lines[k] = line.split("膜面", 1)[0] + "膜面" + new_tail
        out.flags.append(f"膜面写成在室外看第{_CN_FACE[want]}面：原件没写，镀膜那一片朝中空层的是这一面")
        return "\n".join(lines)
    return text


def _add_face_line(out: FormResult, text: str, face: int) -> str:
    """加工要求里补「膜面在室外看第〈几〉面」（`_lowe_face_line`）：有「膜系…」那一行就接在它后面（「膜系〈号〉，膜面在室外看第二面；」），
    没有就另起一行，排在「项目名称」之后、别的行之前。原有的行一个字不改。"""
    from bll.rules.program import is_coating_line, merge_face

    said = f"膜面在室外看第{_CN_FACE[face]}面"
    lines = text.split("\n") if text else []
    for k, line in enumerate(lines):
        if is_coating_line(line) and not line.strip().startswith("膜面"):
            lines[k] = merge_face(line, said)
            break
    else:
        head = 0
        while head < len(lines) and lines[head].strip().startswith("项目名称"):
            head += 1
        lines.insert(head, f"{said}；")
    out.flags.append(f"膜面写成在室外看第{_CN_FACE[face]}面：原件没写，镀膜那一片朝中空层的是这一面")
    return "\n".join(lines)


def _orient_items(out: FormResult, items: list[dict], requirements: str) -> None:
    """逐片行的产品名称照膜面从室外往室内排（`sheet_facts.orient_by_faces`，就地改）；倒过来的说一句。"""
    from bll.formats.sheet_facts import faces_from_outside, orient_by_faces

    faces = faces_from_outside(requirements)
    if not faces:
        return
    turned: dict[str, str] = {}
    for it in items:
        cur = str(it.get("product_config") or "")
        if not cur:
            continue
        if cur not in turned:
            got, flipped = orient_by_faces(cur, faces)
            turned[cur] = got if flipped else cur
        it["product_config"] = turned[cur]
    said = [new for old, new in turned.items() if new != old]
    if said:
        where = "、".join(f"第{f}面" for f in faces)
        out.flags.append(f"产品名称照膜面（在室外看{where}）从室外往室内排，原件写的先后倒过来了：" + "；".join(said))


#: 中空那一行的「暖边」「暖边铝条」「暖边间隔条」：暖边条不是铝条，写「暖边条」（2026-10-27 比对组组8 员工合同）
_WARM_ITEM_RE = re.compile(r"^(.*?)暖边(?:铝条|间隔条|隔条|条)?$")
#: 配置里的充氩中空层（「12Ar」「16AR」）
_AR_LAYER_RE = re.compile(r"\d+(?:\.\d+)?\s*A[Rr](?![A-Za-z])")
#: 「中空：」那一行里抄进来的整串产品名称：「+」两边都是带厚度的一层（「12mm超白钢化+12Ar」「6+12A+6」）
_CONFIG_IN_LINE_RE = re.compile(r"\d[^+，,；;]*\+\s*\d")


def _fold_item(text: str) -> str:
    """比「中空：」那一行里的一格用：全角半角归一、去掉空白与两头的标点。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or ""))).strip("。.；;，,、")


#: 「中空：」那一行里一格开头的中空层宽度（「15Ar铝条」「12A暖边条」里的「15Ar」「12A」）：宽度写在产品名称里，这一行不写
_GAP_WIDTH_HEAD_RE = re.compile(r"^\s*\d+(?:\.\d+)?\s*(?:Ar|AR|ar|A)(?:\s*[(（]结[)）])?\s*(?=(?:铝条|铝隔条|隔条|间隔条|暖边|铝框))")
#: 「中空：」那一行里只写了中空层宽度的一格（「15Ar」「12A(结)」）
_GAP_WIDTH_ITEM_RE = re.compile(r"^\s*\d+(?:\.\d+)?\s*(?:Ar|AR|ar|A)(?:\s*[(（]结[)）])?\s*$")


def _strip_gap_widths(requirements: str) -> str:
    """「中空：」那一行里的中空层宽度拿掉（2026-11-02 比对组组10 真跑：模型照两种产品写了两行「中空：15Ar铝条，胶深18mm，
    充氩气；」「中空：12Ar铝条，…」，员工合同一行「中空：折弯铝条，黑色结构胶，结构胶深18mm，充氩气；」）：宽度在产品名称里，
    这一行只写铝条、结构胶、充不充气（随包规则「加工要求规则按此顺序」中空那一项；写法整理那一步的 `wording_pass._vet_line`
    只认单独一格的「16Ar」，「15Ar铝条」连着写的认不出）。只写了宽度的那一格整格拿掉（Ar 由 `_tidy_insulating` 写成「充氩气」）；
    「15Ar铝条」剩下「铝条」——规则里〈铝条〉那个空没填，交给程序规则按本厂写法补（`program._bare_placeholder`）。
    跑在程序规则之前；别的行一个字不动。"""
    from bll.rules.program import _INSULATING_LINE, _join_insulating, _split_insulating

    lines = str(requirements or "").splitlines()
    changed = False
    for i, line in enumerate(lines):
        if not _INSULATING_LINE.match(line):
            continue
        head, parts, rest = _split_insulating(line)
        fixed = [_GAP_WIDTH_HEAD_RE.sub("", p) for p in parts if not _GAP_WIDTH_ITEM_RE.match(p)]
        fixed = list(dict.fromkeys(p for p in fixed if p.strip()))
        if fixed != parts and fixed:
            lines[i] = _join_insulating(head, fixed, rest)
            changed = True
    return "\n".join(lines) if changed else str(requirements or "")


#: 夹层 / 夹胶 / 胶片的字样（产品名称或原文里有一处，「夹层：」那一行就可能是对的）
_LAMINATE_SAID_RE = re.compile(r"夹层|夹胶|胶片|PVB|SGP|EVA", re.I)
_LAMINATE_LINE_RE = re.compile(r"^\s*(?:\d+\s*[、.．]\s*)?(?:夹层|夹胶)\s*[：:]")


#: 填表那一份里记图上数出来的孔、门夹（`_apply_drawing_features` 写、`_build` 读）
_DRAWING_COUNTS = "_drawing_counts"
#: 胶片那一层的种类与颜色（「2.28PVB(透明)」「PVB（瓷白）」「1.52SGP」）
_FILM_KIND_COLOR_RE = re.compile(r"(PVB|SGP|EVA)\s*(?:[(（]\s*([^()（）]{1,6}?)\s*[)）])?", re.I)
#: 夹层那一行里说胶片的那一截（照产品名称写的部分，别的——封边这类——留着）
_FILM_SEGMENT_RE = re.compile(r"PVB|SGP|EVA|胶片", re.I)
#: 打孔、开夹那一行（模型写的样子不一：「打孔、开夹见图纸。」「开孔见图纸；」「门夹见图纸」）
_HOLE_LINE_RE = re.compile(r"^\s*(?:\d+\s*[、.．]\s*)?(?:打孔|开孔|钻孔|开夹|门夹)")


def _laminate_films(items: list[dict]) -> list[str] | None:
    """逐片明细里的胶片，写成夹层那一行的样子（「PVB透明胶片」）。几种胶片照出现的先后、写一次。
    有一层胶片认不出种类（只写了「瓷白」、只写了「胶片」「夹胶」）就回 None——那一行交给模型照规则写，程序不猜。"""
    from bll.quote_core.glass_name import layers_of, segment_kind

    out: list[str] = []
    for it in items:
        cfg = str(it.get("product_config") or "").strip()
        if not cfg:
            continue
        films = [p for p in layers_of(cfg) if segment_kind(p) == "film"]
        if not films and _LAMINATE_SAID_RE.search(cfg):
            return None
        for p in films:
            m = _FILM_KIND_COLOR_RE.search(p)
            if not m:
                return None
            name = f"{m.group(1).upper()}{(m.group(2) or '').strip()}胶片"
            if name not in out:
                out.append(name)
    return out


def _insert_by_process(lines: list[str], line: str, rank: float) -> list[str]:
    """照工序先后把一行插进去（`program._ORDER` 的名次；认不出工序的行——包装提货、成品质量、价格——排在它后面）。"""
    from bll.rules import program

    for i, ln in enumerate(lines):
        r = program._line_rank(ln)
        if r is None or r > rank:
            return [*lines[:i], line, *lines[i:]]
    return [*lines, line]


def _laminate_line(requirements: str, items: list[dict], source_text: str = "") -> str:
    """有夹胶的单子，「夹层：」那一行照产品名称写（2026-11-14 用户拍板写死；原先交给规则 38 与模型，
    「2.28PVB(透明)」写「夹层：PVB透明胶片；」）：几种胶片写一次、用「，」隔开；模型写在这一行里的别的要求
    （封边、「单夹胶玻璃封靓边」这类）接在后面照留——**原件里得有那几个字**（去掉开头「单夹胶玻璃」这种叫法再找；
    2026-11-14 真跑：模型照规则骨架里的「〈封边〉」写了一个原件没有的「封边」）。认不出胶片种类的、一片夹胶都没有的一个字不动。"""
    from bll.rules import program

    films = _laminate_films(items)
    if not films:
        return str(requirements or "")
    core = "夹层：" + "，".join(films) + "；"
    lines = str(requirements or "").splitlines()
    for i, ln in enumerate(lines):
        m = _LAMINATE_LINE_RE.match(ln)
        if not m:
            continue
        lead = re.match(r"^\s*(?:\d+\s*[、.．]\s*)?", ln).group(0)
        rest = [s.strip() for s in re.split(r"[；;，,。]", ln[m.end():]) if s.strip()]
        extra = [s for s in rest if not _FILM_SEGMENT_RE.search(s) and _said_in_source(s, source_text)]
        lines[i] = lead + core + "".join(f"{s}；" for s in extra)
        return "\n".join(lines)
    return "\n".join(_insert_by_process(lines, core, program._ORDER.index("夹层")))


def _said_in_source(segment: str, source_text: str) -> bool:
    """这一截（去掉开头「单夹胶玻璃」「夹层中空玻璃」这种叫法）原件里有。没有原文可核的（整份扫描件直发）当有。"""
    src = re.sub(r"\s+", "", str(source_text or ""))
    if not src:
        return True
    core = re.sub(r"\s+", "", re.sub(r"^.{0,12}?玻璃", "", str(segment or "")))
    return bool(core) and core in src


def _hole_line(requirements: str, counts) -> str:
    """图上数出来孔、门夹的（`_apply_drawing_features`），那一行由程序写（2026-11-14 用户拍板写死）：
    孔和门夹都有写「打孔、开夹见图纸。」，只有孔写「打孔见图纸。」，只有门夹写「开夹见图纸。」。孔数、门夹数写在编号与附加计费里，
    这一行不写数。图上一个都没数出来的不动（原件写了开孔、图纸清单里是 0 的，照模型写的）。"""
    from bll.rules import program

    try:
        holes, clamps = (int(x or 0) for x in (counts or (0, 0)))
    except (TypeError, ValueError):
        return str(requirements or "")
    if not (holes or clamps):
        return str(requirements or "")
    want = "打孔、开夹见图纸。" if holes and clamps else ("打孔见图纸。" if holes else "开夹见图纸。")
    lines = str(requirements or "").splitlines()
    kept = [ln for ln in lines if not _HOLE_LINE_RE.match(ln)]
    # 排在钢化后面、彩釉前面（规则「加工要求规则按此顺序」）
    return "\n".join(_insert_by_process(kept, want, program._ORDER.index("彩釉") - 0.5))


def _drop_laminate_line(requirements: str, items: list[dict], source_text: str) -> str:
    """这一单一片夹胶玻璃都没有，「夹层：」那一行拿掉（2026-11-02 比对组组10 真跑一遍：四种中空玻璃，模型照规则 38 写了一行
    「夹层：PVB透明胶片；」）。判据确定：每一行都有产品名称、哪一种都没有胶片 / 夹胶的字样，原文里也一个都没有（只写了胶片颜色的
    「瓷白」那一层也算胶片，`glass_name`）。有一样说不准的（有一行没读出产品名称）一个字不动。"""
    from bll.quote_core.glass_name import parse as parse_name

    configs = [str(it.get("product_config") or "").strip() for it in items]
    if not configs or not all(configs) or _LAMINATE_SAID_RE.search(str(source_text or "")):
        return str(requirements or "")
    for cfg in configs:
        if _LAMINATE_SAID_RE.search(cfg) or parse_name(cfg).films:
            return str(requirements or "")
    lines = str(requirements or "").splitlines()
    kept = [ln for ln in lines if not _LAMINATE_LINE_RE.match(ln)]
    return "\n".join(kept) if len(kept) != len(lines) else str(requirements or "")


def _struct_mark_items(items: list[dict], requirements: str) -> bool:
    """中空那一行写了结构胶，逐片产品名称的中空层写「(结)」（就地改 `items`；已经写了的不动）。回「中空那一行写了结构胶」。
    判据只看最后要印的那一行：结构胶是原件写的还是本厂缺省（程序规则「原件没写结构胶，补黑色结构胶」）补的都一样——
    员工合同就是这么写的（2026-11-05 用户拍板「(结)的规则和员工一样」）。中空那一行说了不用结构胶的不写。"""
    from bll.formats.sheet_facts import mark_structural, structural_said
    from bll.rules.program import _INSULATING_LINE

    line = next((ln for ln in str(requirements or "").splitlines() if _INSULATING_LINE.match(ln)), "")
    if not line or not structural_said(line):
        return False
    for it in items:
        cfg = str(it.get("product_config") or "")
        if cfg:
            it["product_config"] = mark_structural(cfg)
    return True


#: 配置名那道闸（`sheet_facts.apply_config_names`）记的那一句：「玻璃配置「…」：括号里原件没有的「结、透明」去掉了」
_PARENS_DROPPED_RE = re.compile(r"^(玻璃配置「.*」：括号里原件没有的「)(.*)(」去掉了)$")


def _unflag_struct(flags: list[str]) -> list[str]:
    """「(结)」照中空那一行写回去之后，说明里「去掉了「结」」那一句里的「结」拿掉，只剩它一样的整句不要。"""
    kept = []
    for flag in flags:
        m = _PARENS_DROPPED_RE.match(str(flag))
        if m is None:
            kept.append(flag)
            continue
        rest = [x for x in m.group(2).split("、") if x and x != "结"]
        if rest:
            kept.append(m.group(1) + "、".join(rest) + m.group(3))
    return kept


#: 原件里说了充氩气 / 充气的样子；中空那一行里「充氩气」「充气」那一项
_ARGON_SAID_RE = re.compile(r"氩|充气|\d\s*(?:Ar|AR|ar)(?![A-Za-z])")
_ARGON_ITEM_RE = re.compile(r"^(?:充氩气|充氩|充气|氩气)$")


def _said_plainly(rx: re.Pattern, text: str) -> bool:
    """原文里 `rx` 有一处不带否定（匹配到的那一截与紧挨在它前面的两个字里没有「不 / 无 / 免 / 没 / 非」）。"""
    t = str(text or "")
    return any(not re.search(r"[不无免没非]", t[max(0, m.start() - 2):m.end()]) for m in rx.finditer(t))


#: 原件写的胶深（「胶深18mm」「胶深：12」）
_DEPTH_SAID_RE = re.compile(r"胶深\s*[:：]?\s*(\d+(?:\.\d+)?)\s*(?:mm|MM|毫米)?")
#: 原件写了装 U 槽（「装U槽」「U型槽」）；带否定的不算（`_said_plainly`）
_U_SLOT_SAID_RE = re.compile(r"(?:装|带|加|配)?\s*U\s*型?\s*槽")
#: 原件说副框（附框）由客户出：「副框客户提供」「附框我司自带」（下单资料是客户出的，「我司」指客户）、「这副框到时候我给你快递过去」、
#: 「客供副框」。「副框由贵司提供」不算，带否定的不算（`_said_plainly`）
_FRAME_BY_CUSTOMER_RE = re.compile(
    r"[副附]框[^，,。；;\n]{0,12}?(?:客户|甲方|我方|我司|我们|自己)[^，,。；;\n]{0,4}?(?:提供|自带|供|出)"
    r"|[副附]框[^，,。；;\n]{0,12}?(?:客供|甲供|自带|快递|寄过|寄来|发过来|给你)"
    r"|(?:客供|甲供|客户提供|客户自带|我司提供|我方提供)[^，,。；;\n]{0,6}?[副附]框")


def _insulating_from_source(out: FormResult, requirements: str, items: list[dict], source_text: str, *,
                            decided_no=frozenset()) -> str:
    """原件写了的三样由程序补进中空那一行（2026-12-08 规则 76 写死）：胶深（原件只写了一个数时「胶深18mm」，那一格写的
    「胶深18mm（不包含铝隔条）」也收成「胶深18mm」）、装 U 槽（「装U槽见图纸」）、粘附框由客户提供。先后照规则那一行排
    （`program._join_insulating`）。不是中空玻璃、原件没写的不补；没有「中空：」那一行而这一单是中空玻璃的另起一行。
    `decided_no`（2026-12-12 复核）：审单里人定了不装U槽 / 不粘附框的，那一样不补。"""
    from bll.rules.program import _INSULATING_LINE, _join_insulating, _split_insulating, insert_line

    src = str(source_text or "")
    if not src.strip():
        return str(requirements or "")
    depths = {_fmt(float(m.group(1))) for m in _DEPTH_SAID_RE.finditer(src)}
    depth = f"胶深{depths.pop()}mm" if len(depths) == 1 else ""
    u_slot = _said_plainly(_U_SLOT_SAID_RE, src) and "u_channel" not in decided_no
    frame = _said_plainly(_FRAME_BY_CUSTOMER_RE, re.sub(r"\s+", "", src)) and "adhesive_frame" not in decided_no
    if not (depth or u_slot or frame):
        return str(requirements or "")
    lines = str(requirements or "").splitlines()
    at = next((i for i, ln in enumerate(lines) if _INSULATING_LINE.match(ln)), -1)
    if at < 0:
        if not _is_insulated(items):
            return str(requirements or "")
        lines = insert_line("\n".join(lines), "中空", "").splitlines()
        at = next(i for i, ln in enumerate(lines) if _INSULATING_LINE.match(ln))
    head, parts, rest = _split_insulating(lines[at])
    parts = [x for x in parts if x]
    added: list[str] = []
    if depth:
        have = [x for x in parts if "胶深" in x]
        if not have:
            parts.append(depth)
            added.append(depth)
        elif len(have) == 1 and have[0] != depth and _DEPTH_SAID_RE.search(have[0]) \
                and _fmt(float(_DEPTH_SAID_RE.search(have[0]).group(1))) == depth[2:-2]:
            parts[parts.index(have[0])] = depth           # 同一个数，后面挂着的说明拿掉
    if u_slot and not any(re.search(r"U\s*型?\s*槽", x) for x in parts):
        parts.append("装U槽见图纸")
        added.append("装U槽见图纸")
    if frame and not any(re.search(r"[副附]框", x) for x in parts):
        parts.append("粘附框由客户提供")
        added.append("粘附框由客户提供")
    new = _join_insulating(head, parts, rest)
    if new == lines[at]:
        return str(requirements or "")
    lines[at] = new
    if added:
        out.flags.append("中空那一行照原件补了：" + "、".join(added) + "。")
    return "\n".join(lines)


#: 原件说的是客户自己的标（「打客户自带标」「印客户商标」「正标反标」「LOGO」）；「客户标签」「标识」不是
_OWN_MARK_SAID_RE = re.compile(
    r"(?:客户[^，,。；;\n]{0,4}|自带|商|正|反)标(?!签|识|记|准|注)|(?:蒙砂)?(?:油)?印[^，,。；;\n]{0,4}标(?!签|识|记|准|注)"
    r"|LOGO|[Ll]ogo")
_TEMPER_HEAD_RE = re.compile(r"^(\s*(?:\d+\s*[、.．]\s*)?钢化\s*[：:])(.*)$")


def _own_mark_line(out: FormResult, requirements: str, source_text: str) -> str:
    """原件说的是客户自己的标时，钢化那一行的标只写「打客户自带标」（2026-12-08 规则 75 写死）：那个标在第几面、位置、尺寸、颜色、
    网号都不写，弯的方向（正弯 / 反弯）照留。原件同时说了 CCC 标、只说了「正常打标」（本厂的 CCC 标）、或说了不打标的不动。
    没有钢化那一行的补一行「钢化：打客户自带标；」。"""
    from bll.formats.wording_pass import _BEND_WORDS, _CCC_RE, _NEG_MARK_RE, plain_mark_said

    src = str(source_text or "")
    if not src.strip() or _CCC_RE.search(src) or plain_mark_said(src):
        return str(requirements or "")
    if not _OWN_MARK_SAID_RE.search(_NEG_MARK_RE.sub("", src)):
        return str(requirements or "")
    mark = "打客户自带标"
    lines = str(requirements or "").splitlines()
    for k, line in enumerate(lines):
        m = _TEMPER_HEAD_RE.match(line)
        if not m:
            continue
        body = m.group(2).strip().rstrip("；;。. ")
        if _NEG_MARK_RE.search(body):
            return str(requirements or "")
        bends = [w for w in _BEND_WORDS if w in body]
        new = f"{m.group(1)}{'，'.join([*bends, mark])}；"
        if new == line.rstrip():
            return str(requirements or "")
        lines[k] = new
        out.flags.append(f"钢化那一行的标只写「{mark}」：原件说的是客户自己的标。")
        return "\n".join(lines)
    from bll.rules.program import insert_line

    out.flags.append(f"补了一行「钢化：{mark}；」：原件说的是客户自己的标。")
    return insert_line("\n".join(lines), "钢化", mark)


def _tidy_insulating(requirements: str, items: list[dict], source_text: str = "") -> str:
    """中空那一行里程序写得准的两样（2026-10-27 比对组组8：员工写「中空：暖边条，黑色结构胶，充氩气；…」，转出来的是
    「中空：暖边，飞边见图纸；」或「中空：暖边铝条，…」）。
    - 暖边写「暖边条」：「暖边」「暖边铝条」「暖边间隔条」一律换成「暖边条」（前面的颜色留着），规则 38 里那一句同改；
    - 配置里有 Ar 中空层、这一行却没提氩气 / 充气的，补「充氩气」——随包规则 38「Ar 写充氩气」，从配置读得出来，不是猜；
    - 模型写了两行「中空：」、后一行说的前一行都有了（2026-11-02 比对组组10 真跑：「中空：折弯铝条，黑色结构胶，胶深18mm，
      充氩气；」下面又一行「中空：充氩气，胶深18mm；」）：后一行拿掉。后一行有前一行没有的就不动——两行可能说的是两种玻璃，
      并成一行就分不清哪样是哪种的了。
    没有「中空：」那一行的一个字不动（程序规则会另补）。"""
    from bll.rules.program import _INSULATING_LINE, _join_insulating, _split_insulating

    lines = str(requirements or "").splitlines()
    at = next((i for i, ln in enumerate(lines) if _INSULATING_LINE.match(ln)), -1)
    if at < 0:
        return str(requirements or "")
    head, parts, rest = _split_insulating(lines[at])
    changed = False
    # 整串产品名称抄进了这一行（2026-11-17 换 qwen4-max 真跑武清加工图：「中空：折弯铝条，黑色结构胶，12mm超白Low-e弯钢化+12Ar+…
    # +12mm超白弯钢化充氩气，12mm超白Low-e钢化+…充氩气；」）：用「+」连着的、带厚度的那几截拿掉——产品名称在表上有；
    # 跟在后面的「充氩气」由下面照配置补回
    glued = [p for p in parts if _CONFIG_IN_LINE_RE.search(p)]
    if glued:
        parts = [p for p in parts if p not in glued]
        changed = True
    # 「飞边见图纸」用逗号接在铝条、结构胶后面的，挪到分号后面那半句（规则 38：〈铝条〉，〈结构胶〉…；〈飞边见图纸，飞边涂黑〉；）
    fly = [p for p in parts if p.startswith("飞边")]
    if fly and len(fly) < len(parts):
        parts = [p for p in parts if not p.startswith("飞边")]
        rest = "，".join(fly) + "；" + rest if rest else "，".join(fly) + "；"
        changed = True
    for i, part in enumerate(parts):
        m = _WARM_ITEM_RE.match(part)
        if m and part != f"{m.group(1)}暖边条":
            parts[i] = f"{m.group(1)}暖边条"
            changed = True
    ar = any(_AR_LAYER_RE.search(str(it.get("product_config") or "")) for it in items)
    if ar and not any(re.search(r"氩|充气|Ar|AR", p) for p in parts):
        parts.append("充氩气")
        changed = True
    configs = [str(it.get("product_config") or "") for it in items]
    if (not ar and configs and all(configs) and str(source_text or "").strip()
            and not _ARGON_SAID_RE.search(source_text) and any(_ARGON_ITEM_RE.search(p) for p in parts)):
        # 配置里的中空层都是 A（不充气）、原件一个字没提氩气，模型却写了「充氩气」（2026-11-05 比对组组11 真跑：「16A黑铝」，
        # 三遍里一遍写了「充氩气」）：拿掉。「Ar 写充氩气，A 不写」由程序定，不靠模型记得
        parts = [p for p in parts if not _ARGON_ITEM_RE.search(p)]
        changed = True

    def said(items_: list[str], rest_: str) -> list[str]:
        return [_fold_item(x) for x in items_] + [_fold_item(x) for x in re.split(r"[，,、；;]", rest_) if x.strip()]

    have = set(said(parts, rest))

    def covered(x: str) -> bool:
        # 后一行只写了名字（「铝条」「结构胶」）、前一行写了本厂写法（「折弯铝条」「黑色结构胶」）：算前一行有了
        return x in have or any(h != x and h.endswith(x) and not re.search(r"(?:不|无|没有|不用)$", h[:-len(x)])
                                for h in have)

    for i in reversed([j for j, ln in enumerate(lines) if j > at and _INSULATING_LINE.match(ln)]):
        _head, more, more_rest = _split_insulating(lines[i])
        more_said = said([_WARM_ITEM_RE.sub(lambda m_: f"{m_.group(1)}暖边条", x) for x in more], more_rest)
        if more_said and all(covered(x) for x in more_said):
            del lines[i]
            changed = True
    if not changed:
        return str(requirements or "")
    lines[at] = _join_insulating(head, parts, rest)
    return "\n".join(lines)


def _config_asks(items: list[dict], raw_configs: list[str]) -> tuple[list, dict]:
    """产品名称里有一层程序认不出的（`sheet_facts.unreadable_layers`；2026-11-01 比对组组10 下单汇总「…+8超白钢化均质+125R+…」，
    中空层写成了「125R」，员工合同写「12Ar」）：交给缺漏确认窗问一句。**不替人改**——编辑框空着开、下拉里只有印出来的那一份；
    人写了就这一种的每一行都换成人写的（`rebuild`，`_build` 照常补 mm、(结)），留空照印出来的那一份。
    回 ([(键, 中文名, [印出来的那一份])], {键: 填表那一份 JSON 里的几种写法})。"""
    from bll.formats.sheet_facts import unreadable_layers

    asks, sources = [], {}
    for printed in dict.fromkeys(str(it.get("product_config") or "").strip() for it in items):
        if not printed or not unreadable_layers(printed):
            continue
        rows = [i for i, it in enumerate(items) if str(it.get("product_config") or "").strip() == printed]
        key = f"{CONFIG_ASK}{len(asks)}"
        first = gnm.base_of(items[rows[0]].get("glass_no"))
        label = f"产品名称（{first}）" if first else f"产品名称（第 {rows[0] + 1} 行）"
        asks.append((key, label, [printed]))
        sources[key] = sorted({_s(raw_configs[i]) for i in rows if i < len(raw_configs) and _s(raw_configs[i])})
    return asks, sources


def _temper_conflicts(out: FormResult, items: list[dict], raw_configs: list[str], source_text: str,
                      answered=None, skip_rows=()) -> list:
    """同一种玻璃，原文里两处对钢化程度的说法不一样（`temper_said.conflict_of`；2026-11-24 用户拍板「不一样就问」）：
    **先照图纸印**——印出来的不是照图纸的、而图纸说了另一种，这几行换成图纸那一种（只换「钢化 / 半钢化」几个字）；
    两处都不是图纸的照已经印的。回 [(行号…, 几种写法)] 交给 `_temper_asks` 在确认窗里问。
    人在确认窗里定过的那几行（`_CONFIG_ANSWERED`）不再看：照图纸换回去就把人的答案冲掉了。原文是空的（整份 PDF 直发）不看。"""
    if not str(source_text or "").strip():
        return []
    from bll.formats.temper_said import conflict_of

    settled = {str(x).strip() for x in (answered or []) if str(x).strip()}
    names = list(dict.fromkeys(str(it.get("product_config") or "").strip() for it in items))
    found = []
    for printed in names:
        if not printed:
            continue
        rows = [i for i, it in enumerate(items) if str(it.get("product_config") or "").strip() == printed]
        if any(i < len(raw_configs) and _s(raw_configs[i]) in settled for i in rows):
            continue
        if any(i in skip_rows for i in rows):
            continue            # 审单详情里人逐片选过钢化的那几行（2026-12-07，`temper_said.apply_picks`）
        hit = conflict_of(printed, source_text, siblings=[n for n in names if n != printed])
        if hit is None:
            continue
        if hit.default != printed:
            for i in rows:
                items[i]["product_config"] = hit.default
        other = "、".join(dict.fromkeys(f"「{s.text}」" for s in hit.said))
        how = "先照图纸印的" if hit.by_drawing else "印的是"
        out.flags.append(f"钢化程度原文里两处说法不一样（另一处写的是{other}），产品名称{how}「{hit.default}」")
        found.append((rows, list(hit.choices)))
    return found


def _temper_asks(out: FormResult, conflicts: list, items: list[dict], raw_configs: list[str],
                 requirements: str) -> None:
    """`_temper_conflicts` 找出来的那几种：缺漏确认窗里各问一句「产品名称（编号）」，下拉里摆几种写法、第一种是印出来的那一份
    （同「有一层认不出」那一问一条路：人挑了哪一种，这一种的每一行都换成它，`rebuild`）。几种写法照膜面倒过的那一份摆
    （`_orient_items` 在它之后跑过）。这一种已经因为有一层认不出问过的不再问。"""
    if not conflicts:
        return
    from bll.formats.sheet_facts import faces_from_outside, orient_by_faces

    faces = faces_from_outside(requirements)

    def turned(text: str) -> str:
        if not faces:
            return text
        got, flipped = orient_by_faces(text, faces)
        return got if flipped else text

    asks = list(out.config_asks or [])
    sources = dict(out.config_ask_sources or {})
    asked = {src for group in sources.values() for src in group}
    for rows, choices in conflicts:
        srcs = sorted({_s(raw_configs[i]) for i in rows if i < len(raw_configs) and _s(raw_configs[i])})
        if not srcs or any(s in asked for s in srcs):
            continue
        key = f"{CONFIG_ASK}{len(asks)}"
        first = gnm.base_of(items[rows[0]].get("glass_no"))
        label = f"产品名称（{first}）" if first else f"产品名称（第 {rows[0] + 1} 行）"
        asks.append((key, label, list(dict.fromkeys(turned(c) for c in choices))))
        sources[key] = srcs
    out.config_asks, out.config_ask_sources = asks, sources


_HEAT_SOAK_LINE_RE = re.compile(r"^\s*(?:\d+\s*[、.．]\s*)?均质\s*[:：]?")


def _heat_soak_line(requirements: str, items: list[dict]) -> str:
    """加工要求「均质：」那一行照产品名称写（`sheet_facts.heat_soak_text`）：产品名称里有均质的，这一行一定有、写哪一种
    由程序按产品名称写；已经有的换成它（模型写的那一行漏了几片、多写了出曲线图这类）。产品名称里没有均质、或程序写不准的
    （有一种认不出、半钢化均质）一个字不动。"""
    from bll.formats.sheet_facts import heat_soak_text
    from bll.rules import program

    value = heat_soak_text(str(it.get("product_config") or "") for it in items)
    if not value:
        return str(requirements or "")
    want = program.line_text("均质", value)
    lines = str(requirements or "").splitlines()
    at = [i for i, ln in enumerate(lines) if _HEAT_SOAK_LINE_RE.match(ln)]
    if not at:
        return program.insert_line(str(requirements or ""), "均质", value)
    numbered = re.match(r"^\s*(\d+\s*[、.．]\s*)", lines[at[0]])
    lines[at[0]] = (numbered.group(1) if numbered else "") + want
    for i in reversed(at[1:]):
        del lines[i]
    return "\n".join(lines)


#: 逐片面积加起来与合同上的合计面积之间允许的差（㎡）。合同是按价档先把面积留两位再加的，
#: 8 个档最多差 0.04；少一片玻璃至少差零点几平方米，这个数挡得住漏行
_AREA_TOL_M2 = 0.1


# ---------------------------------------------------------------- 原件给了价格就由程序算价（2026-10-12）
# 用户原话：「如果给到了价格信息，则自动计算价格」。口径与算法只在 `bll/formats/price_fill.py` 一处（订货明细那条路
# `ai_convert.to_table` 用同一份）；这里只管接进填单据那一条路、以及合同原件那条路上算出来的要不要印。

#: 自己在表里写公式算面积与金额的版式（对账单两种列位）：程序不替它们补，补了反倒和表里的公式（最低计费面积）对不上
_PRICED_BY_SHEET = ("statement", "statement_plain")


def _keep_prices_if_they_add_up(out: FormResult, items: list, extras: list, facts, priced) -> None:
    """合同原件上的钱加得平、合计取原件那一条路（`_totals_from_contract`）：程序逐行算出来的金额加上附加计费
    **正好等于**合同上的合计才印；差一分也不印、照原件的价档摆，并说清差多少——同接单页那条路
    （`exports_order.collect_order_sheet`，2026-09-28）：逐行印的数加不出客户签过字的合计，比不印糟。"""
    if not priced.amount_rows and not priced.extra_rows:
        return
    total = facts.money.get("total_amount")
    parts = [it.get("amount") for it in items] + [ex.get("amount") for ex in extras]
    if total is not None and parts and all(p is not None for p in parts) \
            and abs(sum(parts) - float(total)) <= 0.005:
        return
    for i in priced.amount_rows:
        items[i]["amount"] = None
    for i in priced.extra_rows:
        extras[i]["amount"] = None
    if total is not None and parts and all(p is not None for p in parts):
        got = round(sum(parts), 2)
        out.flags.append(f"逐行按面积 × 单价算出来加上附加计费是 {_fmt(got)}，合同原件的合计是 {_fmt(total)}，"
                         f"差 {_fmt(round(abs(got - float(total)), 2))}——逐行金额没印，合同那一张照原件的价档摆")
    priced.amount_rows.clear()
    priced.extra_rows.clear()


def _totals_from_contract(out: FormResult, data: dict, items: list, facts) -> None:
    """合计 / 定金 / 余款取**合同原件**（程序读的、价档加附加计费正好等于合计）。

    2026-09-28 由来：冠鲁那一单按价档签的合同写着 622384.45，料单逐行按单价算只到 619914.57
    ——差的是按米 / 按个的附加计费，外加合同把每档面积先留两位再乘价。拿逐片重算哪怕差一分，
    也是改了客户签过字的合同（同 `exports_order.contract_price_items` 的口径）。
    数量照逐片加（原件上的数）；面积印合同上的那个，逐片加出来差得多就说出来（多半是漏行或多行）。
    """
    money = facts.money
    qtys = [it.get("qty") for it in items]
    data["total_qty"] = (int(round(sum(qtys))) if qtys and all(q is not None for q in qtys)
                         else None)
    areas = [it.get("area_m2") for it in items]
    got_area = sum(areas) if areas and all(a is not None for a in areas) else None
    stated_area = money.get("total_area")
    if stated_area is not None and got_area is not None \
            and abs(stated_area - got_area) > _AREA_TOL_M2:
        out.flags.append(f"料单逐片面积加起来是 {_fmt(round(got_area, 4))}，合同上写的合计面积是 "
                         f"{_fmt(stated_area)}，差 {_fmt(round(abs(got_area - stated_area), 4))} ㎡"
                         "（明细可能漏行或多行）——单据上印的是合同原件那个数")
    data["total_area"] = (stated_area if stated_area is not None
                          else (round(got_area, 4) if got_area is not None else None))
    total = money["total_amount"]
    data["total_amount"] = total
    deposit = money.get("deposit")
    # 定金按临时信息、或人在确认窗里定的，压过合同原件（2026-12-04 用户：「临时信息更高权重」）；原件里几处说法不一样、
    # 正在确认窗里问的，空着（`_deposit_asks`）
    override = data.get(_PICKED_DEPOSIT, data.get(_NOTES_DEPOSIT))
    if override is not None:
        if deposit is not None and abs(float(override) - float(deposit)) > 0.005:
            out.flags.append(f"预付定金没照合同原件的 {_fmt(deposit)}，按{'确认窗里定的' if _PICKED_DEPOSIT in data else '临时信息'}"
                             f" {_fmt(override)} 填的。")
        deposit = override
    elif data.get(DEPOSIT_ASKED):
        deposit = None
    if deposit is None:
        data["deposit"] = data["balance"] = None
        if not data.get(DEPOSIT_ASKED):
            out.flags.append("合同原件上没读出预付定金")       # 两格怎么印由渲染那边说（本厂缺省定金，2026-10-20）
    else:
        balance = round(total - float(deposit), 2)
        stated = money.get("balance_due")
        if stated is not None and abs(float(stated) - balance) > 0.005:
            out.flags.append(f"应结算货款对不上：合同原件写的是 {_fmt(stated)}，合计 {_fmt(total)} "
                             f"减去定金 {_fmt(deposit)} 是 {_fmt(balance)}"
                             "——单据上写的是算出来的那个")
        data["deposit"], data["balance"] = float(deposit), balance
    n_extra = len(facts.extras)
    out.flags.append(f"合计金额与预付定金取自合同原件「{facts.contract_file}」："
                     f"{len(facts.tiers)} 个价档" + (f"加 {n_extra} 项附加计费" if n_extra else "")
                     + f"正好加出合同上的合计 {_fmt(total)}，没有拿料单重算")


_SOURCE_NUMBER = re.compile(r"(?<![\d.])\d[\d,]*(?:\.\d+)?")


def _seen_in_source(value: float, source_text: str, tol: float = 0.006) -> bool:
    """这个数原文里印着没有——按数比、不按字比（原件写 21141.536、这里是 21141.536 加出来的 21141.54 也算）。
    只给合计金额用：数量、面积这种小数在原文里到处都有，按数找一定找得到，等于没查。"""
    if not source_text or value is None:
        return False
    for m in _SOURCE_NUMBER.finditer(source_text):
        try:
            n = float(m.group(0).replace(",", ""))
        except ValueError:
            continue
        if abs(n - float(value)) <= tol:
            return True
    return False


def _totals(out: FormResult, data: dict, obj: dict, items: list, extras: list, *, source_text: str = "") -> None:
    """合计**不采信模型**：拿明细自己加一遍，对不上就两个都不采用并说清差多少。

    铁律 2（数字不由 LLM 静默落地）+ 铁律 3（算不出就空着，绝不写 0）。

    **这里的话只说「原文那个数核没核出来」，不说「产物上那一格空不空」**
    （2026-09-18 真跑两份并一张对账单时看到的）：这一层不知道下游是哪种版式。
    合同 / 订单那两条确实会把格子留空，而对账单的合计是渲染那边按最低计费面积**自己算的**
    ——照旧说「这一格空着」，就会出现「提示说合计算不出来，而单据上合计印着 590584.14」
    这种自相矛盾。产物上哪一格空着，由渲染那边自己报（它们本来就报）。
    """
    from bll.formats import price_fill

    for key, src_key, zh in (("total_qty", "total_qty", "数量"),
                             ("total_area", "total_area", "面积"),
                             ("total_amount", "total_amount", "金额")):
        field_name = {"total_qty": "qty", "total_area": "area_m2", "total_amount": "amount"}[key]
        # 程序按尺寸算的那几行，合计照员工的 Excel 那样加没取整的（`price_fill.EXACT_*`，2026-10-16 比对组）
        exact_key = {"total_area": price_fill.EXACT_AREA, "total_amount": price_fill.EXACT_AMOUNT}.get(key)
        parts = [it.get(exact_key) if exact_key and it.get(exact_key) is not None else it.get(field_name)
                 for it in items]
        if key == "total_amount":
            parts += [e.get("amount") for e in extras]
        if not parts:
            # 一行明细都没有：说「有行没读出」是假的，本来就没有行（2026-09-18）
            data[key] = None
            continue
        if any(p is None for p in parts):
            data[key] = None
            # 空着的只是面积要问人的那几行（`_area_asks` 已经说过一句）：不再说成「没读出」
            if any(p is None and not it.get(price_fill.ASKED) for p, it in zip(parts, items)) \
                    or any(p is None for p in parts[len(items):]):
                out.flags.append(f"有行没读出{zh}：原文的合计{zh}核不出来，这一次不采用它")
            continue
        got = sum(parts)
        said = _num(obj.get(src_key))
        if said is not None and abs(said - got) > max(0.01, abs(said) * 0.001) \
                and key == "total_amount" and _seen_in_source(got, source_text):
            # 模型抄错了哪一格当合计（2026-10-16 比对组：委外单小计行「金额 20241.54 附费 900 总额 21141.54」，
            # 模型抄了只算玻璃的那一格），而逐行加出来的这个数**原件上印着**：用逐行加出来的，不算对不上
            said = None
        if said is not None and abs(said - got) > max(0.01, abs(said) * 0.001):
            data[key] = None
            # 模型交回的这个合计在原文里逐字找不到（2026-10-12）：可能是它自己加的，也可能原件只写了大写金额
            # （「玖万叁仟…」）——分不清，所以照旧两个都不采用（给错数比不给数糟），只是不说成「原文写的是」
            unseen = bool(source_text.strip()) and not num_in_text(str(obj.get(src_key)), source_text)
            head = f"读出来的是 {_fmt(said)}（原文里没找到这个数）" if unseen else f"原文写的是 {_fmt(said)}"
            shown = price_fill.money(got) if key == "total_amount" else round(got, 4)
            answered = _num((obj.get(_TOTAL_ANSWERS) or {}).get(key)) if isinstance(obj.get(_TOTAL_ANSWERS), dict) \
                else None
            if answered is not None:
                # 人在确认窗里挑了 / 写了（2026-12-04，`rebuild`）
                data[key] = int(round(answered)) if key == "total_qty" else answered
                continue
            out.flags.append(f"合计{zh}对不上：{head}，"
                             f"逐行加出来是 {_fmt(shown)}"
                             "——两个都没采用")
            # 两个都摆进确认窗、一个都不预选（2026-12-04 用户「所有对不上的不确定的都要问人」；原先两个都不印就完了）
            out.extra_asks.append((TOTAL_ASK + key, f"合计{zh}",
                                   [f"{_fmt(said)}（{'读出来的，原文里没找到' if unseen else '原件写的'}）",
                                    f"{_fmt(shown)}（逐行加的）"]))
        else:
            if key == "total_qty":
                data[key] = int(round(got))
            elif key == "total_amount":
                # 钱留 2 位、五入（同 Excel 的 ROUND；Python 的 round 是银行家舍入）
                data[key] = price_fill.money(got)
            else:
                data[key] = round(got, 4)

    # 定金与余款：**这两格是客户照着付款的数，不能原样采信模型**
    # （2026-09-16 对抗式复核查出的洞：它们此前是 ai_form 里唯一不与合计对账的钱。
    #  真实合同上「预付定金: 0.00  提(送)货前应结算货款： 93395.15」并排写在一行，
    #  串格是最常见的一种读错；串了之后合同纸面上「合计 93395.15 / 定金 19000 /
    #  应结算 93395.15」当着客户的面加不平，而 flags 一个字都不说。
    #  库里那条路（exports_order.collect_order_sheet）恒 balance = 合计 − 定金，永远自洽。）
    deposit, balance = _num(obj.get("deposit")), _num(obj.get("balance"))
    total = data.get("total_amount")
    if total is None:
        # 合计都没写上去，这两个钱更不能单独印——合计空着而余款印着，
        # 比两格都空更容易被当成真数（铁律 3）
        if deposit is not None or balance is not None:
            out.flags.append("原文的合计金额没核出来，预付定金与应结算货款也一并不采用"
                             "——只采用其中一个更容易被当成对过的数")
        data["deposit"] = data["balance"] = None
        return
    if deposit is None:
        if balance is not None:
            out.flags.append("只读出应结算货款、没读出预付定金，两个都没采用"
                             "——缺一个就对不了账")
        data["deposit"] = data["balance"] = None
        return
    got = round(total - deposit, 2)
    if balance is not None and abs(balance - got) > max(0.01, abs(balance) * 0.001):
        out.flags.append(f"应结算货款对不上：原文写的是 {_fmt(balance)}，"
                         f"合计 {_fmt(total)} 减去定金 {_fmt(deposit)} 是 {_fmt(got)}"
                         "——单据上写的是算出来的那个")
    data["deposit"], data["balance"] = deposit, got


def _delivery_mode(text: str) -> str:
    """模型回的提货方式 → `build_values` 认的那三个词。翻不出返回空串，**绝不猜**。

    2026-09-08 那条教训：合同上真有「代办运输」这种写法，静默当成自提，
    会把运输责任印错——正式合同上印错运输责任比空着严重得多。
    翻不出时 `build_values` 自己会把两个勾都留空并报缺项，这里只管别乱翻。
    """
    if not text:
        return ""
    from bll.exports_contract import _DELIVERY_MODES  # noqa: PLC2701 - 同仓，共用同一张表

    if text in _DELIVERY_MODES:
        return text
    # 合同 xls 上印的是「代办运输 / 自提」，而 _DELIVERY_MODES 是大合同那套词
    if "代办" in text or "送货" in text or "运输" in text:
        return "乙方送货"          # = 代办运输，build_values 会在「代办运输」上打勾
    if "自提" in text or "自取" in text:
        return "甲方自提"
    return ""


def _fmt(value) -> str:
    """把数印成人话。**别用 `f"{v:g}"`**——那是 6 位有效数字：99999.99 会印成「100000」、
    122 万会印成「1.23457e+06」（CLAUDE.md 2026-09-15 记过同一个坑）。
    小数最多留三位，整数不拖 `.0`；None 印空串。2026-10-04 起写法收进 `bll/numfmt.fmt_num`。
    """
    from bll.numfmt import fmt_num

    return fmt_num(value, 3)


def _s(value) -> str:
    """模型回的一格 → 干净字符串。**占位话当成没有**（铁律 3）。

    2026-09-23：词表与 `ai_convert._s` 收成一份（`ai_convert.PLACEHOLDERS`）。
    在此之前这里只剥 none/null/n/a，而这条路是往**要签字盖章的单据**上写字的那一条——
    实跑 `_build({"customer": "未提供", "contract_no": "无"})`，那两句占位话原样进了 values，
    `any_export._plan_asks` 看见非空就判「填过了」，缺漏确认窗不问、提示条不说，
    于是「需方：未提供」印上合同。两处各写一份判据，弱的那份在最要命的路上。
    """
    if value is None:
        return ""
    text = str(value).strip()
    return "" if is_placeholder(text) else text


def _date(value) -> str:
    """日期那两格：只留日期本身，把后面括号里的说明切掉。

    2026-09-16 实跑看到的：模板上「交货时间:」后面**本来就印着**
    「（自收到定金之日起）(说明：卸货过程中…)」，而模型把这一串也当成日期的一部分抄了回来，
    于是正式合同上那句话印了两遍。切的是模型多抄的那一份，模板自己那份一个字没动。
    """
    text = _s(value)
    for mark in ("（", "("):
        i = text.find(mark)
        if i > 0:
            text = text[:i]
    # 写法归一（2026-09-18）：原件写「2026.09.16」，厂里三种单据上都写「2026 年 09月 16日」。
    # 提示词里也说了这一条，这里再兜一道——模型偶尔会照抄原件那种写法。
    return _norm_date(text.strip())


def _ask_both(prompt: str, both: bool, *, cfg: dict | None, progress,
              pdf: tuple[str, bytes] | None = None, should_stop=None,
              prompt_b: str | None = None) -> tuple[dict, str, tuple | None, tuple[str, str]]:
    """填表那一次。`both`（跑两遍比一比，2026-10-23，`twice`）时另起一遍、两遍并着跑，墙上时间不变；
    `prompt_b`：另一遍自己抄的字拼成的提示词（图片、扫描件），不给就是同一份。
    另一遍用第二个模型（`twice.second_model`，2026-10-24 用户「正式换成kimi吧」）；整份 PDF 直发时照第一遍的模型
    （kimi-k3 不收 file 段，实测 400）。回 (第一遍的 JSON, 第一遍的错, 另一遍的 (JSON, 错),
    (另一遍实际用的模型, 第二个模型没成的原因))；不跑两遍时第三格是 None。进度只报第一遍的。"""
    if not both:
        obj, err = _ask(prompt, cfg=cfg, progress=progress, pdf=pdf, should_stop=should_stop)
        return obj, err, None, ("", "")
    from concurrent.futures import ThreadPoolExecutor

    from bll.formats import twice

    others = [] if pdf is not None else twice.second_models(cfg)
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="twice") as pool:
        later = pool.submit(_ask_second, prompt_b or prompt, cfg=cfg, pdf=pdf, should_stop=should_stop, models=others)
        obj, err = _ask(prompt, cfg=cfg, progress=progress, pdf=pdf, should_stop=should_stop)
        try:
            second, used = later.result()
        except Exception as exc:  # noqa: BLE001 - 另一遍出错只是没得比，不该让这一次转换失败
            print(f"[ai_form] 第二遍出错: {exc!r}", file=sys.stderr, flush=True)
            second, used = ({}, "第二遍出错了"), (others[0] if others else "", "")
    return obj, err, second, used


def _ask_second(prompt: str, *, cfg: dict | None, pdf, should_stop,
                models: list[str]) -> tuple[tuple[dict, str], tuple[str, str]]:
    """另一遍。按先后试第二个模型（`twice.second_models`：缺省 kimi/kimi-k3.1-pro-highspeed、再 kimi-k3）；都没成
    （报错、截断、没按格式回答，不算按了停止）就照第一遍的模型重跑这一遍——没得比比慢一点糟。模型服务说没开通 /
    没有这个模型的记下来（`twice.mark_unavailable`），本次运行里不再撞。
    回 ((JSON, 错), (实际用的模型, 第二个模型没成的原因——几个都写、分号隔开；都成了是空串))。"""
    from bll.formats import twice

    whys: list[str] = []
    for model in models:
        got = _ask(prompt, cfg=cfg, progress=None, pdf=pdf, should_stop=should_stop, model=model)
        if not got[1] or (should_stop is not None and should_stop()):
            return got, (model, "；".join(whys))
        whys.append(f"{model}：{got[1]}")
        twice.mark_unavailable(model, got[1])
        print(f"[ai_form] 第二遍 {model} 没成：{got[1]}", file=sys.stderr, flush=True)
    if whys:
        print("[ai_form] 第二个模型都没成，照第一遍的模型重跑", file=sys.stderr, flush=True)
    return _ask(prompt, cfg=cfg, progress=None, pdf=pdf, should_stop=should_stop), ("", "；".join(whys))


def _transcribe_both(content: Content, *, cfg: dict | None, progress, should_stop=None):
    """图片、扫描件先抄字（`transcribe_first`），跑两遍时两遍各抄一份、并着跑。回 (第一遍的, 另一遍的或 None)。
    另一遍按先后用第二个模型看图（`twice.second_models(vision=True)`），都没抄出字照第一遍的模型再抄一次；
    还是没抄出字、出了错都只是没得比，回 None。"""
    from concurrent.futures import ThreadPoolExecutor

    from bll.formats import twice

    other_models = twice.second_models(cfg, vision=True)
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="twice") as pool:
        later = pool.submit(_transcribe_second, content, cfg=cfg, should_stop=should_stop, models=other_models)
        first, _said = transcribe_first(content, cfg=cfg, should_stop=should_stop,
                                        progress=(lambda n: progress(n)) if progress is not None else None)
        try:
            other = later.result()
        except Exception as exc:  # noqa: BLE001 - 另一遍出错只是没得比
            print(f"[ai_form] 第二遍抄字出错: {exc!r}", file=sys.stderr, flush=True)
            other = None
    if other is not None and (other is content or not str(getattr(other, "text", "") or "").strip()):
        other = None
    # 两遍抄字里只有一遍说「划掉」的那几行，「划掉」不算（2026-11-03 井字峪S8：红字被抄成划掉、整行被填表丢掉，`row_guard`）
    from bll.formats import row_guard

    first, other = row_guard.reconcile_contents(first, other)
    return first, other


def _transcribe_second(content: Content, *, cfg: dict | None, should_stop, models: list[str]):
    """另一遍抄字：按先后用第二个模型，都没抄出来（`transcribe_first` 原样交回）照第一遍的模型再抄一次。
    模型服务说没开通 / 没有这个模型的记下来（`twice.mark_unavailable`）。"""
    from bll.ai import answer_cache

    # 第二遍抄字的答案缓存键带「第二遍」（`answer_cache.salted`）：整份 PDF 直发那一支第二遍还是同一个模型，不带它就命中第一遍
    # 刚存的那份、两遍一字不差，「跑两遍」白跑（2026-12-18）
    with answer_cache.salted("第二遍"):
        return _transcribe_second_inner(content, cfg=cfg, should_stop=should_stop, models=models)


def _transcribe_second_inner(content: Content, *, cfg: dict | None, should_stop, models: list[str]):
    from bll.formats import twice

    for model in models:
        why: list[str] = []
        other, _said = transcribe_first(content, cfg=cfg, progress=None, should_stop=should_stop, model=model, why=why)
        if other is not content or (should_stop is not None and should_stop()):
            return other
        twice.mark_unavailable(model, "；".join(why))
        print(f"[ai_form] 第二遍看图 {model} 没抄出字", file=sys.stderr, flush=True)
    if models:
        print("[ai_form] 第二个模型都没抄出字，照第一遍的模型再抄", file=sys.stderr, flush=True)
    other, _said = transcribe_first(content, cfg=cfg, progress=None, should_stop=should_stop)
    return other


def _gate_quietly(obj: dict, source_text: str, *, layout, layout_key: str, cfg, rows_by_program: bool) -> dict:
    """跑两遍比之前：一遍交回的 JSON 去掉格子里的手写记号、过一遍落地前核对（`form_check.verify`），回过完的一份副本。
    核对说的话不要（真的那一遍后面照常核、照常说），交进来的那一份一个字不动。"""
    import copy

    from bll.formats.form_check import verify

    got = copy.deepcopy(_strip_cell_marks(obj))
    try:
        from bll.formats.excel_layouts import template_picture

        picture = template_picture(layout) if getattr(layout, "ok", False) else ""
    except Exception:      # noqa: BLE001 - 读不出空白原版只少一条检查
        picture = ""
    try:
        verify(got, source_text, layout_key=layout_key, template=picture, cfg=cfg,
               rows_by_program=rows_by_program, row_reference=None)
    except Exception as exc:  # noqa: BLE001 - 核不了就照原样比，不该让转换失败
        print(f"[ai_form] 跑两遍比之前的核对没成: {exc!r}", file=sys.stderr, flush=True)
    return got


def _twice_header(layout, blank_keys, layout_key: str, *, from_drawing: bool, needs_pickup: bool) -> dict:
    """跑两遍时要比的抬头那几格 → 表上的叫法：空白原版上的空（加工要求那一整段、程序填开单当天的订货时间除外）
    + 提货方式（这份单据上有那两个框、原文不是图纸）、项目名称（有加工要求那一栏的）、预付定金。"""
    from bll.formats.excel_layouts import template_blanks
    from bll.formats.twice import EXTRA_KEYS

    labels = {}
    if layout is not None and getattr(layout, "ok", False):
        labels = {b.key: (b.label or b.key) for b in template_blanks(layout)}
    skip = {"requirements"}
    if _has_requirements_block(layout_key) and _wording().get("order_date_today") is True:
        skip.add("order_date")
    out = {k: labels.get(k, k) for k in (blank_keys or ()) if k not in skip}
    for key, label in EXTRA_KEYS.items():
        if key in out:
            continue
        if key == "delivery_mode" and (from_drawing or not needs_pickup):
            continue
        if key == "project_name" and not _has_requirements_block(layout_key):
            continue
        out[key] = label
    return out


def _messages(prompt: str, pdf: tuple[str, bytes] | None) -> list[dict]:
    """填表那一次发出去的消息。复查让它接着改时原样再发一遍（同一份原件、同一份规矩）。"""
    from bll.ai.llm_client import attach_pdf

    messages = [{"role": "user", "content": prompt}]
    if pdf is not None:
        messages = attach_pdf(messages, pdf[0], pdf[1])
    return messages


def _ask(prompt: str, *, cfg: dict | None, progress,
         pdf: tuple[str, bytes] | None = None, should_stop=None, model: str = "") -> tuple[dict, str]:
    """问文本模型。`pdf` 非空时把**整份 PDF** 挂上去让平台自己 OCR
    （走 text 段——vision 段实测拒收 PDF）。`model`：换用的模型名（跑两遍的第二遍），空串 = `_text_model()`。"""
    from bll.ai.llm_client import LlmError, chat, extract_json_object

    received: list[str] = []

    def _cb(piece: str) -> None:
        received.append(piece)
        if progress is not None:
            progress(sum(len(x) for x in received))

    messages = _messages(prompt, pdf)
    try:
        result = chat(messages, cfg=cfg, json_mode=True,
                      temperature=0.0, stream_cb=_cb, model=model or _text_model(),
                      thinking=_thinking(), should_stop=should_stop)
    except LlmError as exc:
        return {}, str(exc)
    if result.stopped:
        return {}, "已停下来了，这一次没有出文件。"
    if result.truncated:
        # **被平台按长度截断 ≠ 模型没按格式回答**（2026-09-23）：半截 JSON 解不出来，
        # 原先一律打「请再试一次」，而重试不可能好转——同一份原件在同一处断。
        print(f"[ai_form] 输出被截断: {len(result.content)} 字", file=sys.stderr, flush=True)
        return {}, result.truncated_note
    obj = extract_json_object(result.content)
    if not isinstance(obj, dict):
        print(f"[ai_form] 模型输出不是 JSON: {result.content[:300]!r}", file=sys.stderr, flush=True)
        return {}, "模型这次没有按格式回答。"          # 铁律 12：不接「请再试一次」
    return obj, ""
