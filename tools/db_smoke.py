"""公司数据库（RDS MySQL）冒烟：连一次、报版本与时区、数必需的 erpf_* 表（`db._TABLES`）。

2026-10-05：必需的表从 28 张减到 24 张（五张退役的表见 `bll/store/db.py` 文件头），退役的那几张不再数。
2026-10-14：**不再试读综合管理系统（若依）的 5 张表**（用户「若依相关的都可以删了」，若依 2026-10-09 起弃用，
程序里读它们的代码全删了）。原先 2026-10-10 为明之言测试版加的 `--no-ruoyi`（不试读若依那几张）从此就是唯一的
行为；这个开关**留作无害的兼容参数**：照旧收、什么都不改，留档里照抄的命令能跑。

用法
    python tools/db_smoke.py            读 <数据盘>/config/db.yaml（登录公司账号取回的那份）
    python tools/db_smoke.py --prefix erpf_t_
全程中文；**不回显口令**。退出码：0 全部通过 / 1 有问题 / 2 连不上
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.db_migrate_to_mysql import _connect, _load_db_cfg, _say  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    from bll.store import db, dbapi

    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--prefix", default="")
    # 兼容参数（2026-10-14）：照旧收、什么都不改——若依的表从此一律不试读，见文件头
    p.add_argument("--no-ruoyi", action="store_true", help=argparse.SUPPRESS)
    args = p.parse_args(argv)

    cfg = _load_db_cfg()
    conn = _connect(cfg, args.prefix or None)
    problems = 0
    try:
        version = str(conn.execute("SELECT VERSION()").fetchone()[0])
        tz = str(conn.execute("SELECT @@session.time_zone").fetchone()[0])
        _say(f"已连上 {conn.host} 的 {conn.database}（账号 {cfg.get('user')}）：MySQL {version}，会话时区 {tz}")
        _say(f"ERPF 表（前缀 {conn.prefix}）：")
        for name in db._TABLES:  # noqa: SLF001
            try:
                n = int(conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0])
                _say(f"  {conn.prefix}{name}: {n} 行")
            except dbapi.Error as exc:
                problems += 1
                _say(f"  {conn.prefix}{name}: 读不了（{exc.args[0] if exc.args else '未知'}）——表没建或没授权")
    finally:
        conn.close()
    _say("全部通过。" if not problems else f"有 {problems} 处问题，见上。")
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
