<!-- 代码地图 平台/28-ERP助手插件.md 瘦身前的全文（2026-12-13 逐字备份；以下逐字节同原文件）。现行地图在 ../../平台/28-ERP助手插件.md -->
# 28 · ERP 助手插件（LKD ERP 浏览器扩展 + 云端服务）与电脑版怎么接

> **2026-12-08 起全部电脑卸载弃用，2026-12-09 电脑版里给它用的代码删了**（扩展代为更新、Edge 带扩展启动、整理页给它存待录入单；
> 见 CLAUDE.md「ERP 助手插件（浏览器扩展 + 插件服务）2026-12-08 起已在全部电脑上卸载弃用」那条）。录进 ERP 走电脑版直连（31 号）。
> 这一份只剩历史；读历史数据的几处（认插件记的 actor、插件写的文件行与对象键）还在代码里。

> 代码地图，给下一个会话读。源码在 **`D:\ERP拓展`**（不是 git 仓库；2026-10-23 逐文件与服务器那一版比过，
> 10-24 起同步）。连接信息与密钥位置在 `docs/连接信息_ERP与插件_20261023.md`（gitignore）。
> 电脑版这边：`bll/erp_entry.py`、整理页右键「录入 ERP…」
> （老文件夹迁移脚本 10-25 跑完、2026-11-15 删了，见「老文件夹迁移」那一节）（10-26 客户同步只多改了 `bll/store/customers.SOURCE_ZH` 一格叫法，见三之二）；10-27 起电脑版**代为更新扩展**
> （`bll/update/erp_extension.py`、`tools/publish_erp_extension.py`、侧栏「ERP」键带 `--load-extension`，见三之三与代码地图 27 第七节）。
> 2026-11-02 起侧栏「待录入」**自动录进 ERP**（扩展 1.4.0 的 `erp.order.*`：开新建窗口、填表头与明细、点保存、认出 JX 写回），见三之四。
> **2026-11-18 更正宽高**：ERP 明细的 `Length` 是宽、`Width` 是高（编辑表格列头 + ERP 打的生产任务单核过），11-02 那一版扩展 `LINE_MAP` 与服务
> `lib/order_check.js` 都认反了；北京 11-18 21:27 部署服务（8791 `releases/20261118212711`）、21:29 发扩展 1.4.1。电脑版另有直连录入（代码地图 31），不经过扩展。
> **2026-11-18 22:38 侧栏自动「录进 ERP」收起来**（8791 `releases/20261118223759`）：服务端 env `ERP_ASSISTANT_AUTO_ENTER` 写 1 才摆，缺省不摆；
> `GET /api/erp-entries` 多交 `autoEnter`。电脑版直连录到一半的待录入单（`values_json.erp_state.djno`）侧栏只摆「电脑版直连录入的 ERP 单」，
> 不摆填表头 / 录进 ERP / 写回订单号（电脑版接着录同一张）；「填表头」的加工要求改用 & 连。
> 版本：服务 1.4.2（10-28/29「合同页能上传」）、1.5.0（北京 2026-11-03 12:40 部署到 8791 `releases/20261103124028`，三家一起：
> 侧栏「整理 / 核对 ERP 订单」、「关联云文件夹」、这一笔；回滚到 `20261028204438`）；扩展 1.3.1（10-29 发）→ 1.4.0（北京 2026-11-03 16:25 发，随电脑版 1.12.1）。

## 一、它是什么

员工在浏览器里开 LKD ERP（`https://bjjxqc.lkderp.com/`，ASP.NET + ExtJS），扩展（MV3，`erp-assistant-extension/`）
在页面右边挂一条侧栏（服务器上的 `/app`，`erp-assistant-cloud-server/iframe-web/`），侧栏通过扩展的「内核」读 ERP 当前单据、
把资料传到**与电脑版共用的公司库与私有桶**（`erpf_orders` / `erpf_files`）。云端是一个 Node 服务（`server.js`，只依赖 mysql2）。

| 层 | 文件 | 做什么 |
|---|---|---|
| 扩展 · 能力白名单 | `capability.js` | 侧栏能让内核做的事一条一条列死：`erp.context.get` / `erp.data.query` / **`erp.form.describe`**（10-24 加，只读）/ `erp.form.fill` / **`erp.order.prepare` / `erp.order.create` / `erp.order.status`**（11-02 自动制单）/ `browser.download` / `identity.get` |
| 扩展 · ERP 适配器 | `adapters/lkderp.js`（注进 ERP 页面的 MAIN world） | `getCurrentDocument`（ExtJS 里选中的订单 / 合同）、`query`（七条同源 AJAX）、`fillFields`（老扩展那条：只给五格 setValue、不保存）、**`describeForm`**（10-24：可见窗口的字段 / 明细列 / `XZ.model.SellOrder*` 模型 + `Ext.Ajax.request` 钩子只记 URL 与参数**键名**；11-02 多一个 `values:false` 去值、多回 `fingerprint`）、**`prepareOrderEntry` / `createOrder` / `orderJobStatus`**（11-02，见三之四） |
| 服务器 · 认证 | `server.js` `/extension/mzy-login`（10-24）→ `lib/mzy_auth.js` → 同一台 ECS 的 glassauth `127.0.0.1:8630` | **侧栏用明之言账号登录**；gls1 令牌里的 `s` 要等于 `ERP_ASSISTANT_SERVER_ID`（jxqc），admin 才有后台权限（`permissions ["*"]`）。原先的 `/extension/erp-login`（只看三个请求头就发 30 天全权限令牌）**删了** |
| 服务器 · 文件夹 | `directOrder` / `visibleOrderIds` / `lib/erp_ref.js` | **资料挂 JX 订单**（10-24）：订单键 `主机|公司|order|JX…` 先按 `order_no` 找、找不到再按老键；只给订单键建单；合同键（S）只认老文件夹、不建 |
| 服务器 · 待录入单 | `lib/erp_entries.js` + `/api/erp-entries*` | 列电脑版存的待录入单（11-02 起每条带那一单现在的 `orderNo`）、标「开始录了」（`filled` + `entering_by/at`）、录完**写回 JX 到 `erpf_orders.order_no`**（查重、镜像 `contract_no`、记更改记录——与 `order_ops.fill_order_no` 同一口径，SQL 另写了一遍；11-02 起 done 多存扩展交回的结果账 `erp`） |
| 服务器 · 客户（10-26） | `lib/erp_customers.js` + `/api/erp-customers/preview` / `apply`、`PUT /api/entities/<订单键>/customer` | ERP 客户资料同步进 `erpf_customers`（先算清单、人点才写、只补空格）；打开 JX 订单时给电脑版那一单关联客户（见三之二） |
| 服务器 · 探针 | `/api/erp-probe` → `lib/erp_probe.js` → `ERP_ASSISTANT_PROBE_DIR`（`/opt/erp-assistant-dev/data/erp-probe`） | admin 手点的整份存 `erp-probe-<时刻>.json`；11-02 起自动制单每次交一份去值结构 `erp-probe-auto-<phase>-<指纹前 8>-<时刻>.json`，同 phase 同指纹只存一份、服务端再剥一遍 `value` / `raw` |
| 侧栏 | `iframe-web/app.js` / `index.html` | 登录表单（账号 / 密码）；`entityRef()` **订单页恒订单键**；合同页只列不传；页签「待录入」（11-02 起「录进 ERP」）；admin 的「导出 ERP 表单结构」；10-26 新页签「客户」、单据卡「电脑版客户」一行；10-27 顶上「Kernel X（Y 已下好）」 |
| 扩展 · 自动更新（10-27） | `background.js` 顶上那一段 | 磁盘上的 `manifest.json` 比自己跑着的新、没开着 ERP 页面就 `chrome.runtime.reload()`；adapter 按自己所在的版本目录注入（见三之三） |

## 二、数据怎么流（2026-10-24 起）

```
电脑版整理页 转出合同/订单 ──右键「录入 ERP…」──▶ ConfirmDialog 回显 ──▶ form_drafts(form_key="erp-entry", order_id)
                                                                                    │ status pending（这一单已有订单号就不存）
ERP 浏览器 · 侧栏「待录入」 ◀──── GET /api/erp-entries（每条带 orderNo）◀──────────┘
   │ 「录进 ERP」（扩展 ≥ 1.4.0，见三之四）：erp.order.prepare → 确认卡 → PUT …/filled → erp.order.create → 轮询 erp.order.status
   │      扩展填表头、加明细、点保存、回读 sellOrder.list 证实新单 → PUT …/done {orderNo, erp 结果账}
   │ 扩展 < 1.4.0：「填表头」= erp.form.fill（五格只 setValue），人照着明细手录、自己点保存
   └ 「录完了，写回订单号」（手录退路）= PUT /api/erp-entries/:id/done {orderNo} ──▶ erpf_orders.order_no（+ change_log set_order_no）
                                                                          status done
侧栏「资料」上传 ──▶ POST /api/entities/<order 键>/attachments ──▶ directOrder 按 order_no 找 / 建 ──▶ erpf_files（与电脑版同一个文件夹）
```

- **电脑版建的 JX 文件夹与插件建的从此是同一个**：`directOrder` 先按 `order_no` 找；撞唯一索引 `idx_orders_orderno_uniq` 就取已有那一单。
  老的 JX 文件夹（号只在 `doc_no`）第一次被按订单键找到时顺手把号填上（`claimOrderNo`，照 `fillOrderNo` 的判据）。
- **合同页不上传**（`isOrderRef` 才收，否则 400「资料只挂在加工销售订单上」）；绑定（`PUT …/binding`）只记 JX ↔ S 对照，
  不再建合同单、不再把文件挪进合同文件夹（10-19 那版「源单有资料才建」随之作废）。
- 订单页列自己的文件 + 它绑着的 S 文件夹里 10-24 之前传的老文件（侧栏标「· 合同 S…」）；合同页列 S 文件夹 + 绑在它下面每张 JX 的文件。

## 三、电脑版这一侧

### `bll/erp_entry.py`（纯 bll）
`draft_from_form(data, layout_key=, source_file=, customer_no=, values=)` 把落单据那一刻**真印出去的**那一份收成一条
（值原样、缺的空着、一个数不编；11-02 起：数字过 `numfmt.fmt_num`、逐片带 `area_m2`、带 `contract_extras` 与 `total_*` / `deposit` / `balance`、
业务员取单据上「业务经理」那一格 `values["salesman"]`、提货方式 `values["delivery_mode"]`）；
`summary_lines` 给确认窗回显（有合计与附加计费各一行）；`customer_no_for` 只从本机「客户资料」的 `customers.customer_no`（ERP 客户编号）查；
`save(conn, order_id, draft)` 一单一条（同一单再存换掉原来那一份、说出来；**这一单已经有订单号就 `ValueError` 不存**）；`list_entries` / `status_of`。
**`FORM_KEY = "erp-entry"` 与插件 `lib/erp_entries.js` 逐字相同**（`tests/test_erp_entry.py` 钉着），键名改一边要改两边。

### 整理页（`activity/format_activity.py`）
`any_export.render_plan` 算完人补的 / 两遍重算的 / 程序定下的之后把 `plan.final_values` / `plan.final_data` 挂回来；
`_render_planned` 在 `render_plan` 回来之后按路径记 `self._erp_by_path[path] = _erp_of(plan)`（读 final_*，没有退回 `form.*`），
`_add_product` 按路径取走存进产物行的 `erp`。**10-24 那版靠 `_landing_plan`：只在 render_plan 期间设、finally 还原，`_add_product` 在那之后才跑，
读到的恒是 None——右键「录入 ERP…」在真实使用里一直是灰的**（测试手搓带 `erp` 的行，盖住了；11-02 改，`test_landing_a_planned_document_really_reaches_the_right_click` 真走这条路）。
网页版 `web/server/routers/format.py` 那一处同读 `final_*`。
右键「录入 ERP…」只给 `contract` / `contract_flat` / `order` 填出来的那几份（`_product_menu_extra`）；`_erp_entry_for(row)`：没有当前单
→「没有当前单，没有存待录入单。」；有 → `ConfirmDialog`（「存为待录入单」）→ 点了才 `erp_entry.save`。离屏（`_exec_dialogs=False`）只建窗不存。
Win7 弹窗关：`tools/win7_dialog_sweep.erp_entry_case`。

### 老文件夹迁移 `tools/erp_assistant_folders_to_jx.py`（已跑完，2026-11-15 瘦身时连同它的测试删了；要再用从 git 历史 1cdd780a 取回）
`--list / --dry-run / --apply`（照 `reparse_files.py` 的规矩）。插件按合同建的 S 文件夹：**只绑一张 JX 的**写上那个 JX 号
（`order_ops.fill_order_no`）、`external_ref` 换成订单键、这一单下的 `files.entity_ref` 一起换；绑了几张、一张没绑的原样留着、
订单号「未提供」，人在资源页填（用户 10-24 拍板「能定的自动改，其余等人指定」）；JX 文件夹（号只在 `doc_no`）补 `order_no`。
号已在别的单上、订单键已被别的单用着的不动、列出来。**`--apply` 要用户点头再跑**。
2026-10-24 对公司库只读试跑：115 个文件夹，会改 62（60 个 S + 2 个 JX），不动 53（32 没绑、21 绑了 2～8 张）。
**2026-10-25 用户「可以迁移」后已 `--apply`**：改 61（前一天验证列文件夹时 410 那单已被服务补号）、不动 54、没改成 0，之后 `--dry-run` 回 0。
以后插件新建的文件夹本来就带 `order_no`，用不着它了。

## 三之二、ERP 客户资料同步进电脑版、订单自动关联客户（2026-10-26，服务 1.4.0 / 扩展 1.2.0）

用户 10-26：「那么在拓展上加上这个功能吧，这样员工就可以不手工录入客户信息或者关联订单和客户了。」两件事，都在 `lib/erp_customers.js`：

**同步客户资料**（侧栏新页签「客户」，`iframe-web/app.js` 的 `readErpCustomers` / `previewCustomers` / `applyCustomers`）：

```
侧栏「客户」 ──erp.data.query customer.list──▶ ERP /Customer/List（员工自己的登录会话，只读）
   │  先 page=-1 / limit=-1 一次取全，不认就 500 一页、最多 60 页；按 Id / FID / CTNo 去重
   ├ POST /api/erp-customers/preview {records} ──▶ 算清单，一个字不写（会新建 / 会补格子 / 两边不一样 / 跳过，各带例子）
   └ 人点「同步到电脑版」──▶ POST /api/erp-customers/apply 每批 200 家、一批一个事务；一批没成就停，前面的已提交
```

- **口径照电脑版「导入客户资料表」**（`bll/sources/customers_xlsx.import_customer_workbook`）：按客户编号认、编号对不上再按名称认；
  **只补空格、不覆盖人改过的**；占位电话 0 / 1 / - / 无 不写；简称与名称不一样的进别名（别的档案正用着这个名字的不进）；
  `profile_json` 存中文表头那一份、`brain_*` / `sync_*` 两族键留着；来源码 `lkd_xlsx`（电脑版 `SOURCE_ZH` 翻成「ERP 客户资料」，
  10-26 起不再叫「…表」，码没换）。字段对照 `FIELDS`（55 个原始键，照 `build_customer_excel.mjs`）、`COLUMN_MAP`（落到 17 列）。
- **名称比较照共库的排序规则**（utf8mb4_0900_ai_ci 不分大小写与全半角）：JS 里一律 `nameKey` = NFKC + 小写 + 空白收一个，
  判「同名」「名字被别家用着」都用它；名称唯一索引照样兜底——撞了（别的机器同时建了同一家）重读那一行补空格。
- **只改了 `profile_json` 的不碰 `updated_at`**：明言大脑双端同步靠 `updated_at` 认「人改过没有」，同步一次就整库刷新会让那边全判成人改过。
  看得见的列变了才刷新。
- **跳过、说为什么**：同名档案记着另一个客户编号的（「电脑版同名的档案记着另一个客户编号 X」）、同一个编号在 ERP 里出现两次的、
  ERP 里这一家没有客户名称的、名称超过 200 字的、编号超过 32 字的不记编号。
- **写库与清单同一份对法**（2026-10-26 复核改）：每一批先不加锁读全部档案、照清单那样对（名称照 `nameKey`、别的档案的别名与简称都看得见），
  再只按 id `FOR UPDATE` 锁住对上的那几行、按锁住那一刻重算。原先只拿 `name IN (…)` 锁回来的几行对：共库是 NO PAD（空格算字），
  库里写着两个空格的名称对不上就另建一份；别的档案的别名看不见，清单上说不记的别名写库时照记。
- **同一批两条 ERP 记录对上电脑版同一行**（一条按编号、一条按名称）后一条跳过——原先两条都拿原来的样子算，后一条把前一条刚补的格子改掉。
  清单交回「跳过」那几条的序号（`skipIndexes`），侧栏分批写时先去掉：编号 / 名称重复只在整份里看得出，一批 200 家里看不出。
- 原来的 `aliases_json` 解析不了就一个别名都不加、原文不动；原有的项原样留着，只往后接。
- **查重：缩写与别称**（2026-10-26 用户：「1700家客户极有可能和现有的客户有重叠，注意查重，注意缩写和别称。」）。`buildPlan` 按先后对：
  ① ERP 客户编号；② ERP 名称 = 档案名称；③ ERP 名称或 ERP 简称（`CTFName`）= 某份档案的简称 / 别名（`nameKey` 逐字），**只对上一份才算**，
  几份都对得上、或这个 ERP 简称在整份里不止一家用着，交给人认；④ 都没对上的，按核心字（`lib/name_match.js`：去掉开头的地名与
  「有限公司 / 玻璃」这类字样，「山东冠鲁建设集团有限公司」→「冠鲁」）对得上电脑版**还没记 ERP 编号**的档案，进清单的「可能是同一家」。
  侧栏逐条一个下拉：**未定**（这一次一个字不写、下次读还问）/ **就是「X」**（照对上 X 补空格、记编号、ERP 名称记成 X 的别名）/ **新建一份**。
  决定按 `recordKey`（有编号 `no:编号`、没有 `name:名称`）随每批 `apply` 交上去，服务端 `cleanDecisions` 只认 `"new"` 与正整数 id，
  认的 id 不在这家的候选里就当未定。**核心字只拿来摆候选、绝不自动并**——电脑版实测过「烟台国晶」的「晶玻」对上「石家庄晶玻」，
  并错了会把别家的联系人电话补进来，比多建一份糟。候选池里不放：记着任何 ERP 编号的档案（它就是另一家 ERP 客户）、这一批已被别的 ERP 记录
  逐字对上的、测试名 / 没汉字 / 核心不到两个字的（`junkReason`）。档案名称本来是缩写、ERP 简称就是 ERP 全称时，不拿全称去填简称、记成别名。
  `name_match.js` 是电脑版 `bll/store/customer_match.py` 那几个函数逐句搬过来的，地名与公司字样在 `lib/cn_names.json`（从电脑版
  `cn_places.all_places()` 与 `customer_match.DEFAULTS` 生成；改那两份要重新生成），与电脑版逐个名字比过（1905 个名字只差一个，
  是 Python 那边同样长的公司字样按集合顺序去、每次启动可能不同）；电脑版 `app.yaml` 的 `customer_match` 段这边不读。
  **ERP 自己里面的近似重复不并**（09-04 那份导出里 56 组，如「北京刘金刚 / 廊坊刘金刚」）：每个 ERP 编号一份档案，编号与档案一一对应。
  订单关联在都没对上而有「可能是同一家」时回 `maybe`、侧栏写「可能是同一家：X / Y」，一格不写，留给「客户」页签里人认。
- 每建一家记 `create_customer`、加一个别名记 `customer_alias`（note「插件从 ERP 客户资料同步」，actor 是侧栏登录的那个人）。不删客户。

**订单关联客户**（打开一张 JX 订单时，`linkOrderCustomer` → `PUT /api/entities/<订单键>/customer {customerNo, customerName, record}`，
编号与名称取 ERP 订单表头的 `CTNo` / `CTName`）：

- 没有这一单的文件夹**不建**（10-19「插件不建空文件夹」），回 `no_folder`；侧栏在这一单第一次上传资料之后再关联一次。
- 按编号找电脑版的客户档案，找不到按名称；都没有回 `need_record`，侧栏（扩展 ≥ 1.2.0）去 ERP 取这一家的客户资料、带着 `record` 再交一次
  ——先照上面的口径建档再关联。交来的资料对不上编号回 `not_found`。
- **电脑版这一单客户空着才写** `erpf_orders.customer`（条件 UPDATE `WHERE customer=''`，记 `update_order_field`、字段「客户」、
  note「插件按 ERP 订单上的客户编号 X 关联」）；写着别的客户回 `mismatch`、侧栏摆出来，不改；同名档案记着另一个编号回 `name_taken`，不动。
- 顺带：按名称对上而档案没记编号的补上编号；按编号对上而 ERP 订单上的写法不是它任何一个名字的，记成这一家的别名
  （别的档案的名称、简称、别名里正有这个名字的不记，订单上写着它也不算这一家——电脑版按名称认，那是在指另一家）。
  交了 ERP 资料、建档因同名档案记着另一个编号被跳过的，再找到的那一行照样过「同名档案记着另一个编号」那一道（复核前漏了，会关联到 009 那一家）。
- **侧栏切单时只认这一单的 ERP 数据**（复核逮到的阻断级）：`loadErp` 记下读的是哪一单（`forRef`），读回来的时候人已经切走了就不写；
  `refreshBusiness` 一趟一个代次、过期的那一趟不往下走；表头一律走 `currentErp()` / `erpHeader()`。原先打开 A、A 还没读回来就切到 B，
  A 的表头回来之后拿去给 B 关联客户，B 的客户格空着就被写成 A 的客户、只补空格的规则让它从此改不回来。
- 绑定那一步（`PUT …/binding` → 补元数据）在订单关联判成「同名档案记着另一个编号」时不再按名称补客户格；补元数据一格都补不上就不发 UPDATE
  （原先每打开一次订单都刷一次 `updated_at`，电脑版收件箱跟着重算）。
- 侧栏单据卡上多一行「电脑版客户：X」（`linkText`）。
- 同一笔把 `updateOrderMetadata`（`PUT …/metadata` 补元数据）改成**只补空格**：原先会拿 ERP 上的客户名 / 项目名冲掉电脑版人改过的。

**扩展 1.2.0**：适配器多一条只读端点 `customer.list`（`/Customer/List`，参数白名单 CTNo / CTName / page / start / limit，超时 90 秒；
`content.js` 那一侧对它等 100 秒），`query` 多交 `total`。扩展不到 1.2.0 时「客户」页签说「这台浏览器的 ERP 助手扩展是 X，读不了 ERP 的客户资料（要 1.2.0）」，
订单关联只做档案里已经对得上的那一半。

**2026-10-26 只读试跑**（锦绣前程公司库 132 家客户 × 09-04 从 ERP 导出的 1836 家，都在会话 scratchpad，没写库）：会新建 1722、补格子 114、
两边不一样 0、跳过 0；算清单 24 毫秒，交给服务的 JSON 3.27 MB（nginx 那一侧放 100 MB）。62 个有 JX 号的文件夹里 52 个的客户名对得上 ERP、
9 个对不上（多半是 09-04 之后才加的客户）、1 个空着。
**加了查重之后再试跑**（同一份导出 × 当时 135 家档案，只读）：会新建 1717、补格子 116、可能是同一家 3、两边不一样 0、跳过 0。
135 家里对得上 ERP 的 116 家全是名称逐字相同，简称 / 别名那一路一家都没用上；剩下 19 家是测试 / 编出来的名字与收件箱建的 3 家。
那 3 条「可能是同一家」是河北鑫盛达玻璃技术开发 / 河北羽佳鑫盛玻璃 / 武汉鑫盛钿装饰，都指向「淄博鑫盛玻璃有限公司」（核心字「鑫盛」），
多半是三家不同的公司，认的时候选「新建一份」。

**部署（2026-10-27 北京时间 09:50，用户 10-26「现在部署」）**：8791 开发实例 → `/opt/erp-assistant-dev/releases/20261027095015`
（从 `20261025100656` 复制、换上 server.js / package.json / lib / iframe-web），`/health` 1.4.0；不带令牌调 `/api/erp-customers/preview` 与 `apply` 回 401；
暂存目录（里面有那份 ERP 客户导出）当场删了。env 没改。**回滚**：`ln -sfnT /opt/erp-assistant-dev/releases/20261025100656 /opt/erp-assistant-dev/app`
再 `systemctl restart erp-assistant-cloud-dev`。8790 没动。服务器上对正式库的只读试跑没跑成（被拦下），上面的数是本机拿只读快照算的。
真同步（写公司库）**由员工在侧栏点**：「读 ERP 客户资料」→ 看清单、认那 3 条 →「同步到电脑版」。

## 三之三、扩展由电脑版代为更新（2026-10-27，扩展 1.3.0 / 服务 1.4.1）

用户：「现在拓展能不能自动升级？不能就加一个功能」。扩展是解压加载的、浏览器不替它更新；用户在三条路里选了**电脑版代为更新**
（另两条：上架 Edge 加载项商店——每次更新等审核、要公司名义注册；扩展自己写自己的文件夹——要人授权、浏览器重启后还要再点）。

```
发版机 tools/publish_erp_extension.py ──签名（电脑版发版那把钥匙）──▶ /opt/erpf/dist/ERP-extension-<版本>.zip + ERP-extension-latest.json
明言大脑电脑版（启动后 45 秒、之后每 24 小时）──验签、核 zip──▶ <data_root>\erp_extension\  manifest.json + v<版本>\…
浏览器里的扩展（加载的就是这个文件夹）──每 5 分钟 / 关掉一个标签页──▶ 磁盘上是新版、没开着 ERP 页面 ──▶ chrome.runtime.reload()
电脑版侧栏「ERP」键 ──msedge --app=… --user-data-dir=<data_root>\erp_web\<账号> --load-extension=<data_root>\erp_extension
```

- 本厂资料（`company.yaml`）没写 ERP 地址的厂一个请求都不发；清单的 `erp_hosts` 里要有本厂 ERP 的主机（从扩展 manifest 的 content_scripts 取）。
- **每个员工最后手动换一次**：在浏览器扩展管理页把原来那个（`D:\ERP助手` 之类）移除、加载电脑版那个文件夹（设置页「关于」的「ERP 助手扩展」那一行写着路径）。
  **两个都留着会挂两条侧栏**。电脑版侧栏「ERP」键开的那份档案不用管（自动带上）。员工说明 `D:\ERP拓展\发布\ERP助手扩展更新说明_1.3.0.md`。
- 跑着旧版、开着 ERP 页面时侧栏写「Kernel 1.3.0（1.3.1 已下好）」（服务 1.4.1 起），关掉 ERP 页面或重启浏览器就换上。
- 发版顺序：先 `--dry-run`，再真传（zip 先、清单最后）；电脑版要是还没升到带这一路的版本，传上去也没人取，不碍事。

## 三之四、自动录进 ERP（2026-11-02；服务 1.5.0、扩展 1.4.0、电脑版 1.12.1 都已于 11-03 发出）

用户：「需要做一个自动在 erp 里面制作销售订单的功能，此功能需要对 erp 的拓展进行加工。」拍板三条（问过，别再问）：**扩展点保存、录完自动写回 JX**
（取代 10-24「先只填、人在 ERP 里点保存」）；**一次发版、运行时自己找格子、填不上的如实列出**（ERP 新建订单窗口的字段名、明细列名、保存接口
至今没人探过——探针目录一直空着，我们也没有 ERP 账号）；入口照旧是整理页右键「录入 ERP…」。

**扩展 `adapters/lkderp.js`**（前 130 行一字没动；新代码在 `// ---- erp.order.*` 那一段，`TIMING` 可由 `scope.__ERPA_TIMING__` 盖）：
- `prepareOrderEntry({entryId, draft, openIfMissing})` 只读：找新建窗口（`sellorderedit` → 带 `DJNo` 的 SellOrder 表单 → 都没有就点 `sellorderlist` 上的「新增」，
  等 5 秒出新窗口、再等 5 秒 DJNo）；**已有单的编辑窗一律拒（ORDER_WINDOW_NOT_NEW）**；按 `HEADER_MAP` / `LINE_MAP` 两张候选名表出映射报告
  （每格 `status`：ready / combo / auto / verify_only / empty / no_field / no_column / readonly_column / hidden / readonly / unparsed / too_long / erp_has_value / not_written）、
  `required`（必填、窗口里空着、草稿也没有的）、`blockers`、`planHash`、`structureFingerprint`。附加计费（`contract_extras`）**第一版不写进任何格**，只报「N 行要人在 ERP 里录」
  （ERP 有单独的 `/SellOrder/FJFee` 费用表，结构未知；塞进备注会把钱写成一句话）。
- `createOrder({entryId, confirmed, draft, windowId, planHash})`：没 `confirmed` 抛、窗口没了 / 不是新建 / 映射跟 prepare 不一样（`PLAN_CHANGED`）/ 有 blocker 都抛、
  同一张单正在跑抛 `ORDER_JOB_RUNNING`、录成过回 `already`；通过后登记任务立刻返回，后台：表头（客户 `CTNo` 走 combo：按编号、再按名字精确找，
  `setValue(record)` + `fireEvent("select")`，Ext 4 传数组、5+ 传记录；远程 store 先 load；店里没有 `not_in_store`、同名几家 `ambiguous`，**不编**）→ 明细
  （优先 ERP 的「添加」键，没有 `store.add({})`；只写白名单列、按模型字段类型转数；对 Width / Length / Num / Price 发编辑插件的 `edit` 让 ERP 自算面积金额，
  算出来的用 ERP 的、跟草稿比，算不出才写草稿的 `computed:"ours"`；预置的空行复用）→ `isValid()` → 点保存（文字含保存、不含 并 / 审核 / 关闭 / 另存 / 打印 / 新增）
  → 监听 `Ext.Ajax` 的 requestcomplete 认保存回包（`success:false` / HTML / 20 秒没请求各报各的；ERP 弹 yes/no 框 → `blocked`、**不代点**）
  → 认号（回包 DJNo → 窗口里 DJNo → 开窗时记下的 → 列表选中行）→ `sellOrder.list` 回读、查到才 `verified`（最多 3 次）。
- `orderJobStatus({jobId|entryId})`：状态机 filling_header → selecting_customer → filling_lines → validating → saving → verifying → done / failed / blocked / awaiting_manual_save。
- `describeForm({values:false})`：去值（字段 value、current.raw 都不带）+ `fingerprint`；`recentRequests` 补 `status` 与回包顶层键名。
- `content.js`：prepare 那一条 20 秒（要等开窗），别的照旧 12 秒；create 立刻返回、靠轮询。`manifest.json` 只改版本 1.4.0。

**服务**：`lib/erp_entries.js`（list 带 orderNo、filled 记 entering_*、done 存 `erp` 结果账 ≤ 32 KB）、`lib/erp_probe.js`（新，见上表）、`server.js` 那两处只改调用。

**侧栏「待录入」**（`iframe-web/app.js` 那一块）：扩展 ≥ 1.4.0 摆「录进 ERP」（`kernelAtLeast`），不到就照旧「填表头」「已填」并说「录进 ERP 要 1.4.0」；
这一单已经有订单号就不摆；客户编号空着先按客户名查 ERP 客户资料（一家就用、几家摆下拉让人挑、没有就空着）→ prepare → 去值探针 → 确认卡
（表头 / 明细两张表：值、ERP 那边怎么处理；blockers 红字，有就灰「填进 ERP 并保存」）→ create → 每 1.5 秒 status（4 分钟没动静停、留「查看状态」）
→ 证实了才 PUT done 写回、结果那一句也摆进页上的 `#message`（录完的单不再列）；没证实不写回、留「录完了，写回订单号」。错误码的中文在 `ORDER_SAID`。

**测试**：`erp-assistant-cloud-server/test/lkderp_adapter.test.js` + `test/fixtures/fake_ext.js`（扩展第一次有测试；**放在服务目录**是因为发包工具把扩展目录下所有 .js 打进包）：
vm 沙箱装真适配器、假 ExtJS（Ext 4 / 6 两套），21 条：映射、开窗、拒编辑窗、确认门、**白名单外绝不写**、日期 / 数字 / 超长、combo（远程、店里没有、同名）、
加行两路、ERP 自算与我们写、必填拦截、保存成功 / 拒 / HTML / 没请求、没保存键等人点、只弹「保存成功」不走 Ajax、yes/no 不代点、认号三种来源、回读不到、防重、中途关窗、探针去值、老方法回归。
`test/erp_entries.test.js` + `test/erp_probe.test.js`。侧栏在 jsdom 里接真适配器走过一遍（会话 scratchpad，没进仓库）。电脑版 `tests/test_erp_entry.py` 末三条。

**真 ERP 第一次试要看的**（我们没账号，要一位员工在场；最没把握的三处）：① 客户格是 combo 还是 LKD 自定义的选择框、ERP 带出客户名靠不靠 `select`；
② 明细是行内编辑的 grid 还是弹窗逐行录（后者整条加行路失效，只能报出来让人录）、面积金额靠哪个事件算；③ 保存走不走 `Ext.Ajax`、回包带不带 DJNo、
`/SellOrder/List` 多久查得到新单。跑完拿 `erp-probe-auto-*.json` 校准 `HEADER_MAP` / `LINE_MAP`、再发 1.4.1。另：ERP 若开窗就取号，点了「录进 ERP」又取消会像人手开窗取消一样耗掉一个号。

## 四、别退回去的

1. **能写哪些字段 / 列的白名单在扩展代码里**（`fillFields` 的五格、`HEADER_MAP` / `LINE_MAP`），侧栏与服务器只交值、下发不了字段名；`planHash` 锁住「人确认的就是扩展算出来的」。
   每一次写都要 `confirmed:true` + 侧栏确认卡；已有单的编辑窗拒写；ERP 自己的 yes/no 确认框不代点；**不审核**。
   （10-24 的「插件不点 ERP 的保存」11-02 用户改成「扩展点保存」。）
2. **不模仿 LKD 客户端的签名**（`jgjsevent.GetMacAndSign`）；ERP 账号口令只在员工自己手上。
3. **口令只经一次请求交给 glassauth**，不落盘、不进日志；`gls1.js` 只解不验签（令牌从 loopback 拿回来的，验签是 glassauth 的事）。
4. **写回 JX 的判据与电脑版同一口径**：形态、查重（含号只写在老列 `contract_no` / `external_order_no` 里的那一单）、镜像进空着或 LS 的 `contract_no`、
   纸面合同号那一格不动、记 `set_order_no`——改 `order_ops.fill_order_no` 要同一笔改 `lib/erp_entries.fillOrderNo`。
5. **ERP 窗口的真实字段名、明细列名、保存 URL 至今不知道**（11-02）：两张候选名表来自 `/SellOrder/Line` 真数据的列名与表头字段名，运行时找、
   找不到如实报；自动探针去值、按指纹去重。编号那一列的候选与 `lib/order_check.js` 的 `LINE_COLUMNS.glassNo` 同一份，改要一起改。
   **一个数不编**：客户 / 产品店里没有就空着报；面积金额 ERP 算得出就用 ERP 的；回读 `sellOrder.list` 证实了才写回 JX。
6. **客户同步先算清单、人点才写、只补空格**（同电脑版「导入客户资料表」）；不删客户；只改 `profile_json` 不刷 `updated_at`（明言大脑双端同步靠它）；
   写库先读全部档案照清单那样对、再按 id 锁对上的那几行；同一批两条对上同一行后一条跳过、清单的跳过序号侧栏先去掉。
7. **订单关联客户只在电脑版那一单客户空着时写**，写着别的不改；没有文件夹不建。
8. **侧栏只认这一单的 ERP 数据**（`currentErp()` / `forRef`、`refreshBusiness` 的代次）：切单时还在路上的上一单数据一律不用。
9. **缩写只摆候选、由人认，绝不自动并**；简称 / 别名逐字对上也要只对上一份才算；记着 ERP 编号的档案不当候选；ERP 自己里面的近似重复不并。
10. **扩展更新包必须签名、在客户电脑上验**（不然服务器就能往扩展里塞代码，第 1 条的白名单形同虚设）；代码放 `v<版本>/`、manifest 最后换；
    开着 ERP 页面时扩展不重载。细节见代码地图 27 第七节。

## 五、还没做、没验的

- 8790 那个实例照旧 1.1.9（扩展不连它；升它要另配 `GLASSAUTH_URL` / `ERP_ASSISTANT_SERVER_ID` / `ERP_ASSISTANT_PROBE_DIR` 与后台口令）。
  8791 的部署、`--apply` 迁移、真 jxqc 账号登录 10-25 都做过了（迁移见三，部署记录在 `docs/连接信息_ERP与插件_20261023.md`）。
- 自动录进 ERP（11-02，见三之四）：11-03 三处都发了——服务 1.5.0（12:40 上 8791）、扩展 1.4.0（16:25，`ERP-extension-1.4.0.zip`）、
  电脑版 1.12.1（右键恒灰的修复、草稿带全，`970f767`）；真 ERP 一次都没跑过（全是假 ExtJS 与 jsdom）；附加计费不写进 ERP。
- 扩展自动更新（10-27）：随电脑版 1.8.0 发出去；扩展 1.3.0 包北京 10-27 13:08 已传到下载目录（从公网取回、用电脑版的代码验签装过一次）；
  服务 1.4.1（侧栏顶上那一格）同日 13:07 部署到 8791（`releases/20261027130755`，回滚 `20261027095015`）。
  员工最后一次手动换文件夹之前，各人浏览器里跑的照旧是手装的那份。
- 客户同步（10-26）：服务 1.4.0 已部署到 8791（10-27），真同步还没点过；扩展 1.2.0 要各人重新加载；真 ERP 上 `/Customer/List` 认不认 `page=-1`、认不认 `CTNo` 过滤没验过（两种都兜着）；
  真浏览器里一次都没跑过（全是假连接与 scratchpad 里的 09-04 导出数据）。只改了 `profile_json` 的那几家，电脑版「客户资料」窗里那几格
  照原样显示，没有「哪一格是插件补的」的标记。
- 把 8790 升到新版当正式、8791 改连 `mzy_erpf` 当测试；备案域名上 https；worker 换成本仓 `bll`。

## 六、测试

- Node：`cd D:\ERP拓展\erp-assistant-cloud-server && npm test`（`test/erp_ref` / `mzy_auth` / `erp_entries` / `erp_probe` / `erp_customers` / `name_match` / `order_check` /
  **`lkderp_adapter`**（扩展适配器，假 ExtJS，见三之四），node:test，假 fetch 与假连接；`erp_customers` 的假库照共库排序规则比名称——不分大小写全半角重音、NO PAD——故意和 `nameKey` 不一样）；
  `node --check server.js iframe-web/app.js ../erp-assistant-extension/adapters/lkderp.js`。
- 电脑版：`tests/test_erp_entry.py`（草稿形状、回显、form_drafts 往返、整理页右键那条路）。
