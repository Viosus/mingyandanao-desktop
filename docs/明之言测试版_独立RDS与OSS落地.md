# 明之言测试版 · 独立 RDS 与 OSS 落地清单（2026-10-10）

用户：「现在的应用要给明之言的用户开一个测试版，也就是说明之言要用独立的 RDS 和 OSS。」

**这份是内部资料，不随安装包发**（`tests/test_packaging.py` 的 `CUSTOMER_DOCS` 只列三份给客户的）。
读者是要去阿里云控制台与公司服务器上动手的人。

---

## 0. 先把「测试版」说清楚：改的只是数据落在哪，不是另一个程序

| 项 | 锦绣前程（现有） | 明之言测试版 | 要不要新开 |
|---|---|---|---|
| 安装包 | 下载页那一份 | **同一份** | 不用 |
| 账号服务（glassauth） | ECS 106.15.230.133:8630 | **同一套**，名册里多一行 `mzy` | 不用 |
| 配置下发（nginx `/erpf-private/`） | `/opt/erpf/private/jxqc/` | `/opt/erpf/private/mzy/` | 不用（加一个目录、map 加一行） |
| 模型密钥（`llm.yaml`） | 扁平、全公司统一 | **同一把** | 不用 |
| 明言大脑手机端服务器（客户 / 会话记录两页） | 同一台 ECS 的 8650 | **同一份**，按账号分 | 不用 |
| **公司数据库** | RDS `rm-2zer…`，库 `jxqchrm2026`（与若依共库） | **新 RDS 实例 + 新库**（只有 `erpf_*` 表，没有若依） | **要开** |
| **文件桶** | OSS `mzy-erpf-files`（oss-cn-beijing，私有） | **新私有桶** | **要开** |

公司判别键照旧是 glassauth 名册的 `server_id`（令牌里的 `s`）：给明之言起一个标识 **`mzy`**。
客户端一个字不用改——它只认登录时下发的那几份配置，库与桶换成谁的就连谁的（`bll/auth/provision._BUNDLE`）。

**与锦绣前程那条路唯一不同的一点**：这个库里**没有综合管理系统（若依）的表**。程序这一侧本来就兜住了
（设置页「同步综合管理系统」与 AI 查客户财务会如实说「表不存在」，JX 号去若依查不到就当查不到，见第 6 节），
但**建表 / 授权 / 冒烟那三个脚本原先把若依那几张写死在里面**——这次加了 `--no-ruoyi`（第 2 节）。

---

## 1. 阿里云里要开通的（都在明之言自己的阿里云账号下）

### 1.1 RDS MySQL：一个新实例（用户原话「独立的 RDS」）

| 项 | 怎么选 | 为什么 |
|---|---|---|
| 产品 | 云数据库 RDS **MySQL 8.0**（≥ 8.0.13） | 建表语句用了 8.0.13 才有的写法（`tools/db_migrate_to_mysql.py --print-ddl` 文件头）；字符集排序规则 `utf8mb4_0900_ai_ci` 也是 8.0 专属 |
| 系列 / 规格 | 测试用**基础版（单节点）最低档**就够（1～2 核、2 GB 上下，存储 20 GB 起步，按量或包月都行） | 二十几张表、几个人试用，数据量以 MB 计；正式上线再换高可用版 |
| 地域 | 建议与现有那套一样放 **华北 2（北京）**；放别处也行 | 客户端走公网地址直连，ECS 不参与数据流，地域不用对齐任何机器 |
| 网络 | 专有网络 VPC 随便一个；**实例建好后「申请外网地址」** | 工厂 / 办公室 / 家里的电脑都是从公网连 |
| **白名单** | 「数据安全性 → 白名单」加上测试人员的公网出口 IP；人分散、IP 不固定的只能加 `0.0.0.0/0` | 不加白名单一个人也连不上；全开的风险由 SSL + 专用账号强口令兜（锦绣前程那套就是这么跑的） |
| **SSL** | 「数据安全性 → SSL 加密」**开通** | 应用账号是 `REQUIRE SSL` 建的，RDS 不开 SSL 这个账号就连不上；客户端 `db.yaml` 写 `ssl: true`（不给 CA 只加密不校验） |
| 参数 | 都用缺省：`time_zone` 保持 SYSTEM（阿里云就是 +08:00）、`lower_case_table_names=1`、`character_set_server=utf8mb4` | 程序按北京时间对齐共库（`bll/clock.py`），验收时 `db_smoke` 会把会话时区印出来，不是 `+08:00` 就要回来改参数 |
| **建库** | 「数据库管理 → 创建数据库」：库名 **`mzy_erpf`**，字符集 **utf8mb4**，排序规则 **utf8mb4_0900_ai_ci** | 排序规则要与锦绣前程那个库一致：客户名、合同号查重的大小写 / 全半角行为靠它，两家不一样就是两套判法 |
| **高权限账号** | 「账号管理 → 创建账号」建一个**高权限账号**（比如 `mzy_admin`，口令自己定） | 执行建表、建索引、建应用账号用；程序永远不用它（客户端拒收 root 一类账号，`bll/auth/db_provision.py`） |
| 应用账号 `erpf_app` | **不在控制台建**，用第 2 节脚本印出来的 SQL 建（逐表 DML、`REQUIRE SSL`） | 控制台建的普通账号给的是整库权限、也不带 `REQUIRE SSL` |

#### 1.1.1 控制台逐步（2026-10-10 补；控制台改版后菜单名可能略有出入，按意思找）

**买实例**（RDS 控制台 → 实例列表 → 创建实例）：

| 购买页那一格 | 选什么 |
|---|---|
| 计费方式 | 按量付费（测试随时能释放；要稳定用再转包月） |
| 地域 / 可用区 | 华北 2（北京），单可用区 |
| 数据库类型 / 版本 | MySQL / 8.0 |
| 系列 | 基础系列（单节点，没有备节点，最便宜） |
| 存储类型 / 空间 | ESSD 云盘最低档，20 GB |
| 规格 | 通用型里最小那一档（1 核 1～2 GB） |
| 网络 | 专有网络 VPC，没有就让它自动创建；端口留 3306 |
| 时区 / 表名大小写 | 都留缺省（系统时区 = +08:00；表名不区分大小写，与锦绣前程那套一致） |
| 实例名称 | `mzy-erpf-test` |
| 参数模板 / 资源组 / 标签 | 留缺省 |

按量付费的实例顺手打开「释放保护」，免得误点释放。SQL 洞察、审计、数据库代理这些另收费的都不开。

**实例建好之后，在实例详情页依次做五件事**：

1. 「数据库连接」→ **申请外网地址**。拿到 `rm-xxxxxxxx.mysql.rds.aliyuncs.com`，这就是 `db.yaml` 的 `host`；
   内网地址用不上（客户端都从公网连）。
2. 「数据安全性 → 白名单设置」→ 新建一个分组（比如 `erpf-test`）加上测试人员的公网出口 IP
   （本机打开任一「查 IP」网页就看得到；`default` 分组里那个 `127.0.0.1` 等于谁都不放行，别删也别改它）。
   IP 不固定、人分散就只能加 `0.0.0.0/0`，控制台会警告一次，风险由下面的 SSL + 专用账号强口令兜。
3. 「数据安全性 → SSL」→ **开通 SSL**，「受保护地址」选**外网地址**（客户端连的是外网）。
   证书一年一续。2026-11-09 起客户端验这张证书（签的地区 CA 钉在 `bll/store/rds_ca.py`、核主机名），但**不看有效期**，
   漏续照样连得上；受保护地址要一直是外网地址（主机名照它核）。
4. 「账号管理」→ 创建账号 → 账号类型 **高权限账号**，名字 `mzy_admin`，口令自己定、只给管理员。
   一个实例只能有一个高权限账号；它只用来建库、建表、建应用账号，程序永远不用它。
5. 「数据库管理」→ 创建数据库 → 名字 `mzy_erpf`，字符集 **utf8mb4**。
   排序规则控制台不一定给选：表级 DDL 本来就逐张写了 `utf8mb4_0900_ai_ci`（`bll/store/dbapi.py`），库级的不影响。
   想一步到位就在第 2 节执行 DDL 之前先跑 `CREATE DATABASE mzy_erpf CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;`。

**执行建表与授权**（第 2 节印出来的 `ddl.sql` / `grants.sql`）：实例详情页「登录数据库」进 DMS，用 `mzy_admin`，
左边选 `mzy_erpf`，SQL 窗口里先 `USE mzy_erpf;`，把 `ddl.sql` 整份贴进去执行，再贴 `grants.sql`（先把 `<口令>` 换成真口令）。
DMS 不让跑 `CREATE USER` 或嫌语句多时，换任何一个 MySQL 客户端（Workbench / HeidiSQL / Navicat）用外网地址 + `mzy_admin` 连
（自己的 IP 要先进白名单）照样执行。

**`erpf_app` 的口令怎么定**：16 位以上、只用字母和数字。它要写进 YAML（`db.yaml`）与 SQL 的单引号里，
`#` `:` `'` `\` 这类字符会让其中一处读错；客户端拒收空口令与 `TODO` 开头的占位。

**开完交给第 3 节的四样**：外网地址、库名 `mzy_erpf`、`erpf_app` 的口令、端口 3306。高权限账号的口令不进任何 yaml。

> 退一步的做法：不开新实例，在锦绣前程那个 RDS 实例上**另建一个库** `mzy_erpf` + 另一个账号。
> 账号授权是按库逐表给的，两家互相看不见，代码一个字不用改，只是共用实例的 CPU 与存储，而且那个实例
> 在锦绣前程的名下。用户说的是「独立的 RDS」，所以上面按新实例写。

### 1.2 OSS：一个新的私有 Bucket + 一个只管它的 RAM 用户

| 项 | 怎么选 | 为什么 |
|---|---|---|
| Bucket | 名字建议 **`mzy-erpf-test`**（现有那个叫 `mzy-erpf-files`，别混）；地域同 RDS（北京）；存储类型**标准**；**读写权限：私有**；版本控制关；服务端加密可开（OSS 完全托管） | 对象里有单价、客户名、聊天截图，下载一律走带签名的临时 URL（`bll/store/oss.py`），绝不靠公共读 |
| endpoint | 公网地域域名 `oss-cn-beijing.aliyuncs.com`（放别的地域就是 `oss-cn-<地域>.aliyuncs.com`） | 客户端只认 `oss-<地域>.aliyuncs.com` 这种写法（代码级白名单） |
| 不用开的 | 静态网站、CORS、跨区域复制、日志转存、CDN | 桌面客户端直连，不走浏览器 |
| **RAM 用户** | 「访问控制 RAM → 用户 → 创建用户」：**只勾「OpenAPI 调用访问」**（编程访问），拿到 AccessKey ID / Secret，**当场存好**（Secret 只显示一次） | 不要用主账号的 AK；一把 AK 只管一个桶，泄露了也只是这一个桶 |
| **自定义权限策略**（绑到这个 RAM 用户上） | 见下面那段 JSON：只给这一个桶的 `PutObject / GetObject / DeleteObject` | 客户端只做上传、HEAD 查在不在（归 `oss:GetObject`）、下载、删除、签临时 URL；**不给 ListObjects**（现有那把也没有，`oss.py` 文件头记着） |

```json
{
  "Version": "1",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["oss:PutObject", "oss:GetObject", "oss:DeleteObject"],
      "Resource": ["acs:oss:*:*:mzy-erpf-test/*"]
    }
  ]
}
```

#### 1.2.1 控制台逐步（2026-10-11 补；菜单名以控制台当时的为准，按意思找）

**一、建桶**（OSS 控制台 → Bucket 列表 → 创建 Bucket）

| 那一格 | 选什么 |
|---|---|
| Bucket 名称 | `mzy-erpf-test`（全阿里云唯一，被占了就在后面加几位数字；只能小写字母、数字、短横线） |
| 地域 | 华东 2（上海），与 RDS 同地域；别的地域也行，只是 endpoint 跟着变 |
| 存储类型 | 标准存储 |
| 存储冗余类型 | 本地冗余存储（LRS） |
| **读写权限** | **私有** |
| 版本控制 | 不开通 |
| 服务端加密 | 可开「OSS 完全托管」，不开也行 |
| 实时日志、定时备份、传输加速、合规保留 | 都不开 |

建好进 Bucket 的「概览」页，「外网访问」那一行的 Endpoint（形如 `oss-cn-shanghai.aliyuncs.com`，**不带桶名**）就是 `oss.yaml` 的 `endpoint`。
再到「权限控制 → 阻止公共访问」把它打开：挡的是把桶或对象设成公共读，客户端走的带签名 URL 不受影响。

**二、建 RAM 用户并拿 AccessKey**（RAM 访问控制 → 身份管理 → 用户 → 创建用户）

1. 登录名称 `erpf-oss-mzy`，显示名称随意；访问方式**只勾**「使用永久 AccessKey 访问」（有的版本叫「OpenAPI 调用访问」），
   **不勾**「控制台访问」。
2. 创建完当场显示 AccessKey ID 与 AccessKey Secret，**Secret 只显示这一次**，点「下载 CSV」或当场复制存好。
   没在创建时勾的，到用户详情「认证管理 → AccessKey → 创建 AccessKey」也能拿。
3. 这个 RAM 用户别加进任何用户组、别授 `AliyunOSSFullAccess` 这类系统策略——下面那条自定义策略就够了。

**三、建自定义策略并绑给它**（RAM → 权限管理 → 权限策略 → 创建权限策略 → 脚本编辑）

名字 `erpf-oss-mzy-rw`，内容：

```json
{
  "Version": "1",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["oss:PutObject", "oss:GetObject", "oss:DeleteObject"],
      "Resource": ["acs:oss:*:*:mzy-erpf-test/*"]
    }
  ]
}
```

桶名改成实际建的那个。然后回到用户 `erpf-oss-mzy` →「权限管理 → 新增授权」→ 选「自定义策略」里的 `erpf-oss-mzy-rw` → 确定。
为什么只有这三条：客户端做的是上传、HEAD 查对象在不在（归 `oss:GetObject`）、下载、删除、给人签临时下载 URL（也是 GetObject），
不列桶、不碰桶设置；现有那把 AK 同样没有 ListObjects（`bll/store/oss.py` 文件头记着）。

**四、交出来的四样**：endpoint、桶名、AccessKey ID、AccessKey Secret。
放进 `/opt/erpf/private/mzy/oss.yaml`（`enabled: true`、`key_prefix: erpf/blobs/`、`fetch_hosts: []`），
各机点「刷新配置」；验收 `tools/oss_smoke.py`（传、查、取、签、删一个小对象）。

### 1.3 不用新开、也别动的

- **ECS**（106.15.230.133）：账号服务、配置下发、下载页、明言大脑手机端都在它上面，**照用**。
- **百炼 / DeepSeek 的 key**：`llm.yaml` 是扁平的、全公司统一（2026-08-31 拍板），测试版也走同一把。
  要单独记账得把 `llm.yaml` 也改成按公司分目录，那是另一笔，这次不做。
- **域名 / 证书**：账号服务仍是明文 HTTP，既有状况，不在这次范围。

### 1.4 开完要记下来交给第 3 节用的

RDS 外网地址（`rm-xxxxxxxx.mysql.rds.aliyuncs.com`）、库名、高权限账号与口令（只给管理员）、
`erpf_app` 的口令（自己定，第 2 节建账号时用）、桶名、endpoint、RAM 用户的 AK ID / Secret。
**这几样只落在服务器 `/opt/erpf/private/mzy/` 与登录后各机数据盘的 `config/` 里，不进 git、不进聊天记录。**

---

## 2. 建表与授权（开发机上跑脚本，用 DMS 或任何 MySQL 客户端以高权限账号执行）

```bat
.venv\Scripts\python.exe tools\db_migrate_to_mysql.py --print-ddl                 > ddl.sql
.venv\Scripts\python.exe tools\db_migrate_to_mysql.py --print-grants --no-ruoyi --db mzy_erpf --user erpf_app > grants.sql
```

- `ddl.sql`：全部 `erpf_*` 表（**必需的 + 可选的一起建**，含知识页、收件箱、规则中心那几张；张数以脚本输出为准，
  别照别处抄死的数字）+ 索引 + 最后那条全文索引。先 `USE mzy_erpf;`。索引已存在报 1061 可忽略。
- `grants.sql`：先把 `<口令>` 换成 `erpf_app` 的真口令再执行。**`--no-ruoyi` 不能漏**：不带它脚本照锦绣前程那条路
  印若依那十一张的 `GRANT SELECT`，这个库里没有那些表，MySQL 对不存在的表做表级 GRANT 直接报 1146、后面整段中断。
- `--db` / `--user` 不带就按脚本缺省值印（那是锦绣前程的库名），照抄会授错库。

验收（登录过 `mzy` 的机器上，第 4 节之后）：

```bat
.venv\Scripts\python.exe tools\db_migrate_to_mysql.py --check      # 表、列、索引都齐了
.venv\Scripts\python.exe tools\db_smoke.py --no-ruoyi               # 连上、版本、会话时区 +08:00、每张 erpf_* 表 0 行
.venv\Scripts\python.exe tools\oss_smoke.py                         # 传一个小对象、查、取、签 URL、删
```

**`--check` 不查授权**，授没授要在应用里真存一次（「公司知识」页随便存一页）才知道（同 `docs/装机与部署.md` 4.6）。

---

## 3. 公司服务器（ECS，root）

照 `docs/账号系统上线_管理员落地.md` 第 2、3、7、8 节接锦绣前程那一遍，换成 `mzy`。脚本 `tools/setup_private_routing.sh`
（**先演练再 `--apply`**；它建目录、收权限、把 map 要加的那一行和 location 的现状印出来给人核对，**不替你写 yaml、不替你改 map**）。

### 3.1 名册里加一行

```bash
cd /opt/glassauth && .venv/bin/python -m server.manage_accounts server-add --id mzy -n 上海明之言玻璃技术有限公司 --base-url "TODO(plant)"
```

打印出来的密钥就是 `mzy` 的 `cloud_secret`。`base_url` 是「打分服务地址」，明之言没有，照锦绣前程写 `TODO(plant)`（ERPF 不读它）。

### 3.2 五份配置放进 `/opt/erpf/private/mzy/`（640 root:www-data，目录 750）

| 文件 | 必须 | 照哪份模板 | 要填的真值 |
|---|---|---|---|
| `auth.yaml` | 是 | `config/auth.example.yaml` | `enabled: true`、`server_id: mzy`、`cloud_secret: <3.1 印的>`、`base_url: http://106.15.230.133`；**不写** `maintenance` / `credential_path` / `data_root`（带了客户端整份拒收） |
| `db.yaml` | 是 | `config/db.example.yaml` | `engine: mysql`、`host: rm-….mysql.rds.aliyuncs.com`、`port: 3306`、`database: mzy_erpf`、`user: erpf_app`、`password`、`table_prefix: erpf_`、`ssl: true` |
| `oss.yaml` | 是 | `config/oss.example.yaml` | `enabled: true`、`endpoint: oss-cn-beijing.aliyuncs.com`、`bucket: mzy-erpf-test`、AK ID / Secret、`key_prefix: erpf/blobs/`、`fetch_hosts: []` |
| `company.yaml` | 可选 | `config/company.example.yaml` | `server_id: mzy`、`name: 上海明之言玻璃技术有限公司`，其余填得出就填、填不出留空（**不写 `TODO(plant)` 以外的编造值**；账号、电话一律加引号）。没有这份：单据上本厂那几格空着并点名 |
| `plant.yaml` | 可选 | `config/plant.example.yaml` | 明之言不是工厂，**可以不放**：收件箱对设备那一段写「判断不了：设备参数还没填」。要测外协判断就照模板填一份 |

客户端对每一份都整份校验（`bll/auth/*_provision.py`），任一条不符一个字不落盘并说原因，所以在服务器上放之前可以先用
客户端本体验一遍（锦绣前程那次就是这么做的）：

```bash
cd /tmp && python3 -c "import sys; sys.path.insert(0,'<仓库>'); from bll.auth.auth_provision import validate_auth_yaml; print(validate_auth_yaml(open('/opt/erpf/private/mzy/auth.yaml',encoding='utf-8').read()))"
```

### 3.3 nginx：map 加一行，location 不动

`/etc/nginx/conf.d/erpf_company_map.conf` 的 `map $erpf_sid $erpf_dir { … }` 里**只加一行** `"mzy" "mzy";`
（逐家精确列名单，别用正则，别整块覆盖——覆盖会把 jxqc 挤成 `_unbound`）。
`snippets/erpf_dist.conf` 里按公司目录的那个 location 已经放行五份 `(auth|db|oss|company|plant)`，接新公司一个字不用动。
改前备份，`nginx -t` 过了才 `reload`。

### 3.4 验（要比内容，不能只看状态码）

```bash
for f in auth db oss company plant llm; do curl -s -o /dev/null -w "$f %{http_code}\n" http://106.15.230.133/erpf-private/$f.yaml; done   # 全部 401
# 用一个默认公司是 mzy 的账号登录拿到 $TOKEN：
for f in auth db oss; do curl -s -H "X-Token: $TOKEN" http://106.15.230.133/erpf-private/$f.yaml | sha256sum; sha256sum /opt/erpf/private/mzy/$f.yaml; done   # 两两相同
curl -s -H "X-Token: $TOKEN_JXQC" http://106.15.230.133/erpf-private/db.yaml | sha256sum   # 锦绣前程的账号取到的仍是 jxqc 那份
curl -s -o /dev/null -w "%{http_code}\n" http://106.15.230.133/erpf/                            # 下载页 200，没弄坏
```

---

## 4. 测试账号怎么发（**客户端现在没有「选公司」的下拉，一个账号登录只落它的默认那一家**）

账号服务那一侧 2026-09-29 已经部署了多公司（`account_servers` 多对多、登录可带 `server_id`、`GET /api/auth/companies`），
但客户端 `bll/auth/service.login` / `provision.login_and_provision` **不传 `server_id`**、设置页也没有公司下拉——
所以一个账号在电脑版上只会落到它的「默认那家」（`accounts.server_id`）。两种做法：

- **A（推荐）：每位测试者发一个新账号，默认公司 `mzy`**，原来的锦绣前程账号不动：
  ```bash
  .venv/bin/python -m server.manage_accounts add -u mzyt_<姓名首字母> -n <姓名> -c 上海明之言玻璃技术有限公司 -m admin --server mzy
  ```
  `-m admin`：测试要看得到单价与金额、能导入成本价表；admin 在知识库 / 规则上的维护与审核能力也自动全有（`bll/auth/caps.py`）。
  密码脚本会印一次，当场转交。
- **B：把现有明之言内部号的默认公司换成 `mzy`**：`set -u <账号> --server mzy`（**这是换不是加**，会撤掉 jxqc 的授权，
  要保留就再 `grant -u <账号> --server jxqc`）。之后那个号在电脑版只能进 `mzy`，要回锦绣前程得再 `set` 回去。
  明言大脑手机端不受影响（它按账号看客户，不按公司目录）。

**不要**把 `shifu01/02/03`、没绑公司的号绑过来——那是 GlassApp 打分那边的。

> 要让一个人在同一台电脑上来回切两家，得做客户端那半截（设置页公司下拉 + `login(server_id=)` + 本机 `exports/`、
> `knowledge/pages.json`、`todos.json` 按公司分目录），见管理员文档第 6 节 ④⑤。这次没做。

---

## 5. 测试机器上

1. **数据盘另起一个 `data_root`**（`config/app.yaml`），别拿一台已经登录过锦绣前程的机器直接登 `mzy`：
   登录会把 `config/{auth,db,oss}.yaml` 整份换成 `mzy` 的（旧的留 `.bak`，里面是锦绣前程的库口令与 AK），
   而 `exports/`、`todos.json`、`使用记录.log`、`knowledge/pages.json` 不分公司、会混在一起
   （`cache/blobs/<桶名>/` 与收件箱缓存按桶 / 按库分开，不会混）。
2. 设置页「账号」登录 → 六行结果：账号、公司数据库、云存储、模型服务「已取回」；本厂资料、工厂能力按第 3.2 节放没放
   写「已取回」或「服务器上还没有」。顶栏身份带 `· 公司 mzy`。
3. 同一页「模型」那一组看「公司数据库」一行：写着 `公司数据库 MySQL：主机 rm-…` 且库名是 `mzy_erpf` 才对；
   写「单机 SQLite」就是 `data_root` 指错了（CLAUDE.md「data_root 写错 = 整个系统静默退回空库」）。
4. 跑第 2 节的三条验收；导一份料单，`erpf_files.oss_key` 非空、OSS 控制台 `erpf/blobs/` 下能看到对象。
5. 验完不用的机器：登出、删数据盘 `config/auth.yaml` 与同目录 `*.bak`（管理员文档 5.5）。

---

## 6. 这个库上会和锦绣前程不一样的几处（都是程序本来就兜着的，列出来免得当 bug 报）

| 功能 | 在 `mzy` 上 | 判据在哪 |
|---|---|---|
| ~~设置页「同步综合管理系统」、AI 工具 `sync_crm`、AI 查客户回款 / 应收~~ | 2026-10-14 若依整套删了，两家都没有了 | — |
| 合同号像 `JX` 加九位数字 | 只认库里的订单与导进来的生产任务单（2026-10-14 起两家一样，不再去若依查号） | `bll/store/order_ops.external_order_exists` |
| 资源页「导入客户资料表」、客户页「双端同步」 | 照常（都不碰若依） | — |
| AI 收件箱「工厂能不能做」 | 没放 `plant.yaml` 就「判断不了：设备参数还没填」 | `bll/inbox/capability.py` |
| 知识库 | 随包的 17 条规则照用；公司知识、参考资料、我的记忆从空开始（表在第 2 节建了） | `bll/knowledge/` |
| 单据上本厂那几格 | 没放 `company.yaml` 就空着并点名 | `bll/company.py` |

---

## 7. 回退与收尾

- 服务器：map 去掉 `"mzy"` 那一行（`nginx -t && reload`），`/opt/erpf/private/mzy/` 整个删掉，名册行留着无害
  （`manage_accounts` 没有 server-del；真要删直接 `sqlite3 accounts.db "DELETE FROM servers WHERE server_id='mzy'"`，先停掉绑着它的账号）。
- 阿里云：RDS 实例释放前**先导一份备份**（控制台「备份恢复 → 下载」或 `mysqldump`），桶要先清空对象才删得掉。
- 测试账号：`manage_accounts disable -u <账号>`。

---

## 7.5 落地记录（2026-10-10 深夜 / 服务器时间 10-11 上午；用户「你把能做的工作都做了，我授权」）

**RDS 实际开在上海（cn-shanghai），不是上面建议的北京**，无妨：客户端走公网地址直连，地域不用对齐。
外网地址 `rm-uf6is0541x1k5r06p3o.mysql.cn-shanghai.rds.aliyuncs.com`，MySQL 8.0.36，会话时区 +08:00，SSL 开着
（`have_ssl YES`，连接走 ECDHE），`lower_case_table_names=1`；库 `mzy_erpf` 用户在控制台已建成 utf8mb4 / utf8mb4_0900_ai_ci
（实例级 `character_set_server` 是 utf8mb3，无妨：表级 DDL 自带 utf8mb4）。

| 步 | 做了什么 | 验证 |
|---|---|---|
| 1 | **客户端白名单修正**：`bll/auth/db_provision._ALLOWED_HOST_SUFFIXES` 原先只认 `.mysql.rds.aliyuncs.com`，这台的地址是 `.mysql.cn-shanghai.rds.aliyuncs.com`（地域夹在中间），`host_allowed` 实查 False、下发下来会整份拒收；放宽到 `.rds.aliyuncs.com`，后缀前面要是真主机名 | `tests/test_db_provision.py`；**0.14.0 及以前的客户端仍会拒收这台 RDS 的 db.yaml，测试版要等带这条修正的下一版** |
| 2 | 用 `mzy_admin` 在 `mzy_erpf` 建了 **32 张 `erpf_*` 表 + 52 条索引**（含规则中心那五张；DDL 取自当天工作区，里面有别家会话没提交的改动——发版前再跑一次 `--check`） | `--check`：表、列、索引都齐 |
| 3 | 建 `erpf_app@%`，`REQUIRE SSL`（`ssl_type ANY`），24 位字母数字口令；`--print-grants --no-ruoyi` 那 32 条 GRANT 逐条执行：128 条表级权限、0 条库级、若依 0 条 | 开发机沙箱里 `db_smoke --no-ruoyi` 全部通过、`validate_db_yaml` 通过 |
| 4 | glassauth 名册 `server-add --id mzy -n 上海明之言玻璃技术有限公司 --base-url "TODO(plant)"`（密钥 `0b8f32…`） | `server-list` 两行 |
| 5 | `/opt/erpf/private/mzy/{auth,db}.yaml`（640 root:www-data，目录 750）；`auth.yaml` 的 `cloud_secret` 由服务器上的脚本从名册读出来填 | sha256 `f96f5274…` / `02a8ac39…`；占位符 0 处 |
| 6 | nginx map 加 `"mzy" "mzy";`（备份 `/etc/nginx/backups/erpf_company_map.conf-20261011-111335`），`nginx -t` 过、reload | 不带令牌取六份全 401；下载页 200 |
| 7 | 账号：新建 `mzytest`（admin，默认公司 mzy，口令已交用户）；`mzylhw` / `mzylyc` / `mzylzy` / `mzywmx` 四个内部号 `grant --server mzy`（默认仍 jxqc，电脑版照旧落锦绣前程，等客户端有了公司下拉才用得上） | `companies -u` |
| 8 | **端到端**：开发机沙箱 `data_root` 里 `login_and_provision("mzytest")` → 账号 / 公司数据库 / 模型服务「已取回」，云存储 / 本厂资料 / 工厂能力「服务器上还没有」→ 身份 admin · 公司 mzy · 三项维护能力 → `connection_status` mysql / cloud / `mzy_erpf` → 登出、沙箱删除 | 开发机自己（jxqc）的会话取回的 db.yaml 仍是 jxqc 那份（sha256 `cac5ab27…` 对上） |

| 9 | **OSS（10-11）**：用户开了私有桶 `mzy-erpf-test`（上海，`oss-cn-shanghai.aliyuncs.com`）与只管它的 RAM 用户；开发机沙箱先用那把 AK 跑 `oss_smoke`（传 / HEAD / 取回对内容 / 签 10 分钟 URL / 删，全过）、`validate_oss_yaml` 通过，才放 `/opt/erpf/private/mzy/oss.yaml`（640 root:www-data，`key_prefix: erpf/blobs/`、`fetch_hosts: []`） | 不带令牌 401；沙箱再登一次 `mzytest`：「云存储：已取回并存到本机」，取回的 sha256 `942ab26b…` 与服务器那份相同，`oss.status_text` 报对桶与 endpoint；登出、沙箱删除 |

| 10 | **0.15.0 发出去之后用户在开发机上登 `mzytest`，客户端拒连：「公司数据库里本程序的表缺列：files.oss_key」**。根因是建库脚本：`--print-ddl` 只印 CREATE TABLE，`files.oss_key` 这种「老库补列」只在 `db._ADDED_COLUMNS` 里、CREATE 里没有；`--check` 又只核 CREATE 里的列，于是新库说「都齐了」而 `verify_schema` 逐列核的正是 `_ADDED_COLUMNS`。用 `mzy_admin` 给 `erpf_files` 补了 `oss_key`（`_ADDED_COLUMNS` 里只缺这一列）；脚本改成 `--print-ddl` 多印一段「补列」（只印 CREATE 里没有的那几列）、`--check` 也核这一组 | 沙箱再登一次 `mzytest`：`db.connect()` 过 `verify_schema`，`connection_status` 指 `mzy_erpf`；锦绣前程库用备份的 db.yaml 只读 `--check`（含补列）也齐；`tests/test_second_company_tools.py` 两条新用例 |

口令与密钥都没进 git（`erpf_app` 的口令只在 `/opt/erpf/private/mzy/db.yaml` 与 RDS 上，OSS 的 AK 只在 `/opt/erpf/private/mzy/oss.yaml`；
服务器与本机的临时文件已删）。**接下一家公司建库时**：`--print-ddl` 整份执行（含最后那段补列），再 `--check` 一遍，两样都过才算建好。

**还没做的**：① `company.yaml` / `plant.yaml` 没放（可选）；② 测试账号只发了 `mzytest` 一个，其余照第 4 节 A 发；③ **发版**：白名单那条修正在仓库里，
装着 0.14.0 的机器登 `mzytest` 会把 db.yaml 拒收、落回单机 SQLite，下一版发出去之前测试版进不了库（云存储那份老客户端收得下，但没有库就没有文件记录）。

## 8. 这次改了什么（仓库里）

| 文件 | 改了什么 |
|---|---|
| `tools/db_migrate_to_mysql.py` | `--print-grants --no-ruoyi`：只授 `erpf_*`，若依那十一张不印（缺省不变） |
| `tools/db_smoke.py` | `--no-ruoyi`：若依表不试读、不算问题 |
| `tools/setup_private_routing.sh` | 改成「接下一家公司」的样子：五份配置逐份检查（前三必有、后两可选）、nginx 那段改成真机现在的五份正则、冒烟多比 sha256 |
| `tests/test_second_company_tools.py` | 锁上面三样 |
| `bll/auth/db_provision.py` | RDS 主机白名单 `.mysql.rds.aliyuncs.com` → `.rds.aliyuncs.com`（地域夹在中间的新式地址也认；后缀前面得是真主机名），`tests/test_db_provision.py` 锁 |
| `docs/账号系统上线_管理员落地.md` 第 6 节、`docs/发版与运维.md`、`docs/claude/平台/11-账号与权限.md`、`config/db.example.yaml` | 指路到本文 / 说明没有若依的库也行 |

**没做的**：客户端选公司（第 4 节那段）；`llm.yaml` 按公司分；按公司下发单据模板；给测试版在界面上标「测试版」（没要）。

## 9. 2026-11-15 分家那一笔

- **AI 规则**：锦绣前程生效的公司共享规则 48 条抄进 `mzy_erpf`（`tools/copy_company_rules.py`），抄完各管各的。
- **模型密钥**：明之言用自己的百炼 key（`/opt/erpf/private/mzy/llm.yaml`，nginx 按公司目录发 llm.yaml），网页版同链到它。
- **明言大脑服务器**：`mzy/auth.yaml` 写 `brain_base_url: https://106.15.230.133/sales-mzy`（1.15.0 起电脑版、网页版都认）。
- **本厂资料**仍没放（`company.yaml`）：单据上本厂那几格空着并点名；Word 合同上不再有锦绣前程的 logo（模板里只剩空白占位图）。
- 同一台电脑先后登录两家：本厂资料、规则快照不再串用（见《账号系统上线_管理员落地》第 15 节、CLAUDE.md「公司分家」）。
