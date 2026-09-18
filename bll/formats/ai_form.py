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
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass, field

from bll.config import load_formats_config
from bll.formats.content import Content

#: 版式 key → 这种单据在提示词里叫什么
_DOC_ZH = {
    "contract": "加工承揽合同",
    "order": "锦绣前程玻璃有限责任公司订单",
    "detail": "订货明细",
    "statement": "对账单",
    "statement_plain": "对账单",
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


def _cfg() -> dict:
    return load_formats_config() or {}


def _text_model() -> str:
    return str((_cfg().get("model") or {}).get("text") or "").strip()


def _thinking() -> bool | None:
    """同 ai_convert._thinking：填表单是照抄原文，不需要思考链（实测快 20 倍以上）。"""
    model = _cfg().get("model") or {}
    if "thinking" not in model:
        return False        # 老配置里没有这一格：按关的算，别把 211 秒还给人
    got = model.get("thinking")
    return None if got is None else bool(got)


def _num(value):
    """读成数。读不出返回 None——**不猜、不用 0 顶替**（铁律 3）。"""
    s = str(value if value is not None else "").replace(",", "").replace("，", "").strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


#: 模板读不出来时的兜底字段表（老写法，逐字保留）。**只在读不到空白原版时用**
_FALLBACK_FIELDS = (
    '  "customer": "需方（客户）公司全称",\n'
    '  "contract_no": "合同号 / 单号",\n'
    '  "order_date": "订货日期，原样照抄",\n'
    '  "delivery_date": "交货日期本身，只要日期；后面括号里的说明不要抄",\n'
    '  "requirements": "加工要求整段原文，一行一条，换行分隔",\n'
    '  "customer_address": "需方地址", "customer_rep": "需方代表人",\n'
    '  "customer_tel": "需方电话", "customer_bank": "需方开户行",\n'
    '  "customer_bank_account": "需方账号",\n'
)

#: 表体与钱那几项：**它们不是模板上的空格**（表体是逐行摆进去的，合计与定金余款由模块算），
#: 所以不随模板走，固定问。
_BODY_FIELDS = (
    '  "items": [{"product_config": "玻璃配置（产品名称那一行写的）",\n'
    '             "glass_no": "编号", "height_mm": "高", "width_mm": "宽",\n'
    '             "qty": "数量", "area_m2": "面积", "unit_price": "单价", "amount": "金额"}],\n'
    '  "extras": [{"name": "附加计费项（粘附框 / 切边 / 调弧这类）", "qty": "数量",\n'
    '              "unit": "米 或 个", "unit_price": "单价", "amount": "金额"}],\n'
    '  "total_qty": "合计数量", "total_area": "合计面积", "total_amount": "合计金额",\n'
    '  "deposit": "预付定金", "balance": "应结算货款 / 应付余额",\n'
    '  "texts": [{"title": "这段文字是什么", "body": "整段原文"}],\n'
    '  "note": "一句话说明这是什么单据"\n'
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
    lines += [f'  "{k}": "{ask}",\n' for k, ask in _ASK_EXTRA.items()]
    return "".join(lines), [b.key for b in blanks]


#: 几份文件并在一起时补的那一段。**2026-09-18 真跑逼出来的**：把冠鲁那一单的
#: 「合同 + 带价料单」两份一起转成对账单，模型挑了**合同上那 8 档价表**当逐片明细
#: （一档一行、只有面积和单价，没有编号与高宽），于是公式写不了、合计给不出。
#: 不是模型不会，是我们没说该拿哪一份当明细。
#: 最后一句是钱上的要害：两份都列进去就是把同一批玻璃算两遍。
_MULTI_RULES = (
    "\n这一次给了你**几份文件**，每份前面都有「第 N 份 / 共 M 份：文件名」。再加三条：\n"
    "7. items 取**最细的那一份**——料单那种一片一行、带编号与高宽的才是逐片明细；\n"
    "8. 合同上那种「一档一行、只有面积和单价」的价表**不要当成 items**，"
    "它是同一批货的汇总；\n"
    "9. **同一片玻璃只列一次**：几份文件说的往往是同一批货，两份都列进去就是把钱算两遍。"
    "抬头、合同号、日期、定金这类一格一个值的，取合同 / 订单那一份。\n"
)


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


def _prompt(kind_zh: str, layout=None, *, files: int = 1) -> tuple[str, list[str]]:
    """问法。返回 (提示词, 这份模板上的空格 key)。

    `files`：这一次并了几份文件（>1 时多给三条「怎么合」的规矩，见 `_MULTI_RULES`）。
    """
    from bll.formats.excel_layouts import template_picture

    fields, keys = _fields_block(layout)
    picture = template_picture(layout) if layout is not None else ""
    where = f"{files} 份单据" if files > 1 else "一份单据"
    head = f"下面是从{where}里读出来的全部内容。请把它填成厂里那份《{kind_zh}》。\n"
    if picture:
        # **把空白原版本身摆给模型看**：光给一串字段名，模型不知道这张表长什么样、
        # 自己抄回来的东西该是什么粒度。「＿＿」就是要它填的空。
        head += (f"\n【这份《{kind_zh}》的空白原版长这样，「＿＿」是要填的空】\n"
                 f"{picture}\n【原版到此为止】\n\n")
    return (
        head
        + "只输出一个 JSON 对象（每一项后面那句话是它在表上的位置与填法）：\n{\n"
        + fields
        + _BODY_FIELDS
        + "}\n"
        "规则：\n"
        "1. 每一格都逐字照抄原文，不换算、不补全、不润色；\n"
        "2. **原文里没有的一律填 null**，绝不编、绝不算、也不要写「无」「未提供」这类占位话；\n"
        "3. 表上印好的固定文字（供方的名称地址电话、条款、括号里的说明）**不要抄进来**，"
        "它们本来就在表上；\n"
        "4. items 里**每一行都要带 product_config**（「产品名称：」那一行管到下一个同类行为止，"
        "这中间的每一片都属于它）；\n"
        "5. 合计与定金余款照抄原文，**不要自己加**——加法由程序做；\n"
        "6. texts 放剩下那些成段的文字（付款方式、备注条款、账户信息…），别丢。\n"
        + (_MULTI_RULES if files > 1 else "")
        + "\n【原文开始】\n"
    ), keys


def fill_doc_form(content: Content, layout_key: str, *, cfg: dict | None = None,
                  progress: Callable[[int], None] | None = None,
                  should_stop=None) -> FormResult:
    """让 qwen 把一份文件的内容填成单据表单。返回可直接渲染的 data / values。"""
    out = FormResult()
    if not content.ok:
        out.note = content.note
        return out
    if not content.text.strip() and content.raw_pdf is None:
        out.note = ("这份文件没有可读的文字——先用「提取文字」让模型把字抄下来，"
                    "再拿抄出来的那份文字转。")
        return out

    from bll.formats.excel_layouts import load_layout, template_has

    layout = load_layout(layout_key)
    head, blank_keys = _prompt(_DOC_ZH.get(layout_key, "单据"), layout if layout.ok else None,
                               files=_file_count(content))
    if content.text.strip():
        obj, err = _ask(head + content.text + "\n【原文结束】",
                        cfg=cfg, progress=progress, should_stop=should_stop)
    else:
        # 扫描件：**整份 PDF 交给模型自己 OCR 再填**（2026-09-16 实测比渲染成图 + 视觉准：
        # 同一份扫描合同，直发读对了合同号，渲染那条把年份抄错了一年）
        head = head.replace("下面是从一份单据里读出来的全部内容。", "这是一份单据的扫描件。")
        head = head.replace("\n【原文开始】\n", "")
        obj, err = _ask(head, cfg=cfg, progress=progress, pdf=content.raw_pdf,
                        should_stop=should_stop)
    if err:
        out.note = err
        return out
    out.raw = obj
    out.flags = list(content.flags)
    _build(out, obj, layout_key, blank_keys,
           needs_pickup=layout.ok and template_has(layout, "pickup_ship"))
    return out


def _build(out: FormResult, obj: dict, layout_key: str,
           blank_keys: list[str] | None = None, *, needs_pickup: bool = True) -> None:
    items = []
    for raw in (obj.get("items") or []):
        if not isinstance(raw, dict):
            continue
        items.append({
            "product_config": _s(raw.get("product_config")),
            "glass_no": _s(raw.get("glass_no")),
            "height_mm": _num(raw.get("height_mm")),
            "width_mm": _num(raw.get("width_mm")),
            "qty": _num(raw.get("qty")),
            "area_m2": _num(raw.get("area_m2")),
            "unit_price": _num(raw.get("unit_price")),
            "amount": _num(raw.get("amount")),
        })
    extras = []
    for raw in (obj.get("extras") or []):
        if not isinstance(raw, dict):
            continue
        extras.append({
            "name": _s(raw.get("name")), "qty": _num(raw.get("qty")),
            "unit": _s(raw.get("unit")), "unit_price": _num(raw.get("unit_price")),
            "amount": _num(raw.get("amount")),
        })
    if not items:
        # **照样往下走，出一份表体空着的单据**（2026-09-18 用户「转格式的时候信息不全
        # 也需要能出一张填了一点但是没填完的表，不要直接不出了」）。在此之前这里直接
        # return，于是抬头、合同号、加工要求这些**模型已经抄回来的东西一并作废**，
        # 人手里什么都没有。空着的格子仍然空着——这里一个数都不补（铁律 3 禁的是编数，
        # 不是少填）。
        out.flags.append("没从原文里读出逐片明细，这份单据的表体是空的"
                         "（可能它本来就不是一份带明细的单据）。要一张通用的表，"
                         "把「导出格式」改成「不指定」再转一次。")

    mode = _delivery_mode(_s(obj.get("delivery_mode")))
    data: dict = {
        "customer": _s(obj.get("customer")),
        "contract_no": _s(obj.get("contract_no")),
        "project_name": _s(obj.get("project_name")),
        "order_date": _date(obj.get("order_date")),
        "delivery_date": _date(obj.get("delivery_date")),
        "items": items,
        "contract_extras": extras,
        "requirements": _s(obj.get("requirements")),
    }
    _totals(out, data, obj, items, extras)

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
    mode = _delivery_mode(_s(obj.get("delivery_mode")))
    if mode:
        values["delivery_mode"] = mode
    elif needs_pickup:
        # **这份单据上真有那两个框才说**：对账单上压根没有提货方式，照说一句
        # 「两个框都空着」是对着一份没有那两个框的单据说瞎话（铁律 6）
        out.flags.append("提货方式认不出来（原文写的不是「代办运输」也不是「自提」），"
                         "合同上两个框都空着——签之前手工勾一个")

    out.data, out.values, out.ok = data, values, True
    texts = [t for t in (obj.get("texts") or []) if isinstance(t, dict) and t.get("body")]
    said = _s(obj.get("note"))
    bits = [f"qwen 读出 {len(items)} 行明细"]
    if extras:
        bits.append(f"{len(extras)} 行附加计费")
    if data["requirements"]:
        bits.append(f"加工要求 {len(data['requirements'].splitlines())} 条")
    if texts:
        bits.append(f"另有 {len(texts)} 段文字（付款方式 / 备注这类）随产物附出")
        out.flags.extend(f"{_s(t.get('title')) or '一段文字'}：{_s(t.get('body'))[:60]}" for t in texts[:5])
    if said:
        bits.append(f"模型说明：{said}")
    out.note = "。".join(bits)


def _totals(out: FormResult, data: dict, obj: dict, items: list, extras: list) -> None:
    """合计**不采信模型**：拿明细自己加一遍，对不上就两个都不采用并说清差多少。

    铁律 2（数字不由 LLM 静默落地）+ 铁律 3（算不出就空着，绝不写 0）。

    **这里的话只说「原文那个数核没核出来」，不说「产物上那一格空不空」**
    （2026-09-18 真跑两份并一张对账单时看到的）：这一层不知道下游是哪种版式。
    合同 / 订单那两条确实会把格子留空，而对账单的合计是渲染那边按最低计费面积**自己算的**
    ——照旧说「这一格空着」，就会出现「提示说合计算不出来，而单据上合计印着 590584.14」
    这种自相矛盾。产物上哪一格空着，由渲染那边自己报（它们本来就报）。
    """
    for key, src_key, zh in (("total_qty", "total_qty", "数量"),
                             ("total_area", "total_area", "面积"),
                             ("total_amount", "total_amount", "金额")):
        field_name = {"total_qty": "qty", "total_area": "area_m2", "total_amount": "amount"}[key]
        parts = [it.get(field_name) for it in items]
        if key == "total_amount":
            parts += [e.get("amount") for e in extras]
        if not parts:
            # 一行明细都没有：说「有行没读出」是假的，本来就没有行（2026-09-18）
            data[key] = None
            continue
        if any(p is None for p in parts):
            data[key] = None
            out.flags.append(f"有行没读出{zh}：原文的合计{zh}核不出来，这一次不采用它")
            continue
        got = sum(parts)
        said = _num(obj.get(src_key))
        if said is not None and abs(said - got) > max(0.01, abs(said) * 0.001):
            data[key] = None
            out.flags.append(f"合计{zh}对不上：原文写的是 {_fmt(said)}，"
                             f"逐行加出来是 {_fmt(got)}"
                             "——两个都没采用，请对着原件确认")
        else:
            data[key] = round(got, 4) if key != "total_qty" else int(round(got))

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
            out.flags.append("只读出应结算货款、没读出预付定金，两个都没往单据上写"
                             "——缺一个就对不了账")
        data["deposit"] = data["balance"] = None
        return
    got = round(total - deposit, 2)
    if balance is not None and abs(balance - got) > max(0.01, abs(balance) * 0.001):
        out.flags.append(f"应结算货款对不上：原文写的是 {_fmt(balance)}，"
                         f"合计 {_fmt(total)} 减去定金 {_fmt(deposit)} 是 {_fmt(got)}"
                         "——单据上写的是算出来的那个，请对着原件确认")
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
    小数最多留三位，整数不拖 `.0`。
    """
    if value is None:
        return ""
    try:
        num = float(value)
    except (TypeError, ValueError):
        return str(value)
    if num == int(num) and abs(num) < 1e15:
        return str(int(num))
    return f"{num:.3f}".rstrip("0").rstrip(".")


def _s(value) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    return "" if text.lower() in ("none", "null", "n/a") else text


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
    return text.strip()


def _ask(prompt: str, *, cfg: dict | None, progress,
         pdf: tuple[str, bytes] | None = None, should_stop=None) -> tuple[dict, str]:
    """问文本模型。`pdf` 非空时把**整份 PDF** 挂上去让平台自己 OCR
    （走 text 段——vision 段实测拒收 PDF）。"""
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
        return {}, str(exc)
    if result.finish_reason == "stopped":
        return {}, "已停下来了，这一次没有出文件。"
    obj = extract_json_object(result.content)
    if not isinstance(obj, dict):
        print(f"[ai_form] 模型输出不是 JSON: {result.content[:300]!r}", file=sys.stderr, flush=True)
        return {}, "模型这次没有按格式回答，请再试一次。"
    return obj, ""
