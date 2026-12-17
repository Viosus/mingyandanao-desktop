"""订单域数据契约（pydantic）。字段命名以 CONVENTIONS.md 名册为唯一真值源。

覆盖业务单据链：客户料单(XLS) → 带价料单 → 加工承揽合同(XLS) → 生产任务单(ReportServer.pdf)。
体例参照 D:\\Glass Agents\\schemas\\ ：契约只描述形状，不做业务校验（校验在 bll/check）。
金额/面积等数值保留源文件原值，不在契约层四舍五入。
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class MaterialLine(BaseModel):
    """料单明细行（一行一种玻璃编号）。"""

    seq: int | None = None
    glass_no: str = ""                    # 玻璃编号（=任务单"楼层编号"）；后缀 J=异形/飞边
    product_config: str = ""              # 玻璃配置原文（客户写法）
    color_no: str = ""                    # 厂家色号（如"见封样"）
    width_mm: float | None = None
    height_mm: float | None = None
    qty: int | None = None                # 数量（块/片）
    piece_area_m2: float | None = None
    total_area_m2: float | None = None
    unit_price: float | None = None       # 敏感字段；提料单-分单无此列
    #: 原件这一行**写着**的金额（2026-09-28）。只有厂里自己开的逐片表体（订单 / 加工承揽合同）
    #: 有「金额」列；客户料单没有这一列，恒为 None——**不拿面积 × 单价顶上**（铁律 3）。
    #: 入库那边另按「总面积 × 单价」算一份存进库（`stores._line_amount`），两者不混用。
    amount: float | None = None
    drawing_no: str = ""                  # 玻璃加工图编号（BLJG-xxx；DWG 连接键）
    frame_drawing_no: str = ""            # 副框加工图编号（FKJG-xxx；"-"=无副框）
    remark: str = ""
    #: 原件「半径」列写着的数（2026-10-19，客户报价单一列「半径」）：有数的是弯玻璃。**不落库**
    #: （`material_lines` 没有这一列，共库上也不能加），只给格式页程序读表出单据时用（`sheet_facts`）
    radius_mm: float | None = None
    #: 配置是照认表那一问说的几列连起来的（厚度一列、品种一列，2026-12-16 第四笔 B2，`table_rows._joined_config`）。
    #: **不落库**，只给报价标「程序推」（2026-12-07 拍板：拼出来的配置要人勾）
    config_joined: bool = False
    #: 模型说这一片宽高没写全、宽 / 高那一格写着字却读不成数时那一格的原文（「1555+1955」）。**不落库**，
    #: 只给报价挑大的当宽、标「程序推」（2026-12-07 拍板，`quote/grid_items`）
    width_text: str = ""
    height_text: str = ""
    #: 宽高写在同一格的，那一格里两个数以外写着的字（「3890×3270 R≥4000」里的「R≥4000」）。**不落库**，
    #: 只给报价写进备注、认弯弧半径（2026-12-02 报价收 Word 表格那一条，`quote/grid_items`）
    size_rest: str = ""
    #: 表上这一行每一格的原文（2026-12-17 第四笔 B4a，`table_rows._line`）。**不落库**，只给填表后补行认「异形 / 孔」那类记号
    #: （`row_guard.restore_rows`）
    source_cells: list[str] = Field(default_factory=list)


class MaterialSheet(BaseModel):
    """料单的一个工作表（如"1-玻璃单"、"2-南楼首层玻璃单"）。"""

    sheet_name: str = ""
    project_name: str = ""
    lines: list[MaterialLine] = Field(default_factory=list)
    total_qty: int | None = None          # 表内"总计"行数量
    total_area_m2: float | None = None    # 表内"总计"行面积
    notes: list[str] = Field(default_factory=list)   # 表尾备注（如"待现场复尺、尺寸无误后方可下单!"）
    #: 厂里开的订单 / 对账单那种逐片表体上的钱（2026-11-24 核对两框金额对账，`bll/check/box_money`）：附加计费逐项、
    #: 表尾的合计金额、预付订金、应付余额。**只在内存里**（`save_material_list` 照旧写固定那几列），客户料单那一种恒空
    extras: list["ContractExtraRow"] = Field(default_factory=list)
    total_amount: float | None = None
    deposit: float | None = None
    balance_due: float | None = None


class MaterialList(BaseModel):
    """一份料单文件（可能多表）。has_price 区分带价版与下车间分单版。"""

    source_file: str = ""
    project_name: str = ""
    has_price: bool = False
    sheets: list[MaterialSheet] = Field(default_factory=list)
    #: 解析过程中值得用户知道的问题（如公式格没有缓存值导致数字读成空）。
    #: 中文人话；空列表 = 没什么要说的。**这不是发现清单**，核对发现走 CheckFinding。
    warnings: list[str] = Field(default_factory=list)


class ContractPriceRow(BaseModel):
    """合同价档行：按"产品配置 + 尺寸档"汇总（不逐片）。"""

    product_config: str = ""
    size_tier: str = ""                   # 如"6米以内具体尺寸见料单"
    area_m2: float | None = None
    unit_price: float | None = None
    amount: float | None = None


class ContractExtraRow(BaseModel):
    """附加计费行（粘附框按米、切边按个、木箱、运费整笔等）。合同与厂里开的订单 / 对账单（`MaterialSheet.extras`）共用。"""

    name: str = ""                        # 如"粘附框共计 156.55 米"
    qty: float | None = None
    unit: str = ""                        # 米/个
    unit_price: float | None = None
    amount: float | None = None


class Contract(BaseModel):
    """加工承揽合同（供方开出，客户签章回传）。"""

    source_file: str = ""
    # 合同上印的合同号 2026-10-23 起不读、不存（用户「只用订单号」）：这一格删了
    supplier: str = ""
    customer: str = ""
    project_name: str = ""
    order_date: str = ""                  # ISO YYYY-MM-DD；解析不出则空串（如实缺省）
    delivery_date: str = ""
    pickup_method: str = ""               # 自提/代办运输
    price_rows: list[ContractPriceRow] = Field(default_factory=list)
    extra_rows: list[ContractExtraRow] = Field(default_factory=list)
    #: 认出是附加计费、却没写金额的那几行（2026-11-24，`bll/parsers/extra_rows` 文件头）：**不落库**（`save_contract` 只写
    #: `extra_rows_json`），合计自洽那一步拿它说「核不了」而不是报「金额不自洽」
    unpriced_extras: list[ContractExtraRow] = Field(default_factory=list)
    #: 附加计费读全了没有（2026-11-24）：True = 解析器照新认法读的（`all_fees=True`，导入、重解析、核对框读文件）；
    #: False = 从库里读回、导进来时还是老认法（`files.parsed_json` 快照里没有 `fees` 那一段：木箱、运费这类可能没读出来）；
    #: None = 没说（代码里直接造的合同），照「读全了」算。**不落库**，只给合计自洽那一步用
    fees_complete: bool | None = None
    total_area_m2: float | None = None
    total_amount: float | None = None
    deposit: float | None = None          # 定金
    balance_due: float | None = None      # 提(送)货前应结算货款
    requirements_text: str = ""           # 右上角"加工要求"大文本块原文
    terms_text: str = ""                  # 标准条款原文


class TaskLine(BaseModel):
    """生产任务单明细行。"""

    seq: int | None = None                # 订序（排产序号，不一定升序）
    glass_no: str = ""                    # 楼层编号（=料单"玻璃编号"）
    width_mm: float | None = None
    height_mm: float | None = None
    qty: int | None = None
    area_m2: float | None = None          # ㎡/片，2 位小数
    perimeter_m: float | None = None      # m/片，2 位小数
    process_req: str = ""                 # 行级"加工要求"列（中空/夹胶/图号：XXX/弯钢参数…）
    flow_card: str = ""                   # 流程卡号（001 / 001,002）


class TaskSheet(BaseModel):
    """生产任务单（ReportServer.pdf 的一页；ERP 录入格式）。"""

    source_file: str = ""
    page_no: int | None = None            # 在 PDF 中的页码（1 起）
    task_no: str = ""                     # JX+yyMMdd+nnn.分单序
    quality_grade: str = ""               # A/B/C/D
    customer: str = ""
    project_name: str = ""                # ⚠ ERP 字段过短，长项目名会被截断
    salesman: str = ""
    order_date: str = ""
    delivery_date: str = ""
    packaging: str = ""                   # 单头"包装方式"枚举（与备注"包装："行需交叉核对）
    product_name: str = ""                # 产品名称（厂内规范式配置串；折行需拼接）
    process_flow: list[str] = Field(default_factory=list)   # 工序序列（顺序恒定，包装最后）
    remark_raw: str = ""                  # "加工要求/备注"块合并原文（已按续行规则拼行）
    delivery_address: str = ""
    rack_person: str = ""                 # 分架人
    printer: str = ""                     # 打印人
    clerk: str = ""                       # 内勤制单（ERP 2026-12 新版式；营运开单的人，不是业务员；不落库）
    semi_piece: str = ""                  # 单片明细表的片别 A / B（半成品页；空 = 成品那张）。不落库，存库前筛掉
    lines: list[TaskLine] = Field(default_factory=list)
    total_qty: int | None = None
    total_area_m2: float | None = None
    total_perimeter_m: float | None = None


class RemarkEntry(BaseModel):
    """备注块拆出的一条：工序前缀（归一后）+ 正文。前缀为空 = 全局说明行。"""

    process: str = ""                     # 归一后工序名（切割/磨边/…/注）；"" = 全局行
    process_raw: str = ""                 # 原始前缀（夹胶/镀膜/成品标签…）
    text: str = ""                        # 正文（不含前缀，续行已拼接）


class CheckFinding(BaseModel):
    """核对发现：如实呈现，缺值标「未提供」，不编数。"""

    rule_id: str = ""
    severity: str = "error"               # error / warning / info
    message: str = ""                     # 给运营部看的人话
    expected: str = ""
    actual: str = ""
    where: str = ""                       # 出处（给人看的一句话：文件/表/行/单号）
    # 结构化来源（2026-08-29 加，用户反馈第 4 条「核对功能需要能链接到文件」）。
    # **不要靠解析 where 字符串反推**——任务单类的 where 只有单号没有路径，
    # 解析不牢靠；规则产出发现时就把来源带上，落库时按 source_file 回查 files.id。
    source_file: str = ""                 # 这条发现来自哪个源文件（路径原文）
    source_kind: str = ""                 # material_list / task_sheet / contract / ""
    # 「在第几行」——2026-09-16 用户「位置确实要精确到行号」。
    # **不落库**：`stores.save_check_report` 的 INSERT 列名是写死的十列，这一格不在里面；
    # 共库 RDS 上 `erpf_app` 没有 ALTER 权限，给 check_findings 加列会让所有客户端连不上库。
    # 所以它只活在「这一次按框核对」的内存里，由 `bll/check/rowhint.py` 在摆表之前算上去。
    # **不进 `where`**：`where` 落库成 `where_text` 是「忽略」功能的持久化签名
    # （`bll/check/dismiss.py:36-39`），改它的文案 = 现场已忽略的发现全部复活。
    # 算不出就留空——绝不编一个行号（铁律 3）。
    at_hint: str = ""                     # 如「第 28 行」；算不出就空
    # 「只看哪半截出处」——跨框比对的 `where` 是「A　对　B」两边拼起来的一句话，
    # 而定位只能指向**一份**文件。2026-09-16 用户拍板「核对框1为范本，检查核对框2的
    # 错误，这样依旧只用弹出一个文件」，所以这里存被查那一侧自己的半截。
    # **不拆半截会给出看着对的错行号**：`locate.sheet_of()` 用 `re.search` 取第一个
    # 匹配，拿范本框的分表名去被查框的文件里找行——实测 BL-503 定位到「1-玻璃单
    # 第 28 行」，而真值是「4-南立面玻璃第 5 行」，两行都真实存在、界面上看不出错。
    # 同 `at_hint`：不落库、不进 `where`、算不出就留空。
    at_where: str = ""                    # 被查那一侧的半截出处；跨框之外恒空
    # 「这一条说的是哪一片、哪几样」——2026-11-04 用户「核对不能要求只核对几个项」，核对要求按它筛
    # （`bll/check/focus`）。规则知道的就写上：跨框逐片那一条一次只说尺寸或只说数量，按规则一份表认不出是哪一样。
    # 没写就由 focus 按规则（`RULE_ASPECTS`）与出处里的「玻璃编号 X」认。**不落库**（同 `at_hint`）。
    item: str = ""                        # 这一条说的那一片的编号（键）；不是某一片的留空
    aspects: list[str] = Field(default_factory=list)   # 属于哪几样（focus.ASPECTS 的键）；空 = 按规则那份表
    column: str = ""                      # 普通表格那几条说的是哪一列（列名原文）；不是某一列的留空
    # 「点亮哪一块」——两框图纸逐处比对（2026-12-14，`bll/check/picture_diff`）说的那一处在被查那份原件上的位置：
    # [页(0 起), x, y, 宽, 高]，图片按像素、PDF 按点（同预览里摆页的坐标）。双击在预览里点亮它，只画在视图上、不改文件。
    # **不落库**（同 `at_hint`）；不是那条规则的留空。
    area: list[float] = Field(default_factory=list)


class CheckTally(BaseModel):
    """一条规则这一次**真比了多少项**（2026-09-15 加，只为核对报告的「对得上的」那一节）。

    为什么必须有这个东西
    --------------------
    发现列表只记「对不上的」。于是「这条规则比了 75 行、行行都对」与
    「这条规则一项都没比（那几列在这份表里压根没有值）」在界面上长得**一模一样**
    ——都是零条发现。核对报告要正面说一句「这些是对上的」，靠零条发现说这句话
    就是编数（铁律 3），同 data_root 那条「全程没有一句话说过这不是云库」的教训。

    规则**可以不报**：报了就说「75 行都对」，没报就只说「跑完没报问题」，
    两种说法在报告里是分得开的。不许拿零条发现反推比过了多少项。
    """

    rule_id: str = ""
    compared: int = 0                     # 真正比过的项数
    skipped: int = 0                      # 缺值跳过、没参与比对的项数
    unit: str = "项"                      # 计量单位：行 / 个价档 / 片 / 张…
    note: str = ""                        # 一句话补充（合计面积、合计金额之类），可空


class CheckReport(BaseModel):
    """一次核对运行的结果。"""

    findings: list[CheckFinding] = Field(default_factory=list)
    checked_rules: list[str] = Field(default_factory=list)
    passed: bool = True                   # 无 error 级发现
    summary: str = ""
    # 「比了多少项」的台账；按规则 id 一条。**只增不改**：老的调用方不传就是空列表，
    # 报告那边会退回「跑完没报问题」的说法（见 bll/check/report_text.py）。
    tallies: list[CheckTally] = Field(default_factory=list)
