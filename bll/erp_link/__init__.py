"""与「锦绣前程综合管理系统」（若依，MySQL）联动：只读对方的表，镜像进 ERPF 自己的表（2026-09-05）。

拍板（docs/锦绣前程综合管理系统_结构说明.md 第十节）：ERPF 与它共库；ERPF **只读** 5 张若依表、
**零写入**；客户以 CRM 为准；单号以 LKD ERP 的 JX 号为准（只采用不生成）。

模块
----
- customers.py   tb_hrmcrm_customer → customers（补 crm_customer_id）
- orders.py      tb_hrmpdteam_order / tb_api_erp_bupian → orders（采用 JX 号）+ 图纸 URL → files
- drawings.py    云端图纸的登记（取件主机名单在 blobs.fetch_hosts，随登录按公司下发）
- follow_ups.py  tb_hrmcrm_follow_up → chat_messages（source='crm_follow_up'，只读镜像）
- sync.py        sync_all：三步各自容错，返回中文汇总

口径
----
- 全部 SQL 是标准写法，SQLite 与 MySQL 都能跑：测试在 SQLite 里建同名的若依表当替身。
- 每一步都幂等：按 CRM 编号 / 单号 / follow_id 去重，重复同步不重复插。
- 对方表读不了（没共库、没授权、表名变了）如实说，不猜、不静默跳过（铁律 3）。
- 本包**没有任何删除**；AI 工具 sync_crm 只走确认卡片后调 sync_all。
"""
