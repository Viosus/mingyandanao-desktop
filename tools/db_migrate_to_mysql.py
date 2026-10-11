"""把 ERPF 的表建到公司数据库（RDS MySQL）、核对结构、从本机 SQLite 迁数据（2026-09-05 共库）。

定位
    ERPF 的应用账号 erpf_app 只有 DML；建表 / 补列 / 建索引由管理员拿本脚本打印出来的
    语句在 RDS 上执行。迁数据用的是 db.yaml 里的应用账号（只需 INSERT）。
    全程中文人话；**不打印任何口令**（db.yaml 里的口令只用来连，不回显）。

用法
    python tools/db_migrate_to_mysql.py --print-ddl [--prefix erpf_]
        打印全部表（必需的 + 可选的）的建表语句 + 索引语句（MySQL 8.0.13+），管理员账号在 RDS 上执行。
    python tools/db_migrate_to_mysql.py --print-grants [--user erpf_app] [--host %] [--db jxqchrm2026] [--no-ruoyi]
        打印建专用账号与授权的语句：erpf_* 逐表 DML，若依 5 张表 + 财务 6 张只读。
        `--no-ruoyi`（2026-10-10 明之言测试版）：这个库里**没有**综合管理系统（若依）的表——只印 erpf_* 的
        GRANT，若依那十一张一条不印。MySQL 的表级 GRANT 要求表存在，对着一个只有 erpf_* 表的新库照常规
        输出执行，第一条若依 GRANT 就报 1146、后面整段中断。程序那一侧读不到若依表本来就会如实说
        「表不存在」（bll/erp_link/sync.py、finance.py），不用再给它们授权。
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

#: ERPF 只读的若依表，v1 的 5 张（2026-09-05 共库拍板；docs/锦绣前程综合管理系统_结构说明.md 第八节）
RUOYI_READ_TABLES = (
    "tb_hrmcrm_customer", "tb_hrmpdteam_order", "tb_api_erp_bupian",
    "tb_hrmcrm_follow_up", "tb_hrmcrm_attachment",
)
#: 销售侧财务，只读（2026-09-07 用户「管理系统财务方面的数据没法用 ERPF 的 AI 读」拍板开的）。
#: 只加这 6 张：客户回款、回款计划与分期、开票、CRM 合同金额、销售订单金额。
#: **采购侧一张不给**——与玻璃订单对不上，属于全厂查询，不在本次范围。
#: 明细子表（invoice_detail / contract_detail / sales_order_detail）也不给，等真有需要再单独拍。
#: ⚠ 表名以 **RDS 真库**为准：转储里的 `tb_hrmcrm_payment_plan_installment` 真库没有（1146），
#: 分期记录的真名是 `tb_hrmcrm_payment_record`（2026-09-07 实测）。
RUOYI_FINANCE_TABLES = (
    "tb_hrmcrm_payment", "tb_hrmcrm_payment_plan", "tb_hrmcrm_payment_record",
    "tb_hrmcrm_invoice", "tb_hrmcrm_contract", "tb_hrmcrm_sales_order",
)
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


def print_grants(user: str, host: str, database: str, prefix: str, *, ruoyi: bool = True) -> None:
    """`ruoyi=False`：这个库里没有综合管理系统的表（明之言测试版那种只有 erpf_* 表的库），
    若依那十一张 GRANT 一条不印——印了对着新库执行就是 1146，见文件头。"""
    from bll.store import db

    _say(f"-- 专用账号（口令自己定，与 /opt/erpf/private/<公司>/db.yaml 里的一致；不要用 root）")
    _say(f"CREATE USER '{user}'@'{host}' IDENTIFIED BY '<口令>' REQUIRE SSL;")
    _say(f"-- ERPF 自己的表：只给 DML（建表 / 补列由管理员执行 --print-ddl 的输出）")
    # **可选表也要给**（2026-09-20）：实测 `erpf_app` 的授权是**逐表**的，
    # 只建表不授权 = 表在那儿而应用读不到，症状与「没建」一模一样，却更难查。
    for name in {**db._TABLES, **db._OPTIONAL_TABLES}:  # noqa: SLF001
        _say(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {database}.{prefix}{name} TO '{user}'@'{host}';")
    if not ruoyi:
        _say("-- 这个库里没有综合管理系统（若依）的表（--no-ruoyi）：不授若依那几张，程序读不到会如实说「表不存在」。")
        _say("FLUSH PRIVILEGES;")
        return
    _say("-- 若依的表：只读，且只给 ERPF 真会读的这几张（写回是第 2 期，另拍板另授权）")
    for name in RUOYI_READ_TABLES:
        _say(f"GRANT SELECT ON {database}.{name} TO '{user}'@'{host}';")
    _say("-- 销售侧财务（2026-09-07 拍板）：只读。采购侧与各明细子表**不给**。")
    for name in RUOYI_FINANCE_TABLES:
        _say(f"GRANT SELECT ON {database}.{name} TO '{user}'@'{host}';")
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


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--print-ddl", action="store_true")
    p.add_argument("--print-grants", action="store_true")
    p.add_argument("--check", action="store_true")
    p.add_argument("--migrate", action="store_true")
    p.add_argument("--migrate-rules", action="store_true")
    p.add_argument("--drop-old-rules", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--prefix", default="erpf_")
    p.add_argument("--user", default="erpf_app")
    p.add_argument("--host", default="%")
    p.add_argument("--db", default="jxqchrm2026")
    p.add_argument("--no-ruoyi", action="store_true",
                   help="--print-grants 用：这个库里没有综合管理系统（若依）的表，只授 erpf_* 表")
    p.add_argument("--sqlite", default="")
    p.add_argument("--yes", action="store_true")
    args = p.parse_args(argv)

    if args.print_ddl:
        print_ddl(args.prefix)
        return 0
    if args.print_grants:
        print_grants(args.user, args.host, args.db, args.prefix, ruoyi=not args.no_ruoyi)
        return 0
    if args.check:
        return check(_load_db_cfg())
    if args.migrate:
        return migrate(_load_db_cfg(), Path(args.sqlite) if args.sqlite else None, args.yes)
    if args.migrate_rules:
        return migrate_rules(_load_db_cfg(), args.dry_run)
    if args.drop_old_rules:
        return drop_old_rules(_load_db_cfg(), args.yes)
    p.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
