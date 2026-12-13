# 中融玻璃（公司标识 zr）· 独立 RDS 与 OSS 落地记录（2026-12-08）

**这一家是「佛山市中融昊特玻璃有限公司」**（用户 12-08：中融其实有三家公司，这次是中融昊特）。公司标识 `zr` 给它用了，另两家以后另起标识。

上线计划见用户桌面《中融玻璃_明言大脑上线计划.pdf》（2026-12-02）。做法照《明之言测试版_独立RDS与OSS落地.md》，换成 `zr`。
**密钥一律不写在这里**：明文在 `docs/accesskey和apikey/`（整个目录 git 忽略），服务器上在 `/opt/erpf/private/zr/`。

## 1. 阿里云（用户在控制台开的，明之言账号下）

| 项 | 值 |
|---|---|
| RDS | MySQL 8.0.36，上海，外网地址 `rm-uf6k54712gbo2fs5vho.mysql.cn-shanghai.rds.aliyuncs.com`，会话时区 +08:00，`lower_case_table_names=1`，SSL 开着 |
| 库 | `zr_erpf`（utf8mb4 / utf8mb4_0900_ai_ci） |
| 高权限账号 | `zr_admin`（只给管理员；**2026-12-08 它的口令在一次会话的对话里露出来过，建议到控制台重置成随机长口令**） |
| RDS 白名单 | 用户加了开发机出口与公司服务器 106.15.230.133；中融办公室的固定出口 IP 等他们给 |
| OSS | 私有桶 `zr-erpf-files`，上海，`oss-cn-shanghai.aliyuncs.com`；RAM 子账号只许 `zr-erpf-files/*` 的 Put / Get / Delete |
| 百炼 | 中融自己的业务空间 key（`sk-ws-` 开头），已授权 `qwen4-max`、`kimi-k3`、`text-embedding-v4` |

## 2. 做了什么（2026-12-08，用户「都干好了，服务器那一步也做了吧」）

| 步 | 做了什么 | 验证 |
|---|---|---|
| 1 | 开发机用 OSS 那把钥匙跑 `oss_smoke`（业务分区 + `--kb` 知识库分区），测试对象都删了 | 上传 / HEAD / 取回对内容 / 签 URL / 删全过；同一把钥匙访问 `mzy-erpf-test` 返回 403（只管中融的桶） |
| 2 | 百炼 key 三个模型各调一次（几个 token） | 一开始全 403「Model access denied」（新业务空间没授权模型），用户授权后三个都 200 |
| 3 | 用 `zr_admin` 执行 `--print-ddl` 整份（40 张表 + 62 条索引 + 全文索引 + 末尾补列 `files.oss_key`） | 建表前 0 张；104 条全执行，0 条跳过 |
| 4 | 建 `erpf_app@%`（`REQUIRE SSL`，24 位随机口令），`--print-grants --no-ruoyi --db zr_erpf` 的 40 条逐表 DML | `SHOW GRANTS` 只有 40 条表级 + 默认的 USAGE；`--check` 表 / 列 / 索引都齐；应用账号过 `verify_schema`、写一行回滚、建表被拒 1142 |
| 5 | glassauth 名册 `server-add --id zr -n 中融玻璃 --base-url "TODO(plant)"`（验签密钥在服务器上现生成、直接写进 auth.yaml）；改前备份 `/opt/glassauth/backup/accounts-20261208-203803-before-zr.db` | `server-list` 三行 |
| 6 | `/opt/erpf/private/zr/{auth,db,oss,llm}.yaml`（目录 750、文件 640 root:www-data）；db / oss / llm 三份先在开发机过客户端校验再经 ssh 标准输入传上去 | 不带令牌六份全 401；锦绣前程 `jxqc/db.yaml` 指纹 `cac5ab27…` 没变 |
| 7 | 测试账号 `zrtest`（admin，默认公司 zr，口令在 `docs/accesskey和apikey/中融测试账号.txt`；北京 2026-12-12 照用户指定改过一次密码——本人改密码那条路、沙箱里登录改的，那份文件同时换成新的） | — |
| 8 | nginx `erpf_company_map.conf` 加 `"zr" "zr";`（备份 `/etc/nginx/backups/erpf_company_map.conf-20261208-203803-before-zr`），`nginx -t` 过了才 reload | 下载页 200 |
| 9 | **端到端**：开发机沙箱数据目录里 `login_and_provision("zrtest")` | 账号 / 库 / 云存储 / 模型「已取回」，本厂资料、工厂能力「服务器上还没有」；身份 admin · 公司 zr；`connection_status` mysql / cloud / `zr_erpf`；`db.connect()` 过；沙箱删除、真数据盘没动 |
| 10 | 隔离 | zrtest 取 `/erpf-private/db.yaml` 拿到的是 zr 那份；访问 `/sales/`、`/sales-mzy/` 都 403「该账号不属于本公司」 |

## 2.5 同日第二步：手机端实例 + 网页版后台（用户「网页版进程要开，app 可以发一版」）

| 步 | 做了什么 | 验证 |
|---|---|---|
| 11 | 名册改全称 `佛山市中融昊特玻璃有限公司`（备份 `accounts-20261208-214131-before-zr-name.db`），`zrtest` 的公司名同改（手机端按「账号公司名 = share_with_company」放开全公司客户） | `server-list` |
| 12 | 网页版进程 `brain-web@zr`（:8662，数据盘根 `/opt/brain-web/data/zr`，四份配置链到 `/opt/erpf/private/zr/`，dwg.yaml / web.yaml 照 mzy），每日备份 timer 同开；**没加进 `brain_web_map.conf`**——只当手机的后台（报价、审几个文件、审单读文件、车间都经本机桥交给它），浏览器进不来 | health `company: zr`；浏览器带 `brain_company=zr` 落到 jxqc 进程 |
| 13 | 手机端实例 `/opt/sales-zr`（:8652、`/sales-zr`）：代码从 `/opt/sales` 同步，真配置由 mzy 那份逐格改（server_id / private_dir / 桥 8662 / 端口 / 公网路径 / 公司名），去掉 MY 订单号格式、订单号前缀改 JX、合同条款拿掉、**合同供方代表原是明之言的人，改回占位**；热词表照锦绣前程那份、公司名那一条换成「中融昊特」；百炼 key 同另两台（明之言那把，热词表 ID 建在那个账户下） | 体检 `check_company_isolation` 对 mzy、对 jxqc 都 0 个问题 |
| 14 | systemd `sales-zr.service`、nginx `snippets/nginx_sales_zr.conf`，两个 443 / 80 站各 include 一行（备份在 `/etc/nginx/backups/*-20261208-214131-before-sales-zr`），`nginx -t` 过了才 reload；cron 加每日备份（3:30）与识别自学（2:20），crontab 备份 `/root/crontab.20261208-214433.before-sales-zr.bak` | — |
| 15 | auth.yaml 加 `brain_base_url: "https://106.15.230.133/sales-zr"`（备份 `auth.yaml.20261208-214131-before-brain.bak`） | 沙箱登录取回的地址是 `/sales-zr` |
| 16 | 外网验：zrtest 经 `/sales-zr` 登录、读客户 / 会话记录 / 待办、报价桥 200；经 `/sales` 登录 403（App 据此换下一家）；锦绣前程的会话进 `/sales-zr` 403 | — |

手机仓库那一半（`publish_app.sh` 认 zr、`publish_sales_zr.sh`、`sales-zr.service`、`nginx_sales_zr.conf`、App `companyServers` 加 `/sales-zr`、1.34.1+55）记在那边的 `server/deploy/DEPLOY.md`。

## 3. 有意没写的 / 还没做的

- **company.yaml 没放**：要中融的公司全称、地址、电话、开户行账号、诉讼法院、合同话术、订单号格式（上线计划 3.1）。
  放的时候**一并写 `data_flows: {parsex: false}`**，等中融书面同意「文档解析服务兜底」（上线计划 3.6 第 2 条）再去掉。
  没有这一份之前单据上本厂那几格空着并点名。
- **发正式账号时 `-c` 写全称 `佛山市中融昊特玻璃有限公司`**，一字不差（手机端客户共享按它比）。
- 手机端那台的订单号前缀、合同供方 / 收款、合同条款都是占位：中融的资料到了，company.yaml 放好之后供方与收款会从它取；订单号格式与条款改 `/opt/sales-zr/server/config/sales_config.yaml`。
- plant.yaml：可以不放，设备参数上线后在明言AI「填设备参数」里问卷记。
- 网页版要对中融的人开放时：`brain_web_map.conf` 加一行 `zr 8662;`、`brain-web@.service` 的 port.env 那一行加上 zr（`tests/test_web_unit_isolation.py` 对着 map 核），仓库里那两份一起改。
- 绘图标准（`docs/绘图标准-中融玻璃/标准.json`）**北京 2026-12-09 21:02 已进中融公司库**（`zr_erpf`，规则 `drawing-standard` 第 1 版、当场生效，
  用 `zrtest` 在开发机沙箱数据盘根里登录后走 `bll/dwg/draw/company.save`，同设置页「绘图标准」→「从文件导入」→「保存」；会话已注销、沙箱已删）。
- AI 规则初版、出单格式标记：等中融的资料与账号。
- 正式账号按人员名单发（`manage_accounts add ... --server zr`）；**中融正式上线后停用 `zrtest`**（`disable -u zrtest`）。
  **2026-12-09 北京 20:53 先发了五个**（用户「给中融创一个管理员账号和4个高级账号」，没给名单）：`zradmin`（管理）、`zr01`～`zr04`（高级），
  `-c 佛山市中融昊特玻璃有限公司 --server zr`，准入清单都只有 zr；密码当场交给用户，这里与服务器上都不留（先是脚本生成的 10 位随机密码；同日 21:00 用户「密码都改成zr@****的格式」，
  `resetpw --password` 改成「zr@ + 4 位随机数字」、每个号不一样，改前备份 `accounts-20261209-210031-before-zr-pw.db`）。
  姓名是占位（「中融管理员」「中融用户1～4」），拿到人员名单后 `set -u <账号> --name <姓名>`。改前备份 `/opt/glassauth/backup/accounts-20261209-205302-before-zr-accounts.db`。
- 全部做完之后删掉 `docs/accesskey和apikey/` 里的明文（服务器上已有，RDS 高权限口令另记在管理员那里）。

## 4. 回退

- nginx：map 删 `"zr"` 那一行（或拷回上面的备份），`nginx -t && systemctl reload nginx`。
- `/opt/erpf/private/zr/` 整个删掉。
- 名册：`sqlite3 /opt/glassauth/accounts.db "DELETE FROM servers WHERE server_id='zr'"`，先 `disable -u zrtest`（或拷回上面的库备份，注意会丢掉之后的账号改动）。
- RDS：库里只有空表，释放实例前不用备份；OSS 桶里没有对象。
- 手机端：`systemctl disable --now sales-zr`，两个站里 `include snippets/nginx_sales_zr.conf;` 那一行删掉（或拷回上面的备份）、
  `nginx -t && reload`，crontab 拷回备份；auth.yaml 拷回 `before-brain` 那份。App 里那一行留着无害（那台不在时登录换下一家）。
- 网页版后台：`systemctl disable --now brain-web@zr brain-web-backup@zr.timer`。
