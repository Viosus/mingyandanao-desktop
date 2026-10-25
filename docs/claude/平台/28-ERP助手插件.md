# 28 · ERP 助手插件（LKD ERP 浏览器扩展 + 云端服务）与电脑版怎么接

> 代码地图，给下一个会话读。源码在 **`D:\ERP拓展`**（不是 git 仓库；2026-10-23 逐文件与服务器那一版比过，
> 10-24 起同步）。连接信息与密钥位置在 `docs/连接信息_ERP与插件_20261023.md`（gitignore）。
> 电脑版这边只有三样：`bll/erp_entry.py`、整理页右键「录入 ERP…」、`tools/erp_assistant_folders_to_jx.py`。

## 一、它是什么

员工在浏览器里开 LKD ERP（`https://bjjxqc.lkderp.com/`，ASP.NET + ExtJS），扩展（MV3，`erp-assistant-extension/`）
在页面右边挂一条侧栏（服务器上的 `/app`，`erp-assistant-cloud-server/iframe-web/`），侧栏通过扩展的「内核」读 ERP 当前单据、
把资料传到**与电脑版共用的公司库与私有桶**（`erpf_orders` / `erpf_files`）。云端是一个 Node 服务（`server.js`，只依赖 mysql2）。

| 层 | 文件 | 做什么 |
|---|---|---|
| 扩展 · 能力白名单 | `capability.js` | 侧栏能让内核做的事一条一条列死：`erp.context.get` / `erp.data.query` / **`erp.form.describe`**（10-24 加，只读）/ `erp.form.fill` / `browser.download` / `identity.get` |
| 扩展 · ERP 适配器 | `adapters/lkderp.js`（注进 ERP 页面的 MAIN world） | `getCurrentDocument`（ExtJS 里选中的订单 / 合同）、`query`（六条同源 AJAX）、`fillFields`（**只给五格 setValue、不保存**）、**`describeForm`**（10-24：可见窗口的字段 / 明细列 / `XZ.model.SellOrder*` 模型 + `Ext.Ajax.request` 钩子只记 URL 与参数**键名**） |
| 服务器 · 认证 | `server.js` `/extension/mzy-login`（10-24）→ `lib/mzy_auth.js` → 同一台 ECS 的 glassauth `127.0.0.1:8630` | **侧栏用明之言账号登录**；gls1 令牌里的 `s` 要等于 `ERP_ASSISTANT_SERVER_ID`（jxqc），admin 才有后台权限（`permissions ["*"]`）。原先的 `/extension/erp-login`（只看三个请求头就发 30 天全权限令牌）**删了** |
| 服务器 · 文件夹 | `directOrder` / `visibleOrderIds` / `lib/erp_ref.js` | **资料挂 JX 订单**（10-24）：订单键 `主机|公司|order|JX…` 先按 `order_no` 找、找不到再按老键；只给订单键建单；合同键（S）只认老文件夹、不建 |
| 服务器 · 待录入单 | `lib/erp_entries.js` + `/api/erp-entries*` | 列电脑版存的待录入单、标「已填」、录完**写回 JX 到 `erpf_orders.order_no`**（查重、镜像 `contract_no`、记更改记录——与 `order_ops.fill_order_no` 同一口径，SQL 另写了一遍） |
| 服务器 · 探针 | `/api/erp-probe` → `ERP_ASSISTANT_PROBE_DIR` | `erp.form.describe` 的结果落成 JSON 文件，管理员拿去定「录入 ERP」的字段映射 |
| 侧栏 | `iframe-web/app.js` / `index.html` | 登录表单（账号 / 密码）；`entityRef()` **订单页恒订单键**；合同页只列不传；新页签「待录入」；admin 的「导出 ERP 表单结构」 |

## 二、数据怎么流（2026-10-24 起）

```
电脑版整理页 转出合同/订单 ──右键「录入 ERP…」──▶ ConfirmDialog 回显 ──▶ form_drafts(form_key="erp-entry", order_id)
                                                                                    │ status pending
ERP 浏览器 · 侧栏「待录入」 ◀──── GET /api/erp-entries ◀────────────────────────────┘
   │ 「填表头」= erp.form.fill（ProjectName / CTNo / BizOpName / QltyMem，只 setValue）
   │ 人照着明细表手录逐片，人在 ERP 里点保存 → ERP 出 JX 号
   └ 「录完了，写回订单号」= PUT /api/erp-entries/:id/done {orderNo} ──▶ erpf_orders.order_no（+ change_log set_order_no）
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
`draft_from_form(data, layout_key=, source_file=, customer_no=)` 把 `FormResult.data` 收成一份（值原样、缺的空着、一个数不编）；
`summary_lines` 给确认窗回显；`customer_no_for` 只从本机「客户资料」的 `customers.customer_no`（ERP 客户编号）查；
`save(conn, order_id, draft)` 一单一条（同一单再存换掉原来那一份、说出来）；`list_entries` / `status_of`。
**`FORM_KEY = "erp-entry"` 与插件 `lib/erp_entries.js` 逐字相同**（`tests/test_erp_entry.py` 钉着），键名改一边要改两边。

### 整理页（`activity/format_activity.py`）
`_render_planned` 落文件那一刻记 `_landing_plan`，`_add_product` 把 `plan.layout_key` 与 `plan.form.data` 存进产物行的 `erp`；
右键「录入 ERP…」只给 `contract` / `contract_flat` / `order` 填出来的那几份（`_product_menu_extra`）；`_erp_entry_for(row)`：没有当前单
→「没有当前单，没有存待录入单。」；有 → `ConfirmDialog`（「存为待录入单」）→ 点了才 `erp_entry.save`。离屏（`_exec_dialogs=False`）只建窗不存。
Win7 弹窗关：`tools/win7_dialog_sweep.erp_entry_case`。

### 老文件夹迁移 `tools/erp_assistant_folders_to_jx.py`
`--list / --dry-run / --apply`（照 `reparse_files.py` 的规矩）。插件按合同建的 S 文件夹：**只绑一张 JX 的**写上那个 JX 号
（`order_ops.fill_order_no`）、`external_ref` 换成订单键、这一单下的 `files.entity_ref` 一起换；绑了几张、一张没绑的原样留着、
订单号「未提供」，人在资源页填（用户 10-24 拍板「能定的自动改，其余等人指定」）；JX 文件夹（号只在 `doc_no`）补 `order_no`。
号已在别的单上、订单键已被别的单用着的不动、列出来。**`--apply` 要用户点头再跑**。
2026-10-24 对公司库只读试跑：115 个文件夹，会改 62（60 个 S + 2 个 JX），不动 53（32 没绑、21 绑了 2～8 张）。
**2026-10-25 用户「可以迁移」后已 `--apply`**：改 61（前一天验证列文件夹时 410 那单已被服务补号）、不动 54、没改成 0，之后 `--dry-run` 回 0。
以后插件新建的文件夹本来就带 `order_no`，这个工具只剩「谁又按合同键写了单」时再用；跑之前再 `--dry-run` 一遍。

## 四、别退回去的

1. **插件不点 ERP 的保存、不审核**（用户 10-24「先只填、人在 ERP 里点保存」）；`fillFields` 的白名单在扩展代码里，服务器下发不了。
2. **不模仿 LKD 客户端的签名**（`jgjsevent.GetMacAndSign`）；ERP 账号口令只在员工自己手上。
3. **口令只经一次请求交给 glassauth**，不落盘、不进日志；`gls1.js` 只解不验签（令牌从 loopback 拿回来的，验签是 glassauth 的事）。
4. **写回 JX 的判据与电脑版同一口径**：形态、查重（含号只写在老列 `contract_no` / `external_order_no` 里的那一单）、镜像进空着或 LS 的 `contract_no`、
   纸面合同号那一格不动、记 `set_order_no`——改 `order_ops.fill_order_no` 要同一笔改 `lib/erp_entries.fillOrderNo`。
5. **录入 ERP 的字段映射现在只有五格**（ProjectName / QltyMem / CTNo / TransNo / BizOpName）；明细 grid 的列名、保存的 URL **不知道**——
   先让管理员在 ERP 里开一次「新建加工销售订单」、手录一张、点「导出 ERP 表单结构」，拿 `erp-probe-*.json` 再定映射。

## 五、还没做、没验的

- 服务器部署（两个实例 `/opt/erp-assistant[-dev]`，部署要带新 env `GLASSAUTH_URL` / `ERP_ASSISTANT_SERVER_ID` / `ERP_ASSISTANT_PROBE_DIR`）、
  `--apply` 迁移、真 jxqc 账号登录——三件都要用户在场。
- 填明细（等探针结果）；保存后自动认出新 JX（现在是人填 JX 号写回）。
- 把 8790 升到新版当正式、8791 改连 `mzy_erpf` 当测试；备案域名上 https；worker 换成本仓 `bll`。

## 六、测试

- Node：`cd D:\ERP拓展\erp-assistant-cloud-server && npm test`（`test/erp_ref` / `mzy_auth` / `erp_entries`，node:test，假 fetch 与假连接）；
  `node --check server.js iframe-web/app.js ../erp-assistant-extension/adapters/lkderp.js`。
- 电脑版：`tests/test_erp_entry.py`（草稿形状、回显、form_drafts 往返、整理页右键那条路）；
  `tools/erp_assistant_folders_to_jx.py --dry-run` 对公司库只读跑一遍。
