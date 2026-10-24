# -*- coding: utf-8 -*-
"""厂里的时间：全系统统一走北京时间（UTC+08:00），**不跟客户端机器的时区走**。

为什么要有这个模块（2026-09-11 用户：「走北京时间就行，但是我不会去动本机时间」）
--------------------------------------------------------------------------------
业务时间戳有两个产地，从前谁也没保证过它们同步：
- **云库那边**：`created_at` / `updated_at` / `change_log.at` 的默认值最终都走 MySQL 的
  `NOW()`，实查 `@@session.time_zone` = `+08:00`，所以库里存的一直是北京时间；
- **客户端这边**：Python 的 `datetime.now()` 跟**机器时区**走。

两者只要不在同一个时区就对不上。2026-09-11 实测：这台开发机在美东（-04:00），
库端 `NOW()` 与本机 UTC 只差 1 秒（**两个钟都是准的**），但墙上时间差 12 小时
（8 −(−4)）。后果有三：① 订单概况里的「最近改动」看着像未来时间；
② 检索栏的「日期从/到」拿**本机日期**去比**库端 +08:00 的时间戳**，跨午夜那段分错桶；
③ 临时合同号 `LS+yymmdd` 出的是本机那天的日期，与厂里的日期能差一天。

口径：**以共库为准**。RDS 会话时区是 +08:00，客户端就一律 +08:00——不论这台机器在哪个
时区、也不动机器时钟（用户明确不改本机时间）。所以 `FACTORY_OFFSET_HOURS` 不是可调参数，
它是「跟共库对齐」这件事实，改它等于让客户端和库不同步；真要换地方开厂再说。

用法
----
- Python 侧取当前时间：`clock.now()` / `clock.today_str()` / `clock.stamp()`，
  **别再直接写 `datetime.now()`**（认证的 token 过期、缓存 TTL 那些比的是本机时间，
  不在此列，照旧用 `datetime.now()`）。
- SQL 侧：`SQL_NOW` 就是各处 DDL 与 UPDATE 里那个表达式。SQLite 的 `'now'` 是 UTC，
  所以写成 `+8 hours`；`bll/store/dbapi` 会把它整体翻成 MySQL 的 `NOW()`（库端已是 +08:00）。
  **注意**：`CREATE TABLE IF NOT EXISTS` 不会改已存在的表，所以老 SQLite 库里
  `created_at` 的默认值仍是当初那个 `localtime`；显式写值的 UPDATE 全都已经归到这里。
  厂里机器本来就是北京时间，两者一致，只有非北京时区的机器上才看得出差别。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

#: 与共库（RDS，会话时区 +08:00）对齐。见文件头：这是事实不是可调参数。
FACTORY_OFFSET_HOURS = 8
FACTORY_TZ = timezone(timedelta(hours=FACTORY_OFFSET_HOURS))

#: 各处 SQL 里的「现在」。SQLite 的 'now' 是 UTC，故加 8 小时；dbapi 翻成 MySQL 的 NOW()。
SQL_NOW = f"datetime('now', '+{FACTORY_OFFSET_HOURS} hours')"


def now() -> datetime:
    """厂里的当前时间（北京时间的**朴素** datetime，不带 tzinfo）。

    刻意不带 tzinfo：库里存的、界面上显示的、文书上印的全是「2026-09-11 14:05」这种
    朴素文本，带上时区反而会在 `strftime` 与字符串比较里多出一层不一致。
    """
    return datetime.now(FACTORY_TZ).replace(tzinfo=None)


def today_str() -> str:
    """厂里的今天，`YYYY-MM-DD`。下单日期用它（2026-10-23 之前出 LS 临时号也用它）。"""
    return now().strftime("%Y-%m-%d")


def now_str() -> str:
    """厂里的此刻，`YYYY-MM-DD HH:MM:SS`。入库的时间戳文本用它。"""
    return now().strftime("%Y-%m-%d %H:%M:%S")


def stamp() -> str:
    """给文件名用的紧凑时间戳，`YYYYMMDD_HHMMSS`。"""
    return now().strftime("%Y%m%d_%H%M%S")
