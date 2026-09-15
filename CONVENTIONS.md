# 字段与命名名册（本工程唯一真值源）

新增字段先查此表；同一概念禁止出现第二套叫法。中文界面文案用「叫法」列。

## 单据

| 代码名 | 叫法 | 说明 |
|---|---|---|
| contract_no | 合同号 | 如 `20260814051-1`。**2026-09-11 起界面一律叫「合同号」**（此前叫「单号」，与本表不一致；代码注释与旧留档里的「单号」= 本行）。没有号的单会自动补一个 `LS` 临时号，一号一单（`bll/store/order_ops.assign_order_no`） |
| task_no | 任务单号 | `JX + yyMMdd + nnn + .分单序`，如 `JX260801004.1` |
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

order(订单)=绿 `#27c06b` / check(核对)=橙 `#F19134` / chat(对话)=暖橙 `#E0A458` / dwg(图纸)=紫 `#845EED`

chat 2026-09-15 由青蓝 `#53B2CF` 改成暖橙（用户「整体配色从蓝色改到橙色」）。转橙后与 check 同族、靠深浅分，四维度的区分度低了一档——这是整体转橙的代价，留档在 `bll/widgets/theme.py` 文件头。**色值以 theme.py 为准，这里只是索引。**

## 数据库

- 纯 stdlib sqlite3，无 ORM；DDL 用 `_XXX_TABLE_SQL` 字符串模板（表名留 `{name}` 空位）。
- 复杂嵌套一律 `*_json TEXT` 列，不拆表。
- 枚举不在 DB 用 CHECK 锁死，校验放 config 层（现场会扩）。
