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
   一个字的原文都不需要），① 那段与合同号 / 提货方式 / 行数整条跳过——原文是空的，
   `num_in_text` 必然返回 False，跑下去是把正确的宽高数量单价全清掉。跳了要**改口**，
   别再说「每一格都没法核对」（那在改完之后是反向的假话）。
   图片走过 `transcribe_first` 之后，原文是模型自己抄的那份字，回查变成拿模型的输出
   查模型的输出——那一条只说一句，不假装查过（同本仓「零条发现不等于对上了」那一族）。
④ **行数只报不改**。留档记着模型在 75 行的真实料单上读回 73 行，而漏掉的那两行里
   每个数都回查得到、每行都算得平——逐格查对「漏抄」的覆盖率是结构性的零。
   所以另数一遍原文，只说一句「原文看着有 N 行，交回 M 行」，一格都不动。

判据一律复用现成的那一份：`ai_convert.num_in_text`（`check_numbers` 的老家）、
`ai_convert.is_placeholder`、对账单的最低计费面积 `exports_statement_xls.piece_area`。
参数在 `config/formats.yaml` 的 `verify` 段，**代码层有同样缺省**——厂里机器上那份 yaml
是装机那天铺的、之后覆盖安装原样保留，新增的段一行都读不到（这个坑本仓踩过六次）。

纯 bll、零 Qt、不打模型、不落库。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from bll.config import load_formats_config
from bll.formats.ai_convert import is_placeholder, num_in_text

#: `config/formats.yaml` 的 `verify` 段读不到时的缺省
DEFAULTS = {
    "enabled": True,
    #: 面积 / 金额算得平的相对容差（0.02 = 2%）。绝对下限见 `_ABS_FLOOR`
    "tol": 0.02,
    #: 行数只报不改：原文比模型多这么多行才提（少于它多半是数漏了，不值得刷屏）
    "row_margin": 2,
    #: 行数这一条本身的开关
    "row_count": True,
}

#: 相对容差之外的绝对下限：小数点后第三位的进位差不该报
_ABS_FLOOR = 0.01

#: 一行「看着像逐片明细」的判据：至少这么多个数字
_ROW_MIN_NUMS = 4

_NUM_TOKEN = re.compile(r"\d+(?:[.,]\d+)*")

#: 逐片那几格里，**推不出来、必须在原文里找得到**的
_MUST_BE_IN_SOURCE = ("width_mm", "height_mm", "qty", "unit_price")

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
    """读成数，读不出 None。与 `ai_form._num` 同口径（去千分位逗号）。"""
    s = str(value if value is not None else "").replace(",", "").replace("，", "").strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _close(a: float, b: float, tol: float) -> bool:
    """算得平吗。相对容差 + 一个绝对下限（小数点后的进位差不该报）。"""
    return abs(a - b) <= max(_ABS_FLOOR, abs(b) * tol)


def _fmt(value) -> str:
    """说人话用的数字写法。同 `ai_form._fmt`：小数留三位、整数不拖 `.0`
    （科学计数法不是人话，铁律 6）。"""
    num = _num(value)
    if num is None:
        return str(value)
    if abs(num - round(num)) < 1e-9:
        return str(int(round(num)))
    return f"{num:.3f}".rstrip("0").rstrip(".")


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


def _check_items(obj: dict, source: str, tol: float, rep: VerifyReport, *,
                 has_source: bool = True) -> None:
    """逐片那几格。**只清那一格，不丢整行**（丢整行等于替人删了一片玻璃）。

    `has_source=False`（整份扫描 PDF 直发，手上没有可回查的原文）时**只跑算术那两段**：
    面积 = 高 × 宽 × 数量、金额 = 面积 × 单价，这两条一个字的原文都不需要。
    ① 那段（宽 / 高 / 数量 / 单价必须在原文里）**必须整条跳过**——原文是空的，
    `num_in_text` 必然返回 False，跑下去会把正确的宽高数量单价四格全清掉（实跑验证过）。
    """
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
                        f" {_fmt(want[0])}，对不上，这一格空着了——请对着原件核")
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
                        f" {_fmt(base * price)}，对不上，这一格空着了——请对着原件核")


def _check_identity(obj: dict, source: str, template: str, rep: VerifyReport) -> None:
    """身份那几格。

    - **合同号必须在原文里逐字出现**：它是身份，编一个出来最凶（本仓成文口径
      「合同号与供方仍然逐字比，那两格是身份，宽容一格就可能把两家的单子对在一起」）。
    - **需方 / 项目名称只查「照抄了空白模板上印着的字」**：判据是「在模板里、而且不在原文里」，
      两个条件都要。只查前者会把「需方恰好和表上印的某几个字相同」误清；
      而需方常常只写在红章上、规矩里还有一张章上字样到全称的对照表，
      要求它在原文里逐字出现必然误清（那条留给缺漏确认窗去问人）。
    """
    no = str(obj.get("contract_no") or "").strip()
    if no and not is_placeholder(no):
        rep.compared += 1
        if not (no in source or num_in_text(no, source)):
            obj["contract_no"] = None
            rep.cleared += 1
            rep.flags.append(
                f"合同号「{no}」在原文里找不到，这一格空着了——厂里的合同号是开单时现给的，"
                "编不出来；出单据时在确认窗里填，或者先留空")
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


def _check_delivery(obj: dict, source: str, rep: VerifyReport) -> None:
    """提货方式：原文里一个提货词都没提过，模型给的那个勾就没有依据。

    这是把 2026-09-22「原文来自图纸就不采信」那条**从图纸推广成通则**——当时的理由
    （「正式合同上印错运输责任比空着严重得多」）与原文是不是图纸无关。
    """
    mode = str(obj.get("delivery_mode") or "").strip()
    if not mode or is_placeholder(mode):
        return
    rep.compared += 1
    if any(word in source for word in ("提货", "自提", "送货", "代办", "运输", "配送", "物流")):
        return
    obj["delivery_mode"] = None
    rep.cleared += 1
    rep.flags.append(
        f"提货方式「{mode}」原文里一个字都没提过，不采信——合同上两个框都空着，签之前手工勾一个")


def verify(obj: dict, source_text: str, *, layout_key: str = "", template: str = "",
           cfg: dict | None = None, from_model_text: bool = False,
           rows_by_program: bool = False, row_reference: int | None = None) -> VerifyReport:
    """核查模型回的那份 JSON。**原地改 `obj`**（把查不过的格子清成 None），返回这一趟的说明。

    `source_text`：交给模型看的那份原文。空 = 整份 PDF 直发那条路，一格都查不了。
    `template`：这份单据空白原版印出来的样子（`excel_layouts.template_picture`），
        用来认「照抄了表上印着的字」。取不到就跳过那一条。
    `from_model_text`：原文本身是模型抄出来的（图片走过 `transcribe_first`），
        这时回查是拿模型的输出查模型的输出，要说在明处。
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
                       "这一次模型填的每一格都没有核对过。")
        rep.flags.append(rep.why_not)
        return rep
    source = str(source_text or "")
    has_source = bool(source.strip())
    if not has_source:
        # **整份扫描 PDF 直发：没有可回查的原文，但算术那两条照跑**（2026-09-23 复核抓出来的）。
        # 原先这里整趟早退、一格不查，而 samples 里三份真 PDF 有**两份**走这条路
        # （回传合同扫描件、下单资料），其中一份正是这道闸门要拦的那个例子的出处
        # ——于是最要命的那条路上反而一道闸门都没有。
        # 面积 = 高 × 宽 × 数量、金额 = 面积 × 单价，这两条不需要原文；别的几条需要，跳过。
        rep.checked = True
        rep.why_not = ("这一次是把整份文件直接交给模型认的（没有可回查的原文）："
                       "面积与金额按每一行的宽高数量算过一遍，"
                       "而宽 / 高 / 数量 / 单价、合同号、提货方式这几样没法回原文核对"
                       "——请对着原件逐项核。")
        rep.flags.append(rep.why_not)
        _check_items(obj, source, float(params["tol"]), rep, has_source=False)
        if rep.cleared:
            rep.flags.insert(0, f"落地前逐格核对：{rep.cleared} 格没通过，已经空着"
                                "（程序不替你填一个算出来的数，铁律：算不出就空着）。")
        return rep

    rep.checked = True
    _check_identity(obj, source, template, rep)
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
                    f"模型只交回 {n_model} 行，少了 {row_reference - n_model} 行"
                    "——请对着原件数一遍（这一条只是提醒，没有改动任何一格）")
        else:
            n_src = source_row_count(source)
            if n_src and n_src - n_model >= int(params["row_margin"]):
                # **不报原件的行数**：这个数是按「一行里有几个数字」粗数的，日期、账号、备注
                # 这类行也会被数进去（2026-09-28 真跑：金昌达真 3 行数成 13 行、冠鲁真 75 行
                # 数成 100 行）。报一个假数会让人以为模型经常漏行，真漏了的反而被淹掉。
                rep.flags.append(
                    f"模型交回 {n_model} 行逐片明细，原件里看着可能比这多——程序数不准原件到底"
                    "有几行（原件不是能直接读的表格），请对着原件数一遍（这一条只是提醒，"
                    "没有改动任何一格）")

    if from_model_text:
        rep.flags.append("要注意的：这一份的原文是模型从图上逐字抄下来的，"
                         "上面这几格「回原文核对」查的是抄出来的那份文字，不是原图。")
    if rep.cleared:
        rep.flags.insert(0, f"落地前逐格核对：{rep.cleared} 格没通过，已经空着"
                            "（程序不替你填一个算出来的数，铁律：算不出就空着）。")
    return rep
