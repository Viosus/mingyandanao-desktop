r"""把插件 erp-assistant 按**合同（S 号）**建的老文件夹改挂到 JX 订单号上（2026-10-24，一次性迁移）。

背景
----
ERP 助手插件 2026-10-24 之前把资料挂在合同（`external_ref = …|contract|S…`，`doc_no = S 号`），
电脑版 2026-10-23 起只认 JX 订单号。用户拍板（2026-10-24）：**能定的自动改，其余等人指定**——
只绑着一张 JX 订单的 S 文件夹写上那个 JX 号；绑了几张、一张没绑的原样留着、订单号「未提供」，人在资源页填。
插件建的 2 个 JX 文件夹（号只在 `doc_no` 里、`order_no` 空着）顺手把号填上。

动哪几格（只碰 `erpf_orders` / `erpf_files` 这两张自己的表，`erpf_assistant_bindings` 只读）
- `orders.order_no`：走 `bll/store/order_ops.fill_order_no`（规范化、查重——含号只写在老列里的那一单、
  镜像进空着的 `contract_no`、记更改记录 `set_order_no`）；号在别的单上就不填、列出来；
- `orders.external_ref`：合同键换成订单键 `主机|公司|order|JX…`（插件按它找文件夹），别的单已经用着这个键就不换；
- `files.entity_ref`（共库才有这一列）：这一单下的文件同样换成订单键（插件按它给同名文件编版本、侧栏按它标
  「别的文件夹里的」）。单机库没有这一列就跳过并说一句。

用法（照 `tools/reparse_files.py` 的规矩）
    python tools/erp_assistant_folders_to_jx.py --list       列插件建的每个文件夹、绑着哪几张 JX、会不会改
    python tools/erp_assistant_folders_to_jx.py --dry-run    只说会怎么改，库一个字都不写
    python tools/erp_assistant_folders_to_jx.py --apply      真改（一条事务，逐单打印结果）
`--list` / `--dry-run` 只读。退出码：0 正常 / 1 有单没改成 / 2 连不上库。
**`--apply` 要用户点头再跑**（CLAUDE.md 2026-10-24 那条）。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

BINDINGS_TABLE = "erpf_assistant_bindings"


def _say(text: str) -> None:
    print(text, flush=True)


def _connect():
    from bll.store import db, dbapi

    try:
        return db.connect()
    except dbapi.DbUnavailable as exc:
        _say(str(exc))
        sys.exit(2)


def _parse_ref(ref: str) -> tuple[str, str, str, str]:
    """`主机|公司|类型|号` → (主机, 公司, 类型, 号)；拆不出的类型与号为空。"""
    parts = str(ref or "").split("|")
    if len(parts) < 4:
        return "", "", "", ""
    return parts[0], parts[1], parts[-2], parts[-1].strip()


def _order_ref(host: str, company: str, no: str) -> str:
    return "|".join((host or "bjjxqc.lkderp.com", company or "01", "order", no))


def _has_column(conn, table: str, column: str) -> bool:
    try:
        conn.execute(f"SELECT {column} FROM {table} LIMIT 0")
        return True
    except Exception:  # noqa: BLE001 - 没这一列（单机库）或没这张表
        return False


def plan(conn) -> list[dict]:
    """每个插件建的文件夹一条：{id, kind, number, order_no, jx_list, action, no, why}。只读。"""
    from bll.store import order_ops

    rows = [dict(r) for r in conn.execute(
        "SELECT id, order_no, contract_no, doc_no, external_ref, customer, project_name FROM orders"
        " WHERE source = 'erp-assistant' ORDER BY id").fetchall()]
    try:
        bindings = [dict(r) for r in conn.execute(
            f"SELECT source_ref, target_ref FROM {BINDINGS_TABLE}").fetchall()]
    except Exception:  # noqa: BLE001 - 单机库没有插件的表
        bindings = []
    by_target: dict[str, set] = {}
    for b in bindings:
        host, company, kind, no = _parse_ref(b.get("source_ref"))
        jx = order_ops.normalize_order_no(no) if kind == "order" else ""
        if jx:
            by_target.setdefault(str(b.get("target_ref") or ""), set()).add(jx)
    out = []
    for row in rows:
        host, company, kind, number = _parse_ref(row.get("external_ref"))
        item = {"id": int(row["id"]), "kind": kind, "number": number, "order_no": str(row.get("order_no") or ""),
                "customer": str(row.get("customer") or ""), "project": str(row.get("project_name") or ""),
                "jx_list": sorted(by_target.get(str(row.get("external_ref") or ""), set())),
                "host": host, "company": company, "action": "keep", "no": "", "why": ""}
        if item["order_no"]:
            item["why"] = f"已有订单号 {item['order_no']}"
        elif kind == "order":
            jx = order_ops.normalize_order_no(number)
            if jx:
                item["action"], item["no"] = "fill", jx
            else:
                item["why"] = f"订单键上的号「{number}」不是订单号的形态"
        elif kind == "contract":
            if len(item["jx_list"]) == 1:
                item["action"], item["no"] = "fill", item["jx_list"][0]
            elif not item["jx_list"]:
                item["why"] = "没有绑任何 JX 订单：等人在资源页填"
            else:
                item["why"] = f"绑着 {len(item['jx_list'])} 张 JX（{'、'.join(item['jx_list'])}）：等人定"
        else:
            item["why"] = "认不出实体键"
        if item["action"] == "fill":
            holder = order_ops.find_order(conn, item["no"])
            if holder is not None and int(holder["id"]) != item["id"]:
                item["action"], item["why"] = "keep", f"{item['no']} 已在编号 {holder['id']} 那一单上"
            else:
                taken = conn.execute("SELECT id FROM orders WHERE external_ref = ? AND id <> ?",
                                     (_order_ref(host, company, item["no"]), item["id"])).fetchone()
                item["ref_taken"] = int(taken["id"]) if taken is not None else None
        out.append(item)
    return out


def apply(conn, items: list[dict]) -> tuple[int, int]:
    """真改：一条事务。返回 (改成的单数, 没改成的单数)。"""
    from bll.store import order_ops

    files_have_ref = _has_column(conn, "files", "entity_ref")
    done = failed = 0
    for item in items:
        if item["action"] != "fill":
            continue
        got = order_ops.fill_order_no(conn, item["id"], item["no"], note="插件按合同建的文件夹改挂 JX（erp_assistant_folders_to_jx）")
        if not got:
            failed += 1
            _say(f"  编号 {item['id']}（{item['kind']} {item['number']}）：订单号 {item['no']} 没填上（号已被占或刚被别的机器填了）")
            continue
        ref = _order_ref(item["host"], item["company"], got)
        moved = 0
        if item.get("ref_taken") is None:
            conn.execute("UPDATE orders SET external_ref = ? WHERE id = ?", (ref, item["id"]))
            if files_have_ref:
                cur = conn.execute("UPDATE files SET entity_ref = ? WHERE order_id = ?", (ref, item["id"]))
                moved = int(cur.rowcount or 0)
        done += 1
        _say(f"  编号 {item['id']}（{item['kind']} {item['number']}）→ 订单号 {got}"
             + ("" if item.get("ref_taken") is None else f"；实体键没换（编号 {item['ref_taken']} 那一单用着）")
             + (f"；{moved} 份文件改挂订单键" if moved else ""))
    conn.commit()
    if not files_have_ref:
        _say("  这个库的 files 表没有 entity_ref 这一列（单机库），文件的实体键没动。")
    return done, failed


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--list", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--apply", action="store_true")
    args = p.parse_args(argv)
    if not (args.list or args.dry_run or args.apply):
        p.print_help()
        return 2
    conn = _connect()
    try:
        from bll.store import db

        status = db.connection_status(conn)
        where = f"{status.get('host')}/{status.get('database')}" if status.get("cloud") else status.get("path") or status.get("engine")
        _say(f"连的是：{status.get('engine')} {where}（{status.get('reason')}）")
        items = plan(conn)
        fills = [i for i in items if i["action"] == "fill"]
        keeps = [i for i in items if i["action"] != "fill"]
        _say(f"插件建的文件夹 {len(items)} 个：会改 {len(fills)} 个，不动 {len(keeps)} 个。")
        if args.list or args.dry_run:
            for i in items:
                head = f"  编号 {i['id']}  {i['kind'] or '?'} {i['number'] or '?'}  {i['customer'] or '客户未提供'}"
                if i["action"] == "fill":
                    _say(f"{head}  → 填订单号 {i['no']}" + ("" if i.get("ref_taken") is None else "（实体键不换）"))
                else:
                    _say(f"{head}  不动：{i['why']}")
            if args.dry_run:
                _say("试跑：库一个字都没写。")
            return 0
        done, failed = apply(conn, items)
        _say(f"改成 {done} 个，没改成 {failed} 个。")
        return 1 if failed else 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
