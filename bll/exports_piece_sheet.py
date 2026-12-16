"""锦绣前程自家单据的「逐片表体 xlsx」**渲染**公共件（2026-09-14）。

对应关系：`bll/parsers/piece_table.py` 是**读**这种表体的公共件，本模块是**写**。
两边认的是同一张表，所以两边都**按表头文字定位列**、都认「产品名称：」分组行与「合计」行，
绝不写死行号列号——厂里两种单据的列位本来就不一样：

    加工承揽合同  编号 | 高度H（mm） | 宽度W（mm） | 数 量/片 | 面积/㎡ | 单价 元/㎡ | 金 额/元 ‖ 加工要求
    订单          序号 | 编号 | 规格(高度/宽度 两行表头) | 数量（块） | 平方米 | 单价（元/㎡） | 金额（元） ‖ 备注/加工要求

用它的两个模块：
- `bll/exports_contract_xls.py`：《加工承揽合同》（`templates/加工承揽合同.xlsx`）
- `bll/exports_order_xls.py`：《订单》（`templates/订单.xlsx`）

两处都**只是版式**，取数一律走 `bll/exports_order.collect_order_sheet` 那一份
（Word 版大合同也是它），所以同一单出几份单据，数字不可能对不上。
两张表上写法相同的格子也只写一份：交货时间那一格（`delivery_text`，2026-10-04 第五波 W21 从两处
逐字相同的两份收到这里）。

三条踩出来的口径（别退回去）
----------------------------
1. **整表重排，不用 `insert_rows`**：openpyxl 3.1.5 的 insert_rows / delete_rows
   **不跟着挪合并区**（实测），而这两张表都从表体一路合并到表尾（最右那栏「加工要求」
   是一整块），挪错一格整张表就垮了。
2. **重排时最右那一栏不能跟着清空**：「加工要求」整块的正文就写在块的第一格里，
   照着别的列一起 blank 就整栏没了。
3. **合并格在 Excel 里不会自动撑高**，块装不下就把字裁掉（账号印一半）。所以按
   **填完之后的全文**估行数，不够就多留几行表体。
   同一条毛病 2026-09-17 在**产品名称那一行**上又犯了一次（用户报「产品名称过长、框过小，
   第二行被遮挡」）：那一行是整行合并 + 自动换行，行高却是从模板原样抄来的固定值，
   而真实配置动辄 60 个字。`fit_row_height` 按合并宽度算行数、把行高加够，
   短名字仍守模板那份高度（只加不减）。**以后凡是往合并格里写不定长的文字，都要过这一句。**

自带读法（2026-12-16 用户选「导出时自带读法」）：`render_sheet` / `fill_placeholders` 收一个 `reading`
（`bll/formats/own_reading.Marks`），边摆边记表头、每一行是哪一种（分组 / 尺寸档 / 附加计费 / 小计 / 合计）、抬头哪一格是什么，
渲染器 `wb.save` 之前写进文件属性；读回来（`column_map.read_material`）核得上就照它读、不问模型。
"""

from __future__ import annotations

import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from bll.numfmt import fmt_num

_PLACEHOLDER_RE = re.compile(r"\{\{\s*([\w.]+)\s*\}\}")

GROUP_PREFIX = "产品名称："
_GROUP_ANCHOR = "产品名称"
_TOTAL_ANCHOR = "合计"
_SUBTOTAL_ANCHOR = "小计"
_HEAD_SCAN_ROWS = 12
#: 合同写汇总行时，「编号」列写的那句话（真实单据写的是「4米以内具体尺寸见明细」，
#: 米数是价格档，我们手里没有，就不编——只说去看明细）
SEE_DETAIL = "具体尺寸见明细"

#: 列角色 → 表头关键词（判据与 `bll/parsers/piece_table` 读的时候一致）。
#: 顺序有讲究：先认更specific的（「序号」在「编号」前判，否则「序号」会被 endswith 认成编号）。
_COL_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("seq", ("序号",)),
    ("glass_no", ("编号",)),
    ("height", ("高度",)),
    ("width", ("宽度",)),
    ("qty", ("数量", "数 量")),
    ("area", ("面积", "平方米")),
    ("unit_price", ("单价",)),
    ("amount", ("金额", "金 额")),
)


# ---------------------------------------------------------------- 预览（2026-11-04 资源页「文件」页签下面的合同预览）

@dataclass
class PreviewMarks:
    """预览那一趟渲染时记下的东西（`bll/inbox/doc_preview.py`）。**没开预览时这一份不存在，渲染逐字照旧。**

    - `keys`：人在预览上填的字（模板键 → 字），`fill_placeholders` 照它换、`build_requirements` 拿它当「加工要求」整栏；
    - `placeholders`：每一个带 `{{键}}` 的格子 (工作表, 行, 列, 这一格的键, 其中空着的键)；
    - `body`：表体每一行 (工作表, 行, 种类 piece / group, 这一行认谁, {角色: 列}, {角色: 写进去的值})。
    工作表记的是对象不是名字（`render_sheet` 最后才把新表改回模板那张的名字），读名字由调用方在落盘前做。
    """

    keys: dict = field(default_factory=dict)
    placeholders: list = field(default_factory=list)
    body: list = field(default_factory=list)


_PREVIEW: ContextVar = ContextVar("piece_sheet_preview", default=None)


@contextmanager
def preview_marks(keys: dict | None = None):
    """在这一段里渲染的单据记下格子位置、套用人填的字（只给预览用；线程各自一份，contextvar）。"""
    marks = PreviewMarks(keys={str(k): str(v) for k, v in (keys or {}).items()})
    token = _PREVIEW.set(marks)
    try:
        yield marks
    finally:
        _PREVIEW.reset(token)


def preview_now():
    """这一趟渲染是不是预览那一趟：是就回那一份 `PreviewMarks`（往里记格子），不是回 None。
    给不走 `render_sheet` 的渲染件用（`bll/exports_outsource_xls`：外协单的表体是它自己摆的）。"""
    return _PREVIEW.get()


def squash(text) -> str:
    return "".join(str(text or "").split())


def text_of(value) -> str:
    return "" if value is None else str(value).strip()


def num_cell(value):
    """写进单元格的数值：None 保持 None（**格子空着，绝不写 0**），整数去掉 .0。"""
    if value is None or value == "":
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return str(value)
    return int(f) if f.is_integer() else round(f, 4)


def delivery_text(values: dict, data: dict) -> str:
    """交货时间那一格：日期按「2026 年 09 月 30 日」印；填的是约定（「定金到账后 15 天」）就原样印；
    空着印空格模板，不编日子（铁律 3）。

    合同与订单两张表同一句，**只此一份**（2026-10-04 第五波 W21：原先 `exports_contract_xls.delivery_text`
    与 `exports_order_xls._delivery_text` 逐字各一份）。`values` 是表单那边已经 `text_of` 过的值。
    """
    from bll.exports_order import zh_date   # 局部 import：exports_order 是取数那一层，别让它反过来依赖版式

    text = values.get("delivery_date") or text_of(data.get("delivery_date"))
    if not text:
        return "    年    月    日"
    if re.match(r"^\d{4}-\d{1,2}-\d{1,2}", text):
        return zh_date(text, blank="")
    return text


# ---------------------------------------------------------------- 表体的行

def build_body_rows(data: dict) -> list[dict]:
    """取数结果 → 表体的行。三种：

    - `group`：「产品名称：<配置>」独占一行，管到下一个同类行为止；
    - `piece`：一行一片；没有料单时退化成合同价档那一行——尺寸档写在「编号」列
      （合同原文就是「3米以内具体尺寸见料单」），高度 / 宽度 / 数量留空；
    - `extra`：附加计费行（调弧 / 粘附框…），单价写成「300元/个」的**文本**，
      **不进单价列的数值**——那一列是「元/㎡」，塞进去会让人按面积单价去核，会核错。
    """
    rows: list[dict] = []
    last_config = None
    for it in data.get("items") or []:
        config = text_of(it.get("product_config"))
        if config != last_config:
            rows.append({"kind": "group", "config": config, "orig": it.get("_orig_config", config)})
            last_config = config
        rows.append({
            "kind": "piece", "ref": it.get("_ref"),
            "glass_no": text_of(it.get("glass_no")),
            "height": num_cell(it.get("height_mm")),
            "width": num_cell(it.get("width_mm")),
            "qty": num_cell(it.get("qty")),
            "area": num_cell(it.get("area_m2")),
            "unit_price": num_cell(it.get("unit_price")),
            "amount": num_cell(it.get("amount")),
            # 料单上这一片的图号与备注：原有的几张单据不用，出单格式里有「图号」「备注」那一列的表照它写（2026-12-15）
            "drawing_no": text_of(it.get("drawing_no")),
            "remark": text_of(it.get("remark")),
            # 程序按尺寸算的那几行没取整的面积与金额（`price_fill.EXACT_*`）：小计照它加（`with_subtotals`），
            # 同合同那一张的汇总行与合计一个口径（2026-11-14 武清：原先明细小计 56.5667、合同汇总 56.5669）
            "area_exact": _exact(it, "_area_exact", "area_m2"),
            "amount_exact": _exact(it, "_amount_exact", "amount"),
        })
    if not rows:
        for r in data.get("contract_items") or []:
            config = text_of(r.get("config"))
            if config != last_config:
                rows.append({"kind": "group", "config": config, "orig": r.get("_orig_config", config)})
                last_config = config
            rows.append({
                "kind": "piece", "ref": r.get("_ref"), "glass_no": text_of(r.get("size_tier")), "tier": True,
                "height": None, "width": None, "qty": None,
                "area": num_cell(r.get("area_m2")),
                "unit_price": num_cell(r.get("unit_price")),
                "amount": num_cell(r.get("amount")),
            })
    rows.extend(_extra_rows(data))
    return rows


def _exact(it: dict, exact_key: str, key: str) -> float | None:
    """这一行没取整的那个数（`price_fill.EXACT_AREA` / `EXACT_AMOUNT`）；行里那一格空着、或没有没取整的，回 None（照印出来的加）。"""
    if it.get(key) is None or it.get(exact_key) is None:
        return None
    try:
        return float(it.get(exact_key))
    except (TypeError, ValueError):
        return None


#: 整笔收的附加计费项的单位（「运费 1 项」）：这几种不写「共计」与「元/项」
_LUMP_UNITS = {"项", "次", "式", "批", "车", "笔", "趟"}


def _extra_rows(data: dict) -> list[dict]:
    out: list[dict] = []
    for r in data.get("contract_extras") or []:
        unit = text_of(r.get("unit"))
        price = num_cell(r.get("unit_price"))
        qty = num_cell(r.get("qty"))
        name = text_of(r.get("name"))
        # 整笔收的那一项（运费 7500 元、1 项）：只写名字与金额，不写「共计1项」「7500元/项」
        # （2026-10-19 比对组组6 员工合同：「运费 | | 7500」；按米、按个计的照旧「粘附框共计156.55米 | 12元/米」）
        lump = unit in _LUMP_UNITS and (qty is None or qty == 1)
        fee_name, fee_qty = name, ""
        if qty is not None and unit and "共计" not in name and not lump:
            name = f"{name}共计{qty}{unit}"
            fee_qty = f"{qty}{unit}"
        out.append({
            "kind": "extra", "glass_no": name, "fee_name": fee_name, "fee_qty": fee_qty,
            "price_text": f"{price}元/{unit}" if price is not None and unit and not lump else "",
            "amount": num_cell(r.get("amount")),
        })
    return out


def build_summary_rows(data: dict) -> list[dict]:
    """料单明细 → **合同表体的汇总行**（合同 + 明细那种形式，2026-09-14 用户
    「合同+明细是比较常见的形式」）。

    真实的《合同+明细》里，合同那一张写的是「产品名称 + 4米以内具体尺寸见明细 +
    数量 / 面积 / 单价 / 金额」，逐片尺寸挂在「明细」那一张上。这里按
    **（配置, 单价）** 并行——同一配置不同价必须分行，真实合同上就是两行（465 / 495）。

    「编号」列只写 `具体尺寸见明细`：真实单据写的是「4米以内」这种**价格档**，
    档位的米数我们手里没有，不编（铁律 3）。

    有一行缺面积 / 缺金额，这一组的那一列就整个留空——半真半假的合计比空着危险。
    没有料单明细（只有合同价档）时退回 `build_body_rows`：那本来就是档位粒度。
    """
    items = data.get("items") or []
    if not items:
        return build_body_rows(data)
    if data.get("contract_items"):
        # 逐片明细与签过字的合同价档**都在**（2026-09-28）：格式页读了一份按价档签的 Excel 合同 +
        # 客户料单；接单页那条路在「逐片金额与签过字的合同对不上」时也这么给（`exports_order`）。
        # 按逐片重算的钱哪怕差一分也是改客户的合同——合同这一张照原件的价档摆，逐片留给明细那一张。
        return build_body_rows({**data, "items": []})
    groups: dict[tuple, dict] = {}
    order: list[tuple] = []
    for it in items:
        key = (text_of(it.get("product_config")), it.get("unit_price"))
        g = groups.get(key)
        if g is None:
            g = groups[key] = {"config": key[0], "unit_price": num_cell(key[1]),
                               "qty": 0, "area": 0.0, "amount": 0.0,
                               "qty_missing": 0, "area_missing": 0, "amount_missing": 0}
            order.append(key)
        for field_name, src_key in (("qty", "qty"), ("area", "area_m2"), ("amount", "amount")):
            value = it.get(src_key)
            if value is None:
                g[field_name + "_missing"] += 1
            else:
                # 程序算的那几行加没取整的（同 `with_subtotals` 与合计，2026-11-14）
                exact = _exact(it, "_" + field_name + "_exact", src_key) if field_name != "qty" else None
                g[field_name] += exact if exact is not None else float(value)
    rows: list[dict] = []
    last_config = None
    for key in order:
        g = groups[key]
        if g["config"] != last_config:
            rows.append({"kind": "group", "config": g["config"]})
            last_config = g["config"]
        rows.append({
            "kind": "piece", "glass_no": SEE_DETAIL, "tier": True,
            "height": None, "width": None,
            "qty": None if g["qty_missing"] else num_cell(g["qty"]),
            "area": None if g["area_missing"] else num_cell(round(g["area"], 4)),
            "unit_price": g["unit_price"],
            "amount": None if g["amount_missing"] else num_cell(round(g["amount"], 2)),
        })
    rows.extend(_extra_rows(data))
    return rows


# ---------------------------------------------------------------- 加工要求栏

def contract_config() -> dict:
    """config/forms.yaml 的 contract 段。读不到就给空 dict——配置坏了不该拦住出单。"""
    from bll.config import load_forms_config

    try:
        return (load_forms_config() or {}).get("contract") or {}
    except Exception:                                   # noqa: BLE001
        return {}


def order_sheet_labels() -> tuple[tuple[str, str], ...]:
    """印进「加工要求」栏的下单信息项：(键, 中文标签)，顺序按配置。

    键表在 `config/forms.yaml` 的 `contract.order_sheet_in_requirements`（铁律 4），
    标签直接取表单自己的 label（同一份配置，改一处两处都变）。配置里没写就退回
    `exports_contract.OPTIONAL_LABELS` 的顺序——老配置照样能出文书。
    """
    from bll.exports_contract import OPTIONAL_LABELS

    cfg = contract_config()
    keys = [str(k) for k in (cfg.get("order_sheet_in_requirements") or []) if str(k).strip()]
    if not keys:
        return OPTIONAL_LABELS
    labels: dict[str, str] = {}
    for group in cfg.get("groups") or []:
        for f in group.get("fields") or []:
            key = str(f.get("key") or "")
            if key:
                labels[key] = str(f.get("label") or key)
    fallback = dict(OPTIONAL_LABELS)
    return tuple((k, labels.get(k) or fallback.get(k) or k) for k in keys)


_NUMBERED_LINE_RE = re.compile(r"^\s*\d+\s*[、.．]")


def number_requirement_lines(text: str) -> str:
    """订单「备注」栏的加工要求按「1、2、3」编号（本厂资料 `contract_wording.order_numbered`，2026-10-19 比对组组7：
    员工开的订单与空白订单模板预印的都编着号；加工承揽合同按 10-16 拍板不编号）。开头的项目名称 / 膜系 / 膜面几行不编
    （厂里单据上它们写在编号工艺前面，同 `bll/rules/program.HEAD_NAMES`），第一个空行往后（「下单信息：」那一块）不编；
    已经编着号的一个字不动。"""
    lines = str(text or "").splitlines()
    if any(_NUMBERED_LINE_RE.match(ln) for ln in lines):
        return str(text or "")
    out: list[str] = []
    n = 0
    stopped = False
    for ln in lines:
        s = ln.strip()
        if not s:
            stopped = True
            out.append(ln)
            continue
        if stopped or (n == 0 and s.startswith(("项目名称", "膜系", "膜面"))):
            out.append(ln)
            continue
        n += 1
        out.append(f"{n}、{s}")
    return "\n".join(out)


def build_requirements(data: dict, values: dict) -> tuple[str, bool]:
    """「加工要求」栏的正文。返回 (正文, **有没有真的加工口径**)。

    = 项目名称 + 这一单的加工要求原文（合同 / 料单表尾 / 任务单备注，
    `exports_order.requirements_text`）+ 下单信息表里**答了的**项。
    两段之间空一行、下单信息带小标题，免得和原文的编号串在一起。
    一条都没有就返回空串——正式单据上宁可空着，也不印没人说过的加工口径（铁律 3）。

    第二个返回值**不算项目名称**：项目名称是「这批活是谁的」，不是加工口径；
    只有它而没有别的，这一栏对车间就是空的，得如实列进缺项。
    """
    marks = _PREVIEW.get()
    if marks is not None and "requirements" in marks.keys:
        # 预览上人把「加工要求」整栏改过（2026-11-04）：就印他写的那一栏，不再拼项目名称与下单信息
        said = str(marks.keys["requirements"])
        return said, bool(said.strip())
    lines: list[str] = []
    free = text_of(values.get("requirements")) or text_of(data.get("requirements"))
    if free:
        lines.extend(line.rstrip() for line in free.splitlines() if line.strip())
    # 项目名称在原件里折过行（格子里换了行）时并成一行（2026-10-14 真跑：折下来的那一截在加工要求里印了两遍）
    project = " ".join((text_of(values.get("project_name")) or text_of(data.get("project_name"))).split())
    if project:
        # **原文里已经有「项目名称：…」那一行就先摘掉**（2026-09-18 真跑看到的）：
        # 提示词里写着「项目名称单独填，别写进加工要求」，模型仍会顺手抄一遍，于是正式合同上
        # 那一行印两遍。摘的时候不看值——两行写着不同的项目名，比印两遍同一个还糟，
        # 该作数的是结构化的那一格。`project` 为空时一行不摘：那时原文那一行是唯一的来源。
        # 那一行**连同它折下来的续行**一起摘：紧跟着的、整行就是项目名称里一截的那几行也摘掉
        folded = "".join(project.split())
        kept: list[str] = []
        after_label = False
        for ln in lines:
            bare = "".join(ln.split())
            if bare.startswith("项目名称："):
                after_label = True
                continue
            if after_label and bare and bare in folded:
                continue
            after_label = False
            kept.append(ln)
        lines = kept
        # 真实开出去的单据（samples/26.8.13 山东冠鲁、26.8.19 米兰之窗，以及空白的
        # `订单.xls` 里预印的提示）这一栏第一行写的就是「项目名称：…」——同一批玻璃
        # 配同一个项目，车间靠它认活。
        lines.insert(0, f"项目名称：{project}")
    sheet_lines: list[str] = []
    for key, label in order_sheet_labels():
        text = text_of(values.get(key))
        if text:
            sheet_lines.append(f" {label}：{text}")
    mode = text_of(values.get("delivery_mode"))
    address = text_of(values.get("delivery_address"))
    if mode == "乙方送货" and address:
        sheet_lines.append(f" 送货至：{address}")
    if sheet_lines:
        if lines:
            lines.append("")
        lines.append("下单信息：")
        lines.extend(sheet_lines)
    return "\n".join(lines), bool(free or sheet_lines)


# ---------------------------------------------------------------- 模板的行列角色

@dataclass
class Layout:
    """模板这张表的行列角色（全部按锚文本找出来，不写死）。行列号都从 1 起。"""

    head_row: int
    group_row: int
    total_row: int
    block_row: int
    block_col: int
    block_end_row: int
    ncols: int
    cols: dict = field(default_factory=dict)
    #: 模板里「小计」那一行（明细表每个产品一行小计）；0 = 这张表没有小计
    subtotal_row: int = 0

    @property
    def body_rows(self) -> int:
        return self.total_row - self.group_row

    @property
    def table_last_col(self) -> int:
        """表体最右边那一列（「加工要求」栏左边一列）。"""
        return max(1, self.block_col - 1)


def locate(ws, *, what: str = "这张表", block: bool = True) -> Layout:
    """找出模板的行列角色。模板被改坏了就抛 ValueError（中文人话）。

    `block=False` = **这种单据本来就没有「加工要求 / 备注」那一栏**（对账单就是：
    金额就是最后一列）。缺省仍是 True——那道护栏对合同 / 订单 / 明细是有用的，
    它们真要有地方放加工要求，栏没了要当场说，不能默默印一份没有加工要求的合同。
    没有这一栏时 `block_col` 记成 `ncols + 1`（「最后一列的再右边」），于是
    `render_sheet` 里那两段 `range(1, block_col)` / `range(block_col, ncols + 1)`
    自然就是「表体全清、块那边什么都不做」，那边一行都不用改。
    """
    group_row = 0
    for r in range(1, min(ws.max_row, _HEAD_SCAN_ROWS) + 1):
        if squash(ws.cell(row=r, column=1).value).startswith(_GROUP_ANCHOR):
            group_row = r
            break
    if not group_row:
        raise ValueError(f"{what}的模板里找不到「产品名称」那一行（表体从它开始）。")

    total_row = subtotal_row = 0
    for r in range(group_row + 1, ws.max_row + 1):
        first = squash(ws.cell(row=r, column=1).value)
        if not subtotal_row and first == _SUBTOTAL_ANCHOR:
            subtotal_row = r              # 明细表每个产品一行小计
        if first == _TOTAL_ANCHOR:
            total_row = r
            break
    if not total_row:
        raise ValueError(f"{what}的模板里找不到「合计」行。")

    # 表头：从「产品名称」往上找带「高度」「宽度」的那一 / 两行（订单与明细是两行表头）
    head_row = group_row - 1
    ncols = ws.max_column
    cols: dict[str, int] = {}
    for r in range(max(1, group_row - 3), group_row):
        for c in range(1, ncols + 1):
            text = squash(ws.cell(row=r, column=c).value)
            if not text:
                continue
            for role, words in _COL_RULES:
                if role in cols:
                    continue
                if any(w in text for w in words):
                    cols[role] = c
                    break
    for role in ("height", "width", "qty", "area", "unit_price", "amount"):
        if role not in cols:
            raise ValueError(f"{what}的模板表头里找不到「{role}」那一列（按表头文字认列）。")

    # 「加工要求」栏 = 金额右边那一栏。**不按文字找**：加工承揽合同上那一格写着
    # 「加工要求：」，订单上写「备注」，明细上什么标题都没有（直接就是正文）——
    # 位置是三张表唯一一致的判据（2026-09-14 对三份原版逐格核对）。
    block_col = cols["amount"] + 1
    if block_col > ncols and block:
        raise ValueError(f"{what}的模板里「金额」右边没有栏位，放不下加工要求。")
    block_row = group_row
    block_end_row = block_row
    for rng in ws.merged_cells.ranges:
        if rng.min_row == block_row and rng.min_col == block_col:
            block_end_row = max(block_end_row, rng.max_row)

    return Layout(head_row=head_row, group_row=group_row, total_row=total_row,
                  block_row=block_row, block_col=block_col, block_end_row=block_end_row,
                  ncols=ncols, cols=cols, subtotal_row=subtotal_row)


# ---------------------------------------------------------------- 「加工要求」栏够不够长

def block_capacity_lines(ws, layout: Layout) -> tuple[int, float]:
    """(表体以外这一栏还能容多少行, 这一栏一行大约多少个汉字)。

    栏尾那几行（合计 / 付款方式 / 备注…）也在块里，比表体行高，按 1.5 行估。
    列宽是字符数，一个汉字约两个字符。纯版式估算，不是业务参数。
    """
    footer_rows = max(0, layout.block_end_row - layout.total_row + 1)
    from openpyxl.utils import get_column_letter

    width = 0.0
    for c in range(layout.block_col, layout.ncols + 1):
        dim = ws.column_dimensions.get(get_column_letter(c))
        if dim is not None and dim.width:
            width += float(dim.width)
    return int(footer_rows * 1.5), max(6.0, width / 2.0)


def merged_width(ws, first_col: int, last_col: int) -> float:
    """一片合并格横跨的列宽合计（Excel 的「字符位」，一个汉字约两位）。"""
    from openpyxl.utils import get_column_letter

    width = 0.0
    for c in range(first_col, last_col + 1):
        dim = ws.column_dimensions.get(get_column_letter(c))
        width += float(dim.width) if (dim is not None and dim.width) else 8.43
    return width


def fit_row_height(ws, row: int, text: str, width: float,
                   base: float | None, font_size: float | None = None) -> None:
    """一行文字折行之后撑不开的话，把行高加够。

    **合并格在 Excel 里不会自动撑高**（CLAUDE.md 2026-09-14 已为「加工要求」那一块记过一次）：
    产品名称那一行是整行合并 + 自动换行，行高却是从模板那一行原样抄来的固定值。
    真实配置动辄 70 多个字（「19mm超白钢化均质+1.52SGP（透明）+…」），
    合并宽度约 92 个字符位只装得下一行——**第二行就被裁掉，人看到的是半截产品名**
    （2026-09-17 用户报「产品名称过长，框过小，第二行被遮挡」）。

    行高按「模板那一行的高度 + 多出来的行数 × 单行高」给：模板那份高度里含着上下留白，
    直接乘行数会偏高，而单行高按字号估（11pt 约 14.3）够用。**只加不减**——
    模板给得比算出来的高，说明那是排版留的，别动它。
    """
    # 留 5% 余量：格子左右有边距，字体也不是每个字都正好半位 / 整位。
    # **宁可高一点**——高了只是白一条，矮了就是把字裁掉，而那正是这条要修的毛病。
    lines = block_lines(text, max(6.0, float(width) * 0.95 / 2.0))
    if lines <= 1:
        return
    line_h = max(14.0, float(font_size or 11.0) * 1.3)
    want = (float(base) if base else line_h) + (lines - 1) * line_h
    now = ws.row_dimensions[row].height
    if not now or float(now) < want:
        ws.row_dimensions[row].height = round(want, 1)


def block_lines(text: str, chars_per_line: float) -> int:
    """一段文字按列宽折行之后大概占几行（估算，只用来决定表体留多少行）。"""
    n = 0
    per = max(1.0, float(chars_per_line))
    for line in str(text or "").splitlines():
        width = sum(1.0 if ord(ch) < 0x2E80 else 2.0 for ch in line) / 2.0
        n += max(1, int(-(-width // per)))
    return n


# ---------------------------------------------------------------- 整表重排

#: 明细少的时候表体最多留这么多空行（纯版式，不是业务参数）
_MAX_PAD_ROWS = 12


def with_subtotals(body: list[dict], layout: Layout) -> list[dict]:
    """在每个产品分组的末尾插一行「小计」（明细表的版式，合同与订单没有这一行）。

    小计的数**从这一组真正印出去的那几行加出来**，不另找一个来源；
    有一行缺数量 / 面积 / 金额，小计的那一列就留空——半真半假的小计比空着危险（铁律 3）。
    程序按尺寸算的那几行加**没取整的**面积与金额（`area_exact` / `amount_exact`，2026-11-14 武清）：合同那一张的汇总行与合计
    本来就照没取整的加（2026-10-16 员工的 Excel 是公式、SUM 加的是没取整的），小计照印出来的四位小数加，同一组两张表上差一两个万分位
    （合同 56.5669、明细小计 56.5667）。
    """
    out: list[dict] = []
    group: list[dict] = []

    def flush() -> None:
        if not group:
            return
        sums = {}
        for role in ("qty", "area", "amount"):
            values = [r.get(role) if r.get(role) is None or r.get(role + "_exact") is None else r.get(role + "_exact")
                      for r in group]
            # 金额到分（同合同那一张的汇总行）；面积、数量照旧四位
            sums[role] = (None if any(v is None for v in values)
                          else num_cell(round(sum(float(v) for v in values), 2 if role == "amount" else 4)))
        out.append({"kind": "subtotal", **sums})
        group.clear()

    for row in body:
        if row["kind"] == "group":
            flush()
            out.append(row)
        elif row["kind"] == "piece":
            group.append(row)
            out.append(row)
        else:                              # 附加计费行：不进小计（按个 / 按米，不是这一组的面积）
            flush()
            out.append(row)
    flush()
    return out


def copy_sheet_into(wb, src, title: str):
    """把**别的工作簿**里的一张表原样复制进 `wb`（openpyxl 不支持跨簿移表）。

    跨簿不能复制 `cell._style`（那是指向源工作簿样式表的下标），只能逐项复制解析好的
    样式对象。合同 + 明细要出成一个工作簿两张表，就靠这个。
    """
    from copy import copy

    dst = wb.create_sheet(title)
    for row in src.iter_rows():
        for cell in row:
            out = dst.cell(row=cell.row, column=cell.column)
            out.value = cell.value
            out.font = copy(cell.font)
            out.border = copy(cell.border)
            out.fill = copy(cell.fill)
            out.alignment = copy(cell.alignment)
            out.number_format = cell.number_format
    for rng in src.merged_cells.ranges:
        dst.merge_cells(str(rng))
    for key, dim in src.column_dimensions.items():
        if dim.width:
            dst.column_dimensions[key].width = dim.width
    for key, dim in src.row_dimensions.items():
        if dim.height:
            dst.row_dimensions[key].height = dim.height
    dst.page_setup.orientation = src.page_setup.orientation
    dst.page_setup.paperSize = src.page_setup.paperSize
    dst.page_setup.fitToWidth = src.page_setup.fitToWidth
    dst.page_setup.fitToHeight = src.page_setup.fitToHeight
    if src.sheet_properties.pageSetUpPr is not None:
        dst.sheet_properties.pageSetUpPr.fitToPage = src.sheet_properties.pageSetUpPr.fitToPage
    for attr in ("left", "right", "top", "bottom", "header", "footer"):
        setattr(dst.page_margins, attr, getattr(src.page_margins, attr))
    dst.print_area = src.print_area
    return dst


#: 表体里数字格的显示格式（2026-10-16 比对组）：员工的合同面积 4 位、单价与金额 2 位（「180.00」「13900.57」）。
#: 原先一律「常规」——从委外单读来的金额印成「18492.0689」，单价印成「180」
NUMBER_FORMATS = {"area": "0.0000", "unit_price": "0.00", "amount": "0.00"}


def _put_number(cell, role: str, value) -> None:
    """写一格；是数字就按它那一列的显示格式（`NUMBER_FORMATS`）。字（「300元/个」、公式）照原样写。"""
    cell.value = value
    fmt = NUMBER_FORMATS.get(role)
    if fmt and isinstance(value, (int, float)) and not isinstance(value, bool):
        cell.number_format = fmt


def _copy_cell(src, dst) -> None:
    from copy import copy

    dst.value = src.value
    dst._style = copy(src._style)  # noqa: SLF001 - 同一个工作簿里的样式索引，跨表复制有效


def _blank_like(src, dst) -> None:
    from copy import copy

    dst.value = None
    dst._style = copy(src._style)  # noqa: SLF001


#: 模板的列角色 → 读法里的列（`column_map.ROLES`）：「面积」那一列是这一行的面积合计（宽 × 高 × 数量，含最低计费面积）
_READ_ROLES = {"seq": "seq", "glass_no": "glass_no", "height": "height_mm", "width": "width_mm", "qty": "qty",
               "area": "total_area_m2", "unit_price": "unit_price", "amount": "amount"}


def header_rows(ws, layout: Layout) -> tuple[int, int]:
    """表头从第几行起、占几行（订单、明细是两行表头）：「产品名称」上面三行里写着列名的那几行（同 `locate` 认列的那几个词）。"""
    rows = [r for r in range(max(1, layout.group_row - 3), layout.group_row)
            if any(c and any(w in squash(ws.cell(row=r, column=c).value) for w in words)
                   for role, words in _COL_RULES for c in [layout.cols.get(role)])]
    first = min(rows) if rows else layout.group_row - 1
    return first, layout.group_row - first


def _mark_row(reading, ws, r: int, data: dict, cols: dict) -> None:
    """表体这一行记进读法：分组、小计、附加计费、尺寸档（汇总行）照种类记；一片玻璃宽高都写成数的不记（读的时候照列读），
    宽高没写全的记成「没写全宽高的玻璃」。"""
    kind = data.get("kind")
    if kind == "group":
        reading.item(ws, r, "group", config=1)
    elif kind == "subtotal":
        reading.item(ws, r, "subtotal", **({"amount": cols["amount"]} if "amount" in cols else {}))
    elif kind == "extra":
        name = text_of(data.get("glass_no"))
        if not name:
            return
        # 名目记「共计」前那几个字（「粘附框共计30米」记「粘附框」）：真模型读回自家合同交的就是这样（组8 那几盘录音），
        # 比对也按这几个字认（`fee_key`）
        refs: dict = {"name": (1, text_of(data.get("fee_name")) or name)}
        if data.get("fee_qty"):
            refs["qty"] = (1, str(data["fee_qty"]), "共计")
        if data.get("price_text") and "unit_price" in cols:
            refs["unit_price"] = cols["unit_price"]
        if data.get("amount") is not None and "amount" in cols:
            refs["amount"] = cols["amount"]
        reading.item(ws, r, "fee", **refs)
    elif kind == "piece":
        if data.get("tier"):
            label = {"label": cols["glass_no"]} if "glass_no" in cols and text_of(data.get("glass_no")) else {}
            reading.item(ws, r, "tier", **label)
        elif not (isinstance(data.get("height"), (int, float)) and isinstance(data.get("width"), (int, float))):
            reading.item(ws, r, "unsized")


def render_sheet(wb, src, layout: Layout, body: list[dict], totals: dict,
                 block_text: str = "", *, reading=None) -> Layout:
    """按 `body` 的行数重排表体，把结果写进一张新表并顶掉模板那张。返回**新表**的行列角色。
    `reading`（`own_reading.Marks`）：记下表头、每一行是哪一种、合计行（见文件头「自带读法」）。

    为什么整表重排而不是 `insert_rows`：见模块文件头第 1 条。
    """
    from openpyxl.utils import get_column_letter

    group_row, total_row = layout.group_row, layout.total_row
    ncols = layout.ncols
    if layout.subtotal_row:
        body = with_subtotals(body, layout)
    extra_lines, chars = block_capacity_lines(src, layout)
    # 「加工要求」那一块要按**填完之后**的全文算行数（模板抬头与栏尾的收款账户也占行），
    # 不然算少了，尾巴那几行会被合并格裁掉——看上去就是账号印了一半。
    block_full = str(src.cell(row=layout.block_row, column=layout.block_col).value or "")
    if block_text:
        block_full = block_full.replace("{{requirements}}", block_text)
    # 表体至少留够模板原有的行数（空白表就是那么多格，短了看着像缺了一块），但**最多留
    # `_MAX_PAD_ROWS` 行**：明细那张空白表画了 30 行，一张三片玻璃的明细拖着 27 行空格子很难看。
    n_body = max(len(body), min(layout.body_rows, _MAX_PAD_ROWS),
                 block_lines(block_full, chars) - extra_lines)
    offset = n_body - layout.body_rows

    dst = wb.create_sheet("__out__")
    detail_style_row = group_row + 1 if layout.body_rows > 1 else group_row
    cols = layout.cols

    for r in range(1, group_row):                       # 表头以上原样搬
        for c in range(1, ncols + 1):
            _copy_cell(src.cell(row=r, column=c), dst.cell(row=r, column=c))
        if src.row_dimensions[r].height:
            dst.row_dimensions[r].height = src.row_dimensions[r].height

    marks = _PREVIEW.get()
    if reading is not None:
        first, span = header_rows(src, layout)
        reading.table(dst, first, span, {_READ_ROLES[k]: c for k, c in cols.items() if k in _READ_ROLES})
    seq = 0
    for i in range(n_body):
        r = group_row + i
        data = body[i] if i < len(body) else None
        kind = (data or {}).get("kind")
        if kind == "group":
            style_row = group_row
        elif kind == "subtotal" and layout.subtotal_row:
            style_row = layout.subtotal_row
        else:
            style_row = detail_style_row
        for c in range(1, layout.block_col):
            _blank_like(src.cell(row=style_row, column=c), dst.cell(row=r, column=c))
        # 最右那一栏（加工要求整块）不清空：正文在块的第一格里，见文件头第 2 条
        for c in range(layout.block_col, ncols + 1):
            if i == 0:
                _copy_cell(src.cell(row=layout.block_row, column=c), dst.cell(row=r, column=c))
            else:
                _blank_like(src.cell(row=detail_style_row, column=c), dst.cell(row=r, column=c))
        if src.row_dimensions[style_row].height:
            dst.row_dimensions[r].height = src.row_dimensions[style_row].height
        if data is None:
            continue
        if reading is not None:
            _mark_row(reading, dst, r, data, cols)
        if kind == "group":
            said = GROUP_PREFIX + (data.get("config") or "")
            cell = dst.cell(row=r, column=1)
            cell.value = said
            dst.merge_cells(start_row=r, start_column=1, end_row=r,
                            end_column=layout.table_last_col)
            # 真实玻璃配置动辄 70 多个字，一行装不下——**合并格不会自己撑高**，
            # 不加这一句第二行就被裁掉，人看到的是半截产品名（2026-09-17 用户报的）
            # 宽度在**模板那张表**上量：新表的列宽是这个循环跑完之后才拷过去的
            fit_row_height(dst, r, said, merged_width(src, 1, layout.table_last_col),
                           src.row_dimensions[group_row].height, cell.font.size)
            if marks is not None:
                marks.body.append((dst, r, "group", data.get("orig"), {"config": 1},
                                   {"config": data.get("config") or ""}))
            continue
        if kind == "subtotal":
            dst.cell(row=r, column=1).value = _SUBTOTAL_ANCHOR
            for role in ("qty", "area", "amount"):
                if role in cols:
                    _put_number(dst.cell(row=r, column=cols[role]), role, data.get(role))
            _merge_through(dst, r, cols.get("qty"))
            continue
        if kind == "extra":
            # 附加计费行：名字要横着写得下（「粘附框共计156.55米」），真实合同就是并一格的
            dst.cell(row=r, column=1).value = data.get("glass_no") or None
            if "unit_price" in cols:
                dst.cell(row=r, column=cols["unit_price"]).value = data.get("price_text") or None
            if "amount" in cols:
                _put_number(dst.cell(row=r, column=cols["amount"]), "amount", data.get("amount"))
            _merge_through(dst, r, cols.get("unit_price"))
            continue
        seq += 1
        if "seq" in cols:
            dst.cell(row=r, column=cols["seq"]).value = seq
        if "glass_no" in cols:
            dst.cell(row=r, column=cols["glass_no"]).value = data.get("glass_no") or None
        for role in ("height", "width", "qty", "area", "unit_price", "amount"):
            if role in cols:
                _put_number(dst.cell(row=r, column=cols[role]), role, data.get(role))
        if marks is not None:
            roles = ("glass_no", "height", "width", "qty", "area", "unit_price", "amount")
            marks.body.append((dst, r, "piece", data.get("ref"),
                               {role: cols[role] for role in roles if role in cols},
                               {role: data.get(role) for role in roles}))
        if data.get("height") is None and data.get("width") is None and data.get("qty") is None:
            # 尺寸档那种行（「6米以内具体尺寸见料单」）：高度 / 宽度 / 数量本来就没有，
            # 真实合同把前几列并成一格让那句话写得下（samples/26.8.13 山东冠鲁实测）。
            # 格子里 wrap 是开的、行高固定，不并就只印得出「6米以内具体尺」半句。
            _merge_through(dst, r, cols.get("area"))
        elif "glass_no" in cols and data.get("glass_no"):
            # 编号写了两行（弯钢玻璃编号下面一行写半径「R3256」，2026-10-16 照员工开的 ALA 合同）、或者编号长到
            # 一格里折了行：行高是模板那一行抄来的固定值，**不加高第二行就被裁掉**（同产品名称那一行）
            no_cell = dst.cell(row=r, column=cols["glass_no"])
            fit_row_height(dst, r, str(data["glass_no"]),
                           merged_width(src, cols["glass_no"], cols["glass_no"]),
                           src.row_dimensions[style_row].height, no_cell.font.size)

    for r in range(total_row, src.max_row + 1):         # 合计行及以下整体下移
        new_r = r + offset
        for c in range(1, ncols + 1):
            _copy_cell(src.cell(row=r, column=c), dst.cell(row=new_r, column=c))
        if src.row_dimensions[r].height:
            dst.row_dimensions[new_r].height = src.row_dimensions[r].height
    new_total = total_row + offset
    for role, key in (("qty", "qty"), ("area", "area"), ("amount", "amount")):
        if role in cols:
            _put_number(dst.cell(row=new_total, column=cols[role]), role, totals.get(key))
    if reading is not None:
        reading.item(dst, new_total, "total", **{role: cols[role] for role in ("qty", "area", "amount") if role in cols})

    def shift(row: int) -> int:
        if row <= group_row:
            return row
        return row + offset if row >= total_row else row

    for rng in list(src.merged_cells.ranges):           # 表体里的已按分组重建，其余平移
        if rng.min_row >= group_row and rng.max_row < total_row:
            continue
        dst.merge_cells(start_row=shift(rng.min_row), start_column=rng.min_col,
                        end_row=shift(rng.max_row), end_column=rng.max_col)

    for c in range(1, ncols + 1):
        letter = get_column_letter(c)
        dim = src.column_dimensions.get(letter)
        if dim is not None and dim.width:
            dst.column_dimensions[letter].width = dim.width
    dst.page_setup.orientation = src.page_setup.orientation
    dst.page_setup.paperSize = src.page_setup.paperSize
    dst.page_setup.fitToWidth = src.page_setup.fitToWidth
    dst.page_setup.fitToHeight = src.page_setup.fitToHeight
    if src.sheet_properties.pageSetUpPr is not None:
        dst.sheet_properties.pageSetUpPr.fitToPage = src.sheet_properties.pageSetUpPr.fitToPage
    for attr in ("left", "right", "top", "bottom", "header", "footer"):
        setattr(dst.page_margins, attr, getattr(src.page_margins, attr))
    dst.print_area = f"A1:{get_column_letter(ncols)}{src.max_row + offset}"

    title = src.title
    wb.remove(src)
    dst.title = title
    return Layout(head_row=layout.head_row, group_row=group_row, total_row=new_total,
                  block_row=group_row, block_col=layout.block_col,
                  block_end_row=layout.block_end_row + offset, ncols=ncols, cols=cols)


def _merge_through(ws, row: int, stop_col: int | None) -> None:
    """把这一行的第 1 列并到 `stop_col` 前一列（stop_col 是第一列要留着的）。"""
    if not stop_col or stop_col <= 2:
        return
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=stop_col - 1)


# ---------------------------------------------------------------- 填值

#: 占位符 → 读法里的抬头字段（`table_rows.FIELD_KINDS`）；日期那两样没有数字（「    年    月    日」）的不记
_FIELD_OF = {"customer": "customer", "supplier": "supplier", "order_date": "order_date", "delivery_date": "delivery_date"}
_PROJECT_LABEL = "项目名称："


def fill_placeholders(ws, values: dict, *, reading=None) -> list[str]:
    """把整表的 `{{键}}` 换成值。空值换成空串（不留 `{{}}`）。返回空着的键。
    `reading`（`own_reading.Marks`）：抬头字段、加工要求（连同第一行的项目名称）、打了勾的提货方式落在哪一格记下来。"""
    blank: list[str] = []
    marks = _PREVIEW.get()
    said = marks.keys if marks is not None else {}

    def repl(m):
        key = m.group(1)
        # 预览上人填过的那一格（2026-11-04）：照人写的换；没开预览时 `said` 是空的，逐字照旧
        text = str(said[key]) if key in said else str(values.get(key) or "")
        if not text:
            blank.append(key)
        return text

    for row in ws.iter_rows():
        for cell in row:
            if isinstance(cell.value, str) and "{{" in cell.value:
                keys = _PLACEHOLDER_RE.findall(cell.value)
                before = len(blank)
                cell.value = _PLACEHOLDER_RE.sub(repl, cell.value) or None
                if marks is not None:
                    marks.placeholders.append((ws, cell.row, cell.column, keys, blank[before:]))
                if reading is not None:
                    _mark_fields(reading, ws, cell, keys, {k: str(said[k]) if k in said else text_of(values.get(k))
                                                           for k in keys})
    return blank


def _mark_fields(reading, ws, cell, keys: list, got: dict) -> None:
    """一格占位符填完：抬头字段记那一截（填进去的值）；加工要求记整格、第一行的「项目名称：」记那一截；提货方式打了勾的记整格。
    一张表同一种只记第一处（合同落款里又写了一遍需方）。"""
    text = str(cell.value or "")
    for key in keys:
        value = str(got.get(key) or "").strip()
        kind = _FIELD_OF.get(key)
        if kind and value and not reading.has(ws, kind):
            if kind.endswith("_date") and not re.search(r"\d", value):
                continue
            reading.item(ws, cell.row, kind, cell=(cell.column, value))
        elif key == "requirements" and value and not reading.has(ws, "requirements"):
            reading.item(ws, cell.row, "requirements", cell=cell.column)
            line = value.split("\n", 1)[0].strip()
            if line.startswith(_PROJECT_LABEL) and line[len(_PROJECT_LABEL):].strip():
                reading.item(ws, cell.row, "project_name",
                             cell=(cell.column, line[len(_PROJECT_LABEL):].strip(), _PROJECT_LABEL))
        elif key in ("pickup_ship", "pickup_self") and "√" in text and not reading.has(ws, "pickup_method"):
            reading.item(ws, cell.row, "pickup_method", cell=cell.column)


def row_of(ws, anchor: str, *, start: int = 1) -> int:
    """首格（去空白后）以 `anchor` 打头的那一行；找不到返回 0。

    用 startswith 不用相等：明细那张表的标签写的是「合计金额：」带冒号，订单那张不带。
    调用方都从合计行**之后**开始找，所以不会把「合计」那一行误当成「合计金额」。
    """
    for r in range(start, ws.max_row + 1):
        if squash(ws.cell(row=r, column=1).value).startswith(anchor):
            return r
    return 0


def mark_after_labels(reading, ws, row: int, labels: dict) -> None:
    """定金、余款这一行记进读法（`own_reading.Marks`）：{种类: 标签}，标签右边那一格写着数的才记。"""
    if reading is None or not row:
        return
    for kind, label in labels.items():
        cell = cell_after_label(ws, row, label)
        if cell is not None and cell.value not in (None, ""):
            reading.item(ws, row, kind, cell=cell.column)


def cell_after_label(ws, row: int, label: str):
    """这一行里 `label` 那一格**右边第一个自己的格**（跳过标签所在的合并区）；找不到回 None。"""
    label_key = squash(label)
    for c in range(1, ws.max_column + 1):
        if label_key not in squash(ws.cell(row=row, column=c).value):
            continue
        after = c + 1
        for rng in ws.merged_cells.ranges:
            if rng.min_row <= row <= rng.max_row and rng.min_col <= c <= rng.max_col:
                after = max(after, rng.max_col + 1)
        if after > ws.max_column:
            return None
        return ws.cell(row=row, column=after)
    return None


# ---------------------------------------------------------------- 面积、金额写成公式（2026-10-23）

@dataclass
class Formulas:
    """`write_piece_formulas` 写了什么：公式格 → 算好的值（落盘后由 `bll/xlsx_cache` 写进文件），
    以及每一片都写成了公式没有（`complete`：合计行才能跟着写 SUM）。"""

    cached: dict = field(default_factory=dict)
    pieces: int = 0
    complete: bool = False
    area_sum: float = 0.0
    amount_sum: float = 0.0


def _cell_num(cell):
    from bll.numfmt import parse_num

    value = cell.value
    if isinstance(value, str) and value.startswith("="):
        return None
    return parse_num(value)


def write_piece_formulas(ws, layout: Layout, first_row: int, last_row: int, *,
                         min_area: float = 0.0) -> Formulas:
    """把表体里逐片那几行的面积、金额换成 Excel 公式（2026-10-23 比对组组7，用户拍板「写公式，照员工的不足 0.5 按 0.5」）：
    面积 `=MAX(高*宽/1000000,最低计费面积)*数量`（本厂资料没配最低计费面积就是 `=高*宽*数量/1000000`），
    金额 `=面积*单价`——员工开的合同就是这么写的。

    **公式算出来的数必须就是程序已经写在格子里的那个数**才换（程序按同一个口径算过，`price_fill`）：原件自己写了
    面积 / 金额而和公式对不上的那一格（原件按别的口径算的）照原样留着数，不拿公式改掉原件的数。
    高、宽、数量缺一样的行（分组行、附加计费行、价档行）不写公式；附加计费行的金额照旧是数，SUM 照样加得到。
    返回写了什么；`complete` = 每一片的面积与金额都成了公式（合计行的 SUM 只在这时写）。"""
    from openpyxl.utils import get_column_letter

    out = Formulas()
    cols = layout.cols
    need = ("height", "width", "qty", "area", "unit_price", "amount")
    if any(role not in cols for role in need) or last_row < first_row:
        return out
    h, w, q = (get_column_letter(cols[r]) for r in ("height", "width", "qty"))
    a, p = get_column_letter(cols["area"]), get_column_letter(cols["unit_price"])
    m = fmt_num(min_area) if min_area and min_area > 0 else ""
    all_done = True
    extras = 0.0
    for r in range(first_row, last_row + 1):
        hv, wv, qv = (_cell_num(ws.cell(row=r, column=cols[role])) for role in ("height", "width", "qty"))
        amount_cell = ws.cell(row=r, column=cols["amount"])
        if hv is None or wv is None or qv is None:
            got = _cell_num(amount_cell)
            if got is not None:
                extras += got                     # 附加计费行：金额是数，SUM 照样加
            continue
        out.pieces += 1
        one = hv * wv / 1_000_000.0
        area = (max(one, min_area) if m else one) * qv
        area_cell = ws.cell(row=r, column=cols["area"])
        shown = _cell_num(area_cell)
        if shown is not None and abs(shown - round(area, 4)) > 0.00005:
            all_done = False                      # 原件按别的口径写的面积：照原样留着
            continue
        area_cell.value = (f"=MAX({h}{r}*{w}{r}/1000000,{m})*{q}{r}" if m
                           else f"={h}{r}*{w}{r}*{q}{r}/1000000")
        area_cell.number_format = NUMBER_FORMATS["area"]
        out.cached[f"{a}{r}"] = area
        out.area_sum += area
        price = _cell_num(ws.cell(row=r, column=cols["unit_price"]))
        shown_amount = _cell_num(amount_cell)
        if price is None:
            all_done = False                      # 没单价：面积照算，金额空着（绝不写 0）
            continue
        amount = area * price
        if shown_amount is not None and abs(shown_amount - round(amount, 2)) > 0.005:
            all_done = False
            continue
        amount_cell.value = f"={a}{r}*{p}{r}"
        amount_cell.number_format = NUMBER_FORMATS["amount"]
        out.cached[f"{get_column_letter(cols['amount'])}{r}"] = amount
        out.amount_sum += amount
    out.amount_sum += extras
    out.complete = all_done and out.pieces > 0
    return out


def write_total_formulas(ws, layout: Layout, first_row: int, last_row: int, total_row: int,
                         done: Formulas) -> dict:
    """合计行的面积、金额写 `=SUM(...)`（整段框住表体，同员工的合同）。**只在每一片都成了公式、而且程序已经写在合计行
    的那个数就是这样加出来的**时才写；回 {公式格: 算好的值}。数量照旧写数（员工的合同也是）。"""
    from openpyxl.utils import get_column_letter

    cached: dict = {}
    if not done.complete:
        return cached
    for role, value, places in (("area", done.area_sum, 4), ("amount", done.amount_sum, 2)):
        col = layout.cols.get(role)
        if not col:
            continue
        cell = ws.cell(row=total_row, column=col)
        shown = _cell_num(cell)
        if shown is None or abs(shown - round(value, places)) > 0.5 * 10 ** -places + 1e-9:
            continue
        letter = get_column_letter(col)
        cell.value = f"=SUM({letter}{first_row}:{letter}{last_row})"
        cell.number_format = NUMBER_FORMATS[role]
        cached[f"{letter}{total_row}"] = value
    return cached


def write_after_label(ws, row: int, label: str, value) -> bool:
    """把 `value` 写到这一行里 `label` 那一格**右边第一个自己的格**。写不进去返回 False。

    真实开出去的单据就是这么排的：「预付定金:」在一格、19000 在下一格；
    「合计金额」「预付订金」「应付余额」也是标签一格、数字一格（有的标签还是合并的，
    所以要跳过整个合并区）。**写不进去就不写**，绝不把数字塞进标签文字里。
    """
    label_key = squash(label)
    for c in range(1, ws.max_column + 1):
        if label_key not in squash(ws.cell(row=row, column=c).value):
            continue
        after = c + 1
        for rng in ws.merged_cells.ranges:
            if rng.min_row <= row <= rng.max_row and rng.min_col <= c <= rng.max_col:
                after = max(after, rng.max_col + 1)
        if after > ws.max_column:
            return False
        # 写在标签右边的都是钱（定金、应结算货款、合计金额…）：照员工的合同印两位小数（「15000.00」）
        _put_number(ws.cell(row=row, column=after), "amount", value)
        return True
    return False
