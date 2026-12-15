# -*- coding: utf-8 -*-
"""回路账：连公司库只读地算一份底数（2026-12-15，路线第 0 段第 2 条；算法在 `bll/loop_ledger.py`）。

**只读**：连上之后先把这条会话设成只读（MySQL `SET SESSION TRANSACTION READ ONLY`，写语句会被库拒掉），
`bll/loop_ledger` 本身也只发 SELECT。连的不是公司云库就不算（单机空库算出来的底数没意义）。

**在哪看**（2026-12-15 用户：「今天做完了我作为开发者该在哪里看呢？」）：`build/loop_ledger/最新.md`，每跑一次就盖掉它；
没算成也写进去（「没算成：原因」），不会让人对着一份旧的当新的看。每一份另按时刻留一对：`回路账_<时刻>.md`（底数）、
`回路账_<时刻>.csv`（逐单，utf-8-sig，不放客户名，「绕路」那一列写着这一单占了哪几样）。`build/` gitignore 着。
每周自动跑一遍：`tools/weekly_loop_ledger.bat`（开发机上的 Windows 计划任务「明言大脑-回路账每周」叫它，2026-12-15 登记）。
桌面快捷入口「明言大脑 回路账」叫同一个批处理、带 `--show`：当场算一遍，再用记事本打开 `最新.md`
（这台电脑上 .md 没有关联的程序，直接打开会弹「选择打开方式」）。

数据盘根要是登录着、能连公司库的那一份；开发机上用户天天开的是 `D:/明之言ERPF系统_data`（仓库 app.yaml 指的那份登录过期过）。

整理转了几次那一段数的是各台电脑补传的规则效果账、「当场记下的绕路」那一段数的是 `bll/loop_detours` 记的，开发机自己做的都要剔掉：`--skip-machine <电脑名>`（可以给几次），
或写进 `build/loop_ledger/剔掉的电脑.txt`（一行一台，# 开头的是注释；电脑名不进 git）。

用法：
    .venv\\Scripts\\python.exe -X utf8 tools\\loop_ledger.py --data-root D:/明之言ERPF系统_data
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
#: 固定在这一份看最近一次（成没成都写）
LATEST = OUT_DIR / "最新.md"
#: 整理次数里要剔掉的电脑（开发机），一行一台；不进 git
SKIP_FILE = OUT_DIR / "剔掉的电脑.txt"


def _skip_machines(given: list[str]) -> list[str]:
    out = list(given)
    if SKIP_FILE.is_file():
        for line in SKIP_FILE.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                out.append(line)
    return out


def _write_latest(text: str) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    LATEST.write_text(text, encoding="utf-8")


def _failed(why: str) -> int:
    from bll import clock

    said = f"回路账没算成（北京时间 {clock.now_str()}）：{why}"
    print(said)
    _write_latest(said + "\n")
    return 2


def _show() -> None:
    """用记事本打开 `最新.md`（成没成都打开：没算成时里面写着原因）。"""
    import subprocess

    try:
        subprocess.Popen(["notepad.exe", str(LATEST)])
    except OSError as exc:
        print("没打开：", exc)


def main() -> int:
    ap = argparse.ArgumentParser(description="回路账：连公司库只读地算一份底数")
    ap.add_argument("--data-root", default="", help="借哪一块数据盘根的登录（缺省照 app.yaml）")
    ap.add_argument("--since", default="", help="只算这一天及以后建的单（YYYY-MM-DD，缺省 90 天前）")
    ap.add_argument("--skip-machine", action="append", default=[], help="整理次数里剔掉这台电脑（开发机），可以给几次")
    ap.add_argument("--show", action="store_true", help="算完用记事本打开 最新.md（桌面快捷入口用）")
    args = ap.parse_args()
    code = _run(args)
    if args.show and LATEST.is_file():
        _show()
    return code


def _run(args) -> int:
    from bll import clock

    if args.data_root:
        import bll.config as c

        root = Path(args.data_root)
        c._data_root = lambda: root
    since = args.since or (clock.now() - timedelta(days=90)).strftime("%Y-%m-%d")
    skip = _skip_machines(args.skip_machine)

    from bll import loop_detours, loop_ledger
    from bll.errtext import said
    from bll.store import db, dbapi

    st = db.connection_status()
    if not st.get("cloud"):
        return _failed(f"连的不是公司云库（{st.get('reason') or st.get('data_root')}）")
    try:
        conn = db.connect()
    except Exception as exc:  # noqa: BLE001
        return _failed(said(exc))
    try:
        if not dbapi.is_mysql(conn):
            return _failed("连的不是公司云库")
        conn.execute("SET SESSION TRANSACTION READ ONLY")
        print("库：", st.get("database"), "（只读）")
        loops = loop_ledger.collect(conn, since)
        runs = loop_ledger.format_runs(conn, since, skip_machines=skip)
        moments = loop_detours.events_since(conn, since, skip_machines=skip)
    except Exception as exc:  # noqa: BLE001
        return _failed(said(exc))
    finally:
        conn.rollback()
        conn.close()

    stamp = clock.stamp()
    table = OUT_DIR / f"回路账_{stamp}.csv"
    head = [f"北京时间 {clock.now_str()} 算的；库 {st.get('database')}；逐单表 {table.name}"
            + (f"；整理次数与当场记下的绕路剔掉了 {len(skip)} 台电脑" if skip else ""), ""]
    lines = head + loop_ledger.report_lines(loop_ledger.summarize(loops, since, runs, moments))
    print("\n".join(lines))
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    text = "\n".join(lines) + "\n"
    (OUT_DIR / f"回路账_{stamp}.md").write_text(text, encoding="utf-8")
    with table.open("w", encoding="utf-8-sig", newline="") as fh:
        csv.writer(fh).writerows(loop_ledger.table_rows(loops))
    _write_latest(text)
    print("存了：", LATEST, table)
    return 0


if __name__ == "__main__":
    sys.exit(main())
