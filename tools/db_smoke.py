"""公司数据库（RDS MySQL）冒烟：连一次、报版本与时区、数必需的 erpf_* 表（`db._TABLES`）、试读若依 5 张表。

2026-10-05：必需的表从 28 张减到 24 张（五张退役的表见 `bll/store/db.py` 文件头），退役的那几张不再数。

用法
    python tools/db_smoke.py            读 <数据盘>/config/db.yaml（登录公司账号取回的那份）
    python tools/db_smoke.py --prefix erpf_t_
    python tools/db_smoke.py --no-ruoyi 这个库里没有综合管理系统的表（明之言测试版那种只有 erpf_* 表的库），
                                        若依那几张不试读、不算问题（2026-10-10）
全程中文；**不回显口令**。退出码：0 全部通过 / 1 有问题 / 2 连不上
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.db_migrate_to_mysql import RUOYI_READ_TABLES, _connect, _load_db_cfg, _say  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    from bll.store import db, dbapi

    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--prefix", default="")
    p.add_argument("--no-ruoyi", action="store_true",
                   help="这个库里没有综合管理系统（若依）的表：不试读那几张、不算问题")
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
        if args.no_ruoyi:
            _say("若依表：这个库里没有综合管理系统的表（--no-ruoyi），不试读。")
        else:
            _say("若依表（只读）：")
            for name in RUOYI_READ_TABLES:
                try:
                    n = int(conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0])
                    _say(f"  {name}: {n} 行")
                except dbapi.Error as exc:
                    problems += 1
                    _say(f"  {name}: 读不了（错误码 {exc.args[0] if exc.args else '未知'}）——没授 SELECT 或表不存在")
    finally:
        conn.close()
    _say("全部通过。" if not problems else f"有 {problems} 处问题，见上。")
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
