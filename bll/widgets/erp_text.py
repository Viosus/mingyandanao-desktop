"""「录进 ERP」那一窗与设置页「ERP 账号」上的字（2026-11-18，`bll/erp_api`；纯 bll、零 Qt）。

字只在这一份：窗是 `ui/widgets/erp_push_dialog.py`，入口在资源页文件夹「已制合同」（右键、文件夹那一行的「录进 ERP」，
`activity/orders_activity.py`；2026-11-20 起只录已制合同里的合同）与设置页「账号」那一组（`activity/settings_activity.py`）。铁律 12：窗上只有名字、数据（ERP 那边的产品 / 客户 / 合同、
合同上的值、「未对上」这种状态）和点完之后的一句结果；不写怎么用。网页版还没有直连 ERP（ERP 口令只存在本人电脑上）。
"""

from __future__ import annotations

from bll.numfmt import fmt_num

PUSH_MENU = "录进 ERP…"
PUSH_TITLE = "录进 ERP"
PUSH_OK = "录进 ERP"
PUSH_CANCEL = "取消"

#: 表头几格的名字与先后照 ERP「新建加工销售订单」那个窗口（2026-12-02 读 ERP 前端 `/app/view/sellorder/Edit.js`，不登录：
#: 订单单号、订单日期、订单类型、客户、所属项目、业务员、联系人、联系电话、包装方式、运输方式、交货日期、送货地址、是否开票、
#: 统计分类、加工要求；用户「录入erp的界面里需要直接跳出erp手动录入时用的模板，这样符合用户习惯」）
FIELD_DJNO = "订单单号"
FIELD_ORDER_DATE = "订单日期"
FIELD_SO_TYPE = "订单类型"
FIELD_CUSTOMER = "客户"
FIELD_PROJECT = "所属项目"
FIELD_SALESMAN = "业务员"
FIELD_LINK_MAN = "联系人"
FIELD_LINK_TEL = "联系电话"
FIELD_PACK = "包装方式"
FIELD_FH = "运输方式"
FIELD_DELIVERY = "交货日期"
FIELD_DLY_ADDR = "送货地址"
#: 项目地区（ERP 订单表头 ProjectArea）、编号（CNo：客户合同号 / 订单号；2026-12-07 第 3、4 条，名字照 ERP 订单窗口）
FIELD_PROJECT_AREA = "项目地区"
FIELD_CNO = "编号"
#: 挑项目地区那一窗的三格与确定键
REGION_LEVELS = ("省", "市", "区县")
REGION_OK = "确定"
FIELD_NEEDINV = "是否开票"
FIELD_CATEGORY = "统计分类"
FIELD_CONTRACT = "销售合同"
FIELD_APPROVE = "审核到"
FIELD_LINES = "明细"
FIELD_NEW_CONTRACT = "新建的销售合同"
FIELD_FEES = "附加计费"
FEE_COLUMNS = ("名称", "数量", "单价", "金额", "录成", "第几单")
FIELD_PROCESSES = "工序"
PROCESS_COLUMNS = ("工序", "产品", "加工要求", "做在哪几片")
#: 「工艺流程」勾选表（2026-12-07 第 7 条，照 ERP「工艺流程」窗那一排勾选框）：每种产品一行，第一列是产品，后面一列一道工序
FIELD_FLOW = "工艺流程"
FLOW_PRODUCT = "产品"
#: 窗里能改的那一格「加工要求」（2026-11-23：营运在 ERP「编辑加工要求」里补的，直接在这儿补，一行一条）与它旁边的键
FIELD_REQUIREMENTS = "加工要求"
REQ_RESET = "还原"

NO_PROJECT = "不挂项目"
#: 项目下拉里「新建」那一项的数据（`ui/widgets/erp_push_dialog.py` 认它）
NEW_PROJECT_KEY = "__new_project__"
#: 项目下拉里「新建项目」那一项（合同上没写项目名、或写的名字客户名下已经有了；2026-12-13 起只要挑了客户就永远在）与它旁边写名字的那一格
NEW_PROJECT = "新建项目"
FIELD_NEW_PROJECT_NAME = "新项目名称"
#: 客户下拉里「新建」那一项的数据；新建客户那一块的标题与几格的名字
NEW_CUSTOMER_KEY = "__new_customer__"
#: 明细那一列产品下拉里「新建」那一项的数据
NEW_PRODUCT_KEY = "__new_product__"
FIELD_NEW_CUSTOMER = "新建客户"
NEW_CUSTOMER_FIELDS = {"name": "名称", "fcat": "统计分类", "province": "省份", "city": "城市", "district": "区县",
                       "region": "物流区域", "salesman": "业务员", "contract": "合同户", "linkman": "联系人", "tel": "电话"}
NEW_CONTRACT = "新建一张"
UNMATCHED = "未对上"
NOT_GIVEN = "未提供"

#: 明细几列照 ERP 订单明细表的先后（订序、产品名称、单价、楼层编号、宽(弧长)、高、数量），合同上的产品摆在 ERP 产品名称前面；
#: 后面是客户图号（2026-12-07 第 4 条：大厂单子逐片写着图号，照单据格式读出来的摆在这儿）与录进第几单（第 2 条：一份合同分几单录）
LINE_COLUMNS = ("订序", "合同上的产品", "产品名称", "单价", "楼层编号", "宽(弧长)", "高", "数量", "销售合同行", "图号", "第几单")
#: 明细里 ERP 产品那一列、单价那一列、销售合同行那一列、图号那一列（下标）
LINE_PRODUCT_COL = 2
LINE_PRICE_COL = 3
LINE_CONTRACT_COL = 8
LINE_DRAWING_COL = 9
LINE_PART_COL = 10
#: 附加计费那张表里数量那一列（下标；合同上写了单价没写几个的那几行人填，2026-12-07 第 5 条）、录进第几单那一列
FEE_QTY_COL = 1
FEE_PICK_COL = 4
FEE_PART_COL = 5
#: 一份合同分几单录（2026-12-07 第 2 条）：明细上面那几颗一键分的键，按 `order_push.SPLIT_MODES` 的先后。
#: 2026-12-12 第 6 条：原「按加工单分」认的其实是工作表名（皇派 / 派雅），改叫「按工作表分」；多「按楼层编号分」；
#: 「勾选的分成一单」另一颗（`order_push.pick_into_part`），摆在「按楼层编号分」后面
SPLIT_BUTTONS = ("按工作表分", "按楼层编号分", "按产品分", "合成一单")
SPLIT_PICKED = "勾选的分成一单"
#: 明细里勾选那一格（下标）：勾在「订序」那一格上，不另加一列（别的几列的下标不动）
LINE_PICK_COL = 0


def parts_line(pairs) -> str:
    """分了几单时明细上面那一行（数据）：「第 1 单 12 行、第 2 单 8 行」。`pairs` = `order_push.parts_count`。"""
    return "、".join(f"第 {part} 单 {rows} 行" for part, rows in pairs)


#: 「新建产品」那一窗（2026-12-02 用户拍板「逐层从 ERP 半成品里挑」）
NEW_PRODUCT_TITLE = "新建产品"
NEW_PRODUCT_OK = "新建这个产品"
NEW_PRODUCT_CONTRACT = "合同上的产品"
NEW_PRODUCT_NAME = "产品名称"
NEW_PRODUCT_TEMPLATE = "照着建的"
NEW_PRODUCT_EXISTING = "ERP 里已有"
LAYER_COLUMNS = ("层", "合同上", "ERP 里的这一层")
#: 每一层下拉里「新建这一层」那一项的数据与字、新拼的那一层后面接的标记、「新建这一层」那一窗（2026-12-04 用户：
#: 「所有在erp里可以新建的都需要能新建」，`bll/erp_api/new_layer`；几格的名字取 `new_layer.kind_label`）
NEW_LAYER_KEY = "__new_layer__"
NEW_LAYER = "新建这一层"
LAYER_NEW_MARK = "（新建）"
NEW_LAYER_TITLE = "新建这一层"
NEW_LAYER_OK = "确定"
NEW_LAYER_CONTRACT = "合同上"
NEW_LAYER_NAME = "名称"
NEW_LAYER_NO = "编号"
LAYER_NONE = "无"
#: ERP 数据字典里「新建」（2026-12-04 用户「所有在erp里可以新建的都需要能新建」，`bll/erp_api/datadict`）：包装方式、运输方式两格
#: 下拉最后一项的数据与字、问名字那一窗的标题与那一格的名字
NEW_DICT_KEY = "__new_dict__"
NEW_DICT_ITEMS = {"pack": "新建包装方式", "tran": "新建运输方式"}
NEW_DICT_NAME = "名称"
NEW_CONTRACT_COLUMNS = ("产品", "面积", "单价", "金额", "核定提成点", "返利平方单价")
#: 新建合同那张表里人要填的两列（下标）
NEW_CONTRACT_EDITABLE = (4, 5)

#: 「审核到」能挑的几级（值是 ERP 的 Placed：F 不审 / 1 / 2 / 3 / T 生效）
APPROVE_LEVELS = (("F", "不审核"), ("1", "审到第 1 级"), ("2", "审到第 2 级"), ("3", "审到第 3 级"), ("T", "审到生效"))

#: 设置页「账号」那一组里 ERP 那一块
ACCOUNT_USER = "ERP 账号"
ACCOUNT_PASS = "ERP 密码"
ACCOUNT_SAVE = "保存 ERP 账号"
ACCOUNT_FORGET = "删掉 ERP 账号"
#: 设置页「账号」那组：ERP 客户档案整份补进本机客户资料（2026-12-07 第 1 条，`bll/erp_api/customer_sync.py`）
CUSTOMER_SYNC = "从 ERP 同步客户资料"
ACCOUNT_SAVED = "已存好 ERP 账号 {user}，登上了 ERP。"
ACCOUNT_SAVED_UNCHECKED = "已存好 ERP 账号 {user}。没登上 ERP：{why}"
ACCOUNT_FORGOTTEN = "ERP 账号已删掉。"
ACCOUNT_NONE = "这台电脑上没有存 ERP 账号。"
ACCOUNT_ROW = "ERP 账号"


#: 资源页文件夹那一行的「录进 ERP」（2026-11-19 用户：「依然没有一个显目的按钮让使用者把合同录入erp」）：
#: 这一单能录的几份、几份时问录哪一份那一扇、录不了时那一句（只说原因，铁律 12）。
#: 2026-11-20 起只录「已制合同」里的合同（用户：「改成已制合同里面放了最终合同以后才能录入erp就行了」，
#: 判据 `bll/erp_entry.final_problem`）：待录入单、合同草稿、整理页转出来的那一份都不再直接录
PICK_TITLE = "录哪一份"
NOT_PICKED = "没有录进 ERP。"
NO_ERP_URL = "本厂资料里没有 ERP 地址，没有录进 ERP。"
FILES_NOT_READ = "这一单的文件还没读出来，没有录进 ERP。"
NO_FINAL = "这一单的「已制合同」里还没有合同，没有录进 ERP。"
NOT_FINAL = "这份文件不在这一单的「已制合同」里，没有录进 ERP。"


def final_label(name: str) -> str:
    return f"已制合同：{name or NOT_GIVEN}"


#: 几份已制合同挑哪几份、怎么录那一扇（2026-12-14 用户：「已制合同里面只读取一份文件用于录入erp是不合理的，有时需要录入多份」，
#: 拍板合成一张、各录一张两样都要，挑的时候人定；`ui/widgets/erp_finals_dialog.py`）
PICK_MANY = "录哪几份"
PICK_MERGE = "合成一张录"
PICK_EACH = "各录一张"


def head_pick_question(label: str) -> str:
    """几份合成一张时表头那一格几份写得不一样：问用哪一个（问题 + 对象名，铁律 12；两边都摆、一个都不预选）。"""
    return f"{label}用哪一个？"


def head_pick_option(value: str, names) -> str:
    """那一问里的一项：值，后面括着写着它的那几份（数据）。"""
    who = "、".join(str(n) for n in names or () if str(n or "").strip())
    return f"{value}（{who}）" if who else str(value)


def already_pushed(order_no: str) -> str:
    no = str(order_no or "").strip()
    return f"这一单已经录进 ERP 了（{no}），没有再录。" if no else "这一单已经录进 ERP 了，没有再录。"


def has_order_no(order_no: str) -> str:
    return f"这一单已经有订单号 {order_no}，没有录进 ERP。"


#: 一个文件夹几份已制合同各录一次 ERP（2026-12-12 第 1 条）：文件夹上有认不出是哪一份已制合同录出来的号（人手填的、
#: 老版本录的、那一份已移出已制合同）时，录这一份之前问一句（问题 + 对象名，铁律 12），点了才另录一张
NUMBERED_OK = "录成新单"


def numbered_question(order_nos: str, name: str) -> str:
    who = f"「{str(name or '').strip()}」" if str(name or "").strip() else "这一份已制合同"
    return f"这一单已有订单号 {order_nos}，照样把{who}录成一张新单？"


def num(value) -> str:
    """表里的数：给人看的写法，没有写「未提供」。"""
    return NOT_GIVEN if value in (None, "") else str(fmt_num(value))


def price_tip(line: dict) -> str:
    """明细单价那一格的数据悬停（2026-12-07 第 5 条）：单子和合同对不上时两边的说法；照约定价 / 合同补的、人填的写出处。
    单子上写着的不摆（空串）。"""
    note = str((line or {}).get("price_note") or "").strip()
    return note or str((line or {}).get("price_from") or "").strip()


def new_customer(name: str = "") -> str:
    """客户下拉里「在 ERP 里新建这个客户」那一项（永远是最后一项，2026-11-24）。没给名字（需方空着、或 ERP 里已有同名的）
    写「新建客户」，名称在新建客户那一块里填。"""
    name = str(name or "").strip()
    return f"新建客户「{name}」" if name else FIELD_NEW_CUSTOMER


def layer_not_made(why: str = "") -> str:
    """点了「新建这一层」却开不出那一窗 / 拼不成（只说结果与原因）。"""
    tail = f"：{str(why).rstrip('。')}" if why else ""
    return f"这一层没法新建{tail}。"


def new_glue(value: str) -> str:
    """新建产品那一窗里「新建胶深」那一格的名字（合同上的胶深 ERP 胶深字典里没有）。"""
    return f"新建胶深「{str(value or '').strip()}」"


def dict_not_made(why: str = "") -> str:
    """点了「新建」（包装方式、运输方式、胶深）却记不下（只说原因）。"""
    tail = f"：{str(why).rstrip('。')}" if why else ""
    return f"没有新建{tail}。"


def product_not_made(product: str, why: str = "") -> str:
    """点了「新建产品」却拼不成（只说结果与原因，2026-11-24）。"""
    tail = f"：{str(why).rstrip('。')}" if why else ""
    return f"「{product or NOT_GIVEN}」没法新建{tail}。"


def new_product(name: str, item_no: str = "") -> str:
    """明细那一列产品下拉里「照 ERP 现成的产品新建这一个」那一项；挑了之后那一格也这么写。`item_no`：照合同胶深拼的编号（带上胶深）。"""
    return f"新建产品「{product_text({'ItemName': name, 'ItemNo': item_no})}」"


def product_text(item: dict) -> str:
    """一个 ERP 产品在下拉里怎么写：名字；中空产品编号末尾带胶深的接「（胶深 N）」——ERP 里同一个名字按胶深各建一个，
    光写名字分不出是哪一个（2026-12-04）。"""
    from bll.erp_api import match

    name = str((item or {}).get("ItemName") or "")
    glue = match.glue_of((item or {}).get("ItemNo"))
    return f"{name}（胶深 {glue}）" if glue and match.glue_applies(name, glue) else name


def new_project(name: str) -> str:
    """项目下拉里「在 ERP 里新建这个名字的项目」那一项（名字空着就是「新建项目」，名字在旁边那一格里写）。"""
    return f"{NEW_PROJECT}「{name}」" if str(name or "").strip() else NEW_PROJECT


#: 点「录进 ERP」时这一份 / 这几份记着已经录过：先到 ERP 里核那几张单还在不在（2026-12-13，`activity/erp_gone_check.py`）
CHECKING_GONE = "正在核 ERP 里的单还在不在"


def not_pushed(problems: list[str]) -> str:
    return "没有录：" + "；".join(p.rstrip("。") for p in problems) + "。"


def push_failed(why: str, djno: str = "") -> str:
    """录到一半没成的那一句：原因，外加 ERP 里已经留着的那张没录完的单号（事实；再录是接着这一张录）。"""
    said = f"没有录进 ERP：{str(why or '').strip()}"
    no = str(djno or "").strip()
    return f"{said}ERP 里的 {no} 没录完。" if no else said


def approve_question(djno: str) -> str:
    return f"照样审核 {djno}？"


def approve_body(djno: str, warnings: list[str]) -> str:
    return "\n".join([approve_question(djno), *warnings])


APPROVE_ANYWAY = "照样审核"


def resume_approve_question(djno: str) -> str:
    """录进去了、审核没走完的那一单再点「录进 ERP」时问的那一句（2026-12-04）。"""
    return f"ERP 里的 {djno} 还没审完，接着审核？"


APPROVE_RESUME = "接着审核"
