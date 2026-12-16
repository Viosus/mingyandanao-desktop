"""出单格式的字段目录：一张公司模板上能填哪些格子、表体能有哪几列（2026-12-03，单据格式自助管理一期，只此一份）。

标记窗（`bll/formats/template_mark.py`）照它认「需方：」这类标签该填哪个字段、表头哪一列是什么；通用填写器
（`bll/exports_template.py`）照它知道哪些字段是程序算的、哪些是数。键与现有模板上的占位同名
（`contract_no` `customer` `order_date` …、本厂那几格 `company_*`），模型被问到的、交回来的值照旧落进同名的格子。

占位的写法（标记出来的模板上）：
- `{{键}}`：表头那几格（一格里可以留着标签，「需方：{{customer}}」）；
- `{{row.角色}}`：表体那一行（一片一行），`{{group.product}}`：表体上面那一行按产品分组的组头（可选）；
- `{{sum.角色}}`：按产品汇总的那一张表（一个产品、一个单价一行，可选）；
- `{{total.qty}}` `{{total.area}}` `{{total.amount}}` `{{total.amount_upper}}`：合计（程序加的）。

名字与叫法都是数据：界面上摆名字（铁律 12）。纯 bll、零 Qt。
"""

from __future__ import annotations

from dataclasses import dataclass

ROW = "row."
GROUP = "group."
SUM = "sum."
TOTAL = "total."


@dataclass(frozen=True)
class Field:
    key: str
    name: str
    #: 认标签用的叫法（标签去掉冒号、空格之后**逐字相等**才算；先认长的）
    words: tuple = ()
    #: 程序算的（模型不被问到、人不填）
    computed: bool = False
    #: 是数（整格只有这一个占位时照数字写进去）
    number: bool = False
    #: 打勾的格（写「☑」或「□」）
    tick: bool = False


#: 表头那几格
FIELDS = (
    Field("contract_no", "订单号", ("合同号", "合同编号", "订单号", "订单编号", "单号", "单据号", "合同号码")),
    Field("customer", "需方", ("需方", "客户", "客户名称", "定作方", "定作人", "甲方", "购货单位", "收货单位", "购买方",
                             "委托方", "订货单位", "需方名称")),
    Field("customer_address", "需方地址", ("需方地址", "客户地址", "甲方地址")),
    Field("customer_tel", "需方电话", ("需方电话", "客户电话", "甲方电话", "联系电话")),
    Field("customer_rep", "需方联系人", ("联系人", "需方代表", "需方代表人", "委托代理人", "甲方代表", "客户联系人")),
    Field("customer_bank", "需方开户行", ("需方开户行", "甲方开户行")),
    Field("customer_bank_account", "需方账号", ("需方账号", "甲方账号")),
    Field("customer_tax_no", "需方税号", ("需方税号", "税号", "纳税人识别号", "甲方税号")),
    Field("project_name", "项目名称", ("项目", "项目名称", "工程", "工程名称", "工程项目")),
    Field("order_date", "订货日期", ("订货日期", "订货时间", "下单日期", "下单时间", "签订日期", "签订时间", "开单日期",
                                  "制单日期", "订单日期", "委托日期")),
    Field("delivery_date", "交货日期", ("交货日期", "交货时间", "交期", "送货日期", "交货期", "供货日期")),
    Field("requirements", "加工要求", ("加工要求", "技术要求", "工艺要求", "加工说明")),
    Field("salesman", "业务经理", ("业务经理", "业务员", "销售", "销售员", "业务")),
    Field("preparer", "制单人", ("制单人", "制单", "制表人", "制表", "经办人")),
    Field("deposit", "预付定金", ("预付定金", "定金", "预付订金", "订金", "预付款"), number=True),
    Field("balance", "余款", ("余款", "应结算货款", "应付余额", "尾款", "提货前应结算货款"), number=True),
    Field("statement_date", "对账日期", ("对账日期", "对账时间")),
    Field("summary", "对账结语", (), computed=True),
    Field("outsourcer", "外协厂家", ("外协厂家", "外协单位", "加工单位", "外协方")),
    Field("outsource_process", "外协工序", ("外协工序", "加工工序", "外协内容")),
    Field("valid_days", "报价有效期（天）", ("有效期",)),
    Field("pickup_ship", "送货（打勾）", ("送货", "代办运输", "乙方送货", "送货上门"), tick=True),
    Field("pickup_self", "自提（打勾）", ("自提", "甲方自提", "自取"), tick=True),
    # 本厂那几格（`company.fill_workbook` 照本厂资料填，不问模型）
    Field("company_name", "本厂名称", ("供方", "乙方", "承揽方", "承揽人", "供货单位", "卖方", "供方名称", "销货单位"),
          computed=True),
    Field("company_address", "本厂地址", ("供方地址", "乙方地址", "承揽方地址"), computed=True),
    Field("company_phone", "本厂电话", ("供方电话", "乙方电话", "承揽方电话"), computed=True),
    Field("company_bank_name", "本厂开户行", ("供方开户行", "乙方开户行", "承揽方开户行"), computed=True),
    Field("company_bank_account", "本厂账号", ("供方账号", "乙方账号", "承揽方账号"), computed=True),
    Field("company_court", "诉讼法院", (), computed=True),
)

#: 合计（程序加的）
TOTALS = (
    Field("total.qty", "合计数量", ("合计数量", "总数量", "数量合计", "总片数", "合计片数"), computed=True, number=True),
    Field("total.area", "合计面积", ("合计面积", "总面积", "面积合计"), computed=True, number=True),
    Field("total.amount", "合计金额", ("合计金额", "总金额", "金额合计", "合计", "总计"), computed=True, number=True),
    Field("total.amount_upper", "合计金额（大写）", ("大写", "人民币大写", "金额大写", "大写金额", "合计金额大写"),
          computed=True),
)

#: 表体的列（一片一行）
ROLES = (
    Field("seq", "序号", ("序号", "序", "行号")),
    Field("glass_no", "编号", ("编号", "玻璃编号", "楼层编号", "标签", "位置", "标识", "图号编号")),
    Field("product", "产品名称", ("产品名称", "玻璃配置", "配置", "品名", "规格型号", "名称", "产品", "玻璃品种", "品种")),
    Field("width", "宽", ("宽", "宽度", "宽(mm)", "宽（mm）", "宽度(mm)", "宽度（mm）", "W")),
    Field("height", "高", ("高", "高度", "长", "长度", "高(mm)", "高（mm）", "高度(mm)", "高度（mm）", "H", "L")),
    Field("qty", "数量", ("数量", "片数", "块数", "数量(片)", "数量（片）", "数量(块)", "数量（块）", "件数")),
    Field("area", "面积", ("面积", "平方", "平方米", "㎡", "面积(㎡)", "面积（㎡）", "面积(m2)", "面积（m2）", "面积m2")),
    Field("unit_price", "单价", ("单价", "单价(元)", "单价（元）", "单价(元/㎡)", "单价（元/㎡）", "价格")),
    Field("amount", "金额", ("金额", "总价", "金额(元)", "金额（元）", "小计", "合价")),
    Field("remark", "备注", ("备注", "说明", "要求")),
    # 图号（2026-12-15，中融派尔 ERP 的导入表有单独一列「图号」）：有这一列的表，编号后面的「/图4」挪进这一列（`exports_template`）
    Field("drawing_no", "图号", ("图号", "图纸号", "图纸编号", "加工图", "加工图号", "加工图编号", "玻璃加工图编号")),
)

#: 按产品汇总那一张表能有的列（`sum.`）
#: 编号那一列写「具体尺寸见明细」（同原有的合同那一张，`exports_piece_sheet.SEE_DETAIL`）
SUM_ROLES = ("seq", "glass_no", "product", "qty", "area", "unit_price", "amount", "remark")

#: 两边当事人都有、单看一个标签分不出是谁的（标记时交给模型照整张表的样子判，人再核）
AMBIGUOUS = ("地址", "电话", "开户行", "开户银行", "账号", "银行账号", "名称", "日期", "代表", "代表人", "传真", "电话传真")

_BY_KEY = {f.key: f for f in (*FIELDS, *TOTALS)}
_ROLE_BY_KEY = {f.key: f for f in ROLES}


def field(key: str) -> Field | None:
    return _BY_KEY.get(str(key or ""))


def role(key: str) -> Field | None:
    return _ROLE_BY_KEY.get(str(key or ""))


def name_of(key: str) -> str:
    """占位键 → 名字（`row.width` 也认）。认不得的原样。"""
    k = str(key or "")
    for prefix in (ROW, GROUP, SUM):
        if k.startswith(prefix):
            got = role(k[len(prefix):])
            if got is not None:
                return ("组头·" if prefix == GROUP else "汇总·" if prefix == SUM else "") + got.name
    got = field(k)
    return got.name if got is not None else k


def number_key(key: str) -> bool:
    got = field(key)
    return bool(got is not None and got.number)


def tick_keys() -> tuple:
    return tuple(f.key for f in FIELDS if f.tick)


def _norm(label: str) -> str:
    text = "".join(str(label or "").split())
    return text.rstrip("：:").strip()


def field_for_label(label: str) -> str:
    """标签的字 → 表头字段的键；认不出、或是两边当事人都有的叫法（`AMBIGUOUS`）回空串（交给模型判、人再核）。
    括号里那一截（「提(送)货前应结算货款」「需方（盖章）」）去掉再认一遍。"""
    import re

    text = _norm(label)
    for cand in (text, re.sub(r"[（(][^（()）]*[)）]", "", text)):
        if not cand or cand in AMBIGUOUS:
            continue
        hits = [f.key for f in (*FIELDS, *TOTALS) if cand in f.words]
        if len(hits) == 1:
            return hits[0]
    return ""


#: 表头里**含着**这几个词就认（逐字没认上之后才用；先后有讲究：「序号」在「编号」前、「单价」在「金额」前，
#: 同 `exports_piece_sheet._COL_RULES` 那一份认法）。真实单据写「高度H（mm）」「数 量（片）」「宽度/弧长」这类
_HEADER_CONTAINS = (
    ("seq", ("序号",)),
    ("glass_no", ("编号", "标识")),
    ("unit_price", ("单价",)),
    ("area", ("面积", "平方")),
    ("qty", ("数量", "片数", "块数", "件数")),
    ("height", ("高度", "长度")),
    ("width", ("宽度", "弧长")),
    ("amount", ("金额", "总价", "合价")),
    ("product", ("产品名称", "玻璃配置", "规格型号", "品名", "玻璃品种")),
    ("remark", ("备注",)),
)


def role_for_header(text: str) -> str:
    """表头一格的字 → 表体的角色；认不出回空串。先去掉空白与「（单位）」逐字比，再按「含着哪个词」认。"""
    import re

    raw = "".join(str(text or "").split())
    if not raw:
        return ""
    for f in ROLES:
        if raw in f.words:
            return f.key
    bare = re.sub(r"[（(][^（()）]*[)）]$", "", raw)
    for f in ROLES:
        if bare in f.words:
            return f.key
    if len(raw) > 16:
        return ""                           # 一大段字（印好的说明）不当表头
    if "单片" in raw and any(w in raw for w in ("面积", "平方")):
        # 「单片结算面积」「实际单片面积」是一片的面积；「面积」这一列写的是这一行的面积合计（宽 × 高 × 数量），
        # 填进去就错了。认不出、交给人在标记窗里定（2026-12-15 中融派尔 ERP 的导入表）
        return ""
    for key, words in _HEADER_CONTAINS:
        if any(w in raw for w in words):
            return key
    return ""


def catalog_lines() -> list:
    """交给模型挑的那一张表（键：名字），只给标记那一步用（不上屏）。"""
    return [f"{f.key}：{f.name}" for f in (*FIELDS, *TOTALS)]
