"""把 ERPF 的表建到公司数据库（RDS MySQL）、核对结构、从本机 SQLite 迁数据（2026-09-05 共库）。

定位
    ERPF 的应用账号 erpf_app 只有 DML；建表 / 补列 / 建索引由管理员拿本脚本打印出来的
    语句在 RDS 上执行。迁数据用的是 db.yaml 里的应用账号（只需 INSERT）。
    全程中文人话；**不打印任何口令**（db.yaml 里的口令只用来连，不回显）。

用法
    python tools/db_migrate_to_mysql.py --print-ddl [--prefix erpf_]
        打印全部表（必需的 + 可选的）的建表语句 + 索引语句（MySQL 8.0.13+），管理员账号在 RDS 上执行。
    python tools/db_migrate_to_mysql.py --print-grants [--user erpf_app] [--host %] [--db jxqchrm2026]
        打印建专用账号与授权的语句：erpf_* 逐表 DML（必需的 + 可选的），别的一张不授。
        **2026-10-14 起不再授综合管理系统（若依）的表**（用户「若依相关的都可以删了」，若依 2026-10-09 起弃用）：
        程序里读若依表的代码（原 `bll/erp_link/` 整个包）全删了，原先那十一张只读 GRANT（客户 / 班组订单 /
        补片 / 跟进 / 附件 5 张 + 销售侧财务 6 张）随之不印。原先 2026-10-10 为明之言测试版加的 `--no-ruoyi`
        （只印 erpf_* 那段）从此就是唯一的行为；**这个开关留作无害的兼容参数**：照旧收、什么都不改——
        《明之言测试版_独立RDS与OSS落地》等留档里的命令照抄能跑，不至于报「不认识的参数」。
        锦绣前程那台 RDS 上 `erpf_app` 早先拿到的若依只读权限没人收，留着无害（程序不再读）；
        要收就由管理员自己 REVOKE，本脚本不印。
    python tools/db_migrate_to_mysql.py --check
        读 <数据盘>/config/db.yaml 连上去核对：缺表 / 缺列 / 缺索引逐条打印可执行语句。
    python tools/db_migrate_to_mysql.py --migrate [--sqlite D:/明之言ERPF系统_data/erpf.db] [--yes]
        把本机 SQLite 的数据灌进 RDS 的 erpf_* 表（**目标必须全空**，保留原 id，500 行一提交），
        结束逐表比对行数。
    python tools/db_migrate_to_mysql.py --migrate-rules [--dry-run]
        （2026-10-09 规则中心）把 knowledge_pages 里的 AI 规则复制进 erpf_rules 那几张表（只复制、不删旧行；
        规则表里已经有东西就不搬）。`--dry-run` 只印哪几行并成一条、哪几组有残局。**切换那一天、发新版之前跑。**
    python tools/db_migrate_to_mysql.py --drop-old-rules [--yes]
        所有电脑都升级之后、备份之后，删掉 knowledge_pages 里的旧规则行。
    python tools/db_migrate_to_mysql.py --migrate-order-no [--yes]
        （2026-10-23 只用订单号）把老数据里认得出的 JX 订单号填进 `erpf_orders.order_no`
        （`bll/store/order_no_move.py`：老的合同号是 JX 形态的、记过的 ERP 号、挂在这一单上的任务单号去掉 `.n`；
        LS 临时号、纸面合同号、S 单据号不算，认不出的单空着）。**缺省只印计划、一个字都不写**，`--yes` 才写；
        只填还空着的单，反复跑不改已有的号。前提是管理员已经补上 `order_no` 这一列（`--check` 会印那条 ALTER）。
        用的是 db.yaml 里的应用账号（只要 UPDATE）。**切换那一天、发新版之前跑**。

退出码：0 成功 / 1 参数或校验没通过 / 2 连不上数据库

2026-10-05：五张退役的表（`bll/store/db.py` 文件头「退役的五张表」）从 `db._TABLES` / `_OPTIONAL_TABLES` 里拿掉了，
四个子命令都照那两张名单走，于是建表、授权、核对、迁数据都不再提它们（老的单机库里那几张的行不迁）。
**本脚本不印任何 DROP**：公司库上那几张由用户自己删。
**还有老版本客户端在用时，别照这一版 `--print-grants` 的输出新建或重建应用账号**（同日复核补）：它不再给那五张
授权，而 MySQL 的 information_schema 只列账号有权限的表，老客户端的 `verify_schema` 照它核对就判成缺表、整台连不上
（表其实还在）。只改口令用 `ALTER USER`，不受影响。删表的前提与顺序见 `bll/store/db.py` 文件头。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

#: 原先这里有 `RUOYI_READ_TABLES`（若依 5 张）与 `RUOYI_FINANCE_TABLES`（销售侧财务 6 张）两份名单，
#: 给 `--print-grants` 印只读 GRANT、给 `tools/db_smoke.py` 试读；2026-10-14 随若依弃用删了（见文件头）。
BATCH = 500


def _say(text: str) -> None:
    print(text, flush=True)


def _load_db_cfg() -> dict:
    from bll.config import _load_yaml

    cfg = dict(_load_yaml("db") or {})
    cfg["engine"] = "mysql"
    return cfg


def _connect(cfg: dict, prefix: str | None = None, *, with_optional: bool = False):
    """`with_optional`：可选表（知识页、规则中心……）也要加 `erpf_` 前缀——名单只管「这个名字要不要加前缀」，
    搬规则那两步要碰 `knowledge_pages` 与规则表，漏了它们 SQL 里的名字就不带前缀（同 `db._open_mysql` 那段注释）。"""
    from bll.store import db, dbapi

    if prefix:
        cfg = dict(cfg, table_prefix=prefix)
    tables = {**db._TABLES, **db._OPTIONAL_TABLES} if with_optional else db._TABLES  # noqa: SLF001
    try:
        return dbapi.connect_mysql(cfg, tables=tuple(tables), verify=None)
    except dbapi.DbUnavailable as exc:
        _say(str(exc))
        sys.exit(2)


# ---------------------------------------------------------------- --print-ddl / --print-grants

def print_ddl(prefix: str) -> None:
    from bll.store import db

    schema = db.mysql_schema(prefix)
    _say(f"-- ERPF 建表语句（{len(schema['tables'])} 张表，前缀 {prefix}；MySQL 8.0.13+）")
    for _name, ddl in schema["tables"]:
        _say(ddl + ";")
    _say("")
    _say(f"-- 索引（{len(schema['indexes'])} 条；已存在的会报 1061，可忽略）")
    for _idx, _table, sql in schema["indexes"]:
        _say(sql + ";")
    extra = schema.get("extra") or []
    if extra:
        _say("")
        _say(f"-- 只有 MySQL 才有的（{len(extra)} 条；全文索引给知识检索用，已存在的会报 1061，可忽略）")
        for _idx, _table, sql in extra:
            _say(sql + ";")
    alters = added_column_alters(prefix)
    if alters:
        _say("")
        _say(f"-- 补列（{len(alters)} 条）：这几列不在上面的 CREATE TABLE 里，**建新库也要执行**——程序连库时"
             "逐列核对它们（db.verify_schema），缺一列整台连不上；已有的列会报 1060，可忽略")
        for sql in alters:
            _say(sql + ";")


def added_column_alters(prefix: str) -> list[str]:
    """`db._ADDED_COLUMNS` 里**不在建表语句里**的那几列的 ALTER（2026-10-11 明之言测试版踩出来的）。

    原先 `--print-ddl` 只印 CREATE TABLE，而 `files.oss_key` 这种「老库补列」只在 `_ADDED_COLUMNS` 里、
    CREATE 里没有；`--check` 又只核 CREATE 里的列。于是新库照 `--print-ddl` 建、`--check` 说「都齐了」，
    客户端一连 `verify_schema` 就拒：「公司数据库里本程序的表缺列：files.oss_key」。"""
    from bll.store import db, dbapi

    all_tables = {**db._TABLES, **db._OPTIONAL_TABLES}  # noqa: SLF001
    schema = db.mysql_schema(prefix)
    out = []
    for table, col, mysql_def in schema["columns"]:
        base = all_tables.get(table)
        if base is None:
            continue
        in_create = {c for c, _d in dbapi.parse_columns(base.format(name=table))}
        if col not in in_create:
            out.append(f"ALTER TABLE {prefix}{table} ADD COLUMN {mysql_def}")
    return out


def print_grants(user: str, host: str, database: str, prefix: str) -> None:
    """建专用账号 + erpf_* 逐表 DML。2026-10-14 起若依的表一张不授（原先的 `ruoyi=` 形参随之删了），见文件头。"""
    from bll.store import db

    # 0.14.0 放行审 ⑤（2026-10-14 补进输出）：原先这句只在注释与 db.py 文件头里，照着输出办事的人看不到
    _say("-- 注意：这份只授现在程序用到的表。还有机器没升到新版之前，别照它新建或重建应用账号——"
         "老版本还要那几张退役的表（见 bll/store/db.py 文件头「退役的五张表」），授权少了它们整台连不上公司库。")
    _say(f"-- 专用账号（口令自己定，与 /opt/erpf/private/<公司>/db.yaml 里的一致；不要用 root）")
    _say(f"CREATE USER '{user}'@'{host}' IDENTIFIED BY '<口令>' REQUIRE SSL;")
    _say(f"-- ERPF 自己的表：只给 DML（建表 / 补列由管理员执行 --print-ddl 的输出）")
    # **可选表也要给**（2026-09-20）：实测 `erpf_app` 的授权是**逐表**的，
    # 只建表不授权 = 表在那儿而应用读不到，症状与「没建」一模一样，却更难查。
    for name in {**db._TABLES, **db._OPTIONAL_TABLES}:  # noqa: SLF001
        _say(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {database}.{prefix}{name} TO '{user}'@'{host}';")
    _say("FLUSH PRIVILEGES;")


# ---------------------------------------------------------------- --check

def check(cfg: dict) -> int:
    from bll.store import db, dbapi

    conn = _connect(cfg)
    prefix = conn.prefix
    schema = db.mysql_schema(prefix)
    try:
        existing = {str(r[0]) for r in conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = DATABASE()")}
        have_cols = {(str(r[0]), str(r[1])) for r in conn.execute(
            "SELECT table_name, column_name FROM information_schema.columns"
            " WHERE table_schema = DATABASE()")}
        have_idx = {(str(r[0]), str(r[1])) for r in conn.execute(
            "SELECT table_name, index_name FROM information_schema.statistics"
            " WHERE table_schema = DATABASE()")}
    finally:
        conn.close()

    missing_tables, missing_cols, missing_idx = [], [], []
    for name, ddl in schema["tables"]:
        full = prefix + name
        if full not in existing:
            missing_tables.append(ddl + ";")
            continue
        # 可选表也在 schema["tables"] 里；原先只查 `_TABLES`，RDS 上一旦存在任何一张可选表
        # 这里就 KeyError（2026-09-26 加第二张可选表时查出来的）
        all_tables = {**db._TABLES, **db._OPTIONAL_TABLES}  # noqa: SLF001
        for col, sqlite_def in dbapi.parse_columns(all_tables[name].format(name=name)):
            if (full, col) not in have_cols:
                mysql_def = dbapi.mysql_column_ddl(name, col, sqlite_def,
                                                   column_types=db._MYSQL_COLUMN_TYPES)  # noqa: SLF001
                missing_cols.append(f"ALTER TABLE {full} ADD COLUMN {mysql_def};")
    # 「老库补列」那一组（`_ADDED_COLUMNS`）程序连库时也逐列核对，原先这里不核——新库照 --print-ddl 建出来
    # 缺 files.oss_key，--check 却说「都齐了」（2026-10-11 明之言测试版当场撞到）
    for table, col, mysql_def in schema["columns"]:
        full = prefix + table
        if full in existing and (full, col) not in have_cols:
            missing_cols.append(f"ALTER TABLE {full} ADD COLUMN {mysql_def};")
    for idx_name, table, sql in schema["indexes"]:
        if prefix + table in existing and (prefix + table, idx_name) not in have_idx:
            missing_idx.append(sql + ";")
    # MySQL 专用的那几条（全文索引）同样按索引名核对（2026-09-26）
    for idx_name, table, sql in (schema.get("extra") or []):
        if prefix + table in existing and (prefix + table, idx_name) not in have_idx:
            missing_idx.append(sql + ";")

    if not (missing_tables or missing_cols or missing_idx):
        _say(f"公司数据库里 ERPF 的 {len(schema['tables'])} 张表、列、索引都齐了。")
        return 0
    _say(f"缺 {len(missing_tables)} 张表、{len(missing_cols)} 列、{len(missing_idx)} 个索引。"
         "请管理员在 RDS 上执行下面的语句：")
    for sql in missing_tables + missing_cols + missing_idx:
        _say(sql)
    return 1


# ---------------------------------------------------------------- --migrate

def migrate(cfg: dict, sqlite_path: Path | None, assume_yes: bool) -> int:
    from bll.store import db

    src_path = sqlite_path or db.default_db_path()
    if not src_path.is_file():
        _say(f"找不到本机库：{src_path}")
        return 1
    src = db.connect(src_path)                 # sqlite；connect 会把老库补齐列
    dst = _connect(cfg)
    try:
        # 目标必须全空：不做 id 重映射，混着灌会把两边的关联搞乱
        non_empty = []
        for name in db._TABLES:  # noqa: SLF001
            n = int(dst.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0])
            if n:
                non_empty.append(f"{name}（{n} 行）")
        if non_empty:
            _say("公司数据库里这些 ERPF 表已经有数据，不能再灌：" + "、".join(non_empty))
            _say("要重灌请管理员先清空 erpf_* 表（TRUNCATE）。")
            return 1
        totals = {name: int(src.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0])
                  for name in db._TABLES}  # noqa: SLF001
        _say(f"准备把 {src_path} 的 {sum(totals.values())} 行灌进 {dst.host} 的 {dst.database}（前缀 {dst.prefix}）。")
        if not assume_yes:
            answer = input("确认开始？输入 yes 继续：").strip().lower()
            if answer != "yes":
                _say("已取消，什么都没动。")
                return 1
        for name, total in totals.items():
            if not total:
                continue
            cur = src.execute(f"SELECT * FROM {name}")
            cols = [d[0] for d in cur.description]
            holes = ",".join("?" * len(cols))
            sql = f"INSERT INTO {name}({', '.join(cols)}) VALUES({holes})"
            done = 0
            while True:
                rows = cur.fetchmany(BATCH)
                if not rows:
                    break
                dst.executemany(sql, [tuple(r) for r in rows])
                dst.commit()
                done += len(rows)
            _say(f"  {name}：{done}/{total}")
        mismatch = []
        for name, total in totals.items():
            got = int(dst.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0])
            if got != total:
                mismatch.append(f"{name} 本机 {total} 行、公司库 {got} 行")
        if mismatch:
            _say("行数对不上：" + "；".join(mismatch))
            return 1
        _say("迁完了，逐表行数一致。本机 erpf.db 没有动，可以留作备份。")
        return 0
    finally:
        src.close()
        dst.close()


# ---------------------------------------------------------------- --migrate-rules / --drop-old-rules（2026-10-09 规则中心）

def migrate_rules(cfg: dict, dry_run: bool) -> int:
    """把 `knowledge_pages` 里的 AI 规则复制进规则中心（`bll/rules/migrate.copy_rules`；只复制、不删旧行）。
    `dry_run`：只印搬家计划（哪几行并成一条、哪几组有残局），一个字都不写。"""
    from bll.rules import migrate as rmig

    conn = _connect(cfg, with_optional=True)
    try:
        if dry_run:
            from bll.knowledge.versions import shipped_titles

            items = rmig.plan(rmig._read_old(conn), shipped_titles())  # noqa: SLF001
            _say(f"会搬 {len(items)} 条规则（旧表里 {sum(len(i['rows']) for i in items)} 行），一个字都没写：")
            for item in items:
                rows = "、".join(str(p.db_id) for p in item["rows"])
                state = "关掉的" if item["closed"] else ("生效" if item["live"] is not None else "等审")
                _say(f"  编号 {item['id']}（{item['slug']}，{state}）← 旧编号 {rows}")
                for note in item["notes"]:
                    _say(f"    {note}")
            return 0
        n, said = rmig.copy_rules(conn)
    except Exception as exc:  # noqa: BLE001 - 管理员工具：原因照实印给管理员
        _say(f"没搬成：{exc}")
        return 1
    finally:
        conn.close()
    for line in said:
        _say(line)
    return 0


def drop_old_rules(cfg: dict, assume_yes: bool) -> int:
    """所有电脑都升级之后、备份之后：删掉 `knowledge_pages` 里的旧规则行（`bll/rules/migrate.drop_old_rules`）。"""
    from bll.rules import migrate as rmig

    conn = _connect(cfg, with_optional=True)
    try:
        n = int(conn.execute("SELECT COUNT(*) FROM knowledge_pages WHERE kind = 'rule'").fetchone()[0])
        if not n:
            _say("knowledge_pages 里已经没有旧规则行了。")
            return 0
        if not assume_yes:
            answer = input(f"要删掉 knowledge_pages 里的 {n} 行旧规则（先备份过了吗？）输入 yes 继续：").strip().lower()
            if answer != "yes":
                _say("已取消，什么都没动。")
                return 1
        gone = rmig.drop_old_rules(conn)
    except Exception as exc:  # noqa: BLE001
        _say(f"没删成：{exc}")
        return 1
    finally:
        conn.close()
    _say(f"已删掉 {gone} 行旧规则。")
    return 0


# ---------------------------------------------------------------- --migrate-order-no（2026-10-23 只用订单号）

def migrate_order_no(cfg: dict, apply: bool) -> int:
    """把老数据里认得出的 JX 订单号填进 `orders.order_no`（`bll/store/order_no_move`）。缺省只印计划。"""
    from bll.store import order_no_move

    conn = _connect(cfg)
    try:
        have = {str(r[0]) for r in conn.execute(
            "SELECT column_name FROM information_schema.columns"
            " WHERE table_schema = DATABASE() AND table_name = ?", (conn.prefix + "orders",))}
        if "order_no" not in have:
            _say(f"{conn.prefix}orders 还没有 order_no 这一列：先用管理员账号执行 `--check` 印出来的那条 ALTER。")
            return 1
        plan = order_no_move.plan(conn)
        for line in plan.lines():
            _say(line)
        for oid, no, how in plan.assign:
            _say(f"  第 {oid} 单 ← {no}（{how}）")
        if not apply:
            _say("这一次只印了计划，一个字都没写；要写加 --yes。")
            return 0
        n = order_no_move.apply(conn, plan)
    except Exception as exc:  # noqa: BLE001 - 管理员工具：原因照实印给管理员
        _say(f"没填成：{exc}")
        return 1
    finally:
        conn.close()
    _say(f"已填上 {n} 单的订单号。")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--print-ddl", action="store_true")
    p.add_argument("--print-grants", action="store_true")
    p.add_argument("--check", action="store_true")
    p.add_argument("--migrate", action="store_true")
    p.add_argument("--migrate-rules", action="store_true")
    p.add_argument("--drop-old-rules", action="store_true")
    p.add_argument("--migrate-order-no", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--prefix", default="erpf_")
    p.add_argument("--user", default="erpf_app")
    p.add_argument("--host", default="%")
    p.add_argument("--db", default="jxqchrm2026")
    # 兼容参数（2026-10-14）：照旧收、什么都不改——若依的表从此一律不授，见文件头
    p.add_argument("--no-ruoyi", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--sqlite", default="")
    p.add_argument("--yes", action="store_true")
    args = p.parse_args(argv)

    if args.print_ddl:
        print_ddl(args.prefix)
        return 0
    if args.print_grants:
        print_grants(args.user, args.host, args.db, args.prefix)
        return 0
    if args.check:
        return check(_load_db_cfg())
    if args.migrate:
        return migrate(_load_db_cfg(), Path(args.sqlite) if args.sqlite else None, args.yes)
    if args.migrate_rules:
        return migrate_rules(_load_db_cfg(), args.dry_run)
    if args.drop_old_rules:
        return drop_old_rules(_load_db_cfg(), args.yes)
    if args.migrate_order_no:
        return migrate_order_no(_load_db_cfg(), args.yes)
    p.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
