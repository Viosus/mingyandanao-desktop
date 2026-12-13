# 中融玻璃（zr）· ERP 数据库上云迁移信息（2026-12-10 核对自现网）

给中融员工迁移「锦绣前程综合管理系统（若依）」数据库用。**密钥不写明文**：口令找管理员要，或到 RDS 控制台重置。

## 一、目标 RDS：中融自己的实例（不动 `zr_erpf`，新库并进去）

| 项 | 值（2026-12-10 现网核对） |
|---|---|
| 外网地址 | `rm-uf6k54712gbo2fs5vho.mysql.cn-shanghai.rds.aliyuncs.com` |
| 端口 | 3306 |
| 版本 | MySQL 8.0.36，地域：华东·上海 |
| 会话时区 | +08:00 |
| lower_case_table_names | 1（表名不区分大小写） |
| SSL | 实例不强制；`erpf_app` 账号带 `REQUIRE SSL`；迁移连接建议一律开 SSL |
| 实例默认字符集 | `utf8mb3` —— **建库必须显式写 utf8mb4**（见下），已有的 `zr_erpf` 就是 utf8mb4 / utf8mb4_0900_ai_ci |
| 现有库 | 只有 `zr_erpf`（明言大脑电脑版的 40 张 `erpf_*` 表，**别动**） |
| 现有账号 | `zr_admin@%`（高权限，迁移用这个）、`erpf_app@%`（明言大脑专用，只碰 `erpf_*`，**别动**） |

## 二、迁移账号

- 用 **`zr_admin`**（高权限：能建库、建账号、授权、导入）。口令找管理员要；建议迁移完成后到控制台**重置成随机长口令**。
- `erpf_app` 不能用于迁移：它只有 `zr_erpf` 40 张表的增删改查，没有建库权。
- 可选更稳的做法：用 `zr_admin` 临时建一个专用迁移账号（如 `zr_mig@%`，`REQUIRE SSL`），迁移完删掉。

## 三、目标库规划

1. 在实例里**新开一个库**给综合管理系统（名字建议沿用源库名，如 `jxqchrm2026`；与 `zr_erpf` 并存，和明言测试版当年共库一个模式）：
   ```sql
   CREATE DATABASE IF NOT EXISTS `jxqchrm2026` DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
   ```
2. 明言大脑对综合管理系统的表**零读取、零写入**（2026-10-14 起的口径），两边共实例互不影响。
3. 综合管理系统的应用账号也在 RDS 上重建：名字、权限照源库那个账号逐条授（`REQUIRE SSL` 建议加上），
   库名带上：`GRANT ALL PRIVILEGES ON jxqchrm2026.* TO '<应用账号>'@'%' REQUIRE SSL;`（权限范围照源库，别照抄 ALL）。

## 四、迁移步骤（二选一）

### A. 逻辑迁移 mysqldump（中小库、能接受短停写，推荐）

1. 源库导出（在源库所在服务器上）：
   ```bash
   mysqldump -h<源主机> -P3306 -u<源账号> -p \
     --single-transaction --routines --triggers --events \
     --hex-blob --default-character-set=utf8mb4 \
     --set-gtid-purged=OFF <源库名> > erp_dump.sql
   ```
   - `--default-character-set=utf8mb4`：防中文乱码；
   - 导出文件里的 `DEFINER=xxx@xxx`（视图/触发器定义人）要替换掉，RDS 没有同名账号会导不进去：
     `sed -i 's/DEFINER=[^*]*\*/\*/g' erp_dump.sql`（Windows 用文本编辑器批量替换）。
2. 目标建库（见上一节，用 `zr_admin` 连 RDS 执行）。
3. 导入（迁移机上，先确认迁移机出口 IP 已加白名单）：
   ```bash
   mysql -h rm-uf6k54712gbo2fs5vho.mysql.cn-shanghai.rds.aliyuncs.com -P3306 -uzr_admin -p \
     --default-character-set=utf8mb4 --ssl-mode=REQUIRED <库名> < erp_dump.sql
   ```
   客户端（Navicat / DBeaver）里对应勾选「使用 SSL」。
4. 建应用账号、授权（照源库权限，见第三节），应用改连 RDS 地址跑通。

### B. 阿里云 DTS（数据量大 / 要在线迁移不断业务）

控制台 → 数据传输 DTS → 创建「自建 MySQL → RDS MySQL」迁移任务：全量 + 增量、最后切流。
需要源库给 DTS 一个可访问的入口（公网 / 专线 / VPN）和一个有复制权限的账号（`REPLICATION SLAVE` 等）。

## 五、切换与验证清单

1. 表数一致：`SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='<库名>';` 两边对。
2. 关键表行数一致（逐表 `SELECT COUNT(*)` 抽查 + 总和对比）。
3. 应用账号从迁移机连 RDS：登录、增删改查、事务各试一次。
4. 源库设只读（`SET GLOBAL read_only=1`）后再让应用切到 RDS，防止双写丢数据。
5. 切完观察几天，源库备份留档后再下线。

## 六、本实例的坑（提前避）

| 坑 | 应对 |
|---|---|
| 连不上（TCP 超时） | 几乎都是**白名单**：先把迁移机的公网出口 IP（浏览器开 `myip.ipip.net` / `ip.3322.net` 查）加进 RDS 白名单再试。当前白名单已有：开发机出口、公司服务器 106.15.230.133、移动网段 `223.73.140.0/22`、`120.237.141.0/24`；中融办公室若另有固定 IP 也要加 |
| 中文乱码 | 导出、导入连接都带 `--default-character-set=utf8mb4`；建库显式 utf8mb4（实例默认 utf8mb3） |
| 大小写 | 实例 `lower_case_table_names=1`；源库若也是 1 无碍，若源库是 0，先确认应用 SQL 不依赖大小写 |
| sql_mode | 实例带 `ONLY_FULL_GROUP_BY`：若依 4.x 正常；老系统有老 SQL 的先在测试库跑一遍 |
| 无 SUPER | RDS 没有 SUPER 权限：导出里的 `DEFINER` 必须清掉（见四-A-1）；`SET GLOBAL` 也动不了，只读切换用账号/应用层做 |
| GTID | `--set-gtid-purged=OFF`（见四-A-1），否则导入报 GTID 错 |

## 七、迁移后

- 明言大脑电脑版**不用改任何东西**（它只读 `erpf_*`，综合管理系统表零读取的口径不变）。
- 以后若想让明言大脑读 ERP 数据（比如财务那几张表的只读口径），是另一个功能，先谈再动。
