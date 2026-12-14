<!-- 代码地图 平台/31-ERP直连录入.md 瘦身前的全文（2026-12-13 逐字备份；以下逐字节同原文件）。现行地图在 ../../平台/31-ERP直连录入.md -->
# 31 · ERP 直连录入：员工不开 ERP，程序把制好的合同录成 ERP 订单（2026-11-17 起）

> 代码地图，给下一个会话读。代码在 `bll/erp_api/`（纯 bll）；测试 `tests/test_erp_api.py` + 假 ERP `tests/erp_fake.py`。
> 计划文件 `C:\Users\Administrator\.claude\plans\erp-erp-erp-2026017-jx123456-starry-clover.md`（分期与拍板）。
> 走浏览器扩展的那一条（11-02，员工开着 ERP 页面点侧栏）见 28 号三之四；这一条不需要开 ERP。

## 一、由来与拍板

用户 2026-11-17：「现在我们有了 erp 的地址，但是并没有把制好的合同的所有信息一键导入 erp 的功能」，补充「最终的目的是员工
完全不用打开 erp 就可以录入」。给了一位营运的 ERP 账号做调研。拍板四条（问过，别再问）：

1. **每人用自己的 ERP 账号**：电脑版设置里填一次，口令 DPAPI 加密存在本人电脑上；ERP 里制单人就是本人。
2. **对不上资料时摆候选让人挑，有时要新建**：程序不自己新建，人在挑选窗里点「在 ERP 里新建」才建（产品 / 客户 / 项目）。
3. **程序一并审核**（取代 10-24 / 11-02「不审核」）。
4. **三处入口**：整理页转出的合同、资源页「已制合同」、明言AI 对话。
   **2026-11-20 取代**（用户：员工「不知道什么时候才可以写入erp，是合同做好的时候还是ai审单审好的时候」→「改成已制合同里面放了
   最终合同以后才能录入erp就行了」）：**只录这一单「已制合同」里的合同**。入口剩资源页（「已制合同」右键、文件夹那一行的「录进 ERP」）
   与明言AI；整理页转出来的那一份、审单详情里的合同草稿、存着的待录入单都不再直接录。判据只在 `bll/erp_entry.final_problem`
   （要录的那一份是这一单已制合同里的一份），`ErpPushFlow` 读 ERP 之前问一次、点了「录进 ERP」真录之前再问一次。
   直连 ERP 的厂（本厂资料有 ERP 地址）整理页连「录入 ERP」（存待录入单）也不摆、网页版整理页同样不存；没配地址的厂照旧存待录入单给扩展。

## 二、ERP 那边怎么录一张单（2026-11-18 实测）

ERP 是 LKD 的 ASP.NET + ExtJS 5（前端应用命名空间 `XZ`，`/App/app.js`，类按需从 `/app/model|view|controller/*.js` 加载，
静态读得到——这一节的接口与字段都是读它的前端源码 + 现成订单得来的）。北京时间 2026-11-18 14:19 用那个账号在真 ERP 上
**建过一张测试单**（当时号是 JX261118007；客户「样品」00031、内部试制、两行 6mm白玻、单价 0.01、备注「明言大脑接口测试，请勿生产」），
回读核对之后删掉（`/SellOrder/DelLine` + `/SellOrder/Delete`，回读都是 0 行）。**ERP 把删掉的单号再发给下一张新单**：JX261118007 当天 15:42
就是张浩雨自己开的一张真单（一行 8mm白玻、已生效、任务单王德石审了）——**别动它**。审核那一串后来也在真 ERP 上走过（见下面「审核」与第五节）。

| 一步 | 接口 | 要点 |
|---|---|---|
| 登录 | GET `/` 取 `login2krnd` → POST `/Index/doLogin` {LoginName, PassWord, isclient=0, login2krnd, 其余空} | 成功回主界面（200）；没成回登录页、`#l-l-msg` 写原因。不碰 `jgjsevent.GetMacAndSign` |
| 取号 | POST `/CodeFormat/MaxCode` {code: 2502, parentcode: "", FPrefix: JX} | 回 maxcode、Id（就是 DJID）、shortdate、usercode、username、Currency、ExRate、attachcode、versionno |
| 查重 | POST `/CodeFormat/ExistCode` {id, code, parentcode, menucode: 2502} | `result: false` 才往下 |
| 表头 | POST `/SellOrder/Edit`，JSON 整条记录 | 前端模型 `XZ.model.SellOrder` 的全部字段（144 个）+ 表单上有的格（约 59 个）；回 `{"success":true}` |
| 明细 | POST `/SellOrder/RapidInput` {DJNo, lines: [{FLine, ItemID, ItemName, Width, Length, Num, FromOrder}], SoType: 订单类型的**显示名**, EditSzMFee: ""} | ERP 的「快速录入」；不填「规格」那一格（`Specs` 空着） |
| 逐格 | POST `/SellOrder/QuickEditLine` {djno, column, val, fid: 明细 ID, preventDJCalc, isBillChange: 0, acad/ucad/drawingThumbnail/base64dxf 空} | 楼层编号 `Item`、单价 `Price`；回 `info` 是这一行重算后的样子。中间几格 `preventDJCalc=1`，最后一格 0 让 ERP 重算整单 |
| 回读 | GET `/SellOrder/List?DJNo=`、`/SellOrder/Line?djno=` | 表头 SumNum / SumMJ / ZJSMJ / ZTaxAmt 是 ERP 算的 |
| 删 | POST `/SellOrder/DelLine` {djno, ids}；POST `/SellOrder/Delete`（整条记录 JSON） | 自己建的、没审核的单删得掉 |
| 审核（11-18 测试单上走过、再反审回去） | 先查 `/SellOrder/JudgeSoRepeat` {DJNo: 单号 + "`SizeTGYz"} → 尺寸确认 `/SellOrder/SizeQR` {djno, placed: T} → 查 `/BaseItem/VerifyWipSort` {Wips: 单号, Xtype: SopWipPass} → 工艺确认 `/SellOrder/SopWipPass` {djno, type: pass} → 查账款 `/SellOrder/AccountsCheck` {DJNo, DJType: 2502} → `/BillOperate/SHItem` {menucode: 2502, djno} 给出能按的审核项 → `/BillOperate/BillPass` {djno, placed, …那一项原样} | 检查回 `msg` / `message` 是拦、`error` 是提醒；「按流程审批」一级一级走（F → 1 → 2 → T，内部试制一级到 T）；反审 = BillPass 用「反审」那一项，退到制单时 ERP 自己把工艺 / 尺寸确认也退回 |
| 销售合同（11-18 建过一张测试合同、挂测试单、全删掉） | 取号 `/CodeFormat/MaxCode` {code: 2500, FPrefix: S} → 表头 `/SaleSoCtrl/Edit`（`XZ.model.SaleSoCtrl` 整条 JSON）→ 明细 `/SaleSoCtrl/AddDtl` {djno, Needinv, CTNo} 加空行 → `/SaleSoCtrl/EditDtl` 整条 JSON（`EditField`）→ 审核 SHItem 菜单 2500（只有「免批」）+ BillPass；候选 `/SellOrder/SaleSoTurn?xtype=1`（只列审过的、CTName 按包含筛），明细 `xtype=2&djno=`；挂 `/SellOrder/SaleSoTurnAdd` {DJNo: S 号, Lids: 合同行, Ids: 订单明细, xtype: loadsale, SoNo: JX 号}；删 DeleteDtl + Delete | 审核要每行有「核定提成点」（Commission1）和「返利平方单价」（FLPrice）；xtype=add 是按合同行往订单**新加**空尺寸的行，我们用 loadsale 挂已录好的明细（带上 TransNo / TransID、合同价进 PFPrice、我们的单价不动） |
| 产品 / 客户 / 项目 | `/BaseItemKind/List?Placed=T`、`/BaseItem/List?kind=<顶层>&often=-1&Placed=T`；`/Customer/List`（按 CTNo 查得到，按名称查不到，不带条件回全部 1889 家）；`/Project/List?ctno=` | 新建产品见下一行；客户、项目见下两行 |
| 新建产品（11-18 建过一个中空、一个夹层中空的测试产品，回读、删掉） | 各层 GET `/BaseItem/Line?itemid=`；胶深字典 `/DataDict/DefinePro?dicttype=ddItemHJPly&p=p`（{FName: 12mm, Code: 12}）；层的字段表 `/app/model/BaseItemDtl.js`（没有 proxy 那一段）→ `/BaseItem/VerifyWipSort` {Wips: "A`工序^B`工序", Xtype: baseitem} → POST `/BaseItem/Add`（表单 kscx / pnum / itemno / itemname / fkind / pmjrate / fmemo / itemfname / line=各层 JSON / ply / tply / itemid / jgdays / CompileItemName / MaterialCode / ZKType / GPItemCode / CTStandard1 / CTStandard2）→ {success, ItemId}；启用 / 停用 `/BaseItem/Placed` {itemid, placed, ItemName, ItemNo}；删 `/BaseItem/Delete`（列表那一行 JSON，先停用） | 建出来就是启用的；层里整数格（UseNum、PieceNum…）交 1.0 ERP 整份拒掉、**产品那一行却存下**（建到一半），当场删掉；夹层中空是虚拟层 A（LvlID 1）挂 AA / A1 / AB（LvlID 2），新建时上级编号交 0、ERP 按层号自己连；同一个名字常按胶深各建一个（编号末尾 -8 / -10） |
| 新建项目（11-18 19:53 在「样品」名下建过一个、删掉） | POST `/Project/Add` JSON（`XZ.model.Project`：ProjectCode 与 ProjectName 都交名字、CTNo、CTName、Placed T、BPID 业务员编号）；删 `/Project/Delete`（那一行 JSON） | 编号（6 位流水）由 ERP 出；`LinkMan` / `LinkTel` 不在模型里、交了不认 |
| 附加计费（11-18 在测试单 JX261118008 上两条路各录过、删掉） | 明细加工费（字典 `ddFeeType`：M01 打孔、M12 开夹…）：POST `/SellOrder/DtlFeeCfg` {djno, qtype: load} → POST `/SellOrder/DtlFeeCtrlV` {djno, lines: [{CalcType, CalcName, SoDtlID, SzM01…SzM60}]}（每片几个，ERP 乘成品数得 M01），附加费表里自动出一行「打孔（明细合计）」（FeeNo M01、IsFT 1），单价 `/SellOrder/EditFJFee` {field: Price}；手填附加费（字典 `sdOtherFee`：运费、粘附框、木箱费用…）：POST `/SellOrder/AddFJFee` {djno} 加空行 → `EditFJFee` 依次改 FeeName / Num / Price；读 `/SellOrder/FJFee?djno=`、删 `/SellOrder/DelFJFee` {djno, fids: ",1,2,"} | 整行 `/SellOrder/EditLine` 交 M01 回「值不能为 null」、`QuickEditLine` 交 M01 回成功却没改上，这两条别再试；DtlFeeCfg 的 calcdtl 要先 load 才有那一行 |
| 每行的工艺流程（11-18 在测试单上加过打孔、删掉） | 尺寸确认之后 POST `/SellOrder/SOWip` {djno, source: sellorderedit} 列出每行的每一片（FID、SoID = 明细 ID、SoLine、ItemTag A / B、Wip）→ `/BaseItem/VerifyWipSort` {Wips: 新工序串, Xtype: SopWipsEdit} 核先后 → `/SellOrder/SopWipsEdit` {fids, djno, wip} | 尺寸确认之前 SOWip 回空；工艺确认（SopWipPass）之后就改不了了，所以夹在两步之间。真单上带孔的行 A、B 两片都是「切割,磨边,打孔,…」 |
| 新建客户（11-18 20:09 整条走过、删掉） | `/CodeFormat/MaxCode` {code: 2008} → `ExistCode` → POST `/Customer/Add`（`XZ.model.Customer` 全字段 + PrimaryNo / PrimaryName）→ 给它建第一个项目 → 启用 = 那一行 Placed 改 T 再 POST `/Customer/Edit`；删要先停用（Edit Placed F）、删项目、`/Customer/Delete` | ERP 把新客户存成**未启用**（交 T 也回 F）；**启用之前名下要有一个项目**（否则「编辑失败：项目名称不能为空!!」）。近两周新建的客户每家都在同一分钟建了第一个项目（名字是客户名或简称） |

**三个差点用错的**：① 明细 `ItemID` 是产品表的 **`ItemID`**，不是 `FID`（两个数都在产品表里，6mm白玻 FID 196 / ItemID 186）；
② **`Length` = 宽、`Width` = 高**（ERP 编辑表格列头 Length =「宽(弧长)」、Width =「高」；samples 里 ERP 打的生产任务单 DB-BL14
「宽 1484 高 2567」在 ERP 里正是 Length 1484 / Width 2567）；③ 加工要求 `QltyMem` 段与段之间用 `&`（真订单都这样）。
扩展 1.4.0 的 `LINE_MAP` 与服务端 `lib/order_check.js` 原先都把宽高认反了（11-02 拿 10-24「长是指高」套 ERP 的英文字段名），
2026-11-17 在 `D:\ERP拓展` 里改了（`npm test` 85 / 85），北京 11-18 21:27 部署了服务（8791 `releases/20261118212711`，只换 `lib/order_check.js`，
回滚 `20261110122200`）、21:29 发了扩展 1.4.1（只改了 `adapters/lkderp.js`；电脑版 1.8.0 起员工没开 ERP 页面时一天内自动换上）。

真订单表头的取值（锦绣前程，2026-11-18 拿 35 张真单对过）：SoType `001` 普通订单 / `002` 内部试制、SoType2 `内销`、OursNo `01`、
Needinv 1（散户 0）、MinMJ 0.5（结算面积每片不足 0.5 按 0.5）；PackType 15 种（不需包装 23 张、标准木箱 8 张…）、FHType 送货 / 自提 / 工厂装柜。
这些是厂里自己的码，写在本厂资料 `company.yaml` 的 `erp:` 段（`order_defaults` / `delivery_fh` / `pack_types` / `pack_type_other` / `by_category`），
代码与随包模板都不写；锦绣前程那份 2026-11-18 写在服务器上（《账号系统上线_管理员落地》7.13）。
**几格随 ERP 客户档案、不由配置给**（`order_push._derive` / `header_payload`）：统计分类 StatisticsType = 客户档案的 FCat（33 / 35 一样）；
业务员 BizOpName 先取单据上的「业务经理」，没写取客户档案的 BPName，都没有不录——ERP 单上的业务员是销售、不是录单的人（35 张里 0 张一样）；
送货地址 DlyAddr 取包装那一行「送至…」；包装方式照包装那一行逗号前面那一截查 `pack_types`，查不到用 `pack_type_other`；
运输方式先认合同上勾的提货方式、再认包装那一行逗号后面的说法，都认不出空着（ERP 前端模型缺省「自提」，不让它替人选）。
**合同户**（客户档案 IsHT = T，1889 家里 85 家，比对组 9 家里 4 家）：ERP 要这一单先关联它的**销售合同**（TransNo = S 号，35 张真单里 31 张有），
2026-11-18 晚接上了，见下面「销售合同」。

**销售合同**（`sales_contract.py`）：锦绣前程 35 张真单里 31 张普通订单**全挂了**销售合同（客户是不是合同户都挂），只有内部试制不挂；
一个客户有很多张（三河兴耀飞两年 70 张，有的一张挂十几张订单）。所以本厂资料 `contract_required: true` 时每一单都挂，否则只有合同户挂。
怎么挑：候选 = 这个客户 `contract_days` 天内审过的合同（客户编号逐字相等），看最新 `contract_scan` 张的明细；盖得住这一单（每行产品恰好对上一行，
同产品几行按单价认）、单价也都一样的恰好一张 → 自动挑它；否则每行都有单价 → 缺省「新建一张」（我们这份合同就是新合同，按「ERP 产品 + 单价」
收成几行，面积 / 金额取合同上印的）；人在窗里可以改挑已有的。新建要人填每行的核定提成点、返利平方单价（合同上没有这两个数，审核要它们；
合同上写了返利就预填）。挑了已有的：项目跟合同走，业务员先单据上的、再合同上的、再客户档案上的。新建的 S 号一拿到就记进待录入单
（`erp_state.contract`），断了再录接着用这一张。
新建合同时人填的返利平方单价录完记进待录入单 `erp.rebates`（`order_push.rebates_of`，产品名称 + 单价 + 返利单价），订单文件夹「返利明细」页签的返利审批表照它带返利单价（2026-12-07，`bll/rebate_form._erp_rebates`）。

**审核**（`approve.py`）：录完、回读对上、写回 JX 之后审到 `approve_until`（本厂资料给缺省，锦绣前程 "2"；窗里「审核到」能改）。
审核项按 `approve_item`（缺省「按流程审批」，写「免批」才跳过流程）；这个账号不能再往下按了就停（「审到第 1 级，下一级这个账号审不了」）。
审核前的提醒（单价是 0、明细几格没填、账款余额不足）**不替人决定**：有一条就不审、把 ERP 原话交回，页面问一句「照样审核 JX…？」，点了才审。
ERP 客户档案 IsCountAR=T（「账款区分项目」，锦绣前程 1889 家全是 T、最近审过的 36 张单全挂项目）的单不挂项目录得进、审不了（BillPass 回
「客户账款区分项目，项目不能为空!」，11-19 测试单上撞到），所以 `problems()` 里先说「这一单还没挑项目」、不录。

**生产任务单 .1 / .2**（11-19 拿最近 85 张任务单对过）：`/ProduceTask/List?sodjno=订单号` 读得到；订单审到生效那一刻 ERP 自己生成
（任务单 DJDate = 订单审核时间），**按「产品 + 工艺流程」分组、一组一张**，号是订单号接「.1」「.2」——不同产品分开，同一个产品有几行多了
打孔（或切边）也分开（JX261117011：.1 是带打孔的 2 行、.2 是不带的 7 行）；人还能在 ERP「任务单管理」（菜单 3003，`ClonePt` / 「任务单拆分」）再拆。
反审到制单时 ERP 把它们删掉。明言大脑这一单的订单号写的是订单号本身（不带 .n，`order_ops.normalize_order_no` 认任务单号时去掉 .n 对到这一单）；
审到生效之后读回的任务单号记进待录入单 `erp.tasks`（`approve.tasks_of` → `erp_entry.note_tasks`），结果那句说出来。

**工艺流程**（11-19，`processes.py`）：拿最近 300 张已工艺确认的真单逐片比「这一片的工艺流程」（`/SellOrder/SOWip`）与「产品那一层自带的」
（`/BaseItem/Line` 的 Wip）——彩釉、均质、外协镀膜**跟着产品走**（层名写着「彩釉」「均质」「镀膜」，那一层就带这一道），300 张里员工没一张逐片手加；
逐片手加的是打孔、外协中空、夹层下架、包装。工序字典 `/BaseItem/ProDict`（BaseWip，各产品类别同一份）给每一道一个先后 FLine：切割 10 < 磨边 28 < 切边 70 <
打孔 80 < 彩釉 100 < 钢化 160 < 外协钢化 161 < 均质 170 < 外协镀膜 175 < 夹层合片 201 < 夹层下架 202 < 中空 300 < 粘副框 350 < 包装 400 < 外协中空 504；
防火、来料、外协夹胶、外协钢化单片这几道先后是 0。

## 三、代码

| 文件 | 做什么 |
|---|---|
| `session.py` | `ErpSession`：登录、cookie、过期重登一次、只认本厂资料那个 https 主机、`trust_env=False`、不跟跳转；`get_json` / `post_form` / `post_json` / `get_text`；ERP 说 `success:false` 照原话抛 `ErpError(code="refused")`；`open_session()` 按本厂地址 + 本机记着的账号开；`block_network`（conftest 会话级） |
| `account.py` | DPAPI 存取员工自己的 ERP 账号：`<data_root>/erp_web/<我们的登录账号>/erp_account.dat`，记着 ERP 主机（换了主机不认） |
| `settings.py` | `order_settings()`：`erp:` 段与代码缺省（menu_code 2502、order_prefix、requirements_join `&`、order_defaults、delivery_fh、catalog_hours、timeout_s 300——每一次请求等多少秒，见「五之二」②） |
| `catalog.py` | 产品、客户整份缓存 `<data_root>/cache/erp/<主机>/`；`customer_by_no`；`projects` |
| `match.py` | 名称归一（NFKC、大小写、去空白、L0W→low）后逐字相等、恰好一个才算对上；否则候选；人挑过的记 `form_drafts(form_key="erp-map:<种类>:<sha1 前 16>")` |
| `order_push.py` | `make_plan`（逐格对上、挑销售合同、`problems()`）→ `choose_*` / `choose_contract` / `choose_contract_line` / `set_new_contract_line`（人挑）→ `execute`（要新建的合同先建好审好 → 取号、查重、表头、明细、逐格、挂合同、回读核对）→ `push_for_order`（接着上一次的号录、记账、写回 JX、审核）；`approve_only`（人点了「照样审核」） |
| `sales_contract.py` | 候选、一张合同盖不盖得住（`assign` / `evaluate`，纯函数）、新建合同那几行（`new_lines`）、建合同 / 补明细 / 审核（`create` / `fill_lines` / `approve_contract`）、挂（`link`） |
| `approve.py` | 审核前三道检查（拦的抛、提醒交回）、尺寸确认、工艺确认、按审核项一级一级审到指定那一级 |
| `bll/widgets/erp_text.py` | 窗与设置页上的字 |
| `ui/widgets/erp_push_dialog.py` | 「录进 ERP」挑选窗（客户、项目、销售合同、新建合同那几行、明细的 ERP 产品与合同行、审核到）；零业务逻辑 |
| `activity/erp_push_flow.py` | 界面上那一串（入口共用）：`ErpPushFlow.start(订单, 待录入单, final_id=已制合同的文件编号)` → 后台先核这一份已制合同录过没有（`erp_entry.load(file_id=)`）、是不是已制合同（`erp_entry.final_problem`）、文件夹上有没有认不出是哪一份录出来的号（有就 `_ask_numbered` 问「录成新单？」，2026-12-12）→ `make_plan` → 窗 → `go` 再核一遍已制合同、存这一份的待录入单、后台录、审 → 有提醒 `_ask_approve` 问「照样审核」→ `approve_go`；录过一回叫页面的 `after_erp_push` 重列 |
| `bll/erp_entry.py` `final_problem` / `final_contract_ids` | 「只录已制合同里的合同」的判据（2026-11-20）：这一单 `files.order_id` 是它、单据类型 `contract_final` 的那几份；交来的文件编号不是其中一份回 `NOT_FINAL`，一份都没有回 `NO_FINAL`（字在 `erp_text`） |
| `activity/format_activity.py` | 「转出来的文件」右键与下面那颗键：**本厂资料有 ERP 地址的厂都不摆**（2026-11-20；原先是「录进 ERP…」直连录，`_erp_push_for` 删了）；没有地址的厂是老的「录入 ERP…」（存待录入单给扩展），`_erp_entry_for` 在有地址时也拒存（`NOT_FINAL_ENTRY`）。网页版 `format/products/{id}/erp` 同一口径 |
| `activity/orders_activity.py` + `bll/erp_api/from_contract.py` | 资源页文件夹「已制合同」右键「录进 ERP…」（一次一份）与文件夹那一行的「录进 ERP」（`push_folder_to_erp`：只列已制合同，一份直接录、几份问、没有说 `NO_FINAL`）：后台取回员工开好的那份合同、`draft_from_file` 读成待录入单（读法借 `contract_diff.read_contract`，编号下面一行的半径不进编号；**扫描件 2026-11-21 起照读**：PDF 读不出字 / 逐片明细时，借「照原样排版」那条路 `pdf_excel` 把扫描页认字排成 Excel 再按同一份读法读一遍，上限 20 页；视觉模型没配 / 没认成照实说、不录；**2026-11-21 复核**：页数超过 20、哪一页扫描件没认出字整份不录，视觉模型能不能用交给 `pdf_excel` 只在有扫描页时判，扫描件读出来的那一份带 `scanned: True`）、连同文件编号交给 `erp_flow()`，录进这个文件夹那一单。审单详情「合同草稿」那一行的「录进 ERP」2026-11-20 拿掉了（那一行 2026-11-21 整个并进了合同预览）。**2026-12-12 起什么格式、什么模板都读**（Word、压缩包、图片、别家模板，`read_final`，见五之十五） |
| `bll/erp_api/scan_review.py` + `ui/widgets/erp_scan_review_dialog.py` + `ErpPushFlow.start / review_go` | 扫描件读出来的待录入单先弹「核对明细」（2026-11-21 用户拍板「窗里能改、逐行勾核对」，同 2026-08-27 那条）：抬头（需方、项目、订货 / 交货日期）、逐片编号 / 产品名称 / 宽 / 高 / 数量 / 单价、附加计费都能改，面积对不上宽 × 高 × 数量（实际、或不足最低计费面积按它计）、金额对不上面积 × 单价的那一格铺淡红底（只标、不拦）；能「加一行」「删掉选中的行」；抬头与每一行勾「核对过」、数认得出才「确定」，交回改好的那一份（改了尺寸 / 数量 / 单价的行面积金额空着，ERP 自己算），**才**去读 ERP、弹「录进 ERP」那一窗。放在读 ERP 之前：那一窗里的销售合同、附加费、产品都是照这几样算的。`_precheck`（没 ERP 地址、没存账号）在弹之前先判。离屏时窗留在 `last_review`、用例调 `review_go` |
| `bll/ai/tools.py` `erp_push` + `activity/ui_actions.py` + `OrdersActivity.erp_push_order` | 明言AI：说「把这一单录进 ERP」，工具（界面动作、不弹确认卡——那一窗就是确认）进那一单的文件夹、弹同一扇「录进 ERP」窗；只录已制合同：给了 file_id 要是其中一份，不给用唯一的那一份，几份分不开、录过了、已制合同里没有照实回给模型（存着的待录入单不再用）；网页版回「要在电脑版上录」 |
| `masterdata.py` | 第 4 期：在 ERP 里新建项目（`create_project`，先按名字查、有就用）与客户（`NewCustomer` 那几格、`customer_options` 从 ERP 字典取统计分类 / 地区 / 省份 / 业务员、`guess_place` / `region_of` 照 ERP 自己的客户档案猜省市与地区、`set_up_customer` 建客户 → 第一个项目 → 启用；同名的已经有了就用它、不替别人的档案建项目或启用）。`order_push` 里 `choose_new_project` / `choose_new_customer`，执行时 `_ensure_customer` → `_ensure_project` → `_ensure_contract` → 订单；客户编号一拿到就记进 `erp_state.customer_new`，断了再录接着用这一家 |
| `new_product.py` | 新建产品：只拿 ERP 现成的层拼（`plan_product`：样板 = 各层种类一样、同名层最多、按 ERP 规矩拼的现成产品，别的层从「同一位置是这一层」的现成产品里拿；名字编号照 ERP 产品定义窗的拼法；`create_product`：同名的有就用、停用着的不另建、整数格照模型类型交、建到一半的删掉、回读各层核对）。`order_push` 在 `make_plan` 里给没对上（ERP 里也没有同名）的产品各拼一个草稿，窗里产品下拉「新建产品「名」」→ `choose_new_product`（先用占位 `new:名字`），执行时 `_ensure_products` 在建合同之前建好、换上 ERP 给的编号 |
| `fees.py` | 第 5 期：合同附加计费 → ERP。名字里含本厂资料 `line_fees` 的键（打孔、开夹）、编号里写着记号（「3孔2夹」）→ 明细加工费，每行个数只从编号原文读、乘片数加起来要等于合同上的数量，对不上不替人分；别的 → 手填附加费，名字去掉「费 / 费用」互相包含恰好一个就预选（`fee_names` 先认）。窗里每行一个下拉（含「不录进 ERP」），没挑的不录；执行时先清掉这一单已有的附加费再录（断了再录不重复），回读核对名称数量单价 |
| `approve.add_processes` | 审核时尺寸确认之后、工艺确认之前，给要加工序的那几片加上（`order_push.merge_routes` 把 `fees.routes` 与 `processes.routes` 并成 `{明细 ID: [[工序, 排在哪道后面, 第几片]…]}`，记进 `erp_state.routes`，「照样审核」那条路也带着；老记账只有前两格 = 每一片）；第几片按这一行 ERP 产品各层里玻璃那几层的先后认（`processes.glass_tags`），「排在哪道后面」空着按工序字典的先后插（`processes.wip_order` / `insert_wip`）；排不进去、认不出第几片、ERP 说先后不对，都停在工艺确认之前、说原因（订单照样在 ERP 里，不审） |
| `processes.py` | 11-19：合同加工要求 → 每一种玻璃要做的工序（`plan_needs`，本厂资料 `erp.processes` 每一道配 wip / words / panes / name + at / after）。panes：faces 按写的第几面（第 n 面第 ⌈n/2⌉ 片）、tempered 钢化的那几片（写了厚度只算那个厚度，这一种没那个厚度就不算它）、coated 镀膜那几片、all；几种玻璃的单子按那一句里的叫法（`req_assemble.labels_for`、`structure_label`）只算那一种；「不做彩釉」「彩釉：无」不算；定不了的由人在窗里挑（`choose` / `order_push.choose_process`）。`apply_variants`：照 ERP 写法把工序字样插进那几片层名（`variant_name`），ERP 里逐字有就换成它（how = process，人挑过的、记住的、要新建的不换；工序改了、不录了换回原来对上的那个）。`routes` 算进 `erp_state.routes` |
| `approve.tasks_of` | 审到生效之后读回 ERP 生成的生产任务单（`/ProduceTask/List?sodjno=`），按 .n 排好；`erp_entry.note_tasks` 记进待录入单 `erp.tasks` |
| `activity/settings_activity.py` | 「账号」那一组下面「ERP 账号 / ERP 密码 / 保存 ERP 账号 / 删掉 ERP 账号」（先在后台登一次，账号口令不对不存；ERP 连不上照样存、说一句），信息行里多一行「ERP 账号」 |

`bll/erp_entry.py` 多了 `load` / `set_erp_state`（JX 号一拿到就记进 `erp_state`，状态记成 filled——插件把认不出的状态当 pending 摆，所以不新造状态）/
`mark_done`（`order_ops.fill_order_no` 写回订单号，同插件那条口径）。本厂资料下发校验 `company_provision._erp_problem`。

## 四、别退回去的

1. 只走浏览器那套登录表单（isclient=0），不模仿 LKD 客户端签名；口令只在本人电脑上（DPAPI），不进日志、异常、结果。
2. 一个数不编：产品 / 客户 / 项目对不上、宽高数量交货日期缺了，`problems()` 有一条就不录；面积金额以 ERP 算的为准，和合同合计不一样两个数都说。
3. 一张合同只建一张 ERP 单：JX 号在建表头之前就记账（连同取号时 ERP 给的单据 ID `djid` 与客户 `ctno`）；再录时 ERP 里有这个号、**单据 ID 也对得上**才接着录
   （先删它已有的明细再整份重录），号在、ID 对不上 = 我们那张不在了、号被 ERP 重新发给了别的单，一个字不碰它、另取号（`result.reissued`，结果说一句；11-19 两次测试单都是 JX261119008，单据 ID 14688 / 14689）；
   新建合同的 S 号要客户也对得上、新建客户的编号要名字也对得上才接着用；审核过的单不动。
   **2026-12-12 起「一张」按一份已制合同算**（一个文件夹几份已制合同各录一次，见五之十六）：这一份录过了不再录；文件夹上有认不出是哪一份录出来的号先问人。
7. 工序只加不删：产品自带的哪一道都不动；定不了做在哪几片就问人，不替人挑；先挑 ERP 现成的带这道工序的产品（员工就是这么开的），没有才逐片加。
4. 回读对上（行数、每行楼层编号 / 宽 / 高 / 数量 / 单价 / 产品）才写回 JX。
5. 表头字段表每次现读 ERP 前端模型脚本（ERP 升级加了字段也跟得上），读不出就不录。
6. 测试、自检零联网；用例只用假 ERP。

## 五、还没做的（分期）

- 三处入口 11-18 都接上了（整理页、「已制合同」与审单详情「合同草稿」那一行、明言AI 的 `erp_push`）；**2026-11-20 收成只录已制合同**
  （见第一节第 4 条），整理页与合同草稿那两处拿掉了。第 4 期新建项目、客户 11-18 做了（窗里项目下拉「新建项目「名」」、
  客户下拉「新建客户「名」」露出一块让人填统计分类、省市、地区、业务员、合同户、联系人电话；本厂资料要配 `customer_defaults`，
  锦绣前程那份 11-18 20:24 写在服务器上）；新建产品 11-18 晚做了（`new_product.py`，中空、夹层中空、夹层都能照现成的层拼；
  带括号的手写写法、合同上没写胶片厚度的「PVB（透明）」这类拼不出，说清是哪一层、摆候选）；附加计费 11-18 做了（`fees.py`，锦绣前程那份
  本厂资料 20:53 补了 `line_fees` / `fee_names`）；扩展收口 11-18 22:38 做了：插件侧栏自动「录进 ERP」由服务端开关
  `ERP_ASSISTANT_AUTO_ENTER` 管、缺省关，电脑版直连录到一半的单在侧栏只摆 ERP 单号（不另录、不写回）；「填表头」与「录完了，写回订单号」照旧。
- 工艺路线：录了打孔、开夹的行，审核时每片工序加「打孔」（11-18 做了，锦绣前程 `line_fees` 两项都写了 wip / after——ERP 工序字典里
  深加工只有「打孔」，真单 JX261116011 挖缺那一行就是磨边后面加打孔）；合同加工要求里的彩釉、均质、外协镀膜 11-19 做了（`processes.py`，
  锦绣前程服务器那份本厂资料 10:07 加了三道，备份 `company.yaml.20261119-before-processes.bak`；1.16.x 不认这一段）。没配的工序（喷砂、防火、外协中空…）照产品缺省。
- 产品对不上：名字比较去掉了分组括号（ERP 夹层中空的名字常写成「…钢化)+16A…」）；ERP 里同一个名字有几个（按胶深各建一个）时，
  合同上写了胶深就挑编号末尾是那个胶深的，没写摆候选让人挑（这种不再摆「新建产品」）。
- 整条链在真 ERP 上用测试客户走过（11-18 晚，不审核）：「样品」/ 内部试制、一行要新建的夹层中空产品 → `make_plan` →
  `choose_new_product` → `execute`（先建产品、再建订单 JX261118008、录明细、回读核对，明细的产品就是刚建的那一个）→ 删订单、删产品，回读 0 条。
- 拿 6 份员工开的真合同在真 ERP 上只读试过 `make_plan`（11-18 晚）：客户 6 / 6 对上；4 份产品全对上，组9 那 14 行夹层中空现在能「新建产品」，
  组10 一行是 ERP 里同名两个要人挑，组11 一行合同没写胶片厚度拼不出。
- 11-19 真 ERP 整条链（测试客户「样品」/ 项目「王勇样品」/ 内部试制，明言大脑那一头用沙箱库，审核走到生效）：录成 JX261119008 → 订单号写回那一单 →
  8mm 那行挑到 ERP 现成的「8mm超白彩釉钢化」、6mm 那行工艺流程插上彩釉（钢化前）与均质（钢化后）→ 账款余额不足的提醒照样审 → 生效 →
  ERP 拆成 JX261119008.1（8mm超白彩釉钢化）、.2（6mm超白钢化），任务单号记进那一单 → 反审、退回工艺确认与尺寸确认、删明细、删单，订单与任务单回读 0 条。
  第一次没挂项目，审核被 ERP 拦下（「客户账款区分项目，项目不能为空」）——由此加了⑫那道检查。6 份员工真合同只读试过工序：只有组10 认出均质
  （只算那一种三玻两腔、产品名本来就带均质），没有误认；组9、武清那两份没写项目，现在录之前就说。
- 一次真客户的单还没录过：要员工在场，挑一张真合同录、营运在 ERP 里核。
- 网页版：服务端要按人存 ERP 口令，另拍板。
- 登录页提醒「ERP 租的阿里云服务器服务费已逾期，超期 10 天回收」——2026-11-18 告诉了用户。

## 五之二、2026-11-23：只录加工承揽合同、等 ERP 像它自己的网页那么久、加工要求在窗里补

用户一次说的三条：「1. 录入的是加工承揽合同。 2. 现在录入的时候会出现“没有录进erp：erp没有回音（超时）”。 3. 一般来讲合同上的信息是不全的，
所以很多营运人员会在erp的编辑加工要求界面补全信息。可以给营运人员在明言大脑上直接给出这个选项，填写完之后连着编辑的加工要求一起录入。」
没有 ERP 账号在开发机上，三条都只在假 ERP 上验过；ERP 前端的事实是只读取它的静态脚本看来的（不登录）。

**① 只录加工承揽合同**——**2026-11-24 已取代**，见下面「五之三」：格式不判了，只看内容全不全。以下是 11-23 的原话，留作来历。（`from_contract.looks_like_contract` / `not_contract_said`，两个都删了）。读法借的 `contract_diff.read_contract` 凡是带逐片表的 Excel
都读得出，原先放进「已制合同」的订单、对账单、订货明细、外协单、客户料单都会被当成合同录——外协单录进去就是把外协厂家当客户、外协价当卖价。
现在读出逐片之后认一眼抬头：哪一张工作表前 15 行写着「承揽合同」，或「供方」「需方」都在才算（只看单据自己的字、不看文件名，同
`pdf_contract.is_contract_pdf`）；不是的回「「X」不是加工承揽合同，没有录进 ERP。」。PDF 自己的字过了 `is_contract_pdf` 的不认第二遍；
扫描件、别的单据的 PDF 排成 Excel 之后认（「是扫描件，没认出加工承揽合同的抬头」）。格子读不出（判不了）不拦。手上读得出逐片的 16 份
员工合同全认得出，订单版式（含比对组组11 那份叫「正确格式合同」的《订单》）、对账单、19 份外协单、委外单、料单一份都不认。
**《订单》版式从此不录**——照用户那句话的字面；要放开只改 `looks_like_contract` 一处。

**② 超时**（`session.py` 文件头「等多久」）。病根：我们每次请求只等 30 秒，ERP 自己的网页等 300 秒（它的 `/App/app.js` 把 `Ext.Ajax` 缺省超时
改成 300000 毫秒，几样重活 30 分钟）——明细多的单子「快速录入」、重算整单、审核，ERP 算着就过了 30 秒。
- 连上之后每一次读写等 `READ_TIMEOUT_S` 300 秒，本厂资料 `erp.timeout_s`（30～1800，出了范围用缺省；下发校验认这一格，老版本不认照收）；
  连不上照旧 15 秒就说「连不上 ERP。」（`ConnectTimeout` 不再说成超时）。
- 超时那一句说哪一步、等了多久：「录明细时 ERP 没有回音（等了 300 秒）。」（`STEPS` 按路径最长前缀认）；路径与用时记一行到 stderr
  （装出来的程序进运行记录），超过 20 秒才回来的请求也记——**只记路径，不记参数**。
- 窗里界面线程上等 ERP 的那几下（换客户、新建客户、胶深换了重拼新建产品）`with session.waiting(UI_WAIT_S)` 最多等 60 秒。
- **写请求超时不重发**（ERP 那边可能还在做）；录到一半的号照旧记账、再录接着同一张。没录成那一句后面接事实「ERP 里的 JX… 没录完。」
  （`erp_text.push_failed`，只在表头已经建好之后的几步才说；只取了号、表头建没建上说不准的不说）。

**③ 加工要求在窗里补**。ERP 的「编辑加工要求」= 表头 `QltyMem` 那一格的多行框（`Framework.util.MoreText`：`&` 当换行，另有「取用模板」——
1889 家客户里只有 2 家档案上有模板，没做）。
- 窗右上「加工要求」多行框（一行一条；粘进来带 `&` 的一行照 `requirements_join` 拆开）+「还原」（回合同上那几行，一样时灰着）。
  人停手 350 毫秒 → `order_push.set_requirements`；点「录进 ERP」/ 取 `plan()` 之前先把没交的那一下交掉；重摆别的格时**框里的字不动**。
- `set_requirements`：`plan.draft["requirements"]` 换成人改的，合同上原来的几行留在 `requirements_source`；重推包装方式 / 运输方式 / 送货地址
  （`_derive`——合同上没写包装那一行、人补一句「裸片，自提。」，那两格就认出来了）、工序（那一句没动、人挑过做在哪几片的照留）、
  带工序字样的现成产品、销售合同那几行；胶深那个数换了：同名按胶深各建一个的产品重挑（人挑过的、记住的不动），照旧胶深拼的
  「新建产品」草稿作废重拼（人点过「新建」的那几行回到没对上，要再点一次）。
- 存的待录入单是窗里那一份（`go` 存 `plan.draft`）；没录完再开窗，合同上的几行还是那几行就带上上次改好的（`carry_requirements`），合同换过不带。
- **接着录同一张时表头不重交**：改一张已有订单的表头（ERP 前端也是 `/SellOrder/Edit` 整条记录）没在真 ERP 上验过，不拿没验过的写法去改
  人家已有的单。ERP 里那张的加工要求和这次要录的不一样时，结果里说「JX… 的表头是上一次建的，这次改的加工要求没有写进 ERP。」
  （`execute` 的 `header_kept`）。要补上这一条得有员工在场用测试单验一次。
- 合同上的固定话术（「成品质量符合国标。」「此单价含税…」「发货前付清余款」）照旧跟着进 ERP 加工要求——要不要缺省去掉等用户定。

测试：`test_erp_api.py` 末两节、`test_erp_processes.py` / `test_erp_new_product.py` 末条、`test_erp_push_ui_offscreen.py` 末节。


## 五之三、2026-11-24：已制合同只看内容全不全

用户：「已制合同里总是会出现判定放入的文件不算加工承揽合同的情况，其实根本不需要判定文件的格式，内容全就行了。」拍板：
「内容全」= 需方 + 逐片明细 + 每一行都有产品名称、宽、高、数量、单价；外协单照录（放进去就是要录）。

- `from_contract.looks_like_contract` / `not_contract_said` 与 `_scan_as_doc(judge=)` 删了。借来的读法
  （`contract_diff.read_contract`）读得出的哪一种单据都照读：加工承揽合同、《订单》、对账单、外协单、料单；
  文字版 PDF 没过 `is_contract_pdf` 的照旧排成 Excel 再读，读出来不再认抬头。
  **2026-12-07 起 Excel 里每一张写着逐片尺寸的工作表都读**（原先只留行数最多的那一张；只重复前面几张的那一张不再算、附加计费哪一张上都收），见 [15-解析器与单据版式.md](15-解析器与单据版式.md)「客户料单 XLS」末段。
- 录不录只看 `from_contract.content_problems(doc)`（一条一句、不带句号）：没读出需方 / 没读出逐片明细 /
  「第 3、5 行没写单价」（行号从 1 数，超过 10 行写「等 N 行」；产品名称、宽、高、数量、单价逐列查）。
  有一条就不录，那一句是 `content_said`：「「X」缺：没读出需方；第 3 行没写单价，没有录进 ERP。」编号空着不算缺。
- 外协单写的是「外协厂家」，读不出需方，照内容这一条拦下——是内容不全，不是格式。
- 扫描件「认不全就不录」（页数超过 20、哪一页没认成字）与录之前逐行勾核对那一窗照旧。
- 测试 `tests/test_erp_push_ui_offscreen.py`「2026-11-24」那一节。

## 五之四、2026-11-24：新建客户、新建产品随时能挑；客户与产品都能搜

用户：「需要能在erp里新建客户而不是只能对应已有客户，产品也要能新建。」拍板：能搜 ERP 全部客户；ERP 里哪个产品都没有的那一层拦下、
说清是哪一层（不替 ERP 建半成品）。查下来的病根：「新建客户」只在需方不空、候选里没有同名时才摆，没对上时下拉是空白的，候选最多 8 家；
对上了的产品那一格是死字、换不了；新建产品只从结构一模一样的现成产品里拿同名层，换个厚度、换个膜就建不出来。

- **客户**（`ui/widgets/erp_push_dialog.py`）：那一格能打字搜（`_searchable`：`QCompleter` 按包含、不分大小写，`plan.all_customers` =
  `make_plan` 取回的整份客户清单，停用的不摆）；「新建客户」**永远是最后一项**（`erp_text.new_customer("")` = 「新建客户」：需方空着、
  或 ERP 里已有同名的，名称在那一块里填；同名的建的时候照旧由 `masterdata` 认出来用那一家）。没对上时那一格空着、占位「搜索」；
  打了几个字没挑就走开，摆回挑着的那一项（`_sync_customer_text`）。
- **产品**：每一行都是下拉（`_product_box`）：对上的那一个、候选、「新建产品」（`order_push.may_create_product`：合同上写了产品名、ERP 里没有
  启用着的同名产品），也能打字搜 ERP 全部产品（几行共用一份补全字）。草稿点了才算（`order_push.plan_new_product`；开窗时照旧只给没对上的行算、
  上限 `MAX_NEW_PRODUCTS`），算不成在窗底下说「「X」没法新建：第 N 层…」（`erp_text.product_not_made`）、下拉退回原来那一个。
- **找层放宽到同一种位置**（`new_product.layer_position` / `_wide_donor`）：位置 = (种类, 产品里有没有中空, 这片玻璃是不是挨着胶片)；
  结构一样的产品里找不到这一层，就到任何含这一层、同一种位置上的现成产品里找（最近建的先看，最多读 `DONORS_WIDE` 8 个；样板自己别的位置上
  有也算，它的层不再读一遍）。ERP 的工序跟着位置走，所以拿来的那一层工序是对的；单片、只夹胶的产品里的那一层不拿去做中空。
  样板照旧要结构一模一样；`VerifyWipSort` 与建完回读核对一道不少。哪儿都没有：「第 N 层「…」ERP 里没有现成的这一层（哪个产品里都没有在同一种位置上的）」。
- **没在真 ERP 上验过**（开发机没有 ERP 账号）：放宽找层那一段、搜客户 / 产品只在假 ERP 上跑过，第一次真录要员工在场。
- 测试 `tests/test_erp_new_product.py`「2026-11-24」那一节、`tests/test_erp_new_customer.py` 末两条。

## 五之五、2026-12-02：逐层挑新建产品、审单详情接进来、录单窗照 ERP 排、加工要求按工序写全

用户：「录入erp的时候没法新建产品名称，依旧只能对应erp现有的产品」「已经在审单详情里写过的业务员姓名根本没有自动写上」
「系统性查找审单详情和几个导出功能和格式转化功能的交互问题，我怀疑它和录入erp的功能根本就没有接通」「在录入erp的界面里，需要直接跳出
erp手动录入时用的模板」「加工要求需要按顺序包含所有的工艺步骤，包括打孔、夹层合片、夹层下架等等在合同上不会写的步骤……自动把没写到的
补充进加工要求，方便人工修改」。拍板四条（问过，别再问）：合同上某一层 ERP 里找不到时**逐层从 ERP 半成品里挑**；录单窗**照 ERP「新建加工销售订单」
窗口排**、表头能改；加工要求**每道工序一行，合同上说这道工序的那句接在后面**，没写的只写工序名，膜系这类排最前、固定话术排最后，只有部分玻璃做的
那一道后面写是哪一种。

- **新建产品逐层挑**（`new_product.layer_options` / `plan_product(picks=)`、`order_push.layer_choices` / `plan_new_product(picks=)` /
  `choose_new_product(picks=)` / `same_name_item`、新窗 `ui/widgets/erp_new_product_dialog.py`）：病根是 `plan_product` 只认 ERP 里逐字有的层名，
  拼出来的名字和合同不逐字一样也整份拒收——合同写法（暖边(结)、L0W-E、(透明)）和 ERP 半成品名常差几个字。现在找不到的那一层记进
  `draft.missing`、窗里一层一行「层 | 合同上 | ERP 里的这一层（下拉，能打字搜）」，能挑的 = 产品清单里同一种位置上 ERP 用过的层名
  （零请求，同厚度在前、按相近度排）；**「拼出来的名字和合同对不上」那道拒收拿掉了**：名字一律照 ERP 规矩用挑的各层拼，ERP 里已有启用着的同名
  产品就直接用它、不另建。每一层都挑了、拼得成才能点「新建这个产品」。程序找全了、名字又和合同一样时点下拉里的「新建产品」不弹窗。
- **审单详情接进来**（新 `bll/inbox/order_values.py`：这一单某一格最可信的值，人填 / 确认的压过有着落的，零模型；
  `from_contract.enrich`：在 `erp_push_flow._read_erp` 的后台活里、`make_plan` 之前调）：**只补合同上没写的格**——业务员、交货日期、
  送货地址、包装、提货方式 ← 审单详情；联系人、电话 ← 审单详情「联系人电话」（拆出号码，`from_contract.phone_parts`）；ERP 客户编号 ← 本机客户资料。
  补了哪几格记 `draft["from_inbox"]`。业务员的先后：窗里人改的 → 单据 / 审单详情 → ERP 销售合同 → ERP 客户档案 → 新建客户；
  `make_plan` 读 ERP 业务员名单（`masterdata.salesmen`），名单读得出而业务员不在里面时拦下（「业务员「X」在 ERP 业务员里没有」）。
- **录单窗照 ERP 排**（`ui/widgets/erp_push_dialog.py` 表头网格、`erp_text` 那几个 `FIELD_*` 与 `LINE_COLUMNS`）：表头先后照 ERP 前端
  `/app/view/sellorder/Edit.js`（2026-12-02 只读取得、没登录）：订单单号、订单日期、订单类型、客户、所属项目、业务员、联系人、联系电话、包装方式、
  运输方式、交货日期、送货地址、是否开票、统计分类，下面销售合同、审核到、加工要求；业务员是 ERP 业务员名单的下拉（能搜），包装 / 运输方式是
  ERP 字典 `sdPackType` / `sdTranType` 的下拉（读不出退回本厂资料的值），联系人、电话、送货地址能改，订单 / 交货日期点月历。改了走
  `order_push.set_header`（`HEADER_KEYS`），记 `plan.manual` 与 `draft["header_manual"]`、`_derive` 不再盖掉，没录完再开窗带上
  （`carry_requirements`）。明细列照 ERP：订序 | 合同上的产品 | 产品名称 | 单价 | 楼层编号 | 宽(弧长) | 高 | 数量 | 销售合同行。
  `header_payload` 写 LinkMan / Linktel（ERP 前端模型里有这两格才写）。
- **加工要求按工序排**（新 `bll/erp_api/steps.py`，判据与先后都在它文件头）：每一行 ERP 产品各层的工艺流程（`/BaseItem/Line` 的 Wip；要新建的用草稿的层）
  并起来，再并上审核时逐片要加的（打孔、彩釉、均质、外协镀膜），先后按 ERP 工序字典的 FLine；合同那几行按「前缀：」/ `remark_slots` 的
  `process_aliases`、`flow_to_remark` / 关键字（`keyword_steps`，代码层同缺省）归到一道，前缀换成 ERP 工序名（「夹层：」→「夹层合片：」）。
  `make_plan` 末尾 `refresh_steps(first=True)` 排好放进框；产品换了（挑产品、新建、几行改变体）人没改过框就整份重排，改过就只把新冒出来的
  工序名插进去（`insert_missing`，`plan.req_manual`）。「还原」= 程序排的那一份（`requirements_default`）；合同原来那几行留在 `requirements_source`。
- **别退回去的**：① 只写工序名的那几行不拿去认工序与包装（`content_lines` / `content_requirements`：`processes.plan_needs`、`pack_parts`、
  胶深对产品都只看合同的那几行），不然补的「彩釉」一行会让程序以为要加彩釉；② 审单详情只补空格，已制合同上写了的一格不动；③ 拼出来的名字
  ERP 里已有就用那一个，不建同名的第二个；④ 工序一道都不编：ERP 工序字典与产品工艺流程读不出时只按合同那几行排、不补。
- **没在真 ERP 上验过**（开发机没有 ERP 账号）：逐层挑、业务员名单、两份字典、LinkMan / Linktel、加工要求按工序排，第一次真录要员工在场，
  用测试客户「样品」走一遍再删。测试 `tests/test_erp_push_1202.py`；弹窗关多一扇「整理页 录进 ERP（新建产品）」。

## 五之六、2026-12-04：挑了销售合同、明细全报「不在销售合同里」

张浩雨第一次真录撞到：「没有录：第 1 行的产品「12mm超白双银LOW-E钢化+15Ar黑铝(结)+12mm超白钢化」不在销售合同 S2611190002 里；第 2 行……；第 3 行……」。
用户：「这个问题应该是一系列问题中的一角，你整体排查一下。」

- **病根**：订单明细挂合同行只按 ERP 产品编号认（`sales_contract.assign`），而 ERP 里同一个名字常有几个产品（按胶深各建一个、停用了又建一个），
  合同里用的是其中一个，我们这边对上的是另一个——同名几个时人挑的、记住的（`match.remember`）、换成带工序的（`processes.apply_variants`）、
  要新建的（`new_product_item`）都会这样，一行都挂不上；窗里只有「同一种产品几行」才给挑合同行，产品不在合同里的那几行没有任何办法改。
- **现在**：`sales_contract.evaluate(names=, keep=)` 先按编号、没对上（或还没对上 ERP 产品）的再按名字——`name_keys`（合同上写的产品名称、
  现在对上的 ERP 产品名、换成带工序的之前那一个，`match.product_key` 归一）对合同里每一行的名字（先认产品清单里这个编号的名字，合同行回填的名字
  可能带工艺），**合同里恰好一种产品对得上**才算（`by_name`，两种以上不猜、照旧算不在），记进 `Choice.aligned`、算挂得上。挑了这张合同
  （`choose_contract`、自动挑的那一张、接着用上一次新建的那一张 `_ensure_contract`）就把那几行换成合同里那个产品（`order_push.take_aligned`，
  how = `contract`；产品清单里没有——停用了——照合同行带的编号名字）：ERP 里「转合同」时明细的产品本来就跟着合同走。**人在窗里刚挑的产品不替人换**
  （`refresh_contract` 带 `keep`），挑合同是后一步时照换。跟着合同换上的几行，之后定工序重挑带工序的产品（`apply_variants`）、胶深变了重对产品都不再动它。
- **窗里能改**：还不在合同里的那几行，「销售合同行」那一格是下拉（「未对上」+ 合同里每一行），挑一行 = 这一行连同同一个产品名称的几行换成合同那一行的产品
  （`choose_contract_line`），工序、加工要求跟着重算。表格重摆时先拿掉上一次的下拉（原先挑过之后旧下拉一直盖在那一格上）。
- **话说一句**：同一个产品的几行并成一句（`order_push.group_rows` / `row_text`：「第 1～3 行」「第 1、3 行」），不在合同里那一句后面带这张合同里是哪几种产品
  （`sales_contract.product_names`，最多三种）；「在 ERP 里没对上」「没写宽、高」同样按产品 / 缺的那几样并。
- **同一类的另外几处**（同日派一个只读的助手整条审一遍、逐条对着代码核过再改；测试 `tests/test_erp_push_review_1204.py`，每一条在改之前的代码上都是红的）：
  ① **合同明细的产品编号是字**：产品清单里 ItemID 是数（`catalog.products` 只收 int），合同明细那两个接口（`/SellOrder/SaleSoTurn?xtype=2`、
  `/SaleSoCtrl/Line`）交回的是什么没验过——是字的话按编号一行都对不上，正好也是「三行全不在合同里」。读合同明细时统一成数
  （`sales_contract.item_id` / `_line`），比编号一律按字比（`assign`、`verify`）。
  ② **回读核对按 1e-6 比**：ERP 存数只留两位小数时（宽 1654.333、副框 330.936 米），每一次重录都报「对不上」、怎么都录不完。宽、高、数量、单价、
  附加费数量差 0.005 以内算一样（`order_push.VERIFY_TOL`）。
  ③ **订单表头只交了业务员的名字**：ERP 字段表里有 `BizOpId` 就照业务员名单交编号（销售合同、项目本来就交编号）。
  ④ **审核没成之后哪儿都审不了**：原先录完就记 done、审核出错只说一句，再点「录进 ERP」只说「已经录进 ERP 了」，逐片要加的工序（打孔、彩釉，
  `routes`）也就丢了。现在录完的那一份记着 `erp.routes` / `erp.approve_until`，审核走到哪儿记 `erp.approved` / `erp.placed`
  （`erp_entry.note_approval`）；没审完的再点「录进 ERP」问「ERP 里的 JX… 还没审完，接着审核？」（`erp_push_flow._ask_resume_approve`、
  `erp_entry.approval_pending`），点了照记下的接着审，ERP 有提醒照旧再问「照样审核」。老的（12-04 之前录完的，没记过审没审完）不问。
  ⑤ **上一次新建、审过的销售合同对不上了**（两次之间产品或单价改过）：原先每一次重录都停在「新建的销售合同 S… 和这一单的明细对不上」。
  审过的合同不替人改：它不动、另建一张（`state["contract_left"]`），结果里说「上一次新建的销售合同 S… 和这一单对不上了，没有动它」。
  ⑥ **接着录上一次那一张、表头换了**：表头不重交（改已有订单的表头没在真 ERP 上验过），客户或项目两次之间换了就停下
  （`resumed_header_changes`：「ERP 里没录完的 JX… 是按客户「A」建的，这一次是「B」，没有录。」——照旧录就是把明细录进别人的单），
  业务员、交货日期、包装、运输、送货地址、加工要求不一样的照原来那样写进 `header_kept`、结果里说。
  ⑦ **点了「新建客户」、ERP 里其实已经有这一家**（`set_up_customer` 交回 created=False）：原先照它录、没项目、没对它的合同户 / 账款按项目分，
  审核才拦。现在一个字都还没写就停（`_ensure_customer`），补进本机清单（`catalog.remember_customer`），下次开窗就对上它。
  ⑧ **本机清单缓存 24 小时、窗里没法重取**：这一单有对不上的客户 / 产品、清单又取回来超过 `catalog_recheck_minutes`（本厂资料，缺省 10 分钟，0 = 不重取）
  时，开窗那一下重取一次（`_stale_and_unmatched`、`catalog.cache_age`）——ERP 里今天才建的原先看不见，只好「新建」出重复的。
  ⑨ **只列最新的 10 张合同**：一年内审过的都摆出来，最新 `contract_scan` 张先读明细（自动挑也只在这几张里挑），更早的 `Choice.loaded=False`、
  下拉里不写几种产品，挑了才读（`order_push.load_contract`，窗里 `_on_contract`）。排新旧按日子认（`_newest_first`，ERP 交「2026/9/5」也排得对）。
  ⑩ **只写了一笔总价的附加计费只能不录**：录成手填附加费时没数量没单价、有总价的交数量 1、单价 = 总价；有数量和总价的单价 = 总价 ÷ 数量
  （乘回去正好才算，`fees.qty_price`）。
  ⑪ **停用的客户档案自动对上**：客户清单是整份取回的、停用的也在。缓存多记 `Placed`，名字对上的停用档案不自动对上、摆进候选（`match.match_customer`）。
- **胶深也能新建**（同日用户：「胶深也需要能新建啊，所有在erp里可以新建的都需要能新建」）：中空产品（名字里有中空层，`match.GAS`，`new_product`
  认层也用它）而合同上写了胶深时，产品认的是**名字 + 胶深**（`match.same_product` / `glue_of` / `glue_applies`）：编号末尾正是这个胶深的恰好一个才对上
  （how = glue）；同名的胶深都不对——摆进候选、`may_create_product` 照样给「新建产品」（草稿本来就照合同胶深拼、编号接「-胶深」），
  `same_name_item` / `new_product.find_named` / `_rows_named` 也按胶深认同名（原先同名只有一个时不看胶深照用、要新建时又说「同名的已经有了」）；
  建到一半删的时候同名别的胶深的一个都不碰（`_undo_half_made` 拿同名全部当「之前就有」）。人挑的产品按胶深分开记（`match.product_scope`，
  `remember(scope=)`）；早先没分胶深记的那一条只在胶深正好对得上时才用。挑合同时按名字跟过去也要胶深一样（`by_name(glue=)`，合同里是别的胶深就不换）。
  下拉里同名的几个后面写「（胶深 N）」（`erp_text.product_text`、`new_product(name, item_no)`）。没有中空层的产品不看胶深，照旧。
- **审出来、这次没改的**（要真 ERP 或要人定）：新建合同的到期日
  `DQDate` 等于订单日期，真 ERP 上是不是到期日没查；新建的客户建好之后建项目 / 启用没成、人又改了名字时每一次重录都报「上一次建的客户…不是…」；
  停用的产品、同名停用的项目 ERP 那边怎么拦没验过。
- **没在真 ERP 上验过**；那一单的合同里到底是哪个产品、为什么对不上，这台开发机上没有 ERP 账号、也没有那台电脑的运行记录，没查实。
  测试 `tests/test_erp_contract_names_1204.py`、`tests/test_erp_push_review_1204.py`。

## 五之七、2026-12-04：新建产品时「新建这一层」（半成品）；四本字典的写接口先只读探

用户：「胶深也需要能新建啊，所有在erp里可以新建的都需要能新建」，问了能新建的几样之后勾了「半成品（某一层）」「胶深档」「包装方式、运输方式」
「附加费名称」——**取代 2026-11-24「不替 ERP 建半成品」**。

- **ERP 里的半成品不是单独一张档案**，是产品的一层（`/BaseItem/Line` 那一行），在「产品定义」窗里挑厚度、颜色、强化、膜面（玻璃）/ 厚度、气体、
  间隔条、封胶（中空）/ 厚度、胶膜颜色、胶膜类别（夹层）拼出编号与名字，存产品时连层一起交。所以「新建这一层」= 照这几格拼一行、跟新产品一起
  `/BaseItem/Add`（`bll/erp_api/new_layer.py`）。拼法照抄 ERP 前端（`/app/controller/BaseItems.js` 切换层那一段、`/app/view/baseitem/Edit.js`，
  2026-12-04 不登录读的）：字典 `/DataDict/DefinePro?dicttype=ddItemGPly / ddItemGColor / ddItemHPly / ddItemHGas / ddItemHFType / ddItemHJType /
  ddItemIPly / ddItemJColor / ddItemJType`，强化与膜面是 `/BaseItem/ProDict` 的 SType / SurDeal（单选 / 复选，值 FName、显示 Name）。
- **ERP 系统参数 `bsItemCItemName`（名字六种拼法）与 `bsItemZKJGW`（中空里间隔条与气体谁在前）我们读不到**（登录后才在 `MyApp.userSyscfg` 里）：
  拿样板与这一趟读过的现成层倒回去重拼，编号名字都一模一样的参数才算（`new_layer.rules`）；照还剩的几种拼新的这一层，拼出来不一样时再拿产品清单里
  各层的名字当旁证（`name_votes` / `_narrow`，零请求，一种参数至少两条名字才收窄、并列的都留），还不一样就不建、说「分不出用的是哪一种拼法」（铁律 3）。
  假 ERP 的中空层间隔条没有括号，正是这种情形（`test_a_hollow_layer_with_a_spacer_needs_evidence_of_which_comes_first`）。
- **工序**跟样板同一位置那一层，强化 / 膜面改了照 ERP 窗里那两段改（`adjust_wip`）。**有一处没照抄**：ERP 那一段先加「钢化」再去掉旧的，旧的正是「钢化」
  （钢化 改 半钢化）时刚加的也被去掉、这一层没了钢化工序；照它的意思排成先去后加。新加的照工序字典先后插（`processes.insert_wip`），存之前
  `/BaseItem/VerifyWipSort` 照旧核。
- 拼出来的这一层 ERP 里同一种位置上已经有了就拿现成的那一层（`new_product._new_layer` → `_wide_donor`），不新建。中空层的胶深照旧跟样板。
- **界面**：「新建产品」那一窗每一层下拉最后一项「新建这一层」→ `order_push.new_layer_form`（读字典与 ProDict，每份草稿一次；换一层重拼时接着用
  `ProductDraft.dicts`，按产品类别认）→ `ui/widgets/erp_new_layer_dialog.ErpNewLayerDialog`：那几格只能从字典里挑（膜面复选、「其他」手填），
  预填照合同上这一层的写法**只认逐字出现在写法里的**字典项（`new_layer.from_text`，认不出的照样板那一层），底下摆照 ERP 拼法拼出来的名称、编号，
  拼不成「确定」灰着、摆那一句原因。新拼的那一层在下拉里写「名字（新建）」。弹窗关多一扇。
- **胶深档、包装方式、运输方式、附加费名称**是 ERP 数据字典里加一条（`ddItemHJPly` / `sdPackType` / `sdTranType` / `sdOtherFee`）。维护字典那个窗的
  前端脚本登录后才读得到（不登录读 `/app/view/datadict/*.js` 是 404），**接口与交哪几格不知道，没做**；写了只读探查 `tools/erp_dict_probe.py`
  （菜单树 `/SysMenu/UserAllMenuTree` 里相关几项 → 它们的控制器 / model / view 脚本里的接口与字段 → 四本字典的形状 → `/BaseInfo/Parent` 的类别，全是 GET、
  不印字典里的值）。**`/BaseInfo/Add` 不登录也会执行（交空的就回「未将对象引用设置到对象的实例」），探的时候不许往里交任何东西。**
  要一台存了 ERP 账号的电脑跑一次探查，照结果写「加一条」，第一次真加要员工在场、加一条测试的再删。（同日探了、做了，见五之八。）
- **没在真 ERP 上验过**；测试 `tests/test_erp_new_layer_1204.py`、`tests/test_erp_dict_probe.py`。

## 五之八、2026-12-04：胶深、包装方式、运输方式、附加费名称在 ERP 字典里「新建」

同日用户给了一位营运的 ERP 账号让探（「这是erp账号密码，你可以试试」）：在开发机上跑了 `tools/erp_dict_probe.py` 与几份只读脚本（全是 GET，
口令只经环境变量传、不存盘；结果与读回来的前端脚本在开发机 `build/erp_probe/`，不进 git）。探到的：

- 胶深在「生产字典」窗（菜单 2006、控制器 ProduceDicts、模型 `XZ.model.ProduceDict`），包装方式、运输方式、其他费用在「销售字典」窗（菜单 2007、
  SaleDicts、`XZ.model.SaleDict`）。两个模型 proxy 一样：read `/DataDict/List1?ext=dd|sd`（参数 dicttype、Placed：T 启用 / F 停用 / 空 = 全部）、
  create `/DataDict/Add`、update `/DataDict/Edit`、destroy `/DataDict/Delete`。
- 窗里「新建」走公共底层 `/app/Framework/base/BaseController.js` 的 `doCreate → maxCode`：POST `/CodeFormat/MaxCode` {code: 菜单, parentcode: 字典类别,
  FPrefix: ""}，回的 Id 填 FID、maxcode 填编码、sortNo 大于 0 才填排序号、versionno 填 add_VersionNo；「保存」走 `doExist`（`/CodeFormat/ExistCode`
  {id, code, parentcode: 字典类别, menucode: 菜单}，result 为真 = 编码已有）再 `record.save()`（整条记录 JSON 交 `/DataDict/Add`）。新的一条模型缺省
  **Placed = F（停用）**，「启用」= `doUse`：那一行 Placed 改 T、Status 改 1，整条交 `/DataDict/Edit`。
- **胶深的编码就是那个数**：生产字典窗保存时胶深 / 中空厚度 / 玻璃厚度要求编码是数字、等于名称去掉 mm（不等问人要不要改）。锦绣前程的胶深里有一档
  「7mm」编码 14（有人点了「不改」），所以照它拼的产品编号对不上，不用、不在它上面新建（`datadict.glue_conflict`）。
- 下拉读的 `/DataDict/List` / `DefinePro` 只交启用着的。锦绣前程停用着不少：运输方式里「代办货运」「快递」「空运」「海运」两种「送货（卸货由…负责）」，
  其他费用里「打孔费」「挖豁费用」「U型槽」「吊装费」「拖车费」……所以先在全部（List1 Placed 空）里按名字找：启用着的直接用、停用着的启用、都没有才加。

**做法**（`bll/erp_api/datadict.py`，`ensure(session, 种类, 名字)` 回 (那一条, had / enabled / created)，写完回读）：
- 窗里只记、**录的时候才写**：`order_push.execute` 最前面 `_ensure_dicts`，在建客户、项目、产品、合同、订单之前；只写真用上的那几样（`dict_needs`：
  新建产品用到的胶深、表头那两格现在的值、挑了「新建」的附加费）。ERP 拒加（没有权限之类）照它的原话停下，订单一个字没写。加了 / 启用了的记账
  （`dicts_new`），结果那句话里说「在 ERP 运输方式里加了「空运」」「启用了 ERP 包装方式里的「铁架裸片」」；断了再录同名的已启用、不再加。
- **胶深**：合同上写的胶深 ERP 胶深里没有时，新建产品草稿记 `ProductDraft.glue_missing`；「新建产品」那一窗底下一格「新建胶深「18mm」」，勾上 =
  `order_push.choose_new_entry(plan, "glue", …, session=)`（先读一遍胶深字典核编码冲突，`glue_conflict`）、把用到合同胶深的草稿照旧的挑法重拼（`_replan_glue`，
  `_hj` 把这一档算作有），去掉就退回去；选了新建产品、草稿又拼不成的 `problems()` 先说（「新建不了：…」）。
- **包装方式、运输方式**：表头那两格下拉最后一项「新建包装方式 / 新建运输方式」→ `ask_name`（`QInputDialog` 的薄包装，缺省填合同上那一截）→
  `choose_new_entry`：名字下拉里本来就有（启用着的）就直接挑它、不记新建；新的一个在下拉里写「名字（新建）」。人挑回现成的就不写。
- **附加费名称**：附加计费那一列在 ERP 其他费用的名字后面多一项「新建「合同上的名字」」（去掉「共计…」那一截；名字和启用着的一个一样就不摆），
  值 `fees.NEW_FEE` + 名字，挑了 target 记成 `fee:名字`、`FeeLine.create` 为真（`fees.choose` / `created_name` / `FeeLine.pick`），录的时候先加再照手填附加费录。
  （真 ERP 改附加费名称时多半也只认字典里的名字，假 ERP 照这样核。）
- 包装、运输、胶深挑了新建记在 `plan.new_entries`，存待录入单时进 `draft["dict_new"]`，没录完再开窗带回来；附加费不存（下次再挑）。
- **没在真 ERP 上写过**（只读探了）：`/DataDict/Add` 交的那几格（模型字段 + 名称编码类别）、新加的停用着要启用、ExistCode 带字典类别这几条是照前端脚本推的，
  第一次真加要员工在场、拿一个一看就是测试的名字加一条再停用（或删掉）。测试 `tests/test_erp_datadict_1204.py`（假 ERP 的字典有了启用 / 停用两种状态，
  改附加费名称只认启用着的名字）。

## 五之九、2026-12-04 第二回：新建产品「发了新版也没解决」；明细、工序两栏太窄

用户发了一张截图：合同上「12mm单银Low-E钢化+12A(结)+12mm白玻钢化+12A(结)+12mm白玻钢化」，照「15mmLow-e钢化+…」建，窗底下写「第 1 层
「12mm白玻钢化镀膜」ERP 里没有现成的这一层（哪个产品里都没有在同一种位置上的）」。那一行说的名字是**人在下拉里挑的**（下拉照产品名摆、
同厚度的排前面），挑了却拿不到——下拉摆得出、按层名读不到。查代码看到一处确定的不对称：ERP 拼层名只去掉**第一个**「无处理」
（`new_layer._glass_name`），拼产品名去掉**全部**（`new_product.erp_names`）；原始名字里有两个「无处理」的层（两面膜面都挑了「无处理」），
产品名里是「12mm白玻钢化镀膜」、层上存的是「12mm白玻无处理钢化镀膜」。真 ERP 上是不是这个原因**没验**（开发机没有 ERP 账号），所以几条一起做：

- **比层名一律去掉「无处理」**（`new_product.layer_key` / `layer_name`）：样板、同结构、同一种位置找层，新拼的那一层查重，下拉去重与摆出来的名字。
- **挑了读不到的**：说「第 N 层「X」只在 ERP 的产品名称里出现过，读那几个产品存的层都不叫这个名字」（不再说「哪个产品里都没有」），这一层的挑法
  拿掉，名字记进 `ProductDraft.dead`、下拉不再摆，换一层重拼带着（`plan_product(dead=)`、`order_push.plan_new_product` / `_replan_glue`）。
  读过哪几个产品、它们那个位置上存的什么写进运行记录（`logging` WARNING，`<data_root>/logs/运行记录.log`），真 ERP 上再出这一句能对着查。
- **合同上那一层 ERP 里没有、照 ERP 字典拼得回合同上的写法**（`new_product._auto_spec`：`new_layer.from_text` 不给样板、只认字典里逐字出现的，
  拼出来与合同上那一层归一后一模一样才算）：当这一层挑了「新建这一层」（`picks`、`created`），窗打开就能点、那一层写「名字（新建）」。
  拼不回原样的（字典里没有那个颜色之类）照旧空着等人挑。录单窗点「新建产品」时**有新拼的层一律开窗**（`erp_push_dialog._new_product`
  只在没有新拼的层、名字又和合同一样时才直接用），新的半成品要人看过才建。`make_plan` 里几份草稿接着用读过的字典（同一个产品类别）。
- `from_text` 两个字以上的字典项大小写、全半角、空白不分（合同写「Low-E」、字典是「Low-e」）；一个字的代号照旧逐字比；气体代号两个字以上的
  也不分大小写（原先「12AR(结)」只认得开头那个「A」，预填成空气）。
- **认拼法参数**（`new_layer.rules`）：每一行都拼得回的一种都不剩时（有人手改过名字的层、按老拼法建的老层），退一步取拼得回过半、至少两行的那几种；
  不到这个数照旧认不出、不建。
- **明细、工序两栏太窄**：见 17 号文档十四之六（`ui/widgets/min_rows.py`，铁律 13）。录单窗的新建销售合同、明细、附加计费、工序四张表，
  新建产品窗的各层、扫描件核对明细的两张表起码三行；「加工要求」框原先的 150 像素被样式表盖成 42，改成六行；录单窗按屏幕开到 860 高。
- 测试 `tests/test_erp_new_product_layers_1204b.py`、`tests/test_min_rows.py`；原先拿「15mm超白钢化」当「ERP 里没有的层」的几条用例换成「茶色」
  （假 ERP 的字典里没有，拼不回原样）。**没在真 ERP 上验过**：要用一个 ERP 账号只读看一下那几个带「12mm白玻钢化镀膜」的产品存的层叫什么。

## 五之十、2026-12-08：大厂的生产加工单直入 ERP（第 5 条，不连 ERP 的那一半）

用户 2026-12-07 第 5 条：「从南玻信义等大公司来的合同……旗滨的单子要能直入 ERP」；拍板「单子上写了价照单子；没写的照这家客户的约定价；
还填不出的在录单窗里人填」。旗滨那一单（`docs/大公司/旗滨/`，不进 git）：十六张加工单 + 「汇总」的工作簿、一份 Word 委托加工合同、一份加工要求 txt。
原先合同读法（`contract_diff.read_contract`）在工作簿上读出 0 片，`draft_from_file` 一句「没读出逐片明细」就停。

- **照「单据格式」读**（`from_contract._format_draft`）：合同读法读不出逐片、又不是 PDF 时，照知识库那一页读（`format_sheet.read_file`）；
  需方、项目、下单 / 交货日期、客户单号取表头上面那一段，逐片带图号（`drawing_no`）与它是哪一张加工单（`sheet`），单价取自汇总，
  各张加工单的「订单说明」拆成一行一条、去重当加工要求。待录入单记 `read_by = "format"`（`FORMAT_READ`）。
- **读法多两样**（18 号六之二十末）：「标签右边第N格」（旗滨发单的公司写在「订单编号」后面第二格、没有标签）与「加工要求」一条；
  随程序发的旗滨页写 `需方：订单编号右边第2格`、`加工要求：订单说明`，南玻页写 `加工要求：订单说明`。
- **单价不在读的那一步拦了**（`content_problems`，取代 2026-11-24「需方 + 逐片 + 单价」里的单价那一半）：先后是单子 → 同一单的委托加工合同
  （只补空着的、对不上清空问人）→ 这家客户的约定价（`from_contract.agreed_prices`：`engine.load_tables` 挑价目表、`match_price_item` 对基价那一行，
  成本模型不算约定价；和合同对不上的那几行不补）→ 录单窗人填。`Plan.problems` 多两条「第 N 行没写单价」「第 N 行的单价单子和合同对不上，要人填」。
- **委托加工合同核单价**（`bll/erp_api/client_contract.py`，`enrich` 里只对 `FORMAT_READ` 的待录入单做）：这一单「已制合同」里除了要录的那一份，
  甲方与需方是同一家的那份合同（`read_content` 读得出字与表的）；按加工单一组、产品一样、面积加起来对得上合同那一行（差 0.01 平米或千分之一）
  而且恰好一行，才核：单子空着照合同填（出处「合同」），不一样的清空、两边说法记 `price_note`；合同号进 `customer_contract_no`；
  「N元/个」没写数量的记成附加计费（数量空着），合计之后的几行（「去料膜玻」）不录。真样本十六张加工单逐张对上（`tally` 全 checked）。
- **审单详情的加工要求原句压过订单说明**（计划拍板）：`enrich` 对 `FORMAT_READ` 的待录入单 `order_values.evaluate` 一次，`result.requirements` 有就换掉。
- **录单窗**：明细单价那一格在 `order_push.price_editable` 的几行里能填（空着、对不上、出处是约定价 / 合同 / 人填；单子上写着的不给改），
  `order_push.set_price` 同一张加工单（`group`）同一种玻璃、原来单价一样的几行一起换、不跨加工单，写回待录入单、销售合同那几行重算；
  附加计费数量那一格在 `fee_qty_editable`（写了单价没写几个、或人填过的）里能填，`set_fee_qty` 写回附加计费、记 `qty_by_hand`。
  明细最后一列「图号」（`erp_text.LINE_DRAWING_COL`）。单价那一格的悬停是出处或两边的说法（数据）。
- **还没做的、要 ERP 的**（2026-12-08 都做了：图号与编号见五之十一末段，旗滨代号与信义扫描件见五之十三，分几单录见五之十二）。
- 测试 `tests/test_erp_big_company_1207.py`（合成工作簿 + 真样本，没有就跳过）。

## 五之十一、2026-12-08：ERP 只读探查（批五）与「工艺流程」勾选表（第 7 条）

用户 2026-12-08「erp 接口可以读探」，给了一位营运的 ERP 账号（口令只经环境变量交给那一次进程，不落盘）。两趟全是 GET（读工序字典的
`/BaseItem/ProDict` 照 ERP 前端用 POST，那是读），只打印字段名与计数，结果在开发机 `build/erp_probe/1208/`（gitignore）。读到的：
- **客户档案** `/Customer/List?Placed=T` 一次交回全部 1890 家（不理 limit）、113 格：联系人 `Linkman`（1822 家有）、电话 `FTel`（1832）、
  `Fax`（139，ERP 订单窗口把它接在 FTel 后面当手机）、`Addr`（13）、省 `FProvince`（全有）、市 `FCITY`（1447）、区县 `FREGION`（35）、
  物流区域 `FSort`（1889）、销售区域 `SalesArea`（588）、税号 `TaxRegNo`、开户行 `Bank` / 账号 `BankAccNo`、业务员 `BPName`。
  联系人子表 `/Customer/Line?type=3`、工地 `type=1` 在抽的几家上都是空的（锦绣前程不用）；项目 `type=5` 有 `LinkMan` / `LinkTel` / `DlyRoad` / `DlyAddr1`。
- **ERP 订单窗口自己怎么带**（`/app/view/sellorder/Edit.js`）：挑了客户 → 联系人 = `Linkman`、联系电话 = `FTel`-`Fax`（系统设置 `SoCTLinkTel=1` 时只 FTel）、
  送货地址 = 客户档案里系统设置指定的那一格、项目地区 `ProjectArea` = `FProvince` + `FCITY`（`SoProjectAreaLoad` 缺省开）；挑了项目 →
  联系人 / 电话照项目的 `LinkMan` / `LinkTel`，送货地址照「工地 / 工厂」取项目的 `DlyAddr1` / `DlyAddr`。真单 33 张 `ProjectArea` 全有、六到九个字。
- **项目地区**的挑法：`/FreightTpl/CityList`（省一级 34 条）与 `/Province/ListByParent?parent=<名字>`（中国 → 34 个省 → 河北省 11 个市 → 沧州市 16 个区县），
  值是名字连起来（「河北省沧州市青县」）。
- **明细**：楼层编号是 `Item`；「图纸号」`DrawingNo` 绑着 ERP 的图纸文件（没传图纸时那一格标红），**客户图号不写它**；加工要求 `WorkCnt`
  （任务单上「加工要求」那一列，「图号：XXX」从前就写在这里）、客户订单号 `CTDJNo`；`QuickEditLine` 照列名逐格改（ERP 前端 `quickSave` 交的就是列名）。
- **工艺流程窗**（`sellorder.Wip`）：一排勾选框 = `ProDict` 的 BaseWip 全部 25 道（防火、来料、外协…先后是 0，切割 10 …终止工序 600），
  挑几片、勾、保存 = `SopWipsEdit` {fids, djno, wip 整串}；ERP 前端自己拦「产品结构里没有中空 / 夹层却勾了中空 / 夹层」，
  `VerifyWipSort` 说先后不对时界面上问「是否继续保存」。去掉产品自带的工序前端不拦，服务端拦不拦没验。
- **销售合同**：一张能挂好多张订单（「有的一张挂十几张订单」），一份合同分几单录就是几张 JX 都 `loadsale` 挂同一张 S。

**「工艺流程」勾选表**（用户：「需要把 ERP 的工艺流程打勾界面直接搬进录单窗里」；拍板「勾掉产品自带的在 ERP 里也去掉，不让去就停下说原因」）：
- 窗最下面一张表（`erpPushFlow`）：每种产品一行（按归一的产品名并）、ERP 工序字典全部工序一列（`processes.wip_dict`；读不出用这一单各行的工序），
  缺省勾着这一种产品原本要做的（`Plan.base_routes`：ERP 产品各层 + 打孔开夹、彩釉均质这几样要逐片加的）。判据都在 `order_push`：
  `flow_table` / `step_cell` / `set_step` / `step_picks` / `erp_routes`；人勾的记 `draft["step_picks"]`（{归一的产品名: {on, off}}），
  `carry_requirements` 合同没换时带过来。
- 工序（`step_routes`）= `steps.picked_route(base, picks)`；加工要求照它排：程序排的整份重排，人改过的只插新勾的工序名、拿掉勾掉的那一行**光是工序名**的
  （`steps.drop_bare`）——合同上写了话的那一行一个字不动。
- 不能新勾上的（`steps.lock_reason`）：中空、夹层那几道（产品结构定的）、字典里没有先后的（排不进去）；那几格灰着、点了不响。
- 审核（`approve.edit_processes`，原 `add_processes`）：routes 里多一格 `approve.DROP_KEY`（{明细 ID: [工序…]}，ERP 产品自带而人勾掉的），
  每一片先去掉、再加上要加的（新勾上的每一片都加），`VerifyWipSort` → `SopWipsEdit` → 回读；ERP 不让改时
  「ERP 不让去掉「X」：原因，没有工艺确认。」；去掉之后一道都不剩也停。老版本拿到带 `drop` 的 routes 照旧什么都不做（明细 ID 是数，撞不上）。
  **去掉那一路没在真 ERP 上走过**（要员工在场拿测试单试一次）。
- 测试 `tests/test_erp_flow_picks_1208.py`（假 ERP 的 `wip_drop_error` 模拟 ERP 不让去）。

**读全客户信息、项目地区、图号与编号（第 1、3、4 条）**：
- **联系人**（`order_push.contact_options` / `choose_contact`）：合同与审单详情都没写联系人、电话时照 ERP 订单窗口自己带的那样——项目的
  LinkMan / LinkTel 在前、客户档案的 Linkman / FTel-Fax 在后（`_phone`：占位的 0、1、-、无 不当真）；窗里联系人是能写的下拉，挑一个电话跟着换。
  客户清单缓存多了这几格（`catalog.CUSTOMER_KEYS`，缓存少格子的整份重取一次），项目多 `LinkMan` / `LinkTel`（`catalog.PROJECT_KEYS`）。
- **补进本机客户资料**（`bll/erp_api/customer_sync.py`，口径照插件 `lib/erp_customers.js` 与「导入客户资料表」）：按 ERP 编号 → 名称（NFKC）→
  简称 / 别名（只对上一家）认，只补空格，同名档案记着别的编号的不动（`other_no`），只改了 `profile_json` 不动 `updated_at`。设置页「账号」那组
  「从 ERP 同步客户资料」整份同步（后台 `_run_job("erp")`），`make_plan` / `choose_customer` 挑中的那一家顺手补（`_keep_customer`，补不上只进日志）。
  缩写、别称「可能是同一家」的人工认定只在插件侧栏里有，这里对不上就新建。
- **项目地区**（`Plan.project_area`，表头 `ProjectArea`）：缺省 = 客户档案 FProvince + FCITY（新客户 = 窗里挑的省市区县），窗里点它开
  `ui/widgets/erp_region_dialog.py` 三级挑（`bll/erp_api/regions.py`，`/Province/ListByParent` 按名字一级一级读、进程里记着）；新建的销售合同同写。
  新客户那一块城市、区县改成下拉（`masterdata.NewCustomer.district` → FREGION；原先城市手打、区县不写），「地区」改名「物流区域」（它就是 FSort）。
- **图号**（`order_push.line_drawing` / `DRAWING_PREFIX`）：单子上图号那一列的，没有取编号后面的「/图N」（写成「N」），录明细时 `QuickEditLine`
  改 `WorkCnt` 接「图号：XXX」（原有的接在后面），回读核对；明细最后一列摆它。
- **编号**（`Plan.cno`，表头 `CNo`）：`customer_contract_no` 或 `customer_order_no`，窗里能改；新建销售合同的 `InsNo` 同写；挂了写着合同号的已有合同时
  照 ERP「转合同」写那张的（那张没写就留这一单自己的，原先会被清成空）。
- 测试 `tests/test_erp_customer_info_1208.py`；假 ERP 的 SellOrder 模型多 `ProjectArea` / `CNo`、地区表多河北一支。

## 五之十二、2026-12-08：一份合同分几单录（第 2 条）

用户：「一份合同要能分几单录进 ERP」；拍板「一个文件夹记几个 JX 号，第一个当订单号，其余挂在这个文件夹上，按任何一个号都搜得到」。
判据都在 `bll/erp_api/order_push.py` 末尾那一节与 `bll/store/order_ops.py`：
- **第几单**记在每一行明细（`line["part"]`，存回 `draft["items"][i]["part"]`）与每一项附加计费（`FeeLine.part`，存回 `contract_extras[i]["part"]`；
  对得上的那几项照 `fees.plan_fees` 跳过空项的口径数，`order_push._fee_extras`），缺省 1。窗里两张表最后一列能填（`set_part` / `set_fee_part`，
  明细只收 1 到行数的整数）；明细上面三颗键 `split_lines`（sheet = 照单据格式读出来的加工单 `group`，product = 对上的 ERP 产品、没对上的按合同产品名，
  one = 合成一单；手填附加费都回第 1 单）。明细加工费（`line:` 开头）跟着各行走（`sub_plan` 按下标重排 `counts`），那一格摆 `fee_parts`、不能改；
  手填附加费录进的那一单没有明细就不录（`part_problems`，进 `Plan.problems()`）。没录完再开窗，明细逐行对得上（编号、产品、宽高数量）才照上次分（`carry_requirements`）。
- **录**：`execute_split` 先用整份 plan 把新建的字典、客户、项目、产品、销售合同备好（一份合同一张销售合同），再每一单 `execute(sub_plan(plan, n), prepared=True)`
  ——`prepared` 让 `execute` 不再备那五样；`sub_plan` 只换明细、附加计费、销售合同挂法（links / missing / ambiguous / aligned 按下标重排）、三份工序表。
  表头每一单一样（加工要求也是整份合同那一份）。
- **记账**（`erp_entry.erp_state`）：几单共用的那几格在最外层，每一单自己的（`_PART_KEYS`：djno / djid / step / ctno / fees / routes / reissued）在 `parts`
  （{"1": …, "2": …}）；**最外层照旧是第一单的那几格**（插件侧栏、老版本只认最外层的 `djno`），只有一单时没有 `parts`、和原来一字不差。
  老的只有一单的记账当第 1 单（`_split_state`）；分过又合成一单，多出来那几张记进第一单结果的 `parts_left`、结果里说「留在 ERP 里没有动」。
  录单窗「ERP 单号」摆 `resume_numbers`，没录成那句「ERP 里的 X 没录完」用 `half_entered`（几张都说）。
- **写回**（`push_for_order`）：`mark_done` 写第一单的号（`erp.parts` 记每一单的号、行数、逐片工序、表头合计；最外层合计是几单加起来的），
  其余 `order_ops.add_order_no`（`form_drafts`，`form_key = "order-jx:<号>"`，零 DDL；号已在别的单上不记、照实说；变更日志 `set_order_no`）。
  `find_order` 认它们（`_extra_holder`，车间 `sync._order_id`、导入任务单 `adopt_order`、明言AI 都经它），检索栏「订单号」（`order_filter.resolve_filters`）、
  Ctrl+K（`search/quick._orders`）按任何一个都找得到；列文件夹时一次带上（`customer_overview._orders` → `order_nos_extra`，`order_ops.extra_nos_by_order`），
  卡片、表格、订单概况、文件夹那一行用 `card_text.order_no_text` 摆全；明言AI `get_order` 多一句「这个文件夹另记的订单号」。删文件夹时 form_drafts 跟着删。
- **审核**（`approve_entry`，录完与「照样审核」「接着审核」三处都走它）：一张一张审，每一张的逐片工序取 `erp.parts` 里那一张的；有提醒没审的几张合起来问一次
  「照样审核」（`waiting`）；每一张审到哪儿记在 `erp.parts[i].approved` / `placed`（`erp_entry.note_approval(djno=)`），最外层 `approved` = 几张都审到了；
  `approval_pending` 审过一张起、没审到的都算（`pending`）；ERP 生成的任务单按号并进 `erp.tasks`（`note_tasks` 不再整份换）。
- **没做的**：ERP 插件服务 `directOrder` / `fillOrderNo` 还只认 `orders.order_no`（插件侧栏打开第二单的 JX 找不到这个文件夹），改在 `D:\ERP拓展`、部署要用户点头；
  网页版没有直连 ERP（录单在电脑版），检索与卡片两端同一份 bll、自动有；**没在真 ERP 上分过单**（批末用测试客户验）。
- 测试 `tests/test_erp_split_1208.py`。

## 五之十三、2026-12-08：旗滨的产品代号写成 ERP 产品名再去对；信义的扫描件照「单据格式」读（第 5 条的后一半）

- **写法规则**（`bll/terms/structure.py`，纯函数、只用标准库）：照旗滨《ERP系统产品结构编码规则》（`docs/大公司/旗滨/`，不进 git）一段一段读——
  基片「厚度(颜色)强化防火热浸 + 表面处理」、夹层「/」、中空「+」、末尾「-特征 胶深」——写成锦绣前程 ERP 产品名的写法（只读查过 3422 个启用的产品：
  `10mm超白弯钢化` / `8mm白玻弯半钢化` / `12mm超白防火弯钢化` / `15mm超白弯钢化均质` / `2.28SGP(透明)` / `12Ar暖边(结)` / `19Ar黑铝(结)`，夹层中空的夹层那一组套括号；
  旗滨的膜照 ERP 里唯一一个旗滨膜产品写「镀膜(KNG90)」；结构胶不分国产进口只写「(结)」）。交回 `Expanded(name, glue, features)`。
  **整串都读得懂才写**：编码规则里有、ERP 里没有现成写法的（F 绿 H 绿等颜色、不锈钢条、装饰条、充氮气、喷砂蒙砂贴膜、彩色胶片、几张胶片叠着）整串不写。
- **什么时候用**：随程序发的术语库多一家「旗滨」（`config/terms.example.yaml`，`when: ["旗滨"]`、`structure: qibin`，没有一条术语——它的膜代号几银没有表对照），
  `Library.erp_name(代号, 原文)` 只在原文认得出是旗滨的时候照规则写（`order_push.make_plan` 的原文 = 待录入单的 `format_title`、需方、文件名），
  别家的简写（「6+12A+6」）照本厂的口径读，不会被当成旗滨的白玻。
- **录单窗那一份**：`line["product"]` = 写成的 ERP 产品名（对 ERP 产品、新建产品、工序、销售合同都用它），`line["code"]` = 单子上的代号
  （窗里「合同上的产品」摆它、悬停是 ERP 产品名；返利审批表照它带），`line["glue"]` = 代号末尾的胶深。**每一行的胶深** `order_push.line_glue`
  （代号里写着的优先，不然 `plan.glue`）：对产品（`match_product(glue_depth=)`）、判同名同胶深（`_plan_new_products` / `may_create_product`）、
  新建产品草稿（`_draft_for(glue=)`：和合同加工要求里的不一样时在要求前面垫一句「胶深N mm」，`new_product.glue_depth` 认第一个）、
  挑了产品同名的几行一起换（`choose_product`：胶深也一样才换）与记住（`product_scope`）都照它；销售合同那几处照旧用 `plan.glue`。
- **信义的扫描件**（`from_contract._scan_as_doc`）：照原样排版认字排成临时 Excel 之后，合同读法读不出逐片的再照「单据格式」读那份临时 Excel（`_format_draft`），
  读出来的待录入单记 `scanned`（录之前「核对明细」逐行勾）。信义的代号照旧等那张待填表，没写进 ERP 产品名。
- **没验的**：旗滨这一单没在真 ERP 上录过（写成的名字是照 ERP 产品清单的写法定的，`KNG178W` 那种膜 ERP 里没有现成产品、要新建）；信义扫描件这条路没用真视觉模型跑过。
- 测试 `tests/test_erp_qibin_codes_1208.py`。

## 五之十四、2026-12-09：批五收尾，真 ERP 上录了一张测试单再删掉

用户：「测试单你有账号可以直接录的。」账号 2026017（一位营运），口令只经环境变量交给那一个进程；明言大脑那一头是临时沙箱（SQLite），
本厂资料用锦绣前程那份。脚本在会话 scratchpad，没进仓库。

- **一份合同分两单**：测试客户「样品」/ 项目「王勇样品」，两行各一单，订单类型照 11-19 那次用「内部试制」（编码 002）、不挂销售合同（测试时把
  `contract_required` 关了）。录成 JX261209008、JX261209009，各 1 行，回读核对过。
- **图号**：两行的加工要求（`WorkCnt`）分别是「图号：TU-01」（图号那一列）与「图号：2」（编号后面的「/图2」）。
- **勾掉产品自带的工序**（五之十一「去掉那一路没在真 ERP 上走过」）：6mm 那行在「工艺流程」表里勾掉磨边，尺寸确认之后 `edit_processes`
  交 `SopWipsEdit`，回读那一片「切割,磨边,钢化」→「切割,钢化」，接着工艺确认成功。**没审核**（内部试制一审就生效、会生成生产任务单）。
- **收尾**：退回工艺确认（`/SellOrder/SopWipPass` type unpass）→ 退回尺寸确认（`/SellOrder/SizeQR` placed F）→ `/SellOrder/DelLine` →
  `/SellOrder/Delete`（交表头那一行的 JSON）；回读两张都没了，生产任务单 0 张。
- **新客户三级地区**：建「明言测试客户20261209」（散户、京津冀地区、河北省 / 沧州市 / 青县）→ 第一个项目 → 启用，回读 FProvince / FCITY / FREGION / FSort
  都对、Placed T；收尾停用 → `/Project/Delete` → `/Customer/Delete`，回读没了（客户编号 01926、项目 004304 都已删）。
- **照出来、当场修了的一处**：表头「编号」（客户合同号，`CNo`）录成之后是空的——`CNo` 是 ERP 订单窗口上的一格、**不在订单模型的字段表里**，
  ERP 自己的窗口保存时 `rec.set(form.getValues())` 把它带上去，我们原先只交字段表里有的格子。现在有值就交（`header_payload`）；
  测试用的假 ERP（`tests/erp_fake.py`）原先在模型里写了 `CNo`、所以一直是绿的，照真 ERP 的样子拿掉了。修过之后没在真 ERP 上再录一次。

## 五之十五、2026-12-12：已制合同什么格式、什么模板都读

用户：「已制合同的读取读不了word文档，我怀疑压缩包等等也不能读。以及确认一下是否任何模板的合同都能读取，而不是只能读几种。」
查下来：`contract_diff.read_contract` 只认 PDF（`%PDF-` 打头）和 xlrd 打得开的 .xls / .xlsx，别的一律在 `xlrd.open_workbook` 那一句抛，
交回「读不出来（出了意外错误），只能比 Excel 合同……」——Word、RTF、网页表格改名的假 Excel、CSV、压缩包、图片、CAD 都是这一句。
版式也窄：逐片要有「编号」一列、高宽分两列（`piece_table.find_piece_table`），别家的模板和我们自己出的 **Word 大合同**
（「序号 | 产品结构配置 | 产品尺寸 1600*9000 | 数量 | 单价 | 总价」）一行都读不出；需方只在第一张工作表找（比对组组5 的需方写在明细那张）。
本机 83 份真文件（比对组、samples、外协单、大公司）跑下来：原先读得出 20 份，现在 23 份，原先读得出的一份都没变。

| 读法 | 在哪 | 管什么 |
|---|---|---|
| 按内容分路 | `contract_diff.read_contract` / `as_workbook` | PDF 先走厂里合同那一路，读不出逐片再照原样摆成格子读（`_read_pdf_laid_out`：`pdf_excel` 关着 `scan_vision`，**零模型**；有一页是扫描件、超过 20 页不读）；压缩包 `_read_archive`；xlrd 打得开的 Excel 原样读；Word（.docx / .doc / .wps）、RTF、网页表格改名的假 Excel、Excel 2003 XML、CSV、文本、xlrd 打不开的 .xlsx 摆成格子写一份临时工作簿再读（`bll/parsers/any_grid.py`，用完删）；图片、CAD 图纸说是什么 |
| Word 摆成格子 | `any_grid._docx_grid` | 正文按文档先后，一段一行，表格照行照格；**合并格只在左上角写一次**（python-docx 给合并格每一格同一个 `w:tc`） |
| 认不出版式那一道 | `contract_diff._pieces_from_any_table` | 上面两道（`find_piece_table`、按位置读的 `_pieces_from_cells`）都没读出逐片时，借报价那一份按表头认列的读法 `grid_items.read_table`（几十种表头叫法、尺寸合在一格、配置往下带、合计不算——同一张表怎么读只此一份），只在这里多认单价、金额两列；读出来的记 `read_by = "table"` |
| 「数量(M2)」 | 同上 | 表头写平米的数量列：金额对得上「宽×高×它×单价」是块数，对得上「它×单价」是面积（块数空着、不编） |
| 合在一格的宽高先后 | `_size_flip` | 表头写了宽高照表头；Word 大合同那张表（「产品结构配置」+「产品尺寸」）照 `exports_big_contract` 写的「高*宽」；别的照本厂「没标宽高的尺寸照书写先后」那条规则（`quote/size_order.written_first`）；本厂没定规则照前宽后高、记 `guessed` |
| 抬头 | `_fill_from_cells` | 每张工作表都找；需方多认定作方、甲方（括号夹在中间的「甲方（定作方）：」也认）、订货单位、订货方、买方、采购方，去掉「(以下简称…)」「（盖章）」，**本厂自己不收**（`_party`：本厂资料的厂名包在里面或正是简称）；「委托方 / 委托单位」**不认**（外协单上写的是本厂，没配本厂资料的机器认不出）；合计写成一整句的（「合计—(人民币)：RMB 227757.32 元」）照它；「√方式1 甲方自提」「√方式2 乙方送货」认提货 |
| 两行以上的表头 | `grid_items.find_header` / `_joined_header` | 一格字的一行不当两行表头的上一行（Word 里表上面那句「一、产品配置、规格…」原先并进表头，配置读成 1、2、3）；上两条认不出时，两到三行、每行至少两格有字的按列接起来再认（PDF 照原样摆成格子，合并的表头被上下拆开） |
| 录进 ERP | `from_contract.read_final` | 压缩包一份一份读（先读不用模型的；一份都没读成、包里恰好一份图片或扫描件才认它；读成几份、内容不一样交 `choices` 由人挑，同一份内容的两种写法只算一份）；图片、只贴着图的 Word 摆进一份临时 PDF 走扫描件那条路（`_scan_as_doc`），带 `scanned`；按表头读的单据知识库「单据格式」认得出时以它为准（旗滨、南玻那种知道需方写在哪）；带 `guessed` 的同扫描件先弹「核对明细」（`scan_review.needs_review`） |
| 挑哪一份 | `orders_activity._erp_push_final` | `read_final` 交回 `choices` 时弹「录哪一份」（同几份已制合同那一问），取消回 `NOT_PICKED` |

**别退回去的**：① 看内容不看后缀（`formats.sniff`）；② 摆成格子的那几种一样合同上的东西都没读出（一段纯文本、一张空表）不算读成（`_has_content`，
每日合同分析靠 `ok` 记「读不出」）；③ 零模型那几道（`read_contract`）不碰扫描页——认过字的页（`vision` 写着模型名）也不收；
④ 压缩包里一大包照片不替人全认（`_ARCHIVE_PICTURES` = 1，每一张都是一次视觉模型调用）；⑤ 认不出版式那一道只在认得出的版式都没读出逐片时跑，
原先读得出的单据一格都不变；⑥ 每日合同分析本机记着的「读不出、不再读」那一串带读法版本（`contract_learn.READ_REV`），读法改过就作废一次，
原先读不出的 Word 已制合同再试一回（还读不出的、没有原件的那一步不调模型、照旧记回去）。
**还读不了的**：外协单（写的是外协厂家，没有需方，2026-11-24 拍板照旧拦；它「产品名称」那一列也没读进逐片）；只按价档写、没有逐片的合同
（冠鲁那种，逐片在料单里）；PDF 照原样摆成格子时合并的「备注」栏按行拆成碎句（「原片采用金」「晶优质超白」…），录单窗里能改加工要求；
扫描件、照片要视觉模型（演示模式不认）。测试 `tests/test_final_contract_any_format.py`、`test_erp_push_ui_offscreen.py` 压缩包那一条。

**照片和扫描件（同日用户：「照片和扫描件也要能读啊，有些是纸质合同先出然后扫描的。」）**：扫描 PDF 2026-11-21 起、图片这一笔起走扫描件那条路
（`_scan_as_doc`：`pdf_excel` 照原样排版，扫描页视觉模型认字、程序摆格子，再按上面那份读法读）。拿真视觉模型（沙箱、测试那把 key、qwen4-max）跑了 8 份，约 1.3 元：

| 文件 | 结果 |
|---|---|
| 组1 员工合同扫描 PDF（5 行 41 片） | 需方、高宽数量单价逐行与员工那份一样，合计 46624.62；25 秒 |
| 组4 员工合同扫描 PDF（29 行 37 片，两页） | 29 行逐格与员工那份一样，合计 30481.96；51 秒 |
| 组1 那份照成照片（歪 1.8 度、透视、明暗不匀、JPEG） | 修完一样，连定金 15000、应结算 31624.62、加工要求；原先读不出「产品名称：」那一行 |
| 订单截图（订单组1）、组11 截图 | 原先「没写数量」，修完全对（1 片 530 元 / 2、2、1 片 380、380、450 元），记 `guessed` |
| 冠鲁回传合同扫描件 | 只有价档、没有逐片（逐片在料单里），照旧不录 |
| 奥特-盛泽两张照片 | 供方合同（需方是本厂）、产品名称写在跨好几行的大格子里，照旧不录，说清缺什么 |

修的几处（都在零模型那一侧，视觉模型只认字的分工不变）：

| 病 | 修在哪 | 怎么修 |
|---|---|---|
| 截图字只有 9 像素高、笔画一像素宽：去噪把「1」整个抹掉，序号、数量、合计那一行都没了 | `pdf_excel_scan.enlarge_thin`（`read_scan_page` 渲完图就调） | 去噪（2×2 开运算）抹掉的墨迹超过 `THIN_STROKE_LOSS`（0.15）就整页放大 `THIN_ENLARGE`（2）倍再认；量的：扫描件 0.3%～2.5%，截图 20%～55%；放大后超过两倍 `scan_max_edge` 的不放 |
| 两行的表头（「数量（块）」「面积（㎡）」「含税单价」）认丢了、「单价」写在高一行：数在格子里，列认不出 | `contract_diff._fill_by_arithmetic` / `_row_solutions`（`_read_book` 最后一步） | 逐片缺数量、面积、单价、金额哪一格，回到那一行，在宽高以外的几个数里找算得通的：面积 ≈ 宽 × 高 × 数量（两位小数照收）、金额 ≈ 面积 × 单价（印着的面积或没取整的面积乘都算）；**一样只有一个值算得通才填**（两组都通的一个都不填），记 `guessed`（`GUESSED_BY_SUM`），录之前「核对明细」逐行看 |
| 照片排出来的表左边多几列页边，「产品名称：」「合　计」落在 D 列，表头那一行认得出，分组行和合计行认不出 | `piece_table._lead_label` | A 列空着时，在 A 列到表的第一列之间找打头那一格，只认「产品名称 / 小计 / 总计 / 合计 / 注 / 备注 / …共计」这几种说法；表从 A 列起的单据一格不变。顺带：外协单「合计」写在 B 列，下面那张单片分解表原先被当成六片多出来的玻璃 |
| 别家合同产品名称写在跨好几行的大格子里，认字排成「明)+12超白弯钢化+2.28SGP(透」几截 | `from_contract._name_cut`（`content_problems`） | 开头接着上一行（「)」「+」）、第一个括号是右括号、最后一个括号是左括号的产品名称算没读全，不录——录进 ERP 就是一个不存在的产品 |
| 弯玻璃合同的宽写「弧长」 | `grid_items.HEADS` | 「弧长」「外弧长」认作宽（弯玻璃的宽 = 外面那一面的弧长，同读图那一层）；报价读表一起受益 |
| 落款里本厂厂名后半截被章盖住（「锦绣前程玻璃有限责」） | `contract_diff._own_company` | 本厂厂名的前缀、占厂名六成以上的也算本厂，不当需方 |
| 竖着排的条号被单独认成一行（「8 7 6 5 4 3 2 1」），后半句只剩「、钢化：…」 | `contract_diff._requirements` | 只有数字和标点的一行不进加工要求，打头落单的顿号逗号去掉 |

**还读不了的**：产品名称写在跨好几行的大格子里的（照片、扫描件上排成几截，照旧不录）；按最低计费面积收的行（940 × 298 算出 0.28、单据上写 0.30）
面积单价金额算式不通，那几格空着；扫描件读出来的恒 `scanned`、算式认出来的恒 `guessed`，录之前都先弹「核对明细」。
测试 `tests/test_final_contract_any_format.py` 末八条。

## 五之十六、2026-12-12：一个文件夹几个订单号、几份已制合同各录一次；明细能勾选分单、按楼层编号分

用户第 1 条：「一个订单文件夹可以对应几个 ERP 的订单号，文件夹里几份已制合同各录一次 ERP，录出来的号都记在这个文件夹上。『订单号』那一格
能写几个号，哪一个都能删，哪一个当订单号由人挑（第一个）。」第 6 条：「录进 ERP 那一窗的明细每一行一个勾选框、一颗『勾选的分成一单』；
自动按楼层编号的前缀分『按楼层编号分』；原来的『按加工单分』其实是按工作表名分的（皇派 / 派雅），改叫『按工作表分』。」
不发版；老版本（1.31.0，含 Win7）照旧连同一个库，**绝不许被逼着给一个文件夹录第二张 ERP 单**。

**号（`bll/store/order_ops.py`）**：照旧第一个是 `orders.order_no`、其余是 `form_drafts(order-jx:<号>)`（12-08 那一套）。新的 `numbers_of(行)`（纯）/
`order_numbers(conn, 单)` 交全部号；`numbers_problem(一串)` 不连库核形态与「写了两遍」；`set_order_numbers(conn, 单, 一串)` 整组换（一个事务、不中途提交，
一个号在别的单上整组不改；前后都没有另记的照旧走 `set_order_no`、那一句一字不差；变更日志订单号换了一笔、另记的加了 / 拿掉各一笔）。`set_order_no`
清订单号时另记的第一个顶上来；`fill_order_no` / `set_order_no` 填的号正是另记的那一个时把那一行删掉（一个号不在两处）。导入任务单比的是全部号。

**待录入单一份已制合同一行（`bll/erp_entry.py`）**：老的 `erp-entry` 那一行照旧在、**照旧是老版本唯一认的那一行**，永远归这个文件夹里第一份拿到 JX 的
已制合同；别的各一行 `erp-entry:<files.id>`；每一行记 `final_id`（老版本整份重拼、不带它，没有的照 `source_file` 与已制合同的文件名认，恰好一份对得上才算）。
**不在一行里放一张表**——老版本 `save` 整份重拼，表里别的几份会被悄悄扔掉。护住老版本的一条：只要有一份在 ERP 里有了号、还没写回，老那一行就写着号或已录完。
`load / save / set_erp_state / mark_done / note_tasks / note_approval / status_of` 都收 `file_id`（不给 = 老口径）；`save(file_id=)` 只拦这一份自己录完了的
（`pushed_said`）与「文件夹上有认不出是哪一份录出来的号」（`unaccounted_numbers`，没 `numbered_ok` 抛 `erp_text.has_order_no`）；`mark_done` 文件夹没号填订单号、
有号另记（「订单号 X 也记在这一单上。」）。`file_states` / `attach_states`（`final_contract_rows` 每一行多 `erp_status` / `erp_nos` / `erp_waiting`）/ `finals_left`。
`push_for_order` / `approve_entry` 收 `file_id`；分几单录（五之十二）照旧，第一单经 `mark_done`、其余 `add_order_no`。返利明细把每一份的返利平方单价合起来。

**界面（`activity/erp_push_flow.py`、`activity/orders_activity.py`）**：
- 那一串按这一份走：这一份录完了说「「名字」已经录进 ERP 了（JX…），没有再录。」；文件夹上有认不出是哪一份录出来的号（人手填的、老版本录的、那一份已移出已制合同）
  读 ERP 之前问「这一单已有订单号 {号}，照样把「名字」录成一张新单？」，键「录成新单」（`erp_text.numbered_question` / `NUMBERED_OK`，`ConfirmDialog`），
  取消「没有录进 ERP。」，点了 `numbered_go` 才读 ERP、存的时候 `numbered_ok`；离屏看 `last_numbered`。录过一回调页面的 `after_erp_push`（资源页 `refresh`）。
  `_approve_args` 第 7 格是 `file_id`（老的六格照认）。
- 资源页文件夹那一行「录进 ERP」（`push_folder_to_erp`）：先现读 `file_states`，只列还没录完的（录完了审核没走完的也列）；一份直接录、几份问；都录过了
  `already_pushed(那几个号)`。原先「有订单号就不录」那一道拿掉了（换成那一串里的问句）。明言AI 不给 `file_id` 用唯一一份还没录的（`_erp_open`），
  `get_order` 多一行「已制合同：#编号 名字（录进 ERP：JX… / 录到一半：JX… / 没录进 ERP）」。
- 放进已制合同之后接着录（订单助手）：文件夹上的号都认得出是「已制合同」里哪一份录出来的才自己弹（`_assist_push_after_final`）；有人手填的号照旧不自己弹。
  订单助手的 `FolderFacts.finals_left` 由资源页照「已制合同」那几行数（文件还没读出来交 -1，照原先那条判）；卡片上的订单号写全部号。
- 检索栏订单号名册收另记的号（`_index_data` 多一条查询，`all_orders` 给了照 `order_nos_extra`）：填另记的那个号一样锁得住那一单。

**「订单号」那一窗**（`ui/widgets/order_numbers_dialog.py`，资源页「填订单号 / 改订单号」两处入口都弹它）：两列「用作 | 号」，第一行「订单号」、后面「另记」；
「加一个号」「删掉选中的号」「设为订单号」（挪到最上面）「取消」「确定」；确定之前 `numbers_problem` 核一遍、原因写窗底不关窗；整组交 `set_order_numbers`。
字在 `bll/store/folder_actions.py`（`ORDER_NOS_COLUMNS` / `ORDER_NO_*`），表格 `keep_rows`。`rename_order(单, 一串)` 整组换、给字串照旧 `set_order_no`；
检索栏锁着的那个号整组换完还在就照留。网页版 `POST /api/resources/orders/{单}/order_nos`（老的 `/order_no` 照留），列文件夹、进文件夹交 `order_nos`，
那一窗是 `dialogs.askList`（`GlobalDialogs.vue` 一行一格）。明言AI `order_rename` 多 `new_nos`（全部号，第一个当订单号；空表 = 都清掉）。

**明细分单（第 6 条，`bll/erp_api/order_push.py`、`ui/widgets/erp_push_dialog.py`）**：`SPLIT_MODES` = sheet（「按工作表分」，键照旧 `group` = 工作表名，
**只改名字**）/ floor（「按楼层编号分」：`floor_prefix` 去掉编号后面的记号、末尾那一段号与紧挨的分隔符，分隔符在本厂资料 `erp.floor_split_seps`，代码 `settings.DEFAULTS`
同值）/ product / one；`pick_into_part`：勾着的行放进「最大那一单 + 1」再照先后重编 1..n（`_renumber`），一单的明细全被勾走时那一单的手填附加费跟过去。
勾选框画在「订序」那一格（`LINE_PICK_COL = 0`，别的列下标不动），勾着哪几行不存；分了几单时明细上面一行「第 1 单 12 行、第 2 单 8 行」（`erp_text.parts_line`）。

**复核修的（同日，别退回去）**：
- **存进哪一行与窗里摆的同一份**（`erp_entry._slot` 跟 `_resolve` 一个先后）：这一份自己那一行在就用它（只有老那一行还空着、它自己这一行也还没号时才占老那一行）；
  原先先认老那一行，混用新老版本时（新版本先存了 A、B，老版本把老那一行盖成别的一份合同录到一半、名字对不上任何一份）A 再录，窗里没摆「接着录」，
  存的时候却接着录了那张别人录到一半的 JX。`test_a_contract_with_its_own_row_never_resumes_a_number_the_window_did_not_show`。
- **「录成新单？」「接着审核？」排在取件读文件之前**（`OrdersActivity._erp_push_gate`，`_erp_push_final` 进门就问；`ErpPushFlow.ask_new_order` / `resume_approval`）：
  扫描件读一次要问视觉模型、还要逐行核对明细，原先这一问排在后头，点取消前面的都白做；接着审核用不上那份合同，不取不读。点了「录成新单」入口接着取件读、
  `start(numbered_ok=True)` 不再问；`_read_erp` 里那一问照旧兜底。
- **整组换订单号带着打开那一窗时的号**（`set_order_numbers(expected=)`）：库里现在的不一样（窗开着时录进 ERP 另记了一个、别的电脑改过）就不改、说
  「这一单的订单号刚被改过，现在是「…」，没有改。」（`numbers_changed_said`）；网页版打开之前 `GET …/order_nos` 现读、整组换交 `before`。
- **明言AI `order_rename` 的 `new_no` 那张卡照执行之后的样子写**：这个文件夹另记着号时「现在的订单号」摆全部号；清掉订单号写「…，原先另记的「B」改作订单号」（标题「改订单号」）。
- `order_ops` 里唯一一句删除收进 `_forget_extra_rows`（只拿掉这一单自己另记号的记账行），`tests/test_ai_no_delete.py` 只放行它。

**没做的**：插件服务 `directOrder` / `fillOrderNo` 只认 `orders.order_no`（插件已弃用）；网页版没有直连 ERP（不用问那一句）；车间按订单号同步任务单用 `find_order`、
另记的号也认；**没在真 ERP 上录过第二份已制合同**。测试 `tests/test_order_numbers_1212.py`、`test_erp_many_finals_1212.py`、`test_erp_split_groups_1212.py`、
`test_erp_multi_jx_ui_1212.py`、`test_order_numbers_dialog_1212.py`、`test_web_order_numbers_1212.py`、`test_visible_entry_points_1119.py` 两条改过的。

## 五之十七、2026-12-13：产品名称写成 ERP 的写法、项目随时能新建、ERP 里删了的单清掉

用户：「在已制合同录入erp的时候系统并没有把产品名称自动翻译成正确录入格式。以及在录入erp界面的项目里面无法新建项目。以及在erp里删除了订单以后
订单文件夹的订单号和录入状态都没刷新。」没问用户、按这几条定的（交付时说了）：改写照转合同那一套、不另写；项目一格只要有客户就能新建、名字能写；
ERP 里查不到、或号被重发给别的单的才算删了，连不上 ERP 一个字不改。

**产品名称（`order_push._Namer`、新 `bll/erp_api/product_name.py`）**：先旗滨代号（`terms.erp_name`，12-08）；原写法 ERP 里对得上、或人挑过记住了的照用原写法；
别的照转合同那一份写成 ERP 的写法（`sheet_facts.canonical_config` + `source_marks`，本厂缺省与「产品名称的本厂写法」照这家厂「AI 规矩」里的程序规则，
`product_name.program_rules` 只读本机快照、取不到只照通用那几样）。**照合同加工要求添了「(结)」「(透明)」「暖边」的那一份只在 ERP 里一字有这个产品时才用**，
不然用只换写法的那一份；**有一层认不出**（`sheet_facts.letters_known`：去掉认得的字母之后还剩英文字母，「6C」「(C)G」这类各家记法）**又不在 ERP 清单里的整串不改**。
改写过的原写法放进 `code`（录单窗「合同上的产品」、返利照它记），按本厂缺省补了什么记在这一行的 `spelled`、明细表产品那一格的悬停里摆。
`_stale_and_unmatched`（清单要不要重取）用同一个 `_Namer`。

**新建项目（`order_push.Plan.new_project_wanted`、`ui/widgets/erp_push_dialog.py`）**：原先下拉里只在合同写了项目名、而客户名下没有这个名字时才摆「新建项目「名」」，
名字也改不了。现在只要挑了客户，下拉里永远有「新建项目」（`erp_text.NEW_PROJECT`），旁边一格写名字（`erpPushNewProjectName`，合同上的项目名客户名下没有时预填）；
新客户时那一格就是它第一个项目的名字。挑了新建、名字空着：`problems()` 多「新建项目没填名称」、不录。挑别的项目、挑带项目的合同、换客户都把「要新建」清掉。

**ERP 里删了的单（新 `bll/erp_api/gone.py`、`erp_entry.recorded_orders / numbered_rows / forget_numbers`、新 `activity/erp_gone_check.py`）**：
- `gone.find_gone`：待录入单那一行记着的每一张单（录完的照 `erp` / `erp.parts`，录到一半的照 `erp_state` 与它的 `parts`）按号查 `/SellOrder/List?DJNo=`；
  **查不到 = 删了**；查到而单据 ID 对不上 = 号被 ERP 重发给了别的单，也算删了；记账没 ID 的照客户编号认，两样都没有的当还在。ERP 没答成抛 `ErpError`、一个字不改。
- `erp_entry.forget_numbers`：这一行录过的单全没了退回「待录入」（录完的那几格拿掉；录到一半的只拿每一单自己那几格，新建的客户、销售合同留着，接着录不另建）；
  分几单录的只没了几张：从 parts 里拿掉、订单号换成剩下的第一张、生产任务单里属于它们的去掉；拿掉什么记 `erp_gone`。
- `gone.forget`：文件夹上的这几个号整组换掉（`order_ops.set_order_numbers(expected=, note=GONE_NOTE)`，变更日志那一格写「ERP 里这张单已经删了」）；
  人手填的、别的已制合同录出来的号不动。那一句「ERP 里已经没有 JX… 这张单了，订单号与录入状态已清掉。」（号被重发的接「（这个号现在是 ERP 里的另一张单）」）。
- 什么时候核：**进文件夹**（`_fill_final` 摆「已制合同」那一下 `erp_gone_check.schedule`：有一份记着 ERP 单号、本厂资料有 ERP 地址、存了 ERP 账号、离上一次核过
  `erp.gone_check_minutes` 分钟，本厂资料缺省 10、0 = 进文件夹不核）在后台核，清掉了页面还开着这一单就重列、提示条说那一句，没核成只进运行记录；
  **点「录进 ERP」**：那一份记着录过（录完 / 审核没走完，`_erp_push_gate`）、文件夹那一行一份都不用录了（`push_folder_to_erp`）、明言AI `erp_push` 几份都录过，
  先核一次（提示条「正在核 ERP 里的单还在不在」），清掉了接着录；`ErpPushFlow._read_erp` 读 ERP 之前也核一次（同一个会话，清掉了那一句接在窗前面说）。
  后台活一律 `upload_tasks.run_task`；测试与自检 `erp_gone_check.AUTO = False`。

**品种字样写在钢化程度前面的**（「6Low-E+12A+6中空钢化玻璃（色号：灰）」，统一拆层器 2026-12-13 认了）：改写照 `sheet_facts._category_cut` 写成
「6mmLow-E钢化+12A+6mm钢化」，后面括着的色号整理留着、对 ERP 产品时拿掉（`product_name.spelled` 用 `sheet_facts.category_note`）。

**没做的**：真 ERP 上没删过单试；网页版没有直连 ERP；ERP 里只反审没删的单照旧算还在（号没变、单还在）。测试 `tests/test_erp_fixes_1213.py`、`test_erp_masterdata.py` 一条改过的。

## 五之十八、2026-12-13 第二笔：录进 ERP 的信息一律整理成 ERP 的格式，定不了的在订单助手卡上一题一题问

用户：「其实不止是产品名称的问题，所有的信息都要整理成可以直接进入erp的格式，不然录入erp的路永远不是畅通的，用户体验永远差。如果有很多不清楚
不明白的地方直接通过ai窗口问用户就行了。」拍板两条（问过，别再问）：**一题一题答完，卡上最后一题直接录**（摆这一单要录的摘要，点「录进 ERP」
在后台录、不再弹窗；另一项「打开录进 ERP 窗」照旧）；**资源页那颗「录进 ERP」遇到要问的也转到明言AI 里问**（所有入口同一条路）。

**程序整理得了的不问**（都在 `order_push.make_plan` 里做完，录单窗与卡上同一份）：
- 产品名称写成 ERP 的写法（五之十七那一条，`product_name`）；
- 包装方式、运输方式：本厂资料的对照表认不出时，拿合同那一句与 ERP 自己那两份下拉比（`order_push.pick_option`：归一后相等，或恰好一项互相包含、
  不短于两个字；都不对上空着，交给卡上问）——`_pack_of` 与 `_derive` 的运输方式都先过它；
- 交货日期：写的是日子照日子，写的是「7天」「工期 15 天」照订单日期往后数（`order_push._delivery`，认天数借收件箱 `delivery_days.days_in`），
  读到 ERP 那两份下拉之后 `_derive` 再跑一次；
- 新客户那几格（省市、物流区域、业务员、联系人电话）从录单窗搬进 bll（`order_push.begin_new_customer`），录单窗与卡上同一份猜法；
  区县一层一层读（`region_children`，按上一级缓存），业务员候选（`salesman_suggestions`）只推荐名字互相包含的唯一一个。

**问人**（判据与题在新 `bll/order_assist/erp_ask.py`，字在 `bll/order_assist/text.py` 的 ERP 那一段）：
- `ErpPushFlow._open` 原先读完 ERP 就弹窗，现在先交给发起那一页的 `erp_ask_handler`（订单助手控制器 `take_erp_ask`）：订单助手用得了、
  页面开着的正是这一单的文件夹、右边 AI 栏打得开、对话换得到这一单的订单助手——收下、卡上问；有一样不成照旧弹窗（会话留给弹窗用）。
  卡上那句「已读完 ERP：有 N 项要定。」写在 AI 栏提示条上。
- 题照录单窗的先后：客户 → 新客户那几格 → 业务员 → 项目 → 产品（要新建的逐层挑）→ 单价 → 销售合同（含合同行、提成点、返利）→ 包装、运输方式、
  交货日期、送货地址 → 附加计费 → 工序 → 最后一题。合同上写着的那一格摆在题下面一行灰字（「合同上写的：…」）。
- 推荐最多一个、只给程序核过的；「其他」写的字要对得上 ERP 里的一项（对不上「ERP 里没有「X」。」、什么都不改），数要是数，交货日期要是日子或天数；
  项目、包装写一个 ERP 里没有的名字 = 新建。答一题在后台改那一份 plan（`erp_ask.apply` 照录单窗那几个 `choose_* / set_*`，要读 ERP 的用同一个会话），
  改成了记一行「订单助手：客户：嘉林」进对话。
- 最后一题「录进 ERP？」：能录时摆摘要（客户、项目、明细几行几片、审到几级），点「录进 ERP」交给 `ErpPushFlow.push_ask`（存待录入单、录、审，
  同窗里那一下）；还有录不了的摆原因，只给「打开录进 ERP 窗」。审核前那句提醒（账款余额不足）照旧问。
- 读完等人答的那一份按单记在进程里，30 分钟没人动作废、关掉会话（`STALE_MINUTES`）；`card.build` 在有这一份或正在读 ERP 时算这一单要摆卡
  （录过的单 stage 是已录入，原先卡会藏起来）。
- 网页版没有直连 ERP，这一段没有网页版。

**别退回去的**：判据只在 `order_push`（整理）与 `erp_ask`（问），录单窗与卡上不各写一份；卡上答一题绝不在界面线程上读 ERP；
程序猜不准的（客户、业务员、产品）只推荐、不替人选。

**没做的**：真 ERP 上没试过；卡上的产品逐层挑只摆名字（录单窗那张对照表在「打开录进 ERP 窗」里）。测试 `tests/test_erp_ask_1213.py`、
`tests/test_erp_ask_offscreen_1213.py`（离屏真点：「其他」写客户与天数、点「录进 ERP」录进假 ERP、订单号写回）。

## 六、测试

`.venv\Scripts\python.exe -m pytest tests/test_erp_api.py tests/test_erp_contract_approve.py tests/test_erp_push_ui_offscreen.py tests/test_erp_entry.py tests/test_erp_web.py tests/test_erp_processes.py tests/test_erp_new_product.py tests/test_erp_new_product_layers_1204b.py tests/test_erp_datadict_1204.py tests/test_min_rows.py tests/test_erp_fixes_1213.py tests/test_erp_ask_1213.py tests/test_erp_ask_offscreen_1213.py -q`；
弹窗关 `tools/win7_dialog_sweep.py`（「整理页 录进 ERP（挑选窗）」）；插件 `cd D:\ERP拓展\erp-assistant-cloud-server && npm test`。
