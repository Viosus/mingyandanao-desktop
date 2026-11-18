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

## 二、ERP 那边怎么录一张单（2026-11-18 实测）

ERP 是 LKD 的 ASP.NET + ExtJS 5（前端应用命名空间 `XZ`，`/App/app.js`，类按需从 `/app/model|view|controller/*.js` 加载，
静态读得到——这一节的接口与字段都是读它的前端源码 + 现成订单得来的）。北京时间 2026-11-18 14:19 用那个账号在真 ERP 上
**建过一张测试单 JX261118007**（客户「样品」00031、内部试制、两行 6mm白玻、单价 0.01、备注「明言大脑接口测试，请勿生产」），
回读核对之后删掉（`/SellOrder/DelLine` + `/SellOrder/Delete`，回读都是 0 行）。审核那一串**还没在真 ERP 上试过**。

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
| 审核（第 2 期，没试） | `/SellOrder/SizeQR` → `/SellOrder/SopWipPass`（工艺确认，普通订单不过它不许审）→ `/SellOrder/AccountsCheck`、`/SellOrder/JudgeSoRepeat`、单价为 0 → `/BillOperate/SHItem` → `/BillOperate/BillPass` | |
| 产品 / 客户 / 项目 | `/BaseItemKind/List?Placed=T`、`/BaseItem/List?kind=<顶层>&often=-1&Placed=T`；`/Customer/List`（按 CTNo 查得到，按名称查不到，不带条件回全部 1889 家）；`/Project/List?ctno=` | 新建是 `/BaseItem/Add`（分层构造器）、`/Customer/Add`、`/Project/Add`（第 4 期） |

**三个差点用错的**：① 明细 `ItemID` 是产品表的 **`ItemID`**，不是 `FID`（两个数都在产品表里，6mm白玻 FID 196 / ItemID 186）；
② **`Length` = 宽、`Width` = 高**（ERP 编辑表格列头 Length =「宽(弧长)」、Width =「高」；samples 里 ERP 打的生产任务单 DB-BL14
「宽 1484 高 2567」在 ERP 里正是 Length 1484 / Width 2567）；③ 加工要求 `QltyMem` 段与段之间用 `&`（真订单都这样）。
扩展 1.4.0 的 `LINE_MAP` 与服务端 `lib/order_check.js` 原先都把宽高认反了（11-02 拿 10-24「长是指高」套 ERP 的英文字段名），
2026-11-17 在 `D:\ERP拓展` 里改了（`npm test` 85 / 85），**还没部署 / 没发扩展 1.4.1**。

真订单表头的取值（锦绣前程，2026-11-18 拿 35 张真单对过）：SoType `001` 普通订单 / `002` 内部试制、SoType2 `内销`、OursNo `01`、
Needinv 1（散户 0）、MinMJ 0.5（结算面积每片不足 0.5 按 0.5）；PackType 15 种（不需包装 23 张、标准木箱 8 张…）、FHType 送货 / 自提 / 工厂装柜。
这些是厂里自己的码，写在本厂资料 `company.yaml` 的 `erp:` 段（`order_defaults` / `delivery_fh` / `pack_types` / `pack_type_other` / `by_category`），
代码与随包模板都不写；锦绣前程那份 2026-11-18 写在服务器上（《账号系统上线_管理员落地》7.13）。
**几格随 ERP 客户档案、不由配置给**（`order_push._derive` / `header_payload`）：统计分类 StatisticsType = 客户档案的 FCat（33 / 35 一样）；
业务员 BizOpName 先取单据上的「业务经理」，没写取客户档案的 BPName，都没有不录——ERP 单上的业务员是销售、不是录单的人（35 张里 0 张一样）；
送货地址 DlyAddr 取包装那一行「送至…」；包装方式照包装那一行逗号前面那一截查 `pack_types`，查不到用 `pack_type_other`；
运输方式先认合同上勾的提货方式、再认包装那一行逗号后面的说法，都认不出空着（ERP 前端模型缺省「自提」，不让它替人选）。
**合同户**（客户档案 IsHT = T，1889 家里 85 家，比对组 9 家里 4 家）：ERP 要这一单先关联它的**销售合同**（TransNo = S 号，35 张真单里 31 张有），
程序还建不了销售合同，`problems()` 拦下说一句——这是下一步最大的一块。

## 三、代码

| 文件 | 做什么 |
|---|---|
| `session.py` | `ErpSession`：登录、cookie、过期重登一次、只认本厂资料那个 https 主机、`trust_env=False`、不跟跳转；`get_json` / `post_form` / `post_json` / `get_text`；ERP 说 `success:false` 照原话抛 `ErpError(code="refused")`；`open_session()` 按本厂地址 + 本机记着的账号开；`block_network`（conftest 会话级） |
| `account.py` | DPAPI 存取员工自己的 ERP 账号：`<data_root>/erp_web/<我们的登录账号>/erp_account.dat`，记着 ERP 主机（换了主机不认） |
| `settings.py` | `order_settings()`：`erp:` 段与代码缺省（menu_code 2502、order_prefix、requirements_join `&`、order_defaults、delivery_fh、catalog_hours） |
| `catalog.py` | 产品、客户整份缓存 `<data_root>/cache/erp/<主机>/`；`customer_by_no`；`projects` |
| `match.py` | 名称归一（NFKC、大小写、去空白、L0W→low）后逐字相等、恰好一个才算对上；否则候选；人挑过的记 `form_drafts(form_key="erp-map:<种类>:<sha1 前 16>")` |
| `order_push.py` | `make_plan`（逐格对上、`problems()`）→ `choose_*`（人挑）→ `execute`（取号、查重、表头、明细、逐格、回读核对）→ `push_for_order`（接着上一次的号录、记账、写回 JX） |

`bll/erp_entry.py` 多了 `load` / `set_erp_state`（JX 号一拿到就记进 `erp_state`，状态记成 filled——插件把认不出的状态当 pending 摆，所以不新造状态）/
`mark_done`（`order_ops.fill_order_no` 写回订单号，同插件那条口径）。本厂资料下发校验 `company_provision._erp_problem`。

## 四、别退回去的

1. 只走浏览器那套登录表单（isclient=0），不模仿 LKD 客户端签名；口令只在本人电脑上（DPAPI），不进日志、异常、结果。
2. 一个数不编：产品 / 客户 / 项目对不上、宽高数量交货日期缺了，`problems()` 有一条就不录；面积金额以 ERP 算的为准，和合同合计不一样两个数都说。
3. 一张合同只建一张 ERP 单：JX 号在建表头之前就记账；再录时 ERP 里有这张单就接着录（先删它已有的明细再整份重录），没有才另取号；审核过的单不动。
4. 回读对上（行数、每行楼层编号 / 宽 / 高 / 数量 / 单价 / 产品）才写回 JX。
5. 表头字段表每次现读 ERP 前端模型脚本（ERP 升级加了字段也跟得上），读不出就不录。
6. 测试、自检零联网；用例只用假 ERP。

## 五、还没做的（分期）

- 第 1 期剩下的界面接入：设置页「ERP 账号」、整理页右键「录进 ERP…」+ 挑选窗 `ui/widgets/erp_push_dialog.py`、后台任务与底栏进度、
  `main._isolate_db_for_selftest` 里断网——2026-11-17 那几份文件别的会话正改着，等它们提交再接（`tests/test_no_dead_code.py` 的 `RESERVED` 里登着这几个入口）。
- **合同户的销售合同**：ERP「销售合同」那一张（S 号）怎么建还没探；建不了之前合同户一律不录（`problems()`）。
- 第 2 期审核那一串（先在真 ERP 上用测试单探，审核过的单可能删不掉，要用户点头）。
- 第 3 期资源页「已制合同」、明言AI 两个入口；第 4 期新建产品 / 客户 / 项目；第 5 期附加计费 `/SellOrder/AddFJFee`、扩展收口（侧栏不再摆「录进 ERP」）、部署插件改动。
- 网页版：服务端要按人存 ERP 口令，另拍板。
- 登录页提醒「ERP 租的阿里云服务器服务费已逾期，超期 10 天回收」——2026-11-18 告诉了用户。

## 六、测试

`.venv\Scripts\python.exe -m pytest tests/test_erp_api.py tests/test_erp_entry.py tests/test_erp_web.py -q`；插件 `cd D:\ERP拓展\erp-assistant-cloud-server && npm test`。
