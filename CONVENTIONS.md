# 字段与命名名册（本工程唯一真值源）

新增字段先查此表；同一概念禁止出现第二套叫法。中文界面文案用「叫法」列。

## 单据

| 代码名 | 叫法 | 说明 |
|---|---|---|
| order_no | 订单号 | **2026-10-23 起一单唯一的号**：ERP（LKD）出的 JX 号，如 `JX260801004`（形态在 config/app.yaml 的 `order_no.external_pattern`）。没有就空着、界面写「未提供」，不再出 LS 临时号。库层唯一（`idx_orders_orderno_uniq`）。读写只走 `bll/store/order_ops`（`normalize_order_no` / `find_order` / `set_order_no` / `adopt_order`）。**2026-12-12 起一个文件夹能记几个**（几份已制合同各录一次 ERP、一份合同分几单）：第一个是 `orders.order_no`，其余另记在 `form_drafts`（`order-jx:<号>`）；全部号 `order_numbers` / `numbers_of`，整组换 `set_order_numbers`（编辑窗打开时的号交 `expected=`，窗开着时被改过就不改），`find_order` 认另记的号 |
| contract_no | （弃用） | 2026-10-23 用户「把现有结构里的合同号和任务单号都弃用，只用订单号」：`orders.contract_no`、`contracts.contract_no`、`orders.doc_no`（单据号）、`orders.external_order_no` 留在库里给还没升级的客户端，新代码不拿它当号用（过渡期两个例外：认 JX 号时也认老列里写着的那一单，填号时同一个号也写进 `contract_no`，见 `bll/store/order_ops.py` 文件头）；纸面合同上印的合同号不读。导出合同上「合同号」那一格（模板占位 `{{contract_no}}`）填这一单的订单号 |
| task_no | （任务单上印的号） | `JX + yyMMdd + nnn + .分单序`，如 `JX260801004.1`。2026-10-23 起**不当号用**：只存原文，去掉 `.分单序` 就是订单号（`importer.sheet_order_no`），界面与检索不摆它 |
| customer | 客户名称 | 归一后标准名；原文另存 customer_raw |
| project_name | 项目名称 | 全称；project_aliases 存别名/截断变体 |
| salesman | 业务员 | |
| order_date / delivery_date | 制单日期 / 交货日期 | ISO 格式 `YYYY-MM-DD` |
| quality_grade | 质量等级 | A/B/C/D |
| packaging | 包装方式 | 单头枚举字段；与备注"包装："行是两处，需交叉核对 |

## 明细行

| 代码名 | 叫法 | 说明 |
|---|---|---|
| glass_no | 玻璃编号 | =任务单"楼层编号"；后缀 J=异形/飞边 |
| product_config | 玻璃配置 | 原文；归一层结构存 config_layers_json |
| width_mm / height_mm | 宽 / 高 | mm，可带小数；料单列序宽在前 |
| qty | 数量 | 片 |
| piece_area_m2 / total_area_m2 | 单件面积 / 总面积 | ㎡ |
| perimeter_m | 周长 | m/片（任务单专有）= 2×(W+H)/1000 |
| unit_price / amount | 单价 / 金额 | 元/㎡、元；敏感字段，低权限不显示 |
| drawing_no / frame_drawing_no | 玻璃加工图编号 / 副框加工图编号 | `BLJG-xxx` / `FKJG-xxx`；`-`=无副框 |
| process_flow | 工艺流程 | 逗号串；顺序恒定，包装永远最后 |
| remark_raw / remark_slots_json | 备注原文 / 槽位化备注 | 12 类工序前缀 + 参数槽位 |

## 工序（备注前缀归一）

切割 / 切边 / 磨边 / 打孔 / 彩釉 / 钢化 / 均质 / 夹层(=夹胶) / 中空 / 粘副框(=附框) /
膜系(=镀膜) / 标签(=成品标签) / 包装 / 注(=注意=备注)

## 玻璃配置层结构

- 玻璃层：thickness_mm + substrate(超白/白玻) + coating(膜系号) + temper(钢化/半钢化/弯钢化±R) + extras(彩釉/均质/镀膜/来料)
- 胶片层：thickness_mm + kind(PVB/SGP) + color
- 空气层：thickness_mm + gas(A=空气/Ar=氩气) + spacer(铝条/暖边/黑铝) + structural(结)

## 主题维度（themeKey）

**2026-09-15 第二轮起只有一支强调色**：`accent.primary` 橙（深 `#F5822B` / 浅 `#B4530B`）。
`accent.order / check / chat / dwg` 四个键原先还留着、值全部等于 `accent.primary`，2026-10-05 第五波随 QSS
最后一处引用一起删了，各页的 `theme_key` 类属性同批删；QSS 里四族 `QWidget[themeKey=…]` 规则早已删。
起因：第一轮「整体转橙」只换了选中态，绿页标题 / 绿主按钮 / 绿页签 / 绿阶段线与橙输入框、
琥珀「发送」并存，用户报「整体美术设计非常混乱」。留档在 `bll/widgets/theme.py` 文件头，
锁在 `tests/test_single_accent.py`。**色值以 theme.py 为准，这里只是索引。**

## 数据库

- 纯 stdlib sqlite3，无 ORM；DDL 用 `_XXX_TABLE_SQL` 字符串模板（表名留 `{name}` 空位）。
- 复杂嵌套一律 `*_json TEXT` 列，不拆表。
- 枚举不在 DB 用 CHECK 锁死，校验放 config 层（现场会扩）。
