# 28 · ERP 助手插件（LKD ERP 浏览器扩展 + 云端服务）与电脑版怎么接

> 2026-12-13 瘦身后的地图，只写现状。瘦身前全文（原节号、实测数、经过）：`../拍板/代码地图原文/平台-28-ERP助手插件.md`；拍板经过：`../拍板/平台-28-ERP助手插件.md`。

## 这块是什么

**2026-12-08 起插件（浏览器扩展 + 插件服务）已在全部电脑上卸载弃用；2026-12-09 电脑版里给它用的代码删了**（扩展代为更新、侧栏「ERP」起 Edge 带 `--load-extension`、整理页给它存待录入单那一路）。新功能不再跟插件那一侧（不改 `D:\ERP拓展`、不部署 8790 / 8791、不发扩展更新包）。录进 ERP 走电脑版直连（见 31 号文档，`bll/erp_api/`）。

插件原来的样子：员工在浏览器里开 LKD ERP，扩展（MV3）在页面右边挂侧栏，把资料传进与电脑版共用的公司库（`erpf_orders` / `erpf_files`）与私有桶；服务是一个 Node 服务（源码 `D:\ERP拓展`，不是 git）。这一份只留还被代码读的历史数据口径。

## 文件地图（电脑版里还在读插件留下的东西的几处）

| 文件 | 管什么 |
|---|---|
| `bll/erp_entry.py` | 待录入单的存取（`form_drafts` 的 `erp-entry`），直连 ERP 录入与订单助手读它记进度 |
| `bll/store/folder_people.py` | 认「文件夹和谁相关」时认插件记的 actor（「姓名（账号）-erp-extension」与早先「姓名-erp-extension」；`ERP 助手插件` 认不出） |
| `bll/store/blobs.py`、`bll/store/oss.py` | 认插件直写的文件行（只有取件网址、UUID 对象键、不核哈希）；取件主机名单 `blobs.fetch_hosts` |
| `bll/store/customers.py` | 来源码 `lkd_xlsx`（SOURCE_ZH 叫「ERP 客户资料」，码没换）——插件同步 ERP 客户资料时写的来源 |
| `bll/store/order_ops.py` | 插件按订单键写回订单号的口径对应 `fill_order_no` |
| `config/oss.example.yaml` | `fetch_hosts`（随包发空名单） |

## 数据怎么流（历史，现已不跑）

1. 插件资料挂 JX 订单：订单键 `主机|公司|order|JX…` 先按 `order_no` 找，只给订单键建单，合同键（S 号）只认老文件夹、不建。
2. 老的按合同（S 号）建的文件夹已于 2026-10-25 迁成按 JX 订单号（迁移脚本跑完后 2026-11-15 删了，要再用从 git 历史 1cdd780a 取回）；绑了几张或没绑的 53 个文件夹订单号「未提供」、等人在资源页填。
3. 待录入单 `form_drafts(form_key="erp-entry")` 一单一条，值原样、不编数；录完由插件服务写回 `erpf_orders.order_no`。

## 不能退回去的口径（现在还作数的）

- 插件弃用，新功能不跟；电脑版不再有任何给插件用的代码路径——要录 ERP 一律走直连（31 号）。（2026-12-08、12-09）
- `FORM_KEY = "erp-entry"` 是存待录入单的键，直连录入还在用，改键要同一笔改读它的地方（`tests/test_erp_entry.py` 钉着）。（2026-11-02）
- 读共库的口径：凡把库里的码翻成中文、或按码分支的地方，都得兜得住插件写进来的没见过的值（如 `erpf_files.doc_kind` 里的 `customer_source` / `other`），翻不出就说人话、不显示原码、不 `KeyError`。（2026-09-11）
- 插件写的文件行没有本机实体、对象键是 UUID、`files.sha256` 不是内容哈希：取件时哈希核对对 UUID 键不核（`blobs.expected_sha` 三种形态）；缓存落 `<data_root>/cache/blobs/<桶名>/<对象键>`。（2026-09-12）
- 插件时代把空订单文件夹全删过、关掉了「按合同建空文件夹」；电脑版建的 JX 文件夹与插件建的是同一个（按 `order_no` 找、撞唯一索引取已有那一单）。（2026-10-19、10-24）
- 客户同步的口径（只补空格、不覆盖人改过的、缩写只摆候选由人认、不自动并、只改 `profile_json` 不刷 `updated_at`）与电脑版「导入客户资料表」`customers_xlsx.import_customer_workbook` 同一份，这是 `lkd_xlsx` 来源行的来历。（2026-10-26）
- 老文件夹迁移已跑完，以后不再需要。（2026-10-25）

## 改它要跑的测试

- `tests/test_erp_entry.py`
- 其余历史测试在插件源码 `D:\ERP拓展\erp-assistant-cloud-server` 的 `npm test`，不再维护。

## 已知没做 / 没验过

- 插件服务 8790 / 8791 线上实例还在跑旧版（1.1.9 / 1.5.0），不再升级；自动录进 ERP（扩展 1.4.x）从没在真 ERP 上跑过。
- 删掉的名字登记在 `tests/test_wave5_dead_code_gone.py`。
