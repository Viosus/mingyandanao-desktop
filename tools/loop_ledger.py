# -*- coding: utf-8 -*-
"""回路账：连公司库只读地算一份底数（2026-12-15，路线第 0 段第 2 条；算法在 `bll/loop_ledger.py`）。

**只读**：连上之后先把这条会话设成只读（MySQL `SET SESSION TRANSACTION READ ONLY`，写语句会被库拒掉），
`bll/loop_ledger` 本身也只发 SELECT。连的不是公司云库就不算（单机空库算出来的底数没意义）。

产物落仓库里的 `build/loop_ledger/`（gitignore 着）：`回路账_<时刻>.md`（底数）、`回路账_<时刻>.csv`（逐单，utf-8-sig，
不放客户名）。底数同时印出来。

数据盘根要是登录着、能连公司库的那一份；开发机上用户天天开的是 `D:/明之言ERPF系统_data`（仓库 app.yaml 指的那份登录过期过）。

整理转了几次那一段数的是各台电脑补传的规则效果账，开发机自己转的要用 `--skip-machine <电脑名>` 剔掉（可以给几次）。

用法：
    .venv\\Scripts\\python.exe -X utf8 tools\\loop_ledger.py --data-root D:/明之言ERPF系统_data --skip-machine <开发机名>
    .venv\\Scripts\\python.exe -X utf8 tools\\loop_ledger.py --data-root D:/明之言ERPF系统_data --since 2026-11-01
"""

from __future__ import annotations

import argparse
import csv
import sys
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OUT_DIR = ROOT / "build" / "loop_ledger"


def main() -> int:
    from bll import clock

    ap = argparse.ArgumentParser(description="回路账：连公司库只读地算一份底数")
    ap.add_argument("--data-root", default="", help="借哪一块数据盘根的登录（缺省照 app.yaml）")
    ap.add_argument("--since", default="", help="只算这一天及以后建的单（YYYY-MM-DD，缺省 90 天前）")
    ap.add_argument("--skip-machine", action="append", default=[], help="整理次数里剔掉这台电脑（开发机），可以给几次")
    args = ap.parse_args()
    if args.data_root:
        import bll.config as c

        root = Path(args.data_root)
        c._data_root = lambda: root
    since = args.since or (clock.now() - timedelta(days=90)).strftime("%Y-%m-%d")

    from bll import loop_ledger
    from bll.store import db, dbapi

    st = db.connection_status()
    if not st.get("cloud"):
        print("连的不是公司云库：", st.get("reason") or st)
        return 2
    conn = db.connect()
    try:
        if not dbapi.is_mysql(conn):
            print("连的不是公司云库")
            return 2
        conn.execute("SET SESSION TRANSACTION READ ONLY")
        print("库：", st.get("database"), "（只读）")
        loops = loop_ledger.collect(conn, since)
        runs = loop_ledger.format_runs(conn, since, skip_machines=args.skip_machine)
    finally:
        conn.rollback()
        conn.close()

    lines = loop_ledger.report_lines(loop_ledger.summarize(loops, since, runs))
    print("\n".join(lines))
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = clock.stamp()
    md = OUT_DIR / f"回路账_{stamp}.md"
    md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    table = OUT_DIR / f"回路账_{stamp}.csv"
    with table.open("w", encoding="utf-8-sig", newline="") as fh:
        csv.writer(fh).writerows(loop_ledger.table_rows(loops))
    print("存了：", md, table)
    return 0


if __name__ == "__main__":
    sys.exit(main())
