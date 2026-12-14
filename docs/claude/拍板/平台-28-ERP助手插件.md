# 拍板留档 · 28-ERP助手插件

从 CLAUDE.md 原文逐字搬来（2026-12-13），按原先后排；每段前面的注释标着它在原 CLAUDE.md 的行号。
这是查证用的原文，不必通读：改某个功能之前按关键词 grep，看有没有拍过板、踩过坑。现行做法以代码与代码地图 `../平台/28-ERP助手插件.md` 为准。
以后这一块再有拍板，按日期追加在本文件末尾（写日期、用户原话、别退回去的几条）。

<!-- 原 CLAUDE.md 第 5453-5461 行 -->
- **ERP 助手插件（浏览器扩展 + 插件服务）2026-12-08 起已在全部电脑上卸载弃用**（用户原话「插件现在已经在全部的电脑上卸载弃用了，写进配置文件。」）。
  新功能不再跟插件那一侧（不改 `D:\ERP拓展`、不部署 8790 / 8791、不再发扩展更新包）；录进 ERP 走电脑版直连（`bll/erp_api/`）。下面几条插件的留档只剩历史意义；
  **2026-12-09 用户「插件相关的代码可以删除了」，电脑版里给插件用的几处删了**：扩展代为更新（`bll/update/erp_extension.py`、
  `activity/update_controller._ExtWorker`、`tools/publish_erp_extension.py`、关于页「ERP 助手扩展」那一行）、侧栏「ERP」起 Edge 时的
  `--load-extension`、整理页给插件存待录入单那一路（「转出来的文件」下面那颗「录入 ERP」、右键「录入 ERP…」、网页版
  `POST format/products/{id}/erp`；`erp_entry.draft_from_form / summary_lines / layout_ok` 跟着删，`draft_from_form` 挪进 `tests/erp_drafts.py`
  给 ERP 直连录入的用例造草稿）。**留着的**：功能键 `format.erp_entry`（它也管资源页直连录 ERP 那颗键）、`bll/erp_entry` 存待录入单与记进度
  （直连录 ERP、订单助手读它）、读历史数据的几处（`folder_people` 认插件记的 actor、`blobs` / `oss` 认插件写的文件行与对象键、
  `customers` 的 `lkd_xlsx` 来源名、`oss.example.yaml` 的 `fetch_hosts`）。删掉的名字登在 `tests/test_wave5_dead_code_gone.py`。

<!-- 原 CLAUDE.md 第 5462-5498 行 -->
- **ERP 助手插件改成明之言账号登录、资料挂 JX、电脑版出待录入单给它录进 ERP（2026-10-23～24 用户：「我在d盘中放了ERP拓展的源代码。
  评估一下现在该如何改进此应用，并且把所有的erp连接信息写成md文件放进docs里。最后评估可不可以用ai直接把合同录入erp」；
  「录进erp的时候其实没有单据，erp自己会出一个jx号。插件的资料挂在JX」）**。源码在 `D:\ERP拓展`（不是 git；与服务器部署的一版逐文件比过，
  只差 10-19 那版「不建空文件夹」补丁，10-24 已并回源码）。连接信息与密钥位置在 `docs/连接信息_ERP与插件_20261023.md`（gitignore）；
  代码地图 `docs/claude/平台/28-ERP助手插件.md`。**用户拍板四条（问过，别再问）**：老的按合同（S 号）建的文件夹「能定的自动改，
  其余等人指定」（只绑一张 JX 的写上订单号，其余原样留着、订单号「未提供」；10-24 对公司库只读试跑：插件建的 115 个文件夹，
  会改 62 个 = 60 个 S 文件夹 + 2 个 JX 文件夹，不动 53 个 = 32 个没绑 + 21 个绑了几张）；录入 ERP **从电脑版转出合同后发起**；
  插件**先只填、人在 ERP 里点保存**；插件登录**改用明之言账号**。
  **AI 直接录 ERP 的评估结论**：能做、分两步——ERP 新建订单窗口的字段名、明细 grid 的列名、保存的 URL 现在都不知道（油猴脚本只建过合同表头），
  所以第一步是只读探针（扩展新能力 `erp.form.describe` + 服务器 `/api/erp-probe` 落 JSON，侧栏 admin 的「导出 ERP 表单结构」），
  管理员在 ERP 里手录一张再点它、拿结果定映射；第二步才填明细。**绝不模仿 LKD 客户端的签名、绝不替人点保存**。
  **做了的**：① 服务器 `server.js` 1.3.0：`POST /extension/mzy-login`（转发同一台 ECS 的 glassauth，gls1 的 `s` 要等于
  `ERP_ASSISTANT_SERVER_ID`，admin 才有后台权限），**`/extension/erp-login` 删了**（只看三个请求头就发 30 天全权限令牌，能伪造）；
  `directOrder` 先按 `order_no` 找、只给订单键建单（撞唯一索引就用已有那一单——电脑版建的 JX 文件夹与插件的从此是同一个）、
  老 JX 文件夹第一次被找到时顺手填号；上传只收订单键（合同页 400「资料只挂在加工销售订单上」）；绑定只记 JX ↔ S 对照、不建合同单不挪文件；
  `/api/erp-entries`（列）、`PUT …/:id/filled`、`PUT …/:id/done {orderNo}`（写回 `erpf_orders.order_no`：规范化、查重含老列、镜像进空着 / LS 的
  `contract_no`、记 `set_order_no`——**与 `order_ops.fill_order_no` 同一口径、SQL 另写了一遍，改一边要改两边**）；新 lib：`erp_ref` / `gls1`
  （只解不验签）/ `mzy_auth` / `erp_entries`，`npm test` 12 条。② 侧栏：登录表单账号 / 密码、`entityRef()` 订单页恒订单键、合同页只列不传、
  新页签「待录入」（填表头 = 现有 `erp.form.fill` 五格、明细人照着录、「录完了，写回订单号」）、admin「导出 ERP 表单结构」。
  ③ 扩展 1.1.0：`capability.js` 加 `erp.form.describe`，`adapters/lkderp.js` 的 `describeForm` + `Ext.Ajax.request` 钩子只记 URL 与参数**键名**。
  ④ 电脑版：`bll/erp_entry.py`（`form_drafts(form_key="erp-entry")` 零 DDL，一单一条，值原样一个数不编，`customer_no` 只从本机客户资料查）；
  整理页「转出来的文件」右键「录入 ERP…」（只给合同 / 订单版式填出来的那几份；`ConfirmDialog` 回显原值、点了才存——铁律 2）；
  `tools/erp_assistant_folders_to_jx.py --list / --dry-run / --apply`。测试 `tests/test_erp_entry.py`、Win7 弹窗关 `erp_entry_case`。
  **别退回去的**：插件不点保存、不审核；口令只经一次请求交 glassauth、不落盘不记日志；`FORM_KEY` 两边逐字相同（测试钉着）。
  **部署（2026-10-25 北京时间 10:07，用户「部署你来搞定」）**：8791 开发实例（扩展实际连的那一个）→ `releases/20261025100656`，env 加
  `GLASSAUTH_URL` / `ERP_ASSISTANT_SERVER_ID=jxqc` / `ERP_ASSISTANT_PROBE_DIR`（备份 `.20261024-before-1.3.0.bak`），`/health` 1.3.0；
  真账号 czzhy 登录验过（member pro；后台入口与「导出 ERP 表单结构」要 admin = czzyf）。**8790 没动**（1.1.9，env 没有后台口令、没有转格式项，
  扩展不连它；升它要另配这些）。老 `erp-login` 发的令牌服务端一律作废（`extensionSessionData` 对 source likada-erp 回 null），人重登一次。
  **验证时列了一次 JX260713009 的文件夹，`directOrder` 顺手给编号 410 那一单补了 `order_no`**（更改记录 #947，设计内行为，不是事故）。
  **插件以后从 `D:\ERP拓展` 部署不会再冲掉 10-19 补丁**（补丁在源码里）；记录在连接信息 md 3.8。
  **迁移已跑（2026-10-25，用户「可以迁移」）**：先 `--dry-run`（115 个：会改 61、不动 54——比 10-24 少一个，410 那单前一天验证时已补号），
  再 `--apply`：改成 61、没改成 0，每单 1～N 份文件改挂订单键；跑完 `--dry-run` 回「会改 0 个」。逐单输出留在
  `D:\明言大脑电脑版_data\logs\erp_assistant_folders_to_jx_20261025.log`，库里是更改记录 `set_order_no`（note 带 `erp_assistant_folders_to_jx`）。
  剩下 53 个（32 没绑、21 绑了几张）订单号「未提供」，等人在资源页填；跑完只读核过：115 个里 62 有号 / 53 空、实体键与文件的 `entity_ref`
  跟号一致、全库没有重号。
  **没做、要用户在场的**：扩展 1.1.0 要各人在浏览器扩展页重新加载解压目录（只有 admin 的探针键依赖它）；
  填明细（等探针）；8790 / 8791 正式与测试分家。

<!-- 原 CLAUDE.md 第 5499-5519 行 -->
- **ERP 助手插件同步 ERP 客户资料、打开订单时自动关联客户（2026-10-26 用户：「那么在拓展上加上这个功能吧，这样员工就可以不手工录入
  客户信息或者关联订单和客户了。」）**。服务 1.4.0（`lib/erp_customers.js`）+ 扩展 1.2.0（适配器多一条只读端点 `customer.list` = ERP
  `/Customer/List`）+ 侧栏新页签「客户」；代码地图 `docs/claude/平台/28-ERP助手插件.md` 三之二。电脑版只改了 `customers.SOURCE_ZH`
  里 `lkd_xlsx` 的叫法（「ERP 客户资料」，码不换）。没问用户、按这几条定的：**口径照电脑版「导入客户资料表」**（按 ERP 编号认、再按名称认、
  只补空格、占位电话不写、简称进别名、来源 `lkd_xlsx`）；**先算清单（一个字不写）、人点「同步到电脑版」才写**，每批 200 家一个事务；
  订单关联只在电脑版那一单客户空着时写、写着别的不改，没有这一单的文件夹不建（10-19）。**别退回去的**：① 名称比较照共库排序规则
  （不分大小写全半角，JS 里 `nameKey`），撞名称唯一索引重读那一行补空格；② **只改了 `profile_json` 的不刷 `updated_at`**——明言大脑双端同步
  靠它认人改过没有；③ 写库与清单同一份对法：先不加锁读全部档案照清单那样对、再按 id 锁对上的那几行（只拿 `name IN` 锁回来的对，
  NO PAD 的共库上多一个空格就另建一份）；同一批两条对上同一行的后一条跳过，清单交回的跳过序号侧栏分批前先去掉；
  ④ 同名档案记着另一个编号的跳过、说出来（订单关联交了 ERP 资料之后再找到的那一行也过这一道）；**侧栏只认这一单的 ERP 数据**
  （`currentErp()`、`refreshBusiness` 一趟一个代次——复核逮到的阻断级：切单时上一单的表头晚到，被拿去给下一单关联客户）；
  ⑤ 同一笔把补元数据（`PUT …/metadata`）改成只补空格（原先会冲掉电脑版人改过的客户名 / 项目名）。
  **查重：缩写与别称**（同日用户「1700家客户极有可能和现有的客户有重叠，注意查重，注意缩写和别称」）：按先后 ERP 编号 → ERP 名称 = 档案名称
  → ERP 名称 / 简称 = 某份档案的简称或别名（逐字，只对上一份才算）→ 按核心字（`lib/name_match.js`，照电脑版 `customer_match.py` 逐句搬、
  地名表 `lib/cn_names.json` 从电脑版生成）对得上还没记 ERP 编号的档案的，进清单「可能是同一家」，侧栏逐条选 未定 / 就是「X」/ 新建一份。
  ⑥ **缩写只摆候选、由人认，绝不自动并**（「烟台国晶」对上过「石家庄晶玻」）；未定的一个字不写、下次读还问；记着 ERP 编号的、测试名的档案不当候选；
  ERP 自己里面的近似重复（56 组，「北京刘金刚 / 廊坊刘金刚」）不并、一个编号一份档案。**只读试跑**（135 家档案 × 09-04 导出的 ERP 1836 家，
  本机快照、没写库）：会新建 1717、补格子 116、可能是同一家 3（都指向「淄博鑫盛玻璃」，多半选新建）、冲突 0、跳过 0。
  **已部署**（2026-10-27 北京时间 09:50）：8791 → `releases/20261027095015`，回滚 `20261025100656`；8790 没动。
  **没做、要用户在场的**：真同步一次（员工在侧栏点，写公司库）、扩展 1.2.0 各人重新加载；真 ERP 上 `/Customer/List` 认不认
  `page=-1` 与 `CTNo` 过滤没验（两种都兜着）、真浏览器没跑过。Node 测试全套 37 条过（`test/erp_customers.test.js`、`test/name_match.test.js`）。

<!-- 原 CLAUDE.md 第 5536-5556 行 -->
- **待录入单由 ERP 助手扩展自动录进 ERP：开新建加工销售订单窗口、填表头与明细、点保存、认出 JX 写回（2026-11-02 用户：「需要做一个自动在erp里面
  制作销售订单的功能，此功能需要对erp的拓展进行加工。」）**。代码地图 `docs/claude/平台/28-ERP助手插件.md` 三之四。**拍板三条（问过，别再问）**：
  **扩展点保存、录完自动写回 JX**（侧栏先摆确认卡，人点了才填并保存；**取代 10-24「插件先只填、人在 ERP 里点保存」**）；**一次发版、运行时自己找格子**
  ——ERP 新建订单窗口的字段名、明细列名、保存接口至今没人探过（服务器探针目录一直空着，我们没有 ERP 账号），所以扩展按两张候选名表在打开的窗口里找、
  找不到的如实列出，窗口结构（去值）每次自动交回服务器，第一位员工跑过就拿它校准；入口照旧是整理页右键「录入 ERP…」。
  扩展 1.4.0（`adapters/lkderp.js` 的 `prepareOrderEntry` / `createOrder` / `orderJobStatus`，`capability.js` 三条 `erp.order.*`）、服务（`lib/erp_entries.js`、
  新 `lib/erp_probe.js`、`server.js` 两处调用）、侧栏「待录入」那一块。**别退回去的**：① 能写哪些字段 / 列的白名单在扩展里（`HEADER_MAP` / `LINE_MAP`），
  侧栏与服务器只交值；`planHash` 锁住「人确认的就是扩展算出来的」；已有单的编辑窗拒写；ERP 自己弹的 yes/no 框不代点；不审核；
  ② 一个数不编：客户 / 产品在 ERP 的选择框里找不到就空着报（不挑相近的）；面积金额 ERP 自己算得出就用 ERP 的；附加计费第一版不写进 ERP（费用表结构未知）；
  ③ 回读 `/SellOrder/List` 查到新单才写回 JX，查不到只留「录完了，写回订单号」给人核过手填；④ 这一单已经有订单号就不存待录入单、侧栏也不摆「录进 ERP」
  （再录就是 ERP 里两张单）；⑤ **扩展的测试放在服务目录**（`erp-assistant-cloud-server/test/lkderp_adapter.test.js` + `test/fixtures/fake_ext.js`，
  vm 沙箱装真适配器、假 ExtJS 4 / 6 两套）——发包工具把扩展目录下所有 .js 打进更新包。
  **电脑版这一半修了两处真毛病**：右键「录入 ERP…」**在真实使用里一直是灰的**（`_render_planned` 只在 render_plan 期间设 `_landing_plan`、finally 还原，
  `_add_product` 在那之后才读、恒是 None；现有测试手搓带 `erp` 的行盖住了）——现在 `any_export.render_plan` 把真印出去的那一份挂回 `plan.final_values / final_data`、
  页面按路径交给 `_add_product`，网页版同读；待录入单原先存的是人在缺漏确认窗补值**之前**的 `form.data`、数字写成「1200.0」、没有面积附加计费合计——
  现在存补过之后的、数字过 `numfmt.fmt_num`、业务员取单据上「业务经理」那一格（`bll/erp_entry.py`）。
  **服务 1.5.0 已于北京 2026-11-03 12:40 部署到 8791**（`releases/20261103124028`，三家一起：另一会话的「整理」页签、claude-54 的「关联云文件夹」、这一笔；
  回滚 `20261028204438`）；**扩展 1.4.0 北京 11-03 16:25 发了**（`tools/publish_erp_extension.py`，电脑版 1.8.0 及以上的机器一天内自动换上）；
  电脑版这一半随 1.12.1 发出（用户「该提交和发布的都去做就行」）。**真 ERP 第一次试要员工在场**，最没把握的三处：客户格是 combo 还是 LKD 自定义选择框；明细是行内编辑 grid 还是弹窗逐行录（后者加行那条路失效）；
  保存走不走 `Ext.Ajax`、回包带不带 DJNo。测试：插件 `npm test`（lkderp_adapter 21 条、erp_entries、erp_probe）；电脑版 `tests/test_erp_entry.py`。
  顺带补记：服务 1.4.2 / 扩展 1.3.1（10-28/29「合同页能上传、拖偏的文件交给侧栏」，`CHANGES-20261028.txt`）此前 CLAUDE.md 与代码地图都没跟。

