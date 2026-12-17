# 31 · ERP 直连录入：员工不开 ERP，程序把已制合同录成 ERP 订单

> 2026-12-13 瘦身后的地图，只写现状。瘦身前全文（原节号、实测数、经过）：`../拍板/代码地图原文/平台-31-ERP直连录入.md`；拍板经过：`../拍板/平台-31-ERP直连录入.md`。

## 这块是什么

另一半是**读**（2026-12-14）：明言AI「ERP 查询」那一组用同一个本人账号读 ERP 里的订单（按客户、日期范围、订单号）、明细、挂的销售合同，
照 ERP 的单汇总返利、出一张返利审批表（`bll/erp_api/orders_read.py`、`bll/erp_rebate.py`、`bll/ai/erp_tools.py`，见口径 30）。

还有一路是**中转库**（2026-12-17）：有的厂另有人把 ERP 同步出一份只读 PostgreSQL（中融：派尔 ERP 经别人的同步程序放进阿里云 RDS PostgreSQL，库 `zr_delay`）。
明言AI「ERP 中转库」那一组（`relay_tables` 看表和列、`relay_query` 模型自己写一条 SELECT 查、`relay_export` 出成 xlsx）读它
（`bll/erp_relay.py`、`bll/ai/relay_tools.py`，见口径 32）。不用本人 ERP 账号，连接段随公司库配置（db.yaml 的 `relay`）按公司下发；只读，录单不走它。

员工用自己的 ERP 账号（LKD，ASP.NET + ExtJS 5）在电脑版里把「已制合同」里的合同（一份，或几份合成一张）录成 ERP 销售订单：对客户 / 项目 / 产品 / 销售合同、取号建单、录明细、附加计费、工序、审核，录完把 JX 号写回文件夹。代码全在 `bll/erp_api/`（纯 bll）。入口：资源页文件夹「已制合同」右键「录进 ERP…」与文件夹那一行「录进 ERP」、明言AI 的 `erp_push`、订单助手卡（最后一题）。网页版没有直连 ERP。与浏览器扩展那条（28 号）无关，那条已弃用。

## 文件地图

| 文件 | 管什么 |
|---|---|
| `bll/erp_api/session.py` | `ErpSession`：登录（浏览器表单 isclient=0）、cookie、过期重登一次、只认本厂资料那个 https 主机、`trust_env=False`、不跟跳转；`ErpError`；每次读写等 `READ_TIMEOUT_S`（本厂资料 `erp.timeout_s` 30～1800）；`STEPS` 说超时在哪一步；`waiting`；`block_network` |
| `account.py` | DPAPI 存本人 ERP 账号 `<data_root>/erp_web/<我们的登录账号>/erp_account.dat`，记着 ERP 主机 |
| `settings.py` | `erp:` 段与代码缺省（menu_code、order_prefix、requirements_join、order_defaults、delivery_fh、pack_types、by_category、catalog_hours、floor_split_seps…） |
| `catalog.py` | 产品、客户整份缓存 `<data_root>/cache/erp/<主机>/`、`customer_by_no`、`projects`、`CUSTOMER_KEYS` / `PROJECT_KEYS`、`cache_age` |
| `match.py` | 名称归一后逐字相等且恰好一个才算对上；人挑过的记 `form_drafts(erp-map:<种类>:<sha1>)`；`same_product` / `glue_of` / `product_scope`（中空产品按名字 + 胶深认） |
| `order_push.py` | 核心：`make_plan`、`choose_*` / `set_*`（人挑与改）、`problems()`、`execute` / `execute_split` / `push_for_order` / `approve_only` / `approve_entry`；加工要求 `set_requirements`；工艺勾选表 `flow_table` / `set_step` / `erp_routes`；分单 `split_lines` / `sub_plan`；`_Namer` 产品名；`pick_option`；`begin_new_customer` |
| `from_contract.py` | 已制合同 → 待录入单：`read_final`（`partial` = 几份合成一张的其中一份）、`draft_from_file`、`_format_draft`（照知识库「单据格式」读）、`_scan_as_doc`（扫描件）、`content_problems`、`merge_parts` / `merged_problems`（几份合成一张）、`enrich`（审单详情补空格）、`agreed_prices` |
| `client_contract.py` | 照「单据格式」读出的待录入单：同一单委托加工合同核单价 |
| `product_name.py` | 产品名称改写成 ERP 写法（借 `sheet_facts.canonical_config`） |
| `sales_contract.py` | 销售合同：候选、`assign` / `evaluate`（`by_name`）、新建、补明细、审核、`link` |
| `approve.py` | 尺寸确认、工艺确认、按流程审批；`edit_processes`（`DROP_KEY`）；`tasks_of` |
| `processes.py` / `steps.py` | 工序（合同加工要求 → 每种玻璃的工序、`apply_variants`、`wip_dict`）/ 加工要求按工序排（`refresh_steps`、`drop_bare`、`lock_reason`） |
| `fees.py` | 附加计费 → 明细加工费或手填附加费；`NEW_FEE` |
| `masterdata.py` | 新建项目 / 客户（`set_up_customer`、`customer_options`、`salesmen`）；`regions.py` 省市区县读取；`customer_sync.py` 把 ERP 客户补进本机客户资料 |
| `new_product.py` / `new_layer.py` | 新建产品（拿现成层拼）/ 新建这一层（半成品，照 ERP 字典拼，`rules` 认拼法） |
| `datadict.py` | ERP 字典里新建胶深、包装方式、运输方式、附加费名称：`ensure` |
| `scan_review.py` | 扫描件「核对明细」判据 |
| `gone.py` | ERP 里删了的单：`find_gone` / `forget` |
| `tasks.py` | 车间读任务单的字段映射 `FIELD_MAP`（见 32 号） |
| `bll/erp_entry.py` | 待录入单读写（`form_drafts` 零 DDL）：`load / save / set_erp_state / mark_done / note_tasks / note_approval / final_problem / plan_group / members_of / file_states / forget_numbers` |
| `bll/widgets/erp_text.py` | 窗与设置页的字 |
| `bll/order_assist/erp_ask.py` | 订单助手卡上一题一题问（题与判据） |
| `bll/inbox/order_values.py` | 这一单某一格最可信的值（审单详情），录 ERP 与资源页表单预填共用 |
| `ui/widgets/erp_push_dialog.py` | 「录进 ERP」挑选窗（零业务逻辑）；`erp_finals_dialog.py`（录哪几份、合成一张录还是各录一张）；另有 `erp_new_product_dialog.py`、`erp_new_layer_dialog.py`、`erp_region_dialog.py`、`erp_scan_review_dialog.py`、`order_numbers_dialog.py` |
| `activity/erp_push_flow.py` | `ErpPushFlow`（`start` / `go` / `push_ask` / `approve_go` / `queue`），各入口共用；`activity/erp_gone_check.py` 后台核单在不在 |
| `activity/orders_activity.py` | 资源页入口 `push_folder_to_erp`、`push_finals_to_erp`（右键）、`_erp_push_pick`、`_erp_push_merged`、`_erp_push_gate`、`erp_push_order` |
| `tools/erp_dict_probe.py` | ERP 字典只读探查（全 GET） |
| `bll/erp_api/orders_read.py` | 读 ERP 订单（2026-12-14）：`find_customer`（ERP 客户档案里认，恰好一家才算）、`list_orders`（客户 + 日期范围 / 只日期 / 订单号，本地逐行再核）、`order_lines`、`contract_lines`、`placed_zh`、`date_type_of` |
| `bll/erp_rebate.py` | 照 ERP 的单汇总返利：`collect`（每行返利单价照销售合同那一行、两边不一样空着点名）、`merged_form`（并成一张）、`export`（不登记）、`to_json` / `said_of` |
| `bll/ai/erp_tools.py` | 明言AI「ERP 查询」组：`erp_orders`、`erp_order_lines`、`erp_rebate`（只读）、`erp_rebate_file`（出一张返利审批表、不弹卡） |
| `bll/erp_relay.py` | ERP 中转库（PostgreSQL，pg8000 懒 import）：读 db.yaml 的 `relay` 段（`configured`）、只读事务里跑一条查询（`run_select`）、列表与列（`tables` / `columns`）、说人话的错（`RelayError`） |
| `bll/ai/relay_tools.py` | 明言AI「ERP 中转库」组：`relay_tables`、`relay_query`（只读）、`relay_export`（出一张 xlsx、不弹卡）；看价与受限账号两道闸、格子转字 |
| `tools/erp_order_probe.py` | ERP 订单清单只读探查（全 GET、不印值、口令只经环境变量） |
| `tools/erp_lookup_probe.py` | 按号查单查不查得到老单的只读探查（2026-12-15；挑四段年纪的单照各处原样按号查、查不到试按号 + 日期范围；车间近 30 天清单对比；全 GET、只印单号与几天前，`tests/test_erp_lookup_probe.py`） |
| `tests/erp_fake.py` | 假 ERP（测试零联网） |

## 数据怎么流

主链路（一份已制合同）：
1. 入口先核：`erp_entry.final_problem`（要录的必须是这一单「已制合同」里的一份）；这一份录过没有；文件夹上有认不出是哪一份录出来的号 → `ConfirmDialog`「录成新单」；记着没审完的 → 「接着审核？」。这几问排在取件读文件之前（`_erp_push_gate`）。
2. `from_contract.read_final` 读合同成待录入单（什么格式都读，见口径；扫描件 / 猜出来的先弹「核对明细」逐行勾）；`enrich` 用审单详情只补合同没写的格。
3. `make_plan`（后台读 ERP）：客户 / 项目 / 产品 / 销售合同逐格对；表头派生；产品名改写；工序、加工要求按工序排；`problems()` 有一条就不录。
4. 人在录单窗挑 / 改（或订单助手卡一题一题问，最后一题「录进 ERP」走 `push_ask`）。
5. `execute`：`_ensure_dicts`（字典）→ 客户 → 项目 → 产品 → 销售合同 → 取号 `/CodeFormat/MaxCode`（JX 号一拿到就记账）→ `ExistCode` → 表头 `/SellOrder/Edit` → 明细 `/SellOrder/RapidInput` → 逐格 `/SellOrder/QuickEditLine`（楼层编号 `Item`、单价 `Price`、图号写 `WorkCnt`）→ 附加计费 → 挂销售合同（`SaleSoTurnAdd` xtype=loadsale）→ 回读核对（行数、每行楼层编号 / 宽 / 高 / 数量 / 单价 / 产品，差 0.005 内算一样）。
6. 回读对上才 `mark_done` 写回订单号；分几单录时第一单经 `mark_done`、其余 `order_ops.add_order_no`。
7. 审核 `approve_entry`：JudgeSoRepeat → 尺寸确认 `SizeQR` → 逐片工序 `SOWip` / `SopWipsEdit` → 工艺确认 `SopWipPass` → `AccountsCheck` → `SHItem` / `BillPass` 一级一级审到 `approve_until`；有提醒不替人决定，问「照样审核」；审到生效读回生产任务单号记进 `erp.tasks`。

几份一起录（2026-12-14）：几份能录时挑的那一扇（`ErpFinalsDialog`）勾几份、点「合成一张录」或「各录一张」（文件夹那一行、右键选中几份、明言AI `file_ids` + `merge` 同一条路）。
- 合成一张：`OrdersActivity._erp_push_merged` 先 `erp_entry.plan_group`（几份都在已制合同里、没有一份另录出过单；单独录到一半的那一份排第一）→ `_erp_push_gate`（以第一份为准）→ 后台一份一份取回、`read_final(partial=True)` → `merge_parts` → 界面线程上表头写得不一样的一格一格问（`ChoiceDialog`，一个不预选）→ `merged_problems` → 待录入单带 `final_ids` 交 `ErpPushFlow.start(final_id=第一份)`；`_read_erp` 与 `go` 各过一遍 `plan_group`，`save(members=)` 记全几份、删掉另外几份自己那一行没号的。
- 各录一张：`ErpPushFlow.queue(这一项, 后几项)`，`go` 录成了 `_advance` 起下一项（那一句录成的话接在下一项「正在取回」前面），没录成 / 取消 / 读不成清掉。

ERP 接口与字段事实（真 ERP 探出来的）：
- 登录 GET `/` 取 `login2krnd` → POST `/Index/doLogin`；取号 `MaxCode`（订单 code 2502、前缀 JX；销售合同 code 2500、前缀 S；客户 2008）；订单表头 `/SellOrder/Edit` 交整条记录 JSON（字段表每次现读前端模型脚本）；表头「编号」`CNo` 不在模型字段表里，有值就交。
- **明细 `ItemID` 是产品表的 `ItemID` 不是 `FID`；`Length` = 宽、`Width` = 高；加工要求 `QltyMem` 段与段用 `&`。**
- 删：`/SellOrder/DelLine` + `/SellOrder/Delete`；审核反审用 BillPass 的「反审」项。**ERP 会把删掉的单号再发给下一张新单**：接着录只认取号时的单据 ID（`djid`），号在而 ID 对不上 = 号被重发，另取号。
- 销售合同：`/SaleSoCtrl/Edit` / `AddDtl` / `EditDtl`，审核菜单 2500 要每行「核定提成点」`Commission1` 与「返利平方单价」`FLPrice`；候选 `/SellOrder/SaleSoTurn?xtype=1|2`；挂 `SaleSoTurnAdd`（loadsale，不用 add）。
- 新建产品：`/BaseItem/Add`（各层 JSON；整数格交整数，交 1.0 会整份拒层而产品那一行已存下）、`/BaseItem/VerifyWipSort`、`/BaseItem/Placed`、`/BaseItem/Delete`（先停用）；夹层中空是虚拟层 A 挂 AA / A1 / AB。
- 新建客户：`MaxCode` → `ExistCode` → `/Customer/Add`（存成未启用）→ 建第一个项目 `/Project/Add`（ProjectCode 与 ProjectName 都交名字）→ 启用 `/Customer/Edit` Placed T；启用前名下必须有项目。`LinkMan` / `LinkTel` 不在项目模型里。
- 附加计费：明细加工费 `/SellOrder/DtlFeeCfg`（load）→ `DtlFeeCtrlV`（每片几个，ERP 乘片数）→ `EditFJFee` 改单价；手填 `AddFJFee` + `EditFJFee`；读 `FJFee`、删 `DelFJFee`。整行 `EditLine` 交 M01 与 `QuickEditLine` 交 M01 都不行。
- 工艺流程：尺寸确认之后才有 `/SellOrder/SOWip`；工艺确认之后改不了；工序字典 `/BaseItem/ProDict`（先后 FLine：切割 10 < 磨边 28 < 打孔 80 < 彩釉 100 < 钢化 160 < 均质 170 < 外协镀膜 175 < 夹层合片 201 < 中空 300 < 包装 400；防火 / 来料 / 外协夹胶等是 0）。彩釉、均质、外协镀膜跟着产品走（层名带字样），逐片手加的多是打孔、外协中空、夹层下架、包装。
- 生产任务单 `.1` / `.2`：订单审到生效时 ERP 自己按「产品 + 工艺流程」分组生成，`/ProduceTask/List?sodjno=` 读；明言大脑订单号写不带 `.n` 的订单号本身。
- 客户档案 `/Customer/List?Placed=T` 一次全部（不理 limit）：联系人 `Linkman`、电话 `FTel` / `Fax`、`FProvince` / `FCITY` / `FREGION`、物流区域 `FSort`、业务员 `BPName`、统计分类 `FCat`、`IsHT` 合同户、`IsCountAR` 账款按项目。项目地区 `/Province/ListByParent`（名字连起来如「河北省沧州市青县」）。
- 读订单（2026-12-14 `tools/erp_order_probe.py` 只读探两趟）：`/SellOrder/List` 按客户 `CTName` / `ctname` / `CTNo` 服务端能筛；按日期是前端检索栏
  `dstart` / `dend`（YYYY-MM-DD），`datetype` 取 ''（单据日期）/ 'jh'（交货日期）/ 'tg'（审核日期）；**带日期范围一次交回全部行、不翻页**（limit 不认，
  锦绣前程 11 月整月 334 行）；不带日期 ERP 只给最近几天 30 行；新的在前，没有 total。表头另有 `TGDate`、`SumNum`、`SumMJ`、`ZJSMJ`、`BizOpName`、`TransNo`。
  订单明细上 `Price`（订单单价）、`PFPrice`（挂上的销售合同价）、`FLPrice`（返利平方单价）、`TransNo` / `TransID`（S 号 / 合同明细 `LID`）都在；
  探到的那一行订单行 FLPrice 与合同行一样，Price 与 PFPrice 不一样或一边空。`/SaleSoCtrl/List` 的 CTName 服务端筛不了。
- 字典：胶深（生产字典，菜单 2006）、包装 / 运输 / 其他费用（销售字典，菜单 2007）读 `/DataDict/List1?ext=dd|sd`（Placed 空 = 全部），加一条 = `MaxCode`（parentcode 字典类别）→ `ExistCode` → `/DataDict/Add`（新条停用）→ `/DataDict/Edit` Placed T。

## 不能退回去的口径

1. 只录这一单「已制合同」里的合同；整理页转出的、审单详情草稿、存着的待录入单都不直接录；直连 ERP 的厂（本厂资料有 ERP 地址）整理页不摆「录入 ERP」（存待录入单给扩展），没配地址的厂照旧。判据 `erp_entry.final_problem`，读 ERP 前问一次、真录前再问一次（2026-11-20）。
2. 每人用自己的 ERP 账号，口令 DPAPI 存本人电脑、不进日志；只走浏览器登录表单，不模仿 LKD 客户端签名（2026-11-17）。
3. 程序一并审核；审核前提醒不替人决定；审到 `approve_until`，账号按不动就停说原因（2026-11-17）。
4. 一个数不编：产品 / 客户 / 项目对不上、宽高数量缺了，`problems()` 有一条就不录；名称归一后恰好一个才算对上，两个以上摆候选（2026-11-17）。
5. 一份已制合同只建一张 ERP 单：JX 号建表头前就记账；再录接着同一张（先删已有明细重录）；号在 ID 不对另取号；新建合同的 S 号要客户也对上、新建客户编号要名字也对上才接着用（2026-12-12）。
6. 回读对上才写回 JX；每一份已制合同一行待录入单 `erp-entry:<files.id>`，老 `erp-entry` 那一行照旧只给第一份拿到 JX 的合同（老版本只认它），不在一行里放表；`_slot` 与 `_resolve` 同一个先后（2026-12-12）。
7. 一个文件夹可记几个订单号：第一个是 `orders.order_no`，其余 `form_drafts(order-jx:<号>)`；整组换只走 `order_ops.set_order_numbers`（带打开时的号 `expected`）；按订单号找单一律 `find_order`（2026-12-12）。
8. 订单缺省码（SoType / OursNo / PackType…）只在本厂资料 `erp:` 段，代码与随包模板不写；没配就不录。统计分类、业务员随 ERP 客户档案；业务员取单据「业务经理」，没有取客户档案，都没有不录；业务员名单读得出而不在里面就拦（2026-11-18、12-02）。
9. 合同户 / `contract_required` 的客户每单挂销售合同：候选 = 这个客户一年内审过的合同；盖得住且单价一样恰好一张才自动挑，否则缺省新建（每行核定提成点、返利平方单价人填，合同上写了返利才预填）；审过的合同不替人改，对不上另建；挂不上先按编号、再按名字（合同里恰好一种产品对得上才换，人刚挑的不替人换）（2026-11-18、12-04）。
10. 账款按项目分的客户（`IsCountAR`）没挑项目就不录；新客户 ERP 存成未启用，启用前要有第一个项目；同名已有就用它、不替别人的档案建项目或启用（2026-11-19、11-18）。
11. 工序：产品自带的不动，除非人在「工艺流程」勾选表里勾掉——勾掉走 `approve.edit_processes` 的 `DROP_KEY`，ERP 不让去就停在工艺确认前说原因；中空 / 夹层 / 字典里没有先后的不能新勾；先挑 ERP 现成的带这道工序的产品，没有才逐片加；定不了做在哪几片问人、不替人挑（2026-12-08）。
12. 加工要求：按 ERP 工序一行一道（合同上说这道的那句接在后面），没写的只写工序名；只写工序名的行不拿去认工序与包装（`content_lines`）；工序一道都不编，字典读不出就只按合同那几行；人在窗里能改，改了重推包装 / 运输 / 送货地址 / 工序 / 胶深对产品；接着录同一张时表头不重交（改已有订单表头没验过），不一样就在结果里说（2026-11-23、12-02）。
13. 已制合同只看内容全不全，不判格式：需方 + 逐片 + 每行产品名称 / 宽 / 高 / 数量；单价不在读的那一步拦，先后 单子 → 同一单委托加工合同 → 客户约定价（`agreed_prices`）→ 录单窗人填；外协单写的是外协厂家、读不出需方，照拦（2026-11-24、12-08）。
14. 已制合同什么格式都读，按内容不按后缀：PDF（读不出逐片再照原样摆成格子，零模型）、Word / RTF / 假 Excel / CSV 等摆成格子（`any_grid`）、压缩包一份份读（内容不一样交 `choices` 由人挑）、图片与扫描件走视觉模型认字再读；别家模板哪一列、哪一行是什么经 `column_map` 认（2026-12-16 第四笔 B3 起不再借报价那张表头词表）；程序自己出的 Word 大合同照自带的读法读（`own_reading`，不问模型）；表头只写「尺寸」没说宽高先后、本厂也没定规则的，只有录 ERP 这一读照书写先后摆成前宽后高、记 `guessed`（`contract_diff.read_contract(guess_size=True)` → `column_map.guessing_size_order`，12-12 拍板、12-16 用户「录 ERP 照 12-12 先摆再核」；整理、核对、报价照旧不猜）；需方是本厂自己的不收（`company.is_own_name`）；知识库「单据格式」认得出的以它为准；零模型那几道不碰扫描页（2026-12-12）。
15. 扫描件 / 照片读出来恒 `scanned`、算式推出的恒 `guessed`，录之前先弹「核对明细」逐行勾（窗里能改，面积金额对不上只标红）；页数超过 20、哪页没认出字整份不录；弹窗放在读 ERP 之前（2026-11-21）。
16. 图纸、扫描件认不全的不替人补：产品名称读成半截（开头接着上一行、括号没配上）不录；数量 / 面积 / 单价哪一格表头认丢，只有恰好一个值算得通才填并记 `guessed`（2026-12-12）。
17. 产品名称写成 ERP 写法：先旗滨代号 `terms.erp_name`（只在原文认得出是旗滨时用，整串读得懂才写）；原写法 ERP 里对得上、或人挑过记住的照用；别的照转合同那一套（`canonical_config`），照合同添了「(结)」「(透明)」「暖边」的那份只在 ERP 里一字有时才用；有一层认不出（`letters_known`）又不在清单里的整串不改；原写法留在 `code`（2026-12-13）。
18. 中空产品认「名字 + 胶深」：编号末尾正是这个胶深的恰好一个才对上；同名胶深都不对时摆候选、可新建；人挑的按胶深分开记；每行胶深 `line_glue` 代号里写着的优先（2026-12-04、12-08）。
19. 能在 ERP 里新建的：产品（只拿 ERP 现成的层拼，同一种位置放宽；对不上的层逐层从 ERP 半成品里挑或「新建这一层」，拼出的名字 ERP 里已有就用它）、半成品一层（拼法参数 ERP 前端读不到，靠现成层倒推，分不出就不建）、项目（有客户就永远能新建，名字要填）、客户、胶深 / 包装 / 运输 / 附加费名称（字典里先在全部条目里按名字找，停用的启用，都没有才加）。建客户 / 产品 / 字典项一律人点了才建；字典项录的时候才写、先于建客户；比层名一律去掉「无处理」；胶深字典里编码对不上的档（`glue_conflict`）不用不建（2026-12-04）。
  新建产品前后的钩子：拼不成（ERP 里哪儿都没有这一层）就拦下说是哪一层，不替 ERP 编（2026-11-24）。
20. 附加计费：按个收的打孔 / 开夹录成明细加工费，每行个数只从编号原文读、乘片数要等于合同数量，对不上不替人分；别的录手填附加费；没挑的不录、「不录进 ERP」要说出来；只写总价的数量 1、单价 = 总价；录之前先清掉这一单已有的附加费（2026-11-18、12-04）。
21. 单价录单窗只在 `price_editable` 的几行能填（空着 / 对不上 / 出处是约定价、合同、人填）；单子上写着的不给改；同一张加工单同一种玻璃的几行一起换（2026-12-08）。
22. 图号写进明细 `WorkCnt`「图号：XXX」，不写 `DrawingNo`（那是 ERP 图纸文件绑定）；客户合同号写表头 `CNo` 与新建销售合同 `InsNo`；联系人 / 电话没写时照 ERP 订单窗口自己的带法（项目的在前、客户档案在后）；项目地区缺省客户档案省 + 市（2026-12-08）。
23. 一份合同分几单：第几单记在明细行与附加计费的 `part`；`execute_split` 先用整份 plan 备好新建的字典 / 客户 / 项目 / 产品 / 销售合同（一份合同一张销售合同），每单 `execute(prepared=True)`；记账最外层照旧是第一单的，只有一单时没有 `parts`；审核一张一张审（2026-12-08）。
24. ERP 里删了的单：按号查不到、或单据 ID 对不上才算删了，连不上 ERP 一个字不改；清掉的是待录入单的录入状态与文件夹上对应的号，人手填的、别的已制合同录出来的号不动；进文件夹（隔 `erp.gone_check_minutes`）与点「录进 ERP」前都核（2026-12-13）。
25. 超时：写请求超时不重发（ERP 可能还在做），没录成那句接事实「ERP 里的 JX… 没录完」；连不上照旧 15 秒就说；界面线程上等 ERP 最多 60 秒（2026-11-23）。
26. 订单助手问人：判据只在 `order_push`（整理）与 `erp_ask`（问），录单窗与卡上不各写一份；卡上答一题绝不在界面线程读 ERP；程序猜不准的（客户、业务员、产品）只推荐不替人选；「其他」写的要对得上 ERP 里的一项；读完等人答的那一份 30 分钟作废（2026-12-13）。
    卡上不许转圈（2026-12-13 晚）：新建产品毛病不出在哪一层没找到（`draft.problems` 而没有 `missing`）当场说、不逐层问；逐层挑完 / 「照 ERP 的层新建？」点了还建不成，
    记进 `ErpAsk.no_create`——产品那一题不再摆「新建产品」、题目下面写「新建没成：原因」，`Applied.back` 指回那一题；每一层都对上、拼出来的名字和合同不一样摆一题
    「照 ERP 的层新建？」（种类 `newconf`，`confirm_new`）；「新建这一层」要照字典一格一格挑的卡上不当答了；「其他」写的对不上交回名字相近的那几项与「新建」（`Applied.fixes`，
    产品 / 客户 / 名单各一个 `_near_*`）；点了「录进 ERP」后台录着时卡上摆「正在录进 ERP」（`mark_pushing`，`ErpPushFlow.go` 起、`done` 收）；`ErpPushFlow.say` 每一句也交给
    `listeners`（订单助手的控制器听着：后台没成那一句进「这一题没过去」，读 ERP 没成也重摆卡片——原先一直摆着「正在读 ERP」）。
27. 包装 / 运输方式认不出时拿合同那句与 ERP 两份下拉比（`pick_option`）；交货日期写天数照订单日期往后数；新客户省市区县从 ERP 地区表挑，「地区」那格叫「物流区域」（2026-12-13、12-08）。
28. 测试、自检零联网（`session.block_network`），用例只用假 ERP；扩展端录入（`ERP_ASSISTANT_AUTO_ENTER`）缺省关。
29. 几份已制合同一起录：挑几份时人定合成一张还是各录一张（缺省一个都不勾）；合成一张的那几份宽松地读、合起来再核内容全不全，表头写得不一样的空着问人、两边都摆、一个不预选；一张记在第一份那一行（`final_ids`），有了号那几份都算它的（`_holder`），**只许同样那几份接着录**（`plan_group`），只一份单独录到一半的可以再合进几份接着录那一张；各录一张录成一项才起下一项（2026-12-14）。

30. 明言AI 读 ERP（2026-12-14，用户：「很多erp里面的信息不知道能不能读到，今天锦绣前程张迪尝试用明言AI读取erp中某公司11月的所有订单然后出返利审批表，
    没有成功」）：「ERP 查询」组四个工具，`needs_db=False`、`needs_data="erp"`（`company_data._has_erp`：电脑版、本厂资料有 ERP 地址才摆）、组归
    `features.GROUP_FEATURES["erp"]`（侧栏「ERP」那一项）。别退回去：客户先在 ERP 客户档案里认，几家 / 没有交相近的几家问人、不替人挑，认定了按
    `CTNo` 筛；**服务端筛过的本地逐行再核**（客户编号、那一种日期在范围里），对不上的丢、记个数；不给日期范围又不给订单号不读（ERP 不带日期只给最近几天），
    范围超过 366 天不读；返利单价照销售合同那一行的 `FLPrice`（0 也算答案），读不到用订单行的，**两边不一样那一行空着、两边都摆、点名哪单第几行**；
    没挂合同的行订单行上大于 0 才算（0 多半是缺省）；合同单价照订单 `Price`（空 / 0 用 `PFPrice`），两个不一样照 Price 并点名；结算面积、返利总计只用
    `rebate_form.area` / `rebate_total`；一单有一行算不出不算进合计；返利审批表**所有单并成一张**（用户拍板），项目名称几个项目用「、」连、照时间先后，
    行按产品第一次出现的先后排（同一种并一格），落 exports、不登记；返利两个工具先过 `rebate_summary._gate`（`orders.rebate` + 看价），过不了一个请求都不发；
    清单与明细没看价权限不交金额单价返利。没在真 ERP 上跑过工具本身（只读探过接口）、没用真模型问过。

31. ERP 交互排查（2026-12-15，用户：「借此机会，排查一下erp交互相关的问题，重点考察订单号返回对应、任务单在车间中的对应和写入时的格式不符引起的录入失败」；
    第一批「先做第一批」，`tests/test_erp_audit_1215.py`）。别退回去：读 ERP 前端模型脚本先去掉 `//` 与 `/* */` 注释（`order_push._drop_js_comments`，
    引号里的照留）——订单模型里注释掉的 `defaultValue: '现金'`（结算方式）、`'001'`、`'产品'`（统计分类）原先当缺省交了，每一单都是「现金」，
    `//calculate:` 又让 `IsQrcode` 整个丢了；12-08 抓的 17 份模型比过，只变了这几格与客户的 `FCtry`（本厂资料 `customer_defaults` 自己写着「中国」）。
    ERP 说没成的原因认 `error` / `msg` / `message` / `Message` / `errmsg`（`session._WHY_KEYS`）；回 4xx / 5xx、回来的不是数据、没成又没写原因，
    ERP 回话的要点（去标签与脚本、截 300 字，`session._gist`）记进运行记录，交上去的参数一律不记，给人看的那一句不变。
    录成了的那一句开头只此一份 `order_push.PUSHED`，认它用 `pushed`（订单助手据此扔掉点过的那一笔、把 JX 号记进对话，见 24 号）。

32. ERP 中转库（2026-12-17，用户：「需要能用明言AI读取并调用任何这个库里的信息。」，`tests/test_erp_relay_1217.py`）。别退回去：
    ① **通用的，不替模型决定查什么**：看表和列、模型自己写 SQL、出表三样，不按业务一样样做专门的查询工具；哪张表什么意思不写进程序（模型自己看、要写就写进那家的公司知识）。
    ② 连接只来自 db.yaml 的 `relay` 段（`erp_relay._settings`；engine 只认 postgresql、host 只许阿里云 RDS 后缀 `db_provision.host_allowed`、
    root / admin / postgres 一类账号当没配、TODO 占位当没配；代码层缺省 `DEFAULTS` 与 `config/db.example.yaml` 同值）；`needs_data="relay"`（`company_data._has_relay`，不碰网）。
    ③ 只读三道：库给的是只读账号（真正挡写的那一道）；每次 `SET statement_timeout` + `START TRANSACTION READ ONLY`、跑完 `ROLLBACK`；
    用户 SQL 去末尾分号、包成 `SELECT * FROM (…) AS _q LIMIT n+1`（一次一条、带写的 CTE 进不了子查询，多取一行判截断）。
    ④ 三个工具先过看价（`tools.price_allowed` 交回非空就拒）与受限账号（`limits.restricted`，含外协）两道闸，过不了一个请求都不发——中转库里什么都有、没法逐列拦价、没法按人筛单；
    组归 `GROUP_FEATURES["relay"] = "erp"`。⑤ 给模型的行：缺省 200、最多 1000，一格 300 字、整份约 6 万字，截了标 `truncated`；出表最多 10 万行、时限用 `export_timeout_s`。
    ⑥ TLS：`ssl: true` 时与公司 MySQL 库同一份判据（`dbapi.rds_ssl_context` 包 `_ssl_for`，地区 CA、核主机名）；`ssl: false` 不加密（中融那台拒 SSL）。
    ⑦ pg8000.native 把 `:字母` 当参数占位（数组切片 `a[1:n]` 会撞上，报错里说了写法）。Win7 那套钉 `pg8000<1.31`（1.31 起要 Python 3.11），1.30.5 在 3.8 上真连过。

## 改它要跑的测试

`tests/test_erp_relay_1217.py`（中转库）、`tests/test_erp_audit_1215.py`、`tests/test_erp_read_1214.py`、`tests/test_erp_api.py`、`test_erp_push_1202.py`、`test_erp_contract_approve.py`、`test_erp_contract_names_1204.py`、`test_erp_push_review_1204.py`、`test_erp_processes.py`、`test_erp_flow_picks_1208.py`、`test_erp_fees.py`、`test_erp_new_product.py`、`test_erp_new_product_layers_1204b.py`、`test_erp_new_layer_1204.py`、`test_erp_new_customer.py`、`test_erp_masterdata.py`、`test_erp_datadict_1204.py`、`test_erp_dict_probe.py`、`test_erp_lookup_probe.py`、`test_erp_customer_info_1208.py`、`test_erp_big_company_1207.py`、`test_erp_qibin_codes_1208.py`、`test_erp_split_1208.py`、`test_erp_split_groups_1212.py`、`test_erp_many_finals_1212.py`、`test_erp_multi_jx_ui_1212.py`、`test_erp_merge_finals_1214.py`、`test_erp_fixes_1213.py`、`test_erp_ask_1213.py`、`test_erp_ask_offscreen_1213.py`、`test_erp_push_ui_offscreen.py`、`test_erp_entry.py`、`test_erp_dead_buttons_offscreen.py`、`test_final_contract_any_format.py`、`test_order_numbers_1212.py`、`test_order_numbers_dialog_1212.py`、`test_web_order_numbers_1212.py`、`test_visible_entry_points_1119.py`、`test_min_rows.py`（录单窗各表起码三行）。弹窗关多了几扇（挑选窗、录哪几份、新建产品、新建这一层、核对明细、地区、订单号），改窗要跑 `tools/win7_dialog_sweep.py`。

## 已知没做 / 没验过

- 一张真客户的单、第二份已制合同、几份合成一张、分几单、勾掉产品自带工序（12-09 用测试单走过）、字典真加一条、新建半成品、逐层挑、业务员名单、删单核对，都没在真 ERP 上完整验过，第一次要员工在场用测试客户「样品」走一遍再删。
- 新建合同的到期日 `DQDate` 等于订单日期是否合理没查；停用产品 / 同名停用项目 ERP 怎么拦没验。
- 合同固定话术（质量符合国标、含税、付清余款）仍跟着进 ERP 加工要求，要不要缺省去掉等用户定。
- 还读不了：只有价档没有逐片的合同、产品名称写在跨好几行大格子里的照片、按最低计费面积收的行算式不通那几格（空着）、外协单。
- 插件服务只认 `orders.order_no`（插件已弃用，不跟）；网页版无直连 ERP。
- 2026-12-15 排查查出、还没改的（等真 ERP 核实或用户定）：
  - **按号查单 `/SellOrder/List?DJNo=` 不带日期范围**（`gone.find_gone`、`order_push._existing`、`approve.head`、`orders_read` 按号、车间 `order_head`），
    只在当天 / 隔天的单上用过；12-14 探到不带日期 ERP 只给最近几天。要是按号查也套这个窗口：删单核对会清掉老单还有效的号、下次录建出重单，
    接着录会悄悄另取号。拿一张两三周前的 JX 号只读查一次就能定：`tools/erp_lookup_probe.py`（写好了，等用户在场时拿本人账号跑）。
  - 已经录进 ERP 的单表头结算方式都是「现金」（上一条修之前），要不要改回去等用户定。表头不照客户档案带 `DJJSType`（结算方式）、`MinMJ`、`DiscdRate`、
    `FSaved`（是否开票）、`IsQrcode` 等（ERP 自己的窗口选了客户就带），`MinMJ` / `DiscdRate` 会改 ERP 算的结算面积与金额。
  - 表头写完只核单在不在：加工要求、交货日期、编号、包装、运输、送货地址没回读（编号 12-09 丢过一次）；明细加工费的个数、销售合同明细的提成点 / 返利单价也没回读。
    提成点、返利单价写成「3%」照交；数量 2.5、-1 不拦；一行加工要求里的 `&` 到 ERP 成了换行。
  - ERP 回空内容算成功、回 `{"error": …}` 不带 `success` 也算成功；任何 302 都当登录过期、重登后把写请求再交一次。
  - 单号被 ERP 重发、老文件夹还挂着这个号：新单的号写不回去，按号找单找到老文件夹。
  - 一份合同分几单、第一单成了第二单没成：第一单的号不写回；有人在 ERP 里把第一单审了，之后每次重录都停在「已经审核过」，第二单录不进去。
  - 删单核对清掉号之后，`forget_numbers` 留下的销售合同号、新建客户在 `save()` 里被丢掉，下次录又建一张合同或说客户已有。
  - 销售合同接着用只认号 + 客户；录的过程中抛的不是 `ErpError`（写库那几步）只说「正在录进 ERP时出错了」、不带 JX 号。
  - 测试用的假 ERP 什么都收、永远回规整的成功：不拦小数数量、超长、空单价，不回错误页 / 空内容 / 跳转。
- ERP 中转库（2026-12-17）：
  - 中融那台：只读号 `brain_reader` 已建、连接段已放进服务器上中融的 db.yaml（12-17，记录与回退在《账号系统上线_管理员落地》18 节）；
    中融的电脑要升到 1.36.0 起、再登录或刷新配置才摆这一组。只放中融的目录（用户：「这个中转库只有中融用户可以读」）。
  - 那台库拒 SSL，配置只能写 `ssl: false`（明文过公网）；那边开了 SSL 改成 true，PG 的 TLS 握手与地区 CA 没真验过。
  - 12-17 看到的新鲜度：在制库存、发货摘要、定向补拉在写，产品、订单明细、流转卡停在 12-16 02:00，同步日志停在 12-16 20:00——要请搭它的人确认每天那一轮写不写到这里。
  - 网页版：bll 是同一份；`brain-web@zr` 的 db.yaml 是链到中融私有目录的，所以那边也带着 `relay` 段，ECS 到那台库 5432 通（12-17 查过），
    但中融网页版没对浏览器开，在网页里真问过没有。
  - 只用真模型问过两句（11 月发货按客户汇总、6+12A+6 双银中空产品出表，都对）；表的意思没写进中融的公司知识，模型自己看列、试几行。
