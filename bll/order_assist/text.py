"""订单助手卡上的字（2026-12-09）。

界面上只许名字、数据、结果（铁律 12）；不说 AI 怎么干的活（2026-10-15：推荐那一个标「推荐」，理由是 AI 说的话 = 数据，
不写「AI 推荐」「AI 看出来的」）；纯文字（铁律 5）。电脑版卡片与以后的网页版都读这一份。
"""

from __future__ import annotations

#: 卡片的名字（读屏名、设置页那一行、功能目录那一项）
CARD_NAME = "订单助手"
#: 明言AI「模式切换」里那一项、点了弹的挑单窗（2026-12-14 用户第 1 条：「没有在ai会话界面直接进入订单助手的途径」）
PICK_MENU = "订单助手…"
PICK_CONFIRM = "打开"

#: 四组的名字
GROUP_ASK = "要向客户要的"
GROUP_DECIDE = "要你定的"
GROUP_FILL = "可以补的"
GROUP_CHECK = "要核一下的"
GROUPS = (GROUP_ASK, GROUP_DECIDE, GROUP_FILL)

#: 阶段条上的六格（2026-12-12 用户第 3 条：程序定的先后 查缺补漏 → 定疑惑项 → 信息收集完全 → 出合同 → 已制合同 → 录进 ERP；
#: 原先五格，「信息收集完全」夹在「定疑惑项」与「出合同」中间）
STEPS = ("查缺补漏", "定疑惑项", "信息收集完全", "出合同", "已制合同", "录进 ERP")

#: 推荐那个选项旁边的小字
RECOMMENDED = "推荐"

#: 键上的名字
COPY_ASK = "复制追问"
MARK_COMPLETE = "信息收集完全"
FILL_CONTRACT = "填写合同"
REFILL_CONTRACT = "重新填写"
TO_FINAL = "放进已制合同"
PUSH_ERP = "录进 ERP"
FOLD = "订单助手"

#: 动作键 → 名字
ACTION_NAMES = {"complete": MARK_COMPLETE, "fill": FILL_CONTRACT, "refill": REFILL_CONTRACT,
                "final": TO_FINAL, "erp": PUSH_ERP, "copy_ask": COPY_ASK}

#: 阶段那一行（数据：这一单此刻的样子）
SETTLED = "资料齐了"
FILLING = "正在填合同"
FILL_FAILED = "合同没填成：{why}"
BLANKS = "合同预览空着 {n} 格：{names}"
NO_BLANKS = "合同已填好"
FINAL_HERE = "已制合同里有 {n} 份"
PUSHED = "已录进 ERP：{no}"
HAS_ORDER_NO = "订单号 {no}"

#: 放进已制合同（人点了才放）
FINAL_ASK = "把「{name}」放进已制合同？"
FINAL_DONE = "已放进已制合同：{name}。"
FINAL_FAILED = "没放进已制合同：{why}"
NO_PREVIEW = "合同预览还没填好，没有可放的。"
NOT_THIS_ORDER = "合同预览摆的不是这一单。"

#: 卡上一项没值时（铁律 3）
NOT_PROVIDED = "未提供"

# ---------------------------------------------------------------- 一次问一题（2026-12-12 用户第 3 条，`flow.py`）
#
# 问题的标题是一句问话（数据：问的是这一单的哪一项），选项上是值本身或动作的名字，下面一行灰字是出处（数据）；
# 不写怎么点、不写下一步（铁律 12），不说 AI 怎么干的活（2026-10-15）。

#: 卡上那几颗键的名字
ENTER = CARD_NAME                     # 不在这一单的订单助手对话里时：点了回到它
OTHER_OPTION = "其他"                 # 选项都不对，自己写
OK = "确定"
SKIP = "跳过"
SKIPPED = "跳过的 {n} 题"            # 跳过的那几题拿回来
EACH = "一项一项填"                   # 「要向客户要的」那一题：不复制追问，自己一项一项填
EXCUSE_OPTION = "这一单不算缺…"

#: 问题的标题（{label} 是这一项的名字，{value} 是推断出来的那个值，{n} 是几项）
Q_ASK = "要向客户要的 {n} 项"
Q_CONFLICT = "「{label}」按哪一种？"
Q_INFERRED = "「{label}」是「{value}」吗？"
Q_CHOICE = "「{label}」选哪一个？"
Q_TEXT = "「{label}」填什么？"
Q_FILE = "「{label}」还没收到"
Q_COMPLETE = "标「信息收集完全」？"
Q_CONTRACT = "填写合同？"
Q_ERP = "录进 ERP？"
#: 放进已制合同那一题，合同预览那一份叫不出名字时
PREVIEW_NAME = "合同预览"
#: 那一题后面那一行（数据）：第几步、还有几题
LEFT = "还有 {n} 题"
#: 「要向客户要的」那一题下面那一行里世上没有的玻璃（数据）
GLASS_COUNT = "世上没有的玻璃 {n} 种"
#: 人点了「这一单不算缺…」记进对话的那一句
EXCUSED_LINE = "这一单不算缺"


# ---------------------------------------------------------------- 项目里的一批（2026-12-14，`project_flow.py`）
#
# 用户 2026-12-14「按照A改，助手需要能帮助用户在项目的时间线里新加子项目并且进行文件加工」：挂在项目里的批次文件夹
# 不问三十一项清单（合同定了的那几样不算缺），步骤换成下面五格。标题是问话、选项是值或动作的名字、灰字是数据（铁律 12）。

#: 阶段条上的五格
PROJECT_STEPS = ("核这一批", "定待定事项", "文件加工", "记发货", "对账")

#: 这一批此刻的样子（数据）
P_LINES = "{lines} 行 {area}㎡"
P_AMOUNT = "金额 {amount}"
P_AMOUNT_PART = "金额算不全（算得出的 {amount}）"
P_AMOUNT_PENDING = "收不收钱没定"
P_NO_CHARGE = "不收钱"
P_VERSIONS = "台账 {versions}"
P_ORDER_DATE = "下单 {date}"
P_ORDER_DATE_FROM = "下单 {date}（{source}）"
P_NO_DATE = "下单日期未提供"
P_DELIVERED = "发货 {days}"
P_LEFT = "还有 {n} 行没记发货"
P_LOADING = "正在读这一批"
P_LOAD_FAILED = "这一批没读出来：{why}"

#: 问题的标题
Q_P_CHECK = "这一批核过了吗？"
Q_P_CHARGE = "这一批{category}收不收钱？"
Q_P_DATE = "这一批的下单日期？"
Q_P_SPEC_MANY = "{nos}按哪个规格算？"
Q_P_SPEC_NONE = "{nos}台账里没有这个规格，按哪个算？"
Q_P_SPARE = "{nos}的备料算不算钱？"
Q_P_DRAW = "「{name}」转成哪种图？"
Q_P_ORDER = "提料单转本厂订单？"
Q_P_ORDER_SAVE = "把「{name}」存进本单？"
Q_P_DELIVER = "这一批发货了吗？"
Q_P_STATEMENT = "出 {month} 对账单？"
Q_P_NEW = "在「{project}」里新建一批？"

#: 选项上的名字
P_CHECKED = "核过了"
P_OPEN_PROJECT = "打开项目"
P_CHARGE_YES = "收"
P_CHARGE_NO = "不收"
P_SKIP_LINES = "不算钱"
P_SPARE_YES = "算"
P_SPARE_NO = "不算"
P_DRAW_IN = "对内绘图"
P_DRAW_OUT = "对外绘图"
P_ORDER_FILL = "转本厂订单"
P_ORDER_SAVE = "存进本单"
P_ORDER_REFILL = "重新填写"
P_DELIVER_TODAY = "今天全部发了"
P_STATEMENT = "出对账单"
P_NEW = "新建批次"

#: 题下面那一行（数据）
P_DRAW_DONE = "已有{names}"
P_FILLING = "正在填订单"
P_FILL_FAILED = "订单没填成：{why}"

#: 「其他」写的对不上时那一句（结果）
P_NOT_DATE = "「{value}」不是一个日子。"


def blanks_line(names) -> str:
    """合同预览空着哪几格（数据）；一格都不空回「合同已填好」。"""
    names = [str(n) for n in (names or ()) if str(n or "").strip()]
    if not names:
        return NO_BLANKS
    shown = "、".join(names[:6]) + (" 等" if len(names) > 6 else "")
    return BLANKS.format(n=len(names), names=shown)


# ---------------------------------------------------------------- 录进 ERP 那一步一项一题（2026-12-13，`erp_ask.py`）
#
# 用户 2026-12-13：「所有的信息都要整理成可以直接进入erp的格式……有很多不清楚不明白的地方直接通过ai窗口问用户就行了」。
# 读完 ERP 之后程序对不上的那几样一项一题问；标题是问话、选项是 ERP 里的那一项或动作的名字、灰字是数据（铁律 12）。

#: 读 ERP、一题答完正在写的时候摆的那一句（数据：正在做什么）
ERP_READING = "正在读 ERP"
ERP_PUSHING = "正在录进 ERP"
ERP_APPLYING = "正在记下"
#: 读完交给订单助手时提示条上那一句（结果）
ERP_READ_DONE = "已读完 ERP：有 {n} 项要定。"
ERP_READ_READY = "已读完 ERP。"

#: 问题的标题
Q_ERP_CUSTOMER = "需方在 ERP 里是哪一家？"
Q_ERP_NEW_NAME = "新客户叫什么？"
Q_ERP_FCAT = "新客户的统计分类？"
Q_ERP_PROVINCE = "新客户在哪个省？"
Q_ERP_CITY = "新客户在哪个市？"
Q_ERP_DISTRICT = "新客户在哪个区县？"
Q_ERP_REGION = "新客户的物流区域？"
Q_ERP_NEW_SALESMAN = "新客户的业务员？"
Q_ERP_SALESMAN = "业务员是哪一位？"
Q_ERP_PROJECT = "挂哪个项目？"
Q_ERP_PROJECT_NAME = "新项目叫什么？"
Q_ERP_CONTRACT = "挂哪一张销售合同？"
Q_ERP_CONTRACT_LINE = "{rows}「{product}」对销售合同 {sno} 的哪一行？"
Q_ERP_COMMISSION = "新建销售合同里「{product}」的核定提成点？"
Q_ERP_REBATE = "新建销售合同里「{product}」的返利平方单价？"
Q_ERP_PACK = "包装方式选哪一个？"
Q_ERP_TRAN = "运输方式选哪一个？"
Q_ERP_DELIVERY = "交货日期？"
Q_ERP_ADDRESS = "送货地址？"
Q_ERP_PRODUCT = "{rows}「{product}」在 ERP 里是哪个产品？"
Q_ERP_LAYER = "「{product}」的第 {n} 层「{part}」用 ERP 里哪一层？"
Q_ERP_NEW_CONFIRM = "{rows}「{product}」照 ERP 的层新建？"
Q_ERP_PRICE = "{rows}「{product}」单价多少？"
Q_ERP_FEE = "附加计费「{name}」录成 ERP 的哪一项？"
Q_ERP_FEE_QTY = "附加计费「{name}」录几{unit}？"
Q_ERP_PROCESS = "「{product}」的「{wip}」做在哪几片？"
Q_ERP_GO = "录进 ERP？"
Q_ERP_BLOCKED = "还录不了"

#: 题目下面那一行（数据）
ON_CONTRACT = "合同上写的：{value}"
NOT_IN_CONTRACT = "{rows}的产品不在 {sno} 里"
#: 产品那一题下面接的（数据）：新建没建成的原因；照 ERP 的层拼好的样子
ERP_NEW_FAILED = "新建没成：{why}"
ERP_NEW_SHAPE = "照 ERP 的规矩拼成：{name}（{layers}）"
NO_PRICE_HEAD = "单据上没写"
ERP_SUMMARY = "客户：{customer}；项目：{project}；明细 {rows} 行 {pieces} 片；{until}"

#: 选项上的名字
ERP_GO = "录进 ERP"
ERP_WINDOW = "打开录进 ERP 窗"
ERP_NEW_CONTRACT = "新建一张"
ERP_NO_PROJECT = "不挂项目"
ERP_NEW_PRODUCT = "新建产品「{name}」"
ERP_NEW_ENTRY = "新建「{name}」"

#: 答了之后记进对话那一行前面的名字（{n} 是第几行、{name} 是哪一样）
ERP_LABELS = {"customer": "客户", "new_name": "新客户名称", "fcat": "统计分类", "province": "省份", "city": "城市",
              "district": "区县", "region": "物流区域", "new_salesman": "新客户业务员", "salesman": "业务员",
              "project": "项目", "project_name": "新项目名称", "contract": "销售合同", "contract_line": "合同行",
              "commission": "核定提成点", "rebate": "返利平方单价", "pack": "包装方式", "tran": "运输方式",
              "delivery": "交货日期", "address": "送货地址", "product": "产品", "layer": "层", "price": "单价",
              "fee": "附加计费", "fee_qty": "附加计费数量", "process": "工序", "newconf": "新建产品"}

#: 「其他」写的对不上 ERP 里任何一项时那一句（结果）
ERP_NOT_FOUND = "ERP 里没有「{value}」。"
ERP_NOT_DATE = "「{value}」不是一个日子。"
ERP_NOT_NUMBER = "「{value}」不是一个数。"
#: 逐层那一题点了「新建〈这一层〉」，而这一层要照 ERP 字典一格一格挑（结果：原因）
ERP_LAYER_NEEDS_WINDOW = "这一层要照 ERP 的字典一格一格挑，卡上挑不了。"

# ---------------------------------------------------------------- 一题点了没过去（2026-12-13，`stuck.py`）
#
# 用户 2026-12-13：「所有的页面轮回问题无非是程序本身bug或者是信息缺少，会话有义务让用户知道问题在哪里，并且给出解决方案」。
# 一题点了还停在这一题（或点了之后在后台没做成、又回到这一题）：卡上这一题下面摆一块——题头、问题在哪（一句原因）、
# 问题出在哪一头（名字）、几颗能接着点的键（真干活的：换一个、新建、打开录进 ERP 窗、看审单详情、再试一次、问明言AI…），
# 对话里也记一行。**这一块是铁律 12 的一处用户点名放行**（见 CLAUDE.md 铁律 12 末尾 2026-12-13 那一条、
# `tests/hint_allowlist.py` 的 `questionStuck…`）：键上照旧只有名字，原因一句话说完。

#: 那一块的题头（名字）
STUCK_TITLE = "这一题没过去"
#: 问题出在哪一头（名字）
CAUSE_NAMES = {"input": "写的对不上", "info": "缺资料", "program": "程序没做成"}
#: 原因那一行前面的名字
STUCK_WHY = "问题在哪：{why}"
#: 几颗键前面的名字
STUCK_FIXES = "怎么办"
#: 原因说不出来时（点了、写进去了，这一题照旧在这儿）
STUCK_SAME = "点了「{shown}」，这一题照旧在这儿。"
#: 写进去了、这一项照旧要问（结果：这一项此刻的样子）
STUCK_STILL = "记下了「{shown}」，「{label}」照旧是{status}"
#: 在后台没做成（录进 ERP、填写合同）而这一句结果没传回来
STUCK_LOST = "上一次点了「{shown}」，没做成。"
#: 对话里记的那一行（不带「订单助手：」，记的时候加）：「〈题〉」没过去：原因；可以：几样
STUCK_LINE = "「{title}」没过去：{why}"
STUCK_LINE_FIXES = "可以：{fixes}"
#: 认这一行是不是「没过去」那一行（对话里摆成另一种字色）
STUCK_MARK = "」没过去："

#: 解决办法那几颗键的名字（真干活的动作；FIX_ANSWER 那几颗的名字是 ERP 里那一项本身，数据）
FIX_WINDOW = "打开录进 ERP 窗"
FIX_INBOX = "看审单详情"
FIX_EXCUSE = "这一单不算缺…"
FIX_RETRY = "再试一次"
FIX_ASK_AI = "问明言AI"
FIX_ERP_ACCOUNT = "存 ERP 账号"
FIX_PREVIEW = "看合同预览"
FIX_OTHER = "重新写"
FIX_SKIP = "跳过这一题"
#: 「问明言AI」替人发出去的那一句（送给模型的字：人点了那颗键，话由程序拼）
ASK_AI_LINE = "订单助手里「{title}」点了「{shown}」没过去：{why}这一单该怎么办？"
