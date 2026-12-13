"""资源页「文件」页签下面那张合同预览：照这一单已有的信息拼一张单据，空着的格子标红，人能往里填字（2026-11-04）。

用户原话：「给ai收件箱做一个新的展现格式：点进云文件夹的时候第一时间会看到所有的文件，在所有文件的下面会出现一张
根据已有信息做的合同，合同上空着的格子标红，用户可以自行往合同里面填字。虽然默认的是用合同格式预览，用户也需要能用
其他的格式预览。」同一句里「把『ai收件箱』的tag改名为审单详情」——收件箱那棵树留在改了名的页签里，这里是它的另一种摆法。

定位
----
纯 bll、零 Qt、**零模型**。界面那一层（`ui/widgets/doc_preview_view.py`、`activity/orders_activity.py`）在后台线程里调
`build` / `save_edit`，回来只摆 `Preview`。

拼法（全部是读，一个数不编，铁律 3）
------------------------------------
- **取数与接单页「按库里这一单出订单 / 合同」同一份**：`exports_order.collect_order_sheet`（料单逐片 / 合同价档、合计、
  加工要求、定金）+ 表单预填 `forms.load_form_spec`（订单、客户资料、合同上读出来的、报价）+ 这一单存过的表单草稿；
- 再补**收件箱有着落的项**（`handoff.item_value`：已收到 / 人工 / 已确认，可推断、有冲突的不补）：客户名称、项目名称、
  下单 / 交货日期、联系人电话、送货地址、业务员；这一单原文里没有一句加工要求时，磨边 / 钢化 / 马克 / 胶片 / 铝条 / 充气 /
  飞边 / 包装这几项照收件箱补进「下单信息」；料单、合同价档都没有时，收件箱从文本类原件里读到的逐行尺寸
  （`products.Piece`，扫描件与图纸上读的那种要人核的不用）当表体；
- **人在预览上填的字压过以上一切**（铁律 2：人明确写进去的那一份才作数），存在公司库 `form_drafts(form_key="doc-preview")`
  一单一行（零 DDL），几种版式共用同一份——在合同上填的交货时间，换成订单看也在。
- **渲染就是厂里那几份真模板**（`any_export._SHEET_RENDERERS`：加工承揽合同附 / 不附明细、订单、对账单两种），
  `allow_empty=True`（缺什么空着出）。渲染那一刻开 `exports_piece_sheet.preview_marks`：每一格 `{{键}}`、表体每一行在哪儿、
  空没空由渲染器自己记下（不按格子里的字反推——模板上的字与人填的字分不开）。

哪几格能填、哪几格标红
--------------------
- 标红 = **空着、而且人能在这儿填**的格子：模板上的空（需方、交货时间、需方地址电话开户行…）、表体逐片的编号 / 高 / 宽 /
  数量 / 单价、产品名称那一行、合同上的预付定金、提货方式（「代办运输 / 自提」都没勾）。
- 程序算的不能填、不标红：面积、金额、合计、应结算货款、对账单结语（改了尺寸 / 单价它们自己跟着算）；订单号那一格只认
  这一单的订单号（2026-10-23 只用订单号，在文件夹里「填订单号」）；本厂那几格（本厂资料）；合同那一张的汇总行（逐片在明细那一张改）。
- **没有看价权限的账号**：单价、金额、合计、定金全拿掉再渲染（`strip_prices`，看价闸门照旧守着带价文书，这一份里没有价钱），
  单价那一列不能填、不标红。

2026-11-21 直接填（用户：「让 ai 审单的合同预览功能做到直接填写，也就是说直接调用整理功能自动出合同、订单等东西，默认只出
合同，客户切换预览格式的时候就填订单。注意，此功能理想情况下是调用整理功能，共用 ai 规则，而非建立新功能」）
--------------------------------------------------------------------------------------------------------
- **底子换成整理功能填出来的那一份**：`build(..., filled=contract_draft.filled_base(单, 版式))`。那一份是
  `bll/formats/contract_draft.make` 照整理页「转 Excel → 厂里的版式」那一条转出来、真印出去的数（规则、程序算价、写法整理、
  落地前核对、跑两遍一样不少）；这里不另问模型、不另起一套。
- 有底子时：库里的取数（料单逐片、合同价档）**不再拼进来**（两份数各说各的，同一格两个答案最糟）；表单预填、表单草稿只补
  底子上空着的格（客户资料里的地址电话开户行这类原件上常没有）；收件箱有着落的项照旧只补空格；`_fill_derived` 不跑（整理功能
  故意空着的金额——合同原件的钱加不平那种——不由预览补出来）。人填的字照旧压过一切，存在同一份 `form_drafts(doc-preview)`；
  表体一行认谁按 `fill:<编号>#<第几个同编号>`（重填之后同一片还认得出来）。
- 没有底子（还没填、设置成手动、模型用不上、没有看价权限）照原来零模型那一套拼。
- 编号对照图（原文带图纸、程序数出了孔或门夹时那一份 PDF）跟着「存进本单」一起登记（`save_into_order(extra=)`）。

2026-11-22 外协单（用户：「ai审单完成以后可以根据工艺审查的结果直接分合同和外协单各填一份」）
----------------------------------------------------------------------------------------
- 版式下拉多一项「外协单」（`OUTSOURCE`，只在挂着订单的这一份预览里有：`order_layout_titles` / `norm_order_layout`；
  散件预览、整理功能能填的那几种 `LAYOUTS` 不变）。它**不另填一遍**：底子就是合同那一份（`collect(…, "contract", filled=…)`，
  连人在合同预览上改过的字），照工艺审核判「外协」的那几片挑出来（`bll/inbox/outsource_doc.py`，零模型），
  渲成《外协加工单》（`bll/exports_outsource_xls.py`）。合同照旧是整单。
- 外协单上人填的字（外协厂家、工序、日期、单价、备注、附加计费）另存一行 `form_drafts(doc-preview-outsource)`：
  外协单的单价是进价、合同上的是售价，不共用（`save_edit(layout=…)`）。合同上的价钱一格不带过来。
- 「填写 / 重新填写」在外协单上填的是合同那一份底子（`contract_draft.norm_layout` 把它归到合同）。
- 2026-11-23（用户：「需要能手工点外协的几张……外协单生成的时候要自动弹出让用户进行确认和内容补写，以防工艺审查出问题」）：
  哪几片外协由人在确认窗里勾（工艺审核判外协的缺省勾着），外协厂家、工序、日期、备注、按产品的单价在同一扇窗里补。
  `build` 拼外协单时把确认窗要摆的那一份挂在 `Preview.outsource`（`outsource_doc.Choice`，没拼成也挂：一行都没勾时人靠它去勾）；
  人点了确认由 `save_outsource_choice` 存进外协单那一行（多出来的三格 `picks` / `prices` / `confirm`，`_norm_edits` 认它们）。
  还没确认过的那一张照工艺审核的缺省摆着、那一格数据里多一截「还没确认」；弹不弹窗、存之前拦不拦是界面那一层的事。

2026-12-12 审单里人定的那几项压过整理功能填的（用户：审单里人挑了冲突里对的那一个，转换要照人挑的）
------------------------------------------------------------------------------------------------
- `_inbox_values`：人在审单详情里看着几份资料的不同说法定下的那几项（`handoff.decided_items`）**不论那一格空不空都换成人定的**：
  客户名称、项目名称、日期、电话、送货地址、业务员、交货方式；下单信息那几格（这一单原文里没有一句加工要求时才摆）定的是
  「否」「无」的清空。先后：人在预览上改的字 > 审单详情里人定的 > 整理功能填的 / 表单预填的。
- 加工要求那一整段是整理功能照原文写的，程序不替它改写；底子填完之后审单详情又改过的，那一格数据里接「审单详情改过」
  （`ANSWERS_CHANGED`，`contract_draft.answers_stale`），点「重新填写」照现在的答案重填。

纯 bll、零 Qt；连接由调用方开、调用方关。
"""

from __future__ import annotations

import ast
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

#: 表单草稿里这一份的键（`form_drafts.form_key`，一单一行）
FORM_KEY = "doc-preview"

#: 预览能摆的几种版式，缺省第一种（用户：「默认的是用合同格式预览」）
LAYOUTS = ("contract", "contract_flat", "order", "statement", "statement_plain")
DEFAULT_LAYOUT = "contract"
#: 外协单（2026-11-22）：不在 `LAYOUTS` 里——它不是整理功能能填的一种版式，是合同那一份照工艺审核派生出来的另一张，
#: 只有挂着订单的预览才有（`order_layout_titles`）。键与名字只此一处（`bll/inbox/outsource_doc`）
OUTSOURCE = "outsource"

#: 渲染器的表单值取自哪一张表单（订单那一种问的是订单表单，别的都是合同表单）
_FORM_OF = {"order": "order"}

#: 模板上这几个空不能在预览上填（程序填的、本厂的、算出来的）
_FIXED_KEYS = {"contract_no", "supplier", "summary", "pickup_ship", "pickup_self"}
#: 「代办运输 / 自提」两个勾 = 表单的「交货方式」那一格
_PICKUP_KEYS = {"pickup_ship", "pickup_self"}
DELIVERY_MODES = ("乙方送货", "甲方自提", "工厂装柜")
#: 多行的那一格（「加工要求」整栏）
_MULTILINE_KEYS = {"requirements"}
#: 日期那几格空着时印的是「    年    月    日」（不是空串），照有没有值判空
_DATE_KEYS = {"order_date", "delivery_date", "statement_date"}
#: 模板键里要是数的那几格（外协单附加计费行的总价，`exports_outsource_xls.extra_key`）
_NUMBER_KEY_RE = re.compile(r"^extra\d+_amount$")
#: 模板键里带价钱的那几格（没有看价权限的账号不能填）
_PRICE_KEY_RE = re.compile(r"^extra\d+_(?:price|amount)$")

#: 表体能填的角色；数字那几样要是数
_ITEM_ROLES = ("glass_no", "height", "width", "qty", "unit_price")
_NUMBER_ROLES = {"height", "width", "qty", "unit_price"}
_PRICE_ROLES = {"unit_price", "amount"}
#: 表体角色 → 取数结果里那一格的键
_ITEM_KEY = {"glass_no": "glass_no", "height": "height_mm", "width": "width_mm", "qty": "qty",
             "unit_price": "unit_price"}

#: 收件箱那一项 → 表单那一格（表单那一格空着才补）。日期那一格合同叫 sign_date、订单叫 order_date
_INBOX_FIELDS = (("customer", "customer"), ("project_name", "project_name"), ("delivery_date", "delivery_date"),
                 ("contact_phone", "customer_tel"), ("delivery_address", "delivery_address"),
                 ("salesman", "salesman"))
#: 收件箱「运输」的选项 → 合同的交货方式（`exports_contract._DELIVERY_MODES` 那三个）；认不出的不填（2026-12-02 用户怀疑
#: 「审单详情和几个导出功能和格式转化功能根本就没有接通」：审单详情里答了提货方式，预览上交货方式那一格原先一直空着）
_TRANSPORT_TO_MODE = (("客户自提", "甲方自提"), ("我司送货", "乙方送货"), ("工厂装柜", "工厂装柜"))
#: 收件箱那一项 → 「下单信息」那一格（这一单原文里没有一句加工要求时才补）
_INBOX_SHEET = (("edge", "edge"), ("temper", "temper"), ("mark", "mark"), ("mark_position", "mark_position"),
                ("film_type", "pvb"), ("spacer_color", "spacer"), ("gas", "gas"), ("fly_edge", "fly_edge"),
                ("packaging", "packaging"), ("shape", "shape"), ("cnc", "cnc"))

#: 表体最多摆多少行、多少列（同 Excel 页的上限）
MAX_ROWS = 500
MAX_COLS = 50

#: 测试与自检关掉（同 `contract_draft.AUTO`）：关着时资源页进文件夹不自动拼，用例自己点名拼
AUTO = True

#: 界面上的名字与那几句（铁律 12：名字 / 数据 / 结果）
SAVE_LABEL = "存进本单"
#: 那一块的名字（2026-11-17 起是一行能收起来的标题，`ui/widgets/fold_bar.FoldBar`）
PREVIEW_NAME = "合同预览"
#: 那一行最右边那颗收 / 展键（2026-11-19 用户：「现在依然没法折叠资源界面的预览功能」——只有标题前那枚小箭头，
#: 人看不出能点；另摆一颗写着字的键，展开时叫「收起预览」、收着时叫「展开预览」）
FOLD_HIDE = "收起预览"
FOLD_SHOW = "展开预览"
NOT_A_NUMBER = "「{text}」不是数，没有改。"
SAVE_FAILED = "没存上：{why}"
NOTHING_TO_SAVE = "眼前没有能存的预览。"
SAVE_STARTED = "已开始把这一份预览存进本单。"
BLANKS_SHAPE = "空着 {n} 格"
#: 让整理功能填这一种版式的那颗键（2026-11-21）：还没填过叫「填写」，填过了叫「重新填写」
FILL_LABEL = "填写"
REFILL_LABEL = "重新填写"
#: 「自动报价」那一格（2026-11-24 用户：「把ai报价功能做成一个ai审单的可勾选项，这样可以自动出价，也可以在价格已经确定的时候
#: 不勾」；拍板「只补没价的行、缺省不勾」）：勾了，预览上没写单价的那几行照价目表补（对不上的成本模型兜底），零模型
AUTO_QUOTE_LABEL = "自动报价"
#: 勾不勾存在人填的那一份里（`options` 那一格），一单一份；预览那一格认它
AUTO_QUOTE_KEY = "auto_quote"
AUTO_QUOTE_FILLED = "自动报价补了 {n} 行单价"
AUTO_QUOTE_MISSED = "{n} 行价目表与成本模型都算不出"
AUTO_QUOTE_EXTRAS = "另加的费用另有 {amount} 元没算进单价"
FILLING_SHAPE = "正在填写{title}……"
FILL_FAILED = "没填出来：{why}。"
#: 底子是整理功能填的那一份、而填完之后审单详情里人答的又改过（2026-12-12，`contract_draft.answers_stale`）：那一格数据里接这一截
ANSWERS_CHANGED = "审单详情改过"


def filling_said(title: str = "") -> str:
    """填着的时候那一格写什么（中性的进度，不说谁在干）。"""
    title = str(title or "").strip()
    return FILLING_SHAPE.format(title=f"「{title}」" if title else "")


def blanks_said(n: int) -> str:
    """预览上那一格数据：还空着几格（0 格时不写）。"""
    return BLANKS_SHAPE.format(n=int(n)) if n else ""


def _log(msg: str) -> None:
    print(f"[doc_preview] {msg}", file=sys.stderr, flush=True)


# ================================================================ 版式名字

def layout_titles() -> list[tuple[str, str]]:
    """[(版式键, 名字)]，缺省那一种在最前。名字照整理页「导出 Excel 的格式」那一份（`excel_layouts`，听配置的）。"""
    from bll.formats import excel_layouts

    titles = excel_layouts.layout_titles()
    hidden = _hidden_layouts()
    return [(k, titles.get(k) or k) for k in LAYOUTS if k == DEFAULT_LAYOUT or k not in hidden]


def _hidden_layouts() -> set:
    """这家公司停用的出单格式（2026-12-03）：预览的版式下拉里不摆（缺省那一种照摆——它是预览的底子）。"""
    try:
        from bll.formats import company_templates as ct

        return ct.hidden_keys()
    except Exception:  # noqa: BLE001
        return set()


def norm_layout(key) -> str:
    key = str(key or "").strip()
    return key if key in LAYOUTS else DEFAULT_LAYOUT


def order_layout_titles(inbox=None) -> list[tuple[str, str]]:
    """挂着订单的那一份预览能摆的版式：`layout_titles()` 那几种 + 外协单（排最后）。
    `inbox` 给了这一单的收件结论、工艺审核又判了外协的：那一项写成「外协单（N 片）」（数据：一眼看得出这一单有没有要外协的，
    片数同审单详情「工艺审核」那一组）；没给、没有判外协的只有名字。"""
    from bll.inbox import outsource_doc

    if OUTSOURCE in _hidden_layouts():
        return layout_titles()
    n = outsource_doc.outsourced_count(getattr(inbox, "review", None)) if inbox is not None else 0
    title = outsource_doc.TITLE_COUNT_SHAPE.format(n=n) if n else outsource_doc.TITLE
    return layout_titles() + [(OUTSOURCE, title)]


def norm_order_layout(key) -> str:
    """挂着订单的预览认的版式键（多认一个外协单）。"""
    return OUTSOURCE if str(key or "").strip() == OUTSOURCE else norm_layout(key)


def form_key_for(layout) -> str:
    """这一种版式上人填的字存在哪一行：外协单自己一行，别的几种共用 `FORM_KEY`。"""
    if str(layout or "").strip() == OUTSOURCE:
        from bll.inbox import outsource_doc

        return outsource_doc.FORM_KEY
    return FORM_KEY


# ================================================================ 人填的字

def _empty_edits() -> dict:
    return {"keys": {}, "items": {}, "configs": {}, "fields": {}}


def _norm_edits(raw) -> dict:
    out = _empty_edits()
    if not isinstance(raw, dict):
        return out
    for part in list(out):
        got = raw.get(part)
        if isinstance(got, dict):
            if part == "items":
                out[part] = {str(r): {str(k): str(v) for k, v in (cells or {}).items()}
                             for r, cells in got.items() if isinstance(cells, dict)}
            else:
                out[part] = {str(k): str(v) for k, v in got.items()}
    # 外协单那一行多出来的三格（2026-11-23，`outsource_doc`）：按产品定的单价、人相对工艺审核缺省勾上 / 去掉的行、确认过的记号。
    # 只在存着的时候才带出来——合同那一份、散件那一份的形状一个键不多
    for part in ("prices", "confirm"):
        got = raw.get(part)
        if isinstance(got, dict):
            out[part] = {str(k): str(v) for k, v in got.items()}
    got = raw.get("picks")
    if isinstance(got, dict):
        out["picks"] = {side: [str(k) for k in (got.get(side) or []) if str(k)] for side in ("on", "off")}
    # 「自动报价」勾没勾（2026-11-24）：只在存着的时候才带出来
    got = raw.get("options")
    if isinstance(got, dict):
        out["options"] = {str(k): str(v) for k, v in got.items()}
    return out


def auto_quote_on(edits) -> bool:
    """这一单在预览上勾着「自动报价」没有（缺省不勾）。"""
    opts = (edits or {}).get("options") if isinstance(edits, dict) else None
    return isinstance(opts, dict) and str(opts.get(AUTO_QUOTE_KEY) or "").strip() not in ("", "0", "false", "否")


def auto_quote_usable(*, priced: bool, layout: str = DEFAULT_LAYOUT) -> bool:
    """摆不摆「自动报价」那一格：看得到价、岗位用得了报价、版式是合同 / 订单 / 对账单（外协单那是进价，已存的单据照文件摆）。"""
    if not priced or str(layout or "") not in LAYOUTS:
        return False
    try:
        from bll.auth import features

        return bool(features.allowed("pricing"))
    except Exception:  # noqa: BLE001 - 判不出岗位按用不了
        return False


def load_edits(conn, order_id: int, *, form_key: str = FORM_KEY) -> dict:
    """这一单在预览上填过的字（公司库那一行；没有 / 读坏了回空的那一份）。散件审单（`loose_preview`）用同一个函数、
    换个键（`doc-preview-loose:<审单键>`），判法只此一份。"""
    from bll.forms import load_draft

    values, _when = load_draft(conn, form_key, order_id=int(order_id))
    return _norm_edits(values)


def save_edit(conn, order_id: int, target: dict, text: str, *, form_key: str = FORM_KEY, layout: str = "") -> str:
    """人在一格里填了字：先读、只合这一格、马上写（同 `inbox/answers`：两台机器各改一格互不冲掉）。

    `target` = 那一格的 `Cell.target()`（kind / key / ref / role）。回一句结果；改成了回空串。数字那几格要是数。
    `form_key` 缺省是这一份（`doc-preview`）；散件审单（`loose_preview`）换 `doc-preview-loose:<审单键>`。
    `layout` 给的是外协单时存进外协单自己那一行（`form_key_for`，2026-11-22）：那一张上的单价是进价，不和合同共用。"""
    from bll.forms import save_draft
    from bll.numfmt import parse_num

    title = "合同预览"
    if str(layout or "").strip() == OUTSOURCE:
        from bll.inbox import outsource_doc

        form_key, title = form_key_for(layout), outsource_doc.TITLE
    kind = str(target.get("kind") or "")
    text = str(text if text is not None else "")
    one_line = text.strip() if kind != "key" or target.get("key") not in _MULTILINE_KEYS else text.rstrip()
    edits = load_edits(conn, order_id, form_key=form_key)
    if kind == "key":
        key = str(target.get("key") or "")
        if not key or key in _FIXED_KEYS:
            return ""
        if _NUMBER_KEY_RE.match(key) and one_line and parse_num(one_line) is None:
            return NOT_A_NUMBER.format(text=one_line)
        edits["keys"][key] = one_line
    elif kind == "field":
        key = str(target.get("key") or "")
        if key == "delivery_mode":
            edits["fields"]["delivery_mode"] = one_line
        elif key == "deposit":
            if one_line and parse_num(one_line) is None:
                return NOT_A_NUMBER.format(text=one_line)
            edits["fields"]["deposit"] = one_line
        else:
            return ""
    elif kind == "item":
        ref, role = str(target.get("ref") or ""), str(target.get("role") or "")
        if not ref or role not in _ITEM_ROLES:
            return ""
        if role in _NUMBER_ROLES and one_line and parse_num(one_line) is None:
            return NOT_A_NUMBER.format(text=one_line)
        edits["items"].setdefault(ref, {})[role] = one_line
    elif kind == "config":
        orig = str(target.get("key") or "")
        edits["configs"][orig] = one_line
    elif kind == "option":
        # 「自动报价」勾 / 不勾（2026-11-24）：只认这一个键，写「1」或空
        if str(target.get("key") or "") != AUTO_QUOTE_KEY or form_key != FORM_KEY:
            return ""
        edits.setdefault("options", {})[AUTO_QUOTE_KEY] = "1" if one_line not in ("", "0", "false") else ""
    else:
        return ""
    save_draft(conn, form_key, edits, order_id=int(order_id), title=title)
    return ""


def save_outsource_choice(conn, order_id: int, answer: dict, *, priced: bool = True) -> str:
    """人在外协单确认窗里点了确认：勾的行、补的那几格、按产品的单价存进外协单那一行（先读、只合这几样、马上写）。
    `answer` 的样子见 `outsource_doc.apply_answer`。回一句结果（单价不是数的那一种没改）；都成了回空串。"""
    from bll import clock
    from bll.forms import save_draft
    from bll.inbox import outsource_doc

    edits = load_edits(conn, order_id, form_key=outsource_doc.FORM_KEY)
    edits, said = outsource_doc.apply_answer(edits, answer, priced=priced, at=clock.now_str())
    save_draft(conn, outsource_doc.FORM_KEY, edits, order_id=int(order_id), title=outsource_doc.TITLE)
    return said


# ================================================================ 拼数据

def _form_values(conn, order_id: int, layout: str) -> dict:
    """表单预填 + 这一单存过的表单草稿（非空的压过预填）。"""
    from bll.forms import load_draft, load_form_spec

    form_key = _FORM_OF.get(layout, "contract")
    spec = load_form_spec(form_key, conn=conn, order_id=int(order_id))
    values = dict(spec.values()) if spec is not None else {}
    try:
        draft, _when = load_draft(conn, form_key, order_id=int(order_id))
    except Exception:  # noqa: BLE001 - 草稿读不出照预填拼
        draft = {}
    for key, value in (draft or {}).items():
        if str(value or "").strip():
            values[str(key)] = value
    return values


def _inbox_values(res, values: dict, data: dict, layout: str, *, decided: dict | None = None) -> None:
    """收件箱有着落的项补进表单值（表单那一格空着才补）。

    **人在审单详情里定的那几项压过已有的值**（2026-12-12，`handoff.decided_items`：人看过几份资料的不同说法之后定下的）：
    整理功能照两份打架的文件填出来的那一格、表单预填的那一格，都换成人定的；定的是「否」「无」的那一项（下单信息那几格）
    清空，不印。人在预览上改的字照旧最后套（`_apply_edits`），压过这里。`decided` = {项的键: `handoff.Decided`}；
    不给就照这一单的结论现认（只看证据，散件审单那一份走这条）。"""
    if res is None:
        return
    from bll.inbox import handoff
    from bll.inbox.config import inbox_settings

    try:
        settings = inbox_settings()
    except Exception:  # noqa: BLE001
        settings = {}
    if decided is None:
        try:
            decided = {d.key: d for d in handoff.decided_items(res, settings)}
        except Exception:  # noqa: BLE001 - 认不出人定的就照原来的补
            decided = {}
    got = {}
    for item in getattr(res, "items", None) or []:
        spec = getattr(item, "spec", None)
        key = getattr(spec, "key", "")
        if not key:
            continue
        try:
            text = handoff.item_value(item, settings)
        except Exception:  # noqa: BLE001 - 一项拼不出就不补这一项
            text = ""
        if text:
            got[key] = text
    date_key = "order_date" if layout == "order" else "sign_date"
    for inbox_key, form_key in _INBOX_FIELDS + (("order_date", date_key),):
        hit = decided.get(inbox_key)
        if hit is not None and not hit.no:
            values[form_key] = hit.value            # 人定的：压过整理功能填的、表单预填的
        elif got.get(inbox_key) and not str(values.get(form_key) or "").strip() and not _shadowed(form_key, data):
            values[form_key] = got[inbox_key]
    hit = decided.get("transport")
    mode = transport_mode(hit.value) if hit is not None else ""
    if mode:
        values["delivery_mode"] = mode
    else:
        mode = transport_mode(got.get("transport"))
        if mode and not str(values.get("delivery_mode") or "").strip():
            values["delivery_mode"] = mode
    free = str(values.get("requirements") or "").strip() or str(data.get("requirements") or "").strip()
    if not free:
        for inbox_key, form_key in _INBOX_SHEET:
            hit = decided.get(inbox_key)
            if hit is not None:
                values[form_key] = "" if hit.no else hit.value
            elif got.get(inbox_key) and not str(values.get(form_key) or "").strip():
                values[form_key] = got[inbox_key]


def _decided_of(conn, order_id: int, inbox) -> dict:
    """这一单审单详情里人定的那几项（`handoff.decided_items`，连人答那几格记着的 `seen` 一起认）：{项的键: Decided}。
    没有结论、读不出都回空的（只是少压几格）。"""
    if inbox is None:
        return {}
    from bll.inbox import answers, handoff
    from bll.inbox.config import inbox_settings

    try:
        settings = inbox_settings()
    except Exception:  # noqa: BLE001
        settings = {}
    try:
        cells = answers.load(conn, int(order_id))
    except Exception:  # noqa: BLE001 - 读不出人答的那几格：只按证据认
        cells = {}
    try:
        return {d.key: d for d in handoff.decided_items(inbox, settings, cells)}
    except Exception as exc:  # noqa: BLE001
        _log(f"认不出人定的那几项 {order_id}: {exc!r}")
        return {}


def transport_mode(text) -> str:
    """收件箱「运输」那一项的值 → 合同的交货方式（甲方自提 / 乙方送货 / 工厂装柜）；认不出回空串。"""
    text = str(text or "").strip()
    for option, mode in _TRANSPORT_TO_MODE:
        if text.startswith(option):
            return mode
    return ""


def _num(text):
    from bll.numfmt import parse_num

    got = parse_num(text)
    if got is None:
        return None
    return int(got) if float(got).is_integer() else got


def _inbox_items(res) -> list[dict]:
    """收件箱从文本类原件里读到的逐行尺寸 → 表体（料单、合同价档都没有时才用）。要人核的那种不用。"""
    out: list[dict] = []
    for p in getattr(res, "products", None) or []:
        if not getattr(p, "row", False) or getattr(p, "review", False) or not p.has_size:
            continue
        out.append({"glass_no": str(p.no or ""), "product_config": str(p.name or ""),
                    "height_mm": _num(p.height), "width_mm": _num(p.width), "qty": _num(p.qty),
                    "area_m2": None, "unit_price": None, "amount": None, "remark": "",
                    "_ref": f"ai:{len(out)}"})
    return out


def _area(it: dict):
    h, w, q = it.get("height_mm"), it.get("width_mm"), it.get("qty")
    if h is None or w is None or q is None:
        return None
    return round(float(h) * float(w) * float(q) / 1e6, 4)


def _money(area, price):
    if area is None or price is None:
        return None
    return round(float(area) * float(price), 2)


def _apply_edits(data: dict, values: dict, edits: dict, *, priced: bool) -> None:
    """人填的字套进取数结果与表单值（表体按 `_ref`，产品名称按原来那个名字，交货方式与定金进表单值 / 取数结果）。"""
    changed = False
    configs = edits.get("configs") or {}
    for bucket in ("items", "contract_items"):
        for it in data.get(bucket) or []:
            key = "product_config" if bucket == "items" else "config"
            orig = str(it.get(key) or "")
            it["_orig_config"] = orig
            if orig in configs:
                it[key] = configs[orig]
    for it in data.get("items") or []:
        cells = (edits.get("items") or {}).get(str(it.get("_ref") or "")) or {}
        if not cells:
            continue
        size_changed = price_changed = False
        for role, text in cells.items():
            if role == "unit_price" and not priced:
                continue
            target = _ITEM_KEY.get(role)
            if not target:
                continue
            value = _num(text) if role in _NUMBER_ROLES else text
            if role in _NUMBER_ROLES and text.strip() and value is None:
                continue
            it[target] = value
            changed = True
            if role in ("height", "width", "qty"):
                size_changed = True
            elif role == "unit_price":
                price_changed = True
        if size_changed:
            it["area_m2"] = _area(it)
        if size_changed or price_changed:
            it["amount"] = _money(it.get("area_m2"), it.get("unit_price"))
    for it in data.get("contract_items") or []:
        cells = (edits.get("items") or {}).get(str(it.get("_ref") or "")) or {}
        if priced and "unit_price" in cells:
            value = _num(cells["unit_price"])
            if value is not None or not cells["unit_price"].strip():
                it["unit_price"] = value
                it["amount"] = _money(it.get("area_m2"), value)
                changed = True
    if changed:
        _retotal(data)
    fields = edits.get("fields") or {}
    if "delivery_mode" in fields:
        values["delivery_mode"] = fields["delivery_mode"]
    if priced and "deposit" in fields:
        values.pop("deposit_wan", None)
        data["deposit"] = _num(fields["deposit"])
        total = data.get("total_amount")
        data["balance"] = (round(float(total) - float(data["deposit"]), 2)
                           if total is not None and data["deposit"] is not None else None)


def _fill_derived(data: dict) -> None:
    """料单那一行没存面积（原件没有面积那一列）而宽高数量都在：面积按 高 × 宽 × 数量 ÷ 1e6 算（同整理页 `price_fill` 的实际面积），
    有单价再算金额，合计跟着重算。签过字的合同在场时（`contract_items` 有价档）逐片金额是故意空着的，一格不补。"""
    if data.get("contract_items"):
        return
    changed = False
    for it in data.get("items") or []:
        if it.get("area_m2") is None:
            area = _area(it)
            if area is not None:
                it["area_m2"] = area
                changed = True
        if it.get("amount") is None and it.get("area_m2") is not None and it.get("unit_price") is not None:
            it["amount"] = _money(it["area_m2"], it["unit_price"])
            changed = True
    if changed:
        _retotal(data)


def _retotal(data: dict) -> None:
    """表体改过之后合计重算（有一行缺就不给，铁律 3）。"""
    items = data.get("items") or []
    if items:
        def total(key):
            vals = [it.get(key) for it in items]
            return None if any(v is None for v in vals) else sum(float(v) for v in vals)
        data["total_qty"] = _num(total("qty"))
        area = total("area_m2")
        data["total_area"] = round(area, 4) if area is not None else None
        amount = total("amount")
        extras = [e.get("amount") for e in data.get("contract_extras") or []]
        if amount is not None and all(e is not None for e in extras):
            amount += sum(float(e) for e in extras)
        else:
            amount = None
        data["total_amount"] = round(amount, 2) if amount is not None else None
    else:
        tiers = data.get("contract_items") or []
        vals = [t.get("amount") for t in tiers] + [e.get("amount") for e in data.get("contract_extras") or []]
        data["total_amount"] = (round(sum(float(v) for v in vals), 2)
                                if vals and all(v is not None for v in vals) else None)
    deposit = data.get("deposit")
    total = data.get("total_amount")
    data["balance"] = round(float(total) - float(deposit), 2) if total is not None and deposit is not None else None


def _auto_quote(conn, order_id: int, data: dict, edits: dict) -> str:
    """勾了「自动报价」（2026-11-24）：表体里**没有单价**的那几行照价目表补基础单价（元/㎡，对不上的成本模型兜底，
    `quote_core.build_ledger`——报价页同一份算法），金额按这一行的面积乘、合计跟着重算。零模型。
    原件、聊天里写了价的行一个不动；人在预览上动过单价那一格的行不动（清空了也算动过）；签过字的合同价档在场时不跑
    （逐片金额是故意空着的，同 `_fill_derived`）。孔、门夹、副框这类附加计费照旧是原件那一套，不由这里补；
    价目表上的加价规则（按片、按孔这类）不写进单价，有的话那一句里说出多少钱。回那一格要说的一句；一行都没补空串。"""
    if data.get("contract_items"):
        return ""
    touched = {ref for ref, cells in ((edits or {}).get("items") or {}).items() if "unit_price" in (cells or {})}
    rows = [it for it in data.get("items") or []
            if it.get("unit_price") is None and str(it.get("_ref") or "") not in touched]
    if not rows:
        return ""
    from bll.formats.quote_sheet import price_rows
    from bll.pricing import engine

    try:
        # 照价目表算单价那一段与整理页「报价单」共用一份（`quote_sheet.price_rows`，2026-11-28）
        # 舍入、起算面积照公司库那一份（同报价页 `load_quote_params(conn=)`；缺省品牌与缺省利润系数在价表那一份里，2026-12-04）
        prices, extra_of = price_rows(rows, engine.load_tables(conn, order_id=int(order_id)),
                                      engine.load_quote_params(conn=conn))
    except Exception as exc:  # noqa: BLE001 - 价目表读不出：一行都不补，原因进日志（预览照常摆）
        _log(f"自动报价没算成 {order_id}: {exc!r}")
        return AUTO_QUOTE_MISSED.format(n=len(rows))
    filled = missed = 0
    extras = 0.0
    for it, price, extra in zip(rows, prices, extra_of):
        if price is None:
            missed += 1
            continue
        it["unit_price"] = _num(price)
        it["amount"] = _money(it.get("area_m2"), price)
        filled += 1
        if extra is not None:
            extras += float(extra)
    if filled:
        _retotal(data)
    from bll.numfmt import fmt_num

    bits = ([AUTO_QUOTE_FILLED.format(n=filled)] if filled else []) + (
        [AUTO_QUOTE_MISSED.format(n=missed)] if missed else []) + (
        [AUTO_QUOTE_EXTRAS.format(amount=fmt_num(round(extras, 2)))] if extras > 0.005 else [])
    return "，".join(bits)


def strip_prices(data: dict, values: dict) -> None:
    """没有看价权限：单价、金额、合计、定金一样都不留（预览里没有一个价钱，看价闸门照旧守着带价文书）。"""
    for bucket in ("items", "contract_items", "contract_extras"):
        for it in data.get(bucket) or []:
            it["unit_price"] = None
            it["amount"] = None
    for key in ("total_amount", "deposit", "balance"):
        data[key] = None
    data["priced_from_quote"] = 0
    for key in ("deposit_wan", "rebate"):
        values.pop(key, None)


def _filled_refs(items: list) -> None:
    """整理功能填出来的表体：一行认谁按编号（同编号的按第几个），重填之后人填过的那一格还落在同一片上。"""
    seen: dict = {}
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            continue
        no = str(it.get("glass_no") or "").strip()
        if not no:
            it["_ref"] = f"fill:#{i}"
            continue
        n = seen.get(no, 0)
        seen[no] = n + 1
        it["_ref"] = f"fill:{no}#{n}"


def _from_filled(conn, order_id: int, layout: str, filled: dict) -> tuple[dict, dict]:
    """底子是整理功能填出来的那一份（`contract_draft.filled_base`）：拷一份，表单预填与草稿只补空着的格。
    库里没有这一单抛 ValueError（同库里取数那一路的说法）。"""
    import copy

    row = conn.execute("SELECT id FROM orders WHERE id = ?", (int(order_id),)).fetchone()
    if row is None:
        raise ValueError("库里没有这一单。")
    data = copy.deepcopy(dict(filled.get("data") or {}))
    values = copy.deepcopy(dict(filled.get("values") or {}))
    data["items"] = [dict(it) for it in data.get("items") or [] if isinstance(it, dict)]
    _filled_refs(data["items"])
    try:
        library = _form_values(conn, int(order_id), layout)
    except Exception as exc:  # noqa: BLE001 - 表单预填拼不出就只用底子
        _log(f"表单预填拼不出 {order_id}: {exc!r}")
        library = {}
    for key, value in library.items():
        if str(value or "").strip() and not str(values.get(key) or "").strip() and not _shadowed(key, data):
            values[key] = value
    return data, values


#: 表单值 → 渲染器拿它顶掉的取数那一格（`v.get("sign_date") or data.get("order_date")` 这种写法，见各渲染器）。
#: 2026-12-03 用户「合同预览里出文件的和整理功能出的有时候不一样」：整理功能把订货时间填在 `data.order_date`、项目名称填在
#: `data.project_name`，表单那一格（`sign_date` / `project_name`）空着；预览「只补空着的格」时按表单的键看是空的，
#: 就把库里订单那一格（建单时敲的日子、简称）补了进去——渲染器又先认表单值，整理功能读出来的那一格被库里的顶掉。
_SHADOWS = {"customer": "customer", "sign_date": "order_date", "order_date": "order_date", "salesman": "manager",
            "preparer": "preparer", "delivery_date": "delivery_date", "requirements": "requirements",
            "project_name": "project_name", "statement_date": "statement_date"}


def _shadowed(key: str, data: dict) -> bool:
    """这一个表单键补进去会不会顶掉取数那一格已经有的值（有就不补：只补真空着的）。"""
    target = _SHADOWS.get(str(key))
    return bool(target) and bool(str((data or {}).get(target) or "").strip())


def collect(conn, order_id: int, layout: str, *, inbox=None, edits: dict | None = None,
            priced: bool = True, filled: dict | None = None, auto_quote: bool = True) -> tuple[dict, dict, dict]:
    """拼好交给渲染器的 (取数结果, 表单值, 人填的模板键)。库里没有这一单抛 ValueError（中文）。
    `filled`：整理功能填出来的那一份（2026-11-21，见文件头「直接填」）；不给就照库里的数零模型拼。
    `auto_quote`：这一单勾着「自动报价」时补没写单价的行（2026-11-24，`_auto_quote`）；外协单的底子不补（那一张是进价）。
    补了几行那一句放在取数结果的 `_auto_quote_said` 里（`build` 拿去摆在那一格数据里）。"""
    if filled:
        data, values = _from_filled(conn, int(order_id), layout, filled)
    else:
        from bll.exports_order import collect_order_sheet

        data, _missing = collect_order_sheet(conn, int(order_id))
        values = _form_values(conn, int(order_id), layout)
        if not data.get("items") and not data.get("contract_items") and inbox is not None:
            data["items"] = _inbox_items(inbox)
            if data["items"]:
                _retotal(data)
        for i, it in enumerate(data.get("items") or []):
            if not it.get("_ref"):
                it["_ref"] = f"line:{it['line_id']}" if it.get("line_id") is not None else f"row:{i}"
    for i, it in enumerate(data.get("contract_items") or []):
        it["_ref"] = f"tier:{i}"
    if not filled:
        _fill_derived(data)
    _inbox_values(inbox, values, data, layout, decided=_decided_of(conn, int(order_id), inbox))
    edits = _norm_edits(edits) if edits is not None else _empty_edits()
    if not priced:
        strip_prices(data, values)
    _apply_edits(data, values, edits, priced=priced)
    # 自动报价排在人填的字之后（2026-11-24）：人改过的产品名称照改过的去对价目表，人动过单价的那一格不补
    if auto_quote and auto_quote_on(edits) and auto_quote_usable(priced=priced, layout=layout):
        said = _auto_quote(conn, int(order_id), data, edits)
        if said:
            data["_auto_quote_said"] = said
    keys = {k: v for k, v in (edits.get("keys") or {}).items() if k not in _FIXED_KEYS}
    # 日期那几格人填的字交给表单值（渲染器照「2026 年 12 月 01 日」那样印，填的是约定就原样印），不原样贴进格子
    date_field = {"order_date": "order_date" if layout == "order" else "sign_date",
                  "delivery_date": "delivery_date", "statement_date": "statement_date"}
    for key in [k for k in keys if k in date_field]:
        said = keys.pop(key)
        if said.strip():
            values[date_field[key]] = said
    return data, values, keys


# ================================================================ 渲染、读回

@dataclass
class Cell:
    """预览上一格：摆的字、能不能填、填的时候编辑框里先放什么、空没空（标红）。"""

    text: str = ""
    kind: str = ""                 # key / field / item / config；空 = 不能填
    key: str = ""                  # 模板键 / 表单那一格 / 产品原来的名字
    ref: str = ""                  # 表体那一行认谁（item）
    role: str = ""                 # 表体那一格是哪一列（item）
    edit: str = ""                 # 编辑框里先放的字
    blank: bool = False            # 空着、人能在这儿填 → 标红
    multiline: bool = False
    choices: tuple = ()

    def target(self) -> dict:
        return {"kind": self.kind, "key": self.key, "ref": self.ref, "role": self.role}

    @property
    def editable(self) -> bool:
        return bool(self.kind)


@dataclass
class Sheet:
    title: str
    n_rows: int = 0
    n_cols: int = 0
    cells: dict = field(default_factory=dict)        # (行0, 列0) → Cell
    styles: dict = field(default_factory=dict)       # (行0, 列0) → 样式（同 Excel 页）
    merges: list = field(default_factory=list)       # (行0, 列0, 跨行, 跨列)
    widths: dict = field(default_factory=dict)       # 列0 → Excel 字符宽
    heights: dict = field(default_factory=dict)      # 行0 → 磅
    truncated: bool = False


@dataclass
class Preview:
    ok: bool
    said: str = ""                 # 没拼成的原因（数据 / 结果）
    order_id: int | None = None
    layout: str = DEFAULT_LAYOUT
    sheets: list = field(default_factory=list)
    path: str = ""
    priced: bool = True
    #: 底子是整理功能填出来的那一份（2026-11-21）：那一份草稿、旁边的编号对照图、几点填的
    filled: bool = False
    bubbles: str = ""
    made_at: str = ""
    #: 摆出来之后那一格数据里要多说的一句事实（外协单：有几行在合同上没对上）
    note: str = ""
    #: 外协单确认窗要摆的那一份（`outsource_doc.Choice`，2026-11-23）：能挑的行、抬头那几格、按产品的单价、确认过没有。
    #: 只有外协单那一种有；没拼成（一行都没勾）也带着
    outsource: object = None
    #: 这一单勾着「自动报价」没有（2026-11-24，`auto_quote_on`）；界面那一格照它摆勾
    auto_quote: bool = False

    @property
    def blanks(self) -> int:
        return sum(1 for s in self.sheets for c in s.cells.values() if c.blank)


def note_of(preview) -> str:
    """预览上那一格数据：还空着几格，加上这一张自己要说的那一句事实（没有就只有前一半）；外协单还没确认过再接一截。"""
    if preview is None or not getattr(preview, "ok", False):
        return ""
    parts = [blanks_said(preview.blanks), str(getattr(preview, "note", "") or "")]
    if outsource_unconfirmed(preview):
        from bll.inbox import outsource_doc

        parts.append(outsource_doc.UNCONFIRMED)
    return "，".join(p for p in parts if p)


def outsource_unconfirmed(preview) -> bool:
    """眼前这一张是外协单、而且人还没确认过（或确认之后工艺审核判外协的那几片变了）。界面那一层照它弹确认窗、
    「存进本单」之前拦一下（2026-11-23 用户：「外协单生成的时候要自动弹出让用户进行确认和内容补写，以防工艺审查出问题」）。"""
    choice = getattr(preview, "outsource", None)
    return (preview is not None and getattr(preview, "layout", "") == OUTSOURCE and choice is not None
            and not getattr(choice, "confirmed", False))


def preview_dir(order_id: int) -> Path:
    """拼出来的那一份落哪儿：`<data_root>/cache/doc_preview/<哪个库>/<单>/`。

    网页版（绑了请求上下文，`bll/context`）一个进程几个人：每人一个子目录（`…/<哪个库>/web/<人>/<单>/`）——
    看不看得到价拼出来的不一样，落在同一个文件上就是这个人「存进本单」存走另一个人那一份。电脑版没绑上下文，路径逐字照旧。"""
    from bll import context
    from bll.config import data_path
    from bll.store.db_identity import db_key

    key = re.sub(r"[^0-9A-Za-z_.-]+", "_", str(db_key() or "local"))[:80] or "local"
    ctx = context.current()
    if ctx is not None:
        who = context.user_slug(ctx.server_id, ctx.username)
        return Path(data_path("cache", "doc_preview", key, "web", who, str(int(order_id))))
    return Path(data_path("cache", "doc_preview", key, str(int(order_id))))


def _renderer(layout: str):
    """这一种版式用谁填：这家公司换过的用通用填写器照公司那一份模板（2026-12-03；取不到模板抛 ValueError），否则原来那个。"""
    import importlib

    from bll.formats.any_export import company_renderer

    own = company_renderer(layout)
    if own is not None:
        return own
    if layout == OUTSOURCE:
        from bll.exports_outsource_xls import render_outsource_sheet

        return render_outsource_sheet
    from bll.formats.any_export import _SHEET_RENDERERS

    mod, name = _SHEET_RENDERERS[layout]
    return getattr(importlib.import_module(mod), name)


def _collect_outsource(conn, oid: int, *, inbox, edits, priced: bool, filled):
    """外协单的数：合同那一份（连人在合同预览上填的字）照工艺审核挑出外协的那几片（`outsource_doc.collect`，零模型）。
    回 `outsource_doc.Made`；库里没有这一单抛 ValueError。`edits` = 外协单自己那一行上人填的字（不给就从库里读）。"""
    from bll.inbox import outsource_doc

    base, values, base_keys = collect(conn, oid, DEFAULT_LAYOUT, inbox=inbox, edits=load_edits(conn, oid),
                                      priced=priced, filled=filled, auto_quote=False)
    if edits is None:
        edits = load_edits(conn, oid, form_key=outsource_doc.FORM_KEY)
    return outsource_doc.collect(base, values, base_keys, review=getattr(inbox, "review", None),
                                 edits=_norm_edits(edits), priced=priced)


def build(conn, order_id: int, layout: str = DEFAULT_LAYOUT, *, inbox=None, priced: bool | None = None,
          edits: dict | None = None, filled: dict | None = None) -> Preview:
    """拼一张预览。`inbox` = 这一单的收件结论（界面线程上算好交过来的那一份；没有就不补收件箱的项）；
    `priced` 不给就照这个账号能不能看价；`edits` 不给就从库里读。读坏了 / 渲不出照实说原因，不抛。
    `filled` = 整理功能填出来的那一份（`contract_draft.filled_base`，2026-11-21）；没有看价权限时不用它（那一份带着价钱）。
    `layout` 是外协单（`OUTSOURCE`，2026-11-22）时：底子照旧是合同那一份，挑出人勾的那几片（没勾过就是工艺审核判外协的，
    `edits` 是外协单自己那一行）；一行能挑的都没有、一行都没勾照实说一句、不摆表。确认窗要摆的那一份挂在 `Preview.outsource`。"""
    from bll import errtext
    from bll.exports_contract import price_free
    from bll.exports_piece_sheet import preview_marks

    layout = norm_order_layout(layout)
    oid = int(order_id)
    if priced is None:
        try:
            from bll.auth.service import can_see_price

            priced = bool(can_see_price())
        except Exception:  # noqa: BLE001 - 判不出看价权限按没有（同看价闸门）
            priced = False
    note = ""
    choice = None
    auto_on = False
    try:
        if not priced:
            filled = None
        if layout == OUTSOURCE:
            made = _collect_outsource(conn, oid, inbox=inbox, edits=edits, priced=priced, filled=filled)
            choice = made.choice
            if not made.ok:
                return Preview(False, made.said, order_id=oid, layout=layout, priced=priced, outsource=choice)
            data, values, keys, note = made.data, made.values, {}, made.note
        else:
            if edits is None:
                edits = load_edits(conn, oid)
            data, values, keys = collect(conn, oid, layout, inbox=inbox, edits=edits, priced=priced, filled=filled)
            note = str(data.pop("_auto_quote_said", "") or "")
            auto_on = auto_quote_on(edits)
    except ValueError as exc:
        return Preview(False, errtext.said(exc), order_id=oid, layout=layout, priced=priced)
    if filled and _answers_changed(conn, oid, filled):
        note = "，".join(x for x in (note, ANSWERS_CHANGED) if x)
    out_dir = preview_dir(oid)
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return Preview(False, errtext.said(exc), order_id=oid, layout=layout, priced=priced, outsource=choice)
    tmp = out_dir / f"{layout}.{os.getpid()}.{id(data)}.tmp.xlsx"
    final = out_dir / f"{layout}.xlsx"
    try:
        render = _renderer(layout)
        with preview_marks(keys) as marks:
            if priced:
                render(data, values, out_path=tmp, allow_empty=True)
            else:
                with price_free():
                    render(data, values, out_path=tmp, allow_empty=True)
            notes = _marks_by_sheet(marks)
        os.replace(tmp, final)
    except (ValueError, OSError, PermissionError) as exc:
        try:
            tmp.unlink()
        except OSError:
            pass
        return Preview(False, errtext.said(exc), order_id=oid, layout=layout, priced=priced, outsource=choice)
    try:
        sheets = read_sheets(final, notes, data=data, values=values, keys=keys, priced=priced)
    except Exception as exc:  # noqa: BLE001 - 读不回来照实说
        _log(f"读不回预览：{exc!r}")
        return Preview(False, errtext.said(exc), order_id=oid, layout=layout, priced=priced, outsource=choice)
    # 编号对照图是合同那一份的（整单每一片都画着）：外协单存进本单时不带它
    bubbles = "" if layout == OUTSOURCE else str((filled or {}).get("bubbles") or "")
    return Preview(True, "", order_id=oid, layout=layout, sheets=sheets, path=str(final), priced=priced,
                   filled=bool(filled), bubbles=bubbles, made_at=str((filled or {}).get("made_at") or ""), note=note,
                   outsource=choice, auto_quote=auto_on)


def _answers_changed(conn, order_id: int, filled: dict) -> bool:
    """整理功能填的那一份底子填完之后，审单详情里人答的改过没有（`contract_draft.answers_stale`）。读不出当没改过。"""
    from bll.formats import contract_draft as cd

    try:
        return cd.answers_stale(filled, *cd.answers_now(conn, int(order_id)))
    except Exception as exc:  # noqa: BLE001 - 判不出就不标
        _log(f"判不出审单详情改没改过 {order_id}: {exc!r}")
        return False


def _marks_by_sheet(marks) -> dict:
    """渲染时记下的格子 → {工作表名: {"ph": [...], "body": [...]}}（落盘前把工作表对象换成名字）。"""
    out: dict = {}
    for ws, row, col, keys, blank in marks.placeholders:
        out.setdefault(ws.title, {"ph": [], "body": []})["ph"].append((row - 1, col - 1, list(keys), list(blank)))
    for ws, row, kind, ref, cols, vals in marks.body:
        out.setdefault(ws.title, {"ph": [], "body": []})["body"].append((row - 1, kind, ref, dict(cols), dict(vals)))
    return out


# ---------------------------------------------------------------- 读回来

def _decimals(number_format: str) -> int | None:
    fmt = str(number_format or "")
    if fmt in ("", "General"):
        return None
    m = re.search(r"\.(0+)", fmt)
    return len(m.group(1)) if m else 0


def _shown(value, number_format: str = "") -> str:
    from bll.numfmt import cell_text, fmt_num

    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, (int, float)):
        dec = _decimals(number_format)
        if dec is None:
            return fmt_num(value, 4)
        return f"{float(value):.{dec}f}"
    return cell_text(value)


def read_sheets(path, notes: dict, *, data: dict, values: dict, keys: dict, priced: bool) -> list[Sheet]:
    """落好的那一份 xlsx → 每一张表一份 `Sheet`（字、样式、合并、列宽行高、哪一格能填、空没空）。"""
    from openpyxl import load_workbook

    from bll.excel import session

    wb = load_workbook(str(path), data_only=False)
    out: list[Sheet] = []
    for ws in wb.worksheets:
        n_rows = min(int(ws.max_row or 0), MAX_ROWS)
        n_cols = min(int(ws.max_column or 0), MAX_COLS)
        sheet = Sheet(title=ws.title, n_rows=n_rows, n_cols=n_cols,
                      truncated=int(ws.max_row or 0) > MAX_ROWS or int(ws.max_column or 0) > MAX_COLS)
        raw: dict = {}
        fmts: dict = {}
        for r_i, row in enumerate(ws.iter_rows(max_row=n_rows, max_col=n_cols)):
            for c_i, cell in enumerate(row):
                if cell.value is not None:
                    raw[(r_i, c_i)] = cell.value
                    fmts[(r_i, c_i)] = cell.number_format
                st = session._xlsx_cell_style(cell)    # noqa: SLF001 - 同 Excel 页那一份读法
                if st:
                    sheet.styles[(r_i, c_i)] = st
        sheet.merges, sheet.widths, sheet.heights = session._xlsx_layout(ws, n_rows, n_cols)   # noqa: SLF001
        computed = eval_formulas(raw)
        for pos, value in raw.items():
            if isinstance(value, str) and value.startswith("="):
                value = computed.get(pos)
            sheet.cells[pos] = Cell(text=_shown(value, fmts.get(pos, "")))
        _mark(sheet, ws, notes.get(ws.title) or {}, data=data, values=values, keys=keys, priced=priced)
        out.append(sheet)
    return out


def _cell(sheet: Sheet, pos) -> Cell:
    got = sheet.cells.get(pos)
    if got is None:
        got = sheet.cells[pos] = Cell()
    return got


def _mark(sheet: Sheet, ws, note: dict, *, data: dict, values: dict, keys: dict, priced: bool) -> None:
    """渲染时记下的格子 → 这一张表上哪几格能填、编辑框里先放什么、空没空。"""
    from bll.exports_piece_sheet import cell_after_label, row_of, text_of

    for r0, c0, cell_keys, blank_keys in note.get("ph") or []:
        if r0 >= sheet.n_rows or c0 >= sheet.n_cols:
            continue
        cell = _cell(sheet, (r0, c0))
        mine = [k for k in cell_keys if not k.startswith("company_")]
        if mine and set(mine) <= _PICKUP_KEYS:
            mode = text_of(values.get("delivery_mode"))
            cell.kind, cell.key = "field", "delivery_mode"
            cell.edit = mode if mode in DELIVERY_MODES else ""
            cell.choices = DELIVERY_MODES
            cell.blank = mode not in DELIVERY_MODES
            continue
        editable = [k for k in mine if k not in _FIXED_KEYS]
        if not priced:
            # 没有看价权限：外协单附加计费那一行的单价与总价两格不能填（同表体的单价那一列）
            editable = [k for k in editable if not _PRICE_KEY_RE.match(k)]
        if not editable:
            continue
        key = next((k for k in editable if k in blank_keys), editable[0])
        cell.kind, cell.key = "key", key
        cell.multiline = key in _MULTILINE_KEYS
        cell.edit = _key_text(key, data=data, values=values, keys=keys)
        cell.blank = key in blank_keys or (key in _DATE_KEYS and not cell.edit.strip())
    items = {str(it.get("_ref")): it for it in (data.get("items") or []) + (data.get("contract_items") or [])}
    for r0, kind, ref, cols, vals in note.get("body") or []:
        if r0 >= sheet.n_rows:
            continue
        if kind == "group":
            if ref is None:
                continue
            # 产品名称那一格在哪一列由渲染器记（合同 / 订单 / 明细是整行第一格；外协单是「产品名称」那一列）
            cell = _cell(sheet, (r0, max(0, int(cols.get("config") or 1) - 1)))
            cell.kind, cell.key = "config", str(ref)
            cell.edit = text_of(vals.get("config"))
            cell.blank = not cell.edit
            continue
        ref = str(ref or "")
        if not ref or ref not in items:
            continue                        # 汇总行（合同那一张「具体尺寸见明细」）：逐片在明细那一张改
        tier = ref.startswith("tier:")
        roles = ("unit_price",) if tier else _ITEM_ROLES
        for role in roles:
            col = cols.get(role)
            if not col or col - 1 >= sheet.n_cols:
                continue
            if role in _PRICE_ROLES and not priced:
                continue
            cell = _cell(sheet, (r0, col - 1))
            value = vals.get(role)
            cell.kind, cell.ref, cell.role = "item", ref, role
            cell.edit = text_of(value) if role == "glass_no" else _shown(value)
            cell.blank = value is None or (isinstance(value, str) and not value.strip())
    row = row_of(ws, "付款方式") if priced else 0
    if row:
        target = cell_after_label(ws, row, "预付定金")
        if target is not None and target.row - 1 < sheet.n_rows and target.column - 1 < sheet.n_cols:
            cell = _cell(sheet, (target.row - 1, target.column - 1))
            cell.kind, cell.key = "field", "deposit"
            cell.edit = _shown(target.value) if not isinstance(target.value, str) else str(target.value)
            cell.blank = target.value is None or (isinstance(target.value, str) and not target.value.strip())


def _key_text(key: str, *, data: dict, values: dict, keys: dict) -> str:
    """编辑框里先放的字：人填过的照人填的；没填过的照现在印着的那个值（格子里标签后面那一截）。"""
    from bll.exports_piece_sheet import text_of

    if key in keys:
        return str(keys[key])
    if key == "requirements":
        from bll.exports_piece_sheet import build_requirements

        return build_requirements(data, values)[0]
    if key == "order_date":
        return text_of(values.get("sign_date")) or text_of(values.get("order_date")) or text_of(data.get("order_date"))
    return text_of(values.get(key)) or text_of(data.get(key))


# ---------------------------------------------------------------- 公式（对账单的面积与金额是公式，openpyxl 写的没有缓存值）

_REF_RE = re.compile(r"\$?([A-Z]{1,3})\$?(\d+)")
_RANGE_RE = re.compile(r"\$?([A-Z]{1,3})\$?(\d+):\$?([A-Z]{1,3})\$?(\d+)")
#: COUNTBLANK 与空串（2026-11-22 外协单：`=IF(单价="","",面积*单价)`、`=IF(COUNTBLANK(单价…)>0,"",SUM(总价…))`——
#: 单价空着时总价空着、不印 0）
_FUNCS = {"IF", "SUM", "MAX", "MIN", "ROUND", "ABS", "COUNTBLANK"}
#: 公式里的空串 `""`：算出来是它的那一格就是空的（交回 None）；拿它比的是「那一格空没空」
_EMPTY = ""


def _col_index(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def eval_formulas(raw: dict) -> dict:
    """{(行0, 列0): 值} 里的公式格 → 算好的值（算不出是 None）。只认模板里写的那几样（四则、比大小、IF / SUM / MAX / MIN /
    ROUND / ABS / COUNTBLANK、空串 `""`、格子与区域引用）；认不出的公式一律 None——宁可空着，不拿猜的数顶（铁律 3）。"""
    memo: dict = {}

    def value_of(pos, depth=0):
        if pos in memo:
            return memo[pos]
        v = raw.get(pos)
        if isinstance(v, str) and v.startswith("="):
            memo[pos] = None                      # 先占位，循环引用算不出
            got = _eval_one(v[1:], value_of, depth + 1) if depth < 50 else None
            memo[pos] = got
            return got
        if isinstance(v, bool):
            return None
        if isinstance(v, (int, float)):
            return float(v)
        from bll.numfmt import parse_num

        return parse_num(v) if isinstance(v, str) and v.strip() else None

    return {pos: value_of(pos) for pos, v in raw.items() if isinstance(v, str) and v.startswith("=")}


def _eval_one(expr: str, value_of, depth: int):
    cells: dict = {}
    ranges: dict = {}

    def range_sub(m):
        name = f"_r{len(ranges)}"
        ranges[name] = ((int(m.group(2)) - 1, _col_index(m.group(1))), (int(m.group(4)) - 1, _col_index(m.group(3))))
        return name

    def ref_sub(m):
        name = f"_c{len(cells)}"
        cells[name] = (int(m.group(2)) - 1, _col_index(m.group(1)))
        return name

    text = _RANGE_RE.sub(range_sub, expr)
    text = _REF_RE.sub(ref_sub, text)
    text = text.replace("<>", "!=")
    text = re.sub(r"(?<![<>!=])=(?!=)", "==", text)
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError:
        return None

    def blank(v) -> bool:
        return v is None or (isinstance(v, str) and v == _EMPTY)

    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return float(node.value)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value == _EMPTY:
            return _EMPTY
        if isinstance(node, ast.Name):
            if node.id in cells:
                return value_of(cells[node.id], depth)
            raise ValueError(node.id)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            v = ev(node.operand)
            return None if blank(v) else (-v if isinstance(node.op, ast.USub) else v)
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
            a, b = ev(node.left), ev(node.right)
            if blank(a) or blank(b):
                return None
            if isinstance(node.op, ast.Add):
                return a + b
            if isinstance(node.op, ast.Sub):
                return a - b
            if isinstance(node.op, ast.Mult):
                return a * b
            return None if b == 0 else a / b
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            a, b = ev(node.left), ev(node.comparators[0])
            op = node.ops[0]
            if (isinstance(a, str) or isinstance(b, str)) and isinstance(op, (ast.Eq, ast.NotEq)):
                # 跟空串比：问的是另一边那一格空没空（`G7=""`）
                same = blank(a) and blank(b)
                return 1.0 if same == isinstance(op, ast.Eq) else 0.0
            if blank(a) or blank(b):
                return None
            table = {ast.Lt: a < b, ast.Gt: a > b, ast.LtE: a <= b, ast.GtE: a >= b, ast.Eq: a == b, ast.NotEq: a != b}
            got = table.get(type(op))
            if got is None:
                raise ValueError("op")
            return 1.0 if got else 0.0
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id.upper() in _FUNCS:
            fn = node.func.id.upper()
            if fn == "IF":
                if len(node.args) != 3:
                    raise ValueError("IF")
                cond = ev(node.args[0])
                if blank(cond):
                    return None
                return ev(node.args[1] if cond else node.args[2])
            vals: list = []
            empties = 0
            for arg in node.args:
                if isinstance(arg, ast.Name) and arg.id in ranges:
                    (r0, c0), (r1, c1) = ranges[arg.id]
                    for r in range(min(r0, r1), max(r0, r1) + 1):
                        for c in range(min(c0, c1), max(c0, c1) + 1):
                            v = value_of((r, c), depth)
                            if v is not None:
                                vals.append(v)
                            else:
                                empties += 1
                elif fn == "COUNTBLANK":
                    raise ValueError("COUNTBLANK")       # 只认区域
                else:
                    v = ev(arg)
                    if blank(v):
                        return None
                    vals.append(v)
            if fn == "COUNTBLANK":
                return float(empties)
            if fn == "SUM":
                return sum(vals)
            if fn == "ROUND":
                if len(vals) != 2:
                    raise ValueError("ROUND")
                return round(vals[0], int(vals[1]))
            if fn == "ABS":
                return abs(vals[0]) if len(vals) == 1 else None
            if not vals:
                return None
            return max(vals) if fn == "MAX" else min(vals)
        raise ValueError(type(node).__name__)

    try:
        got = ev(tree)
    except (ValueError, TypeError, ZeroDivisionError, RecursionError):
        return None
    return None if blank(got) else got


# ================================================================ 存进本单

def save_into_order(conn, order_id: int, path, *, name: str, progress=None, layout: str = "",
                    extra: str = "", out: dict | None = None) -> tuple[bool, str]:
    """把现在这一份预览存成这一单的一份文件（落导出目录、登记 `converted`、上云；同收件箱合同草稿「存进本单」）。
    回 (成没成, 那一句结果)。`layout` 给了、「AI 规矩」里有管这一种单据的「文件起名」规则（2026-11-14，`bll/naming.py`）
    就照它起名（客户、项目、订单号取这一单的）；没有照原来的名字（`name` + 时间）。
    `extra`：整理功能填的那一份旁边的编号对照图（2026-11-21），跟着拷过去、一起登记。
    `out`：给了就把登记成的文件编号与文件名写进去（`file_id` / `name`，2026-12-09 订单助手「放进已制合同」要它）。"""
    import shutil

    from bll import clock, naming
    from bll.exports import export_root, fresh_path
    from bll.store import stores

    src = Path(str(path or ""))
    if not src.is_file():
        return False, SAVE_FAILED.format(why="这一份预览已经不在了。")
    if str(layout or "") == OUTSOURCE:
        # 外协单照厂里那十几份的起法：两位年月日 + 外协厂家 + 外协单（外协厂家取人在这一张上填的）
        from bll.inbox import outsource_doc

        stem = outsource_doc.saved_stem(load_edits(conn, order_id, form_key=outsource_doc.FORM_KEY))
    else:
        stem = naming.saved_stem(layout, conn=conn, order_id=order_id) if layout else None
    if stem:
        dest = fresh_path(Path(export_root()) / f"{stem}.xlsx")
    else:
        safe = "".join("_" if ch in '\\/:*?"<>|' else ch for ch in str(name or "")).strip() or f"单{int(order_id)}"
        dest = fresh_path(Path(export_root()) / f"{safe}_{clock.stamp()}.xlsx")
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
    except OSError as exc:
        from bll import errtext

        return False, SAVE_FAILED.format(why=errtext.said(exc))
    # 外协单存进这一单的「外协」页签（2026-12-07 用户第 8 条：单据类型外协资料，不在「文件」页签里列，
    # 由人在那个页签上挑给哪几位外协看）；别的版式照旧登记成转格式产物
    outsource = str(layout or "") == OUTSOURCE
    if outsource:
        from bll.store.customer_overview import OUTSOURCE_FILE_KIND

        kind = OUTSOURCE_FILE_KIND
    else:
        kind = "converted"
    kwargs = {"order_id": int(order_id), "doc_kind": kind}
    if progress is not None:
        kwargs["progress"] = progress
    fid = stores.register_export(conn, dest, **kwargs)
    if fid is None:
        return False, SAVE_FAILED.format(why="登记这份文件时出错了。")
    if out is not None:
        out["file_id"] = int(fid)
        out["name"] = dest.name
    where = "并上云" if _in_cloud(conn, dest) else "（还没上云）"
    said = f"已存进{'这一单的外协' if outsource else '本单'}{where}：{dest.name}。"
    pic = Path(str(extra or ""))
    if extra and pic.is_file():
        try:
            from bll.dwg.bubbles import companion_path

            target = companion_path(dest)
            shutil.copyfile(pic, target)
            if stores.register_export(conn, target, order_id=int(order_id), doc_kind="converted") is None:
                said += "编号对照图没存进去：登记时出错了。"
            else:
                said += f"编号对照图：{target.name}。"
        except Exception as exc:  # noqa: BLE001 - 对照图没跟上不拖黄单据那一句
            _log(f"编号对照图没跟着存 {pic}: {exc!r}")
            said += "编号对照图没存进去。"
    return True, said


def _in_cloud(conn, path) -> bool:
    """刚登记的这份上没上成云（`register_export` 上云失败只进日志、不抛；同 `activity/file_fetch.export_in_cloud`）。"""
    try:
        row = conn.execute("SELECT oss_key FROM files WHERE src_path = ? ORDER BY id DESC LIMIT 1",
                           (str(path),)).fetchone()
    except Exception as exc:  # noqa: BLE001 - 只为说准一句话
        _log(f"查有没有上云失败 {path}: {exc!r}")
        return False
    if row is None:
        return False
    try:
        return bool(str(row["oss_key"] or "").strip())
    except (KeyError, IndexError, TypeError):
        return bool(str(row[0] or "").strip())


def drop_cache(order_id: int) -> None:
    """这一单的预览缓存删掉（删了只进日志）。"""
    d = preview_dir(order_id)
    try:
        for p in d.iterdir():
            try:
                p.unlink()
            except OSError as exc:
                _log(f"删不掉 {p}: {exc!r}")
    except OSError:
        return


__all__ = ["FORM_KEY", "LAYOUTS", "DEFAULT_LAYOUT", "OUTSOURCE", "DELIVERY_MODES", "Cell", "Sheet", "Preview",
           "layout_titles", "order_layout_titles", "norm_layout", "norm_order_layout", "form_key_for", "note_of",
           "outsource_unconfirmed", "load_edits", "save_edit", "save_outsource_choice", "collect", "build", "read_sheets", "eval_formulas",
           "strip_prices", "save_into_order", "drop_cache", "preview_dir", "SAVE_LABEL", "blanks_said", "AUTO",
           "FILL_LABEL", "REFILL_LABEL", "FILL_FAILED", "filling_said"]
