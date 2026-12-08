"""填厂里那几种单据之前，逐格核查模型回的那份 JSON。**只清格、只说话，绝不改数。**

由来（2026-09-23 用户：「现在转格式功能会存在规则太多，qwen3.8 忘记规则的情况，该如何解决？」）
——查下来最要紧的不是「记不住」，是**这条路上一道确定性校验都没有**，所以任何一条被忘掉，
后果都一样：静默印进要签字盖章的单据。实跑复现（真值来自 samples 里青岛沐鑫那一单）：
给 `_build` 一行 `6451 × 1782 × 2 片`，模型回 `area_m2=11.4957 / amount=8047.00`
（真值 22.9914 / 16093.98），而且**自洽**（逐行之和等于它给的合计），于是
`_totals` 那道唯一的算术闸门放行、`out.ok` 为真、flags 里关于钱一个字都没有，
这两个数原样写进 `exports_piece_sheet` 的合同格子。

全仓 `check_numbers` 的调用方在 `ai_convert` / `custom_form` / `drawing_brief` 都有，
**`ai_form` 零命中**——出签章单据的这一条反而是唯一没有的。这个模块补的就是它。

四条硬口径，别改松
------------------
① **只清那一格，不清整行，更不改数**。算得出正确值也不写回去（铁律 2：数字不由 LLM
   静默落地；而「程序算一个填进去」与「模型编一个填进去」在人眼里一样看不出来）。
   处置与 `_totals` 同族：对不上就两个都不采用、那一格空着、并说清差多少。
② **回原文查与算术是互为替补的，不是都要**。`w / h / qty / unit_price` 推不出来，
   必须在原文里找得到；`area_m2 / amount` **算得平就放行**——真实下单资料常常只给
   宽高数量，面积本来就该由模型算，一律要求「在原文里」会把对的值误清。
③ **没有原文时，能算的照算，不能查的如实说**。整份扫描 PDF 直发那条 `content.text` 是空的
   ——2026-09-23 第一版在这里整趟早退、一格不查，而 samples 里三份真 PDF 有**两份**走这条路
   （回传合同扫描件、下单资料），其中一份正是本模块开头举的那个例子的出处：**最要命的那条路上
   反而一道闸门都没有**。现在算术那两条照跑（面积 = 高 × 宽 × 数量、金额 = 面积 × 单价，
   一个字的原文都不需要），① 那段与提货方式 / 行数整条跳过——原文是空的，
   `num_in_text` 必然返回 False，跑下去是把正确的宽高数量单价全清掉。跳了要**改口**，
   别再说「每一格都没法核对」（那在改完之后是反向的假话）。
   图片走过 `transcribe_first` 之后，原文是模型自己抄的那份字，回查变成拿模型的输出
   查模型的输出——2026-10-15 起这件事不再写成一句话（用户：不讲 AI 怎么干的活），只在这里记着。
④ **行数只报不改**。留档记着模型在 75 行的真实料单上读回 73 行，而漏掉的那两行里
   每个数都回查得到、每行都算得平——逐格查对「漏抄」的覆盖率是结构性的零。
   所以另数一遍原文，只说一句「原文看着有 N 行，交回 M 行」，一格都不动。

判据一律复用现成的那一份：`ai_convert.num_in_text`（`check_numbers` 的老家）、
`ai_convert.is_placeholder`、对账单的最低计费面积 `exports_statement_xls.piece_area`。
参数在 `config/formats.yaml` 的 `verify` 段，**代码层有同样缺省**——厂里机器上那份 yaml
是装机那天铺的、之后覆盖安装原样保留，新增的段一行都读不到（这个坑本仓踩过六次）。

纯 bll、零 Qt、不打模型、不落库。

2026-10-11 说明句只说发生了什么与为什么（铁律 12，用户「新人不看转换之后那一大段话」）：
「请对着原件核」「签之前手工勾一个」「在确认窗里填」「请对着原件数一遍」这类教人下一步的半句全删，
清了几格、少了几行、哪一格空着这些事实一个不少；「要注意的：」前缀也去掉（any_export 摆出来时自己会加，原先印两遍）。

2026-10-15 用户：界面上不说 AI 怎么干的活、不留提醒（铁律 12 延伸）——这几句话不再上屏（`any_export.render_plan`
只说一句结果），只进回执；讲模型的那几处改成不提模型（「模型只交回 N 行」→「只交回 N 行」），
「原文是模型从图上抄下来的」那一句与 `from_model_text` 参数删了。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from bll.config import load_formats_config
from bll.formats.ai_convert import is_placeholder, num_in_text
from bll.numfmt import fmt_num, parse_num

#: `config/formats.yaml` 的 `verify` 段读不到时的缺省
DEFAULTS = {
    "enabled": True,
    #: 面积 / 金额算得平的相对容差（0.02 = 2%）。绝对下限见 `_ABS_FLOOR`
    "tol": 0.02,
    #: 行数只报不改：原文比模型多这么多行才提（少于它多半是数漏了，不值得刷屏）
    "row_margin": 2,
    #: 行数这一条本身的开关
    "row_count": True,
    #: 项目名称以这几个字结尾的不是项目名（2026-10-23 比对组组1：手写单上「天津工地」，模型填成了项目名称，员工空着；
    #: 用户拍板「程序拦两样写错的」）。说的是送到哪个工地，不是工程叫什么
    "not_project_suffixes": ["工地"],
    #: 项目名称照文件名抄来时带着的尾巴：后面的日期（「_20260919」）与这几个说「这是份什么文件」的字去掉
    #: （2026-11-24 翻存档：比对组组3 的文件叫「西安miumiu客供玻璃尺寸_20260919.pdf」，26 遍里项目名称出过
    #: 「西安miumiu」「西安miumiu客供玻璃」「…客供玻璃尺寸」「…客供玻璃尺寸_20260919」四种，员工写「西安miumiu」；
    #: 组10 员工把「…西玻璃下单汇总」写成「…西玻璃」）。规则 34 本来就写着「去掉下单汇总、料单这类字」，模型照不照做看运气
    #: 「客供玻璃」「客供」说的是这批玻璃由客户提供，不是工程名（同日用户拍板：组3 写「西安miumiu」，和员工那份一致）。
    #: 光秃秃的「玻璃」不在里面——组10 员工写「…二层西玻璃」，那两个字留着
    "project_tail_words": ["客供玻璃", "客供", "下单汇总", "下单表", "下单", "料单", "订单", "清单", "明细", "汇总", "尺寸",
                           "加工图", "图纸"],
    #: 整个项目名称就是这几个词之一的不是项目名（2026-11-24：组4 有一份文件叫「玻璃幕墙.xlsx」，15 遍里 1 遍被填成了
    #: 项目名称，员工那份没有项目名称）。说的是这是哪一类东西，不是工程叫什么
    "not_project_names": ["玻璃幕墙", "幕墙玻璃", "玻璃", "幕墙", "门窗", "玻璃门窗", "玻璃尺寸", "玻璃清单"],
    #: 聊天记录里的发言人不是需方（2026-10-24 比对组组3：微信聊天截图抄成字之后，两遍模型都把发言人「肖文」填成需方，
    #: 员工那份需方空着；公司库规则 34 写了「发言人不是需方」，10-23 收紧过一次照样填）。判据：需方那几个字在原文里
    #: **只**在发言人的位置出现过——一行的开头、后面紧跟时间或冒号、或整行就是这个名字、或前面带「@」——别处一次都没有。
    #: 清掉之后那一格由缺漏确认窗问人（铁律 3：空着比印错好）
    "speaker_not_customer": True,
    #: 名字里带这几个字样的像一家单位的名字，就算只在发言人位置出现也不清（企业微信的显示名可能就是公司全称）。
    #: **2026-11-24 用户拍板收紧**（「都清掉，确认窗里问」）：原先的词表里还有「玻璃」「门窗」「幕墙」这类行业字，
    #: 微信昵称「邱爽~超大超厚板玻璃」因此被当成可能的需方留着，24 遍里 2 遍印进了合同的需方；现在只认说得出是一家单位的那几个字，
    #: 而且带「~」「@」「_」这类昵称符号的一律不算单位名。原来那一格 `company_words` 不再读（已装机器的 formats.yaml 里
    #: 抄着老的长词表，沿用它这次收紧就白做了）
    "entity_words": ["公司", "有限", "集团", "厂", "店", "中心", "合作社", "商行"],
    #: 需方只是几个字的简称、原文里从没单独当过一方的名字——只在文件名上、或者「友玻的同事…」这种话里出现过（比对组组8：
    #: 「1026友玻.xlsx」「261027友玻-大辛山水-….dwg」，14 遍里 1 遍把「友玻」填成了需方，员工写的全称原件里没有）：
    #: 清掉、确认窗里问。多长以内才算简称（0 = 不查）
    "short_customer_max_chars": 6,
    #: 需方像「地区 + 姓名」的散户写法（2026-10-25 用户「遇到这个格式的输入时自动问用户这是不是客户名称」）：值照旧，
    #: 缺漏确认窗里多问一格（`VerifyReport.asks`，名字摆在下拉里）。判据 `bll/store/customer_match.walkin_pattern`
    "walkin_customer_ask": True,
}

#: 相对容差之外的绝对下限：小数点后第三位的进位差不该报
_ABS_FLOOR = 0.01

#: 一行「看着像逐片明细」的判据：至少这么多个数字
_ROW_MIN_NUMS = 4

_NUM_TOKEN = re.compile(r"\d+(?:[.,]\d+)*")

#: 逐片那几格里，**推不出来、必须在原文里找得到**的
_MUST_BE_IN_SOURCE = ("width_mm", "height_mm", "qty", "unit_price")
#: 清掉了的那几格记在这一行的这个键上：{格名: 模型原来写的}（2026-12-04 用户「所有对不上的不确定的都要问人」——
#: 原先清掉就只在提示条上说一句；`ai_form._cleared_asks` 照它在缺漏确认窗里问，模型写的那个摆在下拉里、不预选）
CLEARED = "_cleared"

#: 中文名，说人话用
_ZH = {"width_mm": "宽", "height_mm": "高", "qty": "数量",
       "unit_price": "单价", "area_m2": "面积", "amount": "金额"}


@dataclass
class VerifyReport:
    """这一趟查了什么、清了什么。`checked=False` = 根本没查（要说出来，别让人以为查过了）。"""

    checked: bool = False
    why_not: str = ""
    cleared: int = 0
    flags: list[str] = field(default_factory=list)
    #: 真比过的格子数（`CheckTally` 那条教训：零条发现不等于对上了）
    compared: int = 0
    #: 要在缺漏确认窗里**多问**的几格（2026-10-25）：[(键, 中文名, [可选的值…])]——值没清、照样填着，只是问人一句。
    #: 第一种：需方像「地区 + 姓名」的散户写法，那个名字摆在下拉里（`_check_walkin`）
    asks: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.checked and not self.cleared


def load_params(cfg: dict | None = None) -> dict:
    """`verify` 段逐项覆盖缺省。不传 cfg 就现读 formats.yaml（铁律 4）。"""
    if cfg is None:
        try:
            cfg = load_formats_config() or {}
        except Exception:  # noqa: BLE001 - 配置坏了按缺省走，别让转换整个跑不起来
            cfg = {}
    section = (cfg or {}).get("verify")
    out = dict(DEFAULTS)
    if isinstance(section, dict):
        for key in DEFAULTS:
            if section.get(key) is not None:
                out[key] = section[key]
    out["enabled"] = bool(out["enabled"])
    out["row_count"] = bool(out["row_count"])
    raw = out["not_project_suffixes"]
    out["not_project_suffixes"] = ([str(x).strip() for x in raw if str(x).strip()]
                                   if isinstance(raw, (list, tuple)) else list(DEFAULTS["not_project_suffixes"]))
    for key in ("project_tail_words", "not_project_names"):
        raw = out[key]
        out[key] = ([str(x).strip() for x in raw if str(x).strip()]
                    if isinstance(raw, (list, tuple)) else list(DEFAULTS[key]))
    out["speaker_not_customer"] = bool(out["speaker_not_customer"])
    out["walkin_customer_ask"] = bool(out["walkin_customer_ask"])
    raw = out["entity_words"]
    out["entity_words"] = ([str(x).strip() for x in raw if str(x).strip()]
                           if isinstance(raw, (list, tuple)) else list(DEFAULTS["entity_words"]))
    try:
        out["short_customer_max_chars"] = max(0, int(out["short_customer_max_chars"]))
    except (TypeError, ValueError):
        out["short_customer_max_chars"] = DEFAULTS["short_customer_max_chars"]
    try:
        out["tol"] = max(0.0, float(out["tol"]))
    except (TypeError, ValueError):
        out["tol"] = DEFAULTS["tol"]
    try:
        out["row_margin"] = max(1, int(out["row_margin"]))
    except (TypeError, ValueError):
        out["row_margin"] = DEFAULTS["row_margin"]
    return out


def _num(value):
    """读成数，读不出 None。与 `ai_form._num` 同一份判据：`bll/numfmt.parse_num`（2026-10-04 收成一份）。"""
    return parse_num(value)


def _close(a: float, b: float, tol: float) -> bool:
    """算得平吗。相对容差 + 一个绝对下限（小数点后的进位差不该报）。"""
    return abs(a - b) <= max(_ABS_FLOOR, abs(b) * tol)


def _fmt(value) -> str:
    """说人话用的数字写法。同 `ai_form._fmt`：小数留三位、整数不拖 `.0`
    （科学计数法不是人话，铁律 6）。写法本身是 `bll/numfmt.fmt_num` 那一份；读不成数的原样印。"""
    num = _num(value)
    if num is None:
        return str(value)
    return fmt_num(num, 3)


def source_row_count(source_text: str) -> int:
    """原文里看着像逐片明细的行有几行。**只用来报一个差值，不做任何裁决。**

    判据故意粗：一行里有 `_ROW_MIN_NUMS` 个以上的数字就算一行。真实料单一行是
    「编号 宽 高 数量 面积 单价 金额」，数字远不止四个；而抬头、条款、落款那些行没有。
    宁可少数几行（那样就不提醒），也不要多数（那样是凭空说模型漏抄）。

    **空白不同、内容相同的行只算一次**（2026-09-28 真跑查出）：文字版 PDF 的每一行明细在
    交给模型的原文里出现两遍——纯文字一遍（空格隔开）、版面划表一遍（制表符隔开），
    原先按原样比，两遍都算，金昌达真 3 行被数成 13 行。代价是料单里真写了两遍的同一行
    也只算一次（少数，不会凭空报漏）。这个数现在只用来决定「要不要提醒去数」，不报给人看。
    """
    seen: set[str] = set()
    for line in (source_text or "").splitlines():
        key = " ".join(line.split())
        if key and key not in seen and len(_NUM_TOKEN.findall(key)) >= _ROW_MIN_NUMS:
            seen.add(key)
    return len(seen)


def _charge_areas(h, w, q) -> list[float]:
    """这一行的面积**可能的正确值**：按实际算、按对账单最低计费（本厂资料配的那个面积）算。

    两个都收：合同 / 订单按实际面积，对账单按最低计费口径（`exports_statement_xls.piece_area`
    那一份，最低计费面积是本厂自己的规矩，2026-09-28 起在本厂资料里配；没配就只有实际面积）。
    模型给的数对上任一个就放行——这里的活是抓编造，不是替人选口径。
    """
    if h is None or w is None or q is None:
        return []
    out = [h * w * q / 1_000_000.0]
    try:
        from bll.exports_statement_xls import piece_area

        got = piece_area(h, w, q)
        if got is not None:
            out.append(float(got))
    except Exception:  # noqa: BLE001 - 取不到那份口径就只按实际面积比，不该让核查崩
        pass
    return out


def _stale_amount(amount: float, area, want, price: float, prices: list, tol: float) -> bool:
    """这一行的金额对不上「面积 × 这一行的单价」，却正好等于「面积 × 另一行的单价」。"""
    bases = ([area] if area is not None else []) + list(want or [])
    if not bases or any(_close(amount, b * price, tol) for b in bases):
        return False
    others = {p for p in prices if p is not None and not _close(p, price, 0.0001)}
    return any(_close(amount, b * p, tol) for b in bases for p in others)


#: 报价单上并排两列价的叫法（2026-10-19 比对组组5：「合同单价」与「客户价格」）：原文里有这样的表头，
#: 单价乘面积对不上金额、而原文里另一个数正好对得上时，单价换成那个数（用户拍板 5A：取合同单价那一列）
_TWO_PRICE_HEADS = ("合同单价", "客户价格", "客户价", "客户单价")
_PRICE_TOKEN_RE = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)(?![\d.])")


def _other_price_in_source(amount: float, area: float, price: float, source: str, tol: float):
    """原文里哪个数乘这一行的面积正好等于金额（且不是这一行的单价）。恰好一个才回它，否则 None。"""
    found = set()
    for m in _PRICE_TOKEN_RE.finditer(source):
        try:
            p = float(m.group(1))
        except ValueError:
            continue
        if p <= 0 or _close(p, price, 0.0001):
            continue
        if _close(amount, area * p, tol):
            found.add(p)
    return found.pop() if len(found) == 1 else None


def _check_items(obj: dict, source: str, tol: float, rep: VerifyReport, *,
                 has_source: bool = True) -> None:
    """逐片那几格。**只清那一格，不丢整行**（丢整行等于替人删了一片玻璃）。

    `has_source=False`（整份扫描 PDF 直发，手上没有可回查的原文）时**只跑算术那两段**：
    面积 = 高 × 宽 × 数量、金额 = 面积 × 单价，这两条一个字的原文都不需要。
    ① 那段（宽 / 高 / 数量 / 单价必须在原文里）**必须整条跳过**——原文是空的，
    `num_in_text` 必然返回 False，跑下去会把正确的宽高数量单价四格全清掉（实跑验证过）。
    """
    prices = [_num(raw.get("unit_price")) for raw in obj.get("items") or [] if isinstance(raw, dict)]
    two_price_sheet = has_source and any(w in source for w in _TWO_PRICE_HEADS)
    for i, raw in enumerate(obj.get("items") or [], start=1):
        if not isinstance(raw, dict):
            continue
        # ① 推不出来的那几格：必须在原文里逐字找得到（没有原文时整条跳过，见 docstring）
        for key in (_MUST_BE_IN_SOURCE if has_source else ()):
            text = str(raw.get(key) or "").strip()
            if not text or is_placeholder(text):
                continue
            rep.compared += 1
            if not num_in_text(text, source):
                raw[key] = None
                raw.setdefault(CLEARED, {})[key] = text
                rep.cleared += 1
                rep.flags.append(
                    f"第 {i} 行的{_ZH[key]}「{text}」在原文里找不到，这一格空着了"
                    "——它是抄来的不是算来的，原文里没有就不能填")
        h, w, q = _num(raw.get("height_mm")), _num(raw.get("width_mm")), _num(raw.get("qty"))
        # ② 面积：在原文里，或者算得平
        area_text = str(raw.get("area_m2") or "").strip()
        area = _num(area_text)
        want = _charge_areas(h, w, q)
        if area is not None:
            rep.compared += 1
            if not num_in_text(area_text, source):
                if not want:
                    pass        # 宽高数量缺一样，算不出来就没法判它对不对，留着
                elif not any(_close(area, x, tol) for x in want):
                    raw["area_m2"] = None
                    rep.cleared += 1
                    rep.flags.append(
                        f"第 {i} 行的面积 {_fmt(area)} 原文里没有，按这一行的宽高数量算出来是"
                        f" {_fmt(want[0])}，对不上，这一格空着了")
                    area = None
        # ③ 金额：在原文里，或者 面积 × 单价 算得平
        amount_text = str(raw.get("amount") or "").strip()
        amount = _num(amount_text)
        price = _num(raw.get("unit_price"))
        if amount is not None:
            rep.compared += 1
            base = area if area is not None else (want[0] if want else None)
            if not num_in_text(amount_text, source):
                if base is None or price is None:
                    pass        # 算不出来就不判
                elif not _close(amount, base * price, tol):
                    raw["amount"] = None
                    rep.cleared += 1
                    rep.flags.append(
                        f"第 {i} 行的金额 {_fmt(amount)} 原文里没有，按面积 × 单价算出来是"
                        f" {_fmt(base * price)}，对不上，这一格空着了")
            elif (two_price_sheet and base is not None and price is not None
                  and not _close(amount, base * price, tol)
                  and (other := _other_price_in_source(amount, base, price, source, tol)) is not None):
                # 报价单上「合同单价」「客户价格」两列并排，模型挑了另一列（2026-10-19 比对组组5：23 片的单价取了客户价格，
                # 金额却是照合同单价算的、在原文里）：单价换成乘面积正好等于金额的那个数（用户拍板 5A）
                raw["unit_price"] = _fmt(other)
                rep.flags.append(f"第 {i} 行的单价「{_fmt(price)}」乘面积对不上金额 {_fmt(amount)}，"
                                 f"原文里对得上的是「{_fmt(other)}」，单价按它改了（报价单两列价取合同单价那一列）")
            elif base is not None and price is not None and _stale_amount(amount, area, want, price, prices, tol):
                # 原文里有这个数，可它是按**别的单价**算的（2026-10-16 比对组组4：改单之后这一片的单价从 130 改成 80，
                # 模型把旧金额 875.65 照抄了，875.65 在原件里——原先「在原文里就放行」）。只认「正好等于面积 × 另一行的单价」
                # 这一种，最低计费面积那种（同一个单价、面积不同）照旧放行
                raw["amount"] = None
                rep.cleared += 1
                rep.flags.append(f"第 {i} 行的金额 {_fmt(amount)} 是按别的单价算的，和这一行的单价对不上，这一格空着了")


def _bare(value: str) -> str:
    import unicodedata

    return "".join(unicodedata.normalize("NFKC", str(value or "")).split())


def same_place(a: str, b: str) -> bool:
    """两个地址是不是同一处：去空白、全角半角归一之后相等、一个包着另一个，或者前面 7 个字以上一样且那一截写到了市 / 县 / 区
    （「河北省沧州市青县开发区」对本厂资料的「河北省沧州市青县经济开发区北区」）。两边都要有字。"""
    x, y = _bare(a), _bare(b)
    if not x or not y:
        return False
    if x == y or x in y or y in x:
        return True
    n = 0
    for p, q in zip(x, y):
        if p != q:
            break
        n += 1
    return n >= 7 and any(ch in x[:n] for ch in "市县区")


def own_address() -> str:
    """本厂资料里的地址（读不出回空串）。"""
    from bll import company

    try:
        return str(company.value_of("address") or "").strip()
    except Exception:  # noqa: BLE001 - 本厂资料读不出只是少一道拦截
        return ""


def _check_not_self(obj: dict, rep: VerifyReport) -> None:
    """**需方不会是本厂自己**（2026-10-16 比对组：两份委外单一起转，模型把抬头「委外单位：本厂」当成了需方，
    合同上「需方」印的是供方的名字）。本厂全称读本厂资料，只认整个名字相同（去掉空白、全角半角一样）——
    名字里带着本厂字号的兄弟公司不是本厂，照旧。不用原文，整份扫描件直接交给模型时也查。
    **需方地址也不会是本厂的地址**（2026-10-19 比对组组6：委外订货单抬头「委外单位：本厂 地址电话：河北省沧州市青县开发区…」，
    模型把它填进了需方地址，印在合同右边需方的落款上）——照本厂资料里的地址认（`same_place`）。"""
    from bll import company

    text = str(obj.get("customer") or "").strip()
    try:
        own = company.value_of("name")
    except Exception:  # noqa: BLE001 - 本厂资料读不出只是少一道拦截
        own = ""
    if text and not is_placeholder(text) and own and _bare(text) == _bare(own):
        rep.compared += 1
        obj["customer"] = None
        rep.cleared += 1
        rep.flags.append(f"需方「{text}」是本厂自己，这一格空着了")
    addr = str(obj.get("customer_address") or "").strip()
    if addr and not is_placeholder(addr) and same_place(addr, own_address()):
        rep.compared += 1
        obj["customer_address"] = None
        rep.cleared += 1
        rep.flags.append(f"需方地址「{addr}」是本厂的地址，这一格空着了")


#: 文件名后面的日期：「_20260919」「-260919」「 2026.09.19」。
#: 六位数得真是一个年月日（月 01～12、日 01～31），而且前面不贴着字母数字（2026-11-29：大公司单据上项目名称后面带着
#: 对方的项目编号「…幕墙(某某装饰)TTYG2505001」，原先把末尾六位「505001」当日期切掉，印成「…TTYG2」）
_PROJECT_DATE_TAIL_RE = re.compile(
    r"[\s_\-－—–·.]*(?<![0-9A-Za-z])(?:(?:20)?\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])"
    r"|20\d{2}[.\-/]\d{1,2}[.\-/]\d{1,2})$")
_PROJECT_TRIM = " \t_-－—–·."
#: 文件名、表格标题里的批次（「第一批」「第2批」）：它和跟在后面的立面、部位（「东立面，下沉庭院」）都不是项目名称
#: （2026-12-08 写死，原是锦绣前程规则「需方和项目名称怎么认（本厂）」里的一句；2026-11-14 天津武清那一单用户拍板去掉）
_PROJECT_BATCH_RE = re.compile(r"[\s_\-－—–·.，,、]*第\s*[一二三四五六七八九十百零〇两\d]+\s*批.*$")


def trim_project_name(text: str, tails: list[str]) -> str:
    """项目名称去掉照文件名抄来的尾巴（日期、`project_tail_words`、批次连同后面的立面部位）；整个名字就是一个尾巴词的不动。"""
    out = str(text or "").strip()
    batch = _PROJECT_BATCH_RE.sub("", out).rstrip(_PROJECT_TRIM)
    if batch:
        out = batch
    prev = None
    while out and out != prev:
        prev = out
        cut = _PROJECT_DATE_TAIL_RE.sub("", out).rstrip(_PROJECT_TRIM)
        if cut:
            out = cut
        for word in tails:
            if word and out.endswith(word) and len(out) > len(word):
                out = out[:-len(word)].rstrip(_PROJECT_TRIM)
                break
    return out


def _check_project(obj: dict, suffixes: list[str], rep: VerifyReport, *, tails: list[str] | None = None,
                   generic: list[str] | None = None) -> None:
    """项目名称：以「工地」这类字结尾的不是项目名（`not_project_suffixes`），清掉；照文件名抄来的尾巴去掉
    （`project_tail_words`）；整个名字只是一个类别词的（`not_project_names`）清掉。不用原文，整份扫描件直发时也查。"""
    text = str(obj.get("project_name") or "").strip()
    if not text or is_placeholder(text):
        return
    rep.compared += 1
    if suffixes and any(text.endswith(word) for word in suffixes):
        obj["project_name"] = None
        rep.cleared += 1
        rep.flags.append(f"项目名称「{text}」说的是送到哪儿，不是项目名，这一格空着了")
        return
    trimmed = trim_project_name(text, tails or [])
    fold = lambda s: re.sub(r"\s+", "", str(s or ""))  # noqa: E731
    if generic and fold(trimmed) in {fold(g) for g in generic}:
        obj["project_name"] = None
        rep.cleared += 1
        rep.flags.append(f"项目名称「{text}」说的是哪一类东西，不是项目名，这一格空着了")
        return
    if trimmed and trimmed != text:
        obj["project_name"] = trimmed
        rep.flags.append(f"项目名称「{text}」后面那一截是文件名带的，写成「{trimmed}」")


#: 抄出来的聊天记录里，发言人那一行名字**后面**长什么样：紧跟时间（「2026年10月12日 04:30」「23:25」「昨天」）、
#: 冒号（「肖文：西安miumiu…pdf」是引用别人发的文件），或者就到行尾（名字独占一行）
_SPEAKER_AFTER_RE = re.compile(
    r"^[ \t　]*(?:[：:]|\d{4}[ \t　]*[年./-]|\d{1,2}[ \t　]*月[ \t　]*\d{1,2}[ \t　]*日?|\d{1,2}[:：]\d{2}"
    r"|上午|下午|凌晨|中午|晚上|昨天|今天|前天|星期|周[一二三四五六日天]|$)")
#: 名字**前面**只许是空白，或一个时间（有的截图把时间排在名字前头）
_SPEAKER_BEFORE_RE = re.compile(r"^[ \t　]*(?:\d{1,2}[:：]\d{2}[ \t　]*)?$")


#: 昵称里才有的符号（「邱爽~超大超厚板玻璃」「A_老王玻璃店」）：带着它的不是一家单位的名字
_NICK_RE = re.compile(r"[~～@#_|｜]")


def speaker_only(name: str, source: str, entity_words=()) -> bool:
    """`name` 在原文里**只**在发言人的位置出现过（至少出现一次）：一行的开头、后面紧跟时间或冒号或就到行尾，
    或者前面带「@」（在叫谁）。别处出现过一次就不算——那是这一单的内容，不是谁在说话。
    名字像一家单位（带 `entity_words` 里的字、又不带昵称符号）的不算：企业微信的显示名可能就是公司全称。"""
    name = str(name or "").strip()
    if not name or (not _NICK_RE.search(name) and any(w and w in name for w in entity_words)):
        return False
    text = str(source or "")
    found = False
    start = 0
    while True:
        i = text.find(name, start)
        if i < 0:
            break
        found = True
        before, after = text[:i], text[i + len(name):]
        head = before[before.rfind("\n") + 1:]          # 这一行里名字前面的东西
        tail = after.split("\n", 1)[0]                   # 这一行里名字后面的东西
        mentioned = head.rstrip().endswith("@")
        spoken = _SPEAKER_BEFORE_RE.match(head) is not None and _SPEAKER_AFTER_RE.match(tail) is not None
        if not (mentioned or spoken):
            return False
        start = i + len(name)
    return found


def _check_speaker(obj: dict, source: str, params: dict, rep: VerifyReport) -> None:
    """**需方不会是聊天记录里的发言人**（2026-10-24，见 `DEFAULTS["speaker_not_customer"]`）。只清这一格、不编别的；
    清了由缺漏确认窗问人。名字原文里一次都没出现（红章上的需方）这里不管，留给别的闸与确认窗。"""
    if not params.get("speaker_not_customer"):
        return
    text = str(obj.get("customer") or "").strip()
    if not text or is_placeholder(text):
        return
    rep.compared += 1
    if speaker_only(text, source, params.get("entity_words") or ()):
        obj["customer"] = None
        rep.cleared += 1
        rep.flags.append(f"需方「{text}」在原文里只是聊天的发言人，这一格空着了")
        return
    if named_only_in_passing(text, source, params.get("entity_words") or (), params.get("short_customer_max_chars") or 0):
        obj["customer"] = None
        rep.cleared += 1
        rep.flags.append(f"需方「{text}」只是个简称（原文里只在文件名上、或别的话里带到过），不是单位的全称，这一格空着了")


#: 几份文件并起来时每一份前面那一行（`content.read_contents` 写的）：【第 N 份 / 共 M 份：文件名】
_PART_NAME_RE = re.compile(r"【第\s*\d+\s*份\s*/\s*共\s*\d+\s*份：([^】\n]+)】")


#: 原文里提到的文件名（「261027友玻-大辛山水-加工图1.dwg」）：不算在说这一方的名字
_FILE_MENTION_RE = re.compile(
    r"[^\s【】（）()：:、，,；;]+\.(?:xlsx?|dwg|dxf|pdf|png|jpe?g|bmp|docx?|wps|txt|csv|zip|rar|7z)(?![A-Za-z0-9])", re.I)
#: 一个名字两边是这些（或者是行首行尾、数字）才算单独写着：「不含运费。胡荣广」「保定代丽 138…」「需方：友玻」
_NAME_EDGES = frozenset(" \t\u3000，,。.；;：:、!！?？()（）【】[]「」『』\"'“”‘’|/\\-—~·*")


def named_only_in_passing(name: str, source: str, entity_words=(), max_chars: int = 6) -> bool:
    """`name` 是几个字的简称（不带 `entity_words`、不超过 `max_chars` 个字），原文里出现过、却**从没单独当过一方的名字**：
    只在文件名上（每一份的抬头、话里提到的「….dwg」）、说到「文件名」的那几行、或者夹在一句话当中（「友玻的同事，你给也对一下图纸」）。
    单独写着的——两边是标点、空白、行首行尾或数字（「不含运费。胡荣广」「保定代丽 138…」「需方：友玻」）——不归这一条：
    聊天里报价后面跟着的人名就是需方。夹在一个带单位字样的全称里的（「山东友玻节能玻璃有限公司」）也不归这一条——原件里有全称，
    不是「只有个简称」。原文里一次都没出现过的同样不归这一条（章上的字、别处来的说不准）。"""
    name = str(name or "").strip()
    text = str(source or "")
    if not name or not max_chars or len(name) > max_chars or any(w and w in name for w in entity_words):
        return False
    if name not in text:
        return False
    files = [m.group(1).strip() for m in _PART_NAME_RE.finditer(text)]
    cuts = sorted({c for f in files for c in (f, f.rsplit(".", 1)[0]) if c}, key=len, reverse=True)
    for line in text.splitlines():
        if "文件名" in line:
            continue
        line = _FILE_MENTION_RE.sub(" ", line)
        for cut in cuts:
            line = line.replace(cut, " ")
        start = 0
        while True:
            k = line.find(name, start)
            if k < 0:
                break
            before = line[k - 1] if k else " "
            after = line[k + len(name)] if k + len(name) < len(line) else " "
            if (before in _NAME_EDGES or before.isdigit()) and (after in _NAME_EDGES or after.isdigit()):
                return False
            a, b = k, k + len(name)
            while a > 0 and line[a - 1] not in _NAME_EDGES:
                a -= 1
            while b < len(line) and line[b] not in _NAME_EDGES:
                b += 1
            if any(w and w in line[a:b] for w in entity_words):
                return False
            start = k + 1
    return True


#: 临时信息那一份在原文里的标题（`content.read_contents` 并进来时写的「【第 N 份 / 共 M 份：临时信息】」）
_NOTES_TITLE = "：临时信息】"


def _check_walkin(obj: dict, source: str, params: dict, rep: VerifyReport) -> None:
    """**需方像「地区 + 姓名」的散户写法就问一句**（2026-10-25，见 `DEFAULTS["walkin_customer_ask"]`）。值不清、不改
    （「保定代丽」在聊天单上常常就是需方），只在 `rep.asks` 里登记一格：缺漏确认窗里「需方」那一格摆出来、那个名字在下拉里，
    人点一下认了、或者改成别的；人在临时信息里自己写过的名字不问（那是人定的）。判据在 `customer_match.walkin_pattern`。"""
    if not params.get("walkin_customer_ask"):
        return
    text = str(obj.get("customer") or "").strip()
    if not text or is_placeholder(text):
        return
    from bll.store import customer_match

    place, person = customer_match.walkin_pattern(text, customer_match.load_params())
    if not place:
        return
    i = source.rfind(_NOTES_TITLE)
    if i >= 0 and text in source[i:]:
        return
    rep.compared += 1
    rep.asks.append(("customer", "需方", [text]))
    rep.flags.append(f"需方「{text}」像是「地区 + 姓名」的散户写法（{place} + {person}），在确认窗里问一句")


def _check_identity(obj: dict, source: str, template: str, rep: VerifyReport) -> None:
    """身份那几格。

    - 合同号**不再查**（2026-10-23 只用订单号）：模板上「合同号」那一格印这一单的订单号、由程序填，
      模型不再给这一格（原先这里要它在原文里逐字出现，编一个出来最凶）。
    - **需方 / 项目名称只查「照抄了空白模板上印着的字」**：判据是「在模板里、而且不在原文里」，
      两个条件都要。只查前者会把「需方恰好和表上印的某几个字相同」误清；
      而需方常常只写在红章上、规矩里还有一张章上字样到全称的对照表，
      要求它在原文里逐字出现必然误清（那条留给缺漏确认窗去问人）。
    """
    if not template:
        return
    for key, zh in (("customer", "需方"), ("project_name", "项目名称")):
        text = str(obj.get(key) or "").strip()
        if not text or is_placeholder(text) or len(text) < 4:
            continue
        rep.compared += 1
        if text in template and text not in source:
            obj[key] = None
            rep.cleared += 1
            rep.flags.append(
                f"{zh}「{text}」是空白表上本来就印着的字、原文里没有，这一格空着了"
                "——那是表上的固定文字，不是这一单的内容")


#: 原文里出现这几个词才算「提过谁拉货」。**与随程序发的必守规则「提货方式只在原文明确说了才回答」那一条认的词同一份**
#: （`config/prompt_knowledge_rules.md` 的 fmt-delivery-mode）：规则教模型认「出厂价」「运送至」，这里不认的话
#: 模型照规则填了也会被当成没依据清掉——2026-10-16 比对组第一组「含税含运送至天津」、第三组「含税出厂价」就是这么空的，
#: 而人工合同一份勾了代办运输、一份勾了自提。
DELIVERY_WORDS = ("提货", "自提", "自取", "送货", "代办", "运输", "配送", "物流",
                  "运送", "送至", "送到", "运至", "运费", "含运", "出厂价", "工厂交货", "装柜", "回厂")
#: 「出厂价」与跟在价钱后面的「出厂」（「350元一平方出厂」，2026-10-19 比对组组7 聊天记录）都是出厂价 = 自提；
#: 「出厂日期」「出厂检验」「出厂合格证」这类不算
EXWORKS_RE = re.compile(r"出厂价|(?:元|价|平方|平米|㎡|M2|m2)[^，。；;,\n]{0,6}?出厂(?!日|检|标|合格|证|前|后|时|家|设)")


def says_exworks(text: str | None) -> bool:
    """原文说了出厂价（= 自提）没有：「含税出厂价」「350元一平方出厂」。"""
    return bool(EXWORKS_RE.search(re.sub(r"\s+", "", str(text or ""))))


#: 「回厂」：送回下单那一家的工厂（「玻璃做好回厂」「回厂」）；「不回厂」「回厂家」不算
BACK_TO_FACTORY_RE = re.compile(r"(?<![不没别无])回厂(?!家)")


def says_back_to_factory(text: str | None) -> bool:
    """原文说了「回厂」没有（= 提货方式代办运输，2026-12-08 从本厂规则写死）。"""
    return bool(BACK_TO_FACTORY_RE.search(re.sub(r"\s+", "", str(text or ""))))


#: 不算「说了送货」的两种字面（2026-10-21 比对组订单组1，2026-10-23 挪到这里两道闸共用）：单子上印着一格空的「送货地址：」、
#: 报价写「不含运费」「不含运输」。「含运」「含运费」是说价钱里包了运费、要送，照旧算。**按原文的行认**，别先去掉空白再认
#: （去掉换行「送货地址：」就接上了下一行的字，认不出是空着的——2026-10-23 订单组1 真跑两遍都写了「送货」就是这么来的）
NOT_SHIPPING_RE = re.compile(r"送货地址\s*[:：][ \t　]*(?=$|\n|\|)|不含运[费输]?", re.MULTILINE)
#: 说了谁拉货的两类词（`DELIVERY_WORDS` 分开）：送货那一类、自提那一类。
#: 「回厂」= 送回下单那一家的工厂、本厂代办运输（2026-12-08 写死，原是本厂规则「送货地点与提货方式」那一句，`says_back_to_factory`）
_SHIP_WORDS = ("送货", "代办", "运输", "配送", "物流", "运送", "送至", "送到", "运至", "运费", "含运", "回厂")
_PICKUP_WORDS = ("提货", "自提", "自取", "出厂价", "工厂交货", "装柜")


def ships_said(source: str | None) -> bool:
    """原文说了送货没有（去掉空着的「送货地址：」与「不含运费」之后，送货那一类词还在）。"""
    text = NOT_SHIPPING_RE.sub("", str(source or ""))
    return any(word in text for word in _SHIP_WORDS)


def pickup_said(source: str | None) -> bool:
    """原文说了自提没有（自提那一类词，或出厂价——含「350元一平方出厂」）。"""
    text = str(source or "")
    return any(word in text for word in _PICKUP_WORDS) or says_exworks(text)


def _mode_side(mode: str) -> str:
    """模型交回的提货方式是哪一边：pickup / ship / 空（认不出）。"""
    if re.search(r"自提|自取|提货|出厂|装柜", mode):
        return "pickup"
    if re.search(r"送|运|代办|物流|配送", mode):
        return "ship"
    return ""


def _check_delivery(obj: dict, source: str, rep: VerifyReport) -> None:
    """提货方式：原文里一个提货词都没提过，模型给的那个勾就没有依据。

    这是把 2026-09-22「原文来自图纸就不采信」那条**从图纸推广成通则**——当时的理由
    （「正式合同上印错运输责任比空着严重得多」）与原文是不是图纸无关。
    **勾的是哪一边，原文就得说了那一边**（2026-10-23 用户拍板「空标签与不含运费」）：模型勾送货 / 代办运输而原文只有
    空着的「送货地址：」「不含运费」、或只说了自提，不采信；勾自提而原文只说了送货，同样不采信。
    """
    mode = str(obj.get("delivery_mode") or "").strip()
    if not mode or is_placeholder(mode):
        return
    rep.compared += 1
    side = _mode_side(mode)
    if side == "ship" and ships_said(source):
        return
    if side == "pickup" and pickup_said(source):
        return
    if not side and (any(word in NOT_SHIPPING_RE.sub("", source) for word in DELIVERY_WORDS)
                     or says_exworks(source)):
        return
    obj["delivery_mode"] = None
    rep.cleared += 1
    if side and (ships_said(source) or pickup_said(source)):
        rep.flags.append(
            f"提货方式「{mode}」与原文说的对不上，不采信——合同上两个框都空着")
        return
    rep.flags.append(
        f"提货方式「{mode}」原文里一个字都没提过，不采信——合同上两个框都空着")


def verify(obj: dict, source_text: str, *, layout_key: str = "", template: str = "",
           cfg: dict | None = None,
           rows_by_program: bool = False, row_reference: int | None = None) -> VerifyReport:
    """核查模型回的那份 JSON。**原地改 `obj`**（把查不过的格子清成 None），返回这一趟的说明。

    `source_text`：交给模型看的那份原文。空 = 整份 PDF 直发那条路，一格都查不了。
    `template`：这份单据空白原版印出来的样子（`excel_layouts.template_picture`），
        用来认「照抄了表上印着的字」。取不到就跳过那一条。
    `rows_by_program`：逐片明细由程序直接从 Excel 读（`sheet_facts`），不看模型的——行数提醒不报。
    `row_reference`：原件逐片明细有几行，**程序直接从表体读出来的**（厂里合同 PDF，
        `sheet_facts.pdf_row_reference`）。给了就拿它比、报具体数；不给就只凭粗数提醒去数一遍，
        **不报数**（2026-09-28 真跑：粗数在两份真单据上都数多了，金昌达真 3 行说 13 行）。

    **跑在 `_build` 之前、只看模型原样回的东西**：这样 `_apply_wording` / `_norm_date` /
    `_lead_delivery` / `_delivery_mode` 那几样程序自己补出来的东西天然在射程之外，
    不需要维护一张白名单，也不会出现「data 里清了、values 里还在」的两处不一致。
    """
    params = load_params(cfg)
    rep = VerifyReport()
    if not params["enabled"]:
        rep.why_not = ("config/formats.yaml 的 verify 段把「落地前逐格核查」关掉了，"
                       "这一次填的每一格都没有核对过。")
        rep.flags.append(rep.why_not)
        return rep
    source = str(source_text or "")
    has_source = bool(source.strip())
    _check_not_self(obj, rep)
    _check_project(obj, params["not_project_suffixes"], rep, tails=params["project_tail_words"],
                   generic=params["not_project_names"])
    if not has_source:
        # **整份扫描 PDF 直发：没有可回查的原文，但算术那两条照跑**（2026-09-23 复核抓出来的）。
        # 原先这里整趟早退、一格不查，而 samples 里三份真 PDF 有**两份**走这条路
        # （回传合同扫描件、下单资料），其中一份正是这道闸门要拦的那个例子的出处
        # ——于是最要命的那条路上反而一道闸门都没有。
        # 面积 = 高 × 宽 × 数量、金额 = 面积 × 单价，这两条不需要原文；别的几条需要，跳过。
        rep.checked = True
        rep.why_not = ("没有可回查的原文：面积与金额按每一行的宽高数量算过一遍，"
                       "宽 / 高 / 数量 / 单价、提货方式这几样没法回原文核对。")
        rep.flags.append(rep.why_not)
        _check_items(obj, source, float(params["tol"]), rep, has_source=False)
        if rep.cleared:
            rep.flags.insert(0, f"落地前逐格核对：{rep.cleared} 格没通过，已经空着。")
        return rep

    rep.checked = True
    _check_identity(obj, source, template, rep)
    _check_speaker(obj, source, params, rep)
    _check_walkin(obj, source, params, rep)
    _check_delivery(obj, source, rep)
    _check_items(obj, source, float(params["tol"]), rep)

    if params["row_count"] and not rows_by_program:
        # **只报不改**：这一条抓的是「漏抄」，逐格查对它的覆盖率是零
        items = [r for r in (obj.get("items") or []) if isinstance(r, dict)]
        n_model = len(items)
        if row_reference:
            if row_reference > n_model:
                rep.flags.append(
                    f"原件表体里逐片明细有 {row_reference} 行（程序直接从表体读的），"
                    f"只交回 {n_model} 行，少了 {row_reference - n_model} 行（没有改动任何一格）")
        else:
            n_src = source_row_count(source)
            if n_src and n_src - n_model >= int(params["row_margin"]):
                # **不报原件的行数**：这个数是按「一行里有几个数字」粗数的，日期、账号、备注
                # 这类行也会被数进去（2026-09-28 真跑：金昌达真 3 行数成 13 行、冠鲁真 75 行
                # 数成 100 行）。报一个假数会让人以为模型经常漏行，真漏了的反而被淹掉。
                rep.flags.append(
                    f"交回 {n_model} 行逐片明细，原件里看着可能比这多——程序数不准原件到底"
                    "有几行（原件不是能直接读的表格），没有改动任何一格")

    if rep.cleared:
        rep.flags.insert(0, f"落地前逐格核对：{rep.cleared} 格没通过，已经空着。")
    return rep
